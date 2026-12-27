# pylint: disable=too-many-lines
"""Query-string *encoder* (stringifier).

This module converts Python mappings and sequences into a percent-encoded query string with feature parity to the
Node.js `qs` package where it makes sense for Python. It supports:

- Stable, deterministic key ordering with an optional custom comparator.
- Multiple list encodings (indices, brackets, repeat key, comma) including the "comma round-trip" behavior to preserve single-element lists.
- Custom per-scalar encoder and `datetime` serializer hooks.
- RFC 3986 vs RFC 1738 formatting and optional charset sentinels.
- Dots vs brackets in key paths (`allow_dots`, `encode_dot_in_keys`).
- Strict/null handling, empty-list emission, and cycle detection.

Nothing in this module mutates caller objects: inputs are shallow-normalized and deep-copied only where safe/necessary to honor options.
"""

from __future__ import annotations

import sys
import typing as t
from collections.abc import Mapping as ABCMapping
from collections.abc import Sequence as ABCSequence
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from enum import Enum
from functools import cmp_to_key
from types import MethodType
from weakref import WeakKeyDictionary

from .constants.encode_constants import MAX_ENCODING_DEPTH_EXCEEDED, PHASE_AWAIT_CHILD, PHASE_ITERATE, PHASE_START
from .enums.charset import Charset
from .enums.format import Format
from .enums.list_format import ListFormat
from .enums.sentinel import Sentinel
from .models.cycle_state import CycleState
from .models.encode_frame import EncodeFrame
from .models.encode_options import EncodeOptions
from .models.key_path_node import KeyPathNode
from .models.undefined import UNDEFINED, Undefined
from .models.weak_wrapper import WeakWrapper
from .utils.encode_utils import EncodeUtils, encoding_comma_items, join_nested_list
from .utils.js_number import to_js_string
from .utils.utils import Utils


def encode(value: t.Any, options: t.Optional[EncodeOptions] = None) -> str:
    """
    Stringify a Python value into a query string.

    Args:
        value: The object to encode. Accepted shapes:
            * Mapping -> encoded as-is.
            * Sequence (list/tuple) -> treated as an object with string indices.
            * Other/None -> treated as empty input.
        options: Encoding behavior (parity with the Node.js `qs` API). When ``None``, defaults are used.

    Returns:
        The encoded query string (possibly prefixed with "?" if requested), or an empty string when there is nothing to encode.

    Notes:
        - Caller input is not mutated. When a mapping is provided it is shallow-copied (deep-copied only when a callable
          filter is used). Root sequences are projected to a temporary mapping and deep-copied first when a callable
          filter is used.
        - If a callable `filter` is provided, it can transform the root object.
        - If an iterable filter is provided, it selects which *root* keys to emit.
        - A key that is not a ``str`` is written with the same text at the top level as below it: ``{1: "a"}`` is
          ``1=a``, and ``{None: "a"}`` is ``None=a``.
    """
    # Treat `None` as "nothing to encode".
    if value is None:
        return ""

    opts: EncodeOptions = options if options is not None else EncodeOptions()

    filter_opt: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]] = opts.filter
    filter_is_callable: bool = callable(filter_opt)
    filter_is_sequence: bool = (
        filter_opt is not None
        and isinstance(filter_opt, ABCSequence)
        and not isinstance(filter_opt, (str, bytes, bytearray))
    )
    list_format: ListFormat = opts.list_format
    sort_opt: t.Optional[t.Callable[[t.Any, t.Any], int]] = opts.sort if callable(opts.sort) else None
    encoder: t.Optional[t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str]] = (
        opts.encoder if opts.encode else None
    )
    formatter: t.Optional[t.Callable[[str], str]] = opts.format.formatter
    # Normalize the root into a mapping we can traverse deterministically:
    # - Mapping  -> shallow copy (deep-copy only when a callable filter may mutate)
    # - Sequence -> optionally deep-copy for callable filters, then promote to {"0": v0, "1": v1, ...}
    # - Other    -> empty (encodes to "")
    obj: t.Mapping[t.Any, t.Any]
    if isinstance(value, ABCMapping):
        obj = deepcopy(value) if filter_is_callable else dict(value)
    elif isinstance(value, (list, tuple)):
        sequence = deepcopy(value) if filter_is_callable else value
        obj = {str(i): item for i, item in enumerate(sequence)}
    else:
        obj = {}

    # Early exit if there's nothing to emit.
    if not obj:
        return ""

    keys: t.List[str] = []

    # If an iterable filter is provided for the root, restrict emission to those keys.
    obj_keys: t.Optional[t.List[t.Any]] = None
    effective_filter: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]] = filter_opt
    if filter_opt is not None:
        if filter_is_callable:
            # Callable filter may transform the root object.
            filter_fn = t.cast(t.Callable[..., t.Any], filter_opt)
            obj = filter_fn("", obj)
        elif filter_is_sequence:
            filter_keys = t.cast(t.Sequence[t.Union[str, int]], filter_opt)
            obj_keys = [
                filter_key
                for filter_key in filter_keys
                if filter_key is not None and not isinstance(filter_key, Undefined)
            ]
            effective_filter = obj_keys

    # Single-item list round-trip marker when using comma format.
    comma_round_trip: bool = list_format == ListFormat.COMMA and opts.comma_round_trip is True

    # Default root key set if no iterable filter was provided.
    if obj_keys is None:
        obj_keys = list(obj) if isinstance(obj, dict) else list(obj.keys())

    # Deterministic ordering via user-supplied comparator (if any).
    # When a sequence filter is used, pass the sorted copy into nested encoding without mutating caller's sequence.
    if sort_opt is not None:
        obj_keys = sorted(obj_keys, key=cmp_to_key(sort_opt))
        if filter_is_sequence:
            effective_filter = obj_keys

    # Side channel seed for legacy `_encode` compatibility (and cycle-state bootstrap when provided).
    side_channel: WeakKeyDictionary[t.Any, t.Any] = WeakKeyDictionary()
    max_depth: int = _get_max_encode_depth(opts.max_depth)

    # A root list that a sequence filter goes through is indexed by ``int`` keys, as a nested list is.
    filtered_items: t.Optional[t.Sequence[t.Any]] = (
        value if filter_is_sequence and isinstance(value, (list, tuple)) else None
    )

    # Encode each selected root key.
    missing: t.Any = _MISSING
    for _key in obj_keys:
        if isinstance(_key, str):
            key_text: str = _key
            obj_value: t.Any = obj.get(_key, missing)
        else:
            obj_value = _get_by_other_key(obj, _key, filtered_items)
            # Its text is asked for only if something may be written, because `str` of a key can fail.
            if (obj_value is missing and not filter_is_callable) or (opts.skip_nulls and obj_value is None):
                continue
            key_text = to_js_string(_key)  # the text a nested key of its type gets
        key_is_undefined: bool = obj_value is missing

        # Optionally drop explicit nulls at the root.
        if opts.skip_nulls and obj_value is None:
            continue

        _encoded: t.Union[t.List[t.Any], t.Tuple[t.Any, ...], t.Any] = _encode(
            value=None if key_is_undefined else obj_value,
            is_undefined=key_is_undefined,
            side_channel=side_channel,
            prefix=key_text.replace(".", "%2E") if opts.encode_dot_in_keys else key_text,
            generate_array_prefix=list_format.generator,
            comma_round_trip=comma_round_trip,
            comma_compact_nulls=list_format == ListFormat.COMMA and opts.comma_compact_nulls,
            encoder=encoder,
            serialize_date=opts.serialize_date,
            sort=sort_opt,
            filter_=effective_filter,
            formatter=formatter,
            allow_empty_lists=opts.allow_empty_lists,
            strict_null_handling=opts.strict_null_handling,
            skip_nulls=opts.skip_nulls,
            encode_dot_in_keys=opts.encode_dot_in_keys,
            allow_dots=opts.allow_dots,
            format=opts.format,
            encode_values_only=opts.encode_values_only,
            charset=opts.charset,
            add_query_prefix=opts.add_query_prefix,
            _max_depth=max_depth,
        )

        # `_encode` yields either a flat list of `key=value` tokens or a single token.
        if isinstance(_encoded, (list, tuple)):
            keys.extend(_encoded)
        else:
            keys.append(_encoded)

    # Join tokens with the selected pair delimiter.
    joined: str = opts.delimiter.join(keys)

    # Optional leading "?" prefix (applied *before* a charset sentinel, if any).
    prefix: str = "?" if opts.add_query_prefix else ""

    # Optional charset sentinel token for downstream parsers (e.g., "utf-8" or "iso-8859-1").
    if opts.charset_sentinel:
        if opts.charset == Charset.LATIN1:
            prefix += f"{Sentinel.ISO.encoded}{opts.delimiter}"
        elif opts.charset == Charset.UTF8:
            prefix += f"{Sentinel.CHARSET.encoded}{opts.delimiter}"
        else:
            raise ValueError("Invalid charset")

    return prefix + joined if joined else ""


# Alias for the `encode` function.
dumps = encode  # public alias (parity with `json.dumps` / Node `qs.stringify`)

_MISSING = object()

# Unique placeholder used as a key within the side-channel chain to pass context down traversal frames.
_sentinel: WeakWrapper = WeakWrapper({})


def _get_by_other_key(obj: t.Mapping[t.Any, t.Any], key: t.Any, items: t.Optional[t.Sequence[t.Any]]) -> t.Any:
    """Return the value under a root key that is not a ``str``, or ``_MISSING``.

    The key is looked up as a nested key is: an ``int`` indexes ``items``, the root list that a sequence filter goes
    through, and a lookup that fails leaves the key out.
    """
    try:
        if items is not None and isinstance(key, int):
            return items[key]
        return obj.get(key, _MISSING)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        return _MISSING


def _get_max_encode_depth(max_depth: t.Optional[int]) -> int:
    if max_depth is None:
        return sys.maxsize
    return max_depth


def _identity_key(value: t.Any) -> int:
    """Return an identity-stable integer key for cycle bookkeeping.

    This helper accepts raw ``id(obj)`` integers and returns them unchanged.
    For ``WeakWrapper`` values it returns ``id(value.value)``; if the wrapped
    object is unavailable (``ReferenceError``), it falls back to ``id(value)``.

    Callers should pass object references or ``id(obj)`` values only; arbitrary
    non-id integers are treated as precomputed identity keys.
    """
    if isinstance(value, int):
        return value
    if isinstance(value, WeakWrapper):
        try:
            return id(value.value)
        except ReferenceError:
            return id(value)
    return id(value)


def _bootstrap_cycle_state_from_side_channel(
    side_channel: WeakKeyDictionary[t.Any, t.Any],
) -> t.Tuple[CycleState, int]:
    """
    Build O(1) ancestry lookup state from an existing side-channel chain.

    Returns:
        Tuple of (state, current_level), where current_level is the chain length
        from the current frame to the top-most side-channel mapping.
    """
    chain: t.List[WeakKeyDictionary[t.Any, t.Any]] = []
    tmp_sc: t.Any = side_channel.get(_sentinel)
    while isinstance(tmp_sc, WeakKeyDictionary):
        chain.append(tmp_sc)
        tmp_sc = tmp_sc.get(_sentinel)  # type: ignore[assignment]

    state: CycleState = CycleState()
    for level, ancestor in enumerate(reversed(chain)):
        is_top = ancestor.get(_sentinel) is None
        for key, pos in ancestor.items():
            if key is _sentinel:
                continue
            state.entries.setdefault(_identity_key(key), []).append((level, pos, is_top))

    return state, len(chain)


def _compute_step_and_check_cycle(state: CycleState, node_key: t.Any, current_level: int) -> int:
    """
    Compute the current cycle-detection "step" and raise on circular reference.

    Semantics intentionally match the legacy side-channel chain scan:
      * nearest ancestor match wins
      * raise when ancestor_pos == distance
      * return 0 when no match or when nearest match is the top-most side-channel
    """
    key_id: int = node_key if isinstance(node_key, int) else _identity_key(node_key)
    entries: t.Optional[t.List[t.Tuple[int, int, bool]]] = state.entries.get(key_id)
    if not entries:
        return 0

    ancestor_level, ancestor_pos, is_top = entries[-1]
    distance = current_level - ancestor_level
    if ancestor_pos == distance:
        raise ValueError("Circular reference detected")  # noqa: TRY003

    return 0 if is_top else distance


def _push_current_node(state: CycleState, node_key: t.Any, current_level: int, pos: int, is_top: bool) -> None:
    key_id: int = node_key if isinstance(node_key, int) else _identity_key(node_key)
    state.entries.setdefault(key_id, []).append((current_level, pos, is_top))


def _pop_current_node(state: CycleState, node_key: t.Any) -> None:
    key_id: int = node_key if isinstance(node_key, int) else _identity_key(node_key)
    entries: t.Optional[t.List[t.Tuple[int, int, bool]]] = state.entries.get(key_id)
    if not entries:
        return

    entries.pop()
    if not entries:
        del state.entries[key_id]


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


# Taken once, so that a replaced `EncodeUtils.encode` counts as a custom encoder.
_LIBRARY_ENCODER: t.Any = EncodeUtils.encode


def _is_library_encoder(encoder: t.Any) -> bool:
    """Whether an encoder from ``EncodeOptions.encoder`` calls ``EncodeUtils.encode`` itself and not a caller's own."""
    raw_encoder: t.Any = getattr(encoder, "raw_encoder", None)
    # pylint: disable-next=comparison-with-callable
    return isinstance(raw_encoder, MethodType) and raw_encoder == _LIBRARY_ENCODER


def _encode_comma_items(  # pylint: disable=protected-access,unidiomatic-typecheck
    encoder: t.Callable[..., t.Any],
    items: t.List[t.Any],
    charset: t.Optional[Charset],
    format: t.Optional[Format],
) -> str:
    """Encode each item of a comma list on its own and join them with literal commas.

    Under the library's own encoder, plain text and numbers are written without the full encoder call.
    """
    comma_scope: t.List[bool] = [True]
    comma_token = encoding_comma_items.set(comma_scope)
    try:
        if not _is_library_encoder(encoder):
            return ",".join(["" if item is None else str(encoder(item, charset, format)) for item in items])
        utf8: bool = charset != Charset.LATIN1
        parts: t.List[str] = []
        for item in items:
            kind: type = type(item)
            if kind is not str:
                if item is None:
                    item = ""
                elif kind is int or kind is bool or kind is float:
                    item = EncodeUtils._convert_value_to_string(item)
                else:
                    parts.append(_LIBRARY_ENCODER(item, charset, format))
                    continue
            if item.isalnum() and item.isascii():
                parts.append(item)  # ASCII letters and digits are written as they are in every charset and format
            elif utf8:
                parts.append(EncodeUtils._encode_string(item, format))
            else:
                parts.append(_LIBRARY_ENCODER(item, charset, format))
        return ",".join(parts)
    finally:
        comma_scope[0] = False
        encoding_comma_items.reset(comma_token)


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


_INDICES_GENERATOR: t.Callable[[str, t.Optional[str]], str] = ListFormat.INDICES.generator
_BRACKETS_GENERATOR: t.Callable[[str, t.Optional[str]], str] = ListFormat.BRACKETS.generator
_REPEAT_GENERATOR: t.Callable[[str, t.Optional[str]], str] = ListFormat.REPEAT.generator
_COMMA_GENERATOR: t.Callable[[str, t.Optional[str]], str] = ListFormat.COMMA.generator


def _uses_legacy_cycle_state(side_channel: WeakKeyDictionary[t.Any, t.Any]) -> bool:
    return isinstance(side_channel.get(_sentinel), WeakKeyDictionary)


def _linear_chain_fast_path_eligible(
    is_undefined: bool,
    side_channel: WeakKeyDictionary[t.Any, t.Any],
    comma_round_trip: t.Optional[bool],
    comma_compact_nulls: bool,
    encoder: t.Optional[t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str]],
    sort: t.Optional[t.Callable[[t.Any, t.Any], int]],
    filter_: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]],
    generate_array_prefix: t.Callable[[str, t.Optional[str]], str],
    allow_empty_lists: bool,
    strict_null_handling: bool,
    skip_nulls: bool,
    encode_dot_in_keys: bool,
    allow_dots: bool,
    encode_values_only: bool,
) -> bool:
    # Both linear-chain helpers only model the plain "encode=False nested dict
    # chain" behavior. Any option that changes container semantics, null
    # semantics, key syntax, or side-channel handling must fall back.
    return not (
        is_undefined
        or encoder is not None
        or sort is not None
        or filter_ is not None
        or allow_dots
        or encode_dot_in_keys
        or encode_values_only
        or strict_null_handling
        or skip_nulls
        or allow_empty_lists
        or generate_array_prefix is not _INDICES_GENERATOR
        or bool(comma_round_trip)
        or comma_compact_nulls
        or _uses_legacy_cycle_state(side_channel)
    )


def _try_encode_linear_chain_plain_dict(
    value: t.Any,
    is_undefined: bool,
    side_channel: WeakKeyDictionary[t.Any, t.Any],
    prefix: t.Optional[str],
    comma_round_trip: t.Optional[bool],
    comma_compact_nulls: bool,
    encoder: t.Optional[t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str]],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
    sort: t.Optional[t.Callable[[t.Any, t.Any], int]],
    filter_: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]],
    formatter: t.Optional[t.Callable[[str], str]],
    format: Format,
    generate_array_prefix: t.Callable[[str, t.Optional[str]], str],
    allow_empty_lists: bool,
    strict_null_handling: bool,
    skip_nulls: bool,
    encode_dot_in_keys: bool,
    allow_dots: bool,
    encode_values_only: bool,
    add_query_prefix: bool,
    _depth: int,
    _max_depth: t.Optional[int],
) -> t.Optional[t.List[str]]:
    # This is the narrowest CPython fast path in the encoder: it only handles a
    # deep chain of plain `dict` instances under the benchmark-friendly
    # `encode=False` configuration. The payoff is that we can stay on exact
    # `dict` operations and a simple parts list instead of touching any of the
    # generic container/option machinery.
    if not _linear_chain_fast_path_eligible(
        is_undefined=is_undefined,
        side_channel=side_channel,
        comma_round_trip=comma_round_trip,
        comma_compact_nulls=comma_compact_nulls,
        encoder=encoder,
        sort=sort,
        filter_=filter_,
        generate_array_prefix=generate_array_prefix,
        allow_empty_lists=allow_empty_lists,
        strict_null_handling=strict_null_handling,
        skip_nulls=skip_nulls,
        encode_dot_in_keys=encode_dot_in_keys,
        allow_dots=allow_dots,
        encode_values_only=encode_values_only,
    ):
        return None

    current: t.Any = value
    if type(current) is not dict:  # pylint: disable=unidiomatic-typecheck
        return None

    current_depth: int = _depth
    max_depth: int = _get_max_encode_depth(_max_depth)
    formatter_fn: t.Callable[[str], str] = formatter if formatter is not None else format.formatter
    prefix_value: str = prefix if prefix is not None else ("?" if add_query_prefix else "")
    path_parts: t.List[str] = [prefix_value]
    # Match the generic walker so bounded cyclic payloads still let `max_depth`
    # win before the eventual cycle error on the same shapes.
    cycle_state: CycleState = CycleState()
    root_level: int = _depth

    while True:
        if current_depth > max_depth:
            raise ValueError(MAX_ENCODING_DEPTH_EXCEEDED)

        current_type = type(current)
        if current_type is dict:  # pylint: disable=unidiomatic-typecheck
            # Exact-type checks are intentional here: dict subclasses frequently
            # override behavior, so they are routed to the broader linear helper.
            current_dict = t.cast(t.Dict[t.Any, t.Any], current)
            current_id = id(current_dict)
            step = _compute_step_and_check_cycle(cycle_state, current_id, current_depth)

            if len(current_dict) != 1:
                return None

            _push_current_node(cycle_state, current_id, current_depth, step, current_depth == root_level)
            raw_key, current = next(iter(current_dict.items()))
            path_parts.extend(("[", to_js_string(raw_key), "]"))
            current_depth += 1
            continue

        if current is None:
            path: str = formatter_fn("".join(path_parts))
            return [f"{path}="]

        if current_type is bool:
            value_str: str = "true" if current else "false"
            path = formatter_fn("".join(path_parts))
            return [f"{path}={formatter_fn(value_str)}"]

        if current_type is bytes:
            path = formatter_fn("".join(path_parts))
            return [f"{path}={formatter_fn(str(current))}"]

        if current_type is datetime:
            date_value: datetime = t.cast(datetime, current)
            current = serialize_date(date_value) if callable(serialize_date) else date_value.isoformat()
            continue

        if current_type in (str, int, float):
            path = formatter_fn("".join(path_parts))
            return [f"{path}={formatter_fn(to_js_string(current))}"]

        if isinstance(current, (Decimal, Enum)):
            path = formatter_fn("".join(path_parts))
            return [f"{path}={formatter_fn(to_js_string(current))}"]

        return None


def _try_encode_linear_chain(
    value: t.Any,
    is_undefined: bool,
    side_channel: WeakKeyDictionary[t.Any, t.Any],
    prefix: t.Optional[str],
    comma_round_trip: t.Optional[bool],
    comma_compact_nulls: bool,
    encoder: t.Optional[t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str]],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
    sort: t.Optional[t.Callable[[t.Any, t.Any], int]],
    filter_: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]],
    formatter: t.Optional[t.Callable[[str], str]],
    format: Format,
    generate_array_prefix: t.Callable[[str, t.Optional[str]], str],
    allow_empty_lists: bool,
    strict_null_handling: bool,
    skip_nulls: bool,
    encode_dot_in_keys: bool,
    allow_dots: bool,
    encode_values_only: bool,
    add_query_prefix: bool,
    _depth: int,
    _max_depth: t.Optional[int],
) -> t.Optional[t.List[str]]:
    # Broader linear helper used after the plain-dict specialization above.
    # This still optimizes the single-key mapping chain case, but accepts
    # generic mappings and therefore keeps a few more guardrails/fallbacks.
    if not _linear_chain_fast_path_eligible(
        is_undefined=is_undefined,
        side_channel=side_channel,
        comma_round_trip=comma_round_trip,
        comma_compact_nulls=comma_compact_nulls,
        encoder=encoder,
        sort=sort,
        filter_=filter_,
        generate_array_prefix=generate_array_prefix,
        allow_empty_lists=allow_empty_lists,
        strict_null_handling=strict_null_handling,
        skip_nulls=skip_nulls,
        encode_dot_in_keys=encode_dot_in_keys,
        allow_dots=allow_dots,
        encode_values_only=encode_values_only,
    ):
        return None

    current: t.Any = value
    if type(current) is not dict and not isinstance(current, ABCMapping):  # pylint: disable=unidiomatic-typecheck
        return None

    current_depth: int = _depth
    max_depth: int = _get_max_encode_depth(_max_depth)
    formatter_fn: t.Callable[[str], str] = formatter if formatter is not None else format.formatter
    prefix_value: str = prefix if prefix is not None else ("?" if add_query_prefix else "")
    path_segments: t.List[str] = []
    # Match the generic walker so bounded cyclic payloads still let `max_depth`
    # win before the eventual cycle error on the same shapes.
    cycle_state: CycleState = CycleState()
    root_level: int = _depth

    while True:
        if current_depth > max_depth:
            raise ValueError(MAX_ENCODING_DEPTH_EXCEEDED)

        current_type = type(current)

        if current is None:
            path: str = prefix_value + "".join(path_segments)
            return [f"{formatter_fn(path)}="]

        if current_type is bool:
            value_str: str = "true" if current else "false"
            path = prefix_value + "".join(path_segments)
            return [f"{formatter_fn(path)}={formatter_fn(value_str)}"]

        if current_type is bytes:
            value_str = str(current)
            path = prefix_value + "".join(path_segments)
            return [f"{formatter_fn(path)}={formatter_fn(value_str)}"]

        if current_type is datetime:
            date_value: datetime = t.cast(datetime, current)
            current = serialize_date(date_value) if callable(serialize_date) else date_value.isoformat()
            continue

        if current_type in (str, int, float):
            value_str = to_js_string(current)
            path = prefix_value + "".join(path_segments)
            return [f"{formatter_fn(path)}={formatter_fn(value_str)}"]

        if isinstance(current, (Decimal, Enum)):
            value_str = to_js_string(current)
            path = prefix_value + "".join(path_segments)
            return [f"{formatter_fn(path)}={formatter_fn(value_str)}"]

        mapping: t.Mapping[t.Any, t.Any]
        if type(current) is dict:  # pylint: disable=unidiomatic-typecheck
            mapping = current
        elif isinstance(current, ABCMapping):
            mapping = current
        else:
            return None

        current_id: int = id(mapping)
        step: int = _compute_step_and_check_cycle(cycle_state, current_id, current_depth)

        if len(mapping) != 1:
            return None

        try:
            raw_key, current = next(iter(mapping.items()))
        except StopIteration:
            return None

        _push_current_node(cycle_state, current_id, current_depth, step, current_depth == root_level)
        path_segments.append(f"[{to_js_string(raw_key)}]")
        current_depth += 1


def _next_path_for_sequence(
    path: KeyPathNode,
    generator: t.Callable[[str, t.Optional[str]], str],
    encoded_key: str,
    bracket_segment: t.Optional[t.Callable[[str], str]] = None,
) -> KeyPathNode:
    if generator is _INDICES_GENERATOR:
        segment = bracket_segment(encoded_key) if bracket_segment is not None else f"[{encoded_key}]"
        return path.append(segment)
    if generator is _BRACKETS_GENERATOR:
        return path.append("[]")
    if generator is _REPEAT_GENERATOR or generator is _COMMA_GENERATOR:
        return path

    parent: str = path.materialize()
    child: str = generator(parent, encoded_key)
    if child.startswith(parent):
        return path.append(child[len(parent) :])

    # Deliberate fallback for custom generators: a non-prefixed child string is
    # treated as a fully materialized root path, so ancestor linkage is dropped.
    # Downstream materialize()/as_dot_encoded() calls then operate on this new
    # root only. Custom generators should prefix with `parent` to preserve ancestry.
    return KeyPathNode.from_materialized(child)


def _encode(
    value: t.Any,
    is_undefined: bool,
    side_channel: WeakKeyDictionary[t.Any, t.Any],
    prefix: t.Optional[str],
    comma_round_trip: t.Optional[bool],
    comma_compact_nulls: bool,
    encoder: t.Optional[t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str]],
    serialize_date: t.Union[t.Callable[[datetime], t.Optional[str]], str],
    sort: t.Optional[t.Callable[[t.Any, t.Any], int]],
    filter_: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]],
    formatter: t.Optional[t.Callable[[str], str]],
    format: Format = Format.RFC3986,
    generate_array_prefix: t.Callable[[str, t.Optional[str]], str] = ListFormat.INDICES.generator,
    allow_empty_lists: bool = False,
    strict_null_handling: bool = False,
    skip_nulls: bool = False,
    encode_dot_in_keys: bool = False,
    allow_dots: bool = False,
    encode_values_only: bool = False,
    charset: t.Optional[Charset] = Charset.UTF8,
    add_query_prefix: bool = False,
    _depth: int = 0,
    _max_depth: t.Optional[int] = None,
) -> t.Union[t.List[t.Any], t.Tuple[t.Any, ...], t.Any]:
    """
    Iterative worker that produces `key=value` tokens for a single subtree.

    This function returns either:
      * a list/tuple of tokens (strings) to be appended to the parent list, or
      * a single token string (when a scalar is reached).

    It uses an internal O(1) cycle-state map to detect cycles while preserving compatibility with legacy direct `_encode`
    callers that provide a chained side-channel via `_sentinel`.

    Args:
        value: Current subtree value.
        is_undefined: Whether the current key was absent in the parent mapping.
        side_channel: Legacy side-channel seed. If pre-seeded via `_sentinel`, it is bootstrapped once into cycle state.
        prefix: The key path accumulated so far (unencoded except for dot-encoding when requested).
        comma_round_trip: Whether a single-element list should emit `[]` to ensure round-trip with comma format.
        comma_compact_nulls: When True (and using comma list format), drop `None` entries before joining.
        encoder: Custom per-scalar encoder; if None, falls back to `str(value)` for primitives.
        serialize_date: Optional `datetime` serializer hook.
        sort: Optional comparator for object/array key ordering.
        filter_: Callable (transform value) or iterable of keys/indices (select).
        formatter: Percent-escape function chosen by `format` (RFC3986/1738).
        format: Format enum (only used to choose a default `formatter` if none provided).
        generate_array_prefix: Strategy used to build array key segments (indices/brackets/repeat/comma).
        allow_empty_lists: Emit `[]` for empty lists if True.
        strict_null_handling: If True, emit bare keys for nulls (no `=`).
        skip_nulls: If True, drop nulls entirely.
        encode_dot_in_keys: Percent-encode literal '.' in key names.
        allow_dots: Use dot notation for nested objects instead of brackets.
        encode_values_only: If True, do not encode key names (only values).
        charset: The charset hint passed to `encoder`.
        add_query_prefix: Whether the top-level caller requested a leading '?'.

    Returns:
        Either a list/tuple of tokens or a single token string.
    """
    fast_path_result: t.Optional[t.List[t.Any]] = _try_encode_linear_chain_plain_dict(
        value=value,
        is_undefined=is_undefined,
        side_channel=side_channel,
        prefix=prefix,
        comma_round_trip=comma_round_trip,
        comma_compact_nulls=comma_compact_nulls,
        encoder=encoder,
        serialize_date=serialize_date,
        sort=sort,
        filter_=filter_,
        formatter=formatter,
        format=format,
        generate_array_prefix=generate_array_prefix,
        allow_empty_lists=allow_empty_lists,
        strict_null_handling=strict_null_handling,
        skip_nulls=skip_nulls,
        encode_dot_in_keys=encode_dot_in_keys,
        allow_dots=allow_dots,
        encode_values_only=encode_values_only,
        add_query_prefix=add_query_prefix,
        _depth=_depth,
        _max_depth=_max_depth,
    )
    if fast_path_result is not None:
        return fast_path_result

    fast_path_result = _try_encode_linear_chain(
        value=value,
        is_undefined=is_undefined,
        side_channel=side_channel,
        prefix=prefix,
        comma_round_trip=comma_round_trip,
        comma_compact_nulls=comma_compact_nulls,
        encoder=encoder,
        serialize_date=serialize_date,
        sort=sort,
        filter_=filter_,
        formatter=formatter,
        format=format,
        generate_array_prefix=generate_array_prefix,
        allow_empty_lists=allow_empty_lists,
        strict_null_handling=strict_null_handling,
        skip_nulls=skip_nulls,
        encode_dot_in_keys=encode_dot_in_keys,
        allow_dots=allow_dots,
        encode_values_only=encode_values_only,
        add_query_prefix=add_query_prefix,
        _depth=_depth,
        _max_depth=_max_depth,
    )
    if fast_path_result is not None:
        return fast_path_result

    last_result: t.Union[t.List[t.Any], t.Tuple[t.Any, ...], t.Any, None] = None
    use_legacy_cycle_state: bool = _uses_legacy_cycle_state(side_channel)
    public_cycle_state = CycleState()
    last_bracket_key: t.Optional[str] = None
    last_bracket_segment: t.Optional[str] = None
    last_dot_key: t.Optional[str] = None
    last_dot_segment: t.Optional[str] = None

    def _bracket_segment(encoded_key: str) -> str:
        nonlocal last_bracket_key, last_bracket_segment
        if last_bracket_key == encoded_key and last_bracket_segment is not None:
            return last_bracket_segment

        segment: str = f"[{encoded_key}]"
        last_bracket_key = encoded_key
        last_bracket_segment = segment
        return segment

    def _dot_segment(encoded_key: str) -> str:
        nonlocal last_dot_key, last_dot_segment
        if last_dot_key == encoded_key and last_dot_segment is not None:
            return last_dot_segment

        segment: str = f".{encoded_key}"
        last_dot_key = encoded_key
        last_dot_segment = segment
        return segment

    def _append_child_result(frame: EncodeFrame, encoded: t.Any) -> None:
        if isinstance(encoded, (list, tuple)):
            if not encoded:
                return

            if frame.values is None:
                frame.values = list(encoded)
            else:
                frame.values.extend(encoded)
            return

        if encoded is None:  # pragma: no cover - defensive guard; child frames currently never yield None
            return

        if frame.values is None:
            frame.values = [encoded]
        else:
            frame.values.append(encoded)

    stack: t.List[EncodeFrame] = [
        EncodeFrame(
            value=value,
            is_undefined=is_undefined,
            side_channel=side_channel,
            prefix=prefix,
            comma_round_trip=comma_round_trip,
            comma_compact_nulls=comma_compact_nulls,
            encoder=encoder,
            serialize_date=serialize_date,
            sort=sort,
            filter_=filter_,
            formatter=formatter,
            format=format,
            generate_array_prefix=generate_array_prefix,
            allow_empty_lists=allow_empty_lists,
            strict_null_handling=strict_null_handling,
            skip_nulls=skip_nulls,
            encode_dot_in_keys=encode_dot_in_keys,
            allow_dots=allow_dots,
            encode_values_only=encode_values_only,
            charset=charset,
            add_query_prefix=add_query_prefix,
            depth=_depth,
            max_depth=_max_depth,
        )
    ]

    while stack:
        frame: EncodeFrame = stack[-1]

        if frame.phase == PHASE_START:
            if frame.max_depth is None:
                frame.max_depth = _get_max_encode_depth(None)
            if frame.depth > frame.max_depth:
                raise ValueError(MAX_ENCODING_DEPTH_EXCEEDED)

            if frame.path is None:
                if frame.prefix is None:
                    frame.prefix = "?" if frame.add_query_prefix else ""
                frame.path = KeyPathNode.from_materialized(frame.prefix)
            current_path: KeyPathNode = frame.path
            if current_path is None:  # pragma: no cover - internal invariant
                raise RuntimeError("path is not initialized")  # noqa: TRY003
            if frame.comma_round_trip is None:
                frame.comma_round_trip = frame.generate_array_prefix is _COMMA_GENERATOR
            if frame.formatter is None:
                frame.formatter = frame.format.formatter

            obj: t.Any = frame.value
            filter_opt: t.Optional[t.Union[t.Callable[[str, t.Any], t.Any], t.Sequence[t.Union[str, int]]]] = (
                frame.filter_
            )
            filter_is_sequence: bool = (
                filter_opt is not None
                and isinstance(filter_opt, ABCSequence)
                and not isinstance(filter_opt, (str, bytes, bytearray))
            )

            if callable(filter_opt):
                obj = filter_opt(current_path.materialize(), obj)
            if isinstance(obj, datetime):
                obj = frame.serialize_date(obj) if callable(frame.serialize_date) else obj.isoformat()
            elif frame.generate_array_prefix is _COMMA_GENERATOR and isinstance(obj, (list, tuple)):
                if callable(frame.serialize_date):
                    obj = [frame.serialize_date(x) if isinstance(x, datetime) else x for x in obj]
                else:
                    obj = [x.isoformat() if isinstance(x, datetime) else x for x in obj]

            if not frame.is_undefined and obj is None:
                if frame.strict_null_handling:
                    key_text: str = current_path.materialize()
                    key_value: str = (
                        frame.encoder(key_text, frame.charset, frame.format)
                        if callable(frame.encoder) and not frame.encode_values_only
                        else key_text
                    )
                    result_token: str = frame.formatter(key_value) if frame.formatter is not None else key_value
                    stack.pop()
                    last_result = result_token
                    continue
                obj = ""

            if Utils.is_non_nullish_primitive(obj, frame.skip_nulls) or isinstance(obj, bytes):
                key_text = current_path.materialize()
                if callable(frame.encoder):
                    key_value = (
                        key_text if frame.encode_values_only else frame.encoder(key_text, frame.charset, frame.format)
                    )
                    if isinstance(obj, bool):
                        value_part = "true" if obj else "false"
                    elif isinstance(obj, str) and obj == frame.pre_encoded:
                        value_part = obj
                    else:
                        value_part = frame.encoder(obj, frame.charset, frame.format)
                    result_token = f"{frame.formatter(key_value)}={frame.formatter(value_part)}"
                else:
                    if isinstance(obj, bool):
                        value_str = "true" if obj else "false"
                    else:
                        value_str = to_js_string(obj)
                    result_token = f"{frame.formatter(key_text)}={frame.formatter(value_str)}"

                stack.pop()
                last_result = result_token
                continue

            frame.obj = obj
            frame.is_mapping = isinstance(obj, dict) or isinstance(obj, ABCMapping)
            frame.is_sequence = isinstance(obj, (list, tuple))

            if frame.is_undefined:
                stack.pop()
                last_result = []
                continue

            obj_id: int = id(frame.obj)
            frame.obj_id = obj_id
            if use_legacy_cycle_state:
                if frame.cycle_state is None or frame.cycle_level is None:
                    frame.cycle_state, frame.cycle_level = _bootstrap_cycle_state_from_side_channel(frame.side_channel)
                frame.step = _compute_step_and_check_cycle(frame.cycle_state, obj_id, frame.cycle_level)
            else:
                # Preserve `main`'s historical error precedence: bounded cyclic
                # payloads should still trip `max_depth` before the cycle error
                # when traversal would have reached the depth guard first.
                frame.step = _compute_step_and_check_cycle(public_cycle_state, obj_id, frame.depth)

            comma_effective_length: t.Optional[int] = None
            if frame.generate_array_prefix is _COMMA_GENERATOR and frame.is_sequence:
                comma_items: t.List[t.Any] = list(obj)
                if frame.comma_compact_nulls:
                    comma_items = [item for item in comma_items if item is not None]
                comma_effective_length = len(comma_items)

                # Each item is encoded on its own and the separator is a literal comma, as in Node qs 6.17.2. The
                # encoder is given the item itself; while ``encoding_comma_items`` is set, ``EncodeUtils.encode`` joins a
                # nested list, so its commas are encoded.
                comma_values: t.List[t.Any] = _serialize_comma_items_dates(comma_items, frame.serialize_date)
                if callable(frame.encoder):
                    obj_keys_value: str = _encode_comma_items(frame.encoder, comma_values, frame.charset, frame.format)
                else:
                    obj_keys_value = ",".join(
                        (
                            join_nested_list(item, Utils.normalize_comma_elem)
                            if isinstance(item, (list, tuple))
                            else Utils.normalize_comma_elem(item)
                        )
                        for item in comma_values
                    )

                if not comma_items:
                    frame.obj_keys = [{"value": UNDEFINED}]
                elif comma_effective_length == 1 and comma_items[0] is None:
                    frame.obj_keys = [{"value": None}]
                else:
                    # An array of only "" is the empty string, not null (`a=`, not a bare `a` or nothing).
                    frame.obj_keys = [{"value": obj_keys_value}]
                    frame.child_pre_encoded = obj_keys_value if callable(frame.encoder) else None
            elif filter_is_sequence:
                filter_keys: t.Sequence[t.Union[str, int]] = t.cast(t.Sequence[t.Union[str, int]], filter_opt)
                frame.obj_keys = [
                    filter_key
                    for filter_key in filter_keys
                    if filter_key is not None and not isinstance(filter_key, Undefined)
                ]
            else:
                if frame.is_mapping:
                    keys: t.List[t.Any] = list(obj) if isinstance(obj, dict) else list(obj.keys())
                elif frame.is_sequence:
                    keys = list(range(len(obj)))
                else:
                    keys = []
                frame.obj_keys = sorted(keys, key=cmp_to_key(frame.sort)) if frame.sort is not None else keys

            # Individual key segments already encode literal dots when requested; do not re-encode
            # structural separator dots accumulated in `current_path` (U10).
            path_for_children: KeyPathNode = current_path

            single_item_for_round_trip: bool = False
            if frame.comma_round_trip and frame.is_sequence:
                if frame.generate_array_prefix is _COMMA_GENERATOR and comma_effective_length is not None:
                    single_item_for_round_trip = comma_effective_length == 1
                else:
                    single_item_for_round_trip = len(obj) == 1

            frame.adjusted_path = path_for_children.append("[]") if single_item_for_round_trip else path_for_children

            if frame.allow_empty_lists and frame.is_sequence and not obj:
                empty_list_prefix: str = frame.adjusted_path.materialize()
                encoded_empty_prefix: str = (
                    frame.encoder(empty_list_prefix, frame.charset, frame.format)
                    if callable(frame.encoder) and not frame.encode_values_only
                    else empty_list_prefix
                )
                formatted_empty_prefix: str = (
                    frame.formatter(encoded_empty_prefix) if frame.formatter is not None else encoded_empty_prefix
                )
                stack.pop()
                last_result = [f"{formatted_empty_prefix}[]"]
                continue

            frame.index = 0
            frame.phase = PHASE_ITERATE
            continue

        elif frame.phase == PHASE_ITERATE:
            if frame.index >= len(frame.obj_keys):
                if frame.cycle_pushed and frame.obj_id is not None:
                    if use_legacy_cycle_state:
                        if frame.cycle_state is not None:
                            _pop_current_node(frame.cycle_state, frame.obj_id)
                    else:
                        _pop_current_node(public_cycle_state, frame.obj_id)
                    frame.cycle_pushed = False
                stack.pop()
                last_result = frame.values if frame.values is not None else []
                continue

            if not frame.cycle_pushed and frame.obj_id is not None:
                if use_legacy_cycle_state:
                    if frame.cycle_state is None:  # pragma: no cover - internal invariant
                        raise RuntimeError("cycle_state is not initialized")  # noqa: TRY003
                    _push_current_node(
                        frame.cycle_state,
                        frame.obj_id,
                        frame.cycle_level if frame.cycle_level is not None else 0,
                        frame.step,
                        frame.cycle_level == 0,
                    )
                else:
                    _push_current_node(public_cycle_state, frame.obj_id, frame.depth, frame.step, frame.depth == 0)
                frame.cycle_pushed = True

            _key: t.Any = frame.obj_keys[frame.index]
            frame.index += 1

            _value: t.Any
            _value_undefined: bool
            if isinstance(_key, ABCMapping) and "value" in _key and not isinstance(_key.get("value"), Undefined):
                _value = _key.get("value")
                _value_undefined = False
            else:
                try:
                    if frame.is_mapping:
                        candidate = frame.obj.get(_key, _MISSING)
                        if candidate is _MISSING:
                            _value = None
                            _value_undefined = True
                        else:
                            _value = candidate
                            _value_undefined = False
                    elif frame.is_sequence:
                        if isinstance(_key, int):
                            _value = frame.obj[_key]
                            _value_undefined = False
                        else:
                            _value = None
                            _value_undefined = True
                    else:
                        _value = frame.obj[_key]
                        _value_undefined = False
                except Exception:  # noqa: BLE001  # pylint: disable=W0718
                    _value = None
                    _value_undefined = True

            if frame.skip_nulls and _value is None:
                continue

            key_text = to_js_string(_key)
            encoded_key: str = (
                key_text.replace(".", "%2E") if frame.allow_dots and frame.encode_dot_in_keys else key_text
            )
            if frame.path is None:  # pragma: no cover - internal invariant
                raise RuntimeError("path is not initialized")  # noqa: TRY003
            adjusted_path: KeyPathNode = frame.adjusted_path if frame.adjusted_path is not None else frame.path

            if frame.is_sequence:
                child_path: KeyPathNode = _next_path_for_sequence(
                    adjusted_path,
                    frame.generate_array_prefix,
                    encoded_key,
                    bracket_segment=_bracket_segment,
                )
            else:
                child_path = adjusted_path.append(
                    _dot_segment(encoded_key) if frame.allow_dots else _bracket_segment(encoded_key)
                )

            frame.phase = PHASE_AWAIT_CHILD
            stack.append(
                EncodeFrame(
                    value=_value,
                    is_undefined=_value_undefined,
                    side_channel=frame.side_channel,
                    prefix=None,
                    path=child_path,
                    comma_round_trip=frame.comma_round_trip,
                    comma_compact_nulls=frame.comma_compact_nulls,
                    encoder=(
                        None
                        if frame.generate_array_prefix is _COMMA_GENERATOR
                        and frame.encode_values_only
                        and frame.is_sequence
                        else frame.encoder
                    ),
                    serialize_date=frame.serialize_date,
                    sort=frame.sort,
                    filter_=frame.filter_,
                    formatter=frame.formatter,
                    format=frame.format,
                    generate_array_prefix=frame.generate_array_prefix,
                    allow_empty_lists=frame.allow_empty_lists,
                    strict_null_handling=frame.strict_null_handling,
                    skip_nulls=frame.skip_nulls,
                    encode_dot_in_keys=frame.encode_dot_in_keys,
                    allow_dots=frame.allow_dots,
                    encode_values_only=frame.encode_values_only,
                    charset=frame.charset,
                    add_query_prefix=False,
                    depth=frame.depth + 1,
                    max_depth=frame.max_depth,
                    cycle_state=frame.cycle_state if use_legacy_cycle_state else None,
                    cycle_level=(
                        (frame.cycle_level + 1) if use_legacy_cycle_state and frame.cycle_level is not None else None
                    ),
                    pre_encoded=frame.child_pre_encoded,
                )
            )
            continue

        else:
            if frame.phase != PHASE_AWAIT_CHILD:  # pragma: no cover - internal invariant
                raise RuntimeError("Unexpected _encode frame phase")  # noqa: TRY003

            _append_child_result(frame, last_result)
            frame.phase = PHASE_ITERATE

    return [] if last_result is None else last_result
