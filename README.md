# Iterable Data

<img src="https://raw.githubusercontent.com/datenoio/iterabledata/main/docs/static/img/logo.svg" alt="Iterable Data" width="72" height="72" />

<!-- mcp-name: io.github.datenoio/iterabledata -->

Python library that reads and writes data files as a stream of dicts. It works like `csv.DictReader`, but for more than 140 formats: CSV, JSON Lines, Parquet, XML, Excel, WARC, GeoJSON, RDF, SAS and so on, compressed or not.

```python
from iterable import open_iterable

with open_iterable("data.csv.gz") as source:
    for row in source:
        print(row)  # {'id': '1', 'name': 'John'}
```

The format and the compression are taken from the file name. If the name doesn't help, the library looks at the content.

Use it to convert files, to go through files that don't fit in memory, or to read a format pandas has no reader for. For joins, grouping and plotting, use pandas or Polars.

[Documentation](https://datenoio.github.io/iterabledata/) · [Formats](https://datenoio.github.io/iterabledata/formats) · [Cookbook](https://datenoio.github.io/iterabledata/getting-started/cookbook) · [Changelog](https://github.com/datenoio/iterabledata/blob/main/CHANGELOG.md)

## Install

Python 3.10 or newer. The package is called `iterabledata`, the module is `iterable`.

```bash
pip install iterabledata
```

CSV, JSON, JSON Lines, SQLite, and the gzip, bzip2, xz and zip codecs work out of the box. Other formats need an extra:

```bash
pip install "iterabledata[parquet,excel,xml]"
```

| Extra | Adds |
|---|---|
| `parquet`, `orc`, `avro` | Parquet and Arrow, ORC, Avro |
| `excel`, `xlsb`, `ods` | XLS and XLSX, XLSB, OpenDocument |
| `xml`, `html`, `rdf` | XML, HTML tables, RDF |
| `compression` | zstd, brotli, lz4, snappy, lzo, 7z |
| `geospatial` | Shapefile, GeoPackage, KML, GML, FlatGeobuf |
| `stats` | SAS, Stata, SPSS |
| `lakehouse` | Delta Lake, Iceberg, Lance, Hudi, DuckLake |
| `duckdb` | DuckDB engine and `.duckdb` files |
| `cloud` | `s3://`, `gs://`, `az://` |
| `db`, `db-ingest` | reading from databases, writing to them |
| `dataframes` | pandas, Polars, Dask |
| `fast` | faster JSON and gzip (orjson, msgspec, ISA-L) |
| `all` | everything |

The [installation page](https://datenoio.github.io/iterabledata/getting-started/installation) has the full list. Each format page names the extra it needs.

## Usage

### Write

```python
with open_iterable("out.jsonl.zst", mode="w") as dest:
    dest.write({"id": 1, "user": {"name": "Ada", "tags": ["a", "b"]}})
    dest.write_bulk(rows)  # a list of dicts; faster than one at a time
```

### Convert

```python
from iterable.convert import convert, bulk_convert

convert("input.jsonl.gz", "output.parquet")
convert("input.csv", "output.parquet", atomic=True)  # an existing output survives a failed run
bulk_convert("raw/*.csv.gz", "processed/", to_ext="parquet")
```

Nested records stay nested if the output format allows it. In flat formats such as CSV, `{"user": {"name": "Ada"}}` becomes a `user.name` column, and lists are written as JSON strings.

### Format options

Options go in `iterableargs`. For XML, name the tag that marks a record:

```python
with open_iterable("books.xml", iterableargs={"tagname": "book"}) as source:
    ...

with open_iterable("report.xlsx", iterableargs={"page": "Sheet2"}) as source:
    ...

with open_iterable("export.csv", iterableargs={"delimiter": ";", "encoding": "cp1251"}) as source:
    ...
```

### A directory of Parquet files

A local directory or a glob pattern is read as one source. Directories named `key=value` become columns:

```python
with open_iterable("sales/") as source:  # sales/year=2024/part-0.parquet, ...
    for row in source:
        print(row)  # {'id': 1, 'amount': 9.5, 'year': 2024}
```

Partitioned datasets can be read but not written. [Details](https://datenoio.github.io/iterabledata/formats/parquet)

### Bad records

A record that can't be parsed raises an exception. To skip such records and log them:

```python
with open_iterable("data.jsonl", iterableargs={"on_error": "skip", "error_log": "errors.log"}) as source:
    ...
```

The library's own exceptions inherit from `iterable.exceptions.IterableDataError`. [Exception reference](https://datenoio.github.io/iterabledata/api/exceptions)

### DataFrames

```python
with open_iterable("data.jsonl") as source:
    df = source.to_pandas()  # also to_polars() and to_dask()
```

### DuckDB

For CSV, JSON, JSON Lines and Parquet, plain or compressed with gzip or zstd, DuckDB can do the reading. Column selection and filters then run inside DuckDB:

```python
with open_iterable(
    "data.parquet",
    engine="duckdb",
    iterableargs={"columns": ["name", "age"], "filter": "age > 18"},
) as source:
    ...
```

### Cloud storage and databases

```python
with open_iterable("s3://bucket/events.jsonl.gz") as source:
    ...

with open_iterable(
    "postgresql://localhost/mydb",
    engine="postgres",
    iterableargs={"query": "SELECT id, name FROM users"},
) as source:
    ...
```

Databases you can read from: PostgreSQL, MySQL/MariaDB, SQL Server, ClickHouse, SQLite, MongoDB, Elasticsearch/OpenSearch. [Cloud storage](https://datenoio.github.io/iterabledata/api/cloud-storage), [database engines](https://datenoio.github.io/iterabledata/api/database-engines)

## Formats

About 90 of the formats can also be written. An asterisk marks experimental support.

| | |
|---|---|
| Text and tables | CSV, TSV, PSV, SSV, CSVW, annotated CSV, LTSV, fixed width, TXT |
| JSON and binary JSON | JSON, JSON Lines, JSON-LD, BSON, MessagePack, CBOR, UBJSON, Ion, Bencode |
| Markup and config | XML, zipped XML, HTML tables, YAML, TOML, INI, HOCON, EDN |
| Columnar | Parquet, ORC, Arrow/Feather, Lance, Vortex |
| Table formats | Delta Lake, Iceberg, Hudi, DuckLake\*, Paimon\* |
| Spreadsheets and databases | XLS, XLSX, XLSB, ODS, Lotus 1-2-3\*, SQLite, DuckDB, DBF, Access\*, MySQL dump, PostgreSQL COPY |
| Statistics and ML | SAS, Stata, SPSS, RData, RDS, fst\*, PC-Axis, SDMX\*, ARFF, LIBSVM, NumPy, TFRecord, WebDataset\* |
| Science | NetCDF, HDF5, NASA CDF, Zarr\*, MATLAB\*, GRIB2\*, SEG-Y\*, miniSEED\*, CIF\*, PDB, XYZ |
| Genomics | FASTA, FASTQ, SAM, BAM, CRAM, VCF/BCF, BED, GFF3, GTF |
| Geodata | GeoJSON, GeoJSON sequences, GeoParquet, GeoPackage, Shapefile, FlatGeobuf, GML, KML, KMZ, GPX, TopoJSON, MVT, DXF, FileGDB\*, MapInfo MIF\*, ASCII grid\*, E00\*, LAS\*, BAG\*, CZML\* |
| RDF and graphs | Turtle, N-Triples, N-Quads, TriG, N3, TriX, RDF/XML, HDT\*, GraphML, GEXF, DOT |
| Web, mail, logs | WARC/ARC, CDX, MHTML, EML, MBOX, RSS, Atom, Apache logs, CEF, GELF, InfluxDB line protocol, PCAP, OTLP\* |
| Serialization | Avro, Protocol Buffers, Thrift, Cap'n Proto, FlatBuffers, FlexBuffers, ASN.1, SequenceFile, RecordIO, pickle |
| Other | TAR, vCard, iCalendar, LDIF, EDI\*, IATI\* |

Compression: gzip, bzip2, xz/lzma, zstd, lz4, brotli, snappy, lzo, zip, and 7z (read only).

[Format pages](https://datenoio.github.io/iterabledata/formats) describe options, record layout and limits. To check a format from code:

```python
from iterable.catalog import describe_format

describe_format("parquet")["writable"]  # True
```

## Good to know

- CSV has no types, so its values are read as strings.
- Not every format can be streamed. CSV, JSON, Parquet, XML, WARC and about 85 others are read in bounded memory. YAML, TOML, XLS, ODS, SAS, Stata, SPSS and about 50 others are loaded whole. `describe_format(name)["read_memory"]` tells which (`bounded` or `whole_input`).
- There is no append mode. `mode="w"` always creates a new file.
- Unpickling runs code from the file. Open pickle files only if you trust them; `iterableargs={"trust": True}` turns the warning off.

## Also in the package

- [`pipeline()`](https://datenoio.github.io/iterabledata/api/pipeline): run a function over every record and write the result
- [`iterable.ops`](https://datenoio.github.io/iterabledata/api/ops-inspect): schema inference, statistics, filters, transformations
- [`iterable.validate`](https://datenoio.github.io/iterabledata/api/validate): record validation
- [`iterable.ingest`](https://datenoio.github.io/iterabledata/api/ingest): loading records into databases
- [`aopen_iterable()`](https://datenoio.github.io/iterabledata/api/async): `async for` over a file; the I/O runs in threads
- [`iterable.ai`](https://datenoio.github.io/iterabledata/api/ai): dataset documentation written by an LLM, local or hosted
- [`iterable-mcp`](https://datenoio.github.io/iterabledata/integrations/MCP): MCP server (extra `mcp`)

If you write code with an AI assistant, give it [llms.txt](https://github.com/datenoio/iterabledata/blob/main/llms.txt) or the [skill file](https://github.com/datenoio/iterabledata/blob/main/skills/iterabledata/SKILL.md).

## Development

```bash
git clone https://github.com/datenoio/iterabledata.git
cd iterabledata
pip install -e ".[dev]"
pytest
```

Bug reports and pull requests are welcome. Start with [CONTRIBUTING.md](https://github.com/datenoio/iterabledata/blob/main/CONTRIBUTING.md): changes in behavior need a short proposal first.

## Related projects

Iterable Data is part of [Dateno](https://dateno.io). It is used in [undatum](https://github.com/datenoio/undatum), a command-line tool for data files, and [datacrafter](https://github.com/apicrafter/datacrafter), an ETL engine.

## License

Code: [MIT](https://github.com/datenoio/iterabledata/blob/main/LICENSE). Documentation and test data: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See the [license page](https://datenoio.github.io/iterabledata/license) for attribution.
