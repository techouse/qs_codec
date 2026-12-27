"""Regression tests for decoder mistakes that reviews of other ``qs`` ports found.

Expected outputs are those of Node ``qs`` 6.17.2.
"""

import copy
import typing as t

import pytest

from qs_codec import Charset, DecodeKind, DecodeOptions, decode
from qs_codec.models.undefined import Undefined
from qs_codec.utils.merge_support import SparseList


def _assert_no_helpers(value: t.Any, seen: t.Optional[t.Set[int]] = None) -> None:
    """Fail on a sparse list or an ``Undefined`` anywhere, the caller's own kinds of collection included."""
    seen = set() if seen is None else seen
    assert not isinstance(value, (SparseList, Undefined))
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, dict):
        for item in value.values():
            _assert_no_helpers(item, seen)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _assert_no_helpers(item, seen)


@pytest.mark.parametrize("strict_merge", [True, False])
@pytest.mark.parametrize(
    "query,list_limit,expected",
    [
        ("a[1]=x&a[]=A&a[]=B&a[]=C", 2, {"0": "A", "1": "x", "2": "B", "3": "C"}),
        ("a[2]=x&a[1]=w&a[]=A&a[]=B&a[]=C&a[]=D", 3, {"0": "A", "1": "w", "2": "x", "3": "B", "4": "C", "5": "D"}),
    ],
)
def test_pushes_into_an_overflowed_list_fill_free_indices_as_they_come(
    query: str, list_limit: int, expected: t.Dict[str, str], strict_merge: bool
) -> None:
    assert decode(query, DecodeOptions(list_limit=list_limit, strict_merge=strict_merge)) == {"a": expected}


@pytest.mark.parametrize(
    "custom",
    [{"k"}, frozenset(["k"]), ("k",), ["k"], object()],
    ids=["set", "frozenset", "tuple", "list", "object"],
)
@pytest.mark.parametrize(
    "query",
    [
        "a=T&a[5]=x",
        "a[5]=x&a=T",
        "a[5]=T&a[5]=x",
        "a[5]=T&a[5]=T",
        "a=T&a[]=x",
        "a=T&a[0][]=t&a[5]=x",
        "a[900000]=T&a=T",
        "a=T&a[b]=x&a[900000]=y",
    ],
)
def test_custom_decoder_values_carry_no_helpers_and_are_not_written_to(custom: t.Any, query: str) -> None:
    original = custom if type(custom) is object else copy.deepcopy(custom)

    def decoder(value: t.Optional[str], charset: t.Optional[Charset] = None, *, kind: DecodeKind) -> t.Any:
        return custom if value == "T" else value

    result = decode(query, DecodeOptions(decoder=decoder, list_limit=1_000_000))

    _assert_no_helpers(result)
    assert custom == original
    assert isinstance(result["a"], (list, dict))
    if isinstance(result["a"], list):
        result["a"].append("more")  # still an ordinary list


@pytest.mark.parametrize(
    "value",
    [
        {"a": {1, 2}, "a[5]": "x"},
        {"a": ("p",), "a[5]": "x"},
        {"a": ("p",), "a[900000]": "x"},
        {"a": ["p"], "a[5]": "x", "a[]": "y"},
        {"a": ["p"], "a[900000]": "x"},
        {"a": (["p"], {"k": ["q"]}), "a[0][]": "y", "a[1][k][]": "z"},
        {"a": {"b": ["p"]}, "a[b][900000]": "x", "a[b][]": "y"},
        {"a[5]": "x", "a[0]": {1, 2}},
    ],
)
def test_mapping_input_is_never_written_to(value: t.Dict[str, t.Any]) -> None:
    original = copy.deepcopy(value)

    result = decode(value, DecodeOptions(list_limit=1_000_000))

    assert value == original
    _assert_no_helpers(result)
    assert isinstance(result["a"], list) or isinstance(result["a"], dict)
