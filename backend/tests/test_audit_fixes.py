"""外部审计报告（audit_report.md）核实后的缺陷修复回归。"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.project.models import Project
from app.modules.safety.schemas import VerifyIn

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1"


def _user(username: str) -> tuple[int, str]:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).one()
        return int(u.id), u.name or u.username
    finally:
        db.close()


def test_dept_duplicate_code_returns_business_error_and_create_returns_id(client, admin_headers):
    code = f"AD{SUF}"
    r = client.post(f"{BASE}/admin/depts", headers=admin_headers, json={"name": f"审计部_{SUF}", "code": code}).json()
    assert r["code"] == 0 and r["data"]["id"], r
    dept_id = r["data"]["id"]

    # 重复编码 → 业务错误码（不再 500）
    r = client.post(f"{BASE}/admin/depts", headers=admin_headers, json={"name": "重复部", "code": code}).json()
    assert r["code"] == R.ADMIN_DEPT_CODE_EXISTS, r

    # 更新成他人编码 → 同一业务错误
    other_code = f"AD{SUF}B"
    client.post(f"{BASE}/admin/depts", headers=admin_headers, json={"name": f"审计部B_{SUF}", "code": other_code})
    r = client.put(
        f"{BASE}/admin/depts/{dept_id}",
        headers=admin_headers,
        json={"parent_id": None, "name": f"审计部_{SUF}", "code": other_code},
    ).json()
    assert r["code"] == R.ADMIN_DEPT_CODE_EXISTS, r

    # 字典类型 / 字典项创建返回 id
    r = client.post(
        f"{BASE}/admin/dict/types",
        headers=admin_headers,
        json={"code": f"audit_{SUF}", "name": f"审计字典_{SUF}"},
    ).json()
    assert r["code"] == 0 and r["data"]["id"] and r["data"]["code"] == f"audit_{SUF}", r


def test_project_ref_names_derived_from_ids(client, admin_headers):
    admin_id, admin_name = _user("admin")
    cust = client.post(
        f"{BASE}/crm/customers", headers=admin_headers, json={"name": f"真实客户_{SUF}", "level": "A"}
    ).json()["data"]
    r = client.post(
        f"{BASE}/project/projects",
        headers=admin_headers,
        json={
            "name": f"派生名称校验_{SUF}",
            "customerId": cust["id"],
            "customerName": "伪造客户名",
            "managerId": admin_id,
            "managerName": "伪造经理名",
        },
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["customerName"] == cust["name"]
    assert r["data"]["managerName"] == admin_name

    pid = r["data"]["id"]
    # 更新时只给 id 或伪造名称，仍以主数据派生为准
    r = client.put(
        f"{BASE}/project/projects/{pid}",
        headers=admin_headers,
        json={
            "name": f"派生名称校验_{SUF}",
            "customerId": cust["id"],
            "customerName": "再次伪造",
            "managerId": admin_id,
            "managerName": "再次伪造经理",
        },
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["customerName"] == cust["name"]
    assert r["data"]["managerName"] == admin_name


def test_closed_project_wbs_is_read_only(client, admin_headers):
    r = client.post(
        f"{BASE}/project/projects",
        headers=admin_headers,
        json={"name": f"已结项只读_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    pid = r["data"]["id"]
    r = client.post(
        f"{BASE}/project/projects/{pid}/tasks",
        headers=admin_headers,
        json={"taskName": f"工序_{SUF}", "wbsCode": "0100", "seq": 1},
    ).json()
    assert r["code"] == 0, r
    items = client.get(f"{BASE}/project/projects/{pid}/tasks", headers=admin_headers).json()["data"]["items"]
    tid = items[0]["id"]

    db = SessionLocal()
    try:
        db.get(Project, pid).status = "closed"
        db.commit()
    finally:
        db.close()

    # 创建 / 修改 / 删除 / 进度 / 接收 / 提交 / 回退 / 建议工时 / 套用模板 全部只读拦截
    checks = [
        ("post", f"{BASE}/project/projects/{pid}/tasks", {"taskName": "新工序", "wbsCode": "0200", "seq": 2}),
        (
            "put",
            f"{BASE}/project/project-tasks/{tid}",
            {"taskName": "改工序", "wbsCode": "0100", "seq": 1, "progress": 0, "status": "pending", "milestone": 0},
        ),
        ("delete", f"{BASE}/project/project-tasks/{tid}", None),
        ("post", f"{BASE}/project/project-tasks/{tid}/progress", {"progress": 10}),
        ("post", f"{BASE}/project/project-tasks/{tid}/accept", None),
        ("post", f"{BASE}/project/project-tasks/{tid}/submit", {"manHours": 1, "cncHours": 0}),
        ("post", f"{BASE}/project/project-tasks/{tid}/rollback", {"reason": "x"}),
        (
            "put",
            f"{BASE}/project/project-tasks/{tid}/suggested-hours",
            {"suggestedManHours": 1, "suggestedCncHours": 0},
        ),
        (
            "post",
            f"{BASE}/project/projects/{pid}/apply-template",
            {"templateCode": "clay_full", "createTasks": False, "replace": True},
        ),
    ]
    for method, url, body in checks:
        resp = getattr(client, method)(url, headers=admin_headers, **({"json": body} if body is not None else {}))
        payload = resp.json()
        assert payload["code"] == R.PROJECT_INVALID_STATE, (method, url, payload)


def test_safety_verify_pass_is_required_and_settlement_submit_from_matches():
    assert VerifyIn.model_validate({"pass": True}).pass_ is True
    with pytest.raises(ValidationError):
        VerifyIn.model_validate({"verifyResult": "漏传 pass"})
    binding = registry.get("settlement")
    assert binding is not None and binding.submit_from == ("rejected",)


def test_api_key_not_found_returns_200_envelope(client, admin_headers):
    resp = client.get(f"{BASE}/admin/api-keys/99999999", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["code"] == R.ADMIN_API_KEY_NOT_FOUND


def test_put_task_does_not_write_actual_hours(client, admin_headers):
    """H4 核实：实际工时只能由 submit 写入，PUT 编辑不会改 actualManHours。"""
    r = client.post(
        f"{BASE}/project/projects",
        headers=admin_headers,
        json={"name": f"工时只读校验_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    pid = r["data"]["id"]
    client.post(
        f"{BASE}/project/projects/{pid}/tasks",
        headers=admin_headers,
        json={"taskName": f"工时工序_{SUF}", "wbsCode": "0100", "seq": 1},
    )
    tid = client.get(f"{BASE}/project/projects/{pid}/tasks", headers=admin_headers).json()["data"]["items"][0]["id"]
    r = client.put(
        f"{BASE}/project/project-tasks/{tid}",
        headers=admin_headers,
        json={
            "taskName": f"工时工序_{SUF}",
            "wbsCode": "0100",
            "seq": 1,
            "progress": 0,
            "status": "pending",
            "milestone": 0,
            "actualManHours": 99,
            "actualCncHours": 88,
        },
    ).json()
    assert r["code"] == 0, r
    item = client.get(f"{BASE}/project/projects/{pid}/tasks", headers=admin_headers).json()["data"]["items"][0]
    assert item["actualManHours"] == 0 and item["actualCncHours"] == 0
