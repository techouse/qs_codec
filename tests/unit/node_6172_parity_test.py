"""Regression tests for Node ``qs`` 6.17.2 parity.

Each class names the upstream change it covers. Declared Python divergences are noted where they apply.
"""

import typing as t

import pytest

from qs_codec import Charset, DecodeOptions, EncodeOptions, Format, decode, encode


class TestLatin1Encoding:
    """``utils.encode`` in ISO-8859-1 mode (upstream ``33086e12``, #645, and the RFC 1738 parentheses)."""

    @pytest.mark.parametrize("fmt", [Format.RFC3986, Format.RFC1738, Format.WHATWG])
    def test_parentheses_are_percent_encoded_in_every_format(self, fmt: Format) -> None:
        options = EncodeOptions(charset=Charset.LATIN1, format=fmt)
        assert encode({"a": "(x)"}, options) == "a=%28x%29"
        assert encode({"(k)": "v"}, options) == "%28k%29=v"

    def test_rfc1738_still_writes_space_as_plus_with_parentheses_encoded(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1, format=Format.RFC1738)
        assert encode({"a": "(x) y"}, options) == "a=%28x%29+y"

    def test_astral_character_is_one_numeric_entity(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1)
        assert encode({"a": "😀"}, options) == "a=%26%23128512%3B"
        assert encode({"a": "x😀y"}, options) == "a=x%26%23128512%3By"
        assert encode({"😀": "1"}, options) == "%26%23128512%3B=1"

    def test_bmp_characters_outside_latin1_keep_one_entity_each(self) -> None:
        assert encode({"a": "☺ć"}, EncodeOptions(charset=Charset.LATIN1)) == "a=%26%239786%3B%26%23263%3B"

    def test_lone_surrogate_becomes_replacement_character_entity(self) -> None:
        options = EncodeOptions(charset=Charset.LATIN1)
        assert encode({"a": "\ud800"}, options) == "a=%26%2365533%3B"
        assert encode({"a": "\udc00x"}, options) == "a=%26%2365533%3Bx"
        assert encode({"a": "\ud800𐀀"}, options) == "a=%26%2365533%3B%26%2365536%3B"

    def test_astral_character_round_trips_through_the_numeric_entity_decoder(self) -> None:
        encoded = encode({"a": "😀"}, EncodeOptions(charset=Charset.LATIN1))
        decoded = decode(encoded, DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True))
        assert decoded == {"a": "😀"}

    def test_empty_values_are_returned_as_is(self) -> None:
        assert encode({"a": ""}, EncodeOptions(charset=Charset.LATIN1)) == "a="
