# Apache Thrift Format

## Description

Apache Thrift is a cross-language serialization framework. It allows you to define data types and service interfaces in a definition file, then generate code for various languages. Thrift provides efficient binary serialization.

## File Extensions

- `.thrift` - Binary Thrift data

Binary Thrift data has no standard extension. Schema definition files have the extension `.thrift` too, but they are
not data and cannot be read. For a file with another extension, pass `'format': 'thrift'` in `iterableargs`.

## Implementation Details

### Reading

The Thrift implementation:
- Uses the `thrift` library (`pip install 'iterabledata[thrift]'`)
- Requires `struct_class` parameter (the generated Thrift struct class)
- Reads data of the Thrift binary protocol (`TBinaryProtocol`)
- Converts each struct of the file to a Python dictionary. A nested struct stays an instance of its class
- Gives a field that is not set its default value, or `None`
- Supports multiple serialized structs in one file

### Writing

Writing support:
- Requires `struct_class` parameter
- Writes each record as one struct of the Thrift binary protocol, without a separator
- Raises `WriteError` for a key that is not a field of the struct; `extra_fields="ignore"` drops it
- Raises `WriteError` for a value that the field cannot hold. Each record is read back to check this, which makes
  writing slower
- Writes nothing of a `write_bulk()` call that raises; the records before the call stay in the file

| Thrift type | Python value |
|---|---|
| `bool` | `bool`, `0` or `1` |
| `i8`, `i16`, `i32`, `i64` | `int` in the range of the type |
| `double` | `float`, `Decimal` (rounded), or an `int` that a `double` holds exactly |
| `string` | `str` |
| `binary` | `bytes` or `bytearray` |
| `struct` | an instance of the class of the nested struct, not a `dict` |
| `list` | `list`, `tuple` or `set` |
| `set` | `set`, or a `list` or `tuple` without duplicates |
| `map` | `dict` |

`None` leaves a field unset. It raises `WriteError` for a field with a default value, because the field would be read
as the default, and for an item of a list, set or map. A key that the record does not have gets the default value.

### Key Features

- **Schema-based**: Requires generated struct classes from .thrift files
- **Binary format**: Efficient binary serialization
- **Cross-language**: Compatible with many programming languages
- **Nested data**: Supports nested structs as instances of their classes, lists, sets and maps
- **Type preservation**: Maintains data types

## Usage

```python
from iterable import open_iterable
from my_thrift_module import Address, MyStruct  # Generated from .thrift file

# Reading
with open_iterable('data.thrift', iterableargs={
    'struct_class': MyStruct
}) as source:
    for row in source:
        print(row)  # row is a dict

# Writing
with open_iterable('output.thrift', mode='w', iterableargs={
    'struct_class': MyStruct
}) as dest:
    dest.write({'field1': 'value1', 'field2': 123})
    dest.write_bulk([
        {'field1': 'value2', 'address': Address(city='Paris')},  # a nested struct
        {'field1': 'value3', 'tags': ['a', 'b']},                # a list
    ])
```

The schema of this example is:

```thrift
struct Address {
  1: string city
}

struct MyStruct {
  1: string field1
  2: i32 field2
  3: Address address
  4: list<string> tags
}
```

## Parameters

- `struct_class`: **Required** - The generated Thrift struct class from .thrift file
- `extra_fields`: A key that is not a field of the struct: `raise` (default) raises `WriteError`, `ignore` drops it

## Limitations

1. **thrift dependency**: Requires `thrift` package
2. **Schema required**: Must have generated struct classes from .thrift files
3. **Binary format**: Not human-readable
4. **Struct class required**: Cannot work without the struct class
5. **File structure**: Expects sequential Thrift structs of the binary protocol; the compact and JSON protocols are
   not supported
6. **Nested structs**: Dictionaries are not converted to nested structs, and nested structs are not converted to
   dictionaries
7. **Immutable structs**: A struct with the annotation `python.immutable` can be the `struct_class` for reading, but
   not for writing. Nested structs can be immutable in both

## Compression Support

Thrift files can be compressed with all supported codecs:
- GZip (`.thrift.gz`)
- BZip2 (`.thrift.bz2`)
- LZMA (`.thrift.xz`)
- LZ4 (`.thrift.lz4`)
- ZIP (`.thrift.zip`)
- Brotli (`.thrift.br`)
- ZStandard (`.thrift.zst`)

## Use Cases

- **Cross-language services**: Inter-service communication
- **RPC frameworks**: Remote procedure calls
- **Data serialization**: Efficient data exchange
- **Microservices**: Service-to-service data exchange


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Values outside the struct**: writing a key or a value that the struct cannot hold raises `WriteError`, which names the field, for example `address.city`.
- **Damaged files**: a file that is cut off inside a struct or is not Thrift binary data raises `FormatParseError`. `on_error='skip'` or `'warn'` gives the structs before the error. A file that is cut off between two structs looks complete.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.

## Related Formats

- [Protocol Buffers](protobuf.md) - Similar schema-based format
- [Cap'n Proto](capnp.md) - Another schema-based format
- [Avro](avro.md) - Another serialization format
