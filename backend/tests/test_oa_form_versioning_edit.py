"""OA 表单不停用编辑（新版本草稿）与「老数据老办法」版本隔离测试。

- 已发布模板直接 new-version 得到草稿，原 published 版本不停用、目录仍可见、仍可发起新单；
- 同 key 已有草稿时重复 new-version 幂等复用，不堆积草稿版本；
- 新版发布后：新申请走新版；在途单据 schema 快照不变；旧版本下保存的草稿仍可续填并提交（按原版本字段与流程）。
"""

import uuid

import pytest

BASE = "/api/v1/oa"

FIELDS_V1 = [
    {"key": "reason", "label": "事由", "type": "textarea", "required": True, "maxlength": 200},
    {"key": "amount", "label": "金额", "type": "money", "required": True, "exposeVariable": True},
]

GOOD_V1 = {"reason": "v1 老版本申请事由", "amount": 66.5}


@pytest.fixture(autouse=True)
def _ensure_oa_flow_on(client, admin_headers):
    yield
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"flows": [{"bizType": "oa", "enabled": True}]},
    ).json()
    assert r["code"] == 0, r


def _seeded_flow_id(client, admin_headers, code):
    defs = client.get(f"{BASE}/admin/flow-defs", headers=admin_headers).json()["data"]
    return next(d["id"] for d in defs if d["code"] == code)


def _catalog_form_ids(client, admin_headers):
    cat = client.get(f"{BASE}/catalog", headers=admin_headers).json()["data"]
    return {f["id"]: f for g in cat for f in g["forms"]}


def test_edit_published_without_disable_and_isolation(client, admin_headers, manager_headers):
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    key = f"ut_editpub_{uuid.uuid4().hex[:8]}"
    fid = client.post(
        f"{BASE}/admin/forms",
        headers=admin_headers,
        json={"key": key, "name": "差旅补贴v1", "category": "other", "fields": FIELDS_V1, "flowDefinitionId": flow_id},
    ).json()["data"]["id"]
    assert client.post(f"{BASE}/admin/forms/{fid}/publish", headers=admin_headers).json()["code"] == 0

    # 发起一单在途单据（v1）
    inst1 = client.post(
        f"{BASE}/instances", headers=manager_headers, json={"formId": fid, "data": GOOD_V1}
    ).json()["data"]
    assert inst1["formVersion"] == 1

    # 不停用直接建 v2 草稿
    v2 = client.post(f"{BASE}/admin/forms/{fid}/new-version", headers=admin_headers).json()["data"]
    assert v2["status"] == "draft" and v2["formVersion"] == 2

    # 幂等：再次请求 new-version（模拟反复点「编辑」）复用同一个草稿，不产生 v3
    v2_again = client.post(f"{BASE}/admin/forms/{fid}/new-version", headers=admin_headers).json()["data"]
    assert v2_again["id"] == v2["id"]
    all_forms = client.get(f"{BASE}/admin/forms", headers=admin_headers).json()["data"]
    key_rows = [f for f in all_forms if f["key"] == key]
    assert len(key_rows) == 2

    # 原发布版未被停用，仍在目录可发起；直接 PUT 已发布行仍被拒绝（防原地改线上模板）
    cat = _catalog_form_ids(client, admin_headers)
    assert fid in cat and v2["id"] not in cat
    assert client.put(
        f"{BASE}/admin/forms/{fid}",
        headers=admin_headers,
        json={"key": key, "name": "非法直改", "category": "other", "fields": FIELDS_V1, "flowDefinitionId": flow_id},
    ).json()["code"] == 62005

    # 编辑草稿 v2（改名 + 新增必填字段），保存不影响线上
    fields_v2 = FIELDS_V1 + [{"key": "city", "label": "城市", "type": "text", "required": True}]
    upd = client.put(
        f"{BASE}/admin/forms/{v2['id']}",
        headers=admin_headers,
        json={"key": key, "name": "差旅补贴v2", "category": "other", "fields": fields_v2, "flowDefinitionId": flow_id},
    ).json()
    assert upd["code"] == 0, upd
    # v1 继续能发起（线上未停用）
    inst_before = client.post(
        f"{BASE}/instances", headers=manager_headers, json={"formId": fid, "data": GOOD_V1}
    ).json()["data"]
    assert inst_before["formId"] == fid and inst_before["formVersion"] == 1

    # 发布 v2 → v1 自动停用，目录切到 v2
    p2 = client.post(f"{BASE}/admin/forms/{v2['id']}/publish", headers=admin_headers).json()
    assert p2["code"] == 0, p2
    cat_after = _catalog_form_ids(client, admin_headers)
    assert fid not in cat_after and v2["id"] in cat_after
    # 旧版不能直接发起新申请
    old_apply = client.post(
        f"{BASE}/instances", headers=manager_headers, json={"formId": fid, "data": GOOD_V1}
    ).json()
    assert old_apply["code"] == 62001
    # 新申请走 v2（缺新必填字段 city 报参数错误，带齐则成功且 formVersion=2）
    inst_v2 = client.post(
        f"{BASE}/instances",
        headers=manager_headers,
        json={"formId": v2["id"], "data": {**GOOD_V1, "city": "合肥"}},
    ).json()["data"]
    assert inst_v2["formVersion"] == 2 and inst_v2["formId"] == v2["id"]

    # 在途老单据详情仍是 v1 的 schema 快照（没有 city 字段）
    detail_old = client.get(f"{BASE}/instances/{inst1['id']}", headers=admin_headers).json()["data"]
    assert detail_old["formVersion"] == 1 and detail_old["formName"] == "差旅补贴v1"
    assert [f["key"] for f in detail_old["schema"]["fields"]] == ["reason", "amount"]


def test_old_version_draft_still_editable_and_submittable(client, admin_headers, manager_headers):
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    key = f"ut_olddraft_{uuid.uuid4().hex[:8]}"
    fid = client.post(
        f"{BASE}/admin/forms",
        headers=admin_headers,
        json={"key": key, "name": "旧版草稿v1", "category": "other", "fields": FIELDS_V1, "flowDefinitionId": flow_id},
    ).json()["data"]["id"]
    assert client.post(f"{BASE}/admin/forms/{fid}/publish", headers=admin_headers).json()["code"] == 0

    # 在 v1 上保存服务端草稿（故意缺 amount 必填项，留待续填）
    draft = client.post(
        f"{BASE}/instances/draft",
        headers=manager_headers,
        json={"formId": fid, "data": {"reason": "先存草稿"}},
    ).json()["data"]

    # 发布 v2（模板改版：新增字段 label/字段集变化）
    v2 = client.post(f"{BASE}/admin/forms/{fid}/new-version", headers=admin_headers).json()["data"]
    fields_v2 = FIELDS_V1 + [{"key": "note2", "label": "补充说明", "type": "text", "required": True}]
    client.put(
        f"{BASE}/admin/forms/{v2['id']}",
        headers=admin_headers,
        json={"key": key, "name": "新版v2", "category": "other", "fields": fields_v2, "flowDefinitionId": flow_id},
    )
    assert client.post(f"{BASE}/admin/forms/{v2['id']}/publish", headers=admin_headers).json()["code"] == 0

    # 1) 续填保存旧草稿：仍成功，且 schema 快照保持 v1（不被覆盖成 v2 字段）
    saved = client.post(
        f"{BASE}/instances/draft",
        headers=manager_headers,
        json={"id": draft["id"], "formId": fid, "data": {**GOOD_V1, "note2": "不应要求此字段"}},
    ).json()
    assert saved["code"] == 0, saved
    d_old = client.get(f"{BASE}/instances/{draft['id']}", headers=manager_headers).json()["data"]
    assert d_old["formVersion"] == 1 and d_old["formId"] == fid
    assert [f["key"] for f in d_old["schema"]["fields"]] == ["reason", "amount"]

    # 2) 提交旧草稿：按 v1 版本与 v1 绑定流程成功提交
    sub = client.post(f"{BASE}/instances/{draft['id']}/submit-draft", headers=manager_headers).json()
    assert sub["code"] == 0, sub
    assert sub["data"]["formVersion"] == 1 and sub["data"]["status"] == "running"

    # 对照：直接按 v1 模板 id 新建申请被拒绝（只有存量草稿豁免）
    assert client.post(
        f"{BASE}/instances", headers=manager_headers, json={"formId": fid, "data": GOOD_V1}
    ).json()["code"] == 62001
