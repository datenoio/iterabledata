"""Spreadsheets (XLSX, ODS) written and read through a compression codec."""

import gzip

import pytest

from iterable import open_iterable
from iterable.codecs.gzipcodec import GZIPCodec
from iterable.convert import convert

ROWS = [{"id": str(n), "name": f"name {n}"} for n in range(300)]
# Codec extension and the module it needs.
CODECS = [("gz", "gzip"), ("bz2", "bz2"), ("xz", "lzma"), ("zst", "zstandard"), ("lz4", "lz4"), ("br", "brotli_file")]


@pytest.fixture(params=[("xlsx", "openpyxl"), ("ods", "odf")], ids=["xlsx", "ods"])
def extension(request):
    name, module = request.param
    pytest.importorskip(module)
    return name


def _write(path, rows=ROWS):
    with open_iterable(str(path), mode="w") as dest:
        dest.write_bulk(rows)


@pytest.mark.parametrize("codec, module", CODECS)
def test_round_trip(tmp_path, extension, codec, module):
    pytest.importorskip(module)
    path = tmp_path / f"data.{extension}.{codec}"
    _write(path)
    assert not path.read_bytes().startswith(b"PK")
    with open_iterable(str(path)) as source:
        assert list(source) == ROWS
        source.reset()
        assert source.read_bulk(2) == ROWS[:2]
        assert len(source.list_tables()) == 1


def test_compressed_document_equals_the_plain_one(tmp_path, extension):
    """The content of the compressed file is a document that is readable on its own."""
    path = tmp_path / f"data.{extension}.gz"
    _write(path)
    plain = tmp_path / f"plain.{extension}"
    plain.write_bytes(gzip.decompress(path.read_bytes()))
    with open_iterable(str(plain)) as source:
        assert list(source) == ROWS


@pytest.mark.parametrize("atomic", [False, True])
@pytest.mark.parametrize("codec, module", [("gz", "gzip"), ("zst", "zstandard")])
def test_convert_to_and_from(tmp_path, extension, codec, module, atomic):
    pytest.importorskip(module)
    source, sheet, result = (str(tmp_path / name) for name in ("in.csv", f"data.{extension}.{codec}", "out.csv"))
    _write(source)
    assert convert(source, sheet, atomic=atomic).rows_out == len(ROWS)
    assert convert(sheet, result, atomic=atomic).rows_out == len(ROWS)
    with open_iterable(result) as rows:
        assert list(rows) == ROWS


@pytest.mark.parametrize("codec, module", CODECS)
def test_closing_twice_keeps_the_output(tmp_path, extension, codec, module):
    pytest.importorskip(module)
    path = tmp_path / f"data.{extension}.{codec}"
    dest = open_iterable(str(path), mode="w")
    dest.write_bulk(ROWS)
    dest.close()
    content = path.read_bytes()
    dest.close()
    assert path.read_bytes() == content
    source = open_iterable(str(path))
    assert list(source) == ROWS
    source.close()
    source.close()


def test_document_that_cannot_be_built_keeps_the_old_file(tmp_path):
    exceptions = pytest.importorskip("openpyxl.utils.exceptions")
    path = tmp_path / "data.xlsx.gz"
    _write(path)
    content = path.read_bytes()
    dest = open_iterable(str(path), mode="w")
    dest.write({"id": "control character \x00"})
    with pytest.raises(exceptions.IllegalCharacterError):
        dest.close()
    assert path.read_bytes() == content


def test_failed_write_is_raised_and_can_be_repeated(tmp_path):
    pytest.importorskip("openpyxl")
    from iterable.datatypes.xlsx import XLSXIterable

    class FullDiskOnce(GZIPCodec):
        failed = None

        def open(self):
            stream = super().open()
            if self.failed is None:
                self.failed = stream

                def write(data):
                    raise OSError("No space left on device")

                stream.write = write
            return stream

    path = tmp_path / "data.xlsx.gz"
    codec = FullDiskOnce(filename=str(path), mode="w")
    dest = XLSXIterable(codec=codec, mode="w")
    dest.write_bulk(ROWS)
    with pytest.raises(OSError, match="No space left"):
        dest.close()
    assert codec.failed.closed
    dest.close()
    with open_iterable(str(path)) as source:
        assert list(source) == ROWS
