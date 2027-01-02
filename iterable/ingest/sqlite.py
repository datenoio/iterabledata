"""
SQLite database ingestor.
"""

from __future__ import annotations

import collections.abc
import itertools
import sqlite3
import time
from collections.abc import Callable
from typing import Any

from ..types import Row
from ._sql_base import BatchCounts, create_text_table, run_batched_ingest
from .core import IngestionResult
from .identifiers import quote_columns, quote_table_name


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
    Ingest data into SQLite database.

    Args:
        iterable: An iterable of row dictionaries
        db_url: SQLite database file path
        table: Table name
        mode: Ingestion mode - "insert" or "upsert"
        upsert_key: Field name(s) for upsert matching
        batch: Batch size for bulk inserts
        create_table: Whether to auto-create table
        progress: Optional progress callback

    Returns:
        IngestionResult with statistics
    """
    start_time = time.time()
    counts = BatchCounts()
    rows_updated = 0
    errors: list[str] = []
    conn: sqlite3.Connection | None = None

    try:
        conn = sqlite3.connect(db_url)
        cursor = conn.cursor()

        iterator = iter(iterable)
        first_row = next(iterator, None)
        if first_row is None:
            return IngestionResult(elapsed_seconds=time.time() - start_time)

        if create_table:
            create_text_table(cursor.execute, conn.commit, table, first_row)

        run_batched_ingest(
            itertools.chain([first_row], iterator),
            batch=batch,
            progress=progress,
            counts=counts,
            insert_batch=lambda rows: _insert_batch(cursor, conn, table, rows, mode, upsert_key),
        )

        conn.commit()

    except Exception as e:
        errors.append(str(e))
    finally:
        if conn is not None:
            conn.close()

    return IngestionResult(
        rows_processed=counts.rows_processed,
        rows_inserted=counts.rows_inserted,
        rows_updated=rows_updated,
        errors=errors,
        elapsed_seconds=time.time() - start_time,
    )


def _insert_batch(
    cursor: sqlite3.Cursor,
    conn: sqlite3.Connection,
    table: str,
    rows: list[Row],
    mode: str,
    upsert_key: str | list[str] | None,
):
    """Insert a batch of rows into SQLite."""
    if not rows:
        return

    columns = list(rows[0].keys())
    quoted_table = quote_table_name(table)
    placeholders = ", ".join(["?" for _ in columns])
    columns_str = ", ".join(quote_columns(columns))

    if mode == "upsert" and upsert_key:
        # SQLite UPSERT (INSERT OR REPLACE)
        if isinstance(upsert_key, str):
            upsert_key = [upsert_key]
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        # Build INSERT OR REPLACE query
        query = f"INSERT OR REPLACE INTO {quoted_table} ({columns_str}) VALUES ({placeholders})"  # nosec B608
    else:
        # Simple INSERT
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        query = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({placeholders})"  # nosec B608

    values = [[row.get(col) for col in columns] for row in rows]
    cursor.executemany(query, values)
    conn.commit()
