"""OA 智能票据识别：附件 → AI 草稿，识别结果不自动写回业务数据。"""

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core import response as R
from app.core.config import settings
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.oa.models import OaAttachment, OaInstance
from app.services import ai as ai_svc
from app.services import prompts


def parse_receipt_result(raw: str) -> dict:
    try:
        text = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        raise BizException(R.AI_PARSE_FAILED, "票据识别结果无法解析，请手工填写") from exc
    allowed = {
        "invoiceNo",
        "totalAmount",
        "taxAmount",
        "currency",
        "expenseCategory",
        "transactionDate",
        "merchantName",
        "buyer",
        "items",
        "notes",
    }
    return {key: value.get(key) for key in allowed if key in value}


def recognize_receipt(db: Session, attachment_id: int, user: User, field_hints: list[str] | None = None) -> dict:
    from app.modules.oa import service as oa_service

    row = db.get(OaAttachment, attachment_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "票据附件不存在")
    allowed = row.uploader_id == user.id and row.instance_id is None
    if row.instance_id:
        instance = db.get(OaInstance, row.instance_id)
        allowed = bool(instance and oa_service._can_view(db, instance, user))
    if not allowed:
        raise BizException(R.AUTH_FORBIDDEN, "无权识别该附件", http_status=403)
    if not ai_svc.ai_ready(db):
        raise BizException(R.AI_NOT_CONFIGURED, "AI 未配置，请手工填写或联系管理员")
    path = Path(settings.upload_dir).resolve() / "oa" / row.storage_name
    if not path.is_file():
        raise BizException(R.GENERIC_NOT_FOUND, "票据文件不存在")
    data = path.read_bytes()
    ext = row.storage_name.rsplit(".", 1)[-1].lower()
    images = None
    if ext == "pdf":
        content = f"票据 PDF 文本：\n{ai_svc.extract_text(row.file_name, data)}"
    elif ext in ai_svc.IMAGE_EXTS:
        content = "请识别这张票据，按系统要求输出字段草稿。"
        images = [(data, f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}")]
    else:
        raise BizException(R.GENERIC_PARAM, "智能票据仅支持图片或 PDF")
    if field_hints:
        content += f"\n表单可回填字段提示：{', '.join(field_hints[:30])}"
    try:
        raw = ai_svc.gateway_chat(
            db,
            feature="oa_receipt_ocr",
            messages=[
                {"role": "system", "content": prompts.get("oa_receipt_ocr")["system"]},
                {"role": "user", "content": content},
            ],
            user=user,
            biz_type="oa_attachment",
            biz_id=row.id,
            prompt_version=prompts.feature_version("oa_receipt_ocr"),
            json_mode=True,
            images=images,
        )
    except ai_svc.AiUnavailable as exc:
        raise BizException(R.AI_PARSE_FAILED, "AI 服务调用失败，请稍后重试或手工填写") from exc
    return {"fields": parse_receipt_result(raw), "source": "ai", "attachmentId": row.id}
