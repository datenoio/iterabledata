import os

import pytest
from fixdata import FIXTURES
from optional_datatypes import require_datatype

GMLIterable = require_datatype("GMLIterable")

from lxml import etree  # noqa: E402

# Create fixture file if it doesn't exist
FIXTURE_FILE = "fixtures/2cols6rows.gml"


def setup_module():
    """Create fixture file if it doesn't exist"""
    if not os.path.exists(FIXTURE_FILE):
        # Create a simple GML file with features
        gml_content = """<?xml version="1.0" encoding="UTF-8"?>
<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2">
"""
        for i, record in enumerate(FIXTURES):
            gml_content += f"""  <gml:featureMember>
    <gml:Feature>
      <name>{record["name"]}</name>
      <id>{record["id"]}</id>
      <gml:geometryProperty>
        <gml:Point>
          <gml:pos>{i} {i}</gml:pos>
        </gml:Point>
      </gml:geometryProperty>
    </gml:Feature>
  </gml:featureMember>
"""
        gml_content += """</gml:FeatureCollection>"""

        os.makedirs(os.path.dirname(FIXTURE_FILE), exist_ok=True)
        with open(FIXTURE_FILE, "w", encoding="utf-8") as f:
            f.write(gml_content)


class TestGML:
    def test_id(self):
        datatype_id = GMLIterable.id()
        assert datatype_id == "gml"

    def test_flatonly(self):
        flag = GMLIterable.is_flatonly()
        assert not flag

    def test_openclose(self):
        iterable = GMLIterable(FIXTURE_FILE)
        iterable.close()

    def test_has_totals(self):
        iterable = GMLIterable(FIXTURE_FILE)
        assert GMLIterable.has_totals()
        total = iterable.totals()
        assert total == len(FIXTURES)
        iterable.close()

    def test_read(self):
        iterable = GMLIterable(FIXTURE_FILE)
        row = iterable.read()
        assert isinstance(row, dict)
        assert "type" in row
        assert row["type"] == "Feature"
        iterable.close()

    def test_read_all(self):
        iterable = GMLIterable(FIXTURE_FILE)
        n = 0
        for row in iterable:
            assert isinstance(row, dict)
            n += 1
        assert n == len(FIXTURES)
        iterable.close()

    def test_write_read(self):
        iterable = GMLIterable("testdata/2cols6rows_test.gml", mode="w")
        # Create features
        for i, record in enumerate(FIXTURES):
            feature = {"type": "Feature", "properties": record, "geometry": {"type": "Point", "coordinates": [i, i]}}
            iterable.write(feature)
        iterable.close()

        iterable = GMLIterable("testdata/2cols6rows_test.gml")
        n = 0
        for row in iterable:
            assert isinstance(row, dict)
            n += 1
        assert n == len(FIXTURES)
        iterable.close()


WFS2_GML = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0"
    xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:app="http://example.org/app">
  <wfs:member>
    <app:apotheke gml:id="a1"><app:name>Apotheke am Markt</app:name><app:plz>18055</app:plz>
      <app:geom><gml:Point srsName="EPSG:4326"><gml:pos>54.09 12.14</gml:pos></gml:Point></app:geom>
      <app:member>nested element that is not a feature member</app:member></app:apotheke>
  </wfs:member>
  <wfs:member>
    <app:apotheke gml:id="a2"><app:name>Linden-Apotheke</app:name><app:plz>18057</app:plz></app:apotheke>
  </wfs:member>
</wfs:FeatureCollection>
"""

SERVICE_NS_GML = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs"
    xmlns:gml="http://www.opengis.net/gml" xmlns:hro="https://geo.sv.rostock.de">
  <hro:featureMember><hro:apotheken gml:id="1"><hro:name>Apotheke am Markt</hro:name>
    <hro:geometry><gml:Point srsName="EPSG:25833"><gml:pos>312000 6000000</gml:pos></gml:Point></hro:geometry>
  </hro:apotheken></hro:featureMember>
  <hro:featureMember><hro:apotheken gml:id="2"><hro:name>Linden</hro:name></hro:apotheken></hro:featureMember>
</wfs:FeatureCollection>
"""

FEATURE_MEMBERS_GML = """<?xml version="1.0"?>
<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:app="urn:app">
  <gml:featureMembers>
    <app:School gml:id="s1"><app:name>A</app:name></app:School>
    <app:School gml:id="s2"><app:name>B</app:name></app:School>
  </gml:featureMembers>
</gml:FeatureCollection>
"""


def _read_gml(tmp_path, text, **iterableargs):
    from iterable.helpers.detect import open_iterable

    path = tmp_path / "features.gml"
    path.write_text(text, encoding="utf-8")
    with open_iterable(str(path), iterableargs=iterableargs) as source:
        return list(source)


def test_gml_wfs2_members(tmp_path):
    rows = _read_gml(tmp_path, WFS2_GML)
    assert [row["properties"]["name"] for row in rows] == ["Apotheke am Markt", "Linden-Apotheke"]
    assert rows[0]["geometry"] == {"type": "Point", "coordinates": [54.09, 12.14]}
    assert _read_gml(tmp_path, WFS2_GML, tagname="wfs:member") == rows
    assert _read_gml(tmp_path, WFS2_GML, feature_member="member") == rows


def test_gml_feature_member_in_a_service_namespace(tmp_path):
    rows = _read_gml(tmp_path, SERVICE_NS_GML)
    assert [row["properties"]["name"] for row in rows] == ["Apotheke am Markt", "Linden"]
    assert rows[0]["geometry"] == {"type": "Point", "coordinates": [312000.0, 6000000.0]}


def test_gml_tagname_naming_the_feature_element(tmp_path):
    rows = _read_gml(tmp_path, SERVICE_NS_GML, tagname="hro:apotheken")
    assert [row["properties"]["name"] for row in rows] == ["Apotheke am Markt", "Linden"]
    rows = _read_gml(tmp_path, WFS2_GML, tagname="app:apotheke")
    assert [row["properties"]["name"] for row in rows] == ["Apotheke am Markt", "Linden-Apotheke"]


def test_gml_feature_members_container(tmp_path):
    rows = _read_gml(tmp_path, FEATURE_MEMBERS_GML)
    assert [row["properties"]["name"] for row in rows] == ["A", "B"]


def test_gml_parse_errors_are_not_swallowed(tmp_path):
    from iterable.helpers.detect import open_iterable

    path = tmp_path / "empty.gml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(Exception, match="(?i)empty|document"):
        list(open_iterable(str(path)))


NESTED_GML = (
    '<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2"><gml:featureMember><F>'
    "<name>A</name><w><z>1</z><z>2</z></w><deep unit='m'><x><y>3</y></x></deep><empty/>"
    "<the_geom><gml:Point><gml:pos>1 2</gml:pos></gml:Point></the_geom>"
    "</F></gml:featureMember></gml:FeatureCollection>"
)


@pytest.mark.parametrize("space", ["", "  ", "\t"])
def test_gml_indentation_does_not_hide_nested_elements(tmp_path, space):
    root = etree.fromstring(NESTED_GML)
    etree.indent(root, space=space)
    text = etree.tostring(root, encoding="unicode")
    assert "<w>\n" in text
    expected = {
        "type": "Feature",
        "properties": {
            "name": "A",
            "w": {"w": {"z": ["1", "2"]}},
            "deep": {"deep": {"x": {"y": "3"}, "@unit": "m"}},
            "empty": None,
            "the_geom": {"the_geom": {"Point": {"pos": "1 2"}}},
        },
        "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
    }
    assert _read_gml(tmp_path, NESTED_GML) == [expected]
    assert _read_gml(tmp_path, text) == [expected]


@pytest.mark.parametrize(
    "element,value",
    [
        ("<w/>", None),
        ("<w></w>", None),
        # White space without child elements is an empty text, not a missing value.
        ("<w> </w>", ""),
        ("<w>\n  </w>", ""),
        ("<w>\n  a\n  </w>", "a"),
        # An element with both text and child elements keeps both.
        ("<w>a<z>1</z></w>", {"w": {"z": "1", "#text": "a"}}),
        ("<w>\n  a\n  <z>1</z>\n  </w>", {"w": {"z": "1", "#text": "a"}}),
        ("<w>\n  <!-- x -->\n  <z>1</z></w>", {"w": {"z": "1"}}),
    ],
)
def test_gml_property_with_white_space_or_text(tmp_path, element, value):
    (row,) = _read_gml(tmp_path, NESTED_GML.replace("<name>A</name>", element).replace("<w><z>1</z><z>2</z></w>", ""))
    assert row["properties"]["w"] == value


REPEATED_GML = (
    '<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:app="http://app/">'
    "<gml:featureMember><app:S>{}</app:S></gml:featureMember></gml:FeatureCollection>"
)


@pytest.mark.parametrize(
    "elements,stripped,kept",
    [
        (
            "<app:use>shop</app:use><app:use>flat</app:use>",
            {"use": ["shop", "flat"]},
            {"app:use": ["shop", "flat"]},
        ),
        # Equal values are kept too, and the elements do not have to be next to each other.
        (
            "<app:a>1</app:a><app:b>2</app:b><app:a>1</app:a><app:a>3</app:a>",
            {"a": ["1", "1", "3"], "b": "2"},
            {"app:a": ["1", "1", "3"], "app:b": "2"},
        ),
        # Names that differ only in their namespace are one property, unless the prefix is kept.
        (
            "<gml:name>G</gml:name><app:name>A</app:name>",
            {"name": ["G", "A"]},
            {"gml:name": "G", "app:name": "A"},
        ),
        # An empty element has a place in the list, also as the last one, which replaced the value before.
        (
            "<app:a/><app:a>1</app:a><app:a> </app:a><app:b>2</app:b><app:b/>",
            {"a": [None, "1", ""], "b": ["2", None]},
            {"app:a": [None, "1", ""], "app:b": ["2", None]},
        ),
        # Each nested value has the form of a single one.
        (
            "<app:w><app:z>1</app:z></app:w><app:w>t</app:w><app:w><app:z>2</app:z><app:z>3</app:z></app:w>",
            {"w": [{"w": {"z": "1"}}, "t", {"w": {"z": ["2", "3"]}}]},
            {"app:w": [{"app:w": {"app:z": "1"}}, "t", {"app:w": {"app:z": ["2", "3"]}}]},
        ),
        ("<app:a>1</app:a><app:b>2</app:b>", {"a": "1", "b": "2"}, {"app:a": "1", "app:b": "2"}),
    ],
)
def test_gml_repeated_properties_are_joined(tmp_path, elements, stripped, kept):
    text = REPEATED_GML.format(elements)
    for options, expected in (({}, stripped), ({"prefix_strip": True}, stripped), ({"prefix_strip": False}, kept)):
        (row,) = _read_gml(tmp_path, text, **options)
        assert row["properties"] == expected


def test_gml_repeated_properties_are_the_same_as_in_xml(tmp_path):
    from iterable.datatypes.xml import XMLIterable

    path = tmp_path / "data.xml"
    path.write_text(
        REPEATED_GML.format("<gml:name>G</gml:name><app:name>A</app:name><app:use>shop</app:use><app:use/>"),
        encoding="utf-8",
    )
    for prefix_strip in (True, False):
        with XMLIterable(str(path), tagname="S", prefix_strip=prefix_strip) as source:
            (expected,) = source
        (row,) = _read_gml(tmp_path, path.read_text(encoding="utf-8"), prefix_strip=prefix_strip)
        assert row["properties"] == expected


def test_gml_repeated_property_does_not_get_into_other_features(tmp_path):
    member = "</app:S></gml:featureMember><gml:featureMember><app:S>"
    text = REPEATED_GML.format(f"<app:use>shop</app:use><app:use>flat</app:use>{member}<app:use>x</app:use>")
    assert [row["properties"] for row in _read_gml(tmp_path, text)] == [{"use": ["shop", "flat"]}, {"use": "x"}]


POINT_GML = "<gml:Point><gml:pos>1 2</gml:pos></gml:Point>"


@pytest.mark.parametrize(
    "elements,properties,has_geometry",
    [
        # A value that is not a geometry is a property, also under a name that is used for geometries.
        ("<app:location>Berlin</app:location>", {"location": "Berlin"}, False),
        ("<app:location>\n  Berlin\n</app:location>", {"location": "Berlin"}, False),
        ("<app:location><app:city>B</app:city></app:location>", {"location": {"location": {"city": "B"}}}, False),
        ("<app:geometry>POINT(1 2)</app:geometry>", {"geometry": "POINT(1 2)"}, False),
        ("<app:geometryProperty>x</app:geometryProperty>", {"geometryProperty": "x"}, False),
        ("<app:boundedBy>x</app:boundedBy>", {"boundedBy": "x"}, False),
        ("<app:Point>north</app:Point>", {"Point": "north"}, False),
        (
            "<gml:location><gml:LocationString>B</gml:LocationString></gml:location>",
            {"location": {"location": {"LocationString": "B"}}},
            False,
        ),
        # With a geometry next to it, both are there.
        (f"<app:location>Berlin</app:location>{POINT_GML}", {"location": "Berlin"}, True),
        (
            f"<app:location>Berlin</app:location><app:location>{POINT_GML}</app:location>",
            {"location": "Berlin"},
            True,
        ),
        (
            f"<app:location><app:city>B</app:city>{POINT_GML}</app:location>",
            {"location": {"location": {"city": "B", "Point": {"pos": "1 2"}}}},
            True,
        ),
        # Only a geometry, or nothing: not a property.
        (f"<app:n>1</app:n><app:location>{POINT_GML}</app:location>", {"n": "1"}, True),
        (f"<app:n>1</app:n><app:location>\n  {POINT_GML}\n</app:location>", {"n": "1"}, True),
        (f"<app:n>1</app:n><app:geometry>{POINT_GML}</app:geometry>", {"n": "1"}, True),
        (f"<app:n>1</app:n><gml:geometryProperty>{POINT_GML}</gml:geometryProperty>", {"n": "1"}, True),
        (f"<app:n>1</app:n>{POINT_GML}", {"n": "1"}, True),
        ("<app:n>1</app:n><app:location/><app:geometry> </app:geometry>", {"n": "1"}, False),
        ("<app:n>1</app:n><geometryProperty><Point><pos>1 2</pos></Point></geometryProperty>", {"n": "1"}, False),
        ("<app:n>1</app:n><gml:boundedBy><gml:Null>unknown</gml:Null></gml:boundedBy>", {"n": "1"}, False),
        (
            "<app:n>1</app:n><gml:boundedBy><gml:Envelope><gml:lowerCorner>1 2</gml:lowerCorner>"
            "<gml:upperCorner>3 4</gml:upperCorner></gml:Envelope></gml:boundedBy>",
            {"n": "1"},
            False,
        ),
    ],
)
def test_gml_elements_named_as_geometry(tmp_path, elements, properties, has_geometry):
    (row,) = _read_gml(tmp_path, REPEATED_GML.format(elements))
    assert row["properties"] == properties
    assert row["geometry"] == ({"type": "Point", "coordinates": [1.0, 2.0]} if has_geometry else None)


def test_gml_location_keeps_its_prefix(tmp_path):
    (row,) = _read_gml(tmp_path, REPEATED_GML.format("<app:location>Berlin</app:location>"), prefix_strip=False)
    assert row["properties"] == {"app:location": "Berlin"}
