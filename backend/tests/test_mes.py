"""MES 执行域的 HTTP 口径（模型中心 0.36.0）。

覆盖八类单据（油泥批次 / 油泥材料 / 工单 / 工程变更 / 增材 / 涂装 / 齐套 / 外协）：

- 取号（`CB` / `WO` / `ECR` / `AM` / `CJ` / `KT` / `OS`）与唯一键（材料牌号）；
- **过程取证设备只接受受控设备**（`personal` 服务端硬拒，不把「拦截」当枚举值落库）；
- **首件未判定禁止完工**（超规格增强，已拍板）—— 判定必须先落库，完工请求里带不算；
- **喷涂放行必须是「通过」**（`need` 只保证填了，守卫保证填的是通过）；
- 工程变更接审批引擎：提交 / 批准 / 驳回三条边 engine-bound（人工流转 67007、
  `transitions` 不输出），`POST …/submit` 走 `registry.submit_flow`（不允许人工直通），
  批准后由 `on_approved` 给同项目在制工单打异常标记，驳回把意见写回 `reject_reason`；
- `/counts` `/meta` 静态路径不被 `/{rid}` 吃掉。
"""

from __future__ import annotations

import uuid

import pytest
from conftest import approve_instance
from sqlalchemy import select

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.crm.models import Customer
from app.modules.project.models import ProjectCostLedger

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/mes"


# ---------------- helpers ----------------


@pytest.fixture(scope="module")
def supplier_no():
    """外协单的供应商是硬引用（`crm_customer` 且 `partner_type ∈ supplier/both`）。"""
    db = SessionLocal()
    try:
        no = f"SUP{SUF}"
        db.add(Customer(customer_no=no, name=f"测试供应商_{SUF}", partner_type="supplier"))
        db.commit()
        return no
    finally:
        db.close()


def _mk_project(client, headers) -> dict:
    r = client.post(
        "/api/v1/project/projects",
        headers=headers,
        json={"name": f"MES 用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _create(client, headers, path: str, body: dict) -> dict:
    r = client.post(f"{BASE}{path}", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _transition(client, headers, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


def _reject_instance(biz_type: str, biz_id: int, comment: str) -> None:
    """直接驳回某单据的待办（与 HTTP 待办接口等价，不受「谁能看见待办」影响）。"""
    from app.modules.approval import service as approval
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        for t in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
            inst = db.get(ApprovalInstance, t.instance_id)
            if inst and inst.biz_type == biz_type and inst.biz_id == biz_id:
                approval.reject(db, t.id, db.get(User, t.assignee_id), comment)
                db.commit()
                return
        raise AssertionError(f"no pending task for {biz_type}/{biz_id}")
    finally:
        db.close()


def _cost_rows(source_type: str, source_no: str) -> list[ProjectCostLedger]:
    db = SessionLocal()
    try:
        return list(
            db.scalars(
                select(ProjectCostLedger).where(
                    ProjectCostLedger.source_type == source_type,
                    ProjectCostLedger.source_no == source_no,
                    ProjectCostLedger.deleted == 0,
                )
            ).all()
        )
    finally:
        db.close()


# ---------------- 油泥 ----------------


def test_clay_batch_numbering_and_capture_device_blocked(client, admin_headers):
    project = _mk_project(client, admin_headers)

    # 「私人设备（拦截）」是规格里的选项，本仓不把它当枚举值落库 —— 服务端硬拒
    r = client.post(
        f"{BASE}/clay-batches",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "captureDevice": "personal"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 项目不存在（硬引用）
    r = client.post(f"{BASE}/clay-batches", headers=admin_headers, json={"projectNo": "PJ-NOPE"}).json()
    assert r["code"] == R.MES_REF_INVALID, r

    batch = _create(
        client,
        admin_headers,
        "/clay-batches",
        {
            "projectNo": project["projectNo"],
            "coreMaterial": "wood",
            "processStep": "clay_apply",
            "captureDevice": "controlled",
            "laborHour": 6.5,
        },
    )
    assert batch["clayBatchNo"].startswith("CB"), batch
    assert batch["status"] == "in_progress"

    r = _transition(client, admin_headers, "/clay-batches", batch["id"], "complete")
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    # 完工后锁定
    r = client.put(f"{BASE}/clay-batches/{batch['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r

    # 冻结 / 解冻
    other = _create(client, admin_headers, "/clay-batches", {"projectNo": project["projectNo"]})
    r = _transition(client, admin_headers, "/clay-batches", other["id"], "freeze")
    assert r["code"] == 0 and r["data"]["status"] == "frozen", r
    r = _transition(client, admin_headers, "/clay-batches", other["id"], "unfreeze")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r


def test_clay_material_unique_and_recheck(client, admin_headers):
    grade = f"CLAY-{SUF}"
    row = _create(client, admin_headers, "/clay-materials", {"materialGrade": grade, "lotNo": "L1", "stockKg": 50})
    assert row["status"] == "in_stock"

    # 牌号唯一（牌号是采购侧物理标识，不取号）
    r = client.post(f"{BASE}/clay-materials", headers=admin_headers, json={"materialGrade": grade}).json()
    assert r["code"] == R.MES_DUPLICATE, r

    r = _transition(client, admin_headers, "/clay-materials", row["id"], "use")
    assert r["code"] == 0 and r["data"]["status"] == "in_use", r
    r = _transition(client, admin_headers, "/clay-materials", row["id"], "recheck")
    assert r["code"] == 0 and r["data"]["status"] == "recheck", r

    # 复检合格回库必须填回收率
    r = _transition(client, admin_headers, "/clay-materials", row["id"], "pass")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/clay-materials", row["id"], "pass", {"recycleRate": 12.5})
    assert r["code"] == 0 and r["data"]["status"] == "in_stock", r
    assert float(r["data"]["recycleRate"]) == 12.5

    r = _transition(client, admin_headers, "/clay-materials", row["id"], "disable")
    assert r["code"] == 0 and r["data"]["status"] == "disabled", r
    r = client.put(f"{BASE}/clay-materials/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r


# ---------------- 工单 ----------------


def test_work_order_first_piece_guard(client, admin_headers):
    project = _mk_project(client, admin_headers)
    wo = _create(
        client,
        admin_headers,
        "/work-orders",
        {"projectNo": project["projectNo"], "partNo": "", "machineId": "M01", "processStepNo": "10"},
    )
    assert wo["workOrderNo"].startswith("WO"), wo
    assert wo["status"] == "pending" and wo["anomalyFlag"] == "no"
    assert wo["firstPieceResult"] == ""

    # 开工必须填开工时间
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "start")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "start", {"startTime": "2026-12-01 08:00"})
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 首件未判定 → 完工被守卫拦（69004）。先把 `need` 字段补齐，让出参走到守卫这一层
    # （`transitions_out` 的判定顺序是 权限 → 缺必填 → 守卫，缺必填会先盖住守卫原因）。
    r = client.put(
        f"{BASE}/work-orders/{wo['id']}",
        headers=admin_headers,
        json={"endTime": "2026-12-01 18:00", "quantityGood": 3},
    ).json()
    assert r["code"] == 0, r
    items = client.get(f"{BASE}/work-orders/{wo['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    complete = next(i for i in items if i["action"] == "complete")
    assert complete["allowed"] is False and "首件" in complete["reason"], complete
    r = _transition(
        client,
        admin_headers,
        "/work-orders",
        wo["id"],
        "complete",
        {"endTime": "2026-12-01 18:00", "quantityGood": 3},
    )
    assert r["code"] == R.MES_GUARD_BLOCKED, r

    # 完工请求里带首件判定不算 —— 判定必须先落库
    r = _transition(
        client,
        admin_headers,
        "/work-orders",
        wo["id"],
        "complete",
        {"endTime": "2026-12-01 18:00", "quantityGood": 3, "firstPieceResult": "pass"},
    )
    assert r["code"] == R.MES_GUARD_BLOCKED, r

    r = client.put(
        f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"firstPieceResult": "pass"}
    ).json()
    assert r["code"] == 0, r

    r = _transition(
        client,
        admin_headers,
        "/work-orders",
        wo["id"],
        "complete",
        {"endTime": "2026-12-01 18:00", "quantityGood": 3, "quantityScrap": 1},
    )
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    assert r["data"]["quantityGood"] == 3

    # 完工联动：幂等写一条 0 值人工成本行（金额待核价）
    rows = _cost_rows("work_order", wo["workOrderNo"])
    assert len(rows) == 1
    assert float(rows[0].amount) == 0
    assert rows[0].cost_type == "labor"

    # 完工后锁定
    r = client.put(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r


def test_work_order_pause_freeze_and_refs(client, admin_headers):
    project = _mk_project(client, admin_headers)

    # 引用数模必须「资产码 + 版本号」组合存在
    r = client.post(
        f"{BASE}/work-orders",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "assetId": "AF-NOPE", "assetRevision": "A"},
    ).json()
    assert r["code"] == R.MES_REF_INVALID, r

    wo = _create(client, admin_headers, "/work-orders", {"projectNo": project["projectNo"], "machineId": "M01"})
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "start", {"startTime": "2026-12-01 08:00"})
    assert r["code"] == 0, r

    # 暂停 / 冻结没填原因时补兜底文案（非 critical）
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "pause")
    assert r["code"] == 0 and r["data"]["status"] == "paused", r
    assert "暂停" in r["data"]["holdReason"]

    r = _transition(client, admin_headers, "/work-orders", wo["id"], "resume")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 兜底文案只在原因为空时补 —— 先清空再冻结，才能看到「冻结」那句
    r = client.put(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"holdReason": ""}).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "freeze")
    assert r["code"] == 0 and r["data"]["status"] == "frozen", r
    assert "冻结" in r["data"]["holdReason"]

    # 冻结态禁删（locked_states）
    r = client.delete(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers).json()
    assert r["code"] == R.MES_INVALID_STATE, r

    r = _transition(client, admin_headers, "/work-orders", wo["id"], "unfreeze")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r


# ---------------- 工程变更（接审批引擎） ----------------


def test_change_request_engine_bound_and_approval(client, admin_headers):
    project = _mk_project(client, admin_headers)
    wo = _create(client, admin_headers, "/work-orders", {"projectNo": project["projectNo"]})

    # flow_instance_id / reject_reason 不在字段规格里 —— PUT 改不了（防伪造审批状态）
    r = client.post(
        f"{BASE}/change-requests",
        headers=admin_headers,
        json={
            "projectNo": project["projectNo"],
            "changeSource": "customer",
            "changeContent": "前保分缝改 3.5mm",
            "scope": "bom",
            "flowInstanceId": 1,
        },
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    ecr = _create(
        client,
        admin_headers,
        "/change-requests",
        {
            "projectNo": project["projectNo"],
            "changeSource": "customer",
            "changeContent": "前保分缝改 3.5mm",
            "scope": "bom",
            "riskLevel": "medium",
            "ctqImpact": "yes",
        },
    )
    assert ecr["changeNo"].startswith("ECR"), ecr
    assert ecr["status"] == "draft"

    # engine-bound 的边不输出，人工流转一律 67007
    items = client.get(f"{BASE}/change-requests/{ecr['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    assert items == []
    r = _transition(client, admin_headers, "/change-requests", ecr["id"], "submit")
    assert r["code"] == R.MC_TRANSITION_ENGINE_BOUND, r

    # 提交审批走 registry.submit_flow（pass_through=False：流程定义必须存在）
    r = client.post(f"{BASE}/change-requests/{ecr['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"
    assert r["data"]["flowInstanceId"]

    approve_instance("mc_change_request", ecr["id"], times=2)

    after = client.get(f"{BASE}/change-requests/{ecr['id']}", headers=admin_headers).json()["data"]
    assert after["status"] == "approved"

    # 批准副作用：同项目在制工单打异常标记
    wo_after = client.get(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers).json()["data"]
    assert wo_after["anomalyFlag"] == "yes"

    r = _transition(client, admin_headers, "/change-requests", ecr["id"], "close")
    assert r["code"] == 0 and r["data"]["status"] == "closed", r


def test_change_request_freezes_in_progress_work_order(client, admin_headers):
    """FB202612150013：ECN 批准后**在制**工单自动冻结（不再只是「仅供参考」打标记）。"""
    project = _mk_project(client, admin_headers)
    wo = _create(client, admin_headers, "/work-orders", {"projectNo": project["projectNo"]})
    r = _transition(client, admin_headers, "/work-orders", wo["id"], "start", {"startTime": "2026-12-16 08:00"})
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    ecr = _create(
        client,
        admin_headers,
        "/change-requests",
        {
            "projectNo": project["projectNo"],
            "changeSource": "internal",
            "changeContent": "前保分缝改 3.5mm（冻结验证）",
            "scope": "bom",
            "riskLevel": "medium",
        },
    )
    r = client.post(f"{BASE}/change-requests/{ecr['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    approve_instance("mc_change_request", ecr["id"], times=2)

    wo_after = client.get(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers).json()["data"]
    assert wo_after["anomalyFlag"] == "yes"
    assert wo_after["status"] == "frozen", wo_after
    assert ecr["changeNo"][:6] in (wo_after.get("holdReason") or ""), wo_after.get("holdReason")

    # 冻结态 = locked_states：禁编辑（复核前不得按旧数模继续干）
    r = client.put(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r


def test_change_request_rejected_writes_reason(client, admin_headers):
    project = _mk_project(client, admin_headers)
    ecr = _create(
        client,
        admin_headers,
        "/change-requests",
        {
            "projectNo": project["projectNo"],
            "changeSource": "internal",
            "changeContent": "工艺路线调整",
            "scope": "process",
        },
    )
    r = client.post(f"{BASE}/change-requests/{ecr['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    _reject_instance("mc_change_request", ecr["id"], "风险评估不充分，退回补充 FMEA")

    after = client.get(f"{BASE}/change-requests/{ecr['id']}", headers=admin_headers).json()["data"]
    assert after["status"] == "rejected"
    assert after["rejectReason"] == "风险评估不充分，退回补充 FMEA"

    # 驳回后可退回修改 → 重新提交
    r = _transition(client, admin_headers, "/change-requests", ecr["id"], "revise")
    assert r["code"] == 0 and r["data"]["status"] == "draft", r


# ---------------- 增材 / 涂装 ----------------


def test_am_job_flow(client, admin_headers):
    project = _mk_project(client, admin_headers)
    job = _create(
        client,
        admin_headers,
        "/am-jobs",
        {
            "projectNo": project["projectNo"],
            "amProcessType": "sla",
            "sliceFileNo": "SL-001",
            "shrinkComp": 0.3,
        },
    )
    assert job["amJobNo"].startswith("AM"), job
    assert job["status"] == "queued"

    r = _transition(client, admin_headers, "/am-jobs", job["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "printing", r
    r = _transition(client, admin_headers, "/am-jobs", job["id"], "post")
    assert r["code"] == 0 and r["data"]["status"] == "post_process", r
    r = _transition(client, admin_headers, "/am-jobs", job["id"], "complete")
    assert r["code"] == 0 and r["data"]["status"] == "done", r


def test_coat_job_spray_permit_guard(client, admin_headers):
    project = _mk_project(client, admin_headers)
    job = _create(
        client,
        admin_headers,
        "/coat-jobs",
        {"projectNo": project["projectNo"], "paintColorNo": "RAL-9005", "filmThickness": 35},
    )
    assert job["coatJobNo"].startswith("CJ"), job

    # 放行单必须填
    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "spray")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    # 填了但不通过 → 守卫拦
    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "spray", {"sprayPermit": "fail"})
    assert r["code"] == R.MES_GUARD_BLOCKED, r
    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "spray", {"sprayPermit": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "spraying", r

    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "bake")
    assert r["code"] == 0 and r["data"]["status"] == "baking", r
    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "complete")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/coat-jobs", job["id"], "complete", {"cureRelease": "CR-01"})
    assert r["code"] == 0 and r["data"]["status"] == "done", r


# ---------------- 齐套 / 外协 ----------------


def test_kitting_flow(client, admin_headers):
    project = _mk_project(client, admin_headers)
    kit = _create(
        client,
        admin_headers,
        "/kittings",
        {"projectNo": project["projectNo"], "shortageList": "缺 2 件前保", "checkDate": "2026-12-01"},
    )
    assert kit["kittingNo"].startswith("KT"), kit
    # 新建即缺件，齐套要显式走流转
    assert kit["status"] == "shortage"

    # FB202612150013：缺件清单未清空不得确认齐套（状态与清单一致性守卫）
    r = _transition(client, admin_headers, "/kittings", kit["id"], "confirm")
    assert r["code"] == R.MES_GUARD_BLOCKED, r

    # 清空缺件清单后才能确认
    r = client.put(f"{BASE}/kittings/{kit['id']}", headers=admin_headers, json={"shortageList": ""}).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/kittings", kit["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "ready", r

    # FB202612150013：齐套态不允许再写回非空缺件清单（要改先走「标记缺件」边）
    r = client.put(f"{BASE}/kittings/{kit['id']}", headers=admin_headers, json={"shortageList": "又缺了"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r

    r = _transition(client, admin_headers, "/kittings", kit["id"], "shortage")
    assert r["code"] == 0 and r["data"]["status"] == "shortage", r
    # 回到缺件态后清单可再改
    r = client.put(f"{BASE}/kittings/{kit['id']}", headers=admin_headers, json={"shortageList": "缺 1 件"}).json()
    assert r["code"] == 0, r


def test_outsourcing_flow_and_cost(client, admin_headers, supplier_no):
    project = _mk_project(client, admin_headers)

    r = client.post(
        f"{BASE}/outsourcings",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "supplier": "SUP-NOPE", "partNo": ""},
    ).json()
    assert r["code"] == R.MES_REF_INVALID, r

    order = _create(
        client,
        admin_headers,
        "/outsourcings",
        {
            "projectNo": project["projectNo"],
            "supplier": supplier_no,
            "content": "前保 CNC 精加工",
            "qty": 2,
            "price": 1200.5,
            "promisedDate": "2026-12-20",
        },
    )
    assert order["orderNo"].startswith("OS"), order
    assert order["status"] == "ordered"

    r = _transition(client, admin_headers, "/outsourcings", order["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "processing", r
    r = _transition(client, admin_headers, "/outsourcings", order["id"], "return")
    assert r["code"] == 0 and r["data"]["status"] == "returned", r

    # 验收必须给来料检验结论
    r = _transition(client, admin_headers, "/outsourcings", order["id"], "accept")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r

    # FB202612150013：未检先验被禁止——没有来料检验单，直接给结论也拦（69004）
    r = _transition(client, admin_headers, "/outsourcings", order["id"], "accept", {"iqcResult": "pass"})
    assert r["code"] == R.MES_GUARD_BLOCKED, r
    # 结论填「待检」同样拦
    r = _transition(client, admin_headers, "/outsourcings", order["id"], "accept", {"iqcResult": "pending"})
    assert r["code"] == R.MES_GUARD_BLOCKED, r

    # 建一张已判定「合格」的来料检验单（source_type=outsourcing + source_no=单号，回厂联动同口径）
    from app.modules.quality.models import Inspection

    db = SessionLocal()
    try:
        db.add(
            Inspection(
                inspection_no=f"IQC{SUF}OS",
                inspection_type="iqc",
                project_no=project["projectNo"],
                source_type="outsourcing",
                source_no=order["orderNo"],
                status="judged",
                result="pass",
            )
        )
        db.commit()
    finally:
        db.close()

    r = _transition(client, admin_headers, "/outsourcings", order["id"], "accept", {"iqcResult": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "accepted", r

    # 验收联动：幂等写一条外协成本行
    rows = _cost_rows("outsourcing", order["orderNo"])
    assert len(rows) == 1
    assert rows[0].cost_type == "outsourced"
    assert float(rows[0].amount) == 1200.5

    r = client.put(f"{BASE}/outsourcings/{order['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.MES_INVALID_STATE, r


def test_static_paths_and_counts(client, admin_headers):
    r = client.get(f"{BASE}/work-orders/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "pending", "in_progress", "done", "paused", "frozen"}

    r = client.get(f"{BASE}/work-orders/meta", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["flow"] == "mes_work_order"
    assert "first_piece_result" in r["data"]["options"]

    # 白名单外的列被忽略（不 500）
    r = client.get(f"{BASE}/work-orders?filters[not_a_column]=1&sort=nope:desc", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 未知字段直接拒
    r = client.post(f"{BASE}/kittings", headers=admin_headers, json={"nope": 1}).json()
    assert r["code"] == R.GENERIC_PARAM, r


# ---------------- 0.62.0 制造域任务关联（FB202612170001 P1-1） ----------------


@pytest.fixture(scope="module")
def task_ids():
    """一条进行中任务（可引用）+ 一条已停止任务（refs task_id 的 blocked 口径）。

    任务编号提交审批才发放（草稿 task_no 为空），关联键是 task_task.id ——
    这里直插模型造数，与 supplier_no fixture 同模式。
    """
    from app.modules.task.models import Task

    db = SessionLocal()
    try:
        active = Task(task_name=f"关联用例任务_{SUF}", status="in_progress")
        stopped = Task(task_name=f"已停止任务_{SUF}", status="stopped")
        db.add_all([active, stopped])
        db.commit()
        return {"active": active.id, "stopped": stopped.id}
    finally:
        db.close()


def test_work_order_task_link(client, admin_headers, task_ids):
    project = _mk_project(client, admin_headers)

    # 有效任务 → taskId 落库并回显（ref_select 产出的字符串 id 转 INT 写回）
    wo = _create(
        client,
        admin_headers,
        "/work-orders",
        {
            "projectNo": project["projectNo"],
            "partNo": "",
            "machineId": "M01",
            "processStepNo": "10",
            "taskId": str(task_ids["active"]),
        },
    )
    assert wo["taskId"] == task_ids["active"], wo

    # 不存在的任务 id → 硬引用错误
    r = client.post(
        f"{BASE}/work-orders",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "taskId": "999999999"},
    ).json()
    assert r["code"] == R.MES_REF_INVALID, r

    # 已停止的任务不可被新单据引用
    r = client.post(
        f"{BASE}/work-orders",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "taskId": str(task_ids["stopped"])},
    ).json()
    assert r["code"] == R.MES_REF_INVALID, r

    # 按 task_id 过滤（filter_cols 白名单内）
    r = client.get(
        f"{BASE}/work-orders?filters[task_id]={task_ids['active']}", headers=admin_headers
    ).json()
    assert r["code"] == 0 and r["data"]["total"] >= 1, r
    assert all(row["taskId"] == task_ids["active"] for row in r["data"]["items"])

    # 更新：提交空值 = 解除关联
    r = client.put(
        f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"taskId": ""}
    ).json()
    assert r["code"] == 0 and r["data"]["taskId"] is None, r


def test_clay_batch_and_change_request_task_link(client, admin_headers, task_ids):
    project = _mk_project(client, admin_headers)

    batch = _create(
        client,
        admin_headers,
        "/clay-batches",
        {"projectNo": project["projectNo"], "taskId": str(task_ids["active"])},
    )
    assert batch["taskId"] == task_ids["active"], batch

    ecr = _create(
        client,
        admin_headers,
        "/change-requests",
        {
            "projectNo": project["projectNo"],
            "changeSource": "customer",
            "changeContent": "任务关联用例",
            "scope": "bom",
            "taskId": str(task_ids["active"]),
        },
    )
    assert ecr["taskId"] == task_ids["active"], ecr

    # 无效任务 id 在变更单上同样被拦
    r = client.post(
        f"{BASE}/change-requests",
        headers=admin_headers,
        json={
            "projectNo": project["projectNo"],
            "changeSource": "customer",
            "changeContent": "任务关联用例",
            "scope": "bom",
            "taskId": "999999999",
        },
    ).json()
    assert r["code"] == R.MES_REF_INVALID, r
