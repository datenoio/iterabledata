"""``pipeline(atomic=True)`` for destinations stored as a directory.

The flow is tested with a small writer that needs no optional library; Lance, Delta and Paimon keep
the path in different places, so each is tested too when it is installed.
"""

import json
import os

import pytest

from iterable import open_iterable
from iterable.base import BaseFileIterable
from iterable.exceptions import WriteError
from iterable.pipeline import pipeline

try:
    import lance
except ImportError:
    lance = None


class DirectoryWriter(BaseFileIterable):
    """Buffered writer of a directory. Like Delta, it adds to a directory that exists."""

    def __init__(self, filename, write_mode="append", fail_on_close=False):
        super().__init__(filename, noopen=True, mode="w")
        self.write_mode = write_mode
        self.fail_on_close = fail_on_close
        self.rows = []

    @staticmethod
    def id():
        return "delta"

    @staticmethod
    def is_flatonly():
        return True

    def read(self, skip_empty=True):
        raise NotImplementedError

    def read_bulk(self, num=10):
        raise NotImplementedError

    def write(self, record):
        self.rows.append(record["id"])

    def write_bulk(self, records):
        self.rows.extend(record["id"] for record in records)

    def close(self):
        rows, self.rows = self.rows, []
        if not rows:
            return
        os.makedirs(self.filename, exist_ok=True)
        part = os.path.join(self.filename, f"part-{len(os.listdir(self.filename))}")
        with open(part, "w") as f:
            json.dump(rows, f)
        self.write_mode = "append"
        if self.fail_on_close:
            raise OSError("disk full")


def make_table(path, rows):
    path.mkdir()
    (path / "part-0").write_text(json.dumps(rows))
    return path


def read_table(path):
    return sorted(row for part in path.iterdir() for row in json.loads(part.read_text()))


def names(path):
    return sorted(p.name for p in path.iterdir())


def keep(record, state):
    return record


def fail_on_last(record, state):
    if record["id"] == 3:
        raise ValueError("bad record")
    return record


@pytest.fixture
def source(tmp_path):
    (tmp_path / "s.jsonl").write_text('{"id": 2}\n{"id": 3}\n')
    with open_iterable(str(tmp_path / "s.jsonl")) as it:
        yield it


@pytest.fixture(params=[True, False], ids=["reset", "no-reset"])
def reset(request):
    return request.param


class TestDirectoryDestination:
    def test_leftover_rows_never_reach_the_target(self, tmp_path, source):
        make_table(tmp_path / "t.delta.tmp", [1])
        pipeline(source, DirectoryWriter(str(tmp_path / "t.delta")), keep, atomic=True)
        assert names(tmp_path) == ["s.jsonl", "t.delta", "t.delta.tmp"]
        assert read_table(tmp_path / "t.delta") == [2, 3]

    def test_existing_target_is_rejected_before_processing(self, tmp_path, source):
        target = make_table(tmp_path / "t.delta", [1])

        def never(record, state):
            raise AssertionError("no record may be processed")

        with pytest.raises(FileExistsError, match="'write_mode': 'overwrite'"):
            pipeline(source, DirectoryWriter(str(target)), never, atomic=True)
        assert names(tmp_path) == ["s.jsonl", "t.delta"]
        assert read_table(target) == [1]

    def test_overwrite_replaces_the_target(self, tmp_path, source):
        target = make_table(tmp_path / "t.delta", [1])
        pipeline(source, DirectoryWriter(str(target), write_mode="overwrite"), keep, atomic=True)
        assert names(tmp_path) == ["s.jsonl", "t.delta"]
        assert read_table(target) == [2, 3]

    def test_trailing_separator(self, tmp_path, source):
        pipeline(source, DirectoryWriter(str(tmp_path / "t.delta") + "/"), keep, atomic=True)
        assert names(tmp_path) == ["s.jsonl", "t.delta"]
        assert read_table(tmp_path / "t.delta") == [2, 3]

    def test_failed_record_keeps_the_target(self, tmp_path, source):
        target = make_table(tmp_path / "t.delta", [1])
        destination = DirectoryWriter(str(target), write_mode="overwrite")
        with pytest.raises(ValueError, match="bad record"):
            pipeline(source, destination, fail_on_last, atomic=True, batch_size=1)
        assert names(tmp_path) == ["s.jsonl", "t.delta"]
        assert read_table(target) == [1]

    def test_failed_close_keeps_the_target(self, tmp_path, source):
        target = make_table(tmp_path / "t.delta", [1])
        destination = DirectoryWriter(str(target), write_mode="overwrite", fail_on_close=True)
        with pytest.raises(WriteError, match="disk full"):
            pipeline(source, destination, keep, atomic=True)
        assert names(tmp_path) == ["s.jsonl", "t.delta"]
        assert read_table(target) == [1]


@pytest.mark.skipif(not hasattr(lance, "write_dataset"), reason="requires pylance")
def test_lance_destination(tmp_path, source, reset):
    target = str(tmp_path / "t.lance")

    def rows():
        return sorted(row["id"] for row in lance.dataset(target).to_table().to_pylist())

    def run(process=keep, **args):
        destination = open_iterable(target, mode="w", iterableargs=args)
        source.reset()
        pipeline(source, destination, process, atomic=True, reset_iterables=reset, batch_size=1)

    run()
    assert rows() == [2, 3]
    with pytest.raises(FileExistsError, match="overwrite"):
        run()
    with pytest.raises(ValueError, match="bad record"):
        run(fail_on_last, write_mode="overwrite")
    with pytest.raises(WriteError):
        run(lambda record, state: {"id": "text"} if record["id"] == 3 else record, write_mode="overwrite")
    assert rows() == [2, 3]
    run(lambda record, state: {"id": record["id"] * 10}, write_mode="overwrite")
    assert rows() == [20, 30]
    assert names(tmp_path) == ["s.jsonl", "t.lance"]


@pytest.mark.parametrize(
    "library, name, args",
    [
        ("deltalake", "t.delta", {"format": "delta"}),
        ("pypaimon", "warehouse", {"format": "paimon", "database": "d", "table": "t", "create_table": True}),
    ],
)
def test_table_destination(tmp_path, source, reset, library, name, args):
    pytest.importorskip(library)
    pytest.importorskip("pyarrow")
    target = str(tmp_path / name)

    def run():
        destination = open_iterable(target, mode="w", iterableargs=dict(args))
        source.reset()
        pipeline(source, destination, keep, atomic=True, reset_iterables=reset)
        assert destination.filename == target
        destination.close()

    run()
    with pytest.raises(FileExistsError, match="atomic=False"):
        run()
    with open_iterable(target, iterableargs=dict(args)) as it:
        assert sorted(row["id"] for row in it) == [2, 3]
    assert names(tmp_path) == sorted(["s.jsonl", name])


@pytest.mark.parametrize("library, name", [("sqlite3", "t.sqlite"), ("duckdb", "t.duckdb")])
def test_open_database_is_not_replaced_by_an_empty_file(tmp_path, source, library, name):
    """Without a reset the writer stays connected to the original file."""
    connect = pytest.importorskip(library).connect
    target = str(tmp_path / name)
    connection = connect(target)
    connection.execute("CREATE TABLE other AS SELECT 1 AS id")
    connection.commit()
    connection.close()

    destination = open_iterable(target, mode="w", iterableargs={"table": "t"})
    pipeline(source, destination, keep, atomic=True, reset_iterables=False)

    connection = connect(target)
    assert connection.execute("SELECT id FROM other").fetchall() == [(1,)]
    assert sorted(connection.execute("SELECT CAST(id AS INTEGER) FROM t").fetchall()) == [(2,), (3,)]
    connection.close()
    assert names(tmp_path) == ["s.jsonl", name]
