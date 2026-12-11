"""Regression tests for Node ``qs`` 6.17.2 parity.

Each class names the upstream change it covers. Declared Python divergences are noted where they apply.
"""

import typing as t
from datetime import datetime

import pytest

from qs_codec import Charset, DecodeOptions, EncodeOptions, Format, ListFormat, decode, encode


class TestLatin1Encoding:
    """``utils.encode`` in ISO-8859-1 mode (upstream ``33086e12``, #645, and the RFC 1738 parentheses)."""

    @pytest.mark.parametrize("fmt", [Format.RFC3986, Format.RFC1738, Format.WHATWG])
    def test_parentheses_are_percent_encoded_in_every_format(self, fmt: Format) -> None:
        options = EncodeOptions(charset=Charset.LATIN1, format=fmt)
        assert encode({"a": "(x)"}, options) == "a=%28x%29"
        assert encode({"(k)": "v"}, options) == "%28k%29=v"

    def test_rfc1738_still_writes_space_as_plus_with_parentheses_encoded(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1, format=Format.RFC1738)
        assert encode({"a": "(x) y"}, options) == "a=%28x%29+y"

    def test_astral_character_is_one_numeric_entity(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1)
        assert encode({"a": "😀"}, options) == "a=%26%23128512%3B"
        assert encode({"a": "x😀y"}, options) == "a=x%26%23128512%3By"
        assert encode({"😀": "1"}, options) == "%26%23128512%3B=1"

    def test_bmp_characters_outside_latin1_keep_one_entity_each(self) -> None:
        assert encode({"a": "☺ć"}, EncodeOptions(charset=Charset.LATIN1)) == "a=%26%239786%3B%26%23263%3B"

    def test_lone_surrogate_becomes_replacement_character_entity(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1)
        assert encode({"a": "\ud800"}, options) == "a=%26%2365533%3B"
        assert encode({"a": "\udc00x"}, options) == "a=%26%2365533%3Bx"
        assert encode({"a": "\ud800𐀀"}, options) == "a=%26%2365533%3B%26%2365536%3B"

    def test_astral_character_round_trips_through_the_numeric_entity_decoder(self) -> None:
        encoded = encode({"a": "😀"}, EncodeOptions(charset=Charset.LATIN1))
        decoded = decode(encoded, DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True))
        assert decoded == {"a": "😀"}

    def test_empty_values_are_returned_as_is(self) -> None:
        assert encode({"a": ""}, EncodeOptions(charset=Charset.LATIN1)) == "a="


def _comma(data: t.Any, **options: t.Any) -> str:
    return encode(data, EncodeOptions(list_format=ListFormat.COMMA, **options))


class TestCommaEncoding:
    """``arrayFormat: comma`` writes each item encoded and a literal comma separator (upstream ``6f343e58``, #338)."""

    def test_separator_is_a_literal_comma_and_item_commas_are_encoded(self) -> None:
        assert _comma({"a": ["b", "c", "d"]}) == "a=b,c,d"
        assert _comma({"a": ["c,d", "e"]}) == "a=c%2Cd,e"
        assert _comma({"a b": ["c,d", "e"]}) == "a%20b=c%2Cd,e"
        assert _comma({"a": {"b": ["c", "d"]}}) == "a%5Bb%5D=c,d"
        assert _comma({"a": [",", "", "c,d%"]}) == "a=%2C,,c%2Cd%25"

    @pytest.mark.parametrize(
        "fmt, expected",
        [
            (Format.RFC3986, "a=b%20c,d%2Ce"),
            (Format.RFC1738, "a=b+c,d%2Ce"),
            (Format.WHATWG, "a=b+c,d%2Ce"),
        ],
    )
    def test_each_item_follows_the_format(self, fmt: Format, expected: str) -> None:
        assert _comma({"a": ["b c", "d,e"]}, format=fmt) == expected

    def test_whatwg_serialization(self) -> None:
        assert _comma({"a": ["~ x", "*"]}, format=Format.WHATWG) == "a=%7E+x,*"

    def test_encode_values_only_leaves_the_key_alone(self) -> None:
        assert _comma({"a b": ["c,d", "e"]}, encode_values_only=True) == "a b=c%2Cd,e"

    def test_encode_false_writes_everything_as_is(self) -> None:
        assert _comma({"a": ["c,d", "e"]}, encode=False) == "a=c,d,e"

    def test_latin1_items_are_encoded_one_by_one(self) -> None:
        options = {"charset": Charset.LATIN1}
        assert _comma({"a": ["é", "😀", "x,y"]}, **options) == "a=%E9,%26%23128512%3B,x%2Cy"

    def test_custom_encoder_receives_each_item_not_the_joined_value(self) -> None:
        seen: t.List[t.Any] = []

        def encoder(value: t.Any, _charset: t.Optional[Charset], _format: t.Optional[Format]) -> str:
            seen.append(value)
            return f"<{value}>"

        assert _comma({"a": ["b", "c"]}, encoder=encoder) == "<a>=<b>,<c>"
        # the items first, then the key; the joined "b,c" is never passed to the encoder
        assert seen == ["b", "c", "a"]

    def test_comma_round_trip_and_decoding(self) -> None:
        assert _comma({"a": ["b,c"]}, comma_round_trip=True) == "a%5B%5D=b%2Cc"
        assert _comma({"a": ["b", "c"]}, comma_round_trip=True) == "a=b,c"
        decoded = decode("a=c%2Cd,e", DecodeOptions(comma=True))
        assert decoded == {"a": ["c,d", "e"]}

    def test_a_nested_list_is_one_item_joined_with_its_own_commas_encoded(self) -> None:
        assert _comma({"a": [[1, 2], 3]}) == "a=1%2C2,3"
        assert _comma({"a": [[1, 2], 3]}, encode=False) == "a=1,2,3"
        assert _comma({"a": [[1, [2, None]], "y"]}, encode_values_only=True) == "a=1%2C2%2C,y"
        assert _comma({"a": [[], []]}) == "a=,"

    def test_a_cyclic_nested_list_joins_as_an_empty_entry(self) -> None:
        inner: t.List[t.Any] = [1]
        inner.append(inner)
        assert _comma({"a": [inner, 2]}, encode=False) == "a=1,,2"

    def test_a_date_in_a_nested_list_uses_serialize_date(self) -> None:
        stamp = datetime(2024, 1, 2)
        assert _comma({"a": [[stamp, "x"]]}, serialize_date=lambda d: f"D{d.day}") == "a=D2%2Cx"
        assert _comma({"a": [[stamp, "x"]]}, encode=False) == "a=2024-01-02T00:00:00,x"
        assert _comma({"a": [stamp, "x"]}, serialize_date=lambda d: f"D{d.day}") == "a=D2,x"


class TestCommaEmptyStrings:
    """An array of only ``""`` is the empty string, not null (upstream ``c0f4dfe8``)."""

    @pytest.mark.parametrize(
        "options, expected",
        [
            ({"strict_null_handling": True}, "a="),
            ({"encode_values_only": True, "strict_null_handling": True}, "a="),
            ({"encode": False, "strict_null_handling": True}, "a="),
            ({"comma_round_trip": True, "strict_null_handling": True}, "a%5B%5D="),
            ({}, "a="),
        ],
    )
    def test_single_empty_string(self, options: t.Dict[str, t.Any], expected: str) -> None:
        assert _comma({"a": [""]}, **options) == expected

    def test_two_empty_strings_keep_the_separator(self) -> None:
        assert _comma({"a": ["", ""]}, strict_null_handling=True) == "a=,"
        assert _comma({"a": ["", ""]}, skip_nulls=True) == "a=,"

    def test_a_single_null_is_still_null(self) -> None:
        assert _comma({"a": [None]}, strict_null_handling=True) == "a"
        assert _comma({"a": [None]}) == "a="
        assert _comma({"a": [None]}, skip_nulls=True) == ""
        assert _comma({"a": [None, None]}, strict_null_handling=True) == "a=,"

    def test_skip_nulls_still_drops_an_empty_string_value_per_the_declared_divergence(self) -> None:
        # DIV_skipNulls_empty_string: Kotlin, Dart, .NET and Python omit an empty string under skip_nulls.
        assert _comma({"a": [""]}, skip_nulls=True) == ""
        assert encode({"a": ""}, EncodeOptions(skip_nulls=True)) == ""


class TestFilterEntries:
    """A null filter entry is skipped below the top level, too (upstream ``893c6ace``)."""

    def test_none_entries_in_a_filter_list_are_skipped_at_every_level(self) -> None:
        assert encode({"a": {"b": 1, "c": 2}}, EncodeOptions(filter=["a", None, "b", None])) == "a%5Bb%5D=1"
        assert encode({"a": [1, 2, 3]}, EncodeOptions(filter=["a", 0, None, 2])) == "a%5B0%5D=1&a%5B2%5D=3"
