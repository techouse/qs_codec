"""Compatibility cases for comma lists, callbacks and character encoding."""

import typing as t

from qs_codec import Charset, DecodeOptions, EncodeOptions, Format, ListFormat, decode, encode
from qs_codec.utils.encode_utils import EncodeUtils


class TestRuleCEncodeParity:
    def test_u8_latin1_encodes_plus_sign_and_round_trips(self) -> None:
        encoded = encode({"a+b": "c+d"}, EncodeOptions(charset=Charset.LATIN1))
        assert encoded == "a%2Bb=c%2Bd"
        assert decode(encoded, DecodeOptions(charset=Charset.LATIN1)) == {"a+b": "c+d"}

    def test_u9_comma_encode_values_only_skips_none_and_passes_encoder_args(self) -> None:
        seen_calls: t.List[t.Tuple[t.Any, t.Optional[Charset], t.Optional[Format]]] = []

        def custom_encoder(value: t.Any, charset: t.Optional[Charset], fmt: t.Optional[Format]) -> str:
            seen_calls.append((value, charset, fmt))
            return EncodeUtils.encode(value, charset, fmt)

        result = encode(
            {"a": ["b c", None, "d+e"]},
            EncodeOptions(
                list_format=ListFormat.COMMA,
                encode_values_only=True,
                charset=Charset.LATIN1,
                format=Format.WHATWG,
                encoder=custom_encoder,
            ),
        )
        assert result == "a=b+c,,d%2Be"
        assert seen_calls == [
            ("b c", Charset.LATIN1, Format.WHATWG),
            ("d+e", Charset.LATIN1, Format.WHATWG),
        ]
        # Node qs 6.17.2 writes the separator as a literal comma even without encode_values_only; each item is encoded
        assert encode({"a": ["b", "c"]}, EncodeOptions(list_format=ListFormat.COMMA)) == "a=b,c"
        assert encode({"a": ["b,c", "d"]}, EncodeOptions(list_format=ListFormat.COMMA)) == "a=b%2Cc,d"

    def test_u10_encode_dot_in_keys_preserves_structural_separators_at_depth_3(self) -> None:
        data = {"a.b": {"c.d": {"e.f": "x"}}}
        encoded_dots = encode(data, EncodeOptions(allow_dots=True, encode_dot_in_keys=True))
        assert encoded_dots == "a%252Eb.c%252Ed.e%252Ef=x"
        assert decode(encoded_dots, DecodeOptions(decode_dot_in_keys=True)) == data

        assert encode(data, EncodeOptions(allow_dots=False, encode_dot_in_keys=True)) == "a%252Eb%5Bc.d%5D%5Be.f%5D=x"
        assert encode({"a": {"b": {"c": "d"}}}, EncodeOptions(allow_dots=True, encode_dot_in_keys=True)) == "a.b.c=d"

        seen_prefixes: t.List[str] = []

        def recorder(prefix: str, val: t.Any) -> t.Any:
            seen_prefixes.append(prefix)
            return val

        assert (
            encode(
                {"a": {"b": {"c": "d"}}},
                EncodeOptions(allow_dots=True, encode_dot_in_keys=True, filter=recorder),
            )
            == "a.b.c=d"
        )
        assert seen_prefixes == ["", "a", "a.b", "a.b.c"]

    def test_u13_allow_empty_lists_encodes_and_formats_prefix_with_literal_brackets(self) -> None:
        assert encode({"a&b": []}, EncodeOptions(allow_empty_lists=True)) == "a%26b[]"
        assert encode({"a=b": []}, EncodeOptions(allow_empty_lists=True)) == "a%3Db[]"
        assert encode({"a": {"b": []}}, EncodeOptions(allow_empty_lists=True)) == "a%5Bb%5D[]"
        assert encode({"a": {"b": []}}, EncodeOptions(allow_empty_lists=True, encode_values_only=True)) == "a[b][]"
        # Formatter runs even when encode=False or encode_values_only=True
        assert (
            encode({"a%20b": []}, EncodeOptions(allow_empty_lists=True, encode=False, format=Format.RFC1738)) == "a+b[]"
        )
        assert (
            encode(
                {"a%20b": []},
                EncodeOptions(allow_empty_lists=True, encode_values_only=True, format=Format.RFC1738),
            )
            == "a+b[]"
        )
        assert encode({"a b": []}, EncodeOptions(allow_empty_lists=True, format=Format.WHATWG)) == "a+b[]"
        # Custom encoder is called on prefix while trailing [] stays literal
        assert (
            encode(
                {"a b": []},
                EncodeOptions(allow_empty_lists=True, encoder=lambda v, _c, _f: f"<{v}>"),
            )
            == "<a b>[]"
        )

    def test_u14_encode_lone_surrogates_as_replacement_char(self) -> None:
        assert encode({"a": "\ud800"}) == "a=%EF%BF%BD"
        assert encode({"a": "\udc00"}) == "a=%EF%BF%BD"
        assert encode({"a": "\ud800x"}) == "a=%EF%BF%BDx"
        assert encode({"a": "\ud800\ud800\udc00"}) == "a=%EF%BF%BD%F0%90%80%80"
        assert encode({"a": "a" * 1023 + "😀"}) == f"a={'a' * 1023}%F0%9F%98%80"

    def test_u15_format_whatwg_utf8_and_latin1_contracts(self) -> None:
        # Full ASCII 0x00..0x7F verification against WHATWG URLSearchParams serializer
        whatwg_unencoded = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._*")
        for byte_val in range(0x80):
            ch = chr(byte_val)
            expected_val = "+" if byte_val == 0x20 else (ch if byte_val in whatwg_unencoded else f"%{byte_val:02X}")
            assert encode({"a": ch}, EncodeOptions(format=Format.WHATWG)) == f"a={expected_val}"

        sample = "*~()@/_ +é😀"
        assert encode({"a": sample}, EncodeOptions(format=Format.WHATWG)) == "a=*%7E%28%29%40%2F_+%2B%C3%A9%F0%9F%98%80"
        assert (
            encode({"a": sample}, EncodeOptions(format=Format.WHATWG, charset=Charset.LATIN1))
            == "a=*%7E%28%29@/_+%2B%E9%26%23128512%3B"
        )
        # Format distinctions on ~, *, ()
        assert encode({"a": "~*() "}, EncodeOptions(format=Format.RFC3986)) == "a=~%2A%28%29%20"
        assert encode({"a": "~*() "}, EncodeOptions(format=Format.RFC1738)) == "a=~%2A()+"
        assert encode({"a": "~*() "}, EncodeOptions(format=Format.WHATWG)) == "a=%7E*%28%29+"

        seen_formats: t.List[t.Optional[Format]] = []

        def track_format(value: t.Any, charset: t.Optional[Charset], fmt: t.Optional[Format]) -> str:
            seen_formats.append(fmt)
            return EncodeUtils.encode(value, charset, fmt)

        assert encode({"a": "b c"}, EncodeOptions(format=Format.WHATWG, encoder=track_format)) == "a=b+c"
        assert seen_formats == [Format.WHATWG, Format.WHATWG]

    def test_u19_sequence_filter_non_mutation_and_nested_sort(self) -> None:
        caller_filter: t.List[t.Union[str, int]] = ["b", "a", "d", "c", 2, 0]
        result = encode(
            {"b": {"d": 1, "c": 2}, "a": [10, 20, 30]},
            EncodeOptions(
                filter=caller_filter,
                sort=lambda x, y: (str(x) > str(y)) - (str(x) < str(y)),
                encode=False,
            ),
        )
        assert result == "a[0]=10&a[2]=30&b[c]=2&b[d]=1"
        # Caller's filter list MUST NOT be mutated
        assert caller_filter == ["b", "a", "d", "c", 2, 0]

        # Unfiltered list indices follow sort (lexicographical "0, 1, 10, 2"), while comma joins in original order
        items = list(range(11))
        lex_sort = lambda x, y: (str(x) > str(y)) - (str(x) < str(y))
        sorted_indices = encode({"a": items}, EncodeOptions(sort=lex_sort, encode=False))
        assert sorted_indices.startswith("a[0]=0&a[1]=1&a[10]=10&a[2]=2&")
        assert (
            encode({"a": [3, 1, 2]}, EncodeOptions(list_format=ListFormat.COMMA, sort=lex_sort, encode=False))
            == "a=3,1,2"
        )

    def test_custom_callable_encoder_eq_is_never_invoked(self) -> None:
        class UncomparableEncoder:
            def __call__(
                self,
                value: t.Any,
                charset: t.Optional[Charset] = None,
                fmt: t.Optional[Format] = None,
            ) -> str:
                _ = charset, fmt
                return f"custom({value})"

            def __eq__(self, other: object) -> bool:
                raise TypeError("encoder instances are not comparable")

        enc = UncomparableEncoder()
        assert encode({"a": "b"}, EncodeOptions(encoder=enc)) == "custom(a)=custom(b)"
        assert (
            encode({"a": [["x", "y"], "z"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=enc))
            == "custom(a)=custom(['x', 'y']),custom(z)"
        )
        # Explicit default EncodeUtils.encode classmethod still joins nested comma lists.
        assert (
            encode({"a": [["x", "y"], "z"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=EncodeUtils.encode))
            == "a=x%2Cy,z"
        )

    def test_comma_scope_expires_in_copied_async_context_and_restores_nested_calls(self) -> None:
        import asyncio  # pylint: disable=import-outside-toplevel

        async def _run() -> t.Tuple[str, str, str]:
            spawned: t.List["asyncio.Task[str]"] = []
            nested_after: t.List[str] = []

            async def encode_later() -> str:
                return EncodeUtils.encode(["x", "y"])

            def custom_encoder(
                value: t.Any,
                charset: t.Optional[Charset] = None,
                fmt: t.Optional[Format] = None,
            ) -> str:
                if value == ["inner"]:
                    spawned.append(asyncio.create_task(encode_later()))
                    # A nested COMMA encode call must expire its own scope without clearing the outer scope.
                    inner_encoded = encode({"n": [["p", "q"]]}, EncodeOptions(list_format=ListFormat.COMMA))
                    assert inner_encoded == "n=p%2Cq"
                    nested_after.append(EncodeUtils.encode(["u", "v"], charset, fmt))
                return EncodeUtils.encode(value, charset, fmt)

            encoded = encode(
                {"a": [["inner"], "z"]},
                EncodeOptions(list_format=ListFormat.COMMA, encoder=custom_encoder),
            )
            assert len(spawned) == 1
            after_return = await spawned[0]
            return encoded, nested_after[0], after_return

        encoded, while_outer_active, after_return = asyncio.run(_run())
        assert encoded == "a=inner,z"
        assert while_outer_active == "u%2Cv"
        assert after_return == ""
