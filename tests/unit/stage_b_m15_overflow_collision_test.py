"""Stage B3 regression tests for public M15 generated-key collision handling (DEC-14 Option A)."""

import typing as t

import pytest

from qs_codec import DecodeKind, DecodeOptions, decode
from qs_codec.constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from qs_codec.models.overflow_dict import OverflowDict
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
