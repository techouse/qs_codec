"""Encoder callbacks and option builders shared by the encoding suites."""

import typing as t
from decimal import Decimal

from qs_codec import Charset, EncodeOptions, Format
from qs_codec.utils.encode_utils import EncodeUtils


def options_with_encoder(
    encoder: t.Callable[[t.Any, t.Optional[Charset], t.Optional[Format]], str],
    **kwargs: t.Any,
) -> EncodeOptions:
    """Set a custom encoder on an options instance."""
    options = EncodeOptions(**kwargs)
    options.encoder = encoder
    return options


def decimal_encoder(
    value: t.Any,
    charset: t.Optional[Charset] = None,
    format: t.Optional[Format] = None,
) -> str:
    """Append a marker to decimal values only."""
    _ = charset
    _ = format
    return f"{EncodeUtils.encode(value)}n" if isinstance(value, Decimal) else EncodeUtils.encode(value)
