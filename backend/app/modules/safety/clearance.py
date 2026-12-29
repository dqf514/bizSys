"""安全作业许可与隐患联锁只读检查（F03 / G-05 安全条件）。

规则未配置时不默认判合格也不判 0：明确返回 `unknown`（待人工核验）。
硬阻断由开关 `safety.clearance_gate_enabled`（默认 False）控制，关闭时结果只作提示展示。
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.oa.models import OaInstance
from app.modules.safety.models import SafetyHazard, SafetyInspection

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _extract_dates(form_data_json: str | None) -> list[date]:
    if not form_data_json:
        return []
    try:
        data = json.loads(form_data_json)
    except Exception:  # noqa: BLE001
        return []
    found: set[date] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            m = DATE_RE.match(v.strip())
            if m:
                try:
                    found.add(date.fromisoformat(m.group(0)))
                except ValueError:
                    pass

    walk(data)
    return sorted(found)


def check_operation_clearance(
    db: Session,
    *,
    zone: str = "",
    permit_key: str = "",
    plan_start: date | None = None,
    plan_end: date | None = None,
    check_hazard: bool = True,
    check_permit: bool = False,
) -> dict[str, Any]:
    """返回 {status: pass|warn|fail|unknown, items: [{type, status, label, reason}]}。"""
    items: list[dict[str, str]] = []
    rank = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}

    if check_hazard and zone:
        rows = list(
            db.scalars(
                select(SafetyHazard)
                .join(SafetyInspection, SafetyInspection.id == SafetyHazard.inspection_id)
                .where(
                    SafetyHazard.deleted == 0,
                    SafetyInspection.deleted == 0,
                    SafetyHazard.level.in_(("high", "critical")),
                    SafetyHazard.status.in_(("open", "rectifying")),
                    SafetyInspection.target_area == zone,
                )
                .limit(20)
            ).all()
        )
        if rows:
            labels = "、".join(str(h.id) for h in rows[:5])
            items.append(
                {
                    "type": "hazard",
                    "status": "fail",
                    "label": f"区域 {zone} 高危隐患未闭环",
                    "reason": f"存在 {len(rows)} 条未闭环高/特高隐患（{labels}）",
                }
            )
        else:
            items.append({"type": "hazard", "status": "pass", "label": f"区域 {zone} 无未闭环高危隐患", "reason": ""})

    if check_permit and permit_key:
        permits = list(
            db.scalars(
                select(OaInstance)
                .where(
                    OaInstance.deleted == 0,
                    OaInstance.category == "work_apply",
                    OaInstance.form_key == permit_key,
                    OaInstance.status == "approved",
                )
                .order_by(OaInstance.id.desc())
                .limit(30)
            ).all()
        )
        if not permits:
            items.append(
                {
                    "type": "permit",
                    "status": "fail",
                    "label": f"缺少已审批作业许可（{permit_key}）",
                    "reason": "未找到审批通过的对应 OA 作业申请单",
                }
            )
        else:
            # 匹配计划作业日期落在许可表单日期覆盖区间内的许可
            ps = plan_start or date.today()
            pe = plan_end or ps
            matched = None
            date_unknown = False
            for p in permits:
                ds = _extract_dates(p.form_data)
                if not ds:
                    date_unknown = True
                    continue
                if ds[0] <= pe and ds[-1] >= ps:
                    matched = p
                    break
            if matched:
                items.append(
                    {
                        "type": "permit",
                        "status": "pass",
                        "label": f"作业许可已批准（{matched.display_no or matched.id}）",
                        "reason": "",
                    }
                )
            elif date_unknown:
                items.append(
                    {
                        "type": "permit",
                        "status": "unknown",
                        "label": f"已有 {len(permits)} 份许可，但表单日期未识别",
                        "reason": "存在已批准作业申请，请人工核对作业日期与范围是否覆盖本次计划",
                    }
                )
            else:
                items.append(
                    {
                        "type": "permit",
                        "status": "fail",
                        "label": "作业许可时段不覆盖本次计划",
                        "reason": f"已批准许可的作业日期均不在计划区间 {ps} ~ {pe} 内，请重新办理许可",
                    }
                )

    if not items:
        return {"status": "unknown", "items": []}
    overall = max(items, key=lambda x: rank.get(x["status"], 0))["status"]
    return {"status": overall, "items": items}
