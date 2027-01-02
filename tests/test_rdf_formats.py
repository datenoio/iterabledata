"""Tests for TriG, N3, TriX RDF formats (rdflib)."""

import os
import re
import tempfile

import pytest

try:
    import rdflib  # noqa: F401

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False

from iterable.datatypes.n3 import N3Iterable
from iterable.datatypes.trig import TriGIterable
from iterable.datatypes.trix import TriXIterable
from iterable.helpers.detect import open_iterable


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

    def test_trig_graph_names(self, tmp_path):
        """``graph`` is the name of the graph, and None for the default graph, as in N-Quads."""
        path = tmp_path / "graphs.trig"
        path.write_text(
            """@prefix ex: <http://example.org/> .
            ex:a ex:p ex:o . { ex:b ex:p ex:o . }
            ex:g1 { ex:c ex:p ex:o . }
            GRAPH ex:g2 { ex:c ex:p ex:o . }
            ex:g1 { ex:d ex:p ex:o . }
            ex:empty { }""",
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            rows = list(source)
            source.reset()
            rows_after_reset = list(source)
        expected = [
            ("a", None),
            ("b", None),
            ("c", "http://example.org/g1"),
            ("c", "http://example.org/g2"),
            ("d", "http://example.org/g1"),
        ]
        for result in (rows, rows_after_reset):
            assert sorted(result, key=lambda row: (row["subject"], row["graph"] or "")) == [
                {
                    "subject": f"http://example.org/{subject}",
                    "predicate": "http://example.org/p",
                    "object": "http://example.org/o",
                    "graph": graph,
                }
                for subject, graph in expected
            ]

    def test_trig_blank_node_graph_names(self, tmp_path):
        """The name of a blank-node graph starts with ``_:`` and is the same as that node has in other terms."""
        path = tmp_path / "blank.trig"
        path.write_text(
            """@prefix ex: <http://example.org/> .
            _:g1 { ex:a ex:p ex:o . } _:g2 { ex:b ex:p ex:o . } [] { ex:c ex:p ex:o . }
            _:g1 ex:name "first" . _:g2 ex:name "second" . ex:d ex:source _:g1 .""",
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            rows = list(source)
        names = {row["object"]: row["subject"] for row in rows if row["graph"] is None}
        objects = {row["subject"]: row["object"] for row in rows if row["graph"] is None}
        graphs = {row["subject"]: row["graph"] for row in rows if row["graph"] is not None}
        assert graphs["http://example.org/a"] == names["first"] == objects["http://example.org/d"]
        assert graphs["http://example.org/b"] == names["second"]
        assert len(rows) == 6
        assert len(set(graphs.values())) == 3
        assert all(re.fullmatch(r"_:\w+", graph) for graph in graphs.values())

    def test_trig_default_graph_agrees_with_nquads(self, tmp_path):
        statement = "<http://example.org/a> <http://example.org/p> <http://example.org/o>"
        graphs = {}
        for name, content in {
            "data.trig": f"{statement} . <http://example.org/g> {{ {statement} }}",
            "data.nq": f"{statement} .\n{statement} <http://example.org/g> .\n",
        }.items():
            path = tmp_path / name
            path.write_text(content, encoding="utf-8")
            with open_iterable(str(path)) as source:
                graphs[name] = {row.get("graph") for row in source}
        assert graphs["data.trig"] == graphs["data.nq"] == {None, "http://example.org/g"}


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

    def test_n3_formulas(self, tmp_path):
        """A formula is given as N3 text, and its statements are not records."""
        path = tmp_path / "rules.n3"
        path.write_text(
            """@prefix ex: <http://example.org/> .
            { ?x ex:knows ?y } => { ?y ex:knows ?x . ?x ex:age 5 } .
            ex:a ex:says { ex:b ex:says { ex:c ex:name "C"@en } } .
            ex:b ex:says {} .
            ex:c ex:says { <http://example.org/with space> ex:p ex:o } .""",
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            rows = list(source)
            source.reset()
            rows_after_reset = list(source)
        ex = "http://example.org/"
        expected = [
            (ex + "a", ex + "says", f'{{ <{ex}b> <{ex}says> {{ <{ex}c> <{ex}name> "C"@en }} }}'),
            (ex + "b", ex + "says", "{}"),
            (ex + "c", ex + "says", f"{{ <{ex}with space> <{ex}p> <{ex}o> }}"),
            (
                f"{{ ?x <{ex}knows> ?y }}",
                "http://www.w3.org/2000/10/swap/log#implies",
                f'{{ ?x <{ex}age> "5"^^<http://www.w3.org/2001/XMLSchema#integer> . ?y <{ex}knows> ?x }}',
            ),
        ]
        for result in (rows, rows_after_reset):
            assert sorted((row["subject"], row["predicate"], row["object"]) for row in result) == expected

    def test_n3_blank_node_names(self, tmp_path):
        """Names of blank nodes start with one ``_:``, in a formula and outside it."""
        path = tmp_path / "blank.n3"
        path.write_text(
            """@prefix ex: <http://example.org/> .
            _:a ex:says { _:b ex:p ex:o } .""",
            encoding="utf-8",
        )
        with open_iterable(str(path)) as source:
            (row,) = source
        assert re.fullmatch(r"_:\w+", row["subject"])
        assert re.fullmatch(r"\{ _:\w+ <http://example.org/p> <http://example.org/o> \}", row["object"])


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
