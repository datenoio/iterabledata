- **Elasticsearch upsert no longer overwrites documents with a different key.** Rows in which `upsert_key` was `None`
  all got the document ID `None`, and only the first field of a composite key was used. Such rows replaced each other
  without an error, and `rows_inserted` counted all of them.
  - A row with a missing or `None` key field is stored as a new document now, as the SQL databases do with NULL in a
    unique key. This includes rows that have only a part of a composite key.
  - The document ID of a composite key is a JSON array of all its values, such as `[1,"b"]`, or the SHA-256 hash of the
    array if it is longer than 512 bytes.
  - **The document IDs of composite keys change.** If you repeat an upsert with a composite key into an index made by
    an older version, the rows are added as new documents, and the old ones stay. Create the index again to avoid this.
    The document IDs of single keys do not change.
