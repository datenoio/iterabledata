## 1. SDMX-ML reader

- [x] 1.1 Add `SDMXMLIterable` in `iterable/datatypes/sdmx.py` for generic and structure-specific messages of SDMX 2.1, 3.0 and 3.1, with `safe_iterparse(..., recover=False)` and constant memory.
- [x] 1.2 Combine attributes of data set, group, series and observation. Support flat data, other dimensions than time at the observation level, and series without observations.
- [x] 1.3 Support `Comp` and `Atts` elements of SDMX 3.0. Ignore the attributes that describe the data set itself.
- [x] 1.4 Convert `OBS_VALUE`.
- [x] 1.5 Raise errors for truncated files, footers, `Delete` data sets, groups after their series, and unsupported messages. Add the option `include_action`.

## 2. SDMX-JSON reader

- [x] 2.1 Add `SDMXJSONIterable` in the same module for versions 1.0 and 2.x, with time series, cross-section and flat data.
- [x] 2.2 Resolve indexes, direct values, defaults, lists, translations and `dimensionGroupAttributes`.
- [x] 2.3 Return all declared components in each record.
- [x] 2.4 Handle `errors`, `Delete` data sets and structure messages as in 1.5.

## 3. Detection and registry

- [x] 3.1 Register both formats as read-only. Add descriptions, and update `dev/formats.json` with `dev/scripts/export_formats_json.py`.
- [x] 3.2 Add the names `.sdmx.xml` and `.sdmx.json`, also with a codec extension.
- [x] 3.3 Detect both formats by content. Use this for `.xml` only without `tagname` and `format`, also for compressed files.

## 4. Tests

- [x] 4.1 Add small constructed files to `tests/fixtures/` and cover each scenario of the spec in `tests/test_sdmx.py`.
- [x] 4.2 Test that the XML, JSON and CSV files with the same data give the same records.
- [x] 4.3 Test that existing `.xml` files with `tagname` and existing `.json` files open as before.
- [x] 4.4 Test `convert()` to CSV, JSON Lines and Parquet, and the memory use for a generated large XML file.
- [x] 4.5 Repeat the comparison with the files of ECB, Eurostat and OECD by hand. Do not add network tests.

## 5. Documentation

- [x] 5.1 Add `docs/docs/formats/sdmx.md` with the records, types, options, limits and links to the API formats of the providers. Update the format index and the XML page.
- [x] 5.2 Update `README.md` and `CHANGELOG.md`.

## 6. Checks

- [x] 6.1 Run `ruff`, `pydocstyle`, the mypy ratchet and the full test suite, also with Python 3.10 and `lxml` 4.9.
- [x] 6.2 Run `openspec validate add-sdmx-reading --strict`.
