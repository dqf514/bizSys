"""统一状态机 + 项目报价流转（模型中心 0.34.0）。

覆盖：

- `app/common/transitions.py` 的固定顺序：**边 → 权限 → need 必填 → guard → 写状态 → 发事件**；
- `need` 必填字段**同时接受列名与 camelCase**（`reject_reason` / `rejectReason`）；
- 报价「编制人不得自批」SoD 守卫（99105）与批准后的审批人留痕；
- 报价 HTTP 端点：合计**服务端算**（前端传 `totalAmount` 不生效）、同项目版本号唯一（99107）、
  状态锁（99106）、`/quotes/counts` 静态路径不被 `/{qid}` 吃掉、流转端点与 `transitions` 出参。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.common import transitions as T
from app.common.events import DocumentStatusChanged, subscribe, unsubscribe
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project import service as quote_svc
from app.modules.project.flows import QUOTE_FLOW, register_project_flows
from app.modules.project.models import Project, ProjectQuote

UUID = uuid.uuid4().hex[:8]


def _user(uid: int, perms: tuple[str, ...] = (), roles: tuple[str, ...] = ()) -> SimpleNamespace:
    """假用户（只需 `id` / `name` / `role_codes` / `perm_codes`，与 `core/deps` 的 duck typing 一致）。"""
    return SimpleNamespace(id=uid, name=f"U{uid}", role_codes=list(roles), perm_codes=list(perms))


def _mk_quote(db, *, version_no: str = "V1", creator_id: int = 9_100_001) -> ProjectQuote:
    project = Project(project_no=f"PJ{UUID}{uuid.uuid4().hex[:4]}", name=f"模型中心测试项目_{UUID}", status="draft")
    db.add(project)
    db.flush()
    quote = ProjectQuote(
        project_id=project.id,
        project_no=project.project_no,
        project_name=project.name,
        version_no=version_no,
        status="draft",
        create_by=creator_id,
    )
    db.add(quote)
    db.flush()
    return quote


# ---------------- 状态机声明 ----------------


def test_quote_flow_registered():
    register_project_flows()
    fl = T.flow_of("ProjectQuote")
    assert fl is not None and fl.code == "prj_quote"
    assert T.flow_of("prj_quote") is fl
    assert T.flow_states(fl) == ("draft", "approving", "approved", "rejected", "void")
    assert {e.action for e in fl.edges} == {"submit", "approve", "reject", "revise", "void"}
    # 每条边都要有权限点（否则等于谁都能走）
    assert all(e.perm for e in fl.edges)


def test_apply_transition_writes_status_version_and_publishes(db):
    register_project_flows()
    seen: list[tuple[str, str, str]] = []

    def _handler(ev):
        seen.append((ev.biz_type, ev.from_status, ev.to_status))

    subscribe(DocumentStatusChanged, _handler, critical=False, name="t_mc_transitions")
    try:
        quote = _mk_quote(db)
        edge = T.apply_transition(
            db, quote, "submit", _user(9_100_010, perms=("project:quote:submit",)), flow=QUOTE_FLOW
        )
        assert edge.dst == "approving"
        assert quote.status == "approving"
        assert quote.version == 1
        assert seen == [("prj_quote", "draft", "approving")]
    finally:
        unsubscribe(DocumentStatusChanged, _handler)


def test_unknown_action_and_wrong_state(db):
    register_project_flows()
    quote = _mk_quote(db)
    user = _user(9_100_020, perms=("project:quote:submit", "project:quote:approve"))

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "fly", user, flow=QUOTE_FLOW)
    assert ex.value.code == R.MC_TRANSITION_ACTION_UNKNOWN

    # draft 状态没有 approve 这条边
    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "approve", user, flow=QUOTE_FLOW)
    assert ex.value.code == R.MC_TRANSITION_NOT_ALLOWED


def test_permission_is_checked_before_need_and_guard(db):
    register_project_flows()
    quote = _mk_quote(db)
    T.apply_transition(db, quote, "submit", _user(9_100_030, perms=("project:quote:submit",)), flow=QUOTE_FLOW)

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "reject", _user(9_100_031), flow=QUOTE_FLOW)
    assert ex.value.code == R.AUTH_FORBIDDEN


def test_need_field_required_and_camel_alias_accepted(db):
    register_project_flows()
    quote = _mk_quote(db)
    user = _user(
        9_100_040,
        perms=("project:quote:submit", "project:quote:approve", "project:quote:edit"),
    )
    T.apply_transition(db, quote, "submit", user, flow=QUOTE_FLOW)

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "reject", user, flow=QUOTE_FLOW)
    assert ex.value.code == R.MC_TRANSITION_NEED_FIELDS

    # 前端按全站 JSON 契约发 camelCase；列名形式同样收
    T.apply_transition(db, quote, "reject", user, {"rejectReason": "工时口径不对"}, flow=QUOTE_FLOW)
    assert quote.status == "rejected"
    assert quote.reject_reason == "工时口径不对"

    T.apply_transition(db, quote, "revise", user, flow=QUOTE_FLOW)
    assert quote.status == "draft"


def test_guard_blocks_self_approval(db):
    register_project_flows()
    creator = _user(9_100_050, perms=("project:quote:submit", "project:quote:approve"))
    quote = _mk_quote(db, creator_id=creator.id)
    T.apply_transition(db, quote, "submit", creator, flow=QUOTE_FLOW)

    with pytest.raises(BizException) as ex:
        T.apply_transition(db, quote, "approve", creator, flow=QUOTE_FLOW)
    assert ex.value.code == R.PROJECT_QUOTE_SOD
    assert quote.status == "approving"

    other = _user(9_100_051, perms=("project:quote:approve",))
    edge = T.apply_transition(db, quote, "approve", other, flow=QUOTE_FLOW)
    quote_svc.after_quote_transition(db, quote, edge, other)
    assert quote.status == "approved"
    assert quote.approved_by == other.id
    assert quote.approved_at is not None


def test_transitions_out_reports_forbidden_and_missing_fields(db):
    register_project_flows()
    quote = _mk_quote(db)
    T.apply_transition(
        db, quote, "submit", _user(9_100_060, perms=("project:quote:submit",)), flow=QUOTE_FLOW
    )

    items = T.transitions_out(db, quote, _user(9_100_061, perms=("project:quote:approve",)), QUOTE_FLOW)
    by_action = {i["action"]: i for i in items}
    assert by_action["approve"]["allowed"] is True
    assert by_action["reject"]["allowed"] is False
    assert by_action["reject"]["reason"] == "need_fields"
    assert by_action["reject"]["missingFields"] == ["reject_reason"]

    nobody = T.transitions_out(db, quote, _user(9_100_062), QUOTE_FLOW)
    assert all(i["allowed"] is False and i["reason"] == "forbidden" for i in nobody)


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


def test_quote_edit_locked_after_submit(client, admin_headers):
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")
    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition",
        headers=admin_headers,
        json={"action": "submit"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"

    body = {
        "projectId": project["id"],
        "versionNo": quote["versionNo"],
        "laborHours": 999,
    }
    r = client.put(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers, json=body).json()
    assert r["code"] == R.PROJECT_QUOTE_INVALID_STATE, r

    # 审批中也不允许删除
    r = client.delete(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_QUOTE_INVALID_STATE, r


def test_quote_transitions_and_counts_endpoints(client, admin_headers):
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")

    r = client.get(f"/api/v1/project/quotes/{quote['id']}/transitions", headers=admin_headers).json()
    assert r["code"] == 0, r
    actions = {i["action"]: i for i in r["data"]["items"]}
    assert actions["submit"]["allowed"] is True
    assert actions["submit"]["to"] == "approving"

    # 静态路径 /counts 不能被 /{qid} 吃掉
    r = client.get("/api/v1/project/quotes/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["all"] >= 1
    assert set(r["data"]) == {"all", "draft", "approving", "approved", "rejected", "void"}

    # 驳回缺意见 → 67002；带 camelCase 意见 → 成功并写回
    client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "submit"}
    )
    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "reject"}
    ).json()
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r

    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition",
        headers=admin_headers,
        json={"action": "reject", "values": {"rejectReason": "费率取错"}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "rejected"
    assert r["data"]["rejectReason"] == "费率取错"

    # 已驳回可删（走回收站）
    r = client.delete(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"/api/v1/project/quotes/{quote['id']}", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_QUOTE_NOT_FOUND, r


def test_quote_self_approval_blocked_over_http(client, admin_headers):
    """编制人（admin 自己）提交后自批 → 99105。"""
    project = _mk_project(client, admin_headers)
    quote = _mk_quote_http(client, admin_headers, project["id"], version_no=f"V{uuid.uuid4().hex[:4]}")
    client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "submit"}
    )
    r = client.post(
        f"/api/v1/project/quotes/{quote['id']}/transition", headers=admin_headers, json={"action": "approve"}
    ).json()
    assert r["code"] == R.PROJECT_QUOTE_SOD, r
