"""Behavior-pinning tests for the N-Triples and N-Quads line parsers.

Pins the records produced for quotes, escapes, separators and malformed lines, so that the
tokenizer shared by both readers can change without changing its output, and checks that written
literals read back unchanged.
"""

import itertools

import pytest

from iterable.datatypes import NTriplesIterable
from iterable.datatypes.nquads import NQuadsIterable

S = "<http://ex.org/s>"
P = "<http://ex.org/p>"
G = "<http://ex.org/g>"


def read(cls, tmp_path, text):
    path = tmp_path / "data.nt"
    path.write_text(text, encoding="utf8")
    with cls(str(path)) as source:
        return list(source)


def read_object(cls, tmp_path, raw):
    (record,) = read(cls, tmp_path, f"{S} {P} {raw} .\n")
    return {key[len("object") :].lstrip("_"): value for key, value in record.items() if key.startswith("object")}


def literal(value, datatype=None, language=None):
    return {"": value, "type": "literal", "datatype": datatype, "language": language}


@pytest.mark.parametrize("cls", [NTriplesIterable, NQuadsIterable])
class TestObjects:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ('"plain"', literal("plain")),
            ('""', literal("")),
            ('"two  spaces\tand tab"', literal("two  spaces\tand tab")),
            ('"a . b"', literal("a . b")),
            ('"bonjour le monde"@fr-CA', literal("bonjour le monde", language="fr-CA")),
            ('"1"^^<http://ex.org/int>', literal("1", datatype="http://ex.org/int")),
            ('"say \\"hi there\\""', literal('say "hi there"')),
            ('"a\\nb\\tc\\rd"', literal("a\nb\tc\rd")),
            ('"<http://not.a/uri>"', literal("<http://not.a/uri>")),
            ("_:b1", {"": "_:b1", "type": "bnode", "datatype": None, "language": None}),
            ("bare", {"": "bare", "type": "unknown", "datatype": None, "language": None}),
            ('"unclosed literal', literal("unclosed literal")),
        ],
    )
    def test_object(self, cls, tmp_path, raw, expected):
        assert read_object(cls, tmp_path, raw) == expected

    def test_uri_object(self, cls, tmp_path):
        expected = {"": "http://ex.org/o", "type": "uri", "datatype": None, "language": None}
        assert read_object(cls, tmp_path, "<http://ex.org/o>") == expected


@pytest.mark.parametrize("cls", [NTriplesIterable, NQuadsIterable])
class TestEscapes:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (r'"C:\\new"', literal("C:\\new")),
            (r'"C:\\new\\"', literal("C:\\new\\")),
            (r'"C:\\new\\"@en', literal("C:\\new\\", language="en")),
            (r'"\\"^^<http://ex.org/t>', literal("\\", datatype="http://ex.org/t")),
            (r'"a\\\"b"', literal('a\\"b')),
            (r'"\b\f\'"', literal("\b\f'")),
            (r'"caf\u00E9 \U0001F600"', literal("caf\u00e9 \U0001f600")),
            (r'"\\u00E9"', literal("\\u00E9")),
            (r'"\u0022\u005C"', literal('"\\')),
            # Kept as written: an unknown escape, too few digits, a surrogate, beyond Unicode
            (r'"\q \u00E \uD83D \UFFFFFFFF"', literal(r"\q \u00E \uD83D \UFFFFFFFF")),
            (r'"1"^^<http://ex.org/\u00E9>', literal("1", datatype="http://ex.org/\u00e9")),
        ],
    )
    def test_object(self, cls, tmp_path, raw, expected):
        assert read_object(cls, tmp_path, raw) == expected

    def test_iri(self, cls, tmp_path):
        """Escapes of characters that an IRI cannot contain stay, so that it can be written again."""
        raw = r"<http://ex.org/\u00E9/\U0001F600/a\u0020b\u003E>"
        expected = "http://ex.org/\u00e9/\U0001f600/" + r"a\u0020b\u003E"
        (record,) = read(cls, tmp_path, f"{raw} {raw} {raw} .\n")
        assert [record[key] for key in ("subject", "predicate", "object")] == [expected] * 3


ROUND_TRIP_VALUES = [
    "C:\\new",
    "C:\\new\\",
    "\\",
    "\\\\",
    "\\u0041",
    'say "hi there"',
    '\\"',
    "line\nbreak",
    "carriage\rreturn",
    "\\\n",
    "tab\there",
    "a,b",
    " a b ",
    "k=v",
    "a\\=b, c .",
    "caf\u00e9 \U0001f600",
    "",
]


@pytest.mark.parametrize("cls", [NTriplesIterable, NQuadsIterable])
class TestRoundTrip:
    """Literals written by the library read back unchanged."""

    @staticmethod
    def record(cls, value, datatype=None, language=None):
        record = {
            "subject": "http://ex.org/s",
            "subject_type": "uri",
            "predicate": "http://ex.org/p",
            "predicate_type": "uri",
            "object": value,
            "object_type": "literal",
            "object_datatype": datatype,
            "object_language": language,
        }
        if cls is NQuadsIterable:
            record |= {"graph": "http://ex.org/g", "graph_type": "uri"}
        return record

    @staticmethod
    def round_trip(cls, tmp_path, records):
        path = str(tmp_path / "data.nt")
        with cls(path, mode="w") as target:
            target.write_bulk(records)
        with cls(path) as source:
            return list(source)

    @pytest.mark.parametrize(
        "suffix", [{}, {"language": "en"}, {"datatype": "http://ex.org/t"}], ids=["plain", "language", "datatype"]
    )
    def test_values(self, cls, tmp_path, suffix):
        records = [self.record(cls, value, **suffix) for value in ROUND_TRIP_VALUES]
        assert self.round_trip(cls, tmp_path, records) == records

    def test_short_combinations_of_special_characters(self, cls, tmp_path):
        combinations = itertools.chain.from_iterable(itertools.product('\\"\n\t ,=n', repeat=n) for n in range(5))
        records = [self.record(cls, "".join(chars)) for chars in combinations]
        assert self.round_trip(cls, tmp_path, records) == records


@pytest.mark.parametrize("cls", [NTriplesIterable, NQuadsIterable])
class TestLines:
    def test_subject_and_predicate(self, cls, tmp_path):
        (record,) = read(cls, tmp_path, f'_:s {P} "v" .\n')
        assert (record["subject"], record["subject_type"]) == ("_:s", "bnode")
        assert (record["predicate"], record["predicate_type"]) == ("http://ex.org/p", "uri")

    def test_separators(self, cls, tmp_path):
        """Tabs, repeated spaces and a missing space before the period do not matter."""
        records = read(cls, tmp_path, f'{S} {P} "v" .\n{S}\t{P}\t"v"\t.\n  {S}   {P}   "v".  \n{S} {P} "v"\n')
        assert len(records) == 4
        assert all(record == records[0] for record in records)

    def test_comments_and_blank_lines_skipped(self, cls, tmp_path):
        assert len(read(cls, tmp_path, f'# comment\n\n   \n{S} {P} "v" .\n')) == 1

    def test_short_line_is_raw(self, cls, tmp_path):
        assert read(cls, tmp_path, f"{S} {P} .\n") == [{"raw_line": f"{S} {P}"}]

    def test_space_in_quotes_does_not_make_a_term(self, cls, tmp_path):
        assert read(cls, tmp_path, '"a b c" d .\n') == [{"raw_line": '"a b c" d'}]


class TestGraph:
    def test_graph_after_literal_with_spaces(self, tmp_path):
        (record,) = read(NQuadsIterable, tmp_path, f'{S} {P} "a \\"b\\" c"@en {G} .\n')
        assert record["object"] == 'a "b" c'
        assert record["object_language"] == "en"
        assert (record["graph"], record["graph_type"]) == ("http://ex.org/g", "uri")

    def test_no_graph_keys_for_triple(self, tmp_path):
        (record,) = read(NQuadsIterable, tmp_path, f'{S} {P} "a b" .\n')
        assert "graph" not in record
        assert "graph_type" not in record
