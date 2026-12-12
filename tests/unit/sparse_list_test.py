"""Indexed entries (``a[5]=x``) are not materialized as dense lists while they are parsed and merged.

The expected values are those of Node ``qs`` 6.17.2.
"""

import copy
import json
import typing as t

import pytest

from qs_codec import DecodeKind, DecodeOptions, decode
from qs_codec.models.undefined import UNDEFINED, Undefined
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


@pytest.mark.parametrize("index", [4, 16, 17, 1024, 1025, 2048])
def test_sparse_promotion_preserves_alias_and_cycle_identity(index: int) -> None:
    shared = ["s"]
    aliased = decode({"a": shared, "b": shared, f"a[{index}]": "x"}, DecodeOptions(list_limit=4096))
    assert aliased["a"] is aliased["b"]
    assert aliased["a"] == ["s", "x"]
    assert shared == ["s"]

    cyclic: t.List[t.Any] = []
    cyclic.append(cyclic)
    cycled = decode({"a": cyclic, f"a[{index}]": "x"}, DecodeOptions(list_limit=4096))
    assert cycled["a"][0] is cycled["a"]
    assert cycled["a"][1] == "x"


def test_sparse_promotion_keeps_aliases_synchronized_across_later_writes_and_tuples() -> None:
    shared_list = ["s"]
    merged = decode(
        {"a": shared_list, "b": shared_list, "a[1500]": "x", "b[1]": "y", "b[1500]": "z"},
        DecodeOptions(list_limit=4096),
    )
    assert merged["a"] is merged["b"]
    assert merged["a"] == ["s", "y", "x", "z"]
    assert shared_list == ["s"]

    shared_dict: t.Dict[str, t.Any] = {"list": ["one"]}
    with_tuple = decode(
        {"a": shared_dict, "b": (shared_dict,), "a[list][1500]": "end", "[a]": "tail"},
        DecodeOptions(list_limit=1600),
    )
    assert isinstance(with_tuple["b"], tuple)
    assert type(with_tuple["a"][0]["list"]) is list
    assert type(with_tuple["b"][0]["list"]) is list
    assert with_tuple["a"][0]["list"] is with_tuple["b"][0]["list"]
    assert with_tuple["a"][0]["list"] == ["one", "end"]
    assert shared_dict == {"list": ["one"]}
    assert json.loads(json.dumps(with_tuple))["b"][0]["list"] == ["one", "end"]

    # Direct Undefined and nested tuples are also stripped without converting tuples into lists.
    nested_tuple = decode({"a": (UNDEFINED, (UNDEFINED, "kept"))})
    assert nested_tuple == {"a": (("kept",),)}
    assert isinstance(nested_tuple["a"], tuple) and isinstance(nested_tuple["a"][0], tuple)


def test_sparse_promotion_handles_self_cyclic_nested_write_and_callback_alias() -> None:
    cyclic: t.List[t.Any] = []
    cyclic.append(cyclic)
    result = decode({"a": cyclic, "a[0][1500]": "x", "a[1]": "y"}, DecodeOptions(list_limit=4096))
    assert result["a"][0] is result["a"]
    assert result["a"][1:] == ["y", "x"]

    shared = ["x"]

    def cb(v: t.Optional[str], charset: t.Any, *, kind: DecodeKind) -> t.Any:
        _ = charset
        if kind == DecodeKind.KEY:
            return None if v == "skip" else v
        return "z" if v == "different" else shared

    callback_result = decode("a=x&skip=stale&b=x&a[1500]=different", DecodeOptions(decoder=cb, list_limit=1800))
    assert callback_result == {"a": ["x", "z"], "b": ["x", "z"]}
    assert callback_result["a"] is callback_result["b"]
    assert shared == ["x"]


def test_opaque_object_comparing_equal_to_undefined_is_not_dropped() -> None:
    class PretendsToBeUndefined:
        def __eq__(self, other: object) -> bool:
            return isinstance(other, Undefined)

    opaque = PretendsToBeUndefined()
    result = decode({"a": [], "a[]": [opaque] * 15 + ["last"]})
    assert len(result["a"]) == 16
    assert all(item is opaque for item in result["a"][:15])
    assert result["a"][-1] == "last"


def test_strided_indices_promote_to_sparse_without_allocating_dense_holes(monkeypatch: pytest.MonkeyPatch) -> None:
    max_entries = 0
    set_item = SparseList.__setitem__

    def watching_set_item(self: SparseList, index: int, value: t.Any) -> None:
        nonlocal max_entries
        set_item(self, index, value)
        max_entries = max(max_entries, len(self.entries))

    monkeypatch.setattr(SparseList, "__setitem__", watching_set_item)

    n = 64
    for step in (16, 1024):
        query = "&".join(f"a[{i * step}]=v" for i in range(n))
        result = decode(query, DecodeOptions(list_limit=n * step + 1))
        assert result == {"a": ["v"] * n}
        _assert_plain(result)
    assert max_entries == n
