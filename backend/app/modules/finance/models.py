"""财务 5 表：fin_settlement / fin_invoice / fin_payment / fin_settlement_confirm / fin_settlement_adjust。"""

from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import BigInteger, Date, DateTime, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class Settlement(BaseModel):
    """结算单：pending 待开票 → invoicing 开票审批中 → invoiced 已开票 → paid 已到账。"""

    __tablename__ = "fin_settlement"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (Index("ix_fin_settlement_status_update_time", "status", "update_time"),)

    settlement_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="结算单号 HK...")
    task_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, comment="task_task.id（一任务一结算单）")
    task_no: Mapped[str] = mapped_column(String(32), default="", comment="任务编号冗余")
    contract_no: Mapped[str] = mapped_column(String(32), default="", comment="合同号冗余")
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="客户名冗余")
    contract_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ctr_contract.id")
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="crm_customer.id")
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), comment="结算金额（= base_amount + adjust_amount）")
    # 金额口径（0.28.0）：结算金额不再纯人工录入 —— base_amount 由「合同可开票余额」推导，
    # adjust_amount 是人工调整累计（可正可负），每次变化写 fin_settlement_adjust 留痕。
    base_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=0, comment="推导基数（合同可开票余额，创建/调整时快照）"
    )
    adjust_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, comment="人工调整累计（可正可负）")
    invoiceable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), comment="可开票金额")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="最近一次开票审批实例"
    )
    # 客户确认（开票前置）：空=未发送，pending=待确认，confirmed=已确认，objected=有异议
    confirm_status: Mapped[str] = mapped_column(String(16), default="", index=True, comment="客户确认状态")
    confirm_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="代客确认操作人")
    confirm_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="确认时间")
    confirm_note: Mapped[str] = mapped_column(String(255), default="", comment="确认说明")


class SettlementConfirmRecord(BaseModel):
    """结算客户确认留痕：send 发送确认 / confirm 已确认 / object 有异议。"""

    __tablename__ = "fin_settlement_confirm"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    settlement_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="fin_settlement.id")
    action: Mapped[str] = mapped_column(String(16), comment="send/confirm/object")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="操作人")
    operator_name: Mapped[str] = mapped_column(String(64), default="", comment="操作人姓名冗余")
    receiver_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="站内通知收件人（send 时）")
    receiver_name: Mapped[str] = mapped_column(String(64), default="", comment="收件人姓名冗余")
    note: Mapped[str] = mapped_column(String(500), default="", comment="说明")


class SettlementAdjust(BaseModel):
    """结算金额调整留痕（0.28.0）：推导（derive）与人工调整（manual）每次变化都落一行。

    只新增不修改历史 —— 金额怎么从「合同可开票余额」变成最终结算金额，靠这张表回放。
    """

    __tablename__ = "fin_settlement_adjust"

    settlement_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="fin_settlement.id")
    action: Mapped[str] = mapped_column(String(16), default="manual", comment="derive 推导 / manual 人工调整")
    before_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, comment="调整前结算金额")
    after_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, comment="调整后结算金额")
    delta: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, comment="本次变化额（after - before）")
    base_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, comment="当时的推导基数（合同可开票余额）")
    reason: Mapped[str] = mapped_column(String(500), default="", comment="调整原因")
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="操作人")
    operator_name: Mapped[str] = mapped_column(String(64), default="", comment="操作人姓名冗余")


class Invoice(BaseModel):
    """发票：审批通过后生成（status=issued），invoice_no 由财务登记时补录。"""

    __tablename__ = "fin_invoice"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    settlement_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="fin_settlement.id")
    invoice_no: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="发票号（财务后补）")
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), comment="开票金额")
    tax_rate: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True, comment="税率 %（登记可选）")
    buyer_name: Mapped[str] = mapped_column(String(128), default="", comment="购买方名称")
    seller_name: Mapped[str] = mapped_column(String(128), default="", comment="销售方名称")
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="开票日期")
    status: Mapped[str] = mapped_column(String(16), default="approving", comment="approving/issued", index=True)
    approval_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class Payment(BaseModel):
    """到账登记：财务人工录入（网银/汇票/现金/POS）。"""

    __tablename__ = "fin_payment"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (Index("ix_fin_payment_settlement_update_time", "settlement_id", "update_time"),)

    payment_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="到账单号 DZ...")
    settlement_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="fin_settlement.id")
    pay_type: Mapped[str] = mapped_column(String(32), default="", comment="字典 pay_type")
    payer_name: Mapped[str] = mapped_column(String(128), comment="付款方名称")
    payer_account: Mapped[str] = mapped_column(String(64), default="", comment="付款方账号")
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), comment="到账金额")
    bank: Mapped[str] = mapped_column(String(128), default="", comment="付款银行")
    paid_at: Mapped[date] = mapped_column(Date, comment="到账日期")
    status: Mapped[str] = mapped_column(
        String(16), default="draft", index=True, comment="draft/approving/confirmed/rejected", nullable=True
    )
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="回款复核审批实例 approval_instance.id"
    )
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
