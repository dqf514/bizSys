"""委托—分包协同服务（P4-D / F11，0.108.0）。

边界与合规口径：
- 分包任务本质是带 `subcontract_supplier_id` 的特殊任务（`task_task` 扩展列承载，不建第五套单据表），
  分包专属子状态（`client_consent_status` / `subcontract_result_status`）与任务主状态机 `status` 完全隔离。
- **委托人书面同意凭证**：统一附件 `sys_attachment`（`domain='subcontract_consent'`，`owner_type='task'`，
  `owner_id=任务 id`，`category='client_consent'`）；确认状态变更写 `strict=True` 审计。
- **B-20 分层门禁**：
  - 分包方确认（`confirm`）：默认开关 `subcontract.consent_gate_enabled=false` —— 有缺项时须填转人工确认说明
    并写严格审计放行；开关打开后缺项一律报 `60026` 硬阻断（不设普通豁免，对齐 v7「原则上不设例外」）。
  - 能力范围：开关 `subcontract.scope_strict` 打开时硬比对供应商有效证书的 `scope_items`/`scope_text` 覆盖；
    未开启时允许勾选 `scope_confirmed` 人工核对确认并留痕。
  - 报告签章门禁：`subcontract.sign_gate_enabled`（默认 false）打开后，含分包的报告签章前必须满足所有分包任务
    已取有效同意凭证且分包结果已验收（`accepted`），否则报 `61005`。
- 样品外发只写样品流水 `task_sample_flow`（`action='out'`）与样品在库标志，**不写物料库存账 `ast_ledger`**。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.crm.models import Customer
from app.modules.task.models import Task, TaskItem, TaskSample, TaskSampleFlow

CONSENT_DOMAIN = "subcontract_consent"
CONSENT_CATEGORY = "client_consent"
CONSENT_STATUSES = ("pending", "consented", "rejected", "not_required")


def get_task_or_404(db: Session, tid: int) -> Task:
    t = db.get(Task, tid)
    if t is None or t.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "任务不存在或已删除")
    return t


def _supplier_of(db: Session, t: Task) -> Customer | None:
    if t.subcontract_supplier_id:
        return db.get(Customer, t.subcontract_supplier_id)
    return None


def consent_attachments(db: Session, task_id: int) -> list[Any]:
    return [a for a in att.list_of(db, CONSENT_DOMAIN, owner_type="task", owner_id=task_id) if not a.deleted]


def has_consent_proof(db: Session, task_id: int) -> bool:
    return any((a.category or "") == CONSENT_CATEGORY for a in consent_attachments(db, task_id))


def supplier_gate_ok(c: Customer | None) -> tuple[bool, str]:
    if c is None or c.deleted or c.partner_type not in ("supplier", "both"):
        return False, "分包方未选择或不是有效的供应商往来单位"
    coop = c.cooperation_status or "active"
    if (c.admit_status or "") != "qualified" or coop != "active":
        return False, f"分包方「{c.name}」不是合格启用状态（准入={c.admit_status or '未准入'}，合作={coop}）"
    return True, ""


def task_scope_keywords(db: Session, t: Task) -> list[str]:
    kws: list[str] = []
    for it in db.scalars(select(TaskItem).where(TaskItem.task_id == t.id, TaskItem.deleted == 0)).all():
        for attr in ("std", "item_name", "name"):
            v = str(getattr(it, attr, "") or "").strip()
            if v and v not in kws:
                kws.append(v[:80])
    if not kws and t.task_name:
        kws.append(t.task_name[:80])
    return kws[:20]


def check_scope_coverage(db: Session, t: Task) -> tuple[bool, dict[str, Any]]:
    from app.modules.crm.supplier_service import capability_covers
    from app.modules.settings import service as settings_svc

    kws = task_scope_keywords(db, t)
    strict = settings_svc.flag(db, "subcontract.scope_strict", False)
    if t.subcontract_supplier_id:
        cov = capability_covers(db, t.subcontract_supplier_id, kws)
    else:
        cov = {"matched": [], "unmatched": kws, "checkedCerts": 0}
    manual_ok = bool(t.subcontract_scope_confirmed)
    ok = (not strict and manual_ok) or (not cov["unmatched"] and bool(kws))
    if not kws:
        ok = manual_ok or not strict
    return ok, {**cov, "keywords": kws, "scopeStrict": strict, "manualConfirmed": manual_ok}


def missing_requirements(db: Session, t: Task, *, for_sign: bool = False) -> list[str]:
    """汇总当前分包门禁尚未满足的事项（for_sign 额外要求分包结果已验收）。"""
    from app.modules.settings import service as settings_svc

    out: list[str] = []
    c = _supplier_of(db, t)
    ok_sup, msg = supplier_gate_ok(c)
    if not ok_sup:
        out.append(msg)

    scope_ok, _cov = check_scope_coverage(db, t)
    if not scope_ok:
        out.append("分包方能力范围未核实覆盖（开启 scope_strict 时需证书能力覆盖，未开启时需勾选人工核对确认）")

    cs = t.client_consent_status or ""
    allow_nr = settings_svc.flag(db, "subcontract.not_required_allowed", False)
    consent_ok = (cs == "consented" and has_consent_proof(db, t.id)) or (cs == "not_required" and allow_nr)
    if not consent_ok:
        out.append("委托人同意凭证未齐全（需状态为已同意并上传 category=client_consent 的书面同意书附件）")

    if for_sign and (t.subcontract_result_status or "") != "accepted":
        out.append(f"分包结果尚未完成内部验收（当前结果状态：{t.subcontract_result_status or '未开始'}）")
    return out


def subcontract_out(db: Session, t: Task) -> dict:
    c = _supplier_of(db, t)
    scope_ok, cov = check_scope_coverage(db, t)
    return {
        "taskId": t.id,
        "taskNo": t.task_no or "",
        "taskName": t.task_name or "",
        "taskStatus": t.status,
        "contractId": t.contract_id,
        "parentTaskId": t.parent_task_id,
        "subcontractSupplierId": t.subcontract_supplier_id,
        "subcontractAgreementNo": t.subcontract_agreement_no or "",
        "clientConsentStatus": t.client_consent_status or "",
        "clientConsentAt": t.client_consent_at.strftime("%Y-%m-%d %H:%M:%S") if t.client_consent_at else "",
        "clientConsentBy": t.client_consent_by or "",
        "subcontractResultStatus": t.subcontract_result_status or "",
        "subcontractScopeConfirmed": t.subcontract_scope_confirmed or 0,
        "supplier": (
            {
                "id": c.id,
                "name": c.name,
                "customerNo": c.customer_no,
                "admitStatus": c.admit_status or "",
                "cooperationStatus": c.cooperation_status or "",
                "riskLevel": c.risk_level or "",
            }
            if c
            else None
        ),
        "consentAttachments": [
            {"id": a.id, "name": a.file_name or "", "category": a.category or "", "size": a.size}
            for a in consent_attachments(db, t.id)
        ],
        "scopeCheck": {**cov, "ok": scope_ok},
        "missing": missing_requirements(db, t),
    }


def set_subcontract_config(db: Session, t: Task, data: dict[str, Any], user: User) -> Task:
    if t.status in ("stopped",):
        raise BizException(R.GENERIC_PARAM, "已停止的任务不能设置分包信息")
    old_sup = t.subcontract_supplier_id
    if "subcontractSupplierId" in data:
        raw = data.get("subcontractSupplierId")
        if raw in (None, "", 0):
            t.subcontract_supplier_id = None
        else:
            c = db.get(Customer, int(raw))
            if c is None or c.deleted or c.partner_type not in ("supplier", "both"):
                raise BizException(R.GENERIC_PARAM, "分包方必须选择往来单位中未删除的「供应商」或「客户兼供应商」单位")
            t.subcontract_supplier_id = c.id
    if "subcontractAgreementNo" in data:
        t.subcontract_agreement_no = str(data.get("subcontractAgreementNo") or "")[:64]
    if "subcontractScopeConfirmed" in data:
        t.subcontract_scope_confirmed = 1 if data.get("subcontractScopeConfirmed") else 0
    # 首次设置/更换分包方时，若尚未取得同意则重置为待取得同意
    if t.subcontract_supplier_id and (old_sup != t.subcontract_supplier_id or not t.client_consent_status):
        if t.client_consent_status not in ("consented",) or old_sup != t.subcontract_supplier_id:
            t.client_consent_status = "pending"
    t.update_by = user.id
    db.flush()
    return t


def upload_consent_attachment(db: Session, t: Task, file: Any, user: User):
    from app.common import upload_policy as up

    pol = up.resolve(db, "contract")
    row = att.save_upload(
        db,
        file,
        domain=CONSENT_DOMAIN,
        allowed_ext=pol.allowed_ext,
        max_bytes=int(pol.max_mb * 1024 * 1024),
        uploader=user,
        owner_type="task",
        owner_id=t.id,
        category=CONSENT_CATEGORY,
        remark=f"分包委托人同意书（任务 {t.task_no}）",
    )
    db.flush()
    return row


def record_consent(db: Session, t: Task, data: dict[str, Any], user: User) -> Task:
    cs = str(data.get("clientConsentStatus") or "").strip()
    if cs not in CONSENT_STATUSES:
        raise BizException(R.GENERIC_PARAM, f"委托人同意状态只能是 {'/'.join(CONSENT_STATUSES)}")
    if not t.subcontract_supplier_id:
        raise BizException(R.GENERIC_PARAM, "请先选择分包方再登记委托人同意信息")
    if cs == "consented" and not has_consent_proof(db, t.id):
        raise BizException(R.TASK_SUBCONTRACT_GATE, "确认「已取得委托人同意」前必须先上传书面同意凭证附件")
    old = t.client_consent_status or ""
    t.client_consent_status = cs
    t.client_consent_at = datetime.now()
    t.client_consent_by = str(data.get("clientConsentBy") or f"{user.name or user.username}（系统确认）")[:128]
    note = str(data.get("note") or "登记委托人同意信息").strip()[:500]
    t.update_by = user.id
    db.flush()
    # 记录字段级严格审计由 router 调用 audit(..., field_name/old/new, strict=True) 完成，这里用标记返回
    t._consent_audit = (old, cs, note, t.client_consent_by)  # type: ignore[attr-defined]
    return t


def confirm_subcontract(db: Session, t: Task, data: dict[str, Any], user: User) -> tuple[Task, list[str]]:
    from app.modules.settings import service as settings_svc

    if not t.subcontract_supplier_id:
        raise BizException(R.TASK_SUBCONTRACT_GATE, "请先设置分包方再确认分包执行")
    missing = missing_requirements(db, t, for_sign=False)
    override_note = str(data.get("overrideNote") or "").strip()
    if missing:
        if settings_svc.flag(db, "subcontract.consent_gate_enabled", False):
            raise BizException(
                R.TASK_SUBCONTRACT_GATE, "分包确认门禁拦截（已开启硬门禁，不设普通豁免）：" + "；".join(missing)
            )
        if not override_note:
            raise BizException(
                R.TASK_SUBCONTRACT_GATE,
                "当前存在未满足的分包前置条件："
                + "；".join(missing)
                + "。硬门禁开关未开启时须填写「转人工确认说明」方可确认放行。",
            )
    t.subcontract_result_status = "in_progress"
    t.update_by = user.id
    db.flush()
    t._confirm_audit_note = override_note or "门禁条件已满足"  # type: ignore[attr-defined]
    return t, missing


def set_result_status(db: Session, t: Task, data: dict[str, Any], user: User) -> Task:
    rs = str(data.get("resultStatus") or "").strip()
    if rs not in ("received", "accepted", "rejected"):
        raise BizException(R.GENERIC_PARAM, "分包结果状态只能是 received / accepted / rejected")
    note = str(data.get("note") or "").strip()
    if rs in ("accepted", "rejected") and not note:
        raise BizException(R.GENERIC_PARAM, "分包结果验收通过或退回必须填写验收结论说明")
    t.subcontract_result_status = rs
    t.update_by = user.id
    db.flush()
    t._result_audit_note = note or "分包方返回报告/数据，登记为已回件"  # type: ignore[attr-defined]
    return t


def sample_out_to_supplier(db: Session, t: Task, sample_ids: list[int], note: str, user: User) -> int:
    if not t.subcontract_supplier_id:
        raise BizException(R.GENERIC_PARAM, "请先选择分包方再办理样品发往分包方")
    c = _supplier_of(db, t)
    if not sample_ids:
        raise BizException(R.GENERIC_PARAM, "请选择要发往分包方的样品")
    count = 0
    now = datetime.now()
    for sid in sample_ids:
        s = db.get(TaskSample, int(sid))
        if s is None or s.deleted or s.task_id != t.id:
            raise BizException(R.GENERIC_PARAM, f"样品 {sid} 不属于该分包任务")
        s.in_stock = "out"
        db.add(
            TaskSampleFlow(
                sample_id=s.id,
                task_id=t.id,
                action="out",
                operator_id=user.id,
                operator_name=user.name or user.username or "",
                at=now,
                remark=f"分包发往 {c.name if c else ''}（协议 {t.subcontract_agreement_no or '-'}）：{note[:120]}"[
                    :255
                ],
                create_by=user.id,
                update_by=user.id,
            )
        )
        count += 1
    db.flush()
    return count
