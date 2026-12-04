"""迁移漂移检测脚本自身的守卫（不连库）。

`scripts/check_migration_drift.py` 是「迁移链 ↔ 模型元数据」漂移的唯一自动化发现手段
（conftest 用 `create_all` 建测试库、**不跑 alembic**，所以漂移在架构上不会被任何
业务测试发现）。但脚本本身也是代码 —— 如果有人新增迁移用了 fake op 没覆盖的指令，
脚本会静默漏掉那部分 schema，漂移检测就变成了「看起来在跑其实没查」。

这里只断言：
1. 迁移链能解析（单线、无环、base/head 各一个）；
2. 全部 `upgrade()` 能在 fake op 下重放成功；
3. **fake op 覆盖了迁移实际用到的全部指令**（`UNHANDLED` 为空）；
4. 模型导入清单与 `alembic/env.py` 一致 —— env.py 漏导入的模型 autogenerate 看不见。

**不**断言「无漂移」：漂移清单由主审写迁移消解，消解后本测试自然仍绿。
真正把漂移挡在门外的门禁是 CI 里的 `uv run alembic check`。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = BACKEND_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_migration_drift as drift  # noqa: E402


def _load_module():
    """重新载入，保证 UNHANDLED 从空集开始（其它用例可能已污染）。"""
    import importlib

    return importlib.reload(drift)


def test_migration_chain_is_single_line():
    mod = _load_module()
    chain = mod.build_chain()
    assert len(chain) >= 1
    # 链上 revision 不重复
    revs = [rev for rev, _ in chain]
    assert len(revs) == len(set(revs))
    # head 必须是链尾
    assert mod._read_revisions(chain[-1][1])[0] == revs[-1]


def test_all_upgrades_replay_with_fake_op():
    mod = _load_module()
    chain = mod.build_chain()
    state = mod.replay(chain)
    assert state.tables, "重放后一张表都没有 —— fake op 大概率没生效"
    # 关键表必须在（漏了说明某个 create_table 没被记录）
    for t in ("sys_user", "sys_audit_log", "approval_instance", "crm_customer"):
        assert t in state.tables, f"迁移终态缺表 {t}"


def test_fake_op_covers_every_migration_directive():
    """新增迁移用了 fake op 未覆盖的 op.* 时必须失败，否则漂移检测会静默漏查。"""
    mod = _load_module()
    mod.replay(mod.build_chain())
    assert not mod.UNHANDLED, (
        f"迁移用到了 fake op 未覆盖的指令：{sorted(mod.UNHANDLED)} —— "
        "请在 scripts/check_migration_drift.py::FakeOp 里补上对应的记录实现"
    )


def test_model_module_list_matches_alembic_env():
    """脚本的模型导入清单必须覆盖 alembic/env.py 导入的全部模型模块。

    env.py 漏导入的模型 autogenerate 看不见 —— 那部分漂移永远查不出来。
    """
    env_src = (BACKEND_ROOT / "alembic" / "env.py").read_text(encoding="utf-8")
    tree = ast.parse(env_src)
    env_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.modules"):
            for alias in node.names:
                env_modules.add(f"{node.module}.{alias.name}")
    assert env_modules, "alembic/env.py 里没解析到任何 app.modules.* 导入"
    missing = env_modules - set(drift.MODEL_MODULES)
    assert not missing, f"scripts/check_migration_drift.py 漏了 env.py 导入的模型：{sorted(missing)}"
