"""迁移链 ↔ 模型元数据 漂移检测（静态，不连库）。

为什么需要它
------------
`tests/conftest.py` 用 `Base.metadata.create_all` 建测试库、**不跑 alembic**；CI 的
`alembic upgrade head` 又打在 `bizsys` 库而 pytest 打的是 `bizsys_test`。
结果：**迁移链与模型之间的漂移在架构上永远不会被任何测试发现**，
只有下一次 `alembic revision --autogenerate` 才会暴露 —— 而那时它会
`DROP INDEX` 再重建（唯一索引在窗口期内失效）。

本脚本用「记录型 fake op」按链序重放全部 `upgrade()`，得到迁移链终态，
再与 `Base.metadata` 逐项比对，输出：

  1. 模型有、迁移无（表 / 列 / 索引 / 唯一约束）
  2. 迁移有、模型无
  3. 同名但列或唯一性不同（**最危险**：autogenerate 会 DROP + CREATE）

不连接任何数据库 —— 只 import 模型（`create_engine` 是惰性的，不会建连接）。

用法：
    cd backend && python scripts/check_migration_drift.py [--json] [--quiet]
退出码：0 = 无漂移；1 = 有漂移；2 = 迁移链本身有问题（断链 / 多 head）。
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import types
from pathlib import Path

from sqlalchemy.inspection import _registrars  # noqa: F401  (SQLAlchemy 无公开的检查器注册 API)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_ROOT / "alembic" / "versions"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# ---------------------------------------------------------------------------
# 模型导入清单 —— 必须与 alembic/env.py 保持一致（env.py 漏导入的模型
# autogenerate 看不见，同样是漂移源）。
# ---------------------------------------------------------------------------
MODEL_MODULES = [
    "app.common.attachments",  # 0.30.0 sys_attachment（复合主键，不继承 BaseModel）
    "app.modules.admin.models",
    "app.modules.aicenter.models",
    "app.modules.approval.models",
    "app.modules.asset.models",
    "app.modules.asset.equipment_models",
    "app.modules.asset.maint_models",
    "app.modules.asset.metrology_models",
    "app.modules.asset.compliance_models",
    "app.modules.asset.resource_models",
    "app.modules.auth.models",
    "app.modules.contract.models",
    "app.modules.crm.models",
    "app.modules.digitalasset.models",
    "app.modules.ehs.models",
    "app.modules.finance.models",
    "app.modules.feedback.models",
    "app.modules.hr.models",
    "app.modules.integration.models",
    "app.modules.knowledge.models",
    "app.modules.mes.models",
    "app.modules.modelcenter.models",
    "app.modules.oa.models",
    "app.modules.portal.models",
    "app.modules.procurement.models",
    "app.modules.production.models",
    "app.modules.project.models",
    "app.modules.quality.models",
    "app.modules.recycle.models",
    "app.modules.report.models",
    "app.modules.safety.models",
    "app.modules.sales.models",
    "app.modules.settings.models",
    "app.modules.task.models",
    "app.modules.visitor.models",
]


# ---------------------------------------------------------------------------
# 迁移链解析
# ---------------------------------------------------------------------------
_REVISION_RE = re.compile(r"^revision(?::\s*str)?\s*=\s*[\"']([^\"']+)[\"']", re.M)
_DOWN_RE = re.compile(r"^down_revision(?::\s*[^=]+)?\s*=\s*(.+)$", re.M)


def _read_revisions(path: Path) -> tuple[str, str | None]:
    """从迁移文件源码里取 (revision, down_revision)。不 import，避免副作用。"""
    text = path.read_text(encoding="utf-8")
    m = _REVISION_RE.search(text)
    if not m:
        raise ValueError(f"{path.name}: 找不到 revision")
    revision = m.group(1)
    d = _DOWN_RE.search(text)
    down: str | None = None
    if d:
        raw = d.group(1).strip()
        if raw not in ("None", ""):
            mm = re.match(r"[\"']([^\"']+)[\"']", raw)
            if mm:
                down = mm.group(1)
            elif raw.startswith("("):  # 多父（merge 迁移）
                downs = re.findall(r"[\"']([^\"']+)[\"']", raw)
                down = downs[0] if downs else None
    return revision, down


def build_chain() -> list[tuple[str, Path]]:
    """按 base → head 排好序的 [(revision, path)]。断链 / 多 head 抛错。"""
    nodes: dict[str, tuple[str | None, Path]] = {}
    for p in sorted(VERSIONS_DIR.glob("*.py")):
        if p.name.startswith("__"):
            continue
        rev, down = _read_revisions(p)
        nodes[rev] = (down, p)

    children: dict[str | None, list[str]] = {}
    for rev, (down, _) in nodes.items():
        children.setdefault(down, []).append(rev)

    heads = [rev for rev in nodes if rev not in {d for d, _ in nodes.values()}]
    if len(heads) != 1:
        raise ValueError(f"迁移链有 {len(heads)} 个 head：{heads}（应为 1）")
    roots = children.get(None, [])
    if len(roots) != 1:
        raise ValueError(f"迁移链有 {len(roots)} 个 base：{roots}（应为 1）")

    chain: list[tuple[str, Path]] = []
    cur: str | None = roots[0]
    seen: set[str] = set()
    while cur is not None:
        if cur in seen:
            raise ValueError(f"迁移链成环：{cur}")
        seen.add(cur)
        chain.append((cur, nodes[cur][1]))
        nxt = children.get(cur, [])
        if len(nxt) > 1:
            raise ValueError(f"迁移链在 {cur} 处分叉：{nxt}（本仓约定单线无分支）")
        cur = nxt[0] if nxt else None
    if len(chain) != len(nodes):
        missing = set(nodes) - seen
        raise ValueError(f"迁移链断裂，孤立迁移：{sorted(missing)}")
    return chain


# ---------------------------------------------------------------------------
# 记录型 fake op
# ---------------------------------------------------------------------------
def _ident(v: object) -> str:
    """把 op.f('x') / 'x' / sa.text('x') 统一成字符串标识符。"""
    if isinstance(v, str):
        return v
    name = getattr(v, "name", None)
    if isinstance(name, str):
        return name
    return str(v)


class _FakeResult:
    def __init__(self, sql: object = None, value: int = 1) -> None:
        self._sql = sql
        self._value = value

    def scalar(self, sql=None, *_a, **_k):
        # 答案由 _FakeConn._answer 按**重放状态**算好放在 _value 里；
        # 这里不能再对 "COUNT(" 做嗅探 —— information_schema 的存在性查询本身
        # 就是 `SELECT COUNT(*) FROM information_schema.statistics ...`，
        # 一旦嗅探就会把「已存在」误判成 0，让迁移里的幂等守卫全部走错分支
        # （曾导致 nk2b3c4d5e6 的 drop_index 被静默跳过）。
        return self._value

    def fetchall(self):
        return []

    def scalars(self):
        # 迁移里常见的 `.scalars().all()`（如排序规则统一）在重放时返回空集即可
        return self

    def all(self):
        return []

    def fetchone(self):
        return None

    def mappings(self):
        # 0.30 统一附件迁移用 `.mappings().all()` 读存量行；fake 重放没有存量数据，
        # 返回空结果集即可（结构重放不受影响）。
        class _EmptyMappings:
            def all(self):
                return []

            def first(self):
                return None

        return _EmptyMappings()


_INFO_STATISTICS_RE = re.compile(r"information_schema\.statistics", re.I)
_INFO_COLUMNS_RE = re.compile(r"information_schema\.columns", re.I)
_TABLE_PARAM_RE = re.compile(r"table_name\s*=\s*:t", re.I)
_INDEX_PARAM_RE = re.compile(r"index_name\s*=\s*:n", re.I)
_COLUMN_PARAM_RE = re.compile(r"column_name\s*=\s*:c", re.I)


class _FakeConn:
    """按重放状态回答 information_schema 查询，让迁移里的幂等守卫真正生效。"""

    def __init__(self, state: SchemaState | None = None) -> None:
        self._state = state

    def execute(self, sql=None, params=None, *_a, **_k):
        return _FakeResult(sql, self._answer(sql, params))

    def scalar(self, sql=None, params=None, *_a, **_k):
        return self.execute(sql, params).scalar()

    def _answer(self, sql: object, params: object) -> int:
        if self._state is None:
            return 1
        text = "" if sql is None else str(sql)
        p = params if isinstance(params, dict) else {}
        if _INFO_STATISTICS_RE.search(text) and _TABLE_PARAM_RE.search(text):
            table = self._state.tables.get(p.get("t", ""))
            return 1 if table and p.get("n") in table["indexes"] else 0
        if _INFO_COLUMNS_RE.search(text) and _TABLE_PARAM_RE.search(text):
            table = self._state.tables.get(p.get("t", ""))
            return 1 if table and p.get("c") in table["cols"] else 0
        # 其余 COUNT(*) 都是「建唯一索引前的重复检测」：重放的是空库，恒无重复
        if "COUNT(" in text.upper():
            return 0
        return 1


class _FakeInspector:
    """`sa.inspect(_FakeConn)` 的检查器 —— 0.30 统一附件迁移用
    `inspect(bind).has_table/get_columns` 做幂等守卫，不注册会被
    `NoInspectionAvailable` 拒绝。"""

    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn

    def has_table(self, name: str) -> bool:
        st = self._conn._state
        if st is None:
            return True  # 无重放状态时按「已存在」回答（与 _FakeConn._answer 口径一致）
        return name in st.tables

    def get_columns(self, table: str) -> list[dict]:
        st = self._conn._state
        if st is None:
            return []
        t = st.tables.get(table) or {}
        return [{"name": c} for c in t.get("cols", {})]

    def get_indexes(self, table: str) -> list[dict]:
        """0.33 死列下线迁移用 `inspect(bind).get_indexes` 判断索引是否还在。"""
        st = self._conn._state
        if st is None:
            return []
        t = st.tables.get(table) or {}
        return [{"name": n} for n in t.get("indexes", {})]


_registrars[_FakeConn] = _FakeInspector


class SchemaState:
    def __init__(self) -> None:
        # table -> {"cols": {name: type_repr}, "indexes": {name: {"cols": [...], "unique": bool}},
        #          "uqs": [{"cols": [...], "name": str|None}]}
        self.tables: dict[str, dict] = {}
        self.raw_sql: list[str] = []

    def table(self, name: str) -> dict:
        return self.tables.setdefault(name, {"cols": {}, "indexes": {}, "uqs": []})


_ALTER_DROP_RE = re.compile(r"ALTER\s+TABLE\s+`?(\w+)`?(.*)$", re.I | re.S)
_DROP_COL_RE = re.compile(r"DROP\s+COLUMN\s+`?(\w+)`?", re.I)
_ADD_COL_RE = re.compile(r"ADD\s+COLUMN\s+`?(\w+)`?", re.I)
_CREATE_IDX_RE = re.compile(
    r"CREATE\s+(UNIQUE\s+)?INDEX\s+`?(\w+)`?\s+ON\s+`?(\w+)`?\s*\(([^)]*)\)", re.I
)


class FakeOp:
    """只记录、不执行。覆盖本仓迁移实际用到的全部 op（见 grep 统计）。"""

    def __init__(self, state: SchemaState) -> None:
        self.s = state

    # --- 标识符 / 连接 ---
    def f(self, name: str) -> str:
        return name

    def get_bind(self):
        return _FakeConn(self.s)

    def execute(self, sql, *_a, **_k):
        text = str(sql)
        self.s.raw_sql.append(text)
        self._apply_raw(text)
        return _FakeResult()

    def _apply_raw(self, text: str) -> None:
        """极少数迁移用裸 SQL 做 DDL（n8 的 ALTER TABLE ... DROP COLUMN）。"""
        m = _ALTER_DROP_RE.search(text)
        if m:
            table, body = m.group(1), m.group(2)
            if table in self.s.tables:
                for col in _DROP_COL_RE.findall(body):
                    self.s.tables[table]["cols"].pop(col, None)
                for col in _ADD_COL_RE.findall(body):
                    self.s.tables[table]["cols"].setdefault(col, "<raw>")
        for uniq, name, table, cols in _CREATE_IDX_RE.findall(text):
            t = self.s.table(table)
            t["indexes"][name] = {
                "cols": [c.strip().strip("`") for c in cols.split(",") if c.strip()],
                "unique": bool(uniq),
            }

    # --- 表 ---
    def create_table(self, name: str, *items, **_kw):
        import sqlalchemy as sa

        t = self.s.table(name)
        for it in items:
            if isinstance(it, sa.Column):
                t["cols"][it.name] = _type_repr(it)
            elif isinstance(it, sa.UniqueConstraint):
                cols = _uq_cols(it)
                # MySQL 对未命名单列唯一约束自动用列名命名（后续 drop_constraint("code") 靠它）
                t["uqs"].append({"cols": cols, "name": it.name or (cols[0] if len(cols) == 1 else None)})

    def drop_table(self, name: str, **_kw):
        self.s.tables.pop(name, None)

    def rename_table(self, old: str, new: str, **_kw):
        if old in self.s.tables:
            self.s.tables[new] = self.s.tables.pop(old)

    # --- 列 ---
    def add_column(self, table: str, column, **_kw):
        import sqlalchemy as sa

        if isinstance(column, sa.Column):
            self.s.table(table)["cols"][column.name] = _type_repr(column)

    def drop_column(self, table: str, column, **_kw):
        if table in self.s.tables:
            self.s.tables[table]["cols"].pop(_ident(column), None)

    def alter_column(self, table: str, column, **kw):
        t = self.s.table(table)
        name = _ident(column)
        new_type = kw.get("type_")
        if new_type is not None:
            t["cols"][name] = str(new_type)
            return
        t["cols"].setdefault(name, "<altered>")

    # --- 索引 ---
    def create_index(self, name, table, columns, unique: bool = False, **_kw):
        cols = [_ident(c) for c in (columns or [])]
        self.s.table(_ident(table))["indexes"][_ident(name)] = {"cols": cols, "unique": bool(unique)}

    def drop_index(self, name, table_name=None, **_kw):
        if table_name is not None and _ident(table_name) in self.s.tables:
            self.s.tables[_ident(table_name)]["indexes"].pop(_ident(name), None)

    # --- 约束 ---
    def create_unique_constraint(self, name, table, columns, **_kw):
        self.s.table(_ident(table))["uqs"].append(
            {"cols": [_ident(c) for c in columns], "name": _ident(name)}
        )

    def create_foreign_key(self, *_a, **_kw):
        return None

    def drop_constraint(self, name, table, type_=None, **_kw):
        if name is None or table is None:
            return None
        t = self.s.tables.get(_ident(table))
        if not t:
            return None
        if type_ == "unique":
            t["uqs"] = [u for u in t["uqs"] if u["name"] != _ident(name)]
        return None

    # --- 兜底：未预料的 op 不应让检测崩掉，但要显式报出来 ---
    def __getattr__(self, item):
        def _noop(*_a, **_k):
            UNHANDLED.add(item)
            return None

        return _noop


UNHANDLED: set[str] = set()


def _type_repr(col) -> str:
    try:
        return str(col.type)
    except Exception:  # noqa: BLE001
        return "?"


def _uq_cols(con) -> list[str]:
    """取 UniqueConstraint 的列名。

    `op.create_table` 里的约束尚未绑定到 Table，`con.columns` 是空的，
    实际列名在 `_pending_colargs` 里 —— 不兜底会得到「空列唯一约束」的假漂移。
    """
    try:
        cols = [getattr(c, "name", None) or str(c) for c in con.columns]
    except Exception:  # noqa: BLE001
        cols = []
    if cols:
        return cols
    return [_ident(c) for c in getattr(con, "_pending_colargs", [])]


def _uq_key(cols: list[str]) -> tuple[str, ...]:
    return tuple(sorted(c.lower() for c in cols))


# ---------------------------------------------------------------------------
# 重放
# ---------------------------------------------------------------------------
def replay(chain: list[tuple[str, Path]]) -> SchemaState:
    import sqlalchemy as sa  # noqa: F401  (迁移文件自己 import sqlalchemy)

    state = SchemaState()
    fake_op = FakeOp(state)

    stub = types.ModuleType("alembic")
    stub.op = fake_op  # type: ignore[attr-defined]
    # 迁移文件顶部是 `from alembic import op` —— 必须先把 sys.modules['alembic'] 换成桩。
    # 但**用完必须还原**：本脚本也会被当作库导入（tests/test_migration_drift_script.py），
    # 留着桩会让同一进程里其它需要真 alembic 的代码拿到假 op。
    previous = sys.modules.get("alembic")
    sys.modules["alembic"] = stub
    try:
        for rev, path in chain:
            src = path.read_text(encoding="utf-8")
            mod = types.ModuleType(f"mig_{rev}")
            mod.__dict__["__file__"] = str(path)
            exec(compile(src, str(path), "exec"), mod.__dict__)  # noqa: S102
            upgrade = mod.__dict__.get("upgrade")
            if upgrade is None:
                raise ValueError(f"{path.name}: 没有 upgrade()")
            upgrade()
    finally:
        if previous is None:
            sys.modules.pop("alembic", None)
        else:
            sys.modules["alembic"] = previous
    return state


# ---------------------------------------------------------------------------
# 模型侧
# ---------------------------------------------------------------------------
def load_metadata():
    import os

    os.environ.setdefault("DB_URL", "mysql+pymysql://root:x@127.0.0.1:3306/bizsys")
    os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
    os.environ.setdefault("JWT_SECRET", "0" * 40)
    from app.core.db import Base

    for m in MODEL_MODULES:
        importlib.import_module(m)
    return Base.metadata


def model_view(metadata) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for name, table in metadata.tables.items():
        idx = {}
        for i in table.indexes:
            cols = []
            for c in i.columns:
                cols.append(getattr(c, "name", None) or str(c))
            idx[i.name or f"<unnamed:{name}>"] = {"cols": cols, "unique": bool(i.unique)}
        uqs = []
        for con in table.constraints:
            if con.__class__.__name__ == "UniqueConstraint":
                uqs.append({"cols": _uq_cols(con), "name": con.name})
        out[name] = {
            "cols": {c.name: _type_repr(c) for c in table.columns},
            "indexes": idx,
            "uqs": uqs,
        }
    return out


# ---------------------------------------------------------------------------
# 比对
# ---------------------------------------------------------------------------
def diff(mig: SchemaState, mdl: dict) -> dict:
    mt, mm = set(mig.tables), set(mdl)
    res = {
        "tables_model_only": sorted(mm - mt),
        "tables_migration_only": sorted(mt - mm),
        "columns_model_only": [],
        "columns_migration_only": [],
        "columns_type_mismatch": [],
        "indexes_model_only": [],
        "indexes_migration_only": [],
        "indexes_conflict": [],
        "uqs_model_only": [],
        "uqs_migration_only": [],
        "unique_model_only": [],
        "unique_migration_only": [],
    }
    for t in sorted(mt & mm):
        mcols, gcols = mdl[t]["cols"], mig.tables[t]["cols"]
        for c in sorted(set(mcols) - set(gcols)):
            res["columns_model_only"].append(f"{t}.{c} ({mcols[c]})")
        for c in sorted(set(gcols) - set(mcols)):
            res["columns_migration_only"].append(f"{t}.{c} ({gcols[c]})")
        for c in sorted(set(mcols) & set(gcols)):
            if mcols[c] != gcols[c]:
                res["columns_type_mismatch"].append(
                    f"{t}.{c}: 模型={mcols[c]} vs 迁移={gcols[c]}"
                )

        mi, gi = mdl[t]["indexes"], mig.tables[t]["indexes"]
        for n in sorted(set(mi) - set(gi)):
            res["indexes_model_only"].append(_idx_line(t, n, mi[n]))
        for n in sorted(set(gi) - set(mi)):
            res["indexes_migration_only"].append(_idx_line(t, n, gi[n]))
        for n in sorted(set(mi) & set(gi)):
            if [c.lower() for c in mi[n]["cols"]] != [c.lower() for c in gi[n]["cols"]] or (
                mi[n]["unique"] != gi[n]["unique"]
            ):
                res["indexes_conflict"].append(
                    f"{t}.{n}: 模型={_idx_spec(mi[n])} vs 迁移={_idx_spec(gi[n])}"
                )

        mu = {_uq_key(u["cols"]): u for u in mdl[t]["uqs"]}
        gu = {_uq_key(u["cols"]): u for u in mig.tables[t]["uqs"]}
        for k in sorted(set(mu) - set(gu)):
            res["uqs_model_only"].append(f"{t} UNIQUE ({', '.join(mu[k]['cols'])})")
        for k in sorted(set(gu) - set(mu)):
            res["uqs_migration_only"].append(
                f"{t} UNIQUE ({', '.join(gu[k]['cols'])}) [迁移约束名 {gu[k]['name'] or '未命名'}]"
            )

        # 唯一性覆盖：某组列在一侧「唯一」、另一侧「不唯一」时，
        # 唯一性可能在生产上并未真正生效（或模型漏声明）。索引与唯一约束都算覆盖。
        for label, mine, theirs in (("模型", mdl[t], mig.tables[t]), ("迁移", mig.tables[t], mdl[t])):
            for src, name in (
                [(i, n) for n, i in mine["indexes"].items() if i["unique"]]
                + [(u, u["name"] or "<unnamed>") for u in mine["uqs"]]
            ):
                cols = src["cols"]
                if not cols:
                    continue
                key = _uq_key(cols)
                covered = any(
                    (i["unique"] and _uq_key(i["cols"]) == key) for i in theirs["indexes"].values()
                ) or any(_uq_key(u["cols"]) == key for u in theirs["uqs"])
                if not covered and label == "模型":
                    res["unique_model_only"].append(f"{t} ({', '.join(cols)}) [{name}]")
                elif not covered and label == "迁移":
                    res["unique_migration_only"].append(f"{t} ({', '.join(cols)}) [{name}]")
    return res


def _idx_spec(i: dict) -> str:
    return f"{'UNIQUE ' if i['unique'] else ''}({', '.join(i['cols'])})"


def _idx_line(table: str, name: str, i: dict) -> str:
    return f"{table}.{name} {_idx_spec(i)}"


def main() -> int:
    ap = argparse.ArgumentParser(description="迁移链 ↔ 模型元数据漂移检测（不连库）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--quiet", action="store_true", help="只在有漂移时输出")
    args = ap.parse_args()

    try:
        chain = build_chain()
    except ValueError as exc:
        print(f"[FATAL] {exc}", file=sys.stderr)
        return 2

    mig = replay(chain)
    metadata = load_metadata()
    mdl = model_view(metadata)
    res = diff(mig, mdl)

    total = sum(len(v) for v in res.values())

    if args.json:
        print(json.dumps({"chainLength": len(chain), "drift": res}, ensure_ascii=False, indent=2))
        return 1 if total else 0

    print(f"迁移链：{len(chain)} 个迁移，base={chain[0][0]} → head={chain[-1][0]}")
    print(f"迁移终态：{len(mig.tables)} 表 / {sum(len(t['cols']) for t in mig.tables.values())} 列 / "
          f"{sum(len(t['indexes']) for t in mig.tables.values())} 索引")
    print(f"模型元数据：{len(mdl)} 表 / {sum(len(t['cols']) for t in mdl.values())} 列 / "
          f"{sum(len(t['indexes']) for t in mdl.values())} 索引")
    if UNHANDLED:
        print(f"[WARN] fake op 未覆盖的 op 调用（结果可能不准）：{sorted(UNHANDLED)}")

    if total == 0:
        if not args.quiet:
            print("\n[OK] 无漂移：迁移链终态与模型元数据一致。")
        return 0

    labels = {
        "tables_model_only": "模型有、迁移无 —— 表",
        "tables_migration_only": "迁移有、模型无 —— 表",
        "columns_model_only": "模型有、迁移无 —— 列（create_all 有、alembic 无 → 生产缺列）",
        "columns_migration_only": "迁移有、模型无 —— 列（下次 autogenerate 会 DROP）",
        "columns_type_mismatch": "列类型不一致（`alembic check` 的 compare_type 会报；生产列宽可能不足）",
        "indexes_model_only": "模型有、迁移无 —— 索引（生产缺索引）",
        "indexes_migration_only": "迁移有、模型无 —— 索引（下次 autogenerate 会 DROP）",
        "indexes_conflict": "同名索引定义不一致（autogenerate 会 DROP + 重建，唯一约束窗口期失效）",
        "uqs_model_only": "模型有、迁移无 —— 唯一约束",
        "uqs_migration_only": "迁移有、模型无 —— 唯一约束",
        "unique_model_only": "模型声明唯一、迁移链未强制唯一（**生产上唯一性可能不生效**）",
        "unique_migration_only": "迁移链强制唯一、模型未声明（模型漏标 unique）",
    }
    for key, label in labels.items():
        items = res[key]
        if not items:
            continue
        print(f"\n## {label}（{len(items)}）")
        for it in items:
            print(f"  - {it}")
    print(f"\n[ERROR] 共 {total} 处漂移。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
