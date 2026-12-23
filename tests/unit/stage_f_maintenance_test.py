import datetime as dt
import typing as t
from decimal import Decimal

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.utils.encode_utils import EncodeUtils


def _delegating(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
    return EncodeUtils.encode(value, charset, format)


class TestDelegatingEncoderInCommaLists:
    """A custom encoder that hands its argument to ``EncodeUtils.encode`` writes what the default encoder writes."""

    CYCLE: t.List[t.Any] = ["x"]
    CYCLE.append(CYCLE)

    @pytest.mark.parametrize(
        "value",
        [
            [["x", "y"], "z"],
            [("x", "y"), "z"],
            [["x", ["y", ["w"]]], "z"],
            [[], [[]], [None, "", True, 1.5, Decimal("2.50"), b"b", {"k": "v"}]],
            [[dt.datetime(2020, 1, 2, 3, 4, 5)], "z"],
            [["æ ☺", "(a,b)"], "z"],
            CYCLE,
        ],
        ids=["list", "tuple", "deep", "scalars", "date", "unicode", "cycle"],
    )
    @pytest.mark.parametrize("charset", [Charset.UTF8, Charset.LATIN1])
    @pytest.mark.parametrize("values_only", [False, True])
    def test_matches_default_encoder(self, value: t.Any, charset: Charset, values_only: bool) -> None:
        def options(**kwargs: t.Any) -> EncodeOptions:
            return EncodeOptions(
                list_format=ListFormat.COMMA, charset=charset, encode_values_only=values_only, **kwargs
            )

        assert encode({"a": value}, options(encoder=_delegating)) == encode({"a": value}, options())

    def test_nested_comma_list_is_joined(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=_delegating)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_encoder_taken_from_other_options(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=EncodeOptions().encoder)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_custom_encoder_still_receives_the_nested_list(self) -> None:
        nested: t.List[str] = ["x", "y"]
        received: t.List[t.Any] = []

        def record(value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            received.append(value)
            return "."

        encode({"a": [nested, "z"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=record))
        assert any(value is nested for value in received)

    def test_custom_encoder_is_user_code_between_shared_lists(self) -> None:
        shared: t.List[str] = ["x"]

        def grow(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
            text = EncodeUtils.encode(value, charset, format)
            if value is shared:
                shared.append("y")
            return text

        options = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=grow)
        assert encode({"a": [shared, shared, shared]}, options) == "a=x,x%2Cy,x%2Cy%2Cy"

    def test_direct_call_outside_a_comma_list_still_yields_nothing(self) -> None:
        assert EncodeUtils.encode(["x", "y"]) == ""

        def fail(_value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            encode({"a": ["x"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=fail))
        assert EncodeUtils.encode(["x", "y"]) == ""
