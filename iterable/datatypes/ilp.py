from __future__ import annotations

import re
import typing
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..helpers.utils import rowincount
from ..types import Row

# The measurement and tags, up to the first space that separates them from the fields. A
# backslash escapes only the character after it and is otherwise literal here, so '\\ ' is a
# backslash and an escaped space. Quotes are ordinary characters, except that spaces between two
# quotes do not separate when no '=' comes before the closing quote ('"my m",t=1 x=1').
_HEAD_RE = re.compile(r'(?:[^ "\\]+|\\ ?|"[^ "\\]*(?:\\.[^ "\\]*)*(?: [^"=]*)?"|")*', re.DOTALL)

# Separator between tags
_TAG_COMMA_RE = re.compile(r"(?<!\\),")

# A tag value that ends with a backslash makes the separator after it look escaped. The value
# itself cannot contain an unescaped '=', so a name and '=' after the separator show that it is
# a real one: 't=C:\,u=1' is two tags, and 't=C:\ x=1' is a tag and a field. A tag key can contain
# an escaped space too, so the last pattern checks that the space is in a value; the one before it
# is a cheap test that rules out most lines.
_TAG_AFTER_BACKSLASH_RE = re.compile(r"\\,([^,=]+)(?<!\\)=")
_NAME_AFTER_SPACE_RE = re.compile(r"\\ [^,= ]+(?<!\\)=")
_FIELD_AFTER_BACKSLASH_RE = re.compile(r"(?<!\\)=(?:[^,=\\]|\\[,=]?)*\\(?= [^,= ]+(?<!\\)=)")

# Runs of spaces outside quotes in the fields. Escaped characters and whole quoted strings are
# consumed as single matches, so a match that starts with a space is always a separator
# candidate. An unclosed quote runs to the end of the line.
_SCAN_RE = re.compile(r'\\.|"[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?\Z)| +', re.DOTALL)

# A quoted field value. Backslashes pair with the next character, so the quote after an escaped
# backslash closes the string.
_STRING_RE = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"', re.DOTALL)


def _split_line_parts(line: str) -> tuple[str, str, str | None]:
    """Split a line into (measurement_part, fields_part, timestamp_part).

    The first separating space starts the fields if there is a '=' somewhere after it. A later
    one, outside double quotes and not escaped, starts the timestamp when the rest of the line is
    all digits, or has no '=' and is longer than 10 characters; otherwise the space belongs to the
    field value. Escapes and quotes are kept verbatim in the raw parts. The fields and the
    timestamp are stripped; the measurement part is not, because its last tag value can end with
    an escaped space or a tab.
    """
    last_eq = line.rfind("=")
    head_end = _HEAD_RE.match(line).end()  # type: ignore[union-attr]  # matches any string
    if _NAME_AFTER_SPACE_RE.search(line, 0, head_end):
        backslash = _FIELD_AFTER_BACKSLASH_RE.search(line, 0, head_end)
        if backslash:
            head_end = backslash.end()
    if head_end >= last_eq:
        return line, "", None  # No '=' ahead: the whole line is the measurement part

    head = line[:head_end]
    for match in _SCAN_RE.finditer(line, head_end + 1):
        pos = match.start()
        if pos > last_eq and line[pos] == " ":
            remaining = line[pos + 1 :].strip()
            if remaining.isdigit() or len(remaining) > 10:
                return head, line[head_end + 1 : pos].strip(), remaining

    return head, line[head_end + 1 :].strip(), None


def _parse_measurement_and_tags(measurement_part: str) -> tuple[str, dict]:
    """Split the measurement part into (measurement, tags).

    Tags come after the measurement, separated by commas, and have '=' signs;
    a comma without a following '=' is part of the measurement name. Escaped commas and
    '=' signs do not separate. The measurement and the tag keys are kept as written.
    """
    if "," not in measurement_part:
        return measurement_part, {}

    if "\\," in measurement_part:
        measurement, *tag_parts = _TAG_COMMA_RE.split(measurement_part)
    else:
        measurement, *tag_parts = measurement_part.split(",")

    # Check if there's an = sign after the first comma (indicating tags)
    if measurement_part.find("=", len(measurement)) == -1:
        # No tags, comma is part of measurement name
        return measurement_part, {}

    tags = {}
    for tag_part in tag_parts:
        # Split on the first = that is not escaped
        eq_pos = tag_part.find("=")
        while eq_pos > 0 and tag_part[eq_pos - 1] == "\\":
            eq_pos = tag_part.find("=", eq_pos + 1)
        if eq_pos <= 0:
            continue
        key, start = tag_part[:eq_pos], eq_pos + 1
        if "\\," in tag_part:
            for match in _TAG_AFTER_BACKSLASH_RE.finditer(tag_part, start):
                tags[key] = unescape_value(tag_part[start : match.start() + 1])
                key, start = match[1], match.end()
        tags[key] = unescape_value(tag_part[start:])
    return measurement, tags


def _find_closing_quote(fields_part: str, quote_start: int) -> int:
    """Locate the closing quote of a quoted field value, skipping escaped quotes."""
    quote_end = fields_part.find('"', quote_start + 1)
    if quote_end != -1 and fields_part[quote_end - 1] == "\\":
        match = _STRING_RE.match(fields_part, quote_start)
        quote_end = match.end() - 1 if match else -1
    return quote_end if quote_end != -1 else len(fields_part)


def _read_field_value(fields_part: str, value_start: int) -> tuple[str, int]:
    """Read one raw field value starting after '='; returns (raw_value, next_index)."""
    # Check if value is quoted
    if value_start < len(fields_part) and fields_part[value_start] == '"':
        quote_end = _find_closing_quote(fields_part, value_start)
        field_value = fields_part[value_start : quote_end + 1]
        # Find next comma after the quoted value
        next_comma = fields_part.find(",", quote_end + 1)
        if next_comma == -1:
            next_comma = len(fields_part)
        return field_value, next_comma + 1

    # Unquoted value - find next comma
    next_comma = fields_part.find(",", value_start)
    if next_comma == -1:
        return fields_part[value_start:], len(fields_part)
    return fields_part[value_start:next_comma], next_comma + 1


def _parse_fields(fields_part: str) -> dict:
    """Parse the fields segment into a dict, honoring quoted string values."""
    fields = {}
    if not fields_part:
        return fields

    # Parse fields - need to handle quoted strings properly
    # Fields are separated by commas, but quoted strings can contain commas
    i = 0
    while i < len(fields_part):
        # Find the next = sign
        eq_pos = fields_part.find("=", i)
        if eq_pos == -1:
            break

        field_key = fields_part[i:eq_pos]
        field_value, i = _read_field_value(fields_part, eq_pos + 1)
        fields[field_key] = parse_field_value(field_value)
    return fields


def parse_line_protocol(line: str) -> dict:
    """
    Parse a single InfluxDB Line Protocol line.

    Format: measurement[,tag_key=tag_value[,tag_key=tag_value]]
    field_key=field_value[,field_key=field_value] [timestamp]

    Returns a dict with keys: measurement, tags (dict), fields (dict), time (optional)
    """
    line = line.strip()
    if not line:
        raise ValueError("Empty line")

    measurement_part, fields_part, timestamp_part = _split_line_parts(line)
    measurement, tags = _parse_measurement_and_tags(measurement_part)
    fields = _parse_fields(fields_part)

    result = {"measurement": measurement, "tags": tags, "fields": fields}
    if timestamp_part:
        # Return timestamp as string (as per test expectation)
        result["time"] = str(timestamp_part)

    return result


def unescape_value(value: str) -> str:
    """Unescape an InfluxDB Line Protocol tag value"""
    # Commas, spaces and equals signs are the only escaped characters in a tag value. Any other
    # backslash is literal, also one before an escaped character: '\\,' is a backslash and a comma.
    if "\\" not in value:
        return value
    return value.replace("\\,", ",").replace("\\ ", " ").replace("\\=", "=")


def unescape_string(value: str) -> str:
    """Unescape a string field value without its quotes; other backslashes are literal"""
    if "\\" not in value:
        return value
    if "\\\\" in value:
        # Between escaped backslashes, every backslash starts an escape of its own
        return "\\".join([unescape_string(part) for part in value.split("\\\\")])
    return value.replace('\\"', '"').replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")


def parse_field_value(value: str):
    """
    Parse a field value according to InfluxDB Line Protocol rules.

    - String values: must be quoted with double quotes
    - Integer values: followed by 'i'
    - Float values: decimal numbers
    - Boolean values: 't', 'T', 'true', 'True', 'TRUE' for true; 'f', 'F', 'false', 'False', 'FALSE' for false
    """
    if not value:
        return None

    first = value[0]

    # String values (quoted)
    if first == '"':
        if not value.endswith('"'):
            return value
        # Unescape string
        return unescape_string(value[1:-1])

    # Boolean values
    if first in "tTfF":
        lowered = value.lower()
        if lowered in ("t", "true"):
            return True
        if lowered in ("f", "false"):
            return False

    # Integer values (end with 'i')
    if value.endswith("i"):
        try:
            return int(value[:-1])
        except ValueError:
            pass

    # Float values
    try:
        return float(value)
    except ValueError:
        pass

    # Default: return as string
    return value


def format_line_protocol(record: dict) -> str:
    """
    Format a dictionary record into InfluxDB Line Protocol format.

    Expected keys:
    - measurement: str (required)
    - tags: dict (optional)
    - fields: dict (required)
    - time: int or str (optional)
    """
    measurement = record.get("measurement", "")
    tags = record.get("tags", {})
    fields = record.get("fields", {})
    time = record.get("time")

    # Build measurement part with tags
    # Format: measurement[,tag1=val1,tag2=val2]
    measurement_with_tags = measurement
    if tags:
        tag_parts = []
        for key, value in sorted(tags.items()):
            tag_parts.append(f"{key}={escape_value(str(value))}")
        measurement_with_tags += "," + ",".join(tag_parts)

    # Build fields part
    field_parts = []
    for key, value in fields.items():
        field_value = format_field_value(value)
        field_parts.append(f"{key}={field_value}")

    # Combine: measurement[,tags] fields [timestamp]
    line_parts = [measurement_with_tags, ",".join(field_parts)]

    # Add timestamp
    if time is not None:
        line_parts.append(str(time))

    return " ".join(line_parts)


def escape_value(value: str) -> str:
    """Escape InfluxDB Line Protocol values"""
    return value.replace(",", "\\,").replace(" ", "\\ ").replace("=", "\\=")


def escape_string(value: str) -> str:
    """Escape a string field value, without the surrounding quotes"""
    return (
        value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    )


def format_field_value(value) -> str:
    """Format a Python value for InfluxDB Line Protocol"""
    if isinstance(value, bool):
        return "t" if value else "f"
    elif isinstance(value, int):
        return f"{value}i"
    elif isinstance(value, float):
        return str(value)
    elif isinstance(value, str):
        # Escape string and quote it
        return f'"{escape_string(value)}"'
    else:
        # Convert to string and quote
        return f'"{escape_string(str(value))}"'


class ILPIterable(BaseFileIterable):
    """InfluxDB Line Protocol iterable"""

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
        self.pos = 0
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, encoding=encoding, options=options)
        self.reset()

    @staticmethod
    def id() -> str:
        return "ilp"

    @staticmethod
    def is_flatonly() -> bool:
        return False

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

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0

    def read(self, skip_empty: bool = True) -> dict:
        """Read single ILP record"""
        while True:
            line = next(self.fobj)
            if skip_empty and not line.strip():
                continue
            self.pos += 1
            try:
                return parse_line_protocol(line)
            except (ValueError, IndexError):
                if not skip_empty:
                    raise
                # Skip malformed lines if skip_empty is True
                continue

    def write(self, record: Row) -> None:
        """Write single ILP record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        line = format_line_protocol(record)
        self.fobj.write(line + "\n")
        self.pos += 1

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk ILP records"""
        for record in records:
            self.write(record)
