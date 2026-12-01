"""TPCworkflow 节点通知：申请人站内提醒与可选邮件适配器旁路。"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.admin.models import Notify
from app.modules.approval.graph import parse_json
from app.modules.approval.models import ApprovalInstance, ApprovalNode
from app.modules.auth.models import User
from app.modules.integration.adapters import ADAPTERS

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
            db.add(Notify(
                user_id=instance.initiator_id,
                title=_text(str(notice.get("subject") or "请准备办理材料"), instance, node),
                content=_text(str(notice.get("body") or "流程已进入办理节点，请及时准备相关材料。"), instance, node),
                biz_type=instance.biz_type,
                biz_id=instance.biz_id,
                link=f"/oa/my?instance={instance.biz_id}",
            ))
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
            ADAPTERS["mail"].send(
                [address],
                _text(str(email.get("subject") or instance.title), instance, node, name),
                _text(str(email.get("body") or "您有新的流程通知，请登录系统查看。"), instance, node, name),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("flow node email failed: node=%s recipient=%s err=%s", node.id, address, exc)
