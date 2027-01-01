from __future__ import annotations

import lzma
from typing import Any

from ..base import BaseCodec
from ._stream import close_base_file, get_underlying_fileobj
from .profiles import profile_options, resolve_profile


class LZMACodec(BaseCodec):
    def __init__(
        self,
        filename: str | None = None,
        compression_level: int = 5,
        mode: str = "r",
        open_it: bool = False,
        options: dict = None,
        fileobj: Any = None,
    ):
        if options is None:
            options = {}
        self.profile, self.compression_level = resolve_profile(
            "xz",
            profile=options.get("profile"),
            explicit_level=options.get("compression_level"),
            default_level=compression_level,
        )
        self.effective_settings = profile_options("xz", self.profile, self.compression_level)
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> lzma.LZMAFile:
        kwargs: dict = {"format": lzma.FORMAT_XZ}
        if self.mode in ("w", "wb"):
            kwargs["preset"] = self.compression_level
        source = get_underlying_fileobj(self, lzma.LZMAFile) or self.filename
        self._fileobj = lzma.LZMAFile(source, mode=self.mode, **kwargs)
        return self._fileobj

    def reset(self):
        if self.mode in ["w", "wb"]:
            pass
        else:
            super().reset()

    def close(self) -> None:
        try:
            if self._fileobj is not None:
                self._fileobj.close()
                self._fileobj = None
        finally:
            close_base_file(self)

    @staticmethod
    def id():
        return "xz"

    @staticmethod
    def fileexts() -> list[str]:
        return ["xz", "lzma"]
