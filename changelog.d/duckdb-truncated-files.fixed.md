- **`engine="duckdb"` reports truncated `.gz` and `.zst` files.** DuckDB took the break for the end of the data, so a
  CSV file lost rows, and a JSON Lines file that broke off between two lines did too, without an error. `totals()` and
  queries gave wrong results. They raise `FormatParseError` now.
  - Gzip files with a wrong checksum raise it too.
  - `on_error="skip"` or `"warn"` gives the rows before the break.
- **`filter_expr()` and `query()` with `engine="duckdb"` no longer give rows twice.** After an error in the middle of
  the data they started again from the first row.
