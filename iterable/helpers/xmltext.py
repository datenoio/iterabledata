"""Reading the names, the child elements, the text and the XML content of lxml elements.

lxml gives comments, processing instructions and entities that it did not resolve
as child nodes of an element. Their ``tag`` is a function instead of a name, and the
text after them is in their ``tail``, not in the ``text`` of the element.
"""

from __future__ import annotations

import copy
import html
from typing import Any
from xml.sax.saxutils import escape


def child_elements(elem: Any) -> list[Any]:
    """Child elements, without comments, processing instructions and entities."""
    return list(elem.iterchildren("*"))


def element_text(elem: Any, html_entities: bool = False) -> str | None:
    """Text of an element before its first child element, as written in the document.

    A comment or a processing instruction has no effect: ``a<!-- c -->b`` gives ``ab``.
    An entity that the parser did not resolve stays as a reference, ``a&nbsp;b``, because
    only the document type can tell what it stands for.

    Args:
        elem: lxml element
        html_entities: Replace references that HTML defines, such as ``&nbsp;``, by their
            characters. For text that is parsed further, such as numbers.

    Returns:
        The text with its white space; None if there is none.
    """
    text = elem.text
    if not len(elem):
        return text
    parts = [text] if text else []
    for node in elem:
        if isinstance(node.tag, str):
            break
        if _is_entity(node):
            parts.append(html.unescape(node.text) if html_entities else node.text)
        if node.tail:
            parts.append(node.tail)
    return "".join(parts) or None


def element_xml(elem: Any) -> str:
    """Content of an element as XML: its text and child nodes, without its own tags.

    Each child element declares the namespaces that it uses, so the content can be read without
    the rest of the document.
    """
    from lxml import etree

    parts = [escape(elem.text or "")]
    for node in elem:
        if isinstance(node.tag, str):
            # lxml declares all namespaces that are known at this place. Keep those in use.
            node = copy.deepcopy(node)
            etree.cleanup_namespaces(node)
        parts.append(etree.tostring(node, encoding="unicode"))
    return "".join(parts)


def prefixed_name(elem: Any) -> str:
    """Name of an element as written in the document: ``prefix:name``, or ``name`` if it has no prefix.

    lxml gives ``{namespace}name`` as the ``tag``, which is not a name that can be written to XML.
    """
    name = elem.tag.rsplit("}", 1)[-1]
    return f"{elem.prefix}:{name}" if elem.prefix else name


def prefixed_attributes(elem: Any) -> list[tuple[str, str]]:
    """Attributes of an element with the names as written in the document, ``prefix:name``."""
    # lxml has no prefix for attributes, and ``nsmap`` is ambiguous if a namespace has two prefixes.
    return [
        (elem.xpath("name(@*[$n])", n=number) if name.startswith("{") else name, value)
        for number, (name, value) in enumerate(elem.attrib.items(), start=1)
    ]


def _is_entity(node: Any) -> bool:
    from lxml import etree

    return node.tag is etree.Entity
