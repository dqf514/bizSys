"""CRM 客户表。"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.common.models import BaseModel
from app.core.crypto import decrypt_text_domain, encrypt_text_domain


class EncryptedIdNo(TypeDecorator):
    """证件号列 —— **落库 AES-GCM 密文，读出来是明文**（P1-3）。

    为什么用 `TypeDecorator` 而不是「在每个 router 里手动加解密」：

    - `crm_partner_staff.id_no` / `vis_visit.id_no` / `vis_nda.id_no` / `vis_blacklist.id_no`
      的**写入点分散在多个模块**（`crm/staff_service.py`、`portal/selfservice.py`、
      `portal/visit_service.py`、`visitor/router.py` …），逐点改必然漏；
    - 用了 TypeDecorator 后，Python 侧属性值**始终是明文**，所有既有逻辑
      （黑名单命中比对 `row.id_no == id_no`、NDA 签名载荷 `nda_sign_payload`）
      **一行都不用改**；只有 SQL 层看到的是密文；
    - `decrypt_text_domain` 对非 `enc:` 前缀按明文兼容返回 → **存量明文行无需
      数据迁移即可继续读**，新写入一律加密。

    两个代价（都已写进报告的「需要的迁移」）：

    1. 密文比明文长（`enc:` + base64(nonce12 + ct + tag16)），列宽必须从
       `VARCHAR(64)` 扩到 `VARCHAR(255)`，否则 INSERT 直接报 Data too long；
    2. 密文随机 nonce → **不可 SQL 比对 / 不可 LIKE 模糊搜索**，
       `search_cols` 里的 `id_no` 必须去掉（已在本批次各 router 内处理）。
    """

    impl = String(255)
    cache_ok = True

    #: 域分隔标识（子类覆盖）。`crm-*` / `vis-*` 前缀归入 `PII_KEY` 根密钥。
    domain: str = ""

    def process_bind_param(self, value, dialect):
        v = (value or "").strip()
        return encrypt_text_domain(self.domain, v) if v else ""

    def process_result_value(self, value, dialect):
        return decrypt_text_domain(self.domain, value) if value else ""


class PartnerStaffIdNo(EncryptedIdNo):
    domain = "crm-partner-staff-idno"


class Customer(BaseModel):
    """往来单位：客户/供应商统一档案（partner_type 区分，默认 customer）。"""

    __tablename__ = "crm_customer"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    customer_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="客户编号 CCxxxxx")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="客户名称")
    partner_type: Mapped[str] = mapped_column(
        String(16), default="customer", index=True, comment="customer/supplier/both"
    )
    code: Mapped[str] = mapped_column(String(64), default="", comment="客户代码")
    customer_type: Mapped[str] = mapped_column(String(32), default="", comment="字典 customer_type")
    tax_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="纳税识别号")
    tax_legacy: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        comment="旧证税号：跳过 18 位统一社会信用代码格式校验（人工审核口径，FB202612170001 §四.4）",
    )
    grade: Mapped[str] = mapped_column(String(16), default="", comment="字典 customer_grade")
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True)
    country: Mapped[str] = mapped_column(String(64), default="")
    province: Mapped[str] = mapped_column(String(64), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    bank_name: Mapped[str] = mapped_column(String(128), default="", comment="开户行")
    bank_account: Mapped[str] = mapped_column(String(64), default="", comment="银行账号")
    pay_org: Mapped[str] = mapped_column(String(128), default="", comment="付款单位")
    contact_person: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="联系人")
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="联系电话")
    license_file_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="营业执照附件ID")
    supply_category: Mapped[str] = mapped_column(
        String(255), default="", comment="字典 supply_category 多值，逗号分隔（供应商）"
    )
    supplier_rating: Mapped[str] = mapped_column(String(8), default="", comment="复用字典 customer_grade（供应商评级）")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    # --- 模型中心扩列（0.34.0）：客户保密等级 + 供应商准入 ---
    secrecy_level: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_secrecy_level")
    spec_note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="保密/技术要求说明")
    cooperation_status: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_cooperation_status")
    admit_status: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_supplier_admit_status")
    nda_valid_to: Mapped[date | None] = mapped_column(Date, nullable=True, comment="保密协议有效期至")
    admit_stage: Mapped[str] = mapped_column(String(32), default="", index=True, comment="准入审核过程阶段")
    risk_level: Mapped[str] = mapped_column(String(16), default="", comment="供应商风险等级 low/medium/high")
    parent_supplier_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="上级供方/集团关系")


class PartnerContact(BaseModel):
    """往来单位联系人。is_primary 每单位最多一个（置主时同事务清除其他）。"""

    __tablename__ = "crm_partner_contact"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("crm_customer.id"), index=True)
    name: Mapped[str] = mapped_column(String(64), comment="姓名")
    position: Mapped[str] = mapped_column(String(64), default="", comment="职务")
    phone: Mapped[str] = mapped_column(String(32), default="", comment="电话")
    email: Mapped[str] = mapped_column(String(128), default="", comment="邮箱")
    is_primary: Mapped[int] = mapped_column(default=0, comment="主要联系人 0/1")
    remark: Mapped[str] = mapped_column(String(500), default="")


class PartnerStaff(BaseModel):
    """客户方人员档案（B2 外来试验人员 / 跟踪支持人员登记备案）。

    客户通过门户自助登记 → 客户经理审核 → 抄送业务负责人与访客管理人员，
    审核通过后即可作为访客主数据（B3 访客系统据此预登记访客档案与通行凭证）。
    状态机：pending → approved / rejected；approved → disabled。
    """

    __tablename__ = "crm_partner_staff"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(64), index=True, comment="姓名")
    gender: Mapped[str] = mapped_column(String(8), default="", comment="male/female", nullable=True)
    id_no: Mapped[str] = mapped_column(
        PartnerStaffIdNo(), default="", comment="证件号（AES-GCM 密文，域 crm-partner-staff-idno；出参掩码）"
    )
    position: Mapped[str] = mapped_column(String(64), default="", comment="职务", nullable=True)
    phone: Mapped[str] = mapped_column(String(32), default="", index=True, nullable=True)
    email: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    plate_no: Mapped[str] = mapped_column(String(32), default="", comment="车牌号（车牌凭证）", nullable=True)
    company: Mapped[str] = mapped_column(String(255), default="", comment="所属单位（默认客户名）", nullable=True)
    staff_type: Mapped[str] = mapped_column(
        String(32),
        default="",
        index=True,
        comment="字典 partner_staff_type：试验人员/支持人员/见证专家/厂商工程师",
        nullable=True,
    )
    visit_purpose: Mapped[str] = mapped_column(String(255), default="", comment="来访事由", nullable=True)
    plan_visit_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    nda_signed: Mapped[int] = mapped_column(Integer, default=0, comment="是否已签 NDA（未签不放行）", nullable=True)
    visit_perm: Mapped[str] = mapped_column(
        String(255), default="", comment="可进入区域 id 列表（逗号分隔）", nullable=True
    )
    source: Mapped[str] = mapped_column(
        String(16), default="portal", index=True, comment="portal 客户自助 / internal 代登记", nullable=True
    )
    applicant_account_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    applicant_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, nullable=True)
    review_by: Mapped[int | None] = mapped_column(BigInteger)
    review_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    review_at: Mapped[datetime | None] = mapped_column(nullable=True)
    review_comment: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    biz_owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="业务负责人（审核后抄送）")
    biz_owner_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    notify_visitor_admin: Mapped[int] = mapped_column(
        Integer, default=1, comment="是否抄送访客管理人员并勾选访客系统权限", nullable=True
    )
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


class SupplierCert(BaseModel):
    """供应商证照与能力项（`crm_supplier_cert`）：CNAS/CMA/ISO 等证书与结构化能力范围。"""

    __tablename__ = "crm_supplier_cert"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    cert_type: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
    cert_no: Mapped[str] = mapped_column(String(64), default="")
    issuing_body: Mapped[str] = mapped_column(String(128), default="")
    scope_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope_items: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="valid", nullable=False, index=True)
    verified_by: Mapped[str] = mapped_column(String(64), default="")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verify_url: Mapped[str] = mapped_column(String(255), default="")
    verify_result: Mapped[str] = mapped_column(String(32), default="")
    verify_note: Mapped[str] = mapped_column(String(500), default="")
    remark: Mapped[str] = mapped_column(String(500), default="")


class SupplierListSnapshot(BaseModel):
    """合格供应商名录签名快照（`crm_supplier_list_snapshot`）：只追加版本、HMAC 防篡改。"""

    __tablename__ = "crm_supplier_list_snapshot"
    __table_args__ = (sa.UniqueConstraint("version_no", name="uq_sup_list_snapshot_ver"),)

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    signature: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    sign_version: Mapped[str] = mapped_column(String(16), default="v1", nullable=False)
    snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="current", nullable=False, index=True)
    publish_reason: Mapped[str] = mapped_column(String(255), default="")
    published_by: Mapped[str] = mapped_column(String(64), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SupplierAudit(BaseModel):
    """供应商考察与准入审核单（`crm_supplier_audit`）：评分、审批、结论回写主数据。"""

    __tablename__ = "crm_supplier_audit"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    audit_no: Mapped[str] = mapped_column(String(32), index=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    audit_type: Mapped[str] = mapped_column(String(16), default="doc", nullable=False, index=True)
    template_code: Mapped[str] = mapped_column(String(64), default="general_v1")
    template_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    template_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False, index=True)
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    veto_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conclusion: Mapped[str] = mapped_column(String(16), default="")
    audit_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    auditor: Mapped[str] = mapped_column(String(64), default="")
    risk_level: Mapped[str] = mapped_column(String(16), default="")
    admit_target_status: Mapped[str] = mapped_column(String(16), default="qualified", nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), default="")


class SupplierAuditItem(BaseModel):
    """供应商审核检查项明细（`crm_supplier_audit_item`）。"""

    __tablename__ = "crm_supplier_audit_item"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    audit_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    item_no: Mapped[str] = mapped_column(String(32), default="")
    clause_ref: Mapped[str] = mapped_column(String(64), default="")
    question: Mapped[str] = mapped_column(String(500), default="")
    veto_flag: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    star_flag: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    weight: Mapped[float] = mapped_column(sa.Numeric(6, 2), default=1)
    score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="na", nullable=False)
    evidence_note: Mapped[str] = mapped_column(String(500), default="")
    ncr_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SupplierScorecard(BaseModel):
    """供应商绩效评分卡（`crm_supplier_scorecard`）。"""

    __tablename__ = "crm_supplier_scorecard"
    __table_args__ = (sa.UniqueConstraint("customer_id", "period", "deleted", name="uq_sup_scorecard_period"),)

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    period: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    iqc_pass_rate: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    on_time_rate: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    overdue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quality_score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    delivery_score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    service_score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    total_score: Mapped[float | None] = mapped_column(sa.Numeric(5, 2), nullable=True)
    grade: Mapped[str] = mapped_column(String(16), default="")
    light: Mapped[str] = mapped_column(String(16), default="")
    scores_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="")
