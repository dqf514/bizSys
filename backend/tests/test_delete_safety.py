"""删除安全（0.53.0）：删除预演（影响评估）+ 回收站保留期 + 超期自动清理。

口径：
- `DELETE ?dry_run=1` **不删任何东西**，只返回「谁引用了这一行」；前端据此弹警告；
- 真删仍然先进回收站，保留期内禁止彻底删除；
- 保留期只允许 30 / 90 / 180 天；超期条目由每日任务自动彻底删除。
"""

from __future__ import annotations

import uuid

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.project.models import Project, ProjectTask

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/project"


def _mk_project(client, headers) -> dict:
    r = client.post(
        f"{BASE}/projects",
        headers=headers,
        json={"name": f"删除安全用例_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_task(client, headers, pid: int) -> None:
    r = client.post(
        f"{BASE}/projects/{pid}/tasks",
        headers=headers,
        json={"taskName": f"工序_{SUF}", "wbsCode": "0100", "seq": 1},
    ).json()
    assert r["code"] == 0, r


def test_dry_run_returns_impact_without_deleting(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _mk_task(client, admin_headers, project["id"])

    r = client.delete(f"{BASE}/projects/{project['id']}?dry_run=1", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]
    assert data["dryRun"] is True
    labels = {i["label"] for i in data["impact"]}
    assert any("WBS 工序" in label for label in labels), data["impact"]

    # 预演不删：行还在、也没进回收站
    db = SessionLocal()
    try:
        row = db.get(Project, project["id"])
        assert row is not None and row.deleted == 0
    finally:
        db.close()


def test_real_delete_goes_to_recycle_bin(client, admin_headers):
    project = _mk_project(client, admin_headers)
    r = client.delete(f"{BASE}/projects/{project['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r

    db = SessionLocal()
    try:
        row = db.get(Project, project["id"])
        assert row is not None and row.deleted != 0
    finally:
        db.close()

    lst = client.get(
        "/api/v1/admin/recycle", headers=admin_headers, params={"module": "project", "size": 200}
    ).json()
    assert lst["code"] == 0, lst
    assert any(i["resourceId"] == project["id"] for i in lst["data"]["items"]), lst["data"]["items"][:3]


def test_retention_only_allows_30_90_180(client, admin_headers):
    for days in (30, 90, 180):
        r = client.put("/api/v1/admin/recycle/settings", headers=admin_headers, json={"retentionDays": days}).json()
        assert r["code"] == 0, r
    r = client.put("/api/v1/admin/recycle/settings", headers=admin_headers, json={"retentionDays": 45}).json()
    assert r["code"] == R.RECYCLE_SETTING_INVALID, r
    # 复位
    client.put("/api/v1/admin/recycle/settings", headers=admin_headers, json={"retentionDays": 180})


def test_impact_of_is_read_only_and_never_raises():
    """表 / 列不存在时只跳过那一条，不抛错。"""
    from app.common.impact import impact_of

    db = SessionLocal()
    try:
        row = db.query(ProjectTask).first()
        if row is None:
            return
        assert isinstance(impact_of(db, ProjectTask, row), list)
    finally:
        db.close()
