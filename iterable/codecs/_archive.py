"""Shared member selection for codecs that read one file of an archive."""

from __future__ import annotations

import posixpath
import warnings
from collections.abc import Iterable
from typing import Any

from ..exceptions import ReadError


def data_members(names: Iterable[str]) -> list[str]:
    """File names of an archive without macOS metadata."""
    return [name for name in names if not name.startswith("__MACOSX/") and posixpath.basename(name) != ".DS_Store"]


def select_member(codec: Any, names: Iterable[str], kind: str) -> str:
    """Name of the archive file that ``codec`` reads; warns when other files are left unread.

    ``codec.member`` picks a file by its path in the archive or by its name. Without it the first
    file is read. The warning is given once per codec: ``reset()`` opens the archive again.
    """
    members = data_members(names)
    member = codec.member
    if member is not None:
        chosen = [name for name in members if name == member]
        chosen = chosen or [name for name in members if posixpath.basename(name) == member]
        if len(chosen) != 1:
            problem = "matches several files" if chosen else f"is not in the {kind} archive"
            raise ReadError(
                f"member={member!r} {problem}; found: {', '.join(chosen or members) or 'none'}",
                filename=codec.filename,
                error_code="RESOURCE_REQUIREMENT_NOT_MET",
            )
        return chosen[0]
    if not members:
        raise ReadError(
            f"{kind} archive holds no files", filename=codec.filename, error_code="RESOURCE_REQUIREMENT_NOT_MET"
        )
    if len(members) > 1 and not codec._warned:
        codec._warned = True
        warnings.warn(
            f"{kind} archive {codec.filename or '<stream>'} holds {len(members)} files; only {members[0]!r} is read. "
            f"Pass codecargs={{'member': ...}} to read another one: {', '.join(members[1:11])}"
            + (f" and {len(members) - 11} more" if len(members) > 11 else ""),
            UserWarning,
            stacklevel=3,
        )
    return members[0]
