"""Cloud URLs through ``open_iterable()``: text, codecs, closing and refused formats.

``fsspec`` is replaced by a small object store in memory, so these tests need neither the
package nor a network. Like S3, the store creates an object when its stream is closed, and its
write streams cannot seek.
"""

import gzip
import io
import sys
import types
from pathlib import Path

import pytest

from iterable import open_iterable
from iterable.convert import convert
from iterable.exceptions import FormatNotSupportedError, ReadError
from iterable.helpers.open_iterable import CLOUD_STORAGE_SCHEMES
from iterable.helpers.utils import rowincount

FIXTURES = Path(__file__).parent / "fixtures"

# Modules that the codecs and formats used below need, besides the standard library.
REQUIRES = {
    ".br": "brotli_file",
    ".lz4": "lz4",
    ".lzo": "lzo",
    ".snappy": "snappy",
    ".zst": "zstandard",
    ".ods": "odf",
    ".parquet": "pyarrow",
    ".toml": "tomli_w",
    ".vcf": "vobject",
    ".xlsx": "openpyxl",
    ".yaml": "yaml",
}


def require_for(name):
    for suffix in Path(name).suffixes:
        if suffix in REQUIRES:
            pytest.importorskip(REQUIRES[suffix])


class DownloadStream(io.IOBase):
    """Binary read stream with the methods of an fsspec file (there is no ``read1``)."""

    def __init__(self, data):
        self._data = io.BytesIO(data)

    def readable(self):
        return True

    def seekable(self):
        return True

    def read(self, size=-1):
        return self._data.read(size)

    def seek(self, offset, whence=0):
        return self._data.seek(offset, whence)

    def tell(self):
        return self._data.tell()


class UploadStream(io.IOBase):
    """Binary write stream that creates the object when it is closed."""

    def __init__(self, store, path):
        self._store = store
        self._path = path
        self._data = io.BytesIO()

    def writable(self):
        return True

    def write(self, data):
        return self._data.write(data)

    def tell(self):
        return self._data.tell()

    def close(self):
        if self.closed:
            return
        super().close()
        if self._store.upload_error is not None:
            raise self._store.upload_error
        self._store.objects[self._path] = self._data.getvalue()


class ObjectStore:
    """Stands in for the ``fsspec`` module."""

    def __init__(self):
        self.objects = {}
        self.streams = []
        self.upload_error = None

    def open(self, url, mode="rb", **storage_options):
        return types.SimpleNamespace(open=lambda: self._open(url, mode))

    def _open(self, url, mode):
        if mode == "wb":
            stream = UploadStream(self, url)
        elif url in self.objects:
            stream = DownloadStream(self.objects[url])
        else:
            # fsspec raises it with the path only.
            raise FileNotFoundError(url)
        self.streams.append(stream)
        return stream

    def all_closed(self):
        return all(stream.closed for stream in self.streams)


@pytest.fixture
def store(monkeypatch):
    store = ObjectStore()
    module = types.ModuleType("fsspec")
    module.open = store.open
    monkeypatch.setitem(sys.modules, "fsspec", module)
    monkeypatch.setitem(sys.modules, "s3fs", types.ModuleType("s3fs"))
    return store


def read_all(source, **kwargs):
    with open_iterable(source, **kwargs) as it:
        return list(it)


class TestRead:
    @pytest.mark.parametrize(
        "name",
        [
            "2cols3rows.xyz",
            "2cols6rows.csv",
            "2cols6rows.geojsonl",
            "2cols6rows.ltsv",
            "2cols6rows.toml",
            "2cols6rows_array.jsonld",
            "2cols6rows_flat.jsonl",
            "2cols6rows_flat.yaml",
            "2cols6rows_test.csvw",
            "ru_cp1251_comma.csv",
            "ru_utf8_semicolon.csv",
            "sample.asc",
            "sample.bed",
            "sample.cif",
            "sample.e00",
            "sample.gff3",
            "sample.pdb",
            "sample.reference.fa",
            "sample.vcard.vcf",
            "test_annotated.csv",
            "test_ilp.ilp",
        ],
    )
    def test_text_format(self, store, name):
        require_for(name)
        store.objects["s3://b/" + name] = (FIXTURES / name).read_bytes()
        expected = read_all(str(FIXTURES / name))
        assert expected
        assert read_all("s3://b/" + name) == expected
        assert store.all_closed()

    @pytest.mark.parametrize(
        "name",
        [
            "2cols6rows.csv.br",
            "2cols6rows.csv.bz2",
            "2cols6rows.csv.gz",
            "2cols6rows.csv.lz4",
            "2cols6rows.csv.lzo",
            "2cols6rows.csv.snappy",
            "2cols6rows.csv.xz",
            "2cols6rows.csv.zip",
            "2cols6rows.csv.zst",
            "2cols6rows_flat.jsonl.br",
            "ru_cp1251_comma.csv.gz",
            "ru_utf8_semicolon.csv.zst",
            "sample.gff3.gz",
        ],
    )
    def test_compressed(self, store, name):
        """Detecting the CSV encoding reads the data once; it has to be read again after that."""
        require_for(name)
        store.objects["s3://b/" + name] = (FIXTURES / name).read_bytes()
        expected = read_all(str(FIXTURES / name))
        assert expected
        assert read_all("s3://b/" + name) == expected
        assert store.all_closed()

    def test_7z(self, store, tmp_path):
        py7zr = pytest.importorskip("py7zr", minversion="1.0")
        with py7zr.SevenZipFile(tmp_path / "x.csv.7z", "w") as archive:
            archive.write(FIXTURES / "2cols6rows.csv", "2cols6rows.csv")
        store.objects["s3://b/x.csv.7z"] = (tmp_path / "x.csv.7z").read_bytes()
        assert read_all("s3://b/x.csv.7z") == read_all(str(FIXTURES / "2cols6rows.csv"))
        assert store.all_closed()

    def test_binary_format_gets_the_stream_itself(self, store):
        pytest.importorskip("pyarrow")
        store.objects["s3://b/x.parquet"] = (FIXTURES / "2cols6rows.parquet").read_bytes()
        assert read_all("s3://b/x.parquet") == read_all(str(FIXTURES / "2cols6rows.parquet"))
        assert store.all_closed()

    @pytest.mark.parametrize("compress", [None, gzip.compress])
    def test_tsv_is_tab_separated(self, store, compress):
        data = b"id\tname\n1\ta,b\n"
        url = "s3://b/x.tsv" + (".gz" if compress else "")
        store.objects[url] = compress(data) if compress else data
        assert read_all(url) == [{"id": "1", "name": "a,b"}]

    @pytest.mark.parametrize("name", ["2cols6rows.csv", "2cols6rows.csv.gz", "2cols6rows_flat.jsonl"])
    def test_reset(self, store, name):
        store.objects["s3://b/" + name] = (FIXTURES / name).read_bytes()
        with open_iterable("s3://b/" + name) as it:
            first = list(it)
            it.reset()
            assert list(it) == first
            it.reset()
            assert it.read_bulk(2) == first[:2]

    @pytest.mark.parametrize("name", ["x.csv", "x.csv.gz", "x.jsonl", "x.ltsv"])
    def test_totals_while_iterating_keeps_the_rows(self, store, name):
        lines = {
            "csv": ["id", *(str(i) for i in range(3000))],
            "jsonl": [f'{{"id": {i}}}' for i in range(3000)],
            "ltsv": [f"id:{i}" for i in range(3000)],
        }[name.split(".")[1]]
        data = ("\n".join(lines) + "\n").encode()
        store.objects["s3://b/" + name] = gzip.compress(data) if name.endswith(".gz") else data
        with open_iterable("s3://b/" + name) as it:
            rows = iter(it)
            next(rows)
            assert it.totals() == 3000
            assert len(list(rows)) == 2999

    def test_shared_extension_is_detected_from_the_content(self, store):
        """A genomic VCF was read as vCards. It is refused now: pysam needs a file."""
        store.objects["s3://b/x.vcf"] = (FIXTURES / "sample.genomic.vcf").read_bytes()
        with pytest.raises((ImportError, ValueError), match="pysam|requires a filename"):
            open_iterable("s3://b/x.vcf")
        assert store.all_closed()

    def test_missing_object(self, store):
        for url in ("s3://b/none.csv", "s3://b/credentials.csv"):
            with pytest.raises(FileNotFoundError, match="File not found in cloud storage"):
                open_iterable(url)

    def test_stream_is_closed_when_opening_fails(self, store):
        store.objects["s3://b/x.csv"] = b"id\n1\n"
        store.objects["s3://b/x.unknown"] = b"\x00\x01"
        with pytest.raises(ValueError, match="skip_rows"):
            open_iterable("s3://b/x.csv", iterableargs={"skip_rows": -1})
        with pytest.raises(FormatNotSupportedError):
            open_iterable("s3://b/x.unknown")
        assert len(store.streams) == 2
        assert store.all_closed()


ROWS = [{"id": "1", "name": 'Ünï, "q"'}, {"id": "2", "name": "b"}]


class TestWrite:
    @pytest.mark.parametrize(
        "ext",
        ["csv", "json", "jsonl", "ltsv", "psv", "toml", "tsv", "xyz", "yaml", "parquet"],
    )
    def test_same_bytes_as_a_local_file(self, store, tmp_path, ext):
        require_for("x." + ext)
        rows = [{"element": "H", "x": 0.0, "y": 1.0, "z": 2.0}] if ext == "xyz" else ROWS
        local = tmp_path / f"x.{ext}"
        for target in (str(local), f"s3://b/x.{ext}"):
            with open_iterable(target, mode="w", iterableargs={"keys": list(rows[0])}) as it:
                it.write_bulk([dict(row) for row in rows])
        assert store.objects[f"s3://b/x.{ext}"] == local.read_bytes()
        assert store.all_closed()

    @pytest.mark.parametrize("codec", ["br", "bz2", "gz", "lz4", "lzo", "snappy", "xz", "zst"])
    @pytest.mark.parametrize("ext", ["csv", "jsonl", "ods", "xlsx"])
    def test_compressed(self, store, ext, codec):
        url = f"s3://b/x.{ext}.{codec}"
        require_for(url)
        with open_iterable(url, mode="w", iterableargs={"keys": ["id", "name"]}) as it:
            for row in ROWS:
                it.write(row)
        assert store.all_closed()
        assert read_all(url) == ROWS

    def test_object_exists_after_close(self, store):
        it = open_iterable("s3://b/x.jsonl", mode="w")
        it.write({"id": 1})
        assert store.objects == {}
        it.close()
        assert read_all("s3://b/x.jsonl") == [{"id": 1}]
        it.close()

    def test_no_rows_give_an_empty_object(self, store):
        with open_iterable("s3://b/x.jsonl", mode="w"):
            pass
        assert store.objects == {"s3://b/x.jsonl": b""}

    @pytest.mark.parametrize(
        "name", ["x.csv", "x.json", "x.jsonl", "x.csv.gz", "x.jsonl.bz2", "x.jsonl.xz", "x.csv.zst", "x.parquet"]
    )
    def test_upload_error_reaches_the_caller(self, store, name):
        require_for(name)
        store.upload_error = PermissionError("upload denied")
        it = open_iterable("s3://b/" + name, mode="w", iterableargs={"keys": ["id"]})
        it.write({"id": "1"})
        with pytest.raises(PermissionError, match="upload denied"):
            it.close()
        assert store.all_closed()

    def test_convert_between_urls(self, store):
        store.objects["s3://b/in.csv"] = (FIXTURES / "2cols6rows.csv").read_bytes()
        result = convert("s3://b/in.csv", "s3://b/out.jsonl.gz", silent=True)
        assert (result.rows_out, result.errors) == (6, [])
        assert read_all("s3://b/out.jsonl.gz") == read_all(str(FIXTURES / "2cols6rows.csv"))
        assert store.all_closed()


class TestRefusedWrite:
    """A format that refuses the stream leaves no object and does not replace an existing one."""

    @pytest.mark.parametrize(
        ("ext", "module"),
        [
            ("sqlite", None),
            ("mbox", None),
            ("delta", "deltalake"),
            ("gpkg", "fiona"),
            ("lance", "lance"),
            ("npy", "numpy"),
            ("shp", "shapefile"),
            ("zarr", "zarr"),
        ],
    )
    def test_format_without_stream_support(self, store, ext, module):
        if module is not None:
            pytest.importorskip(module)
        store.objects["s3://b/old." + ext] = b"keep"
        for name in ("new", "old"):
            with pytest.raises(Exception, match="(?i)requires|stream"):
                with open_iterable(f"s3://b/{name}.{ext}", mode="w") as it:
                    it.write({"id": 1})
        # A stream that was opened would create the object when it is garbage-collected.
        assert store.streams == []
        assert store.objects == {"s3://b/old." + ext: b"keep"}

    def test_other_reasons(self, store):
        store.objects["s3://b/x.csv"] = b"keep"
        with pytest.raises(FormatNotSupportedError):
            open_iterable("s3://b/x.unknown", mode="w")
        with pytest.raises(ValueError, match="does not support cloud storage"):
            open_iterable("s3://b/x.csv", mode="w", engine="duckdb")
        with pytest.raises(ValueError, match="skip_rows"):
            open_iterable("s3://b/x.csv", mode="w", iterableargs={"skip_rows": -1})
        assert store.objects == {"s3://b/x.csv": b"keep"}
        assert store.streams == []


class TestCallerStreams:
    """Streams that the caller opened are not closed, and codecs read them from where they were."""

    def test_plain_stream_stays_open(self):
        stream = io.BytesIO(b'{"id": 1}\n')
        assert read_all(stream, format="jsonl") == [{"id": 1}]
        assert not stream.closed

    @pytest.mark.parametrize("codec", ["gz", "bz2", "xz", "zst", "lz4", "br", "snappy", "lzo"])
    def test_stream_under_a_codec_stays_open(self, codec):
        require_for("x." + codec)
        stream = io.BytesIO()
        with open_iterable(stream, mode="w", iterableargs={"format": "csv", "codec": codec, "keys": ["id"]}) as it:
            it.write({"id": "1"})
        assert not stream.closed
        stream.seek(0)
        assert read_all(stream, iterableargs={"format": "csv", "codec": codec}) == [{"id": "1"}]
        assert not stream.closed

    def test_codec_starts_again_at_the_initial_position(self):
        stream = io.BytesIO(b"HEADER" + gzip.compress(b"id\n1\n"))
        stream.seek(6)
        with open_iterable(stream, iterableargs={"format": "csv", "codec": "gz"}) as it:
            assert list(it) == [{"id": "1"}]
            it.reset()
            assert list(it) == [{"id": "1"}]

    def test_codec_over_a_stream_that_cannot_go_back(self):
        """Reading nothing without an error is not an option."""

        class ForwardOnly(io.BytesIO):
            def seekable(self):
                return False

            def seek(self, *args):
                raise io.UnsupportedOperation("seek")

        stream = ForwardOnly(gzip.compress(b'{"id": 1}\n'))
        with open_iterable(stream, iterableargs={"format": "jsonl", "codec": "gz"}) as it:
            assert list(it) == [{"id": 1}]
            with pytest.raises(ReadError, match="Cannot reset"):
                it.reset()


def test_rowincount_of_a_text_file_that_is_being_iterated(tmp_path):
    path = tmp_path / "x.txt"
    path.write_text("".join(f"{i}\n" for i in range(5000)))
    with open(path) as f:
        next(f)
        assert rowincount(fileobj=f) == 5000
        assert next(f) == "1\n"
        assert len(list(f)) == 4998


class TestFsspecMemoryFilesystem:
    """The same with the real ``fsspec`` package."""

    @pytest.mark.parametrize("name", ["x.csv", "x.csv.gz", "x.jsonl", "x.jsonl.gz", "x.tsv"])
    def test_round_trip(self, monkeypatch, name):
        fsspec = pytest.importorskip("fsspec")
        monkeypatch.setitem(CLOUD_STORAGE_SCHEMES, "memory", "fsspec")
        url = f"memory://iterabledata-test/{name}"
        try:
            with open_iterable(url, mode="w", iterableargs={"keys": ["id", "name"]}) as it:
                it.write_bulk(ROWS)
            assert read_all(url) == ROWS
        finally:
            fsspec.filesystem("memory").rm("/iterabledata-test", recursive=True)
