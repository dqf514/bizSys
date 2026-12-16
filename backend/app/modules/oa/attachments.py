"""OA 表单附件适配层（0.30.0）：校验 / 存储 / 归属 / 下载 / 删除全部下沉到 `app.common.attachments`。

本文件只保留 **OA 自己的业务语义**：附件控件类型、未绑定附件的归属规则、
以及「单据可见性」这一层下载鉴权。表是统一的 `sys_attachment`（`domain='oa'`）。
"""

from fastapi import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.core import response as R
from app.core.exceptions import BizException
from app.core.upload import max_upload_bytes
from app.modules.auth.models import User
from app.modules.oa.models import OaInstance
from app.modules.oa.schemas import FormFieldIn

DOMAIN = att.DOMAIN_OA
OWNER_INSTANCE = "oa_instance"

ATTACHMENT_TYPES = {"file", "image", "smart_receipt"}


def attachment_policy(db: Session) -> dict:
    """OA 附件生效策略（0.58.0 起走全站上传设置中心）。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "oa")
    return att.policy(p.allowed_ext, p.max_mb)


def save_attachment(db: Session, file: UploadFile, user: User, image_only: bool = False) -> att.Attachment:
    """上传：先归属上传人、**不绑单据**（发起申请或节点改单时才绑定）。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "oa")
    return att.save_upload(
        db,
        file,
        domain=DOMAIN,
        allowed_ext=p.allowed_ext,
        uploader=user,
        max_bytes=max_upload_bytes(p.max_mb),
        image_only=image_only,
    )


def attachment_out(row: att.Attachment) -> dict:
    out = att.base_out(row, f"/api/v1/oa/attachments/{row.id}")
    out["instanceId"] = row.owner_id if row.owner_type == OWNER_INSTANCE else None
    return out


def _iter_attachment_values(fields: list[FormFieldIn], data: dict):
    for field in fields:
        if field.type in ATTACHMENT_TYPES and field.key:
            yield field.label, data.get(field.key)
        if field.type == "table" and field.key:
            columns = [c for c in field.columns if c.type in ATTACHMENT_TYPES]
            if not columns:
                continue
            rows = data.get(field.key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for column in columns:
                    yield f"{field.label}·{column.label}", row.get(column.key)


def bind_attachments(db: Session, fields: list[FormFieldIn], data: dict, user: User, instance: OaInstance) -> None:
    """把表单里的附件 id 绑到单据上 —— 拒绝他人附件与已绑到别的单据的附件。"""
    for label, value in _iter_attachment_values(fields, data):
        if not isinstance(value, list):
            continue
        rows: list[att.Attachment] = []
        for item in value:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int):
                continue
            row = att.get(db, DOMAIN, item["id"])
            if row is None:
                raise BizException(R.AUTH_FORBIDDEN, f"{label} 含无权使用或已绑定的附件", http_status=403)
            rows.append(row)
        att.bind(
            db,
            rows,
            owner_type=OWNER_INSTANCE,
            owner_id=instance.id,
            user=user,
            label=label,
        )
        for item in value:
            if isinstance(item, dict) and isinstance(item.get("id"), int):
                row = next((r for r in rows if r.id == item["id"]), None)
                if row is not None:
                    item.update(attachment_out(row))


def remove_unbound_attachment(db: Session, attachment_id: int, user: User) -> None:
    """删除尚未绑定单据的附件（仅上传人；进回收站，**不删磁盘文件**）。"""
    row = att.require(db, DOMAIN, attachment_id, message="附件不存在")
    if row.uploader_id != user.id or (row.owner_type and row.owner_id is not None):
        raise BizException(R.AUTH_FORBIDDEN, "仅上传人可删除尚未提交的附件", http_status=403)
    att.soft_delete(db, row, user=user, module=DOMAIN)


def attachment_response(db: Session, attachment_id: int, user: User) -> FileResponse:
    from app.modules.oa import service as oa_service

    row = att.require(db, DOMAIN, attachment_id, message="附件不存在")
    allowed = row.uploader_id == user.id
    if not allowed and row.owner_type == OWNER_INSTANCE and row.owner_id:
        instance = db.get(OaInstance, row.owner_id)
        allowed = bool(instance and not instance.deleted and oa_service._can_view(db, instance, user))
    if not allowed:
        raise BizException(R.AUTH_FORBIDDEN, "无权访问该附件", http_status=403)
    return att.file_response(row, inline=True)
