"""A ``COMMA`` list writes an item that the default encoder has no rule for as its ``str()``.

Release 1.7.1 did so (except with ``encode_values_only``), and ``encode=False`` does. Plain values and the other list
formats write such a value as empty, as before.
"""

import typing as t
from array import array
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum, IntEnum
from fractions import Fraction
from ipaddress import IPv4Address
from pathlib import PurePosixPath
from uuid import UUID

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.encode_utils import EncodeUtils


class _Money:
    def __str__(self) -> str:
        return "5 €, (net)"


class _Bare:
    """No ``__str__`` or ``__repr__`` of its own."""

    def __deepcopy__(self, memo: t.Dict[int, t.Any]) -> "_Bare":
        return self  # a callable filter deep-copies the input, and the text holds the address


@dataclass
class _Point:
    x: int


class _OnlyIterable:
    def __iter__(self) -> t.Iterator[int]:
        return iter((1,))


class _Color(Enum):
    RED = "r"


class _Level(IntEnum):
    LOW = 1


_TEXT_ITEMS: t.Dict[str, t.Any] = {
    "date": date(2020, 1, 2),
    "time": time(1, 2, 3),
    "timedelta": timedelta(days=1, seconds=5),
    "UUID": UUID(int=1),
    "path": PurePosixPath("a b/c,d"),
    "Fraction": Fraction(1, 3),
    "complex": 1j,
    "IPv4Address": IPv4Address("10.0.0.1"),
    "own __str__": _Money(),
    "dataclass": _Point(1),
    "no __str__": _Bare(),
    "class": _Money,
}

_OPTIONS: t.Dict[str, t.Dict[str, t.Any]] = {
    "default": {},
    "values only": {"encode_values_only": True},
    "no encoding": {"encode": False},
    "RFC 1738": {"format": Format.RFC1738},
    "WHATWG": {"format": Format.WHATWG},
    "Latin-1": {"charset": Charset.LATIN1},
    "Latin-1, values only": {"charset": Charset.LATIN1, "encode_values_only": True},
    "sentinel": {"charset_sentinel": True},
    "strict null handling": {"strict_null_handling": True},
    "skip nulls": {"skip_nulls": True},
    "compact nulls": {"comma_compact_nulls": True},
    "round trip": {"comma_round_trip": True},
    "filter": {"filter": lambda _key, value: value},
}

_SHAPES: t.Dict[str, t.Callable[[t.Any], t.Any]] = {
    "single": lambda item: {"a": [item]},
    "first": lambda item: {"a": [item, "z"]},
    "between nulls": lambda item: {"a": [None, item, None]},
    "tuple": lambda item: {"a": (item, "z")},
    "nested": lambda item: {"a": [[item, "y"], "z"]},
    "nested alone": lambda item: {"a": [[[item]]]},
    "under a dict": lambda item: {"a": {"b": [item, "z"]}},
}


def _comma(**kwargs: t.Any) -> EncodeOptions:
    return EncodeOptions(list_format=ListFormat.COMMA, **kwargs)


@pytest.mark.parametrize("options", list(_OPTIONS.values()), ids=list(_OPTIONS))
@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_item_is_written_like_its_str(item: t.Any, options: t.Dict[str, t.Any]) -> None:
    for name, shape in _SHAPES.items():
        assert encode(shape(item), _comma(**options)) == encode(shape(str(item)), _comma(**options)), name


@pytest.mark.parametrize(
    "value,options,expected",
    [
        ([date(2020, 1, 2), "z"], {}, "a=2020-01-02,z"),
        ([date(2020, 1, 2), "z"], {"encode_values_only": True}, "a=2020-01-02,z"),
        ([[date(2020, 1, 2), "y"], "z"], {}, "a=2020-01-02%2Cy,z"),
        ([UUID(int=1)], {}, "a=00000000-0000-0000-0000-000000000001"),
        ([UUID(int=1)], {"comma_round_trip": True}, "a%5B%5D=00000000-0000-0000-0000-000000000001"),
        ([_Money()], {}, "a=5%20%E2%82%AC%2C%20%28net%29"),
        ([_Money()], {"format": Format.RFC1738}, "a=5+%E2%82%AC%2C+(net)"),
        ([_Money()], {"charset": Charset.LATIN1}, "a=5%20%26%238364%3B%2C%20%28net%29"),
        ([PurePosixPath("a/b")], {"encode_values_only": True}, "a=a%2Fb"),
    ],
)
def test_wire_output(value: t.List[t.Any], options: t.Dict[str, t.Any], expected: str) -> None:
    assert encode({"a": value}, _comma(**options)) == expected


@pytest.mark.parametrize(
    "item,expected",
    [
        pytest.param(None, "a=,z", id="None"),
        pytest.param(UNDEFINED, "a=,z", id="Undefined"),
        pytest.param(b"a b", "a=a%20b,z", id="bytes"),
        pytest.param(True, "a=true,z", id="bool"),
        pytest.param(1, "a=1,z", id="int"),
        pytest.param(1e21, "a=1e%2B21,z", id="float"),
        pytest.param(Decimal("1.10"), "a=1.10,z", id="Decimal"),
        pytest.param(_Color.RED, "a=_Color.RED,z", id="Enum"),
        pytest.param(_Level.LOW, "a=1,z", id="IntEnum"),
        pytest.param(datetime(2020, 1, 2, 3), "a=2020-01-02T03%3A00%3A00,z", id="datetime"),
    ],
)
@pytest.mark.parametrize("encode_values_only", [False, True])
def test_known_types_are_unchanged(item: t.Any, expected: str, encode_values_only: bool) -> None:
    assert encode({"a": [item, "z"]}, _comma(encode_values_only=encode_values_only)) == expected


def test_a_serialize_date_that_returns_none_still_writes_an_empty_item() -> None:
    options = _comma(serialize_date=lambda _: None)
    assert encode({"a": [datetime(2020, 1, 2), "z"]}, options) == "a=,z"


_CONTAINERS: t.Dict[str, t.Callable[[], t.Any]] = {
    "dict": lambda: {"b": "c"},
    "set": lambda: {1},
    "frozenset": lambda: frozenset([1]),
    "generator": lambda: (n for n in (1,)),
    "map": lambda: map(str, [1]),
    "range": lambda: range(3),
    "deque": lambda: deque([1]),
    "dict keys": lambda: {1: 2}.keys(),
    "dict values": lambda: {1: 2}.values(),
    "bytearray": lambda: bytearray(b"ab"),
    "memoryview": lambda: memoryview(b"ab"),
    "array": lambda: array("i", [1]),
    "only __iter__": _OnlyIterable,
}


@pytest.mark.parametrize("encode_values_only", [False, True])
@pytest.mark.parametrize("make", list(_CONTAINERS.values()), ids=list(_CONTAINERS))
def test_an_item_that_can_be_iterated_stays_empty(make: t.Callable[[], t.Any], encode_values_only: bool) -> None:
    options = _comma(encode_values_only=encode_values_only)
    assert encode({"a": [make(), "z"]}, options) == "a=,z"
    assert encode({"a": [[make(), "y"], "z"]}, options) == "a=%2Cy,z"


def test_telling_whether_an_item_can_be_iterated_runs_no_metaclass_hash() -> None:
    hashed: t.List[type] = []

    class Meta(type):
        def __hash__(cls) -> int:
            hashed.append(cls)
            return type.__hash__(cls)

    class Item(metaclass=Meta):
        def __str__(self) -> str:
            return "x"

    assert encode({"a": [Item(), [Item()]]}, _comma()) == "a=x,x"
    assert hashed == []


def test_a_generator_item_is_not_consumed() -> None:
    items = (n for n in (1, 2))
    encode({"a": [items, [items]]}, _comma())
    assert list(items) == [1, 2]


@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_a_custom_encoder_receives_the_item_itself(item: t.Any) -> None:
    seen: t.List[t.Any] = []

    def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        seen.append(value)
        return "x"

    options = _comma()
    options.encoder = encoder
    encode({"a": [item, [item]]}, options)

    # the two items come first, the key after them
    assert seen[0] is item
    assert seen[1][0] is item
    assert seen[2:] == ["a"]


@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_a_custom_encoder_that_delegates_writes_what_the_default_writes(item: t.Any) -> None:
    def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        return EncodeUtils.encode(value, charset, format)

    options = _comma()
    options.encoder = encoder
    value = {"a": [item, [item, "y"]]}

    assert encode(value, options) == encode(value, _comma())
    assert EncodeUtils.encode(item) == ""  # outside a comma list nothing changes


def test_an_encode_call_inside_a_custom_encoder_starts_outside_the_comma_list() -> None:
    inner: t.List[str] = []
    when = date(2020, 1, 2)

    def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        if isinstance(value, dict):
            inner.append(encode({"b": when, "c": [when]}))
        return EncodeUtils.encode(value, charset, format)

    options = _comma()
    options.encoder = encoder

    assert encode({"a": [{"x": 1}, when]}, options) == "a=,2020-01-02"
    assert inner == ["b=&c%5B0%5D="]


@pytest.mark.parametrize(
    "options", [{}, {"encode_values_only": True}, {"encode": False}], ids=["default", "values only", "no encoding"]
)
@pytest.mark.parametrize("value", [["x"], [["x"]]], ids=["item", "nested"])
def test_a_str_that_raises_raises_in_every_comma_mode(value: t.List[t.Any], options: t.Dict[str, t.Any]) -> None:
    class Broken:
        def __str__(self) -> str:
            raise RuntimeError("no text")

    def broken(node: t.Any) -> t.Any:
        return [broken(child) for child in node] if isinstance(node, list) else Broken()

    with pytest.raises(RuntimeError, match="no text"):
        encode({"a": broken(value)}, _comma(**options))


@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_plain_values_and_other_list_formats_are_unchanged(item: t.Any) -> None:
    assert encode({"a": item}) == "a="
    assert encode({"a": item}, _comma()) == "a="
    assert encode([item], _comma()) == "0="
    assert encode({"a": [item]}, EncodeOptions(list_format=ListFormat.INDICES)) == "a%5B0%5D="
    assert encode({"a": [item]}, EncodeOptions(list_format=ListFormat.BRACKETS)) == "a%5B%5D="
    assert encode({"a": [item]}, EncodeOptions(list_format=ListFormat.REPEAT)) == "a="
