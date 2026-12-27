"""
Utility helpers shared across the `qs_codec` decode/encode internals.

The functions in this module are intentionally small, allocation-aware, and careful about container mutation to match the
behavior (and performance characteristics) of the original JavaScript `qs` library.

Key responsibilities:
- Merging decoded key/value pairs into nested Python containers (`merge`)
- Removing the library's `Undefined` sentinel values (`compact` and helpers)
- Minimal deep-equality for cycle detection guards (`_dicts_are_equal`)
- Small helpers for list/value composition (`combine`, `apply`)
- Primitive checks used by the encoder (`is_non_nullish_primitive`)

Notes:
- `Undefined` marks entries that should be *omitted* from output structures. We remove these in place where possible to minimize allocations.
- Many helpers accept both `list` and `tuple`; tuples are converted to lists on mutation because Python tuples are immutable.
- Several routines use an object-identity `visited` set to avoid infinite recursion when user inputs contain cycles.
"""

import typing as t
from collections import deque
from collections.abc import Mapping as ABCMapping
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum

from ..constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from ..models.decode_options import DecodeOptions
from ..models.overflow_dict import OverflowDict
from ..models.undefined import Undefined
from .js_number import to_js_string

# Keep the original private helper imports available to callers and tests.
from .merge_engine import (  # noqa: I101  # pylint: disable=unused-import
    _ABSENT,
    _CONTAINER_TYPES,
    _filled_positions,
    _Journal,
    _merge,
    _MergeFrame,
    _record_overwrite,
    _restore_list_target,
    _roll_back,
)
from .merge_support import (
    MAX_DENSE_GAP,
    MergeBudget,
    SparseList,
    _copy_overflow_append_value,
    _enforce_list_limit,
    _list_limit_exceeded_message,
    _next_free_index,
    _spread_overflow,
)


def _materialize_sparse(sparse: SparseList, compacted: t.Dict[int, t.List[t.Any]]) -> t.List[t.Any]:
    """Convert ``sparse`` into a plain ``list`` once, updating its backing ``origin`` list in place when present."""
    sparse_id: int = id(sparse)
    existing: t.Optional[t.List[t.Any]] = compacted.get(sparse_id)
    if existing is not None:
        return existing
    values: t.List[t.Any] = sparse.values()
    if sparse.origin is not None:
        sparse.origin[:] = values
        result: t.List[t.Any] = sparse.origin
    else:
        result = values
    compacted[sparse_id] = result
    return result


def _compact_tuple(
    root_tuple: t.Tuple[t.Any, ...],
    compacted: t.Dict[int, t.List[t.Any]],
    tuple_cache: t.Dict[int, t.Tuple[t.Any, ...]],
) -> t.Tuple[t.Any, ...]:
    """Rebuild a tuple iteratively only if it (or a nested tuple) directly holds ``Undefined`` or ``SparseList``."""
    root_id: int = id(root_tuple)
    cached: t.Optional[t.Tuple[t.Any, ...]] = tuple_cache.get(root_id)
    if cached is not None:
        return cached

    needs_walk: bool = False
    for item in root_tuple:
        if isinstance(item, (Undefined, SparseList, tuple)):
            needs_walk = True
            break
    if not needs_walk:
        tuple_cache[root_id] = root_tuple
        return root_tuple

    walk: t.List[t.Tuple[t.Tuple[t.Any, ...], bool]] = [(root_tuple, False)]
    while walk:
        current, expanded = walk.pop()
        cur_id: int = id(current)
        if cur_id in tuple_cache:
            continue
        if expanded:
            kept: t.List[t.Any] = []
            changed: bool = False
            for item in current:
                if isinstance(item, Undefined):
                    changed = True
                    continue
                if isinstance(item, SparseList):
                    kept.append(_materialize_sparse(item, compacted))
                    changed = True
                    continue
                if isinstance(item, tuple):
                    replaced: t.Tuple[t.Any, ...] = tuple_cache[id(item)]
                    if replaced is not item:
                        changed = True
                    kept.append(replaced)
                    continue
                kept.append(item)
            tuple_cache[cur_id] = tuple(kept) if changed else current
            continue
        walk.append((current, True))
        for item in current:
            if isinstance(item, tuple) and id(item) not in tuple_cache:
                walk.append((item, False))

    return tuple_cache[root_id]


class Utils:
    """
    Namespace container for stateless utility routines.

    All methods are `@staticmethod`s to keep call sites simple and to make the functions easy to reuse across modules
    without constructing objects.
    """

    @staticmethod
    def merge(
        target: t.Optional[t.Union[t.Mapping[str, t.Any], t.List[t.Any], t.Tuple[t.Any]]],
        source: t.Optional[t.Union[t.Mapping[str, t.Any], t.List[t.Any], t.Tuple[t.Any], t.Any]],
        options: t.Optional[DecodeOptions] = None,
        *,
        _active_pairs: t.Optional[t.Set[t.Tuple[int, int]]] = None,
        _own: bool = False,
        _sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
        _budget: t.Optional[MergeBudget] = None,
    ) -> t.Union[t.Dict[str, t.Any], t.List[t.Any], t.Tuple[t.Any], t.Any]:
        """
        Merge `source` into `target` in a qs-compatible way.

        This function mirrors how the original JavaScript `qs` library builds nested structures while parsing query strings.
        It accepts mappings, sequences (``list`` / ``tuple``), and scalars on either side and returns a merged value.

        Rules (high level)
        ------------------
        - If `source` is ``None``: return `target` unchanged.
        - If `source` is **not** a mapping:
          * `target` is a sequence → merge sequence positions or append a scalar, retaining sparse holes as needed.
          * `target` is a mapping → convert sequence positions to string keys ("0", "1", …) and deep-merge them.
          * otherwise → combine the values, retaining sequence holes until final compaction.
        - If `source` **is** a mapping:
          * `target` is not a mapping → if `target` is a sequence, coerce it to an index-keyed dict and merge;
            otherwise, concatenate as a list ``[target, source]`` while skipping :class:`Undefined`.
          * `target` is a mapping → deep-merge keys; where keys collide, merge values recursively.

        List handling
        -------------
        :class:`Undefined` entries model sparse-array holes. They may remain in intermediate lists so indices and
        ``list_limit`` checks match JavaScript array-length semantics. When ``options.parse_lists`` is ``False``, sparse
        lists are promoted to dicts with string indices. Public decoding calls :meth:`compact` before returning, which
        removes any retained placeholders; direct callers of :meth:`merge` may observe them in intermediate list results.

        Parameters
        ----------
        target : mapping | list | tuple | Any | None
            Existing value to merge into.
        source : mapping | list | tuple | Any | None
            Incoming value.
        options : DecodeOptions | None
            Options that affect list promotion/handling.

        Returns
        -------
        mapping | list | tuple | Any
            The merged structure. May be the original `target` object when
            `source` is ``None``.
        """
        return _merge(
            target,
            source,
            options,
            max_dense_gap=MAX_DENSE_GAP,
            is_overflow=Utils.is_overflow,
            _active_pairs=_active_pairs,
            _own=_own,
            _sparse_by_origin=_sparse_by_origin,
            _budget=_budget,
        )

    @staticmethod
    def compact(
        root: t.Dict[str, t.Any],
        *,
        _sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
    ) -> t.Dict[str, t.Any]:
        """
        Remove all `Undefined` sentinels and materialize internal `SparseList` holders in place.

        Traversal is iterative (explicit stack) to avoid deep recursion, descends through tuples so
        mutable containers reachable only via tuples are compacted too, and uses a per-object `visited`
        set to prevent infinite loops on cyclic inputs.

        Args:
            root: Dictionary to clean. It is mutated and also returned.

        Returns:
            The same `root` object for chaining.
        """
        compacted_sparse: t.Dict[int, t.List[t.Any]] = {}
        tuple_cache: t.Dict[int, t.Tuple[t.Any, ...]] = {}
        if _sparse_by_origin:
            for sparse in _sparse_by_origin.values():
                _materialize_sparse(sparse, compacted_sparse)

        # Depth-first traversal without recursion.
        stack: t.Deque[t.Union[t.Dict[t.Any, t.Any], t.List[t.Any], t.Tuple[t.Any, ...]]] = deque([root])
        # Track object identities to avoid revisiting in cycles.
        visited: t.Set[int] = {id(root)}

        while stack:
            node: t.Union[t.Dict[t.Any, t.Any], t.List[t.Any], t.Tuple[t.Any, ...]] = stack.pop()
            if isinstance(node, dict):
                # Copy keys so we can delete from the dict during iteration.
                for k in list(node.keys()):
                    v: t.Any = node[k]
                    if type(v) is str:  # pylint: disable=unidiomatic-typecheck  # nothing below applies to text
                        continue
                    # Library sentinel: drop this key entirely.
                    if isinstance(v, Undefined):
                        del node[k]
                        continue
                    if isinstance(v, SparseList):
                        v = node[k] = _materialize_sparse(v, compacted_sparse)
                    elif isinstance(v, tuple):
                        v = node[k] = _compact_tuple(v, compacted_sparse, tuple_cache)
                    if isinstance(v, (dict, list, tuple)) and id(v) not in visited:
                        # Mark before descending to avoid re-pushing the same object through a cycle.
                        visited.add(id(v))
                        stack.append(v)
            elif isinstance(node, list):
                # Rebuild in one pass: deleting hole by hole is quadratic.
                kept: t.List[t.Any] = []
                changed: bool = False
                for v in node:
                    if type(v) is str:  # pylint: disable=unidiomatic-typecheck
                        kept.append(v)
                        continue
                    if isinstance(v, Undefined):
                        changed = True
                        continue
                    if isinstance(v, SparseList):
                        v = _materialize_sparse(v, compacted_sparse)
                        changed = True
                    elif isinstance(v, tuple):
                        new_tuple: t.Tuple[t.Any, ...] = _compact_tuple(v, compacted_sparse, tuple_cache)
                        if new_tuple is not v:
                            v = new_tuple
                            changed = True
                    if isinstance(v, (dict, list, tuple)) and id(v) not in visited:
                        visited.add(id(v))
                        stack.append(v)
                    kept.append(v)
                if changed:
                    node[:] = kept
            elif isinstance(node, tuple):
                for v in node:
                    if isinstance(v, (dict, list, tuple)) and id(v) not in visited:
                        visited.add(id(v))
                        stack.append(v)
        return root

    @staticmethod
    def _remove_undefined_from_list(value: t.List[t.Any]) -> None:
        """
        Recursively remove `Undefined` from a list in place.

        Tuples encountered inside the list are converted to lists so they can be pruned or further traversed.
        """
        i: int = len(value) - 1
        while i >= 0:
            item: t.Any = value[i]
            if isinstance(item, Undefined):
                value.pop(i)
            elif isinstance(item, dict):
                Utils._remove_undefined_from_map(item)
            elif isinstance(item, list):
                Utils._remove_undefined_from_list(item)
            elif isinstance(item, tuple):
                value[i] = list(item)
                Utils._remove_undefined_from_list(value[i])
            i -= 1

    @staticmethod
    def _remove_undefined_from_map(obj: t.Dict[t.Any, t.Any]) -> None:
        """
        Recursively remove `Undefined` from a mapping in place.

        Any tuple values are converted to lists to allow in-place pruning. Uses a lightweight cycle guard via
        `_dicts_are_equal` to avoid descending into the same mapping from itself.
        """
        # Snapshot keys so we can delete while iterating.
        keys: t.List[t.Any] = list(obj)
        for key in keys:
            val: t.Any = obj[key]
            if isinstance(val, Undefined):
                obj.pop(key)
            elif isinstance(val, dict) and not Utils._dicts_are_equal(val, obj):
                Utils._remove_undefined_from_map(val)
            elif isinstance(val, list):
                Utils._remove_undefined_from_list(val)
            elif isinstance(val, tuple):
                obj[key] = list(val)
                Utils._remove_undefined_from_list(obj[key])

    @staticmethod
    def _dicts_are_equal(
        d1: t.Mapping[t.Any, t.Any],
        d2: t.Mapping[t.Any, t.Any],
        path: t.Optional[t.Set[t.Any]] = None,
    ) -> bool:
        """
        Minimal deep equality helper with cycle guarding.

        This is not a general deep-equality routine; it exists to prevent infinite recursion when structures point at
        themselves. If both inputs are dicts, we compare keys and recurse into values; otherwise we fall back to `==`.

        Args:
            d1, d2: Structures to compare.
            path: Internal identity set used to detect cycles.

        Returns:
            True if considered equal, or if a cycle is detected on either side.
        """
        # Lazily create the identity set used for cycle detection.
        if path is None:
            path = set()

        # If we've seen either mapping at this level, treat as equal to break cycles.
        if id(d1) in path or id(d2) in path:
            return True

        path.add(id(d1))
        path.add(id(d2))

        if isinstance(d1, dict) and isinstance(d2, dict):
            if len(d1) != len(d2):
                return False
            for k, v in d1.items():
                if k not in d2:
                    return False
                if not Utils._dicts_are_equal(v, d2[k], path):
                    return False
            return True
        return d1 == d2

    @staticmethod
    def is_overflow(obj: t.Any) -> bool:
        """Check if an object is an OverflowDict."""
        return isinstance(obj, OverflowDict)

    @staticmethod
    def combine(
        a: t.Union[t.List[t.Any], t.Tuple[t.Any], t.Any],
        b: t.Union[t.List[t.Any], t.Tuple[t.Any], t.Any],
        options: t.Optional[DecodeOptions] = None,
        *,
        _copy_appended_values: bool = True,
        _own: bool = False,
    ) -> t.Union[t.List[t.Any], t.Dict[str, t.Any]]:
        """
        Concatenate two values, treating non-sequences as singletons.

        Normal list/tuple inputs are flattened into the combined result. When
        ``a`` is already an :class:`OverflowDict`, top-level list/tuple elements
        from ``b`` are appended at successive numeric keys; a nested list remains
        one group, and an incoming overflow mapping has its numeric positions
        shifted by the offset (preserving gaps) with named entries carried over.

        If `list_limit` is exceeded, converts the list to an `OverflowDict`
        (a dict with numeric keys) to prevent memory exhaustion.
        When `options` is provided, its ``list_limit`` controls when a list is
        converted into an :class:`OverflowDict` (a dict with numeric keys) to
        prevent unbounded growth. If ``options`` is ``None``, the default
        ``list_limit`` from :class:`DecodeOptions` is used.
        A negative ``list_limit`` is treated as "overflow immediately": any
        non-empty combined result will be converted to :class:`OverflowDict`.
        When :attr:`DecodeOptions.raise_on_limit_exceeded` is ``True``, an
        over-limit result raises ``ValueError`` instead of being converted.
        For an existing overflow mapping, each new index is checked against
        the current limit before appending.

        ``_copy_appended_values`` shallow-copies each container appended to an overflow mapping. The decoder passes
        ``False``: its containers are already detached from the caller, and a container several keys hold stays one.

        ``_own`` is for the query-string tokenizer: it says ``a`` is the container an earlier call returned for this
        key and nothing else references it, so it is extended in place instead of copied (copying every time makes
        folding ``n`` duplicates of one key quadratic).
        """
        if Utils.is_overflow(a):
            # Copy on write; append top-level values after the highest tracked overflow index, skipping occupied slots.
            orig_a: OverflowDict = t.cast(OverflowDict, a)
            if _own:
                a_copy: OverflowDict = orig_a
            else:
                a_copy = orig_a.__class__(
                    {k: v for k, v in orig_a.items() if not isinstance(v, Undefined)},
                    max_index=orig_a.max_index,
                    named=orig_a.named,
                )
                a_copy.merge_generated_from(orig_a)

            if Utils.is_overflow(b):
                _spread_overflow(
                    a_copy,
                    a_copy.max_index + 1,
                    t.cast(OverflowDict, b),
                    options,
                    copy_values=_copy_appended_values,
                )
                return a_copy

            for value in b if isinstance(b, (list, tuple)) else (b,):
                if not isinstance(value, Undefined):
                    next_idx, next_str = _next_free_index(a_copy, a_copy.max_index)
                    if options is not None and options.raise_on_limit_exceeded and next_idx >= options.list_limit:
                        raise ValueError(_list_limit_exceeded_message(options.list_limit))
                    stored_value = _copy_overflow_append_value(value) if _copy_appended_values else value
                    dict.__setitem__(a_copy, next_str, stored_value)
                    a_copy.max_index = next_idx
                    if next_idx > MAX_SAFE_ARRAY_INDEX:
                        a_copy.mark_generated(next_idx)
            return a_copy

        if _own and isinstance(a, list) and not Utils.is_overflow(b):
            own_values: t.List[t.Any] = (
                [x for x in b if not isinstance(x, Undefined)]
                if isinstance(b, (list, tuple))
                else ([] if isinstance(b, Undefined) else [b])
            )
            own_limit: int = options.list_limit if options is not None else DecodeOptions().list_limit
            if len(a) + len(own_values) <= own_limit:
                a.extend(own_values)
                return a

        # Normal combination: flatten lists/tuples
        # Flatten a
        if isinstance(a, (list, tuple)):
            list_a: t.List[t.Any] = [x for x in a if not isinstance(x, Undefined)]
        else:
            list_a = [a] if not isinstance(a, Undefined) else []

        if Utils.is_overflow(b):
            # An overflow mapping on the right is spread after the values on the left, in one flat overflow mapping.
            head: OverflowDict = OverflowDict(
                {str(i): item for i, item in enumerate(list_a)},
                max_index=len(list_a) - 1,
            )
            _spread_overflow(head, len(list_a), t.cast(OverflowDict, b), options, copy_values=_copy_appended_values)
            return head

        # Flatten b
        if isinstance(b, (list, tuple)):
            list_b: t.List[t.Any] = [x for x in b if not isinstance(x, Undefined)]
        else:
            list_b = [b] if not isinstance(b, Undefined) else []

        res: t.List[t.Any] = [*list_a, *list_b]

        return _enforce_list_limit(res, options if options is not None else DecodeOptions())

    @staticmethod
    def apply(
        val: t.Union[t.List[t.Any], t.Tuple[t.Any], t.Any],
        fn: t.Callable[[t.Any], t.Any],
    ) -> t.Union[t.List[t.Any], t.Any]:
        """
        Map a callable over a value or sequence.

        If `val` is a list/tuple, returns a list of mapped results; otherwise returns
        the single mapped value.
        """
        return [fn(item) for item in val] if isinstance(val, (list, tuple)) else fn(val)

    @staticmethod
    def is_non_nullish_primitive(val: t.Any, skip_nulls: bool = False) -> bool:
        """
        Return True if `val` is considered a primitive for encoding purposes.

        Rules:
        - `None` and `Undefined` are not primitives.
        - Strings are primitives; if `skip_nulls` is True, the empty string is not.
        - Numbers, booleans, `Enum`, `datetime`, and `timedelta` are primitives.
        - Any non-container object is treated as primitive.

        This mirrors the behavior expected by the original `qs` encoder.
        """
        if val is None:
            return False

        if isinstance(val, Undefined):
            return False

        if isinstance(val, str):
            return val != "" if skip_nulls else True

        if isinstance(val, (int, float, Decimal, bool, Enum, datetime, timedelta)):
            return True

        if isinstance(val, (list, tuple, dict)):
            return False

        if isinstance(val, ABCMapping):
            return False

        # Opaque custom types are treated as primitives; keep the explicit fallback
        # check for compatibility with tests that monkeypatch `isinstance`.
        return isinstance(val, object)

    @staticmethod
    def normalize_comma_elem(e: t.Any) -> str:
        """Normalize a value for inclusion in a comma-joined list."""
        if e is None:
            return ""
        if isinstance(e, bool):
            return "true" if e else "false"
        return to_js_string(e)
