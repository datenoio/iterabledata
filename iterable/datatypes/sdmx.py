"""SDMX data message readers: SDMX-ML (XML) and SDMX-JSON.

An SDMX message stores a value once, at the highest possible level: data set, group, series or
observation. Both readers combine the levels and yield one flat record per observation, with the
codes from the file::

    {"FREQ": "M", "CURRENCY": "USD", "TIME_PERIOD": "2026-12", "OBS_VALUE": 1.0752, "OBS_STATUS": "A"}

If an attribute has values at several levels, the lowest level wins. A series without observations
gives one record with its key and attributes.

Read-only. Format ids: ``sdmx-ml`` (requires lxml) and ``sdmx-json``. SDMX-CSV is read by the CSV reader.
"""

from __future__ import annotations

import itertools
import json
import re
import typing
import warnings
from collections.abc import Iterable, Iterator
from typing import Any

from ..base import BaseCodec, BaseFileIterable
from ..exceptions import FormatParseError, WriteNotSupportedError
from ..helpers.xmlsec import safe_iterparse
from ..types import Row

try:
    from lxml import etree

    HAS_LXML = True
except ImportError:
    HAS_LXML = False

_IMPORT_ERROR = "SDMX-ML support requires 'lxml'. Install with: pip install iterabledata[xml]"

TIME_PERIOD = "TIME_PERIOD"
OBS_VALUE = "OBS_VALUE"
ACTION = "ACTION"

_NAMESPACE = re.compile(r"sdmx\.org/resources/sdmxml/schemas/v(\d+)_(\d+)", re.IGNORECASE)
_GENERIC_ROOTS = frozenset({"GenericData", "GenericTimeSeriesData"})
_STRUCTURE_SPECIFIC_ROOTS = frozenset({"StructureSpecificData", "StructureSpecificTimeSeriesData"})
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
# Attributes that describe a structure-specific data set. The standard puts them in a namespace, but
# some services write them without one, where the values of components are.
_DATASET_PROPERTIES = frozenset(
    {
        "action",
        "dataScope",
        "publicationPeriod",
        "publicationYear",
        "reportingBeginDate",
        "reportingEndDate",
        "setID",
        "structureRef",
        "validFromDate",
        "validToDate",
    }
)
_STRUCTURE_KEYS = ("dataStructures", "dataflows", "codelists", "conceptSchemes", "categorySchemes", "agencySchemes")
_MAX_EXACT_FLOAT = 2**53


class _MessageError(Exception):
    """The message cannot be returned as data, whatever the ``on_error`` policy is."""


def _observation_value(value: Any) -> Any:
    """Return a numeric value as ``float``, or as ``int`` if a float cannot hold it. Other values are kept."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)) or (isinstance(value, str) and "_" in value):
        return value
    try:
        number = float(value)
        if abs(number) < _MAX_EXACT_FLOAT or number != number:
            return number
        exact = int(value)
    except OverflowError:
        return value
    except ValueError:
        # Text, or a large number with an exponent or decimals
        try:
            return float(value)
        except ValueError:
            return value
    return number if int(number) == exact else exact


class _Groups:
    """Attributes that apply to all observations with the same values of some dimensions."""

    def __init__(self) -> None:
        # Group attributes by the values of the key, for each combination of key names
        self._index: dict[tuple[str, ...], dict[tuple[str, ...], Row]] = {}

    @staticmethod
    def _key(row: Row, names: tuple[str, ...]) -> tuple[str, ...]:
        # Values can be lists if a component with the same name is not a dimension
        return tuple(str(row.get(name)) for name in names)

    def add(self, key: Row, attributes: Row) -> None:
        """Add the attributes of the observations that have all values of ``key``."""
        names = tuple(sorted(key))
        self._index.setdefault(names, {}).setdefault(self._key(key, names), {}).update(attributes)

    def matching(self, row: Row) -> Iterator[Row]:
        """Yield the attributes of each group that the record belongs to."""
        for names, groups in self._index.items():
            attributes = groups.get(self._key(row, names))
            if attributes:
                yield attributes


class _SDMXIterable(BaseFileIterable):
    """Common parts of the SDMX readers."""

    datamode = "binary"
    # Option: add the column ACTION with the action of the data set. Without it, data sets with the
    # action "Delete" raise an error.
    include_action = False
    _syntax_errors: tuple[type[Exception], ...] = ()

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        options: dict[str, Any] | None = None,
    ):
        if mode not in ("r", "rb"):
            raise WriteNotSupportedError(self.id(), "SDMX is read-only")
        super().__init__(
            filename=filename,
            stream=stream,
            codec=codec,
            binary=True,
            mode="r",
            encoding="utf8",
            options={} if options is None else options,
        )
        self.reset()

    def reset(self) -> None:
        """Start again with the first record."""
        super().reset()
        self.pos = 0
        self._records = self._iter_records()

    def _iter_records(self) -> Iterator[Row]:
        raise NotImplementedError

    def read(self, skip_empty: bool = True) -> Row:
        """Read one observation."""
        try:
            row = next(self._records)
        except _MessageError as e:
            raise FormatParseError(format_id=self.id(), message=str(e), filename=self.filename) from e
        except self._syntax_errors as e:
            self._handle_parse_failure("The document is incomplete or damaged", cause=e, row_number=self.pos + 1)
            raise StopIteration from None
        self.pos += 1
        return row

    def _check_action(self, action: str | None) -> None:
        if action is not None and action.lower() == "delete" and not self.include_action:
            raise _MessageError(
                "The message has data that is marked for deletion. Pass iterableargs={'include_action': True} "
                "to read all data with the column ACTION"
            )

    def _report_service_messages(self, messages: list[str], failed: bool) -> None:
        """Raise an error with the messages of the service, or give a warning if the data is usable."""
        if not messages:
            return
        text = "; ".join(messages)
        if failed:
            raise _MessageError(f"The service reports an error: {text}")
        warnings.warn(
            f"Message of the service in {self.filename or 'the SDMX data'}: {text}", UserWarning, stacklevel=5
        )

    def write(self, record: Row) -> None:
        """Raise an error: SDMX is read-only."""
        raise WriteNotSupportedError(self.id(), "SDMX is read-only")

    def write_bulk(self, records: list[Row]) -> None:
        """Raise an error: SDMX is read-only."""
        raise WriteNotSupportedError(self.id(), "SDMX is read-only")


def _local(tag: Any) -> str:
    """Name of an element or attribute without its namespace; empty for comments."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _text(element: Any) -> str:
    """All text below an element, with single spaces."""
    return " ".join(" ".join(element.itertext()).split())


def _generic_values(element: Any) -> Row:
    """Components of a generic message: ``<Value id="FREQ" value="M"/>``."""
    return {child.get("id"): child.get("value") for child in element if _local(child.tag) == "Value"}


def _multiple_values(component: Any) -> list[Any]:
    """Values of a ``Comp`` element. Translated texts are dictionaries with the language as the key."""
    values: list[Any] = []
    for value in component:
        if _local(value.tag) == "Value":
            texts = {
                text.get(_XML_LANG, "en"): "".join(text.itertext())
                for text in value
                if _local(text.tag) in ("Text", "StructuredText")
            }
            values.append(texts or value.text)
    return values


def _specific_values(element: Any) -> Row:
    """Components of a structure-specific element: XML attributes without namespace, and ``Comp`` elements."""
    values: Row = {name: value for name, value in element.attrib.items() if not name.startswith("{")}
    for child in element:
        if _local(child.tag) == "Comp":
            values[child.get("id")] = _multiple_values(child)
    return values


def _release(element: Any) -> None:
    """Free an element that has been read, and the elements before it."""
    element.clear()
    parent = element.getparent()
    while element.getprevious() is not None:
        del parent[0]


class _MLMessage:
    """State of an SDMX-ML data message while it is streamed."""

    def __init__(self, generic: bool, check_action: typing.Callable[[str | None], None], include_action: bool) -> None:
        self.generic = generic
        self.service_messages: list[str] = []
        self.failed = False
        self.rows = 0
        self._check_action = check_action
        self._include_action = include_action
        self._header_action: str | None = None
        # Dimension of the observations by structure id, from the header
        self._dimensions: dict[str | None, str] = {}
        self._handlers: dict[str, typing.Callable[[Any], Row | None]] = {
            "Obs": self._end_observation,
            "Series": self._end_series,
            "SeriesKey": self._end_series_key,
            "Attributes": self._end_attributes,
            "Comp": self._end_component,
            "Group": self._end_group,
            "Atts": self._end_group,
            "DataSetAction": self._end_header_action,
            "Message": self._end_service_message,
        }
        self._start_level()

    def _start_level(self) -> None:
        """Forget the values of the previous data set."""
        self._dataset: Row = {}
        self._groups = _Groups()
        # Structure-specific groups, until the first record shows which of their values are the key
        self._open_groups: list[Row] = []
        self._dataset_rows = 0
        self._dimension = TIME_PERIOD
        self._action: str | None = None
        self._start_series({})

    def _start_series(self, values: Row) -> None:
        self._series: Row = values
        self._series_attributes: Row = {}
        self._series_rows = 0

    def start(self, element: Any) -> None:
        """Handle the start of an element. Its XML attributes are known, its content is not."""
        name = _local(element.tag)
        if name == "Series":
            self._start_series({} if self.generic else _specific_values(element))
        elif name == "DataSet":
            self._start_dataset(element)
        elif name == "Structure" and element.get("dimensionAtObservation"):
            self._dimensions[element.get("structureID")] = element.get("dimensionAtObservation")

    def end(self, element: Any) -> Row | None:
        """Handle the end of an element. Returns a record if the element completes one."""
        handler = self._handlers.get(_local(element.tag))
        return None if handler is None else handler(element)

    def _start_dataset(self, element: Any) -> None:
        self._start_level()
        properties = {_local(name): value for name, value in element.attrib.items()}
        self._action = properties.get("action", self._header_action)
        self._check_action(self._action)
        default = next(iter(self._dimensions.values()), TIME_PERIOD)
        self._dimension = self._dimensions.get(properties.get("structureRef"), default)
        if not self.generic:
            values = _specific_values(element)
            self._dataset = {name: value for name, value in values.items() if name not in _DATASET_PROPERTIES}

    def _end_header_action(self, element: Any) -> None:
        self._header_action = element.text

    def _end_series_key(self, element: Any) -> None:
        self._series = _generic_values(element)

    def _end_attributes(self, element: Any) -> None:
        """Attributes of a generic series or data set. Those of observations and groups are read with them."""
        level = _local(element.getparent().tag)
        if level == "Series":
            self._series_attributes = _generic_values(element)
        elif level == "DataSet":
            self._check_order("attributes")
            self._dataset = _generic_values(element)

    def _end_component(self, element: Any) -> None:
        if _local(element.getparent().tag) == "Series":
            self._series[element.get("id")] = _multiple_values(element)

    def _check_order(self, what: str) -> None:
        if self._dataset_rows:
            raise _MessageError(
                f"The {what} of a data set follow its observations. They cannot be added to the records that were "
                "already returned"
            )

    def _end_group(self, element: Any) -> None:
        self._check_order("group attributes")
        if self.generic:
            parts = {_local(child.tag): _generic_values(child) for child in element}
            self._groups.add(parts.get("GroupKey", {}), parts.get("Attributes", {}))
        else:
            self._open_groups.append(_specific_values(element))
        element.clear()

    def _close_groups(self, row: Row) -> None:
        """Split the values of structure-specific groups: names that the records also have are the key."""
        for values in self._open_groups:
            key = {name: value for name, value in values.items() if name in row or name == self._dimension}
            # ``type`` is the identifier of the group, unless it is a dimension
            attributes = {name: value for name, value in values.items() if name not in key and name != "type"}
            self._groups.add(key, attributes)
        self._open_groups = []

    def _complete(self, row: Row) -> Row:
        """Add the attributes of the higher levels."""
        if self._open_groups:
            self._close_groups(row)
        for attributes in itertools.chain(self._groups.matching(row), (self._dataset,)):
            for name, value in attributes.items():
                row.setdefault(name, value)
        self.rows += 1
        self._dataset_rows += 1
        return {ACTION: self._action, **row} if self._include_action else row

    def _end_observation(self, element: Any) -> Row:
        row = dict(self._series)
        if self.generic:
            self._add_generic_observation(row, element)
        else:
            row.update(_specific_values(element))
        row[OBS_VALUE] = _observation_value(row.get(OBS_VALUE))
        self._series_rows += 1
        _release(element)
        return self._complete(row)

    def _add_generic_observation(self, row: Row, element: Any) -> None:
        attributes: Row = {}
        for child in element:
            name = _local(child.tag)
            if name == "ObsDimension":
                row[child.get("id") or self._dimension] = child.get("value")
            elif name == "ObsKey":
                row.update(_generic_values(child))
            elif name == "ObsValue":
                row[OBS_VALUE] = child.get("value")
            elif name == "Attributes":
                attributes = _generic_values(child)
        row.update(self._series_attributes)
        row.update(attributes)

    def _end_series(self, element: Any) -> Row | None:
        empty = not self._series_rows
        row = {**self._series, **self._series_attributes}
        self._start_series({})
        _release(element)
        return self._complete(row) if empty else None

    def _end_service_message(self, element: Any) -> None:
        if _local(element.getparent().tag) != "Footer":
            return
        severity, code = element.get("severity"), element.get("code")
        label = " ".join(part for part in (severity, code) if part)
        self.service_messages.append(f"{label}: {_text(element)}" if label else _text(element))
        self.failed = self.failed or severity == "Error"


class SDMXMLIterable(_SDMXIterable):
    """Read-only SDMX-ML data message reader (SDMX 2.1, 3.0 and 3.1)."""

    def __init__(
        self,
        filename: str | None = None,
        stream: typing.IO[Any] | None = None,
        codec: BaseCodec | None = None,
        mode: str = "r",
        options: dict[str, Any] | None = None,
    ):
        if not HAS_LXML:
            raise ImportError(_IMPORT_ERROR)
        self._syntax_errors = (etree.XMLSyntaxError,)
        super().__init__(filename=filename, stream=stream, codec=codec, mode=mode, options=options)

    @staticmethod
    def id() -> str:
        """Return the format identifier."""
        return "sdmx-ml"

    def is_streaming(self) -> bool:
        """Return True: the document is not loaded into memory."""
        return True

    def _iter_records(self) -> Iterator[Row]:
        # Recovery mode would end the iteration without an error if the file is truncated.
        events = iter(safe_iterparse(self.fobj, events=("start", "end"), recover=False))
        for _event, root in events:
            message = _MLMessage(self._is_generic(root, events), self._check_action, self.include_action)
            break
        else:
            return
        for event, element in events:
            if event == "start":
                message.start(element)
            else:
                row = message.end(element)
                if row is not None:
                    yield row
        self._report_service_messages(message.service_messages, message.failed or not message.rows)

    @staticmethod
    def _is_generic(root: Any, events: Iterator[Any]) -> bool:
        """Return whether the data message is generic, or raise an error for other documents."""
        name = _local(root.tag)
        version = _NAMESPACE.search(root.tag.rsplit("}", 1)[0]) if "}" in root.tag else None
        if version is None or name == "Error":
            # Services answer with small error documents. Read enough of it to show the reason.
            for _ in itertools.islice(events, 50):
                pass
            kind = "This is an SDMX error message" if version else f"The root element '{name}' is not an SDMX message"
            reason = _text(root)[:300]
            raise _MessageError(f"{kind}: {reason}" if reason else kind)
        number = (int(version.group(1)), int(version.group(2)))
        if number < (2, 1):
            raise _MessageError(f"SDMX-ML {number[0]}.{number[1]} is not supported. Supported versions: 2.1, 3.0, 3.1")
        if name in _GENERIC_ROOTS:
            return True
        if name in _STRUCTURE_SPECIFIC_ROOTS:
            return False
        kind = "structure" if name == "Structure" else "metadata" if "Metadata" in name else f"'{name}'"
        raise _MessageError(f"This is an SDMX {kind} message, not a data message")


def _item(component: Row, index: int) -> Any:
    """Value of a component by its index in the list ``values`` of the structure."""
    values = component["values"]
    if not 0 <= index < len(values):
        raise ValueError(f"Index {index} of the component '{component['id']}' is not in the structure")
    value = values[index]
    if isinstance(value, dict):
        for field in ("id", "value", "values", "name"):
            if field in value:
                return value[field]
    return value


def _resolve(component: Row, value: Any) -> Any:
    """Replace indexes with values. Without a list ``values``, the message has the value itself."""
    if not component.get("values"):
        return value
    if isinstance(value, list):
        return [_resolve(component, part) for part in value]
    if isinstance(value, int) and not isinstance(value, bool):
        return _item(component, value)
    return value


def _attributes(components: list[Row], values: list[Any] | None) -> Row:
    """Attributes of one level. Values at the end of the list can be omitted if they are the default."""
    values = values or []
    result: Row = {}
    for position, component in enumerate(components):
        if position < len(values):
            value = _resolve(component, values[position])
        else:
            value = component.get("default")
        if value is not None:
            result[component["id"]] = value
    return result


def _dimensions(components: list[Row], key: str) -> Row:
    """Dimension values for a key like ``0:3:1``."""
    if not components:
        return {}
    indexes = key.split(":")
    if len(indexes) != len(components):
        raise ValueError(f"The key '{key}' does not have {len(components)} dimensions")
    return {component["id"]: _item(component, int(index)) for component, index in zip(components, indexes, strict=True)}


class _JSONDataSet:
    """A data set of an SDMX-JSON message together with its structure."""

    def __init__(self, dataset: Row, structure: Row) -> None:
        dimensions = structure.get("dimensions") or {}
        attributes = structure.get("attributes") or {}
        measures = (structure.get("measures") or {}).get("observation")
        self._series = dataset.get("series")
        self._observations = dataset.get("observations") or {}
        self._series_dimensions: list[Row] = dimensions.get("series") or []
        self._observation_dimensions: list[Row] = dimensions.get("observation") or []
        self._series_components: list[Row] = attributes.get("series") or []
        self._observation_components: list[Row] = attributes.get("observation") or []
        self._measures: list[Row] = measures or [{"id": OBS_VALUE}]

        dataset_dimensions: list[Row] = dimensions.get("dataSet") or []
        dataset_components: list[Row] = attributes.get("dataSet") or []
        group_components: list[Row] = attributes.get("dimensionGroup") or []
        # The order of the dimensions in the keys of ``dimensionGroupAttributes``
        all_dimensions = [*dataset_dimensions, *self._series_dimensions, *self._observation_dimensions]

        # All declared components, so that each record has the same columns as the CSV of the service
        ordered = all_dimensions
        if all("keyPosition" in component for component in ordered):
            ordered = sorted(ordered, key=lambda component: component["keyPosition"])
        components = itertools.chain(
            ordered,
            self._measures,
            dataset_components,
            group_components,
            self._series_components,
            self._observation_components,
        )
        self._template: Row = dict.fromkeys(component["id"] for component in components)
        self._template.update({component["id"]: component.get("default") for component in group_components})
        self._template.update({component["id"]: _item(component, 0) for component in dataset_dimensions})
        self._template.update(_attributes(dataset_components, dataset.get("attributes")))
        self._groups = self._read_groups(dataset, all_dimensions, group_components)

    @staticmethod
    def _read_groups(dataset: Row, dimensions: list[Row], components: list[Row]) -> _Groups:
        groups = _Groups()
        for key, values in (dataset.get("dimensionGroupAttributes") or {}).items():
            # An unused dimension is empty in the key; some services write ``~``
            used = {
                component["id"]: _item(component, int(index))
                for component, index in zip(dimensions, key.split(":"), strict=True)
                if index not in ("", "~")
            }
            # A missing value means that another group has the attribute, so there is no default here
            attributes = {
                component["id"]: _resolve(component, value)
                for component, value in zip(components, values or [], strict=False)
                if value is not None
            }
            groups.add(used, attributes)
        return groups

    def rows(self) -> Iterator[Row]:
        """Yield one record per observation, and one per series without observations."""
        if self._series is None:
            # The key of a flat observation has all dimensions, also those that other data sets use for series
            dimensions = [*self._series_dimensions, *self._observation_dimensions]
            attributes = _attributes(self._series_components, None)
            yield from self._observation_rows(self._template, attributes, self._observations, dimensions)
            return
        for key, series in self._series.items():
            base = {**self._template, **_dimensions(self._series_dimensions, key)}
            attributes = _attributes(self._series_components, series.get("attributes"))
            observations = series.get("observations")
            if observations:
                yield from self._observation_rows(base, attributes, observations, self._observation_dimensions)
            else:
                yield self._complete(base, attributes, {})

    def _complete(self, row: Row, series_attributes: Row, observation: Row) -> Row:
        row = dict(row)
        for attributes in self._groups.matching(row):
            row.update(attributes)
        row.update(series_attributes)
        row.update(observation)
        return row

    def _observation_rows(
        self, base: Row, series_attributes: Row, observations: Row, dimensions: list[Row]
    ) -> Iterator[Row]:
        count = len(self._measures)
        for key, values in observations.items():
            values = values or []
            row = {**base, **_dimensions(dimensions, key)}
            observation = {
                component["id"]: _resolve(component, value)
                for component, value in zip(self._measures, values, strict=False)
            }
            if OBS_VALUE in observation:
                observation[OBS_VALUE] = _observation_value(observation[OBS_VALUE])
            observation.update(_attributes(self._observation_components, values[count:]))
            yield self._complete(row, series_attributes, observation)


def _json_service_messages(document: Row) -> list[str]:
    """Texts of the list ``errors``. Its items are objects, or strings in early versions."""
    messages = []
    for error in document.get("errors") or []:
        if isinstance(error, dict):
            parts: Iterable[Any] = (error.get(field) for field in ("code", "title", "message", "detail"))
            messages.append(" ".join(str(part) for part in parts if part))
        else:
            messages.append(str(error))
    return messages


class SDMXJSONIterable(_SDMXIterable):
    """Read-only SDMX-JSON data message reader (versions 1.0 and 2.x)."""

    _syntax_errors = (ValueError, KeyError, IndexError, TypeError, AttributeError)

    @staticmethod
    def id() -> str:
        """Return the format identifier."""
        return "sdmx-json"

    def _iter_records(self) -> Iterator[Row]:
        document = json.loads(typing.cast(Any, self.fobj).read())
        if not isinstance(document, dict):
            raise _MessageError("This is not an SDMX-JSON message: the document is not an object")
        data = document.get("data")
        body: Row = data if isinstance(data, dict) else document
        messages = _json_service_messages(document)
        datasets = body.get("dataSets") or []
        if not datasets and not messages:
            self._check_kind(body)
        for dataset in datasets:
            self._check_action(dataset.get("action"))

        structures = body.get("structures") or [body.get("structure")]
        empty = True
        for dataset in datasets:
            for row in _JSONDataSet(dataset, structures[dataset.get("structure") or 0]).rows():
                empty = False
                yield {ACTION: dataset.get("action"), **row} if self.include_action else row
        self._report_service_messages(messages, failed=empty)

    @staticmethod
    def _check_kind(body: Row) -> None:
        """Raise an error if a message without data sets is not a data message."""
        if "dataSets" in body or "structure" in body or "structures" in body:
            return
        if "metadataSets" in body:
            raise _MessageError("This is an SDMX metadata message, not a data message")
        if any(key in body for key in _STRUCTURE_KEYS):
            raise _MessageError("This is an SDMX structure message, not a data message")
        raise _MessageError("This is not an SDMX-JSON data message: it has no 'dataSets'")
