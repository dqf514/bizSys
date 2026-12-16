"""每日调度扫描（模型中心 0.39.0）—— 六类到期 / 逾期巡检，**只读源表 + 只追加写日志**。

为什么要有这一层：规格里「校准到期 / 许可到期 / 借出逾期 / 保养延迟 / CAPA 逾期 / 文件到期」
六件事原本靠人记得。现在每天 08:00 由 `modelcenter/scheduler.py` 跑一遍（管理员也可以
`POST /modelcenter/qc/scan` 手动触发），发现的问题写一行 `mc_scan_log` 并通知对应岗位。

三条口径（**别改**）：

1. **幂等靠唯一键 `(kind, ref_no, due_date)`** —— 同一张单据同一个到期日扫多少次只留一行
   （`tests/test_mc_scan_idempotent.py` 守这条）。`due_date` 变了就是一条新发现。
   实现上「先查后插 + 唯一键冲突回滚到 SAVEPOINT」，并发下也不会写两行。
2. **扫描日志只回答「什么时候发现过」，不回答「现在还有没有风险」** ——
   `mc_scan_log` 是只追加的，没有「已处理」列（那会诱发改写历史）。当前风险一律由
   `modelcenter/qc.py` 从源表**现算**。
3. **落库副作用只有两处**，且都写明了来源：
   - `ast_prototype_loan.overdue`（0.34.0 扩列时就声明「每日扫描落库」）；
   - `ast_maint_order.status → delayed`（`maint_models.py` docstring 同样声明「每日扫描落库」）。
     状态变化**发 `DocumentStatusChanged`**，让既有的 `_on_maint_order_delayed` 订阅去通知 ——
     所以本模块**不再**为 `maint_delayed` 单独发通知（否则同一个发现会通知两遍）。

`calibration_due` / `license_due` / `doc_due` 是**临期预警**（`WARN_DAYS` 天内到期），
`loan_overdue` / `maint_delayed` / `capa_overdue` 是**已逾期**。校准 / 许可 / 受控文件的
有效期状态一律**读时算**（`statusHint`），库里不落这个态 —— 扫描只负责提醒，不改它们的状态。

收件人按岗位（`mc_*` 角色）反查，与 `modelcenter/wiring.py` 同一口径；角色码的真源是
`app/seeds/init_data.py::MC_ROLE_GRANTS`（种子只建角色、**不建用户**，所以管理员绑人之前
通知解析为空 —— 这是刻意的）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, publish
from app.modules.asset.maint_models import MaintOrder, SoftwareLicense
from app.modules.asset.metrology_models import (
    CheckRecord,
    CrmBatch,
    MetrologyInstrument,
    Resource,
)
from app.modules.asset.models import PrototypeLoan
from app.modules.ehs.models import EnergyRecord, EnvRecord, OvenRecord
from app.modules.modelcenter.models import ScanLog
from app.modules.modelcenter.recipients import notify_by_role
from app.modules.project.models import ProjectShipment
from app.modules.quality.models import Capa, ControlledDoc

logger = logging.getLogger("bizsys.modelcenter.scan")

#: 临期预警窗口（天）：到期日在「今天 ~ 今天 + WARN_DAYS」之间算 `warn`
WARN_DAYS = 30

#: 扫描类型（`mc_scan_log.kind`）与中文名
KIND_LABELS: dict[str, str] = {
    "calibration_due": "校准到期",
    "license_due": "许可到期",
    "loan_overdue": "借出逾期",
    "maint_delayed": "保养延迟",
    "capa_overdue": "CAPA 逾期",
    "doc_due": "文件到期",
    "crm_expiry": "标准物质临期",
    "check_overdue": "期间核查逾期",
    # 0.58.1（FB202612160008）：唯一的**数值型**扫描——前 8 类都是日期型到期/逾期，
    # 写入校验上线前的存量脏数据（湿度 150%、电量 -500、发运 -50kg）没人兜底检出。
    "value_range": "数值越界",
    # 0.58.1（FB202612160004）：跌破安全库存此前只有列表页读时筛选，没有任何通知链路。
    "low_stock": "低库存预警",
}

#: 全部扫描类型（顺序即执行顺序）
SCAN_KINDS: tuple[str, ...] = tuple(KIND_LABELS)

#: 收件岗位（`mc_*` 角色码，见 `init_data.py::MC_ROLE_GRANTS`）
KIND_ROLES: dict[str, str] = {
    "calibration_due": "mc_equipment",
    "license_due": "mc_equipment",
    "maint_delayed": "mc_equipment",
    "capa_overdue": "mc_qc",
    "doc_due": "mc_qc",
    "loan_overdue": "mc_warehouse",
    "crm_expiry": "metrology_admin",
    "check_overdue": "metrology_admin",
    "value_range": "mc_equipment",
    "low_stock": "mc_warehouse",
}

#: 通知里的跳转链接（与菜单 path 一致）
KIND_LINKS: dict[str, str] = {
    "calibration_due": "/asset/metrology/instruments",
    "license_due": "/asset-maint/software-licenses",
    "maint_delayed": "/asset-maint/maint-orders",
    "capa_overdue": "/modelcenter/capas",
    "doc_due": "/modelcenter/controlled-docs",
    "loan_overdue": "/asset/prototype-loans",
    "crm_expiry": "/asset/metrology/crm",
    "check_overdue": "/asset/metrology/checks",
    "value_range": "/modelcenter/analytics/qc",
    "low_stock": "/asset/items",
}

#: 保养工单「计划日期已过」自动标记延迟时补的兜底原因（人工 `delay` 边必填，扫描不能留空）
AUTO_DELAY_REASON = "计划日期已过（每日扫描自动标记）"


@dataclass(frozen=True)
class Finding:
    """一条扫描发现（尚未落库）。"""

    kind: str
    ref_table: str
    ref_no: str
    ref_id: int | None
    due_date: date
    severity: str
    title: str
    detail: str

    def out(self) -> dict:
        return {
            "kind": self.kind,
            "kindText": KIND_LABELS.get(self.kind, self.kind),
            "refTable": self.ref_table,
            "refNo": self.ref_no,
            "refId": self.ref_id,
            "dueDate": self.due_date.isoformat(),
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
        }


# ---------------- 风险谓词（采集器与「当前风险」计数共用，避免两套口径漂移） ----------------
#
# 「扫描发现」与「当前风险」在四类上是同一个集合；只有保养工单不同：
# 扫描查的是**还没被标记**的（`pending` / `in_progress` 且计划日已过），
# 当前风险还要算上**已经标记 `delayed`** 的（人工延迟 / 上次扫描已落库）。


def _calibration_live(today: date) -> tuple[Any, ...]:
    """计量器具临期 / 逾期（0.45.0 起以 `ast_metrology_instrument` 为唯一源）。

    只算「合格 / 准用」且有下次到期日的器具；`pending` / `stopped` 不进临期预警
    （停用由计量域自己的页面与自动停用任务负责），已删除 / 已报废资源也不再打扰。
    """
    return (
        MetrologyInstrument.deleted == 0,
        MetrologyInstrument.status.in_(("qualified", "limited")),
        MetrologyInstrument.next_date.is_not(None),
        MetrologyInstrument.next_date <= today + timedelta(days=WARN_DAYS),
        or_(
            MetrologyInstrument.resource_id.is_(None),
            MetrologyInstrument.resource_id.in_(
                select(Resource.id).where(Resource.deleted == 0, Resource.status != "scrapped")
            ),
        ),
    )


def _license_live(today: date) -> tuple[Any, ...]:
    return (
        SoftwareLicense.deleted == 0,
        SoftwareLicense.status == "active",
        SoftwareLicense.expire_date.is_not(None),
        SoftwareLicense.expire_date <= today + timedelta(days=WARN_DAYS),
    )


def _loan_live(today: date) -> tuple[Any, ...]:
    return (
        PrototypeLoan.deleted == 0,
        PrototypeLoan.status == "borrowed",
        PrototypeLoan.due_date.is_not(None),
        PrototypeLoan.due_date < today,
    )


def _maint_todo(today: date) -> tuple[Any, ...]:
    """待落库为 `delayed` 的保养工单（扫描用）。"""
    return (
        MaintOrder.deleted == 0,
        MaintOrder.status.in_(("pending", "in_progress")),
        MaintOrder.plan_date.is_not(None),
        MaintOrder.plan_date < today,
    )


def _maint_live(today: date) -> tuple[Any, ...]:
    """当前延迟的保养工单（已标记 `delayed`，或超期未处理）。"""
    return (
        MaintOrder.deleted == 0,
        or_(
            MaintOrder.status == "delayed",
            and_(
                MaintOrder.status.in_(("pending", "in_progress")),
                MaintOrder.plan_date.is_not(None),
                MaintOrder.plan_date < today,
            ),
        ),
    )


def _capa_live(today: date) -> tuple[Any, ...]:
    return (
        Capa.deleted == 0,
        Capa.status != "closed",
        Capa.due_date.is_not(None),
        Capa.due_date < today,
    )


def _doc_live(today: date) -> tuple[Any, ...]:
    return (
        ControlledDoc.deleted == 0,
        ControlledDoc.status == "approved",
        ControlledDoc.expire_date.is_not(None),
        ControlledDoc.expire_date <= today + timedelta(days=WARN_DAYS),
    )


def _crm_live(today: date) -> tuple[Any, ...]:
    return (
        CrmBatch.deleted == 0,
        CrmBatch.status == "active",
        CrmBatch.expiry_date.is_not(None),
        CrmBatch.expiry_date <= today + timedelta(days=WARN_DAYS),
    )


def _check_live(today: date) -> tuple[Any, ...]:
    return (
        CheckRecord.deleted == 0,
        CheckRecord.status != "closed",
        CheckRecord.next_date.is_not(None),
        CheckRecord.next_date <= today + timedelta(days=WARN_DAYS),
    )


#: 扫描类型 → 「当前风险」谓词（`live_counts` 用）
_LIVE_PREDICATES = {
    "calibration_due": (_calibration_live, MetrologyInstrument),
    "license_due": (_license_live, SoftwareLicense),
    "loan_overdue": (_loan_live, PrototypeLoan),
    "maint_delayed": (_maint_live, MaintOrder),
    "capa_overdue": (_capa_live, Capa),
    "doc_due": (_doc_live, ControlledDoc),
    "crm_expiry": (_crm_live, CrmBatch),
    "check_overdue": (_check_live, CheckRecord),
}


# ---------------- 六类采集器 ----------------


def _collect_calibration(db: Session, today: date) -> list[Finding]:
    """计量器具临期 / 逾期（`ast_metrology_instrument`，有效期读时算，扫描不改状态）。"""
    rows = db.scalars(select(MetrologyInstrument).where(*_calibration_live(today))).all()
    out: list[Finding] = []
    for row in rows:
        overdue = row.next_date < today
        out.append(
            Finding(
                kind="calibration_due",
                ref_table="ast_metrology_instrument",
                ref_no=row.instrument_no,
                ref_id=row.id,
                due_date=row.next_date,
                severity="critical" if overdue else "warn",
                title=f"计量器具 {row.instrument_no} {'已逾期' if overdue else '临期'}",
                detail=(
                    f"器具 {row.instrument_name or '未填'}（{row.resource_code or '未填'}）"
                    f"下次到期 {row.next_date.isoformat()}，机构 {row.agency_name or '未填'}。"
                ),
            )
        )
    return out


def _collect_license(db: Session, today: date) -> list[Finding]:
    """软件许可临期 / 到期（`ast_software_license`，到期读时算，扫描不改状态）。"""
    rows = db.scalars(select(SoftwareLicense).where(*_license_live(today))).all()
    out: list[Finding] = []
    for row in rows:
        expired = row.expire_date < today
        out.append(
            Finding(
                kind="license_due",
                ref_table="ast_software_license",
                ref_no=row.license_no,
                ref_id=row.id,
                due_date=row.expire_date,
                severity="critical" if expired else "warn",
                title=f"软件许可 {row.license_no} {'已到期' if expired else '临期'}",
                detail=(
                    f"{row.software_name or '未填'} {row.sw_version or ''} "
                    f"（{row.seats} 席位）到期日 {row.expire_date.isoformat()}，责任人 {row.owner or '未填'}。"
                ),
            )
        )
    return out


def _collect_loan(db: Session, today: date) -> list[Finding]:
    """样件借出逾期（`ast_prototype_loan`）—— **落库副作用：重算 `overdue` 标记**。

    `overdue` 是 0.34.0 扩列时就声明「每日扫描落库」的列，所以这里对**全部未软删行**
    重算一次（借出中且应还日已过 = 1，其余 = 0）：改期 / 归还后标记会自动清掉，
    不会因为「曾经逾期」而永远挂着。
    """
    all_rows = db.scalars(select(PrototypeLoan).where(PrototypeLoan.deleted == 0)).all()
    changed = False
    for row in all_rows:
        overdue = row.status == "borrowed" and bool(row.due_date) and row.due_date < today
        flag = 1 if overdue else 0
        if int(row.overdue or 0) != flag:
            row.overdue = flag
            changed = True
    if changed:
        db.flush()

    rows = db.scalars(select(PrototypeLoan).where(*_loan_live(today))).all()
    return [
        Finding(
            kind="loan_overdue",
            ref_table="ast_prototype_loan",
            ref_no=row.loan_no,
            ref_id=row.id,
            due_date=row.due_date,
            severity="critical",
            title=f"样件借出 {row.loan_no} 已逾期",
            detail=(
                f"样件 {row.prototype_code or row.prototype_name or '未填'} 应还日期 "
                f"{row.due_date.isoformat()}，借用人 {row.borrower_name or '未填'}。"
            ),
        )
        for row in rows
    ]


def _collect_maint(db: Session, today: date) -> list[Finding]:
    """保养工单延迟（`ast_maint_order`）—— **落库副作用：状态置 `delayed` 并发事件**。

    状态变化发 `DocumentStatusChanged`，由 `modelcenter/wiring.py::_on_maint_order_delayed`
    通知设备岗（所以本模块不再为这一类单独发通知）。人工 `delay` 边要求必填 `delay_reason`，
    扫描置位时补一句兜底原因，避免留下「延迟但没原因」的行。
    """
    rows = db.scalars(select(MaintOrder).where(*_maint_todo(today))).all()
    out: list[Finding] = []
    for row in rows:
        prev = row.status
        row.status = "delayed"
        if not (row.delay_reason or "").strip():
            row.delay_reason = AUTO_DELAY_REASON
        row.version = int(row.version or 0) + 1
        db.flush()
        publish(
            DocumentStatusChanged(
                biz_type="ast_maint_order",
                biz_id=row.id,
                doc_label=row.order_no,
                from_status=prev,
                to_status="delayed",
                operator_id=0,
                db=db,
            )
        )
        out.append(
            Finding(
                kind="maint_delayed",
                ref_table="ast_maint_order",
                ref_no=row.order_no,
                ref_id=row.id,
                due_date=row.plan_date,
                severity="critical",
                title=f"保养工单 {row.order_no} 已延迟",
                detail=(
                    f"设备 {row.equipment_no or '未填'} 计划日期 {row.plan_date.isoformat()} 已过，"
                    f"保养人 {row.maintainer or '未填'}。"
                ),
            )
        )
    return out


def _collect_capa(db: Session, today: date) -> list[Finding]:
    """CAPA 逾期（`qms_capa`，未结案且过完成期限）—— 只提醒，不改状态。"""
    rows = db.scalars(select(Capa).where(*_capa_live(today))).all()
    return [
        Finding(
            kind="capa_overdue",
            ref_table="qms_capa",
            ref_no=row.capa_no,
            ref_id=row.id,
            due_date=row.due_date,
            severity="critical",
            title=f"CAPA {row.capa_no} 已逾期",
            detail=(
                f"完成期限 {row.due_date.isoformat()}，责任人 {row.owner or '未填'}，"
                f"当前状态 {row.status}，关联 NCR {row.ncr_no or '无'}。"
            ),
        )
        for row in rows
    ]


def _collect_doc(db: Session, today: date) -> list[Finding]:
    """受控文件临期 / 到期（`qms_controlled_doc`，只扫已批准的现行版本）—— 只提醒。"""
    rows = db.scalars(select(ControlledDoc).where(*_doc_live(today))).all()
    out: list[Finding] = []
    for row in rows:
        expired = row.expire_date < today
        out.append(
            Finding(
                kind="doc_due",
                ref_table="qms_controlled_doc",
                ref_no=row.doc_no,
                ref_id=row.id,
                due_date=row.expire_date,
                severity="critical" if expired else "warn",
                title=f"受控文件 {row.doc_no} {'已到期' if expired else '临期'}",
                detail=(
                    f"《{row.doc_name or '未填'}》{row.doc_version or ''} 到期日 "
                    f"{row.expire_date.isoformat()}，归口人 {row.owner or '未填'}。"
                ),
            )
        )
    return out


def _collect_crm(db: Session, today: date) -> list[Finding]:
    """标准物质临期 / 过期（`ast_crm_batch`，只提醒、不改状态）。"""
    rows = db.scalars(select(CrmBatch).where(*_crm_live(today))).all()
    out: list[Finding] = []
    for row in rows:
        expired = row.expiry_date < today
        out.append(
            Finding(
                kind="crm_expiry",
                ref_table="ast_crm_batch",
                ref_no=row.batch_no,
                ref_id=row.id,
                due_date=row.expiry_date,
                severity="critical" if expired else "warn",
                title=f"标准物质 {row.batch_no} {'已过期' if expired else '临期'}",
                detail=(
                    f"{row.material_name or '未填'}（{row.level or '未定级'}）有效期至 "
                    f"{row.expiry_date.isoformat()}，库存 {float(row.stock_qty or 0)} {row.unit or ''}。"
                ),
            )
        )
    return out


def _collect_check(db: Session, today: date) -> list[Finding]:
    """期间核查临期 / 逾期（`ast_check_record` 未闭环且有下次核查日期）。"""
    rows = db.scalars(select(CheckRecord).where(*_check_live(today))).all()
    out: list[Finding] = []
    for row in rows:
        overdue = row.next_date < today
        out.append(
            Finding(
                kind="check_overdue",
                ref_table="ast_check_record",
                ref_no=row.check_no,
                ref_id=row.id,
                due_date=row.next_date,
                severity="critical" if overdue else "warn",
                title=f"期间核查 {row.check_no} {'已逾期' if overdue else '临期'}",
                detail=(
                    f"器具 {row.instrument_no or '未填'}（{row.instrument_name or '未填'}）"
                    f"下次核查 {row.next_date.isoformat()}，状态 {row.status}。"
                ),
            )
        )
    return out


# ---------------- 数值越界（0.58.1，FB202612160008） ----------------
#
# 前 8 类全是「日期型」到期检查；写入校验（fieldspec min/max）上线**之前**漏进来的
# 数值脏数据（湿度 150%、电量 -500 kWh、发运 -50 kg）没有任何兜底检出通道——
# 这就是报告人看到「立即扫描 0 检出、无留痕」的根因。
# 谓词与「当前风险」计数共用一份，避免两套口径漂移；边界与写入侧字段规格一致：
# 湿度 0–100 / 粉尘·噪声·照度·用量 ≥ 0 / 烘箱温度 ≥ 0 且时长 > 0 / 发运数量·重量·件数 ≥ 0。


def _env_bad():
    return or_(
        EnvRecord.humidity < 0,
        EnvRecord.humidity > 100,
        EnvRecord.dust < 0,
        EnvRecord.noise < 0,
        EnvRecord.illuminance < 0,
    )


def _energy_bad():
    return EnergyRecord.amount < 0


def _oven_bad():
    return or_(OvenRecord.temperature < 0, OvenRecord.duration_hours <= 0)


def _shipment_bad():
    return or_(ProjectShipment.qty < 0, ProjectShipment.weight < 0, ProjectShipment.package_count < 0)


_VALUE_RANGE_TABLES: tuple[tuple[str, Any, Any], ...] = (
    ("ehs_env_record", EnvRecord, _env_bad),
    ("ehs_energy_record", EnergyRecord, _energy_bad),
    ("ehs_oven_record", OvenRecord, _oven_bad),
    ("prj_shipment", ProjectShipment, _shipment_bad),
)


def _collect_value_range(db: Session, today: date) -> list[Finding]:
    """数值越界存量脏数据（只读源表；幂等键 (kind, ref_no, due_date) 里 due_date 取单据日期，
    缺省回退创建日期——同一行脏数据不会每天重复留痕）。"""
    out: list[Finding] = []

    def add(table: str, ref_no: str, ref_id: int, due: date | None, created: date | None, detail: str) -> None:
        out.append(
            Finding(
                kind="value_range",
                ref_table=table,
                ref_no=ref_no,
                ref_id=ref_id,
                due_date=due or created or today,
                severity="warn",
                title=f"数值越界 {ref_no}",
                detail=detail,
            )
        )

    for row in db.scalars(select(EnvRecord).where(EnvRecord.deleted == 0, _env_bad())).all():
        bad: list[str] = []
        if row.humidity is not None and not (0 <= float(row.humidity) <= 100):
            bad.append(f"相对湿度 {row.humidity}%（应为 0–100）")
        if row.dust is not None and float(row.dust) < 0:
            bad.append(f"粉尘 {row.dust}（应 ≥ 0）")
        if row.noise is not None and float(row.noise) < 0:
            bad.append(f"噪声 {row.noise}（应 ≥ 0）")
        if row.illuminance is not None and float(row.illuminance) < 0:
            bad.append(f"照度 {row.illuminance}（应 ≥ 0）")
        add(
            "ehs_env_record",
            row.point_code or f"ENV#{row.id}",
            row.id,
            row.record_date,
            row.create_time.date() if row.create_time else None,
            "；".join(bad) or "数值越界",
        )
    for row in db.scalars(select(EnergyRecord).where(EnergyRecord.deleted == 0, _energy_bad())).all():
        add(
            "ehs_energy_record",
            row.energy_no or f"ER#{row.id}",
            row.id,
            row.record_date,
            row.create_time.date() if row.create_time else None,
            f"用量 {row.amount}（应 ≥ 0）",
        )
    for row in db.scalars(select(OvenRecord).where(OvenRecord.deleted == 0, _oven_bad())).all():
        bad = []
        if row.temperature is not None and float(row.temperature) < 0:
            bad.append(f"设定温度 {row.temperature}℃（应 ≥ 0）")
        if row.duration_hours is not None and float(row.duration_hours) <= 0:
            bad.append(f"保温时长 {row.duration_hours}h（应 > 0）")
        add(
            "ehs_oven_record",
            row.oven_record_no or f"OV#{row.id}",
            row.id,
            row.bake_date,
            row.create_time.date() if row.create_time else None,
            "；".join(bad) or "数值越界",
        )
    for row in db.scalars(select(ProjectShipment).where(ProjectShipment.deleted == 0, _shipment_bad())).all():
        bad = []
        if row.qty is not None and float(row.qty) < 0:
            bad.append(f"数量 {row.qty}（应 ≥ 0）")
        if row.weight is not None and float(row.weight) < 0:
            bad.append(f"重量 {row.weight}kg（应 ≥ 0）")
        if row.package_count is not None and int(row.package_count) < 0:
            bad.append(f"件数 {row.package_count}（应 ≥ 0）")
        add(
            "prj_shipment",
            row.shipment_no or f"FY#{row.id}",
            row.id,
            row.ship_date or row.plan_date,
            row.create_time.date() if row.create_time else None,
            "；".join(bad) or "数值越界",
        )
    return out


# ---------------- 低库存预警（0.58.1，FB202612160004） ----------------
#
# 跌破安全库存此前只有列表页的读时筛选（filters[low_stock]），**没有任何通知链路**。
# 采集器与当前风险计数共用 `_low_stock_pairs`（同一份口径，避免漂移）。


def _low_stock_pairs(db: Session) -> list[tuple[Any, float, float]]:
    """(存货, 现存数量, 安全库存) —— 只含 `safety_stock > 0` 且现存 < 安全库存的行。"""
    from app.modules.asset.models import Item
    from app.modules.asset.service import item_stock_map

    rows = db.scalars(select(Item).where(Item.deleted == 0, Item.safety_stock > 0)).all()
    if not rows:
        return []
    stock_map = item_stock_map(db, [i.id for i in rows])
    out: list[tuple[Any, float, float]] = []
    for item in rows:
        on_hand = stock_map.get(item.id, 0.0)
        safety = float(item.safety_stock or 0)
        if on_hand < safety:
            out.append((item, on_hand, safety))
    return out


def _collect_low_stock(db: Session, today: date) -> list[Finding]:
    """低库存预警：due_date 取扫描日——低库存是**状态**不是时点，每天一行留痕
    「今天仍然低于安全库存」，修好即止（幂等键同日不重复）。"""
    out: list[Finding] = []
    for item, on_hand, safety in _low_stock_pairs(db):
        out.append(
            Finding(
                kind="low_stock",
                ref_table="ast_item",
                ref_no=item.code,
                ref_id=item.id,
                due_date=today,
                severity="warn",
                title=f"存货 {item.code} 低于安全库存",
                detail=(
                    f"{item.name or '未命名'} 现存 {on_hand:g} < 安全库存 {safety:g}"
                    f"（单位：{item.unit or '—'}），请及时补货。"
                ),
            )
        )
    return out


_COLLECTORS = {
    "calibration_due": _collect_calibration,
    "license_due": _collect_license,
    "loan_overdue": _collect_loan,
    "maint_delayed": _collect_maint,
    "capa_overdue": _collect_capa,
    "doc_due": _collect_doc,
    "crm_expiry": _collect_crm,
    "check_overdue": _collect_check,
    "value_range": _collect_value_range,
    "low_stock": _collect_low_stock,
}


# ---------------- 落库（幂等） ----------------


def _record(db: Session, finding: Finding, scan_date: date) -> bool:
    """写一条扫描发现；已存在同 `(kind, ref_no, due_date)` 时返回 False（不报错、不改写）。

    先查后插 + 唯一键冲突回滚到 SAVEPOINT：并发下两个进程同时扫到同一行也不会写两行，
    更不会因为 IntegrityError 毒化外层事务。
    """
    exists = db.scalar(
        select(ScanLog.id).where(
            ScanLog.kind == finding.kind,
            ScanLog.ref_no == finding.ref_no,
            ScanLog.due_date == finding.due_date,
        )
    )
    if exists:
        return False
    try:
        with db.begin_nested():
            db.add(
                ScanLog(
                    kind=finding.kind,
                    ref_table=finding.ref_table,
                    ref_no=finding.ref_no,
                    ref_id=finding.ref_id,
                    due_date=finding.due_date,
                    severity=finding.severity,
                    title=finding.title[:255],
                    detail=finding.detail,
                    scan_date=scan_date,
                )
            )
            db.flush()
    except IntegrityError:
        logger.info("扫描发现已存在，跳过：%s / %s / %s", finding.kind, finding.ref_no, finding.due_date)
        return False
    return True


def _notify_kind(db: Session, kind: str, findings: list[Finding]) -> int:
    """按岗位发一条汇总通知（一类一条，不逐条刷屏）。"""
    if not findings:
        return 0
    role = KIND_ROLES.get(kind, "")
    if not role:
        return 0
    head = "；".join(f"{f.ref_no}（{f.due_date.isoformat()}）" for f in findings[:5])
    more = f" 等 {len(findings)} 条" if len(findings) > 5 else ""
    return notify_by_role(
        db,
        role,
        f"扫描发现：{KIND_LABELS.get(kind, kind)} {len(findings)} 条",
        f"{head}{more}。请到「{KIND_LINKS.get(kind, '')}」处理。",
        biz_type="mc_scan_log",
        link=KIND_LINKS.get(kind, ""),
    )


def run_scan(db: Session, *, today: date | None = None, kinds: tuple[str, ...] | None = None) -> dict[str, Any]:
    """跑一遍扫描。**不 commit**（调度器 / router 负责提交）。

    Args:
        today: 扫描基准日（默认今天；测试可注入）。
        kinds: 只跑其中几类（默认全部六类）。

    Returns:
        `{scanDate, kinds, created, skipped, notified, byKind, items}`；
        `items` 只含**本次新写入**的发现。
    """
    scan_date = today or date.today()
    run_kinds = tuple(k for k in (kinds or SCAN_KINDS) if k in _COLLECTORS)
    by_kind: dict[str, dict[str, int]] = {}
    created_items: list[dict] = []
    notified = 0

    for kind in run_kinds:
        findings = _COLLECTORS[kind](db, scan_date)
        fresh: list[Finding] = []
        skipped = 0
        for finding in findings:
            if _record(db, finding, scan_date):
                fresh.append(finding)
            else:
                skipped += 1
        by_kind[kind] = {"found": len(findings), "created": len(fresh), "skipped": skipped}
        created_items.extend(f.out() for f in fresh)
        # 保养延迟的通知由 `DocumentStatusChanged` 订阅负责，这里不再重复发
        if kind != "maint_delayed":
            notified += _notify_kind(db, kind, fresh)

    return {
        "scanDate": scan_date.isoformat(),
        "kinds": list(run_kinds),
        "created": len(created_items),
        "skipped": sum(v["skipped"] for v in by_kind.values()),
        "notified": notified,
        "byKind": by_kind,
        "items": created_items,
    }


def live_counts(db: Session, today: date | None = None) -> dict[str, int]:
    """六类风险的**当前**计数（现算，与扫描日志无关）—— `qc.py` 与 BI 共用同一套谓词。

    与 `run_scan` 的区别：扫描查的是「还没被标记 / 还没被提醒」的集合，这里回答的是
    「现在还有多少风险」—— 所以保养工单会把**已经标记 `delayed`** 的也算进去。
    """
    day = today or date.today()
    out: dict[str, int] = {}
    for kind, (predicate, model) in _LIVE_PREDICATES.items():
        out[kind] = int(db.scalar(select(func.count()).select_from(model).where(*predicate(day))) or 0)
    # 数值越界跨 4 张表，不适用 (predicate, model) 单表形状 —— 单独汇总（与采集器共用同一份谓词）
    out["value_range"] = sum(
        int(db.scalar(select(func.count()).select_from(model).where(model.deleted == 0, pred())) or 0)
        for _table, model, pred in _VALUE_RANGE_TABLES
    )
    # 低库存同样是聚合口径（存货 × 流水净额），与采集器共用 `_low_stock_pairs`
    out["low_stock"] = len(_low_stock_pairs(db))
    return out


def scan_log_out(row: ScanLog) -> dict:
    """`mc_scan_log` 出参（只读；本表没有任何改删端点）。"""
    return {
        "id": row.id,
        "kind": row.kind,
        "kindText": KIND_LABELS.get(row.kind, row.kind),
        "refTable": row.ref_table or "",
        "refNo": row.ref_no,
        "refId": row.ref_id,
        "dueDate": row.due_date.isoformat() if row.due_date else "",
        "severity": row.severity or "warn",
        "title": row.title or "",
        "detail": row.detail or "",
        "scanDate": row.scan_date.isoformat() if row.scan_date else "",
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
    }
