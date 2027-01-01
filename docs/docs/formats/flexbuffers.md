# FlexBuffers Format

## Description

FlexBuffers is a schemaless binary serialization format developed by Google as part of FlatBuffers. Unlike FlatBuffers, FlexBuffers doesn't require a schema and is more flexible. It's designed for cases where you need a flexible, schemaless binary format.

## File Extensions

- `.flexbuf` - FlexBuffers files
- `.flexbuffers` - FlexBuffers files (alias)

## Implementation Details

### Reading

The FlexBuffers implementation:
- Uses the `flexbuffers` module of Google's `flatbuffers` package
- Reads binary FlexBuffers data
- A vector at the root gives one record per element; any other value is a single record
- Converts FlexBuffers data to Python objects

### Writing

Writing support:
- Encodes Python objects to FlexBuffers format
- Writes all records as one vector when the file is closed
- Supports nested structures

### Key Features

- **Schemaless**: No schema required
- **Binary format**: Efficient binary serialization
- **Flexible**: More flexible than FlatBuffers
- **Nested data**: Supports complex nested structures
- **Type preservation**: Maintains data types

## Usage

```python
from iterable import open_iterable

# Basic reading
with open_iterable('data.flexbuf') as source:
    for row in source:
        print(row)

# Writing
with open_iterable('output.flexbuf', mode='w') as dest:
    dest.write({'name': 'John', 'age': 30})
```

## Installation

```bash
pip install 'iterabledata[fbs]'
```

## Parameters

No specific parameters required.

## Limitations

1. **Value types**: `None`, `bool`, `int` (up to 64-bit signed), `float`, `str`, `bytes`, lists and maps with string keys. Other values, such as dates and `Decimal`, raise `WriteError` when the file is closed.
2. **Binary format**: Not human-readable
3. **Memory usage**: The whole file is loaded on open, and written records are kept in memory until close
4. **Key order**: FlexBuffers stores map keys sorted, so the original key order is not kept
5. **Less common**: Not as widely used as other formats

## Compression Support

FlexBuffers files can be compressed with all supported codecs:
- GZip (`.flexbuf.gz`)
- BZip2 (`.flexbuf.bz2`)
- LZMA (`.flexbuf.xz`)
- LZ4 (`.flexbuf.lz4`)
- ZIP (`.flexbuf.zip`)
- Brotli (`.flexbuf.br`)
- ZStandard (`.flexbuf.zst`)

## Use Cases

- **Schemaless binary**: When you need schemaless binary format
- **Flexible serialization**: Dynamic data structures
- **Game development**: Game data serialization


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.

## Related Formats

- [FlatBuffers](flatbuffers.md) - Schema-based version
- [MessagePack](msgpack.md) - Similar schemaless format
- [CBOR](cbor.md) - Another binary format
