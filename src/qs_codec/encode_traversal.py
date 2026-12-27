"""Track encoder paths, depth and cycles and handle single-key mapping chains."""

from __future__ import annotations

import sys
import typing as t
from collections.abc import Mapping as ABCMapping
from datetime import datetime
from decimal import Decimal
from enum import Enum
from weakref import WeakKeyDictionary

from .constants.encode_constants import MAX_ENCODING_DEPTH_EXCEEDED
from .enums.charset import Charset
from .enums.format import Format
from .enums.list_format import ListFormat
from .models.cycle_state import CycleState
from .models.key_path_node import KeyPathNode
from .models.weak_wrapper import WeakWrapper
from .utils.js_number import to_js_string

# Unique placeholder used as a key within the side-channel chain to pass context down traversal frames.
_sentinel: WeakWrapper = WeakWrapper({})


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
