"""Scan structured keys, fold duplicate bracket spellings and build nested containers."""

from __future__ import annotations

import copy
import typing as t
from collections.abc import Mapping

from .models.decode_options import DecodeOptions
from .models.overflow_dict import CommaOverflowDict, OverflowDict, parse_canonical_index
from .models.structured_key_scan import StructuredKeyScan
from .utils.decode_utils import DecodeUtils
from .utils.merge_support import (  # noqa: I101  # isort puts constants before classes
    SEQUENCE_TYPES,
    MergeBudget,
    SparseList,
)
from .utils.utils import Utils


def _list_limit_exceeded_message(limit: int) -> str:
    return f"List limit exceeded: Only {limit} element{'' if limit == 1 else 's'} allowed in a list."


def _first_structured_split_index(key: str, allow_dots: bool) -> int:
    """Return the earliest index that indicates structured syntax in ``key``."""
    split_at: int = key.find("[")
    if not allow_dots:
        return split_at

    dot_index: int = key.find(".")
    if dot_index >= 0 and (split_at < 0 or dot_index < split_at):
        split_at = dot_index

    encoded_dot_index: int = -1
    if "%" in key:
        upper: int = key.find("%2E")
        lower: int = key.find("%2e")
        if upper >= 0 and lower >= 0:
            encoded_dot_index = upper if upper < lower else lower
        else:
            encoded_dot_index = upper if upper >= 0 else lower

    if encoded_dot_index >= 0 and (split_at < 0 or encoded_dot_index < split_at):
        split_at = encoded_dot_index

    return split_at


def _leading_structured_root(key: str, options: DecodeOptions) -> str:
    """Extract root key for leading-bracket structured keys (``[]`` normalizes to ``"0"``)."""
    segments: t.List[str] = DecodeUtils.split_key_into_segments(
        original_key=key,
        allow_dots=t.cast(bool, options.allow_dots),
        max_depth=options.depth,
        strict_depth=options.strict_depth,
    )
    if not segments:
        return key

    first: str = segments[0]
    if not first.startswith("["):
        return first

    last: int = first.rfind("]")
    clean_root: str = first[1:last] if last > 0 else first[1:]
    return clean_root or "0"


def _scan_structured_keys(temp_obj: Mapping[str, t.Any], options: DecodeOptions) -> StructuredKeyScan:
    """Pre-scan keys to enable flat-query and mixed-query decode bypasses."""
    if not temp_obj:
        return StructuredKeyScan.empty()

    allow_dots: bool = t.cast(bool, options.allow_dots)
    structured_roots: t.Set[str] = set()
    structured_keys: t.Set[str] = set()

    for key in temp_obj:
        split_at: int = _first_structured_split_index(key, allow_dots)
        if split_at < 0:
            continue
        structured_keys.add(key)
        if split_at == 0:
            structured_roots.add(_leading_structured_root(key, options))
        else:
            structured_roots.add(key[:split_at])

    if not structured_keys:
        return StructuredKeyScan.empty()

    return StructuredKeyScan(
        has_any_structured_syntax=True,
        structured_roots=frozenset(structured_roots),
        structured_keys=frozenset(structured_keys),
    )


def _parse_array_value(
    value: t.Any,
    options: DecodeOptions,
    current_list_length: int,
) -> t.Any:
    """Post-process a raw scalar for list semantics and enforce ``list_limit``.

    Behavior
    --------
    - If ``comma=True`` and ``value`` is a string that contains commas, split into a list.
      With ``raise_on_limit_exceeded=True``, an over-limit comma group raises before splitting or decoding,
      including values assigned to ``[]``. Soft overflow conversion for query-string values is performed by
      ``_parse_query_string_values`` after bracket wrapping and decoding, matching upstream ``qs``.
    - Otherwise, enforce the per-list length limit by comparing ``current_list_length`` to ``options.list_limit``.
      When ``raise_on_limit_exceeded=True`` and ``current_list_length > 0``, violations raise ``ValueError``.

    Returns
    -------
    Any
        Either the original value or a list of values, without decoding (that happens later).
    """
    if isinstance(value, str) and value and options.comma and "," in value:
        if options.raise_on_limit_exceeded:
            comma_count: int = 0
            comma_index: int = value.find(",")
            while comma_index >= 0:
                comma_count += 1
                if comma_count >= options.list_limit:
                    raise ValueError(_list_limit_exceeded_message(options.list_limit))
                comma_index = value.find(",", comma_index + 1)

        return value.split(",")

    if options.raise_on_limit_exceeded and current_list_length > 0 and current_list_length >= options.list_limit:
        raise ValueError(_list_limit_exceeded_message(options.list_limit))

    return value


class _KeyTreeNode:
    """Prefix-tree node counting how many flat keys pass through or end at a segment path."""

    __slots__ = ("ends", "next", "passes")

    def __init__(self) -> None:
        self.ends: int = 0
        self.passes: int = 0
        self.next: t.Dict[str, _KeyTreeNode] = {}


def _is_bracketed_ascii_digits(segment: str) -> bool:
    r"""Return True iff ``segment`` matches JS ``/^\[\d+\]$/`` (ASCII digits ``0``-``9`` only)."""
    return (
        len(segment) >= 3 and segment[0] == "[" and segment[-1] == "]" and all("0" <= ch <= "9" for ch in segment[1:-1])
    )


def _fold_bracket_spellings(
    obj: t.Dict[str, t.Any],
    log: t.List[t.Tuple[str, t.Any]],
    options: DecodeOptions,
    budget: t.Optional[MergeBudget] = None,
) -> None:
    """Rebuild paired plain and ``[]`` spellings in arrival order under whichever spelling came first.

    Follows upstream Node ``qs`` commit ``0ca5fa89`` (without JS-only ``__proto__`` substring exclusion,
    since Python treats all string keys uniformly as data).
    """
    keys: t.List[str] = list(obj.keys())
    bases: t.List[str] = [
        key[:-2]
        for key in keys
        if key.endswith("[]") and len(key) > 2 and not key[:-2].endswith("[]") and key[:-2] in obj
    ]
    if not bases:
        return

    allow_dots: bool = t.cast(bool, options.allow_dots)
    segments_of: t.Dict[str, t.List[str]] = {}
    root: _KeyTreeNode = _KeyTreeNode()
    try:
        for k in keys:
            segments: t.List[str] = DecodeUtils.split_key_into_segments(
                original_key=k,
                allow_dots=allow_dots,
                max_depth=options.depth,
                strict_depth=options.strict_depth,
            )
            segments_of[k] = segments
            node: _KeyTreeNode = root
            for seg in segments:
                child: t.Optional[_KeyTreeNode] = node.next.get(seg)
                if child is None:
                    child = _KeyTreeNode()
                    node.next[seg] = child
                node = child
                node.passes += 1
            node.ends += 1
    except IndexError:
        # ``strict_depth`` raises here; leave keys intact so ``_parse_keys`` raises in original order.
        return

    vals_by_group: t.Dict[str, t.List[t.Any]] = {}
    for base in bases:
        base_segments: t.List[str] = segments_of[base]
        bracket_key: str = f"{base}[]"
        bracket_segments: t.List[str] = segments_of[bracket_key]
        foldable: bool = (
            len(bracket_segments) == len(base_segments) + 1
            and bracket_segments[-1] == "[]"
            and not _is_bracketed_ascii_digits(base_segments[-1])
        )
        node = root
        if foldable:
            for s_idx, seg in enumerate(base_segments):
                if seg == "[]" or (s_idx > 0 and node.ends != 0):
                    foldable = False
                    break
                node = node.next[seg]
        bracket_val: t.Any = obj[bracket_key]
        if (
            foldable
            and node.passes == 2
            and not (
                options.allow_empty_lists
                and (bracket_val == "" or (options.strict_null_handling and bracket_val is None))
            )
        ):
            vals_by_group[base] = []

    if not vals_by_group:
        return

    first_by_group: t.Dict[str, str] = {}
    for entry_key, entry_val in log:
        group: str = entry_key[:-2] if entry_key.endswith("[]") else entry_key
        group_vals: t.Optional[t.List[t.Any]] = vals_by_group.get(group)
        if group_vals is not None:
            if group not in first_by_group:
                first_by_group[group] = entry_key
            group_vals.append(entry_val)

    for group, survivor in first_by_group.items():
        vals: t.List[t.Any] = vals_by_group[group]
        folded: t.Any = vals[0]
        for v_idx in range(1, len(vals)):
            if budget is not None:
                # A container the decoder returned is copied here, unless it was counted when it was combined.
                budget.charge(folded)
                budget.charge(vals[v_idx])
            # ``vals[0]`` can be a caller-owned container from a custom decoder, so only append in place after v_idx == 1.
            folded = Utils.combine(
                folded,
                vals[v_idx],
                options,
                _copy_appended_values=False,
                _own=v_idx > 1,
            )
        other_key: str = f"{group}[]" if survivor == group else group
        del obj[other_key]
        obj[survivor] = folded


def _parse_object(
    chain: t.Union[t.List[str], t.Tuple[str, ...]],
    val: t.Any,
    options: DecodeOptions,
    values_parsed: bool,
    *,
    parse_lists: t.Optional[bool] = None,
    _sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
    _budget: t.Optional[MergeBudget] = None,
    _made_leaf: bool = False,
) -> t.Any:
    """Fold a flat key-path chain into nested containers.

    Parameters
    ----------
    chain:
        Key segments like ``["user", "[tags]", "[]"]`` produced by the key splitter.
        Bracketed indices and empty brackets are preserved here.
    val:
        The (possibly preprocessed) leaf value.
    options:
        Decoding options governing list handling, depth, and index interpretation.
    values_parsed:
        Whether `val` has already been decoded and split; influences list handling.

    Notes
    -----
    - Builds lists when encountering ``[]`` (respecting ``allow_empty_lists`` and null handling).
    - Converts bracketed **numeric** segments into list indices when allowed and within ``list_limit``.
    - When ``list_limit`` is negative, **numeric-indexed bracket segments** are treated as map keys
      (i.e., index-based list growth is disabled). Empty brackets (``[]``) still create lists unless
      ``raise_on_limit_exceeded`` is True; with ``raise_on_limit_exceeded=True``, any list-growth operation
      (empty brackets, comma-split, nested pushes) raises immediately.
    - Inside bracket segments, a custom key decoder may leave percent-encoded dots (``%2E/%2e``). When
      ``decode_dot_in_keys`` is True, these are normalized to ``.`` here. Top-level dot splitting is already
      handled by the splitter.
    - When list parsing is disabled and an empty segment is encountered, coerces to ``{"0": leaf}`` to preserve round-trippability with other ports.
    """
    parse_lists_enabled: bool = options.parse_lists if parse_lists is None else parse_lists
    current_list_length: int = 0

    if isinstance(val, list) and _sparse_by_origin:
        val = _sparse_by_origin.get(id(val), val)

    # If the chain ends with an empty list marker `[]`, check whether the joined parent segments form a
    # canonical non-negative numeric index into a list/tuple `val` (matching Node `qs` `lib/parse.js`,
    # independent of `parse_lists`). Measure length for `list`/`tuple` (element count) and `str`
    # (UTF-16 code units, so astral scalars like `"😀"` have length 2); non-sequence types such as
    # `int`/`bool`/`None`/`dict` yield `0` (Decision D10: no JS duck-typed `.length` or prototype lookup).
    if bool(chain) and chain[-1] == "[]":
        parent_key: t.Optional[int] = parse_canonical_index("".join(chain[0:-1]))

        if parent_key is not None and isinstance(val, (list, tuple, SparseList)) and 0 <= parent_key < len(val):
            entry: t.Any = val[parent_key]
            if isinstance(entry, list) and _sparse_by_origin:
                entry = _sparse_by_origin.get(id(entry), entry)
            if isinstance(entry, (list, tuple, SparseList)):
                current_list_length = len(entry)
            elif isinstance(entry, str):
                current_list_length = sum(2 if ord(ch) > 0xFFFF else 1 for ch in entry)

    leaf: t.Any = val if values_parsed else _parse_array_value(val, options, current_list_length)
    if leaf is not val and isinstance(leaf, list) and len(leaf) > options.list_limit:
        # A comma-split value (object input) past the limit becomes an overflow mapping, as in a query string.
        leaf = CommaOverflowDict({str(idx): item for idx, item in enumerate(leaf)}, max_index=len(leaf) - 1)

    # The leaf, unless it is a list made while the query was read. Only its own `[]` copy counts towards the merge
    # limit, not a copy of that copy.
    counted_leaf: t.Any = None if _made_leaf else leaf

    # Walk the chain from the leaf to the root, building nested containers on the way out.
    i: int
    for i in reversed(range(len(chain))):
        obj: t.Optional[t.Union[t.Dict[str, t.Any], t.List[t.Any], SparseList]]
        root: str = chain[i]

        if root == "[]" and parse_lists_enabled:
            # An inner `a[5]` is already detached (`origin is None`); a promoted alias keeps `c[]` snapshot semantics
            # without materializing holes, while still enforcing `list_limit` on its length.
            if _budget is not None and leaf is counted_leaf and isinstance(leaf, SEQUENCE_TYPES):
                # The list is copied below.
                _budget.spend(leaf)
            if Utils.is_overflow(leaf):
                obj = leaf
            elif isinstance(leaf, SparseList):
                if len(leaf) > options.list_limit:
                    if options.raise_on_limit_exceeded:
                        raise ValueError(_list_limit_exceeded_message(options.list_limit))
                    obj = OverflowDict({str(idx): x for idx, x in leaf.items()}, max_index=len(leaf) - 1)
                elif leaf.origin is not None or leaf.conflict:
                    # Detach a promoted/conflict list with ordinary list semantics, matching dense `list(leaf)`.
                    snapshot: SparseList = copy.copy(leaf)
                    snapshot.conflict = False
                    obj = snapshot
                else:
                    obj = leaf
            elif options.allow_empty_lists and (leaf == "" or (options.strict_null_handling and leaf is None)):
                obj = []
            else:
                obj = list(leaf) if isinstance(leaf, (list, tuple)) else [leaf]
                if len(obj) > options.list_limit:
                    if options.raise_on_limit_exceeded:
                        raise ValueError(_list_limit_exceeded_message(options.list_limit))
                    obj = OverflowDict({str(idx): x for idx, x in enumerate(obj)}, max_index=len(obj) - 1)
        else:
            obj = dict()

            # Map `%2E`/`%2e` to a literal dot *inside bracket segments* when
            # `decode_dot_in_keys` is enabled. Even though `_parse_query_string_values`
            # typically percent-decodes the key (default decoder), a custom
            # `DecodeOptions.decoder` may return the raw token. In that case, `%2E` can
            # still appear here and must be normalized for parity with the Kotlin/C#/Swift/Dart ports.
            # (Top-level dot splitting is performed earlier by the key splitter.)
            clean_root: str = root[1:-1] if root.startswith("[") and root.endswith("]") else root

            if options.decode_dot_in_keys and "%2" in clean_root:
                decoded_root: str = clean_root.replace("%2E", ".").replace("%2e", ".")
            else:
                decoded_root = clean_root

            # Parse canonical numeric segment (0..=2^53-1) before calling int() to avoid digit-limit crashes.
            index: t.Optional[int] = parse_canonical_index(decoded_root)

            if not parse_lists_enabled and decoded_root == "":
                obj = {"0": leaf}
            elif index is not None and root != decoded_root and parse_lists_enabled:
                if index < options.list_limit:
                    # The holes before `index` are not materialized: see `SparseList`.
                    obj = [leaf] if index == 0 else SparseList.single(index, leaf)
                elif options.raise_on_limit_exceeded:
                    raise ValueError(_list_limit_exceeded_message(options.list_limit))
                else:
                    obj = OverflowDict({decoded_root: leaf}, max_index=index)
            else:
                # Preserve the literal decoded key for non-array roots (e.g. "[01]" -> "01"),
                # matching Node `qs` behavior for leading-zero numeric-like segments.
                obj[decoded_root] = leaf

        leaf = obj

    return leaf


def _parse_keys(
    given_key: t.Optional[str],
    val: t.Any,
    options: DecodeOptions,
    values_parsed: bool,
    *,
    parse_lists: t.Optional[bool] = None,
    _sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
    _budget: t.Optional[MergeBudget] = None,
    _made_leaf: bool = False,
) -> t.Any:
    """Split a full key string into segments and dispatch to ``_parse_object``.

    Returns ``None`` for empty keys (mirrors upstream behavior).
    """
    if not given_key:
        return None

    keys: t.List[str] = DecodeUtils.split_key_into_segments(
        original_key=given_key,
        allow_dots=t.cast(bool, options.allow_dots),
        max_depth=options.depth,
        strict_depth=options.strict_depth,
    )

    return _parse_object(
        keys,
        val,
        options,
        values_parsed,
        parse_lists=parse_lists,
        _sparse_by_origin=_sparse_by_origin,
        _budget=_budget,
        _made_leaf=_made_leaf,
    )
