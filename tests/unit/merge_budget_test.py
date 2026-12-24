"""Containers that one input holds in several places: how much a decode may merge and copy them."""

import typing as t
from types import MappingProxyType

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.models.overflow_dict import OverflowDict
from qs_codec.models.undefined import UNDEFINED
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


def _cached(**values: t.Any) -> t.Callable[..., t.Any]:
    """Return a decoder that gives the same object for the same name every time."""

    def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
        return values.get(value, value) if value is not None else value

    return decoder


def _low_limit(monkeypatch: pytest.MonkeyPatch, limit: int, factor: int = 0) -> None:
    monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES", limit)
    monkeypatch.setattr(merge_support, "MAX_MERGED_ENTRIES_FACTOR", factor)


def _shared(value: t.Dict[str, t.Any]) -> t.Dict[str, t.Any]:
    """Return a mapping input with a container in two places, which turns the limit on."""
    shared: t.Dict[str, t.Any] = {}
    return {**value, "s": shared, "t": shared}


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

    def test_a_copy_of_a_copy_is_not_counted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        assert len(decode(_shared({"a[][]": _LIST}), DecodeOptions(**_WIDE))["a"]) == 100

    @pytest.mark.parametrize("sharing", [{}, {"s": _MAPPING, "t": _MAPPING}], ids=["not shared", "shared elsewhere"])
    def test_growing_a_sparse_list_past_the_limit_is_not_a_scan(self, sharing: t.Dict[str, t.Any]) -> None:
        value: t.Dict[str, t.Any] = {"a[999]": "x", "a": "y", **{f"a[{i}]": "v" for i in range(990)}, **sharing}
        assert len(decode(value, DecodeOptions(list_limit=1_000))["a"]) == 992

    def test_a_list_as_long_as_the_limit_is_not_scanned(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 500)
        value: t.Dict[str, t.Any] = {"a": [{} for _ in range(100)], **{f"a[{i}][k]": "v" for i in range(50)}}
        assert len(decode(_shared(value), DecodeOptions(list_limit=100))["a"]) == 100

    def test_a_mapping_under_bracket_keys_is_not_counted_by_what_it_holds(self) -> None:
        rows = {f"k{i}": "v" for i in range(5_000)}
        assert len(decode({f"p{i}[]": rows for i in range(400)})) == 400

    def test_a_key_that_is_no_string_has_no_length(self) -> None:
        shared: t.Dict[str, t.Any] = {}
        value: t.Any = {None: shared, "b": shared}
        assert decode(value) == {"b": {}}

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

    @pytest.mark.parametrize("entries, limit", [(0, 100_000), (10_000, 100_000), (10_001, 100_010), (50_000, 500_000)])
    def test_the_limit_is_the_larger_of_both(self, entries: int, limit: int) -> None:
        budget = MergeBudget()
        budget.entries = entries
        budget.allow_for([], split_commas=False)
        assert budget.limit == limit

    def test_commas_count_only_where_they_split(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50, 1)
        text = "," * 1_000
        value = _shared({"a": ["v"] * 100, "a[k]": "x", "z": text})
        assert decode(value, DecodeOptions(comma=True))
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode({**_shared({"a": ["v"] * 10, "a[k]": "x", "z": text}), "b": ["v"] * 60, "b[]": ["v"] * 60})
        query = "&".join(["a=S"] * 9 + ["a[]=S"] * 9 + ["a[x]=1", "z=T"])
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(query, DecodeOptions(comma=True, decoder=_cached(S={"k": "v"}, T=text)))

    def test_a_bracket_key_counts_tuples_and_sparse_lists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(_shared({"a[]": ("v",) * 100}), DecodeOptions(list_limit=1_000))
        _low_limit(monkeypatch, 150)
        values = ["v"] * 100
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            # `a[200]` makes the list sparse (101 entries), then `c[]` copies it (102).
            decode({"a": values, "a[200]": "x", "c[]": values}, DecodeOptions(list_limit=1_000))

    def test_holes_of_a_sparse_list_cost_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        assert decode(_shared({"a": ["x"], "a[900]": "y"}), DecodeOptions(list_limit=1_000))["a"] == ["x", "y"]

    def test_appending_in_place_costs_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        assert len(decode(_shared({"a": ["v"] * 100, "[a]": "x"}), DecodeOptions(list_limit=1_000))["a"]) == 101

    @pytest.mark.parametrize("key, value", [("[p{}]", "x"), ("[p{}]", ["x"]), ("p{}[0]", "x")])
    def test_a_scan_of_a_list_with_holes_counts(self, monkeypatch: pytest.MonkeyPatch, key: str, value: t.Any) -> None:
        _low_limit(monkeypatch, 1_000)
        holes = [UNDEFINED] * 100
        pairs: t.Dict[str, t.Any] = {f"p{i}": holes for i in range(20)}
        pairs.update({key.format(i): value for i in range(20)})
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(pairs, DecodeOptions(list_limit=50))

    def test_measuring_a_key_runs_no_user_code(self) -> None:
        class Key(str):
            def __str__(self) -> str:
                raise RuntimeError("called")

        assert decode(_shared({Key("a[b]"): "1"}))["a"] == {"b": "1"}


_HUNDRED = ["v"] * 100
# For each step of the query tokenizer that copies a list: a query that reaches it, and the options to use.
_TOKENIZER_COPIES: t.Dict[str, t.Tuple[str, t.Dict[str, t.Any]]] = {
    "value combined into a key": ("p=x&p=L", {}),
    "held value copied for a further one": ("p=L&p=x", {}),
    "comma group past the list limit": ("p=L", {"comma": True}),
    "held value folded": ("p=L&p[]=x", {}),
    "added value folded": ("p[]=x&p=L", {}),
    "list converted for numeric entities": ("p=L", {"charset": Charset.LATIN1, "interpret_numeric_entities": True}),
    "list copied by a [] key": ("p[]y=L", {}),
}


class TestQueryCopies:
    """What the query tokenizer copies when a custom decoder returns containers."""

    @pytest.mark.parametrize("query, options", _TOKENIZER_COPIES.values(), ids=_TOKENIZER_COPIES.keys())
    def test_every_copy_counts(self, monkeypatch: pytest.MonkeyPatch, query: str, options: t.Dict[str, t.Any]) -> None:
        _low_limit(monkeypatch, 50)
        decoder = _cached(L=_HUNDRED, S={"k": "v"})
        assert decode(query, DecodeOptions(decoder=decoder, **options))
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(f"s=S&t=S&{query}", DecodeOptions(decoder=decoder, **options))

    @pytest.mark.parametrize("key", ["a[]y", "a[][]y"])
    def test_a_copy_of_a_joined_list_is_not_counted_again(self, key: str) -> None:
        # The query reads each as a `[]` key only once its 50 values are joined, which counted them.
        options = DecodeOptions(decoder=_cached(L=["v"] * 1_000), list_limit=10_000_000)
        assert len(decode("&".join([f"{key}=L"] * 50), options)["a"]) == 50_000

    @pytest.mark.parametrize(
        "query, options",
        [
            ("&".join(["a=M"] * 150), {}),
            ("&".join(["a=1"] + ["a=M", "a[]=M"] * 75), {"list_limit": 10_000_000}),
            ("&".join(["a=B"] * 12 + ["z=O"] * 2), {}),
            ("&".join(["a=L"] * 95), {"comma": True}),
            ("&".join(f"p{i}[={'k' * 195}]=L&p{i}[={'k' * 195}]=x" for i in range(101)), {}),
        ],
        ids=["one mapping per element", "folded", "byte arrays", "comma group", "keys that hold ="],
    )
    def test_ordinary_use_of_cached_values_is_decoded(self, query: str, options: t.Dict[str, t.Any]) -> None:
        cached = _cached(L=["v"] * 1_000, M={f"k{i}": "v" for i in range(1_000)}, O=["v"])

        def decoder(value: t.Optional[str], *args: t.Any, **kwargs: t.Any) -> t.Any:
            return bytearray(10_000) if value == "B" else cached(value, *args, **kwargs)

        assert decode(query, DecodeOptions(decoder=decoder, **options))

    def test_a_list_only_copied_out_of_is_still_shared(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("a=L&a=L", DecodeOptions(decoder=_cached(L=_HUNDRED)))

    @pytest.mark.parametrize(
        "query, options",
        [
            ("&".join(["a=L"] * 200), {}),
            ("&".join(f"p{i}=L" for i in range(200)), {"comma": True}),
            ("&".join(f"p{i}=L&p{i}=x" for i in range(200)), {}),
            ("&".join(f"p{i}=L&p{i}[]=x" for i in range(200)), {}),
        ],
        ids=["one key", "comma", "two values", "both spellings"],
    )
    def test_one_list_copied_again_and_again_raises(self, query: str, options: t.Dict[str, t.Any]) -> None:
        rows = ["v"] * 1_000
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode(query, DecodeOptions(decoder=_cached(L=rows), **options))
        fresh = DecodeOptions(decoder=lambda value, *_, **__: list(rows) if value == "L" else value, **options)
        assert decode(query, fresh)

    @pytest.mark.parametrize(
        "query, options",
        [
            ("&".join(["a=L"] * 50), {}),
            ("&".join(["a=L"] * 50), {"comma": True}),
            ("&".join(["a[]=L"] * 50), {}),
            ("&".join(["a=L", "a[]=L"] * 25), {}),
            ("&".join(["a=L", "a[]=L"] * 25), {"comma": True}),
            ("&".join(f"p{i}=L" for i in range(50)), {"comma": True}),
            ("&".join(f"p{i}=L&p{i}=x" for i in range(50)), {}),
            ("&".join(f"p{i}=L&p{i}=x" for i in range(50)), {"comma": True}),
            ("&".join(f"p{i}=L&p{i}[]=x" for i in range(50)), {"comma": True}),
        ],
    )
    def test_each_use_of_a_list_counts_once(self, query: str, options: t.Dict[str, t.Any]) -> None:
        assert decode(query, DecodeOptions(decoder=_cached(L=["v"] * 1_000), **options))

    def test_lists_the_tokenizer_made_are_not_counted(self) -> None:
        query = "&".join(["a=x"] * 999 + ["s=S", "t=S"])
        result = decode(query, DecodeOptions(decoder=_cached(S={}), list_limit=10_000))
        assert len(result["a"]) == 999

    def test_a_mapping_that_is_only_appended_is_not_counted(self) -> None:
        rows = {f"k{i}": "v" for i in range(5_000)}
        result = decode("&".join(["a=D"] * 100), DecodeOptions(decoder=_cached(D=rows), list_limit=1_000))
        assert len(result["a"]) == 100

    def test_copies_are_not_input_size(self) -> None:
        # 90 * 1,000 entries are below the limit; the merges after them must not get 10 * 90,000.
        query = "&".join(["z=L"] * 90 + ["a=S"] * 16 + ["a[]=S"] * 16 + ["a[x]=1"])
        with pytest.raises(ValueError, match="Only 100000 entries"):
            decode(query, DecodeOptions(decoder=_cached(L=["v"] * 1_000, S={"k": "v"})))

    def test_the_query_is_not_read_past_the_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 150)
        decoded: t.List[t.Optional[str]] = []

        def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
            decoded.append(value)
            return _HUNDRED if value == "L" else value

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("a=L&a=L&z=END", DecodeOptions(decoder=decoder))
        assert "END" not in decoded

    def test_the_keys_of_a_query_being_read_are_part_of_its_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "&".join(f"p{i}=L&p{i}=x" for i in range(200))
        assert len(decode(query, DecodeOptions(decoder=_cached(L=["v"] * 10)))) == 200

    def test_the_limit_is_checked_again_once_the_keys_are_known(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Fifty parts could hold 800 characters of keys, but they are one key of 16.
        _low_limit(monkeypatch, 100, 10)
        query = "&".join(["abcdefghijklmnop=L"] * 50)
        with pytest.raises(ValueError, match="Only 260 entries"):
            decode(query, DecodeOptions(decoder=_cached(L=["v"] * 10)))

    def test_sharing_found_by_the_copy_counts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 50)
        inner: t.Dict[str, t.Any] = {}

        def decoder(value: t.Optional[str], *_: t.Any, **__: t.Any) -> t.Any:
            if value == "W":
                return {"k": inner}
            return list(_HUNDRED) if value == "L" else value

        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("p=W&q=W&a=L&a=x", DecodeOptions(decoder=decoder))

    def test_comma_elements_of_a_query_are_part_of_its_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "s=S&t=S&a=" + ",".join("y" * 1_000) + "&a[k]=x"
        options = DecodeOptions(decoder=_cached(S={}), comma=True, list_limit=2_000)
        assert len(decode(query, options)["a"]) == 1_001

    @pytest.mark.parametrize("nested", [[["v"] * 1_000], {"k": ["v"] * 1_000}], ids=["in a list", "in a mapping"])
    def test_containers_inside_returned_ones_are_part_of_the_size(
        self, monkeypatch: pytest.MonkeyPatch, nested: t.Any
    ) -> None:
        _low_limit(monkeypatch, 100, 10)
        query = "n=N&" + "&".join(f"p{i}=L&p{i}=x" for i in range(30))
        assert decode(query, DecodeOptions(decoder=_cached(N=nested, L=["v"] * 100)))

    @pytest.mark.parametrize(
        "kind",
        [tuple, lambda rows: OverflowDict({str(i): v for i, v in enumerate(rows)})],
        ids=["tuple", "overflow mapping"],
    )
    def test_returned_tuples_and_overflow_mappings_count(self, kind: t.Callable[[t.List[str]], t.Any]) -> None:
        with pytest.raises(ValueError, match=LIMIT_ERROR):
            decode("&".join(["a=L"] * 200), DecodeOptions(decoder=_cached(L=kind(["v"] * 1_000))))

    def test_a_mapping_that_is_no_dict_is_copied(self) -> None:
        result = decode("a=M&b=M", DecodeOptions(decoder=_cached(M=MappingProxyType({"k": "v"}))))
        assert type(result["a"]) is dict and result["a"] is result["b"]

    def test_measuring_does_not_read_a_mapping_through_its_methods(self) -> None:
        class Once(t.Mapping[str, t.Any]):
            def __init__(self) -> None:
                self._items = iter([("x", "1")])

            def __getitem__(self, key: str) -> t.Any:
                raise KeyError(key)

            def __iter__(self) -> t.Iterator[str]:
                return (key for key, _ in self._items)

            def __len__(self) -> int:
                return 1

            def items(self) -> t.Any:
                return self._items

        decoder = _cached(L=["v"] * 1_000, B=["v"] * 30_000, O=Once())
        result = decode("&".join(["b=B", "o=O"] + ["a=L"] * 110), DecodeOptions(decoder=decoder))
        assert result["o"] == {"x": "1"}

    def test_a_container_held_many_times_inside_a_returned_one_is_size_once(self) -> None:
        # `N` holds one list of 1,000 a hundred times: 1,100 entries, not 100,000.
        nested: t.List[t.Any] = [["v"] * 1_000] * 100
        with pytest.raises(ValueError, match="Only 100000 entries"):
            decode("n=N&" + "&".join(["a=L"] * 200), DecodeOptions(decoder=_cached(N=nested, L=["v"] * 1_000)))

    def test_containers_among_comma_elements_are_part_of_the_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        options = DecodeOptions(decoder=_cached(N=["v"] * 1_000, L=["v"] * 100), comma=True, list_limit=10_000)
        assert len(decode("n=N,x&" + "&".join(["a=L"] * 30), options)["a"]) == 3_000

    def test_comma_elements_are_part_of_the_size_while_the_query_is_read(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _low_limit(monkeypatch, 100, 10)
        options = DecodeOptions(decoder=_cached(L=["v"] * 100), comma=True, list_limit=10_000)
        assert len(decode("n=" + "," * 1_000 + "&" + "&".join(["a=L"] * 30), options)["a"]) == 3_000
