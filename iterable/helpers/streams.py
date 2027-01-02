"""Sources for libraries that open files by name."""

from __future__ import annotations

import io
import os
from typing import Any


def stream_path(stream: Any) -> str | None:
    """Return the path of the file that ``stream`` reads, or None when it does not read a file directly.

    The ``name`` of a stream is not proof of that: for a member of an archive, and for a gzip stream
    over it, it is a label. Another file can have that name in the working directory.
    """
    buffered = getattr(stream, "buffer", stream)
    raw = getattr(buffered, "raw", buffered)
    if not isinstance(raw, io.FileIO) or not isinstance(raw.name, (str, os.PathLike)):
        return None
    path = os.fspath(raw.name)
    try:
        return path if os.path.samestat(os.fstat(raw.fileno()), os.stat(path)) else None
    except OSError:
        return None
