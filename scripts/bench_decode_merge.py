#!/usr/bin/env python3
"""Local decode scaling benchmark for the merge paths (not used by CI).

Each workload is decoded at doubling input sizes. The interesting number is the ratio between the time at the
largest size and at a quarter of it: about 4x means linear growth, about 16x means quadratic growth. Absolute
timings depend on the machine and are only printed for reference.

Usage:
    python scripts/bench_decode_merge.py
    python scripts/bench_decode_merge.py --sizes 250,500,1000,2000,4000,8000,16000,32000
    python scripts/bench_decode_merge.py --only duplicates,indexed --samples 5
    python scripts/bench_decode_merge.py --check            # exit 1 if a workload grows worse than --max-ratio
    python scripts/bench_decode_merge.py --src /path/to/other/checkout/src   # compare another revision
"""

from __future__ import annotations

import argparse
import platform
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_SIZES = (250, 500, 1000, 2000, 4000, 8000, 16000)
HIGH_LIMIT = 10**9


@dataclass(frozen=True)
class Workload:
    """A named input generator plus the options it is decoded with."""

    name: str
    description: str
    build: Callable[[int], Any]
    options: Dict[str, Any]


def _query(parts: Sequence[str]) -> str:
    return "&".join(parts)


def duplicates(n: int) -> str:
    return _query(f"a={i}" for i in range(n))


def bracket_pushes(n: int) -> str:
    return _query(f"a[]={i}" for i in range(n))


def indexed(n: int) -> str:
    return _query(f"a[{i}]={i}" for i in range(n))


def reversed_indices(n: int) -> str:
    return _query(f"a[{i}]={i}" for i in reversed(range(n)))


def sparse(n: int) -> str:
    return _query(f"a[{i * 3}]={i}" for i in range(n))


def nested_lists(n: int) -> str:
    width = 50
    return _query(f"a[{i // width}][{i % width}]={i}" for i in range(n))


def mixed_scalar_container(n: int) -> str:
    parts: List[str] = []
    for i in range(n):
        parts.append(f"a={i}" if i % 2 == 0 else f"a[k{i}]={i}")
    return _query(parts)


def soft_overflow(n: int) -> str:
    return _query(f"a[]={i}" for i in range(n))


def comma_groups(n: int) -> str:
    return _query(f"a={i},{i + 1}" for i in range(n))


def nested_far_pairs(n: int) -> str:
    # two writes per list, at an index that grows with the input
    return _query(f"a[{i}][{n * 8}]=x&a[{i}][{n * 8 - 1}]=y" for i in range(n // 2))


def nested_far_after_push(n: int) -> str:
    return _query(f"a[{i}][]=x&a[{i}][{n * 8}]=y" for i in range(n // 2))


def flat_keys(n: int) -> str:
    return _query(f"k{i}=v" for i in range(n))


def nested_keys(n: int) -> str:
    return _query(f"a[k{i}]=v" for i in range(n))


def object_input(n: int) -> Dict[str, Any]:
    return {f"a[{i}]": str(i) for i in range(n)}


def object_input_lists(n: int) -> Dict[str, Any]:
    return {"a": [str(i) for i in range(n)], "a[]": [str(i) for i in range(n)]}


WORKLOADS: Tuple[Workload, ...] = (
    Workload("duplicates", "a=0&a=1&... (duplicates=combine)", duplicates, {"list_limit": HIGH_LIMIT}),
    Workload("bracket_pushes", "a[]=0&a[]=1&...", bracket_pushes, {"list_limit": HIGH_LIMIT}),
    Workload("indexed", "a[0]&a[1]&... ascending", indexed, {"list_limit": HIGH_LIMIT}),
    Workload("reversed", "a[n-1]&...&a[0] descending", reversed_indices, {"list_limit": HIGH_LIMIT}),
    Workload("sparse", "a[0]&a[3]&a[6]&... (holes)", sparse, {"list_limit": HIGH_LIMIT}),
    Workload("nested_lists", "a[i][j] (50 columns)", nested_lists, {"list_limit": HIGH_LIMIT}),
    Workload("far_pairs", "a[i][8n]&a[i][8n-1] (two writes per list)", nested_far_pairs, {"list_limit": HIGH_LIMIT}),
    Workload("far_after_push", "a[i][]&a[i][8n]", nested_far_after_push, {"list_limit": HIGH_LIMIT}),
    Workload("mixed", "a=&a[kN]= alternating scalar/container", mixed_scalar_container, {"list_limit": HIGH_LIMIT}),
    Workload("flat_keys", "k0=v&k1=v&... distinct top-level keys", flat_keys, {}),
    Workload("nested_keys", "a[k0]=v&a[k1]=v&... distinct keys under one parent", nested_keys, {}),
    Workload("soft_overflow", "a[]= past the default list_limit", soft_overflow, {}),
    Workload("comma", "a=i,i+1 repeated (comma=True)", comma_groups, {"comma": True, "list_limit": HIGH_LIMIT}),
    Workload(
        "strict_limit",
        "a[]= with raise_on_limit_exceeded enabled",
        bracket_pushes,
        {"list_limit": HIGH_LIMIT, "raise_on_limit_exceeded": True},
    ),
    Workload("object_input", "mapping with a[i] keys", object_input, {"list_limit": HIGH_LIMIT}),
    Workload("object_lists", "mapping with a and a[] lists", object_input_lists, {"list_limit": HIGH_LIMIT * 2}),
)


def load_decoder(src: Optional[str]) -> Tuple[Callable[..., Any], Any, str]:
    """Import ``decode``/``DecodeOptions`` from ``src`` (default: this checkout) and report where from."""
    path = Path(src).resolve() if src else ROOT / "src"
    sys.path.insert(0, str(path))
    import qs_codec  # noqa: E402  (path is set up above)

    return qs_codec.decode, qs_codec.DecodeOptions, str(Path(qs_codec.__file__).resolve().parent)


def measure(decode: Callable[..., Any], payload: Any, options: Any, warmups: int, samples: int) -> float:
    """Return the median wall time in milliseconds of one decode."""
    for _ in range(warmups):
        decode(payload, options)
    times: List[float] = []
    for _ in range(samples):
        start = time.perf_counter()
        decode(payload, options)
        times.append((time.perf_counter() - start) * 1000.0)
    return statistics.median(times)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default=",".join(map(str, DEFAULT_SIZES)), help="comma-separated input sizes")
    parser.add_argument("--only", default="", help="comma-separated workload names (default: all)")
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--src", default=None, help="a src directory to import qs_codec from")
    parser.add_argument("--check", action="store_true", help="exit 1 if a workload scales worse than --max-ratio")
    parser.add_argument(
        "--max-ratio",
        type=float,
        default=8.0,
        help="largest accepted time ratio for a 4x larger input (linear is about 4, quadratic about 16)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    sizes = [int(s) for s in args.sizes.split(",") if s]
    if len(sizes) < 3:
        print("need at least three sizes", file=sys.stderr)
        return 2
    selected = {name for name in args.only.split(",") if name}
    names = [w.name for w in WORKLOADS]
    unknown = sorted(selected.difference(names))
    if unknown:
        print(f"unknown workload: {', '.join(unknown)} (known: {', '.join(names)})", file=sys.stderr)
        return 2
    workloads = [w for w in WORKLOADS if not selected or w.name in selected]

    decode, decode_options, location = load_decoder(args.src)
    print(f"python {platform.python_version()} ({platform.python_implementation()}), qs_codec from {location}")
    print(f"warmups={args.warmups} samples={args.samples} (median ms); ratio = t(n) / t(n/4)")
    print()

    header = f"{'workload':<16}" + "".join(f"{n:>10}" for n in sizes) + f"{'ratio':>9}"
    print(header)
    print("-" * len(header))

    failures: List[str] = []
    largest, quarter = sizes[-1], None
    for size in sizes:
        if size * 4 == largest:
            quarter = size
    for workload in workloads:
        options = decode_options(parameter_limit=float("inf"), **workload.options)
        timings: Dict[int, float] = {}
        for size in sizes:
            timings[size] = measure(decode, workload.build(size), options, args.warmups, args.samples)
        ratio = timings[largest] / timings[quarter] if quarter and timings[quarter] > 0 else float("nan")
        flag = ""
        if args.check and ratio == ratio and ratio > args.max_ratio:
            failures.append(f"{workload.name}: x{ratio:.1f} (> {args.max_ratio})")
            flag = "  <-- grows too fast"
        print(
            f"{workload.name:<16}" + "".join(f"{timings[n]:>10.1f}" for n in sizes) + f"{ratio:>9.1f}" + flag,
            flush=True,
        )

    if args.check and quarter is None:
        print("--check needs a size that is a quarter of the largest one", file=sys.stderr)
        return 2
    if failures:
        print("\nscaling check failed:\n  " + "\n  ".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
