"""货运车辆登记（0.87.0，公司访客逻辑场景 4）。

双墩路大门流程：发货人 H5 提前登记 → 司机证件与手机门卫留存（车辆不得直接入园）→
收货人到门口带车入园 → 离场登记。

本模块同时承载**内网端点**（`visitor/router.py` 调用）与**对外免登录端点**
（`freight_public_router.py`）的业务逻辑；对外出参一律走 `freight_public_out` 白名单。
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.hr.employee import mask_id_no
from app.modules.visitor.models import VisitorFreight
from app.services.numbering import next_no

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")

FREIGHT_STATUS_CN = {
    "registered": "已登记",
    "escorted": "已接车",
    "left": "已离场",
    "cancelled": "已取消",
}
FREIGHT_STATUSES = tuple(FREIGHT_STATUS_CN)

#: 留存证件类型（司机身份证 / 驾驶证 / 行驶证 三选一）
FREIGHT_DOC_TYPES = ("idcard", "driver_license", "vehicle_license")
FREIGHT_DOC_TYPE_CN = {"idcard": "身份证", "driver_license": "驾驶证", "vehicle_license": "行驶证"}


# ---------------- 查询与出参 ----------------


def freight_out(db: Session, row: VisitorFreight) -> dict:
    """内网出参（门岗 / 收货人 / 管理员视图）。"""
    return {
        "id": row.id,
        "freightNo": row.freight_no,
        "shipperCompany": row.shipper_company,
        "shipperName": row.shipper_name,
        "shipperPhone": row.shipper_phone,
        "goodsName": row.goods_name,
        "receiverUserId": row.receiver_user_id,
        "receiverName": row.receiver_name,
        "plateNo": row.plate_no,
        "driverName": row.driver_name,
        "driverPhone": row.driver_phone,
        "docType": row.doc_type,
        "docTypeText": FREIGHT_DOC_TYPE_CN.get(row.doc_type, row.doc_type),
        # 证件号一律掩码（明文无出口 —— 本期不做货运证件明文查看）
        "docNo": mask_id_no(row.doc_no),
        "docDeposited": bool(row.doc_deposited),
        "docDepositedAt": row.doc_deposited_at.strftime("%Y-%m-%d %H:%M:%S") if row.doc_deposited_at else "",
        "phoneDeposited": bool(row.phone_deposited),
        "phoneDepositedAt": row.phone_deposited_at.strftime("%Y-%m-%d %H:%M:%S") if row.phone_deposited_at else "",
        "status": row.status,
        "statusText": FREIGHT_STATUS_CN.get(row.status, row.status),
        "escortedAt": row.escorted_at.strftime("%Y-%m-%d %H:%M:%S") if row.escorted_at else "",
        "leftAt": row.left_at.strftime("%Y-%m-%d %H:%M:%S") if row.left_at else "",
        "source": row.source,
        "remark": row.remark or "",
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
        "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
    }


def freight_public_out(row: VisitorFreight) -> dict:
    """对外出参（显式白名单）：发货人只看自己的单 —— 不回接收人 id / 司机证件 / 内部 id。"""
    return {
        "freightNo": row.freight_no,
        "shipperCompany": row.shipper_company,
        "shipperName": row.shipper_name,
        "shipperPhone": row.shipper_phone,
        "goodsName": row.goods_name,
        "receiverName": row.receiver_name,
        "plateNo": row.plate_no,
        "status": row.status,
        "statusText": FREIGHT_STATUS_CN.get(row.status, row.status),
        "escortedAt": row.escorted_at.strftime("%Y-%m-%d %H:%M:%S") if row.escorted_at else "",
        "leftAt": row.left_at.strftime("%Y-%m-%d %H:%M:%S") if row.left_at else "",
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
        "canCancel": row.status == "registered",
    }


def _new_public_token(db: Session) -> str:
    for _ in range(5):
        token = secrets.token_urlsafe(24)
        if not db.scalar(select(VisitorFreight.id).where(VisitorFreight.public_token == token)):
            return token
    raise BizException(R.GENERIC_PARAM, "生成查询令牌失败，请重试")


def freight_by_token(db: Session, token: str) -> VisitorFreight:
    raw = (token or "").strip()
    stmt = select(VisitorFreight).where(VisitorFreight.public_token == raw, VisitorFreight.deleted == 0)
    row = db.scalar(stmt) if raw else None
    if row is None:
        raise BizException(R.VISITOR_PUBLIC_TOKEN_INVALID, "登记查询链接无效或已失效，请用「单号 + 手机号」重新查询")
    return row


# ---------------- 接收人解析（与访客被访人同口径） ----------------


def resolve_receiver(db: Session, receiver_name: str, receiver_dept: str = "") -> User:
    """手填接收人姓名 → 启用中的 `sys_user`（0 条 98016 / 重名不唯一 98017）。

    与 `public_service._resolve_host` 同口径 —— 不做独立的「校验接收人」端点（员工存在性探测）。
    """
    name = (receiver_name or "").strip()
    if not name:
        raise BizException(R.GENERIC_PARAM, "请填写接收人姓名")
    stmt = select(User).where(User.deleted == 0, User.status == "enabled", User.name == name)
    rows = list(db.scalars(stmt).all())
    if not rows:
        raise BizException(R.VISITOR_HOST_NOT_FOUND, "未找到该接收人，请确认姓名")
    if len(rows) > 1:
        dept = (receiver_dept or "").strip()
        if dept:
            rows = [u for u in rows if (u.dept_name or "") == dept]
        if len(rows) != 1:
            raise BizException(R.VISITOR_HOST_AMBIGUOUS, "存在同名接收人，请补充接收人部门")
    return rows[0]


# ---------------- 登记（对外 H5 / 内网共用） ----------------


def register(db: Session, body, *, source: str = "wechat", receiver: User | None = None) -> VisitorFreight:
    """创建货运登记单。`receiver` 已由调用方解析（对外 H5 走 `resolve_receiver`）。"""
    if not _PHONE_RE.match((body.shipper_phone or "").strip()):
        raise BizException(R.GENERIC_PARAM, "请填写正确的发货人手机号")
    if not (body.plate_no or "").strip():
        raise BizException(R.GENERIC_PARAM, "请填写货车车牌")
    if receiver is None:
        receiver = resolve_receiver(db, body.receiver_name, getattr(body, "receiver_dept", ""))

    row = VisitorFreight(
        freight_no="",
        shipper_company=(body.shipper_company or "").strip(),
        shipper_name=(body.shipper_name or "").strip(),
        shipper_phone=(body.shipper_phone or "").strip(),
        goods_name=(body.goods_name or "").strip(),
        receiver_user_id=receiver.id,
        receiver_name=receiver.name or receiver.username,
        plate_no=(body.plate_no or "").strip().upper(),
        driver_name=(getattr(body, "driver_name", "") or "").strip(),
        driver_phone=(getattr(body, "driver_phone", "") or "").strip(),
        source=source,
        status="registered",
        public_token=_new_public_token(db),
        remark=(getattr(body, "remark", "") or ""),
    )
    db.add(row)
    db.flush()  # SessionLocal(autoflush=False)：不 flush 后续 SELECT 看不到本行
    row.freight_no = next_no(db, "freight")
    return row


def notify_receiver(db: Session, row: VisitorFreight) -> None:
    """登记成功 → 通知接收人前来接车（站内通知；失败不阻断登记）。"""
    if not row.receiver_user_id:
        return
    from app.common.notify import notify

    notify(
        db,
        [row.receiver_user_id],
        title="货运车辆待接车",
        content=(
            f"发货单位 {row.shipper_company} 的货车 {row.plate_no} 已登记（{row.freight_no}），"
            f"司机证件与手机将在双墩路大门门卫处留存，请前往带车入园。"
        ),
        biz_type="visitor_freight",
        biz_id=row.id,
        link="/visitor/freights",
    )


# ---------------- 门岗手续与流转 ----------------


def deposit(
    db: Session,
    row: VisitorFreight,
    *,
    doc_type: str = "",
    doc_no: str = "",
    doc_deposited: bool | None = None,
    phone_deposited: bool | None = None,
    operator_name: str = "",
) -> VisitorFreight:
    """门岗留存：司机证件（三选一 + 证号登记）与手机。

    - 只在 `registered` 状态办理（接车后不再留存动作）；
    - 证件号落 AES-GCM 密文（域 `vis-freight-docno`），出参掩码；
    - 事件留痕写 `vis_access_log`（`credential_no` 位记货运单号）。
    """
    if row.status != "registered":
        raise BizException(R.VISITOR_INVALID_STATE, f"当前状态不允许办理门岗留存：{row.status}")

    from app.modules.visitor.models import VisitorAccessLog

    now = datetime.now()

    def _log(detail: str) -> None:
        db.add(
            VisitorAccessLog(
                visit_id=None,
                credential_id=None,
                credential_no=row.freight_no,
                visitor_name=row.driver_name or row.shipper_name,
                event_type="deposit",
                method="manual",
                result="pass",
                operator_name=operator_name,
                happened_at=now,
                detail=detail,
            )
        )

    doc_type = (doc_type or "").strip()
    doc_no = (doc_no or "").strip()
    if doc_type:
        if doc_type not in FREIGHT_DOC_TYPES:
            raise BizException(R.GENERIC_PARAM, "留存证件类型不正确")
        row.doc_type = doc_type
    if doc_no and doc_no != (row.doc_no or ""):
        row.doc_no = doc_no
    if doc_deposited is not None:
        target = 1 if doc_deposited else 0
        if target:
            # 接车闸门依赖这两个标志：留存证件必须登记证件类型与号码，不能空开关放行
            if not row.doc_type:
                raise BizException(R.GENERIC_PARAM, "请先选择留存证件类型")
            if not (row.doc_no or "").strip():
                raise BizException(R.GENERIC_PARAM, "请先登记留存证件号码")
        # 幂等：值没变不重写留存时间、不重复追加审计日志（重复保存会污染时间线）
        if int(row.doc_deposited or 0) != target:
            row.doc_deposited = target
            row.doc_deposited_at = now if doc_deposited else None
            _log("司机证件留存门卫" if doc_deposited else "司机证件取回")
    if phone_deposited is not None:
        target = 1 if phone_deposited else 0
        if int(row.phone_deposited or 0) != target:
            row.phone_deposited = target
            row.phone_deposited_at = now if phone_deposited else None
            _log("司机手机留存门卫" if phone_deposited else "司机手机取回")
    db.flush()
    return row


def escort(db: Session, row: VisitorFreight, *, operator_name: str = "") -> VisitorFreight:
    """收货人带车入园 → `escorted`。前置：证件与手机都已留存（公司规则：不留存不得入园）。"""
    if row.status != "registered":
        raise BizException(R.VISITOR_INVALID_STATE, f"当前状态不允许接车：{row.status}")
    if not row.doc_deposited or not row.phone_deposited:
        raise BizException(R.VISITOR_INVALID_STATE, "司机证件与手机尚未全部留存，不能带车入园")
    from app.modules.visitor.models import VisitorAccessLog

    now = datetime.now()
    row.status = "escorted"
    row.escorted_at = now
    db.add(
        VisitorAccessLog(
            visit_id=None,
            credential_id=None,
            credential_no=row.freight_no,
            visitor_name=row.driver_name or row.shipper_name,
            event_type="zone_enter",
            method="manual",
            result="pass",
            operator_name=operator_name,
            happened_at=now,
            detail=f"货运车辆 {row.plate_no} 由收货人 {row.receiver_name} 带入园",
        )
    )
    db.flush()
    return row


def leave(db: Session, row: VisitorFreight, *, operator_name: str = "") -> VisitorFreight:
    """车辆离场 → `left`；离场前取回证件与手机（留存标志清零并留痕）。"""
    if row.status != "escorted":
        raise BizException(R.VISITOR_INVALID_STATE, f"当前状态不允许登记离场：{row.status}")
    from app.modules.visitor.models import VisitorAccessLog

    now = datetime.now()
    row.status = "left"
    row.left_at = now
    if row.doc_deposited:
        row.doc_deposited = 0
        row.doc_deposited_at = None
    if row.phone_deposited:
        row.phone_deposited = 0
        row.phone_deposited_at = None
    db.add(
        VisitorAccessLog(
            visit_id=None,
            credential_id=None,
            credential_no=row.freight_no,
            visitor_name=row.driver_name or row.shipper_name,
            event_type="zone_leave",
            method="manual",
            result="pass",
            operator_name=operator_name,
            happened_at=now,
            direction="out",
            detail=f"货运车辆 {row.plate_no} 离场，证件与手机已取回",
        )
    )
    db.flush()
    return row


def cancel(db: Session, row: VisitorFreight, *, remark: str = "") -> VisitorFreight:
    """取消：仅 `registered`（接车前）允许。"""
    if row.status != "registered":
        raise BizException(R.VISITOR_INVALID_STATE, "只有已登记（未接车）的单据可以取消")
    row.status = "cancelled"
    if remark:
        row.remark = (row.remark + "\n" if row.remark else "") + f"[取消] {remark}"
    db.flush()
    return row


# ---------------- 对外查询 / 取消 ----------------


def lookup(db: Session, freight_no: str, phone: str) -> dict:
    """凭「单号 + 手机号」换令牌。未命中与手机号不符一律同一错误（防单号枚举，与访客同口径）。"""
    no = (freight_no or "").strip()
    ph = (phone or "").strip()
    row = (
        db.scalar(
            select(VisitorFreight).where(
                VisitorFreight.freight_no == no,
                VisitorFreight.shipper_phone == ph,
                VisitorFreight.deleted == 0,
            )
        )
        if no and ph
        else None
    )
    if row is None:
        raise BizException(R.VISITOR_PUBLIC_TOKEN_INVALID, "单号或手机号不正确，请核对后重试")
    if not row.public_token:
        row.public_token = _new_public_token(db)
        db.flush()
    return {"freightNo": row.freight_no, "token": row.public_token}


__all__ = [
    "FREIGHT_DOC_TYPE_CN",
    "FREIGHT_DOC_TYPES",
    "FREIGHT_STATUS_CN",
    "FREIGHT_STATUSES",
    "cancel",
    "deposit",
    "escort",
    "freight_by_token",
    "freight_out",
    "freight_public_out",
    "leave",
    "lookup",
    "notify_receiver",
    "register",
    "resolve_receiver",
]
