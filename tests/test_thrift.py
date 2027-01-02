import gzip

import pytest

from iterable import open_iterable
from iterable.datatypes.thrift import ThriftIterable
from iterable.exceptions import FormatParseError

try:
    from thrift.Thrift import TType

    HAS_THRIFT = True
except ImportError:
    HAS_THRIFT = False


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_thrift_id():
    """Test Thrift ID"""
    assert ThriftIterable.id() == "thrift"


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_thrift_flatonly():
    """Test Thrift is not flat only"""
    assert not ThriftIterable.is_flatonly()


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_thrift_requires_struct_class(tmp_path):
    """Test that Thrift requires struct_class"""
    path = tmp_path / "test.thrift"
    path.write_bytes(b"")
    with pytest.raises(ValueError, match="struct_class"):
        ThriftIterable(str(path), mode="r")


class Person:
    """What the Thrift compiler generates for ``struct Person { 1: i32 id, 2: string name }``."""

    def __init__(self, id=None, name=None):
        self.id = id
        self.name = name

    def read(self, iprot):
        iprot.readStructBegin()
        while True:
            (_, ftype, fid) = iprot.readFieldBegin()
            if ftype == TType.STOP:
                break
            if fid == 1 and ftype == TType.I32:
                self.id = iprot.readI32()
            elif fid == 2 and ftype == TType.STRING:
                self.name = iprot.readString()
            else:
                iprot.skip(ftype)
            iprot.readFieldEnd()
        iprot.readStructEnd()

    def write(self, oprot):
        oprot.writeStructBegin("Person")
        oprot.writeFieldBegin("id", TType.I32, 1)
        oprot.writeI32(self.id)
        oprot.writeFieldEnd()
        oprot.writeFieldBegin("name", TType.STRING, 2)
        oprot.writeString(self.name)
        oprot.writeFieldEnd()
        oprot.writeFieldStop()
        oprot.writeStructEnd()


ROWS = [{"id": i, "name": f"name{i}"} for i in range(4)]


def _read(path, **options):
    with open_iterable(str(path), iterableargs={"format": "thrift", "struct_class": Person, **options}) as source:
        return list(source)


@pytest.fixture
def thrift_data(tmp_path):
    path = tmp_path / "people.thrift"
    with ThriftIterable(str(path), mode="w", struct_class=Person) as dest:
        dest.write_bulk(ROWS)
    return path.read_bytes()


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
@pytest.mark.parametrize("suffix", ["", ".gz", ".bz2", ".xz"])
def test_thrift_round_trip(tmp_path, suffix):
    path = tmp_path / f"people.thrift{suffix}"
    with open_iterable(str(path), mode="w", iterableargs={"struct_class": Person}) as dest:
        dest.write_bulk(ROWS)

    assert _read(path) == ROWS


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_truncated_thrift_raises(tmp_path, thrift_data):
    """Every cut raises, except one between two structs: the format cannot show that."""
    path = tmp_path / "cut.thrift"
    size = len(thrift_data) // len(ROWS)
    for cut in range(len(thrift_data)):
        path.write_bytes(thrift_data[:cut])
        complete, rest = divmod(cut, size)
        if rest:
            with pytest.raises(FormatParseError) as excinfo:
                _read(path)
            assert excinfo.value.row_number == complete + 1
        assert _read(path, on_error="skip") == ROWS[:complete]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_damaged_thrift_warns(tmp_path, thrift_data):
    path = tmp_path / "damaged.thrift"
    path.write_bytes(thrift_data + b"not a struct")
    with pytest.warns(UserWarning, match="Parse error"):
        assert _read(path, on_error="warn") == ROWS


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_truncated_gzip_of_thrift_raises(tmp_path, thrift_data):
    path = tmp_path / "cut.thrift.gz"
    # Without compression the cut removes the last struct and the gzip trailer.
    path.write_bytes(gzip.compress(thrift_data, compresslevel=0)[:-12])
    with pytest.raises(FormatParseError):
        _read(path)
    assert _read(path, on_error="skip") == ROWS[:3]
