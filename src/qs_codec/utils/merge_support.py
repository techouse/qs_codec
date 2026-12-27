"""
Internal helpers for :meth:`qs_codec.utils.utils.Utils.merge` and :meth:`~qs_codec.utils.utils.Utils.combine`.

They hold the list-limit, overflow-mapping and strict-merge conflict rules so that ``utils.py`` keeps the merge state
machine itself. Nothing here is public API.
"""

import copy
import math
import typing as t
from collections.abc import Mapping as ABCMapping

from ..constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from ..models.decode_options import DecodeOptions
from ..models.overflow_dict import (
    ConflictDict,
    ConflictList,
    OverflowDict,
    parse_canonical_index,
)
from ..models.undefined import UNDEFINED, Undefined


class SparseList:
    """A list held as its filled positions only, like a JavaScript array, until it is compacted.

    It is what ``a[5000]=x`` parses to. A ``list`` would need an ``Undefined`` in every hole, so
    ``a[5000]=x`` would cost 5,000 entries and ``n`` indexed parameters ``O(n^2)`` of them. Here each entry costs the
    same wherever it is. It only lives between parsing a key and :meth:`~qs_codec.utils.utils.Utils.compact`, which
    turns it into a ``list``, so it is never part of a returned result. An ``Undefined`` value is a hole: it counts
    towards the length and nothing else.
    """

    __slots__: t.Tuple[str, ...] = ("entries", "length", "conflict", "origin")

    def __init__(self) -> None:
        """Create an empty list."""
        self.entries: t.Dict[int, t.Any] = {}
        self.length: int = 0
        self.conflict: bool = False  # stands for a `ConflictList`
        self.origin: t.Optional[t.List[t.Any]] = None

    @classmethod
    def single(cls, index: int, value: t.Any) -> "SparseList":
        """Return a list whose only element is ``value``, at ``index``."""
        sparse = cls()
        sparse[index] = value
        return sparse

    @classmethod
    def from_values(cls, values: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]]) -> "SparseList":
        """Return the sparse form of a ``list`` or ``tuple``, retaining a ``list``'s identity for compaction."""
        sparse = cls()
        sparse.entries = {i: value for i, value in enumerate(values) if not isinstance(value, Undefined)}
        sparse.length = len(values)
        sparse.conflict = isinstance(values, ConflictList)
        sparse.origin = values if isinstance(values, list) else None
        return sparse

    def __len__(self) -> int:
        """Return the length, holes included."""
        return self.length

    def __getitem__(self, index: int) -> t.Any:
        """Return the element at ``index``, or ``Undefined`` for a hole."""
        return self.entries.get(index, UNDEFINED)

    def __setitem__(self, index: int, value: t.Any) -> None:
        """Put ``value`` at ``index``, lengthening the list to reach it."""
        if isinstance(value, Undefined):
            self.entries.pop(index, None)
        else:
            self.entries[index] = value
        if index >= self.length:
            self.length = index + 1

    # Walking every position is the cost this class avoids: use `items` or `values`.
    __iter__ = None

    def __copy__(self) -> "SparseList":
        """Return a shallow copy with its own entries."""
        sparse = SparseList()
        sparse.entries = dict(self.entries)
        sparse.length = self.length
        sparse.conflict = self.conflict
        return sparse

    def append(self, value: t.Any) -> None:
        """Put ``value`` after the last position."""
        self[self.length] = value

    def items(self) -> t.List[t.Tuple[int, t.Any]]:
        """Return the filled positions and their elements, in index order."""
        return sorted(self.entries.items())

    def values(self) -> t.List[t.Any]:
        """Return the elements in index order, holes left out, in the list type this one stands for."""
        values: t.List[t.Any] = [self.entries[index] for index in sorted(self.entries)]
        return ConflictList(values) if self.conflict else values


# Merging repeated references to one container may visit this many entries, or this many times the size of the input.
MAX_MERGED_ENTRIES: int = 100_000
MAX_MERGED_ENTRIES_FACTOR: int = 10


# what a decode can be handed as a container: everything it copies or merges
CONTAINER_INPUT_TYPES: t.Tuple[type, ...] = (ABCMapping, list, tuple)
# the containers whose entries are copied when a further value is combined with them
_COPIED_TYPES: t.Tuple[type, ...] = (list, tuple, OverflowDict)


def _entries(container: t.Any) -> int:
    """Return the number of entries a container holds."""
    return len(container.entries) if isinstance(container, SparseList) else len(container)


def _elements(container: t.Any) -> t.Iterable[t.Any]:
    """Return the values of a container without running a method of its own.

    A mapping that is not a ``dict`` can only be read through its methods, and may allow that once: it adds its length.
    """
    if isinstance(container, dict):
        return dict.values(container)
    if isinstance(container, list):
        return list.__iter__(container)
    return tuple.__iter__(container) if isinstance(container, tuple) else ()


def _key_bound(part: str) -> int:
    """Return how long the key of a query string part can be at most."""
    equals: int = part.rfind("=")
    return len(part) if equals < 0 else equals


class MergeBudget:
    """Counts the entries one decode reads, copies and scans when its input holds a container in several places.

    That is every merge, every copy for a ``[]`` key, every scan of a list for its limit, and every list the query
    tokenizer copies while it combines, folds or converts values. Making text of a container for numeric entities and
    the final compaction are not counted. It raises only once a container is ``shared``: met a second time, by
    identity, in the input or among the values a custom decoder returned.

    The limit comes from the size of the input: the length of its top-level keys, the entries of each container the
    caller or the decoder gave, counted once, and the further elements of comma-separated values.
    """

    __slots__: t.Tuple[str, ...] = (
        "shared",
        "entries",
        "limit",
        "parts",
        "made",
        "_size",
        "_spent",
        "_returned",
        "_unmeasured",
        "_measured",
        "_uncounted",
    )

    def __init__(self) -> None:
        """Start with no shared container known and nothing counted."""
        self.shared: bool = False
        # The entries of the containers of a mapping input; the elements of the comma-separated values of a query.
        self.entries: int = 0
        self.limit: int = MAX_MERGED_ENTRIES
        self.parts: t.Sequence[str] = ()  # the parts of a query string, for its size while it is still being read
        self.made: t.AbstractSet[str] = frozenset()  # the query keys whose list was made while it was read
        self._size: t.Optional[int] = None  # the input size, without what a decoder returned
        self._spent: int = 0
        # The containers a custom decoder returned, and those inside them that have been measured, by identity.
        self._returned: t.Dict[int, t.Any] = {}
        self._unmeasured: t.List[t.Any] = []
        self._measured: int = 0
        self._uncounted: t.Dict[int, int] = {}  # per list, the times returned and not yet counted as copied

    def note(self, value: t.Any) -> None:
        """Record a container the decoder returned."""
        identity: int = id(value)
        if identity in self._returned:
            self.shared = True
        else:
            self._returned[identity] = value
            self._unmeasured.append(value)
        if isinstance(value, _COPIED_TYPES):
            self._uncounted[identity] = self._uncounted.get(identity, 0) + 1

    def charge(self, value: t.Any) -> None:
        """Count a list the query tokenizer is about to copy, once for each time the decoder returned it.

        A list the tokenizer made itself is not counted: what it holds was counted as it was copied there. Nor is a
        mapping, which is not copied: it becomes an element of the list.
        """
        times: int = self._uncounted.get(id(value), 0)
        if times:
            self._uncounted[id(value)] = times - 1
            self.spend(value)

    def record_made(self, values: t.Mapping[str, t.Any]) -> None:
        """Record the keys whose list the query tokenizer made rather than got from the decoder.

        What such a list holds was counted as the list was made, so the copy a ``[]`` key makes of it is not.
        """
        self.made = {
            key for key, value in values.items() if isinstance(value, list) and id(value) not in self._returned
        }

    def allow_for(self, items: t.Iterable[t.Tuple[t.Any, t.Any]], *, split_commas: bool) -> None:
        """Set the limit from the size of the input.

        ``items`` are the top-level pairs. Their keys count by length and, with ``split_commas``, a string value counts
        the further elements it is split into.
        """
        size: int = self.entries
        for key, value in items:
            size += len(key) if isinstance(key, str) else 0
            if split_commas and isinstance(value, str):
                size += value.count(",")
        self._size = size
        self.limit = max(MAX_MERGED_ENTRIES, MAX_MERGED_ENTRIES_FACTOR * size)

    def spend(self, container: t.Any) -> None:
        """Count one merge, copy or scan of ``container``, and raise once the entries are past the limit."""
        self._spent += 1 + _entries(container)
        self.check()

    def check(self) -> None:
        """Raise if a container is shared and more entries have been counted than the input allows."""
        if not self.shared or self._spent <= self.limit:
            return
        size: t.Optional[int] = self._size
        if size is None:
            size = self.entries + sum(map(_key_bound, self.parts))
        self.limit = max(MAX_MERGED_ENTRIES, MAX_MERGED_ENTRIES_FACTOR * (size + self._measure_returned()))
        if self._spent > self.limit:
            raise ValueError(
                f"Merge limit exceeded: Only {self.limit} entries may be merged when a container is used in several places."
            )

    def _measure_returned(self) -> int:
        """Return the entries of the containers the decoder returned, those inside them included, each counted once."""
        while self._unmeasured:
            container: t.Any = self._unmeasured.pop()
            self._measured += len(container)
            for item in _elements(container):
                if isinstance(item, CONTAINER_INPUT_TYPES) and id(item) not in self._returned:
                    self._returned[id(item)] = item
                    self._unmeasured.append(item)
        return self._measured


# the types a merge treats as a list (typed loosely: `isinstance` would otherwise narrow to their union)
SEQUENCE_TYPES: t.Any = (list, tuple, SparseList)


def _is_conflict_list(value: t.Any) -> bool:
    """Return whether ``value`` is a list that a ``strict_merge`` conflict made."""
    return isinstance(value, ConflictList) or (isinstance(value, SparseList) and value.conflict)


# A list this much shorter than an incoming index (or already this long when a sparse index adds holes)
# is made sparse instead of being padded with holes.
MAX_DENSE_GAP: int = 16


def _occupied(values: t.Any) -> t.Iterable[t.Tuple[int, t.Any]]:
    """Return ``(index, element)`` for the positions of a list that are not holes, in index order."""
    if isinstance(values, SparseList):
        return values.items()
    return [(i, value) for i, value in enumerate(values) if not isinstance(value, Undefined)]


def _occupied_count(values: t.Any) -> int:
    """Return the number of positions of a list that are not holes."""
    if isinstance(values, SparseList):
        return len(values.entries)
    return sum(1 for value in values if not isinstance(value, Undefined))


def _has_holes(values: t.Any) -> bool:
    """Return whether a sequence holds at least one ``Undefined`` hole."""
    if isinstance(values, SparseList):
        return len(values.entries) < values.length
    return any(isinstance(value, Undefined) for value in values)


def _overflowed(values: t.Any, max_index: int) -> OverflowDict:
    """Return the overflow mapping of a list: its elements under their indices."""
    return OverflowDict({str(i): value for i, value in _occupied(values)}, max_index=max_index)


def _list_limit_exceeded_message(limit: int) -> str:
    """Build the canonical list-limit error message."""
    return f"List limit exceeded: Only {limit} element{'' if limit == 1 else 's'} allowed in a list."


def _is_falsy_merge_source(value: t.Any) -> bool:
    """Match JavaScript ``!source`` semantics for primitive falsy merge sources.

    Empty containers (``[]``, ``()``, ``{}``) are truthy in JavaScript and therefore return ``False``.
    """
    if value is None or isinstance(value, Undefined) or value is False:
        return True
    if isinstance(value, str):
        return value == ""
    if isinstance(value, int) and not isinstance(value, bool):
        return value == 0
    if isinstance(value, float):
        return value == 0.0 or math.isnan(value)
    return False


def _overflow_index_pairs(mapping: OverflowDict) -> t.List[t.Tuple[int, t.Any]]:
    """Return ``(index, key)`` pairs for canonical or generated overflow indices."""
    pairs: t.List[t.Tuple[int, t.Any]] = []
    for key in mapping:
        idx: t.Optional[int] = mapping.overflow_index_for_key(key)
        if idx is not None:
            pairs.append((idx, key))
    return pairs


def _max_canonical_index(mapping: t.Mapping[t.Any, t.Any], min_index: int = -1) -> int:
    """Return the maximum canonical non-negative integer key in ``mapping``, at least ``min_index``."""
    best: int = min_index
    for key, value in mapping.items():
        if not isinstance(value, Undefined):
            idx: t.Optional[int] = parse_canonical_index(key)
            if idx is not None and idx > best:
                best = idx
    return best


def _next_free_index(target: t.Mapping[t.Any, t.Any], start_max: int) -> t.Tuple[int, str]:
    """Return the first ``(index, str(index))`` above ``start_max`` not already occupied in ``target``."""
    next_idx: int = start_max + 1
    next_str: str = str(next_idx)
    while next_str in target:
        next_idx += 1
        next_str = str(next_idx)
    return next_idx, next_str


def _copy_overflow_append_value(
    value: t.Any,
    sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
) -> t.Any:
    """Copy container values before storing them in an overflow append slot."""
    if isinstance(value, list) and sparse_by_origin:
        value = sparse_by_origin.get(id(value), value)
    if isinstance(value, (dict, list, tuple, SparseList)):
        return copy.copy(value)
    if isinstance(value, ABCMapping):
        return dict(value)
    return value


def _limited_pair(
    first: t.Any,
    second: t.Any,
    options: DecodeOptions,
) -> t.Union[t.List[t.Any], OverflowDict]:
    """Return ``[first, second]`` if within ``list_limit``, else raise or convert to ``OverflowDict``."""
    if 2 > options.list_limit:
        if options.raise_on_limit_exceeded:
            raise ValueError(_list_limit_exceeded_message(options.list_limit))
        return OverflowDict({"0": first, "1": second}, max_index=1)
    return [first, second]


def _enforce_list_limit(values: t.List[t.Any], options: DecodeOptions) -> t.Union[t.List[t.Any], OverflowDict]:
    """Return list values within the configured limit, or raise/degrade on overflow."""
    if not values or len(values) <= options.list_limit:
        return values
    if options.raise_on_limit_exceeded:
        raise ValueError(_list_limit_exceeded_message(options.list_limit))
    return OverflowDict(
        {str(i): value for i, value in enumerate(values) if not isinstance(value, Undefined)},
        max_index=len(values) - 1,
    )


def _enforce_list_target_limit(values: t.Any, options: DecodeOptions) -> t.Any:
    """Enforce ``list_limit`` by occupied-slot count (excluding ``Undefined`` holes)."""
    if not values or len(values) <= options.list_limit:
        return values
    if _occupied_count(values) <= options.list_limit:
        return values
    if options.raise_on_limit_exceeded:
        raise ValueError(_list_limit_exceeded_message(options.list_limit))
    return _overflowed(values, len(values) - 1)


def _partition_overflow_shift_keys(
    source_of: OverflowDict,
    source_items: t.Sequence[t.Tuple[t.Any, t.Any]],
    has_target: bool,
) -> t.Tuple[t.List[t.Tuple[int, int]], t.Set[t.Any]]:
    """Order numeric slots for shifting and collect all explicit keys reserved in the result."""
    shiftable_entries: t.List[t.Tuple[int, int]] = []
    explicit_keys: t.Set[t.Any] = {"0"} if has_target else set()

    for entry_pos, (key, _) in enumerate(source_items):
        old_idx: t.Optional[int] = source_of.overflow_index_for_key(key)
        if old_idx is not None:
            shiftable_entries.append((old_idx, entry_pos))
        else:
            explicit_keys.add(key)

    shiftable_entries.sort()
    return shiftable_entries, explicit_keys


def _shift_overflow_source(target: t.Any, source_of: OverflowDict, options: DecodeOptions) -> OverflowDict:
    """Put a scalar at index 0 of an overflow mapping and enforce the limit on the resulting indices.

    A source that already holds index 0 is an appended list, so its indices shift by 1. One without index 0
    (``a[20]`` past ``list_limit``) keeps the indices it was given, as Node ``qs`` 6.17.2 does.
    """
    has_target: bool = not isinstance(target, Undefined)
    source_items: t.List[t.Tuple[t.Any, t.Any]] = [
        (key, val) for key, val in source_of.items() if not isinstance(val, Undefined)
    ]
    shift: int = 1 if has_target and any(key == "0" for key, _ in source_items) else 0
    shiftable_entries, explicit_keys = _partition_overflow_shift_keys(source_of, source_items, has_target)
    dest_key_by_entry_pos: t.Dict[int, str] = {}
    result_generated: t.Optional[t.Set[int]] = None
    result_max: int = max(source_of.max_index, -1) + shift
    last_assigned_dest: int = -1

    for old_idx, entry_pos in shiftable_entries:
        dest: int = max(old_idx + shift, last_assigned_dest + 1)
        dest_str: str = str(dest)
        while dest_str in explicit_keys:
            dest += 1
            dest_str = str(dest)
        dest_key_by_entry_pos[entry_pos] = dest_str
        last_assigned_dest = dest
        if dest > MAX_SAFE_ARRAY_INDEX:
            if result_generated is None:
                result_generated = set()
            result_generated.add(dest)
        result_max = max(result_max, dest)

    # Destinations are increasing. With no shifted entries, only the new index 0 counts.
    if has_target and options.raise_on_limit_exceeded and max(last_assigned_dest, 0) >= options.list_limit:
        raise ValueError(_list_limit_exceeded_message(options.list_limit))

    result_of: OverflowDict = OverflowDict(max_index=result_max)
    if has_target:
        dict.__setitem__(result_of, "0", target)
    for entry_pos, (key, val) in enumerate(source_items):
        dest_key: t.Any = dest_key_by_entry_pos.get(entry_pos, key)
        dict.__setitem__(result_of, dest_key, val)
    if result_generated:
        result_of.set_generated_indices(result_generated)
    return result_of


def _has_explicit_overflow_collision(
    target: OverflowDict, source: t.Any, target_key: t.Any, source_key: t.Any, source_value: t.Any
) -> bool:
    """Identify generated slots that collide with a live explicit key."""
    target_generated = target.generated_index_for_key(target_key) is not None
    source_generated = isinstance(source, OverflowDict) and source.generated_index_for_key(source_key) is not None
    if target_generated == source_generated:
        return False
    explicit_value = source_value if target_generated else target[target_key]
    return not isinstance(explicit_value, Undefined)


def _is_unnamed_overflow(value: t.Any) -> bool:
    """Return whether ``value`` is an overflow mapping that still stands in for a list past the limit."""
    return isinstance(value, OverflowDict) and not value.named


def _overflow_source_items(source: t.Any) -> t.List[t.Tuple[t.Any, t.Any]]:
    """List the ``(key, value)`` pairs of a list or overflow mapping in the order a list is merged.

    Positions come first by ascending index (canonical or generated), then any other keys in insertion order,
    which is the order JavaScript enumerates an object. ``Undefined`` holes are skipped.
    """
    if isinstance(source, SEQUENCE_TYPES):
        return [(str(i), item) for i, item in _occupied(source)]
    overflow: OverflowDict = t.cast(OverflowDict, source)
    indexed: t.List[t.Tuple[int, t.Any]] = sorted(_overflow_index_pairs(overflow), key=lambda pair: pair[0])
    seen: t.Set[t.Any] = {key for _, key in indexed}
    ordered: t.List[t.Any] = [key for _, key in indexed]
    ordered.extend(key for key in overflow if key not in seen)
    return [(key, overflow[key]) for key in ordered if not isinstance(overflow[key], Undefined)]


def _append_overflow_value(
    target: OverflowDict,
    value: t.Any,
    options: DecodeOptions,
    *,
    sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
    copy_value: bool = True,
) -> None:
    """Store ``value`` after the highest index of an overflow mapping, skipping any occupied slot.

    ``copy_value`` is ``False`` when the merge owns its containers (``decode``, which has already detached them from the
    caller): copying there would split a container that other keys also hold.
    """
    next_idx, next_str = _next_free_index(target, target.max_index)
    if options.raise_on_limit_exceeded and next_idx >= options.list_limit:
        # Only a reused overflow mapping gets here: strict decoding never creates one.
        raise ValueError(_list_limit_exceeded_message(options.list_limit))
    dict.__setitem__(target, next_str, _copy_overflow_append_value(value, sparse_by_origin) if copy_value else value)
    target.max_index = next_idx
    if next_idx > MAX_SAFE_ARRAY_INDEX:
        target.mark_generated(next_idx)


def _merge_sparse_without_lists(
    target: t.Union[t.List[t.Any], t.Tuple[t.Any, ...], SparseList], source: t.Any, options: DecodeOptions
) -> t.Any:
    """Merge into a sequence that holds holes while list parsing is disabled, collapsing it to a keyed mapping."""
    target_by_index: t.Dict[int, t.Any] = dict(_occupied(target))
    target_len: int = len(target)

    if isinstance(source, SEQUENCE_TYPES):
        for i, item in _occupied(source):
            target_by_index[i] = item
    else:
        target_by_index[target_len] = source

    # When list parsing is disabled, collapse to a string-keyed dict if any hole remains.
    result_len: int = max(target_len, max(target_by_index, default=-1) + 1)
    if len(target_by_index) < result_len:
        return {str(i): target_by_index[i] for i in sorted(target_by_index)}
    return _enforce_list_limit([target_by_index[i] for i in sorted(target_by_index)], options)


def _merge_value_source(
    target: t.Any,
    source: t.Any,
    options: DecodeOptions,
    *,
    own: bool = False,
    sparse_by_origin: t.Optional[t.Dict[int, SparseList]] = None,
) -> t.Any:
    """Merge a value source (scalar, ``None`` or opaque object) into ``target``.

    ``None``, ``""``, ``0`` and ``False`` are values to merge, not the absence of one. One exception stays from the
    1.x contract: with ``strict_merge=False`` a falsy scalar merged into a mapping is a no-op.
    """
    if isinstance(target, SEQUENCE_TYPES):
        if not options.parse_lists and _has_holes(target):
            return _merge_sparse_without_lists(target, source, options)

        next_idx: int = len(target)
        if next_idx >= options.list_limit:
            if _occupied_count(target) >= options.list_limit:
                if options.raise_on_limit_exceeded:
                    raise ValueError(_list_limit_exceeded_message(options.list_limit))
                ov: OverflowDict = _overflowed(target, next_idx)
                dict.__setitem__(ov, str(next_idx), source)
                ov.mark_generated(next_idx)
                return ov

        mutable_target: t.Any = list(target) if isinstance(target, tuple) else target
        mutable_target.append(source)
        return mutable_target

    if isinstance(target, ABCMapping):
        if isinstance(target, OverflowDict):
            _append_overflow_value(target, source, options, sparse_by_origin=sparse_by_origin)
            return target

        if options.strict_merge:
            if isinstance(target, ConflictDict):
                next_conflict, next_conflict_str = _next_free_index(target, target.max_index)
                if options.raise_on_limit_exceeded and next_conflict >= options.list_limit:
                    raise ValueError(_list_limit_exceeded_message(options.list_limit))
                dict.__setitem__(target, next_conflict_str, source)
                target.max_index = next_conflict
                return target

            conflict_target = target if own and isinstance(target, dict) else dict(target)
            conflict_pair = _limited_pair(conflict_target, source, options)
            return ConflictList(conflict_pair) if isinstance(conflict_pair, list) else conflict_pair

        # `strict_merge=False`: only a non-empty string becomes a key of the mapping, any other scalar wraps the pair.
        if _is_falsy_merge_source(source):
            return target
        if isinstance(source, str):
            if own and isinstance(target, dict):
                target[source] = True
                return target
            new_target = dict(target)
            new_target[source] = True
            return new_target
        return _limited_pair(target, source, options)

    return _limited_pair(target, source, options)


def _merge_into_scalar_target(target: t.Any, source: t.Any, options: DecodeOptions) -> t.Any:
    """Merge a list or mapping ``source`` into a ``target`` that holds no keys of its own."""
    if isinstance(source, OverflowDict):
        return _shift_overflow_source(target, source, options)

    if isinstance(source, SparseList):
        # The value takes index 0 and every position of the list moves up by one.
        shifted = SparseList.single(0, target)
        for i, item in source.items():
            shifted[i + 1] = item
        shifted.length = len(source) + 1
        return _enforce_list_target_limit(shifted, options)

    combined: t.List[t.Any] = []
    if isinstance(source, (list, tuple)):
        combined.append(target)
        combined.extend(source)
    else:
        if not isinstance(target, Undefined):
            combined.append(target)
        combined.append(source)

    limited: t.Union[t.List[t.Any], OverflowDict] = _enforce_list_target_limit(combined, options)
    if options.strict_merge and not isinstance(source, (list, tuple)) and isinstance(limited, list):
        # An object that met a scalar is a conflict: later conflicts on this path append to it.
        return ConflictList(limited)
    return limited


def _plan_spread_overflow(
    target: OverflowDict,
    offset: int,
    explicit: t.List[t.Tuple[t.Any, t.Any]],
    indexed: t.List[t.Tuple[int, t.Any, t.Any]],
    options: t.Optional[DecodeOptions],
) -> t.Tuple[t.List[t.Tuple[str, int, t.Any]], t.List[t.Tuple[int, t.Any]], int]:
    """Plan generated-slot relocations and shifted destinations before mutating ``target``."""
    reserved_keys: t.Set[t.Any] = {key for key, _ in explicit}

    displaced: t.List[t.Tuple[int, str, t.Any]] = []
    if target.generated_indices:
        for key, _ in explicit:
            if key not in target:
                continue
            slot: t.Optional[t.Tuple[int, str]] = target.generated_slot_for_key(key)
            if slot is not None:
                gen_idx, stored_key = slot
                displaced.append((gen_idx, stored_key, target[stored_key]))
        displaced.sort(key=lambda item: item[0])

    last_dest: int = offset - 1
    max_dest: int = target.max_index
    planned_relocations: t.List[t.Tuple[str, int, t.Any]] = []
    for _, old_key, old_val in displaced:
        dest: int = last_dest + 1
        while (dest_key := str(dest)) in target or dest_key in reserved_keys:
            dest += 1
        if options is not None and options.raise_on_limit_exceeded and dest >= options.list_limit:
            raise ValueError(_list_limit_exceeded_message(options.list_limit))
        reserved_keys.add(dest_key)
        planned_relocations.append((old_key, dest, old_val))
        last_dest = dest
        if dest > max_dest:
            max_dest = dest

    planned_shifts: t.List[t.Tuple[int, t.Any]] = []
    for idx, _, value in indexed:
        dest = max(offset + idx, last_dest + 1)
        while (dest_key := str(dest)) in target or dest_key in reserved_keys:
            dest += 1
        if options is not None and options.raise_on_limit_exceeded and dest >= options.list_limit:
            raise ValueError(_list_limit_exceeded_message(options.list_limit))
        reserved_keys.add(dest_key)
        planned_shifts.append((dest, value))
        last_dest = dest
        if dest > max_dest:
            max_dest = dest

    return planned_relocations, planned_shifts, max_dest


def _spread_overflow(
    target: OverflowDict,
    offset: int,
    source: OverflowDict,
    options: t.Optional[DecodeOptions] = None,
    *,
    copy_values: bool = True,
) -> None:
    """Append the entries of an overflow mapping to ``target``, their indices moved up by ``offset``.

    Entries keep their order. Explicit non-index keys from ``source`` keep their exact spellings; if an incoming
    explicit key collides with a live generated slot in ``target``, that generated occupant is relocated to the next
    free index above ``offset`` before writing the explicit key. Shifted slots skip any already-taken or reserved key.
    Shifted values are shallow-copied unless ``copy_values`` is ``False``.
    """
    explicit: t.List[t.Tuple[t.Any, t.Any]] = []
    indexed: t.List[t.Tuple[int, t.Any, t.Any]] = []
    for key, value in _overflow_source_items(source):
        idx: t.Optional[int] = source.overflow_index_for_key(key)
        if idx is None:
            explicit.append((key, value))
        else:
            indexed.append((idx, key, value))

    planned_relocations, planned_shifts, max_dest = _plan_spread_overflow(target, offset, explicit, indexed, options)
    # Stage fallible value copies before mutating `target` so a copy error leaves `target` untouched.
    copied_shifts: t.List[t.Tuple[int, t.Any]] = (
        [(dest, _copy_overflow_append_value(value)) for dest, value in planned_shifts]
        if copy_values
        else planned_shifts
    )

    for old_key, dest, old_val in planned_relocations:
        target.mark_explicit(old_key)
        dict.__delitem__(target, old_key)
        dict.__setitem__(target, str(dest), old_val)
        target.mark_generated(dest)

    for key, value in explicit:
        dict.__setitem__(target, key, value)
        target.mark_explicit(key)
        target.named = True

    for dest, copied_value in copied_shifts:
        dict.__setitem__(target, str(dest), copied_value)
        target.mark_generated(dest)

    target.max_index = max(max_dest, offset + source.max_index)


def _pop_merge_frame(
    stack: t.List[t.Any],
    active_pairs: t.Set[t.Tuple[int, int]],
) -> None:
    """Pop the top merge frame and release any tracked active container pair."""
    popped: t.Any = stack.pop()
    if popped.active_pair is not None:
        active_pairs.discard(popped.active_pair)
