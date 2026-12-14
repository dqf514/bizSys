"""资产计量与校准（B1a，0.45.0）—— `ast_` 前缀第 6 组台账。

八张表，沿用 `equipment_models.py` / `maint_models.py` 的分文件惯例：

| 表 | 说明 |
| --- | --- |
| `ast_resource` | 资源注册表（最小版）：设备 / 固定资产 / 器具的身份锚点；B2 补 17 位统一码与别名 |
| `ast_resource_event` | 资源生命周期事件（只追加）：建账 / 状态 / 计量 / 证书 |
| `ast_metrology_instrument` | 器具台账（计量状态、周期、到期日、强检、限用） |
| `ast_calibration_plan` | 检定 / 校准计划（`JD` 取号，`(instrument_id, plan_date)` 唯一） |
| `ast_calibration_cert` | 证书版本库（`(cert_no, version)` 唯一；文件走统一附件） |
| `ast_metrology_agency` | 合格计量 / 检测机构名录（资质有效期） |
| `ast_calibration_exemption` | 超期降级豁免单 |
| `ast_strong_inspect_standard` | 强检类别标准（B1a 只建表与种子，B1b 出页面） |

口径（**别改**）：

1. **不建外键**：资源 / 器具 / 机构一律字符串或 id 软引用，存在性由写入时校验
   （`modelcenter/refs.py`）。跨表删除顺序因此不必绑死在「一键清空」清单里。
2. **唯一键含 `deleted`**：软删写 `deleted = 行 id`（`recycle.DELETED_AS_ID_TABLES`），
   保证同一业务键可以重建而不撞唯一键。
3. **证书版本**：同一 `cert_no` 每次修订**新建一行**，`version = max + 1`（含软删行），
   `is_latest` 只在未删除行里唯一；**绝不原地改 id**。
4. **有效期不落派生状态**：器具的 `next_date` 是台账字段（由周期 / 证书有效期计算），
   `qualified/limited/stopped/pending` 是**计量结论**，不是「是否到期」；到期由读时判定。
5. **TEXT 列不带 server default**（MySQL 限制），应用层 `default=""` 由 service 兜底。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AppendOnlyModel, BaseModel

# ---------------- 资源注册表 ----------------


class Resource(BaseModel):
    """资源注册表（`ast_resource`）。

    B1 阶段是**索引 + 非专业对象落位表**：设备 / 固定资产由 `resource_registry` 单向同步，
    专业属性仍以 `ast_equipment` / `ast_asset` 为准；`code` 留给 B2 的 17 位统一码，
    过渡期一律用 `code or legacy_code` 作为业务编码。
    """

    __tablename__ = "ast_resource"
    __table_args__ = (
        UniqueConstraint("legacy_type", "legacy_id", "deleted", name="uq_ast_resource_legacy"),
        UniqueConstraint("legacy_type", "legacy_code", "deleted", name="uq_ast_resource_legacy_code"),
        UniqueConstraint("code", "deleted", name="uq_ast_resource_code"),
    )

    code: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None, index=True, comment="统一管理编码（B2 的 17 位码）"
    )
    name: Mapped[str] = mapped_column(String(128), default="", index=True, comment="资源名称")
    object_type: Mapped[str] = mapped_column(
        String(24), default="other", index=True, comment="equipment/fixed_asset/instrument/.../other"
    )
    legacy_type: Mapped[str] = mapped_column(
        String(24), default="manual", index=True, comment="来源域 equipment/fixed_asset/instrument/manual"
    )
    legacy_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="来源域行 id")
    legacy_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="来源域业务编号 / 手工资源码")
    source: Mapped[str] = mapped_column(String(16), default="manual", comment="equipment/fixed_asset/instrument/manual")

    gate_code: Mapped[str] = mapped_column(String(16), default="", comment="GB/T 14885 门类码")
    gate_name: Mapped[str] = mapped_column(String(64), default="", comment="GB/T 14885 门类名")
    category_code: Mapped[str] = mapped_column(String(16), default="", comment="资产大类码")
    category_name: Mapped[str] = mapped_column(String(64), default="", comment="资产大类名")
    sub_category_code: Mapped[str] = mapped_column(String(16), default="", comment="资产小类码")
    sub_category_name: Mapped[str] = mapped_column(String(64), default="", comment="资产小类名")

    company_code: Mapped[str] = mapped_column(String(16), default="", comment="归口公司码")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="使用部门 sys_dept.id")
    dept_name: Mapped[str] = mapped_column(String(128), default="", comment="部门名冗余")
    site_code: Mapped[str] = mapped_column(String(16), default="", comment="场所码")
    location: Mapped[str] = mapped_column(String(128), default="", comment="安置地点")
    custodian_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="责任人 sys_user.id")
    custodian_name: Mapped[str] = mapped_column(String(64), default="", comment="责任人名冗余")

    status: Mapped[str] = mapped_column(
        String(24),
        default="in_use",
        index=True,
        comment="生命周期 12 态：in_use/limited/repairing/to_repair/planned_maint/sealed/idle/"
        "to_calibrate/to_accept/renovating/to_scrap/scrapped",
    )
    metrology_required: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否纳入计量")
    metrology_status: Mapped[str] = mapped_column(
        String(16), default="", comment="计量结论 qualified/limited/stopped/pending"
    )
    last_calibration_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="上次校准日期")
    next_calibration_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, index=True, comment="下次校准到期日"
    )

    original_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="原值")
    net_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="净值")
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="购置日期")
    enable_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="启用日期")
    scrap_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="报废日期")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ResourceEvent(AppendOnlyModel):
    """资源生命周期事件（`ast_resource_event`）—— 只追加，接口层不提供改删。"""

    __tablename__ = "ast_resource_event"

    resource_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_resource.id")
    event_type: Mapped[str] = mapped_column(
        String(24), index=True, comment="create/update/status/metrology/calibration/check/transfer/disposal"
    )
    ref_type: Mapped[str] = mapped_column(String(24), default="", comment="关联单据类型")
    ref_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联单据 id")
    ref_no: Mapped[str] = mapped_column(String(64), default="", comment="关联单号")
    summary: Mapped[str] = mapped_column(String(255), default="", comment="一句话摘要")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True, comment="明细 JSON / 文本")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="操作人")
    operator_name: Mapped[str] = mapped_column(String(64), default="", comment="操作人名")


# ---------------- 器具台账 ----------------


class MetrologyInstrument(BaseModel):
    """计量器具台账（`ast_metrology_instrument`）。单号 `JL` 取号。

    `status` 是**计量结论**：qualified 合格 / limited 准用 / stopped 停用 / pending 待检。
    到期与否由 `next_date` 读时判定，不落「过期」状态。
    """

    __tablename__ = "ast_metrology_instrument"
    __table_args__ = (UniqueConstraint("instrument_no", "deleted", name="uq_ast_metrology_instrument_no"),)

    instrument_no: Mapped[str] = mapped_column(String(32), index=True, comment="器具编号 JL-…")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(
        String(64), default="", index=True, comment="资源业务码快照（code or legacy_code）"
    )
    instrument_name: Mapped[str] = mapped_column(String(128), default="", index=True, comment="器具名称")
    model: Mapped[str] = mapped_column(String(64), default="", comment="型号")
    spec: Mapped[str] = mapped_column(String(255), default="", comment="规格")
    serial_no: Mapped[str] = mapped_column(String(64), default="", comment="出厂编号")
    manufacturer: Mapped[str] = mapped_column(String(128), default="", comment="制造单位")

    measure_range: Mapped[str] = mapped_column(String(128), default="", comment="测量范围")
    accuracy: Mapped[str] = mapped_column(String(64), default="", comment="准确度等级")
    category: Mapped[str] = mapped_column(String(16), default="calibrate", index=True, comment="verify/calibrate/check")
    mandatory: Mapped[bool] = mapped_column(Boolean, default=False, index=True, comment="是否强检")
    strong_category: Mapped[str] = mapped_column(String(32), default="", comment="强检类别码")
    legal_org: Mapped[str] = mapped_column(String(128), default="", comment="法定计量机构")

    cycle_months: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="校准周期（月）")
    cycle_days: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="校准周期（天）")
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="上次检定/校准日期")
    next_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="下次到期日")
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="qualified/limited/stopped/pending"
    )

    agency_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="ast_metrology_agency.id"
    )
    agency_name: Mapped[str] = mapped_column(String(128), default="", comment="机构名冗余")
    site_code: Mapped[str] = mapped_column(String(16), default="", comment="场所码")
    dept_name: Mapped[str] = mapped_column(String(128), default="", comment="使用部门名")
    custodian_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="责任人 sys_user.id")
    custodian_name: Mapped[str] = mapped_column(String(64), default="", comment="责任人名")
    last_cert_no: Mapped[str] = mapped_column(String(64), default="", comment="最新证书号")
    stop_reason: Mapped[str] = mapped_column(String(255), default="", comment="停用原因（stop 边必填）")

    applicable_standard: Mapped[str] = mapped_column(String(255), default="", comment="适用检定规程/标准")
    limit_params: Mapped[str] = mapped_column(String(300), default="", comment="限用量程 参数:下限-上限;…")
    trace_type: Mapped[str] = mapped_column(String(16), default="external", comment="external/self/exempt")
    exempt_reason: Mapped[str] = mapped_column(String(300), default="", comment="免校理由（EXEMPT 必填）")
    exempt_approver: Mapped[str] = mapped_column(String(64), default="", comment="免校批准人")
    remark: Mapped[str] = mapped_column(String(500), default="")


# ---------------- 检定 / 校准计划 ----------------


class CalibrationPlan(BaseModel):
    """检定 / 校准计划（`ast_calibration_plan`）。单号 `JD` 取号。"""

    __tablename__ = "ast_calibration_plan"
    __table_args__ = (
        UniqueConstraint("plan_no", "deleted", name="uq_ast_calibration_plan_no"),
        UniqueConstraint("instrument_id", "plan_date", "deleted", name="uq_ast_calibration_plan_slot"),
    )

    plan_no: Mapped[str] = mapped_column(String(32), index=True, comment="计划号 JD-…")
    instrument_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_metrology_instrument.id")
    instrument_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="器具编号冗余")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_resource.id")
    instrument_name: Mapped[str] = mapped_column(String(128), default="", comment="器具名称冗余")
    plan_type: Mapped[str] = mapped_column(
        String(16), default="calibrate", index=True, comment="verify/calibrate/check"
    )
    plan_date: Mapped[date] = mapped_column(Date, index=True, comment="计划日期")
    freq_type: Mapped[str] = mapped_column(String(16), default="month", comment="month/day")
    freq_value: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="周期值")
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="上次完成日期")

    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="计量员 sys_user.id")
    owner_name: Mapped[str] = mapped_column(String(64), default="", comment="计量员名")
    remind_days: Mapped[int] = mapped_column(Integer, default=30, comment="提前提醒天数")
    source: Mapped[str] = mapped_column(String(16), default="manual", index=True, comment="auto/manual")
    status: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/arranged/done/overdue"
    )

    done_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="完成日期")
    done_by: Mapped[str] = mapped_column(String(64), default="", comment="完成人")
    cert_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联证书 ast_calibration_cert.id")
    cert_no: Mapped[str] = mapped_column(String(64), default="", comment="证书号")
    agency_name: Mapped[str] = mapped_column(String(128), default="", comment="送检机构")
    sent_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="送检日期")
    expect_back_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="预计返回日期")
    send_no: Mapped[str] = mapped_column(String(32), default="", comment="送检单号 SJ-…")
    remark: Mapped[str] = mapped_column(String(500), default="")


# ---------------- 证书版本库 ----------------


class CalibrationCert(BaseModel):
    """检定 / 校准证书（`ast_calibration_cert`）。

    `cert_no` 是机构证书号（手填、必填），`version` 从 1 递增；同一证书号只允许一行
    `is_latest=1`（仅未删除行）。文件不落本表，走 `sys_attachment`
    （`domain="metrology"`、`owner_type="metrology_cert"`）。
    """

    __tablename__ = "ast_calibration_cert"
    __table_args__ = (
        UniqueConstraint("cert_no", "cert_version", "deleted", name="uq_ast_calibration_cert_version"),
    )

    cert_no: Mapped[str] = mapped_column(String(64), index=True, comment="机构证书号（必填）")
    #: 业务版本号（BaseModel.version 已被乐观锁占用，故列名用 `cert_version`，出参仍叫 `version`）
    cert_version: Mapped[int] = mapped_column(Integer, default=1, comment="证书版本号，从 1 递增")
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, index=True, comment="是否最新版本")
    version_count: Mapped[int] = mapped_column(Integer, default=1, comment="版本总数")
    prev_version_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="上一版本 id")

    instrument_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_metrology_instrument.id")
    instrument_no: Mapped[str] = mapped_column(String(32), default="", comment="器具编号冗余")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_resource.id")
    instrument_name: Mapped[str] = mapped_column(String(128), default="", comment="器具名称冗余")
    plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联计划 ast_calibration_plan.id")

    cert_type: Mapped[str] = mapped_column(String(16), default="calibrate", comment="verify/calibrate/check")
    agency_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_metrology_agency.id")
    agency_name: Mapped[str] = mapped_column(String(128), default="", comment="机构名冗余")
    conclusion: Mapped[str] = mapped_column(
        String(16), default="qualified", index=True, comment="qualified/limited/unqualified"
    )
    issue_date: Mapped[date] = mapped_column(Date, index=True, comment="签发日期")
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="有效期至（空=长期）")
    uncertainty: Mapped[str] = mapped_column(String(128), default="", comment="不确定度说明，如 U=0.02mm k=2")
    limit_scope: Mapped[str] = mapped_column(String(300), default="", comment="限用范围（LIMITED 必填）")

    ocr_extracted: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否由 OCR 草稿填入")
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True, comment="OCR 原文")
    uploaded_by: Mapped[str] = mapped_column(String(64), default="", comment="录入人")

    # ---- 复核（B6，0.49.0）----
    # **归档即生效**：建证书时 `_apply_cert` 已回写器具，复核是第二道眼睛；
    # 驳回才撤销效力（器具停用）。存量行迁移回填 `effective`（本来就在生效状态），
    # `reviewed_by` 为空 = 历史证书没有复核痕迹（不伪造）。
    status: Mapped[str] = mapped_column(
        String(16), default="draft", index=True, comment="draft/approving/effective/rejected"
    )
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="审批实例 id")
    reject_reason: Mapped[str] = mapped_column(String(500), default="", comment="驳回意见")
    reviewed_by_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="复核人 sys_user.id")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="", comment="复核人")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="复核时间")
    review_comment: Mapped[str] = mapped_column(String(500), default="", comment="复核意见")
    review_content_hash: Mapped[str] = mapped_column(String(64), default="", comment="签名覆盖的内容哈希")
    review_signature: Mapped[str] = mapped_column(String(128), default="", comment="电子签名（HMAC-SHA256）")
    review_sign_alg: Mapped[str] = mapped_column(String(32), default="", comment="签名算法")
    review_sign_version: Mapped[str] = mapped_column(String(16), default="", comment="签名密钥版本")
    legacy_file_path: Mapped[str] = mapped_column(
        String(500), default="", comment="旧 ast_calibration.file_path（B5 前只读）"
    )
    remark: Mapped[str] = mapped_column(String(500), default="")


# ---------------- 合格机构名录 ----------------


class MetrologyAgency(BaseModel):
    """合格计量 / 检测机构名录（`ast_metrology_agency`）。编码 `JG` 取号。

    **不并进 `crm_customer`**：校准机构资质语义（CNAS/CMA/法定机构）与采购供应商不同；
    需要时用 `crm_customer_id` 关联。
    """

    __tablename__ = "ast_metrology_agency"
    __table_args__ = (UniqueConstraint("code", "deleted", name="uq_ast_metrology_agency_code"),)

    code: Mapped[str] = mapped_column(String(32), index=True, comment="机构编码 JG-…")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="机构名称")
    type: Mapped[str] = mapped_column(
        String(16), default="calibration", index=True, comment="calibration/testing/maintenance/parts"
    )
    credit_code: Mapped[str] = mapped_column(String(32), default="", comment="统一社会信用代码")
    qual_type: Mapped[str] = mapped_column(
        String(16), default="", comment="CNAS/CMA/LEGAL/ISO17025"
    )
    qual_no: Mapped[str] = mapped_column(String(80), default="", comment="资质证书号")
    qual_valid_to: Mapped[date | None] = mapped_column(
        Date, nullable=True, index=True, comment="资质有效期至（空=长期）"
    )
    scope: Mapped[str] = mapped_column(String(500), default="", comment="认可/授权范围")
    contact: Mapped[str] = mapped_column(String(64), default="", comment="联系人")
    phone: Mapped[str] = mapped_column(String(40), default="", comment="联系电话")
    address: Mapped[str] = mapped_column(String(200), default="", comment="地址")
    rating: Mapped[str] = mapped_column(String(4), default="", comment="评级 A/B/C")
    status: Mapped[str] = mapped_column(
        String(16), default="active", index=True, comment="active/suspended/disabled"
    )
    last_eval_at: Mapped[date | None] = mapped_column(Date, nullable=True, comment="最近评价日期")
    last_eval_conclusion: Mapped[str] = mapped_column(String(300), default="", comment="最近评价结论")
    crm_customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="可选关联 crm_customer.id")
    remark: Mapped[str] = mapped_column(String(300), default="")


# ---------------- 降级豁免单 ----------------


class CalibrationExemption(BaseModel):
    """超期降级豁免单（`ast_calibration_exemption`）。单号 `MC` 取号。"""

    __tablename__ = "ast_calibration_exemption"
    __table_args__ = (UniqueConstraint("exemption_no", "deleted", name="uq_ast_calibration_exemption_no"),)

    exemption_no: Mapped[str] = mapped_column(String(32), index=True, comment="豁免单号 MC-…")
    instrument_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_metrology_instrument.id")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="ast_resource.id")
    reason: Mapped[str] = mapped_column(String(300), default="", comment="豁免理由")
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生效日期")
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True, index=True, comment="失效日期（空=长期）")
    approved_by: Mapped[str] = mapped_column(String(64), default="", comment="批准人")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True, comment="active/cancelled")
    remark: Mapped[str] = mapped_column(String(300), default="")


# ---------------- 强检类别标准 ----------------


class StrongInspectStandard(BaseModel):
    """强检类别标准（`ast_strong_inspect_standard`）—— 法定周期与法定机构对照表。"""

    __tablename__ = "ast_strong_inspect_standard"
    __table_args__ = (UniqueConstraint("category_code", "deleted", name="uq_ast_strong_inspect_standard_code"),)

    category_code: Mapped[str] = mapped_column(String(32), index=True, comment="强检类别码，如 SP_PRESSURE")
    category_name: Mapped[str] = mapped_column(String(64), comment="类别名称")
    examples: Mapped[str] = mapped_column(String(256), default="", comment="典型器具")
    cycle_months: Mapped[int] = mapped_column(Integer, default=12, comment="法定周期（月）")
    legal_org: Mapped[str] = mapped_column(String(128), default="", comment="法定计量机构")
    legal_org_code: Mapped[str] = mapped_column(String(64), default="", comment="机构授权码")
    basis: Mapped[str] = mapped_column(String(256), default="", comment="法规/规程依据")
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, comment="enabled/disabled")
    remark: Mapped[str] = mapped_column(String(500), default="")

# B1b 表在独立文件里声明；这里 import 保证 `Base.metadata` / `alembic/env.py` 能看到。
from app.modules.asset.metrology_b1b_models import (  # noqa: E402,F401
    CheckRecord,
    CheckTemplate,
    CrmBatch,
    CrmIssue,
    TraceEdge,
    TraceNode,
    UncertaintyComponent,
    UncertaintyRecord,
)
