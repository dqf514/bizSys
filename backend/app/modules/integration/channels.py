"""集成连接统一通道能力真值表（G-07）：消除 intg_link.status / 类属性 enabled / sys_config 凭据三套状态分裂。

- 代码已接入真实通道的连接键：`wecom`（复用 sys_config 企微凭据与 WecomAdapter）、
  `email`（复用 msg.email.* SMTP 真实发送）。
- 其它连接（wtcs / erp / plm / mes 等）在真实适配器实现前一律 `adapterRegistered=False`，不伪造可接通。
- `adapterReady` 表示代码适配器是否已接入实现；`configReady` 表示凭据/参数是否就绪；
  `usable` 表示连接启用且可实际外发。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.integration.models import IntgLink
from app.modules.settings import service as settings_svc
from app.modules.settings.notify import email_config

IMPLEMENTED_CHANNELS = ("wecom", "email")


def channel_capability(db: Session, link_key: str, link: IntgLink | None = None) -> dict[str, Any]:
    if link is None:
        link = db.scalar(select(IntgLink).where(IntgLink.link_key == link_key, IntgLink.deleted == 0))
    link_enabled = bool(link and link.status == "active")
    if link_key == "wecom":
        ready = settings_svc.wecom_ready(db)
        reason = (
            "通道可用"
            if (link_enabled and ready)
            else ("连接未启用" if ready and not link_enabled else "企微凭据未配置或未启用（在系统设置企微配置维护）")
        )
        return {
            "linkKey": link_key,
            "adapterRegistered": True,
            "configReady": ready,
            "linkEnabled": link_enabled,
            "usable": link_enabled and ready,
            "reason": reason,
        }
    if link_key == "email":
        cfg = email_config(db)
        ready = bool(cfg.get("host") and cfg.get("sender"))
        reason = (
            "SMTP 通道可用"
            if (link_enabled and ready)
            else ("连接未启用" if ready and not link_enabled else "SMTP 未配置主机/发件人（在系统设置邮件配置维护）")
        )
        return {
            "linkKey": link_key,
            "adapterRegistered": True,
            "configReady": ready,
            "linkEnabled": link_enabled,
            "usable": link_enabled and ready,
            "reason": reason,
        }
    return {
        "linkKey": link_key,
        "adapterRegistered": False,
        "configReady": False,
        "linkEnabled": link_enabled,
        "usable": False,
        "reason": "适配器未实现（待确认外部系统接口协议后接入）",
    }
