"""Tests for TriG, N3, TriX RDF formats (rdflib)."""

import gzip
import os
import tempfile

import pytest

try:
    from rdflib import ConjunctiveGraph, Graph  # noqa: F401

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False

from iterable.datatypes.n3 import N3Iterable
from iterable.datatypes.trig import TriGIterable
from iterable.datatypes.trix import TriXIterable
from iterable.datatypes.turtle import TurtleIterable
from iterable.helpers.detect import open_iterable

XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"


def triple(subject: str, obj: str) -> str:
    """Return a TriX triple; ``obj`` is the element of the object."""
    return f"<triple><uri>http://example.org/{subject}</uri><uri>http://example.org/p</uri>{obj}</triple>"


def trix(*graphs: str) -> str:
    """Return a TriX document with one ``<graph>`` element for each argument."""
    body = "".join(f"<graph>{graph}</graph>" for graph in graphs)
    return f'<TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/">{body}</TriX>'


@pytest.mark.skipif(not HAS_RDFLIB, reason="rdflib not installed")
class TestTriG:
    def test_trig_id(self):
        assert TriGIterable.id() == "trig"

    def test_trig_flatonly(self):
        assert TriGIterable.is_flatonly()

    def test_trig_read_quads(self):
        content = """@prefix ex: <http://example.org/> .
        { ex:a ex:p ex:b . }"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".trig", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = TriGIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
            r = rows[0]
            assert "subject" in r and "predicate" in r and "object" in r and "graph" in r
        finally:
            os.unlink(path)

    def test_trig_reads_all_graphs(self, tmp_path):
        path = tmp_path / "graphs.trig"
        path.write_text(
            "@prefix ex: <http://example.org/> . ex:a ex:p ex:o . { ex:b ex:p ex:o . }\n"
            "ex:g1 { ex:c ex:p ex:o . } GRAPH ex:g2 { ex:c ex:p ex:o . } _:g3 { ex:d ex:p ex:o . }",
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            rows = list(source)
        assert sorted(row["subject"] for row in rows) == [f"http://example.org/{s}" for s in "abccd"]

    def test_trig_open_iterable_detection(self):
        content = """@prefix ex: <http://example.org/> . { ex:a ex:p ex:b . }"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".trig", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            with open_iterable(path) as src:
                rows = list(src)
            assert len(rows) >= 1
        finally:
            os.unlink(path)


@pytest.mark.skipif(not HAS_RDFLIB, reason="rdflib not installed")
class TestN3:
    def test_n3_id(self):
        assert N3Iterable.id() == "n3"

    def test_n3_read_triples(self):
        content = """@prefix ex: <http://example.org/> .
        ex:a ex:p ex:b ."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".n3", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = N3Iterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
            r = rows[0]
            assert "subject" in r and "predicate" in r and "object" in r
        finally:
            os.unlink(path)

    def test_n3_open_iterable_detection(self):
        content = """@prefix ex: <http://example.org/> . ex:a ex:p ex:b ."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".n3", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            with open_iterable(path) as src:
                rows = list(src)
            assert len(rows) >= 1
        finally:
            os.unlink(path)


@pytest.mark.skipif(not HAS_RDFLIB, reason="rdflib not installed")
class TestTriX:
    def test_trix_id(self):
        assert TriXIterable.id() == "trix"

    def test_trix_read_triples(self):
        content = """<?xml version="1.0"?>
        <TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/">
        <graph><uri>http://example.org/g</uri>
        <triple><uri>http://example.org/a</uri><uri>http://example.org/p</uri><uri>http://example.org/b</uri></triple>
        </graph></TriX>"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".trix", delete=False, encoding="utf-8") as f:
            f.write(content)
            path = f.name
        try:
            it = TriXIterable(path, mode="r")
            rows = list(it)
            it.close()
            assert len(rows) >= 1
            r = rows[0]
            assert "subject" in r and "predicate" in r and "object" in r
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def test_trix_reads_all_graphs(self, tmp_path):
        """Triples of named, blank-node and unnamed graphs are all read."""
        path = tmp_path / "graphs.trix"
        path.write_text(
            trix(
                "<uri>http://example.org/g1</uri>" + triple("a", "<uri>http://example.org/b</uri>"),
                "<uri>http://example.org/g2</uri>"
                + triple("c", "<plainLiteral>text</plainLiteral>")
                + triple("d", '<plainLiteral xml:lang="en">hello</plainLiteral>'),
                "<id>g3</id>" + triple("e", "<id>node</id>"),
                triple("f", f'<typedLiteral datatype="{XSD_INTEGER}">5</typedLiteral>'),
                triple("h", "<uri>http://example.org/i</uri>"),
            ),
            encoding="utf-8",
        )
        expected = [
            ("a", "http://example.org/b"),
            ("c", "text"),
            ("d", "hello"),
            ("e", "_:node"),
            ("f", "5"),
            ("h", "http://example.org/i"),
        ]
        with open_iterable(str(path)) as source:
            rows = list(source)
            source.reset()
            rows_after_reset = list(source)
        assert sorted(rows, key=lambda row: row["subject"]) == [
            {"subject": f"http://example.org/{s}", "predicate": "http://example.org/p", "object": o}
            for s, o in expected
        ]
        assert len(rows_after_reset) == len(expected)

    def test_trix_triple_in_two_graphs(self, tmp_path):
        """A triple is read once for each graph that has it."""
        same = triple("a", "<uri>http://example.org/b</uri>")
        path = tmp_path / "same.trix"
        path.write_text(
            trix("<uri>http://example.org/g1</uri>" + same + same, "<uri>http://example.org/g2</uri>" + same),
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            rows = list(source)
        assert [row["subject"] for row in rows] == ["http://example.org/a"] * 2

    def test_trix_without_triples(self, tmp_path):
        path = tmp_path / "empty.trix"
        path.write_text(trix("<uri>http://example.org/g1</uri>"), encoding="utf-8")
        with open_iterable(str(path)) as source:
            assert list(source) == []

    def test_trix_reads_all_graphs_from_gzip(self, tmp_path):
        path = tmp_path / "graphs.trix.gz"
        content = trix(
            "<uri>http://example.org/g1</uri>" + triple("a", "<plainLiteral>1</plainLiteral>"),
            triple("b", "<plainLiteral>2</plainLiteral>"),
        )
        path.write_bytes(gzip.compress(content.encode("utf-8")))
        with open_iterable(str(path)) as source:
            assert sorted(row["object"] for row in source) == ["1", "2"]


LINKED_BLANK_NODES = '@prefix ex: <http://example.org/> . ex:a ex:p _:node . _:node ex:p "_" .'


@pytest.mark.skipif(not HAS_RDFLIB, reason="rdflib not installed")
@pytest.mark.parametrize(
    ("extension", "content"),
    [
        ("n3", LINKED_BLANK_NODES),
        ("trig", LINKED_BLANK_NODES),
        (
            "trix",
            trix(
                triple("a", "<id>node</id>")
                + "<triple><id>node</id><uri>http://example.org/p</uri><plainLiteral>_</plainLiteral></triple>"
            ),
        ),
    ],
    ids=["n3", "trig", "trix"],
)
def test_blank_node_names_have_prefix(tmp_path, extension, content):
    """Blank nodes start with ``_:``, have one name in all records, and differ from URIs and text."""
    path = tmp_path / f"blank.{extension}"
    path.write_text(content, encoding="utf-8")
    with open_iterable(str(path)) as source:
        rows = {row["subject"]: row["object"] for row in source}
    blank_node = rows.pop("http://example.org/a")
    assert blank_node.startswith("_:") and len(blank_node) > 2
    assert rows == {blank_node: "_"}


@pytest.mark.skipif(HAS_RDFLIB, reason="only run when rdflib is not installed")
def test_trig_import_error_without_rdflib():
    """Without rdflib, TriGIterable raises ImportError with install hint."""
    with tempfile.NamedTemporaryFile(suffix=".trig", delete=False) as f:
        path = f.name
    try:
        TriGIterable(path, mode="r")
    except ImportError as e:
        assert "iterabledata[rdf]" in str(e) or "rdflib" in str(e).lower()
    finally:
        os.unlink(path)


TRIPLES = "@prefix ex: <http://example.org/> .\nex:a ex:p ex:b .\nex:c ex:p ex:d .\n"
QUADS = "@prefix ex: <http://example.org/> .\nex:g { ex:a ex:p ex:b . ex:c ex:p ex:d . }\n"
TRIX = (
    '<TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/"><graph><triple><uri>http://example.org/a</uri>'
    "<uri>http://example.org/p</uri><uri>http://example.org/b</uri></triple></graph></TriX>"
)


@pytest.mark.skipif(not HAS_RDFLIB, reason="rdflib not installed")
@pytest.mark.parametrize(
    ("iterable_class", "content"),
    [(N3Iterable, TRIPLES), (TurtleIterable, TRIPLES), (TriGIterable, QUADS), (TriXIterable, TRIX)],
)
def test_truncated_rdf_raises_on_open(tmp_path, iterable_class, content):
    """rdflib parses the whole file on open, so a parse error cannot end the data early."""
    path = tmp_path / "cut.rdf"
    path.write_text(content[:-8], encoding="utf-8")
    with pytest.raises(Exception) as excinfo:  # noqa: B017 - rdflib has no common error class
        iterable_class(str(path))
    assert not isinstance(excinfo.value, (ImportError, OSError))
