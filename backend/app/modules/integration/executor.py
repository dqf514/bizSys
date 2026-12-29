"""集成任务真实执行器与后台队列消费（G-07/G-08）。

- `perform_job_sync`：供手动「重试」调用 —— 失败落库留痕并 commit 后抛 BizException（保持既有 API 契约）。
- `run_queued_jobs`：供后台 worker 调度 —— 用短事务 `FOR UPDATE SKIP LOCKED` 抢占并立即提交置 running，
  随后在独立短 session 里执行外部 HTTP/SMTP（不占数据库行锁），按错误分类回写退避重试/失败/结果待核。
- 结果不明确（`ReadTimeout` 等请求已发出但响应超时）**不盲目自动重发**（防重复推送骚扰），标 `uncertain` 转人工核实。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import SessionLocal
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.integration.adapters import ADAPTERS
from app.modules.integration.channels import channel_capability
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.opsitem import service as ops_svc
from app.modules.settings import service as settings_svc
from app.modules.settings.notify import send_email

logger = logging.getLogger("bizsys.integration.executor")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ChannelError(Exception):
    """通道执行错误，kind 区分是否可自动重试。"""

    def __init__(self, kind: str, message: str, *, biz_code: int = R.ADAPTER_NOT_CONFIGURED):
        super().__init__(message)
        self.kind = kind  # network / config / param / external / uncertain
        self.message = message
        self.biz_code = biz_code


def _payload_dict(job: IntgJob) -> dict[str, Any]:
    raw = job.payload or "{}"
    if isinstance(raw, dict):
        return dict(raw)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        raise ChannelError("param", f"报文不是合法 JSON：{exc}") from exc


def execute_job_payload(db: Session, job: IntgJob) -> dict[str, Any]:
    """按连接键执行一次真实外部投递（纯执行不写任务状态，由调用方回写状态）。"""
    link = db.scalar(select(IntgLink).where(IntgLink.link_key == job.link_key, IntgLink.deleted == 0))
    cap = channel_capability(db, job.link_key, link)
    if not cap["adapterRegistered"]:
        raise ChannelError("config", f"未实现适配器的连接「{job.link_key}」（未接通）")
    if link is not None and link.direction == "inbound" and job.direction == "outbound":
        raise ChannelError("config", f"连接「{job.link_key}」仅允许入站方向，不能出站推送")

    data = _payload_dict(job)
    if job.link_key == "wecom":
        if not settings_svc.wecom_ready(db):
            raise ChannelError("config", "企微未启用或凭据未配置（sys_config wecom.*）")
        _, corp_id, agent_id, secret = settings_svc.wecom_creds(db)
        raw_uids = data.get("userIds") or ([data["userId"]] if data.get("userId") else [])
        try:
            uid_ints = [int(x) for x in raw_uids]
        except Exception as exc:  # noqa: BLE001
            raise ChannelError("param", "userIds 必须为系统用户 ID 列表") from exc
        if not uid_ints:
            raise ChannelError("param", "企微推送报文缺少 userIds/userId（业务收件人）")
        title = str(data.get("title") or data.get("content") or "bizSys 系统通知")[:120]
        description = str(data.get("description") or "")[:500]
        url = str(data.get("url") or "")
        if not url:
            # 默认跳转地址从系统配置回调/门户基址派生，绝不用 example.invalid 假地址
            base = (
                settings_svc.get_value(db, "wecom.callback_url") or settings_svc.get_value(db, "portal.base_url") or ""
            ).rstrip("/")
            if base.startswith("http"):
                url = base + (job.biz_type == "approval_todo" and "/approval" or "/workbench")

        adapter = ADAPTERS["wecom"]
        sent: list[int] = []
        skipped: list[int] = []
        errs: list[dict[str, Any]] = []
        last_net_err: ChannelError | None = None
        for uid in dict.fromkeys(uid_ints):
            u = db.get(User, uid)
            if not u or u.deleted or not u.wecom_userid:
                skipped.append(uid)
                continue
            try:
                adapter.send_message(
                    u.wecom_userid,
                    title,
                    corp_id=corp_id,
                    secret=secret,
                    agent_id=agent_id,
                    description=description,
                    url=url,
                )
                sent.append(uid)
            except httpx.HTTPError as exc:
                last_net_err = ChannelError("network", f"企微 HTTP 网络异常：{exc}", biz_code=R.GENERIC_SYSTEM)
                errs.append({"userId": uid, "error": str(exc)[:200]})
            except BizException as exc:
                # 外部 API 明确返回业务错误码
                errs.append({"userId": uid, "error": str(exc.message)[:200]})
        if not sent and errs:
            if last_net_err and len(errs) == len([x for x in uid_ints if x not in skipped]):
                raise last_net_err
            raise ChannelError("external", f"企微全部发送失败：{json.dumps(errs[:3], ensure_ascii=False)}")
        return {
            "channel": "wecom",
            "sent": sent,
            "skippedNoWecomId": skipped,
            "failed": errs,
            "partial": bool(errs or skipped),
        }

    if job.link_key == "email":
        raw_to = data.get("to") or ""
        to_list = [
            x.strip()
            for x in (raw_to if isinstance(raw_to, str) else ",".join(map(str, raw_to))).split(",")
            if x.strip()
        ]
        if not to_list:
            # 允许传内部用户 ID（userId / userIds）取邮箱
            uids = data.get("userIds") or ([data["userId"]] if data.get("userId") else [])
            for uid in uids:
                u = db.get(User, int(uid))
                if u and u.email and not u.deleted:
                    to_list.append(u.email)
        for addr in to_list:
            if not EMAIL_RE.match(addr):
                raise ChannelError("param", f"收件邮箱格式不合法：{addr}")
        if not to_list:
            raise ChannelError("param", "邮件推送缺少收件邮箱 to 或收件人 userIds")
        subject = str(data.get("subject") or data.get("title") or "bizSys 通知")[:200]
        body = str(data.get("body") or data.get("content") or data.get("description") or subject)
        try:
            mode = send_email(db, ",".join(to_list), subject, body)
        except BizException as exc:
            raise ChannelError("external", str(exc.message)[:300], biz_code=exc.code) from exc
        except smtplib_error_types() as exc:  # type: ignore[misc]
            raise ChannelError("network", f"SMTP 连接失败：{exc}", biz_code=R.GENERIC_SYSTEM) from exc
        except Exception as exc:  # noqa: BLE001 — 邮件库 OSError/SMTPException 统一识别
            if isinstance(exc, (OSError, TimeoutError)):
                raise ChannelError("network", f"SMTP 网络异常：{exc}", biz_code=R.GENERIC_SYSTEM) from exc
            raise ChannelError("external", f"邮件投递失败：{exc}") from exc
        if mode != "real":
            # 非生产调试通道只写日志，不算真实送达
            raise ChannelError("config", "SMTP 未配置，邮件仅走调试日志未真实投递")
        return {"channel": "smtp", "mode": "real", "to": to_list}

    raise ChannelError("config", f"未支持的连接「{job.link_key}」")


def smtplib_error_types():
    import smtplib

    return (smtplib.SMTPException, OSError, TimeoutError)


def perform_job_sync(db: Session, job: IntgJob) -> dict[str, Any]:
    """手动重试执行一次：成功返回结果 dict；失败落库 commit 后抛 BizException（兼容原 retry 契约）。"""
    job.status = "running"
    job.attempt = int(job.attempt or 0) + 1
    job.next_retry_at = None
    db.flush()
    try:
        result = execute_job_payload(db, job)
    except ChannelError as exc:
        _mark_failed_sync(db, job, exc.kind, exc.message)
        raise BizException(exc.biz_code, exc.message) from exc
    except BizException as exc:
        _mark_failed_sync(
            db, job, "config" if exc.code == R.ADAPTER_NOT_CONFIGURED else "external", str(exc.message), exc.code
        )
        raise
    except Exception as exc:  # noqa: BLE001 — 未知异常也必须落库留痕，绝不回滚 attempt/status
        msg = f"执行异常：{type(exc).__name__}: {exc}"[:500]
        _mark_failed_sync(db, job, "uncertain" if "timeout" in str(exc).lower() else "external", msg)
        raise BizException(R.GENERIC_SYSTEM, msg) from exc

    job.status = "done"
    job.last_error = ""
    job.result = json.dumps(result, ensure_ascii=False)
    job.finished_at = datetime.now()
    job.error_kind = ""
    job.version = (job.version or 0) + 1
    link = db.scalar(select(IntgLink).where(IntgLink.link_key == job.link_key, IntgLink.deleted == 0))
    if link is not None:
        link.last_sync_at = job.finished_at
    ops_svc.close_items(db, "intg_failed", f"job:{job.id}", resolution="重试推送成功", to_status="closed")
    db.flush()
    return result


def _mark_failed_sync(db: Session, job: IntgJob, kind: str, message: str, code: int | None = None) -> None:
    job.status = "failed"
    job.error_kind = kind
    job.last_error = message[:500]
    job.finished_at = datetime.now()
    job.next_retry_at = None


def backoff_minutes(db: Session) -> list[int]:
    raw = settings_svc.get_value(db, "integration.retry.backoff_minutes") or "2,10,30"
    out: list[int] = []
    for part in str(raw).replace("，", ",").split(","):
        try:
            v = int(part.strip())
            if v > 0:
                out.append(v)
        except ValueError:
            continue
    return out or [2, 10, 30]


def run_queued_jobs(limit: int = 20) -> dict[str, int]:
    """后台 worker 消费 queued 任务：短事务抢占 → 事务外执行 → 独立事务写回。"""
    now = datetime.now()
    claimed_ids: list[int] = []
    with SessionLocal() as s1:
        rows = list(
            s1.scalars(
                select(IntgJob)
                .where(
                    IntgJob.status == "queued",
                    (IntgJob.next_retry_at.is_(None)) | (IntgJob.next_retry_at <= now),
                )
                .order_by(IntgJob.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
        )
        for j in rows:
            j.status = "running"
            j.attempt = int(j.attempt or 0) + 1
            claimed_ids.append(j.id)
        s1.commit()

    done = failed = requeued = 0
    for jid in claimed_ids:
        with SessionLocal() as s2:
            try:
                job = s2.get(IntgJob, jid)
                if not job:
                    continue
                # 连接未启用时不外发，直接退回 queued 留待启用（不计失败次数退避 10 分钟）
                link = s2.scalar(select(IntgLink).where(IntgLink.link_key == job.link_key, IntgLink.deleted == 0))
                if link is None or link.status != "active":
                    job.status = "queued"
                    job.attempt = max(int(job.attempt or 1) - 1, 0)
                    job.next_retry_at = now + timedelta(minutes=10)
                    s2.commit()
                    requeued += 1
                    continue
                # 执行前重新确认通道凭据配置
                cap = channel_capability(s2, job.link_key, link)
                if not cap["usable"]:
                    job.status = "queued"
                    job.attempt = max(int(job.attempt or 1) - 1, 0)
                    job.next_retry_at = now + timedelta(minutes=10)
                    job.last_error = cap["reason"]
                    s2.commit()
                    requeued += 1
                    continue

                try:
                    result = execute_job_payload(s2, job)
                except httpx.ReadTimeout as exc:
                    _finish_async(
                        s2, job, "failed", "uncertain", f"读取响应超时（对端可能已收到，请先核实勿盲目重发）：{exc}"
                    )
                    failed += 1
                except ChannelError as exc:
                    if exc.kind == "network" and int(job.attempt or 0) < int(job.max_attempts or 3):
                        delays = backoff_minutes(s2)
                        mins = delays[min(max(int(job.attempt or 1) - 1, 0), len(delays) - 1)]
                        _finish_async(
                            s2, job, "queued", "network", exc.message, next_at=datetime.now() + timedelta(minutes=mins)
                        )
                        requeued += 1
                    else:
                        _finish_async(s2, job, "failed", exc.kind, exc.message)
                        failed += 1
                except Exception as exc:  # noqa: BLE001
                    _finish_async(s2, job, "failed", "uncertain", f"未分类异常（请核实结果后处理）：{exc}"[:500])
                    failed += 1
                else:
                    job.status = "done"
                    job.result = json.dumps(result, ensure_ascii=False)
                    job.last_error = ""
                    job.error_kind = ""
                    job.finished_at = datetime.now()
                    job.next_retry_at = None
                    job.version = (job.version or 0) + 1
                    if link is not None:
                        link.last_sync_at = job.finished_at
                    ops_svc.close_items(
                        s2, "intg_failed", f"job:{job.id}", resolution="自动队列投递成功", to_status="closed"
                    )
                    s2.commit()
                    done += 1
            except Exception:  # noqa: BLE001
                s2.rollback()
                logger.exception("后台集成任务执行异常 job=%s", jid)
                failed += 1
    return {"done": done, "failed": failed, "requeued": requeued}


def _finish_async(
    db: Session, job: IntgJob, status: str, kind: str, message: str, next_at: datetime | None = None
) -> None:
    job.status = status
    job.error_kind = kind
    job.last_error = message[:500]
    job.finished_at = datetime.now() if status == "failed" else None
    job.next_retry_at = next_at
    job.version = (job.version or 0) + 1
    if status == "failed":
        ops_svc.ensure_item(
            db,
            item_type="intg_failed",
            dedupe_key=f"job:{job.id}",
            title=f"外部集成投递失败（{job.link_key}）：{job.biz_type}/{job.biz_no}",
            content=message[:500],
            biz_type="intg_job",
            biz_id=job.id,
            biz_no=str(job.id),
            priority="high" if kind in ("uncertain", "network") else "normal",
            link="/modelcenter/jobs",
            notify=False,
        )
    db.commit()
