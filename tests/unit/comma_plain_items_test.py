"""Comma lists of plain values are written in one go; anything else goes item by item through the encoder."""

import typing as t
from decimal import Decimal
from enum import Enum
from importlib import import_module

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.utils.encode_utils import EncodeUtils

encode_module = import_module("qs_codec.encode")


def _delegating(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
    return EncodeUtils.encode(value, charset, format)


class _OwnUtils(EncodeUtils):
    pass


class _Text(str):
    pass


class _Number(int):
    def __str__(self) -> str:
        return "seven"


class _Colour(Enum):
    RED = "red"


PLAIN_ITEMS: t.List[t.Any] = [
    "abc",
    "ABC123",
    "",
    "a b",
    "a,b",
    "-._~",
    "()",
    "*",
    "+&=%",
    "é",
    "٣²",
    "😀",
    "\ud800",
    "\udc00x",
    0,
    7,
    -7,
    10**30,
    True,
    False,
    1.5,
    1e21,
    float("nan"),
    b"x y",
    b"",
    None,
]


def _written(monkeypatch: pytest.MonkeyPatch) -> t.List[t.Optional[str]]:
    """Record what the shortcut returns: ``None`` where it leaves the items to the encoder."""
    results: t.List[t.Optional[str]] = []
    real = encode_module._encode_plain_comma_items

    def spy(*args: t.Any) -> t.Optional[str]:
        results.append(real(*args))
        return results[-1]

    monkeypatch.setattr(encode_module, "_encode_plain_comma_items", spy)
    return results


@pytest.mark.parametrize("charset", [Charset.UTF8, Charset.LATIN1])
@pytest.mark.parametrize("format", [Format.RFC3986, Format.RFC1738, Format.WHATWG])
def test_plain_items_are_written_as_item_by_item(
    monkeypatch: pytest.MonkeyPatch, charset: Charset, format: Format
) -> None:
    results = _written(monkeypatch)
    for items in [PLAIN_ITEMS, *([item] for item in PLAIN_ITEMS)]:
        options = dict(list_format=ListFormat.COMMA, charset=charset, format=format)
        expected = encode({"a": items}, EncodeOptions(encoder=_delegating, **options))  # type: ignore[arg-type]
        del results[:]
        assert encode({"a": items}, EncodeOptions(**options)) == expected  # type: ignore[arg-type]
        assert len(results) == 1 and results[0] is not None


@pytest.mark.parametrize(
    "items, options",
    [
        pytest.param(["a"], EncodeOptions(list_format=ListFormat.COMMA, encoder=_delegating), id="custom-encoder"),
        pytest.param(["a"], EncodeOptions(list_format=ListFormat.COMMA, encoder=_OwnUtils.encode), id="subclass"),
        pytest.param(["a"], EncodeOptions(list_format=ListFormat.COMMA, encode=False), id="encode-false"),
        pytest.param(["a", _Text("b")], EncodeOptions(list_format=ListFormat.COMMA), id="str-subclass"),
        pytest.param(["a", _Number(7)], EncodeOptions(list_format=ListFormat.COMMA), id="int-subclass"),
        pytest.param(["a", Decimal("1.5")], EncodeOptions(list_format=ListFormat.COMMA), id="decimal"),
        pytest.param(["a", _Colour.RED], EncodeOptions(list_format=ListFormat.COMMA), id="enum"),
        pytest.param(["a", ["b"]], EncodeOptions(list_format=ListFormat.COMMA), id="nested-list"),
    ],
)
def test_anything_else_is_left_to_the_encoder(
    monkeypatch: pytest.MonkeyPatch, items: t.List[t.Any], options: EncodeOptions
) -> None:
    results = _written(monkeypatch)
    encode({"a": items}, options)
    assert results == [None]


def test_the_library_encoder_passed_by_name_takes_the_shortcut(monkeypatch: pytest.MonkeyPatch) -> None:
    results = _written(monkeypatch)
    assert encode({"a": ["x y", 1]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=EncodeUtils.encode)) == (
        "a=x%20y,1"
    )
    assert results == ["x%20y,1"]


@pytest.mark.parametrize("bad_first", [True, False])
def test_errors_and_calls_keep_their_order(bad_first: bool) -> None:
    calls: t.List[str] = []

    class Recorded:
        def __str__(self) -> str:
            calls.append("str")
            return "r"

    items: t.List[t.Any] = [b"\xff", Recorded()] if bad_first else [Recorded(), b"\xff"]
    with pytest.raises(UnicodeDecodeError):
        encode({"a": items}, EncodeOptions(list_format=ListFormat.COMMA))
    assert calls == ([] if bad_first else ["str"])
