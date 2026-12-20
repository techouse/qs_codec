"""Overflow and conflict marker containers for list limit and strict-merge handling.

Canonical Numeric Index Domain (Decision D9)
--------------------------------------------
Canonical bracket, overflow, and conflict indices are strictly non-negative ASCII
decimal strings without leading zeros in ``0..=MAX_SAFE_ARRAY_INDEX``
(``0..=2^53 - 1``, i.e., ``9_007_199_254_740_991``):

- **Why ``2^53 - 1``?** JavaScript ``Number`` loses unit precision at ``2^53``
  (``9007199254740992 + 1 === 9007199254740992``), causing upstream Node ``qs``
  to silently overwrite index ``2^53`` on overflow append/shift. Capping canonical
  parsing at ``2^53 - 1`` aligns all sibling ports (``qs_rust``, ``qs-kotlin``,
  ``qs.dart``, ``qs.py``) on the exact lossless IEEE-754 integer domain while
  keeping numeric-looking keys ``>= 2^53`` as ordinary dictionary string keys.
- **Bounded parsing:** :func:`parse_canonical_index` checks string type, ASCII
  digits, and length ``<= 16`` before calling :func:`int`, and
  :func:`parse_bounded_decimal_index` bounds digit width to the active overflow
  ``max_index`` width so arbitrarily long digit keys (e.g., 4,300+ digits) never
  trigger Python 3.11+ ``int`` string-conversion digit limits.
- **Generated-index provenance & monotonic shifting:** Overflow appends and
  scalar-first shifts skip any occupied explicit string key without overwriting
  user data and lazily record generated indices ``> MAX_SAFE_ARRAY_INDEX`` in
  ``OverflowDict._generated_indices`` (pruned on key removal and clearing via
  ``__delitem__``, ``pop``, ``popitem``, and ``clear``) so subsequent shifts
  move generated slots monotonically while leaving explicit keys untouched.
"""

from __future__ import annotations

import copy
import typing as t

from ..constants.decode_constants import MAX_SAFE_ARRAY_INDEX
from .undefined import Undefined

# Subscripted at type-check time only; subclassing `t.Dict[...]`/`t.List[...]` would add `Generic` to the MRO on 3.8.
if t.TYPE_CHECKING:  # pragma: no cover - type-checking only
    _DictBase = t.Dict[t.Any, t.Any]
    _ListBase = t.List[t.Any]
else:
    _DictBase = dict
    _ListBase = list

_MAX_SAFE_ARRAY_INDEX_DIGITS: int = 16
_POP_MISSING: t.Any = object()


def parse_canonical_index(key: t.Any) -> t.Optional[int]:
    """Parse a canonical ASCII non-negative decimal index in ``0..=MAX_SAFE_ARRAY_INDEX``.

    Validates string type, digit length (``<= 16``), ASCII digits, and absence of leading zeros
    *before* calling :func:`int` so arbitrarily long digit strings never hit Python 3.11+'s
    ``int`` string-conversion digit limit.
    """
    if not isinstance(key, str) or not key:
        return None
    if key == "0":
        return 0
    if len(key) > _MAX_SAFE_ARRAY_INDEX_DIGITS or key[0] == "0" or not key.isascii() or not key.isdigit():
        return None
    idx: int = int(key, 10)
    return idx if idx <= MAX_SAFE_ARRAY_INDEX else None


def parse_bounded_decimal_index(key: t.Any, max_digits: int) -> t.Optional[int]:
    """Parse a canonical ASCII non-negative decimal integer with at most ``max_digits`` digits.

    Used for bounded lookups against :attr:`OverflowDict._generated_indices` without converting
    oversized explicit numeric-looking string keys via :func:`int`.
    """
    if not isinstance(key, str) or not key:
        return None
    if key == "0":
        return 0
    if len(key) > max_digits or key[0] == "0" or not key.isascii() or not key.isdigit():
        return None
    return int(key, 10)


_IndexedDictT = t.TypeVar("_IndexedDictT", bound="_IndexedDict")


class _IndexedDict(_DictBase):
    """Track the highest canonical index across ordinary dictionary writes."""

    # Pickle can populate the dictionary before it restores instance attributes.
    _max_index: t.Optional[int] = None

    def __init__(self, *args: t.Any, max_index: t.Optional[int] = None, **kwargs: t.Any) -> None:
        """Initialize the cursor from the entries unless supplied by the caller."""
        super().__init__(*args, **kwargs)
        self._max_index = self._find_max_index() if max_index is None else max_index

    def _find_max_index(self) -> int:
        highest = -1
        for key, value in self.items():
            if not isinstance(value, Undefined):
                index = parse_canonical_index(key)
                if index is not None and index > highest:
                    highest = index
        return highest

    @property
    def max_index(self) -> int:
        """Return the highest tracked numeric index."""
        if self._max_index is None:
            self._max_index = self._find_max_index()
        return self._max_index

    @max_index.setter
    def max_index(self, value: int) -> None:
        self._max_index = value

    def _track_index(self, key: t.Any, value: t.Any) -> None:
        if not isinstance(value, Undefined):
            index = parse_canonical_index(key)
            if index is not None and index > self.max_index:
                self._max_index = index

    def __setitem__(self, key: t.Any, value: t.Any) -> None:
        """Set an entry and track its index."""
        super().__setitem__(key, value)
        self._track_index(key, value)

    def setdefault(self, key: t.Any, default: t.Any = None, /) -> t.Any:
        """Set a missing entry and track its index."""
        value = super().setdefault(key, default)
        self._track_index(key, value)
        return value

    def update(self, other: t.Any = (), /, **kwargs: t.Any) -> None:
        """Apply entries and track their indices as they are read."""
        try:
            keys = other.keys
        except AttributeError:
            for key, value in other:
                self[key] = value
        else:
            for key in keys():
                self[key] = other[key]
        for key, value in kwargs.items():
            self[key] = value

    def clear(self) -> None:
        """Clear all entries and reset the numeric cursor."""
        super().clear()
        self._max_index = -1

    # Like dict.update(), |= accepts mappings and iterables of pairs. Mypy cannot
    # compare this signature with the inherited overloads of dict.__or__.
    def __ior__(self: _IndexedDictT, other: t.Any, /) -> _IndexedDictT:  # type: ignore[misc]
        """Update the entries in place and return this mapping."""
        self.update(other)
        return self


class OverflowDict(_IndexedDict):
    """A mutable marker for list overflows when the configured limit is exceeded."""

    # Older pickles have no generated-index metadata.
    _generated_indices: t.Optional[t.Set[int]] = None
    _generated_keys: t.Optional[t.Dict[str, int]] = None

    # An overflow mapping that holds a named key, or began as a plain mapping, is an object past the limit and no
    # longer stands in for a list, so a list merged into it merges key by key instead of being appended.
    _named: bool = False

    def __init__(
        self,
        *args: t.Any,
        max_index: t.Optional[int] = None,
        generated_indices: t.Optional[t.Set[int]] = None,
        named: bool = False,
        **kwargs: t.Any,
    ) -> None:
        """Create a mapping with a numeric cursor and optional generated indices."""
        super().__init__(*args, max_index=max_index, **kwargs)
        self._generated_indices = set(generated_indices) if generated_indices else None
        self._generated_keys = None
        self._named = named

    @property
    def named(self) -> bool:
        """Return whether this mapping holds a named key or began as an object, not as a stand-in for a list."""
        return self._named

    @named.setter
    def named(self, value: bool) -> None:
        self._named = value

    @property
    def generated_indices(self) -> t.Optional[t.Set[int]]:
        """Return the lazy set of generated indices above ``MAX_SAFE_ARRAY_INDEX``, or ``None``."""
        return self._generated_indices

    def set_generated_indices(self, indices: t.Optional[t.Set[int]]) -> None:
        """Replace tracked generated indices (normalizing empty sets to ``None``)."""
        self._generated_indices = set(indices) if indices else None
        self._generated_keys = None

    def _ensure_generated_keys(self) -> t.Dict[str, int]:
        """Lazily build and cache the exact-spelling lookup for non-built-in-``str`` equality checks."""
        if self._generated_keys is None:
            self._generated_keys = {str(idx): idx for idx in self._generated_indices or ()}
        return self._generated_keys

    def merge_generated_from(self, source: "OverflowDict") -> None:
        """Union live generated indices from ``source`` that are present in this dict."""
        source_live: t.Optional[t.Set[int]] = source.live_generated_indices()
        if not source_live:
            return
        present: t.Set[int] = {idx for idx in source_live if str(idx) in self}
        if not present:
            return
        if self._generated_indices is None:
            self._generated_indices = present
        else:
            self._generated_indices.update(present)
        if self._generated_keys is not None:
            for idx in present:
                self._generated_keys[str(idx)] = idx

    def mark_explicit(self, key: t.Any) -> None:
        """Stop treating ``key`` as a generated slot."""
        if not self._generated_indices:
            return
        idx: t.Optional[int]
        if type(key) is str:  # pylint: disable=unidiomatic-typecheck
            max_digits: int = len(str(max(self.max_index, 0)))
            idx = parse_bounded_decimal_index(key, max_digits)
        else:
            idx = self._ensure_generated_keys().get(key)
        if idx is not None and idx in self._generated_indices:
            self._generated_indices.discard(idx)
            if self._generated_keys is not None:
                self._generated_keys.pop(str(idx), None)
            if not self._generated_indices:
                self._generated_indices = None
                self._generated_keys = None

    def mark_generated(self, idx: int) -> None:
        """Record a generated overflow index above ``MAX_SAFE_ARRAY_INDEX``."""
        if idx > MAX_SAFE_ARRAY_INDEX:
            if self._generated_indices is None:
                self._generated_indices = set()
            self._generated_indices.add(idx)
            if self._generated_keys is not None:
                self._generated_keys[str(idx)] = idx

    def generated_index_for_key(self, key: t.Any) -> t.Optional[int]:
        """Return the generated index for ``key`` if present in provenance by dict equality, else ``None``."""
        slot: t.Optional[t.Tuple[int, str]] = self.generated_slot_for_key(key)
        return slot[0] if slot is not None else None

    def overflow_index_for_key(self, key: t.Any) -> t.Optional[int]:
        """Return the canonical or generated overflow index for ``key``.

        Built-in ``str`` keys take the bounded canonical parser fast path first. Subclasses and non-``str``
        keys resolve live generated provenance by dict equality before falling back to canonical parsing,
        and a subclass only counts as canonical when it equals its own canonical spelling.
        """
        if type(key) is str:  # pylint: disable=unidiomatic-typecheck
            idx: t.Optional[int] = parse_canonical_index(key)
            return idx if idx is not None else self.generated_index_for_key(key)
        gen_idx: t.Optional[int] = self.generated_index_for_key(key)
        if gen_idx is not None:
            return gen_idx
        idx = parse_canonical_index(key)
        if idx is not None and key == str(idx):
            return idx
        return None

    def generated_slot_for_key(self, key: t.Any) -> t.Optional[t.Tuple[int, str]]:
        """Return ``(idx, stored_str_key)`` if ``key`` matches a generated slot by dict equality."""
        if not self._generated_indices:
            return None
        if type(key) is str:  # pylint: disable=unidiomatic-typecheck
            max_digits: int = len(str(max(self.max_index, 0)))
            idx: t.Optional[int] = parse_bounded_decimal_index(key, max_digits)
            if idx is not None and idx in self._generated_indices:
                return idx, key
            return None
        matched: t.Optional[int] = self._ensure_generated_keys().get(key)
        if matched is None:
            return None
        return matched, str(matched)

    def live_generated_indices(self) -> t.Optional[t.Set[int]]:
        """Return a fresh set of tracked generated indices currently present in this dict, or ``None``."""
        if not self._generated_indices:
            return None
        live: t.Set[int] = {idx for idx in self._generated_indices if str(idx) in self}
        return live if live else None

    def __delitem__(self, key: t.Any) -> None:
        """Delete item and prune any matching generated-index provenance."""
        super().__delitem__(key)
        self.mark_explicit(key)

    def pop(self, key: t.Any, default: t.Any = _POP_MISSING) -> t.Any:
        """Pop item and prune any matching generated-index provenance."""
        existed: bool = key in self
        if default is _POP_MISSING:
            result: t.Any = super().pop(key)
        else:
            result = super().pop(key, default)
        if existed:
            self.mark_explicit(key)
        return result

    def popitem(self) -> t.Tuple[t.Any, t.Any]:
        """Pop the last item and prune any matching generated-index provenance."""
        key, value = super().popitem()
        self.mark_explicit(key)
        return key, value

    def clear(self) -> None:
        """Clear all items and reset overflow provenance."""
        super().clear()
        self._generated_indices = None
        self._generated_keys = None

    def copy(self) -> "OverflowDict":
        """Return an ``OverflowDict`` copy preserving overflow metadata."""
        return self.__class__(
            super().copy(),
            max_index=self.max_index,
            generated_indices=self.live_generated_indices(),
            named=self._named,
        )

    def __copy__(self) -> "OverflowDict":
        """Return an ``OverflowDict`` copy preserving overflow metadata."""
        return self.copy()

    def __deepcopy__(self, memo: t.Dict[int, t.Any]) -> "OverflowDict":
        """Return an ``OverflowDict`` deepcopy preserving overflow metadata."""
        copied: OverflowDict = self.__class__(max_index=self.max_index, named=self._named)
        memo[id(self)] = copied
        for key, value in self.items():
            dict.__setitem__(copied, copy.deepcopy(key, memo), copy.deepcopy(value, memo))
        live: t.Optional[t.Set[int]] = self.live_generated_indices()
        if live:
            copied.set_generated_indices({idx for idx in live if str(idx) in copied})
        return copied


class CommaOverflowDict(OverflowDict):
    """Overflow marker for comma-split values that exceeded ``list_limit``."""


class ConflictList(_ListBase):
    """Internal list marker produced by an object-first ``strict_merge`` conflict wrap."""

    def copy(self) -> "ConflictList":
        """Return a ``ConflictList`` copy preserving the conflict marker."""
        return ConflictList(super().copy())

    def __copy__(self) -> "ConflictList":
        """Return a ``ConflictList`` copy preserving the conflict marker."""
        return self.copy()


class ConflictDict(_IndexedDict):
    """Internal dict marker for strict-merge conflicts with a numeric cursor."""

    def copy(self) -> "ConflictDict":
        """Return a ``ConflictDict`` copy preserving ``_max_index``."""
        return ConflictDict(super().copy(), max_index=self.max_index)

    def __copy__(self) -> "ConflictDict":
        """Return a ``ConflictDict`` copy preserving ``_max_index``."""
        return self.copy()

    def __deepcopy__(self, memo: t.Dict[int, t.Any]) -> "ConflictDict":
        """Return a ``ConflictDict`` deepcopy preserving ``_max_index``."""
        copied: ConflictDict = ConflictDict(max_index=self.max_index)
        memo[id(self)] = copied
        for key, value in self.items():
            dict.__setitem__(copied, copy.deepcopy(key, memo), copy.deepcopy(value, memo))
        return copied
