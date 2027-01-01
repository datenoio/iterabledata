import io
import warnings

import pytest

from iterable import open_iterable
from iterable.codecs import SZipCodec, szipcodec
from iterable.convert import convert
from iterable.datatypes import CSVIterable
from iterable.exceptions import ReadError, WriteNotSupportedError

GTFS = [("agency.txt", "agency_id\n1\n"), ("feed/stops.txt", "stop_id\n7\n8\n")]
STOPS = [{"stop_id": "7"}, {"stop_id": "8"}]


def test_fileexts():
    assert SZipCodec.fileexts() == ["7z"]


def test_missing_py7zr(monkeypatch, tmp_path):
    monkeypatch.setattr(szipcodec, "HAS_PY7ZR", False)
    path = tmp_path / "a.csv.7z"
    path.write_bytes(b"7z")
    with pytest.raises(ImportError, match=r"py7zr 1.0 or later.*iterabledata\[compression\]"):
        open_iterable(str(path))


def test_writing_raises_and_creates_nothing(tmp_path):
    target = tmp_path / "a.csv.7z"
    with pytest.raises(WriteNotSupportedError, match="can only be read"):
        open_iterable(str(target), mode="w")
    assert not target.exists()


@pytest.mark.skipif(not szipcodec.HAS_PY7ZR, reason="requires py7zr 1.0 or later")
class Test7Z:
    @staticmethod
    def _write(path, members):
        with szipcodec.py7zr.SevenZipFile(path, "w") as archive:
            for name, content in members:
                archive.writestr(content, name)
        return str(path)

    @pytest.mark.parametrize("mode", ["r", "rb"])
    def test_single_file(self, tmp_path, mode):
        path = self._write(tmp_path / "a.csv.7z", [("a.csv", "id,name\n1,имя\n")])
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            with open_iterable(path, mode=mode) as source:
                assert list(source) == [{"id": "1", "name": "имя"}]
                source.reset()
                assert list(source) == [{"id": "1", "name": "имя"}]

    def test_codec_opened_before_the_reader(self, tmp_path):
        codec = SZipCodec(self._write(tmp_path / "a.csv.7z", [("a.csv", "id\n1\n")]), open_it=True)
        with CSVIterable(codec=codec) as source:
            assert list(source) == [{"id": "1"}]

    def test_file_of_several_chunks(self, tmp_path):
        rows = "".join(f"{i},{i * 7919 % 10007}\n" for i in range(50_000))
        path = self._write(tmp_path / "a.csv.7z", [("a.csv", "id,x\n" + rows), ("b.csv", "id\n")])
        with open_iterable(path, codecargs={"member": "a.csv"}) as source:
            read = list(source)
        assert len(read) == 50_000
        assert read[-1] == {"id": "49999", "x": str(49_999 * 7919 % 10007)}

    def test_unread_files_are_reported_once(self, tmp_path):
        path = self._write(tmp_path / "gtfs.7z", GTFS)
        with pytest.warns(UserWarning, match=r"7z archive .* 2 files; only 'agency.txt' is read.*stops") as caught:
            with open_iterable(path, format="csv") as source:
                assert list(source) == [{"agency_id": "1"}]
                source.reset()
                assert list(source) == [{"agency_id": "1"}]
        assert len([w for w in caught if "7z archive" in str(w.message)]) == 1

    @pytest.mark.parametrize("member", ["feed/stops.txt", "stops.txt"])
    def test_member_selects_file(self, tmp_path, member):
        path = self._write(tmp_path / "gtfs.7z", GTFS)
        with open_iterable(path, format="csv", codecargs={"member": member}) as source:
            assert list(source) == STOPS

    def test_unknown_member(self, tmp_path):
        path = self._write(tmp_path / "gtfs.7z", GTFS)
        with pytest.raises(ReadError, match="is not in the 7z archive; found: agency.txt, feed/stops.txt"):
            open_iterable(path, format="csv", codecargs={"member": "nope.txt"})

    def test_member_in_convert(self, tmp_path):
        path = self._write(tmp_path / "stops.csv.7z", GTFS)
        target = str(tmp_path / "stops.jsonl")
        convert(path, target, codecargs={"member": "stops.txt"})
        with open_iterable(target) as source:
            assert list(source) == STOPS

    def test_stream_is_read_and_left_open(self, tmp_path):
        with open(self._write(tmp_path / "gtfs.7z", GTFS), "rb") as f:
            stream = io.BytesIO(f.read())
        options = {"format": "csv", "codec": "7z"}
        with open_iterable(stream, iterableargs=options, codecargs={"member": "stops.txt"}) as source:
            assert list(source) == STOPS
            source.reset()
            assert list(source) == STOPS
        assert not stream.closed

    def test_directories_and_empty_files(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        (folder / "a.csv").write_bytes(b"")
        with szipcodec.py7zr.SevenZipFile(tmp_path / "a.csv.7z", "w") as archive:
            archive.writeall(folder, "data")
        codec = SZipCodec(str(tmp_path / "a.csv.7z"), open_it=True)
        assert codec.fileobj().read() == b""
        codec.close()

    def test_archive_without_files(self, tmp_path):
        with pytest.raises(ReadError, match="7z archive contains no files"):
            open_iterable(self._write(tmp_path / "a.csv.7z", []))

    def test_damaged_data_raises(self, tmp_path):
        path = tmp_path / "a.csv.7z"
        self._write(path, [("a.csv", "id\n1\n")])
        content = bytearray(path.read_bytes())
        content[36] ^= 0xFF  # packed data starts after the 32-byte header
        path.write_bytes(content)
        with pytest.raises(ReadError):
            open_iterable(str(path))
