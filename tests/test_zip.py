import io
import warnings
import zipfile

import pytest
from fixdata import FIXTURES

from iterable import open_iterable
from iterable.codecs import ZIPCodec
from iterable.convert import convert
from iterable.datatypes import CSVIterable
from iterable.exceptions import ReadError, WriteNotSupportedError


class TestZIP:
    def test_fileexts(self):
        assert ZIPCodec.fileexts() == [
            "zip",
        ]

    def test_openclose(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        iterable.close()

    def test_parsesimple_readone(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.close()

    def test_parsesimple_reset(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = iterable.read()
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_next(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = next(iterable)
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = next(iterable)
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_count(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for _row in iterable:
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_parsesimple_iterateall(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        iterable.close()


def _write_zip(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members:
            archive.writestr(name, content)
    return str(path)


GTFS = [("agency.txt", "agency_id\n1\n"), ("feed/stops.txt", "stop_id\n7\n8\n")]


class TestZIPMembers:
    def test_single_file_does_not_warn(self, tmp_path):
        path = _write_zip(tmp_path / "a.csv.zip", [("a.csv", "id\n1\n")])
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with open_iterable(path) as source:
                assert list(source) == [{"id": "1"}]

    def test_unread_files_are_reported_once(self, tmp_path):
        path = _write_zip(tmp_path / "gtfs.zip", GTFS)
        with pytest.warns(UserWarning, match=r"2 files; only 'agency.txt' is read.*feed/stops.txt") as caught:
            with open_iterable(path, format="csv") as source:
                assert list(source) == [{"agency_id": "1"}]
                source.reset()
                assert list(source) == [{"agency_id": "1"}]
        assert len([w for w in caught if "ZIP archive" in str(w.message)]) == 1

    @pytest.mark.parametrize("member", ["feed/stops.txt", "stops.txt"])
    def test_member_selects_file(self, tmp_path, member):
        path = _write_zip(tmp_path / "gtfs.zip", GTFS)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with open_iterable(path, format="csv", codecargs={"member": member}) as source:
                assert list(source) == [{"stop_id": "7"}, {"stop_id": "8"}]
                source.reset()
                assert list(source) == [{"stop_id": "7"}, {"stop_id": "8"}]

    def test_member_selects_file_of_stream(self, tmp_path):
        with open(_write_zip(tmp_path / "gtfs.zip", GTFS), "rb") as stream:
            options = {"format": "csv", "codec": "zip"}
            with open_iterable(stream, iterableargs=options, codecargs={"member": "stops.txt"}) as source:
                assert list(source) == [{"stop_id": "7"}, {"stop_id": "8"}]

    def test_member_in_convert(self, tmp_path):
        path = _write_zip(tmp_path / "stops.csv.zip", GTFS)
        target = tmp_path / "stops.jsonl"
        convert(path, str(target), codecargs={"member": "stops.txt"})
        with open_iterable(str(target)) as source:
            assert list(source) == [{"stop_id": "7"}, {"stop_id": "8"}]

    def test_exact_path_wins_over_same_name_elsewhere(self, tmp_path):
        path = _write_zip(tmp_path / "a.zip", [("x/data.csv", "id\n1\n"), ("data.csv", "id\n2\n")])
        with open_iterable(path, format="csv", codecargs={"member": "data.csv"}) as source:
            assert list(source) == [{"id": "2"}]

    @pytest.mark.parametrize(
        ("member", "message"), [("nope.txt", "is not in the ZIP archive"), ("data.csv", "matches several files")]
    )
    def test_bad_member(self, tmp_path, member, message):
        path = _write_zip(tmp_path / "a.zip", [("x/data.csv", "id\n1\n"), ("y/data.csv", "id\n2\n")])
        with pytest.raises(ReadError, match=f"{message}; found: x/data.csv, y/data.csv"):
            open_iterable(path, format="csv", codecargs={"member": member})

    def test_directories_and_macos_metadata_are_not_data(self, tmp_path):
        members = [("data/", ""), ("__MACOSX/data/._a.csv", "x"), ("data/.DS_Store", "x"), ("data/a.csv", "id\n1\n")]
        path = _write_zip(tmp_path / "a.csv.zip", members)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with open_iterable(path) as source:
                assert list(source) == [{"id": "1"}]


class TestZIPWrite:
    ROWS = [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]

    @pytest.mark.parametrize("existing", [None, b"old content"])
    @pytest.mark.parametrize(("name", "member"), [("out.csv.zip", "out.csv"), ("out.jsonl.ZIP", "out.jsonl")])
    def test_write_creates_an_archive_with_one_file(self, tmp_path, name, member, existing):
        path = tmp_path / name
        if existing:
            path.write_bytes(existing)
        with open_iterable(str(path), mode="w") as destination:
            destination.write_bulk(self.ROWS)
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            assert [(i.filename, i.compress_type) for i in archive.infolist()] == [(member, zipfile.ZIP_DEFLATED)]
        with open_iterable(str(path)) as source:
            assert list(source) == self.ROWS

    def test_convert_to_zip(self, tmp_path):
        path = tmp_path / "out.csv.zip"
        convert("fixtures/2cols6rows.csv", str(path), atomic=True)
        with open_iterable(str(path)) as source:
            assert list(source) == FIXTURES

    def test_write_to_a_file_object(self):
        buffer = io.BytesIO()
        codec = ZIPCodec(fileobj=buffer, mode="wb")
        codec.open().write(b"abc")
        codec.close()
        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == {"data": b"abc"}

    def test_archive_without_files_is_an_error(self, tmp_path):
        path = tmp_path / "empty.csv.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("folder/", b"")
        with pytest.raises(ReadError, match="contains no files"):
            open_iterable(str(path))

    def test_7z_cannot_be_written_and_keeps_the_old_file(self, tmp_path):
        path = tmp_path / "out.csv.7z"
        path.write_bytes(b"old content")
        with pytest.raises(WriteNotSupportedError, match="7z"):
            open_iterable(str(path), mode="w")
        assert path.read_bytes() == b"old content"
