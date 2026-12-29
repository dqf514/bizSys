"""业务中心与终任务类型路由映射（跨域配置解析单一来源，替代硬编码字典）。

配置真相源（全部可在后台配置，不写死）：
- 字典 `biz_center`（业务中心）：`value` = 中心码（如 wt / mc / cfd），`label` = 中心名称；
  `extra`（JSON ≤255 字符）：`{"bizBlock":"windtunnel_dept","deptIds":[12],"defaultOwnerId":5}`。
- 字典 `final_task_type`（终任务类型）：`value` = 终任务类型码，`label` = 名称；
  `extra`（JSON）：`{"center":"wt","taskType":"windtunnel","bizBlock":"windtunnel_dept","roleGroup":"test","templateCode":"wt_std"}`。
- `sys_config` 键 `ops.route.entrust_default`（JSON）：委托类型 → 默认终任务类型映射，
  未配置时用安全默认 `{"sim":"cfd_sim","model":"mc_model","test":"wt_test","outsource":"outsource_test"}`。

核心原则：
- 终任务类型决定专业方向 `task_type` 与角色分组 `role_group`；承担中心决定 `biz_block`。
- 委外测试 `outsource_test` 默认 `center` 为空 → 强制人工指定牵头中心，绝不默认塞给工程咨询部。
- 负责人解析不到时返回 None（由调用方转人工提示），绝不默认取当前点击操作人。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.admin.models import DictItem
from app.modules.auth.models import User
from app.modules.settings import service as settings_svc
from app.services.task_groups import role_group_of

KEY_ENTRUST_DEFAULT = "ops.route.entrust_default"
DEFAULT_ENTRUST_MAP: dict[str, str] = {
    "sim": "cfd_sim",
    "model": "mc_model",
    "test": "wt_test",
    "outsource": "outsource_test",
}


def parse_extra(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — 配置写坏不阻断页面加载，按未配置回落
        return {}


def _enabled_items(db: Session, dict_code: str) -> list[DictItem]:
    return list(
        db.scalars(
            select(DictItem)
            .where(
                DictItem.dict_type_code == dict_code,
                DictItem.status == "enabled",
                DictItem.deleted == 0,
            )
            .order_by(DictItem.sort, DictItem.id)
        ).all()
    )


def center_map(db: Session) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in _enabled_items(db, "biz_center"):
        ex = parse_extra(item.extra)
        out[item.value] = {
            "value": item.value,
            "label": item.label,
            "bizBlock": ex.get("bizBlock") or "",
            "deptIds": [int(x) for x in (ex.get("deptIds") or []) if str(x).isdigit()],
            "defaultOwnerId": int(ex["defaultOwnerId"]) if str(ex.get("defaultOwnerId") or "").isdigit() else None,
        }
    return out


def final_task_map(db: Session) -> dict[str, dict[str, Any]]:
    centers = center_map(db)
    out: dict[str, dict[str, Any]] = {}
    for item in _enabled_items(db, "final_task_type"):
        ex = parse_extra(item.extra)
        center = ex.get("center") or ""
        center_info = centers.get(center, {})
        biz_block = ex.get("bizBlock") or center_info.get("bizBlock") or ""
        task_type = ex.get("taskType") or ""
        out[item.value] = {
            "value": item.value,
            "label": item.label,
            "center": center,
            "taskType": task_type,
            "bizBlock": biz_block,
            "roleGroup": ex.get("roleGroup") or role_group_of(task_type),
            "templateCode": ex.get("templateCode") or "",
        }
    return out


def entrust_default_map(db: Session) -> dict[str, str]:
    raw = settings_svc.get_value(db, KEY_ENTRUST_DEFAULT) or ""
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data:
                return {str(k): str(v) for k, v in data.items()}
        except Exception:  # noqa: BLE001
            pass
    return dict(DEFAULT_ENTRUST_MAP)


def biz_block_to_center(db: Session) -> dict[str, str]:
    out: dict[str, str] = {}
    for code, info in center_map(db).items():
        if info.get("bizBlock"):
            out.setdefault(info["bizBlock"], code)
    return out


def center_for_biz_block(db: Session, biz_block: str) -> str:
    if not biz_block:
        return ""
    return biz_block_to_center(db).get(biz_block, "")


def default_owner_for_center(
    db: Session,
    center_code: str,
    explicit_owner_id: int | None = None,
) -> tuple[int | None, str, int | None, str]:
    """解析中心承接负责人与默认承担部门。返回 (owner_id, owner_name, dept_id, dept_name)。

    优先级：显式 owner_id > 中心 defaultOwnerId > 中心首个绑定部门的负责人 > None。
    解析不到负责人时 owner_id=None（不拿操作人凑数）。
    """
    from app.modules.admin.models import Dept

    cmap = center_map(db)
    info = cmap.get(center_code) or {}
    dept_ids = list(info.get("deptIds") or [])
    dept_id = dept_ids[0] if dept_ids else None
    dept_name = ""
    if dept_id:
        d = db.get(Dept, dept_id)
        if d and not d.deleted:
            dept_name = d.name or ""

    owner_id = explicit_owner_id or info.get("defaultOwnerId")
    if not owner_id and dept_id:
        d = db.get(Dept, dept_id)
        if d and not d.deleted and d.manager_id:
            owner_id = d.manager_id
    owner_name = ""
    if owner_id:
        u = db.get(User, owner_id)
        if u and not u.deleted and u.status == "enabled":
            owner_name = u.name or u.username
        else:
            owner_id = None
            owner_name = ""
    return owner_id, owner_name, dept_id, dept_name


def routing_options(db: Session) -> dict[str, Any]:
    """给前端合同/委托/任务页一次拉取的路由元数据。"""
    cmap = center_map(db)
    fmap = final_task_map(db)
    centers = [
        {"value": k, "label": v["label"], "bizBlock": v["bizBlock"]} for k, v in cmap.items()
    ]
    final_types = [dict(v) for v in fmap.values()]
    return {
        "centers": centers,
        "finalTaskTypes": final_types,
        "entrustDefaultMap": entrust_default_map(db),
    }
