import os
import tempfile

import pytest

from iterable import open_iterable
from iterable.datatypes.turtle import TurtleIterable

try:
    from rdflib import BNode, Graph, Literal, URIRef

    HAS_RDFLIB = True
except ImportError:
    HAS_RDFLIB = False


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
def test_turtle_read_write():
    """Test Turtle read and write"""
    turtle_content = """@prefix ex: <http://example.org/> .
    
ex:alice ex:name "Alice" ;
         ex:age 30 .
ex:bob ex:name "Bob" ;
       ex:age 25 ."""

    with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".ttl", encoding="utf-8") as tmp:
        tmp_path = tmp.name
        tmp.write(turtle_content)

    try:
        # Read data
        reader = TurtleIterable(tmp_path, mode="r")
        results = []
        for record in reader:
            results.append(record)
        reader.close()

        assert len(results) > 0

        # Write data
        with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".ttl", encoding="utf-8") as tmp2:
            tmp2_path = tmp2.name

        writer = TurtleIterable(tmp2_path, mode="w")
        writer.write({"subject": "http://example.org/charlie", "name": "Charlie", "age": "35"})
        writer.close()

        # Verify written data
        with open(tmp2_path, encoding="utf-8") as f:
            content = f.read()
            assert "charlie" in content.lower()

        if os.path.exists(tmp2_path):
            os.unlink(tmp2_path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
def test_turtle_id():
    """Test Turtle ID"""
    assert TurtleIterable.id() == "turtle"


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
def test_turtle_flatonly():
    """Test Turtle is not flat only"""
    assert not TurtleIterable.is_flatonly()


def _read(path, content=None, **iterableargs):
    """Records of a file by their subject, after writing the content to it"""
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with open_iterable(str(path), iterableargs=iterableargs) as source:
        records = list(source)
    by_subject = {record["subject"]: record for record in records}
    assert len(by_subject) == len(records)
    return by_subject


def _write(path, records):
    with open_iterable(str(path), mode="w") as dest:
        dest.write_bulk(list(records))


def _sorted_values(record):
    """Record with sorted lists: the order of values is not a part of RDF, and the writer does not keep it"""
    return {key: sorted(value) if isinstance(value, list) else value for key, value in record.items()}


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
class TestTurtleRepeatedPredicates:
    PREFIXES = "@prefix e: <http://e/> . @prefix o: <http://o/ns#> .\n"

    def test_uris_and_literals(self, tmp_path):
        content = self.PREFIXES + "e:a e:p e:b, e:c ; e:q 1, 2 ."
        assert _read(tmp_path / "a.ttl", content) == {
            "http://e/a": {"subject": "http://e/a", "p": ["http://e/b", "http://e/c"], "q": ["1", "2"]}
        }

    def test_order_of_the_file(self, tmp_path):
        values = [str(i * 7 % 20) for i in range(20)]
        content = self.PREFIXES + "".join(f'e:a e:p "{value}" . e:b{value} e:p "x" .\n' for value in values)
        assert _read(tmp_path / "a.ttl", content)["http://e/a"]["p"] == values

    def test_single_values_are_strings(self, tmp_path):
        content = self.PREFIXES + 'e:a a e:T ; e:p e:b ; o:q "x" . e:b e:p "y", "z" .'
        records = _read(tmp_path / "a.ttl", content)
        assert records["http://e/a"] == {"subject": "http://e/a", "type": "http://e/T", "p": "http://e/b", "q": "x"}
        assert records["http://e/b"] == {"subject": "http://e/b", "p": ["y", "z"]}

    def test_values_with_the_same_text_are_one_value(self, tmp_path):
        content = self.PREFIXES + 'e:a e:p "x"@en, "x"@de, "x" ; e:q "x"@en, "y"@de, "x"@de .'
        assert _read(tmp_path / "a.ttl", content)["http://e/a"] == {
            "subject": "http://e/a",
            "p": "x",
            "q": ["x", "y"],
        }

    def test_blank_nodes(self, tmp_path):
        content = self.PREFIXES + 'e:a e:knows [ e:name "B", "Bob" ], [ e:name "C" ] .'
        records = _read(tmp_path / "a.ttl", content)
        names = records.pop("http://e/a")["knows"]
        assert all(name.startswith("_:") for name in names)
        assert list(records[name]["name"] for name in names) == [["B", "Bob"], "C"]
        assert len(records) == 2

    def test_same_local_name_in_two_namespaces(self, tmp_path):
        content = self.PREFIXES + 'e:a e:name "A", "B" ; o:name "C" ; e:x "D" . e:b o:name "E" .'
        records = _read(tmp_path / "a.ttl", content)
        assert records["http://e/a"] == {
            "subject": "http://e/a",
            "http://e/name": ["A", "B"],
            "http://o/ns#name": "C",
            "x": "D",
        }
        # A subject with only one of them has the local name, as before.
        assert records["http://e/b"] == {"subject": "http://e/b", "name": "E"}

    def test_predicate_named_subject(self, tmp_path):
        content = self.PREFIXES + 'e:a e:subject "topic" ; e:title "T" .'
        assert _read(tmp_path / "a.ttl", content) == {
            "http://e/a": {"subject": "http://e/a", "http://e/subject": "topic", "title": "T"}
        }


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
class TestTurtleFilters:
    CONTENT = """@prefix e: <http://e/> . @prefix o: <http://o/> .
    e:a e:p e:b, e:c ; e:q 1 ; o:p 2 .
    e:b e:q 3 ."""

    def test_subject(self, tmp_path):
        records = _read(tmp_path / "a.ttl", self.CONTENT, subject="http://e/b")
        assert records == {"http://e/b": {"subject": "http://e/b", "q": "3"}}

    def test_predicate(self, tmp_path):
        path = tmp_path / "a.ttl"
        assert _read(path, self.CONTENT, predicate="http://e/p") == {
            "http://e/a": {"subject": "http://e/a", "p": ["http://e/b", "http://e/c"]}
        }
        assert _read(path, predicate="http://e/q") == {
            "http://e/a": {"subject": "http://e/a", "q": "1"},
            "http://e/b": {"subject": "http://e/b", "q": "3"},
        }

    def test_subject_and_predicate(self, tmp_path):
        path = tmp_path / "a.ttl"
        records = _read(path, self.CONTENT, subject="http://e/a", predicate="http://e/q")
        assert records == {"http://e/a": {"subject": "http://e/a", "q": "1"}}
        assert _read(path, subject="http://e/b", predicate="http://e/p") == {}

    def test_no_match(self, tmp_path):
        path = tmp_path / "a.ttl"
        assert _read(path, self.CONTENT, subject="http://e/none") == {}
        assert _read(path, predicate="http://e/none") == {}

    def test_filter_after_reset(self, tmp_path):
        path = tmp_path / "a.ttl"
        path.write_text(self.CONTENT, encoding="utf-8")
        with open_iterable(str(path), iterableargs={"subject": "http://e/b"}) as source:
            first = list(source)
            source.reset()
            assert list(source) == first == [{"subject": "http://e/b", "q": "3"}]


@pytest.mark.skipif(not HAS_RDFLIB, reason="RDFLib library not available")
class TestTurtleWrite:
    def _graph(self, path):
        return Graph().parse(str(path), format="turtle")

    def test_list_is_one_triple_for_each_value(self, tmp_path):
        path = tmp_path / "a.ttl"
        _write(path, [{"subject": "http://e/a", "http://e/p": ["http://e/b", "x", 1], "http://e/q": ("y",)}])
        triples = {(str(s), str(p), o) for s, p, o in self._graph(path)}
        assert triples == {
            ("http://e/a", "http://e/p", URIRef("http://e/b")),
            ("http://e/a", "http://e/p", Literal("x")),
            ("http://e/a", "http://e/p", Literal(1)),
            ("http://e/a", "http://e/q", Literal("y")),
        }

    def test_empty_list_writes_nothing(self, tmp_path):
        path = tmp_path / "a.ttl"
        _write(path, [{"subject": "http://e/a", "http://e/p": [], "http://e/q": "x"}])
        assert _read(path) == {"http://e/a": {"subject": "http://e/a", "q": "x"}}

    def test_blank_nodes(self, tmp_path):
        path = tmp_path / "a.ttl"
        _write(
            path,
            [
                {"subject": "http://e/a", "http://e/knows": ["_:b", "_:c"]},
                {"subject": "_:b", "http://e/name": "B", "http://e/knows": "_:c"},
                {"subject": "_:c", "http://e/name": "C", "http://e/note": "_: is not a blank node"},
            ],
        )
        graph = self._graph(path)
        nodes = {str(graph.value(node, URIRef("http://e/name"))): node for node in graph.objects(URIRef("http://e/a"))}
        assert set(nodes) == {"B", "C"}
        assert all(isinstance(node, BNode) for node in nodes.values())
        assert graph.value(nodes["B"], URIRef("http://e/knows")) == nodes["C"]
        assert graph.value(nodes["C"], URIRef("http://e/note")) == Literal("_: is not a blank node")

    @pytest.mark.parametrize(
        "text", ["http://e/b is a site", "https://e/<id>", "http://e/b\nhttp://e/c", "http://e/b\n"]
    )
    def test_text_that_starts_like_a_uri(self, tmp_path, text):
        """Such a text was written as a URI, which is not valid, so the whole file was lost"""
        path = tmp_path / "a.ttl"
        _write(path, [{"subject": "http://e/a", "http://e/p": text}])
        assert list(self._graph(path).objects()) == [Literal(text)]

    def test_read_write_read(self, tmp_path):
        records = _read(
            tmp_path / "in.ttl",
            """@prefix e: <http://e/> . @prefix o: <http://o/> .
            e:a a e:T ; e:p e:b, e:c, <urn:x:y>, "text", "http://e/b is a site" ; e:q 1, 2 ;
                e:name "A" ; o:name "B", "C" ; e:subject "topic", "other" .
            e:b e:p "http://e/a", "line 1\\nline \\"2\\"", "текст" .""",
        )
        path = tmp_path / "out.ttl"
        _write(path, records.values())
        result = _read(path)
        assert {key: _sorted_values(record) for key, record in result.items()} == {
            key: _sorted_values(record) for key, record in records.items()
        }
        assert len(records["http://e/a"]["p"]) == 5
        assert len(records["http://e/b"]["p"]) == 3

    def test_read_write_read_blank_nodes(self, tmp_path):
        """Blank nodes get other names, but the links between the records stay"""
        content = '@prefix e: <http://e/> . e:a e:knows _:x, [ e:name "C" ] . _:x e:name "B", "Bob" ; e:knows _:x .'
        for path in (tmp_path / "in.ttl", tmp_path / "out.ttl"):
            records = _read(path, content)
            content = None
            known = [records[name] for name in records["http://e/a"]["knows"]]
            known.sort(key=lambda record: str(record["name"]))
            assert [_sorted_values(record).get("name") for record in known] == ["C", ["B", "Bob"]]
            assert known[1]["knows"] == known[1]["subject"]
            assert len(records) == 3
            _write(tmp_path / "out.ttl", records.values())
