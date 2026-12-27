"""Encoder traversal helpers, linear paths and fallback behavior."""

import importlib
import typing as t
from contextlib import nullcontext as does_not_raise
from datetime import datetime
from decimal import Decimal
from weakref import WeakKeyDictionary

import pytest

from qs_codec import Charset, EncodeOptions, Format, ListFormat, encode
from qs_codec.encode import _encode
from qs_codec.encode_traversal import (
    _pop_current_node,
    _sentinel,
    _try_encode_linear_chain,
    _try_encode_linear_chain_plain_dict,
)
from qs_codec.models.cycle_state import CycleState
from qs_codec.models.weak_wrapper import WeakWrapper
from qs_codec.utils.encode_utils import EncodeUtils
from qs_codec.utils.utils import Utils


class TestEncodeInternals:
    @staticmethod
    def _try_plain_dict_linear_chain(
        value: t.Any,
        *,
        side_channel: t.Optional[WeakKeyDictionary] = None,
        **overrides: t.Any,
    ) -> t.Optional[t.List[str]]:
        params = {
            "value": value,
            "is_undefined": False,
            "side_channel": side_channel if side_channel is not None else WeakKeyDictionary(),
            "prefix": "root",
            "comma_round_trip": False,
            "comma_compact_nulls": False,
            "encoder": None,
            "serialize_date": EncodeUtils.serialize_date,
            "sort": None,
            "filter_": None,
            "formatter": Format.RFC3986.formatter,
            "format": Format.RFC3986,
            "generate_array_prefix": ListFormat.INDICES.generator,
            "allow_empty_lists": False,
            "strict_null_handling": False,
            "skip_nulls": False,
            "encode_dot_in_keys": False,
            "allow_dots": False,
            "encode_values_only": False,
            "add_query_prefix": False,
            "_depth": 0,
            "_max_depth": None,
        }
        params.update(overrides)
        return _try_encode_linear_chain_plain_dict(**params)

    @staticmethod
    def _try_linear_chain(
        value: t.Any,
        *,
        side_channel: t.Optional[WeakKeyDictionary] = None,
        **overrides: t.Any,
    ) -> t.Optional[t.List[str]]:
        params = {
            "value": value,
            "is_undefined": False,
            "side_channel": side_channel if side_channel is not None else WeakKeyDictionary(),
            "prefix": "root",
            "comma_round_trip": False,
            "comma_compact_nulls": False,
            "encoder": None,
            "serialize_date": EncodeUtils.serialize_date,
            "sort": None,
            "filter_": None,
            "formatter": Format.RFC3986.formatter,
            "format": Format.RFC3986,
            "generate_array_prefix": ListFormat.INDICES.generator,
            "allow_empty_lists": False,
            "strict_null_handling": False,
            "skip_nulls": False,
            "encode_dot_in_keys": False,
            "allow_dots": False,
            "encode_values_only": False,
            "add_query_prefix": False,
            "_depth": 0,
            "_max_depth": None,
        }
        params.update(overrides)
        return _try_encode_linear_chain(**params)

    @pytest.mark.parametrize(
        "value, expected",
        [
            pytest.param({"child": None}, ["root[child]="], id="none-leaf"),
            pytest.param({"child": True}, ["root[child]=true"], id="bool-leaf"),
            pytest.param({"child": b"test"}, ["root[child]=b'test'"], id="bytes-leaf"),
            pytest.param(
                {"child": datetime(2024, 1, 1, 12, 30, 0)},
                ["root[child]=2024-01-01T12:30:00"],
                id="datetime-leaf",
            ),
            pytest.param({"child": {"grandchild": "value"}}, ["root[child][grandchild]=value"], id="nested-leaf"),
        ],
    )
    def test_try_encode_linear_chain_matches_generic_output(self, value: t.Any, expected: t.List[str]) -> None:
        assert self._try_linear_chain(value) == expected

    @pytest.mark.parametrize(
        "value, expected",
        [
            pytest.param({"child": None}, ["root[child]="], id="none-leaf"),
            pytest.param({"child": True}, ["root[child]=true"], id="bool-leaf"),
            pytest.param({"child": b"test"}, ["root[child]=b'test'"], id="bytes-leaf"),
            pytest.param(
                {"child": datetime(2024, 1, 1, 12, 30, 0)},
                ["root[child]=2024-01-01T12:30:00"],
                id="datetime-leaf",
            ),
            pytest.param({"child": {"grandchild": "value"}}, ["root[child][grandchild]=value"], id="nested-leaf"),
        ],
    )
    def test_try_encode_linear_chain_plain_dict_matches_generic_output(
        self, value: t.Any, expected: t.List[str]
    ) -> None:
        assert self._try_plain_dict_linear_chain(value) == expected

    def test_try_encode_linear_chain_enforces_max_depth(self) -> None:
        value: t.Dict[str, t.Any] = {"child": {"grandchild": "value"}}

        with pytest.raises(ValueError, match="Maximum encoding depth exceeded"):
            self._try_linear_chain(value, _max_depth=1)

    def test_try_encode_linear_chain_plain_dict_enforces_max_depth(self) -> None:
        value: t.Dict[str, t.Any] = {"child": {"grandchild": "value"}}

        with pytest.raises(ValueError, match="Maximum encoding depth exceeded"):
            self._try_plain_dict_linear_chain(value, _max_depth=1)

    def test_try_encode_linear_chain_detects_cycles(self) -> None:
        value: t.Dict[str, t.Any] = {}
        value["self"] = value

        with pytest.raises(ValueError, match="Circular reference detected"):
            self._try_linear_chain(value)

    @pytest.mark.parametrize(
        "max_depth, expected_error",
        [
            pytest.param(1, "Maximum encoding depth exceeded", id="max-depth-1"),
            pytest.param(2, "Maximum encoding depth exceeded", id="max-depth-2"),
            pytest.param(3, "Circular reference detected", id="max-depth-3"),
        ],
    )
    def test_try_encode_linear_chain_preserves_max_depth_precedence_for_cycles(
        self, max_depth: int, expected_error: str
    ) -> None:
        value: t.Dict[str, t.Any] = {}
        value["self"] = value

        with pytest.raises(ValueError, match=expected_error):
            self._try_linear_chain(value, _max_depth=max_depth)

    def test_try_encode_linear_chain_plain_dict_detects_cycles(self) -> None:
        value: t.Dict[str, t.Any] = {}
        value["self"] = value

        with pytest.raises(ValueError, match="Circular reference detected"):
            self._try_plain_dict_linear_chain(value)

    @pytest.mark.parametrize(
        "max_depth, expected_error",
        [
            pytest.param(1, "Maximum encoding depth exceeded", id="max-depth-1"),
            pytest.param(2, "Maximum encoding depth exceeded", id="max-depth-2"),
            pytest.param(3, "Circular reference detected", id="max-depth-3"),
        ],
    )
    def test_try_encode_linear_chain_plain_dict_preserves_max_depth_precedence_for_cycles(
        self, max_depth: int, expected_error: str
    ) -> None:
        value: t.Dict[str, t.Any] = {}
        value["self"] = value

        with pytest.raises(ValueError, match=expected_error):
            self._try_plain_dict_linear_chain(value, _max_depth=max_depth)

    def test_try_encode_linear_chain_returns_none_for_inconsistent_single_item_mapping(self) -> None:
        class InconsistentMapping(t.Mapping[str, t.Any]):
            def __getitem__(self, key: str) -> t.Any:
                raise KeyError(key)

            def __iter__(self) -> t.Iterator[str]:
                return iter(("child",))

            def __len__(self) -> int:
                return 1

            def items(self) -> t.Iterator[t.Tuple[str, t.Any]]:
                return iter(())

        assert self._try_linear_chain(InconsistentMapping()) is None

    def test_try_encode_linear_chain_plain_dict_bails_out_for_dict_subclass_and_generic_path_handles_it(self) -> None:
        class InheritedDict(dict):
            pass

        value = InheritedDict({"child": "value"})

        assert self._try_plain_dict_linear_chain(value) is None
        assert self._try_linear_chain(value) == ["root[child]=value"]

    def test_try_encode_linear_chain_plain_dict_bails_out_for_multi_key_dict(self) -> None:
        assert self._try_plain_dict_linear_chain({"left": "a", "right": "b"}) is None

    @pytest.mark.parametrize(
        "overrides",
        [
            pytest.param({"filter_": lambda *_args: None}, id="callable-filter"),
            pytest.param({"sort": lambda left, right: 0}, id="sort"),
            pytest.param({"allow_dots": True}, id="allow-dots"),
            pytest.param({"encode_dot_in_keys": True}, id="encode-dot-in-keys"),
            pytest.param({"encode_values_only": True}, id="encode-values-only"),
            pytest.param({"strict_null_handling": True}, id="strict-null-handling"),
            pytest.param({"skip_nulls": True}, id="skip-nulls"),
            pytest.param({"allow_empty_lists": True}, id="allow-empty-lists"),
            pytest.param({"generate_array_prefix": ListFormat.BRACKETS.generator}, id="non-indices-generator"),
            pytest.param({"comma_round_trip": True}, id="comma-round-trip"),
            pytest.param({"comma_compact_nulls": True}, id="comma-compact-nulls"),
        ],
    )
    def test_try_encode_linear_chain_bails_out_for_incompatible_options(self, overrides: t.Dict[str, t.Any]) -> None:
        assert self._try_linear_chain({"child": "value"}, **overrides) is None

    @pytest.mark.parametrize(
        "overrides",
        [
            pytest.param({"filter_": lambda *_args: None}, id="callable-filter"),
            pytest.param({"sort": lambda left, right: 0}, id="sort"),
            pytest.param({"allow_dots": True}, id="allow-dots"),
            pytest.param({"encode_dot_in_keys": True}, id="encode-dot-in-keys"),
            pytest.param({"encode_values_only": True}, id="encode-values-only"),
            pytest.param({"strict_null_handling": True}, id="strict-null-handling"),
            pytest.param({"skip_nulls": True}, id="skip-nulls"),
            pytest.param({"allow_empty_lists": True}, id="allow-empty-lists"),
            pytest.param({"generate_array_prefix": ListFormat.BRACKETS.generator}, id="non-indices-generator"),
            pytest.param({"comma_round_trip": True}, id="comma-round-trip"),
            pytest.param({"comma_compact_nulls": True}, id="comma-compact-nulls"),
        ],
    )
    def test_try_encode_linear_chain_plain_dict_bails_out_for_incompatible_options(
        self, overrides: t.Dict[str, t.Any]
    ) -> None:
        assert self._try_plain_dict_linear_chain({"child": "value"}, **overrides) is None

    def test_try_encode_linear_chain_bails_out_for_legacy_side_channel(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel[WeakWrapper(value)] = 99
        side_channel[_sentinel] = parent_channel

        assert self._try_linear_chain(value, side_channel=side_channel) is None

    def test_try_encode_linear_chain_plain_dict_bails_out_for_legacy_side_channel(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel[WeakWrapper(value)] = 99
        side_channel[_sentinel] = parent_channel

        assert self._try_plain_dict_linear_chain(value, side_channel=side_channel) is None

    def test_try_encode_linear_chain_plain_dict_handles_decimal_leaf(self) -> None:
        assert self._try_plain_dict_linear_chain({"child": Decimal("1.5")}) == ["root[child]=1.5"]

    def test_try_encode_linear_chain_handles_decimal_leaf(self) -> None:
        class InheritedDict(dict):
            pass

        assert self._try_linear_chain(InheritedDict({"child": Decimal("1.5")})) == ["root[child]=1.5"]

    def test_encode_uses_plain_dict_linear_fast_path_for_encode_false(self) -> None:
        tokens = _encode(
            value={"child": "value"},
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=None,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root[child]=value"]

    def test_encode_returns_immediately_when_plain_dict_fast_path_succeeds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        encode_module = importlib.import_module("qs_codec.encode")
        monkeypatch.setattr(encode_module, "_try_encode_linear_chain_plain_dict", lambda **_kwargs: ["forced=value"])
        monkeypatch.setattr(
            encode_module,
            "_try_encode_linear_chain",
            lambda **_kwargs: (_ for _ in ()).throw(AssertionError("generic linear helper should not run")),
        )

        tokens = _encode(
            value={"child": "value"},
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=None,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["forced=value"]

    def test_encode_returns_immediately_when_generic_linear_fast_path_succeeds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        encode_module = importlib.import_module("qs_codec.encode")
        monkeypatch.setattr(encode_module, "_try_encode_linear_chain_plain_dict", lambda **_kwargs: None)
        monkeypatch.setattr(encode_module, "_try_encode_linear_chain", lambda **_kwargs: ["forced=value"])
        monkeypatch.setattr(
            encode_module,
            "_uses_legacy_cycle_state",
            lambda _side_channel: (_ for _ in ()).throw(AssertionError("generic walker should not run")),
        )

        class InheritedDict(dict):
            pass

        tokens = _encode(
            value=InheritedDict({"child": "value"}),
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=None,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["forced=value"]

    def test_encode_cycle_detection_raises_on_same_step(self) -> None:
        value: t.Dict[str, t.Any] = {"loop": {}}
        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel: WeakKeyDictionary = WeakKeyDictionary()
        wrapper = WeakWrapper(value)
        parent_channel[wrapper] = 1
        side_channel[_sentinel] = parent_channel

        with pytest.raises(ValueError, match="Circular reference detected"):
            _encode(
                value=value,
                is_undefined=False,
                side_channel=side_channel,
                prefix="root",
                comma_round_trip=False,
                comma_compact_nulls=False,
                encoder=EncodeUtils.encode,
                serialize_date=EncodeUtils.serialize_date,
                sort=None,
                filter_=None,
                formatter=Format.RFC3986.formatter,
                format=Format.RFC3986,
                generate_array_prefix=ListFormat.INDICES.generator,
                allow_empty_lists=False,
                strict_null_handling=False,
                skip_nulls=False,
                encode_dot_in_keys=False,
                allow_dots=False,
                encode_values_only=False,
                charset=Charset.UTF8,
            )

    def test_encode_cycle_detection_marks_prior_visit_without_raising(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel: WeakKeyDictionary = WeakKeyDictionary()
        wrapper = WeakWrapper(value)
        parent_channel[wrapper] = 99
        side_channel[_sentinel] = parent_channel

        tokens = _encode(
            value=value,
            is_undefined=False,
            side_channel=side_channel,
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=EncodeUtils.encode,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root%5Bchild%5D=value"]

    def test_encode_cycle_state_prefers_nearest_ancestor_mapping(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        wrapper = WeakWrapper(value)

        top_channel: WeakKeyDictionary = WeakKeyDictionary()
        top_channel[wrapper] = 2

        mid_channel: WeakKeyDictionary = WeakKeyDictionary()
        mid_channel[_sentinel] = top_channel
        mid_channel[wrapper] = 99

        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        side_channel[_sentinel] = mid_channel

        tokens = _encode(
            value=value,
            is_undefined=False,
            side_channel=side_channel,
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=EncodeUtils.encode,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root%5Bchild%5D=value"]

    def test_encode_cycle_state_bootstrap_matches_legacy_side_channel_behavior(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        wrapper = WeakWrapper(value)

        top_channel: WeakKeyDictionary = WeakKeyDictionary()
        top_channel[wrapper] = 99

        parent_channel: WeakKeyDictionary = WeakKeyDictionary()
        parent_channel[_sentinel] = top_channel

        side_channel: WeakKeyDictionary = WeakKeyDictionary()
        side_channel[_sentinel] = parent_channel

        tokens = _encode(
            value=value,
            is_undefined=False,
            side_channel=side_channel,
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=EncodeUtils.encode,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root%5Bchild%5D=value"]

    def test_public_encode_detects_list_cycle_with_active_path_tracking(self) -> None:
        value: t.List[t.Any] = []
        value.append(value)

        with pytest.raises(ValueError, match="Circular reference detected"):
            encode({"root": value}, options=EncodeOptions(encode=False))

    @pytest.mark.parametrize(
        "max_depth, expected_error",
        [
            pytest.param(1, "Maximum encoding depth exceeded", id="max-depth-1"),
            pytest.param(2, "Maximum encoding depth exceeded", id="max-depth-2"),
            pytest.param(3, "Circular reference detected", id="max-depth-3"),
        ],
    )
    def test_public_encode_preserves_max_depth_precedence_for_cyclic_payloads(
        self, max_depth: int, expected_error: str
    ) -> None:
        value: t.List[t.Any] = []
        value.append(value)

        with pytest.raises(ValueError, match=expected_error):
            encode({"a": value}, options=EncodeOptions(max_depth=max_depth))

    def test_pop_current_node_noop_when_wrapper_not_present(self) -> None:
        value: t.Dict[str, t.Any] = {"child": "value"}
        wrapper = WeakWrapper(value)
        state = CycleState()

        with does_not_raise():
            _pop_current_node(state, wrapper)

        assert state.entries == {}

    def test_encode_handles_iterable_filter_for_indexable_object(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class Indexable:
            def __getitem__(self, key: str) -> str:
                if key != "foo":
                    raise KeyError(key)
                return "bar"

        original = Utils.is_non_nullish_primitive

        def fake_is_non_nullish_primitive(val: t.Any, skip_nulls: bool = False) -> bool:
            if isinstance(val, Indexable):
                return False
            return original(val, skip_nulls)

        monkeypatch.setattr(Utils, "is_non_nullish_primitive", staticmethod(fake_is_non_nullish_primitive))

        tokens = _encode(
            value=Indexable(),
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=EncodeUtils.encode,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=["foo"],
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root%5Bfoo%5D=bar"]

    def test_encode_reuses_cached_dot_segments_for_duplicate_filter_keys(self) -> None:
        tokens = _encode(
            value={"foo": 1},
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=False,
            comma_compact_nulls=False,
            encoder=None,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=["foo", "foo"],
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=True,
            encode_values_only=False,
            charset=Charset.UTF8,
        )

        assert tokens == ["root.foo=1", "root.foo=1"]

    def test_encode_comma_format_serializes_datetime_without_custom_callable(self) -> None:
        dt = datetime(2024, 1, 1)
        options = EncodeOptions(list_format=ListFormat.COMMA, serialize_date="iso")
        assert encode({"a": [dt]}, options) == f"a={dt.isoformat().replace(':', '%3A')}"

    @pytest.mark.parametrize(
        "data, list_format, expected",
        [
            # ListFormat.COMMA
            pytest.param({"a": [True]}, ListFormat.COMMA, "a=true", id="bool-comma"),
            pytest.param({"a": [True, False]}, ListFormat.COMMA, "a=true,false", id="bools-comma"),
            pytest.param(
                {"a": {"b": [True, False]}},
                ListFormat.COMMA,
                "a[b]=true,false",
                id="nested-bools-comma",
            ),
            pytest.param(
                {"a": {"b": [True, False, None, True]}},
                ListFormat.COMMA,
                "a[b]=true,false,,true",
                id="nested-bools-with-null-comma",
            ),
            # ListFormat.BRACKETS
            pytest.param({"a": [True]}, ListFormat.BRACKETS, "a[]=true", id="bool-brackets"),
            pytest.param({"a": [True, False]}, ListFormat.BRACKETS, "a[]=true&a[]=false", id="bools-brackets"),
            pytest.param(
                {"a": {"b": [True, False]}},
                ListFormat.BRACKETS,
                "a[b][]=true&a[b][]=false",
                id="nested-bools-brackets",
            ),
            pytest.param(
                {"a": {"b": [True, False, None, True]}},
                ListFormat.BRACKETS,
                "a[b][]=true&a[b][]=false&a[b][]=&a[b][]=true",
                id="nested-bools-with-null-brackets",
            ),
            # ListFormat.INDICES
            pytest.param({"a": [True]}, ListFormat.INDICES, "a[0]=true", id="bool-indices"),
            pytest.param({"a": [True, False]}, ListFormat.INDICES, "a[0]=true&a[1]=false", id="bools-indices"),
            pytest.param(
                {"a": {"b": [True, False]}},
                ListFormat.INDICES,
                "a[b][0]=true&a[b][1]=false",
                id="nested-bools-indices",
            ),
            pytest.param(
                {"a": {"b": [True, False, None, True]}},
                ListFormat.INDICES,
                "a[b][0]=true&a[b][1]=false&a[b][2]=&a[b][3]=true",
                id="nested-bools-with-null-indices",
            ),
            # ListFormat.REPEAT
            pytest.param({"a": [True]}, ListFormat.REPEAT, "a=true", id="bool-repeat"),
            pytest.param({"a": [True, False]}, ListFormat.REPEAT, "a=true&a=false", id="bools-repeat"),
            pytest.param(
                {"a": {"b": [True, False]}},
                ListFormat.REPEAT,
                "a[b]=true&a[b]=false",
                id="nested-bools-repeat",
            ),
            pytest.param(
                {"a": {"b": [True, False, None, True]}},
                ListFormat.REPEAT,
                "a[b]=true&a[b]=false&a[b]=&a[b]=true",
                id="nested-bools-with-null-repeat",
            ),
        ],
    )
    def test_encode_serializes_booleans(
        self, data: t.Mapping[str, t.Any], list_format: ListFormat, expected: str
    ) -> None:
        assert encode(data, EncodeOptions(list_format=list_format, encode=False)) == expected

    def test_comma_compact_nulls_skips_none_entries(self) -> None:
        options = EncodeOptions(
            list_format=ListFormat.COMMA,
            encode=False,
            comma_compact_nulls=True,
        )
        assert encode({"a": {"b": [True, False, None, True]}}, options) == "a[b]=true,false,true"

    def test_comma_compact_nulls_empty_after_filtering_omits_key(self) -> None:
        options = EncodeOptions(list_format=ListFormat.COMMA, encode=False, comma_compact_nulls=True)
        assert encode({"a": [None, None]}, options) == ""

    def test_comma_compact_nulls_preserves_round_trip_marker(self) -> None:
        options = EncodeOptions(
            list_format=ListFormat.COMMA,
            encode=False,
            comma_round_trip=True,
            comma_compact_nulls=True,
        )
        assert encode({"a": [None, "foo"]}, options) == "a[]=foo"

    def test_comma_round_trip_branch_for_non_comma_generator(self) -> None:
        tokens = _encode(
            value=[1],
            is_undefined=False,
            side_channel=WeakKeyDictionary(),
            prefix="root",
            comma_round_trip=True,
            comma_compact_nulls=False,
            encoder=EncodeUtils.encode,
            serialize_date=EncodeUtils.serialize_date,
            sort=None,
            filter_=None,
            formatter=Format.RFC3986.formatter,
            format=Format.RFC3986,
            generate_array_prefix=ListFormat.INDICES.generator,
            allow_empty_lists=False,
            strict_null_handling=False,
            skip_nulls=False,
            encode_dot_in_keys=False,
            allow_dots=False,
            encode_values_only=False,
            charset=Charset.UTF8,
        )
        assert tokens == ["root%5B%5D%5B0%5D=1"]
