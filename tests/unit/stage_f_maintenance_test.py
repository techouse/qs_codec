import copy
import datetime as dt
import typing as t
from decimal import Decimal

import pytest

from qs_codec import Charset, DecodeKind, DecodeOptions, EncodeOptions, Format, ListFormat, decode, encode
from qs_codec.models.overflow_dict import OverflowDict
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.encode_utils import EncodeUtils
from qs_codec.utils.merge_support import SparseList
from qs_codec.utils.utils import Utils


def _delegating(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
    return EncodeUtils.encode(value, charset, format)


class TestDelegatingEncoderInCommaLists:
    """A custom encoder that hands its argument to ``EncodeUtils.encode`` writes what the default encoder writes."""

    CYCLE: t.List[t.Any] = ["x"]
    CYCLE.append(CYCLE)

    @pytest.mark.parametrize(
        "value",
        [
            [["x", "y"], "z"],
            [("x", "y"), "z"],
            [["x", ["y", ["w"]]], "z"],
            [[], [[]], [None, "", True, 1.5, Decimal("2.50"), b"b", {"k": "v"}]],
            [[dt.datetime(2020, 1, 2, 3, 4, 5)], "z"],
            [["æ ☺", "(a,b)"], "z"],
            CYCLE,
        ],
        ids=["list", "tuple", "deep", "scalars", "date", "unicode", "cycle"],
    )
    @pytest.mark.parametrize("charset", [Charset.UTF8, Charset.LATIN1])
    @pytest.mark.parametrize("values_only", [False, True])
    def test_matches_default_encoder(self, value: t.Any, charset: Charset, values_only: bool) -> None:
        def options(**kwargs: t.Any) -> EncodeOptions:
            return EncodeOptions(
                list_format=ListFormat.COMMA, charset=charset, encode_values_only=values_only, **kwargs
            )

        assert encode({"a": value}, options(encoder=_delegating)) == encode({"a": value}, options())

    def test_nested_comma_list_is_joined(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=_delegating)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_encoder_taken_from_other_options(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=EncodeOptions().encoder)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_custom_encoder_still_receives_the_nested_list(self) -> None:
        nested: t.List[str] = ["x", "y"]
        received: t.List[t.Any] = []

        def record(value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            received.append(value)
            return "."

        encode({"a": [nested, "z"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=record))
        assert any(value is nested for value in received)

    def test_custom_encoder_is_user_code_between_shared_lists(self) -> None:
        shared: t.List[str] = ["x"]

        def grow(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
            text = EncodeUtils.encode(value, charset, format)
            if value is shared:
                shared.append("y")
            return text

        options = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=grow)
        assert encode({"a": [shared, shared, shared]}, options) == "a=x,x%2Cy,x%2Cy%2Cy"

    def test_direct_call_outside_a_comma_list_still_yields_nothing(self) -> None:
        assert EncodeUtils.encode(["x", "y"]) == ""

        def fail(_value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            encode({"a": ["x"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=fail))
        assert EncodeUtils.encode(["x", "y"]) == ""


def _returning(**containers: t.Any) -> t.Callable[..., t.Any]:
    """Return a decoder that answers each named value with the same container object every time."""

    def decoder(value: t.Optional[str], charset: t.Any = None, *, kind: t.Optional[DecodeKind] = None) -> t.Any:
        return containers.get(value, value) if value is not None else value

    return decoder


class TestSharedDecoderContainers:
    """A container the decoder returns for several values is copied once, away from the caller, and then shared."""

    QUERIES = [
        # a scalar first, then the comma group: spread behind a one-element list
        ("a=x&a=S,S&b=S", 1),
        # an overflow mapping first, then the comma group: spread onto the mapping
        ("a=x&a=y&a=S,S&b=S", 1),
        # the comma group creates the overflow mapping, then another is spread onto it
        ("a=S,S&a=S,S&b=S", 1),
        # the comma group creates the overflow mapping
        ("a=S,S,S&b=S", 1),
        # folded plain and `[]` spellings replayed past the limit
        ("a=0&a[]=x&a=S,S&b=S", 1),
        # a list merged onto a taken index of an overflow mapping
        ("a=x&a=y&a[0]=S&b=S", 1),
    ]

    @staticmethod
    def _copies(value: t.Any, marker: str) -> t.List[t.Any]:
        """Return every container reached in ``value`` that holds ``marker``."""
        found: t.List[t.Any] = []
        stack: t.List[t.Any] = [value]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                if marker in current or marker in current.values():
                    found.append(current)
                    continue
                stack.extend(current.values())
            elif isinstance(current, list):
                if marker in current:
                    found.append(current)
                    continue
                stack.extend(current)
        return found

    @pytest.mark.parametrize("query, limit", QUERIES)
    @pytest.mark.parametrize("container", [{"k": "marker"}, ["marker"]], ids=["dict", "list"])
    def test_one_shared_detached_copy(self, query: str, limit: int, container: t.Any) -> None:
        original = copy.deepcopy(container)
        options = DecodeOptions(comma=True, list_limit=limit, decoder=_returning(S=container))

        copies = self._copies(decode(query, options), "marker")

        assert len(copies) > 1
        assert all(item is copies[0] for item in copies)
        assert copies[0] is not container
        assert container == original

    def test_later_write_into_one_entry_shows_in_all(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=1, decoder=_returning(S=shared))

        result = decode("a=x&a=S,S&b=S&a[1][new]=z", options)

        assert result["b"] == {"k": "s", "new": "z"}
        assert result["a"]["1"] is result["b"]
        assert result["a"]["2"] is result["b"]
        assert shared == {"k": "s"}

    def test_mutating_the_result_leaves_the_caller_and_the_next_decode_alone(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=1, decoder=_returning(S=shared))

        first = decode("a=x&a=S,S&b=S", options)
        first["a"]["1"]["mutated"] = True
        second = decode("a=x&a=S,S&b=S", options)

        assert first["a"]["2"] is first["b"]
        assert first["b"] == {"k": "s", "mutated": True}
        assert shared == {"k": "s"}
        assert second == {"a": {"0": "x", "1": {"k": "s"}, "2": {"k": "s"}}, "b": {"k": "s"}}
        assert second["b"] is not first["b"]

    def test_caller_container_is_untouched_when_the_limit_raises(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=2, raise_on_limit_exceeded=True, decoder=_returning(S=shared))

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=S&a=S&a=S,S", options)

        assert shared == {"k": "s"}

    def test_direct_merge_copies_the_sparse_form_of_a_promoted_list(self) -> None:
        origin: t.List[t.Any] = ["s"]
        sparse = SparseList.from_values(origin)
        sparse[40] = "x"

        result = Utils.merge(
            _overflow("x"), [origin], DecodeOptions(list_limit=5), _sparse_by_origin={id(origin): sparse}
        )

        appended = result["1"]
        assert isinstance(appended, SparseList)
        assert appended is not sparse
        assert appended.entries == {0: "s", 40: "x"}

    def test_direct_combine_and_merge_still_copy_appended_containers(self) -> None:
        options = DecodeOptions(list_limit=1)
        item = {"k": "s"}
        spread = Utils.combine(["x"], OverflowDict({"0": item}, max_index=0), options)
        appended = Utils.merge(OverflowDict({"0": "x"}, max_index=0), [item], options)

        for result in (spread, appended):
            assert result["1"] == item
            assert result["1"] is not item


def _overflow(*values: t.Any) -> OverflowDict:
    return OverflowDict({str(i): value for i, value in enumerate(values)}, max_index=len(values) - 1)


class TestDirectMergeLeavesAnOverflowTargetAlone:
    """``Utils.merge`` without ``_own`` does not write to the caller's ``OverflowDict``."""

    CASES: t.Dict[str, t.Tuple[t.Callable[[], t.Any], t.Any, t.Any]] = {
        "list": (lambda: _overflow("x"), ["p"], {"0": "x", "1": "p"}),
        "scalar": (lambda: _overflow("x"), "p", {"0": "x", "1": "p"}),
        "overflow": (lambda: _overflow("x"), _overflow("p"), {"0": "x", "1": "p"}),
        "mapping": (lambda: _overflow("x"), {"k": "v"}, {"0": "x", "k": "v"}),
        "colliding mapping": (lambda: _overflow("x"), {"0": "v"}, {"0": ["x", "v"]}),
        "nested overflow": (lambda: _overflow(_overflow("x")), [["p"]], {"0": {"0": "x", "1": "p"}}),
    }

    @pytest.mark.parametrize("name", list(CASES))
    def test_unowned(self, name: str) -> None:
        build, source, expected = self.CASES[name]
        target = build()
        before = copy.deepcopy(target)

        result = Utils.merge(target, source, DecodeOptions(list_limit=5))

        assert result == expected
        assert target == before
        assert target.max_index == before.max_index
        assert isinstance(result, OverflowDict)

    @pytest.mark.parametrize("source", [["p"], "p", _overflow("p")], ids=["list", "scalar", "overflow"])
    def test_unowned_overflow_inside_a_mapping(self, source: t.Any) -> None:
        inner = _overflow("x")

        result = Utils.merge({"a": inner}, {"a": source}, DecodeOptions(list_limit=5))

        assert result == {"a": {"0": "x", "1": "p"}}
        assert inner == {"0": "x"}

    def test_cycle_through_an_overflow_target_terminates(self) -> None:
        target = _overflow("x")
        dict.__setitem__(target, "1", target)

        result = Utils.merge(target, target, DecodeOptions(list_limit=10))

        assert result is not target
        assert list(target) == ["0", "1"]
        assert target["1"] is target

    @pytest.mark.parametrize("source", [["p"], "p", _overflow("p")], ids=["list", "scalar", "overflow"])
    def test_owned_target_is_still_extended_in_place(self, source: t.Any) -> None:
        target = _overflow("x")

        result = Utils.merge(target, source, DecodeOptions(list_limit=5), _own=True)

        assert result is target
        assert target == {"0": "x", "1": "p"}


class TestFailedMergePutsChildListsBack:
    """A merge that raises undoes what it had already done to the lists below the target, not only to the open ones."""

    STRICT = DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)

    # every source adds to a child list first, then passes the limit one level up
    CASES: t.Dict[str, t.Tuple[t.Callable[[], t.Any], t.Any]] = {
        "list in list": (lambda: [["x"]], [["y"], "z", "w"]),
        "grandchild": (lambda: [[["x"]]], [[["y"]], "z", "w"]),
        "hole filled in child": (lambda: [[UNDEFINED, "x"]], [["y"], "z", "w"]),
        "hole filled in grandchild": (lambda: [[[UNDEFINED, "x"]]], [[["y"]], "z", "w"]),
        "scalar appended under a mapping": (lambda: [{"k": ["x"]}], [{"k": "y"}, "z", "w"]),
        "list under a mapping": (lambda: {"a": ["x"], "b": ["p"]}, {"a": "y", "b": ["q", "r"]}),
        "list under an overflow mapping": (
            lambda: {"o": _overflow(["x"]), "b": ["p"]},
            {"o": [["y"]], "b": ["q", "r"]},
        ),
    }

    @pytest.mark.parametrize("name", list(CASES))
    def test_child_lists_are_restored(self, name: str) -> None:
        build, source = self.CASES[name]
        target = build()
        before = copy.deepcopy(target)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(target, source, self.STRICT)

        assert target == before

    def test_sparse_child_is_restored(self) -> None:
        child = SparseList.single(40, "x")
        target: t.List[t.Any] = [child]

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                target, [SparseList.single(3, "y"), "z", "w"], DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)
            )

        assert target == [child]
        assert child.entries == {40: "x"}
        assert len(child) == 41

    def test_list_reached_twice_returns_to_its_first_state(self) -> None:
        shared: t.List[t.Any] = [UNDEFINED, "x"]
        target: t.Dict[str, t.Any] = {"a": shared, "b": shared, "c": ["p"]}

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                target,
                {"a": ["y"], "b": "z", "c": ["q", "r", "s"]},
                DecodeOptions(list_limit=3, raise_on_limit_exceeded=True),
            )

        assert shared == [UNDEFINED, "x"]

    def test_changes_are_undone_newest_first(self) -> None:
        # Position 0 of one list is filled, then overwritten: only newest-first replay ends at the first value.
        shared: t.List[t.Any] = [UNDEFINED, "x"]
        options = DecodeOptions(list_limit=3, raise_on_limit_exceeded=True)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                {"a": shared, "b": shared, "c": ["p"]},
                {"a": [["y"]], "b": [["z"]], "c": ["q", "r", "s"]},
                options,
            )

        assert shared == [UNDEFINED, "x"]

    def test_user_error_after_a_child_merge_restores_it(self) -> None:
        class Broken(t.Dict[str, t.Any]):
            def items(self) -> t.Any:
                raise RuntimeError("boom")

        target: t.Dict[str, t.Any] = {"a": ["x"], "b": {}}

        with pytest.raises(RuntimeError, match="boom"):
            Utils.merge(target, {"a": "y", "b": Broken()}, DecodeOptions())

        assert target == {"a": ["x"], "b": {}}
