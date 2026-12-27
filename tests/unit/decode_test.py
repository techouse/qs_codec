import re
import sys
import typing as t
from collections.abc import Mapping as ABCMapping
from contextlib import nullcontext as does_not_raise
from datetime import datetime
from importlib import import_module
from sys import getsizeof
from types import MappingProxyType

import pytest

from qs_codec import Charset, DecodeOptions, Duplicates, decode, load, loads
from qs_codec.decode import (
    _first_structured_split_index,
    _leading_structured_root,
    _parse_keys,
    _parse_object,
    _scan_structured_keys,
)
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.models.overflow_dict import CommaOverflowDict, ConflictDict, ConflictList, OverflowDict
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.decode_utils import DecodeUtils
from qs_codec.utils.utils import Utils


class TestDecode:
    def test_throws_an_error_if_the_input_is_not_a_string_or_a_dict(self) -> None:
        with pytest.raises(ValueError):
            decode(123)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "encoded, decoded, options",
        [
            ("0=foo", {"0": "foo"}, None),
            ("foo=c++", {"foo": "c  "}, None),
            ("a[>=]=23", {"a": {">=": "23"}}, None),
            ("a[<=>]==23", {"a": {"<=>": "=23"}}, None),
            ("a[==]=23", {"a": {"==": "23"}}, None),
            ("foo", {"foo": None}, DecodeOptions(strict_null_handling=True)),
            ("foo", {"foo": ""}, None),
            ("foo=", {"foo": ""}, None),
            ("foo=bar", {"foo": "bar"}, None),
            (" foo = bar = baz ", {" foo ": " bar = baz "}, None),
            ("foo=bar=baz", {"foo": "bar=baz"}, None),
            ("foo=bar&bar=baz", {"foo": "bar", "bar": "baz"}, None),
            ("foo2=bar2&baz2=", {"foo2": "bar2", "baz2": ""}, None),
            ("foo=bar&baz", {"foo": "bar", "baz": None}, DecodeOptions(strict_null_handling=True)),
            (
                "cht=p3&chd=t:60,40&chs=250x100&chl=Hello|World",
                {"cht": "p3", "chd": "t:60,40", "chs": "250x100", "chl": "Hello|World"},
                None,
            ),
        ],
    )
    def test_decodes_a_simple_string(
        self, encoded: str, decoded: t.Mapping[str, t.Any], options: t.Optional[DecodeOptions]
    ) -> None:
        if options is not None:
            assert decode(encoded, options=options) == decoded
        else:
            assert decode(encoded) == decoded

    @pytest.mark.parametrize(
        "encoded, decoded, options",
        [
            ("0=foo", {"0": "foo"}, None),
            ("foo=c++", {"foo": "c  "}, None),
            ("a[>=]=23", {"a": {">=": "23"}}, None),
            ("a[<=>]==23", {"a": {"<=>": "=23"}}, None),
            ("a[==]=23", {"a": {"==": "23"}}, None),
            ("foo", {"foo": None}, DecodeOptions(strict_null_handling=True)),
            ("foo", {"foo": ""}, None),
            ("foo=", {"foo": ""}, None),
            ("foo=bar", {"foo": "bar"}, None),
            (" foo = bar = baz ", {" foo ": " bar = baz "}, None),
            ("foo=bar=baz", {"foo": "bar=baz"}, None),
            ("foo=bar&bar=baz", {"foo": "bar", "bar": "baz"}, None),
            ("foo2=bar2&baz2=", {"foo2": "bar2", "baz2": ""}, None),
            ("foo=bar&baz", {"foo": "bar", "baz": None}, DecodeOptions(strict_null_handling=True)),
            (
                "cht=p3&chd=t:60,40&chs=250x100&chl=Hello|World",
                {"cht": "p3", "chd": "t:60,40", "chs": "250x100", "chl": "Hello|World"},
                None,
            ),
        ],
    )
    def test_load_alias(self, encoded: str, decoded: t.Mapping[str, t.Any], options: t.Optional[DecodeOptions]) -> None:
        if options is not None:
            assert load(encoded, options=options) == decoded
        else:
            assert load(encoded) == decoded

    @pytest.mark.parametrize(
        "encoded, decoded, options",
        [
            ("0=foo", {"0": "foo"}, None),
            ("foo=c++", {"foo": "c  "}, None),
            ("a[>=]=23", {"a": {">=": "23"}}, None),
            ("a[<=>]==23", {"a": {"<=>": "=23"}}, None),
            ("a[==]=23", {"a": {"==": "23"}}, None),
            ("foo", {"foo": None}, DecodeOptions(strict_null_handling=True)),
            ("foo", {"foo": ""}, None),
            ("foo=", {"foo": ""}, None),
            ("foo=bar", {"foo": "bar"}, None),
            (" foo = bar = baz ", {" foo ": " bar = baz "}, None),
            ("foo=bar=baz", {"foo": "bar=baz"}, None),
            ("foo=bar&bar=baz", {"foo": "bar", "bar": "baz"}, None),
            ("foo2=bar2&baz2=", {"foo2": "bar2", "baz2": ""}, None),
            ("foo=bar&baz", {"foo": "bar", "baz": None}, DecodeOptions(strict_null_handling=True)),
            (
                "cht=p3&chd=t:60,40&chs=250x100&chl=Hello|World",
                {"cht": "p3", "chd": "t:60,40", "chs": "250x100", "chl": "Hello|World"},
                None,
            ),
        ],
    )
    def test_loads_alias(
        self, encoded: str, decoded: t.Mapping[str, t.Any], options: t.Optional[DecodeOptions]
    ) -> None:
        if options is not None:
            assert loads(encoded, options=options) == decoded
        else:
            assert loads(encoded) == decoded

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

    def test_allows_enabling_dot_notation(self) -> None:
        assert decode("a.b=c") == {"a.b": "c"}
        assert decode("a.b=c", DecodeOptions(allow_dots=True)) == {"a": {"b": "c"}}

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=False, decode_dot_in_keys=False),
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="no-dots, no-decode-dot",
            ),
            pytest.param(
                "name.obj.first=John&name.obj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {"name": {"obj": {"first": "John", "last": "Doe"}}},
                id="allow-dots, no-decode-dot",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {"name%2Eobj": {"first": "John", "last": "Doe"}},
                id="allow-dots, no-decode-dot, percent-encoded-dot",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=True),
                {"name.obj": {"first": "John", "last": "Doe"}},
                id="allow-dots, decode-dot, percent-encoded-dot",
            ),
            pytest.param(
                "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&" "name%252Eobj%252Esubobject.last=Doe",
                DecodeOptions(allow_dots=False, decode_dot_in_keys=False),
                {
                    "name%2Eobj%2Esubobject.first%2Egodly%2Ename": "John",
                    "name%2Eobj%2Esubobject.last": "Doe",
                },
                id="no-dots, no-decode-dot, multi-level-percent-encoded",
            ),
            pytest.param(
                "name.obj.subobject.first.godly.name=John&name.obj.subobject.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {
                    "name": {
                        "obj": {
                            "subobject": {
                                "first": {"godly": {"name": "John"}},
                                "last": "Doe",
                            }
                        }
                    }
                },
                id="allow-dots, no-decode-dot, multi-level-dots",
            ),
            pytest.param(
                "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&" "name%252Eobj%252Esubobject.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=True),
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                id="allow-dots, decode-dot, multi-level-percent-encoded",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                None,
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="default-options",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(decode_dot_in_keys=False),
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="decode_dot_in_keys=False",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(decode_dot_in_keys=True),
                {"name.obj": {"first": "John", "last": "Doe"}},
                id="decode_dot_in_keys=True",
            ),
        ],
    )
    def test_decode_dot_keys_correctly(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result: t.Dict = decode(query) if options is None else decode(query, options)
        assert result == expected

    def test_should_decode_dot_in_key_of_dict_and_allow_enabling_dot_notation_when_decode_dot_in_keys_is_set_to_true_and_allow_dots_is_undefined(
        self,
    ) -> None:
        assert decode(
            "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&name%252Eobj%252Esubobject.last=Doe",
            DecodeOptions(decode_dot_in_keys=True),
        ) == {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}}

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

    def test_parses_a_single_nested_string(self) -> None:
        assert decode("a[b]=c") == {"a": {"b": "c"}}

    def test_parses_a_double_nested_string(self) -> None:
        assert decode("a[b][c]=d") == {"a": {"b": {"c": "d"}}}

    def test_defaults_to_a_depth_of_5(self) -> None:
        assert decode("a[b][c][d][e][f][g][h]=i") == {"a": {"b": {"c": {"d": {"e": {"f": {"[g][h]": "i"}}}}}}}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[b][c]=d", {"a": {"b": {"[c]": "d"}}}, id="single-level"),
            pytest.param("a[b][c][d]=e", {"a": {"b": {"[c][d]": "e"}}}, id="multi-level"),
        ],
    )
    def test_only_parses_one_level_when_depth_is_1(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, DecodeOptions(depth=1)) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[0]=b&a[1]=c", {"a[0]": "b", "a[1]": "c"}, id="simple"),
            pytest.param(
                "a[0][0]=b&a[0][1]=c&a[1]=d&e=2",
                {
                    "a[0][0]": "b",
                    "a[0][1]": "c",
                    "a[1]": "d",
                    "e": "2",
                },
                id="nested-and-mixed",
            ),
        ],
    )
    def test_uses_original_key_when_depth_is_0(self, query: str, expected: t.Dict) -> None:
        assert decode(query, DecodeOptions(depth=0)) == expected

    def test_depth_0_normalizes_dots_before_preserving_original_key(self) -> None:
        assert decode("a.b=c", DecodeOptions(depth=0, allow_dots=True)) == {"a[b]": "c"}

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

    def test_supports_keys_that_begin_with_a_number(self) -> None:
        assert decode("a[12b]=c") == {"a": {"12b": "c"}}

    def test_supports_encoded_equals_signs(self) -> None:
        assert decode("he%3Dllo=th%3Dere") == {"he=llo": "th=ere"}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[b%20c]=d", {"a": {"b c": "d"}}, id="decode-key-with-encoded-space"),
            pytest.param("a[b]=c%20d", {"a": {"b": "c d"}}, id="decode-value-with-encoded-space"),
        ],
    )
    def test_is_ok_with_url_encoded_strings(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param('pets=["tobi"]', {"pets": '["tobi"]'}, id="pets-with-brackets"),
            pytest.param('operators=[">=", "<="]', {"operators": '[">=", "<="]'}, id="operators-with-brackets"),
        ],
    )
    def test_allows_brackets_in_the_value(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("", {}, id="empty-string"),
            pytest.param(None, {}, id="none-input"),
        ],
    )
    def test_allows_empty_values(self, query: t.Optional[str], expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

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
        "query, options, expected",
        [
            pytest.param("{%:%}", DecodeOptions(strict_null_handling=True), {"{%:%}": None}, id="strict-null-handling"),
            pytest.param("{%:%}=", None, {"{%:%}": ""}, id="empty-value"),
            pytest.param("foo=%:%}", None, {"foo": "%:%}"}, id="malformed-value"),
        ],
    )
    def test_supports_malformed_uri_characters(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    def test_does_not_produce_empty_keys(self) -> None:
        assert decode("_r=1&") == {"_r": "1"}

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

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[b]=c", {"a": {"b": "c"}}, id="single-semi-parsed"),
            pytest.param("a[b]=c&a[d]=e", {"a": {"b": "c", "d": "e"}}, id="multiple-semi-parsed"),
        ],
    )
    def test_parses_semi_parsed_strings(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    def test_parses_buffers_correctly(self) -> None:
        b: bytes = b"test"
        assert decode({"a": b}) == {"a": b}

    def test_parses_jquery_param_strings(self) -> None:
        assert decode(
            # readable: str = 'filter[0][]=int1&filter[0][]==&filter[0][]=77&filter[]=and&filter[2][]=int2&filter[2][]==&filter[2][]=8'
            "filter%5B0%5D%5B%5D=int1&filter%5B0%5D%5B%5D=%3D&filter%5B0%5D%5B%5D=77&filter%5B%5D=and&filter%5B2%5D%5B%5D=int2&filter%5B2%5D%5B%5D=%3D&filter%5B2%5D%5B%5D=8"
        ) == {"filter": [["int1", "=", "77"], "and", ["int2", "=", "8"]]}

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("[]=&a=b", None, {"0": "", "a": "b"}, id="no-parent-default"),
            pytest.param(
                "[]&a=b",
                DecodeOptions(strict_null_handling=True),
                {"0": None, "a": "b"},
                id="no-parent-strict-null",
            ),
            pytest.param("[foo]=bar", None, {"foo": "bar"}, id="bracketed-key"),
        ],
    )
    def test_continues_parsing_when_no_parent_is_found(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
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
            pytest.param("a=b;c=d", DecodeOptions(delimiter=";"), {"a": "b", "c": "d"}, id="string-delimiter"),
            pytest.param(
                "a=b; c=d",
                DecodeOptions(delimiter=re.compile(r"[;,] *")),
                {"a": "b", "c": "d"},
                id="regexp-delimiter",
            ),
        ],
    )
    def test_parses_string_with_alternative_delimiters(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    def test_allows_overriding_parameter_limit(self) -> None:
        assert decode("a=b&c=d", DecodeOptions(parameter_limit=1)) == {"a": "b"}

    def test_allows_setting_the_parameter_limit_to_infinity(self) -> None:
        assert decode("a=b&c=d", DecodeOptions(parameter_limit=float("inf"))) == {"a": "b", "c": "d"}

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
            pytest.param(
                "?foo=bar",
                DecodeOptions(ignore_query_prefix=True),
                {"foo": "bar"},
                id="ignore-prefix-with-question",
            ),
            pytest.param(
                "foo=bar",
                DecodeOptions(ignore_query_prefix=True),
                {"foo": "bar"},
                id="ignore-prefix-without-question",
            ),
            pytest.param("?foo=bar", DecodeOptions(ignore_query_prefix=False), {"?foo": "bar"}, id="keep-prefix"),
            pytest.param(
                "a=1?2",
                DecodeOptions(ignore_query_prefix=True),
                {"a": "1?2"},
                id="ignore-prefix-keeps-question-in-value",
            ),
            pytest.param(
                "a?b=1",
                DecodeOptions(ignore_query_prefix=True),
                {"a?b": "1"},
                id="ignore-prefix-keeps-question-in-key",
            ),
            pytest.param(
                "?a=1?2",
                DecodeOptions(ignore_query_prefix=True),
                {"a": "1?2"},
                id="ignore-prefix-strips-only-leading-question",
            ),
            pytest.param(
                "??a=1",
                DecodeOptions(ignore_query_prefix=True),
                {"?a": "1"},
                id="ignore-prefix-strips-only-first-leading-question",
            ),
            pytest.param(
                "?",
                DecodeOptions(ignore_query_prefix=True),
                {},
                id="ignore-prefix-lone-question",
            ),
        ],
    )
    def test_allows_for_query_string_prefix(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected

    def test_parses_a_dict(self) -> None:
        assert decode({"user[name]": {"pop[bob]": 3}, "user[email]": None}) == {
            "user": {"name": {"pop[bob]": 3}, "email": None}
        }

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

    def test_parses_a_dict_in_dot_notation(self) -> None:
        assert decode({"user.name": {"pop[bob]": 3}, "user.email.": None}, DecodeOptions(allow_dots=True)) == {
            "user": {"name": {"pop[bob]": 3}, "email": None}
        }

    def test_parses_a_dict_and_not_child_values(self) -> None:
        assert decode(
            {"user[name]": {"pop[bob]": {"test": 3}}, "user[email]": None}, DecodeOptions(allow_dots=True)
        ) == {"user": {"name": {"pop[bob]": {"test": 3}}, "email": None}}

    def test_does_not_crash_when_parsing_circular_references(self) -> None:
        a: t.Dict[str, t.Any] = {}
        a["b"] = a

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode({"foo[bar]": "baz", "foo[baz]": a})

        assert parsed is not None
        assert "foo" in parsed
        assert "bar" in parsed["foo"]
        assert "baz" in parsed["foo"]
        assert parsed["foo"]["bar"] == "baz"
        assert parsed["foo"]["baz"] is not a
        assert parsed["foo"]["baz"]["b"] is parsed["foo"]["baz"]
        assert a["b"] is a

    def test_does_not_crash_when_parsing_deep_dicts(self) -> None:
        depth: int = 5000

        string: str = "foo"
        for _ in range(depth):
            string += "[p]"
        string += "=bar"

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode(string, DecodeOptions(depth=depth))

        assert parsed is not None
        assert "foo" in parsed

        actual_depth: int = 0
        ref: t.Any = parsed["foo"]
        while ref is not None and isinstance(ref, dict) and "p" in ref:
            ref = ref["p"]
            actual_depth += 1

        assert actual_depth == depth

    def test_does_not_crash_when_merging_very_deep_keys(self) -> None:
        # Single high-depth canary for the deep conflicting merge path.
        depth = 12_000
        if sys.implementation.name == "pypy" and sys.version_info[:2] == (3, 8):
            # Older PyPy 3.8 CI runners are much slower on this stress case.
            depth = min(depth, 4_000)

        path = "a" + ("[p]" * depth)
        query = f"{path}[left]=1&{path}[right]=2"

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode(query, DecodeOptions(depth=depth + 2, parameter_limit=10_000_000))

        assert parsed is not None
        assert "a" in parsed

        current = parsed["a"]
        for _ in range(depth):
            assert isinstance(current, dict)
            current = current["p"]

        assert isinstance(current, dict)
        assert current["left"] == "1"
        assert current["right"] == "2"

    def test_parses_null_dicts_correctly(self) -> None:
        a: t.Dict[str, t.Any] = {"b": "c"}
        assert decode(a) == {"b": "c"}
        assert decode({"a": a}) == {"a": a}

    def test_parses_dates_correctly(self) -> None:
        now: datetime = datetime.now()
        assert decode({"a": now}) == {"a": now}

    def test_parses_regular_expressions_correctly(self) -> None:
        reg_exp: re.Pattern = re.compile(r"^test$")
        assert decode({"a": reg_exp}) == {"a": reg_exp}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("]=toString", {"]": "toString"}, id="single-bracket"),
            pytest.param("]]=toString", {"]]": "toString"}, id="double-bracket"),
            pytest.param("]hello]=toString", {"]hello]": "toString"}, id="bracketed-word"),
        ],
    )
    def test_params_starting_with_a_closing_bracket(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("[=toString", {"[": "toString"}, id="single-leading-bracket"),
            pytest.param("[[=toString", {"[[": "toString"}, id="double-leading-bracket"),
            pytest.param("[hello[=toString", {"[hello[": "toString"}, id="bracketed-word-leading"),
        ],
    )
    def test_params_starting_with_a_starting_bracket(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query) == expected

    def test_add_keys_to_dicts(self) -> None:
        assert decode("a[b]=c") == {"a": {"b": "c"}}

    def test_can_return_null_dicts(self) -> None:
        expected: t.Dict[str, t.Any] = dict()
        expected["a"] = {}
        expected["a"]["b"] = "c"
        expected["a"]["hasOwnProperty"] = "d"
        assert decode("a[b]=c&a[hasOwnProperty]=d") == expected

        assert decode(None) == {}

        expected_list: t.Dict[str, t.Any] = dict()
        expected_list["a"] = {}
        expected_list["a"]["0"] = "b"
        expected_list["a"]["c"] = "d"
        assert decode("a[]=b&a[c]=d") == expected_list

    def test_can_parse_with_custom_encoding(self) -> None:
        def _decode(s: t.Optional[str], charset: t.Optional[Charset]) -> t.Any:
            if s is None:
                return None

            reg: re.Pattern = re.compile(r"%([0-9A-F]{2})", re.IGNORECASE)
            result: t.List[int] = []
            parts: t.Optional[re.Match]
            while (parts := reg.search(s)) is not None:
                result.append(int(parts.group(1), 16))
                s = s[parts.end() :]
            return bytes(result).decode("shift-jis")

        assert decode("%8c%a7=%91%e5%8d%e3%95%7b", DecodeOptions(decoder=_decode)) == {"県": "大阪府"}

    def test_parses_a_latin_1_string_if_asked_to(self) -> None:
        assert decode("%A2=%BD", DecodeOptions(charset=Charset.LATIN1)) == {"¢": "½"}

    @pytest.mark.parametrize(
        "encoded, decoded",
        [
            ("&", {}),
            ("&&", {}),
            ("&=", {}),
            ("&=&", {}),
            ("&=&=", {}),
            ("&=&=&", {}),
            ("=", {}),
            ("=&", {}),
            ("=&&&", {}),
            ("=&=&=&", {}),
            ("=&a[]=b&a[1]=c", {"a": ["b", "c"]}),
            ("=a", {}),
            ("a==a", {"a": "=a"}),
            ("=&a[]=b", {"a": ["b"]}),
            ("=&a[]=b&a[]=c&a[2]=d", {"a": ["b", "c", "d"]}),
            ("=a&=b", {}),
            ("=a&foo=b", {"foo": "b"}),
            ("a[]=b&a=c&=", {"a": ["b", "c"]}),
            ("a[]=b&a=c&=", {"a": ["b", "c"]}),
            ("a[0]=b&a=c&=", {"a": ["b", "c"]}),
            ("a=b&a[]=c&=", {"a": ["b", "c"]}),
            ("a=b&a[0]=c&=", {"a": ["b", "c"]}),
            ("[]=a&[]=b& []=1", {"0": "a", "1": "b", " ": ["1"]}),
            ("[0]=a&[1]=b&a[0]=1&a[1]=2", {"0": "a", "1": "b", "a": ["1", "2"]}),
            ("[deep]=a&[deep]=2", {"deep": ["a", "2"]}),
            ("%5B0%5D=a&%5B1%5D=b", {"0": "a", "1": "b"}),
        ],
    )
    def test_parses_empty_keys(self, encoded: str, decoded: t.Mapping[str, t.Any]) -> None:
        assert decode(encoded) == decoded


class TestUnbalancedBracketKeys:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[bc=v", DecodeOptions(), {"a": {"[bc": "v"}}, id="unclosed-group"),
            pytest.param("a[=v", DecodeOptions(), {"a": {"[": "v"}}, id="bare-unclosed-bracket"),
            pytest.param("a[b][c=v", DecodeOptions(), {"a": {"b": {"[c": "v"}}}, id="after-valid-group"),
            pytest.param("a[b]c[d=v", DecodeOptions(), {"a": {"b": {"[d": "v"}}}, id="after-text"),
            pytest.param(
                "filters[customtags:Env: Prod=v",
                DecodeOptions(),
                {"filters": {"[customtags:Env: Prod": "v"}},
                id="issue-558",
            ),
            pytest.param("][a=v", DecodeOptions(), {"]": {"[a": "v"}}, id="stray-close-prefix"),
            pytest.param("a][b=v", DecodeOptions(), {"a]": {"[b": "v"}}, id="stray-close-parent"),
            pytest.param("a[b[c=v", DecodeOptions(), {"a": {"[b[c": "v"}}, id="inner-open-bracket"),
            pytest.param("a[b[c]=v", DecodeOptions(), {"a": {"[b[c]": "v"}}, id="inner-balanced-bracket"),
            pytest.param("a[b][c[d=v", DecodeOptions(), {"a": {"b": {"[c[d": "v"}}}, id="inner-open-after-valid"),
            pytest.param("[abc=v", DecodeOptions(), {"[abc": "v"}, id="bracket-prefixed"),
            pytest.param("[[]b=v", DecodeOptions(), {"[[]b": "v"}, id="nested-bracket-prefixed"),
            pytest.param(
                "a[b]c[d]e[f=v",
                DecodeOptions(depth=5),
                {"a": {"b": {"d": {"[f": "v"}}}},
                id="depth-five",
            ),
            pytest.param(
                "a[b]c[d]e[f=v",
                DecodeOptions(depth=1),
                {"a": {"b": {"[d]e[f": "v"}}},
                id="depth-one",
            ),
            pytest.param("a[bc=v", DecodeOptions(depth=0), {"a[bc": "v"}, id="depth-zero"),
            pytest.param("a.b[c=v", DecodeOptions(allow_dots=True), {"a": {"b": {"[c": "v"}}}, id="allow-dots"),
            pytest.param("a]b=v", DecodeOptions(), {"a]b": "v"}, id="stray-close-literal"),
            pytest.param("a[b]extra=v", DecodeOptions(), {"a": {"b": "v"}}, id="trailing-text"),
        ],
    )
    def test_decodes_unbalanced_brackets_leniently(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected


class TestCharset:
    url_encoded_checkmark_in_utf_8: str = "%E2%9C%93"
    url_encoded_oslash_in_utf_8: str = "%C3%B8"
    url_encoded_num_checkmark: str = "%26%2310003%3B"
    url_encoded_num_smiley: str = "%26%239786%3B"

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                f"utf8={url_encoded_checkmark_in_utf_8}&"
                f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.LATIN1),
                {"ø": "ø"},
                id="sentinel-overrides-latin1-default",
            ),
            pytest.param(
                f"utf8={url_encoded_num_checkmark}&" f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"Ã¸": "Ã¸"},
                id="sentinel-overrides-utf8-default",
            ),
            pytest.param(
                f"a={url_encoded_oslash_in_utf_8}&utf8={url_encoded_num_checkmark}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"a": "Ã¸"},
                id="sentinel-after-params",
            ),
            pytest.param(
                f"utf8=foo&{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"ø": "ø"},
                id="sentinel-unknown-value-ignored",
            ),
            pytest.param(
                f"utf8={url_encoded_checkmark_in_utf_8}&"
                f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True),
                {"ø": "ø"},
                id="no-default-switch-to-utf8",
            ),
            pytest.param(
                f"utf8={url_encoded_num_checkmark}&" f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True),
                {"Ã¸": "Ã¸"},
                id="no-default-switch-to-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True),
                {"foo": "☺"},
                id="interpret-numeric-entities-latin1",
            ),
            pytest.param(
                f"foo=&bar={url_encoded_num_smiley}",
                DecodeOptions(
                    charset=Charset.LATIN1,
                    decoder=lambda s, charset: (
                        DecodeUtils.decode(s, charset=charset) if s not in (None, "") else None
                    ),
                    interpret_numeric_entities=True,
                ),
                {"foo": None, "bar": "☺"},
                id="custom-decoder-null-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=False),
                {"foo": "&#9786;"},
                id="no-interpret-numeric-entities-latin1",
            ),
            pytest.param(
                f"b&a[]=1,{url_encoded_num_smiley}",
                DecodeOptions(comma=True, charset=Charset.LATIN1, interpret_numeric_entities=True),
                {"b": "", "a": [["1", "☺"]]},
                id="comma-interpret-numeric-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.UTF8, interpret_numeric_entities=True),
                {"foo": "&#9786;"},
                id="no-interpret-numeric-entities-utf8",
            ),
            pytest.param(
                "%u263A=%u263A",
                DecodeOptions(charset=Charset.UTF8),
                {"%u263A": "%u263A"},
                id="no-uXXXX-utf8",
            ),
        ],
    )
    def test_charset(self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, options) == expected


class TestDuplicatesOption:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("foo=bar&foo=baz", None, {"foo": ["bar", "baz"]}, id="default-combine"),
            pytest.param(
                "foo=bar&foo=baz",
                DecodeOptions(duplicates=Duplicates.COMBINE),
                {"foo": ["bar", "baz"]},
                id="combine",
            ),
            pytest.param("foo=bar&foo=baz", DecodeOptions(duplicates=Duplicates.FIRST), {"foo": "bar"}, id="first"),
            pytest.param("foo=bar&foo=baz", DecodeOptions(duplicates=Duplicates.LAST), {"foo": "baz"}, id="last"),
        ],
    )
    def test_duplicates_option(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"b": ["1", "2"]},
                id="last-bracket-array-combines",
            ),
            pytest.param(
                "b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"b": ["1", "2"]},
                id="first-bracket-array-combines",
            ),
            pytest.param(
                "a=1&a=2&b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"a": "2", "b": ["1", "2"]},
                id="last-preserves-flat-policy",
            ),
            pytest.param(
                "a=1&a=2&b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"a": "1", "b": ["1", "2"]},
                id="first-preserves-flat-policy",
            ),
            pytest.param(
                "b%5B%5D=1&b%5B%5D=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"b": ["1", "2"]},
                id="encoded-bracket-array-combines",
            ),
        ],
    )
    def test_bracket_notation_always_combines_regardless_of_duplicates(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected


class TestStrictMergeOption:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[b]=c&a=d", DecodeOptions(), {"a": [{"b": "c"}, "d"]}, id="object-then-scalar"),
            pytest.param("a=d&a[b]=c", DecodeOptions(), {"a": ["d", {"b": "c"}]}, id="scalar-then-object"),
            pytest.param(
                "a[b]=c&a=d",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c", "d": True}},
                id="legacy-object-then-scalar",
            ),
            pytest.param(
                "a[b]=c&a=",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c"}},
                id="legacy-ignores-empty-assigned-scalar",
            ),
            pytest.param(
                "a[b]=c&a",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c"}},
                id="legacy-ignores-empty-missing-value-scalar",
            ),
            pytest.param(
                "a[b]=c&a=",
                DecodeOptions(),
                {"a": [{"b": "c"}, ""]},
                id="default-keeps-empty-assigned-scalar",
            ),
            pytest.param(
                "a[b]=c&a",
                DecodeOptions(strict_null_handling=True),
                {"a": [{"b": "c"}, None]},
                id="default-keeps-strict-null-scalar",
            ),
        ],
    )
    def test_strict_merge(self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, options) == expected


class TestStrictDepthOption:
    @pytest.mark.parametrize(
        "query, options, expected, raises_error",
        [
            pytest.param(
                "a[b][c][d][e][f][g][h][i]=j",
                DecodeOptions(depth=1, strict_depth=True),
                None,
                True,
                id="strict-depth-exceeds-objects",
            ),
            pytest.param(
                "a[0][1][2][3][4]=b",
                DecodeOptions(depth=3, strict_depth=True),
                None,
                True,
                id="strict-depth-exceeds-lists",
            ),
            pytest.param(
                "a[b][c][0][d][e]=f", DecodeOptions(depth=3, strict_depth=True), None, True, id="strict-depth-mixed"
            ),
            pytest.param(
                "a[b][c][d][e]=true&a[b][c][d][f]=42",
                DecodeOptions(depth=3, strict_depth=True),
                None,
                True,
                id="strict-depth-different-values",
            ),
            pytest.param(
                "a[b][c][d][e]=true&a[b][c][d][f]=42",
                DecodeOptions(depth=0, strict_depth=True),
                None,
                False,
                id="depth-0-no-error",
            ),
            pytest.param(
                "a[b]=c", DecodeOptions(depth=1, strict_depth=True), {"a": {"b": "c"}}, False, id="within-strict-depth"
            ),
            pytest.param(
                "a[b][c][d][e][f][g][h][i]=j",
                DecodeOptions(depth=1, strict_depth=False),
                {"a": {"b": {"[c][d][e][f][g][h][i]": "j"}}},
                False,
                id="no-strict-depth-objects",
            ),
            pytest.param(
                "a[b]=c",
                DecodeOptions(depth=1, strict_depth=False),
                {"a": {"b": "c"}},
                False,
                id="no-strict-depth-within",
            ),
            pytest.param(
                "a[b][c]=d",
                DecodeOptions(depth=2, strict_depth=True),
                {"a": {"b": {"c": "d"}}},
                False,
                id="exact-strict-depth",
            ),
        ],
    )
    def test_strict_depth_option(
        self, query: str, options: DecodeOptions, expected: t.Optional[t.Mapping[str, t.Any]], raises_error: bool
    ) -> None:
        if raises_error:
            with pytest.raises(IndexError):
                decode(query, options)
        else:
            result = decode(query, options)
            if expected is not None:
                assert result == expected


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


# --- Additional tests for decoder kind and parser state isolation ---


class TestKeyAwareDecoderBehavior:
    def test_decoder_receives_kind_for_keys_and_values(self) -> None:
        calls: t.List[DecodeKind] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append(kind)
            return DecodeUtils.decode(s, charset=charset, kind=kind)

        assert decode("a=b&c=d", DecodeOptions(decoder=_decoder)) == {"a": "b", "c": "d"}
        # Expect KEY, VALUE for each pair (order within a pair is key then value)
        assert calls[0] is DecodeKind.KEY and calls[1] is DecodeKind.VALUE
        assert calls[2] is DecodeKind.KEY and calls[3] is DecodeKind.VALUE

    def test_preserves_percent_encoded_dot_in_keys_utf8(self) -> None:
        # %252E → protected %2E in key; with allow_dots but decode_dot_in_keys=False, do not split
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%252Eb=1", opts) == {"a%2Eb": "1"}

    def test_decodes_percent_encoded_dot_in_keys_when_enabled_utf8(self) -> None:
        # When decode_dot_in_keys=True, the %2E becomes a literal dot in the *segment*; no extra split is introduced
        # unless there are other literal dots present.
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%252Eb=1", opts) == {"a.b": "1"}

    def test_preserves_percent_encoded_dot_in_keys_latin1(self) -> None:
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=False, charset=Charset.LATIN1)
        assert decode("a%252Eb=1", opts) == {"a%2Eb": "1"}

    def test_decodes_percent_encoded_dot_in_keys_when_enabled_latin1(self) -> None:
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, charset=Charset.LATIN1)
        assert decode("a%252Eb=1", opts) == {"a.b": "1"}

    def test_decoder_adapter_supports_keyword_only_kind(self) -> None:
        calls: t.List[str] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append("KEY" if kind is DecodeKind.KEY else "VALUE")
            return DecodeUtils.decode(s, charset=charset, kind=kind)

        assert decode("x=y", DecodeOptions(decoder=_decoder)) == {"x": "y"}
        # Ensure both KEY and VALUE were observed
        assert calls == ["KEY", "VALUE"]

    def test_decoder_adapter_falls_back_to_single_arg(self) -> None:
        # A legacy decoder that only accepts the string and uppercases it.
        def _decoder(s: t.Optional[str]) -> t.Any:
            return None if s is None else s.upper()

        # Applies to keys and values
        assert decode("a=b", DecodeOptions(decoder=_decoder)) == {"A": "B"}

    def test_decoder_adapter_two_arg_signature(self) -> None:
        # A legacy decoder that accepts (s, charset) and delegates to default
        def _decoder(s: t.Optional[str], charset: t.Optional[Charset]) -> t.Any:
            return DecodeUtils.decode(s, charset=charset)

        assert decode("he%3Dllo=th%3Dere", DecodeOptions(decoder=_decoder)) == {"he=llo": "th=ere"}


class TestParserStateIsolation:
    def test_parse_lists_toggle_does_not_leak_across_calls(self) -> None:
        # Build a query with many top-level params to trigger the internal optimization
        big_query = "&".join(f"k{i}=v{i}" for i in range(25))
        opts = DecodeOptions(list_limit=20)

        # First call may temporarily disable parse_lists internally
        res1 = decode(big_query, opts)
        assert isinstance(res1, dict) and len(res1) == 25
        # The option should be restored on the options object
        assert opts.parse_lists is True

        # Second call should still parse lists as lists
        res2 = decode("a[]=1&a[]=2", opts)
        assert res2 == {"a": ["1", "2"]}


class TestDecodeFastPathParity:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a=1&b=2", None, {"a": "1", "b": "2"}, id="flat-default"),
            pytest.param(
                "foo=bar&foo=baz",
                DecodeOptions(duplicates=Duplicates.COMBINE),
                {"foo": ["bar", "baz"]},
                id="flat-duplicates-combine",
            ),
            pytest.param(
                "foo=bar&foo=baz",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"foo": "bar"},
                id="flat-duplicates-first",
            ),
            pytest.param(
                "foo=bar&foo=baz",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"foo": "baz"},
                id="flat-duplicates-last",
            ),
            pytest.param(
                "a&b=",
                DecodeOptions(strict_null_handling=True),
                {"a": None, "b": ""},
                id="flat-strict-null-handling",
            ),
            pytest.param(
                "a=%F8",
                DecodeOptions(charset_sentinel=True, charset=Charset.LATIN1),
                {"a": "ø"},
                id="flat-charset-sentinel-absent",
            ),
            pytest.param(
                "utf8=%E2%9C%93&a=%C3%B8",
                DecodeOptions(charset_sentinel=True, charset=Charset.LATIN1),
                {"a": "ø"},
                id="flat-charset-sentinel-present",
            ),
            pytest.param(
                "002=1&2=2",
                None,
                {"002": "1", "2": "2"},
                id="flat-leading-zero-key-remains-distinct",
            ),
        ],
    )
    def test_flat_decode_parity(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        if options is not None:
            assert decode(query, options) == expected
        else:
            assert decode(query) == expected

    def test_kind_aware_decoder_still_receives_key_value_for_flat_query(self) -> None:
        calls: t.List[DecodeKind] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append(kind)
            return DecodeUtils.decode(s, charset=charset, kind=kind)

        assert decode("k1=v1&k2=v2", DecodeOptions(decoder=_decoder)) == {"k1": "v1", "k2": "v2"}
        assert calls == [DecodeKind.KEY, DecodeKind.VALUE, DecodeKind.KEY, DecodeKind.VALUE]

    def test_legacy_decoder_still_works_for_flat_query(self) -> None:
        calls: t.List[t.Tuple[t.Optional[str], t.Optional[Charset]]] = []

        def _legacy(token: t.Optional[str], charset: t.Optional[Charset]) -> t.Optional[str]:
            calls.append((token, charset))
            return DecodeUtils.decode(token, charset=charset)

        assert decode("a=b&c=d", DecodeOptions(decoder=None, legacy_decoder=_legacy)) == {"a": "b", "c": "d"}
        # KEY and VALUE for each pair still route through the legacy adapter.
        assert [token for token, _ in calls] == ["a", "b", "c", "d"]

    @pytest.mark.parametrize(
        "duplicates, expected",
        [
            pytest.param(Duplicates.COMBINE, {"2": ["1", "3"], "002": "2"}, id="combine"),
            pytest.param(Duplicates.FIRST, {"2": "1", "002": "2"}, id="first"),
            pytest.param(Duplicates.LAST, {"2": "3", "002": "2"}, id="last"),
        ],
    )
    def test_duplicate_policy_does_not_merge_leading_zero_numeric_keys(
        self, duplicates: Duplicates, expected: t.Mapping[str, t.Any]
    ) -> None:
        query = "2=1&002=2&2=3"
        result = decode(query, DecodeOptions(duplicates=duplicates))
        assert result == expected


class TestDecodeMixedBypassParity:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a=1&a[b]=2", None, {"a": ["1", {"b": "2"}]}, id="flat-before-structured"),
            pytest.param("a[b]=2&a=1", None, {"a": [{"b": "2"}, "1"]}, id="structured-before-flat"),
            pytest.param(
                "0=y&[]=x",
                None,
                {"0": ["y", "x"]},
                id="flat-zero-combines-leading-bracket-root",
            ),
            pytest.param("[]=x&0=y", None, {"0": ["y", "x"]}, id="leading-bracket-root-collides-flat-zero"),
            pytest.param(
                "a[b]=1&002=2",
                None,
                {"a": {"b": "1"}, "002": "2"},
                id="mixed-structured-and-leading-zero-flat-key",
            ),
            pytest.param(
                "a=2&a.b=1",
                DecodeOptions(allow_dots=True),
                {"a": ["2", {"b": "1"}]},
                id="allow-dots-flat-root-collision",
            ),
            pytest.param(
                "a%252Eb=1&a=2",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=True),
                {"a.b": "1", "a": "2"},
                id="encoded-dot-structured-plus-flat-root",
            ),
            pytest.param(
                "[]=a&[]=b&1=c",
                None,
                {"0": "a", "1": ["c", "b"]},
                id="flat-key-collides-with-index-materialized-by-empty-brackets",
            ),
            pytest.param(
                "[01]=x&1=y",
                None,
                {"01": "x", "1": "y"},
                id="leading-zero-bracket-root-does-not-collide-with-canonical-numeric-flat-key",
            ),
            pytest.param(
                "[01]=x&01=y",
                None,
                {"01": ["x", "y"]},
                id="leading-zero-bracket-root-collides-with-same-literal-flat-key",
            ),
            pytest.param(
                "01=y&[01]=x",
                None,
                {"01": ["y", "x"]},
                id="leading-zero-flat-key-merges-with-later-leading-zero-bracket-root",
            ),
        ],
    )
    def test_mixed_decode_parity(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        if options is not None:
            assert decode(query, options) == expected
        else:
            assert decode(query) == expected


class TestDecodeInternalCoverage:
    def test_first_structured_split_index_prefers_earliest_encoded_dot_variant(self) -> None:
        key = "a%2eb%2Ec"
        assert _first_structured_split_index(key, allow_dots=True) == key.find("%2e")

    def test_leading_structured_root_returns_plain_root_segment(self) -> None:
        assert _leading_structured_root("a[b]=1", DecodeOptions()) == "a"

    def test_leading_structured_root_returns_key_when_split_has_no_segments(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _empty_segments(*_args: t.Any, **_kwargs: t.Any) -> t.List[str]:
            return []

        monkeypatch.setattr(DecodeUtils, "split_key_into_segments", _empty_segments)
        assert _leading_structured_root("a[b]=1", DecodeOptions()) == "a[b]=1"

    def test_scan_structured_keys_empty_input(self) -> None:
        scan = _scan_structured_keys({}, DecodeOptions())
        assert scan.has_any_structured_syntax is False
        assert scan.structured_keys == frozenset()
        assert scan.structured_roots == frozenset()

    def test_decode_skips_no_equals_pair_when_key_decodes_to_empty_string(self) -> None:
        def _decoder(
            token: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE
        ) -> t.Optional[str]:
            if kind is DecodeKind.KEY and token == "drop":
                return ""
            return DecodeUtils.decode(token, charset=charset, kind=kind)

        result = decode("drop&keep=1", DecodeOptions(decoder=_decoder))
        assert result == {"keep": "1"}

    def test_parse_keys_returns_none_for_empty_key(self) -> None:
        assert _parse_keys(None, "value", DecodeOptions(), values_parsed=True) is None


class TestCSharpParityEncodedDotBehavior:
    def test_top_level_allowdots_true_decodedot_true_splits_plain_and_encoded_dot(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a.b=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_allowdots_true_decodedot_false_encoded_dot_also_splits(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_invalid_allowdots_false_decodedot_true_raises(self) -> None:
        with pytest.raises(ValueError):
            decode("a%2Eb=c", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_bracket_segment_maps_to_dot_when_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_bracket_segment_percent_decoding_inside_brackets_when_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        # Note: key-decoder percent-decodes inside brackets, so %2E → "."
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_value_tokens_always_decode_percent2E_to_dot(self) -> None:
        assert decode("x=%2E") == {"x": "."}

    def test_latin1_allowdots_true_decodedot_true_matches_utf8(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, charset=Charset.LATIN1)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}

    def test_latin1_allowdots_true_decodedot_false_also_splits_top_level_and_decodes_inside_brackets(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False, charset=Charset.LATIN1)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}

    def test_percent_decoding_applies_inside_brackets_when_decoding_keys(self) -> None:
        # Kotlin's DecodeOptions.decode(KEY) equivalent behavior exercised via full parse:
        # %2E inside a bracket segment becomes '.' regardless of allow_dots
        o1 = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        o2 = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a[%2Eb]=x", o1) == {"a": {".b": "x"}}
        assert decode("a[b%2Ec]=x", o1) == {"a": {"b.c": "x"}}
        assert decode("a[%2Eb]=x", o2) == {"a": {".b": "x"}}
        assert decode("a[b%2Ec]=x", o2) == {"a": {"b.c": "x"}}

    def test_mixed_case_encoded_brackets_plus_encoded_dot_after_brackets(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # Uppercase
        assert decode("a%5Bb%5D%5Bc%5D%2Ed=x", opt) == {"a": {"b": {"c": {"d": "x"}}}}
        # Lowercase
        assert decode("a%5bb%5d%5bc%5d%2ed=x", opt) == {"a": {"b": {"c": {"d": "x"}}}}

    def test_nested_brackets_inside_a_segment_balanced_as_one_segment(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # "a[b%5Bc%5D].e=x" → key "b[c]" stays a single segment; then ".e" splits (allow_dots)
        assert decode("a[b%5Bc%5D].e=x", opt) == {"a": {"b[c]": {"e": "x"}}}

    def test_mixed_case_encoded_brackets_and_encoded_dot_with_inconsistent_options_raises(self) -> None:
        with pytest.raises(ValueError):
            decode("a%5Bb%5D%5Bc%5D%2Ed=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_top_level_encoded_dot_splits_when_allowdots_true_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_encoded_dot_also_splits_when_allowdots_true_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_encoded_dot_does_not_split_when_allowdots_false_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a.b": "c"}

    def test_bracket_then_encoded_dot_to_next_segment_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[b]%2Ec=x", opt) == {"a": {"b": {"c": "x"}}}
        assert decode("a[b]%2ec=x", opt) == {"a": {"b": {"c": "x"}}}

    def test_mixed_case_top_level_encoded_dot_then_bracket_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # a dot before a bracket group stays in the key (Node qs 6.17.2): the decoder turns `%2E` into a literal dot
        assert decode("a%2E[b]=x", opt) == {"a.": {"b": "x"}}

    def test_top_level_lowercase_encoded_dot_splits_when_allowdots_true_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_dot_before_index_with_allowdots_true_index_remains_index(self) -> None:
        opt = DecodeOptions(allow_dots=True)
        assert decode("foo[0].baz[0]=15&foo[0].bar=2", opt) == {"foo": [{"baz": ["15"], "bar": "2"}]}

    def test_trailing_dot_ignored_when_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True)
        assert decode("user.email.=x", opt) == {"user": {"email": "x"}}

    def test_bracket_segment_encoded_dot_mapped_to_dot_when_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_top_level_encoded_dot_before_bracket_lowercase_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%2e[b]=x", opt) == {"a.": {"b": "x"}}

    def test_plain_dot_before_bracket_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a.[b]=x", opt) == {"a.": {"b": "x"}}

    def test_kind_aware_decoder_receives_key_for_top_level_and_bracketed_keys(self) -> None:
        calls: t.List[t.Tuple[t.Optional[str], DecodeKind]] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append((s, kind))
            return s

        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, decoder=_decoder)
        # Ensure the decoder is invoked for both key forms without tripping F601 on duplicate dict keys.
        assert bool(decode("a%2Eb=c&a[b]=d", opt))  # no-op: just ensure the call executes

        # Confirm both KEY invocations observed: raw top-level key and raw bracketed key
        assert any(k == DecodeKind.KEY and (s == "a%2Eb" or s == "a[b]") for (s, k) in calls)
        assert any(k == DecodeKind.VALUE and (s == "c" or s == "d") for (s, k) in calls)


class TestAdditionalDotEncodingParity:
    def test_allowdots_false_decodedot_false_encoded_dots_decode_to_literal_no_split(self) -> None:
        # allowDots=false, decodeDotInKeys=false: encoded dots decode to literal '.'; no dot-splitting
        opt = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a.b": "c"}
        assert decode("a%2eb=c", opt) == {"a.b": "c"}

    def test_allowdots_true_decodedot_false_double_encoded_preserved_inside_segments(self) -> None:
        # allowDots=true, decodeDotInKeys=false: double-encoded dots are preserved inside segments; encoded and plain dots split
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        # Plain dot splits
        assert decode("a.b=c", opt) == {"a": {"b": "c"}}
        # Encoded dot stays encoded inside first segment (no extra split)
        assert decode("name%252Eobj.first=John", opt) == {"name%2Eobj": {"first": "John"}}
        # Lowercase variant inside first segment ("a%2eb.c=d")
        assert decode("a%2eb.c=d", opt) == {"a": {"b": {"c": "d"}}}

    def test_allowdots_true_decodedot_true_encoded_dots_become_literal_inside_segment(self) -> None:
        # allowDots=true, decodeDotInKeys=true: encoded dots become literal '.' inside a segment (no extra split)
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("name%252Eobj.first=John", opt) == {"name.obj": {"first": "John"}}
        # Double-encoded single segment becomes a literal dot after post-split mapping
        assert decode("a%252Eb=c", opt) == {"a.b": "c"}
        # Lowercase mapping as well in a bracket segment
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_bracket_segment_percent2e_mapped_based_on_decodedotinkeys_case_insensitive(self) -> None:
        # When disabled, percent-decoding inside brackets yields '.' (no extra split)
        assert decode("a[%2E]=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=False)) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a": {".": "x"}}
        # When enabled, convert to '.' regardless of case
        assert decode("a[%2E]=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=True)) == {"a": {".": "x"}}
        # Inconsistent options should raise at construction; mirrored here via the call
        with pytest.raises(ValueError):
            decode("a[%2e]=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_bare_key_behavior_matches_key_decoding_path(self) -> None:
        # allowDots=false → %2E decodes to '.'; no splitting because allowDots=false; strict null → None
        opt1 = DecodeOptions(allow_dots=False, decode_dot_in_keys=False, strict_null_handling=True)
        assert decode("a%2Eb", opt1) == {"a.b": None}
        # allowDots=true & decodeDotInKeys=false → keep %2E inside key segment (no extra split); empty value default
        opt2 = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb", opt2) == {"a": {"b": ""}}

    def test_depth_zero_with_allowdots_true_does_not_split_key(self) -> None:
        # qs normalizes allowDots notation before preserving the full depth=0 key.
        opt = DecodeOptions(allow_dots=True, depth=0)
        assert decode("a.b=c", opt) == {"a[b]": "c"}

    def test_top_level_dot_to_bracket_guardrails_leading_trailing_double(self) -> None:
        # Leading dot: ".a" should yield {"a": ...} when allowDots=true
        assert decode(".a=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a": "x"}

        # Trailing dot: "a." should NOT create an empty bracket segment; remains literal
        assert decode("a.=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a.": "x"}

        # Double dots: only the second dot (before a token) causes a split; the empty middle segment is preserved
        # as a literal dot in the parent key (no [] is created)
        assert decode("a..b=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a.": {"b": "x"}}

    def test_regex_delimiter_without_limit_uses_regex_split(self) -> None:
        options = DecodeOptions(parameter_limit=float("inf"), delimiter=re.compile(r"[;&]"))
        assert decode("a=1;b=2", options) == {"a": "1", "b": "2"}

    def test_regex_delimiter_with_limit_raises_when_exceeded(self) -> None:
        options = DecodeOptions(parameter_limit=1, raise_on_limit_exceeded=True, delimiter=re.compile(r"[;&]"))
        with pytest.raises(ValueError, match="Parameter limit exceeded"):
            decode("a=1&b=2", options)

    def test_decoder_skips_pairs_when_key_decode_returns_none(self) -> None:
        def dropping_decoder(token: t.Optional[str], charset: t.Optional[Charset]) -> t.Optional[str]:
            if token in {"dropNoEquals", "drop"}:
                return None
            return token

        opts = DecodeOptions(decoder=None, legacy_decoder=dropping_decoder)
        assert decode("dropNoEquals&drop=1&keep=2", opts) == {"keep": "2"}

    def test_parse_object_estimates_list_length_for_numeric_parent(self) -> None:
        options = DecodeOptions()
        chain = ["0", "[]"]
        val = [["x", "y"]]
        result = _parse_object(chain, val, options, True)
        assert result == {"0": [["x", "y"]]}


class TestSplitKeySegmentationRemainder:
    def test_no_remainder_when_within_depth(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a[b][c]", allow_dots=False, max_depth=3, strict_depth=False)
        assert segs == ["a", "[b]", "[c]"]

    def test_double_bracket_remainder_allowdots_depth1(self) -> None:
        # Dot → bracket happens first; with max_depth=1, the remainder is wrapped as a single
        # synthetic segment using double brackets (opaque to downstream consumers).
        segs = DecodeUtils.split_key_into_segments("a.b.c", allow_dots=True, max_depth=1, strict_depth=False)
        assert segs == ["a", "[b]", "[[c]]"]

    def test_double_bracket_remainder_for_bracket_input(self) -> None:
        # For bracketed input, the remainder beyond depth is also wrapped as one segment
        # (e.g. "a[b][c][d]" with max_depth=2 → ["a", "[b]", "[[c][d]]"]).
        segs = DecodeUtils.split_key_into_segments("a[b][c][d]", allow_dots=False, max_depth=2, strict_depth=False)
        assert segs == ["a", "[b]", "[c]", "[[d]]"]

    def test_strict_depth_overflow_raises_for_well_formed(self) -> None:
        # Well-formed keys that exceed max_depth should raise when strict_depth=True.
        with pytest.raises(IndexError):
            DecodeUtils.split_key_into_segments("a[b][c][d]", allow_dots=False, max_depth=1, strict_depth=True)

    def test_unterminated_group_does_not_raise_under_strict_depth(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a[b[c", allow_dots=False, max_depth=5, strict_depth=True)
        assert segs == ["a", "[[b[c]"]

    def test_depth_zero_normalizes_dots_before_preserving_segment(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a.b", allow_dots=True, max_depth=0, strict_depth=False)
        assert segs == ["a[b]"]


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


class TestRuleAOverflowConflictSparseAndCopy:
    _HUGE_4301: str = "9" * 4301

    @pytest.mark.parametrize(
        "boundary",
        [
            "2147483647",
            "2147483648",
            "4294967295",
            "9007199254740991",
            "9007199254740992",
            "9007199254740993",
            "18446744073709551615",
            _HUGE_4301,
        ],
    )
    def test_boundary_duplicate_combine_parity(self, boundary: str) -> None:
        assert decode(f"a[{boundary}]=x&a=y&a=z") == {"a": {"0": "y", "1": "z", boundary: "x"}}

    @pytest.mark.parametrize(
        "boundary, forward_expected, reverse_expected, append2_expected",
        [
            pytest.param(
                "2147483647",
                {"2147483647": "x", "2147483648": "y"},
                {"0": "y", "2147483647": "x"},
                {"2147483647": "x", "2147483648": "y", "2147483649": "z"},
                id="2^31-1",
            ),
            pytest.param(
                "2147483648",
                {"2147483648": "x", "2147483649": "y"},
                {"0": "y", "2147483648": "x"},
                {"2147483648": "x", "2147483649": "y", "2147483650": "z"},
                id="2^31",
            ),
            pytest.param(
                "4294967295",
                {"4294967295": "x", "4294967296": "y"},
                {"0": "y", "4294967295": "x"},
                {"4294967295": "x", "4294967296": "y", "4294967297": "z"},
                id="2^32-1",
            ),
            pytest.param(
                "9007199254740991",
                {"9007199254740991": "x", "9007199254740992": "y"},
                {"0": "y", "9007199254740991": "x"},
                {"9007199254740991": "x", "9007199254740992": "y", "9007199254740993": "z"},
                id="2^53-1",
            ),
            pytest.param(
                "9007199254740992",
                [{"9007199254740992": "x"}, "y"],
                ["y", {"9007199254740992": "x"}],
                [{"9007199254740992": "x"}, "y", "z"],
                id="2^53-intentional-D9",
            ),
            pytest.param(
                "9007199254740993",
                [{"9007199254740993": "x"}, "y"],
                ["y", {"9007199254740993": "x"}],
                [{"9007199254740993": "x"}, "y", "z"],
                id="2^53+1",
            ),
            pytest.param(
                "18446744073709551615",
                [{"18446744073709551615": "x"}, "y"],
                ["y", {"18446744073709551615": "x"}],
                [{"18446744073709551615": "x"}, "y", "z"],
                id="2^64-1",
            ),
            pytest.param(
                _HUGE_4301,
                [{_HUGE_4301: "x"}, "y"],
                ["y", {_HUGE_4301: "x"}],
                [{_HUGE_4301: "x"}, "y", "z"],
                id="4301-digits",
            ),
        ],
    )
    def test_boundary_overflow_vs_plain_key_matrix(
        self,
        boundary: str,
        forward_expected: t.Any,
        reverse_expected: t.Any,
        append2_expected: t.Any,
    ) -> None:
        opts = DecodeOptions(list_limit=20, strict_merge=True)
        assert decode(f"a[{boundary}]=x&a=y", opts) == {"a": forward_expected}
        assert decode(f"a=y&a[{boundary}]=x", opts) == {"a": reverse_expected}
        assert decode(f"a[{boundary}]=x&a=y&[a]=z", opts) == {"a": append2_expected}

    def test_boundary_occupied_keys_before_and_after(self) -> None:
        assert decode("a[9007199254740991]=x&a[9007199254740992]=kept&a=y") == {
            "a": {
                "9007199254740991": "x",
                "9007199254740992": "kept",
                "9007199254740993": "y",
            }
        }
        assert decode("a[9007199254740991]=x&a=y&a[9007199254740992]=kept") == {
            "a": {
                "9007199254740991": "x",
                "9007199254740992": ["y", "kept"],
            }
        }
        assert decode("a=y&a[9007199254740991]=x&a[9007199254740992]=kept") == {
            "a": {
                "0": "y",
                "9007199254740991": "x",
                "9007199254740992": "kept",
            }
        }

    def test_numeric_bracket_overflow_marks_overflow_dict(self) -> None:
        res = decode("a[21]=x")
        assert isinstance(res["a"], OverflowDict)
        assert res["a"].max_index == 21
        assert decode("a[21]=x&a=y") == {"a": {"21": "x", "22": "y"}}
        # A scalar that came first keeps the index it was given to the one after it
        assert decode("a=y&a[21]=x") == {"a": {"0": "y", "21": "x"}}
        assert decode("a[21]=x&a=") == {"a": {"21": "x", "22": ""}}

    def test_u1_strict_merge_conflict_bounding_and_seeding(self) -> None:
        assert decode("a[z]=o&a=p&a[y]=q&[a]=r") == {
            "a": {"0": {"z": "o"}, "1": "p", "2": "r", "y": "q"},
        }
        assert decode("x[a][z]=o&x[a]=p&x[a][y]=q&[x][a]=r&x[a][w]=s&x.a=t", DecodeOptions(allow_dots=True)) == {
            "x": {"a": {"0": {"z": "o"}, "1": "p", "2": "r", "3": "t", "y": "q", "w": "s"}},
        }
        # Overflow takes precedence over conflict when an overflow merges into a conflict container
        ov_over_conflict = decode("a[z]=o&a=p&a[y]=q&a[21]=x&[a]=r")
        assert isinstance(ov_over_conflict["a"], OverflowDict)
        assert ov_over_conflict == {"a": {"0": {"z": "o"}, "1": "p", "y": "q", "21": "x", "22": "r"}}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[z]=o&a=p&a[y]=q&[a]=r", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))
        assert decode("a[z]=o&a=p&a[y]=q&[a]=r", DecodeOptions(list_limit=3, raise_on_limit_exceeded=True)) == {
            "a": {"0": {"z": "o"}, "1": "p", "2": "r", "y": "q"},
        }
        # Conflict list growth before map conversion updates conflictMax to target.length - 1
        assert decode("a[b]=x&a=y&[a]=z&a[c]=w&[a]=r") == {
            "a": {"0": {"b": "x"}, "1": "y", "2": "z", "c": "w", "3": "r"},
        }
        # Canonical numeric key merged into conflict map updates conflictMax
        assert decode("a[b]=x&a=y&a[c]=z&a[5]=w&[a]=r") == {
            "a": {"0": {"b": "x"}, "1": "y", "c": "z", "5": "w", "6": "r"},
        }
        # An empty scalar after a conflict dict is a value like any other
        assert decode("a[b]=x&a=y&a[c]=z&[a]=") == {"a": {"0": {"b": "x"}, "1": "y", "2": "", "c": "z"}}
        # A conflict that starts with a primitive is marked too (6.17.2), so later conflicts append to it
        assert decode("a=p&a[z]=o&[a]=r") == {"a": ["p", {"z": "o"}, "r"]}
        assert decode("a=p&a[z]=o&a[y]=q&[a]=r") == {"a": {"0": "p", "1": {"z": "o"}, "2": "r", "y": "q"}}
        # Plain-dict + overflow promotion seeds max_index from target's canonical numeric keys (0d415f3)
        promoted = decode({"a": {"30": "z"}, "a[21]": "x", "[a]": "w"})
        assert isinstance(promoted["a"], OverflowDict)
        assert promoted == {"a": {"30": "z", "21": "x", "31": "w"}}

    def test_u2_limited_pair_enforcement(self) -> None:
        prim = decode("[a]=x&a=y", DecodeOptions(list_limit=1))
        assert prim == {"a": {"0": "x", "1": "y"}}
        assert isinstance(prim["a"], OverflowDict)
        assert not isinstance(prim["a"], ConflictDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("[a]=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

        obj_first = decode("a[b]=x&a=y", DecodeOptions(list_limit=1))
        assert obj_first == {"a": {"0": {"b": "x"}, "1": "y"}}
        assert isinstance(obj_first["a"], OverflowDict)
        assert not isinstance(obj_first["a"], ConflictDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[b]=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

        obj_first_ok = decode("a[b]=x&a=y", DecodeOptions(list_limit=2))
        assert obj_first_ok == {"a": [{"b": "x"}, "y"]}
        assert isinstance(obj_first_ok["a"], ConflictList)

        assert decode("a[b]=x&a=y&a[c]=z&[a]=w", DecodeOptions(list_limit=1)) == {
            "a": {"0": {"b": "x"}, "1": "y", "2": "w", "c": "z"},
        }

    def test_u21_sparse_dense_list_merge_and_occupied_counting(self) -> None:
        assert decode("a[]=x&a[2]=z&a[1]=y") == {"a": ["x", "y", "z"]}
        assert decode("a[]=new&a[19]=19&a[0]=0") == {"a": ["new", "19", "0"]}
        assert decode("a[19]=x&a=y") == {"a": ["x", "y"]}

        overflowed = decode("a[1]=x&a[]=y&a[]=z", DecodeOptions(list_limit=2))
        assert overflowed == {"a": {"0": "y", "1": "x", "2": "z"}}
        assert isinstance(overflowed["a"], OverflowDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[1]=x&a[]=y&a[]=z", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))

        # Nested colliding list/dict containers merge recursively
        assert decode("a[0][0]=x&a[0][1]=y") == {"a": [["x", "y"]]}
        assert decode("a[0][]=x&a[0][1]=y") == {"a": [["x", "y"]]}
        assert decode("a[0][b]=x&a[0][]=y") == {"a": [{"0": "y", "b": "x"}]}
        assert decode("a[0][]=y&a[0][b]=x") == {"a": [{"0": "y", "b": "x"}]}

        # Scalar-first boundary: the hole before `a[1]` is not an element, so two elements fit a limit of 2.
        assert decode("a=s&a[1]=x", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)) == {"a": ["s", "x"]}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=s&a[1]=x", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

    def test_u11_structured_input_copy_non_mutation_and_cycles(self) -> None:
        # Tuple containing dict merged with incoming list of dicts leaves caller dict untouched
        d = {"old": "v"}
        merged = decode({"a": (d,), "[a]": [{"new": "x"}]})
        assert merged == {"a": [{"old": "v", "new": "x"}]}
        assert d == {"old": "v"}

        # Unmerged tuple remains a tuple and its nested dict is detached
        unmerged = decode({"a": (d,)})
        assert isinstance(unmerged["a"], tuple)
        assert unmerged["a"] == ({"old": "v"},)
        assert unmerged["a"][0] is not d

        # Custom ABCMapping copied safely without mutating backing store
        class ReadOnlyMap(ABCMapping):
            def __init__(self, data: t.Dict[str, t.Any]) -> None:
                self._data = data

            def __getitem__(self, key: str) -> t.Any:
                return self._data[key]

            def __iter__(self) -> t.Iterator[str]:
                return iter(self._data)

            def __len__(self) -> int:
                return len(self._data)

        inner_backing = {"k": "v"}
        outer_map = ReadOnlyMap({"a": ReadOnlyMap(inner_backing), "a[extra]": "w"})
        custom_res = decode(outer_map)
        assert custom_res == {"a": {"k": "v", "extra": "w"}}
        assert inner_backing == {"k": "v"}

        # Cyclic tuple (lst -> tuple -> lst) copied iteratively without recursion
        lst: t.List[t.Any] = []
        cyc_tup = (lst,)
        lst.append(cyc_tup)
        tup_res = decode({"a": cyc_tup})
        assert isinstance(tup_res["a"], tuple)
        assert tup_res["a"] is not cyc_tup
        assert isinstance(tup_res["a"][0], list)
        assert tup_res["a"][0] is not lst
        assert tup_res["a"][0][0] is tup_res["a"]
        assert lst[0] is cyc_tup

        # Isolated self-cycle copied & preserved
        cyc_dict: t.Dict[str, t.Any] = {"k": "v"}
        cyc_dict["self"] = cyc_dict
        cyc_res = decode({"a": cyc_dict})
        assert cyc_res["a"] is not cyc_dict
        assert cyc_res["a"]["self"] is cyc_res["a"]
        assert cyc_dict["self"] is cyc_dict

        # Nested tuple + OverflowDict/ConflictDict/ConflictList structured input copying preserves metadata & detaches
        src_ov = OverflowDict(
            {"9007199254740991": "x", "9007199254740992": "y"},
            max_index=9_007_199_254_740_992,
            generated_indices={9_007_199_254_740_992},
        )
        src_cd = ConflictDict({"0": {"b": "x"}, "1": "y"}, max_index=1)
        src_cl = ConflictList([{"b": "x"}, "y"])
        nested_tup = (({"k": "v"},), ())
        meta_res = decode({"ov": src_ov, "cd": src_cd, "cl": src_cl, "nt": (nested_tup, nested_tup)})
        assert isinstance(meta_res["ov"], OverflowDict) and meta_res["ov"] is not src_ov
        assert meta_res["ov"].generated_indices == {9_007_199_254_740_992}
        assert isinstance(meta_res["cd"], ConflictDict) and meta_res["cd"] is not src_cd
        assert isinstance(meta_res["cl"], ConflictList) and meta_res["cl"] is not src_cl
        assert isinstance(meta_res["nt"], tuple) and meta_res["nt"][0] is meta_res["nt"][1]

        # Opaque objects preserved by reference
        opaque_set = {1, 2}
        opaque_frozenset = frozenset({3})
        opaque_dt = datetime(2026, 1, 1)
        opaque_re = re.compile(r"abc")
        opaque_bytes = b"xyz"

        class CustomObj:
            pass

        opaque_custom = CustomObj()
        opaque_res = decode(
            {
                "s": opaque_set,
                "fs": opaque_frozenset,
                "dt": opaque_dt,
                "rx": opaque_re,
                "b": opaque_bytes,
                "c": opaque_custom,
            }
        )
        assert opaque_res["s"] is opaque_set
        assert opaque_res["fs"] is opaque_frozenset
        assert opaque_res["dt"] is opaque_dt
        assert opaque_res["rx"] is opaque_re
        assert opaque_res["b"] is opaque_bytes
        assert opaque_res["c"] is opaque_custom


class TestDecisionD6CyclicMergeGuard:
    """Tests for the cyclic merge guard, which Node ``qs`` 6.17.2 has too (upstream 6b64e77 / Decision D6)."""

    def test_cyclic_mapping_merges_use_the_original_tokens(self) -> None:
        source: t.Dict[str, t.Any] = {}
        source["root"] = source
        source["root[added]"] = "new"
        source["root[tail]"] = "merged"
        source["tail"] = "original"

        result = decode(source)

        assert list(result) == ["root", "tail"]
        assert result["tail"] == "original"
        copied = result["root"]
        assert copied is not source
        assert copied["root"] is copied
        assert copied["added"] == "new"
        assert copied["tail"] == ["original", "merged"]
        assert "added" not in source and source["tail"] == "original"

    @pytest.mark.parametrize(
        "query, root",
        [
            pytest.param("items[0]=left&[items][0]=right", "items", id="structured-merge"),
            pytest.param("[]=left&[]=middle&1=right", "1", id="flat-key-merge"),
        ],
    )
    def test_merge_preserves_recursive_list_from_custom_decoder(self, query: str, root: str) -> None:
        recursive: t.List[t.Any] = []
        recursive.append(recursive)

        def decoder(token: t.Optional[str], *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else recursive

        result = decode(query, DecodeOptions(decoder=decoder))

        copied = result[root][0]
        assert copied is not recursive
        assert copied[0] is copied
        assert recursive[0] is recursive

    def test_custom_decoder_lists_are_detached_before_merge(self) -> None:
        left, right = ["L"], ["R"]
        values = {"left": left, "right": right}

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else values[token]

        options = DecodeOptions(decoder=decoder)
        query = "items[0]=left&[items][0]=right&mirror=left"
        first = decode(query, options)
        second = decode(query, options)

        assert first == second == {"items": [["L", "R"]], "mirror": ["L", "R"]}
        assert first["items"][0] is first["mirror"]
        assert second["mirror"] is not first["mirror"]
        assert left == ["L"] and right == ["R"]

    @pytest.mark.parametrize("strict", [False, True])
    def test_custom_decoder_appends_read_only_mapping_to_overflow(self, strict: bool) -> None:
        backing: t.Dict[str, t.Any] = {"key": "value"}
        read_only = MappingProxyType(backing)
        backing["self"] = read_only
        overflow = OverflowDict({"0": "seed"})
        values = {"seed": overflow, "readonly": read_only}

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else values[token]

        query = "a=seed&a=readonly&a=readonly&mirror=readonly"
        result = decode(query, DecodeOptions(decoder=decoder, list_limit=3, raise_on_limit_exceeded=strict))

        assert isinstance(result["a"], OverflowDict)
        copied = result["a"]["1"]
        assert type(copied) is dict and copied["key"] == "value"
        assert copied is result["a"]["2"] is result["mirror"] is copied["self"]
        assert overflow == {"0": "seed"} and backing["self"] is read_only
        if strict:
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode(query, DecodeOptions(decoder=decoder, list_limit=2, raise_on_limit_exceeded=True))

    def test_flat_custom_decoder_result_is_detached_before_compaction(self) -> None:
        retained: t.List[t.Any] = [UNDEFINED]
        retained.append(retained)

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else retained

        result = decode("a=value&b=value", DecodeOptions(decoder=decoder))

        assert result["a"] is result["b"]
        assert len(result["a"]) == 1 and result["a"][0] is result["a"]
        assert retained[0] is UNDEFINED and retained[1] is retained

    def test_meeting_dict_cycles_terminate_and_do_not_mutate_callers(self) -> None:
        c1: t.Dict[str, t.Any] = {"x": "1"}
        c1["self"] = c1
        c2: t.Dict[str, t.Any] = {"y": "2"}
        c2["self"] = c2

        res = decode({"a": c1, "[a]": c2})
        assert res["a"]["x"] == "1"
        assert res["a"]["y"] == "2"
        assert res["a"]["self"] is res["a"]
        assert c1 == {"x": "1", "self": c1} and "y" not in c1
        assert c2 == {"y": "2", "self": c2} and "x" not in c2

    def test_meeting_list_cycles_terminate(self) -> None:
        l1: t.List[t.Any] = []
        l1.append(l1)
        l2: t.List[t.Any] = []
        l2.append(l2)

        res = decode({"a": l1, "[a]": l2})
        assert isinstance(res["a"], list)
        assert res["a"][0] is res["a"]
        assert res["a"] is not l1 and res["a"] is not l2

    def test_meeting_cross_container_and_coercion_cycles_terminate(self) -> None:
        # Dict -> list -> dict cycle
        d1: t.Dict[str, t.Any] = {}
        l1: t.List[t.Any] = [d1]
        d1["items"] = l1
        d2: t.Dict[str, t.Any] = {}
        l2: t.List[t.Any] = [d2]
        d2["items"] = l2

        cross_res = decode({"a": d1, "[a]": d2})
        assert isinstance(cross_res["a"], dict)
        assert isinstance(cross_res["a"]["items"], list)
        assert cross_res["a"]["items"][0] is cross_res["a"]

        # Dict meeting list with index-coercion cycle (guard runs before coercion)
        dm: t.Dict[str, t.Any] = {}
        dm["0"] = dm
        lm: t.List[t.Any] = []
        lm.append(lm)
        coerced_res_1 = decode({"a": dm, "[a]": lm})
        assert isinstance(coerced_res_1["a"], dict)
        coerced_res_2 = decode({"a": lm, "[a]": dm})
        assert isinstance(coerced_res_2["a"], dict)

    def test_same_cyclic_container_meeting_itself_terminates(self) -> None:
        c: t.Dict[str, t.Any] = {"x": "1"}
        c["self"] = c
        res = decode({"a": c, "[a]": c})
        assert res["a"]["self"] is res["a"]
        assert c["x"] == "1"

    def test_diamond_dag_shared_references_merge_on_both_sibling_branches(self) -> None:
        shared_t = {"a": "1"}
        shared_s = {"b": "2"}
        res = decode({"x": {"p": shared_t, "q": shared_t}, "[x]": {"p": shared_s, "q": shared_s}})
        # Active-path pop allows sibling branch 'q' to merge into the shared target again (matching Node v6.17.1)
        assert res["x"]["p"] == {"a": "1", "b": ["2", "2"]}
        assert res["x"]["q"] is res["x"]["p"]
        assert shared_t == {"a": "1"}
        assert shared_s == {"b": "2"}

    def test_active_pairs_cleared_on_exception(self) -> None:
        active_pairs: t.Set[t.Tuple[int, int]] = set()
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                ["a"],
                ["b"],
                DecodeOptions(list_limit=1, raise_on_limit_exceeded=True),
                _active_pairs=active_pairs,
            )
        assert not active_pairs


class TestRulesBAndDDecodeParity:
    def test_u3_empty_bracket_key_anchored_at_split_point(self) -> None:
        # `[]=` inside value must NOT bypass duplicates policy or double-wrap comma arrays
        assert decode("a[b]=1&a[b]=2[]=3", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": {"b": "1"}}
        assert decode("a[b]=1&a[b]=2[]=3", DecodeOptions(duplicates=Duplicates.LAST)) == {"a": {"b": "2[]=3"}}
        assert decode("a[b]=1,2[]=3", DecodeOptions(comma=True)) == {"a": {"b": ["1", "2[]=3"]}}
        # Bare `a[]` without `=` combines regardless of `duplicates` (Node qs 6.17.2)
        assert decode("a[]&a[]", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": ["", ""]}
        assert decode("a[]&a[]", DecodeOptions(duplicates=Duplicates.LAST)) == {"a": ["", ""]}
        # Mixed percent-encoded empty brackets at split point combine regardless of duplicates/parse_lists
        assert decode("a%5B]=1&a[%5d=2", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": ["1", "2"]}
        assert decode("a%5B]=1&a[%5d=2", DecodeOptions(parse_lists=False, duplicates=Duplicates.FIRST)) == {
            "a": {"0": ["1", "2"]},
        }
        assert decode("[]=1&[]=2", DecodeOptions(duplicates=Duplicates.FIRST)) == {"0": "1", "1": "2"}

    def test_u23_parse_lists_false_retains_outer_zero_wrapper_on_overflow(self) -> None:
        assert decode("a[]=b", DecodeOptions(parse_lists=False)) == {"a": {"0": "b"}}
        assert decode("a[]=1&a[]=2&a[]=3", DecodeOptions(parse_lists=False, list_limit=2)) == {
            "a": {"0": {"0": "1", "1": "2", "2": "3"}},
        }

    def test_u6_top_level_dots_and_stray_closing_bracket(self) -> None:
        opts = DecodeOptions(allow_dots=True)
        assert decode("outer[a.b]=1", opts) == {"outer": {"a.b": "1"}}
        assert decode("a].b=c", opts) == {"a]": {"b": "c"}}
        assert decode("a]].b[c.d]=e", opts) == {"a]]": {"b": {"c.d": "e"}}}

    def test_u7_decode_percent_free_fast_path(self) -> None:
        assert DecodeUtils.decode("plain", Charset.UTF8) == "plain"
        assert DecodeUtils.decode("a+b+c", Charset.UTF8) == "a b c"
        assert DecodeUtils.decode("plain", Charset.LATIN1) == "plain"
        assert DecodeUtils.decode("a+b+c", Charset.LATIN1) == "a b c"

    def test_u12_bracket_equals_split_and_comma_semantics(self) -> None:
        assert decode("a=b[c]=d") == {"a=b": {"c": "d"}}
        # an encoded bracket after the first `=` belongs to the value (Node qs 6.17.2)
        assert decode("q=%5B1%5D=2") == {"q": "[1]=2"}
        assert decode("role=guest%5Bx%5Dy%5D=z") == {"role": "guest[x]y]=z"}
        assert decode("role=guest%5D=admin") == {"role": "guest]=admin"}
        assert decode("a[]=b,c&a[]=d", DecodeOptions(comma=True)) == {"a": [["b", "c"], "d"]}
        assert decode("a=b,c&a=d", DecodeOptions(comma=True)) == {"a": ["b", "c", "d"]}

    def test_u16_list_limit_zero_negative_and_non_combining_duplicates(self) -> None:
        for limit in (0, -1):
            opts = DecodeOptions(list_limit=limit, raise_on_limit_exceeded=True)
            assert decode("a=1", opts) == {"a": "1"}
            assert decode("a=1&b=2", opts) == {"a": "1", "b": "2"}

            empty_opts = DecodeOptions(list_limit=limit, allow_empty_lists=True, raise_on_limit_exceeded=True)
            assert decode("a[]=", empty_opts) == {"a": []}

            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[]=b", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[]=", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[0]=b", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a=b,c", DecodeOptions(comma=True, list_limit=limit, raise_on_limit_exceeded=True))

        # Non-combining duplicates do not pass prior comma list length into _parse_array_value
        first_opts = DecodeOptions(comma=True, list_limit=2, duplicates=Duplicates.FIRST, raise_on_limit_exceeded=True)
        last_opts = DecodeOptions(comma=True, list_limit=2, duplicates=Duplicates.LAST, raise_on_limit_exceeded=True)
        assert decode("a=x,y&a=z", first_opts) == {"a": ["x", "y"]}
        assert decode("a=x,y&a=z", last_opts) == {"a": "z"}

        # Incoming oversized comma group MUST still raise under FIRST and LAST
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=1&a=2,3,4", first_opts)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=1&a=2,3,4", last_opts)
        # Bracket array assignments still combine and enforce list limit even under FIRST
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[]=x&a[]=y&a[]=z", first_opts)

    def test_u17_interpret_numeric_entities_preserves_comma_lists_and_overflow(self) -> None:
        opts = DecodeOptions(comma=True, charset=Charset.LATIN1, interpret_numeric_entities=True)
        assert decode("a=b,%26%239786%3B", opts) == {"a": ["b", "☺"]}
        assert decode("a=,%26%239786%3B,", opts) == {"a": ["", "☺", ""]}
        assert decode("a=x,%26%2344%3B,y", opts) == {"a": ["x", ",", "y"]}
        assert decode(
            "utf8=%26%2310003%3B&a=1,%26%239786%3B",
            DecodeOptions(comma=True, charset_sentinel=True, interpret_numeric_entities=True),
        ) == {"a": ["1", "☺"]}

        # Preserve falsy custom-decoder results (None, 0, False, "") while interpreting truthy elements
        mapping: t.Dict[str, t.Any] = {"n": None, "z": 0, "f": False, "e": "", "s": "&#9786;", "num": 42}
        custom_opts = DecodeOptions(
            comma=True,
            charset=Charset.LATIN1,
            interpret_numeric_entities=True,
            decoder=lambda s, charset, kind=DecodeKind.VALUE: (
                mapping.get(s, s) if kind == DecodeKind.VALUE and s is not None else s
            ),
        )
        assert decode("a=n,z,f,e,s,num", custom_opts) == {"a": [None, 0, False, "", "☺", "42"]}

        # F06: CommaOverflowDict decodes & interprets elements before wrapping and preserves marker
        ov_opts = DecodeOptions(comma=True, list_limit=2, charset=Charset.LATIN1, interpret_numeric_entities=True)
        ov_res = decode("a=b,c%20d,e%2Bf", ov_opts)
        assert ov_res == {"a": {"0": "b", "1": "c d", "2": "e+f"}}
        assert isinstance(ov_res["a"], CommaOverflowDict)

        ov_ent = decode("a=%26%239786%3B,%26%23128512%3B,ok", ov_opts)
        assert ov_ent == {"a": {"0": "☺", "1": "😀", "2": "ok"}}
        assert isinstance(ov_ent["a"], CommaOverflowDict)

        dup_right = decode("a=x&a=b,c%20d,e%2Bf", ov_opts)
        # An oversized comma group appended to a value is spread after it, in one flat overflow mapping (6.17.2)
        assert dup_right == {"a": {"0": "x", "1": "b", "2": "c d", "3": "e+f"}}
        assert isinstance(dup_right["a"], OverflowDict)

        dup_left = decode("a=b,c%20d,e%2Bf&a=x", ov_opts)
        assert dup_left == {"a": {"0": "b", "1": "c d", "2": "e+f", "3": "x"}}
        assert isinstance(dup_left["a"], CommaOverflowDict)

    def test_u18_decode_dot_in_keys_case_insensitive(self) -> None:
        opts = DecodeOptions(decode_dot_in_keys=True)
        assert decode("a%252Eb.c%252ed=1", opts) == {"a.b": {"c.d": "1"}}
        raw_opts = DecodeOptions(decode_dot_in_keys=True, decoder=lambda s, charset: s)
        assert decode("a%2Eb[c%2ed]=1", raw_opts) == {"a.b": {"c.d": "1"}}

    def test_u20_depth_zero_single_wrapping_bracket(self) -> None:
        opts = DecodeOptions(depth=0)
        assert decode("[a]=b", opts) == {"a": "b"}
        assert decode("[[toString]]=foo", opts) == {"[toString]": "foo"}
        assert decode("x[toString]=foo", opts) == {"x[toString]": "foo"}
        assert decode("[abc=v", opts) == {"[abc": "v"}
        assert decode("[a]b=foo", opts) == {"[a]b": "foo"}
        assert decode(
            "[a]=p+q&a=",
            DecodeOptions(depth=0, duplicates=Duplicates.FIRST, list_limit=0),
        ) == {"a": {"0": "p q", "1": ""}}
        # An empty value is kept, like any other value, when it meets an existing one.
        assert decode("a[]=1&a=&b[21]=x&b=") == {"a": ["1", ""], "b": {"21": "x", "22": ""}}

    def test_u24_interpret_numeric_entities_astral_and_bounded_ascii(self) -> None:
        opts = DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True)
        # Astral code points 0x10000..=0x10FFFF
        assert decode("a=%26%2365536%3B", opts) == {"a": "\U00010000"}
        assert decode("a=%26%23128512%3B", opts) == {"a": "😀"}
        assert decode("a=%26%231114111%3B", opts) == {"a": "\U0010ffff"}
        # Leading zeros including all-zero fallback
        assert decode("a=%26%230%3B&b=%26%230000%3B", opts) == {"a": "\x00", "b": "\x00"}
        assert decode("a=%26%2300000000009786%3B", opts) == {"a": "☺"}
        assert decode(f"a=%26%23{'0' * 5000}65%3B", opts) == {"a": "A"}
        # Out-of-range > 0x10FFFF is U+FFFD (Decision A, as Node qs 6.17.2), without a 4300-digit ValueError
        assert decode("a=%26%231114112%3B", opts) == {"a": "\ufffd"}
        assert decode("a=%26%239999999%3B", opts) == {"a": "\ufffd"}
        huge = "9" * 5000
        assert decode(f"a=%26%23{huge}%3B", opts) == {"a": "\ufffd"}
        # Non-ASCII Unicode digits (Arabic-Indic) are not matched
        arabic_entity = "&#\u0669\u0667\u0668\u0666;"
        assert decode("a=%26%23\u0669\u0667\u0668\u0666%3B", opts) == {"a": arabic_entity}
        # UTF-16 unpaired surrogates (0xD800..=0xDFFF) become U+FFFD (Decision A),
        # while adjacent valid high+low surrogate pairs combine into one Unicode astral scalar
        # (matching Latin-1 encoder output -> UTF-8 round-trip) and adjacent valid BMP scalars decode.
        assert decode("a=%26%2355295%3B&b=%26%2355296%3B&c=%26%2357343%3B&d=%26%2357344%3B", opts) == {
            "a": "\ud7ff",
            "b": "\ufffd",
            "c": "\ufffd",
            "d": "\ue000",
        }
        assert decode("a=%26%2355296%3B", opts)["a"].encode("utf-8") == b"\xef\xbf\xbd"
        assert decode(
            "a=%26%2355296%3B%26%2356320%3B"
            "&b=%26%2355357%3B%26%2356832%3B"
            "&c=%26%2356319%3B%26%2357343%3B"
            "&d=pre%26%2300055357%3B%26%2300056832%3Bpost"
            "&e=%26%2355357%3B%26%2355357%3B%26%2356832%3B"
            "&f=%26%2355357%3Bx%26%2356832%3B"
            "&g=%26%2356832%3B%26%2355357%3B"
            "&h=plain%26%23notnum%3B",
            opts,
        ) == {
            "a": "\U00010000",
            "b": "😀",
            "c": "\U0010ffff",
            "d": "pre😀post",
            "e": "\ufffd😀",
            "f": "\ufffdx\ufffd",
            "g": "\ufffd\ufffd",
            "h": "plain&#notnum;",
        }
        # Latin-1 -> interpret_numeric_entities -> UTF-8 transcoding round-trip across all formats
        from qs_codec import EncodeOptions, Format, encode

        for fmt in (Format.RFC3986, Format.RFC1738, Format.WHATWG):
            for ch in ("\U00010000", "😀", "\U0010ffff"):
                latin1_wire = encode({"a": ch}, EncodeOptions(charset=Charset.LATIN1, format=fmt))
                decoded = decode(latin1_wire, opts)
                assert decoded == {"a": ch}
                assert decoded["a"].encode("utf-8") == ch.encode("utf-8")
                utf8_wire = encode(decoded, EncodeOptions(charset=Charset.UTF8, format=fmt))
                assert utf8_wire == encode({"a": ch}, EncodeOptions(charset=Charset.UTF8, format=fmt))

    def test_u17_custom_decoder_nan_preserved_under_interpret_numeric_entities(self) -> None:
        import math

        def nan_decoder(val: t.Optional[str], _charset: t.Optional[Charset] = None) -> t.Any:
            return float("nan") if val == "nan" else val

        opts = DecodeOptions(
            comma=True,
            charset=Charset.LATIN1,
            interpret_numeric_entities=True,
            decoder=nan_decoder,
        )
        comma_res = decode("a=nan,b", opts)
        assert isinstance(comma_res["a"], list)
        assert isinstance(comma_res["a"][0], float) and math.isnan(comma_res["a"][0])
        assert comma_res["a"][1] == "b"

        scalar_res = decode("a=nan", opts)
        assert isinstance(scalar_res["a"], float) and math.isnan(scalar_res["a"])

    def test_copy_input_pins_lazy_mapping_containers_against_id_reuse(self) -> None:
        from collections.abc import Mapping as AbcMapping

        class LazyItem(AbcMapping):  # type: ignore[type-arg]
            def __init__(self, label: str) -> None:
                self._label = label

            def __iter__(self) -> t.Iterator[str]:
                return iter(("value", "wrapped"))

            def __len__(self) -> int:
                return 2

            def __getitem__(self, key: str) -> t.Any:
                if key == "value":
                    return {"label": self._label}
                if key == "wrapped":
                    return ({"tuple_label": self._label},)
                raise KeyError(key)

        out = decode({"left": LazyItem("left"), "right": LazyItem("right")})
        assert out["left"]["value"]["label"] == "left"
        assert out["right"]["value"]["label"] == "right"
        assert out["left"]["value"] is not out["right"]["value"]
        assert out["left"]["wrapped"][0]["tuple_label"] == "left"
        assert out["right"]["wrapped"][0]["tuple_label"] == "right"
        assert out["left"]["wrapped"][0] is not out["right"]["wrapped"][0]

    def test_merge_accepts_large_python_integers_without_float_overflow(self) -> None:
        huge = 10**400
        assert decode({"a": "x", "[a]": huge}) == {"a": ["x", huge]}

    def test_numeric_root_current_list_length_lists_utf16_strings_and_d10(self) -> None:
        strict = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)
        strict_no_lists = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True, parse_lists=False)

        for opts in (strict, strict_no_lists):
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": [["a", "b"]]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": [("a", "b")]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": ["ab"]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": ["😀"]}, opts)

        # Non-canonical, bracketed, non-numeric, or out-of-range parent keys do not trigger
        assert decode({"[0][]": [["a", "b"]]}, strict) == {"0": [["a", "b"]]}
        assert decode({"a[0][]": [["a", "b"]]}, strict) == {"a": [[["a", "b"]]]}
        assert decode({"00[]": [["a", "b"]]}, strict) == {"00": [["a", "b"]]}
        assert decode({"+0[]": [["a", "b"]]}, strict) == {"+0": [["a", "b"]]}
        assert decode({"9007199254740992[]": [["a", "b"]]}, strict) == {"9007199254740992": [["a", "b"]]}

        # Non-sequence entries (int/None/bool/dict) do not raise TypeError or measure dict length (D10)
        assert decode({"0[]": [1]}, strict) == {"0": [1]}
        assert decode({"0[]": [None]}, strict) == {"0": [None]}
        assert decode({"0[]": [True]}, strict) == {"0": [True]}
        assert decode({"0[]": [{"a": 1, "b": 2}]}, strict) == {"0": [{"a": 1, "b": 2}]}
        assert decode({"0[]": [{"length": 1}]}, strict) == {"0": [{"length": 1}]}
        assert decode({"map[]": ["x"]}, strict) == {"map": ["x"]}

    def test_legacy_strict_merge_false_non_string_scalar_enforces_limits_and_preserves_identity(self) -> None:
        # Caller input isolation and shared alias preservation at limit 2 and soft limit 1
        shared: t.Dict[str, t.Any] = {"k": "v"}
        res_list = decode(
            {"a": shared, "alias": shared, "[a]": 7},
            DecodeOptions(strict_merge=False, list_limit=2),
        )
        assert res_list == {"a": [{"k": "v"}, 7], "alias": {"k": "v"}}
        assert type(res_list["a"]) is list
        assert res_list["a"][0] is res_list["alias"]
        assert res_list["a"][0] is not shared
        assert shared == {"k": "v"}

        res_soft = decode(
            {"a": shared, "alias": shared, "[a]": 7},
            DecodeOptions(strict_merge=False, list_limit=1),
        )
        assert res_soft == {"a": {"0": {"k": "v"}, "1": 7}, "alias": {"k": "v"}}
        assert isinstance(res_soft["a"], OverflowDict)
        assert res_soft["a"]["0"] is res_soft["alias"]
        assert res_soft["a"]["0"] is not shared

        # Strict limit enforcement rejects immediately
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                {"a": shared, "[a]": 7},
                DecodeOptions(strict_merge=False, list_limit=1, raise_on_limit_exceeded=True),
            )

        # Self-cycle identity preserved under both list and soft OverflowDict outcomes
        cyclic: t.Dict[str, t.Any] = {}
        cyclic["self"] = cyclic
        cyc_list = decode({"a": cyclic, "[a]": 7}, DecodeOptions(strict_merge=False, list_limit=2))
        assert cyc_list["a"][1] == 7
        assert cyc_list["a"][0] is not cyclic
        assert cyc_list["a"][0]["self"] is cyc_list["a"][0]

        cyc_soft = decode({"a": cyclic, "[a]": 7}, DecodeOptions(strict_merge=False, list_limit=1))
        assert isinstance(cyc_soft["a"], OverflowDict)
        assert cyc_soft["a"]["1"] == 7
        assert cyc_soft["a"]["0"] is not cyclic
        assert cyc_soft["a"]["0"]["self"] is cyc_soft["a"]["0"]

        # Third merge into both plain list and soft OverflowDict
        assert decode(
            {"a": {"k": "v"}, "[a]": 7, "a[2]": 8},
            DecodeOptions(strict_merge=False, list_limit=3),
        ) == {"a": [{"k": "v"}, 7, 8]}
        assert decode(
            {"a": {"k": "v"}, "[a]": 7, "a[2]": 8},
            DecodeOptions(strict_merge=False, list_limit=1),
        ) == {"a": {"0": {"k": "v"}, "1": 7, "2": 8}}
