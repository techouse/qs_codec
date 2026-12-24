"""Indexed entries (``a[5]=x``) are not materialized as dense lists while they are parsed and merged.

The expected values are those of Node ``qs`` 6.17.2, with four exceptions:

* A list held by several keys is compacted under all of them, as upstream does since ``9e15288``. That commit came
  after 6.17.2, which leaves holes under some of the keys.
* A merge that grows a shared list past ``list_limit`` without raising turns only the key being merged into, into an
  overflow mapping. The other keys keep the list as it was, where Node leaves it grown.
* A result of an earlier ``decode`` that is passed in again keeps its ``strict_merge`` conflict mark when its list
  becomes a mapping, so a later value is added at the next index. Node drops the mark there and makes a list of the
  mapping and the value. With ``raise_on_limit_exceeded``, the added value can also exceed the limit here and not there.
* An overflow mapping from an earlier ``decode`` that has only numeric keys still stands for a list when it is passed in
  again in a mapping input, so a list that joins it is added after its highest index. Node sees a plain object there and
  merges the two by index.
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


def test_compaction_strips_undefined_from_a_tuple_inside_a_list() -> None:
    # Node qs 6.17.2: `{a: [['x', undefined]]}` parses to `{"a":[["x"]]}`. The tuple stays a tuple.
    source: t.List[t.Any] = ["y", ("x", UNDEFINED)]
    decoded = decode({"a": source})
    assert decoded == {"a": ["y", ("x",)]}
    assert isinstance(decoded["a"][1], tuple)
    assert source == ["y", ("x", UNDEFINED)]
    assert decode({"a": [(UNDEFINED, "kept")]}) == {"a": [("kept",)]}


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


@pytest.mark.parametrize("index", [16, 17, 1500])
@pytest.mark.parametrize("key", ["[c]", "c[]"])
def test_promoted_sparse_list_retains_values_when_reused_as_merge_source(index: int, key: str) -> None:
    opts = DecodeOptions(list_limit=5000)

    shared = ["s"]
    result = decode({"a": shared, "c": [], f"a[{index}]": "x", key: shared}, opts)
    assert result == {"a": ["s", "x"], "c": ["s", "x"]}
    assert shared == ["s"]
    _assert_plain(result)

    # Non-empty list, scalar, and mapping targets all observe the promoted source entries.
    shared_list_target = ["s"]
    assert decode({"a": shared_list_target, "c": ["k"], f"a[{index}]": "x", key: shared_list_target}, opts) == {
        "a": ["s", "x"],
        "c": ["k", "s", "x"],
    }
    assert shared_list_target == ["s"]

    shared_scalar_target = ["s"]
    assert decode({"a": shared_scalar_target, "c": "k", f"a[{index}]": "x", key: shared_scalar_target}, opts) == {
        "a": ["s", "x"],
        "c": ["k", "s", "x"],
    }
    assert shared_scalar_target == ["s"]

    shared_map_target = ["s"]
    assert decode({"a": shared_map_target, "c": {"k": "v"}, f"a[{index}]": "x", key: shared_map_target}, opts) == {
        "a": ["s", "x"],
        "c": {"k": "v", "0": "s", str(index): "x"},
    }
    assert shared_map_target == ["s"]


def test_promoted_sparse_list_reused_via_alias_returning_decoder() -> None:
    shared = ["s"]

    def decoder(v: t.Optional[str], charset: t.Any = None, kind: t.Optional[DecodeKind] = None) -> t.Any:
        _ = charset
        if kind == DecodeKind.KEY:
            return v
        return {"S": shared, "E": [], "x": "x"}[t.cast(str, v)]

    opts = DecodeOptions(decoder=decoder, list_limit=5000)
    for index in (16, 17, 1500):
        for key, expected_c in (("[c]", ["s", "x"]), ("c[]", [["s", "x"]])):
            result = decode(f"a=S&c=E&a[{index}]=x&{key}=S", opts)
            assert result == {"a": ["s", "x"], "c": expected_c}
            assert shared == ["s"]
            _assert_plain(result)


def test_promoted_sparse_list_bracket_snapshot_vs_alias_and_no_hole_allocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    max_entries = 0
    set_item = SparseList.__setitem__

    def watching_set_item(self: SparseList, index: int, value: t.Any) -> None:
        nonlocal max_entries
        set_item(self, index, value)
        max_entries = max(max_entries, len(self.entries))

    monkeypatch.setattr(SparseList, "__setitem__", watching_set_item)

    opts = DecodeOptions(list_limit=100_000)

    # `c[]` takes a detached point-in-time snapshot without materializing sparse holes.
    shared_snap = ["s"]
    snap_result = decode({"a": shared_snap, "a[50000]": "x", "c[]": shared_snap, "a[50001]": "y"}, opts)
    assert snap_result == {"a": ["s", "x", "y"], "c": ["s", "x"]}
    assert snap_result["a"] is not snap_result["c"]
    assert shared_snap == ["s"]
    _assert_plain(snap_result)

    # `[c]` without an existing target keeps the live alias, while `[c]` into `c: []` merges into `c`.
    shared_alias = ["s"]
    alias_result = decode({"a": shared_alias, "a[50000]": "x", "[c]": shared_alias, "a[50001]": "y"}, opts)
    assert alias_result == {"a": ["s", "x", "y"], "c": ["s", "x", "y"]}
    assert alias_result["a"] is alias_result["c"]
    assert shared_alias == ["s"]

    shared_into_empty = ["s"]
    empty_result = decode(
        {"a": shared_into_empty, "c": [], "a[50000]": "x", "[c]": shared_into_empty, "a[50001]": "y"}, opts
    )
    assert empty_result == {"a": ["s", "x", "y"], "c": ["s", "x"]}
    assert empty_result["a"] is not empty_result["c"]
    assert shared_into_empty == ["s"]

    assert max_entries <= 3


def test_promoted_sparse_list_self_merge_nested_cycles_and_overflow_controls() -> None:
    # Self-merge via `[a]` and `a[]`
    for key in ("[a]", "a[]"):
        shared = ["s"]
        res = decode({"a": shared, "a[17]": "x", key: shared})
        assert res == {"a": ["s", "x", "s", "x"]}
        assert shared == ["s"]
        _assert_plain(res)

    # Nested dict/list alias source and overflow append collision
    shared_nested = ["s"]
    nested_res = decode({"a": shared_nested, "d": {"inner": []}, "a[17]": "x", "[d]": {"inner": shared_nested}})
    assert nested_res == {"a": ["s", "x"], "d": {"inner": ["s", "x"]}}
    assert shared_nested == ["s"]
    _assert_plain(nested_res)

    shared_ov = ["s"]
    ov_res = decode({"a": shared_ov, "a[17]": "x", "o[0]": "k", "o[20]": "m", "[o]": [shared_ov], "a[18]": "y"})
    # The appended list is the one `a` holds, so the later `a[18]` shows in both, as in Node `qs`.
    assert ov_res == {"a": ["s", "x", "y"], "o": {"0": "k", "20": "m", "21": ["s", "x", "y"]}}
    assert ov_res["o"]["21"] is ov_res["a"]
    assert shared_ov == ["s"]
    _assert_plain(ov_res)

    # `c[]` enforces `list_limit` on the promoted list's length (matching Node `[].concat(s)`)
    shared_soft = ["s"]
    soft_res = decode({"a": shared_soft, "c": [], "a[19]": "x", "a[]": "z", "c[]": shared_soft})
    assert soft_res == {"a": ["s", "x", "z"], "c": {"0": "s", "19": "x", "20": "z"}}
    assert shared_soft == ["s"]

    shared_strict = ["s"]
    with pytest.raises(ValueError, match="List limit exceeded"):
        decode(
            {"a": shared_strict, "c": [], "a[19]": "x", "a[]": "z", "c[]": shared_strict},
            DecodeOptions(raise_on_limit_exceeded=True),
        )
    assert shared_strict == ["s"]

    # Numeric root `0[]` sees promoted inner list length for strict `list_limit`
    inner_strict = ["s"]
    outer_strict = [inner_strict]
    with pytest.raises(ValueError, match="List limit exceeded"):
        decode(
            {"a": inner_strict, "a[19]": "x", "a[]": "z", "0[]": outer_strict},
            DecodeOptions(raise_on_limit_exceeded=True),
        )
    assert inner_strict == ["s"]

    # Cyclic promoted list (self-merge and cross-target merge) and cyclic dict+promoted list terminate cleanly
    cyclic_list: t.List[t.Any] = ["s"]
    cyclic_list.append(cyclic_list)
    cyc_self = decode({"a": cyclic_list, "a[17]": "x", "[a]": cyclic_list})
    assert cyc_self["a"][0] == "s"
    assert cyc_self["a"][1] is cyc_self["a"]
    assert cyc_self["a"][2:] == ["x", "s", "x"]
    assert len(cyclic_list) == 2 and cyclic_list[1] is cyclic_list

    cyc_snap = decode({"a": cyclic_list, "a[17]": "x", "c[]": cyclic_list})
    assert cyc_snap["a"][1] is cyc_snap["a"]
    assert cyc_snap["c"][1] is cyc_snap["a"]
    assert cyc_snap["c"][0] == "s" and cyc_snap["c"][2] == "x"

    cyclic_dict: t.Dict[str, t.Any] = {}
    cyclic_holder: t.List[t.Any] = [cyclic_dict]
    cyclic_dict["0"] = cyclic_holder
    cyc_mixed = decode({"a": cyclic_holder, "b": cyclic_dict, "a[17]": "x", "[b]": cyclic_holder})
    assert cyc_mixed["a"][1] == "x"
    assert cyc_mixed["b"]["17"] == "x"
    assert list(cyclic_dict.keys()) == ["0"]

    # Rollback on promoted source merge when target exceeds `list_limit` (strict and soft)
    shared_rb = ["s"]
    target_rb = [f"v{i}" for i in range(19)]
    with pytest.raises(ValueError, match="List limit exceeded"):
        decode(
            {"a": shared_rb, "b": target_rb, "c": target_rb, "a[19]": "x", "[b]": shared_rb},
            DecodeOptions(list_limit=20, raise_on_limit_exceeded=True),
        )
    assert shared_rb == ["s"] and len(target_rb) == 19

    soft_rb = decode(
        {"a": shared_rb, "b": target_rb, "c": target_rb, "a[19]": "x", "[b]": shared_rb},
        DecodeOptions(list_limit=20),
    )
    assert isinstance(soft_rb["b"], dict) and len(soft_rb["b"]) == 21
    assert soft_rb["c"] == target_rb
    assert soft_rb["a"] == ["s", "x"]


@pytest.mark.parametrize("index", [17, 18, 19])
@pytest.mark.parametrize("hard", [False, True])
def test_promoted_bracket_snapshot_drops_conflict_state(index: int, hard: bool) -> None:
    opts = DecodeOptions(raise_on_limit_exceeded=hard)

    # `c[]` produces a detached plain list snapshot (dropping conflict state like Node `[].concat`).
    s = decode("x[k]=q&x=v")["x"]
    snap_res = decode({"a": s, f"a[{index}]": "x", "c[]": s, "c[k]": "val", "[c]": "end"}, opts)
    expected_dict = {"0": {"k": "q"}, "1": "v", str(index): "x", "k": "val"}
    assert snap_res["c"] == [expected_dict, "end"]
    assert s == [{"k": "q"}, "v"]

    # Plain live alias `[c]` preserves conflict state consistently across dense (17) and sparse (18, 19).
    s_live = decode("x[k]=q&x=v")["x"]
    if index == 19 and hard:
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode({"a": s_live, f"a[{index}]": "x", "[c]": s_live, "c[k]": "val", "c": "end"}, opts)
    else:
        live_res = decode({"a": s_live, f"a[{index}]": "x", "[c]": s_live, "c[k]": "val", "c": "end"}, opts)
        assert live_res["c"] == {**expected_dict, str(index + 1): "end"}
    assert s_live == [{"k": "q"}, "v"]


@pytest.mark.parametrize("index", [16, 17])
@pytest.mark.parametrize("key", ["[c]", "c[]"])
def test_list_into_shared_mapping_uses_one_policy_across_promotion_threshold(index: int, key: str) -> None:
    # Plain shared dict: both dense (16) and promoted sparse (17) update the owned dict in place like Node.
    s, d = ["s"], {"k": 1}
    res = decode({"a": s, "c": d, "b": d, f"a[{index}]": "x", key: s, "b[later]": "y", "c[more]": "z"})
    assert res["c"] is res["b"]
    assert res["c"] == {"k": 1, "0": "s", str(index): "x", "later": "y", "more": "z"}
    assert s == ["s"] and d == {"k": 1}

    # Independent list source (non-aliased) shares the same owned dict policy.
    d_ind = {"k": 1}
    ind_res = decode({"c": d_ind, "b": d_ind, f"c[{index}]": "x", "b[later]": "y"})
    assert ind_res["c"] is ind_res["b"]
    assert ind_res["c"] == {"k": 1, str(index): "x", "later": "y"}
    assert d_ind == {"k": 1}

    # Shared ConflictDict target preserves identity consistently across 16 and 17.
    s_cf = ["s"]
    cf = decode("m[k]=1&m=v&m[n]=2")["m"]
    cf_res = decode({"a": s_cf, "c": cf, "b": cf, f"a[{index}]": "x", key: s_cf, "b[later]": "y"})
    assert cf_res["c"] is cf_res["b"]
    assert cf_res["c"]["later"] == "y"
    assert cf_res["c"][str(index)] == "x"

    # Shared named OverflowDict target preserves identity consistently across 16 and 17.
    s_ov = ["s"]
    ov_named = decode("m[25]=1&m[n]=2")["m"]
    ov_res = decode({"a": s_ov, "c": ov_named, "b": ov_named, f"a[{index}]": "x", key: s_ov, "b[later]": "y"})
    assert ov_res["c"] is ov_res["b"]
    assert ov_res["c"]["later"] == "y"
    assert ov_res["c"][str(index)] == "x"

    # Unnamed OverflowDict still uses overflow append semantics (ov_iter) consistently across 16 and 17.
    s_un = ["s"]
    ov_unnamed = decode("m[0]=p&m[25]=q")["m"]
    un_res = decode({"a": s_un, "c": ov_unnamed, "b": ov_unnamed, f"a[{index}]": "x", key: s_un})
    assert un_res["c"] is un_res["b"]
    assert un_res["c"] == {"0": "p", "25": "q", "26": "s", str(index): "x"}
