- **TriX files are no longer read as empty.** The reader gave no records for valid files, without an error,
  because `rdflib` puts the triples of each `<graph>` element in a separate graph. Now the triples of all
  graphs are read: graphs with a `<uri>`, with an `<id>`, and without a name.
  - A triple that is in two graphs gives two records.
