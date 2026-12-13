"""员工主数据单一真相源（0.31.0）。

`hr_employee` 是 `name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date`
六列的**唯一真相源**，`sys_user` 侧同名列只是派生副本：

- HR 改档案 → 账号跟着变（含 `sys_user.dept_name` 与主部门任职）；
- admin 编辑账号 / 本人改联系方式 → 对已绑档案的账号**一律不生效**（本人改 → 63019）；
- admin PUT 改为**合并语义**：前端「启停用」只发 `{status}` 不会把其它字段重置成默认值；
- 绑定时档案为空的字段用账号存量值**补空**（单点真相源不以丢数据为代价）；
- `status` 刻意不收敛 —— 账号启停用 / 离职禁号 / 返聘恢复仍由账号生命周期维护。
"""

from uuid import uuid4

from conftest import post_login

PASSWORD = "E2e@123456"


def _mk_dept(client, headers, name: str) -> int:
    r = client.post("/api/v1/admin/depts", headers=headers, json={"name": name, "code": f"D{uuid4().hex[:6]}"})
    assert r.status_code == 201, r.text
    rows = client.get("/api/v1/admin/depts", headers=headers).json()["data"]
    return next(d["id"] for d in rows if d["name"] == name)


def _mk_user(client, headers, username: str, **extra) -> int:
    payload = {"username": username, "password": PASSWORD, "name": "主数据测试账号"}
    payload.update(extra)
    r = client.post("/api/v1/admin/users", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


def _user_row(client, headers, username: str) -> dict:
    data = client.get(
        "/api/v1/admin/users", headers=headers, params={"q": username, "size": 50}
    ).json()["data"]
    return next(i for i in data["items"] if i["username"] == username)


def _mk_employee(client, headers, emp_no: str, name: str, **extra) -> dict:
    payload = {"employeeNo": emp_no, "name": name}
    payload.update(extra)
    r = client.post("/api/v1/hr/employees", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _members(client, headers, dept_id: int) -> list[dict]:
    return client.get(f"/api/v1/admin/depts/{dept_id}/members", headers=headers).json()["data"]


def test_hr_archive_derives_to_account(client, admin_headers):
    """HR 改档案 → 账号六列 + dept_name + 主部门任职全部跟着变。"""
    sfx = uuid4().hex[:8]
    dept_a = _mk_dept(client, admin_headers, f"主数据A{sfx}")
    dept_b = _mk_dept(client, admin_headers, f"主数据B{sfx}")
    uid = _mk_user(
        client,
        admin_headers,
        f"md_{sfx}",
        name="账号原名",
        deptId=dept_a,
        mobile="13800000001",
        email=f"md_{sfx}@example.com",
    )

    # 建档即绑定：档案有值的覆盖账号，档案为空的用账号存量值补空（不丢数据）
    emp = _mk_employee(client, admin_headers, f"MD{sfx}", "档案姓名", userId=uid)
    row = _user_row(client, admin_headers, f"md_{sfx}")
    assert row["employeeBound"] is True, row
    assert row["employeeId"] == emp["id"], row
    assert row["name"] == "档案姓名", row
    assert row["mobile"] == "13800000001", row
    assert row["email"] == f"md_{sfx}@example.com", row
    assert row["deptId"] == dept_a, row
    assert row["deptName"] == f"主数据A{sfx}", row
    assert row["employeeNo"] == f"MD{sfx}", row

    # HR 编辑档案 → 账号跟着变
    r = client.put(
        f"/api/v1/hr/employees/{emp['id']}",
        headers=admin_headers,
        json={
            "employeeNo": f"MD{sfx}",
            "name": "档案改名",
            "mobile": "13900000002",
            "email": f"hr_{sfx}@example.com",
            "deptId": dept_b,
            "hireDate": "2026-01-05",
        },
    )
    assert r.json()["code"] == 0, r.text

    row = _user_row(client, admin_headers, f"md_{sfx}")
    assert row["name"] == "档案改名", row
    assert row["mobile"] == "13900000002", row
    assert row["email"] == f"hr_{sfx}@example.com", row
    assert row["deptId"] == dept_b, row
    assert row["deptName"] == f"主数据B{sfx}", row
    assert row["hireDate"] == "2026-01-05", row

    # 主部门任职跟着档案走（审批引擎的 DEPT_LEADER / SUPERVISOR_CHAIN 读的是任职表）
    assert any(m["userId"] == uid and m["isPrimary"] == 1 for m in _members(client, admin_headers, dept_b))
    assert not any(m["userId"] == uid and m["isPrimary"] == 1 for m in _members(client, admin_headers, dept_a))


def test_admin_put_ignores_derived_fields_for_bound_account(client, admin_headers):
    """已绑档案的账号：admin 提交的主数据一律忽略，非派生字段（职级 / 状态）照常生效。"""
    sfx = uuid4().hex[:8]
    dept_a = _mk_dept(client, admin_headers, f"只读A{sfx}")
    dept_b = _mk_dept(client, admin_headers, f"只读B{sfx}")
    uid = _mk_user(client, admin_headers, f"ro_{sfx}", name="账号原名", deptId=dept_a)
    emp = _mk_employee(
        client,
        admin_headers,
        f"RO{sfx}",
        "档案姓名",
        userId=uid,
        deptId=dept_a,
        mobile="13800000011",
        email=f"ro_{sfx}@example.com",
        hireDate="2026-02-02",
    )

    r = client.put(
        f"/api/v1/admin/users/{uid}",
        headers=admin_headers,
        json={
            "name": "管理员改名",
            "mobile": "13700000003",
            "email": f"hack_{sfx}@example.com",
            "employeeNo": "HACK001",
            "hireDate": "2020-01-01",
            "deptId": dept_b,
            "jobLevel": "P7",
            "status": "disabled",
        },
    )
    assert r.json()["code"] == 0, r.text
    data = r.json()["data"]
    assert data["employeeBound"] is True, data
    assert data["name"] == "档案姓名", data
    assert data["mobile"] == "13800000011", data
    assert data["email"] == f"ro_{sfx}@example.com", data
    assert data["employeeNo"] == f"RO{sfx}", data
    assert data["hireDate"] == "2026-02-02", data
    assert data["deptId"] == dept_a, data
    assert data["deptName"] == f"只读A{sfx}", data
    # 非派生字段照常生效
    assert data["jobLevel"] == "P7", data
    assert data["status"] == "disabled", data

    # 档案侧没有被 admin 污染
    detail = client.get(f"/api/v1/hr/employees/{emp['id']}", headers=admin_headers).json()["data"]
    assert detail["name"] == "档案姓名", detail
    assert detail["deptId"] == dept_a, detail


def test_admin_partial_put_does_not_wipe_fields(client, admin_headers):
    """合并语义：只发 `{status}` 不会把姓名 / 部门 / 手机 / 邮箱 / 工号重置成默认值。"""
    sfx = uuid4().hex[:8]
    dept = _mk_dept(client, admin_headers, f"局部{sfx}")
    uid = _mk_user(
        client,
        admin_headers,
        f"pt_{sfx}",
        name="局部编辑",
        deptId=dept,
        mobile="13600000004",
        email=f"pt_{sfx}@example.com",
        employeeNo=f"PT{sfx}",
        hireDate="2026-03-03",
        jobLevel="P5",
    )

    r = client.put(f"/api/v1/admin/users/{uid}", headers=admin_headers, json={"status": "disabled"})
    assert r.json()["code"] == 0, r.text

    row = _user_row(client, admin_headers, f"pt_{sfx}")
    assert row["status"] == "disabled", row
    assert row["name"] == "局部编辑", row
    assert row["mobile"] == "13600000004", row
    assert row["email"] == f"pt_{sfx}@example.com", row
    assert row["deptId"] == dept, row
    assert row["deptName"] == f"局部{sfx}", row
    assert row["employeeNo"] == f"PT{sfx}", row
    assert row["hireDate"] == "2026-03-03", row
    assert row["jobLevel"] == "P5", row


def test_profile_contact_edit_rejected_for_bound_account(client, admin_headers):
    """已绑档案的账号：本人改电话 / 邮箱 → 63019（主数据只能由 HR 档案维护）。"""
    sfx = uuid4().hex[:8]
    uid = _mk_user(
        client,
        admin_headers,
        f"pf_{sfx}",
        name="本人改不了",
        mobile="13500000005",
        email=f"pf_{sfx}@example.com",
    )
    _mk_employee(client, admin_headers, f"PF{sfx}", "本人改不了", userId=uid, mobile="13500000005")

    r = post_login(client, f"pf_{sfx}", PASSWORD)
    assert r.json()["code"] == 0, r.text
    headers = {"Authorization": f"Bearer {r.json()['data']['access_token']}"}

    me = client.get("/api/v1/auth/profile", headers=headers).json()["data"]
    assert me["employeeBound"] is True, me

    r = client.patch(
        "/api/v1/auth/profile",
        headers=headers,
        json={"mobile": "13911112222", "email": f"new_{sfx}@example.com"},
    )
    assert r.json()["code"] == 63019, r.text

    # 未绑档案的账号不受影响（仍走 step-up 校验，而不是 63019）
    uid2 = _mk_user(client, admin_headers, f"pf2_{sfx}", mobile="13500000006")
    assert uid2
    r2 = post_login(client, f"pf2_{sfx}", PASSWORD)
    assert r2.json()["code"] == 0, r2.text
    headers2 = {"Authorization": f"Bearer {r2.json()['data']['access_token']}"}
    me2 = client.get("/api/v1/auth/profile", headers=headers2).json()["data"]
    assert me2["employeeBound"] is False, me2
    r2 = client.patch(
        "/api/v1/auth/profile",
        headers=headers2,
        json={"mobile": "13911113333", "email": f"new2_{sfx}@example.com"},
    )
    assert r2.json()["code"] != 63019, r2.text


def test_binding_existing_account_backfills_then_derives(client, admin_headers):
    """先建档后绑定：档案空字段补账号存量值，档案有值的派生到账号。"""
    sfx = uuid4().hex[:8]
    dept = _mk_dept(client, admin_headers, f"补空{sfx}")
    uid = _mk_user(
        client,
        admin_headers,
        f"bf_{sfx}",
        name="账号原名",
        deptId=dept,
        mobile="13400000006",
        email=f"bf_{sfx}@example.com",
    )
    emp = _mk_employee(client, admin_headers, f"BF{sfx}", "档案姓名", mobile="13400000099")

    r = client.put(
        f"/api/v1/hr/employees/{emp['id']}",
        headers=admin_headers,
        json={"employeeNo": f"BF{sfx}", "name": "档案姓名", "mobile": "13400000099", "userId": uid},
    )
    assert r.json()["code"] == 0, r.text

    row = _user_row(client, admin_headers, f"bf_{sfx}")
    assert row["employeeBound"] is True, row
    assert row["name"] == "档案姓名", row  # 档案有值 → 覆盖
    assert row["mobile"] == "13400000099", row  # 档案有值 → 覆盖
    assert row["email"] == f"bf_{sfx}@example.com", row  # 档案为空 → 回填，不丢
    assert row["deptId"] == dept, row  # 档案为空 → 回填账号部门
    assert row["employeeNo"] == f"BF{sfx}", row

    # 解绑：账号上的工号 / 入职日期清掉（档案仍在 HR 侧）
    r = client.put(
        f"/api/v1/hr/employees/{emp['id']}",
        headers=admin_headers,
        json={"employeeNo": f"BF{sfx}", "name": "档案姓名", "mobile": "13400000099", "userId": None},
    )
    assert r.json()["code"] == 0, r.text
    row = _user_row(client, admin_headers, f"bf_{sfx}")
    assert row["employeeBound"] is False, row
    assert row["employeeNo"] == "", row


def test_dept_members_write_through_to_archive(client, admin_headers):
    """组织架构维护（部门成员）写穿到档案，账号与档案不会漂移。"""
    sfx = uuid4().hex[:8]
    dept_a = _mk_dept(client, admin_headers, f"成员A{sfx}")
    dept_b = _mk_dept(client, admin_headers, f"成员B{sfx}")
    uid = _mk_user(client, admin_headers, f"dm_{sfx}", name="成员账号", deptId=dept_a)
    emp = _mk_employee(client, admin_headers, f"DM{sfx}", "成员档案", userId=uid, deptId=dept_a)

    r = client.put(
        f"/api/v1/admin/depts/{dept_b}/members",
        headers=admin_headers,
        json={"members": [{"userId": uid, "isPrimary": 1, "isLeader": 0}]},
    )
    assert r.json()["code"] == 0, r.text

    detail = client.get(f"/api/v1/hr/employees/{emp['id']}", headers=admin_headers).json()["data"]
    assert detail["deptId"] == dept_b, detail

    row = _user_row(client, admin_headers, f"dm_{sfx}")
    assert row["deptId"] == dept_b, row
    assert row["deptName"] == f"成员B{sfx}", row
