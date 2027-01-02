# sdmx-formats Specification

## Purpose
Reading SDMX-ML and SDMX-JSON statistical data messages as one flat record per observation: attribute levels, value types, detection, and errors for incomplete or unsupported messages.

## Requirements
### Requirement: SDMX-ML Data Reading

The system SHALL read SDMX-ML data messages of versions 2.1, 3.0 and 3.1 with the format `sdmx-ml`, in the generic and the structure-specific form. Records SHALL be streamed, without loading the whole document.

#### Scenario: Generic message

- **WHEN** a user opens an SDMX-ML file with a `GenericData` message
- **THEN** each observation SHALL be returned as one flat record with its dimensions, `TIME_PERIOD`, `OBS_VALUE` and attributes

#### Scenario: Structure-specific message

- **WHEN** a user opens a `StructureSpecificData` message with the same data
- **THEN** the records SHALL be equal to those of the generic message

#### Scenario: Large file

- **WHEN** a file has many series
- **THEN** the memory use SHALL NOT grow with the number of observations

#### Scenario: Missing dependency

- **WHEN** `lxml` is not installed
- **THEN** opening the file SHALL raise `ImportError` with the command to install the `xml` extra

### Requirement: SDMX-JSON Data Reading

The system SHALL read SDMX-JSON data messages of versions 1.0 and 2.x with the format `sdmx-json`, without optional dependencies.

#### Scenario: Codes instead of indexes

- **WHEN** a user opens an SDMX-JSON file
- **THEN** each observation SHALL be returned as one flat record with codes in place of the index numbers
- **AND** the values SHALL be equal to those of the SDMX-ML file with the same data

#### Scenario: Different layouts

- **WHEN** the same data is stored as time series, as cross-section and as a flat list
- **THEN** the records SHALL have the same content

#### Scenario: Structure after the data

- **WHEN** the structure follows the data sets in the file
- **THEN** the records SHALL be the same as with the structure first

#### Scenario: Omitted attribute with a default

- **WHEN** an attribute is omitted at the end of an array and its component has a `default`
- **THEN** the record SHALL have the default value
- **AND** an explicit `null` SHALL give `None`

#### Scenario: Declared component without values

- **WHEN** the structure declares a component that has no value for an observation
- **THEN** the record SHALL have the component with the value `None`

### Requirement: SDMX Attribute Levels

Attributes of the data set, of groups and of series SHALL be added to each observation that they apply to. If an attribute has values at several levels, the value of the lowest level SHALL be used.

#### Scenario: Group attribute

- **WHEN** a group has the key `CURRENCY=USD` and the attribute `TITLE`
- **THEN** all observations with `CURRENCY=USD` SHALL have this `TITLE`
- **AND** other observations SHALL NOT have it

#### Scenario: Group after its series

- **WHEN** a group in an SDMX-ML file follows series of the same data set
- **THEN** the reader SHALL raise `FormatParseError`, because records without the attributes are already returned

#### Scenario: Series without observations

- **WHEN** a series has no observations
- **THEN** one record with its key and attributes SHALL be returned

#### Scenario: Attributes of the data set element

- **WHEN** a structure-specific data set has `action="Information"` without a namespace
- **THEN** the records SHALL NOT have a column `action`

### Requirement: SDMX Value Types

`OBS_VALUE` SHALL be returned as a number if it is numeric. Codes and time periods SHALL stay strings.

#### Scenario: Numeric value

- **WHEN** `OBS_VALUE` is `"100"` in one observation and `"1.5"` in another
- **THEN** both SHALL be returned as `float`

#### Scenario: Integer that is too large for a float

- **WHEN** a `float` cannot hold an integer value exactly
- **THEN** the value SHALL be returned as `int`

#### Scenario: Missing value

- **WHEN** `OBS_VALUE` is `"NaN"`
- **THEN** it SHALL be returned as a `float` NaN
- **AND** an observation without a value SHALL NOT have a number

#### Scenario: Codes that look like numbers

- **WHEN** the attribute `UNIT_MULT` is `"0"`
- **THEN** it SHALL be returned as the string `"0"`

#### Scenario: Several values and languages

- **WHEN** a component of an SDMX 3.0 file has several values or translations
- **THEN** it SHALL be returned as a list, with a dictionary of languages for each translated text
- **AND** a single value of the `Comp` element SHALL also be returned as a list

### Requirement: SDMX Incomplete and Unsupported Messages

The system SHALL NOT return incomplete or misleading data without an error or a warning.

#### Scenario: Truncated file

- **WHEN** an SDMX file ends before the end of the document
- **THEN** reading SHALL raise `FormatParseError`

#### Scenario: Error message of the service

- **WHEN** a message contains a service message of severity `Error`, or a service message and no data
- **THEN** reading SHALL raise `FormatParseError` with the text of the service message

#### Scenario: Warning of the service

- **WHEN** a message contains data and a service message of another severity
- **THEN** all records SHALL be returned
- **AND** a `UserWarning` with the text SHALL be given

#### Scenario: Data marked for deletion

- **WHEN** a data set has the action `Delete`
- **THEN** reading SHALL raise an error that names the option `include_action`
- **AND** with `include_action=True` all records SHALL be returned with the column `ACTION`

#### Scenario: Message without data

- **WHEN** a user opens a structure message, a metadata message, an error message or an SDMX-ML 2.0 message
- **THEN** the reader SHALL raise an error that names the kind or the version of the message

#### Scenario: Writing

- **WHEN** a user opens an SDMX format for writing
- **THEN** the system SHALL raise `WriteNotSupportedError`

### Requirement: SDMX Detection

The system SHALL recognize SDMX files by name and by content without changing how other XML and JSON files are opened.

#### Scenario: File name

- **WHEN** a file is named `rates.sdmx.xml`, `rates.sdmx.json` or `rates.sdmx.xml.gz`
- **THEN** it SHALL be opened with the matching SDMX format

#### Scenario: XML file with SDMX content

- **WHEN** a user opens an SDMX-ML file named `data.xml` or `data.xml.gz` without `tagname` and `format`
- **THEN** it SHALL be opened as `sdmx-ml`

#### Scenario: XML file with a tag name

- **WHEN** a user opens the same file with `iterableargs={"tagname": "Obs"}`
- **THEN** it SHALL be opened with the XML reader as before

#### Scenario: JSON file with SDMX content

- **WHEN** a user opens an SDMX-JSON file named `data.json` without `format`
- **THEN** it SHALL be opened with the JSON reader as before
- **AND** `format="sdmx-json"` SHALL select the SDMX reader

#### Scenario: File without a known extension

- **WHEN** an SDMX-ML or SDMX-JSON file has no known extension
- **THEN** it SHALL be recognized by its content

#### Scenario: Other XML and JSON documents

- **WHEN** an XML document has an element `DataSet` but no SDMX namespace, or a JSON document has a nested key `dataSets`
- **THEN** it SHALL NOT be recognized as SDMX

