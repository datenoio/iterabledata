- **Writing Thrift data raises `WriteError` for what the struct cannot hold.** A key that is not a field of
  `struct_class` was dropped without an error. `extra_fields="ignore"` still drops it.
  - Values that would be read as other values raise too: a text for a `bool`, a text or a `dict` for a list, a list
    with duplicates for a set, a `None` for a field with a default value or in a list of `bool`, and a large `int`
    that a `double` rounds.
  - Errors of the `thrift` library for a value of the wrong type are now a `WriteError` with the name of the field.
    This includes a `dict` for a nested struct, which must be an instance of its class.
  - `write_bulk()` writes either all records or, when it raises, none of them.
- **Immutable Thrift structs are read with their values.** With a `struct_class` that has the annotation
  `python.immutable`, all fields of all records were `None` without an error.
- **Thrift values of more than 16 MB can be read.** They were reported as a damaged file. Struct classes that are
  generated with the option `slots` can be read too.
