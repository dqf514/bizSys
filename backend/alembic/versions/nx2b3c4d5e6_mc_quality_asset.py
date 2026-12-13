"""模型中心质量体系与资产运维（0.37.0）：12 张新表

模型中心（塑车云脑功能规格在 bizSys 内原生重建）第四批落库动作，**只建表、不扩列**：

**质量体系（`qms_*`，6 张）**

1. `qms_inspection` —— 检验单（**IQC 合并进来**：`inspection_type='iqc'` 走 `IQC` 分类取号）；
2. `qms_controlled_doc` —— 受控文件（`doc_no` 手填；业务版本号是 **`doc_version`**，不是乐观锁 `version`；接审批引擎）；
3. `qms_nonconformity` —— 不合格品 NCR；4. `qms_capa` —— 纠正预防措施（8D 落八个文本列）；
5. `qms_internal_audit` —— 内部审核；6. `qms_kpi` —— 质量 KPI（唯一键 `(kpi_code, period, deleted)`）。

**资产运维（`ast_*`，6 张）**

7. `ast_maint_order` 保养 / 维修工单 · 8. `ast_calibration` 计量校准 · 9. `ast_fixture` 工装夹具 ·
10. `ast_software_license` 软件许可（版本号是 **`sw_version`**）· 11. `ast_plate_log` 铸铁平台 ·
12. `ast_turntable_job` 转台作业。

**手写而非 autogenerate**：`alembic check` 存量漂移早已是红的，autogenerate 会把不属于本次的
diff 一起吐出来；本迁移只关闭本批次自己的 diff，存量漂移保持原样。

**校准 / 软件许可的 `status` 是台账生命周期（`active` / `void`），不是有效期** —— 有效期一律读时算
（出参 `statusHint`），库里不落。之所以仍保留 `status` 列，是因为统一台账路由的 counts 与
`out_base` 依赖 `model.status`；它只回答「这条台账还在不在用」。

**不建外键**：12 张表对项目 / 零件 / 报告 / 工单 / 设备 / 平台的引用全部是**字符串软引用**，
存在性由写入时校验（`modelcenter/refs.py::check_ref`）。加外键会把「一键清空」与回收站彻底删除
的顺序绑死 —— 与 0.32.0 资源引用、0.36.0 数模 / MES 的裁定同口径。

**MySQL 的 TEXT 列不能带 DEFAULT** → `description` / `d1_team` … `d8_closeout` 等一律 `nullable=True`。

**唯一键一律含 `deleted`**：软删时写行自身 id（`recycle.DELETED_AS_ID_TABLES`），单号可复用。

Revision ID: nx2b3c4d5e6
Revises: nw2b3c4d5e6
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "nx2b3c4d5e6"
down_revision = "nw2b3c4d5e6"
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
    "qms_inspection": (
        "inspection_no",
        "inspection_type",
        "project_no",
        "part_no",
        "source_type",
        "source_no",
        "report_id",
        "status",
    ),
    "qms_controlled_doc": ("doc_no", "status", "flow_instance_id"),
    "qms_nonconformity": ("ncr_no", "source_type", "source_no", "project_no", "part_no", "status"),
    "qms_capa": ("capa_no", "ncr_no", "project_no", "status"),
    "qms_internal_audit": ("audit_no", "status"),
    "qms_kpi": ("kpi_code", "period", "status"),
    "ast_maint_order": ("order_no", "equipment_no", "plan_date", "status"),
    "ast_calibration": ("calib_no", "asset_no", "valid_until", "status"),
    "ast_fixture": ("fixture_no", "part_no", "status"),
    "ast_software_license": ("license_no", "expire_date", "equipment_no", "status"),
    "ast_plate_log": ("plate_no", "workshop", "status"),
    "ast_turntable_job": ("job_no", "project_no", "work_order_no", "status"),
}


def upgrade() -> None:
    # ---------------- 质量体系 ----------------
    op.create_table(
        "qms_inspection",
        sa.Column("inspection_no", sa.String(32), nullable=False, comment="检验单号 QC-… / IQC-…"),
        sa.Column(
            "inspection_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="iqc/first_article/process/final/cmm",
        ),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号（ast_item.code）"),
        sa.Column("revision", sa.String(32), nullable=False, server_default="", comment="版本号"),
        sa.Column(
            "source_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="work_order/outsourcing/purchase/audit",
        ),
        sa.Column("source_no", sa.String(64), nullable=False, server_default="", comment="来源单号"),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="送检数量"),
        sa.Column("sample_qty", sa.Integer(), nullable=True, comment="抽样数量"),
        sa.Column("result", sa.String(16), nullable=False, server_default="", comment="pass/fail（判定时必填）"),
        sa.Column(
            "nc_handling",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="不合格处置：return/concession/scrap/rework/repair/downgrade",
        ),
        sa.Column("inspector", sa.String(64), nullable=False, server_default="", comment="检验人账号"),
        sa.Column("inspect_date", sa.Date(), nullable=True, comment="检验日期"),
        sa.Column("report_id", sa.BigInteger(), nullable=True, comment="关联报告 rpt_report.id"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 INSPECTION_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("inspection_no", "deleted", name="uq_qms_inspection_no"),
    )

    op.create_table(
        "qms_controlled_doc",
        sa.Column("doc_no", sa.String(64), nullable=False, comment="文件编号（手填）"),
        sa.Column("doc_name", sa.String(128), nullable=False, server_default="", comment="文件名称"),
        sa.Column(
            "doc_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="manual/procedure/instruction/form/record/policy",
        ),
        sa.Column(
            "doc_version",
            sa.String(32),
            nullable=False,
            server_default="",
            comment="业务版本号（不是乐观锁 version）",
        ),
        sa.Column("secrecy_level", sa.String(16), nullable=False, server_default="", comment="字典 mc_secrecy_level"),
        sa.Column("owner", sa.String(64), nullable=False, server_default="", comment="归口人账号"),
        sa.Column("approve_date", sa.Date(), nullable=True, comment="批准日期"),
        sa.Column("effective_date", sa.Date(), nullable=True, comment="生效日期"),
        sa.Column("expire_date", sa.Date(), nullable=True, comment="到期日期"),
        sa.Column("review_cycle_days", sa.Integer(), nullable=False, server_default="365", comment="评审周期（天）"),
        sa.Column("file_path", sa.String(500), nullable=False, server_default="", comment="文件路径"),
        sa.Column("distribution", sa.Text(), nullable=True, comment="发放范围"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="draft", comment="见 CONTROLLED_DOC_FLOW"
        ),
        sa.Column("flow_instance_id", sa.BigInteger(), nullable=True, comment="审批实例 id"),
        sa.Column("reject_reason", sa.String(500), nullable=False, server_default="", comment="驳回意见"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("doc_no", "deleted", name="uq_qms_controlled_doc_no"),
    )

    op.create_table(
        "qms_nonconformity",
        sa.Column("ncr_no", sa.String(32), nullable=False, comment="不合格单号 NCR-…"),
        sa.Column(
            "source_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="inspection/audit/customer/internal",
        ),
        sa.Column("source_no", sa.String(64), nullable=False, server_default="", comment="来源单号（检验单号等）"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="", comment="minor/major/critical"),
        sa.Column("description", sa.Text(), nullable=True, comment="问题描述"),
        sa.Column("containment", sa.Text(), nullable=True, comment="围堵措施"),
        sa.Column("root_cause", sa.Text(), nullable=True, comment="根因分析"),
        sa.Column("disposition", sa.String(16), nullable=False, server_default="", comment="处置方式 mc_disposition"),
        sa.Column(
            "repair_order_no",
            sa.String(64),
            nullable=False,
            server_default="",
            comment="返修工单号（mes_work_order.work_order_no）",
        ),
        sa.Column("qty", sa.Numeric(12, 2), nullable=True, comment="不合格数量"),
        sa.Column("responsible", sa.String(64), nullable=False, server_default="", comment="责任人账号"),
        sa.Column("due_date", sa.Date(), nullable=True, comment="整改期限"),
        sa.Column("verify_result", sa.String(16), nullable=False, server_default="", comment="pass/fail（验证结论）"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open", comment="见 NONCONFORMITY_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ncr_no", "deleted", name="uq_qms_nonconformity_no"),
    )

    op.create_table(
        "qms_capa",
        sa.Column("capa_no", sa.String(32), nullable=False, comment="CAPA 单号 CAPA-…"),
        sa.Column("ncr_no", sa.String(64), nullable=False, server_default="", comment="关联 NCR 单号"),
        sa.Column("source_type", sa.String(16), nullable=False, server_default="", comment="ncr/audit/customer/internal"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("d1_team", sa.Text(), nullable=True, comment="D1 成立团队"),
        sa.Column("d2_problem", sa.Text(), nullable=True, comment="D2 问题描述"),
        sa.Column("d3_containment", sa.Text(), nullable=True, comment="D3 临时围堵"),
        sa.Column("d4_root_cause", sa.Text(), nullable=True, comment="D4 根因分析"),
        sa.Column("d5_corrective", sa.Text(), nullable=True, comment="D5 纠正措施"),
        sa.Column("d6_implement", sa.Text(), nullable=True, comment="D6 实施与验证"),
        sa.Column("d7_prevent", sa.Text(), nullable=True, comment="D7 预防再发"),
        sa.Column("d8_closeout", sa.Text(), nullable=True, comment="D8 结案与表彰"),
        sa.Column("owner", sa.String(64), nullable=False, server_default="", comment="责任人账号"),
        sa.Column("due_date", sa.Date(), nullable=True, comment="完成期限"),
        sa.Column("verify_result", sa.String(16), nullable=False, server_default="", comment="pass/fail（验证结论）"),
        sa.Column("verify_date", sa.Date(), nullable=True, comment="验证日期"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open", comment="见 CAPA_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("capa_no", "deleted", name="uq_qms_capa_no"),
    )

    op.create_table(
        "qms_internal_audit",
        sa.Column("audit_no", sa.String(32), nullable=False, comment="内审单号 IA-…"),
        sa.Column(
            "audit_type", sa.String(16), nullable=False, server_default="", comment="system/process/product/supplier"
        ),
        sa.Column("scope", sa.Text(), nullable=True, comment="审核范围"),
        sa.Column("audit_date", sa.Date(), nullable=True, comment="审核日期"),
        sa.Column("auditor", sa.String(64), nullable=False, server_default="", comment="审核员账号"),
        sa.Column("auditee", sa.String(128), nullable=False, server_default="", comment="受审核方"),
        sa.Column("findings_count", sa.Integer(), nullable=False, server_default="0", comment="发现项数"),
        sa.Column("nc_count", sa.Integer(), nullable=False, server_default="0", comment="不合格项数"),
        sa.Column("report_path", sa.String(500), nullable=False, server_default="", comment="审核报告路径"),
        sa.Column(
            "status", sa.String(16), nullable=False, server_default="planned", comment="见 INTERNAL_AUDIT_FLOW"
        ),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("audit_no", "deleted", name="uq_qms_internal_audit_no"),
    )

    op.create_table(
        "qms_kpi",
        sa.Column("kpi_code", sa.String(64), nullable=False, comment="KPI 编码（手填）"),
        sa.Column("kpi_name", sa.String(128), nullable=False, server_default="", comment="KPI 名称"),
        sa.Column("period", sa.String(8), nullable=False, server_default="", comment="统计期间 YYYY-MM"),
        sa.Column("target", sa.Numeric(14, 2), nullable=True, comment="目标值"),
        sa.Column("actual", sa.Numeric(14, 2), nullable=True, comment="实际值"),
        sa.Column("unit", sa.String(16), nullable=False, server_default="", comment="单位（%/次/天…）"),
        sa.Column("owner", sa.String(64), nullable=False, server_default="", comment="责任人账号"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", comment="见 KPI_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kpi_code", "period", "deleted", name="uq_qms_kpi_code_period"),
    )

    # ---------------- 资产运维 ----------------
    op.create_table(
        "ast_maint_order",
        sa.Column("order_no", sa.String(32), nullable=False, comment="保养单号 MT-…"),
        sa.Column("equipment_no", sa.String(32), nullable=False, server_default="", comment="设备编号 ast_equipment"),
        sa.Column(
            "order_type", sa.String(16), nullable=False, server_default="", comment="maintain 保养/repair 维修/overhaul 大修"
        ),
        sa.Column("plan_date", sa.Date(), nullable=True, comment="计划日期"),
        sa.Column("start_date", sa.Date(), nullable=True, comment="开始日期"),
        sa.Column("end_date", sa.Date(), nullable=True, comment="完成日期"),
        sa.Column("maintainer", sa.String(64), nullable=False, server_default="", comment="保养人账号"),
        sa.Column("content", sa.Text(), nullable=True, comment="保养/维修内容"),
        sa.Column("result", sa.Text(), nullable=True, comment="完成情况"),
        sa.Column("cost", sa.Numeric(12, 2), nullable=True, comment="费用"),
        sa.Column("delay_reason", sa.String(500), nullable=False, server_default="", comment="延迟原因（delay 边必填）"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 MAINT_ORDER_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_no", "deleted", name="uq_ast_maint_order_no"),
    )

    op.create_table(
        "ast_calibration",
        sa.Column("calib_no", sa.String(64), nullable=False, comment="校准证书号（手填）"),
        sa.Column("asset_no", sa.String(64), nullable=False, server_default="", comment="受校器具编号"),
        sa.Column("asset_name", sa.String(128), nullable=False, server_default="", comment="受校器具名称"),
        sa.Column("calib_type", sa.String(16), nullable=False, server_default="", comment="internal 内部/external 外部"),
        sa.Column("agency", sa.String(128), nullable=False, server_default="", comment="校准机构"),
        sa.Column("calib_date", sa.Date(), nullable=True, comment="校准日期"),
        sa.Column(
            "valid_until", sa.Date(), nullable=True, comment="有效期至（statusHint 依据，读时算不落库）"
        ),
        sa.Column("cycle_days", sa.Integer(), nullable=False, server_default="365", comment="校准周期（天）"),
        sa.Column("result", sa.String(16), nullable=False, server_default="", comment="pass/adjust/fail"),
        sa.Column("file_path", sa.String(500), nullable=False, server_default="", comment="证书文件路径"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="active",
            comment="台账生命周期 active/void（不是有效期）",
        ),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("calib_no", "deleted", name="uq_ast_calibration_no"),
    )

    op.create_table(
        "ast_fixture",
        sa.Column("fixture_no", sa.String(64), nullable=False, comment="工装编号（手填）"),
        sa.Column("fixture_name", sa.String(128), nullable=False, server_default="", comment="工装名称"),
        sa.Column("fixture_type", sa.String(16), nullable=False, server_default="", comment="字典 mc_tool_type"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="适用零件号"),
        sa.Column("workshop", sa.String(64), nullable=False, server_default="", comment="所属车间"),
        sa.Column("location", sa.String(128), nullable=False, server_default="", comment="存放位置"),
        sa.Column("life_uses", sa.Integer(), nullable=False, server_default="0", comment="额定使用次数（0=不限）"),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0", comment="已用次数"),
        sa.Column("last_verify_date", sa.Date(), nullable=True, comment="上次验证日期"),
        sa.Column("next_verify_date", sa.Date(), nullable=True, comment="下次验证日期"),
        sa.Column("status", sa.String(16), nullable=False, server_default="in_use", comment="见 FIXTURE_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fixture_no", "deleted", name="uq_ast_fixture_no"),
    )

    op.create_table(
        "ast_software_license",
        sa.Column("license_no", sa.String(64), nullable=False, comment="许可编号（手填）"),
        sa.Column("software_name", sa.String(128), nullable=False, server_default="", comment="软件名称"),
        sa.Column(
            "sw_version", sa.String(64), nullable=False, server_default="", comment="软件版本号（不是乐观锁 version）"
        ),
        sa.Column("vendor", sa.String(128), nullable=False, server_default="", comment="供应商"),
        sa.Column(
            "license_type",
            sa.String(16),
            nullable=False,
            server_default="",
            comment="perpetual 永久/subscription 订阅/trial 试用",
        ),
        sa.Column("seats", sa.Integer(), nullable=False, server_default="1", comment="授权席位数"),
        sa.Column("purchase_date", sa.Date(), nullable=True, comment="采购日期"),
        sa.Column("expire_date", sa.Date(), nullable=True, comment="到期日期（statusHint 依据，读时算不落库）"),
        sa.Column("cost", sa.Numeric(12, 2), nullable=True, comment="费用"),
        sa.Column("owner", sa.String(64), nullable=False, server_default="", comment="责任人账号"),
        sa.Column("equipment_no", sa.String(32), nullable=False, server_default="", comment="绑定设备编号"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="active",
            comment="台账生命周期 active/void（不是到期状态）",
        ),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("license_no", "deleted", name="uq_ast_software_license_no"),
    )

    op.create_table(
        "ast_plate_log",
        sa.Column("plate_no", sa.String(64), nullable=False, comment="平台编号（手填）"),
        sa.Column("plate_name", sa.String(128), nullable=False, server_default="", comment="平台名称"),
        sa.Column("spec", sa.String(255), nullable=False, server_default="", comment="规格尺寸"),
        sa.Column("workshop", sa.String(64), nullable=False, server_default="", comment="所属车间"),
        sa.Column("location", sa.String(128), nullable=False, server_default="", comment="安装位置"),
        sa.Column("precision_grade", sa.String(16), nullable=False, server_default="", comment="精度等级"),
        sa.Column("verify_date", sa.Date(), nullable=True, comment="上次检定日期"),
        sa.Column("next_verify_date", sa.Date(), nullable=True, comment="下次检定日期"),
        sa.Column("status", sa.String(16), nullable=False, server_default="in_use", comment="见 PLATE_LOG_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plate_no", "deleted", name="uq_ast_plate_log_no"),
    )

    op.create_table(
        "ast_turntable_job",
        sa.Column("job_no", sa.String(32), nullable=False, comment="转台作业单号 TT-…"),
        sa.Column("project_no", sa.String(32), nullable=False, server_default="", comment="所属项目编号"),
        sa.Column("part_no", sa.String(64), nullable=False, server_default="", comment="零件号"),
        sa.Column("work_order_no", sa.String(64), nullable=False, server_default="", comment="关联工单号"),
        sa.Column("plate_no", sa.String(64), nullable=False, server_default="", comment="所用平台编号 ast_plate_log"),
        sa.Column("job_date", sa.Date(), nullable=True, comment="作业日期"),
        sa.Column("angle", sa.Numeric(10, 2), nullable=True, comment="转角（度）"),
        sa.Column("operator", sa.String(64), nullable=False, server_default="", comment="操作人账号"),
        sa.Column("duration_hours", sa.Numeric(10, 2), nullable=True, comment="占用工时"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="见 TURNTABLE_JOB_FLOW"),
        sa.Column("remark", sa.String(500), nullable=False, server_default="", comment="备注"),
        *_BASE_COLS,
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_no", "deleted", name="uq_ast_turntable_job_no"),
    )

    for table, cols in _INDEXES.items():
        for col in cols:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    for table, cols in reversed(list(_INDEXES.items())):
        for col in reversed(cols):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    # 无外键，顺序不受约束；按建表逆序删
    op.drop_table("ast_turntable_job")
    op.drop_table("ast_plate_log")
    op.drop_table("ast_software_license")
    op.drop_table("ast_fixture")
    op.drop_table("ast_calibration")
    op.drop_table("ast_maint_order")
    op.drop_table("qms_kpi")
    op.drop_table("qms_internal_audit")
    op.drop_table("qms_capa")
    op.drop_table("qms_nonconformity")
    op.drop_table("qms_controlled_doc")
    op.drop_table("qms_inspection")
