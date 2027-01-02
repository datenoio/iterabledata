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
    """Predicate, type and object of each triple."""
    return [(t["predicate"], t["object_type"], t["object"]) for t in record["triples"]]


@pytest.mark.parametrize("space", [None, "", "  ", "\t"])
def test_indentation_does_not_hide_nested_descriptions(tmp_path, space):
    root = etree.fromstring(RDF.format(NESTED))
    if space is not None:
        etree.indent(root, space=space)
    text = etree.tostring(root, encoding="unicode")
    assert ("<d:n>\n" in text) == (space is not None)
    nested, resource, outer = _read_rdf(tmp_path, text)
    assert (nested["subject"], _triples(nested)) == ("_:bnode_1", [("q", "literal", "1")])
    assert (resource["subject"], _triples(resource)) == ("_:bnode_2", [("r", "literal", "2")])
    assert _triples(outer) == [
        ("t", "literal", "x"),
        ("n", "bnode", "_:bnode_1"),
        ("p", "bnode", "_:bnode_2"),
        ("u", "uri", "http://example.org/b"),
    ]
    assert outer["triples"][0]["object_language"] == "en"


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
        ("<d:n>\n  <!-- x -->\n  <d:z>1</d:z></d:n>", [("n", "bnode", "_:bnode_1")]),
    ],
)
def test_property_with_white_space_or_text(tmp_path, element, triples):
    (record,) = _read_rdf(tmp_path, RDF.format(element))
    assert _triples(record) == triples


def test_indentation_in_structure_mode(tmp_path):
    root = etree.fromstring(RDF.format(NESTED))
    plain = _read_rdf(tmp_path, etree.tostring(root, encoding="unicode"), parse_as_triples=False)
    # The property with rdf:parseType="Resource" is a part of the outer record only.
    assert len(plain) == 2
    etree.indent(root)
    assert _read_rdf(tmp_path, etree.tostring(root, encoding="unicode"), parse_as_triples=False) == plain


XML_LITERAL = "http://www.w3.org/1999/02/22-rdf-syntax-ns#XMLLiteral"


def _rdf(nodes):
    return (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:d="http://example.org/">'
        f"{nodes}</rdf:RDF>"
    )


def _subjects(records):
    return [(r["subject_type"], r["subject"]) for r in records]


def _write_and_read(tmp_path, records):
    """Write records; the text of the file and the records read from it."""
    path = tmp_path / "written.rdf"
    with open_iterable(str(path), mode="w") as dest:
        dest.write_bulk(records)
    with open_iterable(str(path)) as source:
        return path.read_text(encoding="utf-8"), list(source)


def test_blank_nodes_have_unique_names_that_stay_the_same(tmp_path):
    path = tmp_path / "data.rdf"
    nested = "<d:n><rdf:Description><d:r>x</d:r></rdf:Description></d:n>"
    path.write_text(_rdf(f"<rdf:Description><d:q>x</d:q>{nested}</rdf:Description>" * 1000), encoding="utf-8")
    with open_iterable(str(path)) as source:
        records = list(source)
        source.reset()
        assert list(source) == records
        # Also after a part of the file.
        source.reset()
        source.read_bulk(7)
        source.reset()
        assert list(source) == records
    with open_iterable(str(path)) as source:
        assert list(source) == records
    assert len({r["subject"] for r in records}) == len(records) == 2000


@pytest.mark.parametrize(
    "node,obj",
    [
        ('<rdf:Description rdf:about="http://x/b"><d:q>1</d:q></rdf:Description>', ("uri", "http://x/b")),
        ('<rdf:Description rdf:nodeID="b"><d:q>1</d:q></rdf:Description>', ("bnode", "_:b")),
        ("<rdf:Description><d:q>1</d:q></rdf:Description>", ("bnode", "_:bnode_1")),
        ("<rdf:Description/>", ("bnode", "_:bnode_1")),
    ],
)
def test_object_is_the_subject_of_the_nested_description(tmp_path, node, obj):
    inner, outer = _read_rdf(tmp_path, RDF.format(f"<d:n>{node}</d:n>"))
    assert _subjects([inner]) == [obj]
    assert _triples(outer) == [("n", *obj)]


def test_object_for_other_node_elements(tmp_path):
    """Only a description is a record by default, but the object has the name of the node in any case."""
    text = RDF.format('<d:n><d:P rdf:about="http://x/b"/></d:n><d:n><d:P><d:q>1</d:q></d:P></d:n>')
    expected = [("n", "uri", "http://x/b"), ("n", "bnode", "_:bnode_1")]
    (record,) = _read_rdf(tmp_path, text)
    assert _triples(record) == expected
    *persons, record = _read_rdf(tmp_path, text, tagname="P")
    assert _triples(record) == expected
    assert _subjects(persons) == [("uri", "http://x/b"), ("bnode", "_:bnode_1")]


def test_property_with_several_nested_descriptions(tmp_path):
    first, second, outer = _read_rdf(
        tmp_path, RDF.format('<d:n><rdf:Description rdf:about="http://x/b"/><rdf:Description/></d:n>')
    )
    assert [(t["object_type"], t["object"]) for t in outer["triples"]] == _subjects([first, second])


def test_node_id(tmp_path):
    first, second = _read_rdf(
        tmp_path,
        _rdf(
            '<rdf:Description rdf:nodeID="a"><d:n rdf:nodeID="b"/><d:n rdf:nodeID="a"/></rdf:Description>'
            '<rdf:Description rdf:nodeID="b"><d:n rdf:nodeID="a"/></rdf:Description>'
        ),
    )
    assert _subjects([first, second]) == [("bnode", "_:a"), ("bnode", "_:b")]
    assert _triples(first) == [("n", "bnode", "_:b"), ("n", "bnode", "_:a")]
    assert _triples(second) == [("n", "bnode", "_:a")]


def test_node_id_that_looks_like_the_name_of_another_node(tmp_path):
    node = '<rdf:Description rdf:nodeID="bnode_{0}"><d:n rdf:nodeID="bnode_{0}"/></rdf:Description>'
    nodes = ["<rdf:Description/>", node.format(1), node.format(3), "<rdf:Description/>", node.format(3)]
    records = _read_rdf(tmp_path, _rdf("".join(nodes)))
    subjects = [r["subject"] for r in records]
    assert subjects == ["_:bnode_1", "_:bnode_2", "_:bnode_3", "_:bnode_4", "_:bnode_3"]
    assert [[t["object"] for t in r["triples"]] for r in records] == [
        [],
        ["_:bnode_2"],
        ["_:bnode_3"],
        [],
        ["_:bnode_3"],
    ]


def test_blank_nodes_survive_a_write_and_a_read(tmp_path):
    records = _read_rdf(
        tmp_path,
        _rdf(
            "<rdf:Description><d:n><rdf:Description><d:q>1</d:q></rdf:Description></d:n>"
            '<d:p rdf:parseType="Resource"><d:r rdf:nodeID="x"/></d:p></rdf:Description>'
            '<rdf:Description rdf:nodeID="x"><d:n rdf:resource="http://x/b"/></rdf:Description>'
        ),
    )
    assert len(records) == 4
    text, written = _write_and_read(tmp_path, records)
    assert written == records
    # A name in rdf:nodeID cannot have a colon.
    assert 'nodeID="x"' in text and "_:" not in text


def test_node_id_of_files_written_by_older_versions(tmp_path):
    (record,) = _read_rdf(tmp_path, _rdf('<rdf:Description rdf:nodeID="_:bnode_7"><d:q>1</d:q></rdf:Description>'))
    assert record["subject"] == "_:bnode_7"


def test_written_records_without_subject_are_different_nodes(tmp_path):
    triples = [{"predicate": "q", "object": "1", "object_type": "literal"}]
    _, records = _write_and_read(tmp_path, [{"triples": triples}, {"triples": triples}])
    assert _subjects(records) == [("bnode", "_:bnode_1"), ("bnode", "_:bnode_2")]


@pytest.mark.parametrize("space", ["", "\n  "])
def test_parse_type_resource_is_a_record(tmp_path, space):
    element = (
        f'<d:p rdf:parseType="Resource">{space}<d:r>1</d:r>{space}'
        f'<d:s rdf:parseType="Resource">{space}</d:s>{space}</d:p>'
    )
    inner, middle, outer = _read_rdf(tmp_path, RDF.format(element))
    assert (inner["subject"], _triples(inner)) == ("_:bnode_1", [])
    assert middle["subject"] == "_:bnode_2"
    assert _triples(middle) == [("r", "literal", "1"), ("s", "bnode", "_:bnode_1")]
    assert _triples(outer) == [("p", "bnode", "_:bnode_2")]


@pytest.mark.parametrize(
    "content,value",
    [
        ("some <b>bold</b> text", "some <b>bold</b> text"),
        ("<b>bold</b> text", "<b>bold</b> text"),
        ("\n  <b>a</b>\n  <i>b</i>\n  ", "<b>a</b>\n  <i>b</i>"),
        ("a &amp; b &lt; c<br/>&nbsp;", "a &amp; b &lt; c<br/>&nbsp;"),
        ("a<!-- c --><?pi d?>b", "a<!-- c --><?pi d?>b"),
        ("AT & T <b>x & y</b>", "AT &amp; T <b>x &amp; y</b>"),
        # Only the namespaces that the content uses.
        ('<d:b d:k="1">x</d:b>', '<d:b xmlns:d="http://example.org/" d:k="1">x</d:b>'),
        (" ", ""),
    ],
)
def test_parse_type_literal_is_xml(tmp_path, content, value):
    (record,) = _read_rdf(tmp_path, RDF.format(f'<d:l rdf:parseType="Literal" xml:lang="en">{content}</d:l>'))
    assert record["triples"] == [
        {
            "predicate": "l",
            "predicate_type": "uri",
            "object": value,
            "object_type": "literal",
            "object_datatype": XML_LITERAL,
        }
    ]
    if value:
        assert _write_and_read(tmp_path, [record])[1] == [record]


def test_description_in_xml_literal_is_not_a_record(tmp_path):
    content = '<b><rdf:Description rdf:about="http://x/b"><d:p rdf:parseType="Resource"/></rdf:Description></b>'
    (record,) = _read_rdf(tmp_path, RDF.format(f'<d:l rdf:parseType="Literal">{content}</d:l>'))
    assert record["subject"] == "http://example.org/a"
    assert "<rdf:Description " in record["triples"][0]["object"]


def test_parse_type_collection(tmp_path):
    """The object is the list, which is not a record; its members are."""
    *members, outer = _read_rdf(
        tmp_path,
        RDF.format('<d:c rdf:parseType="Collection"><rdf:Description rdf:about="http://x/b"/><rdf:Description/></d:c>'),
    )
    assert _subjects(members) == [("uri", "http://x/b"), ("bnode", "_:bnode_1")]
    assert _triples(outer) == [("c", "bnode", "_:bnode_2")]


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


@pytest.mark.parametrize(
    "record,subject",
    [
        ({"subject": "http://example.org/alice"}, ("uri", "http://example.org/alice")),
        ({"subject": 'a & "b"', "subject_type": "uri"}, ("uri", 'a & "b"')),
        ({"subject": "http://a/", "@about": None}, ("uri", "http://a/")),
        ({"subject": 5}, ("uri", "5")),
        ({"subject": "_:b", "subject_type": "bnode"}, ("bnode", "_:b")),
        ({"subject": None, "subject_type": "uri"}, ("bnode", "_:bnode_1")),
    ],
)
def test_subject_without_triples_names_the_node(tmp_path, record, subject):
    _, records = _write_and_read(tmp_path, [{**record, "name": "Alice"}])
    assert _subjects(records) == [subject]
    assert _triples(records[0]) == [("name", "literal", "Alice")]


@pytest.mark.parametrize(
    "key,name",
    [
        ("@about", ("uri", "n")),
        ("@rdf:about", ("uri", "n")),
        ("@{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", ("uri", "n")),
        ("@nodeID", ("bnode", "_:n")),
    ],
)
def test_subject_is_a_property_of_a_node_with_a_name(tmp_path, key, name):
    _, records = _write_and_read(tmp_path, [{key: "n", "subject": "x"}])
    assert _subjects(records) == [name]
    assert _triples(records[0]) == [("subject", "literal", "x")]


def test_subject_with_several_values_is_a_property(tmp_path):
    _, records = _write_and_read(tmp_path, [{"subject": ["x", "y"]}, {"subject": {"#text": "z", "@lang": "en"}}])
    assert [_triples(r) for r in records] == [
        [("subject", "literal", "x"), ("subject", "literal", "y")],
        [("subject", "literal", "z")],
    ]
    assert records[1]["triples"][0]["object_language"] == "en"
