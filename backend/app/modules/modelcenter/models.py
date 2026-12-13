"""模型中心平台层的表模型。

0.34.0 ~ 0.38.0 **刻意不建表**：本模块先建出来是为了让「模型模块清单」在迁移链与漂移检查里
从第一天就占位（``alembic/env.py`` 与 ``scripts/check_migration_drift.py::MODEL_MODULES``
两处已登记），避免到 0.39.0 才想起补登记而漏掉漂移门禁。

0.39.0 起在此声明 ``mc_scan_log``（**只追加**，继承 ``AppendOnlyModel``）：每日调度扫描
（``modelcenter/scan.py``）发现「校准到期 / 许可到期 / 借出逾期 / 保养延迟 / CAPA 逾期 /
文件到期」时写一行。口径：

- **没有 ``deleted`` / ``version`` / ``update_*`` 列** —— 扫描发现过什么本身就是证据，
  不允许改也不允许删（与 ``sys_audit_log`` / ``kb_link_log`` 同口径）；接口层同样**不提供**
  PUT / PATCH / DELETE。
- **幂等靠唯一键 ``(kind, ref_no, due_date)``**：同一张单据同一个到期日无论扫描多少次
  只留一行。``due_date`` 变了（续期 / 改期）就是一条**新**发现，不是同一行。
- 因此**没有「已处理」列** —— 「现在还有没有风险」一律由 ``modelcenter/qc.py`` 从源表
  **现算**，扫描日志只回答「什么时候发现过」。别给它加状态列，那会诱发改写历史。

单据模型不在这里 —— 它们属于各自业务域（project / digitalasset / mes / quality / ehs /
asset / integration），本域只做跨域基建。
"""

from datetime import date

from sqlalchemy import BigInteger, Date, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AppendOnlyModel


class ScanLog(AppendOnlyModel):
    """调度扫描发现记录（`mc_scan_log`，只追加）。"""

    __tablename__ = "mc_scan_log"
    __table_args__ = (UniqueConstraint("kind", "ref_no", "due_date", name="uq_mc_scan_log_key"),)

    kind: Mapped[str] = mapped_column(
        String(32),
        index=True,
        comment="calibration_due / license_due / loan_overdue / maint_delayed / capa_overdue / doc_due",
    )
    ref_table: Mapped[str] = mapped_column(String(64), default="", comment="来源表名")
    ref_no: Mapped[str] = mapped_column(String(64), index=True, comment="来源单号 / 业务编码")
    ref_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="来源行 id")
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True, comment="到期 / 计划日期（幂等键之一）")
    severity: Mapped[str] = mapped_column(String(16), default="warn", comment="warn 临期 / critical 已逾期")
    title: Mapped[str] = mapped_column(String(255), default="", comment="发现标题")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True, comment="发现详情")
    scan_date: Mapped[date] = mapped_column(Date, index=True, comment="扫描日")


__all__ = ["ScanLog"]
