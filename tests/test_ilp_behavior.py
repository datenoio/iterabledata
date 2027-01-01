"""Behavior-pinning tests for parse_line_protocol (complexity refactor).

Pins the observable behavior of ``iterable.datatypes.ilp.parse_line_protocol``
before/after the behavior-preserving decomposition: the character-scan state
machine (quotes, escapes, space separators, timestamp detection), measurement/
tag splitting, field value parsing, and error paths. Includes several quirky
but stable behaviors (ambiguous timestamps, unclosed quotes) that must be
preserved exactly. ``TestEscapes``, ``TestRoundTrip`` and ``TestUnrepresentable`` cover
escape handling.
"""

import itertools

import pytest

from iterable.datatypes.ilp import ILPIterable, format_line_protocol, parse_line_protocol


class TestBasicParsing:
    def test_simple_line_with_timestamp(self):
        result = parse_line_protocol("temperature value=23.5 1631022245000000000")
        assert result["measurement"] == "temperature"
        assert result["tags"] == {}
        assert result["fields"] == {"value": 23.5}
        assert result["time"] == "1631022245000000000"

    def test_tags_parsed(self):
        result = parse_line_protocol("temperature,sensor=abc123,location=room1 value=23.5 1631022245000000000")
        assert result["measurement"] == "temperature"
        assert result["tags"] == {"sensor": "abc123", "location": "room1"}
        assert result["fields"] == {"value": 23.5}

    def test_no_timestamp_key_absent(self):
        """Without a timestamp the result has no 'time' key at all."""
        result = parse_line_protocol("weather,location=us-midwest temperature=82,humidity=71")
        assert result["measurement"] == "weather"
        assert result["tags"] == {"location": "us-midwest"}
        assert result["fields"]["temperature"] == 82.0
        assert result["fields"]["humidity"] == 71.0
        assert "time" not in result

    def test_measurement_only(self):
        result = parse_line_protocol("m")
        assert result == {"measurement": "m", "tags": {}, "fields": {}}

    def test_trailing_space_stripped(self):
        result = parse_line_protocol("m ")
        assert result == {"measurement": "m", "tags": {}, "fields": {}}

    def test_leading_trailing_whitespace_stripped(self):
        result = parse_line_protocol("  temperature value=1  ")
        assert result["measurement"] == "temperature"
        assert result["fields"] == {"value": 1.0}

    def test_digit_tail_is_timestamp(self):
        result = parse_line_protocol("m x=1 123")
        assert result["fields"] == {"x": 1.0}
        assert result["time"] == "123"

    def test_tag_order_preserved(self):
        result = parse_line_protocol("m,z=1,a=2 x=1")
        assert list(result["tags"].keys()) == ["z", "a"]


class TestErrors:
    def test_empty_line_raises(self):
        with pytest.raises(ValueError, match="Empty line"):
            parse_line_protocol("")

    def test_whitespace_only_raises(self):
        with pytest.raises(ValueError, match="Empty line"):
            parse_line_protocol("   ")


class TestFieldValueTypes:
    def test_integer_suffix(self):
        result = parse_line_protocol("weather,location=us-midwest count=42i")
        assert result["fields"]["count"] == 42
        assert isinstance(result["fields"]["count"], int)

    def test_boolean_variants(self):
        assert parse_line_protocol("w active=t")["fields"]["active"] is True
        assert parse_line_protocol("w active=true")["fields"]["active"] is True
        assert parse_line_protocol("w active=FALSE")["fields"]["active"] is False
        assert parse_line_protocol("w active=f")["fields"]["active"] is False

    def test_negative_float(self):
        assert parse_line_protocol("m temp=-3.5")["fields"]["temp"] == -3.5

    def test_quoted_string(self):
        result = parse_line_protocol('w,location=us-midwest temperature=82,description="hot and humid"')
        assert result["fields"]["temperature"] == 82.0
        assert result["fields"]["description"] == "hot and humid"

    def test_quoted_string_with_comma(self):
        result = parse_line_protocol('m note="a,b",x=1')
        assert result["fields"] == {"note": "a,b", "x": 1.0}

    def test_quoted_escaped_quote(self):
        result = parse_line_protocol('m note="a\\"b"')
        assert result["fields"]["note"] == 'a"b'

    def test_quoted_newline_escape(self):
        result = parse_line_protocol('m note="a\\nb"')
        assert result["fields"]["note"] == "a\nb"

    def test_empty_value_is_none(self):
        assert parse_line_protocol("m x=")["fields"]["x"] is None

    def test_unquoted_passthrough_string(self):
        assert parse_line_protocol("m x=hello")["fields"]["x"] == "hello"

    def test_float_with_i_suffix_stays_string(self):
        """int() fails on '3.5' so the value falls through to the string default."""
        assert parse_line_protocol("m x=3.5i")["fields"]["x"] == "3.5i"


class TestQuirkyBehaviors:
    """Odd but stable outputs that the refactor must preserve."""

    def test_escaped_comma_in_tag_does_not_split(self):
        result = parse_line_protocol("m,tag=a\\,b x=1")
        assert result["tags"] == {"tag": "a,b"}

    def test_escaped_space_in_tag_unescaped(self):
        result = parse_line_protocol("m,tag=a\\ b x=1")
        assert result["tags"] == {"tag": "a b"}

    def test_escaped_equals_in_tag_unescaped(self):
        result = parse_line_protocol("m,tag=a\\=b x=1")
        assert result["tags"] == {"tag": "a=b"}

    def test_space_in_measurement_switches_on_equals_ahead(self):
        """A space in the measurement part switches to fields when '=' lies ahead."""
        result = parse_line_protocol("m m2 x=1")
        assert result["measurement"] == "m"
        assert result["fields"] == {"m2 x": 1.0}

    def test_comma_without_equals_is_measurement_name(self):
        result = parse_line_protocol("meas,part x=1")
        assert result["measurement"] == "meas,part"
        assert result["tags"] == {}

    def test_tag_with_empty_key_skipped(self):
        result = parse_line_protocol("m,=v,k=2 x=1")
        assert result["tags"] == {"k": "2"}

    def test_tag_without_equals_skipped(self):
        result = parse_line_protocol("m,novalue,k=2 x=1")
        assert result["tags"] == {"k": "2"}

    def test_field_without_equals_ignored(self):
        result = parse_line_protocol("m x=1,stray")
        assert result["fields"] == {"x": 1.0}

    def test_unclosed_quote_value_kept_raw(self):
        result = parse_line_protocol('m note="abc')
        assert result["fields"] == {"note": '"abc'}

    def test_short_non_digit_tail_joins_field_value(self):
        """A short non-digit tail is not a timestamp; the space joins the field."""
        result = parse_line_protocol("m x=1 abc")
        assert result["fields"] == {"x": "1 abc"}
        assert "time" not in result

    def test_negative_digit_tail_joins_field_value(self):
        """'-5' is not isdigit() so it is not treated as a timestamp."""
        result = parse_line_protocol("m x=1 -5")
        assert result["fields"] == {"x": "1 -5"}
        assert "time" not in result

    def test_long_non_equals_tail_is_timestamp(self):
        """A long (>10 chars) tail without '=' is treated as a timestamp."""
        result = parse_line_protocol("m x=1 abcdefghijklmnop")
        assert result["fields"] == {"x": 1.0}
        assert result["time"] == "abcdefghijklmnop"

    def test_double_space_between_parts(self):
        result = parse_line_protocol("m  x=1")
        assert result["fields"] == {"x": 1.0}

    def test_trailing_backslash_kept_in_value(self):
        result = parse_line_protocol("m x=1\\")
        assert result["fields"] == {"x": "1\\"}


class TestPartSplitting:
    """Which spaces separate the measurement, fields and timestamp parts."""

    def test_quoted_spaces_do_not_start_timestamp(self):
        result = parse_line_protocol('m note="a 12345678901234567890 b",x=2i 1700000000000000000')
        assert result["fields"] == {"note": "a 12345678901234567890 b", "x": 2}
        assert result["time"] == "1700000000000000000"

    def test_timestamp_after_escaped_quote_in_string(self):
        result = parse_line_protocol('m note="a\\" 1 b" 1700000000000000000')
        assert result["fields"] == {"note": 'a" 1 b'}
        assert result["time"] == "1700000000000000000"

    def test_timestamp_after_escaped_backslash_closing_string(self):
        result = parse_line_protocol('m x=1,note="a\\\\" 1700000000000000000')
        assert result["fields"] == {"x": 1.0, "note": "a\\"}
        assert result["time"] == "1700000000000000000"

    def test_unclosed_quote_swallows_timestamp(self):
        result = parse_line_protocol('m note="abc 1700000000000000000')
        assert result["fields"] == {"note": '"abc 1700000000000000000'}
        assert "time" not in result

    def test_unclosed_quote_with_trailing_backslash(self):
        result = parse_line_protocol('m note="abc d\\')
        assert result["fields"] == {"note": '"abc d\\'}

    def test_quoted_space_in_measurement(self):
        result = parse_line_protocol('"my m",t=1 x=1')
        assert result == {"measurement": '"my m"', "tags": {"t": "1"}, "fields": {"x": 1.0}}

    def test_escaped_space_in_measurement(self):
        result = parse_line_protocol("my\\ m x=1 5")
        assert result == {"measurement": "my m", "tags": {}, "fields": {"x": 1.0}, "time": "5"}

    def test_no_fields_keeps_spaces_in_measurement(self):
        result = parse_line_protocol("m 1700000000000000000")
        assert result == {"measurement": "m 1700000000000000000", "tags": {}, "fields": {}}

    def test_equals_only_inside_quotes_starts_fields(self):
        result = parse_line_protocol('m "a=b" 123')
        assert result["measurement"] == "m"
        assert result["fields"] == {'"a': 'b"'}
        assert result["time"] == "123"

    def test_spaces_before_timestamp(self):
        result = parse_line_protocol("m x=1   123")
        assert result["fields"] == {"x": 1.0}
        assert result["time"] == "123"


class TestEscapes:
    """Escapes as the InfluxDB Line Protocol defines them, in lines from other writers."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (r"C:\\new", "C:\\new"),
            (r"C:\\new\\", "C:\\new\\"),
            (r"a\nb\tc\rd", "a\nb\tc\rd"),
            (r"\\n\n", "\\n\n"),
            (r"\\\"", '\\"'),
            (r"\d+ \w", r"\d+ \w"),  # Not escapes: the backslash is literal
        ],
    )
    def test_string_field(self, raw, expected):
        result = parse_line_protocol(f'm f="{raw}",x=1 5')
        assert result["fields"] == {"f": expected, "x": 1.0}
        assert result["time"] == "5"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (r"a\,b\ c\=d", "a,b c=d"),
            (r"C:\new", r"C:\new"),  # Only commas, spaces and '=' are escaped in tags
            (r"C:\\new", r"C:\\new"),
            (r"a\\,b", r"a\,b"),
            (r"a\\ b", r"a\ b"),
            (r"5\"", r"5\""),
        ],
    )
    def test_tag_value(self, raw, expected):
        result = parse_line_protocol(f"m,t={raw},u=z x=1 5")
        assert result == {"measurement": "m", "tags": {"t": expected, "u": "z"}, "fields": {"x": 1.0}, "time": "5"}

    def test_escaped_separators_in_names(self):
        result = parse_line_protocol(r"my\,m,a\,b=1,c\=d=2,e\ f=3 g\,h=1,i\=j=2,k\ l=3 5")
        assert result["measurement"] == "my,m"
        assert result["tags"] == {"a,b": "1", "c=d": "2", "e f": "3"}
        assert result["fields"] == {"g,h": 1.0, "i=j": 2.0, "k l": 3.0}
        assert result["time"] == "5"

    def test_other_backslashes_in_names_are_literal(self):
        result = parse_line_protocol(r"a\b\=c,d\e=1 f\\g=2")
        assert result == {"measurement": r"a\b\=c", "tags": {r"d\e": "1"}, "fields": {r"f\\g": 2.0}}

    def test_escaped_space_before_equals_in_measurement(self):
        result = parse_line_protocol(r"a=b\ c=d,t=1 x=1")
        assert result == {"measurement": "a=b c=d", "tags": {"t": "1"}, "fields": {"x": 1.0}}

    def test_quotes_in_field_keys_do_not_start_strings(self):
        result = parse_line_protocol('m,t=5" a"b="x y",c\\="d=1 5')
        assert result["tags"] == {"t": '5"'}
        assert result["fields"] == {'a"b': "x y", 'c="d': 1.0}
        assert result["time"] == "5"

    def test_single_quote_character_in_tag_is_literal(self):
        """An unpaired quote in a tag does not hide the space before the fields."""
        result = parse_line_protocol('m,size=5" x="a b",y=1 5')
        assert result["tags"] == {"size": '5"'}
        assert result["fields"] == {"x": "a b", "y": 1.0}
        assert result["time"] == "5"

    def test_quoted_space_in_tag_does_not_separate(self):
        """Not valid Line Protocol, but accepted."""
        result = parse_line_protocol('m,city="New York",u=z x=1')
        assert result["tags"] == {"city": '"New York"', "u": "z"}
        assert result["fields"] == {"x": 1.0}


# One value for each kind of special character, and the combinations that are easy to confuse
ROUND_TRIP_VALUES = [
    "C:\\new",
    "C:\\new\\",
    "\\",
    "\\\\",
    "\\n",
    'say "hi there"',
    '"',
    '\\"',
    '5" pipe',
    "tab\there",
    "trailing tab\t",
    "a,b",
    "a\\,b",
    "a b",
    "a\\ b",
    "trailing space ",
    "k=v",
    "a\\=b",
    "a, b = \\",
    "",
]
LINE_BREAK_VALUES = ["line\nbreak", "carriage\rreturn", "\r\n", "\\\n", "a\\nb\n"]
# A name cannot end with a backslash
ROUND_TRIP_NAMES = [
    "a,b",
    "a b",
    "a=b",
    'a"b',
    "a\\b",
    "a\\,b",
    "a\\ b",
    "a\\=b",
    'a\\"b',
    "a\\\\b",
    "\\n",
    '"',
    '"a b"',
    '"a b',
    'a="b',
    'a\\="b c"',
    ",",
    "=",
    " ",
    "a, b = \\ c",
    "a=b c=d",
]


class TestRoundTrip:
    """Values written by ILPIterable read back unchanged."""

    @staticmethod
    def round_trip(tmp_path, records):
        path = str(tmp_path / "data.ilp")
        with ILPIterable(path, mode="w") as target:
            target.write_bulk(records)
        with ILPIterable(path) as source:
            return list(source)

    def test_string_fields(self, tmp_path):
        records = [
            {"measurement": "m", "tags": {"u": "z"}, "fields": {"f": value, "g": 1, "h": value}, "time": "17"}
            for value in ROUND_TRIP_VALUES + LINE_BREAK_VALUES
        ]
        assert self.round_trip(tmp_path, records) == records

    def test_tags(self, tmp_path):
        records = [
            {"measurement": "m", "tags": {"t": first, "u": last}, "fields": {"f": "x y", "g": 1}, "time": "17"}
            for first, last in itertools.product(ROUND_TRIP_VALUES, repeat=2)
        ]
        assert self.round_trip(tmp_path, records) == records

    def test_short_combinations_of_special_characters(self):
        for chars in itertools.chain.from_iterable(itertools.product('\\",= \tn', repeat=n) for n in range(5)):
            value = "".join(chars)
            record = {"measurement": "m", "tags": {"t": value, "u": value}, "fields": {"f": value, "g": value}}
            assert parse_line_protocol(format_line_protocol(record)) == record

    @pytest.mark.parametrize("value", [1, "x y", '"a=b" 5', "a\\"])
    def test_names(self, tmp_path, value):
        records = [
            {
                "measurement": first,
                "tags": {last: '5"', "u": "z"},
                "fields": {first: value, last + "2": 1},
                "time": "17",
            }
            for first, last in itertools.product(ROUND_TRIP_NAMES, repeat=2)
        ]
        assert self.round_trip(tmp_path, records) == records

    def test_names_written_again_are_unchanged(self, tmp_path):
        line = r"my\ m,a\,b=1,c\=d=e\ f g\ h=1i,i\=j=t 5" + "\n"
        source_path, target_path = tmp_path / "source.ilp", tmp_path / "target.ilp"
        source_path.write_text(line)
        with ILPIterable(str(source_path)) as source, ILPIterable(str(target_path), mode="w") as target:
            target.write_bulk(list(source))
        assert target_path.read_text() == line

    def test_short_names_of_special_characters(self):
        """Names either read back unchanged or are rejected, next to values that could confuse them."""
        chars = '\\",= a'
        names = ["".join(name) for n in range(1, 4) for name in itertools.product(chars, repeat=n)]
        for name, value in itertools.product(names, ["", "a", '"', "\\", "a b\\", "a=b,c", '" "']):
            records = [
                {"measurement": name, "tags": {}, "fields": {"f": value}, "time": "17"},
                {"measurement": name, "tags": {"t": value}, "fields": {"f": value}},
                {"measurement": "m", "tags": {name: value}, "fields": {"f": value}, "time": "17"},
                {"measurement": "m", "tags": {"t": value, "u" + name: value}, "fields": {"f": 1}},
                {"measurement": "m", "tags": {"t": value}, "fields": {name: value, "g": 1}, "time": "17"},
            ]
            after_backslash = value.endswith("\\") and ("," in name or " " in name)
            for index, record in enumerate(records):
                if name.endswith("\\") or (after_backslash and index >= 3):
                    with pytest.raises(ValueError, match="cannot represent"):
                        format_line_protocol(record)
                else:
                    assert parse_line_protocol(format_line_protocol(record)) == record


class TestUnrepresentable:
    """Records that would read back as something else are rejected when written."""

    @staticmethod
    def record(measurement="m", tag_key="t", tag_value="v", field_key="f"):
        return {"measurement": measurement, "tags": {tag_key: tag_value}, "fields": {field_key: 1}}

    @pytest.mark.parametrize("text", LINE_BREAK_VALUES)
    @pytest.mark.parametrize(
        ("part", "message"),
        [
            ("measurement", "Measurement .* line break"),
            ("tag_key", "Tag key .* line break"),
            ("tag_value", "Tag value .* line break"),
            ("field_key", "Field key .* line break"),
        ],
    )
    def test_line_break(self, part, message, text):
        with pytest.raises(ValueError, match=message):
            format_line_protocol(self.record(**{part: text}))

    @pytest.mark.parametrize("part", ["measurement", "tag_key", "field_key"])
    def test_name_ending_with_backslash(self, part):
        with pytest.raises(ValueError, match="ends with a backslash"):
            format_line_protocol(self.record(**{part: "a\\"}))

    @pytest.mark.parametrize("name", ["b,c", "b c"])
    def test_separator_in_name_after_value_ending_with_backslash(self, name):
        """'t=a\\,b\\,c=1' is already the tags 't=a,b\\' and 'c=1'."""
        with pytest.raises(ValueError, match="this combination"):
            format_line_protocol(self.record(tag_value="a\\", field_key=name))
        with pytest.raises(ValueError, match="this combination"):
            format_line_protocol({"measurement": "m", "tags": {"a": "a\\", name: "1"}, "fields": {"f": 1}})

    def test_rejected_record_leaves_the_file_intact(self, tmp_path):
        path = tmp_path / "data.ilp"
        with ILPIterable(str(path), mode="w") as target:
            target.write(self.record())
            with pytest.raises(ValueError, match="line break"):
                target.write(self.record(tag_value="a\nb"))
            target.write(self.record())
        assert path.read_text() == "m,t=v f=1i\nm,t=v f=1i\n"


class TestIterableIntegration:
    def test_read_skips_malformed_lines(self, tmp_path):
        """ILPIterable.read with skip_empty=True skips unparseable lines."""
        from iterable.datatypes import ILPIterable

        path = tmp_path / "data.ilp"
        path.write_text("\n\nm1 x=1\nm2 x=2\n")
        iterable = ILPIterable(str(path))
        try:
            records = list(iterable)
        finally:
            iterable.close()
        assert [r["measurement"] for r in records] == ["m1", "m2"]

    def test_read_skip_empty_false_propagates_error(self, tmp_path):
        from iterable.datatypes import ILPIterable

        path = tmp_path / "data.ilp"
        path.write_text("m1 x=1\n")
        iterable = ILPIterable(str(path))
        try:
            next(iterable)
            with pytest.raises(StopIteration):
                iterable.read(skip_empty=False)
        finally:
            iterable.close()
