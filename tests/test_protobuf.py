import gzip
import io

import pytest

from iterable import open_iterable
from iterable.datatypes import ProtobufIterable
from iterable.exceptions import FormatParseError

# Note: Protocol Buffers requires a message class definition
# This test will be skipped if protobuf is not available


class TestProtobuf:
    def test_id(self):
        try:
            datatype_id = ProtobufIterable.id()
            assert datatype_id == "protobuf"
        except ImportError:
            pytest.skip("Protocol Buffers support requires protobuf package")

    def test_flatonly(self):
        try:
            flag = ProtobufIterable.is_flatonly()
            assert not flag
        except ImportError:
            pytest.skip("Protocol Buffers support requires protobuf package")

    def test_requires_message_class(self):
        try:
            with pytest.raises(ValueError):
                ProtobufIterable("test.pb", mode="r")
        except ImportError:
            pytest.skip("Protocol Buffers support requires protobuf package")


@pytest.fixture
def mixin():
    """A message class of the protobuf package with two string fields, ``name`` and ``root``."""
    return pytest.importorskip("google.protobuf.api_pb2").Mixin


# One short message, one with a 2-byte length, an empty one and a short one.
RECORDS = [{"name": "a"}, {"name": "b" * 200, "root": "r"}, {}, {"name": "c"}]


def write_file(path, message_class, records, **options):
    with open_iterable(str(path), mode="w", iterableargs={"message_class": message_class, **options}) as dest:
        dest.write_bulk(records)
    return path.read_bytes()


def read_file(path, message_class, **options):
    with open_iterable(str(path), iterableargs={"message_class": message_class, **options}) as source:
        return list(source)


def read_bytes(data, message_class, **options):
    return list(ProtobufIterable(stream=io.BytesIO(data), message_class=message_class, options=options))


class TestProtobufFraming:
    @pytest.mark.parametrize("suffix", [".pb", ".pb.gz"])
    def test_round_trip(self, mixin, tmp_path, suffix):
        # The message is 2 bytes longer than a name of up to 127 bytes, and 3 or 4 bytes longer after that.
        records = [{"name": "x" * size} for size in (1, 125, 126, 127, 128, 300, 16380, 16384, 3_000_000)]
        path = tmp_path / f"data{suffix}"
        write_file(path, mixin, records)
        assert read_file(path, mixin) == records

    def test_empty_message_is_a_record(self, mixin, tmp_path):
        path = tmp_path / "data.pb"
        write_file(path, mixin, RECORDS)
        assert read_file(path, mixin) == RECORDS

    def test_reset_reads_again(self, mixin, tmp_path):
        path = tmp_path / "data.pb"
        write_file(path, mixin, RECORDS)
        with open_iterable(str(path), iterableargs={"message_class": mixin}) as source:
            assert source.read_bulk(2) == RECORDS[:2]
            source.reset()
            assert source.read_bulk(10) == RECORDS

    def test_length_is_a_varint(self, mixin, tmp_path):
        # 300 is AC 02 in the encoding guide of Protocol Buffers.
        message = b"\x0a\xa9\x02" + b"x" * 297
        data = b"\x03\x0a\x01a" + b"\xac\x02" + message
        records = [{"name": "a"}, {"name": "x" * 297}]
        assert read_bytes(data, mixin) == records
        assert write_file(tmp_path / "data.pb", mixin, records) == data

    def test_compatible_with_protobuf_package(self, mixin, tmp_path):
        proto = pytest.importorskip("google.protobuf.proto")
        if not hasattr(proto, "serialize_length_prefixed"):
            pytest.skip("this protobuf version has no length-prefixed functions")
        expected = io.BytesIO()
        for record in RECORDS:
            proto.serialize_length_prefixed(mixin(**record), expected)
        assert write_file(tmp_path / "data.pb", mixin, RECORDS) == expected.getvalue()
        assert read_bytes(expected.getvalue(), mixin) == RECORDS

    def test_stream_with_short_reads(self, mixin, tmp_path):
        class ShortReads(io.BytesIO):
            def read(self, size=-1):
                return super().read(min(size, 7))

        data = write_file(tmp_path / "data.pb", mixin, RECORDS)
        assert list(ProtobufIterable(stream=ShortReads(data), message_class=mixin)) == RECORDS


class TestProtobufFixed32:
    """Files of iterabledata 1.3.0 and earlier: 4-byte little-endian lengths."""

    @staticmethod
    def old_file(mixin, records):
        messages = [mixin(**record).SerializeToString() for record in records]
        return b"".join(len(message).to_bytes(4, "little") + message for message in messages)

    def test_read_and_write(self, mixin, tmp_path):
        path = tmp_path / "old.pb"
        data = self.old_file(mixin, RECORDS)
        assert write_file(path, mixin, RECORDS, length_prefix="fixed32") == data
        assert read_file(path, mixin, length_prefix="fixed32") == RECORDS

    @pytest.mark.parametrize("size", [1, 120, 200, 1000])
    def test_error_names_the_option(self, mixin, size):
        with pytest.raises(FormatParseError, match="length_prefix='fixed32'"):
            read_bytes(self.old_file(mixin, [{"name": "x" * size}, {"name": "b"}]), mixin)

    def test_cut_at_every_byte(self, mixin):
        check_every_cut(mixin, RECORDS, self.old_file, length_prefix="fixed32")

    def test_invalid_option(self, mixin):
        with pytest.raises(ValueError, match="length_prefix"):
            read_bytes(b"", mixin, length_prefix="fixed64")


def check_every_cut(mixin, records, build, **options):
    data = build(mixin, records)
    # Number of complete messages by the size of the file that ends after them.
    complete = {len(build(mixin, records[:count])): count for count in range(len(records) + 1)}
    count = 0
    for cut in range(len(data) + 1):
        count = complete.get(cut, count)
        if cut in complete:
            # Nothing shows that messages are missing.
            assert read_bytes(data[:cut], mixin, **options) == records[:count]
            continue
        with pytest.raises(FormatParseError) as error:
            read_bytes(data[:cut], mixin, **options)
        assert error.value.row_number == count + 1
        for policy in ("skip", "warn"):
            if policy == "warn":
                with pytest.warns(UserWarning):
                    rows = read_bytes(data[:cut], mixin, on_error=policy, **options)
            else:
                rows = read_bytes(data[:cut], mixin, on_error=policy, **options)
            assert rows == records[:count]


class TestProtobufDamagedFiles:
    @staticmethod
    def build(mixin, records):
        out = io.BytesIO()
        ProtobufIterable(stream=out, mode="w", message_class=mixin).write_bulk(records)
        return out.getvalue()

    def test_cut_at_every_byte(self, mixin):
        check_every_cut(mixin, RECORDS, self.build)

    def test_gzip_file_cut_at_every_byte(self, mixin, tmp_path):
        data = gzip.compress(self.build(mixin, RECORDS))
        path = tmp_path / "data.pb.gz"
        # A single byte is not recognized as gzip data.
        for cut in range(2, len(data)):
            path.write_bytes(data[:cut])
            with pytest.raises(FormatParseError):
                read_file(path, mixin)
            rows = read_file(path, mixin, on_error="skip")
            assert rows == RECORDS[: len(rows)]
        # Only the checksum is missing.
        assert rows == RECORDS

    @pytest.mark.parametrize(
        ("damaged", "reason"),
        [
            (b"\x03\x0a\x05a", "Error parsing message"),
            (b"\xff\xff\xff\xff\x07abc", "ends after 7 of the 2147483647 bytes"),
            (b"\xff\xff\xff\xff\x0fabc", "over the limit of 2 GiB"),
            (b"\xff\xff\xff\xff\xff\x01abc", "more than 5 bytes"),
        ],
    )
    def test_damaged_message(self, mixin, damaged, reason):
        data = self.build(mixin, RECORDS[:2]) + damaged + self.build(mixin, RECORDS[:1])
        with pytest.raises(FormatParseError, match=reason):
            read_bytes(data, mixin)
        assert read_bytes(data, mixin, on_error="skip") == RECORDS[:2]

    def test_value_that_cannot_be_converted(self):
        timestamp = pytest.importorskip("google.protobuf.timestamp_pb2").Timestamp
        message = timestamp(seconds=10**15).SerializeToString()
        data = bytes([len(message)]) + message
        with pytest.raises(FormatParseError, match="cannot be converted"):
            read_bytes(data, timestamp)
        assert read_bytes(data, timestamp, on_error="skip") == []
