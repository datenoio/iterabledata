"""Tests for SQL ingests that fail part way, without a live server.

SQLite runs for real. The other backends get a stub driver that keeps rows only when they are committed, and
that rejects a repeated "id" as a primary key does.
"""

from __future__ import annotations

import importlib
import sqlite3
from types import SimpleNamespace

import pytest

from iterable import ingest

DB_URLS = {
    "postgresql": "postgresql://localhost/db",
    "mysql": "mysql://localhost/db",
    "mssql": "mssql://localhost/db",
    "clickhouse": "clickhouse://localhost/db",
}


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
        if self.dbtype != "sqlite":
            return self.connection.stored
        reader = sqlite3.connect(self.db_url)
        try:
            return [row_id for (row_id,) in reader.execute("SELECT id FROM users ORDER BY id")]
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


@pytest.fixture(params=["sqlite", *DB_URLS])
def backend(request, monkeypatch, tmp_path):
    return make_backend(request.param, monkeypatch, tmp_path)


@pytest.fixture(params=["sqlite", "mysql", "mssql", "clickhouse"])
def closing_backend(request, monkeypatch, tmp_path):
    return make_backend(request.param, monkeypatch, tmp_path)


@pytest.fixture
def mysql(monkeypatch, tmp_path):
    return make_backend("mysql", monkeypatch, tmp_path)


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
