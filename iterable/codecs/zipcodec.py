from __future__ import annotations

import zipfile
from typing import Any

from ..base import BaseCodec
from ..exceptions import WriteNotSupportedError
from ._archive import select_member
from ._stream import get_underlying_fileobj


class ZIPCodec(BaseCodec):
    """Reads one file of a ZIP archive.

    The first file is read by default, with a warning that names the other files when there are
    any. ``options={"member": "stops.txt"}`` picks a file by its path in the archive or by its name.
    """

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
        self.compression_level = compression_level
        if mode == "rb":
            mode = "r"
        # Set before ``super().__init__``, which opens the archive when ``open_it`` is true.
        self.member: str | None = options.get("member")
        self._warned = False
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> zipfile.ZipFile:
        if "r" not in self.mode:
            raise WriteNotSupportedError("zip", "the ZIP codec is read-only")
        source = get_underlying_fileobj(self, zipfile.ZipExtFile) or self.filename
        self._archiveobj = zipfile.ZipFile(source, mode=self.mode)
        try:
            names = [info.filename for info in self._archiveobj.infolist() if not info.is_dir()]
            self._fileobj = self._archiveobj.open(select_member(self, names, "ZIP"), "r")
        except BaseException:
            self._archiveobj.close()
            self._archiveobj = None
            raise
        return self._fileobj

    def close(self) -> None:
        if self._fileobj is not None:
            self._fileobj.close()
            self._fileobj = None
        if getattr(self, "_archiveobj", None) is not None:
            self._archiveobj.close()
            self._archiveobj = None

    @staticmethod
    def id():
        return "zip"

    @staticmethod
    def fileexts() -> list[str]:
        return [
            "zip",
        ]
