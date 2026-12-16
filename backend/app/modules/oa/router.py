"""OA 路由 /api/v1/oa：用户侧（目录/发起/我的/相关/统计）+ 管理侧（设计/统计/干预）。"""

import json
from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import get_current_user, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.admin.models import DictItem
from app.modules.approval import packages
from app.modules.approval import service as approval_svc
from app.modules.approval.models import ApprovalDefinition
from app.modules.auth.models import User
from app.modules.oa import attachments as attachment_svc
from app.modules.oa import record_sets as record_set_svc
from app.modules.oa import schemas as S
from app.modules.oa import service as svc
from app.modules.oa.models import OaForm, OaInstance
from app.services.excel import export_xlsx_styled, now_filename

router = APIRouter(prefix="/oa", tags=["oa"], route_class=EnvelopeRoute)

OA_STATUS_CN = {
    "draft": "草稿",
    "running": "处理中",
    "approved": "已通过",
    "rejected": "已驳回",
    "withdrawn": "已撤回",
    "terminated": "已终止",
}

OA_MY_EXPORT_COLS = [
    {"key": "displayNo", "label": "申请编号", "width": 20},
    {"key": "formName", "label": "表单", "width": 18},
    {"key": "category", "label": "分类", "width": 12},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "pendingNames", "label": "当前待办人", "width": 16},
    {"key": "applicantName", "label": "申请人", "width": 12},
    {"key": "createTime", "label": "申请时间", "width": 19},
    {"key": "finishedAt", "label": "完成时间", "width": 19},
]


def _user_or_404(db: Session, user_id: int) -> User:
    u = db.scalar(select(User).where(User.id == user_id, User.deleted == 0))
    if not u or u.status != "enabled":
        raise BizException(R.GENERIC_NOT_FOUND, f"用户不存在或已停用：{user_id}")
    return u


def _with_q(params, q: str):
    """把旧参数名 `keyword` 归一成 `q`（返回新的 QueryParams，不改原对象）。"""
    from starlette.datastructures import QueryParams

    items = [(k, v) for k, v in params.multi_items() if k != "q"]
    items.append(("q", q))
    return QueryParams(items)


# ---------------- 用户侧 ----------------


@router.get("/attachment-policy")
def oa_attachment_policy(_: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    return attachment_svc.attachment_policy(db)


@router.post("/attachments", status_code=201)
def upload_oa_attachment(
    file: UploadFile,
    image_only: bool = Query(False, alias="imageOnly"),
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    row = attachment_svc.save_attachment(db, file, current, image_only=image_only)
    record(db, user_id=current.id, module="oa", action="oa_attachment_upload", biz_id=row.id,
           detail={"name": row.file_name, "size": row.size})
    db.commit()
    return attachment_svc.attachment_out(row)


@router.get("/attachments/{attachment_id}")
def download_oa_attachment(
    attachment_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return attachment_svc.attachment_response(db, attachment_id, current)


@router.delete("/attachments/{attachment_id}")
def delete_oa_attachment(
    attachment_id: int,
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    attachment_svc.remove_unbound_attachment(db, attachment_id, current)
    record(db, user_id=current.id, module="oa", action="oa_attachment_delete", biz_id=attachment_id)
    db.commit()
    return None


@router.get("/catalog")
def catalog(current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    return svc.catalog(db, current)


@router.get("/resources/meta")
def resource_meta(current: User = Depends(require_perm("oa:apply"))):
    """资源控件元数据：资源类型 + 可带出字段清单（设计器配置 mappings 用）。"""
    return svc.resource_meta()


@router.get("/resources/{rtype}")
def search_resources(
    rtype: str,
    q: str = Query(""),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=100),
    form_keys: str = Query("", alias="formKeys"),
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    """全站资源通用检索（OA 填写人只读）：customer/contract/task/report/dept/user/oa_instance。"""
    return svc.search_resource(db, rtype, current, q, page, size, [x for x in form_keys.split(",") if x])


@router.get("/record-sets")
def list_oa_record_sets(_: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    return record_set_svc.list_record_sets(db)


@router.post("/record-sets", status_code=201)
def create_oa_record_set(
    body: S.RecordSetIn,
    current: User = Depends(require_perm("oa:admin:design")),
    db: Session = Depends(get_db),
):
    data = record_set_svc.create_record_set(db, body, current)
    record(db, user_id=current.id, module="oa", action="oa_record_set_create", biz_id=data["id"])
    db.commit()
    return data


@router.put("/record-sets/{set_id}")
def update_oa_record_set(
    set_id: int,
    body: S.RecordSetIn,
    current: User = Depends(require_perm("oa:admin:design")),
    db: Session = Depends(get_db),
):
    data = record_set_svc.update_record_set(db, set_id, body, current)
    record(db, user_id=current.id, module="oa", action="oa_record_set_update", biz_id=set_id)
    db.commit()
    return data


@router.delete("/record-sets/{set_id}")
def delete_oa_record_set(
    set_id: int,
    current: User = Depends(require_perm("oa:admin:design")),
    db: Session = Depends(get_db),
):
    record_set_svc.delete_record_set(db, set_id, current)
    record(db, user_id=current.id, module="oa", action="oa_record_set_delete", biz_id=set_id)
    db.commit()
    return None


@router.get("/record-sets/{key}/records")
def get_oa_record_set_records(
    key: str,
    include_company: bool = Query(True, alias="includeCompany"),
    include_personal: bool = Query(True, alias="includePersonal"),
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    return record_set_svc.record_set_payload(db, key, current, include_company, include_personal)


@router.post("/record-sets/{key}/records", status_code=201)
def save_oa_record(
    key: str,
    body: S.RecordValueIn,
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    data = record_set_svc.save_record(db, key, body, current)
    db.commit()
    return data


@router.post("/record-sets/{key}/company-records", status_code=201)
def save_oa_company_record(
    key: str,
    body: S.RecordValueIn,
    current: User = Depends(require_perm("oa:admin:design")),
    db: Session = Depends(get_db),
):
    data = record_set_svc.save_record(db, key, body, current, company=True)
    db.commit()
    return data


@router.delete("/record-sets/records/{record_id}")
def delete_oa_record(
    record_id: int,
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    admin = "oa:admin:design" in current.perm_codes or "super" in current.role_codes
    record_set_svc.delete_record(db, record_id, current, admin=admin)
    db.commit()
    return None


@router.post("/ai-recognize-receipt")
def ai_recognize_receipt(
    body: dict,
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    from app.modules.oa import receipts

    hints = body.get("fieldHints") if isinstance(body.get("fieldHints"), list) else []
    data = receipts.recognize_receipt(db, int(body.get("attachmentId") or 0), current,
                                      [str(x)[:64] for x in hints])
    record(db, user_id=current.id, module="oa", action="oa_receipt_ocr", biz_id=body.get("attachmentId"))
    db.commit()
    return data


@router.post("/ai-prefill")
def ai_prefill(body: S.PrefillIn, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    """AI 预填表单草稿（不落库）：按本人同表单历史申请（最近 3 条）生成字段值。"""
    from app.modules.oa import ai_prefill as ai_prefill_svc

    return ai_prefill_svc.ai_prefill(db, current, body.form_id)


@router.post("/instances", status_code=201)
def apply(body: S.ApplyIn, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    inst = svc.apply(db, body.form_id, current, body.data)
    record(
        db,
        user_id=current.id,
        module="oa",
        action="oa_apply",
        biz_type="oa",
        biz_id=inst.id,
        detail={"displayNo": inst.display_no, "formKey": inst.form_key},
    )
    db.commit()
    return svc.instance_item(db, inst)


@router.post("/instances/draft")
def save_draft(body: S.DraftIn, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    """保存服务端草稿（不校验必填、不发起流程）——「我的申请」可见，换设备不丢。"""
    inst = svc.save_draft(db, body.form_id, current, body.data, body.id)
    record(
        db,
        user_id=current.id,
        module="oa",
        action="oa_draft_save",
        biz_type="oa",
        biz_id=inst.id,
        detail={"displayNo": inst.display_no, "formKey": inst.form_key, "updated": bool(body.id)},
    )
    db.commit()
    return svc.instance_item(db, inst)


@router.post("/instances/{inst_id}/submit-draft")
def submit_draft(inst_id: int, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    """提交草稿：完整校验后走流程（或直通），草稿行原地转正。"""
    inst = svc.submit_draft(db, inst_id, current)
    record(
        db,
        user_id=current.id,
        module="oa",
        action="oa_apply",
        biz_type="oa",
        biz_id=inst.id,
        detail={"displayNo": inst.display_no, "formKey": inst.form_key, "fromDraft": True},
    )
    db.commit()
    return svc.instance_item(db, inst)


@router.delete("/instances/{inst_id}")
def delete_draft(
    inst_id: int, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)
):
    """删除自己的草稿（回收站体系，保留期内可恢复）。"""
    svc.delete_draft(db, inst_id, current)
    record(db, user_id=current.id, module="oa", action="oa_draft_delete", biz_type="oa", biz_id=inst_id)
    db.commit()
    return None


@router.get("/instances/my")
def my_instances(
    request: Request,
    status: str = Query(""),
    q: str = Query("", max_length=64),
    sort: str = Query("", max_length=50),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("oa:my")),
    db: Session = Depends(get_db),
):
    return svc.my_instances(
        db, current, PageParams(page=page, size=size), status=status, sort=sort, q=q,
        query_params=request.query_params,
    )


@router.get("/instances/my/counts")
def my_instance_counts(
    current: User = Depends(require_perm("oa:my")),
    db: Session = Depends(get_db),
):
    """我的申请状态页签计数。"""
    return svc.instance_status_counts(db, current)


@router.get("/instances/my/export")
def export_my_instances(
    status: str = Query(""),
    q: str = Query("", max_length=64),
    current: User = Depends(require_perm("oa:my")),
    db: Session = Depends(get_db),
):
    """我的申请导出（沿用列表查看权限，复用 my_instances 过滤）。"""
    data = svc.my_instances(db, current, SimpleNamespace(page=1, size=100_000), status=status, q=q)
    cat_map = dict(
        db.execute(
            select(DictItem.value, DictItem.label).where(
                DictItem.dict_type_code == "oa_category", DictItem.deleted == 0
            )
        ).all()
    )
    rows = []
    for item in data["items"]:
        item = dict(item)
        item["status"] = OA_STATUS_CN.get(item["status"], item["status"])
        item["category"] = cat_map.get(item["category"], item["category"])
        item["pendingNames"] = item["pendingNames"] or "-"
        rows.append(item)
    payload = export_xlsx_styled(rows, OA_MY_EXPORT_COLS, "oa_my_instances")
    record(db, user_id=current.id, module="oa", action="oa_my_export", detail={"count": len(rows)})
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('oa_my_instances')}"},
    )


@router.get("/calendar-events")
def oa_calendar_events(
    form_keys: str = Query("", alias="formKeys"),
    include_running: bool = Query(False, alias="includeRunning"),
    current: User = Depends(require_perm("oa:apply")),
    db: Session = Depends(get_db),
):
    return svc.calendar_events(db, current, [x for x in form_keys.split(",") if x], include_running)


@router.get("/instances/{inst_id}")
def instance_detail(inst_id: int, current: User = Depends(get_current_user), db: Session = Depends(get_db)):
    inst = db.get(OaInstance, inst_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    return svc.instance_detail(db, inst, current)


@router.post("/instances/{inst_id}/withdraw")
def withdraw(inst_id: int, current: User = Depends(require_perm("oa:apply")), db: Session = Depends(get_db)):
    inst = db.get(OaInstance, inst_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if inst.applicant_id != current.id:
        raise BizException(R.AUTH_FORBIDDEN, "仅申请人可撤回", http_status=403)
    if not inst.flow_instance_id or inst.status != "running":
        raise BizException(R.OA_INVALID_STATE, "仅处理中的申请可撤回")
    flow = approval_svc.withdraw(db, inst.flow_instance_id, current)  # 事件回写 oa_instance.status
    record(db, user_id=current.id, module="oa", action="oa_withdraw", biz_type="oa", biz_id=inst.id)
    db.commit()
    return {"instanceId": flow.id, "status": flow.status}


# ---------------- 管理侧：流程设计 ----------------


@router.get("/admin/forms")
def admin_list_forms(current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)):
    return svc.list_forms(db)


@router.post("/admin/forms", status_code=201)
def admin_create_form(
    body: S.FormIn, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    data = svc.create_form(db, body, current)
    record(db, user_id=current.id, module="oa", action="oa_form_create", biz_type="oa_form", biz_id=data["id"])
    db.commit()
    return data


@router.put("/admin/forms/{form_id}")
def admin_update_form(
    form_id: int,
    body: S.FormIn,
    current: User = Depends(require_perm("oa:admin:design")),
    db: Session = Depends(get_db),
):
    data = svc.update_form(db, form_id, body, current)
    record(db, user_id=current.id, module="oa", action="oa_form_update", biz_type="oa_form", biz_id=form_id)
    db.commit()
    return data


@router.post("/admin/forms/{form_id}/new-version", status_code=201)
def admin_new_version(
    form_id: int, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    data = svc.new_version(db, form_id, current)
    record(db, user_id=current.id, module="oa", action="oa_form_new_version", biz_type="oa_form", biz_id=form_id)
    db.commit()
    return data


@router.post("/admin/forms/{form_id}/publish")
def admin_publish_form(
    form_id: int, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    data = svc.publish_form(db, form_id, current)
    record(db, user_id=current.id, module="oa", action="oa_form_publish", biz_type="oa_form", biz_id=form_id)
    db.commit()
    return data


@router.post("/admin/forms/{form_id}/disable")
def admin_disable_form(
    form_id: int, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    data = svc.disable_form(db, form_id, current)
    record(db, user_id=current.id, module="oa", action="oa_form_disable", biz_type="oa_form", biz_id=form_id)
    db.commit()
    return data


@router.delete("/admin/forms/{form_id}")
def admin_delete_form(
    form_id: int, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    svc.delete_form(db, form_id, user=current)
    record(db, user_id=current.id, module="oa", action="oa_form_delete", biz_type="oa_form", biz_id=form_id)
    db.commit()
    return None


@router.post("/admin/forms/{form_id}/bind-latest-flow")
def admin_bind_latest_flow(
    form_id: int, current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)
):
    data = svc.bind_latest_flow(db, form_id, current)
    record(db, user_id=current.id, module="oa", action="oa_form_bind_latest_flow", biz_type="oa_form", biz_id=form_id,
           detail={"flowDefinitionId": data["flowDefinitionId"]})
    db.commit()
    return data


@router.get("/admin/forms/{form_id}/package")
def admin_form_package(
    form_id: int,
    current: User = Depends(require_perm("admin:flow:export")),
    db: Session = Depends(get_db),
):
    """导出表单对应的流程包（JSON 文件下载）—— schema `bizsys.flowpackage/v1`。"""
    form = db.get(OaForm, form_id)
    if form is None or form.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "表单不存在")
    pkg = packages.packages_of_definition(db, form.flow_definition_id) if form.flow_definition_id else None
    if pkg is None:
        # 表单尚未绑定流程定义 → 只导出表单部分
        pkg = {
            "code": f"{form.key}_approve",
            "name": form.name,
            "bizType": "oa",
            "enabled": True,
            "remark": form.description or "",
            "flowVersion": form.form_version,
            "source": "bizsys",
            "form": packages.form_payload(form),
            "flow": {"variablesSchema": {}, "options": {}, "nodes": [], "edges": []},
        }
    payload = {"schema": packages.SCHEMA, "exportedAt": datetime.now().isoformat(timespec="seconds"),
               "packages": [pkg]}
    record(db, user_id=current.id, module="oa", action="oa_form_package_export",
           biz_type="oa_form", biz_id=form_id)
    db.commit()
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        body,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{now_filename(form.key, ext='json')}"
            )
        },
    )


@router.get("/admin/flow-defs")
def admin_flow_defs(current: User = Depends(require_perm("oa:admin:design")), db: Session = Depends(get_db)):
    """可绑定的流程定义下拉（enabled 且同 code 仅最新版本；发布校验要求 biz_type=oa）。"""
    rows = db.scalars(
        select(ApprovalDefinition)
        .where(ApprovalDefinition.enabled == 1, ApprovalDefinition.deleted == 0)
        .order_by(ApprovalDefinition.id)
    ).all()
    latest: dict[str, int] = {}
    for d in rows:
        latest[d.code] = max(latest.get(d.code, 0), d.flow_version)
    return [
        {"id": d.id, "code": d.code, "name": d.name, "bizType": d.biz_type, "version": d.flow_version}
        for d in rows
        if d.flow_version == latest[d.code]
    ]


# ---------------- 管理侧：统计 / 异常干预 ----------------


@router.get("/admin/stats")
def admin_stats(current: User = Depends(require_perm("oa:admin:stats")), db: Session = Depends(get_db)):
    """OA 流程统计（**全站唯一**的 OA 统计入口）：申请量 / 平均审批时长 / 趋势 + 各模板积压待办。

    原用户侧 `GET /oa/stats`（权限 `oa:stats:view`）与本端点读的是同一份聚合，只差 `with_backlog`，
    且没有任何角色被授权 `oa:stats:view` —— 已随 `OaStats` 菜单一并下线。
    """
    return svc.stats(db, with_backlog=True)


@router.get("/admin/instances")
def admin_instances(
    request: Request,
    status: str = Query(""),
    q: str = Query("", max_length=64),
    keyword: str = Query("", max_length=64, description="已废弃：等价于 q"),
    stuck_days: int = Query(0, ge=0, alias="stuckDays"),
    sort: str = Query("", max_length=50),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    """管理端单据列表。

    参数名统一为 `q`（P2）；旧名 `keyword` 仍兼容 —— 若只传了 `keyword`，把它写回
    query_params 再交给 `apply_list_filters`。
    """
    params = request.query_params
    if keyword and not q:
        params = _with_q(params, keyword)
    return svc.admin_instances(
        db,
        PageParams(page=page, size=size),
        status=status,
        keyword=keyword,
        stuck_days=stuck_days,
        sort=sort,
        query_params=params,
    )


@router.get("/admin/instances/counts")
def admin_instance_counts(
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    """管理端单据状态页签计数。"""
    return svc.instance_status_counts(db)


@router.post("/admin/instances/{inst_id}/ai-anomaly")
def admin_ai_anomaly(
    inst_id: int,
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    """AI 异常分析（不落库）：滞留信号（服务端确定性）+ AI 原因分析与处理建议。"""
    from app.modules.oa import ai_anomaly

    return ai_anomaly.ai_anomaly(db, current, inst_id)


@router.post("/admin/instances/{inst_id}/urge")
def admin_urge(
    inst_id: int,
    body: S.TerminateIn | None = None,
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    """催办（非 AI）：给当前待办审批人各发一条站内通知，人工点击才发送。"""
    data = svc.urge(db, inst_id, current, body.comment if body else "")
    record(db, user_id=current.id, module="oa", action="oa_urge", biz_type="oa", biz_id=inst_id,
           detail={"urged": data["urged"]})
    db.commit()
    return data


@router.post("/admin/instances/{inst_id}/terminate")
def admin_terminate(
    inst_id: int,
    body: S.TerminateIn | None = None,
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    data = svc.terminate(db, inst_id, current, body.comment if body else "")
    record(db, user_id=current.id, module="oa", action="oa_terminate", biz_type="oa", biz_id=inst_id,
           detail=body.comment if body else "")
    db.commit()
    return data


@router.post("/admin/instances/{inst_id}/reassign")
def admin_reassign(
    inst_id: int,
    body: S.ReassignIn,
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    to_user = _user_or_404(db, body.to_user_id)
    data = svc.reassign(db, inst_id, body.task_id, to_user, current, body.comment)
    record(db, user_id=current.id, module="oa", action="oa_reassign", biz_type="oa", biz_id=inst_id,
           detail={"taskId": body.task_id, "to": to_user.username})
    db.commit()
    return data


@router.post("/admin/instances/{inst_id}/restart")
def admin_restart(
    inst_id: int,
    body: S.RestartIn,
    current: User = Depends(require_perm("oa:admin:handle")),
    db: Session = Depends(get_db),
):
    data = svc.restart(db, inst_id, body.seq, current, body.comment)
    record(db, user_id=current.id, module="oa", action="oa_restart", biz_type="oa", biz_id=inst_id,
           detail={"seq": body.seq})
    db.commit()
    return data
