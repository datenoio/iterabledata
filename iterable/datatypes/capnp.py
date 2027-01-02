from __future__ import annotations

import math
import os
import reprlib
import typing

try:
    import capnp

    HAS_CAPNP = True
except ImportError:
    HAS_CAPNP = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..types import Row
from ._shared import read_available

# Words of a message that pycapnp reads by default: 64 MiB.
_DEFAULT_TRAVERSAL_LIMIT = 8 * 1024 * 1024

# Positions of the bytes that a tag byte of the packed encoding announces.
_TAGGED_BYTES = [[bit for bit in range(8) if tag & (1 << bit)] for tag in range(256)]


def _unpack(data: bytes) -> bytes:
    """Undo the packing of Cap'n Proto messages (https://capnproto.org/encoding.html#packing).

    ``pycapnp`` reads packed messages too, but takes a message that is cut off for the end of the
    data. When the packed data is cut off, the result ends with an incomplete word, so that reading
    the last message fails.
    """
    words = bytearray()
    pos = 0
    while pos < len(data):
        tag = data[pos]
        positions = _TAGGED_BYTES[tag]
        start = pos + 1
        pos = start + len(positions)
        # After these tags, a byte counts the words that follow: zeros, or words that are not packed.
        counted = tag in (0x00, 0xFF)
        if pos + counted > len(data):
            pos = len(data) + 1
            break
        word = bytearray(8)
        for position, value in zip(positions, data[start:pos], strict=True):
            word[position] = value
        words += word
        if counted:
            size = 8 * data[pos]
            pos += 1
            if tag == 0x00:
                words += bytes(size)
            else:
                words += data[pos : pos + size]
                pos += size
    if pos > len(data):
        del words[len(words) // 8 * 8 :]
        words.append(0)
    return bytes(words)


def _fill_struct(builder: Any, record: dict[str, Any], path: str = "") -> None:
    """Store ``record`` in a struct builder; raise ``WriteError`` for a value that it cannot hold.

    The ``from_dict()`` of ``pycapnp`` loses values without an error: it skips a field with the name
    ``which``, decodes a string for a ``Data`` field as base64, and keeps the last of two members of
    a union.
    """
    schema = builder.schema
    members = [name for name in schema.union_fields if name in record]
    if len(members) > 1:
        raise WriteError(
            f"Cap'n Proto union {path or 'of the record'} holds one value, but the record has {', '.join(members)}",
            error_code="INVALID_VALUE",
        )
    for name, value in record.items():
        field_path = f"{path}.{name}" if path else str(name)
        if name not in schema.fieldnames:
            raise WriteError(
                f"Cap'n Proto schema has no field {field_path!r}",
                error_code="UNKNOWN_OUTPUT_FIELDS",
            )
        _store(builder, name, value, field_path)


def _store(builder: Any, key: str | int, value: Any, path: str) -> None:
    """Store ``value`` in the field ``key`` of a struct builder, or the element ``key`` of a list builder."""
    in_struct = isinstance(builder, capnp._DynamicStructBuilder)
    try:
        if isinstance(value, dict):
            # The structs of a list exist when the list does.
            child = builder.init(key) if in_struct else builder[key]
            stored = isinstance(child, capnp._DynamicStructBuilder)
        elif isinstance(value, (list, tuple)):
            child = builder.init(key, len(value))
            stored = isinstance(child, capnp._DynamicListBuilder)
        else:
            if in_struct:
                setattr(builder, key, value)
                stored = _is_same(builder._get(key), value)
            else:
                builder[key] = value
                stored = _is_same(builder[key], value)
    except Exception as e:
        raise _value_error(path, value) from e
    if not stored:
        raise _value_error(path, value)

    if isinstance(value, dict):
        _fill_struct(child, value, path)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _store(child, index, item, f"{path}[{index}]")


def _is_same(stored: Any, value: Any) -> bool:
    """Tell if a builder holds ``value``, and not what ``pycapnp`` made of it."""
    if isinstance(stored, (str, bytes)):
        return bool(stored == value)
    if isinstance(stored, float):
        # Float32 rounds values, which is normal, but turns large ones into infinity.
        return math.isfinite(stored) or not math.isfinite(value)
    # An enum accepts any number, but only has a name for those of the schema.
    str(stored)
    return True


def _value_error(path: str, value: Any) -> WriteError:
    return WriteError(
        f"Cap'n Proto field {path!r} cannot hold {reprlib.repr(value)}",
        error_code="INVALID_VALUE",
    )


class CapnpIterable(BaseFileIterable):
    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        schema_file: str | None = None,
        schema_name: str | None = None,
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_CAPNP:
            raise ImportError("Cap'n Proto support requires 'pycapnp' package")
        super().__init__(filename, stream, codec=codec, binary=True, mode=mode, options=options)
        self.schema_file = schema_file
        self.schema_name = schema_name
        if "schema_file" in options:
            self.schema_file = options["schema_file"]
        if "schema_name" in options:
            self.schema_name = options["schema_name"]
        if self.schema_file is None:
            raise ValueError("Cap'n Proto requires schema_file parameter")
        if self.schema_name is None:
            raise ValueError("Cap'n Proto requires schema_name parameter")
        self.schema = None
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0

        # Load schema
        if not os.path.exists(self.schema_file):
            raise FileNotFoundError(f"Schema file not found: {self.schema_file}")
        self.schema = capnp.load(self.schema_file)
        self.message_class = getattr(self.schema, self.schema_name)

        if self.mode == "r":
            data, failure = read_available(self.fobj)
            # The first word of a message has the number of segments minus one, then the size of the
            # first segment. Unpacked, the second byte is zero for up to 256 segments. Packed, it is
            # the first byte that is not zero.
            if data[1:2] > b"\0":
                data = _unpack(data)
            # pycapnp stops in a message after this number of words, so that a small damaged file cannot
            # expand without end. Reading a valid message takes less than twice its size, because the
            # pointers between its segments count again.
            limit = max(_DEFAULT_TRAVERSAL_LIMIT, 2 * len(data) // 8)
            messages: list[Row] = []
            try:
                for message in self.message_class.read_multiple_bytes(data, traversal_limit_in_words=limit):
                    messages.append(message.to_dict())
            except Exception as e:
                failure = failure or e
            if failure is not None:
                self._handle_parse_failure(
                    "The file is damaged or is not Cap'n Proto data",
                    cause=failure,
                    row_number=len(messages) + 1,
                )
            self.iterator = iter(messages)
        else:
            # Write mode - no initialization needed
            pass

    @staticmethod
    def id() -> str:
        return "capnp"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single Cap'n Proto record"""
        row = next(self.iterator)
        self.pos += 1
        return row

    def write(self, record: Row) -> None:
        """Write one record as a packed message; raise ``WriteError`` if the schema cannot hold a value."""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        message = self.message_class.new_message()
        _fill_struct(message, record)
        self.fobj.write(message.to_bytes_packed())

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk Cap'n Proto records"""
        for record in records:
            self.write(record)
