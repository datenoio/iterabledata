"""
DuckDB database ingestor.
"""

from __future__ import annotations

import collections.abc
import itertools
import time
from collections.abc import Callable
from typing import Any

try:
    import duckdb
except ImportError:
    duckdb = None

from ..types import Row
from ._sql_base import BatchCounts, run_batched_ingest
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
    Ingest data into DuckDB database.

    Args:
        iterable: An iterable of row dictionaries
        db_url: DuckDB database file path (or ":memory:" for in-memory)
        table: Table name
        mode: Ingestion mode - "insert" or "upsert"
        upsert_key: Field name(s) for upsert matching
        batch: Batch size for bulk inserts
        create_table: Whether to auto-create table
        progress: Optional progress callback

    Returns:
        IngestionResult with statistics
    """
    if duckdb is None:
        raise ImportError("DuckDB is required for DuckDB ingestion. Install with: pip install duckdb")

    start_time = time.time()
    counts = BatchCounts()
    rows_updated = 0
    errors: list[str] = []
    conn: Any = None

    try:
        conn = duckdb.connect(db_url)

        # Get first row to determine schema
        iterator = iter(iterable)
        first_row = next(iterator, None)
        if first_row is None:
            return IngestionResult(elapsed_seconds=time.time() - start_time)

        # Create table if needed
        if create_table:
            columns = list(first_row.keys())

            # Infer types from first row
            def _duckdb_type_from_value(v):
                if isinstance(v, bool):
                    return "BOOLEAN"
                if isinstance(v, int):
                    return "BIGINT"
                if isinstance(v, float):
                    return "DOUBLE"
                return "VARCHAR"

            quoted_cols = quote_columns(columns)
            columns_def = ", ".join(
                [
                    f"{qcol} {_duckdb_type_from_value(first_row.get(col))}"
                    for col, qcol in zip(columns, quoted_cols, strict=True)
                ]
            )
            create_query = f"CREATE TABLE IF NOT EXISTS {quote_table_name(table)} ({columns_def})"
            conn.execute(create_query)

        run_batched_ingest(
            itertools.chain([first_row], iterator),
            batch=batch,
            progress=progress,
            counts=counts,
            insert_batch=lambda rows: _insert_batch(conn, table, rows, mode, upsert_key),
        )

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
    conn: Any,
    table: str,
    rows: list[Row],
    mode: str,
    upsert_key: str | list[str] | None,
):
    """Insert a batch of rows into DuckDB and commit it. After an error, closing the connection rolls it back."""
    if not rows:
        return

    columns = list(rows[0].keys())
    quoted_table = quote_table_name(table)
    columns_str = ", ".join(quote_columns(columns))
    placeholders = ", ".join(["?" for _ in columns])

    if mode == "upsert" and upsert_key:
        # DuckDB UPSERT (INSERT OR REPLACE)
        if isinstance(upsert_key, str):
            upsert_key = [upsert_key]
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        query = f"INSERT OR REPLACE INTO {quoted_table} ({columns_str}) VALUES ({placeholders})"  # nosec B608
    else:
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        query = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({placeholders})"  # nosec B608

    values = [[row.get(col) for col in columns] for row in rows]
    # executemany() runs one statement per row, and without a transaction each of them is committed
    conn.begin()
    conn.executemany(query, values)
    conn.commit()
