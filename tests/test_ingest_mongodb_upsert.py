"""Tests for MongoDB upserts of rows that lack a value for the upsert key, without a live server."""

from __future__ import annotations

import importlib
import itertools
from unittest.mock import MagicMock

import pytest

from iterable import ingest


class FakeCollection:
    """Stores documents and matches filters as MongoDB does."""

    def __init__(self, *documents, unique=None):
        self.new_id = itertools.count(1)
        self.documents = [{"_id": next(self.new_id), **document} for document in documents]
        self.unique = unique  # the field with the unique index

    def add(self, document):
        # A unique index treats a missing field as None
        if self.unique and any(other.get(self.unique) == document.get(self.unique) for other in self.documents):
            raise RuntimeError("duplicate key")
        self.documents.append(document)

    def insert_one(self, document):
        document.setdefault("_id", next(self.new_id))  # in the argument itself, like the driver
        self.add(document)

    def replace_one(self, filter, replacement, upsert=False):
        for index, document in enumerate(self.documents):
            # An empty filter matches any document, and None matches a missing field
            if all(document.get(key) == value for key, value in filter.items()):
                self.documents[index] = {"_id": document["_id"], **replacement}
                return
        if upsert:
            self.add({"_id": next(self.new_id), **replacement})

    @property
    def rows(self):
        return [{key: value for key, value in document.items() if key != "_id"} for document in self.documents]


@pytest.fixture
def upsert(monkeypatch):
    def upsert(collection, rows, upsert_key="id", **kwargs):
        client = MagicMock()
        client.__getitem__.return_value.__getitem__.return_value = collection
        monkeypatch.setattr(
            importlib.import_module("iterable.ingest.mongodb"), "MongoClient", lambda url, **options: client
        )
        return ingest.to_db(
            rows,
            db_url="mongodb://localhost/db",
            table="users",
            dbtype="mongodb",
            mode="upsert",
            upsert_key=upsert_key,
            **kwargs,
        )

    return upsert


def counts(result):
    return result.rows_processed, result.rows_inserted, result.rows_updated, result.errors


@pytest.mark.parametrize("batch", [1, 2, 10])
@pytest.mark.parametrize("keyless", [{"mail": "b"}, {"id": None, "mail": "b"}], ids=["missing", "None"])
def test_row_without_key_is_stored_as_new_document(upsert, keyless, batch):
    collection = FakeCollection({"id": 1, "mail": "old"}, {"mail": "no id"}, {"id": None, "mail": "null id"})
    before = collection.rows

    result = upsert(collection, [keyless, {"id": 1, "mail": "new"}, {**keyless, "mail": "c"}], batch=batch)

    assert collection.rows == [{"id": 1, "mail": "new"}, *before[1:], keyless, {**keyless, "mail": "c"}]
    assert counts(result) == (3, 0, 3, [])


@pytest.mark.parametrize(
    "partial",
    [{"a": 1, "v": "new"}, {"a": 1, "b": None, "v": "new"}, {"b": 2, "v": "new"}, {"v": "new"}],
    ids=["second missing", "second None", "first missing", "all missing"],
)
def test_row_with_part_of_composite_key_is_stored_as_new_document(upsert, partial):
    before = [{"a": 1, "b": 2, "v": "x"}, {"a": 1, "v": "y"}, {"b": 2, "v": "z"}, {"v": "w"}]
    collection = FakeCollection(*before)

    result = upsert(collection, [partial, {"a": 1, "b": 2, "v": "full key"}], upsert_key=["a", "b"])

    assert collection.rows == [{"a": 1, "b": 2, "v": "full key"}, *before[1:], partial]
    assert counts(result) == (2, 0, 2, [])


@pytest.mark.parametrize("value", [0, "", False])
def test_falsy_key_identifies_a_document(upsert, value):
    collection = FakeCollection({"id": 1, "mail": "a"}, {"id": value, "mail": "old"})

    result = upsert(collection, [{"id": value, "mail": "new"}])

    assert collection.rows == [{"id": 1, "mail": "a"}, {"id": value, "mail": "new"}]
    assert counts(result) == (1, 0, 1, [])


def test_rejected_row_without_key_is_an_error(upsert):
    collection = FakeCollection({"id": 1, "mail": "a"}, unique="id")

    result = upsert(collection, [{"mail": "b"}, {"mail": "c"}, {"id": 1, "mail": "d"}], batch=1)

    assert collection.rows == [{"id": 1, "mail": "a"}, {"mail": "b"}]
    assert counts(result) == (2, 0, 1, ["duplicate key"])


def test_rows_of_the_caller_do_not_change(upsert):
    rows = [{"mail": "b"}, {"id": None, "mail": "c"}, {"id": 1, "mail": "d"}]

    upsert(FakeCollection(), rows)

    assert rows == [{"mail": "b"}, {"id": None, "mail": "c"}, {"id": 1, "mail": "d"}]
