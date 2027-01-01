from __future__ import annotations

from typing import Any

import lz4.frame

from ..base import BaseCodec
from ._stream import close_base_file, get_underlying_fileobj
from .profiles import profile_options, resolve_profile


class LZ4Codec(BaseCodec):
    def __init__(
        self,
        filename: str | None = None,
        compression_level: int = lz4.frame.COMPRESSIONLEVEL_MINHC,
        mode: str = "r",
        open_it: bool = False,
        options: dict = None,
        fileobj: Any = None,
    ):
        if options is None:
            options = {}
        self.profile, self.compression_level = resolve_profile(
            "lz4",
            profile=options.get("profile"),
            explicit_level=options.get("compression_level"),
            default_level=compression_level,
        )
        self.effective_settings = profile_options("lz4", self.profile, self.compression_level)
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> lz4.frame.LZ4FrameFile:
        source = get_underlying_fileobj(self, lz4.frame.LZ4FrameFile) or self.filename
        self._fileobj = lz4.frame.open(source, mode=self.mode, compression_level=self.compression_level)
        return self._fileobj

    def close(self):
        try:
            self._fileobj.close()
        finally:
            close_base_file(self)

    @staticmethod
    def id():
        return "lz4"

    @staticmethod
    def fileexts() -> list[str]:
        return [
            "lz4",
        ]
