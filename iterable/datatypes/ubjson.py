from __future__ import annotations

import io
import typing

try:
    import ubjson

    HAS_UBJSON = True
except ImportError:
    HAS_UBJSON = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError
from ..types import Row


class UBJSONIterable(BaseFileIterable):
    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_UBJSON:
            raise ImportError("UBJSON support requires 'py-ubjson' package")
        super().__init__(filename, stream, codec=codec, binary=True, mode=mode, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            if hasattr(self.fobj, "seek"):
                self.fobj.seek(0)
            data = self.fobj.read()
            source = io.BytesIO(data)
            items = []
            try:
                # ``write()`` stores the records as a sequence of top-level values.
                while source.tell() < len(data):
                    items.append(ubjson.load(source))
            except Exception as e:
                raise FormatParseError(
                    format_id="ubjson", message=str(e), filename=getattr(self, "filename", None)
                ) from e
            # One array is a list of records; otherwise every top-level value is a record.
            self.data = items[0] if len(items) == 1 else items
            self.iterator = iter(self.data if isinstance(self.data, list) else [self.data])
        else:
            # Write mode - no initialization needed
            pass

    @staticmethod
    def id() -> str:
        return "ubjson"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single UBJSON record"""
        try:
            row = next(self.iterator)
            self.pos += 1
            return row
        except (StopIteration, EOFError, ValueError):
            raise StopIteration from None

    def write(self, record: Row) -> None:
        """Write single UBJSON record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        encoded = ubjson.dumpb(record)
        self.fobj.write(encoded)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk UBJSON records"""
        for record in records:
            self.write(record)
