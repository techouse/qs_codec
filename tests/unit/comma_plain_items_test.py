"""Under the library's own encoder plain items of a comma list skip the full encoder call; the text is the same."""

import copy
import pickle
import typing as t
from decimal import Decimal
from enum import Enum
from functools import partial
from importlib import import_module
from types import MethodType
from uuid import UUID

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


@pytest.mark.parametrize("charset", [Charset.UTF8, Charset.LATIN1])
@pytest.mark.parametrize("format", [Format.RFC3986, Format.RFC1738, Format.WHATWG])
def test_items_are_written_as_item_by_item(charset: Charset, format: Format) -> None:
    others: t.List[t.Any] = [
        _Text("b c"),
        _Number(7),
        Decimal("1.5"),
        _Colour.RED,
        ["b", ["c d"]],
        ("e",),
        {1},
        UUID(int=1),
    ]
    items: t.List[t.Any] = PLAIN_ITEMS + others
    options = dict(list_format=ListFormat.COMMA, charset=charset, format=format)
    for case in [items, *([item] for item in items)]:
        expected = encode({"a": case}, EncodeOptions(encoder=_delegating, **options))  # type: ignore[arg-type]
        assert encode({"a": case}, EncodeOptions(**options)) == expected  # type: ignore[arg-type]


def _on_encode_utils(cls: t.Any, value: t.Any, charset: t.Any = None, format: t.Any = None) -> str:
    return f"<{value}>"


@pytest.mark.parametrize(
    "options, is_library",
    [
        pytest.param(EncodeOptions(), True, id="default"),
        pytest.param(EncodeOptions(encoder=None), True, id="none"),
        pytest.param(EncodeOptions(encoder=EncodeUtils.encode), True, id="by-name"),
        pytest.param(copy.deepcopy(EncodeOptions()), True, id="deepcopy"),
        pytest.param(pickle.loads(pickle.dumps(EncodeOptions())), True, id="pickle"),
        pytest.param(EncodeOptions(encoder=_delegating), False, id="custom"),
        pytest.param(EncodeOptions(encoder=_OwnUtils.encode), False, id="subclass"),
        pytest.param(EncodeOptions(encoder=partial(EncodeUtils.encode)), False, id="partial"),
        pytest.param(EncodeOptions(encoder=MethodType(_on_encode_utils, EncodeUtils)), False, id="other-method"),
        pytest.param(EncodeOptions(encoder=EncodeOptions(encoder=_delegating).encoder), False, id="wrapped-custom"),
    ],
)
def test_only_the_library_encoder_is_recognised(options: EncodeOptions, is_library: bool) -> None:
    assert encode_module._is_library_encoder(options.encoder) is is_library


def test_a_method_put_on_the_utility_class_is_a_custom_encoder() -> None:
    options = EncodeOptions(list_format=ListFormat.COMMA, encoder=MethodType(_on_encode_utils, EncodeUtils))
    assert encode({"a": ["x", 1]}, options) == "<a>=<x>,<1>"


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
