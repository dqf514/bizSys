"""模型中心平台层路由（prefix `/modelcenter`）。

0.34.0 只有 `GET /modelcenter/ping`（仅登录）；**0.39.0 补齐 BI / 看板 / 数据质量 / 调度扫描**：

| 端点 | 权限 | 说明 |
| --- | --- | --- |
| `GET /modelcenter/ping` | 仅登录 | 平台自检（状态机 / 词表是否装配） |
| `GET /modelcenter/flows` | 仅登录 | 已注册状态机清单（诊断用，不含业务数据） |
| `GET /modelcenter/bi/summary` | `modelcenter:bi:view` | 全站 KPI 总览 |
| `GET /modelcenter/bi/cost` | `modelcenter:bi:view` | 项目成本归集看板 |
| `POST /modelcenter/bi/cost/recalc` | `project:cost:recalc` | 幂等重算成本归集行 |
| `GET /modelcenter/views/project-lifecycle` | `modelcenter:view:lifecycle` | 项目全生命周期 |
| `GET /modelcenter/views/quality` | `modelcenter:view:quality` | 质量体系 |
| `GET /modelcenter/views/resource-cost` | `modelcenter:view:resourceCost` | 资源与成本 |
| `GET /modelcenter/qc/summary` | `modelcenter:qc:view` | 数据质量总览 |
| `GET /modelcenter/qc/orphans` | `modelcenter:qc:view` | 悬空软引用（**只读诊断，不清洗**） |
| `GET /modelcenter/qc/duplicates` | `modelcenter:qc:view` | 同键多行（**只读诊断，不合并**） |
| `GET /modelcenter/qc/scan-log` | `modelcenter:qc:view` | 扫描发现留痕列表（**只追加，无改删端点**） |
| `POST /modelcenter/qc/scan` | `modelcenter:qc:scan` | 手动触发一次扫描 |

本 router **没有任何 `/{id}` 路径参数**，所以不存在「静态路径被路径参数吃掉」的顺序坑；
其它域新增 `/{id}` 端点时仍须把 `/counts` `/summary` 声明在前面。

`mc_scan_log` 是 `AppendOnlyModel`（无 `deleted` / `version` / `update_*`）——
这里**刻意不提供** PUT / PATCH / DELETE。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.deps import SUPER_ROLE, get_current_user, require_perm, user_perms, user_roles
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.modelcenter import bi, qc, refs, related, scan, service
from app.modules.modelcenter import schemas as S
from app.modules.modelcenter.models import ScanLog

router = APIRouter(prefix="/modelcenter", tags=["modelcenter"], route_class=EnvelopeRoute)


@router.get("/ref-options")
def ref_options(
    ref: str = Query("", description="refs.KINDS 里的引用类型码"),
    q: str = Query("", description="关键词（编码或名称）"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """通用引用候选（LedgerPage `ref_select` 远程下拉）。

    仅需登录：候选值本就是各业务列表里已可见的编码 + 名称，不额外暴露敏感字段；
    按引用类型自身 `blocked` / `where` 过滤，保证「能选到的都能写进去」。
    """
    return {"items": refs.options(db, ref, q)}


@router.get("/related")
def get_related(
    kind: str = Query("", max_length=64, description="台账资源码（related.register_related 登记的 kind）"),
    id: int = Query(0, ge=1, description="台账行 id"),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """台账关联记录（0.78.0，列表查看统一 · 后续改造④）。

    各域经 `related.register_related(kind, perm, resolver)` 登记；**未登记的 kind 返回
    `registered=false`**（前端不渲染关联区）。权限按登记校验（通常 = 该域 list 权限，
    超管绕过）；resolver 失败降级为空列表，不拖垮主详情。
    """
    perm = related.related_perm(kind)
    if perm is None or not id:
        return {"registered": False, "groups": []}
    if SUPER_ROLE not in user_roles(current, db) and perm not in user_perms(current, db):
        raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{perm}", http_status=403)
    return {"registered": True, "groups": related.resolve_related(db, kind, id)}


@router.get("/ping")
def ping(current: Any = Depends(get_current_user)) -> dict:
    """平台自检（仅登录）。"""
    return service.ping()


@router.get("/flows")
def list_flows(current: Any = Depends(get_current_user)) -> dict:
    """已注册状态机清单（诊断用，仅登录）。"""
    return {"items": service.flows_out()}


# ---------------- BI ----------------


@router.get("/bi/summary")
def bi_summary(
    current: User = Depends(require_perm("modelcenter:bi:view")),
    db: Session = Depends(get_db),
) -> dict:
    """全站 KPI 总览（项目 / 工单 / 质量 / 资产 / 交付 / 成本 / 扫描）。"""
    return bi.summary(db)


@router.get("/bi/cost")
def bi_cost(
    projectId: int | None = Query(None, description="只看某个项目（不传 = 全部）"),
    current: User = Depends(require_perm("modelcenter:bi:view")),
    db: Session = Depends(get_db),
) -> dict:
    """项目成本归集看板（逐项目复用 `project/service.py::cost_summary`）。"""
    return bi.cost(db, project_id=projectId)


@router.post("/bi/cost/recalc")
def bi_cost_recalc(
    request: Request,
    body: S.RecalcIn | None = Body(None),
    current: User = Depends(require_perm("project:cost:recalc")),
    db: Session = Depends(get_db),
) -> dict:
    """幂等重算成本归集行（工单完工占位行 / 外协验收行 / 已批准报价基线）。"""
    payload = body or S.RecalcIn()
    result = bi.recalc_cost(db, project_id=payload.project_id)
    audit(
        db,
        user_id=current.id,
        module="modelcenter",
        action="mc_cost_recalc",
        biz_type="prj_cost_ledger",
        detail={
            "projectId": payload.project_id,
            "created": result["created"],
            "updated": result["updated"],
            "skipped": result["skipped"],
        },
        user_agent=request.headers.get("user-agent", ""),
        ip=client_ip(request),
    )
    db.commit()
    return result


# ---------------- 视图 ----------------


@router.get("/views/project-lifecycle")
def view_project_lifecycle(
    projectId: int | None = Query(None, description="只看某个项目（不传 = 全部）"),
    limit: int = Query(200, ge=1, le=500),
    current: User = Depends(require_perm("modelcenter:view:lifecycle")),
    db: Session = Depends(get_db),
) -> dict:
    """项目全生命周期：WBS 进度 / 评审闭环 / 成本基线 vs 实际 / 发运 / 结项 / 门禁。"""
    return bi.project_lifecycle(db, project_id=projectId, limit=limit)


@router.get("/views/quality")
def view_quality(
    current: User = Depends(require_perm("modelcenter:view:quality")),
    db: Session = Depends(get_db),
) -> dict:
    """质量体系看板：检验合格率、NCR 分布、CAPA 逾期、内审发现、KPI、受控文件。"""
    return bi.quality_view(db)


@router.get("/views/resource-cost")
def view_resource_cost(
    current: User = Depends(require_perm("modelcenter:view:resourceCost")),
    db: Session = Depends(get_db),
) -> dict:
    """资源与成本看板：成本按类型 / 来源 + 保养成本 + 转台工时 + 能耗。"""
    return bi.resource_cost(db)


# ---------------- 数据质量 ----------------


@router.get("/qc/summary")
def qc_summary(
    current: User = Depends(require_perm("modelcenter:qc:view")),
    db: Session = Depends(get_db),
) -> dict:
    """数据质量总览：扫描留痕累计 + 当前风险 + 悬空引用 / 重复行计数。"""
    return qc.summary(db)


@router.get("/qc/orphans")
def qc_orphans(
    code: str = Query("", description="只看某一条检查（空 = 全部）"),
    limit: int = Query(200, ge=1, le=500),
    current: User = Depends(require_perm("modelcenter:qc:view")),
    db: Session = Depends(get_db),
) -> dict:
    """悬空软引用样本（**只读诊断，不清洗** —— 置空可能等于放宽权限）。"""
    return qc.orphans(db, code=code, limit=limit)


@router.get("/qc/duplicates")
def qc_duplicates(
    code: str = Query("", description="只看某一条检查（空 = 全部）"),
    limit: int = Query(200, ge=1, le=500),
    current: User = Depends(require_perm("modelcenter:qc:view")),
    db: Session = Depends(get_db),
) -> dict:
    """同键多行分组（**只读诊断，不合并、不删除**）。"""
    return qc.duplicates(db, code=code, limit=limit)


@router.get("/qc/scan-log")
def qc_scan_log(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("modelcenter:qc:view")),
    db: Session = Depends(get_db),
) -> dict:
    """扫描发现留痕（`mc_scan_log`，**只追加**：本表没有任何改删端点）。"""
    stmt, total = apply_list_filters(
        select(ScanLog),
        ScanLog,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["ref_no", "title", "detail"],
        filter_cols={"kind", "severity", "ref_table", "ref_no"},
        range_cols={"due_date", "scan_date", "create_time"},
        sort_cols={"id", "kind", "due_date", "scan_date", "severity", "create_time"},
        # `ScanLog` 是 AppendOnlyModel（无 update_time），默认排序必须显式给
        default_sort=("scan_date", "desc"),
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [scan.scan_log_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.post("/qc/scan")
def qc_scan(
    request: Request,
    body: S.ScanIn | None = Body(None),
    current: User = Depends(require_perm("modelcenter:qc:scan")),
    db: Session = Depends(get_db),
) -> dict:
    """手动触发一次扫描（幂等：同一 `(kind, ref_no, due_date)` 不会写两行）。"""
    payload = body or S.ScanIn()
    result = scan.run_scan(db, kinds=tuple(payload.kinds) if payload.kinds else None)
    audit(
        db,
        user_id=current.id,
        module="modelcenter",
        action="mc_scan_run",
        biz_type="mc_scan_log",
        detail={
            "scanDate": result["scanDate"],
            "kinds": result["kinds"],
            "created": result["created"],
            "skipped": result["skipped"],
            "notified": result["notified"],
        },
        user_agent=request.headers.get("user-agent", ""),
        ip=client_ip(request),
    )
    db.commit()
    return result
