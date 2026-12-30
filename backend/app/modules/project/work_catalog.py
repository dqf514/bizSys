"""费率卡目录 —— 由工艺模板工序的 `work_catalog` **派生**（模型中心 0.34.0）。

为什么目录是派生的
------------------
费率卡要回答的问题是「这个工种 / 这台设备一小时多少钱」，但**可选项**不该由管理员手工维护
第二份清单 —— 那份清单一旦和工艺模板对不上，工时填报就会填出模板里不存在的工种。
所以：

- **目录**（可选项）= 所有工艺模板工序行上的 `work_catalog`（JSON 文本）去重后的并集，
  人员在前、设备在后（与种子 `app/seeds/process_templates.py::catalog_for` 的口径一致）；
- **已配置**（费率）= `prj_rate_card` 里真实存在的行；未配置 = 没有行。

`GET /project/rate-cards` 返回两者的并集（`configured` 标记），`PUT /project/rate-cards`
只写 `prj_rate_card`，**不写**任何模板工序行 —— 目录仍然只有模板一个来源。

注意：**停用的模板也参与派生**。停用只是不再用于新项目，历史工时与已配费率仍然要能对上；
把停用模板从目录里摘掉会让管理员「看不到已配费率」而误删。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.project.models import ProcessTemplate, ProcessTemplateItem, RateCard

#: 费率卡类别（英文码；中文标签走字典 `mc_rate_category`）
CATEGORIES: tuple[str, ...] = ("person", "equipment")

#: 小时费率上限（元/h）。超出即 99109 —— 挡住手滑多敲三个零把成本放大一千倍。
MAX_HOUR_RATE = 100_000


def parse_catalog(raw: str | None, *, with_hours: bool = False) -> list[dict[str, Any]]:
    """解析一行工序的 `work_catalog` JSON 文本 → `[{"name","category"}]`（`with_hours=True` 时附带工时 hours）。

    容错口径：JSON 坏了 / 不是数组 / 条目缺字段一律**跳过该条**（不抛错）——
    目录是派生数据，一条脏数据不该让整个费率卡页面 500。
    """
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        category = str(entry.get("category") or "").strip()
        if not name or category not in CATEGORIES:
            continue
        item: dict[str, Any] = {"name": name, "category": category}
        hours = entry.get("hours")
        if with_hours and isinstance(hours, (int, float)) and not isinstance(hours, bool):
            item["hours"] = float(hours)
        out.append(item)
    return out


def catalog(db: Session) -> list[dict[str, str]]:
    """全站工种 / 设备目录（去重；人员在前、设备在后，同类别按名称排序）。"""
    rows = db.execute(
        select(ProcessTemplateItem.work_catalog)
        .join(ProcessTemplate, ProcessTemplate.id == ProcessTemplateItem.template_id)
        .where(ProcessTemplateItem.deleted == 0, ProcessTemplate.deleted == 0)
        .order_by(ProcessTemplate.code, ProcessTemplateItem.seq, ProcessTemplateItem.id)
    ).all()
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, str]] = []
    for (raw,) in rows:
        for entry in parse_catalog(raw):
            key = (entry["category"], entry["name"])
            if key in seen:
                continue
            seen.add(key)
            out.append(entry)
    out.sort(key=lambda e: (CATEGORIES.index(e["category"]), e["name"]))
    return out


def _card_out(entry: dict[str, str], row: RateCard | None) -> dict[str, Any]:
    return {
        "id": row.id if row else 0,
        "category": entry["category"],
        "name": entry["name"],
        "hourRate": float(row.hour_rate or 0) if row else 0,
        "note": (row.note or "") if row else "",
        "configured": row is not None,
    }


def rate_cards_out(db: Session) -> list[dict[str, Any]]:
    """目录 ∪ 已配置（已配置但目录里没有的遗留行也返回，避免管理员看不到已配费率）。"""
    configured = {
        (r.category, r.name): r for r in db.scalars(select(RateCard).where(RateCard.deleted == 0)).all()
    }
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in catalog(db):
        key = (entry["category"], entry["name"])
        seen.add(key)
        items.append(_card_out(entry, configured.get(key)))
    for key, row in configured.items():
        if key in seen:
            continue
        items.append(_card_out({"category": row.category, "name": row.name}, row))
    items.sort(key=lambda i: (CATEGORIES.index(i["category"]), i["name"]))
    return items


def save_rate_cards(db: Session, items: list[dict[str, Any]]) -> dict[str, int]:
    """批量保存费率（按 `(category, name)` upsert；**不 commit**）。

    入参每项：`{"category", "name", "hourRate", "note"}`。校验：

    - 类别必须是 `person` / `equipment` → 否则 `GENERIC_PARAM`；
    - 名称不能为空 → 否则 `GENERIC_PARAM`；
    - 费率必须落在 `[0, MAX_HOUR_RATE]` → 否则 **99109**。

    同一 `(category, name)` 在入参里重复时**后者覆盖前者**（前端整表提交，去重交给服务端）。
    """
    payload: dict[tuple[str, str], dict[str, Any]] = {}
    for item in items:
        category = str(item.get("category") or "").strip()
        name = str(item.get("name") or "").strip()
        if category not in CATEGORIES:
            raise BizException(R.GENERIC_PARAM, f"费率类别必须是 {' / '.join(CATEGORIES)}，收到：{category or '-'}")
        if not name:
            raise BizException(R.GENERIC_PARAM, "费率卡名称不能为空")
        # 费率键**双收**：camelCase（前端 / `model_dump(by_alias=True)`）与列名 `hour_rate`
        # （`CamelModel.model_dump()` 默认按字段名出）—— 只认一个会让费率被静默存成 0。
        raw_rate = item.get("hourRate")
        if raw_rate is None:
            raw_rate = item.get("hour_rate")
        try:
            rate = float(raw_rate or 0)
        except (TypeError, ValueError):
            raise BizException(R.PROJECT_RATE_CARD_INVALID, f"{name} 的费率不是数字") from None
        if rate < 0 or rate > MAX_HOUR_RATE:
            raise BizException(
                R.PROJECT_RATE_CARD_INVALID, f"{name} 的费率必须在 0 ~ {MAX_HOUR_RATE} 元/小时之间"
            )
        payload[(category, name)] = {
            "hour_rate": rate,
            "note": str(item.get("note") or "")[:200],
        }

    existing = {
        (r.category, r.name): r for r in db.scalars(select(RateCard).where(RateCard.deleted == 0)).all()
    }
    created = updated = 0
    for (category, name), values in payload.items():
        row = existing.get((category, name))
        if row is None:
            db.add(RateCard(category=category, name=name, **values))
            created += 1
        else:
            row.hour_rate = values["hour_rate"]
            row.note = values["note"]
            updated += 1
    db.flush()
    return {"created": created, "updated": updated, "total": len(payload)}
