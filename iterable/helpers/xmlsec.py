"""Hardened XML parsing helpers (XXE protection, detection of incomplete documents).

All lxml parsing in the library goes through these helpers so that untrusted
XML input cannot exploit external entity resolution (XXE), load remote DTDs,
or trigger network access during parsing. lxml is imported lazily because XML
support is an optional dependency.

Parsing uses lxml's recovery mode by default, so a document with small mistakes
(a wrong end tag, text after the root element) still gives its records. In this
mode lxml also accepts a document that breaks off, for example after an interrupted
download, and closes the open elements itself. The helpers raise
:class:`XMLBreakError` in that case, because the rest of the records would be lost
without notice. They also raise it if an end tag that is one too many closes the root
element early: the parser ignores what follows, and it does not report that.

After the first fatal mistake libxml2 goes on, but leaves out every later ``&amp;``, ``&lt;``
and so on in a text, in the following records too. It never leaves out a reference to a character
by its number. In recovery mode the helpers therefore change the data before the parser gets it:

- They write the references to the five predefined entities as numbers: ``&#38;`` for ``&amp;``.
- They name an external document type, which is never loaded. Without one, an unknown entity
  such as ``&nbsp;`` is a fatal mistake.
- They escape an ``&`` that does not start a reference, which is always a fatal mistake, and the
  ``&`` of an unknown entity in an attribute, which libxml2 leaves out.
- They write the ``>`` of a ``]]>`` in a text as a number. libxml2 leaves out the text before a ``]]>`` that
  does not end a CDATA section, often back to the last tag.
"""

from __future__ import annotations

import codecs
import re
from collections import deque
from collections.abc import Callable, Iterator
from typing import Any

# How much of the end of a document is kept to look for the end tag of the root element. lxml reads
# at most one chunk (32 KB) after this tag, so a whole-document parser always has the tag in here.
_TAIL_SIZE = 65536
# After an unescaped "&" the incremental parser holds everything back until it finds a ";". This
# comment at the end of the data releases it and adds no mistake to a complete document.
_RELEASE = b"<!--;-->"
# Mistakes after which the incremental parser can take an end tag for that of another element.
_UNBALANCED = {"ERR_TAG_NAME_MISMATCH", "ERR_GT_REQUIRED"}
# libxml2 2.11 and later does not report all mistakes after this number.
_MAX_ERRORS = 100
# A tag, or a part of the document in which there are no tags. ``rest`` is missing in a tag that is cut.
_TAG = re.compile(
    r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<\?.*?(?:\?>|\Z)|<!DOCTYPE\s[^\[>]*(?:\[.*?(?:\]\s*>|\Z)|>)"
    r"|<(?P<end>/?)(?P<name>[^\s<>/!?]+)(?P<rest>(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*>)?",
    # In a text with a character for each byte, a part of a letter can look like a space that is not ASCII.
    re.DOTALL | re.ASCII,
)
# Comments and processing instructions.
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)|<\?.*?(?:\?>|\Z)", re.DOTALL)
# The rest of a start tag without a mistake after which the parser leaves the tag out.
_ATTRIBUTES = re.compile(
    r"(?:\s+[^\s=<>\"'/]+\s*=\s*(?:\"[^\"<]*\"|'[^'<]*'))*(?:\s+[^\s=<>\"'/]+)?\s*(?P<empty>/?)>", re.ASCII
)
# The rest of a start tag from the position of a mistake on, which can be a "<" in an attribute.
_TAG_END = re.compile(r"(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*>|<?[^<>]*[<>]")
# The end of the tag of an empty element, also with the mistake in <b/ >.
_EMPTY_END = re.compile(r"/\s*>\Z")

# External document type for documents without one. ``load_dtd=False`` keeps lxml from loading it.
_EXTERNAL_ID = ' SYSTEM "_"'
# How much of a document is read to find out whether it has a document type.
_PROLOG_SIZE = 1 << 20
_PROLOG = re.compile(
    r"(?P<declaration>(?:\ufeff|\xef\xbb\xbf)?(?:<\?xml\s.*?\?>)?)"
    r"(?:\s|<!--.*?-->|<\?.*?\?>)*"
    r"(?P<doctype><!DOCTYPE\s+[^\s\[>]+(?=[\s\[>]))?",
    re.DOTALL,
)

# What is added after an "&" to escape it.
_ESCAPE = "#38;"
# The references to predefined entities as numbers. Most have the same length, so that a position in the
# text stays the same.
_PREDEFINED = {"amp": "&#38;", "lt": "&#60;", "gt": "&#62;", "quot": "&#034;", "apos": "&#039;"}
_PREDEFINED_REFERENCE = re.compile(f"&({'|'.join(_PREDEFINED)});")
_NUMBER_REFERENCE = re.compile("&#[0-9]+;")
# How much of the text before the last read is kept to find the position of a mistake in the source. The
# incremental parser can read a tag much later than it gets its start.
_RECENT_SIZE = 1 << 20
# The longest name that libxml2 accepts. A longer one without a ";" is not read to its end.
_MAX_NAME = 50000
# Encodings in which the byte of a "]" can also be the second one of a character.
_TWO_BYTES = re.compile("big5|gb18030|gbk|johab|shift_jis|cp932|cp950")
# Every "&" except those of the predefined entities and of most character references, every "]]>" that
# does not end a CDATA section, and the start of the parts of a document in which both have no meaning. In
# the document type also what is needed to find its end.
_AMPERSAND = re.compile(
    r"&(?!(?:amp|lt|gt|quot|apos|#0*(?:[1-9][0-9]{2,3}|3[2-9]|[4-9][0-9])"
    r"|#x0*(?:[1-9a-fA-F][0-9a-fA-F]{2}|[2-9a-fA-F][0-9a-fA-F]));)"
)
_MARKUP = re.compile(rf"<(?:!(?:--|\[CDATA\[|DOCTYPE)|\?)|\]\]>|{_AMPERSAND.pattern}")
_DOCTYPE_MARKUP = re.compile(r"<!--|<\?|[\"'\[\]>]")
_MARKUP_END = {"<!--": "-->", "<![CDATA[": "]]>", "<?": "?>", '"': '"', "'": "'"}
# Start of such a part, a tag or a "]]>", cut at the end of the data.
_CUT_MARKUP = re.compile(r"(?:<(?:/|!(?:-|\[[CDAT]*|D[OCTYP]*)?)?|\]\]?)\Z")
# An unescaped "<" before anything else is text.
_TAG_START = re.compile(r"</?[A-Za-z_:\x80-\U0010ffff]")
_REFERENCE = re.compile(
    r"&(?:#0*(?P<decimal>[0-9]{1,7})|#x0*(?P<hexadecimal>[0-9a-fA-F]{1,6})"
    r"|(?P<name>[A-Za-z_:\x80-\U0010ffff][-.:0-9A-Za-z_\x80-\U0010ffff]*));"
)
_CUT_REFERENCE = re.compile(r"&#?[-.:0-9A-Za-z_\x80-\U0010ffff]*\Z")
# Characters that XML does not allow, also not as a number.
_NOT_XML = re.compile(r"[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class XMLBreakError(ValueError):
    """An XML document that breaks off before the end of its root element, or whose root element ends too early.

    Attributes:
        root: Root element of the part that was read; None if there is none.
        open_elements: Elements without an end tag, outermost first. They may be
            incomplete. Only :func:`safe_parse` sets them.
    """

    def __init__(self, message: str, root: Any = None, open_elements: list[Any] | None = None):
        super().__init__(message)
        self.root = root
        self.open_elements = open_elements or []


def _markup_codec(data: bytes) -> str | None:
    """Codec that makes the markup at the start of a document readable.

    Returns:
        The codec; it gives the right text for UTF-16 only. None for UTF-32, which is left as it is.
    """
    if data.startswith((b"<\0\0\0", b"\0\0\0<", b"\xff\xfe\0\0", b"\0\0\xfe\xff")):
        return None
    if data.startswith((b"\xff\xfe", b"<\0")):
        return "utf-16-le"
    if data.startswith((b"\xfe\xff", b"\0<")):
        return "utf-16-be"
    return "latin-1"


def _name_external_dtd(text: str) -> tuple[str, int, int] | None:
    """Name an external document type in the start of a document that has none.

    Returns:
        The new text, the position of the inserted part and its length; None if ``text`` ends
        before it is clear whether the document has a document type.
    """
    match = _PROLOG.match(text)
    assert match is not None  # every part of the pattern is optional
    rest = text[match.end() :].lstrip()
    added = ""
    if match["doctype"]:
        position = match.end()
        if not rest or (len(rest) < 6 and rest[0] not in "[>"):
            return None
        if rest[0] in "[>":
            added = _EXTERNAL_ID
    else:
        position = match.end("declaration")
        if any(rest.startswith(markup) or markup.startswith(rest) for markup in ("<!--", "<?", "<!DOCTYPE")):
            return None
        if rest[0] == "<":
            added = f"<!DOCTYPE _{_EXTERNAL_ID}>"
    # Unknown entities are fatal in a standalone document too. The length stays the same.
    declaration = re.sub(r"(\sstandalone\s*=\s*)([\"'])yes\2", r"\1\2no\2 ", match["declaration"])
    return declaration + text[len(declaration) : position] + added + text[position:], position, len(added)


class _PrologReader:
    """File-like source for lxml that names an external document type (see the module description)."""

    def __init__(self, source: Any):
        self._source = source
        self._started = False
        # Line, column and length of the inserted part.
        self._added = (1, 1, 0)

    def read(self, size: int = -1) -> Any:
        data = self._source.read(size)
        if self._started or not data:
            return data
        self._started = True
        while (changed := self._change(data)) is None and len(data) < _PROLOG_SIZE:
            more = self._source.read(size)
            if not more:
                break
            data += more
        return data if changed is None else changed

    def _change(self, data: Any) -> Any:
        """The start of the document with an external document type; None if more data is needed."""
        text: Any = data
        encoding, cut = None, None
        if not isinstance(data, str):
            if len(data) < 4:
                # Can be a part of a byte order mark.
                return None
            encoding = _markup_codec(data)
            if encoding is None:
                return data
            cut = len(data) - len(data) % 2
            text = data[:cut].decode(encoding, "surrogatepass")
        changed = _name_external_dtd(text)
        if changed is None:
            return None
        text, position, length = changed
        line_start = text.rfind("\n", 0, position) + 1
        self._added = (text.count("\n", 0, position) + 1, position - line_start + 1, length)
        return text if encoding is None else text.encode(encoding, "surrogatepass") + data[cut:]

    def source_column(self, line: int, column: int) -> int:
        """Column in the source for a position that lxml reports."""
        added_line, added_column, length = self._added
        return column - length if line == added_line and column >= added_column + length else column


def _content_pattern(text: str) -> re.Pattern[str]:
    """The fastest pattern that finds what matters in ``text``, outside of the document type."""
    # Looking for one character first is much faster.
    if ("!" in text and "<!" in text) or ("?" in text and "<?" in text) or ("]" in text and "]]>" in text):
        return _MARKUP
    return _AMPERSAND


def _tag_state(state: str | None, text: str, start: int, end: int) -> str | None:
    """Where the position ``end`` of a document is, if ``state`` is where ``start`` is.

    Returns:
        None in a text, a quotation mark in the value of an attribute, "" elsewhere in a tag.
    """
    tag = text.rfind("<", start, end)
    while tag >= 0 and not _TAG_START.match(text, tag):
        tag = text.rfind("<", start, tag)
    if tag >= 0:
        # It is not allowed in the value of an attribute, so it starts a tag.
        state, start = "", tag + 1
    while state is not None:
        match = re.compile(state or "[\"'>]").search(text, start, end)
        if match is None:
            break
        start = match.end()
        state = "" if state else {">": None}.get(match[0], match[0])
    return state


def _internal_entities(document: Any) -> set[str]:
    """Entities of a document type that can stand in an attribute."""
    from lxml import etree

    try:
        dtd = etree.fromstring(document, hardened_xml_parser()).getroottree().docinfo.internalDTD
        # An external entity has no content, and a "<" is a fatal mistake in an attribute.
        return {e.name for e in dtd.iterentities() if e.orig is not None and "<" not in e.content}
    except (etree.XMLSyntaxError, AttributeError):
        # Not a document type that the parser can read.
        return set()


def _number_references(text: str) -> str:
    """Write the references to predefined entities in a text as numbers."""
    if "&" not in text:
        return text
    if text.count("&") * 32 > len(text):
        # Faster for many references, slower for a few.
        for name, number in _PREDEFINED.items():
            text = text.replace(f"&{name};", number)
        return text
    parts = _PREDEFINED_REFERENCE.split(text)
    parts[1::2] = [_PREDEFINED[name] for name in parts[1::2]]
    return "".join(parts)


def _last_error(errors: Any, start: int = 0) -> Any:
    """The last fatal mistake in an error log from the index ``start`` on; None if there is none."""
    last = None
    for index in range(len(errors) - 1, start - 1, -1):
        error = errors[index]
        if error.level_name == "FATAL":
            if error.type_name != "ERR_DOCUMENT_END":
                return error
            # libxml2 2.9 also reports "Extra content at the end" where a document breaks off,
            # which is misleading.
            last = last or error
    return last


class _Mark:
    """The position of a mistake for the parser, and the text around it."""

    def __init__(self, line: int, column: int, parts: list[Any]):
        self.position = (line, column)
        # The parts of the text that were kept then, and the start of the text that was returned later.
        self.parts = parts
        self.later = ""


def _start(part: Any) -> tuple[int, int]:
    """Position for the parser of the start of a part that ``_ReferenceReader`` keeps."""
    return part[0], part[1] + part[2]


class _ReferenceReader:
    """File-like source for lxml that changes every reference, "&" and "]]>" that the parser cannot read.

    See the module description. Comments, CDATA sections, processing instructions and the document
    type stay as they are. So does the whole document in an encoding in which the byte of an "&"
    can be a part of another character.
    """

    def __init__(self, source: _PrologReader):
        self._source = source
        self._started = False
        # Functions between the data and a text. Without them the data stays as it is.
        self._decoder: Any = None
        self._encode: Any = None
        # Encoding of a text that has one character for each byte.
        self._encoding: str | None = None
        # The same if it is one of ``_TWO_BYTES``.
        self._two_bytes = ""
        # The end of the data that was read, if it is cut in a reference or in "<!--", "]]>" and so on.
        self._held = ""
        # What ends the comment, CDATA section and so on that the text is in.
        self._until = ""
        self._tag: str | None = None
        # None before the document type, 1 in it, 2 in its internal part "[...]", 0 after it.
        self._doctype_level: int | None = None
        self._doctype_start = 0
        # XML declaration and document type, and the entities defined there.
        self._prolog = ""
        self._entities: set[str] | None = None
        # Position in the source after the returned text, and how many more characters the last line
        # has in the returned text.
        self._line = 1
        self._column = 1
        self._added = 0
        # The last parts of the text: these three values at the start of the part, the part in the
        # source and as it was returned.
        self._recent: deque[tuple[int, int, int, str, str]] = deque()
        self._recent_size = 0
        # Gives the error log of the parser, and how much of it was looked at.
        self.error_log: Callable[[], Any] = list
        self._errors_seen = 0
        # The last mistake: its line and column for the parser, and its column in the source.
        self._error: tuple[int, int, int] | None = None
        # Mistakes that can change what belongs to the root element: the first and the last end tag with a
        # wrong name ("first", "last"), the first start tag that was left out although its end tag follows
        # ("start"), and the end of the root element if something follows it ("end").
        self._marks: dict[str, _Mark] = {}
        self._start_tags_seen = 0

    def read(self, size: int = -1) -> Any:
        self._find_error()
        while True:
            data = self._source.read(size)
            if data and not self._started:
                self._started = True
                self._find_encoding(data)
            if self._encode is None:
                return data
            text = self._decoder.decode(data) if self._decoder else data
            changed = self._encode(self._escape(text, final=not data))
            if not data:
                if self._decoder:
                    # A part of a character at the end of the document.
                    changed += self._decoder.getstate()[0]
                    self._decoder.reset()
                return changed
            if changed:
                return changed

    def _find_encoding(self, data: Any) -> None:
        if isinstance(data, str):
            self._encode = str
            return
        codec = _markup_codec(data)
        if codec is None:
            return
        match = _PROLOG.match(data[:1000].decode(codec, "ignore"))
        assert match is not None  # every part of the pattern is optional
        if codec == "latin-1":
            declared = re.search(r"\sencoding\s*=\s*[\"']([^\"']+)", match["declaration"])
            self._encoding = declared[1] if declared else "utf-8"
            if re.search("2022|hz", self._encoding, re.IGNORECASE):
                return
            try:
                self._encoding = codecs.lookup(self._encoding).name
            except LookupError:
                self._encoding = codec
            if _TWO_BYTES.match(self._encoding):
                self._two_bytes = self._encoding
        self._prolog = match["declaration"]
        self._decoder = codecs.getincrementaldecoder(codec)("surrogatepass")
        self._encode = lambda text: text.encode(codec, "surrogatepass")

    def _escape(self, text: str, final: bool) -> str:
        """The next part of the document with each reference, "&" and "]]>" changed that the parser cannot read."""
        text = self._held + text
        pattern = _content_pattern(text)
        parts: list[str] = []
        # Up to where the text is in ``parts``, was searched, and ``self._tag`` is right.
        done = position = known = 0
        end = len(text)
        while True:
            if self._until:
                found = self._find_end(text, position)
                if found < 0:
                    break
                position = known = found + len(self._until)
                parts.append(self._change(text[done:position]))
                done = position
                self._until = ""
            match = (_DOCTYPE_MARKUP if self._doctype_level else pattern).search(text, position)
            if match is None:
                break
            markup = match[0]
            start, position = match.span()
            if markup == "&":
                if not final and len(text) - start <= _MAX_NAME and _CUT_REFERENCE.match(text, start):
                    end = start
                    break
                self._tag = _tag_state(self._tag, text, known, start)
                known = start
                if not self._is_reference(_REFERENCE.match(text, start)):
                    parts += [self._change(text[done:position]), _ESCAPE]
                    done = position
            elif markup == "]]>":
                self._tag = _tag_state(self._tag, text, known, start)
                known = start
                # In a tag the ">" ends it, and in the value of an attribute it is allowed.
                if self._tag is None:
                    parts += [self._change(text[done : position - 1]), _PREDEFINED["gt"]]
                    done = position
            elif markup in _MARKUP_END:
                parts.append(self._change(text[done:start]))
                done = start
                self._until = _MARKUP_END[markup]
                self._tag = None
            else:
                parts.append(self._change(text[done:position]))
                self._read_doctype(text, start, position)
                done = known = position
        if not final:
            end = min(end, self._cut(text, position))
        if self._doctype_level:
            self._prolog += text[self._doctype_start : end]
            self._doctype_start = 0
        elif not self._until:
            self._tag = _tag_state(self._tag, text, known, end)
        parts.append(self._change(text[done:end]))
        self._held = text[end:]
        changed = "".join(parts)
        self._move(text[:end], changed)
        return changed

    def _change(self, text: str) -> str:
        """A part of the document as the parser gets it. The current state applies to all of it."""
        # References in attributes are changed too, which has no effect.
        return text if self._until or self._doctype_level else _number_references(text)

    def _cut(self, text: str, position: int) -> int:
        """Where the end of ``text`` starts that can be a part of markup; ``position`` or later."""
        if self._until:
            end = max(position, len(text) - len(self._until) + 1)
            return self._character_start(text, position, end) if self._two_bytes else end
        match = _CUT_MARKUP.search(text, max(position, len(text) - 8))
        return match.start() if match else len(text)

    @staticmethod
    def _character_start(text: str, start: int, end: int) -> int:
        """The last position up to ``end`` at which a character starts for sure, if one starts at ``start``."""
        # A byte below 0x80 is the last one of a character.
        while end > start and text[end - 1] >= "\x80":
            end -= 1
        return end

    def _find_end(self, text: str, position: int) -> int:
        """Where the end of the comment, CDATA section and so on starts; -1 if it is not in ``text[position:]``."""
        found = text.find(self._until, position)
        while self._two_bytes and found >= 0:
            before = text[self._character_start(text, position, found) : found + 1].encode("latin-1")
            if before.decode(self._two_bytes, "replace").endswith(self._until[0]):
                break
            # The first "]" is a part of another character.
            found = text.find(self._until, found + 1)
        return found

    def _read_doctype(self, text: str, start: int, end: int) -> None:
        """Follow the document type: ``text[start:end]`` is its start, its end or a square bracket."""
        markup = text[start:end]
        if markup == "<!DOCTYPE":
            if self._doctype_level is None:
                self._doctype_level, self._doctype_start = 1, start
        elif markup in "[]":
            self._doctype_level = 2 if markup == "[" else 1
        elif self._doctype_level == 1:
            self._doctype_level = 0
            self._prolog += text[self._doctype_start : end]

    def _is_reference(self, match: re.Match[str] | None) -> bool:
        """Whether the parser can read a reference at the current position."""
        if match is None:
            return False
        name, decimal = match["name"], match["decimal"]
        if name is None:
            number = int(decimal) if decimal else int(match["hexadecimal"], 16)
            return number <= 0x10FFFF and _NOT_XML.match(chr(number)) is None
        if self._tag is None and name.isascii():
            # An unknown entity in a text is read as it is written. So is an escaped "&", which is why
            # names that may have characters that XML does not allow there are escaped if unknown.
            return True
        if self._entities is None:
            self._entities = _internal_entities(self._encode(self._prolog + "<_/>"))
        return (name.encode("latin-1").decode(self._encoding, "replace") if self._encoding else name) in self._entities

    def _move(self, source: str, changed: str) -> None:
        """Move the position past a part of the source that was returned as ``changed``."""
        for mark in self._marks.values():
            if len(mark.later) < _RECENT_SIZE:
                mark.later += changed
        self._recent.append((self._line, self._column, self._added, source, changed))
        self._recent_size += len(source)
        while self._recent_size - len(self._recent[0][3]) > _RECENT_SIZE:
            self._recent_size -= len(self._recent.popleft()[3])
        newlines = source.count("\n")
        if newlines:
            self._line += newlines
            self._column, self._added = 1, 0
            source, changed = source[source.rfind("\n") + 1 :], changed[changed.rfind("\n") + 1 :]
        self._column += len(self._characters(source))
        self._added += len(changed) - len(source)

    def _characters(self, text: str) -> str:
        """A text with one character for each one that the parser counts."""
        if self._encoding == "utf-8" and not text.isascii():
            # Without the bytes that continue a character.
            return text.encode("latin-1").translate(None, bytes(range(0x80, 0xC0))).decode("latin-1")
        return text

    def _find_error(self) -> None:
        """Remember where the last mistake is in the source while that part of the text is kept."""
        errors = self.error_log()
        error = _last_error(errors, self._errors_seen)
        for new in errors[self._errors_seen :]:
            self._mark(new)
        self._errors_seen = len(errors)
        # The same choice as by ``_last_error()`` for the whole log.
        if error is not None and (self._error is None or error.type_name != "ERR_DOCUMENT_END"):
            self._error = (error.line, error.column, self._find_column(error.line, error.column))

    def _find_column(self, line: int, column: int) -> int:
        """Column in the source for a position in the returned text, if this part is still kept."""
        part = next((p for p in reversed(self._recent) if (p[0], p[1] + p[2]) <= (line, column)), None)
        if part is None:
            return column
        start_line, start_column, added, source, changed = part
        if line > start_line:
            start_column, added = 1, 0
        # Only this line. There is no line break in a reference.
        lines = slice(line - start_line, line - start_line + 1)
        source = self._characters("".join(source.split("\n", lines.stop)[lines]))
        changed = self._characters("".join(changed.split("\n", lines.stop)[lines]))
        before = 0
        for match in _NUMBER_REFERENCE.finditer(changed, 0, max(0, column - start_column - added)):
            start = match.start() - before
            if not source.startswith(match[0], start):
                predefined = _PREDEFINED_REFERENCE.match(source, start)
                before += len(match[0]) - (len(predefined[0]) if predefined else 1)
        return column - added - before

    def _mark(self, error: Any) -> None:
        """Keep the text around a mistake that can change what belongs to the root element."""

        def mark() -> _Mark:
            return _Mark(error.line, error.column, list(self._recent))

        if error.type_name == "ERR_TAG_NAME_MISMATCH":
            self._marks.setdefault("first", mark())
            self._marks["last"] = mark()
        elif error.type_name == "ERR_DOCUMENT_END":
            self._marks["end"] = mark()
        elif error.type_name == "ERR_GT_REQUIRED" and "Start Tag" in error.message and "start" not in self._marks:
            # As many as newer versions of libxml2 report.
            self._start_tags_seen += 1
            if self._start_tags_seen <= _MAX_ERRORS:
                end = _TAG_END.match(self._text_around(mark())[1])
                # An empty element, such as <b k=1/>, has no end tag.
                if end and not _EMPTY_END.search(end[0]):
                    self._marks["start"] = mark()

    def read_on(self, log: list[Any]) -> Any:
        """Look at the last mistakes, and read what the parser has left after the root element.

        Returns:
            The last part of what was left.
        """
        self.error_log = lambda: log
        self._find_error()
        self.error_log = list
        rest = _TailReader(self)
        try:
            while rest.read(_TAIL_SIZE):
                pass
        except Exception:
            # The parser does not need this part, so it may be damaged.
            return rest.tail
        return rest.tail

    def name_as_read(self, elem: Any) -> str:
        """The name of an element as it is in the text that this class keeps."""
        name = _qualified_name(elem)
        return name.encode(self._encoding, "replace").decode("latin-1") if self._encoding else name

    def text_around(self, name: str) -> tuple[str, str, tuple[int, int]] | None:
        """The text before and after a marked mistake, as the parser got it; None if there is no such mark.

        Returns:
            The two texts, each shortened to about the size that is kept, and the position of the first one.
        """
        mark = self._marks.get(name)
        return self._text_around(mark) if mark else None

    def recent_text(self) -> tuple[str, str, tuple[int, int]]:
        """The end of the document, as ``text_around()`` gives it for the start of this text."""
        parts = list(self._recent)
        return self._text_around(_Mark(*_start(parts[0]), parts)) if parts else ("", "", (0, 0))

    def _text_around(self, mark: _Mark) -> tuple[str, str, tuple[int, int]]:
        parts = mark.parts
        index = next((i for i in range(len(parts) - 1, -1, -1) if _start(parts[i]) <= mark.position), None)
        if index is None:
            return "", "", (0, 0)
        text = parts[index][4]
        start = self._find_offset(text, *_start(parts[index]), *mark.position)
        before = "".join([part[4] for part in parts[:index]]) + text[:start]
        after = text[start:] + "".join([part[4] for part in parts[index + 1 :]]) + mark.later
        return before, after, _start(parts[0])

    def _find_offset(self, text: str, start_line: int, start_column: int, line: int, column: int) -> int:
        """Where a position is in a text that starts at another position."""
        offset = 0
        for _ in range(line - start_line):
            offset = text.find("\n", offset) + 1
            start_column = 1
        characters = column - start_column
        if (start_line, start_column) == (1, 1) == (line, 1) and text.startswith(("\ufeff", "\xef\xbb\xbf")):
            # The parser does not count a byte order mark.
            characters += 1
        if self._encoding is None or text.isascii():
            return offset + characters
        if self._encoding == "utf-8":
            # A character is the first byte and those that continue it.
            for match in re.finditer(r"[^\x80-\xbf][\x80-\xbf]*", text[offset:]):
                if characters <= 0:
                    return offset + match.start()
                characters -= 1
            return len(text)
        line_end = text.find("\n", offset)
        content = text[offset : line_end if line_end >= 0 else len(text)].encode("latin-1")
        before = content.decode(self._encoding, "replace")[:characters]
        return offset + len(before.encode(self._encoding, "replace"))

    def source_column(self, line: int, column: int) -> int:
        """Column in the source for the position of the last mistake that lxml reports."""
        if self._error is not None and self._error[:2] == (line, column):
            column = self._error[2]
        else:
            column = self._find_column(line, column)
        return self._source.source_column(line, column)


class _TailReader:
    """File-like source for lxml that remembers the end of the data it returned."""

    def __init__(self, source: Any):
        self._source = source
        self.tail: Any = b""
        self.exhausted = False
        # Whether to end the data with ``_RELEASE``, and whether that was done.
        self.release = False
        self.released = False

    def read(self, size: int = -1) -> Any:
        data = self._source.read(size)
        if not data:
            # Not in a tag or comment that is cut, because the added one would end it, and not in UTF-16.
            if self.release and not self.released and b"\0" not in self.tail:
                end = self.tail.rfind(b">")
                if end > self.tail.rfind(b"<") and self.tail.rfind(b"-->") >= self.tail.rfind(b"<!--"):
                    self.released = True
                    return _RELEASE
            self.exhausted = True
        elif len(data) >= _TAIL_SIZE or not self.tail:
            self.tail = data[-_TAIL_SIZE:]
        else:
            self.tail = (self.tail + data)[-_TAIL_SIZE:]
        return data


def _qualified_name(elem: Any) -> str:
    """Name of an element as written in the document (``prefix:local``)."""
    local = elem.tag.rsplit("}", 1)[-1]
    return f"{elem.prefix}:{local}" if elem.prefix else local


def _tail_tags(tail: Any, root: Any) -> list[str]:
    """Start and end tags in the last part of a document, the last one possibly cut."""
    if not isinstance(tail, str):
        encoding = root.getroottree().docinfo.encoding or "utf-8"
        if b"\0" in tail:
            # UTF-16, UTF-32 (without the zero characters that this gives) or padding.
            wide = [tail.decode(codec, "replace").replace("\0", "") for codec in ("utf-16-le", "utf-16-be")]
            tail = next((text for text in wide if "<" in text), tail.replace(b"\0", b""))
    if not isinstance(tail, str):
        try:
            tail = tail.decode(encoding, "replace")
        except LookupError:
            tail = tail.decode("latin-1")
    markup = re.sub(r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<\?.*?(?:\?>|\Z)", "", tail, flags=re.DOTALL)
    return re.findall(r"<(?![!?])[^<>]*>?", markup)


def _closes(tag: str, elem: Any) -> bool:
    """Whether ``tag`` is the complete end tag of ``elem``."""
    return re.fullmatch(rf"</{re.escape(_qualified_name(elem))}\s*>", tag) is not None


def _last_branch(root: Any) -> list[Any]:
    """The root element, its last child, the last child of that one and so on."""
    branch = [root]
    while (elem := next(branch[-1].iterchildren("*", reversed=True), None)) is not None:
        branch.append(elem)
    return branch


def _closed_by_last_tags(tags: list[str]) -> int:
    """How many elements the end tags at the end of ``tags`` close, with an empty element before them."""
    count = 0
    for tag in reversed(tags):
        if not tag.startswith("</"):
            return count + tag.endswith("/>")
        count += 1
    return count


def _is_complete(root: Any, errors: list[Any], tags: list[str]) -> bool:
    """Whether a document with mistakes goes on to the end tag of its root element."""
    if not tags or not _closes(tags[-1], root):
        return False
    # The last end tag can also be that of a nested element with the same name as the root element.
    # Then the missing end tag can be the only mistake. libxml2 2.9 calls it ERR_DOCUMENT_END.
    if {e.type_name for e in errors} <= {"ERR_TAG_NOT_FINISHED", "ERR_DOCUMENT_END"}:
        return False
    branch = _last_branch(root)
    if all(_qualified_name(elem) != _qualified_name(root) for elem in branch[1:]):
        return True
    # The end tags of a complete document close the whole branch.
    return _closed_by_last_tags(tags) >= len(branch)


def _has_root_end_tag(root: Any, tags: list[str]) -> bool:
    """Whether the root element is closed, if its name is unique. Anything can follow it."""
    local = root.tag.rsplit("}", 1)[-1]
    return any(_closes(tag, root) for tag in tags) and next(root.iterdescendants(f"{{*}}{local}"), None) is None


def _open_elements(root: Any, tags: list[str]) -> list[Any]:
    """Elements that have no end tag in a document that breaks off, outermost first."""
    branch = _last_branch(root)
    if tags and not tags[-1].endswith(">"):
        if re.match(r"<[^/]", tags[-1]):
            # The parser makes an element of a start tag that is cut.
            return branch
        tags = tags[:-1]
    return branch[: max(1, len(branch) - _closed_by_last_tags(tags))]


def _read_tags(text: str, left_out: bool = False) -> Iterator[tuple[str, int, int, int]]:
    """For each tag in a text its name, by how much it changes the depth, and where it starts and ends.

    ``left_out``: whether the parser has left out the start tags with a mistake.
    """
    for match in _TAG.finditer(text):
        name, rest = match["name"], match["rest"] or ""
        if name is None:
            continue
        change = -1
        if not match["end"]:
            change = 0 if _EMPTY_END.search(rest) or (left_out and not _ATTRIBUTES.fullmatch(rest)) else 1
        yield name, change, match.start(), match.end()


def _has_content(text: str, name: str) -> bool | None:
    """Whether an element or a text comes before an end tag with the name, which was not expected there.

    Args:
        text: What follows a mistake, which can be in the middle of a tag
        name: Name of the root element

    Returns:
        None if the text has neither an element nor that end tag.
    """
    text = re.sub(r"\A[^<>]*>", "", _COMMENT.sub("", text))
    found, position = False, 0
    for tag, change, start, end in _read_tags(text):
        found = found or bool(text[position:start].strip())
        if change >= 0:
            return True
        if tag == name:
            return found
        position = end
    return None


def _has_left_content(text: str) -> bool:
    """Whether the last tag of a text can be the end tag of an element that was closed before its end.

    An end tag that is one too many can have the right name by chance, as the first one in
    ``<i></i><n>1</n></i>``. Then only the second one is a mistake for the parser.
    """
    tags = list(_read_tags(text))
    if not tags:
        return False
    name, _change, last, _end = tags.pop()
    # For each open element the names and ends of the elements in it.
    levels: list[list[tuple[str, int]]] = [[]]
    for tag, change, _start, end in tags:
        if change > 0:
            levels.append([])
            continue
        if change < 0:
            levels.pop()
            levels = levels or [[]]
        levels[-1].append((tag, end))
    for index, (tag, end) in enumerate(reversed(levels[-1])):
        if tag == name:
            return index > 0 or bool(text[end:last].strip())
    return False


def _is_followed_by_end_tag(before: str, after: str) -> bool:
    """Whether a start tag that the parser has left out has an end tag, with content between them.

    Without an end tag, as in ``<r><b ]]><i>1</i></r>``, the parser reads it as an empty element, and every
    other element is in its place.

    Args:
        before: The text before the mistake in the start tag
        after: The text after the mistake
    """
    name = before[before.rfind("<") + 1 :]
    after = re.sub(r"\A[^<>]*>", "", _COMMENT.sub("", after))
    depth, position, found = 0, 0, False
    for tag, change, start, end in _read_tags(after):
        found = found or change >= 0 or bool(after[position:start].strip())
        position = end
        if change >= 0:
            depth += change
        elif depth:
            depth -= 1
        else:
            return found and re.match(rf"{re.escape(tag)}(?![^\s/>])", name, re.ASCII) is not None
    # The end tag can come after the part that is kept.
    return found and len(after) >= _RECENT_SIZE


def _has_open_end_tag(text: str, name: str, closes: bool) -> bool:
    """Whether elements follow in a text before an end tag with the name whose start tag is not there.

    ``closes``: whether the document ends with such an end tag, in case this is not a part of the text.
    """
    depth, started = 0, False
    for tag, change, _start, _end in _read_tags(text):
        if change >= 0:
            if not depth and tag == name:
                # Another document.
                return False
            started = True
            depth += change
        elif depth:
            depth -= 1
        elif tag == name and started:
            return True
    return started and closes and len(text) >= _RECENT_SIZE


def _wrong_root_end_tag(root: Any, name: str, message: str, before: str, position: tuple[int, int]) -> str:
    """The name in an end tag with a wrong name if it is certain that it closed the root element, or "".

    Args:
        root: The root element
        name: Its name as it is in the text
        message: What the parser has reported for the end tag
        before: The text before the end of this tag
        position: Line and column where this text starts
    """
    local = re.escape(root.tag.rsplit("}", 1)[-1])
    match = re.match(rf"Opening and ending tag mismatch: {local} line ([0-9]+) and (.+)", message)
    # The line of the start tag. That of the root element ends in ``root.sourceline``.
    if match is None or int(match[1]) > root.sourceline:
        return ""
    if int(match[1]) == root.sourceline:
        # It can be that of another element with the same name in this line.
        lines = before.split("\n")[: max(0, root.sourceline - position[0] + 1)]
        starts = sum(tag == name and change >= 0 for tag, change, _start, _end in _read_tags("\n".join(lines)))
        if starts > (position == (1, 1)):
            return ""
    return f"/{match[2]}"


def _find_root_end(root: Any, log: list[Any], references: _ReferenceReader) -> tuple[str, str]:
    """The name in the end tag that closed the root element for the parser, and the text after this tag.

    The name is empty if it is not known, or if there is no such end tag.
    """
    name = references.name_as_read(root)
    full = len(log) >= _MAX_ERRORS
    around = references.text_around("end")
    content = _COMMENT.sub("", around[0]).rstrip() if around else ""
    if around and re.fullmatch(rf"</{re.escape(name)}\s*>", content[content.rfind("<") :]):
        # After any other tag the root element can still be open, because libxml2 2.9 also reports this
        # mistake where a document breaks off.
        return name, around[1]
    before, after, position = references.text_around("last") or references.recent_text()
    wrong_ends = [e for e in log if e.type_name == "ERR_TAG_NAME_MISMATCH"]
    if wrong_ends:
        end_tag = _wrong_root_end_tag(root, name, wrong_ends[-1].message, before, position)
        if end_tag:
            return end_tag, after
    if position != (1, 1):
        return "", ""
    # Not clear from the mistakes: follow the tags to the one that closed the root element.
    text = before + after
    depth = 0
    for tag, change, _start, end in _read_tags(text, full or any(e.type_name == "ERR_GT_REQUIRED" for e in log)):
        depth += change
        if change < 0 and depth <= 0:
            return tag, text[end:]
    return "", ""


def _find_damage(root: Any, log: list[Any], references: _ReferenceReader, tail: Any) -> str:
    """Describe how a tag with a mistake has changed which elements belong to the root element.

    An end tag without a start tag closes the element that is open at this point. Each further end tag then
    closes the element around the one it belongs to, and the last one closes the root element. The parser
    ignores what follows. It also leaves out a start tag with a mistake, as in ``<b k=1>x</b>``. Then the
    content is not in this element, and in most versions of libxml2 the end tag is one too many.

    Args:
        root: The root element
        log: All mistakes that the parser has reported
        references: Source of the parser
        tail: The end of the document as far as the parser has read it

    Returns:
        The description; empty if nothing is lost and every element is in its place.
    """
    if not log:
        return ""
    tail = references.read_on(log) or tail
    name = references.name_as_read(root)
    end_tag, after = _find_root_end(root, log, references)
    if end_tag == name:
        # Elements that only follow the root element, such as an error message in HTML, do not count.
        early = _has_open_end_tag(after, name, any(_closes(tag, root) for tag in _tail_tags(tail, root)[-1:]))
    else:
        early = bool(end_tag) and _has_content(after, name)
        if early is False and end_tag:
            # The end tag that is too many is near the end of the document. Only what comes after it
            # can be in the wrong place.
            first = references.text_around("first")
            early = first is not None and (_has_content(first[1], name) or _has_left_content(first[0]))
    if early:
        return f"an end tag closes <{_qualified_name(root)}> too early, so that data is lost"
    start = references.text_around("start")
    if start is not None and _is_followed_by_end_tag(*start[:2]):
        return "a start tag cannot be read, so that its content is not in the right place"
    return ""


def _last_error_message(errors: list[Any], source: _ReferenceReader, released: bool = False) -> str:
    """Describe the last mistake. ``released``: whether the data ended with ``_RELEASE``."""
    last = _last_error(errors)
    if last is None:
        return ""
    column = last.column
    if released and last.type_name in {"ERR_TAG_NOT_FINISHED", "ERR_DOCUMENT_END"}:
        # The parser reports these at the end of the data, which is after the added comment.
        column -= len(_RELEASE)
    column = source.source_column(last.line, column)
    return f" (last error: {last.message}, line {last.line}, column {column})"


def _break_message(root: Any, errors: list[Any], source: _ReferenceReader, released: bool = False) -> str:
    """Describe where a document breaks off. ``released``: whether the data ended with ``_RELEASE``."""
    message = f"the XML document is truncated or damaged: <{_qualified_name(root)}> is not closed"
    return message + _last_error_message(errors, source, released)


def hardened_xml_parser(recover: bool = True) -> Any:
    """Return an lxml ``XMLParser`` with entity/DTD/network resolution disabled.

    With ``recover=True`` the parser itself does not report a truncated document;
    :func:`safe_parse` and :func:`safe_iterparse` do.
    """
    from lxml import etree

    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        recover=recover,
    )


def safe_parse(source: Any, recover: bool = True) -> Any:
    """Parse an XML document with XXE protections enabled.

    Args:
        source: Path or file-like object
        recover: Accept documents with small mistakes. ``recover=False`` makes lxml
            raise ``XMLSyntaxError`` for any mistake.

    Raises:
        XMLBreakError: If ``recover`` is set and the document breaks off before the end
            of its root element, or has no root element.
    """
    from lxml import etree

    parser = hardened_xml_parser(recover=recover)
    if not hasattr(source, "read"):
        with open(source, "rb") as f:
            return _parse_stream(etree, f, parser, recover)
    return _parse_stream(etree, source, parser, recover)


def _parse_stream(etree: Any, source: Any, parser: Any, recover: bool) -> Any:
    if not recover:
        return etree.parse(source, parser=parser)
    references = _ReferenceReader(_PrologReader(source))
    references.error_log = lambda: parser.error_log
    reader = _TailReader(references)
    tree = etree.parse(reader, parser=parser)
    root = tree.getroot()
    if root is None:
        raise XMLBreakError("no XML document element")
    # libxml2 2.12 does not report a missing end tag after any other mistake, such as an unknown
    # entity or namespace prefix. So the end of the document is checked if there is a mistake at all.
    fatal = list(parser.error_log.filter_from_fatals())
    errors = fatal or list(parser.error_log)
    if not errors:
        return tree
    damage = _find_damage(root, list(parser.error_log), references, reader.tail)
    if damage:
        message = f"the XML document is damaged: {damage}"
        raise XMLBreakError(message + _last_error_message(errors, references), root=root)
    tags = _tail_tags(reader.tail, root)
    if not fatal and not tags:
        # A long comment follows the root element.
        return tree
    # ERR_DOCUMENT_END: the root element is closed, and something else follows it. This is not
    # reported after another mistake.
    closed = any(e.type_name == "ERR_DOCUMENT_END" for e in errors) or _has_root_end_tag(root, tags)
    if closed or _is_complete(root, errors, tags):
        return tree
    raise XMLBreakError(_break_message(root, errors, references), root=root, open_elements=_open_elements(root, tags))


def safe_iterparse(source: Any, events: tuple[str, ...] | None = None, recover: bool = True) -> Any:
    """Incrementally parse an XML document with XXE protections enabled.

    Args:
        source: Path or file-like object
        events: lxml event names, ``("end",)`` by default
        recover: Accept documents with small mistakes. ``recover=False`` makes lxml
            raise ``XMLSyntaxError`` for any mistake.

    Returns:
        Iterator of ``(event, element)``. If ``recover`` is set and the document breaks off
        before the end of its root element, or has no root element, it raises
        :class:`XMLBreakError` after the last complete element.
    """
    from lxml import etree

    kwargs: dict[str, Any] = {
        "resolve_entities": False,
        "no_network": True,
        "load_dtd": False,
        "dtd_validation": False,
        "recover": recover,
    }
    if events is not None:
        kwargs["events"] = events
    if not recover:
        return etree.iterparse(source, **kwargs)
    return _checked_events(etree, source, kwargs)


def _check_end(
    context: Any, reader: _TailReader, references: _ReferenceReader, last: Any, late: list[Any]
) -> tuple[list[Any], XMLBreakError | None]:
    """Find out whether a document that was read with ``iterparse`` breaks off.

    Args:
        context: The ``iterparse`` object, after its last event
        reader: Source of ``context``
        references: Source of ``reader``, for the position of an error
        last: The last event before the end of the data, or the first of ``late``
        late: Events that came after the end of the data

    Returns:
        The events of ``late`` that belong to complete elements, and the error if the document breaks off.
    """
    root = context.root
    if root is None:
        return [], XMLBreakError("no XML document element")
    log = list(context.error_log)
    full = len(log) >= _MAX_ERRORS
    errors = list(context.error_log.filter_from_fatals()) or (log if full else [])
    damage = _find_damage(root, log, references, reader.tail)
    if damage:
        message = f"the XML document is damaged: {damage}"
        return late, XMLBreakError(message + _last_error_message(log, references, reader.released), root=root)
    if not errors or (not late and last is not None and last[1] is root):
        return late, None
    return _check_open_end(root, errors, full, reader, references, late)


def _check_open_end(
    root: Any,
    errors: list[Any],
    full: bool,
    reader: _TailReader,
    references: _ReferenceReader,
    late: list[Any],
) -> tuple[list[Any], XMLBreakError | None]:
    """The part of ``_check_end()`` for a root element that the parser itself may have closed.

    ``full``: whether the parser may have left out mistakes in ``errors``.
    """
    tags = _tail_tags(reader.tail, root)
    # An unescaped "<" stops the incremental parser: it ignores the rest of the document.
    stopped = any(e.type_name == "ERR_NAME_REQUIRED" and e.message.startswith("StartTag") for e in errors)
    # If the data was released, only a wrong end tag or a start tag with a mistake, such as <b k=1/>, can leave
    # the root element of a complete document open.
    unbalanced = not reader.released or full or any(e.type_name in _UNBALANCED for e in errors)
    if not stopped and unbalanced and _is_complete(root, errors, tags):
        return late, None
    complete: list[Any] = []
    if not reader.released:
        # Some elements can be complete, because the parser has held them back.
        open_elements = _last_branch(root) if stopped else _open_elements(root, tags)
        complete = [(event, elem) for event, elem in late if elem not in open_elements]
    return complete, XMLBreakError(_break_message(root, errors, references, reader.released), root=root)


def _checked_events(etree: Any, source: Any, kwargs: dict[str, Any]) -> Iterator[Any]:
    """Yield the events of a document and raise where it breaks off."""
    if not hasattr(source, "read"):
        with open(source, "rb") as f:
            yield from _checked_events(etree, f, kwargs)
        return
    references = _ReferenceReader(_PrologReader(source))
    reader = _TailReader(references)
    context = etree.iterparse(reader, **kwargs)
    references.error_log = lambda: context.error_log
    reader.release = True
    item: Any = None
    late: list[Any] = []
    try:
        for item in context:
            if reader.exhausted:
                # Elements that no tag has closed, and if the data was not released, also those
                # that the parser has held back.
                late = [item, *context]
                break
            yield item
    except etree.XMLSyntaxError as e:
        # lxml 4.9 raises this for a document without a root element.
        if not reader.tail:
            raise
        raise XMLBreakError("no XML document element") from e
    finally:
        # Otherwise the parser and its source refer to each other, and only the garbage collector frees them.
        references.error_log = list

    complete, error = _check_end(context, reader, references, item, late)
    yield from complete
    if error is not None:
        raise error


def parse_for_reader(reader: Any, source: Any, empty_ok: bool = False) -> tuple[Any, list[Any]]:
    """Parse a whole document for a reader and apply the reader's ``on_error`` policy.

    Args:
        reader: ``BaseFileIterable`` that reads the document
        source: File-like object
        empty_ok: Accept a source without any data

    Returns:
        The root element and the elements in which the document breaks off, whose content may
        be incomplete. With ``on_error="skip"`` or ``"warn"`` the root element is None if
        nothing could be read; with ``empty_ok`` also if there is no data.

    Raises:
        FormatParseError: If the document cannot be read completely and the policy is ``"raise"``.
    """
    from lxml import etree

    tail_reader = _TailReader(source)
    try:
        return safe_parse(tail_reader).getroot(), []
    except XMLBreakError as e:
        reader._handle_parse_failure(str(e))
        return e.root, e.open_elements
    except (etree.XMLSyntaxError, EOFError) as e:
        # EOFError: a compressed file is cut.
        if not (empty_ok and isinstance(e, etree.XMLSyntaxError) and not tail_reader.tail):
            reader._handle_parse_failure(str(e))
        return None, []


def iterparse_for_reader(reader: Any, source: Any, entry: str | None = None) -> Iterator[Any]:
    """Yield the complete elements of a document and apply the reader's ``on_error`` policy.

    Args:
        reader: ``BaseFileIterable`` that reads the document
        source: File-like object
        entry: Name of the document inside an archive, for error messages

    Raises:
        FormatParseError: If the document cannot be read completely and the policy is ``"raise"``.
    """
    from lxml import etree

    try:
        for _event, elem in safe_iterparse(source, events=("end",)):
            yield elem
    except (XMLBreakError, etree.XMLSyntaxError, EOFError) as e:
        reader._handle_parse_failure(f"{entry}: {e}" if entry else str(e))
