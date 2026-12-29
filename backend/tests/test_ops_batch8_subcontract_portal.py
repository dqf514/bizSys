"""P4-D 分包协同与报告签章门禁 + P4-E 外部供应商门户隔离测试（0.108.0）。"""

from __future__ import annotations

import io
from uuid import uuid4

import pytest
from conftest import uscc_no
from pypdf import PdfWriter
from sqlalchemy import select

from app.core.exceptions import BizException
from app.modules.crm.models import Customer, SupplierAudit
from app.modules.mes.models import Outsourcing, OutsourcingHandover
from app.modules.portal.models import PartnerUser
from app.modules.quality.models import Nonconformity
from app.modules.report import service as rpt_svc
from app.modules.report.models import Report
from app.modules.settings import service as settings_svc
from app.modules.task.models import Task, TaskSample, TaskSampleFlow


def _pdf_bytes() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _make_supplier(db, suf: str, tag: str) -> Customer:
    c = Customer(
        customer_no=f"S{tag}{suf}"[:30],
        name=f"供应商{tag}{suf}",
        tax_no=uscc_no(suf[:4] + tag),
        partner_type="supplier",
        status="enabled",
        admit_status="qualified",
        cooperation_status="active",
        create_by=1,
        update_by=1,
    )
    db.add(c)
    db.flush()
    return c


def _make_task(db, name: str) -> Task:
    t = Task(
        task_name=name,
        task_no=f"T{uuid4().hex[:10]}",
        task_type="outsource",
        status="in_progress",
        create_by=1,
        update_by=1,
    )
    db.add(t)
    db.flush()
    return t


def test_subcontract_internal_gates_and_report_seal_chain(client, admin_headers, db):
    suf = uuid4().hex[:8]
    sup = _make_supplier(db, suf, "A")
    t = _make_task(db, f"分包风洞测试{suf}")
    tid = t.id
    cid = sup.id
    db.commit()
    sample_id = None
    report_id = None
    try:
        # 1) 设置分包方 → 同意状态默认 pending
        r = client.put(
            f"/api/v1/task/tasks/{tid}/subcontract",
            json={"subcontractSupplierId": cid, "subcontractAgreementNo": "SUB-AGR-001"},
            headers=admin_headers,
        ).json()
        assert r["code"] == 0 and r["data"]["clientConsentStatus"] == "pending"
        assert any("同意" in m for m in r["data"]["missing"])

        # 2) 未上传同意书附件直接确认同意 → 60026 拦截
        c_bad = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/consent",
            json={"clientConsentStatus": "consented", "note": "口头同意测试"},
            headers=admin_headers,
        ).json()
        assert c_bad["code"] == 60026, c_bad

        # 上传同意书 PDF → 登记 consented（strict 审计）
        up = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/consent-attachment",
            files={"file": ("consent.pdf", _pdf_bytes(), "application/pdf")},
            headers=admin_headers,
        ).json()
        assert up["code"] == 0, up
        c_ok = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/consent",
            json={
                "clientConsentStatus": "consented",
                "clientConsentBy": "客户张工-盖章扫描件",
                "note": "已核对客户盖章原件",
            },
            headers=admin_headers,
        ).json()
        assert c_ok["code"] == 0 and c_ok["data"]["clientConsentStatus"] == "consented"

        # 3) 确认分包：scope 未勾选人工核对且无能力覆盖 → 软模式下需 overrideNote；硬模式下必拦 60026
        cf0 = client.post(f"/api/v1/task/tasks/{tid}/subcontract/confirm", json={}, headers=admin_headers).json()
        assert cf0["code"] == 60026 and "转人工确认" in cf0["message"]

        settings_svc.set_value(db, "subcontract.consent_gate_enabled", "true", user_id=1)
        db.commit()
        cf_hard = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/confirm",
            json={"overrideNote": "试图用普通说明豁免硬门禁"},
            headers=admin_headers,
        ).json()
        assert cf_hard["code"] == 60026
        settings_svc.set_value(db, "subcontract.consent_gate_enabled", "false", user_id=1)
        db.commit()

        # 勾选人工核对范围 → 确认通过进入分包执行中
        client.put(
            f"/api/v1/task/tasks/{tid}/subcontract",
            json={"subcontractScopeConfirmed": True},
            headers=admin_headers,
        )
        cf_ok = client.post(f"/api/v1/task/tasks/{tid}/subcontract/confirm", json={}, headers=admin_headers).json()
        assert cf_ok["code"] == 0 and cf_ok["data"]["subcontractResultStatus"] == "in_progress", cf_ok

        # 4) 报告签章门禁测试（sign_gate_enabled=True 时未验收分包结果 → 61005 拒绝签章）
        # 先验证未验收被拒：构造报告行
        f = rpt_svc.save_file(db, _pdf_bytes(), "orig.pdf", "application/pdf", owner_id=None, category="source")
        rpt = Report(
            report_no=f"BG{uuid4().hex[:12]}"[:32],
            task_id=tid,
            task_item_id=0,
            file_id=f.id,
            pdf_file_id=f.id,
            status="approved",
            conclusion="试验结果满足要求",
            create_by=1,
            update_by=1,
        )
        db.add(rpt)
        db.commit()
        report_id = rpt.id
        rid = rpt.id

        settings_svc.set_value(db, "subcontract.sign_gate_enabled", "true", user_id=1)
        db.commit()
        db.expire_all()
        with pytest.raises(BizException) as ei:
            rpt_svc.sign_seal(db, rpt, "测试签章人")
        assert ei.value.code == 61005
        db.rollback()

        # 完成分包结果验收
        rs = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/result",
            json={"resultStatus": "accepted", "note": "分包报告数据复核无误，同意采用"},
            headers=admin_headers,
        ).json()
        assert rs["code"] == 0 and rs["data"]["subcontractResultStatus"] == "accepted"

        # 样品发往分包方 → 只写样品流水与 in_stock，不动主状态
        db.rollback()
        s = TaskSample(task_id=tid, sample_no=f"{t.task_no}-01", name="试样", in_stock="in", create_by=1, update_by=1)
        db.add(s)
        db.flush()
        sample_id = s.id
        db.commit()
        so = client.post(
            f"/api/v1/task/tasks/{tid}/subcontract/sample-out",
            json={"sampleIds": [sample_id], "note": "顺丰冷链发往分包实验室"},
            headers=admin_headers,
        ).json()
        assert so["code"] == 0 and so["data"]["outCount"] == 1
        db.expire_all()
        assert db.get(TaskSample, sample_id).in_stock == "out"
        assert (
            db.scalar(
                select(TaskSampleFlow).where(TaskSampleFlow.sample_id == sample_id, TaskSampleFlow.action == "out")
            )
            is not None
        )

        # 5) 完整签章链：注入分包声明 PDF → 水印 → sign_seal（内部含门禁）→ verify_seal 必须为 True
        db.rollback()
        rpt_db = db.get(Report, rid)
        rpt_svc.prefill_subcontract_fields(db, rpt_db)
        assert rpt_db.has_subcontract == 1 and rpt_db.subcontract_note
        injected = rpt_svc.inject_subcontract_statement(db, rpt_db)
        assert injected is True and rpt_db.pdf_file_id != f.id
        rpt_db.status = "approved"
        rpt_db.seal_by = 1
        from datetime import datetime

        rpt_db.seal_time = datetime.now().replace(microsecond=0)
        rpt_svc.apply_seal_watermark(db, rpt_db, "测试签章人")
        rpt_svc.sign_seal(db, rpt_db, "测试签章人")
        db.commit()
        db.expire_all()
        v = rpt_svc.verify_seal(db, db.get(Report, rid))
        assert v["signatureValid"] is True and v["contentMatch"] is True, v

        # 开关默认 false 时不影响非分包报告（不写 has_subcontract）
        settings_svc.set_value(db, "subcontract.sign_gate_enabled", "false", user_id=1)
        db.commit()
    finally:
        db.rollback()
        for k, v in (("subcontract.sign_gate_enabled", "false"), ("subcontract.consent_gate_enabled", "false")):
            settings_svc.set_value(db, k, v, user_id=1)
        for fl in db.scalars(select(TaskSampleFlow).where(TaskSampleFlow.task_id == tid)).all():
            db.delete(fl)
        for sm in db.scalars(select(TaskSample).where(TaskSample.task_id == tid)).all():
            db.delete(sm)
        if report_id:
            rr0 = db.get(Report, report_id)
            if rr0 is not None:
                db.delete(rr0)
        trow = db.get(Task, tid)
        if trow is not None:
            db.delete(trow)
        crow = db.get(Customer, cid)
        if crow is not None:
            db.delete(crow)
        db.commit()


def _portal_login(client, username: str, password: str) -> dict:
    r = client.post("/api/v1/portal/auth/login", json={"username": username, "password": password})
    body = r.json()
    assert body["code"] == 0, body
    return {"Authorization": f"Bearer {body['data']['access_token']}"}


def test_supplier_portal_default_closed_and_tenant_isolation(client, admin_headers, db):
    suf = uuid4().hex[:8]
    sup_a = _make_supplier(db, suf, "A")
    sup_b = _make_supplier(db, suf, "B")
    cid_a, cid_b = sup_a.id, sup_b.id
    uname_a = f"psupa{suf}"
    pwd = "Portal@123456"
    db.commit()

    # 建外协单 A（带 price 价格字段，验证门户白名单绝不回 price）和外协单 B
    os_a = Outsourcing(
        order_no=f"OSA{suf}"[:30],
        project_no="PJ1",
        supplier=sup_a.customer_no,
        supplier_id=cid_a,
        part_no="PA-1",
        revision="A",
        qty=2,
        price=99999,
        status="ordered",
        content="A 供应商外协零件",
        create_by=1,
        update_by=1,
    )
    os_b = Outsourcing(
        order_no=f"OSB{suf}"[:30],
        project_no="PJ2",
        supplier=sup_b.customer_no,
        supplier_id=cid_b,
        part_no="PB-1",
        status="ordered",
        content="B 供应商外协零件（机密）",
        price=88888,
        create_by=1,
        update_by=1,
    )
    db.add_all([os_a, os_b])
    db.flush()
    osa_id, osb_id = os_a.id, os_b.id
    db.commit()

    pa_id = None
    try:
        # 管理侧创建供应商门户账号（不传 permScope → 默认不开放资料/外协同）
        cp = client.post(
            "/api/v1/procurement/partners",
            json={
                "username": uname_a,
                "password": pwd,
                "companyName": sup_a.name,
                "contactName": "供方联系人",
                "phone": "13800001111",
                "customerId": cid_a,
            },
            headers=admin_headers,
        ).json()
        assert cp["code"] == 0, cp
        pa_id = cp["data"]["id"]
        db.rollback()

        h_a = _portal_login(client, uname_a, pwd)
        # 默认关闭：未开通 supplier_profile / outsourcing 范围一律拒绝
        deny1 = client.get("/api/v1/portal/supplier/profile", headers=h_a).json()
        assert deny1["code"] == 96008, deny1
        deny2 = client.get("/api/v1/portal/supplier/outsourcing", headers=h_a).json()
        assert deny2["code"] == 96008
        # 内部 token 打门户接口 → 401/403（双向隔离）
        internal_try = client.get("/api/v1/portal/supplier/profile", headers=admin_headers)
        assert internal_try.status_code in (401, 403) or internal_try.json().get("code") != 0

        # 校验：未绑定 customerId 不允许授予供应商协同 scope
        bad_scope = client.put(
            f"/api/v1/procurement/partners/{pa_id}",
            json={"companyName": sup_a.name, "customerId": None, "permScope": "supplier_profile"},
            headers=admin_headers,
        ).json()
        assert bad_scope["code"] != 0

        # 管理侧开通 supplier_profile 与 outsourcing（绑定 cid_a）
        upd = client.put(
            f"/api/v1/procurement/partners/{pa_id}",
            json={
                "companyName": sup_a.name,
                "customerId": cid_a,
                "permScope": "tender,supplier_profile,outsourcing",
            },
            headers=admin_headers,
        ).json()
        assert upd["code"] == 0, upd
        # 旧 token 在 scope 变更时被吊销 → 旧 token 打门户接口应 401；新登录拿到新权限
        old_after = client.get("/api/v1/portal/supplier/profile", headers=h_a)
        assert old_after.status_code in (401, 403) or old_after.json().get("code") != 0

        h_new = _portal_login(client, uname_a, pwd)
        prof = client.get("/api/v1/portal/supplier/profile", headers=h_new).json()
        assert prof["code"] == 0 and prof["data"]["company"]["name"] == sup_a.name
        assert prof["data"]["admission"]["lifecycleState"] == "QUALIFIED"

        # 门户提交证照 → 初始 pending_review（不计入有效能力证书）
        ct = client.post(
            "/api/v1/portal/supplier/certs",
            json={"certType": "cnas", "certNo": f"CNAS-A-{suf}", "validTo": "2027-12-31", "customerId": cid_b},
            headers=h_new,
        ).json()
        assert ct["code"] == 0 and ct["data"]["status"] == "pending_review"
        from app.modules.crm.models import SupplierCert

        ct_row = db.scalar(select(SupplierCert).where(SupplierCert.id == ct["data"]["id"]))
        assert ct_row is not None and ct_row.customer_id == cid_a  # 强制归属本单位，忽略传入的 cid_b

        # 外协列表：只看本供应商外协且不含 price 字段
        os_list = client.get("/api/v1/portal/supplier/outsourcing", headers=h_new).json()
        assert os_list["code"] == 0
        ids = [x["id"] for x in os_list["data"]["items"]]
        assert osa_id in ids and osb_id not in ids
        assert all("price" not in x and "amount" not in x for x in os_list["data"]["items"])

        # 越权操作别的供应商外协 → 10002（不泄露存在性）
        cross = client.post(
            f"/api/v1/portal/supplier/outsourcing/{osb_id}/progress",
            json={"nodeCode": "machining", "note": "越权填报", "progressPct": 10},
            headers=h_new,
        ).json()
        assert cross["code"] == 10002, cross

        # 本单位外协进度填报 → 主表 price/status 不变
        pg = client.post(
            f"/api/v1/portal/supplier/outsourcing/{osa_id}/progress",
            json={"nodeCode": "machining", "note": "已完成精加工 50%", "progressPct": 50},
            headers=h_new,
        ).json()
        assert pg["code"] == 0 and pg["data"]["progressPct"] == 50
        db.expire_all()
        oa_db = db.get(Outsourcing, osa_id)
        assert float(oa_db.price or 0) == 99999 and oa_db.status == "ordered"

        # 交接三方：供应商只能确认自己那一方
        db.rollback()
        ho = OutsourcingHandover(
            handover_no=f"WJ-TEST-{suf}"[:32],
            outsourcing_id=osa_id,
            status="pending",
            quantity=1,
            create_by=1,
            update_by=1,
        )
        db.add(ho)
        db.flush()
        hid = ho.id
        db.commit()
        hc = client.post(
            f"/api/v1/portal/supplier/outsourcing/{osa_id}/handovers/{hid}/confirm",
            json={"part": "project"},
            headers=h_new,
        ).json()
        assert (
            hc["code"] == 0 and hc["data"]["supplierConfirmed"] is True and hc["data"]["handoverStatus"] != "confirmed"
        )
        db.expire_all()
        ho_db = db.get(OutsourcingHandover, hid)
        assert ho_db.project_by == "" and ho_db.warehouse_by == "" and ho_db.supplier_by

        # 整改协同：供应商只能提交整改内容，不能改变 NCR 状态闭环
        aud_a = SupplierAudit(
            audit_no=f"SA-PORT-{suf}"[:32],
            customer_id=cid_a,
            supplier_name=sup_a.name,
            audit_type="doc",
            status="done",
            create_by=1,
            update_by=1,
        )
        db.add(aud_a)
        db.flush()
        ncr = Nonconformity(
            ncr_no=f"NCR-PORT-{suf}"[:32],
            source_type="supplier_audit",
            source_no=aud_a.audit_no,
            severity="major",
            description="现场发现校准记录不全",
            status="open",
            supplier_audit_id=aud_a.id,
            create_by=1,
            update_by=1,
        )
        db.add(ncr)
        db.flush()
        ncr_id = ncr.id
        db.commit()

        rects = client.get("/api/v1/portal/supplier/rectifications", headers=h_new).json()
        assert rects["code"] == 0 and any(r["id"] == ncr_id for r in rects["data"]["items"])
        sub_rect = client.post(
            f"/api/v1/portal/supplier/rectifications/{ncr_id}/submit",
            json={
                "containment": "已补校设备并隔离批次",
                "rootCause": "点检表漏项",
                "corrective": "修订点检 SOP 并培训",
            },
            headers=h_new,
        ).json()
        assert sub_rect["code"] == 0 and sub_rect["data"]["status"] == "open"
        db.expire_all()
        ncr_db = db.get(Nonconformity, ncr_id)
        assert ncr_db.status == "open" and "点检" in (ncr_db.root_cause or "")

        # 门户 token 打内部分包接口 → 401/403
        portal_to_internal = client.get(f"/api/v1/task/tasks/{osb_id}/subcontract", headers=h_new)
        assert portal_to_internal.status_code in (401, 403) or portal_to_internal.json().get("code") != 0

        # 清理门户侧 NCR/审核单/交接
        for ca in db.scalars(select(Nonconformity).where(Nonconformity.id == ncr_id)).all():
            db.delete(ca)
        db.delete(aud_a)
        for h in db.scalars(select(OutsourcingHandover).where(OutsourcingHandover.id == hid)).all():
            db.delete(h)
    finally:
        db.rollback()
        from sqlalchemy import delete as sa_delete

        from app.modules.crm.models import SupplierCert

        db.execute(sa_delete(OutsourcingHandover).where(OutsourcingHandover.outsourcing_id.in_([osa_id, osb_id])))
        db.execute(sa_delete(SupplierCert).where(SupplierCert.customer_id.in_([cid_a, cid_b])))
        if pa_id:
            pu = db.get(PartnerUser, pa_id)
            if pu is not None:
                db.delete(pu)
        for oi in (osa_id, osb_id):
            orow = db.get(Outsourcing, oi)
            if orow is not None:
                db.delete(orow)
        for ci in (cid_a, cid_b):
            crow = db.get(Customer, ci)
            if crow is not None:
                db.delete(crow)
        # 清理遗留 NCR/audit（若断言中途失败）
        for n in db.scalars(select(Nonconformity).where(Nonconformity.ncr_no.like(f"%{suf}"))).all():
            db.delete(n)
        for a in db.scalars(select(SupplierAudit).where(SupplierAudit.audit_no.like(f"%{suf}"))).all():
            db.delete(a)
        db.commit()
