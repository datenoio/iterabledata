"""Atomic conversions must finish compression before publishing their output."""

import bz2
import gzip
import json
import lzma

import pytest

from iterable.codecs.gzipcodec import GZIPCodec
from iterable.convert import convert
from iterable.exceptions import WriteError


@pytest.mark.parametrize(
    ("extension", "decompress"), [("gz", gzip.decompress), ("bz2", bz2.decompress), ("xz", lzma.decompress)]
)
def test_atomic_conversion_detects_compressed_output(tmp_path, extension, decompress):
    source = tmp_path / "input.jsonl"
    target = tmp_path / f"output.jsonl.{extension}"
    rows = [{"id": 1}, {"id": 2}]
    source.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    result = convert(str(source), str(target), atomic=True)

    assert result.rows_out == 2
    assert [json.loads(row) for row in decompress(target.read_bytes()).splitlines()] == rows
    assert set(tmp_path.iterdir()) == {source, target}


@pytest.mark.parametrize("failure", ["wrapper", "codec"])
@pytest.mark.parametrize("explicit", [False, True])
def test_atomic_conversion_preserves_previous_gzip_on_close_failure(tmp_path, monkeypatch, failure, explicit):
    source = tmp_path / "input.jsonl"
    target = tmp_path / "output.jsonl.gz"
    source.write_text('{"id":1}\n', encoding="utf-8")
    original = gzip.compress(b'{"previous":true}\n')
    target.write_bytes(original)

    writer_type = gzip.GzipFile if failure == "wrapper" else GZIPCodec
    close = writer_type.close

    def fail_close(writer):
        active = getattr(writer, "fileobj" if failure == "wrapper" else "_fileobj") is not None
        close(writer)
        if active:
            raise OSError("gzip close failed")

    monkeypatch.setattr(writer_type, "close", fail_close)
    hints = {"format": "jsonl", "codec": "gz"} if explicit else None
    with pytest.raises(WriteError, match="gzip close failed"):
        convert(str(source), str(target), atomic=True, toiterableargs=hints, tocodecargs={"backend": "stdlib"})

    assert target.read_bytes() == original
    assert set(tmp_path.iterdir()) == {source, target}
