"""Closing the LZO and Snappy writers, with stand-ins for the optional libraries."""

import zlib
from types import SimpleNamespace

import pytest

from iterable import open_iterable
from iterable.codecs import lzocodec, snappycodec


class StreamCompressor:
    def compress(self, data):
        return data

    def flush(self):
        return b""


@pytest.fixture(autouse=True)
def libraries(monkeypatch):
    lzo = SimpleNamespace(compress=lambda data, level: zlib.compress(data, level), decompress=zlib.decompress)
    monkeypatch.setattr(lzocodec, "lzo", lzo)
    monkeypatch.setattr(snappycodec, "snappy", SimpleNamespace(StreamCompressor=StreamCompressor))


@pytest.mark.parametrize("name", ["out.jsonl.lzo", "out.jsonl.snappy"])
def test_complete_output_closes_without_error(tmp_path, name):
    path = tmp_path / name
    with open_iterable(str(path), mode="w") as dest:
        dest.write({"id": 1})
    content = path.read_bytes()
    if name.endswith(".lzo"):
        content = zlib.decompress(content[len(b"ILZO1") + 4 :])
    assert b'"id"' in content


@pytest.mark.parametrize("module", [lzocodec, snappycodec])
def test_failed_last_write_is_raised_and_the_file_is_closed(tmp_path, module):
    class FullDisk:
        closed = False

        def write(self, data):
            return len(data)

        def flush(self):
            raise OSError("No space left on device")

        def close(self):
            self.closed = True

    file = FullDisk()
    writer = module._LZOBlockWriter(file, 1) if module is lzocodec else module._SnappyStreamWriter(file)
    writer.write(b"data")
    with pytest.raises(OSError, match="No space left"):
        writer.close()
    assert file.closed and writer.closed
