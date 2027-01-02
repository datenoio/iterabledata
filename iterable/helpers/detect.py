from __future__ import annotations

import importlib
import os
import zipfile
from typing import IO, Any, TypedDict, cast

import chardet

from ..base import BaseCodec, BaseIterable

# Database driver registry helpers — re-exported for tests patching
# ``iterable.helpers.detect.get_driver`` / ``is_database_engine``. The driver
# classes themselves are resolved lazily in ``__getattr__`` below.
from ..db import get_driver, is_database_engine  # noqa: F401
from .content_detection import detect_file_type_from_content
from .debug import format_detection_logger, is_debug_enabled
from .format_registry import (
    build_datatype_registry,
    build_flat_types,
    build_read_only_formats,
    build_text_data_types,
    install_extra_hint,
)


def _load_symbol(module_path: str, symbol: str) -> Any:
    """
    Lazy-load a datatype/codec class to avoid importing all optional dependencies at import time.
    """
    try:
        module = importlib.import_module(module_path)
        return getattr(module, symbol)
    except ImportError as e:
        extra = install_extra_hint(module_path)
        if extra:
            install_msg = f"Install it with: pip install 'iterabledata[{extra}]'"
        else:
            install_msg = (
                "Install the matching optional extra (see "
                "'[project.optional-dependencies]' in pyproject.toml), or "
                "pip install 'iterabledata[all]'"
            )
        raise ImportError(
            f"Failed to import '{symbol}' from '{module_path}': {e}. "
            f"This format/codec requires an optional dependency that is not installed. "
            f"{install_msg}"
        ) from e


# Plugin discovery flag
_plugins_discovered = False


def _ensure_plugins_discovered() -> None:
    """Ensure plugins are discovered (lazy discovery)."""
    global _plugins_discovered
    if not _plugins_discovered:
        try:
            from ..plugins import discover_plugins

            discover_plugins()
        except Exception as e:
            # Don't let a broken plugin block built-in formats, but surface the
            # failure at warning level so misconfigured entry points are visible.
            format_detection_logger.warning("Plugin discovery failed: %s", e)
        _plugins_discovered = True


def _get_format_registry() -> dict[str, tuple[str, str]]:
    """Get merged format registry (built-in + plugins).

    Built-in formats take precedence over plugins.
    """
    _ensure_plugins_discovered()

    # Start with built-in formats (take precedence)
    merged = DATATYPE_REGISTRY.copy()

    # Add plugin formats (don't override built-in)
    try:
        from ..plugins import get_plugin_registry

        registry = get_plugin_registry()
        for format_id, value in registry._formats.items():
            if format_id not in merged:
                merged[format_id] = value
    except Exception as e:
        format_detection_logger.warning("Failed to load plugin formats: %s", e)

    return merged


def _get_codec_registry() -> dict[str, tuple[str, str]]:
    """Get merged codec registry (built-in + plugins).

    Built-in codecs take precedence over plugins.
    """
    _ensure_plugins_discovered()

    # Start with built-in codecs (take precedence)
    merged = CODEC_REGISTRY.copy()

    # Add plugin codecs (don't override built-in)
    try:
        from ..plugins import get_plugin_registry

        registry = get_plugin_registry()
        for codec_id, value in registry._codecs.items():
            if codec_id not in merged:
                merged[codec_id] = value
    except Exception as e:
        format_detection_logger.warning("Failed to load plugin codecs: %s", e)

    return merged


def list_codecs() -> list[dict[str, str]]:
    """List the registered compression codecs, built-in and plugin.

    Each entry describes one codec id:

    - ``id``: the file extension that selects the codec (``"gz"``, ``"zst"``, ...). The same id is
      accepted as ``iterableargs={"codec": ...}``; ``open_iterable`` also accepts the aliases
      ``gzip``, ``bzip2``, ``zstandard`` and ``brotli`` there.
    - ``module`` and ``class_name``: where the codec class lives. Importing it may need an
      optional extra; nothing is imported by this function.
    - ``source``: ``"builtin"`` or ``"plugin"``.

    Several ids can name the same class (``zst`` and ``zstd``). Use this instead of
    ``CODEC_REGISTRY`` or the private ``_get_codec_registry()``.

    Returns:
        Entries sorted by ``id``.
    """
    return [
        {
            "id": codec_id,
            "module": module_path,
            "class_name": symbol,
            "source": "builtin" if codec_id in CODEC_REGISTRY else "plugin",
        }
        for codec_id, (module_path, symbol) in sorted(_get_codec_registry().items())
    ]


# The module-level registries below are read-only views of built-in metadata. Mutating them is
# unsupported; use ``iterable.catalog.list_formats()`` / ``describe_format()``, ``list_codecs()``
# and the plugin API (``iterable.plugins``) instead.

# Built-in format metadata (derived from declarative descriptors in format_registry.py).
DATATYPE_REGISTRY: dict[str, tuple[str, str]] = build_datatype_registry()

CODEC_REGISTRY: dict[str, tuple[str, str]] = {
    "bz2": ("iterable.codecs.bz2codec", "BZIP2Codec"),
    "gz": ("iterable.codecs.gzipcodec", "GZIPCodec"),
    "lz4": ("iterable.codecs.lz4codec", "LZ4Codec"),
    "xz": ("iterable.codecs.lzmacodec", "LZMACodec"),
    "lzma": ("iterable.codecs.lzmacodec", "LZMACodec"),
    "zip": ("iterable.codecs.zipcodec", "ZIPCodec"),
    "br": ("iterable.codecs.brotlicodec", "BrotliCodec"),
    "zstd": ("iterable.codecs.zstdcodec", "ZSTDCodec"),
    "zst": ("iterable.codecs.zstdcodec", "ZSTDCodec"),
    "snappy": ("iterable.codecs.snappycodec", "SnappyCodec"),
    "sz": ("iterable.codecs.snappycodec", "SnappyCodec"),
    "lzo": ("iterable.codecs.lzocodec", "LZOCodec"),
    "lzop": ("iterable.codecs.lzocodec", "LZOCodec"),
    "7z": ("iterable.codecs.szipcodec", "SZipCodec"),
}

# Formats that are read-only (do not support write operations).
READ_ONLY_FORMATS: set[str] = build_read_only_formats()


def _datatype_class(ext: str) -> type[BaseIterable]:
    """Get datatype class for extension (with plugin support)."""
    registry = _get_format_registry()
    if ext not in registry:
        raise ValueError(f"Unknown format: {ext}")
    module_path, symbol = registry[ext]
    return cast(type[BaseIterable], _load_symbol(module_path, symbol))


def _codec_class(ext: str) -> type[BaseCodec]:
    """Get codec class for extension (with plugin support)."""
    registry = _get_codec_registry()
    if ext not in registry:
        raise ValueError(f"Unknown codec: {ext}")
    module_path, symbol = registry[ext]
    return cast(type[BaseCodec], _load_symbol(module_path, symbol))


class FileTypeResult(TypedDict, total=False):
    """Result of file type detection"""

    filename: str
    success: bool
    codec: type[BaseCodec] | None
    datatype: type[BaseIterable] | None
    confidence: float  # Confidence score 0.0-1.0, higher is more confident
    detection_method: str  # "filename", "magic_number", or "heuristic"


class CompressionResult(TypedDict):
    """Result of compression detection"""

    filename: str
    success: bool
    compression: type[BaseCodec] | None
    codec: type[BaseCodec] | None
    datatype: type[BaseIterable] | None


TEXT_DATA_TYPES: list[str] = build_text_data_types()

FLAT_TYPES: list[str] = build_flat_types()

ENGINES = ["internal", "duckdb"]

# DuckDB engine can read many file formats directly via DuckDB, but we keep this
# allowlist conservative and aligned with tests/docs.
DUCKDB_SUPPORTED_TYPES = ["csv", "jsonl", "ndjson", "json", "parquet"]
DUCKDB_SUPPORTED_CODECS = ["gz", "zstd", "zst"]


def is_flat(filename: str | None = None, filetype: str | None = None) -> bool:
    """Returns True if file is flat data file"""
    if filetype is not None:
        return filetype in FLAT_TYPES
    if filename is None:
        return False
    # Only the file name counts: directories may contain dots too (``../data.csv``).
    _, *extensions = os.path.basename(filename).lower().split(".")
    if len(extensions) > 1 and extensions[-1] in _get_codec_registry():
        extensions.pop()
    return bool(extensions) and extensions[-1] in FLAT_TYPES


# Extensions that map to more than one unrelated format; content decides. The value limits the formats
# that content can select: ``.xml`` is the generic format of many others, so only a sure match counts.
_AMBIGUOUS_EXTENSIONS: dict[str, frozenset[str] | None] = {
    "vcf": None,
    "xml": frozenset({"sdmx-ml"}),
}


def _format_extension(filename: str) -> str:
    """Return the last extension of a filename that is not a codec; empty if there is none."""
    parts = filename.lower().rsplit(".", 2)
    if len(parts) < 2:
        return ""
    ext = parts[-1]
    # An extension followed by a codec (e.g. foo.vcf.gz) keeps the format ext
    # in the penultimate position.
    if ext in _get_codec_registry() and len(parts) > 2:
        ext = parts[-2]
    return ext


def _extension_is_ambiguous(filename: str) -> bool:
    """Return True if the filename's extension maps to multiple formats."""
    return _format_extension(filename) in _AMBIGUOUS_EXTENSIONS


# Compound profile suffixes must be resolved before the generic last-dot
# lookup (``.otlp.json`` would otherwise be treated as ordinary JSON).
_COMPOUND_FORMATS: dict[str, str] = {
    "otlp.json": "otlp-json",
    "otlp.pb": "otlp-protobuf",
    "otlp.protobuf": "otlp-protobuf",
    "geoparquet": "geoparquet",
    "iati.xml": "iati",
    "sdmx.xml": "sdmx-ml",
    "sdmx.json": "sdmx-json",
}

# Compound suffixes of formats without a reader, whose last extension belongs to another format
# (``.pbf`` is also a Mapbox Vector Tile). They must not open with the reader of that format.
_UNSUPPORTED_COMPOUND_FORMATS: dict[str, str] = {
    "osm.pbf": "OpenStreetMap PBF extracts have no reader; '.pbf' alone is read as a Mapbox Vector Tile",
}


def unsupported_compound_format(filename: str) -> tuple[str, str] | None:
    """Return ``(suffix, reason)`` when the name ends in a known suffix that has no reader."""
    lowered = filename.lower()
    stem, last = os.path.splitext(lowered)
    if last[1:] in _get_codec_registry():
        lowered = stem
    for suffix, reason in _UNSUPPORTED_COMPOUND_FORMATS.items():
        if lowered.endswith(f".{suffix}"):
            return suffix, reason
    return None


def _split_extension(name: str) -> tuple[str, str]:
    """Split a file name into its stem and its extension, without the dot between them.

    The extension is the last one. A codec extension takes the format extension before it along
    (``data.csv.gz``: ``data`` and ``csv.gz``), and compound format extensions stay whole
    (``x.otlp.json``). Any other dot belongs to the stem: ``report.v1.2.csv`` gives ``report.v1.2``
    and ``csv``, so that the stems of different versions differ.
    """
    stem, last = os.path.splitext(name)
    has_codec = last[1:].lower() in _get_codec_registry()
    without_codec = stem if has_codec else name

    for suffix in _COMPOUND_FORMATS:
        compound_stem = without_codec[: -len(suffix) - 1]
        if compound_stem and without_codec.lower().endswith(f".{suffix}"):
            return compound_stem, name[len(compound_stem) + 1 :]

    if has_codec:
        format_stem, format_ext = os.path.splitext(stem)
        if format_ext[1:].lower() in _get_format_registry():
            stem = format_stem
    return stem, name[len(stem) + 1 :]


def _new_file_type_result(filename: str) -> FileTypeResult:
    """Initial (failed) detection result; detection stages fill it in."""
    return {
        "filename": filename,
        "success": False,
        "codec": None,
        "datatype": None,
        "confidence": 0.0,
        "detection_method": "none",
    }


def _filename_result(filename: str, datatype: type[BaseIterable], codec: type[BaseCodec] | None) -> FileTypeResult:
    """Successful filename-based result; filename detection has the highest confidence."""
    return {
        "filename": filename,
        "success": True,
        "codec": codec,
        "datatype": datatype,
        "confidence": 1.0,
        "detection_method": "filename",
    }


def _detect_compound_format(filename: str, codec_registry: dict[str, tuple[str, str]]) -> FileTypeResult | None:
    """Resolve compound profile suffixes (e.g. ``.otlp.json``), with optional codec suffix."""
    lowered = filename.lower()
    for suffix, format_id in _COMPOUND_FORMATS.items():
        if lowered.endswith(f".{suffix}"):
            return _filename_result(filename, _datatype_class(format_id), None)
        for codec_id in codec_registry:
            if lowered.endswith(f".{suffix}.{codec_id}"):
                return _filename_result(filename, _datatype_class(format_id), _codec_class(codec_id))
    return None


def _detect_zipped_shapefile(filename: str, parts: list[str]) -> FileTypeResult | None:
    """``x.shp.zip``, or an existing ``x.zip`` that holds exactly one ``.shp``: a Shapefile.

    pyshp reads the archive from its path, so no codec is used.
    """
    if parts[-1] != "zip":
        return None
    if len(parts) > 2 and parts[-2] == "shp":
        return _filename_result(filename, _datatype_class("shp"), None)
    if not os.path.isfile(filename):
        return None
    try:
        with zipfile.ZipFile(filename) as archive:
            shp_members = [name for name in archive.namelist() if name.lower().endswith(".shp")]
    except (OSError, zipfile.BadZipFile):
        return None
    if len(shp_members) != 1:
        return None
    return _filename_result(filename, _datatype_class("shp"), None)


def _detect_from_extension(
    filename: str,
    parts: list[str],
    format_registry: dict[str, tuple[str, str]],
    codec_registry: dict[str, tuple[str, str]],
    debug: bool,
) -> FileTypeResult | None:
    """Generic extension lookup: ``name.fmt`` or ``name.fmt.codec``."""
    if len(parts) == 2:
        if parts[-1] in format_registry:
            if debug or is_debug_enabled():
                format_detection_logger.debug(
                    f"Detected format from extension: {parts[-1]} (confidence: 1.0, method: filename)"
                )
            return _filename_result(filename, _datatype_class(parts[-1]), None)
        return None
    if len(parts) > 2:
        if parts[-2] in format_registry and parts[-1] in codec_registry:
            if debug or is_debug_enabled():
                format_detection_logger.debug(
                    f"Detected format from extension: {parts[-2]} with codec {parts[-1]} "
                    f"(confidence: 1.0, method: filename)"
                )
            return _filename_result(filename, _datatype_class(parts[-2]), _codec_class(parts[-1]))
        if parts[-1] in format_registry:
            if debug or is_debug_enabled():
                format_detection_logger.debug(
                    f"Detected format from extension: {parts[-1]} (confidence: 1.0, method: filename)"
                )
            return _filename_result(filename, _datatype_class(parts[-1]), None)
    return None


def _detect_by_filename(filename: str, debug: bool) -> FileTypeResult:
    """Filename-based detection: compound suffixes first, then generic extension lookup."""
    parts = filename.lower().rsplit(".", 2)
    if debug or is_debug_enabled():
        format_detection_logger.debug(f"File extension parts: {parts}")

    format_registry = _get_format_registry()
    codec_registry = _get_codec_registry()

    if unsupported_compound_format(filename) is not None:
        return _new_file_type_result(filename)

    compound = _detect_compound_format(filename, codec_registry)
    if compound is not None:
        return compound

    zipped_shapefile = _detect_zipped_shapefile(filename, parts)
    if zipped_shapefile is not None:
        return zipped_shapefile

    extension = _detect_from_extension(filename, parts, format_registry, codec_registry, debug)
    if extension is not None:
        return extension
    return _new_file_type_result(filename)


def _content_detected_format(fileobj: IO[bytes]) -> tuple[str, float, str] | None:
    """Content-detect and validate against the format registry; None when no match."""
    detection_result = detect_file_type_from_content(fileobj)
    if not detection_result:
        return None
    detected_format, confidence, method = detection_result
    if detected_format and detected_format in _get_format_registry():
        return detected_format, confidence, method
    return None


def _apply_ambiguous_extension_content(filename: str, result: FileTypeResult, fileobj: IO[bytes] | None) -> None:
    """Let content detection pick between formats sharing an ambiguous extension."""
    if not result["success"] or fileobj is None or not _extension_is_ambiguous(filename):
        return
    detected = _content_detected_format(fileobj)
    if detected is None:
        return
    detected_format, confidence, method = detected
    allowed = _AMBIGUOUS_EXTENSIONS[_format_extension(filename)]
    if allowed is not None and detected_format not in allowed:
        return
    result["datatype"] = _datatype_class(detected_format)
    result["confidence"] = confidence
    result["detection_method"] = method


def _apply_content_fallback(result: FileTypeResult, fileobj: IO[bytes] | None, debug: bool) -> None:
    """Content-based detection used when filename detection failed."""
    if result["success"] or fileobj is None:
        return
    if debug or is_debug_enabled():
        format_detection_logger.debug("Extension detection failed, trying content-based detection")
    detected = _content_detected_format(fileobj)
    if detected is None:
        return
    detected_format, confidence, method = detected
    result["datatype"] = _datatype_class(detected_format)
    result["success"] = True
    result["confidence"] = confidence
    result["detection_method"] = method
    if debug or is_debug_enabled():
        format_detection_logger.debug(
            f"Content-based detection: {detected_format} (confidence: {confidence:.2f}, method: {method})"
        )


def _log_detection_outcome(result: FileTypeResult, debug: bool) -> None:
    """Emit the final debug summary line for a detection run."""
    if not (debug or is_debug_enabled()):
        return
    if result["success"]:
        format_detection_logger.debug(
            f"Detection successful: format={result['datatype'].__name__ if result['datatype'] else None}, "
            f"codec={result['codec'].__name__ if result['codec'] else None}, "
            f"confidence={result['confidence']:.2f}, method={result['detection_method']}"
        )
    else:
        format_detection_logger.debug("Detection failed: no matching format found")


def detect_file_type(filename: str, fileobj: IO[bytes] | None = None, debug: bool = False) -> FileTypeResult:
    """Detects file type and compression codec from filename and/or content

    Args:
        filename: Path to the file to detect
        fileobj: Optional file-like object for content-based detection
        debug: If True, enable verbose debug logging

    Returns:
        FileTypeResult dictionary with detection results

    Raises:
        ValueError: If filename is empty or invalid
    """
    if not filename:
        raise ValueError("Filename cannot be empty")

    if debug or is_debug_enabled():
        format_detection_logger.debug(f"Detecting file type for: {filename}")

    # First, try filename-based detection - High confidence (1.0)
    result = _detect_by_filename(filename, debug)

    # Some extensions are shared by unrelated formats (e.g. .vcf is both
    # genomic Variant Call Format and vCard). When the extension is ambiguous
    # and we have content to inspect, let content detection pick between them.
    if result["success"]:
        _apply_ambiguous_extension_content(filename, result, fileobj)
    else:
        # If filename detection failed and we have a file object, try content-based detection
        _apply_content_fallback(result, fileobj, debug)

    _log_detection_outcome(result, debug)
    return result


def detect_compression(filename: str) -> CompressionResult:
    """Detects compression codec from filename

    Args:
        filename: Path to the file to detect compression for

    Returns:
        CompressionResult dictionary with detection results

    Raises:
        ValueError: If filename is empty or invalid
    """
    if not filename:
        raise ValueError("Filename cannot be empty")

    result: CompressionResult = {
        "filename": filename,
        "success": False,
        "compression": None,
        "codec": None,
        "datatype": None,
    }
    parts = filename.lower().rsplit(".", 2)
    codec_registry = _get_codec_registry()
    if len(parts) == 2:
        if parts[-1] in codec_registry:
            result["compression"] = _codec_class(parts[-1])
            result["success"] = True
    elif len(parts) > 2:
        if parts[-1] in codec_registry:
            result["compression"] = _codec_class(parts[-1])
            result["success"] = True
    return result


def detect_encoding_any(filename: str, limit: int = 1000000) -> dict[str, Any]:
    """Detects encoding of any data file including compressed

    Args:
        filename: Path to the file to detect encoding for
        limit: Maximum bytes to read for detection (default: 1000000)

    Returns:
        Dictionary with encoding detection results from chardet containing:
        - 'encoding': Detected encoding name
        - 'confidence': Confidence score (0.0 to 1.0)
        - 'language': Detected language (if available)

    Raises:
        FileNotFoundError: If file does not exist
        ValueError: If filename is empty
        IOError: If file cannot be read
    """
    if not filename:
        raise ValueError("Filename cannot be empty")

    import os

    if not os.path.exists(filename):
        raise FileNotFoundError(
            f"File not found: '{filename}'. Please check that the file exists and the path is correct."
        )

    result = detect_file_type(filename)
    fileobj = None
    codec = None

    try:
        if result["success"]:
            if result["codec"] is not None:
                try:
                    codec = result["codec"](filename, open_it=True)
                    fileobj = codec.fileobj()
                except Exception as e:
                    raise OSError(
                        f"Failed to open compressed file '{filename}' with codec '{result['codec']}'. Error: {str(e)}"
                    ) from e
        if fileobj is None:
            try:
                fileobj = open(filename, "rb")
            except OSError as e:
                raise OSError(
                    f"Cannot read file '{filename}'. "
                    f"Please check file permissions and that the file is not corrupted. "
                    f"Error: {str(e)}"
                ) from e

        chunk = fileobj.read(limit)
        if not chunk:
            raise ValueError(f"File '{filename}' appears to be empty")

        detected = chardet.detect(chunk)
        if not detected or detected.get("encoding") is None:
            raise ValueError(
                f"Could not detect encoding for file '{filename}'. "
                f"The file may be binary or use an unsupported encoding."
            )

        return cast(dict[str, Any], detected)
    finally:
        if codec is not None:
            try:
                codec.close()
            except Exception:
                pass
        elif fileobj is not None:
            try:
                fileobj.close()
            except Exception:
                pass


_LAZY_OPEN_NAMES = frozenset(
    {
        "CLOUD_STORAGE_SCHEMES",
        "_get_cloud_backend",
        "_is_cloud_storage_uri",
        "_open_stream_iterable",
        "open_iterable",
    }
)
_LAZY_CONVERT_NAMES = frozenset({"bulk_convert", "convert"})
# Driver classes kept importable as ``iterable.helpers.detect.<Driver>`` without
# importing their client libraries when the module loads.
_LAZY_DRIVER_NAMES = {
    "ClickHouseDriver": "iterable.db.clickhouse",
    "PostgresDriver": "iterable.db.postgres",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_OPEN_NAMES:
        from . import open_iterable as _open_mod

        return getattr(_open_mod, name)
    if name in _LAZY_CONVERT_NAMES:
        from ..convert.core import bulk_convert, convert

        return bulk_convert if name == "bulk_convert" else convert
    if name in _LAZY_DRIVER_NAMES:
        return getattr(importlib.import_module(_LAZY_DRIVER_NAMES[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY_OPEN_NAMES | _LAZY_CONVERT_NAMES | set(_LAZY_DRIVER_NAMES))


__all__ = [  # noqa: F822
    "open_iterable",
    "detect_file_type",
    "detect_file_type_from_content",
    "convert",
    "bulk_convert",
    "list_codecs",
]
