# ZIPXML Format

## Description

ZIPXML is a format for reading XML files stored within ZIP archives. This is useful when working with archives containing multiple XML files, such as data exports, document archives, or bulk XML data. The ZIPXML implementation allows you to iterate through XML files within a ZIP archive and extract records based on XML tag names.

## File Extensions

- `.zip` - ZIP archives containing XML files. Pass `"format": "zipxml"`: without it, `.zip` only names the
  compression, and `open_iterable()` raises `FormatNotSupportedError`.
- `.zipxml` - the same archives; the format is detected from the name

## Implementation Details

### Reading

The ZIPXML implementation:
- Uses Python's `zipfile` library for ZIP handling
- Uses `lxml` library for XML parsing
- Iterates through XML files within the ZIP archive
- Extracts records based on specified tag names
- Supports multiple XML files per archive
- Processes files sequentially

### Writing

Writing is not currently supported for ZIPXML format.

### Key Features

- **Multiple XML files**: Can process multiple XML files within a single ZIP archive
- **Tag-based extraction**: Extracts records matching a specific XML tag
- **File iteration**: Automatically iterates through all XML files in the archive
- **Table listing**: Can list all XML files within the ZIP archive
- **Namespace handling**: Supports XML namespace prefix stripping

## Usage

```python
from iterable import open_iterable

# Recommended: Using context manager (automatic cleanup)
# Basic reading - iterate through all XML files
with open_iterable('archive.zip', iterableargs={
    'format': 'zipxml',
    'tagname': 'item'  # Extract all <item> elements from all XML files
}) as source:
    for row in source:
        print(row)
# File automatically closed

# Discover available XML files
from iterable.datatypes.zipxml import ZIPXMLSource

# Before opening - discover XML files
iterable = ZIPXMLSource('archive.zip', tagname='item')
xml_files = iterable.list_tables('archive.zip')
print(f"Available XML files: {xml_files}")

# After opening - list all XML files
source = open_iterable('archive.zip', iterableargs={'format': 'zipxml', 'tagname': 'item'})
all_files = source.list_tables()
print(f"All XML files: {all_files}")

# Alternative: Manual close (still supported)
source = open_iterable('archive.zip', iterableargs={'format': 'zipxml', 'tagname': 'item'})
try:
    for row in source:
        print(row)
finally:
    source.close()
```

### Discovering Available XML Files

ZIP archives can contain multiple XML files. Use `list_tables()` to discover available XML files:

```python
from iterable.datatypes.zipxml import ZIPXMLSource

# Before opening - discover XML files
iterable = ZIPXMLSource('archive.zip', tagname='item')
xml_files = iterable.list_tables('archive.zip')
print(f"Available XML files: {xml_files}")
# Output: ['data1.xml', 'data2.xml', 'records.xml']

# After opening - list all XML files
source = open_iterable('archive.zip', iterableargs={'format': 'zipxml', 'tagname': 'item'})
all_files = source.list_tables()
print(f"All XML files: {all_files}")
```

### Reading One File of the Archive

ZIPXML reads all XML files of the archive. To read only one of them, use the [XML](xml.md) format and name the
file in `codecargs`:

```python
with open_iterable('archive.zip', codecargs={'member': 'data2.xml'}, iterableargs={
    'format': 'xml',
    'tagname': 'item'
}) as source:
    for row in source:
        print(row)
```

### Reading Again

A loop goes on from the current position, as in the other formats. After a complete loop, a second one gives no
records. Call `reset()` to start from the first file again:

```python
with open_iterable('archive.zip', iterableargs={'format': 'zipxml', 'tagname': 'item'}) as source:
    first = source.read()
    rest = list(source)   # without the first record
    source.reset()
    everything = list(source)
```

## Parameters

| Parameter | Type | Default | Required | Description |
|-----------|------|---------|----------|-------------|
| `format` | str | None | For `.zip` | `"zipxml"`. Not needed for files with the extension `.zipxml`. |
| `tagname` | str | None | **Yes** | XML tag name to extract records from. All elements matching this tag will be converted to records. |
| `prefix_strip` | bool | `True` | No | Strip XML namespace prefixes from element and attribute names. Set to `False` to preserve them: `dc:title` instead of `title`. See [XML](xml.md#namespace-prefixes). |

## ZIPXML Structure

A ZIP archive containing XML files:

```
archive.zip
├── data1.xml
│   └── <root><item>...</item></root>
├── data2.xml
│   └── <root><item>...</item></root>
└── records.xml
    └── <root><item>...</item></root>
```

The ZIPXML implementation:
1. Opens the ZIP archive
2. Iterates through the XML files, in the order of the archive
3. Extracts records matching the specified tag name
4. Yields records from all XML files sequentially

Files without a matching element are passed over.

### Which Files Are Read

- Files with the extension `.xml`, in upper or lower case. If such a file is empty or has no XML content, a
  `FormatParseError` is raised.
- Files with any other name whose content starts with `<`, after an optional byte order mark and white space.
  Examples are `.rdf`, `.gml` and names without an extension. HTML files start with `<` too and are also read.

Other files, such as `readme.txt` or images, are passed over. So are directories and the metadata that macOS adds
(`__MACOSX/`, `.DS_Store`). `list_tables()` gives the names of the files that are read.

With `on_error="skip"` or `"warn"`, a file that cannot be read completely does not end the reading.

## Error Handling

```python
from iterable import open_iterable

try:
    # Reading with error handling
    with open_iterable('archive.zip', iterableargs={
        'format': 'zipxml',
        'tagname': 'item'
    }) as source:
        for row in source:
            process(row)
except FileNotFoundError:
    print("ZIP file not found")
except ValueError as e:
    if "tagname" in str(e).lower():
        print("tagname parameter is required for ZIPXML files")
    else:
        print(f"Value error: {e}")
except Exception as e:
    print(f"Error reading ZIPXML: {e}")
```

### Common Errors

- **"tagname parameter is required"**: Must provide `tagname` parameter when reading ZIPXML files
- **ZIP parsing errors**: May indicate corrupted ZIP file or invalid archive format
- **"the XML document is truncated or damaged"**: A file in the archive ends before the end tag of its root element. The message names the file. With `on_error='skip'` or `'warn'` the reader gives the records before the break and goes on with the next file
- **"the XML document is damaged"**: An end tag in a file is one too many, or its start tag has a mistake, so that data is lost. `on_error` has the same effect as for a truncated file. See [XML](xml.md#common-errors)
- **Comments, unknown entities and unescaped `&`**: comments and processing instructions inside a record have no effect; an unknown entity such as `&nbsp;` and an unescaped `&` stay in the text as they are written. See [XML](xml.md#comments-and-entities).
- **XML parsing errors**: May indicate malformed XML within the archive
- **Missing lxml**: Install `lxml` package: `pip install lxml`
- **"Format 'zip' is not supported"**: Pass `"format": "zipxml"` for `.zip` files
- **"ZIPXMLSource requires a filename"**: Streams, cloud URLs and compressed archives (`.zip.gz`) are not supported
- **Empty archive**: ZIP files with no XML files will return empty results

## Limitations

1. **Read-only**: ZIPXML format does not support writing
2. **Tag name required**: Must specify the tag name to extract
3. **Sequential processing**: XML files are processed sequentially; use the XML format to read only one of them
4. **Memory usage**: Entire XML files are parsed, which may use significant memory for large files
5. **XML files only**: Other files in the ZIP are passed over, see [Which Files Are Read](#which-files-are-read)
6. **File path required**: Reads local files by their path, not streams or cloud URLs
7. **lxml dependency**: Requires `lxml` package

## Compression Support

ZIPXML files are already compressed ZIP archives. Archives with another compression on top, such as `.zip.gz`, are
not supported: decompress them first.

## Performance Considerations

### Performance Tips

- **Tag selection**: Only elements matching the specified tag are processed, improving performance
- **Memory usage**: Large XML files within ZIP archives may use significant memory - monitor memory usage
- **File count**: Archives with many XML files will take longer to process
- **Compression**: ZIP archives are already compressed, so additional compression may not help

## Use Cases

- **Data exports**: Processing bulk XML data exports
- **Document archives**: Working with archives of XML documents
- **Bulk processing**: Processing multiple XML files efficiently
- **Legacy data**: Working with older XML-based archive formats

## Installation

ZIPXML format requires the `lxml` package:

```bash
pip install lxml
```

## Related Formats

- [XML](xml.md) - Base XML format for individual files
- ZIP compression codec (`.zip` suffix on other formats) — see [supported formats](/formats/)
- [Parquet](parquet.md) - Columnar format for bulk data
