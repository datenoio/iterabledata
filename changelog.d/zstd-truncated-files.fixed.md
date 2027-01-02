- **A truncated `.zst` file is an error.** The data ended without an error at the break, so records were lost.
  The Zstandard codec raises `EOFError` now, as gzip does. Readers that apply `on_error` handle it that way:
  CSV raises `FormatParseError` by default.
- **CSV with `on_error="skip"` or `"warn"` ends at the break of a truncated compressed file.** It read the same
  error again without end, for example from a `.csv.gz` file.
