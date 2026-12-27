"""List notation, comma delimiters, sparse entries and conversion to mappings."""

import typing as t
from contextlib import nullcontext as does_not_raise
from sys import getsizeof

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.utils.decode_utils import DecodeUtils


class TestDecode:
    """Cover the supported list spellings and combinations."""

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("a[]=b&a[]=c", {"a": ["b", "c"]}),
            ("a[0]=b&a[1]=c", {"a": ["b", "c"]}),
            ("a=b,c", {"a": "b,c"}),
            ("a=b&a=c", {"a": ["b", "c"]}),
        ],
    )
    def test_comma_false(self, encoded: str, decoded: t.Mapping[str, t.Any]) -> None:
        assert decode(encoded) == decoded

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("a[]=b&a[]=c", {"a": ["b", "c"]}),
            ("a[0]=b&a[1]=c", {"a": ["b", "c"]}),
            ("a=b,c", {"a": ["b", "c"]}),
            ("a=b&a=c", {"a": ["b", "c"]}),
        ],
    )
    def test_comma_true(self, encoded: str, decoded: t.Mapping[str, t.Any]) -> None:
        assert decode(encoded, DecodeOptions(comma=True)) == decoded

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "foo[]&bar=baz",
                DecodeOptions(allow_empty_lists=True),
                {"foo": [], "bar": "baz"},
                id="allow-empty-lists",
            ),
            pytest.param(
                "foo[]&bar=baz",
                DecodeOptions(allow_empty_lists=False),
                {"foo": [""], "bar": "baz"},
                id="disallow-empty-lists",
            ),
        ],
    )
    def test_allows_empty_lists_in_obj_values(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    def test_allow_empty_lists_and_strict_null_handling(self) -> None:
        assert decode("testEmptyList[]", DecodeOptions(strict_null_handling=True, allow_empty_lists=True)) == {
            "testEmptyList": []
        }

    def test_parses_a_simple_list(self) -> None:
        assert decode("a=b&a=c") == {"a": ["b", "c"]}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[]=b", {"a": ["b"]}, id="single-element-explicit-list"),
            pytest.param("a[]=b&a[]=c", {"a": ["b", "c"]}, id="two-elements-explicit-list"),
            pytest.param("a[]=b&a[]=c&a[]=d", {"a": ["b", "c", "d"]}, id="three-elements-explicit-list"),
        ],
    )
    def test_parses_an_explicit_list(self, query: str, expected: t.Dict) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a=b&a[]=c", None, {"a": ["b", "c"]}, id="simple-mix-explicit-first"),
            pytest.param("a[]=b&a=c", None, {"a": ["b", "c"]}, id="explicit-first-mix-simple-second"),
            pytest.param("a[0]=b&a=c", None, {"a": ["b", "c"]}, id="indexed-list-first"),
            pytest.param("a=b&a[0]=c", None, {"a": ["b", "c"]}, id="simple-first-indexed-list-second"),
            pytest.param("a[1]=b&a=c", DecodeOptions(list_limit=20), {"a": ["b", "c"]}, id="indexed-list-with-limit"),
            pytest.param(
                "a[]=b&a=c",
                DecodeOptions(list_limit=0),
                {"a": {"0": "b", "1": "c"}},
                id="explicit-list-with-zero-limit",
            ),
            pytest.param("a[]=b&a=c", None, {"a": ["b", "c"]}, id="explicit-list-default"),
            pytest.param(
                "a=b&a[1]=c", DecodeOptions(list_limit=20), {"a": ["b", "c"]}, id="simple-and-indexed-with-limit"
            ),
            pytest.param(
                "a=b&a[]=c",
                DecodeOptions(list_limit=0),
                {"a": {"0": "b", "1": "c"}},
                id="simple-and-explicit-zero-limit",
            ),
            pytest.param("a=b&a[]=c", None, {"a": ["b", "c"]}, id="simple-and-explicit-default"),
        ],
    )
    def test_parses_a_mix_of_simple_and_explicit_lists(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[b][]=c&a[b][]=d", {"a": {"b": ["c", "d"]}}, id="nested-list"),
            pytest.param("a[>=]=25", {"a": {">=": "25"}}, id="special-character-key"),
        ],
    )
    def test_parses_a_nested_list(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[1]=c&a[0]=b&a[2]=d", None, {"a": ["b", "c", "d"]}, id="reordered-indices"),
            pytest.param("a[1]=c&a[0]=b", None, {"a": ["b", "c"]}, id="partial-indices"),
            pytest.param("a[1]=c", DecodeOptions(list_limit=20), {"a": ["c"]}, id="list-limit-20"),
            pytest.param("a[1]=c", DecodeOptions(list_limit=0), {"a": {"1": "c"}}, id="list-limit-0"),
            pytest.param("a[1]=c", None, {"a": ["c"]}, id="default-behavior"),
            pytest.param(
                "a[0]=b&a[2]=c",
                DecodeOptions(parse_lists=True),
                {"a": ["b", "c"]},
                id="list-starting-with-0-with-missing-index-parse-lists-true",
            ),
            pytest.param(
                "a[0]=b&a[2]=c",
                DecodeOptions(parse_lists=False),
                {"a": {"0": "b", "2": "c"}},
                id="list-starting-with-0-with-missing-index-parse-lists-false",
            ),
            pytest.param(
                "a[1]=b&a[15]=c",
                DecodeOptions(parse_lists=False),
                {"a": {"1": "b", "15": "c"}},
                id="list-starting-with-non-0-with-missing-index-parse-lists-false",
            ),
            pytest.param(
                "a[1]=b&a[15]=c",
                DecodeOptions(parse_lists=True),
                {"a": ["b", "c"]},
                id="list-starting-with-non-0-with-missing-index-parse-lists-false",
            ),
        ],
    )
    def test_allows_to_specify_list_indices(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[19]=a", DecodeOptions(list_limit=20), {"a": ["a"]}, id="below-limit"),
            pytest.param("a[20]=a", DecodeOptions(list_limit=20), {"a": {"20": "a"}}, id="at-limit"),
            pytest.param("a[21]=a", DecodeOptions(list_limit=20), {"a": {"21": "a"}}, id="above-limit"),
            pytest.param("a[19]=a", None, {"a": ["a"]}, id="default-below-limit"),
            pytest.param("a[20]=a", None, {"a": {"20": "a"}}, id="default-at-limit"),
            pytest.param("a[21]=a", None, {"a": {"21": "a"}}, id="default-above-limit"),
        ],
    )
    def test_limits_specific_list_indices_to_list_limit(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("foo[0]=bar&foo[bad]=baz", {"foo": {"0": "bar", "bad": "baz"}}, id="numeric-and-bad-key"),
            pytest.param(
                "foo[bad]=baz&foo[0]=bar", {"foo": {"bad": "baz", "0": "bar"}}, id="reordered-bad-and-numeric"
            ),
            pytest.param("foo[bad]=baz&foo[]=bar", {"foo": {"bad": "baz", "0": "bar"}}, id="bad-and-explicit-list"),
            pytest.param("foo[]=bar&foo[bad]=baz", {"foo": {"0": "bar", "bad": "baz"}}, id="explicit-list-and-bad"),
            pytest.param(
                "foo[bad]=baz&foo[]=bar&foo[]=foo",
                {"foo": {"bad": "baz", "0": "bar", "1": "foo"}},
                id="bad-and-multiple-explicit",
            ),
            pytest.param(
                "foo[0][a]=a&foo[0][b]=b&foo[1][a]=aa&foo[1][b]=bb",
                {"foo": [{"a": "a", "b": "b"}, {"a": "aa", "b": "bb"}]},
                id="nested-list-of-dicts",
            ),
        ],
    )
    def test_transforms_lists_to_dicts(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "foo[0].baz=bar&fool.bad=baz",
                DecodeOptions(allow_dots=True),
                {"foo": [{"baz": "bar"}], "fool": {"bad": "baz"}},
                id="list-dot-simple",
            ),
            pytest.param(
                "foo[0].baz=bar&fool.bad.boo=baz",
                DecodeOptions(allow_dots=True),
                {"foo": [{"baz": "bar"}], "fool": {"bad": {"boo": "baz"}}},
                id="nested-dot-dict",
            ),
            pytest.param(
                "foo[0][0].baz=bar&fool.bad=baz",
                DecodeOptions(allow_dots=True),
                {"foo": [[{"baz": "bar"}]], "fool": {"bad": "baz"}},
                id="double-index-list-dot",
            ),
            pytest.param(
                "foo[0].baz[0]=15&foo[0].bar=2",
                DecodeOptions(allow_dots=True),
                {"foo": [{"baz": ["15"], "bar": "2"}]},
                id="list-dot-indexed",
            ),
            pytest.param(
                "foo[0].baz[0]=15&foo[0].baz[1]=16&foo[0].bar=2",
                DecodeOptions(allow_dots=True),
                {"foo": [{"baz": ["15", "16"], "bar": "2"}]},
                id="list-dot-multiple-index",
            ),
            pytest.param(
                "foo.bad=baz&foo[0]=bar",
                DecodeOptions(allow_dots=True),
                {"foo": {"bad": "baz", "0": "bar"}},
                id="dot-and-index",
            ),
            pytest.param(
                "foo.bad=baz&foo[]=bar",
                DecodeOptions(allow_dots=True),
                {"foo": {"bad": "baz", "0": "bar"}},
                id="dot-and-explicit",
            ),
            pytest.param(
                "foo[]=bar&foo.bad=baz",
                DecodeOptions(allow_dots=True),
                {"foo": {"0": "bar", "bad": "baz"}},
                id="explicit-and-dot",
            ),
            pytest.param(
                "foo.bad=baz&foo[]=bar&foo[]=foo",
                DecodeOptions(allow_dots=True),
                {"foo": {"bad": "baz", "0": "bar", "1": "foo"}},
                id="dot-and-multiple-explicit",
            ),
            pytest.param(
                "foo[0].a=a&foo[0].b=b&foo[1].a=aa&foo[1].b=bb",
                DecodeOptions(allow_dots=True),
                {"foo": [{"a": "a", "b": "b"}, {"a": "aa", "b": "bb"}]},
                id="nested-list-dot",
            ),
        ],
    )
    def test_transforms_lists_to_dicts_dot_notation(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    def test_correctly_prunes_undefined_values_when_converting_a_list_to_a_dict(self) -> None:
        assert decode("a[2]=b&a[99999999]=c") == {"a": {"2": "b", "99999999": "c"}}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[][b]=c", {"a": [{"b": "c"}]}, id="explicit-list-of-dicts"),
            pytest.param("a[0][b]=c", {"a": [{"b": "c"}]}, id="indexed-list-of-dicts"),
        ],
    )
    def test_parses_lists_of_dicts(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[]=b&a[]=&a[]=c", None, {"a": ["b", "", "c"]}, id="explicit-empty-middle"),
            pytest.param(
                "a[0]=b&a[1]&a[2]=c&a[19]=",
                DecodeOptions(strict_null_handling=True, list_limit=20),
                {"a": ["b", None, "c", ""]},
                id="strict-null-and-empty-limit-20",
            ),
            pytest.param(
                "a[]=b&a[]&a[]=c&a[]=",
                DecodeOptions(strict_null_handling=True, list_limit=0),
                {"a": {"0": "b", "1": None, "2": "c", "3": ""}},
                id="strict-null-and-empty-zero-limit",
            ),
            pytest.param(
                "a[0]=b&a[1]=&a[2]=c&a[19]",
                DecodeOptions(strict_null_handling=True, list_limit=20),
                {"a": ["b", "", "c", None]},
                id="empty-and-strict-null-limit-20",
            ),
            pytest.param(
                "a[]=b&a[]=&a[]=c&a[]",
                DecodeOptions(strict_null_handling=True, list_limit=0),
                {"a": {"0": "b", "1": "", "2": "c", "3": None}},
                id="empty-and-strict-null-zero-limit",
            ),
            pytest.param("a[]=&a[]=b&a[]=c", None, {"a": ["", "b", "c"]}, id="explicit-empty-first"),
        ],
    )
    def test_allows_for_empty_strings_in_lists(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[10]=1&a[2]=2", {"a": ["2", "1"]}, id="sparse-list"),
            pytest.param("a[1][b][2][c]=1", {"a": [{"b": [{"c": "1"}]}]}, id="nested-list-of-dicts"),
            pytest.param("a[1][2][3][c]=1", {"a": [[[{"c": "1"}]]]}, id="deeper-nested-list"),
            pytest.param("a[1][2][3][c][1]=1", {"a": [[[{"c": ["1"]}]]]}, id="deepest-nested-list"),
        ],
    )
    def test_compacts_sparse_lists(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        opts = DecodeOptions(list_limit=20)
        result = decode(query, opts)
        assert result == expected

    def test_does_not_error_when_parsing_a_very_long_list(self) -> None:
        buf: str = "a[]=a"

        def _approx_size(value: str) -> int:
            try:
                return getsizeof(value)
            except TypeError:
                # PyPy does not implement getsizeof; fall back to len, which matches byte size for ASCII payloads.
                return len(value)

        while _approx_size(buf) < 128 * 1024:
            buf += "&"
            buf += buf

        with does_not_raise():
            assert decode(buf) is not None

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[0]=b", DecodeOptions(list_limit=-1), {"a": {"0": "b"}}, id="limit--1-single-index-0"),
            pytest.param("a[0]=b", DecodeOptions(list_limit=0), {"a": {"0": "b"}}, id="limit-0-single-index-0"),
            pytest.param("a[-1]=b", DecodeOptions(list_limit=-1), {"a": {"-1": "b"}}, id="limit--1-negative-index"),
            pytest.param("a[-1]=b", DecodeOptions(list_limit=0), {"a": {"-1": "b"}}, id="limit-0-negative-index"),
            pytest.param(
                "a[0]=b&a[1]=c",
                DecodeOptions(list_limit=-1),
                {"a": {"0": "b", "1": "c"}},
                id="limit--1-two-items",
            ),
            pytest.param(
                "a[0]=b&a[1]=c",
                DecodeOptions(list_limit=0),
                {"a": {"0": "b", "1": "c"}},
                id="limit-0-two-items",
            ),
        ],
    )
    def test_allows_overriding_list_limit(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "a[0]=b&a[1]=c",
                DecodeOptions(parse_lists=False),
                {"a": {"0": "b", "1": "c"}},
                id="disable-parse-lists-multi-index",
            ),
            pytest.param(
                "a[]=b",
                DecodeOptions(parse_lists=False),
                {"a": {"0": "b"}},
                id="disable-parse-lists-explicit",
            ),
        ],
    )
    def test_allows_disabling_list_parsing(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("foo=bar,tee", DecodeOptions(comma=True), {"foo": ["bar", "tee"]}, id="comma-simple"),
            pytest.param(
                "foo[bar]=coffee,tee",
                DecodeOptions(comma=True),
                {"foo": {"bar": ["coffee", "tee"]}},
                id="comma-nested",
            ),
            pytest.param("foo=", DecodeOptions(comma=True), {"foo": ""}, id="comma-empty-value"),
            pytest.param("foo", DecodeOptions(comma=True), {"foo": ""}, id="comma-no-equals"),
            pytest.param(
                "foo",
                DecodeOptions(comma=True, strict_null_handling=True),
                {"foo": None},
                id="comma-strict-null",
            ),
            pytest.param("a[0]=c", None, {"a": ["c"]}, id="default-indexed-list"),
            pytest.param("a[]=c", None, {"a": ["c"]}, id="default-explicit-list"),
            pytest.param("a[]=c", DecodeOptions(comma=True), {"a": ["c"]}, id="comma-explicit-list"),
            pytest.param("a[0]=c&a[1]=d", None, {"a": ["c", "d"]}, id="default-multi-index"),
            pytest.param("a[]=c&a[]=d", None, {"a": ["c", "d"]}, id="default-multi-explicit"),
            pytest.param("a=c,d", DecodeOptions(comma=True), {"a": ["c", "d"]}, id="comma-simple-value"),
        ],
    )
    def test_parses_string_with_comma_as_list_divider(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "input_data, options, expected",
        [
            pytest.param({"foo": "bar,tee"}, DecodeOptions(comma=False), {"foo": "bar,tee"}, id="no-comma-split"),
            pytest.param({"foo": "bar,tee"}, DecodeOptions(comma=True), {"foo": ["bar", "tee"]}, id="comma-split"),
        ],
    )
    def test_parses_values_with_comma_as_list_divider(
        self, input_data: t.Mapping[str, t.Any], options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(input_data, options) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("foo=1", {"foo": 1.0}, id="single-number"),
            pytest.param("foo=0", {"foo": 0.0}, id="zero-number"),
        ],
    )
    def test_use_number_decoder_parses_string_that_has_one_number_with_comma_option_enabled(
        self, query: str, expected: t.Mapping[str, t.Any]
    ) -> None:
        def _decoder(s: t.Optional[str], charset: t.Optional[Charset]) -> t.Any:
            if s is not None:
                try:
                    return float(s)
                except ValueError:
                    pass
            return DecodeUtils.decode(s, charset=charset)

        assert decode(query, DecodeOptions(comma=True, decoder=_decoder)) == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "foo[]=1,2,3&foo[]=4,5,6",
                DecodeOptions(comma=True),
                {"foo": [["1", "2", "3"], ["4", "5", "6"]]},
                id="two-lists-of-numbers",
            ),
            pytest.param(
                "foo[]=1,2,3&foo[]=",
                DecodeOptions(comma=True),
                {"foo": [["1", "2", "3"], ""]},
                id="empty-second-list",
            ),
            pytest.param(
                "foo[]=1,2,3&foo[]=a",
                DecodeOptions(comma=True),
                {"foo": [["1", "2", "3"], "a"]},
                id="string-second-list",
            ),
            pytest.param(
                "foo[]=1,2,3,4",
                DecodeOptions(comma=True, list_limit=3),
                {"foo": [["1", "2", "3", "4"]]},
                id="bracket-list-comma-value-can-exceed-list-limit",
            ),
            pytest.param(
                "foo[]=1,2,3,4",
                DecodeOptions(comma=True, list_limit=0),
                {"foo": {"0": ["1", "2", "3", "4"]}},
                id="bracket-list-comma-value-over-zero-limit-becomes-dict",
            ),
            pytest.param(
                "foo[]=1,2,3,4",
                DecodeOptions(comma=True, list_limit=3, parse_lists=False),
                {"foo": {"0": [["1", "2", "3", "4"]]}},
                id="bracket-list-comma-value-keeps-nesting-when-list-parsing-disabled",
            ),
            pytest.param(
                "a[b]=x,y[]=z",
                DecodeOptions(comma=True),
                {"a": {"b": ["x", "y[]=z"]}},
                id="comma-value-containing-empty-brackets-marker",
            ),
        ],
    )
    def test_parses_brackets_holds_list_of_lists_when_having_two_parts_of_strings_with_comma_as_list_divider(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    def test_does_not_force_list_when_empty_brackets_marker_is_only_in_value(self) -> None:
        assert decode("a[foo]=x[]=", DecodeOptions(comma=True)) == {"a": {"foo": "x[]="}}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("foo=a%2Cb", {"foo": "a,b"}, id="percent-encoded-comma-no-split"),
            pytest.param("foo=a%2C%20b,d", {"foo": ["a, b", "d"]}, id="percent-encoded-comma-and-list"),
            pytest.param("foo=a%2C%20b,c%2C%20d", {"foo": ["a, b", "c, d"]}, id="mixed-percent-encoded-and-list"),
        ],
    )
    def test_parses_comma_delimited_list_while_having_percent_encoded_comma_treated_as_normal_text(
        self, query: str, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, DecodeOptions(comma=True)) == expected
