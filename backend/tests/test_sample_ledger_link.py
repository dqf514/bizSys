"""样品三台账单向收敛（0.27.0，HTTP）：任务样品 / 访客交接 → 样件台账 + 流转轨迹合并。

覆盖：
- 任务样品按 VIN 唯一匹配到样件台账 → 单向关联（样件台账不反向写）；
- 显式 prototypeId 关联；挂不存在的样件 → 10002；
- 匹配不到 → 保持未关联，轨迹只有自己的任务样品流水；
- 样件借出/归还 + 访客交接都汇入同一条流转轨迹（按时间倒序）。
"""

import uuid

SUF = uuid.uuid4().hex[:8]


def _mk_prototype(client, headers, **overrides) -> dict:
    payload = {
        "code": f"PT-{SUF}-{uuid.uuid4().hex[:4]}",
        "name": f"样件_{SUF}",
        "kind": "vehicle",
        "model": "M1",
        "vin": f"VIN{SUF}",
    }
    payload.update(overrides)
    r = client.post("/api/v1/asset/prototypes", headers=headers, json=payload).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_task(client, headers, samples: list[dict] | None = None) -> dict:
    r = client.post(
        "/api/v1/task/tasks",
        headers=headers,
        json={"task_name": f"样品任务_{SUF}", "task_type": "cfd", "items": [], "samples": samples or []},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _movements(client, headers, pid: int) -> list[dict]:
    r = client.get(f"/api/v1/asset/prototypes/{pid}/movements", headers=headers).json()
    assert r["code"] == 0, r
    return r["data"]["items"]


def test_sample_links_prototype_by_vin(client, admin_headers):
    """任务样品按 VIN 唯一匹配 → 单向关联样件台账；轨迹里能看到自己的出入库流水。"""
    proto = _mk_prototype(client, admin_headers)
    task = _mk_task(client, admin_headers, [{"name": f"样车_{SUF}", "vin": proto["vin"], "in_stock": "in"}])
    sample = task["samples"][0]
    assert sample["prototypeId"] == proto["id"]
    assert sample["prototypeCode"] == proto["code"]

    r = client.get(f"/api/v1/task/samples/{sample['id']}/movements", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["prototypeId"] == proto["id"]
    rows = r["data"]["items"]
    assert rows and rows[0]["source"] == "task_sample" and rows[0]["action"] == "in"

    # 单向：样件台账自身没有反向字段
    detail = client.get(f"/api/v1/asset/prototypes/{proto['id']}", headers=admin_headers).json()["data"]
    assert "sampleId" not in detail and "handoverId" not in detail


def test_sample_explicit_prototype_and_invalid(client, admin_headers):
    """显式 prototypeId 关联；挂不存在的样件 → 10002；匹配不到 → 保持未关联。"""
    proto = _mk_prototype(client, admin_headers, vin="", code=f"PT-EXP-{SUF}")
    task = _mk_task(client, admin_headers)
    tid = task["id"]

    r = client.post(
        f"/api/v1/task/tasks/{tid}/samples",
        headers=admin_headers,
        json={"name": f"显式_{SUF}", "vin": "", "in_stock": "in", "prototype_id": proto["id"]},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["prototypeId"] == proto["id"]

    bad = client.post(
        f"/api/v1/task/tasks/{tid}/samples",
        headers=admin_headers,
        json={"name": f"坏样件_{SUF}", "in_stock": "in", "prototype_id": 99999999},
    ).json()
    assert bad["code"] == 10002, bad

    loose = client.post(
        f"/api/v1/task/tasks/{tid}/samples",
        headers=admin_headers,
        json={"name": f"未关联_{SUF}", "vin": f"NO-MATCH-{SUF}", "in_stock": "in"},
    ).json()
    assert loose["code"] == 0, loose
    assert loose["data"]["prototypeId"] is None

    # 未关联样品的轨迹只含自己的流水
    mv = client.get(f"/api/v1/task/samples/{loose['data']['id']}/movements", headers=admin_headers).json()
    assert mv["code"] == 0, mv
    assert mv["data"]["prototypeId"] is None
    assert all(row["source"] == "task_sample" for row in mv["data"]["items"])


def test_prototype_timeline_merges_three_flows(client, admin_headers):
    """借出/归还 + 访客交接 + 任务样品流水汇入同一条样件轨迹（按时间倒序）。"""
    proto = _mk_prototype(client, admin_headers, vin=f"VIN-TL-{SUF}", code=f"PT-TL-{SUF}")

    loan = client.post(
        "/api/v1/asset/prototype-loans",
        headers=admin_headers,
        json={
            "prototype_id": proto["id"],
            "borrower_name": f"借用人_{SUF}",
            "loan_date": "2026-01-05",
            "purpose": "试验",
        },
    ).json()
    assert loan["code"] == 0, loan
    ret = client.post(
        f"/api/v1/asset/prototype-loans/{loan['data']['id']}/return",
        headers=admin_headers,
        json={"return_date": "2026-01-09"},
    ).json()
    assert ret["code"] == 0, ret

    handover = client.post(
        "/api/v1/visitor/handovers",
        headers=admin_headers,
        json={
            "sample_no": proto["code"],
            "sample_name": proto["name"],
            "barcode": f"BC{SUF}",
            "sample_type": "vehicle",
            "qty": 1,
            "handover_user_name": "访客",
            "receive_user_name": "库管",
        },
    ).json()
    assert handover["code"] == 0, handover
    assert handover["data"]["prototypeId"] == proto["id"]
    assert handover["data"]["prototypeCode"] == proto["code"]

    task = _mk_task(client, admin_headers, [{"name": f"样车_{SUF}", "vin": proto["vin"], "in_stock": "in"}])
    assert task["samples"][0]["prototypeId"] == proto["id"]

    rows = _movements(client, admin_headers, proto["id"])
    sources = {row["source"] for row in rows}
    assert sources == {"task_sample", "prototype_loan", "visitor_handover"}, rows
    actions = {(row["source"], row["action"]) for row in rows}
    assert ("prototype_loan", "borrow") in actions
    assert ("prototype_loan", "return") in actions
    assert ("visitor_handover", "handover") in actions
    assert ("task_sample", "in") in actions
    # 时间倒序
    assert rows == sorted(rows, key=lambda r: r["at"], reverse=True)

    # 交接列表可按样件过滤
    lst = client.get(
        "/api/v1/visitor/handovers",
        headers=admin_headers,
        params={"filters[prototype_id]": proto["id"]},
    ).json()
    assert lst["code"] == 0, lst
    assert lst["data"]["total"] == 1

    # 样品列表可按样件过滤
    samples = client.get(
        "/api/v1/task/samples", headers=admin_headers, params={"filters[prototype_id]": proto["id"]}
    ).json()
    assert samples["code"] == 0, samples
    assert samples["data"]["total"] == 1


def test_prototype_movements_not_found(client, admin_headers):
    r = client.get("/api/v1/asset/prototypes/99999999/movements", headers=admin_headers).json()
    assert r["code"] == 97002, r
