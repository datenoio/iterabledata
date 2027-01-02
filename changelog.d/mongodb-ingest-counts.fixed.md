- MongoDB ingestion: when a batch fails, the counts include all documents of that batch that stay in the collection.
  - In upsert mode, `rows_updated` left out the documents stored before the rejected one.
  - The driver sends a batch over 48 MB in several parts. When a later part failed because of a lost connection, a
    refused command or a value that MongoDB cannot store, `rows_inserted` left out the parts before it.
