"""The points where decoding leaves a shortcut and takes the full path."""

import re
import typing as t
from importlib import import_module
from unittest import mock

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.decode_utils import DecodeUtils
from qs_codec.utils.merge_support import MergeBudget
from qs_codec.utils.utils import Utils

decode_module = import_module("qs_codec.decode")


def _same_text(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Optional[str]:
    return DecodeUtils.decode(value, charset=charset, kind=kind)


@pytest.mark.parametrize(
    "value, options, has_budget",
    [
        pytest.param("a=1&a=2&b[c]=3", None, False, id="default-options"),
        pytest.param("a=1,2&a=3", DecodeOptions(comma=True), False, id="default-decoder-comma"),
        pytest.param("a=1", DecodeOptions(decoder=DecodeUtils.decode), False, id="default-decoder-passed"),
        pytest.param("a=1", DecodeOptions(decoder=_same_text), True, id="custom-decoder"),
        pytest.param({"a": "1"}, None, True, id="mapping"),
    ],
)
def test_only_a_custom_decoder_or_a_mapping_is_counted_for_the_merge_limit(
    monkeypatch: pytest.MonkeyPatch,
    value: t.Union[str, t.Dict[str, str]],
    options: t.Optional[DecodeOptions],
    has_budget: bool,
) -> None:
    made: t.List[MergeBudget] = []

    class Recorded(MergeBudget):
        def __init__(self) -> None:
            super().__init__()
            made.append(self)

    monkeypatch.setattr(decode_module, "MergeBudget", Recorded)
    decode(value, options)
    assert bool(made) is has_budget


@pytest.mark.parametrize(
    "query, expected",
    [
        pytest.param("a=1&a[]=2&a=3", ["1", "2", "3"], id="literal"),
        pytest.param("a=1&a%5B%5D=2&a=3", ["1", "2", "3"], id="escaped-upper"),
        pytest.param("a=1&a%5b%5d=2&a=3", ["1", "2", "3"], id="escaped-lower"),
        pytest.param("a=1&a[%5D=2&a=3", ["1", "2", "3"], id="half-escaped"),
        pytest.param("a[]=1&a=2&a[]=3", ["1", "2", "3"], id="bracket-spelling-first"),
    ],
)
def test_plain_and_bracket_values_keep_their_order(query: str, expected: t.List[str]) -> None:
    assert decode(query) == {"a": expected}


def test_a_custom_decoder_may_write_brackets_the_text_does_not_hold() -> None:
    def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Optional[str]:
        return "a[]" if kind is DecodeKind.KEY and value == "b" else value

    assert decode("a=1&b=2&a=3", DecodeOptions(decoder=decoder)) == {"a": ["1", "2", "3"]}


class _Flag:
    def __init__(self, calls: t.List[str]) -> None:
        self.calls = calls

    def __bool__(self) -> bool:
        self.calls.append("bool")
        return True


class _Text(str):
    calls: t.List[str]

    def __bool__(self) -> bool:
        self.calls.append("bool")
        return True


@pytest.mark.parametrize("kind_of_value", ["object", "str-subclass"])
def test_a_decoder_value_that_is_not_plain_text_is_still_tested_for_truth(kind_of_value: str) -> None:
    calls: t.List[str] = []
    made: t.Any
    if kind_of_value == "object":
        made = _Flag(calls)
    else:
        made = _Text("x")
        made.calls = calls

    def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
        return value if kind is DecodeKind.KEY else made

    assert decode("a=1", DecodeOptions(decoder=decoder))["a"] is made
    assert calls == ["bool"]


def test_compact_removes_holes_beside_text() -> None:
    root: t.Dict[str, t.Any] = {
        "a": "x",
        "b": UNDEFINED,
        "c": ["x", UNDEFINED, {"d": UNDEFINED, "e": "y"}, ("z", ["w", UNDEFINED])],
    }
    assert Utils.compact(root) == {"a": "x", "c": ["x", {"e": "y"}, ("z", ["w"])]}


def test_a_replaced_default_decoder_may_be_a_plain_callable() -> None:
    with mock.patch.object(DecodeUtils, "decode"):
        assert decode("a=b") == {"a": "b"}


@pytest.mark.parametrize("delimiter", ["[", re.compile(r"\[|&")])
def test_a_delimiter_that_matches_decoded_brackets_keeps_the_later_equals_sign(delimiter: t.Any) -> None:
    assert decode("a=%5D=%5B", DecodeOptions(delimiter=delimiter)) == {"a=]": ""}
