"""门户「项目进度」范围（模型中心 0.38.0）。

覆盖：

- 客户只看得到**本单位自己的**项目 / 里程碑 / 发运（按项目归属过滤，不信发运单上的冗余列）；
- 出参是**白名单**：进度口径，不含报价 / 工时 / 成本 / 费率 / 内部评审 / 客户供应商主数据；
- 里程碑只回门禁行（`milestone != 0`），不暴露完整 WBS；已作废的发运单不下发；
- 未开通 `project` 范围 → 四个端点一律 `96009`；
- 门户 token 打内部端点 401/403、内部 token 打门户端点 401/403（双向隔离不因本组端点削弱）。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.project.models import ProjectTask

SUF = uuid.uuid4().hex[:8]
PORTAL = "/api/v1/portal"

#: 项目出参白名单（进度口径）—— 多一个键就是泄露
PROJECT_KEYS = {
    "id",
    "projectNo",
    "name",
    "status",
    "progress",
    "startDate",
    "endDate",
    "currentRevision",
}


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


def _register_and_review(client, admin_headers, *, scopes: str, customer_id: int) -> dict:
    """注册门户账号 + 内部审核（绑定往来单位），返回门户 token 头。"""
    username = f"mcscope_{uuid.uuid4().hex[:8]}"
    r = client.post(
        f"{PORTAL}/auth/register",
        json={
            "username": username,
            "password": "Portal@123456",
            "company_name": f"门户范围公司_{SUF}",
            "contact_name": "范围联系人",
            "phone": "13900000077",
            "company_type": "customer",
        },
    ).json()
    assert r["code"] == 0, r
    accs = client.get("/api/v1/crm/accounts", headers=admin_headers, params={"q": username}).json()
    acc = [i for i in accs["data"]["items"] if i["username"] == username]
    assert acc, accs
    rev = client.post(
        f"/api/v1/crm/accounts/{acc[0]['id']}/review",
        headers=admin_headers,
        json={
            "action": "approve",
            "comment": "门户项目进度",
            "customer_id": customer_id,
            "perm_scope": scopes,
            "staff_limit": 3,
        },
    ).json()
    assert rev["code"] == 0, rev
    login = client.post(f"{PORTAL}/auth/login", json={"username": username, "password": "Portal@123456"}).json()
    assert login["code"] == 0, login
    return {"Authorization": f"Bearer {login['data']['access_token']}"}


def _mk_project(client, headers, name: str, customer_id: int) -> dict:
    r = client.post(
        "/api/v1/project/projects",
        headers=headers,
        json={"name": name, "customerId": customer_id, "startDate": "2026-01-01", "endDate": "2026-12-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_shipment(client, headers, project_id: int, **extra) -> dict:
    body = {"projectId": project_id, "planDate": "2026-12-20", "carrier": "测试承运", "qty": 2}
    body.update(extra)
    r = client.post("/api/v1/project/shipments", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    """两个客户各一个项目；本单位项目带 1 条门禁行 + 1 条普通行 + 2 张发运单（其中 1 张作废）。"""
    cust_a = client.post(
        "/api/v1/crm/customers", headers=admin_headers, json={"name": f"门户甲方_{SUF}", "status": "enabled"}
    ).json()
    cust_b = client.post(
        "/api/v1/crm/customers", headers=admin_headers, json={"name": f"门户乙方_{SUF}", "status": "enabled"}
    ).json()
    assert cust_a["code"] == 0 and cust_b["code"] == 0, (cust_a, cust_b)
    a_id, b_id = cust_a["data"]["id"], cust_b["data"]["id"]

    proj_a = _mk_project(client, admin_headers, f"门户项目A_{SUF}", a_id)
    proj_b = _mk_project(client, admin_headers, f"门户项目B_{SUF}", b_id)

    with _session(commit=True) as db:
        db.add(
            ProjectTask(
                project_id=proj_a["id"],
                task_name="设计评审（门禁）",
                wbs_code="0300",
                phase="review",
                seq=1,
                milestone=1,
                gate=1,
                status="done",
                progress=100,
            )
        )
        db.add(
            ProjectTask(
                project_id=proj_a["id"],
                task_name="内部工序（不该外发）",
                wbs_code="0400",
                phase="machining",
                seq=2,
                milestone=0,
                status="doing",
                progress=40,
            )
        )
        db.flush()

    ship_a = _mk_shipment(client, admin_headers, proj_a["id"], trackingNo=f"TA{SUF}")
    ship_a_void = _mk_shipment(client, admin_headers, proj_a["id"], trackingNo=f"TV{SUF}")
    ship_b = _mk_shipment(client, admin_headers, proj_b["id"], trackingNo=f"TB{SUF}")

    r = client.post(
        f"/api/v1/project/shipments/{ship_a_void['id']}/transition",
        headers=admin_headers,
        json={"action": "void", "values": {}},
    ).json()
    assert r["code"] == 0 and r["data"]["status"] == "void", r

    return {
        "aId": a_id,
        "bId": b_id,
        "projA": proj_a,
        "projB": proj_b,
        "shipA": ship_a,
        "shipB": ship_b,
    }


@pytest.fixture(scope="module")
def portal_headers(client, admin_headers, ctx):
    return _register_and_review(client, admin_headers, scopes="project,entrust", customer_id=ctx["aId"])


# ---------------- 可见性 ----------------


def test_portal_sees_only_own_projects_without_money(client, portal_headers, ctx):
    r = client.get(f"{PORTAL}/mc/projects", headers=portal_headers).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    ids = {i["id"] for i in items}
    assert ctx["projA"]["id"] in ids
    assert ctx["projB"]["id"] not in ids

    # 出参白名单：只有进度口径，没有任何金额 / 工时 / 成本 / 费率
    for item in items:
        assert set(item) == PROJECT_KEYS, item
        lowered = " ".join(f"{k}={v}" for k, v in item.items()).lower()
        for word in ("amount", "cost", "quote", "rate", "hour", "budget"):
            assert word not in lowered, item

    detail = client.get(f"{PORTAL}/mc/projects/{ctx['projA']['id']}", headers=portal_headers).json()
    assert detail["code"] == 0, detail
    assert detail["data"]["projectNo"] == ctx["projA"]["projectNo"]
    assert set(detail["data"]) == PROJECT_KEYS


def test_portal_cannot_read_other_customers_project(client, portal_headers, ctx):
    for path in (
        f"/mc/projects/{ctx['projB']['id']}",
        f"/mc/projects/{ctx['projB']['id']}/milestones",
        f"/mc/shipments?projectId={ctx['projB']['id']}",
    ):
        r = client.get(f"{PORTAL}{path}", headers=portal_headers).json()
        assert r["code"] == R.PORTAL_PROJECT_SCOPE_DENIED, (path, r)

    # 不存在的项目不泄露任何信息
    r = client.get(f"{PORTAL}/mc/projects/99999999", headers=portal_headers).json()
    assert r["code"] != 0, r


def test_milestones_only_expose_gate_rows(client, portal_headers, ctx):
    r = client.get(f"{PORTAL}/mc/projects/{ctx['projA']['id']}/milestones", headers=portal_headers).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    assert [i["wbsCode"] for i in items] == ["0300"], items
    assert items[0]["name"] == "设计评审（门禁）"
    # 内部工序（0400）不在出参里 —— 不暴露完整 WBS
    assert all("内部工序" not in i["name"] for i in items)


def test_shipments_filtered_by_project_ownership(client, portal_headers, ctx):
    r = client.get(f"{PORTAL}/mc/shipments", headers=portal_headers).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    nos = {i["shipmentNo"] for i in items}
    assert ctx["shipA"]["shipmentNo"] in nos
    # 别的客户的项目、以及已作废的单据都不下发
    assert ctx["shipB"]["shipmentNo"] not in nos
    assert not any(i["status"] == "void" for i in items), r

    r = client.get(
        f"{PORTAL}/mc/shipments", headers=portal_headers, params={"projectId": ctx["projA"]["id"]}
    ).json()
    assert r["code"] == 0, r
    assert {i["projectId"] for i in r["data"]["items"]} == {ctx["projA"]["id"]}


def test_project_scope_is_required(client, admin_headers, ctx):
    headers = _register_and_review(client, admin_headers, scopes="entrust,staff", customer_id=ctx["aId"])
    for path in (
        "/mc/projects",
        f"/mc/projects/{ctx['projA']['id']}",
        f"/mc/projects/{ctx['projA']['id']}/milestones",
        "/mc/shipments",
    ):
        r = client.get(f"{PORTAL}{path}", headers=headers).json()
        assert r["code"] == R.PORTAL_PROJECT_SCOPE_DENIED, (path, r)


# ---------------- 双向隔离 ----------------


def test_token_isolation_is_not_weakened(client, admin_headers, portal_headers):
    """门户 token 打内部端点 401/403；内部 token 打门户端点 401/403。"""
    for path in ("/api/v1/ehs/destroy-records", "/api/v1/project/quotes", "/api/v1/auth/me"):
        resp = client.get(path, headers=portal_headers)
        assert resp.status_code in (401, 403), (path, resp.status_code, resp.text)

    for path in (f"{PORTAL}/mc/projects", f"{PORTAL}/mc/shipments"):
        resp = client.get(path, headers=admin_headers)
        assert resp.status_code in (401, 403), (path, resp.status_code, resp.text)
