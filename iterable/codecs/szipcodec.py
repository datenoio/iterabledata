from __future__ import annotations

import tempfile
from typing import IO, Any

from ..base import BaseCodec
from ..exceptions import WriteNotSupportedError
from ._archive import select_member
from ._stream import get_underlying_fileobj, keep_original_fileobj

try:
    import py7zr
    from py7zr.io import Py7zIO, WriterFactory

    HAS_PY7ZR = True
except ImportError:  # also py7zr < 1.0, which cannot extract to a file object
    HAS_PY7ZR = False
    py7zr = None
    Py7zIO = WriterFactory = object


class _FileOutput(Py7zIO):
    """Passes the data of one archive member to a file object."""

    def __init__(self, target: IO[bytes]):
        self._target = target
        self._size = 0

    def write(self, s: bytes | bytearray) -> int:
        self._size += len(s)
        return self._target.write(s)

    def read(self, size: int | None = None) -> bytes:
        return self._target.read(-1 if size is None else size)

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._target.seek(offset, whence)

    def flush(self) -> None:
        self._target.flush()

    def size(self) -> int:
        return self._size


class _FileOutputFactory(WriterFactory):
    """Sends the extracted member to ``target`` instead of a path taken from the archive."""

    def __init__(self, target: IO[bytes]):
        self._target = target

    def create(self, filename: str) -> Any:
        return _FileOutput(self._target)


class SZipCodec(BaseCodec):
    """Reads one file of a 7z archive.

    The first file is read by default, with a warning that names the other files when there are
    any. ``options={"member": "stops.txt"}`` picks a file by its path in the archive or by its name.

    py7zr cannot read a member as a stream, so the file is unpacked to a temporary file first. The
    disk needs room for the unpacked data. Memory use does not depend on its size, but py7zr unpacks
    chunks of up to 128 MB, so very repetitive data can take a few hundred megabytes.
    """

    def __init__(
        self,
        filename: str | None = None,
        compression_level: int = 5,
        mode: str = "r",
        open_it: bool = False,
        options: dict | None = None,
        fileobj: Any = None,
    ):
        if options is None:
            options = {}
        self.compression_level = compression_level
        if mode == "rb":
            mode = "r"
        self.mode = mode
        # Set before ``super().__init__``, which opens the archive when ``open_it`` is true.
        self.member: str | None = options.get("member")
        self._warned = False
        if fileobj is not None:
            keep_original_fileobj(self, fileobj)
        super().__init__(filename, mode=mode, open_it=open_it, options=options)

    def open(self) -> None:
        if "r" not in self.mode:
            raise WriteNotSupportedError("7z", "7z archives can only be read")
        if not HAS_PY7ZR:
            raise ImportError(
                "7z support requires py7zr 1.0 or later. Install with: pip install 'iterabledata[compression]'"
            )
        self.close()
        source = get_underlying_fileobj(self, ()) or self.filename
        output = tempfile.TemporaryFile()
        try:
            with py7zr.SevenZipFile(source, mode="r") as archive:
                names = [info.filename for info in archive.list() if not info.is_directory]
                member = select_member(self, names, "7z")
                archive.extract(targets=[member], factory=_FileOutputFactory(output))
            output.seek(0)
        except BaseException:
            output.close()
            raise
        self._fileobj = output

    def close(self) -> None:
        if self._fileobj is not None:
            self._fileobj.close()
            self._fileobj = None

    @staticmethod
    def fileexts() -> list[str]:
        return [
            "7z",
        ]
