"""流程绑定注册表（F5「全流程驱动」改造）。

把「哪类单据走哪条流程、审批结果如何回写单据状态」从各业务域的散落代码里抽成
一份**声明式注册表**，由通用运行时统一发起与回写。

设计目标（对应企业信息系统的通行做法）：

- **单据即流程入口**：凡是注册在表里的业务单据，都必须先走审批才能进入下一状态，
  而不是先录数据、事后补签；
- **一处配置，全局生效**：流程 code、开关、状态口径集中登记，管理员可在设置页
  一键停用某类单据的审批（降级为人工审核）；
- **副作用可插拔**：领域特有的联动（发结算单、发通知、改甘特）挂在 ``on_approved``
  等回调上，回调失败语义由调用方决定，不影响通用状态回写。

注册表分两类：

- ``managed=True``（通用托管）：状态回写由本模块的运行时完成，业务域不再重复实现；
- ``managed=False``（域内自管）：该单据的状态回写由业务域自己的订阅者完成
  （历史流程，保留既有行为），注册表只负责**清单展示与总开关**。
"""

import importlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import (
    ApprovalCompleted,
    ApprovalRejected,
    ApprovalWithdrawn,
    DocumentStatusChanged,
    FlowStarted,
    load_callable,
    publish,
    subscribe,
)
from app.core import response as R
from app.core.exceptions import BizException

# 通用回写运行时已安装（幂等）
_runtime_installed = False


@dataclass(frozen=True)
class FlowBinding:
    """一类业务单据与审批流程的绑定关系。"""

    biz_type: str  # 与 approval_instance.biz_type 对齐
    label: str  # 中文名（设置页展示）
    model_path: str  # "模块路径:类名"
    definition_code: str = ""  # 流程定义 code；空 = 按 biz_type 解析绑定的定义
    submit_from: tuple[str, ...] = ("draft", "rejected")  # 允许发起审批的单据状态
    approving_status: str = "approving"  # 发起后单据状态
    approved_status: str = "approved"  # 审批通过后单据状态
    rejected_status: str = "rejected"  # 驳回后单据状态
    withdrawn_status: str = "draft"  # 撤回后单据状态
    status_field: str = "status"
    instance_field: str = "flow_instance_id"
    enabled_key: str = ""  # 流程总开关键；空 = 用 flow.<biz_type>.enabled
    managed: bool = True  # True=通用运行时回写；False=业务域自管
    pass_through: bool = False  # 开关开启但未配置流程定义时是否允许直通
    pass_through_status: str = ""  # 直通时的目标状态；空 = 用 approved_status
    pass_through_hook: str = ""  # 直通时的副作用回调（"模块:函数"，签名 (db, row, initiator)）
    on_approved: str = ""  # 回调 "模块:函数"，签名 (db, row, event)
    on_rejected: str = ""
    on_withdrawn: str = ""
    submit_perm: str = ""  # 发起审批所需权限码（前端提示用，服务端另行强制）
    doc_no_field: str = ""  # 单号字段，用于标题与事件载荷
    note: str = ""


def _enabled_key(biz_type: str) -> str:
    return f"flow.{biz_type}.enabled"


# ---------------------------------------------------------------------------
# 单据 → 流程 清单
# ---------------------------------------------------------------------------
BINDINGS: list[FlowBinding] = [
    # ===== 已接入审批引擎的历史单据（域内自管状态回写） =====
    FlowBinding(
        biz_type="contract",
        label="合同",
        model_path="app.modules.contract.models:Contract",
        definition_code="contract_approve",
        managed=False,
        submit_perm="contract:contract:submit",
        doc_no_field="contract_no",
        note="历史流程：合同域自定义审批处理器",
    ),
    FlowBinding(
        biz_type="task",
        label="任务立项",
        model_path="app.modules.task.models:Task",
        definition_code="",  # 按 biz_type 解析（管理员自建任务立项流程）
        managed=False,
        pass_through=True,
        pass_through_status="in_progress",
        pass_through_hook="app.modules.task.service:manual_pass_hook",
        submit_perm="task:task:submit",
        doc_no_field="task_no",
        note="历史流程：任务域自定义审批处理器",
    ),
    FlowBinding(
        biz_type="report",
        label="检测报告",
        model_path="app.modules.report.models:Report",
        definition_code="report_sign",
        managed=False,
        submit_perm="report:submit",
        doc_no_field="report_no",
    ),
    FlowBinding(
        biz_type="sales_quotation",
        label="销售报价",
        model_path="app.modules.sales.models:SalesQuotation",
        definition_code="quote_approve",
        managed=False,
        submit_perm="sales:quote:submit",
        # 旧值 "quotation_no" 在 SalesQuotation 模型上**不存在**（真实列名是 `quote_no`，
        # 见 sales/models.py）→ `_doc_title` 取不到单号、事件载荷里的 doc_label 退化成标签名。
        doc_no_field="quote_no",
    ),
    FlowBinding(
        biz_type="material_req",
        label="物料申领",
        model_path="app.modules.asset.models:MaterialReq",
        definition_code="",  # 按 biz_type 解析（流程配置页可配）
        managed=False,
        pass_through=True,
        pass_through_status="approved",
        pass_through_hook="app.modules.asset.material_service:material_req_pass_through",
        submit_from=("draft", "rejected"),
        submit_perm="asset:materialReq:submit",
        doc_no_field="req_no",
        note="物料申领闭环（G-04）：草稿提交审批或直通待出库",
    ),
    FlowBinding(
        biz_type="settlement",
        label="结算单",
        model_path="app.modules.finance.models:Settlement",
        definition_code="",  # 按 biz_type 解析
        managed=False,
        pass_through=True,
        pass_through_status="pending",
        pass_through_hook="app.modules.finance.flow_handlers:settlement_manual_pass_hook",
        # 结算单创建即自动发起审批（状态 pending 表示未走引擎直通 / 已确认待开票），
        # 重新提交仅允许 rejected → 走 `POST /finance/settlements/{sid}/submit`。
        # capabilities_out 的 submitFrom 必须与实现在此保持一致（只列 rejected）。
        submit_from=("rejected",),
        submit_perm="finance:settlement:submit",
        doc_no_field="settlement_no",
    ),
    FlowBinding(
        biz_type="invoice",
        label="发票",
        # **必须是 Settlement**：`finance/router.py::apply_invoice` 用 `biz_type="invoice"` +
        # `biz_id=s.id`（s 是 Settlement）发起审批。旧值 `Invoice` 一旦该绑定改为托管
        # （managed=True），`apply_result` 会 `db.get(Invoice, settlement_id)` 取错行。
        model_path="app.modules.finance.models:Settlement",
        definition_code="invoice_apply",
        managed=False,
        submit_from=("pending",),
        submit_perm="finance:invoice:submit",
        doc_no_field="settlement_no",
    ),
    FlowBinding(
        biz_type="purchase_request",
        label="采购申请",
        model_path="app.modules.procurement.models:PurchaseRequest",
        definition_code="purchase_request_approve",
        managed=False,
        submit_perm="procurement:request:submit",
        doc_no_field="request_no",
    ),
    FlowBinding(
        biz_type="purchase_contract",
        label="采购合同",
        model_path="app.modules.procurement.models:PurchaseContract",
        definition_code="purchase_contract_approve",
        managed=False,
        submit_perm="procurement:contract:submit",
        doc_no_field="contract_no",
    ),
    FlowBinding(
        biz_type="tender_award",
        label="定标",
        model_path="app.modules.procurement.models:TenderProject",
        definition_code="tender_award_approve",
        managed=False,
        submit_perm="procurement:tender:award",
        doc_no_field="tender_no",
    ),
    FlowBinding(
        biz_type="oa",
        label="OA 申请",
        model_path="app.modules.oa.models:OaInstance",
        definition_code="",
        managed=False,
        pass_through=True,
        submit_perm="oa:apply:submit",
        note="OA 表单按自身绑定的流程版本流转（definition_id 钉版本）",
    ),
    # ===== F5 新接入审批引擎的单据（通用运行时托管） =====
    FlowBinding(
        biz_type="project",
        label="项目立项",
        model_path="app.modules.project.models:Project",
        definition_code="project_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="planning",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=True,
        pass_through_status="planning",
        submit_perm="project:submit",
        doc_no_field="project_no",
        note="立项审批通过后进入策划阶段，可参与智能排程",
    ),
    FlowBinding(
        biz_type="timesheet",
        label="工时填报",
        model_path="app.modules.hr.models:HrTimesheet",
        definition_code="timesheet_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=True,
        pass_through_status="approved",
        submit_perm="hr:timesheet:submit",
        note="工时须经部门负责人审批后方可计入项目成本（直通口径与 approved_status 一致）",
    ),
    FlowBinding(
        biz_type="asset_disposal",
        label="资产处置",
        model_path="app.modules.asset.models:Disposal",
        definition_code="asset_disposal_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=True,
        pass_through_status="approved",
        on_approved="app.modules.asset.flow_handlers:on_disposal_approved",
        submit_perm="asset:disposal:submit",
        doc_no_field="disposal_no",
        note="处置单须经财务与分管领导审批后方可核销",
    ),
    FlowBinding(
        biz_type="asset_receipt",
        label="到货验收",
        model_path="app.modules.asset.models:Receipt",
        definition_code="asset_receipt_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="accepted",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        pass_through_status="accepted",
        pass_through_hook="app.modules.asset.flow_handlers:accept_receipt_pass_through",
        on_approved="app.modules.asset.flow_handlers:on_receipt_approved",
        submit_perm="asset:receipt:submit",
        doc_no_field="receipt_no",
        note="验收通过后才生成入库流水",
    ),
    FlowBinding(
        biz_type="payment",
        label="回款单",
        model_path="app.modules.finance.models:Payment",
        definition_code="payment_confirm",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="confirmed",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        pass_through_status="confirmed",
        pass_through_hook="app.modules.finance.flow_handlers:payment_pass_through",
        on_approved="app.modules.finance.flow_handlers:on_payment_approved",
        on_rejected="app.modules.finance.flow_handlers:on_payment_rejected",
        submit_perm="finance:payment:submit",
        note="回款复核：核对收款信息后确认入账，确认后才核销结算单应收",
    ),
    FlowBinding(
        biz_type="report_seal",
        label="报告用章",
        model_path="app.modules.report.models:Report",
        definition_code="report_seal_approve",
        submit_from=("approved",),
        approving_status="sealing",
        approved_status="seal_approved",
        rejected_status="approved",
        withdrawn_status="approved",
        instance_field="seal_flow_instance_id",
        pass_through=False,
        submit_perm="report:seal:apply",
        note="用章申请与实际用章分离：申请 → 审批 → 有权人执行签章；"
        "C2 电子签名绑定的闸门不允许人工直通（与 hr_authorization / hr_employment 同口径）",
    ),
    FlowBinding(
        biz_type="hr_authorization",
        label="人员授权",
        model_path="app.modules.hr.models:HrAuthorization",
        definition_code="hr_authorization_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="confirmed",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.hr.flow_handlers:on_authorization_approved",
        on_rejected="app.modules.hr.flow_handlers:on_authorization_rejected",
        submit_perm="hr:authorization:submit",
        doc_no_field="auth_no",
        note="人员授权须经审批确认后方可生效；未配置流程定义时不允许人工直通",
    ),
    FlowBinding(
        biz_type="hr_employment",
        label="人事事务",
        model_path="app.modules.hr.models:HrEmployment",
        definition_code="hr_employment_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.hr.flow_handlers:on_employment_approved",
        on_rejected="app.modules.hr.flow_handlers:on_employment_rejected",
        submit_perm="hr:employment:submit",
        doc_no_field="emp_no",
        note="入职/调岗/离职/返聘须经人事主管 + 总经理审批；审批通过 ≠ 生效，副作用走 effect",
    ),
    FlowBinding(
        biz_type="visitor_visit",
        label="访客预约",
        model_path="app.modules.visitor.models:VisitorVisit",
        definition_code="visitor_visit_approve",
        submit_from=("pending",),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="pending",
        instance_field="flow_instance_id",
        pass_through=True,
        pass_through_status="approved",
        pass_through_hook="app.modules.visitor.flow_handlers:on_visit_pass_through",
        on_approved="app.modules.visitor.flow_handlers:on_visit_approved",
        on_rejected="app.modules.visitor.flow_handlers:on_visit_rejected",
        submit_perm="visitor:visit:submit",
        doc_no_field="visit_no",
        note="访客预约由被访人/安保审批，流程节点可在「流程设置」按表单变量（被访人）动态指定",
    ),
    # ===== 模型中心（0.35.0）：项目报价 / 项目结项 =====
    FlowBinding(
        biz_type="project_quote",
        label="项目报价",
        model_path="app.modules.project.models:ProjectQuote",
        definition_code="project_quote_approve",
        submit_from=("draft", "rejected"),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.project.flow_handlers:on_quote_approved",
        on_rejected="app.modules.project.flow_handlers:on_quote_rejected",
        submit_perm="project:quote:submit",
        doc_no_field="version_no",
        note="报价不允许人工直通（未配置流程定义时提交直接报错）；"
        "SoD「编制人不得自批」在 on_quote_approved 里判，违规抛 99105 并回滚整笔审批",
    ),
    FlowBinding(
        biz_type="mc_project_closure",
        label="项目结项",
        model_path="app.modules.project.models:ProjectClosure",
        definition_code="mc_closure_approve",
        submit_from=("docs_ready",),
        approving_status="approving",
        approved_status="archived",
        rejected_status="docs_ready",
        withdrawn_status="docs_ready",
        pass_through=False,
        on_approved="app.modules.project.flow_handlers:on_closure_approved",
        on_rejected="app.modules.project.flow_handlers:on_closure_rejected",
        submit_perm="project:closure:submit",
        note="结项是「资料齐套 + 评审闭环 + 发运签收」之后的正式归档动作，不允许人工直通；"
        "驳回 / 撤回都退回 docs_ready，补齐资料后可重新提交",
    ),
    # ===== 模型中心（0.36.0）：工程变更 =====
    FlowBinding(
        biz_type="mc_change_request",
        label="工程变更",
        model_path="app.modules.mes.models:ChangeRequest",
        definition_code="mc_change_request_approve",
        submit_from=("draft",),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.mes.flow_handlers:on_change_approved",
        on_rejected="app.modules.mes.flow_handlers:on_change_rejected",
        submit_perm="mes:changeRequest:submit",
        doc_no_field="change_no",
        note="工程变更（ECR/ECO）不允许人工直通 —— 变更影响在制工单与已发刀路，"
        "必须留下审批轨迹；批准后由 on_approved 给同项目在制工单打异常标记",
    ),
    # ===== 模型中心（0.37.0）：受控文件 =====
    FlowBinding(
        biz_type="mc_controlled_doc",
        label="受控文件",
        model_path="app.modules.quality.models:ControlledDoc",
        definition_code="mc_controlled_doc_approve",
        submit_from=("draft",),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.quality.flow_handlers:on_doc_approved",
        on_rejected="app.modules.quality.flow_handlers:on_doc_rejected",
        submit_perm="quality:doc:submit",
        doc_no_field="doc_no",
        note="受控文件（手册/程序/作业指导书）不允许人工直通 —— 体系文件是审核与客户审厂的证据，"
        "批准日期与发放范围必须留下审批轨迹；批准后由 on_approved 补批准日期（只补空、不覆盖）",
    ),
    # ===== 模型中心（0.38.0）：数据与样件销毁 =====
    FlowBinding(
        biz_type="mc_destroy_record",
        label="数据与样件销毁",
        model_path="app.modules.ehs.models:DestroyRecord",
        definition_code="mc_destroy_approve",
        submit_from=("draft",),
        approving_status="approving",
        approved_status="approved",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.ehs.flow_handlers:on_destroy_approved",
        on_rejected="app.modules.ehs.flow_handlers:on_destroy_rejected",
        submit_perm="ehs:destroy:submit",
        doc_no_field="destroy_no",
        note="销毁是不可逆动作，不允许人工直通 —— 未配置流程定义时提交直接报错；"
        "批准只是许可，实际销毁必须走人工边「执行销毁」（带「必须有见证人」守卫），"
        "驳回后先走「退回修改」回 draft 再重新提交",
    ),
    # ===== 资产计量（0.49.0）：校准证书复核 =====
    FlowBinding(
        biz_type="metrology_cert_review",
        label="校准证书复核",
        model_path="app.modules.asset.metrology_models:CalibrationCert",
        definition_code="metrology_cert_review_approve",
        submit_from=("draft",),
        approving_status="approving",
        approved_status="effective",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        on_approved="app.modules.asset.metrology_flow_handlers:on_cert_approved",
        on_rejected="app.modules.asset.metrology_flow_handlers:on_cert_rejected",
        submit_perm="asset:calibration:submit",
        doc_no_field="cert_no",
        note="证书复核是**第二道眼睛**，不是生效前置 —— 归档时 `_apply_cert` 已回写器具；"
        "通过写电子签名（B9 HMAC-SHA256）且**复核人 ≠ 录入人**（违规整笔审批回滚，fail-closed）；"
        "驳回才撤销效力：器具停用 + 写停用原因。流程定义随种子落库（pass_through=False）",
    ),
    FlowBinding(
        biz_type="supplier_audit",
        label="供应商准入与审核",
        model_path="app.modules.crm.models:SupplierAudit",
        definition_code="supplier_audit_approve",
        submit_from=("draft", "in_progress", "rectifying", "rejected"),
        approving_status="approving",
        approved_status="done",
        rejected_status="rejected",
        withdrawn_status="draft",
        pass_through=False,
        pass_through_hook="app.modules.crm.supplier_flow_handlers:on_audit_approved",
        on_approved="app.modules.crm.supplier_flow_handlers:on_audit_approved",
        on_rejected="app.modules.crm.supplier_flow_handlers:on_audit_rejected",
        submit_perm="crm:supplierAudit:submit",
        doc_no_field="audit_no",
        note="供应商准入/能力审核走审批引擎，批准后回写 crm_customer 准入状态并签发签名名录快照",
    ),
]

_bindings: dict[str, FlowBinding] = {b.biz_type: b for b in BINDINGS}


def register(binding: FlowBinding) -> FlowBinding:
    """注册（或覆盖）一条流程绑定。"""
    _bindings[binding.biz_type] = binding
    return binding


def get(biz_type: str) -> FlowBinding | None:
    return _bindings.get(biz_type)


def all_bindings() -> list[FlowBinding]:
    return list(_bindings.values())


def switch_key(biz_type: str) -> str:
    """流程总开关键。"""
    b = _bindings.get(biz_type)
    return (b.enabled_key if b and b.enabled_key else _enabled_key(biz_type))


def flow_enabled(db: Session, biz_type: str) -> bool:
    """流程是否启用（未注册 → 一律启用，保持历史单据行为不变）。"""
    b = _bindings.get(biz_type)
    if b is None:
        return True
    from app.modules.settings import service as settings_svc

    return settings_svc.flag(db, switch_key(biz_type), True)


def model_of(binding: FlowBinding) -> type:
    """按 "模块:类名" 取业务模型。"""
    mod_path, _, cls_name = binding.model_path.partition(":")
    mod = importlib.import_module(mod_path)
    return getattr(mod, cls_name)


def require_manual(db: Session, biz_type: str) -> None:
    """人工直通守卫（与统一开关真值表一致）。

    - 开关关闭（flow.<biz>.enabled=False）→ 放行人工审核入口；
    - 开关开启且有启用流程定义 → 70005 拦截人工直通；
    - 开关开启且无定义 → 仅 `pass_through=True` 绑定放行，否则 70005 阻断（禁止绕过未启用审批）。
    """
    if not flow_enabled(db, biz_type):
        return
    b = _bindings.get(biz_type)
    label = b.label if b else biz_type
    if b is not None and resolve_definition(db, b) is not None:
        raise BizException(
            R.APPROVAL_INVALID_STATE,
            f"{label}已启用审批流程，不允许人工直通",
        )
    if b is not None and not b.pass_through:
        raise BizException(
            R.APPROVAL_INVALID_STATE,
            f"{label}审批开关已开启但未配置启用的流程定义，不允许人工绕过",
        )
    return


def _doc_title(row: Any, binding: FlowBinding) -> str:
    if binding.doc_no_field:
        no = getattr(row, binding.doc_no_field, "") or ""
        if no:
            return f"{binding.label} {no}"
    for attr in ("name", "title", "subject"):
        v = getattr(row, attr, "") or ""
        if v:
            return f"{binding.label} {v}"
    return binding.label


def resolve_definition(db: Session, binding: FlowBinding):
    """解析该绑定对应的流程定义（优先 definition_code，其次按 biz_type 绑定）。"""
    from app.modules.approval import service as approval_svc

    if binding.definition_code:
        return approval_svc.latest_enabled_definition(db, binding.definition_code)
    return approval_svc.resolve_definition(db, binding.biz_type)


def decide_submission(db: Session, biz_type: str) -> dict:
    """统一的流程提交判定（所有单据提交入口共用同一真值表）。

    mode:
      - `flow`：开关开启且有启用定义 → 必须走审批引擎；
      - `pass_through`：开关关闭（人工直通）或开关开启但无定义且 `pass_through=True` → 直通；
      - `blocked`：开关开启、无启用定义且 `pass_through=False` → 禁止提交与人工绕过。
    """
    b = get(biz_type)
    if b is None:
        raise BizException(R.GENERIC_PARAM, f"未登记的流程类型：{biz_type}")
    enabled = flow_enabled(db, biz_type)
    definition = resolve_definition(db, b) if enabled else None
    if not enabled:
        return {"mode": "pass_through", "reason": "switch_off", "enabled": False, "definition": None}
    if definition is not None:
        return {"mode": "flow", "reason": "definition_ready", "enabled": True, "definition": definition}
    if b.pass_through:
        return {
            "mode": "pass_through",
            "reason": "missing_definition",
            "enabled": True,
            "definition": None,
        }
    return {"mode": "blocked", "reason": "missing_definition", "enabled": True, "definition": None}


def apply_pass_through(
    db: Session, biz_type: str, row: Any, initiator: Any, current: str | None = None
) -> Any:
    """统一的直通执行器（改状态、版本、钩子、状态事件一次完成）。"""
    binding = get(biz_type)
    if binding is None:
        raise BizException(R.GENERIC_PARAM, f"未登记的流程类型：{biz_type}")
    cur = current if current is not None else (getattr(row, binding.status_field, "") or "")
    target = binding.pass_through_status or binding.approved_status
    setattr(row, binding.status_field, target)
    row.version = (row.version or 0) + 1
    row.update_time = datetime.now()
    if binding.pass_through_hook:
        hook = load_callable(binding.pass_through_hook)
        if hook is not None:
            hook(db, row, initiator)
    to_status = getattr(row, binding.status_field, "") or target
    db.flush()
    publish(
        DocumentStatusChanged(
            biz_type=binding.biz_type,
            biz_id=row.id,
            doc_label=_doc_title(row, binding),
            from_status=cur,
            to_status=to_status,
            operator_id=getattr(initiator, "id", 0) or 0,
            db=db,
        )
    )
    return row


def submit_flow(
    db: Session,
    biz_type: str,
    biz_id: int,
    *,
    title: str = "",
    initiator: Any,
    variables: dict | None = None,
    form_snapshot: dict | None = None,
    definition_id: int | None = None,
) -> tuple[Any | None, Any]:
    """统一发起审批（F5 入口）。

    步骤：行锁业务行 → 校验状态与开关 → 解析流程定义 → 开实例 → 回写单据状态 →
    发布 FlowStarted / DocumentStatusChanged。

    Returns:
        (审批实例 or None, 业务行)。实例为 None 表示**直通**（未配置流程定义且允许直通）。
    """
    binding = get(biz_type)
    if binding is None:
        raise BizException(R.GENERIC_PARAM, f"未登记的流程类型：{biz_type}")
    model = model_of(binding)
    row = db.scalar(select(model).where(model.id == biz_id).with_for_update())
    if row is None or getattr(row, "deleted", 0):
        raise BizException(R.GENERIC_NOT_FOUND, f"{binding.label}不存在")

    current = getattr(row, binding.status_field, "") or ""
    if current not in binding.submit_from:
        raise BizException(
            R.APPROVAL_INVALID_STATE,
            f"{binding.label}当前状态（{current}）不允许提交审批",
        )

    decision = decide_submission(db, biz_type)
    definition = decision["definition"]
    if definition_id and decision["mode"] == "flow":
        from app.modules.approval.models import ApprovalDefinition

        explicit_def = db.get(ApprovalDefinition, definition_id)
        if explicit_def and not (explicit_def.deleted or not explicit_def.enabled):
            definition = explicit_def
    if decision["mode"] == "blocked":
        raise BizException(
            R.GENERIC_NOT_FOUND,
            f"{binding.label}审批开关已开启但未配置启用的流程定义"
            f"（{binding.definition_code or binding.biz_type}），请先配置流程或关闭审批开关",
        )
    if decision["mode"] == "pass_through":
        apply_pass_through(db, biz_type, row, initiator, current)
        return None, row

    from app.modules.approval import engine

    # **先置审批中再开实例**（P0-2）：`engine.start()` 内部若所有节点都解析不到人
    # （空节点 / 失效用户 / 组织负责人为空）会**同步**走完并 `_finish()` → `ApprovalCompleted`
    # → `registry.apply_result`；而 `apply_result` 只在单据**已处于 approving** 时才回写终态并跑钩子。
    # 旧实现是 start 之后才置 approving —— 同步完成的实例会「实例已 approved、单据永久卡在 approving」，
    # 既没有待办也无法撤回。
    setattr(row, binding.status_field, binding.approving_status)
    row.version = (row.version or 0) + 1
    row.update_time = datetime.now()
    db.flush()

    instance = engine.start(
        db,
        biz_type=binding.biz_type,
        biz_id=biz_id,
        definition_id=definition.id,
        title=title or _doc_title(row, binding),
        initiator=initiator,
        form_snapshot=form_snapshot,
        variables=variables,
    )

    if binding.instance_field:
        setattr(row, binding.instance_field, instance.id)

    if instance.status == "running":
        publish(
            FlowStarted(
                biz_type=binding.biz_type,
                biz_id=biz_id,
                instance_id=instance.id,
                title=instance.title or "",
                initiator_id=getattr(initiator, "id", 0) or 0,
                definition_code=instance.definition_code or "",
                db=db,
            )
        )
        publish(
            DocumentStatusChanged(
                biz_type=binding.biz_type,
                biz_id=biz_id,
                doc_label=_doc_title(row, binding),
                from_status=current,
                to_status=binding.approving_status,
                operator_id=getattr(initiator, "id", 0) or 0,
                db=db,
            )
        )
    # 实例已同步结束（全部节点自动通过 / 被跳过）：终态与钩子已由 `_finish → apply_result` 写完，
    # 这里**不再覆盖回 approving**，也不再重复发事件。
    return instance, row


def apply_result(db: Session, biz_type: str, biz_id: int, result: str, event: Any) -> Any | None:
    """按审批结果回写单据状态（通用运行时使用）。

    result: approved / rejected / withdrawn
    """
    binding = get(biz_type)
    if binding is None or not binding.managed:
        return None
    model = model_of(binding)
    # P1-19：读-判断-写必须持行锁。旧实现裸 db.get，两个审批人并发处理同一实例的
    # 两个 task（如 or 签节点）时都会读到 approving → on_approved 钩子（回款核销、
    # 入库流水等副作用）执行两次。同模块 submit_flow 本来就有 with_for_update，
    # 这里补齐另一半路径。
    row = db.scalar(select(model).where(model.id == biz_id).with_for_update())
    if row is None or getattr(row, "deleted", 0):
        return None
    current = getattr(row, binding.status_field, "") or ""
    if current != binding.approving_status:
        return None  # 已被其他分支处理（如中途撤回）

    target = {
        "approved": binding.approved_status,
        "rejected": binding.rejected_status,
        "withdrawn": binding.withdrawn_status,
    }.get(result)
    if not target:
        return None

    setattr(row, binding.status_field, target)
    if binding.instance_field:
        setattr(row, binding.instance_field, getattr(event, "instance_id", None))
    row.version = (row.version or 0) + 1
    row.update_time = datetime.now()

    hook_path = {
        "approved": binding.on_approved,
        "rejected": binding.on_rejected,
        "withdrawn": binding.on_withdrawn,
    }.get(result, "")
    if hook_path:
        hook = load_callable(hook_path)
        if hook is not None:
            hook(db, row, event)

    # 领域钩子可能改写单据状态（如到货验收：全合格 accepted / 部分合格 partial），
    # 事件以**最终状态**为准，避免订阅方收到中间态。
    final = getattr(row, binding.status_field, "") or target
    publish(
        DocumentStatusChanged(
            biz_type=binding.biz_type,
            biz_id=biz_id,
            doc_label=_doc_title(row, binding),
            from_status=current,
            to_status=final,
            operator_id=getattr(event, "operator_id", 0) or 0,
            db=db,
        )
    )
    return row


# ---------------------------------------------------------------------------
# 通用回写运行时
# ---------------------------------------------------------------------------


def _on_completed(event: ApprovalCompleted) -> None:
    apply_result(event.db, event.biz_type, event.biz_id, "approved", event)


def _on_rejected(event: ApprovalRejected) -> None:
    apply_result(event.db, event.biz_type, event.biz_id, "rejected", event)


def _on_withdrawn(event: ApprovalWithdrawn) -> None:
    apply_result(event.db, event.biz_type, event.biz_id, "withdrawn", event)


def install_runtime() -> None:
    """安装通用回写运行时（幂等）。由 wiring.install() 调用。"""
    global _runtime_installed
    if _runtime_installed:
        return
    subscribe(ApprovalCompleted, _on_completed, name="flow.writeback.completed")
    subscribe(ApprovalRejected, _on_rejected, name="flow.writeback.rejected")
    subscribe(ApprovalWithdrawn, _on_withdrawn, name="flow.writeback.withdrawn")
    _runtime_installed = True


def bindings_out(db: Session) -> list[dict[str, Any]]:
    """流程绑定清单（设置页「流程开关」面板用）。"""

    out = []
    for b in all_bindings():
        decision = decide_submission(db, b.biz_type)
        definition = decision["definition"]
        out.append(
            {
                "bizType": b.biz_type,
                "label": b.label,
                "definitionCode": b.definition_code,
                "definitionReady": definition is not None,
                "definitionName": (
                    (definition.name if definition else "") if b.definition_code or b.biz_type != "oa" else ""
                ),
                "multiDefinition": b.biz_type == "oa" and not b.definition_code,
                "managed": b.managed,
                "passThrough": b.pass_through,
                "flowMode": decision["mode"],
                "flowModeReason": decision["reason"],
                "switchKey": switch_key(b.biz_type),
                "enabled": decision["enabled"],
                "submitFrom": list(b.submit_from),
                "statuses": {
                    "approving": b.approving_status,
                    "approved": b.approved_status,
                    "rejected": b.rejected_status,
                    "withdrawn": b.withdrawn_status,
                },
                "submitPerm": b.submit_perm,
                "note": b.note,
            }
        )
    return out


def capabilities_out(db: Session) -> list[dict[str, Any]]:
    """流程能力清单（登录用户可读）。

    单据页据此展示「提交审批 / 人工直通 / 保存草稿」：开关关闭时提交走人工直通，不进入审批中。
    """
    out = []
    for b in all_bindings():
        decision = decide_submission(db, b.biz_type)
        out.append(
            {
                "bizType": b.biz_type,
                "label": b.label,
                "managed": b.managed,
                "passThrough": b.pass_through,
                "flowMode": decision["mode"],
                "flowModeReason": decision["reason"],
                "enabled": decision["enabled"],
                "definitionReady": decision["definition"] is not None,
                "submitFrom": list(b.submit_from),
                "statuses": {
                    "approving": b.approving_status,
                    "approved": b.approved_status,
                    "rejected": b.rejected_status,
                    "withdrawn": b.withdrawn_status,
                },
                "submitPerm": b.submit_perm,
            }
        )
    return out
