"""Containers that one input holds in several places: how much a decode may merge and copy them."""

import typing as t

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.models.overflow_dict import OverflowDict
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils import merge_budget
from qs_codec.utils.merge_budget import MAX_MERGED_ENTRIES, MergeBudget

LIMIT_ERROR = "Merge limit exceeded"


@pytest.fixture(autouse=True)
def _fail_instead_of_running_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a test that goes on counting far past the limit, whatever the limit itself does."""
    spend = MergeBudget.spend
    seen = 0

    def capped(budget: MergeBudget, container: t.Any) -> None:
        nonlocal seen
        seen += len(container)
        assert seen < 2_000_000, "the merge limit did not stop the decode"
        spend(budget, container)

    monkeypatch.setattr(MergeBudget, "spend", capped)


def _options(container: t.Any, **options: t.Any) -> DecodeOptions:
    """Decode every ``S`` to the same ``container``, as a decoder with a cache would."""

    def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
        return container if value == "S" else value

    return DecodeOptions(decoder=decoder, **options)


def _named(monkeypatch: pytest.MonkeyPatch, limit: int, **options: t.Any) -> DecodeOptions:
    """Decode ``L`` to one 100-item list and ``S`` to one dictionary, with a low limit."""
    _low_limit(monkeypatch, limit)
    containers = {"L": ["v"] * 100, "S": {"k": "v"}}

    def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
        return containers.get(value, value) if value else value

    return DecodeOptions(decoder=decoder, **options)


def _pairs(count: int) -> str:
    """Build a query that merges ``S`` into itself ``count`` times."""
    return "&".join(["a=S"] * count + ["a[]=S"] * count + ["a[x]=1"])


def _shared_rows(count: int) -> t.Dict[str, t.Any]:
    """Build a mapping that merges one container into ``count`` different ones."""
    return {"a": [{"n": str(i)} for i in range(count)], "a[]": [{"id": "1"}] * count}


_LIST = ["v"] * 100
_TUPLE = ("v",) * 100
_DICT = {f"k{i}": "v" for i in range(100)}
_OVERFLOW = OverflowDict({str(i): "v" for i in range(100)}, max_index=99)
_HOLES = [UNDEFINED] * 100 + ["v"]
_WIDE = {"list_limit": 1_000}
_NO_LISTS = {"parse_lists": False, "list_limit": 1_000}
# For each step that reads or copies a container: a mapping input that reaches it, and the options to use.
_STEPS: t.Dict[str, t.Tuple[t.Dict[str, t.Any], t.Dict[str, t.Any]]] = {
    "list merged into a list": ({"a": ["x"], "[a]": _LIST}, _WIDE),
    "list spread after a value": ({"a": "x", "[a]": _LIST}, {}),
    "overflow mapping spread after a value": ({"a": "x", "[a]": _OVERFLOW}, {}),
    "list turned into a mapping": ({"a": _LIST, "a[k]": "x"}, {}),
    "mapping copied to take a list": ({"a": _DICT, "[a]": ["x"]}, {}),
    "overflow mapping copied to take a value": ({"a": _OVERFLOW, "[a]": "x"}, {}),
    "mapping copied for a value": ({"a": _DICT, "[a]": "x"}, {}),
    "mapping copied for a string": ({"a": _DICT, "[a]": "x"}, {"strict_merge": False}),
    "mapping turned into an overflow mapping": ({"a": _DICT, "[a]": OverflowDict({"0": "v"}, max_index=0)}, {}),
    "value appended past the list limit": ({"a": _LIST, "[a]": "x"}, {}),
    "list merged past the list limit": ({"a": _LIST, "[a]": ["x"]}, {}),
    "tuple merged into": ({"a": _TUPLE, "[a]": ["x"]}, _WIDE),
    "tuple appended to": ({"a": _TUPLE, "[a]": "x"}, _WIDE),
    "list with holes, lists off": ({"a": _LIST + [UNDEFINED], "[a]": "x"}, _NO_LISTS),
    "list copied by a [] key": ({"a[]": _LIST}, _WIDE),
    "list from the input with holes merged into": ({"a": _HOLES, "[a]": ["x"]}, {}),
    "list from the input with holes appended to": ({"a": _HOLES, "[a]": "x"}, {}),
    "list from the input searched for holes": ({"a": _LIST, "[a]": "x"}, _NO_LISTS),
    "tuple from the input with holes": ({"a": tuple(_HOLES), "[a]": "x"}, {}),
}
_PAIRS = ["v"] * 10
_MAPPING: t.Dict[str, t.Any] = {}
_PAIR = ("v",)
# Each way for a mapping input to hold a container in several places.
_SHARING: t.Dict[str, t.Dict[str, t.Any]] = {
    "mapping under two keys": {"s": _MAPPING, "t": _MAPPING},
    "tuple under two keys": {"s": _PAIR, "t": _PAIR},
    "mapping in two tuples": {"s": (_MAPPING,), "t": (_MAPPING,)},
    "tuple in two tuples": {"s": (_PAIR,), "t": (_PAIR,)},
    "tuple twice in one tuple": {"s": (_PAIR, _PAIR)},
}


class _ReadOnceMapping(t.Mapping[str, t.Any]):
    """A mapping whose entries can be read once."""

    def __init__(self) -> None:
        self._items = iter([("x", "1"), ("y", "2")])

    def __getitem__(self, key: str) -> t.Any:
        raise KeyError(key)

    def __iter__(self) -> t.Iterator[str]:
        return (key for key, _ in self._items)

    def __len__(self) -> int:
        return 2

    def items(self) -> t.Any:
        return self._items


class _ReadOnceDict(t.Dict[str, t.Any]):
    """A dictionary whose own methods give its entries once."""

    def __init__(self) -> None:
        super().__init__(x="1", y="2")
        self._read = False

    def items(self) -> t.Any:
        first, self._read = not self._read, True
        return super().items() if first else iter(())


class _ReadOnceList(t.List[str]):
    """A list whose own iterator gives its entries once."""

    def __init__(self) -> None:
        super().__init__(["1", "2"])
        self._read = False

    def __iter__(self) -> t.Iterator[str]:
        first, self._read = not self._read, True
        return super().__iter__() if first else iter(())


def _low_limit(monkeypatch: pytest.MonkeyPatch, entries: int, factor: int = 0) -> None:
    monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES_FACTOR", factor)
    monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", entries)


def _sharing(value: t.Dict[str, t.Any]) -> t.Dict[str, t.Any]:
    """Return a mapping input with a container in two places, which turns the limit on."""
    shared: t.Dict[str, t.Any] = {}
    return {**value, "s": shared, "t": shared}


class TestMergeBudget:
    """The cases with small inputs come first: they fail quickly when something is not counted."""

    @pytest.mark.parametrize("value, options", _STEPS.values(), ids=_STEPS.keys())
    def test_every_merge_and_copy_counts(
        self, monkeypatch: pytest.MonkeyPatch, value: t.Dict[str, t.Any], options: t.Dict[str, t.Any]
    ) -> None:
        """Each input has one step that reads or copies 100 entries."""
        _low_limit(monkeypatch, 50)
        assert decode(value, DecodeOptions(**options))

        shared: t.Dict[str, t.Any] = {}
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({**value, "s": shared, "t": shared}, DecodeOptions(**options))

    def test_the_keys_of_a_mapping_walked_through_count_a_hundredth(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        value = _sharing({"a": _DICT, "a[k]": "x"})
        assert decode(value)

        monkeypatch.setattr(merge_budget, "_WALKED_PER_ENTRY", 1)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value)

    @pytest.mark.parametrize(
        "query",
        ["&".join(f"a[{i}]=x" for i in range(60)), "&".join(["a=x"] * 100 + ["a[0]=y"])],
        ids=["built by indices", "values of one key"],
    )
    def test_a_list_decode_built_is_walked_at_a_hundredth(self, monkeypatch: pytest.MonkeyPatch, query: str) -> None:
        _low_limit(monkeypatch, 300)
        options = _options({"k": "v"}, list_limit=1_000)
        assert decode(f"s=S&t=S&{query}", options)

        monkeypatch.setattr(merge_budget, "_WALKED_PER_ENTRY", 1)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(f"s=S&t=S&{query}", options)

    def test_a_list_a_custom_decoder_returned_is_walked_in_full(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        containers = {"H": _HOLES, "S": {}}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        assert decode("a=H&a[0]=x", options)

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("s=S&t=S&a=H&a[0]=x", options)

    @pytest.mark.parametrize("key", ["a[]y", "a[][]y"])
    def test_a_copy_of_a_joined_list_is_not_counted_again(self, key: str) -> None:
        # The query reads each as a `[]` key only once its 50 values are joined, which counted them.
        options = _options(["v"] * 1_000, list_limit=10_000_000)
        assert len(decode("&".join([f"{key}=S"] * 50), options)["a"]) == 50_000

    def test_a_copy_of_a_copy_is_not_counted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        assert len(decode(_sharing({"a[][]": _LIST}), DecodeOptions(**_WIDE))["a"]) == 100

    @pytest.mark.parametrize(
        "query, options",
        [
            ("&".join(["a=M"] * 150), {}),
            ("&".join(["a=1"] + ["a[]=M"] * 150), {"list_limit": 10_000_000}),
            ("&".join(["a=B"] * 12 + ["z=O"] * 2), {}),
            ("&".join(["a=L"] * 95), {"comma": True}),
            ("&".join(f"p{i}[={'k' * 195}]=L&p{i}[={'k' * 195}]=x" for i in range(101)), {}),
        ],
        ids=["one mapping per element", "[] values", "byte arrays", "comma group", "keys that hold ="],
    )
    def test_ordinary_use_of_cached_values_is_decoded(self, query: str, options: t.Dict[str, t.Any]) -> None:
        cached: t.Dict[str, t.Any] = {"L": ["v"] * 1_000, "M": {f"k{i}": "v" for i in range(1_000)}, "O": ["v"]}

        def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
            if value == "B":
                return bytearray(10_000)
            return cached.get(value, value) if value else value

        assert decode(query, DecodeOptions(decoder=decoder, **options))

    def test_a_list_inside_a_decoder_container_is_walked_in_full(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        containers = {"H": {"k": _HOLES}, "S": {}}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        assert decode("a=H&a[k][0]=x", options)

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("s=S&t=S&a=H&a[k][0]=x", options)

    def test_a_list_decode_built_stays_one_when_merged_into(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Three merges walk the 100 values of `a`, which is three entries and not three hundred.
        _low_limit(monkeypatch, 150)
        query = "s=S&t=S&" + "&".join(["a=x"] * 100 + ["a[0]=y", "a[1]=y", "a[2]=y"])
        assert decode(query, _options({"k": "v"}, list_limit=1_000))

    def test_a_comma_list_past_the_list_limit_is_walked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        options = _options({}, comma=True, list_limit=20)
        query = "a=" + ",".join("y" * 10_000)
        assert decode(query, options)

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(f"s=S&t=S&{query}", options)

    def test_a_walk_and_a_copy_of_one_list_both_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # With lists off the list is searched for holes, then copied into a dictionary.
        _low_limit(monkeypatch, 150)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_sharing({"a": _LIST + [UNDEFINED], "[a]": "x"}), DecodeOptions(**_NO_LISTS))

    @pytest.mark.parametrize("last", ["[a]=y", "a[0]=y"], ids=["value appended", "list merged"])
    def test_a_list_decode_built_is_copied_in_full_as_it_goes_past_the_list_limit(
        self, monkeypatch: pytest.MonkeyPatch, last: str
    ) -> None:
        _low_limit(monkeypatch, 130)
        query = "s=S&t=S&" + "&".join(["a=x"] * 100 + [last])
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(query, _options({"k": "v"}, list_limit=100))

    @pytest.mark.parametrize(
        "from_input, entries", [(False, 1), (True, 100)], ids=["built by decode", "from the input"]
    )
    def test_what_a_hole_counts(self, monkeypatch: pytest.MonkeyPatch, from_input: bool, entries: int) -> None:
        holes = [UNDEFINED] * 100
        _low_limit(monkeypatch, 1 + entries)
        budget = MergeBudget()
        budget.shared = True
        if from_input:
            budget.mark(holes)
        budget.spend(holes)  # one for the list, and its holes

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            budget.spend([])

    def test_a_container_held_many_times_is_part_of_the_size_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 1)
        containers = {"L": _LIST, "N": [_LIST] * 50}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("n=N&" + "&".join(["a=L"] * 10), options)

    def test_commas_are_part_of_the_size_only_when_they_split(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50, 1)
        value = _sharing({"a": _LIST, "a[k]": "x", "b": _LIST, "b[k]": "x", "c": "," * 1_000})
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value)

    @pytest.mark.parametrize(
        "value",
        [{"a": _LIST, "[a]": "x"}, {"a": _LIST, "[a]": ["x"]}, {"a": tuple(_LIST), "[a]": ["x"]}],
        ids=["value appended", "list merged", "tuple merged"],
    )
    def test_a_list_from_the_input_is_counted_once_as_it_goes_past_the_list_limit(
        self, monkeypatch: pytest.MonkeyPatch, value: t.Dict[str, t.Any]
    ) -> None:
        _low_limit(monkeypatch, 150)
        assert len(decode(_sharing(value))["a"]) == 101

    def test_a_tuple_from_the_input_stays_a_list_from_the_input(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The tuple is searched and copied for `x`, and the list made of it is searched for `y`.
        value = _sharing({"a": tuple(_HOLES), "[a]": "x", "a[0]": "y"})
        _low_limit(monkeypatch, 250)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value)

    def test_a_list_within_the_list_limit_is_not_searched(self) -> None:
        # Nothing but `s` and `t` is held twice, and `a` is only copied for each index.
        value = _sharing({"a": ["v"] * 1_000, **{f"a[{i}]": "x" for i in range(200)}})
        assert len(decode(value, DecodeOptions(list_limit=5_000))["a"]) == 1_200

    def test_a_list_merged_past_the_list_limit_counts_in_full(self) -> None:
        # Each `a{i}[]` makes the one list longer than the limit: it is searched, then copied into an overflow mapping.
        items = ["v"] * 1_000
        value = {**{f"a{i}": items for i in range(200)}, **{f"a{i}[]": "x" for i in range(200)}}
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value, DecodeOptions(list_limit=1_000))

    def test_a_copied_list_counts_a_hundredth(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 200 copies of 1,000 entries and more are over 2,000 of them.
        value = _sharing({"a": ["v"] * 1_000, **{f"a[{i}]": "x" for i in range(200)}})
        _low_limit(monkeypatch, 2_000)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value, DecodeOptions(list_limit=5_000))

    def test_a_list_is_searched_only_once_it_is_longer_than_the_list_limit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _low_limit(monkeypatch, 500)
        value = _sharing({"a": ["v"] * 999, "a[0]": "x"})
        assert len(decode(value, DecodeOptions(list_limit=1_000))["a"]) == 1_000
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value, DecodeOptions(list_limit=999))

    def test_the_copy_of_a_list_is_not_kept(self, monkeypatch: pytest.MonkeyPatch) -> None:
        kept: t.List[t.Any] = []
        mark = MergeBudget.mark

        def watched(budget: MergeBudget, value: t.Any) -> None:
            kept.append(value)
            mark(budget, value)

        monkeypatch.setattr(MergeBudget, "mark", watched)
        decode(_sharing({"a": ["v"], **{f"a[{i}]": "x" for i in range(5)}}))
        assert len(kept) == 1  # only `a` as it was copied from the input

    @pytest.mark.parametrize("as_list", [True, False], ids=["list", "dictionary"])
    def test_copies_kept_by_nested_merges_stop_at_the_limit(
        self, monkeypatch: pytest.MonkeyPatch, as_list: bool
    ) -> None:
        # `target` holds itself, so each level of `source` keeps another copy of its 1,000 entries.
        target: t.Any = [] if as_list else {f"k{i}": "v" for i in range(1_000)}
        source: t.Any = "x"
        if as_list:
            target.extend([target] + ["v"] * 1_000)
        else:
            target["k"] = target
        for _ in range(500):
            source = [source] if as_list else {"k": source}
        most = 0
        hold = MergeBudget.hold

        def watched(budget: MergeBudget, *containers: t.Any) -> t.List[t.Tuple[int, int]]:
            nonlocal most
            held = hold(budget, *containers)
            most = max(most, budget._held)
            return held

        monkeypatch.setattr(MergeBudget, "hold", watched)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({"a": target, "[a]": source}, DecodeOptions(list_limit=10_000_000))
        assert 90_000 < most <= MAX_MERGED_ENTRIES

    def test_copies_of_a_source_kept_by_nested_merges_stop_at_the_limit(self) -> None:
        # `a[1][999]` builds a list of holes inside `a`, `a[1][0]` puts `a` into it, and `[c]` merges it deep into `c`.
        source: t.List[t.Any] = [[]]
        target: t.Any = "z"
        for _ in range(500):
            target = [0, [target]]
        value = {"a": source, "a[1][999]": "x", "a[1][0]": source, "c": target, "[c]": source}
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value, DecodeOptions(list_limit=1_000))

    def test_a_finished_merge_keeps_no_copy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Each `a[0][i]` merges the list into itself and keeps a second copy of its 1,000 entries until it is done.
        _low_limit(monkeypatch, 1_500)
        target: t.List[t.Any] = []
        target.extend([target] + ["v"] * 1_000)
        value = {"a": target, **{f"a[0][{i}]": "x" for i in range(20)}}
        assert decode(value, DecodeOptions(list_limit=10_000))

    def test_holes_in_a_decoder_list_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        containers = {"H": _HOLES, "S": {}}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("s=S&t=S&a=x&a=H", options)

    @pytest.mark.parametrize("sharing", _SHARING.values(), ids=_SHARING.keys())
    def test_every_way_of_sharing_a_container_is_noticed(
        self, monkeypatch: pytest.MonkeyPatch, sharing: t.Dict[str, t.Any]
    ) -> None:
        _low_limit(monkeypatch, 50)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({"a": _LIST, "a[k]": "x", **sharing})

    @pytest.mark.parametrize(
        "query, options",
        [
            ("a=x&a=L", {}),
            ("a=L&a=x", {}),
            ("a=L", {"comma": True}),
            ("a=L", {"charset": Charset.LATIN1, "interpret_numeric_entities": True}),
        ],
        ids=[
            "appended to the values of a key",
            "first value of a repeated key",
            "list past the list limit",
            "list read for numeric entities",
        ],
    )
    def test_every_copy_made_of_a_decoder_list_counts(
        self, monkeypatch: pytest.MonkeyPatch, query: str, options: t.Dict[str, t.Any]
    ) -> None:
        """These copies are made while the query is read, before there is anything to merge."""
        named = _named(monkeypatch, 50, **options)
        assert decode(query, named)

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(f"s=S&t=S&{query}", named)

    def test_text_made_of_a_container_is_not_counted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        shared = {f"k{i}": "v" for i in range(100)}
        options = _options(shared, comma=True, charset=Charset.LATIN1, interpret_numeric_entities=True)
        assert decode("a=S,S,S", options)

    def test_the_values_of_a_repeated_key_are_walked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The list `L` counts in full, and the list made of it and `x` is walked when `y` joins.
        named = _named(monkeypatch, 150)
        assert decode("s=S&t=S&a=L&a=x&a=y", named)

        monkeypatch.setattr(merge_budget, "_WALKED_PER_ENTRY", 1)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("s=S&t=S&a=L&a=x&a=y", named)

    def test_a_list_that_is_only_ever_copied_out_of_is_noticed_as_shared(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The result holds the items of `L` and no container twice.
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("a=L&a=L", _named(monkeypatch, 50))

    def test_a_shared_list_under_repeated_keys_stops_at_the_normal_limit(self) -> None:
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("&".join(["a=S"] * 200), _options(["v"] * 1_000))

    def test_what_is_copied_out_of_a_decoder_list_is_not_part_of_the_input_size(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        # The size is one key and 100 entries. The result has 2,000.
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("&".join(["a=S"] * 20), _options(["v"] * 100))

    def test_the_limit_follows_what_the_decoder_returns(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        assert len(decode("a=S&a=S&a=S", _options(["v"] * 50))["a"]) == 150

    @pytest.mark.parametrize(
        "outer", [{"k": ["v"] * 100}, [["v"] * 100], (["v"] * 100,)], ids=["dictionary", "list", "tuple"]
    )
    def test_containers_inside_a_decoder_container_are_part_of_the_input_size(
        self, monkeypatch: pytest.MonkeyPatch, outer: t.Any
    ) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        containers = {"L": ["v"] * 100, "N": outer}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        assert len(decode("n=N&" + "&".join(["a=L"] * 15), options)["a"]) == 1_500

    def test_each_entry_read_costs_one_and_each_container_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        value = {"a": "x", "[a]": _LIST, "s": _MAPPING, "t": _MAPPING}
        # `[a]` merges its wrapper (1 + 1) and spreads its list (1 + 100); `s` and `t` merge one wrapper each (1 + 1);
        # the four keys walked on the way are less than one entry.
        _low_limit(monkeypatch, 108)
        assert decode(value)

        _low_limit(monkeypatch, 107)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(value)

    def test_repeated_merges_stop_at_the_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert decode(_pairs(10), _options({"k": "v"}))

        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 1_000)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_pairs(10), _options({"k": "v"}))

    def test_repeated_merges_stop_at_the_normal_limit(self) -> None:
        with pytest.raises(ValueError, match=f"{LIMIT_ERROR}: Only {MAX_MERGED_ENTRIES} entries"):
            decode(_pairs(17), _options({"k": "v"}))

    def test_copies_stop_at_the_normal_limit(self) -> None:
        shared = ["v"] * 2_000
        query = "&".join(f"p{i}=S&p{i}[x]=1" for i in range(60))
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(query, _options(shared))

    @pytest.mark.parametrize(
        "query, options",
        [
            ("&".join(f"a[k{i}]=S" for i in range(1_000)), {}),
            ("&".join(f"k{i}[a]=S" for i in range(1_000)), {}),
            ("&".join(f"a[{i}]=S" for i in range(1_000)), {"list_limit": 2_000}),
            ("&".join(["a=S"] * 1_000), {}),
        ],
        ids=["keys under one parent", "top-level keys", "indices", "one key repeated"],
    )
    def test_ordinary_input_with_a_cached_container_is_decoded(self, query: str, options: t.Dict[str, t.Any]) -> None:
        """Walking what is merged into, holes included, grows with the square of the parameters."""
        assert decode(query, _options({"k": "v"}, **options))

    def test_the_limit_grows_with_the_input(self) -> None:
        count = 65_537
        assert 2 * count > MAX_MERGED_ENTRIES
        rows = decode(_shared_rows(count), DecodeOptions(list_limit=count))["a"]
        assert len(rows) == count and rows[-1] == {"n": str(count - 1), "id": "1"}

    def test_long_keys_raise_the_limit(self) -> None:
        # 8,000 keys of 7 segments cost 14 entries each and walk as many again, past ten times the 8,000 entries.
        query = "&".join(f"a[b][c][d][e][f][{i}k]=S" for i in range(8_000))
        result = decode(query, _options({"k": "v"}, parameter_limit=8_000, depth=10))
        assert len(result["a"]["b"]["c"]["d"]["e"]["f"]) == 8_000

    def test_nothing_is_counted_without_a_shared_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(*_: t.Any) -> None:
            raise AssertionError("counted")

        monkeypatch.setattr(MergeBudget, "spend", fail)
        monkeypatch.setattr(MergeBudget, "walk", fail)
        assert decode("a[]=x&a[b]=1&a=y&c=1,2", DecodeOptions(comma=True))
        assert decode({"a": [{"b": "1"}], "[a]": "x", "c": ("d",)})
        assert decode("a=S&a[b]=1", DecodeOptions(decoder=lambda v, *_, **__: {"k": "v"} if v == "S" else v))

    def test_tuple_entries_are_part_of_the_input_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        shared: t.Dict[str, t.Any] = {}
        result = decode({"a": ["x"], "[a]": ("y",) * 1_000, "s": shared, "t": shared}, DecodeOptions(list_limit=2_000))
        assert len(result["a"]) == 1_001

    def test_split_strings_are_part_of_the_input_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        shared: t.Dict[str, t.Any] = {}
        value = {"a": ["x"], "[a]": ",".join("y" * 1_000), "s": shared, "t": shared}
        assert len(decode(value, DecodeOptions(comma=True, list_limit=2_000))["a"]) == 1_001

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

    @pytest.mark.parametrize(
        "container, expected",
        [
            (_ReadOnceMapping, {"x": "1", "y": "2"}),
            (_ReadOnceDict, {"x": "1", "y": "2"}),
            (_ReadOnceList, ["1", "2"]),
        ],
        ids=["mapping", "dictionary subclass", "list subclass"],
    )
    def test_measuring_leaves_a_container_that_is_read_once(
        self, monkeypatch: pytest.MonkeyPatch, container: t.Callable[[], t.Any], expected: t.Any
    ) -> None:
        monkeypatch.setattr(merge_budget, "MAX_MERGED_ENTRIES", 100)
        containers = {"B": ["v"] * 300, "L": ["v"] * 100, "O": container()}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        # The third `L` passes 100 entries, so what was returned before it is measured while `o` is still unread.
        assert decode("b=B&o=O&a=L&a=L&a=L", options)["o"] == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            ("a=O&a=x", {}, ["1", "2", "x"]),
            ("a=O", {"comma": True, "list_limit": 1}, {"0": "1", "1": "2"}),
            ("a=O&a=x", {"interpret_numeric_entities": True, "charset": Charset.LATIN1}, ["1", "2", "x"]),
        ],
        ids=["key repeated", "comma past the list limit", "numeric entities"],
    )
    def test_counting_leaves_a_list_that_is_read_once(
        self, query: str, options: t.Dict[str, t.Any], expected: t.Any
    ) -> None:
        """Nothing is shared here: counting alone must not read the list."""
        returned = _ReadOnceList()
        decoder = lambda value, *_, **__: returned if value == "O" else value  # noqa: E731
        assert decode(query, DecodeOptions(decoder=decoder, **options))["a"] == expected

    def test_measuring_a_key_runs_no_user_code(self) -> None:
        class Key(str):
            def __str__(self) -> str:
                raise RuntimeError("called")

        assert decode(_sharing({Key("a[b]"): "1"}))["a"] == {"b": "1"}

    def test_the_query_is_not_read_past_the_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150, 1)
        decoded: t.List[t.Optional[str]] = []

        def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
            decoded.append(value)
            return _LIST if value == "L" else value

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            # The long value is not part of the size before it is read.
            decode("a=L&a=L&z=END&w=" + "v" * 10_000, DecodeOptions(decoder=decoder))
        assert "END" not in decoded

    def test_the_keys_of_a_query_being_read_are_part_of_its_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "&".join(f"p{i}=L&p{i}=x" for i in range(200))
        options = DecodeOptions(decoder=lambda value, *_, **__: _PAIRS if value == "L" else value)
        assert len(decode(query, options)) == 200

    def test_the_limit_is_checked_again_once_the_keys_are_known(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Fifty parts could hold 800 characters of keys, but they are one key of 16.
        _low_limit(monkeypatch, 100, 10)
        options = DecodeOptions(decoder=lambda value, *_, **__: _PAIRS if value == "L" else value)
        with pytest.raises(ValueError, match="Only 260 entries"):
            decode("&".join(["abcdefghijklmnop=L"] * 50), options)

    def test_comma_elements_of_a_query_are_part_of_its_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "s=S&t=S&a=" + ",".join("y" * 1_000) + "&a[k]=x"
        options = _options({}, comma=True, list_limit=2_000)
        assert len(decode(query, options)["a"]) == 1_001

    def test_sharing_found_by_the_copy_counts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        inner: t.Dict[str, t.Any] = {}

        def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
            if value == "W":
                return {"k": inner}
            return list(_LIST) if value == "L" else value

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("p=W&q=W&a=L&a=x", DecodeOptions(decoder=decoder))


class TestGaps:
    """Rules that no other test pins."""

    def test_the_floor(self) -> None:
        budget = MergeBudget()
        budget.shared = True
        budget.spend(["v"] * 99_999)  # and one for the list
        with pytest.raises(ValueError, match="Only 100000 entries"):
            budget.spend([])

    def test_the_factor(self) -> None:
        # 20,000 entries, and 20 characters of keys as far as is known while the query is read.
        with pytest.raises(ValueError, match="Only 200200 entries"):
            decode("&".join(["a=S"] * 20), _options(["v"] * 20_000, list_limit=10_000_000))

    def test_the_floor_holds_for_a_small_input_that_is_merged(self) -> None:
        with pytest.raises(ValueError, match="Only 100000 entries"):
            decode({"a": [_MAPPING] * 2, "a[]": [{"k": "v"}] * 2, **_nested(25)})

    def test_a_repeated_tuple_counts(self) -> None:
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("&".join(["a=S"] * 120), _options(("v",) * 1_000))

    def test_a_tuple_that_takes_a_list_stays_a_list_from_the_input(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The tuple is copied for `x`, and the list made of it is searched for `y`.
        _low_limit(monkeypatch, 150)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_sharing({"a": tuple(_HOLES), "[a]": ["x"], "a[0]": "y"}))

    def test_a_container_inside_a_returned_one_is_size_only_once(self) -> None:
        # `N` holds one list of 1,000 a hundred times, and itself: 1,101 entries and not 100,000.
        nested: t.List[t.Any] = [["v"] * 1_000] * 100
        nested.append(nested)
        containers = {"N": nested, "L": ["v"] * 1_000}
        options = DecodeOptions(decoder=lambda value, *_, **__: containers.get(value, value))
        with pytest.raises(ValueError, match="Only 100000 entries"):
            decode("n=N&" + "&".join(["a=L"] * 200), options)

    def test_comma_elements_are_part_of_the_size_while_the_query_is_read(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "n=" + "," * 1_000 + "&" + "&".join(["a=S"] * 30)
        assert len(decode(query, _options(["v"] * 100, comma=True, list_limit=10_000))["a"]) == 3_000

    def test_a_value_appended_to_a_list_does_not_count_the_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        assert len(decode(_sharing({"a": _LIST, "[a]": "x"}), DecodeOptions(**_WIDE))["a"]) == 101

    def test_a_mapping_made_into_text_does_not_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        options = _options(_DICT, charset=Charset.LATIN1, interpret_numeric_entities=True)
        assert decode("a=S&b=S&c=S", options)


def _nested(levels: int) -> t.Dict[str, t.Any]:
    """Build a mapping input that merges two trees, each of which holds every level twice."""
    trees: t.List[t.Dict[str, t.Any]] = [{"k": "v"}, {"k": "w"}]
    for _ in range(levels):
        trees = [{"a": tree, "b": tree} for tree in trees]
    return {"t": trees[0], "[t]": trees[1]}
