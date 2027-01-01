# Parquet Format

## Description

Apache Parquet is a columnar storage format optimized for analytics workloads. It provides efficient compression and encoding schemes, making it ideal for large-scale data processing. Parquet files store data in a column-oriented format, which enables efficient compression and fast columnar access.

## File Extensions

- `.parquet` - Apache Parquet files, or a directory of Parquet files

## Implementation Details

### Reading

The Parquet implementation:
- Uses PyArrow library for reading
- Supports batch reading for efficient processing
- Automatically handles schema inference
- Can read specific columns (projection pushdown)
- Supports reading from compressed files

### Writing

Writing support:
- Uses PyArrow for writing
- Supports schema adaptation (automatically infers schema from data)
- Can use pandas for schema inference
- Supports compression (default: snappy)
- Buffers records before writing for efficiency

### Key Features

- **Columnar storage**: Efficient for analytical queries
- **Compression**: Built-in compression support (snappy, gzip, brotli, lz4, zstd)
- **Schema evolution**: Can adapt schema from data
- **Batch processing**: Efficient batch reading and writing
- **Totals support**: Can count total rows efficiently
- **Type preservation**: Maintains data types

## Usage

```python
from iterable import open_iterable

# Recommended: Using context manager (automatic cleanup)
# Basic reading
with open_iterable('data.parquet') as source:
    for row in source:
        print(row)
# File automatically closed

# Writing with options
with open_iterable('output.parquet', mode='w', iterableargs={
    'compression': 'snappy',  # or 'gzip', 'brotli', 'lz4', 'zstd'
    'use_pandas': True,       # Use pandas for schema inference
    'adapt_schema': True,     # Automatically adapt schema
    'batch_size': 10000       # Batch size for writing
}) as dest:
    dest.write({'id': 1, 'name': 'John'})
# File automatically closed

# Bulk writing (recommended for better performance)
with open_iterable('output.parquet', mode='w', iterableargs={
    'compression': 'snappy',
    'adapt_schema': True,
    'batch_size': 10000
}) as dest:
    records = [
        {'id': 1, 'name': 'John', 'age': 30},
        {'id': 2, 'name': 'Jane', 'age': 25}
    ]
    dest.write_bulk(records)
# File automatically closed

# Alternative: Manual close (still supported)
source = open_iterable('data.parquet')
try:
    for row in source:
        print(row)
finally:
    source.close()
```

## Directories and Partitioned Datasets

Spark, Trino, Hive and other tools write a table as a directory of Parquet files. `open_iterable()` reads such a directory, or a glob pattern, as one source:

```python
from iterable import open_iterable

# sales/year=2023/part-0.parquet, sales/year=2024/part-0.parquet, ...
with open_iterable('sales/') as source:
    for row in source:
        print(row)  # {'id': 1, 'amount': 9.5, 'year': 2023}

with open_iterable('sales/year=2024/*.parquet') as source:
    print(source.totals())
```

Only local paths are supported. A cloud URL (`s3://...`) must name one file. Datasets are read-only.

**Files**

- Files are read in path order. The list is fixed when the source is opened.
- A directory is searched for `*.parquet` files at any depth. A pattern reads the files it matches, whatever their names are: use `open_iterable('export/*', format='parquet')` for files without an extension.
- Names that start with `_` or `.` are skipped, such as `_SUCCESS` and `_temporary/`. Partition directories like `_key=1` are read.
- A path that exists is never a pattern: `part[1].parquet` opens that file.
- The directory name does not need the `.parquet` suffix.

**Partition columns**

- Directories named `key=value` below the opened directory, or below the fixed part of a pattern, become columns. Opening `sales/year=2024` therefore gives no `year` column.
- A column is an integer only if all its values convert without change. `month=01` stays `"01"`, and dates stay strings.
- `__HIVE_DEFAULT_PARTITION__` becomes `None`. Values are URL-decoded.
- If the file has a column with the same name, the value from the path is used.
- `iterableargs={'partitioning': None}` leaves the partition columns out.

**Columns**

- The columns are the union of the columns of all files. A column that a file lacks is `None` in its rows.
- Integers and floating-point numbers of different sizes are combined into the larger type. Any other difference raises `FormatParseError` with the column and the file.

**Lakehouse tables**

A directory of a Delta Lake, Iceberg, Hudi or Lance table raises `FormatDetectionError` with the format to use. The data files of such a table can contain deleted and superseded rows. To read them anyway, pass `format='parquet'`; a `UserWarning` is shown.

**Conversion**

`convert('sales/', 'sales.parquet', use_native_batch=True)` merges a dataset into one file. A predicate on a partition column skips the files that cannot match:

```python
from iterable.convert import convert

convert('sales/', 'sales-2024.parquet', use_native_batch=True,
        selection={'predicate': ('year', '==', 2024)})
```

`bulk_convert()` converts each file of a directory separately.

**DuckDB engine**

`engine='duckdb'` reads the same files and columns, with these differences:

| Case | `internal` | `duckdb` |
|------|------------|----------|
| Dates in partition keys | `str` | `datetime.date` |
| Integer in one file, string in another | `FormatParseError` | `str` for all rows |
| Some files lack a partition key | `None` | `FormatParseError` |
| A key above the opened directory is also a file column | Column of the file | `ReadError` |

**Performance**

The footers of all files are read when the source is opened, so the opening time grows with the number of files.

## Parameters

| Parameter | Type | Default | Required | Description |
|-----------|------|---------|----------|-------------|
| `compression` | str | `snappy` | No | Compression codec. Options: `snappy` (fast, good balance), `gzip` (good compression), `brotli` (excellent compression), `lz4` (very fast), `zstd` (balanced), `uncompressed` |
| `use_pandas` | bool | `True` | No | Use pandas for schema inference. Set to `False` to use PyArrow directly. |
| `adapt_schema` | bool | `True` | No | Automatically adapt schema from data. If `False`, must provide `keys` or `schema` parameter. |
| `batch_size` | int | `1024` | No | Batch size for reading/writing. Larger values improve performance but use more memory. Recommended: 10,000-50,000 for writing. |
| `keys` | list | None | Yes* | Column names. Required if `adapt_schema=False`. When `adapt_schema=True`, the columns are all fields of the first batch of data. |
| `schema` | list | None | No | PyArrow schema definition. Advanced option for explicit schema control. |
| `partitioning` | str | `hive` | No | Directories and patterns only. `None` leaves the partition columns out. |
| `extra_fields` | str | `raise` | No | A field that is not in the columns: `raise` raises `WriteError`, `ignore` drops it. |

\* Required when `adapt_schema=False`, optional when `adapt_schema=True`

## Error Handling

```python
from iterable import open_iterable

try:
    # Reading with error handling
    with open_iterable('data.parquet') as source:
        for row in source:
            process(row)
except FileNotFoundError:
    print("Parquet file not found")
except Exception as e:
    print(f"Error reading Parquet: {e}")

try:
    # Writing with error handling
    with open_iterable('output.parquet', mode='w', iterableargs={
        'adapt_schema': True,
        'compression': 'snappy'
    }) as dest:
        dest.write({'id': 1, 'name': 'John'})
except KeyError as e:
    print(f"Schema mismatch: {e}")
    # If adapt_schema=False, ensure all records have same keys
except Exception as e:
    print(f"Error writing Parquet: {e}")
```

### Common Errors

- **Schema mismatch**: When `adapt_schema=False`, all records must have the same keys. Use `adapt_schema=True` or ensure consistent structure.
- **New field or fraction in a later batch** (`WriteError`): The columns and their types are fixed by the first batch. Put more records in the first `write_bulk()` call, increase `row_group_size` (or `scan_limit` in `convert()`), or set `extra_fields="ignore"` to drop new fields.
- **Different types in the files of a directory** (`FormatParseError`): Read the files separately, or use `engine='duckdb'`, which turns the values into strings.
- **Missing PyArrow**: Install `pyarrow` package: `pip install pyarrow`
- **Write buffering**: Records are buffered - call `close()` or use context manager to ensure data is written

## Limitations

1. **Flat data only**: Parquet is designed for tabular/flat data structures
2. **PyArrow dependency**: Requires `pyarrow` package
3. **Schema complexity**: Complex nested schemas may require manual definition
4. **Write buffering**: Records are buffered before writing (call `close()` to flush)
5. **No streaming writes**: Schema must be known before writing (unless using adapt_schema)
6. **No partitioned writes**: A directory of Parquet files can be read but not written
7. **No cloud directories**: Directories and patterns must be local

## Compression Support

Parquet has built-in compression support:
- Snappy (default, fast compression)
- GZip (good compression ratio)
- Brotli (excellent compression ratio)
- LZ4 (very fast compression)
- ZStandard (balanced compression)

Note: Parquet compression is different from file-level compression codecs. You can use both together (e.g., `data.parquet.gz`).

## Performance Considerations

### Performance Tips

- **Use bulk operations**: Use `write_bulk()` instead of individual `write()` calls for significantly better performance
  ```python
  # Recommended: Bulk write
  with open_iterable('output.parquet', mode='w', iterableargs={
      'batch_size': 10000
  }) as dest:
      dest.write_bulk(records)  # Much faster than individual writes
  ```

- **Batch size**: Larger batch sizes improve performance but use more memory
  - Reading: Default 1024 is usually sufficient
  - Writing: Recommended 10,000-50,000 for best performance
  - Very large batches (100,000+) may cause memory issues

- **Compression**: Choose compression based on your needs
  - `snappy`: Fast compression, good balance (recommended default)
  - `gzip`: Good compression ratio, slower than snappy
  - `brotli`: Excellent compression, slower
  - `lz4`: Very fast, lower compression
  - `zstd`: Balanced compression and speed

- **Schema adaptation**: Automatic schema adaptation has overhead on first write
  - For consistent data, set `adapt_schema=False` and provide `keys` for better performance
  - For variable schemas, `adapt_schema=True` is more flexible but slower

- **Column projection**: Reading only needed columns improves performance (future enhancement)

- **Memory usage**: Parquet files are processed in batches, making them memory-efficient for large files

## Use Cases

- **Data warehousing**: Storing large analytical datasets
- **ETL pipelines**: Intermediate format for data transformation
- **Data lake storage**: Efficient storage for data lakes
- **Analytics**: Fast columnar queries

## Related Formats

- [Arrow](arrow.md) - Similar columnar format (Feather)
- [ORC](orc.md) - Another columnar format
- [Delta Lake](delta.md) - Transactional layer over Parquet
