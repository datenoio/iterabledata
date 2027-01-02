"""
Elasticsearch ingestor.
"""

from __future__ import annotations

import collections.abc
import hashlib
import json
import time
from collections.abc import Callable
from typing import Any

try:
    from elasticsearch import Elasticsearch
except ImportError:
    Elasticsearch = None

from ..types import Row
from .core import IngestionResult

MAX_ID_BYTES = 512  # Elasticsearch rejects longer document IDs


def _document_id(row: Row, key_fields: list[str]) -> str | None:
    """Return the document ID for the key of the row, or None if a key field is missing or None."""
    values = [row.get(field) for field in key_fields]
    if not values or any(value is None for value in values):
        return None
    if len(values) == 1:
        return str(values[0])

    # JSON keeps the values apart, unlike a separator, which the values can contain. Types that JSON does not have
    # are written with their name, so that Decimal("1.5") differs from "1.5".
    doc_id = json.dumps(
        values, ensure_ascii=False, separators=(",", ":"), default=lambda value: {type(value).__name__: str(value)}
    )
    encoded = doc_id.encode("utf-8", "surrogatepass")
    if len(encoded) > MAX_ID_BYTES:
        return f"sha256:{hashlib.sha256(encoded).hexdigest()}"
    return doc_id


def ingest(
    iterable: collections.abc.Iterable[Row],
    db_url: str,
    table: str,
    mode: str = "insert",
    upsert_key: str | list[str] | None = None,
    batch: int = 5000,
    create_table: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> IngestionResult:
    """
    Ingest data into Elasticsearch index.

    Args:
        iterable: An iterable of row dictionaries
        db_url: Elasticsearch connection URL
        table: Index name
        mode: Ingestion mode - "insert" or "upsert"
        upsert_key: Field name(s) to build the document ID from in upsert mode. A row in which one of them is
            missing or None is indexed without an ID, so it becomes a new document
        batch: Batch size for bulk operations
        create_table: Whether to create index if it doesn't exist
        progress: Optional progress callback

    Returns:
        IngestionResult with statistics
    """
    if Elasticsearch is None:
        raise ImportError(
            "elasticsearch is required for Elasticsearch ingestion. Install with: pip install elasticsearch>=8.0"
        )

    start_time = time.time()
    rows_processed = 0
    rows_inserted = 0
    rows_updated = 0
    errors: list[str] = []

    try:
        es = Elasticsearch([db_url])

        # Create index if needed
        if create_table:
            if not es.indices.exists(index=table):
                es.indices.create(index=table)

        # Prepare batch
        batch_actions: list[dict[str, Any]] = []
        rows_processed = 0
        key_fields = [upsert_key] if isinstance(upsert_key, str) else list(upsert_key or [])

        for row in iterable:
            action: dict[str, Any] = {"_index": table, "_op_type": "index", "_source": row}

            doc_id = _document_id(row, key_fields) if mode == "upsert" else None
            if doc_id is not None:
                action["_id"] = doc_id  # Index with ID = upsert

            batch_actions.append(action)
            rows_processed += 1

            if len(batch_actions) >= batch:
                from elasticsearch.helpers import bulk

                bulk(es, batch_actions)
                rows_inserted += len(batch_actions)
                batch_actions = []

                if progress:
                    progress({"rows_processed": rows_processed, "rows_inserted": rows_inserted})

        # Insert remaining batch
        if batch_actions:
            from elasticsearch.helpers import bulk

            bulk(es, batch_actions)
            rows_inserted += len(batch_actions)

    except Exception as e:
        errors.append(str(e))

    return IngestionResult(
        rows_processed=rows_processed,
        rows_inserted=rows_inserted,
        rows_updated=rows_updated,
        errors=errors,
        elapsed_seconds=time.time() - start_time,
    )
