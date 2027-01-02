"""N3 (Notation3) RDF format support using rdflib."""

from __future__ import annotations

import typing

try:
    from rdflib import Graph, URIRef
    from rdflib.graph import QuotedGraph

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False

from ..base import BaseCodec, BaseFileIterable
from ..types import Row
from ._shared import rdf_term_to_str


def _term_to_n3(term) -> str:
    """Convert an rdflib term to N3 text."""
    if isinstance(term, QuotedGraph):
        # Sorted, because rdflib does not keep the order of the statements
        statements = sorted(" ".join(_term_to_n3(part) for part in statement) for statement in term)
        return f"{{ {' . '.join(statements)} }}" if statements else "{}"
    if isinstance(term, URIRef):
        # URIRef.n3() raises an exception for some URIs that the parser accepts, such as a URI with a space
        return f"<{term}>"
    return term.n3()


def _term_to_str(term) -> str:
    """Convert an rdflib term to the value of a record: N3 text for a formula, and the string form for other terms.

    The identifier of a formula is not usable: rdflib numbers the formulas of the whole process, so a
    formula gets a different identifier each time the file is read.
    """
    return _term_to_n3(term) if isinstance(term, QuotedGraph) else rdf_term_to_str(term)


class N3Iterable(BaseFileIterable):
    """N3 RDF format: yields one record per triple (subject, predicate, object).

    A formula is given as N3 text, such as ``{ ?x <http://example.org/knows> ?y }``. Its statements give
    no records, because the file does not assert them.
    """

    datamode = "text"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[typing.Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        options: dict[str, typing.Any] | None = None,
    ):
        if options is None:
            options = {}
        if not HAS_RDFLIB:
            raise ImportError("N3 support requires 'rdflib'. Install with: pip install iterabledata[rdf]") from None
        super().__init__(filename, stream, codec=codec, binary=False, mode=mode, options=options)
        self.graph = None
        self.iterator = None
        self.pos = 0
        self.reset()

    def reset(self) -> None:
        """Reset iterable and (re)load graph."""
        super().reset()
        self.pos = 0
        if self.mode == "r":
            self.graph = Graph()
            if self.fobj is not None:
                content = self.fobj.read()
                self.graph.parse(data=content, format="n3")
            elif self.filename is not None:
                self.graph.parse(self.filename, format="n3")
            triples = [
                {
                    "subject": _term_to_str(s),
                    "predicate": _term_to_str(p),
                    "object": _term_to_str(o),
                }
                for s, p, o in self.graph
            ]
            self.iterator = iter(triples)
        else:
            self.graph = Graph()

    @staticmethod
    def id() -> str:
        return "n3"

    @staticmethod
    def is_flatonly() -> bool:
        return True

    def read(self, skip_empty: bool = True) -> Row:
        """Read single triple record."""
        try:
            row = next(self.iterator)
            self.pos += 1
            return row
        except (StopIteration, EOFError, ValueError):
            raise StopIteration from None
