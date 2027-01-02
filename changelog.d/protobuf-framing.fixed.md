- **Protocol Buffers files can be read back.** The length before each message was written as 4 little-endian bytes, but
  read as a varint, so the reader failed on every file that the writer made. It is written as a varint now, as
  `writeDelimitedTo()` and the other Protocol Buffers libraries do.
  - Messages of 128 bytes and more are read correctly. Their length was decoded incorrectly, also in files from other
    programs.
  - **The files that are written change.** To read a file of version 1.3.0 or earlier, or to write one for a program
    that expects the old layout, use `iterableargs={"length_prefix": "fixed32"}`. The error for such a file names
    the option.
  - A message without data, such as one with only default values, is read as an empty record. It was left out.
- **Protocol Buffers files that are cut off raise `FormatParseError`.** The last message was lost without an error.
  Messages that cannot be decoded raise it too, in place of the `DecodeError` of the `protobuf` package.
  `on_error="skip"` or `"warn"` gives the messages before the error.
