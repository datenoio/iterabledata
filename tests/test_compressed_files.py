"""A compressed file gives the same records as the plain one, also after ``reset()``."""

import bz2
import gzip
import io
import lzma
import zipfile

import pytest

from iterable import open_iterable


def _zip(data: bytes) -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as target:
        target.writestr("data", data)
    return archive.getvalue()


def _zstd(data: bytes) -> bytes:
    return pytest.importorskip("zstandard").ZstdCompressor().compress(data)


COMPRESS = {"gz": gzip.compress, "bz2": bz2.compress, "xz": lzma.compress, "zst": _zstd, "zip": _zip}

# Formats that seek in the file: from its end, or back to its start after a look at the first bytes.
SEEKING = [
    ("2cols6rows.arrow", "pyarrow"),
    ("2cols6rows.avro", "avro"),
    ("2cols6rows.parquet", "pyarrow"),
    ("2cols6rows.geoparquet", "pyarrow"),
    ("2cols6rows.orc", "pyarrow.orc"),
    ("2cols6rows_array.json", None),
    ("2cols6rows_tag.json", None),
    ("2cols6rows.geojson", None),
    ("2cols6rows_array.jsonld", None),
    ("2cols6rows_graph.jsonld", None),
    ("sample.czml", None),
    ("sample.asc", None),
    ("sample.e00", None),
]
# Formats whose readers did not support compressed files.
READERS = [("sample.kmz", "lxml"), ("sample.reference.fa", None), ("2cols6rows.xls", "xlrd")]


def _assert_same_records(tmp_path, name, codec):
    plain = f"fixtures/{name}"
    with open_iterable(plain) as source:
        expected = list(source)
    assert expected
    path = tmp_path / f"{name}.{codec}"
    with open(plain, "rb") as source:
        path.write_bytes(COMPRESS[codec](source.read()))
    with open_iterable(str(path)) as source:
        assert list(source) == expected
        source.reset()
        assert list(source) == expected


@pytest.mark.parametrize("name, module", SEEKING, ids=[name for name, _ in SEEKING])
def test_zstandard_file_of_a_seeking_format(tmp_path, name, module):
    if module:
        pytest.importorskip(module)
    _assert_same_records(tmp_path, name, "zst")


@pytest.mark.parametrize("codec", sorted(COMPRESS))
@pytest.mark.parametrize("name, module", READERS, ids=[name for name, _ in READERS])
def test_compressed_file(tmp_path, name, module, codec):
    if module:
        pytest.importorskip(module)
    _assert_same_records(tmp_path, name, codec)


@pytest.mark.parametrize("codec", sorted(COMPRESS))
def test_compressed_fastq(tmp_path, codec):
    path = tmp_path / f"reads.fq.{codec}"
    path.write_bytes(COMPRESS[codec](b"@r1 first\nAC\n+\n!!\n@r2\nGT\n+\n##\n"))
    expected = [
        {"id": "r1", "description": "first", "sequence": "AC", "quality": "!!"},
        {"id": "r2", "description": "", "sequence": "GT", "quality": "##"},
    ]
    with open_iterable(str(path)) as source:
        assert list(source) == expected
        source.reset()
        assert list(source) == expected


def test_damaged_kmz_in_a_compressed_file(tmp_path):
    pytest.importorskip("lxml")
    path = tmp_path / "broken.kmz.gz"
    path.write_bytes(gzip.compress(b"not a ZIP archive"))
    with pytest.raises(ValueError, match="broken.kmz.gz"):
        open_iterable(str(path))
