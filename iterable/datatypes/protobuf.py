from __future__ import annotations

import typing

try:
    from google.protobuf import json_format, message

    HAS_PROTOBUF = True
except ImportError:
    HAS_PROTOBUF = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..types import Row

_LENGTH_PREFIXES = ("varint", "fixed32")
# Protocol Buffers limits a serialized message to 2 GiB, so its varint length has up to 5 bytes.
_MAX_MESSAGE_SIZE = (1 << 31) - 1
# A damaged length can be far larger than the file: do not allocate all of it at once.
_READ_SIZE = 1 << 20


def _encode_varint(value: int) -> bytes:
    encoded = bytearray()
    while value > 0x7F:
        encoded.append(value & 0x7F | 0x80)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


class ProtobufIterable(BaseFileIterable):
    """Length-delimited Protocol Buffers messages, as ``writeDelimitedTo()`` writes them.

    ``length_prefix="fixed32"`` selects the 4-byte little-endian lengths that iterabledata 1.3.0 and
    earlier wrote, in place of varint lengths.
    """

    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        message_class=None,
        options: dict[str, Any] | None = None,
        length_prefix: str = "varint",
    ):
        if options is None:
            options = {}
        if not HAS_PROTOBUF:
            raise ImportError("Protocol Buffers support requires 'protobuf' package")
        if message_class is None and "message_class" in options:
            message_class = options["message_class"]
        self.message_class = message_class
        if self.message_class is None:
            raise ValueError("Protocol Buffers requires 'message_class' parameter")
        self.length_prefix = options.get("length_prefix", length_prefix)
        if self.length_prefix not in _LENGTH_PREFIXES:
            raise ValueError(
                f"Invalid 'length_prefix' value: {self.length_prefix!r}. Valid values are: 'varint', 'fixed32'"
            )
        super().__init__(filename, stream, codec=codec, binary=True, mode=mode, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            # Read messages sequentially from binary stream
            self.messages = []
            self.iterator = self.__iterator()
        else:
            self.messages = []

    def __iterator(self):
        """Iterator for reading protobuf messages"""
        while True:
            msg = self.message_class()
            try:
                data = self.__read_message()
                if data is None:
                    return
                msg.ParseFromString(data)
            except (EOFError, message.DecodeError) as e:
                # The next message cannot be found reliably after an error.
                self._handle_parse_failure(
                    "The file is damaged or is not length-delimited Protocol Buffers data",
                    cause=e,
                    row_number=self.pos + 1,
                )
                return
            try:
                row = json_format.MessageToDict(msg)
            except (json_format.Error, OverflowError, TypeError, ValueError) as e:
                self._handle_parse_failure(
                    "The message cannot be converted to a dictionary", cause=e, row_number=self.pos + 1
                )
                return
            yield row

    def __read_message(self) -> bytes | None:
        """Read the data of the next message; None if the file ends before it."""
        size = self.__read_length()
        if size is None:
            return None
        if size > _MAX_MESSAGE_SIZE:
            raise message.DecodeError(f"the length of the message, {size} bytes, is over the limit of 2 GiB")
        data = self.__read_up_to(size)
        if len(data) < size:
            raise EOFError(f"the data ends after {len(data)} of the {size} bytes of the message")
        if self.length_prefix == "varint" and data and data[0] < 8:
            # The upper bytes of a 4-byte length, which are zeros in all but very long messages.
            raise message.DecodeError(
                "the message starts with field number 0, which is not valid. "
                "A file written by iterabledata 1.3.0 or earlier needs the option length_prefix='fixed32'"
            )
        return data

    def __read_length(self) -> int | None:
        """Read the length before a message; None if the file ends before it."""
        if self.length_prefix == "fixed32":
            prefix = self.__read_up_to(4)
            if not prefix:
                return None
            if len(prefix) < 4:
                raise EOFError("the data ends inside the length of the message")
            return int.from_bytes(prefix, byteorder="little")
        length = 0
        for shift in range(0, 35, 7):
            byte = self.fobj.read(1)
            if not byte:
                if shift == 0:
                    return None
                raise EOFError("the data ends inside the length of the message")
            length |= (byte[0] & 0x7F) << shift
            if byte[0] < 0x80:
                return length
        raise message.DecodeError("the length of the message has more than 5 bytes")

    def __read_up_to(self, size: int) -> bytes:
        """Read ``size`` bytes, or fewer if the data ends before."""
        data = bytearray()
        while len(data) < size:
            chunk = self.fobj.read(min(size - len(data), _READ_SIZE))
            if not chunk:
                break
            data += chunk
        return bytes(data)

    @staticmethod
    def id() -> str:
        return "protobuf"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single protobuf record"""
        row = next(self.iterator)
        self.pos += 1
        return row

    def write(self, record: Row) -> None:
        """Write single protobuf record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        msg = self.message_class()
        json_format.ParseDict(record, msg)
        serialized = msg.SerializeToString()
        if self.length_prefix == "fixed32":
            self.fobj.write(len(serialized).to_bytes(4, byteorder="little"))
        else:
            self.fobj.write(_encode_varint(len(serialized)))
        self.fobj.write(serialized)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk protobuf records"""
        for record in records:
            self.write(record)
