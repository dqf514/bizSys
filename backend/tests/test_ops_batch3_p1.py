"""0.103.0 P1：工作日历排程、物料预留防超分与申领发料核销、工具仪器借用与逾期扫描、风洞/CFD 模板测试。"""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.modules.production import calendar as cal_mod

CAL = {
    "workdays": [1, 2, 3, 4, 5],
    "dayStart": "08:00",
    "dayEnd": "17:00",
    "breakStart": "12:00",
    "breakEnd": "13:00",
    "holidays": [],
}


def test_calendar_work_hours_and_weekend_skip():
    cal = cal_mod.parse_calendar(CAL)
    # 2027-01-04 是周一
    mon = datetime(2027, 1, 4, 8, 0)
    end12 = cal_mod.add_work_hours(mon, 12, cal)
    # 周一 8h 工作完到 17:00，周二再 4h → 周二 12:00（午休 12-13 前刚好满 4h）
    assert end12 == datetime(2027, 1, 5, 12, 0)
    # 周五 14:00 + 4h：周五剩 3h（14-17），下周一补 1h → 周一 09:00
    fri = datetime(2027, 1, 8, 14, 0)
    end_fri = cal_mod.add_work_hours(fri, 4, cal)
    assert end_fri == datetime(2027, 1, 11, 9, 0)


def test_calendar_holiday_skipped():
    cfg = dict(CAL, holidays=["2027-01-05"])
    cal = cal_mod.parse_calendar(cfg)
    mon = datetime(2027, 1, 4, 8, 0)
    end12 = cal_mod.add_work_hours(mon, 12, cal)
    # 周二 01-05 是节假日跳过 → 周三 12:00
    assert end12 == datetime(2027, 1, 6, 12, 0)


def test_pick_tasks_excludes_draft_in_auto_pool(db):
    from app.modules.production.service import pick_tasks
    from app.modules.project.models import Project
    from app.modules.task.models import Task

    suf = uuid.uuid4().hex[:6]
    prj = Project(
        project_no=f"PP{suf}",
        name="排期池测试",
        status="executing",
        start_date=date(2027, 5, 1),
        end_date=date(2027, 6, 30),
    )
    db.add(prj)
    db.flush()
    t_draft = Task(task_name=f"草稿不排{suf}", task_type="model", status="draft", project_id=prj.id)
    t_run = Task(task_name=f"在制可排{suf}", task_type="model", status="in_progress", project_id=prj.id)
    db.add_all([t_draft, t_run])
    db.flush()
    # 把 WBS 挂到 prj_project_task 让 project_id 过滤可查到（直接用 task 日期范围 + statuses 默认按项目查走 WBS 桥）
    # 通过项目 WBS 过滤只取本项目任务验证默认状态池
    from app.modules.project.models import ProjectTask

    db.add_all(
        [
            ProjectTask(project_id=prj.id, task_id=t_draft.id, task_name=t_draft.task_name, status="pending"),
            ProjectTask(project_id=prj.id, task_id=t_run.id, task_name=t_run.task_name, status="pending"),
        ]
    )
    db.flush()
    got_ids = {x.id for x in pick_tasks(db, project_id=prj.id)}
    assert t_run.id in got_ids and t_draft.id not in got_ids
    # 显式勾选 task_ids 时允许预排草稿
    got_explicit = {x.id for x in pick_tasks(db, task_ids=[t_draft.id, t_run.id])}
    assert t_draft.id in got_explicit and t_run.id in got_explicit


def _mk_item_with_stock(db, qty: float):
    from app.modules.asset.models import Item, StockLedger

    suf = uuid.uuid4().hex[:6]
    it = Item(code=f"WL-U{suf}", name=f"排程耗材{suf}", unit="件", safety_stock=0, status="enabled")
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
            operator_id=1,
        )
    )
    db.flush()
    return it


def test_reservation_prevents_cross_plan_overbooking_and_outbound_release(db, client, admin_headers):
    from app.modules.asset import material_service as mat_svc
    from app.modules.production import service as prod_svc
    from app.modules.task.models import Task, TaskAssignment

    it = _mk_item_with_stock(db, 100)
    suf = uuid.uuid4().hex[:6]
    t1 = Task(task_name=f"预留任务1{suf}", task_type="model", status="in_progress", owner_id=1, owner_name="admin")
    t2 = Task(task_name=f"预留任务2{suf}", task_type="model", status="in_progress", owner_id=1, owner_name="admin")
    db.add_all([t1, t2])
    db.flush()
    for t in (t1, t2):
        db.add(
            TaskAssignment(
                task_id=t.id,
                dimension="material",
                material_id=it.id,
                resource_id=it.id,
                resource_name=it.name,
                qty=80 if t is t1 else 50,
                unit="件",
                status="pending",
            )
        )
    db.flush()

    from app.modules.auth.models import User

    admin_user = db.get(User, 1)
    plan_a, rows_a = prod_svc.generate_plan(db, [t1], f"方案A{suf}", date.today(), admin_user)
    assert plan_a.status == "draft"
    plan_a_id = plan_a.id
    db.commit()
    # 草稿未发布前预留未生效
    assert mat_svc.reserved_qty(db, it.id) == 0

    pub_a = client.post(f"/api/v1/production/plans/{plan_a_id}/publish", headers=admin_headers).json()
    assert pub_a["code"] == 0, pub_a
    db.commit()  # 结束 REPEATABLE READ 旧快照
    assert mat_svc.available_stock(db, it.id) == 20.0

    # 方案 B 需要 50，可用只剩 20 → 生成冲突行，且产生缺料事项
    plan_b, rows_b = prod_svc.generate_plan(db, [t2], f"方案B{suf}", date.today(), admin_user)
    db.commit()
    assert any(r.resource_type == "material" and r.status == "conflict" for r in rows_b)
    items = list(
        db.scalars(
            select(mat_svc.OpsActionItem).where(
                mat_svc.OpsActionItem.item_type == "material_shortage",
                mat_svc.OpsActionItem.biz_id == it.id,
                mat_svc.OpsActionItem.status.in_(("open", "processing")),
            )
        ).all()
    )
    assert items, "缺料应生成 material_shortage 协调事项"

    # 冲突方案不带 confirmPartial 发布必须被拒绝（不再静默跳过）
    plan_b_id = plan_b.id
    rej = client.post(f"/api/v1/production/plans/{plan_b_id}/publish", headers=admin_headers).json()
    assert rej["code"] != 0
    ok_part = client.post(
        f"/api/v1/production/plans/{plan_b_id}/publish?confirmPartial=true", headers=admin_headers
    ).json()
    assert ok_part["code"] == 0, ok_part
    db.rollback()

    # 申领 50 → 提交（无定义默认直通待出库）→ 生成出库单 → 确认出库回写与预留核销不双扣
    req = client.post(
        "/api/v1/asset/material-reqs",
        headers=admin_headers,
        json={
            "taskId": t1.id,
            "warehouseName": "测试库",
            "items": [{"itemId": it.id, "reqQty": 50}],
        },
    ).json()
    assert req["code"] == 0, req
    rid = req["data"]["id"]
    sub = client.post(f"/api/v1/asset/material-reqs/{rid}/submit", headers=admin_headers).json()
    assert sub["code"] == 0 and sub["data"]["status"] == "approved", sub

    outb = client.post(f"/api/v1/asset/material-reqs/{rid}/create-outbound", headers=admin_headers).json()
    assert outb["code"] == 0, outb
    oid = outb["data"]["stockOrderId"]
    # 再点一次幂等返回同一出库单
    outb2 = client.post(f"/api/v1/asset/material-reqs/{rid}/create-outbound", headers=admin_headers).json()
    assert outb2["data"]["stockOrderId"] == oid

    conf = client.post(f"/api/v1/procurement/stock-orders/{oid}/confirm", headers=admin_headers).json()
    assert conf["code"] == 0, conf

    from app.modules.asset.models import MaterialReq

    db.expire_all()
    db.rollback()  # 结束 HTTP 前开启的旧事务快照
    r_obj = db.get(MaterialReq, rid)
    assert r_obj.status == "issued"
    # 库存从 100 变 50，预留从 80 核销 50 变 30 → 可用量 = 50 - 30 = 20（绝不双扣成负数或错算）
    assert mat_svc.item_stock(db, it.id) == 50.0
    assert mat_svc.reserved_qty(db, it.id) == 30.0
    assert abs(mat_svc.available_stock(db, it.id) - 20.0) < 1e-6


def test_tool_loan_instrument_task_link_and_overdue_scan(client, admin_headers, db):
    from app.modules.asset.metrology_models import MetrologyInstrument
    from app.modules.opsitem import service as ops_svc
    from app.modules.opsitem.models import OpsActionItem
    from app.modules.task.models import Task

    suf = uuid.uuid4().hex[:6]
    inst = MetrologyInstrument(
        instrument_no=f"JL-U{suf}",
        instrument_name=f"扭矩扳手{suf}",
        status="qualified",
        next_date=date.today() + timedelta(days=60),
        cycle_months=12,
    )
    inst_short = MetrologyInstrument(
        instrument_no=f"JL-S{suf}",
        instrument_name=f"临期量具{suf}",
        status="qualified",
        next_date=date.today() + timedelta(days=3),
        cycle_months=12,
    )
    db.add_all([inst, inst_short])
    task = Task(
        task_name=f"借用关联任务{suf}",
        task_type="model",
        status="in_progress",
        owner_id=1,
        owner_name="admin",
        task_no=f"RW{suf}"[:20],
    )
    db.add(task)
    db.flush()
    tid = task.id
    # 预先放一条待借用事项
    ops_svc.ensure_item(
        db,
        item_type="tool_borrow",
        dedupe_key=f"{tid}:instrument:{inst.id}",
        title="待借扭矩扳手",
        assignee_id=1,
        notify=False,
    )
    db.commit()

    # 有效期不足覆盖借用期拒绝
    bad_due = client.post(
        "/api/v1/asset/tool-loans",
        headers=admin_headers,
        json={
            "targetType": "instrument",
            "instrumentId": inst_short.id,
            "taskId": tid,
            "dueDate": (date.today() + timedelta(days=20)).isoformat(),
        },
    ).json()
    assert bad_due["code"] != 0

    ok = client.post(
        "/api/v1/asset/tool-loans",
        headers=admin_headers,
        json={
            "targetType": "instrument",
            "instrumentId": inst.id,
            "taskId": tid,
            "dueDate": (date.today() + timedelta(days=10)).isoformat(),
        },
    ).json()
    assert ok["code"] == 0, ok
    lid = ok["data"]["id"]
    assert ok["data"]["toolName"] == inst.instrument_name and ok["data"]["taskId"] == tid

    # 待借用事项已自动关闭
    ops_rows = list(db.scalars(select(OpsActionItem).where(OpsActionItem.item_type == "tool_borrow")).all())
    assert any(r.dedupe_key == f"{tid}:instrument:{inst.id}" and r.status == "closed" for r in ops_rows)

    # 未归还再次借出被拦截
    dup = client.post(
        "/api/v1/asset/tool-loans",
        headers=admin_headers,
        json={
            "targetType": "instrument",
            "instrumentId": inst.id,
            "dueDate": (date.today() + timedelta(days=10)).isoformat(),
        },
    ).json()
    assert dup["code"] != 0

    # 回拨应还日期为 3 天前 → 逾期扫描生成 tool_overdue 事项
    from app.modules.asset.models import ToolLoan

    loan_row = db.get(ToolLoan, lid)
    loan_row.due_date = date.today() - timedelta(days=3)
    db.commit()
    scan = client.post("/api/v1/asset/tool-loans/scan-overdue", headers=admin_headers).json()
    assert scan["code"] == 0 and scan["data"]["overdue"] >= 1
    ov_items = list(
        db.scalars(
            select(OpsActionItem).where(OpsActionItem.item_type == "tool_overdue", OpsActionItem.biz_id == lid)
        ).all()
    )
    assert ov_items

    ret = client.post(
        f"/api/v1/asset/tool-loans/{lid}/return", headers=admin_headers, json={"returnCondition": "good"}
    ).json()
    assert ret["code"] == 0 and ret["data"]["status"] == "returned" and ret["data"]["returnCondition"] == "good"


def test_wt_template_apply_and_batch_recalc_revision(client, admin_headers, db):
    from app.modules.auth.models import User
    from app.modules.production.models import PlanRevision
    from app.modules.project import service as project_svc
    from app.modules.project.models import ProcessTemplate, Project
    from app.modules.task.models import Task

    r = client.get("/api/v1/project/templates/wt_std", headers=admin_headers).json()
    assert r["code"] == 0 and len(r["data"]["items"]) == 9
    assert r["data"]["items"][0]["taskType"] == "windtunnel" and r["data"]["items"][0]["center"] == "wt"
    r2 = client.get("/api/v1/project/templates/cfd_std", headers=admin_headers).json()
    assert r2["code"] == 0 and len(r2["data"]["items"]) == 8

    tpl = db.scalar(select(ProcessTemplate).where(ProcessTemplate.code == "wt_std"))
    prj = Project(
        project_no=f"PJW{uuid.uuid4().hex[:5]}",
        name="风洞甘特测试",
        start_date=date(2027, 3, 1),
        end_date=date(2027, 4, 15),
        status="executing",
        dept_id=None,
    )
    db.add(prj)
    db.flush()
    admin = db.get(User, 1)
    res = project_svc.apply_template(db, prj, tpl, admin, create_tasks=True)
    assert res["tasksCreated"] == 9
    tasks = list(db.scalars(select(Task).where(Task.project_id == prj.id)).all())
    assert all(t.task_type == "windtunnel" and t.biz_block == "windtunnel_dept" for t in tasks)

    # 手工改期 → dirtyFlag=1 + PlanRevision 快照 → 局部重算
    from app.modules.production.models import ProdPlan, ProdSchedule

    plan = ProdPlan(
        plan_no=f"PLR{uuid.uuid4().hex[:6]}", name="改期重算测试", plan_date=date.today(), status="draft", create_by=1
    )
    db.add(plan)
    db.flush()
    t0 = tasks[0]
    sr = ProdSchedule(
        schedule_no=f"SCR{uuid.uuid4().hex[:6]}",
        plan_id=plan.id,
        plan_no_text=plan.plan_no,
        task_id=t0.id,
        task_no=t0.task_no or "",
        task_name=t0.task_name,
        resource_type="equipment",
        resource_id=888881 + int(uuid.uuid4().int % 1000),
        resource_name="风洞试验段",
        quantity=1,
        unit="小时",
        plan_start=datetime(2098, 5, 4, 9, 0),
        plan_end=datetime(2098, 5, 4, 17, 0),
        duration_hours=8,
        seq=1,
        status="scheduled",
        create_by=1,
    )
    db.add(sr)
    db.commit()
    pid = plan.id

    ed = client.put(
        f"/api/v1/production/plans/{pid}/schedules/batch",
        headers=admin_headers,
        json={
            "changeReason": "业主临时调整",
            "rows": [{"id": sr.id, "planStart": "2098-05-06 09:00:00", "planEnd": "2098-05-06 17:00:00"}],
        },
    ).json()
    assert ed["code"] == 0 and ed["data"]["dirtyFlag"] == 1
    revs = list(db.scalars(select(PlanRevision).where(PlanRevision.plan_id == pid)).all())
    assert revs

    rc = client.post(
        f"/api/v1/production/plans/{pid}/recalc", headers=admin_headers, json={"version": ed["data"]["version"]}
    ).json()
    assert rc["code"] == 0 and rc["data"]["dirtyFlag"] == 0

    # 发布后可创建修订版
    pub = client.post(f"/api/v1/production/plans/{pid}/publish", headers=admin_headers, json={}).json()
    assert pub["code"] == 0, pub
    rv = client.post(f"/api/v1/production/plans/{pid}/revisions", headers=admin_headers, json={}).json()
    assert rv["code"] == 0 and rv["data"]["basePlanId"] == pid and rv["data"]["revisionNo"] == 2
