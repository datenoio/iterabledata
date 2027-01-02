## Context

An SDMX data message stores each value once at the highest possible level. A series has a key and attributes, and its observations have only the time and the value. Groups and the data set can have attributes too. A reader must combine these levels, otherwise the values have no meaning. This is why the generic XML and JSON readers cannot be used.

A prototype of both readers was compared with the SDMX-CSV files of the same providers. CSV is a good reference because the provider has already combined the levels.

| Data | Compared with | Result |
|------|---------------|--------|
| ECB: generic 2.1, structure-specific 2.1, flat, JSON 1.0, JSON flat | ECB CSV | Equal |
| ECB: only series keys, only attributes, in XML and JSON | ECB CSV | Equal |
| Eurostat: generic 2.1, structure-specific 3.0 (118 rows) | Eurostat CSV 2.0 | Equal |
| OECD: generic 2.1, structure-specific 2.1 and 3.0, JSON 2.0 | OECD CSV | Equal |
| Eurostat `une_rt_m`, generic 2.1, 57 MB, 761,732 rows | Eurostat CSV | Equal. 3.9 s, 22 MB of memory |
| ECB daily rates, JSON, 6 MB, 202,317 rows | ECB CSV | Equal. 0.3 s, 75 MB of memory |
| Official JSON samples: time series, flat, cross-section | Each other | Equal |

## Goals / Non-Goals

- Goals: the same records from all SDMX forms, constant memory for XML, no silent loss of data.
- Non-Goals: the items listed under "Not included" in the proposal.

## Decisions

### Own reader, no SDMX library

`sdmx1` needs Python 3.11 and pandas; this project supports 3.10. `pysdmx` needs `httpx`, `msgspec` and `parsy`, and pandas for data. The prototype has about 100 lines and needs only `lxml`.

### Two formats in one module

`sdmx-ml` and `sdmx-json` follow the existing pair `otlp-json` and `otlp-protobuf`. They have different dependencies and memory use, and the registry describes both per format.

### One flat record per observation

The keys are the component identifiers from the file, in its letter case (`FREQ` at ECB, `freq` at Eurostat). If the same attribute occurs at several levels, the lowest level wins: observation, series, group, data set.

Codes stay strings, so `UNIT_MULT` is `"0"`. `TIME_PERIOD` stays a string because `2026-Q1` and `2026-W05` are not dates.

A series without observations gives one record without `TIME_PERIOD` and `OBS_VALUE`. Providers return such series for `detail=serieskeysonly` and `detail=nodata`, and their CSV files have these rows too. Zero rows would look like an empty result.

### `OBS_VALUE` is a number

XML has only text. `OBS_VALUE` becomes `float`, also for `"100"`, because a column with both `int` and `float` causes problems in typed outputs such as Parquet. An integer that a `float` cannot hold exactly stays an `int`. `"NaN"`, the SDMX mark for a missing value, becomes `float("nan")`. Other text stays a string.

The conversion did not change the text of any of the 962,771 values in the two large files, so there is no option to turn it off.

Other measures of SDMX 3.0 stay strings in XML, because the file does not say which components are measures. In JSON they keep their JSON types.

### Values with several parts

SDMX 3.0 allows lists and translations. In XML these are `Comp` elements. They always give a list, also for one value, so that the type does not change between records. A translated text is a dictionary with the language as the key, as in SDMX-JSON.

### JSON

- The structure can be in `structure`, `data.structure` or `data.structures`. The last form has an index in each data set.
- A value is an index only if the component has a list `values`. Otherwise it is the value itself. The value of an index is its `id`, else `value`, `values` or `name`. The ECB gives only `name` for titles.
- Attributes at the end of an array can be omitted. Then the `default` of the component applies. An explicit `null` is a missing value.
- The keys of `dimensionGroupAttributes` list the dimensions in the order data set, series, observation. In two official samples the indexes do not fit if `keyPosition` is used instead. An unused position is empty, or `~` at OECD.
- The key of a flat observation has all dimensions, also those that the structure lists for series. One file can contain both layouts.
- A record has all components that the structure declares, with `None` for missing values. This gives the same columns as the CSV of the provider and stable columns in `convert()`.
- The document is loaded completely. ECB and some official samples put the structure after the data, so a streaming reader would need two passes. Large extracts are available as XML.

### Groups in XML

A structure-specific `Group` does not separate its key from its attributes. The names that also occur in the series are the key. An index over the groups avoids a search through all groups for each series.

SDMX 3.1 allows a group after its series. Its attributes could then not be applied to records that are already returned, so the reader raises an error.

OECD writes `action` on the data set without a namespace, where component values are. The reader ignores the names that the standard defines for the data set itself, otherwise each record would have a column `action`.

### Errors instead of incomplete data

- **Truncated XML.** The XML helper of the project uses the recovery mode of `lxml`. With it, a file cut in half gave 56 of 118 rows and no error. This reader turns the recovery mode off and raises `FormatParseError`.
- **Messages of the service.** An XML message can end with a footer, and a JSON message can have a list `errors`. Services use them, for example, when a result is not complete. A message of severity `Error`, or any message in a file without data, raises `FormatParseError` with its text. Other messages give a `UserWarning`. In XML the footer follows the data, so the error comes after the last record.
- **Data marked for deletion.** A data set with the action `Delete` lists observations that no longer exist. Returned as normal records they would look like data without values. The reader raises an error that names the option `include_action=True`. With it, all records are returned with the column `ACTION`, as in SDMX-CSV.
- **Other messages.** Structure, metadata and error messages, and SDMX 2.0, raise an error that names the kind of message.

### Detection

- `.sdmx.xml` and `.sdmx.json` select the formats by name.
- `.xml` is decided by content if no `tagname` and no `format` is given. The first element must be an SDMX message in an SDMX namespace. The XML reader cannot read records without `tagname`. Only `list_tables()` works without it, and it now needs `format="xml"` for these files. For compressed local files the decompressed start is used. Compressed files in cloud storage are not decided by content.
- `.json` stays JSON. These files open today, so another result would break code. This is also the rule for OTLP.
- Files without a known extension and streams are decided by content for both formats.

## Risks / Trade-offs

- The key of a structure-specific group is found by name. If the group and the series both have an attribute with the same name and different values, the group is not applied. The standard assigns an attribute to one level, so valid files do not have this.
- No provider that was tested returns XML groups, so only constructed files test them.
- An attribute that first occurs late in an XML file is not in the first 1,000 records that `convert()` uses for the columns. The CSV output then raises an error that names `scan_limit`; Parquet and JSON Lines keep the column.
- In one of five data sets of an official JSON sample the observations have attributes but no place for the value. Nothing in the file marks this, so the first attribute is returned as `OBS_VALUE`. No tested provider writes this form.
- SDMX-JSON needs several times the size of the file in memory: 75 MB for the whole process with a 6 MB file.

## Migration Plan

Only additions. Removing the formats restores the previous behavior.

## Open Questions

- Is SDMX-ML 2.0 needed for archived files? It needs a real file for the comparison.
- Should `.json` files with SDMX content give a hint to use `format="sdmx-json"`? This proposal does not add one.
