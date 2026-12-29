"""资产与库存入参模型。"""

from pydantic import Field, model_validator

from app.core.schemas import CamelModel, OptionalDate

# ---------------- 仓库与库位 ----------------


class WarehouseIn(CamelModel):
    # 0.61.0：编码一律自动发放（CK 前缀，编号规则 warehouse）——创建时忽略客户端传号、
    # 更新不可改；字段保留仅为兼容旧客户端提交（值被忽略）。
    code: str = Field("", max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    dept_id: int | None = None
    address: str = Field("", max_length=255)
    manager_id: int | None = None
    manager_name: str = Field("", max_length=64)
    capacity: int | None = Field(None, ge=0, le=100000)
    phone: str = Field("", max_length=32)
    remark: str = Field("", max_length=500)
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    version: int | None = None


class LocationIn(CamelModel):
    warehouse_id: int
    # 0.61.0：编码一律自动发放（KW 前缀，编号规则 warehouse_location），同 WarehouseIn
    code: str = Field("", max_length=32)
    name: str = Field("", max_length=128)
    area: str = Field("", max_length=64)
    capacity: float | None = Field(None, ge=0, le=9999999999.99)
    remark: str = Field("", max_length=500)
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    version: int | None = None


# ---------------- 存货档案 ----------------


class ItemIn(CamelModel):
    # 0.61.0：编码一律自动发放（WL 前缀，编号规则 inventory_item），同 WarehouseIn
    code: str = Field("", max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    spec: str = Field("", max_length=255)
    unit: str = Field("", max_length=16)
    category: str = Field("", max_length=32)
    unit_price: float | None = Field(None, ge=0, le=999999999999.99)
    safety_stock: float = Field(0, ge=0, le=9999999999.99)
    max_stock: float = Field(0, ge=0, le=9999999999.99)
    default_warehouse_id: int | None = None
    default_location_id: int | None = None
    supplier_id: int | None = None
    manufacturer: str = Field("", max_length=128)
    dept_id: int | None = None
    stagnant_days: int = Field(90, ge=0, le=3650)
    remark: str = Field("", max_length=500)
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    version: int | None = None


# ---------------- BOM（物料清单） ----------------


class BomLineIn(CamelModel):
    item_id: int | None = None
    item_code: str = Field("", max_length=32)
    item_name: str = Field(..., min_length=1, max_length=128)
    spec: str = Field("", max_length=255)
    unit: str = Field("", max_length=16)
    qty: float = Field(1, gt=0, le=9999999999.99)
    loss_rate: float = Field(0, ge=0, le=100)
    ref_designator: str = Field("", max_length=128)
    position: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)


class BomIn(CamelModel):
    parent_item_id: int
    bom_version: str = Field("V1.0", min_length=1, max_length=32)
    effective_date: OptionalDate = None
    remark: str = Field("", max_length=2000)
    lines: list[BomLineIn] = Field(default_factory=list, min_length=1)
    version: int | None = None


# ---------------- 采购订单 ----------------


class PurchaseOrderItemIn(CamelModel):
    item_id: int | None = None
    item_code: str = Field("", max_length=32)
    item_name: str = Field(..., min_length=1, max_length=255)
    spec: str = Field("", max_length=255)
    unit: str = Field("", max_length=16)
    quantity: float = Field(..., gt=0, le=9999999999.99)
    price: float | None = Field(None, ge=0, le=999999999999.99)
    remark: str = Field("", max_length=500)


class PurchaseOrderIn(CamelModel):
    title: str = Field(..., min_length=1, max_length=255)
    # 采购双线合一（0.26.0）：可挂采购合同 pur_contract.id（采购域只读引用，不建第二张合同表）
    contract_id: int | None = None
    supplier_id: int
    dept_id: int | None = None
    order_date: OptionalDate = None
    arrive_date: OptionalDate = None
    total_amount: float | None = Field(None, ge=0, le=999999999999.99)
    handler_id: int | None = None
    handler_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=2000)
    items: list[PurchaseOrderItemIn] = Field(default_factory=list, min_length=1)
    version: int | None = None


# ---------------- 到货验收 ----------------


class ReceiptItemIn(CamelModel):
    item_id: int | None = None
    item_code: str = Field("", max_length=32)
    item_name: str = Field(..., min_length=1, max_length=255)
    spec: str = Field("", max_length=255)
    unit: str = Field("", max_length=16)
    quantity: float = Field(..., ge=0, le=9999999999.99)
    qualified_qty: float = Field(..., ge=0, le=9999999999.99)
    location_id: int | None = None
    price: float | None = Field(None, ge=0, le=999999999999.99)
    remark: str = Field("", max_length=500)


class ReceiptIn(CamelModel):
    order_id: int | None = None
    warehouse_id: int | None = None
    supplier_id: int | None = None
    arrive_date: OptionalDate = None
    inspector_id: int | None = None
    inspector_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=2000)
    items: list[ReceiptItemIn] = Field(default_factory=list, min_length=1)
    version: int | None = None

    @model_validator(mode="after")
    def _qualified_not_over(self):
        for i in self.items:
            if i.qualified_qty > i.quantity:
                raise ValueError("合格数量不能大于到货数量")
        return self


# ---------------- 库存台账 ----------------


class LedgerIn(CamelModel):
    direction: str = Field(..., pattern="^(in|out)$")
    item_id: int
    warehouse_id: int | None = None
    location_id: int | None = None
    quantity: float = Field(..., gt=0, le=9999999999.99)
    unit_price: float | None = Field(None, ge=0, le=999999999999.99)
    reason: str = Field("manual", max_length=32)
    dept_id: int | None = None
    happen_at: OptionalDate = None
    remark: str = Field("", max_length=500)
    version: int | None = None


# ---------------- 库存盘点 ----------------


class StockCountItemIn(CamelModel):
    item_id: int | None = None
    item_code: str = Field("", max_length=32)
    item_name: str = Field(..., min_length=1, max_length=128)
    unit: str = Field("", max_length=16)
    location_id: int | None = None
    #: **只读 / 已废弃** —— 服务端一律按「该存货 × 该库位」实时取账面数，忽略入参。
    #: 保留字段只是为了让前端旧版本仍能原样提交（不会 422），**不要**依赖它。
    book_qty: float = Field(
        0,
        ge=0,
        le=9999999999.99,
        deprecated="账面数量由服务端实时计算，入参被忽略",
    )
    actual_qty: float = Field(0, ge=0, le=9999999999.99)
    reason: str = Field("", max_length=255)


class StockCountIn(CamelModel):
    warehouse_id: int | None = None
    count_date: OptionalDate = None
    operator_id: int | None = None
    operator_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=2000)
    items: list[StockCountItemIn] = Field(default_factory=list, min_length=1)
    version: int | None = None


# ---------------- 样车样件 ----------------


class PrototypeIn(CamelModel):
    # 0.61.0：编码一律自动发放（YC 前缀，编号规则 prototype），同 WarehouseIn
    code: str = Field("", max_length=64)
    name: str = Field(..., min_length=1, max_length=128)
    kind: str = Field("", max_length=32)
    model: str = Field("", max_length=64)
    vin: str = Field("", max_length=64)
    dept_id: int | None = None
    location_id: int | None = None
    purchase_date: OptionalDate = None
    value: float | None = Field(None, ge=0, le=999999999999.99)
    remark: str = Field("", max_length=500)
    status: str = Field("in_stock", pattern="^(in_stock|loaned|maintenance|scrapped)$")
    version: int | None = None


class _LoanDateOrderMixin:
    """应归还日期不得早于领用日期（FB202612160004：倒挂日期曾可入库，
    创建即「已逾期」但列表显示「已借出」）。工具借还与样件借出共用。"""

    @model_validator(mode="after")
    def _dates_ordered(self):
        loan = getattr(self, "loan_date", None)
        due = getattr(self, "due_date", None)
        if loan and due and due < loan:
            raise ValueError("应归还日期不能早于领用日期")
        return self


class PrototypeLoanIn(_LoanDateOrderMixin, CamelModel):
    prototype_id: int
    borrower_id: int | None = None
    borrower_name: str = Field("", max_length=64)
    dept_id: int | None = None
    loan_date: OptionalDate = None
    due_date: OptionalDate = None
    purpose: str = Field("", max_length=500)
    handler_id: int | None = None
    handler_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)
    version: int | None = None


class LoanReturnIn(CamelModel):
    return_date: OptionalDate = None
    remark: str = Field("", max_length=500)
    return_condition: str = Field("", max_length=16)


# ---------------- 资产与折旧 ----------------


class FixedAssetIn(CamelModel):
    asset_no: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    category: str = Field("", max_length=32)
    model: str = Field("", max_length=64)
    spec: str = Field("", max_length=255)
    dept_id: int | None = None
    custodian_id: int | None = None
    custodian_name: str = Field("", max_length=64)
    location: str = Field("", max_length=255)
    purchase_date: OptionalDate = None
    original_value: float | None = Field(None, ge=0, le=999999999999.99)
    salvage_rate: float = Field(0.05, ge=0, le=1)
    useful_life_months: int = Field(60, ge=1, le=1200)
    remark: str = Field("", max_length=500)
    status: str = Field("in_use", pattern="^(in_use|idle|repaired|scrapped)$")
    version: int | None = None


class DepreciateIn(CamelModel):
    period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    method: str = Field("straight_line", pattern="^(straight_line|double_declining|sum_of_years)$")
    remark: str = Field("", max_length=500)


class DepreciationIn(CamelModel):
    asset_id: int
    period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    amount: float = Field(..., ge=0, le=999999999999.99)
    method: str = Field("straight_line", pattern="^(straight_line|double_declining|sum_of_years)$")
    remark: str = Field("", max_length=500)
    version: int | None = None


# ---------------- 处置与报废 ----------------


class DisposalIn(CamelModel):
    asset_id: int = Field(..., gt=0)
    asset_kind: str = Field("asset", pattern="^(asset|equipment)$")
    disposal_type: str = Field("scrap", pattern="^(scrap|sell|donate|transfer)$")
    apply_date: OptionalDate = None
    disposal_amount: float | None = Field(None, ge=0, le=999999999999.99)
    reason: str = Field("", max_length=1000)
    handler_id: int | None = None
    handler_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)
    version: int | None = None


# ---------------- 工具与领用 ----------------


class ToolIn(CamelModel):
    tool_no: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    spec: str = Field("", max_length=255)
    model: str = Field("", max_length=64)
    category: str = Field("", max_length=32)
    unit: str = Field("", max_length=16)
    warehouse_id: int | None = None
    dept_id: int | None = None
    purchase_date: OptionalDate = None
    value: float | None = Field(None, ge=0, le=999999999999.99)
    remark: str = Field("", max_length=500)
    status: str = Field("in_stock", pattern="^(in_stock|loaned|maintenance|scrapped)$")
    version: int | None = None


class ToolLoanIn(_LoanDateOrderMixin, CamelModel):
    tool_id: int | None = None
    target_type: str = Field("tool", pattern="^(tool|instrument)$")
    instrument_id: int | None = None
    task_id: int | None = None
    project_id: int | None = None
    plan_id: int | None = None
    borrower_id: int | None = None
    borrower_name: str = Field("", max_length=64)
    dept_id: int | None = None
    loan_date: OptionalDate = None
    due_date: OptionalDate = None
    purpose: str = Field("", max_length=500)
    remark: str = Field("", max_length=500)
    version: int | None = None


class MaterialReqItemIn(CamelModel):
    id: int | None = None
    item_id: int
    req_qty: float = Field(..., gt=0, le=999999999)
    purpose: str = Field("", max_length=255)
    unit: str = Field("", max_length=16)


class MaterialReqIn(CamelModel):
    task_id: int | None = None
    project_id: int | None = None
    plan_id: int | None = None
    center: str = Field("", max_length=32)
    applicant_id: int | None = None
    applicant_name: str = Field("", max_length=64)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=128)
    warehouse_id: int | None = None
    warehouse_name: str = Field("", max_length=128)
    warehouse: str = Field("", max_length=32)
    source_type: str = Field("manual", max_length=32)
    source_id: int | None = None
    remark: str = Field("", max_length=1000)
    items: list[MaterialReqItemIn] = Field(default_factory=list)
    version: int | None = None
