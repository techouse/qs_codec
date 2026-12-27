"""Mapping inputs, character sets, custom decoders and parser state."""

import re
import sys
import typing as t
from contextlib import nullcontext as does_not_raise
from datetime import datetime

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.utils.decode_utils import DecodeUtils


class TestDecode:
    """Decode typed inputs and custom text representations."""

    def test_parses_a_dict(self) -> None:
        assert decode({"user[name]": {"pop[bob]": 3}, "user[email]": None}) == {
            "user": {"name": {"pop[bob]": 3}, "email": None}
        }

    def test_parses_a_dict_in_dot_notation(self) -> None:
        assert decode({"user.name": {"pop[bob]": 3}, "user.email.": None}, DecodeOptions(allow_dots=True)) == {
            "user": {"name": {"pop[bob]": 3}, "email": None}
        }

    def test_parses_a_dict_and_not_child_values(self) -> None:
        assert decode(
            {"user[name]": {"pop[bob]": {"test": 3}}, "user[email]": None}, DecodeOptions(allow_dots=True)
        ) == {"user": {"name": {"pop[bob]": {"test": 3}}, "email": None}}

    def test_does_not_crash_when_parsing_circular_references(self) -> None:
        a: t.Dict[str, t.Any] = {}
        a["b"] = a

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode({"foo[bar]": "baz", "foo[baz]": a})

        assert parsed is not None
        assert "foo" in parsed
        assert "bar" in parsed["foo"]
        assert "baz" in parsed["foo"]
        assert parsed["foo"]["bar"] == "baz"
        assert parsed["foo"]["baz"] is not a
        assert parsed["foo"]["baz"]["b"] is parsed["foo"]["baz"]
        assert a["b"] is a

    def test_does_not_crash_when_parsing_deep_dicts(self) -> None:
        depth: int = 5000

        string: str = "foo"
        for _ in range(depth):
            string += "[p]"
        string += "=bar"

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode(string, DecodeOptions(depth=depth))

        assert parsed is not None
        assert "foo" in parsed

        actual_depth: int = 0
        ref: t.Any = parsed["foo"]
        while ref is not None and isinstance(ref, dict) and "p" in ref:
            ref = ref["p"]
            actual_depth += 1

        assert actual_depth == depth

    def test_does_not_crash_when_merging_very_deep_keys(self) -> None:
        # Single high-depth canary for the deep conflicting merge path.
        depth = 12_000
        if sys.implementation.name == "pypy" and sys.version_info[:2] == (3, 8):
            # Older PyPy 3.8 CI runners are much slower on this stress case.
            depth = min(depth, 4_000)

        path = "a" + ("[p]" * depth)
        query = f"{path}[left]=1&{path}[right]=2"

        parsed: t.Optional[t.Mapping[str, t.Any]]

        with does_not_raise():
            parsed = decode(query, DecodeOptions(depth=depth + 2, parameter_limit=10_000_000))

        assert parsed is not None
        assert "a" in parsed

        current = parsed["a"]
        for _ in range(depth):
            assert isinstance(current, dict)
            current = current["p"]

        assert isinstance(current, dict)
        assert current["left"] == "1"
        assert current["right"] == "2"

    def test_parses_null_dicts_correctly(self) -> None:
        a: t.Dict[str, t.Any] = {"b": "c"}
        assert decode(a) == {"b": "c"}
        assert decode({"a": a}) == {"a": a}

    def test_parses_dates_correctly(self) -> None:
        now: datetime = datetime.now()
        assert decode({"a": now}) == {"a": now}

    def test_parses_regular_expressions_correctly(self) -> None:
        reg_exp: re.Pattern = re.compile(r"^test$")
        assert decode({"a": reg_exp}) == {"a": reg_exp}

    def test_can_parse_with_custom_encoding(self) -> None:
        def _decode(s: t.Optional[str], charset: t.Optional[Charset]) -> t.Any:
            if s is None:
                return None

            reg: re.Pattern = re.compile(r"%([0-9A-F]{2})", re.IGNORECASE)
            result: t.List[int] = []
            parts: t.Optional[re.Match]
            while (parts := reg.search(s)) is not None:
                result.append(int(parts.group(1), 16))
                s = s[parts.end() :]
            return bytes(result).decode("shift-jis")

        assert decode("%8c%a7=%91%e5%8d%e3%95%7b", DecodeOptions(decoder=_decode)) == {"県": "大阪府"}

    def test_parses_a_latin_1_string_if_asked_to(self) -> None:
        assert decode("%A2=%BD", DecodeOptions(charset=Charset.LATIN1)) == {"¢": "½"}


class TestCharset:
    url_encoded_checkmark_in_utf_8: str = "%E2%9C%93"
    url_encoded_oslash_in_utf_8: str = "%C3%B8"
    url_encoded_num_checkmark: str = "%26%2310003%3B"
    url_encoded_num_smiley: str = "%26%239786%3B"

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                f"utf8={url_encoded_checkmark_in_utf_8}&"
                f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.LATIN1),
                {"ø": "ø"},
                id="sentinel-overrides-latin1-default",
            ),
            pytest.param(
                f"utf8={url_encoded_num_checkmark}&" f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"Ã¸": "Ã¸"},
                id="sentinel-overrides-utf8-default",
            ),
            pytest.param(
                f"a={url_encoded_oslash_in_utf_8}&utf8={url_encoded_num_checkmark}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"a": "Ã¸"},
                id="sentinel-after-params",
            ),
            pytest.param(
                f"utf8=foo&{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                {"ø": "ø"},
                id="sentinel-unknown-value-ignored",
            ),
            pytest.param(
                f"utf8={url_encoded_checkmark_in_utf_8}&"
                f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True),
                {"ø": "ø"},
                id="no-default-switch-to-utf8",
            ),
            pytest.param(
                f"utf8={url_encoded_num_checkmark}&" f"{url_encoded_oslash_in_utf_8}={url_encoded_oslash_in_utf_8}",
                DecodeOptions(charset_sentinel=True),
                {"Ã¸": "Ã¸"},
                id="no-default-switch-to-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True),
                {"foo": "☺"},
                id="interpret-numeric-entities-latin1",
            ),
            pytest.param(
                f"foo=&bar={url_encoded_num_smiley}",
                DecodeOptions(
                    charset=Charset.LATIN1,
                    decoder=lambda s, charset: (
                        DecodeUtils.decode(s, charset=charset) if s not in (None, "") else None
                    ),
                    interpret_numeric_entities=True,
                ),
                {"foo": None, "bar": "☺"},
                id="custom-decoder-null-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=False),
                {"foo": "&#9786;"},
                id="no-interpret-numeric-entities-latin1",
            ),
            pytest.param(
                f"b&a[]=1,{url_encoded_num_smiley}",
                DecodeOptions(comma=True, charset=Charset.LATIN1, interpret_numeric_entities=True),
                {"b": "", "a": [["1", "☺"]]},
                id="comma-interpret-numeric-latin1",
            ),
            pytest.param(
                f"foo={url_encoded_num_smiley}",
                DecodeOptions(charset=Charset.UTF8, interpret_numeric_entities=True),
                {"foo": "&#9786;"},
                id="no-interpret-numeric-entities-utf8",
            ),
            pytest.param(
                "%u263A=%u263A",
                DecodeOptions(charset=Charset.UTF8),
                {"%u263A": "%u263A"},
                id="no-uXXXX-utf8",
            ),
        ],
    )
    def test_charset(self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, options) == expected


class TestKeyAwareDecoderBehavior:
    def test_decoder_receives_kind_for_keys_and_values(self) -> None:
        calls: t.List[DecodeKind] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append(kind)
            return DecodeUtils.decode(s, charset=charset, kind=kind)

        assert decode("a=b&c=d", DecodeOptions(decoder=_decoder)) == {"a": "b", "c": "d"}
        # Expect KEY, VALUE for each pair (order within a pair is key then value)
        assert calls[0] is DecodeKind.KEY and calls[1] is DecodeKind.VALUE
        assert calls[2] is DecodeKind.KEY and calls[3] is DecodeKind.VALUE

    def test_preserves_percent_encoded_dot_in_keys_utf8(self) -> None:
        # %252E → protected %2E in key; with allow_dots but decode_dot_in_keys=False, do not split
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%252Eb=1", opts) == {"a%2Eb": "1"}

    def test_decodes_percent_encoded_dot_in_keys_when_enabled_utf8(self) -> None:
        # When decode_dot_in_keys=True, the %2E becomes a literal dot in the *segment*; no extra split is introduced
        # unless there are other literal dots present.
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%252Eb=1", opts) == {"a.b": "1"}

    def test_preserves_percent_encoded_dot_in_keys_latin1(self) -> None:
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=False, charset=Charset.LATIN1)
        assert decode("a%252Eb=1", opts) == {"a%2Eb": "1"}

    def test_decodes_percent_encoded_dot_in_keys_when_enabled_latin1(self) -> None:
        opts = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, charset=Charset.LATIN1)
        assert decode("a%252Eb=1", opts) == {"a.b": "1"}

    def test_decoder_adapter_supports_keyword_only_kind(self) -> None:
        calls: t.List[str] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append("KEY" if kind is DecodeKind.KEY else "VALUE")
            return DecodeUtils.decode(s, charset=charset, kind=kind)

        assert decode("x=y", DecodeOptions(decoder=_decoder)) == {"x": "y"}
        # Ensure both KEY and VALUE were observed
        assert calls == ["KEY", "VALUE"]

    def test_decoder_adapter_falls_back_to_single_arg(self) -> None:
        # A legacy decoder that only accepts the string and uppercases it.
        def _decoder(s: t.Optional[str]) -> t.Any:
            return None if s is None else s.upper()

        # Applies to keys and values
        assert decode("a=b", DecodeOptions(decoder=_decoder)) == {"A": "B"}

    def test_decoder_adapter_two_arg_signature(self) -> None:
        # A legacy decoder that accepts (s, charset) and delegates to default
        def _decoder(s: t.Optional[str], charset: t.Optional[Charset]) -> t.Any:
            return DecodeUtils.decode(s, charset=charset)

        assert decode("he%3Dllo=th%3Dere", DecodeOptions(decoder=_decoder)) == {"he=llo": "th=ere"}


class TestParserStateIsolation:
    def test_parse_lists_toggle_does_not_leak_across_calls(self) -> None:
        # Build a query with many top-level params to trigger the internal optimization
        big_query = "&".join(f"k{i}=v{i}" for i in range(25))
        opts = DecodeOptions(list_limit=20)

        # First call may temporarily disable parse_lists internally
        res1 = decode(big_query, opts)
        assert isinstance(res1, dict) and len(res1) == 25
        # The option should be restored on the options object
        assert opts.parse_lists is True

        # Second call should still parse lists as lists
        res2 = decode("a[]=1&a[]=2", opts)
        assert res2 == {"a": ["1", "2"]}
