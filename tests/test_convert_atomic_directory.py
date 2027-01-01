"""``convert(atomic=True)`` for formats whose output is a directory.

The helpers and the conversion flow are tested with plain directories, so that they are covered
without the optional Lance and Delta libraries.
"""

import json
import os
import shutil

import pytest

from iterable import open_iterable
from iterable.convert import convert
from iterable.convert import core as convert_core
from iterable.convert.core import _atomic_write, _prepare_atomic_target
from iterable.exceptions import WriteError

try:
    import lance
except ImportError:
    lance = None

# An unrelated PyPI package is also imported as "lance"; only pylance has write_dataset().
requires_lance = pytest.mark.skipif(not hasattr(lance, "write_dataset"), reason="requires pylance")

OVERWRITE = {"write_mode": "overwrite"}


def make_dir(path, content):
    """Create a directory with a nested file, as table formats do."""
    (path / "data").mkdir(parents=True)
    (path / "data" / "part-0").write_text(content)
    return path


def read_dir(path):
    return (path / "data" / "part-0").read_text()


def names(path):
    return sorted(p.name for p in path.iterdir())


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return str(path)


class TestPrepareDirectoryTarget:
    @pytest.mark.parametrize("name, args", [("a.lance", {}), ("a.delta", {}), ("a", {"format": "lance"})])
    def test_existing_table_needs_overwrite(self, tmp_path, name, args):
        target = make_dir(tmp_path / name, "old")
        for extra in ({}, {"write_mode": "append"}):
            with pytest.raises(FileExistsError, match="'write_mode': 'overwrite'"):
                _prepare_atomic_target(str(target), True, {**args, **extra})
        with _prepare_atomic_target(str(target), True, {**args, **OVERWRITE})[1]:
            assert read_dir(target) == "old"

    @pytest.mark.parametrize("name, args", [("a.zarr", {}), ("warehouse", {"format": "paimon"})])
    def test_directory_with_several_tables_is_never_replaced(self, tmp_path, name, args):
        target = make_dir(tmp_path / name, "old")
        with pytest.raises(FileExistsError, match="atomic=False"):
            _prepare_atomic_target(str(target), True, {**args, **OVERWRITE})
        assert read_dir(target) == "old"

    def test_empty_directory_is_accepted(self, tmp_path):
        (tmp_path / "a.lance").mkdir()
        with _prepare_atomic_target(str(tmp_path / "a.lance"), atomic=True)[1]:
            assert names(tmp_path / "a.lance") == []

    def test_not_atomic_does_not_check(self, tmp_path):
        target = str(make_dir(tmp_path / "a.lance", "old"))
        assert _prepare_atomic_target(target, atomic=False) == (target, None)


class TestAtomicWriteDirectory:
    @pytest.fixture
    def target(self, tmp_path):
        return make_dir(tmp_path / "a.lance", "old")

    @pytest.fixture
    def temp(self, tmp_path):
        return make_dir(tmp_path / "a.lance.tmp", "new")

    def test_new_target(self, tmp_path, temp):
        _atomic_write(str(tmp_path / "a.lance"), str(temp))
        assert names(tmp_path) == ["a.lance"]
        assert read_dir(tmp_path / "a.lance") == "new"

    def test_empty_target(self, tmp_path, temp):
        (tmp_path / "a.lance").mkdir()
        _atomic_write(str(tmp_path / "a.lance"), str(temp))
        assert names(tmp_path) == ["a.lance"]
        assert read_dir(tmp_path / "a.lance") == "new"

    def test_existing_target_is_kept_by_default(self, tmp_path, target, temp):
        with pytest.raises(OSError, match="a.lance"):
            _atomic_write(str(target), str(temp))
        assert read_dir(target) == "old"

    def test_existing_target_is_replaced_on_request(self, tmp_path, target, temp):
        _atomic_write(str(target), str(temp), replace_directory=True)
        assert names(tmp_path) == ["a.lance"]
        assert read_dir(target) == "new"

    def test_relative_paths(self, tmp_path, target, temp, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _atomic_write("a.lance", "./a.lance.tmp", replace_directory=True)
        assert names(tmp_path) == ["a.lance"]
        assert read_dir(target) == "new"

    def test_old_directory_returns_when_the_rename_fails(self, tmp_path, target, temp, monkeypatch):
        rename = os.rename

        def fail_for_temp(src, dst):
            if src == str(temp):
                raise PermissionError("locked")
            rename(src, dst)

        monkeypatch.setattr(convert_core.os, "rename", fail_for_temp)
        with pytest.raises(OSError, match="locked"):
            _atomic_write(str(target), str(temp), replace_directory=True)
        assert names(tmp_path) == ["a.lance", "a.lance.tmp"]
        assert read_dir(target) == "old"

    def test_error_names_the_old_directory_when_it_cannot_return(self, tmp_path, target, temp, monkeypatch):
        rename = os.rename

        def only_move_aside(src, dst):
            if src != str(target):
                raise PermissionError("locked")
            rename(src, dst)

        monkeypatch.setattr(convert_core.os, "rename", only_move_aside)
        with pytest.raises(OSError, match="previous content is in") as error:
            _atomic_write(str(target), str(temp), replace_directory=True)
        (holder,) = tmp_path.glob("a.lance.old.*")
        assert str(holder / "a.lance") in str(error.value)
        assert read_dir(holder / "a.lance") == "old"

    def test_new_directory_stays_when_the_old_one_cannot_be_deleted(self, target, temp, monkeypatch, caplog):
        def refuse(path, *args, **kwargs):
            raise PermissionError("locked")

        monkeypatch.setattr(convert_core.shutil, "rmtree", refuse)
        _atomic_write(str(target), str(temp), replace_directory=True)
        assert read_dir(target) == "new"
        assert "previous content" in caplog.text


class DirectoryWriter:
    """Writer with the traits of the table formats: a directory, buffered rows, no second create."""

    def __init__(self, path, fail_on=None):
        self.filename = path
        self.fail_on = fail_on
        self.rows = []

    def write_bulk(self, records):
        if self.fail_on == "write" and self.rows:
            raise ValueError("bad batch")
        self.rows.extend(records)

    def close(self):
        rows, self.rows = self.rows, []
        if not rows:
            return
        os.mkdir(self.filename)  # Fails for a leftover, as "Dataset already exists" does
        with open(os.path.join(self.filename, "rows"), "w") as f:
            json.dump([row["id"] for row in rows], f)
            if self.fail_on == "close":
                raise ValueError("disk full")
        if self.fail_on == "second directory":
            os.mkdir(self.filename + ".files")  # As DuckLake stores its data


class TestConvertToDirectory:
    """The conversion flow with a writer that needs no optional library."""

    @pytest.fixture
    def source(self, tmp_path):
        return write_jsonl(tmp_path / "s.jsonl", [{"id": 2}, {"id": 3}])

    @pytest.fixture
    def target(self, tmp_path):
        path = tmp_path / "a.lance"
        path.mkdir()
        (path / "rows").write_text("[1]")
        return path

    @pytest.fixture
    def use_writer(self, monkeypatch):
        open_source = convert_core.open_iterable

        def install(fail_on=None):
            def fake_open(filename, mode="r", **kwargs):
                if mode == "w":
                    return DirectoryWriter(filename, fail_on)
                return open_source(filename, mode=mode, **kwargs)

            monkeypatch.setattr(convert_core, "open_iterable", fake_open)

        return install

    def test_existing_target_is_rejected_before_writing(self, tmp_path, source, target, monkeypatch):
        def no_open(*args, **kwargs):
            raise AssertionError("nothing may be opened")

        monkeypatch.setattr(convert_core, "open_iterable", no_open)
        with pytest.raises(FileExistsError, match="overwrite"):
            convert(source, str(target), atomic=True)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert (target / "rows").read_text() == "[1]"

    def test_overwrite_replaces_the_target(self, tmp_path, source, target, use_writer):
        use_writer()
        result = convert(source, str(target), atomic=True, toiterableargs=OVERWRITE)
        assert (result.rows_out, result.errors) == (2, [])
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert (target / "rows").read_text() == "[2, 3]"

    def test_leftover_rows_never_reach_the_target(self, tmp_path, source, use_writer):
        use_writer()
        leftover = tmp_path / "a.lance.tmp"
        leftover.mkdir()
        (leftover / "rows").write_text("[1]")
        result = convert(source, str(tmp_path / "a.lance"), atomic=True)
        assert (result.rows_out, result.errors) == (2, [])
        assert names(tmp_path) == ["a.lance", "a.lance.tmp", "s.jsonl"]
        assert (tmp_path / "a.lance" / "rows").read_text() == "[2, 3]"

    def test_trailing_separator(self, tmp_path, source, use_writer):
        use_writer()
        convert(source, str(tmp_path / "a.lance") + "/", atomic=True, toiterableargs={"format": "lance"})
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert names(tmp_path / "a.lance") == ["rows"]

    @pytest.mark.parametrize("fail_on", ["write", "close"])
    def test_failed_write_keeps_the_target(self, tmp_path, source, target, use_writer, fail_on):
        """``write`` fails with a row in the buffer, which the writer flushes when it is closed."""
        use_writer(fail_on)
        with pytest.raises(WriteError, match="bad batch|disk full"):
            convert(source, str(target), atomic=True, toiterableargs=OVERWRITE, batch_size=1)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert (target / "rows").read_text() == "[1]"

    def test_output_with_a_second_part_is_rejected(self, tmp_path, source, target, use_writer):
        """Only the output itself is moved, so the second part would be lost."""
        use_writer("second directory")
        with pytest.raises(WriteError, match="a.lance.files.*atomic=False"):
            convert(source, str(target), atomic=True, toiterableargs=OVERWRITE)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert (target / "rows").read_text() == "[1]"

    @pytest.mark.parametrize("fail_on", ["write", "close"])
    def test_failed_write_creates_no_target(self, tmp_path, source, use_writer, fail_on):
        use_writer(fail_on)
        with pytest.raises(WriteError):
            convert(source, str(tmp_path / "a.lance"), atomic=True, batch_size=1)
        assert names(tmp_path) == ["s.jsonl"]


@requires_lance
class TestLance:
    """Results are read with the library, which opens exactly the given path."""

    @staticmethod
    def rows(path):
        return lance.dataset(str(path)).to_table().to_pylist()

    @pytest.fixture
    def target(self, tmp_path):
        convert(write_jsonl(tmp_path / "old.jsonl", [{"id": 1}]), str(tmp_path / "a.lance"), atomic=True)
        os.remove(tmp_path / "old.jsonl")
        return tmp_path / "a.lance"

    @pytest.fixture
    def source(self, tmp_path):
        return write_jsonl(tmp_path / "s.jsonl", [{"id": 2}, {"id": 3}])

    def test_existing_dataset(self, tmp_path, target, source):
        with pytest.raises(FileExistsError, match="overwrite"):
            convert(source, str(target), atomic=True)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert self.rows(target) == [{"id": 1}]

        convert(source, str(target), atomic=True, toiterableargs=OVERWRITE)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert self.rows(target) == [{"id": 2}, {"id": 3}]

    def test_leftover_dataset(self, tmp_path, target, source):
        shutil.move(target, tmp_path / "a.lance.tmp")
        result = convert(source, str(target), atomic=True)
        assert (result.rows_out, result.errors) == (2, [])
        assert names(tmp_path) == ["a.lance", "a.lance.tmp", "s.jsonl"]
        assert self.rows(target) == [{"id": 2}, {"id": 3}]

    def test_failed_write_keeps_the_dataset(self, tmp_path, target):
        source = write_jsonl(tmp_path / "s.jsonl", [{"id": 2}, {"id": "text"}])
        with pytest.raises(WriteError):
            convert(source, str(target), atomic=True, toiterableargs=OVERWRITE)
        assert names(tmp_path) == ["a.lance", "s.jsonl"]
        assert self.rows(target) == [{"id": 1}]


class TestDelta:
    """Delta appends by default, so a replacement must be asked for."""

    def test_existing_table(self, tmp_path):
        pytest.importorskip("deltalake")
        pytest.importorskip("pyarrow")

        def rows(path):
            with open_iterable(str(path), iterableargs={"format": "delta"}) as it:
                return sorted(row["id"] for row in it)

        target = tmp_path / "a.delta"
        old = write_jsonl(tmp_path / "old.jsonl", [{"id": 1}])
        new = write_jsonl(tmp_path / "new.jsonl", [{"id": 2}, {"id": 3}])
        convert(old, str(target), atomic=True)
        assert rows(target) == [1]

        with pytest.raises(FileExistsError, match="overwrite"):
            convert(new, str(target), atomic=True)
        assert rows(target) == [1]

        convert(new, str(target), atomic=True, toiterableargs=OVERWRITE)
        assert rows(target) == [2, 3]
        assert names(tmp_path) == ["a.delta", "new.jsonl", "old.jsonl"]
