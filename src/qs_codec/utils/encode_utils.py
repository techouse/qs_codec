"""A collection of encode utility methods used by the library."""

import re
import typing as t
from contextvars import ContextVar
from datetime import datetime
from decimal import Decimal
from enum import Enum
from types import MappingProxyType

from ..enums.charset import Charset
from ..enums.format import Format
from ..models.undefined import Undefined
from .js_number import to_js_string

# Active `[True]` scope while `encode` hands the items of a comma list to an encoder. An item arrives there as it is,
# and `EncodeUtils.encode` then joins a nested list, whether it is the encoder itself or a custom encoder delegates to
# it. Expiring `scope[0] = False` on exit prevents copied async contexts (such as `asyncio.create_task`) from observing
# COMMA mode after the owning `encode()` call returns, while preserving `ContextVar.reset` restoration for nested calls.
encoding_comma_items: "ContextVar[t.Optional[t.List[bool]]]" = ContextVar(
    "qs_codec_encoding_comma_items",
    default=None,
)


class EncodeUtils:
    """A collection of encode utility methods used by the library."""

    HEX_TABLE: t.Tuple[str, ...] = tuple(f"%{i:02X}" for i in range(256))
    """Hex table of all 256 characters"""

    SAFE_ALPHA: t.Set[int] = set(range(0x30, 0x3A)) | set(range(0x41, 0x5B)) | set(range(0x61, 0x7B))
    """0-9, A-Z, a-z"""

    SAFE_POINTS: t.Set[int] = SAFE_ALPHA | {0x40, 0x2A, 0x5F, 0x2D, 0x2B, 0x2E, 0x2F}
    """0-9, A-Z, a-z, @, *, _, -, +, ., /"""

    RFC1738_SAFE_POINTS: t.Set[int] = SAFE_POINTS | {0x28, 0x29}
    """0-9, A-Z, a-z, @, *, _, -, +, ., /, (, )"""

    SAFE_CHARS: t.Set[int] = SAFE_ALPHA | {0x2D, 0x2E, 0x5F, 0x7E}
    """0-9, A-Z, a-z, -, ., _, ~"""

    RFC1738_SAFE_CHARS: t.Set[int] = SAFE_CHARS | {0x28, 0x29}
    """0-9, A-Z, a-z, -, ., _, ~, (, )"""

    WHATWG_SAFE_CHARS: t.Set[int] = SAFE_ALPHA | {0x2A, 0x2D, 0x2E, 0x5F}
    """0-9, A-Z, a-z, *, -, ., _ (WHATWG application/x-www-form-urlencoded)"""

    SAFE_POINTS_ASCII: t.Tuple[bool, ...] = tuple(map(SAFE_POINTS.__contains__, range(0x80)))
    RFC1738_SAFE_POINTS_ASCII: t.Tuple[bool, ...] = tuple(map(RFC1738_SAFE_POINTS.__contains__, range(0x80)))
    SAFE_CHARS_ASCII: t.Tuple[bool, ...] = tuple(map(SAFE_CHARS.__contains__, range(0x80)))
    RFC1738_SAFE_CHARS_ASCII: t.Tuple[bool, ...] = tuple(map(RFC1738_SAFE_CHARS.__contains__, range(0x80)))
    WHATWG_SAFE_CHARS_ASCII: t.Tuple[bool, ...] = tuple(map(WHATWG_SAFE_CHARS.__contains__, range(0x80)))

    # `escape` writes a surrogate pair as two `%uXXXX` units; browsers write one numeric entity per code point.
    _RE_LATIN1_ESCAPE_UNIT = re.compile(r"%u(D[89AB][0-9A-F]{2})%u(D[C-F][0-9A-F]{2})|%u([0-9A-F]{4})", re.IGNORECASE)

    @classmethod
    def escape(
        cls,
        string: str,
        format: t.Optional[Format] = Format.RFC3986,
    ) -> str:
        """Emulate the legacy JavaScript escaping behavior.

        This function operates on UTF-16 *code units* to emulate JavaScript's legacy `%uXXXX` behavior.
        Non-BMP code points are first expanded into surrogate pairs via `_to_surrogates`, then each code unit is
        processed.

        - Safe set: when `format == Format.RFC1738`, the characters `(` and `)` are additionally treated as safe.
          Otherwise, the RFC3986 safe set is used.
        - ASCII characters in the safe set are emitted unchanged.
        - Code units &lt; 256 are emitted as `%XX`.
        - Other code units are emitted as `%uXXXX`.

        Reference: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/escape
        """
        safe_points_ascii: t.Tuple[bool, ...] = (
            cls.RFC1738_SAFE_POINTS_ASCII if format == Format.RFC1738 else cls.SAFE_POINTS_ASCII
        )
        if string.isascii() and cls._all_ascii_safe(string, safe_points_ascii):
            return string

        if not string.isascii():
            string = cls._to_surrogates(string)

        hex_table: t.Tuple[str, ...] = cls.HEX_TABLE

        buffer: t.List[str] = []

        i: int = 0
        n: int = len(string)
        while i < n:
            c: int = ord(string[i])
            # If we detect a high surrogate and there is a following low surrogate, encode both.
            if 0xD800 <= c <= 0xDBFF and (i + 1) < n:
                next_c: int = ord(string[i + 1])
                if 0xDC00 <= next_c <= 0xDFFF:
                    buffer.append(f"%u{c:04X}")
                    buffer.append(f"%u{next_c:04X}")
                    i += 2
                    continue

            if c < 0x80 and safe_points_ascii[c]:
                buffer.append(string[i])
            elif c < 256:
                buffer.append(hex_table[c])
            else:
                buffer.append(f"%u{c:04X}")
            i += 1

        return "".join(buffer)

    @classmethod
    def encode(
        cls,
        value: t.Any,
        charset: t.Optional[Charset] = Charset.UTF8,
        format: t.Optional[Format] = Format.RFC3986,
    ) -> str:
        """Encode a scalar value to a URL-encoded string.

        - `str`, `bytes`, `bool`, `int`, `float`, `Decimal` and `Enum` values are written as text.
        - Any other value is written as its `str()` if its class defines a `__str__` of its own, as `date`, `UUID` and
          path classes do. Otherwise it yields an empty string, as `None`, a `list`, a `set`, a generator, a function
          and a plain object do.
        - A `datetime`, a `bytearray` and a `MappingProxyType` yield an empty string too. `qs_codec.encode` passes a
          `datetime` through `serialize_date` before it gets here.
        - While `qs_codec.encode` is running the encoder for an item of a `ListFormat.COMMA` list, a list or tuple is
          joined with commas, as Node `qs` does, so a custom encoder can delegate comma items to this method. This
          covers everything passed to it during that time, also lists of the encoder's own.
        - For `Charset.LATIN1`, the output mirrors the JS `%uXXXX` + numeric entity trick so the result can be safely transported as latin-1.
          Each code point outside Latin-1 becomes one numeric entity (`😀` is `%26%23128512%3B`), a lone surrogate becomes U+FFFD
          (`%26%2365533%3B`), and `format` is ignored: `(` and `)` are always written as `%28` and `%29`, as Node `qs` 6.17.2 does.
        - Otherwise, values are encoded as UTF-8 using `_encode_string`.
        """
        # Text, bytes and numbers are the usual values and need nothing here.
        if not isinstance(value, (str, int, float, bytes, Decimal, Enum)):
            comma_scope: t.Optional[t.List[bool]] = (
                encoding_comma_items.get() if isinstance(value, (list, tuple)) else None
            )
            if comma_scope is not None and comma_scope[0]:
                value = join_nested_list(value, _nested_list_leaf_text)
            else:
                value = _other_value_text(value)

        string: str = cls._convert_value_to_string(value)

        if not string:
            return ""

        if charset == Charset.LATIN1:
            # `format` does not apply to Latin-1 output: `escape` leaves `(` and `)` unreserved only for RFC 1738, but
            # the Latin-1 path writes them as `%28`/`%29` in every format.
            escaped: str = cls.escape(string)
            return cls._RE_LATIN1_ESCAPE_UNIT.sub(cls._latin1_entity, escaped).replace("+", "%2B")

        return cls._encode_string(string, format)

    @staticmethod
    def _latin1_entity(match: t.Match[str]) -> str:
        """Write one `%uXXXX` unit, or one high+low surrogate pair, as a single URL-encoded numeric entity."""
        high: t.Optional[str] = match.group(1)
        if high is not None:
            code_point: int = 0x10000 + ((int(high, 16) - 0xD800) << 10) + (int(match.group(2), 16) - 0xDC00)
        else:
            code_point = int(match.group(3), 16)
            if 0xD800 <= code_point <= 0xDFFF:
                code_point = 0xFFFD
        return f"%26%23{code_point}%3B"

    @staticmethod
    def _convert_value_to_string(value: t.Any) -> str:
        """Coerce a supported scalar to `str`.

        - `bytes` are decoded as UTF-8.
        - `bool` values are lower-cased (`"true"` / `"false"`).
        - `str` passes through.
        - `float` values are formatted like JavaScript `String(x)` (`1e20` -> `100000000000000000000`).
        - `Enum` members that are numbers are written as that number unless their class defines `__str__`.
        - All other supported scalars use `str(value)`.
        """
        if isinstance(value, bytes):
            return value.decode("utf-8")
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, str):
            return value
        return to_js_string(value)

    @classmethod
    def _safe_chars_for_format(cls, encoding_format: t.Optional[Format]) -> t.Tuple[bool, ...]:
        """Return the ASCII safe-character lookup table for the encoding format."""
        if encoding_format == Format.RFC1738:
            return cls.RFC1738_SAFE_CHARS_ASCII
        if encoding_format == Format.WHATWG:
            return cls.WHATWG_SAFE_CHARS_ASCII
        return cls.SAFE_CHARS_ASCII

    @classmethod
    def _encode_string(cls, string: str, format: t.Optional[Format]) -> str:
        """Percent-encode `string` per RFC3986, RFC1738, or WHATWG, operating on UTF-16 code units.

        We first expand non-BMP code points into surrogate pairs so that indexing and length checks are done in
        *code units*, matching JavaScript semantics. We then walk the string with a manual index, skipping the low
        surrogate when we emit a surrogate pair, and emitting U+FFFD (``%EF%BF%BD``) for lone surrogates.
        """
        safe_chars_ascii: t.Tuple[bool, ...] = cls._safe_chars_for_format(format)
        if string.isascii():
            if cls._all_ascii_safe(string, safe_chars_ascii):
                return string
            s = string
        else:
            s = cls._to_surrogates(string)

        hex_table: t.Tuple[str, ...] = cls.HEX_TABLE
        buffer: t.List[str] = []

        i: int = 0
        n: int = len(s)
        while i < n:
            c: int = ord(s[i])

            if c < 0x80 and safe_chars_ascii[c]:
                buffer.append(s[i])
                i += 1
                continue
            # ASCII
            if c < 0x80:
                buffer.append(hex_table[c])
                i += 1
                continue
            # Two-byte UTF-8
            if c < 0x800:
                buffer.extend(
                    [
                        hex_table[0xC0 | (c >> 6)],
                        hex_table[0x80 | (c & 0x3F)],
                    ]
                )
                i += 1
                continue
            # 3-byte UTF-8 (non-surrogate BMP)
            if c < 0xD800 or c >= 0xE000:
                buffer.extend(
                    [
                        hex_table[0xE0 | (c >> 12)],
                        hex_table[0x80 | ((c >> 6) & 0x3F)],
                        hex_table[0x80 | (c & 0x3F)],
                    ]
                )
                i += 1
                continue
            # Surrogates → 4-byte UTF-8 for valid high+low pairs, or U+FFFD (%EF%BF%BD) for lone surrogates
            if c <= 0xDBFF and (i + 1) < n:
                next_c = ord(s[i + 1])
                if 0xDC00 <= next_c <= 0xDFFF:
                    buffer.extend(cls._encode_surrogate_pair(s, i, c))
                    i += 2
                    continue
            buffer.append("%EF%BF%BD")
            i += 1

        return "".join(buffer)

    @classmethod
    def _is_safe_char(cls, c: int, format: t.Optional[Format]) -> bool:
        """Return True if code unit `c` is allowed unescaped for the given `format`."""
        safe_chars_ascii: t.Tuple[bool, ...] = cls._safe_chars_for_format(format)
        return c < 0x80 and safe_chars_ascii[c]

    @classmethod
    def _encode_char(cls, string: str, i: int, c: int) -> t.List[str]:
        """Encode one UTF-16 code unit (at index `i`) into percent-encoded UTF-8 bytes.

        - ASCII (`c &lt; 0x80`) → single `%XX`.
        - Two-byte, three-byte UTF-8 forms as needed.
        - If `c` is a valid high+low surrogate pair, defer to `_encode_surrogate_pair`;
          lone surrogates emit U+FFFD (``["%EF", "%BF", "%BD"]``).
        """
        if c < 0x80:  # ASCII
            return [cls.HEX_TABLE[c]]
        if c < 0x800:  # 2 bytes
            return [
                cls.HEX_TABLE[0xC0 | (c >> 6)],
                cls.HEX_TABLE[0x80 | (c & 0x3F)],
            ]
        if c < 0xD800 or c >= 0xE000:  # 3 bytes
            return [
                cls.HEX_TABLE[0xE0 | (c >> 12)],
                cls.HEX_TABLE[0x80 | ((c >> 6) & 0x3F)],
                cls.HEX_TABLE[0x80 | (c & 0x3F)],
            ]
        if c <= 0xDBFF and (i + 1) < len(string):
            next_c: int = ord(string[i + 1])
            if 0xDC00 <= next_c <= 0xDFFF:
                return cls._encode_surrogate_pair(string, i, c)
        return ["%EF", "%BF", "%BD"]

    @classmethod
    def _encode_surrogate_pair(cls, string: str, i: int, c: int) -> t.List[str]:
        """Encode a surrogate pair starting at `i` as a 4-byte UTF-8 sequence."""
        low: int = ord(string[i + 1])
        c = 0x10000 + (((c & 0x3FF) << 10) | (low & 0x3FF))
        return [
            cls.HEX_TABLE[0xF0 | (c >> 18)],
            cls.HEX_TABLE[0x80 | ((c >> 12) & 0x3F)],
            cls.HEX_TABLE[0x80 | ((c >> 6) & 0x3F)],
            cls.HEX_TABLE[0x80 | (c & 0x3F)],
        ]

    @staticmethod
    def _to_surrogates(string: str) -> str:
        """Expand non-BMP code points (code point &gt; 0xFFFF) into UTF-16 surrogate pairs.

        This mirrors how JavaScript strings store characters, allowing compatibility with legacy `%uXXXX` encoding paths
        and consistent behavior with the Node `qs` implementation. If no non-BMP code point is present, the original
        string is returned unchanged.
        """
        buffer: t.Optional[t.List[str]] = None

        for index, ch in enumerate(string):
            cp: int = ord(ch)
            if cp <= 0xFFFF:
                if buffer is not None:
                    buffer.append(ch)
                continue

            if buffer is None:
                buffer = list(string[:index])

            # Convert to surrogate pair.
            cp -= 0x10000
            high: int = 0xD800 + (cp >> 10)
            low: int = 0xDC00 + (cp & 0x3FF)
            buffer.append(chr(high))
            buffer.append(chr(low))

        return string if buffer is None else "".join(buffer)

    @staticmethod
    def _all_ascii_safe(string: str, safe_table: t.Tuple[bool, ...]) -> bool:
        """Return True when every ASCII code unit in `string` is marked safe by `safe_table`.

        Callers must ensure `string.isascii()` is `True` before calling this helper.
        `safe_table` is indexed by `ord(ch)` and is sized only for ASCII code units.
        """
        for ch in string:
            if not safe_table[ord(ch)]:
                return False
        return True

    @staticmethod
    def serialize_date(dt: datetime) -> str:
        """Serialize a `datetime` to ISO-8601 using `datetime.isoformat()`."""
        return dt.isoformat()


def join_nested_list(items: t.Union[t.List[t.Any], t.Tuple[t.Any, ...]], leaf_text: t.Callable[[t.Any], str]) -> str:
    """Join a list nested in a comma list and the lists inside it, as JavaScript ``Array.prototype.join`` does.

    Nested lists are flattened into one comma-separated text, an empty list is an empty entry, and a list that is
    already being joined (a cycle) is an empty entry. ``leaf_text`` writes everything else. The walk is iterative.
    """
    parts: t.List[str] = []
    stack: t.List[t.Tuple[int, t.Iterator[t.Any]]] = [(id(items), iter(items))]
    active: t.Set[int] = {id(items)}
    while stack:
        for entry in stack[-1][1]:
            if isinstance(entry, (list, tuple)):
                if not entry or id(entry) in active:
                    parts.append("")
                    continue
                active.add(id(entry))
                stack.append((id(entry), iter(entry)))
                break
            parts.append(leaf_text(entry))
        else:
            active.discard(stack.pop()[0])
    return ",".join(parts)


def _other_value_text(value: t.Any) -> str:
    """Return the text the default encoder writes for a value of a type it has no rule for.

    That is the value's ``str()`` if its class defines a ``__str__`` of its own (a ``date``, a ``UUID``, a path).
    ``object.__str__`` only returns the ``repr()``, which for a plain object, a generator or a function holds a memory
    address; such a value is empty. So are ``bytearray`` and ``MappingProxyType``, which only repeat their ``repr()``,
    and a ``datetime``, which ``serialize_date`` handles.
    """
    if value is None or isinstance(value, (datetime, Undefined, bytearray, MappingProxyType)):
        return ""
    # PyPy 3.8-3.9 defines a custom complex.__str__ instead of inheriting object.__str__.
    return "" if type(value).__str__ in (object.__str__, complex.__str__) else str(value)


def _nested_list_leaf_text(item: t.Any) -> str:
    """Return the text the default encoder reads from an item of a list nested in a comma list."""
    if isinstance(item, bytes):
        return item.decode("utf-8")
    if isinstance(item, bool):
        return "true" if item else "false"
    if isinstance(item, (int, float, Decimal, Enum, str)):
        return to_js_string(item)
    return _other_value_text(item)
