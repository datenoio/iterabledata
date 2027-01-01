# Design: Partitioned Parquet dataset reading

## Context

`ParquetIterable` opens one file object and wraps it in `pyarrow.parquet.ParquetFile`. `BaseFileIterable` calls `open()` on the path, which is where a directory fails.

The behavior below was measured on 2027-01-01 with pyarrow 24.0.0, duckdb 2.0.1 and Python 3.13 on small generated datasets.

| Case | `duckdb` engine today | `pyarrow.dataset` defaults |
|---|---|---|
| Later file adds a column | Column dropped, no error | Column dropped, no error |
| First file has a column the next one lacks | Error | Null |
| `int32` file, then `int64` file | Error | Error when a value does not fit |
| `month=01` | `"01"` | `1` |
| `day=2024-01-05` | pandas `Timestamp` | `"2024-01-05"` |
| `__HIVE_DEFAULT_PARTITION__` | `nan` (with pandas) | `None` |
| Partition key is also a column in the file | Path value is used | Error when the types differ |
| `readme.txt` in the directory | Ignored | Error |
| `_temporary/0/a.parquet` | Read, rows duplicated | Not tested; names with `_` are ignored by default |
| Directory with `_delta_log/` | Read as plain Parquet | Read as plain Parquet |

Neither set of defaults is safe, so the file list and the schema are resolved explicitly and then passed to the backend. A `FileSystemDataset` built from one fragment per file, with an explicit schema and the partition values as the `partition_expression` of the fragment, gives the correct result for widening, added columns, null partitions, URL-encoded values, missing keys and a key that is also a column. The same partition values are used for both typing and reading.

## Goals / Non-Goals

- Goals: read a dataset without silent loss of rows, columns or values; keep memory bounded; keep both engines on the same files and columns.
- Non-Goals: see "Out of Scope" in `proposal.md`.

## Decisions

### 1. A separate reader class, no new format id

`ParquetDatasetIterable` handles directories and glob patterns. `open_iterable()` selects it when the detected datatype is Parquet and the source is a directory or a pattern. `id()` returns `parquet`.

Alternative: branch inside `ParquetIterable`. Rejected, because its reader, writer and the `GeoParquetIterable` subclass all depend on a single file object.

### 2. Our own file discovery

`iterable/helpers/parquet_dataset.py` lists the files with `os.walk` or `glob` and does not import pyarrow, so the `duckdb` engine works without it. The list has absolute paths, is sorted by path, is fixed when the source is opened, and reused by `reset()`. Converting into a file inside the source directory therefore does not read the output back.

Directories contribute only `*.parquet` files. A pattern contributes the files it matches, whatever their names are, because some writers produce files without an extension. A directory matched by a pattern is walked by the directory rules.

A path that exists is never treated as a pattern, so a file named `lit[1].parquet` still opens.

### 3. Lossless partition types

A partition column is `int64` only when every non-null value is a canonical integer, that is, `str(int(value)) == value`, and fits `int64`. Any other column is a string. Dates stay strings.

Alternatives: pyarrow inference turns `01` into `1`, which changes the value. Strings only would be simpler, but `year=2024` compared with the integer 2024 would never match.

Partition keys are taken from the path below the opened directory, or below the fixed part of a pattern. Opening `data/year=2024` therefore gives no `year` column. `partitioning=None` in `iterableargs` turns partition columns off.

### 4. Schema union from file footers

All footers are read when the source is opened. Reading 1,000 footers took 0.2 s on a local disk. Columns keep the order of their first appearance, and partition columns that are not in the files come last.

Widening covers null to any type, and integer and floating-point types to a wider type of the same family and signedness. Dictionary-encoded, large string and large binary columns are combined with their plain types, because writers choose these encodings freely and the values are the same. Everything else raises `FormatParseError`. The merge is our own small function: `pyarrow.unify_schemas(promote_options=...)` needs pyarrow 14, and the project supports 10.

### 5. Lakehouse directories are refused, not redirected

The markers are `_delta_log/`, `metadata/*.metadata.json`, `.hoodie/` and `_versions/`. They are checked at the root, in every directory between the root and a file, and above the root while the directory is a partition (`key=value`) or is named `data`. Without an explicit format the source raises `FormatDetectionError` with the format to use. Redirecting automatically was rejected because Iceberg needs catalog options that the path does not carry.

With an explicit `format="parquet"` the files are read and a `UserWarning` says that deleted or superseded rows can be included.

### 6. DuckDB gets the resolved file list

The engine calls `read_parquet([...], union_by_name=true)` and adds `hive_partitioning=true` when any file has a partition key. With that flag DuckDB reports files with different keys as an error. Without it, the keys are dropped silently.

DuckDB reads keys from the whole path, also above the opened directory. The engine therefore passes `hive_partitioning=false` when no key is below the root or when `partitioning=None`, and excludes the columns of keys that occur only above the root. If a file has a column with the name of such a key, DuckDB has already replaced its values, so the engine raises an error.

DuckDB also treats the names in the list as patterns, and `part[1].parquet` would read `part1.parquet`. The engine escapes the glob characters, for single files of every format too.

A query over a dataset reads all footers, and the engine ran one query per 1,000 rows. For datasets it now keeps one result open. Reading 30,000 rows from 300 files went from 0.39 s to 0.04 s. These rows do not go through pandas, which turns nulls into `NaN`.

The remaining differences from the `internal` engine are documented:

- Dates in partition keys become `datetime.date`.
- A column that is an integer in one file and a string in another becomes a string. The `internal` engine raises an error.
- Files with different partition keys raise an error. The `internal` engine returns null for the missing key.

## Risks / Trade-offs

- `fragment_readahead` is 2: pyarrow 10 raises an error for 1 and crashes for 0 → at most two files are read at the same time.
- Opening cost grows with the number of files → footers are read once, and the cost is documented.
- Existing users of `.parquet` directories with the `duckdb` engine see different results → the changelog lists the change as a behavior change.
- A dataset of files without an extension gives an error for the directory → the message suggests a pattern.

## Migration Plan

No migration is needed for single files. To get the old `duckdb` result for a directory, pass a custom SQL `query`.

## Open Questions

- None that block the implementation. Cloud directories and partitioned writes can follow as separate changes.
