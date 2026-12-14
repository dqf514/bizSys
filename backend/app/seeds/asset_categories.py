"""GB/T 14885-2022 资产分类种子（B2，0.47.0）。

数据来自资域智管系统的分类清单（216 条，无个人数据），幂等按 `full_code` 跳过。
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.asset.resource_models import AssetCategory

_DATA = Path(__file__).resolve().parent / "data" / "asset_categories.json"


def seed_asset_categories(db: Session) -> dict:
    rows = json.loads(_DATA.read_text(encoding="utf-8"))
    created = skipped = 0
    for item in rows:
        full = (item.get("fullCode") or "").strip()
        if not full:
            skipped += 1
            continue
        exists = db.scalar(
            select(AssetCategory.id).where(
                AssetCategory.full_code == full, AssetCategory.deleted == 0
            )
        )
        if exists:
            skipped += 1
            continue
        db.add(
            AssetCategory(
                gate_code=item.get("gateCode") or "",
                gate_name=item.get("gateName") or "",
                mid_code=item.get("midCode") or "",
                mid_name=item.get("midName") or "",
                sub_code=item.get("subCode") or "",
                sub_name=item.get("subName") or "",
                full_code=full,
                dept_name=item.get("deptName") or "",
                tag=item.get("tag") or "",
                meter=item.get("meter") or "否",
                status=item.get("status") or "保留",
            )
        )
        created += 1
    db.flush()
    return {"created": created, "skipped": skipped}
