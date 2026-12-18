"""库存一本账（0.26.0，HTTP）：采购出入库确认写 ast_ledger + 物资采购订单挂采购合同。

覆盖：
- 明细按「品名 + 规格」唯一匹配到存货台账 → 确认写流水、在库数量增加；
- 明细匹配不到存货 → 确认被拒（95004），不允许纸面入库而账上没货；
- 出库超过可用库存 → 95005；
- 采购侧存货下拉（不要求资产域权限）；
- 物资采购订单挂采购合同（双向只读引用）。
"""

import uuid

from conftest import uscc_no

SUF = uuid.uuid4().hex[:8]



def _mk_item(client, headers, name: str, spec: str = "", unit: str = "个", price: float | None = None) -> dict:
    r = client.post(
        "/api/v1/asset/items",
        headers=headers,
        json={
            "code": f"SL-{uuid.uuid4().hex[:8]}",
            "name": name,
            "spec": spec,
            "unit": unit,
            "unit_price": price,
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_stock_order(client, headers, order_type: str, items: list[dict]) -> dict:
    r = client.post(
        "/api/v1/procurement/stock-orders",
        headers=headers,
        json={"order_type": order_type, "items": items},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _confirm(client, headers, oid: int) -> dict:
    return client.post(f"/api/v1/procurement/stock-orders/{oid}/confirm", headers=headers).json()


def _qty(client, headers, item_id: int) -> float:
    r = client.get(f"/api/v1/asset/items/{item_id}", headers=headers).json()
    assert r["code"] == 0, r
    return float(r["data"]["qtyOnHand"])


def test_auto_match_writes_ledger(client, admin_headers):
    """不传 item_id：按（品名 + 规格）唯一匹配 → 确认写 ast_ledger，在库数量增加。"""
    name = f"sl_自动匹配_{SUF}"
    item = _mk_item(client, admin_headers, name, "M8", "个", 120)
    order = _mk_stock_order(
        client,
        admin_headers,
        "in",
        [{"item_name": name, "spec": "M8", "unit": "个", "quantity": 5, "price": 120}],
    )
    # 登记时即回填存货 id
    assert order["items"][0]["itemId"] == item["id"]
    assert order["items"][0]["itemCode"] == item["code"]

    r = _confirm(client, admin_headers, order["id"])
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r
    assert _qty(client, admin_headers, item["id"]) == 5

    ledger = client.get(
        "/api/v1/asset/ledger",
        headers=admin_headers,
        params={"filters[biz_type]": "stock_order", "filters[item_id]": item["id"]},
    ).json()["data"]
    assert ledger["total"] == 1, ledger
    row = ledger["items"][0]
    assert row["direction"] == "in" and row["bizNo"] == order["orderNo"]
    assert row["reason"] == "stock_in" and float(row["quantity"]) == 5


def test_unresolved_line_blocks_confirm(client, admin_headers):
    """明细匹配不到存货台账 → 确认被拒（95004），单据仍为已登记。"""
    order = _mk_stock_order(
        client,
        admin_headers,
        "in",
        [{"item_name": f"sl_不存在的物资_{SUF}", "spec": "X", "unit": "件", "quantity": 1}],
    )
    assert order["items"][0]["itemId"] is None
    r = _confirm(client, admin_headers, order["id"])
    assert r["code"] == 95004, r
    detail = client.get(f"/api/v1/procurement/stock-orders/{order['id']}", headers=admin_headers).json()["data"]
    assert detail["status"] == "registered"


def test_out_without_stock_rejected(client, admin_headers):
    """出库超过可用库存 → 95005，不写流水。"""
    name = f"sl_出库校验_{SUF}"
    item = _mk_item(client, admin_headers, name, "M10", "个", 50)
    order = _mk_stock_order(
        client,
        admin_headers,
        "out",
        [{"item_id": item["id"], "item_name": name, "spec": "M10", "unit": "个", "quantity": 2}],
    )
    r = _confirm(client, admin_headers, order["id"])
    assert r["code"] == 95005, r
    assert _qty(client, admin_headers, item["id"]) == 0

    # 先入库 1 件（确认后才记账），再出库 1 件 → 通过，库存归零
    in_order = _mk_stock_order(
        client, admin_headers, "in", [{"item_id": item["id"], "item_name": name, "spec": "M10", "quantity": 1}]
    )
    assert _confirm(client, admin_headers, in_order["id"])["code"] == 0
    assert _qty(client, admin_headers, item["id"]) == 1
    order2 = _mk_stock_order(
        client,
        admin_headers,
        "out",
        [{"item_id": item["id"], "item_name": name, "spec": "M10", "quantity": 1}],
    )
    assert _confirm(client, admin_headers, order2["id"])["code"] == 0
    assert _qty(client, admin_headers, item["id"]) == 0


def test_stock_item_options(client, admin_headers):
    """采购侧存货下拉：按关键词过滤，返回台账 id/编码/名称/规格。"""
    name = f"sl_下拉_{SUF}"
    item = _mk_item(client, admin_headers, name, "DN20", "只", 88)
    r = client.get("/api/v1/procurement/stock-item-options", headers=admin_headers, params={"q": name}).json()
    assert r["code"] == 0, r
    ids = [i["id"] for i in r["data"]]
    assert item["id"] in ids
    hit = next(i for i in r["data"] if i["id"] == item["id"])
    assert hit["code"] == item["code"] and hit["spec"] == "DN20" and float(hit["unitPrice"]) == 88


def test_purchase_order_links_contract(client, admin_headers):
    """物资采购订单可挂采购合同（只读引用），列表/详情/下拉三处口径一致。"""
    supplier = client.post(
        "/api/v1/crm/customers",
        headers=admin_headers,
        json={
            "name": f"sl_供应商_{SUF}",
            "partner_type": "supplier",
            "tax_no": uscc_no(SUF),
            "customer_type": "enterprise",
            "status": "enabled",
        },
    ).json()
    assert supplier["code"] == 0, supplier
    supplier_id = supplier["data"]["id"]

    contract = client.post(
        "/api/v1/procurement/contracts",
        headers=admin_headers,
        json={"name": f"sl_采购合同_{SUF}", "supplier_id": supplier_id, "amount": 1000},
    ).json()
    assert contract["code"] == 0, contract
    cid = contract["data"]["id"]

    po = client.post(
        "/api/v1/asset/purchase-orders",
        headers=admin_headers,
        json={
            "title": f"sl_物资订单_{SUF}",
            "contract_id": cid,
            "supplier_id": supplier_id,
            "items": [{"item_name": f"sl_物资_{SUF}", "quantity": 1, "price": 100}],
        },
    ).json()
    assert po["code"] == 0, po
    assert po["data"]["contractId"] == cid
    assert po["data"]["contractName"] == contract["data"]["name"]

    # 挂不存在的合同 → 10002
    bad = client.post(
        "/api/v1/asset/purchase-orders",
        headers=admin_headers,
        json={
            "title": f"sl_坏合同_{SUF}",
            "contract_id": 99999999,
            "supplier_id": supplier_id,
            "items": [{"item_name": f"sl_物资_{SUF}", "quantity": 1}],
        },
    ).json()
    assert bad["code"] == 10002, bad

    # 按合同过滤
    rows = client.get(
        "/api/v1/asset/purchase-orders", headers=admin_headers, params={"filters[contract_id]": cid}
    ).json()["data"]
    assert rows["total"] == 1 and rows["items"][0]["id"] == po["data"]["id"]

    # 合同下拉（只列已通过合同；本单合同还是草稿 → 不出现）
    opts = client.get("/api/v1/asset/purchase-orders/contract-options", headers=admin_headers).json()
    assert opts["code"] == 0, opts
    assert cid not in [o["id"] for o in opts["data"]]
