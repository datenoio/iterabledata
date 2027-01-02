"""XML-based formats: an unescaped "&" or "]]>", an unknown entity in an attribute or another mistake loses no text."""

from __future__ import annotations

import gc
import io
import weakref
import zipfile

import pytest

pytest.importorskip("lxml", reason="lxml is required for XML-based formats")

from lxml import etree  # noqa: E402

from iterable import open_iterable  # noqa: E402
from iterable.datatypes import XMLIterable, ZIPXMLSource  # noqa: E402
from iterable.exceptions import FormatParseError  # noqa: E402
from iterable.helpers.xmlsec import (  # noqa: E402
    _RECENT_SIZE,
    XMLBreakError,
    _PrologReader,
    _ReferenceReader,
    safe_iterparse,
    safe_parse,
)
from iterable.helpers.xmltext import element_text  # noqa: E402

GENERIC = ("<r>{}</r>", "<i k='{attr}'><n>{text}</n></i>", {"tagname": "i"})
KML = (
    '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>{}</Document></kml>',
    "<Placemark><name>{text}</name><ExtendedData><Data name='{attr}'><value>1</value></Data></ExtendedData>"
    "<Point><coordinates>1,2</coordinates></Point></Placemark>",
    {},
)
RDF = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:d="http://example.org/">{}</rdf:RDF>',
    "<rdf:Description rdf:about='{attr}'><d:t>{text}</d:t></rdf:Description>",
)
# Suffix, document around the records, record, options. GPX records have no text from an attribute.
FORMATS = {
    "xml": (".xml", *GENERIC),
    "zip-xml": (".zip", *GENERIC),
    "iati": (
        ".iati.xml",
        "<iati-activities>{}</iati-activities>",
        "<iati-activity><iati-identifier>X</iati-identifier><note type='{attr}'>{text}</note></iati-activity>",
        {},
    ),
    "rdfxml-triples": (".rdf", *RDF, {}),
    "rdfxml-structure": (".rdf", *RDF, {"parse_as_triples": False}),
    "gml": (
        ".gml",
        '<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2">{}</gml:FeatureCollection>',
        "<gml:featureMember><F><w><z k='{attr}'>{text}</z></w></F></gml:featureMember>",
        {},
    ),
    "kml": (".kml", *KML),
    "kmz": (".kmz", *KML),
    "gpx": (
        ".gpx",
        '<gpx xmlns="http://www.topografix.com/GPX/1/1">{}</gpx>',
        "<wpt lat='1.5' lon='2.5'><name>{text}</name></wpt>",
        {},
    ),
}


def _read(tmp_path, name, texts, attributes, doctype=""):
    suffix, document, record, options = FORMATS[name]
    records = "".join(record.format(text=t, attr=a) for t, a in zip(texts, attributes, strict=True))
    path = tmp_path / f"data{suffix}"
    data = (doctype + document.format(records)).encode()
    if suffix in (".zip", ".kmz"):
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("doc.kml" if suffix == ".kmz" else "doc.xml", data)
    else:
        path.write_bytes(data)
    if name == "zip-xml":
        source = ZIPXMLSource(str(path), options=dict(options))
    else:
        source = open_iterable(str(path), iterableargs=dict(options))
    with source:
        return [str(row) for row in source]


@pytest.mark.parametrize("name", FORMATS)
class TestReaders:
    def test_text_is_complete(self, tmp_path, name):
        """After an unescaped "&", the parser left out the references in the following records too."""
        rows = _read(tmp_path, name, ["AT & T", "x &amp; y &lt; z"], ["a & b", "1 &amp; 2"])
        assert len(rows) == 2
        assert "AT & T" in rows[0]
        assert "x & y < z" in rows[1]
        if name != "gpx":
            assert "a & b" in rows[0]
            assert "1 & 2" in rows[1]

    def test_text_after_another_mistake_is_complete(self, tmp_path, name):
        """After any fatal mistake, the parser left out the references in the following records too."""
        rows = _read(tmp_path, name, ["a\x01b &gt; c", "x &amp; y &lt; z"], ["1", "1 &amp; 2"])
        assert len(rows) == 2
        assert "ab > c" in rows[0]
        assert "x & y < z" in rows[1]
        if name != "gpx":
            assert "1 & 2" in rows[1]

    def test_end_of_a_section_in_a_text(self, tmp_path, name):
        """The parser left out the text before the "]]>" and one of the brackets."""
        rows = _read(tmp_path, name, ["x ]]> y", "a <![CDATA[b]]> c ]]> d &amp; e"], ["1 ]]> 2", "3"])
        assert len(rows) == 2
        assert "x ]]> y" in rows[0]
        assert "a b c ]]> d & e" in rows[1]
        if name != "gpx":
            assert "1 ]]> 2" in rows[0]

    def test_unknown_entity_in_an_attribute(self, tmp_path, name):
        rows = _read(tmp_path, name, ["1", "x &amp; y"], ["a&nbsp;b", "c&shy;d &gt; e"])
        assert "x & y" in rows[1]
        if name != "gpx":
            assert "a&nbsp;b" in rows[0]
            assert "c&shy;d > e" in rows[1]

    def test_entity_of_the_document_type(self, tmp_path, name):
        """The parser resolves it in an attribute, in RDF/XML for example ``&xsd;string``."""
        doctype = '<!DOCTYPE r [<!ENTITY base "http://x/"><!ENTITY xsd "&base;y#">]>'
        rows = _read(tmp_path, name, ["AT & T", "x &amp; y"], ["&xsd;string", "&xsd;int"], doctype)
        assert "x & y" in rows[1]
        if name != "gpx":
            assert "http://x/y#string" in rows[0]
            assert "http://x/y#int" in rows[1]


def test_stream():
    """The examples of the report."""
    data = b'<r><i k="a&nbsp;b"><n>AT & T</n></i><i><n>x &amp; y &lt; z</n></i></r>'
    rows = list(XMLIterable(stream=io.BytesIO(data), tagname="i"))
    assert rows == [{"@k": "a&nbsp;b", "n": "AT & T"}, {"n": "x & y < z"}]
    rows = list(XMLIterable(stream=io.BytesIO(b"<r><i><a>x ]]> y</a></i></r>"), tagname="i"))
    assert rows == [{"a": "x ]]> y"}]


class ShortReads(io.BytesIO):
    """Source that gives a few bytes at a time."""

    size = 1

    def read(self, size=-1):
        return super().read(min(self.size, size) if size >= 0 else self.size)


class ThreeBytes(ShortReads):
    size = 3


class Split(io.BytesIO):
    """Source whose first read ends at a given position."""

    def __init__(self, data, cut):
        super().__init__(data)
        self.cut = cut

    def read(self, size=-1):
        return super().read(self.cut if self.tell() == 0 else size)


# Each of them is fatal, and the parser goes on after it.
MISTAKES = ["<!-- a -- b -->", "\x01", "<b></c>", "]]>", "<b k=1/>"]


def _pull(source):
    return list(safe_parse(source).getroot().iter("i"))


def _push(source):
    return [elem for _event, elem in safe_iterparse(source) if elem.tag == "i"]


DOCTYPE = (
    "<!DOCTYPE r PUBLIC \"a'b\" 'c>\"d' [<!-- ' ]> & &x; --><!ENTITY co \"A ]> &#38;amp; 'B'\">"
    '<!ENTITY base "http://x/"><!ENTITY url \'&base;y#\'><!ENTITY файл "Ф"><!ENTITY ext SYSTEM "a?b&c">'
    '<!ENTITY lt2 "&#60;"><!NOTATION g SYSTEM "g"><!ENTITY un SYSTEM "u" NDATA g>] >'
)
# Document type, content of the first <i>, its text; "@k=" stands for an attribute.
CASES = {
    "nothing to change": ("", "a &amp; b &lt;&gt;&quot;&apos;", "a & b <>\"'"),
    "single": ("", "AT & T", "AT & T"),
    "at the end": ("", "a &", "a &"),
    "several": ("", "&&a&&amp;&", "&&a&&&"),
    "without semicolon": ("", "a &amp b &nbsp c &#65 d", "a &amp b &nbsp c &#65 d"),
    "not a name": ("", "&; &1a; &-a; &a b; &«;", "&; &1a; &-a; &a b; &«;"),
    "name without an end": ("", "&" + "é" * 200 + " &" + "n" * 70000, "&" + "é" * 200 + " &" + "n" * 70000),
    "characters": ("", "&#65;&#x42;&#9;&#0067;&#x000044;&#1071;&#x1F600;&#x10FFFF;", "AB\tCDЯ\U0001f600\U0010ffff"),
    "characters that XML does not allow": (
        "",
        "&#0; &#x1; &#xD800; &#xFFFF; &#x110000; &#99999999999; &#; &#x; &#X41; &#xG;",
        "&#0; &#x1; &#xD800; &#xFFFF; &#x110000; &#99999999999; &#; &#x; &#X41; &#xG;",
    ),
    "unknown entities": ("", "&nbsp; & &a.b-c:d_1; & &имя;", "&nbsp; & &a.b-c:d_1; & &имя;"),
    "comment": ("", "a<!-- & &x; <r> ]]> > - & -->b & c", "ab & c"),
    "instruction": ("", "a<?p & &x; <r> -->?>b & c", "ab & c"),
    "section": ("", "<![CDATA[a & b &amp; &x; ]] ]> <!-- <?p]]> & <![CDATA[&]]>", "a & b &amp; &x; ]] ]> <!-- <?p & &"),
    "end of a section": ("", "x ]]> y ]]>]]> z ]]]]> &amp; ]]>", "x ]]> y ]]>]]> z ]]]]> & ]]>"),
    "almost an end of a section": ("", "a]>b]] >c]]d]&#93;>e]]&gt;f]]&#62;]", "a]>b]] >c]]d]]>e]]>f]]>]"),
    "end of a section, after other parts": (
        "",
        "1]]><!-- ]]> -->2]]><?p ]]> ?>3]]><![CDATA[ ] ]] ]> ]]]>4]]><![CDATA[]]>]]>",
        "1]]>2]]>3]]> ] ]] ]> ]4]]>]]>",
    ),
    "end of a section, long text": ("", "a" * 3000 + "\n]]>" + "b" * 3000, "a" * 3000 + "\n]]>" + "b" * 3000),
    "end of a section, attribute": ("", "@k=]]> a ]]&gt; ' > ]]>", "]]> a ]]> ' > ]]>"),
    "attribute": ("", "@k=a & b&nbsp;c &amp; &#65;&#0;&имя;", "a & b&nbsp;c & A&#0;&имя;"),
    "attribute with other markup": ("", "@k=a > b ' c]]> &nbsp; --> & d", "a > b ' c]]> &nbsp; --> & d"),
    "attribute, defined": (DOCTYPE, "@k=&co;|&url;|&файл;|&x; & &amp;", "A ]> & 'B'|http://x/y#|Ф|&x; & &"),
    "attribute, defined but not allowed": (DOCTYPE, "@k=&ext;&un;&lt2;", "&ext;&un;&lt2;"),
    "text, defined": (DOCTYPE, "&co; & &url; &файл; &ext; &x;", "&co; & &url; &файл; &ext; &x;"),
}


def _is_readable(data, source=io.BytesIO):
    """Whether lxml can read a valid document without the helpers. With old versions of libxml2 it cannot always."""
    try:
        etree.parse(source(data))
        list(etree.iterparse(source(data)))
    except etree.XMLSyntaxError:
        return False
    return True


def _skip_if_unreadable(data):
    if not _is_readable(data):
        pytest.skip("this version of libxml2 does not read the document")


@pytest.mark.parametrize("read", [_pull, _push])
class TestReferences:
    @pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be", "windows-1251"])
    @pytest.mark.parametrize("name", CASES)
    def test_text(self, read, name, encoding):
        doctype, content, text = CASES[name]
        is_attribute = content.startswith("@k=")
        first = f'<i k="{content[3:]}"/>' if is_attribute else f"<i>{content}</i>"
        document = f"{doctype}\n<r>{first}<i>x &amp; y &lt; z</i></r>"
        declaration = f'<?xml version="1.0" encoding="{encoding[:6] if "16" in encoding else encoding}"?>'
        if encoding == "windows-1251":
            if name == "name without an end":
                pytest.skip("é is not in this encoding")
        else:
            declaration = "\ufeff" + declaration
        for source in (io.BytesIO, ShortReads, ThreeBytes):
            if source is not io.BytesIO and len(document) > 10000:
                continue
            if not _is_readable(f"{declaration}{doctype}<r/>".encode(encoding), source):
                continue
            first, last = read(source((declaration + document).encode(encoding)))
            assert (first.get("k") if is_attribute else element_text(first)) == text
            assert element_text(last) == "x & y < z"

    def test_every_position_of_a_read(self, read):
        """A reference and the start of a comment can be cut anywhere."""
        document = (
            b"<!DOCTYPE r [<!ENTITY co 'A'><!-- ]> -->]><r><i k='&co; &nbsp; >'>&#65;&amp;&<!-- & --><![CDATA[&]]>"
            b"&nbsp;<?p &?></i></r>"
        )
        for cut in range(1, len(document)):
            (elem,) = read(Split(document, cut))
            assert (elem.get("k"), element_text(elem)) == ("A &nbsp; >", "A&&&&nbsp;"), document[:cut]

    def test_every_position_of_a_read_near_an_end_of_a_section(self, read):
        document = b"<r><i k='a]]>b'>1]]>2]]]>]<!-- ]]> ]] --><![CDATA[3]] ]>]]>]]><?p ]]>]?></i ><i>4]]>]]></i></r>"
        for cut in range(1, len(document)):
            first, last = read(Split(document, cut))
            values = (first.get("k"), element_text(first), last.text)
            assert values == ("a]]>b", "1]]>2]]]>]3]] ]>]]>", "4]]>]]>"), document[:cut]
            assert [node.text for node in first] == [" ]]> ]] ", "]]>]"]

    @pytest.mark.parametrize("offset", range(-4, 2))
    def test_end_of_a_section_at_the_end_of_a_chunk(self, read, offset):
        """lxml reads 32 KB at a time."""
        text = "a" * (32768 - len("<r><i>") + offset) + "]]>b"
        assert [elem.text for elem in read(io.BytesIO(f"<r><i>{text}</i></r>".encode()))] == [text]

    def test_end_of_a_section_after_a_mistake(self, read):
        """The parser leaves out ``&gt;`` after any fatal mistake, so the ">" must be escaped in another way."""
        for mistake in MISTAKES:
            elems = read(io.BytesIO(f"<r>{mistake}<i>a ]]> b</i>{mistake}<i>]]></i></r>".encode()))
            assert [elem.text for elem in elems] == ["a ]]> b", "]]>"], mistake

    def test_end_of_a_section_is_no_mistake(self, read):
        """After a mistake the parser leaves out an entity of the document type in a text."""
        (elem,) = read(io.BytesIO(b"<!DOCTYPE r [<!ENTITY co 'A'>]><r><i>a ]]> b &co;</i></r>"))
        assert element_text(elem) == "a ]]> b &co;"

    def test_end_of_a_section_in_a_damaged_tag(self, read):
        """The ">" still ends the tag."""
        (elem,) = read(io.BytesIO(b"<r><b k='1' ]]><i>it's</i></r>"))
        assert elem.text == "it's"

    @pytest.mark.parametrize("encoding, letter", [("shift_jis", b"\x83]"), ("gbk", b"\x83]"), ("big5", b"\xa4]")])
    def test_letter_with_the_byte_of_a_bracket(self, read, encoding, letter):
        """A "]>" after such a letter does not end the CDATA section."""
        letter = letter.decode(encoding)
        text = f"{letter}]> & {letter * 3}]> ]] {letter}"
        document = f'<?xml version="1.0" encoding="{encoding}"?><r><i><![CDATA[{text}]]>{letter}]> x ]]> y</i></r>'
        data = document.encode(encoding)
        assert b"]]> &" in data
        _skip_if_unreadable(data.replace(b" x ]]> y", b""))
        for source in (io.BytesIO, ShortReads, ThreeBytes):
            assert [element_text(elem) for elem in read(source(data))] == [f"{text}{letter}]> x ]]> y"]

    def test_entity_node_stays(self, read):
        """An unknown entity in a text is still a node; only its escaped form is text."""
        (elem,) = read(io.BytesIO(b"<r><i>1 & 2&nbsp;3</i></r>"))
        assert [(node.tag, node.text) for node in elem] == [(etree.Entity, "&nbsp;")]
        assert element_text(elem, html_entities=True) == "1 & 2\xa03"

    @pytest.mark.parametrize("mistake", MISTAKES)
    def test_after_another_mistake(self, read, mistake):
        """The parser leaves out ``&amp;`` after any fatal mistake, so an "&" must be escaped in another way."""
        (elem,) = read(io.BytesIO(f"<r>{mistake}<i k='a & b&nbsp;c'>AT & T</i></r>".encode()))
        assert (elem.get("k"), elem.text) == ("a & b&nbsp;c", "AT & T")

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "windows-1251"])
    @pytest.mark.parametrize("mistake", MISTAKES)
    def test_predefined_entities_after_a_mistake(self, read, mistake, encoding):
        """The parser left them out in a text, here and in every later record."""
        references = "&amp;&lt;&gt;&quot;&apos;"
        record = f"<i k='{references}'>ж {references} &amp;lt; a</i>"
        document = f"<?xml version='1.0' encoding='{encoding}'?><r>{record}{mistake}{record}{record * 20}</r>"
        for source in (io.BytesIO, ShortReads, ThreeBytes):
            elems = read(source(document.encode(encoding)))
            assert [(elem.get("k"), elem.text) for elem in elems] == [("&<>\"'", "ж &<>\"' &lt; a")] * 22

    def test_many_predefined_entities_after_a_mistake(self, read):
        """Few and many references are changed in different ways."""
        texts = ["&amp;lt;" * 5000, "a" * 50000 + "&lt;&quot;&amp;" + "b" * 50000, "&lt;p&gt; &apos;" * 5000]
        elems = read(io.BytesIO(f"<r>\x01{''.join(f'<i>{text}</i>' for text in texts)}</r>".encode()))
        expected = ["&lt;" * 5000, "a" * 50000 + '<"&' + "b" * 50000, "<p> '" * 5000]
        assert [elem.text for elem in elems] == expected

    def test_every_position_of_a_read_after_a_mistake(self, read):
        document = b"<r>\x01<i k='&lt;'>a&amp;<!-- &amp; & --><![CDATA[&lt;]]><?p &gt;?>&lt;&quot;</i><i>&gt;</i></r>"
        for cut in range(1, len(document)):
            first, last = read(Split(document, cut))
            assert (first.get("k"), element_text(first), last.text) == ("<", 'a&&lt;<"', ">"), document[:cut]

    @pytest.mark.parametrize("mistake", ["", "\x01"])
    def test_what_is_not_a_reference_stays(self, read, mistake):
        """In a comment, a CDATA section, a processing instruction and the document type, "&amp;" is only text."""
        other = "&amp; &lt; &gt; &quot; &apos;"
        doctype = f"<!DOCTYPE r [<!-- {other} --><?p {other}?><!ENTITY co '{other}'><!ENTITY url '&amp;co;'>]>"
        document = (
            f"{doctype}<r>{mistake}<i k='&co;|&url;'><!-- {other} --><?p {other}?><![CDATA[{other}]]>&amp;</i></r>"
        )
        (elem,) = read(io.BytesIO(document.encode()))
        assert elem.get("k") == "& < > \" '|&co;"
        assert [node.text.strip() for node in elem] == [other, other]
        assert element_text(elem) == other + "&"
        dtd = elem.getroottree().docinfo.internalDTD
        assert {entity.name: entity.orig for entity in dtd.iterentities()} == {"co": other, "url": "&amp;co;"}

    @pytest.mark.parametrize("encoding", ["iso-2022-jp", "hz-gb-2312"])
    def test_encoding_with_ambiguous_bytes_stays_as_it_is(self, read, encoding):
        """One of the two bytes of the letter alpha is that of an "&"."""
        document = f'<?xml version="1.0" encoding="{encoding}"?><r><i>Αあ</i><i>a {{}} b</i><i>1</i></r>'
        codec = encoding.removesuffix("-gb-2312")
        data = document.format("and").encode(codec)
        assert b"&" in data
        _skip_if_unreadable(data)
        assert [element_text(elem) for elem in read(io.BytesIO(data))] == ["Αあ", "a and b", "1"]
        # An unescaped "&" is left out, as before, but the records are complete.
        data = document.format("&").encode(codec)
        assert [element_text(elem) for elem in read(io.BytesIO(data))] == ["Αあ", "a  b", "1"]

    @pytest.mark.parametrize("encoding", ["utf-32-le", "utf-32-be"])
    def test_utf32_stays_as_it_is(self, read, encoding):
        data = "<r><i>1 &amp; 2</i></r>".encode(encoding)
        _skip_if_unreadable(data)
        assert [elem.text for elem in read(io.BytesIO(data))] == ["1 & 2"]

    def test_instruction_in_the_document_type(self, read):
        data = b"<!DOCTYPE r [<?p \" ]> & ?><!ENTITY co 'A'>]><r><i k='&co;'>1</i></r>"
        _skip_if_unreadable(data)
        (elem,) = read(io.BytesIO(data.replace(b">1<", b"> & <")))
        assert (elem.get("k"), elem.text) == ("A", " & ")

    @pytest.mark.parametrize("document", ["<!DOCTYPE r [", "<!DOCTYPE r ['", "<!DOCTYPE r [<!-- ", "&", "<", "<!"])
    def test_document_without_an_element(self, read, document):
        with pytest.raises((XMLBreakError, etree.XMLSyntaxError)):
            read(io.BytesIO(document.encode()))


@pytest.mark.parametrize("read", [_pull, _push])
class TestTruncated:
    @pytest.mark.parametrize("end", ["a & b", "a &", "a &am", "a &#6", "a &nbsp", "<!-- &", "<![CDATA[ &", "<n k='&"])
    def test_cut_near_a_reference(self, read, end):
        with pytest.raises(XMLBreakError):
            read(io.BytesIO(f"<r><i>1 & 2</i><i>{end}".encode()))

    @pytest.mark.parametrize("text", ["a & b", "a ]]> b"])
    def test_nested_element_named_as_the_root(self, read, text):
        """This was the mistake that made the document look complete."""
        with pytest.raises(XMLBreakError):
            read(io.BytesIO(f"<item><item><i>{text}</i></item>".encode()))

    @pytest.mark.parametrize("encoding", ["utf-8", "windows-1251", "utf-16"])
    @pytest.mark.parametrize(
        "before",
        [
            "",
            "\n",
            "<!-- & -->\n\n",
            "<i>x & y</i>\n",
            "<i>&lt;й&amp;&gt;&quot;&#60;<![CDATA[&lt;&#60;]]></i>",
            "<i>&lt;</i>\n",
            "<i>]]> й ]]>&]]>&gt;<!-- ]]> --><![CDATA[]]></i>",
        ],
    )
    def test_position_of_the_error(self, read, before, encoding):
        """It is the position in the file, without the characters that were added."""
        start = f"<?xml version='1.0' encoding='{encoding}'?><r>{before}<i k='&x; й&gt;'>тест & 1&lt;</i><i>&&"
        document = (start + "<i>2").encode(encoding)
        line, column = start.count("\n") + 1, len((start + "<i>2").rpartition("\n")[2]) + 1
        # libxml2 2.9 names the position before the last character of a document in UTF-16.
        columns = f"(?:{column}|{column - 1})" if encoding == "utf-16" else column
        with pytest.raises(XMLBreakError, match=rf"line {line}, column {columns}\)"):
            read(io.BytesIO(document))


@pytest.mark.parametrize("text", ["a < b ]]> c", "a <= ]]> c < d ]]> e", "a <!x ]]> c", "a <> x ]]> c"])
def test_end_of_a_section_after_an_unescaped_start_of_a_tag(text):
    """The parser goes on after such a "<" in a whole document. It leaves out the "<" only."""
    (elem,) = _pull(io.BytesIO(f"<r><i>{text}</i></r>".encode()))
    assert elem.text == text.replace("<", "")


def test_records_are_not_held_back():
    """After an unescaped "&" the incremental parser waited for a ";" and gave the records too late."""
    source = io.BytesIO(b"<r><i>a & b</i>" + b"<i>1</i>" * 20000)
    next(safe_iterparse(source))
    assert source.tell() < 100000


def test_position_of_an_error_before_the_last_reference():
    """The incremental parser stops at an unescaped "<"; what is added after it does not count."""
    start = "<r><i>1 & 2</i><i>3 "
    with pytest.raises(XMLBreakError, match=rf"StartTag.*line 1, column {len(start) + 2}\)"):
        _push(io.BytesIO((start + "< 4 & 5 & 6</i></r>").encode()))


def test_position_of_an_error_far_before_the_end():
    """The incremental parser ignores what follows an unescaped "<", and only the last part of the text is kept."""
    start = "<r>" + "<i>&lt;p&gt; & &amp;</i>" * 5000 + "<i>3 "
    source = io.BytesIO((start + "< 4</i>" + "<i>&lt;p&gt; & &amp;</i>" * 60000 + "</r>").encode())
    with pytest.raises(XMLBreakError, match=rf"StartTag.*line 1, column {len(start) + 2}\)"):
        _push(source)


@pytest.mark.parametrize("read", [_pull, _push])
def test_position_of_an_error_after_a_long_tag(read):
    """The incremental parser reads a tag when it has all of it, many reads after its start."""
    start = "<r><i>&lt;</i><i k='" + "&lt;" * 60000 + "'>&gt; 2"
    with pytest.raises(XMLBreakError, match=rf"line 1, column {len(start) + 1}\)"):
        read(io.BytesIO(start.encode()))


def test_only_the_last_part_of_the_text_is_kept():
    source = _ReferenceReader(_PrologReader(io.BytesIO(b"<r>" + b"<i>&lt; & 1</i>\n" * 150000 + b"</r>")))
    while source.read(32768):
        assert source._recent_size <= _RECENT_SIZE + 2 * 32768


def test_parser_is_freed_without_the_garbage_collector():
    """A reader that is not read to its end must not keep its source open."""

    class Source(io.BytesIO):
        pass

    source = Source(b"<r>" + b"<i>1</i>" * 20000 + b"</r>")
    freed = weakref.ref(source)
    gc.disable()
    try:
        events = safe_iterparse(source)
        next(events)
        del source, events
        assert freed() is None
    finally:
        gc.enable()


def test_on_error_policy_of_a_truncated_document(tmp_path):
    path = tmp_path / "data.xml"
    path.write_bytes(b"<r><i><n>a & b</n></i><i><n>c &amp; d</n></i><i><n>e & ")
    with pytest.raises(FormatParseError, match="truncated"):
        with open_iterable(str(path), iterableargs={"tagname": "i"}) as source:
            list(source)
    with open_iterable(str(path), iterableargs={"tagname": "i", "on_error": "skip"}) as source:
        assert list(source) == [{"n": "a & b"}, {"n": "c & d"}]


def test_entities_are_read_once():
    """Many names in attributes do not make the document type be parsed again for each of them."""
    names = [f"e{n}" for n in range(3000)]
    doctype = "<!DOCTYPE r [" + "".join(f"<!ENTITY {name} '{name}'>" for name in names) + "]>"
    document = doctype + "<r>" + "".join(f"<i k='&{name};&x{name};'/>" for name in names) + "</r>"
    assert [elem.get("k") for elem in _pull(io.BytesIO(document.encode()))] == [f"{name}&x{name};" for name in names]


def test_source_of_text():
    """lxml accepts it for a whole document only."""
    for declaration in ("", "<?xml version='1.0'?>"):
        document = f"{declaration}<!DOCTYPE r [<!ENTITY co 'Ф'>]><r><i k='&co;&x;'>я & &amp;</i></r>"
        (elem,) = _pull(io.StringIO(document))
        assert (elem.get("k"), element_text(elem)) == ("Ф&x;", "я & &")


def test_without_recovery_the_data_stays_as_it_is():
    for read in (lambda s: safe_parse(s, recover=False), lambda s: list(safe_iterparse(s, recover=False))):
        with pytest.raises(etree.XMLSyntaxError):
            read(io.BytesIO(b"<r>a & b</r>"))
