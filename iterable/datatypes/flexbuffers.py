from __future__ import annotations

import typing

try:
    # Google ships FlexBuffers inside the ``flatbuffers`` package.
    from flatbuffers import flexbuffers

    HAS_FLEXBUFFERS = True
except ImportError:
    HAS_FLEXBUFFERS = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..types import Row


def _root_cause(error: BaseException) -> BaseException:
    """First error of a chain: the encoder's cleanup raises another one over the real cause."""
    while error.__context__ is not None:
        error = error.__context__
    return error


class FlexBuffersIterable(BaseFileIterable):
    """FlexBuffers reader/writer.

    Memory behavior: the whole file is decoded on open, and written records are kept until
    ``close()``. A FlexBuffers file holds one value whose root is at the end of the file, so the
    records are written as one vector.
    """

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
        if not HAS_FLEXBUFFERS:
            raise ImportError(
                "FlexBuffers support requires the 'flatbuffers' package. Install with: pip install 'iterabledata[fbs]'"
            )
        super().__init__(filename, stream, codec=codec, mode=mode, binary=True, options=options)
        self.reset()

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        self.items: list[Any] = []
        # Records to write; None once they are written.
        self._records: list[Row] | None = None
        if self.mode == "r":
            content = self.fobj.read()
            if content:
                try:
                    data = flexbuffers.Loads(content)
                except Exception as e:
                    self._handle_parse_failure("Failed to decode FlexBuffers content", e)
                else:
                    self.items = data if isinstance(data, list) else [data]
            self.iterator = iter(self.items)
        else:
            self._records = []

    @staticmethod
    def id() -> str:
        return "flexbuffers"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def is_streaming(self) -> bool:
        """Memory behavior: the whole file is materialized on open."""
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single FlexBuffers record"""
        row = next(self.iterator)
        self.pos += 1

        if isinstance(row, dict):
            return row
        else:
            return {"value": row}

    def write(self, record: Row) -> None:
        """Write single FlexBuffers record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        if self._records is None:
            raise WriteError("Cannot write: the FlexBuffers file is not open for writing", filename=self.filename)
        self._records.append(record)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk FlexBuffers records"""
        for record in records:
            self.write(record)

    def close(self) -> None:
        """Write the collected records and close the file"""
        records, self._records = getattr(self, "_records", None), None
        try:
            if records is not None and self.fobj is not None:
                try:
                    content = flexbuffers.Dumps(records)
                except Exception as e:
                    raise WriteError(
                        f"Cannot encode records as FlexBuffers: {_root_cause(e)}", filename=self.filename
                    ) from e
                self.fobj.write(content)
        finally:
            super().close()
