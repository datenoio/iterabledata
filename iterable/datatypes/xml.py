from __future__ import annotations

import typing
from collections import defaultdict
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError
from ..helpers.xmlsec import XMLBreakError, safe_iterparse
from ..helpers.xmltext import child_elements, element_text, prefixed_attributes, prefixed_name

PREFIX_STRIP = False
PREFIX = ""


def _emit_element(tag: str, value: Any, out: list[str]) -> None:
    """Serialize one ``tag: value`` pair following the reader's conventions.

    Scalars become text children, dicts become nested elements (``@name``
    keys become attributes, ``#text`` becomes mixed text), lists become
    repeated elements, and ``None`` becomes an empty element — matching what
    :func:`etree_to_dict` yields on read.
    """
    if isinstance(value, dict):
        attribs = "".join(f" {k[1:]}={quoteattr(str(v))}" for k, v in value.items() if k.startswith("@"))
        children = [(k, v) for k, v in value.items() if not k.startswith("@") and k != "#text"]
        text = escape(str(value["#text"])) if "#text" in value and value["#text"] is not None else ""
        if not children and not text:
            out.append(f"<{tag}{attribs}/>")
            return
        out.append(f"<{tag}{attribs}>")
        if text:
            out.append(text)
        for child_tag, child_value in children:
            _emit_element(child_tag, child_value, out)
        out.append(f"</{tag}>")
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _emit_element(tag, item, out)
        return
    if value is None:
        out.append(f"<{tag}/>")
        return
    out.append(f"<{tag}>{escape(str(value))}</{tag}>")


def etree_to_dict(t, prefix_strip=True):
    """Converts tree of XML elements from lxml to python dictionary

    With ``prefix_strip=False`` the names of elements and attributes keep their namespace prefix,
    ``prefix:name``, which is the form that :func:`_emit_element` can write.
    """
    tag = t.tag.rsplit("}", 1)[-1] if prefix_strip else prefixed_name(t)
    d = {tag: {} if t.attrib else None}
    # Most elements have no child nodes, and then the text is ``t.text``.
    children = child_elements(t) if len(t) else []
    if children:
        dd = defaultdict(list)
        for child in children:
            for k, v in etree_to_dict(child, prefix_strip).items():
                dd[k].append(v)
        d = {tag: {k: v[0] if len(v) == 1 else v for k, v in dd.items()}}
    if t.attrib:
        attributes = t.attrib.items() if prefix_strip else prefixed_attributes(t)
        d[tag].update(("@" + k.rsplit("}", 1)[-1], v) for k, v in attributes)
    text = element_text(t) if len(t) else t.text
    if text:
        text = text.strip()
        if children or t.attrib:
            if text:
                d[tag]["#text"] = text
        else:
            d[tag] = text
    return d


def _tag_names(fobj: Any) -> set[str]:
    """Names of all elements in a document without namespaces.

    A document that breaks off gives the names up to there; reading its records reports it.
    """
    names = set()
    try:
        for _event, elem in safe_iterparse(fobj, events=("start",)):
            if elem.tag:
                names.add(elem.tag.rsplit("}", 1)[-1])
    except XMLBreakError:
        pass
    return names


class XMLIterable(BaseFileIterable):
    datamode = "binary"
    tagname: str | None = None

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode="r",
        tagname: str | None = None,
        prefix_strip: bool = True,
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        super().__init__(filename, stream, codec=codec, mode=mode, binary=True, encoding="utf8", options=options)
        if tagname is not None:
            self.tagname = tagname
        # Standard factory path (open_iterable) passes prefix_strip via options
        self.prefix_strip = options.get("prefix_strip", prefix_strip)
        self.reset()

    def reset(self):
        super().reset()
        if self.mode in ("w", "wr"):
            # Streaming writer: the document header/root opens lazily on the
            # first write and the root closes in close().
            self.reader = None
            self._write_root = getattr(self, "root_tag", None) or "root"
            self._write_started = False
            self.pos = 0
            return
        self.reader = safe_iterparse(self.fobj)
        self.pos = 0
        # Track position for error context
        self._current_element_number = 0
        self._current_byte_offset = 0

    @staticmethod
    def id() -> str:
        return "xml"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    @staticmethod
    def has_tables() -> bool:
        """Indicates if this format supports multiple tables/tags."""
        return True

    def is_streaming(self) -> bool:
        """Returns True - XML uses iterparse for streaming"""
        return True

    def list_tables(self, filename: str | None = None) -> list[str] | None:
        """List available tag names in the XML file.

        Can be called as:
        - Instance method: `iterable.list_tables()` - reuses open file if possible
        - With filename: `iterable.list_tables(filename)` - opens file temporarily

        Args:
            filename: Optional filename. If None, uses instance's filename.

        Returns:
            list[str]: List of unique tag names found in the document, or empty list if no elements.
        """
        target_filename = filename if filename is not None else self.filename
        if target_filename is None:
            # Try to use open file if available
            if hasattr(self, "fobj") and self.fobj is not None:
                try:
                    current_pos = self.fobj.tell()
                    self.fobj.seek(0)
                    tag_names = _tag_names(self.fobj)
                    self.fobj.seek(current_pos)
                    return sorted(list(tag_names))
                except (AttributeError, OSError):
                    return None
            return None

        # Parse file to get unique tag names
        try:
            with open(target_filename, "rb") as f:
                tag_names = _tag_names(f)
        except Exception:
            return None

        return sorted(list(tag_names)) if tag_names else []

    def _write_chunk(self, text: str) -> None:
        """Write text to the binary target."""
        self.fobj.write(text.encode("utf-8"))

    def _start_document(self) -> None:
        """Emit the XML declaration and root element once."""
        if self._write_started:
            return
        root = self._write_root
        self._write_chunk(f'<?xml version="1.0" encoding="utf-8"?><{root}>')
        self._write_started = True

    def _emit_record(self, record: dict) -> None:
        """Serialize one record dict as a ``<tagname>`` element."""
        tagname = getattr(self, "tagname", None) or "item"
        parts: list[str] = []
        _emit_element(tagname, dict(record), parts)
        self._write_chunk("".join(parts))

    def write(self, record: dict) -> None:
        """Write single XML record as a ``<tagname>`` element."""
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return
            record = validated
        self._start_document()
        self._emit_record(record)

    def write_bulk(self, records: list[dict]) -> None:
        """Write bulk XML records as ``<tagname>`` elements."""
        if records is None:
            raise TypeError("write_bulk() requires a list of records, got None")
        if self._validation_hooks:
            validated_records = []
            for record in records:
                validated = self._apply_validation_hooks(record)
                if validated is not None:  # Not skipped
                    validated_records.append(validated)
            records = validated_records
        if not records:
            return
        self._start_document()
        for record in records:
            self._emit_record(record)

    def close(self):
        """Close the root element, then the underlying file."""
        if self.mode in ("w", "wr") and getattr(self, "_write_started", False):
            self._write_chunk(f"</{self._write_root}>")
            self._write_started = False
        super().close()

    def read(self, skip_empty: bool = True) -> dict:
        """Read single XML record"""
        if not self.tagname:
            # Not subject to ``on_error``: no record can be read without it.
            raise FormatParseError(
                format_id="xml",
                message="tagname parameter is required: the name of the element that holds one record. Use "
                "open_iterable(filename, iterableargs={'tagname': 'item'}); list_tables() gives the names in the file",
                filename=self.filename,
            )
        row = None
        while not row:
            try:
                # Get byte offset before reading if possible
                if hasattr(self.fobj, "tell"):
                    try:
                        self._current_byte_offset = self.fobj.tell()
                    except (OSError, AttributeError):
                        pass

                event, elem = next(self.reader)
                self._current_element_number += 1
                shorttag = elem.tag.rsplit("}", 1)[-1]
                if shorttag == self.tagname:
                    try:
                        row = etree_to_dict(elem, self.prefix_strip)
                        # Free memory: clear processed element and prune older siblings.
                        elem.clear()
                        parent = elem.getparent()
                        if parent is not None:
                            while elem.getprevious() is not None:
                                del parent[0]
                    except Exception as e:
                        # Handle parse errors according to error policy
                        error = FormatParseError(
                            format_id="xml",
                            message=str(e),
                            filename=self.filename,
                            row_number=self._current_element_number,
                            byte_offset=self._current_byte_offset if self._current_byte_offset > 0 else None,
                            original_line=None,  # XML is binary, no original line
                        )
                        self._handle_error(
                            error,
                            row_number=self._current_element_number,
                            byte_offset=self._current_byte_offset if self._current_byte_offset > 0 else None,
                            original_line=None,
                        )
                        # If we get here, error was handled (skip/warn), continue to next element
                        continue
            except StopIteration:
                # No more elements to read
                raise
            except Exception as e:
                # Handle XML parsing errors
                error = FormatParseError(
                    format_id="xml",
                    message=str(e),
                    filename=self.filename,
                    row_number=self._current_element_number,
                    byte_offset=self._current_byte_offset if self._current_byte_offset > 0 else None,
                    original_line=None,
                )
                self._handle_error(
                    error,
                    row_number=self._current_element_number,
                    byte_offset=self._current_byte_offset if self._current_byte_offset > 0 else None,
                    original_line=None,
                )
                # If we get here, error was handled (skip/warn), continue to next element
                continue

        self.pos += 1
        # The only key is the name of the record element, with its prefix if prefix_strip is False.
        return next(iter(row.values()))
