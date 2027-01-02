from __future__ import annotations

import reprlib
import typing
from collections.abc import Mapping
from decimal import Decimal

try:
    from thrift.protocol import TBinaryProtocol
    from thrift.transport import TTransport

    HAS_THRIFT = True
except ImportError:
    HAS_THRIFT = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..helpers.columns import check_known_fields
from ..types import Row
from ._shared import read_available

_ProtocolBase: Any = TBinaryProtocol.TBinaryProtocol if HAS_THRIFT else object


class _Protocol(_ProtocolBase):
    """Binary protocol that knows which field is being written, to name it in an error."""

    def __init__(self, transport: Any) -> None:
        # The data is in memory, so a limit would only make long values unreadable.
        super().__init__(transport, string_length_limit=None)
        self.path: list[str] = []

    def writeFieldBegin(self, name: str, type: int, id: int) -> None:
        self.path.append(name)
        super().writeFieldBegin(name, type, id)

    def writeFieldEnd(self) -> None:
        super().writeFieldEnd()
        self.path.pop()


def _field_names(struct: Any) -> list[str]:
    """Return the names of the fields of a struct."""
    # The "slots" option of the Thrift compiler makes structs without a __dict__.
    return list(getattr(struct, "__dict__", None) or getattr(struct, "__slots__", ()))


def _is_same(stored: Any, value: Any) -> bool:
    """Tell if ``stored``, which was read back from the output, is ``value`` and not something made of it."""
    if isinstance(stored, float) and isinstance(value, (float, Decimal)):
        # Rounding a Decimal is normal. Only NaN differs from itself.
        return bool(stored == float(value) or value != value)
    if isinstance(stored, (list, tuple, set, frozenset)):
        # These are iterable too, but a list gets the letters of a text and only the keys of a dict.
        if isinstance(value, (str, bytes, bytearray, Mapping)) or len(stored) != len(value):
            return False
        if isinstance(stored, (set, frozenset)):
            return all(item in stored for item in value)
        return all(map(_is_same, stored, value))
    if isinstance(stored, dict):
        return len(stored) == len(value) and all(key in value and _is_same(stored[key], value[key]) for key in stored)
    if hasattr(stored, "write"):
        names = _field_names(stored)
        return (
            isinstance(value, type(stored))
            and set(names) == set(_field_names(value))
            and all(_is_same(getattr(stored, name), getattr(value, name)) for name in names)
        )
    return bool(stored == value)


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
            protocol = _Protocol(transport)
            # The structs follow each other without a length or a count, so only the end of the
            # data ends them. An error before it means that the rest cannot be read.
            while transport.cstringio_buf.tell() < len(data):
                struct = self.struct_class()
                try:
                    # The read() of an immutable struct is a class method that returns a new struct.
                    result = struct.read(protocol)
                except Exception as e:
                    failure = failure or e
                    break
                if isinstance(result, self.struct_class):
                    struct = result
                messages.append({field: getattr(struct, field) for field in _field_names(struct)})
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

    def _serialize(self, record: Row) -> bytes:
        """Return the binary data of a record; raise ``WriteError`` if the struct cannot hold all of it."""
        struct = self.struct_class()
        fields = _field_names(struct)
        check_known_fields([record], fields, self.extra_fields, self.filename)
        values = {key: value for key, value in record.items() if key in fields}
        for key, value in values.items():
            setattr(struct, key, value)

        transport = TTransport.TMemoryBuffer()
        protocol = _Protocol(transport)
        try:
            struct.write(protocol)
        except Exception as e:
            reason = str(e)
            if isinstance(e, AttributeError) and isinstance(e.obj, dict):
                reason = "a nested struct must be an instance of its class, not a dict"
            raise self._value_error(protocol.path, values, reason) from e
        data = transport.getvalue()

        # A struct does not check its values: it writes any text as the bool True, a text as a list
        # of its letters, and nothing for None, which is then read as the default value.
        stored = self.struct_class()
        try:
            stored.read(_Protocol(TTransport.TMemoryBuffer(data)))
        except Exception as e:
            raise self._value_error([], values, f"it cannot be read back: {e}") from e
        for key, value in values.items():
            result = getattr(stored, key)
            if not _is_same(result, value):
                raise self._value_error([key], values, f"it would be read as {reprlib.repr(result)}")
        return data

    def _value_error(self, path: list[str], values: Row, reason: str) -> WriteError:
        """Build the error for a value that the field at ``path`` cannot hold, or the struct without a path."""
        target = f"field {'.'.join(path)!r}" if path else f"struct {self.struct_class.__name__!r}"
        value = reprlib.repr(values.get(path[0]) if path else values)
        return WriteError(
            f"Thrift {target} cannot hold {value}: {reason}", filename=self.filename, error_code="INVALID_VALUE"
        )

    def write(self, record: Row) -> None:
        """Write single Thrift record; raise ``WriteError`` if the struct cannot hold all of it"""
        self.write_bulk([record])

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk Thrift records; if one raises ``WriteError``, none of them is written"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated_records = (self._apply_validation_hooks(record) for record in records)
            records = [record for record in validated_records if record is not None]

        self.fobj.write(b"".join([self._serialize(record) for record in records]))
