"""Tests for the counts of MongoDB ingests that fail part way, with the real driver and without a live server.

The driver decides how a batch is split into commands, and that decides what is stored when a command fails.
So it runs for real, against a local server that knows a few commands and one unique index.
"""

from __future__ import annotations

import datetime
import socketserver
import struct
import threading

import pytest

from iterable import ingest

pytest.importorskip("pymongo")
bson = pytest.importorskip("bson")

OP_REPLY, OP_QUERY, OP_MSG = 1, 2004, 2013
DUPLICATE = {"code": 11000, "errmsg": "duplicate key"}


class MongoServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), MongoHandler)
        self.stored = []
        self.unique = "id"  # the field with the unique index
        self.max_write_batch = 1000  # the driver sends larger batches in several commands
        self.writes = 0
        self.failures = {}  # number of the write command: its reply, or None to close the connection
        self.write_concern_error = None

    @property
    def url(self):
        return f"mongodb://127.0.0.1:{self.server_address[1]}/db"

    def reply(self, command):
        name = next(iter(command))
        if name in ("insert", "update"):
            self.writes += 1
            if self.writes in self.failures:
                return self.failures[self.writes]
            reply = {"ok": 1, **getattr(self, name)(command)}
            if self.write_concern_error:
                reply["writeConcernError"] = self.write_concern_error
            return reply
        return {
            "ok": 1,
            "ismaster": True,
            "minWireVersion": 0,
            "maxWireVersion": 21,
            "maxBsonObjectSize": 16 * 1024 * 1024,
            "maxMessageSizeBytes": 48_000_000,
            "maxWriteBatchSize": self.max_write_batch,
        }

    def is_duplicate(self, document, others):
        return any(other[self.unique] == document[self.unique] for other in others)

    def insert(self, command):
        for index, document in enumerate(command["documents"]):
            if self.is_duplicate(document, self.stored):
                return {"n": index, "writeErrors": [{"index": index, **DUPLICATE}]}
            self.stored.append(document)
        return {"n": len(command["documents"])}

    def update(self, command):
        (update,) = command["updates"]
        others = [doc for doc in self.stored if any(doc[key] != value for key, value in update["q"].items())]
        if self.is_duplicate(update["u"], others):
            return {"n": 0, "nModified": 0, "writeErrors": [{"index": 0, **DUPLICATE}]}
        replaced = len(self.stored) - len(others)
        self.stored = [*others, update["u"]]
        return {"n": 1, "nModified": replaced, **({} if replaced else {"upserted": [{"index": 0, "_id": 1}]})}


class MongoHandler(socketserver.StreamRequestHandler):
    def handle(self):
        while header := self.rfile.read(16):
            length, request_id, _, opcode = struct.unpack("<iiii", header)
            reply = self.server.reply(self.command(opcode, self.rfile.read(length - 16)))
            if reply is None:
                return
            # The driver sends its first command as OP_QUERY and expects the same kind of reply
            start = struct.pack("<iqii", 0, 0, 0, 1) if opcode == OP_QUERY else struct.pack("<iB", 0, 0)
            body = start + bson.encode(reply)
            opcode = OP_REPLY if opcode == OP_QUERY else OP_MSG
            self.wfile.write(struct.pack("<iiii", 16 + len(body), 0, request_id, opcode) + body)

    @staticmethod
    def command(opcode, body):
        if opcode == OP_QUERY:
            return bson.decode(body[body.index(b"\0", 4) + 9 :])
        command, position = {}, 4
        while position < len(body):
            kind, size = struct.unpack_from("<Bi", body, position)
            section = body[position + 1 : position + 1 + size]
            if kind == 0:
                command.update(bson.decode(section))
            else:  # the documents of a write command
                name, _, documents = section[4:].partition(b"\0")
                command[name.decode()] = bson.decode_all(documents)
            position += 1 + size
        return command


@pytest.fixture
def server():
    with MongoServer() as server:
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        yield server
        server.shutdown()


def to_db(rows, server, **kwargs):
    return ingest.to_db(rows, db_url=server.url, table="users", dbtype="mongodb", **kwargs)


def ids(*values):
    return [{"id": value} for value in values]


def stored_ids(server):
    return [document["id"] for document in server.stored]


class TestInsertCounts:
    def test_without_failure(self, server):
        result = to_db(ids(1, 2, 3, 4, 5), server, batch=2)

        assert result.errors == []
        assert stored_ids(server) == [1, 2, 3, 4, 5]
        assert (result.rows_processed, result.rows_inserted, result.rows_updated) == (5, 5, 0)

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
    def test_rejected_document(self, server, values, batch, processed, expected):
        result = to_db(ids(*values), server, batch=batch)

        assert len(result.errors) == 1
        assert stored_ids(server) == expected
        assert (result.rows_processed, result.rows_inserted) == (processed, len(expected))

    def test_rejected_document_in_split_batch(self, server):
        server.max_write_batch = 2

        result = to_db(ids(1, 2, 3, 1, 5), server)

        assert len(result.errors) == 1
        assert stored_ids(server) == [1, 2, 3]
        assert result.rows_inserted == 3

    @pytest.mark.parametrize(
        "reply", [{"ok": 0, "code": 13, "errmsg": "not authorized"}, None], ids=["command error", "connection lost"]
    )
    def test_failed_command_in_split_batch(self, server, reply):
        server.max_write_batch = 2
        server.failures[3] = reply

        result = to_db(ids(1, 2, 3, 4, 5), server)

        assert len(result.errors) == 1
        assert stored_ids(server) == [1, 2, 3, 4]
        assert result.rows_inserted == 4

    def test_value_that_cannot_be_encoded_in_split_batch(self, server):
        server.max_write_batch = 2

        result = to_db([*ids(1, 2, 3), {"id": 4, "day": datetime.date(2027, 1, 2)}], server)

        assert len(result.errors) == 1
        assert stored_ids(server) == [1, 2]
        assert result.rows_inserted == 2

    def test_source_that_fails_after_a_batch(self, server):
        def rows():
            yield from ids(1, 2, 3)
            raise OSError("source is broken")

        result = to_db(rows(), server, batch=2)

        assert result.errors == ["source is broken"]
        assert stored_ids(server) == [1, 2]
        assert (result.rows_processed, result.rows_inserted) == (3, 2)


class TestUpsertCounts:
    ROWS = [{"id": 1, "mail": "a"}, {"id": 2, "mail": "b"}, {"id": 1, "mail": "c"}, {"id": 3, "mail": "b"}]

    @pytest.fixture(autouse=True)
    def unique_mail(self, server):
        server.unique = "mail"

    @staticmethod
    def upsert(rows, server, **kwargs):
        return to_db(rows, server, mode="upsert", upsert_key="id", **kwargs)

    def test_without_failure(self, server):
        result = self.upsert(self.ROWS[:3], server, batch=2)

        assert result.errors == []
        assert stored_ids(server) == [2, 1]
        assert (result.rows_processed, result.rows_inserted, result.rows_updated) == (3, 0, 3)

    @pytest.mark.parametrize("batch", [1, 2, 3, 10])
    def test_rejected_document(self, server, batch):
        result = self.upsert(self.ROWS, server, batch=batch)

        assert len(result.errors) == 1
        assert stored_ids(server) == [2, 1]
        assert (result.rows_inserted, result.rows_updated) == (0, 3)

    def test_write_concern_error(self, server):
        server.write_concern_error = {"code": 64, "errmsg": "waiting for replication timed out"}

        result = self.upsert(self.ROWS[:2], server)

        assert len(result.errors) == 1
        assert stored_ids(server) == [1]
        assert result.rows_updated == 1
