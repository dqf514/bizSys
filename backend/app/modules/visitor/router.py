"""访客与安全域（B3）路由，前缀 /api/v1/visitor。

合规审计日志（vis_access_log）**只提供查询与导出**，不提供任何 update / delete 接口。
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.hr.employee import mask_id_no
from app.modules.visitor import freight as fsvc
from app.modules.visitor import schemas as S
from app.modules.visitor import service as svc
from app.modules.visitor.models import (
    VisitorAccessLog,
    VisitorAlert,
    VisitorApproval,
    VisitorBlacklist,
    VisitorCredential,
    VisitorFreight,
    VisitorNda,
    VisitorSampleHandover,
    VisitorVipPass,
    VisitorVisit,
    VisitorZone,
)
from app.services.excel import export_xlsx_styled, now_filename
from app.services.numbering import next_no

router = APIRouter(prefix="/visitor", tags=["visitor"], route_class=EnvelopeRoute)

VISIT_EXPORT_COLS = [
    {"key": "visitNo", "label": "访客单号", "width": 18},
    {"key": "visitorName", "label": "访客姓名", "width": 12},
    {"key": "visitorCompany", "label": "访客单位", "width": 24},
    {"key": "visitorTypeText", "label": "访客类型", "width": 12},
    {"key": "hostName", "label": "被访人", "width": 12},
    {"key": "hostDeptName", "label": "被访部门", "width": 14},
    {"key": "zoneNames", "label": "授权区域", "width": 26},
    {"key": "purpose", "label": "来访事由", "width": 24},
    {"key": "planStart", "label": "计划进入", "width": 19},
    {"key": "planEnd", "label": "计划离开", "width": 19},
    {"key": "checkinAt", "label": "签入时间", "width": 19},
    {"key": "checkoutAt", "label": "签出时间", "width": 19},
    {"key": "statusText", "label": "状态", "width": 10},
]

LOG_EXPORT_COLS = [
    {"key": "happenedAt", "label": "事件时间", "width": 19},
    {"key": "visitorName", "label": "访客", "width": 12},
    {"key": "credentialNo", "label": "凭证编号", "width": 18},
    {"key": "zoneName", "label": "区域", "width": 16},
    {"key": "eventType", "label": "事件", "width": 14},
    {"key": "method", "label": "核验方式", "width": 12},
    {"key": "result", "label": "结果", "width": 8},
    {"key": "deviceId", "label": "设备号", "width": 14},
    {"key": "operatorName", "label": "操作人", "width": 12},
    {"key": "detail", "label": "明细", "width": 30},
]


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _out_visit(db: Session, v: VisitorVisit) -> dict:
    zones = svc.load_zones(db, svc._split_ids(v.zone_ids))
    return {
        "id": v.id,
        "visitNo": v.visit_no,
        "visitorName": v.visitor_name,
        "visitorCompany": v.visitor_company,
        "visitorType": v.visitor_type,
        "visitorTypeText": svc.VISITOR_TYPE_CN.get(v.visitor_type, v.visitor_type),
        # 证件号出参**一律掩码**（P1-3）；明文唯一出口是 GET /visitor/visits/{vid}/id-no
        "idNo": mask_id_no(v.id_no),
        "phone": v.phone,
        "plateNo": v.plate_no,
        "hostUserId": v.host_user_id,
        "hostName": v.host_name,
        "hostDeptId": v.host_dept_id,
        "hostDeptName": v.host_dept_name,
        "purpose": v.purpose,
        "source": v.source,
        "sourceText": svc.VISIT_SOURCE_CN.get(v.source, v.source),
        "zoneIds": v.zone_ids,
        "zoneNames": ",".join(z.name for z in zones),
        "escortNames": v.escort_names,
        "planStart": _t(v.plan_start),
        "planEnd": _t(v.plan_end),
        "checkinAt": _t(v.checkin_at),
        "checkoutAt": _t(v.checkout_at),
        "status": v.status,
        "statusText": svc.VISIT_STATUS_CN.get(v.status, v.status),
        # 提交走引擎后回写的流程实例 id（门户/内网提交响应都要能跳审批详情）
        "flowInstanceId": v.flow_instance_id or 0,
        "requiredLevels": v.required_levels,
        "approvedLevels": v.approved_levels,
        "ndaId": v.nda_id,
        "credentialId": v.credential_id,
        "credentialNo": v.credential_no,
        # 门岗手续（0.85.0）：证件 / 手机寄存与访客卡
        "idDeposit": bool(v.id_deposit),
        "idDepositedAt": _t(v.id_deposited_at),
        "phoneDeposit": bool(v.phone_deposit),
        "phoneDepositedAt": _t(v.phone_deposited_at),
        "cardNo": v.card_no,
        "cardIssuedAt": _t(v.card_issued_at),
        "cardReturnedAt": _t(v.card_returned_at),
        "staffId": v.staff_id,
        "customerId": v.customer_id,
        "customerName": v.customer_name,
        "remark": v.remark or "",
        "version": v.version,
        "createTime": _t(v.create_time),
        "updateTime": _t(v.update_time),
    }


def _out_zone(z: VisitorZone) -> dict:
    return {
        "id": z.id,
        "code": z.code,
        "name": z.name,
        "zoneType": z.zone_type,
        "zoneTypeText": svc.ZONE_TYPE_CN.get(z.zone_type, z.zone_type),
        "securityLevel": z.security_level,
        "needExtraApproval": bool(z.need_extra_approval),
        "needEscort": bool(z.need_escort),
        "needNda": bool(z.need_nda),
        "needDualPerson": bool(z.need_dual_person),
        "cameraControl": bool(z.camera_control),
        "deviceBinding": z.device_binding,
        "capacity": z.capacity,
        "status": z.status,
        "remark": z.remark or "",
        "createTime": _t(z.create_time),
    }


def _load_visit(db: Session, vid: int) -> VisitorVisit:
    v = db.get(VisitorVisit, vid)
    if not v or v.deleted:
        raise BizException(R.VISITOR_NOT_FOUND)
    return v


def _load_zone(db: Session, zid: int) -> VisitorZone:
    z = db.get(VisitorZone, zid)
    if not z or z.deleted:
        raise BizException(R.VISITOR_ZONE_NOT_FOUND)
    return z


# ---------------- 证件号明文唯一出口（P1-3） ----------------


def _reveal_id_no(
    db: Session,
    current: User,
    *,
    row,
    action: str,
    biz_type: str,
    detail: dict,
) -> dict:
    """证件号明文出口的统一实现。

    口径与 `hr/employee_router.py::get_employee_id_no` 完全一致：
    - 独立权限码 `visitor:idno:view`（需在 `seeds/init_data.py::MENU_TREE` 登记）；
    - **每次访问写 `sys_audit_log`**（`strict=True` —— 审计写失败直接回滚，
      宁可拒绝服务也不允许「查了明文却没留痕」）。
    """
    plain = row.id_no or ""
    audit(
        db,
        user_id=current.id,
        module="visitor",
        action=action,
        biz_type=biz_type,
        biz_id=row.id,
        field_name="id_no",
        old_value="",
        new_value=mask_id_no(plain),
        detail=detail,
        strict=True,
    )
    db.commit()
    return {"idNo": plain, "masked": mask_id_no(plain)}


@router.get("/visits/{vid}/id-no")
def get_visit_id_no(
    vid: int,
    current: User = Depends(require_perm("visitor:idno:view")),
    db: Session = Depends(get_db),
):
    """访客单证件号明文（唯一出口）。"""
    v = _load_visit(db, vid)
    return _reveal_id_no(
        db, current, row=v, action="visitor_visit_idno_view", biz_type="visitor_visit",
        detail={"visitNo": v.visit_no, "visitorName": v.visitor_name},
    )


@router.get("/nda/{nid}/id-no")
def get_nda_id_no(
    nid: int,
    current: User = Depends(require_perm("visitor:idno:view")),
    db: Session = Depends(get_db),
):
    """NDA 签署人证件号明文（唯一出口）。"""
    n = db.get(VisitorNda, nid)
    if not n or n.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "NDA 不存在")
    return _reveal_id_no(
        db, current, row=n, action="visitor_nda_idno_view", biz_type="visitor_nda",
        detail={"ndaNo": n.nda_no, "visitorName": n.visitor_name},
    )


@router.get("/blacklist/{bid}/id-no")
def get_blacklist_id_no(
    bid: int,
    current: User = Depends(require_perm("visitor:idno:view")),
    db: Session = Depends(get_db),
):
    """黑名单证件号明文（唯一出口）。"""
    b = db.get(VisitorBlacklist, bid)
    if not b or b.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "黑名单记录不存在")
    return _reveal_id_no(
        db, current, row=b, action="visitor_blacklist_idno_view", biz_type="visitor_blacklist",
        detail={"visitorName": b.visitor_name, "company": b.company},
    )


# ---------------- 区域管理 ----------------


@router.get("/zones")
def list_zones(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:zone:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorZone),
        VisitorZone,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["code", "name", "remark"],
        filter_cols={"status", "zone_type", "security_level"},
        sort_cols={"id", "code", "name", "zone_type", "security_level", "create_time"},
        default_sort=("id", "asc"),
    )
    rows = db.scalars(stmt).all()
    return {"items": [_out_zone(z) for z in rows], "total": total, "page": page, "size": size}


@router.get("/zones/counts")
def zone_counts(
    user: User = Depends(require_perm("visitor:zone:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorZone.status, func.count()).where(VisitorZone.deleted == 0).group_by(VisitorZone.status)
    ).all()
    data = {"enabled": 0, "disabled": 0}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.post("/zones", status_code=201)
def create_zone(
    body: S.ZoneIn,
    current: User = Depends(require_perm("visitor:zone:edit")),
    db: Session = Depends(get_db),
):
    exists = db.scalar(select(VisitorZone).where(VisitorZone.code == body.code, VisitorZone.deleted == 0))
    if exists:
        raise BizException(R.VISITOR_DUPLICATE, "区域编码已存在")
    z = VisitorZone(
        code=body.code,
        name=body.name,
        zone_type=body.zone_type,
        security_level=body.security_level,
        need_extra_approval=int(body.need_extra_approval),
        need_escort=int(body.need_escort),
        need_nda=int(body.need_nda),
        need_dual_person=int(body.need_dual_person),
        camera_control=int(body.camera_control),
        device_binding=body.device_binding,
        capacity=body.capacity,
        status=body.status,
        remark=body.remark,
    )
    db.add(z)
    db.flush()
    audit(
        db, user_id=current.id, module="visitor", action="zone_create",
        biz_type="visitor_zone", biz_id=z.id, detail={"code": z.code},
    )
    db.commit()
    return _out_zone(z)


@router.put("/zones/{zid}")
def update_zone(
    zid: int,
    body: S.ZoneIn,
    current: User = Depends(require_perm("visitor:zone:edit")),
    db: Session = Depends(get_db),
):
    z = _load_zone(db, zid)
    z.code = body.code
    z.name = body.name
    z.zone_type = body.zone_type
    z.security_level = body.security_level
    z.need_extra_approval = int(body.need_extra_approval)
    z.need_escort = int(body.need_escort)
    z.need_nda = int(body.need_nda)
    z.need_dual_person = int(body.need_dual_person)
    z.camera_control = int(body.camera_control)
    z.device_binding = body.device_binding
    z.capacity = body.capacity
    z.status = body.status
    z.remark = body.remark
    audit(
        db, user_id=current.id, module="visitor", action="zone_update",
        biz_type="visitor_zone", biz_id=z.id, detail={"code": z.code},
    )
    db.commit()
    return _out_zone(z)


@router.post("/zones/{zid}/toggle")
def toggle_zone(
    zid: int,
    status: str = Query(..., pattern="^(enabled|disabled)$"),
    current: User = Depends(require_perm("visitor:zone:edit")),
    db: Session = Depends(get_db),
):
    z = _load_zone(db, zid)
    z.status = status
    audit(
        db, user_id=current.id, module="visitor", action="zone_toggle",
        biz_type="visitor_zone", biz_id=z.id, detail={"status": status},
    )
    db.commit()
    return _out_zone(z)


@router.delete("/zones/{zid}")
def delete_zone(
    zid: int,
    current: User = Depends(require_perm("visitor:zone:edit")),
    db: Session = Depends(get_db),
):
    """逻辑删除：仍有在办访客单引用该区域时禁止删除。"""
    z = _load_zone(db, zid)
    active = db.scalars(
        select(VisitorVisit).where(
            VisitorVisit.deleted == 0,
            VisitorVisit.status.in_(("pending", "approved", "visiting")),
        )
    ).all()
    if any(str(z.id) in (v.zone_ids or "").split(",") for v in active):
        raise BizException(R.VISITOR_INVALID_STATE, "该区域仍有在办访客单，不能删除")
    recycle.soft_delete(db, VisitorZone, z, user=current, module="visitor", resource="VisitorZone")
    audit(
        db, user_id=current.id, module="visitor", action="zone_delete",
        biz_type="visitor_zone", biz_id=z.id, detail={"code": z.code},
    )
    db.commit()
    return {"id": zid}


# ---------------- 访客登记 ----------------


def _filtered_visits(db: Session, request: Request, page: PageParams):
    stmt = select(VisitorVisit)
    return apply_list_filters(
        stmt,
        VisitorVisit,
        request.query_params,
        db,
        page,
        search_cols=["visit_no", "visitor_name", "visitor_company", "phone", "plate_no", "host_name"],
        # **不要**把 id_no 放进 search_cols（P1-3）：列已改为 AES-GCM 密文（随机
        # nonce），SQL LIKE 既匹配不到也会把检索词当明文加密后比对 —— 恒不命中。
        filter_cols={"status", "visitor_type", "source", "host_user_id", "host_dept_id", "customer_id"},
        range_cols={"plan_start", "plan_end", "checkin_at", "create_time"},
        sort_cols={"id", "visit_no", "visitor_name", "status", "plan_start", "plan_end", "create_time"},
        default_sort=("id", "desc"),
    )


@router.get("/visits")
def list_visits(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:visit:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _filtered_visits(db, request, PageParams(page=page, size=size))
    rows = db.scalars(stmt).all()
    return {"items": [_out_visit(db, v) for v in rows], "total": total, "page": page, "size": size}


@router.get("/visits/counts")
def visit_counts(
    user: User = Depends(require_perm("visitor:visit:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorVisit.status, func.count()).where(VisitorVisit.deleted == 0).group_by(VisitorVisit.status)
    ).all()
    data = {s: 0 for s in svc.VISIT_STATUSES}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.get("/visits/stats")
def visit_stats(
    user: User = Depends(require_perm("visitor:visit:list")),
    db: Session = Depends(get_db),
):
    return svc.visitor_stats(db)


@router.get("/visits/{vid}")
def get_visit(
    vid: int,
    user: User = Depends(require_perm("visitor:visit:list")),
    db: Session = Depends(get_db),
):
    v = _load_visit(db, vid)
    data = _out_visit(db, v)
    approvals = db.scalars(
        select(VisitorApproval)
        .where(VisitorApproval.visit_id == vid, VisitorApproval.deleted == 0)
        .order_by(VisitorApproval.id.asc())
    ).all()
    data["approvals"] = [
        {
            "id": a.id,
            "level": a.level,
            "levelText": svc.APPROVAL_LEVEL_CN.get(a.level, a.level),
            "approverName": a.approver_name,
            "action": a.action,
            "comment": a.comment,
            "decidedAt": _t(a.decided_at),
        }
        for a in approvals
    ]
    handover = db.scalars(
        select(VisitorSampleHandover).where(VisitorSampleHandover.visit_id == vid, VisitorSampleHandover.deleted == 0)
    ).all()
    data["handovers"] = [
        {
            "id": h.id,
            "handoverNo": h.handover_no,
            "sampleNo": h.sample_no,
            "sampleName": h.sample_name,
            "handoverUserName": h.handover_user_name,
            "receiveUserName": h.receive_user_name,
            "handoverAt": _t(h.handover_at),
            "prototypeId": h.prototype_id,
            "prototypeCode": h.prototype_code or "",
        }
        for h in handover
    ]
    # 0.79.0 列表查看统一：补齐详情抽屉 Tab 陈列的四组关联数据。
    # ⚠️ 凭证**不下发 `code`**（凭证载荷是敏感项，只出编号 —— 与列表出参同口径）。
    ndas = db.scalars(
        select(VisitorNda)
        .where(VisitorNda.visit_id == vid, VisitorNda.deleted == 0)
        .order_by(VisitorNda.id.desc())
    ).all()
    data["ndas"] = [
        {
            "id": n.id,
            "ndaNo": n.nda_no,
            "title": n.title,
            "visitorName": n.visitor_name,
            "signedAt": _t(n.signed_at),
            "status": n.status,
        }
        for n in ndas
    ]
    creds = db.scalars(
        select(VisitorCredential)
        .where(VisitorCredential.visit_id == vid, VisitorCredential.deleted == 0)
        .order_by(VisitorCredential.id.desc())
    ).all()
    data["credentials"] = [
        {
            "id": c.id,
            "credentialNo": c.credential_no,
            "credentialType": c.credential_type,
            "credentialTypeText": svc.CREDENTIAL_TYPE_CN.get(c.credential_type, c.credential_type),
            "validFrom": _t(c.valid_from),
            "validTo": _t(c.valid_to),
            "usedCount": c.used_count,
            "status": c.status,
        }
        for c in creds
    ]
    # 通行记录是只追加合规表（无 deleted 列），取最近 20 条
    logs = db.scalars(
        select(VisitorAccessLog)
        .where(VisitorAccessLog.visit_id == vid)
        .order_by(VisitorAccessLog.happened_at.desc(), VisitorAccessLog.id.desc())
        .limit(20)
    ).all()
    data["accessLogs"] = [
        {
            "id": lg.id,
            "eventType": lg.event_type,
            "zoneName": lg.zone_name,
            "result": lg.result,
            "happenedAt": _t(lg.happened_at),
        }
        for lg in logs
    ]
    alerts = db.scalars(
        select(VisitorAlert)
        .where(VisitorAlert.visit_id == vid, VisitorAlert.deleted == 0)
        .order_by(VisitorAlert.id.desc())
    ).all()
    data["alerts"] = [
        {
            "id": a.id,
            "alertType": a.alert_type,
            "alertTypeText": svc.ALERT_TYPE_CN.get(a.alert_type, a.alert_type),
            "level": a.level,
            "message": a.message,
            "occurredAt": _t(a.occurred_at),
            "status": a.status,
        }
        for a in alerts
    ]
    return data


@router.post("/visits", status_code=201)
def create_visit(
    body: S.VisitIn,
    current: User = Depends(require_perm("visitor:visit:create")),
    db: Session = Depends(get_db),
):
    """多渠道统一登记入口（网页 / 微信 / 小程序 / 员工邀请 / 前台现场）。"""
    levels = svc.required_levels(db, svc._split_ids(body.zone_ids))
    # 0.85.0：预约人资格校验（给了 host_user_id 才校验；纯文本被访人无法判定资格，不拦）
    if body.host_user_id:
        host_u = db.get(User, body.host_user_id)
        if host_u and not host_u.deleted:
            svc.assert_host_can_book(db, host_u, bool(body.plate_no))
    v = VisitorVisit(
        visit_no="",
        visitor_name=body.visitor_name,
        visitor_company=body.visitor_company,
        visitor_type=body.visitor_type,
        id_no=body.id_no,
        phone=body.phone,
        plate_no=body.plate_no,
        host_user_id=body.host_user_id,
        host_name=body.host_name,
        host_dept_id=body.host_dept_id,
        host_dept_name=body.host_dept_name,
        purpose=body.purpose,
        source=body.source,
        zone_ids=body.zone_ids,
        escort_names=body.escort_names,
        plan_start=body.plan_start,
        plan_end=body.plan_end,
        status="pending",
        required_levels=",".join(levels),
        staff_id=body.staff_id,
        customer_id=body.customer_id,
        customer_name=body.customer_name,
        remark=body.remark,
    )
    db.add(v)
    db.flush()
    v.visit_no = next_no(db, "visit")
    audit(
        db, user_id=current.id, module="visitor", action="visit_create",
        biz_type="visitor_visit", biz_id=v.id, detail={"visitor": v.visitor_name, "source": v.source},
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/{vid}/submit")
def submit_visit(
    vid: int,
    current: User = Depends(require_perm("visitor:visit:submit")),
    db: Session = Depends(get_db),
):
    """内网访客单提交审批（L17）。

    `registry.BINDINGS` 里的 `visitor_visit` 此前**只对门户侧生效**（`portal/visit_service.py`
    建单即 `submit_flow`），内网创建的访客单是死条目 —— 前端只能把按钮文案改成「保存」，
    审批走域内遗留链（host → dept → 敏感区域）。这既让「流程设置」里配的访客流程对内网
    单据完全无效，也违背 ADR-0004「单一审批引擎」的意图。

    参数口径照抄门户侧（`portal/visit_service.py::create_visit`）：`FORM_USER` /
    `FORM_ROLE` / `FORM_DEPT_LEADER` 节点按 `variables` 里的 `hostUserId` / `hostDeptId`
    解析审批人，因此这两个变量必须给全。
    """
    from app.modules.approval import registry

    v = _load_visit(db, vid)
    zones = svc.load_zones(db, svc._split_ids(v.zone_ids))
    host = db.get(User, v.host_user_id) if v.host_user_id else None
    instance, _row = registry.submit_flow(
        db,
        "visitor_visit",
        vid,
        title=f"访客预约 {v.visit_no} · {v.visitor_name}",
        initiator=current,
        variables={
            "hostUserId": v.host_user_id or 0,
            "hostDeptId": (host.dept_id if host else v.host_dept_id) or 0,
            "hostName": v.host_name or "",
            "securityLevel": max((z.security_level or 1) for z in zones) if zones else 1,
            "zoneIds": svc._split_ids(v.zone_ids),
            "customerId": v.customer_id or 0,
        },
        form_snapshot={
            "visitNo": v.visit_no,
            "visitorName": v.visitor_name,
            "visitorCompany": v.visitor_company or "",
            "hostName": v.host_name or "",
            "hostDeptName": v.host_dept_name or "",
            "purpose": v.purpose or "",
            "planStart": _t(v.plan_start),
            "planEnd": _t(v.plan_end),
            "zoneNames": ",".join(z.name for z in zones),
        },
    )
    audit(
        db, user_id=current.id, module="visitor", action="visit_submit",
        biz_type="visitor_visit", biz_id=vid,
        detail={"visitNo": v.visit_no, "instanceId": instance.id if instance else 0, "passThrough": instance is None},
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/{vid}/approve")
def approve_visit(
    vid: int,
    body: S.VisitApprovalIn,
    current: User = Depends(require_perm("visitor:visit:review")),
    db: Session = Depends(get_db),
):
    """逐级审批（被访人 / 部门 / 敏感区域）—— **域内遗留审批链**。

    F6 / P2：访客单接入通用审批引擎后，这条遗留链就是**绕过已配置流程的后门**。
    旧守卫只在 `v.flow_instance_id` 有值时生效 —— 内网创建的访客单 `flow_instance_id`
    恒为空，于是「流程已启用」时内部单据仍可走遗留链审批，管理员在「流程设置」里
    配的访客流程被完全绕过（违背 ADR-0004 单一引擎意图）。

    现在：**只要流程总开关启用，就禁止遗留链**（不管有没有 flow_instance_id），
    内网单据必须先 `POST /visits/{id}/submit` 走流程；开关关闭才恢复域内审批链。
    """
    from app.modules.approval import registry

    v = _load_visit(db, vid)
    if registry.flow_enabled(db, "visitor_visit"):
        raise BizException(
            R.APPROVAL_INVALID_STATE,
            "访客预约已启用审批流程，请先提交审批并在审批中心处理",
        )
    svc.approve_visit(
        db,
        v,
        body.level,
        body.action,
        body.comment,
        current.id,
        current.name or current.username,
    )
    audit(
        db, user_id=current.id, module="visitor", action=f"visit_{body.action}",
        biz_type="visitor_visit", biz_id=vid, detail={"status": v.status, "comment": body.comment},
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/{vid}/checkin")
def check_in(
    vid: int,
    body: S.VisitCheckIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    v = _load_visit(db, vid)
    try:
        svc.check_in(db, v, body.method, body.device_id, body.credential_no, current.name or current.username)
    except BizException:
        # 拒绝放行也要留痕（黑名单命中 / 越权 / 超时窗），先提交再抛错
        db.commit()
        raise
    audit(
        db, user_id=current.id, module="visitor", action="visit_checkin",
        biz_type="visitor_visit", biz_id=vid, detail={"method": body.method},
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/{vid}/checkout")
def check_out(
    vid: int,
    body: S.VisitCheckIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    v = _load_visit(db, vid)
    svc.check_out(db, v, body.method, body.device_id, current.name or current.username)
    audit(
        db, user_id=current.id, module="visitor", action="visit_checkout",
        biz_type="visitor_visit", biz_id=vid,
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/{vid}/frontdesk")
def frontdesk(
    vid: int,
    body: S.VisitFrontdeskIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """门岗手续（0.85.0）：身份证留存/取回、手机保密套寄存/取回、访客卡发放/回收。

    复用门岗签到的权限码 `visitor:visit:checkin`（不新增权限码）；
    当前状态存 `vis_visit`，事件留痕写 `vis_access_log`（只追加）。
    """
    v = _load_visit(db, vid)
    svc.frontdesk_action(
        db, v,
        id_deposit=body.id_deposit,
        phone_deposit=body.phone_deposit,
        card_no=body.card_no,
        card_return=body.card_return,
        operator_name=current.name or current.username,
    )
    audit(
        db, user_id=current.id, module="visitor", action="visit_frontdesk",
        biz_type="visitor_visit", biz_id=vid,
        detail={"idDeposit": body.id_deposit, "phoneDeposit": body.phone_deposit, "cardReturn": body.card_return},
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/guard/scan-checkin")
def guard_scan_checkin(
    body: S.GuardScanIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """门岗扫码签到（0.85.0）：扫访客出示的凭证二维码 → 解析凭证码 → 定位单据 → 签到。

    二维码载荷是短链（`qr.credential_payload`），扫码枪键盘模拟会把整段打进输入框；
    也兼容直接粘贴裸凭证码。校验口径与手动签到完全一致（黑名单 / 时间窗 / 凭证有效性）。
    """
    code = svc.credential_code_from_payload(body.payload)
    if not code:
        raise BizException(R.GENERIC_PARAM, "二维码内容为空，无法识别")
    cred = db.scalar(
        select(VisitorCredential).where(VisitorCredential.code == code, VisitorCredential.deleted == 0)
    )
    if not cred:
        raise BizException(R.VISITOR_CREDENTIAL_INVALID, "未识别的通行二维码，请让访客刷新页面后重试")
    v = _load_visit(db, cred.visit_id)
    try:
        svc.check_in(
            db, v, "qrcode", "scan", cred.credential_no, current.name or current.username
        )
    except BizException:
        # 拒绝放行也要留痕，先提交再抛错（与手动签到同口径）
        db.commit()
        raise
    audit(
        db, user_id=current.id, module="visitor", action="visit_checkin",
        biz_type="visitor_visit", biz_id=v.id, detail={"method": "qrcode", "via": "scan"},
    )
    db.commit()
    return _out_visit(db, v)


# ---------------- VIP 通行卡（0.86.0） ----------------
# 公司访客逻辑场景 3：办公室发放、一定期限、客户自持；车辆进员工停车场、人员进可进入区域。
# 静态路径（/counts /verify）必须声明在 /{pid} 之前。


class _StatusStripParams:
    """`status=expired` 时对 `apply_list_filters` 隐藏 status 参数。

    过滤器有内建的「status 单独放行」（`status != all` 即叠加 `status == <值>` 等值条件），
    而 `expired` 是**读时状态**（库里没有该值）—— 不隐藏的话两个条件互斥，结果恒为空集。
    过期条件由本路由自行下推（status == active AND valid_to < now）。
    """

    def __init__(self, params, drop_status: bool):
        self._params = params
        self._drop = drop_status

    def get(self, key, default=None):
        if self._drop and key == "status":
            return default
        return self._params.get(key, default)


def _vip_zone_ids(db: Session, raw: list[int]) -> str:
    """区域 id 列表校验（存在且启用）→ 逗号串；空列表放行（不限区域=仅大门与停车场口径由区域配置表达）。"""
    if not raw:
        return ""
    rows = list(
        db.scalars(
            select(VisitorZone).where(
                VisitorZone.id.in_(raw), VisitorZone.deleted == 0, VisitorZone.status == "enabled"
            )
        ).all()
    )
    if len(rows) != len(set(raw)):
        raise BizException(R.VISITOR_ZONE_NOT_FOUND, "存在不可用的区域")
    return ",".join(str(z.id) for z in rows)


def _ensure_card_no_free(db: Session, card_no: str, exclude_id: int = 0) -> str:
    """实体卡号唯一（非空时）：核验按卡号定位，重复会让门岗核验命中任意一张。"""
    card = (card_no or "").strip()
    if not card:
        return ""
    stmt = select(VisitorVipPass.id).where(VisitorVipPass.deleted == 0, VisitorVipPass.card_no == card)
    if exclude_id:
        stmt = stmt.where(VisitorVipPass.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.VISITOR_DUPLICATE, f"实体卡号 {card} 已被占用")
    return card


def _load_vip(db: Session, pid: int) -> VisitorVipPass:
    row = db.get(VisitorVipPass, pid)
    if not row or row.deleted:
        raise BizException(R.VISITOR_NOT_FOUND)
    return row


@router.get("/vip-passes/counts")
def vip_pass_counts(
    user: User = Depends(require_perm("visitor:vip:list")),
    db: Session = Depends(get_db),
):
    """各状态计数（含 all 与读时过期的 expired）。"""
    now = datetime.now()
    rows = db.execute(
        select(VisitorVipPass.status, func.count())
        .where(VisitorVipPass.deleted == 0)
        .group_by(VisitorVipPass.status)
    ).all()
    counts = {s: 0 for s in ("active", "expired", "suspended", "revoked")}
    total = 0
    for status, n in rows:
        counts[status] = int(n)
        total += int(n)
    expired = db.scalar(
        select(func.count())
        .select_from(VisitorVipPass)
        .where(
            VisitorVipPass.deleted == 0,
            VisitorVipPass.status == "active",
            VisitorVipPass.valid_to.is_not(None),
            VisitorVipPass.valid_to < now,
        )
    )
    counts["expired"] = int(expired or 0)
    # 过期是读时状态：active 口径扣除已过期（与列表 status=active 的过滤保持同一口径）
    counts["active"] = max(counts["active"] - counts["expired"], 0)
    counts["all"] = total
    return counts


@router.get("/vip-passes")
def list_vip_passes(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:vip:list")),
    db: Session = Depends(get_db),
):
    stmt = select(VisitorVipPass).where(VisitorVipPass.deleted == 0)
    # status=expired 是读时状态（库里没有该值）→ 单独下推条件；status 列不进 filter_cols 避免重复过滤
    status_q = (request.query_params.get("status") or "").strip()
    now = datetime.now()
    if status_q == "expired":
        stmt = stmt.where(
            VisitorVipPass.status == "active",
            VisitorVipPass.valid_to.is_not(None),
            VisitorVipPass.valid_to < now,
        )
    elif status_q == "active":
        # 读时过期不算「有效」：active = 状态 active 且未过期
        stmt = stmt.where(
            VisitorVipPass.status == "active",
            or_(VisitorVipPass.valid_to.is_(None), VisitorVipPass.valid_to >= now),
        )
    elif status_q and status_q != "all":
        stmt = stmt.where(VisitorVipPass.status == status_q)
    stmt, total = apply_list_filters(
        stmt,
        VisitorVipPass,
        _StatusStripParams(request.query_params, status_q == "expired"),
        db,
        PageParams(page=page, size=size),
        search_cols=["pass_no", "holder_name", "card_no", "plate_no", "customer_name", "holder_phone"],
        filter_cols={"custody"},
        range_cols={"valid_from", "valid_to"},
        sort_cols={"id", "pass_no", "valid_from", "valid_to", "status"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return {"items": [svc.vip_out(db, r) for r in rows], "total": total, "page": page, "size": size}


@router.post("/vip-passes/verify")
def verify_vip_pass(
    body: S.VipPassVerifyIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """门岗核验 VIP 卡（卡号或编号）：放行与否 + 审计留痕（vis_access_log 只追加）。"""
    result = svc.verify_vip(
        db, body.identifier, device_id=body.device_id, operator_name=current.name or current.username
    )
    audit(
        db, user_id=current.id, module="visitor", action="vip_verify",
        biz_type="visitor_vip", detail={"passNo": result.get("passNo", ""), "pass": result["pass"]},
    )
    db.commit()
    return result


@router.post("/vip-passes", status_code=201)
def create_vip_pass(
    body: S.VipPassIn,
    current: User = Depends(require_perm("visitor:vip:create")),
    db: Session = Depends(get_db),
):
    if body.valid_from and body.valid_to and body.valid_to <= body.valid_from:
        raise BizException(R.GENERIC_PARAM, "失效时间必须晚于生效时间")
    card_no = _ensure_card_no_free(db, body.card_no)
    row = VisitorVipPass(
        pass_no="",
        holder_name=body.holder_name,
        holder_phone=body.holder_phone,
        id_type=body.id_type or "",
        id_no=body.id_no or "",
        customer_id=body.customer_id,
        customer_name=body.customer_name,
        card_no=card_no,
        custody=body.custody,
        plate_no=body.plate_no,
        zone_ids=_vip_zone_ids(db, body.zone_ids),
        valid_from=body.valid_from,
        valid_to=body.valid_to,
        status="active",
        issued_by_id=current.id,
        issued_by_name=current.name or current.username,
        remark=body.remark,
    )
    db.add(row)
    db.flush()
    row.pass_no = next_no(db, "visitor_vip")
    audit(
        db, user_id=current.id, module="visitor", action="vip_create",
        biz_type="visitor_vip", biz_id=row.id, detail={"passNo": row.pass_no, "holder": row.holder_name},
    )
    db.commit()
    return svc.vip_out(db, row)


@router.put("/vip-passes/{pid}")
def update_vip_pass(
    pid: int,
    body: S.VipPassIn,
    current: User = Depends(require_perm("visitor:vip:edit")),
    db: Session = Depends(get_db),
):
    row = _load_vip(db, pid)
    if body.valid_from and body.valid_to and body.valid_to <= body.valid_from:
        raise BizException(R.GENERIC_PARAM, "失效时间必须晚于生效时间")
    card_no = _ensure_card_no_free(db, body.card_no, exclude_id=pid)
    # 编号与发放人不允许改（pass_no 是审计锚点）
    row.holder_name = body.holder_name
    row.holder_phone = body.holder_phone
    # 证件字段是合并语义：前端回显的是掩码，未传 / None = 保持原值（不能拿掩码/空串覆盖）
    if body.id_type is not None:
        row.id_type = body.id_type
    if body.id_no is not None:
        row.id_no = body.id_no
    row.customer_id = body.customer_id
    row.customer_name = body.customer_name
    row.card_no = card_no
    row.custody = body.custody
    row.plate_no = body.plate_no
    row.zone_ids = _vip_zone_ids(db, body.zone_ids)
    row.valid_from = body.valid_from
    row.valid_to = body.valid_to
    row.remark = body.remark
    audit(db, user_id=current.id, module="visitor", action="vip_update", biz_type="visitor_vip", biz_id=pid)
    db.commit()
    return svc.vip_out(db, row)


@router.post("/vip-passes/{pid}/toggle")
def toggle_vip_pass(
    pid: int,
    status: str = Query(..., pattern="^(active|suspended|revoked)$"),
    current: User = Depends(require_perm("visitor:vip:edit")),
    db: Session = Depends(get_db),
):
    """停用 / 恢复 / 作废。作废不可逆（恢复只能新建）。"""
    row = _load_vip(db, pid)
    if row.status == "revoked" and status != "revoked":
        raise BizException(R.VISITOR_INVALID_STATE, "已作废的 VIP 卡不可恢复，请新建")
    row.status = status
    audit(
        db, user_id=current.id, module="visitor", action="vip_toggle",
        biz_type="visitor_vip", biz_id=pid, detail={"status": status},
    )
    db.commit()
    return svc.vip_out(db, row)


@router.delete("/vip-passes/{pid}")
def delete_vip_pass(
    pid: int,
    current: User = Depends(require_perm("visitor:vip:delete")),
    db: Session = Depends(get_db),
):
    row = _load_vip(db, pid)
    recycle.soft_delete(db, VisitorVipPass, row, user=current, module="visitor", resource="VipPass")
    audit(db, user_id=current.id, module="visitor", action="vip_delete", biz_type="visitor_vip", biz_id=pid)
    db.commit()
    return {"id": pid}


# ---------------- 货运车辆登记（0.87.0） ----------------
# 公司访客逻辑场景 4：发货人 H5 登记 → 司机证件/手机门卫留存（车辆不得直接入园）→ 收货人带车入园 → 离场。
# 门岗动作（留存/接车/离场）复用 `visitor:visit:checkin`；纯门岗账号另授 `visitor:freight:list` 看列表。
# 静态路径（/counts）必须声明在 /{fid} 之前。


def _load_freight(db: Session, fid: int) -> VisitorFreight:
    row = db.get(VisitorFreight, fid)
    if not row or row.deleted:
        raise BizException(R.VISITOR_NOT_FOUND)
    return row


@router.get("/freights/counts")
def freight_counts(
    user: User = Depends(require_perm("visitor:freight:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorFreight.status, func.count())
        .where(VisitorFreight.deleted == 0)
        .group_by(VisitorFreight.status)
    ).all()
    counts = {s: 0 for s in fsvc.FREIGHT_STATUSES}
    total = 0
    for status, n in rows:
        counts[status] = int(n)
        total += int(n)
    counts["all"] = total
    return counts


@router.get("/freights")
def list_freights(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:freight:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorFreight),
        VisitorFreight,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=[
            "freight_no",
            "shipper_company",
            "shipper_name",
            "goods_name",
            "plate_no",
            "receiver_name",
            "driver_name",
        ],
        filter_cols={"status"},
        range_cols={"create_time", "escorted_at", "left_at"},
        sort_cols={"id", "freight_no", "create_time", "status"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return {"items": [fsvc.freight_out(db, r) for r in rows], "total": total, "page": page, "size": size}


@router.post("/freights", status_code=201)
def create_freight(
    body: S.FreightIn,
    current: User = Depends(require_perm("visitor:freight:create")),
    db: Session = Depends(get_db),
):
    """内网录入货运登记（前台/办公室代录）。接收人给了 id 用 id，否则按姓名解析。"""
    receiver = None
    if body.receiver_user_id:
        receiver = db.get(User, body.receiver_user_id)
        if not receiver or receiver.deleted:
            raise BizException(R.GENERIC_NOT_FOUND, "接收人不存在")
    row = fsvc.register(db, body, source="web", receiver=receiver)
    fsvc.notify_receiver(db, row)
    audit(
        db, user_id=current.id, module="visitor", action="freight_create",
        biz_type="visitor_freight", biz_id=row.id,
        detail={"freightNo": row.freight_no, "plate": row.plate_no},
    )
    db.commit()
    return fsvc.freight_out(db, row)


@router.post("/freights/{fid}/deposit")
def freight_deposit(
    fid: int,
    body: S.FreightDepositIn,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """门岗留存：司机证件（身份证/驾驶证/行驶证）与手机。事件留痕只追加。"""
    row = _load_freight(db, fid)
    fsvc.deposit(
        db, row,
        doc_type=body.doc_type,
        doc_no=body.doc_no,
        doc_deposited=body.doc_deposited,
        phone_deposited=body.phone_deposited,
        operator_name=current.name or current.username,
    )
    audit(
        db, user_id=current.id, module="visitor", action="freight_deposit",
        biz_type="visitor_freight", biz_id=fid,
        detail={"docDeposited": body.doc_deposited, "phoneDeposited": body.phone_deposited},
    )
    db.commit()
    return fsvc.freight_out(db, row)


@router.post("/freights/{fid}/escort")
def freight_escort(
    fid: int,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """收货人带车入园（前置：证件与手机均已留存）。"""
    row = _load_freight(db, fid)
    fsvc.escort(db, row, operator_name=current.name or current.username)
    audit(
        db, user_id=current.id, module="visitor", action="freight_escort",
        biz_type="visitor_freight", biz_id=fid, detail={"plate": row.plate_no},
    )
    db.commit()
    return fsvc.freight_out(db, row)


@router.post("/freights/{fid}/leave")
def freight_leave(
    fid: int,
    current: User = Depends(require_perm("visitor:visit:checkin")),
    db: Session = Depends(get_db),
):
    """车辆离场（证件与手机自动登记取回）。"""
    row = _load_freight(db, fid)
    fsvc.leave(db, row, operator_name=current.name or current.username)
    audit(
        db, user_id=current.id, module="visitor", action="freight_leave",
        biz_type="visitor_freight", biz_id=fid, detail={"plate": row.plate_no},
    )
    db.commit()
    return fsvc.freight_out(db, row)


@router.post("/freights/{fid}/cancel")
def freight_cancel(
    fid: int,
    body: S.PublicFreightCancelIn,
    current: User = Depends(require_perm("visitor:freight:edit")),
    db: Session = Depends(get_db),
):
    row = _load_freight(db, fid)
    fsvc.cancel(db, row, remark=body.remark)
    audit(db, user_id=current.id, module="visitor", action="freight_cancel", biz_type="visitor_freight", biz_id=fid)
    db.commit()
    return fsvc.freight_out(db, row)


@router.delete("/freights/{fid}")
def delete_freight(
    fid: int,
    current: User = Depends(require_perm("visitor:freight:delete")),
    db: Session = Depends(get_db),
):
    row = _load_freight(db, fid)
    recycle.soft_delete(db, VisitorFreight, row, user=current, module="visitor", resource="Freight")
    audit(db, user_id=current.id, module="visitor", action="freight_delete", biz_type="visitor_freight", biz_id=fid)
    db.commit()
    return {"id": fid}


@router.post("/visits/{vid}/cancel")
def cancel_visit(
    vid: int,
    current: User = Depends(require_perm("visitor:visit:review")),
    db: Session = Depends(get_db),
):
    v = _load_visit(db, vid)
    if v.status not in ("pending", "approved"):
        raise BizException(R.VISITOR_INVALID_STATE, "当前状态不允许取消")
    v.status = "cancelled"
    svc.revoke_credential(db, v)
    audit(
        db, user_id=current.id, module="visitor", action="visit_cancel",
        biz_type="visitor_visit", biz_id=vid,
    )
    db.commit()
    return _out_visit(db, v)


@router.post("/visits/export")
def export_visits(
    request: Request,
    current: User = Depends(require_perm("visitor:visit:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _filtered_visits(db, request, SimpleNamespace(page=1, size=100_000))
    rows = db.scalars(stmt).all()
    payload_rows = [_out_visit(db, v) for v in rows]
    payload = export_xlsx_styled(payload_rows, VISIT_EXPORT_COLS, "visitor_visits")
    audit(
        db, user_id=current.id, module="visitor", action="visit_export",
        detail={"count": len(payload_rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('visitor_visits')}"},
    )


# ---------------- 通行凭证 ----------------


@router.get("/credentials")
def list_credentials(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:credential:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorCredential),
        VisitorCredential,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["credential_no", "visitor_name"],
        filter_cols={"status", "credential_type", "visit_id"},
        range_cols={"valid_from", "valid_to"},
        sort_cols={"id", "credential_no", "status", "valid_from", "valid_to"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    items = [
        {
            "id": c.id,
            "credentialNo": c.credential_no,
            "visitId": c.visit_id,
            "visitorName": c.visitor_name,
            "credentialType": c.credential_type,
            "credentialTypeText": svc.CREDENTIAL_TYPE_CN.get(c.credential_type, c.credential_type),
            "zoneIds": c.zone_ids,
            "zoneNames": svc.zone_names(db, svc._split_ids(c.zone_ids)),
            "validFrom": _t(c.valid_from),
            "validTo": _t(c.valid_to),
            "status": c.status,
            "code": c.code,
            "usedAt": _t(c.used_at),
            "usedCount": c.used_count,
            "createTime": _t(c.create_time),
        }
        for c in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/credentials/verify")
def verify_credential(
    body: S.CredentialVerifyIn,
    current: User = Depends(require_perm("visitor:credential:verify")),
    db: Session = Depends(get_db),
):
    """门禁 / 闸机 / 梯控核验（放行与否 + 审计留痕）。"""
    result = svc.verify_credential(db, body.credential_no, body.zone_id, body.method, body.device_id, body.direction)
    audit(
        db, user_id=current.id, module="visitor", action="credential_verify",
        biz_type="visitor_credential", biz_id=None,
        detail={"credentialNo": body.credential_no, "pass": result["pass"]},
    )
    db.commit()
    return result


@router.post("/credentials/{cid}/revoke")
def revoke_credential(
    cid: int,
    current: User = Depends(require_perm("visitor:credential:edit")),
    db: Session = Depends(get_db),
):
    c = db.get(VisitorCredential, cid)
    if not c or c.deleted:
        raise BizException(R.VISITOR_CREDENTIAL_INVALID, "凭证不存在")
    c.status = "revoked"
    audit(
        db, user_id=current.id, module="visitor", action="credential_revoke",
        biz_type="visitor_credential", biz_id=cid, detail={"credentialNo": c.credential_no},
    )
    db.commit()
    return {"id": cid, "status": c.status}


# ---------------- 合规审计（只读） ----------------


@router.get("/access-logs")
def list_access_logs(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:audit:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorAccessLog),
        VisitorAccessLog,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["visitor_name", "credential_no", "zone_name", "device_id", "detail"],
        filter_cols={"event_type", "result", "method", "visit_id", "zone_id"},
        range_cols={"happened_at", "create_time"},
        sort_cols={"id", "happened_at", "event_type", "result"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    items = [
        {
            "id": r.id,
            "visitId": r.visit_id,
            "credentialNo": r.credential_no,
            "visitorName": r.visitor_name,
            "zoneId": r.zone_id,
            "zoneName": r.zone_name,
            "direction": r.direction,
            "eventType": r.event_type,
            "method": r.method,
            "result": r.result,
            "deviceId": r.device_id,
            "operatorName": r.operator_name,
            "happenedAt": _t(r.happened_at),
            "detail": r.detail,
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/access-logs/summary")
def access_log_summary(
    request: Request,
    days: int = Query(7, ge=1, le=180),
    user: User = Depends(require_perm("visitor:audit:report")),
    db: Session = Depends(get_db),
):
    """应急报表：按天 / 区域 / 事件类型聚合。"""
    since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    since = since - timedelta(days=days - 1)
    rows = db.execute(
        select(
            func.date_format(VisitorAccessLog.happened_at, "%Y-%m-%d").label("d"),
            VisitorAccessLog.event_type,
            VisitorAccessLog.result,
            func.count(),
        )
        .where(VisitorAccessLog.happened_at >= since)
        .group_by("d", VisitorAccessLog.event_type, VisitorAccessLog.result)
    ).all()
    byDay: dict[str, int] = {}
    byEvent: dict[str, int] = {}
    denied = 0
    for d, event_type, result, n in rows:
        byDay[d] = byDay.get(d, 0) + n
        byEvent[event_type] = byEvent.get(event_type, 0) + n
        if result == "deny":
            denied += n
    return {
        "days": days,
        "since": since.strftime("%Y-%m-%d"),
        "total": sum(byDay.values()),
        "denied": denied,
        "byDay": byDay,
        "byEvent": byEvent,
    }


@router.post("/access-logs/export")
def export_access_logs(
    request: Request,
    current: User = Depends(require_perm("visitor:audit:export")),
    db: Session = Depends(get_db),
):
    """应急报表导出（审计日志只读导出，保留期 ≥180 天）。"""
    stmt, _ = apply_list_filters(
        select(VisitorAccessLog),
        VisitorAccessLog,
        request.query_params,
        db,
        SimpleNamespace(page=1, size=100_000),
        search_cols=["visitor_name", "credential_no", "zone_name", "device_id", "detail"],
        filter_cols={"event_type", "result", "method", "visit_id", "zone_id"},
        range_cols={"happened_at", "create_time"},
        sort_cols={"id", "happened_at"},
        default_sort=("id", "asc"),
    )
    rows = db.scalars(stmt).all()
    payload_rows = [
        {
            "happenedAt": _t(r.happened_at),
            "visitorName": r.visitor_name,
            "credentialNo": r.credential_no,
            "zoneName": r.zone_name,
            "eventType": r.event_type,
            "method": r.method,
            "result": r.result,
            "deviceId": r.device_id,
            "operatorName": r.operator_name,
            "detail": r.detail,
        }
        for r in rows
    ]
    payload = export_xlsx_styled(payload_rows, LOG_EXPORT_COLS, "visitor_access_logs")
    audit(
        db, user_id=current.id, module="visitor", action="access_log_export",
        detail={"count": len(payload_rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('visitor_access_logs')}"},
    )


# ---------------- 预警 ----------------


@router.get("/alerts")
def list_alerts(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:alert:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorAlert),
        VisitorAlert,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["message", "zone_name"],
        filter_cols={"alert_type", "status", "level", "visit_id"},
        range_cols={"occurred_at", "create_time"},
        sort_cols={"id", "alert_type", "status", "level", "occurred_at"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    items = [
        {
            "id": a.id,
            "visitId": a.visit_id,
            "alertType": a.alert_type,
            "alertTypeText": svc.ALERT_TYPE_CN.get(a.alert_type, a.alert_type),
            "level": a.level,
            "zoneId": a.zone_id,
            "zoneName": a.zone_name,
            "message": a.message,
            "occurredAt": _t(a.occurred_at),
            "status": a.status,
            "handledByName": a.handled_by_name,
            "handledAt": _t(a.handled_at),
            "handleRemark": a.handle_remark or "",
        }
        for a in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/alerts/counts")
def alert_counts(
    user: User = Depends(require_perm("visitor:alert:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorAlert.status, func.count()).where(VisitorAlert.deleted == 0).group_by(VisitorAlert.status)
    ).all()
    data = {"open": 0, "handled": 0, "ignored": 0}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.post("/alerts/scan")
def scan_overdue(
    current: User = Depends(require_perm("visitor:alert:handle")),
    db: Session = Depends(get_db),
):
    """滞留扫描（可由定时任务或门禁回写触发）。"""
    n = svc.scan_overdue(db)
    audit(db, user_id=current.id, module="visitor", action="overdue_scan", detail={"count": n})
    db.commit()
    return {"scanned": n}


@router.post("/alerts/{aid}/handle")
def handle_alert(
    aid: int,
    body: S.AlertHandleIn,
    current: User = Depends(require_perm("visitor:alert:handle")),
    db: Session = Depends(get_db),
):
    a = db.get(VisitorAlert, aid)
    if not a or a.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "预警不存在")
    a.status = body.status
    a.handle_remark = body.handle_remark
    a.handled_by = current.id
    a.handled_by_name = current.name or current.username
    a.handled_at = datetime.now()
    audit(
        db, user_id=current.id, module="visitor", action="alert_handle",
        biz_type="visitor_alert", biz_id=aid, detail={"status": body.status},
    )
    db.commit()
    return {"id": aid, "status": a.status}


# ---------------- NDA ----------------


def _out_nda(n: VisitorNda) -> dict:
    return {
        "id": n.id,
        "ndaNo": n.nda_no,
        "title": n.title,
        "template": n.template,
        "visitorName": n.visitor_name,
        "visitorCompany": n.visitor_company,
        "signerTitle": n.signer_title,
        # 证件号出参**一律掩码**（P1-3）；明文唯一出口是 GET /visitor/nda/{nid}/id-no
        "idNo": mask_id_no(n.id_no),
        "signedAt": _t(n.signed_at),
        "evidenceHash": n.evidence_hash,
        "signedById": n.signed_by_id,
        "signedByName": n.signed_by_name or "",
        "signedIp": n.signed_ip or "",
        "signAlg": n.sign_alg or "",
        "signVersion": n.sign_version or "",
        "validFrom": _t(n.valid_from),
        "validTo": _t(n.valid_to),
        "status": n.status,
        "visitId": n.visit_id,
        "staffId": n.staff_id,
        "remark": n.remark or "",
        "createTime": _t(n.create_time),
    }


@router.get("/nda")
def list_nda(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:nda:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorNda),
        VisitorNda,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["nda_no", "visitor_name", "visitor_company", "title"],
        filter_cols={"status", "template", "visit_id", "staff_id"},
        range_cols={"signed_at", "create_time"},
        sort_cols={"id", "nda_no", "visitor_name", "signed_at", "status"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return {"items": [_out_nda(n) for n in rows], "total": total, "page": page, "size": size}


@router.get("/nda/counts")
def nda_counts(
    user: User = Depends(require_perm("visitor:nda:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorNda.status, func.count()).where(VisitorNda.deleted == 0).group_by(VisitorNda.status)
    ).all()
    data = {"signed": 0, "expired": 0, "revoked": 0}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.post("/nda", status_code=201)
def sign_nda(
    body: S.NdaIn,
    current: User = Depends(require_perm("visitor:nda:sign")),
    db: Session = Depends(get_db),
):
    nda = svc.sign_nda(db, body, current.name or current.username, signed_by_id=current.id)
    audit(
        db, user_id=current.id, module="visitor", action="nda_sign",
        biz_type="visitor_nda", biz_id=nda.id,
        detail={
            "visitor": nda.visitor_name,
            "hash": nda.evidence_hash[:16],
            "alg": nda.sign_alg,
            "signedIp": nda.signed_ip,
        },
    )
    db.commit()
    return _out_nda(nda)


@router.get("/nda/{nid}/verify")
def verify_nda(
    nid: int,
    user: User = Depends(require_perm("visitor:nda:list")),
    db: Session = Depends(get_db),
):
    """NDA 验签（B9 合规 2.4）：签名与内容一致性 + 存量行口径说明。"""
    n = db.get(VisitorNda, nid)
    if not n or n.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "NDA 不存在")
    result = svc.verify_nda_signature(n)
    if not result["valid"] and result["verdict"] == "invalid":
        audit(
            db, user_id=user.id, module="visitor", action="nda_verify",
            biz_type="visitor_nda", biz_id=nid,
            detail={"verdict": result["verdict"], "reason": result["reason"]},
            strict=False,
        )
        db.commit()
    return {"id": n.id, "ndaNo": n.nda_no, **result}


@router.post("/nda/{nid}/revoke")
def revoke_nda(
    nid: int,
    current: User = Depends(require_perm("visitor:nda:sign")),
    db: Session = Depends(get_db),
):
    n = db.get(VisitorNda, nid)
    if not n or n.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "NDA 不存在")
    n.status = "revoked"
    audit(
        db, user_id=current.id, module="visitor", action="nda_revoke",
        biz_type="visitor_nda", biz_id=nid,
    )
    db.commit()
    return _out_nda(n)


# ---------------- 黑名单 ----------------


def _out_black(b: VisitorBlacklist) -> dict:
    return {
        "id": b.id,
        "visitorName": b.visitor_name,
        # 证件号出参**一律掩码**（P1-3）；明文唯一出口是 GET /visitor/blacklist/{bid}/id-no
        "idNo": mask_id_no(b.id_no),
        "phone": b.phone,
        "company": b.company,
        "reason": b.reason,
        "effectiveFrom": _t(b.effective_from),
        "effectiveTo": _t(b.effective_to),
        "source": b.source,
        "status": b.status,
        "remark": b.remark or "",
        "createTime": _t(b.create_time),
    }


@router.get("/blacklist")
def list_blacklist(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:blacklist:list")),
    db: Session = Depends(get_db),
):
    stmt, total = apply_list_filters(
        select(VisitorBlacklist),
        VisitorBlacklist,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["visitor_name", "phone", "company", "reason"],
        # **不要**把 id_no 放进 search_cols（P1-3）：列已改为 AES-GCM 密文，不可 SQL 比对。
        filter_cols={"status", "source"},
        range_cols={"effective_from", "effective_to", "create_time"},
        sort_cols={"id", "visitor_name", "status", "create_time"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    return {"items": [_out_black(b) for b in rows], "total": total, "page": page, "size": size}


@router.get("/blacklist/counts")
def blacklist_counts(
    user: User = Depends(require_perm("visitor:blacklist:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(VisitorBlacklist.status, func.count())
        .where(VisitorBlacklist.deleted == 0)
        .group_by(VisitorBlacklist.status)
    ).all()
    data = {"enabled": 0, "disabled": 0}
    data.update({s: n for s, n in rows})
    data["all"] = sum(data.values())
    return data


@router.post("/blacklist", status_code=201)
def create_blacklist(
    body: S.BlacklistIn,
    current: User = Depends(require_perm("visitor:blacklist:edit")),
    db: Session = Depends(get_db),
):
    b = VisitorBlacklist(
        visitor_name=body.visitor_name,
        id_no=body.id_no,
        phone=body.phone,
        company=body.company,
        reason=body.reason,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
        source=body.source,
        status=body.status,
        remark=body.remark,
    )
    db.add(b)
    db.flush()
    audit(
        db, user_id=current.id, module="visitor", action="blacklist_create",
        biz_type="visitor_blacklist", biz_id=b.id, detail={"name": b.visitor_name},
    )
    db.commit()
    return _out_black(b)


@router.put("/blacklist/{bid}")
def update_blacklist(
    bid: int,
    body: S.BlacklistIn,
    current: User = Depends(require_perm("visitor:blacklist:edit")),
    db: Session = Depends(get_db),
):
    b = db.get(VisitorBlacklist, bid)
    if not b or b.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "黑名单记录不存在")
    b.visitor_name = body.visitor_name
    b.id_no = body.id_no
    b.phone = body.phone
    b.company = body.company
    b.reason = body.reason
    b.effective_from = body.effective_from
    b.effective_to = body.effective_to
    b.source = body.source
    b.status = body.status
    b.remark = body.remark
    audit(
        db, user_id=current.id, module="visitor", action="blacklist_update",
        biz_type="visitor_blacklist", biz_id=bid,
    )
    db.commit()
    return _out_black(b)


@router.post("/blacklist/{bid}/toggle")
def toggle_blacklist(
    bid: int,
    status: str = Query(..., pattern="^(enabled|disabled)$"),
    current: User = Depends(require_perm("visitor:blacklist:edit")),
    db: Session = Depends(get_db),
):
    b = db.get(VisitorBlacklist, bid)
    if not b or b.deleted:
        raise BizException(R.VISITOR_NOT_FOUND, "黑名单记录不存在")
    b.status = status
    audit(
        db, user_id=current.id, module="visitor", action="blacklist_toggle",
        biz_type="visitor_blacklist", biz_id=bid, detail={"status": status},
    )
    db.commit()
    return _out_black(b)


# ---------------- 样品 / 样车交接 ----------------


@router.get("/handovers")
def list_handovers(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("visitor:handover:list")),
    db: Session = Depends(get_db),
):
    """交接记录查询（可按样品编号 / 条码反查）。"""
    stmt, total = apply_list_filters(
        select(VisitorSampleHandover),
        VisitorSampleHandover,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["handover_no", "sample_no", "sample_name", "barcode", "handover_user_name"],
        filter_cols={"visit_id", "sample_type", "status", "prototype_id"},
        range_cols={"handover_at", "create_time"},
        sort_cols={"id", "handover_no", "sample_no", "handover_at"},
        default_sort=("id", "desc"),
    )
    rows = db.scalars(stmt).all()
    items = [
        {
            "id": h.id,
            "handoverNo": h.handover_no,
            "visitId": h.visit_id,
            "sampleNo": h.sample_no,
            "sampleName": h.sample_name,
            "barcode": h.barcode,
            "sampleType": h.sample_type,
            "qty": h.qty,
            "handoverUserName": h.handover_user_name,
            "receiveUserName": h.receive_user_name,
            "handoverAt": _t(h.handover_at),
            "prototypeId": h.prototype_id,
            "prototypeCode": h.prototype_code or "",
            "status": h.status,
            "remark": h.remark or "",
        }
        for h in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/handovers", status_code=201)
def create_handover(
    body: S.HandoverIn,
    current: User = Depends(require_perm("visitor:handover:create")),
    db: Session = Depends(get_db),
):
    """样品 / 样车交接登记（与访客单联动，可反查）。"""
    visit = db.get(VisitorVisit, body.visit_id) if body.visit_id else None
    if body.visit_id and (not visit or visit.deleted):
        raise BizException(R.VISITOR_NOT_FOUND)
    row = svc.create_handover(db, body, visit)
    audit(
        db, user_id=current.id, module="visitor", action="handover_create",
        biz_type="visitor_handover", biz_id=row.id,
        detail={"sampleNo": row.sample_no, "visitId": row.visit_id},
    )
    db.commit()
    return {
        "id": row.id,
        "handoverNo": row.handover_no,
        "visitId": row.visit_id,
        "sampleNo": row.sample_no,
        "sampleName": row.sample_name,
        "barcode": row.barcode,
        "sampleType": row.sample_type,
        "qty": row.qty,
        "handoverUserName": row.handover_user_name,
        "receiveUserName": row.receive_user_name,
        "handoverAt": _t(row.handover_at),
        "prototypeId": row.prototype_id,
        "prototypeCode": row.prototype_code or "",
        "status": row.status,
        "remark": row.remark or "",
    }


# ---------------- 对外自助预约（0.44.0）：邀请链接 + 门岗看板 ----------------


def _public_base_url(request: Request) -> str:
    """对外 H5 的站点根地址：配置优先，否则取请求来源（与门户 `_base_url` 同口径）。"""
    from app.core.config import settings

    if settings.portal_base_url:
        return settings.portal_base_url
    return str(request.base_url).rstrip("/")


@router.post("/invites")
def create_invite(
    request: Request,
    current: User = Depends(require_perm("visitor:visit:create")),
):
    """生成**本人**的访客邀请链接（发微信给来访者，被访人预填并锁定）。

    令牌是无状态 HMAC（`visitor/invite.py`，7 天自然过期，**不可提前作废**）——
    它只负责预填，真正的闸门是「被访人审批」。
    """
    from app.modules.visitor import invite

    token, exp = invite.make_token(current.id)
    url = f"{_public_base_url(request)}/v/apply?invite={token}"
    return {
        "url": url,
        "expireAt": datetime.fromtimestamp(exp).strftime("%Y-%m-%d %H:%M:%S"),
        "hostName": current.name or current.username,
    }


@router.get("/guard/board")
def guard_board(
    scope: str = Query("today", pattern="^(today|tomorrow|all)$"),
    date: str = Query("", max_length=10, description="基准日 YYYY-MM-DD，留空取今天"),
    status: str = Query("", max_length=16),
    user: User = Depends(require_perm("visitor:guard:view")),
    db: Session = Depends(get_db),
):
    """门岗看板：今天 / 明天 / 全部的预约，大字 + 直接签到签离。

    **不复用 `GET /visitor/visits`** —— 那是 `visitor:visit:list` 的分页列表（含证件号掩码、
    导出列），门岗只要「这批人是谁 + 现在能不能签」。签到 / 签离仍走
    `POST /visitor/visits/{vid}/checkin|checkout`（`visitor:visit:checkin`）。
    """
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if date:
        try:
            base = datetime.strptime(date, "%Y-%m-%d")
        except ValueError as exc:
            raise BizException(R.GENERIC_PARAM, "日期格式应为 YYYY-MM-DD") from exc

    conds = [VisitorVisit.deleted == 0]
    if scope != "all":
        day = base if scope == "today" else base + timedelta(days=1)
        conds += [VisitorVisit.plan_start >= day, VisitorVisit.plan_start < day + timedelta(days=1)]

    # 计数在 status 过滤与 500 条明细上限**之前**统计（页签要显示各状态数量；
    # 用 SQL 聚合而不是数明细行，否则预约量超过 500 的日期页签计数偏低）
    counts = {s: 0 for s in svc.VISIT_STATUSES}
    total = 0
    for st, n in db.execute(
        select(VisitorVisit.status, func.count()).where(*conds).group_by(VisitorVisit.status)
    ).all():
        counts[st] = counts.get(st, 0) + int(n)
        total += int(n)
    counts["all"] = total

    rows = list(db.scalars(select(VisitorVisit).where(*conds).order_by(VisitorVisit.plan_start.asc()).limit(500)).all())
    if status:
        rows = [v for v in rows if v.status == status]

    items = [
        {
            "id": v.id,
            "visitNo": v.visit_no,
            "visitorName": v.visitor_name,
            "visitorCompany": v.visitor_company,
            "visitorType": v.visitor_type,
            "visitorTypeText": svc.VISITOR_TYPE_CN.get(v.visitor_type, v.visitor_type),
            "phone": v.phone,
            "plateNo": v.plate_no,
            "companionCount": v.companion_count,
            "companionNames": v.companion_names,
            "hostName": v.host_name,
            "hostDeptName": v.host_dept_name,
            "purpose": v.purpose,
            "zoneNames": svc.zone_names(db, svc._split_ids(v.zone_ids)),
            "planStart": _t(v.plan_start),
            "planEnd": _t(v.plan_end),
            "status": v.status,
            "statusText": svc.VISIT_STATUS_CN.get(v.status, v.status),
            "credentialNo": v.credential_no,
            "checkinAt": _t(v.checkin_at),
            "checkoutAt": _t(v.checkout_at),
            # 门岗手续（0.85.0）
            "idDeposit": bool(v.id_deposit),
            "idDepositedAt": _t(v.id_deposited_at),
            "phoneDeposit": bool(v.phone_deposit),
            "phoneDepositedAt": _t(v.phone_deposited_at),
            "cardNo": v.card_no,
            "cardIssuedAt": _t(v.card_issued_at),
            "cardReturnedAt": _t(v.card_returned_at),
        }
        for v in rows
    ]
    return {"items": items, "counts": counts, "scope": scope, "date": base.strftime("%Y-%m-%d")}
