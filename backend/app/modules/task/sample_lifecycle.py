"""样品全生命周期属性与处置逻辑（F02，0.110.0）。

- 保留「样品管理（跨任务查询视图）」与「样车样件台账 `ast_prototype`」双入口，不强制合并（批复 3）。
- 五属性：`owner_type`（customer/company）、`storage_condition`、`retention_until`、
  `destructive_allowed`（0 未授权/1 已授权）与 `disposed_at`（**只能由处置动作写入**，已处置样品不可再编辑或出库）。
- 销毁处置复用 `ehs_destroy_record`（`mc_destroy_approve` 审批 + `witness_required` 见证人硬守卫）：
  支持先预填一张 `status='draft'` 的销毁单草稿（不自动提交审批），待销毁单走完审批与执行（`status='destroyed'`）后，
  再确认回填样品 `disposed_at` 与出库流水，**闭环由真实销毁执行状态驱动**。
- 破坏性试验授权核验按 B-20 分层：`sample.destructive_gate_enabled`（默认 false）关闭时须填确认说明并记审计；
  打开后未授权样品直接拒绝。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.ehs.models import DestroyRecord
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.settings import service as settings_svc
from app.modules.task.models import Task, TaskSample, TaskSampleFlow

OWNER_TYPES = {"customer", "company"}


def sample_ext_fields(s: TaskSample) -> dict:
    return {
        "ownerType": s.owner_type or "customer",
        "storageCondition": s.storage_condition or "",
        "retentionUntil": s.retention_until.isoformat() if s.retention_until else "",
        "destructiveAllowed": int(s.destructive_allowed or 0),
        "disposedAt": s.disposed_at.strftime("%Y-%m-%d %H:%M:%S") if s.disposed_at else "",
    }


def update_lifecycle_attrs(db: Session, s: TaskSample, data: dict[str, Any], user: User) -> TaskSample:
    if s.disposed_at is not None:
        raise BizException(R.TASK_INVALID_STATE, "样品已完成处置，不可再修改属性")
    if "ownerType" in data:
        ot = str(data.get("ownerType") or "customer")
        if ot not in OWNER_TYPES:
            raise BizException(R.GENERIC_PARAM, "样品权属只能是 customer（客户送样）或 company（公司自有）")
        s.owner_type = ot
    if "storageCondition" in data:
        s.storage_condition = str(data.get("storageCondition") or "")[:255]
    if "retentionUntil" in data:
        s.retention_until = (
            date.fromisoformat(str(data["retentionUntil"])[:10]) if data.get("retentionUntil") else None
        )
    if "destructiveAllowed" in data:
        s.destructive_allowed = 1 if data.get("destructiveAllowed") else 0
    s.update_by = user.id
    db.flush()
    return s


def assert_sample_not_disposed(s: TaskSample) -> None:
    if s.disposed_at is not None:
        raise BizException(R.TASK_INVALID_STATE, "样品已完成处置，不可再借出或出入库")


def dispose_sample(db: Session, s: TaskSample, data: dict[str, Any], user: User) -> dict[str, Any]:
    if s.disposed_at is not None:
        raise BizException(R.TASK_INVALID_STATE, "样品已处置过，请勿重复处置")
    mode = str(data.get("mode") or "").strip()
    note = str(data.get("note") or "").strip()
    if not note:
        raise BizException(R.GENERIC_PARAM, "样品处置必须填写处置说明/依据")

    if mode == "return":
        if s.in_stock != "in":
            raise BizException(R.TASK_INVALID_STATE, "样品当前不在库（可能已出库），不能直接办理退还客户")
        _mark_out_and_disposed(db, s, user, f"退还客户：{note}")
        return {"mode": "return", "sampleDisposed": True, "destroyDraft": None}

    if mode == "destroy":
        destroy_id = data.get("destroyId")
        if destroy_id:
            d = db.get(DestroyRecord, int(destroy_id))
            if d is None or d.deleted:
                raise BizException(R.GENERIC_NOT_FOUND, "指定的销毁单不存在")
            if d.status != "destroyed":
                raise BizException(
                    R.TASK_INVALID_STATE,
                    f"销毁单 {d.destroy_no} "
                        f"当前状态为 {d.status}，尚未完成销毁执行（须审批通过并"
                        "带见证人执行至 destroyed 后才可确认样品已销毁）",
                )
            _mark_out_and_disposed(db, s, user, f"按销毁单 {d.destroy_no} 销毁：{note}")
            return {"mode": "destroy", "sampleDisposed": True, "destroyDraft": None, "destroyNo": d.destroy_no}

        # 未给销毁单：预填生成一张 draft 销毁单草稿（不自动提交审批、不执行销毁）
        sample_no = (s.sample_no or f"SAMPLE-{s.id}")[:64]
        dr = DestroyRecord(
            destroy_no=next_unique_no(db, "destroy_record", DestroyRecord, "destroy_no"),
            object_type="task_sample",
            object_ref=sample_no,
            project_no="",
            reason=f"{note}（样品ID {s.id}，样品编号 {sample_no}）"[:2000],
            method="crush",
            qty=1,
            witness="",
            status="draft",
            remark="由样品处置预填生成，请走销毁审批与见证执行流程",
            create_by=user.id,
            update_by=user.id,
        )
        db.add(dr)
        db.flush()
        return {
            "mode": "destroy",
            "sampleDisposed": False,
            "destroyDraft": {"id": dr.id, "destroyNo": dr.destroy_no, "status": dr.status},
        }

    raise BizException(R.GENERIC_PARAM, "处置方式 mode 只能是 return（退还客户）或 destroy（报废销毁）")


def _mark_out_and_disposed(db: Session, s: TaskSample, user: User, remark: str) -> None:
    now = datetime.now()
    if s.in_stock == "in":
        db.add(
            TaskSampleFlow(
                sample_id=s.id,
                task_id=s.task_id,
                action="out",
                operator_id=user.id,
                operator_name=user.name or user.username or "",
                at=now,
                remark=remark[:255],
                create_by=user.id,
                update_by=user.id,
            )
        )
    s.in_stock = "out"
    s.disposed_at = now
    s.update_by = user.id
    db.flush()


def check_destructive_authorization(db: Session, s: TaskSample, note: str, user: User) -> dict[str, Any]:
    if s.disposed_at is not None:
        raise BizException(R.TASK_INVALID_STATE, "样品已完成处置，不能再进行破坏性试验")
    if int(s.destructive_allowed or 0) == 1:
        return {"allowed": True, "mode": "granted", "message": "样品已具备破坏性试验授权标记"}
    hard = settings_svc.flag(db, "sample.destructive_gate_enabled", False)
    if hard:
        raise BizException(R.TASK_INVALID_STATE, "样品未获破坏性试验授权（destructive_allowed=0），破坏性试验门禁拦截")
    if not (note or "").strip():
        raise BizException(
            R.GENERIC_PARAM, "样品未标记破坏性试验授权；在硬门禁开关未开启时，须填写客户授权依据/人工确认说明并记审计"
        )
    return {"allowed": True, "mode": "soft_confirm", "note": note.strip()[:400]}


def scan_sample_retention_due(db: Session) -> dict[str, int]:
    """留样临期/到期扫描（默认提前 15 天可配 `sample.retention_warn_days`）：生成事项提醒，不自动处置样品。"""
    from app.modules.opsitem import service as ops_svc

    warn_days = int(settings_svc.get_value(db, "sample.retention_warn_days") or 15)
    limit_day = date.today() + timedelta(days=warn_days)
    rows = list(
        db.scalars(
            select(TaskSample).where(
                TaskSample.deleted == 0,
                TaskSample.retention_until.is_not(None),
                TaskSample.retention_until <= limit_day,
                TaskSample.disposed_at.is_(None),
            )
        ).all()
    )
    t_ids = list({int(s.task_id) for s in rows})
    tasks = {int(t.id): t for t in db.scalars(select(Task).where(Task.id.in_(t_ids))).all()} if t_ids else {}
    for s in rows:
        days = (s.retention_until - date.today()).days if s.retention_until else 0
        t = tasks.get(int(s.task_id))
        ops_svc.ensure_item(
            db,
            item_type="sample_retention_due",
            dedupe_key=f"sample_retention:{s.id}:{s.retention_until.isoformat() if s.retention_until else ''}",
            title=f"样品留样{'已到期' if days < 0 else '临期'}：{s.sample_no or s.id} {s.name}",
            content=f"留样期限至 {s.retention_until}（剩余 {days} 天），权属 "
                f"{s.owner_type or 'customer'}，保存条件 {s.storage_condition or '未注明'}。"
                "请在样品管理页办理退还客户或关联销毁单处置。",
            biz_type="task_sample",
            biz_id=s.id,
            biz_no=s.sample_no or str(s.id),
            priority="high" if days < 0 else "normal",
            assignee_id=(t.owner_id if t else None),
            link="/task/samples",
        )
    return {"count": len(rows)}
