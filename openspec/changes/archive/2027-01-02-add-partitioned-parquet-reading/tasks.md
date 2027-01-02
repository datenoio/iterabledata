## 1. File discovery

- [x] 1.1 Add `iterable/helpers/parquet_dataset.py` with directory and glob discovery, the skip rule for `_` and `.` names, and path sorting. It must not import pyarrow.
- [x] 1.2 Parse Hive partition keys: URL decoding, `__HIVE_DEFAULT_PARTITION__`, missing keys and lossless integer typing.
- [x] 1.3 Detect Delta Lake, Iceberg, Hudi and Lance directories.

## 2. Internal engine

- [x] 2.1 Add `ParquetDatasetIterable` with `read`, `read_bulk`, `reset`, `totals`, `is_streaming` and `close`.
- [x] 2.2 Merge the schemas of all files with the widening rules. Errors name the column, both types and the file.
- [x] 2.3 Implement `read_batches` with projection, predicate, row range and slice, sharing the code of `ParquetIterable` where possible.
- [x] 2.4 Select the class in `open_iterable()` for directories and patterns. Keep existing paths with glob characters working.
- [x] 2.5 Raise clear errors for an empty directory, a pattern without matches, a corrupt file, and write mode.

## 3. DuckDB engine

- [x] 3.1 Pass the resolved file list with `union_by_name` and `hive_partitioning` in the read, count and column validation queries. Leave out keys above the opened directory.
- [x] 3.2 Honor an explicit `format` in `_detect_file_format()`.

## 4. Tests

- [x] 4.1 Add `tests/test_parquet_dataset.py` with one test per spec scenario, run with both engines where the spec covers both.
- [x] 4.2 Test `convert()` from a dataset to JSON Lines and Parquet, with and without `use_native_batch`.
- [x] 4.3 Test that single files, streams, GeoParquet and directory-based formats (Delta, Lance, Zarr) open as before.
- [x] 4.4 Run the new tests with `pyarrow==10.0.0` where a wheel exists for the Python version, or record why it was not possible. Done with Python 3.10 and duckdb 1.5.6: 187 tests pass.
- [x] 4.5 Run the performance regression gate.

## 5. Documentation

- [x] 5.1 Update `docs/docs/formats/parquet.md` with datasets, partition types, options, engine differences and limits.
- [x] 5.2 Update the format descriptor, `README.md`, `skills/iterabledata/SKILL.md` and `CHANGELOG.md`. Mark the `duckdb` change as a behavior change.
- [x] 5.3 Run `ruff check`, `ruff format --check`, `mypy iterable`, the full test suite and `openspec validate add-partitioned-parquet-reading --strict`.
