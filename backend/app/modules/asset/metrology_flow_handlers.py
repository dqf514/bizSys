"""校准证书复核的审批钩子（B6，0.49.0）。

**为什么挂在 `FlowBinding.on_approved/on_rejected` 上**：`registry.apply_result` 发的
`DocumentStatusChanged` 用的是**绑定名**（`metrology_cert_review`），与状态机的
`flow.code`（`ast_calibration_cert`）不是同一个键，订阅永远匹配不上 —— 与
`mes/flow_handlers.py` / `quality/flow_handlers.py` / `ehs/flow_handlers.py` 同一条坑。

**钩子抛异常 = 整笔审批回滚（fail-closed）**：状态仍停在 `approving`、待办仍 pending，
审批人可重做。SoD 违规必须走这条路 —— 让「自己录自己批」的证书悄悄生效比报错更糟。

口径：

1. **归档即生效**：建证书时 `_apply_cert` 已回写器具日期 / 结论，复核是**第二道眼睛**，
   不是生效前置（这样既有的预警 / 自动停用闭环不受影响）。
2. **通过**：写复核人 / 时间 / 内容哈希 + B9 电子签名（HMAC-SHA256，签与验共用
   `metrology_service.cert_sign_payload`）；**复核人 ≠ 录入人**，否则整笔回滚。
3. **驳回才撤销效力**：最新版本的证书被驳回 → 器具停用 + 写停用原因 + 资源计量状态回写
   + 一条资源生命周期事件。**不做「驳回自动回滚器具日期」** —— 那等于悄悄改历史。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core import response as R
from app.core import signature
from app.core.exceptions import BizException
from app.modules.asset import metrology_service as svc
from app.modules.asset import resource_registry as registry
from app.modules.asset.metrology_models import CalibrationCert, MetrologyInstrument
from app.modules.auth.models import User


def _reviewer(db: Session, event: Any) -> User | None:
    uid = int(getattr(event, "operator_id", 0) or 0)
    return db.get(User, uid) if uid else None


def on_cert_approved(db: Session, row: CalibrationCert, event: Any) -> None:
    """复核通过：SoD 校验 + 写复核痕迹 + 电子签名。"""
    reviewer_id = int(getattr(event, "operator_id", 0) or 0)
    creator_id = int(getattr(row, "create_by", 0) or 0)
    if creator_id and reviewer_id and creator_id == reviewer_id:
        raise BizException(R.METROLOGY_CERT_REVIEW_SOD, "证书复核人不能是录入人本人")

    reviewer = _reviewer(db, event)
    row.reviewed_by_id = reviewer_id or None
    row.reviewed_by = (getattr(reviewer, "name", "") or getattr(reviewer, "username", "") or "")[:64]
    # MySQL DATETIME(0)：落库会截断微秒，签名按**秒口径**算 —— 先抹掉微秒，
    # 否则「签的时候有微秒、读回来没有」必然验签失败。
    row.reviewed_at = datetime.now().replace(microsecond=0)
    row.review_comment = str(getattr(event, "comment", "") or "")[:500]

    # 内容哈希：有附件用附件 sha256（证书文件本身就是证据），否则用规范化字段串
    attachment = svc.cert_file_attachment(db, row)
    if attachment is not None and (attachment.sha256 or "").strip():
        row.review_content_hash = attachment.sha256
    else:
        row.review_content_hash = signature.sha256_hex(
            signature.canonical(svc.cert_sign_payload(row), svc.CERT_REVIEW_FIELDS)
        )

    row.review_signature = signature.sign(svc.cert_sign_payload(row), svc.CERT_REVIEW_FIELDS)
    row.review_sign_alg = signature.ALG
    row.review_sign_version = signature.key_version()
    db.flush()


def on_cert_rejected(db: Session, row: CalibrationCert, event: Any) -> None:
    """复核驳回：写驳回意见；**最新版本**被驳回时器具停用（撤销效力）。"""
    comment = str(getattr(event, "comment", "") or "").strip()
    row.reject_reason = comment[:500]
    if not row.is_latest:
        db.flush()
        return

    inst = db.get(MetrologyInstrument, row.instrument_id)
    if inst is not None and not inst.deleted:
        inst.status = "stopped"
        inst.stop_reason = f"证书 {row.cert_no} 复核未通过：{comment or '未填意见'}"[:500]
        registry.bump_metrology(db, inst.resource_id, metrology_status="stopped", next_date=inst.next_date)
        registry.add_event(
            db,
            resource_id=inst.resource_id,
            event_type="metrology",
            ref_type="calibration_cert",
            ref_id=row.id,
            ref_no=row.cert_no,
            summary=f"证书 {row.cert_no} 复核未通过，器具停用",
            detail=comment[:500],
            operator_id=int(getattr(event, "operator_id", 0) or 0) or None,
        )
    db.flush()
