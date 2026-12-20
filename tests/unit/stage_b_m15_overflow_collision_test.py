"""Stage B3 regression tests for public M15 generated-key collision handling (DEC-14 Option A)."""

import typing as t
from collections import UserString

import pytest

from qs_codec import DecodeKind, DecodeOptions, decode
from qs_codec.constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from qs_codec.models.overflow_dict import OverflowDict
from qs_codec.utils.merge_support import _spread_overflow
from qs_codec.utils.utils import Utils


def _make_generated_overflow_pair() -> t.Dict[str, t.Any]:
    """Create L via public decode: explicit 2^53-1='x' plus generated 2^53='y'."""
    d = decode(
        f"a[{MAX_SAFE_ARRAY_INDEX}]=x&a=y",
        DecodeOptions(list_limit=1),
    )["a"]
    assert isinstance(d, OverflowDict)
    assert d[str(MAX_SAFE_ARRAY_INDEX)] == "x"
    assert d[str(MAX_SAFE_ARRAY_INDEX + 1)] == "y"
    assert d.generated_index_for_key(str(MAX_SAFE_ARRAY_INDEX + 1)) == MAX_SAFE_ARRAY_INDEX + 1
    return d


def _make_explicit_overflow(entries: t.Dict[str, t.Any]) -> t.Dict[str, t.Any]:
    """Create an overflow dict whose >2^53-1 string keys are explicit (non-generated)."""
    parts = [f"a[{k}]={v}" for k, v in entries.items()]
    d = decode("&".join(parts), DecodeOptions(list_limit=1))["a"]
    assert isinstance(d, OverflowDict)
    return d


class TestStageBM15OverflowCollisions:
    """Public M15: explicit non-canonical keys must not overwrite live generated overflow slots."""

    def test_public_r1_preserves_explicit_spelling_and_relocates_generated_slot(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_key = str(base + 1)
        left = _make_generated_overflow_pair()
        right = _make_explicit_overflow({str(base): "z", gen_key: "kept"})

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R1":
                    return right
            return value

        result = decode("a=L&a=R1", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        assert result[str(base)] == "x"
        assert result[gen_key] == "kept"
        assert result[str(base + 2)] == "y"
        assert result[str(2 * base + 2)] == "z"
        assert len(result) == 4
        # Provenance: gen_key is now explicit; relocated slot and shifted slot are generated.
        assert result.generated_index_for_key(gen_key) is None
        assert result.generated_index_for_key(str(base + 2)) == base + 2
        assert result.generated_index_for_key(str(2 * base + 2)) == 2 * base + 2
        assert result.max_index == 2 * base + 2

    def test_public_r2_and_subsequent_append_preserve_all_values(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_key = str(base + 1)
        left = _make_generated_overflow_pair()
        right = _make_explicit_overflow({"21": "rx", gen_key: "rz"})

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R2":
                    return right
            return value

        result = decode("a=L&a=R2&a=after", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        assert result[str(base)] == "x"
        assert result[gen_key] == "rz"
        assert result[str(base + 2)] == "y"
        assert result[str(base + 2 + 21)] == "rx"
        assert result[str(base + 2 + 22)] == "after"
        assert len(result) == 5
        assert result.generated_index_for_key(gen_key) is None
        assert result.generated_index_for_key(str(base + 2)) == base + 2
        assert result.generated_index_for_key(str(base + 2 + 22)) == base + 2 + 22

    def test_explicit_key_at_proposed_relocation_target_and_reversed_order(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        k1 = str(base + 1)
        k2 = str(base + 2)

        for entries in (
            {k1: "exp1", k2: "exp2", "21": "rx"},
            {k2: "exp2", k1: "exp1", "21": "rx"},
        ):
            left = _make_generated_overflow_pair()
            right = _make_explicit_overflow(entries)

            def custom_decoder(
                value: t.Optional[str],
                charset: t.Optional[t.Any] = None,
                kind: t.Optional[DecodeKind] = None,
                _left: t.Dict[str, t.Any] = left,
                _right: t.Dict[str, t.Any] = right,
            ) -> t.Any:
                if kind == DecodeKind.VALUE:
                    if value == "L":
                        return _left
                    if value == "R":
                        return _right
                return value

            result = decode("a=L&a=R&a=tail", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
            assert isinstance(result, OverflowDict)
            assert result[str(base)] == "x"
            assert result[k1] == "exp1"
            assert result[k2] == "exp2"
            # Displaced generated 'y' skips occupied k2 and lands at base + 3.
            assert result[str(base + 3)] == "y"
            assert result[str(base + 2 + 21)] == "rx"
            assert result[str(base + 2 + 22)] == "tail"
            assert len(result) == 6
            assert result.generated_index_for_key(k1) is None
            assert result.generated_index_for_key(k2) is None
            assert result.generated_index_for_key(str(base + 3)) == base + 3

    def test_multiple_displaced_generated_keys_in_reversed_source_order(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        g1 = str(base + 1)
        g2 = str(base + 2)
        g3 = str(base + 3)

        left_one = _make_generated_overflow_pair()

        def left_builder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE and value == "L1":
                return left_one
            return value

        left = decode("a=L1&a=y2", DecodeOptions(decoder=left_builder, list_limit=1))["a"]
        assert isinstance(left, OverflowDict)
        assert left[g1] == "y"
        assert left[g2] == "y2"
        assert left.generated_index_for_key(g1) == base + 1
        assert left.generated_index_for_key(g2) == base + 2

        # Reversed explicit keys covering g2, g1, and proposed destination g3, plus index 0 & 2 for overflow.
        right = _make_explicit_overflow({g3: "block", g2: "exp2", g1: "exp1", "0": "r0", "2": "r2"})

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R":
                    return right
            return value

        result = decode("a=L&a=R", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        assert result[str(base)] == "x"
        assert result[g1] == "exp1"
        assert result[g2] == "exp2"
        assert result[g3] == "block"
        # Relocated generated occupants keep deterministic ascending order ahead of shifted r0 and r2.
        assert result[str(base + 4)] == "y"
        assert result[str(base + 5)] == "y2"
        assert result[str(base + 6)] == "r0"
        assert result[str(base + 7)] == "r2"
        assert len(result) == 8
        assert result.generated_index_for_key(g1) is None
        assert result.generated_index_for_key(g2) is None
        assert result.generated_index_for_key(g3) is None
        assert result.generated_index_for_key(str(base + 4)) == base + 4
        assert result.generated_index_for_key(str(base + 5)) == base + 5
        assert result.generated_index_for_key(str(base + 6)) == base + 6
        assert result.generated_index_for_key(str(base + 7)) == base + 7
        assert result.max_index == base + 7

    def test_deleted_and_reinserted_key_is_treated_as_explicit_collision(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        k1 = str(base + 1)
        left = _make_generated_overflow_pair()
        assert isinstance(left, OverflowDict)
        del left[k1]
        left[k1] = "reinserted_explicit"
        assert left.generated_index_for_key(k1) is None

        right = _make_explicit_overflow({k1: "incoming_explicit", "21": "rx"})

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R":
                    return right
            return value

        result = decode("a=L&a=R", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        # Explicit-vs-explicit overwrites without fabricating a relocated duplicate.
        assert result[k1] == "incoming_explicit"
        assert "reinserted_explicit" not in result.values()
        assert result[str(base)] == "x"
        assert result[str(base + 2 + 21)] == "rx"
        assert len(result) == 3

    def test_explicit_vs_explicit_collision_overwrites_without_relocation(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        k1 = str(base + 1)
        left = _make_explicit_overflow({str(base): "x", k1: "left_explicit"})
        right = _make_explicit_overflow({k1: "right_explicit", "21": "rx"})

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R":
                    return right
            return value

        result = decode("a=L&a=R", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        assert result[str(base)] == "x"
        assert result[k1] == "right_explicit"
        assert "left_explicit" not in result.values()
        assert result[str(base + 1 + 21)] == "rx"
        assert len(result) == 3

    def test_strict_limit_failure_leaves_target_unmutated(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_key = str(base + 1)
        left = _make_generated_overflow_pair()
        right = _make_explicit_overflow({gen_key: "kept", "21": "rx"})
        assert isinstance(left, OverflowDict)
        before = dict(left)

        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.combine(left, right, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), _own=True)
        assert dict(left) == before

        # Also test strict limit firing on relocation itself (explicit-only overflow source).
        explicit_only = OverflowDict({gen_key: "kept"}, max_index=-1, named=True)
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.combine(left, explicit_only, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), _own=True)
        assert dict(left) == before

        # And test strict limit firing on shifted index when no generated slot is displaced.
        plain_right = _make_explicit_overflow({"21": "rx", "tag": "v"})
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.combine(left, plain_right, DecodeOptions(list_limit=1, raise_on_limit_exceeded=True), _own=True)
        assert dict(left) == before

    def test_userstring_equal_key_relocates_generated_slot_and_preserves_incoming_key(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_str = str(base + 1)
        left = _make_generated_overflow_pair()
        incoming_key = UserString(gen_str)
        right = OverflowDict({incoming_key: "e", "0": "z"}, max_index=0)

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return left
                if value == "R":
                    return right
            return value

        result = decode("a=L&a=R", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
        assert isinstance(result, OverflowDict)
        assert result[str(base)] == "x"
        assert result[gen_str] == "e"
        assert result[str(base + 2)] == "y"
        assert result[str(base + 3)] == "z"
        assert len(result) == 4
        # Provenance: incoming UserString is explicit and preserved as the stored key object.
        assert result.generated_index_for_key(gen_str) is None
        assert result.generated_index_for_key(str(base + 2)) == base + 2
        assert result.generated_index_for_key(str(base + 3)) == base + 3
        stored_keys = [k for k in result.keys() if k == gen_str]
        assert len(stored_keys) == 1
        assert isinstance(stored_keys[0], UserString)

        # Direct Utils.combine check + subsequent spread treats b+1 as explicit.
        combined = Utils.combine(left, right, DecodeOptions(list_limit=1))
        assert isinstance(combined, OverflowDict)
        assert combined.live_generated_indices() == {base + 2, base + 3}
        follow = Utils.combine(combined, OverflowDict({gen_str: "e2"}, max_index=-1), DecodeOptions(list_limit=1))
        assert isinstance(follow, OverflowDict)
        assert follow[gen_str] == "e2"
        assert follow[str(base + 2)] == "y"
        assert len(follow) == 4

        # Non-str explicit key that does not collide with any generated slot takes the miss path cleanly.
        miss_key = UserString("not_generated")
        left_miss = _make_generated_overflow_pair()
        assert isinstance(left_miss, OverflowDict)
        left_miss[miss_key] = "old"
        right_miss = OverflowDict({UserString("not_generated"): "new", "0": "z"}, max_index=0)
        res_miss = Utils.combine(left_miss, right_miss, DecodeOptions(list_limit=1))
        assert isinstance(res_miss, OverflowDict)
        assert res_miss["not_generated"] == "new"
        assert res_miss[gen_str] == "y"
        assert res_miss[str(base + 2)] == "z"

    def test_spread_overflow_copy_failure_leaves_target_unmutated(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_key = str(base + 1)

        class _FailingCopyDict(dict):  # type: ignore[type-arg]
            def __copy__(self) -> "_FailingCopyDict":
                raise ValueError("copy failed")

        left = _make_generated_overflow_pair()
        assert isinstance(left, OverflowDict)
        before_items = dict(left)
        before_gen = left.live_generated_indices()
        before_max = left.max_index
        before_named = left.named

        bad_right = OverflowDict({gen_key: "e", "0": _FailingCopyDict(k="v")}, max_index=0)
        with pytest.raises(ValueError, match="copy failed"):
            _spread_overflow(left, base + 2, bad_right)

        assert dict(left) == before_items
        assert left.live_generated_indices() == before_gen
        assert left.max_index == before_max
        assert left.named == before_named

    def test_str_subclass_with_overridden_predicate_or_equality_relocates_generated_slot(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        gen_str = str(base + 1)

        class _NoDigitStr(str):
            def isdigit(self) -> bool:
                return False

        class _AliasStr(str):
            def __hash__(self) -> int:
                return hash(gen_str)

            def __eq__(self, other: object) -> bool:
                return other == gen_str

        for custom_key in (_NoDigitStr(gen_str), _AliasStr("alias")):
            left = _make_generated_overflow_pair()
            right = OverflowDict({custom_key: "e", "0": "z"}, max_index=0)

            def custom_decoder(
                value: t.Optional[str],
                charset: t.Optional[t.Any] = None,
                kind: t.Optional[DecodeKind] = None,
                _left: t.Dict[str, t.Any] = left,
                _right: OverflowDict = right,
            ) -> t.Any:
                if kind == DecodeKind.VALUE:
                    if value == "L":
                        return _left
                    if value == "R":
                        return _right
                return value

            result = decode("a=L&a=R", DecodeOptions(decoder=custom_decoder, list_limit=1))["a"]
            assert isinstance(result, OverflowDict)
            assert result[str(base)] == "x"
            assert result[gen_str] == "e"
            assert result[str(base + 2)] == "y"
            assert result[str(base + 3)] == "z"
            assert len(result) == 4
            assert result.live_generated_indices() == {base + 2, base + 3}
            assert any(k is custom_key for k in result)

            combined = Utils.combine(_make_generated_overflow_pair(), right, DecodeOptions(list_limit=1))
            assert isinstance(combined, OverflowDict)
            assert combined.live_generated_indices() == {base + 2, base + 3}
            assert any(k is custom_key for k in combined)

        # Cover OverflowDict incremental _generated_keys cache across empty, delete, merge, and clear.
        empty = OverflowDict()
        assert empty.generated_slot_for_key("0") is None
        d1 = _make_generated_overflow_pair()
        assert isinstance(d1, OverflowDict)
        assert d1.generated_slot_for_key(UserString(gen_str)) == (base + 1, gen_str)
        d1.mark_generated(base + 2)
        d1[str(base + 2)] = "y2"
        d2 = OverflowDict({str(base + 3): "y3"}, max_index=base + 3, generated_indices={base + 3})
        d1[str(base + 3)] = "y3"
        d1.merge_generated_from(d2)
        assert d1.generated_slot_for_key(UserString(str(base + 3))) == (base + 3, str(base + 3))
        del d1[UserString(gen_str)]
        assert d1.generated_slot_for_key(UserString(gen_str)) is None
        d1.clear()
        assert d1.generated_slot_for_key(UserString(str(base + 2))) is None

    def test_reusing_spread_result_with_aliasing_str_subclass_preserves_explicit_key(self) -> None:
        base = MAX_SAFE_ARRAY_INDEX
        k1 = str(base + 1)
        k2 = str(base + 2)
        opt = DecodeOptions(list_limit=1)

        class _AliasB2AsB1(str):
            def __hash__(self) -> int:
                return hash(k1)

            def __eq__(self, other: object) -> bool:
                return k1 == other if type(other) is str else self is other

        key = _AliasB2AsB1(k2)
        first = Utils.combine(_make_generated_overflow_pair(), OverflowDict({key: "e", "0": "z"}, max_index=0), opt)
        assert isinstance(first, OverflowDict)
        assert first[k1] == "e"
        assert first[k2] == "y"
        assert first.live_generated_indices() == {base + 2, base + 3}
        assert first.generated_index_for_key(key) is None
        assert first.generated_slot_for_key(key) is None

        def custom_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return _make_generated_overflow_pair()
                if value == "R":
                    return first
            return value

        decoded = decode("a=L&a=R", DecodeOptions(list_limit=1, decoder=custom_decoder))["a"]
        combined = Utils.combine(_make_generated_overflow_pair(), first, opt)
        for res in (decoded, combined):
            assert isinstance(res, OverflowDict)
            assert res[str(base)] == "x"
            assert res[k1] == "e"
            assert res[k2] == "y"
            assert any(k is key for k in res)
            assert len(res) == 6
            # Only the three numeric entries from `first` shift; `key` stays explicit and target `y` moves to b+2.
            assert res.generated_index_for_key(key) is None
            assert res.generated_index_for_key(k1) is None
            assert res.generated_index_for_key(k2) == base + 2
            assert res.live_generated_indices() == {
                base + 2,
                2 * base + 2,
                2 * base + 4,
                2 * base + 5,
            }

        # Complementary control: manually supplied source provenance matches non-str / str-subclass keys by equality.
        class _NoDigitStr(str):
            def isdigit(self) -> bool:
                return False

        for src_key in (_NoDigitStr(k1), _AliasB2AsB1("alias"), UserString(k1)):
            src = OverflowDict({src_key: "gen_val"}, max_index=base + 1, generated_indices={base + 1})
            assert src.generated_index_for_key(src_key) == base + 1
            merged = Utils.combine(_make_generated_overflow_pair(), src, opt)
            assert isinstance(merged, OverflowDict)
            assert merged[k1] == "y"
            assert merged[str(2 * base + 3)] == "gen_val"
            assert merged.live_generated_indices() == {base + 1, 2 * base + 3}

        # Canonical-looking subclass text ("1") with live generated provenance prefers equality lookup
        # over canonical parsing for both ordering and spreading on decode and Utils.combine.
        canon_alias = _AliasB2AsB1("1")
        mixed_src = OverflowDict({canon_alias: "gen", "2": "two"}, max_index=base + 1, generated_indices={base + 1})
        assert mixed_src.generated_index_for_key(canon_alias) == base + 1
        assert mixed_src.live_generated_indices() == {base + 1}

        def mixed_decoder(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                if value == "L":
                    return _make_generated_overflow_pair()
                if value == "R":
                    return mixed_src
            return value

        mixed_decoded = decode("a=L&a=R", DecodeOptions(list_limit=1, decoder=mixed_decoder))["a"]
        mixed_combined = Utils.combine(_make_generated_overflow_pair(), mixed_src, opt)
        expected_items = [
            (str(base), "x"),
            (k1, "y"),
            (str(base + 4), "two"),
            (str(2 * base + 3), "gen"),
        ]
        for res in (mixed_decoded, mixed_combined):
            assert isinstance(res, OverflowDict)
            assert list(res.items()) == expected_items
            assert res.live_generated_indices() == {base + 1, base + 4, 2 * base + 3}

        # Explicit AliasStr("1") without generated provenance is NOT misclassified as canonical index 1;
        # a plain str subclass equal to "1" still resolves as canonical index 1.
        class _PlainSubStr(str):
            pass

        explicit_canon_alias = OverflowDict({canon_alias: "e", _PlainSubStr("1"): "p1"}, max_index=1)
        assert explicit_canon_alias.overflow_index_for_key(canon_alias) is None
        assert explicit_canon_alias.overflow_index_for_key(_PlainSubStr("1")) == 1
        res_explicit_alias = Utils.combine(_make_generated_overflow_pair(), explicit_canon_alias, opt)
        assert isinstance(res_explicit_alias, OverflowDict)
        assert res_explicit_alias[k1] == "e"
        assert res_explicit_alias[k2] == "y"
        assert res_explicit_alias[str(base + 3)] == "p1"
        assert any(k is canon_alias for k in res_explicit_alias)

        # Scalar-first merge reserves non-str explicit keys (e.g. UserString) equal to shifted destinations.
        explicit_dest = UserString(str(base + 2))
        pairs: t.List[t.Tuple[t.Any, t.Any]] = [(canon_alias, "gen"), (explicit_dest, "explicit")]
        for order in (pairs, pairs[::-1]):
            src_shift = OverflowDict({"0": "zero", **dict(order)}, max_index=base + 1, generated_indices={base + 1})
            shifted = Utils.merge("s", src_shift, opt)
            assert isinstance(shifted, OverflowDict)
            assert shifted["0"] == "s"
            assert shifted["1"] == "zero"
            assert shifted[str(base + 2)] == "explicit"
            assert shifted[str(base + 3)] == "gen"
            assert len(shifted) == 4
            assert any(k is explicit_dest for k in shifted)
            assert shifted.max_index == base + 3
            assert shifted.live_generated_indices() == {base + 3}
