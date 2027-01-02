- **XML-based files with an extra end tag raise `FormatParseError` if data is lost.** An end tag without a start
  tag closes the element around it, and so the root element was closed too early. The parser ignored the
  rest of the file, and the other records were lost without an error. The same happened after a start tag with
  a mistake, as in `<b k=1>x</b>`. This applies to XML, ZIP XML, IATI, RDF/XML, GML, KML, KMZ and GPX.
  - `on_error="skip"` or `"warn"` gives the records that could be read. The one with the mistake can be incomplete.
  - Files in which no data follows the extra end tag, such as `</r></r>` at the end, are read as before. So are
    files with a mistake in the tag of an empty element, such as `<b k=1/>`, and files with something after
    the root element, such as an error message in HTML or a second document.
  - With lxml 5.2, a truncated file with more than 100 other mistakes was taken for a complete one. It raises
    too.
