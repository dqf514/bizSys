"""反馈截图适配层（0.30.0）：校验 / 存储 / 归属 / 下载 / 删除全部下沉到 `app.common.attachments`。

本文件只保留**反馈自己的业务语义**：只收图片（截图场景）、上限 `min(系统上限, 10MB)`、
绑定反馈单 / 回复、以及「按反馈单可见性」的下载鉴权。表是统一的 `sys_attachment`
（`domain='feedback'`，`owner_type='feedback'`，回复截图再写 `ref_type='feedback_reply'`）。
"""

from fastapi import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common import attachments as common_att
from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.core.upload import max_upload_bytes
from app.modules.auth.models import User
from app.modules.feedback import service as svc

DOMAIN = common_att.DOMAIN_FEEDBACK
OWNER_FEEDBACK = "feedback"
REF_REPLY = "feedback_reply"

#: 允许的截图格式（图片子集）
IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "gif", "webp", "bmp"})
#: 单张截图上限（MB）。截图不该有 50MB，取 `min(系统上限, 10)`。
MAX_SCREENSHOT_MB = 10


def max_mb() -> int:
    return max(1, min(int(settings.upload_max_mb or MAX_SCREENSHOT_MB), MAX_SCREENSHOT_MB))


def allowed_exts() -> frozenset[str]:
    return frozenset(IMAGE_EXTS & settings.upload_ext_set) or IMAGE_EXTS


def attachment_policy() -> dict:
    return common_att.policy(allowed_exts(), max_mb())


def save_screenshot(db: Session, file: UploadFile, user: User) -> common_att.Attachment:
    """上传截图：先归属上传人、**不绑单据**（提交反馈 / 回复时才绑定）。"""
    return common_att.save_upload(
        db,
        file,
        domain=DOMAIN,
        allowed_ext=allowed_exts(),
        uploader=user,
        max_bytes=max_upload_bytes(max_mb()),
        image_only=True,
        code=R.GENERIC_PARAM,
    )


def attachment_out(row: common_att.Attachment) -> dict:
    out = common_att.base_out(row, f"/api/v1/feedback/attachments/{row.id}")
    out["feedbackId"] = row.owner_id if row.owner_type == OWNER_FEEDBACK else None
    out["replyId"] = row.ref_id if row.ref_type == REF_REPLY else None
    return out


def remove_unbound(db: Session, attachment_id: int, user: User) -> None:
    """删除尚未绑定反馈单 / 回复的截图（仅上传人；进回收站，**不删磁盘文件**）。"""
    row = common_att.require(db, DOMAIN, attachment_id, message="截图不存在")
    if row.uploader_id != user.id or (row.owner_type and row.owner_id is not None) or row.ref_id is not None:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "仅上传人可删除尚未提交的截图", http_status=403)
    common_att.soft_delete(db, row, user=user, module=DOMAIN)


def attachment_response(db: Session, attachment_id: int, user: User) -> FileResponse:
    row = common_att.require(db, DOMAIN, attachment_id, message="截图不存在")
    if row.owner_type == OWNER_FEEDBACK and row.owner_id:
        svc.assert_can_view(db, svc.load(db, row.owner_id), user)
    elif row.uploader_id != user.id:
        raise BizException(R.FEEDBACK_PERMISSION_DENIED, "无权访问该截图", http_status=403)
    return common_att.file_response(row, inline=True)


def attachments_of_feedback(db: Session, fid: int, reply_ids: list[int]) -> list[common_att.Attachment]:
    """反馈单下的全部截图（单据自身的 + 各回复的）。"""
    cond = (common_att.Attachment.owner_type == OWNER_FEEDBACK) & (common_att.Attachment.owner_id == fid)
    if reply_ids:
        cond = or_(
            cond,
            (common_att.Attachment.ref_type == REF_REPLY) & (common_att.Attachment.ref_id.in_(reply_ids)),
        )
    stmt = (
        select(common_att.Attachment)
        .where(common_att.Attachment.domain == DOMAIN, common_att.Attachment.deleted == 0, cond)
        .order_by(common_att.Attachment.sort_no, common_att.Attachment.id)
    )
    return list(db.scalars(stmt).all())


def attachments_of_reply(db: Session, reply_id: int) -> list[common_att.Attachment]:
    return common_att.list_of(db, DOMAIN, ref_type=REF_REPLY, ref_id=reply_id)
