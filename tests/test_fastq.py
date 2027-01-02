"""Tests for FASTQ format."""

import io
import os
import tempfile

import pytest

from iterable.datatypes.fastq import FASTQIterable
from iterable.exceptions import FormatParseError
from iterable.helpers.detect import open_iterable


class TestFASTQ:
    def test_fastq_id(self):
        assert FASTQIterable.id() == "fastq"

    def test_fastq_flatonly(self):
        assert FASTQIterable.is_flatonly()

    def test_fastq_read_one_record(self):
        content = "@read1\nACGT\n+\nIIII\n"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".fq", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = FASTQIterable(path, mode="r")
            row = it.read()
            it.close()
            assert row["id"] == "read1"
            assert row["sequence"] == "ACGT"
            assert row["quality"] == "IIII"
        finally:
            os.unlink(path)

    def test_fastq_read_multiple_records(self):
        content = "@r1\nAA\n+\n!!\n@r2\nTT\n+\n@@\n"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".fastq", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = FASTQIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) == 2
            assert rows[0]["id"] == "r1" and rows[0]["sequence"] == "AA" and rows[0]["quality"] == "!!"
            assert rows[1]["id"] == "r2" and rows[1]["sequence"] == "TT"
        finally:
            os.unlink(path)

    def test_fastq_open_iterable_detection(self):
        content = "@x\nG\n+\n#\n"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".fastq", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            with open_iterable(path) as src:
                rows = list(src)
            assert len(rows) == 1
            assert rows[0]["id"] == "x"
        finally:
            os.unlink(path)

    def test_fastq_read_bulk(self):
        content = '@a\nA\n+\n!\n@b\nB\n+\n"\n@c\nC\n+\n#\n'
        with tempfile.NamedTemporaryFile(mode="w", suffix=".fq", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = FASTQIterable(path, mode="r")
            chunk = it.read_bulk(2)
            it.close()
            assert len(chunk) == 2
        finally:
            os.unlink(path)


class _Forward(io.StringIO):
    """Text stream that cannot seek, such as a pipe."""

    def seekable(self):
        return False

    def seek(self, *args):
        raise io.UnsupportedOperation("underlying stream is not seekable")


def test_fastq_stream_that_cannot_seek():
    source = FASTQIterable(stream=_Forward("@r1\nAA\n+\n!!\n@r2\nTT\n+\n##\n"))
    assert [row["id"] for row in source] == ["r1", "r2"]


def test_fastq_undecodable_text_is_an_error(tmp_path):
    path = tmp_path / "latin.fq"
    path.write_bytes(b"@r1 \xe9\nAA\n+\n!!\n")
    with open_iterable(str(path)) as source, pytest.raises(FormatParseError, match="can't decode"):
        list(source)


@pytest.mark.parametrize("lines", [1, 2, 3])
def test_fastq_incomplete_last_record_is_an_error(tmp_path, lines):
    path = tmp_path / "cut.fq"
    path.write_text("@r1\nAA\n+\n!!\n" + "".join(["@r2\n", "TT\n", "+\n"][:lines]))
    with open_iterable(str(path)) as source:
        assert source.read()["id"] == "r1"
        with pytest.raises(FormatParseError, match="'r2' is incomplete"):
            source.read()
    with open_iterable(str(path), iterableargs={"on_error": "skip"}) as source:
        assert [row["id"] for row in source] == ["r1"]
