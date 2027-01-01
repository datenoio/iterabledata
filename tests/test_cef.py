import os

import pytest

from iterable import open_iterable
from iterable.datatypes import CEFIterable
from iterable.exceptions import WriteError


class TestCEF:
    def test_id(self):
        datatype_id = CEFIterable.id()
        assert datatype_id == "cef"

    def test_flatonly(self):
        flag = CEFIterable.is_flatonly()
        assert flag

    def test_has_totals(self):
        flag = CEFIterable.has_totals()
        assert flag

    def test_openclose(self):
        """Test basic open/close"""
        test_file = "testdata/test_cef.cef"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write("CEF:0|Vendor|Product|1.0|100|Event|5|src=1.2.3.4\n")

        iterable = CEFIterable(test_file)
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_read_one(self):
        """Test reading single CEF record"""
        test_file = "testdata/test_cef_read.cef"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write("CEF:0|Vendor|Product|1.0|100|Event|5|src=1.2.3.4\n")

        iterable = CEFIterable(test_file)
        record = iterable.read()
        assert isinstance(record, dict)
        assert "cef_version" in record or "device_vendor" in record
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_read_bulk(self):
        """Test reading bulk CEF records"""
        test_file = "testdata/test_cef_bulk.cef"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write("CEF:0|Vendor|Product|1.0|100|Event1|5|src=1.2.3.4\n")
            f.write("CEF:0|Vendor|Product|1.0|101|Event2|6|src=5.6.7.8\n")

        iterable = CEFIterable(test_file)
        chunk = iterable.read_bulk(2)
        assert isinstance(chunk, list)
        assert len(chunk) == 2
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_totals(self):
        """Test totals() method"""
        test_file = "testdata/test_cef_totals.cef"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write("CEF:0|Vendor|Product|1.0|100|Event|5|src=1.2.3.4\n")
            f.write("CEF:0|Vendor|Product|1.0|101|Event|6|src=5.6.7.8\n")

        iterable = CEFIterable(test_file)
        total = iterable.totals()
        assert total >= 2
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_reset(self):
        """Test reset functionality"""
        test_file = "testdata/test_cef_reset.cef"
        os.makedirs("testdata", exist_ok=True)
        with open(test_file, "w") as f:
            f.write("CEF:0|Vendor|Product|1.0|100|Event|5|src=1.2.3.4\n")

        iterable = CEFIterable(test_file)
        record1 = iterable.read()
        iterable.reset()
        record2 = iterable.read()
        assert record1 == record2
        iterable.close()

        if os.path.exists(test_file):
            os.unlink(test_file)

    def test_write(self):
        """Test writing CEF record"""
        test_file = "testdata/test_cef_write.cef"
        os.makedirs("testdata", exist_ok=True)

        iterable = CEFIterable(test_file, mode="w")
        record = {
            "cef_version": "0",
            "device_vendor": "Vendor",
            "device_product": "Product",
            "device_version": "1.0",
            "signature_id": "100",
            "name": "Test Event",
            "severity": "5",
            "extension": "src=1.2.3.4",
        }
        iterable.write(record)
        iterable.close()

        assert os.path.exists(test_file)

        if os.path.exists(test_file):
            os.unlink(test_file)


def _read(tmp_path, *lines):
    path = tmp_path / "in.cef"
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    with open_iterable(str(path)) as source:
        return list(source)


@pytest.mark.parametrize(
    ("extension", "fields"),
    [
        ("src=10.0.0.1 dst=2.1.2.2 spt=1232", {"src": "10.0.0.1", "dst": "2.1.2.2", "spt": "1232"}),
        ("msg=hello big world act=blocked", {"msg": "hello big world", "act": "blocked"}),
        (r"act=blocked a \= b dst=1.1.1.1", {"act": "blocked a = b", "dst": "1.1.1.1"}),
        (r"act=a \\ dst=1.1.1.1", {"act": "a \\", "dst": "1.1.1.1"}),
        ("act=blocked a | dst=1.1.1.1", {"act": "blocked a |", "dst": "1.1.1.1"}),
        (r"act=a \| b", {"act": "a | b"}),
        (
            r"msg=Detected.\nNo action.\r\tEnd path=C:\\new\\table",
            {"msg": "Detected.\nNo action.\r\tEnd", "path": r"C:\new\table"},
        ),
        ("request=http://x/?a=1&b=%20c src=1", {"request": "http://x/?a=1&b=%20c", "src": "1"}),
        ("fname= c6a1[0].x-y_z=q", {"fname": "", "c6a1[0].x-y_z": "q"}),
        ("", {}),
    ],
)
def test_extension_fields(tmp_path, extension, fields):
    row = _read(tmp_path, f"CEF:0|Security|threatmanager|1.0|100|worm stopped|10|{extension}")[0]
    header = ["0", "Security", "threatmanager", "1.0", "100", "worm stopped", "10"]
    assert list(row.values())[:7] == header
    assert dict(list(row.items())[7:]) == fields


def test_header_fields_are_unescaped(tmp_path):
    rows = _read(tmp_path, r"CEF:0|a\|b|c\\d|1|2|x = y|3|k=v", "CEF:0|a|b|c|d|e|5", "CEF:0|a")
    assert (rows[0]["device_vendor"], rows[0]["device_product"], rows[0]["name"]) == ("a|b", r"c\d", "x = y")
    assert rows[0]["k"] == "v"
    assert rows[1]["severity"] == "5"
    assert rows[2] == {"cef_version": "0", "device_vendor": "a"}


def test_values_read_back_as_written(tmp_path):
    text = 'a|b = c\\n "d" %41 \\ x=1 é'
    row = {"cef_version": "0", "device_vendor": text, "device_product": "p", "device_version": "1"}
    row |= {"signature_id": "s", "name": text, "severity": "5", "msg": f"{text}\n\r\tend", "cs1.x": text, "src": ""}
    path = tmp_path / "out.cef"
    with open_iterable(str(path), mode="w") as destination:
        destination.write_bulk([row, {**row, "msg": None, "severity": None}])
    with open_iterable(str(path)) as source:
        rows = list(source)
    assert rows[0] == row
    assert rows[1] == {key: value for key, value in row.items() if key != "msg"} | {"severity": "0"}


@pytest.mark.parametrize("row", [{"name": "a\nb"}, {"name": "a", "two words": "x"}, {"name": "a", "a=b": "x"}])
def test_what_cef_cannot_hold_is_an_error(tmp_path, row):
    with open_iterable(str(tmp_path / "out.cef"), mode="w") as destination, pytest.raises(WriteError, match="CEF"):
        destination.write(row)
