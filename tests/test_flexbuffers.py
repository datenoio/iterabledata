"""FlexBuffers reader/writer backed by the module in the ``flatbuffers`` package."""

import datetime

import pytest

from iterable import open_iterable
from iterable.exceptions import FormatParseError, WriteError

flexbuffers = pytest.importorskip("flatbuffers.flexbuffers")

ROWS = [
    {"id": 1, "name": "имя", "price": 0.1, "missing": None, "ok": True},
    {"id": -2, "tags": ["a", {"k": 1}, []], "nested": {"x": {"y": 2}}},
]


@pytest.mark.parametrize("name", ["rows.flexbuf", "rows.flexbuffers", "rows.flexbuf.gz"])
def test_all_records_are_read_back(tmp_path, name):
    path = str(tmp_path / name)
    with open_iterable(path, mode="w") as dest:
        dest.write(ROWS[0])
        dest.write_bulk(ROWS[1:] * 3)
    with open_iterable(path) as source:
        assert list(source) == ROWS[:1] + ROWS[1:] * 3
        source.reset()
        assert source.read() == ROWS[0]


def test_output_is_one_standard_vector(tmp_path):
    path = tmp_path / "rows.flexbuf"
    with open_iterable(str(path), mode="w") as dest:
        dest.write_bulk(ROWS)
    assert flexbuffers.Loads(path.read_bytes()) == ROWS


@pytest.mark.parametrize(
    ("value", "expected"), [({"a": 1}, [{"a": 1}]), ([1, {"b": 2}], [{"value": 1}, {"b": 2}]), (5, [{"value": 5}])]
)
def test_reads_files_of_other_tools(tmp_path, value, expected):
    path = tmp_path / "one.flexbuf"
    path.write_bytes(flexbuffers.Dumps(value))
    with open_iterable(str(path)) as source:
        assert list(source) == expected


def test_no_records(tmp_path):
    path = tmp_path / "none.flexbuf"
    with open_iterable(str(path), mode="w"):
        pass
    assert flexbuffers.Loads(path.read_bytes()) == []
    with open_iterable(str(path)) as source:
        assert list(source) == []


def test_malformed_content_follows_error_policy(tmp_path):
    path = tmp_path / "broken.flexbuf"
    path.write_bytes(b"garbage garbage garbage")
    with pytest.raises(FormatParseError):
        open_iterable(str(path))
    with open_iterable(str(path), iterableargs={"on_error": "skip"}) as source:
        assert list(source) == []


def test_unsupported_value_names_the_type(tmp_path):
    dest = open_iterable(str(tmp_path / "bad.flexbuf"), mode="w")
    dest.write({"day": datetime.date(2027, 1, 1)})
    with pytest.raises(WriteError, match="datetime.date"):
        dest.close()
