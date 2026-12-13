"""集成适配的 HTTP 口径（模型中心 0.38.0）。

覆盖：

- 连接配置：`link_key` 唯一（撞号 `INTG_INVALID_STATE`）、编辑不允许改键、乐观锁、删除进回收站、
  历史任务不随连接删除而消失；
- 执行任务：新建恒为 `queued`（`status` / `attempt` 不接受入参）、**重试必然失败但失败必须留痕**
  （先 commit 再 raise）、超最大尝试次数 `INTG_INVALID_STATE`、桩执行显式带 `{"stub": true}`、
  任务**没有删除端点**；
- `/links/counts` `/jobs/counts` 静态路径不被 `/{id}` 吃掉。
"""

from __future__ import annotations

import uuid

from app.core import response as R

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/integration"


def _new_link(client, headers, key: str, **over) -> dict:
    body = {
        "linkKey": key,
        "name": f"测试连接_{key}",
        "system": "wecom",
        "direction": "outbound",
        "endpoint": "https://example.invalid/hook",
        "status": "disabled",
        "remark": "",
    }
    body.update(over)
    return client.post(f"{BASE}/links", headers=headers, json=body).json()


# ---------------- 连接配置 ----------------


def test_link_crud_soft_delete_and_unique(client, admin_headers):
    key = f"t_link_{SUF}"
    r = _new_link(client, admin_headers, key)
    assert r["code"] == 0, r
    row = r["data"]
    assert row["linkKey"] == key
    assert row["status"] == "disabled"
    # 适配器未启用 → 前端据此显示「未接通」
    assert row["adapterReady"] is False

    # 连接键唯一（撞号是配置冲突，不是「不存在」）
    r = _new_link(client, admin_headers, key)
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 方向 / 状态取值非法
    r = _new_link(client, admin_headers, f"{key}_bad", direction="sideways")
    assert r["code"] == R.INTG_INVALID_STATE, r
    r = _new_link(client, admin_headers, f"{key}_bad", status="paused")
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 编辑：连接键是任务表的软引用键，不允许改
    r = client.put(
        f"{BASE}/links/{row['id']}",
        headers=admin_headers,
        json={"linkKey": f"{key}_renamed", "name": "改名", "system": "wecom"},
    ).json()
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 乐观锁：版本对不上就拒（两个人同时改连接配置）
    r = client.put(
        f"{BASE}/links/{row['id']}",
        headers=admin_headers,
        json={"linkKey": key, "name": "改名", "system": "wecom", "version": row["version"] + 99},
    ).json()
    assert r["code"] == R.GENERIC_OPTIMISTIC_LOCK, r

    r = client.put(
        f"{BASE}/links/{row['id']}",
        headers=admin_headers,
        json={
            "linkKey": key,
            "name": "改名成功",
            "system": "wecom",
            "direction": "bidirectional",
            "endpoint": "https://example.invalid/v2",
            "status": "active",
            "remark": "联调用",
            "version": row["version"],
        },
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["name"] == "改名成功"
    assert r["data"]["direction"] == "bidirectional"
    assert r["data"]["status"] == "active"
    assert r["data"]["version"] == row["version"] + 1

    # 列表带 q 检索
    r = client.get(f"{BASE}/links", headers=admin_headers, params={"q": key}).json()
    assert r["code"] == 0 and r["data"]["total"] >= 1, r

    # 删除进回收站 → 之后取不到；同一连接键可重新登记
    r = client.delete(f"{BASE}/links/{row['id']}", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["deleted"] is True, r
    r = client.get(f"{BASE}/links/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.INTG_NOT_FOUND, r
    r = _new_link(client, admin_headers, key)
    assert r["code"] == 0, r


def test_job_survives_link_deletion(client, admin_headers):
    """历史任务不随连接删除而消失 —— 它是对外推送的执行留痕。"""
    key = f"t_keep_{SUF}"
    link = _new_link(client, admin_headers, key)["data"]
    job = client.post(
        f"{BASE}/jobs",
        headers=admin_headers,
        json={"linkKey": key, "bizType": "project", "bizNo": f"PJ-{SUF}"},
    ).json()
    assert job["code"] == 0, job
    jid = job["data"]["id"]

    assert client.delete(f"{BASE}/links/{link['id']}", headers=admin_headers).json()["code"] == 0

    r = client.get(f"{BASE}/jobs/{jid}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["linkKey"] == key


# ---------------- 执行任务 ----------------


def test_job_retry_failure_is_persisted(client, admin_headers):
    """重试必然失败（适配器未启用），但「为什么失败」必须落库。"""
    r = client.post(
        f"{BASE}/jobs",
        headers=admin_headers,
        json={
            "linkKey": "wecom",
            "direction": "outbound",
            "bizType": "work_order",
            "bizNo": f"WO-{SUF}",
            "payload": '{"no":"WO-1"}',
            "maxAttempts": 2,
            # 执行态不接受入参 —— 下面两项会被忽略
            "status": "done",
            "attempt": 9,
        },
    ).json()
    assert r["code"] == 0, r
    job = r["data"]
    assert job["status"] == "queued" and job["attempt"] == 0
    assert job["maxAttempts"] == 2
    assert job["requestedBy"] == "admin"
    assert job["lastError"] == "" and job["result"] == ""

    # 第一次重试：适配器未启用 → 90001，且失败留痕（先 commit 再 raise）
    r = client.post(f"{BASE}/jobs/{job['id']}/retry", headers=admin_headers).json()
    assert r["code"] == R.ADAPTER_NOT_CONFIGURED, r

    r = client.get(f"{BASE}/jobs/{job['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    after = r["data"]
    assert after["status"] == "failed" and after["attempt"] == 1
    assert after["lastError"], after
    assert after["finishedAt"], after

    # 第二次重试仍然失败
    r = client.post(f"{BASE}/jobs/{job['id']}/retry", headers=admin_headers).json()
    assert r["code"] == R.ADAPTER_NOT_CONFIGURED, r
    assert client.get(f"{BASE}/jobs/{job['id']}", headers=admin_headers).json()["data"]["attempt"] == 2

    # 超过最大尝试次数 → 不再重试（否则就是无限重试打对端）
    r = client.post(f"{BASE}/jobs/{job['id']}/retry", headers=admin_headers).json()
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 失败留痕进了审计
    db_audit = client.get(
        "/api/v1/admin/audit-logs", headers=admin_headers, params={"q": "integration_job_retry_failed"}
    ).json()
    assert db_audit["code"] == 0, db_audit


def test_job_unregistered_link_and_stub(client, admin_headers):
    r = client.post(
        f"{BASE}/jobs",
        headers=admin_headers,
        json={"linkKey": f"nope_{SUF}", "direction": "inbound", "bizNo": f"X-{SUF}"},
    ).json()
    assert r["code"] == 0, r
    job = r["data"]

    # 方向非法
    r = client.post(
        f"{BASE}/jobs", headers=admin_headers, json={"linkKey": "wecom", "direction": "diagonal"}
    ).json()
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 未登记的连接
    r = client.post(f"{BASE}/jobs/{job['id']}/retry", headers=admin_headers).json()
    assert r["code"] == R.ADAPTER_NOT_CONFIGURED, r

    # 桩执行：显式假成功，结果里永远留着 stub=true
    r = client.post(f"{BASE}/jobs/{job['id']}/stub", headers=admin_headers).json()
    assert r["code"] == 0, r
    done = r["data"]
    assert done["status"] == "done"
    assert '"stub": true' in done["result"]
    assert done["lastError"] == ""
    assert done["finishedAt"]

    # 重复桩执行 / 已完成任务重试都被拒
    r = client.post(f"{BASE}/jobs/{job['id']}/stub", headers=admin_headers).json()
    assert r["code"] == R.INTG_INVALID_STATE, r
    r = client.post(f"{BASE}/jobs/{job['id']}/retry", headers=admin_headers).json()
    assert r["code"] == R.INTG_INVALID_STATE, r

    # 任务没有删除端点
    r = client.delete(f"{BASE}/jobs/{job['id']}", headers=admin_headers)
    assert r.status_code == 405, r.text
    r = client.get(f"{BASE}/jobs/{job['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r


# ---------------- 静态路径 ----------------


def test_counts_are_not_eaten_by_id(client, admin_headers):
    for path, states in (
        ("/links", ("active", "disabled")),
        ("/jobs", ("queued", "running", "done", "failed")),
    ):
        r = client.get(f"{BASE}{path}/counts", headers=admin_headers).json()
        assert r["code"] == 0, (path, r)
        assert "all" in r["data"], (path, r)
        for s in states:
            assert s in r["data"], (path, s, r)

    r = client.get(f"{BASE}/jobs", headers=admin_headers, params={"q": f"WO-{SUF}"}).json()
    assert r["code"] == 0 and r["data"]["total"] >= 1, r

    r = client.get(f"{BASE}/links/99999999", headers=admin_headers).json()
    assert r["code"] == R.INTG_NOT_FOUND, r
    r = client.get(f"{BASE}/jobs/99999999", headers=admin_headers).json()
    assert r["code"] == R.INTG_NOT_FOUND, r
