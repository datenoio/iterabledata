from __future__ import annotations

import typing

try:
    import edn_format

    HAS_EDN_FORMAT = True
except ImportError:
    try:
        import pyedn

        HAS_PYEDN = True
        HAS_EDN_FORMAT = False
    except ImportError:
        HAS_PYEDN = False
        HAS_EDN_FORMAT = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError
from ..types import Row


class EDNIterable(BaseFileIterable):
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
        if not HAS_EDN_FORMAT and not HAS_PYEDN:
            raise ImportError("EDN support requires 'edn_format' or 'pyedn' package")
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, encoding=encoding, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            content = self.fobj.read()

            values = self._parse(content)
            if len(values) == 1 and isinstance(values[0], list):
                self.items = values[0]
            else:
                self.items = [value if isinstance(value, dict) else {"value": value} for value in values]

            self.iterator = iter(self.items)
        else:
            self.items = []

    def _parse(self, content: str) -> list[Any]:
        """Return the top-level values of the document; ``write()`` puts one record on each line"""
        if not content.strip():
            return []
        try:
            if HAS_EDN_FORMAT:
                return list(edn_format.loads_all(content))
            try:
                return [pyedn.read(content)]
            except Exception:
                return [pyedn.read(line) for line in content.split("\n") if line.strip()]
        except Exception as e:
            raise FormatParseError(format_id="edn", message=str(e), filename=getattr(self, "filename", None)) from e

    @staticmethod
    def id() -> str:
        return "edn"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def _convert_to_dict(self, obj):
        """Convert EDN object to Python dict"""
        if isinstance(obj, dict):
            return {str(k): self._convert_to_dict(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._convert_to_dict(item) for item in obj]
        elif hasattr(obj, "__dict__"):
            return {str(k): self._convert_to_dict(v) for k, v in obj.__dict__.items()}
        else:
            return obj

    def read(self, skip_empty: bool = True) -> dict:
        """Read single EDN record"""
        row = next(self.iterator)
        self.pos += 1

        # Convert to dict if needed
        if isinstance(row, dict):
            return row
        else:
            return self._convert_to_dict(row)

    def write(self, record: Row) -> None:
        """Write single EDN record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        if HAS_EDN_FORMAT:
            edn_str = edn_format.dumps(record)
        else:
            edn_str = pyedn.write(record)
        self.fobj.write(edn_str + "\n")

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk EDN records"""
        for record in records:
            self.write(record)
