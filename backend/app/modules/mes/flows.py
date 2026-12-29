"""MES 执行域的状态机（模型中心 0.36.0）。

8 条状态机：油泥批次 / 油泥材料 / 工单 / 工程变更 / 增材 / 涂装 / 齐套 / 外协。

口径：

- **工单开工守卫**：机台的计量已超期禁止开工（`ast_calibration` 由 S4 落表；
  表未落地时按「无校准数据」降级放行 —— 与产能看板的 SAVEPOINT 降级同口径）。
- **工单完工守卫（超规格增强，已拍板）**：首件未判定（`first_piece_result` 空或 `pending`）
  禁止完工 —— 首件不合格还批量做，是模型中心最贵的一类返工。
- **涂装喷涂守卫**：放行单必须 `pass`（规格只校验「填了没」，本仓把承诺的校验落地）。
- **工程变更接审批引擎**：提交 / 批准 / 驳回三条边 `engine_bound=True`，人工流转一律 67007。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.mes.guards import (
    calibration_valid,
    first_piece_judged,
    iqc_passed,
    kitting_no_shortage,
    outsourcing_supplier_admit_guard,
    spray_permit_passed,
    work_order_start_guard,
)

CLAY_BATCH_FLOW = Flow(
    code="mes_clay_batch",
    model="ClayBatch",
    label="油泥批次",
    doc_no_field="clay_batch_no",
    states=("in_progress", "done", "frozen"),
    edges=(
        Edge(
            src="in_progress",
            dst="done",
            action="complete",
            label="批次完成",
            label_key="mes.clayBatch.action.complete",
            perm="mes:clayBatch:complete",
        ),
        Edge(
            src="in_progress",
            dst="frozen",
            action="freeze",
            label="冻结",
            label_key="mes.clayBatch.action.freeze",
            perm="mes:clayBatch:freeze",
        ),
        Edge(
            src="frozen",
            dst="in_progress",
            action="unfreeze",
            label="解冻",
            label_key="mes.clayBatch.action.unfreeze",
            perm="mes:clayBatch:freeze",
        ),
        Edge(
            src="done",
            dst="frozen",
            action="freeze",
            label="回退冻结",
            label_key="mes.clayBatch.action.freeze",
            perm="mes:clayBatch:freeze",
        ),
    ),
)

CLAY_MATERIAL_FLOW = Flow(
    code="mes_clay_material",
    model="ClayMaterial",
    label="油泥材料",
    doc_no_field="material_grade",
    states=("in_stock", "in_use", "recheck", "disabled"),
    edges=(
        Edge(
            src="in_stock",
            dst="in_use",
            action="use",
            label="投用",
            label_key="mes.clayMaterial.action.use",
            perm="mes:clayMaterial:use",
        ),
        Edge(
            src="in_use",
            dst="recheck",
            action="recheck",
            label="送复检",
            label_key="mes.clayMaterial.action.recheck",
            perm="mes:clayMaterial:recheck",
        ),
        Edge(
            src="recheck",
            dst="in_stock",
            action="pass",
            label="复检合格回库",
            label_key="mes.clayMaterial.action.pass",
            perm="mes:clayMaterial:recheck",
            need=("recycle_rate",),
            need_labels={"recycle_rate": "回收率"},
        ),
        Edge(
            src="in_stock",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="mes.clayMaterial.action.disable",
            perm="mes:clayMaterial:disable",
        ),
        Edge(
            src="in_use",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="mes.clayMaterial.action.disable",
            perm="mes:clayMaterial:disable",
        ),
    ),
)

WORK_ORDER_FLOW = Flow(
    code="mes_work_order",
    model="WorkOrder",
    label="工单",
    doc_no_field="work_order_no",
    states=("pending", "in_progress", "done", "paused", "frozen"),
    edges=(
        Edge(
            src="pending",
            dst="in_progress",
            action="start",
            label="开工",
            label_key="mes.workOrder.action.start",
            perm="mes:workOrder:start",
            need=("start_time",),
            need_labels={"start_time": "开工时间"},
            guard=work_order_start_guard,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="in_progress",
            dst="done",
            action="complete",
            label="完工",
            label_key="mes.workOrder.action.complete",
            perm="mes:workOrder:complete",
            need=("end_time", "quantity_good"),
            need_labels={"end_time": "完工时间", "quantity_good": "合格数"},
            guard=first_piece_judged,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="in_progress",
            dst="paused",
            action="pause",
            label="暂停",
            label_key="mes.workOrder.action.pause",
            perm="mes:workOrder:pause",
        ),
        Edge(
            src="paused",
            dst="in_progress",
            action="resume",
            label="复工",
            label_key="mes.workOrder.action.resume",
            perm="mes:workOrder:resume",
            guard=calibration_valid,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="in_progress",
            dst="frozen",
            action="freeze",
            label="异常冻结",
            label_key="mes.workOrder.action.freeze",
            perm="mes:workOrder:freeze",
        ),
        Edge(
            src="frozen",
            dst="in_progress",
            action="unfreeze",
            label="解除冻结",
            label_key="mes.workOrder.action.unfreeze",
            perm="mes:workOrder:unfreeze",
            guard=calibration_valid,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
    ),
)

CHANGE_REQUEST_FLOW = Flow(
    code="mes_change_request",
    model="ChangeRequest",
    label="工程变更",
    doc_no_field="change_no",
    states=("draft", "approving", "approved", "rejected", "closed"),
    edges=(
        Edge(
            src="draft",
            dst="approving",
            action="submit",
            label="提交审批",
            label_key="mes.changeRequest.action.submit",
            perm="mes:changeRequest:submit",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="approved",
            action="approve",
            label="批准",
            label_key="mes.changeRequest.action.approve",
            perm="mes:changeRequest:approve",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            label_key="mes.changeRequest.action.reject",
            perm="mes:changeRequest:reject",
            engine_bound=True,
        ),
        Edge(
            src="rejected",
            dst="draft",
            action="revise",
            label="退回修改",
            label_key="mes.changeRequest.action.revise",
            perm="mes:changeRequest:revise",
        ),
        Edge(
            src="approved",
            dst="closed",
            action="close",
            label="关闭变更",
            label_key="mes.changeRequest.action.close",
            perm="mes:changeRequest:close",
        ),
    ),
)

AM_JOB_FLOW = Flow(
    code="mes_am_job",
    model="AmJob",
    label="增材制造任务",
    doc_no_field="am_job_no",
    states=("queued", "printing", "post_process", "done", "frozen"),
    edges=(
        Edge(
            src="queued",
            dst="printing",
            action="start",
            label="开始打印",
            label_key="mes.amJob.action.start",
            perm="mes:amJob:start",
        ),
        Edge(
            src="printing",
            dst="post_process",
            action="post",
            label="转后处理",
            label_key="mes.amJob.action.post",
            perm="mes:amJob:post",
        ),
        Edge(
            src="post_process",
            dst="done",
            action="complete",
            label="完成",
            label_key="mes.amJob.action.complete",
            perm="mes:amJob:complete",
        ),
        Edge(
            src="queued",
            dst="frozen",
            action="freeze",
            label="冻结",
            label_key="mes.amJob.action.freeze",
            perm="mes:amJob:freeze",
        ),
        Edge(
            src="printing",
            dst="frozen",
            action="freeze",
            label="冻结",
            label_key="mes.amJob.action.freeze",
            perm="mes:amJob:freeze",
        ),
    ),
)

COAT_JOB_FLOW = Flow(
    code="mes_coat_job",
    model="CoatJob",
    label="喷涂烘烤",
    doc_no_field="coat_job_no",
    states=("pending", "spraying", "baking", "done"),
    edges=(
        Edge(
            src="pending",
            dst="spraying",
            action="spray",
            label="开始喷涂",
            label_key="mes.coatJob.action.spray",
            perm="mes:coatJob:spray",
            need=("spray_permit",),
            need_labels={"spray_permit": "喷涂放行"},
            guard=spray_permit_passed,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="spraying",
            dst="baking",
            action="bake",
            label="转烘烤",
            label_key="mes.coatJob.action.bake",
            perm="mes:coatJob:bake",
        ),
        Edge(
            src="baking",
            dst="done",
            action="complete",
            label="完成",
            label_key="mes.coatJob.action.complete",
            perm="mes:coatJob:complete",
            need=("cure_release",),
            need_labels={"cure_release": "固化放行"},
        ),
    ),
)

KITTING_FLOW = Flow(
    code="mes_kitting",
    model="Kitting",
    label="齐套检查",
    doc_no_field="kitting_no",
    states=("shortage", "ready"),
    edges=(
        Edge(
            src="shortage",
            dst="ready",
            action="confirm",
            label="确认齐套",
            label_key="mes.kitting.action.confirm",
            perm="mes:kitting:confirm",
            # FB202612150013：缺件清单未清空不得确认齐套（状态与清单一致性）
            guard=kitting_no_shortage,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="ready",
            dst="shortage",
            action="shortage",
            label="标记缺件",
            label_key="mes.kitting.action.shortage",
            perm="mes:kitting:shortage",
        ),
    ),
)

OUTSOURCING_FLOW = Flow(
    code="mes_outsourcing",
    model="Outsourcing",
    label="外协加工",
    doc_no_field="order_no",
    states=("ordered", "processing", "returned", "accepted"),
    edges=(
        Edge(
            src="ordered",
            dst="processing",
            action="start",
            label="投产",
            label_key="mes.outsourcing.action.start",
            perm="mes:outsourcing:start",
            guard=outsourcing_supplier_admit_guard,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
        Edge(
            src="processing",
            dst="returned",
            action="return",
            label="回厂",
            label_key="mes.outsourcing.action.return",
            perm="mes:outsourcing:return",
        ),
        Edge(
            src="returned",
            dst="accepted",
            action="accept",
            label="验收",
            label_key="mes.outsourcing.action.accept",
            perm="mes:outsourcing:accept",
            need=("iqc_result",),
            need_labels={"iqc_result": "来料检验结论"},
            # FB202612150013：未检先验硬闸门——回查真实来料检验单（判定合格/让步接收才放行）
            guard=iqc_passed,
            guard_code=R.MES_GUARD_BLOCKED,
        ),
    ),
)


def register_mes_flows() -> None:
    """注册本域状态机（幂等）。由 `modelcenter/wiring.py::install()` 显式调用。"""
    register_flows(
        CLAY_BATCH_FLOW,
        CLAY_MATERIAL_FLOW,
        WORK_ORDER_FLOW,
        CHANGE_REQUEST_FLOW,
        AM_JOB_FLOW,
        COAT_JOB_FLOW,
        KITTING_FLOW,
        OUTSOURCING_FLOW,
    )
