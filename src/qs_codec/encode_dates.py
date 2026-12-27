"""Prepare nested dates in COMMA lists, reusing unchanged subgraphs within one walk."""

from __future__ import annotations

import typing as t
from datetime import datetime

# A list is remembered once its walk counted this many items, itself included; 128 spares small lists an entry each.
_MIN_CACHE_SUBTREE_WORK: int = 128


class _CommaDatePrepState:
    """Per-walk identity cache of clean trusted `list`/`tuple` subgraphs during COMMA preparation."""

    __slots__ = ("clean", "cache_disabled")

    def __init__(self) -> None:
        # Maps id(container) -> container so cached objects stay strongly referenced for the
        # lifetime of this preparation walk and their id() cannot be recycled.
        self.clean: t.Dict[int, t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]] = {}
        self.cache_disabled: bool = False

    def invalidate(self) -> None:
        """Disable memoisation and release cached references immediately."""
        self.cache_disabled = True
        if self.clean:
            self.clean.clear()


def _materialize_open_date_frames(stack: t.List[t.List[t.Any]]) -> None:
    """Snapshot accepted prefixes and discard the cache fields before resuming uncached."""
    for open_frame in stack:
        if open_frame[2] is None:
            open_frame[2] = list(open_frame[0][: open_frame[4]])
        del open_frame[4:]


def _serialize_uncached_dates(
    stack: t.List[t.List[t.Any]],
    active: t.Set[int],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
    last_completed: t.Optional[t.List[t.Any]] = None,
    pending: t.Optional[t.List[t.Any]] = None,
) -> t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]:
    """Finish the walk with live iterators and materialized prefixes after caching is disabled."""
    list_or_tuple = (list, tuple)
    source: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]
    if last_completed:
        # Match the original walk: retain the last popped source and entries until the next pop.
        source, entries = last_completed
        last_completed.clear()
    while True:
        frame = stack[-1]
        iterator = frame[1]
        exhausted = False
        while True:
            if pending:
                entry = pending.pop()
            else:
                try:
                    entry = next(iterator)
                except StopIteration:
                    exhausted = True
                    break
            # Exact datetimes cannot match (list, tuple) or have dynamic __class__.
            is_exact_date = type(entry) is datetime  # pylint: disable=unidiomatic-typecheck
            if not is_exact_date and isinstance(entry, list_or_tuple):
                entry_id = id(entry)
                if entry_id in active:
                    frame[2].append("")
                    frame[3] = True
                    continue
                active.add(entry_id)
                stack.append([entry, iter(entry), [], False])
                break
            if is_exact_date or isinstance(entry, datetime):
                frame[2].append(serialize_date(entry) if callable(serialize_date) else entry.isoformat())
                frame[3] = True
            else:
                frame[2].append(entry)
        if not exhausted:
            continue
        source, _, entries, changed = stack.pop()
        active.discard(id(source))
        result: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]] = source
        if changed:
            result = tuple(entries) if isinstance(source, tuple) else entries
        if not stack:
            return result
        parent = stack[-1]
        parent[2].append(result)
        parent[3] = parent[3] or result is not source


def _serialize_comma_items_dates(
    comma_items: t.List[t.Any],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
) -> t.List[t.Any]:
    """Prepare nested dates across top-level comma items with strictly scoped cache lifetime."""
    state = _CommaDatePrepState()
    list_or_tuple = (list, tuple)
    result: t.List[t.Any] = []
    try:
        for item in comma_items:
            item_type = type(item)
            if item_type is list or item_type is tuple:
                result.append(_serialize_nested_dates(item, serialize_date, state))
            elif (
                item_type is str
                or item_type is int
                or item_type is float
                or item_type is bool
                or item_type is bytes
                or item is None
            ):
                result.append(item)
            else:
                del item_type
                if not state.cache_disabled:
                    state.invalidate()
                if isinstance(item, list_or_tuple):
                    result.append(_serialize_nested_dates(item, serialize_date, state))
                else:
                    result.append(item)
        return result
    finally:
        state.invalidate()


def _serialize_cached_dates(
    stack: t.List[t.List[t.Any]],
    active: t.Set[int],
    state: _CommaDatePrepState,
    last_completed: t.List[t.Any],
    pending: t.List[t.Any],
) -> t.Optional[t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]]:
    """Walk trusted entries until complete or until the stack must resume uncached."""
    clean = state.clean
    min_work = _MIN_CACHE_SUBTREE_WORK
    done: t.Optional[t.List[t.Any]] = None
    last_reused: t.Optional[t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]] = None
    while True:
        frame = stack[-1]
        entries: t.Optional[t.List[t.Any]] = frame[2]
        accepted: int = frame[4]
        work: int = frame[5]

        for entry in frame[1]:
            entry_type = type(entry)
            if (
                entry_type is str
                or entry_type is int
                or entry_type is float
                or entry_type is bool
                or entry_type is bytes
                or entry is None
            ):
                if entries is not None:
                    entries.append(entry)
                accepted += 1
                work += 1
                continue

            if entry_type is list or entry_type is tuple:
                entry_id: int = id(entry)
                if entry_id in active:
                    if entries is None:
                        entries = list(frame[0][:accepted])
                        frame[2] = entries
                    entries.append("")
                    frame[3] = True
                    accepted += 1
                    work += 1
                    continue
                if clean and entry_id in clean:
                    if entries is not None:
                        entries.append(entry)
                    last_reused = entry
                    accepted += 1
                    work += min_work
                    continue
                frame[4] = accepted
                frame[5] = work
                active.add(entry_id)
                stack.append([entry, iter(entry), None, False, 0, 1, entry_id])
                break

            # Snapshot accepted entries and clear cached siblings before dynamic classification
            # or formatting. Continue with the current entry and the same live iterators.
            frame[4] = accepted
            _materialize_open_date_frames(stack)
            if last_reused is not None:
                last_completed.extend((last_reused, list(last_reused)))
            elif done is not None:
                last_completed.extend((done[0], done[2] if done[2] is not None else list(done[0])))
            state.invalidate()
            # Hand off the entry directly so no wrapper iterator retains it across callbacks.
            pending.append(entry)
            return None
        else:
            done = stack.pop()
            last_reused = None
            active.discard(done[6])
            result: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]] = done[0]
            if done[3]:
                done_entries: t.List[t.Any] = done[2]
                result = tuple(done_entries) if isinstance(done[0], tuple) else done_entries
            elif work >= min_work:
                clean[done[6]] = done[0]
            if not stack:
                return result
            parent = stack[-1]
            parent[5] += work
            if done[3]:
                if parent[2] is None:
                    parent[2] = list(parent[0][: parent[4]])
                parent[3] = True
            if parent[2] is not None:
                parent[2].append(result)
            parent[4] += 1


def _serialize_nested_dates(
    value: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
    _state: t.Optional[_CommaDatePrepState] = None,
) -> t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]:
    """Serialize the dates of a list nested in a comma list, as Node ``qs`` does before the encoder sees it.

    A list that needs no change is returned as it is. A changed one is copied, and there a list that is already being
    walked (a cycle) is an empty string. The walk is iterative, so nesting depth is not limited by recursion.

    Trusted exact ``list``/``tuple`` subgraphs that finish acyclic, unchanged, and free of user-code interactions are
    memoised by object identity for the lifetime of the preparation pass only (when subtree work reaches the threshold
    that amortises dictionary overhead). Any date formatting, untrusted sequence subclass, or non-inert object that
    requires dynamic ``isinstance`` classification snapshots open prefixes and invalidates the cache immediately so
    mutations to previously visited siblings or open ancestors are always observed.

    Identity-based reuse assumes process-wide instrumentation (such as CPython audit hooks on ``id``) leaves the input
    alone. Memoisation changes the number and order of these internal identity operations.
    """
    owns_state: bool = _state is None
    state: _CommaDatePrepState = _CommaDatePrepState() if _state is None else _state
    clean = state.clean
    root_id: int = id(value)
    if root_id in clean:
        return value

    active: t.Set[int] = {root_id}
    try:
        if state.cache_disabled:
            return _serialize_uncached_dates([[value, iter(value), [], False]], active, serialize_date)
        # Exact types are required here because subclasses can run code during iteration.
        if type(value) is not list and type(value) is not tuple:  # pylint: disable=unidiomatic-typecheck
            state.invalidate()
            return _serialize_uncached_dates([[value, iter(value), [], False]], active, serialize_date)

        # [source, iterator, entries_or_None, changed, accepted_count, work, source_id]
        # While caching is enabled, a frame is ineligible exactly when it or a child was changed by a cycle.
        stack: t.List[t.List[t.Any]] = [[value, iter(value), None, False, 0, 1, root_id]]
        last_completed: t.List[t.Any] = []
        pending: t.List[t.Any] = []
        result = _serialize_cached_dates(stack, active, state, last_completed, pending)
        if result is not None:
            return result
        # The cache-enabled walk has returned, so none of its traversal locals
        # can keep previously visited objects alive through later callbacks.
        return _serialize_uncached_dates(stack, active, serialize_date, last_completed, pending)
    finally:
        if owns_state:
            state.invalidate()
