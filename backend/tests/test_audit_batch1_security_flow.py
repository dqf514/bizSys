"""全面审查整改第二批回归：dataScope 真执行、OA 字段隐藏跨出口一致、流程开关与直通统一。"""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.exceptions import BizException
from app.core.security import create_access_token, hash_password
from app.modules.admin.models import Menu, Role, RoleMenu, UserRole
from app.modules.approval.models import ApprovalDefinition, ApprovalNode, ApprovalTask
from app.modules.auth.models import User
from app.modules.oa.models import OaForm


def _mk_role_user(db, suffix: str, data_scope: str, perm_code: str, dept_id: int | None = None):
    role = Role(code=f"ds_role_{suffix}", name=f"数据范围测试角色_{suffix}", data_scope=data_scope, status="enabled")
    db.add(role)
    db.flush()
    menu = db.scalar(select(Menu).where(Menu.permission == perm_code, Menu.deleted == 0).limit(1))
    assert menu is not None, f"菜单权限不存在: {perm_code}"
    db.add(RoleMenu(role_id=role.id, menu_id=menu.id))
    u = User(
        username=f"ds_user_{suffix}",
        password_hash=hash_password("Test@123456"),
        name=f"测试用户_{suffix}",
        status="enabled",
        dept_id=dept_id,
    )
    db.add(u)
    db.flush()
    db.add(UserRole(user_id=u.id, role_id=role.id))
    db.commit()
    return role, u


def _headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def test_data_scope_self_and_dept_enforced_on_list_and_detail(client, admin_headers, db):
    from app.modules.admin.models import Dept

    sfx = uuid4().hex[:8]
    dept_a = Dept(code=f"DSA_{sfx}", name=f"测试部门A_{sfx}", status="enabled")
    dept_b = Dept(code=f"DSB_{sfx}", name=f"测试部门B_{sfx}", status="enabled")
    db.add_all([dept_a, dept_b])
    db.commit()
    db.refresh(dept_a)
    db.refresh(dept_b)

    role, u1 = _mk_role_user(db, f"{sfx}a", "self", "crm:customer:list", dept_a.id)
    _, u1_peer = _mk_role_user(db, f"{sfx}p", "self", "crm:customer:list", dept_a.id)
    # 让同部门同事绑到同一个角色（角色切换 dept 后同事仍属本部门）
    peer_role = db.scalar(select(Role).where(Role.code == f"ds_role_{sfx}p"))
    db.query(UserRole).filter(UserRole.user_id == u1_peer.id, UserRole.role_id == peer_role.id).delete()
    db.add(UserRole(user_id=u1_peer.id, role_id=role.id))
    _, u2 = _mk_role_user(db, f"{sfx}b", "self", "crm:customer:list", dept_b.id)
    db.commit()

    from app.modules.crm.models import Customer

    qa = f"DSA-{sfx}"
    qb = f"DSB-{sfx}"
    qa_peer = f"DSP-{sfx}"
    ca = Customer(customer_no=f"KH-{sfx}1", name=qa, status="enabled", create_by=u1.id)
    cb = Customer(customer_no=f"KH-{sfx}2", name=qb, status="enabled", create_by=u2.id)
    cp = Customer(customer_no=f"KH-{sfx}3", name=qa_peer, status="enabled", create_by=u1_peer.id)
    db.add_all([ca, cb, cp])
    db.commit()
    db.refresh(ca)
    db.refresh(cb)

    # self 范围：只看到本人创建/负责
    r_self = client.get("/api/v1/crm/customers", params={"q": sfx, "size": 50}, headers=_headers(u1))
    assert r_self.status_code == 200, r_self.text
    names_self = {x["name"] for x in r_self.json()["data"]["items"]}
    assert names_self == {qa}, (names_self, role.data_scope, u1.role_codes)
    assert client.get(f"/api/v1/crm/customers/{cb.id}", headers=_headers(u1)).status_code == 403

    # 改角色为 dept 范围：看到本部门同事的客户，仍看不到 B 部门客户
    role.data_scope = "dept"
    db.commit()
    r_dept = client.get("/api/v1/crm/customers", params={"q": sfx, "size": 50}, headers=_headers(u1))
    names_dept = {x["name"] for x in r_dept.json()["data"]["items"]}
    assert names_dept == {qa, qa_peer}, names_dept
    assert client.get(f"/api/v1/crm/customers/{ca.id}", headers=_headers(u1)).status_code == 200
    assert client.get(f"/api/v1/crm/customers/{cb.id}", headers=_headers(u1)).status_code == 403




def _ensure_oa_switch_on(db):
    from sqlalchemy import text

    from app.modules.settings import service as settings_svc

    db.execute(
        text("UPDATE sys_config SET value = '1' WHERE `key` = 'flow.oa.enabled'")
    )
    db.commit()
    settings_svc.invalidate_switch("flow.oa.enabled")


def test_oa_hidden_field_masked_across_endpoints_even_after_action(client, admin_headers, manager_headers, db):
    _ensure_oa_switch_on(db)
    sfx = uuid4().hex[:8]
    mgr = db.scalar(select(User).where(User.username == "manager1", User.deleted == 0))
    assert mgr is not None

    d = ApprovalDefinition(
        code=f"mask_flow_{sfx}", name=f"掩码回归流程_{sfx}", biz_type="oa", enabled=1, flow_version=1,
        options=json.dumps({"approverEmptyAction": "block", "handlerEmptyAction": "block"}),
    )
    db.add(d)
    db.flush()
    db.add(
        ApprovalNode(
            definition_id=d.id, seq=1, node_name="测试审批节点", node_type="approval", sign_mode="or",
            approver_type="USER", approver_value=str(mgr.id),
            field_permissions=json.dumps({"secretField": "hidden", "secretTable.costCol": "hidden"}),
        )
    )
    schema = {
        "fields": [
            {"key": "secretField", "label": "机密字段", "type": "text"},
            {"key": "noteField", "label": "备注字段", "type": "text"},
            {
                "key": "secretTable", "label": "明细表", "type": "table",
                "columns": [
                    {"key": "itemCol", "label": "名称", "type": "text"},
                    {"key": "costCol", "label": "成本", "type": "money"},
                ],
            },
        ],
        "sections": [],
    }
    form = OaForm(
        key=f"mask_form_{sfx}", name=f"掩码回归表单_{sfx}", category="测试", icon="Document",
        status="published", form_version=1, flow_definition_id=d.id,
        schema_json=json.dumps(schema, ensure_ascii=False),
    )
    db.add(form)
    db.commit()
    db.refresh(form)

    create_r = client.post(
        "/api/v1/oa/instances",
        json={
            "formId": form.id,
            "data": {
                "secretField": "SECRET-TOP",
                "noteField": "公开备注",
                "secretTable": [{"itemCol": "A", "costCol": 987654}],
            },
        },
        headers=admin_headers,
    )
    assert create_r.status_code in (200, 201) and create_r.json()["code"] == 0, create_r.text
    oa_id = create_r.json()["data"]["id"]

    def assert_no_secret(payload: dict):
        text = json.dumps(payload, ensure_ascii=False)
        assert "SECRET-TOP" not in text
        assert "987654" not in text

    # 待办人视图：两个接口一致隐藏
    r1 = client.get(f"/api/v1/oa/instances/{oa_id}", headers=manager_headers).json()
    r2 = client.get(f"/api/v1/oa/instances/{oa_id}", headers=manager_headers).json()
    assert r1["code"] == 0 and r2["code"] == 0, (r1, r2)
    assert_no_secret(r1["data"])
    assert_no_secret(r2["data"])

    # 通用审批详情接口此前完全绕过掩码，现在必须同口径
    from app.modules.oa.models import OaInstance

    db.commit()  # 结束 REPEATABLE READ 旧快照，读取 HTTP 请求新提交的数据
    flow_id = db.scalar(select(OaInstance.flow_instance_id).where(OaInstance.id == oa_id))
    gen_r = client.get(f"/api/v1/approval/instances/{flow_id}", headers=manager_headers).json()
    assert gen_r["code"] == 0, gen_r
    assert_no_secret(gen_r["data"])

    # 发起人查看自己填报的数据接口正常返回（节点 hidden 针对节点处理人）
    admin_gen = client.get(f"/api/v1/approval/instances/{flow_id}", headers=admin_headers).json()
    assert admin_gen["code"] == 0, admin_gen

    # 审批人处理后（已非 pending 待办）再看：hidden 仍不泄露
    db.commit()
    todo = db.scalar(
        select(ApprovalTask).where(
            ApprovalTask.instance_id == flow_id, ApprovalTask.assignee_id == mgr.id,
            ApprovalTask.status == "pending", ApprovalTask.deleted == 0,
        )
    )
    assert todo is not None
    ap = client.post(
        f"/api/v1/approval/tasks/{todo.id}/approve", json={"comment": "同意"}, headers=manager_headers
    ).json()
    assert ap["code"] == 0, ap
    after_gen = client.get(f"/api/v1/approval/instances/{flow_id}", headers=manager_headers).json()
    assert after_gen["code"] == 0
    assert_no_secret(after_gen["data"])
    after_oa = client.get(f"/api/v1/oa/instances/{oa_id}", headers=manager_headers).json()
    assert after_oa["code"] == 0
    assert_no_secret(after_oa["data"])


def test_oa_unbound_form_passthrough_not_blocked_by_other_flows(client, admin_headers, db):
    """「不绑定（提交直通）」表单即使系统里存在大量其它 OA 审批流也必须能直通提交。"""
    _ensure_oa_switch_on(db)
    sfx = uuid4().hex[:8]
    form = OaForm(
        key=f"unbound_{sfx}", name=f"直通测试表_{sfx}", category="测试", icon="Document",
        status="published", form_version=1, flow_definition_id=None,
        schema_json=json.dumps(
            {"fields": [{"key": "memo", "label": "说明", "type": "text"}], "sections": []}, ensure_ascii=False
        ),
    )
    db.add(form)
    db.commit()
    db.refresh(form)
    r = client.post("/api/v1/oa/instances", json={"formId": form.id, "data": {"memo": "hi"}}, headers=admin_headers)
    assert r.status_code in (200, 201), r.text
    body = r.json()
    assert body["code"] == 0, body
    assert body["data"]["status"] == "approved"


def test_payment_and_receipt_missing_definition_blocked_only_when_flow_enabled(db, monkeypatch):
    from app.modules.approval import registry

    monkeypatch.setattr(registry, "flow_enabled", lambda _db, _bt: True)
    monkeypatch.setattr(registry, "resolve_definition", lambda _db, _b: None)

    for bt in ("payment", "asset_receipt"):
        d = registry.decide_submission(db, bt)
        assert d["mode"] == "blocked", d
        with pytest.raises(BizException):
            registry.require_manual(db, bt)

    for bt in ("task", "settlement"):
        assert registry.decide_submission(db, bt)["mode"] == "pass_through"

    # 开关关闭后统一为直通，不再抛 70006
    monkeypatch.setattr(registry, "flow_enabled", lambda _db, _bt: False)
    for bt in ("payment", "asset_receipt", "project", "task"):
        assert registry.decide_submission(db, bt)["mode"] == "pass_through"
        registry.require_manual(db, bt)
