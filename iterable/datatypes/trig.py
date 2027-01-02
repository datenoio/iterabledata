"""TriG (RDF Triple Graph) format support using rdflib."""

from __future__ import annotations

import typing

try:
    from rdflib import Dataset, Graph
    from rdflib.graph import DATASET_DEFAULT_GRAPH_ID

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False

from ..base import BaseCodec, BaseFileIterable
from ..types import Row
from ._shared import rdf_term_to_str


class TriGIterable(BaseFileIterable):
    """TriG RDF format: yields one record per quad (subject, predicate, object, graph).

    ``graph`` is the URI or the blank-node identifier of the graph, and ``None`` for the default graph.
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
            raise ImportError("TriG support requires 'rdflib'. Install with: pip install iterabledata[rdf]") from None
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
            self.graph = Dataset()
            # Parse into a graph with a known identifier: Dataset.parse() and ConjunctiveGraph.parse()
            # of rdflib 6.0 give the default graph a new identifier for each file.
            default_graph = Graph(store=self.graph.store, identifier=DATASET_DEFAULT_GRAPH_ID)
            if self.fobj is not None:
                content = self.fobj.read()
                default_graph.parse(data=content, format="trig")
            elif self.filename is not None:
                default_graph.parse(self.filename, format="trig")
            quads = []
            for graph in self.graph.store.contexts():
                is_default = graph.identifier == DATASET_DEFAULT_GRAPH_ID
                name = None if is_default else rdf_term_to_str(graph.identifier)
                for s, p, o in graph:
                    quads.append(
                        {
                            "subject": rdf_term_to_str(s),
                            "predicate": rdf_term_to_str(p),
                            "object": rdf_term_to_str(o),
                            "graph": name,
                        }
                    )
            self.iterator = iter(quads)
        else:
            self.graph = Dataset()

    @staticmethod
    def id() -> str:
        return "trig"

    @staticmethod
    def is_flatonly() -> bool:
        return True

    def read(self, skip_empty: bool = True) -> Row:
        """Read single quad record."""
        try:
            row = next(self.iterator)
            self.pos += 1
            return row
        except (StopIteration, EOFError, ValueError):
            raise StopIteration from None
