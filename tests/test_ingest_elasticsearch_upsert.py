"""Tests for the document IDs of Elasticsearch upserts, without a live server."""

from __future__ import annotations

import datetime
import importlib
import itertools
import sys
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from iterable import ingest


class FakeIndex:
    """Stores the actions of ``bulk()`` as Elasticsearch does: the same ``_id`` replaces the document."""

    def __init__(self):
        self.auto_id = itertools.count(1)
        self.documents = {}

    def bulk(self, client, actions):
        for action in actions:
            assert action["_op_type"] == "index"
            if "_id" in action:
                doc_id = action["_id"]
                assert isinstance(doc_id, str)
                if len(doc_id.encode("utf-8", "surrogatepass")) > 512:
                    raise RuntimeError("id is too long")
            else:
                doc_id = ("auto", next(self.auto_id))
            self.documents[doc_id] = action["_source"]

    @property
    def ids(self):
        return list(self.documents)

    @property
    def rows(self):
        return list(self.documents.values())


@pytest.fixture
def index(monkeypatch):
    index = FakeIndex()
    module = importlib.import_module("iterable.ingest.elasticsearch")
    monkeypatch.setattr(module, "Elasticsearch", MagicMock())
    # The ingestor imports bulk() when it sends a batch. The stub lets the tests run without the package
    monkeypatch.setitem(sys.modules, "elasticsearch.helpers", SimpleNamespace(bulk=index.bulk))
    return index


def upsert(rows, upsert_key, mode="upsert", **kwargs):
    result = ingest.to_db(
        rows,
        db_url="http://localhost:9200",
        table="users",
        dbtype="elasticsearch",
        mode=mode,
        upsert_key=upsert_key,
        **kwargs,
    )
    assert (result.rows_processed, result.rows_inserted, result.rows_updated) == (len(rows), len(rows), 0)
    assert result.errors == []


@pytest.mark.parametrize("batch", [1, 2, 10])
@pytest.mark.parametrize("upsert_key", ["id", ["id"]], ids=["name", "list"])
@pytest.mark.parametrize("keyless", [{}, {"id": None}], ids=["missing", "None"])
def test_row_without_key_is_stored_as_new_document(index, keyless, upsert_key, batch):
    rows = [{**keyless, "mail": "a"}, {"id": 1, "mail": "b"}, {**keyless, "mail": "c"}]

    upsert(rows, upsert_key, batch=batch)

    assert index.rows == rows
    assert index.ids == [("auto", 1), "1", ("auto", 2)]


@pytest.mark.parametrize("upsert_key", ["id", ["id"]], ids=["name", "list"])
@pytest.mark.parametrize(
    ("value", "doc_id"),
    [(1, "1"), ("a b", "a b"), (0, "0"), (False, "False"), ("None", "None"), (datetime.date(2024, 1, 2), "2024-01-02")],
)
def test_id_of_single_key_is_its_text(index, value, doc_id, upsert_key):
    upsert([{"id": value, "mail": "old"}, {"id": value, "mail": "new"}], upsert_key)

    assert index.documents == {doc_id: {"id": value, "mail": "new"}}


@pytest.mark.parametrize("batch", [1, 10])
def test_composite_key_uses_all_fields(index, batch):
    rows = [{"a": 1, "b": 1, "v": "x"}, {"a": 1, "b": 2, "v": "y"}, {"b": 1, "a": 1, "v": "z"}]

    upsert(rows, ["a", "b"], batch=batch)

    assert index.documents == {"[1,1]": rows[2], "[1,2]": rows[1]}


@pytest.mark.parametrize(
    "partial",
    [{"a": 1}, {"a": 1, "b": None}, {"b": 2}, {"a": None, "b": 2}, {}],
    ids=["second missing", "second None", "first missing", "first None", "all missing"],
)
def test_row_with_part_of_composite_key_is_stored_as_new_document(index, partial):
    rows = [{**partial, "v": "x"}, {"a": 1, "b": 2, "v": "y"}, {**partial, "v": "z"}]

    upsert(rows, ["a", "b"])

    assert index.rows == rows
    assert index.ids == [("auto", 1), "[1,2]", ("auto", 2)]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (("a_b", "c"), ("a", "b_c")),
        (("a,b", "c"), ("a", "b,c")),
        (('a","b', "c"), ("a", 'b","c')),
        (("a\\", "b"), ("a", "\\b")),
        (("", "a"), ("a", "")),
        ((1, "b"), ("1", "b")),
        ((True, "b"), ("true", "b")),
        ((Decimal("1.5"), "b"), ("1.5", "b")),
        ((datetime.date(2024, 1, 2), "b"), ("2024-01-02", "b")),
        (("x" * 600, "b"), ("x" * 600, "c")),
        (("x" * 600, "xx"), ("x" * 601, "x")),
    ],
)
def test_different_composite_keys_are_different_documents(index, first, second):
    rows = [{"a": a, "b": b} for a, b in (first, second)]

    upsert(rows, ["a", "b"])
    upsert(rows, ["a", "b"])

    assert index.rows == rows


@pytest.mark.parametrize("char", ["x", "\u0436", "\ud800"], ids=["ASCII", "two bytes", "lone surrogate"])
def test_long_composite_key_is_hashed(index, char):
    size = len(char.encode("utf-8", "surrogatepass"))
    padding = len('["","b"]')
    fits = char * ((512 - padding) // size)
    rows = [{"a": fits, "b": "b"}, {"a": fits + char, "b": "b"}]

    upsert(rows, ["a", "b"])
    upsert(rows, ["a", "b"])

    assert index.rows == rows
    assert index.ids[0] == f'["{fits}","b"]'
    assert index.ids[1].startswith("sha256:")
    assert len(index.ids[1]) == len("sha256:") + 64


def test_insert_mode_sets_no_id(index):
    rows = [{"a": 1, "b": 2}, {"a": 1, "b": 2}]

    upsert(rows, ["a", "b"], mode="insert")

    assert index.ids == [("auto", 1), ("auto", 2)]
