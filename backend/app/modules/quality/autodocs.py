"""质量域的 WBS 自动单据构造器（0.53.0，线上全流程测试 P1-1）。

提供「WBS 工序完工 → 自动建检验单」这一类构造器（与 `mes/autodocs.py` 同规格）。

幂等键：`(project_no, source_type='wbs', source_no=wbs_code)` ——
`source_type='wbs'` 是本批新增的来源类型（见 `quality/service.py::INSPECTION_SOURCES`）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.quality.models import Inspection
from app.modules.quality.service import create_inspection


def _username_of(db: Session, user_id: Any) -> str:
    if not user_id:
        return ""
    from app.modules.auth.models import User

    row = db.get(User, int(user_id))
    return (row.username or "") if row else ""


def inspection_exists(db: Session, project: Any, task: Any) -> bool:
    """该 WBS 行是否已经建过检验单（幂等判重）。"""
    return (
        db.scalar(
            select(Inspection.id).where(
                Inspection.project_no == str(getattr(project, "project_no", "") or ""),
                Inspection.source_type == "wbs",
                Inspection.source_no == str(getattr(task, "wbs_code", "") or ""),
                Inspection.deleted == 0,
            )
        )
        is not None
    )


def build_inspection(db: Session, project: Any, task: Any, user: Any) -> str:
    """按 WBS 行建检验单草稿（`pending` / 过程检验），返回检验单号。**不 commit**。"""
    wbs_code = str(getattr(task, "wbs_code", "") or "")
    name = str(getattr(task, "task_name", "") or "")
    data: dict[str, Any] = {
        "inspection_type": "process",
        "project_no": str(getattr(project, "project_no", "") or ""),
        "source_type": "wbs",
        "source_no": wbs_code,
        "remark": f"由 WBS 工序 {wbs_code} {name} 自动生成",
    }
    inspector = _username_of(db, getattr(task, "owner_id", None))
    if inspector:
        data["inspector"] = inspector
    row = create_inspection(db, data, user)
    return row.inspection_no
