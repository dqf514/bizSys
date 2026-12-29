"""P4-B/C 供应商准入、证照名录签名快照、审核评分/一票否决/审批回写/NC-8D/绩效卡测试。"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

from conftest import approve_instance, uscc_no
from sqlalchemy import delete as sa_delete
from sqlalchemy import select

from app.modules.admin.models import Role, UserRole
from app.modules.approval.models import ApprovalInstance, ApprovalRecord, ApprovalTask
from app.modules.auth.models import User
from app.modules.crm import supplier_service as svc
from app.modules.crm.models import (
    Customer,
    SupplierAudit,
    SupplierAuditItem,
    SupplierCert,
    SupplierListSnapshot,
    SupplierScorecard,
)
from app.modules.opsitem.models import OpsActionItem
from app.modules.quality.models import Capa, Nonconformity
from app.modules.settings import service as settings_svc


def _make_supplier(db, suf: str, admit: str = "pending") -> Customer:
    c = Customer(
        customer_no=f"SUP{suf}"[:30],
        name=f"P4BC供应商{suf}",
        tax_no=uscc_no(suf[:6]),
        partner_type="supplier",
        status="enabled",
        admit_status=admit,
        cooperation_status="active",
        create_by=1,
        update_by=1,
    )
    db.add(c)
    db.flush()
    return c


def _cleanup_supplier(db, cid: int, audit_ids: list[int]) -> None:
    for iid in audit_ids:
        for inst in db.scalars(
            select(ApprovalInstance).where(
                ApprovalInstance.biz_type == "supplier_audit", ApprovalInstance.biz_id == iid
            )
        ).all():
            for t in db.scalars(select(ApprovalTask).where(ApprovalTask.instance_id == inst.id)).all():
                db.delete(t)
            for r in db.scalars(select(ApprovalRecord).where(ApprovalRecord.instance_id == inst.id)).all():
                db.delete(r)
            db.delete(inst)
        for it in db.scalars(select(SupplierAuditItem).where(SupplierAuditItem.audit_id == iid)).all():
            db.delete(it)
        a = db.get(SupplierAudit, iid)
        if a is not None:
            db.delete(a)
    for c in db.scalars(select(Capa).where(Capa.supplier_audit_id.in_(audit_ids))).all() if audit_ids else []:
        db.delete(c)
    for n in (
        db.scalars(select(Nonconformity).where(Nonconformity.supplier_audit_id.in_(audit_ids))).all()
        if audit_ids
        else []
    ):
        db.delete(n)
    for s in db.scalars(select(SupplierScorecard).where(SupplierScorecard.customer_id == cid)).all():
        db.delete(s)
    for ct in db.scalars(select(SupplierCert).where(SupplierCert.customer_id == cid)).all():
        db.delete(ct)
    for it in db.scalars(select(OpsActionItem).where(OpsActionItem.dedupe_key.like("sup_cert:%"))).all():
        db.delete(it)
    db.flush()
    cust = db.get(Customer, cid)
    if cust is not None:
        db.delete(cust)
    db.commit()


def test_supplier_cert_snapshot_and_status(client, admin_headers, db):
    suf = uuid4().hex[:8]
    c = _make_supplier(db, suf, "qualified")
    cid = c.id
    db.commit()
    cert_ids: list[int] = []
    try:
        # 创建 CNAS 证照（10 天后到期 → 临期）与已过期证照
        r = client.post(
            "/api/v1/crm/suppliers/certs",
            json={
                "customerId": cid,
                "certType": "cnas",
                "certNo": f"CNAS-{suf}",
                "issuingBody": "CNAS",
                "validTo": (date.today() + timedelta(days=10)).isoformat(),
                "scopeItems": [{"itemCode": "P-001", "itemName": "风洞试验", "standard": "GB/T-1"}],
            },
            headers=admin_headers,
        ).json()
        assert r["code"] == 0, r
        ct_id = r["data"]["id"]
        cert_ids.append(ct_id)
        assert r["data"]["scopeItems"][0]["itemCode"] == "P-001" and not r["data"]["expired"]

        # 能力项匹配
        cap = svc.capability_covers(db, cid, ["风洞试验", "不存在的项目XYZ"])
        assert "风洞试验" in cap["matched"] and "不存在的项目XYZ" in cap["unmatched"]

        # 上传 PDF 证照附件（合法 %PDF 魔数）并下载
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
        up = client.post(
            f"/api/v1/crm/suppliers/certs/{ct_id}/attachment",
            files={"file": ("cert.pdf", pdf_bytes, "application/pdf")},
            headers=admin_headers,
        ).json()
        assert up["code"] == 0, up
        aid = up["data"]["id"]
        dl = client.get(f"/api/v1/crm/suppliers/certs/{ct_id}/attachment/{aid}/download", headers=admin_headers)
        assert dl.status_code == 200 and dl.content.startswith(b"%PDF")

        # 人工验真：空备注拒绝，正常备注留痕
        bad_v = client.post(
            f"/api/v1/crm/suppliers/certs/{ct_id}/verify", json={"verifyNote": ""}, headers=admin_headers
        ).json()
        assert bad_v["code"] != 0
        ok_v = client.post(
            f"/api/v1/crm/suppliers/certs/{ct_id}/verify",
            json={"verifyResult": "pass", "verifyUrl": "https://www.cnas.org.cn", "verifyNote": "官网人工查询一致"},
            headers=admin_headers,
        ).json()
        assert ok_v["code"] == 0 and ok_v["data"]["verifiedAt"] and ok_v["data"]["verifyResult"] == "pass"

        # 临期扫描：默认 auto_freeze=False，不自动冻结
        settings_svc.set_value(db, "supplier.cert.auto_freeze_enabled", "false", user_id=1)
        db.commit()
        sc = client.post("/api/v1/crm/suppliers/certs/scan-due", json={}, headers=admin_headers).json()
        assert sc["code"] == 0 and sc["data"]["due"] >= 1 and sc["data"]["autoFrozen"] == 0
        db.rollback()
        assert db.get(Customer, cid).admit_status == "qualified"

        # 状态治理：suspend 无原因拒绝；有原因 → SUSPENDED + 自动发布新名录快照
        st_bad = client.post(
            f"/api/v1/crm/suppliers/customers/{cid}/status",
            json={"action": "suspend", "reason": ""},
            headers=admin_headers,
        ).json()
        assert st_bad["code"] != 0

        snaps0 = client.get("/api/v1/crm/suppliers/snapshots?size=1", headers=admin_headers).json()
        v0 = snaps0["data"]["items"][0]["versionNo"] if snaps0["data"]["items"] else 0

        st = client.post(
            f"/api/v1/crm/suppliers/customers/{cid}/status",
            json={"action": "suspend", "reason": "现场暂停合作考察"},
            headers=admin_headers,
        ).json()
        assert st["code"] == 0 and st["data"]["lifecycleState"] == "SUSPENDED"

        snaps = client.get("/api/v1/crm/suppliers/snapshots?size=5", headers=admin_headers).json()
        cur = next(s for s in snaps["data"]["items"] if s["status"] == "current")
        assert cur["versionNo"] > v0 and cur["signatureValid"] is True

        # 历史名录点查：返回快照时刻白名单项目（不随实时库改动）
        s_detail = client.get(f"/api/v1/crm/suppliers/snapshots/{cur['id']}", headers=admin_headers).json()
        assert (
            s_detail["code"] == 0 and isinstance(s_detail["data"]["items"], list) and s_detail["data"]["signatureValid"]
        )

        # 篡改内存 content_hash → 签名失效检测
        srow = db.get(SupplierListSnapshot, cur["id"])
        orig_hash = srow.content_hash
        srow.content_hash = "f" * 64
        assert svc.snapshot_signature_valid(srow) is False
        srow.content_hash = orig_hash

        # 恢复快照对比接口可用
        if snaps["data"]["total"] >= 2:
            two = snaps["data"]["items"]
            dff = client.get(
                f"/api/v1/crm/suppliers/snapshots/diff?fromId={two[1]['id']}&toId={two[0]['id']}",
                headers=admin_headers,
            ).json()
            assert dff["code"] == 0 and "added" in dff["data"] and "removed" in dff["data"]

        # 13 态映射校验
        db.expire_all()
        assert svc.lifecycle_of(db.get(Customer, cid)) == "SUSPENDED"
    finally:
        settings_svc.set_value(db, "supplier.cert.auto_freeze_enabled", "false", user_id=1)
        db.rollback()
        _cleanup_supplier(db, cid, [])


def test_supplier_audit_score_ncr_approval_and_scorecard(client, admin_headers, db):
    suf = uuid4().hex[:8]
    c = _make_supplier(db, suf, "pending")
    cid = c.id
    admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
    assert admin is not None

    # 给 admin 绑定 supplier_admin 与 mc_director 角色供 ROLE 节点解析审批人
    bound_ur_ids: list[int] = []
    for code in ("supplier_admin", "mc_director"):
        role = db.scalar(select(Role).where(Role.code == code, Role.deleted == 0))
        assert role is not None, f"role {code} missing in seed"
        ur = db.scalar(select(UserRole).where(UserRole.user_id == admin.id, UserRole.role_id == role.id))
        if ur is None:
            ur = UserRole(user_id=admin.id, role_id=role.id, create_by=admin.id, update_by=admin.id)
            db.add(ur)
            db.flush()
            bound_ur_ids.append(ur.id)
    db.commit()

    audit_ids: list[int] = []
    orig_veto = settings_svc.get_value(db, "supplier.audit.veto_hard")
    try:
        # 纯函数评分：na 不计分母 + 一票否决
        pure = svc.score_audit(
            [
                {"result": "ok", "score": 100, "weight": 1, "vetoFlag": 0},
                {"result": "nc", "score": 0, "weight": 1, "vetoFlag": 1},
                {"result": "na", "score": None, "weight": 5, "vetoFlag": 0},
            ]
        )
        assert pure["vetoFailed"] and pure["conclusion"] == "fail" and pure["score"] == 50.0

        # 创建审核单（自动 SA 单号 + 模板明细快照）
        r = client.post(
            "/api/v1/crm/suppliers/audits",
            json={"customerId": cid, "auditType": "doc", "templateCode": "general_v1"},
            headers=admin_headers,
        ).json()
        assert r["code"] == 0 and r["data"]["auditNo"].startswith("SA")
        aid = r["data"]["id"]
        audit_ids.append(aid)

        det = client.get(f"/api/v1/crm/suppliers/audits/{aid}", headers=admin_headers).json()["data"]
        items = det["items"]
        assert len(items) >= 8

        # 评分：除一票否决项打 nc(0分) 外其余 ok(90分)
        payload_items = []
        for it in items:
            if it["vetoFlag"]:
                payload_items.append(
                    {"id": it["id"], "result": "nc", "score": 0, "evidenceNote": "CNAS 能力范围不覆盖"}
                )
            else:
                payload_items.append({"id": it["id"], "result": "ok", "score": 90})
        sv = client.post(
            f"/api/v1/crm/suppliers/audits/{aid}/scores",
            json={"items": payload_items},
            headers=admin_headers,
        ).json()
        assert (
            sv["code"] == 0
            and sv["data"]["summary"]["vetoFailed"] is True
            and sv["data"]["audit"]["conclusion"] == "fail"
        )

        # veto_hard=True 时提交被阻断；关闭后可提交审批（B-20 分层）
        settings_svc.set_value(db, "supplier.audit.veto_hard", "true", user_id=1)
        db.commit()
        sub_bad = client.post(f"/api/v1/crm/suppliers/audits/{aid}/submit", json={}, headers=admin_headers).json()
        assert sub_bad["code"] != 0
        settings_svc.set_value(db, "supplier.audit.veto_hard", "false", user_id=1)
        db.commit()

        sub = client.post(f"/api/v1/crm/suppliers/audits/{aid}/submit", json={}, headers=admin_headers).json()
        assert sub["code"] == 0 and sub["data"]["status"] == "approving", sub
        db.rollback()

        approve_instance("supplier_audit", aid, times=2)
        db.rollback()
        db.expire_all()
        done_a = db.get(SupplierAudit, aid)
        assert done_a.status == "done"
        # 一票否决结论即便审批通过也不得升为合格 → 被钳制为 limited 整改
        cust_after = db.get(Customer, cid)
        assert cust_after.admit_status == "limited" and cust_after.admit_stage == "rectifying"

        # 生成 NCR + 8D CAPA（幂等，第二次不重复建）
        n1 = client.post(
            f"/api/v1/crm/suppliers/audits/{aid}/ncrs",
            json={"createCapa": True},
            headers=admin_headers,
        ).json()
        assert n1["code"] == 0 and len(n1["data"]["createdNcrIds"]) >= 1 and len(n1["data"]["createdCapaIds"]) >= 1
        assert len(n1["data"]["capasDetail"]) >= 1 and "d1Team" in n1["data"]["capasDetail"][0]

        n2 = client.post(
            f"/api/v1/crm/suppliers/audits/{aid}/ncrs",
            json={"createCapa": True},
            headers=admin_headers,
        ).json()
        assert n2["code"] == 0 and n2["data"]["createdNcrIds"] == []

        # 第二个审核单全部 ok 高分 → 审批通过回写 qualified + 名录快照含本供应商
        r2 = client.post(
            "/api/v1/crm/suppliers/audits",
            json={"customerId": cid, "auditType": "periodic", "templateCode": "general_v1"},
            headers=admin_headers,
        ).json()
        aid2 = r2["data"]["id"]
        audit_ids.append(aid2)
        det2 = client.get(f"/api/v1/crm/suppliers/audits/{aid2}", headers=admin_headers).json()["data"]
        ok_payload = [{"id": it["id"], "result": "ok", "score": 95} for it in det2["items"]]
        client.post(f"/api/v1/crm/suppliers/audits/{aid2}/scores", json={"items": ok_payload}, headers=admin_headers)
        sub2 = client.post(f"/api/v1/crm/suppliers/audits/{aid2}/submit", json={}, headers=admin_headers).json()
        assert sub2["code"] == 0 and sub2["data"]["status"] == "approving"
        db.rollback()
        approve_instance("supplier_audit", aid2, times=2)
        db.rollback()
        db.expire_all()
        c2 = db.get(Customer, cid)
        assert (
            c2.admit_status == "qualified" and c2.cooperation_status == "active" and svc.lifecycle_of(c2) == "QUALIFIED"
        )
        cur_snap = db.scalar(select(SupplierListSnapshot).where(SupplierListSnapshot.status == "current"))
        assert cur_snap is not None
        import json as _json

        items_in_snap = _json.loads(cur_snap.snapshot_json or "[]")
        assert any(x["customerId"] == cid for x in items_in_snap)

        # 绩效卡：两次同周期 upsert 同一条记录
        sc1 = client.post(
            "/api/v1/crm/suppliers/scorecards",
            json={"customerId": cid, "period": "2026-12", "serviceScore": 88},
            headers=admin_headers,
        ).json()
        assert sc1["code"] == 0 and sc1["data"]["totalScore"] is not None and sc1["data"]["grade"]
        sc2 = client.post(
            "/api/v1/crm/suppliers/scorecards",
            json={"customerId": cid, "period": "2026-12", "serviceScore": 92},
            headers=admin_headers,
        ).json()
        assert sc2["data"]["id"] == sc1["data"]["id"]
    finally:
        db.rollback()
        settings_svc.set_value(db, "supplier.audit.veto_hard", orig_veto or "false", user_id=1)
        db.rollback()
        for uid in bound_ur_ids:
            db.execute(sa_delete(UserRole).where(UserRole.id == uid))
        db.flush()
        _cleanup_supplier(db, cid, audit_ids)
