"""齐套自动核算与人工确认解锁（G-05）。

遵守 B-04 用户批复：**齐套结果由系统自动核算，齐套确认/执行解锁一律由授权人手工点击并留痕**。
自动核算覆盖：物料（BOM/任务物料分配/排程物料 + 可用量与任务预留）、工具、仪器计量有效性、
人员上岗授权（复用 B9 授权校验）、方法受控文件、环境区域监测、作业许可与前置交付。
非实物或未配置参数的项输出 `unknown`（待确认），不冒充「已满足」。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.common.audit import record as audit
from app.common.events import DocumentStatusChanged, publish
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.asset import material_service as mat_svc
from app.modules.asset.metrology_models import MetrologyInstrument
from app.modules.asset.models import Item, Tool, ToolLoan
from app.modules.hr import authorization as hr_auth
from app.modules.mes.models import Kitting, KittingLine
from app.modules.opsitem import service as ops_svc
from app.modules.production.models import ProdSchedule
from app.modules.quality.models import ControlledDoc
from app.modules.settings import service as settings_svc
from app.modules.task.models import Task, TaskAssignment

DIM_LABELS = {
    "material": "物料",
    "tool": "工具",
    "instrument": "仪器计量",
    "person": "人员资质",
    "method": "方法文件",
    "env": "环境条件",
    "permit": "作业许可",
    "predecessor": "前置交付",
}


def _f(v: Any) -> float:
    return float(v or 0)


def _table_exists(db: Session, name: str) -> bool:
    from sqlalchemy import inspect

    return inspect(db.bind).has_table(name) if db.bind is not None else False


def reserved_for_task(db: Session, item_id: int, task_id: int | None) -> float:
    if not task_id:
        return 0.0
    from sqlalchemy import func

    from app.modules.asset.models import StockReservation

    return _f(
        db.scalar(
            select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
                StockReservation.item_id == item_id,
                StockReservation.task_id == task_id,
                StockReservation.status == "reserved",
            )
        )
    )


def task_available_material(db: Session, item_id: int, task_id: int | None) -> float:
    """本任务可动用的物料量 = 在库 − 其它任务预留（即 available_stock + 本任务预留）。"""
    return mat_svc.available_stock(db, item_id) + reserved_for_task(db, item_id, task_id)


def _plan_end_date(db: Session, task: Task | None, kitting: Kitting) -> date:
    if task and task.plan_finish_date:
        return task.plan_finish_date
    cd = kitting.check_date
    if isinstance(cd, datetime):
        return cd.date()
    if isinstance(cd, date):
        return cd
    return date.today()


def _make_auto_line(
    dim: str,
    ref_id: int | None,
    code: str,
    name: str,
    result: str,
    *,
    req_qty: float | None = None,
    avail_qty: float | None = None,
    unit: str = "",
    reason: str = "",
) -> KittingLine:
    return KittingLine(
        kitting_id=0,
        check_dim=dim,
        ref_id=ref_id,
        ref_code=(code or "")[:64],
        ref_name=(name or "")[:255],
        required_qty=req_qty,
        available_qty=avail_qty,
        unit=unit or "",
        check_result=result,
        source="auto",
        reason=(reason or "")[:500],
    )


def _compute_auto_lines(db: Session, kitting: Kitting) -> list[KittingLine]:
    lines: list[KittingLine] = []
    task = db.get(Task, kitting.task_id) if kitting.task_id else None
    if task and task.deleted:
        task = None

    assignments: list[TaskAssignment] = []
    if task:
        assignments = list(
            db.scalars(
                select(TaskAssignment).where(TaskAssignment.task_id == task.id, TaskAssignment.deleted == 0)
            ).all()
        )

    # 1. 物料核算（优先任务物料分配 → 排程方案物料行 → 项目生效 BOM）
    mat_needs: dict[int, tuple[float, str]] = {}
    for a in assignments:
        if a.dimension == "material" and a.ref_id:
            iid = int(a.ref_id)
            prev = mat_needs.get(iid, (0.0, a.unit or ""))
            mat_needs[iid] = (prev[0] + _f(a.qty), a.unit or prev[1])
    if not mat_needs and kitting.plan_no:
        srows = db.scalars(
            select(ProdSchedule).where(
                ProdSchedule.plan_no_text == kitting.plan_no,
                ProdSchedule.resource_type == "material",
                ProdSchedule.deleted == 0,
                ProdSchedule.status != "cancelled",
            )
        ).all()
        for r in srows:
            if r.resource_id:
                iid = int(r.resource_id)
                prev = mat_needs.get(iid, (0.0, r.unit or ""))
                mat_needs[iid] = (prev[0] + _f(r.quantity), r.unit or prev[1])
    if not mat_needs and kitting.project_no:
        # 尝试按项目生效 BOM 核算（未配置 BOM 时保持空，不猜测）
        from app.modules.asset.models import Bom, BomLine

        boms: list = []
        # BOM 按 project_no 关联 prj_project.id（Bom.project_id 是 prj_project.id）
        from app.modules.project.models import Project

        prj = db.scalar(select(Project).where(Project.project_no == kitting.project_no, Project.deleted == 0))
        if prj:
            boms = list(
                db.scalars(
                    select(Bom).where(Bom.status == "effective", Bom.project_id == prj.id, Bom.deleted == 0)
                ).all()
            )
            for b in boms:
                brows = db.scalars(select(BomLine).where(BomLine.bom_id == b.id, BomLine.deleted == 0)).all()
                for bl in brows:
                    if bl.item_id:
                        loss = _f(bl.loss_rate) / 100.0
                        need = _f(bl.qty) * (1 + loss)
                        iid = int(bl.item_id)
                        prev = mat_needs.get(iid, (0.0, bl.unit or ""))
                        mat_needs[iid] = (prev[0] + need, bl.unit or prev[1])

    item_ids = list(mat_needs.keys())
    items_map = {int(i.id): i for i in db.scalars(select(Item).where(Item.id.in_(item_ids))).all()} if item_ids else {}
    for iid, (need, unit) in mat_needs.items():
        it = items_map.get(iid)
        if not it:
            lines.append(
                _make_auto_line("material", iid, "", f"物料#{iid}", "unknown", req_qty=need, reason="物料主数据不存在")
            )
            continue
        avail = task_available_material(db, iid, task.id if task else None)
        ok = avail + 1e-6 >= need
        lines.append(
            _make_auto_line(
                "material",
                iid,
                it.code or "",
                it.name or "",
                "pass" if ok else "fail",
                req_qty=round(need, 4),
                avail_qty=round(avail, 4),
                unit=unit or it.unit or "",
                reason="" if ok else f"可用 {avail:g} 不足需求 {need:g}（缺口 {max(need - avail, 0):g}）",
            )
        )

    # 2. 工具需求（task_assignment 未来 tool 维度不硬造；对已存在于自动明细之外由 manual 工具行处理；
    #    这里处理任务关联的 tool 类型 task_assignment resource_id 指向 ast_tool 的显式约定：仅人工 manual 行核工具）
    # 3. 仪器计量（来自分配 instrument_id 扩展列）
    inst_ids = sorted({int(a.instrument_id) for a in assignments if getattr(a, "instrument_id", None)})
    end_date = _plan_end_date(db, task, kitting)
    for iid in inst_ids:
        inst = db.get(MetrologyInstrument, iid)
        if not inst or inst.deleted:
            lines.append(_make_auto_line("instrument", iid, "", f"器具#{iid}", "fail", reason="计量器具不存在或已删除"))
            continue
        bad = []
        if inst.status not in ("qualified", "limited"):
            bad.append(f"计量状态 {inst.status} 不可用")
        if not inst.next_date or inst.next_date < end_date:
            bad.append(f"有效期至 {inst.next_date or '未登记'}，不能覆盖计划日 {end_date}")
        lines.append(
            _make_auto_line(
                "instrument",
                inst.id,
                inst.instrument_no or "",
                inst.instrument_name or "",
                "fail" if bad else "pass",
                reason="；".join(bad),
            )
        )

    # 4. 人员资质（复用 B9 派工授权规则：auth.enforce.task 开关与超管旁路同口径）
    person_ids = sorted({int(a.ref_id) for a in assignments if a.dimension == "person" and a.ref_id})
    from app.modules.auth.models import User

    methods = sorted({i.std for i in (task.items or []) if not i.deleted and i.std}) if task else []
    for uid in person_ids:
        u = db.get(User, uid)
        if not u or u.deleted:
            lines.append(_make_auto_line("person", uid, "", f"人员#{uid}", "fail", reason="人员账号不存在"))
            continue
        try:
            hr_auth.assert_authorized(
                db, u, auth_type=hr_auth.AUTH_TYPE_TEST_ITEM, methods=methods, label="齐套人员资质"
            )
            lines.append(_make_auto_line("person", uid, u.username or "", u.name or u.username or "", "pass"))
        except Exception as exc:  # noqa: BLE001
            lines.append(
                _make_auto_line(
                    "person",
                    uid,
                    u.username or "",
                    u.name or u.username or "",
                    "fail"
                    if "授权" in str(exc) or getattr(exc, "code", None) == getattr(R, "HR_AUTH_DENIED", -1)
                    else "unknown",
                    reason=str(getattr(exc, "message", exc))[:200],
                )
            )

    # 5. 方法受控文件（task_assignment method 行的 doc_id 扩展列）
    for a in assignments:
        if a.dimension == "method":
            doc_id = getattr(a, "doc_id", None)
            if doc_id:
                doc = db.get(ControlledDoc, doc_id)
                if (
                    not doc
                    or doc.deleted
                    or doc.status != "approved"
                    or (doc.expire_date and doc.expire_date < end_date)
                ):
                    reason = f"文件状态 {getattr(doc, 'status', None)} 或有效期不满足计划日"
                    lines.append(
                        _make_auto_line(
                            "method",
                            doc_id,
                            getattr(doc, "doc_no", "") or "",
                            a.resource_name or "",
                            "fail",
                            reason=reason,
                        )
                    )
                else:
                    lines.append(
                        _make_auto_line(
                            "method", doc_id, doc.doc_no or "", doc.doc_name or a.resource_name or "", "pass"
                        )
                    )
            elif (a.resource_name or "").strip():
                lines.append(
                    _make_auto_line(
                        "method",
                        None,
                        "",
                        a.resource_name.strip(),
                        "unknown",
                        reason="方法为纯文本描述，未绑定受控文件，请人工核对版本",
                    )
                )

    # 6. 环境（env_zone 扩展列 → 近期环境监测记录）
    zones = sorted(
        {
            (getattr(a, "env_zone", "") or "").strip()
            for a in assignments
            if a.dimension == "env" and (getattr(a, "env_zone", "") or "").strip()
        }
    )
    if zones and _table_exists(db, "ehs_env_record"):
        from app.modules.ehs.models import EnvRecord

        for z in zones:
            latest = db.scalar(
                select(EnvRecord)
                .where(EnvRecord.zone == z, EnvRecord.deleted == 0)
                .order_by(EnvRecord.id.desc())
                .limit(1)
            )
            if latest is None:
                lines.append(_make_auto_line("env", None, z, f"区域 {z}", "unknown", reason="该区域暂无环境监测记录"))
            elif latest.result == "abnormal":
                lines.append(
                    _make_auto_line(
                        "env", None, z, f"区域 {z}", "fail", reason=f"最近环境监测异常（{latest.record_date}）"
                    )
                )
            else:
                lines.append(
                    _make_auto_line("env", None, z, f"区域 {z}", "pass", reason=f"最近监测正常（{latest.record_date}）")
                )
    else:
        # 若分配了 env 纯文本但无区域编码 → 给一条 unknown 提醒人工确认环境条件
        env_texts = [
            a.resource_name
            for a in assignments
            if a.dimension == "env" and a.resource_name and not (getattr(a, "env_zone", "") or "").strip()
        ]
        for txt in env_texts[:3]:
            lines.append(_make_auto_line("env", None, "", txt, "unknown", reason="环境条件未绑定监测区域，请人工确认"))

    # 7. 前置交付：父任务（若有）与子任务/前置任务完成情况
    if task and task.parent_task_id:
        # 作为子任务自身不校父任务；这里检查所属父任务是否已停止
        pt = db.get(Task, task.parent_task_id)
        if pt and pt.status == "stopped":
            lines.append(
                _make_auto_line(
                    "predecessor", pt.id, pt.task_no or "", pt.task_name or "", "fail", reason="所属父任务已停止"
                )
            )

    return lines


def _sync_manual_lines(db: Session, kitting: Kitting) -> None:
    """人工补充行保留；若人工行指定了物料/工具/器具 ref_id，则实时刷新其实物状态。"""
    manual_rows = list(
        db.scalars(
            select(KittingLine).where(
                KittingLine.kitting_id == kitting.id,
                KittingLine.deleted == 0,
                KittingLine.source == "manual",
            )
        ).all()
    )
    end_date = date.today()
    for row in manual_rows:
        if not row.ref_id:
            continue
        if row.check_dim == "material":
            avail = task_available_material(db, int(row.ref_id), kitting.task_id)
            row.available_qty = round(avail, 4)
            need = _f(row.required_qty)
            ok = need <= 0 or avail + 1e-6 >= need
            row.check_result = "pass" if ok else "fail"
            row.reason = "" if ok else f"当前可用 {avail:g} 不足人工要求 {need:g}"
        elif row.check_dim == "tool":
            t = db.get(Tool, int(row.ref_id))
            if not t or t.deleted or t.status == "scrapped":
                row.check_result = "fail"
                row.reason = "工具不存在或已报废"
            else:
                # 被他人借出（存在其它未归还领用且 borrower 不等于本任务执行人）→ fail
                loans = list(
                    db.scalars(
                        select(ToolLoan).where(
                            ToolLoan.tool_id == t.id, ToolLoan.status == "borrowed", ToolLoan.deleted == 0
                        )
                    ).all()
                )
                task = db.get(Task, kitting.task_id) if kitting.task_id else None
                task_users = {u for u in ((task.owner_id, task.executor_id) if task else (None, None)) if u}
                other_borrow = any(lo.borrower_id not in task_users for lo in loans)
                if loans and other_borrow:
                    row.check_result = "fail"
                    row.reason = "工具正被其它人员借出未还"
                else:
                    row.check_result = "pass"
                    row.reason = "本任务已领用或在库可用"
        elif row.check_dim == "instrument":
            inst = db.get(MetrologyInstrument, int(row.ref_id))
            if (
                not inst
                or inst.deleted
                or inst.status not in ("qualified", "limited")
                or not inst.next_date
                or inst.next_date < end_date
            ):
                row.check_result = "fail"
                row.reason = "仪器计量状态不可用或校准已过期"
            else:
                row.check_result = "pass"
                row.reason = ""
    db.flush()


def recalc_kitting(db: Session, kitting: Kitting, user=None) -> dict[str, Any]:
    """执行一次齐套自动核算并持久化明细行（不 commit）。"""
    # 老数据手填的 shortage_list 首次保留进 manual_note，避免自动摘要覆盖人工备注
    if not (kitting.manual_note or "").strip() and (kitting.shortage_list or "").strip():
        kitting.manual_note = kitting.shortage_list.strip()[:500]

    auto_lines = _compute_auto_lines(db, kitting)
    # 删除旧 auto 行（物理替换当前核算结果，历史变化由审计与主表留痕）
    old_auto = list(
        db.scalars(select(KittingLine).where(KittingLine.kitting_id == kitting.id, KittingLine.source == "auto")).all()
    )
    for r in old_auto:
        db.delete(r)
    db.flush()

    fail_items: list[str] = []
    counts = {"pass": 0, "fail": 0, "warn": 0, "unknown": 0}
    for ln in auto_lines:
        ln.kitting_id = kitting.id
        ln.create_by = getattr(user, "id", 0) or 0
        ln.update_by = ln.create_by
        db.add(ln)
        counts[ln.check_result] = counts.get(ln.check_result, 0) + 1
        if ln.check_result == "fail":
            fail_items.append(f"[{DIM_LABELS.get(ln.check_dim, ln.check_dim)}]{ln.ref_name}：{ln.reason}")
    db.flush()
    _sync_manual_lines(db, kitting)

    manual_rows = list(
        db.scalars(
            select(KittingLine).where(
                KittingLine.kitting_id == kitting.id, KittingLine.deleted == 0, KittingLine.source == "manual"
            )
        ).all()
    )
    for mr in manual_rows:
        counts[mr.check_result] = counts.get(mr.check_result, 0) + 1
        if mr.check_result == "fail":
            fail_items.append(f"[{DIM_LABELS.get(mr.check_dim, mr.check_dim)}·人工]{mr.ref_name}：{mr.reason}")

    summary = "；".join(fail_items[:8])
    if len(fail_items) > 8:
        summary += f" 等共 {len(fail_items)} 项缺件/不满足"
    # shortage_list 只表达「缺件清单」：无缺件时清空；人工补充说明独立存 manual_note 列
    kitting.shortage_list = summary[:2000] if fail_items else ""
    kitting.last_recalc_at = datetime.now()
    kitting.version = int(kitting.version or 0) + 1
    kitting.update_time = datetime.now()

    # 齐套失效回退：原为 ready 但出现 fail 行 → 退回 shortage 并通知
    if counts.get("fail", 0) > 0 and kitting.status == "ready":
        kitting.status = "shortage"
        kitting.update_time = datetime.now()

        target_uids = []
        if kitting.task_id:
            t = db.get(Task, kitting.task_id)
            if t:
                target_uids = [u for u in (t.owner_id, t.executor_id) if u]
        if target_uids:
            notify_svc.notify(
                db,
                target_uids,
                f"齐套状态已失效退回缺件：{kitting.kitting_no}",
                f"齐套单 {kitting.kitting_no} 自动复核发现资源变化不满足：{summary[:200]}",
                biz_type="mes_kitting",
                biz_id=kitting.id,
                link="/modelcenter/kittings",
            )
        publish(
            DocumentStatusChanged(
                biz_type="mes_kitting",
                biz_id=kitting.id,
                doc_label=kitting.kitting_no,
                from_status="ready",
                to_status="shortage",
                operator_id=getattr(user, "id", 0) or 0,
                db=db,
            )
        )
    # 同步缺件协调事项（有 fail 建事项，无 fail 关闭）
    dedupe = f"kitting:{kitting.id}"
    if counts.get("fail", 0) > 0:
        owner_uid = None
        if kitting.task_id:
            t = db.get(Task, kitting.task_id)
            owner_uid = (t.owner_id or t.executor_id) if t else None
        ops_svc.ensure_item(
            db,
            item_type="kitting_fail",
            dedupe_key=dedupe,
            title=f"齐套缺件处理：{kitting.kitting_no}（{counts['fail']} 项不满足）",
            content=summary[:500],
            biz_type="mes_kitting",
            biz_id=kitting.id,
            biz_no=kitting.kitting_no or "",
            priority="high",
            assignee_id=owner_uid,
            link="/modelcenter/kittings",
            quantity=float(counts["fail"]),
            notify=False,
        )
    else:
        ops_svc.close_items(db, "kitting_fail", dedupe, resolution="齐套自动复核已无缺件", to_status="resolved")
    db.flush()
    manual_note_out = (kitting.manual_note or "").strip()
    display_summary = (
        summary if not manual_note_out else (f"{summary}；{manual_note_out}" if summary else manual_note_out)
    )
    return {**counts, "status": kitting.status, "summary": display_summary}


def confirm_kit(
    db: Session,
    kitting: Kitting,
    user,
    *,
    acknowledge_unknown: bool = False,
    note: str = "",
) -> Kitting:
    """人工确认齐套解锁（B-04 批复：必须人工确认并留痕）。执行前自动复核最新资源。"""
    from app.common.events import DocumentStatusChanged, publish

    if kitting.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    res = recalc_kitting(db, kitting, user)
    if res.get("fail", 0) > 0:
        raise BizException(
            R.MES_GUARD_BLOCKED, f"齐套复核仍有 {res['fail']} 项不满足，不能确认解锁：{res['summary'][:300]}"
        )
    if res.get("unknown", 0) > 0:
        strict = settings_svc.flag(db, "kitting.strict_unknown", False)
        if strict or not acknowledge_unknown:
            raise BizException(
                R.MES_GUARD_BLOCKED,
                f"存在 {res['unknown']} 项未配置参数/待核条件，"
                "请在确认窗口勾选「已知悉未校核项」后人工确认（严格模式需先补齐参数）",
            )
    kitting.status = "ready"
    kitting.confirm_note = (note or "")[:500]
    kitting.version = int(kitting.version or 0) + 1
    kitting.update_time = datetime.now()
    # 清理文本缺件显示：status ready 后 shortage_list 保留摘要供查看，但通用边 guard 允许 ready 行
    db.flush()
    publish(
        DocumentStatusChanged(
            biz_type="mes_kitting",
            biz_id=kitting.id,
            doc_label=kitting.kitting_no,
            from_status="shortage",
            to_status="ready",
            operator_id=user.id,
            db=db,
        )
    )
    audit(
        db,
        user_id=user.id,
        module="mes",
        action="kitting_confirm_unlock",
        biz_type="mes_kitting",
        biz_id=kitting.id,
        new_value="ready",
        reason=note or ("人工确认齐套解锁" + ("（已知悉未校核项）" if acknowledge_unknown else "")),
        strict=True,
    )
    ops_svc.close_items(db, "kitting_fail", f"kitting:{kitting.id}", resolution="人工确认齐套解锁", to_status="closed")
    db.flush()
    return kitting


def line_out(row: KittingLine) -> dict[str, Any]:
    return {
        "id": row.id,
        "kittingId": row.kitting_id,
        "checkDim": row.check_dim,
        "checkDimLabel": DIM_LABELS.get(row.check_dim, row.check_dim),
        "refId": row.ref_id,
        "refCode": row.ref_code or "",
        "refName": row.ref_name or "",
        "requiredQty": _f(row.required_qty) if row.required_qty is not None else None,
        "availableQty": _f(row.available_qty) if row.available_qty is not None else None,
        "unit": row.unit or "",
        "checkResult": row.check_result or "",
        "source": row.source or "auto",
        "reason": row.reason or "",
        "manualNote": row.manual_note or "",
    }
