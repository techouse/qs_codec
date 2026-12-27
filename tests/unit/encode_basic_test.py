"""Encoding entry points, primitive values, nested mappings and key spelling."""

import math
import typing as t
from collections import UserDict
from datetime import datetime
from decimal import Decimal
from enum import Enum
from urllib.parse import quote

import pytest

from qs_codec import EncodeOptions, Format, ListFormat, dumps, encode
from qs_codec.models.undefined import Undefined

from .encode_helpers import decimal_encoder, options_with_encoder


class TestEncode:
    """Check how root inputs, keys and scalar values are written."""

    @pytest.mark.parametrize(
        "decoded, encoded",
        [
            ({"a": "b"}, "a=b"),
            ({"a": 1}, "a=1"),
            ({"a": 1, "b": 2}, "a=1&b=2"),
            ({"a": "A_Z"}, "a=A_Z"),
            ({"a": "€"}, "a=%E2%82%AC"),
            ({"a": ""}, "a=%EE%80%80"),
            ({"a": "א"}, "a=%D7%90"),
            ({"a": "𐐷"}, "a=%F0%90%90%B7"),
        ],
    )
    def test_encodes_a_query_string_dict(self, decoded: t.Mapping, encoded: str) -> None:
        assert encode(decoded) == encoded

    def test_encodes_root_non_dict_mapping(self) -> None:
        assert encode(UserDict({"a": "b"})) == "a=b"

    @pytest.mark.parametrize(
        "decoded, encoded",
        [
            ({"a": "b"}, "a=b"),
            ({"a": 1}, "a=1"),
            ({"a": 1, "b": 2}, "a=1&b=2"),
            ({"a": "A_Z"}, "a=A_Z"),
            ({"a": "€"}, "a=%E2%82%AC"),
            ({"a": ""}, "a=%EE%80%80"),
            ({"a": "א"}, "a=%D7%90"),
            ({"a": "𐐷"}, "a=%F0%90%90%B7"),
        ],
    )
    def test_dumps_alias(self, decoded: t.Mapping, encoded: str) -> None:
        assert dumps(decoded) == encoded

    @pytest.mark.parametrize(
        "decoded, encoded",
        [
            ([1234], "0=1234"),
            (["lorem", 1234, "ipsum"], "0=lorem&1=1234&2=ipsum"),
        ],
    )
    def test_encodes_a_list(self, decoded: t.Any, encoded: str) -> None:
        assert encode(decoded) == encoded

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({}, None, "", id="empty-dict"),
            pytest.param(None, None, "", id="none-default"),
            pytest.param(None, EncodeOptions(strict_null_handling=True), "", id="none-strict-null"),
            pytest.param(False, None, "", id="false"),
            pytest.param(0, None, "", id="zero"),
        ],
    )
    def test_encodes_falsy_values(self, data: t.Any, options: t.Optional[EncodeOptions], expected: str) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    _PI: Decimal = Decimal(math.pi)

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(_PI, None, "", id="decimal-root"),
            pytest.param([_PI], None, f"0=3.141592653589793115997963468544185161590576171875", id="list-decimal"),
            pytest.param(
                [_PI],
                options_with_encoder(decimal_encoder),
                f"0=3.141592653589793115997963468544185161590576171875n",
                id="list-decimal-with-n",
            ),
            pytest.param({"a": _PI}, None, f"a=3.141592653589793115997963468544185161590576171875", id="dict-decimal"),
            pytest.param(
                {"a": _PI},
                options_with_encoder(decimal_encoder),
                f"a=3.141592653589793115997963468544185161590576171875n",
                id="dict-decimal-with-n",
            ),
            pytest.param(
                {"a": [_PI]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                f"a[]=3.141592653589793115997963468544185161590576171875",
                id="brackets-list-decimal",
            ),
            pytest.param(
                {"a": [_PI]},
                options_with_encoder(
                    decimal_encoder,
                    encode_values_only=True,
                    list_format=ListFormat.BRACKETS,
                ),
                f"a[]=3.141592653589793115997963468544185161590576171875n",
                id="brackets-list-decimal-with-n",
            ),
        ],
    )
    def test_encodes_decimal(self, data: t.Any, options: t.Optional[EncodeOptions], expected: str) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"name.obj": {"first": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=False, encode_dot_in_keys=False),
                "name.obj%5Bfirst%5D=John&name.obj%5Blast%5D=Doe",
                id="no-dots-no-encode-dot",
            ),
            pytest.param(
                {"name.obj": {"first": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=False),
                "name.obj.first=John&name.obj.last=Doe",
                id="allow-dots-no-encode-dot",
            ),
            pytest.param(
                {"name.obj": {"first": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=False, encode_dot_in_keys=True),
                "name%252Eobj%5Bfirst%5D=John&name%252Eobj%5Blast%5D=Doe",
                id="no-dots-encode-dot",
            ),
            pytest.param(
                {"name.obj": {"first": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=True),
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                id="allow-dots-encode-dot",
            ),
            pytest.param(
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=False),
                "name.obj.subobject.first.godly.name=John&name.obj.subobject.last=Doe",
                id="subobj-allow-dots-no-encode-dot",
            ),
            pytest.param(
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=False, encode_dot_in_keys=True),
                "name%252Eobj%252Esubobject%5Bfirst.godly.name%5D=John&name%252Eobj%252Esubobject%5Blast%5D=Doe",
                id="subobj-no-dots-encode-dot",
            ),
            pytest.param(
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=True),
                "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&name%252Eobj%252Esubobject.last=Doe",
                id="subobj-allow-dots-encode-dot",
            ),
        ],
    )
    def test_encodes_dot_in_key_of_dict_when_encode_dot_in_keys_and_allow_dots_is_provided(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a.b": "x"}, EncodeOptions(allow_dots=True, encode_dot_in_keys=True), "a%252Eb=x", id="dots"),
            pytest.param(
                {"a.b": "x"}, EncodeOptions(allow_dots=False, encode_dot_in_keys=True), "a%252Eb=x", id="brackets"
            ),
            pytest.param(
                {"a.b": "x"},
                EncodeOptions(encode_dot_in_keys=True, encode_values_only=True),
                "a%2Eb=x",
                id="values-only",
            ),
            pytest.param(
                {"a.b": "x"}, EncodeOptions(encode_dot_in_keys=True, encode=False), "a%2Eb=x", id="no-encoding"
            ),
            pytest.param(
                {"a.b": None},
                EncodeOptions(encode_dot_in_keys=True, strict_null_handling=True),
                "a%252Eb",
                id="strict-null",
            ),
            pytest.param(
                {"a.b": "x", "c.d": "y"},
                EncodeOptions(encode_dot_in_keys=True),
                "a%252Eb=x&c%252Ed=y",
                id="multiple-root-keys",
            ),
            pytest.param(
                {"a.b": {"c": "d"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=True),
                "a%252Eb.c=d",
                id="structural-dot",
            ),
        ],
    )
    def test_encodes_literal_dots_in_root_keys(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_encodes_dot_in_key_of_dict_and_automatically_set_allow_dots_to_true_when_encode_dot_in_keys_is_true_and_allow_dots_in_undefined(
        self,
    ):
        assert (
            encode(
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                options=EncodeOptions(encode_dot_in_keys=True),
            )
            == "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&name%252Eobj%252Esubobject.last=Doe"
        )

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"name.obj": {"first": "John", "last": "Doe"}},
                EncodeOptions(encode_dot_in_keys=True, allow_dots=True, encode_values_only=True),
                "name%2Eobj.first=John&name%2Eobj.last=Doe",
                id="encode-dot-only-values-simple",
            ),
            pytest.param(
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=True, encode_values_only=True),
                "name%2Eobj%2Esubobject.first%2Egodly%2Ename=John&name%2Eobj%2Esubobject.last=Doe",
                id="encode-dot-only-values-nested",
            ),
        ],
    )
    def test_should_encode_dot_in_key_of_dict_when_encode_dot_in_keys_and_allow_dots_is_provided_and_nothing_else_when_encode_values_only_is_provided(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_adds_query_prefix(self) -> None:
        assert encode({"a": "b"}, options=EncodeOptions(add_query_prefix=True)) == "?a=b"

    def test_with_query_prefix_outputs_blank_string_given_an_empty_dict(self) -> None:
        assert encode({}, options=EncodeOptions(add_query_prefix=True)) == ""

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": {"b": {"c": None}}}, None, "a%5Bb%5D%5Bc%5D=", id="nested-null-default"),
            pytest.param(
                {"a": {"b": {"c": None}}},
                EncodeOptions(strict_null_handling=True),
                "a%5Bb%5D%5Bc%5D",
                id="nested-null-strict",
            ),
            pytest.param({"a": {"b": {"c": False}}}, None, "a%5Bb%5D%5Bc%5D=false", id="nested-false-default"),
        ],
    )
    def test_encodes_nested_falsy_values(
        self, data: t.Mapping[str, t.Any], options: t.Optional[EncodeOptions], expected: str
    ) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": {"b": "c"}}, "a%5Bb%5D=c", id="one-level-nested"),
            pytest.param({"a": {"b": {"c": {"d": "e"}}}}, "a%5Bb%5D%5Bc%5D%5Bd%5D=e", id="multi-level-nested"),
        ],
    )
    def test_encodes_a_nested_dict(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": {"b": "c"}}, EncodeOptions(allow_dots=True), "a.b=c", id="one-level-dots"),
            pytest.param(
                {"a": {"b": {"c": {"d": "e"}}}}, EncodeOptions(allow_dots=True), "a.b.c.d=e", id="multi-level-dots"
            ),
        ],
    )
    def test_encodes_a_nested_dict_with_dots_notation(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_encodes_a_complicated_map(self) -> None:
        assert encode({"a": {"b": "c", "d": "e"}}) == "a%5Bb%5D=c&a%5Bd%5D=e"

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": ""}, None, "a=", id="empty-string"),
            pytest.param({"a": None}, EncodeOptions(strict_null_handling=True), "a", id="none-strict-null"),
            pytest.param(
                {"a b": None},
                EncodeOptions(strict_null_handling=True, format=Format.RFC1738),
                "a+b",
                id="none-strict-null-rfc1738-space",
            ),
            pytest.param({"a": "", "b": ""}, None, "a=&b=", id="multiple-empty"),
            pytest.param(
                {"a": None, "b": ""},
                EncodeOptions(strict_null_handling=True),
                "a&b=",
                id="none-and-empty-strict",
            ),
            pytest.param({"a": {"b": ""}}, None, "a%5Bb%5D=", id="nested-empty"),
            pytest.param(
                {"a": {"b": None}},
                EncodeOptions(strict_null_handling=True),
                "a%5Bb%5D",
                id="nested-none-strict",
            ),
            pytest.param(
                {"a": {"b": None}},
                EncodeOptions(strict_null_handling=False),
                "a%5Bb%5D=",
                id="nested-none-default",
            ),
        ],
    )
    def test_encodes_an_empty_value(
        self, data: t.Mapping[str, t.Any], options: t.Optional[EncodeOptions], expected: str
    ) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    def test_encodes_a_null_map(self) -> None:
        obj: t.Dict[str, str] = dict()
        obj["a"] = "b"
        assert encode(obj) == "a=b"

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param(None, "", id="none-input"),
            pytest.param(False, "", id="false-input"),
            pytest.param("", "", id="empty-string-input"),
        ],
    )
    def test_returns_an_empty_string_for_invalid_input(self, data: t.Any, expected: str) -> None:
        assert encode(data) == expected

    def test_encodes_a_map_with_a_null_map_as_a_child(self) -> None:
        obj: t.Dict[str, t.Dict[str, str]] = {"a": {}}
        obj["a"]["b"] = "c"
        assert encode(obj) == "a%5Bb%5D=c"

    def test_url_encodes_values(self) -> None:
        assert encode({"a": "b c"}) == "a=b%20c"

    def test_encodes_a_date(self) -> None:
        now: datetime = datetime.now()
        assert encode({"a": now}) == f"a={quote(now.isoformat())}"

    def test_encodes_the_weird_map_from_qs(self) -> None:
        assert (
            encode({"my weird field": "~q1!2\"'w$5&7/z8)?"}) == "my%20weird%20field=~q1%212%22%27w%245%267%2Fz8%29%3F"
        )

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": True}, "a=true", id="top-level-true"),
            pytest.param({"a": {"b": True}}, "a%5Bb%5D=true", id="nested-true"),
            pytest.param({"b": False}, "b=false", id="top-level-false"),
            pytest.param({"b": {"c": False}}, "b%5Bc%5D=false", id="nested-false"),
            pytest.param({"a": {"b": [True, False]}}, "a%5Bb%5D%5B0%5D=true&a%5Bb%5D%5B1%5D=false", id="list-boolean"),
            pytest.param(
                {"a": {"b": [True, False, None, True]}},
                "a%5Bb%5D%5B0%5D=true&a%5Bb%5D%5B1%5D=false&a%5Bb%5D%5B2%5D=&a%5Bb%5D%5B3%5D=true",
                id="list-boolean-with-null",
            ),
        ],
    )
    def test_encodes_boolean_values(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": b"test"}, "a=test", id="bytes-top-level"),
            pytest.param({"a": {"b": b"test"}}, "a%5Bb%5D=test", id="bytes-nested"),
        ],
    )
    def test_encodes_bytes_values(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    def test_encodes_a_map_using_an_alternative_delimiter(self) -> None:
        assert encode({"a": "b", "c": "d"}, options=EncodeOptions(delimiter=";")) == "a=b;c=d"

    def test_encodes_url(self) -> None:
        assert (
            encode(
                {"url": "https://example.com?foo=bar&baz=qux"},
                options=EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
            )
            == "url=https%3A%2F%2Fexample.com%3Ffoo%3Dbar%26baz%3Dqux"
        )

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {
                    "filters": {
                        r"$or": [
                            {"date": {r"$eq": "2020-01-01"}},
                            {"date": {r"$eq": "2020-01-02"}},
                        ],
                        "author": {"name": {r"$eq": "John doe"}},
                    },
                },
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS),
                r"filters[$or][][date][$eq]=2020-01-01&filters[$or][][date][$eq]=2020-01-02&filters[author][name][$eq]=John doe",
                id="spatie-dict-no-encode",
            ),
            pytest.param(
                {
                    "filters": {
                        r"$or": [
                            {"date": {r"$eq": "2020-01-01"}},
                            {"date": {r"$eq": "2020-01-02"}},
                        ],
                        "author": {"name": {r"$eq": "John doe"}},
                    },
                },
                EncodeOptions(list_format=ListFormat.BRACKETS),
                "filters%5B%24or%5D%5B%5D%5Bdate%5D%5B%24eq%5D=2020-01-01&filters%5B%24or%5D%5B%5D%5Bdate%5D%5B%24eq%5D=2020-01-02&filters%5Bauthor%5D%5Bname%5D%5B%24eq%5D=John%20doe",
                id="spatie-dict-encode",
            ),
        ],
    )
    def test_encodes_spatie_dict(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected


class TestEncodesEmptyKeys:
    @pytest.mark.parametrize(
        "with_empty_keys, indices, brackets, repeat",
        [
            ({}, "", "", ""),
            ({}, "", "", ""),
            ({"": ""}, "=", "=", "="),
            ({"": ""}, "=", "=", "="),
            ({"": ["", ""]}, "[0]=&[1]=", "[]=&[]=", "=&="),
            ({"": ["", ""]}, "[0]=&[1]=", "[]=&[]=", "=&="),
            ({"": ""}, "=", "=", "="),
            ({"": ""}, "=", "=", "="),
            ({"": ""}, "=", "=", "="),
            ({"": ["", "", ""]}, "[0]=&[1]=&[2]=", "[]=&[]=&[]=", "=&=&="),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": "a"}, "=a", "=a", "=a"),
            ({"a": "=a"}, "a==a", "a==a", "a==a"),
            ({"": "", "a": ["b"]}, "=&a[0]=b", "=&a[]=b", "=&a=b"),
            ({"": "", "a": ["b", "c", "d"]}, "=&a[0]=b&a[1]=c&a[2]=d", "=&a[]=b&a[]=c&a[]=d", "=&a=b&a=c&a=d"),
            ({"": ["a", "b"]}, "[0]=a&[1]=b", "[]=a&[]=b", "=a&=b"),
            ({"": "a", "foo": "b"}, "=a&foo=b", "=a&foo=b", "=a&foo=b"),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": "", "a": ["b", "c"]}, "=&a[0]=b&a[1]=c", "=&a[]=b&a[]=c", "=&a=b&a=c"),
            ({"": ["a", "b"], " ": ["1"]}, "[0]=a&[1]=b& [0]=1", "[]=a&[]=b& []=1", "=a&=b& =1"),
            ({"": ["a", "b"], "a": ["1", "2"]}, "[0]=a&[1]=b&a[0]=1&a[1]=2", "[]=a&[]=b&a[]=1&a[]=2", "=a&=b&a=1&a=2"),
            ({"": {"deep": ["a", "2"]}}, "[deep][0]=a&[deep][1]=2", "[deep][]=a&[deep][]=2", "[deep]=a&[deep]=2"),
            ({"": ["a", "b"]}, "[0]=a&[1]=b", "[]=a&[]=b", "=a&=b"),
        ],
    )
    def test_encodes_a_dict_with_empty_string_keys(
        self, with_empty_keys: t.Mapping[str, t.Any], indices: str, brackets: str, repeat: str
    ) -> None:
        assert encode(with_empty_keys, options=EncodeOptions(encode=False)) == indices
        assert encode(with_empty_keys, options=EncodeOptions(encode=False, list_format=ListFormat.INDICES)) == indices
        assert encode(with_empty_keys, options=EncodeOptions(encode=False, list_format=ListFormat.BRACKETS)) == brackets
        assert encode(with_empty_keys, options=EncodeOptions(encode=False, list_format=ListFormat.REPEAT)) == repeat

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"": {"": [2, 3]}}, EncodeOptions(encode=False), "[][0]=2&[][1]=3", id="default-empty-keys"),
            pytest.param(
                {"": {"": [2, 3], "a": 2}},
                EncodeOptions(encode=False),
                "[][0]=2&[][1]=3&[a]=2",
                id="default-empty-keys-with-extra",
            ),
            pytest.param(
                {"": {"": [2, 3]}},
                EncodeOptions(encode=False, list_format=ListFormat.INDICES),
                "[][0]=2&[][1]=3",
                id="indices-empty-keys",
            ),
            pytest.param(
                {"": {"": [2, 3], "a": 2}},
                EncodeOptions(encode=False, list_format=ListFormat.INDICES),
                "[][0]=2&[][1]=3&[a]=2",
                id="indices-empty-keys-with-extra",
            ),
        ],
    )
    def test_edge_case_with_map_lists(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected


class TestEncodeNonStrings:
    def test_encodes_a_null_value(self) -> None:
        assert encode({"a": None}) == "a="

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": True}, "a=true", id="true-value"),
            pytest.param({"a": False}, "a=false", id="false-value"),
        ],
    )
    def test_encodes_a_boolean_value(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": 0}, "a=0", id="integer-zero"),
            pytest.param({"a": 1}, "a=1", id="integer-one"),
            pytest.param({"a": 1.1}, "a=1.1", id="float"),
        ],
    )
    def test_encodes_a_number_value(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    def test_encodes_a_buffer_value(self) -> None:
        assert encode({"a": b"test"}) == "a=test"

    def test_encodes_a_date_value(self) -> None:
        now: datetime = datetime.now()
        assert encode({"a": now}) == f"a={now.isoformat().replace(':', '%3A')}"

    def test_encodes_a_decimal(self) -> None:
        assert encode({"a": Decimal("1.23456")}) == "a=1.23456"

    def test_encodes_a_list_value(self) -> None:
        assert encode({"a": [1, 2, 3]}) == "a%5B0%5D=1&a%5B1%5D=2&a%5B2%5D=3"

    def test_encodes_a_map_value(self) -> None:
        assert encode({"a": {"b": "c"}}) == "a%5Bb%5D=c"

    def test_encodes_a_map_with_a_null_map_as_a_child(self) -> None:
        obj: t.Mapping[str, t.Any] = {"a": {}}
        obj["a"]["b"] = "c"
        assert encode(obj) == "a%5Bb%5D=c"

    def test_encodes_a_map_with_an_enum_as_a_child(self) -> None:
        class DummyEnum(Enum):
            lorem = "lorem"
            ipsum = "ipsum"
            dolor = "dolor"

            def __str__(self):
                return self.value

        assert (
            encode({"a": DummyEnum.lorem, "b": "foo", "c": 1, "d": 1.234, "e": True})
            == "a=lorem&b=foo&c=1&d=1.234&e=true"
        )

    def test_does_not_encode_undefined(self) -> None:
        assert encode({"a": Undefined()}) == ""

    def test_encodes_non_string_keys(self) -> None:
        assert (
            encode(
                {"a": "b", False: {}, True: "c"},
                options=EncodeOptions(
                    filter=t.cast(t.Sequence[t.Union[str, int]], ["a", False, True, None]),
                    allow_dots=True,
                    encode_dot_in_keys=True,
                ),
            )
            == "a=b&True=c"  # an empty dict writes nothing, under any key
        )
