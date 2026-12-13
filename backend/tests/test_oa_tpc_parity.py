"""TPCworkflow 表单/流程能力对齐：附件、全控件、配置表与节点编辑。

2e83c27 起 OA「与我相关」并入流程中心：`GET /oa/related*` 已下线，
待办查询改走 `GET /approval/tasks?bizType=oa`。
"""

import uuid

import pytest

BASE = "/api/v1/oa"
FLOWS = "/api/v1/approval/definitions"
PNG = b"\x89PNG\r\n\x1a\n" + b"test-image"


@pytest.fixture(autouse=True)
def _restore_oa_flow_switch(client, admin_headers):
    """本文件的 _create_form 按 flow_id 切换 OA 总开关（未绑=关=直通），
    最后一次调用可能把开关留在停用态 —— 模块结束恢复启用，避免污染后续模块。"""
    yield
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"flows": [{"bizType": "oa", "enabled": True}]},
    ).json()
    assert r["code"] == 0, r


def _uniq(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _create_form(client, admin_headers, key, fields, flow_id=None):
    # 2657cce 起：未绑流程的表单 apply 会被 require_manual 拦（70005），须按绑定状态
    # 切换 OA 总开关（未绑=关=直通；绑=开=走 engine）。
    response0 = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"flows": [{"bizType": "oa", "enabled": flow_id is not None}]},
    ).json()
    assert response0["code"] == 0, response0
    response = client.post(
        f"{BASE}/admin/forms",
        headers=admin_headers,
        json={"key": key, "name": key, "category": "other", "fields": fields, "flowDefinitionId": flow_id},
    ).json()
    assert response["code"] == 0, response
    form_id = response["data"]["id"]
    published = client.post(f"{BASE}/admin/forms/{form_id}/publish", headers=admin_headers).json()
    assert published["code"] == 0, published
    return form_id


def _apply(client, headers, form_id, data):
    return client.post(f"{BASE}/instances", headers=headers, json={"formId": form_id, "data": data}).json()


def _user_id(client, admin_headers, username: str) -> int:
    rows = client.get("/api/v1/admin/users", headers=admin_headers, params={"q": username}).json()["data"]["items"]
    return next(row["id"] for row in rows if row["username"] == username)


def _dept_id(client, admin_headers, code: str) -> int:
    rows = client.get("/api/v1/admin/depts", headers=admin_headers).json()["data"]
    stack = list(rows if isinstance(rows, list) else rows.get("items", []))
    while stack:
        row = stack.pop()
        if row.get("code") == code:
            return row["id"]
        stack.extend(row.get("children") or [])
    raise AssertionError(f"department not found: {code}")


def _create_flow(client, admin_headers, code, nodes, options=None):
    response = client.post(
        FLOWS,
        headers=admin_headers,
        json={"code": code, "name": code, "bizType": "oa", "enabled": True, "nodes": nodes, "options": options or {}},
    ).json()
    assert response["code"] == 0, response
    return response["data"]["id"]


def test_attachment_upload_bind_download_and_serial(client, admin_headers, manager_headers, leader_headers):
    key = _uniq("ut_att_")
    fields = [
        {"key": "files", "label": "附件", "type": "file", "required": True},
        {"key": "serial", "label": "流水号", "type": "serial_no", "props": {"serial": {"pattern": "R-{YYYY}{SEQ:3}"}}},
    ]
    form_id = _create_form(client, admin_headers, key, fields)
    bad = client.post(
        f"{BASE}/attachments", headers=manager_headers, files={"file": ("fake.png", b"not-png", "image/png")}
    ).json()
    assert bad["code"] != 0
    uploaded = client.post(
        f"{BASE}/attachments", headers=manager_headers, files={"file": ("receipt.png", PNG, "image/png")}
    ).json()
    assert uploaded["code"] == 0, uploaded
    attachment = uploaded["data"]
    assert client.get(f"{BASE}/attachments/{attachment['id']}", headers=leader_headers).status_code == 403
    applied = _apply(client, manager_headers, form_id, {"files": [attachment]})
    assert applied["code"] == 0, applied
    detail = client.get(f"{BASE}/instances/{applied['data']['id']}", headers=manager_headers).json()["data"]
    assert detail["formData"]["serial"].startswith("R-")
    assert detail["formData"]["files"][0]["instanceId"] == applied["data"]["id"]
    downloaded = client.get(f"{BASE}/attachments/{attachment['id']}", headers=manager_headers)
    assert downloaded.status_code == 200 and downloaded.content == PNG
    assert _apply(client, admin_headers, form_id, {"files": [attachment]})["code"] != 0


def test_all_tpc_field_types_publish_and_apply(client, admin_headers):
    record_set = client.post(
        f"{BASE}/record-sets",
        headers=admin_headers,
        json={
            "key": _uniq("ut_set_"),
            "name": "报销配置",
            "columns": [{"key": "name", "label": "名称"}],
            "dataScope": "mixed",
            "status": "enabled",
        },
    ).json()
    assert record_set["code"] == 0, record_set
    set_key = record_set["data"]["key"]
    fields = [
        {"key": "text", "label": "文本", "type": "text"},
        {"key": "textarea", "label": "多行", "type": "textarea"},
        {"key": "num", "label": "数字", "type": "number"},
        {"key": "money", "label": "金额", "type": "money"},
        {"key": "date", "label": "日期", "type": "date"},
        {"key": "daterange", "label": "区间", "type": "daterange"},
        {"key": "select", "label": "下拉", "type": "select", "options": ["A"]},
        {"key": "radio", "label": "单选", "type": "radio", "options": ["A"]},
        {"key": "checkbox", "label": "多选", "type": "checkbox", "options": ["A"]},
        {"key": "file", "label": "附件", "type": "file"},
        {"key": "user", "label": "人员", "type": "user"},
        {"key": "resource", "label": "资源", "type": "resource", "resource": "customer"},
        {"key": "", "label": "分割", "type": "divider"},
        {"key": "", "label": "说明", "type": "text_block"},
        {
            "key": "table",
            "label": "明细",
            "type": "table",
            "columns": [{"key": "name", "label": "名称", "type": "text"}],
        },
        {"key": "formula", "label": "公式", "type": "formula", "formula": "ROUND(num/3,2)"},
        {"key": "phone", "label": "手机", "type": "phone"},
        {"key": "location", "label": "地点", "type": "location"},
        {"key": "attendance", "label": "假勤", "type": "attendance", "refType": "vacation"},
        {"key": "hr_ref", "label": "人事", "type": "hr_ref", "refType": "onboard"},
        {"key": "email", "label": "邮箱", "type": "email"},
        {"key": "plain", "label": "单金额", "type": "plain_amount"},
        {"key": "", "label": "小标题", "type": "section_title"},
        {"key": "datetime", "label": "日期时间", "type": "datetime"},
        {"key": "time", "label": "时间", "type": "time"},
        {"key": "", "label": "日历", "type": "leave_calendar"},
        {"key": "serial", "label": "流水", "type": "serial_no", "props": {"serial": {"pattern": "T-{SEQ:2}"}}},
        {"key": "multi", "label": "多选下拉", "type": "multi_select", "options": ["A"]},
        {"key": "switch", "label": "开关", "type": "switch"},
        {"key": "dept", "label": "部门", "type": "dept_picker"},
        {"key": "contact", "label": "联系人", "type": "contact"},
        {"key": "record", "label": "配置", "type": "record_set", "props": {"recordSetCode": set_key}},
        {"key": "image", "label": "图片", "type": "image"},
        {"key": "receipt", "label": "票据", "type": "smart_receipt"},
        {"key": "related", "label": "关联单", "type": "related_form"},
    ]
    form_id = _create_form(client, admin_headers, _uniq("ut_all_"), fields)
    applied = _apply(client, admin_headers, form_id, {"num": 10})
    assert applied["code"] == 0, applied
    detail = client.get(f"{BASE}/instances/{applied['data']['id']}", headers=admin_headers).json()["data"]
    assert detail["formData"]["serial"] == "T-01"
    assert detail["formData"]["formula"] == 3.33
    assert len(detail["schema"]["fields"]) == 35


def test_record_set_company_and_personal_isolation(client, admin_headers, manager_headers, leader_headers):
    key = _uniq("ut_scope_")
    created = client.post(
        f"{BASE}/record-sets",
        headers=admin_headers,
        json={
            "key": key,
            "name": key,
            "columns": [{"key": "name", "label": "名称"}],
            "dataScope": "mixed",
            "status": "enabled",
        },
    ).json()
    assert created["code"] == 0
    company = client.post(
        f"{BASE}/record-sets/{key}/company-records", headers=admin_headers, json={"data": {"name": "公司记录"}}
    ).json()
    assert company["code"] == 0
    personal = client.post(
        f"{BASE}/record-sets/{key}/records", headers=manager_headers, json={"data": {"name": "个人记录"}}
    ).json()
    assert personal["code"] == 0
    mine = client.get(f"{BASE}/record-sets/{key}/records", headers=manager_headers).json()["data"]["records"]
    assert {row["data"]["name"] for row in mine} == {"公司记录", "个人记录"}
    other = client.get(f"{BASE}/record-sets/{key}/records", headers=leader_headers).json()["data"]["records"]
    assert {row["data"]["name"] for row in other} == {"公司记录"}


def test_node_required_must_modify_and_field_permissions(client, admin_headers, manager_headers):
    manager_id = _user_id(client, admin_headers, "manager1")
    flow_id = _create_flow(
        client,
        admin_headers,
        _uniq("ut_edit_flow_"),
        [
            {
                "seq": 1,
                "nodeName": "复核",
                "nodeType": "approval",
                "approverType": "USER",
                "approverValue": str(manager_id),
                "fieldPermissions": {"reason": "editable", "amount": "viewonly", "kind": "hidden"},
                "fieldNodeRequired": {"reason": True},
                "fieldMustModify": {"reason": True},
            }
        ],
    )
    fields = [
        {"key": "reason", "label": "事由", "type": "textarea", "required": True},
        {"key": "amount", "label": "金额", "type": "money", "required": True},
        {"key": "kind", "label": "类别", "type": "select", "options": ["A", "B"]},
    ]
    form_id = _create_form(client, admin_headers, _uniq("ut_edit_form_"), fields, flow_id)
    applied = _apply(client, admin_headers, form_id, {"reason": "原始事由", "amount": 88.5, "kind": "A"})
    assert applied["code"] == 0
    instance_id = applied["data"]["id"]
    detail = client.get(f"{BASE}/instances/{instance_id}", headers=manager_headers).json()["data"]
    assert "kind" not in {field["key"] for field in detail["schema"]["fields"]}
    amount = next(field for field in detail["schema"]["fields"] if field["key"] == "amount")
    assert amount["readOnly"] is True
    todo = client.get(
        "/api/v1/approval/tasks", headers=manager_headers, params={"tab": "todo", "bizType": "oa"}
    ).json()["data"]["items"]
    task = next(row for row in todo if row["bizId"] == instance_id)
    unchanged = client.post(
        f"/api/v1/approval/tasks/{task['id']}/approve",
        headers=manager_headers,
        json={"comment": "同意", "formData": {"reason": "原始事由", "amount": 999, "kind": "B"}},
    ).json()
    assert unchanged["code"] == 62003
    approved = client.post(
        f"/api/v1/approval/tasks/{task['id']}/approve",
        headers=manager_headers,
        json={"comment": "同意", "formData": {"reason": "复核后事由", "amount": 999, "kind": "B"}},
    ).json()
    assert approved["code"] == 0, approved
    final = client.get(f"{BASE}/instances/{instance_id}", headers=admin_headers).json()["data"]
    assert final["status"] == "approved"
    assert final["formData"]["reason"] == "复核后事由"
    assert final["formData"]["amount"] == 88.5
    assert final["formData"]["kind"] == "A"
    assert any(record["action"] == "edit" for record in final["timeline"])


def test_initiator_specific_department_empty_transfer_and_duplicate_rules(client, admin_headers, manager_headers):
    manager_id = _user_id(client, admin_headers, "manager1")
    flow_id = _create_flow(
        client,
        admin_headers,
        _uniq("ut_org_flow_"),
        [
            {
                "seq": 1,
                "nodeName": "本人确认",
                "nodeType": "approval",
                "approverType": "INITIATOR",
                "approverValue": "",
            },
            {
                "seq": 2,
                "nodeName": "部门负责人",
                "nodeType": "approval",
                "approverType": "DEPT_LEADER_SPECIFIC",
                "approverValue": str(_dept_id(client, admin_headers, "D04")),
            },
        ],
    )
    fields = [{"key": "reason", "label": "事由", "type": "text"}]
    form_id = _create_form(client, admin_headers, _uniq("ut_org_form_"), fields, flow_id)
    applied = _apply(client, admin_headers, form_id, {"reason": "组织节点"})
    assert applied["code"] == 0
    admin_todo = client.get(
        "/api/v1/approval/tasks", headers=admin_headers, params={"tab": "todo", "bizType": "oa"}
    ).json()["data"]["items"]
    first = next(row for row in admin_todo if row["bizId"] == applied["data"]["id"])
    client.post(f"/api/v1/approval/tasks/{first['id']}/approve", headers=admin_headers, json={"comment": "确认"})
    manager_todo = client.get(
        "/api/v1/approval/tasks", headers=manager_headers, params={"tab": "todo", "bizType": "oa"}
    ).json()["data"][
        "items"
    ]
    assert any(row["bizId"] == applied["data"]["id"] for row in manager_todo)

    empty_flow = _create_flow(
        client,
        admin_headers,
        _uniq("ut_empty_flow_"),
        [
            {
                "seq": 1,
                "nodeName": "空审批人",
                "nodeType": "approval",
                "approverType": "FORM_USER",
                "approverValue": "missing",
            }
        ],
        {"approverEmptyAction": "transfer", "approverEmptyTransferUserId": manager_id},
    )
    empty_form = _create_form(client, admin_headers, _uniq("ut_empty_form_"), fields, empty_flow)
    empty_applied = _apply(client, admin_headers, empty_form, {"reason": "空节点"})
    assert empty_applied["code"] == 0
    manager_todo = client.get(
        "/api/v1/approval/tasks", headers=manager_headers, params={"tab": "todo", "bizType": "oa"}
    ).json()["data"][
        "items"
    ]
    assert any(row["bizId"] == empty_applied["data"]["id"] for row in manager_todo)

    duplicate_flow = _create_flow(
        client,
        admin_headers,
        _uniq("ut_dup_flow_"),
        [
            {
                "seq": 1,
                "nodeName": "第一次",
                "nodeType": "approval",
                "approverType": "USER",
                "approverValue": str(manager_id),
            },
            {
                "seq": 2,
                "nodeName": "第二次",
                "nodeType": "approval",
                "approverType": "USER",
                "approverValue": str(manager_id),
            },
        ],
        {"duplicateApproverMode": "first_only"},
    )
    duplicate_form = _create_form(client, admin_headers, _uniq("ut_dup_form_"), fields, duplicate_flow)
    duplicate_applied = _apply(client, admin_headers, duplicate_form, {"reason": "重复审批"})
    manager_todo = client.get(
        "/api/v1/approval/tasks", headers=manager_headers, params={"tab": "todo", "bizType": "oa"}
    ).json()["data"][
        "items"
    ]
    task = next(row for row in manager_todo if row["bizId"] == duplicate_applied["data"]["id"])
    result = client.post(
        f"/api/v1/approval/tasks/{task['id']}/approve", headers=manager_headers, json={"comment": "同意"}
    ).json()
    assert result["data"]["status"] == "approved"


def test_money_currency_and_new_scalar_validation(client, admin_headers):
    fields = [
        {"key": "money", "label": "金额", "type": "money", "required": True},
        {"key": "email", "label": "邮箱", "type": "email", "required": True},
        {"key": "datetime", "label": "日期时间", "type": "datetime"},
        {"key": "time", "label": "时间", "type": "time"},
        {"key": "multi", "label": "多选", "type": "multi_select", "options": ["A", "B"]},
        {"key": "switch", "label": "开关", "type": "switch"},
        {"key": "daterange", "label": "区间", "type": "daterange"},
    ]
    form_id = _create_form(client, admin_headers, _uniq("ut_scalar_"), fields)
    data = {
        "money": {"currency": "USD", "amount": 10, "exchange_rate": 7.2, "rmb_amount": 1},
        "email": "oa@example.com",
        "datetime": "2026-12-01 09:30:00",
        "time": "09:30:00",
        "multi": ["A", "B"],
        "switch": True,
        "daterange": {"start": "2026-12-01", "end": "2026-12-03", "days": 3},
    }
    applied = _apply(client, admin_headers, form_id, data)
    assert applied["code"] == 0, applied
    detail = client.get(f"{BASE}/instances/{applied['data']['id']}", headers=admin_headers).json()["data"]
    assert detail["formData"]["money"]["rmb_amount"] == 72
    assert detail["formData"]["money"]["currency"] == "USD"
    assert _apply(client, admin_headers, form_id, {**data, "email": "bad"})["code"] == 62003
