"""An output keeps its old content until the first write, so an atomic pipeline can leave it as it was."""

import gzip
import io
import os

import pytest

from iterable import open_iterable
from iterable.codecs import GZIPCodec
from iterable.datatypes.jsonl import JSONLinesIterable
from iterable.helpers.output import commit_output, discard_output, open_output
from iterable.pipeline import pipeline

OLD = b"old content\n" * 1000
FEATURE = {"type": "Feature", "properties": {"name": "a"}, "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}}
ROW = {"id": "1", "name": "x"}

OUTPUTS = [
    pytest.param("csv", None, ROW, id="csv"),
    pytest.param("jsonl", None, ROW, id="jsonl"),
    pytest.param("json", None, ROW, id="json"),
    pytest.param("jsonld", None, ROW, id="jsonld"),
    pytest.param("czml", None, ROW, id="czml"),
    pytest.param("kml", "lxml", FEATURE, id="kml"),
    pytest.param("gml", "lxml", FEATURE, id="gml"),
    pytest.param("mbox", None, {"from": "a@example.com", "subject": "s", "body": "b"}, id="mbox"),
    pytest.param("npy", "numpy", {"a": 1.0}, id="npy"),
    pytest.param("flexbuf", "flatbuffers.flexbuffers", ROW, id="flexbuffers"),
    pytest.param("parquet", "pyarrow", ROW, id="parquet"),
    pytest.param("arrow", "pyarrow", ROW, id="arrow"),
    pytest.param("avro", "avro", ROW, id="avro"),
    pytest.param("csv.gz", None, ROW, id="gzip"),
    pytest.param("json.gz", None, ROW, id="json-gzip"),
    pytest.param("csv.bz2", None, ROW, id="bzip2"),
    pytest.param("csv.xz", None, ROW, id="lzma"),
    pytest.param("csv.zip", None, ROW, id="zip"),
    pytest.param("csv.zst", "zstandard", ROW, id="zstd"),
    pytest.param("csv.lz4", "lz4", ROW, id="lz4"),
    pytest.param("csv.br", "brotli_file", ROW, id="brotli"),
    pytest.param("csv.snappy", "snappy", ROW, id="snappy"),
    pytest.param("csv.lzo", "lzo", ROW, id="lzo"),
]

# Reading this one needs a schema
PAIMON_ROW = pytest.param("row", "zstandard", ROW, id="paimon_row")


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.jsonl"
    path.write_text('{"n": 1}\n{"n": 2}\n{"n": 3}\n', encoding="utf-8")
    return str(path)


def _run(source, path, row, *, fail, **options):
    def process(record, state):
        if fail and record["n"] == 3:
            raise RuntimeError("stop")
        return dict(row)

    with open_iterable(source) as rows, open_iterable(str(path), mode="w") as destination:
        return pipeline(rows, destination, process, **options)


@pytest.mark.parametrize("reset", [True, False])
@pytest.mark.parametrize(("ext", "module", "row"), [*OUTPUTS, PAIMON_ROW])
def test_failed_atomic_pipeline_keeps_the_old_file(source, tmp_path, ext, module, row, reset):
    if module:
        pytest.importorskip(module)
    path = tmp_path / f"out.{ext}"
    path.write_bytes(OLD)

    with pytest.raises(RuntimeError, match="stop"):
        _run(source, path, row, fail=True, atomic=True, reset_iterables=reset, batch_size=1)

    assert path.read_bytes() == OLD
    assert sorted(os.listdir(tmp_path)) == sorted(["source.jsonl", path.name])


@pytest.mark.parametrize(("ext", "module", "row"), [*OUTPUTS, PAIMON_ROW])
def test_failed_atomic_pipeline_leaves_no_new_file(source, tmp_path, ext, module, row):
    if module:
        pytest.importorskip(module)
    with pytest.raises(RuntimeError, match="stop"):
        _run(source, tmp_path / f"out.{ext}", row, fail=True, atomic=True, batch_size=1)
    assert os.listdir(tmp_path) == ["source.jsonl"]


@pytest.mark.parametrize("atomic", [True, False])
@pytest.mark.parametrize("reset", [True, False])
@pytest.mark.parametrize(("ext", "module", "row"), OUTPUTS)
def test_pipeline_replaces_the_old_file(source, tmp_path, ext, module, row, reset, atomic):
    """All rows are written once, with one header, and nothing of the old content is left."""
    if module:
        pytest.importorskip(module)
    path = tmp_path / f"out.{ext}"
    path.write_bytes(OLD)

    _run(source, path, row, fail=False, atomic=atomic, reset_iterables=reset)

    with open_iterable(str(path)) as result:
        assert len(list(result)) == 3
    assert OLD[:12] not in path.read_bytes()


@pytest.mark.parametrize(("ext", "module", "row"), [*OUTPUTS, PAIMON_ROW])
def test_closing_twice_does_not_change_the_file(tmp_path, ext, module, row):
    if module:
        pytest.importorskip(module)
    path = tmp_path / f"out.{ext}"
    destination = open_iterable(str(path), mode="w")
    destination.write_bulk([dict(row)])
    destination.close()
    content = path.read_bytes()
    destination.close()
    assert content
    assert path.read_bytes() == content


def test_csv_header_is_written_once_to_a_compressed_output(source, tmp_path):
    path = tmp_path / "out.csv.gz"
    with (
        open_iterable(source) as rows,
        open_iterable(str(path), mode="w", iterableargs={"keys": ["id", "name"]}) as destination,
    ):
        pipeline(rows, destination, lambda record, state: dict(ROW))
    assert gzip.decompress(path.read_bytes()).splitlines() == [b"id,name"] + [b"1,x"] * 3


def test_codec_with_its_own_stream_is_not_atomic(source, tmp_path):
    """The file name of such a codec is only a label: nothing is written there."""
    buffer = io.BytesIO()
    label = tmp_path / "label.jsonl.gz"
    destination = JSONLinesIterable(codec=GZIPCodec(filename=str(label), mode="wb", fileobj=buffer), mode="w")
    with open_iterable(source) as rows:
        pipeline(rows, destination, lambda record, state: record, atomic=True)
    destination.close()
    assert gzip.decompress(buffer.getvalue()).count(b"\n") == 3
    assert not label.exists()


@pytest.mark.parametrize("ext", ["csv", "csv.gz", "json"])
def test_output_that_is_closed_without_rows_replaces_the_file(tmp_path, ext):
    path = tmp_path / f"out.{ext}"
    path.write_bytes(OLD)
    destination = open_iterable(str(path), mode="w")
    assert path.read_bytes() == OLD
    destination.close()
    assert OLD[:12] not in path.read_bytes()


class TestOpenOutput:
    @pytest.fixture
    def path(self, tmp_path):
        path = tmp_path / "out.txt"
        path.write_bytes(OLD)
        return path

    @pytest.mark.parametrize(("mode", "data"), [("w", "é\n"), ("wb", "é\n".encode())])
    def test_first_write_empties_the_file(self, path, mode, data):
        with open_output(str(path), mode, encoding="utf-8" if mode == "w" else None, newline=None) as output:
            assert (output.mode, output.name, output.writable()) == (mode, str(path), True)
            output.write(data)
            assert path.read_bytes() == OLD  # Still in the buffer
            output.flush()
            assert path.read_text(encoding="utf-8") == "é\n"

    def test_close_without_a_write_empties_the_file(self, path):
        open_output(str(path), "wb").close()
        assert path.read_bytes() == b""

    def test_descriptor_and_commit_empty_the_file(self, path):
        with open_output(str(path), "wb") as output:
            os.write(output.fileno(), b"raw")
        assert path.read_bytes() == b"raw"
        path.write_bytes(OLD)
        with open_output(str(path), "wb") as output:
            commit_output(output)
            assert path.read_bytes() == b""

    def test_discard(self, path, tmp_path):
        output = open_output(str(path), "w")
        output.write("lost")
        assert discard_output(output)
        output.close()
        assert path.read_bytes() == OLD

        new = tmp_path / "new.txt"
        output = open_output(str(new), "w")
        output.write("lost")
        assert new.exists()
        assert discard_output(output)
        output.close()
        assert not new.exists()

    @pytest.mark.parametrize("codec", [None, GZIPCodec])
    def test_opening_without_an_encoding_keeps_the_file(self, path, codec):
        """Python 3.10 asks for the file descriptor to find the encoding."""
        source = {"codec": codec(str(path), mode="wb")} if codec else {"filename": str(path)}
        output = JSONLinesIterable(**source, mode="w", encoding=None)
        assert path.read_bytes() == OLD
        output._discard_output()
        assert path.read_bytes() == OLD

    def test_discard_after_a_write_is_too_late(self, path):
        with open_output(str(path), "wb") as output:
            output.write(b"new")
            output.flush()
            assert not discard_output(output)
        assert path.read_bytes() == b"new"

    def test_what_another_writer_put_there_is_kept(self, path):
        """Libraries such as GDAL open the path themselves."""
        output = open_output(str(path), "wb")
        path.write_bytes(b"written by path")
        output.close()
        assert path.read_bytes() == b"written by path"

    def test_other_streams_are_left_alone(self, path):
        commit_output(io.BytesIO(b"x"))
        assert not discard_output(io.BytesIO(b"x"))
        assert not discard_output(None)
        with open_output(str(path), "rb") as existing:
            assert existing.read() == OLD
        with pytest.raises(FileNotFoundError):
            open_output(str(path.parent / "no" / "out"), "w")


@pytest.mark.parametrize("ext", ["csv", "csv.gz"])
def test_atomic_pipeline_that_cannot_start_keeps_the_old_file(source, tmp_path, monkeypatch, ext):
    path = tmp_path / f"out.{ext}"
    path.write_bytes(OLD)

    def fail(*args):
        raise PermissionError("no staging directory")

    monkeypatch.setattr("iterable.pipeline.core._prepare_atomic_target", fail)
    with pytest.raises(PermissionError, match="staging"):
        _run(source, path, ROW, fail=False, atomic=True)
    assert path.read_bytes() == OLD
