"""模型中心平台能力端点（0.39.0）—— 11 个 BI / 看板 / 数据质量端点的形状与口径。

覆盖三件事：

1. **形状**：每个端点返回 `code == 0` 且出参字段齐（前端 `BiSummary` / `LifecycleView` /
   `QualityView` / `ResourceCostView` / `QcCenter` 五个页面直接吃这些字段）；
2. **重算幂等**：`POST /bi/cost/recalc` 连跑两次，第二次 `created` / `updated` 都必须是 0 ——
   工单占位行只补缺失、外协行金额与单据一致就不动、报价基线只补缺失；
3. **诊断只读**：`/qc/orphans` 与 `/qc/duplicates` **不改数据**（调用前后行数不变），
   口径是「找出来给管理员看」，不是清洗。

`mc_scan_log` 的幂等与只读由 `tests/test_mc_scan_idempotent.py` 单独守。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.mes.models import Outsourcing, WorkOrder
from app.modules.modelcenter import qc as qc_svc
from app.modules.modelcenter import wiring
from app.modules.project.models import Project, ProjectCostLedger

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/modelcenter"

PROJECT_NO = f"PJ{SUF}"
WO_NO = f"WO{SUF}"
OS_NO = f"OS{SUF}"
OS_PRICE = 1234.56


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


@pytest.fixture(scope="module")
def ctx():
    """一个项目 + 一张完工工单 + 一张已验收外协单（重算的三类来源里覆盖两类）。"""
    with _session(commit=True) as db:
        project = Project(project_no=PROJECT_NO, name=f"BI 端点测试项目 {SUF}", status="executing")
        db.add(project)
        db.flush()
        db.add_all(
            [
                WorkOrder(work_order_no=WO_NO, project_no=PROJECT_NO, status="done"),
                Outsourcing(order_no=OS_NO, project_no=PROJECT_NO, status="accepted", price=OS_PRICE),
            ]
        )
        db.flush()
        project_id = project.id
    return {"projectId": project_id, "projectNo": PROJECT_NO}


def _get(client, headers, path: str, **params) -> dict:
    r = client.get(f"{BASE}{path}", headers=headers, params=params or None).json()
    assert r["code"] == 0, r
    return r["data"]


# ---------------- 平台自检 ----------------


def test_ping_and_flows(client, admin_headers):
    wiring.install()  # 幂等；本文件不依赖执行顺序
    ping = _get(client, admin_headers, "/ping")
    assert ping["status"] == "up"
    assert ping["flowCount"] > 0
    assert ping["stateLabelCount"] > 0

    flows = _get(client, admin_headers, "/flows")["items"]
    assert flows
    codes = {f["code"] for f in flows}
    assert {"mes_work_order", "qms_capa", "prj_shipment", "ehs_chemical"} <= codes
    one = flows[0]
    assert {"code", "label", "model", "field", "states", "edges"} <= set(one)
    assert one["states"] and {"code", "label"} <= set(one["states"][0])
    assert one["edges"] and {"action", "from", "to", "perm", "needFields", "label"} <= set(one["edges"][0])


# ---------------- BI ----------------


def test_bi_summary_shape(client, admin_headers):
    data = _get(client, admin_headers, "/bi/summary")
    assert data["asOf"]
    assert {"total", "open", "byStatus"} <= set(data["project"])
    assert {"total", "done", "doneRate", "byStatus"} <= set(data["workOrder"])
    assert {"inspections", "judged", "pass", "fail", "passRate", "ncrOpen", "capaOpen", "capaOverdue", "audits"} <= set(
        data["quality"]
    )
    assert {"maintOrders", "turntableJobs", "live", "liveTotal"} <= set(data["asset"])
    assert {"total", "signed", "awaitingSign", "byStatus"} <= set(data["delivery"])
    assert {"byType", "bySource", "baseline", "actual", "total"} <= set(data["cost"])
    assert {"lastScanDate", "logTotal"} <= set(data["scan"])
    # 状态标签一律由服务端下发（英文码 + 中文标签），前端不写死
    for row in data["project"]["byStatus"]:
        assert row["statusText"]
    # 当前风险现算，与扫描日志无关（0.58.1 起 10 类：+数值越界 value_range +低库存 low_stock）
    assert len(data["asset"]["live"]) == 10


def test_bi_cost_shape_and_caliber(client, admin_headers, ctx):
    data = _get(client, admin_headers, "/bi/cost", projectId=ctx["projectId"])
    # 口径文案由服务端下发 —— 前端不写死
    assert data["caliber"] and data["caliberEn"]
    assert data["costTypes"] and data["costSources"]
    assert isinstance(data["byPeriod"], list)
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["projectNo"] == PROJECT_NO
    assert {
        "projectId",
        "projectName",
        "status",
        "statusText",
        "byType",
        "bySource",
        "baseline",
        "actual",
        "total",
    } <= set(item)

    # 不存在的项目 → 业务错误，不是 500
    r = client.get(f"{BASE}/bi/cost", headers=admin_headers, params={"projectId": 99999999}).json()
    assert r["code"] != 0


def test_recalc_is_idempotent(client, admin_headers, ctx):
    pid = ctx["projectId"]

    first = client.post(f"{BASE}/bi/cost/recalc", headers=admin_headers, json={"projectId": pid}).json()
    assert first["code"] == 0, first
    d1 = first["data"]
    assert d1["projectCount"] == 1
    assert d1["created"] >= 2, d1
    assert d1["updated"] == 0
    assert d1["truncated"] is False
    assert {i["sourceType"] for i in d1["items"]} >= {"work_order", "outsourcing"}

    # 工单占位行金额 0、外协行金额以单据 price 为权威
    amounts = {(i["sourceType"], i["costType"]): i["amount"] for i in d1["items"]}
    assert amounts[("work_order", "labor")] == 0
    assert amounts[("outsourcing", "outsourced")] == OS_PRICE

    second = client.post(f"{BASE}/bi/cost/recalc", headers=admin_headers, json={"projectId": pid}).json()
    assert second["code"] == 0, second
    d2 = second["data"]
    assert d2["created"] == 0, d2["items"]
    assert d2["updated"] == 0, d2["items"]
    assert d2["items"] == []

    # 幂等键 (project_id, source_type, source_no, cost_type)：每个来源恰好一行
    with _session() as db:
        rows = list(
            db.scalars(
                select(ProjectCostLedger).where(
                    ProjectCostLedger.project_id == pid,
                    ProjectCostLedger.deleted == 0,
                )
            ).all()
        )
        keys = [(r.source_type, r.source_no, r.cost_type) for r in rows]
        assert len(keys) == len(set(keys)), keys
        assert ("work_order", WO_NO, "labor") in keys
        assert ("outsourcing", OS_NO, "outsourced") in keys
        # 重算绝不覆盖人工核过价的金额（工单占位行仍是 0，外协行仍是单据价）
        by_key = {(r.source_type, r.source_no, r.cost_type): float(r.amount or 0) for r in rows}
        assert by_key[("work_order", WO_NO, "labor")] == 0
        assert by_key[("outsourcing", OS_NO, "outsourced")] == OS_PRICE


def test_recalc_without_project_runs_all(client, admin_headers):
    """不传 `projectId` = 全部未软删项目（不报错、不 500）。"""
    r = client.post(f"{BASE}/bi/cost/recalc", headers=admin_headers, json={}).json()
    assert r["code"] == 0, r
    assert r["data"]["projectCount"] >= 1
    assert {"created", "updated", "skipped", "items", "truncated"} <= set(r["data"])


# ---------------- 视图 ----------------


def test_project_lifecycle_view(client, admin_headers, ctx):
    data = _get(client, admin_headers, "/views/project-lifecycle", projectId=ctx["projectId"])
    assert data["total"] == 1
    row = data["items"][0]
    assert row["projectNo"] == PROJECT_NO
    assert {"total", "done", "rate"} <= set(row["wbs"])
    assert {"rounds", "openRounds", "openItems"} <= set(row["review"])
    assert {"baseline", "actual", "total"} <= set(row["cost"])
    assert {"total", "signed"} <= set(row["shipment"])
    assert {"status", "statusText", "archivedAt"} <= set(row["closure"])
    # 门禁是注册表：没注册的不出现；没有 WBS 行 = 未通过
    assert isinstance(row["gates"], list)
    assert row["gatesPassed"] is all(g["passed"] for g in row["gates"])
    assert row["blockedGates"] == [g["code"] for g in row["gates"] if not g["passed"]]


def test_quality_view(client, admin_headers):
    data = _get(client, admin_headers, "/views/quality")
    assert data["asOf"]
    assert {"total", "judged", "pass", "fail", "passRate", "byType"} <= set(data["inspection"])
    assert {"total", "open", "byStatus", "bySeverity", "byDisposition"} <= set(data["ncr"])
    assert {"total", "open", "overdue", "byStatus"} <= set(data["capa"])
    assert {"total", "findings", "nonconformities", "byStatus"} <= set(data["audit"])
    assert {"total", "approved", "due", "byStatus"} <= set(data["doc"])
    assert isinstance(data["kpi"], list)


def test_resource_cost_view(client, admin_headers):
    data = _get(client, admin_headers, "/views/resource-cost")
    assert data["asOf"]
    assert data["caliber"] and data["caliberEn"]
    assert {"byType", "bySource", "baseline", "actual", "total"} <= set(data["cost"])
    assert isinstance(data["byPeriod"], list)
    assert isinstance(data["topProjects"], list)
    assert {"orders", "cost", "overdue"} <= set(data["maint"])
    assert {"jobs", "hours"} <= set(data["turntable"])
    assert isinstance(data["energy"], list)
    # 成本永不与财务结算单合并：出参里没有任何结算口径
    assert "settlement" not in data and "settlements" not in data


def test_low_stock_scan(client, admin_headers):
    """FB202612160004：跌破安全库存进入每日扫描 + 当前风险计数（此前只有列表读时筛选）。"""
    from app.modules.asset.models import Item
    from app.modules.modelcenter import scan as scan_svc
    from app.modules.modelcenter.models import ScanLog

    code = f"LWS{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=code, name=f"低库存用例_{SUF}", safety_stock=10))
    try:
        with _session(commit=True) as db:
            result = scan_svc.run_scan(db, kinds=("low_stock",))
        by = result["byKind"]["low_stock"]
        assert by["found"] >= 1 and by["created"] >= 1, result
        # 幂等：同日重扫不重复留痕
        with _session(commit=True) as db:
            again = scan_svc.run_scan(db, kinds=("low_stock",))
        assert again["byKind"]["low_stock"]["created"] == 0
        # 当前风险计数含它（与采集器同口径）
        with _session() as db:
            live = scan_svc.live_counts(db)
        assert live["low_stock"] >= 1
    finally:
        with _session(commit=True) as db:
            db.execute(delete(ScanLog).where(ScanLog.kind == "low_stock", ScanLog.ref_no == code))
            db.execute(delete(Item).where(Item.code == code))


def test_resource_cost_separates_baseline_and_actual(client, admin_headers):
    """FB202612150009：按期间与 Top 项目**严禁**把预算（基线）与实际成本混加。

    旧版 byPeriod/topProjects 直接 sum(amount)，实测 376,000（基线）+ 301,300（实际）
    输出 677,300「合计」，管理层误判成本翻倍。现在两口径分列，且不再输出混合 amount。
    """
    pid = None
    try:
        with _session(commit=True) as db:
            project = Project(project_no=f"PJBI{SUF}", name=f"成本口径测试项目 {SUF}", status="executing")
            db.add(project)
            db.flush()
            pid = project.id
            db.add_all(
                [
                    ProjectCostLedger(
                        project_id=pid, project_no=project.project_no, cost_type="material",
                        amount=50000, period="2026-12", source_type="quote", source_no="BJ-BI-1",
                    ),
                    ProjectCostLedger(
                        project_id=pid, project_no=project.project_no, cost_type="labor",
                        amount=30000, period="2026-12", source_type="manual", source_no="手工-BI-1",
                    ),
                ]
            )
        data = _get(client, admin_headers, "/views/resource-cost")
        row = next((p for p in data["byPeriod"] if p["period"] == "2026-12"), None)
        assert row is not None, "种子成本行应出现在按期间统计里"
        assert row["baseline"] >= 50000.0 and row["actual"] >= 30000.0
        assert "amount" not in row, "混合口径的 amount 字段必须下线"

        top = next((p for p in data["topProjects"] if p["projectId"] == pid), None)
        assert top is not None
        assert top["baseline"] >= 50000.0 and top["actual"] >= 30000.0
        assert top["variance"] == round(top["actual"] - top["baseline"], 2)
        assert "amount" not in top

        # /bi/cost 的 byPeriod 同一口径（同一函数 _cost_by_period）
        cost = _get(client, admin_headers, "/bi/cost")
        crow = next((p for p in cost["byPeriod"] if p["period"] == "2026-12"), None)
        assert crow is not None and "amount" not in crow and crow["baseline"] >= 50000.0
    finally:
        if pid:
            # 显式顺序删除：Project ↔ ProjectCostLedger 无 ORM relationship，
            # 批量 delete 的 flush 顺序不定，会被 FK（prj_cost_ledger_ibfk_1）拒绝
            with _session(commit=True) as db:
                db.execute(delete(ProjectCostLedger).where(ProjectCostLedger.project_id == pid))
                db.flush()
                p = db.get(Project, pid)
                if p is not None:
                    db.delete(p)
                db.flush()


# ---------------- 数据质量 ----------------


def test_qc_summary(client, admin_headers):
    data = _get(client, admin_headers, "/qc/summary")
    assert {"total", "byKind", "bySeverity", "lastScanDate"} <= set(data["scanLog"])
    assert len(data["live"]) == 10  # 0.58.1 起 10 类（+数值越界 +低库存）
    assert data["liveTotal"] == sum(i["count"] for i in data["live"])
    for row in data["live"]:
        assert row["kindText"] and row["link"]
    assert len(data["orphans"]["checks"]) == len(qc_svc.ORPHAN_CHECKS)
    assert data["orphans"]["total"] == sum(c["count"] for c in data["orphans"]["checks"])
    assert {"total"} <= set(data["duplicates"])


def test_qc_orphans_is_read_only(client, admin_headers):
    before = _ledger_count()
    data = _get(client, admin_headers, "/qc/orphans")
    assert len(data["checks"]) == len(qc_svc.ORPHAN_CHECKS)
    assert len(qc_svc.ORPHAN_CHECKS) >= 21
    for c in data["checks"]:
        assert {"code", "label", "table", "column", "refTable", "refColumn", "count", "skipped", "error"} <= set(c)
    assert data["total"] == sum(c["count"] for c in data["checks"])
    assert isinstance(data["items"], list)

    # 只看某一条检查
    one = _get(client, admin_headers, "/qc/orphans", code="maint_equipment")
    assert {i["code"] for i in one["items"]} <= {"maint_equipment"}
    # 白名单外的 code 不报错（按「全部」处理）
    other = _get(client, admin_headers, "/qc/orphans", code="not_a_check")
    assert len(other["checks"]) == len(qc_svc.ORPHAN_CHECKS)

    # **只读诊断，不清洗**
    assert _ledger_count() == before


def test_qc_duplicates_is_read_only(client, admin_headers):
    before = _ledger_count()
    data = _get(client, admin_headers, "/qc/duplicates")
    assert len(qc_svc.DUPLICATE_CHECKS) == 2
    assert isinstance(data["groups"], list)
    for g in data["groups"]:
        assert {"code", "label", "table", "columns", "key", "count", "ids"} <= set(g)
        assert g["count"] > 1
        assert len(g["ids"]) == g["count"]

    one = _get(client, admin_headers, "/qc/duplicates", code="cost_ledger_source")
    assert {g["code"] for g in one["groups"]} <= {"cost_ledger_source"}

    assert _ledger_count() == before


def _ledger_count() -> int:
    with _session() as db:
        return int(db.scalar(select(func.count()).select_from(ProjectCostLedger)) or 0)


def test_scan_log_list_shape(client, admin_headers):
    data = _get(client, admin_headers, "/qc/scan-log", page=1, size=5)
    assert {"items", "total", "page", "size"} <= set(data)
    assert data["page"] == 1 and data["size"] == 5
    for row in data["items"]:
        assert {
            "id",
            "kind",
            "kindText",
            "refTable",
            "refNo",
            "dueDate",
            "severity",
            "title",
            "detail",
            "scanDate",
            "createTime",
        } <= set(row)


# ---------------- 鉴权 ----------------


def test_endpoints_require_login(client):
    for path in ("/bi/summary", "/bi/cost", "/views/quality", "/qc/summary", "/qc/scan-log"):
        resp = client.get(f"{BASE}{path}")
        assert resp.status_code in (401, 403), f"GET {path} → {resp.status_code}"
    resp = client.post(f"{BASE}/qc/scan", json={})
    assert resp.status_code in (401, 403)
