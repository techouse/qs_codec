"""Key segmentation, bracket syntax, encoded dots and depth handling."""

import re
import typing as t

import pytest

from qs_codec import Charset, DecodeOptions, decode
from qs_codec.decode_keys import _parse_object
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.utils.decode_utils import DecodeUtils


class TestDecode:
    """Check how keys expand into nested mappings."""

    def test_allows_enabling_dot_notation(self) -> None:
        assert decode("a.b=c") == {"a.b": "c"}
        assert decode("a.b=c", DecodeOptions(allow_dots=True)) == {"a": {"b": "c"}}

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=False, decode_dot_in_keys=False),
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="no-dots, no-decode-dot",
            ),
            pytest.param(
                "name.obj.first=John&name.obj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {"name": {"obj": {"first": "John", "last": "Doe"}}},
                id="allow-dots, no-decode-dot",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {"name%2Eobj": {"first": "John", "last": "Doe"}},
                id="allow-dots, no-decode-dot, percent-encoded-dot",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=True),
                {"name.obj": {"first": "John", "last": "Doe"}},
                id="allow-dots, decode-dot, percent-encoded-dot",
            ),
            pytest.param(
                "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&" "name%252Eobj%252Esubobject.last=Doe",
                DecodeOptions(allow_dots=False, decode_dot_in_keys=False),
                {
                    "name%2Eobj%2Esubobject.first%2Egodly%2Ename": "John",
                    "name%2Eobj%2Esubobject.last": "Doe",
                },
                id="no-dots, no-decode-dot, multi-level-percent-encoded",
            ),
            pytest.param(
                "name.obj.subobject.first.godly.name=John&name.obj.subobject.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=False),
                {
                    "name": {
                        "obj": {
                            "subobject": {
                                "first": {"godly": {"name": "John"}},
                                "last": "Doe",
                            }
                        }
                    }
                },
                id="allow-dots, no-decode-dot, multi-level-dots",
            ),
            pytest.param(
                "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&" "name%252Eobj%252Esubobject.last=Doe",
                DecodeOptions(allow_dots=True, decode_dot_in_keys=True),
                {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}},
                id="allow-dots, decode-dot, multi-level-percent-encoded",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                None,
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="default-options",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(decode_dot_in_keys=False),
                {"name%2Eobj.first": "John", "name%2Eobj.last": "Doe"},
                id="decode_dot_in_keys=False",
            ),
            pytest.param(
                "name%252Eobj.first=John&name%252Eobj.last=Doe",
                DecodeOptions(decode_dot_in_keys=True),
                {"name.obj": {"first": "John", "last": "Doe"}},
                id="decode_dot_in_keys=True",
            ),
        ],
    )
    def test_decode_dot_keys_correctly(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result: t.Dict = decode(query) if options is None else decode(query, options)
        assert result == expected

    def test_should_decode_dot_in_key_of_dict_and_allow_enabling_dot_notation_when_decode_dot_in_keys_is_set_to_true_and_allow_dots_is_undefined(
        self,
    ) -> None:
        assert decode(
            "name%252Eobj%252Esubobject.first%252Egodly%252Ename=John&name%252Eobj%252Esubobject.last=Doe",
            DecodeOptions(decode_dot_in_keys=True),
        ) == {"name.obj.subobject": {"first.godly.name": "John", "last": "Doe"}}

    def test_parses_a_single_nested_string(self) -> None:
        assert decode("a[b]=c") == {"a": {"b": "c"}}

    def test_parses_a_double_nested_string(self) -> None:
        assert decode("a[b][c]=d") == {"a": {"b": {"c": "d"}}}

    def test_defaults_to_a_depth_of_5(self) -> None:
        assert decode("a[b][c][d][e][f][g][h]=i") == {"a": {"b": {"c": {"d": {"e": {"f": {"[g][h]": "i"}}}}}}}

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[b][c]=d", {"a": {"b": {"[c]": "d"}}}, id="single-level"),
            pytest.param("a[b][c][d]=e", {"a": {"b": {"[c][d]": "e"}}}, id="multi-level"),
        ],
    )
    def test_only_parses_one_level_when_depth_is_1(self, query: str, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, DecodeOptions(depth=1)) == expected

    @pytest.mark.parametrize(
        "query, expected",
        [
            pytest.param("a[0]=b&a[1]=c", {"a[0]": "b", "a[1]": "c"}, id="simple"),
            pytest.param(
                "a[0][0]=b&a[0][1]=c&a[1]=d&e=2",
                {
                    "a[0][0]": "b",
                    "a[0][1]": "c",
                    "a[1]": "d",
                    "e": "2",
                },
                id="nested-and-mixed",
            ),
        ],
    )
    def test_uses_original_key_when_depth_is_0(self, query: str, expected: t.Dict) -> None:
        assert decode(query, DecodeOptions(depth=0)) == expected

    def test_depth_0_normalizes_dots_before_preserving_original_key(self) -> None:
        assert decode("a.b=c", DecodeOptions(depth=0, allow_dots=True)) == {"a[b]": "c"}


class TestUnbalancedBracketKeys:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[bc=v", DecodeOptions(), {"a": {"[bc": "v"}}, id="unclosed-group"),
            pytest.param("a[=v", DecodeOptions(), {"a": {"[": "v"}}, id="bare-unclosed-bracket"),
            pytest.param("a[b][c=v", DecodeOptions(), {"a": {"b": {"[c": "v"}}}, id="after-valid-group"),
            pytest.param("a[b]c[d=v", DecodeOptions(), {"a": {"b": {"[d": "v"}}}, id="after-text"),
            pytest.param(
                "filters[customtags:Env: Prod=v",
                DecodeOptions(),
                {"filters": {"[customtags:Env: Prod": "v"}},
                id="issue-558",
            ),
            pytest.param("][a=v", DecodeOptions(), {"]": {"[a": "v"}}, id="stray-close-prefix"),
            pytest.param("a][b=v", DecodeOptions(), {"a]": {"[b": "v"}}, id="stray-close-parent"),
            pytest.param("a[b[c=v", DecodeOptions(), {"a": {"[b[c": "v"}}, id="inner-open-bracket"),
            pytest.param("a[b[c]=v", DecodeOptions(), {"a": {"[b[c]": "v"}}, id="inner-balanced-bracket"),
            pytest.param("a[b][c[d=v", DecodeOptions(), {"a": {"b": {"[c[d": "v"}}}, id="inner-open-after-valid"),
            pytest.param("[abc=v", DecodeOptions(), {"[abc": "v"}, id="bracket-prefixed"),
            pytest.param("[[]b=v", DecodeOptions(), {"[[]b": "v"}, id="nested-bracket-prefixed"),
            pytest.param(
                "a[b]c[d]e[f=v",
                DecodeOptions(depth=5),
                {"a": {"b": {"d": {"[f": "v"}}}},
                id="depth-five",
            ),
            pytest.param(
                "a[b]c[d]e[f=v",
                DecodeOptions(depth=1),
                {"a": {"b": {"[d]e[f": "v"}}},
                id="depth-one",
            ),
            pytest.param("a[bc=v", DecodeOptions(depth=0), {"a[bc": "v"}, id="depth-zero"),
            pytest.param("a.b[c=v", DecodeOptions(allow_dots=True), {"a": {"b": {"[c": "v"}}}, id="allow-dots"),
            pytest.param("a]b=v", DecodeOptions(), {"a]b": "v"}, id="stray-close-literal"),
            pytest.param("a[b]extra=v", DecodeOptions(), {"a": {"b": "v"}}, id="trailing-text"),
        ],
    )
    def test_decodes_unbalanced_brackets_leniently(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected


class TestStrictDepthOption:
    @pytest.mark.parametrize(
        "query, options, expected, raises_error",
        [
            pytest.param(
                "a[b][c][d][e][f][g][h][i]=j",
                DecodeOptions(depth=1, strict_depth=True),
                None,
                True,
                id="strict-depth-exceeds-objects",
            ),
            pytest.param(
                "a[0][1][2][3][4]=b",
                DecodeOptions(depth=3, strict_depth=True),
                None,
                True,
                id="strict-depth-exceeds-lists",
            ),
            pytest.param(
                "a[b][c][0][d][e]=f", DecodeOptions(depth=3, strict_depth=True), None, True, id="strict-depth-mixed"
            ),
            pytest.param(
                "a[b][c][d][e]=true&a[b][c][d][f]=42",
                DecodeOptions(depth=3, strict_depth=True),
                None,
                True,
                id="strict-depth-different-values",
            ),
            pytest.param(
                "a[b][c][d][e]=true&a[b][c][d][f]=42",
                DecodeOptions(depth=0, strict_depth=True),
                None,
                False,
                id="depth-0-no-error",
            ),
            pytest.param(
                "a[b]=c", DecodeOptions(depth=1, strict_depth=True), {"a": {"b": "c"}}, False, id="within-strict-depth"
            ),
            pytest.param(
                "a[b][c][d][e][f][g][h][i]=j",
                DecodeOptions(depth=1, strict_depth=False),
                {"a": {"b": {"[c][d][e][f][g][h][i]": "j"}}},
                False,
                id="no-strict-depth-objects",
            ),
            pytest.param(
                "a[b]=c",
                DecodeOptions(depth=1, strict_depth=False),
                {"a": {"b": "c"}},
                False,
                id="no-strict-depth-within",
            ),
            pytest.param(
                "a[b][c]=d",
                DecodeOptions(depth=2, strict_depth=True),
                {"a": {"b": {"c": "d"}}},
                False,
                id="exact-strict-depth",
            ),
        ],
    )
    def test_strict_depth_option(
        self, query: str, options: DecodeOptions, expected: t.Optional[t.Mapping[str, t.Any]], raises_error: bool
    ) -> None:
        if raises_error:
            with pytest.raises(IndexError):
                decode(query, options)
        else:
            result = decode(query, options)
            if expected is not None:
                assert result == expected


class TestCSharpParityEncodedDotBehavior:
    def test_top_level_allowdots_true_decodedot_true_splits_plain_and_encoded_dot(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a.b=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_allowdots_true_decodedot_false_encoded_dot_also_splits(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_invalid_allowdots_false_decodedot_true_raises(self) -> None:
        with pytest.raises(ValueError):
            decode("a%2Eb=c", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_bracket_segment_maps_to_dot_when_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_bracket_segment_percent_decoding_inside_brackets_when_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        # Note: key-decoder percent-decodes inside brackets, so %2E → "."
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_value_tokens_always_decode_percent2E_to_dot(self) -> None:
        assert decode("x=%2E") == {"x": "."}

    def test_latin1_allowdots_true_decodedot_true_matches_utf8(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, charset=Charset.LATIN1)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}

    def test_latin1_allowdots_true_decodedot_false_also_splits_top_level_and_decodes_inside_brackets(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False, charset=Charset.LATIN1)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}

    def test_percent_decoding_applies_inside_brackets_when_decoding_keys(self) -> None:
        # Kotlin's DecodeOptions.decode(KEY) equivalent behavior exercised via full parse:
        # %2E inside a bracket segment becomes '.' regardless of allow_dots
        o1 = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        o2 = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a[%2Eb]=x", o1) == {"a": {".b": "x"}}
        assert decode("a[b%2Ec]=x", o1) == {"a": {"b.c": "x"}}
        assert decode("a[%2Eb]=x", o2) == {"a": {".b": "x"}}
        assert decode("a[b%2Ec]=x", o2) == {"a": {"b.c": "x"}}

    def test_mixed_case_encoded_brackets_plus_encoded_dot_after_brackets(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # Uppercase
        assert decode("a%5Bb%5D%5Bc%5D%2Ed=x", opt) == {"a": {"b": {"c": {"d": "x"}}}}
        # Lowercase
        assert decode("a%5bb%5d%5bc%5d%2ed=x", opt) == {"a": {"b": {"c": {"d": "x"}}}}

    def test_nested_brackets_inside_a_segment_balanced_as_one_segment(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # "a[b%5Bc%5D].e=x" → key "b[c]" stays a single segment; then ".e" splits (allow_dots)
        assert decode("a[b%5Bc%5D].e=x", opt) == {"a": {"b[c]": {"e": "x"}}}

    def test_mixed_case_encoded_brackets_and_encoded_dot_with_inconsistent_options_raises(self) -> None:
        with pytest.raises(ValueError):
            decode("a%5Bb%5D%5Bc%5D%2Ed=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_top_level_encoded_dot_splits_when_allowdots_true_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_encoded_dot_also_splits_when_allowdots_true_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a": {"b": "c"}}

    def test_top_level_encoded_dot_does_not_split_when_allowdots_false_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a.b": "c"}

    def test_bracket_then_encoded_dot_to_next_segment_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[b]%2Ec=x", opt) == {"a": {"b": {"c": "x"}}}
        assert decode("a[b]%2ec=x", opt) == {"a": {"b": {"c": "x"}}}

    def test_mixed_case_top_level_encoded_dot_then_bracket_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        # a dot before a bracket group stays in the key (Node qs 6.17.2): the decoder turns `%2E` into a literal dot
        assert decode("a%2E[b]=x", opt) == {"a.": {"b": "x"}}

    def test_top_level_lowercase_encoded_dot_splits_when_allowdots_true_decodedot_false(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2eb=c", opt) == {"a": {"b": "c"}}

    def test_dot_before_index_with_allowdots_true_index_remains_index(self) -> None:
        opt = DecodeOptions(allow_dots=True)
        assert decode("foo[0].baz[0]=15&foo[0].bar=2", opt) == {"foo": [{"baz": ["15"], "bar": "2"}]}

    def test_trailing_dot_ignored_when_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True)
        assert decode("user.email.=x", opt) == {"user": {"email": "x"}}

    def test_bracket_segment_encoded_dot_mapped_to_dot_when_decodedot_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a[%2E]=x", opt) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_top_level_encoded_dot_before_bracket_lowercase_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a%2e[b]=x", opt) == {"a.": {"b": "x"}}

    def test_plain_dot_before_bracket_with_allowdots_true(self) -> None:
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("a.[b]=x", opt) == {"a.": {"b": "x"}}

    def test_kind_aware_decoder_receives_key_for_top_level_and_bracketed_keys(self) -> None:
        calls: t.List[t.Tuple[t.Optional[str], DecodeKind]] = []

        def _decoder(s: t.Optional[str], charset: t.Optional[Charset], *, kind: DecodeKind = DecodeKind.VALUE) -> t.Any:
            calls.append((s, kind))
            return s

        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True, decoder=_decoder)
        # Ensure the decoder is invoked for both key forms without tripping F601 on duplicate dict keys.
        assert bool(decode("a%2Eb=c&a[b]=d", opt))  # no-op: just ensure the call executes

        # Confirm both KEY invocations observed: raw top-level key and raw bracketed key
        assert any(k == DecodeKind.KEY and (s == "a%2Eb" or s == "a[b]") for (s, k) in calls)
        assert any(k == DecodeKind.VALUE and (s == "c" or s == "d") for (s, k) in calls)


class TestAdditionalDotEncodingParity:
    def test_allowdots_false_decodedot_false_encoded_dots_decode_to_literal_no_split(self) -> None:
        # allowDots=false, decodeDotInKeys=false: encoded dots decode to literal '.'; no dot-splitting
        opt = DecodeOptions(allow_dots=False, decode_dot_in_keys=False)
        assert decode("a%2Eb=c", opt) == {"a.b": "c"}
        assert decode("a%2eb=c", opt) == {"a.b": "c"}

    def test_allowdots_true_decodedot_false_double_encoded_preserved_inside_segments(self) -> None:
        # allowDots=true, decodeDotInKeys=false: double-encoded dots are preserved inside segments; encoded and plain dots split
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        # Plain dot splits
        assert decode("a.b=c", opt) == {"a": {"b": "c"}}
        # Encoded dot stays encoded inside first segment (no extra split)
        assert decode("name%252Eobj.first=John", opt) == {"name%2Eobj": {"first": "John"}}
        # Lowercase variant inside first segment ("a%2eb.c=d")
        assert decode("a%2eb.c=d", opt) == {"a": {"b": {"c": "d"}}}

    def test_allowdots_true_decodedot_true_encoded_dots_become_literal_inside_segment(self) -> None:
        # allowDots=true, decodeDotInKeys=true: encoded dots become literal '.' inside a segment (no extra split)
        opt = DecodeOptions(allow_dots=True, decode_dot_in_keys=True)
        assert decode("name%252Eobj.first=John", opt) == {"name.obj": {"first": "John"}}
        # Double-encoded single segment becomes a literal dot after post-split mapping
        assert decode("a%252Eb=c", opt) == {"a.b": "c"}
        # Lowercase mapping as well in a bracket segment
        assert decode("a[%2e]=x", opt) == {"a": {".": "x"}}

    def test_bracket_segment_percent2e_mapped_based_on_decodedotinkeys_case_insensitive(self) -> None:
        # When disabled, percent-decoding inside brackets yields '.' (no extra split)
        assert decode("a[%2E]=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=False)) == {"a": {".": "x"}}
        assert decode("a[%2e]=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a": {".": "x"}}
        # When enabled, convert to '.' regardless of case
        assert decode("a[%2E]=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=True)) == {"a": {".": "x"}}
        # Inconsistent options should raise at construction; mirrored here via the call
        with pytest.raises(ValueError):
            decode("a[%2e]=x", DecodeOptions(allow_dots=False, decode_dot_in_keys=True))

    def test_bare_key_behavior_matches_key_decoding_path(self) -> None:
        # allowDots=false → %2E decodes to '.'; no splitting because allowDots=false; strict null → None
        opt1 = DecodeOptions(allow_dots=False, decode_dot_in_keys=False, strict_null_handling=True)
        assert decode("a%2Eb", opt1) == {"a.b": None}
        # allowDots=true & decodeDotInKeys=false → keep %2E inside key segment (no extra split); empty value default
        opt2 = DecodeOptions(allow_dots=True, decode_dot_in_keys=False)
        assert decode("a%2Eb", opt2) == {"a": {"b": ""}}

    def test_depth_zero_with_allowdots_true_does_not_split_key(self) -> None:
        # qs normalizes allowDots notation before preserving the full depth=0 key.
        opt = DecodeOptions(allow_dots=True, depth=0)
        assert decode("a.b=c", opt) == {"a[b]": "c"}

    def test_top_level_dot_to_bracket_guardrails_leading_trailing_double(self) -> None:
        # Leading dot: ".a" should yield {"a": ...} when allowDots=true
        assert decode(".a=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a": "x"}

        # Trailing dot: "a." should NOT create an empty bracket segment; remains literal
        assert decode("a.=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a.": "x"}

        # Double dots: only the second dot (before a token) causes a split; the empty middle segment is preserved
        # as a literal dot in the parent key (no [] is created)
        assert decode("a..b=x", DecodeOptions(allow_dots=True, decode_dot_in_keys=False)) == {"a.": {"b": "x"}}

    def test_regex_delimiter_without_limit_uses_regex_split(self) -> None:
        options = DecodeOptions(parameter_limit=float("inf"), delimiter=re.compile(r"[;&]"))
        assert decode("a=1;b=2", options) == {"a": "1", "b": "2"}

    def test_regex_delimiter_with_limit_raises_when_exceeded(self) -> None:
        options = DecodeOptions(parameter_limit=1, raise_on_limit_exceeded=True, delimiter=re.compile(r"[;&]"))
        with pytest.raises(ValueError, match="Parameter limit exceeded"):
            decode("a=1&b=2", options)

    def test_decoder_skips_pairs_when_key_decode_returns_none(self) -> None:
        def dropping_decoder(token: t.Optional[str], charset: t.Optional[Charset]) -> t.Optional[str]:
            if token in {"dropNoEquals", "drop"}:
                return None
            return token

        opts = DecodeOptions(decoder=None, legacy_decoder=dropping_decoder)
        assert decode("dropNoEquals&drop=1&keep=2", opts) == {"keep": "2"}

    def test_parse_object_estimates_list_length_for_numeric_parent(self) -> None:
        options = DecodeOptions()
        chain = ["0", "[]"]
        val = [["x", "y"]]
        result = _parse_object(chain, val, options, True)
        assert result == {"0": [["x", "y"]]}


class TestSplitKeySegmentationRemainder:
    def test_no_remainder_when_within_depth(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a[b][c]", allow_dots=False, max_depth=3, strict_depth=False)
        assert segs == ["a", "[b]", "[c]"]

    def test_double_bracket_remainder_allowdots_depth1(self) -> None:
        # Dot → bracket happens first; with max_depth=1, the remainder is wrapped as a single
        # synthetic segment using double brackets (opaque to downstream consumers).
        segs = DecodeUtils.split_key_into_segments("a.b.c", allow_dots=True, max_depth=1, strict_depth=False)
        assert segs == ["a", "[b]", "[[c]]"]

    def test_double_bracket_remainder_for_bracket_input(self) -> None:
        # For bracketed input, the remainder beyond depth is also wrapped as one segment
        # (e.g. "a[b][c][d]" with max_depth=2 → ["a", "[b]", "[[c][d]]"]).
        segs = DecodeUtils.split_key_into_segments("a[b][c][d]", allow_dots=False, max_depth=2, strict_depth=False)
        assert segs == ["a", "[b]", "[c]", "[[d]]"]

    def test_strict_depth_overflow_raises_for_well_formed(self) -> None:
        # Well-formed keys that exceed max_depth should raise when strict_depth=True.
        with pytest.raises(IndexError):
            DecodeUtils.split_key_into_segments("a[b][c][d]", allow_dots=False, max_depth=1, strict_depth=True)

    def test_unterminated_group_does_not_raise_under_strict_depth(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a[b[c", allow_dots=False, max_depth=5, strict_depth=True)
        assert segs == ["a", "[[b[c]"]

    def test_depth_zero_normalizes_dots_before_preserving_segment(self) -> None:
        segs = DecodeUtils.split_key_into_segments("a.b", allow_dots=True, max_depth=0, strict_depth=False)
        assert segs == ["a[b]"]
