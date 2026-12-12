"""Indexed entries (``a[5]=x``) are not materialized as dense lists while they are parsed and merged.

The expected values are those of Node ``qs`` 6.17.2.
"""

import copy
import typing as t

import pytest

from qs_codec import DecodeOptions, decode
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.merge_support import SparseSingleList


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


@pytest.mark.parametrize("reverse", [False, True])
def test_merging_indexed_entries_does_not_materialize_the_holes_of_each_one(
    monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    calls = 0
    to_list = SparseSingleList.to_list

    def counting_to_list(self: SparseSingleList) -> t.List[t.Any]:
        nonlocal calls
        calls += 1
        return to_list(self)

    monkeypatch.setattr(SparseSingleList, "to_list", counting_to_list)
    indices = range(1, 201)
    query = "&".join(f"a[{i}]={i}" for i in (reversed(indices) if reverse else indices))

    assert decode(query, DecodeOptions(list_limit=1000)) == {"a": [str(i) for i in indices]}
    # only the first entry, which becomes the list the others are merged into
    assert calls == 1


def test_dense_form_has_undefined_in_every_hole() -> None:
    assert SparseSingleList(2, "x").to_list() == [UNDEFINED, UNDEFINED, "x"]
