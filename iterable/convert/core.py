import glob
import json
import logging
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Any

try:
    from tqdm import tqdm

    TQDM_AVAILABLE = True
except ImportError:
    TQDM_AVAILABLE = False

from ..base import BaseFileIterable
from ..exceptions import WriteError
from ..helpers.detect import _split_extension, is_flat, open_iterable
from ..helpers.format_registry import get_descriptor
from ..helpers.jsonvalues import encode_default
from ..helpers.open_iterable import CLOUD_STORAGE_SCHEMES, _is_cloud_storage_uri
from ..helpers.utils import make_flat
from ..types import BulkConversionResult, CodecArgs, ConversionResult, FileConversionResult, IterableArgs
from .batch import BatchSelection, arrow_batch_supported, native_batch_supported, select_rows

DEFAULT_BATCH_SIZE = 50000
DEFAULT_HEADERS_DETECT_LIMIT = 1000
DEFAULT_PROGRESS_INTERVAL = 1000  # Call progress callback every N rows
EXTRA_FIELDS_POLICIES = ("raise", "ignore")
WRITE_ERROR_POLICIES = ("raise", "skip")
DATABASE_FILE_EXTENSIONS = (".db", ".sqlite", ".ddb", ".duckdb")
# Formats whose directory is one table, so that overwriting the table replaces the whole directory.
# A Zarr store or a Paimon warehouse can hold other arrays or tables, which would be lost.
SINGLE_TABLE_DIRECTORY_FORMATS = ("delta", "lance")


def _is_directory(path: str) -> bool:
    """Whether ``path`` is a directory itself, not a symbolic link to one."""
    return os.path.isdir(path) and not os.path.islink(path)


def _replace_directory(target_dir: str, temp_dir: str) -> None:
    """
    Put ``temp_dir`` in the place of the existing directory ``target_dir``.

    A directory with content cannot be replaced in one step: the old one is moved aside, and moved
    back when the new one cannot take its place. It is deleted only after the new one is in place.

    Raises:
        OSError: If a rename fails; the old directory is then at ``target_dir`` or, when it could
            not be moved back, at the path given in the message
    """
    name = os.path.basename(target_dir)
    holder = mkdtemp(prefix=f"{name}.old.", dir=os.path.dirname(target_dir) or ".")
    old_dir = os.path.join(holder, name)
    try:
        os.rename(target_dir, old_dir)
    except BaseException:
        os.rmdir(holder)
        raise
    try:
        os.rename(temp_dir, target_dir)
    except BaseException as e:
        try:
            os.rename(old_dir, target_dir)
        except OSError as restore_error:
            raise OSError(f"{e}; the previous content is in '{old_dir}' ({restore_error})") from e
        os.rmdir(holder)
        raise
    try:
        shutil.rmtree(holder)
    except OSError as e:
        logging.warning(f"Replaced '{target_dir}' but failed to remove its previous content in '{holder}': {e}")


def _atomic_write(target_file: str, temp_file: str, replace_directory: bool = False) -> None:
    """
    Atomically rename temporary file to target file using os.replace().

    Args:
        target_file: Path to the final destination file
        temp_file: Path to the temporary file (or directory, for formats that write one) to rename
        replace_directory: Replace an existing directory that has content; without it the rename
            fails and the directory stays as it is

    Raises:
        OSError: If rename fails (e.g., cross-filesystem rename, permission error)
    """
    try:
        if (
            _is_directory(temp_file)
            and os.path.isdir(target_file)
            and (replace_directory or not os.listdir(target_file))
        ):
            _replace_directory(target_file, temp_file)
        else:
            os.replace(temp_file, target_file)
    except OSError as e:
        # Clean up temp file on failure
        try:
            if os.path.exists(temp_file):
                os.remove(temp_file)
        except Exception:
            pass  # Ignore cleanup errors
        raise OSError(
            f"Failed to atomically rename temporary file to '{target_file}': {e}. "
            "Atomic writes only work on the same filesystem. "
            "If source and destination are on different filesystems, use atomic=False."
        ) from e


def _output_format(tofile: str, toiterableargs: IterableArgs) -> str:
    """Format id of the output: the explicit ``format`` or the last extension."""
    return str(toiterableargs.get("format") or tofile.rsplit(".", 1)[-1]).lower()


def _writes_directory(tofile: str, toiterableargs: IterableArgs) -> bool:
    """Whether the output format is stored as a directory (Delta, Lance, Zarr, Paimon)."""
    descriptor = get_descriptor(_output_format(tofile, toiterableargs))
    return descriptor is not None and "directory" in descriptor.source_constraints


def _overwrites_directory(tofile: str, toiterableargs: IterableArgs) -> bool:
    """Whether the caller asked to replace the table that an output directory holds."""
    return (
        _output_format(tofile, toiterableargs) in SINGLE_TABLE_DIRECTORY_FORMATS
        and str(toiterableargs.get("write_mode")).lower() == "overwrite"
    )


def _check_directory_target(tofile: str, toiterableargs: IterableArgs) -> None:
    """Refuse an existing output directory that an atomic conversion must not replace.

    The temporary output holds only the new rows, so putting it in place would drop the rows that
    the writer was going to append to.
    """
    if not _writes_directory(tofile, toiterableargs) or _overwrites_directory(tofile, toiterableargs):
        return
    if not os.path.isdir(tofile) or not os.listdir(tofile):
        return
    hint = "use atomic=False to write into it"
    if _output_format(tofile, toiterableargs) in SINGLE_TABLE_DIRECTORY_FORMATS:
        hint = (
            "pass {'write_mode': 'overwrite'} in toiterableargs (convert) or iterableargs (open_iterable) "
            f"to replace it, or {hint}"
        )
    raise FileExistsError(f"Output directory '{tofile}' already exists and atomic=True cannot add to it; {hint}.")


def _prepare_atomic_target(
    tofile: str, atomic: bool, toiterableargs: IterableArgs | None = None
) -> tuple[str, TemporaryDirectory | None]:
    """Return the write target and its private staging directory when atomic.

    Raises:
        ValueError: If atomic and ``tofile`` is a URL
        FileExistsError: If the target is a directory that must not be replaced
    """
    if not atomic:
        return tofile, None
    _reject_atomic_url(tofile, "Use atomic=False, or write to a local file and upload it.")
    _check_directory_target(tofile, toiterableargs or {})
    staging = TemporaryDirectory(prefix=".iterabledata-", dir=os.path.dirname(tofile) or ".")
    return os.path.join(staging.name, os.path.basename(tofile)), staging


def _is_same_file(fromfile: str, tofile: str) -> bool:
    """Whether both names lead to one existing file or directory (URLs are compared as text)."""
    if "://" in str(fromfile) or "://" in str(tofile):
        return str(fromfile) == str(tofile)
    try:
        return os.path.samefile(fromfile, tofile)
    except OSError:  # One of them does not exist
        return False


def _check_not_source(fromfile: str, tofile: str, atomic: bool, toiterableargs: IterableArgs) -> None:
    """Refuse to open the source for writing, which would truncate it before it is read.

    An atomic conversion writes another file first. A database file keeps its tables, so a
    conversion into another, named table is safe too.
    """
    if atomic or not _is_same_file(fromfile, tofile):
        return
    if toiterableargs.get("table") and str(tofile).lower().endswith(DATABASE_FILE_EXTENSIONS):
        return
    # An atomic write is refused for a URL, so it is no way out there.
    hint = "" if _is_url(tofile) else " or pass atomic=True to replace the file after the conversion"
    raise ValueError(
        f"Source and destination are the same file: '{tofile}'. Writing would destroy the source before it is "
        f"read; choose another destination{hint}."
    )


def _close_quietly(it: Any, err_msg: str, errors: list[Exception]) -> None:
    """Close an iterable, logging and recording (not raising) any failure."""
    if it is None:
        return
    try:
        it.close()
    except Exception as e:
        logging.warning(f"{err_msg}: {e}")
        if e not in errors:
            errors.append(e)


def _close_output(it: Any) -> None:
    """Close the destination; a failure means that the output is incomplete, so it is raised."""
    try:
        if isinstance(it, BaseFileIterable):
            it._close_for_atomic_write()
        else:
            it.close()
    except WriteError:
        raise
    except Exception as e:
        raise WriteError(
            f"Failed to finish the output: {e}",
            filename=getattr(it, "filename", None),
            error_code="OUTPUT_CLOSE_FAILED",
        ) from e


def _check_staged_output(temp_file: str) -> None:
    """Raise when the writer stored something next to the staged output.

    Only ``temp_file`` is moved to the destination; the rest is deleted with the staging directory.
    DuckLake, for example, keeps the data of a catalog in a second directory.
    """
    others = sorted(set(os.listdir(os.path.dirname(temp_file))) - {os.path.basename(temp_file)})
    if others:
        raise WriteError(
            f"atomic=True cannot move an output that also consists of {', '.join(map(repr, others))}; use atomic=False",
            error_code="ATOMIC_NOT_SUPPORTED",
        )


@dataclass
class _ConvertMetrics:
    """Mutable metrics shared across the conversion stages."""

    start_time: float
    rows_read: int = 0
    rows_written: int = 0
    bytes_read: int | None = None
    bytes_written: int | None = None
    estimated_total: int | None = None
    totals_evaluated: bool = False
    rows_skipped: int = 0
    errors: list[Exception] = field(default_factory=list)


def _progress_estimates(
    metrics: _ConvertMetrics, estimated_total: int | None, elapsed: float
) -> tuple[float | None, float | None]:
    """Compute percent complete and ETA from current metrics, when possible."""
    percent_complete = None
    estimated_time_remaining = None
    if estimated_total is not None and estimated_total > 0:
        percent_complete = (metrics.rows_read / estimated_total) * 100.0
        if elapsed > 0 and metrics.rows_read > 0:
            rate = metrics.rows_read / elapsed
            remaining_rows = estimated_total - metrics.rows_read
            estimated_time_remaining = remaining_rows / rate if rate > 0 else None
    return percent_complete, estimated_time_remaining


def _report_progress(
    progress: Callable[[dict[str, Any]], None] | None,
    metrics: _ConvertMetrics,
    it_in: Any,
    use_totals: bool,
) -> None:
    """Invoke the user progress callback with current metrics, if provided."""
    if progress is None:
        return
    elapsed = time.time() - metrics.start_time
    estimated_total = _estimate_total(metrics, it_in, use_totals)

    percent_complete, estimated_time_remaining = _progress_estimates(metrics, estimated_total, elapsed)

    try:
        progress(
            {
                "rows_read": metrics.rows_read,
                "rows_written": metrics.rows_written,
                "elapsed": elapsed,
                "estimated_total": estimated_total,
                "bytes_read": metrics.bytes_read,
                "bytes_written": metrics.bytes_written,
                "percent_complete": percent_complete,
                "estimated_time_remaining": estimated_time_remaining,
            }
        )
    except Exception as e:
        logging.warning(f"Error in progress callback: {e}")


def _safe_reset(it_in: Any) -> None:
    """Reset an iterable, tolerating sources (e.g. databases) that cannot."""
    try:
        it_in.reset()
    except NotImplementedError:
        pass


def _flatten_nested(row: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested objects into dotted keys for flat outputs.

    Non-empty dicts become ``parent.child`` columns; lists, tuples and empty dicts are
    written as JSON text so no value is dropped.
    """
    out: dict[str, Any] = {}
    for key, value in row.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            out.update(_flatten_nested(value, name + "."))
        elif isinstance(value, (dict, list, tuple)):
            out[name] = json.dumps(value, ensure_ascii=False, default=encode_default)
        else:
            out[name] = value
    return out


def _flat_row_function(is_flatten: bool) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Row transform shared by the schema scan and the write loop for flat outputs."""
    return make_flat if is_flatten else _flatten_nested


def _scan_schema_keys(it_in: Any, scan_limit: int | None, is_flatten: bool, silent: bool) -> set[str]:
    """Scan up to ``scan_limit`` rows to collect the flat output key set."""
    keys: set[str] = set()
    flatten = _flat_row_function(is_flatten)
    n = 0
    it = tqdm(it_in, total=scan_limit, desc="Schema analysis") if not silent else it_in
    for item in it:
        if scan_limit is not None and n >= scan_limit:
            break
        n += 1
        keys.update(flatten(item).keys())
    return keys


def _build_output_args(is_flat_output: bool, keys: list[str], toiterableargs: IterableArgs) -> dict[str, Any]:
    """Merge auto-detected schema keys with the supplied output args."""
    if is_flat_output:
        return {"keys": keys, **toiterableargs}
    return dict(toiterableargs)


def _use_standard_column_order(it_out: Any, keys: list[str]) -> None:
    """Give a format without a header its own column order instead of the scanned keys sorted by name."""
    standard_keys = getattr(it_out, "standard_keys", None)
    if standard_keys and keys and set(keys) <= set(standard_keys):
        it_out.keys = list(standard_keys)


def _estimate_total(metrics: _ConvertMetrics, it_in: Any, use_totals: bool) -> int | None:
    """Evaluate a source total at most once for a conversion."""
    if metrics.totals_evaluated:
        return metrics.estimated_total
    metrics.totals_evaluated = True
    if not use_totals or it_in is None:
        return None
    try:
        if it_in.has_totals():
            metrics.estimated_total = it_in.totals()
    except (OSError, TypeError, ValueError, AttributeError) as exc:
        # Totals are an optional progress aid. A codec or non-seekable stream
        # must not make conversion fail just because it cannot count rows.
        logging.debug("Unable to estimate input totals: %s", exc)
    return metrics.estimated_total


def _wrap_progress_iter(
    it_in: Any, use_totals: bool, should_show_progress: bool, metrics: _ConvertMetrics | None = None
) -> Iterable[Any]:
    """Wrap the source iterable with a tqdm bar when totals/progress apply."""
    totals = _estimate_total(metrics, it_in, use_totals) if metrics is not None else None
    if totals is not None:
        if totals is not None and totals > 0:
            logging.debug(f"Total rows: {totals}")
            _safe_reset(it_in)
            return tqdm(it_in, total=totals, desc="Converting") if should_show_progress else it_in
        _safe_reset(it_in)
    return tqdm(it_in, desc="Converting") if should_show_progress else it_in


def _flush_batch(it_out: Any, batch: list[Any], metrics: _ConvertMetrics, first_row: int, on_write_error: str) -> None:
    """Write one batch; raise ``WriteError`` on failure unless ``on_write_error="skip"``."""
    try:
        it_out.write_bulk(batch)
        if on_write_error == "skip" and callable(getattr(it_out, "flush", None)):
            # A buffered batch would fail later, when it can no longer be told apart and skipped.
            it_out.flush()
        metrics.rows_written += len(batch)
    except Exception as e:
        last_row = first_row + len(batch) - 1
        error = WriteError(
            f"Failed to write rows {first_row}-{last_row}: {e}",
            filename=getattr(it_out, "filename", None),
            error_code="BATCH_WRITE_FAILED",
        )
        error.__cause__ = e
        if on_write_error != "skip":
            raise error from e
        metrics.errors.append(error)
        metrics.rows_skipped += len(batch)
        logging.error(str(error))


def _unknown_fields_error(row: dict[str, Any], key_set: frozenset[str], row_number: int) -> WriteError:
    """Build the error for a flat-output row with fields missing from the header."""
    extra = sorted(str(k) for k in row.keys() - key_set)
    return WriteError(
        f"Row {row_number} has fields not in the output header: {', '.join(extra)}. "
        "They were not among the first scan_limit rows; increase scan_limit or pass extra_fields='ignore'.",
        error_code="UNKNOWN_OUTPUT_FIELDS",
    )


@dataclass(frozen=True)
class _RowPolicy:
    """How rows are shaped and checked before they reach the writer."""

    is_flat_output: bool
    is_flatten: bool
    flatten_nested: bool
    extra_fields: str = "raise"
    on_write_error: str = "raise"


def _shape_row(row: dict[str, Any], keys: list[str], key_set: frozenset[str], policy: _RowPolicy, n: int) -> Any:
    """Apply flattening and the header check for flat outputs."""
    if policy.is_flatten:
        for k in keys:
            if k not in row:
                row[k] = None
        row = make_flat(row)
    elif policy.flatten_nested:
        row = _flatten_nested(row)
    if policy.is_flat_output and keys and not key_set.issuperset(row):
        if policy.extra_fields == "ignore":
            return {k: row[k] for k in keys if k in row}
        raise _unknown_fields_error(row, key_set, n)
    return row


def _set_first_batch_size(it_out: Any, batch_size: int, scan_limit: int | None, on_write_error: str) -> int:
    """Number of rows in the first batch for ``it_out``, which is told if later batches are shorter.

    Writers that take their columns from the first batch get at least the rows of the schema scan.
    With ``on_write_error="skip"`` a batch is what one bad value costs, so it stays as asked.
    """
    if on_write_error == "skip" or not getattr(it_out, "infers_columns_from_first_batch", False):
        return batch_size
    if scan_limit is None or scan_limit <= batch_size:
        return batch_size
    it_out.usual_batch_size = batch_size
    return scan_limit or 0


def _run_write_loop(
    it: Iterable[Any],
    it_out: Any,
    keys: list[str],
    *,
    policy: _RowPolicy,
    batch_size: int,
    first_batch_size: int,
    progress_interval: int,
    metrics: _ConvertMetrics,
    it_in: Any,
    use_totals: bool,
    progress: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Read rows in batches and write them to the destination iterable."""
    batch: list[Any] = []
    key_set = frozenset(keys)
    shape = policy.is_flat_output or policy.is_flatten
    limit = first_batch_size
    n = 0
    for row in it:
        n += 1
        metrics.rows_read = n
        batch.append(_shape_row(row, keys, key_set, policy, n) if shape else row)

        if len(batch) >= limit:
            _flush_batch(it_out, batch, metrics, n - len(batch) + 1, policy.on_write_error)
            batch = []
            limit = batch_size

        if n % progress_interval == 0:
            _report_progress(progress, metrics, it_in, use_totals)

    if batch:
        _flush_batch(it_out, batch, metrics, n - len(batch) + 1, policy.on_write_error)

    metrics.rows_read = n


def _run_native_batch_loop(
    it_in: Any,
    it_out: Any,
    selection: BatchSelection,
    metrics: _ConvertMetrics,
    progress: Callable[[dict[str, Any]], None] | None,
    use_totals: bool,
    progress_interval: int,
) -> None:
    """Transfer backend batches without materializing row transforms.

    Endpoints that both speak Arrow exchange ``pyarrow.RecordBatch`` objects; others exchange
    lists of rows.
    """
    count: Callable[[Any], int]
    if arrow_batch_supported(it_in, it_out):
        batches = it_in.read_arrow_batches(selection)
        write, count = it_out.write_arrow_batch, _arrow_rows
    else:
        batches = it_in.read_batches(selection)
        write, count = it_out.write_batch, len
    for batch in batches:
        rows = count(batch)
        if not rows:
            continue
        write(batch)
        metrics.rows_read += rows
        metrics.rows_written += rows
        if metrics.rows_read % progress_interval < rows:
            _report_progress(progress, metrics, it_in, use_totals)


def _arrow_rows(batch: Any) -> int:
    return int(batch.num_rows)


def _is_flat_source(it_in: Any) -> bool:
    """Whether the source format only yields flat records."""
    try:
        return bool(it_in.is_flatonly())
    except Exception:
        return False


def _is_url(path: str) -> bool:
    """Whether ``path`` is a URL (``s3://bucket/key``); a Windows path such as ``C://dir`` is not."""
    scheme, separator, _ = str(path).partition("://")
    return bool(separator) and len(scheme) > 1 and "/" not in scheme and "\\" not in scheme


def _reject_atomic_url(destination: str, alternative: str) -> None:
    """Refuse a URL as the destination of an atomic write.

    The temporary output cannot be renamed there, so the data would stay under the temporary name.
    Writing straight to the URL is not atomic either: a cloud stream publishes what was written so
    far when it is closed, also after a failure, and not every fsspec backend can discard an upload.

    Args:
        destination: Path or URL to write to
        alternative: What the caller can do instead, added to the error message

    Raises:
        ValueError: If ``destination`` is a URL
    """
    if _is_url(destination):
        raise ValueError(
            f"atomic=True needs a local destination, got the URL '{destination}': "
            f"a temporary output cannot be renamed there. {alternative}"
        )


def _validate_convert_args(scan_limit: int | None, batch_size: int) -> None:
    """Validate user-facing convert() numeric arguments."""
    if scan_limit is not None and scan_limit < 0:
        raise ValueError(f"scan_limit must be non-negative, got {scan_limit}")
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")


def _resolve_schema_keys(
    it_in: Any,
    reopen_source: Callable[[], Any],
    scan_limit: int | None,
    is_flatten: bool,
    silent: bool,
) -> tuple[Any, list[str]]:
    """Scan the source for flat output keys, resetting or reopening it after.

    Returns the (possibly reopened) source iterable and the sorted key list.
    """
    if not silent:
        logging.debug("Extracting schema")
    key_set = _scan_schema_keys(it_in, scan_limit, is_flatten, silent)
    try:
        it_in.reset()
    except NotImplementedError:
        # Database sources cannot reset; the schema scan consumed the
        # iterator, so recreate it for the real conversion pass.
        if not silent:
            logging.debug("Database source doesn't support reset - recreating iterator")
        it_in.close()
        it_in = reopen_source()
    return it_in, sorted(key_set)


def _resolve_output_keys(
    it_in: Any,
    reopen_source: Callable[[], Any],
    is_flat_output: bool,
    native_requested: bool,
    batch_selection: BatchSelection,
    scan_limit: int,
    is_flatten: bool,
    silent: bool,
) -> tuple[Any, list[str]]:
    """Resolve the flat-output schema keys, reopening the source if the scan consumed it."""
    keys: list[str] = []
    if is_flat_output and not native_requested:
        it_in, keys = _resolve_schema_keys(it_in, reopen_source, scan_limit, is_flatten, silent)
    elif is_flat_output and batch_selection.columns is not None:
        # Projection defines the flat output schema; no row scan needed.
        keys = list(batch_selection.columns)
    elif is_flat_output:
        # Flat destinations cannot use the native path, so the row
        # fallback always runs: resolve output keys up front.
        it_in, keys = _resolve_schema_keys(it_in, reopen_source, scan_limit, is_flatten, silent)
    return it_in, keys


def _check_native_eligibility(
    it_in: Any,
    it_out: Any,
    native_requested: bool,
    is_flatten: bool,
    strict_native: bool,
) -> bool:
    """Decide whether the native batch path applies; enforce strict_native failures."""
    native_eligible = (
        native_requested
        and not is_flatten
        and not getattr(it_in, "_validation_hooks", None)
        and not getattr(it_out, "_validation_hooks", None)
        and native_batch_supported(it_in, it_out)
    )
    if native_requested and not native_eligible:
        message = "Native batch conversion is unsupported for the selected endpoints or row transforms"
        if strict_native:
            raise ValueError(message)
        logging.debug("%s; using row/bulk fallback", message)
    return native_eligible


def _run_row_conversion(
    it_in: Any,
    it_out: Any,
    keys: list[str],
    batch_selection: BatchSelection,
    selection: BatchSelection | dict[str, Any] | None,
    metrics: _ConvertMetrics,
    progress: Callable[[dict[str, Any]], None] | None,
    use_totals: bool,
    progress_interval: int,
    should_show_progress: bool,
    policy: _RowPolicy,
    batch_size: int,
    first_batch_size: int,
) -> None:
    """Run the row/bulk write loop, applying a row-wise selection when requested."""
    it = _wrap_progress_iter(it_in, use_totals, should_show_progress, metrics)
    if selection is not None:
        # Documented fallback: apply the selection row-wise so
        # results match the pushed-down path.
        it = select_rows(it, batch_selection)
    _run_write_loop(
        it,
        it_out,
        keys,
        policy=policy,
        batch_size=batch_size,
        first_batch_size=first_batch_size,
        progress_interval=progress_interval,
        metrics=metrics,
        it_in=it_in,
        use_totals=use_totals,
        progress=progress,
    )


def _run_native_with_row_fallback(
    it_in: Any,
    it_out: Any,
    keys: list[str],
    batch_selection: BatchSelection,
    selection: BatchSelection | dict[str, Any] | None,
    metrics: _ConvertMetrics,
    progress: Callable[[dict[str, Any]], None] | None,
    use_totals: bool,
    progress_interval: int,
    should_show_progress: bool,
    policy: _RowPolicy,
    batch_size: int,
    first_batch_size: int,
    strict_native: bool,
) -> None:
    """Run the native batch loop, falling back to the row path when unsupported."""
    try:
        _run_native_batch_loop(
            it_in,
            it_out,
            batch_selection,
            metrics,
            progress,
            use_totals,
            progress_interval,
        )
    except NotImplementedError:
        if strict_native:
            raise
        logging.debug("Native selection was not supported; restarting with row/bulk fallback")
        _safe_reset(it_in)
        metrics.rows_read = metrics.rows_written = 0
        _run_row_conversion(
            it_in,
            it_out,
            keys,
            batch_selection,
            selection,
            metrics,
            progress,
            use_totals,
            progress_interval,
            should_show_progress,
            policy,
            batch_size,
            first_batch_size,
        )


def _finalize_atomic_write(
    tofile: str, temp_file: str | None, metrics: _ConvertMetrics, replace_directory: bool = False
) -> None:
    """Atomically move the temp file into place (no-op when not atomic)."""
    if temp_file is None:
        return
    _check_staged_output(temp_file)
    if not os.path.exists(temp_file):
        return
    try:
        _atomic_write(tofile, temp_file, replace_directory)
    except Exception as e:
        metrics.errors.append(e)
        logging.error(f"Failed to atomically rename temporary file: {e}")
        raise


def _cleanup_atomic_target(staging: TemporaryDirectory | None) -> None:
    """Remove the private staging directory, tolerating cleanup failures."""
    if staging is None:
        return
    try:
        staging.cleanup()
    except Exception as cleanup_error:
        logging.warning(f"Failed to clean up staging directory '{staging.name}': {cleanup_error}")


def convert(
    fromfile: str,
    tofile: str,
    iterableargs: IterableArgs | None = None,
    toiterableargs: IterableArgs | None = None,
    scan_limit: int = DEFAULT_HEADERS_DETECT_LIMIT,
    batch_size: int = DEFAULT_BATCH_SIZE,
    silent: bool = True,
    is_flatten: bool = False,
    use_totals: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    progress_interval: int = DEFAULT_PROGRESS_INTERVAL,
    show_progress: bool = False,
    atomic: bool = False,
    use_native_batch: bool = False,
    selection: BatchSelection | dict[str, Any] | None = None,
    strict_native: bool = False,
    extra_fields: str = "raise",
    on_write_error: str = "raise",
    codecargs: CodecArgs | None = None,
    tocodecargs: CodecArgs | None = None,
) -> ConversionResult:
    """
    Convert data between different file formats or from database sources to files.

    Args:
        fromfile: Path to the source file, or database connection string/URL
        tofile: Path to the destination file
        iterableargs: Format-specific arguments for reading the source file
                     (e.g., {'delimiter': ';', 'encoding': 'utf-8'}).
                     For database sources, include 'engine' (e.g., 'postgres', 'mongo')
                     and database-specific parameters (e.g., 'query', 'database', 'collection').
        toiterableargs: Format-specific arguments for writing the destination file
                       (e.g., {'delimiter': '|', 'quotechar': "'", 'page': 0})
        scan_limit: Number of records to scan for schema detection (for flat formats). Columnar
                    outputs (Parquet, Arrow, ORC, ...) take their columns from the first batch,
                    which has at least this many records.
        batch_size: Number of records to process in each batch
        silent: If False, shows progress bars during conversion
        is_flatten: If True, flattens nested structures with ``make_flat`` (nested values become
                   their string form). Without it, flat outputs get dotted columns for nested
                   objects and JSON text for lists.
        use_totals: If True, uses total count for progress tracking (if available)
        progress: Optional callback function that receives progress stats dictionary
                 with keys: rows_read, rows_written, elapsed, estimated_total,
                 bytes_read, bytes_written, percent_complete, estimated_time_remaining
        progress_interval: Number of rows between progress callback invocations.
                          Default: 1000. Set to smaller value for more frequent updates,
                          or larger value to reduce callback overhead.
        show_progress: If True, displays a progress bar using tqdm (if available).
                      Ignored if silent=True.
        atomic: If True, write to a temporary file and atomically rename to destination
                upon successful completion. This ensures output files are never left in
                a partially written state. The destination must be a local path; a URL
                raises ``ValueError`` before anything is written. For formats stored as a directory, an
                existing destination is replaced only for Delta and Lance with
                ``toiterableargs={'write_mode': 'overwrite'}``. Default: False.
        use_native_batch: Request a native columnar batch transfer when both endpoints
                          advertise the protocol; otherwise the row/bulk path is used.
        selection: Optional columns, row range, slice, or backend predicate request.
        strict_native: Raise when the requested native path or selection is unsupported.
        extra_fields: What to do with a field that was not seen in the first ``scan_limit`` rows
                      (flat outputs) or in the first batch (columnar outputs): ``"raise"``
                      (default) raises ``WriteError``, ``"ignore"`` drops the field and writes
                      the row.
        on_write_error: ``"raise"`` (default) raises ``WriteError`` when a batch cannot be
                        written; ``"skip"`` records the error, counts the batch in
                        ``rows_skipped`` and continues.
        codecargs: Codec options for reading the source (passed to ``open_iterable(codecargs=...)``).
        tocodecargs: Codec options for writing the destination, e.g. ``{"compression_level": 1}``
                     or ``{"profile": "fast"}``.

    Returns:
        ConversionResult: Object containing conversion metrics (rows_in, rows_out,
                         elapsed_seconds, bytes_read, bytes_written, errors)

    Raises:
        FileNotFoundError: If source file doesn't exist
        ValueError: If scan_limit, batch_size, extra_fields or on_write_error are invalid, or
                    the destination is the source file (unless atomic=True) or, with atomic=True, a URL
        WriteError: If a batch cannot be written (unless on_write_error="skip"), a row has fields
                    outside the output columns (unless extra_fields="ignore") or the output
                    cannot be finished, which includes the upload to a cloud URL
        FileExistsError: If atomic=True and the destination is a directory that must not be replaced
        OSError: If atomic write fails (e.g., cross-filesystem rename)
        Exception: Various exceptions from file I/O operations

    Examples:
        # Convert CSV with custom output delimiter
        convert('input.csv', 'output.csv',
                toiterableargs={'delimiter': '|', 'quotechar': "'"})

        # Convert with progress callback
        def cb(stats):
            print(f"Progress: {stats['rows_read']} rows read")

        result = convert('input.jsonl', 'output.parquet', progress=cb)

        # Convert with progress bar
        result = convert('input.csv', 'output.parquet', show_progress=True)
        print(f"Converted {result.rows_out} rows in {result.elapsed_seconds:.2f}s")

        # Convert with atomic writes for production safety
        result = convert('input.csv', 'output.parquet', atomic=True)

        # Fast gzip output
        result = convert('input.csv', 'output.jsonl.gz', tocodecargs={'compression_level': 1})

        # Convert from PostgreSQL database to Parquet
        result = convert(
            'postgresql://user:pass@host:5432/dbname',
            'output.parquet',
            iterableargs={'engine': 'postgres', 'query': 'SELECT * FROM users'}
        )
    """
    iterableargs = iterableargs or {}
    toiterableargs = toiterableargs or {}
    _validate_convert_args(scan_limit, batch_size)
    if extra_fields not in EXTRA_FIELDS_POLICIES:
        raise ValueError(f"extra_fields must be one of {EXTRA_FIELDS_POLICIES}, got {extra_fields!r}")
    if on_write_error not in WRITE_ERROR_POLICIES:
        raise ValueError(f"on_write_error must be one of {WRITE_ERROR_POLICIES}, got {on_write_error!r}")

    _check_not_source(fromfile, tofile, atomic, toiterableargs)

    metrics = _ConvertMetrics(start_time=time.time())
    should_show_progress = show_progress and not silent and TQDM_AVAILABLE

    if atomic:
        # "a.lance/" names the same directory; the staging directory must be next to it, not in it.
        tofile = tofile.rstrip("/" + os.sep)
    actual_tofile, staging = _prepare_atomic_target(tofile, atomic, toiterableargs)

    it_in = None
    it_out = None

    source_iterableargs = dict(iterableargs)
    source_engine = source_iterableargs.pop("engine", "internal")

    def reopen_source() -> Any:
        return open_iterable(
            fromfile, mode="r", engine=source_engine, codecargs=dict(codecargs or {}), iterableargs=source_iterableargs
        )

    try:
        it_in = reopen_source()
        is_flat_output = is_flat(tofile, filetype=toiterableargs.get("format"))
        native_requested = use_native_batch or selection is not None
        batch_selection = BatchSelection.from_value(selection)

        it_in, keys = _resolve_output_keys(
            it_in,
            reopen_source,
            is_flat_output,
            native_requested,
            batch_selection,
            scan_limit,
            is_flatten,
            silent,
        )

        args = _build_output_args(is_flat_output, keys, toiterableargs)
        it_out = open_iterable(actual_tofile, mode="w", codecargs=dict(tocodecargs or {}), iterableargs=args)
        it_out.extra_fields = extra_fields
        if "keys" not in toiterableargs:
            _use_standard_column_order(it_out, keys)
        first_batch_size = _set_first_batch_size(it_out, batch_size, scan_limit, on_write_error)

        logging.debug("Converting data")
        native_eligible = _check_native_eligibility(it_in, it_out, native_requested, is_flatten, strict_native)
        policy = _RowPolicy(
            is_flat_output=is_flat_output,
            is_flatten=is_flatten,
            # Rows from flat-only sources (CSV, ...) have no nested values to expand.
            flatten_nested=is_flat_output and not is_flatten and not _is_flat_source(it_in),
            extra_fields=extra_fields,
            on_write_error=on_write_error,
        )

        if native_eligible:
            logging.debug("Using native batch conversion path")
            _run_native_with_row_fallback(
                it_in,
                it_out,
                keys,
                batch_selection,
                selection,
                metrics,
                progress,
                use_totals,
                progress_interval,
                should_show_progress,
                policy,
                batch_size,
                first_batch_size,
                strict_native,
            )
        else:
            _run_row_conversion(
                it_in,
                it_out,
                keys,
                batch_selection,
                selection,
                metrics,
                progress,
                use_totals,
                progress_interval,
                should_show_progress,
                policy,
                batch_size,
                first_batch_size,
            )

        _report_progress(progress, metrics, it_in, use_totals)
        # Windows cannot replace a file that still has an open handle; with the same path as
        # source and destination this includes the source.
        output, it_out = it_out, None
        _close_output(output)
        if atomic:
            _close_quietly(it_in, "Error closing input file", metrics.errors)
            it_in = None
        _finalize_atomic_write(
            tofile,
            actual_tofile if staging is not None else None,
            metrics,
            _overwrites_directory(tofile, toiterableargs),
        )

    except Exception as e:
        metrics.errors.append(e)
        raise
    finally:
        _close_quietly(it_in, "Error closing input file", metrics.errors)
        _close_quietly(it_out, "Error closing output file", metrics.errors)
        _cleanup_atomic_target(staging)

    return ConversionResult(
        rows_in=metrics.rows_read,
        rows_out=metrics.rows_written,
        elapsed_seconds=time.time() - metrics.start_time,
        bytes_read=metrics.bytes_read,
        bytes_written=metrics.bytes_written,
        errors=metrics.errors,
        rows_skipped=metrics.rows_skipped,
    )


def _check_bulk_locations(source: str, dest: str, atomic: bool) -> None:
    """Refuse the URLs that ``bulk_convert()`` cannot read from or write to.

    Source files are found with local paths, and ``pathlib`` turns ``s3://bucket/dir`` into the local
    path ``s3:/bucket/dir``. The message for ``source`` has only the scheme, because a database URL can
    contain a password.

    Raises:
        ValueError: If ``source`` is a URL, or ``dest`` is a URL that is not a cloud storage URL or
                    is combined with ``atomic``
    """
    if _is_url(source):
        raise ValueError(
            "bulk_convert() needs a local path or glob pattern as 'source', got a URL "
            f"('{_shown_scheme(source)}'). Use convert() for a single cloud or database URL, or download "
            "the files first."
        )
    if _is_url(dest) and not _is_cloud_storage_uri(str(dest)):
        schemes = ", ".join(f"{scheme}://" for scheme in CLOUD_STORAGE_SCHEMES)
        raise ValueError(
            "bulk_convert() needs a local directory or a cloud storage URL as 'dest', got "
            f"'{_shown_scheme(dest)}'. Supported schemes: {schemes}"
        )
    if atomic:
        _reject_atomic_url(dest, "Use atomic=False, or convert to a local directory and upload the files.")


def _shown_scheme(url: str) -> str:
    """The scheme of a URL for an error message (``s3://...``)."""
    return f"{str(url).partition('://')[0]}://..."


def _discover_files(source: str) -> list[str]:
    """
    Discover files from source path (glob pattern, directory, or single file).

    Args:
        source: Glob pattern, directory path, or single file path

    Returns:
        List of file paths to process
    """
    source_path = Path(source)

    # Check if it's a single file
    if source_path.is_file():
        return [str(source_path)]

    # Check if it's a directory
    if source_path.is_dir():
        # Find all files in directory (non-recursive)
        files = []
        for item in source_path.iterdir():
            if item.is_file():
                files.append(str(item))
        return sorted(files)

    # Try glob pattern
    matches = glob.glob(source, recursive=False)
    if matches:
        # Filter to only files (not directories)
        files = [f for f in matches if Path(f).is_file()]
        return sorted(files)

    # If nothing found, return empty list
    return []


def _join_output_path(dest_dir: str, name: str) -> str:
    """Path or cloud URL of the file ``name`` in ``dest_dir``."""
    if _is_url(dest_dir):
        return f"{dest_dir}{name}" if dest_dir.endswith("/") else f"{dest_dir}/{name}"
    return str(Path(dest_dir) / name)


def _generate_output_filename(
    source_file: str, dest_dir: str, pattern: str | None = None, to_ext: str | None = None
) -> str:
    """
    Generate output filename from source file using pattern or extension.

    The extension of ``data.csv.gz`` is ``csv.gz``, and that of ``report.v1.2.csv`` is ``csv``.

    Args:
        source_file: Path to source file
        dest_dir: Output directory path or cloud URL
        pattern: Filename pattern (e.g., '{name}.parquet') or None
        to_ext: Target extension (e.g., 'parquet') or None

    Returns:
        Full path to output file
    """
    source_path = Path(source_file)

    if pattern:
        # Use pattern to generate filename
        # Extract components from source file
        name = source_path.name  # Full filename with extension

        # Base name and extension (e.g., "data.csv.gz" -> "data" and "csv.gz")
        stem, ext = _split_extension(name)

        # Replace placeholders in pattern
        output_name = pattern.format(name=name, stem=stem, ext=ext)
        return _join_output_path(dest_dir, output_name)
    elif to_ext:
        # Use to_ext to replace extension
        # Remove the format and compression extensions and add new one
        base_name, _ = _split_extension(source_path.name)

        # Add new extension (with dot)
        new_ext = to_ext if to_ext.startswith(".") else f".{to_ext}"
        output_name = f"{base_name}{new_ext}"
        return _join_output_path(dest_dir, output_name)
    else:
        # No pattern or extension specified, keep original name
        return _join_output_path(dest_dir, source_path.name)


def _convert_file_worker(
    file_info: tuple[str, str, dict[str, Any]],
) -> tuple[str, ConversionResult | None, Exception | None]:
    """Convert single file (for parallel execution).

    This is a worker function designed to be called by ThreadPoolExecutor.
    It wraps the convert() function call with proper error handling.

    Args:
        file_info: Tuple of (source_file, dest_file, kwargs)

    Returns:
        Tuple of (source_file, result, error)
    """
    source_file, dest_file, kwargs = file_info
    try:
        result = convert(fromfile=source_file, tofile=dest_file, **kwargs)
        return (source_file, result, None)
    except Exception as e:
        return (source_file, None, e)


@dataclass
class _BulkMetrics:
    """Aggregated metrics across a bulk conversion run."""

    start_time: float
    total_files: int = 0
    total_rows_in: int = 0
    total_rows_out: int = 0
    successful_files: int = 0
    failed_files: int = 0
    file_results: list[FileConversionResult] = field(default_factory=list)
    errors: list[Exception] = field(default_factory=list)


def _record_file_result(
    metrics: _BulkMetrics,
    source_file: str,
    dest_file: str,
    result: ConversionResult | None,
    error: Exception | None,
) -> None:
    """Record a single per-file outcome into aggregated metrics."""
    if error is not None:
        metrics.failed_files += 1
        metrics.errors.append(error)
        logging.error(f"Error converting {source_file}: {error}")
    elif result is not None:
        metrics.total_rows_in += result.rows_in
        metrics.total_rows_out += result.rows_out
        metrics.successful_files += 1
        if result.errors:
            metrics.errors.extend(result.errors)
    metrics.file_results.append(
        FileConversionResult(source_file=source_file, dest_file=dest_file, result=result, error=error)
    )


def _build_convert_kwargs(
    iterableargs: IterableArgs | None,
    toiterableargs: IterableArgs | None,
    scan_limit: int,
    batch_size: int,
    is_flatten: bool,
    use_totals: bool,
    progress_interval: int,
    atomic: bool,
) -> dict[str, Any]:
    """Build the per-file kwargs shared by all bulk conversion tasks."""
    return {
        "iterableargs": iterableargs,
        "toiterableargs": toiterableargs,
        "scan_limit": scan_limit,
        "batch_size": batch_size,
        "silent": True,  # Per-file progress is handled at the bulk level
        "is_flatten": is_flatten,
        "use_totals": use_totals,
        "progress": None,
        "progress_interval": progress_interval,
        "show_progress": False,
        "atomic": atomic,
    }


def _invoke_bulk_progress(
    progress: Callable[[dict[str, Any]], None] | None,
    metrics: _BulkMetrics,
    source_file: str,
    result: ConversionResult | None,
) -> None:
    """Invoke the bulk-level progress callback after a file completes."""
    if progress is None or result is None:
        return
    try:
        progress(
            {
                "file_index": metrics.successful_files + metrics.failed_files,
                "total_files": metrics.total_files,
                "current_file": source_file,
                "file_rows_read": result.rows_in,
                "file_rows_written": result.rows_out,
                "rows_read": metrics.total_rows_in,
                "rows_written": metrics.total_rows_out,
                "elapsed": time.time() - metrics.start_time,
            }
        )
    except Exception as e:
        logging.warning(f"Error in progress callback: {e}")


def _run_parallel_bulk(
    tasks: list[tuple[str, str, dict[str, Any]]],
    dest_files: dict[str, str],
    workers: int,
    should_show_progress: bool,
    metrics: _BulkMetrics,
    progress: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Convert files concurrently with a thread pool, aggregating results."""
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_convert_file_worker, task): task[0] for task in tasks}
        file_iterator = tqdm(futures, desc="Converting files", total=len(tasks)) if should_show_progress else futures
        for future in as_completed(file_iterator):
            source_file, result, error = future.result()
            _record_file_result(metrics, source_file, dest_files[source_file], result, error)
            if error is None:
                _invoke_bulk_progress(progress, metrics, source_file, result)


def _make_file_progress(
    progress: Callable[[dict[str, Any]], None], file_idx: int, total: int, src: str
) -> Callable[[dict[str, Any]], None]:
    """Wrap a bulk progress callback with per-file conversion context."""

    def file_progress_callback(stats: dict[str, Any]) -> None:
        progress(
            {
                **stats,
                "file_index": file_idx,
                "total_files": total,
                "current_file": src,
                "file_rows_read": stats.get("rows_read", 0),
                "file_rows_written": stats.get("rows_written", 0),
            }
        )

    return file_progress_callback


def _run_sequential_bulk(
    tasks: list[tuple[str, str, dict[str, Any]]],
    should_show_progress: bool,
    metrics: _BulkMetrics,
    progress: Callable[[dict[str, Any]], None] | None,
    silent: bool,
) -> None:
    """Convert files one by one, aggregating results."""
    file_iterator = tqdm(tasks, desc="Converting files") if should_show_progress else tasks
    for file_index, (source_file, dest_file, kwargs) in enumerate(file_iterator, 1):
        file_progress: Callable[[dict[str, Any]], None] | None = None
        if progress is not None:
            file_progress = _make_file_progress(progress, file_index, metrics.total_files, source_file)
        try:
            result = convert(
                fromfile=source_file,
                tofile=dest_file,
                **{**kwargs, "silent": silent, "progress": file_progress},
            )
            _record_file_result(metrics, source_file, dest_file, result, None)
        except Exception as e:
            _record_file_result(metrics, source_file, dest_file, None, e)


def _path_key(path: str) -> str:
    """Key under which two paths name the same file on this platform; a URL is its own key."""
    if _is_url(path):
        return path
    key = os.path.normcase(os.path.realpath(path))
    return key.casefold() if sys.platform == "darwin" else key


def _check_output_collisions(dest_files: dict[str, str]) -> None:
    """Raise before any file is written when an output would overwrite another output or a source."""
    sources = {_path_key(source): source for source in dest_files}
    outputs: dict[str, str] = {}
    for source, output in dest_files.items():
        key = _path_key(output)
        if key in outputs:
            raise ValueError(
                f"'{outputs[key]}' and '{source}' would both be written to '{output}'. "
                "Use a pattern that keeps the names apart, e.g. pattern='{name}.parquet'."
            )
        if sources.get(key, source) != source:
            raise ValueError(f"The output for '{source}' would overwrite the source file '{sources[key]}'.")
        outputs[key] = source


def _ensure_dest_dir(dest: str) -> None:
    """Create the destination directory, failing if it exists as a file."""
    dest_path = Path(dest)
    if not dest_path.exists():
        dest_path.mkdir(parents=True, exist_ok=True)
    elif not dest_path.is_dir():
        raise ValueError(f"Destination path '{dest}' exists but is not a directory")


def _resolve_workers(workers: int | None) -> int:
    """Pick a worker count; I/O-bound work needs only a small pool."""
    if workers is None:
        return min(4, os.cpu_count() or 1)
    return workers


def bulk_convert(
    source: str,
    dest: str,
    pattern: str | None = None,
    to_ext: str | None = None,
    iterableargs: IterableArgs | None = None,
    toiterableargs: IterableArgs | None = None,
    scan_limit: int = DEFAULT_HEADERS_DETECT_LIMIT,
    batch_size: int = DEFAULT_BATCH_SIZE,
    silent: bool = True,
    is_flatten: bool = False,
    use_totals: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    progress_interval: int = DEFAULT_PROGRESS_INTERVAL,
    show_progress: bool = False,
    atomic: bool = False,
    parallel: bool = False,
    workers: int | None = None,
    extra_fields: str = "raise",
    on_write_error: str = "raise",
    codecargs: CodecArgs | None = None,
    tocodecargs: CodecArgs | None = None,
    use_native_batch: bool = False,
    selection: BatchSelection | dict[str, Any] | None = None,
    strict_native: bool = False,
) -> BulkConversionResult:
    """
    Convert multiple files using glob patterns, directory paths, or file lists.

    This function discovers files from the source path (glob pattern, directory, or single file),
    converts each file using the existing `convert()` function, and aggregates results.

    Args:
        source: Glob pattern (e.g., 'data/raw/*.csv.gz'), directory path, or single file path.
                Must be local; a URL raises ``ValueError``.
        dest: Output directory path or cloud URL (e.g., 's3://bucket/dir') where converted files
              will be written. Credentials go to ``toiterableargs={'storage_options': {...}}``.
        pattern: Filename pattern for output files (e.g., '{name}.parquet').
                Supports placeholders: {name} (full filename), {stem} (name without extension),
                {ext} (extension). If None, uses to_ext or keeps original name.
        to_ext: Target file extension (e.g., 'parquet'). Used if pattern is None.
                Replaces the format and compression extensions: 'data.csv.gz' becomes
                'data.parquet'. Other dots stay: 'report.v1.2.csv' becomes 'report.v1.2.parquet'.
        iterableargs: Format-specific arguments for reading source files
        toiterableargs: Format-specific arguments for writing destination files
        scan_limit: Number of records to scan for schema detection (for flat formats)
        batch_size: Number of records to process in each batch
        silent: If False, shows progress bars during conversion
        is_flatten: If True, flattens nested structures when converting to flat formats
        use_totals: If True, uses total count for progress tracking (if available)
        progress: Optional callback function that receives progress stats dictionary.
                 For bulk conversion, callback receives additional keys: 'file_index',
                 'total_files', 'current_file', 'file_rows_read', 'file_rows_written'
        progress_interval: Number of rows between progress callback invocations.
                          Default: 1000. Passed to convert() for each file conversion.
        show_progress: If True, displays a progress bar using tqdm (if available).
                      Ignored if silent=True.
        atomic: If True, each file conversion uses atomic writes. Needs a local ``dest``.
                Default: False.
        parallel: If True, enable parallel file conversion using threading.
                 Recommended for I/O-bound operations. Default: False.
        workers: Number of worker threads for parallel conversion.
                If None, uses min(4, CPU count). Default: None.
        extra_fields: Passed to :func:`convert` for each file.
        on_write_error: Passed to :func:`convert` for each file; a file whose batch fails to
                        write is reported as failed unless this is ``"skip"``.
        codecargs: Codec options for reading each source file, passed to :func:`convert`.
        tocodecargs: Codec options for writing each output file, passed to :func:`convert`.
        use_native_batch: Passed to :func:`convert` for each file.
        selection: Columns, row range, slice or predicate applied to each file; passed to
                   :func:`convert`.
        strict_native: Passed to :func:`convert` for each file.

    Returns:
        BulkConversionResult: Object containing aggregated metrics and per-file results

    Raises:
        ValueError: If both pattern and to_ext are None, if source is a URL, if dest is not a
                    directory or cloud URL, if atomic=True and dest is a URL, or if an output
                    would overwrite another output or a source file (nothing is written)
        OSError: If output directory cannot be created

    Examples:
        # Convert all CSV files matching glob pattern
        result = bulk_convert('data/raw/*.csv.gz', 'data/processed/', to_ext='parquet')

        # Convert with custom filename pattern
        result = bulk_convert('data/*.csv', 'output/', pattern='{name}.parquet')

        # Convert entire directory
        result = bulk_convert('data/raw/', 'data/processed/', to_ext='parquet')

        # Convert with all convert() parameters
        result = bulk_convert(
            'data/*.jsonl',
            'output/',
            to_ext='parquet',
            batch_size=10000,
            is_flatten=True
        )

        # Convert with atomic writes for production safety
        result = bulk_convert('data/*.csv', 'output/', to_ext='parquet', atomic=True)

        # Upload the converted files to cloud storage
        result = bulk_convert('data/*.csv', 's3://bucket/dir', to_ext='parquet')

        # Keep only the id column of every Parquet file
        result = bulk_convert('in/*.parquet', 'out/', to_ext='jsonl', selection={'columns': ['id']})
    """
    if pattern is None and to_ext is None:
        raise ValueError("Either 'pattern' or 'to_ext' must be specified")
    _check_bulk_locations(source, dest, atomic)

    source_files = _discover_files(source)
    if not source_files:
        logging.warning(f"No files found matching source: {source}")
        return BulkConversionResult(
            total_files=0,
            successful_files=0,
            failed_files=0,
            total_rows_in=0,
            total_rows_out=0,
            total_elapsed_seconds=0.0,
            file_results=[],
            errors=[],
        )

    dest_files = {f: _generate_output_filename(f, dest, pattern, to_ext) for f in source_files}
    _check_output_collisions(dest_files)
    if not _is_url(dest):
        _ensure_dest_dir(dest)

    metrics = _BulkMetrics(start_time=time.time(), total_files=len(source_files))
    should_show_progress = show_progress and not silent and TQDM_AVAILABLE

    convert_kwargs = _build_convert_kwargs(
        iterableargs, toiterableargs, scan_limit, batch_size, is_flatten, use_totals, progress_interval, atomic
    )
    convert_kwargs.update(
        extra_fields=extra_fields,
        on_write_error=on_write_error,
        codecargs=codecargs,
        tocodecargs=tocodecargs,
        use_native_batch=use_native_batch,
        selection=selection,
        strict_native=strict_native,
    )
    tasks = [(f, dest_files[f], convert_kwargs) for f in source_files]

    if parallel:
        workers = _resolve_workers(workers)
        logging.debug(f"Parallel conversion enabled with {workers} workers")
        _run_parallel_bulk(tasks, dest_files, workers, should_show_progress, metrics, progress)
    else:
        _run_sequential_bulk(tasks, should_show_progress, metrics, progress, silent)

    return BulkConversionResult(
        total_files=len(source_files),
        successful_files=metrics.successful_files,
        failed_files=metrics.failed_files,
        total_rows_in=metrics.total_rows_in,
        total_rows_out=metrics.total_rows_out,
        total_elapsed_seconds=time.time() - metrics.start_time,
        file_results=metrics.file_results,
        errors=metrics.errors,
    )
