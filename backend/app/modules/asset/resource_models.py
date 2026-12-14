"""资源总控（B2，0.47.0）：统一码序列 / 别名 / GB/T 资产分类。

- `ast_resource_code_seq`：17 位 7 段码的段内流水（行锁取号）；
- `ast_resource_alias`：旧码 / 业务码 → 统一主码；
- `ast_asset_category`：GB/T 14885-2022 门类 → 中类 → 小类（216 条种子）。

0.48.0 追加**扫码盘点**（B5）：

- `ast_resource_check`：资源盘点单（`ZD` 取号，`draft → counting → done`）；
- `ast_resource_check_item`：盘点明细（账面快照 vs 扫码结果）。

**与既有 `ast_count`（仓库物料盘点）的区别**：`ast_count` 按「仓库 × 物料 × 库位」盘数量、
结盘写库存流水；本表按**资源标签**盘「在不在位」，**不改库存、不改资源状态**，
只写资源生命周期事件（`ast_resource_event`）。两者不要合并。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class ResourceCodeSeq(BaseModel):
    """统一码段内流水（`(segment_key, year)` 唯一，行锁取号）。"""

    __tablename__ = "ast_resource_code_seq"
    __table_args__ = (
        UniqueConstraint("segment_key", "year", "deleted", name="uq_ast_resource_code_seq"),
    )

    segment_key: Mapped[str] = mapped_column(String(64), index=True, comment="属性-大类-小类-公司-部门")
    year: Mapped[int] = mapped_column(Integer, index=True, comment="年份")
    seq: Mapped[int] = mapped_column(Integer, default=0, comment="当前流水")


class ResourceAlias(BaseModel):
    """资源编码别名（旧码 / 业务码 → 统一主码）。"""

    __tablename__ = "ast_resource_alias"
    __table_args__ = (UniqueConstraint("alias_code", "deleted", name="uq_ast_resource_alias_code"),)

    alias_code: Mapped[str] = mapped_column(String(64), index=True, comment="旧码 / 业务码")
    resource_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(32), default="", comment="统一主码")
    object_type: Mapped[str] = mapped_column(String(24), default="", comment="对象类型")
    source: Mapped[str] = mapped_column(String(24), default="", comment="来源域")
    remark: Mapped[str] = mapped_column(String(255), default="")


class AssetCategory(BaseModel):
    """GB/T 14885-2022 资产分类（门类 / 中类 / 小类）。"""

    __tablename__ = "ast_asset_category"
    __table_args__ = (UniqueConstraint("full_code", "deleted", name="uq_ast_asset_category_full"),)

    gate_code: Mapped[str] = mapped_column(String(16), index=True, comment="门类码 A01…")
    gate_name: Mapped[str] = mapped_column(String(64), default="", comment="门类名")
    mid_code: Mapped[str] = mapped_column(String(16), index=True, comment="中类码")
    mid_name: Mapped[str] = mapped_column(String(64), default="", comment="中类名")
    sub_code: Mapped[str] = mapped_column(String(16), index=True, comment="小类码")
    sub_name: Mapped[str] = mapped_column(String(64), default="", comment="小类名")
    full_code: Mapped[str] = mapped_column(String(32), index=True, comment="完整分类码 A01-FW-01")
    dept_name: Mapped[str] = mapped_column(String(64), default="", comment="归口部门")
    tag: Mapped[str] = mapped_column(String(64), default="", comment="标签")
    meter: Mapped[str] = mapped_column(String(8), default="否", comment="是否计量 是/否")
    status: Mapped[str] = mapped_column(String(16), default="保留", index=True, comment="保留/新增/变更")
    remark: Mapped[str] = mapped_column(String(255), default="")


# ---------------- 扫码盘点（B5，0.48.0） ----------------


class ResourceCheck(BaseModel):
    """资源盘点单（`ast_resource_check`）。

    建单即**按范围快照**出明细行（`ast_resource_check_item`），之后范围不可改 ——
    改了范围等于换一张盘点单（历史盘点结果必须是可复核的快照）。
    """

    __tablename__ = "ast_resource_check"
    __table_args__ = (UniqueConstraint("check_no", "deleted", name="uq_ast_resource_check_no"),)

    check_no: Mapped[str] = mapped_column(String(32), index=True, comment="盘点单号 ZD-…")
    name: Mapped[str] = mapped_column(String(128), default="", comment="盘点名称")
    scope_type: Mapped[str] = mapped_column(
        String(24), default="all", index=True, comment="all/dept/object_type/status/category"
    )
    scope_value: Mapped[str] = mapped_column(String(128), default="", comment="范围取值（按 scope_type 解释）")
    plan_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="计划盘点日")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="draft/counting/done")
    total_lines: Mapped[int] = mapped_column(Integer, default=0, comment="快照明细行数")
    found_lines: Mapped[int] = mapped_column(Integer, default=0, comment="已盘到")
    missing_lines: Mapped[int] = mapped_column(Integer, default=0, comment="结盘时未盘到")
    extra_lines: Mapped[int] = mapped_column(Integer, default=0, comment="范围外盘到")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="负责人 sys_user.id")
    owner_name: Mapped[str] = mapped_column(String(64), default="", comment="负责人名冗余")
    done_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="结盘日期")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ResourceCheckItem(BaseModel):
    """盘点明细行（`ast_resource_check_item`）：账面快照 + 扫码结果。

    `result`：`pending` 未盘 / `found` 已盘到 / `missing` 结盘时仍未盘到 / `extra` 范围外盘到。
    **不写库存、不改资源状态** —— 盘点只回答「在不在位」，处置由人另行发起。
    """

    __tablename__ = "ast_resource_check_item"
    __table_args__ = (
        UniqueConstraint("check_id", "resource_id", "deleted", name="uq_ast_resource_check_item"),
    )

    check_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_resource_check.id")
    line_no: Mapped[int] = mapped_column(Integer, default=1, comment="行号")
    resource_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="ast_resource.id")
    resource_code: Mapped[str] = mapped_column(String(64), default="", index=True, comment="快照时的业务编码")
    resource_name: Mapped[str] = mapped_column(String(128), default="", comment="快照时的名称")
    object_type: Mapped[str] = mapped_column(String(24), default="", comment="快照时的对象类型")
    dept_name: Mapped[str] = mapped_column(String(128), default="", comment="快照时的部门")
    location: Mapped[str] = mapped_column(String(128), default="", comment="快照时的安置地点")
    expected_status: Mapped[str] = mapped_column(String(24), default="", comment="快照时的生命周期状态")
    result: Mapped[str] = mapped_column(
        String(16), default="pending", index=True, comment="pending/found/missing/extra"
    )
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="扫码时间")
    scanned_by: Mapped[str] = mapped_column(String(64), default="", comment="扫码人")
    scanned_code: Mapped[str] = mapped_column(String(64), default="", comment="实际扫到的码（旧码也认）")
    remark: Mapped[str] = mapped_column(String(300), default="")
