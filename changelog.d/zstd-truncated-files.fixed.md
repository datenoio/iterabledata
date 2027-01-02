- **A truncated `.zst` file is an error.** The data ended without an error at the break, so records were lost.
  The Zstandard codec raises `EOFError` now, as gzip does. Readers that apply `on_error` handle it that way:
  CSV raises `FormatParseError` by default.
- **CSV with `on_error="skip"` or `"warn"` no longer hangs on damaged files.** It read the same error again without
  end when a compressed file was truncated or damaged, or when the text ended inside a character. The data ends there
  now. Rows after a single bad row are still read.
