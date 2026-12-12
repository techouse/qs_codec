"""Indexed entries (``a[5]=x``) are not materialized as dense lists while they are parsed and merged.

The expected values are those of Node ``qs`` 6.17.2.
"""

import copy
import typing as t

import pytest

from qs_codec import DecodeOptions, decode
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils import utils as utils_module
from qs_codec.utils.merge_support import SparseList


def _assert_plain(value: t.Any) -> None:
    """Fail on anything but mappings, lists and strings: no internal holder or hole may escape."""
    if isinstance(value, dict):
        for item in value.values():
            _assert_plain(item)
    elif isinstance(value, list):
        for item in value:
            _assert_plain(item)
    else:
        assert type(value) is str


@pytest.mark.parametrize(
    "query,options,expected",
    [
        ("a[5]=x", {}, {"a": ["x"]}),
        ("a[5]=x&a[2]=y", {}, {"a": ["y", "x"]}),
        ("a[5]=x&a[5]=y", {}, {"a": [["x", "y"]]}),
        ("a[5][b]=x", {}, {"a": [{"b": "x"}]}),
        ("a[5][3]=x", {}, {"a": [["x"]]}),
        ("a[b][5]=x", {}, {"a": {"b": ["x"]}}),
        ("a[0][5]=x&a[1][7]=y", {}, {"a": [["x"], ["y"]]}),
        ("a[1][5]=x&a[1][2]=y&a[1]=z", {}, {"a": [["y", "x"], "z"]}),
        ("a[][5]=x", {}, {"a": ["x"]}),
        ("a[][5]=x&a[][3]=y", {}, {"a": ["y", "x"]}),
        ("a[5][]=x&a[5][]=y", {}, {"a": [["x", "y"]]}),
        ("a=s&a[5]=x", {}, {"a": ["s", "x"]}),
        ("a[5]=x&a=s", {}, {"a": ["x", "s"]}),
        ("a[5]=x&a[]=y", {}, {"a": ["y", "x"]}),
        ("a[]=y&a[5]=x", {}, {"a": ["y", "x"]}),
        ("a[5]=x&a[]=y&a[5]=z", {}, {"a": ["y", ["x", "z"]]}),
        ("a[b]=1&a[5]=x", {}, {"a": {"b": "1", "5": "x"}}),
        ("a[5]=x&a[b]=1", {}, {"a": {"5": "x", "b": "1"}}),
        ("a[25]=x&a[5]=y", {}, {"a": {"25": "x", "5": "y"}}),
        ("[5]=x&[2]=y", {}, {"5": "x", "2": "y"}),
        ("a[5]=x", {"parse_lists": False}, {"a": {"5": "x"}}),
        # overflowed lists, with and without named keys
        ("a[]=0&a[]=1&a[]=2&a[1]=y", {"list_limit": 2}, {"a": {"0": "0", "1": "1", "2": "2", "3": "y"}}),
        (
            "a[]=0&a[]=1&a[]=2&a[1]=y&a[9]=z",
            {"list_limit": 2},
            {"a": {"0": "0", "1": "1", "2": "2", "3": "y", "9": "z"}},
        ),
        ("a[]=0&a[]=1&a[]=2&a[b]=c&a[1]=y", {"list_limit": 2}, {"a": {"0": "0", "1": ["1", "y"], "2": "2", "b": "c"}}),
        (
            "a[1]=y&a[]=0&a[]=1&a[]=2&a[b]=c",
            {"list_limit": 2},
            {"a": {"0": "0", "1": "y", "2": "1", "3": "2", "b": "c"}},
        ),
        ("a[]=0&a[]=1&a[]=2&a[7][5]=x", {"list_limit": 8}, {"a": ["0", "1", "2", ["x"]]}),
        ("a[100]=0&a[5]=y", {"list_limit": 6}, {"a": {"100": "0", "5": "y"}}),
        ("a[5]=y&a[100]=0", {"list_limit": 6}, {"a": {"5": "y", "100": "0"}}),
        ("a[100]=0&a[5][x]=y", {"list_limit": 6}, {"a": {"100": "0", "5": {"x": "y"}}}),
    ],
)
def test_indexed_entries_decode_like_node(query: str, options: t.Dict[str, t.Any], expected: t.Any) -> None:
    result = decode(query, DecodeOptions(**options))

    assert result == expected
    _assert_plain(result)


@pytest.mark.parametrize(
    "value,expected",
    [
        ({"a": ["p"], "a[5]": "x"}, {"a": ["p", "x"]}),
        ({"a[5]": ["x", "y"], "a[2]": "z"}, {"a": ["z", ["x", "y"]]}),
    ],
)
def test_indexed_keys_of_mapping_input_leave_the_input_alone(value: t.Dict[str, t.Any], expected: t.Any) -> None:
    original = copy.deepcopy(value)

    result = decode(value)

    assert result == expected
    assert value == original
    _assert_plain(result)


def test_strict_list_limit_applies_to_indexed_entries() -> None:
    options = DecodeOptions(list_limit=20, raise_on_limit_exceeded=True)

    assert decode("a[19]=x", options) == {"a": ["x"]}
    with pytest.raises(ValueError, match="List limit exceeded"):
        decode("a[20]=x", options)


@pytest.mark.parametrize(
    "query,options,expected",
    [
        # two writes far from the start, to one list and then to it again
        ("a[900000]=x&a[899999]=y", {}, {"a": ["y", "x"]}),
        ("a[900000]=x&a[900000]=y&a[899999]=z", {}, {"a": ["z", ["x", "y"]]}),
        ("a[0]=x&a[900000]=y", {}, {"a": ["x", "y"]}),
        ("a[]=x&a[900000]=y", {}, {"a": ["x", "y"]}),
        ("a=x&a=y&a[900000]=z", {}, {"a": ["x", "y", "z"]}),
        ("a=p,q&a[900000]=z", {"comma": True}, {"a": ["p", "q", "z"]}),
        ("a=s&a[900000]=x", {}, {"a": ["s", "x"]}),
        ("a[900000]=x&a=s", {}, {"a": ["x", "s"]}),
        ("a[900000]=x&a[]=y", {}, {"a": ["y", "x"]}),
        ("a[900000][b]=x&a[900000][c]=y", {}, {"a": [{"b": "x", "c": "y"}]}),
        ("a[900000]=x&a[900000][b]=y", {}, {"a": ["x", {"b": "y"}]}),
        ("a[900000]=x&a[b]=y", {}, {"a": {"900000": "x", "b": "y"}}),
        ("a=s&a[b]=y&a[900000]=z", {}, {"a": ["s", {"b": "y"}, "z"]}),
    ],
)
def test_far_indices_cost_the_entries_not_the_index(
    monkeypatch: pytest.MonkeyPatch, query: str, options: t.Dict[str, t.Any], expected: t.Any
) -> None:
    longest = 0
    set_item = SparseList.__setitem__

    def watching_set_item(self: SparseList, index: int, value: t.Any) -> None:
        nonlocal longest
        set_item(self, index, value)
        longest = max(longest, len(self.entries))

    monkeypatch.setattr(SparseList, "__setitem__", watching_set_item)

    result = decode(query, DecodeOptions(list_limit=1_000_000, **options))

    assert result == expected
    _assert_plain(result)
    assert longest <= 4


def test_a_sparse_list_is_not_iterable_and_copies_its_entries() -> None:
    sparse = SparseList.single(2, "x")

    with pytest.raises(TypeError):
        iter(sparse)  # walking the holes is what it exists to avoid
    duplicate = copy.copy(sparse)
    duplicate.append("y")

    assert (len(sparse), sparse.values()) == (3, ["x"])
    assert (len(duplicate), duplicate.values()) == (4, ["x", "y"])
    assert sparse[0] is UNDEFINED


def test_an_undefined_value_is_a_hole() -> None:
    sparse = SparseList.single(3, UNDEFINED)

    assert (len(sparse), sparse.items()) == (4, [])
    assert decode({"a[3]": UNDEFINED, "a[1]": "x"}) == {"a": ["x"]}


@pytest.mark.parametrize(
    "query,options",
    [
        ("a[b]=1&a=v&a[9]=w", {}),
        ("a[b][]=p&a=v&a[3]=s&a[30]=w", {}),
        ("a[b]=1&a=v&a[3]=s&a[c]=w", {}),
        ("a=v&a[b]=1&a[3]=s&a[]=t", {"list_limit": 3}),
        ("a[]=x&a[5]=y&a[]=z&a[2]=w", {}),
        ("a=x&a=y&a[5]=z&a[b]=w", {}),
        ("a[1]=x&a[3]=y&a[1]=z&a=s", {"list_limit": 4}),
    ],
)
def test_a_list_made_sparse_for_a_far_index_merges_like_a_dense_one(
    monkeypatch: pytest.MonkeyPatch, query: str, options: t.Dict[str, t.Any]
) -> None:
    def shape(value: t.Any) -> t.Any:
        if isinstance(value, dict):
            named = getattr(value, "named", None)
            return type(value), named, [(key, shape(item)) for key, item in value.items()]
        if isinstance(value, list):
            return type(value), [shape(item) for item in value]
        return value

    dense = shape(decode(query, DecodeOptions(**options)))
    monkeypatch.setattr(utils_module, "MAX_DENSE_GAP", -(10**9))

    assert shape(decode(query, DecodeOptions(**options))) == dense
