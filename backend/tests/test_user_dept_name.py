"""用户管理：选了部门，部门列必须有值。

bug 背景：用户管理表单只提交 `deptId`（`deptName` 恒为空串），而创建/更新接口按请求体
原样落库，`sync_primary_membership` 也不回填 —— 结果 `dept_id` 与 `sys_user_dept` 任职是对的，
列表「部门」列却空白。现在 `dept_name` 一律由 `sys_dept` 派生。
"""

from uuid import uuid4


def _mk_dept(client, headers, name, code):
    r = client.post("/api/v1/admin/depts", headers=headers, json={"name": name, "code": code})
    assert r.status_code == 201, r.text

    def _walk(nodes):
        for n in nodes:
            yield n
            yield from _walk(n.get("children") or [])

    tree = client.get("/api/v1/admin/depts", headers=headers).json()["data"]
    return next(d for d in _walk(tree) if d["code"] == code)


def _dept_name_in_list(client, headers, uid, username):
    r = client.get("/api/v1/admin/users", headers=headers, params={"q": username})
    assert r.json()["code"] == 0, r.text
    row = next(i for i in r.json()["data"]["items"] if i["id"] == uid)
    return row["deptId"], row["deptName"]


def test_create_user_derives_dept_name(client, admin_headers):
    sfx = uuid4().hex[:8]
    dept = _mk_dept(client, admin_headers, f"测试部门{sfx}", f"tdept_{sfx}")

    # 只传 deptId（与前端一致），不带 deptName
    r = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "username": f"tuser_{sfx}",
            "password": "E2e@123456",
            "name": "部门测试用户",
            "deptId": dept["id"],
        },
    )
    assert r.status_code == 201, r.text
    uid = r.json()["data"]["id"]
    assert r.json()["data"]["deptName"] == dept["name"], r.text

    dept_id, dept_name = _dept_name_in_list(client, admin_headers, uid, f"tuser_{sfx}")
    assert dept_id == dept["id"]
    assert dept_name == dept["name"], "用户管理列表的部门列必须有值"

    # 换部门：冗余列跟着变
    other = _mk_dept(client, admin_headers, f"测试部门B{sfx}", f"tdeptb_{sfx}")
    r = client.put(
        f"/api/v1/admin/users/{uid}",
        headers=admin_headers,
        json={
            "username": f"tuser_{sfx}",
            "name": "部门测试用户",
            "deptId": other["id"],
            "status": "enabled",
        },
    )
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"]["deptName"] == other["name"], r.text

    # 清空部门：冗余列必须一并清空，不能留旧名
    r = client.put(
        f"/api/v1/admin/users/{uid}",
        headers=admin_headers,
        json={"username": f"tuser_{sfx}", "name": "部门测试用户", "deptId": None, "status": "enabled"},
    )
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"]["deptName"] == "", r.text

    client.delete(f"/api/v1/admin/users/{uid}", headers=admin_headers)
