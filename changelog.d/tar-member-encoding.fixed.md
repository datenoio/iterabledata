- **TAR archives with JSON and other members are read.** Members of formats whose reader takes no text encoding
  raised `TypeError: __init__() got an unexpected keyword argument 'encoding'`.
  - Plain and compressed JSON, OTLP JSON, BED, GFF3, GTF, Apache log, RDF (Turtle, N3, TriG, TriX) and graph (DOT,
    GEXF, GraphML) members are read, with the `encoding` of the archive.
  - Compressed members of binary formats such as Parquet, Avro, ORC and XML-based formats (`data.parquet.gz`) are
    read too.
- **XLS, XLSX and ODS are read from an open stream**, also as a member of a TAR archive. They raised `TypeError`.
- **Compressed WARC is read from an open stream**, also as a member of a TAR archive. It raised `ValueError`.
