"""Output files that keep their old content until something is written to them.

``open(path, "w")`` empties an existing file at once, so a writer that is opened and then
abandoned, as in ``pipeline(atomic=True)``, has already destroyed what it was going to replace.
"""

from __future__ import annotations

import io
import locale
import os
import stat
import typing
from typing import Any


class OutputFile(io.FileIO):
    """Binary output file that is emptied by the first write, or by ``close()`` without a write.

    ``discard()`` abandons the output before that and leaves the file as it was.
    """

    def __init__(self, path: str) -> None:
        self._path = os.path.abspath(path)
        self._created = False
        self._pending = False
        self._discarded = False
        super().__init__(path, "w", opener=self._open_untouched)
        info = os.fstat(super().fileno())
        self._state = (info.st_size, info.st_mtime_ns)
        self._pending = stat.S_ISREG(info.st_mode)

    def _open_untouched(self, path: str, flags: int) -> int:
        flags &= ~os.O_TRUNC
        try:
            descriptor = os.open(path, flags | os.O_EXCL, 0o666)
        except FileExistsError:
            return os.open(path, flags, 0o666)
        self._created = True
        return descriptor

    def commit(self) -> None:
        """Empty the file now, as ``open(path, "w")`` does."""
        if self._pending:
            self._pending = False
            super().truncate(0)

    def discard(self, remove_created: bool = True) -> bool:
        """Ignore everything written from now on; False if the old content is already gone.

        A file that did not exist before is removed by ``close()``, unless ``remove_created`` is False.
        """
        state = self._current_state()
        if state != self._state and not (self._created and state[0] == 0):
            return False
        self._discarded = True
        self._created = self._created and remove_created
        return True

    def _current_state(self) -> tuple[int, int]:
        info = os.fstat(super().fileno())
        return info.st_size, info.st_mtime_ns

    def write(self, data: Any) -> int:
        """Write to the file, emptying it first if that has not been done."""
        if self._discarded:
            return memoryview(data).nbytes
        self.commit()
        return typing.cast(int, super().write(data))

    def truncate(self, size: int | None = None) -> int:
        """Change the size of the file."""
        if self._discarded or (self._pending and size == 0):
            return 0
        self.commit()
        return super().truncate(size)

    def fileno(self) -> int:
        """File descriptor. Its user can write without this object, so the file is emptied first."""
        if not self._discarded:
            self.commit()
        return super().fileno()

    def close(self) -> None:
        """Close the file; an output without any data is an empty file."""
        if self.closed:
            return
        try:
            # A library that opened the path itself has written the output: keep that.
            if self._pending and not self._discarded and self._current_state() == self._state:
                self.commit()
        finally:
            super().close()
        if self._discarded and self._created:
            self._remove_empty()

    def _remove_empty(self) -> None:
        """Remove the file that opening the output created."""
        try:
            if os.path.getsize(self._path) == 0:
                os.remove(self._path)
        except OSError:
            pass


def text_encoding(encoding: str | None) -> str:
    """The encoding that ``open()`` uses for ``encoding``, which is never None.

    Python 3.10 looks for a missing encoding with ``fileno()``, and that empties an ``OutputFile``.
    """
    return encoding or locale.getpreferredencoding(False)


def open_output(path: str, mode: str, encoding: str | None = None, newline: str | None = None) -> typing.IO[Any]:
    """``open()`` for mode ``w`` or ``wb`` that empties an existing file only when it is written to.

    Other modes, and paths that are not regular files (``/dev/stdout``), are passed to ``open()``.
    """
    if mode not in ("w", "wb") or (os.path.exists(path) and not os.path.isfile(path)):
        return open(path, mode, encoding=encoding, newline=newline)
    raw = OutputFile(path)
    buffered = io.BufferedWriter(raw)
    if mode == "wb":
        return buffered
    try:
        text = io.TextIOWrapper(buffered, encoding=text_encoding(encoding), newline=newline)
    except Exception:
        raw.discard()
        buffered.close()
        raise
    text.mode = mode  # type: ignore[misc]
    return text


def _output_file(stream: Any) -> OutputFile | None:
    """The ``OutputFile`` under the buffers of ``stream``, if it was opened by ``open_output()``."""
    buffered = getattr(stream, "buffer", stream)
    raw = getattr(buffered, "raw", None)
    return raw if isinstance(raw, OutputFile) and not raw.closed else None


def commit_output(stream: Any) -> None:
    """Empty the output file of ``stream`` now, before something else writes to its path."""
    raw = _output_file(stream)
    if raw is not None:
        raw.commit()


def discard_output(stream: Any, remove_created: bool = True) -> bool:
    """Abandon ``stream``: what is still buffered is lost and the file keeps its old content.

    Closing it then removes the file if opening the stream created it (``remove_created``).

    Returns False when the old content cannot be kept: part of the output is already written, or
    the stream was not opened by ``open_output()``.
    """
    raw = _output_file(stream)
    return raw is not None and raw.discard(remove_created)
