"""Containers that one input holds in several places: how much a decode may merge and copy them."""

import typing as t

import pytest

from qs_codec import DecodeOptions, decode
from qs_codec.utils import merge_support
from qs_codec.utils.merge_support import MAX_MERGED_ENTRIES, MergeBudget, SparseList

LIMIT_ERROR = "Merge limit exceeded"


@pytest.fixture(autouse=True)
def _fail_instead_of_running_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a test that goes on counting far past the limit, whatever the limit itself does."""
    spend = MergeBudget.spend
    seen = 0

    def capped(budget: MergeBudget, container: t.Any) -> None:
        nonlocal seen
        seen += len(container.entries) if isinstance(container, SparseList) else len(container)
        assert seen < 2_000_000, "the merge limit did not stop the decode"
        spend(budget, container)

    monkeypatch.setattr(MergeBudget, "spend", capped)


def _options(container: t.Any, **options: t.Any) -> DecodeOptions:
    """Decode every ``S`` to the same ``container``, as a decoder with a cache would."""

    def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
        return container if value == "S" else value

    return DecodeOptions(decoder=decoder, **options)


def _pairs(count: int) -> str:
    """Build a query that merges ``S`` into itself ``count`` times."""
    return "&".join(["a=S"] * count + ["a[]=S"] * count + ["a[x]=1"])


def _shared_rows(count: int) -> t.Dict[str, t.Any]:
    """Build a mapping that merges one container into ``count`` different ones."""
    return {"a": [{"n": str(i)} for i in range(count)], "a[]": [{"id": "1"}] * count}


_LIST = ["v"] * 100
_DICT = {f"k{i}": "v" for i in range(100)}
_WIDE = {"list_limit": 1_000}
# For each step that copies or scans a container: a mapping input that reaches it, and the options to use.
_COPIES: t.Dict[str, t.Tuple[t.Dict[str, t.Any], t.Dict[str, t.Any]]] = {
    "list spread after a value": ({"a": "x", "[a]": _LIST}, {}),
    "overflow mapping spread after a value": ({"a": "x", "[a]": ",".join("v" * 100)}, {"comma": True}),
    "list turned into an overflow mapping": ({"a": _LIST, "a[100]": "x"}, {}),
    "list turned into a mapping": ({"a": _LIST, "a[k]": "x"}, {}),
    "mapping turned into an overflow mapping": ({"a": _DICT, "a[100]": "x"}, {}),
    "value appended past the list limit": ({"a": _LIST, "[a]": "x"}, {}),
    "list merged past the list limit": ({"a": _LIST, "[a]": ["x"]}, {}),
    "list made sparse": ({"a": _LIST, "a[200]": "x"}, _WIDE),
    "tuple merged into": ({"a": tuple(_LIST), "[a]": ["x"]}, _WIDE),
    "tuple appended to": ({"a": tuple(_LIST), "[a]": "x"}, _WIDE),
    "list scanned before a list": ({"a": _LIST, "[a]": ["x"]}, {"parse_lists": False, "list_limit": 1_000}),
    "list scanned before a value": ({"a": _LIST, "[a]": "x"}, {"parse_lists": False, "list_limit": 1_000}),
    "list copied by a [] key": ({"a[]": _LIST}, _WIDE),
}


_MAPPING: t.Dict[str, t.Any] = {}
_TUPLE = ("v",)
# Each way for a mapping input to hold a container in several places.
_SHARING: t.Dict[str, t.Dict[str, t.Any]] = {
    "mapping under two keys": {"s": _MAPPING, "t": _MAPPING},
    "tuple under two keys": {"s": _TUPLE, "t": _TUPLE},
    "mapping in two tuples": {"s": (_MAPPING,), "t": (_MAPPING,)},
    "tuple in two tuples": {"s": (_TUPLE,), "t": (_TUPLE,)},
    "tuple twice in one tuple": {"s": (_TUPLE, _TUPLE)},
}


class TestMergeBudget:
    """The cases with small inputs come first: they fail quickly when something is not counted."""

    def test_each_merge_and_copy_costs_its_entries_plus_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES_FACTOR", 0)
        # `a[]` copies its list (1 + 10), then merges its wrapper (1 + 1), that list (1 + 10) and the shared container
        # ten times (1 + 1 each).
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 44)
        rows = decode(_shared_rows(10), DecodeOptions(list_limit=100))["a"]
        assert rows == [{"n": str(i), "id": "1"} for i in range(10)]

        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 43)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_shared_rows(10), DecodeOptions(list_limit=100))

    def test_repeated_merges_stop_at_the_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = decode(_pairs(12), _options({"k": "v"}))
        assert len(result["a"]["0"]["k"]) == 2**12

        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 1_000)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_pairs(12), _options({"k": "v"}))

    def test_merges_of_a_self_reference_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        query = "a[]=S&a[0]=S&a=S&a[0]=S"
        first = decode(query, _options({"k": "v"}))["a"]["0"]
        assert first["0"] is first

        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES_FACTOR", 0)
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 10)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(query, _options({"k": "v"}))

    def test_the_limit_grows_with_the_input(self) -> None:
        count = 65_537
        assert 2 * count > MAX_MERGED_ENTRIES
        rows = decode(_shared_rows(count), DecodeOptions(list_limit=count))["a"]
        assert len(rows) == count and rows[-1] == {"n": str(count - 1), "id": "1"}

    def test_long_keys_raise_the_limit(self) -> None:
        # 12,000 keys of 7 segments cost 14 entries each, past ten times the 12,000 entries.
        query = "&".join(f"a[b][c][d][e][f][{i}k]=S" for i in range(12_000))
        result = decode(query, _options({"k": "v"}, parameter_limit=12_000, depth=10))
        assert len(result["a"]["b"]["c"]["d"]["e"]["f"]) == 12_000

    def test_nothing_is_counted_without_a_shared_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(*_: t.Any) -> None:
            raise AssertionError("counted a merge")

        monkeypatch.setattr(MergeBudget, "spend", fail)
        assert decode("a=1&a[]=2&a[x]=3&b[c]=4&b[c]=5")["b"] == {"c": ["4", "5"]}
        assert decode({"a": [{"k": "v"}], "a[]": [{"k": "w"}]}) == {"a": [{"k": ["v", "w"]}]}
        with pytest.raises(AssertionError, match="counted a merge"):
            decode("a[0]=S&a[]=S", _options({"k": "v"}))

    @pytest.mark.parametrize("value, options", _COPIES.values(), ids=_COPIES.keys())
    def test_every_copy_and_scan_counts(
        self, monkeypatch: pytest.MonkeyPatch, value: t.Dict[str, t.Any], options: t.Dict[str, t.Any]
    ) -> None:
        """Each input has one step that reads 100 entries of a container other than by merging from it."""
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES_FACTOR", 0)
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 50)
        assert decode(value, DecodeOptions(**options))

        shared: t.Dict[str, t.Any] = {}
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({**value, "s": shared, "t": shared}, DecodeOptions(**options))

    @pytest.mark.parametrize("sharing", _SHARING.values(), ids=_SHARING.keys())
    def test_every_way_of_sharing_a_container_is_noticed(
        self, monkeypatch: pytest.MonkeyPatch, sharing: t.Dict[str, t.Any]
    ) -> None:
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES_FACTOR", 0)
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 50)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({"a": _LIST, "a[k]": "x", **sharing})

    def test_copies_count_at_the_normal_limit(self) -> None:
        # `S` comes to hold 4,096 entries, then a value meets it at 40 keys: each copies it.
        keys = [f"p{i}[k]=x&p{i}=S" for i in range(40)]
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(f"{_pairs(12)}&{'&'.join(keys)}", _options({"k": "v"}))

    def test_tuple_entries_are_part_of_the_input_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 100)
        shared: t.Dict[str, t.Any] = {}
        result = decode({"a": ["x"], "[a]": ("y",) * 1_000, "s": shared, "t": shared}, DecodeOptions(list_limit=2_000))
        assert len(result["a"]) == 1_001

    def test_split_strings_are_part_of_the_input_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", 100)
        shared: t.Dict[str, t.Any] = {}
        value = {"a": ["x"], "[a]": ",".join("y" * 1_000), "s": shared, "t": shared}
        assert len(decode(value, DecodeOptions(comma=True, list_limit=2_000))["a"]) == 1_001

    @pytest.mark.parametrize("list_limit", [0, 1])
    @pytest.mark.parametrize(
        "query",
        [
            "a=S,S&a[]=y,z&a[0]=S,S&a[]=S,S,S",
            "a=S,S,S&a[]=y,z&a[1]=S,S,S&a[]=S,S,S",
            "a[2]=S&a=S&a=S,S,S&a[]=S,S,S&a[]=y,z&a[0]=S&a[]=S,S",
        ],
    )
    def test_comma_queries_finish_or_raise(self, query: str, list_limit: int) -> None:
        shared = {"k": "v"}
        options = _options(shared, comma=True, list_limit=list_limit)
        try:
            assert decode(query, options)["a"]
        except ValueError as error:
            assert LIMIT_ERROR in str(error)
        assert shared == {"k": "v"}

    def test_a_comma_query_past_the_limit_raises(self) -> None:
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("a=S,S&a[]=y,z&a[0]=S,S&a[]=S,S,S", _options({"k": "v"}, comma=True, list_limit=1))

    def test_an_error_leaves_the_containers_and_the_next_decode_alone(self) -> None:
        shared = {"k": "v"}
        options = _options(shared)
        for _ in range(2):
            with pytest.raises(ValueError, match=LIMIT_ERROR):
                decode(_pairs(18), options)
            assert shared == {"k": "v"}
            assert decode("a=S", options) == {"a": {"k": "v"}}

    @pytest.mark.parametrize("raise_on_limit_exceeded, list_limit", [(False, 20), (False, 100), (True, 200_000)])
    def test_mapping_input_raises_whatever_the_options_say(
        self, raise_on_limit_exceeded: bool, list_limit: int
    ) -> None:
        shared = {"k": "v"}
        value = {"a": [shared] * 18, "a[]": [shared] * 18, "a[x]": "1"}
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value, DecodeOptions(raise_on_limit_exceeded=raise_on_limit_exceeded, list_limit=list_limit))
        assert shared == {"k": "v"}
