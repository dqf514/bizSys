"""scripts/oneoff/oneoff_guard 一次性脚本守卫单测（纯判定与 sys.argv 清理，不触碰任何数据库）。"""

import importlib.util
import sys
from pathlib import Path

import pytest

_MOD_PATH = Path(__file__).resolve().parents[1] / "scripts" / "oneoff" / "oneoff_guard.py"
_spec = importlib.util.spec_from_file_location("oneoff_guard", _MOD_PATH)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules["oneoff_guard"] = _mod
_spec.loader.exec_module(_mod)


def test_noninteractive_without_confirm_requires_manual():
    d = _mod.evaluate_oneoff(["script.py"], {}, "mysql+pymysql://root:pw@127.0.0.1:3306/bizsys")
    assert d.status == "confirm"


def test_explicit_flag_is_accepted_and_stripped_from_argv():
    d = _mod.evaluate_oneoff(["script.py", "--yes-oneoff", "--apply"], {}, "http://127.0.0.1:8000/api/v1")
    assert d.status == "ok"
    assert d.argv == ["script.py", "--apply"]


def test_env_confirm_accepted():
    d = _mod.evaluate_oneoff(["script.py"], {_mod.CONFIRM_ENV: "1"}, "http://localhost:8000")
    assert d.status == "ok"


def test_suspected_prod_database_name_hard_refused():
    d = _mod.evaluate_oneoff(
        ["script.py", "--yes-oneoff"],
        {},
        "mysql+pymysql://root:pw@127.0.0.1:3306/bizsys_prod",
    )
    assert d.status == "refuse"


def test_remote_host_refused_without_allow_remote_and_overridable():
    url = "mysql+pymysql://u:p@10.1.2.3:3306/bizsys"
    assert _mod.evaluate_oneoff(["s.py", "--yes-oneoff"], {}, url).status == "refuse"
    d = _mod.evaluate_oneoff(["s.py", "--yes-oneoff"], {_mod.ALLOW_REMOTE_ENV: "1"}, url)
    assert d.status == "ok"


def test_enforce_noninteractive_exits_before_touching_db(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["fake_script.py"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit):
        _mod.enforce_oneoff_guard("http", "fake_script", "http://127.0.0.1:8000/api/v1")
