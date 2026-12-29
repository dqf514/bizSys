"""数据维护：备份设置 / 一键清空测试数据（高危）。

清空范围（显式表清单，失败整体回滚）：
- 全站统一附件表 sys_attachment（0.30.0，7 类归属一张表）；
- 业务数据：合同、任务+明细+样品+样品流转、报告、结算/开票/收款、客户、OA 表单+实例、
  采购申请+明细、采购合同、出入库单+明细、招标项目+报名+投标+评标、门户合作方账号、工时填报、
  报价单+明细+发送留痕+报价模板、资产与库存域（仓库/库位/物料/采购订单/验收单/流水/盘点/样件/
  固定资产/折旧/处置/工具）、知识库条目、员工紧急联系人与银行账号；
- 审批运行数据：实例/待办/时间线/抄送/已读水位；
- 系统运行数据：通知、登录日志、编号序列（归零）；
- 用户：除 username=admin 外的全部用户及其角色绑定/任职/偏好；
- 文件：uploads 下 contract/report/portal 业务目录（branding 品牌文件保留）。

**保留（合规证据，B9）**：审计日志（sys_audit_log）、访客通行审计（vis_access_log）、
访客保密协议（vis_nda）、授权变更轨迹（hr_authorization_event）、登录日志（sys_login_log）、
审批实例与时间线（approval_instance / approval_record）、回收站登记表（sys_recycle_bin）
—— 见 `RETAINED_AUDIT_TABLES`。
《合规开发原则》4.4 要求审计日志只追加、不可清空；一键清空会直接构成"审计日志可后台清空"
这一评审高频不符合项，因此合规相关表一律不参与清空。
其余保留：流程定义与节点、角色/菜单/权限、字典、编号规则、部门、系统配置（sys_config）、admin 账号。
"""

import logging
import secrets
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.common.attachments import Attachment
from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.security import verify_password
from app.modules.admin.models import (
    ApiKey,
    ApiKeyCallLog,
    AuditLog,
    LoginLog,
    Notify,
    NumberSeq,
    UserDept,
    UserPref,
    UserRole,
)
from app.modules.aicenter.models import AiUsageLog, KnowledgeEntry
from app.modules.approval.models import (
    ApprovalCc,
    ApprovalInstance,
    ApprovalRecord,
    ApprovalTask,
    ApprovalViewState,
)
from app.modules.asset.compliance_models import (
    DetectionTask,
    ImpactTrace,
    ImpactTraceItem,
    InstallRecord,
    ModificationOrder,
)
from app.modules.asset.equipment_models import (
    Equipment,
    EquipmentAlert,
    EquipmentMetric,
)
from app.modules.asset.maint_models import (
    Calibration,
    Fixture,
    MaintOrder,
    PlateLog,
    SoftwareLicense,
    TurntableJob,
)
from app.modules.asset.metrology_models import (
    CalibrationCert,
    CalibrationExemption,
    CalibrationPlan,
    CheckRecord,
    CheckTemplate,
    CrmBatch,
    CrmIssue,
    MetrologyAgency,
    MetrologyInstrument,
    Resource,
    ResourceEvent,
    StrongInspectStandard,
    TraceEdge,
    TraceNode,
    UncertaintyComponent,
    UncertaintyRecord,
)
from app.modules.asset.models import (
    Bom,
    BomLine,
    Depreciation,
    Disposal,
    FixedAsset,
    Item,
    Location,
    MaterialReq,
    MaterialReqItem,
    Prototype,
    PrototypeLoan,
    PurchaseOrder,
    PurchaseOrderItem,
    Receipt,
    ReceiptItem,
    StockCount,
    StockCountItem,
    StockLedger,
    StockReservation,
    Tool,
    ToolLoan,
    Warehouse,
)
from app.modules.asset.resource_models import (
    AssetCategory,
    ResourceAlias,
    ResourceCheck,
    ResourceCheckItem,
    ResourceCodeSeq,
)
from app.modules.auth.models import User, UserBankAccount, UserEmergencyContact
from app.modules.contract.models import Contract, ContractDeliverable
from app.modules.crm.models import (
    Customer,
    PartnerContact,
    PartnerStaff,
    SupplierAudit,
    SupplierAuditItem,
    SupplierCert,
    SupplierListSnapshot,
    SupplierScorecard,
)
from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck
from app.modules.ehs.models import Chemical, DestroyRecord, EnergyRecord, EnvRecord, OvenRecord, WasteRecord
from app.modules.feedback.models import Feedback, FeedbackRead, FeedbackReply, FeedbackVote
from app.modules.finance.models import (
    Invoice,
    Payment,
    Settlement,
    SettlementAdjust,
    SettlementConfirmRecord,
)
from app.modules.hr.models import (
    HrAuthorization,
    HrAuthorizationEvent,
    HrDelegate,
    HrEmployee,
    HrEmployeeControl,
    HrEmployment,
    HrEmploymentEvent,
    HrOrgChange,
    HrPosition,
    HrTimesheet,
    LearningRecord,
    TrainingCourse,
    TrainingRecord,
)
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.knowledge.models import (
    Category as KnowledgeCategory,
)
from app.modules.knowledge.models import (
    Document as KnowledgeDocument,
)
from app.modules.knowledge.models import (
    Folder as KnowledgeFolder,
)
from app.modules.knowledge.models import (
    LinkLog as KnowledgeLinkLog,
)
from app.modules.knowledge.models import (
    Permission as KnowledgePermission,
)
from app.modules.knowledge.models import (
    ShareLink as KnowledgeShareLink,
)
from app.modules.knowledge.models import (
    Space as KnowledgeSpace,
)
from app.modules.knowledge.models import (
    Version as KnowledgeVersion,
)
from app.modules.maintenance import backup as backup_svc
from app.modules.mes.models import (
    AmJob,
    ChangeRequest,
    ClayBatch,
    ClayMaterial,
    CoatJob,
    Kitting,
    KittingLine,
    Outsourcing,
    OutsourcingHandover,
    OutsourcingNode,
    WorkOrder,
)
from app.modules.modelcenter.models import ScanLog
from app.modules.oa.models import OaForm, OaInstance, OaRecord, OaRecordSet, OaSerialCounter
from app.modules.opsitem.models import OpsActionItem
from app.modules.portal.models import PartnerUser
from app.modules.procurement.models import (
    PurchaseContract,
    PurchaseRequest,
    PurchaseRequestItem,
    StockOrder,
    StockOrderItem,
    TenderBid,
    TenderEval,
    TenderProject,
    TenderRegistration,
)
from app.modules.production.models import PlanRevision, ProdPlan, ProdSchedule
from app.modules.project.models import (
    ProcessTemplate,
    ProcessTemplateItem,
    Project,
    ProjectClosure,
    ProjectCostLedger,
    ProjectQuote,
    ProjectReview,
    ProjectReviewItem,
    ProjectShipment,
    ProjectShipmentEvent,
    ProjectShipmentLeg,
    ProjectTask,
    ProjectTaskChangeLog,
    ProjectTaskProgressLog,
    RateCard,
)
from app.modules.quality.models import (
    Capa,
    ControlledDoc,
    Inspection,
    InternalAudit,
    Nonconformity,
    QualityKpi,
)
from app.modules.recycle.models import RecycleBin
from app.modules.report.models import Report
from app.modules.safety.models import SafetyHazard, SafetyInspection, SafetyInspectionPlan
from app.modules.sales.models import SalesQuotation, SalesQuotationItem, SalesQuoteSendLog, SalesQuoteTemplate
from app.modules.settings.service import get_value, set_value
from app.modules.task.models import (
    Task,
    TaskAssignment,
    TaskEntrust,
    TaskEntrustItem,
    TaskItem,
    TaskProcess,
    TaskProgressLog,
    TaskSample,
    TaskSampleFlow,
    TaskTrace,
)
from app.modules.visitor.models import (
    VisitorAccessLog,
    VisitorAlert,
    VisitorApproval,
    VisitorBlacklist,
    VisitorCredential,
    VisitorFreight,
    VisitorNda,
    VisitorSampleHandover,
    VisitorVipPass,
    VisitorVisit,
    VisitorZone,
)

logger = logging.getLogger("bizsys.maintenance")

# ---- 配置键 ----
KEY_BACKUP_ENABLED = "backup.enabled"
KEY_BACKUP_TIME = "backup.time"
KEY_BACKUP_RETENTION = "backup.retention"
KEY_BACKUP_DIR = "backup.dir"
KEY_SHOW_DEMO = "site.show_demo_accounts"

DEFAULT_BACKUP_TIME = "02:00"
DEFAULT_RETENTION = 7

# 清空表清单（子表在前，注意外键顺序）
_PURGE_TABLES = [
    # 全站统一附件表（0.30.0，domain 区分 7 类归属；无外键，清空顺序不受约束）
    Attachment,
    # 用户反馈与产品建议 BBS（B13，子表在前）
    FeedbackVote,
    FeedbackRead,
    FeedbackReply,
    Feedback,
    # 设备台账 / 能耗 / 预警（B6，子表在前）
    EquipmentAlert,
    EquipmentMetric,
    Equipment,
    # 安全巡检域（B8，子表在前）
    SafetyHazard,
    SafetyInspection,
    SafetyInspectionPlan,
    # 知识与文档中心（B11，子表在前）；kb_link_log 是只追加的外部访问留痕 —— 见 RETAINED_AUDIT_TABLES
    KnowledgeVersion,
    KnowledgePermission,
    KnowledgeShareLink,
    KnowledgeDocument,
    KnowledgeFolder,
    KnowledgeCategory,
    KnowledgeSpace,
    # 注意：全站回收站登记表 RecycleBin **不参与清空** —— 见 RETAINED_AUDIT_TABLES
    # 生产排程 / 项目与甘特域（B5，子表在前）
    ProdSchedule,
    PlanRevision,
    ProdPlan,
    MaterialReqItem,
    MaterialReq,
    StockReservation,
    # 模型中心（0.34.0）：报价 / 费率卡 / 工艺模板 —— prj_quote 对 prj_project 有外键，
    # 工艺模板工序行对模板主表有外键，必须排在父表之前
    ProjectQuote,
    ProcessTemplateItem,
    ProcessTemplate,
    RateCard,
    # 模型中心（0.35.0）：评审 / 进度日志 / 成本 / 结项 —— 意见行对轮次有外键，
    # 轮次 / 成本 / 结项对 prj_project 有外键，进度日志对 prj_project_task 有外键，
    # 全部必须排在 ProjectTask / Project 之前
    ProjectReviewItem,
    ProjectReview,
    ProjectTaskChangeLog,
    ProjectTaskProgressLog,
    ProjectCostLedger,
    ProjectClosure,
    # 模型中心（0.38.0）：发运单对 prj_project 有外键，必须排在 Project 之前
    ProjectShipmentLeg,
    ProjectShipment,
    ProjectTask,
    Project,
    # 模型中心（0.36.0）：数模资产与 CAM + MES 执行（11 张，表间只有软引用、无外键，
    # 顺序不受约束；但单号计数器 sys_number_seq 会一起归零，漏登记会撞唯一键）
    ScanCheck,
    CamToolpath,
    AssetFile,
    AmJob,
    CoatJob,
    TrainingRecord,
    TrainingCourse,
    LearningRecord,
    KittingLine,
    Kitting,
    SupplierAuditItem,
    SupplierAudit,
    SupplierScorecard,
    SupplierCert,
    OutsourcingHandover,
    OutsourcingNode,
    Outsourcing,
    WorkOrder,
    ChangeRequest,
    ClayBatch,
    ClayMaterial,
    # 模型中心（0.37.0）：质量体系 + 资产运维（11 张，表间只有软引用、无外键，
    # 顺序不受约束；但 QC/IQC/MT/TT/NCR/CAPA/IA 单号计数器 sys_number_seq 会一起归零，
    # 漏登记会让下次取号撞唯一键）。
    # **qms_controlled_doc 不参与清空** —— 体系文件台账是客户审厂的证据，见 RETAINED_AUDIT_TABLES。
    Inspection,
    Nonconformity,
    Capa,
    InternalAudit,
    QualityKpi,
    MaintOrder,
    Calibration,
    Fixture,
    SoftwareLicense,
    PlateLog,
    TurntableJob,
    # 0.45.0 计量与校准（8 张，表间只有软引用、无外键；JL/JD/SJ/JG/MC 单号计数器会一起归零）
    ResourceEvent,
    CalibrationCert,
    CalibrationPlan,
    CalibrationExemption,
    MetrologyInstrument,
    MetrologyAgency,
    StrongInspectStandard,
    Resource,
    # 0.45.0 B1b：期间核查 / 不确定度 / 标准物质 / 溯源链（子表在前）
    TraceEdge,
    TraceNode,
    CrmIssue,
    CrmBatch,
    UncertaintyComponent,
    UncertaintyRecord,
    CheckRecord,
    CheckTemplate,
    # 0.47.0 资产合规（B3）
    ImpactTraceItem,
    ImpactTrace,
    DetectionTask,
    InstallRecord,
    ModificationOrder,
    # 0.47.0 资源总控
    ResourceAlias,
    ResourceCodeSeq,
    AssetCategory,
    # 0.48.0 资源扫码盘点（子表在前）
    ResourceCheckItem,
    ResourceCheck,
    # 0.54.0 API Key（凭据；清空测试数据时应一并移除，调用历史见 RETAINED_AUDIT_TABLES）
    ApiKey,
    # 模型中心（0.38.0）：EHS + 集成（表间只有软引用、无外键，顺序不受约束；
    # OV / WR / ER / DS 单号计数器 sys_number_seq 会一起归零，漏登记会让下次取号撞唯一键）。
    # **ehs_destroy_record 不参与清空** —— 销毁留痕是合规证据，见 RETAINED_AUDIT_TABLES。
    EnvRecord,
    OvenRecord,
    Chemical,
    WasteRecord,
    EnergyRecord,
    IntgJob,
    IntgLink,
    # 任务扩展（B5）：工序流转 / 七维分配 / 全过程追溯
    TaskTrace,
    TaskAssignment,
    TaskProcess,
    # 访客与安全域（子表在前）：
    # 注意 vis_access_log / vis_nda 属合规证据，**不参与清空**（见 RETAINED_AUDIT_TABLES）
    VisitorAlert,
    VisitorSampleHandover,
    VisitorCredential,
    VisitorApproval,
    VisitorBlacklist,
    VisitorVipPass,
    VisitorFreight,
    VisitorVisit,
    VisitorZone,
    # 审批引擎：待办 / 抄送 / 已读态是**流转状态**，可清空；
    # 但 ApprovalInstance + ApprovalRecord 是审批证据（谁在何时同意了什么），
    # **不参与清空** —— 见 RETAINED_AUDIT_TABLES。
    # 保留父表、清空子表不会触发外键问题（approval_record.instance_id → approval_instance.id）。
    ApprovalViewState,
    ApprovalCc,
    ApprovalTask,
    OaInstance,
    OaForm,
    OaRecord,
    OaRecordSet,
    OaSerialCounter,
    HrTimesheet,
    # 人员授权台账（B9-C3）：
    # HrAuthorizationEvent（只追加的授权变更轨迹）**不参与清空** —— 见 RETAINED_AUDIT_TABLES；
    # 授权行本身必须一起清空 —— AU 单号计数器同步归零，否则下次取号会撞唯一键。
    # （事件表 authorization_id 是普通 BigInteger、无外键，保留事件不影响清空授权行）
    HrAuthorization,
    # HR L1 组织架构 / 员工主数据 / 人事事务（B10-1）：事件与轨迹表先于主表删除；
    # 人事事务单号 EM 的计数器同步归零，否则下次取号会撞唯一键
    HrEmploymentEvent,
    HrOrgChange,
    HrEmployment,
    HrDelegate,
    HrEmployeeControl,
    HrEmployee,
    HrPosition,
    AiUsageLog,
    KnowledgeEntry,
    SalesQuoteSendLog,
    SalesQuotationItem,
    SalesQuotation,
    SalesQuoteTemplate,
    TenderEval,
    TenderBid,
    TenderRegistration,
    TenderProject,
    PartnerUser,
    StockOrderItem,
    StockOrder,
    PurchaseContract,
    PurchaseRequestItem,
    PurchaseRequest,
    ContractDeliverable,
    OpsActionItem,
    Contract,
    TaskProgressLog,
    TaskSampleFlow,
    TaskSample,
    TaskItem,
    TaskEntrustItem,
    TaskEntrust,
    Task,
    Report,
    SettlementConfirmRecord,
    SettlementAdjust,
    Invoice,
    Payment,
    Settlement,
    # 资产与库存域（子表在前）：编号序列与业务数据必须一起清空，
    # 否则计数器归零后会与存量单号撞唯一键
    StockLedger,
    PurchaseOrderItem,
    ReceiptItem,
    StockCountItem,
    BomLine,
    Depreciation,
    Location,
    PurchaseOrder,
    Receipt,
    StockCount,
    PrototypeLoan,
    Prototype,
    Disposal,
    ToolLoan,
    Tool,
    FixedAsset,
    Bom,
    Item,
    Warehouse,
    PartnerContact,
    PartnerStaff,
    Customer,
    Notify,
    # 注意：登录日志 LoginLog 是安全事件证据，**不参与清空** —— 见 RETAINED_AUDIT_TABLES
    NumberSeq,
    UserEmergencyContact,
    UserBankAccount,
]

# 合规证据表：一键清空**不触碰**（《合规开发原则》4.4 审计日志只追加、不可清空）
#
# 这张清单是「一个 admin 账号 + 密码 + "CLEAR" 能不能销毁证据」的唯一闸门。
# 历史上它只列了 4 张表，导致清空会物理删除：
#   · hr_authorization_event（只追加的授权变更轨迹 —— B9-C3 的核心证据）
#   · sys_login_log（登录证据）
#   · approval_record + approval_instance（审批时间线 —— 谁在何时同意了什么）
#   · sys_recycle_bin（未到 180 天保留期的回收站条目 —— 绕过保留闸门）
# 而 sys_audit_log 被保留，于是表面「审计没丢」，实际四条证据链被清空。
RETAINED_AUDIT_TABLES = (
    AuditLog,  # sys_audit_log —— 审计追踪 + 哈希链
    KnowledgeLinkLog,  # kb_link_log —— 外部分享访问/上传留痕（只追加）
    VisitorAccessLog,  # vis_access_log —— 访客通行审计（只追加）
    VisitorNda,  # vis_nda —— 保密协议电子签证据
    HrAuthorizationEvent,  # hr_authorization_event —— 授权变更轨迹（只追加，B9-C3）
    LoginLog,  # sys_login_log —— 登录/失败/MFA 事件
    ApprovalInstance,  # approval_instance —— 审批实例（含表单快照）
    ApprovalRecord,  # approval_record —— 审批时间线（与实例成对保留：record 有指向 instance 的外键）
    RecycleBin,  # sys_recycle_bin —— 保留期内的回收站条目（清空会绕过 180 天闸门）
    # qms_controlled_doc —— 受控文件台账（手册/程序/作业指导书的编号、版本、批准日期、发放范围）。
    # 它是体系运行的证据而非测试数据：客户审厂与内审都要看「现行版本是哪一版、谁批准的」，
    # 清空等于把体系文件登记册抹掉。**注意它不发号**（doc_no 手填），不登记进 _PURGE_TABLES
    # 不会造成单号计数器归零撞唯一键。
    ControlledDoc,
    # ehs_destroy_record —— 数据与样件销毁单（销毁了什么、谁执行、谁见证）。
    # 与受控文件同口径：这是「不可逆动作已经发生」的证据，清空等于抹掉销毁记录。
    # **注意它发号**（DS 单号）—— 不登记进 _PURGE_TABLES 意味着计数器不会归零，
    # 而 `next_unique_no` 取号会逐号试探跳过已占用号，所以保留行不会让下次取号撞键。
    DestroyRecord,
    # mc_scan_log —— 模型中心每日扫描发现留痕（校准/许可/借出/保养/CAPA/受控文件到期）。
    # 只追加、无「已处理」列、无任何改删端点；清空它等于把「哪天发现过什么逾期」抹掉。
    # **注意它不发号**（ref_no 记的是被扫单据的号，不是自己的号），不进 _PURGE_TABLES
    # 也不会造成单号计数器归零撞唯一键。
    ScanLog,
    # 0.54.0 API Key 调用历史（只追加的接口调用证据，清空不可恢复）
    ApiKeyCallLog,
    SupplierListSnapshot,
    ProjectShipmentEvent,
)

# uploads 下属于业务数据的子目录（branding 等品牌文件保留）
_PURGE_UPLOAD_DIRS = (
    "contract",
    "report",
    "portal",
    "partner",
    "task_progress",
    "knowledge",
    "feedback",
    "oa",
    "ai",
    "digital_asset",  # 数模文件（GB 级，0.36.0；软删不删盘，清空测试数据时一并清盘）
    "metrology",  # 计量证书附件（0.45.0，统一附件 domain=metrology）
)

CONFIRM_WORD = "CLEAR"


def settings_out(db: Session) -> dict:
    return {
        "backup": {
            "enabled": get_value(db, KEY_BACKUP_ENABLED) == "1",
            "time": get_value(db, KEY_BACKUP_TIME, DEFAULT_BACKUP_TIME),
            "retention": int(get_value(db, KEY_BACKUP_RETENTION, str(DEFAULT_RETENTION)) or DEFAULT_RETENTION),
            "dir": get_value(db, KEY_BACKUP_DIR),
            "mysqldumpAvailable": bool(backup_svc.mysqldump_path()),
            "dbBackend": "sqlite" if settings.db_url.startswith("sqlite") else "mysql",
        },
        "showDemoAccounts": get_value(db, KEY_SHOW_DEMO) == "1",
    }


def update_settings(db: Session, body, user_id: int) -> dict:
    if body.backup is not None:
        b = body.backup
        if b.enabled is not None:
            set_value(db, KEY_BACKUP_ENABLED, "1" if b.enabled else "0", user_id, "每日自动备份开关")
        if b.time is not None:
            set_value(db, KEY_BACKUP_TIME, b.time, user_id, "每日备份时刻 HH:MM")
        if b.retention is not None:
            set_value(db, KEY_BACKUP_RETENTION, str(b.retention), user_id, "备份保留份数")
        if b.dir is not None:
            set_value(db, KEY_BACKUP_DIR, b.dir.strip(), user_id, "备份目录")
    if body.show_demo_accounts is not None:
        set_value(db, KEY_SHOW_DEMO, "1" if body.show_demo_accounts else "0", user_id, "登录页显示演示账号")
    db.flush()
    return settings_out(db)


def do_backup(db: Session, kind: str) -> dict:
    info = backup_svc.run_backup(kind=kind, configured_dir=get_value(db, KEY_BACKUP_DIR))
    retention = int(get_value(db, KEY_BACKUP_RETENTION, str(DEFAULT_RETENTION)) or DEFAULT_RETENTION)
    backup_svc.apply_retention(retention, get_value(db, KEY_BACKUP_DIR))
    # 备份成功后自动锚定审计链（docs/compliance-baseline.md 的承诺）。
    # 锚点写失败不能影响备份本身 —— 备份是数据安全底线，锚点是取证增强。
    try:
        from app.common import audit as audit_svc

        anchor = audit_svc.write_anchor(db)
        db.commit()
        info["anchorSeq"] = anchor.get("seq")
    except Exception:  # noqa: BLE001
        logger.exception("备份后写审计锚点失败（不影响备份结果）")
        db.rollback()
    return info


# ---------------- 清空前的邮箱确认码（B14：密码 + 确认词之外的第三道闸门） ----------------

PURGE_CODE_TTL_SEC = 5 * 60
PURGE_CODE_COOLDOWN_SEC = 60
PURGE_CODE_FAIL_LIMIT = 5


def _purge_redis():
    """取 Redis 客户端；不可用时**拒绝操作**（fail-closed）—— 校验服务挂了不能当成"通过"。"""
    from app.core.redis import get_redis

    try:
        return get_redis()
    except Exception as exc:  # noqa: BLE001
        raise BizException(R.GENERIC_SYSTEM, "验证码服务不可用，已阻止操作") from exc


def send_purge_code(db: Session, admin: User, ip: str = "") -> dict:
    """给当前管理员邮箱发 6 位确认码（60 秒冷却、5 分钟有效、一次性）。

    管理员**没登记邮箱**就直接拒绝（30012）—— 不允许"没有邮箱也能清空全站数据"。
    """
    from app.common.audit import record as audit
    from app.core import ratelimit
    from app.modules.auth.service import mask_email
    from app.modules.settings import notify

    email = (admin.email or "").strip().lower()
    if not email:
        raise BizException(R.MAINTENANCE_PURGE_EMAIL_MISSING)
    ratelimit.guard(
        "maintenance_purge_code",
        ip=ip,
        account=str(admin.id),
        limit_ip=10,
        limit_account=3,
        window_sec=60,
        message="确认码发送过于频繁，请稍后再试",
    )
    r = _purge_redis()
    if r.get(f"purge_code_send:{admin.id}"):
        raise BizException(R.AUTH_MFA_SEND_TOO_OFTEN, http_status=429)
    r.setex(f"purge_code_send:{admin.id}", PURGE_CODE_COOLDOWN_SEC, "1")

    code = f"{secrets.randbelow(1000000):06d}"
    r.setex(f"purge_code:{admin.id}", PURGE_CODE_TTL_SEC, code)
    r.delete(f"purge_code_fail:{admin.id}")

    mode = notify.send_email(
        db,
        email,
        "清空测试数据确认码",
        f"您正在执行「一键清空测试数据」。确认码 {code}，{PURGE_CODE_TTL_SEC // 60} 分钟内有效、仅可使用一次。"
        "如非本人操作，请立即修改密码并检查账号安全。",
    )
    audit(
        db,
        user_id=admin.id,
        module="admin",
        action="maintenance_purge_code",
        detail={"target": mask_email(email), "mode": mode},
        ip=ip,
    )
    db.commit()
    out: dict = {"sent": True, "cooldown": PURGE_CODE_COOLDOWN_SEC, "mode": mode, "target": mask_email(email)}
    if settings.is_dev:
        out["debugCode"] = code  # 仅非生产环境回显，生产（ENV=prod）绝不返回
    return out


def _verify_purge_code(admin: User, code: str) -> None:
    """校验并一次性消费确认码；错 5 次即作废（必须重新获取）。"""
    r = _purge_redis()
    stored = r.get(f"purge_code:{admin.id}")
    if not stored:
        raise BizException(R.MAINTENANCE_PURGE_CODE_INVALID, "请先获取邮箱确认码")
    if not secrets.compare_digest(str(stored), (code or "").strip()):
        fail_key = f"purge_code_fail:{admin.id}"
        n = r.incr(fail_key)
        r.expire(fail_key, PURGE_CODE_TTL_SEC)
        if n >= PURGE_CODE_FAIL_LIMIT:
            r.delete(f"purge_code:{admin.id}")
            r.delete(fail_key)
            raise BizException(R.MAINTENANCE_PURGE_CODE_INVALID, "错误次数过多，请重新获取确认码")
        raise BizException(R.MAINTENANCE_PURGE_CODE_INVALID)
    r.delete(f"purge_code:{admin.id}")
    r.delete(f"purge_code_fail:{admin.id}")


def purge(
    db: Session,
    admin: User,
    password: str,
    confirm: str,
    force_backup_skip: bool,
    email_code: str = "",
) -> dict:
    """一键清空测试数据。

    三道闸门：当前管理员密码 + 确认词 + **邮箱确认码**（B14）；执行前自动备份（失败则阻止）。
    确认码在密码/确认词/备份全部通过后才消费 —— 前面任何一步失败都不烧掉确认码。
    """
    if not verify_password(password, admin.password_hash):
        raise BizException(R.AUTH_OLD_PASSWORD_WRONG, "当前密码不正确")
    if confirm != CONFIRM_WORD:
        raise BizException(R.GENERIC_PARAM, f"请输入确认词 {CONFIRM_WORD}")

    backup_info = None
    try:
        backup_info = do_backup(db, kind="manual")
    except Exception as exc:  # noqa: BLE001 备份失败默认阻止清空
        if not force_backup_skip:
            raise BizException(
                R.GENERIC_PARAM,
                f"清空前自动备份失败（{exc.__class__.__name__}），已阻止操作；如确认跳过备份请勾选 forceBackupSkip",
            ) from exc

    counts: dict[str, int] = {}
    _verify_purge_code(admin, email_code)
    for model in _PURGE_TABLES:
        result = db.execute(delete(model))
        counts[model.__tablename__] = result.rowcount

    # 非 admin 用户及其关联（角色绑定/任职/偏好）
    admin_id = admin.id
    for model in (UserRole, UserDept, UserPref):
        counts[model.__tablename__] = db.execute(delete(model).where(model.user_id != admin_id)).rowcount
    counts["sys_user"] = db.execute(delete(User).where(User.id != admin_id)).rowcount

    # 上传目录业务文件
    removed_files = 0
    for sub in _PURGE_UPLOAD_DIRS:
        d = Path(settings.upload_dir) / sub
        if d.exists():
            for f in d.rglob("*"):
                if f.is_file():
                    try:
                        f.unlink()
                        removed_files += 1
                    except OSError:
                        pass
    counts["upload_files"] = removed_files

    # 吊销全部 refresh token（所有会话下线，含 admin 自己——前端跳登录页）
    try:
        from app.core.redis import get_redis

        r = get_redis()
        keys = list(r.scan_iter("refresh:*"))
        if keys:
            r.delete(*keys)
        counts["refresh_tokens_revoked"] = len(keys)
    except Exception:  # noqa: BLE001 Redis 不可用不阻断清空（access token 短效且用户已删）
        counts["refresh_tokens_revoked"] = -1

    return {
        "counts": counts,
        "backup": backup_info,
        # 合规证据表不参与清空 —— 明确回报，避免误以为"审计日志也被清了"
        "retainedAuditTables": [m.__tablename__ for m in RETAINED_AUDIT_TABLES],
    }
