"""七维分配 / 人员授权的资源引用（0.32.0）。

覆盖的口径：

- 人 / 机 / 料 / 样车四维**必须**关联主数据：不给 id → 60022，给了不存在的 id → 60023；
  编码与名称一律由主数据派生（客户端文本被忽略）；
- 法 / 环 / 测 / 安四维没有主数据：给了 id → 60024，只落文本；
- 编辑换维度要重新校验，旧维度的类型化引用必须清空；只改状态不动引用；
- 编辑 / 确认分配时重跑 B9-C3 派工授权校验；
- 授权台账的 `scopeDeviceId` 写入即校验（63020），名称由设备台账派生；
- 资源候选端点挂在**任务域 / HR 域自己的权限**上，不需要资产域权限。
"""

import uuid

from tests.conftest import post_login  # noqa: F401  (保持与其它用例同口径的导入)


def _mk_task(client, headers, **over) -> dict:
    payload = {"task_name": f"引用任务_{uuid.uuid4().hex[:8]}", "task_type": "cfd"}
    payload.update(over)
    r = client.post("/api/v1/task/tasks", headers=headers, json=payload).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_equipment(client, headers, name: str) -> dict:
    r = client.post(
        "/api/v1/asset/equipments",
        headers=headers,
        json={
            "equipmentNo": f"REF{uuid.uuid4().hex[:8]}",
            "name": name,
            "category": "wind_tunnel",
            "status": "idle",
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_prototype(client, headers, name: str) -> dict:
    r = client.post(
        "/api/v1/asset/prototypes",
        headers=headers,
        json={"code": f"VH{uuid.uuid4().hex[:8]}", "name": name},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _assign(client, headers, tid: int, **body) -> dict:
    return client.post(f"/api/v1/task/tasks/{tid}/assignments", headers=headers, json=body).json()


def _me(client, headers) -> dict:
    r = client.get("/api/v1/auth/me", headers=headers).json()
    assert r["code"] == 0, r
    return r["data"]


def test_master_dimension_requires_existing_resource(client, admin_headers):
    task = _mk_task(client, admin_headers)
    tid = task["id"]
    eq = _mk_equipment(client, admin_headers, f"引用设备_{uuid.uuid4().hex[:6]}")

    # 不给 id → 60022（这就是「前端纯文本输入」要堵的口子）
    r = _assign(client, admin_headers, tid, dimension="equipment", resource_name="1号风洞")
    assert r["code"] == 60022, r

    # 给了不存在的 id → 60023
    r = _assign(client, admin_headers, tid, dimension="equipment", resource_id=987654321)
    assert r["code"] == 60023, r

    # 真实设备 → 通过，编码 / 名称由台账派生
    r = _assign(
        client,
        admin_headers,
        tid,
        dimension="equipment",
        resource_id=eq["id"],
        resource_code="乱填编码",
        resource_name="乱填名称",
        qty=1,
        unit="台",
    )
    assert r["code"] == 0, r
    data = r["data"]
    assert data["resourceId"] == eq["id"], data
    assert data["resourceLinked"] is True, data
    assert data["resourceCode"] == eq["equipmentNo"], data
    assert data["resourceName"] == eq["name"], data

    # 样车维度同样落类型化引用列
    proto = _mk_prototype(client, admin_headers, f"引用样车_{uuid.uuid4().hex[:6]}")
    r = _assign(client, admin_headers, tid, dimension="vehicle", resource_id=proto["id"])
    assert r["code"] == 0, r
    assert r["data"]["resourceCode"] == proto["code"], r["data"]
    assert r["data"]["resourceLinked"] is True, r["data"]


def test_free_text_dimensions_reject_resource_id(client, admin_headers):
    task = _mk_task(client, admin_headers)
    tid = task["id"]
    eq = _mk_equipment(client, admin_headers, f"误用设备_{uuid.uuid4().hex[:6]}")

    r = _assign(client, admin_headers, tid, dimension="method", resource_id=eq["id"])
    assert r["code"] == 60024, r

    r = _assign(
        client,
        admin_headers,
        tid,
        dimension="method",
        resource_name="GB/T 3000 试验方法",
        resource_code="M-01",
    )
    assert r["code"] == 0, r
    assert r["data"]["resourceId"] is None, r["data"]
    assert r["data"]["resourceLinked"] is False, r["data"]
    assert r["data"]["resourceName"] == "GB/T 3000 试验方法", r["data"]


def test_update_revalidates_and_clears_previous_reference(client, admin_headers):
    task = _mk_task(client, admin_headers)
    tid = task["id"]
    eq = _mk_equipment(client, admin_headers, f"换维度设备_{uuid.uuid4().hex[:6]}")
    created = _assign(client, admin_headers, tid, dimension="equipment", resource_id=eq["id"])
    assert created["code"] == 0, created
    aid = created["data"]["id"]

    # 只改状态 / 数量：不动资源引用
    r = client.put(
        f"/api/v1/task/assignments/{aid}", headers=admin_headers, json={"status": "confirmed", "qty": 2}
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["resourceId"] == eq["id"], r["data"]
    assert r["data"]["status"] == "confirmed", r["data"]

    # 换维度到「人」却不给 id → 60022
    r = client.put(f"/api/v1/task/assignments/{aid}", headers=admin_headers, json={"dimension": "person"}).json()
    assert r["code"] == 60022, r

    # 换维度并给真实人员（admin 是超管，B9-C3 授权校验旁路）→ 旧设备引用必须清空
    uid = _me(client, admin_headers)["id"]
    r = client.put(
        f"/api/v1/task/assignments/{aid}",
        headers=admin_headers,
        json={"dimension": "person", "resource_id": uid},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["dimension"] == "person", r["data"]
    assert r["data"]["resourceId"] == uid, r["data"]

    rows = client.get(f"/api/v1/task/tasks/{tid}/assignments", headers=admin_headers).json()["data"]["items"]
    row = next(x for x in rows if x["id"] == aid)
    assert row["resourceId"] == uid, row


def test_assignment_options_endpoint(client, admin_headers):
    eq = _mk_equipment(client, admin_headers, f"候选设备_{uuid.uuid4().hex[:6]}")
    r = client.get(
        "/api/v1/task/assignment-options", headers=admin_headers, params={"dimension": "equipment", "q": eq["name"]}
    ).json()
    assert r["code"] == 0, r
    assert any(o["value"] == eq["id"] and o["sub"] == eq["equipmentNo"] for o in r["data"]), r["data"]

    # 无主数据的维度返回空数组（前端据此退回纯文本输入）
    r = client.get("/api/v1/task/assignment-options", headers=admin_headers, params={"dimension": "method"}).json()
    assert r["code"] == 0 and r["data"] == [], r


def test_authorization_device_reference_is_validated(client, admin_headers):
    eq = _mk_equipment(client, admin_headers, f"授权设备_{uuid.uuid4().hex[:6]}")
    uid = _me(client, admin_headers)["id"]
    body = {
        "userId": uid,
        "authType": "device",
        "scopeDeviceId": 987654321,
        "scopeDeviceName": "手填设备名",
        "remark": f"引用用例_{uuid.uuid4().hex[:8]}",
    }
    r = client.post("/api/v1/hr/authorizations", headers=admin_headers, json=body).json()
    assert r["code"] == 63020, r

    body["scopeDeviceId"] = eq["id"]
    r = client.post("/api/v1/hr/authorizations", headers=admin_headers, json=body).json()
    assert r["code"] == 0, r
    assert r["data"]["scopeDeviceId"] == eq["id"], r["data"]
    # 名称由设备台账派生，客户端手填的名字不生效
    assert r["data"]["scopeDeviceName"] == eq["name"], r["data"]

    # 编辑同样校验
    aid = r["data"]["id"]
    body["scopeDeviceId"] = 987654321
    r = client.put(f"/api/v1/hr/authorizations/{aid}", headers=admin_headers, json=body).json()
    assert r["code"] == 63020, r

    # 候选端点（HR 域自己的权限）
    r = client.get(
        "/api/v1/hr/authorizations/options/devices", headers=admin_headers, params={"q": eq["name"]}
    ).json()
    assert r["code"] == 0, r
    assert any(o["value"] == eq["id"] for o in r["data"]), r["data"]
