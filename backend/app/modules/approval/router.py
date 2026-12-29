"""审批中心与流程定义路由 /api/v1/approval。"""

import json
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import SUPER_ROLE, get_current_user, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.approval import packages, registry, service
from app.modules.approval.schemas import (
    AddSignIn,
    CommentIn,
    DefinitionIn,
    FlowSuggestIn,
    PreviewIn,
    TransferIn,
    WithdrawIn,
)
from app.modules.auth.models import User
from app.services.excel import export_xlsx_styled, now_filename

router = APIRouter(prefix="/approval", tags=["approval"], route_class=EnvelopeRoute)

_BIZ_TYPE_CN = {
    "contract": "合同",
    "task": "任务",
    "report": "报告",
    "invoice": "开票申请",
    "settlement": "结算",
    "oa": "OA申请",
    # —— F5 新接入的单据 ——
    "project": "项目立项",
    "timesheet": "工时填报",
    "asset_disposal": "资产处置",
    "asset_receipt": "到货验收",
    "payment": "回款复核",
    "report_seal": "报告用章",
    "purchase_request": "采购申请",
    "purchase_contract": "采购合同",
    "tender_award": "招标定标",
    "sales_quotation": "销售报价",
}

_DONE_ACTION_CN = {"agree": "已同意", "reject": "已驳回", "transfer": "已转办", "add_sign": "已加签"}

_INSTANCE_STATUS_CN = {"running": "审批中", "approved": "已通过", "rejected": "已驳回", "withdrawn": "已撤回"}

TASK_EXPORT_COLS = [
    {"key": "title", "label": "标题", "width": 36},
    {"key": "bizType", "label": "业务类型", "width": 12},
    {"key": "nodeName", "label": "节点", "width": 16},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "initiatorName", "label": "发起人", "width": 12},
    {"key": "assigneeName", "label": "处理人", "width": 12},
    {"key": "comment", "label": "意见", "width": 24},
    {"key": "createTime", "label": "发起时间", "width": 19},
    {"key": "actedAt", "label": "处理时间", "width": 19},
]


def _user_or_404(db: Session, user_id: int) -> User:
    u = db.scalar(select(User).where(User.id == user_id, User.deleted == 0))
    if not u or u.status != "enabled":
        raise BizException(R.GENERIC_NOT_FOUND, f"用户不存在或已停用：{user_id}")
    return u


# --- 待办 / 时间线（登录即可用，页签按本人过滤） ---


def _biz_type_label_map() -> dict[str, str]:
    labels: dict[str, str] = {"oa": "OA申请"}
    for b in registry.BINDINGS:
        labels[b.biz_type] = b.label
    labels.update(_BIZ_TYPE_CN)
    labels["oa"] = "OA申请"
    return labels


@router.get("/biz-types")
def list_biz_types(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """审批业务类型下拉目录（覆盖全部已登记 FlowBinding 业务类型，不再写死 9 类）。"""
    labels = _biz_type_label_map()
    preferred = [
        "oa",
        "contract",
        "task",
        "report",
        "invoice",
        "purchase_request",
        "purchase_contract",
        "tender_award",
        "sales_quotation",
    ]
    ordered = [k for k in preferred if k in labels]
    ordered += sorted((k for k in labels if k not in preferred), key=lambda k: labels[k])
    return [{"value": k, "label": labels[k]} for k in ordered]


@router.get("/tasks")
def list_tasks(
    tab: str = Query("todo", pattern="^(todo|done|initiated)$"),
    q: str = Query("", max_length=64),
    sort: str = Query("", max_length=50),
    biz_type: str = Query("", alias="bizType", max_length=32),
    instance_id: int = Query(0, alias="instanceId", ge=0),
    biz_block: str = Query("", alias="bizBlock", max_length=64),
    view_scope: str = Query("mine", alias="viewScope", max_length=16),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """审批中心列表；`bizType` 限定业务类型（原 OA「与我相关」页即 `bizType=oa`，已并入本端点）。

    `instanceId`（N4 / 0.43.0）只对 `todo` 页签生效：工作台「我今天要做的」点审批待办时
    用它精确定位那条待办（深链 `?instanceId=`），**仍限定 `assignee_id = 我`**。
    """
    return service.list_tasks(
        db,
        user,
        PageParams(page=page, size=size),
        tab,
        biz_type=biz_type or None,
        sort=sort,
        q=q,
        instance_id=instance_id or None,
        biz_block=biz_block or None,
        view_scope=view_scope,
    )


@router.get("/tasks/counts")
def task_counts(
    biz_type: str = Query("", alias="bizType", max_length=32),
    biz_block: str = Query("", alias="bizBlock", max_length=64),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """审批页签计数（todo/done/initiated/cc）；`bizType` / `bizBlock` 限定时同步过滤计数。"""
    return service.task_counts(db, user, biz_type=biz_type or None, biz_block=biz_block or None)


@router.get("/tasks/export")
def export_tasks(
    tab: str = Query("todo", pattern="^(todo|done|initiated)$"),
    q: str = Query("", max_length=64),
    biz_type: str = Query("", alias="bizType", max_length=32),
    biz_block: str = Query("", alias="bizBlock", max_length=64),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """审批中心导出（与 /tasks 同为登录可用，复用 list_tasks 过滤）。"""
    data = service.list_tasks(
        db,
        user,
        SimpleNamespace(page=1, size=100_000),
        tab,
        biz_type=biz_type or None,
        q=q,
        biz_block=biz_block or None,
    )
    rows = []
    for item in data["items"]:
        item = dict(item)
        item["bizType"] = _biz_type_label_map().get(item["bizType"], item["bizType"])
        if tab == "todo":
            item["status"] = item.get("statusText") or "待审批"
        elif tab == "done":
            item["status"] = _DONE_ACTION_CN.get(item.get("action", ""), item.get("action", ""))
        else:
            item["status"] = _INSTANCE_STATUS_CN.get(item["status"], item["status"])
        rows.append(item)
    payload = export_xlsx_styled(rows, TASK_EXPORT_COLS, f"approval_{tab}")
    record(db, user_id=user.id, module="approval", action="tasks_export", detail={"tab": tab, "count": len(rows)})
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename(f'approval_{tab}')}"},
    )


@router.get("/instances/{instance_id}")
def instance_detail(
    instance_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.assert_instance_access(db, instance_id, user)
    data = service.instance_snapshot(db, instance_id, viewer=user)
    if not data:
        raise BizException(R.GENERIC_NOT_FOUND)
    service.mark_instance_seen(db, instance_id, user)  # 发起人查看 → 未读角标清零
    db.commit()
    data["timeline"] = service.instance_timeline(db, instance_id)["records"]
    return data


@router.post("/instances/{instance_id}/ai-assist")
def instance_ai_assist(
    instance_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """AI 审批助手：要点/历史对比/风险/意见草稿（仅实例相关人；建议不落库）。"""
    from app.modules.approval import ai_assist

    result = ai_assist.ai_assist(db, user, instance_id)
    record(db, user_id=user.id, module="approval", action="ai_assist", biz_id=instance_id)
    db.commit()
    return result


@router.get("/instances/{instance_id}/timeline")
def timeline_by_instance(
    instance_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.assert_instance_access(db, instance_id, user)
    return service.instance_timeline(db, instance_id)


@router.get("/instances/{biz_type}/{biz_id}/timeline")
def instance_timeline(
    biz_type: str,
    biz_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = service.latest_instance(db, biz_type, biz_id)
    if inst:
        service.assert_instance_access(db, inst.id, user)
    return service.timeline(db, biz_type, biz_id)


@router.post("/tasks/{task_id}/approve")
def approve(
    task_id: int,
    body: CommentIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    comment = body.comment if body else ""
    signature = body.comment_signature if body else ""
    if body and body.form_data is not None:
        from app.modules.oa import service as oa_service

        oa_service.update_form_data_at_task(db, task_id, user, body.form_data)
    inst = service.approve(db, task_id, user, comment, signature)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="approve",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"taskId": task_id, "comment": comment, "signed": bool(signature)},
    )
    db.commit()
    return {"instanceId": inst.id, "status": inst.status}


@router.post("/tasks/{task_id}/reject")
def reject(
    task_id: int,
    body: CommentIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = service.reject(db, task_id, user, body.comment, body.comment_signature)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="reject",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"taskId": task_id, "comment": body.comment, "signed": bool(body.comment_signature)},
    )
    db.commit()
    return {"instanceId": inst.id, "status": inst.status}


@router.post("/tasks/{task_id}/transfer")
def transfer(
    task_id: int,
    body: TransferIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    to_user = _user_or_404(db, body.to_user_id)
    inst = service.transfer(db, task_id, user, to_user, body.comment)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="transfer",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"taskId": task_id, "to": to_user.username},
    )
    db.commit()
    return {"instanceId": inst.id, "status": inst.status}


@router.post("/tasks/{task_id}/add-sign")
def add_sign(
    task_id: int,
    body: AddSignIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    approver = _user_or_404(db, body.approver_id)
    inst = service.add_sign(db, task_id, user, approver, body.comment)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="add_sign",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"taskId": task_id, "approver": approver.username},
    )
    db.commit()
    return {"instanceId": inst.id, "status": inst.status}


@router.post("/instances/{instance_id}/withdraw")
def withdraw(
    instance_id: int,
    body: WithdrawIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inst = service.withdraw(db, instance_id, user, body.comment if body else "")
    record(
        db,
        user_id=user.id,
        module="approval",
        action="withdraw",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"instanceId": instance_id},
    )
    db.commit()
    return {"instanceId": inst.id, "status": inst.status}


@router.post("/instances/{instance_id}/urge")
def urge_instance(
    instance_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """催办（0.62.0，FB202612170001 §2.5 P1-5）：发起人本人（或超管）给当前待办审批人发站内通知。

    不改变流程状态。同一实例**每小时只能催一次** —— 以 `sys_notify` 的催办记录为时间窗，
    防刷屏。OA / 采购单据另有各自业务页的催办入口（同语义），本端点是审批中心的通用入口。
    外部门户发起人（initiator_id=0）不会出现在「我发起的」页签，也走不到这里。
    """
    from sqlalchemy import func, text  # noqa: PLC0415

    from app.common import notify as notify_svc  # noqa: PLC0415
    from app.modules.admin.models import Notify  # noqa: PLC0415
    from app.modules.approval.models import ApprovalInstance, ApprovalTask  # noqa: PLC0415

    inst = db.get(ApprovalInstance, instance_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    roles = set(getattr(user, "role_codes", None) or [])
    if not (inst.initiator_id == user.id or SUPER_ROLE in roles):
        raise BizException(R.AUTH_FORBIDDEN, "仅发起人或管理人员可催办", http_status=403)
    if inst.status != "running":
        raise BizException(R.APPROVAL_INVALID_STATE, "仅审批中的实例可催办")
    tasks = db.scalars(
        select(ApprovalTask).where(
            ApprovalTask.instance_id == inst.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    ).all()
    if not tasks:
        raise BizException(R.APPROVAL_NO_TODO, "当前无待办审批人")
    # 一小时限流窗口**两边都用数据库时钟**：`create_time` 是 `server_default=func.now()`
    # 落的（DB 时钟），与 Python `datetime.now()` 混比会随时区/时钟偏移整体失效
    # （部署环境实测 MySQL UTC vs 应用 UTC+8 差 8 小时，窗口永远不命中）。
    recent = db.scalar(
        select(Notify.id)
        .where(
            Notify.biz_type == "approval_urge",
            Notify.biz_id == inst.id,
            Notify.deleted == 0,
            Notify.create_time >= func.now() - text("INTERVAL 1 HOUR"),
        )
        .limit(1)
    )
    if recent:
        raise BizException(R.GENERIC_PARAM, "一小时之内已催办过，请稍后再催")
    oldest = min(tasks, key=lambda t: t.create_time)
    # 滞留时长按数据库时钟算（与 create_time 的 server_default 同一时钟，避免时区偏移）
    db_now = db.scalar(select(func.now()))
    elapsed_h = max((db_now - oldest.create_time).total_seconds() / 3600, 0.0)
    elapsed_text = f"{elapsed_h / 24:.1f} 天" if elapsed_h >= 48 else f"{elapsed_h:.0f} 小时"
    title = f"催办：{inst.title or inst.biz_type}"
    content = f"单据已在节点「{tasks[0].node_name or '审批'}」滞留约 {elapsed_text}，请尽快处理。"[:500]
    urged = notify_svc.notify(
        db,
        [t.assignee_id for t in tasks],
        title,
        content,
        biz_type="approval_urge",
        biz_id=inst.id,
        link="/approval",
    )
    record(
        db,
        user_id=user.id,
        module="approval",
        action="approval_urge",
        biz_type=inst.biz_type,
        biz_id=inst.biz_id,
        detail={"instanceId": inst.id, "urged": urged},
    )
    db.commit()
    return {"instanceId": inst.id, "urged": urged}


# --- 抄送我的 / 分支预览 ---


@router.get("/cc")
def list_cc(
    unread: int = Query(0, ge=0, le=1),
    q: str = Query("", max_length=64),
    sort: str = Query("", max_length=50),
    biz_type: str = Query("", alias="bizType", max_length=32),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    biz_block: str = Query("", alias="bizBlock", max_length=64),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.list_cc(
        db,
        user,
        PageParams(page=page, size=size),
        unread_only=bool(unread),
        biz_type=biz_type or None,
        sort=sort,
        q=q,
        biz_block=biz_block or None,
    )


@router.post("/cc/{cc_id}/read")
def mark_cc_read(
    cc_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.mark_cc_read(db, cc_id, user)
    db.commit()
    return {"id": cc_id}


@router.post("/preview")
def preview_route(
    body: PreviewIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.preview(db, body.definition_code, body.variables, draft_nodes=body.nodes, user_id=user.id)


# --- 流程定义管理（admin:flow:*） ---


@router.get("/definitions", dependencies=[Depends(require_perm("admin:flow:list"))])
def list_definitions(db: Session = Depends(get_db)):
    return service.list_definitions(db)


@router.post("/definitions/ai-suggest")
def suggest_definition(
    body: FlowSuggestIn,
    user: User = Depends(require_perm("admin:flow:edit")),
    db: Session = Depends(get_db),
):
    """AI 建议审批链（不落库）：按业务类型+金额/分类+角色与同类流程生成节点建议，人工采纳才生效。"""
    from app.modules.approval import flow_suggest

    return flow_suggest.ai_suggest(db, user, body.biz_type, body.name, body.amount, body.category)


@router.post("/definitions", dependencies=[Depends(require_perm("admin:flow:edit"))])
def create_definition(
    body: DefinitionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = service.create_definition(db, body)
    record(db, user_id=user.id, module="approval", action="create_definition", detail={"code": body.code})
    db.commit()
    return data


@router.put("/definitions/{def_id}", dependencies=[Depends(require_perm("admin:flow:edit"))])
def update_definition(
    def_id: int,
    body: DefinitionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = service.update_definition(db, def_id, body)
    record(
        db, user_id=user.id, module="approval", action="update_definition", biz_id=def_id, detail={"code": body.code}
    )
    db.commit()
    return data


@router.delete("/definitions/{def_id}", dependencies=[Depends(require_perm("admin:flow:edit"))])
def delete_definition(
    def_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    disabled = service.delete_definition(db, def_id, user=user)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="disable_definition" if disabled else "delete_definition",
        biz_id=def_id,
    )
    db.commit()
    return {"disabled": disabled}


@router.get("/flow-capabilities")
def flow_capabilities(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """流程能力清单（F5）：登录用户可读。

    单据页据此决定展示「提交审批」还是「人工直通」入口 —— 流程开关关闭时
    单据不进入审批中，直接落到通过态；开关打开则必须走审批。
    """
    return {"items": registry.capabilities_out(db)}


# --- 流程包 JSON 化导入导出（E1：批量迁移用） ---


@router.get("/packages/export-all")
def export_all_packages(
    biz_type: str = Query("", max_length=32),
    user: User = Depends(require_perm("admin:flow:export")),
    db: Session = Depends(get_db),
):
    """导出全部流程包（JSON 文件下载）—— schema `bizsys.flowpackage/v1`。"""
    payload = packages.export_all(db, biz_type)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="flow_packages_export",
        detail={"bizType": biz_type, "count": len(payload["packages"])},
    )
    db.commit()
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": (f"attachment; filename*=UTF-8''{now_filename('flow_packages', ext='json')}")},
    )


@router.get("/definitions/{code}/package")
def export_one_package(
    code: str,
    user: User = Depends(require_perm("admin:flow:export")),
    db: Session = Depends(get_db),
):
    """导出单个流程包（按流程定义 code）。"""
    payload = packages.export_package(db, code)
    record(db, user_id=user.id, module="approval", action="flow_package_export", detail={"code": code})
    db.commit()
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": (f"attachment; filename*=UTF-8''{now_filename(code, ext='json')}")},
    )


@router.post("/packages/import")
def import_flow_packages(
    body: dict,
    dry_run: bool = Query(False, description="只校验不落库"),
    user: User = Depends(require_perm("admin:flow:import")),
    db: Session = Depends(get_db),
):
    """导入流程包（幂等 upsert 表单 + 流程定义）。"""
    result = packages.import_packages(db, body, dry_run=dry_run)
    record(
        db,
        user_id=user.id,
        module="approval",
        action="flow_packages_import",
        detail={
            "total": result["total"],
            "created": result["created"],
            "updated": result["updated"],
            "dryRun": dry_run,
        },
    )
    db.commit()
    return result
