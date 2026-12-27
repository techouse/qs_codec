"""Regression tests for encoder mistakes that reviews of other ``qs`` ports found.

Expected outputs are those of Node ``qs`` 6.17.2, except for a mapping in a comma list, which is an empty item here
(Node writes ``[object Object]``).
"""

import typing as t
from datetime import datetime

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode

_COMMA = ListFormat.COMMA


def _comma(**kwargs: t.Any) -> EncodeOptions:
    return EncodeOptions(list_format=_COMMA, **kwargs)


class TestFilterReplacementOfACommaValueIsEncoded:
    @pytest.mark.parametrize(
        "options,expected",
        [
            ({}, "a=new%20value%26b%3Devil"),
            ({"format": Format.RFC1738}, "a=new+value%26b%3Devil"),
            # values-only mode writes what the filter returns for the joined text as it is, as Node does
            ({"encode_values_only": True}, "a=new value&b=evil"),
        ],
    )
    def test_the_replacement_does_not_pass_as_encoded_text(self, options: t.Dict[str, t.Any], expected: str) -> None:
        def replace_strings(_prefix: str, value: t.Any) -> t.Any:
            return "new value&b=evil" if isinstance(value, str) else value

        assert encode({"a": ["x", "y"]}, _comma(filter=replace_strings, **options)) == expected


class TestNestedCommaLists:
    @pytest.mark.parametrize(
        "options,expected",
        [
            ({}, "a=x%2Cy,z"),
            ({"encode_values_only": True}, "a=x%2Cy,z"),
            ({"encode": False}, "a=x,y,z"),
        ],
    )
    def test_nested_list_is_one_item(self, options: t.Dict[str, t.Any], expected: str) -> None:
        assert encode({"a": [["x", "y"], "z"]}, _comma(**options)) == expected

    def test_cycle_is_an_empty_entry(self) -> None:
        cyclic: t.List[t.Any] = ["q"]
        cyclic.append(cyclic)

        assert encode({"a": [cyclic, "z"]}, _comma()) == "a=q%2C,z"
        assert encode({"a": cyclic}, _comma(encode=False)) == "a=q,q,"

    def test_nesting_is_not_limited_by_recursion(self) -> None:
        nested: t.List[t.Any] = ["x"]
        for _ in range(100_000):
            nested = [nested]

        assert encode({"a": [nested, "z"]}, _comma()) == "a=x,z"

    @pytest.mark.parametrize(
        "item,expected",
        [
            (["x", b"y", True, 1.0, None], "a=x%2Cy%2Ctrue%2C1%2C"),
            ([{"k": "v"}, "x"], "a=%2Cx"),
        ],
    )
    def test_nested_leaves_are_written_as_they_are_on_their_own(self, item: t.List[t.Any], expected: str) -> None:
        assert encode({"a": [item]}, _comma()) == expected


class TestCustomEncoderSeesCommaItems:
    @pytest.mark.parametrize("encode_values_only", [False, True])
    def test_items_keep_their_type_and_identity(self, encode_values_only: bool) -> None:
        nested = ["n", 2]
        pair = ("p", "q")
        seen: t.List[t.Any] = []

        def encoder(value: t.Any, _charset: t.Optional[Charset], _format: t.Optional[Format]) -> str:
            if value != "a":
                seen.append(value)
            return "."

        options = _comma(encode_values_only=encode_values_only)
        options.encoder = encoder
        encode({"a": [1, True, None, "s", nested, pair]}, options)

        assert [type(value) for value in seen] == [int, bool, str, list, tuple]
        assert seen[3] is nested
        assert seen[4] is pair

    def test_nested_dates_are_serialized_before_the_encoder_without_touching_the_input(self) -> None:
        unchanged = ["u"]
        dated: t.List[t.Any] = [datetime(2020, 1, 2), unchanged]
        seen: t.List[t.Any] = []

        def encoder(value: t.Any, _charset: t.Optional[Charset], _format: t.Optional[Format]) -> str:
            if value != "a":
                seen.append(value)
            return "."

        options = _comma()
        options.encoder = encoder
        encode({"a": [dated]}, options)

        assert seen == [["2020-01-02T00:00:00", ["u"]]]
        assert seen[0][1] is unchanged
        assert dated == [datetime(2020, 1, 2), ["u"]]

    def test_nested_date_that_serializes_to_none_is_empty(self) -> None:
        options = _comma(serialize_date=lambda _date: None, encode=False)

        assert encode({"a": [[datetime(2020, 1, 2), "x"]]}, options) == "a=,x"


@pytest.mark.parametrize("list_format", list(ListFormat))
@pytest.mark.parametrize(
    "value,options",
    [
        ({}, {}),
        ({"a": []}, {}),
        ({"a": {}}, {}),
        ({"a": None}, {"skip_nulls": True}),
        ({"a": [None]}, {"skip_nulls": True}),
        ({"a": "b"}, {"filter": []}),
        ({"a": "b"}, {"filter": lambda k, v: v if k == "" else None, "skip_nulls": True}),
        (None, {}),
        ("x", {}),
    ],
)
@pytest.mark.parametrize("add_query_prefix", [False, True])
@pytest.mark.parametrize("charset_sentinel", [False, True])
def test_nothing_to_write_has_no_prefix_or_sentinel(
    value: t.Any,
    options: t.Dict[str, t.Any],
    list_format: ListFormat,
    add_query_prefix: bool,
    charset_sentinel: bool,
) -> None:
    encode_options = EncodeOptions(
        list_format=list_format,
        add_query_prefix=add_query_prefix,
        charset_sentinel=charset_sentinel,
        **options,
    )

    assert encode(value, encode_options) == ""
