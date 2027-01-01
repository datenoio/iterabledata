"""Closing a Snappy or LZO writer completes the file and raises errors of the inner file."""

import importlib
import io

import pytest
from fixdata import FIXTURES

from iterable import open_iterable
from iterable.convert import convert
from iterable.exceptions import WriteError

CODECS = {"snappy": ("snappycodec", "SnappyCodec"), "lzo": ("lzocodec", "LZOCodec")}


@pytest.fixture(params=sorted(CODECS))
def codec(request):
    """Extension, module and class of a codec whose library is installed."""
    pytest.importorskip(request.param)
    module_name, class_name = CODECS[request.param]
    module = importlib.import_module(f"iterable.codecs.{module_name}")
    return request.param, module, getattr(module, class_name)


@pytest.fixture(params=["write", "flush", "close"])
def failing_files(request, codec, monkeypatch):
    """Output files opened by the codec; the given method fails as on a full disk."""
    opened = []

    class FailingFile(io.FileIO):
        def write(self, data):
            # The LZO writer writes its header on opening; only later writes fail.
            if request.param == "write" and bytes(data) != b"ILZO1":
                raise OSError("disk full")
            return super().write(data)

        def flush(self):
            if request.param == "flush" and not self.closed:
                raise OSError("disk full")
            super().flush()

        def close(self):
            was_open = not self.closed
            super().close()
            if request.param == "close" and was_open:
                raise OSError("disk full")

    def open_failing(name, mode):
        if mode != "wb":
            return open(name, mode)
        opened.append(FailingFile(name, mode))
        return opened[-1]

    monkeypatch.setattr(codec[1], "open", open_failing, raising=False)
    return opened


def test_closing_the_codec_completes_the_file(tmp_path, codec):
    extension, _module, codec_class = codec
    path = str(tmp_path / f"rows.csv.{extension}")
    with codec_class(path, mode="w") as writer:
        writer.fileobj().write(b"id,name\n1,one\n")
    with codec_class(path, mode="r") as reader:
        assert reader.fileobj().read() == b"id,name\n1,one\n"


def test_convert_writes_all_rows(tmp_path, codec):
    output = str(tmp_path / f"rows.jsonl.{codec[0]}")
    result = convert("fixtures/2cols6rows.csv", output)
    assert not result.errors
    with open_iterable(output) as source:
        assert list(source) == FIXTURES


def test_close_raises_the_error_of_the_inner_file(tmp_path, codec, failing_files):
    destination = open_iterable(str(tmp_path / f"rows.csv.{codec[0]}"), mode="w", iterableargs={"keys": ["id", "name"]})
    destination.write(FIXTURES[0])
    with pytest.raises(OSError, match="disk full"):
        destination.close()
    assert [file.closed for file in failing_files] == [True]


def test_convert_raises_the_error_of_the_inner_file(tmp_path, codec, failing_files):
    with pytest.raises(WriteError, match="disk full"):
        convert("fixtures/2cols6rows.csv", str(tmp_path / f"rows.jsonl.{codec[0]}"))
    assert [file.closed for file in failing_files] == [True]
