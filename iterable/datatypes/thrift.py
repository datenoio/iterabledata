from __future__ import annotations

import typing

try:
    from thrift.protocol import TBinaryProtocol
    from thrift.transport import TTransport

    HAS_THRIFT = True
except ImportError:
    HAS_THRIFT = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..types import Row
from ._shared import read_available


class ThriftIterable(BaseFileIterable):
    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        struct_class=None,
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_THRIFT:
            raise ImportError("Apache Thrift support requires 'thrift' package")
        super().__init__(filename, stream, codec=codec, binary=True, mode=mode, options=options)
        self.struct_class = struct_class
        if "struct_class" in options:
            self.struct_class = options["struct_class"]
        if self.struct_class is None:
            raise ValueError("Thrift requires struct_class parameter (the generated Thrift struct class)")
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            data, failure = read_available(self.fobj)
            messages: list[Row] = []
            transport = TTransport.TMemoryBuffer(data)
            protocol = TBinaryProtocol.TBinaryProtocol(transport)
            # The structs follow each other without a length or a count, so only the end of the
            # data ends them. An error before it means that the rest cannot be read.
            while transport.cstringio_buf.tell() < len(data):
                struct = self.struct_class()
                try:
                    struct.read(protocol)
                except Exception as e:
                    failure = failure or e
                    break
                messages.append({field: getattr(struct, field) for field in struct.__dict__})
            if failure is not None:
                self._handle_parse_failure(
                    "The file is damaged or is not Thrift binary data",
                    cause=failure,
                    row_number=len(messages) + 1,
                )
            self.iterator = iter(messages)
        else:
            # Write mode
            pass

    @staticmethod
    def id() -> str:
        return "thrift"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single Thrift record"""
        row = next(self.iterator)
        self.pos += 1
        return row

    def write(self, record: Row) -> None:
        """Write single Thrift record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        struct = self.struct_class()
        # Set struct fields from dict
        for key, value in record.items():
            if hasattr(struct, key):
                setattr(struct, key, value)

        transport = TTransport.TMemoryBuffer()
        protocol = TBinaryProtocol.TBinaryProtocol(transport)
        struct.write(protocol)
        self.fobj.write(transport.getvalue())

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk Thrift records"""
        for record in records:
            self.write(record)
