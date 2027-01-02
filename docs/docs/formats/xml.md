# XML Format

## Description

XML (eXtensible Markup Language) is a markup language for storing and transporting data. XML supports hierarchical/nested data structures and is widely used for data exchange. The XML implementation in Iterable Data parses XML files and extracts records based on a specified tag name.

## File Extensions

- `.xml` - Standard XML files

Without `tagname` and `format`, an `.xml` file with an SDMX data message opens with the [SDMX reader](sdmx.md). Use `format='xml'` to get the XML reader, for example for `list_tables()`.

## Implementation Details

### Reading

The XML implementation:
- Uses `lxml` library for parsing
- Supports iterative parsing for large files
- Extracts records based on a specified tag name
- Converts XML elements to dictionaries
- Handles attributes and text content
- Supports namespace prefix stripping

### Writing

The XML implementation streams one `<tagname>` element per record under a root element (default `root`, override with `root_tag` iterablearg). Record keys become child elements; `@name` keys become attributes, `#text` becomes mixed text, list values become repeated elements, and `None` becomes an empty element — matching what the reader produces.

### Key Features

- **Tag-based extraction**: Extracts records matching a specific XML tag
- **Namespace handling**: Strips XML namespace prefixes or keeps them
- **Attribute support**: XML attributes are included in records (prefixed with `@`)
- **Text content**: Element text is included (key: `#text`)
- **Iterative parsing**: Processes large files efficiently
- **Streaming writes**: One element per record, no buffering
- **Error recovery**: Reads documents with small mistakes, such as an unescaped `&`, without losing text. Truncated documents and documents in which an end tag is one too many raise an error

## Usage

```python
from iterable import open_iterable

# Recommended: Using context manager (automatic cleanup)
# Basic usage - specify tag name
with open_iterable('data.xml', iterableargs={
    'tagname': 'book'  # Extract all <book> elements
}) as source:
    for row in source:
        print(row)
# File automatically closed

# With namespace prefix stripping
with open_iterable('data.xml', iterableargs={
    'tagname': 'item',
    'prefix_strip': True  # Strip namespace prefixes
}) as source:
    for row in source:
        print(row)

# Alternative: Manual close (still supported)
source = open_iterable('data.xml', iterableargs={'tagname': 'book'})
try:
    for row in source:
        print(row)
finally:
    source.close()

# Writing - one <item> element per record under <root>
with open_iterable('out.xml', mode='w', iterableargs={'tagname': 'item'}) as target:
    target.write({'name': 'alpha', '@id': 'a1', 'tags': ['x', 'y']})
    target.write_bulk([{'name': 'beta'}])
```

### Discovering Available Tags

XML files can contain multiple tag types. Use `list_tables()` to discover available tag names:

```python
from iterable.datatypes.xml import XMLIterable

# Before opening - discover tag names
iterable = XMLIterable('data.xml')
tag_names = iterable.list_tables('data.xml')
print(f"Available tags: {tag_names}")

# After opening - list all tags (reuses open file)
source = open_iterable('data.xml', iterableargs={'tagname': 'book'})
all_tags = source.list_tables()  # Reuses open file handle
print(f"All tags: {all_tags}")

# Process different tag types
for tag_name in all_tags:
    with open_iterable('data.xml', iterableargs={'tagname': tag_name}) as source:
        print(f"Processing tag: {tag_name}")
        for row in source:
            process(row)
```

## Parameters

| Parameter | Type | Default | Required | Description |
|-----------|------|---------|----------|-------------|
| `tagname` | str | None | **Yes** | XML tag name to extract records from. All elements matching this tag will be converted to records. |
| `prefix_strip` | bool | `True` | No | Strip XML namespace prefixes from element and attribute names. Set to `False` to preserve them: `dc:title` instead of `title`. See [Namespace Prefixes](#namespace-prefixes). |

## XML Structure

The XML parser converts XML elements to dictionaries:

```xml
<book id="123" category="fiction">
    <title>Example Book</title>
    <author>John Doe</author>
</book>
```

Becomes:
```python
{
    'title': 'Example Book',
    'author': 'John Doe',
    '@id': '123',
    '@category': 'fiction'
}
```

### Namespace Prefixes

```xml
<item xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:x="http://example.org/x">
    <dc:title xml:lang="en">Example</dc:title>
    <x:title>Other</x:title>
</item>
```

With `prefix_strip=True`, the default, elements that differ only in their namespace get the same name and are joined into a list:
```python
{'title': [{'@lang': 'en', '#text': 'Example'}, 'Other']}
```

With `prefix_strip=False`, elements and attributes at every level keep the names that the document has:
```python
{'dc:title': {'@xml:lang': 'en', '#text': 'Example'}, 'x:title': 'Other'}
```

- The prefix is the one in the document. Another document can use another prefix for the same namespace. Names in a default namespace (`xmlns="..."`) have no prefix.
- `tagname` is always the name without the prefix: `item`, also for `<x:item>`.
- Records do not contain the namespace declarations. To write records with prefixes as a document that other XML parsers accept, add the declarations to each record: `{'@xmlns:dc': 'http://purl.org/dc/elements/1.1/', 'dc:title': 'Example'}`.

### Comments and Entities

- **Comments and processing instructions** have no effect: `<n>a<!-- c -->b</n>` is read as `ab`.
- **Unknown entities**, such as `&nbsp;` in a document that does not define it, stay in the text as they are written: `<n>a&nbsp;b</n>` is read as `a&nbsp;b`. Use `html.unescape()` if they come from HTML.
- **Entities of the document type** (`<!ENTITY co "ACME">`) are not resolved in a text, for security reasons. They stay as `&co;` too.
- **Attributes**: an unknown entity stays as it is written too: `k="a&nbsp;b"` is read as `a&nbsp;b`. An entity of the document type is resolved here, as RDF/XML needs it for `&xsd;string`.
- **Unescaped `&`**: an `&` that does not start a reference stays in the text: `<n>AT & T</n>` is read as `AT & T`. So does a reference to a character that XML does not allow, such as `&#0;`. Files in UTF-32, ISO-2022 and HZ encodings are the exception: the parser leaves out the `&`, and every `&amp;`, `&lt;` and `&gt;` in a text after it.
- **Unescaped `]]>`**: a `]]>` that does not end a CDATA section stays in the text: `<n>x ]]> y</n>` is read as `x ]]> y`. Files in UTF-32, ISO-2022 and HZ encodings are the exception: the parser leaves out the text before the `]]>`, and every `&amp;`, `&lt;` and `&gt;` in a text after it.
- **Other mistakes**: after a control character, a `--` inside a comment or a wrong end tag, the texts that follow keep their `&amp;`, `&lt;` and `&gt;`. The control character itself is left out. There are two exceptions: in files in UTF-32, ISO-2022 and HZ encodings, the parser leaves out these references after the mistake, and in all files it leaves out an entity of the document type, such as `&co;`, in a text after it.
- **Mixed content**: `#text` is the text before the first child element. Text after a child element is not read.

## Error Handling

```python
from iterable import open_iterable

try:
    # Reading with error handling
    with open_iterable('data.xml', iterableargs={
        'tagname': 'book'
    }) as source:
        for row in source:
            process(row)
except FileNotFoundError:
    print("XML file not found")
except ValueError as e:
    if "tagname" in str(e).lower():
        print("tagname parameter is required for XML files")
    else:
        print(f"Value error: {e}")
except Exception as e:
    print(f"Error reading XML: {e}")
    # XML parsing errors may indicate malformed XML
```

### Common Errors

- **"tagname parameter is required"**: Must provide `tagname` parameter when reading XML files. `list_tables()` gives the names in the file
- **"the XML document is truncated or damaged"**: The file ends before the end tag of its root element, for example after an interrupted download. An unescaped `<` in a text has the same effect, because the parser ignores everything after it. The reader raises `FormatParseError` after the last complete record; `iterableargs={'on_error': 'skip'}` or `'warn'` gives these records without the exception
- **"the XML document is damaged"**: An end tag has no start tag, or the start tag has a mistake, as in `<b k=1>x</b>`. The end tag closes the element around it, and the last ones close the root element too early, so the records after it are lost or data is in the wrong element. The reader raises `FormatParseError`, because the parser does not report the loss. `on_error='skip'` or `'warn'` gives the records that could be read; the one with the mistake can be incomplete. An extra end tag after which no data follows has no effect
- **XML parsing errors**: May indicate malformed XML - check file format
- **Memory errors**: Very large XML files may require more memory - consider processing in chunks
- **Missing lxml**: Install `lxml` package: `pip install lxml`

## Limitations

1. **Tag name required**: Must specify the tag name to extract
2. **Untyped values**: Scalars read back as text; write side accepts any record and stringifies scalars
3. **Memory for large files**: Uses iterative parsing but may still use significant memory
4. **Complex structures**: Very deeply nested structures may be difficult to work with
5. **Namespace complexity**: Complex namespaces may require manual handling
6. **lxml dependency**: Requires `lxml` package

## Compression Support

XML files can be compressed with all supported codecs:
- GZip (`.xml.gz`)
- BZip2 (`.xml.bz2`)
- LZMA (`.xml.xz`)
- LZ4 (`.xml.lz4`)
- ZIP (`.xml.zip`)
- Brotli (`.xml.br`)
- ZStandard (`.xml.zst`)

## Performance Considerations

### Performance Tips

- **Iterative parsing**: XML files are processed iteratively, making them memory-efficient for large files
- **Tag selection**: Only elements matching the specified tag are processed, improving performance
- **Compression**: Compressed XML files (`.xml.gz`, `.xml.zst`) can be processed efficiently
- **Memory usage**: Very large XML files may still use significant memory - monitor memory usage for files > 1GB
- **Namespace handling**: Stripping namespace prefixes (`prefix_strip=True`) is faster than preserving them

## Use Cases

- **Data exchange**: Interfacing with XML-based APIs
- **Legacy systems**: Working with older XML-based data formats
- **Document processing**: Processing structured documents
- **Web scraping**: Parsing XML responses

## Related Formats

- [RDF/XML](rdfxml.md) - RDF data in XML format
- [SDMX](sdmx.md) - Statistical data messages in XML and JSON
- [WARC](warc.md) - Web archive format (may contain XML)
