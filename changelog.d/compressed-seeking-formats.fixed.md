- **Compressed files that lost all records or failed are read.** They give the same records as the plain file.
  - Zstandard streams can seek, as gzip, bz2 and xz streams can. So `.zst` files of Arrow, Avro, Parquet,
    GeoParquet, ORC, JSON, GeoJSON, TopoJSON, JSON-LD, CZML, ASCII Grid and E00 are read. They raised
    `OSError` or `UnsupportedOperation`. CSV, JSONL and other formats that read forward still stream.
  - Compressed KMZ files (`.kmz.gz` and others) and `.fa.zst` and `.fq.zst` gave no records and no error.
  - Compressed XLS files (`.xls.gz` and others) raised `TypeError`.
- **FASTA and FASTQ report damaged files.** Text that cannot be decoded and a truncated gzip file ended the data
  without an error. So did a last FASTQ record with fewer than four lines. They raise `FormatParseError`;
  `on_error="skip"` or `"warn"` gives the records before the error.
