import gzip
import io
import os
import random
import tarfile

import pytest
from fixdata import FIXTURES
from optional_datatypes import require_codec

from iterable import open_iterable
from iterable.datatypes import CSVIterable
from iterable.exceptions import FormatParseError

ZSTDCodec = require_codec("ZSTDCodec")


class TestZSTD:
    def test_fileexts(self):
        assert ZSTDCodec.fileexts() == ["zstd", "zst"]

    def test_openclose(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        iterable.close()

    def test_parsesimple_readone(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.close()

    def test_parsesimple_reset(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = iterable.read()
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_next(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        row = next(iterable)
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = next(iterable)
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_count(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for _row in iterable:
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_parsesimple_iterateall(self):
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        iterable.close()

    def test_write_read(self):
        codecobj = ZSTDCodec("testdata/2cols6rows_test.csv.zst", mode="wb")
        iterable = CSVIterable(codec=codecobj, mode="w", keys=["id", "name"])
        for row in FIXTURES:
            iterable.write(row)
        iterable.close()
        codecobj = ZSTDCodec("fixtures/2cols6rows.csv.zst", mode="rb")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        assert n == len(FIXTURES)
        iterable.close()


def _compress(data):
    import zstandard

    return zstandard.ZstdCompressor().compress(data)


class TestZSTDSeek:
    """The codec stream has the same positions as the decompressed file."""

    DATA = bytes(random.Random(0).choices(b"abcdefgh", k=700_000))

    def _open(self, tmp_path):
        path = tmp_path / "data.zst"
        # Several frames, as parallel compressors write them.
        path.write_bytes(b"".join(_compress(self.DATA[n : n + 90_000]) for n in range(0, len(self.DATA), 90_000)))
        return ZSTDCodec(str(path), mode="rb", open_it=True)

    def test_seek_like_a_plain_file(self, tmp_path):
        size = len(self.DATA)
        rng = random.Random(1)
        plain = io.BytesIO(self.DATA)
        with self._open(tmp_path) as codec:
            stream = codec.fileobj()
            assert stream.seekable()
            for _ in range(60):
                whence = rng.choice([os.SEEK_SET, os.SEEK_CUR, os.SEEK_END])
                base = {os.SEEK_SET: 0, os.SEEK_CUR: plain.tell(), os.SEEK_END: size}[whence]
                offset = rng.randrange(0, size + 10) - base
                assert stream.seek(offset, whence) == min(plain.seek(base + offset), size)
                plain.seek(stream.tell())
                length = rng.choice([1, 100, 200_000])
                assert stream.read(length) == plain.read(length)
                assert stream.tell() == plain.tell()

    def test_seek_before_the_start(self, tmp_path):
        """ZIP and other readers look for a footer this way and expect the error of a plain file."""
        with self._open(tmp_path) as codec:
            with pytest.raises(OSError):
                codec.fileobj().seek(-len(self.DATA) - 1, os.SEEK_END)

    def test_given_file_object_starts_at_its_position(self):
        source = io.BytesIO(b"header" + _compress(self.DATA))
        source.seek(6)
        codec = ZSTDCodec(fileobj=source, mode="rb", open_it=True)
        stream = codec.fileobj()
        assert stream.read(10) == self.DATA[:10]
        assert stream.seek(-10, os.SEEK_END) == len(self.DATA) - 10
        assert stream.read() == self.DATA[-10:]
        assert stream.seek(0) == 0
        assert stream.read() == self.DATA
        codec.close()
        assert not source.closed

    def test_pipe_reads_forward(self):
        reader, writer = os.pipe()
        with open(writer, "wb") as sink:
            sink.write(_compress(b"a,b\n1,2\n"))
        with open(reader, "rb") as source:
            stream = ZSTDCodec(fileobj=source, mode="rb", open_it=True).fileobj()
            assert not stream.seekable()
            assert stream.seek(0) == 0
            assert stream.read() == b"a,b\n1,2\n"
            with pytest.raises(OSError):
                stream.seek(0)

    def test_file_is_closed(self, tmp_path):
        codec = self._open(tmp_path)
        source = codec.fileobj().raw._source
        codec.close()
        assert source.closed


class TestZSTDTruncated:
    """A file that breaks off is an error, as for gzip."""

    ROWS = [{"id": str(number), "name": f"name {number}"} for number in range(200)]

    class Source(io.BytesIO):
        """Gives at most ``limit`` bytes at a time, as a pipe or a socket can."""

        limit = None

        def read(self, size=-1):
            return super().read(size if self.limit is None else min(size, self.limit))

    def _csv(self, tmp_path):
        """The rows in two frames; the second one breaks off."""
        lines = [f"{row['id']},{row['name']}\n".encode() for row in self.ROWS]
        path = tmp_path / "cut.csv.zst"
        path.write_bytes(_compress(b"id,name\n" + b"".join(lines[:150])) + _compress(b"".join(lines[150:]))[:-5])
        return str(path)

    @pytest.mark.parametrize("limit", [1, 7, None])
    def test_every_position(self, limit):
        """Only the end of a frame is an end of the data."""
        import zstandard

        blocks = zstandard.ZstdCompressor(write_checksum=True).compressobj()
        several_blocks = b"".join(
            blocks.compress(data) + blocks.flush(zstandard.COMPRESSOBJ_FLUSH_BLOCK)
            for data in (b"text " * 9, b"a" * 300_000, bytes(range(40)))
        )
        frames = [
            (_compress(b"first"), b"first"),
            (several_blocks + blocks.flush(), b"text " * 9 + b"a" * 300_000 + bytes(range(40))),
            (b"\x5a\x2a\x4d\x18" + (20).to_bytes(4, "little") + b"(" * 20, b""),  # skippable
            (_compress(b""), b""),
            (zstandard.ZstdCompressor(write_content_size=False).compress(b"last"), b"last"),
        ]
        ends = {0: b""}
        for frame, data in frames:
            ends[max(ends) + len(frame)] = ends[max(ends)] + data
        compressed = b"".join(frame for frame, _ in frames)
        for cut in range(len(compressed) + 1):
            source = self.Source(compressed[:cut])
            source.limit = limit
            stream = ZSTDCodec(fileobj=source, mode="rb", open_it=True).fileobj()
            if cut in ends:
                assert stream.read() == ends[cut]
                assert stream.read() == b""
            else:
                for _ in range(2):
                    with pytest.raises(EOFError):
                        stream.read()

    def test_seek_from_the_end(self):
        stream = ZSTDCodec(fileobj=io.BytesIO(_compress(b"abc" * 100)[:-1]), mode="rb", open_it=True).fileobj()
        with pytest.raises(EOFError):
            stream.seek(0, os.SEEK_END)

    @pytest.mark.parametrize(
        "name, module",
        [
            ("2cols6rows.csv", None),
            ("2cols6rows_flat.jsonl", None),
            ("2cols6rows_array.json", None),
            ("2cols6rows_flat.bson", "bson"),
            ("2cols6rows.parquet", "pyarrow"),
            ("2cols6rows.arrow", "pyarrow"),
            ("2cols6rows.orc", "pyarrow.orc"),
        ],
    )
    def test_same_error_as_gzip(self, tmp_path, name, module):
        if module:
            pytest.importorskip(module)
        with open(f"fixtures/{name}", "rb") as source:
            data = source.read()
        errors = []
        for extension, compress in (("gz", gzip.compress), ("zst", _compress)):
            path = tmp_path / f"{name}.{extension}"
            path.write_bytes(compress(data)[:-9])
            with pytest.raises(Exception, match="Compressed file ended before the end") as caught:
                with open_iterable(str(path)) as source:
                    list(source)
            errors.append(caught.type)
        assert errors[0] is errors[1]

    def test_rows_before_the_break_are_read(self, tmp_path):
        lines = [f'{{"id": "{row["id"]}", "name": "{row["name"]}"}}\n'.encode() for row in self.ROWS]
        path = tmp_path / "cut.jsonl.zst"
        path.write_bytes(_compress(b"".join(lines[:150])) + _compress(b"".join(lines[150:]))[:-5])
        rows = []
        with open_iterable(str(path)) as source:
            with pytest.raises(EOFError):
                for row in source:
                    rows.append(row)
        assert rows == self.ROWS[:150]

    def test_error_policy(self, tmp_path):
        path = self._csv(tmp_path)
        with open_iterable(path, iterableargs={"encoding": "utf-8"}) as source:
            with pytest.raises(FormatParseError, match="Compressed file ended"):
                list(source)
        with open_iterable(path, iterableargs={"encoding": "utf-8", "on_error": "skip"}) as source:
            assert list(source) == self.ROWS[:150]
            source.reset()
            assert source.read_bulk(1000) == self.ROWS[:150]
        with open_iterable(path, iterableargs={"encoding": "utf-8", "on_error": "warn"}) as source:
            with pytest.warns(UserWarning, match="Compressed file ended") as caught:
                assert list(source) == self.ROWS[:150]
        assert len(caught) == 1


def test_tar_members_do_not_restart_the_archive(tmp_path, monkeypatch):
    """A member that seeks, such as a Parquet file, must not decompress the archive again."""
    pa = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    from iterable.codecs import zstdcodec

    member = io.BytesIO()
    parquet.write_table(pa.table({"id": list(range(50_000))}), member)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as target:
        for number in range(3):
            info = tarfile.TarInfo(f"part{number}.parquet")
            info.size = member.tell()
            target.addfile(info, io.BytesIO(member.getvalue()))
    path = tmp_path / "parts.tar.zst"
    path.write_bytes(_compress(archive.getvalue()))

    def fail(self):
        raise AssertionError("the archive is decompressed again")

    monkeypatch.setattr(zstdcodec._ZstdRawReader, "_rewind", fail)
    with open_iterable(str(path)) as source:
        assert sum(1 for _ in source) == 150_000
