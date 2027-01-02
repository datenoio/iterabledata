# parquet-dataset Specification

## Purpose
Reading a local directory or glob pattern of Parquet files as one source: selection of the files, Hive partition columns, union of the file schemas, pushdown, and protection of lakehouse tables.

## Requirements
### Requirement: Parquet Directory and Glob Sources

In read mode, `open_iterable()` SHALL read a local directory of Parquet files, or the files matched by a local glob pattern, as one source. The files SHALL be read in path order. The list of files SHALL be fixed when the source is opened. An existing path SHALL NOT be treated as a pattern.

#### Scenario: Directory with the Parquet suffix

- **WHEN** a user calls `open_iterable("sales.parquet")` and `sales.parquet` is a directory with several Parquet files
- **THEN** iteration SHALL yield the rows of all files in path order

#### Scenario: Directory without a suffix

- **WHEN** a user calls `open_iterable("sales")` and the directory contains `.parquet` files at any depth
- **THEN** the source SHALL be detected as Parquet and its rows SHALL be returned

#### Scenario: Recursive glob pattern

- **WHEN** a user calls `open_iterable("sales/**/*.parquet")`
- **THEN** the rows of all matched files SHALL be returned in path order

#### Scenario: File name with glob characters

- **WHEN** a file named `part[1].parquet` exists and a user opens that path
- **THEN** that single file SHALL be read

#### Scenario: Output inside the source directory

- **WHEN** a user converts the directory `sales` to `sales/all.parquet`
- **THEN** the output SHALL contain each source row exactly once

### Requirement: Dataset File Selection

A directory source SHALL include only files with the `.parquet` extension. Files and directories whose name starts with `_` or `.` SHALL be skipped, except directories of the form `key=value`.

#### Scenario: Sidecar files

- **WHEN** the directory also contains `_SUCCESS`, `.part-0.parquet.crc` and `readme.txt`
- **THEN** these files SHALL be ignored

#### Scenario: Leftovers of an interrupted job

- **WHEN** the directory contains `part-0.parquet` and `_temporary/0/part-0.parquet`
- **THEN** only the rows of the first file SHALL be returned

#### Scenario: No Parquet files

- **WHEN** a directory opened with `format="parquet"` has no matching files, or a pattern matches nothing
- **THEN** opening SHALL raise a `FileNotFoundError` that names the path

### Requirement: Hive Partition Columns

Path components of the form `key=value` below the opened directory, or below the fixed part of a pattern, SHALL become columns. Values SHALL be URL-decoded, and `__HIVE_DEFAULT_PARTITION__` SHALL become null. A partition column SHALL be an integer only when every non-null value converts to an integer and back without change; otherwise it SHALL be a string. The user SHALL be able to turn partition columns off with `partitioning=None`.

#### Scenario: Integer partition

- **WHEN** the files are under `year=2023/` and `year=2024/`
- **THEN** each row SHALL have an integer `year`

#### Scenario: Leading zeros are kept

- **WHEN** the files are under `month=01/` and `month=12/`
- **THEN** `month` SHALL be `"01"` and `"12"`

#### Scenario: Null and encoded values

- **WHEN** the files are under `city=__HIVE_DEFAULT_PARTITION__/` and `city=New%20York/`
- **THEN** `city` SHALL be `None` and `"New York"`

#### Scenario: Partition key is also a file column

- **WHEN** a file under `year=2024/` has its own `year` column
- **THEN** the row SHALL have one `year` column with the value from the path

#### Scenario: Partition columns turned off

- **WHEN** a user passes `iterableargs={"partitioning": None}`
- **THEN** the rows SHALL contain only the columns stored in the files

### Requirement: Union of File Schemas

The columns of a dataset SHALL be the union of the columns of all its files. A column missing from a file SHALL be null in the rows of that file. Integer and floating-point types SHALL be widened within the same family and signedness. Types that store the same values in another encoding (dictionary-encoded, large string, large binary) SHALL be combined. Other type differences SHALL raise an error and SHALL NOT convert values silently.

#### Scenario: Column added later

- **WHEN** the first file has the column `id` and the second file has `id` and `note`
- **THEN** all rows SHALL have `note`, with null in the rows of the first file

#### Scenario: Integer widening

- **WHEN** a column is `int32` in one file and `int64` in another
- **THEN** all values SHALL be returned unchanged

#### Scenario: Different encodings of strings

- **WHEN** a column is a dictionary-encoded string in one file and a large string in another
- **THEN** all values SHALL be returned as strings

#### Scenario: Incompatible types

- **WHEN** a column is an integer in one file and a string in another, and the `internal` engine is used
- **THEN** opening SHALL raise `FormatParseError` with the column name, both types and the file path

#### Scenario: Corrupt file

- **WHEN** one file of the dataset is not a valid Parquet file
- **THEN** opening SHALL raise `FormatParseError` that names this file

### Requirement: Lakehouse Table Directories

A directory or pattern whose files belong to a Delta Lake, Iceberg, Hudi or Lance table SHALL NOT be read as plain Parquet unless the user passes `format="parquet"`.

#### Scenario: Delta directory without an explicit format

- **WHEN** a user opens a directory that contains `_delta_log/` without a format, with either engine
- **THEN** the system SHALL raise an error that tells the user to pass `format="delta"`

#### Scenario: Explicit Parquet format

- **WHEN** a user opens the same directory with `format="parquet"`
- **THEN** the Parquet files SHALL be read
- **AND** a `UserWarning` SHALL state that deleted or superseded rows can be included

### Requirement: Dataset Cursor, Totals and Memory

A dataset source SHALL follow the same cursor rules as a single Parquet file. Peak memory SHALL be bounded by the batch and row-group size, not by the size of the dataset.

#### Scenario: Mixed row and bulk reads

- **WHEN** a user mixes `read()` and `read_bulk()` across a file boundary
- **THEN** each row SHALL be returned exactly once and in order

#### Scenario: Reset

- **WHEN** a user calls `reset()` after reading some rows
- **THEN** the next read SHALL return the first row again

#### Scenario: Totals

- **WHEN** a user calls `totals()`
- **THEN** it SHALL return the number of rows in all files without reading the column data

### Requirement: Dataset Selection Pushdown

Native batch reads of a dataset SHALL support the column projection, structured predicates, row ranges and slices that a single Parquet file supports. Results SHALL equal the results of row iteration with the same selection.

#### Scenario: Predicate on a partition column

- **WHEN** a selection has the predicate `("year", "==", 2024)` and `year` is a partition column
- **THEN** the column data of files in other partitions SHALL NOT be read

#### Scenario: Projection of file and partition columns

- **WHEN** a selection requests one file column and one partition column
- **THEN** the rows SHALL contain exactly these two columns

### Requirement: Dataset Sources Are Read-Only

Opening an existing directory as Parquet for writing SHALL fail with a clear error, and no existing file SHALL be changed. In write mode, glob characters SHALL be an ordinary part of the file name.

#### Scenario: Write to a directory

- **WHEN** a user calls `open_iterable("sales.parquet", mode="w")` and `sales.parquet` is a directory
- **THEN** the system SHALL raise an error that says partitioned writes are not supported
- **AND** the directory content SHALL stay unchanged

#### Scenario: Write to a name with glob characters

- **WHEN** a user calls `open_iterable("part[1].parquet", mode="w")`
- **THEN** a file with exactly this name SHALL be written

