# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).


## [Unreleased]

### Added

- **Parquet directories and glob patterns are read as one source.** `open_iterable("sales/")` and
  `open_iterable("sales/**/*.parquet")` work with the `internal` and `duckdb` engines and in `convert()`.
  - `key=value` directories become columns. They are integers only when that does not change a value:
    `month=01` stays `"01"`. `iterableargs={"partitioning": None}` leaves them out.
  - The columns are the union of the columns of all files. Types that cannot be combined without changing
    values raise `FormatParseError`.
  - Predicates on partition columns skip the files that cannot match.
  - Datasets are local and read-only.
- **SDMX data files** from statistical offices and central banks, read-only and experimental: `sdmx-ml` (XML
  of SDMX 2.1, 3.0 and 3.1, needs the `xml` extra) and `sdmx-json` (versions 1.0 and 2.x). Each observation is
  one flat record with its dimensions, `TIME_PERIOD`, `OBS_VALUE` and the attributes of all levels.
  - Names `*.sdmx.xml` and `*.sdmx.json` select the formats. An `.xml` file is recognized by its content;
    for other `.json` files use `format="sdmx-json"`.
  - Truncated files, error messages of the service and data marked for deletion raise `FormatParseError`.
    The option `include_action` returns deleted data with the column `ACTION`.

### Changed

- **`engine="duckdb"` gives other results for a directory named `*.parquet`.** Columns that only some files
  have are no longer dropped, files in `_temporary/` and other names that start with `_` or `.` are no
  longer read, missing values are `None` instead of `NaN`, and dates in partition keys are `datetime.date`.
- A Delta Lake, Iceberg, Hudi or Lance directory opened without a format raises `FormatDetectionError` with
  the format to use. `engine="duckdb"` read the data files of such a directory if its name ended in
  `.parquet`, including rows that the table had deleted. `format="parquet"` still reads them, with a
  `UserWarning`.
- Opening an existing directory as Parquet with `mode="w"` raises `WriteNotSupportedError` instead of
  `IsADirectoryError`.
- The `db-ingest` extra includes `clickhouse-connect` and `pyodbc`, so it has the drivers for all databases
  that `ingest.to_db()` supports. SQL Server also needs a system ODBC driver and, on macOS and Linux,
  the unixODBC library. The ingestion documentation named the `db` extra, which has the drivers for reading.
- An `.xml` file with an SDMX data message opens with the SDMX reader if neither `tagname` nor `format` is
  given. Reading it failed before, but `list_tables()` returned its tags; use `format="xml"` for that.
  `detect_file_type()` with the content of such a file also returns the SDMX reader.
- Files named `*.sdmx.json` open with the SDMX reader instead of the JSON reader, and `bulk_convert()`
  removes `.sdmx.json` and `.sdmx.xml` whole from the output name.

### Fixed

- **Truncated XML-based files raise `FormatParseError`.** A file that breaks off, for example after an
  interrupted download, gave the records before the break and no error; for some of them the last record
  was incomplete. This applies to XML, ZIP XML, IATI, RDF/XML, GML, KML, KMZ and GPX.
  - `on_error="skip"` or `"warn"` gives the complete records before the break, without the incomplete one.
  - Complete files with small mistakes, such as a control character or text after the root element, are read
    as before.
  - XML, ZIP XML, IATI and RDF/XML: an unescaped `<` in a text raises too. The parser ignores everything
    after it, so the rest of the records was lost without an error.
  - A file without any XML element, such as an error page saved as `.kml`, raises instead of giving no
    records. So does a truncated compressed file in KML and GPX.
  - IATI, RDF/XML and GML: an empty or truncated compressed file raises `FormatParseError` instead of
    `XMLSyntaxError`, `EOFError` or `ReadError`. A KMZ file that is not a valid ZIP raises it instead of a
    plain `ValueError`.
- **XML-based files with a comment, a processing instruction or an unknown entity inside a record are read
  completely.** XML, ZIP XML, IATI, RDF/XML and GML raised an error for most of them. KML and KMZ left out
  text or the whole Placemark, GPX gave an empty text and no `ele`, and RDF/XML triples gave a blank node
  instead of the text, all without an error.
  - A comment or a processing instruction has no effect: `a<!-- c -->b` is read as `ab`.
  - An entity that the document does not define, such as `&nbsp;`, stays in the text as it is written:
    `a&nbsp;b`. So does one that the document type defines, because entities are not resolved. In
    coordinates and GPX `ele`, the entities of HTML count as their characters.
  - After an unknown entity the parser left out every `&amp;`, `&lt;` and `&gt;` in the rest of the file,
    also in other records. They are read now.
- **Indented GML and RDF/XML files keep nested elements.** With a line break or spaces before the first
  nested element, as in most files, the element was read as an empty text and its content was lost without
  an error. Indented files now give the same records as files without indentation, so the records read from
  existing files change:
  - GML: `<w>`, a line break and `<z>1</z></w>` gives `{"w": {"w": {"z": "1"}}}` instead of `{"w": ""}`. This
    includes a geometry in an element with its own name, such as `the_geom`: it is in the properties as well
    as in `geometry`.
  - GML: an element with both text and nested elements gives both, with the text in `#text`. It gave only the
    text: `<w>a<z>1</z></w>` was `{"w": "a"}` and is `{"w": {"w": {"z": "1", "#text": "a"}}}`.
  - RDF/XML triples: a property with a nested description has this description as its object instead of an
    empty `literal`. A property with both text and nested elements still gives the text.
  - An element with only white space still gives an empty text.
- **RDF/XML triples connect nested descriptions and blank nodes.** The records read from existing files change:
  - Blank nodes are named `_:bnode_1`, `_:bnode_2` and so on. The names are unique in a file and the same on
    each read and after `reset()`. They were memory addresses: different nodes could share a name, and each
    read gave other names. The names of two files are now often the same, so rename the nodes before you put
    their records together.
  - The object of a property with a nested description is the `subject` of this description, with type `uri` if
    it has `rdf:about`. It was the name of a blank node that no record had.
  - `rdf:nodeID="x"` gives the name `_:x`, on a description and on a property. It was ignored.
  - A property with `rdf:parseType="Resource"` gives a record of its own, so these files give more records. Its
    content was lost.
  - A property with `rdf:parseType="Literal"` gives its XML content with the datatype `rdf:XMLLiteral`:
    `some <b>bold</b> text` was `some`. Descriptions in this content are no longer records.
  - The writer writes blank nodes as `rdf:nodeID` without `_:`, which is not valid there, also for objects, which
    were written as text. Records without a `subject` are separate blank nodes instead of one resource `_:bnode`.
- **XML-based files with an unescaped `&` keep their text.** `AT & T` was read as `AT  T`, and after the first
  such `&` the parser left out every `&amp;`, `&lt;` and `&gt;` in the rest of the file, also in other records,
  without an error. This applies to XML, ZIP XML, IATI, RDF/XML, GML, KML, KMZ and GPX.
  - Every `&` that does not start a reference is read as it is written. So is a reference to a character that
    XML does not allow, such as `&#0;`.
  - An unknown entity in an attribute is read as it is written too: `k="a&nbsp;b"` gave `ab`. Entities that the
    document type defines, such as `&xsd;` in RDF/XML, are still resolved there.
  - A truncated file whose last tag has the name of the root element, and that also has an unescaped `&`,
    raises `FormatParseError`. It was taken for a complete one.
  - Files in UTF-32, ISO-2022 and HZ encodings are read as before.
- **XML-based files with another mistake keep `&amp;`, `&lt;` and `&gt;` in their texts.** After a control
  character, a `--` inside a comment, a `]]>` in a text, a wrong end tag or any other mistake that the parser
  passes over, it left out every later `&amp;`, `&lt;`, `&gt;`, `&quot;` and `&apos;` in a text, also in other
  records, without an error: `x &amp; y` was read as `x  y`. This applies to XML, ZIP XML, IATI, RDF/XML, GML,
  KML, KMZ and GPX.
  - Files in UTF-32, ISO-2022 and HZ encodings are read as before.
  - An entity that the document type defines, such as `&co;`, is still left out in a text after such a mistake.
- **XML-based files with an unescaped `]]>` keep their text.** The parser left out the text before a `]]>` that
  does not end a CDATA section, often back to the last tag, without an error: `x ]]> y` was read as `]> y`. This
  applies to XML, ZIP XML, IATI, RDF/XML, GML, KML, KMZ and GPX.
  - Such a `]]>` no longer counts as a mistake. So an entity that the document type defines stays in a text after
    it, and a truncated file whose last tag has the name of the root element raises `FormatParseError`.
  - Files in Shift_JIS, GBK, GB18030 and Big5: a letter that has the byte of a `]`, followed by `]>`, no longer
    counts as the end of a CDATA section. An `&` after it was read as `&#38;`.
  - Files in UTF-32, ISO-2022 and HZ encodings are read as before.
- **`prefix_strip=False` keeps the namespace prefixes in XML, ZIP XML and RDF/XML**
  (`parse_as_triples=False`), as documented. It had no effect.
  - Elements and attributes at every level have the names that the document has: `dc:title`, `@xml:lang`.
    The XML writer can write these names. Elements with the same name in two namespaces are no longer
    joined into a list.
  - The default, `prefix_strip=True`, gives the same records as before. Code that sets `False` gets other
    names now.
- **`prefix_strip=False` keeps the namespace prefixes in the property names of GML**, as documented. It had
  no effect. A feature with both `gml:name` and `app:name` has these two properties; with the default,
  `prefix_strip=True`, it has one property `name` with both values. Such names cannot be written back to GML.
- **GML features keep all values of a repeated property.** Only the last one was kept, without an error. They are
  joined into a list now, as in XML. **This changes the default output for affected files:**
  - `<use>shop</use><use>flat</use>` gives `{"use": ["shop", "flat"]}` instead of `{"use": "flat"}`.
  - `<gml:name>G</gml:name><app:name>A</app:name>` gives `{"name": ["G", "A"]}` instead of `{"name": "A"}`. Use
    `prefix_strip=False` to get two properties with single values.
  - A property that occurs once in a feature is still a single value, so a file can have both forms. Converting
    such a file to Parquet raises `WriteError`, as it does for XML; `is_flatten=True` writes the properties as
    text. The GML writer writes a list as one text, `['shop', 'flat']`.
- The KML documentation no longer lists `prefix_strip`. It never had an effect, because the names of KML
  elements do not get into the features. The argument is still accepted.
- **RDF/XML output is valid for records read with `parse_as_triples=False`.** An attribute such as `@about` was
  written as an element `<@about>`, which no XML parser accepts. Nested elements, lists and missing values were
  written as the text of the Python value, such as `{'@lang': 'en', '#text': 'T'}` or `None`. None of this gave
  an error.
  - They are attributes, nested, repeated and empty elements now, as in XML output. An empty list writes nothing.
  - `@about`, `@resource` and the other attributes that RDF/XML defines get the prefix `rdf:`, and `@lang` gets
    `xml:`.
  - With `parse_as_triples=False`, `subject` is written. It was left out, so `dc:subject` was lost.
- Reading an `.xml` file without `tagname` says that the parameter is required and how to pass it. The
  message was `'XMLIterable' object has no attribute 'tagname'`, and `on_error="skip"` gave no records.
- **PostgreSQL ingestion works with psycopg 3.** `ingest.to_db(dbtype="postgresql")` always failed with
  `psycopg is required for PostgreSQL ingestion`, also with `psycopg[binary]` installed, because of an import
  of `psycopg.pool`, which does not exist. After that, every insert failed on a method that psycopg 3
  connections do not have.
  - An upsert of rows with only key columns leaves existing rows as they are. It was a syntax error.
  - Column and table names can have `%` in them.
  - The connection is closed when the ingestion fails.
- `engine="duckdb"` uses an explicit `format`. A Parquet or JSON Lines file without an extension was parsed
  as CSV.
- `engine="duckdb"` reads the file `part[1].csv` when it exists. It was treated as a pattern, and the rows of
  `part1.csv` were returned without an error.
- **`ingest.to_db()` reports what it stored when it fails.** With PostgreSQL, MySQL, SQLite, SQL Server and
  ClickHouse, `rows_processed` and `rows_inserted` were 0 after an error, although the batches before it were
  in the table. `rows_inserted` is now the number of rows in these batches, and `rows_processed` the number
  of rows read.
- MySQL ingestion: an upsert of rows with only key columns leaves existing rows as they are. The statement had
  an empty `ON DUPLICATE KEY UPDATE` clause.
- MySQL, SQLite, SQL Server and ClickHouse ingestion closes the connection when it fails.
- **DuckDB ingestion stores a batch completely or not at all.** When a row was rejected, the rows before it in
  the same batch stayed in the table, but `rows_inserted` did not count them.
- DuckDB ingestion with `batch=1` inserts one row at a time. The first batch had two rows.
- MongoDB ingestion: when a document is rejected, `rows_inserted` also counts the documents before it in the same
  batch, which stay in the collection.
- DuckDB and MongoDB ingestion closes the connection when it fails. DuckDB also left it open when the source
  had no rows.
- **ZIP XML: files without records no longer end the reading.** When a file in the archive, other than the
  first one, had no element with the name in `tagname`, the records of all files after it were lost without
  an error. Other subclasses of `ZIPSourceWrapper` were affected too.
- ZIP XML: reading without `tagname` raises `FormatParseError`, which says that the parameter is required. It
  gave no records and no error.
- **ZIP XML: `.zip` files open with `"format": "zipxml"`.** They raised `ValueError: ZIPXMLSource requires a
  filename`, because `.zip` selected the ZIP codec. Only files with the extension `.zipxml` could be opened.
  The documentation showed `open_iterable("archive.zip")` without the format, which does not work.
- **ZIP XML: a `for` loop goes on from the current position**, as in the other formats. It opened the first file
  again but went on with the old XML reader, so a second loop lost the records of the first file, and a loop
  after `read()` could give a record twice. A second loop now gives no records; call `reset()` to start again.
  This applies to all subclasses of `ZIPSourceWrapper`. `validation_hook` and `read_ahead`, which were ignored
  in loops, work now.
- ZIP XML: directories in the archive and macOS metadata (`__MACOSX/`, `.DS_Store`) are passed over, and an
  archive without files gives no records. Directories raised `XMLSyntaxError`, and an empty archive `TypeError`.
- ZIP XML: files that are not XML, such as `readme.txt`, are passed over. Files with the extension `.xml` are
  always read, and files with other names if their content starts with `<`. `list_tables()` gives the same
  files; it left out XML files with other names.

## [1.3.0] - 2027-01-01

### Changed

- **Faster InfluxDB Line Protocol, N-Triples and N-Quads parsing.** The character-by-character
  scans are replaced with regular expressions: about 3.3x faster per line for Line Protocol and
  2.4x for N-Triples and N-Quads. Records are unchanged.
- **`bulk_convert()` gives other file names to compressed sources.** With `to_ext="parquet"` or
  `pattern="{stem}.parquet"`, `data.csv.gz` is now written to `data.parquet`, as documented, instead
  of `data.csv.parquet`. Code that looks for the old names must change, and a repeated run leaves the
  files with the old names in place. `pattern="{name}.parquet"` is not affected.
  - Compound format extensions are removed whole: `traces.otlp.json` gives `traces.parquet` instead
    of `traces.otlp.parquet`, also for `.iati.xml`.
  - Other dots stay in the name: `report.v1.2.csv` still gives `report.v1.2.parquet`. `{ext}` no longer
    repeats them: it is `csv` for this file instead of `v1.2.csv`.
  - `data.csv` and `data.csv.gz` in one call now have the same output name, which raises `ValueError`
    before anything is written. Use `pattern="{name}.parquet"` to keep them apart.
- `open_iterable()` raises `ValueError` for modes other than `r`, `w`, `rb` and `wb`. Mode `"a"` was
  accepted without appending.
- NumPy output: a missing value is `NaN` instead of `0.0`, and a text value raises `WriteError`.
- EML and MHTML output: a second record raises `WriteError`; only one was kept before.
- Writers of text formats raise `WriteError` for a record that the format cannot hold, where they wrote
  an empty, made-up or broken record before. A `convert()` that used to finish with such a file now
  fails; `on_write_error="skip"` leaves these rows out. See "Fixed" for the formats.
- Opening a file with `mode="w"` no longer empties it at once. That happens with the first data that
  reaches the file, or when it is closed without any.
- HOCON output keeps keys that start with an underscore, except `_key`.
- TOML and iCalendar outputs are written when the file is closed and hold the records in memory.

### Fixed

- **`pipeline(atomic=True)` keeps the old file when it fails.** `open_iterable(..., mode="w")` emptied the
  file before the pipeline started, so a failure left an empty file instead of the original.
  - Compressed destinations (`.csv.gz` and the other codecs) are atomic too. `atomic=True` had no effect
    on them, and a failed pipeline left part of the new output.
  - It works with `reset_iterables=False` for CSV and the other formats that failed with
    `I/O operation on closed file`, for JSON-LD, and for JSON, KML, GML and Avro in a `with` block.
  - Closing NumPy and Paimon row outputs twice, as `with` does after a pipeline, no longer writes the
    file again.
- **`pipeline()` to compressed CSV, JSON and CZML** wrote the header row or the opening bracket twice:
  CSV files had an extra row, and JSON and CZML files could not be read.
- **CEF: extension fields are read correctly.** `src=10.0.0.1 dst=2.1.2.2` was read as one field `src` with
  the value `10.0.0.1 dst=2.1.2.2`, and `dst` was lost. This changes the values read from existing files.
  - A value ends where the next `key=` begins, so it can contain spaces.
  - Pipes in the extension no longer cut it off, and backslashes are decoded as the specification says;
    before, all of them were removed, so `\n` was read as `n`.
  - Values are not URL-decoded any more: `%20` in a `request` URL stays as it is.
  - Header fields are escaped on write; a `|` in them moved the fields after it.
- **Writing to `.zip` works** (`open_iterable("data.csv.zip", mode="w")`, `convert()`). It raised `IndexError`
  and emptied an existing file. The archive holds one file, `data.csv`. Writing to `.7z` raises
  `WriteNotSupportedError` and leaves the file as it is, and an archive without files raises `ReadError`.
- **No silent data loss in text formats.** `convert()` reported success for these:
  - Flat rows written to InfluxDB Line Protocol, N-Triples, N-Quads, KML, GML, LIBSVM and MBOX gave empty
    records, and to XYZ and PDB atoms at 0, 0, 0. They raise `WriteError`.
  - A line break in a value broke the record in LTSV, CDX, XYZ, PDB, vCard and CEF. vCard and CEF extension
    values escape it; the others, and CEF header fields, raise `WriteError`, as they do for other
    characters that have no escape.
  - `None` was written as the text `None` in Line Protocol, vCard, CEF, KML and MBOX. It is now left
    out, or an empty property in KML.
  - vCard values were cut at the first comma when read back; commas and semicolons are escaped.
  - KML and GML lost geometries other than Point, LineString and Polygon, which now raise `WriteError`,
    and the columns of a flat row next to its `geometry`, which are now properties.
  - LIBSVM lost all features in `convert()`, and wrote indexes as text (10 before 9).
  - CDX lost empty values when read, which moved the values after them, and `convert()` wrote the standard
    fields in alphabetical order.
  - PDB cut values that are longer than their column, or moved the columns after them.
- **Fields that are missing from the first record are kept.** Parquet, GeoParquet, Arrow, ORC,
  Delta, Iceberg, DuckLake, Lance, Vortex, Paimon, Paimon Mosaic, PostgreSQL COPY and Avro
  took their columns from the first record and dropped every other field, as did SQLite and
  DuckDB. The columns are now all fields of the first batch, which in `convert()` has at least
  `scan_limit` rows. SQLite and DuckDB writers add a column when a new field appears.
- **Later batches cannot lose values.** A new field or struct member after the first batch raises
  `WriteError` (`extra_fields="ignore"` drops it, as for CSV). So does a number such as 2.5 in an
  integer column of Parquet, Arrow or ORC, which was written as 2. The DuckDB writer widens the
  column instead.
- **Outputs of more than one batch are valid files.** GeoJSON, TOML, HOCON, iCalendar, RDF/XML and
  SQL dumps wrote one document per batch, so files of more than `batch_size` rows (50,000 by
  default) could not be read back in full.
- **CBOR, UBJSON and EDN: every top-level item is read**, not only the first; truncated or invalid
  data raises `FormatParseError` instead of ending the file early.
- **`convert()` raises `WriteError` when the output cannot be finished**, also without `atomic=True`.
  The error was only added to `result.errors`. Writers also raise errors of the compression codec
  from `close()`.
- **Snappy and LZO: closing a codec opened for writing works.** `SnappyCodec` and `LZOCodec` raised
  `ValueError: flush of closed file` from `close()` although the file was complete, and the same kind
  of error hid a real one, such as a full disk. The file is now closed after a failure too.
- **XLSX and ODS work with compression codecs.** Writing `.xlsx.gz`, `.ods.zst` and the like raised
  `AttributeError: 'NoneType' object has no attribute 'write'`, and reading them failed as well. The
  uncompressed document is held in memory in both directions.
- **`convert()` refuses to write to its own source** (`ValueError`) unless `atomic=True`; the source was
  emptied before it was read. `bulk_convert()` refuses outputs that would overwrite each other or
  another source, before anything is written.
- **SQL dumps** escape quotes and backslashes correctly and give all rows of a table the same columns.
- **ZIP archives with several files no longer lose data silently.** The codec read the first file and
  ignored the others. It still reads the first one, but a `UserWarning` now names the rest, and
  `codecargs={"member": "stops.txt"}` picks a file. Directories and macOS metadata are skipped; an
  archive that started with a directory was read as empty. `mode="rb"` works.
- **7z archives can be read.** The codec called a function that py7zr does not have, so every `.7z` file
  raised an error. It now needs `py7zr>=1.0.0`, reads like the ZIP codec, `member` included, and also
  reads streams and cloud URLs.
- **`codecargs` apply to streams** opened with a `codec`; they were ignored.
- **`.osm.pbf` is not opened as a Mapbox Vector Tile.** OpenStreetMap extracts have no reader, so
  they raise `FormatNotSupportedError`. `.pbf` alone is still a vector tile.
- **Word and PowerPoint files are not opened as XLSX.** `.docx` and `.pptx` raise
  `FormatNotSupportedError` instead of an openpyxl error.
- **FlexBuffers works**, with `pip install 'iterabledata[fbs]'`. It needed a `flexbuffers` package that
  does not exist on PyPI; the module is part of `flatbuffers`. Records are written as one vector, and
  invalid files raise `FormatParseError` instead of reading as empty.
- **SMILE is marked as experimental**, and its `ImportError` no longer names a package that does not
  exist. The unrelated `smile` package from PyPI is not mistaken for the module that it needs.
- **Flat output detection** looks at the last extension only, so `report.csv.jsonl` is not
  treated as CSV, and it respects `toiterableargs={"format": ...}`.
- **N-Triples, N-Quads and InfluxDB Line Protocol: escapes are decoded correctly.** Values that
  contain backslashes read back as they were written. This changes the values read from existing
  files.
  - N-Triples and N-Quads: `"C:\\new\\"@en` was read as `C:\\new\\"@en` without a language, and
    `\\n` as a backslash and a line break. `\\`, `\b`, `\f`, `\'`, `\uXXXX` and `\UXXXXXXXX` are
    now decoded, the last two also in IRIs, except for characters that an IRI cannot contain.
  - Line Protocol string fields: `"C:\\new"` was read with a line break in it, and a string that
    ends with `\\` swallowed the fields after it. `\\` and `\r` are now decoded, and carriage
    returns are written as `\r` instead of splitting the record.
  - Line Protocol tags: an escaped comma (`t=a\,b`) no longer cuts the value, an unpaired double
    quote no longer hides the fields, and a value can end with a backslash, a space or a tab.
- **InfluxDB Line Protocol: names are escaped and decoded.** Commas, spaces and `=` in tag keys and
  field keys, and commas and spaces in measurements, are escaped on write and decoded on read, so
  these names read back unchanged. Double quotes in field keys no longer hide the fields or the
  timestamp. This changes both written files and the names read from existing ones: `my\ m` is now
  read as `my m`. Code that escapes names itself must stop, or they are escaped twice.
- **InfluxDB Line Protocol: records that the format cannot represent raise `ValueError`** on write
  instead of producing broken lines or other records: a line break in a name or a tag value, a name
  that ends with a backslash, and a name with a comma or a space right after a tag value that ends
  with a backslash.
- **`atomic=True` writes to a private temporary directory** (#53, #54) instead of `<name>.tmp`, in
  `convert()` and `pipeline()`. Compressed outputs work, overlapping writes do not mix, and rows left
  by an interrupted run can no longer end up in the destination. Files named `<name>.tmp` are left
  alone.
- **`convert(atomic=True)` and `pipeline(atomic=True)` for formats stored as a directory** (Delta,
  Lance, Zarr, Paimon).
  - A destination directory that already has content raises `FileExistsError` before anything is
    written, instead of an `OSError` at the end. A Delta or Lance table is replaced with
    `write_mode="overwrite"` in `toiterableargs` (`convert()`) or in the `iterableargs` of the
    destination (`pipeline()`); the old table is deleted only after the new one is in place, and
    returns if the exchange fails.
  - `pipeline()` wrote Lance, and Paimon with `reset_iterables=False`, straight to the destination.
- **`atomic=True` raises `WriteError` when the output cannot be closed** or consists of several parts
  (a DuckLake catalog with its data directory), for files too, and leaves the destination as it was.
  Writers flush their last rows on close; the error was only added to
  `result.errors` (`convert()`) or logged (`pipeline()`), and the incomplete output replaced the
  destination.
- **`bulk_convert()` writes to cloud URLs.** With `dest="s3://bucket/dir"` (or `gs://`, `az://`, ...)
  each file is uploaded to `s3://bucket/dir/<name>`. Before, the files went to the local directory
  `./s3:/bucket/dir` and the call reported success; nothing was uploaded. If you used it, look for
  such a directory.
  - A failed upload is reported as a failed file. `convert()` to a cloud URL raises `WriteError` for
    it; before, it returned normally with the error in `errors`.
  - `ValueError` is raised before anything is read or written for a `dest` with another scheme, for
    a URL as `dest` with `atomic=True`, and for a URL as `source`. The last one returned an empty
    result with only a warning in the log, or read the files that an earlier call had left in
    `./s3:/bucket`.
- **Lance: the dataset path is the path you give.** The `.lance` suffix was dropped, so
  `convert("s.jsonl", "a.lance")` wrote a directory named `a`, `open_iterable("a.lance")` then
  raised `FileNotFoundError`, and datasets written by the Lance library could not be opened.
  Reading `a.lance` still finds a dataset that earlier versions wrote as `a` when `a.lance` does
  not exist. Writing does not: rename `a` to `a.lance` before appending to it.
- **Cloud URLs (`s3://`, `gs://`, `az://`, ...): text formats, compression and closing.**
  - Text formats are read and written as text. Before, CSV, JSON Lines and most other text formats
    could not be written, and reading raised an error (CSV) or returned no records (`.xyz`,
    `.pdb`). `.tsv` is read and written with tabs.
  - `.csv.gz` no longer reads as empty: after detecting the encoding, the codec started again at the
    end of the data. This also applies to streams passed in with a `codec`. If such a stream cannot
    go back to its start, `ReadError` is raised instead of reading nothing.
  - Zstandard, LZ4, XZ, Brotli, Snappy, LZO and ZIP work with cloud URLs, and with streams passed in;
    they raised `TypeError`.
  - `close()` closes the stream that `open_iterable()` opened, which completes the upload, and raises
    the error if the upload fails. Before, that waited for garbage collection, where errors are
    lost. Streams passed in by the caller stay open.
  - Opening an object for writing that fails (a format that does not accept a stream, an unknown
    extension, a wrong option) no longer creates an empty object or replaces an existing one.
  - Lance and GeoPackage raise `ReadError` for a stream; they returned no records.
  - A missing object raises `FileNotFoundError`, as documented, instead of `ReadError`.
  - `.vcf` is recognized as vCard or genomic VCF by its content, as for local files.
- **CSV: text streams that cannot be rewound, such as pipes, are read** (#55, #56) instead of raising
  `UnsupportedOperation` or `ReadError` when they are opened. `autodetect` and a `sep=` line have no
  effect on them: the delimiter is a comma unless `delimiter` is given. `reset()` still raises
  `ReadError`.
- **`totals()` no longer consumes the remaining records** of a compressed CSV file when it is called
  during iteration.
- **`atomic=True` with a URL destination** raises `ValueError` before anything is read or written.
  - `convert()` wrote to `<url>.tmp`, never renamed it and returned normally. This affected cloud
    URLs (`s3://`, `gs://`, `az://`, ...) and any URL that Delta, Lance or Zarr open themselves.
  - `pipeline()` did the same for a Delta or Zarr destination with a URL.
  - `bulk_convert()` wrote to a local directory named after the URL (`s3:/bucket/...`).
  - Call `convert()` with `atomic=False`, or write to a local file and upload it. Local destinations
    are unchanged.

## [1.2.0] - 2026-11-08

### Added

- **CSV `skip_rows` option** (#44): the number of lines before the header, for title, source
  and date rows above a statistics table (`iterableargs={"skip_rows": 3}`). Delimiter
  autodetection reads the header line after them; `totals()` does not count them.
- **Zipped Shapefiles** (#46): `open_iterable("x.shp.zip")`, and a `.zip` that holds exactly
  one `.shp`, open as Shapefiles (pyshp reads the archive; `member` picks one of several). The
  DBF encoding comes from the `.cpg` file (`UTF-8`, `1252`, `ANSI 1251`, `ISO 8859-1`), also for
  plain `.shp` files, unless `encoding` is given. Read errors raise `ReadError` instead of an
  empty result.
- **PC-Axis `metadata` option** (#41): `iterableargs={"metadata": False}` leaves the `_KEYWORD`
  copies of the metadata (`_TITLE`, `_UNITS`, ...) out of the records. The default (`True`)
  keeps the current records.

### Fixed

- **Spreadsheets: sheet names, empty cells, long rows** (#48).
  - `page` takes a sheet name as documented, for XLSX, XLS and ODS, as a constructor argument
    and through `iterableargs` (`{"page": "Data"}`); an unknown name raises `ValueError` that
    lists the sheets. A string of digits that is not a sheet name is still an index.
  - XLSX empty cells are `None` instead of the string `"None"`. Other values stay strings.
  - XLSX and ODS cells beyond the header width are kept in a list under the `None` key, as CSV
    does, instead of being dropped; trailing empty cells are padding and are left out.
- **PX: values that start on the `DATA=` line** (#50). INE writes `DATA=70.0 68.0 ...`; the
  first value was `"DATA=70.0"`, and a closing `;` followed by a space stayed on the last value.
- **Shapefile: DBF encodings without a `.cpg` file** (#50). The ESRI `.cst` code page file is read
  (Statistics Finland ships one), then the language driver id in the DBF header; with neither, the
  records are UTF-8 when they decode as UTF-8, else cp1252. Such files failed with
  `dbfFileException`.

- **CSV: the encoding of compressed files is detected** (#40). A `.csv.gz`, `.csv.bz2`,
  `.csv.xz` or `.csv.zst` file was always read as UTF-8, so cp1252 or cp932 files failed with
  `UnicodeDecodeError`. The decompressed bytes are now sampled as for plain files. chardet
  results with a Mac code page (MacRoman, MacTurkish, MacCentralEurope, MacCyrillic, ...) are
  read as the Windows code page of the same script when that decodes the sample, so a short
  German cp1252 file no longer gives `Straşe` for `Straße`; ISO-8859-1 results with bytes
  0x80-0x9F become cp1252.
- **CSV: an Excel `sep=;` first line sets the delimiter and is skipped** (#44) instead of
  becoming the header. An explicit `delimiter` still wins.
- **PC-Axis: the file's encoding is used** (#41). Without an explicit `encoding` the reader
  decodes by a UTF-8 BOM, then `CODEPAGE`, then UTF-8, then `CHARSET="ANSI"` (cp1252); a file
  without `CHARSET` is DOS (cp850). ISO-8859-1/15 and cp1252 files from BFS, INE and SCB failed
  with `UnicodeDecodeError` before.
- **JSON: an object at the root no longer raises `KeyError: 0`** (#42). Without `tagname` the
  records are the only (or longest) top-level list of objects (OData `value`, JSON-LD
  `@graph`, `data`, `results`); the key is logged and set as `tagname`. An object without such a
  list is one record. Streaming mode (files over 10 MB) uses the first top-level list of
  objects.
- **XLSX, XLS, ODS: `keys`, `start_line` and `page` work through `open_iterable`** (#45). They
  were read only as constructor arguments, so `iterableargs={"start_line": 3}` was ignored and a
  sheet with title rows read as one column. ODS now honours `start_line` at all.
- **GML: features of WFS 2.0 and service namespaces are read** (#43). Members are matched by
  local name in any namespace (`wfs:member`, `app:featureMember`, `gml:featureMembers`), and
  `tagname` / `feature_member` name the member element. `gml:pos` and `gml:posList` of GML 3.1
  (`http://www.opengis.net/gml`) give coordinates. Parse errors propagate instead of giving an
  empty result.

- **CSV: a UTF-8 byte order mark no longer stays in the first header** (#37).
  `detect_encoding_raw` returned `utf-8` for any sample that decodes cleanly, including one
  that starts with a BOM, so the first field was `\ufeffid`. It now returns `utf-8-sig` for
  such a sample. A sample cut at `limit` inside a multi-byte character also counts as UTF-8
  instead of going to chardet, so the result no longer depends on where the first megabyte
  ends.
- **CSV delimiter autodetection works on zstandard files** (#38). `detect_delimiter` called
  `tell()`, which raises `io.UnsupportedOperation` on a zstandard stream; codec streams are
  reopened after detection anyway, so the position is no longer needed. On a plain
  non-seekable stream (no codec) detection would consume the header line: it keeps the comma
  and logs a warning.

## [1.1.0] - 2026-10-29

### Added
- **Reference plugin package** (OpenSpec `add-reference-plugin`):
  `examples/plugins/iterabledata-example/` is a complete installable plugin (a minimal
  `.journal` `key=value` format) with entry-point metadata. An end-to-end test installs it
  into a throwaway location pip-style and verifies entry-point discovery plus an
  `open_iterable()` round-trip against the unmodified library, proving the loader contract
  is sufficient. The plugin author guide now points at the example.
- **Validation hooks for every writable format** (OpenSpec `add-validation-hooks-rollout`): all
  92 writable formats now apply the standard write-time validation hooks
  (`_apply_validation_hooks`) in their `write()`/`write_bulk()` paths, either directly or through
  a hooked base/delegate method. A registry-driven conformance test
  (`tests/test_validation_hooks_conformance.py`) writes a hook-rejected record through both write
  paths of every writable format (skipping formats whose optional backends are unavailable) and a
  static, delegation-aware source check guards formats that cannot be exercised behaviorally, so
  future formats cannot regress. Default behavior is unchanged when no hook is configured.
- **Database ingest parity and pooling rollout** (OpenSpec `add-db-ingest-parity`): ClickHouse
  and MSSQL gain ingest backends, so every database read driver now has a matching ingest path
  through `ingest.to_db()` (`dbtype="clickhouse"` / `dbtype="mssql"`). Both are insert-only
  (`mode="upsert"` raises a clear `ValueError`); `create_table=True` creates `Nullable(String)`
  columns under `ENGINE = MergeTree ORDER BY tuple()` on ClickHouse and `NVARCHAR(MAX)` columns
  behind an `OBJECT_ID` guard on MSSQL. Connection pooling (`iterable.db.pooling`) is now wired
  into the mysql, mssql, mongo, clickhouse, and elasticsearch read drivers behind the opt-in
  `pool={"enabled": True}` driver kwarg (postgres behavior unchanged: on by default); pooled
  connections are acquired on `connect()` and released back on `close()`. Mocked-client tests
  cover the new ingest backends and per-driver pool reuse/teardown; docker-gated
  ingest→read round-trip tests live behind the `integration` marker.
- **Genuine async iteration** (OpenSpec `add-genuine-async-iteration`): `aopen_iterable()` now
  offloads detection/open to a worker thread via `asyncio.to_thread()` (previously it blocked
  the event loop on a synchronous `open_iterable()` call) and is exported from the package root
  (`from iterable import aopen_iterable`). Concurrent sources verifiably interleave; parity with
  the sync API is pinned for csv/jsonl/parquet. README gains an Async API section and the async
  docs page now documents the public import path and current behavior.
- **Office format writes** (OpenSpec `add-office-format-writes`): XLSX, XML, and ODS are now
  writable through the uniform API. XLSX (openpyxl) and ODS (odfpy) buffer rows and save typed
  cells on `close()`; XML streams one `<tagname>` element per record under a configurable root,
  mirroring the reader's `@attr` / `#text` / repeated-element conventions so round-trips hold.
  All three wire the standard validation hooks; the registry marks them writable (write memory
  profile: whole-output for the spreadsheets, bounded for XML). Convert round-trips
  (csv→xlsx→csv, jsonl→xml→jsonl, csv→ods→csv) are covered by tests.
- **Format hardening batch**: Zarr gains zarr 3.x compatibility, axis/slice/field selection with
  chunk-bounded streaming, and write-time mismatch guards; GeoParquet gains CRS/encoding/bbox
  metadata reads with a feature row mode; FlatGeobuf gains magic-byte detection and bounded
  writes (bbox selection now drives the packed spatial index — ~7× faster on 20k features);
  OTLP gains incremental ijson streaming for large documents, write-time metric validation,
  conservative content detection, and JSON↔Protobuf equivalence. Bioinformatics formats gain
  hardened CRAM/BED/GFF3/GTF behavior with golden fixtures. ~200 new tests across the batch.
- **Codec performance coverage**: deterministic compressible/random fixtures plus a codec ×
  profile benchmark suite (write/read throughput, ratio, peak memory, reset cost for gzip, bz2,
  xz, zstd, lz4, brotli) and default-suite tests for explicit-level override precedence,
  cross-profile round-trips, ratio ordering/floors, and normalized reset/memory bounds.
- **Bulk cursor conformance**: 75 interleaved `read()`/`read_bulk()`/`reset()` tests covering all
  37 formats with custom bulk readers, with a guard test that fails if a future custom bulk
  reader lands without coverage.
- **Native batch conversion**: ORC dual backend (pyorc-compatible row path, pyarrow.orc batch
  path), projection/predicate pushdown for Parquet and lakehouse scanners (Delta, Iceberg,
  Lance), and table/variable/slice pushdown for NumPy, HDF5, and NetCDF. Structured selections
  are portable across native and row paths (row fallback now applies selections, including slice
  steps, instead of silently ignoring them). Native conversion cuts peak memory ~16× versus the
  row path (2.6 MB vs 42 MB at 50k rows). 46 native-vs-row equivalence tests and
  throughput/peak-memory benchmarks included.
- **Complete format capability metadata**: all 145 format descriptors now carry install extras,
  leading-byte magic signatures (registry is the source of truth; detection behavior unchanged),
  totals/tables, read/write memory profiles, native-bulk flags, codec composition, selection,
  and source constraints. Legacy hand-maintained classification tables are derived from
  descriptors instead of drifting (the old tables missed up to 32 formats). Capability reporting
  is descriptor-driven with 18 new conformance tests; catalog schema 1.2 adds totals/tables.
- **Repository quality gates**: per-family CI jobs run under serial coverage and publish
  term-missing reports plus coverage artifacts; CONTRIBUTING documents staged coverage floors
  (global 50 enforced, advisory per-family targets, aspiration toward 60). An advisory mypy
  gate fails on typing errors in files changed vs the base branch
  (`dev/scripts/mypy_changed_files.py`), and the blocking mypy core gate grows from 12 to 17
  zero-error modules. Pydocstyle and vulture findings are cleared to zero (protocol-required
  parameter names whitelisted in `dev/vulture_whitelist.py`) and both gates are now blocking.
  All D/E/F cyclomatic-complexity functions repo-wide (39 total) were refactored into typed
  helpers with pinned behavior tests, so the "no D-or-worse" radon gate is now blocking.
  Format doc pages missing them (20 pages) gained verified Limitations sections; the June
  improvement plan and July review report are marked superseded.
- **Convert API parity** (OpenSpec `update-convert-api-parity`): `convert()` and
  `bulk_convert()` accept `codecargs` (source) and `tocodecargs` (destination), for example
  `tocodecargs={"compression_level": 1}` or `{"profile": "fast"}`. `bulk_convert()` also
  accepts `use_native_batch`, `selection` and `strict_native` and forwards them to every file,
  in sequential and parallel mode.
- **Public helpers for downstream tools**: `iterable.helpers.detect.list_codecs()` lists
  built-in and plugin codecs (`id`, `module`, `class_name`, `source`);
  `iterable.ai.doc.assemble_markdown()` / `ordered_block_keys()`,
  `iterable.ai.blocks.render_general_md()` / `render_schema_md()` and
  `iterable.ai.semantic.run_metacrafter_scan()` / `parse_metacrafter_matches()` replace the
  underscore names, which stay as deprecated aliases until 1.2. `CODEC_REGISTRY`,
  `DATATYPE_REGISTRY` and `TEXT_DATA_TYPES` are documented as read-only views.
  `tests/test_downstream_contract.py` imports every name undatum uses, so a rename fails here
  first.
- **Faster CSV, JSON Lines, JSON and Parquet paths** (OpenSpec
  `optimize-json-csv-parquet-hot-paths`). On 500,000 rows (Apple M4 Max, Python 3.13):
  - The new `iterabledata[fast]` extra installs `msgspec` (JSON parsing), `orjson` (JSON
    writing) and `isal` (gzip). With it, JSON Lines reads take 0.60 s instead of 1.19 s and
    writes 0.25 s instead of 1.28 s. Without it the standard library is used and gives the
    same values. Integers beyond 64 bits stay exact.
  - CSV reads and writes use `csv.reader`/`csv.writer` and return the same records as
    `DictReader`/`DictWriter`: `read_bulk` takes 0.70 s instead of 0.91 s and `write_bulk`
    0.68 s instead of 0.89 s.
  - Parquet `write_bulk` converts each batch to Arrow once: 0.30 s instead of 1.55 s.
  - CSV to Parquet `convert()` takes 1.25 s instead of 2.68 s. With `use_native_batch=True`
    it takes 0.23 s: CSV streams as Arrow record batches, every column a string, into Parquet
    or Arrow IPC.
  - gzip output at levels 1-2 (`profile="fast"`) is written with ISA-L when installed. The
    `backend` codec option (`"auto"`, `"isal"`, `"stdlib"`) overrides the choice.
  - The performance gate gains JSON, JSON Lines and Parquet workloads plus CSV -> JSONL,
    CSV -> Parquet and JSONL -> CSV conversions.
- **CRAM docs**: Dedicated `docs/docs/formats/cram.md` page with sidebar entry, format index link,
  and cross-links from BAM/SAM/genomic pages; registry `doc_url` now points to it.
- **Quality gates**: mypy error-count ratchet (`dev/scripts/mypy_ratchet.py` with a committed
  baseline, advisory in CI), an advisory radon complexity gate (no grade-D-or-worse functions),
  explicit base-env and full-dev-env coverage floor checks in CI, and a Python 3.13 CI leg.
- **Governance**: `SECURITY.md`, `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), and
  `.github/CODEOWNERS`.

### Changed
- **Compact JSON output**: the JSON and JSON Lines writers write `{"a":1,"b":[1,2]}` instead of
  `{"a": 1, "b": [1, 2]}`, whichever JSON backend is installed. Values are unchanged, with two
  exceptions: NaN and infinities are written as `null` instead of the invalid `NaN`/`Infinity`,
  and `Enum` members as their value instead of `str(member)`. Files that are compared byte for
  byte with earlier output will differ.
- **Typing gate**: Drop obsolete inline `type: ignore` comments for polars/fsspec (covered by
  mypy `ignore_missing_imports` overrides), making the blocking mypy core gate pass in
  environments with optional dependencies installed.
- **Complexity**: Refactor the nine grade-D functions (`paimon_row.normalize_schema`,
  `gml.gml_to_geojson`, `ical.write`/`write_bulk`, `shapefile.write`, `kml.write`, `gml.write`,
  `cef._parse_cef`, `BaseFileIterable.reset`) into smaller helpers; all are grade C or better
  with no behavior changes.
- **OpenSpec**: Archive 23 completed change proposals; 21 new capability specs published
  (73 items validate strict). Regenerate `dev/formats.json` (145 formats) and refresh
  `UNFINISHED_PROPOSALS.md`.

### Fixed
- **SequenceFile output reads back**: the SequenceFile writer wrote bare
  `[key length][value length][key][value]` records with no header, while the reader always
  consumed a header first, so files written by iterabledata lost their first record or read as
  empty. The writer now emits uncompressed Hadoop SequenceFile version 6 files (`SEQ` header with
  `org.apache.hadoop.io.Text` key/value classes, `[record length][key length][key][value]`
  records, sync markers every 100 KB). The reader parses Hadoop headers (versions 4-6, metadata,
  sync markers; `Text`, `BytesWritable`, `IntWritable`, `LongWritable` and `NullWritable`
  payloads) and reads input without the `SEQ` magic as the headerless layout of earlier
  releases. Truncated or malformed headers and records, unsupported versions and record/block
  compression raise `FormatParseError` instead of being skipped silently.
- **Light `import iterable`** (OpenSpec `fix-package-import-hygiene`): the package root imported
  every database driver (elasticsearch, pymongo, ...) through `iterable.helpers.detect`, plus
  the AI stack (requests, provider SDKs). Built-in drivers are now imported on the first
  `get_driver()` call and `iterable.ai` on first access: `import iterable` drops from ~0.42 s /
  964 modules to ~0.09 s / 274 modules, and a new `import_iterable` performance workload guards it.
  `list_drivers()` and `is_database_engine()` keep listing the built-in engines.
- **`iterable.ai` is the `iterable.ai` package**: the root bound it to `iterable.ai.doc`, so
  `mock.patch("iterable.ai.models...")` failed on Python 3.10. `iterable.ai.generate` and
  `iterable.ai.doc` still work; `iterable.ai` is still `None` without the AI extras.
- **AI prompt templates ship in the wheel**: `iterable/ai/prompts/*.txt` were missing from
  distributions, so `iterable.ai.filter`, `plan` and `suggest` failed after `pip install`.
  `dev/scripts/verify_dist.py` now rejects a distribution that lacks any runtime resource.
- **JSON writers no longer write `null` for non-`None` values** (OpenSpec
  `fix-json-serialization-fidelity`): JSON Lines, GELF and JSON-LD wrote `null` for `time`,
  `Decimal`, `UUID`, `bytes`, `timedelta` and `set` values. All JSON-family writers now share one
  encoder (`iterable.helpers.jsonvalues`): ISO 8601 for dates, times and durations, `Decimal` as a
  number when its shortest float form is exact (otherwise a string; `decimal="string"` forces
  strings), base64 for bytes, arrays for sets, `.item()`/`.tolist()` for NumPy values, and
  `str(value)` for anything else (`on_unknown_type="raise"` raises `WriteError` instead).
  **Visible change:** the JSON writer now writes `Decimal` as a number and `bytes` as base64
  instead of their Python string form.
- **Binary containers encode JSON payloads with the shared encoder**: the RecordIO, TFRecord,
  Kafka, Pulsar, SequenceFile, Beam and Flink writers raised `TypeError` for records containing
  `datetime`/`date`/`time`, `Decimal`, `UUID`, `bytes`, `timedelta`, `set` or `Enum` values. Their
  JSON payloads now use the same encoder as the JSON writers (`iterable.helpers.jsonvalues`, with
  orjson when `iterabledata[fast]` is installed) and honor the `decimal` and `on_unknown_type`
  options. Payloads stay UTF-8. **Visible change:** payloads are written with compact separators
  and NaN/infinity as `null`. The readers are unchanged and still read payloads written before.
- **Large JSON files keep floats** (OpenSpec `fix-json-serialization-fidelity`): arrays above the
  10 MB streaming threshold were parsed by `ijson` into `Decimal`, which the JSONL writer then
  wrote as `null`. Every `ijson` reader (JSON, GeoJSON, TopoJSON, CZML, OTLP) now uses
  `use_float=True`, so a file yields the same types whatever its size.
- **CSV dialect options from `iterableargs`** (OpenSpec `fix-csv-dialect-and-codec-options`):
  `delimiter`, `quotechar`, `escapechar`, `doublequote`, `keys` and `autodetect` passed through
  `open_iterable(iterableargs=...)` or `convert(toiterableargs=...)` were overwritten by the
  defaults; they now apply to reading and writing. Constructor arguments still win.
- **TSV is tab-separated**: `.tsv` (also `.tsv.gz` etc.) and `format="tsv"` read and write with a
  tab delimiter by default; they previously used commas.
- **Explicit format keeps the codec**: `open_iterable("x.csv.gz", iterableargs={"format": "csv"})`
  and `data.zip` with `format="jsonl"` now decompress the file. A new `iterableargs["codec"]` hint
  (`"gz"`, `"gzip"`, `"zstd"`, ...) selects the codec for names without a codec extension and for
  streams.
- **CSV totals**: `CSVIterable.totals()` no longer counts the header line and counts a last line
  without a trailing newline. Quoted fields with line breaks still make it an over-estimate.
- **`convert()` no longer drops rows silently** (OpenSpec `fix-convert-silent-row-loss`): nested
  JSON Lines converted to CSV without `is_flatten` wrote only the header, because rows were not
  flattened to the dotted header keys and every batch write error was logged and swallowed.
  Flat outputs now get dotted columns for nested objects and JSON text for lists. A failed batch
  raises `WriteError` with its row range (`on_write_error="skip"` keeps going and reports
  `ConversionResult.rows_skipped`), and a field first seen after `scan_limit` raises `WriteError`
  unless `extra_fields="ignore"`. `bulk_convert()` accepts and forwards both options.
  **Behavior change:** callers that relied on `convert()` returning normally after write errors
  now get an exception.
- **ORC writes apply validation hooks on the pyorc backend**: `write()` wrote straight to the
  pyorc writer and skipped the hooks; it now goes through `write_bulk()` like the pyarrow backend.
- **Format descriptors match their implementations**: `totals` was declared for `sql` and `copy`
  (which have no `totals()`) and not declared for `jsonld` and `gpkg` (which have one);
  `dev/formats.json` is regenerated.
- **CI and test tooling**: `tests/conftest.py` rewrote `InvocationParams` with `_replace`/`__replace__`,
  which neither pytest 8.4 nor Python < 3.13 provides, so every test job failed at configure;
  it now uses `dataclasses.replace`. The dev extra requires `pytest>=9.0.3,<9.2` (PYSEC-2026-1845)
  and no longer installs `safety`, whose `filelock<4` pin kept vulnerable filelock 3.x in the
  environment pip-audit scans (the scheduled security workflow installs `safety` itself).
  Fixture generator scripts are excluded from collection, and the DBF fixture overwritten in
  1.0.16 is restored to the `ID`/`NAME` version the DBF tests expect.
- **GeoPackage writes**: mode="w" now overwrites an existing file (GDAL's GPKG driver refuses to
  create over one), matching every other writer's truncate semantics.
- **Bioinformatics robustness**: opaque htslib errors for missing references/truncated CRAM now
  wrap as actionable ValueErrors (never auto-download); a `##FASTA` tail no longer crashes GFF3
  parsing; malformed BED/GFF errors carry filename:line identification; the BED writer preserves
  track/browser headers and extra columns so round-trips hold.
- **XLSX totals**: `XLSXIterable.totals()` now returns the row count as an int, matching the
  `BaseIterable` contract and the totals conformance test.
- **Parallel test runs**: Pin `pytest<9` and require `pytest-benchmark>=5.3` in the dev extra so
  `pytest -n auto` collects and runs the suite again (pytest-benchmark 5.2.3 crashed xdist
  workers). `tests/conftest.py` no longer changes directory at import time: the fixture-root
  chdir moved to `pytest_configure`, which first rewrites relative collection paths to absolute
  ones (for the controller and for xdist workers), fixing "0 items collected" with a relative
  `tests` argument and the pytest-cov `--no-cov` worker crash. Use `pytest -n auto --no-cov`
  for parallel runs; coverage is measured in serial runs.
- **SQL injection hardening**: Fix five real injection gaps found by a full bandit B608 triage:
  unquoted table/column identifiers in the DuckDB datatype read/write paths (read-mode table
  names can come from the file's own catalog), unquoted identifiers in the SQLite datatype
  `totals()`/write paths, unescaped `]` in MDB bracket quoting, unescaped backticks in mysqldump
  output, and insufficient string-literal escaping for ClickHouse database names. All identifiers
  now go through quoting helpers; verified against an injection string (`x"; DROP TABLE t; --`).
  The remaining B608 findings (verified safe: quoted identifiers, bound parameters, or explicit
  raw-SQL pass-through API parameters) are annotated with `# nosec B608` justifications — zero
  bandit medium/high findings remain across the package.

## [1.0.23] - 2026-08-18

### Fixed
- **MCP Registry description**: Shorten `server.json` `description` to the registry's 100-character
  limit so tagged releases can publish `io.github.datenoio/iterabledata`.

## [1.0.22] - 2026-08-18

### Added
- **LLM code generation surfaces**: Canonical public imports (`from iterable import open_iterable`,
  `from iterable.convert import convert`), `llms-full.txt` recipes, a portable usage skill, and a
  prompt-shaped cookbook (read, gzip, write JSONL, convert, inspect, sample).
- **Agent discovery indexes**: MCP Registry `server.json` (`io.github.datenoio/iterabledata`),
  hosted `/.well-known/llms.txt` and `robots.txt`, and a heuristic prompt-eval with no paid APIs.
- **MCP Registry publish**: PyPI README ownership marker `<!-- mcp-name: io.github.datenoio/iterabledata -->`
  and an OIDC `mcp-publisher` job on tagged releases after PyPI upload.

### Fixed
- **Windows CI**: Close pipeline destinations before deleting atomic temps; open CSV with
  `newline=""`; tolerate zero-elapsed progress stats and keep bulk-read rows alive for RSS checks.
- **Optional extras / coverage**: Skip missing format extras at collection and runtime; recalibrate
  the `[dev]` coverage floor; Python 3.10 mock patches and docs npm lockfile for merge gates.

## [1.0.21] - 2026-08-10

### Added
- **Nested field projection**: Opt-in `flatten_nested=True` on `schema.infer()` and
  `stats.compute()` unfolds dict / array-of-dict nests into dotted paths such as
  `capital_city.lat` (parents kept by default; depth via `max_nested_depth`).
- **`iterable.helpers.nested`**: Shared helpers to unfold nested schemas and project
  rows onto dotted paths for schema/stats consumers.
- **Bounded multi-table profiling (`iterable.ai.table_profile`)**: Streaming-safe
  `profile_selected_table()` with explicit row/time budgets and completeness flags;
  schema/stats facets enable nested flattening for documentation adapters.

### Changed
- **Schema merge upgrades**: Null/string placeholders and empty arrays can upgrade to
  richer dict / array-of-dict shapes when later sample rows observe nested structure.
- **Excel sheet selection (`open_table`)**: Named sheets open via `page` index; Excel
  formats no longer silently ignore a `table=` option and stay on page 0.
- **XLSX header discovery**: Skips leading blank/placeholder header rows and resets
  incorrect sheet dimensions (e.g. `ref="A1"`) so streaming reads the real used range.
- **SQLite read path**: Prefer read-only URI opens for documentation/analysis, and
  quote table identifiers safely when selecting a named table.

## [1.0.20] - 2026-08-07

### Added
- **Agent skill documentation block (`agent_skill`)**: LLM-backed block that produces a
  portable agent-skill document (YAML frontmatter with `name`/`description`, plus Markdown
  body for when-to-use, dataset facts, workflow, safety constraints, example steps, and
  caveats). Included in the default `generate_blocks()` set; also selectable via
  `blocks=["agent_skill"]`. Structured payload via `AgentSkillBlock`; deterministic facts
  (file name, format, fields, record count) are injected from profile context.

### Changed
- **Examples block prompt**: Usage-example generation now requires `language` to be
  `python`/`r`/`sql`, tells models to query SQL table `dataset` (not the source filename),
  and spells out read-only safety constraints so downstream validators discard fewer samples.
- **Legacy `doc.generate` prompt**: SQL usage examples are instructed to query table
  `dataset` rather than the source filename (Python/R still use the real local path).
- **Schema field examples**: Nested array/object (and other non-string) provider `example`
  values are coerced to display strings so structured-output validation no longer fails.

## [1.0.18] - 2026-07-22

### Added
- **Open-data format pack (experimental)**: File Geodatabase (`fgdb`/`gdb`), MapInfo MIF, Esri ASCII Grid (`asc`), ArcInfo E00, LAS LiDAR, BAG bathymetry, CZML, XYZ, CIF, PDB, MATLAB MAT, SEG-Y, GRIB2, miniSEED, EDI, Microsoft Access (`mdb`/`accdb`), Lotus 1-2-3 (`123`/`wk1`), WebDataset, R fst, RDF HDT, and IATI activity XML.
- **Optional extras**: `lidar`, `mat`, `geophysical`, `access`, and `fst` (plus reuse of `geospatial`, `hdf5`, `xml`, and `rdf` where applicable).
- **Fixtures and tests**: Golden samples for XYZ/CIF/PDB/ASCII Grid/CZML/E00/EDI/WK1/WebDataset/IATI and focused test modules (optional-deps skipped when missing).
- **Apache Paimon Row (`paimon_row`)**: Experimental read/write support for Paimon `.row` files with O(1) row-number access; optional `paimon-row` extra.
- **Apache Paimon Mosaic (`paimon_mosaic`)**: Experimental read/write support for Mosaic columnar-bucket files (wide tables / projection); optional `paimon-mosaic` extra.
- **Apache Paimon tables (`paimon`)**: Experimental catalog/warehouse table iterable via `pypaimon`, with `list_tables()`, append writes for create-able tables, and optional `paimon-table` / convenience `paimon` extras.
- **DuckLake (`ducklake`)**: Experimental lakehouse tables (SQL catalog + Parquet data) via `pyducklake`, with bounded read/write, `list_tables()`, and optional `ducklake` extra (also included in `lakehouse`).
- **Lakehouse write helpers**: Shared Arrow batch conversion utilities for table writers (`iterable/helpers/lakehouse_write.py`).
- **Format docs and fixtures**: Documentation for Paimon Row/Mosaic/tables and DuckLake; golden `.row` / `.mosaic` fixtures and focused tests.

### Changed
- **Delta Lake writes**: `DeltaIterable` now supports bounded create/append/overwrite via `deltalake` (`write_mode`: `append`, `overwrite`, `error`, `ignore`).
- **Iceberg writes**: `IcebergIterable` now supports bounded append (and create where catalog APIs allow) via PyIceberg.
- **`lakehouse` extra**: Includes DuckLake (`pyducklake`, `duckdb`) alongside Delta, Iceberg, Lance, and Hudi.
- **Capability metadata**: Delta and Iceberg marked writable with bounded read/write memory; Hudi remains read-only with writes deferred pending Python SDK support.

### Documentation
- Expanded all registry-generated format stubs into full pages (overview, record shape, usage, extras); no stub callouts remain under `docs/docs/formats/`.
- Formats index table merged into one continuous listing; category overview and Docusaurus sidebars updated (including Graph and expanded Scientific / Geospatial / RDF groups).
- Delta and Iceberg format docs corrected to match write support; Hudi remains documented as read-only with deferred writes.
- `docs/docs/development/type-stubs.md` updated for new optional packages without stubs (laspy, segyio, obspy, pypaimon, pyducklake, and related).
- README format list and optional-extras section updated for the open-data format pack, Paimon, DuckLake, and lakehouse write capability notes.

## [1.0.17] - 2026-07-16

### Added
- **Native batch conversion**: Added the optional `BatchSelection` protocol and `convert(..., use_native_batch=True)` path for Parquet and Arrow/Feather, with projection, row-range, batch-size selection, strict-mode errors, and row/bulk fallback.
- **Format profiles**: Added Zarr arrays, GeoParquet, FlatGeobuf, CRAM, BED3–BED12, GFF3/GTF, and OTLP JSON/Protobuf profiles with optional-dependency guidance and focused documentation.
- **Codec performance profiles**: Added `fast`, `balanced`, and `max` profiles, explicit compression-level precedence, and effective-setting diagnostics for supported codecs.
- **Capability catalog metadata**: Added versioned maturity, memory, native-batch, selection, codec, and source-constraint fields, plus catalog audit/check scripts.
- **Repository quality gates**: Added minimal-install and optional-family CI smoke jobs, fixture immutability checks, distribution-content verification, and release artifact smoke tests.

### Changed
- **Columnar I/O performance**: Parquet and Arrow now share a single logical row/bulk cursor; Parquet writes remain buffered after schema creation with configurable `row_group_size`; Arrow and Lance flush bounded batches.
- **Conversion progress**: Totals are evaluated once and cached; compressed and seekable streams are not consumed by progress estimation.
- **JSONL hot path**: Successful bulk reads no longer perform per-record offset probes; detailed offsets remain available for diagnostics when requested.
- **Packaging and publishing**: Package discovery and source distributions are restricted to release content; publishing uses one protected OIDC/attestation workflow instead of duplicate token-based workflows.
- **Documentation**: Added native-batch, codec-profile, Zarr, geospatial, genomic-interval, OTLP, performance, and release guidance.

### Fixed
- **Parquet row-write fragmentation**: Repeated `write()` calls no longer create one tiny row group per record after the writer is initialized.
- **Mixed cursor consumption**: Interleaving `read()` and `read_bulk()` for Parquet and Arrow no longer repeats rows.
- **Optional core imports**: A minimal installation can import `iterable` without the optional AI dependency stack.
- **Test fixture safety**: Legacy tests that write through `tests/testdata` now run against disposable fixture copies, preventing tracked fixture mutation.

## [1.0.16] - 2026-07-15

### Added
- **GeoJSON Text Sequence (`geojsonseq`)**: RFC 8142 streaming geospatial format with `.geojsonl` and `.geojsons` extensions; content detection for line-delimited GeoJSON Features; read and write with bounded memory.
- **TAR container format (`tar`)**: Read-only multi-file container that streams archive members in order, detects each member's format, and tags records with `_member`; path-traversal members are skipped; supports `.tar`, `.tgz`, and compressed tar variants.
- **Genomic VCF/BCF (`genomic_vcf`)**: Streaming variant call format reader via `pysam` (`bio` extra); content-based disambiguation separates genomic VCF from vCard `.vcf` files.
- **Performance regression gate**: Committed normalized baselines in `tests/performance_baselines.json`; `@pytest.mark.performance` tests compare representative workloads (CSV/JSONL read, bulk read/write, gzipped JSONL→Parquet convert) with explicit tolerances; dedicated blocking CI job (`performance-gate`).
- **Centralized error-policy helper**: `BaseFileIterable._handle_parse_failure()` wraps parse failures in `FormatParseError` and routes them through `on_error` consistently.
- **Pickle trust acknowledgement**: Reading pickle sources emits a `UserWarning` unless `trust=True` is passed in `iterableargs`.
- **XXE-hardened XML parsing**: Shared `iterable/helpers/xmlsec.py` parser factory (`resolve_entities=False`, `no_network=True`) applied across XML-based formats.
- **Optional dependency install hints**: Format registry maps modules to `pyproject.toml` extras; clearer `ImportError` messages with `pip install iterabledata[<extra>]`.
- **Entry-point unit tests**: `tests/test_entry_point_helpers.py` covers extracted stages of `open_iterable()`, `convert()`, and `bulk_convert()`.
- **Error-policy tests**: `tests/test_error_policy.py` validates raise/skip/warn behavior and typed API-boundary errors.

### Changed
- **Core entry-point refactoring**: `open_iterable()`, `convert()`, `bulk_convert()`, and `Pipeline.run()` decomposed into single-responsibility helpers; cyclomatic complexity reduced to grade B across all refactored functions.
- **Streaming codecs**: Snappy and LZO codecs use block-framed streaming decompression with legacy one-shot blob fallback; memory-bounded read tests added.
- **Streaming readers**: Shapefile, Arrow IPC, Lance, Delta Lake, and Iceberg now iterate lazily or batch-by-batch; `is_streaming()` declarations updated to match actual behavior.
- **Error policy migration (breaking behavior)**: SMILE, vCard VCF, and Parquet no longer convert parse failures into silently empty datasets under the default `on_error="raise"` policy; malformed non-empty input raises `FormatParseError` or `WriteError`.
- **Hudi read path**: Non-`pyhudi` backends raise `ImportError` instead of substituting an empty iterator; `list_tables()` distinguishes missing dependencies and non-existent paths.
- **API boundary errors**: `open_iterable()` raises `IterableDataError` subclasses (`ReadError`, `FormatDetectionError`) instead of bare `RuntimeError` for open/detection failures.
- **Stream format detection**: When content-based detection fails and no explicit `format` is given, a warning names the assumed CSV fallback instead of silently defaulting.
- **Parquet writes**: Schema-alignment failures between batches surface as `WriteError` immediately instead of being buffered silently.
- **Test suite resilience**: Optional-dependency tests use `pytest.importorskip`; `tests/testdata` symlink integrity guard; `@pytest.mark.benchmark` and `@pytest.mark.performance` excluded from the default pytest run; dedicated advisory benchmarks CI job.
- **Filter expressions**: `ops/filter.py` evaluates expressions through an AST node whitelist, blocking injection via attribute access or imports.
- **Validation type resolution**: `validation.py` replaces `eval()` with an explicit type-name map.

### Fixed
- **Shapefile GeoJSON conversion**: `shape_to_geojson()` uses `record.as_dict()` for proper field mapping with `pyshp` records.
- **Genomic VCF streams**: `GenomicVCFIterable` raises `ValueError` when opened without a filename (pysam requires a path).
- **TAR non-seekable streams**: Member streams are buffered when needed so format readers receive seekable input.

### Security
- **Untrusted input hardening**: XXE protection for XML parsers; AST-whitelisted filter expressions; pickle untrusted-input documentation and `trust=True` opt-in warning; security regression tests in `tests/test_security_hardening.py`.

### Documentation
- Format docs for `genomic_vcf`, `geojsonseq`, and `tar`; pickle security warning documents `trust=True`; performance baseline regeneration procedure in `AGENTS.md`.

## [1.0.15] - 2026-07-04

### Fixed
- **Bare install importability**: `import iterable` no longer requires optional `bson` or `pydantic` dependencies. BSON schema type handling is now optional, and AI block Pydantic models are loaded only when structured AI block output is used. Fixes [#13](https://github.com/datenoio/iterabledata/issues/13).

## [1.0.14] - 2026-06-26

### Added
- **Avro write support**: `AVROIterable` is now writable (previously read-only). Adds `write()`, `write_bulk()`, and `read_bulk()`, with lazy schema inference from the first record when no explicit `schema`/`keys` are supplied (mirroring the ORC writer). Values are coerced to an all-nullable-string schema (`["null", "string"]`) so heterogeneous and missing values round-trip, field names are validated against Avro naming rules with an actionable error, and the Avro codec is configurable via `compression`/`codec` (defaulting to the dependency-free `deflate`). New `fields_to_avro_schema()` helper. The `avro` format descriptor is now marked writable in `format_registry.py`. See `tests/test_avro.py`.

### Changed
- **ORC robust schema inference**: The ORC writer now defers writer creation until the first record and infers field names from it when no `schema`/`keys` are given. Inferred schemas are built via `pyorc.Struct(**fields)` instead of a `struct<...>` string, so columns whose names contain spaces, commas, colons, or non-ASCII characters are written correctly. `write_bulk([])` is a no-op. See `tests/test_orc.py`.
- **DuckDB/SQLite default table naming**: When writing to a `.ddb`/`.duckdb` or `.sqlite`/`.db` file without an explicit `table`, the target table name is now derived (and SQL-sanitized) from the output filename. Generic conversions such as `convert(src, "data.ddb")` / `convert(src, "data.sqlite")` work without extra configuration. See `tests/test_duckdb.py` and `tests/test_sqlite.py`.
- **Lance import diagnostics**: Lance read/write now fails fast with an actionable error (`_require_lance()`) when the genuine `pylance` library is missing or when the unrelated PyPI package named `lance` shadows it on import, instead of surfacing a cryptic `AttributeError` later.

## [1.0.13] - 2026-06-25

### Added
- **Block-based AI documentation**: New `ai.doc.generate_blocks()` produces structured, machine-readable documentation as independent blocks (`general`, `schema`, `quality`, `examples`, `statistics`, `codebook`) returning `{source, blocks{name:{markdown,data}}, full_document_markdown}`. Backed by a block registry (`iterable/ai/blocks.py`); `lineage` and `geo_coverage` are registered but deferred. `ai.doc.generate()` remains fully backward compatible and delegates to the block engine. See OpenSpec change `add-ai-block-documentation` and `tests/test_ai_blocks.py`.
- **Structured LLM output**: `generate_structured()` on the provider abstraction (JSON Schema where supported, `json_object` + Pydantic validation fallback) with per-block Pydantic models in `iterable/ai/models.py`. Schema-block LLM calls are batched when columns > 100.
- **AI context, progress, and sampling**: `context` parameter (title, description, tags, territory, source_url, card metadata) threaded into prompts; in-process progress hooks with a `Stage` enum and `progress` callback plus per-stage structured JSON logging (`iterable/ai/progress.py`); size-based sampling tiers driven by `MAX_ROWS_SAMPLING` (`iterable/ai/sampling.py`).
- **File metadata and multi-table docs**: File metadata helpers (size, sha256, encoding, record_count, table_count) in `iterable/ai/fileinfo.py`; XLS/XLSX multi-table documentation with `tables=` selection and per-table schema blocks.
- **Generic OpenAI-compatible provider**: Honors `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_DEFAULT_MODEL` environment variables.
- **Extended column statistics**: `ops.stats.compute()` gains optional `null_fraction`, `top_values`, and `is_dictionary` (via `DICT_THRESHOLD`).
- **Format metadata registry**: New `iterable/helpers/format_registry.py` with declarative `FormatDescriptor` entries as the single source of truth for built-in format metadata. `detect.py` now derives `DATATYPE_REGISTRY`, `READ_ONLY_FORMATS`, `TEXT_DATA_TYPES`, and `FLAT_TYPES` from the descriptor table; content-based magic-byte detection uses `match_magic_prefix()`. Lookup API: `get_descriptor()`, `iter_descriptors()`. `capabilities.py` uses descriptor-based read-only checks. See OpenSpec change `add-format-metadata-registry` and `tests/test_format_registry.py`.
- **Ingest and codec deduplication**: Shared SQL ingest helpers (`create_text_table`, `run_batched_ingest`) in `iterable/ingest/_sql_base.py` for PostgreSQL/MySQL/SQLite backends. Shared codec stream helper `get_underlying_fileobj()` in `iterable/codecs/_stream.py` for gzip/bz2/zstd.
- **Uncovered format tests**: New `tests/test_uncovered_formats.py` with registry, round-trip, and contract tests for the ten formats that previously had no dedicated coverage (plan item 4.1).
- **Conformance fixture auto-discovery**: `tests/conformance_fixtures.py` discovers golden fixtures; `dev/scripts/find_missing_fixtures.py` reports text/codec and binary golden gaps (CI advisory).
- **Format doc stubs**: `dev/scripts/generate_format_doc_stubs.py` and 23 stub pages under `docs/docs/formats/`.
- **Per-package coverage tracking**: `dev/scripts/coverage_by_package.py` reports package-level coverage with advisory floors (`--check`).

### Changed
- **Fixture consolidation**: All test data merged into `tests/fixtures/`; `tests/testdata` is a symlink for legacy paths; repo-root `testdata/` removed (plan item 4.3).
- **Detect module split**: Content-based detection in `iterable/helpers/content_detection.py`; `open_iterable()` in `iterable/helpers/open_iterable.py` (plan item 3.4).
- **Guidance and DataFrame splits**: Actionable error guidance moved to `iterable/guidance.py`; shared `to_pandas`/`to_polars`/`to_dask` logic in `iterable/dataframe_adapters.py` (plan item 3.4).
- **Codec base split**: `BaseCodec` moved to `iterable/codec_base.py` (re-exported from `iterable.base`) (plan item 3.4).
- **Strict mypy core (partial)**: `disallow_untyped_defs` enabled for twelve core modules in `pyproject.toml` (plan item 3.5); blocking in CI.
- **Placeholder formats documented**: Module docstrings for `flatbuffers` and `hudi` clarify partial/schema-dependent support; removed stale `7zcodec.py_` duplicate (plan item 3.3).
- **ZIP wrappers on `BaseFileIterable`**: `ZIPSourceWrapper` and `ZIPXMLSource` now extend `BaseFileIterable` with proper close/reset lifecycle and `_closed` handling (plan item 3.3).
- **Docs site build**: Docusaurus build fixed (MDX placeholders, format link cleanup, `FORMAT_PAGE_TEMPLATE.md` moved out of `docs/docs/`). CI `docs` job runs blocking `npm run build`.
- **Pre-commit hooks**: Ruff bumped to v0.14.9; hook versions aligned with CI tooling.
- **Install hints**: `install_extra_hint()` in `format_registry.py` drives per-format `pip install iterabledata[<extra>]` messages in `_load_symbol`.

### Fixed
- **XML `tagname`**: `iterableargs['tagname']` is no longer overwritten with `None` after `super().__init__()` in `xml.py`.
- **Pickle `read_bulk`**: Returns `[]` at EOF instead of raising `StopIteration` in `picklef.py` (conformance contract).

## [1.0.12] - 2026-06-12

### Security
- **SQL identifier quoting in ingest**: PostgreSQL, MySQL, SQLite, and DuckDB ingest backends now validate and quote table and column names before interpolating them into SQL statements (new `iterable/ingest/identifiers.py`), preventing SQL injection through crafted identifiers. Control characters in identifiers are rejected.

### Added
- **Default `read_bulk()` in `BaseIterable`**: The base class now provides a concrete `read_bulk()` implementation (read() loop with StopIteration handling). 86 identical per-format implementations were removed; formats keep optimized overrides where they exist (Parquet, CSV, SQLite, etc.).
- **Format conformance test suite**: New `tests/test_format_conformance.py` validates every format in `DATATYPE_REGISTRY` (class loads, static `id()`, iterator contract methods) and verifies runtime behavior (StopIteration at EOF, `read_bulk` semantics, reset round-trip) for fixture-backed formats.
- **Shared datatype helpers**: New `iterable/datatypes/_shared.py` with `graph_to_records()` (GEXF/GraphML/DOT) and `rdf_term_to_str()` (TriG/N3/TriX), replacing per-module duplicates.
- **`zipxml` registry entry**: `ZIPXMLSource` is now registered in `DATATYPE_REGISTRY` and usable via `open_iterable(..., iterableargs={"format": "zipxml", "tagname": ...})`; it also gained proper `reset()` and static `id()` implementations (same for `ZIPSourceWrapper`).
- **`feed` registry alias**: canonical "feed" format id now resolves alongside "atom"/"rss".
- **Project URLs**: `Documentation` and `Changelog` URLs added to packaging metadata.
- **Validation hooks on write**: JSON, Parquet, SQLite, TopoJSON, JSONL, Arrow, and YAML now apply `validation_hook` in `write()` and `write_bulk()` (previously only CSV did). Invalid rows are skipped when `on_validation_error="skip"`.
- **Specs**: New capabilities `validation-consistency` and `sqlite-optimization`; `topojson-format` extended with write-structure requirement.
- **Confidence Scores for Format Detection**: Detection results now include confidence scores (0.0-1.0) and detection method
  - `detect_file_type()` returns `confidence` and `detection_method` fields
  - Filename detection: confidence 1.0, method "filename"
  - Magic number detection: confidence 0.95-0.99, method "magic_number"
  - Heuristic detection: confidence 0.70-0.90, method "heuristic" (varies by match quality)
  - See `docs/docs/api/open-iterable.md` for detailed confidence score documentation
- **Memory Usage Benchmarks**: New benchmark script `dev/benchmarks/bench_memory_usage.py` for comparing memory usage
  - Measures memory usage for streaming vs non-streaming formats
  - Demonstrates memory efficiency improvements from streaming implementations
  - Reports memory per record and streaming status

### Changed
- **CI consolidation**: `ci.yml`, `test.yml`, and `lint.yml` merged into a single `ci.yml` with three jobs (lint, test matrix across 3 OS x Python 3.10-3.12, security). Ruff lint/format, mypy on core modules (`types.py`, `exceptions.py`, `async_base.py`), and Bandit high-severity scans are now blocking; full mypy, pydocstyle, vulture, radon, and pip-audit remain advisory.
- **Single PyPI publish path**: `release.yml` no longer uploads to PyPI directly; publishing happens exclusively in `python-publish.yml` (triggered by GitHub Release publication) using PyPI Trusted Publishing instead of token secrets. Release tests now install via `pip install -e ".[dev]"` instead of legacy `requirements.txt`.
- **Docs deployment target**: Docusaurus config now points at the real repository (`datenoio/iterabledata`) and publishes to `https://datenoio.github.io/iterabledata/` (previously configured for a non-existent `iterabledata.github.io` site).
- **`iterable.ingest` is the submodule again**: `from iterable import ingest; ingest.to_db(...)` works as documented (previously `iterable.ingest` was accidentally bound to the `to_db` function itself).
- **`iterable.validate` is the submodule again**: `from iterable import validate; validate.iterable(...)` works as documented (previously bound to the `iterable()` function itself). `validate.iterable(..., mode="stats")` now actually returns the statistics dictionary instead of an exhausted generator.
- **READ_ONLY_FORMATS updated**: added missing read-only formats fasta/fastq (and aliases), bam, sam, trig, n3, trix, graphml, gexf, dot/gv, xlsb, and the `nc` netcdf alias.
- **Data types consistency**: SQLite `read_bulk()` now uses `cursor.fetchmany(size)` for efficient bulk reads. TopoJSON `write_bulk()`/`write()` buffer records and emit a single valid TopoJSON document (`{"type": "Topology", ...}`) on `close()`.
- **Exception Hierarchy**: Comprehensive exception hierarchy replaces generic exceptions
  - **New Base Exception**: `IterableDataError` - Base exception for all library errors
  - **Format Exceptions**: `FormatError`, `FormatNotSupportedError`, `FormatDetectionError`, `FormatParseError`
  - **Codec Exceptions**: `CodecError`, `CodecNotSupportedError`, `CodecDecompressionError`, `CodecCompressionError`
  - **Read/Write Exceptions**: `ReadError`, `WriteError`, `WriteNotSupportedError`, `StreamingNotSupportedError`
  - **Resource Exceptions**: `ResourceError`, `StreamNotSeekableError`, `ResourceLeakError`
  - All format implementations updated to use specific exceptions instead of `NotImplementedError`, `ValueError`, or generic `Exception`
  - Exception messages include error codes for programmatic handling
  - See `docs/docs/getting-started/migration-guide.md` for migration guide
- **Format Detection**: Enhanced content-based format detection with confidence scores
  - `detect_file_type_from_content()` now returns `(format_id, confidence, method)` tuple
  - `detect_file_type()` includes `confidence` and `detection_method` in results
  - Improved detection accuracy with confidence scoring
  - See `docs/docs/api/open-iterable.md` for detection behavior documentation
- **Streaming Status Reporting**: Improved accuracy of streaming capability detection
  - Capability system updated to use known non-streaming formats list
  - Detects conditional streaming (e.g., JSON uses streaming for files >10MB)
  - `is_streaming()` method now accurately reflects actual streaming behavior
- **Documentation**: Enhanced documentation with memory warnings and error handling guides
  - Added memory warnings for non-streaming formats in `capabilities.md`, `best-practices.md`, and format-specific docs
  - Added comprehensive error handling guide with exception hierarchy examples
  - Added format detection details with magic numbers table and confidence scores
  - Updated migration guide with exception handling changes
- **Documentation Improvements**: Standardized examples and expanded coverage
  - Standardized all examples to use context managers consistently
  - Added error handling sections to all format documentation (JSON, YAML, XLSX, ODS, TOML, FWF, etc.)
  - Converted parameter documentation to structured tables with Type, Default, Required, Description columns
  - Created comprehensive performance guide (`docs/docs/getting-started/performance.md`) covering bulk operations, memory management, format selection, compression, streaming vs batch, DuckDB engine, benchmarking
  - Expanded troubleshooting guide with factory method issues, reset operation issues, context manager issues, exception handling, common error messages reference, debugging tips
  - Updated migration guide with factory methods, type hints, and improved initialization validation
  - Added resource management documentation with context manager patterns, cleanup on exceptions, reset operations

### Fixed
- **PCAP iterator contract**: `PCAPIterable.read()` now raises `StopIteration` at end of file instead of returning `None`; added missing static `id()` and a `reset()` that clears reader state.
- **Async error propagation**: `AsyncBaseIterable.__anext__` no longer converts arbitrary exceptions (parse errors, I/O errors) into `StopAsyncIteration`; only source exhaustion ends iteration. `AsyncBaseFileIterable.aread()` now correctly handles `StopIteration` raised inside executor threads (previously surfaced as `RuntimeError`).
- **`read_bulk` at EOF**: AVRO, XLS, and XLSX `read_bulk()` no longer raise `StopIteration` when the source is exhausted mid-chunk; they return the partial chunk (and `[]` thereafter) per the documented contract.
- **Double-counting in SQL ingest**: PostgreSQL, MySQL, SQLite, and DuckDB ingest no longer duplicate the first row when given a list (the schema-probe row was re-read because a fresh iterator was created for the main loop).
- **NumPy invalid-shape error**: `NumPyIterable` no longer crashes with `TypeError` when raising `FormatNotSupportedError` for unsupported array shapes (constructor arguments were passed incorrectly).
- **Typed core modules**: `iterable/types.py`, `iterable/exceptions.py`, and `iterable/async_base.py` are now mypy-clean; exception `__str__` guidance guards against `None` format/codec ids.
- **Memory Anti-Patterns**: Fixed memory loading patterns in format implementations
  - JSON format: Uses `ijson` for streaming when files >10MB (was loading entire file)
  - GeoJSON format: Uses `ijson` for streaming large files (was loading entire file)
  - TopoJSON format: Uses `ijson` for streaming when files >10MB (was loading entire file)
  - Audited all formats using `fobj.read()` - documented legitimate cases in `MEMORY_AUDIT.md`
  - Memory usage remains constant for streaming formats regardless of file size
- **Exception Handling**: Replaced generic exceptions with specific exception types
  - Format parsing errors now raise `FormatParseError` with context (row_number, byte_offset, original_line)
  - Resource requirement errors now raise `ReadError` or `WriteError` with error codes
  - Format detection errors now raise `FormatDetectionError` instead of `ValueError`
  - Write operations on unsupported formats now raise `WriteNotSupportedError` instead of `NotImplementedError`
  - All format implementations updated (15+ files modified, 30+ exception instances replaced)
- **DuckDB Engine**: Refactored for better performance and security
  - Replaced string formatting with parameterized queries to prevent SQL injection
  - Optimized DataFrame conversions using DuckDB's native `.df()` method when pandas available
  - Improved error handling with specific exceptions (`ReadError`, `FormatNotSupportedError`, `FormatParseError`)
  - Simplified batch loading logic with helper methods for better maintainability
- **Base Class Design**: Converted to Abstract Base Class (ABC) with proper method signatures
  - `BaseIterable` now enforces `read()` and `read_bulk()` as abstract methods
  - Default implementations for `write()`, `write_bulk()`, `is_flat()`, `has_totals()`, etc.
  - Updated all 87+ format implementations to match consistent method signatures
  - Fixed `skip_empty` parameter defaults and `DEFAULT_BULK_NUMBER` usage across all formats
- **Resource Management**: Improved resource cleanup and error handling
  - Added seekable stream validation in `reset()` with clear error messages
  - Improved exception handling in `reset()` and `close()` methods
  - Simplified codec cleanup logic with proper error handling
  - Added comprehensive resource leak detection tests
  - Enhanced context manager support with proper cleanup on exceptions
- **Bulk Operations**: Optimized bulk read operations for better performance
  - Parquet/Arrow formats: Direct batch consumption with batch caching (10-100x faster)
  - ARFF/TOML formats: List slicing optimizations (2-5x faster)
  - ORC format: Direct iterator access optimization
  - All optimizations maintain backward compatibility and transparent performance improvements
- **Type Hints**: Comprehensive type annotation coverage
  - Added type hints to all public methods in base classes (`BaseIterable`, `BaseFileIterable`, `BaseCodec`)
  - Added type hints to all 95+ format implementation files
  - Created `Protocol` classes for duck typing (`Readable`, `Writable`, `Seekable`, `FileLike`)
  - Added `TypeVar` definitions for generic types (`T`, `T_co`, `T_contra`, `BufferType`, `DataFrameType`)
  - Enabled strict mypy checking with per-module overrides for optional dependencies
  - Added type stub packages for optional dependencies (`types-pyyaml`, `types-requests`, etc.)

### Added
- **Factory Methods for Initialization**: New class methods for clearer, type-safe initialization
  - `BaseFileIterable.from_file()` - File-based initialization with validation
  - `BaseFileIterable.from_stream()` - Stream-based initialization
  - `BaseFileIterable.from_codec()` - Codec-based initialization
  - Factory methods provide better error messages and prevent invalid configurations
  - All format implementations automatically inherit factory methods
  - Backward compatible - existing `__init__()` calls continue to work
  - See `docs/docs/getting-started/migration-guide.md` for usage examples
- **Type System**: Comprehensive type hints and type-safe helpers
  - Type aliases: `Row`, `IterableArgs`, `CodecArgs` for common dictionary types
  - Result dataclasses: `ConversionResult`, `FileConversionResult`, `BulkConversionResult`, `PipelineResult`
  - Typed helpers: `as_dataclasses()` and `as_pydantic()` for converting dict rows to typed objects
  - `py.typed` marker file for type checker support
  - See `docs/docs/api/type-system.md` for comprehensive documentation
- **Read-Ahead Caching**: Optional prefetching for improved I/O performance
  - Configurable via `iterableargs={'read_ahead': True, 'read_ahead_size': 10}`
  - Automatically refills buffer when it drops below threshold (30% by default)
  - Provides `peek()` method for non-consuming access to next row
  - Particularly beneficial for network sources and slow I/O
  - Disabled by default, opt-in feature
- **Parallel Bulk Conversion**: Concurrent file conversion support
  - `bulk_convert()` now supports `parallel=True` parameter
  - Uses `ThreadPoolExecutor` with configurable worker count (defaults to min(4, CPU count))
  - Processes multiple file conversions concurrently while maintaining error handling
  - Progress callbacks supported in parallel mode
  - Atomic writes supported in parallel mode
  - Sequential mode remains default for backward compatibility
- **Debug Mode**: Comprehensive debug logging for troubleshooting
  - Enable via `open_iterable(..., debug=True)` or `ITERABLEDATA_DEBUG` environment variable
  - Format detection logging: shows detection steps, extension checks, content-based detection attempts
  - File I/O logging: logs file operations, modes, encoding, errors
  - Performance logging: pipeline execution metrics with throughput
  - Integrates with Python's standard logging framework
  - See `docs/docs/getting-started/troubleshooting.md` for usage
- **Enhanced Error Messages**: Actionable guidance in exception messages
  - Exception messages now include troubleshooting steps and installation instructions
  - Context-aware guidance for `FormatNotSupportedError`, `FormatDetectionError`, `FormatParseError`
  - Smart dependency suggestions and format alternatives
  - Documentation links included in error messages
- **Structured Logging**: JSON and human-readable structured logging support
  - `configure_structured_logging()` function for JSON or human-readable output
  - Operation context tracking with operation IDs and correlation IDs
  - Standard event types: format_detection, file_io, parsing, conversion, pipeline, error, performance
  - Environment variable support: `ITERABLEDATA_STRUCTURED_LOGGING`, `ITERABLEDATA_LOG_FORMAT`
  - Context propagation using `contextvars` for operation tracking
  - Opt-in feature, disabled by default
- **Progress Callback Enhancements**: Improved progress tracking with configurable intervals and enhanced stats
  - Configurable `progress_interval` parameter for `convert()`, `pipeline()`, and `bulk_convert()`
  - Enhanced progress stats: `bytes_read`, `bytes_written`, `percent_complete`, `estimated_time_remaining`
  - `with_progress()` helper function for progress tracking during direct iteration
  - Backward compatible - default interval (1000 rows) unchanged
  - See `docs/docs/api/observability.md` for usage examples
- **Validation Hooks**: Automatic data validation during read/write operations
  - `ValidationHook` protocol for custom validation functions
  - Error handling policies: `raise` (default), `skip`, `log`, `warn`
  - Factory functions: `schema_validator()` and `rules_validator()` for easy integration
  - Support for single hook or multiple hooks (chaining)
  - Integrated into read operations (`__iter__`) and write operations (`write()`, `write_bulk()`)
  - Configuration via `iterableargs`: `validation_hook` and `on_validation_error` parameters
  - See `docs/docs/api/validate.md` for comprehensive documentation
- **Connection Pooling**: Thread-safe connection pooling for database drivers
  - `ConnectionPool` abstract base class and `SimpleConnectionPool` implementation
  - Global pool registry for managing pools per connection string
  - Automatic connection reuse across multiple queries to the same database
  - Configurable pool size (`min_size`, `max_size`), timeout, and max idle time
  - Connection validation and automatic stale connection cleanup
  - Enabled by default, can be disabled per connection via `pool.enabled=False`
  - Integrated into PostgreSQL driver (pattern can be applied to other drivers)
  - Pool statistics and cleanup functions for monitoring and management
  - See `docs/docs/api/database-engines.md` for usage examples
- **Plugin System**: Comprehensive plugin architecture for extending IterableData
  - Support for format, codec, database driver, validation rule, and engine plugins
  - Automatic plugin discovery via Python entry points (`iterabledata.formats`, `iterabledata.codecs`, etc.)
  - Programmatic registration API for dynamic plugin loading
  - Built-in formats/codecs take precedence over plugins (priority system)
  - Error isolation - plugin errors don't crash the core library
  - Plugin metadata support (version, author, custom metadata)
  - Lazy plugin discovery for optimal performance
  - Integrated with existing format detection and capabilities systems
  - See `docs/docs/api/plugins.md` for comprehensive documentation and examples
- **Async/Await Support (Phase 1)**: Foundation for asynchronous I/O operations
  - `AsyncBaseIterable` and `AsyncBaseFileIterable` base classes with async iterator protocol
  - `aopen_iterable()` function for async file opening
  - Async methods: `aread()`, `aread_bulk()`, `awrite()`, `awrite_bulk()`, `areset()`, `aclose()`
  - Async context manager and async iterator support
  - Thread pool executor wrapper for synchronous operations (Phase 1)
  - Supports concurrent file processing and async iteration
  - Backward compatible - synchronous API unchanged
  - Phase 2 (native async I/O) and Phase 3 (advanced features) planned for future releases
- **Write Support Documentation**: Comprehensive write capability tracking
  - `supports_write()` convenience function to check write support
  - `READ_ONLY_FORMATS` registry with 27 read-only format IDs
  - Capability system distinguishes between actual write implementations and base class defaults
  - Write support roadmap document with prioritized implementation plan
  - See `docs/docs/api/capabilities.md` for read-only formats documentation
- **Comprehensive Test Suites**: Expanded testing coverage
  - Edge case tests: empty files, invalid data, boundary conditions, file permissions, encoding issues
  - Performance benchmarks: CSV/JSONL read/write, bulk operations, format detection, streaming
  - Memory profiling tests: streaming vs non-streaming formats, memory leak detection
  - Stress tests: 10GB+ file handling, concurrent access, error recovery
  - Performance regression tests: baseline tracking with configurable thresholds
  - Concurrent access tests: thread safety, state isolation, error handling
- **Database Engine Support**: Read-only access to SQL and NoSQL databases as iterable data sources
  - **PostgreSQL Support**: Full support for PostgreSQL databases via `psycopg2-binary`
    - Connection via connection strings or existing connection objects
    - Streaming queries using server-side cursors for memory efficiency
    - Table name auto-query: automatically builds `SELECT * FROM table` queries
    - Query parameters: `query`, `schema`, `columns`, `filter`, `batch_size`
    - Read-only transactions by default for safety
    - `list_tables()` helper function for database introspection
  - **ClickHouse Support**: Full support for ClickHouse databases via `clickhouse-connect`
    - Connection via connection strings or existing client objects
    - Streaming queries using batch processing with `max_block_size` for memory efficiency
    - Table name auto-query: automatically builds `SELECT * FROM table` queries
    - Query parameters: `query`, `table`, `database`, `columns`, `filter`, `batch_size`, `settings`, `format`
    - Read-only query validation by default for safety (validates queries are SELECT statements)
    - ClickHouse-specific query settings support for performance tuning
    - Native format (default) and JSONEachRow format support
    - `list_tables()` helper function for database introspection
  - **Database Driver Architecture**: Extensible driver registry system
    - `DBDriver` abstract base class for database-specific implementations
    - Driver registry with `register_driver()`, `get_driver()`, `list_drivers()`
    - `DatabaseIterable` wrapper providing `BaseIterable` interface for database sources
  - **Integration with Existing Features**:
    - Database sources work with `open_iterable()` via `engine` parameter
    - Database → file conversion via `convert()` function
    - Database sources in data pipelines via `pipeline()` function
    - DataFrame bridges (`.to_pandas()`, `.to_polars()`, `.to_dask()`) work with database sources
  - **Optional Dependencies**: New dependency groups for database support
    - `db`: All database engines (`psycopg2-binary`, `pymongo`, `elasticsearch`, `pymysql`, `pyodbc`, `clickhouse-connect`)
    - `db-sql`: SQL databases only (`psycopg2-binary`, `pymysql`, `pyodbc`, `clickhouse-connect`)
    - `db-nosql`: NoSQL databases only (`pymongo`, `elasticsearch`)
  - **Usage Examples**:
    ```python
    from iterable.helpers.detect import open_iterable
    
    # Read from PostgreSQL database
    with open_iterable(
        'postgresql://user:password@localhost:5432/mydb',
        engine='postgres',
        iterableargs={'query': 'users'}
    ) as source:
        for row in source:
            print(row)
    
    # Read from ClickHouse database
    with open_iterable(
        'clickhouse://user:password@localhost:9000/analytics',
        engine='clickhouse',
        iterableargs={'query': 'events', 'settings': {'max_threads': 4}}
    ) as source:
        for row in source:
            print(row)
    
    # Convert database to file
    from iterable.convert import convert
    convert(
        fromfile='postgresql://localhost/mydb',
        tofile='users.parquet',
        iterableargs={'engine': 'postgres', 'query': 'users'}
    )
    ```
  - **Planned Database Support**: MySQL/MariaDB, Microsoft SQL Server, SQLite, MongoDB, Elasticsearch/OpenSearch
  - **Documentation**: Comprehensive database engine documentation in `docs/docs/api/database-engines.md`
- **Extended Table Listing Support**: Extended `list_tables()` and `has_tables()` support to additional formats
  - **HTML Format**: List all `<table>` elements by ID, caption, or index
    - Prefers table IDs (`<table id="...">`) when available
    - Falls back to caption text (`<caption>...</caption>`) if no ID
    - Uses numeric indices as final fallback
  - **XML Format**: List all unique tag names found in the document
    - Returns sorted list of tag names that can be iterated
    - Supports namespace prefix stripping
  - **ZIPXML Format**: List all XML files within ZIP archives
    - Returns sorted list of XML filenames (`.xml` extension)
    - Filters out non-XML files in the archive
  - **Iceberg Format**: List all tables in Iceberg catalogs
    - Supports catalog-based table discovery
    - Handles namespace-based catalogs
  - **Hudi Format**: List all tables in Hudi catalogs or directories
    - Returns `None` for single table paths (expected behavior)
    - Supports catalog-based listing when available
  - **Delta Format**: Table listing support (returns `None` for single table directories, which is the common case)
    - `has_tables()` returns `False` to indicate single-table directory usage
    - Catalog-based listing would require additional configuration
  - **Documentation**: Added format-specific documentation with `list_tables()` examples
    - Created `docs/docs/formats/html.md` with table listing examples
    - Created `docs/docs/formats/zipxml.md` with XML file listing examples
    - Updated `docs/docs/formats/iceberg.md`, `docs/docs/formats/hudi.md`, `docs/docs/formats/delta.md` with table listing examples
  - **Tests**: Comprehensive test coverage for all new table listing implementations
- **Error Handling Controls**: Configurable error policies for handling malformed records in production ETL pipelines
  - **Error Policy Configuration**: New `on_error` parameter in `iterableargs` with three options:
    - `'raise'` (default) - Raise exception immediately when parse error occurs (maintains backward compatibility)
    - `'skip'` - Silently skip malformed records and continue iteration
    - `'warn'` - Log warning using Python's `warnings` module and continue iteration
  - **Error Logging**: New `error_log` parameter in `iterableargs` for logging errors to file or file-like object
    - Logs include contextual information: timestamp, filename, row number, byte offset, error message, original line
    - Supports both file path strings and file-like objects
    - Works with all error policies (`raise`, `skip`, `warn`)
  - **Enhanced Error Context**: Parse errors now include detailed contextual information:
    - Filename (if available)
    - Row number (1-indexed, header excluded for text formats)
    - Byte offset in file (when available)
    - Original line content (for text formats, when available)
  - **Format Support**: Error handling implemented for CSV, JSONL, and XML formats
  - **Usage Examples**:
    ```python
    from iterable.helpers.detect import open_iterable
    
    # Skip bad records and continue processing
    with open_iterable('data.csv', iterableargs={'on_error': 'skip'}) as source:
        for row in source:
            process(row)
    
    # Warn on errors and log to file
    with open_iterable(
        'data.jsonl',
        iterableargs={'on_error': 'warn', 'error_log': 'errors.log'}
    ) as source:
        for row in source:
            process(row)
    
    # Log errors while raising exceptions (for analysis)
    with open_iterable(
        'data.xml',
        iterableargs={'on_error': 'raise', 'error_log': 'errors.log'}
    ) as source:
        for row in source:
            process(row)
    ```

### Changed
- `open_iterable()` now accepts database engines via `engine` parameter (e.g., `'postgres'`, `'clickhouse'`, `'mysql'`, `'mongo'`)
- `convert()` now supports database sources (database → file conversion)
- `pipeline()` now supports database sources as input

## [1.0.11] - 2026-01-25

### Added
- **Atomic Writes for Safer File Operations**: Production-safe file writing with temporary files and atomic renames
  - **New `atomic` Parameter**: Added to `convert()`, `bulk_convert()`, and `pipeline()` functions
    - When `atomic=True`, writes to temporary file (`.tmp` suffix) and atomically renames to final destination
    - Ensures output files are never left in partially written state
    - Original files preserved on failure or interruption
    - Temporary files automatically cleaned up on both success and failure
  - **Production Safety**: Prevents data corruption from crashes, interruptions, or mid-process failures
  - **Backward Compatible**: Defaults to `atomic=False` for existing code compatibility
  - **Usage Examples**:
    ```python
    from iterable.convert.core import convert
    
    # Convert with atomic writes for production safety
    convert('input.csv', 'output.parquet', atomic=True)
    
    # Atomic writes in pipelines
    from iterable.pipeline import pipeline
    pipeline(source=source, destination=dest, process_func=func, atomic=True)
    ```
  - **Limitations**: Atomic writes only work on same filesystem (uses `os.replace()`)
- **Bulk File Conversion**: Convert multiple files at once using glob patterns, directories, or file lists
  - **New `bulk_convert()` Function**: Batch conversion of multiple files with aggregated results
    - Supports glob patterns (e.g., `'data/raw/*.csv.gz'`)
    - Supports directory paths (converts all files in directory)
    - Supports single file paths
    - Reuses existing `convert()` function internally for each file
  - **Flexible Output Naming**: 
    - Filename patterns with placeholders: `{name}`, `{stem}`, `{ext}`
    - Extension replacement via `to_ext` parameter
    - Example: `pattern='{name}.parquet'` or `to_ext='parquet'`
  - **Aggregated Results**: `BulkConversionResult` object with:
    - Total files processed, successful, and failed
    - Total rows converted across all files
    - Per-file conversion results
    - Aggregated errors and throughput metrics
  - **Error Resilience**: Continues processing remaining files if one fails
  - **All `convert()` Parameters Supported**: All parameters (batch_size, iterableargs, is_flatten, etc.) are passed through
  - **Usage Examples**:
    ```python
    from iterable.convert.core import bulk_convert
    
    # Convert all CSV files matching glob pattern
    result = bulk_convert('data/raw/*.csv.gz', 'data/processed/', to_ext='parquet')
    
    # Convert with custom filename pattern
    result = bulk_convert('data/*.csv', 'output/', pattern='{name}.parquet')
    
    # Convert entire directory
    result = bulk_convert('data/raw/', 'data/processed/', to_ext='parquet')
    
    # Access results
    print(f"Converted {result.successful_files}/{result.total_files} files")
    print(f"Total rows: {result.total_rows_out}")
    for file_result in result.file_results:
        if file_result.success:
            print(f"✓ {file_result.source_file}")
        else:
            print(f"✗ {file_result.source_file}: {file_result.error}")
    ```
- **Observability Features**: Progress tracking, metrics, and logging for conversions and pipelines
  - **Progress Callbacks**: Custom callbacks for real-time progress tracking
    - `convert()` now accepts `progress` parameter for periodic progress updates
    - `pipeline()` now accepts `progress` parameter for periodic progress updates
    - Callbacks receive stats dictionary with rows processed, elapsed time, and throughput
  - **Built-in Progress Bars**: Visual progress indicators using `tqdm`
    - `convert()` now supports `show_progress` parameter for automatic progress bars
    - Progress bars respect `silent` parameter and gracefully handle missing `tqdm`
  - **Standardized Metrics Objects**: Structured metrics for programmatic access
    - `convert()` now returns `ConversionResult` object with:
      - `rows_in`, `rows_out`, `elapsed_seconds`, `bytes_read`, `bytes_written`, `errors`
    - `pipeline()` now returns `PipelineResult` object with:
      - `rows_processed`, `elapsed_seconds`, `throughput`, `exceptions`, `nulls`
      - Supports both attribute access and dictionary-style access for backward compatibility
  - **Usage Examples**:
    ```python
    # Progress callback
    def cb(stats):
        print(f"Progress: {stats['rows_read']} rows read")
    
    result = convert('input.csv', 'output.parquet', progress=cb)
    print(f"Converted {result.rows_out} rows in {result.elapsed_seconds:.2f}s")
    
    # Progress bar
    result = convert('input.jsonl', 'output.parquet', show_progress=True)
    
    # Pipeline metrics
    result = pipeline(source, destination, process_func=transform, progress=cb)
    print(f"Throughput: {result.throughput:.0f} rows/second")
    ```
  - **Backward Compatibility**: All changes are additive and backward compatible
    - Existing code using `convert()` without return value handling continues to work
    - Existing code using `pipeline()` with dictionary-style stats access continues to work
- **Cloud Storage Support**: Direct access to cloud object storage (S3, GCS, Azure) via URI schemes
  - **Supported Providers**:
    - Amazon S3: `s3://` and `s3a://` schemes
    - Google Cloud Storage: `gs://` and `gcs://` schemes
    - Azure Blob Storage: `az://`, `abfs://`, and `abfss://` schemes
  - **Features**:
    - Transparent integration with existing format detection and codec logic
    - Works with all compression codecs (gzip, zstd, bz2, etc.)
    - Streaming support for memory-efficient processing
    - Authentication via environment variables or `storage_options` parameter
  - **Optional Dependencies**: New `cloud` extra group in `pyproject.toml`
    - Install with: `pip install iterabledata[cloud]`
    - Includes: `fsspec`, `s3fs`, `gcsfs`, `adlfs`
  - **Usage Examples**:
    ```python
    # Read from S3
    with open_iterable('s3://bucket/data.csv') as source:
        for row in source:
            print(row)
    
    # Read compressed file from GCS
    with open_iterable('gs://bucket/data.jsonl.gz') as source:
        for row in source:
            print(row)
    
    # Write to Azure with authentication
    with open_iterable(
        'az://container/output.jsonl',
        mode='w',
        iterableargs={'storage_options': {'connection_string': '...'}}
    ) as dest:
        dest.write({'name': 'Alice', 'age': 30})
    ```
  - **Note**: DuckDB engine does not support cloud storage URIs; use `engine='internal'` (default)
  - All existing functionality works identically for cloud storage as for local files
- **DataFrame Bridges**: Convenient methods to convert iterable data to Pandas, Polars, and Dask DataFrames
  - **Pandas Bridge** (`to_pandas()` method):
    - Convert iterable to pandas DataFrame: `df = source.to_pandas()`
    - Chunked processing: `for df in source.to_pandas(chunksize=100_000): ...`
    - Preserves nested data structures as dict/list columns
  - **Polars Bridge** (`to_polars()` method):
    - Convert iterable to Polars DataFrame: `df = source.to_polars()`
    - Chunked processing: `for df in source.to_polars(chunksize=100_000): ...`
    - Efficient memory usage and modern API
  - **Dask Bridge** (`to_dask()` method and helper function):
    - Single file: `ddf = source.to_dask()`
    - Multi-file support: `ddf = to_dask(['file1.csv', 'file2.jsonl'])` - automatically detects formats
    - Builds Dask computation graph from multiple files
    - Supports out-of-core and distributed processing
  - **Optional Dependencies**: New `dataframes` extra group in `pyproject.toml`
    - Install with: `pip install iterabledata[dataframes]`
    - Includes: `pandas`, `polars`, `dask[dataframe]`
  - All methods raise helpful `ImportError` messages if dependencies are missing
  - Works with all supported formats (CSV, JSONL, Parquet, etc.)
  - Example usage:
    ```python
    # Pandas
    with open_iterable('data.csv.gz') as src:
        df = src.to_pandas()
    
    # Polars with chunking
    with open_iterable('large.csv') as src:
        for df in src.to_polars(chunksize=100_000):
            process(df)
    
    # Dask multi-file
    from iterable.helpers.bridges import to_dask
    ddf = to_dask(['file1.csv', 'file2.jsonl', 'file3.parquet'])
    result = ddf.groupby('category').sum().compute()
    ```
- **DuckDB Engine Pushdown Optimizations**: Advanced query optimizations for DuckDB engine
  - **Column Projection Pushdown** (`columns` parameter in `iterableargs`):
    - Only read specified columns from disk, reducing I/O and memory usage
    - Example: `iterableargs={'columns': ['name', 'age']}`
    - Works with CSV, JSONL, JSON, and Parquet formats
  - **Filter Pushdown** (`filter` parameter in `iterableargs`):
    - Filter rows at the database level before reading into Python
    - Supports SQL string filters: `iterableargs={'filter': "age > 18 AND status = 'active'"}`
    - Supports Python callable filters: `iterableargs={'filter': lambda row: row['age'] > 18}`
    - Python callables fall back to Python-side filtering if not translatable to SQL
  - **Direct SQL Query Support** (`query` parameter in `iterableargs`):
    - Execute full SQL queries while maintaining iterator interface
    - Example: `iterableargs={'query': 'SELECT name, age FROM read_csv_auto(\'file.csv\') WHERE age > 18 ORDER BY age DESC LIMIT 100'}`
    - Validates queries are read-only (rejects DDL/DML operations)
    - When `query` is provided, `columns` and `filter` parameters are ignored
  - **Format Detection Improvements**:
    - DuckDB engine now correctly detects file format and uses appropriate DuckDB function
    - CSV files use `read_csv_auto()`
    - JSONL/NDJSON files use `read_json_auto()`
    - JSON files use `read_json_auto()`
    - Parquet files use `read_parquet()`
  - **Combined Pushdown**: Support combining `columns` and `filter` for maximum efficiency
  - **Backward Compatible**: All changes are additive; existing code continues to work
  - Example usage:
    ```python
    # Column projection + filter pushdown
    with open_iterable(
        'data.csv',
        engine='duckdb',
        iterableargs={
            'columns': ['name', 'age'],
            'filter': 'age > 18'
        }
    ) as src:
        for row in src:
            process(row)
    
    # Direct SQL query
    with open_iterable(
        'data.parquet',
        engine='duckdb',
        iterableargs={
            'query': 'SELECT name FROM read_parquet(\'data.parquet\') WHERE age > 18'
        }
    ) as src:
        for row in src:
            process(row)
    ```
- **Error Handling Controls**: Configurable error policies and enhanced error context for robust data processing
  - **Configurable Error Policy** (`on_error` parameter in `iterableargs`):
    - `'raise'` (default) - Raise exceptions immediately (current behavior)
    - `'skip'` - Silently skip malformed records and continue processing
    - `'warn'` - Log warnings and continue processing (uses Python's `warnings` module)
  - **Error Logging** (`error_log` parameter in `iterableargs`):
    - Supports file path (string) or file-like object
    - Structured JSON log format with timestamp, filename, row number, byte offset, error message, and original line
    - Errors are logged regardless of error policy (useful for later analysis)
  - **Enhanced Error Context**:
    - `FormatParseError` and `ReadError` now include contextual attributes:
      - `filename` - File where error occurred
      - `row_number` - Row number (1-indexed, header excluded)
      - `byte_offset` - Byte offset in file where error occurred
      - `original_line` - Original line content that failed to parse (for text formats)
    - Error messages automatically include all available context
  - **Format Support**: Error handling implemented for CSV and JSONL formats
    - Other formats will benefit from base error handling infrastructure
  - **Backward Compatible**: Default behavior (`on_error='raise'`) maintains existing functionality
  - Example usage:
    ```python
    with open_iterable(
        'data.csv',
        iterableargs={'on_error': 'skip', 'error_log': 'errors.log'}
    ) as src:
        for row in src:
            process(row)
    ```
- **Type Hints and Typed Helpers**: Comprehensive type annotations and type-safe helper functions for modern Python projects
  - **Type Aliases** (`iterable/types.py`): Common type aliases for better code readability
    - `Row = dict[str, Any]` - Type alias for data rows
    - `IterableArgs = dict[str, Any]` - Type alias for iterable configuration arguments
    - `CodecArgs = dict[str, Any]` - Type alias for codec configuration arguments
  - **Complete Type Hints**: Full type annotations across the public API
    - `open_iterable()` - All parameters and return type annotated
    - `BaseIterable` methods - `read()`, `write()`, `read_bulk()`, `write_bulk()`, and all other methods
    - `convert()` - All parameters annotated with proper types
    - `pipeline()` - Complete type annotations for all parameters and return values
  - **Type Marker File**: Added `py.typed` marker file to indicate package supports type checking
    - Enables mypy, pyright, and other type checkers to use the provided type hints
  - **Typed Helper Functions** (`iterable/helpers/typed.py`):
    - `as_dataclasses(iterable, dataclass_type)` - Converts dict-based rows to dataclass instances
      - Provides type safety and IDE autocomplete for dataclass fields
      - Automatically filters extra fields not in the dataclass definition
    - `as_pydantic(iterable, model_type, validate=True)` - Converts rows to Pydantic model instances
      - Optional validation against Pydantic schemas
      - Catches schema issues early with helpful error messages
      - Requires `pydantic>=2.0.0` (install with `pip install iterabledata[pydantic]`)
  - **Improved IDE Support**: Type hints enable better autocomplete, type checking, and documentation in modern IDEs
  - All type hints are backward compatible and don't affect runtime behavior
- **Vortex Format Support**: Added support for reading and writing Vortex columnar data files
  - **Vortex Format** (`iterable/datatypes/vortex.py`) - Modern columnar format with fast random access
    - Supports reading and writing Vortex files (`.vortex`, `.vtx` extensions)
    - Automatic format detection by extension and magic number (`VTXF`)
    - Uses `vortex-data` library for core operations
    - Integrates with PyArrow for data conversion (dict ↔ Vortex arrays)
    - Supports bulk operations and totals counting
    - Requires `vortex-data>=0.56.0` package (install with `pip install iterabledata[vortex]`)
    - **Note**: `vortex-data` requires Python ≥3.11, but the library gracefully handles this version constraint

## [1.0.10] - 2026-01-13

### Added
- **Enhanced Format Detection**: Added content-based format detection using magic numbers and heuristics
  - **Magic Number Detection**: Detects binary formats by reading file headers (magic numbers)
    - `PAR1` → Parquet format
    - `ORC` → ORC format
    - `PK\x03\x04` → ZIP-based formats (XLSX, DOCX, etc.)
    - `ARROW1` → Arrow/Feather format
  - **Content Heuristic Detection**: Detects text formats using content analysis
    - JSON detection: Files starting with `{` or `[`
    - CSV detection: Files with consistent delimiter patterns (commas, tabs, pipes)
    - JSONL detection: Files where each line is valid JSON
  - **Combined Detection Strategy**: Uses filename extension as primary method, content detection as fallback
    - Works for files without extensions
    - Works for streams without filenames
    - Handles files with incorrect extensions
  - **Stream Support**: Content-based detection works with non-seekable streams
  - See `iterable.helpers.detect.detect_file_type_from_content()` for details
- **Exception Hierarchy**: Added comprehensive exception hierarchy for better error handling
  - **Base Exceptions**: `IterableDataError` - Base exception for all library errors
  - **Format Exceptions**: `FormatError`, `FormatNotSupportedError`, `FormatDetectionError`, `FormatParseError`
  - **Codec Exceptions**: `CodecError`, `CodecNotSupportedError`, `CodecDecompressionError`, `CodecCompressionError`
  - **Read/Write Exceptions**: `ReadError`, `WriteError`, `StreamingNotSupportedError`
  - **Resource Exceptions**: `ResourceError`, `StreamNotSeekableError`, `ResourceLeakError`
  - All exceptions include error codes for programmatic handling
  - See `iterable.exceptions` module for details
- **Format Capability Reporting**: Added programmatic API to query format capabilities
  - `get_format_capabilities(format_id)` - Get all capabilities for a specific format
  - `list_all_capabilities()` - Get capabilities for all registered formats
  - `get_capability(format_id, capability)` - Query a specific capability for a format
  - Capabilities include: readable, writable, bulk_read, bulk_write, totals, streaming, flat_only, tables, compression, nested
  - Returns boolean values (True/False) or None for unknown/unsupported capabilities
  - Handles optional dependencies gracefully
  - See `iterable.helpers.capabilities` module for details
- **Table Listing Support**: Added `list_tables()` and `has_tables()` methods to discover available tables, sheets, datasets, and other named collections in multi-table formats
  - **Excel formats** (XLSX, XLS, ODS): List sheet names
  - **Database formats** (SQLite, DuckDB): List table names
  - **Scientific formats** (HDF5, NetCDF): List dataset/variable names
  - **Geospatial formats** (GeoPackage): List layer names
  - **Statistical formats** (RData): List R object names
  - **Markup formats** (HTML, XML): List table identifiers (HTML) or tag names (XML)
  - **Archive formats** (ZIPXML): List XML filenames within ZIP archives
  - **Data lake formats** (Iceberg, Hudi): List table names from catalogs
  - Methods can be called on instances (reuses open connections) or with filename parameter
  - Returns `list[str]` of names, empty list `[]` for empty files, or `None` for unsupported formats
  - See [BaseIterable Methods](/api/base-iterable#list_tables) documentation for details

### Improved
- **Format Detection**: Enhanced `detect_file_type()` and `open_iterable()` to use content-based detection when filename detection fails
  - Automatically falls back to magic number detection for binary formats
  - Automatically falls back to heuristic detection for text formats
  - Better error messages with `FormatDetectionError` exception
  - Improved support for files without extensions or with incorrect extensions

## [1.0.9] - 2026-01-12

### Added
- **New Data Format Support**: Added support for 6 new data formats across scientific, geospatial, web feed, CAD, and network analysis domains
  - **NetCDF** (`iterable/datatypes/netcdf.py`) - Network Common Data Form for scientific array data
    - Supports reading multi-dimensional scientific data
    - Automatic dimension detection with configurable iteration
    - Requires `netCDF4` package (install with `pip install iterabledata[netcdf]`)
  - **Mapbox Vector Tiles** (`iterable/datatypes/mvt.py`) - MVT/PBF format for geospatial vector tiles
    - Decodes Mapbox Vector Tiles with layer support
    - Extracts features with geometry and properties
    - Requires `mapbox-vector-tile` package (install with `pip install iterabledata[geospatial]`)
  - **TopoJSON** (`iterable/datatypes/topojson.py`) - Topology-preserving GeoJSON extension
    - Converts TopoJSON topology to GeoJSON features
    - Supports multiple objects within a topology
    - Requires `topojson` package (install with `pip install iterabledata[geospatial]`)
  - **Atom/RSS Feeds** (`iterable/datatypes/feed.py`) - Web feed formats
    - Unified support for both Atom and RSS feeds
    - Extracts entries with metadata, content, and tags
    - Requires `feedparser` package (install with `pip install iterabledata[feed]`)
  - **DXF** (`iterable/datatypes/dxf.py`) - AutoCAD Drawing Exchange Format
    - Reads CAD entities (lines, circles, polylines, text, etc.)
    - Extracts geometry and layer information
    - Requires `ezdxf` package (install with `pip install iterabledata[dxf]`)
  - **PCAP/PCAPNG** (`iterable/datatypes/pcap.py`) - Packet capture format for network analysis
    - Supports both PCAP and PCAPNG formats
    - Extracts packet timestamps and data
    - Requires `dpkt` package (install with `pip install iterabledata[pcap]`)
- **Format Detection**: Updated `iterable/helpers/detect.py` with new file extensions:
  - `.nc`, `.netcdf` for NetCDF files
  - `.mvt`, `.pbf` for Mapbox Vector Tiles
  - `.topojson` for TopoJSON files
  - `.atom`, `.rss` for web feeds
  - `.dxf` for AutoCAD files
  - `.pcap`, `.pcapng` for packet capture files

### Improved
- All new formats support the `totals()` method for counting records
- Enhanced format detection with better extension mapping
- Consistent error handling with helpful installation messages

## [1.0.8] - 2026-01-05

### Added
- **AI Agent Integration Guides**: 
  - `AGENTS.md` - Comprehensive guide for integrating IterableData with LangChain, CrewAI, and AutoGen agents
  - `GEMINI.md` - Complete guide for using IterableData with Google Gemini AI for data processing and analysis
- **Documentation Enhancements**:
  - Added `docs/docs/api/capabilities.md` - Capability matrix showing read/write/bulk/totals/streaming support by format
  - Updated Docusaurus configuration and sidebars
- **Development Tools**:
  - `dev/benchmarks/bench_import_open.py` - Benchmarking tool for import performance
  - `dev/scripts/inspect_zip.py` - Utility for inspecting ZIP file contents
  - `dev/scripts/verify_output.py` - Output verification script
  - Moved `find_missing_fixtures.py` to `dev/scripts/` directory
- **Examples**:
  - `examples/zipxml/` - New example demonstrating ZIP XML processing with README
  - Updated existing examples with improvements
- **Test Data**:
  - Added `testdata/test_zipxml.zip` - Test fixture for ZIP XML processing
  - Added `tests/test_property_roundtrip.py` - New test for property roundtrip functionality

### Improved
- **Format Detection**: Enhanced `iterable/helpers/detect.py` with improved detection logic and better error handling
- **Compression Codecs**: Updated all codec implementations (brotli, bz2, gzip, lz4, lzma, lzo, raw, snappy, szip, zip, zstd) with consistent patterns and improved error handling
- **Data Type Handlers**: Refactored all datatype modules for better consistency, error handling, and code organization
- **Conversion Core**: Improved `iterable/convert/core.py` with better format handling
- **Pipeline Processing**: Enhanced `iterable/pipeline/core.py` with improved state management and error handling
- **Helper Utilities**: Updated `iterable/helpers/utils.py` and `iterable/helpers/schema.py` with new functionality
- **Base Classes**: Improved `iterable/base.py` with better abstraction and error handling
- **Test Suite**: Comprehensive updates to all test files with improved fixtures and test coverage
- **Test Data**: Updated compression test fixtures (br, bz2, gz, lz4, xz, zst) with corrected data
- **Documentation**: Updated installation instructions and GitHub Pages setup documentation

### Fixed
- Removed obsolete test data files (`test_convert_csv_json.json`, `test_mysqldump_*.sql`, `test_warc_roundtrip.warc`)
- Fixed compression codec implementations for better consistency
- Improved error messages and handling across all modules

## [1.0.7] - 2024-12-15

### Added
- **Comprehensive Documentation**: Enhanced README.md with detailed usage examples, API reference, and comprehensive guides
- **GitHub Actions Release Workflow**: Automatic release generation with version verification, testing, and PyPI publishing support
- **Improved Examples**: Added examples for all major use cases including format conversion, pipeline processing, and DuckDB integration

### Improved
- **Documentation Structure**: Better organized README with clear sections for quick start, usage examples, and API reference
- **Release Process**: Automated CI/CD pipeline for building and publishing releases

### Fixed
- Documentation examples and code snippets updated for accuracy

## [1.0.5] - Previous Release

### Added
- DuckDB engine support
- Enhanced format detection
- Improved compression codec handling
- Pipeline processing framework
- Bulk operations support
