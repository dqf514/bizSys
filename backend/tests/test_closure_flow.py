"""项目结项（模型中心 0.35.0）：门禁 → 提交审批 → 归档 → 项目 closed。

口径：

- 结项**不允许人工直通**：先过门禁（`project/gates.py`，未通过报 99119），再发起审批实例；
- 0.38.0 起门禁是**三道**：`wbs_done` / `review_closed` / **`shipment_signed`**（没有发运单 = 未通过）；
- 提交 / 批准 / 驳回三条边是 **engine-bound**，人工流转端点一律 67007；
- 一个项目同时只有一张生效结项单（唯一键 `(project_id, deleted)`，软删后可重建）；
- 归档时落**成本快照**（台账后续再变也不影响已归档的单据）并把项目推进到 `closed`
  （只有 `planning/executing/accepting` 会被推进，已取消 / 已结项的不动）。
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from app.core import response as R
from app.modules.project.models import ProjectTask
from tests.conftest import approve_instance

UUID = uuid.uuid4().hex[:8]


# ---------------- helpers ----------------


def _mk_project(client, headers, status: str = "executing") -> dict:
    r = client.post(
        "/api/v1/project/projects",
        headers=headers,
        json={
            "name": f"结项项目_{UUID}",
            "startDate": "2026-01-01",
            "endDate": "2026-03-31",
            "status": status,
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _apply_template(client, headers, pid: int) -> None:
    r = client.post(
        f"/api/v1/project/projects/{pid}/apply-template",
        headers=headers,
        json={"templateCode": "clay_full", "createTasks": False},
    ).json()
    assert r["code"] == 0, r


def _finish_all_wbs(client, headers, db, pid: int) -> None:
    db.expire_all()
    ids = list(db.scalars(select(ProjectTask.id).where(ProjectTask.project_id == pid, ProjectTask.deleted == 0)).all())
    assert ids, "WBS 行应已生成"
    for tid in ids:
        r = client.post(
            f"/api/v1/project/project-tasks/{tid}/progress",
            headers=headers,
            json={"progress": 100, "note": "完工"},
        ).json()
        assert r["code"] == 0, r


def _mk_closure(client, headers, pid: int, **extra) -> dict:
    body = {"projectId": pid, "archiveList": "数模 / 报告 / 照片", "finalRevision": "R3"}
    body.update(extra)
    r = client.post("/api/v1/project/closures", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _sign_shipment(client, headers, pid: int) -> dict:
    """建一张发运单并走完「发运 → 客户签收」。

    0.38.0 起结项门禁是三道，其中 `shipment_signed` 要的是**已签收**的发运单
    （没有发运单 = 未通过）。发运不接审批引擎，人工流转即可。
    """
    r = client.post(
        "/api/v1/project/shipments",
        headers=headers,
        json={"projectId": pid, "planDate": "2026-03-25", "carrier": "测试物流"},
    ).json()
    assert r["code"] == 0, r
    ship = r["data"]
    assert ship["status"] == "pending"

    r = client.post(
        f"/api/v1/project/shipments/{ship['id']}/transition",
        headers=headers,
        json={"action": "ship", "values": {"shipDate": "2026-03-26"}},
    ).json()
    assert r["code"] == 0 and r["data"]["status"] == "shipped", r

    r = client.post(
        f"/api/v1/project/shipments/{ship['id']}/transition",
        headers=headers,
        json={"action": "sign", "values": {"signDate": "2026-03-28", "signer": "客户签收人"}},
    ).json()
    assert r["code"] == 0 and r["data"]["status"] == "signed", r
    return r["data"]


def _reject_instance(biz_type: str, biz_id: int, comment: str) -> None:
    from app.core.db import SessionLocal
    from app.modules.approval import service as approval
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        for t in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
            inst = db.get(ApprovalInstance, t.instance_id)
            if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
                approval.reject(db, t.id, db.get(User, t.assignee_id), comment)
                db.commit()
                return
        raise AssertionError(f"no pending task for {biz_type}/{biz_id}")
    finally:
        db.close()


# ---------------- 门禁 ----------------


def test_gates_report_wbs_and_review_status(client, admin_headers):
    project = _mk_project(client, admin_headers)
    r = client.get(f"/api/v1/project/closures/gates?projectId={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["passed"] is False
    # 没有 WBS 行 = **未通过**，不是「空即通过」；发运门禁（0.38.0）同理：没有发运单 = 未通过
    assert set(r["data"]["blocked"]) == {"wbs_done", "shipment_signed"}
    by_code = {g["code"]: g for g in r["data"]["items"]}
    assert by_code["wbs_done"]["passed"] is False
    assert by_code["review_closed"]["passed"] is True  # 没有评审 = 闭环
    assert by_code["shipment_signed"]["passed"] is False

    _apply_template(client, admin_headers, project["id"])
    r = client.get(f"/api/v1/project/closures/gates?projectId={project['id']}", headers=admin_headers).json()
    by_code = {g["code"]: g for g in r["data"]["items"]}
    assert by_code["wbs_done"]["passed"] is False
    assert "12" in by_code["wbs_done"]["detail"]


def test_submit_blocked_by_gate(client, admin_headers):
    project = _mk_project(client, admin_headers)
    closure = _mk_closure(client, admin_headers, project["id"])
    assert closure["status"] == "docs_ready"
    assert closure["statusText"] == "资料齐套"

    r = client.post(f"/api/v1/project/closures/{closure['id']}/submit", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_CLOSURE_GATE_BLOCKED, r
    assert "WBS" in r["message"]

    # 门禁拦下的提交不产生审批实例
    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["data"]["status"] == "docs_ready"
    assert r["data"]["flowInstanceId"] is None


def test_review_open_blocks_closure_gate(client, admin_headers, db):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])
    _finish_all_wbs(client, admin_headers, db, project["id"])

    # 开一轮评审 → 评审门禁卡住
    r = client.post(
        "/api/v1/project/reviews",
        headers=admin_headers,
        json={"projectId": project["id"], "roundNo": 1, "title": "结项前评审"},
    ).json()
    assert r["code"] == 0, r
    review = r["data"]

    r = client.get(f"/api/v1/project/closures/gates?projectId={project['id']}", headers=admin_headers).json()
    assert set(r["data"]["blocked"]) == {"review_closed", "shipment_signed"}

    # 关闭评审轮次后只剩发运门禁
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition",
        headers=admin_headers,
        json={"action": "close", "values": {"conclusion": "pass"}},
    ).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/closures/gates?projectId={project['id']}", headers=admin_headers).json()
    assert r["data"]["passed"] is False
    assert r["data"]["blocked"] == ["shipment_signed"]

    # 发运单签收后三道门禁全过
    _sign_shipment(client, admin_headers, project["id"])
    r = client.get(f"/api/v1/project/closures/gates?projectId={project['id']}", headers=admin_headers).json()
    assert r["data"]["passed"] is True
    assert r["data"]["blocked"] == []


# ---------------- 唯一性与状态锁 ----------------


def test_only_one_active_closure_per_project_and_delete_frees_the_key(client, admin_headers):
    project = _mk_project(client, admin_headers)
    closure = _mk_closure(client, admin_headers, project["id"])

    r = client.post(
        "/api/v1/project/closures",
        headers=admin_headers,
        json={"projectId": project["id"], "finalRevision": "R4"},
    ).json()
    assert r["code"] == R.PROJECT_CLOSURE_INVALID_STATE, r

    # docs_ready 可改
    r = client.put(
        f"/api/v1/project/closures/{closure['id']}",
        headers=admin_headers,
        json={"projectId": project["id"], "finalRevision": "R5", "archiveList": "更新后的清单"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["finalRevision"] == "R5"

    # 软删让位唯一键（deleted 写自身 id）→ 可以重建
    r = client.delete(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_CLOSURE_NOT_FOUND, r

    again = _mk_closure(client, admin_headers, project["id"], finalRevision="R6")
    assert again["id"] != closure["id"]


def test_manual_transition_is_engine_bound(client, admin_headers):
    project = _mk_project(client, admin_headers)
    closure = _mk_closure(client, admin_headers, project["id"])

    r = client.get(f"/api/v1/project/closures/{closure['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["items"] == []  # 三条边都是 engine-bound，不渲染成按钮

    # docs_ready 只有 submit 这条边，而它由审批引擎驱动 → 67007
    r = client.post(
        f"/api/v1/project/closures/{closure['id']}/transition",
        headers=admin_headers,
        json={"action": "submit"},
    ).json()
    assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, r

    # 批准 / 驳回的源状态是 approving，当前状态压根没有这两条边 → 67001（边校验先于 engine-bound）
    for action in ("approve", "reject"):
        r = client.post(
            f"/api/v1/project/closures/{closure['id']}/transition",
            headers=admin_headers,
            json={"action": action},
        ).json()
        assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, (action, r)

    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["data"]["status"] == "docs_ready"


def test_closure_counts_endpoint(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _mk_closure(client, admin_headers, project["id"])

    # 静态路径 /counts 不能被 /{cid} 吃掉
    r = client.get("/api/v1/project/closures/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["all"] >= 1
    assert set(r["data"]) == {"all", "docs_ready", "approving", "archived"}


# ---------------- 全链路 ----------------


def test_closure_full_flow_archives_and_closes_project(client, admin_headers, db):
    project = _mk_project(client, admin_headers, status="executing")
    _apply_template(client, admin_headers, project["id"])
    _finish_all_wbs(client, admin_headers, db, project["id"])
    _sign_shipment(client, admin_headers, project["id"])

    # 归档前先有一笔人工成本 → 快照里能看到
    r = client.post(
        "/api/v1/project/costs",
        headers=admin_headers,
        json={"projectId": project["id"], "costType": "material", "amount": 1234.5, "period": "2026-03"},
    ).json()
    assert r["code"] == 0, r

    closure = _mk_closure(client, admin_headers, project["id"], closeDate="2026-04-01")

    r = client.post(f"/api/v1/project/closures/{closure['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"
    assert r["data"]["flowInstanceId"]
    assert {g["code"] for g in r["data"]["gates"]} == {"wbs_done", "review_closed", "shipment_signed"}

    # 审批中 = 证据，不允许改 / 删
    r = client.put(
        f"/api/v1/project/closures/{closure['id']}",
        headers=admin_headers,
        json={"projectId": project["id"], "finalRevision": "R9"},
    ).json()
    assert r["code"] == R.PROJECT_CLOSURE_INVALID_STATE, r
    r = client.delete(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_CLOSURE_INVALID_STATE, r

    # 审批中的批准 / 驳回边存在但由引擎驱动 → 人工流转一律 67007
    for action in ("approve", "reject"):
        r = client.post(
            f"/api/v1/project/closures/{closure['id']}/transition",
            headers=admin_headers,
            json={"action": action},
        ).json()
        assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, (action, r)
    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["data"]["status"] == "approving"

    approve_instance("mc_project_closure", closure["id"], times=2)

    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]
    assert data["status"] == "archived"
    assert data["statusText"] == "已归档"
    assert data["archivedAt"]
    assert data["archivedBy"]
    assert data["archivedByName"]
    assert data["closeDate"] == "2026-04-01"

    snapshot = json.loads(data["costSummary"])
    assert snapshot["actual"] == 1234.5
    assert snapshot["byType"]["material"] == 1234.5

    # 项目被推进到 closed
    r = client.get(f"/api/v1/project/projects/{project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "closed"


def test_closure_rejected_returns_to_docs_ready(client, admin_headers, db):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])
    _finish_all_wbs(client, admin_headers, db, project["id"])
    _sign_shipment(client, admin_headers, project["id"])
    closure = _mk_closure(client, admin_headers, project["id"])

    r = client.post(f"/api/v1/project/closures/{closure['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    _reject_instance("mc_project_closure", closure["id"], "归档清单缺终检报告")

    r = client.get(f"/api/v1/project/closures/{closure['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "docs_ready"
    assert r["data"]["rejectReason"] == "归档清单缺终检报告"
    assert r["data"]["archivedAt"] == ""

    # 驳回后可改可重新提交
    r = client.put(
        f"/api/v1/project/closures/{closure['id']}",
        headers=admin_headers,
        json={"projectId": project["id"], "archiveList": "补齐终检报告"},
    ).json()
    assert r["code"] == 0, r
    r = client.post(f"/api/v1/project/closures/{closure['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"
