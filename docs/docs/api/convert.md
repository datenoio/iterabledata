---
sidebar_position: 2
title: convert()
description: Convert data between different file formats
---

# convert()

The `convert()` function converts data between different file formats with automatic format detection, schema extraction, and efficient batch processing.

Canonical import:

```python
from iterable.convert import convert
```

## Signature

```python
convert(
    fromfile: str,
    tofile: str,
    iterableargs: dict | None = None,
    toiterableargs: dict | None = None,
    scan_limit: int = 1000,
    batch_size: int = 50000,
    silent: bool = True,
    is_flatten: bool = False,
    use_totals: bool = False,
    progress: Callable[[dict], None] | None = None,
    progress_interval: int = 1000,
    show_progress: bool = False,
    atomic: bool = False,
    use_native_batch: bool = False,
    selection: BatchSelection | dict | None = None,
    strict_native: bool = False,
    extra_fields: str = "raise",
    on_write_error: str = "raise",
    codecargs: dict | None = None,
    tocodecargs: dict | None = None,
) -> ConversionResult
```

## Parameters

### `fromfile` (str, required)

Path to the source file or database connection string. Format and compression are automatically detected from the filename. For database sources, use a connection string and specify the database engine in `iterableargs`.

### `tofile` (str, required)

Path to the destination file. Format and compression are automatically detected from the filename.

### `iterableargs` (dict, optional)

Format-specific arguments for reading the source file. Common options:
- `delimiter` - Field delimiter for CSV files
- `encoding` - File encoding for text files
- `tagname` - XML tag name
- `page` - Excel sheet/page

**Database source options** (when `fromfile` is a database connection string):
- `engine` - Database engine name (e.g., `'postgres'`, `'clickhouse'`, `'mysql'`, `'mongo'`)
- `query` - SQL query string or table name (required for SQL databases)
- `schema` - Schema name for table references (PostgreSQL)
- `database` - Database name (ClickHouse)
- `columns` - List of column names for projection
- `filter` - WHERE clause fragment for filtering
- `batch_size` - Number of rows per batch (default: 10000)
- `settings` - Query settings dictionary (ClickHouse)

See [Database Engines](/api/database-engines) for detailed database-specific parameters.

### `toiterableargs` (dict, optional)

Format-specific arguments for **writing** the destination file (delimiter, quotechar, page, and so on).

### `codecargs` / `tocodecargs` (dict, optional)

Codec options for the source and the destination, passed to `open_iterable(codecargs=...)`.
Use them to set the compression level or profile of a compressed output:

```python
convert("data.csv", "data.jsonl.gz", tocodecargs={"compression_level": 1})
convert("data.csv", "data.jsonl.zst", tocodecargs={"profile": "fast"})
```

Both are ignored when the file has no codec.

### `progress_interval` (int, optional)

Number of rows between `progress` callback invocations. Default: `1000`.

### `use_native_batch` (bool, optional)

Request a native columnar batch transfer when both endpoints support it. Default: `False`.
CSV to Parquet or Arrow IPC then streams Arrow record batches with every column as a string
(see [CSV native batches](/formats/csv#native-batches)); Parquet, Arrow, Lance and other
columnar pairs exchange batches of rows.

### `selection` (dict, optional)

Optional columns, row range, slice, or backend predicate for native batch conversion.

### `strict_native` (bool, optional)

Raise when the requested native path or selection is unsupported. Default: `False`.

### `scan_limit` (int, optional)

Number of records to scan for schema detection. Default: `1000`.

- Flat formats (CSV, XLSX, SQLite, DuckDB, Avro, Delta, ...) take their columns from these records.
- Parquet, Arrow and ORC take their columns from the first batch written. That batch has at least `scan_limit` records, also when `batch_size` is smaller, unless `on_write_error="skip"` is set.

### `batch_size` (int, optional)

Number of records to process in each batch. Larger batches improve performance but use more memory. Default: `50000`.

### `silent` (bool, optional)

If `False`, shows progress bars during conversion. Default: `True`.

### `is_flatten` (bool, optional)

If `True`, flattens records with `make_flat`: nested dictionaries and lists are written as their Python string form in one column. Default: `False`.

Without `is_flatten`, flat outputs (CSV, TSV, XLSX, ...) get one dot-notation column per nested value (e.g. `user.name`), and lists are written as JSON text.

### `extra_fields` (str, optional)

What to do with a field that is not in the output columns, because it was not seen in the first `scan_limit` rows (flat outputs) or in the first batch (Parquet, Arrow and ORC, including members of nested structures): `"raise"` raises `WriteError` naming the field; `"ignore"` drops the field and writes the row. Default: `"raise"`.

Writers opened with `open_iterable()` take the same option in `iterableargs`. SQLite and DuckDB writers opened that way add a column for a new field instead.

### `on_write_error` (str, optional)

`"raise"` raises `WriteError` with the failing batch's row range when the destination cannot write a batch. `"skip"` records the error in `errors`, adds the batch size to `rows_skipped` and continues. Default: `"raise"`.

An output that cannot be finished when it is closed raises `WriteError` with both values, because the file is incomplete.

### `use_totals` (bool, optional)

If `True`, uses total count for progress tracking (if available). Default: `False`.

### `progress` (Callable, optional)

Optional callback function that receives progress updates during conversion. The callback receives a dictionary with:
- `rows_read`: Number of rows read from source
- `rows_written`: Number of rows written to destination
- `elapsed`: Elapsed time in seconds
- `estimated_total`: Estimated total rows (if available, otherwise `None`)

The callback is invoked periodically during conversion (every 1000 rows by default).

### `show_progress` (bool, optional)

If `True`, displays a progress bar using `tqdm` (if available). Ignored if `silent=True`. Default: `False`.

### `atomic` (bool, optional)

If `True`, writes to a temporary file and atomically renames it to the destination upon successful completion. This ensures output files are never left in a partially written state, which is important for production environments. If the conversion fails or is interrupted, the original destination file (if it existed) remains unchanged and the temporary file is cleaned up.

The destination may be the source file only with `atomic=True`. Without it `convert()` raises `ValueError`, because opening the destination would empty the source.

**Local destinations only**: a URL (`s3://`, `gs://`, `az://`, and any other scheme, such as `memory://` or `file://` for Delta, Lance and Zarr) raises `ValueError` before the source is read or anything is written. Object storage has no rename, and writing straight to the URL would not be atomic: an upload that is closed after a failure publishes the rows written so far. To write to a URL, use `atomic=False`, or convert to a local file with `atomic=True` and upload it.

**Note**: Atomic writes only work on the same filesystem. If source and destination are on different filesystems, use `atomic=False` or handle the error appropriately. Default: `False`.

**Formats stored as a directory** (Delta, Lance, Zarr, Paimon): a destination that already has content is never added to, and `FileExistsError` is raised before anything is written. To replace a Delta or Lance table, pass `write_mode`:

```python
convert('input.jsonl', 'output.lance', atomic=True, toiterableargs={'write_mode': 'overwrite'})
```

The old table stays in place until the new one is complete; then the two are exchanged with two renames, so a reader can briefly find no table. Its earlier versions are not kept. To append, or to write into an existing Zarr store or Paimon warehouse, use `atomic=False`.

An output that consists of several files or directories, such as a DuckLake catalog with its data directory, cannot be moved into place: `WriteError` is raised and the destination stays as it was.

## Return Value

Returns a `ConversionResult` object containing conversion metrics:

- `rows_in`: Total number of rows read from source
- `rows_out`: Total number of rows written to destination
- `elapsed_seconds`: Total elapsed time in seconds
- `bytes_read`: Number of bytes read (if available, otherwise `None`)
- `bytes_written`: Number of bytes written (if available, otherwise `None`)
- `errors`: List of errors encountered during conversion (empty if none)
- `rows_skipped`: Rows in batches that failed with `on_write_error="skip"` (`rows_out + rows_skipped == rows_in`)

## Examples

### Simple Conversion

```python
from iterable.convert import convert

# Convert JSONL to Parquet (handles compression automatically)
convert('input.jsonl.gz', 'output.parquet')
```

### Conversion with Options

```python
from iterable.convert import convert

# Convert CSV with custom delimiter
convert(
    'input.csv.xz',
    'output.jsonl.zst',
    iterableargs={'delimiter': ';', 'encoding': 'utf-8'},
    batch_size=10000
)
```

### Flattening Nested Structures

```python
from iterable.convert import convert

# Convert JSONL to CSV with flattening
convert(
    'input.jsonl',
    'output.csv',
    is_flatten=True,
    batch_size=50000
)
```

### With Progress Tracking

```python
from iterable.convert import convert

# Show progress during conversion
convert(
    'input.parquet',
    'output.jsonl.zst',
    silent=False,  # Show progress bars
    use_totals=True  # Use total count if available
)
```

### With Progress Callback

```python
from iterable.convert import convert

def progress_callback(stats):
    print(f"Progress: {stats['rows_read']} rows read, "
          f"{stats['rows_written']} rows written, "
          f"{stats['elapsed']:.2f}s elapsed")

result = convert(
    'input.csv',
    'output.parquet',
    progress=progress_callback
)

print(f"Conversion complete: {result.rows_out} rows in {result.elapsed_seconds:.2f}s")
```

### With Progress Bar

```python
from iterable.convert import convert

# Show progress bar (uses tqdm if available)
result = convert(
    'input.jsonl.gz',
    'output.parquet',
    show_progress=True
)
```

### Converting from Database to File

```python
from iterable.convert import convert

# Convert PostgreSQL table to Parquet
convert(
    fromfile='postgresql://user:password@localhost:5432/mydb',
    tofile='users.parquet',
    iterableargs={
        'engine': 'postgres',
        'query': 'users'
    }
)

# Convert database query to JSONL with filtering
convert(
    fromfile='postgresql://localhost/mydb',
    tofile='active_users.jsonl',
    iterableargs={
        'engine': 'postgres',
        'query': 'users',
        'filter': 'active = TRUE',
        'columns': ['id', 'name', 'email']
    }
)

# Convert complex SQL query to CSV
convert(
    fromfile='postgresql://localhost/mydb',
    tofile='user_stats.csv',
    iterableargs={
        'engine': 'postgres',
        'query': '''
            SELECT 
                u.id,
                u.name,
                COUNT(o.id) as order_count
            FROM users u
            LEFT JOIN orders o ON u.id = o.user_id
            GROUP BY u.id, u.name
            HAVING COUNT(o.id) > 5
        '''
    }
)
```

**Note**: Database write support (converting to databases) is planned for future releases. Currently, only database → file conversion is supported.

```python
# Access metrics
print(f"Converted {result.rows_in} rows to {result.rows_out} rows")
print(f"Time: {result.elapsed_seconds:.2f} seconds")
```

### With Atomic Writes (Production Safety)

```python
from iterable.convert import convert

# Use atomic writes for production safety
# Ensures output file is never left in partial state
result = convert(
    'input.csv',
    'output.parquet',
    atomic=True  # Write to temp file, then atomically rename
)

# If conversion fails, original output file (if it existed) is preserved
# Temporary file is automatically cleaned up
```

### Accessing Conversion Metrics

```python
from iterable.convert import convert

result = convert('input.csv', 'output.jsonl')

# Access metrics programmatically
if result.errors:
    print(f"Encountered {len(result.errors)} errors during conversion")
else:
    print(f"Successfully converted {result.rows_out} rows")
    print(f"Throughput: {result.rows_out / result.elapsed_seconds:.0f} rows/second")
```

### Converting from Database to File

```python
from iterable.convert import convert

# Convert PostgreSQL table to Parquet
convert(
    fromfile='postgresql://user:password@localhost:5432/mydb',
    tofile='users.parquet',
    iterableargs={
        'engine': 'postgres',
        'query': 'users'
    }
)

# Convert database query to JSONL with filtering
convert(
    fromfile='postgresql://localhost/mydb',
    tofile='active_users.jsonl',
    iterableargs={
        'engine': 'postgres',
        'query': 'users',
        'filter': 'active = TRUE',
        'columns': ['id', 'name', 'email']
    }
)

# Convert complex SQL query to CSV
convert(
    fromfile='postgresql://localhost/mydb',
    tofile='user_stats.csv',
    iterableargs={
        'engine': 'postgres',
        'query': '''
            SELECT 
                u.id,
                u.name,
                COUNT(o.id) as order_count
            FROM users u
            LEFT JOIN orders o ON u.id = o.user_id
            GROUP BY u.id, u.name
            HAVING COUNT(o.id) > 5
        '''
    }
)
```

**Note**: Database write support (converting to databases) is planned for future releases. Currently, only database → file conversion is supported.

## How It Works

1. **Format Detection**: Automatically detects input and output formats from file extensions
2. **Schema Extraction**: For flat output formats, scans the first `scan_limit` records to extract schema; Parquet, Arrow and ORC use all fields of the first batch
3. **Batch Processing**: Processes data in batches of `batch_size` records for efficiency
4. **Compression Handling**: Automatically handles compression for both input and output files

## Supported Conversions

You can convert between any supported formats:
- Tabular formats: CSV, TSV, PSV, Excel, Parquet, ORC
- JSON formats: JSON, JSONL, GeoJSON
- Binary formats: BSON, MessagePack, Avro, Arrow
- Other formats: XML, YAML, and 100+ more

## Error Handling

```python
from iterable.convert import convert

try:
    # Convert with error handling
    convert('input.jsonl.gz', 'output.parquet')
except FileNotFoundError:
    print("Input file not found")
except ValueError as e:
    print(f"Conversion error: {e}")
    # Common causes: unsupported format, schema mismatch
except Exception as e:
    print(f"Unexpected error during conversion: {e}")
```

### Common Errors

- **FileNotFoundError**: Input file doesn't exist or path is incorrect
- **ValueError**: Format not supported, invalid parameters, or source and destination are the same file
- **WriteError**: A row has a field outside the output columns, a value does not fit its column, or the output cannot be finished
- **MemoryError**: Batch size too large or file too large for available memory
- **PermissionError**: Insufficient permissions to read input or write output file

## Limitations

- **Flat formats**: When converting to flat formats (CSV, Parquet), nested structures must be flattened (use `is_flatten=True`)
- **Schema detection**: Output columns come from the first `scan_limit` records (flat formats) or the first batch (Parquet, Arrow, ORC). A later new field raises `WriteError` unless `extra_fields="ignore"`
- **Memory usage**: Large `batch_size` values use more memory - adjust based on available memory
- **Format compatibility**: Some format conversions may lose data (e.g., nested structures to CSV)

## Troubleshooting

### Conversion Fails or Hangs

- **Check file formats**: Verify both input and output formats are supported
- **Check file size**: Very large files may require more memory or smaller batch sizes
- **Check permissions**: Ensure read access to input file and write access to output directory
- **Monitor memory**: Use smaller `batch_size` if running out of memory

### Data Loss or Incorrect Results

- **Nested data**: Use `is_flatten=True` when converting nested formats to flat formats
- **Schema issues**: Increase `scan_limit` if `WriteError` names a field or value that first appears later in the file
- **Encoding issues**: Specify encoding in `iterableargs` for text files
- **Type conversion**: Some formats may not preserve all data types exactly

### Performance Issues

- **Batch size**: Adjust `batch_size` - larger is faster but uses more memory
- **Compression**: Use compressed formats for better I/O performance
- **Progress tracking**: Set `silent=False` to monitor conversion progress

## Best Practices

1. **Choose appropriate batch size**: 10,000-50,000 records works well for most cases
2. **Use flattening carefully**: Only flatten when converting to flat formats
3. **Monitor progress**: Set `silent=False` for long conversions
4. **Use compression**: Compressed formats save space and often process faster
5. **Test with small files**: Test conversion logic on small samples before processing large files
6. **Handle errors**: Always wrap conversions in try/except blocks

## Bulk Conversion

The `bulk_convert()` function converts multiple files at once using glob patterns, directory paths, or file lists. It's perfect for batch ETL operations and format migrations.

### Signature

```python
bulk_convert(
    source: str,
    dest: str,
    pattern: str | None = None,
    to_ext: str | None = None,
    iterableargs: dict = {},
    toiterableargs: dict = {},
    scan_limit: int = 1000,
    batch_size: int = 50000,
    silent: bool = True,
    is_flatten: bool = False,
    use_totals: bool = False,
    progress: Callable[[dict], None] | None = None,
    progress_interval: int = 1000,
    show_progress: bool = False,
    atomic: bool = False,
    parallel: bool = False,
    workers: int | None = None,
    extra_fields: str = "raise",
    on_write_error: str = "raise",
    codecargs: dict | None = None,
    tocodecargs: dict | None = None,
    use_native_batch: bool = False,
    selection: BatchSelection | dict | None = None,
    strict_native: bool = False,
) -> BulkConversionResult
```

### Parameters

#### `source` (str, required)

Glob pattern (e.g., `'data/raw/*.csv.gz'`), directory path, or single file path. The function automatically discovers all matching files.

**Local paths only**: a URL (`s3://`, `gs://`, `https://`, `postgresql://`, ...) raises `ValueError`. Use `convert()` for a single cloud or database URL, or download the files first.

#### `dest` (str, required)

Output directory path or [cloud storage URL](cloud-storage.md) where converted files will be written. A local directory will be created if it doesn't exist.

**Cloud storage**: with `dest='s3://bucket/dir'`, `data.csv` is uploaded to `s3://bucket/dir/data.parquet`. The schemes are `s3://`, `s3a://`, `gs://`, `gcs://`, `az://`, `abfs://` and `abfss://`; any other URL raises `ValueError` before any file is converted. Pass credentials in `toiterableargs`:

```python
result = bulk_convert(
    'data/*.csv',
    's3://bucket/dir',
    to_ext='parquet',
    toiterableargs={'storage_options': {'key': '...', 'secret': '...'}}
)
```

A file whose upload fails is counted in `failed_files`. If a conversion fails after it has started to write, the object can hold the rows written up to that point. Formats that need a local path, such as Delta, Zarr and SQLite, cannot be written to a cloud URL; these files are counted in `failed_files` too.

#### `pattern` (str, optional)

Filename pattern for output files (e.g., `'{name}.parquet'`). Supports placeholders:
- `` `{name}` `` - Full filename with extension (e.g., `data.csv.gz`)
- `` `{stem}` `` - Filename without the format and compression extensions (e.g., `data`)
- `` `{ext}` `` - The format and compression extensions as one string (e.g., `csv.gz`)

If `None`, uses `to_ext` or keeps original name.

Other dots belong to the name, so that `report.v1.csv` and `report.v2.csv` get different outputs:

| Source | `{stem}` | `{ext}` | Output with `to_ext='parquet'` |
|---|---|---|---|
| `data.csv` | `data` | `csv` | `data.parquet` |
| `data.csv.gz` | `data` | `csv.gz` | `data.parquet` |
| `report.v1.2.csv` | `report.v1.2` | `csv` | `report.v1.2.parquet` |
| `traces.otlp.json` | `traces` | `otlp.json` | `traces.parquet` |

The last extension is always removed, even if it is not a known format. Two kinds of extension are removed together with the one before them: a compression extension after a known format (`.csv.gz`), and a format extension that has two parts (`.otlp.json`, `.iati.xml`, `.sdmx.xml`, `.sdmx.json`).

#### `to_ext` (str, optional)

Target file extension (e.g., `'parquet'`). Used if `pattern` is `None`. Extension replacement removes the format and compression extensions, as for `{stem}`, and adds the new one. Either `pattern` or `to_ext` must be specified.

Two sources that would be written to one output (`a.csv` and `a.jsonl` with `to_ext='parquet'`), or an output that is another source file, raise `ValueError` before anything is written. Use a pattern that keeps the names apart, such as `'{name}.parquet'`.

#### `atomic` (bool, optional)

If `True`, each file conversion uses atomic writes (writes to temporary file, then atomically renames). Needs a local `dest`; with a URL it raises `ValueError` before any file is converted. Default: `False`.

#### `parallel` (bool, optional)

If `True`, enables parallel file conversion using threading. Recommended for I/O-bound operations where multiple files can be converted concurrently. Default: `False`.

**Benefits of Parallel Conversion**:
- ✅ Faster processing for multiple files
- ✅ Better CPU utilization
- ✅ Reduced total conversion time

**When to Use Parallel**:
- Converting many files (10+ files)
- I/O-bound operations (reading from disk/network)
- Files are independent (no shared state)

**When NOT to Use Parallel**:
- Very few files (overhead may not be worth it)
- CPU-bound operations (threading doesn't help)
- Limited system resources

#### `workers` (int, optional)

Number of worker threads for parallel conversion. If `None`, uses `min(4, CPU count)`. Only used when `parallel=True`. Default: `None`.

**Choosing Worker Count**:
- **I/O-bound**: Use more workers (e.g., 8-16) to keep I/O busy
- **CPU-bound**: Use fewer workers (e.g., 2-4) to avoid context switching overhead
- **Default**: `min(4, CPU count)` works well for most cases

#### Other Parameters

All other parameters (`iterableargs`, `batch_size`, `is_flatten`, `codecargs`, `tocodecargs`,
`use_native_batch`, `selection`, `strict_native`, etc.) are passed through to the underlying
`convert()` function for each file, in sequential and parallel mode:

```python
# Keep only the id column of every Parquet file
bulk_convert("in/*.parquet", "out/", to_ext="jsonl", selection={"columns": ["id"]})
```

### Return Value

Returns a `BulkConversionResult` object containing aggregated metrics:
- `total_files`: Total number of files processed
- `successful_files`: Number of files successfully converted
- `failed_files`: Number of files that failed to convert
- `total_rows_in`: Total number of rows read across all files
- `total_rows_out`: Total number of rows written across all files
- `total_elapsed_seconds`: Total elapsed time in seconds
- `file_results`: List of `FileConversionResult` objects (one per file)
- `errors`: List of all errors encountered
- `throughput`: Rows per second (calculated property)

### Examples

#### Convert Files Matching Glob Pattern

```python
from iterable.convert import bulk_convert

# Convert all compressed CSV files to Parquet
result = bulk_convert(
    'data/raw/*.csv.gz',
    'data/processed/',
    to_ext='parquet'
)

print(f"Converted {result.successful_files}/{result.total_files} files")
print(f"Total rows: {result.total_rows_out}")
```

#### Convert with Custom Filename Pattern

```python
from iterable.convert import bulk_convert

# Convert CSV files with custom pattern
result = bulk_convert(
    'data/*.csv',
    'output/',
    pattern='{name}.parquet'  # data.csv -> data.csv.parquet
)

# Or use stem to remove original extension
result = bulk_convert(
    'data/*.csv.gz',
    'output/',
    pattern='{stem}.parquet'  # data.csv.gz -> data.parquet
)
```

#### Convert Entire Directory

```python
from iterable.convert import bulk_convert

# Convert all files in directory
result = bulk_convert(
    'data/raw/',
    'data/processed/',
    to_ext='parquet'
)
```

#### Convert with All Parameters

```python
from iterable.convert import bulk_convert

# Convert with custom batch size and flattening
result = bulk_convert(
    'data/*.jsonl',
    'output/',
    to_ext='parquet',
    batch_size=10000,
    is_flatten=True,
    iterableargs={'encoding': 'utf-8'}
)
```

#### Handle Results and Errors

```python
from iterable.convert import bulk_convert

result = bulk_convert('data/*.csv', 'output/', to_ext='jsonl')

# Check overall success
if result.failed_files > 0:
    print(f"Warning: {result.failed_files} files failed to convert")

# Access per-file results
for file_result in result.file_results:
    if file_result.success:
        print(f"✓ {file_result.source_file} -> {file_result.dest_file}")
        print(f"  Rows: {file_result.result.rows_out}")
    else:
        print(f"✗ {file_result.source_file} failed: {file_result.error}")

# Access aggregated metrics
print(f"Total throughput: {result.throughput:.0f} rows/second")
```

#### Progress Tracking

```python
from iterable.convert import bulk_convert

def progress_callback(stats):
    print(f"File {stats['file_index']}/{stats['total_files']}: "
          f"{stats['current_file']}")
    print(f"  Rows: {stats['file_rows_read']} read, "
          f"{stats['file_rows_written']} written")

result = bulk_convert(
    'data/*.csv',
    'output/',
    to_ext='parquet',
    progress=progress_callback
)
```

#### Parallel Conversion

```python
from iterable.convert import bulk_convert

# Convert multiple files in parallel for faster processing
result = bulk_convert(
    'data/raw/*.csv.gz',
    'data/processed/',
    to_ext='parquet',
    parallel=True,  # Enable parallel processing
    workers=8      # Use 8 worker threads (optional)
)

print(f"Converted {result.successful_files} files in parallel")
print(f"Total time: {result.total_elapsed_seconds:.2f}s")
```

**Parallel Conversion Notes**:
- Progress callbacks work in parallel mode (may be called out of order)
- Atomic writes are supported in parallel mode
- Errors from individual files don't stop other conversions
- Best performance when converting many files (10+)

### Error Handling

`bulk_convert()` continues processing remaining files even if one fails. Errors are collected in the result object:

```python
from iterable.convert import bulk_convert

result = bulk_convert('data/*.csv', 'output/', to_ext='jsonl')

# Check for errors
if result.errors:
    print(f"Encountered {len(result.errors)} errors:")
    for error in result.errors:
        print(f"  - {error}")

# Check per-file results
for file_result in result.file_results:
    if not file_result.success:
        print(f"Failed: {file_result.source_file}")
        print(f"  Error: {file_result.error}")
```

### Best Practices

1. **Use glob patterns**: Glob patterns are more flexible than directory paths
2. **Specify output format**: Always provide either `pattern` or `to_ext`
3. **Handle errors**: Check `failed_files` and `errors` in results
4. **Monitor progress**: Use `progress` callback for long-running conversions
5. **Test with small sets**: Test on a few files before processing large batches

## Related Topics

- [Format Conversion Use Case](/use-cases/format-conversion)
- [open_iterable()](/api/open-iterable) - Manual conversion
- [Supported Formats](/formats/)
