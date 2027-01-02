"""Tests for ingests that fail part way, without a live server.

SQLite and DuckDB run for real. The other SQL backends get a stub driver that keeps rows only when they are
committed, and that rejects a repeated "id" as a primary key does. MongoDB gets a mocked client.
"""

from __future__ import annotations

import importlib
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from iterable import ingest

DB_URLS = {
    "postgresql": "postgresql://localhost/db",
    "mysql": "mysql://localhost/db",
    "mssql": "mssql://localhost/db",
    "clickhouse": "clickhouse://localhost/db",
}

# Backends that run for real, on a file, and their drivers
FILE_BACKENDS = {"sqlite": "sqlite3", "duckdb": "duckdb"}


class StubConnection:
    """A DB-API connection, with the methods of a psycopg connection and a ClickHouse client added."""

    def __init__(self):
        self.queries = []
        self.pending = []
        self.stored = []
        self.closed = False

    def cursor(self):
        return StubCursor(self)

    def executemany(self, query, params_seq):
        self.queries.append(" ".join(query.split()))
        for params in params_seq:
            if params[0] in self.stored + self.pending:
                raise RuntimeError(f"duplicate key: {params[0]}")
            self.pending.append(params[0])

    def insert(self, table, data, column_names):
        # ClickHouse has no transactions: it stores the block or rejects it
        try:
            self.executemany(f"INSERT INTO {table}", data)
        except RuntimeError:
            self.pending = []
            raise
        self.commit()

    def commit(self):
        self.stored += self.pending
        self.pending = []

    def close(self):
        self.closed = True


class StubCursor:
    def __init__(self, connection):
        self.executemany = connection.executemany

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def close(self):
        pass


class SQLiteConnection(sqlite3.Connection):
    closed = False

    def close(self):
        self.closed = True
        super().close()


class DuckDBConnection:
    """A real DuckDB connection, which cannot be subclassed, that records its batches and that it was closed."""

    def __init__(self, connection):
        self.connection = connection
        self.batches = []
        self.closed = False

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def executemany(self, query, params_seq):
        self.batches.append([params[0] for params in params_seq])
        return self.connection.executemany(query, params_seq)

    def close(self):
        self.closed = True
        self.connection.close()


class Backend:
    """A backend under test: runs ``to_db()`` and gives the stored ids and the connection that was opened."""

    def __init__(self, dbtype, db_url):
        self.dbtype = dbtype
        self.db_url = db_url
        self.connection = None

    def to_db(self, rows, **kwargs):
        return ingest.to_db(rows, db_url=self.db_url, table="users", dbtype=self.dbtype, **kwargs)

    @property
    def stored(self):
        if self.dbtype not in FILE_BACKENDS:
            return self.connection.stored
        reader = importlib.import_module(FILE_BACKENDS[self.dbtype]).connect(self.db_url)
        try:
            return [row_id for (row_id,) in reader.execute("SELECT id FROM users ORDER BY id").fetchall()]
        finally:
            reader.close()


def make_backend(dbtype, monkeypatch, tmp_path):
    module = importlib.import_module(f"iterable.ingest.{dbtype}")
    if dbtype == "sqlite":
        backend = Backend(dbtype, str(tmp_path / "test.db"))
        connection = sqlite3.connect(backend.db_url)
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        connection.close()

        def connect(path):
            backend.connection = SQLiteConnection(path)
            return backend.connection

        monkeypatch.setattr(module, "sqlite3", SimpleNamespace(connect=connect))
        return backend

    if dbtype == "duckdb":
        duckdb = pytest.importorskip("duckdb")
        backend = Backend(dbtype, str(tmp_path / "test.duckdb"))
        with duckdb.connect(backend.db_url) as connection:
            connection.execute("CREATE TABLE users (id BIGINT PRIMARY KEY, name VARCHAR)")

        def connect(path):
            backend.connection = DuckDBConnection(duckdb.connect(path))
            return backend.connection

        monkeypatch.setattr(module, "duckdb", SimpleNamespace(connect=connect))
        return backend

    backend = Backend(dbtype, DB_URLS[dbtype])

    def connect(*args, **kwargs):
        backend.connection = StubConnection()
        return backend.connection

    drivers = {
        "postgresql": ("psycopg", SimpleNamespace(connect=connect)),
        "mysql": ("mysql", SimpleNamespace(connector=SimpleNamespace(connect=connect))),
        "mssql": ("pyodbc", SimpleNamespace(connect=connect)),
        "clickhouse": ("clickhouse_connect", SimpleNamespace(get_client=connect)),
    }
    monkeypatch.setattr(module, *drivers[dbtype])
    return backend


@pytest.fixture(params=[*FILE_BACKENDS, *DB_URLS])
def backend(request, monkeypatch, tmp_path):
    return make_backend(request.param, monkeypatch, tmp_path)


@pytest.fixture(params=[*FILE_BACKENDS, "mysql", "mssql", "clickhouse"])
def closing_backend(request, monkeypatch, tmp_path):
    return make_backend(request.param, monkeypatch, tmp_path)


@pytest.fixture
def mysql(monkeypatch, tmp_path):
    return make_backend("mysql", monkeypatch, tmp_path)


@pytest.fixture
def duckdb_backend(monkeypatch, tmp_path):
    return make_backend("duckdb", monkeypatch, tmp_path)


@pytest.fixture
def mongo_client(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(importlib.import_module("iterable.ingest.mongodb"), "MongoClient", lambda url: client)
    return client


def ids(*values):
    return [{"id": value} for value in values]


def broken_source(*values):
    yield from ids(*values)
    raise OSError("source is broken")


class TestCountsAfterFailure:
    def test_failed_batch(self, backend):
        result = backend.to_db(ids(1, 2, 3, 1, 5), batch=2)

        assert len(result.errors) == 1
        assert backend.stored == [1, 2]
        assert result.rows_inserted == 2
        assert result.rows_processed == 4

    def test_failed_last_partial_batch(self, backend):
        result = backend.to_db(ids(1, 2, 1), batch=2)

        assert len(result.errors) == 1
        assert backend.stored == [1, 2]
        assert (result.rows_processed, result.rows_inserted) == (3, 2)

    def test_failed_first_batch(self, backend):
        result = backend.to_db(ids(1, 1, 2), batch=2)

        assert len(result.errors) == 1
        assert backend.stored == []
        assert (result.rows_processed, result.rows_inserted) == (2, 0)

    def test_broken_source(self, backend):
        result = backend.to_db(broken_source(1, 2, 3), batch=2)

        assert result.errors == ["source is broken"]
        assert backend.stored == [1, 2]
        assert (result.rows_processed, result.rows_inserted) == (3, 2)

    def test_failed_progress_callback(self, backend):
        def progress(stats):
            raise RuntimeError("callback failed")

        result = backend.to_db(ids(1, 2, 3), batch=2, progress=progress)

        assert result.errors == ["callback failed"]
        assert backend.stored == [1, 2]
        assert (result.rows_processed, result.rows_inserted) == (2, 2)

    def test_no_failure(self, backend):
        result = backend.to_db(ids(1, 2, 3), batch=2)

        assert result.errors == []
        assert backend.stored == [1, 2, 3]
        assert (result.rows_processed, result.rows_inserted) == (3, 3)


class TestConnectionIsClosed:
    def test_after_failed_batch(self, closing_backend):
        assert closing_backend.to_db(ids(1, 1), batch=1).errors
        assert closing_backend.connection.closed

    def test_after_broken_source(self, closing_backend):
        assert closing_backend.to_db(broken_source()).errors
        assert closing_backend.connection.closed

    @pytest.mark.parametrize("rows", [[], ids(1, 2)])
    def test_without_failure(self, closing_backend, rows):
        assert closing_backend.to_db(rows).errors == []
        assert closing_backend.connection.closed

    def test_failed_connection_is_reported(self, mysql, monkeypatch):
        def connect(**kwargs):
            raise OSError("no server")

        module = importlib.import_module("iterable.ingest.mysql")
        monkeypatch.setattr(module.mysql.connector, "connect", connect)

        assert mysql.to_db(ids(1)).errors == ["no server"]


class TestMySQLUpsert:
    @pytest.mark.parametrize(
        ("upsert_key", "update"),
        [
            ("id", "`day` = VALUES(`day`), `name` = VALUES(`name`)"),
            (["id", "day"], "`name` = VALUES(`name`)"),
            # Nothing to update: an empty clause is a syntax error, and assigning a column to itself is a no-op
            (["id", "day", "name"], "`id` = `id`"),
        ],
    )
    def test_update_clause(self, mysql, upsert_key, update):
        result = mysql.to_db([{"id": 1, "day": "d", "name": "A"}], mode="upsert", upsert_key=upsert_key)

        assert result.errors == []
        assert mysql.connection.queries == [
            f"INSERT INTO `users` (`id`, `day`, `name`) VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE {update}"
        ]


class TestDuckDBBatches:
    @pytest.mark.parametrize(
        ("batch", "batches"),
        [(1, [[1], [2], [3]]), (2, [[1, 2], [3]]), (3, [[1, 2, 3]]), (4, [[1, 2, 3]])],
    )
    def test_batch_size(self, duckdb_backend, batch, batches):
        progress = []
        result = duckdb_backend.to_db(ids(1, 2, 3), batch=batch, progress=progress.append)

        assert result.errors == []
        assert duckdb_backend.connection.batches == batches
        assert [stats["rows_inserted"] for stats in progress] == list(range(batch, 4, batch))

    def test_failed_batch_changes_nothing_in_upsert(self, duckdb_backend):
        rows = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}, {"id": 1, "name": "C"}, {"id": None, "name": "D"}]
        result = duckdb_backend.to_db(rows, batch=2, mode="upsert", upsert_key="id")

        assert len(result.errors) == 1
        assert (result.rows_processed, result.rows_inserted) == (4, 2)
        assert self.users(duckdb_backend) == [(1, "A"), (2, "B")]

    def test_upsert_of_a_key_repeated_in_a_batch(self, duckdb_backend):
        rows = [{"id": 1, "name": name} for name in "ABCD"]
        result = duckdb_backend.to_db(rows, batch=3, mode="upsert", upsert_key="id")

        assert result.errors == []
        assert self.users(duckdb_backend) == [(1, "D")]

    @staticmethod
    def users(backend):
        import duckdb

        with duckdb.connect(backend.db_url) as reader:
            return reader.execute("SELECT id, name FROM users ORDER BY id").fetchall()


class TestMongoDBClientIsClosed:
    """The mocked client takes all rows, unless a test makes one of its methods fail."""

    @staticmethod
    def to_db(rows, **kwargs):
        return ingest.to_db(rows, db_url="mongodb://localhost/db", table="users", dbtype="mongodb", **kwargs)

    @pytest.mark.parametrize(
        ("method", "kwargs"),
        [("insert_many", {}), ("replace_one", {"mode": "upsert", "upsert_key": "id"})],
    )
    def test_after_failed_batch(self, mongo_client, method, kwargs):
        collection = mongo_client["db"]["users"]
        getattr(collection, method).side_effect = RuntimeError("duplicate key")

        assert self.to_db(ids(1), **kwargs).errors == ["duplicate key"]
        mongo_client.close.assert_called_once_with()

    def test_after_broken_source(self, mongo_client):
        assert self.to_db(broken_source(1)).errors == ["source is broken"]
        mongo_client.close.assert_called_once_with()

    @pytest.mark.parametrize("rows", [[], ids(1, 2)])
    def test_without_failure(self, mongo_client, rows):
        assert self.to_db(rows).errors == []
        mongo_client.close.assert_called_once_with()

    def test_failed_client_is_reported(self, monkeypatch):
        def connect(url):
            raise OSError("bad URL")

        monkeypatch.setattr(importlib.import_module("iterable.ingest.mongodb"), "MongoClient", connect)

        assert self.to_db(ids(1)).errors == ["bad URL"]


class TestMongoDBCounts:
    """MongoDB stores the documents before the rejected one, and the error says how many they are."""

    @pytest.fixture
    def stored(self, mongo_client):
        errors = pytest.importorskip("pymongo.errors")
        stored = []

        def insert_many(documents):
            for index, document in enumerate(documents):
                if document["id"] in stored:
                    raise errors.BulkWriteError({"writeErrors": [{"index": index, "code": 11000}], "nInserted": index})
                stored.append(document["id"])

        mongo_client["db"]["users"].insert_many.side_effect = insert_many
        return stored

    @pytest.mark.parametrize(
        ("values", "batch", "processed", "expected"),
        [
            ((1, 2, 3, 1, 5), 2, 4, [1, 2, 3]),
            ((1, 2, 3, 1, 5), 10, 5, [1, 2, 3]),
            ((1, 2, 3, 4, 1), 3, 5, [1, 2, 3, 4]),
            ((1, 2, 1, 4), 2, 4, [1, 2]),
        ],
        ids=["full batch", "only batch", "last partial batch", "first row of a batch"],
    )
    def test_failed_batch(self, stored, values, batch, processed, expected):
        result = ingest.to_db(
            ids(*values), db_url="mongodb://localhost/db", table="users", dbtype="mongodb", batch=batch
        )

        assert len(result.errors) == 1
        assert stored == expected
        assert (result.rows_processed, result.rows_inserted) == (processed, len(expected))
