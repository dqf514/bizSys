"""质量体系域的 HTTP 口径（模型中心 0.37.0）。

覆盖：

- 检验单：`QC` / `IQC` 取号、字段校验、**判定守卫只看已落库的处置**、判定触发 NCR（E09）
  且重放幂等、判定后锁定；
- 受控文件：`doc_no` 手填唯一、提交 / 批准 / 驳回三条边 **engine-bound**（人工流转 67007、
  `transitions` 不输出）、提交走独立端点、批准日期**只补空不覆盖**、驳回意见回写；
- NCR / CAPA / 内审 / KPI：必填守卫、验证通过前不可结案、被 CAPA 引用的 NCR 禁删、
  KPI 复合唯一键；
- `/counts` `/meta` 静态路径不被 `/{rid}` 吃掉。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged
from app.core import response as R
from app.core.db import SessionLocal
from app.modules.asset.models import Item
from app.modules.modelcenter import wiring
from app.modules.quality.models import Nonconformity
from tests.conftest import approve_instance

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/quality"
TODAY = date.today()


# ---------------- helpers ----------------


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
def ctx(client, admin_headers):
    """一个真实项目 + 一个真实料号（`project_no` / `part_no` 都是硬引用）。"""
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"质量用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    project = r["data"]

    part_no = f"QP{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=part_no, name=f"质量用例料号_{SUF}"))
        db.flush()

    return {"projectNo": project["projectNo"], "partNo": part_no}


def _transition(client, headers, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


def _mk_inspection(client, headers, ctx, **extra) -> dict:
    body = {
        "inspectionType": "final",
        "projectNo": ctx["projectNo"],
        "partNo": ctx["partNo"],
        "inspector": "admin",
        "qty": 12,
    }
    body.update(extra)
    r = client.post(f"{BASE}/inspections", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _ncrs_of(source_no: str) -> list[Nonconformity]:
    with _session() as db:
        return list(
            db.scalars(
                select(Nonconformity).where(
                    Nonconformity.source_type == "inspection",
                    Nonconformity.source_no == source_no,
                    Nonconformity.deleted == 0,
                )
            ).all()
        )


def _replay_judged(rid: int) -> None:
    with _session(commit=True) as db:
        wiring._on_inspection_judged(
            DocumentStatusChanged(biz_type="qms_inspection", biz_id=rid, to_status="judged", db=db)
        )


def _reject_instance(biz_type: str, biz_id: int, comment: str) -> None:
    from app.modules.approval import service as approval
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.auth.models import User

    with _session(commit=True) as db:
        for t in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
            inst = db.get(ApprovalInstance, t.instance_id)
            if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
                approval.reject(db, t.id, db.get(User, t.assignee_id), comment)
                return
    raise AssertionError(f"no pending task for {biz_type}/{biz_id}")


# ---------------- 检验单 ----------------


def test_inspection_numbering_and_validation(client, admin_headers, ctx):
    iqc = _mk_inspection(client, admin_headers, ctx, inspectionType="iqc", sourceType="outsourcing")
    assert iqc["inspectionNo"].startswith("IQC"), iqc
    final = _mk_inspection(client, admin_headers, ctx)
    assert final["inspectionNo"].startswith("QC"), final
    assert final["status"] == "pending" and final["statusText"] == "待检"

    # 必填缺失一次性汇总；未知字段直接拒；枚举取值非法
    r = client.post(f"{BASE}/inspections", headers=admin_headers, json={"partNo": ctx["partNo"]}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "nope": 1},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "unknown_type"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 硬引用：料号 / 报告必须存在
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "partNo": f"NOPE{SUF}"},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "reportId": 99999999},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    # 0.60.0：单号一律自动发放 —— 客户端传的 inspectionNo 被忽略，另发新号
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "inspectionNo": final["inspectionNo"]},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["inspectionNo"] != final["inspectionNo"], "客户端注入的编号不应生效"


def test_inspection_judge_guard_and_ncr_linkage(client, admin_headers, ctx):
    row = _mk_inspection(client, admin_headers, ctx, revision="A")
    r = _transition(client, admin_headers, "/inspections", row["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "inspecting", r

    # 判定必填「检验结论」
    r = _transition(client, admin_headers, "/inspections", row["id"], "judge")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r

    # 结论不合格但库里没有处置 → 守卫拦（请求里偷带 nc_handling 不算数：它不是这条边的 need）
    r = _transition(
        client, admin_headers, "/inspections", row["id"], "judge", {"result": "fail", "nc_handling": "scrap"}
    )
    assert r["code"] == R.QMS_GUARD_BLOCKED, r
    r = client.get(f"{BASE}/inspections/{row['id']}", headers=admin_headers).json()["data"]
    assert r["status"] == "inspecting" and r["ncHandling"] == ""

    # 先走编辑接口落库处置，再判定
    r = client.put(
        f"{BASE}/inspections/{row['id']}",
        headers=admin_headers,
        json={"ncHandling": "scrap", "result": "fail"},
    ).json()
    assert r["code"] == 0, r

    r = _transition(client, admin_headers, "/inspections", row["id"], "judge", {"result": "fail"})
    assert r["code"] == 0 and r["data"]["status"] == "judged", r

    # E09：按处置自动生成 NCR
    ncrs = _ncrs_of(row["inspectionNo"])
    assert len(ncrs) == 1, [n.ncr_no for n in ncrs]
    ncr = ncrs[0]
    assert ncr.ncr_no.startswith("NCR"), ncr.ncr_no
    assert ncr.severity == "major" and ncr.disposition == "scrap"
    assert row["inspectionNo"] in (ncr.description or "")
    assert ncr.status == "open"

    # 重放同一事件：不重复建单
    _replay_judged(row["id"])
    assert len(_ncrs_of(row["inspectionNo"])) == 1

    # 已判定 = 证据，不允许再改
    r = client.put(f"{BASE}/inspections/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.QMS_INVALID_STATE, r

    # 重新检验 → 再判定仍然幂等（处置没变，不会再开一张 NCR）
    r = _transition(client, admin_headers, "/inspections", row["id"], "reopen")
    assert r["code"] == 0 and r["data"]["status"] == "inspecting", r
    r = _transition(client, admin_headers, "/inspections", row["id"], "judge", {"result": "fail"})
    assert r["code"] == 0, r
    assert len(_ncrs_of(row["inspectionNo"])) == 1

    # 动作码不存在 / 当前状态没有这条边
    r = _transition(client, admin_headers, "/inspections", row["id"], "nope")
    assert r["code"] == R.MC_TRANSITION_ACTION_UNKNOWN, r
    r = _transition(client, admin_headers, "/inspections", row["id"], "start")
    assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, r


def test_inspection_pass_or_non_trigger_disposition_creates_no_ncr(client, admin_headers, ctx):
    for handling, result in (("", "pass"), ("rework", "fail")):
        row = _mk_inspection(client, admin_headers, ctx)
        r = _transition(client, admin_headers, "/inspections", row["id"], "start")
        assert r["code"] == 0, r
        if handling:
            r = client.put(
                f"{BASE}/inspections/{row['id']}",
                headers=admin_headers,
                json={"ncHandling": handling, "result": result},
            ).json()
            assert r["code"] == 0, r
        r = _transition(client, admin_headers, "/inspections", row["id"], "judge", {"result": result})
        assert r["code"] == 0 and r["data"]["status"] == "judged", r
        assert _ncrs_of(row["inspectionNo"]) == []


# ---------------- 受控文件 ----------------


def _mk_doc(client, headers, **extra) -> dict:
    body = {
        "docNo": f"QM-{SUF}-{uuid.uuid4().hex[:4].upper()}",
        "docName": "质量手册",
        "docType": "manual",
        "docVersion": "A/0",
        "secrecyLevel": "internal",
        "owner": "admin",
    }
    body.update(extra)
    r = client.post(f"{BASE}/controlled-docs", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def test_controlled_doc_is_engine_bound(client, admin_headers):
    doc = _mk_doc(client, admin_headers)
    assert doc["status"] == "draft" and doc["statusText"] == "草稿"
    assert doc["reviewCycleDays"] == 365  # 没传时的默认评审周期

    # 文件号手填且唯一
    r = client.post(
        f"{BASE}/controlled-docs",
        headers=admin_headers,
        json={"docNo": doc["docNo"], "docName": "重复文件号"},
    ).json()
    assert r["code"] == R.QMS_DUPLICATE, r

    # 必填缺失 / 路径穿越
    r = client.post(f"{BASE}/controlled-docs", headers=admin_headers, json={"docName": "缺文件号"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/controlled-docs",
        headers=admin_headers,
        json={"docNo": f"QM-{SUF}-PATH", "docName": "路径用例", "filePath": "../secret.pdf"},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    # 状态不在字段规格里 —— 编辑接口改不了状态（堵住 PUT 伪造审批状态）
    r = client.put(f"{BASE}/controlled-docs/{doc['id']}", headers=admin_headers, json={"status": "approved"}).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 三条审批边 engine-bound：不渲染成按钮、人工流转一律 67007
    r = client.get(f"{BASE}/controlled-docs/{doc['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["items"] == [], r
    r = _transition(client, admin_headers, "/controlled-docs", doc["id"], "submit")
    assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, r


def test_controlled_doc_submit_approve_and_void(client, admin_headers):
    doc = _mk_doc(client, admin_headers, docName="批准链路")
    assert doc["approveDate"] == ""

    r = client.post(f"{BASE}/controlled-docs/{doc['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving" and r["data"]["flowInstanceId"]

    # 审批中 = 证据，不允许改 / 删
    r = client.put(f"{BASE}/controlled-docs/{doc['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.QMS_INVALID_STATE, r
    r = client.delete(f"{BASE}/controlled-docs/{doc['id']}", headers=admin_headers).json()
    assert r["code"] == R.QMS_INVALID_STATE, r

    # 审批中的人工批准 / 驳回同样 67007
    for action in ("approve", "reject"):
        r = _transition(client, admin_headers, "/controlled-docs", doc["id"], action)
        assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, (action, r)

    approve_instance("mc_controlled_doc", doc["id"], times=2)

    data = client.get(f"{BASE}/controlled-docs/{doc['id']}", headers=admin_headers).json()["data"]
    assert data["status"] == "approved" and data["statusText"] == "已批准"
    # 批准日期只补空
    assert data["approveDate"] == TODAY.strftime("%Y-%m-%d")

    # 已批准只能走「作废」（人工边）
    items = client.get(f"{BASE}/controlled-docs/{doc['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    assert [i["action"] for i in items] == ["void"]
    r = _transition(client, admin_headers, "/controlled-docs", doc["id"], "void")
    assert r["code"] == 0 and r["data"]["status"] == "void", r


def test_controlled_doc_approve_date_not_overwritten_and_reject_writes_reason(client, admin_headers):
    preset = _mk_doc(client, admin_headers, docName="预填批准日期", approveDate="2026-01-15")
    r = client.post(f"{BASE}/controlled-docs/{preset['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    approve_instance("mc_controlled_doc", preset["id"], times=2)
    data = client.get(f"{BASE}/controlled-docs/{preset['id']}", headers=admin_headers).json()["data"]
    assert data["status"] == "approved"
    assert data["approveDate"] == "2026-01-15"  # 文控员填的权威值不被审批覆盖

    rejected = _mk_doc(client, admin_headers, docName="驳回链路")
    r = client.post(f"{BASE}/controlled-docs/{rejected['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    _reject_instance("mc_controlled_doc", rejected["id"], "发放范围写错了")

    data = client.get(f"{BASE}/controlled-docs/{rejected['id']}", headers=admin_headers).json()["data"]
    assert data["status"] == "rejected"
    assert data["rejectReason"] == "发放范围写错了"

    # 驳回后可改、可退回修改后再提交
    r = client.put(
        f"{BASE}/controlled-docs/{rejected['id']}",
        headers=admin_headers,
        json={"distribution": "质量部 / 生产部"},
    ).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/controlled-docs", rejected["id"], "revise")
    assert r["code"] == 0 and r["data"]["status"] == "draft", r
    r = client.post(f"{BASE}/controlled-docs/{rejected['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["status"] == "approving", r


# ---------------- NCR / CAPA ----------------


def test_ncr_flow_and_delete_guard(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "customer",
            "projectNo": ctx["projectNo"],
            "partNo": ctx["partNo"],
            "severity": "major",
            "description": "客户反馈前保险杠表面刀纹",
            "responsible": "admin",
        },
    ).json()
    assert r["code"] == 0, r
    ncr = r["data"]
    assert ncr["ncrNo"].startswith("NCR") and ncr["status"] == "open"

    # 问题描述必填
    r = client.post(f"{BASE}/nonconformities", headers=admin_headers, json={"severity": "minor"}).json()
    assert r["code"] == R.GENERIC_PARAM, r

    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "analyze")
    assert r["code"] == 0 and r["data"]["status"] == "analyzing", r

    # 整改必须给处置方式；验证必须给结论
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "rectify")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "rectify", {"disposition": "rework"})
    assert r["code"] == 0 and r["data"]["disposition"] == "rework", r

    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "verify")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "verify", {"verify_result": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "verified", r

    # 验证不通过可退回分析
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "back")
    assert r["code"] == 0 and r["data"]["status"] == "analyzing", r
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "rectify", {"disposition": "rework"})
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "verify", {"verifyResult": "pass"})
    assert r["code"] == 0, r

    r = _transition(client, admin_headers, "/nonconformities", ncr["id"], "close")
    assert r["code"] == 0 and r["data"]["status"] == "closed", r
    # 已关闭 = 证据：既不能改也不能删
    r = client.put(f"{BASE}/nonconformities/{ncr['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.QMS_INVALID_STATE, r
    r = client.delete(f"{BASE}/nonconformities/{ncr['id']}", headers=admin_headers).json()
    assert r["code"] == R.QMS_INVALID_STATE, r


def test_ncr_inspection_source_consistency(client, admin_headers, ctx):
    """FB202612150013：E09 只认 fail 判定；NCR 绑检验单的存在性/零件一致性/结论闸门。"""
    # ① E09：判定「合格」+ 预填处置 → 不建 NCR（报告人场景：QC 合格单也曾触发建单链路）
    row = _mk_inspection(client, admin_headers, ctx, revision="SRC")
    r = _transition(client, admin_headers, "/inspections", row["id"], "start")
    assert r["code"] == 0, r
    r = client.put(f"{BASE}/inspections/{row['id']}", headers=admin_headers, json={"ncHandling": "scrap"}).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/inspections", row["id"], "judge", {"result": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "judged", r
    assert _ncrs_of(row["inspectionNo"]) == []

    # ② 手工建 NCR 绑「合格」检验单 → 拒绝
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "inspection",
            "sourceNo": row["inspectionNo"],
            "projectNo": ctx["projectNo"],
            "partNo": ctx["partNo"],
            "severity": "major",
            "description": "绑合格判定单应被拒绝",
        },
    ).json()
    assert r["code"] == R.QMS_GUARD_BLOCKED, r

    # ③ 来源检验单不存在 → QMS_REF_INVALID（自由文本单号的时代结束了）
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "inspection",
            "sourceNo": f"QC-NOTEXIST-{SUF}",
            "projectNo": ctx["projectNo"],
            "severity": "minor",
            "description": "不存在的检验单",
        },
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    # ④⑤ 用一张「fail + rework」检验单（rework 不触发 E09，排除自动建单干扰）验零件一致性
    row2 = _mk_inspection(client, admin_headers, ctx, revision="SRC2")
    r = _transition(client, admin_headers, "/inspections", row2["id"], "start")
    assert r["code"] == 0, r
    r = client.put(f"{BASE}/inspections/{row2['id']}", headers=admin_headers, json={"ncHandling": "rework"}).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/inspections", row2["id"], "judge", {"result": "fail"})
    assert r["code"] == 0 and r["data"]["status"] == "judged", r
    assert _ncrs_of(row2["inspectionNo"]) == []  # rework 不在触发处置里

    other = f"QX{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=other, name=f"另料号_{SUF}"))
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "inspection",
            "sourceNo": row2["inspectionNo"],
            "projectNo": ctx["projectNo"],
            "partNo": other,
            "severity": "major",
            "description": "零件号不一致应被拒绝",
        },
    ).json()
    assert r["code"] == R.QMS_GUARD_BLOCKED, r

    # 零件一致 → 放行（fail 判定 + 合法来源）
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "inspection",
            "sourceNo": row2["inspectionNo"],
            "projectNo": ctx["projectNo"],
            "partNo": ctx["partNo"],
            "severity": "major",
            "description": "合法来源 NCR",
        },
    ).json()
    assert r["code"] == 0, r
    assert len(_ncrs_of(row2["inspectionNo"])) == 1


def test_ncr_referenced_by_capa_cannot_be_deleted(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/nonconformities",
        headers=admin_headers,
        json={
            "sourceType": "internal",
            "projectNo": ctx["projectNo"],
            "partNo": ctx["partNo"],
            "severity": "minor",
            "description": f"待清理的不合格单_{SUF}",
            "responsible": "admin",
        },
    ).json()
    assert r["code"] == 0, r
    ncr = r["data"]
    assert ncr["status"] == "open"

    r = client.post(
        f"{BASE}/capas",
        headers=admin_headers,
        json={"ncrNo": ncr["ncrNo"], "sourceType": "ncr", "d2Problem": "刀纹根因待查"},
    ).json()
    assert r["code"] == 0, r
    capa = r["data"]
    assert capa["capaNo"].startswith("CAPA") and capa["ncrNo"] == ncr["ncrNo"]

    # 被 CAPA 引用的 NCR 禁删（引用保护独立于状态锁定）
    r = client.delete(f"{BASE}/nonconformities/{ncr['id']}", headers=admin_headers).json()
    assert r["code"] == R.QMS_INVALID_STATE, r

    # CAPA 删掉后 NCR 才可删（进回收站）
    r = client.delete(f"{BASE}/capas/{capa['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.delete(f"{BASE}/nonconformities/{ncr['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"{BASE}/nonconformities/{ncr['id']}", headers=admin_headers).json()
    assert r["code"] == R.QMS_NOT_FOUND, r

    # 引用不存在的 NCR 被拒
    r = client.post(
        f"{BASE}/capas",
        headers=admin_headers,
        json={"ncrNo": f"NCR-NOPE-{SUF}", "sourceType": "ncr"},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r


def test_capa_cannot_close_before_verify_passed(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/capas",
        headers=admin_headers,
        json={
            "sourceType": "internal",
            "projectNo": ctx["projectNo"],
            "d1Team": "质量 / 工艺 / 生产",
            "d2Problem": "油泥模型表面凹陷",
            "d5Corrective": "增加刮削工序",
            "owner": "admin",
        },
    ).json()
    assert r["code"] == 0, r
    capa = r["data"]

    for action in ("analyze", "implement"):
        r = _transition(client, admin_headers, "/capas", capa["id"], action)
        assert r["code"] == 0, r

    r = _transition(client, admin_headers, "/capas", capa["id"], "verify", {"verifyResult": "fail"})
    assert r["code"] == 0 and r["data"]["status"] == "verified", r

    # 8D 的 D8 不是走过场：验证未通过不得结案
    r = _transition(client, admin_headers, "/capas", capa["id"], "close")
    assert r["code"] == R.QMS_GUARD_BLOCKED, r
    r = client.get(f"{BASE}/capas/{capa['id']}", headers=admin_headers).json()["data"]
    assert r["status"] == "verified"

    r = _transition(client, admin_headers, "/capas", capa["id"], "back")
    assert r["code"] == 0 and r["data"]["status"] == "implemented", r
    r = _transition(client, admin_headers, "/capas", capa["id"], "verify", {"verifyResult": "pass"})
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/capas", capa["id"], "close")
    assert r["code"] == 0 and r["data"]["status"] == "closed", r


# ---------------- 内审 / KPI ----------------


def test_internal_audit_flow(client, admin_headers):
    r = client.post(
        f"{BASE}/internal-audits",
        headers=admin_headers,
        json={"auditType": "system", "auditee": "模型中心", "auditor": "admin", "reportPath": "../x.pdf"},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    r = client.post(
        f"{BASE}/internal-audits",
        headers=admin_headers,
        json={
            "auditType": "system",
            "scope": "IATF 16949 条款 8.5",
            "auditee": "模型中心",
            "auditor": "admin",
            "auditDate": "2026-06-01",
        },
    ).json()
    assert r["code"] == 0, r
    audit = r["data"]
    assert audit["auditNo"].startswith("IA") and audit["status"] == "planned"
    assert audit["findingsCount"] == 0 and audit["ncCount"] == 0

    for action in ("start", "report", "verify", "close"):
        r = _transition(client, admin_headers, "/internal-audits", audit["id"], action)
        assert r["code"] == 0, (action, r)
    assert r["data"]["status"] == "closed"

    r = client.put(f"{BASE}/internal-audits/{audit['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.QMS_INVALID_STATE, r


def test_kpi_composite_unique_key(client, admin_headers):
    code = f"KPI-{SUF}"
    body = {"kpiCode": code, "kpiName": "一次交检合格率", "period": "2026-06", "target": 98, "unit": "%"}
    r = client.post(f"{BASE}/kpis", headers=admin_headers, json=body).json()
    assert r["code"] == 0, r
    kpi = r["data"]
    assert kpi["status"] == "draft"

    # (编码, 期间) 复合唯一
    r = client.post(f"{BASE}/kpis", headers=admin_headers, json=body).json()
    assert r["code"] == R.QMS_DUPLICATE, r
    other = dict(body, period="2026-07")
    r = client.post(f"{BASE}/kpis", headers=admin_headers, json=other).json()
    assert r["code"] == 0, r

    # 必填缺失
    r = client.post(f"{BASE}/kpis", headers=admin_headers, json={"kpiName": "缺编码"}).json()
    assert r["code"] == R.GENERIC_PARAM, r

    r = client.put(f"{BASE}/kpis/{kpi['id']}", headers=admin_headers, json={"actual": 97.5}).json()
    assert r["code"] == 0 and r["data"]["actual"] == 97.5, r
    r = _transition(client, admin_headers, "/kpis", kpi["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r
    r = client.put(f"{BASE}/kpis/{kpi['id']}", headers=admin_headers, json={"actual": 99}).json()
    assert r["code"] == R.QMS_INVALID_STATE, r


# ---------------- 静态路径与列表 ----------------


def test_static_paths_counts_meta_and_filters(client, admin_headers, ctx):
    row = _mk_inspection(client, admin_headers, ctx, sourceNo=f"静态路径_{SUF}")

    r = client.get(f"{BASE}/inspections/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "pending", "inspecting", "judged"}
    assert r["data"]["all"] >= 1

    r = client.get(f"{BASE}/inspections/meta", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["flow"] == "qms_inspection"
    assert {s["value"] for s in r["data"]["states"]} == {"pending", "inspecting", "judged"}
    assert "inspection_type" in r["data"]["options"]
    assert "nc_handling" in r["data"]["options"]

    r = client.get(f"{BASE}/controlled-docs/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "draft", "approving", "approved", "rejected", "void"}

    # 关键词检索 + 白名单外的列被忽略（不报错）
    r = client.get(
        f"{BASE}/inspections?q=静态路径_{SUF}&filters[project_no]={ctx['projectNo']}",
        headers=admin_headers,
    ).json()
    assert r["code"] == 0 and r["data"]["total"] == 1, r
    r = client.get(f"{BASE}/inspections?filters[not_a_column]=1&sort=nope:desc", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 未被引用的检验单可删（进回收站）
    free = _mk_inspection(client, admin_headers, ctx)
    r = client.delete(f"{BASE}/inspections/{free['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"{BASE}/inspections/{free['id']}", headers=admin_headers).json()
    assert r["code"] == R.QMS_NOT_FOUND, r

    # 导出按当前查询串走（文件下载不被信封包）
    resp = client.post(f"{BASE}/inspections/export?q=静态路径_{SUF}", headers=admin_headers)
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("content-disposition", "")
    assert row["id"] > 0


def test_due_soon_threshold_is_thirty_days(client, admin_headers):
    """`_due_hint` 的 30 天阈值（校准 / 许可共用）—— 边界值由本用例钉住。"""
    from app.modules.asset.maint_service import _due_hint

    assert _due_hint(None, soon="due_soon", overdue="overdue", ok="valid") == "valid"
    assert _due_hint(TODAY - timedelta(days=1), soon="due_soon", overdue="overdue", ok="valid") == "overdue"
    assert _due_hint(TODAY, soon="due_soon", overdue="overdue", ok="valid") == "due_soon"
    assert _due_hint(TODAY + timedelta(days=30), soon="due_soon", overdue="overdue", ok="valid") == "due_soon"
    assert _due_hint(TODAY + timedelta(days=31), soon="due_soon", overdue="overdue", ok="valid") == "valid"


# ---------------- 0.62.0 制造域任务关联（FB202612170001 P1-1） ----------------


def test_inspection_task_link(client, admin_headers, ctx):
    """检验单 task_id 软引用（refs "task_id" kind）：有效可引用 / 无效拦截 / 按任务过滤。"""
    from app.modules.task.models import Task

    with _session(commit=True) as db:
        active = Task(task_name=f"检验关联任务_{SUF}", status="in_progress")
        stopped = Task(task_name=f"检验停用任务_{SUF}", status="stopped")
        db.add_all([active, stopped])
        db.flush()
        active_id, stopped_id = active.id, stopped.id

    insp = _mk_inspection(client, admin_headers, ctx, taskId=str(active_id))
    assert insp["taskId"] == active_id, insp

    # 不存在的任务 id → 硬引用错误（QMS 域错误码）
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "partNo": ctx["partNo"], "taskId": "999999999"},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    # 已停止的任务不可被新单据引用
    r = client.post(
        f"{BASE}/inspections",
        headers=admin_headers,
        json={"inspectionType": "final", "partNo": ctx["partNo"], "taskId": str(stopped_id)},
    ).json()
    assert r["code"] == R.QMS_REF_INVALID, r

    # 按 task_id 过滤
    r = client.get(f"{BASE}/inspections?filters[task_id]={active_id}", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["total"] >= 1, r
    assert all(row["taskId"] == active_id for row in r["data"]["items"])

    # 更新：提交空值 = 解除关联
    r = client.put(f"{BASE}/inspections/{insp['id']}", headers=admin_headers, json={"taskId": ""}).json()
    assert r["code"] == 0 and r["data"]["taskId"] is None, r
