"""0.101.0：项目管控迁入模型中心、事件开关去死开关、审批类型目录与库存跨入口防重复测试。"""

import uuid
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.common.events import SchedulePlanPublished, registered_switches, subscribe, switch_key, unsubscribe
from app.core.exceptions import BizException
from app.modules.admin.models import Notify
from app.modules.auth.models import User

BASE_TASK = "/api/v1/task"


def test_nav_bizprojects_moved_under_model_center(client, admin_headers):
    from scripts.migrate_nav_zones import main as migrate_nav

    migrate_nav()
    tree = client.get("/api/v1/admin/menus/tree", headers=admin_headers).json()["data"]

    def find(nodes, name):
        for n in nodes:
            if n["name"] == name:
                return n
            r = find(n.get("children") or [], name)
            if r:
                return r
        return None

    biz = find(tree, "BizSystem")
    mc = find(tree, "ModelCenter")
    biz_children = [c["name"] for c in biz["children"]]
    mc_children = [c["name"] for c in mc["children"]]
    assert "BizProjects" not in biz_children
    assert "BizProjects" in mc_children
    assert mc_children.index("BizProjects") == mc_children.index("McProject") + 1
    bp = find(tree, "BizProjects")
    assert [c["name"] for c in bp["children"]] == [
        "Projects",
        "ProjectQuotes",
        "RateCards",
        "ProcessTemplates",
        "ProjectReviews",
        "CostLedger",
        "ProjectClosures",
    ]


def test_schedule_and_task_event_switches_registered():
    switches = {s["key"] for s in registered_switches()}
    assert switch_key("SchedulePlanPublished", "notify.plan") in switches
    assert switch_key("TaskCompleted", "notify.done") in switches


def test_approval_biz_types_endpoint_covers_bindings(client, admin_headers):
    r = client.get("/api/v1/approval/biz-types", headers=admin_headers).json()
    assert r["code"] == 0, r
    values = {x["value"] for x in r["data"]}
    labels = {x["value"]: x["label"] for x in r["data"]}
    for expected in (
        "oa",
        "contract",
        "task",
        "project_quote",
        "mc_change_request",
        "mc_project_closure",
        "hr_authorization",
    ):
        assert expected in values
    assert labels["project_quote"] and labels["project_quote"] != "project_quote"


def test_task_completed_event_notifies_owner(db):
    from app.modules.task import service as task_svc
    from app.modules.task.models import Task

    manager_id = db.scalar(select(User.id).where(User.username == "manager1"))
    admin_user = db.get(User, 1)
    assert manager_id and admin_user
    t = Task(
        task_no=f"RWU{uuid.uuid4().hex[:8]}",
        task_name="finish event unit",
        task_type="windtunnel",
        status="in_progress",
        owner_id=manager_id,
        owner_name="manager1",
        priority=5,
        create_by=manager_id,
        update_by=manager_id,
    )
    db.add(t)
    db.flush()
    task_svc.transition(db, t, "finish", admin_user)
    db.flush()
    assert t.status == "finished"
    notes = list(db.scalars(select(Notify).where(Notify.biz_type == "task", Notify.biz_id == t.id)).all())
    assert any(n.user_id == manager_id and "已完成" in (n.title or "") for n in notes)


def test_publish_plan_emits_schedule_plan_published(client, admin_headers, db):
    from app.modules.production.models import ProdPlan, ProdSchedule

    suf = uuid.uuid4().hex[:6]
    plan = ProdPlan(
        plan_no=f"PLT{suf}",
        name="发布事件测试方案",
        plan_date=date.today(),
        status="draft",
        auto_generated=1,
        task_count=1,
        conflict_count=0,
        create_by=1,
        update_by=1,
    )
    db.add(plan)
    db.flush()
    row = ProdSchedule(
        schedule_no=f"SCT{suf}",
        plan_id=plan.id,
        plan_no_text=plan.plan_no,
        task_id=None,
        task_no="",
        task_name="测试行",
        resource_type="equipment",
        resource_id=int(uuid.uuid4().int % 1000000000) + 1000000,
        resource_code="EQ-TEST",
        resource_name="测试设备",
        quantity=1,
        unit="小时",
        plan_start=datetime(2099, 1, 1, 9, 0),
        plan_end=datetime(2099, 1, 1, 17, 0),
        duration_hours=8,
        priority=5,
        seq=1,
        status="scheduled",
        source="auto",
        create_by=1,
        update_by=1,
    )
    db.add(row)
    db.commit()

    fired = []

    def spy(ev):
        fired.append(ev.plan_id)

    subscribe(SchedulePlanPublished, spy)
    try:
        r = client.post(f"/api/v1/production/plans/{plan.id}/publish", headers=admin_headers, json={}).json()
    finally:
        unsubscribe(SchedulePlanPublished, spy)
    assert r["code"] == 0, r
    assert fired == [plan.id]


def test_stock_cross_entry_receipt_qty_deducted(db):
    from app.modules.asset.models import PurchaseOrder as AssetPO
    from app.modules.asset.models import Receipt, ReceiptItem
    from app.modules.procurement.models import (
        PurchaseContract,
        PurchaseRequest,
        PurchaseRequestItem,
        StockOrder,
    )
    from app.modules.procurement.router import _assert_stock_in_within_contract

    suf = uuid.uuid4().hex[:6]
    item_name = f"耗材{suf}"
    req = PurchaseRequest(
        request_no=f"PR{suf}",
        title="跨入口防重测试",
        status="approved",
        items=[PurchaseRequestItem(item_name=item_name, spec="S1", unit="件", quantity=10)],
    )
    db.add(req)
    db.flush()
    c = PurchaseContract(
        contract_no=f"CG{suf}",
        name="跨入口合同",
        request_id=req.id,
        request_no=req.request_no,
        supplier_id=1,
        amount=100,
        status="approved",
    )
    db.add(c)
    db.flush()
    po = AssetPO(
        order_no=f"PO{suf}",
        title="资产订单",
        contract_id=c.id,
        contract_no=c.contract_no or "",
        supplier_id=1,
        order_date=date.today(),
        status="confirmed",
    )
    db.add(po)
    db.flush()
    rec = Receipt(
        receipt_no=f"YS{suf}",
        order_id=po.id,
        order_no=po.order_no,
        status="accepted",
        warehouse_name="主仓",
    )
    db.add(rec)
    db.flush()
    db.add(
        ReceiptItem(
            receipt_id=rec.id,
            item_name=item_name,
            spec="S1",
            unit="件",
            quantity=8,
            qualified_qty=8,
        )
    )
    db.commit()

    o = StockOrder(order_no=f"RK{suf}", order_type="in", contract_id=c.id, status="registered")
    body = SimpleNamespace(
        contract_id=c.id,
        items=[SimpleNamespace(item_name=item_name, spec="S1", quantity=3)],
    )
    with pytest.raises(BizException):
        _assert_stock_in_within_contract(db, o, body)

    body_ok = SimpleNamespace(
        contract_id=c.id,
        items=[SimpleNamespace(item_name=item_name, spec="S1", quantity=2)],
    )
    _assert_stock_in_within_contract(db, o, body_ok)
