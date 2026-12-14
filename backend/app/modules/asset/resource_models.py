"""资源总控（B2，0.47.0）：统一码序列 / 别名 / GB/T 资产分类。

- `ast_resource_code_seq`：17 位 7 段码的段内流水（行锁取号）；
- `ast_resource_alias`：旧码 / 业务码 → 统一主码；
- `ast_asset_category`：GB/T 14885-2022 门类 → 中类 → 小类（216 条种子）。
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Integer, String, UniqueConstraint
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
