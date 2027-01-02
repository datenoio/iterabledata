import io
import os
import random
import tarfile

import pytest
from fixdata import FIXTURES
from optional_datatypes import require_codec

from iterable import open_iterable
from iterable.datatypes import CSVIterable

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
