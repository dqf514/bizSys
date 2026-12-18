"""质量体系域路由（模型中心 0.37.0）。

六类单据的九件套由 `modelcenter/ledger.py::register_routes` 装配；受控文件额外提供
`POST /quality/controlled-docs/{rid}/submit`（走 `registry.submit_flow`，**不允许人工直通**）。

受控文件的提交 / 批准 / 驳回三条边是 **engine-bound**：人工流转端点一律 67007，
`GET …/transitions` 也不输出它们 —— 前端渲染的是独立的「提交审批」按钮。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.route import EnvelopeRoute
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.modelcenter.ledger import Ledger, load, register_routes
from app.modules.quality import service as svc
from app.modules.quality.flows import (
    CAPA_FLOW,
    CONTROLLED_DOC_FLOW,
    INSPECTION_FLOW,
    INTERNAL_AUDIT_FLOW,
    KPI_FLOW,
    NONCONFORMITY_FLOW,
)
from app.modules.quality.models import Capa, ControlledDoc, Inspection, InternalAudit, Nonconformity, QualityKpi

router = APIRouter(prefix="/quality", tags=["质量体系"], route_class=EnvelopeRoute)


def _enrich_inspection(db: Session, items: list[dict]) -> None:
    """检验人账号 → 姓名（FB202612170001 §四.8）。

    `inspector` 存的是账号（0.43.0 口径：「指派给我」按 username 命中），列表直接展示
    会露出 `zhouming` 这类裸账号。批量解析出 `inspectorName`（解析不到回落账号本身），
    前端列与导出都优先用它。
    """
    accounts = {str(i.get("inspector") or "") for i in items} - {""}
    if not accounts:
        return
    rows = db.scalars(
        select(User).where(User.username.in_(accounts), User.deleted == 0)
    ).all()
    name_by = {u.username: (u.name or u.username) for u in rows}
    for i in items:
        acc = str(i.get("inspector") or "")
        if acc:
            i["inspectorName"] = name_by.get(acc, acc)


# 受控文件绑定（`approval/registry.py::BINDINGS` 里的 `mc_controlled_doc`）
CONTROLLED_DOC_BIZ_TYPE = "mc_controlled_doc"

_DOC_LEDGER = Ledger(
    model=ControlledDoc,
    flow=CONTROLLED_DOC_FLOW,
    path="/controlled-docs",
    perm_prefix="quality:doc",
    module="quality",
    audit_prefix="quality_controlled_doc",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.controlled_doc_out,
    fields=svc.CONTROLLED_DOC_FIELDS,
    create=svc.create_controlled_doc,
    update=svc.update_controlled_doc,
    locked_states=("approving", "approved", "void"),
    search_cols=("doc_no", "doc_name", "owner"),
    filter_cols=frozenset({"doc_type", "secrecy_level", "owner"}),
    range_cols=frozenset({"effective_date", "expire_date", "create_time"}),
    export_cols=(
        {"key": "docNo", "label": "文件编号", "width": 20},
        {"key": "docName", "label": "文件名称", "width": 28},
        {"key": "docType", "label": "文件类型", "width": 12},
        {"key": "docVersion", "label": "版本号", "width": 10},
        {"key": "secrecyLevel", "label": "保密等级", "width": 12},
        {"key": "owner", "label": "归口人", "width": 14},
        {"key": "effectiveDate", "label": "生效日期", "width": 14},
        {"key": "expireDate", "label": "到期日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="受控文件",
)


@router.post("/controlled-docs/{rid}/submit", name="quality_controlled_doc_submit")
def submit_controlled_doc(
    rid: int,
    request: Request,
    current: User = Depends(require_perm("quality:doc:submit")),
    db: Session = Depends(get_db),
):
    """提交受控文件审批（**不允许人工直通**：未配置启用的流程定义直接报错）。

    批准 / 驳回后的副作用挂在 registry 的 `on_approved` / `on_rejected` 钩子上 ——
    不走 `DocumentStatusChanged`，因为 flow.code（`qms_controlled_doc`）
    与 binding.biz_type（`mc_controlled_doc`）不是同一个键。
    """
    row = load(db, _DOC_LEDGER, rid)
    instance, _row = registry.submit_flow(
        db,
        CONTROLLED_DOC_BIZ_TYPE,
        row.id,
        title=f"{row.doc_no} {row.doc_name}",
        initiator=current,
        variables={"doc_type": row.doc_type, "secrecy_level": row.secrecy_level, "owner": row.owner},
        form_snapshot={
            "docNo": row.doc_no,
            "docName": row.doc_name,
            "docType": row.doc_type,
            "docVersion": row.doc_version,
            "secrecyLevel": row.secrecy_level,
            "owner": row.owner,
        },
    )
    audit(
        db,
        user_id=current.id,
        module="quality",
        action="quality_controlled_doc_submit",
        biz_type=CONTROLLED_DOC_FLOW.code,
        biz_id=row.id,
        detail={"docNo": row.doc_no, "instanceId": instance.id if instance else 0},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = svc.controlled_doc_out(row)
    data["flowInstanceId"] = instance.id if instance else None
    return data


_INSPECTION_LEDGER = Ledger(
    model=Inspection,
    flow=INSPECTION_FLOW,
    path="/inspections",
    perm_prefix="quality:inspection",
    module="quality",
    audit_prefix="quality_inspection",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.inspection_out,
    enrich=_enrich_inspection,
    fields=svc.INSPECTION_FIELDS,
    create=svc.create_inspection,
    update=svc.update_inspection,
    locked_states=("judged",),
    search_cols=("inspection_no", "project_no", "part_no", "source_no", "inspector"),
    filter_cols=frozenset(
        {"inspection_type", "project_no", "task_id", "part_no", "source_type", "source_no", "result"}
    ),
    range_cols=frozenset({"inspect_date", "create_time"}),
    export_cols=(
        {"key": "inspectionNo", "label": "检验单号", "width": 18},
        {"key": "inspectionType", "label": "检验类型", "width": 12},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "sourceNo", "label": "来源单号", "width": 18},
        {"key": "qty", "label": "送检数量", "width": 12},
        {"key": "result", "label": "检验结论", "width": 12},
        {"key": "ncHandling", "label": "不合格处置", "width": 14},
        {"key": "inspectorName", "label": "检验人", "width": 14},
        {"key": "inspectDate", "label": "检验日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="检验单",
)

_NCR_LEDGER = Ledger(
    model=Nonconformity,
    flow=NONCONFORMITY_FLOW,
    path="/nonconformities",
    perm_prefix="quality:ncr",
    module="quality",
    audit_prefix="quality_nonconformity",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.nonconformity_out,
    fields=svc.NONCONFORMITY_FIELDS,
    create=svc.create_nonconformity,
    update=svc.update_nonconformity,
    guard_delete=svc.guard_nonconformity_delete,
    locked_states=("closed",),
    search_cols=("ncr_no", "project_no", "part_no", "source_no", "responsible", "description"),
    filter_cols=frozenset({"source_type", "source_no", "project_no", "part_no", "severity", "disposition"}),
    range_cols=frozenset({"due_date", "create_time"}),
    export_cols=(
        {"key": "ncrNo", "label": "不合格单号", "width": 18},
        {"key": "sourceNo", "label": "来源单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "severity", "label": "严重度", "width": 10},
        {"key": "disposition", "label": "处置方式", "width": 14},
        {"key": "responsible", "label": "责任人", "width": 14},
        {"key": "dueDate", "label": "整改期限", "width": 14},
        {"key": "verifyResult", "label": "验证结论", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="不合格品",
)

_CAPA_LEDGER = Ledger(
    model=Capa,
    flow=CAPA_FLOW,
    path="/capas",
    perm_prefix="quality:capa",
    module="quality",
    audit_prefix="quality_capa",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.capa_out,
    fields=svc.CAPA_FIELDS,
    create=svc.create_capa,
    update=svc.update_capa,
    locked_states=("closed",),
    search_cols=("capa_no", "ncr_no", "project_no", "owner"),
    filter_cols=frozenset({"source_type", "project_no", "ncr_no", "owner"}),
    range_cols=frozenset({"due_date", "verify_date", "create_time"}),
    export_cols=(
        {"key": "capaNo", "label": "CAPA 单号", "width": 18},
        {"key": "ncrNo", "label": "关联 NCR", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "owner", "label": "责任人", "width": 14},
        {"key": "dueDate", "label": "完成期限", "width": 14},
        {"key": "verifyResult", "label": "验证结论", "width": 12},
        {"key": "verifyDate", "label": "验证日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="纠正预防措施",
)

_AUDIT_LEDGER = Ledger(
    model=InternalAudit,
    flow=INTERNAL_AUDIT_FLOW,
    path="/internal-audits",
    perm_prefix="quality:audit",
    module="quality",
    audit_prefix="quality_internal_audit",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.internal_audit_out,
    fields=svc.INTERNAL_AUDIT_FIELDS,
    create=svc.create_internal_audit,
    update=svc.update_internal_audit,
    locked_states=("closed",),
    search_cols=("audit_no", "auditor", "auditee", "scope"),
    filter_cols=frozenset({"audit_type", "auditor", "auditee"}),
    range_cols=frozenset({"audit_date", "create_time"}),
    export_cols=(
        {"key": "auditNo", "label": "内审单号", "width": 18},
        {"key": "auditType", "label": "审核类型", "width": 12},
        {"key": "auditDate", "label": "审核日期", "width": 14},
        {"key": "auditor", "label": "审核员", "width": 14},
        {"key": "auditee", "label": "受审核方", "width": 20},
        {"key": "findingsCount", "label": "发现项数", "width": 10},
        {"key": "ncCount", "label": "不合格项数", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="内部审核",
)

_KPI_LEDGER = Ledger(
    model=QualityKpi,
    flow=KPI_FLOW,
    path="/kpis",
    perm_prefix="quality:kpi",
    module="quality",
    audit_prefix="quality_kpi",
    not_found=R.QMS_NOT_FOUND,
    invalid_state=R.QMS_INVALID_STATE,
    out=svc.kpi_out,
    fields=svc.KPI_FIELDS,
    create=svc.create_kpi,
    update=svc.update_kpi,
    locked_states=("confirmed",),
    search_cols=("kpi_code", "kpi_name", "owner"),
    filter_cols=frozenset({"kpi_code", "period", "owner"}),
    range_cols=frozenset({"create_time"}),
    export_cols=(
        {"key": "kpiCode", "label": "KPI 编码", "width": 18},
        {"key": "kpiName", "label": "KPI 名称", "width": 24},
        {"key": "period", "label": "统计期间", "width": 12},
        {"key": "target", "label": "目标值", "width": 12},
        {"key": "actual", "label": "实际值", "width": 12},
        {"key": "unit", "label": "单位", "width": 10},
        {"key": "owner", "label": "责任人", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="质量KPI",
)

# 声明顺序：提交端点在九件套之前（静态路径优先于 `/{rid}`）
register_routes(router, _DOC_LEDGER)
register_routes(router, _INSPECTION_LEDGER)
register_routes(router, _NCR_LEDGER)
register_routes(router, _CAPA_LEDGER)
register_routes(router, _AUDIT_LEDGER)
register_routes(router, _KPI_LEDGER)
