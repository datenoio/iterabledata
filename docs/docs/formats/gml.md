# GML Format

## Description

GML (Geography Markup Language) is an XML-based standard for encoding geographic information. It's an OGC (Open Geospatial Consortium) standard used for exchanging geographic data. GML supports complex geographic features with multiple geometry types.

## File Extensions

- `.gml` - GML files

## Implementation Details

### Reading

The GML implementation:
- Parses GML FeatureCollection elements
- Extracts featureMember elements
- Supports GML 2.0 and 3.2 namespaces
- Extracts geometry (Point, LineString, Polygon, MultiPoint, MultiLineString, MultiPolygon)
- Extracts feature properties
- Reads a property with nested elements as a nested dictionary, with its text, if any, in `#text`. The indentation
  of the file has no effect
- Joins properties with the same name in one feature into a list. See [Repeated properties](#repeated-properties)
- Converts to GeoJSON-like feature format
- Uses `lxml` library for XML parsing

#### Repeated properties

```xml
<app:Shop>
  <gml:name>G</gml:name>
  <app:name>A</app:name>
  <app:use>shop</app:use>
  <app:use>flat</app:use>
  <app:floor>1</app:floor>
</app:Shop>
```

has these properties:

```python
{'name': ['G', 'A'], 'use': ['shop', 'flat'], 'floor': '1'}
```

- The values are in the order of the document. An empty element is `None` in the list. The [XML](xml.md) reader
  gives the same lists.
- A property that occurs once is a single value, not a list. So the same property can be a list in one feature and
  a single value in another. Parquet has one type for each column: `convert()` raises `WriteError` for such a file,
  unless `is_flatten=True` writes the properties as text.
- `gml:name` and `app:name` are the same property with the default `prefix_strip=True`. With `False` they are two.
- Versions up to 1.3.0 kept only the last value, without an error.

#### Geometry elements

`geometry`, `geometryProperty`, `location`, `boundedBy` and the names of geometries, such as `Point`, are not
properties when they hold only a GML geometry or nothing. With any other content they are:

| Element | Properties |
| --- | --- |
| `<app:location><gml:Point>...</gml:Point></app:location>` | none; the point is the `geometry` of the feature |
| `<app:location>Berlin</app:location>` | `{'location': 'Berlin'}` |
| `<app:location><app:city>Berlin</app:city></app:location>` | `{'location': {'location': {'city': 'Berlin'}}}` |
| `<app:geometry>POINT(1 2)</app:geometry>` | `{'geometry': 'POINT(1 2)'}`; the text is not parsed |

Versions up to 1.3.0 left out all of them, without an error.

### Writing

Writing support:
- Writes GML FeatureCollection structure
- Converts GeoJSON-like features to GML
- Supports Point, LineString, Polygon geometries
- Uses GML 3.2 namespace
- Writes properties as feature attributes. A list or a nested dictionary is written as one text, such as
  `['shop', 'flat']`, not as elements
- Takes the other columns of a flat row with a `geometry` as its properties
- Raises `WriteError` for other geometry types, and for a record with neither `geometry` nor `properties`

### Key Features

- **OGC standard**: Official OGC standard for geographic data
- **Multiple geometries**: Supports Point, LineString, Polygon, MultiPoint, MultiLineString, MultiPolygon
- **Feature properties**: Extracts and writes feature attributes
- **Namespace support**: Handles GML 2.0 and 3.2 namespaces
- **Complex structures**: Supports nested geographic structures

## Usage

```python
from iterable import open_iterable

# Basic reading
with open_iterable('data.gml') as source:
    for feature in source:
        print(feature)  # Each feature is a dict with geometry and properties
        # feature['type'] == 'Feature'
        # feature['geometry'] contains geometry data
        # feature['properties'] contains attributes

# Writing
with open_iterable('output.gml', mode='w') as dest:
    feature = {
        'type': 'Feature',
        'geometry': {'type': 'Point', 'coordinates': [102.0, 0.5]},
        'properties': {
            'name': 'Location',
            'id': '1'
        }
    }
    dest.write(feature)
```

## Parameters

- `prefix_strip` (bool): Strip XML namespace prefixes from the names of properties (default: `True`).
  Application schemas often have elements that differ only in their namespace, such as `gml:name` and
  `app:name`. With `True` both are the property `name`, and their values are joined into a list.
  With `False` they are the two properties `gml:name` and `app:name`. Nested elements and their attributes keep their
  prefix too: `@xlink:href`. The prefix is the one in the document; see [XML](xml.md#namespace-prefixes).
  Writing such names to GML is not supported and raises `ValueError`.
- `feature_member` (str) or `tagname` (str): Name of the feature member element, with or without a
  prefix (`wfs:member`). Members are matched by local name in any namespace; after the given name,
  `featureMember` (GML 2/3, also in a service's own namespace such as `app:featureMember`), `member`
  (WFS 2.0 `wfs:member`) and `featureMembers` (whose children are all features) are tried.
  Parse errors are raised, not turned into an empty result.
- `encoding` (str): File encoding (default: `utf8`)

## Limitations

1. **lxml dependency**: Requires `lxml` package for XML parsing
2. **Memory usage**: All features are loaded into memory during reading
3. **GML complexity**: Full GML standard is very complex; this is a simplified implementation
4. **Coordinate systems**: Does not handle CRS (Coordinate Reference System) transformations

## Compression Support

GML files can be compressed with all supported codecs:
- GZip (`.gml.gz`)
- BZip2 (`.gml.bz2`)
- LZMA (`.gml.xz`)
- LZ4 (`.gml.lz4`)
- ZIP (`.gml.zip`)
- Brotli (`.gml.br`)
- ZStandard (`.gml.zst`)

## Use Cases

- **OGC workflows**: Working with OGC-compliant geographic data
- **GIS systems**: Exchanging data between GIS systems
- **Spatial data**: Processing spatial data in standard format
- **Government data**: Many government agencies use GML


## Error Handling

- **Missing dependency**: optional libraries raise `ImportError` with an install hint (`pip install 'iterabledata[<extra>]'` when an extra exists).
- **Write mode**: read-only formats raise `WriteNotSupportedError` or `ValueError` when opened with `mode="w"`.
- **Bad or unsupported input**: may raise `ValueError`, `OSError`, or library-specific errors.
- See [Troubleshooting](/getting-started/troubleshooting) for decoding, detection, and engine issues.
- **Truncated file**: a document that breaks off, for example after an interrupted download, raises `FormatParseError`. Use `on_error='skip'` or `'warn'` to get the records before the break.
- **Extra end tag**: an end tag without a start tag, or whose start tag has a mistake (`<b k=1>x</b>`), raises `FormatParseError` if data is lost or in the wrong element because of it. See [XML](xml.md#common-errors).
- **Comments, unknown entities and unescaped `&`**: comments and processing instructions inside a record have no effect; an unknown entity such as `&nbsp;` and an unescaped `&` stay in the text as they are written. See [XML](xml.md#comments-and-entities).

## Related Formats

- [KML](kml.md) - Keyhole Markup Language
- [GeoJSON](geojson.md) - JSON-based geographic format
- [Shapefile](shapefile.md) - ESRI Shapefile format
- [GeoPackage](geopackage.md) - SQLite-based geospatial format
- [XML](xml.md) - Base XML format
