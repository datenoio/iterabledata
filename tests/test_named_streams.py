"""Formats whose library opens files by name must not take the ``name`` of a stream for a path."""

import gzip
import io
import tarfile

import pytest

from iterable import open_iterable
from iterable.exceptions import ReadError
from iterable.helpers.streams import stream_path

RIGHT, WRONG = 111, 999


class TestStreamPath:
    def test_open_file(self, tmp_path):
        path = tmp_path / "m.txt"
        path.write_text("x")
        with open(path, "rb") as binary, open(path) as text, open(path, "rb", buffering=0) as raw:
            assert [stream_path(f) for f in (binary, text, raw)] == [str(path)] * 3

    def test_labels_are_not_paths(self, tmp_path, monkeypatch):
        """A file with the name of the stream exists, but the stream does not read it."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "m.txt").write_text("x")
        with tarfile.open("a.tar", "w") as tar:
            tar.add("m.txt")
        named = io.BytesIO(b"x")
        named.name = "m.txt"
        with tarfile.open("a.tar") as tar, gzip.open("m.txt", "rb") as compressed:
            assert stream_path(tar.extractfile("m.txt")) is None
            assert stream_path(compressed) is None
        assert stream_path(named) is None
        assert stream_path(None) is None

    def test_replaced_file(self, tmp_path):
        path = tmp_path / "m.txt"
        path.write_text("old")
        other = tmp_path / "other.txt"
        other.write_text("new")
        with open(path, "rb") as stream:
            try:
                other.replace(path)
            except PermissionError:
                pytest.skip("an open file cannot be replaced here")
            assert stream_path(stream) is None


def _write_hdf5(path, value):
    h5py = pytest.importorskip("h5py")
    with h5py.File(path, "w") as f:
        f["data"] = [value, value]


def _write_netcdf(path, value):
    netcdf4 = pytest.importorskip("netCDF4")
    with netcdf4.Dataset(path, "w") as dataset:
        dataset.createDimension("t", 2)
        dataset.createVariable("data", "i4", ("t",))[:] = [value, value]


def _write_cdf(path, value):
    pycdf = pytest.importorskip("spacepy.pycdf", exc_type=Exception)
    with pycdf.CDF(path, "") as cdf:
        cdf["data"] = [value, value]


def _write_dxf(path, value):
    ezdxf = pytest.importorskip("ezdxf")
    # R2000 files are not UTF-8: the encoding is in the header.
    document = ezdxf.new("R2000")
    for _ in range(2):
        document.modelspace().add_text(f"{value} é")
    document.saveas(path)


def _values(source):
    return [str(row.get("data", row.get("text"))) for row in source]


@pytest.fixture
def decoy(tmp_path, monkeypatch):
    """Write a document and go to a directory with other files that have the names of its streams."""
    monkeypatch.chdir(tmp_path)

    def prepare(name, write):
        (tmp_path / "data").mkdir()
        write(f"data/{name}", RIGHT)
        write(name, WRONG)
        with open(name, "rb") as f, open(f"{name}.gz", "wb") as copy:
            copy.write(f.read())
        with open(f"data/{name}", "rb") as f:
            return f.read()

    return prepare


def _source(kind, name, payload):
    """Path or stream that gives ``payload`` under ``name``."""
    if kind == "stream":
        stream = io.BytesIO(payload)
        stream.name = name
        return stream
    member = f"{name}.gz" if kind == "gz member" else name
    content = gzip.compress(payload) if kind == "gz member" else payload
    if kind == "gz file":
        with gzip.open(f"data/{name}.gz", "wb") as f:
            f.write(payload)
        return f"data/{name}.gz"
    with tarfile.open("a.tar", "w") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    return "a.tar"


KINDS = ["member", "gz member", "gz file", "stream"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("name", "format_id", "write", "expected"),
    [
        ("m.h5", "hdf5", _write_hdf5, [str(RIGHT)] * 2),
        ("m.nc", "netcdf", _write_netcdf, [str(RIGHT)] * 2),
        ("m.dxf", "dxf", _write_dxf, [f"{RIGHT} é"] * 2),
    ],
    ids=["hdf5", "netcdf", "dxf"],
)
def test_stream_is_read_not_the_file_of_that_name(decoy, kind, name, format_id, write, expected):
    source = _source(kind, name, decoy(name, write))
    with open_iterable(source, iterableargs={"format": format_id} if kind == "stream" else None) as rows:
        assert _values(rows) == expected
        rows.reset()
        assert _values(rows) == expected


@pytest.mark.parametrize("kind", KINDS)
def test_cdf_refuses_streams(decoy, kind):
    """The CDF library opens paths only."""
    source = _source(kind, "m.cdf", decoy("m.cdf", _write_cdf))
    with pytest.raises(ReadError, match="requires a filename or an open file"):
        with open_iterable(source, iterableargs={"format": "cdf"} if kind == "stream" else None) as rows:
            rows.read()


@pytest.mark.parametrize(
    ("name", "format_id", "write"),
    [("m.h5", "hdf5", _write_hdf5), ("m.nc", "netcdf", _write_netcdf), ("m.cdf", "cdf", _write_cdf)],
    ids=["hdf5", "netcdf", "cdf"],
)
def test_open_file_is_read(decoy, name, format_id, write):
    decoy(name, write)
    with open(f"data/{name}", "rb") as stream:
        with open_iterable(stream, iterableargs={"format": format_id}) as rows:
            assert _values(rows) == [str(RIGHT)] * 2
