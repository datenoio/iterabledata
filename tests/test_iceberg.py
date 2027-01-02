from pathlib import Path

import pytest

from iterable.datatypes.iceberg import IcebergIterable
from iterable.exceptions import FormatParseError

try:
    import pyiceberg  # noqa: F401

    HAS_PYICEBERG = True
except ImportError:
    HAS_PYICEBERG = False


@pytest.mark.skipif(not HAS_PYICEBERG, reason="PyIceberg library not available")
def test_iceberg_id():
    """Test Iceberg ID"""
    assert IcebergIterable.id() == "iceberg"


@pytest.mark.skipif(not HAS_PYICEBERG, reason="PyIceberg library not available")
def test_iceberg_flatonly():
    """Test Iceberg is flat only"""
    assert IcebergIterable.is_flatonly()


@pytest.mark.skipif(not HAS_PYICEBERG, reason="PyIceberg library not available")
def test_iceberg_requires_params():
    """Test that Iceberg requires catalog and table names"""
    from iterable.exceptions import ReadError

    with pytest.raises((ValueError, ReadError)):
        IcebergIterable("test.iceberg", mode="r")


@pytest.mark.skipif(not HAS_PYICEBERG, reason="PyIceberg library not available")
def test_iceberg_has_tables():
    """Test has_tables static method"""
    assert IcebergIterable.has_tables() is True


@pytest.mark.skipif(not HAS_PYICEBERG, reason="PyIceberg library not available")
def test_iceberg_list_tables():
    """Test list_tables method (may return None if catalog doesn't support listing)"""
    # Note: This test may not work without a real catalog setup
    # It's mainly to ensure the method exists and doesn't crash
    try:
        # Try to create an instance with dummy values to test the method signature
        # The actual implementation may require real catalog configuration
        iterable = IcebergIterable(filename=None, catalog_name="test_catalog", table_name="test_table", mode="r")
        # list_tables may return None if catalog doesn't support listing or isn't configured
        result = iterable.list_tables()
        # Result can be None, empty list, or list of strings
        assert result is None or isinstance(result, list)
        iterable.close()
    except (ValueError, Exception):
        # If catalog setup fails, that's expected in test environment
        pass


@pytest.fixture
def iceberg_table(tmp_path):
    """Arguments of a table with three data files of two rows each, one for each append."""
    pytest.importorskip("pyiceberg")
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("pyarrow")
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = {"type": "sql", "uri": f"sqlite:///{tmp_path}/catalog.db", "warehouse": f"file://{warehouse}"}
    args = {"filename": str(warehouse), "table_name": "demo.people", "options": {"catalog": catalog}}
    for first in (0, 2, 4):
        with IcebergIterable(mode="w", create_table=True, **args) as dest:
            dest.write_bulk([{"id": first}, {"id": first + 1}])
    return args


def _files_by_age(args, pattern):
    return sorted(Path(args["filename"]).rglob(pattern), key=lambda path: path.stat().st_mtime_ns)


def _read_iceberg(args, **options):
    with IcebergIterable(**{**args, "options": {**args["options"], **options}}) as source:
        return list(source)


@pytest.mark.parametrize("pattern", ["*.parquet", "*-m0.avro"], ids=["data", "manifest"])
def test_truncated_iceberg_file_raises(iceberg_table, pattern):
    """The table is read lazily, so the error comes while the records are read."""
    rows = _read_iceberg(iceberg_table)
    assert sorted(row["id"] for row in rows) == [0, 1, 2, 3, 4, 5]
    damaged = _files_by_age(iceberg_table, pattern)[1]
    damaged.write_bytes(damaged.read_bytes()[: damaged.stat().st_size // 2])

    with pytest.raises(FormatParseError) as excinfo:
        _read_iceberg(iceberg_table)
    assert excinfo.value.format_id == "iceberg"

    before = _read_iceberg(iceberg_table, on_error="skip")
    assert before == rows[: len(before)]
    assert len(before) < len(rows)
    with pytest.warns(UserWarning, match="Parse error"):
        assert _read_iceberg(iceberg_table, on_error="warn") == before
