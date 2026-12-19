"""台账关联记录通用端点（0.78.0，列表查看统一 · 后续改造④）。

`GET /modelcenter/related?kind=&id=`：
- 未登记的 kind → `registered=false`（前端不渲染关联区）；
- 已登记但行不存在 → `registered=true` + 空 groups（降级不抛）；
- 数模资产 resolver：版本链（同资产码其它版本）+ 关联刀路 + 扫描比对，深链指回台账页 `?id=`。

测试数据带 uuid 后缀（测试库跨次运行残留），用完硬删。
"""

import uuid

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck

SUF = uuid.uuid4().hex[:8]
ASSET_ID = f"AF-TEST-{SUF}"


def _seed_related() -> tuple[int, int, int, int]:
    db: Session = SessionLocal()
    try:
        v1 = AssetFile(asset_id=ASSET_ID, revision_no="R1", project_no="PJ-TEST")
        v2 = AssetFile(asset_id=ASSET_ID, revision_no="R2", project_no="PJ-TEST")
        db.add_all([v1, v2])
        db.flush()
        tp = CamToolpath(toolpath_no=f"TP-{SUF}", asset_id=ASSET_ID, asset_revision="R1")
        sc = ScanCheck(scan_no=f"SM-{SUF}", asset_id=ASSET_ID, asset_revision="R1")
        db.add_all([tp, sc])
        db.commit()
        return v1.id, v2.id, tp.id, sc.id
    finally:
        db.close()


def _cleanup() -> None:
    db: Session = SessionLocal()
    try:
        db.execute(delete(AssetFile).where(AssetFile.asset_id == ASSET_ID))
        db.execute(delete(CamToolpath).where(CamToolpath.asset_id == ASSET_ID))
        db.execute(delete(ScanCheck).where(ScanCheck.asset_id == ASSET_ID))
        db.commit()
    finally:
        db.close()


def test_related_unregistered_kind(client, admin_headers):
    r = client.get(
        "/api/v1/modelcenter/related",
        headers=admin_headers,
        params={"kind": "no_such_kind", "id": 1},
    ).json()
    assert r["code"] == 0 and r["data"]["registered"] is False and r["data"]["groups"] == []


def test_related_missing_row_degrades(client, admin_headers):
    r = client.get(
        "/api/v1/modelcenter/related",
        headers=admin_headers,
        params={"kind": "das_asset_file", "id": 999_999_999},
    ).json()
    assert r["code"] == 0 and r["data"]["registered"] is True and r["data"]["groups"] == []


def test_related_asset_file_groups(client, admin_headers):
    v1_id, _v2_id, _tp_id, _sc_id = _seed_related()
    try:
        r = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "das_asset_file", "id": v1_id},
        ).json()
        assert r["code"] == 0, r
        groups = {g["key"]: g for g in r["data"]["groups"]}
        # 版本链：同资产码的其它版本（R2），深链回台账页 ?id=
        assert "versions" in groups and len(groups["versions"]["items"]) == 1
        item = groups["versions"]["items"][0]
        assert item["title"] == "R2"
        assert item["status"] and item["statusPrefix"] == "digitalasset.assetFile.status"
        assert item["link"].startswith("/modelcenter/asset-files?id=")
        # 刀路 + 扫描
        assert groups["toolpaths"]["items"][0]["title"] == f"TP-{SUF}"
        assert groups["scans"]["items"][0]["title"] == f"SM-{SUF}"
    finally:
        _cleanup()


def test_related_requires_login(client):
    r = client.get("/api/v1/modelcenter/related", params={"kind": "das_asset_file", "id": 1})
    assert r.status_code == 401 or r.json()["code"] != 0
