# Change: Add Partitioned Parquet Dataset Reading

## Why

Spark, Trino, Hive, DuckDB and most data lakes publish Parquet as a directory of files, often with Hive-style `key=value` partitions. `open_iterable()` cannot read such a directory with the default engine: it raises `IsADirectoryError`. Glob patterns raise `FileNotFoundError` with both engines.

The `duckdb` engine opens a directory when its name ends in `.parquet`, but the result can be wrong without any error:

- A column that appears only in later files is dropped.
- Files left in `_temporary/` by an interrupted job are read, so rows are duplicated.
- A Delta Lake directory is read as plain Parquet, so rows deleted from the table come back.

## What Changes

- `open_iterable()` reads a local directory of Parquet files as one source, with or without the `.parquet` suffix on the directory name.
- `open_iterable()` reads a local glob pattern (`data/**/*.parquet`) as one source.
- Hive partition keys become columns. Integer typing is used only when it is lossless: `month=01` stays `"01"`.
- The columns of the result are the union of the columns of all files. Compatible numeric types are widened. Incompatible types raise an error that names the column and the file.
- Names that start with `_` or `.` are skipped.
- Directories of Delta Lake, Iceberg, Hudi and Lance tables are recognized, and the error names the format to use. They are not read as plain Parquet unless the caller passes `format="parquet"`.
- Structured predicates on partition columns skip the files that cannot match.
- The `duckdb` engine reads the same set of files and the same union of columns.
- The `duckdb` engine honors `format="parquet"` for names without an extension. Today it parses them as CSV. This also fixes single files.

**Behavior change (`duckdb` engine, `.parquet` directories only):** results can contain more columns and fewer duplicated rows than before, and a lakehouse table directory now raises an error.

## Out of Scope

- Writing partitioned datasets.
- Directories and glob patterns on cloud storage (`s3://`, `gs://`, `az://`).
- Directories of CSV, JSON Lines or other formats.
- Registering a new format id. A dataset reports the id `parquet`.
- `bulk_convert()`, which keeps converting each file of a directory separately.

## Impact

- Affected specs: `parquet-dataset` (new), `duckdb-engine`
- Affected code: new `iterable/helpers/parquet_dataset.py` and `iterable/datatypes/parquet_dataset.py`; `iterable/helpers/open_iterable.py`; `iterable/engines/duckdb.py`; docs and tests
- Dependencies: none added. The `internal` engine uses `pyarrow.dataset` from the existing `parquet` extra, and the code must work with the declared minimum `pyarrow>=10.0.0`.
- Compatibility: single Parquet files and streams are read as before
