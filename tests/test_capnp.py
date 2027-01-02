import gzip
from pathlib import Path

import pytest

from iterable import open_iterable
from iterable.datatypes.capnp import CapnpIterable
from iterable.exceptions import FormatParseError, WriteError

try:
    import capnp

    HAS_CAPNP = True
except ImportError:
    HAS_CAPNP = False


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_capnp_id():
    """Test Cap'n Proto ID"""
    assert CapnpIterable.id() == "capnp"


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_capnp_flatonly():
    """Test Cap'n Proto is not flat only"""
    assert not CapnpIterable.is_flatonly()


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_capnp_requires_schema(tmp_path):
    """Test that Cap'n Proto requires schema"""
    path = tmp_path / "test.capnp"
    path.write_bytes(b"")
    with pytest.raises(ValueError, match="schema_file"):
        CapnpIterable(str(path), mode="r")


# Packing stores runs of zero bytes, and of bytes that are not zero, in two special ways.
PHOTOS = [b"", bytes(5000), bytes(range(1, 256)) * 20, b"\0\1" * 300]
ROWS = [{"id": i, "name": f"name{i}", "photo": photo} for i, photo in enumerate(PHOTOS)]


@pytest.fixture(scope="session")
def schema_file():
    """One file for all tests: pycapnp aborts when it loads a schema ID again from another path."""
    return str(Path(__file__).parent / "fixtures" / "person.capnp")


@pytest.fixture(params=["to_bytes_packed", "to_bytes"])
def messages(request, schema_file):
    """The messages of ``ROWS``, each as bytes, packed and not packed."""
    person = capnp.load(schema_file).Person
    return [getattr(person.new_message(**row), request.param)() for row in ROWS]


def _read(path, schema_file, **options):
    args = {"format": "capnp", "schema_file": schema_file, "schema_name": "Person", **options}
    with open_iterable(str(path), iterableargs=args) as source:
        return list(source)


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
@pytest.mark.parametrize("compress", [bytes, gzip.compress], ids=["plain", "gzip"])
def test_all_capnp_messages_are_read(tmp_path, schema_file, messages, compress):
    path = tmp_path / ("people.bin" if compress is bytes else "people.bin.gz")
    path.write_bytes(compress(b"".join(messages)))

    assert _read(path, schema_file) == ROWS


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_empty_capnp_file_has_no_records(tmp_path, schema_file):
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert _read(path, schema_file) == []


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_truncated_capnp_raises(tmp_path, schema_file, messages):
    """A cut near the start or the end of any message raises; the messages before it can be read."""
    path = tmp_path / "cut.bin"
    for count, message in enumerate(messages):
        before = b"".join(messages[:count])
        for cut in [cut for cut in range(1, len(message)) if cut < 30 or len(message) - cut < 10]:
            path.write_bytes(before + message[:cut])
            with pytest.raises(FormatParseError) as excinfo:
                _read(path, schema_file)
            assert excinfo.value.row_number == count + 1
            assert _read(path, schema_file, on_error="skip") == ROWS[:count]


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_file_that_is_not_capnp_warns(tmp_path, schema_file):
    path = tmp_path / "text.bin"
    path.write_bytes(b"this is a text file")
    with pytest.warns(UserWarning, match="Parse error"):
        assert _read(path, schema_file, on_error="warn") == []


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_truncated_gzip_of_capnp_raises(tmp_path, schema_file, messages):
    path = tmp_path / "cut.bin.gz"
    # Without compression the cut removes the end of the last message and the gzip trailer.
    path.write_bytes(gzip.compress(b"".join(messages), compresslevel=0)[:-20])
    with pytest.raises(FormatParseError):
        _read(path, schema_file)
    assert _read(path, schema_file, on_error="skip") == ROWS[:-1]


def _write(path, schema_file, records, schema_name="Person"):
    args = {"format": "capnp", "schema_file": schema_file, "schema_name": schema_name}
    with open_iterable(str(path), mode="w", iterableargs=args) as dest:
        dest.write(records[0])
        dest.write_bulk(records[1:])


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
@pytest.mark.parametrize("suffix", ["", ".gz", ".bz2", ".xz"])
def test_capnp_round_trip(tmp_path, schema_file, suffix):
    path = tmp_path / f"people.capnp{suffix}"
    _write(path, schema_file, ROWS)
    assert _read(path, schema_file) == ROWS


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_each_record_is_one_packed_message(tmp_path, schema_file):
    path = tmp_path / "people.capnp"
    _write(path, schema_file, ROWS)

    person = capnp.load(schema_file).Person
    assert path.read_bytes() == b"".join(person.new_message(**row).to_bytes_packed() for row in ROWS)


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_record_over_the_default_read_limit(tmp_path, schema_file):
    """pycapnp reads 64 MiB of a message by default."""
    path = tmp_path / "people.capnp"
    rows = [{"id": 1, "photo": bytes(65 * 2**20)}, {"id": 2}]
    _write(path, schema_file, rows)
    assert _read(path, schema_file) == rows


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_small_file_that_expands_raises(tmp_path, schema_file):
    """The pointers of a list can all point to the same data; the read limit ends such a message."""
    size = 2**20
    count = 1000
    words = [
        # Root struct: no data and two pointers; the second one (photos) is a list of pointers.
        (0 << 2) | (2 << 48),
        0,
        1 | (0 << 2) | (6 << 32) | (count << 35),
        *[1 | ((count - 1 - i) << 2) | (2 << 32) | (size << 35) for i in range(count)],
    ]
    content = b"".join(word.to_bytes(8, "little") for word in words) + bytes(size)
    header = (0).to_bytes(4, "little") + (len(content) // 8).to_bytes(4, "little")
    path = tmp_path / "bomb.capnp"
    path.write_bytes(header + content)
    with pytest.raises(FormatParseError) as excinfo:
        _read(path, schema_file, schema_name="Album")
    assert "traversal limit" in str(excinfo.value.__cause__)


ADDRESS = {"city": "Paris", "zip": 75001}


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
@pytest.mark.parametrize(
    "record",
    [
        {"color": "green", "score": 0.5},
        {"address": ADDRESS, "addresses": [ADDRESS, {"city": "", "zip": 0}]},
        {"addresses": [], "tags": ["a", "", "b"], "matrix": [[1, -2], [], [3]]},
        {"colors": ["green", "red"], "blobs": [b"\0\xff", b""]},
        {"size": {"width": -1, "height": 2}},
        {"contact": {"email": "a@example.com", "label": "home"}},
        {"contact": {"address": ADDRESS}},
        {"contact": {"none": None, "label": "no contact"}},
        {"payment": {"card": 2**64 - 1}},
        {"payment": {"cash": None}},
        {"payment": {"transfer": {"bank": "B", "days": 3}}},
        {"which": "a field with the name of a pycapnp method"},
    ],
    ids=lambda record: "-".join(record),
)
def test_capnp_nested_round_trip(tmp_path, schema_file, record):
    path = tmp_path / "orders.capnp"
    _write(path, schema_file, [record, {}, record], schema_name="Order")

    first, empty, last = _read(path, schema_file, schema_name="Order")
    assert first == last == {**empty, **record}


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_capnp_rows_can_be_written_again(tmp_path, schema_file):
    """A row that was read has lists, floats and enumerant names, whatever was written."""
    path = tmp_path / "orders.capnp"
    _write(path, schema_file, [{"tags": ("a", "b"), "score": 2, "color": 1}], schema_name="Order")
    rows = _read(path, schema_file, schema_name="Order")
    assert (rows[0]["tags"], rows[0]["score"], rows[0]["color"]) == (["a", "b"], 2.0, "green")

    copy = tmp_path / "copy.capnp"
    _write(copy, schema_file, rows, schema_name="Order")
    assert copy.read_bytes() == path.read_bytes()


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
@pytest.mark.parametrize(
    "record, message",
    [
        ({"nope": 1}, "no field 'nope'"),
        ({"address": {"nope": 1}}, "no field 'address.nope'"),
        ({"addresses": [ADDRESS, {"nope": 1}]}, r"no field 'addresses\[1\].nope'"),
        ({"which": None}, "'which' cannot hold None"),
        ({"score": None}, "'score' cannot hold None"),
        ({"address": None}, "'address' cannot hold None"),
        ({"address": {"city": None}}, "'address.city' cannot hold None"),
        ({"addresses": [None]}, r"'addresses\[0\]' cannot hold None"),
        ({"tags": ["a", None]}, r"'tags\[1\]' cannot hold None"),
        ({"tags": "ab"}, "'tags' cannot hold 'ab'"),
        ({"tags": {"city": "Paris"}}, "'tags' cannot hold"),
        ({"address": ["Paris"]}, "'address' cannot hold"),
        ({"which": ["a"]}, "'which' cannot hold"),
        ({"which": b"bytes"}, "'which' cannot hold"),
        ({"blobs": ["text"]}, r"'blobs\[0\]' cannot hold 'text'"),
        ({"matrix": [[1, 2**15]]}, r"'matrix\[0\]\[1\]' cannot hold 32768"),
        ({"address": {"zip": -1}}, "'address.zip' cannot hold -1"),
        ({"address": {"zip": 1.5}}, "'address.zip' cannot hold 1.5"),
        ({"score": 1e300}, r"'score' cannot hold 1e\+300"),
        ({"color": "blue"}, "'color' cannot hold 'blue'"),
        ({"color": 2}, "'color' cannot hold 2"),
        ({"size": {"width": 128}}, "'size.width' cannot hold 128"),
        ({"any": ADDRESS}, "'any' cannot hold"),
        ({"payment": {"cash": 5}}, "'payment.cash' cannot hold 5"),
        ({"payment": {"card": 1, "cash": None}}, "union payment holds one value, but the record has card, cash"),
        ({"contact": {"email": "a", "address": ADDRESS}}, "union contact holds one value"),
    ],
)
def test_capnp_value_outside_the_schema_raises(tmp_path, schema_file, record, message):
    """No value is lost, and the records before the error stay in the file."""
    path = tmp_path / "orders.capnp"
    with pytest.raises(WriteError, match=message):
        _write(path, schema_file, [{"tags": ["first"]}, record, {"tags": ["last"]}], schema_name="Order")
    assert [row["tags"] for row in _read(path, schema_file, schema_name="Order")] == [["first"]]


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
@pytest.mark.parametrize("photo", ["text", "dGV4dA=="])
def test_text_for_a_data_field_raises(tmp_path, schema_file, photo):
    """pycapnp 2.3 decodes it as base64, which changes or loses the text."""
    with pytest.raises(WriteError, match="'photo' cannot hold"):
        _write(tmp_path / "people.capnp", schema_file, [{"photo": photo}])


@pytest.mark.skipif(not HAS_CAPNP, reason="Cap'n Proto library not available")
def test_two_members_of_the_union_of_a_record_raise(tmp_path, schema_file):
    with pytest.raises(WriteError, match="union of the record holds one value, but the record has email, none"):
        _write(tmp_path / "c.capnp", schema_file, [{"email": "a", "none": None}], schema_name="Contact")
