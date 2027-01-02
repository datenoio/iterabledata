from __future__ import annotations

from zipfile import ZipFile

from ..base import BaseFileIterable
from ..codecs._archive import data_members
from ..exceptions import FormatNotSupportedError


def archive_files(archive: ZipFile) -> list[str]:
    """Names of the files in an archive, without directories and macOS metadata."""
    return data_members(info.filename for info in archive.infolist() if not info.is_dir())


class ZIPSourceWrapper(BaseFileIterable):
    """Read-only wrapper that iterates over entries in a ZIP archive.

    Subclasses implement ``read_single()``, which reads from ``current_file`` and raises
    ``StopIteration`` at its end. ``read()`` then goes on with the next file.
    """

    datamode = "binary"
    # ``open_iterable()`` does not use this codec: the reader opens the archive from its path.
    archive_codec = "zip"

    def __init__(
        self,
        filename: str,
        binary: bool = False,
        mode: str = "r",
        options: dict | None = None,
    ):
        if options is None:
            options = {}
        self._entry_mode = "rb" if binary else "r"
        self._archive: ZipFile | None = None
        self.filenames: list[str] = []
        self.filenum = 0
        self.filepos = 0
        self.globalpos = 0
        self.current_file = None
        super().__init__(
            filename=filename,
            binary=binary,
            mode=mode,
            noopen=True,
            options=options,
        )
        self._open_archive()

    @property
    def fobj(self) -> ZipFile | None:
        return self._archive

    @fobj.setter
    def fobj(self, value: ZipFile | None) -> None:
        self._archive = value

    def _open_archive(self) -> None:
        if self.filename is None:
            raise ValueError("ZIPSourceWrapper requires a filename")
        self._archive = ZipFile(self.filename, mode="r")
        self.filenames = archive_files(self._archive)
        self._open_entry(0)

    def _close_entry(self) -> None:
        if self.current_file is not None:
            self.current_file.close()
            self.current_file = None

    def _open_entry(self, filenum: int) -> bool:
        """Open a file by its position in ``filenames``; False if there is none."""
        self._close_entry()
        if self._archive is None or filenum >= len(self.filenames):
            return False
        self.filenum = filenum
        self.filepos = 0
        self.current_file = self._archive.open(self.filenames[filenum], mode=self._entry_mode)
        return True

    @staticmethod
    def id() -> str:
        return "zipped"

    def reset(self) -> None:
        """Reset to the first file in the archive."""
        if getattr(self, "_closed", False):
            raise ValueError("Cannot reset a closed iterable")
        self.globalpos = 0
        self._open_entry(0)
        if self._read_ahead_buffer is not None:
            self._read_ahead_buffer.clear()
            self._read_ahead_buffer = None

    def close(self) -> None:
        if getattr(self, "_closed", False):
            return
        self._close_entry()
        super().close()

    def iterfile(self) -> bool:
        """Go to the next file; False if there is none."""
        return self._open_entry(self.filenum + 1)

    def read(self, skip_empty: bool = True) -> dict:
        """Read single record.

        At the end of a file the next one is opened. Files without records are passed over.
        """
        if self._closed:
            raise ValueError("Cannot read from a closed iterable")
        while self.current_file is not None or self.iterfile():
            try:
                return self.read_single()
            except StopIteration:
                self._close_entry()
        raise StopIteration

    def read_single(self):
        """Not implemented single record read."""
        raise FormatNotSupportedError("zipped", "Single record reading is not supported for ZIP files")
