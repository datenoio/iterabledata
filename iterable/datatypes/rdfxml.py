from __future__ import annotations

import typing
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..helpers.xmlsec import iterparse_for_reader
from ..helpers.xmltext import child_elements, element_text, element_xml
from ..types import Row
from .xml import etree_to_dict

_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_XML = "{http://www.w3.org/XML/1998/namespace}"
_XML_LITERAL = "http://www.w3.org/1999/02/22-rdf-syntax-ns#XMLLiteral"


class BlankNodeNames:
    """Names of the blank nodes of one document.

    A blank node with ``rdf:nodeID`` has this name. The others get a number in the order in
    which they are asked for, so reading a document again gives the same names.
    """

    def __init__(self):
        self._count = 0
        self._used: set[str] = set()
        self._elements: dict[Any, str] = {}
        self._node_ids: dict[str, str] = {}

    def _new(self) -> str:
        while True:
            self._count += 1
            name = f"_:bnode_{self._count}"
            if name not in self._used:
                self._used.add(name)
                return name

    def of_element(self, elem: Any) -> str:
        """Name of the blank node that an element without ``rdf:nodeID`` stands for."""
        name = self._elements.get(elem)
        if name is None:
            # The reference to the element keeps lxml from making another object for it.
            name = self._elements[elem] = self._new()
        return name

    def of_node_id(self, node_id: str) -> str:
        """Name of the blank node with this ``rdf:nodeID``."""
        # Files written by version 1.3.0 and older have the "_:" in the attribute.
        node_id = node_id.removeprefix("_:")
        name = self._node_ids.get(node_id)
        if name is None:
            name = f"_:{node_id}"
            if name in self._used:
                # An element before this one has got the name.
                name = self._new()
            self._used.add(name)
            self._node_ids[node_id] = name
        return name


def _attribute(attributes: Any, name: str, namespace: str) -> str | None:
    """Value of an attribute, without a namespace or in the given one; None if there is none.

    Takes an element or a dictionary of its attributes, which is faster for several names.
    """
    value = attributes.get(name)
    return attributes.get(namespace + name) if value is None else value


def _node_name(elem: Any, names: BlankNodeNames) -> tuple[str, str]:
    """Name and type of the node that an element stands for, as a subject and as an object."""
    attributes = dict(elem.items())
    uri = _attribute(attributes, "about", _RDF)
    if uri is None:
        uri = _attribute(attributes, "resource", _RDF)
    if uri:
        return uri, "uri"
    node_id = attributes.get(_RDF + "nodeID")
    return (names.of_node_id(node_id) if node_id else names.of_element(elem)), "bnode"


def parse_rdf_description(elem, prefix_strip=True, names: BlankNodeNames | None = None):
    """Parse RDF Description element into a triple-like structure

    Args:
        elem: Description element, or a property element with ``rdf:parseType="Resource"``
        prefix_strip: Strip XML namespace prefixes of the predicates
        names: Names of the blank nodes. Pass the same object for all elements of a document;
            without it the names are only valid in the returned record.
    """
    if names is None:
        names = BlankNodeNames()
    result = {}
    result["subject"], result["subject_type"] = _node_name(elem, names)

    # Parse properties (predicates and objects)
    triples = []
    for child in child_elements(elem):
        predicate_uri = child.tag if not prefix_strip else child.tag.rsplit("}", 1)[-1]
        for fields in _triple_objects(child, names):
            triples.append({"predicate": predicate_uri, "predicate_type": "uri", **fields})

    result["triples"] = triples
    return result


def _triple_objects(elem: Any, names: BlankNodeNames) -> list[dict[str, str]]:
    """Objects of the triples for a property element, as the fields of each triple; empty if it has no value."""
    attributes = dict(elem.items())
    resource = _attribute(attributes, "resource", _RDF)
    if resource is not None:
        return [{"object": resource, "object_type": "uri"}]
    node_id = attributes.get(_RDF + "nodeID")
    if node_id:
        return [{"object": names.of_node_id(node_id), "object_type": "bnode"}]

    parse_type = _attribute(attributes, "parseType", _RDF)
    if parse_type == "Resource":
        # The property element itself is the node.
        return [{"object": names.of_element(elem), "object_type": "bnode"}]
    if parse_type == "Literal":
        content = element_xml(elem)
        if not content:
            return []
        return [{"object": content.strip(), "object_type": "literal", "object_datatype": _XML_LITERAL}]

    text = element_text(elem)
    nested = child_elements(elem)
    if text and (text.strip() or not nested):
        # White space before a nested element is the indentation of the file, not a literal.
        return [_literal(text, attributes)]
    if nested and parse_type == "Collection":
        # The node is the list, which has no element of its own.
        return [{"object": names.of_element(elem), "object_type": "bnode"}]
    nodes = [_node_name(node, names) for node in nested]
    return [{"object": name, "object_type": node_type} for name, node_type in nodes]


def _literal(text: str, attributes: dict[str, str]) -> dict[str, str]:
    """Fields of a triple for a literal with its datatype and language."""
    fields = {"object": text.strip(), "object_type": "literal"}
    datatype = _attribute(attributes, "datatype", _RDF)
    if datatype:
        fields["object_datatype"] = datatype
    language = _attribute(attributes, "lang", _XML)
    if language:
        fields["object_language"] = language
    return fields


def _in_xml_literal(elem: Any) -> bool:
    """Whether an element is a part of the value of a property with ``rdf:parseType="Literal"``."""
    return any(_attribute(parent, "parseType", _RDF) == "Literal" for parent in elem.iterancestors())


# Attributes that RDF/XML defines. Records read with ``prefix_strip=True`` have them without the prefix,
# which RDF parsers do not accept for all of them.
_ATTRIBUTE_NAMES = {
    **{name: f"rdf:{name}" for name in ("ID", "about", "datatype", "nodeID", "parseType", "resource", "type")},
    "lang": "xml:lang",
}
# Keys of the attributes that name the node of a description.
_NODE_NAME_KEYS = tuple(f"@{prefix}{name}" for prefix in ("", "rdf:", _RDF) for name in ("about", "nodeID", "ID"))


def _name_node(record: Row) -> Row:
    """Replace ``subject`` in a record without triples with the attribute that names the node.

    ``subject`` stays a property, such as ``dc:subject``, if the record has such an attribute already or
    if the value is not a single name.
    """
    subject = record.get("subject")
    if isinstance(subject, (dict, list, tuple)) or any(record.get(key) is not None for key in _NODE_NAME_KEYS):
        return record
    named = {key: value for key, value in record.items() if key not in ("subject", "subject_type")}
    if subject is not None:
        if record.get("subject_type", "uri") == "uri":
            named["@rdf:about"] = subject
        else:
            named["@rdf:nodeID"] = str(subject).removeprefix("_:")
    return named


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
        self._names = BlankNodeNames()
        self.pos = 0

    @staticmethod
    def id() -> str:
        return "rdfxml"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def _is_record(self, elem: Any) -> bool:
        """Whether an element is a description that gives a record"""
        shorttag = elem.tag.rsplit("}", 1)[-1]
        if shorttag == self.tagname or shorttag == "rdf:" + self.tagname or elem.tag.endswith("}Description"):
            return not (self.parse_as_triples and _in_xml_literal(elem))
        # A property with rdf:parseType="Resource" is a description without an element of its own.
        return self.parse_as_triples and _attribute(elem, "parseType", _RDF) == "Resource" and not _in_xml_literal(elem)

    def read(self, skip_empty: bool = True) -> dict:
        """Read single RDF/XML record"""
        row = None
        while not row:
            try:
                elem = next(self.reader)
                if self._is_record(elem):
                    if self.parse_as_triples:
                        # Parse as RDF triples
                        row = parse_rdf_description(elem, self.prefix_strip, self._names)
                    else:
                        # Parse as regular XML
                        row = etree_to_dict(elem, self.prefix_strip)
                        # Extract the Description content. The only key is the name of the element,
                        # with its prefix if prefix_strip is False.
                        if elem.tag.rsplit("}", 1)[-1] in (self.tagname, "Description"):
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
            subject = record.get("subject")
            subject_type = record.get("subject_type", "uri")

            # Create RDF Description element
            if subject is None:
                # A blank node that nothing refers to needs no name.
                desc_attrib = {}
            elif subject_type == "uri":
                desc_attrib = {"{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about": subject}
            else:
                # The "_:" is not a part of the name in RDF/XML.
                desc_attrib = {"{http://www.w3.org/1999/02/22-rdf-syntax-ns#}nodeID": subject.removeprefix("_:")}

            desc = ET.Element("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description", desc_attrib)

            # Add triples as child elements
            for triple in record.get("triples", []):
                pred = triple.get("predicate", "")
                obj = triple.get("object", "")
                obj_type = triple.get("object_type", "literal")

                child = ET.SubElement(desc, pred)
                if obj_type == "uri":
                    child.set("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource", obj)
                elif obj_type == "bnode":
                    child.set("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}nodeID", obj.removeprefix("_:"))
                else:
                    child.text = obj
                    if triple.get("object_datatype"):
                        child.set("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}datatype", triple["object_datatype"])
                    if triple.get("object_language"):
                        child.set("{http://www.w3.org/XML/1998/namespace}lang", triple["object_language"])

        else:
            # Write as regular XML
            desc = ET.Element("rdf:Description")
            _add_content(desc, _name_node(record) if self.parse_as_triples else record)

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
