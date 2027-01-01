"""Partitioned Parquet datasets: a directory or a glob pattern read as one source."""

from __future__ import annotations

import typing
from collections.abc import Iterator
from typing import Any

import pyarrow
import pyarrow.dataset as ds
from pyarrow import fs, types

from ..convert.batch import BatchSelection, normalize_predicate
from ..exceptions import FormatParseError, WriteNotSupportedError
from ..helpers.parquet_dataset import ParquetDatasetFiles, find_dataset_files
from ..types import Row
from .parquet import DEFAULT_BATCH_SIZE, ParquetIterable

PARTITIONING_MODES = ("hive", None)


def _plain_type(data_type: pyarrow.DataType) -> pyarrow.DataType:
    """The type without its encoding: writers store the same strings in several Arrow types."""
    if types.is_dictionary(data_type):
        return _plain_type(data_type.value_type)
    if types.is_large_string(data_type):
        return pyarrow.string()
    if types.is_large_binary(data_type):
        return pyarrow.binary()
    return data_type


def _common_type(left: pyarrow.DataType, right: pyarrow.DataType) -> pyarrow.DataType | None:
    """The type that holds the values of both types without change, or None."""
    if left.equals(right):
        return left
    left, right = _plain_type(left), _plain_type(right)
    if left.equals(right) or types.is_null(right):
        return left
    if types.is_null(left):
        return right
    for same_family in (types.is_signed_integer, types.is_unsigned_integer, types.is_floating):
        if same_family(left) and same_family(right):
            return left if left.bit_width > right.bit_width else right
    return None


class ParquetDatasetIterable(ParquetIterable):
    """Read-only source over the Parquet files of a directory or a glob pattern.

    The columns are the union of the columns of all files, and partition keys (``key=value``
    directories) become columns. The list of files is fixed when the source is opened. The
    footers of all files are read then; the column data is read in batches.

    Set ``partitioning=None`` in ``iterableargs`` to leave the partition columns out.
    """

    partitioning: str | None = "hive"

    def __init__(
        self,
        filename: str,
        mode: str = "r",
        batch_size: int = DEFAULT_BATCH_SIZE,
        options: dict[str, Any] | None = None,
        files: ParquetDatasetFiles | None = None,
    ):
        if mode not in ("r", "rb"):
            raise WriteNotSupportedError("parquet", "partitioned datasets are read-only")
        self._files = files or find_dataset_files(filename)
        if not self._files.files:
            raise FileNotFoundError(f"No Parquet files found: '{filename}'")
        self._dataset: ds.FileSystemDataset | None = None
        super().__init__(filename, mode="r", batch_size=batch_size, options=options)

    def open(self) -> typing.IO[Any] | None:
        """Mark the source as open. There is no single file object."""
        self._closed = False
        return None

    def _open_reader(self) -> None:
        if self._dataset is None:
            self._dataset = self._build_dataset()

    def _build_dataset(self) -> ds.FileSystemDataset:
        """Read the footers and combine the files into one dataset with one schema."""
        if self.partitioning not in PARTITIONING_MODES:
            raise ValueError(f"Invalid 'partitioning' value: {self.partitioning!r}. Use 'hive' or None")
        key_types: dict[str, type] = {}
        values: list[dict[str, Any]] = [{} for _ in self._files.files]
        if self.partitioning is not None:
            key_types, values = self._files.partitions()

        file_format = ds.ParquetFileFormat()
        filesystem = fs.LocalFileSystem()
        fragments = []
        for path, file_values in zip(self._files.files, values, strict=True):
            # A key that the path lacks is null too: the file may have a column with this name.
            partition = None
            for key in key_types:
                value = file_values.get(key)
                term = ds.field(key).is_null() if value is None else ds.field(key) == value
                partition = term if partition is None else partition & term
            options = {} if partition is None else {"partition_expression": partition}
            fragments.append(file_format.make_fragment(path, filesystem=filesystem, **options))
        schema = self._merge_schemas(fragments, key_types)
        return ds.FileSystemDataset(fragments, schema, file_format, filesystem)

    def _merge_schemas(self, fragments: list[Any], key_types: dict[str, type]) -> pyarrow.Schema:
        """Union of the file columns in order of appearance, then the other partition columns."""
        merged: dict[str, pyarrow.DataType] = {}
        origin: dict[str, str] = {}
        for fragment in fragments:
            try:
                schema = fragment.physical_schema
            except (pyarrow.ArrowException, OSError, ValueError) as e:
                raise FormatParseError(format_id="parquet", message=str(e), filename=fragment.path) from e
            for field in schema:
                known = merged.get(field.name)
                common = field.type if known is None else _common_type(known, field.type)
                if common is None and field.name not in key_types:
                    raise FormatParseError(
                        format_id="parquet",
                        message=(
                            f"Column '{field.name}' has the type {field.type}, but {known} in '{origin[field.name]}'. "
                            "The types cannot be combined without changing values"
                        ),
                        filename=fragment.path,
                    )
                if common is not None and not (known is not None and common.equals(known)):
                    merged[field.name] = common
                    origin[field.name] = fragment.path
        for key, key_type in key_types.items():
            merged[key] = pyarrow.int64() if key_type is int else pyarrow.string()
        return pyarrow.schema(list(merged.items()))

    def _open_dataset(self) -> ds.FileSystemDataset:
        if self._dataset is None:
            raise ValueError("Cannot read a closed iterable")
        return self._dataset

    def _scan(self, batch_size: int, columns: list[str] | None = None) -> Iterator[pyarrow.RecordBatch]:
        # One thread and little read-ahead: rows stay in file order and few batches are in memory.
        # Two files is the minimum: pyarrow 10 raises for 1 and crashes for 0.
        scanner = self._open_dataset().scanner(
            columns=columns, batch_size=batch_size, use_threads=False, fragment_readahead=2
        )
        return iter(scanner.to_batches())

    def _pushdown_dataset(self) -> Any:
        return self._open_dataset()

    def totals(self) -> int:
        """Returns the number of rows in all files, from their footers"""
        return 0 if self._dataset is None else self._dataset.count_rows()

    def read_batches(self, selection: BatchSelection | None = None) -> Iterator[list[Row]]:
        """Yield batches with projection and filter pushdown; partitions that cannot match are skipped."""
        selection = selection or BatchSelection()
        names = set(self._open_dataset().schema.names)
        wanted = set(selection.columns or ())
        if isinstance(selection.predicate, (tuple, list)):
            wanted.update(field for field, _, _ in normalize_predicate(selection.predicate) or ())
        if not wanted <= names:
            # The row fallback gives null for an unknown column; the scanner would raise.
            raise NotImplementedError(f"Unknown columns in the selection: {sorted(wanted - names)}")
        yield from super().read_batches(selection)

    def close(self) -> None:
        """Close iterable"""
        super().close()
        self._dataset = None
        self._batch_iterator = iter(())
        self._pending_rows.clear()

    def write(self, record: Row) -> None:
        raise WriteNotSupportedError("parquet", "partitioned datasets are read-only")

    def write_bulk(self, records: list[Row]) -> None:
        raise WriteNotSupportedError("parquet", "partitioned datasets are read-only")
