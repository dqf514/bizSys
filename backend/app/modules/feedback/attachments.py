"""反馈截图适配层（0.30.0）：校验 / 存储 / 归属 / 下载 / 删除全部下沉到 `app.common.attachments`。

本文件只保留**反馈自己的业务语义**：收图片与常见文档格式（0.58.0 起白名单/大小走
全站上传设置中心 feedback 模块，域内产品硬上限 20MB）、绑定反馈单 / 回复、以及
「按反馈单可见性」的下载鉴权。表是统一的 `sys_attachment`
（`domain='feedback'`，`owner_type='feedback'`，回复附件再写 `ref_type='feedback_reply'`）。
"""

from fastapi import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.common import attachments as common_att
from app.core import response as R
from app.core.exceptions import BizException
from app.core.upload import max_upload_bytes
from app.modules.auth.models import User
from app.modules.feedback import service as svc

DOMAIN = common_att.DOMAIN_FEEDBACK
OWNER_FEEDBACK = "feedback"
REF_REPLY = "feedback_reply"

#: 允许的图片格式（截图 / 照片）
IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "gif", "webp", "bmp"})
#: 允许的常见文档格式（与统一附件魔数校验口径一致）。
#: 0.58.0：加入 html/htm（反馈截图源码 / 网页报告场景）—— 下载制 + nosniff，
#: 不在 INLINE_TYPES 内不会内联渲染，无存储型 XSS 出口；是否放行由上传设置中心决定。
DOC_EXTS = frozenset({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv", "rtf",
                      "html", "htm"})
#: 反馈附件允许的全部格式（= 上传设置中心 feedback 模块的域内天花板，tests 有同步断言）
ATTACHMENT_EXTS = IMAGE_EXTS | DOC_EXTS
#: 单个附件上限（MB）。域内产品硬上限，中心配置不可突破（注册表 size_cap_mb=20 与此同步）。
MAX_ATTACHMENT_MB = 20


def attachment_policy(db: Session) -> dict:
    """反馈附件生效策略（0.58.0 起走全站上传设置中心：分项 → 总设置 → 域内默认 → 环境变量）。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "feedback")
    return common_att.policy(p.allowed_ext, p.max_mb)


def save_screenshot(db: Session, file: UploadFile, user: User) -> common_att.Attachment:
    """上传反馈附件（图片或常见文档）：先归属上传人、**不绑单据**（提交反馈 / 回复时才绑定）。"""
    from app.common import upload_policy

    p = upload_policy.resolve(db, "feedback")
    return common_att.save_upload(
        db,
        file,
        domain=DOMAIN,
        allowed_ext=p.allowed_ext,
        uploader=user,
        max_bytes=max_upload_bytes(p.max_mb),
        image_only=False,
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
