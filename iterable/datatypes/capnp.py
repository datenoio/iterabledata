from __future__ import annotations

import os
import typing

try:
    import capnp

    HAS_CAPNP = True
except ImportError:
    HAS_CAPNP = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..types import Row
from ._shared import read_available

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
            messages: list[Row] = []
            try:
                for message in self.message_class.read_multiple_bytes(data):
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
        """Write single Cap'n Proto record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        message = self.message_class.from_dict(record)
        packed = message.to_bytes_packed()
        self.fobj.write(packed)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk Cap'n Proto records"""
        for record in records:
            self.write(record)
