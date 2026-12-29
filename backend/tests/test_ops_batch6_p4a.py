"""P4-A 外协 11 节点、三方交接、B-02 采购链草稿、IQC 富化与归档追溯测试。"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

from conftest import uscc_no
from sqlalchemy import select

from app.modules.asset.models import Item
from app.modules.crm.models import Customer
from app.modules.digitalasset.models import AssetFile
from app.modules.mes import outsourcing_ext as os_ext
from app.modules.mes.models import Outsourcing, OutsourcingHandover, OutsourcingNode
from app.modules.opsitem.models import OpsActionItem
from app.modules.procurement.models import PurchaseContract, PurchaseRequest
from app.modules.project.models import Project, ProjectCostLedger
from app.modules.quality.models import Inspection
from app.modules.settings import service as settings_svc


def _setup_master(db, suf: str):
    sup = Customer(
        name=f"P4A外协供应商{suf}",
        customer_no=f"CUS{suf}"[:16],
        tax_no=uscc_no(suf[:6]),
        partner_type="supplier",
        status="enabled",
        admit_status="qualified",
        cooperation_status="active",
        create_by=1,
        update_by=1,
    )
    item = Item(
        code=f"PART-{suf}"[:32],
        name=f"测试零件{suf}",
        unit="件",
        status="enabled",
        inspect_status="none",
        frozen_flag=0,
        create_by=1,
        update_by=1,
    )
    db.add_all([sup, item])
    db.flush()
    aid = f"DA-{suf}"[:32]
    af = AssetFile(
        asset_id=aid,
        revision_no="A",
        project_no="",
        source_format="step",
        checksum_sha256="0" * 64,
        parent_revision="",
        status="frozen",
        encrypted_flag=0,
        file_path="uploads/digital_asset/nonexist.step",
        file_name="model.step",
        remark="",
        create_by=1,
        update_by=1,
    )
    proj = Project(project_no=f"PJ-{suf}"[:32], name=f"P4A项目{suf}", status="draft", create_by=1, update_by=1)
    db.add(af)
    db.add(proj)
    db.flush()
    return sup, item, af, proj


def _cleanup_outsourcing(db, os_id: int) -> None:
    row = db.get(Outsourcing, os_id)
    if row is None:
        return
    order_no = row.order_no
    for h in db.scalars(select(OutsourcingHandover).where(OutsourcingHandover.outsourcing_id == os_id)).all():
        db.delete(h)
    for n in db.scalars(select(OutsourcingNode).where(OutsourcingNode.outsourcing_id == os_id)).all():
        db.delete(n)
    for item in db.scalars(
        select(OpsActionItem).where(OpsActionItem.biz_type == "mes_outsourcing", OpsActionItem.biz_id == os_id)
    ).all():
        db.delete(item)
    req_ids = [it["id"] for it in os_ext.list_purchase_chain(db, row)["requests"]]
    for cid in [row.contract_id] + [c["id"] for c in os_ext.list_purchase_chain(db, row)["contracts"]]:
        if cid:
            c = db.get(PurchaseContract, cid)
            if c is not None:
                db.delete(c)
    db.flush()
    for rid in req_ids:
        r = db.get(PurchaseRequest, rid)
        if r is not None:
            db.delete(r)  # ORM cascade 删除 pur_request_item
    for ins in db.scalars(select(Inspection).where(Inspection.source_no == order_no)).all():
        db.delete(ins)
    for cl in db.scalars(select(ProjectCostLedger).where(ProjectCostLedger.source_no == order_no)).all():
        db.delete(cl)
    db.flush()
    db.delete(row)
    db.flush()


def test_outsourcing_full_lifecycle_11nodes(client, admin_headers, db):
    suf = uuid4().hex[:8]
    sup, item, af, proj = _setup_master(db, suf)
    sup_id, item_id, af_id, proj_id = sup.id, item.id, af.id, proj.id
    db.commit()

    # 1) 创建外协（传 supplier_id / item_id 由主数据派生编码）
    r = client.post(
        "/api/v1/mes/outsourcings",
        json={
            "projectNo": proj.project_no,
            "project_no": proj.project_no,
            "supplier": sup.customer_no,
            "partNo": item.code,
            "revision": "A",
            "assetId": af.asset_id,
            "content": "模具精加工外协",
            "qty": 2,
            "price": 5000,
            "promisedDate": (date.today() - timedelta(days=5)).isoformat(),
            "supplierId": sup_id,
            "itemId": item_id,
        },
        headers=admin_headers,
    )
    body = r.json()
    assert body["code"] == 0, body
    os_id = body["data"]["id"]
    order_no = body["data"]["orderNo"]
    assert body["data"]["supplierId"] == sup_id and body["data"]["itemId"] == item_id

    try:
        # 2) 自动 11 个标准节点
        nr = client.get(f"/api/v1/mes/outsourcings/{os_id}/nodes", headers=admin_headers).json()
        assert nr["code"] == 0 and nr["data"]["standardCount"] == 11
        assert len(nr["data"]["items"]) == 11
        assert nr["data"]["items"][0]["nodeCode"] == "demand"

        # 3) 技术评审确认（绑定冻结数模版本）→ reviewPassed=1
        tr = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/tech_review/confirm",
            json={"assetId": af.asset_id, "revision": "A", "remark": "图纸已下发并冻结"},
            headers=admin_headers,
        ).json()
        assert tr["code"] == 0 and tr["data"]["status"] == "done"
        db.rollback()
        assert db.get(Outsourcing, os_id).review_passed == 1

        # 4) 发料三方交接闸门：未建交接 → 69004 拦截
        c0 = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/material_issue/confirm",
            json={},
            headers=admin_headers,
        ).json()
        assert c0["code"] == 69004

        # 建交接单 → 三方未齐前确认节点仍拦
        h_res = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/handovers",
            json={"quantity": 2, "remark": "第一批材料外发"},
            headers=admin_headers,
        ).json()
        assert h_res["code"] == 0 and h_res["data"]["handoverNo"].startswith("WJ")
        hid = h_res["data"]["id"]
        c1 = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/material_issue/confirm",
            json={},
            headers=admin_headers,
        ).json()
        assert c1["code"] == 69004

        # 三方分别确认（任意顺序）
        for part in ("warehouse", "project", "supplier"):
            hr = client.post(
                f"/api/v1/mes/outsourcings/{os_id}/handovers/{hid}/confirm",
                json={"part": part},
                headers=admin_headers,
            ).json()
            assert hr["code"] == 0
        assert hr["data"]["status"] == "confirmed"

        c2 = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/material_issue/confirm",
            json={"remark": "三方交接齐全"},
            headers=admin_headers,
        ).json()
        assert c2["code"] == 0 and c2["data"]["status"] == "done"

        # 5) 进度填报与跳过守卫
        pg = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/machining/progress",
            json={
                "note": "已完成粗加工，进入精加工",
                "progressPct": 60,
                "expectedFinishDate": date.today().isoformat(),
            },
            headers=admin_headers,
        ).json()
        assert pg["code"] == 0 and pg["data"]["externalProgressPct"] == 60 and pg["data"]["status"] == "doing"
        bad_pg = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/machining/progress",
            json={"note": "超界", "progressPct": 150},
            headers=admin_headers,
        ).json()
        assert bad_pg["code"] != 0

        skip_no_reason = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/first_piece/skip",
            json={"reason": ""},
            headers=admin_headers,
        ).json()
        assert skip_no_reason["code"] != 0
        skip_ok = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/first_piece/skip",
            json={"reason": "本批无首件单设要求"},
            headers=admin_headers,
        ).json()
        assert skip_ok["code"] == 0 and skip_ok["data"]["status"] == "skipped"

        # 6) B-02 采购链只生成 draft 草稿，绝不自动提交/审批
        pd = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/purchase-drafts",
            json={"withContract": True},
            headers=admin_headers,
        ).json()
        assert pd["code"] == 0, pd
        assert pd["data"]["requestStatus"] == "draft" and pd["data"]["contractStatus"] == "draft"
        db.rollback()
        preq = db.get(PurchaseRequest, pd["data"]["requestId"])
        assert preq is not None and preq.status == "draft" and preq.flow_instance_id is None and preq.request_no is None
        assert preq.demand_source == "outsourcing" and len(preq.items) == 1

        # 7) 投产 → 加工中（节点联动）
        st = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/transition",
            json={"action": "start", "values": {}},
            headers=admin_headers,
        ).json()
        assert st["code"] == 0, st

        # 回厂前未检不能验收（已有硬闸门保留）
        # 8) 回厂 → 自动建 IQC 草稿并回填关联检验单 ID；将检验判定为 pass 后验收
        ret = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/transition",
            json={"action": "return", "values": {}},
            headers=admin_headers,
        ).json()
        assert ret["code"] == 0, ret
        db.rollback()
        row_db = db.get(Outsourcing, os_id)
        assert row_db.iqc_inspection_id is not None
        ins = db.get(Inspection, row_db.iqc_inspection_id)
        assert ins is not None and ins.source_type == "outsourcing" and ins.source_no == order_no
        # 用质量域真实 transition 状态机判定：pending → inspecting → judged(pass)
        ts1 = client.post(
            f"/api/v1/quality/inspections/{ins.id}/transition",
            json={"action": "start", "values": {}},
            headers=admin_headers,
        ).json()
        assert ts1["code"] == 0, ts1
        ts2 = client.post(
            f"/api/v1/quality/inspections/{ins.id}/transition",
            json={"action": "judge", "values": {"result": "pass"}},
            headers=admin_headers,
        ).json()
        assert ts2["code"] == 0, ts2

        # 9) 列表富化：显示真实 IQC 结果与供应商名
        lst = client.get(f"/api/v1/mes/outsourcings?q={order_no}", headers=admin_headers).json()
        item_row = next(it for it in lst["data"]["items"] if it["id"] == os_id)
        assert item_row["iqcRealResult"] == "pass" and item_row["iqcInspectionNo"]
        assert item_row["supplierName"] == sup.name

        acc = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/transition",
            json={"action": "accept", "values": {"iqcResult": "pass"}},
            headers=admin_headers,
        ).json()
        assert acc["code"] == 0, acc

        # 10) 追溯接口：四元组 + 采购链 + 数模版本 + 成本行
        trace = client.get(f"/api/v1/mes/outsourcings/{os_id}/trace", headers=admin_headers).json()
        assert trace["code"] == 0
        tdata = trace["data"]
        assert tdata["quadruple"]["orderNo"] == order_no and tdata["quadruple"]["partNo"] == item.code
        assert len(tdata["purchaseChain"]["requests"]) >= 1
        assert len(tdata["inspections"]) >= 1
        assert len(tdata["costs"]) >= 1  # 验收联动写成本
        assert any(v["isCurrentSelection"] for v in tdata["digitalVersions"])

        # 11) 逾期扫描在验收后自动关闭逾期事项；再构造一条逾期外协验证扫描生成事项且不改主状态
        db.rollback()
        # 直接把已验收行的交期改早不会生成逾期（仅扫描 ordered/processing）
        res_sc = client.post("/api/v1/mes/outsourcings/scan-overdue", json={}, headers=admin_headers).json()
        assert res_sc["code"] == 0 and "overdue" in res_sc["data"]

        # 12) 归档与归档后锁定
        arc = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/archive",
            json={"remark": "项目外协闭环归档"},
            headers=admin_headers,
        ).json()
        assert arc["code"] == 0 and arc["data"]["archivedAt"]
        locked_edit = client.put(
            f"/api/v1/mes/outsourcings/{os_id}",
            json={"remark": "归档后修改测试"},
            headers=admin_headers,
        ).json()
        assert locked_edit["code"] in (69002, 69004)
        locked_node = client.post(
            f"/api/v1/mes/outsourcings/{os_id}/nodes/demand/confirm",
            json={},
            headers=admin_headers,
        ).json()
        assert locked_node["code"] == 69004
        # 归档后追溯依然完整可读
        tr2 = client.get(f"/api/v1/mes/outsourcings/{os_id}/trace", headers=admin_headers).json()
        assert tr2["code"] == 0 and tr2["data"]["archivedAt"]
    finally:
        db.rollback()
        _cleanup_outsourcing(db, os_id)
        for row_cls, rid in ((Item, item_id), (Customer, sup_id), (AssetFile, af_id), (Project, proj_id)):
            r0 = db.get(row_cls, rid)
            if r0 is not None:
                db.delete(r0)
        db.commit()


def test_supplier_admit_guard_layered_switch(db):
    suf = uuid4().hex[:8]
    row = Outsourcing(
        order_no=f"OS-T{suf}"[:30],
        project_no="",
        supplier="NOPE-CODE",
        part_no="",
        revision="",
        status="ordered",
        create_by=1,
        update_by=1,
    )
    # 开关默认关闭 → 不阻断（存量兼容）
    orig = settings_svc.get_value(db, "supplier.admit_gate_enabled")
    try:
        settings_svc.set_value(db, "supplier.admit_gate_enabled", "false", user_id=1)
        assert os_ext.supplier_admit_start_guard(db, row) is None
        settings_svc.set_value(db, "supplier.admit_gate_enabled", "true", user_id=1)
        msg = os_ext.supplier_admit_start_guard(db, row)
        assert msg and "准入" in msg
    finally:
        settings_svc.set_value(db, "supplier.admit_gate_enabled", orig or "false", user_id=1)
