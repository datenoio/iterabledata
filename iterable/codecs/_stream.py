"""Shared helpers for stream-wrapping compression codecs."""

from __future__ import annotations

from typing import Any

from ..helpers.output import discard_output, open_output


def get_underlying_fileobj(codec: Any, wrapper_type: type | tuple[type, ...]) -> Any | None:
    """Return the raw file object to wrap, preserving ``_original_fileobj`` across reset.

    A codec that is opened again for reading starts from the position the file object had the
    first time. Otherwise the new wrapper would start where the old one stopped and, at the end
    of the data, yield nothing without an error.

    A codec that writes to a file name gets a file opened here, which keeps the old content of
    the file until the first write; ``close_base_file()`` closes it.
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
    if codec.filename is not None and codec.mode in ("w", "wb"):
        # Opened twice without ``close()``: the first wrapper must not write over the second one.
        discard_output(getattr(codec, "_base_file", None), remove_created=False)
        codec._base_file = open_output(codec.filename, "wb")
        return codec._base_file
    return None


def close_base_file(codec: Any) -> None:
    """Close the output file that the codec opened itself, after its wrapper."""
    base_file = getattr(codec, "_base_file", None)
    if base_file is not None:
        codec._base_file = None
        base_file.close()


def keep_original_fileobj(codec: Any, fileobj: Any) -> None:
    """Store the file object given to ``codec`` and where its data starts."""
    codec._original_fileobj = fileobj
    codec._original_position = stream_position(fileobj) if fileobj is not None else None


def stream_position(fileobj: Any) -> int | None:
    """Current position, or None for a file object that does not know it (a pipe)."""
    try:
        return int(fileobj.tell())
    except (AttributeError, OSError, ValueError):
        return None


def _rewind(fileobj: Any, position: int | None) -> None:
    """Go back to ``position``; raises when the file object has moved and cannot seek."""
    if position is not None and fileobj.tell() != position:
        fileobj.seek(position)
