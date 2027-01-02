"""Tests for GraphML, GEXF, DOT formats (NetworkX)."""

import os
import tempfile
from xml.etree.ElementTree import ParseError

import pytest

try:
    import networkx as nx

    HAS_NETWORKX = True
except ImportError:
    HAS_NETWORKX = False

from iterable.datatypes.dot import DOTIterable
from iterable.datatypes.gexf import GEXFIterable
from iterable.datatypes.graphml import GraphMLIterable
from iterable.helpers.detect import open_iterable


@pytest.mark.skipif(not HAS_NETWORKX, reason="networkx not installed")
class TestGraphML:
    def test_graphml_id(self):
        assert GraphMLIterable.id() == "graphml"

    def test_graphml_read(self):
        G = nx.path_graph(2)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".graphml", delete=False, encoding="utf-8") as f:
            path = f.name
        try:
            nx.write_graphml(G, path)
            it = GraphMLIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
            types = {r.get("_type") for r in rows}
            assert "node" in types or "edge" in types
        finally:
            os.unlink(path)

    def test_graphml_open_iterable_detection(self):
        G = nx.path_graph(2)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".graphml", delete=False, encoding="utf-8") as f:
            path = f.name
        try:
            nx.write_graphml(G, path)
            with open_iterable(path) as src:
                rows = list(src)
            assert len(rows) >= 1
        finally:
            os.unlink(path)


@pytest.mark.skipif(not HAS_NETWORKX, reason="networkx not installed")
class TestGEXF:
    def test_gexf_id(self):
        assert GEXFIterable.id() == "gexf"

    def test_gexf_read(self):
        G = nx.path_graph(2)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".gexf", delete=False, encoding="utf-8") as f:
            path = f.name
        try:
            nx.write_gexf(G, path)
            it = GEXFIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
        finally:
            os.unlink(path)

    def test_gexf_open_iterable_detection(self):
        G = nx.path_graph(2)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".gexf", delete=False, encoding="utf-8") as f:
            path = f.name
        try:
            nx.write_gexf(G, path)
            with open_iterable(path) as src:
                rows = list(src)
            assert len(rows) >= 1
        finally:
            os.unlink(path)


@pytest.mark.skipif(not HAS_NETWORKX, reason="networkx not installed")
class TestDOT:
    def test_dot_id(self):
        assert DOTIterable.id() == "dot"

    def test_dot_read(self):
        G = nx.path_graph(2)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".dot", delete=False, encoding="utf-8") as f:
            path = f.name
        try:
            nx.nx_pydot.write_dot(G, path)
            it = DOTIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
        except (ImportError, AttributeError):
            pytest.skip("pydot or graphviz not available for read_dot")
        finally:
            if os.path.exists(path):
                os.unlink(path)


@pytest.mark.skipif(HAS_NETWORKX, reason="only run when networkx is not installed")
def test_graphml_import_error_without_networkx():
    """Without networkx, GraphMLIterable raises ImportError with install hint."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".graphml", delete=False) as f:
        path = f.name
    try:
        with pytest.raises(ImportError) as exc_info:
            GraphMLIterable(path, mode="r")
        assert "iterabledata[graph]" in str(exc_info.value) or "networkx" in str(exc_info.value).lower()
    finally:
        os.unlink(path)


@pytest.mark.skipif(not HAS_NETWORKX, reason="networkx not installed")
@pytest.mark.parametrize(
    ("iterable_class", "writer", "error"),
    [(GraphMLIterable, "write_graphml", ParseError), (GEXFIterable, "write_gexf", ParseError)],
)
def test_truncated_xml_graph_raises_on_open(tmp_path, iterable_class, writer, error):
    """NetworkX parses the whole file on open, so a parse error cannot end the data early."""
    path = tmp_path / "graph.xml"
    getattr(nx, writer)(nx.path_graph(4), path)
    path.write_bytes(path.read_bytes()[:-20])
    with pytest.raises(error):
        iterable_class(str(path))


@pytest.mark.skipif(not HAS_NETWORKX, reason="networkx not installed")
def test_truncated_dot_raises_on_open(tmp_path):
    """pydot prints the parse error and returns nothing, which NetworkX does not expect."""
    pytest.importorskip("pydot")
    path = tmp_path / "graph.dot"
    path.write_text("graph G {\n  a -- b;\n  b -- c;\n")
    with pytest.raises(TypeError):
        DOTIterable(str(path))
