---
title: SDMX Format
description: SDMX-ML, SDMX-JSON and SDMX-CSV statistical data in IterableData
---

# SDMX Format

Read SDMX (Statistical Data and Metadata eXchange) data messages, the standard of statistical offices and central banks. Each observation is one flat record.

## Overview

| Property | SDMX-ML | SDMX-JSON |
|----------|---------|-----------|
| Format id | `sdmx-ml` | `sdmx-json` |
| Class | `SDMXMLIterable` | `SDMXJSONIterable` |
| Extensions | `.sdmx.xml`, and `.xml` with SDMX content | `.sdmx.json` |
| Versions | 2.1, 3.0, 3.1: generic and structure-specific | 1.0, 2.x |
| Read | Yes | Yes |
| Write | No | No |
| Extra | `xml` (`lxml`) | - |
| Memory | Constant | Whole document |
| Maturity | experimental | experimental |

SDMX-CSV files are read by the [CSV reader](/formats/csv). All values are text there.

## Usage

```python
from iterable import open_iterable

with open_iterable("rates.xml") as source:
    for row in source:
        print(row["CURRENCY"], row["TIME_PERIOD"], row["OBS_VALUE"])
```

SDMX-JSON files named `*.json` open with the JSON reader, so name the format:

```python
with open_iterable("rates.json", format="sdmx-json") as source:
    for row in source:
        print(row)
```

Conversion to a table:

```python
from iterable.convert import convert

convert("rates.xml", "rates.parquet")
```

The library does not open `https://` addresses. Download the file first, for example from the ECB:

```bash
curl -o rates.xml "https://data-api.ecb.europa.eu/service/data/EXR/M.USD+GBP.EUR.SP00.A?lastNObservations=12"
```

Most services select the form with a request parameter or an HTTP header; see for example the [Eurostat guide](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access). Use SDMX-ML for large extracts, because it is streamed.

The records were compared with the SDMX-CSV files of ECB, Eurostat and OECD. The standard is described at [sdmx.org](https://sdmx.org/).

## Record shape

SDMX stores a value once, at the highest possible level. The readers combine the levels:

```python
{
    "FREQ": "M",                    # dimensions of the series
    "CURRENCY": "USD",
    "TIME_PERIOD": "2026-12",
    "OBS_VALUE": 1.0752,
    "SOURCE": "Example",            # attribute of the data set
    "TITLE": "US dollar/Euro",      # attribute of a group
    "DECIMALS": "4",                # attribute of the series
    "OBS_STATUS": "P",              # attribute of the observation
}
```

- The names are the identifiers from the file, in its letter case: `FREQ` at the ECB, `freq` at Eurostat.
- If an attribute has values at several levels, the lowest level wins: observation, series, group, data set.
- SDMX-JSON records have all components that the structure declares, with `None` for missing values. SDMX-ML does not contain the structure, so a record has only the components with a value.
- A series without observations gives one record with its key and attributes. Services return such series for requests such as `detail=serieskeysonly`.

### Value types

| Value | Type |
|-------|------|
| Numeric `OBS_VALUE` | `float`, also for `"100"`. An integer that a `float` cannot hold exactly is an `int` |
| `OBS_VALUE` is `NaN` | `float("nan")`, the SDMX mark for a missing value |
| Observation without a value | `None` |
| Codes and time periods | `str`: `UNIT_MULT` is `"0"`, `TIME_PERIOD` can be `"2026-Q1"` |
| Component with several values (SDMX 3.0) | `list`. In SDMX-ML also for one value in a `Comp` element |
| Translated text | `dict` with the language as the key |

Other measures of SDMX 3.0 are text in SDMX-ML, because the file does not say which components are measures. In SDMX-JSON they have their JSON types.

## Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `include_action` | `False` | Add the column `ACTION` with the action of the data set. Required for files with deleted data |
| `on_error` | `"raise"` | With `"skip"` or `"warn"`, a truncated or damaged file ends after the last complete record |

A data set with the action `Delete` lists observations that no longer exist. To avoid that they look like normal data, such files raise an error unless `include_action` is set:

```python
with open_iterable("update.sdmx.xml", iterableargs={"include_action": True}) as source:
    current = [row for row in source if row["ACTION"] != "Delete"]
```

## Detection

- `.sdmx.xml` and `.sdmx.json` select the formats by name, also with a compression extension such as `.sdmx.xml.gz`.
- An `.xml` file with SDMX content opens as `sdmx-ml` if you give neither `tagname` nor `format`. With `tagname` the [XML reader](/formats/xml) is used.
- A `.json` file always opens as JSON without `format`.
- Files without a known extension and streams are recognized by content.
- Compressed `.xml` files in cloud storage are not recognized by content. Use `format="sdmx-ml"`.

## Error Handling

The readers raise an error instead of returning incomplete data:

| Situation | Result |
|-----------|--------|
| Truncated or damaged file | `FormatParseError` after the last complete record. A truncated SDMX-JSON file has no complete record |
| Service message of severity `Error`, or a service message without data | `FormatParseError` with the text of the service |
| Data with another service message | All records and a `UserWarning` |
| Data marked for deletion without `include_action` | `FormatParseError` |
| Structure or metadata message, SDMX-ML 2.0, or another document | `FormatParseError` with the kind of the message |
| Attributes of a group after its observations | `FormatParseError` |
| `lxml` is not installed | `ImportError` for SDMX-ML |
| `mode="w"` | `WriteNotSupportedError` |

In SDMX-ML the service messages are at the end of the file, so the error comes after the last record.

## Limitations

- **Read-only.** Data messages only: no codelists, data structure definitions or reference metadata.
- **No names of codes.** Records have the codes, not their descriptions.
- **No SDMX-ML 2.0.**
- **Late columns.** An attribute that first occurs late in an SDMX-ML file can be missing in the columns that `convert()` finds. CSV output then raises an error that names `scan_limit`.
- **Groups in structure-specific files.** The key of a group is found by name: names that the series also have are the key. A group is not applied if the series have one of its attributes too. The standard assigns an attribute to one level, so valid files do not have this.

## See also

- [XML](/formats/xml) — generic XML element streaming
- [JSON](/formats/json)
- [CSV](/formats/csv) — also for SDMX-CSV
- [Supported formats](/formats/)
