# Cap'n Proto Format

## Description

Cap'n Proto is a fast data interchange format and capability-based RPC system. It's designed to be faster than Protocol Buffers and supports zero-copy reads. Cap'n Proto uses schema files to define data structures.

## File Extensions

- `.capnp` - Cap'n Proto schema files
- Binary Cap'n Proto data files (no standard extension)

## Implementation Details

### Reading

The Cap'n Proto implementation:
- Uses the `pycapnp` library (`pip install 'iterabledata[capnp]'`, version 2.0 or later)
- Requires `schema_file` and `schema_name` parameters
- Loads schema from .capnp file
- Reads binary Cap'n Proto data, packed or not packed
- Converts each message of the file to a Python dictionary
- Leaves out text, data, list and struct fields that are not set; other fields have their default value

### Writing

Writing support:
- Requires `schema_file` and `schema_name` parameters
- Writes each record as one packed message; the messages follow each other without a separator
- Raises `WriteError` for a field that the schema does not have and for a value that the field cannot hold.
  Nothing of that record is written; the records before it stay in the file

| Cap'n Proto type | Python value |
|---|---|
| `Bool` | `bool` |
| `Int8` to `Int64`, `UInt8` to `UInt64` | `int` in the range of the type, or a `float` without a fraction |
| `Float32`, `Float64` | `float` or `int`; rounded to the precision of the type, but too large for it is an error |
| `Text` | `str` |
| `Data` | `bytes` |
| `enum` | the name of the enumerant as `str`; outside a list also its number |
| `struct`, `group` | `dict` |
| `List` | `list` or `tuple` |
| `union` | `dict` with one member. The member of an unnamed union is a field of its struct |
| `Void` | `None` |

`None` is a value of `Void` only. To leave another field unset, leave it out of the record.

### Key Features

- **Schema-based**: Requires schema file and message type name
- **Fast serialization**: Zero-copy reads possible
- **Binary format**: Efficient binary serialization
- **Nested data**: Supports complex nested structures
- **Type preservation**: Maintains data types

## Usage

```python
from iterable import open_iterable

# Reading
with open_iterable('data.capnp', iterableargs={
    'schema_file': 'schema.capnp',
    'schema_name': 'MyMessage'
}) as source:
    for row in source:
        print(row)

# Writing
with open_iterable('output.capnp', mode='w', iterableargs={
    'schema_file': 'schema.capnp',
    'schema_name': 'MyMessage'
}) as dest:
    dest.write({'field1': 'value1', 'field2': 123})
    dest.write_bulk([
        {'field1': 'value2', 'address': {'city': 'Paris'}},  # a nested struct
        {'field1': 'value3', 'tags': ['a', 'b']},            # a list
    ])
```

The schema of this example is:

```capnp
@0xd4f0b1a2c3e59687;

struct MyMessage {
  field1 @0 :Text;
  field2 @1 :UInt32;
  address @2 :Address;
  tags @3 :List(Text);
}

struct Address {
  city @0 :Text;
}
```

## Parameters

- `schema_file` (str): **Required** - Path to .capnp schema file
- `schema_name` (str): **Required** - Name of the message type in the schema

## Limitations

1. **pycapnp dependency**: Requires `pycapnp` package
2. **Schema required**: Must have schema file and message type name
3. **Binary format**: Not human-readable
4. **`AnyPointer` and interfaces**: An `AnyPointer` field is read as a `pycapnp` object. Dictionaries and lists
   cannot be written to it, and interface fields cannot be written
5. **File structure**: Expects sequential Cap'n Proto messages
6. **One path for each schema**: `pycapnp` aborts the process when it loads the same schema ID from two paths
7. **Message size**: `pycapnp` does not read messages of more than 64 MiB

## Compression Support

Cap'n Proto files can be compressed with all supported codecs:
- GZip (`.capnp.gz`)
- BZip2 (`.capnp.bz2`)
- LZMA (`.capnp.xz`)
- LZ4 (`.capnp.lz4`)
- ZIP (`.capnp.zip`)
- Brotli (`.capnp.br`)
- ZStandard (`.capnp.zst`)

## Use Cases

- **High-performance RPC**: Fast inter-service communication
- **Data serialization**: Efficient data exchange
- **Real-time systems**: Low-latency data processing
- **Gaming**: Fast data serialization


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Values outside the schema**: writing a field or a value that the schema cannot hold raises `WriteError`, which names the field, for example `address.city` or `tags[1]`.
- **Damaged files**: a file that is cut off or is not Cap'n Proto data raises `FormatParseError`. `on_error='skip'` or `'warn'` gives the messages before the error.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.

## Related Formats

- [Protocol Buffers](protobuf.md) - Similar schema-based format
- [Thrift](thrift.md) - Apache Thrift format
- [FlatBuffers](flatbuffers.md) - Another fast serialization format
