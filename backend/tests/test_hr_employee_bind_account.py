"""员工档案 ↔ 系统账号绑定（账号 1:1）。

背景：用户管理里直接建的账号只有 `sys_user`，不建档案也不绑档案；以前档案页又没有绑定入口，
只能删号重建。现在档案新建 / 编辑都能绑（`userId`），并且服务端强制「一个账号只能绑一份档案」。
"""

from uuid import uuid4


def _mk_user(client, headers, username, name="绑定测试账号"):
    r = client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={"username": username, "password": "E2e@123456", "name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


def _mk_employee(client, headers, emp_no, name, user_id=None):
    payload = {"employeeNo": emp_no, "name": name}
    if user_id is not None:
        payload["userId"] = user_id
    r = client.post("/api/v1/hr/employees", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _account_options(client, headers, employee_id=0):
    r = client.get(
        "/api/v1/hr/employees/account-options",
        headers=headers,
        params={"employeeId": employee_id},
    )
    assert r.json()["code"] == 0, r.text
    return r.json()["data"]


def test_employee_bind_unbind_account(client, admin_headers):
    sfx = uuid4().hex[:8]
    uid = _mk_user(client, admin_headers, f"bind_{sfx}")

    # 建档时直接绑
    emp = _mk_employee(client, admin_headers, f"E{sfx}", "绑定测试员工", user_id=uid)
    assert emp["userId"] == uid, emp

    # 工号冗余列同步到账号（HR 档案为准）
    users = client.get("/api/v1/admin/users", headers=admin_headers, params={"q": f"bind_{sfx}"}).json()["data"]
    row = next(i for i in users["items"] if i["id"] == uid)
    assert row["employeeNo"] == f"E{sfx}", row

    # 下拉：已被绑定的账号对别的档案不可见，对本人可见
    ids_other = [a["id"] for a in _account_options(client, admin_headers, 0)]
    assert uid not in ids_other
    ids_self = [a["id"] for a in _account_options(client, admin_headers, emp["id"])]
    assert uid in ids_self

    # 一个账号只能绑一份档案
    r = client.post(
        "/api/v1/hr/employees",
        headers=admin_headers,
        json={"employeeNo": f"E2{sfx}", "name": "第二个档案", "userId": uid},
    )
    assert r.json()["code"] != 0, r.text

    # 换绑到另一个账号
    uid2 = _mk_user(client, admin_headers, f"bind2_{sfx}")
    r = client.put(
        f"/api/v1/hr/employees/{emp['id']}",
        headers=admin_headers,
        json={"employeeNo": f"E{sfx}", "name": "绑定测试员工", "userId": uid2, "idNo": ""},
    )
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"]["userId"] == uid2

    # 解绑
    r = client.put(
        f"/api/v1/hr/employees/{emp['id']}",
        headers=admin_headers,
        json={"employeeNo": f"E{sfx}", "name": "绑定测试员工", "userId": None, "idNo": ""},
    )
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"]["userId"] is None

    users = client.get("/api/v1/admin/users", headers=admin_headers, params={"q": f"bind2_{sfx}"}).json()["data"]
    row = next(i for i in users["items"] if i["id"] == uid2)
    assert row["employeeNo"] == "", row

    client.delete(f"/api/v1/hr/employees/{emp['id']}", headers=admin_headers)
    client.delete(f"/api/v1/admin/users/{uid}", headers=admin_headers)
    client.delete(f"/api/v1/admin/users/{uid2}", headers=admin_headers)


def test_employee_bind_unknown_account_rejected(client, admin_headers):
    sfx = uuid4().hex[:8]
    r = client.post(
        "/api/v1/hr/employees",
        headers=admin_headers,
        json={"employeeNo": f"EX{sfx}", "name": "未知账号", "userId": 99_999_999},
    )
    assert r.json()["code"] != 0, r.text
