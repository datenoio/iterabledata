# Change: Read SDMX data files

## Why

SDMX is the standard that statistical offices and central banks use to publish data. Eurostat, ECB, OECD and many others return it from their APIs. The library reads only its CSV form.

The other two forms were tested with files from ECB, Eurostat and OECD, and with the official samples (2027-01-01, library 1.3.0):

| File | Result now |
|------|------------|
| SDMX-ML 2.1 and 3.0 (`.xml`) | `FormatParseError: 'XMLIterable' object has no attribute 'tagname'` |
| SDMX-ML with `tagname="Obs"` | The observations without the keys of their series, so the values cannot be identified |
| SDMX-JSON from ECB (`.json`) | One row for the whole file. The codes are replaced by index numbers, and the list that explains them is lost |
| SDMX-JSON with a list of service messages | The service messages are returned as the data |
| SDMX-CSV | Correct |

## What Changes

- Add two read-only formats:
  - `sdmx-ml`: XML data messages of SDMX 2.1, 3.0 and 3.1, generic and structure-specific. Files are streamed.
  - `sdmx-json`: JSON data messages of versions 1.0 and 2.x.
- Return one flat record per observation: dimensions, `TIME_PERIOD`, `OBS_VALUE` and attributes, with the codes from the file. The records are the same as the rows of the SDMX-CSV file of the same provider.
- Apply attributes of the data set, of groups and of series to each of their observations.
- Detect SDMX-ML in `.xml` files when no `tagname` is given. Reading such files fails today. `.json` files still open as JSON: use `format="sdmx-json"` or the name `*.sdmx.json`.
- Raise an error instead of returning incomplete data for a truncated file, an error message of the service, a message without data, and data marked for deletion.

## Impact

- Affected specs: `sdmx-formats` (new)
- Affected code:
  - `iterable/datatypes/sdmx.py` (new)
  - `iterable/helpers/content_detection.py`, `iterable/helpers/detect.py`, `iterable/helpers/open_iterable.py`
  - `iterable/helpers/format_registry.py`, `iterable/helpers/format_descriptions.py`, `dev/formats.json`
  - `docs/docs/formats/sdmx.md` (new), `docs/docs/formats/index.md`, `docs/docs/formats/xml.md`, `README.md`, `CHANGELOG.md`
  - `tests/test_sdmx.py` (new)
- Dependencies: none are new. `sdmx-ml` needs the existing `xml` extra (`lxml`), and `sdmx-json` needs nothing.
- Visible differences for existing code:
  - `detect_file_type()` with the content of an SDMX-ML file named `*.xml` returns the SDMX reader instead of the XML reader.
  - `list_tables()` lists the tags of such a file only with `format="xml"`. It worked before without `tagname`, although reading failed.
  - Files named `*.sdmx.json` open with the SDMX reader instead of the JSON reader. `bulk_convert()` removes `.sdmx.json` and `.sdmx.xml` whole from output names, as for `.otlp.json`.

Not included:

- Writing SDMX.
- Structure messages (codelists, data structure definitions) and reference metadata messages.
- Names of codes. Only SDMX-JSON contains them, and a user can get them from the codelists of the provider.
- SDMX-ML 2.0. No real file was available for a comparison: OECD answers with newer versions when asked for 2.0. The error names the version.
- Requests to SDMX APIs. The library does not open `https://` addresses; the user downloads the file first.
- A new reader for SDMX-CSV. The CSV reader already returns correct rows.
