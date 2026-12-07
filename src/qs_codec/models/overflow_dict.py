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


class OverflowDict(_DictBase):
    """A mutable marker for list overflows when ``list_limit`` is exceeded."""

    _max_index: int
    _generated_indices: t.Optional[t.Set[int]]

    def __init__(
        self,
        *args: t.Any,
        max_index: t.Optional[int] = None,
        generated_indices: t.Optional[t.Set[int]] = None,
        **kwargs: t.Any,
    ) -> None:
        """Create an ``OverflowDict`` tracking ``_max_index`` and lazy generated-index provenance."""
        super().__init__(*args, **kwargs)
        if max_index is not None:
            self._max_index = max_index
        else:
            computed_max: int = -1
            for key, value in self.items():
                if not isinstance(value, Undefined):
                    idx: t.Optional[int] = parse_canonical_index(key)
                    if idx is not None and idx > computed_max:
                        computed_max = idx
            self._max_index = computed_max
        self._generated_indices = set(generated_indices) if generated_indices else None

    @property
    def max_index(self) -> int:
        """Return the highest tracked overflow numeric index."""
        return self._max_index

    @max_index.setter
    def max_index(self, value: int) -> None:
        """Update the highest tracked overflow numeric index."""
        self._max_index = value

    @property
    def generated_indices(self) -> t.Optional[t.Set[int]]:
        """Return the lazy set of generated indices above ``MAX_SAFE_ARRAY_INDEX``, or ``None``."""
        return self._generated_indices

    def set_generated_indices(self, indices: t.Optional[t.Set[int]]) -> None:
        """Replace tracked generated indices (normalizing empty sets to ``None``)."""
        self._generated_indices = set(indices) if indices else None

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

    def _prune_generated_key(self, key: t.Any) -> None:
        """Remove ``key`` from ``_generated_indices`` if tracked, using bounded decimal parsing."""
        if not self._generated_indices:
            return
        max_digits: int = len(str(self._max_index)) if self._max_index >= 0 else 1
        idx: t.Optional[int] = parse_bounded_decimal_index(key, max_digits)
        if idx is not None:
            self._generated_indices.discard(idx)
            if not self._generated_indices:
                self._generated_indices = None

    def mark_generated(self, idx: int) -> None:
        """Record a generated overflow index above ``MAX_SAFE_ARRAY_INDEX``."""
        if idx > MAX_SAFE_ARRAY_INDEX:
            if self._generated_indices is None:
                self._generated_indices = set()
            self._generated_indices.add(idx)

    def generated_index_for_key(self, key: t.Any) -> t.Optional[int]:
        """Return the generated index for ``key`` if present in provenance, else ``None``."""
        if not self._generated_indices:
            return None
        max_digits: int = len(str(self._max_index)) if self._max_index >= 0 else 1
        idx: t.Optional[int] = parse_bounded_decimal_index(key, max_digits)
        if idx is not None and idx in self._generated_indices:
            return idx
        return None

    def live_generated_indices(self) -> t.Optional[t.Set[int]]:
        """Return a fresh set of tracked generated indices currently present in this dict, or ``None``."""
        if not self._generated_indices:
            return None
        live: t.Set[int] = {idx for idx in self._generated_indices if str(idx) in self}
        return live if live else None

    def __setitem__(self, key: t.Any, value: t.Any) -> None:
        """Set item and advance ``_max_index`` when a canonical numeric key is stored."""
        super().__setitem__(key, value)
        if not isinstance(value, Undefined):
            idx: t.Optional[int] = parse_canonical_index(key)
            if idx is not None and idx > self._max_index:
                self._max_index = idx

    def __delitem__(self, key: t.Any) -> None:
        """Delete item and prune any matching generated-index provenance."""
        super().__delitem__(key)
        self._prune_generated_key(key)

    def pop(self, key: t.Any, default: t.Any = _POP_MISSING) -> t.Any:
        """Pop item and prune any matching generated-index provenance."""
        existed: bool = key in self
        if default is _POP_MISSING:
            result: t.Any = super().pop(key)
        else:
            result = super().pop(key, default)
        if existed:
            self._prune_generated_key(key)
        return result

    def popitem(self) -> t.Tuple[t.Any, t.Any]:
        """Pop the last item and prune any matching generated-index provenance."""
        key, value = super().popitem()
        self._prune_generated_key(key)
        return key, value

    def clear(self) -> None:
        """Clear all items and reset overflow provenance."""
        super().clear()
        self._max_index = -1
        self._generated_indices = None

    def update(self, *args: t.Any, **kwargs: t.Any) -> None:
        """Update mapping and advance ``_max_index`` for canonical numeric keys."""
        temp: t.Dict[t.Any, t.Any] = {}
        temp.update(*args, **kwargs)
        super().update(temp)
        for key, value in temp.items():
            if not isinstance(value, Undefined):
                idx: t.Optional[int] = parse_canonical_index(key)
                if idx is not None and idx > self._max_index:
                    self._max_index = idx

    def copy(self) -> "OverflowDict":
        """Return an ``OverflowDict`` copy preserving overflow metadata."""
        return self.__class__(
            super().copy(),
            max_index=self._max_index,
            generated_indices=self.live_generated_indices(),
        )

    def __copy__(self) -> "OverflowDict":
        """Return an ``OverflowDict`` copy preserving overflow metadata."""
        return self.copy()

    def __deepcopy__(self, memo: t.Dict[int, t.Any]) -> "OverflowDict":
        """Return an ``OverflowDict`` deepcopy preserving overflow metadata."""
        copied: OverflowDict = self.__class__(max_index=self._max_index)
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


class ConflictDict(_DictBase):
    """Internal dict marker for ``strict_merge`` conflicts carrying ``_max_index``."""

    _max_index: int

    def __init__(self, *args: t.Any, max_index: t.Optional[int] = None, **kwargs: t.Any) -> None:
        """Create a ``ConflictDict`` tracking the highest conflict numeric index."""
        super().__init__(*args, **kwargs)
        if max_index is not None:
            self._max_index = max_index
        else:
            computed_max: int = -1
            for key, value in self.items():
                if not isinstance(value, Undefined):
                    idx: t.Optional[int] = parse_canonical_index(key)
                    if idx is not None and idx > computed_max:
                        computed_max = idx
            self._max_index = computed_max

    @property
    def max_index(self) -> int:
        """Return the highest tracked conflict numeric index."""
        return self._max_index

    @max_index.setter
    def max_index(self, value: int) -> None:
        """Update the highest tracked conflict numeric index."""
        self._max_index = value

    def __setitem__(self, key: t.Any, value: t.Any) -> None:
        """Set item and advance ``_max_index`` for canonical numeric keys."""
        super().__setitem__(key, value)
        if not isinstance(value, Undefined):
            idx: t.Optional[int] = parse_canonical_index(key)
            if idx is not None and idx > self._max_index:
                self._max_index = idx

    def update(self, *args: t.Any, **kwargs: t.Any) -> None:
        """Update mapping and advance ``_max_index`` for canonical numeric keys."""
        temp: t.Dict[t.Any, t.Any] = {}
        temp.update(*args, **kwargs)
        super().update(temp)
        for key, value in temp.items():
            if not isinstance(value, Undefined):
                idx: t.Optional[int] = parse_canonical_index(key)
                if idx is not None and idx > self._max_index:
                    self._max_index = idx

    def copy(self) -> "ConflictDict":
        """Return a ``ConflictDict`` copy preserving ``_max_index``."""
        return ConflictDict(super().copy(), max_index=self._max_index)

    def __copy__(self) -> "ConflictDict":
        """Return a ``ConflictDict`` copy preserving ``_max_index``."""
        return self.copy()

    def __deepcopy__(self, memo: t.Dict[int, t.Any]) -> "ConflictDict":
        """Return a ``ConflictDict`` deepcopy preserving ``_max_index``."""
        copied: ConflictDict = ConflictDict(max_index=self._max_index)
        memo[id(self)] = copied
        for key, value in self.items():
            dict.__setitem__(copied, copy.deepcopy(key, memo), copy.deepcopy(value, memo))
        return copied
