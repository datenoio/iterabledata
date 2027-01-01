"""Find the files of a partitioned Parquet dataset.

A dataset is a directory of Parquet files, or the files matched by a glob pattern. This module
lists the files and reads the Hive partition keys (``key=value``) from their paths. It does not
import pyarrow, because the DuckDB engine works without it.
"""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import unquote

PARQUET_SUFFIX = ".parquet"
HIVE_NULL = "__HIVE_DEFAULT_PARTITION__"

_GLOB_CHARACTERS = "*?["
_CANONICAL_INTEGER = re.compile(r"0|-?[1-9][0-9]*")
_INT64_LIMIT = 2**63

PartitionValue = int | str | None


@dataclass(frozen=True)
class ParquetDatasetFiles:
    """The files of a dataset as absolute paths, in path order.

    ``root`` is the opened directory, or the fixed part of a pattern. Partition keys are read
    only from the directories below it. ``table_format`` and ``table_path`` name a lakehouse
    table that the files belong to, if any.
    """

    source: str
    root: str
    files: tuple[str, ...]
    table_format: str | None = None
    table_path: str | None = None

    def partitions(self) -> tuple[dict[str, type], list[dict[str, PartitionValue]]]:
        """Return the type of each partition key (``int`` or ``str``) and the values per file.

        A key is an integer only if all its values convert to an integer and back without change:
        ``01`` stays a string. A file whose path lacks a key has no entry for it.
        """
        raw = [_hive_values(os.path.relpath(os.path.dirname(name), self.root)) for name in self.files]
        known: dict[str, list[str]] = {}
        for values in raw:
            for key, value in values.items():
                known.setdefault(key, []).extend([] if value is None else [value])
        types: dict[str, type] = {
            key: int if found and all(map(_is_lossless_integer, found)) else str for key, found in known.items()
        }
        typed: list[dict[str, PartitionValue]] = [
            {key: None if value is None else types[key](value) for key, value in values.items()} for values in raw
        ]
        return types, typed

    def keys_above_root(self) -> list[str]:
        """Keys in the path of the root itself. They are not partition columns of this dataset."""
        return list(_hive_values(self.root))


def is_glob_pattern(path: str) -> bool:
    """True for a path with glob characters, unless a file or directory has exactly this name."""
    return any(character in path for character in _GLOB_CHARACTERS) and not os.path.lexists(path)


def escape_glob(path: str) -> str:
    """Escape glob characters, so that only the file with exactly this name matches."""
    return "".join(f"[{character}]" if character in _GLOB_CHARACTERS else character for character in path)


def find_dataset_files(source: str) -> ParquetDatasetFiles:
    """List the files of a directory or a glob pattern.

    A directory contributes its ``*.parquet`` files at any depth. A pattern contributes the files
    it matches, with any name, and the ``*.parquet`` files of the directories it matches. Names
    that start with ``_`` or ``.`` are skipped, except directories named ``key=value``.

    Raises:
        OSError: If a directory cannot be listed. It is not skipped: its rows would be missing.
    """
    if is_glob_pattern(source):
        first = min(source.index(character) for character in _GLOB_CHARACTERS if character in source)
        root = os.path.abspath(os.path.dirname(source[:first]))
        found: set[str] = set()
        for match in map(os.path.abspath, glob.iglob(source, recursive=True)):
            if _is_skipped(match, root):
                continue
            found.update(_walk(match) if os.path.isdir(match) else [match])
    else:
        root = os.path.abspath(source)
        found = set(_walk(root))
    files = tuple(sorted(found))
    table_format, table_path = _find_table(root, files)
    return ParquetDatasetFiles(source, root, files, table_format, table_path)


def _is_hidden(name: str, is_directory: bool) -> bool:
    return name.startswith(("_", ".")) and not (is_directory and "=" in name)


def _is_symlink_cycle(path: str) -> bool:
    """True for a symbolic link to a directory that contains the link."""
    if not os.path.islink(path):
        return False
    target = os.path.realpath(path)
    parent = os.path.realpath(os.path.dirname(path))
    return os.path.isdir(target) and (parent + os.sep).startswith(target.rstrip(os.sep) + os.sep)


def _is_skipped(path: str, root: str) -> bool:
    """Whether the skip rules exclude a matched path because of any component below ``root``."""
    current = path
    while current != root and len(current) > len(root):
        if _is_hidden(os.path.basename(current), os.path.isdir(current)) or _is_symlink_cycle(current):
            return True
        current = os.path.dirname(current)
    return False


def _walk(directory: str) -> Iterator[str]:
    """Yield the Parquet files below a directory. Links to directories are followed."""
    with os.scandir(directory) as entries:
        for entry in entries:
            is_directory = entry.is_dir()
            if _is_hidden(entry.name, is_directory):
                continue
            if is_directory:
                if not _is_symlink_cycle(entry.path):
                    yield from _walk(entry.path)
            elif entry.name.lower().endswith(PARQUET_SUFFIX):
                yield entry.path


def _table_format(directory: str) -> str | None:
    """The format of the lakehouse table whose root is ``directory``, by its metadata directory."""
    for marker, format_id in (("_delta_log", "delta"), (".hoodie", "hudi"), ("_versions", "lance")):
        if os.path.isdir(os.path.join(directory, marker)):
            return format_id
    metadata = os.path.join(directory, "metadata")
    if os.path.isdir(metadata) and any(name.endswith(".metadata.json") for name in os.listdir(metadata)):
        return "iceberg"
    return None


def _find_table(root: str, files: tuple[str, ...]) -> tuple[str | None, str | None]:
    """Find a lakehouse table at the root, below it, or above it when the root is a part of a table."""
    candidates = [root]
    while "=" in os.path.basename(candidates[-1]) or os.path.basename(candidates[-1]) == "data":
        candidates.append(os.path.dirname(candidates[-1]))
    seen = set(candidates)
    for name in files:
        directory = os.path.dirname(name)
        while directory not in seen and len(directory) > len(root):
            seen.add(directory)
            candidates.append(directory)
            directory = os.path.dirname(directory)
    for directory in candidates:
        format_id = _table_format(directory)
        if format_id is not None:
            return format_id, directory
    return None, None


def _hive_values(path: str) -> dict[str, str | None]:
    """Partition keys and decoded values of the directories in ``path``."""
    values: dict[str, str | None] = {}
    for component in path.split(os.sep):
        key, separator, value = component.partition("=")
        if separator and key:
            values[unquote(key)] = None if value == HIVE_NULL else unquote(value)
    return values


def _is_lossless_integer(value: str) -> bool:
    return _CANONICAL_INTEGER.fullmatch(value) is not None and -_INT64_LIMIT <= int(value) < _INT64_LIMIT
