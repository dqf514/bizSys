"""资产与库存模块表：ast_* 前缀。

统一框架（不自建权限/组织/公司表）：
- 部门 → `sys_dept`（`dept_id` + `dept_name` 冗余）
- 公司/供应商 → `crm_customer`（往来单位，`supplier_id` + `supplier_name` 冗余）
- 权限 → `sys_menu`（`module:resource:action`，见 seeds/init_data.py::MENU_TREE）
"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import BaseModel

# ---------------- 仓库与库位 ----------------


class Warehouse(BaseModel):
    """仓库主数据。状态：enabled/disabled。"""

    __tablename__ = "ast_warehouse"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="仓库编码")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="仓库名称")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="归属部门 sys_dept.id")
    dept_name: Mapped[str] = mapped_column(String(128), default="", comment="部门名冗余", nullable=True)
    address: Mapped[str] = mapped_column(String(255), default="", comment="仓库地址", nullable=True)
    manager_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="负责人 sys_user.id")
    manager_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="库位总数（冗余统计）")
    phone: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, nullable=True)


class Location(BaseModel):
    """库位：归属仓库。占用/在库数量由出入库流水汇总回写。"""

    __tablename__ = "ast_location"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    warehouse_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_warehouse.id"), index=True)
    code: Mapped[str] = mapped_column(String(32), index=True, comment="库位编码")
    name: Mapped[str] = mapped_column(String(128), default="", comment="库位名称", nullable=True)
    area: Mapped[str] = mapped_column(String(64), default="", index=True, comment="所在区域", nullable=True)
    capacity: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="容量")
    used: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="占用容量", nullable=True)
    qty_on_hand: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="在库数量", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, nullable=True)


# ---------------- 存货档案 ----------------


class Item(BaseModel):
    """存货（物料）档案：在库数量的计算基准，安全库存用于预警。"""

    __tablename__ = "ast_item"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="存货编码")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="存货名称")
    spec: Mapped[str] = mapped_column(String(255), default="", comment="规格型号", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", comment="单位", nullable=True)
    category: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 stock_category", nullable=True
    )
    unit_price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="参考单价")
    safety_stock: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="安全库存", nullable=True)
    max_stock: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="库存上限", nullable=True)
    default_warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    default_location_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="供应公司 crm_customer.id"
    )
    supplier_name: Mapped[str] = mapped_column(String(128), default="", comment="供应公司名冗余", nullable=True)
    manufacturer: Mapped[str] = mapped_column(String(128), default="", comment="生产厂家", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    stagnant_days: Mapped[int] = mapped_column(
        Integer, default=90, comment="呆滞预警阈值（天，0=不预警）", nullable=True
    )
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="enabled", index=True, nullable=True)
    # --- 模型中心扩列（0.34.0）：检验状态与冻结 ---
    inspect_status: Mapped[str] = mapped_column(
        String(16), default="none", comment="字典 mc_inspect_status（none/pending/inspecting/judged）"
    )
    frozen_flag: Mapped[int] = mapped_column(Integer, default=0, comment="冻结 0/1（冻结物料不可出库）")


# ---------------- 采购订单 ----------------


class PurchaseOrder(BaseModel):
    """物资采购订单。状态机：draft → confirmed（已确认）→ closed（已完成/已入库）。"""

    __tablename__ = "ast_purchase_order"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    order_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="订单编号 PO...")
    title: Mapped[str] = mapped_column(String(255), index=True, comment="订单标题")
    # 采购双线合一（0.26.0）：物资采购订单可挂采购合同 pur_contract.id
    contract_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="关联采购合同 pur_contract.id"
    )
    contract_no: Mapped[str] = mapped_column(String(32), default="", comment="采购合同号冗余")
    contract_name: Mapped[str] = mapped_column(String(255), default="", comment="采购合同名冗余")
    supplier_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="供应公司 crm_customer.id")
    supplier_name: Mapped[str] = mapped_column(String(128), default="", comment="供应公司名冗余", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    order_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    arrive_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="预计到货日期")
    total_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="订单金额")
    handler_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    handler_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)

    items = relationship(
        "PurchaseOrderItem",
        foreign_keys="PurchaseOrderItem.order_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    # --- 模型中心扩列（0.34.0）：采购申请溯源与计价口径 ---
    request_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="来源采购申请 pur_request.id"
    )
    request_no: Mapped[str] = mapped_column(String(32), default="", comment="来源采购申请号冗余")
    price_unit: Mapped[str] = mapped_column(
        String(16), default="", comment="字典 mc_price_source（单价来源：agreement/inquiry/single_source）"
    )
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="实际到货日期")


class PurchaseOrderItem(BaseModel):
    __tablename__ = "ast_purchase_order_item"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_purchase_order.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="存货 ast_item.id")
    item_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    item_name: Mapped[str] = mapped_column(String(255), comment="存货名称")
    spec: Mapped[str] = mapped_column(String(255), default="", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 2), comment="数量", nullable=True)
    price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="单价")
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


# ---------------- 到货验收 ----------------


class Receipt(BaseModel):
    """到货验收单。状态机：draft → accepted（合格）/ partial（部分合格）/ rejected（不合格）。"""

    __tablename__ = "ast_receipt"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="验收单号 YS...")
    order_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="来源采购订单")
    order_no: Mapped[str] = mapped_column(String(32), default="", comment="采购订单号冗余", nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    warehouse_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    arrive_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="到货数量", nullable=True)
    qualified_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="合格数量", nullable=True)
    inspector_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    inspector_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="验收审批实例 approval_instance.id"
    )
    remark: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)

    items = relationship(
        "ReceiptItem",
        foreign_keys="ReceiptItem.receipt_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ReceiptItem(BaseModel):
    __tablename__ = "ast_receipt_item"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    receipt_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_receipt.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    item_name: Mapped[str] = mapped_column(String(255), comment="存货名称")
    spec: Mapped[str] = mapped_column(String(255), default="", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="到货数量", nullable=True)
    qualified_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="合格数量", nullable=True)
    location_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="入库库位")
    location_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


# ---------------- 库存台账 ----------------


class StockLedger(BaseModel):
    """库存流水（台账）。来源：到货验收/盘点调整/领用归还/手工登记；非手工来源只读。"""

    __tablename__ = "ast_ledger"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True, index=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    direction: Mapped[str] = mapped_column(String(8), index=True, comment="in 入库 / out 出库", nullable=True)
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    item_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    warehouse_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    location_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    location_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="数量（正数）", nullable=True)
    unit_price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="金额")
    reason: Mapped[str] = mapped_column(String(32), default="", index=True, comment="字典 stock_reason", nullable=True)
    biz_type: Mapped[str] = mapped_column(String(32), default="manual", index=True, comment="业务来源", nullable=True)
    biz_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    biz_no: Mapped[str] = mapped_column(String(32), default="", comment="来源单号", nullable=True)
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    happen_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, index=True, comment="发生时间", nullable=True
    )
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


# ---------------- 库存盘点 ----------------


class StockCount(BaseModel):
    """库存盘点单。状态机：draft → counting（盘点中）→ finished（已完成，差异已入账）。"""

    __tablename__ = "ast_count"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    count_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="盘点单号 PD...")
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    warehouse_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    count_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="盘点条目数", nullable=True)
    diff_count: Mapped[int] = mapped_column(Integer, default=0, comment="差异条目数", nullable=True)
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)

    items = relationship(
        "StockCountItem",
        foreign_keys="StockCountItem.count_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class StockCountItem(BaseModel):
    __tablename__ = "ast_count_item"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    count_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_count.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    item_name: Mapped[str] = mapped_column(String(128), default="")
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    location_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    location_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    book_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="账面数量", nullable=True)
    actual_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="实盘数量", nullable=True)
    diff_qty: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="差异数量", nullable=True)
    price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    diff_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="差异金额")
    reason: Mapped[str] = mapped_column(String(255), default="", comment="差异原因", nullable=True)


# ---------------- 样车样件 ----------------


class Prototype(BaseModel):
    """样车样件台账。状态：in_stock 在库 / loaned 已借出 / maintenance 维修中 / scrapped 已报废。"""

    __tablename__ = "ast_prototype"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, comment="样件编号")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="样件名称")
    kind: Mapped[str] = mapped_column(String(32), default="", index=True, comment="字典 prototype_kind", nullable=True)
    model: Mapped[str] = mapped_column(String(64), default="", comment="型号", nullable=True)
    vin: Mapped[str] = mapped_column(String(64), default="", comment="车架号/识别号", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    location_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    location_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="价值")
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="in_stock", index=True, nullable=True)


class PrototypeLoan(BaseModel):
    """样件出借归还。状态机：borrowed → returned（已归还）。"""

    __tablename__ = "ast_prototype_loan"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    loan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="借出单号 LJ...")
    prototype_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="样件 ast_prototype.id")
    prototype_code: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    prototype_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    borrower_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    borrower_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    loan_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="应归还日期")
    return_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purpose: Mapped[str] = mapped_column(String(500), default="", comment="用途", nullable=True)
    handler_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    handler_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="borrowed", index=True, nullable=True)
    # --- 模型中心扩列（0.34.0）：样件借出的项目归属与归还检查 ---
    project_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="所属项目 prj_project.id"
    )
    approver_name: Mapped[str] = mapped_column(String(64), default="", comment="审批人姓名")
    return_check: Mapped[str | None] = mapped_column(Text, nullable=True, comment="归还检查结论")
    overdue: Mapped[int] = mapped_column(Integer, default=0, comment="逾期标记 0/1（每日扫描落库）")


# ---------------- 资产与折旧 ----------------


class FixedAsset(BaseModel):
    """固定资产台账（折旧与价值）。状态：in_use 在用 / idle 闲置 / repaired 维修中 / scrapped 已报废。"""

    __tablename__ = "ast_asset"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    asset_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="资产编号 ZC...")
    resource_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="资源注册表 ast_resource.id（B1a）"
    )
    name: Mapped[str] = mapped_column(String(128), index=True, comment="资产名称")
    category: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 asset_category", nullable=True
    )
    model: Mapped[str] = mapped_column(String(64), default="", comment="型号", nullable=True)
    spec: Mapped[str] = mapped_column(String(255), default="", comment="规格", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    custodian_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="使用人")
    custodian_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    location: Mapped[str] = mapped_column(String(255), default="", comment="存放地点", nullable=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    original_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="原值")
    salvage_rate: Mapped[float] = mapped_column(Numeric(6, 4), default=0.05, comment="残值率 0-1", nullable=True)
    useful_life_months: Mapped[int] = mapped_column(Integer, default=60, comment="预计使用月数", nullable=True)
    accum_depreciation: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="累计折旧", nullable=True)
    net_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="净值")
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="in_use", index=True, nullable=True)


class Depreciation(BaseModel):
    """折旧计提记录（按期 YYYY-MM）。"""

    __tablename__ = "ast_depreciation"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    asset_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_asset.id"), index=True)
    asset_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    asset_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    period: Mapped[str] = mapped_column(String(7), index=True, comment="计提期 YYYY-MM", nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="本期折旧额", nullable=True)
    accum_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="累计折旧额", nullable=True)
    net_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0, comment="计提后净值", nullable=True)
    method: Mapped[str] = mapped_column(
        String(32), default="straight_line", comment="字典 depreciation_method", nullable=True
    )
    operator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    happen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)


# ---------------- 处置与报废 ----------------


class Disposal(BaseModel):
    """资产处置与报废。状态机：draft → approved（已批准）→ done（已处置）。"""

    __tablename__ = "ast_disposal"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    disposal_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="处置单号 CZ...")
    asset_kind: Mapped[str] = mapped_column(
        String(16),
        default="asset",
        index=True,
        comment="处置对象源：asset=固定资产 / equipment=设备台账",
    )
    asset_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="处置对象 id（按 asset_kind 指向 ast_asset.id 或 ast_equipment.id）"
    )
    asset_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    asset_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    disposal_type: Mapped[str] = mapped_column(
        String(32), default="scrap", index=True, comment="字典 disposal_type", nullable=True
    )
    apply_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    original_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="资产原值")
    net_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="处置前净值")
    disposal_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="处置收入")
    reason: Mapped[str] = mapped_column(String(1000), default="", comment="处置原因", nullable=True)
    handler_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    handler_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    approver_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approver_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    approve_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="处置审批实例 approval_instance.id"
    )
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)


# ---------------- 工具与领用 ----------------


class Tool(BaseModel):
    """工具台账。状态：in_stock 在库 / loaned 已借出 / maintenance 维修中 / scrapped 已报废。"""

    __tablename__ = "ast_tool"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    tool_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="工具编号 GJ...")
    name: Mapped[str] = mapped_column(String(128), index=True, comment="工具名称")
    spec: Mapped[str] = mapped_column(String(255), default="", comment="规格", nullable=True)
    model: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    category: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="字典 asset_category", nullable=True
    )
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    warehouse_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, comment="价值")
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="in_stock", index=True, nullable=True)
    # --- 模型中心扩列（0.34.0）：刀具/工装台账的切削参数与寿命 ---
    tool_type: Mapped[str] = mapped_column(
        String(32), default="", comment="字典 mc_tool_type（mill/drill/grind/other）"
    )
    diameter: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="直径 mm")
    length: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="刃长/总长 mm")
    coating: Mapped[str] = mapped_column(String(64), default="", comment="涂层")
    vendor: Mapped[str] = mapped_column(String(128), default="", comment="供应商名称")
    life_threshold: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="寿命阈值（h）")
    life_used: Mapped[float] = mapped_column(Numeric(12, 2), default=0, comment="已用寿命（h）")
    bind_machine: Mapped[str] = mapped_column(String(64), default="", comment="绑定设备编号")
    gauge_result: Mapped[str] = mapped_column(String(64), default="", comment="最近一次检定/校准结论")
    replaced_by: Mapped[str] = mapped_column(String(32), default="", comment="被哪把刀替换（tool_no）")


class ToolLoan(BaseModel):
    """工具领用归还。状态机：borrowed → returned（已归还）。"""

    __tablename__ = "ast_tool_loan"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    loan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="领用单号 LY...")
    target_type: Mapped[str] = mapped_column(
        String(16), default="tool", index=True, comment="tool 工具 / instrument 计量仪器"
    )
    instrument_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="仪器 ast_metrology_instrument.id"
    )
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联任务 task_task.id")
    task_no: Mapped[str] = mapped_column(String(32), default="", comment="关联任务编号快照")
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联项目 prj_project.id")
    project_no: Mapped[str] = mapped_column(String(32), default="", comment="关联项目编号快照")
    plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联排程方案 prd_plan.id")
    return_condition: Mapped[str] = mapped_column(String(16), default="", comment="归还状况 good/worn/damaged")
    tool_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="工具 ast_tool.id(仪器借用为空)"
    )
    tool_no: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    tool_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    borrower_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    borrower_name: Mapped[str] = mapped_column(String(64), default="", nullable=True)
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    loan_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="应归还日期")
    return_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purpose: Mapped[str] = mapped_column(String(500), default="", comment="用途", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="borrowed", index=True, nullable=True)


# ---------------- BOM（物料清单） ----------------


class Bom(BaseModel):
    """BOM 主表：父件（产品/总成）+ 版本。

    状态机：draft 草稿 → effective 生效 → obsolete 作废。
    同一父件同一时刻只允许一个 effective 版本（激活新版本时旧版本自动转 obsolete）。
    """

    __tablename__ = "ast_bom"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    bom_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="BOM 编号 BM...")
    parent_item_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="父件 ast_item.id")
    parent_item_code: Mapped[str] = mapped_column(String(32), default="", comment="父件编码冗余", nullable=True)
    parent_item_name: Mapped[str] = mapped_column(String(128), default="", comment="父件名称冗余", nullable=True)
    parent_spec: Mapped[str] = mapped_column(String(255), default="", comment="父件规格冗余", nullable=True)
    bom_version: Mapped[str] = mapped_column(
        String(32), default="V1.0", index=True, comment="BOM 版本号", nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, nullable=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生效日期")
    line_count: Mapped[int] = mapped_column(Integer, default=0, comment="子件行数（冗余）", nullable=True)
    remark: Mapped[str] = mapped_column(Text, nullable=True)

    lines = relationship(
        "BomLine",
        foreign_keys="BomLine.bom_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    # --- 模型中心扩列（0.34.0） ---
    bom_type: Mapped[str] = mapped_column(String(32), default="", comment="字典 mc_bom_type")
    project_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="所属项目 prj_project.id"
    )


class BomLine(BaseModel):
    """BOM 子件行：单位用量 + 损耗率 + 位号/装配位置。"""

    __tablename__ = "ast_bom_line"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    bom_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ast_bom.id"), index=True)
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="子件 ast_item.id")
    item_code: Mapped[str] = mapped_column(String(32), default="", nullable=True)
    item_name: Mapped[str] = mapped_column(String(128), default="", nullable=True)
    spec: Mapped[str] = mapped_column(String(255), default="", nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="", nullable=True)
    qty: Mapped[float] = mapped_column(Numeric(12, 2), default=1, comment="单位用量（每 1 个父件）", nullable=True)
    loss_rate: Mapped[float] = mapped_column(Numeric(6, 2), default=0, comment="损耗率 %", nullable=True)
    ref_designator: Mapped[str] = mapped_column(String(128), default="", comment="位号", nullable=True)
    position: Mapped[str] = mapped_column(String(64), default="", comment="装配位置/工序", nullable=True)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=True)
    # --- 模型中心扩列（0.34.0）：材料与工艺追溯 ---
    material_grade: Mapped[str] = mapped_column(String(64), default="", comment="材料牌号")
    heat_lot_no: Mapped[str] = mapped_column(String(64), default="", comment="炉批号")
    source_type: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_source_type")
    proc_route_no: Mapped[str] = mapped_column(String(64), default="", comment="工艺路线号")
    sop_doc_id: Mapped[str] = mapped_column(String(64), default="", comment="作业指导书受控文件号")
    is_temp: Mapped[int] = mapped_column(Integer, default=0, comment="临时替代料 0/1")

class StockReservation(BaseModel):
    """物料排程预留账：避免不同已发布方案对同一批库存重复承诺（可用量 = 现存 − 有效预留）。"""

    __tablename__ = "ast_stock_reservation"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    __table_args__ = (
        UniqueConstraint("plan_id", "item_id", "task_id", name="uq_stock_res_plan_item_task"),
    )

    item_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="ast_item.id")
    item_code: Mapped[str] = mapped_column(String(32), default="")
    item_name: Mapped[str] = mapped_column(String(255), default="")
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    task_id: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, comment="任务 id(0=汇总预留)")
    plan_id: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, comment="排程方案 id")
    qty: Mapped[float] = mapped_column(Numeric(18, 4), default=0, comment="当前有效预留数量")
    status: Mapped[str] = mapped_column(String(16), default="reserved", index=True, comment="reserved/issued/released")


class MaterialReq(BaseModel):
    """物料申领单（先申领审批，后生成出库单写库存账；库存仍只有 ast_ledger 一本账）。"""

    __tablename__ = "ast_material_req"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)

    req_no: Mapped[str] = mapped_column(String(32), unique=True, index=True, comment="申领单号 LY 前缀")
    task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    task_no: Mapped[str] = mapped_column(String(32), default="")
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    project_no: Mapped[str] = mapped_column(String(32), default="")
    plan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    center: Mapped[str] = mapped_column(String(32), default="")
    applicant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    applicant_name: Mapped[str] = mapped_column(String(64), default="")
    dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    dept_name: Mapped[str] = mapped_column(String(128), default="")
    warehouse_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    warehouse_name: Mapped[str] = mapped_column(String(128), default="")
    warehouse: Mapped[str] = mapped_column(String(32), default="", comment="仓库字典 code")
    source_type: Mapped[str] = mapped_column(String(32), default="manual")
    source_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True,
                                       comment="draft/approving/approved/partial_issued/issued/rejected/cancelled")
    flow_instance_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)


class MaterialReqItem(BaseModel):
    """物料申领明细行（record 行不建 DB 外键，按 req_id 索引关联）。"""

    __tablename__ = "ast_material_req_item"

    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=True)
    __table_args__ = (Index("ix_ast_material_req_item_req", "req_id"),)

    req_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    item_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    item_code: Mapped[str] = mapped_column(String(32), default="")
    item_name: Mapped[str] = mapped_column(String(255), default="")
    spec: Mapped[str] = mapped_column(String(255), default="")
    unit: Mapped[str] = mapped_column(String(16), default="")
    req_qty: Mapped[float] = mapped_column(Numeric(18, 4), default=0)
    issued_qty: Mapped[float] = mapped_column(Numeric(18, 4), default=0)
    purpose: Mapped[str] = mapped_column(String(255), default="")
