"""F06 运输运单段/只追加轨迹/异常闭环与 G-11 维保备件 G-04 出库成本复用测试（0.109.0）。"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

from sqlalchemy import select

from app.modules.asset.maint_models import MaintOrder
from app.modules.asset.models import Item, StockLedger
from app.modules.procurement.models import StockOrder
from app.modules.project.models import Project, ProjectShipment, ProjectShipmentEvent, ProjectShipmentLeg
from app.modules.settings import service as settings_svc
from app.modules.visitor.models import VisitorFreight


def test_shipment_legs_events_guards_and_relations(client, admin_headers, db):
    suf = uuid4().hex[:8]
    p = Project(project_no=f"PJ-SH{suf}"[:32], name=f"发运项目{suf}", status="executing", create_by=1, update_by=1)
    db.add(p)
    db.flush()
    s = ProjectShipment(
        shipment_no=f"FY{uuid4().hex[:10]}"[:32],
        project_id=p.id,
        project_no=p.project_no,
        qty=10,
        status="pending",
        create_by=1,
        update_by=1,
    )
    db.add(s)
    db.flush()
    s_id, p_id = s.id, p.id
    orig_strict = settings_svc.get_value(db, "shipment.strict_sign_gate")
    orig_ready = settings_svc.get_value(db, "shipment.ready_gate_enabled")
    db.commit()

    try:
        # 1) 主四态不动（ship/sign），运单段独立状态
        r = client.post(
            f"/api/v1/project/shipments/{s_id}/legs",
            json={"carrier": "德邦物流", "trackingNo": "DPK999", "vehicleNo": "皖A8888", "destination": "合肥客户现场"},
            headers=admin_headers,
        ).json()
        assert r["code"] == 0 and r["data"]["legNo"].startswith("YD"), r
        leg_id = r["data"]["id"]
        db.expire_all()
        s_db = db.get(ProjectShipment, s_id)
        assert s_db.carrier == "德邦物流" and s_db.tracking_no == "DPK999"

        # 运单段流转 draft → dispatched → in_transit（自动产生 depart 轨迹事件）
        for st in ("dispatched", "in_transit"):
            lr = client.post(
                f"/api/v1/project/shipments/{s_id}/legs/{leg_id}/status",
                json={"status": st, "locationText": "合肥双墩路园区", "description": f"运单进入 {st}"},
                headers=admin_headers,
            ).json()
            assert lr["code"] == 0, lr
        # 非法回退拦截
        bad_lr = client.post(
            f"/api/v1/project/shipments/{s_id}/legs/{leg_id}/status",
            json={"status": "draft"},
            headers=admin_headers,
        ).json()
        assert bad_lr["code"] != 0

        # 发运主单 pending → shipped
        db.commit()
        sh = client.post(
            f"/api/v1/project/shipments/{s_id}/transition",
            json={"action": "ship", "values": {"ship_date": date.today().isoformat()}},
            headers=admin_headers,
        ).json()
        assert sh["code"] == 0, sh

        # 2) 登记破损异常事件（需说明），无 exception_resolved 时严格门禁拒绝签收
        ev_bad = client.post(
            f"/api/v1/project/shipments/{s_id}/events",
            json={"eventType": "damage", "description": "木箱一角破损", "quantity": 1},
            headers=admin_headers,
        ).json()
        assert ev_bad["code"] == 0
        ev_row = ev_bad.get("data") if isinstance(ev_bad.get("data"), dict) else None
        assert ev_row and ev_row["eventType"] == "damage", ev_bad
        dmg_ev_id = ev_row["id"]

        # 只追加表：尝试 PUT/DELETE 事件返回 404/405，绝不修改
        put_ev = client.put(
            f"/api/v1/project/shipments/{s_id}/events/{dmg_ev_id}", json={"description": "篡改"}, headers=admin_headers
        )
        assert put_ev.status_code in (404, 405)
        del_ev = client.delete(f"/api/v1/project/shipments/{s_id}/events/{dmg_ev_id}", headers=admin_headers)
        assert del_ev.status_code in (404, 405)

        settings_svc.set_value(db, "shipment.strict_sign_gate", "true", user_id=1)
        db.commit()

        sign1 = client.post(
            f"/api/v1/project/shipments/{s_id}/transition",
            json={"action": "sign", "values": {"sign_date": date.today().isoformat(), "signer": "客户王经理"}},
            headers=admin_headers,
        ).json()
        assert sign1["code"] != 0, "未闭环破损异常应拦截签收"

        # 3) 追加异常闭环事件（纯追加不改原记录）后再登记足额签收事件 → 签收成功
        res_ev = client.post(
            f"/api/v1/project/shipments/{s_id}/events",
            json={
                "eventType": "exception_resolved",
                "refEventId": dmg_ev_id,
                "description": "已补换新木箱并经客户检查确认无损伤",
            },
            headers=admin_headers,
        ).json()
        assert res_ev["code"] == 0, res_ev

        # 部分签收数量不足仍拦（5 < 10）
        part_ev = client.post(
            f"/api/v1/project/shipments/{s_id}/events",
            json={"eventType": "partial_sign", "quantity": 5, "description": "第一车先到 5 件"},
            headers=admin_headers,
        ).json()
        assert part_ev["code"] == 0
        sign2 = client.post(
            f"/api/v1/project/shipments/{s_id}/transition",
            json={"action": "sign", "values": {"sign_date": date.today().isoformat(), "signer": "客户王经理"}},
            headers=admin_headers,
        ).json()
        assert sign2["code"] != 0 and "部分签收" in sign2["message"], sign2

        # 剩余 5 件签收事件
        full_ev = client.post(
            f"/api/v1/project/shipments/{s_id}/events",
            json={"eventType": "sign", "quantity": 5, "description": "尾批 5 件到齐签收"},
            headers=admin_headers,
        ).json()
        assert full_ev["code"] == 0
        sign3 = client.post(
            f"/api/v1/project/shipments/{s_id}/transition",
            json={"action": "sign", "values": {"sign_date": date.today().isoformat(), "signer": "客户王经理"}},
            headers=admin_headers,
        ).json()
        assert sign3["code"] == 0 and sign3["data"]["status"] == "signed", sign3

        # 原异常事件仍在（只追加不改写）
        evs = client.get(f"/api/v1/project/shipments/{s_id}/events", headers=admin_headers).json()["data"]["items"]
        assert any(e["id"] == dmg_ev_id and e["description"] == "木箱一角破损" for e in evs)

        # 4) 关联货运车辆与派生富化字段、不自动核销样件借还
        fr = VisitorFreight(
            freight_no=f"FR{suf}"[:32],
            shipper_company="测试发货方",
            receiver_name="收货人",
            plate_no="皖A12345",
            driver_name="司机李",
            doc_type="id_card",
            doc_deposited=True,
            phone_deposited=False,
            status="registered",
            source="internal",
            create_by=1,
            update_by=1,
        )
        db.add(fr)
        db.flush()
        fr_id = fr.id
        db.commit()
        lfr = client.post(
            f"/api/v1/project/shipments/{s_id}/freights/link",
            json={"freightId": fr_id},
            headers=admin_headers,
        ).json()
        assert lfr["code"] == 0

        rel = client.get(f"/api/v1/project/shipments/{s_id}/relations", headers=admin_headers).json()["data"]
        assert any(x["plateNo"] == "皖A12345" and x["docDeposited"] is True for x in rel["freights"])
        assert "prototypeLoans" in rel

        detail = client.get(f"/api/v1/project/shipments/{s_id}", headers=admin_headers).json()["data"]
        assert detail["legCount"] == 1 and detail["freightCount"] == 1 and detail["unresolvedExceptionCount"] == 0
        assert "kittingReady" in detail

        # 清理货运关联
        fr_db = db.get(VisitorFreight, fr_id)
        if fr_db:
            db.delete(fr_db)
        db.commit()
    finally:
        db.rollback()
        settings_svc.set_value(db, "shipment.strict_sign_gate", orig_strict or "false", user_id=1)
        settings_svc.set_value(db, "shipment.ready_gate_enabled", orig_ready or "false", user_id=1)
        for e in db.scalars(select(ProjectShipmentEvent).where(ProjectShipmentEvent.shipment_id == s_id)).all():
            db.delete(e)
        for leg in db.scalars(select(ProjectShipmentLeg).where(ProjectShipmentLeg.shipment_id == s_id)).all():
            db.delete(leg)
        for f in db.scalars(select(VisitorFreight).where(VisitorFreight.shipment_id == s_id)).all():
            db.delete(f)
        db.flush()
        for sr_extra in db.scalars(select(ProjectShipment).where(ProjectShipment.project_id == p_id)).all():
            db.delete(sr_extra)
        db.flush()
        p_row = db.get(Project, p_id)
        if p_row is not None:
            db.delete(p_row)
        db.commit()


def test_maint_spare_reqs_via_material_req_and_idempotent_cost(client, admin_headers, db):
    suf = uuid4().hex[:8]
    m = MaintOrder(
        order_no=f"MT{suf}"[:30],
        equipment_no=f"EQ-{suf}",
        order_type="maintain",
        content="更换轴承与滤芯",
        cost=10,
        status="pending",
        create_by=1,
        update_by=1,
    )
    it = Item(
        code=f"BRG-{suf}"[:30],
        name=f"轴承{suf}",
        unit="个",
        status="enabled",
        inspect_status="none",
        frozen_flag=0,
        create_by=1,
        update_by=1,
    )
    db.add_all([m, it])
    db.flush()
    mid, iid = m.id, it.id
    db.commit()
    so_id = None
    req_id = None
    try:
        # 1) 从维保工单生成备件申领单（复用 ast_material_req，source_type='maintenance'）
        r = client.post(
            f"/api/v1/asset/maint-orders/{mid}/spare-reqs",
            json={"items": [{"itemId": iid, "reqQty": 2, "purpose": "主轴轴承更换"}]},
            headers=admin_headers,
        ).json()
        assert r["code"] == 0, r
        data = r.get("data") or {}
        req_id = data.get("id") or (data.get("req") or {}).get("id")
        assert req_id, r

        lst = client.get(f"/api/v1/asset/maint-orders/{mid}/spare-reqs", headers=admin_headers).json()["data"]
        assert len(lst["reqs"]) == 1 and lst["items"][0]["itemId"] == iid and lst["items"][0]["reqQty"] == 2

        # 模拟库房已确认出库写 ast_ledger 流水（StockLedger 为唯一库存账）
        from app.modules.asset.models import MaterialReq

        mr = db.get(MaterialReq, req_id)
        assert mr.source_type == "maintenance" and mr.source_id == mid

        so = StockOrder(
            order_no=f"CK{uuid4().hex[:10]}"[:32],
            order_type="out",
            source_type="material_req",
            source_id=req_id,
            status="confirmed",
            warehouse="",
            create_by=1,
            update_by=1,
        )
        db.add(so)
        db.flush()
        so_id = so.id
        db.add(
            StockLedger(
                direction="out",
                item_id=iid,
                item_code=it.code,
                item_name=it.name,
                quantity=2,
                unit_price=75,
                amount=150,
                biz_type="stock_order",
                biz_id=so.id,
                biz_no=so.order_no,
                reason="stock_out",
                happen_at=__import__("datetime").datetime.now(),
                create_by=1,
                update_by=1,
            )
        )
        db.commit()

        # 2) 重算成本两次幂等（不累加、不重复写库存流水）
        c1 = client.post(f"/api/v1/asset/maint-orders/{mid}/recalc-cost", json={}, headers=admin_headers).json()["data"]
        assert c1["cost"] == 150 and c1["previousCost"] == 10
        c2 = client.post(f"/api/v1/asset/maint-orders/{mid}/recalc-cost", json={}, headers=admin_headers).json()["data"]
        assert c2["cost"] == 150 and c2["previousCost"] == 150
        db.expire_all()
        ledgers = db.scalars(
            select(StockLedger).where(StockLedger.biz_type == "stock_order", StockLedger.biz_id == so_id)
        ).all()
        assert len(ledgers) == 1
    finally:
        db.rollback()
        for sl in (
            db.scalars(
                select(StockLedger).where(StockLedger.biz_type == "stock_order", StockLedger.biz_id == so_id)
            ).all()
            if so_id
            else []
        ):
            db.delete(sl)
        if so_id:
            so_db = db.get(StockOrder, so_id)
            if so_db is not None:
                db.delete(so_db)
        if req_id:
            from app.modules.asset.models import MaterialReq, MaterialReqItem

            for mi in db.scalars(select(MaterialReqItem).where(MaterialReqItem.req_id == req_id)).all():
                db.delete(mi)
            mreq = db.get(MaterialReq, req_id)
            if mreq is not None:
                db.delete(mreq)
        mrow = db.get(MaintOrder, mid)
        if mrow is not None:
            db.delete(mrow)
        irow = db.get(Item, iid)
        if irow is not None:
            db.delete(irow)
        db.commit()
