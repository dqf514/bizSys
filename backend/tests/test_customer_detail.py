"""客户详情 + 汇总（GET /crm/customers/{id}），联系人字段与下拉扩展字段。"""

import uuid

from conftest import uscc_no


def test_customer_detail_summary(client, admin_headers):
    headers = admin_headers
    suf = uuid.uuid4().hex[:8]

    # 创建客户（含联系人），响应带回联系人字段
    r = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={
            "name": f"详情客户_{suf}",
            "tax_no": uscc_no(suf),
            "pay_org": f"付款单位_{suf}",
            "contact_person": "张三",
            "contact_phone": "13800000000",
            "status": "enabled",
        },
    ).json()
    assert r["code"] == 0, r
    cid = r["data"]["id"]
    assert r["data"]["contactPerson"] == "张三" and r["data"]["contactPhone"] == "13800000000"

    # 更新联系人
    r = client.put(
        f"/api/v1/crm/customers/{cid}",
        headers=headers,
        json={"name": f"详情客户_{suf}", "tax_no": uscc_no(suf), "pay_org": f"付款单位_{suf}",
              "contact_person": "李四", "contact_phone": "13900000000", "status": "enabled"},
    ).json()
    assert r["code"] == 0 and r["data"]["contactPerson"] == "李四", r

    # 下拉扩展字段：payOrg/taxNo/contactPerson/contactPhone（id/label/sub 不变）
    opts = client.get("/api/v1/crm/customers/options", headers=headers, params={"q": f"详情客户_{suf}"}).json()["data"]
    opt = next(o for o in opts if o["id"] == cid)
    assert opt["label"] == f"详情客户_{suf}" and opt["sub"]
    assert opt["payOrg"] == f"付款单位_{suf}" and opt["taxNo"] == uscc_no(suf)
    assert opt["contactPerson"] == "李四" and opt["contactPhone"] == "13900000000"

    # 一份草稿合同 → contractCount/contractTotal
    r = client.post(
        "/api/v1/contract/contracts",
        headers=headers,
        json={"name": f"详情合同_{suf}", "customer_id": cid, "amount": 5000,
              "contact_person": "王五", "contact_phone": "13700000000"},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["contactPerson"] == "王五" and r["data"]["contactPhone"] == "13700000000"

    # 详情 + 汇总
    d = client.get(f"/api/v1/crm/customers/{cid}", headers=headers).json()["data"]
    assert d["id"] == cid and d["contactPerson"] == "李四"
    s = d["summary"]
    assert s["contractCount"] == 1 and s["contractTotal"] == 5000.0
    assert s["taskCount"] == 0 and s["settledTotal"] == 0.0 and s["paidTotal"] == 0.0

    # 不存在 → 10002
    assert client.get("/api/v1/crm/customers/99999999", headers=headers).json()["code"] == 10002


def test_customer_tax_no_validation(client, admin_headers):
    """税号格式校验（FB202612170001 §四.4）：默认 18 位统一社会信用代码；「旧证」开关跳过。"""
    headers = admin_headers
    suf = uuid.uuid4().hex[:8]

    # 非法格式（16 位旧假值）→ 10001（RequestValidationError → GENERIC_PARAM 信封）
    r = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={"name": f"税号非法_{suf}", "tax_no": f"913401XX{suf}"},
    ).json()
    assert r["code"] == 10001, r

    # 旧证开关 → 跳过格式校验（放行留人工审核），出参回显 taxLegacy
    r = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={"name": f"税号旧证_{suf}", "tax_no": f"913401XX{suf}", "tax_legacy": True},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["taxLegacy"] is True

    # 合法 18 位统一社会信用代码 → 通过，taxLegacy 默认 False
    r = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={"name": f"税号合法_{suf}", "tax_no": uscc_no(suf)},
    ).json()
    assert r["code"] == 0 and r["data"]["taxLegacy"] is False, r

    # 旧证客户更新（改回合法税号 + 取消旧证）→ 校验通过
    r = client.put(
        f"/api/v1/crm/customers/{r['data']['id']}",
        headers=headers,
        json={"name": f"税号合法_{suf}", "tax_no": uscc_no(suf), "tax_legacy": False},
    ).json()
    assert r["code"] == 0 and r["data"]["taxLegacy"] is False, r
