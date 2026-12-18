"""评审 / 评审意见 / WBS 进度 / 成本台账的 HTTP 口径（模型中心 0.35.0）。

覆盖：

- 评审闭环三道闸：① 关闭意见**必须填关闭证据**；② **意见未全部关闭不得关闭轮次**（守卫）；
  ③ 已关闭的轮次 / 意见是证据，不允许改 / 删 / 重新打开；
- 评审轮次在同项目内按 `round_no` 唯一（软删写自身 id 让位，可重建）；
- 进度录入：日志轨迹 + 甘特行状态 + **项目进度按权重加权回算**（权重必须穿过排期落到 WBS 行）；
- 成本台账：只允许人工行改删（归集链路写入的行 99117），`/costs/summary` 静态路径不被 `/{cid}` 吃掉。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project import service as svc
from app.modules.project.models import ProjectTask

UUID = uuid.uuid4().hex[:8]


# ---------------- helpers ----------------


def _mk_project(client, headers) -> dict:
    r = client.post(
        "/api/v1/project/projects",
        headers=headers,
        json={"name": f"核心用例项目_{UUID}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def test_project_refs_must_be_selected(client, admin_headers):
    """0.61.0 第 3 组：项目**经理 / 部门必须从主数据选择** —— 只传名称文本被拒。"""
    # 只传 manager_name（无 managerId）→ 拒
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"手填经理_{UUID}", "manager_name": "随便写的经理"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 只传 dept_name → 拒
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"手填部门_{UUID}", "dept_name": "随便写的部门"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 传 ID（admin 账号）→ 通过，名称由主数据派生（客户端伪造名被覆盖）
    from app.core.db import SessionLocal
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
        admin_id, admin_name = admin.id, admin.name
    finally:
        db.close()
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"选账号经理_{UUID}", "managerId": admin_id, "managerName": "伪造经理名"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["managerName"] == admin_name, r["data"]

    # 更新：无经理的项目只传 managerName 文本 → 拒（必须选账号）
    r2 = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"无经理项目_{UUID}"},
    ).json()
    assert r2["code"] == 0, r2
    r3 = client.put(
        f"/api/v1/project/projects/{r2['data']['id']}",
        headers=admin_headers,
        json={"name": f"无经理项目_{UUID}", "managerName": "手填名字"},
    ).json()
    assert r3["code"] == R.GENERIC_PARAM, r3


def _mk_review(client, headers, pid: int, round_no: int = 1, **extra) -> dict:
    body = {"projectId": pid, "roundNo": round_no, "title": f"第 {round_no} 轮评审", "revision": "R1"}
    body.update(extra)
    r = client.post("/api/v1/project/reviews", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_item(client, headers, rid: int, **extra) -> dict:
    body = {"partLocation": "前保险杠", "viewName": "主视图", "description": "分缝不均"}
    body.update(extra)
    r = client.post(f"/api/v1/project/reviews/{rid}/items", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _close_item(client, headers, iid: int, evidence: str = "已修形并复测合格") -> dict:
    r = client.post(
        f"/api/v1/project/review-items/{iid}/close", headers=headers, json={"closeEvidence": evidence}
    ).json()
    assert r["code"] == 0, r
    return r["data"]


# ---------------- 评审轮次 ----------------


def test_review_round_is_unique_per_project(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"], round_no=1)
    assert review["status"] == "open"
    assert review["statusText"] == "进行中"
    assert review["projectNo"] == project["projectNo"]
    assert review["itemCount"] == 0 and review["openItemCount"] == 0

    r = client.post(
        "/api/v1/project/reviews",
        headers=admin_headers,
        json={"projectId": project["id"], "roundNo": 1, "title": "重复轮次"},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r

    # 另一轮次 / 另一个项目不撞
    _mk_review(client, admin_headers, project["id"], round_no=2)
    other = _mk_project(client, admin_headers)
    _mk_review(client, admin_headers, other["id"], round_no=1)

    # 软删让位（deleted 写自身 id）→ 同轮次可重建
    r = client.delete(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_NOT_FOUND, r
    again = _mk_review(client, admin_headers, project["id"], round_no=1)
    assert again["id"] != review["id"]


def test_review_counts_and_list_filters(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _mk_review(client, admin_headers, project["id"], round_no=1)

    # 静态路径 /counts 不能被 /{rid} 吃掉
    r = client.get("/api/v1/project/reviews/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "open", "closed"}
    assert r["data"]["all"] >= 1

    r = client.get(f"/api/v1/project/reviews?filters[project_id]={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] == 1
    assert r["data"]["items"][0]["roundNo"] == 1

    # 白名单外的列被忽略（不 500）
    r = client.get("/api/v1/project/reviews?filters[not_a_column]=1&sort=nope:desc", headers=admin_headers).json()
    assert r["code"] == 0, r


def test_review_detail_counts_items(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    item = _mk_item(client, admin_headers, review["id"])
    _mk_item(client, admin_headers, review["id"], description="第二条意见")
    _close_item(client, admin_headers, item["id"])

    r = client.get(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["itemCount"] == 2
    assert r["data"]["openItemCount"] == 1
    assert len(r["data"]["items"]) == 2


# ---------------- 评审意见闭环 ----------------


def test_item_close_requires_evidence(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    item = _mk_item(client, admin_headers, review["id"])

    # 关闭证据为空 → 422（结构化字段错误），意见保持 open
    resp = client.post(f"/api/v1/project/review-items/{item['id']}/close", headers=admin_headers, json={})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == R.GENERIC_PARAM
    assert body["data"]["errors"][0]["field"] == "closeEvidence"

    r = client.get(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["data"]["openItemCount"] == 1

    closed = _close_item(client, admin_headers, item["id"], "  已修形并复测合格  ")
    assert closed["status"] == "closed"
    assert closed["closeEvidence"] == "已修形并复测合格"  # 去空格
    assert closed["closedAt"] and closed["closedBy"] and closed["closedByName"]

    # 已关闭的意见是闭环证据：不能改 / 删 / 再关
    r = client.put(
        f"/api/v1/project/review-items/{item['id']}",
        headers=admin_headers,
        json={"description": "偷改"},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r
    r = client.delete(f"/api/v1/project/review-items/{item['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r
    r = client.post(
        f"/api/v1/project/review-items/{item['id']}/close",
        headers=admin_headers,
        json={"closeEvidence": "再关一次"},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r


def test_item_description_is_required(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/items",
        headers=admin_headers,
        json={"partLocation": "翼子板", "description": "   "},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r


def test_item_reopen_only_while_review_open(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    item = _mk_item(client, admin_headers, review["id"])
    _close_item(client, admin_headers, item["id"])

    r = client.post(f"/api/v1/project/review-items/{item['id']}/reopen", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "open"
    assert r["data"]["closedAt"] == ""
    assert r["data"]["closedBy"] is None

    # 未关闭的意见不能「重新打开」
    r = client.post(f"/api/v1/project/review-items/{item['id']}/reopen", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r

    # 轮次关闭后再想重开意见 → 拒绝
    _close_item(client, admin_headers, item["id"])
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition",
        headers=admin_headers,
        json={"action": "close", "values": {"conclusion": "pass"}},
    ).json()
    assert r["code"] == 0, r
    r = client.post(f"/api/v1/project/review-items/{item['id']}/reopen", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r


def test_review_close_is_guarded_by_open_items(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    item = _mk_item(client, admin_headers, review["id"])

    # 出参：结论还没填 → 缺必填（前端据此弹补齐表单；守卫排在必填之后）
    r = client.get(f"/api/v1/project/reviews/{review['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0, r
    close_edge = next(i for i in r["data"]["items"] if i["action"] == "close")
    assert close_edge["allowed"] is False
    assert close_edge["reason"] == "need_fields", close_edge

    # 补齐结论后仍被「意见未关闭」守卫拦住
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition",
        headers=admin_headers,
        json={"action": "close", "values": {"conclusion": "pass"}},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r
    assert "未关闭" in r["message"], r

    _close_item(client, admin_headers, item["id"])
    r = client.get(f"/api/v1/project/reviews/{review['id']}/transitions", headers=admin_headers).json()
    close_edge = next(i for i in r["data"]["items"] if i["action"] == "close")
    # 结论还没填 → 缺必填（前端据此弹补齐表单）
    assert close_edge["allowed"] is False
    assert close_edge["reason"] == "need_fields", close_edge

    # 不给结论 → 缺必填（67002）；给非法结论 → 守卫拦（99113）
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition", headers=admin_headers, json={"action": "close"}
    ).json()
    assert r["code"] == 67002, r
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition",
        headers=admin_headers,
        json={"action": "close", "values": {"conclusion": "pending"}},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r

    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/transition",
        headers=admin_headers,
        json={"action": "close", "values": {"conclusion": "pass"}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "closed"
    assert r["data"]["statusText"] == "已关闭"
    assert r["data"]["closedAt"] and r["data"]["closedBy"]
    # P1-8：关闭必须落结论
    assert r["data"]["conclusion"] == "pass"

    # 已关闭的轮次是证据
    r = client.put(
        f"/api/v1/project/reviews/{review['id']}",
        headers=admin_headers,
        json={"projectId": project["id"], "roundNo": 1, "title": "偷改"},
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r
    r = client.delete(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r
    r = client.post(
        f"/api/v1/project/reviews/{review['id']}/items", headers=admin_headers, json={"description": "事后补意见"}
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_INVALID_STATE, r


def test_delete_review_cascades_items_into_recycle(client, admin_headers):
    project = _mk_project(client, admin_headers)
    review = _mk_review(client, admin_headers, project["id"])
    item = _mk_item(client, admin_headers, review["id"])

    r = client.delete(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/reviews/{review['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_REVIEW_NOT_FOUND, r
    # 意见随父单一起软删
    r = client.put(
        f"/api/v1/project/review-items/{item['id']}", headers=admin_headers, json={"description": "改"}
    ).json()
    assert r["code"] == R.PROJECT_REVIEW_ITEM_NOT_FOUND, r


# ---------------- WBS 进度 ----------------


def _apply_template(client, headers, pid: int) -> None:
    r = client.post(
        f"/api/v1/project/projects/{pid}/apply-template",
        headers=headers,
        json={"templateCode": "clay_full", "createTasks": False},
    ).json()
    assert r["code"] == 0, r


def test_progress_updates_task_log_and_weighted_project_progress(client, admin_headers, db):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])

    db.expire_all()
    row = db.scalar(select(ProjectTask).where(ProjectTask.project_id == project["id"], ProjectTask.wbs_code == "0600"))
    assert row is not None
    assert float(row.weight) == 5.0  # 权重必须穿过排期落到 WBS 行

    r = client.post(
        f"/api/v1/project/project-tasks/{row.id}/progress",
        headers=admin_headers,
        json={"progress": 50, "note": "粗雕过半"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["log"]["progressBefore"] == 0
    assert r["data"]["log"]["progressAfter"] == 50
    assert r["data"]["log"]["operatorName"]
    assert r["data"]["task"]["status"] == "doing"
    # 项目进度 = Σ(权重 × 进度) / Σ权重 = 5 × 50 / 20
    assert r["data"]["projectProgress"] == 12

    r = client.post(
        f"/api/v1/project/project-tasks/{row.id}/progress",
        headers=admin_headers,
        json={"progress": 100, "actualDate": "2026-02-01"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["log"]["progressBefore"] == 50
    assert r["data"]["task"]["status"] == "done"
    assert r["data"]["task"]["actualDate"] == "2026-02-01"
    assert r["data"]["projectProgress"] == 25

    # 轨迹倒序
    r = client.get(f"/api/v1/project/project-tasks/{row.id}/progress-logs", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] == 2
    assert [i["progressAfter"] for i in r["data"]["items"]] == [100, 50]

    # 全部完工 → 项目 100%
    ids = list(db.scalars(select(ProjectTask.id).where(ProjectTask.project_id == project["id"])).all())
    for tid in ids:
        client.post(f"/api/v1/project/project-tasks/{tid}/progress", headers=admin_headers, json={"progress": 100})
    r = client.get(f"/api/v1/project/projects/{project['id']}", headers=admin_headers).json()
    assert r["data"]["progress"] == 100


def test_progress_out_of_range_is_rejected(client, admin_headers, db):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])
    db.expire_all()
    tid = db.scalar(select(ProjectTask.id).where(ProjectTask.project_id == project["id"]))

    for bad in (101, -1):
        resp = client.post(
            f"/api/v1/project/project-tasks/{tid}/progress", headers=admin_headers, json={"progress": bad}
        )
        assert resp.status_code == 422
        assert resp.json()["code"] == R.GENERIC_PARAM

    # 服务层自己也要挡住（绕过 schema 的调用方：联动 / 脚本）
    row = db.get(ProjectTask, tid)
    with pytest.raises(BizException) as ex:
        svc.record_progress(db, row, progress=150)
    assert ex.value.code == R.PROJECT_PROGRESS_INVALID
    with pytest.raises(BizException) as ex:
        svc.record_progress(db, row, progress="abc")
    assert ex.value.code == R.PROJECT_PROGRESS_INVALID
    db.rollback()


# ---------------- 成本台账 ----------------


def test_manual_cost_crud_and_summary(client, admin_headers):
    project = _mk_project(client, admin_headers)
    r = client.post(
        "/api/v1/project/costs",
        headers=admin_headers,
        json={
            "projectId": project["id"],
            "wbsCode": "0400",
            "costType": "material",
            "amount": 800.5,
            "period": "2026-02",
            "sourceNo": "手工单-01",
            "note": "骨架钢材",
        },
    ).json()
    assert r["code"] == 0, r
    cost = r["data"]
    assert cost["sourceType"] == "manual"
    assert cost["sourceTypeText"] == "人工录入"
    assert cost["costTypeText"] == "材料"
    assert cost["editable"] is True

    # 成本类型 / 金额不合法
    r = client.post(
        "/api/v1/project/costs",
        headers=admin_headers,
        json={"projectId": project["id"], "costType": "not_a_type", "amount": 1},
    ).json()
    assert r["code"] == R.PROJECT_COST_INVALID, r
    resp = client.post(
        "/api/v1/project/costs",
        headers=admin_headers,
        json={"projectId": project["id"], "costType": "labor", "amount": 0},
    )
    assert resp.status_code == 422

    # 改人工行
    r = client.put(
        f"/api/v1/project/costs/{cost['id']}",
        headers=admin_headers,
        json={"projectId": project["id"], "costType": "material", "amount": 900, "period": "2026-02"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["amount"] == 900.0

    # 汇总：人工行计入 actual，不进 baseline
    r = client.get(f"/api/v1/project/costs/summary?projectId={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["actual"] == 900.0
    assert r["data"]["baseline"] == 0.0
    assert r["data"]["total"] == 900.0
    assert r["data"]["byType"]["material"] == 900.0
    assert r["data"]["bySource"]["manual"] == 900.0
    assert r["data"]["projectNo"] == project["projectNo"]

    # 删人工行（进回收站）
    r = client.delete(f"/api/v1/project/costs/{cost['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/costs/{cost['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_COST_NOT_FOUND, r
    r = client.get(f"/api/v1/project/costs/summary?projectId={project['id']}", headers=admin_headers).json()
    assert r["data"]["total"] == 0.0


def test_cost_list_filters_and_export(client, admin_headers):
    project = _mk_project(client, admin_headers)
    for cost_type, amount in (("labor", 100), ("machine", 200)):
        r = client.post(
            "/api/v1/project/costs",
            headers=admin_headers,
            json={"projectId": project["id"], "costType": cost_type, "amount": amount},
        ).json()
        assert r["code"] == 0, r

    r = client.get(f"/api/v1/project/costs?filters[project_id]={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["total"] == 2

    r = client.get(
        f"/api/v1/project/costs?filters[project_id]={project['id']}&filters[cost_type]=labor",
        headers=admin_headers,
    ).json()
    assert r["data"]["total"] == 1
    assert r["data"]["items"][0]["costType"] == "labor"

    # 关键词检索（q）走 project_no / wbs_code / source_no / note
    r = client.get(f"/api/v1/project/costs?q={project['projectNo']}", headers=admin_headers).json()
    assert r["data"]["total"] == 2

    resp = client.post(
        f"/api/v1/project/costs/export?filters[project_id]={project['id']}", headers=admin_headers
    )
    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    assert "project-costs" in resp.headers["content-disposition"]
    assert resp.content[:2] == b"PK"  # xlsx 是 zip 容器


# ---------------- 工单成本行核价（FB202612160007） ----------------


def test_work_order_cost_price(client, admin_headers, db):
    """工单完工自动生成的 0 元成本行可核价；报价基线 / 人工行仍走各自通道。"""
    from app.modules.project.models import ProjectCostLedger

    project = _mk_project(client, admin_headers)
    wo = ProjectCostLedger(
        project_id=project["id"], project_no=project["projectNo"], wbs_code="0300",
        cost_type="labor", amount=0, period="2026-12", source_type="work_order",
        source_no="WO-26-0003", note="由工单完工自动生成（金额待核价）",
    )
    baseline = ProjectCostLedger(
        project_id=project["id"], project_no=project["projectNo"], wbs_code="0100",
        cost_type="material", amount=5000, period="2026-12", source_type="quote",
        source_no="BJ-26-0001", note="报价基线",
    )
    db.add_all([wo, baseline])
    db.commit()

    # 核价：覆盖金额 + 覆盖说明
    r = client.post(
        f"/api/v1/project/costs/{wo.id}/price", headers=admin_headers,
        json={"amount": 8600.5, "note": "工单实际工时核价"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["amount"] == 8600.5
    assert r["data"]["note"] == "工单实际工时核价"
    assert r["data"]["sourceType"] == "work_order"

    # 不带说明：清掉「待核价」标记
    wo2 = ProjectCostLedger(
        project_id=project["id"], project_no=project["projectNo"], cost_type="machine",
        amount=0, period="2026-12", source_type="work_order", source_no="WO-26-0004",
        note="由工单完工自动生成（金额待核价）",
    )
    db.add(wo2)
    db.commit()
    r = client.post(f"/api/v1/project/costs/{wo2.id}/price", headers=admin_headers, json={"amount": 100}).json()
    assert r["code"] == 0, r
    assert "待核价" not in r["data"]["note"]

    # 重复核价（纠错）允许，以最后一次为准
    r = client.post(f"/api/v1/project/costs/{wo2.id}/price", headers=admin_headers, json={"amount": 120}).json()
    assert r["code"] == 0, r
    assert r["data"]["amount"] == 120.0

    # 乐观锁：版本不符拒绝
    r = client.post(
        f"/api/v1/project/costs/{wo2.id}/price", headers=admin_headers, json={"amount": 130, "version": 999}
    ).json()
    assert r["code"] == R.GENERIC_OPTIMISTIC_LOCK, r

    # 报价基线行严禁核价（预算基线不可动）
    r = client.post(f"/api/v1/project/costs/{baseline.id}/price", headers=admin_headers, json={"amount": 1}).json()
    assert r["code"] == R.PROJECT_COST_INVALID, r

    # 人工行走常规 PUT，不接收核价端点
    m = client.post(
        "/api/v1/project/costs", headers=admin_headers,
        json={"projectId": project["id"], "costType": "other", "amount": 10},
    ).json()
    assert m["code"] == 0, m
    r = client.post(f"/api/v1/project/costs/{m['data']['id']}/price", headers=admin_headers, json={"amount": 99}).json()
    assert r["code"] == R.PROJECT_COST_INVALID, r

    # 负数金额被 schema 拦截
    resp = client.post(f"/api/v1/project/costs/{wo.id}/price", headers=admin_headers, json={"amount": -1})
    assert resp.status_code == 422

    # 汇总：核价后的工单行与人工行计入 actual，报价基线只进 baseline
    r = client.get(f"/api/v1/project/costs/summary?projectId={project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["baseline"] == 5000.0
    assert r["data"]["actual"] == 8600.5 + 120.0 + 10.0


def test_shipment_numeric_bounds_and_project_ref(client, admin_headers):
    """FB202612160008：发运负数拦截（此前 -1/-50/-2 全负数入库）；项目必须真实存在。"""
    project = _mk_project(client, admin_headers)
    # 负数数量/重量/件数拒绝（报错带边界文案）
    r = client.post(
        "/api/v1/project/shipments",
        headers=admin_headers,
        json={"projectId": project["id"], "qty": -1, "weight": -50, "packageCount": -2},
    ).json()
    assert r["code"] == R.GENERIC_PARAM and "不能小于" in r["message"], r
    # 项目不存在 → 引用校验拒绝（选择器口径：能选到的才写得进去）
    r = client.post(
        "/api/v1/project/shipments", headers=admin_headers, json={"projectId": 99999999, "qty": 1}
    ).json()
    assert r["code"] == R.PROJECT_SHIPMENT_NOT_FOUND, r
    # 合法创建：projectId 传字符串也接受（远程选择器回传的是编码字符串）
    r = client.post(
        "/api/v1/project/shipments",
        headers=admin_headers,
        json={"projectId": str(project["id"]), "qty": 2, "weight": 10.5, "packageCount": 1},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["projectNo"] == project["projectNo"]
    assert r["data"]["qty"] == 2.0
