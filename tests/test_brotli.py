import io

import pytest
from fixdata import FIXTURES
from optional_datatypes import require_codec

from iterable import open_iterable
from iterable.datatypes import CSVIterable
from iterable.exceptions import FormatParseError

BrotliCodec = require_codec("BrotliCodec")


class TestBrotli:
    def test_fileexts(self):
        assert BrotliCodec.fileexts() == ["br", "brotli"]

    def test_openclose(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        iterable.close()

    def test_parsesimple_readone(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.close()

    def test_parsesimple_reset(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = iterable.read()
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_next(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = next(iterable)
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = next(iterable)
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_count(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for _row in iterable:
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_parsesimple_iterateall(self):
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        iterable.close()

    def test_write_read(self):
        codecobj = BrotliCodec("testdata/2cols6rows_test.csv.br", mode="w")
        iterable = CSVIterable(codec=codecobj, mode="w", keys=["id", "name"])
        for row in FIXTURES:
            iterable.write(row)
        iterable.close()
        codecobj = BrotliCodec("fixtures/2cols6rows.csv.br", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        assert n == len(FIXTURES)
        iterable.close()


class TestTruncated:
    """A file that breaks off is an error, as for gzip."""

    LINES = [f'{{"id": "{number}", "name": "name {number}"}}\n'.encode() for number in range(20_000)]

    @staticmethod
    def _compress(data):
        import brotli

        return brotli.compress(data, quality=1)

    def _read(self, data):
        return BrotliCodec(fileobj=io.BytesIO(data), mode="rb", open_it=True).fileobj()

    @pytest.mark.parametrize("data", [b"", b"first", b"text " * 40, bytes(range(256))])
    def test_every_position(self, data):
        compressed = self._compress(data)
        assert self._read(compressed).read() == data
        for cut in range(1, len(compressed)):
            stream = self._read(compressed[:cut])
            for _ in range(2):
                with pytest.raises(EOFError):
                    stream.read()

    def test_seek(self):
        data = b"".join(self.LINES)
        stream = self._read(self._compress(data)[:-20])
        start = stream.read(100)
        with pytest.raises(EOFError):
            stream.seek(0, io.SEEK_END)
        stream.seek(0)
        assert stream.read(100) == start == data[:100]

    def test_empty_file_has_no_data(self):
        assert self._read(b"").read() == b""

    def test_rows_before_the_break_are_read(self, tmp_path):
        path = tmp_path / "cut.jsonl.br"
        path.write_bytes(self._compress(b"".join(self.LINES))[:-20])
        rows = []
        with open_iterable(str(path)) as source:
            with pytest.raises(EOFError):
                for row in source:
                    rows.append(row)
        assert 0 < len(rows) < len(self.LINES)
        assert rows == [{"id": str(number), "name": f"name {number}"} for number in range(len(rows))]

    def test_error_policy(self, tmp_path):
        path = tmp_path / "cut.csv.br"
        lines = [f"{number},name {number}\n".encode() for number in range(20_000)]
        path.write_bytes(self._compress(b"id,name\n" + b"".join(lines))[:-20])
        with open_iterable(str(path), iterableargs={"encoding": "utf-8"}) as source:
            with pytest.raises(FormatParseError, match="Compressed file ended"):
                list(source)
        with open_iterable(str(path), iterableargs={"encoding": "utf-8", "on_error": "skip"}) as source:
            assert 0 < len(list(source)) < len(lines)
