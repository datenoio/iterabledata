"""Parquet directories and glob patterns read as one source (spec: parquet-dataset, duckdb-engine)."""

import json
import os
import warnings

import pytest

pa = pytest.importorskip("pyarrow")
import pyarrow.parquet as pq  # noqa: E402

from iterable import open_iterable  # noqa: E402
from iterable.convert import convert  # noqa: E402
from iterable.datatypes.parquet_dataset import ParquetDatasetIterable  # noqa: E402
from iterable.exceptions import (  # noqa: E402
    FormatDetectionError,
    FormatParseError,
    ReadError,
    WriteNotSupportedError,
)
from iterable.helpers.parquet_dataset import find_dataset_files  # noqa: E402

try:
    import duckdb  # noqa: F401

    HAS_DUCKDB = True
except ImportError:
    HAS_DUCKDB = False

needs_duckdb = pytest.mark.skipif(not HAS_DUCKDB, reason="duckdb not installed")
both_engines = pytest.mark.parametrize("engine", ["internal", pytest.param("duckdb", marks=needs_duckdb)])


def put(root, name, **columns):
    """Write one Parquet file below ``root`` and return its path."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(columns), str(path))
    return path


def rows(source, engine="internal", **kwargs):
    with open_iterable(str(source), engine=engine, **kwargs) as iterable:
        return list(iterable)


# -- Parquet directory and glob sources ------------------------------------


@both_engines
@pytest.mark.parametrize("name", ["sales.parquet", "sales", "sales.v2"])
def test_directory_is_read_in_path_order(tmp_path, engine, name):
    root = tmp_path / name
    put(root, "b.parquet", v=[3])
    put(root, "a.parquet", v=[1, 2])
    put(root, "c/d.parquet", v=[4])
    assert rows(root, engine) == [{"v": 1}, {"v": 2}, {"v": 3}, {"v": 4}]
    assert rows(f"{root}{os.sep}", engine) == rows(root, engine)


@both_engines
def test_glob_pattern(tmp_path, engine):
    put(tmp_path, "sales/year=2023/a.parquet", v=[1])
    put(tmp_path, "sales/year=2024/a.parquet", v=[2])
    put(tmp_path, "sales/year=2024/b.parquet", v=[3])
    expected = [{"v": 1, "year": 2023}, {"v": 2, "year": 2024}, {"v": 3, "year": 2024}]
    assert rows(tmp_path / "sales/**/*.parquet", engine) == expected
    assert rows(tmp_path / "sales/year=*", engine) == expected
    assert rows(tmp_path / "sales/**/a.parquet", engine) == expected[:2]


@both_engines
def test_relative_sources(tmp_path, monkeypatch, engine):
    put(tmp_path, "k=1/a.parquet", v=[1])
    monkeypatch.chdir(tmp_path)
    assert rows("*/a.parquet", engine) == [{"v": 1, "k": 1}]
    assert rows(".", engine, format="parquet") == [{"v": 1, "k": 1}]


@both_engines
def test_pattern_reads_files_without_an_extension(tmp_path, engine):
    put(tmp_path, "export/part-0", v=[1])
    assert rows(tmp_path / "export/*", engine, format="parquet") == [{"v": 1}]


@both_engines
def test_existing_name_with_glob_characters_is_one_file(tmp_path, engine):
    literal = put(tmp_path, "part[1].parquet", v=["literal"])
    put(tmp_path, "part1.parquet", v=["other"])
    assert rows(literal, engine) == [{"v": "literal"}]


@both_engines
def test_glob_characters_inside_a_dataset(tmp_path, engine):
    put(tmp_path, "ds/c=[x]/part[1].parquet", v=["literal"])
    put(tmp_path, "ds/c=[x]/part1.parquet", v=["other"])
    assert rows(tmp_path / "ds", engine) == [{"v": "other", "c": "[x]"}, {"v": "literal", "c": "[x]"}]


@both_engines
def test_quote_in_a_path(tmp_path, engine):
    put(tmp_path, "it's/c=o'k/a.parquet", v=[1])
    assert rows(tmp_path / "it's", engine) == [{"v": 1, "c": "o'k"}]


@pytest.mark.parametrize("use_native_batch", [False, True])
def test_output_inside_the_source_directory(tmp_path, use_native_batch):
    put(tmp_path, "sales/a.parquet", v=[1])
    put(tmp_path, "sales/b.parquet", v=[2])
    target = tmp_path / "sales/all.parquet"
    convert(str(tmp_path / "sales"), str(target), use_native_batch=use_native_batch)
    assert rows(target) == [{"v": 1}, {"v": 2}]


# -- File selection --------------------------------------------------------


@both_engines
def test_sidecar_and_temporary_files_are_ignored(tmp_path, engine):
    root = tmp_path / "ds"
    put(root, "part-0.parquet", v=[1])
    put(root, "_temporary/0/part-0.parquet", v=[1])
    put(root, ".hidden/part-0.parquet", v=[1])
    put(root, "_part-1.parquet", v=[1])
    for name in ("_SUCCESS", ".part-0.parquet.crc", "readme.txt"):
        (root / name).write_text("not parquet")
    assert rows(root, engine) == [{"v": 1}]
    assert rows(root / "**/*.parquet", engine) == [{"v": 1}]
    with open_iterable(str(root), engine=engine) as source:
        assert source.totals() == 1


@both_engines
def test_partition_key_may_start_with_an_underscore(tmp_path, engine):
    put(tmp_path, "ds/_shard=7/a.parquet", v=[1])
    assert rows(tmp_path / "ds", engine) == [{"v": 1, "_shard": 7}]


@both_engines
def test_no_matching_files(tmp_path, engine):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="empty"):
        rows(empty, engine, format="parquet")
    with pytest.raises(FileNotFoundError, match=r"nothing\*\.parquet"):
        rows(tmp_path / "nothing*.parquet", engine)


def test_symbolic_link_cycle_is_read_once(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    try:
        (tmp_path / "ds/loop").symlink_to(tmp_path / "ds", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    assert rows(tmp_path / "ds") == [{"v": 1}]
    assert rows(tmp_path / "ds/**/*.parquet") == [{"v": 1}]


def test_linked_partition_is_read(tmp_path):
    put(tmp_path, "store/a.parquet", v=[1])
    (tmp_path / "ds").mkdir()
    try:
        (tmp_path / "ds/year=2024").symlink_to(tmp_path / "store", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    assert rows(tmp_path / "ds") == [{"v": 1, "year": 2024}]


# -- Hive partition columns ------------------------------------------------


@both_engines
def test_integer_partition(tmp_path, engine):
    put(tmp_path, "ds/year=2023/a.parquet", v=[1])
    put(tmp_path, "ds/year=2024/a.parquet", v=[2])
    assert rows(tmp_path / "ds", engine) == [{"v": 1, "year": 2023}, {"v": 2, "year": 2024}]


@both_engines
def test_leading_zeros_are_kept(tmp_path, engine):
    put(tmp_path, "ds/month=01/a.parquet", v=[1])
    put(tmp_path, "ds/month=12/a.parquet", v=[2])
    assert [row["month"] for row in rows(tmp_path / "ds", engine)] == ["01", "12"]


@both_engines
def test_null_and_encoded_values(tmp_path, engine):
    put(tmp_path, "ds/city=New%20York/a.parquet", v=[2])
    put(tmp_path, "ds/city=__HIVE_DEFAULT_PARTITION__/a.parquet", v=[1])
    assert rows(tmp_path / "ds", engine) == [{"v": 2, "city": "New York"}, {"v": 1, "city": None}]


@pytest.mark.parametrize(
    "values, expected",
    [
        (["-5", "0"], [-5, 0]),
        (["1", "x"], ["1", "x"]),
        (["1.5", "2"], ["1.5", "2"]),
        ([str(2**63 - 1)], [2**63 - 1]),
        ([str(2**63)], [str(2**63)]),
        (["-0"], ["-0"]),
        (["+1"], ["+1"]),
        ([""], [""]),
        (["1", "__HIVE_DEFAULT_PARTITION__"], [1, None]),
    ],
)
def test_partition_values_are_never_changed(tmp_path, values, expected):
    for index, value in enumerate(values):
        put(tmp_path, f"ds/{index}/k={value}/a.parquet", v=[index])
    assert [row["k"] for row in rows(tmp_path / "ds")] == expected


@both_engines
def test_partition_key_replaces_the_file_column(tmp_path, engine):
    put(tmp_path, "ds/year=2024/a.parquet", year=[1999], v=[1])
    put(tmp_path, "ds/year=2025/a.parquet", year=["text"], v=[2])
    assert rows(tmp_path / "ds", engine) == [{"year": 2024, "v": 1}, {"year": 2025, "v": 2}]


@both_engines
def test_partition_columns_turned_off(tmp_path, engine):
    put(tmp_path, "ds/year=2024/a.parquet", v=[1])
    assert rows(tmp_path / "ds", engine, iterableargs={"partitioning": None}) == [{"v": 1}]
    with pytest.raises(ValueError, match="partitioning"):
        rows(tmp_path / "ds", engine, iterableargs={"partitioning": "directory"})


@both_engines
def test_keys_above_the_opened_directory_are_not_columns(tmp_path, engine):
    put(tmp_path, "data/year=2024/month=1/a.parquet", v=[1])
    assert rows(tmp_path / "data/year=2024", engine) == [{"v": 1, "month": 1}]
    assert rows(tmp_path / "data/year=2024/month=1", engine) == [{"v": 1}]


@needs_duckdb
def test_duckdb_refuses_to_lose_a_column_named_like_a_key_above(tmp_path):
    put(tmp_path, "data/year=2024/month=1/a.parquet", v=[1], year=[1999])
    with pytest.raises(ReadError, match="engine='internal'"):
        rows(tmp_path / "data/year=2024", "duckdb")
    assert rows(tmp_path / "data/year=2024") == [{"v": 1, "year": 1999, "month": 1}]


def test_missing_key_is_null(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    put(tmp_path, "ds/k=1/a.parquet", v=[2])
    assert rows(tmp_path / "ds") == [{"v": 1, "k": None}, {"v": 2, "k": 1}]


@needs_duckdb
def test_duckdb_reports_files_with_different_keys(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    put(tmp_path, "ds/k=1/a.parquet", v=[2])
    with pytest.raises(FormatParseError, match="(?i)partition"):
        rows(tmp_path / "ds", "duckdb")


# -- Union of file schemas -------------------------------------------------


@both_engines
def test_columns_missing_from_some_files(tmp_path, engine):
    put(tmp_path, "ds/a.parquet", id=[2**53 + 1])
    put(tmp_path, "ds/b.parquet", id=[2], note=["x"], n=[2**53 + 1])
    assert rows(tmp_path / "ds", engine) == [
        {"id": 2**53 + 1, "note": None, "n": None},
        {"id": 2, "note": "x", "n": 2**53 + 1},
    ]


@both_engines
@pytest.mark.parametrize(
    "first, second",
    [
        (pa.array([1], pa.int32()), pa.array([2**40], pa.int64())),
        (pa.array([2**40], pa.int64()), pa.array([1], pa.int8())),
        (pa.array([1], pa.uint8()), pa.array([2**63], pa.uint64())),
        (pa.array([0.5], pa.float32()), pa.array([0.1], pa.float64())),
        (pa.array([None], pa.null()), pa.array(["x"])),
        (pa.array(["a"]).dictionary_encode(), pa.array(["b"], pa.large_string())),
    ],
)
def test_types_are_widened_without_changing_values(tmp_path, engine, first, second):
    put(tmp_path, "ds/a.parquet", v=first)
    put(tmp_path, "ds/b.parquet", v=second)
    assert rows(tmp_path / "ds", engine) == [{"v": first.to_pylist()[0]}, {"v": second.to_pylist()[0]}]


@pytest.mark.parametrize(
    "first, second",
    [
        (pa.array([1]), pa.array(["x"])),
        (pa.array([1], pa.int64()), pa.array([1], pa.uint64())),
        (pa.array([2**53 + 1]), pa.array([0.5])),
    ],
)
def test_incompatible_types_name_column_types_and_file(tmp_path, first, second):
    put(tmp_path, "ds/a.parquet", amount=first)
    put(tmp_path, "ds/b.parquet", amount=second)
    with pytest.raises(FormatParseError) as error:
        rows(tmp_path / "ds")
    for part in ("amount", str(first.type), str(second.type), "a.parquet", "b.parquet"):
        assert part in str(error.value)


@both_engines
def test_corrupt_file_is_named(tmp_path, engine):
    put(tmp_path, "ds/a.parquet", v=[1])
    (tmp_path / "ds/broken.parquet").write_bytes(b"this is not a parquet file")
    with pytest.raises(FormatParseError, match=r"broken\.parquet"):
        rows(tmp_path / "ds", engine)


# -- Lakehouse tables ------------------------------------------------------


@both_engines
@pytest.mark.parametrize("name", ["table", "table.parquet"])
@pytest.mark.parametrize(
    "marker, table_format",
    [
        ("_delta_log/0.json", "delta"),
        (".hoodie/hoodie.properties", "hudi"),
        ("_versions/1.manifest", "lance"),
        ("metadata/v1.metadata.json", "iceberg"),
    ],
)
def test_lakehouse_table_needs_its_format(tmp_path, engine, name, marker, table_format):
    root = tmp_path / name
    put(root, "a.parquet", v=[1])
    (root / marker).parent.mkdir()
    (root / marker).write_text("{}")
    for source in (root, root / "*.parquet"):
        with pytest.raises(FormatDetectionError, match=f"format='{table_format}'"):
            rows(source, engine)


@both_engines
def test_lakehouse_table_with_explicit_parquet_format(tmp_path, engine):
    put(tmp_path, "table/a.parquet", v=[1])
    (tmp_path / "table/_delta_log").mkdir()
    with pytest.warns(UserWarning, match="deleted and superseded rows") as caught:
        assert list(open_iterable(str(tmp_path / "table"), engine=engine, format="parquet")) == [{"v": 1}]
    assert caught[0].filename == __file__


@pytest.mark.parametrize("opened", ["lake", "lake/table/year=2024"])
def test_lakehouse_table_above_or_below_the_opened_directory(tmp_path, opened):
    put(tmp_path, "lake/table/year=2024/a.parquet", v=[1])
    (tmp_path / "lake/table/_delta_log").mkdir()
    with pytest.raises(FormatDetectionError, match="format='delta'"):
        rows(tmp_path / opened)


def test_ordinary_dataset_gives_no_warning(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert rows(tmp_path / "ds", format="parquet") == [{"v": 1}]


# -- Cursor, totals and memory ---------------------------------------------


@pytest.fixture
def numbered(tmp_path):
    """2500 rows in files of different sizes, one of them empty."""
    start = 0
    for index, size in enumerate([1100, 0, 7, 1393]):
        put(tmp_path, f"ds/part-{index}.parquet", n=pa.array(range(start, start + size), pa.int64()))
        start += size
    return tmp_path / "ds"


@both_engines
def test_row_and_bulk_reads_share_one_cursor(numbered, engine):
    with open_iterable(str(numbered), engine=engine) as source:
        seen = [source.read()["n"]]
        for size in (3, 1099, 1, 20):
            seen += [row["n"] for row in source.read_bulk(size)]
            seen.append(source.read()["n"])
        seen += [row["n"] for row in source]
        assert seen == list(range(2500))
        assert source.read_bulk(5) == []
        with pytest.raises(StopIteration):
            source.read()


@both_engines
def test_reset_and_totals(numbered, engine):
    with open_iterable(str(numbered), engine=engine) as source:
        assert source.totals() == 2500
        assert source.read_bulk(1200)[-1] == {"n": 1199}
        assert source.totals() == 2500
        assert source.read() == {"n": 1200}
        source.reset()
        assert source.read() == {"n": 0}


def test_reset_keeps_the_list_of_files(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    with open_iterable(str(tmp_path / "ds")) as source:
        put(tmp_path, "ds/b.parquet", v=[2])
        assert list(source) == [{"v": 1}]
        source.reset()
        assert list(source) == [{"v": 1}]


def test_declarations(numbered):
    with open_iterable(str(numbered)) as source:
        assert isinstance(source, ParquetDatasetIterable)
        assert source.id() == "parquet"
        assert source.is_streaming() is True
        assert source.has_totals() is True
    with pytest.raises(ValueError, match="closed"):
        source.reset()


def test_direct_use_of_the_class(numbered):
    with ParquetDatasetIterable(str(numbered), batch_size=10) as source:
        assert len(source.read_bulk(25)) == 25
    with pytest.raises(FileNotFoundError):
        ParquetDatasetIterable(str(numbered / "missing*"))


@needs_duckdb
def test_duckdb_reads_a_dataset_with_one_query(numbered, monkeypatch):
    with open_iterable(str(numbered), engine="duckdb") as source:
        queries = []
        execute = source._execute
        monkeypatch.setattr(source, "_execute", lambda *args: queries.append(args[1]) or execute(*args))
        assert len(list(source)) == 2500
        assert len(queries) == 1


# -- Selection pushdown ----------------------------------------------------


def batches(source, **selection):
    from iterable.convert.batch import BatchSelection

    with open_iterable(str(source)) as iterable:
        return [row for batch in iterable.read_batches(BatchSelection(**selection)) for row in batch]


@pytest.fixture
def partitioned(tmp_path):
    for year in (2023, 2024):
        put(tmp_path, f"ds/year={year}/a.parquet", v=[year * 10, year * 10 + 1], w=["a", "b"])
    return tmp_path / "ds"


def test_predicate_on_a_partition_skips_other_files(partitioned):
    from iterable.convert.batch import BatchSelection

    with open_iterable(str(partitioned)) as source:
        # The footers were read on opening. Reading the column data of this file would fail now.
        (partitioned / "year=2023/a.parquet").write_bytes(b"")
        found = [row for batch in source.read_batches(BatchSelection(predicate=("year", "==", 2024))) for row in batch]
    assert found == [{"v": 20240, "w": "a", "year": 2024}, {"v": 20241, "w": "b", "year": 2024}]


@pytest.mark.parametrize(
    "selection",
    [
        {"columns": ("v", "year")},
        {"columns": ("year",)},
        {"predicate": ("v", ">", 20230)},
        {"predicate": (("year", "==", 2024), ("w", "==", "b")), "columns": ("v",)},
        {"row_range": (1, 3)},
        {"slice": (0, None, 2), "columns": ("year",)},
        {"batch_size": 1},
    ],
)
def test_selection_equals_row_iteration(partitioned, selection):
    from iterable.convert.batch import BatchSelection, select_rows

    expected = list(select_rows(iter(rows(partitioned)), BatchSelection(**selection)))
    assert batches(partitioned, **selection) == expected
    assert expected


@pytest.mark.parametrize("selection", [{"columns": ("v", "nope")}, {"predicate": ("nope", "==", 1)}])
def test_unknown_column_uses_the_row_fallback(partitioned, tmp_path, selection):
    target = tmp_path / "out.jsonl"
    convert(str(partitioned), str(target), use_native_batch=True, selection=selection)
    found = [json.loads(line) for line in target.read_text().splitlines()]
    assert found == ([{"v": row["v"], "nope": None} for row in rows(partitioned)] if "columns" in selection else [])


@pytest.mark.parametrize("use_native_batch", [False, True])
@pytest.mark.parametrize("extension", ["jsonl", "parquet", "csv"])
def test_convert(partitioned, tmp_path, extension, use_native_batch):
    for source in (partitioned, partitioned / "**/*.parquet"):
        target = tmp_path / f"out.{extension}"
        convert(str(source), str(target), use_native_batch=use_native_batch)
        expected = rows(partitioned)
        if extension == "csv":
            expected = [{key: str(value) for key, value in row.items()} for row in expected]
        assert rows(target) == expected


@needs_duckdb
def test_duckdb_filter_and_columns(partitioned):
    options = {"filter": "year = 2024", "columns": ["v"]}
    with open_iterable(str(partitioned), engine="duckdb", iterableargs=options) as source:
        assert source.totals() == 2
        assert list(source) == [{"v": 20240}, {"v": 20241}]


# -- Writing ---------------------------------------------------------------


@both_engines
@pytest.mark.parametrize("name, options", [("ds.parquet", {}), ("ds", {"format": "parquet"})])
def test_directory_cannot_be_written(tmp_path, engine, name, options):
    path = put(tmp_path, f"{name}/a.parquet", v=[1])
    before = path.read_bytes()
    with pytest.raises(WriteNotSupportedError, match="partitioned writes are not supported"):
        open_iterable(str(tmp_path / name), mode="w", engine=engine, **options)
    assert path.read_bytes() == before
    assert os.listdir(tmp_path / name) == ["a.parquet"]


def test_dataset_source_refuses_writes(partitioned):
    with open_iterable(str(partitioned)) as source:
        with pytest.raises(WriteNotSupportedError):
            source.write({"v": 1})
        with pytest.raises(WriteNotSupportedError):
            source.write_bulk([{"v": 1}])


def test_name_with_glob_characters_can_be_written(tmp_path):
    target = tmp_path / "part[1].parquet"
    with open_iterable(str(target), mode="w") as output:
        output.write({"v": 1})
    assert os.listdir(tmp_path) == ["part[1].parquet"]
    assert rows(target) == [{"v": 1}]


# -- DuckDB explicit format and other sources ------------------------------


@needs_duckdb
def test_duckdb_uses_the_explicit_format(tmp_path):
    export = put(tmp_path, "export", v=[1])
    assert rows(export, "duckdb", format="parquet") == [{"v": 1}]
    lines = tmp_path / "lines"
    lines.write_text('{"v": 1}\n{"v": 2}\n')
    assert rows(lines, "duckdb", format="jsonl") == [{"v": 1}, {"v": 2}]


@needs_duckdb
def test_duckdb_reads_the_named_csv_file(tmp_path):
    (tmp_path / "part[1].csv").write_text("v\nliteral\n")
    (tmp_path / "part1.csv").write_text("v\nother\n")
    assert rows(tmp_path / "part[1].csv", "duckdb") == [{"v": "literal"}]


def test_other_directories_are_not_datasets(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/a.csv").write_text("v\n1\n")
    with pytest.raises(ValueError):
        rows(tmp_path / "logs")
    with pytest.raises(FileNotFoundError):
        rows(tmp_path / "logs/*.csv")


def test_codec_is_refused(tmp_path):
    put(tmp_path, "ds/a.parquet", v=[1])
    assert rows(tmp_path / "ds", iterableargs={"codec": "none"}) == [{"v": 1}]
    with pytest.raises(ValueError, match="gz"):
        rows(tmp_path / "ds", iterableargs={"codec": "gz"})


def test_files_are_found_without_reading_them(tmp_path):
    (tmp_path / "ds/k=1").mkdir(parents=True)
    (tmp_path / "ds/k=1/a.parquet").write_bytes(b"")
    found = find_dataset_files(str(tmp_path / "ds"))
    assert [os.path.basename(name) for name in found.files] == ["a.parquet"]
    assert found.partitions() == ({"k": int}, [{"k": 1}])
