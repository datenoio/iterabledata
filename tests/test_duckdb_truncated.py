"""The DuckDB engine reports compressed files that are truncated. DuckDB itself reads them without an error."""

import gzip
import zlib

import pytest

pytest.importorskip("duckdb", reason="duckdb is required for the DuckDB engine")

from iterable import open_iterable  # noqa: E402
from iterable.engines import duckdb as engine  # noqa: E402
from iterable.exceptions import FormatParseError, ReadError  # noqa: E402
from iterable.ops import filter as ops_filter  # noqa: E402
from iterable.ops import inspect as ops_inspect  # noqa: E402

ROWS = 2500  # more than two batches of the engine


def _text(extension, start, end):
    if extension == "csv":
        header = "id,name\n" if start == 0 else ""
        return (header + "".join(f"{i},name{i}\n" for i in range(start, end))).encode()
    return "".join(f'{{"id": {i}, "name": "name{i}"}}\n' for i in range(start, end)).encode()


def _compress(codec, first, second):
    """Compressed data, and the part of it that decompresses to ``first``."""
    if codec == "gz":
        compressor = zlib.compressobj(wbits=31)
        start = compressor.compress(first) + compressor.flush(zlib.Z_SYNC_FLUSH)
    else:
        zstandard = pytest.importorskip("zstandard")
        compressor = zstandard.ZstdCompressor().compressobj()
        start = compressor.compress(first) + compressor.flush(zstandard.COMPRESSOBJ_FLUSH_BLOCK)
    return start + compressor.compress(second) + compressor.flush(), start


@pytest.fixture(params=["csv.gz", "csv.zst", "jsonl.gz", "jsonl.zst"])
def files(request, tmp_path):
    """A compressed file, and the same file broken off between two of its rows."""
    extension, codec = request.param.split(".")
    data, start = _compress(codec, _text(extension, 0, 2000), _text(extension, 2000, ROWS))
    complete = tmp_path / f"complete.{request.param}"
    complete.write_bytes(data)
    truncated = tmp_path / f"broken_off.{request.param}"
    truncated.write_bytes(start)
    return str(complete), str(truncated)


def _open(filename, **options):
    return open_iterable(filename, engine="duckdb", iterableargs=options)


def test_complete_file(files):
    with _open(files[0]) as source:
        assert [int(row["id"]) for row in source] == list(range(ROWS))
        assert source.totals() == ROWS


def test_truncated_file_raises_at_the_end(files):
    ids = []
    with _open(files[1]) as source, pytest.raises(FormatParseError, match="truncated"):
        for row in source:
            ids.append(int(row["id"]))
    assert ids == list(range(2000))


def test_truncated_file_raises_again(files):
    with _open(files[1]) as source:
        for _ in range(2):
            with pytest.raises(FormatParseError, match="truncated"):
                source.read_bulk(ROWS)


def test_truncated_file_totals(files):
    with _open(files[1]) as source, pytest.raises(FormatParseError, match="truncated"):
        source.totals()


# The engine refuses queries with the text "truncate", so it cannot be in the path, which has the name of the test.
@pytest.mark.parametrize("sql", ["SELECT count(*) AS n FROM '{}'", "SELECT id FROM '{}' ORDER BY id DESC"])
def test_query_of_an_incomplete_file_raises_before_the_first_row(files, sql):
    with _open(files[1], query=sql.format(files[1])) as source, pytest.raises(FormatParseError, match="truncated"):
        source.read_bulk(1)


def test_truncated_file_filter(files):
    with _open(files[1], filter="id < 5") as source, pytest.raises(FormatParseError, match="truncated"):
        source.read_bulk(100)


@pytest.mark.parametrize("on_error", ["skip", "warn"])
def test_truncated_file_on_error(files, on_error, recwarn):
    with _open(files[1], on_error=on_error) as source:
        assert len(list(source)) == 2000
        assert source.totals() == 2000
    messages = [str(warning.message) for warning in recwarn if "truncated" in str(warning.message)]
    assert len(messages) == (on_error == "warn")


def test_first_rows_are_read_without_the_check(files, monkeypatch):
    checked = []
    monkeypatch.setattr(engine, "_check_compressed_file", checked.append)
    with _open(files[0]) as source:
        source.read()
        source.read_bulk(100)
        assert checked == []
        list(source)
        source.totals()
        source.reset()
        list(source)
    assert checked == [files[0]]


@pytest.mark.parametrize("codec", ["gz", "zst"])
def test_every_cut_is_found(tmp_path, codec):
    data, _ = _compress(codec, _text("csv", 0, 20), _text("csv", 20, 40))
    path = tmp_path / f"data.csv.{codec}"
    path.write_bytes(data)
    engine._check_compressed_file(str(path))
    for size in range(1, len(data)):
        path.write_bytes(data[:size])
        with pytest.raises((EOFError, gzip.BadGzipFile)):  # one byte is not a gzip file
            engine._check_compressed_file(str(path))


def test_gzip_with_several_members(tmp_path):
    first, second = gzip.compress(_text("csv", 0, 10)), gzip.compress(_text("csv", 10, 20))
    path = tmp_path / "data.csv.gz"
    path.write_bytes(first + second)
    with _open(str(path)) as source:
        assert len(list(source)) == 20
    path.write_bytes(first + second[:5])
    with _open(str(path)) as source, pytest.raises(FormatParseError, match="truncated"):
        list(source)


def test_gzip_with_wrong_checksum(tmp_path):
    data = bytearray(gzip.compress(_text("csv", 0, 10)))
    data[-8] ^= 0xFF
    path = tmp_path / "data.csv.gz"
    path.write_bytes(data)
    with _open(str(path)) as source, pytest.raises(FormatParseError, match="CRC check failed"):
        list(source)


def test_truncated_file_of_a_pattern(tmp_path):
    data = gzip.compress(_text("csv", 0, 10))
    (tmp_path / "a.csv.gz").write_bytes(data)
    (tmp_path / "b.csv.gz").write_bytes(data)
    with engine.DuckDBEngineIterable(str(tmp_path / "*.csv.gz")) as source:
        assert source.totals() == 20
    (tmp_path / "b.csv.gz").write_bytes(data[:-4])
    with engine.DuckDBEngineIterable(str(tmp_path / "*.csv.gz")) as source:
        with pytest.raises(FormatParseError, match="b.csv.gz"):
            source.totals()


def test_count_of_truncated_file(files):
    with pytest.raises((ReadError, FormatParseError, EOFError)):  # the error of the internal engine
        ops_inspect.count(files[1], engine="duckdb")


def test_filter_of_truncated_file_gives_rows_once(files):
    ids = []
    with pytest.raises(FormatParseError, match="truncated"):
        for row in ops_filter.filter_expr(files[1], "`id` >= 0", engine="duckdb"):
            ids.append(int(row["id"]))
    assert ids == list(range(2000))
