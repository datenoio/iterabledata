import gzip

import pytest

from iterable import open_iterable
from iterable.datatypes.capnp import CapnpIterable
from iterable.exceptions import FormatParseError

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


SCHEMA = """@0xbf5147cbbecf40c1;
struct Person {
  id @0 :UInt32;
  name @1 :Text;
  photo @2 :Data;
}
"""
# Packing stores runs of zero bytes, and of bytes that are not zero, in two special ways.
PHOTOS = [b"", bytes(5000), bytes(range(1, 256)) * 20, b"\0\1" * 300]
ROWS = [{"id": i, "name": f"name{i}", "photo": photo} for i, photo in enumerate(PHOTOS)]


@pytest.fixture(scope="session")
def schema_file(tmp_path_factory):
    """One file for all tests: pycapnp aborts when it loads a schema ID again from another path."""
    path = tmp_path_factory.mktemp("capnp") / "person.capnp"
    path.write_text(SCHEMA)
    return str(path)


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
