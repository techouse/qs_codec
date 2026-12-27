"""List formats, mixed containers, empty lists, nulls and comma round trips."""

import typing as t

import pytest

from qs_codec import EncodeOptions, ListFormat, encode
from qs_codec.models.undefined import Undefined


class TestEncode:
    """Exercise list formatting inside mappings and other lists."""

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": ["b", "c", "d"]},
                EncodeOptions(list_format=ListFormat.INDICES),
                "a%5B0%5D=b&a%5B1%5D=c&a%5B2%5D=d",
                id="list-indices",
            ),
            pytest.param(
                {"a": ["b", "c", "d"]},
                EncodeOptions(list_format=ListFormat.BRACKETS),
                "a%5B%5D=b&a%5B%5D=c&a%5B%5D=d",
                id="list-brackets",
            ),
            pytest.param(
                {"a": ["b", "c", "d"]}, EncodeOptions(list_format=ListFormat.COMMA), "a=b,c,d", id="list-comma"
            ),
            pytest.param(
                {"a": ["b", "c", "d"]},
                EncodeOptions(list_format=ListFormat.COMMA, comma_round_trip=True),
                "a=b,c,d",
                id="list-comma-round-trip",
            ),
            pytest.param({"a": ["b", "c", "d"]}, None, "a%5B0%5D=b&a%5B1%5D=c&a%5B2%5D=d", id="default-list-format"),
        ],
    )
    def test_encodes_a_list_value(
        self, data: t.Mapping[str, t.Any], options: t.Optional[EncodeOptions], expected: str
    ) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": "b", "c": None}, EncodeOptions(skip_nulls=True), "a=b", id="skip-nulls-simple"),
            pytest.param(
                {"a": {"b": "c", "d": None}},
                EncodeOptions(skip_nulls=True),
                "a%5Bb%5D=c",
                id="skip-nulls-nested",
            ),
            pytest.param({"a": ["b", "c", "d"]}, EncodeOptions(indices=False), "a=b&a=c&a=d", id="no-indices-list"),
            pytest.param({"a": [], "b": "zz"}, None, "b=zz", id="empty-list-default"),
            pytest.param(
                {"a": [], "b": "zz"},
                EncodeOptions(allow_empty_lists=False),
                "b=zz",
                id="empty-list-disallow-empty-lists",
            ),
            pytest.param(
                {"a": [], "b": "zz"},
                EncodeOptions(allow_empty_lists=True),
                "a[]&b=zz",
                id="empty-list-allow-empty-lists",
            ),
        ],
    )
    def test_omits_nulls_list_indices_and_empty_lists(
        self, data: t.Mapping[str, t.Any], options: t.Optional[EncodeOptions], expected: str
    ) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    def test_empty_list_with_strict_null_handling(self) -> None:
        assert (
            encode({"testEmptyList": []}, options=EncodeOptions(strict_null_handling=True, allow_empty_lists=True))
            == "testEmptyList[]"
        )

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[b][0]=c&a[b][1]=d",
                id="nested-list-indices",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[b][]=c&a[b][]=d",
                id="nested-list-brackets",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA),
                "a[b]=c,d",
                id="nested-list-comma",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(encode_values_only=True),
                "a[b][0]=c&a[b][1]=d",
                id="nested-list-default",
            ),
        ],
    )
    def test_encodes_a_nested_list_value(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=False, list_format=ListFormat.INDICES),
                "a[0]=,&a[1]=&a[2]=c,d%",
                id="no-encode-indices",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS),
                "a[]=,&a[]=&a[]=c,d%",
                id="no-encode-brackets",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=False, list_format=ListFormat.COMMA),
                "a=,,,c,d%",
                id="no-encode-comma",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=False, list_format=ListFormat.REPEAT),
                "a=,&a=&a=c,d%",
                id="no-encode-repeat",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=%2C&a[]=&a[]=c%2Cd%25",
                id="values-only-brackets",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=True, list_format=ListFormat.COMMA),
                "a=%2C,,c%2Cd%25",
                id="values-only-comma",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=True, list_format=ListFormat.REPEAT),
                "a=%2C&a=&a=c%2Cd%25",
                id="values-only-repeat",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=%2C&a[1]=&a[2]=c%2Cd%25",
                id="values-only-indices",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=False, list_format=ListFormat.BRACKETS),
                "a%5B%5D=%2C&a%5B%5D=&a%5B%5D=c%2Cd%25",
                id="all-brackets",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=False, list_format=ListFormat.COMMA),
                "a=%2C,,c%2Cd%25",
                id="all-comma",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=False, list_format=ListFormat.REPEAT),
                "a=%2C&a=&a=c%2Cd%25",
                id="all-repeat",
            ),
            pytest.param(
                {"a": [",", "", "c,d%"]},
                EncodeOptions(encode=True, encode_values_only=False, list_format=ListFormat.INDICES),
                "a%5B0%5D=%2C&a%5B1%5D=&a%5B2%5D=c%2Cd%25",
                id="all-indices",
            ),
        ],
    )
    def test_encodes_comma_and_empty_list_values(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.INDICES),
                "a.b[0]=c&a.b[1]=d",
                id="dots-indices",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a.b[]=c&a.b[]=d",
                id="dots-brackets",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.COMMA),
                "a.b=c,d",
                id="dots-comma",
            ),
            pytest.param(
                {"a": {"b": ["c", "d"]}},
                EncodeOptions(allow_dots=True, encode_values_only=True),
                "a.b[0]=c&a.b[1]=d",
                id="dots-default",
            ),
        ],
    )
    def test_encodes_a_nested_list_value_with_dots_notation(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0][b]=c",
                id="dict-inside-list-indices",
            ),
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a[b]=c",
                id="dict-inside-list-repeat",
            ),
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[][b]=c",
                id="dict-inside-list-brackets",
            ),
            pytest.param(
                {"a": [{"b": "c"}]}, EncodeOptions(encode_values_only=True), "a[0][b]=c", id="dict-inside-list-default"
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0][b][c][0]=1",
                id="nested-dict-list-indices",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a[b][c]=1",
                id="nested-dict-list-repeat",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[][b][c][]=1",
                id="nested-dict-list-brackets",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(encode_values_only=True),
                "a[0][b][c][0]=1",
                id="nested-dict-list-default",
            ),
        ],
    )
    def test_encodes_a_dict_inside_a_list(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [{"b": 1}, 2, 3]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0][b]=1&a[1]=2&a[2]=3",
                id="mixed-indices",
            ),
            pytest.param(
                {"a": [{"b": 1}, 2, 3]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[][b]=1&a[]=2&a[]=3",
                id="mixed-brackets",
            ),
            pytest.param(
                {"a": [{"b": 1}, 2, 3]},
                EncodeOptions(encode_values_only=True),
                "a[0][b]=1&a[1]=2&a[2]=3",
                id="mixed-default",
            ),
        ],
    )
    def test_encodes_a_list_with_mixed_maps_and_primitives(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0].b=c",
                id="dots-indices-list-map",
            ),
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[].b=c",
                id="dots-brackets-list-map",
            ),
            pytest.param(
                {"a": [{"b": "c"}]},
                EncodeOptions(allow_dots=True, encode_values_only=True),
                "a[0].b=c",
                id="dots-default-list-map",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0].b.c[0]=1",
                id="dots-indices-nested",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(allow_dots=True, encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[].b.c[]=1",
                id="dots-brackets-nested",
            ),
            pytest.param(
                {"a": [{"b": {"c": [1]}}]},
                EncodeOptions(allow_dots=True, encode_values_only=True),
                "a[0].b.c[0]=1",
                id="dots-default-nested",
            ),
        ],
    )
    def test_encodes_a_map_inside_a_list_with_dots_notation(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_does_not_omit_map_keys_when_indices_is_false(self) -> None:
        assert encode({"a": [{"b": "c"}]}, options=EncodeOptions(indices=False)) == "a%5Bb%5D=c"

    def test_uses_indices_notation_for_lists_when_indices_is_true(self) -> None:
        assert encode({"a": ["b", "c"]}, options=EncodeOptions(indices=True)) == "a%5B0%5D=b&a%5B1%5D=c"

    def test_uses_indices_notation_for_lists_when_no_list_format_is_specified(self) -> None:
        assert encode({"a": ["b", "c"]}) == "a%5B0%5D=b&a%5B1%5D=c"

    def test_uses_indices_notation_for_lists_when_list_format_is_indices(self) -> None:
        assert (
            encode({"a": ["b", "c"]}, options=EncodeOptions(list_format=ListFormat.INDICES)) == "a%5B0%5D=b&a%5B1%5D=c"
        )

    def test_uses_repeat_notation_for_lists_when_list_format_is_repeat(self) -> None:
        assert encode({"a": ["b", "c"]}, options=EncodeOptions(list_format=ListFormat.REPEAT)) == "a=b&a=c"

    def test_uses_brackets_notation_for_lists_when_list_format_is_brackets(self) -> None:
        assert (
            encode({"a": ["b", "c"]}, options=EncodeOptions(list_format=ListFormat.BRACKETS)) == "a%5B%5D=b&a%5B%5D=c"
        )

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            # object without list
            pytest.param(
                {"a": {"b": {"c": "d", "e": "f"}}}, EncodeOptions(encode=False), "a[b][c]=d&a[b][e]=f", id="obj-default"
            ),
            pytest.param(
                {"a": {"b": {"c": "d", "e": "f"}}},
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS),
                "a[b][c]=d&a[b][e]=f",
                id="obj-brackets",
            ),
            pytest.param(
                {"a": {"b": {"c": "d", "e": "f"}}},
                EncodeOptions(encode=False, list_format=ListFormat.INDICES),
                "a[b][c]=d&a[b][e]=f",
                id="obj-indices",
            ),
            pytest.param(
                {"a": {"b": {"c": "d", "e": "f"}}},
                EncodeOptions(encode=False, list_format=ListFormat.REPEAT),
                "a[b][c]=d&a[b][e]=f",
                id="obj-repeat",
            ),
            pytest.param(
                {"a": {"b": {"c": "d", "e": "f"}}},
                EncodeOptions(encode=False, list_format=ListFormat.COMMA),
                "a[b][c]=d&a[b][e]=f",
                id="obj-comma",
            ),
            # object with list
            pytest.param(
                {"a": {"b": [{"c": "d", "e": "f"}]}},
                EncodeOptions(encode=False),
                "a[b][0][c]=d&a[b][0][e]=f",
                id="with-list-default",
            ),
            pytest.param(
                {"a": {"b": [{"c": "d", "e": "f"}]}},
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS),
                "a[b][][c]=d&a[b][][e]=f",
                id="with-list-brackets",
            ),
            pytest.param(
                {"a": {"b": [{"c": "d", "e": "f"}]}},
                EncodeOptions(encode=False, list_format=ListFormat.INDICES),
                "a[b][0][c]=d&a[b][0][e]=f",
                id="with-list-indices",
            ),
            pytest.param(
                {"a": {"b": [{"c": "d", "e": "f"}]}},
                EncodeOptions(encode=False, list_format=ListFormat.REPEAT),
                "a[b][c]=d&a[b][e]=f",
                id="with-list-repeat",
            ),
        ],
    )
    def test_objects_inside_lists(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [None, "2", None, None, "1"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=&a[1]=2&a[2]=&a[3]=&a[4]=1",
                id="nulls-indices",
            ),
            pytest.param(
                {"a": [None, "2", None, None, "1"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=&a[]=2&a[]=&a[]=&a[]=1",
                id="nulls-brackets",
            ),
            pytest.param(
                {"a": [None, "2", None, None, "1"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a=&a=2&a=&a=&a=1",
                id="nulls-repeat",
            ),
            pytest.param(
                {"a": [None, {"b": [None, None, {"c": "1"}]}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=&a[1][b][0]=&a[1][b][1]=&a[1][b][2][c]=1",
                id="nested-b-null-indices",
            ),
            pytest.param(
                {"a": [None, {"b": [None, None, {"c": "1"}]}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=&a[][b][]=&a[][b][]=&a[][b][][c]=1",
                id="nested-b-null-brackets",
            ),
            pytest.param(
                {"a": [None, {"b": [None, None, {"c": "1"}]}]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a=&a[b]=&a[b]=&a[b][c]=1",
                id="nested-b-null-repeat",
            ),
            pytest.param(
                {"a": [None, [None, [None, None, {"c": "1"}]]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=&a[1][0]=&a[1][1][0]=&a[1][1][1]=&a[1][1][2][c]=1",
                id="deep-nested-indices",
            ),
            pytest.param(
                {"a": [None, [None, [None, None, {"c": "1"}]]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=&a[][]=&a[][][]=&a[][][]=&a[][][][c]=1",
                id="deep-nested-brackets",
            ),
            pytest.param(
                {"a": [None, [None, [None, None, {"c": "1"}]]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a=&a=&a=&a=&a[c]=1",
                id="deep-nested-repeat",
            ),
        ],
    )
    def test_encodes_lists_with_nulls(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected


class TestEncodesAListValueWithOneItemVsMultipleItems:

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "c"},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a=c",
                id="values-only-indices",
            ),
            pytest.param(
                {"a": "c"},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a=c",
                id="values-only-brackets",
            ),
            pytest.param(
                {"a": "c"},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA),
                "a=c",
                id="values-only-comma",
            ),
            pytest.param({"a": "c"}, EncodeOptions(encode_values_only=True), "a=c", id="values-only-default"),
        ],
    )
    def test_non_list_item(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": ["c"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=c",
                id="single-item-indices",
            ),
            pytest.param(
                {"a": ["c"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=c",
                id="single-item-brackets",
            ),
            pytest.param(
                {"a": ["c"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA),
                "a=c",
                id="single-item-comma",
            ),
            pytest.param(
                {"a": ["c"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA, comma_round_trip=True),
                "a[]=c",
                id="single-item-comma-roundtrip",
            ),
            pytest.param({"a": ["c"]}, EncodeOptions(encode_values_only=True), "a[0]=c", id="single-item-default"),
        ],
    )
    def test_list_with_a_single_item(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": ["c", "d"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a[0]=c&a[1]=d",
                id="multiple-items-indices",
            ),
            pytest.param(
                {"a": ["c", "d"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a[]=c&a[]=d",
                id="multiple-items-brackets",
            ),
            pytest.param(
                {"a": ["c", "d"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA),
                "a=c,d",
                id="multiple-items-comma",
            ),
            pytest.param(
                {"a": ["c", "d"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA, comma_round_trip=True),
                "a=c,d",
                id="multiple-items-comma-roundtrip",
            ),
            pytest.param(
                {"a": ["c", "d"]}, EncodeOptions(encode_values_only=True), "a[0]=c&a[1]=d", id="multiple-items-default"
            ),
        ],
    )
    def test_list_with_multiple_items(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": ["c,d", "e"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA),
                "a=c%2Cd,e",
                id="values-only-comma-no-roundtrip",
            ),
            pytest.param(
                {"a": ["c,d", "e"]},
                EncodeOptions(list_format=ListFormat.COMMA),
                "a=c%2Cd,e",
                id="default-comma-no-roundtrip",
            ),
            pytest.param(
                {"a": ["c,d", "e"]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.COMMA, comma_round_trip=True),
                "a=c%2Cd,e",
                id="values-only-comma-roundtrip",
            ),
            pytest.param(
                {"a": ["c,d", "e"]},
                EncodeOptions(list_format=ListFormat.COMMA, comma_round_trip=True),
                "a=c%2Cd,e",
                id="default-comma-roundtrip",
            ),
        ],
    )
    def test_list_with_multiple_items_with_a_comma_inside(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": [None, "b"]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
                "a=,b",
                id="none-slot",
            ),
            pytest.param(
                {"a": [Undefined(), "b"]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
                "a=,b",
                id="undefined-slot",
            ),
            pytest.param(
                {"a": [None]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
                "a=",
                id="single-none",
            ),
            pytest.param(
                {"a": [None]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, strict_null_handling=True),
                "a",
                id="single-none-strict-null",
            ),
            pytest.param(
                {"a": [None]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, skip_nulls=True),
                "",
                id="single-none-skip-nulls",
            ),
        ],
    )
    def test_comma_values_only_nullish_entries_are_empty_slots(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected


class TestEncodesAListInDifferentListFormats:
    def test_default_parameters(self) -> None:
        assert encode({"a": [], "b": [None], "c": "c"}, options=EncodeOptions(encode=False)) == "b[0]=&c=c"

    @pytest.mark.parametrize(
        "options, expected",
        [
            pytest.param(EncodeOptions(encode=False), "b[0]=&c=c", id="default"),
            pytest.param(EncodeOptions(encode=False, list_format=ListFormat.INDICES), "b[0]=&c=c", id="indices"),
            pytest.param(EncodeOptions(encode=False, list_format=ListFormat.BRACKETS), "b[]=&c=c", id="brackets"),
            pytest.param(EncodeOptions(encode=False, list_format=ListFormat.REPEAT), "b=&c=c", id="repeat"),
            pytest.param(EncodeOptions(encode=False, list_format=ListFormat.COMMA), "b=&c=c", id="comma"),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.COMMA, comma_round_trip=True),
                "b[]=&c=c",
                id="comma-roundtrip",
            ),
        ],
    )
    def test_list_format_default(self, options: EncodeOptions, expected: str) -> None:
        data: t.Mapping[str, t.Any] = {"a": [], "b": [None], "c": "c"}
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "options, expected",
        [
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS, strict_null_handling=True),
                "b[]&c=c",
                id="brackets-strict-null",
            ),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.REPEAT, strict_null_handling=True),
                "b&c=c",
                id="repeat-strict-null",
            ),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.COMMA, strict_null_handling=True),
                "b&c=c",
                id="comma-strict-null",
            ),
            pytest.param(
                EncodeOptions(
                    encode=False, list_format=ListFormat.COMMA, strict_null_handling=True, comma_round_trip=True
                ),
                "b[]&c=c",
                id="comma-roundtrip-strict-null",
            ),
        ],
    )
    def test_with_strict_null_handling(self, options: EncodeOptions, expected: str) -> None:
        data: t.Mapping[str, t.Any] = {"a": [], "b": [None], "c": "c"}
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "options, expected",
        [
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.INDICES, skip_nulls=True),
                "c=c",
                id="indices-skip-nulls",
            ),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.BRACKETS, skip_nulls=True),
                "c=c",
                id="brackets-skip-nulls",
            ),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.REPEAT, skip_nulls=True),
                "c=c",
                id="repeat-skip-nulls",
            ),
            pytest.param(
                EncodeOptions(encode=False, list_format=ListFormat.COMMA, skip_nulls=True), "c=c", id="comma-skip-nulls"
            ),
        ],
    )
    def test_with_skip_nulls(self, options: EncodeOptions, expected: str) -> None:
        data: t.Mapping[str, t.Any] = {"a": [], "b": [None], "c": "c"}
        assert encode(data, options) == expected
