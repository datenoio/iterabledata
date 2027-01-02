---
title: TriG Format
description: RDF TriG quads in IterableData
---

# TriG Format

## Description

TriG is a text serialization of RDF datasets that extends Turtle with named graphs. IterableData parses TriG with `rdflib` and yields one record per quad (`subject`, `predicate`, `object`, `graph`). It is **read-only** in this release.

## File Extensions

- `.trig` — TriG RDF datasets

## Implementation Details

### Reading

- Loads a `Dataset` via `rdflib`
- Parses from filename or stream text (`format="trig"`)
- Materializes all quads as dicts of strings; `graph` is `None` for the default graph
- Flat records: one row per quad

The value of `graph` is the name of the graph:

| Graph in the file | Value of `graph` |
|---|---|
| `<http://example.org/g1> { ... }` or `ex:g1 { ... }` | The full URI: `http://example.org/g1` |
| `_:g1 { ... }` or `[] { ... }` | The blank-node identifier, such as `n67cc6aa42eff44f79bf855652f401eaeb2` |
| The default graph: triples outside a graph, or in `{ ... }` without a name | `None` |

[N-Quads](nquads.md) records of the default graph have no `graph` key, so `quad.get("graph")` gives `None` for both formats.

### Writing

Writing is not supported. Use [Turtle](turtle.md) when you need writable RDF in IterableData.

### Key Features

- **Quad model**: includes the name of the graph
- **rdflib backed**: standard RDF term stringification
- **Text format**: works with codecs on compressed `.trig.*` files

## Usage

```python
from iterable import open_iterable

with open_iterable("data.trig") as source:
    for quad in source:
        print(quad["graph"], quad["subject"], quad["predicate"], quad["object"])
```

## Parameters

No format-specific `iterableargs`.

## Installation

```bash
pip install 'iterabledata[rdf]'
```

Requires `rdflib`.

## Limitations

1. **Read-only**
2. **Memory**: entire graph loaded before iteration
3. **Requires rdflib**
4. Terms are stringified; typed literals / language tags are not structured fields
5. **Blank nodes**: `rdflib` makes the identifiers, so they are not the labels in the file, and they change each time the file is read. In one reading, a blank node has the same identifier as a graph, a subject and an object. There is no `_:` before it, which N-Quads records have
6. **Order**: records do not keep the order of the quads in the file
7. **Empty graphs** give no records

## Error Handling

- **ImportError**: missing `rdflib` — install `iterabledata[rdf]`
- **Write / parse failures**: invalid TriG raises rdflib parse errors; write pipelines should treat the format as read-only
- **I/O errors**: missing or unreadable files

## Related Formats

- [N3](n3.md) — Notation3
- [TriX](trix.md) — XML RDF triples
- [Turtle](turtle.md) — Turtle triples (read/write)
- [N-Quads](nquads.md) — line-oriented quads
