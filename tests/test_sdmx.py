"""Tests for the SDMX-ML and SDMX-JSON data message readers."""

import copy
import gzip
import io
import json
import math
import tracemalloc
import warnings
from importlib.util import find_spec
from pathlib import Path

import pytest

from iterable import open_iterable
from iterable.convert import convert
from iterable.datatypes.json import JSONIterable
from iterable.datatypes.sdmx import SDMXJSONIterable, _observation_value
from iterable.exceptions import FormatParseError, WriteNotSupportedError
from iterable.helpers.detect import detect_file_type

FIXTURES = Path(__file__).parent / "fixtures"
GENERIC = FIXTURES / "rates_generic.sdmx.xml"
SPECIFIC = FIXTURES / "rates_specific.sdmx.xml"
JSON = FIXTURES / "rates.sdmx.json"
CSV = FIXTURES / "rates_sdmx.csv"

needs_lxml = pytest.mark.skipif(find_spec("lxml") is None, reason="lxml is required for SDMX-ML")
SOURCES = [
    pytest.param(GENERIC, marks=needs_lxml, id="generic"),
    pytest.param(SPECIFIC, marks=needs_lxml, id="specific"),
    pytest.param(JSON, id="json"),
]

V21 = "http://www.sdmx.org/resources/sdmxml/schemas/v2_1"
V30 = "http://www.sdmx.org/resources/sdmxml/schemas/v3_0"


def read(source, **kwargs):
    with open_iterable(str(source), **kwargs) as iterable:
        return list(iterable)


def read_text(text, format_id, **options):
    stream = io.BytesIO(text.encode("utf-8"))
    with open_iterable(stream, format=format_id, iterableargs=options) as iterable:
        return list(iterable)


def specific(body, namespace=V21, header="", footer="", dataset=""):
    return (
        f'<m:StructureSpecificData xmlns:m="{namespace}/message" xmlns:c="{namespace}/common" '
        f'xmlns:f="{namespace}/message/footer" xmlns:ss="{namespace}/data/structurespecific">'
        f"<m:Header>{header}</m:Header><m:DataSet {dataset}>{body}</m:DataSet>{footer}</m:StructureSpecificData>"
    )


def generic(body, header="", dataset=""):
    return (
        f'<m:GenericData xmlns:m="{V21}/message" xmlns:g="{V21}/data/generic" xmlns:c="{V21}/common">'
        f"<m:Header>{header}</m:Header><m:DataSet {dataset}>{body}</m:DataSet></m:GenericData>"
    )


def specific_rows(body, **kwargs):
    options = kwargs.pop("options", {})
    return read_text(specific(body, **kwargs), "sdmx-ml", **options)


@pytest.fixture
def message():
    return json.loads(JSON.read_text(encoding="utf-8"))


def json_rows(document, **options):
    return read_text(json.dumps(document), "sdmx-json", **options)


class TestRecords:
    @pytest.mark.parametrize("source", SOURCES)
    def test_record(self, source):
        assert read(source)[1] == {
            "FREQ": "M",
            "CURRENCY": "USD",
            "TIME_PERIOD": "2026-12",
            "OBS_VALUE": 1.0752,
            "SOURCE": "Example",
            "TITLE": "US dollar/Euro",
            "UNIT_MULT": "0",
            "DECIMALS": "4",
            "OBS_STATUS": "P",
        }

    @pytest.mark.parametrize("source", SOURCES)
    def test_same_records_as_csv(self, source):
        expected = read(CSV)
        for row in expected:
            for name in ("STRUCTURE", "STRUCTURE_ID", "ACTION"):
                del row[name]
            row["OBS_VALUE"] = float(row["OBS_VALUE"]) if row["OBS_VALUE"] else None
        assert read(source) == expected

    @pytest.mark.parametrize("source", SOURCES)
    def test_value_types(self, source):
        rows = read(source)
        assert [row["OBS_VALUE"] for row in rows] == [1.1064, 1.0752, 100.0, None]
        assert isinstance(rows[2]["OBS_VALUE"], float)
        assert {row["UNIT_MULT"] for row in rows} == {"0"}

    @pytest.mark.parametrize("source", SOURCES)
    def test_reset_bulk_and_stream(self, source):
        rows = read(source)
        with open_iterable(str(source)) as iterable:
            assert iterable.read_bulk(3) == rows[:3]
            assert iterable.read_bulk(3) == rows[3:]
            assert iterable.read_bulk(3) == []
            iterable.reset()
            assert iterable.read() == rows[0]
        with open(source, "rb") as stream, open_iterable(stream) as iterable:
            assert list(iterable) == rows

    @pytest.mark.parametrize("source", SOURCES)
    def test_read_only(self, source, tmp_path):
        target = tmp_path / source.name
        with pytest.raises(WriteNotSupportedError):
            open_iterable(str(target), mode="w")
        assert not target.exists()
        with open_iterable(str(source)) as iterable:
            with pytest.raises(WriteNotSupportedError):
                iterable.write({})
            with pytest.raises(WriteNotSupportedError):
                iterable.write_bulk([{}])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.5", 1.5),
        ("100", 100.0),
        (100, 100.0),
        (-3, -3.0),
        (1.5, 1.5),
        ("1e20", 1e20),
        ("9007199254740992", 9007199254740992.0),
        ("9007199254740993", 9007199254740993),
        (9007199254740993, 9007199254740993),
        (10**400, 10**400),
        ("", None),
        (None, None),
        ("text", "text"),
        ("1_000", "1_000"),
        (True, True),
    ],
)
def test_observation_value(value, expected):
    result = _observation_value(value)
    assert result == expected
    assert type(result) is type(expected)


def test_missing_observation_value_is_nan():
    assert math.isnan(_observation_value("NaN"))


@needs_lxml
class TestML:
    def test_lowest_level_wins(self):
        def values(names, value):
            return "".join(f'<g:Value id="{name}" value="{value}"/>' for name in names)

        body = (
            f"<g:Attributes>{values('ABCD', 'dataset')}</g:Attributes>"
            f"<g:Group><g:GroupKey>{values(['CUR'], 'USD')}</g:GroupKey>"
            f"<g:Attributes>{values('BCD', 'group')}</g:Attributes></g:Group>"
            f"<g:Series><g:SeriesKey>{values(['CUR'], 'USD')}</g:SeriesKey>"
            f"<g:Attributes>{values('CD', 'series')}</g:Attributes>"
            f'<g:Obs><g:ObsDimension value="1"/><g:Attributes>{values("D", "obs")}</g:Attributes></g:Obs></g:Series>'
        )
        row = read_text(generic(body), "sdmx-ml")[0]
        assert {name: row[name] for name in "ABCD"} == {"A": "dataset", "B": "group", "C": "series", "D": "obs"}
        row = specific_rows(
            '<Group CUR="USD" B="group"/>'
            '<Series CUR="USD" C="series" D="series"><Obs TIME_PERIOD="1" D="obs"/></Series>',
            dataset='A="dataset" B="dataset" C="dataset" D="dataset"',
        )[0]
        assert {name: row[name] for name in "ABCD"} == {"A": "dataset", "B": "group", "C": "series", "D": "obs"}

    def test_group_applies_only_to_its_key(self):
        rows = specific_rows('<Group CUR="USD" T="t"/><Series CUR="USD"/><Series CUR="GBP"/>')
        assert rows == [{"CUR": "USD", "T": "t"}, {"CUR": "GBP"}]

    def test_missing_lxml(self, monkeypatch):
        monkeypatch.setattr("iterable.datatypes.sdmx.HAS_LXML", False)
        with pytest.raises(ImportError, match=r"pip install iterabledata\[xml\]"):
            read(GENERIC)
        assert len(read(JSON)) == 4

    def test_flat_data(self):
        assert specific_rows('<Obs CUR="USD" TIME_PERIOD="1" OBS_VALUE="2"/><Obs CUR="GBP" TIME_PERIOD="1"/>') == [
            {"CUR": "USD", "TIME_PERIOD": "1", "OBS_VALUE": 2.0},
            {"CUR": "GBP", "TIME_PERIOD": "1", "OBS_VALUE": None},
        ]
        body = (
            '<g:Obs><g:ObsKey><g:Value id="CUR" value="USD"/><g:Value id="TIME_PERIOD" value="1"/></g:ObsKey>'
            '<g:ObsValue value="2"/></g:Obs>'
        )
        assert read_text(generic(body), "sdmx-ml") == [{"CUR": "USD", "TIME_PERIOD": "1", "OBS_VALUE": 2.0}]

    def test_other_observation_dimension(self):
        header = (
            '<m:Structure structureID="A" dimensionAtObservation="TIME_PERIOD"/>'
            '<m:Structure structureID="B" dimensionAtObservation="CUR"/>'
        )
        body = (
            '<g:Series><g:SeriesKey><g:Value id="TIME_PERIOD" value="1"/></g:SeriesKey>'
            '<g:Obs><g:ObsDimension value="USD"/><g:ObsValue value="2"/></g:Obs></g:Series>'
        )
        rows = read_text(generic(body, header=header, dataset='structureRef="B"'), "sdmx-ml")
        assert rows == [{"TIME_PERIOD": "1", "CUR": "USD", "OBS_VALUE": 2.0}]

    def test_series_without_observations(self):
        assert specific_rows('<Group CUR="USD" T="t"/><Series CUR="USD" A="a"/><Series CUR="GBP"/>') == [
            {"CUR": "USD", "A": "a", "T": "t"},
            {"CUR": "GBP"},
        ]
        body = '<g:Series><g:SeriesKey><g:Value id="CUR" value="USD"/></g:SeriesKey></g:Series>'
        assert read_text(generic(body), "sdmx-ml") == [{"CUR": "USD"}]

    def test_group_with_observation_dimension(self):
        rows = specific_rows(
            '<Atts TIME_PERIOD="2" NOTE="n"/><Atts ALL="a"/>'
            '<Series CUR="USD"><Obs TIME_PERIOD="1"/><Obs TIME_PERIOD="2"/></Series>',
            namespace=V30,
        )
        assert [row.get("NOTE") for row in rows] == [None, "n"]
        assert [row["ALL"] for row in rows] == ["a", "a"]

    def test_group_type_is_not_a_component(self):
        body = '<Group type="Sibling" CUR="USD" T="t"/><Series CUR="USD"><Obs TIME_PERIOD="1"/></Series>'
        assert "type" not in specific_rows(body)[0]

    def test_group_after_series(self):
        body = '<Series CUR="USD"><Obs TIME_PERIOD="1"/></Series><Group CUR="USD" T="t"/>'
        with pytest.raises(FormatParseError, match="follow its observations"):
            specific_rows(body)

    def test_groups_do_not_leak_into_the_next_dataset(self):
        text = specific('<Group CUR="USD" T="t"/><Series CUR="USD"/>', dataset='A="a"').replace(
            "</m:DataSet>", '</m:DataSet><m:DataSet><Series CUR="USD"/></m:DataSet>'
        )
        assert read_text(text, "sdmx-ml") == [{"CUR": "USD", "T": "t", "A": "a"}, {"CUR": "USD"}]

    def test_properties_of_the_dataset(self):
        body = '<Series CUR="USD"/>'
        assert specific_rows(body, dataset='action="Information" structureRef="A" X="x"') == [{"CUR": "USD", "X": "x"}]

    def test_multiple_values(self):
        rows = specific_rows(
            '<Series CUR="USD"><Comp id="TITLE"><Value><c:Text xml:lang="en">a</c:Text><c:Text xml:lang="fr">b</c:Text>'
            "</Value></Comp><Comp id='SOURCE'><Value>X</Value><Value>Y</Value></Comp>"
            '<Obs TIME_PERIOD="1" OBS_VALUE="1"><Comp id="OBS_STATUS"><Value>A</Value></Comp></Obs>'
            '<Obs TIME_PERIOD="2"/></Series>',
            namespace=V30,
        )
        assert rows[0] == {
            "CUR": "USD",
            "TITLE": [{"en": "a", "fr": "b"}],
            "SOURCE": ["X", "Y"],
            "TIME_PERIOD": "1",
            "OBS_VALUE": 1.0,
            "OBS_STATUS": ["A"],
        }
        assert rows[1]["SOURCE"] == ["X", "Y"]
        assert "OBS_STATUS" not in rows[1]

    def test_truncated_file(self, tmp_path):
        content = GENERIC.read_bytes()
        path = tmp_path / "data.sdmx.xml"
        path.write_bytes(content[: content.index(b"</gen:Series>") + 20])
        with open_iterable(str(path)) as source:
            assert source.read()["TIME_PERIOD"] == "2026-11"
            assert source.read()["TIME_PERIOD"] == "2026-12"
            with pytest.raises(FormatParseError, match="incomplete or damaged"):
                source.read()
        assert len(read(path, iterableargs={"on_error": "skip"})) == 2
        path.write_bytes(b"")
        with pytest.raises(FormatParseError):
            read(path)

    @pytest.mark.parametrize(("severity", "body"), [("Error", '<Series CUR="USD"/>'), ("Information", "")])
    def test_service_error(self, severity, body):
        footer = (
            f'<f:Footer><f:Message code="413" severity="{severity}"><c:Text>Too  large</c:Text></f:Message></f:Footer>'
        )
        with pytest.raises(FormatParseError, match=f"{severity} 413: Too large"):
            specific_rows(body, footer=footer)

    def test_service_warning(self):
        footer = '<f:Footer><f:Message code="1" severity="Warning"><c:Text>Partial</c:Text></f:Message></f:Footer>'
        with pytest.warns(UserWarning, match="Warning 1: Partial") as caught:
            assert specific_rows('<Series CUR="USD"/>', footer=footer) == [{"CUR": "USD"}]
        assert caught[0].filename == __file__

    def test_empty_dataset(self):
        assert specific_rows("") == []

    def test_deleted_data(self):
        body = '<Series CUR="USD"><Obs TIME_PERIOD="1"/></Series>'
        for kwargs in ({"dataset": 'ss:action="Delete"'}, {"header": "<m:DataSetAction>Delete</m:DataSetAction>"}):
            with pytest.raises(FormatParseError, match="include_action"):
                specific_rows(body, **kwargs)
            rows = specific_rows(body, options={"include_action": True}, **kwargs)
            assert rows == [{"ACTION": "Delete", "CUR": "USD", "TIME_PERIOD": "1", "OBS_VALUE": None}]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (f'<m:Structure xmlns:m="{V21}/message"/>', "SDMX structure message"),
            (f'<m:GenericMetadata xmlns:m="{V21}/message"/>', "SDMX metadata message"),
            (f'<m:Error xmlns:m="{V21}/message"><m:ErrorMessage>No data</m:ErrorMessage></m:Error>', "error.*No data"),
            ('<m:CompactData xmlns:m="http://www.SDMX.org/resources/SDMXML/schemas/v2_0/message"/>', "SDMX-ML 2.0"),
            ("<Fault><text>Too big</text></Fault>", "'Fault' is not an SDMX message: Too big"),
        ],
    )
    def test_other_messages(self, text, expected):
        with pytest.raises(FormatParseError, match=expected):
            read_text(text, "sdmx-ml")

    def test_entities_are_not_expanded(self, tmp_path):
        (tmp_path / "secret.txt").write_text("secret")
        text = f'<!DOCTYPE x [<!ENTITY e SYSTEM "file://{tmp_path}/secret.txt">]>' + specific(
            '<Series CUR="USD"><Comp id="T"><Value>&e;</Value></Comp></Series>', namespace=V30
        )
        assert "secret" not in str(read_text(text, "sdmx-ml"))

    def test_memory_does_not_grow(self, tmp_path):
        def peak(series):
            path = tmp_path / f"{series}.sdmx.xml"
            observations = "".join(f'<Obs TIME_PERIOD="{i}" OBS_VALUE="{i}"/>' for i in range(50))
            path.write_text(specific("".join(f'<Series CUR="{i}">{observations}</Series>' for i in range(series))))
            with open_iterable(str(path)) as source:
                tracemalloc.start()
                assert sum(1 for _ in source) == series * 50
                result = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
            return result

        assert peak(1000) < peak(50) * 2


class TestJSON:
    def test_attribute_defaults(self, message):
        series = message["data"]["dataSets"][0]["series"]
        series["0:0"]["attributes"] = [0, None]
        series["0:1"].pop("attributes")
        rows = json_rows(message)
        assert [row["DECIMALS"] for row in rows] == [None, None, "5", "5"]
        assert rows[2]["UNIT_MULT"] is None

    def test_group_attribute_default(self, message):
        message["data"]["structures"][0]["attributes"]["dimensionGroup"][0]["default"] = "Other"
        message["data"]["dataSets"][0]["dimensionGroupAttributes"] = {":0:": ["US dollar/Euro"], ":1:": [None]}
        assert [row["TITLE"] for row in json_rows(message)] == ["US dollar/Euro"] * 2 + ["Other"] * 2

    def test_unused_dimensions_as_tilde(self, message):
        message["data"]["dataSets"][0]["dimensionGroupAttributes"] = {"~:0:1": ["December"]}
        assert [row["TITLE"] for row in json_rows(message)] == [None, "December", None, None]

    def test_declared_components_are_in_every_record(self, message):
        message["data"]["structures"][0]["attributes"]["observation"].append({"id": "NOTE", "values": []})
        assert {row["NOTE"] for row in json_rows(message)} == {None}

    def test_layouts(self, message):
        expected = json_rows(message)
        structure = message["data"]["structures"][0]
        dataset = message["data"]["dataSets"][0]

        def variant(change):
            document = copy.deepcopy(message)
            change(document["data"]["structures"][0], document["data"]["dataSets"][0])
            return document

        def flat(structure, dataset):
            dimensions = structure["dimensions"]
            dimensions["observation"] = dimensions.pop("series") + dimensions["observation"]
            attributes = structure["attributes"]
            attributes["observation"] = attributes.pop("series") + attributes["observation"]
            dataset["observations"] = {
                f"{key}:{period}": [values[0], *(series["attributes"] + [1])[:2], values[1]]
                for key, series in dataset.pop("series").items()
                for period, values in series["observations"].items()
            }

        def cross_section(structure, dataset):
            dimensions = structure["dimensions"]
            freq, currency = dimensions["series"]
            time = dimensions["observation"][0]
            dimensions.update(dataSet=[freq], series=[time], observation=[currency])
            attributes = structure["attributes"]
            attributes["observation"] = attributes.pop("series") + attributes["observation"]
            cells = {}
            for key, series in dataset["series"].items():
                for period, values in series["observations"].items():
                    row = [values[0], *(series["attributes"] + [1])[:2], values[1]]
                    cells.setdefault(period, {"observations": {}})["observations"][key.split(":")[1]] = row
            dataset["series"] = cells
            # data set, series, observation: FREQ, TIME_PERIOD, CURRENCY
            dataset["dimensionGroupAttributes"] = {"::0": ["US dollar/Euro"], "::1": ["Pound sterling/Euro"]}

        def order(rows):
            return sorted(rows, key=lambda row: (row["CURRENCY"], row["TIME_PERIOD"]))

        assert order(json_rows(variant(flat))) == order(expected)
        assert order(json_rows(variant(cross_section))) == order(expected)
        # Flat observations next to data sets that use series
        document = copy.deepcopy(message)
        document["data"]["dataSets"] = [{"structure": 0, "observations": {"0:1:0": [5]}}]
        row = json_rows(document)[0]
        assert (row["CURRENCY"], row["TIME_PERIOD"], row["OBS_VALUE"], row["DECIMALS"]) == ("GBP", "2026-11", 5.0, "5")
        # The structure before the data
        reverse = {"data": dict(reversed(message["data"].items()))}
        assert next(iter(reverse["data"])) == "structures"
        assert json_rows(reverse) == expected
        # Versions 1.0: one structure, without ``data`` in the early form
        assert json_rows({"data": {"dataSets": [dataset], "structure": structure}}) == expected
        header = {"id": "1", "prepared": "2027-01-01", "sender": {"id": "X"}}
        assert json_rows({"header": header, "structure": structure, "dataSets": [dataset]}) == expected

    def test_values_of_the_structure(self, message):
        components = message["data"]["structures"][0]["attributes"]["series"]
        components[0]["values"] = [{"name": "Only a name"}, None]
        components[1] = {"id": "NOTES", "values": [{"values": ["a", "b"]}, {"value": {"en": "text"}}]}
        series = message["data"]["dataSets"][0]["series"]
        series["0:0"]["attributes"] = [0, [0, 1]]
        series["0:1"]["attributes"] = [1, "direct"]
        rows = json_rows(message)
        assert (rows[0]["UNIT_MULT"], rows[0]["NOTES"]) == ("Only a name", [["a", "b"], {"en": "text"}])
        assert (rows[2]["UNIT_MULT"], rows[2]["NOTES"]) == (None, "direct")

    def test_several_measures(self, message):
        message["data"]["structures"][0]["measures"]["observation"].append({"id": "COUNT"})
        for series in message["data"]["dataSets"][0]["series"].values():
            for values in series["observations"].values():
                values.insert(1, 7)
        row = json_rows(message)[0]
        assert (row["OBS_VALUE"], row["COUNT"], row["OBS_STATUS"]) == (1.1064, 7, "A")

    def test_series_without_observations(self, message):
        message["data"]["dataSets"][0]["series"] = {"0:1": {"attributes": [0]}}
        assert json_rows(message) == [
            {
                "FREQ": "M",
                "CURRENCY": "GBP",
                "TIME_PERIOD": None,
                "OBS_VALUE": None,
                "SOURCE": "Example",
                "TITLE": "Pound sterling/Euro",
                "UNIT_MULT": "0",
                "DECIMALS": "5",
                "OBS_STATUS": None,
            }
        ]

    def test_deleted_data(self, message):
        message["data"]["dataSets"].append(
            {"structure": 0, "action": "Delete", "series": {"0:0": {"observations": {"0": []}}}}
        )
        with pytest.raises(FormatParseError, match="include_action"):
            json_rows(message)
        rows = json_rows(message, include_action=True)
        assert [row["ACTION"] for row in rows] == ["Replace"] * 4 + ["Delete"]

    @pytest.mark.parametrize(
        "change",
        [
            lambda series: series["0:0"]["observations"].update({"5": [1, 0]}),
            lambda series: series["0:0"]["observations"].update({"-1": [1, 0]}),
            lambda series: series["0:0"]["observations"].update({"0:0": [1, 0]}),
            lambda series: series["0:0"]["observations"].update({"0": [1, 9]}),
            lambda series: series.update({"0": {}}),
        ],
    )
    def test_data_does_not_match_structure(self, message, change):
        change(message["data"]["dataSets"][0]["series"])
        with pytest.raises(FormatParseError, match="incomplete or damaged"):
            json_rows(message)

    def test_truncated_file(self):
        text = JSON.read_text(encoding="utf-8")
        for part in (text[: len(text) // 2], ""):
            with pytest.raises(FormatParseError):
                read_text(part, "sdmx-json")

    def test_service_messages(self, message):
        errors = [{"code": 413, "title": "Too large"}, "Plain text"]
        with pytest.raises(FormatParseError, match="413 Too large; Plain text"):
            json_rows({"meta": {}, "errors": errors})
        with pytest.warns(UserWarning, match="413 Too large; Plain text"):
            assert len(json_rows({**message, "errors": errors})) == 4

    @pytest.mark.parametrize(
        ("document", "expected"),
        [
            ({"data": {"codelists": []}}, "structure message"),
            ({"data": {"metadataSets": []}}, "metadata message"),
            ({"a": 1}, "no 'dataSets'"),
            ([1], "not an object"),
        ],
    )
    def test_other_messages(self, document, expected):
        with pytest.raises(FormatParseError, match=expected):
            json_rows(document)

    def test_no_data(self, message):
        message["data"]["dataSets"] = []
        assert json_rows(message) == []

    def test_byte_order_mark(self, tmp_path):
        path = tmp_path / "bom.sdmx.json"
        path.write_bytes(b"\xef\xbb\xbf" + JSON.read_bytes())
        assert len(read(path)) == 4


def reader_of(path, **kwargs):
    with open_iterable(str(path), **kwargs) as source:
        return source.id()


class TestDetection:
    @needs_lxml
    @pytest.mark.parametrize("name", ["data.xml", "data.xml.gz", "data.sdmx.xml.gz", "DATA.XML", "data", "data.bin"])
    @pytest.mark.parametrize("source", [GENERIC, SPECIFIC], ids=["generic", "specific"])
    def test_ml_file(self, source, name, tmp_path):
        content = source.read_bytes()
        path = tmp_path / name
        path.write_bytes(gzip.compress(content) if name.endswith(".gz") else content)
        assert reader_of(path) == "sdmx-ml"
        assert read(path) == read(source)

    @needs_lxml
    @pytest.mark.parametrize("name", ["data.xml", "data.xml.gz"])
    def test_tag_name_selects_the_xml_reader(self, name, tmp_path):
        content = SPECIFIC.read_bytes()
        path = tmp_path / name
        path.write_bytes(gzip.compress(content) if name.endswith(".gz") else content)
        assert reader_of(path, iterableargs={"tagname": "Obs"}) == "xml"
        assert len(read(path, iterableargs={"tagname": "Obs"})) == 4
        assert reader_of(path, format="xml") == "xml"

    @needs_lxml
    @pytest.mark.parametrize(
        "text",
        [
            '<DataSet xmlns="http://example.com/"><Series/></DataSet>',
            f'<root><m:GenericData xmlns:m="{V21}/message"/></root>',
            f"<root note='{V21}'/>",
            "<a>1,2\n3,4\n5,6</a>",
            "a,b\n1,2\n",
        ],
    )
    def test_other_xml_files(self, text, tmp_path):
        path = tmp_path / "data.xml"
        path.write_text(text)
        assert reader_of(path) == "xml"

    def test_json_files(self, tmp_path):
        content = JSON.read_bytes()
        for name in ("data.json", "data.sdmx.json", "data", "data.sdmx.json.gz"):
            (tmp_path / name).write_bytes(gzip.compress(content) if name.endswith(".gz") else content)
        with open_iterable(str(tmp_path / "data.json")) as source:
            assert type(source) is JSONIterable
        for name in ("data.sdmx.json", "data", "data.sdmx.json.gz"):
            assert reader_of(tmp_path / name) == "sdmx-json"
        assert reader_of(tmp_path / "data.json", format="sdmx-json") == "sdmx-json"

    @pytest.mark.parametrize("schema", [True, False])
    @pytest.mark.parametrize("size", [10, 5000])
    @pytest.mark.parametrize("early", [True, False])
    def test_json_content(self, message, schema, size, early):
        message["data"]["dataSets"][0]["annotations"] = list(range(size))
        if not schema:
            del message["$schema"]
        if early:
            message = {"header": message["meta"], "dataSets": message["data"]["dataSets"], "structure": {}}
        content = io.BytesIO(json.dumps(message).encode())
        assert detect_file_type("data", fileobj=content)["datatype"] is SDMXJSONIterable

    @pytest.mark.parametrize("size", [10, 5000])
    def test_other_json_content(self, size):
        padding = list(range(size))
        meta = {"id": "1", "prepared": "x", "sender": {}}
        for document in (
            {"result": {"dataSets": [1], "structure": {}}, "padding": padding},
            {"dataSets": [1], "padding": padding},
            {"header": {"id": 1}, "dataSets": padding, "structure": 1} if size > 10 else {"dataSets": 1},
            {"meta": meta, "data": {"codelists": padding}},
            {"meta": meta, "items": padding},
        ):
            content = io.BytesIO(json.dumps(document).encode())
            assert detect_file_type("data", fileobj=content)["datatype"] is not SDMXJSONIterable

    def test_compressed_vcard_is_still_a_vcard(self, tmp_path):
        pytest.importorskip("vobject")
        path = tmp_path / "contact.vcf.gz"
        path.write_bytes(gzip.compress(b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:A B\r\nN:B;A;;;\r\nEND:VCARD\r\n"))
        assert reader_of(path) == "vcf"


class TestConvert:
    @pytest.mark.parametrize("source", SOURCES)
    @pytest.mark.parametrize("target", ["out.csv", "out.jsonl", "out.parquet"])
    def test_convert(self, source, target, tmp_path):
        if target.endswith("parquet"):
            pytest.importorskip("pyarrow")
        path = tmp_path / target
        convert(str(source), str(path))
        rows = read(path)
        assert len(rows) == 4
        assert float(rows[2]["OBS_VALUE"]) == 100.0
        assert rows[3]["OBS_VALUE"] in (None, "")
        assert rows[1]["TITLE"] == "US dollar/Euro"

    @needs_lxml
    def test_late_attribute(self, tmp_path):
        observations = "".join(f'<Obs TIME_PERIOD="{i}"/>' for i in range(1200)) + '<Obs TIME_PERIOD="x" FLAG="p"/>'
        source = tmp_path / "late.xml"
        source.write_text(specific(f"<Series>{observations}</Series>"))
        with pytest.raises(Exception, match="scan_limit"):
            convert(str(source), str(tmp_path / "late.csv"))
        convert(str(source), str(tmp_path / "late.jsonl"))
        assert read(tmp_path / "late.jsonl")[-1]["FLAG"] == "p"


def test_no_warnings_for_complete_messages():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert len(read(JSON)) == 4
