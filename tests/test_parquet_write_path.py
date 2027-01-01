"""Parquet writer: one Arrow conversion per batch, unchanged errors, row groups and values."""

import json

import pytest

pyarrow = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from iterable.convert import convert  # noqa: E402
from iterable.datatypes.parquet import ParquetIterable  # noqa: E402
from iterable.exceptions import WriteError  # noqa: E402


def _rows(start, count):
    return [{"id": i, "name": f"n{i}", "score": i * 0.5} for i in range(start, start + count)]


def _read(path):
    return pq.read_table(path).to_pylist()


class _CountingTable:
    """``pyarrow.Table`` stand-in that records the size of every ``from_pylist`` call."""

    def __init__(self):
        self.calls = []
        self._table = pyarrow.Table

    def from_pylist(self, records, *args, **kwargs):
        self.calls.append(len(records))
        return self._table.from_pylist(records, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._table, name)


def test_each_batch_is_converted_once(tmp_path, monkeypatch):
    counting = _CountingTable()
    monkeypatch.setattr(pyarrow, "Table", counting)
    calls = counting.calls
    path = tmp_path / "out.parquet"
    with ParquetIterable(str(path), mode="w", batch_size=4) as dest:
        for start in range(0, 20, 2):
            dest.write_bulk(_rows(start, 2))
    monkeypatch.undo()

    # The first flush infers the schema from the buffered 4 rows; every later batch once.
    assert calls == [4] + [2] * 8
    assert _read(path) == _rows(0, 20)


def test_row_group_layout(tmp_path):
    path = tmp_path / "groups.parquet"
    with ParquetIterable(str(path), mode="w", row_group_size=3) as dest:
        for start in range(0, 10, 2):
            dest.write_bulk(_rows(start, 2))
    metadata = pq.ParquetFile(path).metadata
    assert [metadata.row_group(i).num_rows for i in range(metadata.num_row_groups)] == [4, 4, 2]
    assert _read(path) == _rows(0, 10)


@pytest.mark.parametrize(
    "row_group_size, batch_size, expected",
    [(20, 10, [20] * 125), (20, 50, [50] * 50), (300, 100, [300] * 8 + [100]), (2000, 500, [2000, 500])],
)
def test_convert_row_groups_do_not_depend_on_the_schema_scan(tmp_path, row_group_size, batch_size, expected):
    """convert() makes the first batch longer to find the columns; that must not change the layout."""
    rows = [{"id": n} for n in range(2500)]
    rows[900]["late"] = "x"  # after the first batch, within the schema scan
    source, path = tmp_path / "rows.jsonl", tmp_path / "rows.parquet"
    source.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    convert(str(source), str(path), toiterableargs={"row_group_size": row_group_size}, batch_size=batch_size)
    metadata = pq.ParquetFile(path).metadata
    assert [metadata.row_group(i).num_rows for i in range(metadata.num_row_groups)] == expected
    assert _read(path) == [{"id": n, "late": "x" if n == 900 else None} for n in range(2500)]


def test_geoparquet_row_groups_and_metadata_of_convert(tmp_path):
    rows = [{"id": n, "geometry": "POINT (1 2)"} for n in range(2500)]
    source, path = tmp_path / "rows.jsonl", tmp_path / "rows.geoparquet"
    source.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    convert(str(source), str(path), toiterableargs={"row_group_size": 400, "format": "geoparquet"}, batch_size=200)
    metadata = pq.ParquetFile(path).metadata
    assert [metadata.row_group(i).num_rows for i in range(metadata.num_row_groups)] == [400] * 6 + [100]
    assert b"geo" in metadata.metadata
    assert pq.read_table(path).num_rows == 2500


def test_schema_mismatch_raises_at_the_offending_batch(tmp_path):
    path = tmp_path / "bad.parquet"
    dest = ParquetIterable(str(path), mode="w", batch_size=2)
    try:
        dest.write_bulk(_rows(0, 2))
        dest.write_bulk(_rows(2, 2))
        with pytest.raises(WriteError) as excinfo:
            dest.write_bulk([{"id": "not a number", "name": "x", "score": 1.0}])
        assert excinfo.value.error_code == "SCHEMA_ALIGNMENT_FAILED"
        dest.write_bulk(_rows(4, 2))
    finally:
        dest.close()
    assert _read(path) == _rows(0, 6)


def test_missing_and_unknown_keys_follow_the_schema(tmp_path):
    path = tmp_path / "keys.parquet"
    with ParquetIterable(str(path), mode="w", batch_size=1) as dest:
        dest.write_bulk([{"id": 1, "name": "a"}])
        with pytest.raises(WriteError, match="extra"):
            dest.write_bulk([{"name": "b", "extra": True}, {"id": 3}])
        dest.extra_fields = "ignore"
        dest.write_bulk([{"name": "b", "extra": True}, {"id": 3}])
    assert _read(path) == [{"id": 1, "name": "a"}, {"id": None, "name": "b"}, {"id": 3, "name": None}]


def test_extended_json_is_unwrapped_in_any_batch(tmp_path):
    path = tmp_path / "ext.parquet"
    with ParquetIterable(str(path), mode="w", batch_size=1) as dest:
        dest.write_bulk([{"id": {"$numberLong": "1"}, "tags": ["a"]}])
        dest.write_bulk([{"id": 2, "tags": ["b"]}])
        dest.write_bulk([{"id": {"$numberLong": "3"}, "tags": []}])
    assert _read(path) == [{"id": 1, "tags": ["a"]}, {"id": 2, "tags": ["b"]}, {"id": 3, "tags": []}]
