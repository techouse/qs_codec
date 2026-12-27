"""The default encoder writes a value of a type it has no rule for as its ``str()`` if its class has a ``__str__``.

That holds for plain and nested values and in every list format. Without a ``__str__`` of its own (``object.__str__``
only returns the ``repr()``) such a value is empty, and so is a ``bytearray``. ``encode=False`` writes ``str()`` of
everything, as before.
"""

import re
import typing as t
from array import array
from collections import UserDict, UserList, UserString, deque
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum, IntEnum
from fractions import Fraction
from ipaddress import IPv4Address, IPv4Network
from pathlib import PurePosixPath
from types import MappingProxyType, SimpleNamespace
from uuid import UUID

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.encode_utils import EncodeUtils


class _Money:
    def __str__(self) -> str:
        return "5 €, (net)"


class _Price(_Money):
    """Its ``__str__`` comes from a base class of the user's own."""


class _Lazy:
    """A stand-in for a lazy string: it has a text and can be iterated."""

    def __str__(self) -> str:
        return "Hello"

    def __iter__(self) -> t.Iterator[str]:
        return iter("Hello")


class _Indexed:
    def __getitem__(self, index: int) -> int:
        return (1, 2)[index]


class _IndexedWithText(_Indexed):
    def __str__(self) -> str:
        return "1;2"


class _Forwards:
    """Answers any attribute, but ``str()`` does not ask the instance."""

    def __getattr__(self, name: str) -> t.Any:
        if name.startswith("__") and name != "__str__":
            raise AttributeError(name)
        return lambda: "forwarded"


class _ForwardsWithText(_Forwards):
    def __str__(self) -> str:
        return "own"


class _OnlyRepr:
    def __repr__(self) -> str:
        return "OnlyRepr()"


@dataclass
class _Point:
    x: int


class _Bare:
    pass


class _Slots:
    __slots__ = ()


class _OnlyIterable:
    def __iter__(self) -> t.Iterator[int]:
        return iter((1,))


class _Color(Enum):
    RED = "r"


class _Level(IntEnum):
    LOW = 1


def _function() -> None:
    pass


_TEXT_ITEMS: t.Dict[str, t.Any] = {
    "date": date(2020, 1, 2),
    "time": time(1, 2, 3),
    "timedelta": timedelta(days=1, seconds=5),
    "timezone": timezone.utc,
    "UUID": UUID(int=1),
    "path": PurePosixPath("a b/c,d"),
    "Fraction": Fraction(1, 3),
    "IPv4Address": IPv4Address("10.0.0.1"),
    "IPv4Network": IPv4Network("10.0.0.0/30"),
    "UserString": UserString("text"),
    "exception": ValueError("no"),
    "own __str__": _Money(),
    "inherited __str__": _Price(),
    "__str__ and __iter__": _Lazy(),
    "__str__ and __getitem__": _IndexedWithText(),
    "__str__ and __getattr__": _ForwardsWithText(),
}

# made anew for every use
_EMPTY_ITEMS: t.Dict[str, t.Callable[[], t.Any]] = {
    "set": lambda: {1},
    "frozenset": lambda: frozenset([1]),
    "generator": lambda: (n for n in (1,)),
    "map": lambda: map(str, [1]),
    "range": lambda: range(3),
    "deque": lambda: deque([1]),
    "dict keys": lambda: {1: 2}.keys(),
    "dict values": lambda: {1: 2}.values(),
    "UserList": lambda: UserList([1]),
    "bytearray": lambda: bytearray(b"ab"),
    "memoryview": lambda: memoryview(b"ab"),
    "array": lambda: array("i", [1]),
    "only __iter__": _OnlyIterable,
    "only __getitem__": _Indexed,
    "only __getattr__": _Forwards,
    "only __repr__": _OnlyRepr,
    "dataclass": lambda: _Point(1),
    "complex": lambda: 1j,
    "pattern": lambda: re.compile("a+"),
    "namespace": lambda: SimpleNamespace(x=1),
    "object": object,
    "instance": _Bare,
    "slots": _Slots,
    "class": lambda: _Money,
    "function": lambda: _function,
    "method": lambda: _Money().__str__,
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
    "sort and dots": {"sort": lambda a, b: (a > b) - (a < b), "allow_dots": True, "add_query_prefix": True},
}

_INDICES: t.Dict[str, t.Any] = {}
_BRACKETS: t.Dict[str, t.Any] = {"list_format": ListFormat.BRACKETS}
_REPEAT: t.Dict[str, t.Any] = {"list_format": ListFormat.REPEAT}
_COMMA: t.Dict[str, t.Any] = {"list_format": ListFormat.COMMA}

# name: (where the value sits, the options that go with that place)
_SHAPES: t.Dict[str, t.Tuple[t.Callable[[t.Any], t.Any], t.Dict[str, t.Any]]] = {
    "plain": (lambda item: {"a": item}, _INDICES),
    "in a dict": (lambda item: {"a": {"b": item}}, _INDICES),
    "root list": (lambda item: [item], _INDICES),
    "indices": (lambda item: {"a": [item, "z"]}, _INDICES),
    "brackets": (lambda item: {"a": [item, "z"]}, _BRACKETS),
    "repeat": (lambda item: {"a": [item, "z"]}, _REPEAT),
    "list in list": (lambda item: {"a": [[item]]}, _INDICES),
    "comma": (lambda item: {"a": [item]}, _COMMA),
    "comma, first": (lambda item: {"a": [item, "z"]}, _COMMA),
    "comma, between nulls": (lambda item: {"a": [None, item, None]}, _COMMA),
    "comma, tuple": (lambda item: {"a": (item, "z")}, _COMMA),
    "comma, nested": (lambda item: {"a": [[item, "y"], "z"]}, _COMMA),
    "comma, deeply nested": (lambda item: {"a": [[[item]]]}, _COMMA),
    "comma, plain": (lambda item: {"a": item}, _COMMA),
    "comma, under a dict": (lambda item: {"a": {"b": [item, "z"]}}, _COMMA),
}


def _assert_written_as(item: t.Any, text: t.Any, options: t.Dict[str, t.Any]) -> None:
    for name, (shape, place) in _SHAPES.items():
        opts = EncodeOptions(**{**place, **options})
        assert encode(shape(item), opts) == encode(shape(text), opts), name


@pytest.mark.parametrize("options", list(_OPTIONS.values()), ids=list(_OPTIONS))
@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_value_is_written_like_its_str(item: t.Any, options: t.Dict[str, t.Any]) -> None:
    _assert_written_as(item, str(item), options)


# a filter deep-copies the input, which not all of these allow
@pytest.mark.parametrize(
    "options",
    [options for name, options in _OPTIONS.items() if name not in ("no encoding", "filter")],
    ids=[name for name in _OPTIONS if name not in ("no encoding", "filter")],
)
@pytest.mark.parametrize("make", list(_EMPTY_ITEMS.values()), ids=list(_EMPTY_ITEMS))
def test_a_value_without_a_text_of_its_own_is_empty(make: t.Callable[[], t.Any], options: t.Dict[str, t.Any]) -> None:
    # An empty set is such a value too. Unlike "", it is kept with `skip_nulls`.
    for name, (shape, place) in _SHAPES.items():
        opts = EncodeOptions(**{**place, **options})
        assert encode(shape(make()), opts) == encode(shape(set()), opts), name


@pytest.mark.parametrize("make", list(_EMPTY_ITEMS.values()), ids=list(_EMPTY_ITEMS))
def test_without_encoding_such_a_value_is_still_written_as_str(make: t.Callable[[], t.Any]) -> None:
    item = make()
    _assert_written_as(item, str(item), {"encode": False})


@pytest.mark.parametrize(
    "value,options,expected",
    [
        ({"a": date(2020, 1, 2)}, {}, "a=2020-01-02"),
        ({"a": {"b": UUID(int=1)}}, {}, "a%5Bb%5D=00000000-0000-0000-0000-000000000001"),
        ([date(2020, 1, 2)], {}, "0=2020-01-02"),
        ({"a": [date(2020, 1, 2)]}, {}, "a%5B0%5D=2020-01-02"),
        ({"a": [date(2020, 1, 2), "z"]}, _COMMA, "a=2020-01-02,z"),
        ({"a": [[date(2020, 1, 2), "y"], "z"]}, _COMMA, "a=2020-01-02%2Cy,z"),
        ({"a": PurePosixPath("a b/c,d")}, {}, "a=a%20b%2Fc%2Cd"),
        ({"a": _Money()}, {"format": Format.RFC1738}, "a=5+%E2%82%AC%2C+(net)"),
        ({"a": _Money()}, {"charset": Charset.LATIN1}, "a=5%20%26%238364%3B%2C%20%28net%29"),
        ({"a": {"b": _Money()}}, {"encode_values_only": True}, "a[b]=5%20%E2%82%AC%2C%20%28net%29"),
        ({"a": object()}, {}, "a="),
        ({"a": object()}, {"strict_null_handling": True}, "a="),
    ],
)
def test_wire_output(value: t.Any, options: t.Dict[str, t.Any], expected: str) -> None:
    assert encode(value, EncodeOptions(**options)) == expected


@pytest.mark.parametrize(
    "item,expected",
    [
        pytest.param(None, "a=", id="None"),
        pytest.param(b"a b", "a=a%20b", id="bytes"),
        pytest.param(True, "a=true", id="bool"),
        pytest.param(1, "a=1", id="int"),
        pytest.param(1e21, "a=1e%2B21", id="float"),
        pytest.param(Decimal("1.10"), "a=1.10", id="Decimal"),
        pytest.param(_Color.RED, "a=_Color.RED", id="Enum"),
        pytest.param(_Level.LOW, "a=1", id="IntEnum"),
        pytest.param(datetime(2020, 1, 2, 3), "a=2020-01-02T03%3A00%3A00", id="datetime"),
    ],
)
@pytest.mark.parametrize("encode_values_only", [False, True])
def test_known_types_are_unchanged(item: t.Any, expected: str, encode_values_only: bool) -> None:
    assert encode({"a": item}, EncodeOptions(encode_values_only=encode_values_only)) == expected
    comma = EncodeOptions(encode_values_only=encode_values_only, list_format=ListFormat.COMMA)
    assert encode({"a": [item, "z"]}, comma) == expected + ",z"


@pytest.mark.parametrize(
    "serialize_date,expected",
    [
        (lambda _: None, "a="),
        (lambda value: value.date(), "a=2020-01-02"),
        (lambda value: value, "a="),  # still a `datetime`, which only `serialize_date` turns into text
    ],
    ids=["None", "date", "datetime"],
)
def test_what_serialize_date_returns_is_written_like_any_value(
    serialize_date: t.Callable[[datetime], t.Any], expected: str
) -> None:
    value = datetime(2020, 1, 2, 3)

    assert encode({"a": value}, EncodeOptions(serialize_date=serialize_date)) == expected
    comma = EncodeOptions(serialize_date=serialize_date, **_COMMA)
    assert encode({"a": [value, "z"]}, comma) == expected + ",z"


@pytest.mark.parametrize("encode_values_only", [False, True])
def test_a_mapping_in_a_comma_list_stays_empty(encode_values_only: bool) -> None:
    options = EncodeOptions(encode_values_only=encode_values_only, **_COMMA)
    for mapping in ({"b": "c"}, MappingProxyType({"b": "c"}), UserDict(b="c")):
        assert encode({"a": [mapping, "z"]}, options) == "a=,z"
        assert encode({"a": [[mapping, "y"], "z"]}, options) == "a=%2Cy,z"


def test_a_mapping_class_with_a_str_is_text_in_a_comma_list_and_walked_elsewhere() -> None:
    class Named(t.Dict[str, str]):
        def __str__(self) -> str:
            return "named"

    value = {"a": [Named(b="c")]}
    assert encode(value, EncodeOptions(**_COMMA)) == "a=named"
    assert encode(value) == "a%5B0%5D%5Bb%5D=c"


def test_an_undefined_value_still_drops_the_key() -> None:
    assert encode({"a": UNDEFINED, "b": 1}) == "b=1"
    assert encode({"a": [UNDEFINED, "z"]}, EncodeOptions(**_COMMA)) == "a=,z"


def test_keys_are_written_as_their_str() -> None:
    assert encode({date(2020, 1, 2): "v", "z": "1"}) == "2020-01-02=v&z=1"
    assert encode({"a": {date(2020, 1, 2): "v"}}) == "a%5B2020-01-02%5D=v"


def test_encode_utils_follows_the_same_rule() -> None:
    assert EncodeUtils.encode(date(2020, 1, 2)) == "2020-01-02"
    assert EncodeUtils.encode(_Money(), Charset.LATIN1) == "5%20%26%238364%3B%2C%20%28net%29"
    for empty in (None, UNDEFINED, object(), 1j, {1}, bytearray(b"a"), [1], (1,), {"a": 1}):
        assert EncodeUtils.encode(empty) == ""


@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_a_custom_encoder_receives_the_value_itself(item: t.Any) -> None:
    for name, (shape, place) in _SHAPES.items():
        seen: t.List[t.Any] = []

        def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
            seen.append(value)
            return "x"

        options = EncodeOptions(**place)
        options.encoder = encoder
        encode(shape(item), options)

        def holds(value: t.Any) -> bool:
            return value is item or (isinstance(value, (list, tuple)) and any(holds(child) for child in value))

        assert any(holds(value) for value in seen), name


@pytest.mark.parametrize("item", list(_TEXT_ITEMS.values()), ids=list(_TEXT_ITEMS))
def test_the_order_of_encoder_calls_in_a_comma_list_is_unchanged(item: t.Any) -> None:
    seen: t.List[t.Any] = []

    def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        seen.append(value)
        return "x"

    options = EncodeOptions(**_COMMA)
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

    for name, (shape, place) in _SHAPES.items():
        options = EncodeOptions(**place)
        options.encoder = encoder
        assert encode(shape(item), options) == encode(shape(item), EncodeOptions(**place)), name


def test_an_encode_call_inside_a_custom_encoder_writes_values_as_elsewhere() -> None:
    inner: t.List[str] = []
    when = date(2020, 1, 2)

    def encoder(value: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        if isinstance(value, dict):
            inner.append(encode({"b": when, "c": [when]}))
        return EncodeUtils.encode(value, charset, format)

    options = EncodeOptions(list_format=ListFormat.COMMA)
    options.encoder = encoder

    assert encode({"a": [{"x": 1}, when]}, options) == "a=,2020-01-02"
    assert inner == ["b=2020-01-02&c%5B0%5D=2020-01-02"]


@pytest.mark.parametrize(
    "options", [{}, {"encode_values_only": True}, {"encode": False}], ids=["default", "values only", "no encoding"]
)
def test_a_str_that_raises_raises_everywhere(options: t.Dict[str, t.Any]) -> None:
    class Broken:
        def __str__(self) -> str:
            raise RuntimeError("no text")

    for name, (shape, place) in _SHAPES.items():
        with pytest.raises(RuntimeError, match="no text"):
            encode(shape(Broken()), EncodeOptions(**place, **options))
            pytest.fail(name)


def test_a_repr_is_only_called_without_encoding() -> None:
    class Broken:
        def __repr__(self) -> str:
            raise RuntimeError("no repr")

    assert encode({"a": Broken()}) == "a="
    assert encode({"a": [Broken(), "z"]}, EncodeOptions(**_COMMA)) == "a=,z"
    with pytest.raises(RuntimeError, match="no repr"):
        encode({"a": Broken()}, EncodeOptions(encode=False))


def test_telling_what_a_value_is_runs_no_metaclass_hash() -> None:
    hashed: t.List[type] = []

    class Meta(type):
        def __hash__(cls) -> int:
            hashed.append(cls)
            return type.__hash__(cls)

    class Item(metaclass=Meta):
        def __str__(self) -> str:
            return "x"

    class Silent(metaclass=Meta):
        pass

    assert EncodeUtils.encode(Item()) == "x"
    assert EncodeUtils.encode(Silent()) == ""
    assert encode({"a": [Item(), [Item(), Silent()]]}, EncodeOptions(**_COMMA)) == "a=x,x%2C"
    assert hashed == []


def test_a_generator_value_is_not_consumed() -> None:
    items = (n for n in (1, 2))
    encode({"a": items, "b": [items, [items]]}, EncodeOptions(**_COMMA))
    encode({"a": items, "b": [items]})
    assert list(items) == [1, 2]


def test_complex_subclass_with_own_str_is_written() -> None:
    class _LabeledComplex(complex):
        def __str__(self) -> str:
            return f"{self.real:g}+{self.imag:g}i"

    class _PlainComplex(complex):
        pass

    assert EncodeUtils.encode(_LabeledComplex(1, 2)) == "1%2B2i"
    assert EncodeUtils.encode(_PlainComplex(1, 2)) == ""
    assert encode({"a": _LabeledComplex(1, 2), "b": _PlainComplex(1, 2)}) == "a=1%2B2i&b="
