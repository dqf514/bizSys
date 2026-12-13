"""集成适配路由（模型中心 0.38.0，prefix `/integration`）。

本域**不加 `service.py`**（沿用 `crm` / `integration` 的既有例外口径）：连接配置与执行任务
都是「配置 + 留痕」，没有值得单独抽层的业务规则；状态改写只有重试 / 桩执行两处，显式写在
这里比绕一层 service 更好读。

端点：

- 连接 `GET /integration/links` · `GET /integration/links/counts` · `GET /integration/links/{lid}` ·
  `POST /integration/links` · `PUT /integration/links/{lid}` · `DELETE /integration/links/{lid}`
- 任务 `GET /integration/jobs` · `GET /integration/jobs/counts` · `GET /integration/jobs/{jid}` ·
  `POST /integration/jobs` · `POST /integration/jobs/{jid}/retry` · `POST /integration/jobs/{jid}/stub`

**任务不提供删除端点**：它是对外推送的执行留痕，失败原因本身就是要留的东西。
**`/links/counts` 与 `/jobs/counts` 必须声明在 `/{id}` 之前**（FastAPI 按声明顺序匹配）。

本期不真实对接（见 `integration/__init__.py`）：适配器 `enabled=False`、种子连接默认
`disabled`，所以**重试必然失败**——但失败必须落库留痕（`status=failed` + `last_error`），
因此走「先 `db.commit()` 再 raise」，与访客域拒绝放行同口径。
"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.integration.adapters import ADAPTERS
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.integration.schemas import JobIn, LinkIn
from app.modules.modelcenter.crud import assert_unique, bump

router = APIRouter(prefix="/integration", tags=["集成适配"], route_class=EnvelopeRoute)

#: 连接方向 / 状态 / 任务执行态的合法取值（**英文码**，中文标签在前端 i18n）
DIRECTIONS = ("inbound", "outbound", "bidirectional")
LINK_STATUSES = ("active", "disabled")
JOB_STATUSES = ("queued", "running", "done", "failed")


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _load_link(db: Session, lid: int) -> IntgLink:
    row = db.get(IntgLink, lid)
    if not row or row.deleted:
        raise BizException(R.INTG_NOT_FOUND, "集成连接不存在或已删除")
    return row


def _load_job(db: Session, jid: int) -> IntgJob:
    row = db.get(IntgJob, jid)
    if not row or row.deleted:
        raise BizException(R.INTG_NOT_FOUND, "集成任务不存在或已删除")
    return row


def _link_out(row: IntgLink) -> dict:
    return {
        "id": row.id,
        "linkKey": row.link_key,
        "name": row.name or "",
        "system": row.system or "",
        "direction": row.direction,
        "endpoint": row.endpoint or "",
        "status": row.status,
        "adapterReady": bool(ADAPTERS.get(row.link_key) and ADAPTERS[row.link_key].enabled),
        "lastSyncAt": _t(row.last_sync_at),
        "remark": row.remark or "",
        "version": row.version,
        "createTime": _t(row.create_time),
        "updateTime": _t(row.update_time),
    }


def _job_out(row: IntgJob) -> dict:
    return {
        "id": row.id,
        "linkKey": row.link_key,
        "direction": row.direction,
        "bizType": row.biz_type or "",
        "bizNo": row.biz_no or "",
        "payload": row.payload or "",
        "status": row.status,
        "attempt": int(row.attempt or 0),
        "maxAttempts": int(row.max_attempts or 0),
        "lastError": row.last_error or "",
        "result": row.result or "",
        "requestedBy": row.requested_by or "",
        "finishedAt": _t(row.finished_at),
        "createTime": _t(row.create_time),
        "updateTime": _t(row.update_time),
    }


# ---------------- 连接配置 ----------------


@router.get("/links")
def list_links(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("integration:link:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(IntgLink),
        IntgLink,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["link_key", "name", "system", "endpoint"],
        filter_cols={"status", "system", "direction"},
        range_cols={"create_time", "last_sync_at"},
        sort_cols={"id", "link_key", "system", "status", "create_time", "update_time"},
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [_link_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/links/counts")
def link_counts(
    user: User = Depends(require_perm("integration:link:list")),
    db: Session = Depends(get_db),
):
    """状态页签计数（`all` 永远在最左）。"""
    rows = db.execute(
        select(IntgLink.status, func.count()).where(IntgLink.deleted == 0).group_by(IntgLink.status)
    ).all()
    counts = {status: cnt for status, cnt in rows}
    out = {"all": sum(counts.values())}
    for state in LINK_STATUSES:
        out[state] = counts.get(state, 0)
    return out


@router.get("/links/{lid}")
def get_link(
    lid: int,
    user: User = Depends(require_perm("integration:link:list")),
    db: Session = Depends(get_db),
):
    return _link_out(_load_link(db, lid))


@router.post("/links", status_code=201)
def create_link(
    body: LinkIn,
    request: Request,
    current: User = Depends(require_perm("integration:link:create")),
    db: Session = Depends(get_db),
):
    if body.direction not in DIRECTIONS:
        raise BizException(R.INTG_INVALID_STATE, f"方向 {body.direction} 不合法")
    if body.status not in LINK_STATUSES:
        raise BizException(R.INTG_INVALID_STATE, f"状态 {body.status} 不合法")
    assert_unique(db, IntgLink, "link_key", body.link_key, code=R.INTG_INVALID_STATE, label="连接键")
    row = IntgLink(
        link_key=body.link_key,
        name=body.name,
        system=body.system,
        direction=body.direction,
        endpoint=body.endpoint,
        status=body.status,
        remark=body.remark,
        create_by=current.id,
        update_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="integration", action="integration_link_create",
        biz_type="intg_link", biz_id=row.id,
        detail={"linkKey": row.link_key, "system": row.system, "status": row.status},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _link_out(row)


@router.put("/links/{lid}")
def update_link(
    lid: int,
    body: LinkIn,
    request: Request,
    current: User = Depends(require_perm("integration:link:edit")),
    db: Session = Depends(get_db),
):
    """编辑连接配置。`link_key` 是任务表里的软引用键，**不允许改**（改了历史任务就指向不存在的连接）。"""
    row = _load_link(db, lid)
    if body.version is not None and body.version != row.version:
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK)
    if body.link_key != row.link_key:
        raise BizException(R.INTG_INVALID_STATE, "连接键不允许修改")
    if body.direction not in DIRECTIONS:
        raise BizException(R.INTG_INVALID_STATE, f"方向 {body.direction} 不合法")
    if body.status not in LINK_STATUSES:
        raise BizException(R.INTG_INVALID_STATE, f"状态 {body.status} 不合法")
    row.name = body.name
    row.system = body.system
    row.direction = body.direction
    row.endpoint = body.endpoint
    row.status = body.status
    row.remark = body.remark
    row.update_by = current.id
    bump(db, row)
    audit(
        db, user_id=current.id, module="integration", action="integration_link_update",
        biz_type="intg_link", biz_id=row.id,
        detail={"linkKey": row.link_key, "status": row.status, "endpoint": row.endpoint},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _link_out(row)


@router.delete("/links/{lid}")
def delete_link(
    lid: int,
    request: Request,
    current: User = Depends(require_perm("integration:link:delete")),
    db: Session = Depends(get_db),
):
    """删除连接配置（进回收站）。历史任务仍保留、仍指向该 `link_key`，不级联删除。"""
    row = _load_link(db, lid)
    recycle.soft_delete(db, IntgLink, row, user=current, module="integration", resource="IntgLink")
    audit(
        db, user_id=current.id, module="integration", action="integration_link_delete",
        biz_type="intg_link", biz_id=row.id, detail={"linkKey": row.link_key},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": lid, "deleted": True}


# ---------------- 执行任务 ----------------


@router.get("/jobs")
def list_jobs(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("integration:job:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(IntgJob),
        IntgJob,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["link_key", "biz_type", "biz_no", "requested_by", "last_error"],
        filter_cols={"status", "link_key", "biz_type", "direction"},
        range_cols={"create_time", "finished_at"},
        sort_cols={"id", "status", "attempt", "create_time", "finished_at"},
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [_job_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/jobs/counts")
def job_counts(
    user: User = Depends(require_perm("integration:job:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(IntgJob.status, func.count()).where(IntgJob.deleted == 0).group_by(IntgJob.status)).all()
    counts = {status: cnt for status, cnt in rows}
    out = {"all": sum(counts.values())}
    for state in JOB_STATUSES:
        out[state] = counts.get(state, 0)
    return out


@router.get("/jobs/{jid}")
def get_job(
    jid: int,
    user: User = Depends(require_perm("integration:job:list")),
    db: Session = Depends(get_db),
):
    return _job_out(_load_job(db, jid))


@router.post("/jobs", status_code=201)
def create_job(
    body: JobIn,
    request: Request,
    current: User = Depends(require_perm("integration:job:create")),
    db: Session = Depends(get_db),
):
    """登记一次推送任务（`queued`）。**不立即执行** —— 执行只在重试端点里发生。"""
    if body.direction not in DIRECTIONS:
        raise BizException(R.INTG_INVALID_STATE, f"方向 {body.direction} 不合法")
    row = IntgJob(
        link_key=body.link_key,
        direction=body.direction,
        biz_type=body.biz_type,
        biz_no=body.biz_no,
        payload=body.payload,
        status="queued",
        attempt=0,
        max_attempts=max(int(body.max_attempts or 0), 1),
        requested_by=current.username or "",
        create_by=current.id,
        update_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(
        db, user_id=current.id, module="integration", action="integration_job_create",
        biz_type="intg_job", biz_id=row.id,
        detail={"linkKey": row.link_key, "bizType": row.biz_type, "bizNo": row.biz_no},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _job_out(row)


def _run_job(db: Session, job: IntgJob) -> dict:
    """真正执行一次推送（**本期必然失败**：适配器全部 `enabled=False`）。

    真实对接时在这里按 `link_key` 分派到适配器的具体方法（`WecomAdapter.send_message` /
    `WtcsAdapter.push_task` …），业务侧签名不变（ADR-0001 可替换适配层）。
    """
    adapter = ADAPTERS.get(job.link_key)
    if adapter is None:
        raise BizException(R.ADAPTER_NOT_CONFIGURED, f"未登记的连接「{job.link_key}」")
    if not adapter.enabled:
        raise BizException(R.ADAPTER_NOT_CONFIGURED, f"{adapter.name} 未配置/未启用（预留接口）")
    link = db.scalar(select(IntgLink).where(IntgLink.link_key == job.link_key, IntgLink.deleted == 0))
    if link is None or link.status != "active":
        raise BizException(R.ADAPTER_NOT_CONFIGURED, f"连接「{job.link_key}」未启用")
    # —— 真实对接的落点：按 link_key 分派，返回对端回执 dict ——
    return {}


@router.post("/jobs/{jid}/retry")
def retry_job(
    jid: int,
    request: Request,
    current: User = Depends(require_perm("integration:job:retry")),
    db: Session = Depends(get_db),
):
    """重试一次推送：仅 `failed` / `queued` 且未超最大尝试次数。

    失败**必须留痕**：先 `db.commit()` 再 raise，否则事务回滚会把「为什么失败」一起丢掉
    （与访客域拒绝放行同口径）。
    """
    job = _load_job(db, jid)
    if job.status not in ("failed", "queued"):
        raise BizException(R.INTG_INVALID_STATE, f"状态 {job.status} 不允许重试")
    if int(job.attempt or 0) >= int(job.max_attempts or 0):
        raise BizException(R.INTG_INVALID_STATE, f"已达最大尝试次数 {job.max_attempts}")
    job.status = "running"
    job.attempt = int(job.attempt or 0) + 1
    job.update_by = current.id
    db.flush()
    try:
        result = _run_job(db, job)
    except BizException as exc:
        job.status = "failed"
        job.last_error = str(getattr(exc, "message", exc))[:500]
        job.finished_at = datetime.now()
        audit(
            db, user_id=current.id, module="integration", action="integration_job_retry_failed",
            biz_type="intg_job", biz_id=job.id,
            detail={"linkKey": job.link_key, "attempt": job.attempt, "error": job.last_error},
            trace_id=getattr(request.state, "trace_id", ""),
        )
        db.commit()
        raise
    job.status = "done"
    job.last_error = ""
    job.result = json.dumps(result, ensure_ascii=False)
    job.finished_at = datetime.now()
    bump(db, job)
    audit(
        db, user_id=current.id, module="integration", action="integration_job_retry",
        biz_type="intg_job", biz_id=job.id,
        detail={"linkKey": job.link_key, "attempt": job.attempt, "status": job.status},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _job_out(job)


@router.post("/jobs/{jid}/stub")
def stub_job(
    jid: int,
    request: Request,
    current: User = Depends(require_perm("integration:job:stub")),
    db: Session = Depends(get_db),
):
    """桩执行：把任务**显式**标成 `done`，结果里带 `{"stub": true}`。

    这是给「本期不真实对接」留的人工出口（联调期需要走通下游流程时用），
    **假成功可查**：任务结果里永远留着 `stub=true`，不会与真实回执混在一起。
    """
    job = _load_job(db, jid)
    if job.status == "done" and (job.result or "").find('"stub": true') >= 0:
        raise BizException(R.INTG_INVALID_STATE, "该任务已是桩执行结果，无需重复标记")
    job.status = "done"
    job.result = json.dumps(
        {
            "stub": True,
            "note": "人工桩执行（本期不真实对接）",
            "operator": current.username or "",
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        ensure_ascii=False,
    )
    job.last_error = ""
    job.finished_at = datetime.now()
    job.update_by = current.id
    bump(db, job)
    audit(
        db, user_id=current.id, module="integration", action="integration_job_stub",
        biz_type="intg_job", biz_id=job.id,
        detail={"linkKey": job.link_key, "bizNo": job.biz_no, "stub": True},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _job_out(job)
