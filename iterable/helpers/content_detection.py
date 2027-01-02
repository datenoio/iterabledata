"""Content-based format detection (magic bytes and text heuristics)."""

from __future__ import annotations

import json
import re
from typing import IO, BinaryIO

from .format_registry import match_magic_prefix

_PAIMON_FOOTER_SIZE = 32
_PAIMON_ROW_MAGIC = b"ROWS"
_PAIMON_MOSAIC_MAGIC = b"MOSA"


def _detect_paimon_footer_magic(fileobj: BinaryIO | IO[bytes]) -> tuple[str, float, str] | None:
    """Detect Paimon Row/Mosaic from the trailing 32-byte footer magic.

    Both formats store magic at the end of the file (``ROWS`` / ``MOSA``), so
    they cannot be matched by the leading-byte signature table.
    """
    original_pos = None
    try:
        if hasattr(fileobj, "seekable") and not fileobj.seekable():
            return None
        original_pos = fileobj.tell()
        fileobj.seek(0, 2)
        size = fileobj.tell()
        if size < _PAIMON_FOOTER_SIZE:
            fileobj.seek(original_pos)
            return None
        fileobj.seek(size - _PAIMON_FOOTER_SIZE)
        footer = fileobj.read(_PAIMON_FOOTER_SIZE)
        fileobj.seek(original_pos)
        if not isinstance(footer, (bytes, bytearray)) or len(footer) != _PAIMON_FOOTER_SIZE:
            return None
        magic = bytes(footer[-4:])
        if magic == _PAIMON_ROW_MAGIC:
            # Light validation: reserved bytes must be zero (bytes 25..27 after version).
            if footer[25:28] == b"\x00\x00\x00":
                return ("paimon_row", 0.95, "magic_number")
        if magic == _PAIMON_MOSAIC_MAGIC:
            return ("paimon_mosaic", 0.95, "magic_number")
    except Exception:
        if original_pos is not None:
            try:
                fileobj.seek(original_pos)
            except Exception:
                pass
    return None


_OTLP_ROOT_KEYS = ("resourceSpans", "resourceLogs", "resourceMetrics")
# Anchored at the document start: the OTLP root key must be the *first* key of
# the top-level object, so nested lookalikes never match.
_OTLP_PREFIX_RE = re.compile(r'^\{\s*"(?:resourceSpans|resourceLogs|resourceMetrics)"\s*:\s*\[')


def _detect_otlp_json(text: str) -> tuple[str, float, str] | None:
    """Conservative, high-confidence OTLP JSON detection.

    Only matches when a fully parsed document has a recognized top-level OTLP
    export key (``resourceSpans`` / ``resourceLogs`` / ``resourceMetrics``) with
    an array value, or when a truncated document *starts* with such a key.
    Generic JSON with similarly named nested fields is deliberately left to the
    plain JSON heuristics.
    """
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped.startswith("{"):
        return None
    try:
        document = json.loads(stripped)
    except ValueError:
        document = None
    if document is not None:
        if isinstance(document, dict) and any(isinstance(document.get(key), list) for key in _OTLP_ROOT_KEYS):
            return ("otlp-json", 0.95, "heuristic")
        return None
    # Peek truncated mid-document: accept only an anchored top-level key.
    if _OTLP_PREFIX_RE.match(stripped):
        return ("otlp-json", 0.90, "heuristic")
    return None


def _xml_root_tag(text: str) -> str | None:
    """Return the start tag of the root element, without the closing bracket."""
    position = 0
    while True:
        start = text.find("<", position)
        if start < 0 or text[position:start].strip("\ufeff \t\r\n"):
            return None
        if text.startswith("<?", start):
            closing = "?>"
        elif text.startswith("<!--", start):
            closing = "-->"
        elif text.startswith("<!", start):
            closing = ">"
        else:
            return text[start + 1 :].split(">", 1)[0]
        end = text.find(closing, start)
        if end < 0:
            return None
        position = end + len(closing)


_SDMX_ML_NAMESPACE = r"[^\"']*sdmx\.org/resources/sdmxml/schemas/"


def _detect_sdmx_ml(text: str) -> tuple[str, float, str] | None:
    """Detect SDMX-ML: the root element is in an SDMX namespace."""
    root = _xml_root_tag(text)
    if root is None:
        return None
    name = re.match(r"(?:([\w.-]+):)?[\w.-]+", root)
    if name is None:
        return None
    declaration = f"xmlns:{re.escape(name.group(1))}" if name.group(1) else "xmlns"
    if re.search(rf"\s{declaration}\s*=\s*[\"']{_SDMX_ML_NAMESPACE}", root, re.IGNORECASE):
        return ("sdmx-ml", 0.95, "heuristic")
    return None


_SDMX_JSON_SCHEMA_RE = re.compile(r'^\{\s*(?:"meta"\s*:\s*\{\s*)?"\$?schema"\s*:\s*"[^"]*sdmx-json-data-schema\.json"')
# First key of ``data`` in a data message. Structure messages have the same ``meta``.
_SDMX_JSON_DATA_RE = re.compile(r'\{\s*"(?:dataSets|structures?)"\s*:')


def _is_sdmx_json_document(document: object) -> bool:
    """True for the top-level structure of an SDMX-JSON data message."""
    if not isinstance(document, dict):
        return False
    body = document["data"] if isinstance(document.get("data"), dict) else document
    return isinstance(body.get("dataSets"), list) and ("structure" in body or "structures" in body)


def _detect_sdmx_json(text: str) -> tuple[str, float, str] | None:
    """Detect SDMX-JSON data messages by their top-level keys; nested lookalikes do not match."""
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped.startswith("{"):
        return None
    if _SDMX_JSON_SCHEMA_RE.match(stripped):
        return ("sdmx-json", 0.95, "heuristic")
    try:
        document = json.loads(stripped)
    except ValueError:
        return _detect_truncated_sdmx_json(stripped)
    return ("sdmx-json", 0.95, "heuristic") if _is_sdmx_json_document(document) else None


def _detect_truncated_sdmx_json(text: str) -> tuple[str, float, str] | None:
    """Match the start of a large message: a header of the service, then the data or its structure."""
    first = re.match(r'\{\s*"(header|meta)"\s*:\s*', text)
    if first is None:
        return None
    try:
        header, end = json.JSONDecoder().raw_decode(text, first.end())
    except ValueError:
        return None
    if not isinstance(header, dict) or not {"id", "prepared", "sender"} <= header.keys():
        return None
    following = re.compile(r'\s*,\s*"(\w+)"\s*:\s*').match(text, end)
    if following is None:
        return None
    key = following.group(1)
    if key in ("dataSets", "structure") or (key == "data" and _SDMX_JSON_DATA_RE.match(text, following.end())):
        return ("sdmx-json", 0.90, "heuristic")
    return None


def _detect_geojsonseq(text: str) -> tuple[str, float, str] | None:
    """Detect GeoJSON Text Sequences: JSON Feature objects, one per line."""
    lines = [line.lstrip("\x1e").strip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    if not lines:
        return None
    # The last peeked line may be truncated; require at least one full line.
    candidates = lines[:-1] if len(lines) > 1 else lines
    matched = 0
    for line in candidates[:5]:
        if not line.startswith("{"):
            return None
        try:
            obj = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            return None
        if not (isinstance(obj, dict) and obj.get("type") == "Feature"):
            return None
        matched += 1
    if matched == 0:
        return None
    confidence = min(0.90, 0.75 + matched * 0.03)
    return ("geojsonseq", confidence, "heuristic")


def _detect_vcf(text: str) -> tuple[str, float, str] | None:
    """Disambiguate the shared ``.vcf`` extension by content.

    Genomic Variant Call Format files declare ``##fileformat=VCF`` in the
    header; vCard files start with ``BEGIN:VCARD``.
    """
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("##fileformat=VCF"):
        return ("genomic_vcf", 0.98, "magic_number")
    if stripped.upper().startswith("BEGIN:VCARD"):
        return ("vcf", 0.95, "heuristic")
    return None


def _detect_json_or_jsonl(text_stripped: str) -> tuple[str, float, str] | None:
    """Generic JSON / JSONL detection for text starting with ``{`` or ``[``."""
    if not (text_stripped.startswith("{") or text_stripped.startswith("[")):
        return None
    try:
        json.loads(text_stripped[:1000])
        return ("json", 0.90, "heuristic")
    except (ValueError, json.JSONDecodeError):
        first_line = text_stripped.split("\n")[0].strip()
        if first_line.startswith("{") or first_line.startswith("["):
            try:
                json.loads(first_line)
                return ("jsonl", 0.80, "heuristic")
            except (ValueError, json.JSONDecodeError):
                pass
    return None


def _detect_delimited(text: str) -> tuple[str, float, str] | None:
    """Delimited-text heuristic: matching delimiter counts on the first lines."""
    if not any(d in text[:100] for d in (",", "\t", "|", ";")):
        return None
    lines = text.split("\n")[:5]
    if len(lines) < 2:
        return None
    delimiters = [",", "\t", "|", ";"]
    for delim in delimiters:
        if delim in lines[0] and delim in lines[1]:
            counts_0 = lines[0].count(delim)
            counts_1 = lines[1].count(delim)
            if abs(counts_0 - counts_1) <= 2 and counts_0 > 0:
                format_id = "csv" if delim == "," else "tsv" if delim == "\t" else "psv"
                confidence = 0.85 if abs(counts_0 - counts_1) == 0 else 0.75
                return (format_id, confidence, "heuristic")
    return None


def _detect_jsonl_sequence(text: str) -> tuple[str, float, str] | None:
    """JSONL fallback: at least three consecutive parseable JSON lines."""
    lines = text.split("\n")[:10]
    jsonl_count = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            json.loads(line)
            jsonl_count += 1
        except (ValueError, json.JSONDecodeError):
            break
    if jsonl_count >= 3:
        confidence = min(0.90, 0.70 + (jsonl_count * 0.05))
        return ("jsonl", confidence, "heuristic")
    return None


def _detect_text_heuristics(peek: bytes) -> tuple[str, float, str] | None:
    """Run the text-based detectors in their pinned order."""
    try:
        text = peek.decode("utf-8", errors="ignore")
        text_stripped = text.strip()

        # VCF disambiguation (genomic Variant Call Format vs vCard) must
        # run before generic heuristics; both share the .vcf extension.
        vcf_result = _detect_vcf(text)
        if vcf_result is not None:
            return vcf_result

        # GeoJSON Text Sequences (RFC 8142): one Feature object per line,
        # optionally prefixed with the record separator \x1e. Check before
        # generic JSON/JSONL heuristics so sequences are not misdetected.
        geojsonseq = _detect_geojsonseq(text)
        if geojsonseq is not None:
            return geojsonseq

        # OTLP JSON export envelopes: checked before generic JSON so
        # recognized OTLP documents route to the OTLP profile, while
        # ordinary JSON keeps routing to plain JSON (see _detect_otlp_json
        # for the conservative matching rules).
        otlp_json = _detect_otlp_json(text)
        if otlp_json is not None:
            return otlp_json

        # SDMX data messages, before the generic formats they are written in.
        sdmx = _detect_sdmx_ml(text) or _detect_sdmx_json(text)
        if sdmx is not None:
            return sdmx

        json_result = _detect_json_or_jsonl(text_stripped)
        if json_result is not None:
            return json_result

        delimited = _detect_delimited(text)
        if delimited is not None:
            return delimited

        return _detect_jsonl_sequence(text)

    except UnicodeDecodeError:
        return None


def detect_file_type_from_content(
    fileobj: BinaryIO | IO[bytes],
    peek_size: int = 8192,
) -> tuple[str, float, str] | None:
    """Detect file type from content (magic numbers and heuristics).

    Args:
        fileobj: File-like object to read from
        peek_size: Number of bytes to read for detection

    Returns:
        Tuple of (format_id, confidence, method) if detected, None otherwise
        - format_id: Format identifier string
        - confidence: Confidence score (0.0-1.0), higher is more confident
        - method: Detection method ("magic_number" or "heuristic")
    """
    try:
        original_pos = fileobj.tell()
        peek_raw = fileobj.read(peek_size)
        if not isinstance(peek_raw, bytes):
            raise TypeError("detect_file_type_from_content requires a binary file object")
        peek = peek_raw
        fileobj.seek(original_pos)

        if len(peek) == 0:
            return None

        magic_result = match_magic_prefix(peek)
        if magic_result is not None:
            return magic_result

        # TAR (POSIX ustar): magic lives at offset 257, so it cannot be
        # matched by the prefix table above.
        if len(peek) >= 262 and peek[257:262] == b"ustar":
            return ("tar", 0.95, "magic_number")

        # Paimon Row/Mosaic: magic lives in the trailing 32-byte footer.
        paimon = _detect_paimon_footer_magic(fileobj)
        if paimon is not None:
            return paimon

        return _detect_text_heuristics(peek)
    except Exception:
        return None
