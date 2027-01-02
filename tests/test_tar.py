"""Tests for the TAR multi-file container."""

import gzip
import io
import tarfile

import pytest

from iterable.datatypes import TARIterable
from iterable.exceptions import WriteNotSupportedError
from iterable.helpers.detect import detect_file_type, open_iterable

NAMES = ["John", "Mary", "Michael", "Anna", "Orban", "Lucy"]


class TestTAR:
    def test_id(self):
        assert TARIterable.id() == "tar"

    def test_is_streaming(self):
        iterable = TARIterable("fixtures/2cols6rows.tar")
        assert iterable.is_streaming() is True
        iterable.close()

    def test_iterate_all_members(self):
        """Records of each data member are yielded in archive order, tagged."""
        with open_iterable("fixtures/2cols6rows.tar") as source:
            rows = list(source)
        # 6 CSV rows + 6 JSONL rows
        assert len(rows) == 12
        assert rows[0]["_member"] == "2cols6rows.csv"
        assert rows[6]["_member"] == "2cols6rows_flat.jsonl"
        assert rows[0]["name"] == "John"
        assert rows[11]["name"] == "Lucy"

    def test_member_selection_exact(self):
        with open_iterable("fixtures/2cols6rows.tar", iterableargs={"members": "2cols6rows.csv"}) as source:
            rows = list(source)
        assert len(rows) == 6
        assert all(r["_member"] == "2cols6rows.csv" for r in rows)

    def test_member_selection_glob(self):
        with open_iterable("fixtures/2cols6rows.tar", iterableargs={"members": "*.jsonl"}) as source:
            rows = list(source)
        assert len(rows) == 6
        assert all(r["_member"] == "2cols6rows_flat.jsonl" for r in rows)

    def test_member_key_configurable(self):
        with open_iterable("fixtures/2cols6rows.tar", iterableargs={"member_key": "_src"}) as source:
            row = source.read()
        assert "_src" in row and "_member" not in row

    def test_member_tagging_disabled(self):
        with open_iterable("fixtures/2cols6rows.tar", iterableargs={"member_key": None}) as source:
            row = source.read()
        assert "_member" not in row

    def test_compressed_tarball_matches_plain(self):
        with open_iterable("fixtures/2cols6rows.tar") as plain:
            plain_rows = list(plain)
        with open_iterable("fixtures/2cols6rows.tar.gz") as gz:
            gz_rows = list(gz)
        assert gz_rows == plain_rows

    def test_tar_zst_via_codec(self, tmp_path):
        """`.tar.zst` layers the ZStandard codec under the tar container."""
        zstandard = pytest.importorskip("zstandard", reason="zstandard is required for .tar.zst")

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            payload = b"id,name\n1,zstd\n"
            info = tarfile.TarInfo(name="member.csv")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        archive = tmp_path / "data.tar.zst"
        archive.write_bytes(zstandard.ZstdCompressor().compress(buf.getvalue()))

        with open_iterable(str(archive)) as source:
            rows = list(source)
        assert rows == [{"id": "1", "name": "zstd", "_member": "member.csv"}]

    def test_read_bulk(self):
        iterable = TARIterable("fixtures/2cols6rows.tar")
        chunk = iterable.read_bulk(8)
        assert len(chunk) == 8
        rest = iterable.read_bulk(100)
        assert len(rest) == 4
        iterable.close()

    def test_reset(self):
        iterable = TARIterable("fixtures/2cols6rows.tar")
        first = iterable.read()
        _ = list(iterable)
        iterable.reset()
        again = iterable.read()
        assert again == first
        iterable.close()

    def test_list_members(self):
        iterable = TARIterable("fixtures/2cols6rows.tar")
        assert iterable.list_members() == ["2cols6rows.csv", "2cols6rows_flat.jsonl"]
        iterable.close()

    def test_write_not_supported(self):
        iterable = TARIterable("fixtures/2cols6rows.tar")
        with pytest.raises(WriteNotSupportedError):
            iterable.write({"a": 1})
        with pytest.raises(WriteNotSupportedError):
            iterable.write_bulk([{"a": 1}])
        iterable.close()

    def test_open_write_mode_rejected(self):
        with pytest.raises(WriteNotSupportedError):
            TARIterable("fixtures/2cols6rows.tar", mode="w")


def _write_tar(path, members):
    with tarfile.open(str(path), "w") as tar:
        for name, payload in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return str(path)


class TestTARMemberReaders:
    """Members of formats with and without an ``encoding`` argument."""

    def test_json_member(self, tmp_path):
        archive = _write_tar(tmp_path / "a.tar", {"m.json": b'[{"a": 1}, {"a": 2}]'})
        with open_iterable(archive) as source:
            assert list(source) == [{"a": 1, "_member": "m.json"}, {"a": 2, "_member": "m.json"}]

    def test_compressed_json_member(self, tmp_path):
        archive = _write_tar(tmp_path / "a.tar", {"m.json.gz": gzip.compress(b'[{"a": 1}, {"a": 2}]')})
        with open_iterable(archive) as source:
            expected = [{"a": 1, "_member": "m.json.gz"}, {"a": 2, "_member": "m.json.gz"}]
            assert list(source) == expected
            source.reset()
            assert list(source) == expected

    def test_json_and_csv_members(self, tmp_path):
        members = {
            "1.json": b'[{"id": 1}]',
            "2.csv": b"id,name\n2,b\n",
            "3.json.gz": gzip.compress(b'[{"id": 3}]'),
            "4.csv.gz": gzip.compress(b"id,name\n4,d\n"),
        }
        archive = _write_tar(tmp_path / "a.tar", members)
        with open_iterable(archive) as source:
            assert list(source) == [
                {"id": 1, "_member": "1.json"},
                {"id": "2", "name": "b", "_member": "2.csv"},
                {"id": 3, "_member": "3.json.gz"},
                {"id": "4", "name": "d", "_member": "4.csv.gz"},
            ]

    def test_compressed_tarball_with_json_members(self, tmp_path):
        """A TAR stream that cannot seek gives the same records."""
        members = {"1.json": b'[{"id": 1}]', "2.json.gz": gzip.compress(b'[{"id": 2}]')}
        path = _write_tar(tmp_path / "a.tar", members)
        with open(path, "rb") as plain, gzip.open(f"{path}.gz", "wb") as compressed:
            compressed.write(plain.read())
        with open_iterable(f"{path}.gz") as source:
            assert [row["id"] for row in source] == [1, 2]

    @pytest.mark.parametrize("name", ["m.json", "m.json.gz", "m.csv", "m.csv.gz"])
    def test_encoding_is_used(self, tmp_path, name):
        text = '[{"name": "Анна"}]' if ".json" in name else "name\nАнна\n"
        payload = text.encode("cp1251")
        archive = _write_tar(tmp_path / "a.tar", {name: gzip.compress(payload) if name.endswith(".gz") else payload})
        with open_iterable(archive, iterableargs={"encoding": "cp1251"}) as source:
            assert list(source) == [{"name": "Анна", "_member": name}]

    @pytest.mark.parametrize("compress", [False, True], ids=["plain", "gz"])
    @pytest.mark.parametrize(
        ("fixture", "module"),
        [
            ("sample.bed", None),
            ("sample.gff3", None),
            ("sample.gtf", None),
            ("2cols6rows.kml", "lxml"),
            ("2cols6rows.parquet", "pyarrow"),
            ("2cols6rows.xls", "xlrd"),
            ("2cols6rows.xlsx", "openpyxl"),
        ],
    )
    def test_same_records_as_the_file(self, tmp_path, fixture, module, compress):
        if module is not None:
            pytest.importorskip(module)
        with open_iterable(f"fixtures/{fixture}") as source:
            expected = list(source)
        with open(f"fixtures/{fixture}", "rb") as f:
            payload = f.read()
        name = f"{fixture}.gz" if compress else fixture
        archive = _write_tar(tmp_path / "a.tar", {name: gzip.compress(payload) if compress else payload})
        with open_iterable(archive, iterableargs={"member_key": None}) as source:
            assert list(source) == expected
        assert expected

    def test_reader_with_keyword_arguments_gets_no_encoding(self, tmp_path):
        """``DuckDBIterable`` takes ``**kwargs`` but refuses ``encoding``; the error names the real reason."""
        pytest.importorskip("duckdb")
        archive = _write_tar(tmp_path / "a.tar", {"m.duckdb.gz": gzip.compress(b"")})
        with open_iterable(archive) as source:
            with pytest.raises(ValueError, match="requires a filename"):
                source.read()


class TestTARSafety:
    @staticmethod
    def _tar_with_member(path, member_name, payload=b"id,name\n1,evil\n"):
        with tarfile.open(path, "w") as tar:
            info = tarfile.TarInfo(name=member_name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))

    def test_traversal_member_skipped(self, tmp_path, caplog):
        """Members with `..` traversal are skipped and never touch the filesystem."""
        archive = tmp_path / "evil.tar"
        self._tar_with_member(str(archive), "../evil.csv")

        with open_iterable(str(archive)) as source:
            rows = list(source)
        assert rows == []
        assert not (tmp_path.parent / "evil.csv").exists()

    def test_absolute_member_skipped(self, tmp_path):
        archive = tmp_path / "evil_abs.tar"
        self._tar_with_member(str(archive), "/tmp/evil.csv")

        with open_iterable(str(archive)) as source:
            rows = list(source)
        assert rows == []

    def test_safe_members_still_read_alongside_unsafe(self, tmp_path):
        archive = tmp_path / "mixed.tar"
        payload = b"id,name\n1,ok\n"
        with tarfile.open(str(archive), "w") as tar:
            bad = tarfile.TarInfo(name="../evil.csv")
            bad.size = len(payload)
            tar.addfile(bad, io.BytesIO(payload))
            good = tarfile.TarInfo(name="good.csv")
            good.size = len(payload)
            tar.addfile(good, io.BytesIO(payload))

        with open_iterable(str(archive)) as source:
            rows = list(source)
        assert len(rows) == 1
        assert rows[0]["_member"] == "good.csv"


class TestTARDetection:
    def test_detect_by_extension(self):
        result = detect_file_type("fixtures/2cols6rows.tar")
        assert result["success"]
        assert result["datatype"] == TARIterable
        assert result["codec"] is None

    def test_detect_tar_gz(self):
        result = detect_file_type("fixtures/2cols6rows.tar.gz")
        assert result["success"]
        assert result["datatype"] == TARIterable

    def test_detect_by_content_magic(self, tmp_path):
        from iterable.helpers.content_detection import detect_file_type_from_content

        path = tmp_path / "noext"
        with tarfile.open(str(path), "w") as tar:
            payload = b"id\n1\n"
            info = tarfile.TarInfo(name="member.csv")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        with open(path, "rb") as f:
            result = detect_file_type_from_content(f)
        assert result is not None
        assert result[0] == "tar"
        assert result[2] == "magic_number"
