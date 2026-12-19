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


def register_default_resolvers() -> None:
    """首批 resolver 登记（由 `modelcenter/wiring.py::install()` 显式调用，幂等）。

    权限点 = 各域 list 权限（查看关联记录不需要额外权限）；后续批次按域继续登记
    （质量 / EHS / 资产运维 / 计量…），**未登记的台账页不显示关联区**。
    """
    register_related("das_asset_file", "digitalasset:assetFile:list", resolve_asset_file)
    register_related("mes_work_order", "mes:workOrder:list", resolve_work_order)
    register_related("mes_change_request", "mes:changeRequest:list", resolve_change_request)
