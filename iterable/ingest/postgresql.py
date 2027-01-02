"""
PostgreSQL database ingestor.
"""

from __future__ import annotations

import collections.abc
import itertools
import time
from collections.abc import Callable
from typing import Any

try:
    import psycopg
    from psycopg import sql
except ImportError:
    psycopg = None
    sql = None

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
    Ingest data into PostgreSQL database.

    Args:
        iterable: An iterable of row dictionaries
        db_url: PostgreSQL connection URL
        table: Table name
        mode: Ingestion mode - "insert" or "upsert"
        upsert_key: Field name(s) for upsert matching
        batch: Batch size for bulk inserts
        create_table: Whether to auto-create table
        progress: Optional progress callback

    Returns:
        IngestionResult with statistics
    """
    if psycopg is None:
        raise ImportError("psycopg is required for PostgreSQL ingestion. Install with: pip install 'psycopg[binary]'")

    start_time = time.time()
    counts = BatchCounts()
    rows_updated = 0
    errors: list[str] = []
    conn: Any = None

    try:
        conn = psycopg.connect(db_url)

        iterator = iter(iterable)
        first_row = next(iterator, None)
        if first_row is None:
            return IngestionResult(elapsed_seconds=time.time() - start_time)

        if create_table:
            create_text_table(conn.execute, conn.commit, table, first_row)

        run_batched_ingest(
            itertools.chain([first_row], iterator),
            batch=batch,
            progress=progress,
            counts=counts,
            insert_batch=lambda rows: _insert_batch(conn, table, rows, mode, upsert_key),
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
    conn: Any,
    table: str,
    rows: list[Row],
    mode: str,
    upsert_key: str | list[str] | None,
):
    """Insert a batch of rows into PostgreSQL."""
    if not rows:
        return

    columns = list(rows[0].keys())
    # psycopg reads "%" in a query with parameters as the start of a placeholder, so names need "%%".
    quoted_table = quote_table_name(table).replace("%", "%%")
    quoted_columns = [qcol.replace("%", "%%") for qcol in quote_columns(columns)]
    columns_str = ", ".join(quoted_columns)
    placeholders = ", ".join(["%s" for _ in columns])

    if mode == "upsert" and upsert_key:
        # PostgreSQL UPSERT (ON CONFLICT)
        if isinstance(upsert_key, str):
            upsert_key = [upsert_key]
        update_clause = ", ".join(
            [
                f"{qcol} = EXCLUDED.{qcol}"
                for col, qcol in zip(columns, quoted_columns, strict=True)
                if col not in upsert_key
            ]
        )
        # A row with only key columns has nothing to update, and an empty SET is a syntax error.
        # Identifiers in update_clause are quoted via quote_columns().
        conflict_action = f"DO UPDATE SET {update_clause}" if update_clause else "DO NOTHING"  # nosec B608
        conflict_clause = ", ".join(quote_columns(list(upsert_key))).replace("%", "%%")
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        query = f"""INSERT INTO {quoted_table} ({columns_str}) 
                    VALUES ({placeholders})
                    ON CONFLICT ({conflict_clause}) 
                    {conflict_action}"""  # nosec B608
    else:
        # Identifiers quoted via quote_table_name()/quote_columns(); row values are bound parameters.
        query = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({placeholders})"  # nosec B608

    values = [[row.get(col) for col in columns] for row in rows]
    # psycopg 3 has executemany() on cursors only, unlike execute(), which connections have too.
    with conn.cursor() as cursor:
        cursor.executemany(query, values)
    conn.commit()
