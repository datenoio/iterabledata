"""Reading the child elements and the text of lxml elements.

lxml gives comments, processing instructions and entities that it did not resolve
as child nodes of an element. Their ``tag`` is a function instead of a name, and the
text after them is in their ``tail``, not in the ``text`` of the element.
"""

from __future__ import annotations

import html
from typing import Any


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


def _is_entity(node: Any) -> bool:
    from lxml import etree

    return node.tag is etree.Entity
