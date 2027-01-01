from __future__ import annotations

import posixpath
import warnings
import zipfile
from typing import Any

from ..base import BaseCodec
from ..exceptions import ReadError, WriteNotSupportedError
from ._stream import get_underlying_fileobj


def _data_members(archive: zipfile.ZipFile) -> list[str]:
    """Names of the files in the archive, without directories and macOS metadata."""
    return [
        info.filename
        for info in archive.infolist()
        if not info.is_dir()
        and not info.filename.startswith("__MACOSX/")
        and posixpath.basename(info.filename) != ".DS_Store"
    ]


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
            self._fileobj = self._archiveobj.open(self._select_member(), "r")
        except BaseException:
            self._archiveobj.close()
            self._archiveobj = None
            raise
        return self._fileobj

    def _select_member(self) -> str:
        """Name of the archive file to read; warns when other files are left unread."""
        members = _data_members(self._archiveobj)
        if self.member is not None:
            chosen = [name for name in members if name == self.member]
            chosen = chosen or [name for name in members if posixpath.basename(name) == self.member]
            if len(chosen) != 1:
                problem = "matches several files" if chosen else "is not in the ZIP archive"
                raise ReadError(
                    f"member={self.member!r} {problem}; found: {', '.join(chosen or members) or 'none'}",
                    filename=self.filename,
                    error_code="RESOURCE_REQUIREMENT_NOT_MET",
                )
            return chosen[0]
        if not members:
            raise ReadError(
                "ZIP archive holds no files", filename=self.filename, error_code="RESOURCE_REQUIREMENT_NOT_MET"
            )
        if len(members) > 1 and not self._warned:
            self._warned = True
            warnings.warn(
                f"ZIP archive {self.filename or '<stream>'} holds {len(members)} files; only {members[0]!r} is read. "
                f"Pass codecargs={{'member': ...}} to read another one: {', '.join(members[1:11])}"
                + (f" and {len(members) - 11} more" if len(members) > 11 else ""),
                UserWarning,
                stacklevel=2,
            )
        return members[0]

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
