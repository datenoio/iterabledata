from __future__ import annotations

import errno
import io
import os
from typing import IO, Any

import zstandard as zstd

from ..base import BaseCodec
from ..helpers.output import open_output
from ._stream import close_base_file, get_underlying_fileobj, stream_position
from ._zstd_frames import ZstdFrameTracker
from .profiles import profile_options, resolve_profile

_BUFFER_SIZE = zstd.DECOMPRESSION_RECOMMENDED_OUTPUT_SIZE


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
        self._frames = ZstdFrameTracker(self._source)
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
