"""convert(), bulk_convert() and the writers must keep every value or raise, never drop data silently."""

import csv
import gzip
import json
import os

import pytest

from iterable import open_iterable
from iterable.codecs.gzipcodec import GZIPCodec
from iterable.convert import bulk_convert, convert
from iterable.convert.core import _check_output_collisions
from iterable.datatypes.jsonl import JSONLinesIterable
from iterable.exceptions import FormatParseError, WriteError
from iterable.helpers.detect import is_flat

LATE_ROWS = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}, {"id": 3, "name": "c", "late": "x"}]


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return str(path)


def _read(path, **iterableargs):
    with open_iterable(str(path), iterableargs=iterableargs) as source:
        return list(source)


@pytest.fixture
def late_source(tmp_path):
    return _write_jsonl(tmp_path / "late.jsonl", LATE_ROWS)


# -- Fields that first appear after the first record ---------------------------

COLUMNAR = [
    pytest.param("parquet", "pyarrow", id="parquet"),
    pytest.param("arrow", "pyarrow", id="arrow"),
    pytest.param("feather", "pyarrow", id="feather"),
    pytest.param("orc", "pyarrow", id="orc"),
    pytest.param("vtx", "vortex", id="vortex"),
    pytest.param("mosaic", "paimon_mosaic", id="paimon_mosaic"),
    pytest.param("delta", "deltalake", id="delta"),
]
DATABASES = [pytest.param("sqlite", "sqlite3", id="sqlite"), pytest.param("duckdb", "duckdb", id="duckdb")]


@pytest.mark.parametrize(("ext", "module"), [*COLUMNAR, *DATABASES, pytest.param("copy", "csv", id="pgcopy")])
def test_late_field_is_kept(late_source, tmp_path, ext, module):
    pytest.importorskip(module)
    out = tmp_path / f"out.{ext}"

    result = convert(late_source, str(out), toiterableargs={"backend": "pyarrow"} if ext == "orc" else None)

    rows = _read(out)
    assert result.rows_out == len(rows) == 3
    assert [r["late"] for r in rows] == [None, None, "x"]
    assert list(rows[0]) == ["id", "name", "late"]


@pytest.mark.parametrize(("ext", "module"), COLUMNAR)
def test_field_after_the_first_batch_raises(tmp_path, ext, module):
    """The schema of a columnar file is fixed by the first batch; a later new field is an error."""
    pytest.importorskip(module)
    if ext == "vtx":
        pytest.skip("Vortex is written once at close, so every field is known")
    rows = [{"id": str(i)} for i in range(3000)] + [{"id": "3000", "late": "x"}]
    source = _write_jsonl(tmp_path / "in.jsonl", rows)

    with pytest.raises(WriteError, match="late"):
        convert(source, str(tmp_path / f"out.{ext}"), batch_size=1500, scan_limit=10)


def test_field_after_the_first_batch_ignored_on_request(tmp_path):
    pytest.importorskip("pyarrow")
    source = _write_jsonl(tmp_path / "in.jsonl", [{"id": i} for i in range(3000)] + [{"id": 3000, "late": "x"}])
    out = tmp_path / "out.parquet"
    convert(source, str(out), batch_size=1500, scan_limit=10, extra_fields="ignore")
    rows = _read(out)
    assert len(rows) == 3001
    assert rows[-1] == {"id": 3000}


def test_scan_limit_extends_the_first_batch(tmp_path):
    pytest.importorskip("pyarrow")
    source = _write_jsonl(tmp_path / "in.jsonl", [{"id": i} for i in range(3000)] + [{"id": 3000, "late": "x"}])
    out = tmp_path / "out.parquet"
    convert(source, str(out), batch_size=1500, scan_limit=3001)
    rows = _read(out)
    assert len(rows) == 3001
    assert rows[-1] == {"id": 3000, "late": "x"}


@pytest.mark.parametrize("ext", ["parquet", "arrow"])
def test_nested_field_after_the_first_batch_raises(tmp_path, ext):
    """PyArrow drops struct members that the schema does not have without an error."""
    pytest.importorskip("pyarrow")
    rows = [{"id": i, "meta": {"a": i}} for i in range(3000)] + [{"id": 3000, "meta": {"a": 1, "b": "lost"}}]
    source = _write_jsonl(tmp_path / "in.jsonl", rows)
    with pytest.raises(WriteError, match=r"meta\.b"):
        convert(source, str(tmp_path / f"out.{ext}"), batch_size=1500)


@pytest.mark.parametrize("ext", ["parquet", "arrow", "orc"])
@pytest.mark.parametrize(
    ("first", "later", "path"),
    [(1, 2.5, "v"), ([1], [2, 2.5], "v"), ({"a": 1}, {"a": 2.5}, "v.a")],
    ids=["number", "list", "struct"],
)
def test_fraction_in_an_integer_column_raises(tmp_path, ext, first, later, path):
    """PyArrow truncates 2.5 to 2 when the schema says integer."""
    pytest.importorskip("pyarrow")
    source = _write_jsonl(tmp_path / "in.jsonl", [{"v": first}] * 1500 + [{"v": later}])
    options = {"backend": "pyarrow"} if ext == "orc" else None
    with pytest.raises(WriteError, match=f"'{path}' has the value 2.5"):
        convert(source, str(tmp_path / f"out.{ext}"), batch_size=1500, toiterableargs=options)


@pytest.mark.parametrize("ext", ["parquet", "arrow"])
def test_whole_floats_and_late_values_fit_the_first_batch(tmp_path, ext):
    pytest.importorskip("pyarrow")
    rows = [{"v": 1, "s": "a"}] * 1500 + [{"v": 2.0, "s": None}]
    out = tmp_path / f"out.{ext}"
    convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out), batch_size=1500)
    assert _read(out)[-1] == {"v": 2, "s": None}


@pytest.mark.parametrize("ext", ["parquet", "arrow"])
def test_missing_fields_after_the_first_batch_are_null(tmp_path, ext):
    pytest.importorskip("pyarrow")
    rows = [{"id": i, "opt": "x", "meta": {"a": 1, "b": 2}} for i in range(1500)]
    rows += [{"id": i, "meta": {"a": 1}} for i in range(1500, 3000)]
    out = tmp_path / f"out.{ext}"
    convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out), batch_size=1500)
    written = _read(out)
    assert len(written) == 3000
    assert written[-1] == {"id": 2999, "opt": None, "meta": {"a": 1, "b": None}}


@pytest.mark.parametrize(("ext", "module"), DATABASES)
def test_database_files_gain_columns_between_batches(late_source, tmp_path, ext, module):
    pytest.importorskip(module)
    out = tmp_path / f"out.{ext}"
    with open_iterable(str(out), mode="w", iterableargs={"table": "t"}) as dest:
        for row in LATE_ROWS:
            dest.write(row)
        dest.write_bulk([{"id": 4, "later": "y"}])
    rows = _read(out, table="t")
    assert [r["late"] for r in rows] == [None, None, "x", None]
    assert [r["later"] for r in rows] == [None, None, None, "y"]


def test_orc_backends_keep_late_fields(tmp_path):
    for backend, module in (("pyorc", "pyorc"), ("pyarrow", "pyarrow")):
        pytest.importorskip(module)
        out = tmp_path / f"{backend}.orc"
        with open_iterable(str(out), mode="w", iterableargs={"backend": backend}) as dest:
            dest.write_bulk([{**r, "id": str(r["id"])} for r in LATE_ROWS])
        assert [r["late"] for r in _read(out)] == [None, None, "x"]


def test_avro_rows_written_directly_keep_or_reject_late_fields(tmp_path):
    pytest.importorskip("avro")
    out = tmp_path / "out.avro"
    with open_iterable(str(out), mode="w") as dest:
        dest.write_bulk([dict(r) for r in LATE_ROWS])
        with pytest.raises(WriteError, match="later"):
            dest.write({"id": 4, "later": "y"})
    assert [r["late"] for r in _read(out)] == [None, None, "x"]


def test_duckdb_columns_hold_every_number(tmp_path):
    """DuckDB rounds a float in a BIGINT column without an error."""
    pytest.importorskip("duckdb")
    out = tmp_path / "out.duckdb"
    rows = [{"a": 1, "b": None, "c": True}, {"a": 2.5, "b": 7, "c": False}]
    rows += [{"a": 1, "b": 0.25, "c": 3}, {"a": "x", "b": 1, "c": True}]
    convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out), batch_size=2)
    written = _read(out)
    assert [r["a"] for r in written] == ["1.0", "2.5", "1", "x"]
    assert [r["b"] for r in written] == [None, 7.0, 0.25, 1.0]
    assert [r["c"] for r in written] == ["true", "false", "3", "true"]


def test_sql_dump_rows_have_the_same_columns(tmp_path):
    out = tmp_path / "out.sql"
    source = _write_jsonl(tmp_path / "in.jsonl", [{"a": 1, "b": 2}, {"a": 3, "c": 4}])
    convert(source, str(out))
    rows = [{k: v for k, v in r.items() if k != "_table"} for r in _read(out)]
    assert rows == [{"col_0": "1", "col_1": "2", "col_2": None}, {"col_0": "3", "col_1": None, "col_2": "4"}]


# -- Output split over several batches -----------------------------------------


@pytest.mark.parametrize(
    ("ext", "module"),
    [
        ("geojson", "json"),
        ("toml", "tomli_w"),
        ("hocon", "pyhocon"),
        ("sql", "csv"),
        ("ics", "icalendar"),
        ("rdf", "lxml"),
        ("json", "json"),
        ("yaml", "yaml"),
    ],
)
def test_batches_form_one_readable_file(tmp_path, ext, module):
    pytest.importorskip(module)
    rows = [{"id": i, "summary": f"n{i}"} for i in range(5)]
    out = tmp_path / f"out.{ext}"
    result = convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out), batch_size=2)
    assert result.rows_out == len(_read(out)) == 5


@pytest.mark.parametrize("ext", ["eml", "mht"])
def test_single_message_formats_reject_a_second_record(tmp_path, ext):
    rows = [{"subject": "first", "body": "a", "content": "a"}, {"subject": "second", "body": "b", "content": "b"}]
    source = _write_jsonl(tmp_path / "in.jsonl", rows)
    with pytest.raises(WriteError, match="hold one"):
        convert(source, str(tmp_path / f"bulk.{ext}"))
    with open_iterable(str(tmp_path / f"rows.{ext}"), mode="w") as dest:
        dest.write(dict(rows[0]))
        with pytest.raises(WriteError, match="hold one"):
            dest.write(dict(rows[1]))
    assert "first" in (tmp_path / f"rows.{ext}").read_text(encoding="utf-8")
    assert len(_read(tmp_path / f"rows.{ext}")) == 1


def test_hocon_row_writes_keep_every_row(tmp_path):
    pytest.importorskip("pyhocon")
    out = tmp_path / "out.hocon"
    with open_iterable(str(out), mode="w") as dest:
        for i in range(3):
            dest.write({"id": i, "text": 'say "hi"\n', "nested": {"a": [1, None]}})
    rows = _read(out)
    assert [r["id"] for r in rows] == [0, 1, 2]
    assert rows[0]["text"] == 'say "hi"\n'
    assert rows[0]["nested"]["a"] == [1, None]


def test_hocon_single_record_stays_a_config_object(tmp_path):
    pytest.importorskip("pyhocon")
    out = tmp_path / "out.hocon"
    with open_iterable(str(out), mode="w") as dest:
        dest.write({"name": "test", "value": 42})
    assert out.read_text(encoding="utf-8") == 'name = "test"\nvalue = 42\n'


def test_sql_dump_text_survives_a_round_trip(tmp_path):
    values = ["it's", "back\\slash", "ends with \\", "two\nlines", "a, (b)", "tab\tend", 'say "hi"']
    out = tmp_path / "out.sql"
    convert(_write_jsonl(tmp_path / "in.jsonl", [{"v": v} for v in values]), str(out))
    assert [r["col_0"] for r in _read(out)] == values


# -- Files that hold a sequence of top-level values ----------------------------


@pytest.mark.parametrize(("ext", "module"), [("cbor", "cbor2"), ("ubj", "ubjson"), ("edn", "edn_format")])
def test_every_top_level_item_is_read(tmp_path, ext, module):
    pytest.importorskip(module)
    rows = [{"id": i, "name": f"n{i}"} for i in range(4)]
    out = tmp_path / f"out.{ext}"
    convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out))
    # edn_format maps are not dicts, so the EDN reader keeps them under "value".
    assert [dict(r.get("value", r)) for r in _read(out)] == rows


def test_cbor_single_array_is_still_a_list_of_records(tmp_path):
    cbor2 = pytest.importorskip("cbor2")
    path = tmp_path / "a.cbor"
    path.write_bytes(cbor2.dumps([{"id": 1}, {"id": 2}]))
    assert _read(path) == [{"id": 1}, {"id": 2}]


@pytest.mark.parametrize(("ext", "module", "dump"), [("cbor", "cbor2", "dumps"), ("ubj", "ubjson", "dumpb")])
def test_truncated_binary_sequence_raises(tmp_path, ext, module, dump):
    encode = getattr(pytest.importorskip(module), dump)
    path = tmp_path / f"broken.{ext}"
    path.write_bytes(encode({"id": 1}) + encode({"id": 2, "name": "abcdef"})[:-4])
    with pytest.raises(FormatParseError):
        _read(path)


def test_numpy_rejects_text_instead_of_writing_zero(tmp_path):
    np = pytest.importorskip("numpy")
    with pytest.raises(WriteError, match="name"):
        convert(_write_jsonl(tmp_path / "in.jsonl", LATE_ROWS), str(tmp_path / "out.npy"))
    convert(_write_jsonl(tmp_path / "n.jsonl", [{"a": 1}, {"a": 2, "b": 3}]), str(tmp_path / "n.npy"))
    loaded = np.load(tmp_path / "n.npy")
    assert np.isnan(loaded[0][1])
    assert loaded[1].tolist() == [2.0, 3.0]


# -- Failures while the output is finished --------------------------------------


@pytest.mark.parametrize("ext", ["parquet", "arrow"])
def test_values_that_fail_at_close_raise(tmp_path, ext):
    """Small outputs are converted when the file is closed; that error must reach the caller."""
    pytest.importorskip("pyarrow")
    source = _write_jsonl(tmp_path / "in.jsonl", [{"v": 1}, {"v": "x"}, {"v": 2.5}])
    with pytest.raises(WriteError):
        convert(source, str(tmp_path / f"out.{ext}"))


def test_atomic_keeps_the_old_file_when_close_fails(tmp_path):
    pytest.importorskip("pyarrow")
    source = _write_jsonl(tmp_path / "in.jsonl", [{"v": 1}, {"v": "x"}])
    out = tmp_path / "out.parquet"
    out.write_bytes(b"previous")
    with pytest.raises(WriteError):
        convert(source, str(out), atomic=True)
    assert out.read_bytes() == b"previous"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.jsonl", "out.parquet"]


def test_skip_policy_counts_a_batch_that_fails_late(tmp_path):
    pytest.importorskip("pyarrow")
    rows = [{"v": 1}, {"v": 2}, {"v": "x"}, {"v": "y"}, {"v": 5}]
    out = tmp_path / "out.parquet"
    result = convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out), batch_size=2, on_write_error="skip")
    assert [r["v"] for r in _read(out)] == [1, 2, 5]
    assert (result.rows_out, result.rows_skipped, len(result.errors)) == (3, 2, 1)


def test_compressed_output_close_failure_raises(tmp_path, monkeypatch):
    source = _write_jsonl(tmp_path / "in.jsonl", LATE_ROWS)
    close = GZIPCodec.close

    def fail_close(self):
        was_open = self._fileobj is not None
        writing = str(self.filename).endswith("out.jsonl.gz")
        close(self)
        if was_open and writing:
            raise OSError("No space left on device")

    monkeypatch.setattr(GZIPCodec, "close", fail_close)
    with pytest.raises(WriteError, match="No space left"):
        convert(source, str(tmp_path / "out.jsonl.gz"))


def test_read_close_failure_is_not_raised(tmp_path, monkeypatch):
    path = tmp_path / "in.jsonl.gz"
    path.write_bytes(gzip.compress(b'{"id": 1}\n'))

    def fail_close(self):
        raise OSError("close failed")

    monkeypatch.setattr(GZIPCodec, "close", fail_close)
    assert _read(path) == [{"id": 1}]


def test_body_error_is_not_masked_by_a_close_error(tmp_path):
    pytest.importorskip("pyarrow")
    with pytest.raises(RuntimeError, match="body"):
        with open_iterable(str(tmp_path / "out.parquet"), mode="w") as dest:
            dest.write_bulk([{"v": 1}, {"v": "x"}])
            raise RuntimeError("body")


# -- Source files that would be overwritten -------------------------------------


@pytest.mark.parametrize("alias", ["same", "relative", "symlink"])
def test_convert_onto_its_source_raises(tmp_path, monkeypatch, alias):
    source = tmp_path / "in.jsonl"
    _write_jsonl(source, LATE_ROWS)
    before = source.read_bytes()
    target = str(source)
    if alias == "relative":
        monkeypatch.chdir(tmp_path)
        target = "./in.jsonl"
    elif alias == "symlink":
        link = tmp_path / "link.jsonl"
        try:
            os.symlink(source, link)
        except OSError:
            pytest.skip("symlinks are not available")
        target = str(link)
    with pytest.raises(ValueError, match="same file"):
        convert(str(source), target)
    assert source.read_bytes() == before


def test_atomic_convert_onto_its_source_rewrites_it(tmp_path):
    source = tmp_path / "in.csv"
    source.write_text("id;name\n1;a\n2;b\n", encoding="utf-8")
    convert(str(source), str(source), iterableargs={"delimiter": ";"}, atomic=True)
    assert source.read_text(encoding="utf-8").splitlines() == ["id,name", "1,a", "2,b"]


def test_sqlite_table_to_table_in_one_file_is_allowed(tmp_path):
    path = str(tmp_path / "d.sqlite")
    with open_iterable(path, mode="w", iterableargs={"table": "a"}) as dest:
        dest.write_bulk([{"id": "1"}, {"id": "2"}])
    convert(path, path, iterableargs={"table": "a"}, toiterableargs={"table": "b"})
    assert _read(path, table="b") == [{"id": "1"}, {"id": "2"}]
    with pytest.raises(ValueError, match="same file"):
        convert(path, path, iterableargs={"table": "a"})


def test_bulk_convert_rejects_colliding_outputs(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "c.csv").write_text("id\n1\n", encoding="utf-8")
    _write_jsonl(src / "c.jsonl", [{"id": 2}])
    out = tmp_path / "out"

    with pytest.raises(ValueError, match="c.json"):
        bulk_convert(str(src), str(out), to_ext="json")
    assert not out.exists() or not list(out.iterdir())

    result = bulk_convert(str(src), str(out), pattern="{name}.json")
    assert result.successful_files == 2
    assert sorted(p.name for p in out.iterdir()) == ["c.csv.json", "c.jsonl.json"]


def test_bulk_convert_rejects_output_over_another_source(tmp_path):
    (tmp_path / "b.csv").write_text("id\n1\n", encoding="utf-8")
    _write_jsonl(tmp_path / "b.jsonl", [{"id": 2}])
    before = (tmp_path / "b.jsonl").read_bytes()
    with pytest.raises(ValueError, match="b.jsonl"):
        bulk_convert(str(tmp_path), str(tmp_path), to_ext="jsonl")
    assert (tmp_path / "b.jsonl").read_bytes() == before


@pytest.mark.parametrize("mode", ["a", "ab", "r+", "x", "banana", ""])
def test_unknown_mode_does_not_truncate(tmp_path, mode):
    path = tmp_path / "keep.csv"
    path.write_text("id\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mode"):
        open_iterable(str(path), mode=mode)
    with pytest.raises(ValueError, match="mode"):
        open_iterable(stream=open(path, "rb"), mode=mode, format="csv")
    assert path.read_text(encoding="utf-8") == "id\n1\n"


# -- Flat-format detection ------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("out.csv", True),
        ("out.csv.gz", True),
        ("./out.csv", True),
        ("../out.csv", True),
        ("dir.v1/out.csv", True),
        ("my.data.csv", True),
        ("my.data.csv.gz", True),
        ("OUT.CSV", True),
        ("data.csv.parquet", False),
        ("csv.v1/out.jsonl", False),
        ("out.jsonl.gz", False),
        ("csv", False),
    ],
)
def test_is_flat_uses_the_extension(name, expected):
    assert is_flat(name) is expected


@pytest.mark.parametrize("name", ["my.data.csv", "dir.v1/out.csv", "out.dat"])
def test_sparse_rows_reach_csv_for_any_path(late_source, tmp_path, name):
    out = tmp_path / name
    out.parent.mkdir(exist_ok=True)
    convert(late_source, str(out), toiterableargs={"format": "csv"} if name.endswith(".dat") else None)
    with open(out, newline="", encoding="utf-8") as f:
        assert [r["late"] for r in csv.DictReader(f)] == ["", "", "x"]


def test_writer_error_names_the_batch(tmp_path, monkeypatch):
    """Closing still reports a plain write failure only once."""
    source = _write_jsonl(tmp_path / "in.jsonl", LATE_ROWS)
    monkeypatch.setattr(JSONLinesIterable, "write_bulk", lambda self, records: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(WriteError, match="rows 1-3"):
        convert(source, str(tmp_path / "out.jsonl"))


def test_same_url_as_source_and_destination_is_refused():
    """``atomic=True`` is refused for URLs, so the message must not suggest it."""
    with pytest.raises(ValueError, match="same file") as excinfo:
        convert("s3://bucket/a.jsonl", "s3://bucket/a.jsonl")
    assert "atomic" not in str(excinfo.value)


def test_bulk_convert_rejects_colliding_outputs_in_the_cloud(tmp_path):
    """Object names are case-sensitive, so only equal names collide."""
    for folder, name in (("x", "c.csv"), ("y", "C.csv"), ("z", "c.csv")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_text("a\n1\n")
    with pytest.raises(ValueError, match="c.json"):
        bulk_convert(str(tmp_path / "[xz]" / "*.csv"), "s3://bucket/dir", to_ext="json")
    _check_output_collisions({"x/c.csv": "s3://bucket/dir/c.json", "y/C.csv": "s3://bucket/dir/C.json"})


# -- Records that a text format cannot hold --------------------------------------

POINT = {"type": "Point", "coordinates": [1.0, 2.0]}
SHAPED = {
    "ilp": {"measurement": "m", "tags": {"t": "a"}, "fields": {"f": 1}},
    "nt": {"subject": "http://s", "predicate": "http://p", "object": "o"},
    "nq": {"subject": "http://s", "predicate": "http://p", "object": "o"},
    "kml": {"type": "Feature", "properties": {"name": "a"}, "geometry": POINT},
    "gml": {"type": "Feature", "properties": {"name": "a"}, "geometry": POINT},
    "libsvm": {"label": 1, "features": {1: 0.5}},
    "mbox": {"from": "a@example.com", "subject": "s", "body": "b"},
    "cdx": {"url": "http://s", "timestamp": "2024"},
    "xyz": {"element": "C", "x": 1.0, "y": 2.0, "z": 3.0},
    "pdb": {"name": "CA", "x": 1.0, "y": 2.0, "z": 3.0},
    "ltsv": {"a": "b"},
    "vcf": {"fn": "a"},
}


def _need(ext):
    if ext in ("kml", "gml"):
        pytest.importorskip("lxml")
    elif ext == "vcf":
        pytest.importorskip("vobject")


def _write_row(path, row, **iterableargs):
    with open_iterable(str(path), mode="w", iterableargs=iterableargs) as destination:
        destination.write(row)


@pytest.mark.parametrize("ext", ["ilp", "nt", "nq", "kml", "gml", "libsvm", "mbox", "xyz", "pdb"])
def test_flat_row_is_not_written_as_an_empty_record(tmp_path, ext):
    _need(ext)
    source = _write_jsonl(tmp_path / "in.jsonl", [{"id": 1, "city": "x"}])
    out = tmp_path / f"out.{ext}"
    out.write_bytes(b"old")
    with pytest.raises(WriteError, match="id"):
        convert(source, str(out), atomic=True)
    assert out.read_bytes() == b"old"


def test_cdx_row_without_known_fields_raises(tmp_path):
    with pytest.raises(WriteError, match="keys"):
        _write_row(tmp_path / "out.cdx", {"id": 1})


@pytest.mark.parametrize(
    ("ext", "change"),
    [
        ("ilp", {"measurement": None}),
        ("ilp", {"fields": {"f": None}}),
        ("nt", {"subject": ""}),
        ("nt", {"object": None}),
        ("nt", {"subject": "http://s\nx"}),
        ("nq", {"predicate": None}),
        ("kml", {"geometry": {"type": "MultiPoint", "coordinates": [[1.0, 2.0]]}}),
        ("gml", {"geometry": {"type": "MultiPoint", "coordinates": [[1.0, 2.0]]}}),
        ("libsvm", {"label": None}),
        ("libsvm", {"label": "spam"}),
        ("libsvm", {"features": {"a": 1}}),
        ("libsvm", {"features": {1: "x y"}}),
        ("mbox", {"subject": "a\nb"}),
        ("ltsv", {"a": "x\ny"}),
        ("ltsv", {"a": "x\ty"}),
        ("ltsv", {"a:b": "x"}),
        ("ltsv", {"a\n": "x"}),
        ("cdx", {"url": "a\nb"}),
        ("cdx", {"url": 'a "b" c'}),
        ("xyz", {"x": None}),
        ("xyz", {"element": "C\nN"}),
        ("xyz", {"element": ""}),
        ("xyz", {"charge": "a b"}),
        ("xyz", {"charge": None}),
        ("pdb", {"z": None}),
        ("pdb", {"name": "C\nA"}),
        ("pdb", {"name": "LONGNAME"}),
        ("pdb", {"resName": "LONG"}),
        ("pdb", {"serial": 100000}),
        ("pdb", {"x": 12345.678}),
        ("vcf", {"note\nx": "a"}),
    ],
)
def test_value_that_the_format_cannot_hold_raises(tmp_path, ext, change):
    _need(ext)
    with pytest.raises((WriteError, ValueError)):
        _write_row(tmp_path / f"out.{ext}", {**SHAPED[ext], **change})


def test_ilp_leaves_out_missing_values(tmp_path):
    path = tmp_path / "out.ilp"
    _write_row(path, {"measurement": "m", "tags": {"a": None, "b": "1"}, "fields": {"x": None, "y": 2, "z": "None"}})
    assert path.read_text(encoding="utf-8") == 'm,b=1 y=2i,z="None"\n'


@pytest.mark.parametrize("text", ["a\nb", "a\\nb", "C:\\new", "a, b; c", "a:b"])
def test_vcard_text_reads_back(tmp_path, text):
    _need("vcf")
    path = tmp_path / "out.vcf"
    _write_row(path, {"fn": "x", "note": text, "title": None, "nickname": [text, "z"], "org": "A;B"})
    assert "ORG:A;B\n" in path.read_text(encoding="utf-8")
    row = _read(path)[0]
    assert (row["note"], row["nickname"], "title" in row) == (text, [text, "z"], False)


@pytest.mark.parametrize("ext", ["kml", "gml"])
def test_columns_of_a_flat_row_with_a_geometry_are_properties(tmp_path, ext):
    """Readers such as FlatGeobuf give the attributes next to the geometry."""
    _need(ext)
    path = tmp_path / f"out.{ext}"
    _write_row(path, {"id": "6", "type": "city", "empty": None, "geometry": POINT})
    row = _read(path)[0]
    assert row["geometry"] == POINT
    assert {key: value or "" for key, value in row["properties"].items()} == {"id": "6", "type": "city", "empty": ""}


def test_cdx_empty_values_keep_their_column(tmp_path):
    row = dict.fromkeys(
        "url timestamp original_url mime_type status_code checksum redirect filename offset".split(), ""
    )
    row |= {"url": "http://a", "original_url": "http://a b", "offset": "5"}
    path = tmp_path / "out.cdx"
    _write_row(path, row)
    assert _read(path) == [row]
    # The scanned keys are sorted by name, which is not the order of the columns
    convert(str(path), str(tmp_path / "copy.cdx"))
    assert (tmp_path / "copy.cdx").read_bytes() == path.read_bytes()


def test_libsvm_features_survive_conversion(tmp_path):
    rows = [{"label": 1, "features": {"2": 0.5, "10": 3, "9": None}}, {"label": -1, "features": {}}]
    out = tmp_path / "out.libsvm"
    convert(_write_jsonl(tmp_path / "in.jsonl", rows), str(out))
    assert out.read_text(encoding="utf-8") == "1 2:0.5 10:3\n-1\n"
