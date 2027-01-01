"""Shared helpers for stream-wrapping compression codecs."""

from __future__ import annotations

from typing import Any


def get_underlying_fileobj(codec: Any, wrapper_type: type | tuple[type, ...]) -> Any | None:
    """Return the raw file object to wrap, preserving ``_original_fileobj`` across reset.

    A codec that is opened again for reading starts from the position the file object had the
    first time. Otherwise the new wrapper would start where the old one stopped and, at the end
    of the data, yield nothing without an error.
    """
    original = getattr(codec, "_original_fileobj", None)
    if original is not None:
        if "r" in codec.mode:
            _rewind(original, codec._original_position)
        return original
    fileobj = codec._fileobj
    if fileobj is not None and not isinstance(fileobj, wrapper_type):
        keep_original_fileobj(codec, fileobj)
        return fileobj
    return None


def keep_original_fileobj(codec: Any, fileobj: Any) -> None:
    """Store the file object given to ``codec`` and where its data starts."""
    codec._original_fileobj = fileobj
    codec._original_position = _position(fileobj) if fileobj is not None else None


def _position(fileobj: Any) -> int | None:
    """Current position, or None for a file object that does not know it (a pipe)."""
    try:
        return int(fileobj.tell())
    except (AttributeError, OSError, ValueError):
        return None


def _rewind(fileobj: Any, position: int | None) -> None:
    """Go back to ``position``; raises when the file object has moved and cannot seek."""
    if position is not None and fileobj.tell() != position:
        fileobj.seek(position)
