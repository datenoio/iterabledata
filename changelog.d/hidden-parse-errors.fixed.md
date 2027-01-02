- **Cap'n Proto, Thrift and Iceberg report damaged files.** The readers took an error for the end of the data, so a
  file that was cut off lost records, or gave none, without an error. It raises `FormatParseError` now;
  `on_error="skip"` or `"warn"` gives the records before the error.
  - In Iceberg tables this was a damaged data or manifest file.
  - For FlatBuffers it was a compressed file that is cut off. The content is not decoded, so damage in it is still
    not found.
- **Cap'n Proto files give all their messages.** Only the first message of a packed file was read, and files that
  are not packed gave no records.
