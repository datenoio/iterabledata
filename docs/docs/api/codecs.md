---
sidebar_position: 12
title: Compression Codecs
description: Gzip, Brotli, Zstandard, 7z, and codec performance profiles
---

# Compression codecs

IterableData detects compression from the filename (and, when needed, from content) and wraps the underlying format reader or writer. You usually pass a path such as `data.jsonl.gz` to `open_iterable()`; you do not construct codec classes unless you need a custom stream.

Install optional codecs with:

```bash
pip install 'iterabledata[compression]'
```

Gzip, bzip2, LZMA/xz, and ZIP use the standard library and do not require the extra.

### Gzip backends

With ISA-L installed (`pip install 'iterabledata[fast]'`), gzip output at compression levels
1-2 (`profile="fast"`) is written with ISA-L, which matches zlib's ratio at those levels and is
faster; `profile="fast"` also compresses on several threads. Other levels keep zlib so the
`balanced` and `max` ratios do not change. The `backend` codec option overrides this:

```python
open_iterable("out.jsonl.gz", "w", codecargs={"backend": "isal"})    # ISA-L at any level (and for reads)
open_iterable("out.jsonl.gz", "w", codecargs={"backend": "stdlib"})  # always zlib
```

ISA-L's top level compresses less than zlib 6-9, and its read speed advantage is mostly on
x86-64, so reads use zlib unless `backend="isal"` is set. Output is always a standard gzip stream.

## Codec catalog

| Codec | Extensions | Extra | Notes |
|-------|------------|-------|-------|
| Gzip | `.gz` | (stdlib) | Default profile level 6 |
| Bzip2 | `.bz2` | (stdlib) | |
| LZMA | `.xz`, `.lzma` | (stdlib) | |
| ZIP | `.zip` | (stdlib) | Reads [one file of the archive](#archives-with-several-files). Writes an archive with one file, named without `.zip` |
| LZ4 | `.lz4` | `[compression]` | |
| Brotli | `.br` | `[compression]` | |
| Zstandard | `.zst`, `.zstd` | `[compression]` | DuckDB engine supports zstd. Formats that read from the end of the file (Parquet, ORC, Arrow, Avro) decompress it several times, as with gzip |
| Snappy | `.snappy`, `.sz` | `[compression]` | Fixed compression level. Framed streams are bounded; legacy raw blobs buffer the whole input |
| LZO | `.lzo`, `.lzop` | `[compression]` | Writes `ILZO1` block framing (not the `lzop` container). Legacy raw LZO remains readable with full buffering |
| 7-Zip | `.7z` | `[compression]` (`py7zr` 1.0 or later) | Reads [one file of the archive](#archives-with-several-files), unpacked to a temporary file first. Read only: writing raises `WriteNotSupportedError` |

A truncated file raises an error, `EOFError` for most codecs. Snappy and LZO files have no end marker: one that
breaks off exactly between two blocks looks complete. The DuckDB engine raises `FormatParseError` for truncated files.

The DuckDB engine only supports **gzip** and **zstd** codecs. Use `engine="internal"` (the default) for other codecs and for [cloud storage](/api/cloud-storage).

### Archives with several files

The ZIP and 7z codecs read one file: the first one in the archive, without counting directories and macOS
metadata (`__MACOSX/`, `.DS_Store`). If the archive holds other files, a `UserWarning` names them.
Use `member` to pick a file by its path in the archive or by its name:

```python
with open_iterable("gtfs.zip", format="csv", codecargs={"member": "stops.txt"}) as source:
    for row in source:
        print(row)
```

`ReadError` is raised when no file, or more than one, has that name. Zipped Shapefiles and
[TAR](/formats/tar) archives are read by their own formats, without these codecs.

7z files are unpacked to a temporary file when they are opened and again on `reset()`, so the disk
needs room for the unpacked data. Memory use does not depend on its size, but very repetitive data
can take a few hundred megabytes.

### Listing codecs

`list_codecs()` returns every registered codec, including plugin codecs, without importing
any optional dependency:

```python
from iterable.helpers.detect import list_codecs

for codec in list_codecs():
    print(codec["id"], codec["class_name"], codec["source"])  # gz GZIPCodec builtin ...
```

Each entry has `id` (the extension that selects the codec), `module` and `class_name`
(where the class lives) and `source` (`"builtin"` or `"plugin"`). The `id` is also accepted
as `iterableargs={"codec": ...}`, together with the aliases `gzip`, `bzip2`, `zstandard`
and `brotli`.

`CODEC_REGISTRY`, `DATATYPE_REGISTRY` and `TEXT_DATA_TYPES` in `iterable.helpers.detect`
are read-only views of the built-in metadata and do not include plugins. Use
`list_codecs()` and [`iterable.catalog`](/api/catalog) (`list_formats()`,
`describe_format()`) instead of reading or changing them.

## Usage

```python
from iterable import open_iterable

with open_iterable("data.csv.gz") as source:
    for row in source:
        print(row)

with open_iterable("out.jsonl.zst", mode="w") as dest:
    dest.write_bulk([{"id": 1}, {"id": 2}])
```

## Compression profiles

Codec constructors accept `options={"profile": "fast" | "balanced" | "max"}`.
The high-level default is `balanced`; an explicit `compression_level` always
overrides the profile. Effective settings are available on codec instances as
`effective_settings` for diagnostics. Pass the same options through
`open_iterable(..., codecargs=...)` or `convert(..., codecargs=..., tocodecargs=...)`.

| Profile | Goal | Typical settings |
| --- | --- | --- |
| `fast` | Lowest CPU cost | gzip 1, zstd 1, Brotli 1 |
| `balanced` | General ETL default | gzip 6, zstd 3, Brotli 5 |
| `max` | Highest ratio | gzip 9, zstd 19, Brotli 11 |

```python
from iterable.codecs.gzipcodec import GZIPCodec

codec = GZIPCodec("data.csv.gz", options={"profile": "fast"})
print(codec.effective_settings)
```

See [Performance](/getting-started/performance) for when compression helps or hurts throughput.
