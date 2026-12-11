"""Floats are written like JavaScript ``String(x)``. Expected values come from Node (``String(x)`` and qs 6.17.1)."""

import functools
import typing as t
from collections import UserDict
from enum import Enum, IntEnum, IntFlag

import pytest

from qs_codec import EncodeOptions, ListFormat, encode
from qs_codec.utils.encode_utils import EncodeUtils
from qs_codec.utils.js_number import format_float, to_js_string


class TestFormatFloat:
    @pytest.mark.parametrize(
        "value, expected",
        [
            (1e7, "10000000"),
            (1e16, "10000000000000000"),
            (1e20, "100000000000000000000"),
            (1e21, "1e+21"),
            (-1e21, "-1e+21"),
            (1e100, "1e+100"),
            (1.5e300, "1.5e+300"),
            (1.7976931348623157e308, "1.7976931348623157e+308"),
            (12345678901234567890.0, "12345678901234567000"),
            (18446744073709551616.0, "18446744073709552000"),
            (1e-6, "0.000001"),
            (0.000001234, "0.000001234"),
            (1e-7, "1e-7"),
            (1.2345e-7, "1.2345e-7"),
            (-1.5e-7, "-1.5e-7"),
            (5e-324, "5e-324"),
            (2.0, "2"),
            (100.0, "100"),
            (0.1, "0.1"),
            (0.1 + 0.2, "0.30000000000000004"),
            (1 / 3, "0.3333333333333333"),
            (4.35, "4.35"),
            (123.456, "123.456"),
            (0.0, "0"),
            (-0.0, "0"),
            (float("nan"), "NaN"),
            (float("inf"), "Infinity"),
            (float("-inf"), "-Infinity"),
        ],
    )
    def test_formats_like_javascript(self, value: float, expected: str) -> None:
        assert format_float(value) == expected

    def test_formats_float_subclasses_by_value(self) -> None:
        class MyFloat(float):
            def __repr__(self) -> str:
                return "MyFloat()"

        assert format_float(MyFloat(1e20)) == "100000000000000000000"

    def test_ignores_float_subclass_arithmetic(self) -> None:
        class OddFloat(float):
            def __float__(self) -> float:
                return 1.0

            def __abs__(self) -> float:
                return 1.0

            def __lt__(self, other: object) -> bool:
                return True

        assert format_float(OddFloat(1e20)) == "100000000000000000000"

    def test_accepts_ints(self) -> None:
        assert format_float(5) == "5"
        assert format_float(-(10**21)) == "-1e+21"

    def test_to_js_string_only_changes_floats(self) -> None:
        assert to_js_string(1e20) == "100000000000000000000"
        assert to_js_string(10**20) == "100000000000000000000"
        assert to_js_string("1e20") == "1e20"


class TestEncodeFloats:
    @pytest.mark.parametrize(
        "value, encoded, unencoded",
        [
            (1e20, "a=100000000000000000000", "a=100000000000000000000"),
            (1e21, "a=1e%2B21", "a=1e+21"),
            (1.5e300, "a=1.5e%2B300", "a=1.5e+300"),
            (1e-6, "a=0.000001", "a=0.000001"),
            (1e-7, "a=1e-7", "a=1e-7"),
            (-1.5e-7, "a=-1.5e-7", "a=-1.5e-7"),
            (2.0, "a=2", "a=2"),
            (-0.0, "a=0", "a=0"),
            (float("nan"), "a=NaN", "a=NaN"),
            (float("-inf"), "a=-Infinity", "a=-Infinity"),
        ],
    )
    def test_encodes_like_qs(self, value: float, encoded: str, unencoded: str) -> None:
        assert encode({"a": value}) == encoded
        assert encode({"a": value}, EncodeOptions(encode=False)) == unencoded

    def test_encodes_nested_and_list_values_like_qs(self) -> None:
        data: t.Dict[str, t.Any] = {"a": {"b": 1e20}, "c": [1e-7, 2.5]}
        expected = "a[b]=100000000000000000000&c[0]=1e-7&c[1]=2.5"
        assert encode(data, EncodeOptions(encode=False)) == expected
        assert encode(data, EncodeOptions(encode_values_only=True)) == expected

    def test_encodes_comma_lists_like_qs(self) -> None:
        data = {"a": [1e20, 1e-7, 2.5]}
        assert (
            encode(data, EncodeOptions(list_format=ListFormat.COMMA, encode=False))
            == "a=100000000000000000000,1e-7,2.5"
        )
        assert encode(data, EncodeOptions(list_format=ListFormat.COMMA)) == "a=100000000000000000000%2C1e-7%2C2.5"

    def test_formats_float_keys_like_javascript_property_keys(self) -> None:
        # JavaScript turns a numeric property key into String(key): { a: { [1e20]: 'x', [2.5]: 'y' } }.
        # (Top-level keys must be strings; other top-level keys are skipped.)
        assert (
            encode({"a": {1e20: "x", 2.5: "y"}}, EncodeOptions(encode=False)) == "a[100000000000000000000]=x&a[2.5]=y"
        )

    def test_writes_number_enum_members_as_numbers(self) -> None:
        class Amount(float, Enum):
            WHOLE = 2.0
            BIG = 1e20

        assert to_js_string(Amount.WHOLE) == "2"
        assert to_js_string(Amount.BIG) == "100000000000000000000"
        # The single-key chain fast path, the generic traversal, UserDict chains, comma lists and keys agree.
        assert encode({"a": {"b": Amount.WHOLE}}, EncodeOptions(encode=False)) == "a[b]=2"
        assert encode({"a": {"b": Amount.WHOLE, "c": 1}}, EncodeOptions(encode=False)) == "a[b]=2&a[c]=1"
        assert encode({"a": UserDict({"b": Amount.WHOLE})}) == "a%5Bb%5D=2"
        assert (
            encode({"a": [Amount.WHOLE, Amount.BIG]}, EncodeOptions(list_format=ListFormat.COMMA, encode=False))
            == "a=2,100000000000000000000"
        )
        assert encode({"a": {Amount.WHOLE: "x"}}, EncodeOptions(encode=False)) == "a[2]=x"
        assert encode({"a": Amount.BIG}) == "a=100000000000000000000"

    def test_treats_a_copied_enum_str_as_the_default(self) -> None:
        # On PyPy, whose float and int define __str__, enum copies Enum.__str__ into the class itself.
        class Amount(float, Enum):
            WHOLE = 2.0
            __str__ = Enum.__str__

        assert str(Amount.WHOLE) == "Amount.WHOLE"
        assert to_js_string(Amount.WHOLE) == "2"

    def test_writes_int_enum_members_as_numbers_on_every_python(self) -> None:
        # str() of an IntEnum or IntFlag member is "2" on Python 3.11+ but "Count.TWO" before; an int mix-in is
        # always "Count.TWO". All of them are written as the number.
        class Count(IntEnum):
            TWO = 2

        class Plain(int, Enum):
            TWO = 2

        class Perm(IntFlag):
            R = 1
            W = 2

        for member, expected in ((Count.TWO, "2"), (Plain.TWO, "2"), (Perm.R | Perm.W, "3")):
            assert to_js_string(member) == expected
            assert encode({"a": member}) == f"a={expected}"
            assert encode({"a": {"b": member}}, EncodeOptions(encode=False)) == f"a[b]={expected}"
            assert encode({"a": [member]}, EncodeOptions(list_format=ListFormat.COMMA)) == f"a={expected}"

    def test_keeps_a_custom_enum_str(self) -> None:
        class Amount(float, Enum):
            WHOLE = 2.0

            def __str__(self) -> str:
                return self.name.lower()

        class Base(IntEnum):
            def __str__(self) -> str:
                return f"#{int(self)}"

        class Count(Base):
            TWO = 2

        assert encode({"a": Amount.WHOLE, "b": Count.TWO}, EncodeOptions(encode=False)) == "a=whole&b=#2"
        assert encode({"a": {"b": Amount.WHOLE}}, EncodeOptions(encode=False)) == "a[b]=whole"

    def test_keeps_a_custom_enum_str_wrapped_with_enums_metadata(self) -> None:
        # functools.wraps copies Enum.__str__'s __module__ ("enum") and name onto the override.
        class Count(IntEnum):
            TWO = 2

            @functools.wraps(Enum.__str__)
            def __str__(self) -> str:
                return "custom-two"

        assert Count.__str__.__module__ == "enum"
        assert to_js_string(Count.TWO) == "custom-two"
        assert encode({"a": Count.TWO}, EncodeOptions(encode=False)) == "a=custom-two"

    def test_keeps_other_enum_members_as_str(self) -> None:
        class Color(Enum):
            RED = 1

        class Letter(str, Enum):
            A = "a"

        assert to_js_string(Color.RED) == "Color.RED"
        assert to_js_string(Letter.A) == str(Letter.A)
        assert (
            encode({"a": Color.RED, "b": {"c": Color.RED}}, EncodeOptions(encode=False)) == "a=Color.RED&b[c]=Color.RED"
        )

    def test_formats_float_keys_in_nested_user_dicts(self) -> None:
        data = {"a": UserDict({"b": UserDict({1e20: "x"})})}
        assert encode(data, EncodeOptions(encode=False)) == "a[b][100000000000000000000]=x"
        assert encode(data) == "a%5Bb%5D%5B100000000000000000000%5D=x"

    def test_default_encoder_formats_floats(self) -> None:
        assert EncodeUtils.encode(1e21) == "1e%2B21"
        assert EncodeUtils.encode(2.0) == "2"
