- **Turtle keeps all values of a repeated predicate.** `e:a e:knows e:b, e:c` gave only one of the two values, without
  an error, and not always the same one. Now it gives a list, in the order of the file. A single value is still a
  string.
  - Two predicates of a subject with the same local name, such as `dct:title` and `foaf:title`, replaced each other.
    In such a record their keys are the whole URIs now.
  - `dct:subject`, or any other predicate with the local name `subject`, replaced the subject of the record. Its key is
    the whole URI now.
- **The Turtle options `subject` and `predicate` work.** They were documented and accepted, but all records were read.
- **Turtle output keeps lists, blank nodes and text that starts with `http://`.**
  - A list is written as one triple for each value. It was written as one text, such as `['a', 'b']`.
  - The names of blank nodes in records start with `_:` now, as in N-Triples and RDF/XML, and are written as blank
    nodes. They were written as relative URIs or as text, so the links between records were lost.
  - Text such as `http://example.org is a site` is written as text. It was taken for a URI, and the output failed with
    an error.
