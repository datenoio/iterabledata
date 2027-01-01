from __future__ import annotations

import json
import re
import typing

try:
    from pyhocon import ConfigFactory

    HAS_PYHOCON = True
except ImportError:
    HAS_PYHOCON = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..helpers.jsonvalues import encode_default
from ..types import Row

_PLAIN_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=encode_default)


class HOCONIterable(BaseFileIterable):
    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        encoding: str = "utf8",
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_PYHOCON:
            raise ImportError("HOCON support requires 'pyhocon' package")
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, encoding=encoding, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        self._root: Row | None = None
        self._array_open = False
        if self.mode == "r":
            content = self.fobj.read()

            # Parse HOCON config
            config = ConfigFactory.parse_string(content)

            # Convert to list of records
            self.entries = []

            # If config is a dict, try to find arrays or convert to records
            if isinstance(config, dict):
                # Look for arrays (common pattern in HOCON)
                for key, value in config.items():
                    if isinstance(value, list):
                        # Array of objects
                        for item in value:
                            if isinstance(item, dict):
                                item_copy = item.copy()
                                item_copy["_key"] = key
                                self.entries.append(item_copy)
                            else:
                                self.entries.append({key: item})
                    elif isinstance(value, dict):
                        # Nested object - flatten or add as single record
                        value_copy = value.copy()
                        value_copy["_key"] = key
                        self.entries.append(value_copy)
                    else:
                        # Scalar value
                        self.entries.append({key: value})
            elif isinstance(config, list):
                self.entries = [item if isinstance(item, dict) else {"value": item} for item in config]
            else:
                self.entries = [{"value": config}]

            self.iterator = iter(self.entries)
        else:
            self.entries = []

    @staticmethod
    def id() -> str:
        return "hocon"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single HOCON record"""
        row = next(self.iterator)
        self.pos += 1
        return row

    def write(self, record: Row) -> None:
        """Write single HOCON record

        One record becomes the root object (``key = value`` lines), written by ``close()``.
        A second record turns the output into an array of objects.
        """
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        if self._root is None and not self._array_open:
            self._root = record
        else:
            self._write_items([record])

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk HOCON records as items of one array"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated_records = []
            for record in records:
                validated = self._apply_validation_hooks(record)
                if validated is not None:  # Not skipped
                    validated_records.append(validated)
            records = validated_records

        self._write_items(records)

    def _write_items(self, records: list[Row]) -> None:
        """Append JSON objects, which are valid HOCON, to the array that ``close()`` completes"""
        if self._root is not None:
            records, self._root = [self._root, *records], None
        for record in records:
            self.fobj.write(",\n  " if self._array_open else "[\n  ")
            self._array_open = True
            self.fobj.write(_dumps({key: value for key, value in record.items() if key != "_key"}))

    def close(self) -> None:
        """Complete the output and close the file"""
        try:
            if self.fobj is not None and self._array_open:
                self.fobj.write("\n]\n")
            elif self.fobj is not None and self._root is not None:
                for key, value in self._root.items():
                    if key != "_key":  # Added by the reader
                        name = key if _PLAIN_KEY.fullmatch(key) else _dumps(key)
                        self.fobj.write(f"{name} = {_dumps(value)}\n")
        finally:
            self._array_open, self._root = False, None
            super().close()
