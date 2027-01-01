from __future__ import annotations

import io
import typing
from collections.abc import Callable

try:
    import cbor2

    HAS_CBOR2 = True
except ImportError:
    try:
        import cbor

        HAS_CBOR = True
        HAS_CBOR2 = False
    except ImportError:
        HAS_CBOR = False
        HAS_CBOR2 = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError
from ..types import Row


def _decode_sequence(data: bytes) -> list[Any]:
    """Decode all top-level items; ``write()`` stores the records as a CBOR sequence (RFC 8742)."""
    source = io.BytesIO(data)
    decode: Callable[[], Any]
    if HAS_CBOR2:
        try:
            # cbor2 5.8.0 reads ahead and leaves the stream position past the decoded item.
            decode = cbor2.CBORDecoder(source, read_size=1).decode
        except TypeError:  # cbor2 < 5.8
            decode = cbor2.CBORDecoder(source).decode
    else:

        def decode() -> Any:
            return cbor.load(source)

    items = []
    while source.tell() < len(data):
        items.append(decode())
    return items


class CBORIterable(BaseFileIterable):
    """CBOR (Concise Binary Object Representation) reader/writer.

    Memory behavior: the whole file is parsed and materialized in memory on
    open; this format does not stream records incrementally.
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
        if not HAS_CBOR2 and not HAS_CBOR:
            raise ImportError("CBOR support requires the 'cbor2' package. Install with: pip install iterabledata[cbor]")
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
            try:
                items = _decode_sequence(data)
            except Exception as e:
                raise FormatParseError(
                    format_id="cbor", message=str(e), filename=getattr(self, "filename", None)
                ) from e
            # One array is a list of records; otherwise every top-level item is a record.
            self.data = items[0] if len(items) == 1 else items
            self.iterator = iter(self.data if isinstance(self.data, list) else [self.data])
        else:
            # Write mode - no initialization needed
            pass

    @staticmethod
    def id() -> str:
        return "cbor"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def is_streaming(self) -> bool:
        """Memory behavior: the whole file/table is materialized on open."""
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single CBOR record"""
        try:
            row = next(self.iterator)
            self.pos += 1
            return row
        except (StopIteration, EOFError, ValueError):
            raise StopIteration from None

    def write(self, record: Row) -> None:
        """Write single CBOR record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        if HAS_CBOR2:
            encoded = cbor2.dumps(record)
            self.fobj.write(encoded)
        else:
            cbor.dump(record, self.fobj)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk CBOR records"""
        for record in records:
            self.write(record)
