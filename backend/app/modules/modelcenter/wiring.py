"""模型中心的**联动装配**（0.36.0 数模 + MES；0.37.0 质量 + 资产运维；0.38.0 EHS + 交付；
0.39.0 平台能力补齐）。

`install()` 做三件事：

1. **显式注册五个新域的状态机**（数模 / MES / 质量 / 资产运维 / EHS）——
   漏注册不会「悄悄按旧逻辑放行」，而是那些单据的 `…/transition` 端点一律 67004。
   （项目域的状态机由 `approval/wiring.py::install()` 调 `register_project_flows()` 注册，
   0.38.0 的 `prj_shipment` 也在那里。）
2. **装 32 条 `DocumentStatusChanged` 订阅**（E03 / E06 / E07 / E08 / E09 + 状态通知）。
3. **登记 `shipment` 自动单据构造器**（`project/autodocs.py` 的第一个构造器：
   WBS 行声明 `auto_docs=shipment` 时自动建发运单草稿）。

开关键统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`，管理员可在
「流程与事件开关」面板逐项停用（`settings/automation.py::update_automation` 对
`registered_switches()` 做白名单校验，所以这里注册即可配置、不会扩大配置写入面）。

**critical 口径：写库 = critical（失败回滚业务事务），纯通知 = 非 critical**
（`events.publish` 已对非 critical 处理器做 SAVEPOINT 隔离 —— **不要手写 SAVEPOINT**）。

**收件人按岗位（`mc_*` 角色）反查**，不按权限点：这里的「待办」问的是「谁在这个岗位上」
（哪个 CNC 操作工、哪个检验员），不是「谁有某个按钮的权限」。0.34.0 的种子只建角色、
**不建用户**，所以在管理员绑定人员之前这些通知解析为空 —— 这是刻意的（不种子化测试账号）。

工程变更 / 受控文件 / **销毁单**的批准副作用**不在这里**：`registry.apply_result` 发的
`DocumentStatusChanged` 用的是绑定名（`mc_change_request` / `mc_controlled_doc` /
`mc_destroy_record`），与状态机的 `flow.code`（`mes_change_request` /
`qms_controlled_doc` / `ehs_destroy_record`）不是同一个键，订阅永远匹配不上 ——
见 `mes/flow_handlers.py`、`quality/flow_handlers.py` 与 `ehs/flow_handlers.py`。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, subscribe, switch_key
from app.modules.asset.flows import register_asset_maint_flows
from app.modules.asset.maint_models import Fixture, MaintOrder, PlateLog
from app.modules.asset.models import Bom, BomLine, Item
from app.modules.asset.resource_check_service import write_check_events
from app.modules.asset.resource_models import ResourceCheck
from app.modules.digitalasset.flows import register_digitalasset_flows
from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck
from app.modules.ehs.flows import register_ehs_flows
from app.modules.ehs.models import Chemical, DestroyRecord, WasteRecord
from app.modules.mes import service as mes_svc
from app.modules.mes.flows import register_mes_flows
from app.modules.mes.models import (
    AmJob,
    ClayBatch,
    ClayMaterial,
    CoatJob,
    Kitting,
    Outsourcing,
    WorkOrder,
)
from app.modules.modelcenter.recipients import notify_by_perm, notify_by_role
from app.modules.project import shipment_service as shipment_svc
from app.modules.project.autodocs import register_builder
from app.modules.project.models import Project, ProjectCostLedger, ProjectShipment
from app.modules.quality import service as quality_svc
from app.modules.quality.flows import register_quality_flows
from app.modules.quality.models import Capa, Inspection, InternalAudit, Nonconformity

logger = logging.getLogger("bizsys.modelcenter.wiring")

# ---------------- 岗位（0.34.0 种子建的 `mc_*` 角色；只建角色、不建用户） ----------------

ROLE_PM = "mc_pm"
ROLE_CNC = "mc_cnc"
ROLE_QC = "mc_qc"
ROLE_WAREHOUSE = "mc_warehouse"
ROLE_EQUIPMENT = "mc_equipment"

# ---------------- 列表页路径（通知里的跳转链接，与菜单 path 一致） ----------------

LINK_ASSET_FILES = "/modelcenter/asset-files"
LINK_TOOLPATHS = "/modelcenter/cam-toolpaths"
LINK_SCANS = "/modelcenter/scan-checks"
LINK_CLAY_BATCHES = "/modelcenter/clay-batches"
LINK_CLAY_MATERIALS = "/modelcenter/clay-materials"
LINK_WORK_ORDERS = "/modelcenter/work-orders"
LINK_AM_JOBS = "/modelcenter/am-jobs"
LINK_COAT_JOBS = "/modelcenter/coat-jobs"
LINK_KITTINGS = "/modelcenter/kittings"
LINK_OUTSOURCINGS = "/modelcenter/outsourcings"
LINK_INSPECTIONS = "/modelcenter/inspections"
LINK_NCR = "/modelcenter/nonconformities"
LINK_CAPAS = "/modelcenter/capas"
LINK_AUDITS = "/modelcenter/internal-audits"
LINK_MAINT_ORDERS = "/asset-maint/maint-orders"
LINK_FIXTURES = "/asset-maint/fixtures"
LINK_PLATES = "/asset-maint/plate-logs"
LINK_SHIPMENTS = "/modelcenter/shipments"
LINK_WASTE = "/modelcenter/waste-records"
LINK_DESTROY = "/modelcenter/destroy-records"
LINK_CHEMICALS = "/modelcenter/chemicals"
LINK_PROJECTS = "/projects"
LINK_RESOURCE_CHECKS = "/asset/resource-checks"

#: 刀路下发后要打首件待判定的工单状态
FIRST_PIECE_TARGET_STATUSES = ("pending", "in_progress")


@dataclass(frozen=True)
class _Actor:
    """事件里只有 `operator_id`；写库时 `apply_values` 需要一个带 `.id` 的对象。"""

    id: int


def _actor(event: DocumentStatusChanged) -> _Actor:
    return _Actor(id=int(getattr(event, "operator_id", 0) or 0))


def _load(db: Session, model: Any, event: DocumentStatusChanged) -> Any | None:
    """按事件取回单据行；已软删 / 不存在返回 None。"""
    row = db.get(model, event.biz_id)
    if row is None or row.deleted != 0:
        return None
    return row


def _notify(db: Session, role: str, event: DocumentStatusChanged, title: str, content: str, link: str) -> int:
    operator_id = int(getattr(event, "operator_id", 0) or 0)
    return notify_by_role(
        db,
        role,
        title,
        content,
        biz_type=event.biz_type,
        biz_id=event.biz_id,
        link=link,
        exclude_user_id=operator_id or None,
        create_by=operator_id or None,
    )


def _project(db: Session, project_no: str) -> Project | None:
    if not project_no:
        return None
    return db.scalar(select(Project).where(Project.project_no == project_no, Project.deleted == 0))


def find_cost(
    db: Session,
    *,
    project_id: int,
    source_type: str,
    source_no: str,
    cost_type: str,
) -> ProjectCostLedger | None:
    """按幂等键 `(project_id, source_type, source_no, cost_type)` 找成本归集行（未软删）。

    `prj_cost_ledger` **没有唯一索引**，幂等键只存在于代码里 —— 查 / 写都必须走这一个口径。
    """
    return db.scalar(
        select(ProjectCostLedger).where(
            ProjectCostLedger.project_id == project_id,
            ProjectCostLedger.source_type == source_type,
            ProjectCostLedger.source_no == source_no,
            ProjectCostLedger.cost_type == cost_type,
            ProjectCostLedger.deleted == 0,
        )
    )


def _write_cost(
    db: Session,
    *,
    project_no: str,
    source_type: str,
    source_no: str,
    cost_type: str,
    amount: float,
    note: str,
    update: bool = False,
) -> ProjectCostLedger | None:
    """幂等写一条成本归集行。

    `prj_cost_ledger` **没有唯一索引**，幂等靠「先查后插」——
    与 `project/service.py::write_quote_baseline` 同一口径，不要另造一套。
    找不到项目就静默跳过（外协 / 工单允许不挂项目），不因此回滚业务。

    `update=True`（0.39.0 重算用）：已存在但金额与当前口径不一致时**就地改金额**并返回该行；
    默认 `False` —— 事件联动只补缺失，**绝不能覆盖人工核过价的金额**。
    """
    project = _project(db, project_no)
    if project is None:
        return None
    dup = find_cost(
        db,
        project_id=project.id,
        source_type=source_type,
        source_no=source_no,
        cost_type=cost_type,
    )
    if dup is not None:
        if not update:
            return None
        if round(float(dup.amount or 0), 2) == round(float(amount or 0), 2):
            return None
        dup.amount = amount
        dup.version = (dup.version or 0) + 1
        db.flush()
        return dup
    row = ProjectCostLedger(
        project_id=project.id,
        project_no=project.project_no,
        cost_type=cost_type,
        amount=amount,
        period=datetime.now().strftime("%Y-%m"),
        source_type=source_type,
        source_no=source_no,
        note=note[:500],
    )
    db.add(row)
    db.flush()
    return row


def write_cost(db: Session, **kwargs: Any) -> ProjectCostLedger | None:
    """`_write_cost` 的公开入口（`modelcenter/bi.py::recalc_cost` 用），口径完全一致。"""
    return _write_cost(db, **kwargs)


# ---------------- 检验草稿构造器（由质量域登记，0.37.0 起 `qms_inspection` 已落表） ----------------

InspectionDraftBuilder = Callable[[Session, Any, DocumentStatusChanged], None]

_inspection_draft_builder: InspectionDraftBuilder | None = None


def register_inspection_draft_builder(fn: InspectionDraftBuilder | None) -> None:
    """登记「外协回厂 → 生成来料检验草稿」的构造器。

    构造器归**质量域**所有（`quality/service.py::build_inspection_draft`）—— `qms_inspection`
    的 schema 不归本模块，写在这里等于在 S4 改列时静默写坏。未登记时降级为「只发通知」，
    与 `project/autodocs.py`「未登记构造器 → pending 而非 500」同口径。
    """
    global _inspection_draft_builder
    _inspection_draft_builder = fn


def inspection_draft_builder() -> InspectionDraftBuilder | None:
    return _inspection_draft_builder


# ---------------- 数模资产与 CAM ----------------


def _on_asset_frozen(event: DocumentStatusChanged) -> None:
    if event.biz_type != "das_asset_file" or event.to_status != "frozen" or event.db is None:
        return
    row = _load(event.db, AssetFile, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_CNC,
        event,
        f"数模 {row.asset_id} {row.revision_no} 已冻结",
        "版本已冻结，请按冻结版本安排 CNC 加工，不要再使用旧版本程序。",
        LINK_ASSET_FILES,
    )


def _on_asset_void(event: DocumentStatusChanged) -> None:
    if event.biz_type != "das_asset_file" or event.to_status != "void" or event.db is None:
        return
    row = _load(event.db, AssetFile, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_EQUIPMENT,
        event,
        f"数模 {row.asset_id} {row.revision_no} 已作废",
        "请复核在用刀路与机台程序是否仍引用该版本。",
        LINK_ASSET_FILES,
    )


def _on_toolpath_verified(event: DocumentStatusChanged) -> None:
    if event.biz_type != "das_cam_toolpath" or event.to_status != "verified" or event.db is None:
        return
    row = _load(event.db, CamToolpath, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_CNC,
        event,
        f"刀路 {row.toolpath_no} 校验通过",
        "行程 / 碰撞 / 过切三项均已通过，可以下发机台。",
        LINK_TOOLPATHS,
    )


def _on_toolpath_released(event: DocumentStatusChanged) -> None:
    """刀路下发机台 → 同 NC 校验和的未判定工单转「首件待判定」+ 通知检验。

    只动 `first_piece_result` 为空的工单：重放同一事件不会二次置标（幂等）。
    """
    if event.biz_type != "das_cam_toolpath" or event.to_status != "released" or event.db is None:
        return
    db = event.db
    row = _load(db, CamToolpath, event)
    if row is None:
        return

    marked = 0
    if row.nc_checksum:
        orders = db.scalars(
            select(WorkOrder).where(
                WorkOrder.nc_checksum == row.nc_checksum,
                WorkOrder.status.in_(FIRST_PIECE_TARGET_STATUSES),
                WorkOrder.first_piece_result == "",
                WorkOrder.deleted == 0,
            )
        ).all()
        for wo in orders:
            wo.first_piece_result = "pending"
            wo.version = (wo.version or 0) + 1
            marked += 1
        db.flush()

    content = f"刀路 {row.toolpath_no} 已下发机台"
    content += f"，{marked} 张工单转首件待判定。" if marked else "，当前没有需要首件判定的工单。"
    _notify(db, ROLE_QC, event, f"刀路 {row.toolpath_no} 已下发", content, LINK_WORK_ORDERS)


def _on_scan_done(event: DocumentStatusChanged) -> None:
    if event.biz_type != "das_scan_check" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, ScanCheck, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"扫描比对 {row.scan_no} 已出结论",
        f"数模 {row.asset_id} {row.asset_revision} 的比对结论：{row.result or '未填'}。",
        LINK_SCANS,
    )


# ---------------- 油泥 ----------------


def _on_clay_batch_done(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_clay_batch" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, ClayBatch, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"油泥批次 {row.clay_batch_no} 已完成",
        f"项目 {row.project_no} 的工序「{row.process_step or '未填'}」已报工，请安排检验。",
        LINK_CLAY_BATCHES,
    )
    _notify(
        event.db,
        ROLE_WAREHOUSE,
        event,
        f"油泥批次 {row.clay_batch_no} 已完成",
        "批次已报工，请核对油泥回收与在库数量。",
        LINK_CLAY_MATERIALS,
    )


def _on_clay_material_recheck(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_clay_material" or event.to_status != "recheck" or event.db is None:
        return
    row = _load(event.db, ClayMaterial, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"油泥材料 {row.material_grade} 待复检",
        f"批号 {row.lot_no or '未填'} 已送复检，请出具结论。",
        LINK_CLAY_MATERIALS,
    )


def _on_clay_material_disabled(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_clay_material" or event.to_status != "disabled" or event.db is None:
        return
    row = _load(event.db, ClayMaterial, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_WAREHOUSE,
        event,
        f"油泥材料 {row.material_grade} 已停用",
        "该牌号已停用，请隔离在库批次并停止发料。",
        LINK_CLAY_MATERIALS,
    )


# ---------------- 工单 ----------------


def _on_work_order_done(event: DocumentStatusChanged) -> None:
    """工单完工 → 通知检验 + 幂等写一条 0 值人工成本行（金额待核价）。"""
    if event.biz_type != "mes_work_order" or event.to_status != "done" or event.db is None:
        return
    db = event.db
    row = _load(db, WorkOrder, event)
    if row is None:
        return

    _write_cost(
        db,
        project_no=row.project_no,
        source_type="work_order",
        source_no=row.work_order_no,
        cost_type="labor",
        amount=0,
        note="由工单完工自动生成（金额待核价）",
    )
    _notify(
        db,
        ROLE_QC,
        event,
        f"工单 {row.work_order_no} 已完工",
        f"零件 {row.part_no or '未填'} 合格 {row.quantity_good} / 报废 {row.quantity_scrap}，请安排检验。",
        LINK_WORK_ORDERS,
    )


def _fill_hold_reason(event: DocumentStatusChanged, status_label: str) -> None:
    """暂停 / 冻结没填原因时补一句兜底文案（这两条边没有 `need`，只能靠编辑接口填）。

    非 critical：补文案失败不该拦住现场把工单停下来。
    """
    if event.biz_type != "mes_work_order" or event.db is None:
        return
    row = _load(event.db, WorkOrder, event)
    if row is None or (row.hold_reason or "").strip():
        return
    row.hold_reason = f"未填备注，于 {datetime.now():%Y-%m-%d %H:%M} 置为{status_label}"
    row.version = (row.version or 0) + 1
    event.db.flush()


def _on_work_order_paused(event: DocumentStatusChanged) -> None:
    if event.to_status != "paused":
        return
    _fill_hold_reason(event, "暂停")


def _on_work_order_frozen(event: DocumentStatusChanged) -> None:
    if event.to_status != "frozen":
        return
    _fill_hold_reason(event, "冻结")


# ---------------- 增材 / 涂装 ----------------


def _on_am_job_done(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_am_job" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, AmJob, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_CNC,
        event,
        f"增材任务 {row.am_job_no} 已完成",
        f"打印结果：{row.am_result or '未填'}，请安排后处理与装配。",
        LINK_AM_JOBS,
    )


def _on_coat_job_done(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_coat_job" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, CoatJob, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"涂装作业 {row.coat_job_no} 已完成",
        f"色号 {row.paint_color_no or '未填'} 已固化放行，请安排外观与膜厚检验。",
        LINK_COAT_JOBS,
    )


# ---------------- 齐套 ----------------


def _on_kitting_ready(event: DocumentStatusChanged) -> None:
    """齐套就绪 → 按项目 BOM 批量建工单草稿（判重 `(project_no, part_no)`）。

    只展开 `status='effective'` 的 BOM（草稿 / 作废 BOM 不该驱动工单）。
    引用不到 `ast_item` 的子件行**跳过并计入清单**，不因此回滚「确认齐套」——
    BOM 里挂一个还没建档的料号是常态，不该把齐套卡死。
    """
    if event.biz_type != "mes_kitting" or event.to_status != "ready" or event.db is None:
        return
    db = event.db
    row = _load(db, Kitting, event)
    if row is None:
        return
    project = _project(db, row.project_no)
    if project is None:
        return

    bom_ids = list(
        db.scalars(
            select(Bom.id).where(
                Bom.project_id == project.id,
                Bom.status == "effective",
                Bom.deleted == 0,
            )
        ).all()
    )
    if not bom_ids:
        return

    existing = set(
        db.scalars(
            select(WorkOrder.part_no).where(
                WorkOrder.project_no == row.project_no,
                WorkOrder.deleted == 0,
            )
        ).all()
    )
    created = 0
    skipped: list[str] = []
    lines = db.scalars(select(BomLine).where(BomLine.bom_id.in_(bom_ids), BomLine.deleted == 0)).all()
    for line in lines:
        code = (line.item_code or "").strip()
        if not code or code in existing:
            continue
        if not db.scalar(select(Item.id).where(Item.code == code, Item.deleted == 0)):
            skipped.append(code)
            continue
        bom = db.get(Bom, line.bom_id)
        mes_svc.create_work_order(
            db,
            {
                "projectNo": row.project_no,
                "partNo": code,
                "revision": project.current_revision or "",
                "remark": (
                    f"由齐套单 {row.kitting_no} 按 BOM {bom.bom_no if bom else ''} 自动生成"
                    f"（工艺路线 {line.proc_route_no or '未指定'}）"
                ),
            },
            _actor(event),
        )
        existing.add(code)
        created += 1
    db.flush()

    if created or skipped:
        content = f"齐套单 {row.kitting_no} 已确认，生成 {created} 张工单草稿，请派工。"
        if skipped:
            content += f"另有 {len(skipped)} 个子件未建档已跳过：{'、'.join(skipped[:10])}"
        _notify(db, ROLE_PM, event, f"齐套单 {row.kitting_no} 已确认", content, LINK_WORK_ORDERS)


# ---------------- 外协 ----------------


def _on_outsourcing_returned(event: DocumentStatusChanged) -> None:
    """外协回厂 → 生成来料检验草稿（构造器未登记时降级）+ 通知检验。"""
    if event.biz_type != "mes_outsourcing" or event.to_status != "returned" or event.db is None:
        return
    db = event.db
    row = _load(db, Outsourcing, event)
    if row is None:
        return

    builder = inspection_draft_builder()
    if builder is None:
        logger.info("未登记来料检验草稿构造器，外协回厂仅发通知: %s", row.order_no)
    elif row.part_no:
        builder(db, row, event)

    _notify(
        db,
        ROLE_QC,
        event,
        f"外协单 {row.order_no} 已回厂",
        f"零件 {row.part_no or '未填'} 已回厂，请安排来料检验。",
        LINK_OUTSOURCINGS,
    )


def _on_outsourcing_accepted(event: DocumentStatusChanged) -> None:
    """外协验收 → 幂等写一条外协成本行（金额取单据 `price`）。"""
    if event.biz_type != "mes_outsourcing" or event.to_status != "accepted" or event.db is None:
        return
    db = event.db
    row = _load(db, Outsourcing, event)
    if row is None:
        return
    _write_cost(
        db,
        project_no=row.project_no,
        source_type="outsourcing",
        source_no=row.order_no,
        cost_type="outsourced",
        amount=float(row.price or 0),
        note="由外协验收自动生成",
    )


# ---------------- 质量体系（0.37.0） ----------------


def _on_inspection_judged(event: DocumentStatusChanged) -> None:
    """检验判定 → 按处置方式生成 NCR（E09）+ 通知质量岗。

    **critical**：生成 NCR 是写库动作，失败必须回滚这次判定 ——
    「判了不合格却没留下不合格单」比判错更糟。
    """
    if event.biz_type != "qms_inspection" or event.to_status != "judged" or event.db is None:
        return
    db = event.db
    row = _load(db, Inspection, event)
    if row is None:
        return

    ncr = quality_svc.build_ncr_from_inspection(db, row, event)
    content = f"零件 {row.part_no or '未填'} 检验结论：{row.result or '未填'}"
    if ncr is not None:
        content += f"，已按处置「{row.nc_handling}」自动生成不合格单 {ncr.ncr_no}"
    _notify(db, ROLE_QC, event, f"检验单 {row.inspection_no} 已判定", content, LINK_INSPECTIONS)


def _on_ncr_rectified(event: DocumentStatusChanged) -> None:
    if event.biz_type != "qms_nonconformity" or event.to_status != "rectified" or event.db is None:
        return
    row = _load(event.db, Nonconformity, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"不合格单 {row.ncr_no} 已整改",
        f"处置方式：{row.disposition or '未填'}，请验证整改效果。",
        LINK_NCR,
    )


def _on_ncr_closed(event: DocumentStatusChanged) -> None:
    if event.biz_type != "qms_nonconformity" or event.to_status != "closed" or event.db is None:
        return
    row = _load(event.db, Nonconformity, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_PM,
        event,
        f"不合格单 {row.ncr_no} 已关闭",
        f"项目 {row.project_no or '未指定'} 的不合格项已验证关闭。",
        LINK_NCR,
    )


def _on_capa_implemented(event: DocumentStatusChanged) -> None:
    if event.biz_type != "qms_capa" or event.to_status != "implemented" or event.db is None:
        return
    row = _load(event.db, Capa, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"CAPA {row.capa_no} 措施已实施",
        "请验证措施有效性；验证通过前不得结案。",
        LINK_CAPAS,
    )


def _on_capa_closed(event: DocumentStatusChanged) -> None:
    if event.biz_type != "qms_capa" or event.to_status != "closed" or event.db is None:
        return
    row = _load(event.db, Capa, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_PM,
        event,
        f"CAPA {row.capa_no} 已结案",
        f"关联不合格单 {row.ncr_no or '无'}，8D 已闭环。",
        LINK_CAPAS,
    )


def _on_audit_closed(event: DocumentStatusChanged) -> None:
    if event.biz_type != "qms_internal_audit" or event.to_status != "closed" or event.db is None:
        return
    row = _load(event.db, InternalAudit, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"内审 {row.audit_no} 已关闭",
        f"受审核方 {row.auditee or '未填'}，发现项 {row.findings_count} / 不合格项 {row.nc_count}。",
        LINK_AUDITS,
    )


# ---------------- 资产运维（0.37.0） ----------------


def _on_maint_order_done(event: DocumentStatusChanged) -> None:
    if event.biz_type != "ast_maint_order" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, MaintOrder, event)
    if row is None:
        return
    # FB202612160002：保养完成 → 设备台账回 `idle`（尽力而为：本订阅非 critical，
    # 失败由 publish 的 SAVEPOINT 隔离并留日志，不回滚工单业务——镜像状态可人工修正）
    _sync_maint_equipment_status(event, "idle")
    # G-11：保养类工单完工后回写设备上次/下次保养日期（按保养周期天数推算，避免下次保养日不更新）
    if (getattr(row, "order_type", "") or "") == "maintain":
        try:
            from datetime import date as _date
            from datetime import timedelta as _td

            from app.modules.asset.equipment_models import Equipment as _Eq

            eq = None
            if getattr(row, "equipment_id", None):
                eq = event.db.get(_Eq, row.equipment_id)
            if eq is None:
                eq = event.db.scalar(sa.select(_Eq).where(_Eq.equipment_no == row.equipment_no, _Eq.deleted == 0))
            if eq is not None and not eq.deleted:
                done_day = row.end_date if isinstance(getattr(row, "end_date", None), _date) else _date.today()
                eq.last_maintain_date = done_day
                cycle = int(eq.maintain_cycle_days or 0)
                if cycle > 0:
                    eq.next_maintain_date = done_day + _td(days=cycle)
                event.db.flush()
        except Exception:  # noqa: BLE001 — 回写日期失败不回滚已提交前主事务（SAVEPOINT 隔离）
            logger.exception("保养完工回写设备下次保养日失败")
    _notify(
        event.db,
        ROLE_EQUIPMENT,
        event,
        f"保养工单 {row.order_no} 已完成",
        f"设备 {row.equipment_no or '未填'} 已完成保养/维修，请复核记录。",
        LINK_MAINT_ORDERS,
    )


def _on_maint_order_delayed(event: DocumentStatusChanged) -> None:
    if event.biz_type != "ast_maint_order" or event.to_status != "delayed" or event.db is None:
        return
    row = _load(event.db, MaintOrder, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_EQUIPMENT,
        event,
        f"保养工单 {row.order_no} 已延迟",
        f"设备 {row.equipment_no or '未填'}：{row.delay_reason or '未填延迟原因'}",
        LINK_MAINT_ORDERS,
    )


def _sync_maint_equipment_status(event: DocumentStatusChanged, target: str) -> None:
    """保养工单状态 → 设备台账状态镜像（FB202612160002）。

    开始保养（→in_progress）设备置 `maintenance`；保养完成（→done）回 `idle`。
    此前**零联动**：保养开始了设备台账还显示「运行中」，完成后也不恢复。
    设备不存在 / 已报废 / 表未落地 / 查询异常时静默跳过——台账是设备的真相源，
    联动只做状态镜像，异常不阻断工单流转。
    """
    db = event.db
    if db is None:
        return
    row = _load(db, MaintOrder, event)
    if row is None:
        return
    eq_no = (row.equipment_no or "").strip()
    if not eq_no:
        return
    from app.modules.asset.equipment_models import Equipment  # noqa: PLC0415
    from app.modules.modelcenter import refs  # noqa: PLC0415

    if not refs.table_exists(db, "ast_equipment"):
        return
    try:
        eq = db.scalar(select(Equipment).where(Equipment.equipment_no == eq_no, Equipment.deleted == 0))
    except Exception:  # noqa: BLE001 —— 列漂移 / 表结构异常：降级跳过
        logger.warning("保养联动跳过：ast_equipment 查询异常（%s）", eq_no)
        return
    if eq is None or eq.status == "scrapped" or eq.status == target:
        return
    eq.status = target
    eq.version = (eq.version or 0) + 1
    db.flush()


def _on_maint_started(event: DocumentStatusChanged) -> None:
    """开始保养 → 设备置 `maintenance`（FB202612160002：此前保养开始了设备还显示运行中）。

    非 critical：镜像写失败由 publish 的 SAVEPOINT 隔离并留日志，不回滚工单流转。
    """
    if event.biz_type == "ast_maint_order" and event.to_status == "in_progress":
        _sync_maint_equipment_status(event, "maintenance")


def _on_fixture_scrapped(event: DocumentStatusChanged) -> None:
    if event.biz_type != "ast_fixture" or event.to_status != "scrapped" or event.db is None:
        return
    row = _load(event.db, Fixture, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_CNC,
        event,
        f"工装 {row.fixture_no} 已报废",
        "引用该工装的刀路与在制工单请复核，必要时改用替代工装。",
        LINK_FIXTURES,
    )


def _on_plate_disabled(event: DocumentStatusChanged) -> None:
    if event.biz_type != "ast_plate_log" or event.to_status != "disabled" or event.db is None:
        return
    row = _load(event.db, PlateLog, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_CNC,
        event,
        f"铸铁平台 {row.plate_no} 已停用",
        "停用平台不得安排转台作业，请改用检定合格的平台。",
        LINK_PLATES,
    )


# ---------------- 交付与 EHS（0.38.0） ----------------


def _on_shipment_signed(event: DocumentStatusChanged) -> None:
    """发运签收 → 通知项目经理：结项门禁「发运已签收」就此满足。

    **不自动结项** —— 结项要走 `prj_closure` 的审批（`mc_project_closure`，`pass_through=False`），
    这里只是让 PM 知道「可以提了」。非 critical：通知失败不该把客户的签收动作回滚掉。
    """
    if event.biz_type != "prj_shipment" or event.to_status != "signed" or event.db is None:
        return
    row = _load(event.db, ProjectShipment, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_PM,
        event,
        f"发运单 {row.shipment_no} 已签收",
        f"项目 {row.project_no} 的发运单已由「{row.signer or '客户'}」签收，可以准备结项资料了。",
        LINK_SHIPMENTS,
    )


def _on_waste_disposed(event: DocumentStatusChanged) -> None:
    """废弃物处置 → 通知仓库岗核对暂存间台账（危废去向是合规留痕）。"""
    if event.biz_type != "ehs_waste_record" or event.to_status != "disposed" or event.db is None:
        return
    row = _load(event.db, WasteRecord, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_WAREHOUSE,
        event,
        f"废弃物 {row.waste_no} 已处置",
        f"暂存位置「{row.storage_location or '未填'}」的 {row.qty or 0} {row.unit or ''} "
        f"已按「{row.dispose_method or '未填'}」处置，请核对暂存间台账。",
        LINK_WASTE,
    )


def _on_destroy_executed(event: DocumentStatusChanged) -> None:
    """销毁执行完成 → 通知质量岗归档留痕。

    销毁单是**不可逆动作**，批准 / 驳回走审批引擎钩子（`ehs/flow_handlers.py`），
    真正执行是人工边（带「必须有见证人」守卫）；执行完成后这里只做归档提醒。
    """
    if event.biz_type != "ehs_destroy_record" or event.to_status != "destroyed" or event.db is None:
        return
    row = _load(event.db, DestroyRecord, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_QC,
        event,
        f"销毁单 {row.destroy_no} 已执行",
        f"销毁对象「{row.object_ref or '未填'}」已由 {row.executor or '未填'} 执行、"
        f"见证人 {row.witness or '未填'}，请归档销毁留痕。",
        LINK_DESTROY,
    )


# ---------------- 平台能力（0.39.0） ----------------


def _on_shipment_shipped(event: DocumentStatusChanged) -> None:
    """发运单已发运 → 通知项目经理跟进客户签收。

    与 `_on_shipment_signed` 成对：发运时提醒 PM 盯签收，签收后再提醒可以结项。
    非 critical —— 通知失败不该把「货已经发出去了」这个动作回滚掉。
    """
    if event.biz_type != "prj_shipment" or event.to_status != "shipped" or event.db is None:
        return
    row = _load(event.db, ProjectShipment, event)
    if row is None:
        return
    content = f"项目 {row.project_no} 的发运单已于 {row.ship_date or '未填日期'} 发出"
    content += f"（承运商 {row.carrier}，运单号 {row.tracking_no or '未填'}），请跟进客户签收。"
    _notify(event.db, ROLE_PM, event, f"发运单 {row.shipment_no} 已发运", content, LINK_SHIPMENTS)


def _on_chemical_disabled(event: DocumentStatusChanged) -> None:
    """危化品停用 → 通知仓库岗隔离存放位置并停止发料。

    危化品台账是合规留痕：停用后仍在原位置与账上就是隐患，所以必须通知到仓管。
    """
    if event.biz_type != "ehs_chemical" or event.to_status != "disabled" or event.db is None:
        return
    row = _load(event.db, Chemical, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_WAREHOUSE,
        event,
        f"危化品 {row.chemical_code} 已停用",
        f"「{row.name or '未填名称'}」已停用，请隔离存放位置「{row.storage_location or '未填'}」并停止发料。",
        LINK_CHEMICALS,
    )


def _on_project_closed(event: DocumentStatusChanged) -> None:
    """项目结项归档 → 通知项目经理（`biz_type="project"` 由 `project/flow_handlers.py` 发布）。

    项目的状态机不走 `common/transitions.py`（见 `project/flows.py` 的说明），所以这条订阅
    认的是 `flow_handlers.on_closure_approved` 手工 publish 的事件，不是 `apply_transition`。
    """
    if event.biz_type != "project" or event.to_status != "closed" or event.db is None:
        return
    row = _load(event.db, Project, event)
    if row is None:
        return
    _notify(
        event.db,
        ROLE_PM,
        event,
        f"项目 {row.project_no} 已结项",
        f"「{row.name}」已结项归档，请确认成本归集与交付资料已归档。",
        LINK_PROJECTS,
    )


# ---------------- 订阅清单（唯一来源） ----------------

#: `(处理器, biz_type, to_status, critical)` —— `test_wiring_switches` 按这张表断言开关键
def _on_resource_check_done(event: DocumentStatusChanged) -> None:
    """资源盘点结盘（0.48.0）：未盘到的置 `missing`、写资源生命周期事件、通知。

    **写库 → critical**：事件写失败等于「盘点结果没留痕」，必须回滚整笔流转。
    """
    if event.biz_type != "ast_resource_check" or event.to_status != "done" or event.db is None:
        return
    row = _load(event.db, ResourceCheck, event)
    if row is None:
        return
    operator_id = int(getattr(event, "operator_id", 0) or 0)
    from app.modules.auth.models import User  # 函数内导入：避免模块级循环

    operator = event.db.get(User, operator_id) if operator_id else None
    write_check_events(
        event.db,
        row,
        operator_id=operator_id or None,
        operator_name=(getattr(operator, "name", "") or "") if operator else "",
    )
    notify_by_perm(
        event.db,
        "asset:resourceCheck:list",
        f"资源盘点 {row.check_no} 已结盘",
        f"应盘 {row.total_lines} 项，未盘到 {row.missing_lines} 项，范围外 {row.extra_lines} 项。",
        biz_type=event.biz_type,
        biz_id=event.biz_id,
        link=LINK_RESOURCE_CHECKS,
        exclude_user_id=operator_id or None,
        create_by=operator_id or None,
    )


SUBSCRIPTIONS: tuple[tuple[Callable[[DocumentStatusChanged], None], str, str, bool], ...] = (
    (_on_asset_frozen, "das_asset_file", "frozen", False),
    (_on_asset_void, "das_asset_file", "void", False),
    (_on_toolpath_verified, "das_cam_toolpath", "verified", False),
    (_on_toolpath_released, "das_cam_toolpath", "released", True),
    (_on_scan_done, "das_scan_check", "done", False),
    (_on_clay_batch_done, "mes_clay_batch", "done", False),
    (_on_clay_material_recheck, "mes_clay_material", "recheck", False),
    (_on_clay_material_disabled, "mes_clay_material", "disabled", False),
    (_on_work_order_done, "mes_work_order", "done", True),
    (_on_work_order_paused, "mes_work_order", "paused", False),
    (_on_work_order_frozen, "mes_work_order", "frozen", False),
    (_on_am_job_done, "mes_am_job", "done", False),
    (_on_coat_job_done, "mes_coat_job", "done", False),
    (_on_kitting_ready, "mes_kitting", "ready", True),
    (_on_outsourcing_returned, "mes_outsourcing", "returned", False),
    (_on_outsourcing_accepted, "mes_outsourcing", "accepted", True),
    # 0.37.0 质量体系
    (_on_inspection_judged, "qms_inspection", "judged", True),
    (_on_ncr_rectified, "qms_nonconformity", "rectified", False),
    (_on_ncr_closed, "qms_nonconformity", "closed", False),
    (_on_capa_implemented, "qms_capa", "implemented", False),
    (_on_capa_closed, "qms_capa", "closed", False),
    (_on_audit_closed, "qms_internal_audit", "closed", False),
    # 0.37.0 资产运维
    (_on_maint_order_done, "ast_maint_order", "done", False),
    (_on_maint_order_delayed, "ast_maint_order", "delayed", False),
    # 0.58.1（FB202612160002）：开始保养 → 设备置 maintenance（done 的镜像合并在
    # _on_maint_order_done 里，避免同键双订阅把设置面板刷出重复行）
    (_on_maint_started, "ast_maint_order", "in_progress", False),
    (_on_fixture_scrapped, "ast_fixture", "scrapped", False),
    (_on_plate_disabled, "ast_plate_log", "disabled", False),
    # 0.38.0 交付与 EHS（全部非 critical：通知类联动不该回滚业务动作）
    (_on_shipment_signed, "prj_shipment", "signed", False),
    (_on_waste_disposed, "ehs_waste_record", "disposed", False),
    (_on_destroy_executed, "ehs_destroy_record", "destroyed", False),
    # 0.39.0 平台能力（全部非 critical：纯通知）
    (_on_shipment_shipped, "prj_shipment", "shipped", False),
    (_on_chemical_disabled, "ehs_chemical", "disabled", False),
    (_on_project_closed, "project", "closed", False),
    # 0.48.0 资源扫码盘点：结盘写资源事件（写库 → critical）
    (_on_resource_check_done, "ast_resource_check", "done", True),
)

_installed = False


def switch_of(biz_type: str, to_status: str) -> str:
    """该联动的开关键（`sys_config`）。"""
    return switch_key("DocumentStatusChanged", f"mc.{biz_type}_{to_status}")


def switch_keys() -> list[str]:
    """本批次注册的全部开关键（测试与设置面板用）。"""
    return [switch_of(biz_type, to_status) for _, biz_type, to_status, _ in SUBSCRIPTIONS]


def install() -> None:
    """注册状态机 + 装订阅 + 登记自动单据构造器（幂等）。

    由 `approval/wiring.py::install()` 显式调用。
    """
    global _installed
    if _installed:
        return

    register_digitalasset_flows()
    register_mes_flows()
    register_quality_flows()
    register_asset_maint_flows()
    register_ehs_flows()

    # 检验草稿构造器归质量域所有（幂等登记，重复 install 不重复写）
    register_inspection_draft_builder(quality_svc.build_inspection_draft)

    # 自动单据构造器（0.38.0 起第一个）：WBS 行声明 `auto_docs=shipment` → 建发运单草稿。
    # 构造器归**项目域**所有（`project/shipment_service.py`），本模块只负责装配。
    register_builder("shipment", exists=shipment_svc.shipment_exists, build=shipment_svc.build_shipment)
    # 0.53.0（线上全流程测试 P1-1）：补工单 / 检验两个构造器 —— 之前只有发运能自动建，
    # WBS 行声明的 work_order / inspection 永远返回 pending，「工序完工 → 自动建单」闭环是断的。
    from app.modules.mes import autodocs as mes_autodocs
    from app.modules.quality import autodocs as quality_autodocs

    register_builder("work_order", exists=mes_autodocs.work_order_exists, build=mes_autodocs.build_work_order)
    register_builder("inspection", exists=quality_autodocs.inspection_exists, build=quality_autodocs.build_inspection)

    # 台账关联记录（0.78.0，列表查看统一 · 后续改造④）：首批 resolver 在此显式登记
    # （幂等）；后续批次按域继续登记 —— 未登记的台账页不显示关联区。
    from app.modules.modelcenter import related as related_reg

    related_reg.register_default_resolvers()

    for fn, biz_type, to_status, critical in SUBSCRIPTIONS:
        subscribe(
            DocumentStatusChanged,
            fn,
            key=switch_of(biz_type, to_status),
            critical=critical,
            name=f"mc.{biz_type}_{to_status}",
        )

    _installed = True


def installed() -> bool:
    """是否已装配（测试用）。"""
    return _installed
