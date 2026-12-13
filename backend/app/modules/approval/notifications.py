"""TPCworkflow 节点通知：申请人站内提醒与可选邮件旁路。

邮件走**全站唯一的真实 SMTP 通道** `settings/notify.py::send_email`（凭据落
`sys_config` 的 `msg.email.*`）。此前这里调的是 `integration/adapters.py::MailAdapter`
—— 那个占位适配器 `enabled = False` 是硬编码常量，`_guard()` 必然抛
`ADAPTER_NOT_CONFIGURED`，于是节点邮件通知 **100% 失败**（异常被吞、只记 warning），
等于配了流程邮件通知也永远发不出去。MailAdapter 已随之删除。
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.modules.approval.graph import parse_json
from app.modules.approval.models import ApprovalInstance, ApprovalNode
from app.modules.auth.models import User
from app.modules.settings.notify import send_email

logger = logging.getLogger("bizsys.flow.node")


def _text(template: str, instance: ApprovalInstance, node: ApprovalNode, recipient: str = "") -> str:
    snapshot = parse_json(instance.form_snapshot, {}) or {}
    replacements = {
        "{{flow_name}}": instance.definition_code,
        "{{display_no}}": str(snapshot.get("displayNo") or instance.biz_id),
        "{{initiator_name}}": instance.initiator_name,
        "{{node_name}}": node.node_name,
        "{{handler_node_name}}": node.node_name,
        "{{recipient_name}}": recipient,
        "{{detail_url}}": f"/oa/my?instance={instance.biz_id}",
        "{{form_summary}}": instance.title,
    }
    result = template or ""
    for key, value in replacements.items():
        result = result.replace(key, str(value))
    return result


def notify_node(
    db: Session,
    instance: ApprovalInstance,
    node: ApprovalNode,
    assignees: list[User],
    trigger: str = "on_enter",
) -> None:
    config = parse_json(node.notification_config, {}) or {}
    if node.node_type == "executor" and trigger == "on_enter" and instance.initiator_id > 0:
        notice = config.get("notifyApplicantOnEnter") or config.get("notify_applicant_on_enter") or {}
        if notice.get("enabled"):
            notify_svc.notify(
                db,
                [instance.initiator_id],
                _text(str(notice.get("subject") or "请准备办理材料"), instance, node),
                _text(str(notice.get("body") or "流程已进入办理节点，请及时准备相关材料。"), instance, node),
                biz_type=instance.biz_type,
                biz_id=instance.biz_id,
                link=f"/oa/my?instance={instance.biz_id}",
            )
    email = config.get("sendEmail") or config.get("send_email") or {}
    if not email.get("enabled") or (email.get("trigger") or "on_enter") != trigger:
        return
    recipients: list[tuple[str, str]] = []
    if email.get("recipient_type") == "form_field":
        snapshot = parse_json(instance.form_snapshot, {}) or {}
        data = snapshot.get("data") or {}
        value = data.get(str(email.get("field_key") or ""))
        if isinstance(value, str) and "@" in value:
            recipients.append((value, ""))
    else:
        ids = email.get("user_ids") or [user.id for user in assignees]
        users = db.scalars(select(User).where(User.id.in_(ids), User.deleted == 0, User.status == "enabled")).all()
        for user in users:
            if user.email:
                recipients.append((user.email, user.name or user.username))
    for address, name in recipients:
        try:
            send_email(
                db,
                address,
                _text(str(email.get("subject") or instance.title), instance, node, name),
                _text(str(email.get("body") or "您有新的流程通知，请登录系统查看。"), instance, node, name),
            )
        except Exception as exc:  # noqa: BLE001 —— 邮件是旁路，失败只记日志不阻断流程
            logger.warning("flow node email failed: node=%s recipient=%s err=%s", node.id, address, exc)
