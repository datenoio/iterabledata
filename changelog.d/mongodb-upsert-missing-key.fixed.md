- **MongoDB upsert no longer replaces unrelated documents.** If a row had no value for `upsert_key`, because the field
  was missing or `None`, it replaced an arbitrary document of the collection, without an error. With a composite key,
  one missing field was enough to replace a document that had only the other fields in common.
  - Such a row is stored as a new document now, as the SQL databases do with NULL in a unique key.
  - A unique index on the key can reject it. Then the ingestion stops, and the error is in `errors`.
