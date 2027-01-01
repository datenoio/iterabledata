from __future__ import annotations

import os
import zipfile
from typing import Any

from ..base import BaseCodec
from ._archive import select_member
from ._stream import close_base_file, get_underlying_fileobj

# The type returned by ``ZipFile.open(name, "w")`` has no public name.
_ZIP_WRITER = getattr(zipfile, "_ZipWriteFile", zipfile.ZipExtFile)


class ZIPCodec(BaseCodec):
    """Reads one file of a ZIP archive, or writes an archive with one file.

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
        # Members of an archive are always binary, and ``zipfile`` accepts only these modes.
        mode = {"rb": "r", "wb": "w"}.get(mode, mode)
        # Set before ``super().__init__``, which opens the archive when ``open_it`` is true.
        self.member: str | None = options.get("member")
        self._warned = False
        super().__init__(filename, fileobj=fileobj, mode=mode, open_it=open_it, options=options)

    def open(self) -> Any:
        """Open the selected file of the archive, or the only one of a new archive."""
        source = get_underlying_fileobj(self, (zipfile.ZipExtFile, _ZIP_WRITER)) or self.filename
        if self.mode == "w":
            self._archiveobj = zipfile.ZipFile(
                source, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=self.compression_level
            )
            # The size is not known in advance, and without ZIP64 it is limited to 2 GiB.
            self._fileobj = self._archiveobj.open(self._member_name(), "w", force_zip64=True)
            return self._fileobj
        self._archiveobj = zipfile.ZipFile(source, mode=self.mode)
        try:
            names = [info.filename for info in self._archiveobj.infolist() if not info.is_dir()]
            self._fileobj = self._archiveobj.open(select_member(self, names, "ZIP"), "r")
        except BaseException:
            self._archiveobj.close()
            self._archiveobj = None
            raise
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
