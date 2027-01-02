from __future__ import annotations

import typing
from collections import defaultdict
from typing import Any

import lxml.etree as etree

from ..base import BaseCodec, BaseFileIterable
from ..helpers.geo import feature_parts
from ..helpers.xmlsec import parse_for_reader
from ..helpers.xmltext import child_elements, element_text, prefixed_name
from ..types import Row
from .xml import etree_to_dict


def extract_gml_coordinates(elem, ns):
    """Extract coordinates from GML geometry elements"""
    coords: list[Any] | None = None

    # Try different GML coordinate formats
    # GML 3.2 posList (GML 3.1 uses the same element in the http://www.opengis.net/gml namespace)
    pos_list = _find_gml_element(elem, "posList", ns)
    coords_str = element_text(pos_list, html_entities=True) if pos_list is not None else None
    if coords_str:
        parts = coords_str.split()
        coords = []
        for i in range(0, len(parts), 2):
            if i + 1 < len(parts):
                try:
                    lon = float(parts[i])
                    lat = float(parts[i + 1])
                    coords.append([lon, lat])
                except ValueError:
                    continue

    # GML 3.2 / 3.1 pos
    if coords is None:
        pos_elems = _find_gml_elements(elem, "pos", ns)
        if pos_elems:
            coords = []
            for pos_elem in pos_elems:
                pos_str = element_text(pos_elem, html_entities=True)
                if pos_str:
                    parts = pos_str.split()
                    if len(parts) >= 2:
                        try:
                            lon = float(parts[0])
                            lat = float(parts[1])
                            coords.append([lon, lat])
                        except ValueError:
                            continue

    # GML 2.0 coordinates
    if coords is None:
        coords_elem = elem.find(".//{http://www.opengis.net/gml}coordinates")
        coords_str = element_text(coords_elem, html_entities=True) if coords_elem is not None else None
        if coords_str:
            # Parse coordinates: "lon,lat lon,lat ..." or "lon,lat,alt lon,lat,alt ..."
            coords = []
            for coord_str in coords_str.split():
                parts = coord_str.split(",")
                if len(parts) >= 2:
                    try:
                        lon = float(parts[0])
                        lat = float(parts[1])
                        alt = float(parts[2]) if len(parts) > 2 else None
                        if alt is not None:
                            coords.append([lon, lat, alt])
                        else:
                            coords.append([lon, lat])
                    except ValueError:
                        continue

    return coords


_GML_GEOMETRY_TAGS = [
    "Point",
    "LineString",
    "Polygon",
    "MultiPoint",
    "MultiLineString",
    "MultiPolygon",
]

# Elements that are the geometry of a feature and not a property, unless they hold something else.
_GML_NON_PROPERTY_TAGS = _GML_GEOMETRY_TAGS + ["geometry", "geometryProperty", "boundedBy", "location"]

# What gml:location can have in place of a geometry: the name of a place.
_GML_PLACE_NAME_TAGS = ("LocationString", "LocationKeyWord")


def _holds_only_geometry(elem, name):
    """Whether an element named as in ``_GML_NON_PROPERTY_TAGS`` has a geometry, or nothing, and no other value.

    Application schemas use the same names for other values, such as ``<app:location>Berlin</app:location>``.
    """
    if (element_text(elem) or "").strip():
        return False
    if name in _GML_GEOMETRY_TAGS:
        return True
    for child in child_elements(elem):
        namespace, _, child_name = child.tag.rpartition("}")
        if child_name in _GML_PLACE_NAME_TAGS:
            return False
        if child_name not in _GML_GEOMETRY_TAGS and not namespace.startswith("{http://www.opengis.net/gml"):
            return False
    return True


def _extract_feature_properties(elem, prefix_strip=True):
    """Extract non-geometry child elements as GeoJSON feature properties.

    The values of elements with the same name are joined into a list, as :func:`etree_to_dict` does at the
    levels below. With ``prefix_strip=False`` the names at every level keep their namespace prefix,
    ``prefix:name``.
    """
    values = defaultdict(list)
    for child in child_elements(elem):
        child_tag = child.tag.rsplit("}", 1)[-1]
        # Skip geometry elements
        if child_tag in _GML_NON_PROPERTY_TAGS and _holds_only_geometry(child, child_tag):
            continue
        if not prefix_strip:
            child_tag = prefixed_name(child)
        if child_elements(child):
            # Nested structure. The white space of an indented file is not in it; other text is its "#text".
            values[child_tag].append(etree_to_dict(child, prefix_strip))
        else:
            text = element_text(child)
            values[child_tag].append(text.strip() if text else None)
    return {name: v[0] if len(v) == 1 else v for name, v in values.items()}


def _find_gml_element(elem, tag, ns):
    """Find a GML element by tag, trying GML 3.2 then GML 2.0 namespaces."""
    found = elem.find(f".//{{http://www.opengis.net/gml/3.2}}{tag}", ns)
    if found is None:
        found = elem.find(f".//{{http://www.opengis.net/gml}}{tag}")
    return found


def _find_gml_elements(elem, tag, ns):
    """Find all GML elements by tag, trying GML 3.2 then GML 2.0 namespaces."""
    found = elem.findall(f".//{{http://www.opengis.net/gml/3.2}}{tag}", ns)
    if not found:
        found = elem.findall(f".//{{http://www.opengis.net/gml}}{tag}")
    return found


def _find_geometry_element(elem, ns):
    """Locate the geometry element of a GML feature, or None."""
    # Try GML 3.2 geometryProperty
    geom_prop = elem.find(".//{http://www.opengis.net/gml/3.2}geometryProperty", ns)
    if geom_prop is None:
        geom_prop = elem.find(".//geometryProperty")

    if geom_prop is not None:
        return next(iter(child_elements(geom_prop)), None)

    # Try direct geometry elements
    for geom_tag in _GML_GEOMETRY_TAGS:
        geom_elem = _find_gml_element(elem, geom_tag, ns)
        if geom_elem is not None:
            return geom_elem
    return None


def _member_coordinates(geom_elem, member_tag, ns):
    """Collect coordinates of each member geometry (LineString/Polygon) of a multi-geometry."""
    multi_coords = []
    for member in _find_gml_elements(geom_elem, member_tag, ns):
        member_coords = extract_gml_coordinates(member, ns)
        if member_coords:
            multi_coords.append(member_coords)
    return multi_coords


def _build_geojson_geometry(geom_elem, geom_tag, coords, ns):
    """Build a GeoJSON geometry dict for a GML geometry element, or None."""
    if geom_tag == "Point":
        return {"type": "Point", "coordinates": coords[0] if coords else None}
    if geom_tag == "LineString":
        return {"type": "LineString", "coordinates": coords}
    if geom_tag == "Polygon":
        return {"type": "Polygon", "coordinates": [coords]}
    if geom_tag == "MultiPoint":
        return {"type": "MultiPoint", "coordinates": coords}
    if geom_tag == "MultiLineString":
        # GML MultiLineString has multiple LineString elements
        multi_coords = _member_coordinates(geom_elem, "LineString", ns)
        if multi_coords:
            return {"type": "MultiLineString", "coordinates": multi_coords}
    elif geom_tag == "MultiPolygon":
        # GML MultiPolygon has multiple Polygon elements
        multi_coords = _member_coordinates(geom_elem, "Polygon", ns)
        if multi_coords:
            return {"type": "MultiPolygon", "coordinates": [[poly_coords] for poly_coords in multi_coords]}
    return None


def gml_to_geojson(elem, ns, prefix_strip=True):
    """Convert GML feature to GeoJSON-like feature"""
    feature = {"type": "Feature", "properties": _extract_feature_properties(elem, prefix_strip), "geometry": None}

    # Extract geometry
    geom_elem = _find_geometry_element(elem, ns)

    if geom_elem is not None:
        geom_tag = geom_elem.tag.rsplit("}", 1)[-1]
        coords = extract_gml_coordinates(geom_elem, ns)

        if coords:
            feature["geometry"] = _build_geojson_geometry(geom_elem, geom_tag, coords, ns)

    return feature


def _pos_text(c):
    """Format a coordinate tuple as a GML pos string."""
    return f"{c[0]} {c[1]}" + (f" {c[2]}" if len(c) > 2 else "")


def _pos_list_text(coords):
    """Format a list of coordinates as a GML posList string."""
    return " ".join(_pos_text(c) for c in coords)


def _add_point_geometry(geom_prop, coords):
    point = etree.SubElement(geom_prop, "{http://www.opengis.net/gml/3.2}Point")
    pos = etree.SubElement(point, "{http://www.opengis.net/gml/3.2}pos")
    pos.text = _pos_text(coords)


def _add_linestring_geometry(geom_prop, coords):
    linestring = etree.SubElement(geom_prop, "{http://www.opengis.net/gml/3.2}LineString")
    pos_list = etree.SubElement(linestring, "{http://www.opengis.net/gml/3.2}posList")
    pos_list.text = _pos_list_text(coords)


def _add_polygon_geometry(geom_prop, coords):
    polygon = etree.SubElement(geom_prop, "{http://www.opengis.net/gml/3.2}Polygon")
    exterior = etree.SubElement(polygon, "{http://www.opengis.net/gml/3.2}exterior")
    linear_ring = etree.SubElement(exterior, "{http://www.opengis.net/gml/3.2}LinearRing")
    pos_list = etree.SubElement(linear_ring, "{http://www.opengis.net/gml/3.2}posList")
    outer_ring = coords[0] if isinstance(coords[0], list) and len(coords) > 0 else coords
    pos_list.text = _pos_list_text(outer_ring)


_GEOMETRY_WRITERS = {
    "Point": _add_point_geometry,
    "LineString": _add_linestring_geometry,
    "Polygon": _add_polygon_geometry,
}


def _add_geometry(feature, geometry):
    """Append a geometryProperty element for a GeoJSON-like geometry dict."""
    if not geometry:
        return
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates", [])
    geom_prop = etree.SubElement(feature, "{http://www.opengis.net/gml/3.2}geometryProperty")
    writer = _GEOMETRY_WRITERS.get(geom_type)
    if writer is not None and coords:
        writer(geom_prop, coords)


# Feature member elements, by local name: GML featureMember, WFS 2.0 member, GML 3 featureMembers.
MEMBER_NAMES = ("featureMember", "member", "featureMembers")


class GMLIterable(BaseFileIterable):
    datamode = "binary"

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode="r",
        prefix_strip: bool = True,
        feature_member: str | None = None,
        options: dict[str, Any] | None = None,
    ):
        if options is None:
            options = {}
        super().__init__(filename, stream, codec=codec, mode=mode, binary=True, encoding="utf8", options=options)
        # Standard factory path (open_iterable) passes prefix_strip via options
        self.prefix_strip = options.get("prefix_strip", prefix_strip)
        # ``tagname`` (the option XML-like formats share) or ``feature_member`` names the
        # member element; the defaults in MEMBER_NAMES are tried after it.
        self.feature_member = feature_member or options.get("feature_member") or "featureMember"
        self.tagname = options.get("tagname")
        self.reset()

    def reset(self):
        super().reset()
        self.features = []
        self.pos = 0

        if self.mode == "r":
            # Parse GML document
            root, incomplete = parse_for_reader(self, self.fobj)

            # Common GML namespaces
            ns = {"gml": "http://www.opengis.net/gml/3.2", "gml2": "http://www.opengis.net/gml"}
            for feature_elem in self._feature_elements(root) if root is not None else []:
                if feature_elem in incomplete:
                    continue
                feature = gml_to_geojson(feature_elem, ns, self.prefix_strip)
                if feature["geometry"] is not None or feature["properties"]:
                    self.features.append(feature)
            self.iterator = iter(self.features)

    @staticmethod
    def _local(name: Any) -> str:
        """Local part of ``prefix:name`` or ``{namespace}name``."""
        return str(name).rsplit("}", 1)[-1].rsplit(":", 1)[-1]

    def _member_names(self) -> list[str]:
        """Local names of feature member elements to look for, most specific first."""
        names = []
        for name in (self.tagname, self.feature_member):
            if name:
                local = self._local(name)
                if local not in names:
                    names.append(local)
        for name in MEMBER_NAMES:
            if name not in names:
                names.append(name)
        return names

    def _feature_elements(self, root: Any) -> list[Any]:
        """Feature elements of a feature collection.

        Members are matched by local name in any namespace: ``gml:featureMember`` (GML 2/3),
        ``wfs:member`` (WFS 2.0), a service's own ``app:featureMember``, and
        ``gml:featureMembers`` whose children are all features. Members nested inside an
        already found member (e.g. an attribute element named ``member``) are skipped.
        """
        for name in self._member_names():
            members = root.findall(f".//{{*}}{name}")
            if not members:
                continue
            found = set(members)
            top = [m for m in members if not any(a in found for a in m.iterancestors())]
            features = []
            wrapper = name in MEMBER_NAMES or name == self._local(self.feature_member)
            for member in top:
                children = [c for c in member if isinstance(c.tag, str)]
                if name == "featureMembers":
                    features.extend(children)
                elif wrapper and len(children) == 1:
                    features.append(children[0])
                else:
                    # ``tagname`` names the feature element itself (``hro:apotheken``).
                    features.append(member)
            return features
        # No member elements: look for feature elements directly
        for tag_name in ("feature", "Feature"):
            features = root.findall(f".//{{*}}{tag_name}")
            if features:
                return list(features)
        return []

    @staticmethod
    def id() -> str:
        return "gml"

    @staticmethod
    def is_flatonly() -> bool:
        return False

    @staticmethod
    def has_totals() -> bool:
        """Has totals indicator"""
        return True

    def totals(self):
        """Returns file totals"""
        if hasattr(self, "features"):
            return len(self.features)
        return 0

    def read(self, skip_empty: bool = True) -> dict:
        """Read single GML feature"""
        feature = next(self.iterator)
        self.pos += 1
        return feature

    def write(self, record: Row) -> None:
        """Write single GML feature"""
        # Apply validation hooks if configured
        if self._validation_hooks:
            validated = self._apply_validation_hooks(record)
            if validated is None:  # Skipped
                return  # Don't write invalid row
            record = validated

        properties, geometry = feature_parts(record, _GEOMETRY_WRITERS, "GML", self.filename)

        # Create featureMember element
        feature_member = etree.Element("{http://www.opengis.net/gml/3.2}featureMember")
        feature = etree.SubElement(feature_member, "{http://www.opengis.net/gml/3.2}Feature")

        # Add properties
        for key, value in properties.items():
            prop_elem = etree.SubElement(feature, key)
            if isinstance(value, dict):
                # Nested structure - simplified
                prop_elem.text = str(value)
            else:
                prop_elem.text = str(value) if value is not None else ""

        # Add geometry
        _add_geometry(feature, geometry)

        # Write to file
        if not hasattr(self, "root_written"):
            # Write GML header
            header = '<?xml version="1.0" encoding="UTF-8"?>\n<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2">\n'
            self.fobj.write(header.encode("utf-8") if self.binary else header)
            self.root_written = True

        etree.indent(feature_member, space="  ")
        xml_str = etree.tostring(feature_member, encoding="unicode", pretty_print=True) + "\n"
        self.fobj.write(xml_str.encode("utf-8") if self.binary else xml_str)
        self.pos += 1

    def write_bulk(self, records: list[Row]) -> None:
        """Write bulk GML features"""
        for record in records:
            self.write(record)

    def close(self):
        """Close file and write GML footer if writing"""
        if self.mode in ["w", "wr"] and hasattr(self, "root_written") and self.fobj is not None:
            footer = "</gml:FeatureCollection>\n"
            self.fobj.write(footer.encode("utf-8") if self.binary else footer)
        super().close()
