"""Filters, sorting, custom encoders, date serialization and character sets."""

import typing as t
from collections import UserList
from datetime import datetime

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.models.undefined import Undefined

from .encode_helpers import options_with_encoder


class TestEncode:
    """Exercise encoding options individually and in combination."""

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": "b"}, EncodeOptions(filter=["a"]), "a=b", id="filter_single_key"),
            pytest.param({"a": 1}, EncodeOptions(filter=[]), "", id="filter_empty_list"),
            pytest.param(
                {"a": {"b": [1, 2, 3, 4], "c": "d"}, "c": "f"},
                EncodeOptions(filter=["a", "b", 0, 2], list_format=ListFormat.INDICES),
                "a%5Bb%5D%5B0%5D=1&a%5Bb%5D%5B2%5D=3",
                id="filter_list_indices",
            ),
            pytest.param(
                {"a": {"b": [1, 2, 3, 4], "c": "d"}, "c": "f"},
                EncodeOptions(filter=["a", "b", 0, 2], list_format=ListFormat.BRACKETS),
                "a%5Bb%5D%5B%5D=1&a%5Bb%5D%5B%5D=3",
                id="filter_list_brackets",
            ),
            pytest.param(
                {"a": {"b": [1, 2, 3, 4], "c": "d"}, "c": "f"},
                EncodeOptions(filter=["a", "b", 0, 2]),
                "a%5Bb%5D%5B0%5D=1&a%5Bb%5D%5B2%5D=3",
                id="filter_list_default",
            ),
        ],
    )
    def test_selects_properties_when_filter_is_list(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "b", "undefined": "x", "c": "d"},
                EncodeOptions(filter=["a", Undefined(), "c"]),
                "a=b&c=d",
                id="undefined-filter-entry",
            ),
            pytest.param(
                {"a": "b", "null": "x", "c": "d"},
                EncodeOptions(filter=["a", None, "c"]),
                "a=b&c=d",
                id="none-filter-entry",
            ),
            pytest.param({"null": "x"}, EncodeOptions(filter=[None]), "", id="only-none-filter-entry"),
        ],
    )
    def test_filter_list_skips_none_and_undefined_entries(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "sequence, expected",
        [
            pytest.param([1, 2], "a%5B0%5D=1", id="list"),
            pytest.param((1, 2), "a%5B0%5D=1", id="tuple"),
        ],
    )
    def test_filter_list_ignores_non_int_keys_for_sequences(self, sequence: t.Sequence[int], expected: str) -> None:
        data = {"a": sequence}
        options = EncodeOptions(filter=["a", 0, "x"])

        assert encode(data, options) == expected

    def test_filter_sequence_accepts_non_list_sequence(self) -> None:
        data = {"a": [1, 2]}
        options = EncodeOptions(filter=UserList(["a", 0, "x"]))

        assert encode(data, options) == "a%5B0%5D=1"

    def test_supports_custom_representations_when_filter_is_function(self) -> None:
        calls = 0

        def filter_func(prefix: str, value: t.Any) -> t.Any:
            nonlocal calls
            calls += 1

            if calls == 1:
                assert prefix == ""
                assert value == {"a": "b", "c": "d", "e": {"f": datetime.fromtimestamp(1257894000)}}
            elif prefix == "c":
                assert value == "d"
                return None
            elif isinstance(value, datetime):
                assert prefix == "e[f]"
                return int(value.timestamp())
            return value

        obj = {"a": "b", "c": "d", "e": {"f": datetime.fromtimestamp(1257894000)}}

        assert encode(obj, options=EncodeOptions(filter=filter_func)) == "a=b&c=&e%5Bf%5D=1257894000"
        assert calls == 5

    def test_callable_filter_does_not_mutate_root_list_elements(self) -> None:
        data: t.List[t.Dict[str, str]] = [{"a": "b"}]

        def filter_func(prefix: str, value: t.Any) -> t.Any:
            if prefix == "":
                value["0"]["a"] = "x"
            return value

        assert encode(data, options=EncodeOptions(filter=filter_func)) == "0%5Ba%5D=x"
        assert data == [{"a": "b"}]

    def test_callable_filter_does_not_mutate_root_tuple_elements(self) -> None:
        data: t.Tuple[t.Dict[str, str], ...] = ({"a": "b"},)

        def filter_func(prefix: str, value: t.Any) -> t.Any:
            if prefix == "":
                value["0"]["a"] = "x"
            return value

        assert encode(data, options=EncodeOptions(filter=filter_func)) == "0%5Ba%5D=x"
        assert data[0]["a"] == "b"

    def test_encode_handles_mapping_get_exception(self) -> None:
        class ExplodingMapping(t.Mapping):
            def __iter__(self):
                return iter(["boom"])

            def __len__(self) -> int:
                return 1

            def __getitem__(self, key):  # type: ignore[no-untyped-def]
                raise RuntimeError("boom")

            def get(self, key, default=None):  # type: ignore[no-untyped-def]
                raise RuntimeError("boom")

            def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
                return self

        data = {"a": ExplodingMapping()}

        assert encode(data) == ""

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": "b"}, EncodeOptions(encode=False), "a=b", id="disable-encoding-simple"),
            pytest.param({"a": {"b": "c"}}, EncodeOptions(encode=False), "a[b]=c", id="disable-encoding-nested"),
            pytest.param(
                {"a": "b", "c": None},
                EncodeOptions(encode=False, strict_null_handling=True),
                "a=b&c",
                id="disable-encoding-strict-null",
            ),
        ],
    )
    def test_can_disable_uri_encoding(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "c", "z": "y", "b": "f"},
                EncodeOptions(sort=lambda a, b: 1 if a > b else -1 if a < b else 0),
                "a=c&b=f&z=y",
                id="sort-simple",
            ),
            pytest.param(
                {"a": "c", "z": {"j": "a", "i": "b"}, "b": "f"},
                EncodeOptions(sort=lambda a, b: 1 if a > b else -1 if a < b else 0),
                "a=c&b=f&z%5Bi%5D=b&z%5Bj%5D=a",
                id="sort-nested",
            ),
        ],
    )
    def test_can_sort_the_keys(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "a", "z": {"zj": {"zjb": "zjb", "zja": "zja"}, "zi": {"zib": "zib", "zia": "zia"}}, "b": "b"},
                EncodeOptions(sort=lambda a, b: 1 if a > b else -1 if a < b else 0, encode=False),
                "a=a&b=b&z[zi][zia]=zia&z[zi][zib]=zib&z[zj][zja]=zja&z[zj][zjb]=zjb",
                id="sort-at-depth-3-or-more",
            ),
            pytest.param(
                {"a": "a", "z": {"zj": {"zjb": "zjb", "zja": "zja"}, "zi": {"zib": "zib", "zia": "zia"}}, "b": "b"},
                EncodeOptions(encode=False),
                "a=a&z[zj][zjb]=zjb&z[zj][zja]=zja&z[zi][zib]=zib&z[zi][zia]=zia&b=b",
                id="default-order-without-sort",
            ),
        ],
    )
    def test_can_sort_the_keys_at_depth_3_or_more_too(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_can_encode_with_custom_encoding(self) -> None:
        def _encode(string: str, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
            return "".join([f"%{i:02x}" for i in bytes(string, "shift-jis")])

        assert encode({"県": "大阪府", "": ""}, options=options_with_encoder(_encode)) == "%8c%a7=%91%e5%8d%e3%95%7b&="

    def test_can_encode_with_custom_encoding_for_a_buffer_map(self) -> None:
        buf: bytes = bytes([1])

        def _encode1(buffer: t.AnyStr, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
            if isinstance(buffer, str):
                return buffer
            return chr(buffer[0] + 97)

        assert encode({"a": buf}, options=options_with_encoder(_encode1)) == "a=b"

        buf2: bytes = "a b".encode("utf-8")

        def _encode2(buffer: t.AnyStr, charset: t.Optional[Charset] = None, format: t.Optional[Format] = None) -> str:
            if isinstance(buffer, bytes):
                return buffer.decode("utf-8")
            return buffer

        assert encode({"a": buf2}, options=options_with_encoder(_encode2)) == "a=a b"

    _DATE_NOW = datetime.now()
    _SPECIFIC_DATE = datetime.fromtimestamp(6)

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": _DATE_NOW},
                None,
                f'a={_DATE_NOW.isoformat().replace(":", "%3A")}',
                id="default-iso-encoding",
            ),
            pytest.param(
                {"a": _DATE_NOW},
                EncodeOptions(serialize_date=lambda d: str(int(d.timestamp()))),
                f"a={int(_DATE_NOW.timestamp())}",
                id="custom-serialize-root",
            ),
            pytest.param(
                {"a": _SPECIFIC_DATE},
                EncodeOptions(serialize_date=lambda d: str(int(d.timestamp()) * 7)),
                "a=42",
                id="custom-serialize-specific",
            ),
            pytest.param(
                {"a": [_DATE_NOW]},
                EncodeOptions(
                    serialize_date=lambda d: str(int(d.timestamp())),
                    list_format=ListFormat.COMMA,
                ),
                f"a={int(_DATE_NOW.timestamp())}",
                id="list-comma-no-roundtrip",
            ),
            pytest.param(
                {"a": [_DATE_NOW]},
                EncodeOptions(
                    serialize_date=lambda d: str(int(d.timestamp())),
                    list_format=ListFormat.COMMA,
                    comma_round_trip=True,
                ),
                f"a%5B%5D={int(_DATE_NOW.timestamp())}",
                id="list-comma-roundtrip",
            ),
        ],
    )
    def test_serialize_date_option(
        self, data: t.Mapping[str, t.Any], options: t.Optional[EncodeOptions], expected: str
    ) -> None:
        result = encode(data) if options is None else encode(data, options)
        assert result == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param({"a": datetime(2024, 1, 2)}, {}, "a=2024-01-02", id="root-date"),
            pytest.param({"a": {"b": datetime(2024, 1, 2)}}, {}, "a%5Bb%5D=2024-01-02", id="nested-date"),
            pytest.param(
                {"a": "replace"},
                {"filter": lambda prefix, value: datetime(2024, 1, 2) if prefix == "a" else value},
                "a=2024-01-02",
                id="filter-creates-date",
            ),
            pytest.param(
                {"a": datetime(2024, 1, 2)},
                {"filter": lambda prefix, value: "replaced" if prefix == "a" else value},
                "a=replaced",
                id="filter-replaces-date",
            ),
            pytest.param(
                {"a": [datetime(2024, 1, 2), "x"]},
                {"list_format": ListFormat.COMMA},
                "a=2024-01-02,x",
                id="comma-date",
            ),
        ],
    )
    def test_callable_filter_serializes_resulting_dates(
        self, data: t.Mapping[str, t.Any], options: t.Dict[str, t.Any], expected: str
    ) -> None:
        assert (
            encode(
                data,
                EncodeOptions(
                    filter=options.get("filter", lambda prefix, value: value),
                    serialize_date=lambda dt: dt.strftime("%Y-%m-%d"),
                    list_format=options.get("list_format", ListFormat.INDICES),
                ),
            )
            == expected
        )

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": "b c"}, "a=b+c", id="space-in-value"),
            pytest.param({"a b": "c d"}, "a+b=c+d", id="space-in-key-and-value"),
            pytest.param({"a b": "a b"}, "a+b=a+b", id="space-in-key-and-value-same"),
            pytest.param({"foo(ref)": "bar"}, "foo(ref)=bar", id="parentheses-preserved"),
        ],
    )
    def test_rfc_1738_serialization(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        result = encode(data, options=EncodeOptions(format=Format.RFC1738))
        assert result == expected

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": "b c"}, "a=b%20c", id="space-in-value"),
            pytest.param({"a b": "c d"}, "a%20b=c%20d", id="space-in-key-and-value"),
            pytest.param({"a b": "a b"}, "a%20b=a%20b", id="space-in-key-and-value-same"),
        ],
    )
    def test_rfc_3986_spaces_serialization(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        result = encode(data, options=EncodeOptions(format=Format.RFC3986))
        assert result == expected

    @pytest.mark.parametrize(
        "data, expected",
        [
            pytest.param({"a": "b c"}, "a=b%20c", id="default-space-in-value"),
            pytest.param({"a b": "a b"}, "a%20b=a%20b", id="default-space-in-key-and-value"),
        ],
    )
    def test_backward_compatibility_to_rfc_3986(self, data: t.Mapping[str, t.Any], expected: str) -> None:
        assert encode(data) == expected

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "b", "c": ["d", "e=f"], "f": [["g"], ["h"]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.INDICES),
                "a=b&c[0]=d&c[1]=e%3Df&f[0][0]=g&f[1][0]=h",
                id="values-only-indices",
            ),
            pytest.param(
                {"a": "b", "c": ["d", "e=f"], "f": [["g"], ["h"]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.BRACKETS),
                "a=b&c[]=d&c[]=e%3Df&f[][]=g&f[][]=h",
                id="values-only-brackets",
            ),
            pytest.param(
                {"a": "b", "c": ["d", "e=f"], "f": [["g"], ["h"]]},
                EncodeOptions(encode_values_only=True, list_format=ListFormat.REPEAT),
                "a=b&c=d&c=e%3Df&f=g&f=h",
                id="values-only-repeat",
            ),
            pytest.param(
                {"a": "b", "c": ["d", "e"], "f": [["g"], ["h"]]},
                EncodeOptions(list_format=ListFormat.INDICES),
                "a=b&c%5B0%5D=d&c%5B1%5D=e&f%5B0%5D%5B0%5D=g&f%5B1%5D%5B0%5D=h",
                id="list-format-indices",
            ),
            pytest.param(
                {"a": "b", "c": ["d", "e"], "f": [["g"], ["h"]]},
                EncodeOptions(list_format=ListFormat.BRACKETS),
                "a=b&c%5B%5D=d&c%5B%5D=e&f%5B%5D%5B%5D=g&f%5B%5D%5B%5D=h",
                id="list-format-brackets",
            ),
            pytest.param(
                {"a": "b", "c": ["d", "e"], "f": [["g"], ["h"]]},
                EncodeOptions(list_format=ListFormat.REPEAT),
                "a=b&c=d&c=e&f=g&f=h",
                id="list-format-repeat",
            ),
        ],
    )
    def test_encode_values_only_and_list_formats(
        self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str
    ) -> None:
        assert encode(data, options) == expected

    def test_encode_values_only_and_strict_null_handling(self) -> None:
        assert (
            encode({"a": {"b": None}}, options=EncodeOptions(encode_values_only=True, strict_null_handling=True))
            == "a[b]"
        )

    def test_respects_a_charset_of_iso_8859_1(self) -> None:
        assert encode({"æ": "æ"}, options=EncodeOptions(charset=Charset.LATIN1)) == "%E6=%E6"

    def test_encodes_unrepresentable_chars_as_numeric_entities_in_iso_8859_1_mode(self) -> None:
        assert encode({"a": "☺"}, options=EncodeOptions(charset=Charset.LATIN1)) == "a=%26%239786%3B"

    def test_respects_an_explicit_charset_of_utf_8_the_default(self) -> None:
        assert encode({"a": "æ"}, options=EncodeOptions(charset=Charset.UTF8)) == "a=%C3%A6"

    @pytest.mark.parametrize(
        "data, options, expected",
        [
            pytest.param(
                {"a": "æ"},
                EncodeOptions(charset_sentinel=True, charset=Charset.UTF8),
                "utf8=%E2%9C%93&a=%C3%A6",
                id="sentinel-utf8",
            ),
            pytest.param(
                {"a": "æ"},
                EncodeOptions(charset_sentinel=True, charset=Charset.LATIN1),
                "utf8=%26%2310003%3B&a=%E6",
                id="sentinel-latin1",
            ),
        ],
    )
    def test_charset_sentinel_option(self, data: t.Mapping[str, t.Any], options: EncodeOptions, expected: str) -> None:
        assert encode(data, options) == expected

    def test_charset_sentinel_uses_configured_delimiter(self) -> None:
        assert encode({"a": 1, "b": 2}, EncodeOptions(charset_sentinel=True, delimiter=";")) == "utf8=%E2%9C%93;a=1;b=2"

    def test_charset_sentinel_with_invalid_charset(self) -> None:
        # Create a custom EncodeOptions with an invalid charset
        options = EncodeOptions(charset_sentinel=True)
        # Set the charset to an invalid value (not UTF8 or LATIN1)
        options.charset = None  # type: ignore

        # This should raise a ValueError
        with pytest.raises(ValueError, match="Invalid charset"):
            encode({"a": "test"}, options)

    def test_strict_null_handling_works_with_null_serialize_date(self) -> None:
        assert (
            encode(
                {"key": datetime.now()},
                options=EncodeOptions(
                    strict_null_handling=True,
                    serialize_date=lambda _: None,
                ),
            )
            == "key"
        )

    def test_does_not_mutate_the_options_argument(self) -> None:
        options = EncodeOptions()
        encode({}, options)
        assert options == EncodeOptions()

    def test_strict_null_handling_works_with_custom_filter(self) -> None:
        options = EncodeOptions(strict_null_handling=True, filter=lambda prefix, value: value)
        assert encode({"key": None}, options) == "key"
