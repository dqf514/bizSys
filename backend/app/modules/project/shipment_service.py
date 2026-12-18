"""项目发运的业务规则（模型中心 0.38.0）。

**service 不 commit**（事务边界在 router）；首参是同步 `Session`。

口径：

- 单号 `FY` 自动取号（`numbering` 规则 `shipment`）。
- `project_no` / `customer_id` / `customer_name` 一律由 `prj_project` **派生**，
  不接受请求体里的值 —— 门户按 `customer_id` 过滤，发运单上这两列错了就是越权看得到别人的货。
- 状态只走流转（`project/flows.py::SHIPMENT_FLOW`）；`status` 不在字段规格里。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.modelcenter.crud import apply_values, assert_unique, bump
from app.modules.modelcenter.fieldspec import Field, validate_fields
from app.modules.modelcenter.ledger import out_base
from app.modules.modelcenter.numbers import next_unique_no
from app.modules.project.flows import SHIPMENT_FLOW
from app.modules.project.models import Project, ProjectShipment

SHIPMENT_FIELDS = (
    Field("shipment_no", "发运单号", max_len=32),
    # 项目改远程选择器（FB202612160008：此前是纯数字微调框，手敲 id 可以指向不存在的项目）。
    # 值仍是项目 id 字符串（列存 int），校验走 refs "project_id"（存在 + 非 cancelled/closed），
    # 写回前在 service 里转 int。
    Field("project_id", "所属项目", kind="ref_select", required=True, ref="project_id"),
    Field("wbs_code", "WBS 编码", kind="soft_ref"),
    Field("plan_date", "计划发运日期", kind="date"),
    Field("ship_date", "实际发运日期", kind="date"),
    Field("carrier", "承运商", max_len=64),
    Field("tracking_no", "运单号", max_len=64),
    Field("address", "收货地址", max_len=255),
    Field("contact", "收货联系人", max_len=64),
    Field("contact_phone", "联系电话", max_len=32),
    # 数值下限（FB202612160008：数量 -1、重量 -50、件数 -2 的全负数发运单曾入库）
    Field("qty", "数量", kind="number", min=0),
    Field("weight", "重量(kg)", kind="number", min=0),
    Field("package_count", "件数", kind="int", min=0),
    Field("sign_date", "签收日期", kind="date"),
    Field("signer", "签收人", max_len=64),
    Field("remark", "备注", max_len=500),
)


def _f(value: Any) -> float | None:
    return float(value) if value is not None else None


def _d(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (value or "")


def _validate(db: Session, data: dict, *, partial: bool = False) -> dict:
    return validate_fields(
        db, SHIPMENT_FIELDS, data, code=R.GENERIC_PARAM, ref_code=R.PROJECT_SHIPMENT_NOT_FOUND, partial=partial
    )


def _load_project(db: Session, project_id: Any) -> Project:
    project = db.get(Project, int(project_id))
    if not project or project.deleted:
        raise BizException(R.PROJECT_NOT_FOUND, f"项目 {project_id} 不存在")
    return project


def _sync_project(row: ProjectShipment, project: Project) -> None:
    """项目派生列写穿（不接受请求体里的值）。"""
    row.project_no = project.project_no or ""
    row.customer_id = project.customer_id
    row.customer_name = project.customer_name or ""


def shipment_out(row: ProjectShipment) -> dict:
    return out_base(
        row,
        SHIPMENT_FLOW,
        {
            "shipmentNo": row.shipment_no,
            "projectId": row.project_id,
            "projectNo": row.project_no or "",
            "wbsCode": row.wbs_code or "",
            "customerId": row.customer_id,
            "customerName": row.customer_name or "",
            "planDate": _d(row.plan_date),
            "shipDate": _d(row.ship_date),
            "carrier": row.carrier or "",
            "trackingNo": row.tracking_no or "",
            "address": row.address or "",
            "contact": row.contact or "",
            "contactPhone": row.contact_phone or "",
            "qty": _f(row.qty),
            "weight": _f(row.weight),
            "packageCount": row.package_count,
            "signDate": _d(row.sign_date),
            "signer": row.signer or "",
            "remark": row.remark or "",
        },
    )


def create_shipment(db: Session, data: dict, user: Any) -> ProjectShipment:
    values = _validate(db, data)
    # 单号一律按编号规则自动发放（0.60.0：忽略客户端传来的编号）
    values.pop("shipment_no", None)
    no = next_unique_no(db, "shipment", ProjectShipment, "shipment_no")
    assert_unique(db, ProjectShipment, "shipment_no", no, code=R.PROJECT_SHIPMENT_DUPLICATE, label="发运单号")
    # ref_select 校验产出的是字符串 id —— 列是整型，写回前显式转换
    # （check_ref 已保证 id 存在，int() 不会炸）
    values["project_id"] = int(values["project_id"])
    project = _load_project(db, values["project_id"])

    row = ProjectShipment(shipment_no=no, status="pending")
    apply_values(row, values, user, is_new=True)
    _sync_project(row, project)
    db.add(row)
    db.flush()
    return row


def update_shipment(db: Session, row: ProjectShipment, data: dict, user: Any) -> None:
    values = _validate(db, data, partial=True)
    values.pop("shipment_no", None)  # 单号不允许改
    if "project_id" in values:
        values["project_id"] = int(values["project_id"])  # ref_select 字符串 id → 整型列
        _sync_project(row, _load_project(db, values["project_id"]))
    apply_values(row, values, user)
    bump(db, row)


# ---------------- 自动单据（`project/autodocs.py` 的 `shipment` 构造器） ----------------


def shipment_exists(db: Session, project: Any, task: Any) -> bool:
    """该 WBS 行是否已经建过发运单（幂等判重，按 `(project_id, wbs_code)`）。"""
    return (
        db.scalar(
            select(ProjectShipment.id).where(
                ProjectShipment.project_id == int(getattr(project, "id", 0) or 0),
                ProjectShipment.wbs_code == str(getattr(task, "wbs_code", "") or ""),
                ProjectShipment.deleted == 0,
            )
        )
        is not None
    )


def build_shipment(db: Session, project: Any, task: Any, user: Any) -> str:
    """按 WBS 行建发运单草稿（`pending`），返回单号。**不 commit**。"""
    row = create_shipment(
        db,
        {
            "projectId": int(getattr(project, "id", 0) or 0),
            "wbsCode": str(getattr(task, "wbs_code", "") or ""),
            "planDate": _d(getattr(task, "end_date", None)) or None,
        },
        user,
    )
    return row.shipment_no
