"""OA 模块：表单 CRUD/发布校验、发起（引擎 + 变量注入 / 直通）、我的申请、与我相关、统计、异常干预、权限。"""

import uuid

import pytest

BASE = "/api/v1/oa"
APPROVAL = "/api/v1/approval"


def _related(client, headers, tab):
    """原 OA「与我相关」端点已下线：改走流程中心 + bizType=oa（同一份审批待办）。"""
    r = client.get(f"{APPROVAL}/tasks", headers=headers, params={"tab": tab, "bizType": "oa"})
    assert r.status_code == 200, r.text[:200]
    return r.json()["data"]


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


FIELDS = [
    {"key": "reason", "label": "事由", "type": "textarea", "required": True, "maxlength": 200},
    {"key": "amount", "label": "金额", "type": "money", "required": True, "exposeVariable": True},
    {"key": "kind", "label": "类别", "type": "select", "required": True, "options": ["A", "B"]},
]


def _create_form(client, admin_headers, key, fields=FIELDS, flow_id=None, publish=True):
    # 2657cce 起：表单未绑定流程且 OA 总开关启用时，apply 被 require_manual 拦截（70005）。
    # 未绑表单要直通，须先停用 OA 流程开关（上游文档给的恢复路径）；绑流程则须启用开关。
    r0 = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"flows": [{"bizType": "oa", "enabled": flow_id is not None}]},
    ).json()
    assert r0["code"] == 0, r0
    r = client.post(
        f"{BASE}/admin/forms",
        headers=admin_headers,
        json={"key": key, "name": f"表单{key}", "category": "other", "fields": fields, "flowDefinitionId": flow_id},
    ).json()
    assert r["code"] == 0, r
    fid = r["data"]["id"]
    if publish:
        p = client.post(f"{BASE}/admin/forms/{fid}/publish", headers=admin_headers).json()
        assert p["code"] == 0, p
    return fid


def _apply(client, headers, form_id, data):
    return client.post(f"{BASE}/instances", headers=headers, json={"formId": form_id, "data": data}).json()


def _seeded_flow_id(client, admin_headers, code):
    defs = client.get(f"{BASE}/admin/flow-defs", headers=admin_headers).json()["data"]
    return next(d["id"] for d in defs if d["code"] == code)


GOOD_DATA = {"reason": "测试事由", "amount": 88.5, "kind": "A"}


# ---------------- 表单设计 CRUD / 发布 ----------------


def test_form_crud_publish(client, admin_headers):
    key = _uniq("ut_form_")
    # 草稿不出现在目录
    fid = _create_form(client, admin_headers, key, publish=False)
    cat = client.get(f"{BASE}/catalog", headers=admin_headers).json()["data"]
    assert all(f["id"] != fid for g in cat for f in g["forms"])

    # 更新草稿 + 发布 → 目录可见
    body = {"key": key, "name": "改名表单", "category": "leave", "fields": FIELDS, "flowDefinitionId": None}
    r = client.put(f"{BASE}/admin/forms/{fid}", headers=admin_headers, json=body).json()
    assert r["code"] == 0 and r["data"]["name"] == "改名表单"
    p = client.post(f"{BASE}/admin/forms/{fid}/publish", headers=admin_headers).json()
    assert p["code"] == 0 and p["data"]["status"] == "published"
    cat = client.get(f"{BASE}/catalog", headers=admin_headers).json()["data"]
    assert any(f["id"] == fid for g in cat for f in g["forms"])

    # 已发布不可编辑（需新建版本）
    r = client.put(f"{BASE}/admin/forms/{fid}", headers=admin_headers, json=body).json()
    assert r["code"] == 62005
    # 同 key+version 冲突
    dup = client.post(
        f"{BASE}/admin/forms", headers=admin_headers, json={"key": key, "name": "x", "fields": FIELDS}
    ).json()
    assert dup["code"] == 62004
    # 新版本 v2 草稿 → 发布后 v1 自动停用
    v2 = client.post(f"{BASE}/admin/forms/{fid}/new-version", headers=admin_headers).json()["data"]
    assert v2["formVersion"] == 2 and v2["status"] == "draft"
    p2 = client.post(f"{BASE}/admin/forms/{v2['id']}/publish", headers=admin_headers).json()
    assert p2["code"] == 0
    forms = client.get(f"{BASE}/admin/forms", headers=admin_headers).json()["data"]
    v1 = next(f for f in forms if f["id"] == fid)
    assert v1["status"] == "disabled"
    # 已发布不可删除
    d = client.delete(f"{BASE}/admin/forms/{v2['id']}", headers=admin_headers).json()
    assert d["code"] == 62005


def test_catalog_exposes_flow_definition_code(client, admin_headers):
    """FB202612150018 #18①：目录附绑定流程 code（申请页审批链预览用）；未绑定 = 空串。"""
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    bound = _create_form(client, admin_headers, _uniq("ut_cat_bound_"), flow_id=flow_id)
    unbound = _create_form(client, admin_headers, _uniq("ut_cat_unbound_"), flow_id=None)
    cat = client.get(f"{BASE}/catalog", headers=admin_headers).json()["data"]
    forms = {f["id"]: f for g in cat for f in g["forms"]}
    assert forms[bound]["flowDefinitionCode"] == "oa_leave_approve"
    assert forms[unbound]["flowDefinitionCode"] == ""


def test_form_delete_recreate_repeatable(client, admin_headers):
    # 同 key 草稿 删除→重建→再删除 可重复（软删写行 id，不与历史软删行撞唯一键）
    key = _uniq("ut_del_")
    fid1 = _create_form(client, admin_headers, key, publish=False)
    assert client.delete(f"{BASE}/admin/forms/{fid1}", headers=admin_headers).json()["code"] == 0
    fid2 = _create_form(client, admin_headers, key, publish=False)
    assert fid2 != fid1
    assert client.delete(f"{BASE}/admin/forms/{fid2}", headers=admin_headers).json()["code"] == 0
    # 删除后目录/列表均不可见
    forms = client.get(f"{BASE}/admin/forms", headers=admin_headers).json()["data"]
    assert all(f["id"] not in (fid1, fid2) for f in forms)


def test_publish_schema_validation(client, admin_headers):
    # select 无选项 → 62002；暴露变量类型非法 → 62002
    fid = _create_form(
        client, admin_headers, _uniq("ut_bad_"), fields=[{"key": "k", "label": "k", "type": "select"}], publish=False
    )
    p = client.post(f"{BASE}/admin/forms/{fid}/publish", headers=admin_headers).json()
    assert p["code"] == 62002
    fid2 = _create_form(
        client,
        admin_headers,
        _uniq("ut_bad_"),
        fields=[{"key": "f", "label": "附件", "type": "file", "exposeVariable": True}],
        publish=False,
    )
    assert client.post(f"{BASE}/admin/forms/{fid2}/publish", headers=admin_headers).json()["code"] == 62002
    # 绑定非 oa 流程定义 → 62002
    contract_flow = _seeded_flow_id(client, admin_headers, "contract_approve")
    fid3 = _create_form(client, admin_headers, _uniq("ut_bad_"), flow_id=contract_flow, publish=False)
    assert client.post(f"{BASE}/admin/forms/{fid3}/publish", headers=admin_headers).json()["code"] == 62002


# ---------------- 发起：校验 / 引擎 / 直通 ----------------


def test_apply_data_validation(client, admin_headers, manager_headers):
    fid = _create_form(client, admin_headers, _uniq("ut_val_"))
    # 草稿/未发布不可发起
    draft_id = _create_form(client, admin_headers, _uniq("ut_val_"), publish=False)
    assert _apply(client, manager_headers, draft_id, GOOD_DATA)["code"] == 62001
    # 必填缺失 / 选项非法 / 金额非数字
    assert _apply(client, manager_headers, fid, {"amount": 1, "kind": "A"})["code"] == 62003
    assert _apply(client, manager_headers, fid, {"reason": "x", "amount": 1, "kind": "ZZ"})["code"] == 62003
    assert _apply(client, manager_headers, fid, {"reason": "x", "amount": "abc", "kind": "A"})["code"] == 62003


def test_apply_flow_variables_and_approve(client, admin_headers, manager_headers, leader_headers):
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    fid = _create_form(client, admin_headers, _uniq("ut_flow_"), flow_id=flow_id)
    # 申请人 admin（D04 普通成员）：DEPT_LEADER → manager1（D04 负责人），PARENT_DEPT_LEADER → leader1（D00）
    r = _apply(client, admin_headers, fid, GOOD_DATA)
    assert r["code"] == 0, r
    inst = r["data"]
    assert inst["displayNo"].startswith("OA") and inst["status"] == "running"
    flow_inst_id = inst["flowInstanceId"]
    assert flow_inst_id > 0

    # 暴露字段注入流程变量
    snap = client.get(f"/api/v1/approval/instances/{flow_inst_id}", headers=manager_headers).json()["data"]
    assert snap["variables"]["amount"] == 88.5 and "kind" not in snap["variables"]

    # 与我相关：manager1 待办可见（仅 oa 业务）
    todo = _related(client, manager_headers, "todo")
    hit = [t for t in todo["items"] if t["instanceId"] == flow_inst_id]
    assert hit and hit[0]["bizType"] == "oa"

    # 两级审批走完 → OA 状态回写 approved
    client.post(f"/api/v1/approval/tasks/{hit[0]['id']}/approve", headers=manager_headers, json={"comment": "同意"})
    todo2 = _related(client, leader_headers, "todo")
    hit2 = [t for t in todo2["items"] if t["instanceId"] == flow_inst_id]
    assert hit2
    client.post(f"/api/v1/approval/tasks/{hit2[0]['id']}/approve", headers=leader_headers, json={"comment": "同意"})
    detail = client.get(f"{BASE}/instances/{inst['id']}", headers=manager_headers).json()["data"]
    assert detail["status"] == "approved"
    assert detail["formData"]["reason"] == "测试事由"
    assert any(x["action"] == "start" for x in detail["timeline"])
    # 已办页签
    done = _related(client, leader_headers, "done")
    assert any(t["instanceId"] == flow_inst_id for t in done["items"])


def test_apply_direct_pass(client, admin_headers, manager_headers):
    fid = _create_form(client, admin_headers, _uniq("ut_direct_"))  # 未绑定流程 → 直通
    r = _apply(client, manager_headers, fid, GOOD_DATA)
    assert r["code"] == 0
    assert r["data"]["status"] == "approved" and r["data"]["flowInstanceId"] == 0


def test_my_instances_filter(client, admin_headers, manager_headers, leader_headers):
    fid = _create_form(client, admin_headers, _uniq("ut_my_"))
    r = _apply(client, manager_headers, fid, GOOD_DATA)
    assert r["code"] == 0
    mine = client.get(f"{BASE}/instances/my", headers=manager_headers).json()["data"]
    assert any(i["id"] == r["data"]["id"] for i in mine["items"])
    approved = client.get(
        f"{BASE}/instances/my", headers=manager_headers, params={"status": "approved"}
    ).json()["data"]
    assert all(i["status"] == "approved" for i in approved["items"])
    # 他人不可见我的单据详情（无关联）
    other = client.get(f"{BASE}/instances/{r['data']['id']}", headers=leader_headers)
    assert other.status_code == 403


def test_withdraw(client, admin_headers, manager_headers):
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    fid = _create_form(client, admin_headers, _uniq("ut_wd_"), flow_id=flow_id)
    applied = _apply(client, manager_headers, fid, GOOD_DATA)
    assert applied["code"] == 0, applied  # 发起失败时给出具体错误码（而不是 NoneType 下标错）
    inst = applied["data"]
    r = client.post(f"{BASE}/instances/{inst['id']}/withdraw", headers=manager_headers).json()
    assert r["code"] == 0
    detail = client.get(f"{BASE}/instances/{inst['id']}", headers=manager_headers).json()["data"]
    assert detail["status"] == "withdrawn"


# ---------------- 统计 ----------------


def test_stats_and_permission(client, admin_headers, manager_headers):
    # 用户侧 GET /oa/stats（oa:stats:view）已随 OaStats 菜单下线 —— OA 统计只剩管理侧一个入口
    assert client.get(f"{BASE}/stats", headers=admin_headers).status_code == 404
    r = client.get(f"{BASE}/admin/stats", headers=admin_headers).json()
    assert r["code"] == 0
    data = r["data"]
    assert data["total"] >= 1 and len(data["trend"]) == 6
    assert sum(data["byStatus"].values()) == data["total"]
    assert "backlog" in data  # 管理员版含各模板积压
    # manager1 无 oa:admin:stats
    assert client.get(f"{BASE}/admin/stats", headers=manager_headers).status_code == 403


# ---------------- 异常流程干预 ----------------


def _apply_running(client, admin_headers, manager_headers, prefix):
    flow_id = _seeded_flow_id(client, admin_headers, "oa_leave_approve")
    fid = _create_form(client, admin_headers, _uniq(prefix), flow_id=flow_id)
    # 申请人 admin：组织节点解析 DEPT_LEADER=manager1 → PARENT_DEPT_LEADER=leader1
    return _apply(client, admin_headers, fid, GOOD_DATA)["data"]


def test_admin_terminate(client, admin_headers, manager_headers):
    inst = _apply_running(client, admin_headers, manager_headers, "ut_term_")
    r = client.post(
        f"{BASE}/admin/instances/{inst['id']}/terminate", headers=admin_headers, json={"comment": "重复申请"}
    ).json()
    assert r["code"] == 0 and r["data"]["status"] == "terminated"
    detail = client.get(f"{BASE}/instances/{inst['id']}", headers=manager_headers).json()["data"]
    assert detail["status"] == "terminated"
    assert any(x["action"] == "terminate" for x in detail["timeline"])
    # 直通单不可干预
    direct = _apply(client, manager_headers, _create_form(client, admin_headers, _uniq("ut_term_")), GOOD_DATA)["data"]
    assert (
        client.post(f"{BASE}/admin/instances/{direct['id']}/terminate", headers=admin_headers, json={}).json()["code"]
        == 62005
    )


def test_admin_reassign(client, admin_headers, manager_headers, leader_headers):
    inst = _apply_running(client, admin_headers, manager_headers, "ut_reas_")
    todo = _related(client, manager_headers, "todo")
    task = next(t for t in todo["items"] if t["instanceId"] == inst["flowInstanceId"])
    users = client.get("/api/v1/admin/users", headers=admin_headers, params={"q": "leader1"}).json()["data"]
    leader_id = next(u["id"] for u in users["items"] if u["username"] == "leader1")
    r = client.post(
        f"{BASE}/admin/instances/{inst['id']}/reassign",
        headers=admin_headers,
        json={"taskId": task["id"], "toUserId": leader_id, "comment": "负责人休假"},
    ).json()
    assert r["code"] == 0, r
    # leader1 收到待办，manager1 该任务已转办
    todo2 = _related(client, leader_headers, "todo")
    assert any(t["instanceId"] == inst["flowInstanceId"] for t in todo2["items"])


def test_admin_restart_after_reject(client, admin_headers, manager_headers, leader_headers):
    inst = _apply_running(client, admin_headers, manager_headers, "ut_rst_")
    todo = _related(client, manager_headers, "todo")
    task = next(t for t in todo["items"] if t["instanceId"] == inst["flowInstanceId"])
    r = client.post(
        f"/api/v1/approval/tasks/{task['id']}/reject", headers=manager_headers, json={"comment": "材料不全"}
    ).json()
    assert r["code"] == 0
    detail = client.get(f"{BASE}/instances/{inst['id']}", headers=manager_headers).json()["data"]
    assert detail["status"] == "rejected"
    # 退回到节点 1 重建待办
    rr = client.post(
        f"{BASE}/admin/instances/{inst['id']}/restart", headers=admin_headers, json={"seq": 1, "comment": "补充后重审"}
    ).json()
    assert rr["code"] == 0 and rr["data"]["status"] == "running"
    detail = client.get(f"{BASE}/instances/{inst['id']}", headers=manager_headers).json()["data"]
    assert detail["status"] == "running"
    assert any(x["action"] == "restart" for x in detail["timeline"])
    todo2 = _related(client, manager_headers, "todo")
    assert any(t["instanceId"] == inst["flowInstanceId"] for t in todo2["items"])
    # 目标节点非法
    bad = client.post(
        f"{BASE}/admin/instances/{inst['id']}/restart", headers=admin_headers, json={"seq": 99}
    ).json()
    assert bad["code"] == 10001


def test_admin_instances_search_and_perm(client, admin_headers, manager_headers):
    inst = _apply_running(client, admin_headers, manager_headers, "ut_sch_")
    r = client.get(f"{BASE}/admin/instances", headers=admin_headers, params={"keyword": inst["displayNo"]}).json()
    assert r["code"] == 0 and any(i["id"] == inst["id"] for i in r["data"]["items"])
    r2 = client.get(f"{BASE}/admin/instances", headers=admin_headers, params={"status": "running"}).json()["data"]
    assert all(i["status"] == "running" for i in r2["items"])
    # 权限拦截：manager1 无 oa:admin:*
    assert client.get(f"{BASE}/admin/forms", headers=manager_headers).status_code == 403
    assert client.get(f"{BASE}/admin/instances", headers=manager_headers).status_code == 403
    assert client.post(f"{BASE}/admin/forms", headers=manager_headers, json={}).status_code == 403
