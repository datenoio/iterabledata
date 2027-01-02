from __future__ import annotations

import re
import typing

try:
    from rdflib import BNode, Graph, Literal, URIRef
    from rdflib.namespace import RDF  # noqa: F401

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False

from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..types import Row

# Keys of a record that name its subject, so they cannot be the key of a predicate.
_SUBJECT_KEYS = ("subject", "@id")

# Texts that are written as a URI. Text that only starts like one has characters that no URI can have.
_URI_RE = re.compile(r'https?://[^\x00-\x20<>"{}|\\^`]*')

# Name of a blank node, as the reader gives it.
_BLANK_NODE_RE = re.compile(r"_:(\w(?:[\w.-]*[\w-])?)")


def _term_to_str(term: Any) -> str:
    """Text of an RDF term. Blank nodes start with ``_:``, as in N-Triples and RDF/XML records."""
    return f"_:{term}" if isinstance(term, BNode) else str(term)


def _properties(graph: Any, subject: Any, predicate: Any = None) -> dict[str, Any]:
    """Values of the predicates of a subject, by the local name of the predicate.

    Several values of a predicate are a list, in the order of the file. Values that differ only in their
    language or datatype, which records do not have, are one value.

    The key is the whole URI if the local name is ambiguous: two predicates of the subject have it, or it is
    the key of the subject itself.
    """
    # rdflib gives the triples of one subject in the order of the file, but the whole graph in any order.
    values: dict[str, dict[str, None]] = {}
    for _, p, o in graph.triples((subject, predicate, None)):
        values.setdefault(str(p), {})[_term_to_str(o)] = None

    uris: dict[str, list[str]] = {}
    for uri in values:
        uris.setdefault(uri.split("/")[-1].split("#")[-1], []).append(uri)

    properties: dict[str, Any] = {}
    for name, same_name in uris.items():
        for uri in same_name:
            key = uri if len(same_name) > 1 or name in _SUBJECT_KEYS else name
            objects = list(values[uri])
            properties[key] = objects[0] if len(objects) == 1 else objects
    return properties


def _object_term(value: Any) -> Any:
    """RDF term for a value of a record"""
    if isinstance(value, str):
        if _URI_RE.fullmatch(value):
            return URIRef(value)
        blank_node = _BLANK_NODE_RE.fullmatch(value)
        if blank_node:
            return BNode(blank_node[1])
    return Literal(value)


class TurtleIterable(BaseFileIterable):
    """Turtle RDF format: one record per subject, with the values of its predicates."""

    datamode = "text"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        subject: str | None = None,
        predicate: str | None = None,
        options: dict[str, Any] | None = None,
    ):
        """
        Initialize Turtle iterable.

        Args:
            subject: Read only the record of the subject with this URI
            predicate: Read only the values of the predicate with this URI; subjects without it give no record
        """
        if options is None:
            options = {}
        if not HAS_RDFLIB:
            raise ImportError("RDF/Turtle support requires 'rdflib' package")
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, options=options)
        self.subject = subject
        self.predicate = predicate
        if "subject" in options:
            self.subject = options["subject"]
        if "predicate" in options:
            self.predicate = options["predicate"]
        self.graph = None
        self.reset()
        pass

    def reset(self):
        """Reset iterable"""
        super().reset()
        self.pos = 0

        if self.mode == "r":
            # Load RDF graph
            self.graph = Graph()
            if self.fobj is not None:
                # Read from file object
                content = self.fobj.read()
                self.graph.parse(data=content, format="turtle")
            elif self.filename is not None:
                self.graph.parse(self.filename, format="turtle")

            # Each record represents a subject with its properties
            predicate = URIRef(self.predicate) if self.predicate else None
            subjects = [URIRef(self.subject)] if self.subject else dict.fromkeys(self.graph.subjects(predicate))
            records = []
            for subject in subjects:
                properties = _properties(self.graph, subject, predicate)
                if properties:
                    records.append({"subject": _term_to_str(subject), **properties})

            self.iterator = iter(records)
        else:
            # Write mode
            self.graph = Graph()
            self.subjects = {}  # Track subjects we've seen

    @staticmethod
    def id() -> str:
        return "turtle"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    def read(self, skip_empty: bool = True) -> dict:
        """Read single Turtle/RDF record"""
        try:
            row = next(self.iterator)
            self.pos += 1
            return row
        except (StopIteration, EOFError, ValueError):
            raise StopIteration from None

    def write(self, record: Row) -> None:
        """Write single Turtle/RDF record"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        # Convert dict to RDF triples
        subject_uri = record.get("subject", record.get("@id"))
        if not subject_uri:
            # Generate a blank node
            subject = BNode()
        else:
            blank_node = _BLANK_NODE_RE.fullmatch(str(subject_uri))
            subject = BNode(blank_node[1]) if blank_node else URIRef(subject_uri)

        for key, value in record.items():
            if key in _SUBJECT_KEYS:
                continue
            predicate = URIRef(key)
            # A list has the values of a predicate that is repeated, so an empty one writes nothing.
            for item in value if isinstance(value, (list, tuple)) else [value]:
                self.graph.add((subject, predicate, _object_term(item)))

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk Turtle/RDF records"""
        for record in records:
            self.write(record)

    def close(self):
        """Close and serialize graph if in write mode"""
        if self.mode in ["w", "wr"] and self.graph is not None:
            if self.fobj is not None:
                self.fobj.write(self.graph.serialize(format="turtle"))
            elif self.filename is not None:
                self.graph.serialize(destination=self.filename, format="turtle")
        super().close()
