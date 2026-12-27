"""Query parsing, aliases, delimiters, prefixes and scalar values."""

import re
import typing as t

import pytest

from qs_codec import DecodeOptions, decode, load, loads


class TestDecode:
    """Exercise the public string input forms and their defaults."""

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
