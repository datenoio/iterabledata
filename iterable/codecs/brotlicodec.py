from __future__ import annotations

import io
from typing import Any

import brotli_file

from ..base import BaseCodec
from ._stream import close_base_file, get_underlying_fileobj
from .profiles import profile_options, resolve_profile

BROTLI_DEFAULT_COMPRESSION_LEVEL = 11


class _BrotliDecompressor(brotli_file._BrotliDecompressor):
    """Decompressor that knows if its input ends inside a stream. An empty file does not."""

    started = False

    def decompress(self, raw: bytes, size: int) -> bytes:
        self.started = self.started or bool(raw)
        return super().decompress(raw, size)

    @property
    def truncated(self) -> bool:
        return self.started and not self.decompressor.is_finished()


class _BrotliReader(brotli_file._BrotliReader):
    """``brotli_file`` takes the end of the file for the end of the data, also inside a stream."""

    def read(self, size: int = -1) -> bytes:
        data = super().read(size)
        if not data and size != 0 and self._decompressor.truncated:
            raise EOFError("Compressed file ended before the end of the Brotli stream was reached")
        return data


class BrotliCodec(BaseCodec):
    def __init__(
        self,
        filename: str | None = None,
        compression_level: int = BROTLI_DEFAULT_COMPRESSION_LEVEL,
        mode: str = "r",
        open_it: bool = False,
        options: dict = None,
        fileobj: Any = None,
    ):
        "Code to support Brotli compression"
        if options is None:
            options = {}
        self.profile, self.compression_level = resolve_profile(
            "brotli",
            profile=options.get("profile"),
            explicit_level=options.get("compression_level"),
            default_level=compression_level,
        )
        self.effective_settings = profile_options("brotli", self.profile, self.compression_level)
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> brotli_file.BrotliFile:
        source = get_underlying_fileobj(self, brotli_file.BrotliFile) or self.filename
        self._fileobj = brotli_file.open(source, mode=self.mode, quality=self.compression_level)
        if self._fileobj.readable():
            self._fileobj._buffer = io.BufferedReader(_BrotliReader(self._fileobj.fileobj, _BrotliDecompressor))
        return self._fileobj

    def close(self):
        try:
            self._fileobj.close()
        finally:
            close_base_file(self)

    @staticmethod
    def id():
        return "brotli"

    @staticmethod
    def fileexts() -> list[str]:
        return ["br", "brotli"]
