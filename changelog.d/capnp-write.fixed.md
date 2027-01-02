- **Cap'n Proto files can be written.** `write()` and `write_bulk()` always failed with an `AttributeError`.
  - Each record is one packed message. Nested structs, groups, lists, enums and unions are supported.
  - A field that the schema does not have, or a value that its field cannot hold, raises `WriteError` with the
    path of the field. This includes `None` for a field that is not `Void`, two members of one union, and text
    for a `Data` field.
