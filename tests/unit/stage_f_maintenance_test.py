import copy
import datetime as dt
import typing as t
from decimal import Decimal

import pytest

from qs_codec import Charset, DecodeKind, DecodeOptions, EncodeOptions, Format, ListFormat, decode, encode
from qs_codec.models.overflow_dict import OverflowDict
from qs_codec.utils.encode_utils import EncodeUtils
from qs_codec.utils.utils import Utils


def _delegating(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
    return EncodeUtils.encode(value, charset, format)


class TestDelegatingEncoderInCommaLists:
    """A custom encoder that hands its argument to ``EncodeUtils.encode`` writes what the default encoder writes."""

    CYCLE: t.List[t.Any] = ["x"]
    CYCLE.append(CYCLE)

    @pytest.mark.parametrize(
        "value",
        [
            [["x", "y"], "z"],
            [("x", "y"), "z"],
            [["x", ["y", ["w"]]], "z"],
            [[], [[]], [None, "", True, 1.5, Decimal("2.50"), b"b", {"k": "v"}]],
            [[dt.datetime(2020, 1, 2, 3, 4, 5)], "z"],
            [["æ ☺", "(a,b)"], "z"],
            CYCLE,
        ],
        ids=["list", "tuple", "deep", "scalars", "date", "unicode", "cycle"],
    )
    @pytest.mark.parametrize("charset", [Charset.UTF8, Charset.LATIN1])
    @pytest.mark.parametrize("values_only", [False, True])
    def test_matches_default_encoder(self, value: t.Any, charset: Charset, values_only: bool) -> None:
        def options(**kwargs: t.Any) -> EncodeOptions:
            return EncodeOptions(
                list_format=ListFormat.COMMA, charset=charset, encode_values_only=values_only, **kwargs
            )

        assert encode({"a": value}, options(encoder=_delegating)) == encode({"a": value}, options())

    def test_nested_comma_list_is_joined(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=_delegating)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_encoder_taken_from_other_options(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encoder=EncodeOptions().encoder)
        assert encode({"a": [["x", "y"], "z"]}, options) == "a=x%2Cy,z"

    def test_custom_encoder_still_receives_the_nested_list(self) -> None:
        nested: t.List[str] = ["x", "y"]
        received: t.List[t.Any] = []

        def record(value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            received.append(value)
            return "."

        encode({"a": [nested, "z"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=record))
        assert any(value is nested for value in received)

    def test_custom_encoder_is_user_code_between_shared_lists(self) -> None:
        shared: t.List[str] = ["x"]

        def grow(value: t.Any, charset: t.Optional[Charset], format: t.Optional[Format]) -> str:
            text = EncodeUtils.encode(value, charset, format)
            if value is shared:
                shared.append("y")
            return text

        options = EncodeOptions(list_format=ListFormat.COMMA, encode_values_only=True, encoder=grow)
        assert encode({"a": [shared, shared, shared]}, options) == "a=x,x%2Cy,x%2Cy%2Cy"

    def test_direct_call_outside_a_comma_list_still_yields_nothing(self) -> None:
        assert EncodeUtils.encode(["x", "y"]) == ""

        def fail(_value: t.Any, _charset: t.Any, _format: t.Any) -> str:
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            encode({"a": ["x"]}, EncodeOptions(list_format=ListFormat.COMMA, encoder=fail))
        assert EncodeUtils.encode(["x", "y"]) == ""


def _returning(**containers: t.Any) -> t.Callable[..., t.Any]:
    """Return a decoder that answers each named value with the same container object every time."""

    def decoder(value: t.Optional[str], charset: t.Any = None, *, kind: t.Optional[DecodeKind] = None) -> t.Any:
        return containers.get(value, value) if value is not None else value

    return decoder


class TestSharedDecoderContainers:
    """A container the decoder returns for several values is copied once, away from the caller, and then shared."""

    QUERIES = [
        # a scalar first, then the comma group: spread behind a one-element list
        ("a=x&a=S,S&b=S", 1),
        # an overflow mapping first, then the comma group: spread onto the mapping
        ("a=x&a=y&a=S,S&b=S", 1),
        # the comma group creates the overflow mapping, then another is spread onto it
        ("a=S,S&a=S,S&b=S", 1),
        # the comma group creates the overflow mapping
        ("a=S,S,S&b=S", 1),
        # folded plain and `[]` spellings replayed past the limit
        ("a=0&a[]=x&a=S,S&b=S", 1),
        # a list merged onto a taken index of an overflow mapping
        ("a=x&a=y&a[0]=S&b=S", 1),
    ]

    @staticmethod
    def _copies(value: t.Any, marker: str) -> t.List[t.Any]:
        """Return every container reached in ``value`` that holds ``marker``."""
        found: t.List[t.Any] = []
        stack: t.List[t.Any] = [value]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                if marker in current or marker in current.values():
                    found.append(current)
                    continue
                stack.extend(current.values())
            elif isinstance(current, list):
                if marker in current:
                    found.append(current)
                    continue
                stack.extend(current)
        return found

    @pytest.mark.parametrize("query, limit", QUERIES)
    @pytest.mark.parametrize("container", [{"k": "marker"}, ["marker"]], ids=["dict", "list"])
    def test_one_shared_detached_copy(self, query: str, limit: int, container: t.Any) -> None:
        original = copy.deepcopy(container)
        options = DecodeOptions(comma=True, list_limit=limit, decoder=_returning(S=container))

        copies = self._copies(decode(query, options), "marker")

        assert len(copies) > 1
        assert all(item is copies[0] for item in copies)
        assert copies[0] is not container
        assert container == original

    def test_later_write_into_one_entry_shows_in_all(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=1, decoder=_returning(S=shared))

        result = decode("a=x&a=S,S&b=S&a[1][new]=z", options)

        assert result["b"] == {"k": "s", "new": "z"}
        assert result["a"]["1"] is result["b"]
        assert result["a"]["2"] is result["b"]
        assert shared == {"k": "s"}

    def test_mutating_the_result_leaves_the_caller_and_the_next_decode_alone(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=1, decoder=_returning(S=shared))

        first = decode("a=x&a=S,S&b=S", options)
        first["a"]["1"]["mutated"] = True
        second = decode("a=x&a=S,S&b=S", options)

        assert first["a"]["2"] is first["b"]
        assert first["b"] == {"k": "s", "mutated": True}
        assert shared == {"k": "s"}
        assert second == {"a": {"0": "x", "1": {"k": "s"}, "2": {"k": "s"}}, "b": {"k": "s"}}
        assert second["b"] is not first["b"]

    def test_caller_container_is_untouched_when_the_limit_raises(self) -> None:
        shared = {"k": "s"}
        options = DecodeOptions(comma=True, list_limit=2, raise_on_limit_exceeded=True, decoder=_returning(S=shared))

        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=S&a=S&a=S,S", options)

        assert shared == {"k": "s"}

    def test_direct_combine_and_merge_still_copy_appended_containers(self) -> None:
        options = DecodeOptions(list_limit=1)
        item = {"k": "s"}
        spread = Utils.combine(["x"], OverflowDict({"0": item}, max_index=0), options)
        appended = Utils.merge(OverflowDict({"0": "x"}, max_index=0), [item], options)

        for result in (spread, appended):
            assert result["1"] == item
            assert result["1"] is not item
