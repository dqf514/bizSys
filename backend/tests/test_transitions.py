"""统一状态机 + 项目报价流转（模型中心 0.34.0 → 0.35.0）。

覆盖：

- `app/common/transitions.py` 的固定顺序：**边 → 权限 → need 必填 → guard → 写状态 → 发事件**；
- `need` 必填字段**同时接受列名与 camelCase**（`reject_reason` / `rejectReason`）；
- **engine-bound 边**（0.35.0）：提交 / 批准 / 驳回交给审批引擎驱动 —— 人工流转一律 67007、
  `transitions_out` 不输出它们（渲染成按钮只会让用户点了报错），但状态全集仍然完整；
- 报价 HTTP 端点：合计**服务端算**（前端传 `totalAmount` 不生效）、同项目版本号唯一（99107）、
  状态锁（99106）、`/quotes/counts` 静态路径不被 `/{qid}` 吃掉、`POST …/submit` 发起审批。

框架级用例用一条**本地 dummy 流程**（不依赖报价的 engine-bound 边），
报价的 SoD / 成本基线在 `tests/test_quote_sod.py`，结项在 `tests/test_closure_flow.py`。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.common import transitions as T
from app.common.events import DocumentStatusChanged, subscribe, unsubscribe
from app.common.transitions import Edge, Flow
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project import service as quote_svc
from app.modules.project.flows import QUOTE_FLOW, register_project_flows

UUID = uuid.uuid4().hex[:8]


def _user(uid: int, perms: tuple[str, ...] = (), roles: tuple[str, ...] = ()) -> SimpleNamespace:
    """假用户（只需 `id` / `name` / `role_codes` / `perm_codes`，与 `core/deps` 的 duck typing 一致）。"""
    return SimpleNamespace(id=uid, name=f"U{uid}", role_codes=list(roles), perm_codes=list(perms))


class _Doc:
    """框架级用例的假单据（不落库，只验证状态机本身的顺序与出参）。"""

    def __init__(self, status: str = "draft") -> None:
        self.id = 1
        self.status = status
        self.version = 0
        self.update_by = None
        self.reject_reason = ""


def _always_block(db, obj, user, values) -> str:
    return "前置条件不满足"


DUMMY_FLOW = Flow(
    code="t_dummy",
    model="_Doc",
    label="测试单",
    field="status",
    states=("draft", "approving", "approved", "rejected", "void"),
    edges=(
        Edge(src="draft", dst="approving", action="submit", label="提交", perm="p:submit"),
        Edge(src="approving", dst="approved", action="approve", label="批准", perm="p:approve"),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            perm="p:approve",
            need=("reject_reason",),
            need_labels={"reject_reason": "驳回意见"},
        ),
        Edge(src="rejected", dst="draft", action="revise", label="重新编制", perm="p:edit"),
        Edge(
            src="draft",
            dst="void",
            action="void",
            label="作废",
            perm="p:void",
            guard=_always_block,
            guard_code=R.MC_TRANSITION_GUARD_BLOCKED,
        ),
    ),
)

ALL_PERMS = ("p:submit", "p:approve", "p:edit", "p:void")


# ---------------- 状态机框架 ----------------


def test_quote_flow_registered():
    register_project_flows()
    fl = T.flow_of("ProjectQuote")
    assert fl is not None and fl.code == "prj_quote"
    assert T.flow_of("prj_quote") is fl
    assert T.flow_states(fl) == ("draft", "approving", "approved", "rejected", "void")
    assert {e.action for e in fl.edges} == {"submit", "approve", "reject", "revise", "void"}
    # 每条边都要有权限点（否则等于谁都能走）
    assert all(e.perm for e in fl.edges)
    # 提交 / 批准 / 驳回由审批引擎驱动；重新编制 / 作废仍是人工
    bound = {e.action for e in fl.edges if e.engine_bound}
    assert bound == {"submit", "approve", "reject"}


def test_apply_transition_writes_status_version_and_publishes(db):
    seen: list[tuple[str, str, str]] = []

    def _handler(ev):
        seen.append((ev.biz_type, ev.from_status, ev.to_status))

    subscribe(DocumentStatusChanged, _handler, critical=False, name="t_mc_transitions")
    try:
        doc = _Doc()
        edge = T.apply_transition(db, doc, "submit", _user(9_100_010, perms=ALL_PERMS), flow=DUMMY_FLOW)
        assert edge.dst == "approving"
        assert doc.status == "approving"
        assert doc.version == 1
        assert doc.update_by == 9_100_010
        assert seen == [("t_dummy", "draft", "approving")]
    finally:
        unsubscribe(DocumentStatusChanged, _handler)


def test_unknown_action_and_wrong_state(db):
    doc = _Doc()
    user = _user(9_100_020, perms=ALL_PERMS)

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, doc, "fly", user, flow=DUMMY_FLOW)
    assert ex.value.code == R.MC_TRANSITION_ACTION_UNKNOWN

    # draft 状态没有 approve 这条边
    with pytest.raises(BizException) as ex:
        T.apply_transition(db, doc, "approve", user, flow=DUMMY_FLOW)
    assert ex.value.code == R.MC_TRANSITION_NOT_ALLOWED


def test_permission_is_checked_before_need_and_guard(db):
    doc = _Doc("approving")
    with pytest.raises(BizException) as ex:
        T.apply_transition(db, doc, "reject", _user(9_100_031), flow=DUMMY_FLOW)
    assert ex.value.code == R.AUTH_FORBIDDEN


def test_need_field_required_and_camel_alias_accepted(db):
    doc = _Doc("approving")
    user = _user(9_100_040, perms=ALL_PERMS)

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, doc, "reject", user, flow=DUMMY_FLOW)
    assert ex.value.code == R.MC_TRANSITION_NEED_FIELDS

    # 前端按全站 JSON 契约发 camelCase；列名形式同样收
    T.apply_transition(db, doc, "reject", user, {"rejectReason": "工时口径不对"}, flow=DUMMY_FLOW)
    assert doc.status == "rejected"
    assert doc.reject_reason == "工时口径不对"

    T.apply_transition(db, doc, "revise", user, flow=DUMMY_FLOW)
    assert doc.status == "draft"


def test_guard_blocks_transition(db):
    doc = _Doc()
    user = _user(9_100_045, perms=ALL_PERMS)
    with pytest.raises(BizException) as ex:
        T.apply_transition(db, doc, "void", user, flow=DUMMY_FLOW)
    assert ex.value.code == R.MC_TRANSITION_GUARD_BLOCKED
    assert doc.status == "draft"


def test_transitions_out_reports_forbidden_missing_fields_and_guard(db):
    doc = _Doc("approving")

    items = T.transitions_out(db, doc, _user(9_100_061, perms=("p:approve",)), DUMMY_FLOW)
    by_action = {i["action"]: i for i in items}
    assert by_action["approve"]["allowed"] is True
    assert by_action["reject"]["allowed"] is False
    assert by_action["reject"]["reason"] == "need_fields"
    assert by_action["reject"]["missingFields"] == ["reject_reason"]
    assert by_action["reject"]["needLabels"] == {"reject_reason": "驳回意见"}

    nobody = T.transitions_out(db, doc, _user(9_100_062), DUMMY_FLOW)
    assert all(i["allowed"] is False and i["reason"] == "forbidden" for i in nobody)

    # 守卫拦截在出参里给的是守卫自己的说明（不是固定枚举）
    draft = _Doc()
    guarded = {i["action"]: i for i in T.transitions_out(db, draft, _user(9_100_063, perms=ALL_PERMS), DUMMY_FLOW)}
    assert guarded["void"]["allowed"] is False
    assert guarded["void"]["reason"] == "前置条件不满足"


# ---------------- engine-bound（0.35.0） ----------------


def test_engine_bound_edges_reject_manual_transition(db):
    register_project_flows()
    quote = SimpleNamespace(id=1, status="draft", version=0, update_by=None, version_no="V1")
    user = _user(9_100_070, perms=("project:quote:submit", "project:quote:approve"))

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "submit", user, flow=QUOTE_FLOW)
    assert ex.value.code == R.MC_TRANSITION_ENGINE_BOUND
    # fail-closed：状态不能被人工改掉
    assert quote.status == "draft"
    assert quote.version == 0


def test_engine_bound_edges_hidden_from_transitions_out(db):
    register_project_flows()
    user = _user(9_100_071, perms=("project:quote:submit", "project:quote:approve", "project:quote:edit"))

    draft = SimpleNamespace(id=1, status="draft", version=0, version_no="V1")
    assert T.transitions_out(db, draft, user, QUOTE_FLOW) == []

    # 状态全集仍然完整（前端状态页签按它排）
    assert T.flow_states(QUOTE_FLOW) == ("draft", "approving", "approved", "rejected", "void")

    rejected = SimpleNamespace(id=1, status="rejected", version=1, version_no="V1")
    actions = {i["action"] for i in T.transitions_out(db, rejected, user, QUOTE_FLOW)}
    assert actions == {"revise"}


def test_quote_total_is_server_side():
    total = quote_svc.quote_total(
        labor_hours=10,
        fixture_hours=2,
        part_hours=3,
        rate_labor=100,
        cnc_hours=5,
        rate_cnc=200,
        material_cost=1000,
        outsourced_cost=500,
        other_cost=100,
    )
    assert total == 4100.0


# ---------------- HTTP 端点 ----------------


def _mk_project(client, headers) -> dict:
    r = client.post("/api/v1/project/projects", headers=headers, json={"name": f"报价项目_{UUID}"}).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_quote_http(client, headers, project_id: int, version_no: str = "V1", **extra) -> dict:
    body = {
        "projectId": project_id,
        "versionNo": version_no,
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
    body.update(extra)
    r = client.post("/api/v1/project/quotes", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _reject_instance(biz_type: str, biz_id: int, comment: str) -> None:
    """在测试库里直接驳回某单据的待办（与 HTTP 等价，但不受「谁看得到待办」影响）。"""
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


def test_quote_create_ignores_client_total(client, admin_headers):
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], totalAmount=1)
    assert quote["totalAmount"] == 4100.0
    assert quote["status"] == "draft"
    assert quote["statusText"] == "草稿"
    assert quote["projectNo"] == project["projectNo"]


def test_quote_version_must_be_unique_per_project(client, admin_headers):
    project = _mk_project(client, admin_headers)
    version_no = f"V{uuid.uuid4().hex[:6]}"
    _mk_quote_http(client, admin_headers, project["id"], version_no=version_no)

    r = client.post(
        "/api/v1/project/quotes",
        headers=admin_headers,
        json={"projectId": project["id"], "versionNo": version_no},
    ).json()
    assert r["code"] == R.PROJECT_QUOTE_VERSION_DUPLICATE, r

    # 版本号不能为空（单据标识就是「项目 + 版本号」）
    r = client.post(
        "/api/v1/project/quotes",
        headers=admin_headers,
        json={"projectId": project["id"], "versionNo": "  "},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 换项目不撞号：唯一性是「同项目内」
    other = _mk_project(client, admin_headers)
    r = client.post(
        "/api/v1/project/quotes",
        headers=admin_headers,
        json={"projectId": other["id"], "versionNo": version_no},
    ).json()
    assert r["code"] == 0, r


def test_quote_submit_starts_approval_and_locks_edit(client, admin_headers):
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")

    # 人工流转不再接受 submit（提交由审批引擎驱动）
    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "submit"}
    ).json()
    assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, r

    r = client.post(f"/api/v1/project/quotes/{quote['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"
    assert r["data"]["flowInstanceId"]

    body = {"projectId": project["id"], "versionNo": quote["versionNo"], "laborHours": 999}
    r = client.put(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers, json=body).json()
    assert r["code"] == R.PROJECT_QUOTE_INVALID_STATE, r

    # 审批中也不允许删除
    r = client.delete(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_QUOTE_INVALID_STATE, r

    # 待办与按钮：engine-bound 边不出现在 transitions 出参里
    r = client.get(f"/api/v1/project/quotes/{quote['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["items"] == []


def test_quote_reject_through_approval_then_revise_and_delete(client, admin_headers):
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")
    client.post(f"/api/v1/project/quotes/{quote['id']}/submit", headers=admin_headers)

    _reject_instance("project_quote", quote["id"], "费率取错")

    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "rejected"
    assert r["data"]["rejectReason"] == "费率取错"

    # 驳回后的人工边仍然可用
    r = client.get(f"/api/v1/project/quotes/{quote['id']}/transitions", headers=admin_headers).json()
    assert {i["action"] for i in r["data"]["items"]} == {"revise"}

    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "revise"}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "draft"

    # 草稿可删（走回收站）
    r = client.delete(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_QUOTE_NOT_FOUND, r


def test_quote_counts_endpoint(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")

    # 静态路径 /counts 不能被 /{qid} 吃掉
    r = client.get("/api/v1/project/quotes/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["all"] >= 1
    assert set(r["data"]) == {"all", "draft", "approving", "approved", "rejected", "void"}
