"""XML-based formats: comments, processing instructions and unknown entities inside a record."""

from __future__ import annotations

import io
import zipfile

import pytest

pytest.importorskip("lxml", reason="lxml is required for XML-based formats")

from lxml import etree  # noqa: E402

from iterable import open_iterable  # noqa: E402
from iterable.datatypes import ZIPXMLSource  # noqa: E402
from iterable.datatypes.xml import etree_to_dict  # noqa: E402
from iterable.helpers.xmlsec import XMLBreakError, safe_iterparse, safe_parse  # noqa: E402
from iterable.helpers.xmltext import child_elements, element_text  # noqa: E402

KML = '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark>{}</Placemark></Document></kml>'
GML = (
    '<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2">'
    "<gml:featureMember>{}</gml:featureMember></gml:FeatureCollection>"
)
GPX = '<gpx xmlns="http://www.topografix.com/GPX/1/1"><wpt lat="1.5" lon="2.5">{}</wpt></gpx>'
IATI = "<iati-activities><iati-activity>{}</iati-activity></iati-activities>"
RDF = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:d="http://example.org/">'
    '<rdf:Description rdf:about="http://example.org/a">{}</rdf:Description></rdf:RDF>'
)

# Name, suffix, document around the record, options, record, expected record. In the record, "~" is
# a place between elements and "^" is a place in a text; "@" in the expected record is the text at "^".
FORMATS = [
    (
        "xml",
        ".xml",
        "<r><i>{}</i></r>",
        {"tagname": "i"},
        "~<n>^a^b^</n>~<m>~<o>^1^</o>~</m><p k='v'>^c^</p>~",
        {"n": "@a@b@", "m": {"o": "@1@"}, "p": {"@k": "v", "#text": "@c@"}},
    ),
    ("xml-text", ".xml", "<r><i>{}</i></r>", {"tagname": "i"}, "^a^b^", "@a@b@"),
    (
        "zip-xml",
        ".zip",
        "<r><i>{}</i></r>",
        {"tagname": "i"},
        "~<n>^a^b^</n>~<m>~<o>^1^</o></m>",
        {"n": "@a@b@", "m": {"o": "@1@"}},
    ),
    (
        "iati",
        ".iati.xml",
        IATI,
        {},
        "~<iati-identifier>^X^1^</iati-identifier>~<title>~<narrative>^T^t^</narrative>~</title>"
        "<description type='1'>~<narrative>^D^d^</narrative>~</description><note>^v^w^</note>~",
        {
            "iati-identifier": "@X@1@",
            "title": "@T@t@",
            "description": {"@type": "1", "#text": "@D@d@", "narrative": "@D@d@"},
            "note": "@v@w@",
        },
    ),
    (
        "rdfxml-triples",
        ".rdf",
        RDF,
        {},
        "~<d:t>^x^y^</d:t>~<d:u rdf:resource='http://example.org/b'>~</d:u>~<d:empty>~</d:empty>",
        {
            "subject": "http://example.org/a",
            "subject_type": "uri",
            "triples": [
                {"predicate": "t", "predicate_type": "uri", "object": "@x@y@", "object_type": "literal"},
                {"predicate": "u", "predicate_type": "uri", "object": "http://example.org/b", "object_type": "uri"},
            ],
        },
    ),
    (
        "rdfxml-structure",
        ".rdf",
        RDF,
        {"parse_as_triples": False},
        "~<d:t>^x^y^</d:t>~<d:u>~<d:v>^1^</d:v>~</d:u>~",
        {"t": "@x@y@", "u": {"v": "@1@"}, "@about": "http://example.org/a"},
    ),
    (
        "kml",
        ".kml",
        KML,
        {},
        "~<name>^a^b^</name>~<description>^c^d^</description><ExtendedData>~<Data name='k'>~<value>^v^w^</value>"
        "</Data>~</ExtendedData><Polygon>~<outerBoundaryIs>~<LinearRing><coordinates>^1,2^ 3,4 ^5,6^</coordinates>"
        "</LinearRing></outerBoundaryIs></Polygon>~",
        {
            "type": "Feature",
            "properties": {"k": "@v@w@", "name": "@a@b@", "description": "@c@d@"},
            "geometry": {"type": "Polygon", "coordinates": [[[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]]},
        },
    ),
    (
        "kmz",
        ".kmz",
        KML,
        {},
        "~<name>^a^b^</name>~<Point>~<coordinates>^1,2,3^</coordinates></Point>",
        {
            "type": "Feature",
            "properties": {"name": "@a@b@"},
            "geometry": {"type": "Point", "coordinates": [1.0, 2.0, 3.0]},
        },
    ),
    (
        "gml",
        ".gml",
        GML,
        {},
        "~<F>~<t>^a^b^</t>~<w>~<z>^1^</z>~</w><e>~</e><gml:geometryProperty>~<gml:LineString>~"
        "<gml:posList>^1 2^ 3 4^</gml:posList></gml:LineString></gml:geometryProperty></F>~",
        {
            "type": "Feature",
            "properties": {"t": "@a@b@", "w": {"w": {"z": "@1@"}}, "e": None},
            "geometry": {"type": "LineString", "coordinates": [[1.0, 2.0], [3.0, 4.0]]},
        },
    ),
    (
        "gml-pos",
        ".gml",
        GML,
        {},
        "<F><geometryProperty>~<gml:Point>~<gml:pos>^1^ 2^</gml:pos></gml:Point></geometryProperty></F>",
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}},
    ),
    (
        "gml2-coordinates",
        ".gml",
        GML.replace("gml/3.2", "gml"),
        {},
        "<F><geometryProperty>~<gml:LineString>~<gml:coordinates>^1,2^ 3,4,5^</gml:coordinates></gml:LineString>"
        "</geometryProperty></F>",
        {
            "type": "Feature",
            "properties": {},
            "geometry": {"type": "LineString", "coordinates": [[1.0, 2.0], [3.0, 4.0, 5.0]]},
        },
    ),
    (
        "gpx",
        ".gpx",
        GPX,
        {},
        "~<ele>^100^</ele>~<time>^2020^-01-01^</time><name>^a^b^</name><desc>^c^d^</desc><sym>^e^f^</sym>~",
        {
            "lat": 1.5,
            "lon": 2.5,
            "point_type": "waypoint",
            "ele": 100.0,
            "time": "@2020@-01-01@",
            "name": "@a@b@",
            "description": "@c@d@",
            "sym": "@e@f@",
        },
    ),
]

# What stands at "~", at "^", and what the reader gives for "^".
NODES = {
    "none": ("", "", ""),
    "comment": ("<!-- x --><!-- <n>2</n> -->", "<!-- x --><!-- y -->", ""),
    "processing-instruction": ("<?pi x?>", "<?pi x?>", ""),
    "entity": ("", "&nbsp;", "&nbsp;"),
    "entity-and-comment": ("<!-- x -->", "<!-- x -->&nbsp;<?pi x?>", "&nbsp;"),
}


def _fill(value, text):
    """Replace "@" in the values of an expected record."""
    if isinstance(value, dict):
        return {k: _fill(v, text) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, text) for v in value]
    return value.replace("@", text) if isinstance(value, str) else value


def _read(tmp_path, name, suffix, document, options):
    path = tmp_path / f"data{suffix}"
    if suffix in (".zip", ".kmz"):
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("doc.kml" if suffix == ".kmz" else "doc.xml", document)
    else:
        path.write_text(document, encoding="utf-8")
    if name == "zip-xml":
        source = ZIPXMLSource(str(path), options=dict(options))
    else:
        source = open_iterable(str(path), iterableargs=dict(options))
    with source:
        return list(source)


@pytest.mark.parametrize("node", NODES)
@pytest.mark.parametrize("name,suffix,wrapper,options,record,expected", FORMATS, ids=[f[0] for f in FORMATS])
def test_record_is_read_completely(tmp_path, name, suffix, wrapper, options, record, expected, node):
    between, inside, text = NODES[node]
    document = wrapper.format(record.replace("~", between).replace("^", inside))
    assert _read(tmp_path, name, suffix, document, options) == [_fill(expected, text)]


TWO_TEXTS = {
    "xml": "<n>{}</n><o>{}</o>",
    "zip-xml": "<n>{}</n><o>{}</o>",
    "iati": "<title>{}</title><note>{}</note>",
    "rdfxml-triples": "<d:t>{}</d:t><d:u>{}</d:u>",
    "rdfxml-structure": "<d:t>{}</d:t><d:u>{}</d:u>",
    "kml": "<name>{}</name><description>{}</description><Point><coordinates>1,2</coordinates></Point>",
    "kmz": "<name>{}</name><description>{}</description><Point><coordinates>1,2</coordinates></Point>",
    "gml": "<F><t>{}</t><u>{}</u></F>",
    "gpx": "<name>{}</name><desc>{}</desc>",
}


@pytest.mark.parametrize("name", TWO_TEXTS)
def test_escapes_after_an_unknown_entity(tmp_path, name):
    """The parser left out all predefined entities that follow an unknown one."""
    _, suffix, wrapper, options, _, _ = next(f for f in FORMATS if f[0] == name)
    record = TWO_TEXTS[name].format("a&nbsp;b &amp; c", "1 &lt; 2 &amp; 3 &gt; 2")
    (row,) = _read(tmp_path, name, suffix, wrapper.format(record), options)
    assert "a&nbsp;b & c" in str(row)
    assert "1 < 2 & 3 > 2" in str(row)


def test_rdf_nested_description(tmp_path):
    """A comment before a nested description does not hide it, and one alone is not a description."""
    nested = "<d:n><!-- x --><rdf:Description><!-- x --><d:q>1</d:q></rdf:Description></d:n><d:e><!-- x --></d:e>"
    inner, outer = _read(tmp_path, "rdf", ".rdf", RDF.format(nested), {})
    assert [(t["predicate"], t["object"]) for t in inner["triples"]] == [("q", "1")]
    assert [(t["predicate"], t["object_type"]) for t in outer["triples"]] == [("n", "bnode")]


def test_gpx_elevation_that_is_not_a_number(tmp_path):
    (point,) = _read(tmp_path, "gpx", ".gpx", GPX.format("<ele>high&nbsp;up</ele>"), {})
    assert point["ele"] == "high&nbsp;up"


def test_declared_entity_is_not_resolved(tmp_path):
    """Entities of the document type stay references, for an external one too."""
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")
    doctype = f'<!DOCTYPE r [<!ENTITY co "ACME"><!ENTITY ext SYSTEM "{secret.as_uri()}">]>'
    document = doctype + "<r><i><n>a&co;b&ext;c</n></i></r>"
    assert _read(tmp_path, "xml", ".xml", document, {"tagname": "i"}) == [{"n": "a&co;b&ext;c"}]


def test_records_after_a_comment_are_read(tmp_path):
    """Comments between records and in only some of them; on_error has nothing to skip."""
    document = "<r><!-- x --><i><n>1</n></i><!-- x -->&nbsp;<i><n>2<!-- x --></n></i><?pi x?><i><n>3</n></i></r>"
    for on_error in ("raise", "skip"):
        rows = _read(tmp_path, "xml", ".xml", document, {"tagname": "i", "on_error": on_error})
        assert rows == [{"n": "1"}, {"n": "2"}, {"n": "3"}]


@pytest.mark.parametrize(
    "xml,text",
    [
        ("<a/>", None),
        ("<a><!-- x --></a>", None),
        ("<a> </a>", " "),
        ("<a> <!-- x --> </a>", "  "),
        ("<a>1<!-- x -->2<?pi x?>3&e;4</a>", "123&e;4"),
        ("<a>&e;&f;</a>", "&e;&f;"),
        ("<a>1&amp;&#65;<![CDATA[<!-- x -->]]></a>", "1&A<!-- x -->"),
        # Text after a child element is not part of it, with or without a comment.
        ("<a>1<b>2</b>3</a>", "1"),
        ("<a>1<!-- x -->2<b/><!-- x -->3</a>", "12"),
    ],
)
def test_element_text(xml, text):
    parser = etree.XMLParser(resolve_entities=False, recover=True)
    assert element_text(etree.parse(io.BytesIO(xml.encode()), parser).getroot()) == text


def test_element_text_with_html_entities():
    parser = etree.XMLParser(resolve_entities=False, recover=True)
    root = etree.parse(io.BytesIO(b"<a>1&amp;nbsp;&nbsp;2&other;</a>"), parser).getroot()
    assert element_text(root, html_entities=True) == "1&nbsp;\xa02&other;"


def test_child_elements():
    root = etree.fromstring("<a>1<!-- x --><b/><?pi x?><c><d/></c></a>")
    assert [e.tag for e in child_elements(root)] == ["b", "c"]


def test_etree_to_dict_is_shared():
    """The readers use one conversion function."""
    from iterable.datatypes import gml, kml, rdfxml, zipxml

    assert all(m.etree_to_dict is etree_to_dict for m in (gml, kml, rdfxml, zipxml))


ROOT = "<r><i>a&nbsp;b</i><i>c &amp; d</i></r>"
DOCUMENTS = {
    "no declaration": ROOT,
    "byte order mark": "\ufeff" + ROOT,
    "declaration": '<?xml version="1.0" encoding="{encoding}"?>\n' + ROOT,
    "standalone": '<?xml version="1.0" encoding="{encoding}" standalone="yes"?>\n' + ROOT,
    "standalone with DTD": "<?xml version='1.0' encoding='{encoding}' standalone='yes'?><!DOCTYPE r SYSTEM 'r.dtd'>"
    + ROOT,
    "document type": "<!DOCTYPE r>" + ROOT,
    "document type with entities": '<!DOCTYPE r [<!ENTITY co "A>B">]>\n' + ROOT,
    "external document type": '<!DOCTYPE r PUBLIC "-//X//Y" "http://example.org/r.dtd" [<!ENTITY co "A">]>' + ROOT,
    "comments": "<?xml version='1.0' encoding='{encoding}'?><!-- <r> <!DOCTYPE x> \U0001f600 --> <?pi <r> ?>\n" + ROOT,
    "long comment": "<!--" + "-x" * 40000 + "-->" + ROOT,
    "long comment and document type": "<!--" + "-x" * 40000 + "--><!DOCTYPE r >" + ROOT,
}


class OneByte(io.BytesIO):
    """Source that gives one byte at a time at first."""

    def read(self, size=-1):
        return super().read(1 if self.tell() < 300 else size)


def _texts(parse, source):
    if parse is safe_parse:
        return [element_text(elem) for elem in safe_parse(source).iter("i")]
    return [element_text(elem) for _event, elem in safe_iterparse(source) if elem.tag == "i"]


def test_unknown_entity_in_a_text_source():
    assert _texts(safe_parse, io.StringIO(ROOT)) == ["a&nbsp;b", "c & d"]


@pytest.mark.parametrize("parse", [safe_parse, safe_iterparse])
class TestUnknownEntities:
    @pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be"])
    @pytest.mark.parametrize("name", DOCUMENTS)
    def test_text_after_it_is_complete(self, parse, name, encoding):
        text = DOCUMENTS[name].replace("{encoding}", encoding[:6])
        if encoding != "utf-8" and not text.startswith("\ufeff"):
            text = "\ufeff" + text
        for source in (io.BytesIO, OneByte):
            assert _texts(parse, source(text.encode(encoding))) == ["a&nbsp;b", "c & d"]

    def test_no_document_type_is_loaded(self, parse, tmp_path, monkeypatch):
        (tmp_path / "_").write_text('<!ENTITY nbsp "LOADED">')
        monkeypatch.chdir(tmp_path)
        assert _texts(parse, io.BytesIO(ROOT.encode())) == ["a&nbsp;b", "c & d"]

    @pytest.mark.parametrize("start", ["", "<?xml version='1.0'?>", "<?xml version='1.0'?>\n", "<!DOCTYPE r>"])
    def test_position_of_an_error(self, parse, start):
        """The message gives the position in the file, not in what the parser gets."""
        data = (start + "<r><i>1</i><i>2").encode()
        column = len(start.rpartition("\n")[2]) + len("<r><i>1</i><i>2") + 1
        with pytest.raises(XMLBreakError, match=f"line {1 + start.count(chr(10))}, column {column}\\)"):
            _texts(parse, io.BytesIO(data))

    @pytest.mark.parametrize(
        "data", [b"", b" ", b"text", b"<!-- x", b"<?xml version='1.0'?>", b"<!DOCTYPE r", b"<!DOCTYPE r ["]
    )
    def test_document_without_an_element(self, parse, data):
        with pytest.raises((XMLBreakError, etree.XMLSyntaxError)):
            _texts(parse, io.BytesIO(data))
