import copy
import pickle
import re
import sys
import typing as t
from types import MappingProxyType

import pytest

from qs_codec.constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from qs_codec.enums.charset import Charset
from qs_codec.enums.format import Format
from qs_codec.models.decode_options import DecodeOptions
from qs_codec.models.overflow_dict import (
    ConflictDict,
    ConflictList,
    OverflowDict,
    parse_bounded_decimal_index,
    parse_canonical_index,
)
from qs_codec.models.undefined import Undefined
from qs_codec.utils.decode_utils import DecodeUtils
from qs_codec.utils.encode_utils import EncodeUtils
from qs_codec.utils.merge_support import SparseList
from qs_codec.utils.utils import Utils


class TestUtils:
    def test_hex_table(self) -> None:
        assert EncodeUtils.HEX_TABLE == (
            "%00",
            "%01",
            "%02",
            "%03",
            "%04",
            "%05",
            "%06",
            "%07",
            "%08",
            "%09",
            "%0A",
            "%0B",
            "%0C",
            "%0D",
            "%0E",
            "%0F",
            "%10",
            "%11",
            "%12",
            "%13",
            "%14",
            "%15",
            "%16",
            "%17",
            "%18",
            "%19",
            "%1A",
            "%1B",
            "%1C",
            "%1D",
            "%1E",
            "%1F",
            "%20",
            "%21",
            "%22",
            "%23",
            "%24",
            "%25",
            "%26",
            "%27",
            "%28",
            "%29",
            "%2A",
            "%2B",
            "%2C",
            "%2D",
            "%2E",
            "%2F",
            "%30",
            "%31",
            "%32",
            "%33",
            "%34",
            "%35",
            "%36",
            "%37",
            "%38",
            "%39",
            "%3A",
            "%3B",
            "%3C",
            "%3D",
            "%3E",
            "%3F",
            "%40",
            "%41",
            "%42",
            "%43",
            "%44",
            "%45",
            "%46",
            "%47",
            "%48",
            "%49",
            "%4A",
            "%4B",
            "%4C",
            "%4D",
            "%4E",
            "%4F",
            "%50",
            "%51",
            "%52",
            "%53",
            "%54",
            "%55",
            "%56",
            "%57",
            "%58",
            "%59",
            "%5A",
            "%5B",
            "%5C",
            "%5D",
            "%5E",
            "%5F",
            "%60",
            "%61",
            "%62",
            "%63",
            "%64",
            "%65",
            "%66",
            "%67",
            "%68",
            "%69",
            "%6A",
            "%6B",
            "%6C",
            "%6D",
            "%6E",
            "%6F",
            "%70",
            "%71",
            "%72",
            "%73",
            "%74",
            "%75",
            "%76",
            "%77",
            "%78",
            "%79",
            "%7A",
            "%7B",
            "%7C",
            "%7D",
            "%7E",
            "%7F",
            "%80",
            "%81",
            "%82",
            "%83",
            "%84",
            "%85",
            "%86",
            "%87",
            "%88",
            "%89",
            "%8A",
            "%8B",
            "%8C",
            "%8D",
            "%8E",
            "%8F",
            "%90",
            "%91",
            "%92",
            "%93",
            "%94",
            "%95",
            "%96",
            "%97",
            "%98",
            "%99",
            "%9A",
            "%9B",
            "%9C",
            "%9D",
            "%9E",
            "%9F",
            "%A0",
            "%A1",
            "%A2",
            "%A3",
            "%A4",
            "%A5",
            "%A6",
            "%A7",
            "%A8",
            "%A9",
            "%AA",
            "%AB",
            "%AC",
            "%AD",
            "%AE",
            "%AF",
            "%B0",
            "%B1",
            "%B2",
            "%B3",
            "%B4",
            "%B5",
            "%B6",
            "%B7",
            "%B8",
            "%B9",
            "%BA",
            "%BB",
            "%BC",
            "%BD",
            "%BE",
            "%BF",
            "%C0",
            "%C1",
            "%C2",
            "%C3",
            "%C4",
            "%C5",
            "%C6",
            "%C7",
            "%C8",
            "%C9",
            "%CA",
            "%CB",
            "%CC",
            "%CD",
            "%CE",
            "%CF",
            "%D0",
            "%D1",
            "%D2",
            "%D3",
            "%D4",
            "%D5",
            "%D6",
            "%D7",
            "%D8",
            "%D9",
            "%DA",
            "%DB",
            "%DC",
            "%DD",
            "%DE",
            "%DF",
            "%E0",
            "%E1",
            "%E2",
            "%E3",
            "%E4",
            "%E5",
            "%E6",
            "%E7",
            "%E8",
            "%E9",
            "%EA",
            "%EB",
            "%EC",
            "%ED",
            "%EE",
            "%EF",
            "%F0",
            "%F1",
            "%F2",
            "%F3",
            "%F4",
            "%F5",
            "%F6",
            "%F7",
            "%F8",
            "%F9",
            "%FA",
            "%FB",
            "%FC",
            "%FD",
            "%FE",
            "%FF",
        )

    @pytest.mark.parametrize(
        "decoded, encoded, format",
        [
            ("foo+bar", "foo%2Bbar", None),
            ("foo-bar", "foo-bar", None),
            ("foo_bar", "foo_bar", None),
            ("foo~bar", "foo~bar", None),
            ("foo.bar", "foo.bar", None),
            ("foo bar", "foo%20bar", None),
            ("foo(bar)", "foo%28bar%29", None),
            ("foo(bar)", "foo(bar)", Format.RFC1738),
            ([1, 2], "", None),
            ({"a": "b"}, "", None),
            (("a", "b"), "", None),
            (1, "1", None),
            (1.0, "1", None),
            (True, "true", None),
            ("", "", None),
            ("(abc)", "%28abc%29", None),
            ("\x28\x29", "%28%29", None),
            ("\x28\x29", "()", Format.RFC1738),
            ("Āက豈", "%C4%80%E1%80%80%EF%A4%80", None),
            ("💩", "%F0%9F%92%A9", None),
            ("abc 123 💩", "abc%20123%20%F0%9F%92%A9", None),
        ],
    )
    def test_encode(self, decoded: t.Any, encoded: str, format: t.Optional[Format]) -> None:
        assert EncodeUtils.encode(decoded, format=format) == encoded

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("foo%2Bbar", "foo+bar"),
            ("foo-bar", "foo-bar"),
            ("foo_bar", "foo_bar"),
            ("foo~bar", "foo~bar"),
            ("foo.bar", "foo.bar"),
            ("foo%20bar", "foo bar"),
            ("foo%28bar%29", "foo(bar)"),
            ("a%2Bb", "a+b"),
            ("name%2Eobj", "name.obj"),
        ],
    )
    def test_decode(self, encoded: str, decoded: str) -> None:
        assert DecodeUtils.decode(encoded) == decoded

    @pytest.mark.parametrize(
        "decoded, encoded, format",
        [
            ("foo+bar", "foo%2Bbar", None),
            ("foo-bar", "foo-bar", None),
            ("foo_bar", "foo_bar", None),
            ("foo~bar", "foo~bar", None),
            ("foo.bar", "foo.bar", None),
            ("foo bar", "foo%20bar", None),
            ("foo(bar)", "foo%28bar%29", None),
            ("foo(bar)", "foo(bar)", Format.RFC1738),
            ([1, 2], "", None),
            ({"a": "b"}, "", None),
            (("a", "b"), "", None),
            (1, "1", None),
            (1.0, "1", None),
        ],
    )
    def test_encode_utf8(self, decoded: t.Any, encoded: str, format: t.Optional[Format]) -> None:
        assert EncodeUtils.encode(decoded, charset=Charset.UTF8, format=format) == encoded

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("foo%2Bbar", "foo+bar"),
            ("foo-bar", "foo-bar"),
            ("foo_bar", "foo_bar"),
            ("foo~bar", "foo~bar"),
            ("foo.bar", "foo.bar"),
            ("foo%20bar", "foo bar"),
            ("foo%28bar%29", "foo(bar)"),
        ],
    )
    def test_decode_utf8(self, encoded: str, decoded: str) -> None:
        assert DecodeUtils.decode(encoded, charset=Charset.UTF8) == decoded

    @pytest.mark.parametrize(
        "decoded, encoded, format",
        [
            ("foo+bar", "foo%2Bbar", None),
            ("foo-bar", "foo-bar", None),
            ("foo_bar", "foo_bar", None),
            ("foo~bar", "foo%7Ebar", None),
            ("foo.bar", "foo.bar", None),
            ("foo bar", "foo%20bar", None),
            ("foo(bar)", "foo%28bar%29", None),
            # Latin-1 output ignores the format: `(` and `)` are always percent-encoded (Node qs 6.17.2)
            ("foo(bar)", "foo%28bar%29", Format.RFC1738),
            ("foo(bar)", "foo%28bar%29", Format.WHATWG),
            ([1, 2], "", None),
            ({"a": "b"}, "", None),
            (("a", "b"), "", None),
            (1, "1", None),
            (1.0, "1", None),
            ("💩", "%26%23128169%3B", None),
            ("abc 123 💩", "abc%20123%20%26%23128169%3B", None),
        ],
    )
    def test_encode_latin1(self, decoded: t.Any, encoded: str, format: t.Optional[Format]) -> None:
        assert EncodeUtils.encode(decoded, charset=Charset.LATIN1, format=format) == encoded

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("foo+bar", "foo bar"),
            ("foo-bar", "foo-bar"),
            ("foo_bar", "foo_bar"),
            ("foo%7Ebar", "foo~bar"),
            ("foo.bar", "foo.bar"),
            ("foo%20bar", "foo bar"),
            ("foo%28bar%29", "foo(bar)"),
            ("name%2Eobj%2Efoo", "name.obj.foo"),
        ],
    )
    def test_decode_latin1(self, encoded: str, decoded: str) -> None:
        assert DecodeUtils.decode(encoded, charset=Charset.LATIN1) == decoded

    @pytest.mark.parametrize(
        "unescaped, escaped, format",
        [
            # Basic alphanumerics (remain unchanged)
            ("abc123", "abc123", None),
            # Accented characters (Latin-1 range uses %XX)
            ("äöü", "%E4%F6%FC", None),
            # Non-ASCII that falls outside Latin-1 uses %uXXXX
            ("ć", "%u0107", None),
            # Characters that are defined as safe
            ("@*_+-./", "@*_+-./", None),
            # Parentheses: in RFC3986 they are encoded
            ("(", "%28", None),
            (")", "%29", None),
            # Space character
            (" ", "%20", None),
            # Tilde is safe
            ("~", "%7E", None),
            # Punctuation that is not safe: exclamation and comma
            ("!", "%21", None),
            (",", "%2C", None),
            # Mixed safe and unsafe characters
            ("hello world!", "hello%20world%21", None),
            # Multiple spaces are each encoded
            ("a b c", "a%20b%20c", None),
            # A string with various punctuation
            ("Hello, World!", "Hello%2C%20World%21", None),
            # Null character should be encoded
            ("\x00", "%00", None),
            # Emoji (e.g. 😀 U+1F600)
            ("😀", "%uD83D%uDE00", None),
            # Test RFC1738 format: Parentheses are safe (left unchanged)
            ("(", "(", Format.RFC1738),
            (")", ")", Format.RFC1738),
            # Mixed test with RFC1738: other unsafe characters are still encoded
            ("(hello)!", "(hello)%21", Format.RFC1738),
        ],
    )
    def test_escape(self, unescaped: str, escaped: str, format: t.Optional[Format]) -> None:
        assert EncodeUtils.escape(unescaped, format=format) == escaped

    @pytest.mark.parametrize(
        "escaped, unescaped",
        [
            # No escapes.
            ("abc123", "abc123"),
            # Hex escapes with uppercase hex digits.
            ("%E4%F6%FC", "äöü"),
            # Hex escapes with lowercase hex digits.
            ("%e4%f6%fc", "äöü"),
            # Unicode escape.
            ("%u0107", "ć"),
            # Unicode escape with lowercase digits.
            ("%u0061", "a"),
            # Characters that do not need escaping.
            ("@*_+-./", "@*_+-./"),
            # Hex escapes for punctuation.
            ("%28", "("),
            ("%29", ")"),
            ("%20", " "),
            ("%7E", "~"),
            # A long string with only safe characters.
            (
                "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@*_+-./",
                "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@*_+-./",
            ),
            # A mix of Unicode and hex escapes.
            ("%u0041%20%42", "A B"),
            # A mix of literal text and hex escapes.
            ("hello%20world", "hello world"),
            # A literal percent sign that is not followed by a valid escape remains unchanged.
            ("100% sure", "100% sure"),
            # Mixed Unicode and hex escapes.
            ("%u0041%65", "Ae"),  # %u0041 -> "A", %65 -> "e"
            # Escaped percent signs that do not form a valid escape remain unchanged.
            ("50%% off", "50%% off"),
            # Consecutive escapes producing multiple spaces.
            ("%20%u0020", "  "),
            # An invalid escape sequence should remain unchanged.
            ("abc%g", "abc%g"),
        ],
    )
    def test_unescape(self, escaped: str, unescaped: str) -> None:
        assert DecodeUtils.unescape(escaped) == unescaped

    def test_unescape_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """
        Test that the unescape replacer falls back correctly when neither named group is set.

        We override the UNESCAPE_PATTERN to include a fallback alternative that matches a lone '%'
        (i.e. a '%' not followed by 'u' or two hex digits). When unescape is called on a string
        containing such a '%', the fallback branch in the replacer should return the matched '%' unchanged.
        """

        # Build a new pattern that, in addition to the normal valid escapes, matches a lone '%'
        # using a fallback alternative.
        new_pattern: t.Pattern[str] = re.compile(
            r"%u(?P<unicode>[0-9A-Fa-f]{4})|%(?P<hex>[0-9A-Fa-f]{2})|%(?!u|[0-9A-Fa-f]{2})"
        )
        monkeypatch.setattr(DecodeUtils, "UNESCAPE_PATTERN", new_pattern)

        # The input string contains a lone '%' (followed by a space, so it doesn't form a valid escape).
        input_string: str = "100% sure"
        # We expect the '%' to be left as-is (via the fallback branch).
        expected_output: str = "100% sure"

        result: str = DecodeUtils.unescape(input_string)
        assert result == expected_output

        # Optionally, you can also check with a string where the fallback alternative is the only match.
        input_string2: str = "abc% def"
        expected_output2: str = "abc% def"
        assert DecodeUtils.unescape(input_string2) == expected_output2

    def test_merges_dict_with_list(self) -> None:
        assert Utils.merge({"0": "a"}, [Undefined(), "b"]) == {"0": "a", "1": "b"}

    def test_merge_with_non_dict_mapping_target(self) -> None:
        target = MappingProxyType({"a": {"b": 1}})
        source = {"a": {"c": 2}}
        assert Utils.merge(target, source) == {"a": {"b": 1, "c": 2}}

    def test_merges_two_dicts_with_the_same_key_and_different_values(self) -> None:
        assert Utils.merge({"foo": [{"a": "a", "b": "b"}, {"a": "aa"}]}, {"foo": [Undefined(), {"b": "bb"}]}) == {
            "foo": [{"a": "a", "b": "b"}, {"a": "aa", "b": "bb"}]
        }

    def test_merges_two_dicts_with_the_same_key_and_different_list_values(self) -> None:
        assert Utils.merge({"foo": [{"baz": ["15"]}]}, {"foo": [{"baz": [Undefined(), "16"]}]}) == {
            "foo": [{"baz": ["15", "16"]}]
        }

    def test_merges_two_dicts_with_the_same_key_and_different_values_into_a_list(self) -> None:
        assert Utils.merge({"foo": [{"a": "b"}]}, {"foo": [{"c": "d"}]}) == {"foo": [{"a": "b", "c": "d"}]}

    def test_merge_true_into_null(self) -> None:
        assert Utils.merge(None, True) == [None, True]

    def test_merge_null_into_array(self) -> None:
        assert Utils.merge(None, [42]) == [None, 42]

    def test_merge_with_none_source_returns_target(self) -> None:
        target = {"a": 1}
        result = Utils.merge(target, None)
        assert result == {"a": 1}
        assert result is target

    @pytest.mark.parametrize(
        "source, expected",
        [
            pytest.param([Undefined()], {"1": "keep"}, id="undefined-source-keeps-sparse-dict"),
            pytest.param(["replace"], ["replace", "keep"], id="list-source-fills-sparse-slot"),
            pytest.param("append", {"1": "keep", "2": "append"}, id="scalar-source-appends-to-sparse-dict"),
        ],
    )
    def test_merge_promotes_list_with_undefined_when_lists_disabled(self, source: t.Any, expected: t.Any) -> None:
        options = DecodeOptions(parse_lists=False)
        target = [Undefined(), "keep"]
        result = Utils.merge(target, source, options)
        assert result == expected

    @pytest.mark.parametrize(
        "source, expected",
        [
            pytest.param([Undefined()], {"1": "keep"}, id="undefined-source-keeps-sparse-dict"),
            pytest.param(["replace"], ["replace", "keep"], id="list-source-fills-sparse-slot"),
            pytest.param("append", {"1": "keep", "2": "append"}, id="scalar-source-appends-to-sparse-dict"),
        ],
    )
    def test_merge_treats_a_sparse_list_target_like_a_list_with_holes_when_lists_disabled(
        self, source: t.Any, expected: t.Any
    ) -> None:
        # `SparseList` is the internal form of `[Undefined(), "keep"]` (above): it must give the same results and stay
        # as it was. Only a direct merge reaches this, as decoding makes no sparse list while `parse_lists` is off.
        target = SparseList.single(1, "keep")
        result = Utils.merge(target, source, DecodeOptions(parse_lists=False))
        assert result == expected
        assert target.items() == [(1, "keep")] and len(target) == 2

    def test_failed_merge_puts_back_the_entries_of_a_sparse_list_target(self) -> None:
        # Index 0 holds a list that the merge replaces with a mapping; index 19 meets a scalar, so "y" is appended at
        # 20 and the third element breaks the strict limit. Node qs 6.17.2 throws the same RangeError but leaves the
        # array as far as it got (`[{0: 'x', k: 'v'}, <18 holes>, 's', 'y']`); the rollback is this port's guarantee.
        original = ["x"]
        target = SparseList.single(0, original)
        target[19] = "s"
        source = [{"k": "v"}, *[Undefined()] * 18, "y"]
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(target, source, DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))
        assert target.items() == [(0, ["x"]), (19, "s")] and len(target) == 20
        assert target.items()[0][1] is original

    def test_merges_two_dicts_with_same_key(self) -> None:
        assert Utils.merge({"a": "b"}, {"a": "c"}) == {"a": ["b", "c"]}

    def test_merges_standalone_and_object_into_array(self) -> None:
        assert Utils.merge({"foo": "bar"}, {"foo": {"first": "123"}}) == {"foo": ["bar", {"first": "123"}]}

    def test_merges_standalone_and_two_objects_into_array(self) -> None:
        assert Utils.merge({"foo": ["bar", {"first": "123"}]}, {"foo": {"second": "456"}}) == {
            "foo": {"0": "bar", "1": {"first": "123"}, "second": "456"}
        }

    def test_merges_object_sandwiched_by_two_standalones_into_array(self) -> None:
        assert Utils.merge({"foo": ["bar", {"first": "123", "second": "456"}]}, {"foo": "baz"}) == {
            "foo": ["bar", {"first": "123", "second": "456"}, "baz"]
        }

    def test_merges_two_arrays_into_an_array(self) -> None:
        assert Utils.merge({"foo": ["baz"]}, {"foo": ["bar", "xyzzy"]}) == {"foo": ["baz", "bar", "xyzzy"]}

    @pytest.mark.parametrize(
        "target, source",
        [
            pytest.param(["a"], "b", id="list-scalar"),
            pytest.param("a", ["b", "c"], id="scalar-list"),
            pytest.param("a", {"b": "c"}, id="scalar-mapping"),
            pytest.param(["a"], ["b"], id="list-list"),
        ],
    )
    def test_merge_raises_when_list_growth_exceeds_limit(self, target: t.Any, source: t.Any) -> None:
        original_target = list(target) if isinstance(target, list) else target
        options = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(target, source, options)

        assert target == original_target

    @pytest.mark.parametrize(
        "target, source, expected",
        [
            pytest.param(["a"], "b", {"0": "a", "1": "b"}, id="list-scalar"),
            pytest.param("a", ["b", "c"], {"0": "a", "1": "b", "2": "c"}, id="scalar-list"),
            pytest.param("a", {"b": "c"}, {"0": "a", "1": {"b": "c"}}, id="scalar-mapping"),
            pytest.param(["a"], ["b"], {"0": "a", "1": "b"}, id="list-list"),
        ],
    )
    def test_merge_converts_over_limit_growth_to_overflow_dict(
        self, target: t.Any, source: t.Any, expected: t.Mapping[str, t.Any]
    ) -> None:
        result = Utils.merge(target, source, DecodeOptions(list_limit=1))

        assert result == expected
        assert isinstance(result, OverflowDict)

    def test_merge_keeps_list_at_limit(self) -> None:
        assert Utils.merge([], "a", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)) == ["a"]

    def test_merge_enforces_limit_after_nested_list_merge(self) -> None:
        target = [{"a": 1}]
        source = [{"b": 2}, {"c": 3}]

        result = Utils.merge(target, source, DecodeOptions(list_limit=1))

        assert result == {"0": {"a": 1, "b": 2}, "1": {"c": 3}}
        assert isinstance(result, OverflowDict)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge([{"a": 1}], source, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

    def test_merge_combines_overflow_target_with_list_by_index(self) -> None:
        target = OverflowDict({"0": "1", "1": "2"})

        result = Utils.merge(target, ["x"], DecodeOptions(list_limit=1))

        # A list merged into an overflow mapping merges position by position: `x` takes the taken index 0, so it
        # is appended after the highest index (Node qs 6.17.2).
        assert result == {"0": "1", "1": "2", "2": "x"}
        assert isinstance(result, OverflowDict)

    def test_merge_list_into_a_named_overflow_or_conflict_mapping_copies_the_callers_mapping(self) -> None:
        # A direct merge leaves the caller's mapping alone but keeps its kind and markers. The merged values are those
        # Node qs 6.17.2 `utils.merge` gives for the same marked objects (Node itself writes into the target).
        named = OverflowDict({"25": "x", "k": "v"}, max_index=25, named=True)
        merged = Utils.merge(named, ["p", {"q": 1}])
        assert merged == {"25": "x", "k": "v", "0": "p", "1": {"q": 1}}
        assert isinstance(merged, OverflowDict) and merged is not named
        assert merged.named and merged.max_index == 25
        assert named == {"25": "x", "k": "v"}

        conflict = ConflictDict({"0": {"b": "1"}, "1": "2", "c": "3"}, max_index=1)
        merged_conflict = Utils.merge(conflict, ["p"])
        assert merged_conflict == {"0": [{"b": "1"}, "p"], "1": "2", "c": "3"}
        assert isinstance(merged_conflict, ConflictDict) and merged_conflict is not conflict
        assert conflict == {"0": {"b": "1"}, "1": "2", "c": "3"}
        # the copy keeps the conflict cursor: the next conflicting value goes after index 1
        assert Utils.merge(merged_conflict, "z") == {"0": [{"b": "1"}, "p"], "1": "2", "c": "3", "2": "z"}

    def test_merge_combines_list_target_with_overflow_source_by_index(self) -> None:
        source = OverflowDict({"0": "1", "1": "2"})

        result = Utils.merge(["x"], source, DecodeOptions(list_limit=1))

        assert result == {"0": "x", "1": "1", "2": "2"}
        assert isinstance(result, OverflowDict)

    def test_merge_combines_mapping_target_with_list_by_index(self) -> None:
        target = {"0": "1", "1": "2", "2": "z"}

        result = Utils.merge(target, ["x"], DecodeOptions(list_limit=2))

        assert result == {"0": ["1", "x"], "1": "2", "2": "z"}

    def test_merge_preserves_target_only_slots_in_structured_lists(self) -> None:
        options = DecodeOptions()
        target = [{"a": 1}, {"orphan": 2}]
        source = [{"b": 3}]
        assert Utils.merge(target, source, options) == [{"a": 1, "b": 3}, {"orphan": 2}]

    def test_merge_appends_source_only_slots_in_structured_lists(self) -> None:
        options = DecodeOptions()
        target = [{"a": 1}]
        source = [{"b": 2}, {"extra": 3}]
        assert Utils.merge(target, source, options) == [{"a": 1, "b": 2}, {"extra": 3}]

    def test_merges_with_tuples(self) -> None:
        # Test for lines 59 and 63 in utils.py
        # Test merging when target is a tuple (should convert to list before extending)
        result1 = Utils.merge({"foo": ("a", "b")}, {"foo": ["c", "d"]})
        assert result1 == {"foo": ["a", "b", "c", "d"]}

        # Test merging when target is a tuple and source is not a list/tuple (should convert to list before appending)
        result2 = Utils.merge({"foo": ("a", "b")}, {"foo": "c"})
        assert result2 == {"foo": ["a", "b", "c"]}

    def test_merges_object_into_array(self) -> None:
        assert Utils.merge({"foo": ["bar"]}, {"foo": {"baz": "xyzzy"}}) == {"foo": {"0": "bar", "baz": "xyzzy"}}

    def test_merges_array_into_object(self) -> None:
        assert Utils.merge(
            {"foo": {"bar": "baz"}},
            {"foo": ["xyzzy"]},
        ) == {"foo": {"bar": "baz", "0": "xyzzy"}}

    def test_merge_mapping_target_with_scalar_source_wraps_with_strict_merge(self) -> None:
        target = {"a": "b"}
        source = "scalar"

        result = Utils.merge(target, source)  # type: ignore[arg-type]

        assert result == [{"a": "b"}, "scalar"]
        assert target == {"a": "b"}
        assert isinstance(result, list)
        assert result[0] is not target

    def test_merge_mapping_target_with_scalar_source_uses_legacy_strict_merge_false(self) -> None:
        target = {"a": "b"}
        source = "scalar"

        result = Utils.merge(target, source, DecodeOptions(strict_merge=False))  # type: ignore[arg-type]

        assert result == {"a": "b", "scalar": True}
        assert target == {"a": "b"}
        assert result is not target

    def test_merge_mapping_target_with_non_string_scalar_source_wraps_in_legacy_mode(self) -> None:
        target = {"a": "b"}
        source = 1

        result = Utils.merge(target, source, DecodeOptions(strict_merge=False))  # type: ignore[arg-type]

        assert result == [{"a": "b"}, 1]
        assert type(result) is list

        # Enforce list_limit & raise_on_limit_exceeded on the wrapped pair
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                {"a": "b"},
                1,  # type: ignore[arg-type]
                DecodeOptions(strict_merge=False, list_limit=1, raise_on_limit_exceeded=True),
            )

        soft_overflow = Utils.merge(
            {"a": "b"},
            1,  # type: ignore[arg-type]
            DecodeOptions(strict_merge=False, list_limit=1, raise_on_limit_exceeded=False),
        )
        assert isinstance(soft_overflow, OverflowDict)
        assert soft_overflow == {"0": {"a": "b"}, "1": 1}
        assert soft_overflow.max_index == 1

        # Third merge appends cleanly to both plain list and soft OverflowDict
        third_list = Utils.merge(
            result,
            2,  # type: ignore[arg-type]
            DecodeOptions(strict_merge=False, list_limit=3),
        )
        assert third_list == [{"a": "b"}, 1, 2]
        third_overflow = Utils.merge(
            soft_overflow,
            2,  # type: ignore[arg-type]
            DecodeOptions(strict_merge=False, list_limit=1),
        )
        assert isinstance(third_overflow, OverflowDict)
        assert third_overflow == {"0": {"a": "b"}, "1": 1, "2": 2}
        assert third_overflow.max_index == 2

    def test_merge_structured_lists_prefers_source_when_target_slot_is_undefined(self) -> None:
        options = DecodeOptions()
        target = [Undefined()]
        source = [{"from_source": 1}]

        result = Utils.merge(target, source, options)

        assert result == [{"from_source": 1}]

    def test_merge_deep_maps_without_stack_overflow(self) -> None:
        # Keep this above common recursion limits so recursion regressions still fail quickly.
        depth = 12_000
        if sys.implementation.name == "pypy" and sys.version_info[:2] == (3, 8):
            # Older PyPy 3.8 CI runners are much slower on this stress case.
            depth = min(depth, 4_000)

        left: t.Dict[str, t.Any] = {}
        cursor = left
        for _ in range(depth):
            nxt: t.Dict[str, t.Any] = {}
            cursor["a"] = nxt
            cursor = nxt

        right: t.Dict[str, t.Any] = {}
        right_cursor = right
        for _ in range(depth):
            nxt = {}
            right_cursor["a"] = nxt
            right_cursor = nxt
        right_cursor["leaf"] = "x"

        merged = Utils.merge(left, right)
        walk = merged
        for _ in range(depth):
            assert isinstance(walk, dict)
            walk = walk["a"]

        assert isinstance(walk, dict)
        assert walk["leaf"] == "x"

    def test_combine_both_arrays(self) -> None:
        a: t.List[int] = [1]
        b: t.List[int] = [2]
        combined = Utils.combine(a, b)

        assert a == [1]
        assert b == [2]
        assert a is not combined
        assert b is not combined
        assert combined == [1, 2]

    def test_combine_one_array_one_non_array(self) -> None:
        a_n: int = 1
        a: t.List[int] = [a_n]
        b_n: int = 2
        b: t.List[int] = [b_n]

        combined_an_b = Utils.combine(a_n, b)
        assert b == [b_n]
        assert a_n is not combined_an_b
        assert a is not combined_an_b
        assert b_n is not combined_an_b
        assert b is not combined_an_b
        assert combined_an_b == [1, 2]

        combined_a_bn = Utils.combine(a, b_n)
        assert a == [a_n]
        assert a_n is not combined_a_bn
        assert a is not combined_a_bn
        assert b_n is not combined_a_bn
        assert b is not combined_a_bn
        assert combined_a_bn == [1, 2]

    def test_combine_neither_is_an_array(self) -> None:
        a: int = 1
        b: int = 2
        combined = Utils.combine(a, b)

        assert a is not combined
        assert b is not combined
        assert combined == [1, 2]

    def test_apply_maps_scalar_values(self) -> None:
        assert Utils.apply("x", lambda value: f"{value}!") == "x!"

    def test_combine_list_limit_exceeded_creates_overflow_dict(self) -> None:
        default_limit = DecodeOptions().list_limit
        a = [1] * max(1, default_limit)
        b = [2]
        combined = Utils.combine(a, b)
        assert isinstance(combined, OverflowDict)
        assert len(combined) == len(a) + len(b)
        assert combined["0"] == 1
        assert combined[str(len(a) + len(b) - 1)] == 2

    def test_combine_list_limit_zero_creates_overflow_dict(self) -> None:
        options = DecodeOptions(list_limit=0)
        combined = Utils.combine(["a"], [], options)
        assert isinstance(combined, OverflowDict)
        assert combined == {"0": "a"}

    def test_combine_negative_list_limit_overflows_non_empty(self) -> None:
        options = DecodeOptions(list_limit=-1)
        combined = Utils.combine([], ["a"], options)
        assert isinstance(combined, OverflowDict)
        assert combined == {"0": "a"}

    def test_combine_at_list_limit_stays_list(self) -> None:
        options = DecodeOptions(list_limit=2)
        combined = Utils.combine(["a"], ["b"], options)
        assert combined == ["a", "b"]

    def test_combine_raises_when_list_limit_is_exceeded(self) -> None:
        options = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.combine(["a"], "b", options)

    def test_combine_raises_before_copying_existing_overflow_dict(self) -> None:
        overflow = Utils.combine(["a"], "b", DecodeOptions(list_limit=1))
        assert isinstance(overflow, OverflowDict)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.combine(overflow, "c", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

        assert overflow == {"0": "a", "1": "b"}

    def test_combine_negative_list_limit_with_empty_result_stays_list(self) -> None:
        options = DecodeOptions(list_limit=-1)
        combined = Utils.combine([], [], options)
        assert combined == []

    def test_combine_with_overflow_dict(self) -> None:
        a = OverflowDict({"0": "x"})
        b = "y"
        combined = Utils.combine(a, b)
        assert isinstance(combined, OverflowDict)
        assert combined is not a  # Check for copy-on-write (no mutation)
        assert combined["0"] == "x"
        assert combined["1"] == "y"
        assert len(combined) == 2

        # Verify 'a' was not mutated
        assert len(a) == 1
        assert "1" not in a

    def test_combine_options_default(self) -> None:
        default_limit = DecodeOptions().list_limit
        a = [1] * max(0, default_limit)
        b = [2]
        combined = Utils.combine(a, b, options=None)
        assert isinstance(combined, OverflowDict)
        assert len(combined) == len(a) + len(b)

    def test_combine_overflow_dict_with_overflow_dict(self) -> None:
        a = OverflowDict({"0": "x"})
        b = OverflowDict({"0": "y"})
        combined = Utils.combine(a, b)
        assert isinstance(combined, OverflowDict)
        # an overflow mapping on the right is spread after the one on the left
        assert combined == {"0": "x", "1": "y"}
        assert combined.max_index == 1

    def test_compact_removes_undefined_entries_and_avoids_cycles(self) -> None:
        root: t.Dict[str, t.Any] = {
            "keep": 1,
            "drop": Undefined(),
            "nested": [
                Undefined(),
                {"inner": Undefined(), "keep": "ok"},
            ],
        }
        root["self"] = root

        Utils.compact(root)

        assert "drop" not in root
        assert root["nested"][0] == {"keep": "ok"}

    def test_compact_handles_multi_step_cycles(self) -> None:
        a: t.Dict[str, t.Any] = {}
        b: t.Dict[str, t.Any] = {}
        c: t.Dict[str, t.Any] = {}
        a["b"] = b
        b["c"] = c
        c["d"] = a
        c["drop"] = Undefined()

        result = Utils.compact(a)

        assert result["b"]["c"]["d"] is result
        assert "drop" not in result["b"]["c"]

    def test_remove_undefined_from_list_handles_nested_structures(self) -> None:
        data: t.List[t.Any] = [
            Undefined(),
            {"inner": Undefined(), "tuple": (Undefined(), 3)},
            [Undefined(), 4],
        ]

        Utils._remove_undefined_from_list(data)

        assert data == [{"tuple": [3]}, [4]]

    def test_dicts_are_equal_short_circuits_on_cycles(self) -> None:
        a: t.Dict[str, t.Any] = {}
        a["self"] = a

        assert Utils._dicts_are_equal(a, a) is True

    def test_dicts_are_equal_detects_missing_keys(self) -> None:
        left: t.Dict[str, t.Any] = {"a": 1}
        right: t.Dict[str, t.Any] = {"b": 1}

        assert Utils._dicts_are_equal(left, right) is False

    def test_dicts_are_equal_detects_nested_value_mismatch(self) -> None:
        left: t.Dict[str, t.Any] = {"a": {"b": 1}}
        right: t.Dict[str, t.Any] = {"a": {"b": 2}}

        assert Utils._dicts_are_equal(left, right) is False

    def test_is_non_nullish_primitive_falls_back_when_object_check_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import builtins

        original_isinstance = builtins.isinstance

        def fake_isinstance(obj: t.Any, typ: t.Any) -> bool:
            if typ is object:
                return False
            return original_isinstance(obj, typ)

        monkeypatch.setitem(Utils.is_non_nullish_primitive.__globals__, "isinstance", fake_isinstance)

        assert Utils.is_non_nullish_primitive(object()) is False

    def test_remove_undefined_from_list(self) -> None:
        map_with_undefined: t.Dict[str, t.Any] = {
            "a": [
                "a",
                Undefined(),
                "b",
                Undefined(),
                "c",
            ],
        }

        Utils._remove_undefined_from_map(map_with_undefined)

        assert map_with_undefined == {
            "a": ["a", "b", "c"],
        }

    def test_remove_undefined_from_list_with_tuple(self) -> None:
        # Test for lines 148-149 in utils.py
        # Create a list with a tuple that contains an Undefined value
        test_list = ["a", ("b", Undefined(), "c"), "d"]

        # Remove undefined values
        Utils._remove_undefined_from_list(test_list)

        # The tuple should be converted to a list with Undefined removed
        assert test_list == ["a", ["b", "c"], "d"]

    def test_remove_undefined_from_map(self) -> None:
        map_with_undefined: t.Dict[str, t.Any] = {
            "a": {
                "a": "a",
                "b": Undefined(),
                "c": "c",
            },
        }

        Utils._remove_undefined_from_map(map_with_undefined)

        assert map_with_undefined == {
            "a": {
                "a": "a",
                "c": "c",
            },
        }

    def test_remove_undefined_from_map_with_tuple(self) -> None:
        # Test for lines 164-165 in utils.py
        # Create a map with a tuple value that contains an Undefined value
        test_map = {"a": "value", "b": ("item1", Undefined(), "item2")}

        # Remove undefined values
        Utils._remove_undefined_from_map(test_map)

        # The tuple should be converted to a list with Undefined removed
        assert test_map == {"a": "value", "b": ["item1", "item2"]}

    def test_dicts_are_equal_with_non_dicts(self) -> None:
        # Test for lines 189 and 192 in utils.py
        # Test comparing a dict with a non-dict (should return False)
        assert not Utils._dicts_are_equal({"a": 1}, "not a dict")  # type: ignore[arg-type]

        # Test comparing two non-dicts that are equal
        assert Utils._dicts_are_equal("same", "same")  # type: ignore[arg-type]

        # Test comparing two non-dicts that are not equal
        assert not Utils._dicts_are_equal("one", "two")  # type: ignore[arg-type]

    def test_is_non_nullish_primitive_catch_all(self) -> None:
        # Test for line 226-228 in utils.py
        # Create a custom class that doesn't match any of the explicit type checks
        class CustomType:
            pass

        # This should trigger the check for isinstance(val, object) and not isinstance(val, (list, tuple, t.Mapping))
        # which returns True for custom objects
        assert Utils.is_non_nullish_primitive(CustomType())

    @pytest.mark.parametrize(
        "input_str, expected",
        [
            # Test with an empty string
            ("", ""),
            # Test with a string containing only BMP characters
            ("Hello, world!", "Hello, world!"),
            # Test with a single non-BMP character (💩, U+1F4A9)
            # Expected surrogate pair: "\ud83d\udca9"
            ("💩", "\ud83d\udca9"),
            # Test with a mix of BMP and non-BMP characters
            ("A💩B", "A\ud83d\udca9B"),
            # Test with two non-BMP characters in sequence (💩💩)
            ("💩💩", "\ud83d\udca9\ud83d\udca9"),
            # Test with another non-BMP character, e.g., Gothic letter 𐍈 (U+10348)
            # Correct expected surrogate pair: "\ud800\udf48"
            ("𐍈", "\ud800\udf48"),
        ],
    )
    def test_to_surrogates(self, input_str: str, expected: str) -> None:
        assert EncodeUtils._to_surrogates(input_str) == expected

    @pytest.mark.parametrize(
        "char, format, expected",
        [
            # Alphanumeric characters (always safe)
            ("a", Format.RFC3986, True),
            ("Z", Format.RFC3986, True),
            ("0", Format.RFC3986, True),
            # The safe punctuation in SAFE_CHARS: -, ., _, ~
            ("-", Format.RFC3986, True),
            (".", Format.RFC3986, True),
            ("_", Format.RFC3986, True),
            ("~", Format.RFC3986, True),
            # Parentheses are not in SAFE_CHARS but are in RFC1738_SAFE_CHARS.
            ("(", Format.RFC3986, False),
            (")", Format.RFC3986, False),
            ("(", Format.RFC1738, True),
            (")", Format.RFC1738, True),
            # Characters that are not safe in either case.
            ("@", Format.RFC3986, False),
            ("@", Format.RFC1738, False),
            ("*", Format.RFC3986, False),
            ("*", Format.RFC1738, False),
            ("*", Format.WHATWG, True),
            ("~", Format.WHATWG, False),
            ("(", Format.WHATWG, False),
            (")", Format.WHATWG, False),
            ("-", Format.WHATWG, True),
            (".", Format.WHATWG, True),
            ("_", Format.WHATWG, True),
        ],
    )
    def test_is_safe_char(self, char: str, format: Format, expected: bool) -> None:
        assert EncodeUtils._is_safe_char(ord(char), format) is expected

    @pytest.mark.parametrize(
        "char, expected",
        [
            ("A", ["%41"]),
            ("\u07ff", ["%DF", "%BF"]),
            ("\u20ac", ["%E2", "%82", "%AC"]),
        ],
    )
    def test_encode_char_handles_various_code_units(self, char: str, expected: t.List[str]) -> None:
        s = EncodeUtils._to_surrogates(char)
        result = EncodeUtils._encode_char(s, 0, ord(s[0]))
        assert result == expected

    def test_encode_char_handles_surrogate_pair(self) -> None:
        s = EncodeUtils._to_surrogates("💩")
        result = EncodeUtils._encode_char(s, 0, ord(s[0]))
        assert result == ["%F0", "%9F", "%92", "%A9"]

    def test_encode_lone_surrogates_emit_replacement_character_in_utf8(self) -> None:
        assert EncodeUtils._encode_char("\ud800", 0, 0xD800) == ["%EF", "%BF", "%BD"]
        assert EncodeUtils._encode_char("\udc00", 0, 0xDC00) == ["%EF", "%BF", "%BD"]
        assert EncodeUtils._encode_char("\ud800a", 0, 0xD800) == ["%EF", "%BF", "%BD"]

        assert EncodeUtils.encode("\ud800") == "%EF%BF%BD"
        assert EncodeUtils.encode("\udc00") == "%EF%BF%BD"
        assert EncodeUtils.encode("\ud800a") == "%EF%BF%BDa"
        assert EncodeUtils.encode("\udc00a") == "%EF%BF%BDa"
        assert EncodeUtils.encode("\ud800\ud800\udc00") == "%EF%BF%BD%F0%90%80%80"
        assert EncodeUtils.encode("\udc00\ud800") == "%EF%BF%BD%EF%BF%BD"
        # Valid surrogate pairs across 1024-unit chunk boundaries
        prefix = "a" * 1023
        assert EncodeUtils.encode(prefix + "😀") == prefix + "%F0%9F%98%80"
        assert EncodeUtils.encode(prefix + "\ud83d\ude00") == prefix + "%F0%9F%98%80"
        # Latin-1 surrogate entity path untouched
        assert EncodeUtils.encode("\ud800", charset=Charset.LATIN1) == "%26%2365533%3B"

    def test_encode_string(self):
        assert EncodeUtils._encode_string("💩", Format.RFC3986) == "%F0%9F%92%A9"
        assert EncodeUtils._encode_string("A💩B", Format.RFC3986) == "A%F0%9F%92%A9B"

    @pytest.mark.parametrize(
        "value, format, expected",
        [
            ("alpha-._~123", Format.RFC3986, "alpha-._~123"),
            ("name(obj)", Format.RFC3986, "name%28obj%29"),
            ("name(obj)", Format.RFC1738, "name(obj)"),
            ("Āက豈", Format.RFC3986, "%C4%80%E1%80%80%EF%A4%80"),
            ("A💩B", Format.RFC3986, "A%F0%9F%92%A9B"),
            ("abc 123 💩", Format.RFC3986, "abc%20123%20%F0%9F%92%A9"),
        ],
    )
    def test_encode_string_regression_cases(self, value: str, format: Format, expected: str) -> None:
        assert EncodeUtils._encode_string(value, format) == expected

    def test_encode_string_ascii_fast_path_skips_surrogate_conversion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            EncodeUtils,
            "_to_surrogates",
            staticmethod(lambda _value: (_ for _ in ()).throw(AssertionError("unexpected surrogate conversion"))),
        )

        assert EncodeUtils._encode_string("alpha-._~123", Format.RFC3986) == "alpha-._~123"
        assert EncodeUtils._encode_string("name(obj)", Format.RFC3986) == "name%28obj%29"

    def test_encode_string_bmp_only_preserves_output(self) -> None:
        assert EncodeUtils._encode_string("Āက豈", Format.RFC3986) == "%C4%80%E1%80%80%EF%A4%80"

    def test_encode_latin1_bmp_only_preserves_output(self) -> None:
        assert EncodeUtils.encode("Ā", charset=Charset.LATIN1, format=Format.RFC3986) == "%26%23256%3B"

    def test_to_surrogates_returns_original_string_for_bmp_only_input(self) -> None:
        value = "Āက豈"

        assert EncodeUtils._to_surrogates(value) is value

    def test_merge_target_is_overflow_dict(self) -> None:
        target = OverflowDict({"0": "a"})
        source = "b"
        # Should delegate to combine, which appends 'b' at index 1
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a", "1": "b"}

    def test_merge_source_is_overflow_dict_into_dict(self) -> None:
        target = {"a": 1}
        source = OverflowDict({"b": 2})
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, dict)
        assert result == {"a": 1, "b": 2}

    def test_merge_source_is_overflow_dict_into_list(self) -> None:
        target = ["a"]
        # source has key '0', which collides with target's index 0: the second scalar goes after the highest index
        source = OverflowDict({"0": "b"})
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a", "1": "b"}

    def test_merge_overflow_dict_with_mapping_preserves_overflow(self) -> None:
        target = OverflowDict({"0": "a"})
        source = {"foo": "bar"}
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a", "foo": "bar"}

    def test_merge_prefers_exact_key_match_before_string_normalization(self) -> None:
        target = {1: {"a": "x"}}
        source = {1: {"b": "y"}}
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert result == {1: {"a": "x", "b": "y"}}

        target_str = {"1": {"a": "x"}}
        source_str = {1: {"b": "y"}}
        result = Utils.merge(target_str, source_str)  # type: ignore[arg-type]
        assert result == {"1": {"a": "x", "b": "y"}}
        assert 1 not in result

    def test_merge_does_not_match_source_keys_inserted_earlier_in_same_map_pass(self) -> None:
        target = {"3": ""}
        source = {"1": {"a": 1}, 1: ("x",)}

        result = Utils.merge(target, source)  # type: ignore[arg-type]

        assert result == {"3": "", "1": {"a": 1}, 1: ("x",)}
        assert "1" in result
        assert 1 in result

    def test_merge_normalized_collision_with_existing_key_uses_existing_target_slot(self) -> None:
        target = {"1": {"z": 0}}
        source = {"1": {"a": 1}, 1: ("x",)}

        result = Utils.merge(target, source)  # type: ignore[arg-type]

        assert result == {"1": {"z": 0, "a": 1, "0": "x"}}

    def test_overflow_dict_copy_preserves_type(self) -> None:
        target = OverflowDict({"0": "a"})
        result = target.copy()
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a"}

        shallow = copy.copy(target)
        assert isinstance(shallow, OverflowDict)
        assert shallow == {"0": "a"}

        deep = copy.deepcopy(target)
        assert isinstance(deep, OverflowDict)
        assert deep == {"0": "a"}

    def test_combine_sparse_overflow_dict(self) -> None:
        # Create an OverflowDict with a sparse key
        a = OverflowDict({"999": "a"})
        b = "b"
        # Combine should append at index 1000 (max key + 1)
        result = Utils.combine(a, b)
        assert isinstance(result, OverflowDict)
        assert result == {"999": "a", "1000": "b"}
        # Verify it uses integer sorting for keys when determining max
        assert len(result) == 2

    def test_merge_target_is_sparse_overflow_dict(self) -> None:
        # Merge delegates to combine, so this should also use max key + 1
        target = OverflowDict({"999": "a"})
        source = "b"
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"999": "a", "1000": "b"}

    def test_merge_scalar_target_with_sparse_overflow_dict_source(self) -> None:
        # Merging an OverflowDict source without index 0 into a scalar target keeps the indices it was given
        # and puts the scalar at 0 (a source with index 0 would shift by 1).
        target = "a"
        # Insert in reverse order to verify sorting
        source = OverflowDict({})
        source["10"] = "c"
        source["2"] = "b"

        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a", "2": "b", "10": "c"}
        assert result.max_index == 10

        shifted = Utils.merge(target, OverflowDict({"0": "x", "10": "c"}))  # type: ignore[arg-type]
        assert shifted == {"0": "a", "1": "x", "11": "c"}

    def test_combine_scalar_with_overflow_dict(self) -> None:
        # Test for coverage of Utils.combine lines 403-404
        # Case where 'a' is scalar (not overflow) and 'b' is OverflowDict
        a = "start"
        b = OverflowDict({"1": "y", "0": "x"})  # Unordered to verify sorting

        # 'b' is spread after 'a' in one overflow mapping
        result = Utils.combine(a, b)
        assert isinstance(result, OverflowDict)
        assert result == {"0": "start", "1": "x", "2": "y"}

    def test_combine_list_with_overflow_dict(self) -> None:
        # Test for coverage of Utils.combine lines 403-404
        # Case where 'a' is list and 'b' is OverflowDict
        a = ["start"]
        b = OverflowDict({"1": "y", "0": "x"})

        # 'b' is spread after the items of 'a' in one overflow mapping
        result = Utils.combine(a, b)
        assert isinstance(result, OverflowDict)
        assert result == {"0": "start", "1": "x", "2": "y"}

    def test_combine_overflow_dict_appends_list_elements_without_mutating_source(self) -> None:
        a = OverflowDict({"0": "x"})
        result = Utils.combine(a, ["y", Undefined(), "z"])
        assert isinstance(result, OverflowDict)
        assert result == {"0": "x", "1": "y", "2": "z"}
        assert a == {"0": "x"}

    def test_combine_overflow_dict_keeps_nested_group_as_one_value(self) -> None:
        group = ["y", "z"]
        result = Utils.combine(OverflowDict({"0": "x"}), [group])
        assert result == {"0": "x", "1": ["y", "z"]}
        assert result["1"] is not group

    def test_combine_overflow_dict_copies_a_read_only_mapping_as_one_value(self) -> None:
        result = Utils.combine(OverflowDict({"0": "x"}), MappingProxyType({"key": "value"}))

        assert isinstance(result, OverflowDict)
        assert type(result["1"]) is dict
        assert result["1"] == {"key": "value"}

    def test_combine_skips_undefined_in_list_flattening(self) -> None:
        a = ["x", Undefined()]
        b = [Undefined(), "y"]
        result = Utils.combine(a, b)
        assert result == ["x", "y"]

    def test_combine_skips_undefined_scalar(self) -> None:
        a = ["x"]
        b = Undefined()
        result = Utils.combine(a, b)
        assert result == ["x"]

    def test_combine_overflow_dict_skips_existing_undefined_and_ignores_non_numeric_keys_for_index(self) -> None:
        a = OverflowDict({"0": "x", "skip": "keep", "1": Undefined()})
        b = "y"
        result = Utils.combine(a, b)
        assert isinstance(result, OverflowDict)
        assert result["0"] == "x"
        assert result["1"] == "y"
        assert result["skip"] == "keep"
        assert "1" in a  # Original should remain unchanged

    def test_combine_overflow_dict_spreads_overflow_source_after_its_highest_index(self) -> None:
        a = OverflowDict({"0": "x"})
        b = OverflowDict({"foo": "bar", "1": "y", "0": "z"})
        result = Utils.combine(a, b)
        assert isinstance(result, OverflowDict)
        assert result == {"0": "x", "1": "z", "2": "y", "foo": "bar"}
        assert result.max_index == 2
        assert result.named

    def test_merge_overflow_dict_source_preserves_non_numeric_keys(self) -> None:
        target = "a"
        source = OverflowDict({"foo": "skip", "1": "b"})
        result = Utils.merge(target, source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {"0": "a", "1": "b", "foo": "skip"}


class TestDecodeUtilsHelpers:
    def test_dot_to_bracket_preserves_ambiguous_dot_before_closing_bracket(self) -> None:
        assert DecodeUtils.dot_to_bracket_top_level("a.]") == "a.]"

    def test_dot_to_bracket_handles_leading_double_dot(self) -> None:
        assert DecodeUtils.dot_to_bracket_top_level("..a") == ".[a]"

    def test_decode_returns_none_for_none_input(self) -> None:
        assert DecodeUtils.decode(None) is None


class TestOverflowProvenanceAndShift:
    def test_combine_reads_generated_slots_in_index_order(self) -> None:
        generated = MAX_SAFE_ARRAY_INDEX + 1
        source = OverflowDict(
            {str(generated + 1): "explicit", str(generated): "generated", "2": "canonical"},
            max_index=generated,
            generated_indices={generated},
        )
        spread = Utils.combine("prefix", source)
        assert isinstance(spread, OverflowDict)
        # Slots go after the value on the left in index order; the explicit key keeps its place and is not overwritten.
        assert spread == {
            "0": "prefix",
            "3": "canonical",
            str(generated + 1): "explicit",
            str(generated + 2): "generated",
        }
        assert spread.generated_indices == {generated + 2}

    def test_overflow_merge_unions_generated_slots_and_advances_the_cursor(self) -> None:
        first = MAX_SAFE_ARRAY_INDEX + 1
        second = first + 2
        target = OverflowDict({str(first): "left"}, max_index=first, generated_indices={first})
        source = OverflowDict(
            {str(second): "right", "2": "canonical"},
            max_index=second,
            generated_indices={second},
        )
        merged = Utils.merge(target, source)
        assert isinstance(merged, OverflowDict)
        assert merged == {str(first): "left", str(second): "right", "2": "canonical"}
        assert merged.generated_indices == {first, second}
        assert merged.max_index == second
        appended = Utils.combine(merged, "tail")
        assert isinstance(appended, OverflowDict)
        assert appended[str(second + 1)] == "tail"
        assert appended.generated_indices == {first, second, second + 1}

    def test_copying_provenance_skips_absent_keys(self) -> None:
        generated = MAX_SAFE_ARRAY_INDEX + 1
        source = OverflowDict({str(generated): "source"}, max_index=generated, generated_indices={generated})
        target = OverflowDict({"explicit": "keep"})
        target.merge_generated_from(source)
        assert target.generated_indices is None
        assert target.pop("explicit") == "keep"
        assert target == {}

    def test_shift_drops_holes_without_reserving_their_keys(self) -> None:
        generated = MAX_SAFE_ARRAY_INDEX + 1
        hole = str(generated + 1)
        source = OverflowDict(
            {hole: Undefined(), str(generated): "generated", "0": "canonical", "named": "explicit"},
            max_index=generated + 1,
            generated_indices={generated},
        )
        result = Utils.merge("prefix", source)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert list(result.items()) == [("0", "prefix"), (hole, "generated"), ("1", "canonical"), ("named", "explicit")]
        assert result.generated_indices == {generated + 1}
        assert result.max_index == generated + 2
        assert isinstance(source[hole], Undefined)

    def test_parse_canonical_and_bounded_index_helpers(self) -> None:
        assert parse_canonical_index("0") == 0
        assert parse_canonical_index("42") == 42
        assert parse_canonical_index("9007199254740991") == 9_007_199_254_740_991
        assert parse_canonical_index("9007199254740992") is None
        assert parse_canonical_index("01") is None
        assert parse_canonical_index("-1") is None
        assert parse_canonical_index("") is None
        assert parse_canonical_index(0) is None
        assert parse_canonical_index("9" * 4301) is None
        assert parse_canonical_index("\u0661") is None

        assert parse_bounded_decimal_index("0", 1) == 0
        assert parse_bounded_decimal_index("9007199254740992", 16) == 9_007_199_254_740_992
        assert parse_bounded_decimal_index("9" * 4301, 16) is None
        assert parse_bounded_decimal_index("01", 16) is None
        assert parse_bounded_decimal_index("", 16) is None
        assert parse_bounded_decimal_index(123, 16) is None

    def test_direct_occupied_key_combine(self) -> None:
        overflow = OverflowDict({"9007199254740991": "x", "9007199254740992": "kept"})
        assert overflow.max_index == 9_007_199_254_740_991
        result = Utils.combine(overflow, "y")
        assert isinstance(result, OverflowDict)
        assert result == {
            "9007199254740991": "x",
            "9007199254740992": "kept",
            "9007199254740993": "y",
        }
        assert result.max_index == 9_007_199_254_740_993
        assert result.generated_indices == {9_007_199_254_740_993}

    def test_direct_explicit_key_before_shift(self) -> None:
        overflow = OverflowDict({"0": "z", "9007199254740991": "x", "9007199254740992": "kept"})
        result = Utils.merge("s", overflow)  # type: ignore[arg-type]
        assert isinstance(result, OverflowDict)
        assert result == {
            "0": "s",
            "1": "z",
            "9007199254740992": "kept",
            "9007199254740993": "x",
        }
        assert result.max_index == 9_007_199_254_740_993
        assert result.generated_indices == {9_007_199_254_740_993}

    def test_direct_append_then_shift_preserves_order_without_swaps(self) -> None:
        ov = Utils.merge(OverflowDict({"0": "z", "9007199254740991": "x"}), "y")  # type: ignore[arg-type]
        assert isinstance(ov, OverflowDict)
        assert ov == {"0": "z", "9007199254740991": "x", "9007199254740992": "y"}
        assert ov.generated_indices == {9_007_199_254_740_992}

        shifted = Utils.merge("s", ov)  # type: ignore[arg-type]
        assert isinstance(shifted, OverflowDict)
        assert shifted == {
            "0": "s",
            "1": "z",
            "9007199254740992": "x",
            "9007199254740993": "y",
        }
        assert shifted.max_index == 9_007_199_254_740_993
        assert shifted.generated_indices == {9_007_199_254_740_992, 9_007_199_254_740_993}

    def test_direct_explicit_key_append_then_shift(self) -> None:
        ov = Utils.combine(OverflowDict({"0": "z", "9007199254740991": "x", "9007199254740992": "kept"}), "y")
        assert isinstance(ov, OverflowDict)
        shifted = Utils.merge("s", ov)  # type: ignore[arg-type]
        assert isinstance(shifted, OverflowDict)
        assert shifted == {
            "0": "s",
            "1": "z",
            "9007199254740992": "kept",
            "9007199254740993": "x",
            "9007199254740994": "y",
        }

    @pytest.mark.parametrize("generated_first", [True, False])
    def test_explicit_key_pins_overflow_collision_in_either_order(self, generated_first: bool) -> None:
        index = MAX_SAFE_ARRAY_INDEX + 1
        key = str(index)
        generated = OverflowDict({key: "generated"}, max_index=index, generated_indices={index})
        explicit = {key: "explicit"}
        target, source = (generated, explicit) if generated_first else (explicit, generated)
        expected = [target[key], source[key]]
        merged = Utils.merge(target, source)

        assert isinstance(merged, OverflowDict)
        assert merged.generated_indices is None
        assert Utils.merge("prefix", merged) == {"0": "prefix", key: expected}  # type: ignore[arg-type]

    @pytest.mark.parametrize("other_is_generated", [True, False])
    @pytest.mark.parametrize("generated_first", [True, False])
    def test_implicit_overflow_collisions_leave_key_shiftable(
        self, other_is_generated: bool, generated_first: bool
    ) -> None:
        index = MAX_SAFE_ARRAY_INDEX + 1
        key = str(index)
        generated = OverflowDict({"0": "z", key: "generated"}, max_index=index, generated_indices={index})
        other = (
            OverflowDict({key: "also generated"}, max_index=index, generated_indices={index})
            if other_is_generated
            else {key: Undefined()}
        )
        target, source = (generated, other) if generated_first else (other, generated)
        merged = Utils.merge(target, source)

        assert isinstance(merged, OverflowDict)
        shifted = Utils.merge("prefix", merged)  # type: ignore[arg-type]
        assert isinstance(shifted, OverflowDict)
        # Every generated slot moves up by one and no explicit key is overwritten
        moved = {str(int(k) + 1): v for k, v in merged.items() if k != "0"}
        assert shifted == {"0": "prefix", "1": "z", **moved}
        assert shifted.generated_indices == {int(k) for k in moved}

    def test_seeded_compact_reinsert_shift_provenance_invalidation(self) -> None:
        ov = OverflowDict(
            {"0": "z", "9007199254740991": "x", "9007199254740992": Undefined()},
            max_index=9_007_199_254_740_992,
            generated_indices={9_007_199_254_740_992},
        )
        # Explicitly assert BEFORE compact
        assert "9007199254740992" in ov
        assert ov.generated_indices == {9_007_199_254_740_992}

        Utils.compact({"a": ov})

        # Explicitly assert AFTER compact
        assert "9007199254740992" not in ov
        assert ov.generated_indices is None

        merged = Utils.merge(ov, {"9007199254740992": "explicit"})
        assert isinstance(merged, OverflowDict)
        assert merged.generated_indices is None

        shifted = Utils.merge("s", merged)  # type: ignore[arg-type]
        assert isinstance(shifted, OverflowDict)
        assert shifted == {
            "0": "s",
            "1": "z",
            "9007199254740992": "explicit",
            "9007199254740993": "x",
        }

    def test_mixed_4301_digit_explicit_key_overflow_append_and_shift(self) -> None:
        big_key = "9" * 4301
        ov = OverflowDict({"0": "z", "9007199254740991": "x", big_key: "big"})
        appended = Utils.merge(ov, "y")  # type: ignore[arg-type]
        assert isinstance(appended, OverflowDict)
        assert appended == {
            "0": "z",
            "9007199254740991": "x",
            big_key: "big",
            "9007199254740992": "y",
        }
        shifted = Utils.merge("s", appended)  # type: ignore[arg-type]
        assert isinstance(shifted, OverflowDict)
        assert shifted == {
            "0": "s",
            "1": "z",
            "9007199254740992": "x",
            "9007199254740993": "y",
            big_key: "big",
        }

        # Consecutive shifts move generated slots monotonically while skipping occupied explicit keys
        ov_multi = OverflowDict(
            {"0": "w", "9007199254740991": "x", "9007199254740992": "e1", "9007199254740993": "e2"},
            max_index=9_007_199_254_740_991,
        )
        ov_multi = Utils.merge(ov_multi, "y")  # type: ignore[arg-type]
        ov_multi = Utils.merge(ov_multi, "z")  # type: ignore[arg-type]
        assert ov_multi == {
            "0": "w",
            "9007199254740991": "x",
            "9007199254740992": "e1",
            "9007199254740993": "e2",
            "9007199254740994": "y",
            "9007199254740995": "z",
        }
        shift_1 = Utils.merge("s1", ov_multi)  # type: ignore[arg-type]
        assert isinstance(shift_1, OverflowDict)
        assert shift_1 == {
            "0": "s1",
            "1": "w",
            "9007199254740992": "e1",
            "9007199254740993": "e2",
            "9007199254740994": "x",
            "9007199254740995": "y",
            "9007199254740996": "z",
        }
        shift_2 = Utils.merge("s2", shift_1)  # type: ignore[arg-type]
        assert isinstance(shift_2, OverflowDict)
        assert shift_2 == {
            "0": "s2",
            "1": "s1",
            "2": "w",
            "9007199254740992": "e1",
            "9007199254740993": "e2",
            "9007199254740995": "x",
            "9007199254740996": "y",
            "9007199254740997": "z",
        }

    def test_overflow_dict_mutation_methods_prune_generated_indices(self) -> None:
        ov = OverflowDict(
            {"9007199254740991": "x", "9007199254740992": "y", "9007199254740993": "z"},
            max_index=9_007_199_254_740_993,
            generated_indices={9_007_199_254_740_992, 9_007_199_254_740_993},
        )
        assert ov.pop("missing", None) is None
        assert ov.pop("9007199254740992") == "y"
        assert ov.generated_indices == {9_007_199_254_740_993}
        k, v = ov.popitem()
        assert (k, v) == ("9007199254740993", "z")
        assert ov.generated_indices is None

        ov2 = OverflowDict(
            {"9007199254740992": "y"},
            max_index=9_007_199_254_740_992,
            generated_indices={9_007_199_254_740_992},
        )
        ov2_deep = copy.deepcopy(ov2)
        assert ov2_deep.generated_indices == {9_007_199_254_740_992}
        ov2.clear()
        assert ov2.max_index == -1
        assert ov2.generated_indices is None

    def test_conflict_containers_copy_and_update(self) -> None:
        cl = ConflictList([{"a": 1}, "b"])
        cl_copy = copy.copy(cl)
        assert isinstance(cl_copy, ConflictList)
        assert cl_copy == cl and cl_copy is not cl

        cd = ConflictDict({"0": "a", "2": "b"})
        assert cd.max_index == 2
        cd["5"] = "c"
        assert cd.max_index == 5
        cd.update({"7": "d"})
        assert cd.max_index == 7
        cd_copy = copy.copy(cd)
        cd_deep = copy.deepcopy(cd)
        assert isinstance(cd_copy, ConflictDict) and cd_copy.max_index == 7
        assert isinstance(cd_deep, ConflictDict) and cd_deep.max_index == 7

    @pytest.mark.parametrize("marker", [OverflowDict, ConflictDict])
    def test_dict_marker_tracks_in_place_union_and_setdefault(
        self, marker: t.Type[t.Union[OverflowDict, ConflictDict]]
    ) -> None:
        mapping = marker({"21": "x"})
        alias = mapping
        assert mapping.setdefault("30", "y") == "y"
        assert mapping.max_index == 30
        assert mapping.setdefault("30", "ignored") == "y"
        assert mapping.setdefault("31", Undefined()) == Undefined()
        assert mapping.max_index == 30
        mapping |= {"35": "z", "no-index": "plain"}
        assert mapping is alias
        assert mapping.max_index == 35
        assert mapping["no-index"] == "plain"

    @pytest.mark.parametrize("marker", [OverflowDict, ConflictDict])
    @pytest.mark.parametrize("in_place_union", [False, True], ids=["update", "in-place-union"])
    def test_dict_marker_exposes_writes_to_the_iterable(
        self, marker: t.Type[t.Union[OverflowDict, ConflictDict]], in_place_union: bool
    ) -> None:
        mapping = marker()
        alias = mapping

        def pairs() -> t.Iterator[t.Tuple[str, str]]:
            yield "30", "first"
            assert alias.max_index == 30
            yield "31", alias["30"]

        if in_place_union:
            mapping |= pairs()
        else:
            assert mapping.update(pairs()) is None

        assert mapping is alias
        assert mapping == {"30": "first", "31": "first"}
        assert mapping.max_index == 31

    @pytest.mark.parametrize("marker", [OverflowDict, ConflictDict])
    def test_dict_marker_update_applies_keywords_after_positional_entries(
        self, marker: t.Type[t.Union[OverflowDict, ConflictDict]]
    ) -> None:
        mapping = marker()
        mapping.update({"20": "first"}, **{"20": "override", "22": "next"})
        mapping.update(other="ordinary key")

        assert mapping == {"20": "override", "22": "next", "other": "ordinary key"}
        assert mapping.max_index == 22

    @pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
    def test_dict_markers_preserve_pickle_state(self, protocol: int) -> None:
        index = MAX_SAFE_ARRAY_INDEX + 1
        overflow = OverflowDict({"21": "x", str(index): "generated"}, max_index=index + 1, generated_indices={index})
        restored = pickle.loads(pickle.dumps(overflow, protocol=protocol))
        assert type(restored) is OverflowDict
        assert restored == overflow
        assert restored.max_index == index + 1
        assert restored.generated_indices == {index}
        appended = Utils.combine(restored, "tail")
        assert isinstance(appended, OverflowDict)
        assert appended[str(index + 2)] == "tail"

        conflict = ConflictDict({"21": "x"}, max_index=30)
        restored = pickle.loads(pickle.dumps(conflict, protocol=protocol))
        assert type(restored) is ConflictDict
        assert restored == conflict
        assert restored.max_index == 30

    @pytest.mark.parametrize("marker", [OverflowDict, ConflictDict])
    def test_dict_marker_loads_older_pickle_without_metadata(
        self, marker: t.Type[t.Union[OverflowDict, ConflictDict]]
    ) -> None:
        original = dict.__new__(marker)
        dict.update(original, {"21": "x", "plain": "key", "25": Undefined()})
        restored = pickle.loads(pickle.dumps(original, protocol=0))

        assert type(restored) is marker
        assert restored == original
        assert restored.max_index == 21
        if isinstance(restored, OverflowDict):
            assert restored.generated_indices is None

    def test_merge_skips_falsy_primitive_sources_while_preserving_empty_containers(self) -> None:
        # An absent source (``None`` at the top level, or ``Undefined``) leaves the target alone.
        for absent in (None, Undefined()):
            assert Utils.merge("kept", absent) == "kept"  # type: ignore[arg-type]
            assert Utils.merge(["kept"], absent) == ["kept"]  # type: ignore[arg-type]

        # Any other falsy value is a value to merge (Node qs 6.17.2), not the absence of one.
        for falsy in ("", False, 0, 0.0, float("nan")):
            assert Utils.merge("kept", falsy) == ["kept", falsy]  # type: ignore[arg-type]
            assert Utils.merge(["kept"], falsy) == ["kept", falsy]  # type: ignore[arg-type]
        assert Utils.merge({"a": 1}, "") == [{"a": 1}, ""]  # type: ignore[arg-type]
        # ... below the top level, ``None`` is one of them
        assert Utils.merge({"a": ["x"]}, {"a": None}) == {"a": ["x", None]}  # type: ignore[arg-type]
        # The 1.x contract of ``strict_merge=False`` keeps a falsy scalar from becoming a key of a mapping
        loose = DecodeOptions(strict_merge=False)
        for falsy in ("", False, 0, None):
            assert Utils.merge({"a": {"b": 1}}, {"a": falsy}, loose) == {"a": {"b": 1}}  # type: ignore[arg-type]

        # Empty containers are truthy in JS merge and must not be dropped.
        assert Utils.merge("kept", []) == ["kept"]  # type: ignore[arg-type]
        assert Utils.merge("kept", {}) == ["kept", {}]  # type: ignore[arg-type]
        # Large arbitrary-precision integers must not coerce to float (OverflowError).
        huge = 10**400
        assert Utils.merge("kept", huge) == ["kept", huge]  # type: ignore[arg-type]

    def test_compact_materializes_sparse_list_inside_tuple(self) -> None:
        from qs_codec.utils.merge_support import SparseList

        sparse = SparseList()
        sparse[0] = "a"
        sparse[2] = "b"
        assert Utils.compact({"t": (sparse, Undefined(), "z")}) == {"t": (["a", "b"], "z")}
