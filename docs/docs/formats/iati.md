---
title: IATI Format
description: IATI aid-transparency activity XML in IterableData
---

# IATI Format

Read IATI (International Aid Transparency Initiative) activity XML as one activity dict per record.

## Overview

| Property | Value |
|----------|-------|
| Format id | `iati` |
| Class | `IATIIterable` |
| Extensions | `.iati`, `.iati.xml` |
| Read | Yes |
| Write | No |
| Extra | `xml` (`lxml`) |
| Maturity | experimental |

## Record shape

Activities are flattened from XML: element text, `@attr` attributes, and nested children. Typical keys include `iati-identifier` and `title`.

## Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `tagname` | `iati-activity` | Element name to iterate |

Streaming via `lxml` iterparse. Filename or stream supported.

## Usage

```python
from iterable import open_iterable

with open_iterable("activities.iati.xml", format="iati") as source:
    for activity in source:
        print(activity["iati-identifier"], activity.get("title"))
```

Install with `pip install iterabledata[xml]`.


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Read-only**: opening with `mode="w"` raises `WriteNotSupportedError` or `ValueError`.
- **Truncated file**: raises `FormatParseError` after the last complete activity. Use `on_error='skip'` or `'warn'` to get the activities without the exception.
- **Extra end tag**: an end tag without a start tag, or whose start tag has a mistake (`<b k=1>x</b>`), raises `FormatParseError` if data is lost or in the wrong element because of it. See [XML](xml.md#common-errors).
- **Comments, unknown entities and unescaped `&`**: comments and processing instructions inside a record have no effect; an unknown entity such as `&nbsp;` and an unescaped `&` stay in the text as they are written. See [XML](xml.md#comments-and-entities).
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.

## Limitations

- **Read-only**: writing raises `WriteNotSupportedError`.
- **Requires lxml**: install with `pip install iterabledata[xml]`.
- Yields simplified activity dicts (identifier, title, attributes, flattened children); full XML fidelity is not preserved.

## See also

- [XML](/formats/xml) — generic XML element streaming
- [Supported formats](/formats/)
