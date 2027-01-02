from __future__ import annotations

import errno
import io
import os
from typing import IO, Any

import zstandard as zstd

from ..base import BaseCodec
from ..helpers.output import open_output
from ._stream import close_base_file, get_underlying_fileobj, stream_position
from .profiles import profile_options, resolve_profile

_BUFFER_SIZE = zstd.DECOMPRESSION_RECOMMENDED_OUTPUT_SIZE

_FRAME_MAGIC = 0xFD2FB528
_SKIPPABLE_MAGIC = 0x184D2A50  # the last four bits are free


class _FrameTracker:
    """Source of a ``zstandard`` reader that knows if the data read so far ends with a whole frame.

    ``ZstdDecompressionReader`` takes the end of its source for the end of the data, also inside a
    frame. ``ZstdDecompressor.decompressobj()`` has ``eof``, but returns everything that its input
    expands to at once, which for repetitive data is the whole file. So this follows the frame and
    block headers (RFC 8878, section 3.1) in the compressed bytes that the reader asks for.
    """

    def __init__(self, source: IO[bytes]) -> None:
        self._source = source
        self._skip = 0  # bytes before the next header that are not read yet
        self._rest = b""  # start of a header that is not read completely
        self._in_frame = False
        self._checksum_size = 0
        self._unknown = False

    @property
    def truncated(self) -> bool:
        return not self._unknown and bool(self._in_frame or self._skip or self._rest)

    def read(self, size: int = -1) -> bytes:
        data = self._source.read(size)
        if data and not self._unknown:
            self._follow(self._rest + data)
        return data

    def _follow(self, data: bytes) -> None:
        pos, end = self._skip, len(data)
        while pos < end:
            if self._in_frame:
                pos = self._follow_blocks(data, pos, end)
                if self._in_frame:
                    break
            elif end - pos < 8:  # every frame is longer than this or, if skippable, has an 8-byte header
                break
            else:
                pos += self._frame_header_size(data[pos : pos + 8])
                if self._unknown:
                    return
        self._rest = data[pos:]
        self._skip = max(pos - end, 0)

    def _frame_header_size(self, header: bytes) -> int:
        """Size of the header at the start of a frame; for a skippable frame, of the whole frame."""
        magic = int.from_bytes(header[:4], "little")
        if magic & ~0xF == _SKIPPABLE_MAGIC:
            return 8 + int.from_bytes(header[4:], "little")
        if magic != _FRAME_MAGIC:
            self._unknown = True  # the decompressor reports it
            return 0
        descriptor = header[4]
        single_segment = descriptor >> 5 & 1
        self._in_frame = True
        self._checksum_size = descriptor & 4
        window_size = 1 - single_segment
        dictionary_size = (0, 1, 2, 4)[descriptor & 3]
        content_size = (single_segment, 2, 4, 8)[descriptor >> 6]
        return 5 + window_size + dictionary_size + content_size

    def _follow_blocks(self, data: bytes, pos: int, end: int) -> int:
        """Position after the last block, or of the first block header that is not in ``data``."""
        while pos + 3 <= end:
            header = data[pos] | data[pos + 1] << 8 | data[pos + 2] << 16
            # A block of type 1 repeats one byte; its size is the decompressed one.
            pos += 4 if header & 6 == 2 else 3 + (header >> 3)
            if header & 1:
                self._in_frame = False
                return pos + self._checksum_size
        return pos


class _ZstdRawReader(io.RawIOBase):
    """Decompressed bytes of a Zstandard stream, with ``seek()`` in both directions.

    ``zstandard`` readers only go forward. As in the standard library's gzip, bz2 and xz files, a
    seek backwards starts again from the first byte and a seek from the end decompresses everything
    to find the size. Nothing is kept in memory for that, so reading forward stays streaming.
    """

    def __init__(self, source: IO[bytes], closefd: bool) -> None:
        self._source = source
        self._closefd = closefd
        self._start = stream_position(source)
        self._pos = 0
        self._size: int | None = None
        self._reader = self._new_reader()

    def _new_reader(self) -> Any:
        self._frames = _FrameTracker(self._source)
        return zstd.ZstdDecompressor().stream_reader(self._frames, closefd=False)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        if self.closed:
            raise ValueError("I/O operation on closed file")
        return self._start is not None and bool(getattr(self._source, "seekable", lambda: False)())

    def readinto(self, buffer: Any) -> int:
        count = int(self._reader.readinto(buffer))
        if count:
            self._pos += count
        elif len(buffer):
            if self._frames.truncated:
                raise EOFError("Compressed file ended before the end of the last Zstandard frame was reached")
            self._size = self._pos
        return count

    def tell(self) -> int:
        return self._pos

    def _skip(self, count: int | None) -> None:
        """Read ``count`` bytes, or everything that is left with None, without keeping them."""
        scratch = memoryview(bytearray(_BUFFER_SIZE))
        while count is None or count > 0:
            done = self.readinto(scratch if count is None else scratch[:count])
            if not done:
                return
            if count is not None:
                count -= done

    def _rewind(self) -> None:
        assert self._start is not None
        self._source.seek(self._start)
        self._reader = self._new_reader()
        self._pos = 0

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if not self.seekable():
            raise io.UnsupportedOperation("underlying stream is not seekable")
        if whence == os.SEEK_CUR:
            offset += self._pos
        elif whence == os.SEEK_END:
            if self._size is None:
                self._skip(None)
            offset += self._size or 0
        elif whence != os.SEEK_SET:
            raise ValueError(f"Invalid whence: {whence}")
        if offset < 0:
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
        if offset < self._pos:
            self._rewind()
        self._skip(offset - self._pos)
        return self._pos

    def close(self) -> None:
        if not self.closed:
            try:
                if self._closefd:
                    self._source.close()
            finally:
                super().close()


class ZstdReader(io.BufferedReader):
    """Buffered reader over a Zstandard stream."""

    def __init__(self, source: IO[bytes], closefd: bool = True) -> None:
        super().__init__(_ZstdRawReader(source, closefd), _BUFFER_SIZE)

    def seek(self, target: int, whence: int = os.SEEK_SET, /) -> int:
        # Readers go to the start before they read. That must also work for a pipe.
        if whence == os.SEEK_SET and target == self.tell():
            return target
        return super().seek(target, whence)


class ZSTDCodec(BaseCodec):
    def __init__(
        self,
        filename: str | None = None,
        compression_level: int = 19,
        mode: str = "rb",
        open_it: bool = False,
        options: dict = None,
        fileobj: Any = None,
    ):
        if options is None:
            options = {}
        # Allow compression_level to be set from options (codecargs)
        self.profile, self.compression_level = resolve_profile(
            "zstd",
            profile=options.get("profile"),
            explicit_level=options.get("compression_level"),
            default_level=compression_level,
        )
        self.effective_settings = profile_options("zstd", self.profile, self.compression_level)
        rmode = "rb" if mode in ["r", "rb"] else "wb"
        self._base_file = None  # Store base file for proper cleanup
        super().__init__(filename, fileobj=fileobj, mode=rmode, open_it=open_it, options=options)

    def open(self) -> Any:
        # If fileobj was provided (e.g., from cloud storage), use it
        if self._fileobj is not None or getattr(self, "_original_fileobj", None) is not None:
            underlying = get_underlying_fileobj(
                self,
                (ZstdReader, zstd.ZstdCompressionWriter),
            )
            if underlying is None:
                raise ValueError("ZSTDCodec cannot determine underlying file object")
            if "r" in self.mode or "rb" in self.mode:
                # Reading: create decompression reader
                self._fileobj = ZstdReader(underlying, closefd=False)
            else:
                # Writing: create compression writer
                cctx = zstd.ZstdCompressor(level=self.compression_level)
                self._fileobj = cctx.stream_writer(underlying, closefd=False)
        elif self.filename is not None:
            # Open from filename as usual
            # zstd.open() doesn't support compression level, so we need to handle it manually
            if "r" in self.mode or "rb" in self.mode:
                # Reading: the decompression level doesn't matter
                self._fileobj = ZstdReader(open(self.filename, "rb"))
            else:
                # Writing: open file and wrap with compressor to use compression level
                self._base_file = open_output(self.filename, "wb")
                cctx = zstd.ZstdCompressor(level=self.compression_level)
                self._fileobj = cctx.stream_writer(self._base_file)
        else:
            raise ValueError("ZSTDCodec requires either filename or fileobj")
        return self._fileobj

    def reset(self):
        self.close()
        self._fileobj = self.open()

    def close(self) -> None:
        try:
            if self._fileobj is not None:
                self._fileobj.close()
                self._fileobj = None
        finally:
            close_base_file(self)

    @staticmethod
    def id():
        return "zst"

    @staticmethod
    def fileexts() -> list[str]:
        return ["zstd", "zst"]
