from __future__ import annotations

import re
import typing
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import WriteError
from ..helpers.utils import checked_text, rowincount
from ..types import Row

# A term: a run of characters up to a space or tab that is not escaped and not inside double
# quotes. An unclosed quote runs to the end of the line.
_TERM_RE = re.compile(r'(?:[^ \t"\\]+|\\.?|"[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?\Z))+', re.DOTALL)

# A quoted literal up to its closing quote. Backslashes pair with the next character, so the
# quote after an escaped backslash closes the literal.
_LITERAL_RE = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"', re.DOTALL)

_CODE_POINT_RE = re.compile(r"\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))")
_IRI_FORBIDDEN = frozenset(map(chr, range(0x21))) | frozenset('<>"{}|^`\\')


def _decode_code_point(match: re.Match[str]) -> str:
    """Character of a code point escape; surrogates and values beyond Unicode are kept as written."""
    code = int(match[1] or match[2], 16)
    if 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
        return match[0]
    return chr(code)


def _decode_iri_code_point(match: re.Match[str]) -> str:
    char = _decode_code_point(match)
    return match[0] if char in _IRI_FORBIDDEN else char


def unescape_literal(value: str) -> str:
    """Decode the escapes of a literal; unknown or invalid ones are kept as written."""
    if "\\" not in value:
        return value
    if "\\\\" in value:
        # Between escaped backslashes, every backslash starts an escape of its own
        return "\\".join([unescape_literal(part) for part in value.split("\\\\")])
    value = value.replace('\\"', '"').replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")
    if "\\" not in value:
        return value
    value = value.replace("\\b", "\b").replace("\\f", "\f").replace("\\'", "'")
    return _CODE_POINT_RE.sub(_decode_code_point, value)


def unescape_iri(value: str) -> str:
    """Decode the \\uXXXX and \\UXXXXXXXX escapes of an IRI.

    Escapes of characters that an IRI cannot contain, such as a space, are kept as written:
    IRIs are written without escaping, so the decoded character would break the line.
    """
    if "\\" not in value:
        return value
    return _CODE_POINT_RE.sub(_decode_iri_code_point, value)


def split_terms(line: str) -> list[str]:
    """Split an N-Triples or N-Quads line into raw terms, keeping quotes and escapes verbatim."""
    return [term for term in map(str.strip, _TERM_RE.findall(line)) if term]


class NTriplesIterable(BaseFileIterable):
    """
    N-Triples RDF format reader/writer.
    Format: subject predicate object .
    One triple per line.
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
        return "ntriples"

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

    def _parse_uri_or_literal(self, s: str) -> dict:
        """Parse URI or literal from N-Triples format"""
        s = s.strip()

        if s.startswith("<") and s.endswith(">"):
            # URI reference
            return {"type": "uri", "value": unescape_iri(s[1:-1])}
        elif s.startswith('"'):
            # Literal
            # Find the closing quote, skipping escaped ones
            end_quote = s.find('"', 1)
            if end_quote != -1 and s[end_quote - 1] == "\\":
                match = _LITERAL_RE.match(s)
                end_quote = match.end() - 1 if match else -1

            if end_quote == -1:
                return {"type": "literal", "value": s[1:], "datatype": None, "language": None}

            value = unescape_literal(s[1:end_quote])
            rest = s[end_quote + 1 :].strip()

            if rest.startswith("^^<"):
                # Has datatype
                datatype_end = rest.index(">", 3)
                datatype = unescape_iri(rest[3:datatype_end])
                return {"type": "literal", "value": value, "datatype": datatype, "language": None}
            elif rest.startswith("@"):
                # Has language tag
                language = rest[1:].strip()
                return {"type": "literal", "value": value, "datatype": None, "language": language}
            else:
                return {"type": "literal", "value": value, "datatype": None, "language": None}
        else:
            # Blank node
            if s.startswith("_:"):
                return {"type": "bnode", "value": s}
            else:
                return {"type": "unknown", "value": s}

    def _parse_triple(self, line: str) -> dict:
        """Parse N-Triples line into dictionary"""
        line = line.strip()

        # Skip comments and empty lines
        if not line or line.startswith("#"):
            return None

        # Remove trailing period
        if line.endswith("."):
            line = line[:-1].strip()

        # Split by whitespace, but handle quoted strings
        parts = split_terms(line)

        if len(parts) < 3:
            return {"raw_line": line}

        subject = self._parse_uri_or_literal(parts[0])
        predicate = self._parse_uri_or_literal(parts[1])
        raw_object = " ".join(parts[2:])  # Object might contain spaces
        obj = self._parse_uri_or_literal(raw_object)

        return {
            "subject": subject.get("value", parts[0]),
            "subject_type": subject.get("type", "unknown"),
            "predicate": predicate.get("value", parts[1]),
            "predicate_type": predicate.get("type", "unknown"),
            "object": obj.get("value", raw_object),
            "object_type": obj.get("type", "unknown"),
            "object_datatype": obj.get("datatype"),
            "object_language": obj.get("language"),
        }

    def read(self, skip_empty: bool = True) -> dict:
        """Read single N-Triples record"""
        while True:
            line = self.fobj.readline()
            if not line:
                raise StopIteration

            line = line.strip()
            if skip_empty and len(line) == 0:
                continue

            result = self._parse_triple(line)
            if result is None:
                continue

            self.pos += 1
            return result

    def _required_term(self, record: Row, name: str) -> Any:
        """Value of a term that every statement has; only an object can be an empty text"""
        value = record.get(name, record.get(f"{name}_value"))
        if value is None or (value == "" and name != "object"):
            raise WriteError(
                f"RDF statements need a 'subject', a 'predicate' and an 'object': {name!r} is missing "
                f"in a record with the keys {list(record)}",
                filename=self.filename,
                error_code="INVALID_VALUE",
            )
        return value

    def _format_uri_or_literal(
        self, value: str, value_type: str | None = None, datatype: str | None = None, language: str | None = None
    ) -> str:
        """Format URI or literal for N-Triples output"""
        if value_type == "uri" or (
            value_type is None
            and (value.startswith("http://") or value.startswith("https://") or value.startswith("urn:"))
        ):
            value = checked_text(value, "A URI", "\n\r", self.filename)
            if not value.startswith("<") and not value.endswith(">"):
                return f"<{value}>"
            return value
        elif value_type == "bnode" or (value_type is None and value.startswith("_:")):
            return checked_text(value, "A blank node", "\n\r", self.filename)
        else:
            # Literal
            escaped_value = (
                value.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
            )
            if datatype:
                return f'"{escaped_value}"^^<{datatype}>'
            elif language:
                return f'"{escaped_value}"@{language}'
            else:
                return f'"{escaped_value}"'

    def write(self, record: Row) -> None:
        """Write single N-Triples record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        subject = self._required_term(record, "subject")
        subject_type = record.get("subject_type", "uri")
        predicate = self._required_term(record, "predicate")
        predicate_type = record.get("predicate_type", "uri")
        obj = self._required_term(record, "object")
        obj_type = record.get("object_type", "literal")
        obj_datatype = record.get("object_datatype")
        obj_language = record.get("object_language")

        subject_str = self._format_uri_or_literal(subject, subject_type)
        predicate_str = self._format_uri_or_literal(predicate, predicate_type)
        object_str = self._format_uri_or_literal(obj, obj_type, obj_datatype, obj_language)

        line = f"{subject_str} {predicate_str} {object_str} .\n"
        self.fobj.write(line)

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk N-Triples records"""
        for record in records:
            self.write(record)
