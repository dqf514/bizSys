"""报价 SoD「编制人不得自批」+ 审批通过后的成本基线（模型中心 0.35.0）。

口径（**R10 已定案**）：`registry.apply_result` 裸调用 `on_approved` 钩子、不吞异常，
审批 router 也不 commit —— 所以钩子里 `raise BizException(99105)` 就是 **fail-closed**：
编制人自批时状态仍停在 `approving`、待办仍 pending，可以换人重新审批。
本文件同时覆盖钩子层（单测）与审批引擎链路（HTTP + `approve_instance`）。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project import flow_handlers as handlers
from app.modules.project import service as svc
from app.modules.project.models import Project, ProjectCostLedger, ProjectQuote
from tests.conftest import approve_instance

UUID = uuid.uuid4().hex[:8]


def _mk_quote(db, *, creator_id: int, hours: bool = True) -> ProjectQuote:
    project = Project(project_no=f"PJ{UUID}{uuid.uuid4().hex[:4]}", name=f"SoD 项目_{UUID}", status="draft")
    db.add(project)
    db.flush()
    quote = ProjectQuote(
        project_id=project.id,
        project_no=project.project_no,
        project_name=project.name,
        version_no=f"V{uuid.uuid4().hex[:4]}",
        status="approving",
        create_by=creator_id,
        create_by_name=f"U{creator_id}",
    )
    if hours:
        quote.labor_hours = 10
        quote.fixture_hours = 2
        quote.part_hours = 3
        quote.rate_labor = 100
        quote.cnc_hours = 5
        quote.rate_cnc = 200
        quote.material_cost = 1000
        quote.outsourced_cost = 500
        quote.other_cost = 100
    quote.total_amount = svc.quote_total_of(quote)
    db.add(quote)
    db.flush()
    return quote


# ---------------- 钩子层 ----------------


def test_hook_blocks_creator_self_approval(db):
    creator_id = 9_200_001
    quote = _mk_quote(db, creator_id=creator_id)

    with pytest.raises(BizException) as ex:
        handlers.on_quote_approved(db, quote, SimpleNamespace(operator_id=creator_id))
    assert ex.value.code == R.PROJECT_QUOTE_SOD
    # fail-closed：审批人字段一个都不能落
    assert quote.approved_by is None
    assert quote.approved_at is None
    assert db.scalars(select(ProjectCostLedger).where(ProjectCostLedger.project_id == quote.project_id)).all() == []


def test_hook_writes_approver_and_baseline_idempotently(db):
    quote = _mk_quote(db, creator_id=9_200_002)

    handlers.on_quote_approved(db, quote, SimpleNamespace(operator_id=9_200_003))
    assert quote.approved_by == 9_200_003
    assert quote.approved_at is not None

    rows = db.scalars(select(ProjectCostLedger).where(ProjectCostLedger.project_id == quote.project_id)).all()
    by_type = {r.cost_type: float(r.amount) for r in rows}
    assert by_type == {"labor": 1500.0, "machine": 1000.0, "material": 1000.0, "outsourced": 500.0, "other": 100.0}
    assert {r.source_type for r in rows} == {"quote"}
    assert {r.source_no for r in rows} == {quote.version_no}

    # 幂等：同一版本号重复触发（审批回滚后重跑 / 事件重放）不写第二遍
    handlers.on_quote_approved(db, quote, SimpleNamespace(operator_id=9_200_004))
    again = db.scalars(select(ProjectCostLedger).where(ProjectCostLedger.project_id == quote.project_id)).all()
    assert len(again) == len(rows)


def test_hook_reject_writes_comment(db):
    quote = _mk_quote(db, creator_id=9_200_005)
    handlers.on_quote_rejected(db, quote, SimpleNamespace(comment="  费率取错  "))
    assert quote.reject_reason == "费率取错"


# ---------------- 审批引擎链路 ----------------


def _mk_project(client, headers) -> dict:
    r = client.post("/api/v1/project/projects", headers=headers, json={"name": f"SoD 链路项目_{UUID}"}).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_quote_http(client, headers, project_id: int) -> dict:
    body = {
        "projectId": project_id,
        "versionNo": f"V{uuid.uuid4().hex[:4]}",
        "laborHours": 10,
        "fixtureHours": 2,
        "partHours": 3,
        "rateLabor": 100,
        "cncHours": 5,
        "rateCnc": 200,
        "materialCost": 1000,
        "outsourcedCost": 500,
        "otherCost": 100,
    }
    r = client.post("/api/v1/project/quotes", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _pending_assignee(db, biz_type: str, biz_id: int) -> int:
    from app.modules.approval.models import ApprovalInstance, ApprovalTask

    for t in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
        inst = db.get(ApprovalInstance, t.instance_id)
        if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
            return int(t.assignee_id)
    raise AssertionError(f"no pending task for {biz_type}/{biz_id}")


def test_self_approval_rolls_back_whole_approval(client, admin_headers, db):
    """编制人恰好是**完成审批的那一位**时自批 → 99105，状态仍 approving、待办仍 pending；换人后可通过。

    钩子在**实例完成**时才跑（`ApprovalCompleted`），所以要让编制人等于最后一个节点的审批人。
    """
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"])
    r = client.post(f"/api/v1/project/quotes/{quote['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"

    # 先过第一个节点（此时实例未完成，钩子不跑）
    approve_instance("project_quote", quote["id"], times=1)
    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["data"]["status"] == "approving"

    assignee = _pending_assignee(db, "project_quote", quote["id"])
    row = db.get(ProjectQuote, quote["id"])
    row.create_by = assignee
    db.commit()

    with pytest.raises(BizException) as ex:
        approve_instance("project_quote", quote["id"], times=1)
    assert ex.value.code == R.PROJECT_QUOTE_SOD

    # 整笔审批回滚：单据仍在审批中，待办仍待办
    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["data"]["status"] == "approving"
    assert r["data"]["approvedBy"] is None
    assert _pending_assignee(db, "project_quote", quote["id"]) == assignee

    # 换一个编制人后重新审批 → 通过，成本基线落账
    db.expire_all()
    row = db.get(ProjectQuote, quote["id"])
    row.create_by = assignee + 10_000
    db.commit()

    approve_instance("project_quote", quote["id"], times=1)

    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approved"
    assert r["data"]["approvedBy"]

    r = client.get(f"/api/v1/project/costs/summary?projectId={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["baseline"] == 4100.0
    assert r["data"]["actual"] == 0.0
    assert r["data"]["byType"]["labor"] == 1500.0

    # 基线行由归集链路写入，不允许人工改删
    r = client.get(f"/api/v1/project/costs?projectId={project['id']}", headers=admin_headers).json()
    baseline = next(i for i in r["data"]["items"] if i["sourceType"] == "quote")
    assert baseline["editable"] is False
    r = client.delete(f"/api/v1/project/costs/{baseline['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_COST_INVALID, r
