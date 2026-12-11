"""Format floats like JavaScript ``String(x)`` (ECMAScript ``Number::toString``)."""

import math
import typing as t
from enum import Enum


def format_float(value: float) -> str:
    """Return ``value`` formatted like JavaScript ``String(x)``.

    The digits are the shortest that round-trip (Python's ``repr``). Numbers with ``1e-6 <= |x| < 1e21`` use plain
    notation without a trailing ``.0``; others use a lower-case exponent with an explicit sign (``1e+21``, ``1e-7``).
    ``-0.0`` becomes ``"0"``, and ``nan``/``inf`` become ``"NaN"``/``"Infinity"``.
    """
    # Work on a plain float: float.__float__ reads a float subclass's stored value without calling its own
    # __float__, repr, abs or comparisons (e.g. numpy scalars), and float() accepts ints, which the annotation
    # allows. A plain float's repr gives the shortest round-trip digits.
    number = float.__float__(value) if isinstance(value, float) else float(value)
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "Infinity" if number > 0 else "-Infinity"
    if number == 0:
        return "0"

    mantissa, _, exp_text = repr(abs(number)).partition("e")
    integer_part, _, fraction = mantissa.partition(".")
    all_digits: str = integer_part + fraction
    significant: str = all_digits.lstrip("0")

    # value = 0.<digits> * 10**n, with no leading or trailing zeros in digits (ECMAScript's s, k and n).
    n: int = len(integer_part) + (int(exp_text) if exp_text else 0) - (len(all_digits) - len(significant))
    digits: str = significant.rstrip("0")
    k: int = len(digits)

    if k <= n <= 21:
        text = digits + "0" * (n - k)
    elif 0 < n <= 21:
        text = f"{digits[:n]}.{digits[n:]}"
    elif -6 < n <= 0:
        text = f"0.{'0' * -n}{digits}"
    else:
        power: int = n - 1
        significand: str = digits if k == 1 else f"{digits[0]}.{digits[1:]}"
        text = f"{significand}e{'-' if power < 0 else '+'}{abs(power)}"

    return f"-{text}" if number < 0 else text


def to_js_string(value: t.Any) -> str:
    """Stringify a scalar or key, formatting floats like JavaScript and anything else with ``str``.

    An ``Enum`` member that is itself a number (``IntEnum``, ``IntFlag``, or a ``float``/``int`` mix-in) is written as
    that number, ``Amount.WHOLE = 2.0`` as ``2``, unless its class defines its own ``__str__``.
    """
    if isinstance(value, Enum):
        if not isinstance(value, (int, float)) or _defines_own_str(value):
            return str(value)
        # format_float and int.__repr__ read the stored number, whatever str() the Enum class gives it.
        return format_float(value) if isinstance(value, float) else int.__repr__(value)
    return format_float(value) if isinstance(value, float) else str(value)


def _defines_own_str(value: Enum) -> bool:
    """Whether ``__str__`` comes from the user's code rather than ``enum`` or a built-in type.

    The default differs by Python version (``IntEnum`` members print as ``2`` on 3.11+, as ``Count.TWO`` before), so
    only an override written by the user is kept.
    """
    for cls in type(value).__mro__:
        if "__str__" in cls.__dict__:
            return cls.__module__ not in ("enum", "builtins")
    return False  # pragma: no cover - object defines __str__
