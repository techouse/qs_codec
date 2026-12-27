# pylint: disable=too-many-lines
"""Query string **decoder** (a.k.a. parser) with feature parity to the Node.js `qs` package.

Highlights
----------
- Accepts either a raw query string or a pre-tokenized mapping (mirrors `qs.parse`).
- Supports RFC 3986 / 1738 percent-decoding via `DecodeOptions.decoder`.
- Handles bracket notation, indices, dotted keys (opt-in), and duplicate keys strategies.
- Respects list parsing limits, depth limits, and charset sentinels (`utf8=%E2%9C%93` / `utf8=%26%2310003%3B`).
- Returns plain `dict` / `list` containers and never mutates the caller’s input.

This module intentionally keeps the control flow close to the original reference implementation
so that behavior across ports stays predictable and easy to verify with shared test vectors.
"""

from __future__ import annotations

import copy
import re
import typing as t
from collections.abc import Mapping
from math import isinf, isnan

from .enums.charset import Charset
from .enums.decode_kind import DecodeKind
from .enums.duplicates import Duplicates
from .enums.sentinel import Sentinel
from .models.decode_options import DecodeOptions
from .models.overflow_dict import CommaOverflowDict, ConflictDict, ConflictList, OverflowDict, parse_canonical_index
from .models.structured_key_scan import StructuredKeyScan
from .utils.decode_utils import DecodeUtils
from .utils.merge_support import CONTAINER_INPUT_TYPES, SEQUENCE_TYPES, MergeBudget, SparseList  # noqa: I101
from .utils.utils import Utils

# Percent escapes are case-insensitive, so the sentinels are compared lower-cased.
_CHARSET_SENTINEL: str = Sentinel.CHARSET.encoded.lower()
_ISO_SENTINEL: str = Sentinel.ISO.encoded.lower()
_MAX_JS_ARRAY_INDEX: int = 4_294_967_294  # 2^32 - 2


def _js_ordered_items(mapping: t.Mapping[str, t.Any]) -> t.List[t.Tuple[str, t.Any]]:
    """Return mapping items in JS ``Object.keys`` order: array indices ``0..2^32-2`` ascending, then insertion order."""
    indexed: t.List[t.Tuple[int, str, t.Any]] = []
    others: t.List[t.Tuple[str, t.Any]] = []
    ordered: bool = True
    previous: int = 0

    for key, val in mapping.items():
        index: t.Optional[int] = parse_canonical_index(key)
        if index is not None and index <= _MAX_JS_ARRAY_INDEX:
            if others or (indexed and index < previous):
                ordered = False
            previous = index
            indexed.append((index, key, val))
        else:
            others.append((key, val))

    if not indexed:
        return others
    if not ordered:
        indexed.sort(key=lambda item: item[0])
    return [(key, val) for _, key, val in indexed] + others


def _list_limit_exceeded_message(limit: int) -> str:
    return f"List limit exceeded: Only {limit} element{'' if limit == 1 else 's'} allowed in a list."


def _alloc_copy_shell(src: t.Any) -> t.Any:
    """Allocate an empty detached container shell matching ``src``'s merge/overflow kind."""
    if isinstance(src, OverflowDict):
        return src.__class__(max_index=src.max_index, named=src.named)
    if isinstance(src, ConflictDict):
        return ConflictDict(max_index=src.max_index)
    if isinstance(src, Mapping):
        return {}
    if isinstance(src, ConflictList):
        return ConflictList()
    return []


def _resolve_copy_value(
    root_val: t.Any,
    memo: t.Dict[int, t.Any],
    keepalive: t.List[t.Any],
    pending_mutables: t.List[t.Tuple[t.Any, t.Any]],
    budget: MergeBudget,
) -> t.Any:
    """Resolve a copied value iteratively, preserving tuples and cycles through mutable shells."""
    if isinstance(root_val, (Mapping, list)):
        obj_id: int = id(root_val)
        if obj_id in memo:
            budget.shared = True
        else:
            shell: t.Any = _alloc_copy_shell(root_val)
            memo[obj_id] = shell
            keepalive.append(root_val)
            pending_mutables.append((root_val, shell))
        return memo[obj_id]

    if not isinstance(root_val, tuple):
        return root_val

    root_id: int = id(root_val)
    if root_id in memo:
        budget.shared = True
        return memo[root_id]

    tuple_stack: t.List[t.Tuple[t.Tuple[t.Any, ...], bool]] = [(root_val, False)]
    while tuple_stack:
        cur_tuple, expanded = tuple_stack.pop()
        cur_id: int = id(cur_tuple)
        if cur_id in memo:
            budget.shared = True
            continue
        if expanded:
            budget.entries += len(cur_tuple)
            memo[cur_id] = tuple(
                memo[id(item)] if isinstance(item, (Mapping, list, tuple)) else item for item in cur_tuple
            )
            keepalive.append(cur_tuple)
            continue
        tuple_stack.append((cur_tuple, True))
        for item in cur_tuple:
            if isinstance(item, (Mapping, list)):
                item_id: int = id(item)
                if item_id in memo:
                    budget.shared = True
                else:
                    item_shell: t.Any = _alloc_copy_shell(item)
                    memo[item_id] = item_shell
                    keepalive.append(item)
                    pending_mutables.append((item, item_shell))
            elif isinstance(item, tuple):
                if id(item) in memo:
                    budget.shared = True
                else:
                    tuple_stack.append((item, False))

    return memo[root_id]


def _copy_input(mapping: t.Mapping[str, t.Any], budget: MergeBudget) -> t.Dict[str, t.Any]:
    """Iteratively copy structured caller input so ``merge`` and ``compact`` never mutate it.

    Copies every ``Mapping`` to a fresh ``dict`` (preserving ``OverflowDict``/``CommaOverflowDict``
    and ``ConflictDict`` metadata), every ``list`` to a fresh ``list`` (preserving ``ConflictList``),
    and every ``tuple`` to a fresh ``tuple`` with copied elements. Shared references and cycles
    (including cycles passing through tuples) are preserved; opaque objects are kept by reference.
    ``budget`` learns whether a container is met a second time and how many entries there are.
    """
    result: t.Dict[str, t.Any] = {}
    memo: t.Dict[int, t.Any] = {id(mapping): result}
    # Pin every memoized source container for the duration of the copy so lazy Mapping
    # implementations cannot have transient containers freed and their id() reused.
    keepalive: t.List[t.Any] = [mapping]
    pending_mutables: t.List[t.Tuple[t.Any, t.Any]] = [(mapping, result)]

    while pending_mutables:
        src, dst = pending_mutables.pop()
        if isinstance(src, Mapping):
            if isinstance(dst, (OverflowDict, ConflictDict)):
                for k, v in src.items():
                    dict.__setitem__(dst, k, _resolve_copy_value(v, memo, keepalive, pending_mutables, budget))
                if isinstance(dst, OverflowDict) and isinstance(src, OverflowDict):
                    dst.merge_generated_from(src)
            else:
                for k, v in src.items():
                    dst[k] = _resolve_copy_value(v, memo, keepalive, pending_mutables, budget)
        elif isinstance(src, list):
            for item in src:
                dst.append(_resolve_copy_value(item, memo, keepalive, pending_mutables, budget))
        budget.entries += len(dst)

    return result


def decode(
    value: t.Optional[t.Union[str, Mapping[str, t.Any]]],
    options: t.Optional[DecodeOptions] = None,
) -> t.Dict[str, t.Any]:
    """
    Decode a query string (or a pre-tokenized mapping) into a nested ``Dict[str, Any]``.

    Parameters
    ----------
    value:
        Either a raw query string (``str``) or an already-parsed mapping (``Mapping[str, Any]``).
        Passing a mapping is useful in tests or when a custom tokenizer is used upstream.
    options:
        ``DecodeOptions`` controlling delimiter, duplicates policy, list & depth limits, dot-notation, decoding charset, and more.

    Returns
    -------
    Dict[str, Any]
        A freshly-allocated mapping containing nested dicts/lists/values.

    Raises
    ------
    ValueError
        If ``value`` is neither ``str`` nor ``Mapping``, or when limits are violated under ``raise_on_limit_exceeded=True``.
        Also, whatever the options, when a container occurs in several places and merging and copying visit more than
        100,000 entries, or ten times the size of the input if that is more. A container occurs in several places when a
        mapping input holds it more than once, or a custom decoder returns one object for several values.

    Notes
    -----
    - Empty/falsey ``value`` returns an empty dict.
    - ``parse_lists`` is honored directly throughout decoding. ``list_limit`` is enforced while constructing and
      merging lists without changing the configured list-parsing mode.
    - Containers in mapping inputs and custom decoder values are copied before merging or compacting.
      The copy converts nested mappings and list subclasses to plain ``dict`` and ``list``, preserving the
      library's overflow and conflict markers and any shared references and cycles within the copy. A list or
      dictionary the decoder returned for several values is therefore one object in the result, so a later merge that
      writes into it shows in every place that holds it. A merge that turns a list into a dictionary affects only the
      key being merged into, and so does a further value for the same key, which is combined into a new list or
      dictionary.
    """
    obj: t.Dict[str, t.Any] = {}

    if not value:
        return obj

    if not isinstance(value, (str, Mapping)):
        raise ValueError("value must be a str or a Mapping[str, Any]")

    opts: DecodeOptions = options if options is not None else DecodeOptions()
    decode_from_string: bool = isinstance(value, str)
    str_value: str = t.cast(str, value) if decode_from_string else ""
    mapping_value: t.Mapping[str, t.Any] = t.cast(t.Mapping[str, t.Any], value) if not decode_from_string else {}

    # Only a custom decoder or a mapping input can put one container in several places, so only they have a budget for
    # the merge limit.
    budget: t.Optional[MergeBudget] = None
    temp_obj: t.Optional[t.Dict[str, t.Any]]
    if decode_from_string:
        default_decoder: t.Any = DecodeUtils.decode
        if getattr(opts.decoder, "__func__", None) is not getattr(default_decoder, "__func__", default_decoder):
            budget = MergeBudget()
        temp_obj = _parse_query_string_values(str_value, opts, budget)
    else:
        budget = MergeBudget()
        temp_obj = _copy_input(mapping_value, budget)
    if not temp_obj:
        return obj

    # Entries are counted against a limit only when the input holds a container in several places.
    counted: t.Optional[MergeBudget] = None
    if budget is not None and budget.shared:
        budget.allow_for(temp_obj.items(), split_commas=opts.comma and not decode_from_string)
        budget.check()  # what was copied while the query was read
        counted = budget

    structured_scan: StructuredKeyScan = (
        _scan_structured_keys(temp_obj, opts) if decode_from_string else StructuredKeyScan.empty()
    )
    if decode_from_string and not structured_scan.has_any_structured_syntax:
        return Utils.compact(temp_obj)

    # Track lists promoted to `SparseList` so aliases and cycles keep one list identity across merges and compaction.
    sparse_by_origin: t.Dict[int, SparseList] = {}

    # The copied mapping can also be a nested merge target if the input references its root.
    # For string queries, follow JS `Object.keys(tempObj)` order (array indices 0..2^32-2 ascending, then others).
    tokens = _js_ordered_items(temp_obj) if decode_from_string else list(temp_obj.items())
    for key, val in tokens:
        if (
            decode_from_string
            and key not in structured_scan.structured_keys
            and key not in structured_scan.structured_roots
        ):
            # Fast path for flat keys: direct assignment when safe.
            # If a structured key already materialized the same key, preserve
            # historical merge semantics instead of overwriting.
            if key in obj:
                obj = Utils.merge(  # type: ignore [assignment]
                    obj, {key: val}, opts, _own=True, _sparse_by_origin=sparse_by_origin, _budget=counted
                )
            else:
                obj[key] = val
            continue

        new_obj: t.Any = _parse_keys(
            key,
            val,
            opts,
            decode_from_string,
            parse_lists=opts.parse_lists,
            _sparse_by_origin=sparse_by_origin,
            _budget=counted,
            _made_leaf=counted is not None and key in counted.made,
        )

        if not obj and isinstance(new_obj, dict) and not isinstance(new_obj, (OverflowDict, ConflictDict)):
            obj = new_obj
            continue

        obj = Utils.merge(  # type: ignore [assignment]
            obj, new_obj, opts, _own=True, _sparse_by_origin=sparse_by_origin, _budget=counted
        )

    return Utils.compact(obj, _sparse_by_origin=sparse_by_origin)


# Alias for decode function
load = decode


def loads(value: t.Optional[str], options: t.Optional[DecodeOptions] = None) -> t.Dict[str, t.Any]:
    """
    Alias for ``decode``. Decodes a query string into a ``Dict[str, Any]``.

    Use ``decode`` if you want to pass a ``Dict[str, Any]``.
    """
    return decode(value, options)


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


# The lookahead reads the next entity, if one follows directly, without consuming it, so a high surrogate half can
# see whether a low half comes right after it.
_NUMERIC_ENTITY_RE: t.Pattern[str] = re.compile(r"&#([0-9]+);(?=(?:&#([0-9]+);)?)")

_REPLACEMENT_CHARACTER: str = "\ufffd"


def _parse_numeric_entity_code_point(digits_raw: str) -> t.Optional[int]:
    """Parse an ASCII decimal numeric entity into ``0..=0x10FFFF`` before ``int()`` conversion.

    More than seven digits (after leading zeros) is above ``0x10FFFF`` whatever the digits are, so the digit run is
    never converted: a 5,000-digit entity costs one comparison, not a big-integer parse.
    """
    digits: str = digits_raw.lstrip("0") or "0"
    if len(digits) > 7:
        return None
    code_point: int = int(digits, 10)
    return code_point if code_point <= 0x10FFFF else None


def _interpret_numeric_entities(value: str) -> str:
    """Convert HTML numeric entities (e.g., ``&#169;``) to their character equivalents.

    Only used when ``options.interpret_numeric_entities`` is True and the effective charset
    is Latin-1; matches ASCII digits ``[0-9]+`` and follows Node ``qs`` 6.17.2:

    - a code point in ``0..=0x10FFFF`` becomes that character (including astral ones such as ``&#128512;``),
    - a high surrogate half directly followed by a low surrogate half (``&#55357;&#56832;``, which older ``qs`` wrote
      for an astral character in ISO-8859-1 mode) becomes the one character they spell,
    - any other surrogate half (``&#55296;``..``&#57343;``) and any value above ``0x10FFFF``, however many digits it
      has, becomes ``U+FFFD``, as HTML does.
    """
    if "&#" not in value:
        return value

    skip_low_surrogate: t.List[bool] = [False]

    def replace(match: t.Match[str]) -> str:
        if skip_low_surrogate[0]:
            # the low half was consumed together with the high half before it
            skip_low_surrogate[0] = False
            return ""
        code_point: t.Optional[int] = _parse_numeric_entity_code_point(match.group(1))
        if code_point is None:
            return _REPLACEMENT_CHARACTER
        if 0xD800 <= code_point <= 0xDFFF:
            next_digits: t.Optional[str] = match.group(2)
            low: t.Optional[int] = _parse_numeric_entity_code_point(next_digits) if next_digits else None
            if code_point <= 0xDBFF and low is not None and 0xDC00 <= low <= 0xDFFF:
                skip_low_surrogate[0] = True
                return chr(0x10000 + ((code_point - 0xD800) << 10) + (low - 0xDC00))
            return _REPLACEMENT_CHARACTER
        return chr(code_point)

    return _NUMERIC_ENTITY_RE.sub(replace, value)


def _is_truthy_for_entity_interpretation(value: t.Any) -> bool:
    """Match JavaScript truthiness for numeric-entity interpretation (including ``NaN`` as falsy)."""
    return bool(value) and not (isinstance(value, float) and isnan(value))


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


def _split_parts(text: str, options: DecodeOptions, limit: t.Optional[int]) -> t.List[str]:
    """Split a query string at the delimiter, as far as ``parameter_limit`` asks for."""
    if limit is None:
        # Unlimited parameters: split fully
        if isinstance(options.delimiter, re.Pattern):
            return re.split(options.delimiter, text)
        return text.split(options.delimiter)
    if options.raise_on_limit_exceeded:
        # Split to at most limit+1 parts so we can detect overflow
        if isinstance(options.delimiter, re.Pattern):
            return re.split(options.delimiter, text, maxsplit=limit)
        return text.split(options.delimiter, limit)
    # Silent degrade: split fully, then take the first `limit` parts
    if isinstance(options.delimiter, re.Pattern):
        return re.split(options.delimiter, text)[:limit]
    return text.split(options.delimiter)[:limit]


def _parse_query_string_values(
    value: str, options: DecodeOptions, budget: t.Optional[MergeBudget] = None
) -> t.Dict[str, t.Any]:
    """Tokenize a raw query string into a flat ``Dict[str, Any]``.

    Responsibilities
    ----------------
    - Strip a leading '?' if ``ignore_query_prefix`` is True.
    - Normalize percent-encoded square brackets (``%5B/%5D``) (case-insensitive) so the key splitter can operate.
    - Split into parts using either a string delimiter or a regex delimiter.
    - Enforce ``parameter_limit`` (optionally raising).
    - Detect the UTF-8/Latin-1 charset via the ``utf8=…`` sentinel when enabled.
    - For each ``key=value`` pair:
        * Decode key/value via ``options.decoder`` (default: percent-decoding using the selected ``charset``).
          Keys are passed with ``kind=DecodeKind.KEY`` and values with ``kind=DecodeKind.VALUE``; a custom decoder
          may return the raw token or ``None``.
        * Apply comma-split list logic to values (handled here). Index-based list growth from bracket segments is applied later in ``_parse_object``. When ``list_limit < 0``, comma-split values always exceed the limit: they raise under ``raise_on_limit_exceeded=True`` and degrade to overflow dictionaries otherwise.
        * Interpret numeric entities for Latin-1 when requested.
        * Handle empty brackets ``[]`` as list markers (wrapping exactly once).
        * Merge duplicate keys according to ``duplicates`` policy.

    The output is a *flat* dict (keys are full key-path strings). Higher-level structure is constructed later by
    ``_parse_keys`` / ``_parse_object``.
    """
    obj: t.Dict[str, t.Any] = {}
    # the container `Utils.combine` returned for a key: nothing else references it, so it can grow in place
    combined: t.Dict[str, t.Any] = {}

    clean_str: str = value[1:] if options.ignore_query_prefix and value.startswith("?") else value
    raw_str: str = clean_str
    # Normalize %5B/%5D to literal brackets before splitting (case-insensitive).
    # Note: this operates on the entire query string (keys *and* values). That’s
    # intentional: it keeps the splitter simple, and value tokens are subsequently
    # passed through the scalar decoder, so this replacement is safe.
    clean_str = clean_str.replace("%5B", "[").replace("%5b", "[").replace("%5D", "]").replace("%5d", "]")

    # Compute an effective parameter limit (None means "no limit").
    limit: t.Optional[int] = None if isinf(options.parameter_limit) else options.parameter_limit  # type: ignore [assignment]

    # Guard against non-positive limits early for clearer errors.
    if limit is not None and limit <= 0:
        raise ValueError("Parameter limit must be a positive integer.")

    parts: t.List[str] = _split_parts(clean_str, options, limit)
    if limit is not None and options.raise_on_limit_exceeded and len(parts) > limit:
        raise ValueError(f"Parameter limit exceeded: Only {limit} parameter{'s' if limit != 1 else ''} allowed.")

    raw_parts: t.Optional[t.List[str]] = None  # the parts before `%5B`/`%5D` were replaced, split only when needed

    skip_index: int = -1  # Keep track of where the utf8 sentinel was found
    i: int

    charset: Charset = options.charset

    # Probe for `utf8=` charset sentinel and adjust decoding charset accordingly.
    if options.charset_sentinel:
        for i, _part in enumerate(parts):
            if _part.startswith("utf8="):
                # percent escapes are case-insensitive, so the sentinel matches in either hex case
                sentinel: str = _part.lower()
                if sentinel == _CHARSET_SENTINEL:
                    charset = Charset.UTF8
                elif sentinel == _ISO_SENTINEL:
                    charset = Charset.LATIN1
                skip_index = i
                break

    # Local, non-optional decoder reference for type-checkers
    default_decoder = DecodeUtils.decode
    decoder_fn: t.Callable[..., t.Optional[str]] = options.decoder or default_decoder
    # Classmethod lookups bind a new method object to the same underlying function.
    custom_decoder: bool = getattr(decoder_fn, "__func__", decoder_fn) is not getattr(
        default_decoder, "__func__", default_decoder
    )
    # Only a custom decoder can return containers, so only its values are watched for the merge limit.
    watched: t.Optional[MergeBudget] = budget if custom_decoder else None
    if watched is not None:
        watched.parts = parts
    duplicates: Duplicates = options.duplicates
    # The log orders the values of a key that is sent both plain and with `[]`. The library's own decoder cannot write
    # `[]` into a key unless the text holds it.
    log: t.Optional[t.List[t.Tuple[str, t.Any]]] = (
        []
        if duplicates == Duplicates.COMBINE and options.parse_lists and (custom_decoder or "[]" in clean_str)
        else None
    )
    has_bracket_key: bool = False
    has_pair: bool = False

    # Iterate over parts and decode each key/value pair.
    for i, part in enumerate(parts):
        if i == skip_index:
            continue

        if not part:
            continue
        # `]=` lets a bracket group contain `=` (`a[>=]=23`), but only a group that opens before the first `=`.
        equals_pos: int = part.find("=")
        bracket_equals_pos: int = part.find("]=")
        pos: int = equals_pos
        if bracket_equals_pos != -1 and bracket_equals_pos + 1 != equals_pos:
            if part.rfind("[", 0, equals_pos) != -1:
                pos = bracket_equals_pos + 1
            else:
                # No group opens before the first `=`: only a literal `]=` still ends the key after it.
                if raw_parts is None:
                    raw_parts = _split_parts(raw_str, options, limit)
                if len(raw_parts) != len(parts) or "]=" in raw_parts[i]:
                    pos = bracket_equals_pos + 1
        # `[]` belongs to the key, so anchor strictly at the key/value split point (the end of a bare key), not in values.
        key_end: int = len(part) if pos == -1 else pos
        bracket_array_assignment: bool = key_end > 1 and part[key_end - 2 : key_end] == "[]"

        # Decode key and value with a key-aware decoder; skip pairs whose key decodes to None
        split: bool = False  # whether the value was split at its commas
        raw_key: str = ""
        if pos == -1:
            key_decoded: t.Optional[str] = decoder_fn(part, charset, kind=DecodeKind.KEY)
            if key_decoded is None:
                continue
            key: str = key_decoded
            if not key:
                continue
            if options.decode_dot_in_keys and "%2e" in key:
                # these escapes are decoded case-insensitively later, so give each one a single spelling for `duplicates`
                key = key.replace("%2e", "%2E")
            val: t.Any = None if options.strict_null_handling else ""
        else:
            raw_key = part[:pos]
            key_decoded = decoder_fn(raw_key, charset, kind=DecodeKind.KEY)
            if key_decoded is None:
                continue
            key = key_decoded
            if not key:
                continue
            if options.decode_dot_in_keys and "%2e" in key:
                # these escapes are decoded case-insensitively later, so give each one a single spelling for `duplicates`
                key = key.replace("%2e", "%2E")
            current_len: int = (
                len(obj[key])
                if key in obj
                and isinstance(obj[key], (list, tuple))
                and (duplicates == Duplicates.COMBINE or bracket_array_assignment)
                else 0
            )
            parsed_value: t.Any = _parse_array_value(
                part[pos + 1 :],
                options,
                current_len,
            )
            if isinstance(parsed_value, (list, tuple)):
                split = True
                val = [decoder_fn(v, charset, kind=DecodeKind.VALUE) for v in parsed_value]
            else:
                val = decoder_fn(parsed_value, charset, kind=DecodeKind.VALUE)
            if watched is not None:
                if split:
                    watched.entries += len(val)
                for item in val if split else (val,):
                    # Most values are text, and testing each against an abstract type is slow.
                    if item.__class__ is not str and isinstance(item, CONTAINER_INPUT_TYPES):
                        watched.note(item)

        # Testing text runs nothing of the caller's, so it is left out when entities are not interpreted anyway.
        if (
            (type(val) is not str or options.interpret_numeric_entities)  # pylint: disable=unidiomatic-typecheck
            and _is_truthy_for_entity_interpretation(val)
            and options.interpret_numeric_entities
            and charset == Charset.LATIN1
        ):
            if isinstance(val, (list, tuple)):
                if watched is not None:
                    watched.charge(val)  # the list is copied
                val = [
                    (
                        _interpret_numeric_entities(item if isinstance(item, str) else str(item))
                        if _is_truthy_for_entity_interpretation(item)
                        else item
                    )
                    for item in val
                ]
            else:
                val = _interpret_numeric_entities(val if isinstance(val, str) else str(val))

        # Upstream parity: if key ends with "[]=", only wrap values that are already arrays
        # (typically produced by comma splitting), preserving list-of-lists semantics.
        if bracket_array_assignment and isinstance(val, (list, tuple)):
            val = [val]

        # Logged before soft comma-overflow promotion below, since later duplicates grow that object in place.
        if log is not None:
            log.append((key, val))

        if options.comma and isinstance(val, (list, tuple)) and len(val) > options.list_limit:
            if options.raise_on_limit_exceeded:
                raise ValueError(_list_limit_exceeded_message(options.list_limit))  # pragma: no cover - pre-split guard
            if watched is not None:
                watched.charge(val)
            val = CommaOverflowDict(
                {str(idx): item for idx, item in enumerate(val)},
                max_index=len(val) - 1,
            )

        existing: bool = key in obj
        if log is not None and not existing and not has_pair:
            if key.endswith("[]"):
                has_bracket_key = True
                has_pair = key[:-2] in obj
            elif has_bracket_key:
                has_pair = f"{key}[]" in obj
        part_duplicates: Duplicates = Duplicates.COMBINE if bracket_array_assignment else duplicates

        # Combine/overwrite according to the configured duplicates policy.
        if existing and part_duplicates == Duplicates.COMBINE:
            if watched is not None:
                # Both are copied into the combined list.
                watched.charge(obj[key])
                watched.charge(val)
            # The callback container graph is copied together after parsing.
            obj[key] = Utils.combine(
                obj[key],
                val,
                options,
                _copy_appended_values=False,
                _own=key in combined and obj[key] is combined[key],
            )
            combined[key] = obj[key]
        elif not existing or part_duplicates == Duplicates.LAST:
            obj[key] = val

    if has_pair and log is not None:
        _fold_bracket_spellings(obj, log, options, watched)

    if custom_decoder and any(isinstance(value, CONTAINER_INPUT_TYPES) for value in obj.values()):
        # Copy all callback containers together to preserve aliases and cycles across tokens.
        # What the copy holds includes lists made here, so only what it finds shared is kept.
        found: MergeBudget = MergeBudget()
        copied: t.Dict[str, t.Any] = _copy_input(obj, found)
        if watched is not None and (watched.shared or found.shared):
            watched.shared = True
            watched.record_made(obj)  # only a shared input is counted
        return copied
    return obj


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
