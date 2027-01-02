"""Tests for PostgreSQL ingest that need neither psycopg nor a server.

The stub has the parts of the psycopg 3 API that matter here, and lacks the same parts: there is no
``psycopg.pool`` module (the pool is the separate ``psycopg_pool`` package), and ``executemany()`` is a
method of cursors, not of connections.
"""

from __future__ import annotations

import importlib
import re
import sys
import types

import pytest

from iterable import ingest

MODULE = "iterable.ingest.postgresql"


class StubCursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def executemany(self, query, params_seq):
        # As in psycopg: in a query with parameters "%" starts a placeholder and "%%" is a literal "%"
        unescaped = query.replace("%%", "")
        if re.search(r"%(?!s)", unescaped):
            raise ValueError("only '%s', '%b', '%t' are allowed as placeholders")
        params = [list(row) for row in params_seq]
        assert all(len(row) == unescaped.count("%s") for row in params)
        if self.connection.fail_on is not None and self.connection.fail_on in params:
            raise RuntimeError("duplicate key value violates unique constraint")
        self.connection.batches.append((" ".join(query.replace("%%", "%").split()), params))


class StubConnection:
    def __init__(self, url, fail_on=None):
        self.url = url
        self.fail_on = fail_on
        self.executed = []
        self.batches = []
        self.commits = 0
        self.closed = False

    def cursor(self):
        return StubCursor(self)

    def execute(self, query, params=None):
        self.executed.append(query)

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


@pytest.fixture
def psycopg_stub(monkeypatch):
    """Import the ingestor with a stub psycopg; ``stub.connections`` holds the connections it opens."""
    stub = types.ModuleType("psycopg")
    stub.__path__ = []  # a package without submodules
    stub.sql = types.ModuleType("psycopg.sql")
    stub.fail_on = None
    stub.connections = []

    def connect(url):
        stub.connections.append(StubConnection(url, fail_on=stub.fail_on))
        return stub.connections[-1]

    stub.connect = connect

    for name in [name for name in sys.modules if name.startswith("psycopg.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "psycopg", stub)
    # Set both first, so that the module imported with the stub is gone after the test
    monkeypatch.setitem(sys.modules, MODULE, None)
    monkeypatch.setattr(ingest, "postgresql", None, raising=False)
    del sys.modules[MODULE]
    importlib.import_module(MODULE)
    return stub


def to_postgresql(rows, **kwargs):
    return ingest.to_db(rows, db_url="postgresql://localhost/db", table="users", dbtype="postgresql", **kwargs)


class TestImport:
    def test_uses_installed_psycopg(self, psycopg_stub):
        assert sys.modules[MODULE].psycopg is psycopg_stub

    def test_uses_real_psycopg(self):
        psycopg = pytest.importorskip("psycopg")
        assert importlib.import_module(MODULE).psycopg is psycopg

    def test_missing_psycopg(self, psycopg_stub, monkeypatch):
        monkeypatch.setitem(sys.modules, "psycopg", None)
        importlib.reload(sys.modules[MODULE])
        with pytest.raises(ImportError, match=r"psycopg\[binary\]"):
            to_postgresql([{"id": 1}])


class TestIngest:
    def test_insert(self, psycopg_stub):
        result = to_postgresql([{"id": 1, "name": "A"}, {"id": 2}])

        assert result.errors == []
        assert (result.rows_processed, result.rows_inserted) == (2, 2)
        (connection,) = psycopg_stub.connections
        assert connection.url == "postgresql://localhost/db"
        assert connection.executed == []
        assert connection.batches == [
            ('INSERT INTO "users" ("id", "name") VALUES (%s, %s)', [[1, "A"], [2, None]]),
        ]
        assert connection.commits > 0
        assert connection.closed

    def test_batches(self, psycopg_stub):
        seen = []
        result = to_postgresql([{"id": i} for i in range(5)], batch=2, progress=seen.append)

        assert result.errors == []
        assert result.rows_inserted == 5
        assert [params for _, params in psycopg_stub.connections[0].batches] == [[[0], [1]], [[2], [3]], [[4]]]
        assert [stats["rows_inserted"] for stats in seen] == [2, 4]

    def test_create_table(self, psycopg_stub):
        result = to_postgresql([{"id": 1, "name": "A"}], create_table=True)

        assert result.errors == []
        assert psycopg_stub.connections[0].executed == [
            'CREATE TABLE IF NOT EXISTS "users" ("id" TEXT, "name" TEXT)',
        ]
        assert result.rows_inserted == 1

    @pytest.mark.parametrize(
        ("upsert_key", "conflict"),
        [
            ("id", '("id") DO UPDATE SET "day" = EXCLUDED."day", "name" = EXCLUDED."name"'),
            (["id", "day"], '("id", "day") DO UPDATE SET "name" = EXCLUDED."name"'),
            (["id", "day", "name"], '("id", "day", "name") DO NOTHING'),
        ],
    )
    def test_upsert(self, psycopg_stub, upsert_key, conflict):
        result = to_postgresql([{"id": 1, "day": "d", "name": "A"}], mode="upsert", upsert_key=upsert_key)

        assert result.errors == []
        ((query, params),) = psycopg_stub.connections[0].batches
        assert query == f'INSERT INTO "users" ("id", "day", "name") VALUES (%s, %s, %s) ON CONFLICT {conflict}'
        assert params == [[1, "d", "A"]]

    def test_percent_in_column_names(self, psycopg_stub):
        rows = [{"% id": 1, "100%s": 2}]
        inserted = to_postgresql(rows)
        upserted = to_postgresql(rows, mode="upsert", upsert_key="% id")

        assert inserted.errors == upserted.errors == []
        insert, upsert = (connection.batches[0][0] for connection in psycopg_stub.connections)
        assert insert == 'INSERT INTO "users" ("% id", "100%s") VALUES (%s, %s)'
        assert upsert == f'{insert} ON CONFLICT ("% id") DO UPDATE SET "100%s" = EXCLUDED."100%s"'

    def test_no_rows(self, psycopg_stub):
        result = to_postgresql([], create_table=True)

        assert (result.rows_processed, result.errors) == (0, [])
        assert psycopg_stub.connections[0].executed == []
        assert psycopg_stub.connections[0].closed

    def test_failure_is_reported_and_closes_the_connection(self, psycopg_stub):
        psycopg_stub.fail_on = [2]
        result = to_postgresql([{"id": 1}, {"id": 2}], batch=1)

        assert result.errors == ["duplicate key value violates unique constraint"]
        assert psycopg_stub.connections[0].closed
