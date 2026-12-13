"""数据与样件销毁单的审批闭环（模型中心 0.38.0）。

销毁是**不可逆**动作，所以口径最严：

- 提交 / 批准 / 驳回三条边是 **engine-bound**（人工流转端点一律 67007，`transitions` 不输出），
  提交走独立端点 `POST /ehs/destroy-records/{rid}/submit`；
- 绑定 `pass_through=False` —— 未配置启用的流程定义时提交直接报错，不允许人工直通；
- 批准**只是许可**：实际销毁走人工边「执行销毁」，守卫要求**库里已登记见证人**
  （请求里偷带 `witness` 不落库、放行不了）；
- 审批中锁定不可改 / 删，**已批准仍可编辑**（补见证人），已销毁锁定；
- 驳回意见回写 `rejectReason`，须先走「退回修改」回 draft 才能重新提交。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.approval import registry
from app.modules.asset.models import Item
from tests.conftest import approve_instance

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/ehs"
PATH = "/destroy-records"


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
    """一个真实项目 + 一个真实零件（销毁对象必须真实存在）。"""
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"销毁用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r

    part_no = f"DP{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=part_no, name=f"销毁用例零件_{SUF}"))
        db.flush()
    return {"projectNo": r["data"]["projectNo"], "partNo": part_no}


def _mk(client, headers, ctx, **extra) -> dict:
    body = {
        "objectType": "part",
        "objectRef": ctx["partNo"],
        "projectNo": ctx["projectNo"],
        "reason": "样件已过保密期，按客户要求销毁",
        "method": "shred",
        "qty": 1,
    }
    body.update(extra)
    r = client.post(f"{BASE}{PATH}", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _transition(client, headers, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{PATH}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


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


# ---------------- 绑定与字段 ----------------


def test_binding_is_registered_without_pass_through():
    binding = registry.get("mc_destroy_record")
    assert binding is not None
    assert binding.pass_through is False
    assert binding.definition_code == "mc_destroy_approve"
    assert binding.submit_from == ("draft",)
    assert binding.on_approved.endswith("on_destroy_approved")
    assert binding.on_rejected.endswith("on_destroy_rejected")


def test_destroy_numbering_refs_and_engine_bound_edges(client, admin_headers, ctx):
    row = _mk(client, admin_headers, ctx)
    assert row["destroyNo"].startswith("DS"), row["destroyNo"]
    assert row["status"] == "draft" and row["statusText"] == "草稿"
    assert row["witness"] == "" and row["flowInstanceId"] is None

    # 销毁对象必须真实存在（只校验存在性 —— 已作废的对象恰恰是该销毁的）
    r = client.post(
        f"{BASE}{PATH}",
        headers=admin_headers,
        json={"objectType": "part", "objectRef": f"NOPART{SUF}", "reason": "不存在"},
    ).json()
    assert r["code"] == R.EHS_REF_INVALID, r

    # 对象类型 / 销毁方式是枚举
    r = client.post(
        f"{BASE}{PATH}",
        headers=admin_headers,
        json={"objectType": "planet", "objectRef": ctx["partNo"], "reason": "枚举非法"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}{PATH}",
        headers=admin_headers,
        json={"objectType": "part", "objectRef": ctx["partNo"], "reason": "枚举非法", "method": "burn"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 必填缺失
    r = client.post(f"{BASE}{PATH}", headers=admin_headers, json={"objectType": "part"}).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 见证人是硬引用（人员必须存在）
    r = client.put(f"{BASE}{PATH}/{row['id']}", headers=admin_headers, json={"witness": f"ghost_{SUF}"}).json()
    assert r["code"] == R.EHS_REF_INVALID, r

    # 三条审批边 engine-bound：草稿态没有可渲染的人工按钮，人工提交一律 67007
    r = client.get(f"{BASE}{PATH}/{row['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["items"] == [], r
    r = _transition(client, admin_headers, row["id"], "submit")
    assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, r
    # 批准 / 驳回在草稿态根本没有这条边（先判「当前状态没有这条边」）
    for action in ("approve", "reject"):
        r = _transition(client, admin_headers, row["id"], action)
        assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, (action, r)

    # 编辑接口改不了状态
    r = client.put(f"{BASE}{PATH}/{row['id']}", headers=admin_headers, json={"status": "destroyed"}).json()
    assert r["code"] == R.GENERIC_PARAM, r


# ---------------- 提交 → 批准 → 执行 ----------------


def test_destroy_submit_approve_and_execute(client, admin_headers, ctx):
    row = _mk(client, admin_headers, ctx)
    rid = row["id"]

    r = client.post(f"{BASE}{PATH}/{rid}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving" and r["data"]["flowInstanceId"]

    # 审批中 = 证据：不允许改 / 删，也不允许重复提交
    r = client.put(f"{BASE}{PATH}/{rid}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    r = client.delete(f"{BASE}{PATH}/{rid}", headers=admin_headers).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    r = client.post(f"{BASE}{PATH}/{rid}/submit", headers=admin_headers).json()
    assert r["code"] == R.APPROVAL_INVALID_STATE, r

    # 审批中的人工批准 / 驳回同样 67007（批准只能由审批引擎驱动）
    for action in ("approve", "reject"):
        r = _transition(client, admin_headers, rid, action)
        assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, (action, r)

    approve_instance("mc_destroy_record", rid, times=2)

    data = client.get(f"{BASE}{PATH}/{rid}", headers=admin_headers).json()["data"]
    assert data["status"] == "approved" and data["statusText"] == "已批准"

    # 批准只是许可 —— 已批准仍可编辑（补见证人），但不会自动销毁
    items = client.get(f"{BASE}{PATH}/{rid}/transitions", headers=admin_headers).json()["data"]["items"]
    assert [i["action"] for i in items] == ["execute"]

    # 必填缺失先报；见证人没落库则被守卫拦（请求里偷带 witness 不算数）
    r = _transition(client, admin_headers, rid, "execute")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(
        client, admin_headers, rid, "execute", {"executor": "admin", "destroy_date": "2026-12-14", "witness": "admin"}
    )
    assert r["code"] == R.EHS_GUARD_BLOCKED, r
    assert client.get(f"{BASE}{PATH}/{rid}", headers=admin_headers).json()["data"]["status"] == "approved"

    r = client.put(f"{BASE}{PATH}/{rid}", headers=admin_headers, json={"witness": "admin"}).json()
    assert r["code"] == 0 and r["data"]["witness"] == "admin", r

    r = _transition(client, admin_headers, rid, "execute", {"executor": "admin", "destroy_date": "2026-12-14"})
    assert r["code"] == 0 and r["data"]["status"] == "destroyed", r
    assert r["data"]["destroyDate"] == "2026-12-14"
    assert r["data"]["executor"] == "admin"

    # 已销毁 = 不可逆留痕：不能改、不能删、没有可走的边
    r = client.put(f"{BASE}{PATH}/{rid}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    r = client.delete(f"{BASE}{PATH}/{rid}", headers=admin_headers).json()
    assert r["code"] == R.EHS_INVALID_STATE, r
    items = client.get(f"{BASE}{PATH}/{rid}/transitions", headers=admin_headers).json()["data"]["items"]
    assert items == []


# ---------------- 驳回 → 退回修改 → 重新提交 ----------------


def test_destroy_reject_writes_reason_and_can_resubmit(client, admin_headers, ctx):
    row = _mk(client, admin_headers, ctx)
    rid = row["id"]

    r = client.post(f"{BASE}{PATH}/{rid}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    _reject_instance("mc_destroy_record", rid, "销毁原因不充分，补充客户书面要求")

    data = client.get(f"{BASE}{PATH}/{rid}", headers=admin_headers).json()["data"]
    assert data["status"] == "rejected" and data["statusText"] == "已驳回"
    assert data["rejectReason"] == "销毁原因不充分，补充客户书面要求"

    # 驳回态不能直接重新提交（提交口径只认 draft）
    r = client.post(f"{BASE}{PATH}/{rid}/submit", headers=admin_headers).json()
    assert r["code"] == R.APPROVAL_INVALID_STATE, r

    # 驳回后可改；改完走「退回修改」回 draft 再提交
    r = client.put(f"{BASE}{PATH}/{rid}", headers=admin_headers, json={"reason": "已补客户书面要求"}).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, rid, "revise")
    assert r["code"] == 0 and r["data"]["status"] == "draft", r
    r = client.post(f"{BASE}{PATH}/{rid}/submit", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["status"] == "approving", r
