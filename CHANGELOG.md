## 2.0.0

Aligns `qs-codec` decode and encode behavior with Node `qs` `6.17.2`. This is a major release because `ListFormat.COMMA` wire output and per-item custom `encoder` callbacks, ISO-8859-1 parenthesis/astral encoding, numeric-entity `U+FFFD` replacement, `allow_dots` `a.[b]` parsing, and several merge, falsy-collision, shared-mapping, and root-ordering decode shapes change observably to match Node `qs` `6.17.2`. It also takes in upstream `0ca5fa89`, made after `6.17.2`, which keeps input order when plain and `[]` values share a key. Apart from that parity work, the default encoder now writes a `date`, a `UUID` and the like as text, where `1.7.1` mostly wrote them as empty, and `encode` writes top-level keys that are not a `str`, which `1.7.1` left out.

* [BREAKING] `ListFormat.COMMA` encodes each item on its own and writes the separator as a literal comma, as Node `qs` `6.17.2` does: `{'a': ['b', 'c']}` is `a=b,c` instead of `a=b%2Cc`, and `{'a': ['c,d', 'e']}` is `a=c%2Cd,e`; this applies to every `format`, to both charsets, to custom `encoder`s (which now receive each non-`None` item rather than the joined text, and the key unless `encode_values_only=True`) and with or without `encode_values_only`
* [BREAKING] encode `(` and `)` as `%28`/`%29` in ISO-8859-1 mode in every `format` (`Format.RFC1738` used to leave them bare), write a character above `U+FFFF` as one numeric entity of its code point (`😀` is `%26%23128512%3B`, not two surrogate-half entities), and write a lone surrogate as `U+FFFD`
* [BREAKING] decode a numeric entity above `U+10FFFF` (`&#1114112;`, or any run of digits that large) and a lone surrogate half (`&#55357;` on its own, `0xD800`..`0xDFFF`) to `U+FFFD` instead of leaving the entity literal; a high half directly followed by a low half still combines into one character, and parsing stays bounded
* [BREAKING] `allow_dots`: a dot directly before a bracket group stays in the key (`a.[b]=x` is `{'a.': {'b': 'x'}}`, not `{'a': {'b': 'x'}}`), as in Node `qs` `6.17.2`
* [BREAKING] merging and root ordering: falsy values (`''`, `0`, `False`, `None` from `strict_null_handling`) that meet an existing value are kept (`m[a]=1&m=` is `{'m': [{'a': '1'}, '']}`; with `strict_merge=False` a falsy scalar still leaves a mapping alone), oversized comma groups and `[]` values append flatly to overflow mappings while indices past `list_limit` keep their key (`a=y&a[21]=x` is `{'a': {'0': 'y', '21': 'x'}}`), string root keys are visited in JavaScript `Object.keys` array-index order (`0..2^32 - 2` ascending, then insertion order) while keeping root overflow maps named (`[]=x&0=y` → `{'0': ['y', 'x']}`), and merging a list into a shared mapping updates the copied dictionary in place
* [BREAKING] the default encoder writes a value of a type it has no rule for, such as a `date`, a `UUID` or a path, as its `str()` if its class defines a `__str__` of its own, in every list format and also with `encode_values_only`; `1.7.1` wrote it as empty, except for an item of a `ListFormat.COMMA` list without `encode_values_only`. Without a `__str__` of its own such a value is empty, as a `set`, a generator or a plain object is
* [BREAKING] `encode` writes a top-level key that is not a `str` with the text a nested key of its type gets, in the order of the mapping, where `1.7.1` left it out: `{1: 'a', 'z': 'b'}` is `1=a&z=b` instead of `z=b`. Numbers are written as Node `qs` writes them; a `None` and a `True` key are `None` and `True`, not `null` and `true`. The value under such a key is now encoded, so it reaches `filter`, `encoder` and `serialize_date`, and can raise for a circular reference or `max_depth`. A sequence `filter` selects the key by an equal entry, and an `int` entry now also selects an item of a root list
* [FIX] `ListFormat.COMMA`: a list of only `''` is the empty string (`a=`), not `None` (it used to write a bare `a` with `strict_null_handling`, or nothing); `['', '']` is `a=,`
* [FIX] `ListFormat.COMMA`: a `dict` or other mapping without a `__str__` of its own inside the list is written as an empty item when encoding (it used to be written as its Python `repr` unless `encode_values_only` was set); with `encode=False` it is still the `repr`, and JavaScript writes `[object Object]`
* [FIX] `ListFormat.COMMA`: an item with no `__str__` of its own, such as a `set`, a generator or a plain object, and a `bytearray` are written as empty instead of their `repr()`, and `bytes` are read as UTF-8 instead of being written as `b'…'`, all as `encode_values_only` already did. `encode=False` still writes `str()` of each of these
* [FIX] `ListFormat.COMMA`: a `list` nested in a comma list is joined into one item (`[[1, 2], 3]` is `a=1%2C2,3`, and `a=1,2,3` with `encode=False`) instead of being written with Python's `list` repr, a `datetime` inside it is written with `serialize_date`, and custom `encoder`s receive nested lists as lists, with their dates already serialized
* [FIX] `decode` of a mapping: a comma-split value past `list_limit` becomes an overflow mapping, as it does for a query string (`{'a': 'y,z'}` with `list_limit=1`)
* [FIX] `strict_merge`: a conflict that starts with a scalar (`a=p&a[z]=o`) is tracked like one that starts with an object, so later conflicts on that key append to it (`a=p&a[z]=o&a[y]=q&[a]=r` is `{'a': {'0': 'p', '1': {'z': 'o'}, '2': 'r', 'y': 'q'}}`), and `[]` snapshots drop conflict markers
* [FIX] count only elements, not holes, against `list_limit` when a scalar meets a sparse list (`a=s&a[1]=x` with `list_limit=2` is `['s', 'x']`, and no longer raises under `raise_on_limit_exceeded`)
* [PERF] decoding no longer does work proportional to the size of the result for every key it merges: duplicate keys, `a[]=` pushes, ascending, descending and sparse `a[i]=` indices, distinct keys under one parent, and scalars merged into one mapping with `strict_merge=False` all grow roughly linearly with the input, where the cost used to be quadratic (16,000 duplicates of one key took seconds; 16,000 indexed entries took tens of seconds). A list written by index holds only its filled positions while it is decoded, so a large index costs no more than a small one: `a[900000]=x` used to allocate 900,001 slots and delete the holes one at a time
* [FIX] `charset_sentinel`: recognize the `utf8` sentinel when its percent escapes are lower-case (`utf8=%e2%9c%93`, `utf8=%26%2310003%3b`)
* [FIX] split a `key=value` pair at the first `=` when encoded brackets come after it (`q=%5B1%5D=2` is `{'q': '[1]=2'}`, not `{'q=': ['2']}`); a bracket group that opens before the first `=` (`a[>=]=23`), or a later literal `]=` (`a=b]=c` → `{'a=b]': 'c'}`), still determines the split point
* [FIX] a bare `[]` key with no `=` always combines, whatever `duplicates` is (`b[]=1&b[]` is `{'b': ['1', '']}`)
* [FIX] `duplicates`: keys that differ only in the hex case of a `%2e`/`%2E` that `decode_dot_in_keys` decodes are the same key
* [FIX] `encode`: skip `None` and `Undefined` entries inside sequence `filter`s below the top level as well as at the root (upstream `893c6ace`)
* [FIX] `decode`: keep input order when plain and `[]` values share a key under `duplicates=Duplicates.COMBINE` and `parse_lists=True` (upstream Node `qs` `0ca5fa89`, supplementing `6.17.2`): for example `a[]=x&a=y&a[]=z` and `a=x&a[]=y&a=z` now decode to `{'a': ['x', 'y', 'z']}` (and past `list_limit=1`, `{'a': {'0': 'x', '1': 'y', '2': 'z'}}`), without mutating caller-supplied lists returned by a custom decoder. The `6.17.2` release itself returns `{'a': ['1', '3', '2']}` for `a=1&a[]=2&a=3`, as `1.7.1` did
* [FIX] `decode`: `Undefined` no longer leaks from tuples in a mapping input or from a custom `decoder`
* [FIX] `decode`: `ignore_query_prefix=True` strips only a single leading `?`, leaving `?` inside keys and values intact (`a=1?2` is `{'a': '1?2'}` and `a?b=1` is `{'a?b': '1'}` instead of dropping the first `?` anywhere in the string)
* [CHORE] pin Node `qs` comparison fixture to `6.17.2` and add structural scaling guards (`pytest -m scaling`, run by CI in its own job) and cross-port regression coverage

### Migration Guide (`1.x` → `2.0.0`)

- **Comma lists on the wire.** `ListFormat.COMMA` no longer writes `%2C` between items. A consumer that splits on the literal `%2C` must split on `,` instead (then percent-decode each item); `decode(..., DecodeOptions(comma=True))` already does that. There is no switch to keep the old output. If you need it, join the items yourself and encode the `str`.
- **Custom encoders with comma lists.** A custom `encoder` is called once per non-`None` item (and once for the key unless `encode_values_only=True`), not once with the joined text; `None` items emit an empty slot without calling the encoder. It is given each non-`None` item as it is, so a list nested in the comma list arrives as that list (with its dates already serialized), not as text; only the built-in encoder joins it.
- **Dates, UUIDs and other values.** A value of a type the default encoder has no rule for is now written as its `str()` everywhere, if its class defines `__str__`; `1.7.1` wrote it as empty, except in a comma list without `encode_values_only`. If you relied on the empty value, convert or drop such values with a `filter` or a custom `encoder` (a `filter` is not called for the items of a comma list, an `encoder` is). In a comma list without `encode_values_only` the reverse happens too: an item whose class has only a `__repr__`, such as a dataclass, a `complex` or a `set`, was written as that text and is now empty.
- **Keys that are not `str`.** A top-level key such as `1` or `None`, which `1.7.1` left out of the output, is now written. If you relied on that, remove such keys before encoding: `{k: v for k, v in data.items() if isinstance(k, str)}`.
- **ISO-8859-1.** Output for characters above `U+FFFF` changes from two surrogate-half entities to one entity (`%26%2355357%3B%26%2356832%3B` becomes `%26%23128512%3B`); the decoder still reads both.
- **Numeric entities.** `interpret_numeric_entities` (which applies only when the effective charset is ISO-8859-1) now turns an entity above `U+10FFFF` or a lone surrogate half into `U+FFFD`; it used to leave the `&#…;` text in the value. Test for `'\ufffd'` if you relied on seeing the entity.
- **Keys with `=`.** `a=%5B1%5D=2`-style input now keeps the encoded brackets in the value. A pair whose key really has `]=` after a `[` opened before the first `=` is unchanged.
- **Merging past `list_limit`.** Results that used to nest (`a=x&a=y,z` with a small `list_limit`, `a=1,2,3&a[]=4`) now stay one flat overflow mapping, and an index past the limit keeps its key (`a=y&a[21]=x` has `'21'`, not `'22'`). Code that read the nested form must read the flat one.
- **Falsy values that collide.** `m[a]=1&m=` is now a list holding the object and `''` rather than just the object. Use `strict_merge=False` to keep the 1.x behaviour for mappings.
- **`allow_dots` and `a.[b]`.** The dot stays in the key (`'a.'`), so `{'a': {'b': …}}` becomes `{'a.': {'b': …}}`.
- **Shared mappings merged with lists.** In mapping-input `decode`, merging a list into a shared dictionary (e.g. `{'c': d, 'b': d, '[c]': ['x']}`) now updates the copied dictionary in place just like dict-into-dict merges and Node `qs`, keeping `result['c'] is result['b']` consistent regardless of list indices. Caller inputs are still copied and never mutated.
- **Root numeric-key collisions.** String-input `decode` now processes root keys in JavaScript `Object.keys` array-index order (`0..2^32 - 2` ascending, then insertion order), so colliding inputs such as `[]=x&0=y` and `[0]=x&0=y` decode to `{'0': ['y', 'x']}` (matching Node `qs` `6.17.2`) rather than `{'0': ['x', 'y']}`.
- **Plain and `[]` values of one key.** They now keep input order: `a=1&a[]=2&a=3` is `{'a': ['1', '2', '3']}`, where `1.7.1` and Node `qs` `6.17.2` return `1, 3, 2`.

## 1.7.2

* [FIX] `decode` raises `ValueError` when a container occurs in several places and merging, copying and scanning visit too many entries (more than 100,000, or ten times the size of the input if that is more), whatever `raise_on_limit_exceeded` says; only a mapping input or a custom `decoder` that holds or returns one object in several places can reach this

## 1.7.1

* [FIX] write `float` values like JavaScript `String(x)`, as Node `qs` does: `1e20` as `100000000000000000000`, `1e-6` as `0.000001`, `1e21` as `1e+21`, `1e-7` as `1e-7`, `2.0` as `2`, `-0.0` as `0`, and `nan`/`inf` as `NaN`/`Infinity`; this applies to values, comma lists and nested keys
* [FIX] write `Enum` members that are numbers (`IntEnum`, `IntFlag`, and `float`/`int` mix-ins) as their number on every Python version (`Amount.WHOLE = 2.0` as `2`, `IntEnum` as `2` on Python 3.8-3.10 too); a class's own `__str__` still wins, and other `Enum` members keep their current form (`str` mix-ins write their value, or `str()` with `encode=False`; plain enums write `str()`)

### Upgrade Notes (`1.7.0` → `1.7.1`)

- **Float output:** whole-number floats lose their `.0` (`2.0` encodes as `2`), and exponents follow JavaScript (`1e+16` becomes `10000000000000000`, `1e-06` becomes `0.000001`, `1e-07` becomes `1e-7`). Encode a `str` yourself if you need the Python form.
- **Number enums:** `float` and `int` mix-in enums (`class Amount(float, Enum)`) encode as their number instead of `Amount.WHOLE`, and so do `IntEnum`/`IntFlag` members on Python 3.8-3.10. Define `__str__` on the enum to keep a custom form.

## 1.7.0

* [FEAT] add `Format.WHATWG` for WHATWG `application/x-www-form-urlencoded` (`URLSearchParams`-compatible percent-encoding: spaces as `+`, `A-Za-z0-9-._*` unencoded, and `~`, `(`, `)` percent-encoded)
* [FEAT] add PyPy 3.12 support across CI, tox, and compatibility documentation
* [FIX] align decode behavior with Node `qs` `6.17.1`, including `strict_merge` conflict tracking (`ConflictList`/`ConflictDict`) across repeated object/scalar collisions, 2-element colliding-pair `list_limit` enforcement, falsy primitive merge-source skipping (without float overflow on large Python ints), sparse `Undefined` hole preservation, structured-input comma parsing alignment, `depth=0` single-wrapping-bracket stripping, `allow_dots` depth-0 normalization and stray `]` clamping, and case-insensitive `%2e`/`%2E` handling
* [FIX] align encode behavior with Node `qs` `6.17.1`: replace lone UTF-16 surrogates with `%EF%BF%BD`, encode Latin-1 `+` as `%2B`, preserve separator dots when `encode_dot_in_keys=True`, and format `allow_empty_lists=True` keys accurately across formats
* [FIX] cap canonical numeric bracket, overflow, and conflict indices at `9_007_199_254_740_991` (`2^53 - 1`) with bounded ASCII decimal parsing (preventing Python 3.11+ `int` string-digit limit errors), lazy generated-index provenance, occupied-key skipping, and monotonic consecutive shifts (Decision D9)
* [FIX] harden structured mapping decoding with iterative copy-on-entry isolation (including lazy-mapping keepalive pinning), active-pair cyclic merge termination (Decision D6, derived from upstream `6b64e77`), and O(1) canonical numeric-root `[]` list-length checks measuring `list`/`tuple` sizes and UTF-16 `str` code-unit lengths without raising `TypeError` on non-sequences (Decision D10)
* [FIX] enforce `list_limit` and `raise_on_limit_exceeded` when legacy `strict_merge=False` wraps non-string scalar merges into ordinary mappings while preserving the `1.x` `[target, source]` contract, caller isolation, and shared/cyclic container identity
* [FIX] stream Latin-1 HTML numeric-entity decoding with bounded ASCII parsing, decoding astral code points (`0x10000..=0x10FFFF`) and combining adjacent UTF-16 surrogate pairs while keeping unpaired surrogates and out-of-range values literal and preserving falsy/`NaN` custom-decoder outputs (Decision D4)
* [CHORE] pin Node `qs` comparison fixture to `6.17.1` and expand unit, parity, WPT, D9 boundary, and regression test coverage
* [DOCS] document `qs` `6.17.1` parity, `Format.WHATWG`, canonical D9 index rules, D10 numeric-root list-length behavior, soft comma-overflow scoping, `strict_merge=False` limit enforcement, and bracket-grammar parser-differential guidance in both `README.rst` and `docs/README.rst`

### Upgrade Notes (`1.6.x` → `1.7.0`)

- **Decoded container types and identity.** `decode()` now copies containers from mapping inputs and custom decoder values. The copy normalizes nested mapping types and list subclasses to plain `dict` and `list`, except for the library's overflow and conflict markers. Shared references and cycles are preserved within the copy, except that when `comma=True` spreads a list or dictionary the decoder returned for several values into an overflow mapping that already holds earlier values (`a=x&a=S,S` with `list_limit=1`), each spread entry is a separate shallow copy, so later merges into one entry do not show in the others (containers nested inside the entries stay shared). When the comma group itself creates the overflow mapping (`a=S,S,S`), its entries share one copy, like any other repeated value.
- **Stricter limit enforcement in legacy `strict_merge=False` mode:** When merging a non-string scalar source (other than merge no-ops) into an ordinary mapping under `strict_merge=False` and `list_limit <= 1`, `1.7.0` now enforces `list_limit` (raising `ValueError` when `raise_on_limit_exceeded=True`, or degrading to `OverflowDict` in soft mode) instead of bypassing the limit.

## 1.6.3

* [CHORE] refine type annotations across encode/decode, options, utilities, and models, including Python 3.8-compatible `OverflowDict` typing
* [CHORE] add CPython 3.15 support across classifiers, Black, tox, CI, and compatibility docs, including 3.15t tests

## 1.6.2

* [FIX] match Node `qs` 6.16.0 for dotted root keys and dates returned by callable encoding filters
* [FIX] allow `max_depth=0` for root scalar encoding while rejecting nested children
* [FIX] enforce raising comma-group limits inside bracket assignments and spread overflow duplicate values one level

## 1.6.1

* [FIX] match Node `qs` 6.15.3 cumulative list-limit enforcement across duplicate-key combinations and mixed list merges
* [FIX] reject oversized flat comma values before allocating their split lists or decoding their values when `raise_on_limit_exceeded` is enabled
* [CHORE] add Node `qs` 6.15.3 regression coverage for unbalanced bracket keys and cyclic compaction

## 1.6.0

* [CHORE] make `Undefined` internal by removing `qs_codec.Undefined` and its public documentation

## 1.5.2

* [CHORE] simplify mapping and key-iteration checks in encode/decode internals
* [CHORE] improve readability in `EncodeOptions`, `Utils`, `DecodeUtils`, and `EncodeUtils` helper code
* [CHORE] expand internal type annotations across encode, decode, utils, and weak-wrapper helpers

## 1.5.1

* [FEAT] add `DecodeOptions.strict_merge` for Node `qs` 6.15 `strictMerge` parity
* [FIX] align `decode` `list_limit` semantics with Node `qs` `arrayLimit` as a maximum element count
* [FIX] combine bracket-array duplicate assignments regardless of `DecodeOptions.duplicates`
* [FIX] align `decode` with Node `qs` 6.15.2 by normalizing dotted keys before preserving `depth=0` input
* [FIX] align `encode` with Node `qs` 6.15.2 by using the configured delimiter after `charset_sentinel`

## 1.5.0

* [FEAT] add the `Programming Language :: Python :: Free Threading :: 3 - Stable` classifier
* [CHORE] clarify in the thread-safety docs that the free-threaded CPython build is supported and covered by the test suite
* [CHORE] treat free-threaded CPython (`3.13t`, `3.14t`) CI jobs as normal required test runs instead of experimental jobs

## 1.4.6

* [FIX] avoid a shared default `EncodeOptions()` instance in `encode()` by constructing defaults per call
* [CHORE] document the library's thread-safety boundary for concurrent `encode()` / `decode()` use and shared read-only options
* [CHORE] add concurrent regression coverage for `encode()`, `decode()`, `WeakWrapper`, and `KeyPathNode` cache behavior
* [CHORE] scale deep stack-safety and thread-stress canaries for older PyPy 3.8 CI runners while preserving coverage on other interpreters

## 1.4.5

* [CHORE] optimize `encode` hot paths with lower-overhead iterative traversal, cheaper container checks, and deep linear mapping fast paths
* [CHORE] optimize `EncodeUtils` ASCII/BMP handling and `KeyPathNode` path materialization caching for repeated encode workloads
* [FIX] preserve legacy `max_depth` vs circular-reference error precedence in both generic and fast-path encoding
* [FIX] keep `EncodeOptions` free of encode-time mutable cache state while preserving encoder/equality behavior
* [CHORE] expand encode regression coverage for deep nesting, cycle handling, key-path caching, and `EncodeOptions` semantics

## 1.4.4

* [CHORE] optimize `decode` hot paths via structured-key pre-scan/bypass logic and lower-overhead default decoder dispatch
* [FIX] align `decode` edge cases with Node `qs` for mixed flat/structured keys and leading-zero bracket roots (e.g. `[01]`)
* [FIX] avoid incorrect list forcing when `[]=` appears only in the value token
* [FIX] restore Python 3.8 compatibility in `decode` by avoiding runtime subscripting of `collections.abc.Mapping`
* [CHORE] refactor `encode` traversal internals into dedicated frame/state models and constants
* [CHORE] add repeatable local benchmark snapshots for decode (`C1/C2/C3`) and deep encode traversal
* [CHORE] expand decode/utils regression coverage for collision semantics and parser compatibility paths

## 1.4.3

* [CHORE] optimize `encode` traversal internals and hot paths with lower allocation overhead
* [CHORE] add internal `KeyPathNode` path caching for lazy materialization and dot-encoded path reuse
* [FIX] avoid `RecursionError` in deep key-path dot encoding by making `KeyPathNode.as_dot_encoded` iterative
* [FIX] ensure strict null handling applies RFC formatter behavior for bare-key output (e.g. RFC1738 space handling)
* [FIX] avoid mutating caller-owned root list/tuple elements when `EncodeOptions.filter` is callable
* [CHORE] remove unused `KeyPathNode.total_length` state to keep nodes lightweight
* [CHORE] expand encode regression and internal helper tests (path caching, list format generators, strict-null formatting, mutation safety)

## 1.4.2

* [CHORE] optimize `decode` by skipping dot-in-keys normalization when "%2" is not present in key segments

## 1.4.1

* [FIX] harden encoder traversal to an iterative implementation to avoid recursion-based crashes on very deep nested input
* [FIX] harden decode merge path (`Utils.merge`) with iterative traversal to prevent `RecursionError` on deep conflicting merges
* [FIX] update `EncodeOptions.max_depth` semantics: `None` is unbounded by this option; explicit limits are enforced directly
* [FIX] preserve legacy map-merge key collision semantics for mixed key types (`'1'` vs `1`) in iterative merge
* [CHORE] optimize deep encode performance by replacing per-frame side-channel chain scans with O(1) ancestry cycle state lookups
* [CHORE] add deep stack-safety regressions (depth 12_000) and cycle-state compatibility tests
* [CHORE] update encoding depth documentation

## 1.4.0

* [FEAT] add `EncodeOptions.max_depth` to cap encoding traversal depth (capped to the current recursion limit)
* [FIX] avoid `RecursionError` on deeply nested input by enforcing a configurable encoding depth guard
* [FIX] make `WeakWrapper` hashing identity-based to keep weak-key lookups stable after mutations
* [CHORE] optimize encode/merge paths (shallow-copy root mappings, reuse dict targets in internal merges)
* [CHORE] expand tests and documentation for encoding depth limits

## 1.3.4

* [CHORE] stricter static type checking with pyright

## 1.3.3

* [FIX] implement `DecodeOptions.list_limit` handling in `Utils.combine` function to prevent DoS via memory exhaustion

## 1.3.2

* [CHORE] pin mypy<1.19 on PyPy to avoid new `librt` build failures while keeping newer mypy on CPython

## 1.3.1

* [FEAT] add support for PyPy 3.8, 3.9, 3.10 and 3.11

## 1.3.0

* [FEAT] add `EncodeOptions.comma_compact_nulls`, allowing omission of `None` entries in lists when using the `ListFormat.COMMA`. This results in cleaner output (e.g., `[True, False, None, True]` becomes `"true,false,true"`).

## 1.2.5

* [CHORE] add support for Python 3.14
* [CHORE] reinstate Python 3.8 support

## 1.2.4

* [FIX] encode booleans in lowercase to match JavaScript behavior
* [CHORE] add tests for boolean encoding and decoding parity

## 1.2.3

* [CHORE] add highlights section to README and docs with key features and usage notes

## 1.2.2

* [CHORE] update pyproject.toml with improved metadata, optional dev dependencies, and wheel build config
* [CHORE] add project logo to README and documentation

## 1.2.1

* [FIX] fix top-level dot splitting in keys to preserve encoded dots and handle degenerate cases
* [FIX] normalize percent-encoded dots in bracketed keys when `decode_dot_in_keys` is enabled
* [FIX] handle leading dot in keys by converting to bracket segment in `dot_to_bracket_top_level`
* [FIX] fix strict_depth enforcement to avoid raising on unterminated bracket groups in decode logic
* [FIX] fix dot-to-bracket decoding to preserve leading dots in consecutive dot sequences
* [FIX] fix percent-decoding to handle dot in keys and clarify top-level percent sequence handling
* [FIX] handle ambiguous '.]' in key decoding and prevent bracket segment overrun on closing brackets
* [CHORE]️ refactor `DecodeOptions` to support legacy decoders and add unified decode methods
* [CHORE]️ update type annotations in `decode_options_test` for decoder and `legacy_decoder` signatures
* [CHORE] add tests for `DecodeOptions` dot-in-keys and custom decoder behaviors
* [CHORE] add C# port (QsNet) parity tests for encoded dot behavior in `DecodeOptions`
* [CHORE] add tests for decoder precedence over `legacy_decoder` and non-string `decoder` results in `DecodeOptions`
* [CHORE] add tests for dot encoding and decoding parity across `DecodeOptions` configurations
* [CHORE] revise decode test to avoid duplicate dict key assertion and ensure decoder invocation for dot-encoded and bracketed keys
* [CHORE] add tests for `split_key_into_segments` remainder handling and strict depth enforcement

## 1.2.0

* [FIX] preserve percent-encoded dots in keys during decoding
* [CHORE] refactor merge logic for improved readability and performance in utils
* [CHORE] optimize encoding logic for improved performance and clarity in encode_utils
* [CHORE] optimize decode logic for improved performance and clarity in decode_utils
* [CHORE] optimize key handling and object normalization for improved performance and clarity in encode.py
* [CHORE] optimize delimiter splitting and list parsing logic for improved performance and clarity in decode.py
* [CHORE] optimize proxy caching and dict hashing logic for improved performance and determinism in weak_wrapper
* [CHORE] optimize Undefined singleton logic for thread safety and clarity; prevent subclassing and ensure identity preservation
* [CHORE] optimize EncodeOptions initialization and equality logic for improved clarity and determinism
* [CHORE] optimize DecodeOptions post-init logic for improved determinism and enforce consistency between decode_dot_in_keys and allow_dots
* [CHORE] optimize list merging logic in Utils.merge for improved determinism and handling of Undefined values
* [CHORE] optimize type checking in list merging logic for improved clarity and consistency in Utils.merge
* [CHORE] optimize encode logic for improved determinism and clarity; use UNDEFINED singleton and refine ListFormat.COMMA comparison
* [CHORE] optimize decode logic to use UNDEFINED singleton for list initialization

## 1.1.8

* [FIX] fix stable hashing for mappings and sets by sorting on hashed keys and elements to prevent ordering errors
* [FIX] fix percent-encoding to operate on UTF-16 code units for accurate surrogate pair handling and JS compatibility
* [FIX] handle surrogate pairs only when valid high+low combination is present in UTF-8 encoding
* [FIX] replace code_unit_at with ord for direct code unit retrieval in EncodeUtils methods
* [FIX] fix WeakWrapper equality to compare underlying object identity instead of proxy instance
* [FIX] ensure thread-safe access to _proxy_cache with RLock in get_proxy
* [CHORE] add tests for EncodeUtils._encode_string with RFC3986 format and emoji handling
* [CHORE] update documentation

## 1.1.7

* [CHORE] optimize `decode` performance

## 1.1.6

* [FIX] remove redundant `WeakWrapper` instances in `encode`

## 1.1.5

* [FEAT] add `load` and `loads` alias methods for `decode`
* [FEAT] add `dump` and `dumps` alias methods for `encode`

## 1.1.4

* [CHORE] update readme for clarity around RFC 3986 and RFC 1738 space encoding

## 1.1.3

* [FIX] fix list with indices always getting parsed into a dict ([#19](https://github.com/techouse/qs_codec/pull/19))

## 1.1.2

* [FEAT] **WeakWrapper** now fully supports using mutable objects (e.g. `dict`, `list`, `set`) as weak-keys  
  * shared proxy layer stored in a `WeakValueDictionary` → automatic cleanup when the original object is GC’d  
  * deep-content hashing + identity-based equality  
  * safeguards for circular references and configurable depth limit
* [FIX] prevent recursion crashes when hashing very deep or cyclic structures (raises `RecursionError` / `ValueError` with clear messages)
* [CHORE] refactor `WeakWrapper` internals for clarity and performance
* [CHORE] add an extensive WeakWrapper test-suite (proxy sharing, GC removal, stable hashes, error conditions)
* [CHORE] tighten type-hints  
  * use `weakref.ReferenceType[_Refable]`  

## 1.1.1

* [CHORE] enhance type hints and improve code clarity ([#17](https://github.com/techouse/qs_codec/pull/17))

## 1.1.0

* [CHORE] drop support for Python 3.8 and update dependencies for Python 3.9+

## 1.0.7

* [FIX] fix `EncodeUtils.encode` for non-BMP characters
* [CHORE] refactor `EncodeUtils` and `DecodeUtils`
* [CHORE] add more tests

## 1.0.6

* [FIX] fix encoding non-BMP characters when using `charset=Charset.LATIN1`

## 1.0.5

* [FEAT] add `DecodeOptions.raise_on_limit_exceeded` option ([#11](https://github.com/techouse/qs_codec/pull/11))
* [CHORE] remove dead code in `Utils`
* [CHORE] add more tests
* [CHORE] update dependencies


## 1.0.4

* [FIX] `decode`: avoid a crash with `comma=True`, `charset=Charset.LATIN1`, `interpret_numeric_entities=True`
* [CHORE] add more tests

## 1.0.3

* [FEAT] add `DecodeOptions.strict_depth` option to throw when input is beyond depth ([#8](https://github.com/techouse/qs_codec/pull/8))

## 1.0.2

* [FIX] fix `decode` output when both `strict_null_handling` and `allow_empty_lists` are set to `True` ([#5](https://github.com/techouse/qs_codec/pull/5))

## 1.0.1

* [CHORE] update documentation

## 1.0.0

* [CHORE] first stable release

## 0.2.2

* [FEAT] `decode` returns `dict[str, Any]` instead of `dict` ([#4](https://github.com/techouse/qs_codec/pull/4))
* [FIX] fix decoding encoded square brackets in key names

## 0.2.1

* [CHORE] update dependencies

## 0.2.0

* [CHORE] update dependencies
* [CHORE] update README

## 0.1.6

* [CHORE] update README with links to [documentation](https://techouse.github.io/qs_codec/)

## 0.1.5

* [CHORE] added Sphinx [documentation](https://techouse.github.io/qs_codec/)

## 0.1.4

* [FIX] incorrect parsing of nested params with closing square bracket `]` in the property name ([#1](https://github.com/techouse/qs_codec/pull/1))

## 0.1.3

* [CHORE] update README.md
* [CHORE] add comparison test between output of qs_codec and [qs](https://www.npmjs.com/package/qs)

## 0.1.2

* [CHORE] minor improvements

## 0.1.1

* [CHORE] update README.md

## 0.1.0

* [CHORE] initial release
