"""OA 服务端草稿（FB202612150008 #8③）。

此前「保存草稿」只写 localStorage：/oa/my 看不到、换设备/清缓存即丢。
现在草稿与正式单据同表（`oa_instance.status='draft'`）：

- `POST /oa/instances/draft`：保存/更新草稿（**不校验必填**、不发起流程、不绑附件）；
- `POST /oa/instances/{id}/submit-draft`：完整校验后原地转正（走流程或直通）；
- `DELETE /oa/instances/{id}`：仅本人草稿，走回收站；
- `GET /oa/instances/my/counts`：draft 计数；「我的申请」草稿页签可见。

权限口径：草稿只能本人提交/删除（越权 403）；直连复用 test_oa 的表单构造助手。
"""

import pytest
from test_oa import BASE, GOOD_DATA, _create_form, _uniq

BASE_URL = "/api/v1"


@pytest.fixture(autouse=True)
def _restore_oa_flow_switch(client, admin_headers):
    """_create_form 会按 flow_id 切换 OA 总开关，用毕恢复启用，避免污染后续模块。"""
    yield
    r = client.put(
        f"{BASE_URL}/admin/automation",
        headers=admin_headers,
        json={"flows": [{"bizType": "oa", "enabled": True}]},
    ).json()
    assert r["code"] == 0, r


def _save_draft(client, headers, form_id, data, draft_id=None):
    return client.post(
        f"{BASE}/instances/draft",
        headers=headers,
        json={"formId": form_id, "data": data, "id": draft_id},
    ).json()


def _submit_draft(client, headers, draft_id):
    return client.post(f"{BASE}/instances/{draft_id}/submit-draft", headers=headers).json()


def _my_list(client, headers, status=""):
    r = client.get(f"{BASE}/instances/my", headers=headers, params={"status": status}).json()
    assert r["code"] == 0, r
    return r["data"]


def test_draft_lifecycle(client, admin_headers):
    """保存（不校验必填）→ 我的申请可见 → 更新 → 提交（校验拦截 → 补全后直通转正）→ 删除。"""
    fid = _create_form(client, admin_headers, _uniq("ut_draft_"), flow_id=None)  # 开关关 → 直通口径

    # 1. 半成品草稿：必填缺失也能保存
    r = _save_draft(client, admin_headers, fid, {"reason": "只写了一半"})
    assert r["code"] == 0, r
    draft = r["data"]
    assert draft["status"] == "draft" and draft["displayNo"]
    did = draft["id"]

    # 2. 我的申请（草稿页签）可见 + counts
    items = _my_list(client, admin_headers, status="draft")["items"]
    assert any(i["id"] == did for i in items)
    counts = client.get(f"{BASE}/instances/my/counts", headers=admin_headers).json()["data"]
    assert counts["draft"] >= 1

    # 3. 更新同一行（不新开单）
    r = _save_draft(client, admin_headers, fid, {"reason": "改了一版", "kind": "A"}, draft_id=did)
    assert r["code"] == 0 and r["data"]["id"] == did, r

    # 4. 提交：必填缺失 → 校验拒绝（草稿仍为 draft）
    r = _submit_draft(client, admin_headers, did)
    assert r["code"] != 0, r
    assert _my_list(client, admin_headers, status="draft")["total"] >= 1

    # 5. 补全后提交 → 直通转正（开关关 → approved）
    r = _save_draft(client, admin_headers, fid, GOOD_DATA, draft_id=did)
    assert r["code"] == 0, r
    r = _submit_draft(client, admin_headers, did)
    assert r["code"] == 0 and r["data"]["status"] == "approved", r
    assert r["data"]["finishedAt"], "直通单应有办结时间"
    # 转正后不再是草稿
    assert not any(i["id"] == did for i in _my_list(client, admin_headers, status="draft")["items"])

    # 6. 删除另一条草稿 → 回收站（列表消失）
    r2 = _save_draft(client, admin_headers, fid, {"reason": "删我"})
    did2 = r2["data"]["id"]
    d = client.delete(f"{BASE}/instances/{did2}", headers=admin_headers).json()
    assert d["code"] == 0, d
    assert not any(i["id"] == did2 for i in _my_list(client, admin_headers, status="draft")["items"])


def test_draft_only_owner(client, admin_headers, manager_headers):
    """草稿只能本人提交/删除；他人越权 403，且看不到对方草稿。"""
    fid = _create_form(client, admin_headers, _uniq("ut_draft_own_"), flow_id=None)
    r = _save_draft(client, admin_headers, fid, {"reason": "admin 的草稿"})
    assert r["code"] == 0, r
    did = r["data"]["id"]

    # manager 的「我的申请」里没有这条
    assert not any(i["id"] == did for i in _my_list(client, manager_headers, status="draft")["items"])
    # 越权提交 / 删除 → 403
    r = _submit_draft(client, manager_headers, did)
    assert r["code"] != 0 and r.get("message"), r
    r = client.delete(f"{BASE}/instances/{did}", headers=manager_headers).json()
    assert r["code"] != 0, r

    # 非草稿状态不可再更新：先补全数据转正，再拿已转正的单 id 去更新 → 拒绝
    r = _save_draft(client, admin_headers, fid, GOOD_DATA, draft_id=did)
    assert r["code"] == 0, r
    s = _submit_draft(client, admin_headers, did)
    assert s["code"] == 0, s
    r = _save_draft(client, admin_headers, fid, GOOD_DATA, draft_id=did)
    assert r["code"] != 0, r


def test_draft_rejects_invalid_kind(client, admin_headers):
    """草稿保存也走表单发布/可见范围闸门：不存在的表单 → 拒绝。"""
    r = _save_draft(client, admin_headers, 999_999_999, {"reason": "x"})
    assert r["code"] != 0, r


def test_money_must_be_positive(client, admin_headers):
    """FB202612150018 #18②：0 / 负金额提交被拒（此前前端 min=0 静默钳位后 0 照收）。"""
    fid = _create_form(client, admin_headers, _uniq("ut_money_"), flow_id=None)

    # 草稿不校验（半成品也能存），提交时才拦
    r = _save_draft(client, admin_headers, fid, {"reason": "报销", "amount": 0, "kind": "A"})
    assert r["code"] == 0, r
    did = r["data"]["id"]
    r = _submit_draft(client, admin_headers, did)
    assert r["code"] != 0 and "大于 0" in (r.get("message") or ""), r

    r = _save_draft(client, admin_headers, fid, {"reason": "报销", "amount": -500, "kind": "A"}, draft_id=did)
    assert r["code"] == 0, r
    r = _submit_draft(client, admin_headers, did)
    assert r["code"] != 0 and "大于 0" in (r.get("message") or ""), r

    # 正数放行
    r = _save_draft(client, admin_headers, fid, dict(GOOD_DATA), draft_id=did)
    assert r["code"] == 0, r
    r = _submit_draft(client, admin_headers, did)
    assert r["code"] == 0 and r["data"]["status"] == "approved", r
