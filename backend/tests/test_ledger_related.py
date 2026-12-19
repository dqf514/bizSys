"""台账关联记录通用端点（0.78.0，列表查看统一 · 后续改造④）。

`GET /modelcenter/related?kind=&id=`：
- 未登记的 kind → `registered=false`（前端不渲染关联区）；
- 已登记但行不存在 → `registered=true` + 空 groups（降级不抛）；
- 数模资产 resolver：版本链（同资产码其它版本）+ 关联刀路 + 扫描比对，深链指回台账页 `?id=`。

测试数据带 uuid 后缀（测试库跨次运行残留），用完硬删。
"""

import uuid
from datetime import date

from sqlalchemy import delete, select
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


def test_related_quality_chain(client, admin_headers):
    """第二批 resolver（0.80.0）：CAPA ↔ NCR 双向关联（ncr_no 软引用）。"""
    from app.modules.quality.models import Capa, Nonconformity

    suf = uuid.uuid4().hex[:8]
    ncr_no = f"NCR-TEST-{suf}"
    capa_no = f"CAPA-TEST-{suf}"
    db: Session = SessionLocal()
    try:
        ncr = Nonconformity(ncr_no=ncr_no, severity="major", status="open")
        db.add(ncr)
        db.flush()
        capa = Capa(capa_no=capa_no, ncr_no=ncr_no, status="open")
        db.add(capa)
        db.commit()
        ncr_id, capa_id = ncr.id, capa.id
    finally:
        db.close()
    try:
        r = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "qms_capa", "id": capa_id},
        ).json()
        assert r["code"] == 0
        groups = {g["key"]: g for g in r["data"]["groups"]}
        assert groups["ncrs"]["items"][0]["title"] == ncr_no
        assert groups["ncrs"]["items"][0]["link"] == f"/modelcenter/nonconformities?id={ncr_id}"

        r2 = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "qms_nonconformity", "id": ncr_id},
        ).json()
        assert r2["code"] == 0
        groups2 = {g["key"]: g for g in r2["data"]["groups"]}
        assert groups2["capas"]["items"][0]["title"] == capa_no
        assert groups2["capas"]["items"][0]["link"].startswith("/modelcenter/capas?id=")
    finally:
        db3: Session = SessionLocal()
        try:
            db3.execute(delete(Nonconformity).where(Nonconformity.ncr_no == ncr_no))
            db3.execute(delete(Capa).where(Capa.ncr_no == ncr_no))
            db3.commit()
        finally:
            db3.close()


def test_related_equipment_group(client, admin_headers):
    """第三批 resolver（0.81.0）：保养工单 / 能耗记录 → 用能设备（equipment_no 软引用）。"""
    from app.modules.asset.equipment_models import Equipment
    from app.modules.asset.maint_models import MaintOrder
    from app.modules.ehs.models import EnergyRecord

    suf = uuid.uuid4().hex[:8]
    eq_no = f"EQ-TEST-{suf}"
    db: Session = SessionLocal()
    try:
        eq = Equipment(equipment_no=eq_no, name=f"测试设备_{suf}", status="running")
        db.add(eq)
        db.flush()
        mo = MaintOrder(order_no=f"MT-TEST-{suf}", equipment_no=eq_no, status="pending")
        er = EnergyRecord(energy_no=f"ER-TEST-{suf}", equipment_no=eq_no, status="pending")
        db.add_all([mo, er])
        db.commit()
        mo_id, er_id = mo.id, er.id
    finally:
        db.close()
    try:
        for kind, rid in (("ast_maint_order", mo_id), ("ehs_energy_record", er_id)):
            r = client.get(
                "/api/v1/modelcenter/related",
                headers=admin_headers,
                params={"kind": kind, "id": rid},
            ).json()
            assert r["code"] == 0, r
            groups = {g["key"]: g for g in r["data"]["groups"]}
            assert groups["equipment"]["items"][0]["title"] == eq_no
            assert groups["equipment"]["items"][0]["status"] == "running"
    finally:
        db2: Session = SessionLocal()
        try:
            db2.execute(delete(EnergyRecord).where(EnergyRecord.energy_no == f"ER-TEST-{suf}"))
            db2.execute(delete(MaintOrder).where(MaintOrder.order_no == f"MT-TEST-{suf}"))
            db2.execute(delete(Equipment).where(Equipment.equipment_no == eq_no))
            db2.commit()
        finally:
            db2.close()


def test_related_metrology_instrument(client, admin_headers):
    """第四批 resolver（0.82.0）：计量器具五组关联 + 计划→器具反向。"""
    from app.modules.asset.metrology_b1b_models import CheckRecord
    from app.modules.asset.metrology_models import (
        CalibrationCert,
        CalibrationPlan,
        MetrologyInstrument,
    )

    suf = uuid.uuid4().hex[:8]
    inst_no = f"JL-TEST-{suf}"
    cert_no = f"CERT-TEST-{suf}"
    plan_no = f"JD-TEST-{suf}"
    check_no = f"HC-TEST-{suf}"
    db: Session = SessionLocal()
    try:
        inst = MetrologyInstrument(instrument_no=inst_no, instrument_name="测试器具", status="qualified")
        db.add(inst)
        db.flush()
        db.add(
            CalibrationCert(
                cert_no=cert_no,
                instrument_id=inst.id,
                instrument_no=inst_no,
                issue_date=date.today(),
                status="effective",
            )
        )
        plan = CalibrationPlan(
            plan_no=plan_no,
            instrument_id=inst.id,
            instrument_no=inst_no,
            plan_date=date.today(),
            status="done",
        )
        db.add(plan)
        db.add(
            CheckRecord(
                check_no=check_no,
                instrument_id=inst.id,
                instrument_no=inst_no,
                check_date=date.today(),
                status="closed",
            )
        )
        db.commit()
        inst_id, plan_id = inst.id, plan.id
    finally:
        db.close()
    try:
        r = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "ast_metrology_instrument", "id": inst_id},
        ).json()
        assert r["code"] == 0
        groups = {g["key"]: g for g in r["data"]["groups"]}
        assert groups["certs"]["items"][0]["title"].startswith(cert_no)
        assert groups["plans"]["items"][0]["title"] == plan_no
        assert groups["checks"]["items"][0]["title"] == check_no
        # 未种子的组不出现（空组不渲染）
        assert "exemptions" not in groups and "uncertainty" not in groups

        # 计划 → 器具（反向）
        r2 = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "ast_calibration_plan", "id": plan_id},
        ).json()
        groups2 = {g["key"]: g for g in r2["data"]["groups"]}
        assert groups2["instruments"]["items"][0]["title"] == inst_no
    finally:
        db2: Session = SessionLocal()
        try:
            db2.execute(delete(CheckRecord).where(CheckRecord.check_no == check_no))
            db2.execute(delete(CalibrationCert).where(CalibrationCert.cert_no == cert_no))
            db2.execute(delete(CalibrationPlan).where(CalibrationPlan.plan_no == plan_no))
            db2.execute(delete(MetrologyInstrument).where(MetrologyInstrument.instrument_no == inst_no))
            db2.commit()
        finally:
            db2.close()


def test_related_crm_batch(client, admin_headers):
    """第四批 resolver（0.82.0）：标准物质批次 → 领用记录。"""
    from app.modules.asset.metrology_b1b_models import CrmBatch, CrmIssue

    suf = uuid.uuid4().hex[:8]
    batch_no = f"CRM-TEST-{suf}"
    issue_no = f"CQ-TEST-{suf}"
    db: Session = SessionLocal()
    try:
        batch = CrmBatch(batch_no=batch_no, material_name="测试标准物质", status="active")
        db.add(batch)
        db.flush()
        db.add(
            CrmIssue(
                issue_no=issue_no,
                batch_id=batch.id,
                batch_no=batch_no,
                qty=2,
                unit="g",
                used_by="检验员",
                status="approved",
            )
        )
        db.commit()
        batch_id = batch.id
    finally:
        db.close()
    try:
        r = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "ast_crm_batch", "id": batch_id},
        ).json()
        assert r["code"] == 0
        groups = {g["key"]: g for g in r["data"]["groups"]}
        assert groups["issues"]["items"][0]["title"] == issue_no
    finally:
        db2: Session = SessionLocal()
        try:
            db2.execute(delete(CrmIssue).where(CrmIssue.issue_no == issue_no))
            db2.execute(delete(CrmBatch).where(CrmBatch.batch_no == batch_no))
            db2.commit()
        finally:
            db2.close()


def test_related_digital_asset_chain(client, admin_headers):
    """第五批 resolver（0.83.0）：刀路 / 扫描比对 → 所属数模资产（asset_id 资产码）。"""
    from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck

    suf = uuid.uuid4().hex[:8]
    asset_code = f"AF-CHAIN-{suf}"
    tp_no = f"TP-CHAIN-{suf}"
    scan_no = f"SM-CHAIN-{suf}"
    db: Session = SessionLocal()
    try:
        af = AssetFile(asset_id=asset_code, revision_no="R1", project_no="PJ-TEST")
        db.add(af)
        db.flush()
        db.add(CamToolpath(toolpath_no=tp_no, asset_id=asset_code, asset_revision="R1"))
        db.add(ScanCheck(scan_no=scan_no, asset_id=asset_code, asset_revision="R1"))
        db.commit()
        af_id = af.id
    finally:
        db.close()
    try:
        for kind, no in (("das_cam_toolpath", tp_no), ("das_scan_check", scan_no)):
            # 先找到行 id（按单号查不了端点，用种子时的自增序不可靠 → 直接查库）
            db2: Session = SessionLocal()
            try:
                model = CamToolpath if kind == "das_cam_toolpath" else ScanCheck
                col = CamToolpath.toolpath_no if kind == "das_cam_toolpath" else ScanCheck.scan_no
                rid = db2.scalars(select(model).where(col == no)).first().id
            finally:
                db2.close()
            r = client.get(
                "/api/v1/modelcenter/related",
                headers=admin_headers,
                params={"kind": kind, "id": rid},
            ).json()
            assert r["code"] == 0, r
            groups = {g["key"]: g for g in r["data"]["groups"]}
            assert groups["assetFiles"]["items"][0]["title"] == asset_code
            assert groups["assetFiles"]["items"][0]["link"] == f"/modelcenter/asset-files?id={af_id}"
    finally:
        db3: Session = SessionLocal()
        try:
            db3.execute(delete(ScanCheck).where(ScanCheck.scan_no == scan_no))
            db3.execute(delete(CamToolpath).where(CamToolpath.toolpath_no == tp_no))
            db3.execute(delete(AssetFile).where(AssetFile.asset_id == asset_code))
            db3.commit()
        finally:
            db3.close()


def test_related_plate_job_chain(client, admin_headers):
    """第二批 resolver（0.80.0）：转台作业 ↔ 平台台账双向（plate_no 软引用）。"""
    from app.modules.asset.maint_models import PlateLog, TurntableJob

    suf = uuid.uuid4().hex[:8]
    plate_no = f"PL-TEST-{suf}"
    job_no = f"TT-TEST-{suf}"
    db: Session = SessionLocal()
    try:
        plate = PlateLog(plate_no=plate_no, plate_name="测试平台", status="in_use")
        db.add(plate)
        db.flush()
        job = TurntableJob(job_no=job_no, plate_no=plate_no, status="pending")
        db.add(job)
        db.commit()
        plate_id, job_id = plate.id, job.id
    finally:
        db.close()
    try:
        r = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "ast_turntable_job", "id": job_id},
        ).json()
        groups = {g["key"]: g for g in r["data"]["groups"]}
        assert groups["plates"]["items"][0]["title"] == plate_no
        assert groups["plates"]["items"][0]["link"] == f"/asset-maint/plate-logs?id={plate_id}"

        r2 = client.get(
            "/api/v1/modelcenter/related",
            headers=admin_headers,
            params={"kind": "ast_plate_log", "id": plate_id},
        ).json()
        groups2 = {g["key"]: g for g in r2["data"]["groups"]}
        assert groups2["jobs"]["items"][0]["title"] == job_no
        assert groups2["jobs"]["items"][0]["link"].startswith("/asset-maint/turntable-jobs?id=")
    finally:
        db2: Session = SessionLocal()
        try:
            db2.execute(delete(TurntableJob).where(TurntableJob.job_no == job_no))
            db2.execute(delete(PlateLog).where(PlateLog.plate_no == plate_no))
            db2.commit()
        finally:
            db2.close()
