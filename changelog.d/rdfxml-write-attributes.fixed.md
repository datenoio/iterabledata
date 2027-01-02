- **RDF/XML output is valid for records read with `parse_as_triples=False`.** An attribute such as `@about` was
  written as an element `<@about>`, which no XML parser accepts. Nested elements, lists and missing values were
  written as the text of the Python value, such as `{'@lang': 'en', '#text': 'T'}` or `None`. None of this gave
  an error.
  - They are attributes, nested, repeated and empty elements now, as in XML output. An empty list writes nothing.
  - `@about`, `@resource` and the other attributes that RDF/XML defines get the prefix `rdf:`, and `@lang` gets
    `xml:`.
  - With `parse_as_triples=False`, `subject` is written. It was left out, so `dc:subject` was lost.
- **RDF/XML output keeps the `subject` of records without `triples`.** A record such as
  `{'subject': 'http://example.org/alice', 'name': 'Alice'}` was written without its subject, so it was read as a
  blank node. It gets `rdf:about` now, or `rdf:nodeID` if `subject_type` is `bnode`.
  - `subject` is written as a property if the record has `@about`, `@nodeID` or `@ID`, or if the value is a list or
    a dictionary.
