import zipfile

import pytest

pytest.importorskip("lxml", reason="lxml is required for ZIP-XML support")

from iterable import open_iterable  # noqa: E402
from iterable.convert import convert  # noqa: E402
from iterable.datatypes import ZIPXMLSource  # noqa: E402
from iterable.exceptions import FormatParseError  # noqa: E402

GOLDEN_ZIPXML = "fixtures/test_zipxml.zip"

NO_RECORDS = "<root/>"
OTHER_TAG = "<root><other>x</other></root>"


def _items(*values):
    return "<root>" + "".join(f"<item>{value}</item>" for value in values) + "</root>"


def _archive(path, *documents):
    """Write an archive with the documents as 0.xml, 1.xml and so on."""
    with zipfile.ZipFile(path, "w") as zf:
        for num, document in enumerate(documents):
            zf.writestr(f"{num}.xml", document)
    return str(path)


def _named_archive(path, *members):
    """Write an archive with the given ``(name, content)`` pairs; a name with a final "/" is a directory."""
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in members:
            zf.writestr(name, content)
    return str(path)


def _read(path, **options):
    with ZIPXMLSource(path, tagname="item", options=options) as source:
        return list(source)


class TestZIPXML:
    def test_id(self):
        source = ZIPXMLSource(GOLDEN_ZIPXML, tagname="item")
        datatype_id = source.id()
        assert datatype_id == "zip-xml"
        source.close()

    def test_is_flat(self):
        source = ZIPXMLSource(GOLDEN_ZIPXML, tagname="item")
        flag = source.is_flat()
        assert not flag
        source.close()

    def test_openclose(self, tmp_path):
        """Test basic open/close"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("data.xml", '<?xml version="1.0"?><root><item>test</item></root>')

        source = ZIPXMLSource(str(test_file), tagname="item")
        source.close()

    def test_read_one(self, tmp_path):
        """Test reading single XML record from ZIP"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("data.xml", '<?xml version="1.0"?><root><item><name>test</name></item></root>')

        source = ZIPXMLSource(str(test_file), tagname="item")
        try:
            record = source.read()
            assert isinstance(record, dict)
        except NotImplementedError:
            pass
        source.close()

    def test_iterfile(self, tmp_path):
        """Test iterating through files in ZIP"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("file1.xml", '<?xml version="1.0"?><root><item>1</item></root>')
            zf.writestr("file2.xml", '<?xml version="1.0"?><root><item>2</item></root>')

        source = ZIPXMLSource(str(test_file), tagname="item")
        has_more = source.iterfile()
        assert isinstance(has_more, bool)
        source.close()

    def test_real_data(self):
        """Test with provided real-world ZIP file"""
        source = ZIPXMLSource(GOLDEN_ZIPXML, tagname="Документ")
        count = 0
        for record in source:
            assert isinstance(record, dict)
            assert "@ИдДок" in record
            count += 1

        assert count > 0
        source.close()

    def test_has_tables(self):
        """Test has_tables static method"""
        assert ZIPXMLSource.has_tables() is True

    def test_list_tables_single_xml(self, tmp_path):
        """Test list_tables with single XML file"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("data.xml", '<?xml version="1.0"?><root><item>test</item></root>')

        source = ZIPXMLSource(str(test_file), tagname="item")
        tables = source.list_tables(str(test_file))
        assert isinstance(tables, list)
        assert len(tables) == 1
        assert "data.xml" in tables
        source.close()

    def test_list_tables_multiple_xml(self, tmp_path):
        """Test list_tables with multiple XML files"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("file1.xml", '<?xml version="1.0"?><root><item>1</item></root>')
            zf.writestr("file2.xml", '<?xml version="1.0"?><root><item>2</item></root>')
            zf.writestr("file3.xml", '<?xml version="1.0"?><root><item>3</item></root>')
            zf.writestr("readme.txt", "Not an XML file")

        source = ZIPXMLSource(str(test_file), tagname="item")
        tables = source.list_tables(str(test_file))
        assert isinstance(tables, list)
        assert len(tables) == 3
        assert "file1.xml" in tables
        assert "file2.xml" in tables
        assert "file3.xml" in tables
        assert "readme.txt" not in tables
        source.close()

    def test_list_tables_instance_method(self, tmp_path):
        """Test list_tables on already-opened instance"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("first.xml", '<?xml version="1.0"?><root><item>1</item></root>')
            zf.writestr("second.xml", '<?xml version="1.0"?><root><item>2</item></root>')

        source = ZIPXMLSource(str(test_file), tagname="item")
        tables = source.list_tables()
        assert isinstance(tables, list)
        assert len(tables) == 2
        assert "first.xml" in tables
        assert "second.xml" in tables
        source.close()

    def test_list_tables_empty_zip(self, tmp_path):
        """Test list_tables on ZIP file with no XML files"""
        test_file = tmp_path / "test.zip"
        with zipfile.ZipFile(test_file, "w") as zf:
            zf.writestr("readme.txt", "No XML here")
            zf.writestr("data.json", '{"key": "value"}')

        source = ZIPXMLSource(str(test_file), tagname="item")
        tables = source.list_tables(str(test_file))
        assert isinstance(tables, list)
        assert len(tables) == 0
        source.close()


class TestFilesWithoutRecords:
    @pytest.mark.parametrize(
        ("documents", "expected"),
        [
            pytest.param([NO_RECORDS, _items(1, 2), _items(3)], ["1", "2", "3"], id="first"),
            pytest.param([_items(1), NO_RECORDS, _items(2, 3)], ["1", "2", "3"], id="middle"),
            pytest.param([_items(1), OTHER_TAG, _items(2)], ["1", "2"], id="other-tag"),
            pytest.param([NO_RECORDS, NO_RECORDS, OTHER_TAG, _items(1)], ["1"], id="several-first"),
            pytest.param([_items(1), NO_RECORDS, OTHER_TAG, NO_RECORDS, _items(2)], ["1", "2"], id="several-middle"),
            pytest.param([_items(1), NO_RECORDS], ["1"], id="last"),
            pytest.param([_items(1), NO_RECORDS, NO_RECORDS], ["1"], id="several-last"),
            pytest.param([_items(1), NO_RECORDS, _items(2), NO_RECORDS, _items(3)], ["1", "2", "3"], id="alternating"),
            pytest.param([NO_RECORDS, OTHER_TAG], [], id="all"),
        ],
    )
    def test_passed_over(self, tmp_path, documents, expected):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", *documents), tagname="item") as source:
            assert list(source) == expected
            with pytest.raises(StopIteration):
                source.read()

            source.reset()
            assert source.read_bulk(100) == expected
            assert source.read_bulk(100) == []

    def test_many_files(self, tmp_path):
        """The number of files without records in a row is not limited."""
        documents = [_items(1), *[NO_RECORDS] * 2000, _items(2)]
        with ZIPXMLSource(_archive(tmp_path / "test.zip", *documents), tagname="item") as source:
            assert list(source) == ["1", "2"]


class TestMissingTagname:
    @pytest.mark.parametrize("tagname", [None, ""])
    @pytest.mark.parametrize("on_error", ["raise", "skip", "warn"])
    def test_raises(self, tmp_path, tagname, on_error):
        archive = _archive(tmp_path / "test.zip", _items(1))
        with ZIPXMLSource(archive, tagname=tagname, options={"on_error": on_error}) as source:
            with pytest.raises(FormatParseError, match="tagname parameter is required"):
                source.read()
            with pytest.raises(FormatParseError, match="tagname parameter is required"):
                list(source)
            with pytest.raises(FormatParseError, match="tagname parameter is required"):
                source.read_bulk(10)

    def test_list_tables_does_not_need_it(self, tmp_path):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1), _items(2))) as source:
            assert source.list_tables() == ["0.xml", "1.xml"]

    def test_tagname_from_options(self, tmp_path):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1)), options={"tagname": "item"}) as source:
            assert list(source) == ["1"]


class TestOpenIterable:
    """``.zip`` names the ZIP codec, but this reader opens the archive itself."""

    @pytest.mark.filterwarnings("error")
    @pytest.mark.parametrize("name", ["test.zip", "TEST.ZIP", "test.xml.zip"])
    @pytest.mark.parametrize("codec", [None, "zip", "none"])
    def test_zip(self, tmp_path, name, codec):
        iterableargs = {"tagname": "item", "format": "zipxml"}
        if codec is not None:
            iterableargs["codec"] = codec
        with open_iterable(_archive(tmp_path / name, _items(1), _items(2, 3)), iterableargs=iterableargs) as source:
            assert isinstance(source, ZIPXMLSource)
            assert list(source) == ["1", "2", "3"]

    def test_format_argument(self, tmp_path):
        archive = _archive(tmp_path / "test.zip", _items(1), _items(2))
        with open_iterable(archive, format="zipxml", iterableargs={"tagname": "item"}) as source:
            assert list(source) == ["1", "2"]
            assert source.list_tables() == ["0.xml", "1.xml"]

    def test_zipxml_extension(self, tmp_path):
        archive = _archive(tmp_path / "test.zipxml", _items(1), _items(2))
        with open_iterable(archive, iterableargs={"tagname": "item"}) as source:
            assert list(source) == ["1", "2"]

    def test_convert(self, tmp_path):
        record = "<root><item><id>{}</id></item></root>"
        archive = _archive(tmp_path / "test.zip", record.format(1), record.format(2))
        target = tmp_path / "out.jsonl"
        convert(archive, str(target), iterableargs={"tagname": "item", "format": "zipxml"})
        with open_iterable(str(target)) as source:
            assert list(source) == [{"id": "1"}, {"id": "2"}]

    def test_other_formats_keep_the_codec(self, tmp_path):
        """One file of an archive can be read with the format of that file."""
        archive = _archive(tmp_path / "test.zip", _items(1), _items(2))
        iterableargs = {"tagname": "item", "format": "xml"}
        with open_iterable(archive, codecargs={"member": "1.xml"}, iterableargs=iterableargs) as source:
            assert list(source) == ["2"]


class TestPosition:
    """A loop goes on from the current position, as in the other readers."""

    def test_second_loop(self, tmp_path):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1), _items(2), _items(3)), tagname="item") as source:
            assert list(source) == ["1", "2", "3"]
            assert list(source) == []
            source.reset()
            assert list(source) == ["1", "2", "3"]

    @pytest.mark.parametrize("num", [0, 1, 2, 3, 4])
    def test_loop_after_read(self, tmp_path, num):
        expected = ["1", "2", "3", "4"]
        archive = _archive(tmp_path / "test.zip", _items(1, 2), _items(3), _items(4))
        with ZIPXMLSource(archive, tagname="item") as source:
            assert [source.read() for _ in range(num)] == expected[:num]
            assert list(source) == expected[num:]

    def test_loop_after_break(self, tmp_path):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1), _items(2), _items(3)), tagname="item") as source:
            for row in source:
                if row == "2":
                    break
            assert list(source) == ["3"]

    def test_closes_every_file(self, tmp_path):
        with ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1), _items(2)), tagname="item") as source:
            files = [source.current_file]
            iter(source)
            assert source.current_file is files[0]
            assert [source.read(), source.read()] == ["1", "2"]
            files.append(source.current_file)
            assert list(source) == []
            assert source.current_file is None
            assert [file.closed for file in files] == [True, True]

    def test_read_after_close(self, tmp_path):
        source = ZIPXMLSource(_archive(tmp_path / "test.zip", _items(1)), tagname="item")
        source.close()
        with pytest.raises(ValueError, match="closed"):
            source.read()

    def test_validation_hook(self, tmp_path):
        archive = _archive(tmp_path / "test.zip", _items(1), _items(2))
        with ZIPXMLSource(archive, tagname="item", options={"validation_hook": lambda row: f"<{row}>"}) as source:
            assert list(source) == ["<1>", "<2>"]

    def test_read_ahead(self, tmp_path):
        archive = _archive(tmp_path / "test.zip", _items(1), _items(2))
        with ZIPXMLSource(archive, tagname="item", options={"read_ahead": True}) as source:
            assert next(iter(source)) == "1"
            source.reset()
            assert list(source) == ["1", "2"]


class TestArchiveFiles:
    """Which files of the archive are read."""

    def test_directories(self, tmp_path):
        archive = _named_archive(
            tmp_path / "test.zip",
            ("data/", ""),
            ("data/a.xml", _items(1)),
            ("data/empty.xml/", ""),
            ("data/b.xml", _items(2)),
            ("other/", ""),
        )
        assert _read(archive) == ["1", "2"]

    @pytest.mark.parametrize(
        "members",
        [
            pytest.param([], id="nothing"),
            pytest.param([("data/", ""), ("data/more/", "")], id="directories"),
            pytest.param([("readme.txt", "hello")], id="text"),
        ],
    )
    def test_without_xml_files(self, tmp_path, members):
        with ZIPXMLSource(_named_archive(tmp_path / "test.zip", *members), tagname="item") as source:
            assert list(source) == []
            with pytest.raises(StopIteration):
                source.read()
            source.reset()
            assert source.read_bulk(10) == []
            assert source.iterfile() is False
            assert source.list_tables() == []

    @pytest.mark.parametrize(
        ("name", "content"),
        [
            pytest.param("readme.txt", "hello", id="text"),
            pytest.param("table.csv", "a,b\n1,<item>9</item>\n", id="tag-inside"),
            pytest.param(".gitkeep", "", id="empty"),
            pytest.param("blank.txt", " \n" * 5000, id="blank"),
            pytest.param("image.png", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", id="binary"),
            pytest.param("__MACOSX/._a.xml", b"\0\x05\x16\x07\0\x02\0\0Mac OS X", id="macos"),
        ],
    )
    def test_other_files_are_passed_over(self, tmp_path, name, content):
        archive = _named_archive(
            tmp_path / "test.zip", (name, content), ("a.xml", _items(1)), (f"{name}.2", content), ("b.xml", _items(2))
        )
        assert _read(archive) == ["1", "2"]
        with ZIPXMLSource(archive, tagname="item") as source:
            assert source.list_tables() == ["a.xml", "b.xml"]

    @pytest.mark.parametrize("name", ["a.rdf", "a", "a.xml.bak", "a.XML"])
    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(_items(1).encode(), id="plain"),
            pytest.param(b'<?xml version="1.0"?>\n<!-- comment -->' + _items(1).encode(), id="declaration"),
            pytest.param(_items(1).encode("utf-8-sig"), id="utf-8-bom"),
            pytest.param(_items(1).encode("utf-16"), id="utf-16"),
            pytest.param(_items(1).encode("utf-32-be"), id="utf-32"),
            pytest.param(b"\n" * 10000 + _items(1).encode(), id="blank-lines"),
        ],
    )
    def test_xml_files_with_other_names(self, tmp_path, name, content):
        """XML files are not lost because of their name."""
        archive = _named_archive(tmp_path / "test.zip", ("0.xml", _items(0)), (name, content), ("z.xml", _items(2)))
        assert _read(archive) == ["0", "1", "2"]
        with ZIPXMLSource(archive, tagname="item") as source:
            assert source.list_tables() == ["0.xml", name, "z.xml"]

    @pytest.mark.parametrize("content", ["", "hello"])
    def test_xml_name_without_xml_content(self, tmp_path, content):
        archive = _named_archive(tmp_path / "test.zip", ("a.xml", _items(1)), ("b.xml", content), ("c.xml", _items(2)))
        with ZIPXMLSource(archive, tagname="item") as source:
            assert source.read() == "1"
            with pytest.raises(FormatParseError, match="b.xml"):
                source.read()
            assert source.list_tables() == ["a.xml", "b.xml", "c.xml"]
        assert _read(archive, on_error="skip") == ["1", "2"]
