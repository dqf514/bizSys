"""合同表（附件 0.30.0 起走全站统一附件表 `sys_attachment`，`domain='contract'`）。"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, Date, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class Contract(BaseModel):
    """状态机：draft → approving → approved / rejected / voided；审批中禁编辑。"""

    __tablename__ = "ctr_contract"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    contract_no: Mapped[str | None] = mapped_column(
        String(32), unique=True, index=True, nullable=True, comment="合同编号 HT...（提交审批时发放，draft 为空）"
    )
    name: Mapped[str] = mapped_column(String(255), index=True, comment="合同名称")
    customer_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="crm_customer.id")
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="客户名冗余")
    contract_type: Mapped[str] = mapped_column(String(32), default="", comment="字典 contract_type")
    subject_type: Mapped[str] = mapped_column(String(32), default="", comment="标的类型")
    amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="合同金额")
    start_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    pay_cycle: Mapped[str] = mapped_column(String(32), default="", comment="字典 pay_cycle")
    delivery: Mapped[str] = mapped_column(String(32), default="", comment="字典 delivery_way")
    seal_type: Mapped[str] = mapped_column(String(32), default="", comment="用印类型")
    handler_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="经办人")
    handler_name: Mapped[str] = mapped_column(String(64), default="")
    framework_no: Mapped[str] = mapped_column(String(64), default="", comment="框架合同号")
    payment_org: Mapped[str] = mapped_column(String(128), default="", comment="付款单位")
    contact_person: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="联系人")
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="联系电话")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    # 0.28.0：报价单反向链（sales_quotation.contract_id 的另一半），形成双向可查
    quotation_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="sales_quotation.id（由报价转合同时回填）"
    )
