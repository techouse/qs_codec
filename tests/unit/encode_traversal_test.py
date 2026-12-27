"""Cycle detection, shared references and encoding depth."""

import sys
import typing as t
from contextlib import nullcontext as does_not_raise

import pytest

from qs_codec import EncodeOptions, ListFormat, encode


class TestEncode:
    """Distinguish repeated references from cycles and enforce depth limits."""

    def test_does_not_crash_when_parsing_circular_references(self) -> None:
        a: t.Dict[str, t.Any] = dict()
        a["b"] = a

        with pytest.raises(ValueError):
            encode({"foo[bar]": "baz", "foo[baz]": a})

        circular: t.Dict[str, t.Any] = {"a": "value"}
        circular["a"] = circular

        with pytest.raises(ValueError):
            encode(circular)

        arr: t.List[str] = ["a"]

        with does_not_raise():
            encode({"x": arr, "y": arr})

        assert encode({"x": arr, "y": arr}, options=EncodeOptions(encode=False)) == "x[0]=a&y[0]=a"

    def test_circular_reference_at_different_position(self) -> None:
        # Create a structure where a circular reference is detected at a different position
        # than the current step, which should trigger lines 152-155 and 157 in encode.py
        a: t.Dict[str, t.Any] = {}
        b: t.Dict[str, t.Any] = {"a": a}
        c: t.Dict[str, t.Any] = {"b": b}
        a["c"] = c  # This creates a circular reference: a -> c -> b -> a

        # This should raise a ValueError with "Circular reference detected"
        with pytest.raises(ValueError, match="Circular reference detected"):
            encode({"root": a})

    def test_default_parameter_assignments(self) -> None:
        # Exercise the generic worker defaults directly; the linear fast path is disabled via `filter_`.
        from weakref import WeakKeyDictionary

        from qs_codec.encode import _encode

        value = {"test": "value"}

        result = _encode(
            value=value,
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix=None,
            comma_round_trip=None,
            comma_compact_nulls=False,
            encoder=None,
            serialize_date=lambda dt: dt.isoformat(),
            sort=None,
            filter_=["test"],
            formatter=None,
        )

        assert result == ["[test]=value"]

    def test_exception_in_getitem(self) -> None:
        # Test that the code handles exceptions when accessing object properties
        # This should trigger the try-except block in lines 242-246 of encode.py

        class BrokenObject:
            def __getitem__(self, key):
                # Always raise an exception
                raise Exception("Cannot access item")

            def keys(self):
                # Return a key that will trigger __getitem__
                return ["test"]

        # Create an instance of our broken object
        obj = BrokenObject()

        # Encode it - this should catch the exception and set _value_undefined = True
        result = encode({"broken": obj})

        # The result should be empty since the value is undefined
        assert result == "broken="

    def test_non_circular_duplicated_references_can_still_work(self) -> None:
        hour_of_day: t.Dict[str, t.Any] = {"function": "hour_of_day"}

        p1: t.Dict[str, t.Any] = {"function": "gte", "arguments": [hour_of_day, 0]}

        p2: t.Dict[str, t.Any] = {"function": "lte", "arguments": [hour_of_day, 23]}

        assert (
            encode(
                {"filters": {r"$and": [p1, p2]}},
                options=EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
            )
            == "filters[$and][0][function]=gte&filters[$and][0][arguments][0][function]=hour_of_day&filters[$and][0][arguments][1]=0&filters[$and][1][function]=lte&filters[$and][1][arguments][0][function]=hour_of_day&filters[$and][1][arguments][1]=23"
        )

        assert (
            encode(
                {"filters": {r"$and": [p1, p2]}},
                options=EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
            )
            == "filters[$and][][function]=gte&filters[$and][][arguments][][function]=hour_of_day&filters[$and][][arguments][]=0&filters[$and][][function]=lte&filters[$and][][arguments][][function]=hour_of_day&filters[$and][][arguments][]=23"
        )

        assert (
            encode(
                {"filters": {r"$and": [p1, p2]}},
                options=EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
            )
            == "filters[$and][function]=gte&filters[$and][arguments][function]=hour_of_day&filters[$and][arguments]=0&filters[$and][function]=lte&filters[$and][arguments][function]=hour_of_day&filters[$and][arguments]=23"
        )

    def test_encode_depth_guard_prevents_recursion_errors(self) -> None:
        data: t.Dict[str, t.Any] = {}
        current = data
        for _ in range(5):
            nxt: t.Dict[str, t.Any] = {}
            current["a"] = nxt
            current = nxt

        with pytest.raises(ValueError, match="Maximum encoding depth exceeded"):
            encode(data, options=EncodeOptions(max_depth=3))

    @pytest.mark.parametrize("encode_keys", [True, False])
    def test_encode_zero_depth_allows_root_scalar_but_rejects_children(self, encode_keys: bool) -> None:
        options = EncodeOptions(max_depth=0, encode=encode_keys)
        assert encode({"a": "b"}, options) == "a=b"
        with pytest.raises(ValueError, match="Maximum encoding depth exceeded"):
            encode({"a": {"b": "c"}}, options)

    def test_encode_depth_guard_does_not_cap_to_recursion_limit(self) -> None:
        # `_get_max_encode_depth` now uses `sys.maxsize` for None and explicit values directly,
        # so monkeypatching `sys.getrecursionlimit` is intentionally unnecessary here.
        data: t.Dict[str, t.Any] = {}
        current = data
        for _ in range(5):
            nxt: t.Dict[str, t.Any] = {}
            current["a"] = nxt
            current = nxt
        current["leaf"] = "x"

        with does_not_raise():
            result = encode(data, options=EncodeOptions(max_depth=10_000, encode=False))

        assert result.endswith("=x")

    @pytest.mark.parametrize(
        "max_depth, expected_error",
        [
            pytest.param(1, "Maximum encoding depth exceeded", id="max-depth-1"),
            pytest.param(2, "Maximum encoding depth exceeded", id="max-depth-2"),
            pytest.param(3, "Circular reference detected", id="max-depth-3"),
        ],
    )
    def test_encode_false_mapping_cycle_preserves_max_depth_precedence(
        self, max_depth: int, expected_error: str
    ) -> None:
        loop: t.Dict[str, t.Any] = {}
        loop["self"] = loop

        with pytest.raises(ValueError, match=expected_error):
            encode({"a": loop}, options=EncodeOptions(encode=False, max_depth=max_depth))

    def test_encode_deep_nesting_iterative_stack_safety(self) -> None:
        # Keep this above common recursion limits so recursion regressions still fail quickly.
        depth = 12_000
        if sys.implementation.name == "pypy" and sys.version_info[:2] == (3, 8):
            # Older PyPy 3.8 CI runners are much slower on this stress case.
            depth = min(depth, 4_000)
        data: t.Dict[str, t.Any] = {"leaf": "x"}
        for _ in range(depth):
            data = {"a": data}

        with does_not_raise():
            result = encode(data, options=EncodeOptions(encode=False))

        assert result.endswith("=x")
