import io

import pytest
from fixdata import FIXTURES

snappy = pytest.importorskip("snappy", reason="python-snappy is required for Snappy support")

from iterable import open_iterable  # noqa: E402
from iterable.codecs import SnappyCodec  # noqa: E402
from iterable.datatypes import CSVIterable  # noqa: E402
from iterable.exceptions import FormatParseError  # noqa: E402


class TestSnappy:
    def test_fileexts(self):
        assert SnappyCodec.fileexts() == ["snappy", "sz"]

    def test_openclose(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        iterable.close()

    def test_parsesimple_readone(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.close()

    def test_parsesimple_reset(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = iterable.read()
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_next(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = next(iterable)
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = next(iterable)
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_count(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for _row in iterable:
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_parsesimple_iterateall(self):
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        iterable.close()

    def test_write_read(self):
        codecobj = SnappyCodec("testdata/2cols6rows_test.csv.snappy", mode="w")
        iterable = CSVIterable(codec=codecobj, mode="w", keys=["id", "name"])
        for row in FIXTURES:
            iterable.write(row)
        iterable.close()
        codecobj = SnappyCodec("fixtures/2cols6rows.csv.snappy", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_roundtrip_jsonl(self, tmp_path):
        from iterable.helpers.detect import open_iterable

        path = str(tmp_path / "roundtrip.jsonl.snappy")
        with open_iterable(path, mode="w") as dest:
            for row in FIXTURES:
                dest.write(row)
        with open_iterable(path) as source:
            rows = list(source)
        assert rows == FIXTURES

    def test_roundtrip_own_output(self, tmp_path):
        """Files written by SnappyCodec are read back correctly (framed format)."""
        path = str(tmp_path / "roundtrip.csv.snappy")
        codecobj = SnappyCodec(path, mode="w")
        iterable = CSVIterable(codec=codecobj, mode="w", keys=["id", "name"])
        for row in FIXTURES:
            iterable.write(row)
        iterable.close()

        codecobj = SnappyCodec(path, mode="r")
        iterable = CSVIterable(codec=codecobj)
        rows = list(iterable)
        iterable.close()
        assert rows == FIXTURES


class TestSnappyStreaming:
    """Framed snappy files must be processed lazily in bounded memory."""

    ROWS = 200_000  # ~ tens of MB of plaintext

    def _write_large(self, path):
        import snappy as _snappy

        compressor = _snappy.StreamCompressor()
        with open(path, "wb") as f:
            f.write(compressor.compress(b"id,name\r\n"))
            for i in range(self.ROWS):
                f.write(compressor.compress(f"{i},name-{i}-{'x' * 100}\r\n".encode()))

    def test_framed_read_is_lazy_wrapper(self, tmp_path):
        import io

        path = str(tmp_path / "large.csv.snappy")
        self._write_large(path)
        codecobj = SnappyCodec(path, mode="r")
        fobj = codecobj.open()
        assert isinstance(fobj, io.BufferedReader), "framed snappy should stream, not buffer into BytesIO"
        codecobj.close()

    def test_large_roundtrip_bounded_memory(self, tmp_path):
        import tracemalloc

        path = str(tmp_path / "large.csv.snappy")
        self._write_large(path)
        uncompressed_size = self.ROWS * 110

        codecobj = SnappyCodec(path, mode="r")
        iterable = CSVIterable(codec=codecobj)
        tracemalloc.start()
        n = 0
        for row in iterable:
            assert row["id"] == str(n)
            n += 1
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        iterable.close()

        assert n == self.ROWS
        # Streaming keeps peak allocation far below the uncompressed payload.
        assert peak < uncompressed_size / 4, f"peak {peak} suggests full-buffer decompression"


class TestTruncated:
    """A file that breaks off is an error, as for gzip."""

    LINES = [f'{{"id": "{number}", "name": "name {number}"}}\n'.encode() for number in range(20_000)]

    @staticmethod
    def _compress(data):
        """Chunks of 1000 bytes."""
        compressor = snappy.StreamCompressor()
        return b"".join(compressor.compress(data[start : start + 1000]) for start in range(0, len(data), 1000))

    def _read(self, data):
        return SnappyCodec(fileobj=io.BytesIO(data), mode="rb", open_it=True).fileobj()

    @pytest.mark.parametrize("limit", [1, 3, None])
    def test_every_position(self, limit):
        """The format has no end marker, so a file that ends after a whole chunk looks complete."""

        class Source(io.BytesIO):
            """Gives at most ``limit`` bytes at a time after the stream header."""

            def read(self, size=-1):
                return super().read(size if limit is None or self.tell() < 10 else min(size, limit))

        compressor = snappy.StreamCompressor()
        chunks = [(compressor.compress(data), data) for data in (b"first", b"text " * 40, bytes(range(90)))]
        ends = {10: b""}  # the stream header
        size, text = 0, b""
        for chunk, data in chunks:
            size, text = size + len(chunk), text + data
            ends[size] = text
        compressed = b"".join(chunk for chunk, _ in chunks)
        for cut in range(10, len(compressed) + 1):
            stream = SnappyCodec(fileobj=Source(compressed[:cut]), mode="rb", open_it=True).fileobj()
            if cut in ends:
                assert stream.read() == ends[cut]
            else:
                for _ in range(2):
                    with pytest.raises(EOFError):
                        stream.read()

    def test_empty_file_has_no_data(self):
        assert self._read(b"").read() == b""

    def test_rows_before_the_break_are_read(self, tmp_path):
        path = tmp_path / "cut.jsonl.snappy"
        path.write_bytes(self._compress(b"".join(self.LINES))[:-20])
        rows = []
        with open_iterable(str(path)) as source:
            with pytest.raises(EOFError):
                for row in source:
                    rows.append(row)
        assert 0 < len(rows) < len(self.LINES)
        assert rows == [{"id": str(number), "name": f"name {number}"} for number in range(len(rows))]

    def test_error_policy(self, tmp_path):
        path = tmp_path / "cut.csv.snappy"
        lines = [f"{number},name {number}\n".encode() for number in range(20_000)]
        path.write_bytes(self._compress(b"id,name\n" + b"".join(lines))[:-20])
        with open_iterable(str(path), iterableargs={"encoding": "utf-8"}) as source:
            with pytest.raises(FormatParseError, match="Compressed file ended"):
                list(source)
        with open_iterable(str(path), iterableargs={"encoding": "utf-8", "on_error": "skip"}) as source:
            assert 0 < len(list(source)) < len(lines)
