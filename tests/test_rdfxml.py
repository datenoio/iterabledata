import os

import pytest

pytest.importorskip("lxml", reason="lxml is required for RDF/XML support")

from lxml import etree  # noqa: E402

from iterable import open_iterable  # noqa: E402
from iterable.datatypes import RDFXMLIterable  # noqa: E402


class TestRDFXML:
    def test_id(self):
        datatype_id = RDFXMLIterable.id()
        assert datatype_id == "rdfxml"

    def test_flatonly(self):
        flag = RDFXMLIterable.is_flatonly()
        assert not flag

    def test_openclose(self):
        """Test basic open/close"""
        test_file = "testdata/test_rdfxml.rdf"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write('<?xml version="1.0"?>\n')
            f.write('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
            f.write('  <rdf:Description rdf:about="http://example.com/subject">\n')
            f.write('    <rdf:type rdf:resource="http://example.com/Type"/>\n')
            f.write("  </rdf:Description>\n")
            f.write("</rdf:RDF>\n")

        iterable = RDFXMLIterable(test_file)
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_read_one(self):
        """Test reading single RDF/XML record"""
        test_file = "testdata/test_rdfxml_read.rdf"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write('<?xml version="1.0"?>\n')
            f.write('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
            f.write('  <rdf:Description rdf:about="http://example.com/subject">\n')
            f.write('    <rdf:type rdf:resource="http://example.com/Type"/>\n')
            f.write("  </rdf:Description>\n")
            f.write("</rdf:RDF>\n")

        iterable = RDFXMLIterable(test_file)
        record = iterable.read()
        assert isinstance(record, dict)
        assert "subject" in record or "predicate" in record
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_read_bulk(self):
        """Test reading bulk RDF/XML records"""
        test_file = "testdata/test_rdfxml_bulk.rdf"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write('<?xml version="1.0"?>\n')
            f.write('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
            f.write('  <rdf:Description rdf:about="http://example.com/subject1">\n')
            f.write('    <rdf:type rdf:resource="http://example.com/Type"/>\n')
            f.write("  </rdf:Description>\n")
            f.write('  <rdf:Description rdf:about="http://example.com/subject2">\n')
            f.write('    <rdf:type rdf:resource="http://example.com/Type"/>\n')
            f.write("  </rdf:Description>\n")
            f.write("</rdf:RDF>\n")

        iterable = RDFXMLIterable(test_file)
        chunk = iterable.read_bulk(2)
        assert isinstance(chunk, list)
        assert len(chunk) > 0
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_reset(self):
        """Test reset functionality"""
        test_file = "testdata/test_rdfxml_reset.rdf"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write('<?xml version="1.0"?>\n')
            f.write('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n')
            f.write('  <rdf:Description rdf:about="http://example.com/subject">\n')
            f.write('    <rdf:type rdf:resource="http://example.com/Type"/>\n')
            f.write("  </rdf:Description>\n")
            f.write("</rdf:RDF>\n")

        iterable = RDFXMLIterable(test_file)
        record1 = iterable.read()
        iterable.reset()
        record2 = iterable.read()
        assert record1 == record2
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)


RDF = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:d="http://example.org/">'
    '<rdf:Description rdf:about="http://example.org/a">{}</rdf:Description></rdf:RDF>'
)
NESTED = (
    "<d:t xml:lang='en'>x</d:t><d:n><rdf:Description><d:q>1</d:q></rdf:Description></d:n>"
    "<d:p rdf:parseType='Resource'><d:r>2</d:r></d:p><d:u rdf:resource='http://example.org/b'/><d:e/>"
)


def _read_rdf(tmp_path, text, **iterableargs):
    path = tmp_path / "data.rdf"
    path.write_text(text, encoding="utf-8")
    with open_iterable(str(path), iterableargs=iterableargs) as source:
        return list(source)


def _triples(record):
    """Predicate, type and object of each triple, without the names of blank nodes, which differ on each read."""
    return [
        (t["predicate"], t["object_type"], None if t["object_type"] == "bnode" else t["object"])
        for t in record["triples"]
    ]


@pytest.mark.parametrize("space", [None, "", "  ", "\t"])
def test_indentation_does_not_hide_nested_descriptions(tmp_path, space):
    root = etree.fromstring(RDF.format(NESTED))
    if space is not None:
        etree.indent(root, space=space)
    text = etree.tostring(root, encoding="unicode")
    assert ("<d:n>\n" in text) == (space is not None)
    inner, outer = _read_rdf(tmp_path, text)
    assert _triples(inner) == [("q", "literal", "1")]
    assert _triples(outer) == [
        ("t", "literal", "x"),
        ("n", "bnode", None),
        ("p", "bnode", None),
        ("u", "uri", "http://example.org/b"),
    ]
    assert outer["triples"][0]["object_language"] == "en"
    assert outer["triples"][1]["object"].startswith("_:bnode_")


@pytest.mark.parametrize(
    "element,triples",
    [
        ("<d:n/>", []),
        # White space without child elements is an empty literal.
        ("<d:n> </d:n>", [("n", "literal", "")]),
        ("<d:n>\n  </d:n>", [("n", "literal", "")]),
        # A triple has one object: the text, if there is one besides white space.
        ("<d:n>a<d:z>1</d:z></d:n>", [("n", "literal", "a")]),
        ("<d:n>\n  a\n  <d:z>1</d:z>\n  </d:n>", [("n", "literal", "a")]),
        ("<d:n>\n  <!-- x -->\n  <d:z>1</d:z></d:n>", [("n", "bnode", None)]),
    ],
)
def test_property_with_white_space_or_text(tmp_path, element, triples):
    (record,) = _read_rdf(tmp_path, RDF.format(element))
    assert _triples(record) == triples


def test_indentation_in_structure_mode(tmp_path):
    root = etree.fromstring(RDF.format(NESTED))
    plain = _read_rdf(tmp_path, etree.tostring(root, encoding="unicode"), parse_as_triples=False)
    etree.indent(root)
    assert _read_rdf(tmp_path, etree.tostring(root, encoding="unicode"), parse_as_triples=False) == plain


STRUCTURE = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="http://a/"'
    ' xmlns:dc="http://dc/"><dc:title xml:lang="en">A &amp; B</dc:title><dc:creator rdf:resource="http://c/"/>'
    '<dc:subject>x</dc:subject><dc:subject>y</dc:subject><dc:empty/><dc:place dc:k="1"><dc:name>P</dc:name></dc:place>'
    "</rdf:Description></rdf:RDF>"
)


def write_structure(path, *records):
    with open_iterable(str(path), mode="w", iterableargs={"parse_as_triples": False}) as dest:
        dest.write_bulk(list(records))
    return etree.fromstring(path.read_bytes())


@pytest.mark.parametrize("prefix_strip", [True, False])
def test_structure_mode_writes_what_it_reads(tmp_path, prefix_strip):
    source, target = tmp_path / "in.rdf", tmp_path / "out.rdf"
    source.write_text(STRUCTURE, encoding="utf-8")
    options = {"parse_as_triples": False, "prefix_strip": prefix_strip}
    with open_iterable(str(source), iterableargs=options) as rows:
        records = list(rows)
    assert len(records) == 1
    # Names with a prefix need its declaration.
    declarations = {} if prefix_strip else {"@xmlns:dc": "http://dc/"}
    write_structure(target, *({**record, **declarations} for record in records))
    with open_iterable(str(target), iterableargs=options) as rows:
        assert list(rows) == records


def test_attributes_of_rdf_get_their_namespace(tmp_path):
    root = write_structure(
        tmp_path / "out.rdf", {"@about": "http://a/", "title": {"@lang": "en", "@datatype": "http://t/", "@k": 1}}
    )
    rdf = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
    assert dict(root[0].attrib) == {f"{rdf}about": "http://a/"}
    assert dict(root[0][0].attrib) == {
        "{http://www.w3.org/XML/1998/namespace}lang": "en",
        f"{rdf}datatype": "http://t/",
        "k": "1",
    }


def test_structure_mode_writes_values(tmp_path):
    record = {"n": 5, "none": None, "items": [1, None, {"a": "b"}], "{http://dc/}title": "T", "@none": None}
    description = write_structure(tmp_path / "out.rdf", record)[0]
    assert dict(description.attrib) == {}
    assert [(child.tag, child.text, [c.text for c in child]) for child in description] == [
        ("n", "5", []),
        ("none", None, []),
        ("items", "1", []),
        ("items", None, []),
        ("items", None, ["b"]),
        ("{http://dc/}title", "T", []),
    ]


def test_attribute_keys_without_triples_in_the_default_mode(tmp_path):
    path = tmp_path / "out.rdf"
    with open_iterable(str(path), mode="w") as dest:
        dest.write({"@about": "http://a/", "name": "A"})
    with open_iterable(str(path)) as source:
        (row,) = source
    assert row["subject"] == "http://a/"
    assert [(t["predicate"], t["object"]) for t in row["triples"]] == [("name", "A")]
