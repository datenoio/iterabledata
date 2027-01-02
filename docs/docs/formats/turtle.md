# Turtle Format (RDF)

## Description

Turtle is a text-based format for representing RDF (Resource Description Framework) data. It's a human-readable serialization of RDF graphs. Turtle files represent RDF triples (subject-predicate-object) in a compact, readable format.

## File Extensions

- `.ttl` - Turtle RDF files
- `.turtle` - Turtle RDF files (alias)

## Implementation Details

### Reading

The Turtle implementation:
- Uses `rdflib` library for parsing
- Parses RDF triples from Turtle format
- Groups triples by subject
- Converts each subject to a dictionary with its properties. All values are text
- Uses the local name of the predicate as the key: `name` for `http://xmlns.com/foaf/0.1/name`
- Reads only some of the triples with the `subject` and `predicate` [parameters](#parameters)

The records come in any order, which can change between runs.

#### Repeated predicates

A predicate with several values is a list:

```turtle
@prefix e: <http://example.org/> .
e:alice e:name "Alice" ; e:knows e:bob, e:carol .
```

```python
{
    'subject': 'http://example.org/alice',
    'name': 'Alice',
    'knows': ['http://example.org/bob', 'http://example.org/carol'],
}
```

- The values are in the order of the file.
- A predicate with one value is a string, not a list. So the same key can be a list in one record and a string in
  another.
- Values with the same text are one value. `"Berlin"@en, "Berlin"@de` gives `'Berlin'`, because records do not have
  the language or the datatype.
- Versions up to 1.3.0 kept only one of the values, without an error.

#### Predicates with the same local name

If a subject has two predicates with the same local name, such as `dct:title` and `foaf:title`, the keys of both are
the whole URIs in this record: `http://purl.org/dc/terms/title` and `http://xmlns.com/foaf/0.1/title`. Records of
subjects with only one of them have the key `title`.

A predicate with the local name `subject`, such as `dct:subject`, always has its whole URI as the key, because
`subject` is the subject of the record.

Versions up to 1.3.0 kept only one of these values, without an error.

#### Blank nodes

The name of a blank node starts with `_:`, as a `subject` and as a value. A record that refers to a blank node has the
`subject` of the record for this node as the value. The names are not the labels in the file, and they are different
each time the file is read.

### Writing

Writing support:
- Serializes each record as RDF triples via `rdflib`
- Uses `subject` or `@id` as the subject URI; other keys become predicates
- Writes a list or a tuple as one triple for each value. An empty list writes nothing
- Writes a value as a URI if it is a valid URI that starts with `http://` or `https://`, as a blank node if it is a name
  such as `_:b1`, and as a literal otherwise
- Writes a record without a subject as a blank node
- Install with `pip install iterabledata[rdf]`

### Key Features

- **RDF format**: Represents RDF data
- **Human-readable**: More readable than RDF/XML
- **Triple grouping**: Groups triples by subject
- **Nested data**: Supports complex RDF structures
- **Repeated predicates**: Keeps all values of a predicate, as a list
- **Filtering**: Can filter by subject or predicate

## Usage

```python
from iterable import open_iterable

# Basic reading
with open_iterable('data.ttl') as source:
    for row in source:
        print(row)  # Each row represents a subject with its properties

# Only the record of one subject
with open_iterable('data.ttl', iterableargs={'subject': 'http://example.org/alice'}) as source:
    for row in source:
        print(row)

# Only the values of one predicate
with open_iterable('data.ttl', iterableargs={'predicate': 'http://xmlns.com/foaf/0.1/name'}) as source:
    for row in source:
        print(row['subject'], row['name'])

# Writing
with open_iterable('output.ttl', mode='w') as dest:
    dest.write({
        'subject': 'http://example.org/alice',
        'http://xmlns.com/foaf/0.1/name': 'Alice',
        'http://xmlns.com/foaf/0.1/knows': ['http://example.org/bob', 'http://example.org/carol'],
    })
```

## Parameters

- `subject` (str): Optional - Read only the record of the subject with this URI
- `predicate` (str): Optional - Read only the values of the predicate with this URI. Subjects that do not have it give
  no record. Use the whole URI, not the key in the records

With both, the triples must match both. If nothing matches, there are no records. Versions up to 1.3.0 accepted the two
parameters but did not use them.

Turtle files are always UTF-8, so there is no parameter for the encoding.

## Limitations

1. **RDF extra**: Requires `pip install iterabledata[rdf]` (`rdflib`)
2. **Memory usage**: Entire RDF graph is loaded into memory
3. **RDF complexity**: Complex RDF structures may be difficult to work with
4. **Triple grouping**: Triples are grouped by subject, which may not match all use cases
5. **Records do not have all of the graph**: They have no datatypes, languages or prefixes, and only the local names of
   most predicates. So if you write records that were read from a Turtle file, the records are the same when you read the
   result, except for the order of the values in lists and the names of blank nodes. But the graph is not the same:
   predicates are relative URIs such as `<name>`, all literals are plain text, and URIs that do not start with `http://`
   or `https://` are literals

## Compression Support

Turtle files can be compressed with all supported codecs:
- GZip (`.ttl.gz`)
- BZip2 (`.ttl.bz2`)
- LZMA (`.ttl.xz`)
- LZ4 (`.ttl.lz4`)
- ZIP (`.ttl.zip`)
- Brotli (`.ttl.br`)
- ZStandard (`.ttl.zst`)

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

## Related Formats

- [N-Triples](ntriples.md) - Simpler RDF format
- [N-Quads](nquads.md) - N-Triples with graph context
- [RDF/XML](rdfxml.md) - RDF in XML format
