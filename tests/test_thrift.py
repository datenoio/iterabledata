import gzip
import math
from decimal import Decimal

import pytest

from iterable import open_iterable
from iterable.convert import convert
from iterable.datatypes.thrift import ThriftIterable
from iterable.exceptions import FormatParseError, WriteError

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


class Struct:
    """What the Thrift compiler generates, with the fields taken from ``thrift_spec``."""

    thrift_spec = ()

    def __init__(self, **values):
        for field in filter(None, self.thrift_spec):
            setattr(self, field[2], values.get(field[2], field[4]))

    def read(self, iprot):
        iprot.readStruct(self, self.thrift_spec)

    def write(self, oprot):
        oprot.writeStruct(self, self.thrift_spec)

    def __eq__(self, other):
        return isinstance(other, self.__class__) and self.__dict__ == other.__dict__


class Address(Struct):
    pass


class OtherAddress(Struct):
    pass


class Customer(Struct):
    pass


class SlotsPerson:
    """What the Thrift compiler generates with the option ``slots``."""

    __slots__ = ("id", "name")

    def __init__(self, id=None, name=None):
        self.id = id
        self.name = name

    read = Person.read
    write = Person.write


class FrozenAddress:
    """What the Thrift compiler generates for a struct with the annotation ``python.immutable``."""

    def __init__(self, city=None, lat=None):
        super().__setattr__("city", city)
        super().__setattr__("lat", lat)

    def __setattr__(self, *args):
        raise TypeError("can't modify immutable instance")

    @classmethod
    def read(cls, iprot):
        return iprot.readStruct(cls, cls.thrift_spec, True)

    def write(self, oprot):
        oprot.writeStruct(self, self.thrift_spec)


class Trip(Struct):
    pass


if HAS_THRIFT:
    Address.thrift_spec = (
        None,
        (1, TType.STRING, "city", "UTF8", None),
        (2, TType.DOUBLE, "lat", None, None),
    )
    FrozenAddress.thrift_spec = Address.thrift_spec
    Trip.thrift_spec = (
        None,
        (1, TType.STRUCT, "start", [FrozenAddress, FrozenAddress.thrift_spec], None),
        (2, TType.LIST, "stops", (TType.STRUCT, [FrozenAddress, FrozenAddress.thrift_spec], True), None),
    )
    OtherAddress.thrift_spec = (*Address.thrift_spec, (3, TType.STRING, "street", "UTF8", None))
    Customer.thrift_spec = (
        None,
        (1, TType.I32, "id", None, None),
        (2, TType.STRING, "name", "UTF8", None),
        (3, TType.BOOL, "active", None, None),
        (4, TType.DOUBLE, "score", None, None),
        (5, TType.STRING, "raw", "BINARY", None),
        (6, TType.STRUCT, "address", [Address, Address.thrift_spec], None),
        (7, TType.LIST, "tags", (TType.STRING, "UTF8", False), None),
        (8, TType.LIST, "places", (TType.STRUCT, [Address, Address.thrift_spec], False), None),
        (9, TType.SET, "codes", (TType.I32, None, False), None),
        (10, TType.MAP, "counts", (TType.STRING, "UTF8", TType.I64, None, False), None),
        (11, TType.LIST, "answers", (TType.BOOL, None, False), None),
        (12, TType.I32, "level", None, 5),
    )


def _write(path, *records, struct_class=Customer, **options):
    with open_iterable(str(path), mode="w", iterableargs={"struct_class": struct_class, **options}) as dest:
        dest.write_bulk(list(records))


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
@pytest.mark.parametrize("method", ["write", "write_bulk"])
@pytest.mark.parametrize("field", ["nope", "read", "write", "__dict__"])
def test_unknown_field_raises(tmp_path, method, field):
    """The methods and attributes of a struct are not fields."""
    path = tmp_path / "people.thrift"
    record = {"id": 1, "name": "x", field: "lost"}
    with open_iterable(str(path), mode="w", iterableargs={"struct_class": Person}) as dest:
        dest.write(ROWS[0])
        with pytest.raises(WriteError, match=field) as excinfo:
            if method == "write":
                dest.write(record)
            else:
                dest.write_bulk([ROWS[1], record])
    assert excinfo.value.error_code == "UNKNOWN_OUTPUT_FIELDS"
    assert excinfo.value.filename == str(path)
    # A batch that raises leaves nothing in the file.
    assert _read(path) == ROWS[:1]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_unknown_field_can_be_ignored(tmp_path):
    path = tmp_path / "people.thrift"
    _write(path, {**ROWS[1], "nope": 1, "write": 2}, struct_class=Person, extra_fields="ignore")
    assert _read(path) == ROWS[1:2]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_convert_to_thrift(tmp_path):
    source = tmp_path / "people.jsonl"
    path = tmp_path / "people.thrift"
    source.write_text('{"id": 0, "name": "name0"}\n{"id": 1, "name": "x", "nope": "lost"}\n')
    with pytest.raises(WriteError, match="nope"):
        convert(str(source), str(path), toiterableargs={"struct_class": Person})
    convert(str(source), str(path), toiterableargs={"struct_class": Person}, extra_fields="ignore")
    assert _read(path) == [{"id": 0, "name": "name0"}, {"id": 1, "name": "x"}]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_all_types_round_trip(tmp_path):
    path = tmp_path / "customers.thrift"
    record = {
        "id": -(2**31),
        "name": "Zoë",
        "active": False,
        "score": 0.1,
        "raw": b"\x00\xff",
        "address": Address(city="Paris", lat=48.85),
        "tags": ["a", "b"],
        "places": [Address(city="Rome"), Address()],
        "codes": {1, 2},
        "counts": {"a": 2**40},
        "answers": [True, False],
        "level": 7,
    }
    unset = dict.fromkeys(record)
    _write(path, record, {}, {**unset, "level": 1})
    assert _read(path, struct_class=Customer) == [record, {**unset, "level": 5}, {**unset, "level": 1}]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("active", 1, True),
        ("score", 2, 2.0),
        ("score", Decimal("0.1"), 0.1),
        ("raw", bytearray(b"x"), b"x"),
        ("tags", ("a", "b"), ["a", "b"]),
        ("tags", [], []),
        ("codes", [2, 1], {1, 2}),
        ("name", "x" * 17_000_000, "x" * 17_000_000),  # longer than the limit of the library
    ],
    ids=lambda value: repr(value)[:20],
)
def test_equal_values_are_written(tmp_path, field, value, expected):
    path = tmp_path / "customers.thrift"
    _write(path, {field: value})
    (row,) = _read(path, struct_class=Customer)
    assert row[field] == expected
    assert type(row[field]) is type(expected)


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_nan_is_written(tmp_path):
    path = tmp_path / "customers.thrift"
    _write(path, {"score": math.nan, "address": Address(lat=math.nan)})
    (row,) = _read(path, struct_class=Customer)
    assert math.isnan(row["score"])
    assert math.isnan(row["address"].lat)


def _changed_address():
    address = Address(city="Rome")
    address.street = "lost"
    return address


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        # The library cannot encode these.
        ("id", "1", "'id'"),
        ("id", 2.5, "'id'"),
        ("id", 2**31, "'id'"),
        ("name", 1, "'name'"),
        ("name", b"x", "'name'"),
        ("score", "1.5", "'score'"),
        ("raw", "text", "'raw'"),
        ("counts", {"a": "b"}, "'counts'"),
        ("tags", ["a", None], "'tags'"),
        # It wrote these, but as another value.
        ("active", "false", "read as True"),
        ("active", 2, "read as True"),
        ("score", 2**53 + 1, "read as 9007199254740992.0"),
        ("tags", "abc", r"read as \['a', 'b', 'c'\]"),
        ("tags", {"a": 1}, r"read as \['a'\]"),
        ("codes", [1, 1], r"read as \{1\}"),
        ("answers", [True, None], r"read as \[True, False\]"),
        ("level", None, "read as 5"),
    ],
)
def test_value_that_does_not_fit_raises(tmp_path, field, value, message):
    path = tmp_path / "customers.thrift"
    with pytest.raises(WriteError, match=message) as excinfo:
        _write(path, {"id": 1, field: value})
    assert excinfo.value.error_code == "INVALID_VALUE"
    assert path.read_bytes() == b""


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
@pytest.mark.parametrize(
    ("field", "make_value", "message"),
    [
        ("address", lambda: {"city": "Rome"}, "'address'.*not a dict"),
        ("places", lambda: [Address(city="Rome"), {"city": "Paris"}], "'places'.*not a dict"),
        ("address", lambda: "Rome", "'address'"),
        ("address", lambda: Address(city="Rome", lat="north"), r"'address\.lat'"),
        ("places", lambda: [Address(city=1)], r"'places\.city'"),
        ("places", lambda: [None], "'places'"),
        ("address", lambda: OtherAddress(city="Rome", street="lost"), "'address'"),
        ("places", lambda: [_changed_address()], "'places'"),
    ],
)
def test_nested_struct_that_does_not_fit_raises(tmp_path, field, make_value, message):
    path = tmp_path / "customers.thrift"
    with pytest.raises(WriteError, match=message):
        _write(path, {"id": 1, field: make_value()})
    assert path.read_bytes() == b""


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_missing_field_without_default_raises(tmp_path):
    """``Person`` writes ``name`` always, as a generated class does for a required field."""
    with pytest.raises(WriteError, match="'name'"):
        _write(tmp_path / "people.thrift", {"id": 1}, struct_class=Person)


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_struct_with_slots(tmp_path):
    path = tmp_path / "people.thrift"
    _write(path, *ROWS, struct_class=SlotsPerson)
    assert _read(path, struct_class=SlotsPerson) == ROWS
    with pytest.raises(WriteError, match="nope"):
        _write(path, {"id": 1, "nope": 1}, struct_class=SlotsPerson)


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_immutable_struct_is_read(tmp_path):
    """Its ``read()`` is a class method that returns a new struct; the fields were all None."""
    path = tmp_path / "addresses.thrift"
    rows = [{"city": "Rome", "lat": 41.9}, {"city": "Paris", "lat": None}]
    _write(path, *rows, struct_class=Address)
    assert _read(path, struct_class=FrozenAddress) == rows

    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(FormatParseError):
        _read(path, struct_class=FrozenAddress)
    assert _read(path, struct_class=FrozenAddress, on_error="skip") == rows[:1]


@pytest.mark.skipif(not HAS_THRIFT, reason="Thrift library not available")
def test_nested_immutable_structs_round_trip(tmp_path):
    path = tmp_path / "trips.thrift"
    _write(path, {"start": FrozenAddress(city="Rome"), "stops": [FrozenAddress(city="Paris")]}, struct_class=Trip)
    (row,) = _read(path, struct_class=Trip)
    assert row["start"].city == "Rome"
    assert [stop.city for stop in row["stops"]] == ["Paris"]
