"""A top-level key that is not a ``str`` is written with the text a nested key of its type gets.

Release 1.7.1 left such a key out. Node ``qs`` has only text keys: it writes numbers the same way, and ``true`` and
``null`` where a Python ``True`` and ``None`` key are written as ``True`` and ``None``, at every level.
"""

import typing as t
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, IntEnum
from uuid import UUID

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.models.undefined import UNDEFINED


class _Letter(Enum):
    A = "a"


class _Count(IntEnum):
    ONE = 1


class _Own:
    def __str__(self) -> str:
        return "own.key"


# (key, its text)
_KEYS: t.Dict[str, t.Tuple[t.Any, str]] = {
    "int": (7, "7"),
    "negative int": (-7, "-7"),
    "True": (True, "True"),
    "False": (False, "False"),
    "None": (None, "None"),
    "float": (1.5, "1.5"),
    "whole float": (2.0, "2"),
    "large float": (1e21, "1e+21"),
    "nan": (float("nan"), "NaN"),
    "Decimal": (Decimal("1.50"), "1.50"),
    "Enum": (_Letter.A, "_Letter.A"),
    "IntEnum": (_Count.ONE, "1"),
    "date": (date(2020, 1, 2), "2020-01-02"),
    "datetime": (datetime(2020, 1, 2, 3, 4), "2020-01-02 03:04:00"),
    "UUID": (UUID(int=1), "00000000-0000-0000-0000-000000000001"),
    "tuple": ((1, "a"), "(1, 'a')"),
    "bytes": (b"k", "b'k'"),
    "own class": (_Own(), "own.key"),
}

_VALUES: t.Dict[str, t.Any] = {
    "text": "v w",
    "empty text": "",
    "None": None,
    "dict": {"b.c": "d", "e": None},
    "list": ["x", None, "y"],
    "one item": ["x"],
    "empty list": [],
    "datetime": datetime(2020, 1, 2),
}

_OPTIONS: t.Dict[str, t.Dict[str, t.Any]] = {
    "default": {},
    "no encoding": {"encode": False},
    "values only": {"encode_values_only": True},
    "Latin-1": {"charset": Charset.LATIN1},
    "RFC 1738": {"format": Format.RFC1738},
    "allow dots": {"allow_dots": True},
    "encode dot in keys": {"encode_dot_in_keys": True},
    "dots, values only": {"encode_dot_in_keys": True, "allow_dots": True, "encode_values_only": True},
    "encode dot, brackets": {"encode_dot_in_keys": True, "allow_dots": False},
    "strict nulls": {"strict_null_handling": True},
    "skip nulls": {"skip_nulls": True},
    "brackets": {"list_format": ListFormat.BRACKETS},
    "repeat": {"list_format": ListFormat.REPEAT},
    "comma": {"list_format": ListFormat.COMMA},
    "comma round trip": {"list_format": ListFormat.COMMA, "comma_round_trip": True},
    "empty lists": {"allow_empty_lists": True},
    "prefix and sentinel": {"add_query_prefix": True, "charset_sentinel": True},
    "function filter": {"filter": lambda _prefix, value: value},
    "sort": {"sort": lambda a, b: 0},
}


@pytest.mark.parametrize("options", list(_OPTIONS.values()), ids=list(_OPTIONS))
@pytest.mark.parametrize("key,text", list(_KEYS.values()), ids=list(_KEYS))
def test_a_root_key_is_written_like_its_text(key: t.Any, text: str, options: t.Dict[str, t.Any]) -> None:
    for name, value in _VALUES.items():
        opts = EncodeOptions(**options)
        assert encode({key: value}, opts) == encode({text: value}, opts), name
        # and the text is the one a nested key gets
        assert encode({"x": {key: value}}, opts) == encode({"x": {text: value}}, opts), name


@pytest.mark.parametrize(
    "value,expected",
    [
        ({1: "a"}, "1=a"),  # Node: 1=a
        ({1.5: "a"}, "1.5=a"),  # Node: 1.5=a
        ({True: "a"}, "True=a"),  # Node: true=a
        ({None: "a"}, "None=a"),  # Node: null=a
        ({1: "v", "z": "1"}, "1=v&z=1"),
        ({"z": "a", 1: "b"}, "z=a&1=b"),  # in the order of the mapping; Node puts integer keys first
        ({1: "a", "1": "b"}, "1=a&1=b"),
        ({"1": "b", 1: "a"}, "1=b&1=a"),
        ({1: {2: "a"}}, "1%5B2%5D=a"),
        ({1: ["a", "b"]}, "1%5B0%5D=a&1%5B1%5D=b"),
        ({1: None}, "1="),
        ({1: UNDEFINED, 2: "a"}, "2=a"),
        ({date(2020, 1, 2): "a b"}, "2020-01-02=a%20b"),
    ],
)
def test_wire_output(value: t.Dict[t.Any, t.Any], expected: str) -> None:
    assert encode(value) == expected


@pytest.mark.parametrize(
    "options,expected",
    [
        ({"strict_null_handling": True}, "1"),
        ({"skip_nulls": True}, ""),
        ({"add_query_prefix": True}, "?1="),
    ],
)
def test_null_under_a_root_key(options: t.Dict[str, t.Any], expected: str) -> None:
    assert encode({1: None}, EncodeOptions(**options)) == expected


def test_dots_in_the_text_of_a_root_key() -> None:
    options = EncodeOptions(allow_dots=True, encode_dot_in_keys=True)

    assert encode({1.5: "v"}, options) == "1%252E5=v"  # as Node
    assert encode({1: {"b": "c"}}, EncodeOptions(allow_dots=True)) == "1.b=c"


def _record_encoder_calls(value: t.Any, **options: t.Any) -> t.List[t.Any]:
    calls: t.List[t.Any] = []

    def encoder(item: t.Any, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
        calls.append(item)
        return str(item)

    opts = EncodeOptions(**options)
    opts.encoder = encoder
    encode(value, opts)
    return calls


@pytest.mark.parametrize("list_format", list(ListFormat))
def test_a_custom_encoder_receives_the_key_as_text(list_format: ListFormat) -> None:
    value = {1: "a", 2: {3: ["b", "c"]}, 4: None}
    text = {"1": "a", "2": {"3": ["b", "c"]}, "4": None}

    calls = _record_encoder_calls(value, list_format=list_format, strict_null_handling=True)

    assert calls == _record_encoder_calls(text, list_format=list_format, strict_null_handling=True)
    assert all(type(call) is str for call in calls)


def test_a_function_filter_receives_the_key_as_text() -> None:
    prefixes: t.List[t.Any] = []

    def keep(prefix: str, value: t.Any) -> t.Any:
        prefixes.append(prefix)
        return value

    encode({1: {2: "a"}, None: "b"}, EncodeOptions(filter=keep))

    assert prefixes == ["", "1", "1[2]", "None"]
    assert all(type(prefix) is str for prefix in prefixes)


def test_a_function_filter_may_return_other_keys() -> None:
    def rekey(prefix: str, value: t.Any) -> t.Any:
        return {1: value["a"]} if prefix == "" else value

    assert encode({"a": "b"}, EncodeOptions(filter=rekey)) == "1=b"


def test_sort_receives_the_keys_themselves() -> None:
    seen: t.Set[t.Any] = set()

    def by_text(a: t.Any, b: t.Any) -> int:
        seen.update((a, b))
        return (str(a) > str(b)) - (str(a) < str(b))

    assert encode({"b": 1, 2: 3, 10: 4}, EncodeOptions(sort=by_text)) == "10=4&2=3&b=1"
    assert seen == {"b", 2, 10}


@pytest.mark.parametrize(
    "value,keys,expected",
    [
        ({1: "a"}, [1], "1=a"),
        ({1: "a"}, [1.0], "1=a"),  # an equal key, written as the filter has it
        ({1: "a"}, ["1"], ""),  # a key is looked up as it is, as below the root; Node selects it
        ({"1": "a"}, [1], ""),
        ({1: "a", "1": "b"}, ["1", 1], "1=b&1=a"),
        ({1: "a", "b": "c"}, ["b", 1], "b=c&1=a"),
        ({None: "a"}, [None], ""),  # None and Undefined select nothing, as in Node
        ({1: "a"}, [UNDEFINED, 2], ""),
        ({1: "a"}, [[1], 1], "1=a"),  # an entry that cannot be a key selects nothing
        ({1: {2: "a", 3: "b"}}, [1, 2], "1%5B2%5D=a"),
    ],
)
def test_a_sequence_filter_selects_root_keys(value: t.Any, keys: t.List[t.Any], expected: str) -> None:
    assert encode(value, EncodeOptions(filter=keys)) == expected


def test_a_filter_entry_that_selects_nothing_is_not_asked_for_its_text() -> None:
    class Broken:
        def __str__(self) -> str:
            raise RuntimeError("no text")

    assert encode({"a": "b"}, EncodeOptions(filter=t.cast(t.List[str], [Broken(), "a", 1]))) == "a=b"
    assert encode(["a"], EncodeOptions(filter=t.cast(t.List[str], [Broken(), 5, "0"]))) == "0=a"


@pytest.mark.parametrize(
    "keys,expected",
    [
        ([0], "0=a"),  # as Node
        (["0"], "0=a"),
        ([1, "0"], "1=b&0=a"),
        ([2], ""),
        ([1.0], ""),
    ],
)
def test_a_sequence_filter_selects_items_of_a_root_list(keys: t.List[t.Any], expected: str) -> None:
    assert encode(["a", "b"], EncodeOptions(filter=keys)) == expected


@pytest.mark.parametrize("key", [0, 1, -1, True, False, 5, -5, _Count.ONE], ids=repr)
def test_a_root_list_is_indexed_as_a_nested_list(key: t.Any) -> None:
    options = EncodeOptions(encode=False, filter=["x", key])
    nested = encode({"x": ["a", "b"]}, options)

    assert encode(["a", "b"], EncodeOptions(encode=False, filter=[key])) == nested.replace("x[", "").replace("]", "")


class _Lookup(Mapping):
    """A mapping of its own, which refuses one key."""

    def __init__(self, data: t.Dict[t.Any, t.Any], refused: t.Any = UNDEFINED) -> None:
        self.data = data
        self.refused = refused

    def __getitem__(self, key: t.Any) -> t.Any:
        if key == self.refused:
            raise RuntimeError("refused")
        return self.data[key]

    def __iter__(self) -> t.Iterator[t.Any]:
        return iter(reversed(list(self.data)))

    def __len__(self) -> int:
        return len(self.data)


def test_a_mapping_of_its_own_at_the_root() -> None:
    value = _Lookup({1: "a", 2: "b"})

    assert encode(value) == "2=b&1=a"
    assert encode(value, EncodeOptions(filter=lambda _, v: v)) == "2=b&1=a"


def test_a_lookup_that_fails_leaves_a_key_out_as_below_the_root() -> None:
    returns = EncodeOptions(filter=lambda prefix, v: _Lookup({1: "a", 2: "b"}, refused=1) if prefix == "" else v)

    assert encode({"x": "y"}, returns) == "2=b"
    assert encode({"x": _Lookup({1: "a", 2: "b"}, refused=1)}) == "x%5B2%5D=b"


def test_a_key_of_a_class_without_a_str_is_written_with_its_repr() -> None:
    class Bare:
        pass

    key = Bare()

    # unlike a value of such a class, which is empty
    assert encode({key: "v"}, EncodeOptions(encode=False)) == f"{key!r}=v"


def test_a_key_whose_str_raises_raises() -> None:
    class Broken:
        def __str__(self) -> str:
            raise RuntimeError("no text")

    with pytest.raises(RuntimeError, match="no text"):
        encode({Broken(): "a"})


def test_cycles_and_depth_apply_under_every_root_key() -> None:
    value: t.Dict[t.Any, t.Any] = {}
    value[1] = {"a": value}

    with pytest.raises(ValueError, match="Circular reference"):
        encode(value)
    with pytest.raises(ValueError, match="Maximum encoding depth"):
        encode({1: {2: {3: "a"}}}, EncodeOptions(max_depth=1))
