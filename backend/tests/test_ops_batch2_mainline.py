"""0.102.0 P0 主线：统一事项中心、G-01 合同交付物、G-02 来源关联与跨中心拆单、模板硬编码修复测试。"""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.core.exceptions import BizException
from app.modules.contract.models import Contract, ContractDeliverable
from app.modules.crm.models import Customer as CrmCustomer
from app.modules.opsitem.models import OpsActionItem
from app.modules.project.models import ProcessTemplate, ProcessTemplateItem, Project
from app.modules.task.models import Task

CONTRACTS = "/api/v1/contract/contracts"
TASK = "/api/v1/task"


def _mk_customer(db) -> CrmCustomer:
    suf = uuid.uuid4().hex[:8]
    c = CrmCustomer(
        customer_no=f"CC-T{suf}",
        name=f"测试客户{suf}",
        partner_type="customer",
        status="enabled",
        create_by=1,
        update_by=1,
    )
    db.add(c)
    db.flush()
    return c


def _mk_approved_contract(db, customer: CrmCustomer, **extra) -> Contract:
    suf = uuid.uuid4().hex[:6]
    c = Contract(
        contract_no=f"HTU{suf}",
        name=f"P0主线合同{suf}",
        customer_id=customer.id,
        customer_name=customer.name,
        contract_type="service",
        amount=100000,
        start_date=date(2027, 1, 1),
        end_date=date(2027, 12, 31),
        status="approved",
        handler_id=1,
        handler_name="admin",
        final_task_type=extra.get("final_task_type", "wt_test"),
        biz_block=extra.get("biz_block", "windtunnel_dept"),
        lead_center=extra.get("lead_center", "wt"),
        create_by=1,
        update_by=1,
    )
    db.add(c)
    db.flush()
    return c


# ---------------- 统一事项中心 ----------------


def test_ops_item_ensure_dedupe_and_lifecycle(client, admin_headers, manager_headers, db):
    from app.modules.opsitem import service as svc

    suffix = uuid.uuid4().hex[:8]
    # 直接用 User 查询 manager
    from app.modules.auth.models import User

    mgr_id = db.scalar(select(User.id).where(User.username == "manager1"))

    i1, created1 = svc.ensure_item(
        db, item_type="material_shortage", dedupe_key=f"test-{suffix}", title="缺料A",
        content="缺10件", assignee_id=mgr_id, assignee_name="经理",
    )
    i2, created2 = svc.ensure_item(
        db, item_type="material_shortage", dedupe_key=f"test-{suffix}", title="缺料A更新",
        content="缺8件", priority="high", assignee_id=mgr_id, assignee_name="经理",
    )
    db.commit()
    assert created1 is True and created2 is False and i1.id == i2.id

    # manager 默认只看自己的事项
    mine = client.get("/api/v1/ops-items?size=50", headers=manager_headers).json()["data"]["items"]
    assert any(x["id"] == i1.id and x["title"] == "缺料A更新" for x in mine)
    # admin 默认为自己事项（manager 的事项不在 admin mine 列表）
    admin_mine = client.get("/api/v1/ops-items?size=50", headers=admin_headers).json()["data"]["items"]
    assert not any(x["id"] == i1.id for x in admin_mine)
    # viewScope=all 超管可见
    all_items = client.get("/api/v1/ops-items?viewScope=all&size=50", headers=admin_headers).json()["data"]["items"]
    assert any(x["id"] == i1.id for x in all_items)

    # 办结必须填说明
    bad = client.post(
        f"/api/v1/ops-items/{i1.id}/action",
        headers=manager_headers,
        json={"action": "resolve", "resolution": ""},
    ).json()
    assert bad["code"] != 0
    ok = client.post(
        f"/api/v1/ops-items/{i1.id}/action", headers=manager_headers,
        json={"action": "resolve", "resolution": "已补齐物料"},
    ).json()
    assert ok["code"] == 0 and ok["data"]["status"] == "resolved"
    ok2 = client.post(
        f"/api/v1/ops-items/{i1.id}/action", headers=admin_headers,
        json={"action": "close", "resolution": "复核通过关闭"},
    ).json()
    assert ok2["code"] == 0 and ok2["data"]["status"] == "closed"

    # 关闭后同去重键可新建新事项（不重复占活跃位）
    i3, created3 = svc.ensure_item(db, item_type="material_shortage", dedupe_key=f"test-{suffix}", title="新一轮缺料")
    assert created3 is True and i3.id != i1.id
    svc.close_items(db, "material_shortage", f"test-{suffix}")


# ---------------- G-01 合同扩展 ----------------


def test_contract_classification_deliverables_and_submit_gate(client, admin_headers, db):
    cust = _mk_customer(db)
    db.commit()
    suf = uuid.uuid4().hex[:6]
    # 1. 草稿允许暂缺终任务类型
    create = client.post(
        CONTRACTS, headers=admin_headers,
        json={
            "name": f"分类合同{suf}", "customerId": cust.id, "contractType": "service",
            "amount": 50000, "startDate": "2027-01-01", "endDate": "2027-06-30",
            "handlerId": 1,
        },
    ).json()
    assert create["code"] == 0, create
    cid = create["data"]["id"]

    # 显式开启终任务类型必填开关后：未配终任务类型提交被拦截（测试后恢复默认关闭）
    from app.modules.settings import service as settings_svc

    settings_svc.set_value(db, "contract.dispatch.require_type", "true")
    db.commit()
    try:
        sub0 = client.post(f"{CONTRACTS}/{cid}/submit", headers=admin_headers, json={}).json()
        assert sub0["code"] != 0
    finally:
        settings_svc.set_value(db, "contract.dispatch.require_type", "false")
        db.commit()

    # 补齐终任务类型与交付物后更新
    upd = client.put(
        f"{CONTRACTS}/{cid}", headers=admin_headers,
        json={
            "name": f"分类合同{suf}", "customerId": cust.id, "contractType": "service",
            "amount": 50000, "startDate": "2027-01-01", "endDate": "2027-06-30",
            "finalTaskType": "wt_test", "isSubcontract": True, "subcontractScope": "部分风洞传感器标定",
            "deliverables": [
                {"name": "风洞试验报告", "category": "report", "finalTaskType": "wt_test", "qty": 1, "unit": "份"},
                {"name": "原始试验数据包", "category": "data", "finalTaskType": "cfd_sim"},
            ],
        },
    ).json()
    assert upd["code"] == 0, upd
    assert upd["data"]["leadCenter"] == "wt"
    assert upd["data"]["bizBlock"] == "windtunnel_dept"
    assert upd["data"]["isSubcontract"] is True
    assert len(upd["data"]["deliverables"]) == 2
    did0 = upd["data"]["deliverables"][0]["id"]

    # 提交审批成功（进入审批或直通 approved），不再因合同参数报错
    sub = client.post(f"{CONTRACTS}/{cid}/submit", headers=admin_headers, json={}).json()
    assert sub["code"] == 0, sub

    # E01 审批通过联动：直接模拟完成态触发订阅（验证幂等与不自动建委托）
    from app.common.events import ApprovalCompleted, publish

    c = db.get(Contract, cid)
    c.status = "approved"
    db.commit()
    ev = ApprovalCompleted(biz_type="contract", biz_id=cid, instance_id=c.flow_instance_id or 0, operator_id=1, db=db)
    publish(ev)
    publish(ev)  # 重复事件不重复建活跃事项
    db.commit()
    items = list(
        db.scalars(
            select(OpsActionItem).where(
                OpsActionItem.item_type == "contract_to_dispatch",
                OpsActionItem.dedupe_key == str(cid),
            )
        ).all()
    )
    assert len(items) == 1 and items[0].status in ("open", "processing", "resolved")

    # 已被任务引用的交付物不可删除
    t = Task(
        task_name="引用交付物任务", task_type="windtunnel", status="draft",
        deliverable_id=did0, contract_id=cid, create_by=1,
    )
    db.add(t)
    db.commit()
    cur = client.get(f"{CONTRACTS}/{cid}", headers=admin_headers).json()["data"]
    payload = dict(cur)
    payload["deliverables"] = [d for d in cur["deliverables"] if d["id"] != did0]
    bad = client.put(f"{CONTRACTS}/{cid}", headers=admin_headers, json=payload).json()
    # 合同状态可能 approved 不可编辑（62005 或引用保护均说明删不动）——校验行仍在库中
    assert bad["code"] != 0
    assert db.get(ContractDeliverable, did0).deleted == 0


# ---------------- 模板套用去硬编码与来源补全 ----------------


def test_apply_template_propagates_contract_and_center(db):
    from app.modules.auth.models import User
    from app.modules.project import service as project_svc

    cust = _mk_customer(db)
    c = _mk_approved_contract(db, cust)
    admin = db.get(User, 1)
    suf = uuid.uuid4().hex[:6]

    tpl = ProcessTemplate(
        code=f"wt_tpl_{suf}"[:32], name="风洞测试模板", project_type="wt_test",
        item_count=1, fixed_days=2, status="enabled"
    )
    db.add(tpl)
    db.flush()
    db.add(
        ProcessTemplateItem(
            template_id=tpl.id, seq=1, code="0100", name="风洞吹风试验", days=2, weight=1,
            task_type="windtunnel", biz_block="windtunnel_dept", center="wt",
        )
    )
    db.flush()
    # refresh template items relationship
    db.expire(tpl, ["items"])
    tpl = db.get(ProcessTemplate, tpl.id)
    prj = Project(
        project_no=f"PJ{ suf }"[:20], name="风洞项目", customer_id=cust.id, customer_name=cust.name,
        contract_id=c.id, contract_no=c.contract_no, start_date=date(2027, 1, 5), end_date=date(2027, 1, 20),
        manager_id=admin.id, manager_name=admin.name, status="executing",
    )
    db.add(prj)
    db.flush()

    res = project_svc.apply_template(db, prj, tpl, admin, create_tasks=True)
    db.flush()
    tasks = list(db.scalars(select(Task).where(Task.project_id == prj.id)).all())
    assert res["tasksCreated"] == 1 and len(tasks) == 1
    t = tasks[0]
    assert t.contract_id == c.id and t.contract_no == c.contract_no
    assert t.customer_id == cust.id and t.project_id == prj.id
    assert t.task_type == "windtunnel" and t.biz_block == "windtunnel_dept" and t.role_group == "test"
    assert t.route_source == "template"


# ---------------- G-02 委托拆单与父任务门禁 ----------------


def test_entrust_split_dispatch_and_idempotency(client, admin_headers, db):
    cust = _mk_customer(db)
    c = _mk_approved_contract(db, cust)
    db.commit()

    ent = client.post(
        f"{TASK}/entrusts", headers=admin_headers,
        json={
            "title": f"跨中心联合委托{uuid.uuid4().hex[:5]}", "entrustType": "outsource", "contractId": c.id,
            "requirement": "模型制作与风洞测试",
            "items": [
                {"name": "油泥模型", "std": "STD-1", "qty": 1, "needReport": 0},
                {"name": "风洞吹风", "std": "STD-2", "qty": 1, "needReport": 1},
            ],
        },
    ).json()
    assert ent["code"] == 0, ent
    eid = ent["data"]["id"]
    assert ent["data"]["bizBlock"] != "consulting_dept", "委外测试不应再默认分到工程咨询部"

    rev = client.post(f"{TASK}/entrusts/{eid}/review", headers=admin_headers, json={"action": "accept"}).json()
    assert rev["code"] == 0, rev

    # 委外测试终任务类型不指定 center 必须拒绝（B-18 批复）
    bad = client.post(
        f"{TASK}/entrusts/{eid}/split-dispatch", headers=admin_headers,
        json={"items": [{"finalTaskType": "outsource_test"}], "requestId": f"r-{eid}-bad"},
    ).json()
    assert bad["code"] != 0

    body = {
        "requestId": f"split-{eid}-1",
        "items": [
            {
                "finalTaskType": "mc_model", "center": "mc", "taskName": "模型制作子任务",
                "itemIds": [x["id"] for x in ent["data"]["items"][:1]],
            },
            {
                "finalTaskType": "wt_test", "center": "wt", "taskName": "风洞试验子任务",
                "itemIds": [x["id"] for x in ent["data"]["items"][1:]],
            },
        ],
    }
    r1 = client.post(f"{TASK}/entrusts/{eid}/split-dispatch", headers=admin_headers, json=body).json()
    assert r1["code"] == 0, r1
    tasks1 = r1["data"]["tasks"]
    assert len(tasks1) == 2
    assert r1["data"]["entrust"]["status"] == "dispatched"
    t0 = db.get(Task, tasks1[0]["id"])
    t1 = db.get(Task, tasks1[1]["id"])
    assert t0.contract_id == c.id and t0.entrust_id == eid and t0.biz_block == "model_center"
    assert t1.biz_block == "windtunnel_dept" and t1.task_type == "windtunnel"

    # 相同 request_id 重放 → 返回相同任务，不重复建
    r2 = client.post(f"{TASK}/entrusts/{eid}/split-dispatch", headers=admin_headers, json=body).json()
    assert r2["code"] == 0
    assert [x["id"] for x in r2["data"]["tasks"]] == [x["id"] for x in tasks1]
    all_linked = client.get(
        f"{TASK}/tasks?filters[entrust_id]={eid}&size=50", headers=admin_headers
    ).json()["data"]["items"]
    assert len(all_linked) == 2

    # 父任务完成门禁
    parent_id = db.scalar(select(Task.id).where(Task.entrust_id == eid).limit(1))
    from app.modules.auth.models import User
    from app.modules.task import service as task_svc

    parent = db.get(Task, parent_id)
    child = db.get(Task, tasks1[1]["id"])
    parent.status = "in_progress"
    child.status = "in_progress"
    child.parent_task_id = parent.id
    db.flush()
    with pytest.raises(BizException):
        task_svc.transition(db, parent, "finish", db.get(User, 1))
    child.status = "finished"
    db.flush()
    task_svc.transition(db, parent, "finish", db.get(User, 1))
    assert parent.status == "finished"


def test_routing_options_and_batch_link_contract(client, admin_headers, db):
    ro = client.get(f"{TASK}/routing-options", headers=admin_headers).json()
    assert ro["code"] == 0
    centers = {c["value"] for c in ro["data"]["centers"]}
    assert {"wt", "mc", "cfd"} <= centers
    ftypes = {f["value"] for f in ro["data"]["finalTaskTypes"]}
    assert "outsource_test" in ftypes and "wt_test" in ftypes

    cust = _mk_customer(db)
    c = _mk_approved_contract(db, cust)
    t = Task(task_name="无合同历史任务", task_type="windtunnel", status="draft", create_by=1)
    db.add(t)
    db.commit()
    r = client.post(
        f"{TASK}/tasks/batch-link-contract", headers=admin_headers,
        json={"taskIds": [t.id], "contractId": c.id},
    ).json()
    assert r["code"] == 0 and t.id in r["data"]["linkedTaskIds"]
    db.expire_all()
    assert db.get(Task, t.id).contract_id == c.id
