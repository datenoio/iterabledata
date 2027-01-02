---
title: GPX Format
description: GPX waypoints, routes, and tracks in IterableData
---

# GPX Format

## Description

GPX (GPS Exchange Format) is an XML standard for waypoints, routes, and tracks used by GPS devices and mapping apps. IterableData reads GPX 1.0/1.1 and yields one coordinate record per `wpt`, `rtept`, or `trkpt`. It is **read-only** in this release.

## File Extensions

- `.gpx` — GPS Exchange Format files

## Implementation Details

### Reading

- Parses the GPX document with `lxml` (namespace-agnostic tag matching)
- Collects waypoints (`wpt`), route points (`rtept`), and track points (`trkpt`)
- Each record includes `lat`, `lon`, `point_type` (`waypoint` | `route` | `track`), plus optional fields (`ele`, `time`, `name`, `description`, …)
- Loads all points into memory; `totals()` returns the point count

### Writing

Writing is not supported. Export tracks as [GeoJSON](geojson.md) or [KML](kml.md) when you need writeable geospatial output.

### Key Features

- **Point types**: distinguishes waypoint, route, and track points
- **Optional metadata**: elevation, time, name, description, and common GPX child tags when present
- **Namespace tolerant**: works with typical GPX 1.0/1.1 namespaces

## Usage

```python
from iterable import open_iterable

with open_iterable("hike.gpx") as source:
    for pt in source:
        print(pt["point_type"], pt["lat"], pt["lon"], pt.get("ele"))
```

## Parameters

No format-specific `iterableargs`. Mode must be `"r"`.

## Installation

```bash
pip install 'iterabledata[xml]'
```

Requires `lxml`.

## Limitations

1. **Read-only**
2. **Memory**: all points are loaded before iteration
3. **Requires lxml**
4. Points without valid `lat`/`lon` are skipped

## Error Handling

- **ImportError**: missing `lxml` — install `iterabledata[xml]`
- **ValueError**: write mode (`mode != "r"`)
- **FormatParseError**: the file is truncated or is not XML. Use `on_error='skip'` or `'warn'` to get the points before the break
- **Extra end tag**: an end tag without a start tag, or whose start tag has a mistake (`<b k=1>x</b>`), raises `FormatParseError` if data is lost or in the wrong element because of it. See [XML](xml.md#common-errors).
- **Comments, unknown entities and unescaped `&`**: comments and processing instructions inside a record have no effect; an unknown entity such as `&nbsp;` and an unescaped `&` stay in the text as they are written. See [XML](xml.md#comments-and-entities).
- **I/O errors**: unreadable files raise standard I/O exceptions

## Related Formats

- [KML](kml.md) — Keyhole Markup Language
- [KMZ](kmz.md) — zipped KML
- [GeoJSON](geojson.md) — JSON geographic features
