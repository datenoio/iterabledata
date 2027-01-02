"""Shared helpers for SQL database ingest backends."""

from __future__ import annotations

import collections.abc
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..types import Row
from .identifiers import quote_columns, quote_table_name


@dataclass
class BatchCounts:
    """Rows read from the source and rows in the batches that were inserted, up to now."""

    rows_processed: int = 0
    rows_inserted: int = 0


def create_text_table(
    execute: Callable[[str], Any],
    commit: Callable[[], Any],
    table: str,
    first_row: Row,
    *,
    quote_char: str = '"',
) -> None:
    """Create a table with TEXT columns inferred from the first row's keys."""
    columns = quote_columns(list(first_row.keys()), quote_char=quote_char)
    columns_def = ", ".join(f"{col} TEXT" for col in columns)
    create_query = f"CREATE TABLE IF NOT EXISTS {quote_table_name(table, quote_char=quote_char)} ({columns_def})"
    execute(create_query)
    commit()


def run_batched_ingest(
    iterable: collections.abc.Iterable[Row],
    *,
    batch: int,
    insert_batch: Callable[[list[Row]], None],
    progress: Callable[[dict[str, Any]], None] | None = None,
    counts: BatchCounts | None = None,
) -> tuple[int, int]:
    """Insert rows in batches. Returns ``(rows_processed, rows_inserted)``.

    Pass ``counts`` to have the numbers also when a batch, the source or ``progress`` raises: it is updated
    as the rows go. ``insert_batch`` must commit, so that ``rows_inserted`` has only rows that are stored.
    """
    if counts is None:
        counts = BatchCounts()
    batch_rows: list[Row] = []

    for row in iterable:
        batch_rows.append(row)
        counts.rows_processed += 1

        if len(batch_rows) >= batch:
            insert_batch(batch_rows)
            counts.rows_inserted += len(batch_rows)
            batch_rows = []
            if progress:
                progress({"rows_processed": counts.rows_processed, "rows_inserted": counts.rows_inserted})

    if batch_rows:
        insert_batch(batch_rows)
        counts.rows_inserted += len(batch_rows)

    return counts.rows_processed, counts.rows_inserted
