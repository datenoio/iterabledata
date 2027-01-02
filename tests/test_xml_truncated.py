"""XML-based formats: a document that breaks off must raise, a complete one must read as before."""

from __future__ import annotations

import gzip
import io
import re
import warnings
import zipfile

import pytest

pytest.importorskip("lxml", reason="lxml is required for XML-based formats")

from iterable import open_iterable  # noqa: E402
from iterable.convert import convert  # noqa: E402
from iterable.datatypes import XMLIterable, ZIPXMLSource  # noqa: E402
from iterable.exceptions import FormatParseError  # noqa: E402
from iterable.helpers.xmlsec import XMLBreakError, safe_iterparse, safe_parse  # noqa: E402

COUNT = 40


class Format:
    """One XML-based format: how to build a file of it and how to open the file."""

    def __init__(
        self, format_id, suffix, head, record, tail, args=None, stops_at_lt=False, archive_entry=None, element=None
    ):
        self.format_id = format_id
        self.suffix = suffix
        self.head = head
        self.record = record
        self.tail = tail
        self.args = args or {}
        # Streaming readers cannot go on after an unescaped "<".
        self.stops_at_lt = stops_at_lt
        self.archive_entry = archive_entry
        # Element that holds the data of one record.
        self.element = element or record[1:].split(">")[0].split(" ")[0]

    def document(self, texts=None) -> bytes:
        """Document with ``COUNT`` records; ``texts`` replaces the text of some of them."""
        texts = texts or {}
        records = [self.record.format(n=n, text=texts.get(n, f"name {n}")) for n in range(COUNT)]
        return ('<?xml version="1.0" encoding="utf-8"?>\n' + self.head + "".join(records) + self.tail).encode()

    def end_of_record(self, n) -> int:
        """Offset after the last byte of record ``n``."""
        records = [self.record.format(n=i, text=f"name {i}") for i in range(n + 1)]
        return len(('<?xml version="1.0" encoding="utf-8"?>\n' + self.head + "".join(records)).rstrip().encode())

    def write(self, tmp_path, document: bytes) -> str:
        path = tmp_path / f"data{self.suffix}"
        if self.archive_entry:
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr(self.archive_entry, document)
        else:
            path.write_bytes(document)
        return str(path)

    def open(self, path, **options):
        if self.format_id == "zip-xml":
            return ZIPXMLSource(path, options={**self.args, **options})
        return open_iterable(path, iterableargs={**self.args, **options})

    def read(self, path, **options) -> list[dict]:
        with self.open(path, **options) as source:
            return list(source)


KML = {
    "head": '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>\n',
    "record": "<Placemark><name>{text}</name><Point><coordinates>{n}.5,2.25,0</coordinates></Point></Placemark>\n",
    "tail": "</Document></kml>\n",
}
GENERIC = {"head": "<r>\n", "record": "<i><n>{n}</n><t>{text}</t></i>\n", "tail": "</r>\n", "args": {"tagname": "i"}}
FORMATS = [
    Format("kml", ".kml", **KML),
    Format("kmz", ".kmz", **KML, archive_entry="doc.kml"),
    Format(
        "gpx",
        ".gpx",
        head='<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">\n',
        record='<wpt lat="{n}.5" lon="2.25"><name>{text}</name></wpt>\n',
        tail="</gpx>\n",
    ),
    Format(
        "gml",
        ".gml",
        head='<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2">\n',
        record="<gml:featureMember><F><name>{text}</name><geom><gml:Point><gml:pos>{n} 2</gml:pos></gml:Point></geom>"
        "</F></gml:featureMember>\n",
        tail="</gml:FeatureCollection>\n",
        element="F",
    ),
    Format(
        "iati",
        ".iati.xml",
        head='<iati-activities version="2.03">\n',
        record="<iati-activity><iati-identifier>X-{n}</iati-identifier><title><narrative>{text}</narrative></title>"
        "</iati-activity>\n",
        tail="</iati-activities>\n",
        stops_at_lt=True,
    ),
    Format(
        "rdfxml",
        ".rdf",
        head='<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:d="http://d/">\n',
        record='<rdf:Description rdf:about="http://x/{n}"><d:t>{text}</d:t></rdf:Description>\n',
        tail="</rdf:RDF>\n",
        stops_at_lt=True,
    ),
    Format("xml", ".xml", **GENERIC, stops_at_lt=True),
    Format("zip-xml", ".zip", **GENERIC, stops_at_lt=True, archive_entry="data.xml"),
]
PLAIN_FILES = [f for f in FORMATS if not f.archive_entry]


def params(formats):
    return pytest.mark.parametrize("fmt", formats, ids=[f.format_id for f in formats])


@params(FORMATS)
class TestReaders:
    def test_complete_document(self, fmt, tmp_path):
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            rows = fmt.read(fmt.write(tmp_path, fmt.document()), on_error="warn")
        assert len(rows) == COUNT
        assert [n for n in range(COUNT) if f"name {n}" not in str(rows[n])] == []

    @pytest.mark.parametrize("cut", ["half", "after a record", "inside the root end tag", "before the root"])
    def test_truncated_document_raises(self, fmt, tmp_path, cut):
        document = fmt.document()
        size = {
            "half": len(document) // 2,
            "after a record": fmt.end_of_record(19),
            "inside the root end tag": len(document.rstrip()) - 1,
            "before the root": 30,
        }[cut]
        path = fmt.write(tmp_path, document[:size])
        with pytest.raises(FormatParseError) as excinfo:
            fmt.read(path)
        assert excinfo.value.format_id == fmt.format_id
        assert excinfo.value.filename == path
        assert ("no XML document element" if cut == "before the root" else "truncated") in str(excinfo.value)

    def test_policy_gives_the_complete_records(self, fmt, tmp_path):
        document = fmt.document()
        complete = fmt.read(fmt.write(tmp_path, document))
        # Only the end tag is missing in the record that follows the first 20.
        size = document.index(f"</{fmt.element}>".encode(), fmt.end_of_record(19))
        path = fmt.write(tmp_path, document[:size])
        assert fmt.read(path, on_error="skip") == complete[:20]
        with pytest.warns(UserWarning, match="truncated"):
            assert len(fmt.read(path, on_error="warn")) == 20

    @pytest.mark.parametrize("text", ["a & b", "a &amp b", "a\x01b"])
    def test_complete_document_with_a_mistake(self, fmt, tmp_path, text):
        rows = fmt.read(fmt.write(tmp_path, fmt.document({1: text})))
        assert len(rows) == COUNT
        assert "name 39" in str(rows[-1])

    @pytest.mark.parametrize("extra", ["<b>Warning</b>: out of memory", "\0" * 5000, "<!-- cut comment"])
    def test_text_after_the_root_element(self, fmt, tmp_path, extra):
        assert len(fmt.read(fmt.write(tmp_path, fmt.document() + extra.encode()))) == COUNT
        # The parser does not report the text after the root element if there is another mistake.
        document = fmt.document({1: "a & b"})
        assert len(fmt.read(fmt.write(tmp_path, document + extra.encode()))) == COUNT

    def test_truncated_document_with_an_earlier_mistake(self, fmt, tmp_path):
        document = fmt.document({1: "a & b"})
        with pytest.raises(FormatParseError, match="truncated"):
            fmt.read(fmt.write(tmp_path, document[: len(document) // 2]))

    def test_unescaped_less_than_sign(self, fmt, tmp_path):
        """The incremental parser ignores the rest of the document, which was not reported."""
        path = fmt.write(tmp_path, fmt.document({5: "a < b"}))
        if fmt.stops_at_lt:
            with pytest.raises(FormatParseError, match="StartTag: invalid element name"):
                fmt.read(path)
            assert len(fmt.read(path, on_error="skip")) == 5
        else:
            assert len(fmt.read(path)) == COUNT

    @pytest.mark.parametrize("text", ["a</b>b", "<b k=1>a</b>"])
    @pytest.mark.parametrize("record", [3, COUNT - 1])
    def test_end_tag_too_many(self, fmt, tmp_path, text, record):
        """It closes the root element early. The parser then ignores the rest and does not report that."""
        path = fmt.write(tmp_path, fmt.document({record: text}))
        with pytest.raises(FormatParseError, match="the XML document is damaged"):
            fmt.read(path)
        rows = fmt.read(path, on_error="skip")
        assert rows[:record] == fmt.read(fmt.write(tmp_path, fmt.document()))[:record]

    def test_text_instead_of_xml_raises(self, fmt, tmp_path):
        with pytest.raises(FormatParseError, match="no XML document element"):
            fmt.read(fmt.write(tmp_path, b"404 page not found"))


@params(PLAIN_FILES)
def test_truncated_gzip_raises(fmt, tmp_path):
    data = gzip.compress(fmt.document())
    path = tmp_path / f"data{fmt.suffix}.gz"
    path.write_bytes(data[: len(data) // 2])
    with pytest.raises(FormatParseError, match="end-of-stream"):
        fmt.read(str(path))


@params([f for f in PLAIN_FILES if f.format_id not in ("kml", "gpx")])
def test_empty_file_raises(fmt, tmp_path):
    with pytest.raises(FormatParseError):
        fmt.read(fmt.write(tmp_path, b""))


@params([f for f in FORMATS if f.format_id in ("kml", "kmz", "gpx")])
def test_empty_file_has_no_records(fmt, tmp_path):
    assert fmt.read(fmt.write(tmp_path, b"")) == []


def test_truncated_kmz_archive_raises(tmp_path):
    fmt = next(f for f in FORMATS if f.format_id == "kmz")
    path = tmp_path / "data.kmz"
    fmt.write(tmp_path, fmt.document())
    path.write_bytes(path.read_bytes()[:500])
    with pytest.raises(FormatParseError, match="Invalid KMZ file"):
        open_iterable(str(path))


def test_zipxml_names_the_truncated_entry_and_goes_on(tmp_path):
    fmt = next(f for f in FORMATS if f.format_id == "zip-xml")
    path = tmp_path / "data.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("first.xml", fmt.document()[: fmt.end_of_record(9)])
        zf.writestr("second.xml", fmt.document())
    with pytest.raises(FormatParseError, match="first.xml: the XML document is truncated"):
        fmt.read(str(path))
    assert len(fmt.read(str(path), on_error="skip")) == 10 + COUNT


def test_convert_fails_for_a_truncated_document(tmp_path):
    fmt = next(f for f in FORMATS if f.format_id == "xml")
    source = fmt.write(tmp_path, fmt.document()[:1000])
    with pytest.raises(FormatParseError, match="truncated"):
        convert(source, str(tmp_path / "out.jsonl"), iterableargs=fmt.args)


def test_every_cut_of_a_file_with_an_element_named_as_the_root(tmp_path):
    """lxml 4.9 reports such a cut like text after the root element."""
    path = tmp_path / "data.xml"
    document = b"<root>" + b"".join(b"<rec><root>%d</root></rec>" % n for n in range(5)) + b"</root>"
    for size in range(1, len(document)):
        path.write_bytes(document[:size])
        with pytest.raises(FormatParseError):
            with open_iterable(str(path), iterableargs={"tagname": "rec"}) as source:
                list(source)
        with open_iterable(str(path), iterableargs={"tagname": "rec", "on_error": "skip"}) as source:
            assert len(list(source)) == document[:size].count(b"</rec>")


class TestXMLTagname:
    @pytest.fixture
    def path(self, tmp_path):
        path = tmp_path / "data.xml"
        path.write_text("<r><i><n>1</n></i></r>", encoding="utf-8")
        return str(path)

    @pytest.mark.parametrize("on_error", ["raise", "skip"])
    def test_missing_tagname(self, path, on_error):
        with pytest.raises(FormatParseError, match="tagname parameter is required") as excinfo:
            with open_iterable(path, iterableargs={"on_error": on_error}) as source:
                list(source)
        assert "iterableargs={'tagname': 'item'}" in str(excinfo.value)
        assert excinfo.value.filename == path

    def test_list_tables_without_tagname(self, path):
        with open_iterable(path) as source:
            assert source.list_tables() == ["i", "n", "r"]

    def test_list_tables_of_a_truncated_document(self, tmp_path):
        path = tmp_path / "data.xml"
        path.write_text("<r><i><n>1</n></i><i>", encoding="utf-8")
        assert XMLIterable(str(path)).list_tables() == ["i", "n", "r"]


def record(n, text="v"):
    return f'<i id="{n}"><n>{text}{n}</n><!-- <i> --><![CDATA[z</r>]]><e/></i>\n'


DOCUMENTS = {
    "plain": ("utf-8", "r", "".join(map(record, range(3)))),
    "unescaped ampersand": ("utf-8", "r", record(0, "a & b") + record(1) + record(2)),
    "unknown entity": ("utf-8", "r", record(0, "a&nbsp;b") + record(1) + record(2)),
    "undeclared prefix": ("utf-8", "r", "<x:p>a</x:p>" + record(0) + record(1) + record(2)),
    "windows-1251": ("windows-1251", "Файл", "".join(record(n, "тест") for n in range(3))),
}


def stream_count(data):
    """Number of ``i`` elements from the streaming helper and the error."""
    count = 0
    try:
        for _event, elem in safe_iterparse(io.BytesIO(data)):
            count += elem.tag == "i"
    except XMLBreakError as e:
        return count, e
    return count, None


def document_count(data):
    """Number of complete ``i`` elements from the whole-document helper and the error."""
    try:
        return len(safe_parse(io.BytesIO(data)).findall(".//i")), None
    except XMLBreakError as e:
        found = e.root.iter("i") if e.root is not None else []
        return len([elem for elem in found if elem not in e.open_elements]), e


class TestHelpers:
    @pytest.mark.parametrize("name", DOCUMENTS)
    def test_every_cut_position(self, name):
        encoding, root, records = DOCUMENTS[name]
        text = f'<?xml version="1.0" encoding="{encoding}"?>\n<!-- c --><{root}>\n{records}</{root}>'
        data = text.encode(encoding)
        for size in range(1, len(data)):
            expected = data[:size].count(b"</i>")
            count, error = stream_count(data[:size])
            assert error is not None, data[:size]
            assert count == expected, data[:size]
            count, error = document_count(data[:size])
            assert error is not None, data[:size]
            assert count == expected, data[:size]
        for end in ("", "\n", "\n<!-- end -->\n", "<?p i?>"):
            complete = data + end.encode()
            assert stream_count(complete) == (3, None)
            assert document_count(complete) == (3, None)

    @pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
    def test_utf16(self, encoding):
        text = '\ufeff<?xml version="1.0" encoding="utf-16"?><r>' + record(0, "a & b") + record(1) + "</r>"
        for parse in (stream_count, document_count):
            assert parse(text.encode(encoding)) == (2, None)
            assert isinstance(parse(text[:-4].encode(encoding))[1], XMLBreakError)

    def test_document_larger_than_the_part_kept(self):
        data = b"<r>" + b"<i><n>a & b</n></i>" + b"<i><n>1</n></i>" * 20000 + b"</r>"
        for parse in (stream_count, document_count):
            assert parse(data) == (20001, None)
            count, error = parse(data[:-40])
            assert error is not None
            assert count == 19998

    @pytest.mark.parametrize("mistake", ["a&nbsp;b", "<x:p>a</x:p>"])
    @pytest.mark.parametrize("name", ["r", "i"])
    def test_small_mistake_in_a_complete_document(self, mistake, name):
        """Only the end of the document counts, also if nested elements have the name of the root element."""
        data = f"<{name}><i><n>{mistake}</n></i><i><i>1</i></i></{name}>".encode()
        count = 3 + (name == "i")
        for end in (b"", b"\n", b"<!--" + b" <b> -" * 5 + b"-->", b"<!--" + b"x" * 70000 + b"-->", b" " * 70000):
            assert stream_count(data + end) == (count, None)
            safe_parse(io.BytesIO(data + end))
        for cut in (data[:-1], data[: -len(name) - 3]):
            assert stream_count(cut)[1] is not None
            assert document_count(cut)[1] is not None

    def test_short_reads(self):
        class Slow(io.BytesIO):
            def read(self, size=-1):
                return super().read(3)

        data = b"<r><i>1</i><i>2</i></r>"
        for parse in (safe_parse, lambda source: list(safe_iterparse(source))):
            parse(Slow(data))
            with pytest.raises(XMLBreakError):
                parse(Slow(data[:-4]))

    @pytest.mark.parametrize(
        "records",
        [
            b"<r>1</r>",
            b"<i><r>1</r></i>",
            b"<r><r/></r>",
            b"<i><r>a & b</r></i><i><r><i>1</i></r></i>",
            b"<r><i>a &amp b</i><r><r>1</r></r></r>",
            b"<i/><r><!-- </r> --><i><r/></i></r>",
        ],
    )
    def test_elements_with_repeated_names(self, records):
        """The last end tag can be ``</r>`` without being that of the root element."""
        data = b"<r>" + records + b"</r>"
        for size in range(1, len(data)):
            with pytest.raises(XMLBreakError):
                list(safe_iterparse(io.BytesIO(data[:size])))
            with pytest.raises(XMLBreakError) as excinfo:
                safe_parse(io.BytesIO(data[:size]))
            if size > 3:
                markup = data[:size].replace(b"<!-- </r> -->", b"").split(b"<!--")[0]
                closed = markup.count(b"</r>") + markup.count(b"</i>") + markup.count(b"/>")
                found = len(list(excinfo.value.root.iter("*"))) - len(excinfo.value.open_elements)
                assert found == closed, data[:size]
        for end in (b"", b"\n<!-- end -->", b"junk"):
            list(safe_iterparse(io.BytesIO(data + end)))
            safe_parse(io.BytesIO(data + end))

    @pytest.mark.parametrize("text", [b"1", b"a & b", b"<!-- a > b -->", b"<![CDATA[a > b]]>", b"\n"])
    def test_error_position_is_in_the_document(self, text):
        data = b"<r><i>1</i>\n<i>" + text + b"</i><i>2</i></r>"
        for size in range(1, len(data)):
            for parse in (lambda source: list(safe_iterparse(source)), safe_parse):
                with pytest.raises(XMLBreakError) as excinfo:
                    parse(io.BytesIO(data[:size]))
                position = re.search(r"line (\d+), column (\d+)\)$", str(excinfo.value))
                if position:
                    line, column = map(int, position.groups())
                    lines = data[:size].split(b"\n")
                    assert column <= len(lines[line - 1]) + 1, data[:size]

    def test_start_events_of_a_complete_document(self):
        events = safe_iterparse(io.BytesIO(b"<r><i>1</i></r>"), events=("start",))
        assert [elem.tag for _event, elem in events] == ["r", "i"]

    def test_missing_end_tag_inside_a_complete_document(self):
        data = b"<r><i><br>1</i><i>2</i></r>"
        assert stream_count(data) == (2, None)
        assert document_count(data) == (2, None)

    @pytest.mark.parametrize("tag", ["<b k=1/>", "<b k='1'j='2'/>", "<b/ >", "<b k='a'' />", "<b \x01/>"])
    def test_start_tag_with_a_mistake(self, tag):
        """The incremental parser can leave such an element open, and with it the root element."""
        data = f"<r><i>1</i>{tag}<i>2</i><i>3</i></r>".encode()
        for parse in (stream_count, document_count):
            assert parse(data) == (3, None)
            for size in range(1, len(data)):
                assert parse(data[:size])[1] is not None, data[:size]

    @pytest.mark.parametrize(
        "text",
        [
            "<r><i>1</b></i><i>2</i></r>",
            "<r><i>1</i></b><i>2</i></r>",
            "<r><i>1</i></r><i>2</i></r>",
            "<r><x:p/><i>1</i></r><i>2</i></r>",
            "<r>\n<i>1</b></i>\n<i>2</i>\n</r>",
            "<r\n  k='v'\n  j='w'><i>1</b></i><i>2</i></r>",
            "<r>\n<r><i>1</b></i></r><i>2</i></r>",
            "<r><r/><r><i>1</b></i></r><i>2</i></r>",
            "<r><r/><r><i>1</i></r></r></r><i>2</i></r>",
            "<x:r xmlns:x='u'><i>1</b></i><i>2</i></x:r>",
            "<r><i>é\u65e5\u672c</b></i><i>2</i></r>",
            "<r>a & b &amp; c<i>1</b></i><i>2</i></r>",
            "<r><i>1</b x></i><i>2</i></r>",
            # A start tag with a mistake, which the parser leaves out.
            "<r><i k=1><n>1</n></i><i>2</i></r>",
            "<r><i>1</i><i k=1><n>2</n></i></r>",
            "<r><i k='1'j='2'>1</i></r>",
            "<r><b k=1/><i>1</i><i>2<b k=1>x</b></i></r>",
            "<r><r k=1>x</r><i>1</i></r>",
            "<r><i>1</i><b k=1><b>x</b></b></r>",
            # Only the last end tag has a wrong name, or a text is left over.
            "<r><i>1</i><i></i><n>2</n></i></r>",
            "<r><i><n>a</b>b</n></i></r>",
            "<r><i><n>a</n>b</n></i></r>",
        ],
    )
    def test_end_tag_too_many(self, text):
        encodings = ["utf-8", "utf-8-sig", "utf-16"]
        if "\u65e5" in text:
            encodings += ["shift_jis", "gb18030"]
        for encoding in encodings:
            name = encoding.removesuffix("-sig")
            data = f'<?xml version="1.0" encoding="{name}"?>{text}'.encode(encoding, "replace")
            for parse in (stream_count, document_count):
                assert "damaged: " in str(parse(data)[1]), data

    @pytest.mark.parametrize(
        ("text", "count"),
        [
            # Nothing but end tags follows.
            ("<r><i>1</i><i>2</i></i></r>", 2),
            ("<r><i>1</i><i>2</b></i></r>", 2),
            ("<r><i>1</i><i><n>2</n></n></i></r>", 2),
            ("<r><i>1</i><i>2</i></r></r>", 2),
            ("<r><i>1</i><i>2</b><!-- <b> --></i>\n</r>", 2),
            # As many end tags as start tags.
            ("<r><i><b>1</c></i><i>2</i></r>", 2),
            ("<r><i><b><u>1</b></u></i><i>2</i></r>", 2),
            ("<r>\n<r><i>1</R></i><i>2</i></r>", 2),
            # Another document.
            ("<r><i>1</i></r><r><i>2</i></r>", 1),
            ("<r><x:p/><i>1</i></r><r><i>2</i></r>", 1),
            ("<r><i>1</i></r><p>error<br></p>", 1),
            # Mistakes in a start tag that the parser does not leave out.
            ("<r><i k='1' k='2'>1</i><i>2</i></r>", 2),
            ("<r><x:i>1</x:i><i>2</i></r>", 1),
            ("<r><i k>1</i><i>2</i></r>", 2),
            # A start tag with a mistake that has no end tag.
            ("<r><b k='1' ]]><i>1</i><i>2</i></r>", 2),
            ("<r><b k=1>x<i>1</i><i>2</i></r>", 2),
            ("<r><b k=1><!-- </b> --><i><b>1</b></i><i>2</i></r>", 2),
        ],
    )
    def test_end_tag_that_loses_nothing(self, text, count):
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            for parse in (stream_count, document_count):
                assert parse(text.encode(encoding)) == (count, None)

    @pytest.mark.parametrize("encoding", ["utf-8", "windows-1251", "utf-16"])
    # The bytes of the letter "Р" in UTF-8 contain that of a no-break space.
    @pytest.mark.parametrize("name", ["Файл", "Расход"])
    def test_end_tag_too_many_with_names_that_are_not_ascii(self, name, encoding):
        head = f'<?xml version="1.0" encoding="{encoding}"?><{name}><x:p/>'
        for text in ("<i>1</b></i><i>2</i>", f"<i>1</i></{name}><i>2</i>", "<i><Р>a</b>b</Р></i>", "<Р я=1>a</Р>"):
            data = f"{head}{text}</{name}>".encode(encoding)
            for parse in (stream_count, document_count):
                assert "damaged: " in str(parse(data)[1]), text
        for text in ("</i>", f"</{name}>", f"</{name}><b>Warning</b>: x", f"</{name}><{name}><p>1</p></{name}>"):
            end = "" if "<b>" in text else f"</{name}>"
            data = f"{head}<Р я='1' я='2'>a</Р><i>1</i>{text}{end}".encode(encoding)
            for parse in (stream_count, document_count):
                assert parse(data) == (1, None), text

    def test_root_end_tag_with_a_wrong_name(self):
        for end in ("</R>", "</R>\n", "</R>junk", "</R><!-- <i/> -->"):
            assert stream_count(f"<r><i>1</i><i>2</i>{end}".encode()) == (2, None)

    def test_end_tag_too_many_in_a_large_document(self):
        rest = "<i><n>1</n></i>" * 80000
        for data in (
            f"<r><i>1</b></i>{rest}</r>",
            f"<r>{rest}<i>1</b></i><i>2</i></r>",
            f"<r>{rest}\n<i>1</b></i>\n<i>2</i></r>",
            f"<r><i>1</i></r>{rest}</r>",
            f"<r>{rest}</r><i>1</i></r>",
        ):
            # The mistake is far from the start or the end of the document.
            assert "damaged: an end tag closes <r> too early" in str(stream_count(data.encode())[1])
            assert "damaged: an end tag closes <r> too early" in str(document_count(data.encode())[1])
        for parse in (stream_count, document_count):
            assert "damaged: a start tag" in str(parse(f"<r><b k=1>{rest}</b></r>".encode())[1])
        for data in (f"<r>{rest}<i>1</i></i></r>", f"<r>{rest}<i>1</i></r><r>{rest}</r>"):
            assert stream_count(data.encode()) == (80001, None)
            assert document_count(data.encode()) == (80001, None)

    def test_more_mistakes_than_the_parser_reports(self):
        data = b"<r>" + b"<i><x:n>1</x:n></i>" * 150 + b"<i>2</i>" * 50
        for parse in (stream_count, document_count):
            assert parse(data + b"</r>") == (200, None)
            assert "truncated" in str(parse(data)[1])
            assert "damaged: an end tag" in str(parse(data + b"<i>3</b></i><i>4</i></r>")[1])

    def test_damaged_data_after_the_root_element(self):
        """A whole-document parser does not need it."""

        class Cut(io.BytesIO):
            def read(self, size=-1):
                data = super().read(size)
                if not data:
                    raise EOFError("Compressed file ended before the end-of-stream marker was reached")
                return data

        data = b"<r><x:p/><i>1</i></r>junk" + b" " * 100000
        assert len(safe_parse(Cut(data)).findall("i")) == 1

    def test_path(self, tmp_path):
        path = tmp_path / "data.xml"
        path.write_bytes(b"<r><i>1</i></r>")
        assert safe_parse(str(path)).getroot().tag == "r"
        assert len(list(safe_iterparse(str(path)))) == 2
        path.write_bytes(b"<r><i>1</i>")
        with pytest.raises(XMLBreakError):
            safe_parse(str(path))
        with pytest.raises(XMLBreakError):
            list(safe_iterparse(str(path)))

    def test_without_recovery_lxml_reports_the_error(self):
        from lxml import etree

        for data in (b"<r><i>1</i>", b"<r><i>a & b</i></r>"):
            with pytest.raises(etree.XMLSyntaxError):
                safe_parse(io.BytesIO(data), recover=False)
            with pytest.raises(etree.XMLSyntaxError):
                list(safe_iterparse(io.BytesIO(data), recover=False))
