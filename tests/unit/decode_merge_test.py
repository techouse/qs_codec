"""Duplicate handling, merge conflicts, sparse data, copying and cycles."""

import re
import typing as t
from collections.abc import Mapping as ABCMapping
from datetime import datetime
from types import MappingProxyType

import pytest

from qs_codec import DecodeOptions, Duplicates, decode
from qs_codec.enums.decode_kind import DecodeKind
from qs_codec.models.overflow_dict import ConflictDict, ConflictList, OverflowDict
from qs_codec.models.undefined import UNDEFINED
from qs_codec.utils.utils import Utils


class TestDuplicatesOption:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("foo=bar&foo=baz", None, {"foo": ["bar", "baz"]}, id="default-combine"),
            pytest.param(
                "foo=bar&foo=baz",
                DecodeOptions(duplicates=Duplicates.COMBINE),
                {"foo": ["bar", "baz"]},
                id="combine",
            ),
            pytest.param("foo=bar&foo=baz", DecodeOptions(duplicates=Duplicates.FIRST), {"foo": "bar"}, id="first"),
            pytest.param("foo=bar&foo=baz", DecodeOptions(duplicates=Duplicates.LAST), {"foo": "baz"}, id="last"),
        ],
    )
    def test_duplicates_option(
        self, query: str, options: t.Optional[DecodeOptions], expected: t.Mapping[str, t.Any]
    ) -> None:
        result = decode(query) if options is None else decode(query, options)
        assert result == expected

    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param(
                "b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"b": ["1", "2"]},
                id="last-bracket-array-combines",
            ),
            pytest.param(
                "b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"b": ["1", "2"]},
                id="first-bracket-array-combines",
            ),
            pytest.param(
                "a=1&a=2&b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"a": "2", "b": ["1", "2"]},
                id="last-preserves-flat-policy",
            ),
            pytest.param(
                "a=1&a=2&b[]=1&b[]=2",
                DecodeOptions(duplicates=Duplicates.FIRST),
                {"a": "1", "b": ["1", "2"]},
                id="first-preserves-flat-policy",
            ),
            pytest.param(
                "b%5B%5D=1&b%5B%5D=2",
                DecodeOptions(duplicates=Duplicates.LAST),
                {"b": ["1", "2"]},
                id="encoded-bracket-array-combines",
            ),
        ],
    )
    def test_bracket_notation_always_combines_regardless_of_duplicates(
        self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]
    ) -> None:
        assert decode(query, options) == expected


class TestStrictMergeOption:
    @pytest.mark.parametrize(
        "query, options, expected",
        [
            pytest.param("a[b]=c&a=d", DecodeOptions(), {"a": [{"b": "c"}, "d"]}, id="object-then-scalar"),
            pytest.param("a=d&a[b]=c", DecodeOptions(), {"a": ["d", {"b": "c"}]}, id="scalar-then-object"),
            pytest.param(
                "a[b]=c&a=d",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c", "d": True}},
                id="legacy-object-then-scalar",
            ),
            pytest.param(
                "a[b]=c&a=",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c"}},
                id="legacy-ignores-empty-assigned-scalar",
            ),
            pytest.param(
                "a[b]=c&a",
                DecodeOptions(strict_merge=False),
                {"a": {"b": "c"}},
                id="legacy-ignores-empty-missing-value-scalar",
            ),
            pytest.param(
                "a[b]=c&a=",
                DecodeOptions(),
                {"a": [{"b": "c"}, ""]},
                id="default-keeps-empty-assigned-scalar",
            ),
            pytest.param(
                "a[b]=c&a",
                DecodeOptions(strict_null_handling=True),
                {"a": [{"b": "c"}, None]},
                id="default-keeps-strict-null-scalar",
            ),
        ],
    )
    def test_strict_merge(self, query: str, options: DecodeOptions, expected: t.Mapping[str, t.Any]) -> None:
        assert decode(query, options) == expected


class TestRuleAOverflowConflictSparseAndCopy:
    _HUGE_4301: str = "9" * 4301

    @pytest.mark.parametrize(
        "boundary",
        [
            "2147483647",
            "2147483648",
            "4294967295",
            "9007199254740991",
            "9007199254740992",
            "9007199254740993",
            "18446744073709551615",
            _HUGE_4301,
        ],
    )
    def test_boundary_duplicate_combine_parity(self, boundary: str) -> None:
        assert decode(f"a[{boundary}]=x&a=y&a=z") == {"a": {"0": "y", "1": "z", boundary: "x"}}

    @pytest.mark.parametrize(
        "boundary, forward_expected, reverse_expected, append2_expected",
        [
            pytest.param(
                "2147483647",
                {"2147483647": "x", "2147483648": "y"},
                {"0": "y", "2147483647": "x"},
                {"2147483647": "x", "2147483648": "y", "2147483649": "z"},
                id="2^31-1",
            ),
            pytest.param(
                "2147483648",
                {"2147483648": "x", "2147483649": "y"},
                {"0": "y", "2147483648": "x"},
                {"2147483648": "x", "2147483649": "y", "2147483650": "z"},
                id="2^31",
            ),
            pytest.param(
                "4294967295",
                {"4294967295": "x", "4294967296": "y"},
                {"0": "y", "4294967295": "x"},
                {"4294967295": "x", "4294967296": "y", "4294967297": "z"},
                id="2^32-1",
            ),
            pytest.param(
                "9007199254740991",
                {"9007199254740991": "x", "9007199254740992": "y"},
                {"0": "y", "9007199254740991": "x"},
                {"9007199254740991": "x", "9007199254740992": "y", "9007199254740993": "z"},
                id="2^53-1",
            ),
            pytest.param(
                "9007199254740992",
                [{"9007199254740992": "x"}, "y"],
                ["y", {"9007199254740992": "x"}],
                [{"9007199254740992": "x"}, "y", "z"],
                id="2^53-intentional-D9",
            ),
            pytest.param(
                "9007199254740993",
                [{"9007199254740993": "x"}, "y"],
                ["y", {"9007199254740993": "x"}],
                [{"9007199254740993": "x"}, "y", "z"],
                id="2^53+1",
            ),
            pytest.param(
                "18446744073709551615",
                [{"18446744073709551615": "x"}, "y"],
                ["y", {"18446744073709551615": "x"}],
                [{"18446744073709551615": "x"}, "y", "z"],
                id="2^64-1",
            ),
            pytest.param(
                _HUGE_4301,
                [{_HUGE_4301: "x"}, "y"],
                ["y", {_HUGE_4301: "x"}],
                [{_HUGE_4301: "x"}, "y", "z"],
                id="4301-digits",
            ),
        ],
    )
    def test_boundary_overflow_vs_plain_key_matrix(
        self,
        boundary: str,
        forward_expected: t.Any,
        reverse_expected: t.Any,
        append2_expected: t.Any,
    ) -> None:
        opts = DecodeOptions(list_limit=20, strict_merge=True)
        assert decode(f"a[{boundary}]=x&a=y", opts) == {"a": forward_expected}
        assert decode(f"a=y&a[{boundary}]=x", opts) == {"a": reverse_expected}
        assert decode(f"a[{boundary}]=x&a=y&[a]=z", opts) == {"a": append2_expected}

    def test_boundary_occupied_keys_before_and_after(self) -> None:
        assert decode("a[9007199254740991]=x&a[9007199254740992]=kept&a=y") == {
            "a": {
                "9007199254740991": "x",
                "9007199254740992": "kept",
                "9007199254740993": "y",
            }
        }
        assert decode("a[9007199254740991]=x&a=y&a[9007199254740992]=kept") == {
            "a": {
                "9007199254740991": "x",
                "9007199254740992": ["y", "kept"],
            }
        }
        assert decode("a=y&a[9007199254740991]=x&a[9007199254740992]=kept") == {
            "a": {
                "0": "y",
                "9007199254740991": "x",
                "9007199254740992": "kept",
            }
        }

    def test_numeric_bracket_overflow_marks_overflow_dict(self) -> None:
        res = decode("a[21]=x")
        assert isinstance(res["a"], OverflowDict)
        assert res["a"].max_index == 21
        assert decode("a[21]=x&a=y") == {"a": {"21": "x", "22": "y"}}
        # A scalar that came first keeps the index it was given to the one after it
        assert decode("a=y&a[21]=x") == {"a": {"0": "y", "21": "x"}}
        assert decode("a[21]=x&a=") == {"a": {"21": "x", "22": ""}}

    def test_u1_strict_merge_conflict_bounding_and_seeding(self) -> None:
        assert decode("a[z]=o&a=p&a[y]=q&[a]=r") == {
            "a": {"0": {"z": "o"}, "1": "p", "2": "r", "y": "q"},
        }
        assert decode("x[a][z]=o&x[a]=p&x[a][y]=q&[x][a]=r&x[a][w]=s&x.a=t", DecodeOptions(allow_dots=True)) == {
            "x": {"a": {"0": {"z": "o"}, "1": "p", "2": "r", "3": "t", "y": "q", "w": "s"}},
        }
        # Overflow takes precedence over conflict when an overflow merges into a conflict container
        ov_over_conflict = decode("a[z]=o&a=p&a[y]=q&a[21]=x&[a]=r")
        assert isinstance(ov_over_conflict["a"], OverflowDict)
        assert ov_over_conflict == {"a": {"0": {"z": "o"}, "1": "p", "y": "q", "21": "x", "22": "r"}}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[z]=o&a=p&a[y]=q&[a]=r", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))
        assert decode("a[z]=o&a=p&a[y]=q&[a]=r", DecodeOptions(list_limit=3, raise_on_limit_exceeded=True)) == {
            "a": {"0": {"z": "o"}, "1": "p", "2": "r", "y": "q"},
        }
        # Conflict list growth before map conversion updates conflictMax to target.length - 1
        assert decode("a[b]=x&a=y&[a]=z&a[c]=w&[a]=r") == {
            "a": {"0": {"b": "x"}, "1": "y", "2": "z", "c": "w", "3": "r"},
        }
        # Canonical numeric key merged into conflict map updates conflictMax
        assert decode("a[b]=x&a=y&a[c]=z&a[5]=w&[a]=r") == {
            "a": {"0": {"b": "x"}, "1": "y", "c": "z", "5": "w", "6": "r"},
        }
        # An empty scalar after a conflict dict is a value like any other
        assert decode("a[b]=x&a=y&a[c]=z&[a]=") == {"a": {"0": {"b": "x"}, "1": "y", "2": "", "c": "z"}}
        # A conflict that starts with a primitive is marked too (6.17.2), so later conflicts append to it
        assert decode("a=p&a[z]=o&[a]=r") == {"a": ["p", {"z": "o"}, "r"]}
        assert decode("a=p&a[z]=o&a[y]=q&[a]=r") == {"a": {"0": "p", "1": {"z": "o"}, "2": "r", "y": "q"}}
        # Plain-dict + overflow promotion seeds max_index from target's canonical numeric keys (0d415f3)
        promoted = decode({"a": {"30": "z"}, "a[21]": "x", "[a]": "w"})
        assert isinstance(promoted["a"], OverflowDict)
        assert promoted == {"a": {"30": "z", "21": "x", "31": "w"}}

    def test_u2_limited_pair_enforcement(self) -> None:
        prim = decode("[a]=x&a=y", DecodeOptions(list_limit=1))
        assert prim == {"a": {"0": "x", "1": "y"}}
        assert isinstance(prim["a"], OverflowDict)
        assert not isinstance(prim["a"], ConflictDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("[a]=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

        obj_first = decode("a[b]=x&a=y", DecodeOptions(list_limit=1))
        assert obj_first == {"a": {"0": {"b": "x"}, "1": "y"}}
        assert isinstance(obj_first["a"], OverflowDict)
        assert not isinstance(obj_first["a"], ConflictDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[b]=x&a=y", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

        obj_first_ok = decode("a[b]=x&a=y", DecodeOptions(list_limit=2))
        assert obj_first_ok == {"a": [{"b": "x"}, "y"]}
        assert isinstance(obj_first_ok["a"], ConflictList)

        assert decode("a[b]=x&a=y&a[c]=z&[a]=w", DecodeOptions(list_limit=1)) == {
            "a": {"0": {"b": "x"}, "1": "y", "2": "w", "c": "z"},
        }

    def test_u21_sparse_dense_list_merge_and_occupied_counting(self) -> None:
        assert decode("a[]=x&a[2]=z&a[1]=y") == {"a": ["x", "y", "z"]}
        assert decode("a[]=new&a[19]=19&a[0]=0") == {"a": ["new", "19", "0"]}
        assert decode("a[19]=x&a=y") == {"a": ["x", "y"]}

        overflowed = decode("a[1]=x&a[]=y&a[]=z", DecodeOptions(list_limit=2))
        assert overflowed == {"a": {"0": "y", "1": "x", "2": "z"}}
        assert isinstance(overflowed["a"], OverflowDict)
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a[1]=x&a[]=y&a[]=z", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True))

        # Nested colliding list/dict containers merge recursively
        assert decode("a[0][0]=x&a[0][1]=y") == {"a": [["x", "y"]]}
        assert decode("a[0][]=x&a[0][1]=y") == {"a": [["x", "y"]]}
        assert decode("a[0][b]=x&a[0][]=y") == {"a": [{"0": "y", "b": "x"}]}
        assert decode("a[0][]=y&a[0][b]=x") == {"a": [{"0": "y", "b": "x"}]}

        # Scalar-first boundary: the hole before `a[1]` is not an element, so two elements fit a limit of 2.
        assert decode("a=s&a[1]=x", DecodeOptions(list_limit=2, raise_on_limit_exceeded=True)) == {"a": ["s", "x"]}
        with pytest.raises(ValueError, match="List limit exceeded"):
            decode("a=s&a[1]=x", DecodeOptions(list_limit=1, raise_on_limit_exceeded=True))

    def test_u11_structured_input_copy_non_mutation_and_cycles(self) -> None:
        # Tuple containing dict merged with incoming list of dicts leaves caller dict untouched
        d = {"old": "v"}
        merged = decode({"a": (d,), "[a]": [{"new": "x"}]})
        assert merged == {"a": [{"old": "v", "new": "x"}]}
        assert d == {"old": "v"}

        # Unmerged tuple remains a tuple and its nested dict is detached
        unmerged = decode({"a": (d,)})
        assert isinstance(unmerged["a"], tuple)
        assert unmerged["a"] == ({"old": "v"},)
        assert unmerged["a"][0] is not d

        # Custom ABCMapping copied safely without mutating backing store
        class ReadOnlyMap(ABCMapping):
            def __init__(self, data: t.Dict[str, t.Any]) -> None:
                self._data = data

            def __getitem__(self, key: str) -> t.Any:
                return self._data[key]

            def __iter__(self) -> t.Iterator[str]:
                return iter(self._data)

            def __len__(self) -> int:
                return len(self._data)

        inner_backing = {"k": "v"}
        outer_map = ReadOnlyMap({"a": ReadOnlyMap(inner_backing), "a[extra]": "w"})
        custom_res = decode(outer_map)
        assert custom_res == {"a": {"k": "v", "extra": "w"}}
        assert inner_backing == {"k": "v"}

        # Cyclic tuple (lst -> tuple -> lst) copied iteratively without recursion
        lst: t.List[t.Any] = []
        cyc_tup = (lst,)
        lst.append(cyc_tup)
        tup_res = decode({"a": cyc_tup})
        assert isinstance(tup_res["a"], tuple)
        assert tup_res["a"] is not cyc_tup
        assert isinstance(tup_res["a"][0], list)
        assert tup_res["a"][0] is not lst
        assert tup_res["a"][0][0] is tup_res["a"]
        assert lst[0] is cyc_tup

        # Isolated self-cycle copied & preserved
        cyc_dict: t.Dict[str, t.Any] = {"k": "v"}
        cyc_dict["self"] = cyc_dict
        cyc_res = decode({"a": cyc_dict})
        assert cyc_res["a"] is not cyc_dict
        assert cyc_res["a"]["self"] is cyc_res["a"]
        assert cyc_dict["self"] is cyc_dict

        # Nested tuple + OverflowDict/ConflictDict/ConflictList structured input copying preserves metadata & detaches
        src_ov = OverflowDict(
            {"9007199254740991": "x", "9007199254740992": "y"},
            max_index=9_007_199_254_740_992,
            generated_indices={9_007_199_254_740_992},
        )
        src_cd = ConflictDict({"0": {"b": "x"}, "1": "y"}, max_index=1)
        src_cl = ConflictList([{"b": "x"}, "y"])
        nested_tup = (({"k": "v"},), ())
        meta_res = decode({"ov": src_ov, "cd": src_cd, "cl": src_cl, "nt": (nested_tup, nested_tup)})
        assert isinstance(meta_res["ov"], OverflowDict) and meta_res["ov"] is not src_ov
        assert meta_res["ov"].generated_indices == {9_007_199_254_740_992}
        assert isinstance(meta_res["cd"], ConflictDict) and meta_res["cd"] is not src_cd
        assert isinstance(meta_res["cl"], ConflictList) and meta_res["cl"] is not src_cl
        assert isinstance(meta_res["nt"], tuple) and meta_res["nt"][0] is meta_res["nt"][1]

        # Opaque objects preserved by reference
        opaque_set = {1, 2}
        opaque_frozenset = frozenset({3})
        opaque_dt = datetime(2026, 1, 1)
        opaque_re = re.compile(r"abc")
        opaque_bytes = b"xyz"

        class CustomObj:
            pass

        opaque_custom = CustomObj()
        opaque_res = decode(
            {
                "s": opaque_set,
                "fs": opaque_frozenset,
                "dt": opaque_dt,
                "rx": opaque_re,
                "b": opaque_bytes,
                "c": opaque_custom,
            }
        )
        assert opaque_res["s"] is opaque_set
        assert opaque_res["fs"] is opaque_frozenset
        assert opaque_res["dt"] is opaque_dt
        assert opaque_res["rx"] is opaque_re
        assert opaque_res["b"] is opaque_bytes
        assert opaque_res["c"] is opaque_custom


class TestDecisionD6CyclicMergeGuard:
    """Tests for the cyclic merge guard, which Node ``qs`` 6.17.2 has too (upstream 6b64e77 / Decision D6)."""

    def test_cyclic_mapping_merges_use_the_original_tokens(self) -> None:
        source: t.Dict[str, t.Any] = {}
        source["root"] = source
        source["root[added]"] = "new"
        source["root[tail]"] = "merged"
        source["tail"] = "original"

        result = decode(source)

        assert list(result) == ["root", "tail"]
        assert result["tail"] == "original"
        copied = result["root"]
        assert copied is not source
        assert copied["root"] is copied
        assert copied["added"] == "new"
        assert copied["tail"] == ["original", "merged"]
        assert "added" not in source and source["tail"] == "original"

    @pytest.mark.parametrize(
        "query, root",
        [
            pytest.param("items[0]=left&[items][0]=right", "items", id="structured-merge"),
            pytest.param("[]=left&[]=middle&1=right", "1", id="flat-key-merge"),
        ],
    )
    def test_merge_preserves_recursive_list_from_custom_decoder(self, query: str, root: str) -> None:
        recursive: t.List[t.Any] = []
        recursive.append(recursive)

        def decoder(token: t.Optional[str], *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else recursive

        result = decode(query, DecodeOptions(decoder=decoder))

        copied = result[root][0]
        assert copied is not recursive
        assert copied[0] is copied
        assert recursive[0] is recursive

    def test_custom_decoder_lists_are_detached_before_merge(self) -> None:
        left, right = ["L"], ["R"]
        values = {"left": left, "right": right}

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else values[token]

        options = DecodeOptions(decoder=decoder)
        query = "items[0]=left&[items][0]=right&mirror=left"
        first = decode(query, options)
        second = decode(query, options)

        assert first == second == {"items": [["L", "R"]], "mirror": ["L", "R"]}
        assert first["items"][0] is first["mirror"]
        assert second["mirror"] is not first["mirror"]
        assert left == ["L"] and right == ["R"]

    @pytest.mark.parametrize("strict", [False, True])
    def test_custom_decoder_appends_read_only_mapping_to_overflow(self, strict: bool) -> None:
        backing: t.Dict[str, t.Any] = {"key": "value"}
        read_only = MappingProxyType(backing)
        backing["self"] = read_only
        overflow = OverflowDict({"0": "seed"})
        values = {"seed": overflow, "readonly": read_only}

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else values[token]

        query = "a=seed&a=readonly&a=readonly&mirror=readonly"
        result = decode(query, DecodeOptions(decoder=decoder, list_limit=3, raise_on_limit_exceeded=strict))

        assert isinstance(result["a"], OverflowDict)
        copied = result["a"]["1"]
        assert type(copied) is dict and copied["key"] == "value"
        assert copied is result["a"]["2"] is result["mirror"] is copied["self"]
        assert overflow == {"0": "seed"} and backing["self"] is read_only
        if strict:
            with pytest.raises(ValueError, match="List limit exceeded"):
                decode(query, DecodeOptions(decoder=decoder, list_limit=2, raise_on_limit_exceeded=True))

    def test_flat_custom_decoder_result_is_detached_before_compaction(self) -> None:
        retained: t.List[t.Any] = [UNDEFINED]
        retained.append(retained)

        def decoder(token: str, *, kind: DecodeKind) -> t.Any:
            return token if kind == DecodeKind.KEY else retained

        result = decode("a=value&b=value", DecodeOptions(decoder=decoder))

        assert result["a"] is result["b"]
        assert len(result["a"]) == 1 and result["a"][0] is result["a"]
        assert retained[0] is UNDEFINED and retained[1] is retained

    def test_meeting_dict_cycles_terminate_and_do_not_mutate_callers(self) -> None:
        c1: t.Dict[str, t.Any] = {"x": "1"}
        c1["self"] = c1
        c2: t.Dict[str, t.Any] = {"y": "2"}
        c2["self"] = c2

        res = decode({"a": c1, "[a]": c2})
        assert res["a"]["x"] == "1"
        assert res["a"]["y"] == "2"
        assert res["a"]["self"] is res["a"]
        assert c1 == {"x": "1", "self": c1} and "y" not in c1
        assert c2 == {"y": "2", "self": c2} and "x" not in c2

    def test_meeting_list_cycles_terminate(self) -> None:
        l1: t.List[t.Any] = []
        l1.append(l1)
        l2: t.List[t.Any] = []
        l2.append(l2)

        res = decode({"a": l1, "[a]": l2})
        assert isinstance(res["a"], list)
        assert res["a"][0] is res["a"]
        assert res["a"] is not l1 and res["a"] is not l2

    def test_meeting_cross_container_and_coercion_cycles_terminate(self) -> None:
        # Dict -> list -> dict cycle
        d1: t.Dict[str, t.Any] = {}
        l1: t.List[t.Any] = [d1]
        d1["items"] = l1
        d2: t.Dict[str, t.Any] = {}
        l2: t.List[t.Any] = [d2]
        d2["items"] = l2

        cross_res = decode({"a": d1, "[a]": d2})
        assert isinstance(cross_res["a"], dict)
        assert isinstance(cross_res["a"]["items"], list)
        assert cross_res["a"]["items"][0] is cross_res["a"]

        # Dict meeting list with index-coercion cycle (guard runs before coercion)
        dm: t.Dict[str, t.Any] = {}
        dm["0"] = dm
        lm: t.List[t.Any] = []
        lm.append(lm)
        coerced_res_1 = decode({"a": dm, "[a]": lm})
        assert isinstance(coerced_res_1["a"], dict)
        coerced_res_2 = decode({"a": lm, "[a]": dm})
        assert isinstance(coerced_res_2["a"], dict)

    def test_same_cyclic_container_meeting_itself_terminates(self) -> None:
        c: t.Dict[str, t.Any] = {"x": "1"}
        c["self"] = c
        res = decode({"a": c, "[a]": c})
        assert res["a"]["self"] is res["a"]
        assert c["x"] == "1"

    def test_diamond_dag_shared_references_merge_on_both_sibling_branches(self) -> None:
        shared_t = {"a": "1"}
        shared_s = {"b": "2"}
        res = decode({"x": {"p": shared_t, "q": shared_t}, "[x]": {"p": shared_s, "q": shared_s}})
        # Active-path pop allows sibling branch 'q' to merge into the shared target again (matching Node v6.17.1)
        assert res["x"]["p"] == {"a": "1", "b": ["2", "2"]}
        assert res["x"]["q"] is res["x"]["p"]
        assert shared_t == {"a": "1"}
        assert shared_s == {"b": "2"}

    def test_active_pairs_cleared_on_exception(self) -> None:
        active_pairs: t.Set[t.Tuple[int, int]] = set()
        with pytest.raises(ValueError, match="List limit exceeded"):
            Utils.merge(
                ["a"],
                ["b"],
                DecodeOptions(list_limit=1, raise_on_limit_exceeded=True),
                _active_pairs=active_pairs,
            )
        assert not active_pairs
