# Protocol Buffers Format

## Description

Protocol Buffers (protobuf) is a language-neutral, platform-neutral extensible mechanism for serializing structured data. It's developed by Google and is widely used for data serialization in distributed systems, APIs, and data storage.

## File Extensions

- `.pb` - Protocol Buffers files
- `.protobuf` - Protocol Buffers files (alias)

## File Layout

A file is a sequence of messages of one type. Each message follows its length in bytes, which is a varint:

```
[length][message][length][message]...
```

This is the usual layout for several messages in one file. These functions read and write it too:

- Java: `writeDelimitedTo()` and `parseDelimitedFrom()`
- C++: `SerializeDelimitedToOstream()` and `ParseDelimitedFromZeroCopyStream()`
- Python: `google.protobuf.proto.serialize_length_prefixed()` and `parse_length_prefixed()`

A file with one serialized message and no length, as `SerializeToString()` returns it, has a different layout and cannot be read.

### Files written by version 1.3.0 and earlier

Earlier versions wrote each length as 4 little-endian bytes, which the reader could not read back. Reading such a file raises `FormatParseError`. Use `length_prefix` to read it:

```python
with open_iterable('old.pb', iterableargs={
    'message_class': MyMessage,
    'length_prefix': 'fixed32'
}) as source:
    for row in source:
        print(row)
```

The layout is not detected, because some files are valid in both. For a program that expects the old layout, write with the same option.

## Implementation Details

### Reading

The Protobuf implementation:
- Uses `protobuf` library for reading
- Requires `message_class` parameter (the generated message class)
- Reads messages sequentially from binary stream
- Converts protobuf messages to Python dictionaries
- Reads the varint length before each message
- Returns a message without data as an empty dictionary

### Writing

Writing support:
- Serializes dictionaries to protobuf messages
- Requires `message_class` parameter
- Writes the length of each message as a varint, then the serialized message

### Key Features

- **Schema-based**: Requires generated message classes from .proto files
- **Binary format**: Efficient binary serialization
- **Type preservation**: Maintains data types
- **Nested data**: Supports complex nested structures
- **Cross-language**: Compatible with many programming languages

## Usage

```python
from iterable import open_iterable
from my_proto_pb2 import MyMessage  # Generated from .proto file

# Reading
with open_iterable('data.pb', iterableargs={
    'message_class': MyMessage
}) as source:
    for row in source:
        print(row)  # row is a dict

# Writing
with open_iterable('output.pb', mode='w', iterableargs={
    'message_class': MyMessage
}) as dest:
    dest.write({'field1': 'value1', 'field2': 123})
```

## Parameters

- `message_class`: **Required** - The generated protobuf message class from .proto file
- `length_prefix`: Encoding of the length before each message: `'varint'` (default) or `'fixed32'`, the 4 little-endian bytes that version 1.3.0 and earlier wrote

## Limitations

1. **protobuf dependency**: Requires `protobuf` package
2. **Schema required**: Must have generated message classes from .proto files
3. **Binary format**: Not human-readable
4. **Message class required**: Cannot work without the message class
5. **Length-delimited files only**: A single message without a length before it cannot be read

## Compression Support

Protobuf files can be compressed with all supported codecs:
- GZip (`.pb.gz`)
- BZip2 (`.pb.bz2`)
- LZMA (`.pb.xz`)
- LZ4 (`.pb.lz4`)
- ZIP (`.pb.zip`)
- Brotli (`.pb.br`)
- ZStandard (`.pb.zst`)

## Use Cases

- **APIs**: Data serialization in APIs
- **Distributed systems**: Inter-service communication
- **Data storage**: Efficient binary storage
- **Microservices**: Service-to-service data exchange


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Damaged files**: a file that is cut off inside a message or its length, or that has a message that cannot be decoded, raises `FormatParseError`. `on_error='skip'` or `'warn'` gives the messages before the error. A file that is cut off between two messages looks complete.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.

## Related Formats

- [Cap'n Proto](capnp.md) - Similar schema-based format
- [Thrift](thrift.md) - Apache Thrift serialization
- [Avro](avro.md) - Another schema-based format
