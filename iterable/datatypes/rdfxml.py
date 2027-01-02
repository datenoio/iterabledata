from __future__ import annotations

import typing
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..helpers.xmlsec import iterparse_for_reader
from ..helpers.xmltext import child_elements, element_text
from ..types import Row
from .xml import etree_to_dict

_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_XML = "{http://www.w3.org/XML/1998/namespace}"


def _attribute(elem, name, namespace):
    """Value of an attribute, without a namespace or in the given one; None if there is none."""
    value = elem.get(name)
    return elem.get(namespace + name) if value is None else value


def _triple_object(elem):
    """Object of the triple for a property element, as the fields of the triple; None if it has no value."""
    resource = _attribute(elem, "resource", _RDF)
    if resource is not None:
        return {"object": resource, "object_type": "uri"}

    text = element_text(elem)
    nested = bool(child_elements(elem))
    if text and (text.strip() or not nested):
        # White space before a nested element is the indentation of the file, not a literal.
        fields = {"object": text.strip(), "object_type": "literal"}
        datatype = _attribute(elem, "datatype", _RDF)
        if datatype:
            fields["object_datatype"] = datatype
        language = _attribute(elem, "lang", _XML)
        if language:
            fields["object_language"] = language
        return fields

    if nested:
        # Nested RDF structure
        return {"object": f"_:bnode_{id(elem)}", "object_type": "bnode"}
    return None


def parse_rdf_description(elem, prefix_strip=True):
    """Parse RDF Description element into a triple-like structure"""
    result = {}

    # Get about/resource attribute (subject)
    subject = _attribute(elem, "about", _RDF)
    if subject is None:
        subject = _attribute(elem, "resource", _RDF)

    if subject:
        result["subject"] = subject
        result["subject_type"] = "uri"
    else:
        # Blank node
        result["subject"] = f"_:bnode_{id(elem)}"
        result["subject_type"] = "bnode"

    # Parse properties (predicates and objects)
    triples = []
    for child in child_elements(elem):
        predicate_uri = child.tag if not prefix_strip else child.tag.rsplit("}", 1)[-1]
        fields = _triple_object(child)
        if fields is not None:
            triples.append({"predicate": predicate_uri, "predicate_type": "uri", **fields})

    result["triples"] = triples
    return result


# Attributes that RDF/XML defines. Records read with ``prefix_strip=True`` have them without the prefix,
# which RDF parsers do not accept for all of them.
_ATTRIBUTE_NAMES = {
    **{name: f"rdf:{name}" for name in ("ID", "about", "datatype", "nodeID", "parseType", "resource", "type")},
    "lang": "xml:lang",
}


def _add_content(elem, value):
    """Add a value to an ElementTree element, following the conventions of ``etree_to_dict()``.

    In a dict, ``@name`` keys are attributes, ``#text`` is the text, and the other keys are child
    elements, repeated for each item of a list. ``None`` adds nothing.
    """
    import xml.etree.ElementTree as ET

    if not isinstance(value, dict):
        if value is not None:
            elem.text = str(value)
        return
    for key, item in value.items():
        if key == "#text":
            _add_content(elem, item)
        elif not key.startswith("@"):
            for child_value in item if isinstance(item, (list, tuple)) else [item]:
                _add_content(ET.SubElement(elem, key), child_value)
        elif item is not None:
            elem.set(_ATTRIBUTE_NAMES.get(key[1:], key[1:]), str(item))


class RDFXMLIterable(BaseFileIterable):
    """
    RDF/XML format reader/writer.
    RDF/XML is a specific XML format for representing RDF data.
    """

    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode="r",
        tagname: str | None = None,
        prefix_strip: bool = True,
        parse_as_triples: bool = True,
        options: dict[str, Any] | None = None,
    ):
        """
        Initialize RDF/XML iterable.

        Args:
            tagname: Tag name to iterate over (default: 'Description' or 'rdf:Description')
            prefix_strip: Strip XML namespace prefixes (default: True)
            parse_as_triples: Parse as RDF triples instead of XML structure (default: True)
        """
        if options is None:
            options = {}
        super().__init__(filename, stream, codec=codec, mode=mode, binary=True, encoding="utf8", options=options)
        self.tagname = tagname
        self.prefix_strip = prefix_strip
        self.parse_as_triples = parse_as_triples
        if "tagname" in options:
            self.tagname = options["tagname"]
        if "prefix_strip" in options:
            self.prefix_strip = options["prefix_strip"]
        if "parse_as_triples" in options:
            self.parse_as_triples = options["parse_as_triples"]

        if self.tagname is None:
            # Default to RDF Description elements
            self.tagname = "Description"

        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self._root_open = False
        self.reader = iterparse_for_reader(self, self.fobj)
        self.pos = 0

    @staticmethod
    def id() -> str:
        return "rdfxml"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single RDF/XML record"""
        row = None
        while not row:
            try:
                elem = next(self.reader)
                shorttag = elem.tag.rsplit("}", 1)[-1]

                # Check if this is an RDF Description element
                if shorttag == self.tagname or shorttag == "rdf:" + self.tagname or elem.tag.endswith("}Description"):
                    if self.parse_as_triples:
                        # Parse as RDF triples
                        row = parse_rdf_description(elem, self.prefix_strip)
                    else:
                        # Parse as regular XML
                        row = etree_to_dict(elem, self.prefix_strip)
                        # Extract the Description content. The only key is the name of the element,
                        # with its prefix if prefix_strip is False.
                        if shorttag in (self.tagname, "Description"):
                            row = next(iter(row.values()))
            except StopIteration:
                raise StopIteration from None

        self.pos += 1
        return row

    def write(self, record: Row) -> None:
        """Write single RDF/XML record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        # This is a simplified writer - full RDF/XML writing is complex
        # For now, we'll write as XML with RDF structure
        import xml.etree.ElementTree as ET

        if self.parse_as_triples and "triples" in record:
            # Write as RDF triples
            subject = record.get("subject", "_:bnode")
            subject_type = record.get("subject_type", "uri")

            # Create RDF Description element
            if subject_type == "uri":
                desc_attrib = {"{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about": subject}
            else:
                desc_attrib = {"{http://www.w3.org/1999/02/22-rdf-syntax-ns#}nodeID": subject}

            desc = ET.Element("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description", desc_attrib)

            # Add triples as child elements
            for triple in record.get("triples", []):
                pred = triple.get("predicate", "")
                obj = triple.get("object", "")
                obj_type = triple.get("object_type", "literal")

                child = ET.SubElement(desc, pred)
                if obj_type == "uri":
                    child.set("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource", obj)
                else:
                    child.text = obj
                    if triple.get("object_datatype"):
                        child.set("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}datatype", triple["object_datatype"])
                    if triple.get("object_language"):
                        child.set("{http://www.w3.org/XML/1998/namespace}lang", triple["object_language"])

        else:
            # Write as regular XML
            desc = ET.Element("rdf:Description")
            # Without triples, ``subject`` is a property like any other, such as ``dc:subject``.
            skipped = ("subject", "subject_type") if self.parse_as_triples else ()
            _add_content(desc, {key: value for key, value in record.items() if key not in skipped})

        # An XML document has one root, so all records go into one rdf:RDF element.
        if not self._root_open:
            self.fobj.write(b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
            self._root_open = True
        self.fobj.write(ET.tostring(desc, encoding="unicode").encode("utf-8"))
        self.fobj.write(b"\n")

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk RDF/XML records"""
        for record in records:
            self.write(record)

    def close(self) -> None:
        """Close the root element and the file"""
        if self._root_open and self.fobj is not None:
            self._root_open = False
            self.fobj.write(b"</rdf:RDF>\n")
        super().close()
