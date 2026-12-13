"""结项门禁（模型中心 0.35.0）。

「能不能结项」不是一句写死的判断，而是**一组可注册的门禁**：每道门禁回答
「某个条件是否满足」，`evaluate_gates()` 把全部结果摊平给前端（哪一道卡住了、卡在哪）。

为什么做成注册表
----------------
门禁依赖的数据分批落地：WBS 完成度与评审意见闭环在 0.35.0（S2）就绪，
**发运签收在 0.38.0（S5）** 才落表。如果把门禁写死成 `if`，S2 只能加一个
「手工勾选已发运」这种假字段 —— 那是把「没数据」伪装成「有数据」。

所以：门禁由**数据所属批次注册**，本模块只持有注册表与统一出参形状。
0.38.0 起 `prj_shipment` 已落地，本文件内置三道门禁（`wbs_done` / `review_closed` /
`shipment_signed`）；**未注册的门禁不出现**在出参里（没有数据 ≠ 已通过）。

出参形状（`evaluate_gates`）::

    [{"code": "wbs_done", "label": "WBS 全部完成", "passed": false, "detail": "3 / 12 行未完成"}]
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.project.models import ProjectReview, ProjectReviewItem, ProjectShipment, ProjectTask

#: 门禁签名：`(db, project) -> {"code", "label", "passed", "detail"}`
GateFn = Callable[[Session, Any], dict]

_GATES: dict[str, GateFn] = {}


def register_gate(code: str, fn: GateFn) -> None:
    """登记一道结项门禁（幂等：同 code 重复登记以最后一次为准）。"""
    if not code:
        raise ValueError("门禁 code 不能为空")
    _GATES[code] = fn


def unregister_gate(code: str) -> None:
    """注销一道门禁（测试用）。"""
    _GATES.pop(code, None)


def gates() -> dict[str, GateFn]:
    """当前已登记的门禁（返回副本，避免调用方直接改注册表）。"""
    return dict(_GATES)


def evaluate_gates(db: Session, project: Any) -> list[dict]:
    """跑一遍全部门禁（**只读**，不写库、不 commit）。"""
    out: list[dict] = []
    for code, fn in _GATES.items():
        result = fn(db, project) or {}
        out.append(
            {
                "code": code,
                "label": result.get("label", code),
                "passed": bool(result.get("passed")),
                "detail": result.get("detail", ""),
            }
        )
    return out


def blocked_gates(db: Session, project: Any) -> list[dict]:
    """未通过的门禁（结项提交前校验用）。"""
    return [g for g in evaluate_gates(db, project) if not g["passed"]]


# ---------------- 内置门禁 ----------------


def _gate_wbs_done(db: Session, project: Any) -> dict:
    """WBS 全部完成：项目下每一行甘特行都 100%（没有 WBS 行 = 未通过，不是「空即通过」）。"""
    total = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectTask)
            .where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
        )
        or 0
    )
    if total == 0:
        return {"label": "WBS 全部完成", "passed": False, "detail": "项目下没有 WBS 行"}
    undone = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectTask)
            .where(ProjectTask.project_id == project.id, ProjectTask.deleted == 0)
            .where(ProjectTask.progress < 100)
        )
        or 0
    )
    return {
        "label": "WBS 全部完成",
        "passed": undone == 0,
        "detail": "全部完成" if undone == 0 else f"{undone} / {total} 行未完成",
    }


def _gate_review_closed(db: Session, project: Any) -> dict:
    """评审闭环：没有未关闭的评审轮次，也没有未关闭的评审意见。"""
    open_rounds = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectReview)
            .where(ProjectReview.project_id == project.id, ProjectReview.deleted == 0)
            .where(ProjectReview.status != "closed")
        )
        or 0
    )
    open_items = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectReviewItem)
            .where(ProjectReviewItem.project_id == project.id, ProjectReviewItem.deleted == 0)
            .where(ProjectReviewItem.status != "closed")
        )
        or 0
    )
    passed = open_rounds == 0 and open_items == 0
    if passed:
        detail = "评审轮次与意见已全部关闭"
    else:
        detail = f"{open_rounds} 轮评审未关闭、{open_items} 条意见未关闭"
    return {"label": "评审意见闭环", "passed": passed, "detail": detail}


def _gate_shipment_signed(db: Session, project: Any) -> dict:
    """发运签收：项目下至少一张**已签收**的发运单（没有发运单 = 未通过）。

    0.38.0（S5）`prj_shipment` 落地后登记；在此之前这道门禁**不出现在出参里**
    （未注册 ≠ 已通过，见模块 docstring）。
    """
    total = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectShipment)
            .where(ProjectShipment.project_id == project.id, ProjectShipment.deleted == 0)
        )
        or 0
    )
    if total == 0:
        return {"label": "发运已签收", "passed": False, "detail": "项目下没有发运单"}
    signed = int(
        db.scalar(
            select(func.count())
            .select_from(ProjectShipment)
            .where(ProjectShipment.project_id == project.id, ProjectShipment.deleted == 0)
            .where(ProjectShipment.status == "signed")
        )
        or 0
    )
    return {
        "label": "发运已签收",
        "passed": signed > 0,
        "detail": f"已签收 {signed} / {total} 张" if signed else f"{total} 张发运单均未签收",
    }


register_gate("wbs_done", _gate_wbs_done)
register_gate("review_closed", _gate_review_closed)
register_gate("shipment_signed", _gate_shipment_signed)


__all__ = [
    "GateFn",
    "blocked_gates",
    "evaluate_gates",
    "gates",
    "register_gate",
    "unregister_gate",
]
