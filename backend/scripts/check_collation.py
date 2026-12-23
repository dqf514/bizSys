#!/usr/bin/env python3
"""全库排序规则一致性检查（0.52.1，线上全流程测试 P1-7 的防复发闸门）。

背景：迁移里 `op.create_table(..., mysql_charset="utf8mb4")` **不带 `mysql_collate`** 时，
MySQL 8 取**字符集默认** `utf8mb4_0900_ai_ci`，与建库默认（general_ci / unicode_ci）不一致；
跨表字符串比较直接 `1267 Illegal mix of collations`，数据质量诊断整片被跳过。

本脚本断言：**所有表的排序规则 == 库默认排序规则**。有偏离就列出并以非零码退出（CI 可用）。

用法::

    python backend/scripts/check_collation.py
    python backend/scripts/check_collation.py --json
"""

from __future__ import annotations

import argparse
import json
import sys

import sqlalchemy as sa

from app.core.db import SessionLocal


def main() -> int:
    ap = argparse.ArgumentParser(description="全库排序规则一致性检查")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        default = db.execute(
            sa.text("SELECT default_collation_name FROM information_schema.SCHEMATA WHERE schema_name = DATABASE()")
        ).scalar()
        rows = db.execute(
            sa.text(
                "SELECT table_collation, COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
                "GROUP BY table_collation ORDER BY COUNT(*) DESC"
            )
        ).all()
        deviating = db.execute(
            sa.text(
                "SELECT table_name, table_collation FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
                "AND table_collation IS NOT NULL AND table_collation <> :target ORDER BY table_name"
            ),
            {"target": default},
        ).all()
    finally:
        db.close()

    if args.json:
        print(
            json.dumps(
                {
                    "default": default,
                    "byCollation": [{"collation": c, "tables": int(n)} for c, n in rows],
                    "deviating": [{"table": t, "collation": c} for t, c in deviating],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1 if deviating else 0

    print(f"库默认排序规则：{default}")
    for collation, count in rows:
        print(f"  {collation}: {count} 张表")
    if deviating:
        print(f"\n[ERROR] {len(deviating)} 张表偏离库默认排序规则：")
        for table, collation in deviating[:50]:
            print(f"  - {table}: {collation}")
        print("\n修复：跑 alembic upgrade head（含 x2b3c4d5e6_unify_collation）；")
        print("防复发：新迁移的 op.create_table 必须显式写 mysql_charset 与 mysql_collate。")
        return 1
    print("\n[OK] 全库排序规则一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
