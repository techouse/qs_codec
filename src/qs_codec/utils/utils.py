# pylint: disable=too-many-lines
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

import copy
import typing as t
from collections import deque
from collections.abc import Mapping as ABCMapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum

from ..constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from ..models.decode_options import DecodeOptions
from ..models.overflow_dict import (
    ConflictDict,
    OverflowDict,
    parse_canonical_index,
)
from ..models.undefined import UNDEFINED, Undefined
from .js_number import to_js_string
from .merge_support import (  # noqa: I101  # isort puts constants before classes, flake8 ignores case
    MAX_DENSE_GAP,
    SEQUENCE_TYPES,
    MergeBudget,
    SparseList,
    _append_overflow_value,
    _copy_overflow_append_value,
    _enforce_list_limit,
    _enforce_list_target_limit,
    _has_explicit_overflow_collision,
    _has_holes,
    _is_conflict_list,
    _is_unnamed_overflow,
    _list_limit_exceeded_message,
    _max_canonical_index,
    _merge_into_scalar_target,
    _merge_sparse_without_lists,
    _merge_value_source,
    _next_free_index,
    _occupied,
    _overflow_source_items,
    _pop_merge_frame,
    _spread_overflow,
)

_ABSENT: t.Any = object()
# the values a merge descends into
_CONTAINER_TYPES: t.Any = (ABCMapping, *SEQUENCE_TYPES)


# `(list, None, length)` for a list that grew from `length`, or `(list, position, previous)` for an overwritten position
_Journal = t.List[t.Tuple[t.Any, t.Optional[int], t.Any]]


def _roll_back(journal: _Journal) -> None:
    """Undo the recorded in-place changes to lists and sparse lists, newest first."""
    for values, position, previous in reversed(journal):
        if position is None:
            if isinstance(values, SparseList):
                for key in [key for key in values.entries if key >= previous]:
                    del values.entries[key]
                values.length = previous
            else:
                del values[previous:]
        elif isinstance(values, SparseList):
            if isinstance(previous, Undefined):
                values.entries.pop(position, None)
            else:
                values.entries[position] = previous
        elif position < len(values):
            values[position] = previous


def _restore_list_target(frame: "_MergeFrame") -> None:
    """Undo the in-place growth of one frame's list or sparse-list merge target."""
    merged: t.Any = frame.list_merged
    journal: _Journal = [(merged, None, frame.list_original_length)]
    journal.extend((merged, position, previous) for position, previous in frame.list_undo)
    _roll_back(journal)
    frame.list_undo.clear()


def _record_overwrite(frame: "_MergeFrame", journal: _Journal, position: int, previous: t.Any) -> None:
    """Note an overwritten position, both for this frame and for a failure of the whole merge."""
    frame.list_undo.append((position, previous))
    journal.append((frame.list_merged, position, previous))


def _filled_positions(values: t.Any) -> t.Sequence[int]:
    """Return the positions of ``values`` that hold something, skipping ``Undefined`` holes.

    Identity comparison avoids invoking user ``__eq__`` methods that might compare equal to ``UNDEFINED``.
    """
    if isinstance(values, SparseList):
        return sorted(values.entries)
    return [i for i, item in enumerate(values) if item is not UNDEFINED]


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


@dataclass
class _MergeFrame:
    target: t.Any
    source: t.Any
    options: DecodeOptions
    phase: str = "start"
    merge_target: t.Optional[t.MutableMapping[t.Any, t.Any]] = None
    pending_updates: t.Dict[t.Any, t.Any] = field(default_factory=dict)
    explicit_overflow_collisions: t.Optional[t.Set[t.Any]] = None
    source_items: t.List[t.Tuple[t.Any, t.Any]] = field(default_factory=list)
    entry_index: int = 0
    pending_key: t.Any = None
    # the source list, or its filled positions alone as ``{index: value}``
    list_source: t.Union[t.Sequence[t.Any], t.Mapping[int, t.Any], SparseList] = ()
    list_positions: t.Sequence[int] = ()
    list_index: int = 0
    list_original_length: int = 0
    list_undo: t.List[t.Tuple[int, t.Any]] = field(default_factory=list)
    list_merged: t.Any = field(default_factory=list)
    active_pair: t.Optional[t.Tuple[int, int]] = None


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
        opts: DecodeOptions = options if options is not None else DecodeOptions()
        active_pairs: t.Set[t.Tuple[int, int]] = _active_pairs if _active_pairs is not None else set()
        sparse_by_origin: t.Dict[int, SparseList] = _sparse_by_origin if _sparse_by_origin is not None else {}
        last_result: t.Any = None

        root_frame: _MergeFrame = _MergeFrame(target=target, source=source, options=opts)
        stack: t.List[_MergeFrame] = [root_frame]
        # Every list this merge has changed in place. A failure puts all of them back: a child list whose merge has
        # already finished as much as one that is still open.
        journal: _Journal = []

        try:
            while stack:
                frame: _MergeFrame = stack[-1]

                if frame.phase == "start":
                    # `Undefined` is the absence of a source, and so is a top-level `None` (JavaScript `undefined`).
                    # Below the top level `None` is a null value, like `""`, `0` and `False`: a value to merge.
                    if isinstance(frame.source, Undefined) or (frame.source is None and frame is root_frame):
                        _pop_merge_frame(stack, active_pairs)
                        last_result = frame.target
                        continue

                    if isinstance(frame.target, list) and sparse_by_origin:
                        promoted_existing: t.Optional[SparseList] = sparse_by_origin.get(id(frame.target))
                        if promoted_existing is not None:
                            frame.target = promoted_existing

                    if isinstance(frame.source, list) and sparse_by_origin:
                        promoted_source: t.Optional[SparseList] = sparse_by_origin.get(id(frame.source))
                        if promoted_source is not None:
                            frame.source = promoted_source

                    if isinstance(frame.source, SparseList) and isinstance(frame.target, (list, tuple)):
                        # Padding a list up to a far index (or repeatedly striding past MAX_DENSE_GAP)
                        # would cost the index rather than the entries.
                        target_len: int = len(frame.target)
                        source_len: int = len(frame.source)
                        if source_len > target_len + MAX_DENSE_GAP or (
                            source_len > target_len + 1 and target_len >= MAX_DENSE_GAP
                        ):
                            if _budget is not None:
                                _budget.spend(frame.target)
                            promoted: SparseList = SparseList.from_values(frame.target)
                            if promoted.origin is not None:
                                sparse_by_origin[id(promoted.origin)] = promoted
                            frame.target = promoted

                    current_target: t.Any = frame.target
                    current_source: t.Any = frame.source

                    # Track the active path so cyclic pairs terminate and shared siblings still merge.
                    if (
                        frame.active_pair is None
                        and isinstance(current_target, _CONTAINER_TYPES)
                        and isinstance(current_source, _CONTAINER_TYPES)
                    ):
                        target_identity: int = (
                            id(current_target.origin)
                            if isinstance(current_target, SparseList) and current_target.origin is not None
                            else id(current_target)
                        )
                        source_identity: int = (
                            id(current_source.origin)
                            if isinstance(current_source, SparseList) and current_source.origin is not None
                            else id(current_source)
                        )
                        pair: t.Tuple[int, int] = (target_identity, source_identity)
                        if pair in active_pairs:
                            stack.pop()
                            last_result = current_target
                            continue
                        active_pairs.add(pair)
                        frame.active_pair = pair
                        if _budget is not None:
                            _budget.spend(current_source)

                    # Every branch below writes into an overflow target, so a direct caller's is copied first. This comes
                    # after the pair above, which has to identify the caller's object for a cycle to terminate.
                    if not _own and isinstance(current_target, OverflowDict):
                        current_target = frame.target = current_target.copy()

                    source_is_sequence: bool = isinstance(current_source, SEQUENCE_TYPES)
                    source_is_overflow: bool = Utils.is_overflow(current_source)

                    if not source_is_sequence and not isinstance(current_source, ABCMapping):
                        # A value (scalar, null or opaque object) merged into a container or another value.
                        if isinstance(current_target, (list, SparseList)):
                            journal.append((current_target, None, len(current_target)))
                        last_result = _merge_value_source(
                            current_target,
                            current_source,
                            frame.options,
                            own=_own,
                            sparse_by_origin=sparse_by_origin,
                        )
                        if (
                            _budget is not None
                            and isinstance(current_target, SEQUENCE_TYPES)
                            and (
                                last_result is not current_target
                                or not frame.options.parse_lists
                                # A list longer than the limit is scanned for holes.
                                or (isinstance(current_target, list) and len(current_target) > frame.options.list_limit)
                            )
                        ):
                            _budget.spend(current_target)
                        _pop_merge_frame(stack, active_pairs)
                        continue

                    if not isinstance(current_target, _CONTAINER_TYPES):
                        # The target is a value: the two become a list, or an overflow mapping past the limit.
                        if _budget is not None and (source_is_sequence or source_is_overflow):
                            _budget.spend(current_source)
                        last_result = _merge_into_scalar_target(current_target, current_source, frame.options)
                        _pop_merge_frame(stack, active_pairs)
                        continue

                    target_is_sequence: bool = isinstance(current_target, SEQUENCE_TYPES)

                    # An overflow mapping stands for a list past the limit, so a list (or another overflow mapping)
                    # merges into it the way a list merges into a list: see ``ov_iter``.
                    overflow_target: t.Optional[OverflowDict] = None
                    if source_is_sequence:
                        if _is_unnamed_overflow(current_target):
                            overflow_target = t.cast(OverflowDict, current_target)
                    elif source_is_overflow and not (
                        isinstance(current_target, ConflictDict) or _is_conflict_list(current_target)
                    ):
                        if target_is_sequence:
                            if _budget is not None:
                                _budget.spend(current_target)
                            overflow_target = OverflowDict(
                                {str(i): item for i, item in _occupied(current_target)},
                                max_index=len(current_target) - 1,
                            )
                        elif _is_unnamed_overflow(current_target):
                            overflow_target = t.cast(OverflowDict, current_target)
                    if overflow_target is not None:
                        frame.merge_target = overflow_target
                        frame.source_items = _overflow_source_items(current_source)
                        frame.entry_index = 0
                        frame.phase = "ov_iter"
                        continue

                    if source_is_sequence:
                        if target_is_sequence:
                            # With `parse_lists` off the whole target is scanned for holes, and a tuple is copied.
                            if _budget is not None and (
                                not frame.options.parse_lists or isinstance(current_target, tuple)
                            ):
                                _budget.spend(current_target)
                            # If the target sequence contains `Undefined`, we may need to promote it
                            # to a dict keyed by indices for stable writes.
                            if not frame.options.parse_lists and _has_holes(current_target):
                                last_result = _merge_sparse_without_lists(
                                    t.cast(t.Union[t.List[t.Any], t.Tuple[t.Any, ...], SparseList], current_target),
                                    current_source,
                                    frame.options,
                                )
                                _pop_merge_frame(stack, active_pairs)
                                continue

                            # Only the positions that hold something are visited: a source such as ``a[5000]`` is
                            # ``[Undefined] * 5000 + [value]`` and must not cost a step per hole. Snapshot a self-merge
                            # so in-place writes to ``frame.list_merged`` do not disturb source reads.
                            frame.list_source = (
                                copy.copy(current_source) if current_source is current_target else current_source
                            )
                            frame.list_positions = _filled_positions(frame.list_source)
                            frame.list_index = 0
                            # The target list grows in place, so keep what is needed to put it back if the merge
                            # raises or turns out to overflow.
                            frame.list_merged = (
                                list(current_target) if isinstance(current_target, tuple) else current_target
                            )
                            frame.list_original_length = len(frame.list_merged)
                            journal.append((frame.list_merged, None, frame.list_original_length))
                            frame.phase = "list_iter"
                            continue

                        # A mapping target takes the list's positions as string keys.
                        # Reuse owned dicts in place (matching dict+dict merges and Node `qs`),
                        # and copy unowned direct-`Utils.merge` mappings so caller inputs stay untouched
                        # (an unowned overflow mapping was copied above).
                        if not (_own and isinstance(current_target, dict)) and not Utils.is_overflow(current_target):
                            if isinstance(current_target, ConflictDict):
                                frame.target = current_target.copy()
                            else:
                                frame.target = dict(t.cast(t.Mapping[t.Any, t.Any], current_target))
                        frame.source = {str(i): item for i, item in _occupied(current_source)}
                        continue

                    # The source is a mapping from here on.
                    if target_is_sequence:
                        if _budget is not None:
                            _budget.spend(current_target)
                        target_values = {str(i): item for i, item in _occupied(current_target)}
                        if source_is_overflow:
                            source_overflow = t.cast(OverflowDict, current_source)
                            seeded_max = _max_canonical_index(target_values, source_overflow.max_index)
                            frame.target = OverflowDict(target_values, max_index=seeded_max, named=True)
                        elif _is_conflict_list(current_target):
                            frame.target = ConflictDict(target_values, max_index=len(current_target) - 1)
                        else:
                            frame.target = target_values
                        continue

                    # Prepare a mutable target we can merge into; promote plain mappings when merging an overflow source.
                    if source_is_overflow and not Utils.is_overflow(current_target):
                        if _budget is not None:
                            _budget.spend(current_target)
                        source_overflow = t.cast(OverflowDict, current_source)
                        seeded_max = _max_canonical_index(
                            t.cast(t.Mapping[t.Any, t.Any], current_target), source_overflow.max_index
                        )
                        frame.merge_target = OverflowDict(current_target, max_index=seeded_max)
                    else:
                        frame.merge_target = (
                            current_target
                            if isinstance(current_target, dict)
                            else dict(t.cast(t.Mapping[t.Any, t.Any], current_target))
                        )
                    frame.pending_updates = {}
                    frame.source_items = list(current_source.items())
                    frame.entry_index = 0
                    frame.pending_key = None
                    frame.phase = "map_iter"
                    continue

                if frame.phase == "ov_iter":
                    overflow_merge_target: t.Optional[OverflowDict] = t.cast(
                        t.Optional[OverflowDict], frame.merge_target
                    )
                    if overflow_merge_target is None:  # pragma: no cover - internal invariant
                        raise RuntimeError("merge target is not initialized")  # noqa: TRY003

                    if frame.entry_index >= len(frame.source_items):
                        _pop_merge_frame(stack, active_pairs)
                        last_result = overflow_merge_target
                        continue

                    ov_key, ov_value = frame.source_items[frame.entry_index]
                    frame.entry_index += 1
                    ov_existing = overflow_merge_target.get(ov_key, _ABSENT)
                    if ov_existing is not _ABSENT and not isinstance(ov_existing, Undefined):
                        if isinstance(ov_existing, _CONTAINER_TYPES) and isinstance(ov_value, _CONTAINER_TYPES):
                            frame.pending_key = ov_key
                            frame.phase = "ov_wait_child"
                            stack.append(_MergeFrame(target=ov_existing, source=ov_value, options=frame.options))
                            continue
                        # Any other value at a taken index goes after the highest one.
                        _append_overflow_value(
                            overflow_merge_target,
                            ov_value,
                            frame.options,
                            sparse_by_origin=sparse_by_origin,
                            copy_value=not _own,
                        )
                        continue

                    dict.__setitem__(overflow_merge_target, ov_key, ov_value)
                    overflow_merge_target.mark_explicit(ov_key)
                    if isinstance(frame.source, OverflowDict):
                        ov_index: t.Optional[int] = frame.source.overflow_index_for_key(ov_key)
                        if ov_index is not None and frame.source.generated_index_for_key(ov_key) is not None:
                            overflow_merge_target.mark_generated(ov_index)
                    else:
                        ov_index = parse_canonical_index(ov_key)
                    if ov_index is None:
                        overflow_merge_target.named = True
                    elif ov_index > overflow_merge_target.max_index:
                        overflow_merge_target.max_index = ov_index
                    continue

                if frame.phase == "ov_wait_child":
                    wait_target = t.cast(OverflowDict, frame.merge_target)
                    dict.__setitem__(wait_target, frame.pending_key, last_result)
                    frame.pending_key = None
                    frame.phase = "ov_iter"
                    continue

                if frame.phase == "map_iter":
                    merge_target: t.Optional[t.MutableMapping[t.Any, t.Any]] = frame.merge_target
                    if merge_target is None:  # pragma: no cover - internal invariant
                        raise RuntimeError("merge target is not initialized")  # noqa: TRY003

                    if frame.entry_index >= len(frame.source_items):
                        if frame.pending_updates:
                            merge_target.update(frame.pending_updates)
                        if isinstance(merge_target, OverflowDict):
                            if frame.source_items:
                                # An overflow mapping merged key by key is an object past the limit now.
                                merge_target.named = True
                            if isinstance(frame.source, OverflowDict):
                                if frame.source.max_index > merge_target.max_index:
                                    merge_target.max_index = frame.source.max_index
                                merge_target.merge_generated_from(frame.source)
                            # An explicit key remains fixed after both sides' metadata have been merged.
                            if frame.explicit_overflow_collisions is not None:
                                for collision in frame.explicit_overflow_collisions:
                                    merge_target.mark_explicit(collision)
                        _pop_merge_frame(stack, active_pairs)
                        last_result = merge_target
                        continue

                    key, value = frame.source_items[frame.entry_index]
                    frame.entry_index += 1
                    # `merge_target` is only written once every source key has been visited, so this sees the keys
                    # it had when the merge began.
                    existing_key = key if key in merge_target else str(key)

                    if existing_key in merge_target:
                        if isinstance(merge_target, OverflowDict) and _has_explicit_overflow_collision(
                            merge_target, frame.source, existing_key, key, value
                        ):
                            if frame.explicit_overflow_collisions is None:
                                frame.explicit_overflow_collisions = set()
                            frame.explicit_overflow_collisions.add(existing_key)
                        frame.pending_key = existing_key
                        frame.phase = "map_wait_child"
                        stack.append(
                            _MergeFrame(target=merge_target[existing_key], source=value, options=frame.options)
                        )
                        continue

                    frame.pending_updates[key] = value
                    continue

                if frame.phase == "map_wait_child":
                    merge_target = frame.merge_target
                    if merge_target is None:  # pragma: no cover - internal invariant
                        raise RuntimeError("merge target is not initialized")  # noqa: TRY003
                    frame.pending_updates[frame.pending_key] = last_result
                    frame.pending_key = None
                    frame.phase = "map_iter"
                    continue

                if frame.phase == "list_iter":
                    merged_list: t.List[t.Any] = frame.list_merged
                    if frame.list_index >= len(frame.list_positions):
                        enforced = _enforce_list_target_limit(merged_list, frame.options)
                        # A list longer than the limit is scanned for holes, and copied if it is past the limit.
                        # A sparse list knows how many it has, so it is only read when it is copied.
                        if _budget is not None and (
                            enforced is not merged_list
                            or (isinstance(merged_list, list) and len(merged_list) > frame.options.list_limit)
                        ):
                            _budget.spend(merged_list)
                        if enforced is not merged_list:
                            _restore_list_target(frame)
                        _pop_merge_frame(stack, active_pairs)
                        last_result = enforced
                        continue

                    idx = frame.list_positions[frame.list_index]
                    frame.list_index += 1
                    source_value = frame.list_source[idx]

                    target_value = merged_list[idx] if idx < len(merged_list) else UNDEFINED
                    if not isinstance(target_value, Undefined):
                        if isinstance(target_value, _CONTAINER_TYPES) and isinstance(source_value, _CONTAINER_TYPES):
                            frame.phase = "list_wait_child"
                            stack.append(_MergeFrame(target=target_value, source=source_value, options=frame.options))
                        else:
                            merged_list.append(source_value)
                        continue

                    if isinstance(merged_list, SparseList):
                        if idx < frame.list_original_length:
                            _record_overwrite(frame, journal, idx, UNDEFINED)
                        merged_list[idx] = source_value
                        continue
                    if idx >= len(merged_list):
                        merged_list.extend([UNDEFINED] * (idx + 1 - len(merged_list)))
                    else:
                        _record_overwrite(frame, journal, idx, UNDEFINED)
                    merged_list[idx] = source_value
                    continue

                # frame.phase == "list_wait_child"
                if isinstance(frame.list_merged, list) and sparse_by_origin:
                    promoted_parent: t.Optional[SparseList] = sparse_by_origin.get(id(frame.list_merged))
                    if promoted_parent is not None:
                        frame.list_merged = promoted_parent
                        journal.append((promoted_parent, None, frame.list_original_length))
                wait_idx: int = frame.list_positions[frame.list_index - 1]
                if wait_idx < frame.list_original_length:
                    _record_overwrite(frame, journal, wait_idx, frame.list_merged[wait_idx])
                frame.list_merged[wait_idx] = last_result
                frame.phase = "list_iter"
        except BaseException:
            # A merge that fails leaves the lists it was growing as it found them.
            _roll_back(journal)
            raise
        finally:
            if _active_pairs is not None:
                active_pairs.clear()

        return last_result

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
