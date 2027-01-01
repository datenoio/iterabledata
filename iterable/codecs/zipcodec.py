from __future__ import annotations

import os
import zipfile
from typing import Any

from ..base import BaseCodec
from ..exceptions import ReadError
from ._stream import close_base_file, get_underlying_fileobj

# The type returned by ``ZipFile.open(name, "w")`` has no public name.
_ZIP_WRITER = getattr(zipfile, "_ZipWriteFile", zipfile.ZipExtFile)


class ZIPCodec(BaseCodec):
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
        # Members of an archive are always binary, and ``zipfile`` accepts only these modes.
        mode = {"rb": "r", "wb": "w"}.get(mode, mode)
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> Any:
        """Open the first file of the archive, or the only one of a new archive."""
        source = get_underlying_fileobj(self, (zipfile.ZipExtFile, _ZIP_WRITER)) or self.filename
        if self.mode == "w":
            self._archiveobj = zipfile.ZipFile(
                source, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=self.compression_level
            )
            # The size is not known in advance, and without ZIP64 it is limited to 2 GiB.
            self._fileobj = self._archiveobj.open(self._member_name(), "w", force_zip64=True)
            return self._fileobj
        self._archiveobj = zipfile.ZipFile(source, mode=self.mode)
        fnames = [name for name in self._archiveobj.namelist() if not name.endswith("/")]
        if not fnames:
            self._archiveobj.close()
            self._archiveobj = None
            raise ReadError("The ZIP archive contains no files", filename=self.filename, error_code="EMPTY_ARCHIVE")
        self._fileobj = self._archiveobj.open(fnames[0], "r")
        return self._fileobj

    def _member_name(self) -> str:
        """Name of the file in a new archive: ``data.csv`` for ``data.csv.zip``."""
        name = os.path.basename(str(self.filename or ""))
        stem, extension = os.path.splitext(name)
        return (stem if extension.lower() == ".zip" else name) or "data"

    def close(self) -> None:
        try:
            if self._fileobj is not None:
                self._fileobj.close()
                self._fileobj = None
        finally:
            try:
                archive, self._archiveobj = getattr(self, "_archiveobj", None), None
                if archive is not None:
                    archive.close()
            finally:
                close_base_file(self)

    @staticmethod
    def id():
        return "zip"

    @staticmethod
    def fileexts() -> list[str]:
        return [
            "zip",
        ]
