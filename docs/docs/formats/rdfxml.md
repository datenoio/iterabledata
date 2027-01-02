# RDF/XML Format

## Description

RDF/XML is an XML-based serialization format for RDF (Resource Description Framework) data. It represents RDF triples (subject-predicate-object) in XML format. RDF/XML is one of the standard RDF serialization formats.

## File Extensions

- `.rdf` - RDF/XML files
- `.rdf.xml` - RDF/XML files (alias)

## Implementation Details

### Reading

The RDF/XML implementation:
- Uses `lxml` library for XML parsing
- Parses RDF Description elements
- Extracts RDF triples (subject-predicate-object)
- Reads a nested description as a record of its own. The object of the property is the `subject` of this record,
  with type `uri` or `bnode`. The indentation of the file has no effect. Of a property with both text and nested
  elements, only the text is read
- Groups triples by subject
- Converts RDF data to dictionaries

### Blank nodes

A blank node with `rdf:nodeID="x"` has the name `_:x`. The others are numbered: `_:bnode_1`, `_:bnode_2` and so on.
The names are unique in a file and the same each time the file is read with the same parameters. If a file has an
`rdf:nodeID` such as `bnode_1` and the number is already in use, the node gets the next free number.

The names are only valid in one file: `_:bnode_1` of another file is another node. Rename the nodes before you put
records of several files together.

### `rdf:parseType`

- `Resource`: the property element is a blank node. It gives a record of its own, like a nested description.
- `Literal`: the object is the XML content, such as `some <b>bold</b> text`, with the `object_datatype`
  `http://www.w3.org/1999/02/22-rdf-syntax-ns#XMLLiteral`. White space at the start and the end is removed, comments
  stay, and each outer element declares the namespaces that it uses. It is not in canonical form. Descriptions in
  the content are not records.
- `Collection`: the object is a blank node for the list. The members are records if they are descriptions, but the
  list itself (`rdf:first`, `rdf:rest`) is not read.

### Writing

Writing support:
- Writes RDF `Description` elements (simplified RDF/XML) in one `rdf:RDF` root, completed when the file is closed
- Triple-oriented records use `subject` plus a `triples` list
- Writes blank nodes with `rdf:nodeID`, as a subject and as an object, so they keep their names when the file is read.
  A record without `subject` is a blank node without a name
- Writes nested descriptions as separate `Description` elements
- A record without `triples` uses `subject` as the name of the node too: `rdf:about`, or `rdf:nodeID` if `subject_type` is `bnode`. The other keys are its properties. `subject` is a property itself with `parse_as_triples=False`, if the record has `@about`, `@nodeID` or `@ID`, or if the value is a list or a dictionary
- Other records, such as those read with `parse_as_triples=False`, are written like [XML](xml.md#writing): `@name` keys become attributes, `#text` the text, lists repeated elements, and dictionaries nested elements. Attributes that RDF/XML defines get their prefix: `@about` is written as `rdf:about`, `@lang` as `xml:lang`. Other prefixes, as in `dc:title`, need a declaration in the record: `'@xmlns:dc': 'http://purl.org/dc/elements/1.1/'`

### Key Features

- **RDF format**: Represents RDF data in XML
- **Triple extraction**: Extracts RDF triples
- **Subject grouping**: Groups triples by subject
- **Nested data**: Supports complex RDF structures
- **XML parsing**: Uses XML parsing for RDF data

## Usage

```python
from iterable import open_iterable

# Basic reading
with open_iterable('data.rdf') as source:
    for row in source:
        print(row)  # Contains RDF triples grouped by subject

# Writing
with open_iterable('output.rdf', mode='w') as dest:
    dest.write({'subject': 'http://example.org/alice', 'name': 'Alice'})
```

## Parameters

- `encoding` (str): File encoding (default: `utf8`)
- `tagname` (str): Name of the record element without the prefix (default: `Description`)
- `parse_as_triples` (bool): Read each record as a subject with a list of triples. Set to `False` to read it like [XML](xml.md), as a dictionary of its elements and attributes (default: `True`)
- `prefix_strip` (bool): Strip XML namespace prefixes (default: `True`). With `False` and `parse_as_triples=False`, elements and attributes keep their prefix, `dc:title` and `@rdf:about`; see [XML](xml.md#namespace-prefixes). In triples, the predicates get their namespace instead: `{http://purl.org/dc/elements/1.1/}title`

## Limitations

1. **lxml dependency**: Requires `lxml` package
2. **Memory usage**: Entire RDF graph may be loaded into memory
3. **RDF complexity**: Complex RDF structures may be difficult to work with
4. **XML complexity**: Complex XML namespaces may require manual handling
5. **Typed nodes**: Elements such as `<foaf:Person>` are read only with `tagname='Person'`, and give no `rdf:type`.
   Without it, a property with such an element has an object, but there is no record with this subject
6. **Not read**: `rdf:ID` and properties written as attributes. A description with `rdf:ID`, or with an empty
   `rdf:about`, is read as a blank node

## Compression Support

RDF/XML files can be compressed with all supported codecs:
- GZip (`.rdf.gz`)
- BZip2 (`.rdf.bz2`)
- LZMA (`.rdf.xz`)
- LZ4 (`.rdf.lz4`)
- ZIP (`.rdf.zip`)
- Brotli (`.rdf.br`)
- ZStandard (`.rdf.zst`)

## Use Cases

- **Semantic web**: Working with semantic web data
- **Linked data**: Processing linked data
- **Knowledge graphs**: Building and querying knowledge graphs
- **Metadata**: Working with RDF metadata


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.
- **Truncated file**: a document that breaks off, for example after an interrupted download, raises `FormatParseError`. Use `on_error='skip'` or `'warn'` to get the records before the break.
- **Extra end tag**: an end tag without a start tag, or whose start tag has a mistake (`<b k=1>x</b>`), raises `FormatParseError` if data is lost or in the wrong element because of it. See [XML](xml.md#common-errors).
- **Comments, unknown entities and unescaped `&`**: comments and processing instructions inside a record have no effect, except in the content of `rdf:parseType="Literal"`; an unknown entity such as `&nbsp;` and an unescaped `&` stay in the text as they are written. See [XML](xml.md#comments-and-entities).

## Related Formats

- [Turtle](turtle.md) - More readable RDF format
- [N-Triples](ntriples.md) - Simpler RDF format
- [N-Quads](nquads.md) - N-Triples with graph context
- [XML](xml.md) - Base XML format
