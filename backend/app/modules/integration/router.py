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

企微与邮件连接已接真实通道（`channels.py` / `executor.py`）：重试失败同样**先 `db.commit()` 留痕再 raise**；
后台队列由 `worker.py` 每分钟消费（`BIZSYS_DISABLE_INTG_WORKER=1` 可关）。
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
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.integration import executor as job_executor
from app.modules.integration.adapters import ADAPTERS
from app.modules.integration.channels import channel_capability
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.integration.schemas import JobIn, LinkIn
from app.modules.modelcenter.crud import assert_unique, bump
from app.modules.settings import service as settings_svc
from app.modules.settings.notify import send_email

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


def _link_out(row: IntgLink, db: Session | None = None) -> dict:
    cap = (
        channel_capability(db, row.link_key, row)
        if db is not None
        else {"adapterRegistered": False, "configReady": False, "usable": False, "reason": ""}
    )
    return {
        "configReady": cap["configReady"],
        "usable": cap["usable"],
        "unreadyReason": cap["reason"],
        "lastTestAt": _t(getattr(row, "last_test_at", None)),
        "lastTestResult": getattr(row, "last_test_result", "") or "",
        "id": row.id,
        "linkKey": row.link_key,
        "name": row.name or "",
        "system": row.system or "",
        "direction": row.direction,
        "endpoint": row.endpoint or "",
        "status": row.status,
        "adapterReady": cap["adapterRegistered"],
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
        "isStub": bool(getattr(row, "is_stub", 0)),
        "errorKind": getattr(row, "error_kind", "") or "",
        "nextRetryAt": _t(getattr(row, "next_retry_at", None)),
        "idempotencyKey": getattr(row, "idempotency_key", None),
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
    return {"items": [_link_out(r, db) for r in rows], "total": total, "page": page, "size": size}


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
    return _link_out(_load_link(db, lid), db)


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
        db,
        user_id=current.id,
        module="integration",
        action="integration_link_create",
        biz_type="intg_link",
        biz_id=row.id,
        detail={"linkKey": row.link_key, "system": row.system, "status": row.status},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _link_out(row, db)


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
        db,
        user_id=current.id,
        module="integration",
        action="integration_link_update",
        biz_type="intg_link",
        biz_id=row.id,
        detail={"linkKey": row.link_key, "status": row.status, "endpoint": row.endpoint},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _link_out(row, db)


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
        db,
        user_id=current.id,
        module="integration",
        action="integration_link_delete",
        biz_type="intg_link",
        biz_id=row.id,
        detail={"linkKey": row.link_key},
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
        db,
        user_id=current.id,
        module="integration",
        action="integration_job_create",
        biz_type="intg_job",
        biz_id=row.id,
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
    """手动重试一次：走真实通道执行器，成功落库回执；失败先 commit 留痕再抛错（保留原审计 action 名）。"""
    job = _load_job(db, jid)
    if job.status not in ("failed", "queued"):
        raise BizException(R.INTG_INVALID_STATE, f"状态 {job.status} 不允许重试")
    if int(job.attempt or 0) >= int(job.max_attempts or 0):
        raise BizException(R.INTG_INVALID_STATE, f"已达最大尝试次数 {job.max_attempts}")
    job.update_by = current.id
    try:
        result = job_executor.perform_job_sync(db, job)
    except BizException:
        audit(
            db,
            user_id=current.id,
            module="integration",
            action="integration_job_retry_failed",
            biz_type="intg_job",
            biz_id=job.id,
            detail={"linkKey": job.link_key, "attempt": job.attempt, "error": job.last_error},
            trace_id=getattr(request.state, "trace_id", ""),
        )
        db.commit()
        raise
    audit(
        db,
        user_id=current.id,
        module="integration",
        action="integration_job_retry",
        biz_type="intg_job",
        biz_id=job.id,
        detail={"linkKey": job.link_key, "attempt": job.attempt, "status": job.status, "result": result},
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
    if settings.env == "prod" and not settings_svc.flag(db, "integration.allow_stub_in_prod", False):
        raise BizException(
            R.INTG_INVALID_STATE, "生产环境默认禁用桩模拟执行（如需联调应急请显式开启 integration.allow_stub_in_prod）"
        )
    job.is_stub = 1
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
        db,
        user_id=current.id,
        module="integration",
        action="integration_job_stub",
        biz_type="intg_job",
        biz_id=job.id,
        detail={"linkKey": job.link_key, "bizNo": job.biz_no, "stub": True},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return _job_out(job)


@router.post("/links/{lid}/test")
def test_send_link(
    lid: int,
    body: dict,
    request: Request,
    current: User = Depends(require_perm("integration:link:edit")),
    db: Session = Depends(get_db),
):
    """受控验证：立即真实发送一条测试消息（不落 intg_job，结果直接回显并写入连接测试留痕列）。"""
    link = _load_link(db, lid)
    from datetime import datetime as _dt

    ok = False
    detail_txt = ""
    err_code = R.ADAPTER_NOT_CONFIGURED
    try:
        if link.link_key == "email":
            to_addr = str((body or {}).get("toEmail") or "").strip()
            if not to_addr and (body or {}).get("userId"):
                u = db.get(User, int((body or {})["userId"]))
                to_addr = (u.email or "") if u else ""
            if not to_addr:
                raise BizException(R.GENERIC_PARAM, "邮件通道测试必须提供 toEmail 收件邮箱")
            mode = send_email(
                db,
                to_addr,
                "bizSys 邮件集成通道测试",
                f"这是一封来自 bizSys 集成连接的测试邮件（操作人 {current.name or current.username}）。",
            )
            if mode != "real":
                raise BizException(R.ADAPTER_NOT_CONFIGURED, "SMTP 未配置真实投递通道（仅调试日志）")
            detail_txt = f"SMTP 测试邮件已发送至 {to_addr}"
        elif link.link_key == "wecom":
            from app.modules.settings import service as ss

            if not ss.wecom_ready(db):
                raise BizException(R.ADAPTER_NOT_CONFIGURED, "企微凭据未配置或未启用（请在系统设置维护 wecom.*）")
            uid = (body or {}).get("userId")
            if not uid:
                raise BizException(R.GENERIC_PARAM, "企微通道测试必须提供内部用户 userId（需已绑定 wecom_userid）")
            u = db.get(User, int(uid))
            if not u or not u.wecom_userid:
                raise BizException(R.GENERIC_PARAM, "该用户未绑定企微 userid（wecom_userid 为空）")
            _, corp_id, agent_id, secret = ss.wecom_creds(db)
            ADAPTERS["wecom"].send_message(
                u.wecom_userid,
                "bizSys 企业微信集成通道测试",
                corp_id=corp_id,
                secret=secret,
                agent_id=agent_id,
                description=f"测试人：{current.name or current.username}，连接 {link.link_key}",
            )
            detail_txt = f"企微测试消息已发送给用户 {u.name or u.username}"
        else:
            raise BizException(R.ADAPTER_NOT_CONFIGURED, f"连接「{link.link_key}」适配器尚未实现，无法测试发送")
        ok = True
    except BizException as exc:
        err_code = exc.code
        detail_txt = str(exc.message)[:450]
    except Exception as exc:  # noqa: BLE001
        err_code = R.GENERIC_SYSTEM
        detail_txt = f"测试发送异常：{type(exc).__name__}: {exc}"[:450]

    link.last_test_at = _dt.now()
    link.last_test_result = detail_txt
    audit(
        db,
        user_id=current.id,
        module="integration",
        action="integration_link_test",
        biz_type="intg_link",
        biz_id=link.id,
        detail={"linkKey": link.link_key, "ok": ok, "result": detail_txt},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    if not ok:
        raise BizException(err_code, detail_txt)
    return {"ok": True, "message": detail_txt, "lastTestAt": _t(link.last_test_at)}
