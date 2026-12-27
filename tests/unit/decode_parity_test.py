"""Compatibility cases for bracket parsing, numeric entities and decoder callbacks."""

import typing as t

import pytest

from qs_codec import Charset, DecodeOptions, Duplicates, decode
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.models.overflow_dict import CommaOverflowDict, OverflowDict
from qs_codec.utils.decode_utils import DecodeUtils


class TestRulesBAndDDecodeParity:
    def test_u3_empty_bracket_key_anchored_at_split_point(self) -> None:
        # `[]=` inside value must NOT bypass duplicates policy or double-wrap comma arrays
        assert decode("a[b]=1&a[b]=2[]=3", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": {"b": "1"}}
        assert decode("a[b]=1&a[b]=2[]=3", DecodeOptions(duplicates=Duplicates.LAST)) == {"a": {"b": "2[]=3"}}
        assert decode("a[b]=1,2[]=3", DecodeOptions(comma=True)) == {"a": {"b": ["1", "2[]=3"]}}
        # Bare `a[]` without `=` combines regardless of `duplicates` (Node qs 6.17.2)
        assert decode("a[]&a[]", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": ["", ""]}
        assert decode("a[]&a[]", DecodeOptions(duplicates=Duplicates.LAST)) == {"a": ["", ""]}
        # Mixed percent-encoded empty brackets at split point combine regardless of duplicates/parse_lists
        assert decode("a%5B]=1&a[%5d=2", DecodeOptions(duplicates=Duplicates.FIRST)) == {"a": ["1", "2"]}
        assert decode("a%5B]=1&a[%5d=2", DecodeOptions(parse_lists=False, duplicates=Duplicates.FIRST)) == {
            "a": {"0": ["1", "2"]},
        }
        assert decode("[]=1&[]=2", DecodeOptions(duplicates=Duplicates.FIRST)) == {"0": "1", "1": "2"}

    def test_u23_parse_lists_false_retains_outer_zero_wrapper_on_overflow(self) -> None:
        assert decode("a[]=b", DecodeOptions(parse_lists=False)) == {"a": {"0": "b"}}
        assert decode("a[]=1&a[]=2&a[]=3", DecodeOptions(parse_lists=False, list_limit=2)) == {
            "a": {"0": {"0": "1", "1": "2", "2": "3"}},
        }

    def test_u6_top_level_dots_and_stray_closing_bracket(self) -> None:
        opts = DecodeOptions(allow_dots=True)
        assert decode("outer[a.b]=1", opts) == {"outer": {"a.b": "1"}}
        assert decode("a].b=c", opts) == {"a]": {"b": "c"}}
        assert decode("a]].b[c.d]=e", opts) == {"a]]": {"b": {"c.d": "e"}}}

    def test_u7_decode_percent_free_fast_path(self) -> None:
        assert DecodeUtils.decode("plain", Charset.UTF8) == "plain"
        assert DecodeUtils.decode("a+b+c", Charset.UTF8) == "a b c"
        assert DecodeUtils.decode("plain", Charset.LATIN1) == "plain"
        assert DecodeUtils.decode("a+b+c", Charset.LATIN1) == "a b c"

    def test_u12_bracket_equals_split_and_comma_semantics(self) -> None:
        assert decode("a=b[c]=d") == {"a=b": {"c": "d"}}
        # an encoded bracket after the first `=` belongs to the value (Node qs 6.17.2)
        assert decode("q=%5B1%5D=2") == {"q": "[1]=2"}
        assert decode("role=guest%5Bx%5Dy%5D=z") == {"role": "guest[x]y]=z"}
        assert decode("role=guest%5D=admin") == {"role": "guest]=admin"}
        assert decode("a[]=b,c&a[]=d", DecodeOptions(comma=True)) == {"a": [["b", "c"], "d"]}
        assert decode("a=b,c&a=d", DecodeOptions(comma=True)) == {"a": ["b", "c", "d"]}

    def test_u16_list_limit_zero_negative_and_non_combining_duplicates(self) -> None:
        for limit in (0, -1):
            opts = DecodeOptions(list_limit=limit, raise_on_limit_exceeded=True)
            assert decode("a=1", opts) == {"a": "1"}
            assert decode("a=1&b=2", opts) == {"a": "1", "b": "2"}

            empty_opts = DecodeOptions(list_limit=limit, allow_empty_lists=True, raise_on_limit_exceeded=True)
            assert decode("a[]=", empty_opts) == {"a": []}

            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[]=b", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[]=", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a[0]=b", opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode("a=b,c", DecodeOptions(comma=True, list_limit=limit, raise_on_limit_exceeded=True))

        # Non-combining duplicates do not pass prior comma list length into _parse_array_value
        first_opts = DecodeOptions(comma=True, list_limit=2, duplicates=Duplicates.FIRST, raise_on_limit_exceeded=True)
        last_opts = DecodeOptions(comma=True, list_limit=2, duplicates=Duplicates.LAST, raise_on_limit_exceeded=True)
        assert decode("a=x,y&a=z", first_opts) == {"a": ["x", "y"]}
        assert decode("a=x,y&a=z", last_opts) == {"a": "z"}

        # Incoming oversized comma group MUST still raise under FIRST and LAST
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=1&a=2,3,4", first_opts)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=1&a=2,3,4", last_opts)
        # Bracket array assignments still combine and enforce list limit even under FIRST
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[]=x&a[]=y&a[]=z", first_opts)

    def test_u17_interpret_numeric_entities_preserves_comma_lists_and_overflow(self) -> None:
        opts = DecodeOptions(comma=True, charset=Charset.LATIN1, interpret_numeric_entities=True)
        assert decode("a=b,%26%239786%3B", opts) == {"a": ["b", "☺"]}
        assert decode("a=,%26%239786%3B,", opts) == {"a": ["", "☺", ""]}
        assert decode("a=x,%26%2344%3B,y", opts) == {"a": ["x", ",", "y"]}
        assert decode(
            "utf8=%26%2310003%3B&a=1,%26%239786%3B",
            DecodeOptions(comma=True, charset_sentinel=True, interpret_numeric_entities=True),
        ) == {"a": ["1", "☺"]}

        # Preserve falsy custom-decoder results (None, 0, False, "") while interpreting truthy elements
        mapping: t.Dict[str, t.Any] = {"n": None, "z": 0, "f": False, "e": "", "s": "&#9786;", "num": 42}
        custom_opts = DecodeOptions(
            comma=True,
            charset=Charset.LATIN1,
            interpret_numeric_entities=True,
            decoder=lambda s, charset, kind=DecodeKind.VALUE: (
                mapping.get(s, s) if kind == DecodeKind.VALUE and s is not None else s
            ),
        )
        assert decode("a=n,z,f,e,s,num", custom_opts) == {"a": [None, 0, False, "", "☺", "42"]}

        # F06: CommaOverflowDict decodes & interprets elements before wrapping and preserves marker
        ov_opts = DecodeOptions(comma=True, list_limit=2, charset=Charset.LATIN1, interpret_numeric_entities=True)
        ov_res = decode("a=b,c%20d,e%2Bf", ov_opts)
        assert ov_res == {"a": {"0": "b", "1": "c d", "2": "e+f"}}
        assert isinstance(ov_res["a"], CommaOverflowDict)

        ov_ent = decode("a=%26%239786%3B,%26%23128512%3B,ok", ov_opts)
        assert ov_ent == {"a": {"0": "☺", "1": "😀", "2": "ok"}}
        assert isinstance(ov_ent["a"], CommaOverflowDict)

        dup_right = decode("a=x&a=b,c%20d,e%2Bf", ov_opts)
        # An oversized comma group appended to a value is spread after it, in one flat overflow mapping (6.17.2)
        assert dup_right == {"a": {"0": "x", "1": "b", "2": "c d", "3": "e+f"}}
        assert isinstance(dup_right["a"], OverflowDict)

        dup_left = decode("a=b,c%20d,e%2Bf&a=x", ov_opts)
        assert dup_left == {"a": {"0": "b", "1": "c d", "2": "e+f", "3": "x"}}
        assert isinstance(dup_left["a"], CommaOverflowDict)

    def test_u18_decode_dot_in_keys_case_insensitive(self) -> None:
        opts = DecodeOptions(decode_dot_in_keys=True)
        assert decode("a%252Eb.c%252ed=1", opts) == {"a.b": {"c.d": "1"}}
        raw_opts = DecodeOptions(decode_dot_in_keys=True, decoder=lambda s, charset: s)
        assert decode("a%2Eb[c%2ed]=1", raw_opts) == {"a.b": {"c.d": "1"}}

    def test_u20_depth_zero_single_wrapping_bracket(self) -> None:
        opts = DecodeOptions(depth=0)
        assert decode("[a]=b", opts) == {"a": "b"}
        assert decode("[[toString]]=foo", opts) == {"[toString]": "foo"}
        assert decode("x[toString]=foo", opts) == {"x[toString]": "foo"}
        assert decode("[abc=v", opts) == {"[abc": "v"}
        assert decode("[a]b=foo", opts) == {"[a]b": "foo"}
        assert decode(
            "[a]=p+q&a=",
            DecodeOptions(depth=0, duplicates=Duplicates.FIRST, list_limit=0),
        ) == {"a": {"0": "p q", "1": ""}}
        # An empty value is kept, like any other value, when it meets an existing one.
        assert decode("a[]=1&a=&b[21]=x&b=") == {"a": ["1", ""], "b": {"21": "x", "22": ""}}

    def test_u24_interpret_numeric_entities_astral_and_bounded_ascii(self) -> None:
        opts = DecodeOptions(charset=Charset.LATIN1, interpret_numeric_entities=True)
        # Astral code points 0x10000..=0x10FFFF
        assert decode("a=%26%2365536%3B", opts) == {"a": "\U00010000"}
        assert decode("a=%26%23128512%3B", opts) == {"a": "😀"}
        assert decode("a=%26%231114111%3B", opts) == {"a": "\U0010ffff"}
        # Leading zeros including all-zero fallback
        assert decode("a=%26%230%3B&b=%26%230000%3B", opts) == {"a": "\x00", "b": "\x00"}
        assert decode("a=%26%2300000000009786%3B", opts) == {"a": "☺"}
        assert decode(f"a=%26%23{'0' * 5000}65%3B", opts) == {"a": "A"}
        # Out-of-range > 0x10FFFF is U+FFFD (Decision A, as Node qs 6.17.2), without a 4300-digit ValueError
        assert decode("a=%26%231114112%3B", opts) == {"a": "\ufffd"}
        assert decode("a=%26%239999999%3B", opts) == {"a": "\ufffd"}
        huge = "9" * 5000
        assert decode(f"a=%26%23{huge}%3B", opts) == {"a": "\ufffd"}
        # Non-ASCII Unicode digits (Arabic-Indic) are not matched
        arabic_entity = "&#\u0669\u0667\u0668\u0666;"
        assert decode("a=%26%23\u0669\u0667\u0668\u0666%3B", opts) == {"a": arabic_entity}
        # UTF-16 unpaired surrogates (0xD800..=0xDFFF) become U+FFFD (Decision A),
        # while adjacent valid high+low surrogate pairs combine into one Unicode astral scalar
        # (matching Latin-1 encoder output -> UTF-8 round-trip) and adjacent valid BMP scalars decode.
        assert decode("a=%26%2355295%3B&b=%26%2355296%3B&c=%26%2357343%3B&d=%26%2357344%3B", opts) == {
            "a": "\ud7ff",
            "b": "\ufffd",
            "c": "\ufffd",
            "d": "\ue000",
        }
        assert decode("a=%26%2355296%3B", opts)["a"].encode("utf-8") == b"\xef\xbf\xbd"
        assert decode(
            "a=%26%2355296%3B%26%2356320%3B"
            "&b=%26%2355357%3B%26%2356832%3B"
            "&c=%26%2356319%3B%26%2357343%3B"
            "&d=pre%26%2300055357%3B%26%2300056832%3Bpost"
            "&e=%26%2355357%3B%26%2355357%3B%26%2356832%3B"
            "&f=%26%2355357%3Bx%26%2356832%3B"
            "&g=%26%2356832%3B%26%2355357%3B"
            "&h=plain%26%23notnum%3B",
            opts,
        ) == {
            "a": "\U00010000",
            "b": "😀",
            "c": "\U0010ffff",
            "d": "pre😀post",
            "e": "\ufffd😀",
            "f": "\ufffdx\ufffd",
            "g": "\ufffd\ufffd",
            "h": "plain&#notnum;",
        }
        # Latin-1 -> interpret_numeric_entities -> UTF-8 transcoding round-trip across all formats
        from qs_codec import EncodeOptions, Format, encode

        for fmt in (Format.RFC3986, Format.RFC1738, Format.WHATWG):
            for ch in ("\U00010000", "😀", "\U0010ffff"):
                latin1_wire = encode({"a": ch}, EncodeOptions(charset=Charset.LATIN1, format=fmt))
                decoded = decode(latin1_wire, opts)
                assert decoded == {"a": ch}
                assert decoded["a"].encode("utf-8") == ch.encode("utf-8")
                utf8_wire = encode(decoded, EncodeOptions(charset=Charset.UTF8, format=fmt))
                assert utf8_wire == encode({"a": ch}, EncodeOptions(charset=Charset.UTF8, format=fmt))

    def test_u17_custom_decoder_nan_preserved_under_interpret_numeric_entities(self) -> None:
        import math

        def nan_decoder(val: t.Optional[str], _charset: t.Optional[Charset] = None) -> t.Any:
            return float("nan") if val == "nan" else val

        opts = DecodeOptions(
            comma=True,
            charset=Charset.LATIN1,
            interpret_numeric_entities=True,
            decoder=nan_decoder,
        )
        comma_res = decode("a=nan,b", opts)
        assert isinstance(comma_res["a"], list)
        assert isinstance(comma_res["a"][0], float) and math.isnan(comma_res["a"][0])
        assert comma_res["a"][1] == "b"

        scalar_res = decode("a=nan", opts)
        assert isinstance(scalar_res["a"], float) and math.isnan(scalar_res["a"])

    def test_copy_input_pins_lazy_mapping_containers_against_id_reuse(self) -> None:
        from collections.abc import Mapping as AbcMapping

        class LazyItem(AbcMapping):  # type: ignore[type-arg]
            def __init__(self, label: str) -> None:
                self._label = label

            def __iter__(self) -> t.Iterator[str]:
                return iter(("value", "wrapped"))

            def __len__(self) -> int:
                return 2

            def __getitem__(self, key: str) -> t.Any:
                if key == "value":
                    return {"label": self._label}
                if key == "wrapped":
                    return ({"tuple_label": self._label},)
                raise KeyError(key)

        out = decode({"left": LazyItem("left"), "right": LazyItem("right")})
        assert out["left"]["value"]["label"] == "left"
        assert out["right"]["value"]["label"] == "right"
        assert out["left"]["value"] is not out["right"]["value"]
        assert out["left"]["wrapped"][0]["tuple_label"] == "left"
        assert out["right"]["wrapped"][0]["tuple_label"] == "right"
        assert out["left"]["wrapped"][0] is not out["right"]["wrapped"][0]

    def test_merge_accepts_large_python_integers_without_float_overflow(self) -> None:
        huge = 10**400
        assert decode({"a": "x", "[a]": huge}) == {"a": ["x", huge]}

    def test_numeric_root_current_list_length_lists_utf16_strings_and_d10(self) -> None:
        strict = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True)
        strict_no_lists = DecodeOptions(list_limit=1, raise_on_limit_exceeded=True, parse_lists=False)

        for opts in (strict, strict_no_lists):
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": [["a", "b"]]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": [("a", "b")]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": ["ab"]}, opts)
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode({"0[]": ["😀"]}, opts)

        # Non-canonical, bracketed, non-numeric, or out-of-range parent keys do not trigger
        assert decode({"[0][]": [["a", "b"]]}, strict) == {"0": [["a", "b"]]}
        assert decode({"a[0][]": [["a", "b"]]}, strict) == {"a": [[["a", "b"]]]}
        assert decode({"00[]": [["a", "b"]]}, strict) == {"00": [["a", "b"]]}
        assert decode({"+0[]": [["a", "b"]]}, strict) == {"+0": [["a", "b"]]}
        assert decode({"9007199254740992[]": [["a", "b"]]}, strict) == {"9007199254740992": [["a", "b"]]}

        # Non-sequence entries (int/None/bool/dict) do not raise TypeError or measure dict length (D10)
        assert decode({"0[]": [1]}, strict) == {"0": [1]}
        assert decode({"0[]": [None]}, strict) == {"0": [None]}
        assert decode({"0[]": [True]}, strict) == {"0": [True]}
        assert decode({"0[]": [{"a": 1, "b": 2}]}, strict) == {"0": [{"a": 1, "b": 2}]}
        assert decode({"0[]": [{"length": 1}]}, strict) == {"0": [{"length": 1}]}
        assert decode({"map[]": ["x"]}, strict) == {"map": ["x"]}

    def test_legacy_strict_merge_false_non_string_scalar_enforces_limits_and_preserves_identity(self) -> None:
        # Caller input isolation and shared alias preservation at limit 2 and soft limit 1
        shared: t.Dict[str, t.Any] = {"k": "v"}
        res_list = decode(
            {"a": shared, "alias": shared, "[a]": 7},
            DecodeOptions(strict_merge=False, list_limit=2),
        )
        assert res_list == {"a": [{"k": "v"}, 7], "alias": {"k": "v"}}
        assert type(res_list["a"]) is list
        assert res_list["a"][0] is res_list["alias"]
        assert res_list["a"][0] is not shared
        assert shared == {"k": "v"}

        res_soft = decode(
            {"a": shared, "alias": shared, "[a]": 7},
            DecodeOptions(strict_merge=False, list_limit=1),
        )
        assert res_soft == {"a": {"0": {"k": "v"}, "1": 7}, "alias": {"k": "v"}}
        assert isinstance(res_soft["a"], OverflowDict)
        assert res_soft["a"]["0"] is res_soft["alias"]
        assert res_soft["a"]["0"] is not shared

        # Strict limit enforcement rejects immediately
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode(
                {"a": shared, "[a]": 7},
                DecodeOptions(strict_merge=False, list_limit=1, raise_on_limit_exceeded=True),
            )

        # Self-cycle identity preserved under both list and soft OverflowDict outcomes
        cyclic: t.Dict[str, t.Any] = {}
        cyclic["self"] = cyclic
        cyc_list = decode({"a": cyclic, "[a]": 7}, DecodeOptions(strict_merge=False, list_limit=2))
        assert cyc_list["a"][1] == 7
        assert cyc_list["a"][0] is not cyclic
        assert cyc_list["a"][0]["self"] is cyc_list["a"][0]

        cyc_soft = decode({"a": cyclic, "[a]": 7}, DecodeOptions(strict_merge=False, list_limit=1))
        assert isinstance(cyc_soft["a"], OverflowDict)
        assert cyc_soft["a"]["1"] == 7
        assert cyc_soft["a"]["0"] is not cyclic
        assert cyc_soft["a"]["0"]["self"] is cyc_soft["a"]["0"]

        # Third merge into both plain list and soft OverflowDict
        assert decode(
            {"a": {"k": "v"}, "[a]": 7, "a[2]": 8},
            DecodeOptions(strict_merge=False, list_limit=3),
        ) == {"a": [{"k": "v"}, 7, 8]}
        assert decode(
            {"a": {"k": "v"}, "[a]": 7, "a[2]": 8},
            DecodeOptions(strict_merge=False, list_limit=1),
        ) == {"a": {"0": {"k": "v"}, "1": 7, "2": 8}}
