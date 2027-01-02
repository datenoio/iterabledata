import gzip

import pytest

from iterable import open_iterable
from iterable.datatypes.flatbuffers import FlatBuffersIterable
from iterable.exceptions import FormatParseError

try:
    import flatbuffers  # noqa: F401

    HAS_FLATBUFFERS = True
except ImportError:
    HAS_FLATBUFFERS = False


@pytest.mark.skipif(not HAS_FLATBUFFERS, reason="FlatBuffers library not available")
def test_flatbuffers_id():
    """Test FlatBuffers ID"""
    assert FlatBuffersIterable.id() == "flatbuffers"


@pytest.mark.skipif(not HAS_FLATBUFFERS, reason="FlatBuffers library not available")
def test_flatbuffers_flatonly():
    """Test FlatBuffers is not flat only"""
    assert not FlatBuffersIterable.is_flatonly()


@pytest.mark.skipif(not HAS_FLATBUFFERS, reason="FlatBuffers library not available")
def test_truncated_gzip_of_flatbuffers_raises(tmp_path):
    """The content is not decoded, so only an error while reading the file can be found."""
    path = tmp_path / "data.bin.gz"
    path.write_bytes(gzip.compress(bytes(range(200)))[:-12])
    with pytest.raises(FormatParseError):
        open_iterable(str(path), iterableargs={"format": "flatbuffers"})
    with open_iterable(str(path), iterableargs={"format": "flatbuffers", "on_error": "skip"}) as source:
        assert list(source) == []
