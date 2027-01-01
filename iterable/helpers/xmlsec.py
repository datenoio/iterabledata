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
without notice.

After the first fatal mistake libxml2 goes on, but leaves out every later ``&amp;``, ``&lt;``
and so on, in the following records too. In recovery mode the helpers therefore change the
data before the parser gets it:

- They name an external document type, which is never loaded. Without one, an unknown entity
  such as ``&nbsp;`` is a fatal mistake.
- They escape an ``&`` that does not start a reference, which is always a fatal mistake, and the
  ``&`` of an unknown entity in an attribute, which libxml2 leaves out.
"""

from __future__ import annotations

import codecs
import re
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from typing import Any

# How much of the end of a document is kept to look for the end tag of the root element. lxml reads
# at most one chunk (32 KB) after this tag, so a whole-document parser always has the tag in here.
_TAIL_SIZE = 65536
# After an unescaped "&" the incremental parser holds everything back until it finds a ";". This
# comment at the end of the data releases it and adds no mistake to a complete document.
_RELEASE = b"<!--;-->"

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

# What is added after an "&" to escape it. The parser would leave out "&amp;" after another mistake.
_ESCAPE = "#38;"
# The longest name that libxml2 accepts. A longer one without a ";" is not read to its end.
_MAX_NAME = 50000
# Every "&" except those of the predefined entities and of most character references, and the start of
# the parts of a document in which it has no meaning. In the document type also what is needed to find
# its end.
_AMPERSAND = re.compile(
    r"&(?!(?:amp|lt|gt|quot|apos|#0*(?:[1-9][0-9]{2,3}|3[2-9]|[4-9][0-9])"
    r"|#x0*(?:[1-9a-fA-F][0-9a-fA-F]{2}|[2-9a-fA-F][0-9a-fA-F]));)"
)
_MARKUP = re.compile(rf"<(?:!(?:--|\[CDATA\[|DOCTYPE)|\?)|{_AMPERSAND.pattern}")
_DOCTYPE_MARKUP = re.compile(r"<!--|<\?|[\"'\[\]>]")
_MARKUP_END = {"<!--": "-->", "<![CDATA[": "]]>", "<?": "?>", '"': '"', "'": "'"}
# Start of such a part, cut at the end of the data.
_CUT_MARKUP = re.compile(r"<(?:!(?:-|\[[CDAT]*|D[OCTYP]*)?)?\Z")
_REFERENCE = re.compile(
    r"&(?:#0*(?P<decimal>[0-9]{1,7})|#x0*(?P<hexadecimal>[0-9a-fA-F]{1,6})"
    r"|(?P<name>[A-Za-z_:\x80-\U0010ffff][-.:0-9A-Za-z_\x80-\U0010ffff]*));"
)
_CUT_REFERENCE = re.compile(r"&#?[-.:0-9A-Za-z_\x80-\U0010ffff]*\Z")
# Characters that XML does not allow, also not as a number.
_NOT_XML = re.compile(r"[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class XMLBreakError(ValueError):
    """An XML document that breaks off before the end of its root element.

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
    """The fastest pattern that finds what matters for an "&" in ``text``, outside of the document type."""
    # Looking for one character first is much faster.
    if ("!" in text and "<!" in text) or ("?" in text and "<?" in text):
        return _MARKUP
    return _AMPERSAND


def _tag_state(state: str | None, text: str, start: int, end: int) -> str | None:
    """Where the position ``end`` of a document is, if ``state`` is where ``start`` is.

    Returns:
        None in a text, a quotation mark in the value of an attribute, "" elsewhere in a tag.
    """
    tag = text.rfind("<", start, end)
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


class _ReferenceReader:
    """File-like source for lxml that escapes every "&" the parser would leave out.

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
        # The end of the data that was read, if it is cut in a reference or in "<!--" and so on.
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
        # Position after the returned text, and the positions in it where ``_ESCAPE`` was added.
        self._line = 1
        self._column = 1
        self._added_lines = array("Q")
        self._added_columns = array("Q")

    def read(self, size: int = -1) -> Any:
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
        self._prolog = match["declaration"]
        self._decoder = codecs.getincrementaldecoder(codec)("surrogatepass")
        self._encode = lambda text: text.encode(codec, "surrogatepass")

    def _escape(self, text: str, final: bool) -> str:
        """The next part of the document with each "&" escaped that the parser would leave out."""
        text = self._held + text
        pattern = _content_pattern(text)
        parts = []
        # Up to where the text is in ``parts``, was searched, and ``self._tag`` is right.
        done = position = known = 0
        end = len(text)
        while True:
            if self._until:
                found = text.find(self._until, position)
                if found < 0:
                    break
                position = known = found + len(self._until)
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
                    parts.append(self._add_escape(text[done:position]))
                    done = position
            elif markup in _MARKUP_END:
                self._until = _MARKUP_END[markup]
                self._tag = None
            else:
                self._read_doctype(text, start, position)
                known = position
        if not final:
            end = min(end, self._cut(text, position))
        if self._doctype_level:
            self._prolog += text[self._doctype_start : end]
            self._doctype_start = 0
        elif not self._until:
            self._tag = _tag_state(self._tag, text, known, end)
        self._move(text[done:end])
        self._held = text[end:]
        return "".join([*parts, text[done:end]])

    def _cut(self, text: str, position: int) -> int:
        """Where the end of ``text`` starts that can be a part of markup; ``position`` or later."""
        if self._until:
            return max(position, len(text) - len(self._until) + 1)
        match = _CUT_MARKUP.search(text, max(position, len(text) - 8))
        return match.start() if match else len(text)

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

    def _add_escape(self, text: str) -> str:
        """Complete the "&" at the end of ``text`` and remember the position."""
        self._move(text)
        self._added_lines.append(self._line)
        self._added_columns.append(self._column)
        self._column += len(_ESCAPE)
        return text + _ESCAPE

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

    def _move(self, text: str) -> None:
        """Move the position past ``text``."""
        newlines = text.count("\n")
        if newlines:
            self._line += newlines
            self._column = 1
            text = text[text.rfind("\n") + 1 :]
        if self._encoding == "utf-8" and not text.isascii():
            # The parser counts characters: without the bytes that continue one.
            self._column += len(text.encode("latin-1").translate(None, bytes(range(0x80, 0xC0))))
        else:
            self._column += len(text)

    def source_column(self, line: int, column: int) -> int:
        """Column in the source for a position that lxml reports."""
        first, last = bisect_left(self._added_lines, line), bisect_right(self._added_lines, line)
        added = bisect_right(self._added_columns, column - len(_ESCAPE), first, last) - first
        return self._source.source_column(line, column - added * len(_ESCAPE))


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
            # UTF-16 and UTF-32 (or padding): without the zero bytes, ASCII tag names stay readable.
            tail = tail.replace(b"\0", b"")
            encoding = "latin-1"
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


def _break_message(root: Any, errors: list[Any], source: _ReferenceReader, released: bool = False) -> str:
    """Describe where a document breaks off. ``released``: whether the data ended with ``_RELEASE``."""
    message = f"the XML document is truncated or damaged: <{_qualified_name(root)}> is not closed"
    # libxml2 2.9 also reports "Extra content at the end" here, which is misleading.
    own = [e for e in errors if e.type_name != "ERR_DOCUMENT_END"] or errors
    if own:
        last = own[-1]
        column = last.column
        if released and last.type_name in {"ERR_TAG_NOT_FINISHED", "ERR_DOCUMENT_END"}:
            # The parser reports these at the end of the data, which is after the added comment.
            column -= len(_RELEASE)
        column = source.source_column(last.line, column)
        message += f" (last error: {last.message}, line {last.line}, column {column})"
    return message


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
    reader = _TailReader(references)
    tree = etree.parse(reader, parser=parser)
    root = tree.getroot()
    if root is None:
        raise XMLBreakError("no XML document element")
    errors = list(parser.error_log.filter_from_fatals())
    if not errors:
        return tree
    tags = _tail_tags(reader.tail, root)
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
    errors = list(context.error_log.filter_from_fatals())
    closed = not late and last is not None and last[1] is root
    if not errors or closed:
        return late, None
    tags = _tail_tags(reader.tail, root)
    # An unescaped "<" stops the incremental parser: it ignores the rest of the document.
    stopped = any(e.type_name == "ERR_NAME_REQUIRED" and e.message.startswith("StartTag") for e in errors)
    # If the data was released, only a wrong end tag can leave the root element of a complete document open.
    unbalanced = not reader.released or any(e.type_name == "ERR_TAG_NAME_MISMATCH" for e in errors)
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
