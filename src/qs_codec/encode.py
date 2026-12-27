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

import typing as t
from collections.abc import Mapping as ABCMapping
from collections.abc import Sequence as ABCSequence
from copy import deepcopy
from datetime import datetime
from functools import cmp_to_key
from types import MethodType
from weakref import WeakKeyDictionary

from .constants.encode_constants import MAX_ENCODING_DEPTH_EXCEEDED, PHASE_AWAIT_CHILD, PHASE_ITERATE, PHASE_START

# Keep the original private helper imports available to callers and tests.
from .encode_dates import (  # noqa: I101  # pylint: disable=unused-import
    _MIN_CACHE_SUBTREE_WORK,
    _CommaDatePrepState,
    _materialize_open_date_frames,
    _serialize_cached_dates,
    _serialize_comma_items_dates,
    _serialize_nested_dates,
    _serialize_uncached_dates,
)
from .encode_traversal import (  # pylint: disable=unused-import
    _BRACKETS_GENERATOR,
    _COMMA_GENERATOR,
    _INDICES_GENERATOR,
    _REPEAT_GENERATOR,
    _bootstrap_cycle_state_from_side_channel,
    _compute_step_and_check_cycle,
    _get_max_encode_depth,
    _identity_key,
    _linear_chain_fast_path_eligible,
    _next_path_for_sequence,
    _pop_current_node,
    _push_current_node,
    _sentinel,
    _try_encode_linear_chain,
    _try_encode_linear_chain_plain_dict,
    _uses_legacy_cycle_state,
)
from .enums.charset import Charset
from .enums.format import Format
from .enums.list_format import ListFormat
from .enums.sentinel import Sentinel
from .models.cycle_state import CycleState
from .models.encode_frame import EncodeFrame
from .models.encode_options import EncodeOptions
from .models.key_path_node import KeyPathNode
from .models.undefined import UNDEFINED, Undefined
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
