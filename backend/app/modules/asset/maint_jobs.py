"""设备保养计划自动预生成（F07 / G-11）。

按设备台账 `maintain_cycle_days` 与 `next_maintain_date` 提前生成保养类工单（`order_type='maintain'`）：
- 同设备已存在未关闭保养类工单（`pending/in_progress/delayed`）时跳过（天然幂等防重）；
- 只生成待执行工单并通知责任人确认，不自动改设备状态、不自动派工放行。
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.modules.asset.equipment_models import Equipment
from app.modules.asset.maint_models import MaintOrder
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.settings import service as settings_svc


def auto_generate_maint_plans(db: Session, lead_days: int | None = None) -> dict:
    days = int(lead_days if lead_days is not None else settings_svc.number(db, "asset.maint.plan_lead_days", 7))
    cutoff = date.today() + timedelta(days=max(days, 0))
    equips = list(
        db.scalars(
            select(Equipment)
            .where(
                Equipment.deleted == 0,
                Equipment.status != "scrapped",
                Equipment.maintain_cycle_days.is_not(None),
                Equipment.maintain_cycle_days > 0,
                Equipment.next_maintain_date.is_not(None),
                Equipment.next_maintain_date <= cutoff,
            )
            .limit(300)
        ).all()
    )
    created = 0
    skipped = 0
    for eq in equips:
        conds = [MaintOrder.equipment_no == eq.equipment_no]
        if eq.id:
            conds.append(MaintOrder.equipment_id == eq.id)
        open_cnt = db.scalar(
            select(MaintOrder.id)
            .where(
                or_(*conds),
                MaintOrder.order_type == "maintain",
                MaintOrder.status.in_(("pending", "in_progress", "delayed")),
            )
            .limit(1)
        )
        if open_cnt:
            skipped += 1
            continue
        no = next_unique_no(db, "maint_order", MaintOrder, "order_no")
        mo = MaintOrder(
            order_no=no,
            equipment_no=eq.equipment_no,
            equipment_id=eq.id,
            order_type="maintain",
            plan_date=eq.next_maintain_date,
            maintainer=eq.owner_name or "",
            content=(
                f"周期保养（周期 {int(eq.maintain_cycle_days)} 天，"
                f"下次保养日 {eq.next_maintain_date}；系统预生成待确认）"
            ),
            cost=0,
            status="pending",
            create_by=None,
            update_by=None,
        )
        db.add(mo)
        db.flush()
        created += 1
        uids = {uid for uid in (eq.owner_id,) if uid}
        if uids:
            notify_svc.notify(
                db,
                list(uids),
                f"设备保养计划待安排：{eq.name}",
                f"设备 {eq.name}（{eq.equipment_no}）下次保养日为 {eq.next_maintain_date}，"
                f"已预生成保养工单 {no}，请及时安排执行。",
                biz_type="ast_maint_order",
                biz_id=mo.id,
                link="/asset-maint/maint-orders",
            )
    db.flush()
    return {"created": created, "skipped": skipped, "scanned": len(equips), "leadDays": days}
