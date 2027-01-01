"""Column handling for writers whose output columns are fixed by the first records.

``pyarrow.Table.from_pylist`` takes the columns from the first record. With a schema it drops the
fields and struct members that the schema does not have and truncates 2.5 to 2 in an integer
column. None of this raises an error. These helpers take the columns from every record of a batch
and raise for a value that does not fit; the writer's ``extra_fields="ignore"`` allows new fields.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from itertools import chain
from typing import Any

from ..exceptions import WriteError
from ..types import Row


def union_keys(records: list[Row]) -> list[str]:
    """Return the field names of all records in first-seen order."""
    if not records:
        return []
    if len(set().union(*records)) == len(records[0]):
        return list(records[0])
    return list(dict.fromkeys(chain.from_iterable(records)))


def unknown_fields_error(fields: Iterable[str], filename: str | None = None) -> WriteError:
    """Build the error for fields that are not among the columns of the output."""
    return WriteError(
        f"Fields not in the output columns: {', '.join(sorted(map(str, fields)))}. "
        "The columns are fixed by the first batch of records or by an explicit schema; write more records in "
        "the first batch (convert(): increase scan_limit or batch_size) or pass extra_fields='ignore'.",
        filename=filename,
        error_code="UNKNOWN_OUTPUT_FIELDS",
    )


def check_known_fields(
    records: list[Row], known: Iterable[str], extra_fields: str = "raise", filename: str | None = None
) -> None:
    """Raise ``WriteError`` when a record has a field outside ``known``, unless it may be ignored."""
    if extra_fields == "ignore":
        return
    unknown = set().union(*records).difference(known)
    if unknown:
        raise unknown_fields_error(unknown, filename)


def has_nested_types(schema: Any) -> bool:
    """Return whether an Arrow schema has list, struct or map columns."""
    import pyarrow

    return any(pyarrow.types.is_nested(field.type) for field in schema)


def _misfits(value: Any, data_type: Any, path: str, unknown: set[str], fractions: dict[str, float]) -> None:
    """Collect what ``from_pylist(schema=...)`` would lose: struct members and fractions in integer columns."""
    import pyarrow

    if isinstance(value, float):
        if pyarrow.types.is_integer(data_type) and not value.is_integer():
            fractions.setdefault(path, value)
    elif isinstance(value, Mapping) and pyarrow.types.is_struct(data_type):
        for key, member in value.items():
            index = data_type.get_field_index(key)
            if index < 0:
                unknown.add(f"{path}.{key}")
            else:
                _misfits(member, data_type.field(index).type, f"{path}.{key}", unknown, fractions)
    elif isinstance(value, (list, tuple)) and (
        pyarrow.types.is_list(data_type) or pyarrow.types.is_large_list(data_type)
    ):
        for item in value:
            _misfits(item, data_type.value_type, path, unknown, fractions)


def records_to_table(
    records: list[Row], schema: Any = None, extra_fields: str = "raise", filename: str | None = None
) -> Any:
    """Convert records to a ``pyarrow.Table`` without losing values.

    Without ``schema`` the columns are the union of the fields of all records. With ``schema``,
    missing fields become nulls and unknown ones raise ``WriteError`` (``extra_fields="ignore"``
    drops them), as does a number with a fraction in an integer column, which ``pyarrow`` would
    truncate.
    """
    import pyarrow

    columns = union_keys(records) if schema is None else schema.names
    if schema is not None:
        check_known_fields(records, columns, extra_fields, filename)
    rows = records
    if records and list(records[0]) != list(columns):
        rows = [{name: records[0].get(name) for name in columns}, *records[1:]]
    if schema is None:
        return pyarrow.Table.from_pylist(rows)

    # An inferred schema equal to the known one proves that every value fits, and the inferred
    # table is then the result. Only other batches need the check by value.
    try:
        table = pyarrow.Table.from_pylist(rows)
    except (pyarrow.ArrowException, TypeError, ValueError):
        table = None
    if table is not None and table.schema.equals(schema):
        return table

    unknown: set[str] = set()
    fractions: dict[str, float] = {}
    for index, field in enumerate(schema):
        inferred = None if table is None else table.schema.field(index).type
        if inferred == field.type or (inferred is not None and pyarrow.types.is_null(inferred)):
            continue
        for record in records:
            _misfits(record.get(field.name), field.type, field.name, unknown, fractions)
    if unknown and extra_fields != "ignore":
        raise unknown_fields_error(unknown, filename)
    for path, value in fractions.items():
        raise WriteError(
            f"Field {path!r} has the value {value!r}, but its column holds integers. The column types are fixed by "
            "the first batch of records; write more records in the first batch (convert(): increase scan_limit or "
            "batch_size).",
            filename=filename,
            error_code="VALUE_DOES_NOT_FIT",
        )
    return pyarrow.Table.from_pylist(records, schema=schema)
