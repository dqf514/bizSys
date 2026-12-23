"""流程与事件开关（F5「全流程驱动」）。

管理员在这里做两件事：

1. **流程开关** —— 逐类单据启停审批（``flow.<biz_type>.enabled``）。
   关闭后该类单据提交不再走审批引擎，统一按直通处理（`registry.decide_submission`）；
   显式绑定流程且开关开启但定义缺失时，按绑定 `pass_through` 决定直通还是阻断。
2. **事件触发开关** —— 逐条联动启停（``event.trigger.<事件>.<处理器>``）。
   关闭后该联动不再执行（例如"任务开始执行时自动推进项目状态"）。

开关全部落在 ``sys_config``，改动即时生效（写入即失效缓存）。
"""

from sqlalchemy.orm import Session

from app.common.events import EVENT_CATALOG, registered_switches
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.approval import registry, timeout
from app.modules.settings import service as svc


def automation_out(db: Session) -> dict:
    """流程与事件开关面板数据。"""
    flows = registry.bindings_out(db)

    by_event: dict[str, list[dict]] = {}
    for item in registered_switches():
        by_event.setdefault(item["event"], []).append(item)

    events = []
    for name, meta in EVENT_CATALOG.items():
        items = by_event.get(name, [])
        events.append(
            {
                "event": name,
                "label": meta["label"],
                "description": meta["description"],
                "switches": [
                    {
                        "key": i["key"],
                        "name": i["name"],
                        "critical": i["critical"],
                        "enabled": svc.flag(db, i["key"], True),
                    }
                    for i in items
                ],
            }
        )
    return {"flows": flows, "events": events, "sla": timeout.sla_settings(db)}


def update_automation(db: Session, body, user_id: int) -> dict:
    """保存开关。flows 传 bizType+enabled，events 传 key+enabled。

    **events 的 key 必须落在已注册开关白名单内。** 旧实现对 `item.key` 只判空就
    直接 `svc.set_value(...)`，而 `set_value` 在键不存在时会**新建** sys_config 行 ——
    于是持 `admin:automation:edit` 的账号可以通过这个「配置面板」端点改写任意
    安全配置：`audit.strict.enabled`、`auth.enforce.report`、`auth.enforce.task`、
    `ai.masking.level`…… 那些键本应由各自的设置页权限把关，一个面板权限就把
    B9 三个控制点与 AI 脱敏全部绕过。

    白名单外的 key 一律 400 报错，而不是静默 `continue` ——
    静默跳过会让调用方以为「保存成功」，实际什么都没改。
    """
    for item in body.flows or []:
        binding = registry.get(item.biz_type)
        if binding is None:
            raise BizException(R.GENERIC_PARAM, f"未登记的单据类型：{item.biz_type}")
        svc.set_value(
            db,
            registry.switch_key(item.biz_type),
            "1" if item.enabled else "0",
            user_id,
            f"{binding.label}审批流程开关",
        )
    allowed = {i["key"] for i in registered_switches()}
    for item in body.events or []:
        if not item.key:
            continue
        if item.key not in allowed:
            raise BizException(R.GENERIC_PARAM, f"未登记的事件开关：{item.key}")
        svc.set_value(
            db,
            item.key,
            "1" if item.enabled else "0",
            user_id,
            "事件触发开关",
        )
    if body.sla is not None:
        if body.sla.escalation_hours < body.sla.reminder_hours:
            raise BizException(R.GENERIC_PARAM, "升级阈值不得小于提醒阈值")
        svc.set_value(
            db, timeout.KEY_ENABLED, "1" if body.sla.enabled else "0", user_id, "审批 SLA 超时扫描开关"
        )
        svc.set_value(
            db, timeout.KEY_REMINDER_HOURS, str(body.sla.reminder_hours), user_id, "审批超时提醒阈值（小时）"
        )
        svc.set_value(
            db, timeout.KEY_ESCALATION_HOURS, str(body.sla.escalation_hours), user_id, "审批超时升级阈值（小时）"
        )
    return automation_out(db)
