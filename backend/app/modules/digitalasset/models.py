"""数模资产与 CAM 域模型（模型中心 0.36.0）。"""

from sqlalchemy import Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class AssetFile(BaseModel):
    """数模资产的一个版本（`das_asset_file`）。

    **资产码 `asset_id` 跨版本共用**，唯一键是 `(asset_id, revision_no, deleted)` ——
    同一个资产码下 R0 / R1 / R2 各一行，版本链靠 `parent_revision` 串起来。

    数模文件本身**不进 `sys_attachment`**（GB 级），落独立目录 `DIGITAL_ASSET_ROOT`，
    软删不删盘、彻底删除时由 `recycle` 的 purge hook 清盘。
    """

    __tablename__ = "das_asset_file"
    __table_args__ = (
        UniqueConstraint("asset_id", "revision_no", "deleted", name="uq_das_asset_file_revision"),
    )

    asset_id: Mapped[str] = mapped_column(String(64), index=True, comment="资产码（跨版本共用）")
    revision_no: Mapped[str] = mapped_column(String(32), index=True, comment="版本号 R0 / R1 …")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    source_format: Mapped[str] = mapped_column(String(32), default="", comment="alias/catia/step/stl/pointcloud")
    file_size_mb: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="文件大小 MB")
    checksum_sha256: Mapped[str] = mapped_column(String(64), default="", comment="文件 sha256")
    parent_revision: Mapped[str] = mapped_column(String(32), default="", comment="父版本号")
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变更原因")
    affected_cam: Mapped[str | None] = mapped_column(Text, nullable=True, comment="受影响的刀路")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 ASSET_FILE_FLOW")
    encrypted_flag: Mapped[str] = mapped_column(String(8), default="no", comment="yes/no（是否加密）")
    file_path: Mapped[str] = mapped_column(String(500), default="", comment="落盘相对路径（上传后写入）")
    file_name: Mapped[str] = mapped_column(String(255), default="", comment="原始文件名")
    remark: Mapped[str] = mapped_column(String(500), default="")


class CamToolpath(BaseModel):
    """CAM 刀路与 NC 校验（`das_cam_toolpath`）。

    `toolpath_no` **不自动取号**（规格里就是手填的工件/程序编号），唯一键建在它上面。
    `machine_id` / `fixture_id` 是软引用文本（机台 / 工装由后续批次落主数据）。
    """

    __tablename__ = "das_cam_toolpath"
    __table_args__ = (UniqueConstraint("toolpath_no", "deleted", name="uq_das_cam_toolpath_no"),)

    toolpath_no: Mapped[str] = mapped_column(String(64), index=True, comment="刀路编号（手填）")
    asset_id: Mapped[str] = mapped_column(String(64), index=True, comment="数模资产码")
    asset_revision: Mapped[str] = mapped_column(String(32), default="", comment="数模版本号")
    fixture_id: Mapped[str] = mapped_column(String(60), default="", comment="工装（软引用，S4 升级为硬引用）")
    machine_id: Mapped[str] = mapped_column(String(60), default="", index=True, comment="机台（软引用）")
    tool_no: Mapped[str] = mapped_column(String(64), default="", comment="刀具编号")
    stock_length: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True, comment="毛坯长度")
    travel_limit_check: Mapped[str] = mapped_column(String(16), default="unchecked", comment="pass/fail/unchecked")
    collision_check: Mapped[str] = mapped_column(String(16), default="unchecked", comment="pass/fail/unchecked")
    overcut_check: Mapped[str] = mapped_column(String(16), default="unchecked", comment="pass/fail/unchecked")
    simulation_time: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True, comment="仿真时长")
    post_version: Mapped[str] = mapped_column(String(64), default="", comment="后处理版本")
    nc_checksum: Mapped[str] = mapped_column(String(64), default="", index=True, comment="NC 程序校验和")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True, comment="见 TOOLPATH_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")


class ScanCheck(BaseModel):
    """扫描回灌与偏差比对（`das_scan_check`）。单号 `SM` 自动取号。"""

    __tablename__ = "das_scan_check"
    __table_args__ = (UniqueConstraint("scan_no", "deleted", name="uq_das_scan_check_no"),)

    scan_no: Mapped[str] = mapped_column(String(32), index=True, comment="扫描单号 SM-…")
    project_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="所属项目编号")
    asset_id: Mapped[str] = mapped_column(String(64), default="", index=True, comment="数模资产码")
    asset_revision: Mapped[str] = mapped_column(String(32), default="", comment="数模版本号")
    scan_device: Mapped[str] = mapped_column(String(32), default="", comment="structured_light/laser/blue_light/cmm")
    deviation_max: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True, comment="最大偏差 mm")
    point_count: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="点数")
    report_path: Mapped[str] = mapped_column(String(500), default="", comment="比对报告路径")
    inspector: Mapped[str] = mapped_column(String(64), default="", comment="检验人")
    result: Mapped[str] = mapped_column(String(16), default="", comment="pass/fail（比对完成时必填）")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, comment="见 SCAN_FLOW")
    remark: Mapped[str] = mapped_column(String(500), default="")
