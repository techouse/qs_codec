"""Regression tests for Node ``qs`` 6.17.2 parity.

Each class names the upstream change it covers. Declared Python divergences are noted where they apply.
"""

import typing as t
from datetime import datetime

import pytest

from qs_codec import Charset, DecodeKind, DecodeOptions, Duplicates, EncodeOptions, Format, ListFormat, decode, encode
from qs_codec.models.overflow_dict import OverflowDict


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
        # an empty list inside a nested list is an empty entry of that list's own join
        assert _comma({"a": [["p", [], "q"]]}) == "a=p%2C%2Cq"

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


L1 = Charset.LATIN1
UTF8 = Charset.UTF8


class TestCharsetSentinelHexCase:
    """``utf8`` sentinel in either hex case (upstream ``1bd5491a``)."""

    @pytest.mark.parametrize("sentinel", ["utf8=%e2%9c%93", "utf8=%E2%9C%93", "utf8=%E2%9c%93", "utf8=%e2%9C%93"])
    def test_utf8_sentinel_overrides_iso_charset(self, sentinel: str) -> None:
        options = DecodeOptions(charset_sentinel=True, charset=L1)
        assert decode(f"{sentinel}&a=%C3%B8", options) == {"a": "ø"}

    @pytest.mark.parametrize("sentinel", ["utf8=%26%2310003%3b", "utf8=%26%2310003%3B"])
    def test_iso_sentinel_overrides_utf8_charset(self, sentinel: str) -> None:
        options = DecodeOptions(charset_sentinel=True, charset=UTF8)
        assert decode(f"{sentinel}&a=%F8", options) == {"a": "ø"}

    def test_unknown_sentinel_value_is_dropped_and_charset_is_kept(self) -> None:
        options = DecodeOptions(charset_sentinel=True, charset=UTF8)
        assert decode("utf8=%e2%9c%94&a=b", options) == {"a": "b"}


class TestNumericEntities:
    """Numeric entities decode to U+FFFD above U+10FFFF and for a lone surrogate half (Decision A)."""

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("%26%2355296%3B", "�"),
            ("%26%2356319%3B", "�"),
            ("%26%2356320%3B", "�"),
            ("%26%2357343%3B", "�"),
            ("a%26%2355357%3Bz", "a�z"),
            ("%26%2355357%3B%26%2356832%3B", "😀"),
            ("x%26%2355357%3Bx%26%2356832%3By", "x�x�y"),
            ("%26%2356832%3B%26%2355357%3B", "��"),
            ("%26%2356320%3B%26%2356320%3B", "��"),
            ("%26%2355357%3B%26%2355357%3B%26%2356832%3B", "�😀"),
            ("%26%2355357%3B%26%2356832%3B%26%2356832%3B", "😀�"),
            ("%26%2355357%3B%26%2365%3B", "�A"),
            ("%26%231114112%3B", "�"),
            ("%26%231114172%3B", "�"),
            ("%26%234294967356%3B", "�"),
            ("%26%2399999999999999999999%3B", "�"),
            ("%26%230%3B%26%231114111%3B", "\x00\U0010ffff"),
            ("%26%2300000000000000000000128512%3B", "😀"),
        ],
    )
    def test_decoding(self, query: str, expected: str) -> None:
        options = DecodeOptions(charset=L1, interpret_numeric_entities=True)
        assert decode(f"x={query}", options) == {"x": expected}

    def test_a_very_long_digit_run_is_one_replacement_character_and_cheap(self) -> None:
        options = DecodeOptions(charset=L1, interpret_numeric_entities=True)
        assert decode(f"x=%26%23{'9' * 5000}%3B", options) == {"x": "�"}
        assert decode(f"x=a%26%23{'9' * 5000}%3Bb", options) == {"x": "a�b"}

    def test_comma_items_and_charset_sentinel(self) -> None:
        options = DecodeOptions(charset=L1, interpret_numeric_entities=True, comma=True)
        assert decode("x=%26%2355357%3B,%26%2356832%3B", options) == {"x": ["�", "�"]}
        sentinel = DecodeOptions(charset_sentinel=True, interpret_numeric_entities=True)
        assert decode("utf8=%26%2310003%3B&x=%26%2355296%3B", sentinel) == {"x": "�"}

    def test_the_latin1_encoder_output_round_trips(self) -> None:
        options = DecodeOptions(charset=L1, interpret_numeric_entities=True)
        for text in ("😀", "a😀b", "\U0010ffff", "x\ud800y"):
            wire = encode({"a": text}, EncodeOptions(charset=L1))
            expected = text.replace("\ud800", "�")
            assert decode(wire, options) == {"a": expected}

    def test_the_older_two_entity_output_still_round_trips(self) -> None:
        options = DecodeOptions(charset=L1, interpret_numeric_entities=True)
        assert decode("a=%26%2355357%3B%26%2356832%3B", options) == {"a": "😀"}


class TestSplitOnFirstEquals:
    """The key ends at the first ``=`` unless a bracket group opens before it (upstream ``b9e02ed3``)."""

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("q=%5B1%5D=2", {"q": "[1]=2"}),
            ("role=guest%5Bx%5Dy%5D=z", {"role": "guest[x]y]=z"}),
            ("role=guest%5D=admin", {"role": "guest]=admin"}),
            ("q=x%5B%5D=1", {"q": "x[]=1"}),
            ("next=/search?filter%5Bname%5D=x", {"next": "/search?filter[name]=x"}),
            ("a=%5Bx%5D=1&b=%5By%5D=2", {"a": "[x]=1", "b": "[y]=2"}),
            ("a[b]=1&c=%5B=2", {"a": {"b": "1"}, "c": "[=2"}),
        ],
    )
    def test_encoded_brackets_after_the_first_equals_belong_to_the_value(
        self, query: str, expected: t.Dict[str, t.Any]
    ) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("a[>=]=23", {"a": {">=": "23"}}),
            ("a%5B%3E=%5D=23", {"a": {">=": "23"}}),
            ("a%5Bk=v]=w", {"a": {"k=v": "w"}}),
            ("a=b[c]=d", {"a=b": {"c": "d"}}),
            ("a=1&a%5B>=]=2", {"a": ["1", {">=": "2"}]}),
        ],
    )
    def test_a_bracket_group_that_opens_before_the_first_equals_still_holds_an_equals(
        self, query: str, expected: t.Dict[str, t.Any]
    ) -> None:
        assert decode(query) == expected

    def test_a_literal_bracket_equals_in_the_raw_part_splits_at_it(self) -> None:
        assert decode("a=b]=c") == {"a=b]": "c"}

    def test_the_part_limit_and_a_regex_delimiter_use_the_same_split_for_the_raw_text(self) -> None:
        import re

        options = DecodeOptions(delimiter=re.compile("[;&]"), parameter_limit=2)
        assert decode("q=%5B1%5D=2;a%5Bk=v]=w;ignored=1", options) == {"q": "[1]=2", "a": {"k=v": "w"}}


class TestEmptyBracketKeyWithoutEquals:
    """A ``[]`` key with no ``=`` always combines (upstream ``f35f2e41``)."""

    @pytest.mark.parametrize("duplicates", [Duplicates.FIRST, Duplicates.LAST, Duplicates.COMBINE])
    def test_bare_empty_bracket_key_combines(self, duplicates: Duplicates) -> None:
        assert decode("b[]=1&b[]", DecodeOptions(duplicates=duplicates)) == {"b": ["1", ""]}
        assert decode("[]=1&[]", DecodeOptions(duplicates=duplicates)) == {"0": "1", "1": ""}

    def test_strict_null_handling_keeps_the_null(self) -> None:
        options = DecodeOptions(duplicates=Duplicates.LAST, strict_null_handling=True)
        assert decode("b[]=1&b[]", options) == {"b": ["1", None]}
        assert decode("b[]&b[]=1", options) == {"b": [None, "1"]}

    def test_a_plain_duplicate_still_follows_duplicates(self) -> None:
        assert decode("b=1&b", DecodeOptions(duplicates=Duplicates.FIRST)) == {"b": "1"}
        assert decode("b=1&b", DecodeOptions(duplicates=Duplicates.LAST)) == {"b": ""}


class TestDecodedKeyEscapeCase:
    """``%2e`` and ``%2E`` that ``decode_dot_in_keys`` decodes are the same key (upstream ``3e9e39e4``)."""

    @pytest.mark.parametrize(
        "duplicates, expected",
        [(Duplicates.LAST, {"a.b": "y"}), (Duplicates.FIRST, {"a.b": "x"}), (Duplicates.COMBINE, {"a.b": ["x", "y"]})],
    )
    def test_top_level_key(self, duplicates: Duplicates, expected: t.Dict[str, t.Any]) -> None:
        options = DecodeOptions(decode_dot_in_keys=True, duplicates=duplicates)
        assert decode("a%252eb=x&a%252Eb=y", options) == expected

    def test_dotted_and_bracketed_keys(self) -> None:
        first = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, duplicates=Duplicates.FIRST)
        assert decode("a.b%252ec=x&a.b%252Ec=y", first) == {"a": {"b.c": "x"}}
        assert decode("a[b%252ec]=x&a[b%252Ec]=y", first) == {"a": {"b.c": "x"}}

    def test_a_bare_key_and_a_valued_key_are_the_same_key(self) -> None:
        options = DecodeOptions(decode_dot_in_keys=True, duplicates=Duplicates.LAST)
        assert decode("a%252eb&a%252Eb=y", options) == {"a.b": "y"}

    def test_escapes_are_left_alone_without_decode_dot_in_keys(self) -> None:
        assert decode("a%252eb=x&a%252Eb=y") == {"a%2eb": "x", "a%2Eb": "y"}


class TestPlusAndDotKeys:
    """``+`` decodes to a space in keys and values; a dot before ``[`` or at the end stays in the key."""

    def test_plus_is_a_space_in_keys_and_values(self) -> None:
        assert decode("a+b=c+d&e=f+%2B+g") == {"a b": "c d", "e": "f + g"}

    def test_dot_before_a_bracket_group_is_literal(self) -> None:
        assert decode("a.[b]=x", DecodeOptions(allow_dots=True)) == {"a.": {"b": "x"}}
        assert decode("a.[b]=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=True)) == {"a.": {"b": "x"}}

    def test_dots_that_are_not_followed_by_a_name_stay_in_the_key(self) -> None:
        assert decode("a.=x&b..c=y", DecodeOptions(allow_dots=True)) == {"a.": "x", "b.": {"c": "y"}}

    def test_without_allow_dots_the_key_is_unchanged(self) -> None:
        assert decode("a.[b]=x") == {"a.": {"b": "x"}}


class TestDecoderReturningNone:
    """A decoder that drops a key must not leak the previous pair's value (upstream ``b0a2efb7``, #657)."""

    def test_dropped_keys_do_not_reuse_a_stale_value(self) -> None:
        def decoder(
            string: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE
        ) -> t.Any:
            if kind == DecodeKind.KEY and string in ("drop", "also-drop"):
                return None
            return string

        options = DecodeOptions(decoder=decoder)
        assert decode("a=1&drop=2&b=3", options) == {"a": "1", "b": "3"}
        assert decode("a=1&drop&b", options) == {"a": "1", "b": ""}
        assert decode("a=1&drop&also-drop=x", options) == {"a": "1"}
        assert decode("drop=1&a", options) == {"a": ""}


def _comma_decode(limit: int, **kwargs: t.Any) -> DecodeOptions:
    return DecodeOptions(comma=True, list_limit=limit, **kwargs)


class TestOverflowedListMerging:
    """Values merged into a list that went past ``list_limit`` (upstream ``50ce9607``, ``39218d29``, ``8aa63ecc``)."""

    def test_bracket_pushes_keep_filling_the_overflowed_list(self) -> None:
        assert decode("a[]=1&a[]=2&a[]=3&a[]=4", DecodeOptions(list_limit=2)) == {
            "a": {"0": "1", "1": "2", "2": "3", "3": "4"}
        }

    def test_bracket_value_joins_an_overflowed_comma_group(self) -> None:
        assert decode("a=1,2,3&a[]=4", _comma_decode(2)) == {"a": {"0": "1", "1": "2", "2": "3", "3": "4"}}
        assert decode("a[]=x&a=1,2,3", _comma_decode(2)) == {"a": {"0": "x", "1": "1", "2": "2", "3": "3"}}

    def test_oversized_comma_group_is_spread_after_an_existing_value(self) -> None:
        assert decode("a=x&a=y,z", _comma_decode(1)) == {"a": {"0": "x", "1": "y", "2": "z"}}
        assert decode("a=1,2,3&a=4,5,6", _comma_decode(2)) == {"a": {str(i): str(i + 1) for i in range(6)}}

    def test_comma_group_in_an_empty_bracket_stays_one_element(self) -> None:
        assert decode("a[]=x&a[]=y,z", _comma_decode(0)) == {"a": {"0": "x", "1": ["y", "z"]}}

    def test_object_input_comma_value_past_the_limit_is_an_overflow_mapping(self) -> None:
        result = decode({"a": "y,z", "b": "x"}, _comma_decode(1))
        assert result == {"a": {"0": "y", "1": "z"}, "b": "x"}
        assert isinstance(result["a"], OverflowDict)
        assert decode({"a[0]": "y,z,w"}, _comma_decode(2)) == {"a": [{"0": "y", "1": "z", "2": "w"}]}

    def test_object_input_comma_value_past_the_strict_limit_raises(self) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode({"a": "y,z"}, _comma_decode(1, raise_on_limit_exceeded=True))

    def test_a_mapping_at_a_taken_index_merges_into_the_mapping_already_there(self) -> None:
        # `a[0][y]` meets the mapping at index 0 of the overflowed list: the two merge, nothing is appended
        assert decode("a[0][x]=1&a[]=2&a[0][y]=3", DecodeOptions(list_limit=1)) == {
            "a": {"0": {"x": "1", "y": "3"}, "1": "2"}
        }
        assert decode("a[0][x]=1&a[]=2&a[]=3&a[0][y]=4", DecodeOptions(list_limit=2)) == {
            "a": {"0": {"x": "1", "y": "4"}, "1": "2", "2": "3"}
        }


class TestIndexPastTheLimit:
    """An index past ``list_limit`` stays the key it was given (upstream ``ef0610ee``, ``125cb24c``)."""

    def test_plain_value_before_an_index_past_the_limit(self) -> None:
        assert decode("a=y&a[21]=x") == {"a": {"0": "y", "21": "x"}}
        assert decode("a=1&a[5]=2", DecodeOptions(list_limit=2)) == {"a": {"0": "1", "5": "2"}}

    def test_plain_value_after_an_index_past_the_limit(self) -> None:
        assert decode("a[21]=x&a=y") == {"a": {"21": "x", "22": "y"}}

    def test_pushes_after_a_sparse_overflow_use_the_next_free_index(self) -> None:
        assert decode("a[0]=x&a[19]=y&a[]=z", DecodeOptions(list_limit=2)) == {"a": {"0": "x", "19": "y", "20": "z"}}
        assert decode("a[5]=x&a[]=y&a[]=z", DecodeOptions(list_limit=3)) == {"a": {"0": "y", "1": "z", "5": "x"}}

    def test_holes_do_not_count_toward_the_limit(self) -> None:
        assert decode("a[1]=x&a=y", DecodeOptions(list_limit=2)) == {"a": ["x", "y"]}
        assert decode("a=s&a[1]=x", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)) == {"a": ["s", "x"]}


class TestFalsyValuesMerge:
    """A falsy value that meets another value is kept (upstream ``c388d277``, #651)."""

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("m[a]=1&m", {"m": [{"a": "1"}, ""]}),
            ("m[a]=1&m=0", {"m": [{"a": "1"}, "0"]}),
            ("m=&m[a]=1", {"m": ["", {"a": "1"}]}),
            ("a=0&a[b]=1", {"a": ["0", {"b": "1"}]}),
        ],
    )
    def test_query_string(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    def test_null_from_strict_null_handling_is_kept(self) -> None:
        assert decode("m[a]=1&m", DecodeOptions(strict_null_handling=True)) == {"m": [{"a": "1"}, None]}

    @pytest.mark.parametrize(
        "source, expected",
        [
            ({"a[0]": "x", "a": 0}, {"a": ["x", 0]}),
            ({"a[b]": 1, "a": "", "c": False}, {"a": [{"b": 1}, ""], "c": False}),
        ],
    )
    def test_object_input(self, source: t.Mapping[str, t.Any], expected: t.Mapping[str, t.Any]) -> None:
        assert decode(source) == expected

    def test_legacy_non_strict_merge_still_ignores_a_falsy_scalar_for_a_mapping(self) -> None:
        # Declared divergence (S3_84): with `strict_merge=False` only a non-empty string becomes a key of the mapping.
        assert decode("a[b]=c&a=", DecodeOptions(strict_merge=False)) == {"a": {"b": "c"}}
        assert decode("a[b]=c&a", DecodeOptions(strict_merge=False, strict_null_handling=True)) == {"a": {"b": "c"}}
        assert decode("a[b]=c&a=d", DecodeOptions(strict_merge=False)) == {"a": {"b": "c", "d": True}}

    def test_legacy_non_strict_merge_treats_float_zero_and_nan_like_zero_for_a_mapping(self) -> None:
        # Declared divergence (S3_84, README "Python-specific semantics"): `0.0` and `NaN` are merge no-ops like `0`,
        # and any other non-string scalar keeps the 1.x `[target, source]` pair. Node qs 6.17.2 makes them keys.
        loose = DecodeOptions(strict_merge=False)
        for falsy in (0.0, -0.0, float("nan")):
            assert decode({"a[b]": "c", "a": falsy}, loose) == {"a": {"b": "c"}}
        for kept in (1.5, True):
            assert decode({"a[b]": "c", "a": kept}, loose) == {"a": [{"b": "c"}, kept]}


class TestStrictMergeConflicts:
    """``strict_merge`` conflicts append in either order (upstream ``a1810d0d``)."""

    def test_object_first(self) -> None:
        assert decode("a[b]=1&a=x&a[c]=2") == {"a": {"0": {"b": "1"}, "1": "x", "c": "2"}}
        assert decode("a[b]=1&a=x&[a]=3&a[c]=2") == {"a": {"0": {"b": "1"}, "1": "x", "2": "3", "c": "2"}}

    def test_primitive_first(self) -> None:
        assert decode("a=x&a[b]=1&a[c]=2&[a]=3") == {"a": {"0": "x", "1": {"b": "1"}, "2": "3", "c": "2"}}

    def test_a_single_conflict_stays_a_list(self) -> None:
        assert decode("a=x&a[b]=1") == {"a": ["x", {"b": "1"}]}

    def test_strict_limit_applies_to_the_appended_conflicts(self) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=p&a[z]=o&a[y]=q&[a]=r", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))


class TestOpaqueAndCyclicObjectInput:
    """Object input merges (upstream ``5f35b1a6``, ``32d0ea54``)."""

    def test_opaque_value_sharing_a_key_with_a_bracket_key_is_kept_as_a_value(self) -> None:
        moment = datetime(1970, 1, 1)
        assert decode({"a": moment, "a[b]": "x"}) == {"a": [moment, {"b": "x"}]}
        assert decode({"a[b]": "x", "a": moment}) == {"a": [{"b": "x"}, moment]}
        assert decode({"a[0]": "x", "a": moment}) == {"a": ["x", moment]}
        assert decode({"a": "x", "a[]": moment}) == {"a": ["x", moment]}

    def test_cyclic_object_input_merge_terminates(self) -> None:
        cyclic: t.Dict[str, t.Any] = {"x": 1}
        cyclic["me"] = cyclic
        result = decode({"a": cyclic, "a[y]": 2})
        assert sorted(result["a"]) == ["me", "x", "y"]
        assert result["a"]["x"] == 1 and result["a"]["y"] == 2


class TestUpstreamBoundaryAndDefaultCases:
    """Cases upstream pinned after #647 and in the surrounding test-only commits."""

    def test_exactly_parameter_limit_parameters_do_not_raise(self) -> None:
        options = DecodeOptions(parameter_limit=2, raise_on_limit_exceeded=True)
        assert decode("a=1&b=2", options) == {"a": "1", "b": "2"}
        with pytest.raises(ValueError, match="Parameter limit exceeded"):
            decode("a=1&b=2&c=3", options)

    def test_custom_decoder_gets_the_charset_chosen_by_the_sentinel(self) -> None:
        seen: t.Set[t.Tuple[t.Optional[Charset], DecodeKind]] = set()

        def decoder(value: t.Optional[str], charset: t.Optional[Charset], kind: DecodeKind) -> t.Optional[str]:
            seen.add((charset, kind))
            return value

        decode("utf8=%26%2310003%3B&a=b", DecodeOptions(charset_sentinel=True, decoder=decoder))
        assert seen == {(Charset.LATIN1, DecodeKind.KEY), (Charset.LATIN1, DecodeKind.VALUE)}

    def test_utf8_parameter_is_a_normal_key_without_the_sentinel_option(self) -> None:
        assert decode("utf8=%E2%9C%93&a=b") == {"utf8": "✓", "a": "b"}

    def test_rfc1738_encodes_exclamation_mark_and_apostrophe_like_rfc3986(self) -> None:
        assert encode({"a": "!'"}, EncodeOptions(format=Format.RFC1738)) == "a=%21%27"

    def test_default_encoder_arguments(self) -> None:
        seen: t.Set[t.Tuple[t.Optional[Charset], t.Optional[Format]]] = set()

        def encoder(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:  # noqa: A002
            seen.add((charset, format))
            return str(value)

        encode({"a": {"b": "c"}}, EncodeOptions(encoder=encoder))
        assert seen == {(Charset.UTF8, Format.RFC3986)}

    @pytest.mark.parametrize(
        "source, options, expected",
        [
            ({"a%20b": "c"}, EncodeOptions(encode=False, format=Format.RFC1738), "a+b=c"),
            ({"a": "x%20y"}, EncodeOptions(encode=False, format=Format.WHATWG), "a=x+y"),
            ({"a": {"b%20c": "d%20e"}}, EncodeOptions(encode=False, format=Format.RFC1738), "a[b+c]=d+e"),
            ({"a%20b": "b c"}, EncodeOptions(encode=False, format=Format.RFC1738), "a+b=b c"),
            ({"a%20b": "c%20d"}, EncodeOptions(encode_values_only=True, format=Format.RFC1738), "a+b=c%2520d"),
            ({"a%20b": "c d"}, EncodeOptions(encode_values_only=True, format=Format.WHATWG), "a+b=c+d"),
            (
                {"a": ["x%20y", "z"]},
                EncodeOptions(list_format=ListFormat.COMMA, encode=False, format=Format.RFC1738),
                "a=x+y,z",
            ),
        ],
    )
    def test_unencoded_text_with_an_encoded_space_is_written_with_a_plus(
        self, source: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(source, options) == expected


class TestEncodeUtilsEmptyValues:
    """``utils.encode`` and empty values (upstream ``814f7cef``): only empty strings and lists are empty.

    Python's encoder writes no text for a type it cannot encode, so a mapping that merely has no entries or a ``length``
    key is no different from any other mapping, and there is no JavaScript ``length`` duck typing (Decision D10).
    """

    @pytest.mark.parametrize("empty", ["", [], ()])
    def test_empty_string_and_empty_sequences_encode_to_nothing(self, empty: t.Any) -> None:
        from qs_codec.utils.encode_utils import EncodeUtils

        assert EncodeUtils.encode(empty) == ""

    def test_mapping_in_a_comma_list_writes_an_empty_item_when_encoding(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA)
        assert encode({"a": ["b", {"length": 0}, "c"]}, options) == "a=b,,c"
        assert encode({"a": ["b", {"toString": "x"}, "c"]}, EncodeOptions(list_format=ListFormat.COMMA)) == "a=b,,c"

    def test_nested_filter_list_skips_none_and_undefined_entries(self) -> None:
        from qs_codec.models.undefined import UNDEFINED

        assert encode({"a": {None: "visible", "a": "yes"}}, EncodeOptions(filter=["a", None])) == "a%5Ba%5D=yes"
        assert (
            encode({"a": {UNDEFINED: "visible", "a": "yes"}}, EncodeOptions(filter=["a", UNDEFINED]))  # type: ignore[list-item]
            == "a%5Ba%5D=yes"
        )
        assert (
            encode(
                {"a": {None: "visible", "b": "2", "a": "1"}},
                EncodeOptions(filter=["b", None, "a"], sort=lambda x, y: (x > y) - (x < y)),
            )
            == "a%5Ba%5D=1&a%5Bb%5D=2"
        )

    def test_strict_merge_conflict_preserves_shared_and_cyclic_mapping_identity(self) -> None:
        shared: t.Dict[str, t.Any] = {"k": "v"}
        result = decode({"a": shared, "alias": shared, "[a]": 7, "a[0][z]": "1"})
        assert result["a"][0] is result["alias"]
        assert result["alias"] == {"k": "v", "z": "1"}
        assert shared == {"k": "v"}

        cyclic: t.Dict[str, t.Any] = {}
        cyclic["self"] = cyclic
        cycled = decode({"a": cyclic, "[a]": 7})
        assert cycled["a"][0]["self"] is cycled["a"][0]


class TestRootNumericKeyOrdering:
    """String decode visits canonical JS array indices (0..2^32-2) ascending before bracket keys (Node Object.keys)."""

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("[]=x&0=y", {"0": ["y", "x"]}),
            ("0=y&[]=x", {"0": ["y", "x"]}),
            ("[0]=x&0=y", {"0": ["y", "x"]}),
            ("0=y&[0]=x", {"0": ["y", "x"]}),
            ("[0][2]=x&0=y", {"0": ["y", "x"]}),
            ("[4294967294]=x&4294967294=y", {"4294967294": ["y", "x"]}),
            ("[4294967295]=x&4294967295=y", {"4294967295": ["x", "y"]}),
            ("[01]=x&01=y", {"01": ["x", "y"]}),
            ("[]=x&[]=z&1=y&0=w", {"0": ["w", "x"], "1": ["y", "z"]}),
            ("[][b]=x&0=y", {"0": ["y", {"b": "x"}]}),
        ],
    )
    def test_root_numeric_collisions_follow_js_object_keys_order(
        self, query: str, expected: t.Dict[str, t.Any]
    ) -> None:
        assert decode(query) == expected

    def test_sparse_overflow_and_strict_limits_preserve_order(self) -> None:
        assert decode("[0][10]=x&0=y", DecodeOptions(list_limit=20)) == {"0": ["y", "x"]}
        assert decode("[]=x&0=y", DecodeOptions(list_limit=1, comma=True)) == {"0": {"0": "y", "1": "x"}}
        assert decode("[3]=&[0][1]=&[]=y", DecodeOptions(list_limit=2)) == {"0": ["", "y"], "3": ""}
        assert decode("[]=x&[2]=&[]=x&[]=1,2,3", DecodeOptions(list_limit=2, comma=True)) == {
            "0": "x",
            "1": "x",
            "2": {"0": "1", "1": "2", "2": "3", "3": ""},
        }
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("[]=x&0=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))


class TestPlainAndBracketSpellingsOfOneKey:
    """A key sent both plain and with ``[]`` (upstream ``33059e1``; expected values from Node ``qs`` 6.17.2).

    The upstream cases that need options added after 6.17.2 (``strictEmptyHandling``, ``emptyValue``,
    ``allowEmptyKeys``), Symbol keys or JavaScript prototype keys are not ported.
    """

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[]=x&a[]=z&a=y", DecodeOptions(), {"a": ["x", "z", "y"]}, id="trailing-plain-last"),
            pytest.param("a[]=x&a=y", DecodeOptions(depth=0), {"a[]": "x", "a": "y"}, id="depth-0-literal-keys"),
            pytest.param("a[]&a=x", DecodeOptions(allow_empty_lists=True), {"a": ["x"]}, id="bare-brackets-empty"),
            pytest.param("a[0]=x&a[0][]=y", DecodeOptions(), {"a": ["x", ["y"]]}, id="index-plus-brackets-nests"),
            pytest.param("a[]=x&a[][]=y", DecodeOptions(), {"a": ["x", "y"]}, id="brackets-plus-more-brackets"),
            pytest.param("a[][b]=x&a[][b][]=y", DecodeOptions(), {"a": [{"b": ["x", "y"]}]}, id="brackets-inside"),
            pytest.param("a[]x=v0&a[1]=v1&a[]x[]=v2", DecodeOptions(), {"a": ["v0", "v1", "v2"]}, id="text-after"),
            pytest.param("a[]=x&a=y&a[b]=z", DecodeOptions(), {"a": {"0": "x", "1": "y", "b": "z"}}, id="named"),
            pytest.param(
                "a[]=x&a=y&a.b=z",
                DecodeOptions(allow_dots=True),
                {"a": {"0": "x", "1": "y", "b": "z"}},
                id="named-with-dot",
            ),
            pytest.param(
                "a=x,y&a=z&a[]=w",
                DecodeOptions(comma=True, list_limit=1),
                {"a": {"0": "x", "1": "y", "2": "z", "3": "w"}},
                id="comma-group-past-limit-each-value-once",
            ),
        ],
    )
    def test_both_spellings_combine_like_node(self, query: str, options: DecodeOptions, expected: t.Any) -> None:
        assert decode(query, options) == expected

    def test_a_key_the_decoder_renames_joins_the_other_spellings(self) -> None:
        from qs_codec.utils.decode_utils import DecodeUtils

        def renaming(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
            decoded = DecodeUtils.decode(value, charset=charset)
            return "b" if kind == DecodeKind.KEY and decoded == "a[]" else decoded

        assert decode("a[]=1&b=2&b[]=3", DecodeOptions(decoder=renaming)) == {"b": ["1", "2", "3"]}

    def test_strict_depth_still_raises_for_another_key(self) -> None:
        with pytest.raises(IndexError):
            decode("a[]=x&a=y&b[c][d]=1", DecodeOptions(depth=1, strict_depth=True))

    def test_a_list_the_decoder_returns_twice_is_not_mutated(self) -> None:
        shared = ["s"]

        def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
            return shared if kind == DecodeKind.VALUE and value == "S" else value

        # Updated from Node qs 6.17.2 (["s", "s", "x"]) to upstream 0ca5fa89 (["s", "x", "s"]).
        assert decode("a=S&a[]=x&a=S", DecodeOptions(decoder=decoder)) == {"a": ["s", "x", "s"]}
        assert shared == ["s"]


class TestPlainAndBracketInputOrder0ca5fa89:
    """Upstream Node ``qs`` commit ``0ca5fa89``: keep input order when plain and ``[]`` values share a key.

    Expected values are verified against Node ``qs`` at ``0ca5fa89e37c973dfbabb3697bd01b8f9cd25b30`` (which
    intentionally differs from pinned ``6.17.2`` for interleaved plain and ``[]`` spellings).
    Cases requiring unreleased post-6.17.2 options (``strictEmptyHandling``/``emptyValue``) or JS non-string
    key coercion (``numericDecoder`` returning ``int``) are excluded.
    """

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[]=x&a=y&a[]=z", DecodeOptions(), {"a": ["x", "y", "z"]}, id="plain-between-brackets"),
            pytest.param("a=x&a[]=y&a=z", DecodeOptions(), {"a": ["x", "y", "z"]}, id="bracket-between-plains"),
            pytest.param(
                "a[]=x&a=y&a[]=z&a[]=w",
                DecodeOptions(),
                {"a": ["x", "y", "z", "w"]},
                id="several-brackets-after-plain",
            ),
            pytest.param(
                "a[]=x&a=y&a[]=z",
                DecodeOptions(list_limit=1),
                {"a": {"0": "x", "1": "y", "2": "z"}},
                id="past-limit-brackets-first",
            ),
            pytest.param(
                "a=x&a[]=y&a=z&a=w",
                DecodeOptions(list_limit=1),
                {"a": {"0": "x", "1": "y", "2": "z", "3": "w"}},
                id="past-limit-plain-first",
            ),
            pytest.param("a[b]=x&a[b][]=y&a[b]=z", DecodeOptions(), {"a": {"b": ["x", "y", "z"]}}, id="nested-key"),
            pytest.param(
                "a[x]&a[x][]&a[x]=",
                DecodeOptions(strict_null_handling=True),
                {"a": {"x": [None, None, ""]}},
                id="bare-and-empty-strict-null",
            ),
            pytest.param(
                "a=v0&a[]=v1,v2&a=v3",
                DecodeOptions(comma=True),
                {"a": ["v0", ["v1", "v2"], "v3"]},
                id="comma-group-under-brackets",
            ),
            pytest.param(
                "a=1,2&a[]=x&a=3",
                DecodeOptions(comma=True),
                {"a": ["1", "2", "x", "3"]},
                id="comma-first-then-bracket-then-plain",
            ),
            pytest.param(
                "a[]=1,2&a=x&a[]=3,4",
                DecodeOptions(comma=True),
                {"a": [["1", "2"], "x", ["3", "4"]]},
                id="bracket-comma-plain-bracket-comma",
            ),
            pytest.param(
                "a=1,2,3&a[]=x&a=y",
                DecodeOptions(comma=True, list_limit=2),
                {"a": {"0": "1", "1": "2", "2": "3", "3": "x", "4": "y"}},
                id="comma-overflow-then-mixed",
            ),
            pytest.param("b=x&b[]=y&b=z&=w", DecodeOptions(), {"b": ["x", "y", "z"]}, id="empty-key-elsewhere"),
            pytest.param(
                "a.b=x&a.b[]=y&a.b=z",
                DecodeOptions(allow_dots=True),
                {"a": {"b": ["x", "y", "z"]}},
                id="allow-dots-interleaved",
            ),
            pytest.param(
                "a[b%252ec]=x&a[b%252Ec][]=y&a[b%252ec]=z",
                DecodeOptions(decode_dot_in_keys=True),
                {"a": {"b.c": ["x", "y", "z"]}},
                id="decode-dot-in-keys-escaped-case",
            ),
            pytest.param(
                "a[]&a=x&a[]=y",
                DecodeOptions(allow_empty_lists=True),
                {"a": ["", "x", "y"]},
                id="allow-empty-lists-multi",
            ),
            pytest.param(
                "a[]&a=x&a[]",
                DecodeOptions(allow_empty_lists=True, strict_null_handling=True),
                {"a": [None, "x", None]},
                id="allow-empty-lists-strict-null-multi",
            ),
            pytest.param(
                "a=x&a[]=y&a=z",
                DecodeOptions(list_limit=0),
                {"a": {"0": "x", "1": "y", "2": "z"}},
                id="list-limit-zero",
            ),
            pytest.param(
                "5[]=x&b=1&5=y",
                DecodeOptions(),
                {"5": ["x", "y"], "b": "1"},
                id="two-token-numeric-key-brackets-first",
            ),
            pytest.param(
                "a[\u0661]=x&a[\u0661][]=y&a[\u0661]=z",
                DecodeOptions(),
                {"a": {"\u0661": ["x", "y", "z"]}},
                id="arabic-indic-digit-folds-ascii-only-guard",
            ),
            # Python treats prototype-named keys and substrings uniformly as ordinary string keys.
            pytest.param(
                "__proto__[]=x&__proto__=y&__proto__[]=z",
                DecodeOptions(),
                {"__proto__": ["x", "y", "z"]},
                id="proto-key-uniform-ordinary-folding",
            ),
            pytest.param(
                "x__proto__y=1&x__proto__y[]=2&x__proto__y=3",
                DecodeOptions(),
                {"x__proto__y": ["1", "2", "3"]},
                id="embedded-proto-substring-uniform-ordinary-folding",
            ),
            # Non-folding controls (must stay identical to 6.17.2 and 0ca5fa89).
            pytest.param(
                "a[]=x&a=y&a[]=z",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"a": ["x", "z", "y"]},
                id="control-duplicates-first",
            ),
            pytest.param(
                "a=x&a[]=y&a=z",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"a": ["z", "y"]},
                id="control-duplicates-last",
            ),
            pytest.param(
                "a=x&a[]=y&a=z",
                DecodeOptions(parse_lists=False),
                {"a": {"0": ["x", "y"], "1": "z"}},
                id="control-parse-lists-false",
            ),
            pytest.param(
                "a[]&a=x",
                DecodeOptions(allow_empty_lists=True, strict_null_handling=True),
                {"a": ["x"]},
                id="control-allow-empty-lists-single-strict-null",
            ),
            pytest.param(
                "a[0]=x&a[0][]=y&a[0]=z",
                DecodeOptions(),
                {"a": [["x", "z", "y"]]},
                id="control-ascii-index-not-folded",
            ),
            pytest.param(
                "a[01]=x&a[01][]=y&a[01]=z",
                DecodeOptions(),
                {"a": {"01": ["x", "z", "y"]}},
                id="control-leading-zero-digits-not-folded",
            ),
            pytest.param(
                "a=w&a[b]=x&a[b][]=y&a[b]=z",
                DecodeOptions(),
                {"a": {"0": "w", "1": {"b": ["x", "z"]}, "b": ["y"]}},
                id="control-ancestor-ends-not-folded",
            ),
            pytest.param(
                "a[b]=x&a[b][]=y&a[b]=z",
                DecodeOptions(depth=1),
                {"a": {"b": {"0": "x", "1": "z", "[]": "y"}}},
                id="control-depth-truncation-not-folded",
            ),
            pytest.param(
                "a[]=x&a=y&a[]=z&a[b]=w",
                DecodeOptions(),
                {"a": {"0": "x", "1": "z", "2": "y", "b": "w"}},
                id="control-named-sibling-not-folded",
            ),
            pytest.param(
                "a[][b]=x&a[][b][]=y&a[][b]=z",
                DecodeOptions(),
                {"a": [{"b": ["x", "z", "y"]}]},
                id="control-inner-brackets-not-folded",
            ),
        ],
    )
    def test_interleaved_plain_and_bracket_cases(self, query: str, options: DecodeOptions, expected: t.Any) -> None:
        assert decode(query, options) == expected

    def test_survivor_preserves_insertion_order_with_surrounding_keys(self) -> None:
        r1 = decode("a[]=x&b=1&a=y&a[]=z&c=2")
        assert list(r1.keys()) == ["a", "b", "c"]
        assert r1 == {"a": ["x", "y", "z"], "b": "1", "c": "2"}

        r2 = decode("b=1&a=x&c=2&a[]=y&a=z")
        assert list(r2.keys()) == ["b", "a", "c"]
        assert r2 == {"b": "1", "a": ["x", "y", "z"], "c": "2"}

    def test_simultaneous_folded_groups_preserve_order(self) -> None:
        res = decode("p[]=1&q=a&p=2&r=ok&q[]=b&p[]=3&q=c")
        assert list(res.keys()) == ["p", "q", "r"]
        assert res == {"p": ["1", "2", "3"], "q": ["a", "b", "c"], "r": "ok"}

    def test_renaming_decoder_to_bracket_spelling(self) -> None:
        from qs_codec.utils.decode_utils import DecodeUtils

        def renaming(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
            decoded = DecodeUtils.decode(value, charset=charset)
            return "a[]" if kind == DecodeKind.KEY and decoded == "x" else decoded

        assert decode("a[]=1&a=2&x=3", DecodeOptions(decoder=renaming)) == {"a": ["1", "2", "3"]}

    def test_strict_depth_and_limit_error_precedence(self) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=x&a[]=y&a=z", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                "a[]=x&a=y&b[c][d]=1",
                DecodeOptions(depth=1, strict_depth=True, list_limit=1, raise_on_limit_exceeded=True),
            )

        with pytest.raises(IndexError):
            decode(
                "b[c][d]=1&a[]=x&a=y",
                DecodeOptions(depth=1, strict_depth=True, list_limit=1, raise_on_limit_exceeded=True),
            )

    def test_comma_spread_alias_identity_unfolded_vs_folded(self) -> None:
        # M17/M23: unfolded `a=0&a=S,S` shallow-copies each spread entry via CommaOverflowDict,
        # whereas folded `a=S,S&a[]=x` and `a=0&a[]=x&a=S,S` replay the pre-overflow list [S, S]
        # so `_copy_input` preserves shared alias identity across the copied entries (detaching caller).
        nested = [1]
        shared = {"k": nested}

        def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
            return shared if kind == DecodeKind.VALUE and value == "S" else value

        opts = DecodeOptions(comma=True, list_limit=1, decoder=decoder)

        unfolded = decode("a=0&a=S,S", opts)
        assert unfolded == {"a": {"0": "0", "1": {"k": [1]}, "2": {"k": [1]}}}
        assert unfolded["a"]["1"] is not shared
        assert unfolded["a"]["1"] is not unfolded["a"]["2"]
        assert unfolded["a"]["1"]["k"] is unfolded["a"]["2"]["k"]
        assert unfolded["a"]["1"]["k"] is not nested

        folded_first = decode("a=S,S&a[]=x", opts)
        assert folded_first == {"a": {"0": {"k": [1]}, "1": {"k": [1]}, "2": "x"}}
        assert folded_first["a"]["0"] is not shared
        assert folded_first["a"]["0"] is folded_first["a"]["1"]
        assert folded_first["a"]["0"]["k"] is not nested

        folded_later = decode("a=0&a[]=x&a=S,S", opts)
        assert folded_later == {"a": {"0": "0", "1": "x", "2": {"k": [1]}, "3": {"k": [1]}}}
        assert folded_later["a"]["2"] is not shared
        assert folded_later["a"]["2"] is folded_later["a"]["3"]
        assert folded_later["a"]["2"]["k"] is not nested
        assert shared == {"k": [1]}
        assert nested == [1]

    def test_borrowed_overflow_dict_as_first_folded_value_is_not_mutated(self) -> None:
        borrowed = decode("a=1,2", DecodeOptions(comma=True, list_limit=1))["a"]

        def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
            return borrowed if kind == DecodeKind.VALUE and value == "B" else value

        res = decode("a=B&a[]=x&a=y", DecodeOptions(list_limit=1, decoder=decoder))
        assert res == {"a": {"0": "1", "1": "2", "2": "x", "3": "y"}}
        assert borrowed == {"0": "1", "1": "2"}
