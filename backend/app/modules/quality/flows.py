"""质量体系域的状态机（模型中心 0.37.0）。

6 条状态机：检验 / 受控文件 / 不合格品 NCR / CAPA / 内审 / 质量 KPI。

口径：

- **检验判定守卫**：结论为不合格时必须先填「不合格处置」（`nc_handling`），否则判定被拦 ——
  判定后按处置生成 NCR 的联动（E09）靠的就是这一列。
- **CAPA 结案守卫**：验证结论必须是「通过」，否则不得结案（8D 的 D8 不是走过场）。
- **受控文件接审批引擎**：提交 / 批准 / 驳回三条边 `engine_bound=True`，人工流转一律 67007；
  「退回修改」与「作废」是人工边。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.quality.guards import capa_verify_passed, nc_handling_required

INSPECTION_FLOW = Flow(
    code="qms_inspection",
    model="Inspection",
    label="检验单",
    doc_no_field="inspection_no",
    states=("pending", "inspecting", "judged"),
    edges=(
        Edge(
            src="pending",
            dst="inspecting",
            action="start",
            label="开始检验",
            label_key="quality.inspection.action.start",
            perm="quality:inspection:start",
        ),
        Edge(
            src="inspecting",
            dst="judged",
            action="judge",
            label="判定",
            label_key="quality.inspection.action.judge",
            perm="quality:inspection:judge",
            need=("result",),
            need_labels={"result": "检验结论"},
            guard=nc_handling_required,
            guard_code=R.QMS_GUARD_BLOCKED,
        ),
        Edge(
            src="judged",
            dst="inspecting",
            action="reopen",
            label="重新检验",
            label_key="quality.inspection.action.reopen",
            perm="quality:inspection:judge",
        ),
    ),
)

CONTROLLED_DOC_FLOW = Flow(
    code="qms_controlled_doc",
    model="ControlledDoc",
    label="受控文件",
    doc_no_field="doc_no",
    states=("draft", "approving", "approved", "rejected", "void"),
    edges=(
        Edge(
            src="draft",
            dst="approving",
            action="submit",
            label="提交审批",
            label_key="quality.doc.action.submit",
            perm="quality:doc:submit",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="approved",
            action="approve",
            label="批准",
            label_key="quality.doc.action.approve",
            perm="quality:doc:approve",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            label_key="quality.doc.action.reject",
            perm="quality:doc:reject",
            engine_bound=True,
        ),
        Edge(
            src="rejected",
            dst="draft",
            action="revise",
            label="退回修改",
            label_key="quality.doc.action.revise",
            perm="quality:doc:revise",
        ),
        Edge(
            src="approved",
            dst="void",
            action="void",
            label="作废",
            label_key="quality.doc.action.void",
            perm="quality:doc:void",
        ),
    ),
)

NONCONFORMITY_FLOW = Flow(
    code="qms_nonconformity",
    model="Nonconformity",
    label="不合格品",
    doc_no_field="ncr_no",
    states=("open", "analyzing", "rectified", "verified", "closed"),
    edges=(
        Edge(
            src="open",
            dst="analyzing",
            action="analyze",
            label="启动分析",
            label_key="quality.ncr.action.analyze",
            perm="quality:ncr:analyze",
        ),
        Edge(
            src="analyzing",
            dst="rectified",
            action="rectify",
            label="完成整改",
            label_key="quality.ncr.action.rectify",
            perm="quality:ncr:rectify",
            need=("disposition",),
            need_labels={"disposition": "处置方式"},
        ),
        Edge(
            src="rectified",
            dst="verified",
            action="verify",
            label="验证",
            label_key="quality.ncr.action.verify",
            perm="quality:ncr:verify",
            need=("verify_result",),
            need_labels={"verify_result": "验证结论"},
        ),
        Edge(
            src="verified",
            dst="analyzing",
            action="back",
            label="验证不通过退回",
            label_key="quality.ncr.action.back",
            perm="quality:ncr:verify",
        ),
        Edge(
            src="verified",
            dst="closed",
            action="close",
            label="关闭",
            label_key="quality.ncr.action.close",
            perm="quality:ncr:close",
        ),
    ),
)

CAPA_FLOW = Flow(
    code="qms_capa",
    model="Capa",
    label="纠正预防措施",
    doc_no_field="capa_no",
    states=("open", "analyzing", "implemented", "verified", "closed"),
    edges=(
        Edge(
            src="open",
            dst="analyzing",
            action="analyze",
            label="启动 8D 分析",
            label_key="quality.capa.action.analyze",
            perm="quality:capa:analyze",
        ),
        Edge(
            src="analyzing",
            dst="implemented",
            action="implement",
            label="措施实施完成",
            label_key="quality.capa.action.implement",
            perm="quality:capa:implement",
        ),
        Edge(
            src="implemented",
            dst="verified",
            action="verify",
            label="验证",
            label_key="quality.capa.action.verify",
            perm="quality:capa:verify",
            need=("verify_result",),
            need_labels={"verify_result": "验证结论"},
        ),
        Edge(
            src="verified",
            dst="implemented",
            action="back",
            label="验证不通过退回",
            label_key="quality.capa.action.back",
            perm="quality:capa:verify",
        ),
        Edge(
            src="verified",
            dst="closed",
            action="close",
            label="结案",
            label_key="quality.capa.action.close",
            perm="quality:capa:close",
            guard=capa_verify_passed,
            guard_code=R.QMS_GUARD_BLOCKED,
        ),
    ),
)

INTERNAL_AUDIT_FLOW = Flow(
    code="qms_internal_audit",
    model="InternalAudit",
    label="内部审核",
    doc_no_field="audit_no",
    states=("planned", "auditing", "reported", "verified", "closed"),
    edges=(
        Edge(
            src="planned",
            dst="auditing",
            action="start",
            label="开始审核",
            label_key="quality.audit.action.start",
            perm="quality:audit:start",
        ),
        Edge(
            src="auditing",
            dst="reported",
            action="report",
            label="出具报告",
            label_key="quality.audit.action.report",
            perm="quality:audit:report",
        ),
        Edge(
            src="reported",
            dst="verified",
            action="verify",
            label="验证整改",
            label_key="quality.audit.action.verify",
            perm="quality:audit:verify",
        ),
        Edge(
            src="verified",
            dst="closed",
            action="close",
            label="关闭",
            label_key="quality.audit.action.close",
            perm="quality:audit:close",
        ),
    ),
)

KPI_FLOW = Flow(
    code="qms_kpi",
    model="QualityKpi",
    label="质量 KPI",
    doc_no_field="kpi_code",
    states=("draft", "confirmed"),
    edges=(
        Edge(
            src="draft",
            dst="confirmed",
            action="confirm",
            label="确认发布",
            label_key="quality.kpi.action.confirm",
            perm="quality:kpi:confirm",
        ),
        Edge(
            src="confirmed",
            dst="draft",
            action="reopen",
            label="退回修订",
            label_key="quality.kpi.action.reopen",
            perm="quality:kpi:confirm",
        ),
    ),
)


def register_quality_flows() -> None:
    """注册本域状态机（幂等）。由 `modelcenter/wiring.py::install()` 显式调用。"""
    register_flows(
        INSPECTION_FLOW,
        CONTROLLED_DOC_FLOW,
        NONCONFORMITY_FLOW,
        CAPA_FLOW,
        INTERNAL_AUDIT_FLOW,
        KPI_FLOW,
    )
