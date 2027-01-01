"""Lance datasets are read and written at exactly the path the caller gives."""

from __future__ import annotations

import json

import pytest

lance = pytest.importorskip("lance", reason="pylance is required for Lance support")
if not hasattr(lance, "write_dataset"):
    pytest.skip("the imported 'lance' module is not pylance", allow_module_level=True)

import pyarrow as pa  # noqa: E402

from iterable import open_iterable  # noqa: E402
from iterable.convert import convert  # noqa: E402
from iterable.convert.batch import BatchSelection  # noqa: E402
from iterable.datatypes.lance import LanceIterable  # noqa: E402

ROWS = [{"id": 1, "name": "alpha"}, {"id": 2, "name": "beta"}, {"id": 3, "name": "gamma"}]
OTHER_ROWS = [{"id": 9, "name": "other"}]


def _write(path, rows=ROWS):
    lance.write_dataset(pa.Table.from_pylist(rows), str(path))


def _read(path, **kwargs):
    with open_iterable(path, **kwargs) as source:
        return list(source)


@pytest.fixture
def jsonl(tmp_path):
    path = tmp_path / "source.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in ROWS), encoding="utf-8")
    return path


class TestLancePath:
    @pytest.mark.parametrize("atomic", [False, True])
    def test_convert_round_trip(self, tmp_path, jsonl, atomic):
        target = tmp_path / "data.lance"

        result = convert(str(jsonl), str(target), atomic=atomic)

        assert result.rows_out == len(ROWS)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["data.lance", "source.jsonl"]
        assert lance.dataset(str(target)).to_table().to_pylist() == ROWS
        assert _read(str(target)) == ROWS

        back = tmp_path / "back.jsonl"
        convert(str(target), str(back))
        assert [json.loads(line) for line in back.read_text(encoding="utf-8").splitlines()] == ROWS

    def test_write_modes_use_the_same_path(self, tmp_path):
        target = tmp_path / "data.lance"
        for write_mode in ("create", "append"):
            with open_iterable(str(target), mode="w", iterableargs={"write_mode": write_mode}) as dest:
                dest.write_bulk(ROWS)

        assert [p.name for p in tmp_path.iterdir()] == ["data.lance"]
        assert _read(str(target)) == ROWS + ROWS

    def test_batches_after_the_first_use_the_same_path(self, tmp_path):
        target = tmp_path / "data.lance"
        with open_iterable(str(target), mode="w", iterableargs={"batch_size": 1}) as dest:
            dest.write_bulk(ROWS[:1])
            dest.write_bulk(ROWS[1:])

        assert [p.name for p in tmp_path.iterdir()] == ["data.lance"]
        assert _read(str(target)) == ROWS

    def test_path_without_the_suffix_is_kept(self, tmp_path):
        target = tmp_path / "data"
        with open_iterable(str(target), mode="w", format="lance") as dest:
            dest.write_bulk(ROWS)

        assert [p.name for p in tmp_path.iterdir()] == ["data"]
        assert _read(str(target), format="lance") == ROWS

    @pytest.mark.parametrize("as_path", [str, lambda p: p], ids=["str", "pathlib"])
    def test_read_dataset_written_by_lance(self, tmp_path, as_path):
        target = tmp_path / "data.lance"
        _write(target)

        assert _read(as_path(target)) == ROWS

    @pytest.mark.parametrize("stored_as", ["data.lance", "data"])
    def test_totals_tables_and_native_batches(self, tmp_path, stored_as):
        _write(tmp_path / stored_as)

        with open_iterable(str(tmp_path / "data.lance")) as source:
            assert source.totals() == len(ROWS)
            assert source.list_tables() is None
            selection = BatchSelection(columns=["id"], batch_size=2)
            assert list(source.read_batches(selection)) == [[{"id": 1}, {"id": 2}], [{"id": 3}]]


class TestLanceOldName:
    """Up to 1.2.0 ``data.lance`` was written to a directory named ``data``."""

    def test_read_falls_back_to_the_old_name(self, tmp_path):
        _write(tmp_path / "data")
        target = str(tmp_path / "data.lance")

        assert _read(target) == ROWS
        assert list(LanceIterable(target)) == ROWS
        with open_iterable(target) as source:
            first = source.read()
            source.reset()
            assert source.read() == first == ROWS[0]

    def test_exact_path_wins(self, tmp_path):
        _write(tmp_path / "data", OTHER_ROWS)
        _write(tmp_path / "data.lance")

        assert _read(str(tmp_path / "data.lance")) == ROWS

    def test_write_leaves_the_old_dataset_alone(self, tmp_path):
        _write(tmp_path / "data", OTHER_ROWS)
        target = str(tmp_path / "data.lance")
        with open_iterable(target, mode="w") as dest:
            dest.write_bulk(ROWS)

        assert _read(target) == ROWS
        assert lance.dataset(str(tmp_path / "data")).to_table().to_pylist() == OTHER_ROWS

    @pytest.mark.parametrize("neighbour", [None, "file", "directory"])
    def test_missing_dataset(self, tmp_path, neighbour):
        if neighbour == "file":
            (tmp_path / "data").write_text("not a dataset", encoding="utf-8")
        elif neighbour == "directory":
            (tmp_path / "data").mkdir()
        target = str(tmp_path / "data.lance")

        with pytest.raises(FileNotFoundError, match="data.lance"):
            open_iterable(target)
        with pytest.raises(FileNotFoundError, match="data.lance"):
            LanceIterable(target)
