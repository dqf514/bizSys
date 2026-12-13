"""模型中心数模资产与 MES 执行（0.36.0）：11 张新表

模型中心（塑车云脑功能规格在 bizSys 内原生重建）第三批落库动作，**只建表、不扩列**：

**数模资产与 CAM（`das_*`，3 张）**

1. `das_asset_file` —— 数模资产的一个版本（唯一键 `(asset_id, revision_no, deleted)`：资产码跨版本共用）；
2. `das_cam_toolpath` —— CAM 刀路与 NC 校验（`toolpath_no` 手填，不取号）;
3. `das_scan_check` —— 扫描回灌与偏差比对。

**MES 执行（`mes_*`，8 张）**

4. `mes_clay_batch` 油泥批次与工序报工 · 5. `mes_clay_material` 油泥材料与回收台账（牌号手填）·
6. `mes_work_order` 工单执行与报工 · 7. `mes_change_request` 工程变更（接审批引擎）·
8. `mes_am_job` 增材制造 · 9. `mes_coat_job` 喷涂烘烤 · 10. `mes_kitting` 齐套检查 ·
11. `mes_outsourcing` 外协加工与验收。

**手写而非 autogenerate**：`alembic check` 存量漂移早已是红的，autogenerate 会把不属于本次的
diff 一起吐出来；本迁移只关闭本批次自己的 diff，存量漂移保持原样。

**不建外键**：这 11 张表对项目 / 物料 / 人员 / 供应商 / 数模的引用全部是**字符串软引用**
（`project_no` / `part_no` / `asset_id` / `supplier`），存在性由写入时校验
（`modelcenter/refs.py::check_ref`）。加外键会把「一键清空」与回收站彻底删除的顺序绑死 ——
与 0.32.0 资源引用的裁定同口径。

**MySQL 的 TEXT 列不能带 DEFAULT** → `change_content` / `affected_orders` / `oven_temp_curve`
等一律 `nullable=True`，由应用层 `default=""` 兜底。

**唯一键一律含 `deleted`**：软删时写行自身 id（`recycle.DELETED_AS_ID_TABLES`），单号 / 牌号可复用。

Revision ID: nw2b3c4d5e6
Revises: nv2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "nw2b3c4d5e6"
down_revision = "nv2b3c4d5e6"
branch_labels = None
depends_on = None

_BASE_COLS = [
    sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
    sa.Column("create_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
    sa.Column("create_by", sa.BigInteger(), nullable=True, comment="创建人"),
    sa.Column("update_time", sa.DateTime(), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
    sa.Column("update_by", sa.BigInteger(), nullable=True, comment="更新人"),
    sa.Column("version", sa.Integer(), nullable=True, comment="乐观锁版本"),
    sa.Column("deleted", sa.Integer(), nullable=False, comment="逻辑删除 0/1"),
]

#: 表名 → 需要建索引的列（与模型 `index=True` 一一对应；索引名走 SQLAlchemy 默认 `ix_<表>_<列>`）
_INDEXES: dict[str, tuple[str, ...]] = {
    "das_asset_file": ("asset_id", "revision_no", "project_no", "status"),
    "das_cam_toolpath": ("toolpath_no", "asset_id", "machine_id", "nc_checksum", "status"),
    "das_scan_check": ("scan_no", "project_no", "asset_id", "status"),
    "mes_clay_batch": ("clay_batch_no", "project_no", "status"),
    "mes_clay_material": ("material_grade", "status"),
    "mes_work_order": (
        "work_order_no",
        "project_no",
        "part_no",
        "operator_id",
        "machine_id",
        "nc_checksum",
        "anomaly_flag",
        "status",
    ),
    "mes_change_request": ("change_no", "project_no", "status", "flow_instance_id"),
    "mes_am_job": ("am_job_no", "project_no", "status"),
    "mes_coat_job": ("coat_job_no", "project_no", "status"),
    "mes_kitting": ("kitting_no", "plan_no", "project_no", "status"),
    "mes_outsourcing": ("order_no", "project_no", "part_no", "status"),
}


def upgrade() -> None:
    # ---------------- 数模资产与 CAM ----------------
    op.create_table(
        "das_asset_file",
        sa.Column("asset_id", sa.String(64), nullable=False, comment="资产码（跨版本共用）"),
        sa.Column("revision_no", sa.String(32), nullable=False, comment="版本号 R0 / R1 …"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column(
            "source_format", sa.String(32), nullable=False, server_default="", comment="alias/catia/step/stl/pointcloud"
        ),
        sa.Column("file_size_mb", sa.Numeric(12, 2), nullable=True, comment="文件大小 MB"),
        sa.Column("checksum_sha256", sa.String(64), nullable=False, server_default="", comment="文件 sha256"),
        sa.Column("parent_revision", sa.String(32), nullable=False, server_default="", comment="父版本号"),
        sa.Column("change_reason", sa.Text(), nullable=True, comment="变更原因"),
        sa.Column("affected_cam", sa.Text(), nullable=True, comment="受影响的刀路"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 ASSET_FILE_FLOW"),
        sa.Column("encrypted_flag", sa.String(8), nullable=False, server_default="no", comment="yes/no（是否加密）"),
        sa.Column(
            "file_path", sa.String(500), nullable=False, server_default="", comment="落盘相对路径（上传后写入）"
        ),
        sa.Column("file_name", sa.String(255), nullable=False, server_default="", comment="原始文件名"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_id", "revision_no", "deleted", name="uq_das_asset_file_revision"),
    )

    op.create_table(
        "das_cam_toolpath",
        sa.Column("toolpath_no", sa.String(64), nullable=False, comment="刀路编号（手填）"),
        sa.Column("asset_id", sa.String(64), nullable=False, comment="数模资产码"),
        sa.Column("asset_revision", sa.String(32), nullable=False, server_default="", comment="数模版本号"),
        sa.Column(
            "fixture_id", sa.String(60), nullable=False, server_default="", comment="工装（软引用，S4 升级为硬引用）"
        ),
        sa.Column("machine_id", sa.String(60), nullable=False, server_default="", comment="机台（软引用）"),
        sa.Column("tool_no", sa.String(64), nullable=False, server_default="", comment="刀具编号"),
        sa.Column("stock_length", sa.Numeric(12, 2), nullable=True, comment="毛坯长度"),
        sa.Column(
            "travel_limit_check",
            sa.String(16),
            nullable=False,
            server_default="unchecked",
            comment="pass/fail/unchecked",
        ),
        sa.Column(
            "collision_check",
            sa.String(16),
            nullable=False,
            server_default="unchecked",
            comment="pass/fail/unchecked",
        ),
        sa.Column(
            "overcut_check",
            sa.String(16),
            nullable=False,
            server_default="unchecked",
            comment="pass/fail/unchecked",
        ),
        sa.Column("simulation_time", sa.Numeric(10, 2), nullable=True, comment="仿真时长"),
        sa.Column("post_version", sa.String(64), nullable=False, server_default="", comment="后处理版本"),
        sa.Column("nc_checksum", sa.String(64), nullable=False, server_default="", comment="NC 程序校验和"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 TOOLPATH_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("toolpath_no", "deleted", name="uq_das_cam_toolpath_no"),
    )

    op.create_table(
        "das_scan_check",
        sa.Column("scan_no", sa.String(32), nullable=False, comment="扫描单号 SM-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("asset_id", sa.String(64), nullable=False, server_default="", comment="数模资产码"),
        sa.Column("asset_revision", sa.String(32), nullable=False, server_default="", comment="数模版本号"),
        sa.Column(
            "scan_device",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="structured_light/laser/blue_light/cmm",
        ),
        sa.Column("deviation_max", sa.Numeric(10, 3), nullable=True, comment="最大偏差 mm"),
        sa.Column("point_count", sa.Integer(), nullable=True, comment="点数"),
        sa.Column("report_path", sa.String(500), nullable=False, server_default="", comment="比对报告路径"),
        sa.Column("inspector", sa.String(64), nullable=False, server_default="", comment="检验人"),
        sa.Column("result", sa.String(16), nullable=False, server_default="", comment="pass/fail（比对完成时必填）"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 SCAN_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scan_no", "deleted", name="uq_das_scan_check_no"),
    )

    # ---------------- MES 执行 ----------------
    op.create_table(
        "mes_clay_batch",
        sa.Column("clay_batch_no", sa.String(32), nullable=False, comment="批次单号 CB-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("core_material", sa.String(16), nullable=False, server_default="", comment="wood/foam"),
        sa.Column("oven_temp_curve", sa.Text(), nullable=True, comment="烘烤温度曲线"),
        sa.Column("recycle_rate", sa.Numeric(8, 2), nullable=True, comment="回收率 %"),
        sa.Column(
            "process_step",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="clay_apply/cnc_rough/hand_scrape/film/paint",
        ),
        sa.Column("labor_hour", sa.Numeric(10, 2), nullable=True, comment="人工工时"),
        sa.Column("cnc_hour", sa.Numeric(10, 2), nullable=True, comment="CNC 工时"),
        sa.Column(
            "revision_snapshot", sa.String(64), nullable=False, server_default="", comment="版本快照（自由文本）"
        ),
        sa.Column("photo_evidence", sa.String(500), nullable=False, server_default="", comment="照片取证路径"),
        sa.Column(
            "capture_device",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="controlled（personal 服务端硬拒）",
        ),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="in_progress", comment="见 CLAY_BATCH_FLOW"
        ),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("clay_batch_no", "deleted", name="uq_mes_clay_batch_no"),
    )

    op.create_table(
        "mes_clay_material",
        sa.Column("material_grade", sa.String(64), nullable=False, comment="材料牌号（手填）"),
        sa.Column("lot_no", sa.String(64), nullable=False, server_default="", comment="批号"),
        sa.Column("stock_kg", sa.Numeric(12, 2), nullable=True, comment="库存 kg"),
        sa.Column("recycle_rate", sa.Numeric(8, 2), nullable=True, comment="回收率 %"),
        sa.Column(
            "supplier",
            sa.String(64),
            nullable=False,
            server_default="",
            comment="供应商编号（crm_customer.customer_no）",
        ),
        sa.Column("in_date", sa.Date(), nullable=True, comment="入库日期"),
        sa.Column("status", sa.String(16), nullable=False, server_default="in_stock", comment="见 CLAY_MATERIAL_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("material_grade", "deleted", name="uq_mes_clay_material_grade"),
    )

    op.create_table(
        "mes_work_order",
        sa.Column("work_order_no", sa.String(32), nullable=False, comment="工单号 WO-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号（ast_item.code）"),
        sa.Column("revision", sa.String(32), nullable=False, server_default="", comment="版本号（锁定不漂移）"),
        sa.Column("process_step_no", sa.String(32), nullable=False, server_default="", comment="工序号（如 0410）"),
        sa.Column("station_id", sa.String(60), nullable=False, server_default="", comment="工位（软引用）"),
        sa.Column(
            "operator_id", sa.String(64), nullable=False, server_default="", comment="操作工账号（sys_user.username）"
        ),
        sa.Column("machine_id", sa.String(60), nullable=False, server_default="", comment="机台（软引用）"),
        sa.Column("program_no", sa.String(64), nullable=False, server_default="", comment="程序号"),
        sa.Column("nc_checksum", sa.String(64), nullable=False, server_default="", comment="NC 校验和"),
        sa.Column("tool_no", sa.String(64), nullable=False, server_default="", comment="刀具编号"),
        sa.Column("asset_id", sa.String(64), nullable=False, server_default="", comment="数模资产码"),
        sa.Column("asset_revision", sa.String(32), nullable=False, server_default="", comment="数模版本号"),
        sa.Column(
            "start_time", sa.String(32), nullable=False, server_default="", comment="开工时间（文本 2026-11-19 14:00）"
        ),
        sa.Column("end_time", sa.String(32), nullable=False, server_default="", comment="完工时间（文本）"),
        sa.Column("quantity_good", sa.Integer(), nullable=False, server_default="0", comment="合格数"),
        sa.Column("quantity_scrap", sa.Integer(), nullable=False, server_default="0", comment="报废数"),
        sa.Column("anomaly_flag", sa.String(8), nullable=False, server_default="no", comment="yes/no（异常标记）"),
        sa.Column("hold_reason", sa.String(500), nullable=False, server_default="", comment="暂停 / 冻结原因"),
        sa.Column(
            "first_piece_result",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="pending/pass/fail（空 = 未判定）",
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 WORK_ORDER_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("work_order_no", "deleted", name="uq_mes_work_order_no"),
    )

    op.create_table(
        "mes_change_request",
        sa.Column("change_no", sa.String(32), nullable=False, comment="变更单号 ECR-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column(
            "change_source", sa.String(16), nullable=False, server_default="", comment="internal/customer/supplier"
        ),
        sa.Column("change_content", sa.Text(), nullable=True, comment="变更内容"),
        sa.Column(
            "scope", sa.String(32), nullable=False, server_default="", comment="bom/process/fixture/inspection_std"
        ),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="", comment="simple/medium/complex"),
        sa.Column("ctq_impact", sa.String(8), nullable=False, server_default="", comment="yes/no（影响关键特性）"),
        sa.Column("fmea_ref", sa.String(128), nullable=False, server_default="", comment="FMEA 引用"),
        sa.Column(
            "approval_path",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="pm/quality_tech/ccb_customer（仅供参考）",
        ),
        sa.Column("affected_orders", sa.Text(), nullable=True, comment="受影响工单（仅供参考）"),
        sa.Column("post_review_days", sa.Integer(), nullable=False, server_default="30", comment="批准后复核天数"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 CHANGE_REQUEST_FLOW"),
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True, comment="审批实例 id"),
        sa.Column("reject_reason", sa.String(500), nullable=False, server_default="", comment="驳回意见"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("change_no", "deleted", name="uq_mes_change_request_no"),
    )

    op.create_table(
        "mes_am_job",
        sa.Column("am_job_no", sa.String(32), nullable=False, comment="任务单号 AM-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("am_process_type", sa.String(32), nullable=False, server_default="", comment="sla/sls/fdm"),
        sa.Column("slice_file_no", sa.String(64), nullable=False, server_default="", comment="切片文件号"),
        sa.Column("slice_ver", sa.String(32), nullable=False, server_default="", comment="切片版本"),
        sa.Column("asset_id", sa.String(64), nullable=False, server_default="", comment="数模资产码"),
        sa.Column("asset_revision", sa.String(32), nullable=False, server_default="", comment="数模版本号"),
        sa.Column("material_grade", sa.String(64), nullable=False, server_default="", comment="材料牌号"),
        sa.Column("material_lot", sa.String(64), nullable=False, server_default="", comment="材料批号"),
        sa.Column("shrink_comp", sa.Numeric(10, 4), nullable=True, comment="收缩补偿"),
        sa.Column("build_orientation", sa.Text(), nullable=True, comment="摆放方向"),
        sa.Column(
            "am_post_process",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="support_removal/curing/polishing/cleaning/pre_assembly",
        ),
        sa.Column(
            "am_result",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="pass/out_of_tolerance/print_failed",
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued", comment="见 AM_JOB_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("am_job_no", "deleted", name="uq_mes_am_job_no"),
    )

    op.create_table(
        "mes_coat_job",
        sa.Column("coat_job_no", sa.String(32), nullable=False, comment="作业单号 CJ-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("paint_color_no", sa.String(64), nullable=False, server_default="", comment="色号"),
        sa.Column("film_thickness", sa.Numeric(10, 2), nullable=True, comment="膜厚 μm"),
        sa.Column("bake_curve_id", sa.String(64), nullable=False, server_default="", comment="烘烤曲线编号"),
        sa.Column("cure_release", sa.String(64), nullable=False, server_default="", comment="固化放行"),
        sa.Column("spray_permit", sa.String(16), nullable=False, server_default="", comment="pass/fail"),
        sa.Column("operator", sa.String(64), nullable=False, server_default="", comment="操作人账号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 COAT_JOB_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("coat_job_no", "deleted", name="uq_mes_coat_job_no"),
    )

    op.create_table(
        "mes_kitting",
        sa.Column("kitting_no", sa.String(32), nullable=False, comment="齐套单号 KT-…"),
        sa.Column(
            "plan_no", sa.String(32), nullable=False, server_default="", comment="排程方案号（prd_plan.plan_no）"
        ),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="shortage", comment="见 KITTING_FLOW"),
        sa.Column("shortage_list", sa.Text(), nullable=True, comment="缺件清单"),
        sa.Column("checker", sa.String(64), nullable=False, server_default="", comment="检查人账号"),
        sa.Column("check_date", sa.Date(), nullable=True, comment="检查日期"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kitting_no", "deleted", name="uq_mes_kitting_no"),
    )

    op.create_table(
        "mes_outsourcing",
        sa.Column("order_no", sa.String(32), nullable=False, comment="外协单号 OS-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column(
            "supplier",
            sa.String(64),
            nullable=False,
            server_default="",
            comment="供应商编号（crm_customer.customer_no）",
        ),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号（ast_item.code）"),
        sa.Column("revision", sa.String(32), nullable=False, server_default="", comment="版本号"),
        sa.Column("content", sa.Text(), nullable=True, comment="外协内容"),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="数量"),
        sa.Column("price", sa.Numeric(14, 2), nullable=True, comment="金额（元）"),
        sa.Column("promised_date", sa.Date(), nullable=True, comment="承诺交期"),
        sa.Column(
            "iqc_result", sa.String(16), nullable=False, server_default="", comment="pass/concession/return/pending"
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="ordered", comment="见 OUTSOURCING_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_no", "deleted", name="uq_mes_outsourcing_no"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(list(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    # 无外键，顺序不受约束；按建表逆序删
    op.drop_table("mes_outsourcing")
    op.drop_table("mes_kitting")
    op.drop_table("mes_coat_job")
    op.drop_table("mes_am_job")
    op.drop_table("mes_change_request")
    op.drop_table("mes_work_order")
    op.drop_table("mes_clay_material")
    op.drop_table("mes_clay_batch")
    op.drop_table("das_scan_check")
    op.drop_table("das_cam_toolpath")
    op.drop_table("das_asset_file")
