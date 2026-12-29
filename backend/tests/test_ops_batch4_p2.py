"""0.104.0 P2：齐套自动核算与人工解锁/失效回退、六维校核、安全联锁 guard、维保自动计划与周期回写测试。"""

import uuid
from datetime import date, timedelta

from sqlalchemy import select

from app.modules.asset.models import Item, StockLedger
from app.modules.task.models import Task, TaskAssignment


def _mk_stock_item(db, qty: float):
    suf = uuid.uuid4().hex[:6]
    it = Item(code=f"KIT{suf}"[:20], name=f"齐套物料{suf}", unit="件")
    db.add(it)
    db.flush()
    db.add(
        StockLedger(
            direction="in",
            item_id=it.id,
            item_code=it.code,
            item_name=it.name,
            unit="件",
            quantity=qty,
            reason="manual",
            biz_type="test",
        )
    )
    db.flush()
    return it


def test_kitting_auto_recalc_confirm_and_invalidation(client, admin_headers, db):
    from app.modules.mes.models import Kitting

    it = _mk_stock_item(db, 20)
    task = Task(
        task_name="齐套测试任务",
        task_type="model",
        status="in_progress",
        plan_finish_date=date.today() + timedelta(days=30),
    )
    db.add(task)
    db.flush()
    db.add(
        TaskAssignment(
            task_id=task.id,
            dimension="material",
            material_id=it.id,
            resource_id=it.id,
            qty=30,
            unit="件",
            status="pending",
        )
    )
    # 纯文本方法行 → 产生 unknown 未校核项
    db.add(
        TaskAssignment(
            task_id=task.id,
            dimension="method",
            resource_name="手工配方法说明",
            status="pending",
        )
    )
    suf = uuid.uuid4().hex[:6]
    kit = Kitting(
        kitting_no=f"KTU{suf}",
        project_no=f"PRJ{suf}",
        status="shortage",
        checker="admin",
        check_date=date.today(),
        task_id=task.id,
    )
    db.add(kit)
    db.commit()
    kid = kit.id

    r1 = client.post(f"/api/v1/mes/kittings/{kid}/recalc", headers=admin_headers).json()
    assert r1["code"] == 0, r1
    assert r1["data"]["result"]["fail"] >= 1 and r1["data"]["result"]["unknown"] >= 1
    assert r1["data"]["kitting"]["status"] == "shortage"
    lines = client.get(f"/api/v1/mes/kittings/{kid}/lines", headers=admin_headers).json()["data"]["items"]
    assert any(x["checkDim"] == "material" and x["checkResult"] == "fail" for x in lines)

    # 仍有 fail 物料缺口时 confirm-kit 必须拒绝
    c1 = client.post(f"/api/v1/mes/kittings/{kid}/confirm-kit", headers=admin_headers, json={}).json()
    assert c1["code"] != 0

    # 补足库存 + unknown 未确认时不传 acknowledgeUnknown 仍拒绝，传 True 后人工确认成功解锁
    db.add(
        StockLedger(
            direction="in",
            item_id=it.id,
            item_code=it.code,
            item_name=it.name,
            unit="件",
            quantity=20,
            reason="manual",
            biz_type="test",
        )
    )
    db.commit()
    db.rollback()
    c2 = client.post(
        f"/api/v1/mes/kittings/{kid}/confirm-kit", headers=admin_headers, json={"acknowledgeUnknown": False}
    ).json()
    assert c2["code"] != 0, "存在 unknown 未勾知情确认不应自动放行"

    c3 = client.post(
        f"/api/v1/mes/kittings/{kid}/confirm-kit",
        headers=admin_headers,
        json={"acknowledgeUnknown": True, "note": "已核对方法说明为内部作业指导，允许开工"},
    ).json()
    assert c3["code"] == 0 and c3["data"]["status"] == "ready", c3

    # 齐套后资源再次失效（库存大量出库）→ 重算自动退回 shortage
    db.rollback()
    db.add(
        StockLedger(
            direction="out",
            item_id=it.id,
            item_code=it.code,
            item_name=it.name,
            unit="件",
            quantity=80,
            reason="out",
            biz_type="test",
        )
    )
    db.commit()
    db.rollback()
    r2 = client.post(f"/api/v1/mes/kittings/{kid}/recalc", headers=admin_headers).json()
    assert r2["code"] == 0 and r2["data"]["kitting"]["status"] == "shortage"

    # 工单开工齐套联锁（开关开启时 kitting shortage 拦截、ready 放行）
    from app.modules.mes.guards import work_order_start_guard
    from app.modules.mes.models import WorkOrder
    from app.modules.settings import service as settings_svc

    wo = WorkOrder(work_order_no=f"MOU{suf}", project_no=kit.project_no, status="pending", machine_id="")
    settings_svc.set_value(db, "mes.workorder.require_kitting", "true")
    db.commit()
    admin_user = db.get(__import__("app.modules.auth.models", fromlist=["User"]).User, 1)
    try:
        block_msg = work_order_start_guard(db, wo, admin_user, {})
        assert block_msg and "齐套" in block_msg
        kit.status = "ready"
        db.commit()
        assert work_order_start_guard(db, wo, admin_user, {}) is None
    finally:
        settings_svc.set_value(db, "mes.workorder.require_kitting", "false")
        db.commit()
    assert kit.id == kid


def test_six_m_check_and_assignment_doc_binding(client, admin_headers, db):
    from app.modules.asset.metrology_models import MetrologyInstrument
    from app.modules.quality.models import ControlledDoc

    inst = MetrologyInstrument(
        instrument_no=f"JLM{uuid.uuid4().hex[:6]}",
        instrument_name="超期扭力计",
        status="qualified",
        next_date=date.today() - timedelta(days=2),
    )
    doc = ControlledDoc(
        doc_no=f"QCD{uuid.uuid4().hex[:5]}"[:32],
        doc_name="风洞测量作业指导书",
        status="approved",
        expire_date=date.today() + timedelta(days=365),
    )
    task = Task(
        task_name="六维校核测试任务",
        task_type="windtunnel",
        status="in_progress",
        owner_id=1,
        plan_finish_date=date.today() + timedelta(days=5),
    )
    db.add_all([inst, doc, task])
    db.flush()
    tid = task.id
    doc_id = doc.id
    inst_id = inst.id
    db.commit()

    a1 = client.post(
        f"/api/v1/task/tasks/{tid}/assignments",
        headers=admin_headers,
        json={"dimension": "method", "resourceName": "风洞测量作业指导书", "docId": doc_id},
    ).json()
    # method 维度不是 MASTER_DIMENSIONS，apply_resource 允许文本 resourceName
    assert a1["code"] == 0, a1
    assert a1["data"]["docId"] == doc_id

    a2 = client.post(
        f"/api/v1/task/tasks/{tid}/assignments",
        headers=admin_headers,
        json={"dimension": "test", "resourceName": "扭力测量", "instrumentId": inst_id},
    ).json()
    assert a2["code"] == 0, a2
    assert a2["data"]["instrumentId"] == inst_id

    r = client.post("/api/v1/production/six-m-check", headers=admin_headers, json={"taskIds": [tid]}).json()
    assert r["code"] == 0, r
    item = r["data"]["items"][0]
    keys = {d["key"] for d in item["dimensions"]}
    assert keys == {"man", "machine", "material", "method", "env", "measure"}
    by_key = {d["key"]: d for d in item["dimensions"]}
    assert by_key["method"]["status"] == "pass", by_key["method"]
    assert by_key["measure"]["status"] == "fail", by_key["measure"]
    assert by_key["env"]["status"] == "unknown", "未配置环境参数不得自动判满足"
    assert item["overall"] == "fail"


def test_maint_auto_plan_idempotent_and_cycle_writeback(db):
    from app.common.events import DocumentStatusChanged, publish
    from app.modules.asset.equipment_models import Equipment
    from app.modules.asset.maint_jobs import auto_generate_maint_plans
    from app.modules.asset.maint_models import MaintOrder

    suf = uuid.uuid4().hex[:6]
    eq = Equipment(
        equipment_no=f"EQM{suf}",
        name=f"保养测试设备{suf}",
        category="wind_tunnel",
        status="running",
        maintain_cycle_days=30,
        next_maintain_date=date.today() + timedelta(days=2),
    )
    db.add(eq)
    db.flush()

    res1 = auto_generate_maint_plans(db, lead_days=7)
    db.commit()
    assert res1["created"] >= 1
    res2 = auto_generate_maint_plans(db, lead_days=7)
    assert res2["created"] == 0, "已有未关闭保养工单时重复生成必须幂等跳过"

    mo = db.scalar(
        select(MaintOrder).where(MaintOrder.equipment_no == eq.equipment_no, MaintOrder.order_type == "maintain")
    )
    assert mo is not None and mo.equipment_id == eq.id and mo.status == "pending"

    # 模拟工单完工到 done → 回写设备上次保养日与下次保养日（+30 天）
    today = date.today()
    mo.end_date = today
    mo.status = "done"
    db.flush()
    publish(
        DocumentStatusChanged(
            biz_type="ast_maint_order",
            biz_id=mo.id,
            doc_label=mo.order_no,
            from_status="in_progress",
            to_status="done",
            operator_id=1,
            db=db,
        )
    )
    db.flush()
    db.refresh(eq)
    assert eq.last_maintain_date == today
    assert eq.next_maintain_date == today + timedelta(days=30)
