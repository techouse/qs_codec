"""Iterative merge frames and rollback journal for decoded query values."""

import copy
import typing as t
from collections.abc import Mapping as ABCMapping
from dataclasses import dataclass, field

from ..models.decode_options import DecodeOptions
from ..models.overflow_dict import ConflictDict, OverflowDict, parse_canonical_index
from ..models.undefined import UNDEFINED, Undefined
from .merge_support import (  # noqa: I101  # isort puts constants before classes
    SEQUENCE_TYPES,
    MergeBudget,
    SparseList,
    _append_overflow_value,
    _enforce_list_target_limit,
    _has_explicit_overflow_collision,
    _has_holes,
    _is_conflict_list,
    _is_unnamed_overflow,
    _max_canonical_index,
    _merge_into_scalar_target,
    _merge_sparse_without_lists,
    _merge_value_source,
    _occupied,
    _overflow_source_items,
    _pop_merge_frame,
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


def _merge(
    target: t.Optional[t.Union[t.Mapping[str, t.Any], t.List[t.Any], t.Tuple[t.Any]]],
    source: t.Optional[t.Union[t.Mapping[str, t.Any], t.List[t.Any], t.Tuple[t.Any], t.Any]],
    options: t.Optional[DecodeOptions] = None,
    *,
    max_dense_gap: int,
    is_overflow: t.Callable[[t.Any], bool],
    _active_pairs: t.Optional[t.Set[t.Tuple[int, int]]] = None,
    _own: bool = False,
    _sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
    _budget: t.Optional[MergeBudget] = None,
) -> t.Union[t.Dict[str, t.Any], t.List[t.Any], t.Tuple[t.Any], t.Any]:
    """Merge iteratively and roll back in-place list edits on failure."""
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
                    # Padding a list up to a far index (or repeatedly striding past max_dense_gap)
                    # would cost the index rather than the entries.
                    target_len: int = len(frame.target)
                    source_len: int = len(frame.source)
                    if source_len > target_len + max_dense_gap or (
                        source_len > target_len + 1 and target_len >= max_dense_gap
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
                source_is_overflow: bool = is_overflow(current_source)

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
                        if _budget is not None and (not frame.options.parse_lists or isinstance(current_target, tuple)):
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
                    if not (_own and isinstance(current_target, dict)) and not is_overflow(current_target):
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
                if source_is_overflow and not is_overflow(current_target):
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
                overflow_merge_target: t.Optional[OverflowDict] = t.cast(t.Optional[OverflowDict], frame.merge_target)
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
                    stack.append(_MergeFrame(target=merge_target[existing_key], source=value, options=frame.options))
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
