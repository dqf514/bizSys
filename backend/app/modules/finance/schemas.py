"""财务入参模型。"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.core.schemas import CamelModel, OptionalDate


class SettlementIn(CamelModel):
    task_id: int
    # 0.28.0：金额可省略 —— 省略时由「合同可开票余额」推导；填了则差额记入调整留痕。
    amount: Decimal | None = Field(None, gt=0, le=9999999999999999.99)
    invoiceable_amount: Decimal | None = Field(None, gt=0)
    adjust_reason: str = Field("", max_length=500)
    remark: str = Field("", max_length=2000)


class AdjustIn(CamelModel):
    """结算金额调整（留痕）：给绝对值 ``amount`` 或增量 ``delta`` 二选一。"""

    amount: Decimal | None = Field(None, gt=0, le=9999999999999999.99)
    delta: Decimal | None = Field(None, ge=-9999999999999999.99, le=9999999999999999.99)
    invoiceable_amount: Decimal | None = Field(None, gt=0)
    reason: str = Field(..., min_length=1, max_length=500)

    @model_validator(mode="after")
    def _one_of(self):
        if self.amount is None and self.delta is None:
            raise ValueError("amount 与 delta 至少给一个")
        return self


class ApplyInvoiceIn(CamelModel):
    comment: str = Field("", max_length=255)


class SendConfirmIn(CamelModel):
    receiver_id: int
    note: str = Field("", max_length=500)


class ConfirmIn(CamelModel):
    action: Literal["confirm", "object"]
    note: str = Field("", max_length=500)


class InvoiceIn(CamelModel):
    invoice_no: str = Field(..., min_length=1, max_length=64)
    amount: Decimal = Field(..., gt=0, le=9999999999999999.99)
    tax_rate: Decimal | None = Field(None, ge=0, le=100)
    buyer_name: str = Field("", max_length=128)
    seller_name: str = Field("", max_length=128)
    invoice_date: OptionalDate = None


class PaymentIn(CamelModel):
    settlement_id: int
    pay_type: str = Field(..., min_length=1, max_length=32)
    payer_name: str = Field(..., min_length=1, max_length=128)
    payer_account: str = Field("", max_length=64)
    amount: Decimal = Field(..., gt=0, le=9999999999999999.99)
    bank: str = Field("", max_length=128)
    paid_at: date
    remark: str = Field("", max_length=500)
