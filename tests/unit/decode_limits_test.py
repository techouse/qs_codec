"""Parameter and list limits, including overflow and cumulative growth."""

import typing as t
from importlib import import_module

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.models.overflow_dict import ConflictDict, OverflowDict
from qs_codec.utils.decode_utils import DecodeUtils


class TestParameterList:
    @pytest.mark.parametrize(
        "query, options, expected, raises_error",
        [
            pytest.param(
                "a=1&b=2&c=3",
                DecodeOptions(parameter_limit=5, raise_on_limit_exceeded=True),
                {"a": "1", "b": "2", "c": "3"},
                False,
                id="within-parameter-limit-raise",
            ),
            pytest.param(
                "a=1&b=2&c=3&d=4&e=5&f=6",
                DecodeOptions(parameter_limit=3, raise_on_limit_exceeded=True),
                None,
                True,
                id="parameter-limit-exceeded-raise",
            ),
            pytest.param(
                "a=1&b=2&c=3&d=4&e=5",
                DecodeOptions(parameter_limit=3),
                {"a": "1", "b": "2", "c": "3"},
                False,
                id="exceeded-parameter-limit-silent-default",
            ),
            pytest.param(
                "a=1&b=2&c=3&d=4&e=5",
                DecodeOptions(parameter_limit=3, raise_on_limit_exceeded=False),
                {"a": "1", "b": "2", "c": "3"},
                False,
                id="exceeded-parameter-limit-silent-false",
            ),
            pytest.param(
                "a=1&b=2&c=3&d=4&e=5&f=6",
                DecodeOptions(parameter_limit=float("inf")),
                {"a": "1", "b": "2", "c": "3", "d": "4", "e": "5", "f": "6"},
                False,
                id="unlimited-parameters",
            ),
            pytest.param(
                "a=1&b=2&c=3",
                DecodeOptions(parameter_limit=0),
                None,
                True,
                id="zero-parameter-limit",
            ),
            pytest.param(
                "a=1&b=2&c=3",
                DecodeOptions(parameter_limit=-1),
                None,
                True,
                id="negative-parameter-limit",
            ),
        ],
    )
    def test_parameter_limit(
        self, query: str, options: DecodeOptions, expected: t.Optional[t.Mapping[str, t.Any]], raises_error: bool
    ) -> None:
        if raises_error:
            with pytest.raises(ValueError):
                decode(query, options)
        else:
            assert decode(query, options) == expected


class TestListLimit:

    @pytest.mark.parametrize(
        "query, options",
        [
            pytest.param(
                "a=1,2,3&a=4,5,6",
                DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True),
                id="cumulative-comma-groups",
            ),
            pytest.param(
                "a=v,v,v,v,v&a=v,v,v,v,v&a=v,v,v,v,v",
                DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True),
                id="already-overflowed-comma-groups",
            ),
            pytest.param("a=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), id="duplicate-scalars"),
            pytest.param(
                "a[]=x&a[]=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), id="duplicate-brackets"
            ),
            pytest.param(
                "a=x&a[0]=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), id="scalar-then-index"
            ),
            pytest.param(
                "a[0]=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), id="index-then-scalar"
            ),
            pytest.param(
                "a[0]=x&a[]=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), id="index-then-bracket"
            ),
        ],
    )
    def test_raises_when_cumulative_list_growth_exceeds_limit(self, query: str, options: DecodeOptions) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(query, options)

    @pytest.mark.parametrize(
        "query",
        [
            pytest.param("a=x&a[0]=y", id="scalar-then-index"),
            pytest.param("a[0]=x&a=y", id="index-then-scalar"),
            pytest.param("a[0]=x&a[]=y", id="index-then-bracket"),
        ],
    )
    def test_mixed_notation_becomes_overflow_dict_without_raising(self, query: str) -> None:
        result = decode(query, DecodeOptions(list_limit=1))

        assert result == {"a": {"0": "x", "1": "y"}}
        assert isinstance(result["a"], OverflowDict)

    def test_cumulative_comma_groups_become_overflow_dict_without_raising(self) -> None:
        result = decode("a=1,2,3&a=4,5,6", DecodeOptions(comma=True, list_limit=5))

        assert result == {"a": {"0": "1", "1": "2", "2": "3", "3": "4", "4": "5", "5": "6"}}
        assert isinstance(result["a"], OverflowDict)

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param(
                "a=1,2&a[]=x",
                {"a": {"0": "1", "1": "2", "2": "x"}},
                id="overflow-then-bracket",
            ),
            pytest.param(
                "a[]=x&a=1,2",
                {"a": {"0": "x", "1": "1", "2": "2"}},
                id="bracket-then-overflow",
            ),
            pytest.param(
                "a=x&a=x&a[]=x",
                {"a": {"0": "x", "1": "x", "2": "x"}},
                id="duplicates-then-bracket",
            ),
        ],
    )
    def test_overflow_values_merge_with_bracket_assignments(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        result = decode(query, DecodeOptions(comma=True, list_limit=1))

        assert result == expected
        assert isinstance(result["a"], OverflowDict)

    def test_mapping_values_merge_with_later_bracket_assignment(self) -> None:
        result = decode("a=1,2&a[2]=z&a[]=x", DecodeOptions(comma=True, list_limit=2))

        # An appended `[]` value joins the overflowed list instead of nesting under its first index.
        assert result == {"a": {"0": "1", "1": "2", "2": "z", "3": "x"}}

    def test_raises_before_decoding_oversized_flat_comma_value(self) -> None:
        decoded_values: t.List[str] = []

        def decoder(value: t.Optional[str], charset: t.Optional[Charset], kind: DecodeKind) -> t.Optional[str]:
            if kind == DecodeKind.VALUE and value is not None:
                decoded_values.append(value)
            return DecodeUtils.decode(value, charset)

        options = DecodeOptions(
            comma=True,
            list_limit=1,
            raise_on_limit_exceeded=True,
            decoder=decoder,
        )

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=1,2", options)

        assert decoded_values == []

    def test_raises_before_decoding_oversized_nested_flat_comma_value(self) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                "a[b]=1,2,3,4,5,6",
                DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True),
            )

    def test_keeps_flat_comma_values_at_or_below_limit(self) -> None:
        options = DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True)

        assert decode("a=1,2,3&a=4", options) == {"a": ["1", "2", "3", "4"]}
        assert decode("a=1,2,3,4,5", options) == {"a": ["1", "2", "3", "4", "5"]}

    @pytest.mark.parametrize(
        "query",
        ["a[]=1,2,3,4", {"a[]": "1,2,3,4"}, "a[b][]=1,2,3,4", {"a[b][]": "1,2,3,4"}],
    )
    def test_bracket_comma_group_raises_at_inner_limit(self, query: t.Union[str, t.Mapping[str, str]]) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(query, DecodeOptions(comma=True, list_limit=3, raise_on_limit_exceeded=True))

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[]=1,2,3", {"a": [["1", "2", "3"]]}, id="query-string"),
            pytest.param({"a[]": "1,2,3"}, {"a": ["1", "2", "3"]}, id="structured-mapping"),
        ],
    )
    def test_bracket_comma_group_at_limit(
        self, query: t.Union[str, t.Mapping[str, str]], expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, DecodeOptions(comma=True, list_limit=3, raise_on_limit_exceeded=True)) == expected

    def test_non_raising_oversized_bracket_comma_group_remains_nested(self) -> None:
        assert decode("a[]=1,2,3,4", DecodeOptions(comma=True, list_limit=3)) == {"a": [["1", "2", "3", "4"]]}

    def test_bracket_comma_limit_precedes_value_decoding(self) -> None:
        decoded_values: t.List[str] = []

        def decoder(value: t.Optional[str], charset: t.Optional[Charset], kind: DecodeKind) -> t.Optional[str]:
            if kind == DecodeKind.VALUE and value is not None:
                decoded_values.append(value)
            return DecodeUtils.decode(value, charset)

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                "a[]=1,2,3,4",
                DecodeOptions(comma=True, list_limit=3, raise_on_limit_exceeded=True, decoder=decoder),
            )
        assert decoded_values == []

    def test_repeated_bracket_comma_groups_enforce_outer_limit(self) -> None:
        options = DecodeOptions(comma=True, list_limit=2, raise_on_limit_exceeded=True)
        assert decode("a[]=1,2&a[]=3,4", options) == {"a": [["1", "2"], ["3", "4"]]}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[]=1,2&a[]=3,4&a[]=5,6", options)

    def test_counts_bracketed_comma_groups_as_outer_elements(self) -> None:
        options = DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True)

        assert decode("a[]=1,2,3&a[]=4,5,6", options) == {"a": [["1", "2", "3"], ["4", "5", "6"]]}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[]=1,2,3,4,5,6", options)

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                "a[]=1,2,3",
                DecodeOptions(comma=True, list_limit=0, raise_on_limit_exceeded=True),
            )

    def test_current_list_length_calculation(self) -> None:
        # Test for line 166 in decode.py
        # This test creates a scenario where the current list length is calculated
        # when a parent key is found in a list

        # Create a query string with a nested array
        query = "a[0][]=1&a[0][]=2&a[0][]=3"

        # Decode with a reasonable list limit
        options = DecodeOptions(list_limit=5, raise_on_limit_exceeded=True)
        result = decode(query, options)
        assert result == {"a": [["1", "2", "3"]]}

        # Now decode with a list limit that would be exceeded
        # This should raise a ValueError because we're trying to create a list with more items than allowed
        options_limit = DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(query, options_limit)

    @pytest.mark.parametrize(
        "query, options, expected, raises_error",
        [
            pytest.param(
                "a[]=1&a[]=2&a[]=3",
                DecodeOptions(list_limit=5, raise_on_limit_exceeded=True),
                {"a": ["1", "2", "3"]},
                False,
                id="within-list-limit",
            ),
            pytest.param(
                "a[]=1&a[]=2&a[]=3&a[]=4",
                DecodeOptions(list_limit=3, raise_on_limit_exceeded=True),
                None,
                True,
                id="exceed-list-limit-raise",
            ),
            pytest.param(
                "a[1]=1&a[2]=2&a[3]=3&a[4]=4&a[5]=5&a[6]=6",
                DecodeOptions(list_limit=5),
                {"a": {"1": "1", "2": "2", "3": "3", "4": "4", "5": "5", "6": "6"}},
                False,
                id="convert-to-map",
            ),
            pytest.param(
                "a[]=1&a[]=2", DecodeOptions(list_limit=0), {"a": {"0": "1", "1": "2"}}, False, id="zero-list-limit"
            ),
            pytest.param(
                "a[]=1&a[]=2",
                DecodeOptions(list_limit=-1, raise_on_limit_exceeded=True),
                None,
                True,
                id="negative-list-limit-raise",
            ),
            pytest.param(
                "a[0][]=1&a[0][]=2&a[0][]=3&a[0][]=4",
                DecodeOptions(list_limit=3, raise_on_limit_exceeded=True),
                None,
                True,
                id="nested-list-limit-raise",
            ),
            pytest.param(
                "a=1,2,3,4,5",
                DecodeOptions(list_limit=3, raise_on_limit_exceeded=True, comma=True),
                None,
                True,
                id="comma-separated-list-exceed-limit",
            ),
            pytest.param(
                "foo[]=1,2",
                DecodeOptions(list_limit=0, raise_on_limit_exceeded=True, comma=True),
                None,
                True,
                id="bracket-comma-list-zero-limit-raise",
            ),
            pytest.param(
                "foo[]=1,2",
                DecodeOptions(list_limit=-1, raise_on_limit_exceeded=True, comma=True),
                None,
                True,
                id="bracket-comma-list-negative-limit-raise",
            ),
            pytest.param(
                "a[1001]=b",
                DecodeOptions(list_limit=1000, raise_on_limit_exceeded=True),
                None,
                True,
                id="indexed-notation-exceeds-list-limit-raise",
            ),
            pytest.param(
                "a[0]=1&a[1]=2&a[2]=3&a[10]=4",
                DecodeOptions(list_limit=6, raise_on_limit_exceeded=True),
                None,
                True,
                id="sparse-index-exceeds-list-limit-raise",
            ),
        ],
    )
    def test_list_limit(
        self, query: str, options: DecodeOptions, expected: t.Optional[t.Mapping[str, t.Any]], raises_error: bool
    ) -> None:
        if raises_error:
            with pytest.raises(ValueError):
                decode(query, options)
        else:
            assert decode(query, options) == expected

    def test_comma_list_over_limit_converts_to_overflow_dict(self) -> None:
        result = decode("a=1,2,3,4", DecodeOptions(comma=True, list_limit=3))

        assert isinstance(result["a"], OverflowDict)
        assert result == {"a": {"0": "1", "1": "2", "2": "3", "3": "4"}}

    def test_default_decoder_does_not_copy_parser_owned_lists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def unexpected_copy(_tokens: t.Mapping[str, t.Any]) -> t.NoReturn:
            pytest.fail("the default decoder should not copy parser-owned lists")

        monkeypatch.setattr(import_module("qs_codec.decode"), "_copy_input", unexpected_copy)
        assert decode("a=1,2&a=3", DecodeOptions(comma=True)) == {"a": ["1", "2", "3"]}

    def test_mapping_comma_list_over_limit_becomes_overflow_without_raise(self) -> None:
        result = decode({"a": "1,2,3,4"}, DecodeOptions(comma=True, list_limit=3))

        # Object input converts a comma-split value past the limit like a query string does (Node qs 6.17.2)
        assert result == {"a": {"0": "1", "1": "2", "2": "3", "3": "4"}}
        assert isinstance(result["a"], OverflowDict)

    def test_mapping_comma_list_over_limit_raises(self) -> None:
        with pytest.raises(ValueError):
            decode({"a": "1,2,3,4"}, DecodeOptions(comma=True, list_limit=3, raise_on_limit_exceeded=True))

    def test_strict_list_limit_does_not_recursively_check_mapping_values(self) -> None:
        source = {"a": [["x", "y"]]}
        options = DecodeOptions(comma=True, list_limit=1, raise_on_limit_exceeded=True)

        assert decode(source, options) == {"a": [["x", "y"]]}
        with pytest.raises(ValueError):
            decode("a[]=x,y", options)

    def test_overflow_append_after_dictionary_writes(self) -> None:
        overflow = decode("a[21]=x")["a"]
        assert isinstance(overflow, OverflowDict)
        assert overflow.setdefault("30", "y") == "y"
        assert decode({"a": overflow, "[a]": "z"}) == {"a": {"21": "x", "30": "y", "31": "z"}}

        overflow |= [("40", "w")]
        assert decode({"a": overflow, "[a]": "z"}) == {"a": {"21": "x", "30": "y", "40": "w", "41": "z"}}

    @pytest.mark.parametrize("prepend", [False, True], ids=["append", "prepend"])
    def test_reused_overflow_checks_current_strict_limit(self, prepend: bool) -> None:
        overflow = decode("a[21]=x")["a"]
        source = {"a": "y", "[a]": overflow} if prepend else {"a": overflow, "[a]": "y"}
        # A lone scalar before an overflow mapping that has no index 0 leaves its indices where they were.
        expected = {"0": "y", "21": "x"} if prepend else {"21": "x", "22": "y"}

        result = decode(source, DecodeOptions(list_limit=23, raise_on_limit_exceeded=True))
        assert isinstance(result["a"], OverflowDict)
        assert result["a"] == expected
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(source, DecodeOptions(list_limit=22 if not prepend else 21, raise_on_limit_exceeded=True))
        assert overflow == {"21": "x"}

    def test_reused_overflow_prepend_checks_occupied_indices_only(self) -> None:
        overflow = OverflowDict({"label": "x"}, max_index=21)
        source = {"a": "y", "[a]": overflow}

        assert decode(source, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)) == {
            "a": {"0": "y", "label": "x"}
        }
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(source, DecodeOptions(list_limit=0, raise_on_limit_exceeded=True))

    def test_cleared_conflict_dict_restarts_at_zero(self) -> None:
        conflict = decode("a[z]=o&a=p&a[y]=q")["a"]
        assert isinstance(conflict, ConflictDict)
        conflict.clear()

        result = decode({"a": conflict, "[a]": "r"}, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))
        assert result == {"a": {"0": "r"}}
        assert conflict == {} and conflict.max_index == -1

    def test_explicit_overflow_collision_survives_a_later_shift(self) -> None:
        overflow = decode("a[0]=z&a[9007199254740991]=x&a=y&a[9007199254740992]=kept")["a"]
        assert isinstance(overflow, OverflowDict)
        assert decode({"a": "prefix", "[a]": overflow}) == {
            "a": {"0": "prefix", "1": "z", "9007199254740992": ["y", "kept"], "9007199254740993": "x"}
        }
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                {"a": "prefix", "[a]": overflow},
                DecodeOptions(list_limit=9_007_199_254_740_993, raise_on_limit_exceeded=True),
            )

    def test_named_key_of_an_overflow_source_makes_an_unnamed_overflow_target_an_object(self) -> None:
        # Mapping input keeps the library's overflow markers (README "Decoding"); Node's `copyInput` drops them, so
        # the values come from Node qs 6.17.2 `utils.merge` on the same marked objects:
        #   merge(markOverflow({0: 'p', 1: 'q'}, 1), markOverflow({0: 'r', 1: 's', b: 'y'}, 1), {arrayLimit: 1})
        #     -> {0: 'p', 1: 'q', 2: 'r', 3: 's', b: 'y'}
        #   merge(<that>, ['z'], {arrayLimit: 1}) -> {0: {0: 'p', 1: 'z'}, 1: 'q', 2: 'r', 3: 's', b: 'y'}
        options = DecodeOptions(list_limit=1)
        unnamed = decode("a[]=p&a[]=q", options)["a"]
        named = decode("a[]=r&a[]=s&a[b]=y", options)["a"]
        assert isinstance(unnamed, OverflowDict) and not unnamed.named
        assert isinstance(named, OverflowDict) and named.named

        merged = decode({"a": unnamed, "[a]": named}, options)["a"]
        assert merged == {"0": "p", "1": "q", "2": "r", "3": "s", "b": "y"}
        assert isinstance(merged, OverflowDict)
        assert merged.named and merged.max_index == 3
        # Now an object past the limit: a list merges into it key by key instead of going after index 3.
        assert decode({"a": merged, "[a]": ["z"]}, options) == {
            "a": {"0": {"0": "p", "1": "z"}, "1": "q", "2": "r", "3": "s", "b": "y"}
        }
        assert unnamed == {"0": "p", "1": "q"} and not unnamed.named

    def test_key_by_key_overflow_merge_takes_the_source_cursor_and_generated_slots(self) -> None:
        # Indices past 2^53 - 1 are not canonical (README: intentional divergence); Node loses precision there, so
        # there is no Node equivalent.
        target = decode("a[0]=z&a[9007199254740991]=x&a=y&a[b]=n")["a"]
        assert isinstance(target, OverflowDict) and target.named
        assert target.generated_indices == {9_007_199_254_740_992}
        source = decode("a[9007199254740992]=k1&a[9007199254740993]=k2&a[9007199254740991]=w&a=v")["a"]
        assert isinstance(source, OverflowDict)
        assert source.generated_indices == {9_007_199_254_740_994}
        assert source.max_index == 9_007_199_254_740_994

        merged = decode({"a": target, "[a]": source})["a"]
        assert merged == {
            "0": "z",
            "9007199254740991": ["x", "w"],
            "9007199254740992": ["y", "k1"],
            "9007199254740993": "k2",
            "9007199254740994": "v",
            "b": "n",
        }
        assert isinstance(merged, OverflowDict)
        # The cursor moves up to the source's generated slot, which stays generated. The target's own generated slot
        # met an explicit key of the source, so it is pinned.
        assert merged.max_index == 9_007_199_254_740_994
        assert merged.generated_indices == {9_007_199_254_740_994}
        # A scalar put in front moves the canonical and generated slots up and leaves the explicit keys where they are.
        assert decode({"a": "prefix", "[a]": merged}) == {
            "a": {
                "0": "prefix",
                "1": "z",
                "9007199254740992": ["y", "k1"],
                "9007199254740993": "k2",
                "9007199254740994": ["x", "w"],
                "9007199254740995": "v",
                "b": "n",
            }
        }
        appended = decode({"a": merged, "[a]": "tail"})["a"]
        assert isinstance(appended, OverflowDict)
        assert appended["9007199254740995"] == "tail"
        assert appended.max_index == 9_007_199_254_740_995

    def test_comma_list_negative_limit_converts_to_overflow_dict(self) -> None:
        result = decode("a=1,2", DecodeOptions(comma=True, list_limit=-1))

        assert isinstance(result["a"], OverflowDict)
        assert result == {"a": {"0": "1", "1": "2"}}

    def test_bracket_comma_list_negative_limit_converts_wrapped_value_to_overflow_dict(self) -> None:
        result = decode("a[]=1,2", DecodeOptions(comma=True, list_limit=-1))

        assert isinstance(result["a"], OverflowDict)
        assert result == {"a": {"0": ["1", "2"]}}

    @pytest.mark.parametrize(
        "options, expected_query, expected_mapping",
        [
            pytest.param(
                DecodeOptions(comma=True, list_limit=3),
                {"foo": [["1", "2", "3", "4"]]},
                {"foo": {"0": "1", "1": "2", "2": "3", "3": "4"}},
                id="over-inner-list-limit",
            ),
            pytest.param(
                DecodeOptions(comma=True, list_limit=0),
                {"foo": {"0": ["1", "2", "3", "4"]}},
                {"foo": {"0": "1", "1": "2", "2": "3", "3": "4"}},
                id="over-outer-list-limit",
            ),
            pytest.param(
                DecodeOptions(comma=True, list_limit=3, parse_lists=False),
                {"foo": {"0": [["1", "2", "3", "4"]]}},
                {"foo": {"0": {"0": "1", "1": "2", "2": "3", "3": "4"}}},
                id="parse-lists-disabled",
            ),
            pytest.param(
                DecodeOptions(comma=True, list_limit=0, parse_lists=False),
                {"foo": {"0": {"0": ["1", "2", "3", "4"]}}},
                {"foo": {"0": {"0": "1", "1": "2", "2": "3", "3": "4"}}},
                id="parse-lists-disabled-over-outer-list-limit",
            ),
        ],
    )
    def test_bracket_comma_list_query_string_vs_structured_mapping(
        self,
        options: DecodeOptions,
        expected_query: t.Mapping[str, t.Any],
        expected_mapping: t.Mapping[str, t.Any],
    ) -> None:
        assert decode("foo[]=1,2,3,4", options) == expected_query
        assert decode({"foo[]": "1,2,3,4"}, options) == expected_mapping

    def test_structured_bracket_comma_merge_enforces_strict_list_limit(self) -> None:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                {"a[]": "w,z", "a": [[], "q"]},
                DecodeOptions(comma=True, list_limit=2, raise_on_limit_exceeded=True),
            )

        assert decode(
            {"a[]": "w,z", "a": [[], "q"]},
            DecodeOptions(comma=True, list_limit=2),
        ) == {"a": {"0": "w", "1": "z", "2": [], "3": "q"}}

        assert decode(
            {"a[]": "w,z"},
            DecodeOptions(comma=True, list_limit=0, parse_lists=False),
        ) == {"a": {"0": {"0": "w", "1": "z"}}}

    def test_mapping_bracket_comma_list_over_zero_limit_raises(self) -> None:
        options = DecodeOptions(comma=True, list_limit=0, raise_on_limit_exceeded=True)

        with pytest.raises(ValueError):
            decode("foo[]=1,2,3,4", options)
        with pytest.raises(ValueError):
            decode({"foo[]": "1,2,3,4"}, options)

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "a=5&a=1,2,3,4",
                DecodeOptions(comma=True, list_limit=3),
                {"a": {"0": "5", "1": "1", "2": "2", "3": "3", "4": "4"}},
                id="scalar-then-overflow-comma-list",
            ),
            pytest.param(
                "a=5&a=1,2,3,4",
                DecodeOptions(comma=True, list_limit=1),
                {"a": {"0": "5", "1": "1", "2": "2", "3": "3", "4": "4"}},
                id="scalar-then-overflow-comma-list-over-combined-limit",
            ),
            pytest.param(
                "a=1,2,3,4&a=5,6",
                DecodeOptions(comma=True, list_limit=3),
                {"a": {"0": "1", "1": "2", "2": "3", "3": "4", "4": "5", "5": "6"}},
                id="overflow-comma-list-then-in-limit-comma-list",
            ),
            pytest.param(
                "a=1,2,3,4&a=5,6,7,8",
                DecodeOptions(comma=True, list_limit=3),
                {"a": {"0": "1", "1": "2", "2": "3", "3": "4", "4": "5", "5": "6", "6": "7", "7": "8"}},
                id="overflow-comma-list-then-overflow-comma-list",
            ),
            pytest.param(
                "a[]=1&a[]=2&a[]=3,4",
                DecodeOptions(comma=True, list_limit=1),
                {"a": {"0": "1", "1": "2", "2": ["3", "4"]}},
                id="bracket-overflow-then-comma-list",
            ),
            pytest.param(
                "a[]=1&a[]=2&a[]=3,4&a[]=5,6",
                DecodeOptions(comma=True, list_limit=1),
                {"a": {"0": "1", "1": "2", "2": ["3", "4"], "3": ["5", "6"]}},
                id="bracket-overflow-then-two-comma-groups",
            ),
        ],
    )
    def test_comma_overflow_duplicates_preserve_group_boundaries(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected


class TestCVE2024:
    def test_dos_attack(self) -> None:
        # JS test:
        # var arr = [];
        # for (var i = 0; i < 105; i++) {
        #     arr[arr.length] = 'x';
        # }
        # var attack = 'a[]=' + arr.join('&a[]=');
        # var result = qs.parse(attack, { arrayLimit: 100 });
        # t.notOk(Array.isArray(result.a))

        arr = ["x"] * 105
        # Construct query: a[]=x&a[]=x...
        attack = "a[]=" + "&a[]=".join(arr)

        # list_limit is the python equivalent of arrayLimit
        options = DecodeOptions(list_limit=100)
        result = decode(attack, options=options)

        assert isinstance(result["a"], dict), "Should be a dict when limit exceeded"
        assert isinstance(result["a"], OverflowDict)
        assert len(result["a"]) == 105
        assert result["a"]["0"] == "x"
        assert result["a"]["104"] == "x"

    def test_array_limit_checks(self) -> None:
        # JS patch tests
        # st.deepEqual(qs.parse('a[]=b', { arrayLimit: 0 }), { a: { 0: 'b' } });
        assert decode("a[]=b", DecodeOptions(list_limit=0)) == {"a": {"0": "b"}}

        # st.deepEqual(qs.parse('a[]=b&a[]=c', { arrayLimit: 0 }), { a: { 0: 'b', 1: 'c' } });
        assert decode("a[]=b&a[]=c", DecodeOptions(list_limit=0)) == {"a": {"0": "b", "1": "c"}}

        # st.deepEqual(qs.parse('a[]=b&a[]=c', { arrayLimit: 1 }), { a: { 0: 'b', 1: 'c' } });
        assert decode("a[]=b&a[]=c", DecodeOptions(list_limit=1)) == {"a": {"0": "b", "1": "c"}}

        # st.deepEqual(qs.parse('a[]=b&a[]=c&a[]=d', { arrayLimit: 2 }), { a: { 0: 'b', 1: 'c', 2: 'd' } });
        assert decode("a[]=b&a[]=c&a[]=d", DecodeOptions(list_limit=2)) == {"a": {"0": "b", "1": "c", "2": "d"}}

    def test_no_limit_does_not_overflow(self) -> None:
        # Verify that within limit it stays a list
        assert decode("a[]=b&a[]=c", DecodeOptions(list_limit=2)) == {"a": ["b", "c"]}


class TestGHSA2026CommaArrayLimit:
    def test_ghsa_w7fw_comma_poc_raises_when_limit_exceeded(self) -> None:
        # GHSA-w7fw-mjwx-w883 / CVE-2026-2391 PoC shape (comma parsing + list limit bypass attempt)
        # Upstream fixed in qs v6.14.2.
        query = "a=" + ("," * 25)  # 26 items after split

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                query,
                DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True),
            )

    def test_ghsa_w7fw_comma_at_limit_does_not_raise(self) -> None:
        # Control case for the same GHSA path: exactly at list_limit should parse successfully.
        # Matches the strict limit semantics preserved in this port.
        result = decode(
            "a=1,2,3,4,5",
            DecodeOptions(comma=True, list_limit=5, raise_on_limit_exceeded=True),
        )

        assert result == {"a": ["1", "2", "3", "4", "5"]}
