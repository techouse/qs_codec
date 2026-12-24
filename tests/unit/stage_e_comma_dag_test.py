"""Regression and invariant tests for Stage E PY-M13 (COMMA shared-sublist preprocessing)."""

from __future__ import annotations

import gc
import typing as t
from collections import namedtuple
from datetime import datetime, timezone
from importlib import import_module
from weakref import proxy, ref

import pytest

from qs_codec import EncodeOptions, ListFormat, encode
from qs_codec.encode import _serialize_nested_dates


def _make_dag(depth: int, leaf: t.Any = "x") -> t.List[t.Any]:
    node: t.List[t.Any] = [leaf]
    for _ in range(depth):
        node = [node, node]
    return node


class CountingList(list):
    """Custom list subclass that tracks every __iter__ invocation."""

    def __init__(self, items: t.Iterable[t.Any] = ()) -> None:
        """Initialize the counting list with optional elements."""
        super().__init__(items)
        self.iter_calls = 0

    def __iter__(self) -> t.Iterator[t.Any]:
        """Count iteration and delegate to list.__iter__."""
        self.iter_calls += 1
        return super().__iter__()


class CountingTuple(tuple):
    """Custom tuple subclass that tracks every __iter__ invocation."""

    iter_calls: int = 0

    def __iter__(self) -> t.Iterator[t.Any]:
        """Count iteration and delegate to tuple.__iter__."""
        self.iter_calls += 1
        return super().__iter__()


class MutatingList(list):
    """Custom list subclass whose __iter__ mutates an external target list."""

    def __init__(self, items: t.Iterable[t.Any], on_iter: t.Callable[[], None]) -> None:
        """Initialize the mutating list with an iteration hook."""
        super().__init__(items)
        self._on_iter = on_iter

    def __iter__(self) -> t.Iterator[t.Any]:
        """Invoke the mutation hook before delegating to list.__iter__."""
        self._on_iter()
        return super().__iter__()


class MutatingDatetime(datetime):
    """datetime subclass whose isoformat() mutates a sibling container."""

    on_isoformat: t.ClassVar[t.Optional[t.Callable[[], None]]] = None

    def isoformat(self, sep: str = "T", timespec: str = "auto") -> str:
        """Invoke the isoformat hook before delegating to datetime.isoformat."""
        cb = type(self).on_isoformat
        if cb is not None:
            cb()
        return super().isoformat(sep=sep, timespec=timespec)


class UntrustedList(list):
    """Use normal list iteration while starting COMMA preparation with caching disabled."""


def _assert_reuse_is_working(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail at a small depth, so that a deep case cannot hang if shared lists are walked at every occurrence."""
    encode_module = import_module("qs_codec.encode")
    walks = 0

    def counting_iter(value: t.Iterable[t.Any]) -> t.Iterator[t.Any]:
        nonlocal walks
        walks += 1
        return iter(value)

    as_tuple: t.Tuple[t.Any, ...] = ("x",)
    for _ in range(16):
        as_tuple = (as_tuple, as_tuple)

    for dag in (_make_dag(16), as_tuple):
        walks = 0
        with monkeypatch.context() as patched:
            patched.setattr(encode_module, "iter", counting_iter, raising=False)
            encode(
                {"a": [dag]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=lambda *_: "."),
            )
        # without reuse the walk opens 2^17 - 1 containers
        assert 0 < walks < 1000


class TestStageECommaDag:
    """Stage E PY-M13 COMMA DAG preprocessing invariants."""

    def test_clean_shared_dag_linear_depth_and_original_identity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Clean shared list/tuple DAGs stay linear and preserve original identity."""
        _assert_reuse_is_working(monkeypatch)
        # Depth 40 would require 2^41 - 1 (~2.2 trillion) visits without memoisation.
        dag = _make_dag(40)
        received: t.List[t.Any] = []

        def const_encoder(v: t.Any, _c: t.Any, _f: t.Any) -> str:
            received.append(v)
            return "."

        out = encode(
            {"a": [dag]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=const_encoder),
        )
        assert out == "a=."
        assert len(received) == 1
        assert received[0] is dag

        # Tuple DAG also preserves exact identity.
        tup: t.Tuple[t.Any, ...] = ("x",)
        for _ in range(40):
            tup = (tup, tup)
        received.clear()
        out_tup = encode(
            {"a": [tup]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=const_encoder),
        )
        assert out_tup == "a=."
        assert received[0] is tup

    def test_wide_shared_child_and_equal_non_identical_lists(self) -> None:
        """Wide repeated children and equal non-identical lists preserve object identity."""
        child = ["x"] * 200
        wide = [child] * 200
        received: t.List[t.Any] = []

        out = encode(
            {"a": wide},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                encoder=lambda v, _c, _f: (received.append(v), ".")[1],
            ),
        )
        assert len(received) == 200
        assert all(item is child for item in received)
        assert out == "a=" + ",".join(["."] * 200)

        e1 = ["x", "y"]
        e2 = ["x", "y"]
        received.clear()
        out_eq = encode(
            {"a": [e1, e2]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                encoder=lambda v, _c, _f: (received.append(v), ".")[1],
            ),
        )
        assert out_eq == "a=.,."
        assert received[0] is e1
        assert received[1] is e2
        assert received[0] is not received[1]

    def test_shared_subgraph_containing_dates_invokes_callback_per_logical_occurrence(self) -> None:
        """Shared subgraphs containing dates invoke serialize_date once per logical occurrence."""
        d = datetime(2026, 1, 1, tzinfo=timezone.utc)
        dag = _make_dag(6, leaf=d)  # 2^6 = 64 logical occurrences
        count = 0

        def ser(_dt: datetime) -> str:
            nonlocal count
            count += 1
            return f"D{count}"

        out = encode(
            {"a": [dag]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                serialize_date=ser,
                encoder=lambda _v, _c, _f: ".",
            ),
        )
        assert out == "a=."
        assert count == 64

    def test_astra_counterexample_mutating_sibling_append_date(self) -> None:
        """Mutating a visited sibling during serialize_date invalidates the cache immediately."""
        d1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        d2 = datetime(2027, 1, 1, tzinfo=timezone.utc)

        # Nested trigger: [s, [date], s]
        s_nested: t.List[t.Any] = []
        calls_nested: t.List[int] = []

        def sd_nested(dt: datetime) -> str:
            calls_nested.append(dt.year)
            if len(calls_nested) == 1:
                s_nested.append(d2)
            return f"T{len(calls_nested)}"

        out_nested = encode(
            {"a": [s_nested, [d1], s_nested]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=sd_nested),
        )
        assert calls_nested == [2026, 2027]
        assert out_nested == "a=,T1,T2"

        # Top-level trigger: [s, date, s] (Python serializes top-level dates before nested lists)
        s_top: t.List[t.Any] = []
        calls_top: t.List[int] = []

        def sd_top(dt: datetime) -> str:
            calls_top.append(dt.year)
            if len(calls_top) == 1:
                s_top.append(d2)
            return f"T{len(calls_top)}"

        out_top = encode(
            {"a": [s_top, d1, s_top]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=sd_top),
        )
        assert calls_top == [2026, 2027, 2027]
        assert out_top == "a=T2,T1,T3"

        # Single-root nested container: [[s, date, s]]
        s_inner: t.List[t.Any] = []
        calls_inner: t.List[int] = []

        def sd_inner(dt: datetime) -> str:
            calls_inner.append(dt.year)
            if len(calls_inner) == 1:
                s_inner.append(d2)
            return f"T{len(calls_inner)}"

        prepared = _serialize_nested_dates([s_inner, d1, s_inner], sd_inner)
        assert calls_inner == [2026, 2027]
        assert prepared[0] is s_inner
        assert prepared[1] == "T1"
        assert prepared[2] == ["T2"]

        # Above cache work threshold (>= 128 elements): s definitely enters cache on visit #1,
        # then callback appends a date and visit #2 MUST observe the mutation (no stale cache hit!).
        s_cached: t.List[t.Any] = ["k"] * 130
        calls_cached: t.List[int] = []

        def sd_cached(dt: datetime) -> str:
            calls_cached.append(dt.year)
            if len(calls_cached) == 1:
                s_cached.append(d2)
            return f"C{len(calls_cached)}"

        prepared_cached = _serialize_nested_dates([s_cached, d1, s_cached], sd_cached)
        assert calls_cached == [2026, 2027]
        assert prepared_cached[0] is s_cached
        assert prepared_cached[1] == "C1"
        assert prepared_cached[2] == ["k"] * 130 + ["C2"]

        # Clean 130-element sibling cached then invalidated by mutating custom list subclass.
        s_mut_big: t.List[t.Any] = ["k"] * 130
        mut_big = MutatingList(["m"], lambda: s_mut_big.append(d2) if len(s_mut_big) == 130 else None)
        prepared_mut_big = _serialize_nested_dates([s_mut_big, mut_big, s_mut_big], lambda dt: f"M{dt.year}")
        assert prepared_mut_big[2] == ["k"] * 130 + ["M2027"]

    def test_custom_tzinfo_and_dynamic_class_hooks(self) -> None:
        """Custom tzinfo and dynamic __class__ descriptors match baseline behavior."""
        from collections import UserList
        from datetime import timedelta, tzinfo

        from qs_codec.encode import _CommaDatePrepState

        # H1: Custom tzinfo whose utcoffset() mutates both ancestor prefix and a cached sibling
        s_tz: t.List[t.Any] = ["x"] * 130
        a_tz: t.List[t.Any] = ["orig"]

        class MutatingZone(tzinfo):
            """Timezone whose utcoffset mutates sibling and ancestor."""

            def utcoffset(self, dt: t.Optional[datetime]) -> timedelta:
                """Mutate ancestor slot 0 and append a date to sibling."""
                a_tz[0] = "MUTATED"
                if len(s_tz) == 130:
                    s_tz.append(datetime(2027, 1, 1))
                return timedelta(0)

            def dst(self, dt: t.Optional[datetime]) -> timedelta:
                """Return zero DST offset."""
                return timedelta(0)

            def tzname(self, dt: t.Optional[datetime]) -> str:
                """Return static zone name."""
                return "MZ"

        a_tz.append(datetime(2026, 1, 1, tzinfo=MutatingZone()))
        out_tz = encode(
            {"a": [s_tz, a_tz, s_tz]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
        )
        assert "orig%2C2026-01-01T00%3A00%3A00%2B00%3A00" in out_tz
        assert "MUTATED" not in out_tz
        assert out_tz.endswith("2027-01-01T00%3A00%3A00")

        # H2a: Dynamic __class__ property clearing the open list must not raise IndexError
        a_clear: t.List[t.Any] = []

        class ClearingProxy:
            """Proxy object whose __class__ clears the enclosing list."""

            @property
            def __class__(self) -> type:
                """Clear the enclosing list on dynamic classification."""
                a_clear.clear()
                return ClearingProxy

        a_clear.extend([ClearingProxy(), 1])
        assert (
            encode(
                {"a": [a_clear]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=lambda *_: "."),
            )
            == "a=."
        )

        # H2b: Dynamic __class__ property inside a 130-item list must NOT be skipped on repeat
        class CountingProxy:
            """Proxy object counting __class__ accesses."""

            reads = 0

            @property
            def __class__(self) -> type:
                """Increment read counter."""
                CountingProxy.reads += 1
                return CountingProxy

        p_list: t.List[t.Any] = ["x"] * 130 + [CountingProxy()]
        encode(
            {"a": [p_list, p_list]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=lambda *_: "."),
        )
        assert CountingProxy.reads >= 4

        # H2c: Outer dispatch dynamic __class__ hook mutating cached sibling [s, p, s]
        s_outer: t.List[t.Any] = ["x"] * 130
        outer_reads = 0

        class OuterMutatingProxy:
            """Proxy whose second __class__ read appends a datetime to a cached sibling."""

            @property
            def __class__(self) -> type:
                """Append a date on second read (after top-level datetime pass)."""
                nonlocal outer_reads
                outer_reads += 1
                if outer_reads == 2:
                    s_outer.append(datetime(2027, 1, 1))
                return OuterMutatingProxy

        captured_outer: t.List[t.Any] = []
        encode(
            {"a": [s_outer, OuterMutatingProxy(), s_outer]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                encoder=lambda v, _c, _f: (captured_outer.append(v), ".")[1],
            ),
        )
        assert captured_outer[2][-1] == "2027-01-01T00:00:00"

        # H2d: Opaque custom container (UserList / generator) taints ancestor and is never cached
        ul = UserList(["x"])
        parent_ul: t.List[t.Any] = ["x"] * 130 + [ul]
        st = _CommaDatePrepState()
        _serialize_nested_dates(parent_ul, lambda dt: dt.isoformat(), st)
        assert st.cache_disabled is True
        assert not st.clean

        # Cover cache hit while parent frame already materialized (entries is not None) due to earlier cycle
        cyc_item: t.List[t.Any] = ["c"]
        cyc_item.append(cyc_item)
        cyc_item.append("tail")
        shared_big: t.List[t.Any] = ["y"] * 150
        mixed_holder: t.List[t.Any] = [cyc_item, shared_big, shared_big]
        res_mixed = _serialize_nested_dates(mixed_holder, lambda dt: dt.isoformat())
        assert isinstance(res_mixed, list)
        assert res_mixed[0] == ["c", "", "tail"]
        assert res_mixed[1] is shared_big
        assert res_mixed[2] is shared_big

        # Metaclass __hash__/__eq__ must NOT run before cache invalidation (outer and inner)
        s_meta_outer: t.List[t.Any] = ["x"] * 130
        meta_outer_hashes = 0

        class HashMutatingOuterMeta(type):
            """Metaclass whose __hash__ mutates a previously cached sibling."""

            def __hash__(cls) -> int:
                """Append a date to the cached sibling if hashed."""
                nonlocal meta_outer_hashes
                meta_outer_hashes += 1
                if len(s_meta_outer) == 130:
                    s_meta_outer.append(datetime(2027, 1, 1))
                return object.__hash__(cls)

        class MetaOuterObj(metaclass=HashMutatingOuterMeta):
            """Scalar instance with custom metaclass __hash__."""

        out_meta_outer = encode(
            {"a": [s_meta_outer, MetaOuterObj(), s_meta_outer]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
        )
        assert meta_outer_hashes == 0
        assert "2027" not in out_meta_outer

        s_meta_inner: t.List[t.Any] = ["x"] * 130
        meta_inner_hashes = 0

        class HashMutatingInnerMeta(type):
            """Metaclass whose __hash__ mutates a cached sibling inside nested lists."""

            def __hash__(cls) -> int:
                """Append a date to the cached sibling if hashed."""
                nonlocal meta_inner_hashes
                meta_inner_hashes += 1
                if len(s_meta_inner) == 130:
                    s_meta_inner.append(datetime(2027, 1, 1))
                return object.__hash__(cls)

        class MetaInnerObj(metaclass=HashMutatingInnerMeta):
            """Nested scalar instance with custom metaclass __hash__."""

        out_meta_inner = encode(
            {"a": [[s_meta_inner, [MetaInnerObj()], s_meta_inner]]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
        )
        assert meta_inner_hashes == 0
        assert "2027" not in out_meta_inner

        # Dynamic __class__ check order must preserve baseline: (list, tuple) BEFORE datetime
        class FlipClassObj:
            """Object whose __class__ returns datetime on first read and list on second."""

            def __init__(self) -> None:
                """Initialize read counter and isoformat call flag."""
                self.reads = 0
                self.isoformat_called = False

            @property
            def __class__(self) -> type:
                """Return datetime on read 1, list on read 2, and FlipClassObj thereafter."""
                self.reads += 1
                if self.reads == 1:
                    return datetime
                if self.reads == 2:
                    return list
                return FlipClassObj

            def isoformat(self) -> str:
                """Mark if erroneously treated as datetime on first check."""
                self.isoformat_called = True
                return "as_datetime"

            def __str__(self) -> str:
                """The text a comma list writes for an item of a type it has no rule for."""
                return "opaque"

        flip_obj = FlipClassObj()
        assert (
            encode(
                {"a": [[flip_obj]]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
            )
            == "a=opaque"
        )
        assert flip_obj.isoformat_called is False
        assert flip_obj.reads >= 2

    def test_comma_prep_releases_cache_before_rendering_and_later_filter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Check retained cache entries directly, regardless of interpreter GC timing."""
        from qs_codec.encode import _CommaDatePrepState

        clean_child = ["x"] * 150
        prepared_child: t.Optional[t.List[str]] = None
        invalidations: t.List[t.Tuple[_CommaDatePrepState, bool]] = []
        checked: t.List[str] = []

        class RecordingState(_CommaDatePrepState):
            def invalidate(self) -> None:
                invalidations.append(
                    (self, prepared_child is not None and self.clean.get(id(prepared_child)) is prepared_child)
                )
                super().invalidate()

        monkeypatch.setattr(import_module("qs_codec.encode"), "_CommaDatePrepState", RecordingState)

        def check_release(stage: str) -> None:
            assert len(invalidations) == 1
            state, had_child = invalidations[0]
            assert had_child
            assert state.cache_disabled and not state.clean
            checked.append(stage)

        def render(value: t.Any, _c: t.Any, _f: t.Any) -> str:
            if value is prepared_child:
                check_release("encoder")
            return "."

        def filter_value(prefix: str, value: t.Any) -> t.Any:
            nonlocal prepared_child
            if prefix == "":
                prepared_child = value["a"][0]
                assert value["a"][1] is prepared_child
            elif prefix == "b":
                check_release("filter")
            return value

        assert (
            encode(
                {"a": [clean_child, clean_child], "b": "later"},
                EncodeOptions(
                    list_format=ListFormat.COMMA, encode_values_only=True, filter=filter_value, encoder=render
                ),
            )
            == "a=.,.&b=."
        )
        assert checked == ["encoder", "encoder", "filter"]

    def test_callback_mutations_remove_replace_cycle_deepen_another_date_ancestor_throw_reentrant(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """All callback mutation, throw, and re-entrant encode scenarios preserve exact semantics."""
        d1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        d2 = datetime(2027, 1, 1, tzinfo=timezone.utc)

        # 1. Remove elements from visited sibling
        s_rm: t.List[t.Any] = ["keep", "drop"]
        seen_rm: t.List[t.Any] = []

        def sd_rm(_dt: datetime) -> str:
            s_rm.pop()
            return "T"

        out_rm = encode(
            {"a": [s_rm, [d1], s_rm]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                serialize_date=sd_rm,
                encoder=lambda v, _c, _f: (seen_rm.append(list(v) if isinstance(v, list) else v), ".")[1],
            ),
        )
        assert out_rm == "a=.,.,."
        assert seen_rm == [["keep"], ["T"], ["keep"]]

        # 2. Replace nested container inside visited sibling with date-holding container
        s_rep: t.List[t.Any] = [["clean"]]
        calls_rep = 0

        def sd_rep(_dt: datetime) -> str:
            nonlocal calls_rep
            calls_rep += 1
            if calls_rep == 1:
                s_rep[0] = [d2]
            return f"R{calls_rep}"

        prepared_rep = _serialize_nested_dates([s_rep, d1, s_rep], sd_rep)
        assert calls_rep == 2
        assert prepared_rep[2] == [["R2"]]

        # 3. Introduce a cycle into visited sibling
        s_cyc: t.List[t.Any] = ["x"]

        def sd_cyc(_dt: datetime) -> str:
            s_cyc.append(s_cyc)
            return "C"

        prepared_cyc = _serialize_nested_dates([s_cyc, d1, s_cyc], sd_cyc)
        assert prepared_cyc[1] == "C"
        assert prepared_cyc[2] == ["x", ""]

        # 4. Deepen previously visited sibling with nested date
        s_deep: t.List[t.Any] = ["v"]
        calls_deep = 0

        def sd_deep(_dt: datetime) -> str:
            nonlocal calls_deep
            calls_deep += 1
            if calls_deep == 1:
                s_deep.append([[d2]])
            return f"P{calls_deep}"

        prepared_deep = _serialize_nested_dates([s_deep, d1, s_deep], sd_deep)
        assert calls_deep == 2
        assert prepared_deep[2] == ["v", [["P2"]]]

        # 5. Mutate active ancestor's already-visited element (must preserve pre-callback prefix)
        anc: t.List[t.Any] = ["orig", d1, "tail"]

        def sd_anc(_dt: datetime) -> str:
            anc[0] = "MUTATED"
            return "A"

        prepared_anc = _serialize_nested_dates(anc, sd_anc)
        assert prepared_anc == ["orig", "A", "tail"]

        # 6. Callback throws exception
        def sd_throw(_dt: datetime) -> str:
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            encode(
                {"a": [["clean"], [d1], ["clean"]]},
                EncodeOptions(list_format=ListFormat.COMMA, serialize_date=sd_throw),
            )

        # 7. Nested re-entrant encode() inside callback (cache isolation)
        nested_results: t.List[str] = []
        _assert_reuse_is_working(monkeypatch)
        inner_dag = _make_dag(25)

        def sd_reentrant(_dt: datetime) -> str:
            nested_results.append(
                encode(
                    {"b": [inner_dag]},
                    EncodeOptions(
                        list_format=ListFormat.COMMA,
                        encode_values_only=True,
                        encoder=lambda _v, _c, _f: "N",
                    ),
                )
            )
            return "OUTER"

        out_re = encode(
            {"a": [[d1]]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=sd_reentrant),
        )
        assert out_re == "a=OUTER"
        assert nested_results == ["b=N"]

    @pytest.mark.parametrize("row_type", [UntrustedList, list])
    @pytest.mark.parametrize("temporary_type", [False, True], ids=["instance", "class-cycle"])
    def test_removed_date_is_collectible_before_visiting_weak_proxy(self, row_type: type, temporary_type: bool) -> None:
        """The first serialized date can be collected once the live iterator moves on."""
        row = row_type(
            [
                (type("TemporaryDate", (datetime,), {}) if temporary_type else MutatingDatetime)(2026, 1, 1),
                "skip",
                datetime(2028, 1, 1),
            ]
        )
        if temporary_type:
            type(row[0]).sample = row[0]
        row.append(proxy(row[0]))
        calls: t.List[int] = []

        def serialize_date(value: datetime) -> str:
            calls.append(value.year)
            if value.year == 2026:
                del row[0]
            elif value.year == 2028:
                gc.collect()
                if temporary_type:
                    gc.collect()
            return str(value.year)

        opts = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=serialize_date)
        with pytest.raises(ReferenceError):
            encode({"a": [row]}, opts)
        assert calls == [2026, 2028]

    @pytest.mark.parametrize("row_type", [UntrustedList, list])
    @pytest.mark.parametrize("temporary_type", [False, True], ids=["instance", "class"])
    def test_collected_date_can_mutate_sibling_before_its_second_visit(
        self, row_type: type, temporary_type: bool
    ) -> None:
        """A weakref callback can append a date that the resumed walk must serialize."""
        sibling = ["x"] * 150
        row = row_type(
            [
                sibling,
                (type("TemporaryDate", (datetime,), {}) if temporary_type else MutatingDatetime)(2026, 1, 1),
                "skip",
                datetime(2028, 1, 1),
                sibling,
            ]
        )
        watched = ref(type(row[1]) if temporary_type else row[1], lambda _: sibling.append(datetime(2030, 1, 1)))
        calls: t.List[int] = []

        def serialize_date(value: datetime) -> str:
            calls.append(value.year)
            if value.year == 2026:
                del row[1]
            elif value.year == 2028:
                gc.collect()
                gc.collect()
            return str(value.year)

        opts = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=serialize_date)
        output = encode({"a": [row]}, opts)
        assert calls == [2026, 2028, 2030]
        # The first visit kept the original sibling, whose new raw datetime renders empty.
        assert output == "a=" + "%2C".join(["x"] * 150 + ["", "2026", "2028"] + ["x"] * 150 + ["2030"])
        assert watched() is None

    @pytest.mark.parametrize("row_type", [UntrustedList, list])
    @pytest.mark.parametrize("next_child", [False, True], ids=["before-pop", "after-pop"])
    def test_handoff_preserves_completed_child_lifetime(self, row_type: type, next_child: bool) -> None:
        """A completed cyclic child can be collected after another child finishes."""

        class Anchor:
            pass

        sibling: t.List[datetime] = []
        row = row_type([[], datetime(2026, 1, 1), "skip"])
        if next_child:
            row.append([])
        row.extend([datetime(2028, 1, 1), sibling])
        row[0].append(row[0])
        watched = None
        calls: t.List[int] = []

        def serialize_date(value: datetime) -> str:
            nonlocal watched
            calls.append(value.year)
            if value.year == 2026:
                anchor = Anchor()
                row[0].append(anchor)
                watched = ref(anchor, lambda _: sibling.append(datetime(2030, 1, 1)))
                del row[0]
            elif value.year == 2028:
                gc.collect()
                gc.collect()
            return str(value.year)

        opts = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=serialize_date)
        output = encode({"a": [row]}, opts)
        assert watched is not None
        if next_child:
            assert output == "a=%2C2026%2C%2C2028%2C2030"
            assert calls == [2026, 2028, 2030]
            assert watched() is None
        else:
            assert output == "a=%2C2026%2C2028%2C"
            assert calls == [2026, 2028]

    def test_custom_subclasses_and_datetime_subclass_invalidate_and_taint_ancestors(self) -> None:
        """Custom list/tuple/datetime subclasses are never cached and invalidate sibling caches."""
        # Custom list subclass is never cached and taints its parent.
        cl = CountingList(["x", "y"])
        parent_cl = [cl]
        out_cl = encode(
            {"a": [parent_cl, parent_cl]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=lambda _v, _c, _f: "."),
        )
        assert out_cl == "a=.,."
        assert cl.iter_calls == 2

        # Custom tuple subclass and namedtuple are never cached.
        ct = CountingTuple(("x", "y"))
        encode(
            {"a": [[ct], [ct]]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=lambda _v, _c, _f: "."),
        )
        assert ct.iter_calls == 2

        Pair = namedtuple("Pair", ["first", "second"])
        pair = Pair("x", "y")
        out_nt = encode({"a": [pair, pair]}, EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True))
        assert out_nt == "a=x%2Cy,x%2Cy"

        # The custom iterator can append a date to a previously visited empty sibling.
        d2 = datetime(2027, 1, 1, tzinfo=timezone.utc)
        sib: t.List[t.Any] = []
        mut_list = MutatingList(["m"], lambda: sib.append(d2) if not sib else None)
        prepared_mut = _serialize_nested_dates([sib, mut_list, sib], lambda dt: f"Y{dt.year}")
        assert prepared_mut[2] == ["Y2027"]

        # Default serialization observes mutations made by a datetime subclass's isoformat().
        sib_dt: t.List[t.Any] = []
        sub_dt = MutatingDatetime(2026, 1, 1, tzinfo=timezone.utc)
        MutatingDatetime.on_isoformat = lambda: sib_dt.append(d2) if not sib_dt else None
        try:
            out_sub_dt = encode(
                {"a": [sib_dt, [sub_dt], sib_dt]},
                EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
            )
        finally:
            MutatingDatetime.on_isoformat = None
        assert "2027-01-01" in out_sub_dt
        assert out_sub_dt == "a=,2026-01-01T00%3A00%3A00%2B00%3A00,2027-01-01T00%3A00%3A00%2B00%3A00"

    def test_cycles_and_deep_narrow_stack_safety(self) -> None:
        """Self-cycles, indirect cycles, and deep chains remain iterative and uncached."""
        cyc: t.List[t.Any] = ["x"]
        cyc.append(cyc)
        assert (
            encode({"a": [cyc, "y"]}, EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True))
            == "a=x%2C,y"
        )

        # Indirect cycle repeated twice must still substitute cycles properly every time.
        ca: t.List[t.Any] = ["a"]
        cb: t.List[t.Any] = ["b"]
        ca.append(cb)
        cb.append(ca)
        assert (
            encode({"a": [ca, ca]}, EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True))
            == "a=a%2Cb%2C,a%2Cb%2C"
        )

        # Reuse the cached sibling once before the exact datetime invalidates the walk.
        clean_sib = ["k"] * 127
        exact_dt = datetime(2026, 5, 6, 7, 8, 9, tzinfo=timezone.utc)
        out_mixed = encode(
            {"a": [[clean_sib, clean_sib, exact_dt, clean_sib]]},
            EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True),
        )
        expected_sib = "%2C".join(clean_sib)
        assert out_mixed == f"a={expected_sib}%2C{expected_sib}%2C2026-05-06T07%3A08%3A09%2B00%3A00%2C{expected_sib}"

        # Custom list subclass with nested list, self-cycle, and datetime exercises untrusted branch fully.
        nested_dt = datetime(2026, 3, 4, tzinfo=timezone.utc)
        cl_rich = CountingList(["a", ["b"], nested_dt])
        cl_rich.append(cl_rich)
        out_cl_rich = encode(
            {"a": [cl_rich]},
            EncodeOptions(
                list_format=ListFormat.COMMA, encode_values_only=True, serialize_date=lambda dt: f"U{dt.year}"
            ),
        )
        assert out_cl_rich == "a=a%2Cb%2CU2026%2C"

        # Untrusted list nested inside trusted list with a changed date returns copied parent.
        cl_inner_dt = CountingList([nested_dt])
        assert _serialize_nested_dates([cl_inner_dt], lambda dt: f"I{dt.year}") == [["I2026"]]

        # Untrusted tuple subclass containing a datetime returns a tuple.
        ct_dt = CountingTuple((nested_dt, "z"))
        assert _serialize_nested_dates(ct_dt, lambda dt: f"T{dt.year}") == ("T2026", "z")

        # Non-primitive inert scalar inside trusted list (e.g. bytes/object) is preserved cleanly.
        marker = object()
        assert _serialize_nested_dates([marker], lambda dt: dt.isoformat())[0] is marker
        assert _serialize_nested_dates([["x"] * 20, nested_dt, ["x"] * 20, marker], lambda dt: "D")[-1] is marker

        # Deep narrow chain (iterative, no recursion limit hit).
        deep: t.List[t.Any] = ["z"]
        for _ in range(3000):
            deep = [deep]
        assert encode({"a": [deep]}, EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True)) == "a=z"

    def test_list_that_met_a_cycle_is_never_remembered(self) -> None:
        """A list above the reuse threshold that holds itself is prepared again at every occurrence."""
        cyclic: t.List[t.Any] = ["x"] * 200
        cyclic.append(cyclic)
        parent = [cyclic]  # taken out of reuse by its child
        received: t.List[t.Any] = []

        encode(
            {"a": [cyclic, cyclic, [parent, parent]]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                encoder=lambda v, _c, _f: (received.append(v), ".")[1],
            ),
        )

        cut = ["x"] * 200 + [""]
        assert received == [cut, cut, [[cut], [cut]]]

    @pytest.mark.parametrize(
        "edit, expected",
        [
            (lambda row: row.__setitem__(2, "new"), "a=T1,T2,new"),
            (lambda row: row.append("more"), "a=T1,T2,tail,more"),
            (lambda row: row.pop(), "a=T1,T2"),
            (lambda row: row.append(datetime(2003, 1, 1)), "a=T1,T2,tail,T3"),
            # the second date moves up a place and is read, and serialized, again
            (lambda row: row.insert(0, "head"), "a=T1,T2,T3,tail"),
        ],
        ids=["replace-tail", "append-string", "remove-last", "append-date", "insert-head"],
    )
    def test_serializer_edits_the_list_after_a_date_was_replaced(
        self, edit: t.Callable[[t.List[t.Any]], t.Any], expected: str
    ) -> None:
        """The walk keeps the dates already replaced and reads the rest from the live list, as Node ``qs`` does."""
        row: t.List[t.Any] = [datetime(2001, 1, 1), datetime(2002, 1, 1), "tail"]
        calls = 0

        def serialize(_dt: datetime) -> str:
            nonlocal calls
            calls += 1
            if calls == 2:
                edit(row)
            return f"T{calls}"

        assert (
            encode({"a": [row]}, EncodeOptions(list_format=ListFormat.COMMA, encode=False, serialize_date=serialize))
            == expected
        )

    def test_serializer_edit_shows_in_a_list_opened_after_the_first_date(self) -> None:
        """A nested list reached after reuse was given up is read live too."""
        inner: t.List[t.Any] = [datetime(2002, 1, 1), "tail"]
        calls = 0

        def serialize(_dt: datetime) -> str:
            nonlocal calls
            calls += 1
            if calls == 2:
                inner.append("more")
            return f"T{calls}"

        options = EncodeOptions(list_format=ListFormat.COMMA, encode=False, serialize_date=serialize)

        assert encode({"a": [[datetime(2001, 1, 1), inner]]}, options) == "a=T1,T2,tail,more"
