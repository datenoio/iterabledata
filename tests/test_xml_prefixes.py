"""Option ``prefix_strip`` of the XML, ZIP XML and RDF/XML readers.

``prefix_strip=False`` keeps the names of elements and attributes as they are written in the
document, ``prefix:name``, at every level.
"""

from __future__ import annotations

import io
import zipfile

import pytest

pytest.importorskip("lxml")

from lxml import etree

from iterable import open_iterable
from iterable.convert import convert
from iterable.datatypes.rdfxml import RDFXMLIterable
from iterable.datatypes.xml import XMLIterable, etree_to_dict
from iterable.datatypes.zipxml import ZIPXMLSource

DOCUMENT = b"""<r xmlns:d="http://d/" xmlns:o="http://o/">
<d:i d:k="1" p="2" xml:lang="en"><d:n>1</d:n><o:n o:a="x">2</o:n><g><d:h o:b="y">3<o:z/></d:h></g></d:i>
<i><d:n>4</d:n><d:n>5</d:n></i>
</r>"""

KEPT = [
    {
        "d:n": "1",
        "o:n": {"@o:a": "x", "#text": "2"},
        "g": {"d:h": {"o:z": None, "@o:b": "y", "#text": "3"}},
        "@d:k": "1",
        "@p": "2",
        "@xml:lang": "en",
    },
    {"d:n": ["4", "5"]},
]

STRIPPED = [
    {
        "n": ["1", {"@a": "x", "#text": "2"}],
        "g": {"h": {"z": None, "@b": "y", "#text": "3"}},
        "@k": "1",
        "@p": "2",
        "@lang": "en",
    },
    {"n": ["4", "5"]},
]

RDF = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dc="http://dc/">
<rdf:Description rdf:about="http://a/">
<dc:title xml:lang="en">T</dc:title><dc:creator><dc:name rdf:datatype="http://t/">N</dc:name></dc:creator>
</rdf:Description>
</rdf:RDF>"""

RDF_KEPT = {
    "dc:title": {"@xml:lang": "en", "#text": "T"},
    "dc:creator": {"dc:name": {"@rdf:datatype": "http://t/", "#text": "N"}},
    "@rdf:about": "http://a/",
}

RDF_STRIPPED = {
    "title": {"@lang": "en", "#text": "T"},
    "creator": {"name": {"@datatype": "http://t/", "#text": "N"}},
    "@about": "http://a/",
}


def read_xml(document: bytes, **kwargs) -> list:
    return list(XMLIterable(stream=io.BytesIO(document), tagname="i", **kwargs))


def record(content: str, namespaces: str = "") -> bytes:
    return f"<r {namespaces}><i>{content}</i></r>".encode()


@pytest.fixture
def zip_path(tmp_path):
    path = tmp_path / "data.zipxml"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a.xml", DOCUMENT)
        archive.writestr("b.xml", DOCUMENT)
    return str(path)


class TestXML:
    def test_prefixes_are_kept_at_every_level(self):
        assert read_xml(DOCUMENT, prefix_strip=False) == KEPT

    def test_prefixes_are_stripped_by_default(self):
        assert read_xml(DOCUMENT) == STRIPPED
        assert read_xml(DOCUMENT, prefix_strip=True) == STRIPPED

    @pytest.mark.parametrize(("prefix_strip", "expected"), [(False, KEPT), (True, STRIPPED)])
    def test_open_iterable(self, tmp_path, prefix_strip, expected):
        path = tmp_path / "data.xml"
        path.write_bytes(DOCUMENT)
        with open_iterable(str(path), iterableargs={"tagname": "i", "prefix_strip": prefix_strip}) as source:
            assert list(source) == expected
            source.reset()
            assert list(source) == expected

    def test_open_iterable_strips_by_default(self, tmp_path):
        path = tmp_path / "data.xml"
        path.write_bytes(DOCUMENT)
        with open_iterable(str(path), iterableargs={"tagname": "i"}) as source:
            assert list(source) == STRIPPED

    @pytest.mark.parametrize("content", ["text", "", "<a/>"])
    def test_record_element_in_a_namespace(self, content):
        document = f'<r xmlns:d="http://d/"><d:i>{content}</d:i></r>'.encode()
        assert read_xml(document, prefix_strip=False) == read_xml(document)

    def test_default_namespace_has_no_prefix(self):
        document = record("<n k='1'>2</n>", "xmlns='http://d/'")
        assert read_xml(document, prefix_strip=False) == [{"n": {"@k": "1", "#text": "2"}}]

    def test_two_prefixes_for_one_namespace(self):
        document = record("<a:n b:k='1' a:m='2'/><b:n/>", "xmlns:a='http://d/' xmlns:b='http://d/'")
        assert read_xml(document, prefix_strip=False) == [{"a:n": {"@b:k": "1", "@a:m": "2"}, "b:n": None}]

    def test_prefix_declared_again_inside_a_record(self):
        document = record("<a:n a:k='1'><a:m xmlns:a='http://e/' a:k='2'/></a:n>", "xmlns:a='http://d/'")
        assert read_xml(document, prefix_strip=False) == [{"a:n": {"a:m": {"@a:k": "2"}, "@a:k": "1"}}]

    def test_undeclared_prefix(self):
        document = record("<u:n u:k='1'>2</u:n>")
        expected = [{"u:n": {"@u:k": "1", "#text": "2"}}]
        assert read_xml(document, prefix_strip=False) == expected
        assert read_xml(document) == expected

    def test_comments_and_entities(self):
        document = record("<!-- c --><d:n d:k='1'>a<!-- c -->b&nbsp;c</d:n>", "xmlns:d='http://d/'")
        assert read_xml(document, prefix_strip=False) == [{"d:n": {"@d:k": "1", "#text": "ab&nbsp;c"}}]

    def test_keys_are_plain_strings(self):
        row = read_xml(DOCUMENT, prefix_strip=False)[0]
        assert {type(key) for key in row} == {str}

    def test_etree_to_dict_strips_by_default(self):
        elem = etree.fromstring(DOCUMENT)[1]
        assert etree_to_dict(elem) == {"i": STRIPPED[1]}
        assert etree_to_dict(elem, prefix_strip=False) == {"i": KEPT[1]}


class TestWriting:
    def test_names_survive_conversion(self, tmp_path):
        source, target = tmp_path / "in.xml", tmp_path / "out.xml"
        source.write_bytes(DOCUMENT)
        convert(
            str(source),
            str(target),
            iterableargs={"tagname": "i", "prefix_strip": False},
            toiterableargs={"tagname": "i"},
        )
        assert read_xml(target.read_bytes(), prefix_strip=False) == KEPT

    def test_declared_namespaces_give_a_valid_document(self, tmp_path):
        target = tmp_path / "out.xml"
        declarations = {"@xmlns:d": "http://d/", "@xmlns:o": "http://o/"}
        with open_iterable(str(target), mode="w", iterableargs={"tagname": "i"}) as dest:
            dest.write_bulk([{**row, **declarations} for row in KEPT])
        root = etree.fromstring(target.read_bytes())
        assert [child.tag for child in root[0]] == ["{http://d/}n", "{http://o/}n", "g"]
        assert read_xml(target.read_bytes(), prefix_strip=False) == KEPT


class TestZIPXML:
    @pytest.mark.parametrize(("prefix_strip", "expected"), [(False, KEPT), (True, STRIPPED)])
    def test_constructor(self, zip_path, prefix_strip, expected):
        with ZIPXMLSource(zip_path, tagname="i", prefix_strip=prefix_strip) as source:
            assert list(source) == expected * 2

    @pytest.mark.parametrize(("prefix_strip", "expected"), [(False, KEPT), (True, STRIPPED)])
    def test_open_iterable(self, zip_path, prefix_strip, expected):
        with open_iterable(zip_path, iterableargs={"tagname": "i", "prefix_strip": prefix_strip}) as source:
            assert list(source) == expected * 2

    def test_prefixes_are_stripped_by_default(self, zip_path):
        with ZIPXMLSource(zip_path, tagname="i") as source:
            assert list(source) == STRIPPED * 2


class TestRDFXML:
    @pytest.mark.parametrize(("prefix_strip", "expected"), [(False, RDF_KEPT), (True, RDF_STRIPPED)])
    def test_constructor(self, prefix_strip, expected):
        source = RDFXMLIterable(stream=io.BytesIO(RDF), prefix_strip=prefix_strip, parse_as_triples=False)
        assert list(source) == [expected]

    @pytest.mark.parametrize(("prefix_strip", "expected"), [(False, RDF_KEPT), (True, RDF_STRIPPED)])
    def test_open_iterable(self, tmp_path, prefix_strip, expected):
        path = tmp_path / "data.rdf"
        path.write_bytes(RDF)
        options = {"prefix_strip": prefix_strip, "parse_as_triples": False}
        with open_iterable(str(path), iterableargs=options) as source:
            assert list(source) == [expected]

    def test_other_record_element(self):
        document = b"<r xmlns:d='http://d/'><d:Person d:id='1'><d:name>N</d:name></d:Person></r>"
        source = RDFXMLIterable(
            stream=io.BytesIO(document), tagname="Person", prefix_strip=False, parse_as_triples=False
        )
        assert list(source) == [{"d:name": "N", "@d:id": "1"}]

    def test_triples_keep_the_namespace_of_predicates(self):
        row = next(iter(RDFXMLIterable(stream=io.BytesIO(RDF), prefix_strip=False)))
        assert [triple["predicate"] for triple in row["triples"]] == ["{http://dc/}title", "{http://dc/}creator"]
