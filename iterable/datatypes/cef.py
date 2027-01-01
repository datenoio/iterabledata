from __future__ import annotations

import re
import typing
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..helpers.utils import checked_text, rowincount
from ..types import Row

_CEF_HEADER_FIELDS = (
    "cef_version",
    "device_vendor",
    "device_product",
    "device_version",
    "signature_id",
    "name",
    "severity",
)
_HEADER_DEFAULTS = {"cef_version": "0", "severity": "0"}


# An escaped character, which is skipped as a pair, or the end of a header field.
_HEADER_TOKEN = re.compile(r"\\.|\|")
# Key of an extension field. Values are not quoted and may hold spaces, so a value ends where
# the next ``key=`` begins. ``=`` inside a value is escaped and does not follow a key directly.
_EXTENSION_KEY = re.compile(r"(?:^|(?<=\s))([\w.\-\[\]]+)=")
_ESCAPED = re.compile(r"\\(.)")
_HEADER_ESCAPES = {"\\": "\\", "|": "|", "=": "="}
_EXTENSION_ESCAPES = {**_HEADER_ESCAPES, " ": " ", "n": "\n", "r": "\r", "t": "\t"}


def _unescape(value: str, escapes: dict[str, str]) -> str:
    """Replace escape sequences; a backslash before any other character is kept."""
    if "\\" not in value:
        return value
    return _ESCAPED.sub(lambda match: escapes.get(match[1], match[0]), value)


def _split_cef_parts(line: str) -> list[str]:
    """Split a CEF line into up to seven header fields and the extension, which stays escaped."""
    parts: list[str] = []
    start = 0
    for token in _HEADER_TOKEN.finditer(line):
        if token[0] == "|":
            parts.append(_unescape(line[start : token.start()], _HEADER_ESCAPES))
            start = token.end()
            if len(parts) == len(_CEF_HEADER_FIELDS):
                return [*parts, line[start:]]
    return [*parts, _unescape(line[start:], _HEADER_ESCAPES)]


def _parse_cef_extension(extension: str, result: dict) -> None:
    """Parse the ``key=value`` pairs of a CEF extension into ``result``."""
    keys = list(_EXTENSION_KEY.finditer(extension))
    ends = [key.start() for key in keys[1:]] + [len(extension)]
    for key, end in zip(keys, ends, strict=False):
        result[key[1]] = _unescape(extension[key.end() : end].strip(), _EXTENSION_ESCAPES)


class CEFIterable(BaseFileIterable):
    """
    Common Event Format (CEF) reader/writer.
    CEF format: CEF:Version|Device Vendor|Device Product|Device Version|Signature ID|Name|Severity|Extension
    """

    datamode = "text"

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
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, encoding=encoding, options=options)
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0

    @staticmethod
    def id() -> str:
        return "cef"

    @staticmethod
    def is_flatonly() -> bool:
        return True

    def is_streaming(self) -> bool:
        """Records are decoded incrementally; the file is not fully loaded."""
        return True

    @staticmethod
    def has_totals() -> bool:
        """Has totals indicator"""
        return True

    def totals(self):
        """Returns file totals"""
        if self.codec is not None:
            fobj = self.codec.fileobj()
        else:
            fobj = self.fobj
        return rowincount(self.filename, fobj)

    def _parse_cef(self, line: str) -> dict:
        """Parse CEF line into dictionary"""
        # CEF format: CEF:Version|Device Vendor|Device Product|Device Version|Signature ID|Name|Severity|Extension
        if not line.startswith("CEF:"):
            return {"raw_line": line}

        # Remove CEF: prefix and split, handling escaped pipes in extension
        parts = _split_cef_parts(line[4:])

        result = {}

        # Standard CEF fields
        for field, value in zip(_CEF_HEADER_FIELDS, parts, strict=False):
            result[field] = value

        # Parse extension (key=value pairs)
        if len(parts) > 7:
            _parse_cef_extension(parts[7], result)

        return result

    def read(self, skip_empty: bool = True) -> dict:
        """Read single CEF record"""
        while True:
            line = self.fobj.readline()
            if not line:
                raise StopIteration

            line = line.strip()
            if skip_empty and len(line) == 0:
                continue

            result = self._parse_cef(line)
            self.pos += 1
            return result

    def _escape_header(self, field: str, value: Any) -> str:
        """Escape a header field, which cannot hold a line break"""
        text = checked_text(value, f"CEF header field {field!r}", "\n\r", self.filename)
        return text.replace("\\", "\\\\").replace("|", "\\|")

    def _escape_cef_value(self, value: Any) -> str:
        """Escape the value of an extension field"""
        return (
            str(value)
            .replace("\\", "\\\\")
            .replace("=", "\\=")
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )

    def _format_extension_field(self, key: Any, value: Any) -> str:
        """Format ``key=value``; raises for a key that would not be read back as one"""
        name = str(key)
        if _EXTENSION_KEY.fullmatch(f"{name}=") is None:
            raise WriteError(
                f"CEF extension keys can hold letters, digits and '_.-[]' only, got {name!r}",
                filename=self.filename,
                error_code="INVALID_VALUE",
            )
        return f"{name}={self._escape_cef_value(value)}"

    def write(self, record: Row) -> None:
        """Write single CEF record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        # Standard CEF fields
        parts = []
        for field in _CEF_HEADER_FIELDS:
            value = record.get(field)
            parts.append(_HEADER_DEFAULTS.get(field, "-") if value is None else self._escape_header(field, value))

        # CEF has no null: a field without a value is left out
        extension = [
            self._format_extension_field(key, value)
            for key, value in record.items()
            if key not in _CEF_HEADER_FIELDS and value is not None
        ]
        if extension:
            parts.append(" ".join(extension))

        line = "CEF:" + "|".join(parts) + "\n"
        self.fobj.write(line)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk CEF records"""
        for record in records:
            self.write(record)
