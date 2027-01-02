## ADDED Requirements

### Requirement: DuckDB Engine Parquet Datasets

For a Parquet directory or glob pattern, the DuckDB engine SHALL read the same files as the `internal` engine. When both engines can read the dataset, the column names and the number of rows SHALL be the same. Differences in value types, and datasets that only one engine can read, SHALL be documented. The same file list SHALL be used for reading, counting and column validation.

#### Scenario: Column added later

- **WHEN** a dataset has a column only in its second file and is read with `engine="duckdb"`
- **THEN** the column SHALL be present, with null in the rows of the first file

#### Scenario: Leftovers of an interrupted job

- **WHEN** the directory contains `_temporary/0/part-0.parquet` and is read with `engine="duckdb"`
- **THEN** the rows of that file SHALL NOT be returned or counted by `totals()`

#### Scenario: Files with different partition keys

- **WHEN** some files have a partition key that other files lack and the dataset is read with `engine="duckdb"`
- **THEN** the engine SHALL raise an error
- **AND** it SHALL NOT drop the partition column silently

#### Scenario: Partition key above the opened directory

- **WHEN** a user opens the directory `data/year=2024` with `engine="duckdb"`
- **THEN** the rows SHALL have no `year` column, as with the `internal` engine

#### Scenario: Partition key above the directory is also a file column

- **WHEN** a user opens `data/year=2024` with `engine="duckdb"`, the files have a `year` column, and there are partition keys below the directory
- **THEN** the engine SHALL raise an error that suggests `engine="internal"`
- **AND** it SHALL NOT drop the column or replace its values silently

#### Scenario: Sequential reads of many files

- **WHEN** a user iterates over a whole dataset with `engine="duckdb"`
- **THEN** the engine SHALL NOT run a new query for each batch

### Requirement: DuckDB Engine Explicit Format

The DuckDB engine SHALL use an explicit `format` to choose the read function when the user passes one. The file extension SHALL be used only when no format is given.

#### Scenario: Parquet file without an extension

- **WHEN** a user opens a Parquet file named `export` with `engine="duckdb"` and `format="parquet"`
- **THEN** the engine SHALL use `read_parquet()` and return its rows

### Requirement: DuckDB Engine Literal File Names

An existing file whose name has glob characters SHALL be read by the DuckDB engine as this file, for every supported format.

#### Scenario: Similar file names

- **WHEN** `part[1].csv` and `part1.csv` exist and a user opens `part[1].csv` with `engine="duckdb"`
- **THEN** the rows of `part[1].csv` SHALL be returned
