"""The limit on what ``decode()`` merges and copies when its input holds a container in several places."""

import typing as t
from collections.abc import Mapping as ABCMapping

from ..models.undefined import Undefined

# Merging repeated references to one container may visit this many entries, or this many times the size of the input.
MAX_MERGED_ENTRIES: int = 100_000
MAX_MERGED_ENTRIES_FACTOR: int = 10
# Holes, and entries that are only walked through (in a dictionary, in a list decode() built, or in a list from the
# input that is not searched), count as this fraction.
_WALKED_PER_ENTRY: int = 100


def _elements(container: t.Any) -> t.Iterable[t.Any]:
    """Return the values of a container without running a method of its own.

    What the decoder returned may be readable only once, and decode still has to read it. A mapping that is not a
    ``dict`` can only be read through its methods, so it adds its length and nothing that is inside it.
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
    """Counts the entries one decode reads, copies and walks when its input holds a container in several places.

    An entry read from a container that is merged from, or copied into a new one, counts in full, and so does every
    entry of a list from the input that is searched. Making text of a container for numeric entities and the final
    compaction are not counted. The limit applies only when a container is ``shared``: met a second time, by identity,
    in the input or among the values a custom decoder returned.

    Merges inside each other can keep several copies of one container at a time. The entries of each copy after the
    first are added up apart, taken back when its merge is finished, and held to the same limit.

    The limit comes from the size of the input: the length of its top-level keys, the entries of each container the
    caller or the decoder gave, counted once, and the further elements of comma-separated values.
    """

    __slots__: t.Tuple[str, ...] = (
        "shared",
        "entries",
        "split",
        "limit",
        "parts",
        "_size",
        "_spent",
        "_copies",
        "_held",
        "_returned",
        "_unmeasured",
        "_measured",
        "_inputs",
    )

    def __init__(self) -> None:
        """Start with no shared container known and nothing counted."""
        self.shared: bool = False
        self.entries: int = 0  # of the containers of a mapping input
        self.split: int = 0  # the elements of the comma-separated values a custom decoder was given
        self.limit: int = MAX_MERGED_ENTRIES
        self.parts: t.Optional[t.Sequence[str]] = None  # the parts of a query string that a custom decoder reads
        self._size: t.Optional[int] = None  # the input size, without what the decoder returned
        self._spent: int = 0  # in hundredths of an entry
        self._copies: t.Dict[int, int] = {}  # how many unfinished merges keep a copy of a container, by identity
        self._held: int = 0  # the entries of those copies, the first of each container aside
        # The containers a custom decoder returned, and those inside them that have been measured, by identity.
        self._returned: t.Dict[int, t.Any] = {}
        self._unmeasured: t.List[t.Any] = []
        self._measured: int = 0
        self._inputs: t.Dict[int, t.Any] = {}  # the lists that came from the input, by identity

    def note(self, value: t.Any) -> None:
        """Record a container the decoder returned: the same one a second time is shared."""
        if id(value) in self._returned:
            self.shared = True
        else:
            self._returned[id(value)] = value  # kept, so that no later container gets its id
            self._unmeasured.append(value)

    def holds(self, value: t.Any) -> bool:
        """Say whether ``value`` is a container the decoder returned, rather than one built from its values."""
        return id(value) in self._returned

    def mark(self, value: t.Any) -> None:
        """Record a list that came from the input."""
        self._inputs[id(value)] = value

    def is_input(self, value: t.Any) -> bool:
        """Say whether ``value`` is a list that came from the input."""
        return id(value) in self._inputs

    def allow_for(self, items: t.Iterable[t.Tuple[t.Any, t.Any]], *, split_commas: bool) -> None:
        """Set the limit from the size of the input.

        ``items`` are the top-level pairs. Their keys count by length and, with ``split_commas``, a string value counts
        the further elements it is split into.
        """
        size: int = self.entries if self.parts is None else self.split
        for key, value in items:
            size += len(key) if isinstance(key, str) else 0
            if split_commas and isinstance(value, str):
                size += value.count(",")
        self._size = size
        self.limit = max(MAX_MERGED_ENTRIES, MAX_MERGED_ENTRIES_FACTOR * size)

    def spend(self, container: t.Any) -> None:
        """Count a container that is merged from or copied."""
        holes: int = 0
        # Only a list decode() built can hold many holes that cost nothing. One that was given counts in full.
        if isinstance(container, list) and not (self.is_input(container) or self.holds(container)):
            holes = sum(1 for item in _elements(container) if isinstance(item, Undefined))
        self._add((1 + len(container) - holes) * _WALKED_PER_ENTRY + holes)

    def walk(self, container: t.Any, *, searched: bool = True) -> None:
        """Count a walk through a container that is merged into. A list from the input counts in full if ``searched``."""
        self._add(len(container) * (_WALKED_PER_ENTRY if searched and id(container) in self._inputs else 1))

    def hold(self, *containers: t.Any) -> t.List[t.Tuple[int, int]]:
        """Record the copies a merge keeps until it is finished, and return what ``release`` takes.

        A container that holds itself can be merged again inside its own merge, at every level of a deep input. Its
        first copy is no larger than itself. Every further one that is kept at the same time counts, holes included.
        A mapping that is merged from needs no record: each copy of it is counted whole by ``spend``.
        """
        held: t.List[t.Tuple[int, int]] = []
        for container in containers:
            key: int = id(container)
            copies: int = self._copies.get(key, 0)
            self._copies[key] = copies + 1
            held.append((key, len(container) if copies else 0))
            self._held += held[-1][1]
        self.check()
        return held

    def release(self, held: t.Iterable[t.Tuple[int, int]]) -> None:
        """Forget the copies of a merge that is finished."""
        for key, size in held:
            self._held -= size
            self._copies[key] -= 1
            if not self._copies[key]:
                del self._copies[key]

    def _add(self, walked: int) -> None:
        self._spent += walked
        self.check()

    def check(self) -> None:
        """Raise if a container is shared and more has been counted than the input allows."""
        if not self.shared or max(self._spent, self._held * _WALKED_PER_ENTRY) <= self.limit * _WALKED_PER_ENTRY:
            return
        size: t.Optional[int] = self._size
        if size is None:  # the query is still being read
            size = self.split + sum(map(_key_bound, self.parts or ()))
        self.limit = max(MAX_MERGED_ENTRIES, MAX_MERGED_ENTRIES_FACTOR * (size + self._measure_returned()))
        if max(self._spent, self._held * _WALKED_PER_ENTRY) > self.limit * _WALKED_PER_ENTRY:
            raise ValueError(
                f"Merge limit exceeded: Only {self.limit} entries may be merged when a container is used in several places."
            )

    def _measure_returned(self) -> int:
        """Return the entries of the containers the decoder returned, those inside them included, each counted once."""
        while self._unmeasured:
            container: t.Any = self._unmeasured.pop()
            self._measured += len(container)
            for item in _elements(container):
                if isinstance(item, (ABCMapping, list, tuple)) and id(item) not in self._returned:
                    self._returned[id(item)] = item
                    self._unmeasured.append(item)
        return self._measured
