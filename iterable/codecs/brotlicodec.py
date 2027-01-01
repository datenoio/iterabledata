from __future__ import annotations

from typing import Any

import brotli_file

from ..base import BaseCodec
from ._stream import close_base_file, get_underlying_fileobj
from .profiles import profile_options, resolve_profile

BROTLI_DEFAULT_COMPRESSION_LEVEL = 11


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
