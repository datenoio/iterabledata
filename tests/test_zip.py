import io
import zipfile

import pytest
from fixdata import FIXTURES

from iterable import open_iterable
from iterable.codecs import ZIPCodec
from iterable.convert import convert
from iterable.datatypes import CSVIterable
from iterable.exceptions import ReadError, WriteNotSupportedError


class TestZIP:
    def test_fileexts(self):
        assert ZIPCodec.fileexts() == [
            "zip",
        ]

    def test_openclose(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        iterable.close()

    def test_parsesimple_readone(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.close()

    def test_parsesimple_reset(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = iterable.read()
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = iterable.read()
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_next(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        row = next(iterable)
        assert row == FIXTURES[0]
        iterable.reset()
        row_reset = next(iterable)
        assert row_reset == FIXTURES[0]
        iterable.close()

    def test_parsesimple_count(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for _row in iterable:
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_parsesimple_iterateall(self):
        codecobj = ZIPCodec("fixtures/2cols6rows.csv.zip", mode="r")
        iterable = CSVIterable(codec=codecobj)
        n = 0
        for row in iterable:
            assert row == FIXTURES[n]
            n += 1
        iterable.close()


class TestZIPWrite:
    ROWS = [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]

    @pytest.mark.parametrize("existing", [None, b"old content"])
    @pytest.mark.parametrize(("name", "member"), [("out.csv.zip", "out.csv"), ("out.jsonl.ZIP", "out.jsonl")])
    def test_write_creates_an_archive_with_one_file(self, tmp_path, name, member, existing):
        path = tmp_path / name
        if existing:
            path.write_bytes(existing)
        with open_iterable(str(path), mode="w") as destination:
            destination.write_bulk(self.ROWS)
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            assert [(i.filename, i.compress_type) for i in archive.infolist()] == [(member, zipfile.ZIP_DEFLATED)]
        with open_iterable(str(path)) as source:
            assert list(source) == self.ROWS

    def test_convert_to_zip(self, tmp_path):
        path = tmp_path / "out.csv.zip"
        convert("fixtures/2cols6rows.csv", str(path), atomic=True)
        with open_iterable(str(path)) as source:
            assert list(source) == FIXTURES

    def test_write_to_a_file_object(self):
        buffer = io.BytesIO()
        codec = ZIPCodec(fileobj=buffer, mode="wb")
        codec.open().write(b"abc")
        codec.close()
        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == {"data": b"abc"}

    def test_archive_without_files_is_an_error(self, tmp_path):
        path = tmp_path / "empty.csv.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("folder/", b"")
        with pytest.raises(ReadError, match="contains no files"):
            open_iterable(str(path))

    def test_7z_cannot_be_written_and_keeps_the_old_file(self, tmp_path):
        path = tmp_path / "out.csv.7z"
        path.write_bytes(b"old content")
        with pytest.raises(WriteNotSupportedError, match="7z"):
            open_iterable(str(path), mode="w")
        assert path.read_bytes() == b"old content"
