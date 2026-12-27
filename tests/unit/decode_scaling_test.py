"""Structural scaling guard for the decoder's merge paths (not part of the default test run).

Run it with ``pytest -m scaling``. It counts the Python lines executed inside ``qs_codec`` while decoding inputs of
two sizes. That count does not depend on the machine, so the check needs no timing thresholds: a workload that does
work proportional to the number of entries already merged (copying a growing list per key, rebuilding a set of the
keys of the target, visiting every hole of a sparse list) makes the count grow with the square of the input, and the
ratio for a four times larger input goes from about 4 to about 16.

Work done inside C code (building, copying or deleting from a large list in one statement) is not counted;
``scripts/bench_decode_merge.py`` measures wall-clock time, which includes it.
"""

import sys
import typing as t
from collections import UserString
from pathlib import Path

import pytest

import qs_codec
from qs_codec import DecodeKind, DecodeOptions, decode
from qs_codec.constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from qs_codec.models.overflow_dict import OverflowDict

pytestmark = pytest.mark.scaling

_PACKAGE_DIR = str(Path(qs_codec.__file__).resolve().parent)
_SMALL = 250
_LARGE = 1000
# linear growth is a ratio of 4 and quadratic growth one of 16
_MAX_RATIO = 6.0

_HIGH = 10**9


def _count_lines(payload: t.Any, options: DecodeOptions) -> int:
    count = 0

    def local_trace(_frame: t.Any, event: str, _arg: t.Any) -> t.Any:
        nonlocal count
        if event == "line":
            count += 1
        return local_trace

    def global_trace(frame: t.Any, _event: str, _arg: t.Any) -> t.Any:
        return local_trace if frame.f_code.co_filename.startswith(_PACKAGE_DIR) else None

    previous = sys.gettrace()
    sys.settrace(global_trace)
    try:
        decode(payload, options)
    finally:
        sys.settrace(previous)
    return count


def _query(parts: t.Iterable[str]) -> str:
    return "&".join(parts)


_WORKLOADS: t.Dict[str, t.Tuple[t.Callable[[int], t.Any], t.Dict[str, t.Any]]] = {
    "duplicates": (lambda n: _query(f"a={i}" for i in range(n)), {"list_limit": _HIGH}),
    "bracket pushes": (lambda n: _query(f"a[]={i}" for i in range(n)), {"list_limit": _HIGH}),
    "ascending indices": (lambda n: _query(f"a[{i}]={i}" for i in range(n)), {"list_limit": _HIGH}),
    "descending indices": (lambda n: _query(f"a[{i}]={i}" for i in reversed(range(n))), {"list_limit": _HIGH}),
    "sparse indices": (lambda n: _query(f"a[{i * 3}]={i}" for i in range(n)), {"list_limit": _HIGH}),
    "nested lists": (lambda n: _query(f"a[{i // 50}][{i % 50}]={i}" for i in range(n)), {"list_limit": _HIGH}),
    "scalar and container": (
        lambda n: _query(f"a={i}" if i % 2 == 0 else f"a[k{i}]={i}" for i in range(n)),
        {"list_limit": _HIGH},
    ),
    "distinct top-level keys": (lambda n: _query(f"k{i}=v" for i in range(n)), {}),
    "distinct nested keys": (lambda n: _query(f"a[k{i}]=v" for i in range(n)), {}),
    "past the list limit": (lambda n: _query(f"a[]={i}" for i in range(n)), {}),
    "comma groups": (lambda n: _query(f"a={i},{i + 1}" for i in range(n)), {"comma": True, "list_limit": _HIGH}),
    "strict limit": (
        lambda n: _query(f"a[]={i}" for i in range(n)),
        {"list_limit": _HIGH, "raise_on_limit_exceeded": True},
    ),
    "mapping input": (lambda n: {f"a[{i}]": str(i) for i in range(n)}, {"list_limit": _HIGH}),
    "non-strict scalar writes": (
        lambda n: "a[k][seed]=0&" + _query(f"a[k]tail{i}=v{i}" for i in range(n)),
        {"strict_merge": False},
    ),
    "strided sparse indices": (lambda n: _query(f"a[{i * 1024}]=v" for i in range(n)), {"list_limit": _HIGH}),
    "many folded plain and bracket pairs": (
        lambda n: _query(
            [*(f"k{i}=0" for i in range(n)), *(f"k{i}[]=1" for i in range(n)), *(f"k{i}=2" for i in range(n))]
        ),
        {"list_limit": _HIGH},
    ),
    "one hot folded plain and bracket pair": (
        lambda n: _query(f"a={i}" if i % 2 == 0 else f"a[]={i}" for i in range(n)),
        {"list_limit": _HIGH},
    ),
}


@pytest.mark.parametrize("name", sorted(_WORKLOADS))
def test_decode_work_grows_linearly_with_the_input(name: str) -> None:
    build, options_kwargs = _WORKLOADS[name]
    options = DecodeOptions(parameter_limit=float("inf"), **options_kwargs)

    small = _count_lines(build(_SMALL), options)
    large = _count_lines(build(_LARGE), options)

    assert large / small < _MAX_RATIO, f"{name}: {small} lines for {_SMALL} entries, {large} for {_LARGE}"


def test_overflow_spread_duplicate_folding_scales_linearly() -> None:
    """Repeated overflow-dict duplicates must probe target directly instead of rescanning all target keys."""
    hash_calls = 0

    class _CountingKey:
        def __hash__(self) -> int:
            nonlocal hash_calls
            hash_calls += 1
            return id(self)

        def __eq__(self, other: object) -> bool:
            return self is other

    def run(n: int) -> int:
        nonlocal hash_calls
        hash_calls = 0

        def dec(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind == DecodeKind.VALUE:
                return OverflowDict({_CountingKey(): 1, "0": "x"}, max_index=0)
            return value

        query = "&".join("a=x" for _ in range(n))
        res = decode(query, DecodeOptions(list_limit=1, parameter_limit=n + 1, decoder=dec))["a"]
        assert len(res) == 2 * n
        return hash_calls

    small = run(100)
    large = run(400)
    assert large / small < _MAX_RATIO, f"overflow spread hashing grew non-linearly: {small} -> {large}"


def test_repeated_non_str_explicit_key_above_safe_cap_scales_linearly() -> None:
    """Repeated non-str explicit keys on an overflow target above 2^53-1 must not rebuild lookup O(n) times."""
    base = MAX_SAFE_ARRAY_INDEX

    def build_and_count(n: int) -> int:
        seed = decode(f"a[{base}]=x&a=y", DecodeOptions(list_limit=1))["a"]

        def dec(
            value: t.Optional[str],
            charset: t.Optional[t.Any] = None,
            kind: t.Optional[DecodeKind] = None,
        ) -> t.Any:
            if kind != DecodeKind.VALUE:
                return value
            return seed if value == "L" else OverflowDict({UserString("tag"): 1, "0": "x"}, max_index=0)

        query = "&".join(["a=L"] + ["a=x"] * (n - 1))
        opts = DecodeOptions(list_limit=1, parameter_limit=n + 1, decoder=dec)
        lines = _count_lines(query, opts)
        res = decode(query, opts)["a"]
        assert len(res) == n + 2
        return lines

    small = build_and_count(100)
    large = build_and_count(400)
    assert (
        large / small < _MAX_RATIO
    ), f"repeated non-str explicit key above safe cap grew non-linearly: {small} -> {large}"
