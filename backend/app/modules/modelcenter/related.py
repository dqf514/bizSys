"""台账关联记录注册表（0.78.0，列表查看统一 · 后续改造④）。

台账九件套（`modelcenter/ledger.py`）的详情抽屉此前只有表单与流转，**没有「本数据的
所有相关内容」**——违反 0.73.0 固化的列表查看统一范式。本模块给出通用机制：

- 各域用 `register_related(kind, perm, resolver)` 把「某类台账的关联记录」登记进来
  （`kind` = 台账资源码，`perm` = 查看该关联所需的权限点，通常 = 该域 list 权限）；
- 通用端点 `GET /modelcenter/related?kind=&id=` 按登记做权限校验后调 resolver；
- **未登记的 kind 端点返回 `registered=false`**，前端不渲染关联区 —— 机制先行，
  resolver 按域分批补（首批：数模资产版本链/刀路/扫描、工单与工程变更的关联任务）。

resolver 返回形状（通用，前端按形状渲染、不认识域语义）：

    [
      {
        "key": "versions",             # 分组键；前端文案 `common.ledger.relGroup_<key>`
        "items": [
          {
            "title": "R2",             # 主显示（单号 / 名称）
            "subtitle": "2026-12-01",  # 次显示（日期等，可省）
            "status": "effective",     # StatusTag 状态码（可省）
            "statusPrefix": "digitalasset.assetFile.status",  # StatusTag i18n 前缀（随 status）
            "link": "/modelcenter/asset-files?id=3",          # 深链（可省；LedgerPage 认 ?id=）
          }
        ],
      }
    ]

**resolver 失败只降级为空**（关联区是增强面，不拖垮主详情）——与产能看板 / 数据质量
诊断的降级口径一致。
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

Resolver = Callable[[Session, int], list[dict]]

#: kind -> (perm, resolver)
_registry: dict[str, tuple[str, Resolver]] = {}


def register_related(kind: str, perm: str, resolver: Resolver) -> None:
    """登记一类台账的关联记录解析器（幂等，后注册覆盖先注册）。"""
    _registry[kind] = (perm, resolver)


def related_perm(kind: str) -> str | None:
    """已登记的权限点；未登记返回 None（端点据此回 registered=false）。"""
    entry = _registry.get(kind)
    return entry[0] if entry else None


def related_kinds() -> list[str]:
    return sorted(_registry)


def resolve_related(db: Session, kind: str, ref_id: int) -> list[dict]:
    """调用 resolver；未登记 / 异常一律返回空列表（降级不抛）。"""
    entry = _registry.get(kind)
    if not entry:
        return []
    _perm, resolver = entry
    try:
        return resolver(db, ref_id) or []
    except Exception:  # noqa: BLE001 — 增强面降级口径
        logger.warning("related resolver failed: kind=%s id=%s", kind, ref_id, exc_info=True)
        return []


def _fmt_dt(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


# ---------------- 首批 resolver ----------------


def resolve_asset_file(db: Session, ref_id: int) -> list[dict]:
    """数模资产：版本链（同资产码其它版本）+ 关联刀路 + 扫描比对。"""
    from app.modules.digitalasset.models import AssetFile, CamToolpath, ScanCheck

    row = db.get(AssetFile, ref_id)
    if not row or row.deleted or not row.asset_id:
        return []
    groups: list[dict] = []

    versions = db.scalars(
        select(AssetFile)
        .where(
            AssetFile.asset_id == row.asset_id,
            AssetFile.deleted == 0,
            AssetFile.id != ref_id,
        )
        .order_by(AssetFile.revision_no.desc())
    ).all()
    if versions:
        groups.append(
            {
                "key": "versions",
                "items": [
                    {
                        "title": v.revision_no or f"#{v.id}",
                        "subtitle": _fmt_dt(v.update_time),
                        "status": v.status,
                        "statusPrefix": "digitalasset.assetFile.status",
                        "link": f"/modelcenter/asset-files?id={v.id}",
                    }
                    for v in versions
                ],
            }
        )

    toolpaths = db.scalars(
        select(CamToolpath)
        .where(CamToolpath.asset_id == row.asset_id, CamToolpath.deleted == 0)
        .order_by(CamToolpath.id.desc())
    ).all()
    if toolpaths:
        groups.append(
            {
                "key": "toolpaths",
                "items": [
                    {
                        "title": tp.toolpath_no or f"#{tp.id}",
                        "subtitle": tp.asset_revision or "",
                        "status": tp.status,
                        "statusPrefix": "digitalasset.toolpath.status",
                        "link": f"/modelcenter/cam-toolpaths?id={tp.id}",
                    }
                    for tp in toolpaths
                ],
            }
        )

    scans = db.scalars(
        select(ScanCheck)
        .where(ScanCheck.asset_id == row.asset_id, ScanCheck.deleted == 0)
        .order_by(ScanCheck.id.desc())
    ).all()
    if scans:
        groups.append(
            {
                "key": "scans",
                "items": [
                    {
                        "title": s.scan_no or f"#{s.id}",
                        "subtitle": s.asset_revision or "",
                        "status": s.status,
                        "statusPrefix": "digitalasset.scan.status",
                        "link": f"/modelcenter/scan-checks?id={s.id}",
                    }
                    for s in scans
                ],
            }
        )
    return groups


def _resolve_task_link(db: Session, task_id: int | None) -> list[dict]:
    """工单 / 工程变更的「关联任务」分组（0.62.0 软引用 task_id）。"""
    from app.modules.task.models import Task

    if not task_id:
        return []
    task = db.get(Task, task_id)
    if not task or task.deleted:
        return []
    return [
        {
            "key": "tasks",
            "items": [
                {
                    "title": task.task_no or task.task_name or f"#{task.id}",
                    "subtitle": task.task_name or "",
                    "status": task.status,
                    "statusPrefix": "task.task.status",
                    "link": f"/task/tasks/{task.id}",
                }
            ],
        }
    ]


def resolve_work_order(db: Session, ref_id: int) -> list[dict]:
    """工单：关联任务。"""
    from app.modules.mes.models import WorkOrder

    row = db.get(WorkOrder, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_task_link(db, row.task_id)


def resolve_change_request(db: Session, ref_id: int) -> list[dict]:
    """工程变更：关联任务。"""
    from app.modules.mes.models import ChangeRequest

    row = db.get(ChangeRequest, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_task_link(db, row.task_id)


# ---------------- 第二批 resolver（0.80.0：质量 / 资产运维） ----------------


def resolve_capa(db: Session, ref_id: int) -> list[dict]:
    """CAPA：关联 NCR（`ncr_no` 双向，深链回 NCR 台账）。"""
    from app.modules.quality.models import Capa, Nonconformity

    row = db.get(Capa, ref_id)
    if not row or row.deleted or not row.ncr_no:
        return []
    ncrs = db.scalars(
        select(Nonconformity).where(Nonconformity.ncr_no == row.ncr_no, Nonconformity.deleted == 0)
    ).all()
    if not ncrs:
        return []
    return [
        {
            "key": "ncrs",
            "items": [
                {
                    "title": n.ncr_no,
                    "subtitle": n.severity or "",
                    "status": n.status,
                    "statusPrefix": "quality.ncr.status",
                    "link": f"/modelcenter/nonconformities?id={n.id}",
                }
                for n in ncrs
            ],
        }
    ]


def resolve_nonconformity(db: Session, ref_id: int) -> list[dict]:
    """NCR：关联 CAPA（`ncr_no` 双向，深链回 CAPA 台账）。"""
    from app.modules.quality.models import Capa, Nonconformity

    row = db.get(Nonconformity, ref_id)
    if not row or row.deleted or not row.ncr_no:
        return []
    capas = db.scalars(
        select(Capa).where(Capa.ncr_no == row.ncr_no, Capa.deleted == 0).order_by(Capa.id.desc())
    ).all()
    if not capas:
        return []
    return [
        {
            "key": "capas",
            "items": [
                {
                    "title": c.capa_no,
                    "status": c.status,
                    "statusPrefix": "quality.capa.status",
                    "link": f"/modelcenter/capas?id={c.id}",
                }
                for c in capas
            ],
        }
    ]


def resolve_inspection(db: Session, ref_id: int) -> list[dict]:
    """检验单：关联任务（0.62.0 软引用）+ 关联报告（report_id 软引用）。"""
    from app.modules.quality.models import Inspection
    from app.modules.report.models import Report

    row = db.get(Inspection, ref_id)
    if not row or row.deleted:
        return []
    groups = _resolve_task_link(db, row.task_id)
    if row.report_id:
        report = db.get(Report, row.report_id)
        if report and not report.deleted:
            groups.append(
                {
                    "key": "reports",
                    "items": [
                        {
                            "title": report.report_no or f"#{report.id}",
                            "status": report.status,
                            "statusPrefix": "report.report.status",
                        }
                    ],
                }
            )
    return groups


def _resolve_equipment_group(db: Session, equipment_no: str) -> list[dict]:
    """「维保/用能设备」分组（`equipment_no` 字符串软引用 → ast_equipment）。

    设备台账页是自定义抽屉页（无 `?id=` 深链），故只回显不带 link。
    """
    from app.modules.asset.equipment_models import Equipment

    if not equipment_no:
        return []
    eq = db.scalars(
        select(Equipment).where(Equipment.equipment_no == equipment_no, Equipment.deleted == 0)
    ).first()
    if not eq:
        return []
    return [
        {
            "key": "equipment",
            "items": [
                {
                    "title": eq.equipment_no,
                    "subtitle": eq.name or "",
                    "status": eq.status,
                    "statusPrefix": "asset.equipment.statusOptions",
                }
            ],
        }
    ]


def resolve_maint_order(db: Session, ref_id: int) -> list[dict]:
    """保养工单：维保设备（`equipment_no` 字符串软引用）。"""
    from app.modules.asset.maint_models import MaintOrder

    row = db.get(MaintOrder, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_equipment_group(db, row.equipment_no)


def resolve_energy_record(db: Session, ref_id: int) -> list[dict]:
    """能耗记录：用能设备（`equipment_no` 字符串软引用，0.81.0）。"""
    from app.modules.ehs.models import EnergyRecord

    row = db.get(EnergyRecord, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_equipment_group(db, row.equipment_no)


def resolve_turntable_job(db: Session, ref_id: int) -> list[dict]:
    """转台作业：所用平台（`plate_no` 软引用，深链回平台台账）。"""
    from app.modules.asset.maint_models import PlateLog, TurntableJob

    row = db.get(TurntableJob, ref_id)
    if not row or row.deleted or not row.plate_no:
        return []
    plate = db.scalars(
        select(PlateLog).where(PlateLog.plate_no == row.plate_no, PlateLog.deleted == 0)
    ).first()
    if not plate:
        return []
    return [
        {
            "key": "plates",
            "items": [
                {
                    "title": plate.plate_no,
                    "subtitle": plate.plate_name or "",
                    "status": plate.status,
                    "statusPrefix": "asset.plateLog.status",
                    "link": f"/asset-maint/plate-logs?id={plate.id}",
                }
            ],
        }
    ]


def resolve_plate_log(db: Session, ref_id: int) -> list[dict]:
    """平台台账：作业记录（反查 TurntableJob，最近 20 条）。"""
    from app.modules.asset.maint_models import PlateLog, TurntableJob

    row = db.get(PlateLog, ref_id)
    if not row or row.deleted or not row.plate_no:
        return []
    jobs = db.scalars(
        select(TurntableJob)
        .where(TurntableJob.plate_no == row.plate_no, TurntableJob.deleted == 0)
        .order_by(TurntableJob.id.desc())
        .limit(20)
    ).all()
    if not jobs:
        return []
    return [
        {
            "key": "jobs",
            "items": [
                {
                    "title": j.job_no,
                    "subtitle": str(j.job_date or ""),
                    "status": j.status,
                    "statusPrefix": "asset.turntableJob.status",
                    "link": f"/asset-maint/turntable-jobs?id={j.id}",
                }
                for j in jobs
            ],
        }
    ]


# ---------------- 第四批 resolver（0.82.0：计量） ----------------


def resolve_metrology_instrument(db: Session, ref_id: int) -> list[dict]:
    """计量器具：证书 / 计划 / 豁免 / 期间核查 / 不确定度（均 `instrument_id` 软引用）。

    证书 / 计划 / 核查页是自定义抽屉页（无 `?id=` 深链），故只回显不带 link。
    """
    from app.modules.asset.metrology_b1b_models import CheckRecord, UncertaintyRecord
    from app.modules.asset.metrology_models import (
        CalibrationCert,
        CalibrationExemption,
        CalibrationPlan,
        MetrologyInstrument,
    )

    row = db.get(MetrologyInstrument, ref_id)
    if not row or row.deleted:
        return []
    groups: list[dict] = []

    certs = db.scalars(
        select(CalibrationCert)
        .where(CalibrationCert.instrument_id == ref_id, CalibrationCert.deleted == 0)
        .order_by(CalibrationCert.id.desc())
    ).all()
    if certs:
        groups.append(
            {
                "key": "certs",
                "items": [
                    {
                        "title": f"{c.cert_no} · R{c.cert_version}" if c.cert_no else f"#{c.id}",
                        "subtitle": str(c.issue_date or ""),
                        "status": c.status,
                        "statusPrefix": "asset.calibration.status",
                    }
                    for c in certs
                ],
            }
        )

    plans = db.scalars(
        select(CalibrationPlan)
        .where(CalibrationPlan.instrument_id == ref_id, CalibrationPlan.deleted == 0)
        .order_by(CalibrationPlan.id.desc())
    ).all()
    if plans:
        groups.append(
            {
                "key": "plans",
                "items": [
                    {
                        "title": p.plan_no or f"#{p.id}",
                        "subtitle": str(p.plan_date or ""),
                        "status": p.status,
                        "statusPrefix": "asset.metrologyPlan.status",
                    }
                    for p in plans
                ],
            }
        )

    exemptions = db.scalars(
        select(CalibrationExemption)
        .where(CalibrationExemption.instrument_id == ref_id, CalibrationExemption.deleted == 0)
        .order_by(CalibrationExemption.id.desc())
    ).all()
    if exemptions:
        groups.append(
            {
                "key": "exemptions",
                "items": [
                    {
                        "title": e.exemption_no or f"#{e.id}",
                        "subtitle": f"{e.valid_from or ''} ~ {e.valid_to or ''}".strip(" ~"),
                    }
                    for e in exemptions
                ],
            }
        )

    checks = db.scalars(
        select(CheckRecord)
        .where(CheckRecord.instrument_id == ref_id, CheckRecord.deleted == 0)
        .order_by(CheckRecord.id.desc())
    ).all()
    if checks:
        groups.append(
            {
                "key": "checks",
                "items": [
                    {
                        "title": ck.check_no or f"#{ck.id}",
                        "subtitle": str(ck.check_date or ""),
                        "status": ck.status,
                        "statusPrefix": "asset.metrologyCheck.status",
                    }
                    for ck in checks
                ],
            }
        )

    uncertainties = db.scalars(
        select(UncertaintyRecord)
        .where(UncertaintyRecord.instrument_id == ref_id, UncertaintyRecord.deleted == 0)
        .order_by(UncertaintyRecord.id.desc())
    ).all()
    if uncertainties:
        groups.append(
            {
                "key": "uncertainty",
                "items": [
                    {
                        "title": u.record_no or f"#{u.id}",
                        "subtitle": u.parameter or "",
                        "status": u.status,
                        "statusPrefix": "asset.metrologyUncertainty.status",
                    }
                    for u in uncertainties
                ],
            }
        )
    return groups


def resolve_calibration_plan(db: Session, ref_id: int) -> list[dict]:
    """检定 / 校准计划：被校准器具（`instrument_id` 软引用）。"""
    from app.modules.asset.metrology_models import CalibrationPlan, MetrologyInstrument

    row = db.get(CalibrationPlan, ref_id)
    if not row or row.deleted or not row.instrument_id:
        return []
    inst = db.get(MetrologyInstrument, row.instrument_id)
    if not inst or inst.deleted:
        return []
    return [
        {
            "key": "instruments",
            "items": [
                {
                    "title": inst.instrument_no or f"#{inst.id}",
                    "subtitle": inst.instrument_name or "",
                    "status": inst.status,
                    "statusPrefix": "asset.metrologyInstrument.status",
                }
            ],
        }
    ]


def resolve_calibration_cert(db: Session, ref_id: int) -> list[dict]:
    """证书：所属器具（`instrument_id` 软引用，0.82.0）。"""
    from app.modules.asset.metrology_models import CalibrationCert, MetrologyInstrument

    row = db.get(CalibrationCert, ref_id)
    if not row or row.deleted or not row.instrument_id:
        return []
    inst = db.get(MetrologyInstrument, row.instrument_id)
    if not inst or inst.deleted:
        return []
    return [
        {
            "key": "instruments",
            "items": [
                {
                    "title": inst.instrument_no or f"#{inst.id}",
                    "subtitle": inst.instrument_name or "",
                    "status": inst.status,
                    "statusPrefix": "asset.metrologyInstrument.status",
                }
            ],
        }
    ]


def resolve_crm_batch(db: Session, ref_id: int) -> list[dict]:
    """标准物质批次：领用记录（`batch_id` 软引用）。"""
    from app.modules.asset.metrology_b1b_models import CrmBatch, CrmIssue

    row = db.get(CrmBatch, ref_id)
    if not row or row.deleted:
        return []
    issues = db.scalars(
        select(CrmIssue)
        .where(CrmIssue.batch_id == ref_id, CrmIssue.deleted == 0)
        .order_by(CrmIssue.id.desc())
    ).all()
    if not issues:
        return []
    return [
        {
            "key": "issues",
            "items": [
                {
                    "title": i.issue_no or f"#{i.id}",
                    "subtitle": f"{i.qty}{i.unit} · {i.used_by}".strip(" ·"),
                }
                for i in issues
            ],
        }
    ]


# ---------------- 第五批 resolver（0.83.0：数模关联） ----------------


def _resolve_source_asset_group(db: Session, asset_id: str) -> list[dict]:
    """刀路 / 扫描比对 → 所属数模资产（`asset_id` 资产码软引用，深链到最新版本行）。

    `das_asset_file` 无 is_latest 列（版本链靠 revision_no + parent_revision），
    按 id 倒序取最新（插入序 ≈ 版本序；revision_no 是字符串，R10 会排错序，不用它排）。
    """
    from app.modules.digitalasset.models import AssetFile

    if not asset_id:
        return []
    row = db.scalars(
        select(AssetFile)
        .where(AssetFile.asset_id == asset_id, AssetFile.deleted == 0)
        .order_by(AssetFile.id.desc())
    ).first()
    if not row:
        return []
    return [
        {
            "key": "assetFiles",
            "items": [
                {
                    "title": row.asset_id,
                    "subtitle": row.revision_no or "",
                    "status": row.status,
                    "statusPrefix": "digitalasset.assetFile.status",
                    "link": f"/modelcenter/asset-files?id={row.id}",
                }
            ],
        }
    ]


def resolve_cam_toolpath(db: Session, ref_id: int) -> list[dict]:
    """CAM 刀路：所属数模资产。"""
    from app.modules.digitalasset.models import CamToolpath

    row = db.get(CamToolpath, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_source_asset_group(db, row.asset_id)


def resolve_scan_check(db: Session, ref_id: int) -> list[dict]:
    """扫描比对：所属数模资产。"""
    from app.modules.digitalasset.models import ScanCheck

    row = db.get(ScanCheck, ref_id)
    if not row or row.deleted:
        return []
    return _resolve_source_asset_group(db, row.asset_id)


def register_default_resolvers() -> None:
    """各批 resolver 登记（由 `modelcenter/wiring.py::install()` 显式调用，幂等）。

    权限点 = 各域 list 权限（查看关联记录不需要额外权限）；后续批次按域继续登记
    （EHS / 计量 / 交付…），**未登记的台账页不显示关联区**。
    """
    register_related("das_asset_file", "digitalasset:assetFile:list", resolve_asset_file)
    register_related("mes_work_order", "mes:workOrder:list", resolve_work_order)
    register_related("mes_change_request", "mes:changeRequest:list", resolve_change_request)
    # 0.80.0 第二批：质量 / 资产运维
    register_related("qms_capa", "quality:capa:list", resolve_capa)
    register_related("qms_nonconformity", "quality:ncr:list", resolve_nonconformity)
    register_related("qms_inspection", "quality:inspection:list", resolve_inspection)
    register_related("ast_maint_order", "asset:maintOrder:list", resolve_maint_order)
    register_related("ast_turntable_job", "asset:turntableJob:list", resolve_turntable_job)
    register_related("ast_plate_log", "asset:plateLog:list", resolve_plate_log)
    # 0.81.0 第三批：EHS（能耗记录 → 用能设备）
    register_related("ehs_energy_record", "ehs:energy:list", resolve_energy_record)
    # 0.82.0 第四批：计量（器具五组关联 / 计划→器具 / 批次→领用）
    register_related(
        "ast_metrology_instrument", "asset:metrologyInstrument:list", resolve_metrology_instrument
    )
    register_related("ast_calibration_plan", "asset:metrologyPlan:list", resolve_calibration_plan)
    register_related("ast_calibration_cert", "asset:calibration:list", resolve_calibration_cert)
    register_related("ast_crm_batch", "asset:metrologyCrm:list", resolve_crm_batch)
    # 0.83.0 第五批：数模关联（刀路 / 扫描比对 → 所属数模资产）
    register_related("das_cam_toolpath", "digitalasset:toolpath:list", resolve_cam_toolpath)
    register_related("das_scan_check", "digitalasset:scan:list", resolve_scan_check)
