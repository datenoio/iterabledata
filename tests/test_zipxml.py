import zipfile

import pytest

pytest.importorskip("lxml", reason="lxml is required for ZIP-XML support")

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
