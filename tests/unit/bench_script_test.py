"""``scripts/bench_decode_merge.py`` rejects a mistyped workload name instead of running nothing."""

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "bench_decode_merge.py"


@pytest.mark.skipif(not _SCRIPT.exists(), reason="scripts/ is not part of the source distribution")
def test_unknown_workload_name_is_rejected(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    spec = importlib.util.spec_from_file_location("bench_decode_merge", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # its dataclass looks the module up
    spec.loader.exec_module(module)

    status = module.main(["--only", "duplicates,nope", "--sizes", "4,8,16", "--check"])

    assert status == 2
    assert "unknown workload: nope" in capsys.readouterr().err
