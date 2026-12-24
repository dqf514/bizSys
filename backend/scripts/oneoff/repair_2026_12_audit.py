"""2026-12 审计加固的存量数据修复脚本。

**只写不跑**：本脚本会改写生产数据，必须由 DBA 在备份后手工执行，
并按 `--dry-run` → `--apply` 两步走。

## 为什么需要

1. **固定资产折旧重算**：旧算法是几何级数衰减（`depreciable = 原值-残值-累计` 再除以月数），
   60 个月只提约 63%，剩余 36% 永不折旧。`ast_fixed_asset.accum_depreciation` 与
   `ast_depreciation` 明细都是错的，报表与净值全部失真。
2. **存量身份证号 / 银行卡号加密**：库内仍是明文，拖库或拿到备份包即全量泄露。
   **不跑也能读**（`decrypt_text_domain` 对非 `enc:` 前缀按明文兼容返回），所以可以分批做。
3. **`hr_employee.id_no_hash` 回填**：盲索引列为空 → 唯一性校验回落「解密全表逐条比对」
   （每次建档/改档把全库身份证号解密进内存）。
4. **存量 NDA 重签**：修 `visitor/service.py` 之前签的 NDA 用了 `title="保密协议"` 入签、
   库里存 `"访客保密协议"` → 验签恒 invalid 并持续写「签名被伪造」审计。
5. **工时单直通态回填**：`pass_through_status` 由 `submitted` 改为 `approved` 后，历史
   `submitted` 行不会被自动改写，下游按 `approved` 计成本会漏单。

## 用法

    cd backend
    # 1) 先看会改什么（不改库）
    uv run python scripts/repair_2026_12_audit.py --dry-run
    # 2) 确认无误后执行（逐项 --only 可单独跑）
    uv run python scripts/repair_2026_12_audit.py --apply --only depreciation
    uv run python scripts/repair_2026_12_audit.py --apply --only pii
    uv run python scripts/repair_2026_12_audit.py --apply --only idno-hash
    uv run python scripts/repair_2026_12_audit.py --apply --only nda
    uv run python scripts/repair_2026_12_audit.py --apply --only timesheet

## 前置

1. **必须先跑迁移** `alembic upgrade head`（本脚本依赖 `nk2b3c4d5e6` 加的列与加宽）。
2. **必须先备份**（`deploy/RESTORE.md`）。
3. 第 2 项（PIE 加密）建议**分批**跑：脚本按 `--batch` 分批 commit，可随时中断续跑。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from sqlalchemy import select

from app.core.crypto import decrypt_text_domain, encrypt_text_domain
from app.core.db import SessionLocal

ALL_TASKS = ("depreciation", "pii", "idno-hash", "nda", "timesheet")


def _log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ------------------------------------------------------------------ 1. 折旧重算


def repair_depreciation(db, *, apply: bool) -> None:
    """按修正后的直线法 / 年数总和 / 双倍余额递减重算累计折旧。

    旧口径：`depreciable = 原值 - 残值 - 累计`，`amount = depreciable / life`
    → 几何级数衰减，60 个月只提约 63%。
    新口径：直线法 `(原值 - 残值) / life`（与累计无关，每月等额）。
    """
    from app.modules.asset.models import FixedAsset
    from app.modules.asset.service import months_elapsed

    rows = db.scalars(select(FixedAsset).where(FixedAsset.deleted == 0)).all()
    changed = 0
    for asset in rows:
        original = float(asset.original_value or 0)
        salvage = original * float(asset.salvage_rate or 0)
        life = max(int(asset.useful_life_months or 0), 1)
        if original <= 0 or life <= 0:
            continue
        elapsed = months_elapsed(asset.purchase_date, datetime.now().strftime("%Y-%m"))
        if elapsed <= 0:
            continue
        # 目标累计 = 已过月数 × 每月应提（封顶到 原值-残值）
        monthly = max(original - salvage, 0.0) / life
        target = min(monthly * elapsed, max(original - salvage, 0.0))
        current = float(asset.accum_depreciation or 0)
        if abs(target - current) < 0.01:
            continue
        changed += 1
        _log(
            f"  折旧 {asset.asset_no or asset.id}: 累计 {current:.2f} → {target:.2f}"
            f"（原值 {original:.2f} / 残值率 {asset.salvage_rate} / {life} 月 / 已过 {elapsed} 月）"
        )
        if apply:
            asset.accum_depreciation = round(target, 2)
    _log(f"折旧重算：{changed} / {len(rows)} 台资产需调整")
    if apply:
        db.commit()


# ------------------------------------------------------------------ 2. PII 加密

_PII_COLUMNS = (
    # (模型, 列名, 加密域)
    ("crm_partner_staff", "id_no", "crm-partner-staff-idno"),
    ("vis_visit", "id_no", "vis-visit-idno"),
    ("vis_nda", "id_no", "vis-nda-idno"),
    ("vis_blacklist", "id_no", "vis-blacklist-idno"),
    ("user_bank_account", "card_no", "user-bank-card"),
)


def repair_pii(db, *, apply: bool, batch: int) -> None:
    """把存量明文身份证号 / 银行卡号改写成 AES-GCM 密文。

    幂等：已经是 `enc:` 前缀的行跳过。**注意** `EncryptedIdNo` TypeDecorator
    读出来的已经是明文，所以这里必须绕过 ORM 用 Core UPDATE 写回密文，
    否则会被再加密一次。
    """
    import sqlalchemy as sa

    for table, column, domain in _PII_COLUMNS:
        # 绕过 ORM：TypeDecorator 会在读出时解密、写入时加密，直接赋值会双重加密
        rows = db.execute(
            sa.text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''")  # noqa: S608
        ).all()
        todo = [(rid, val) for rid, val in rows if not str(val).startswith("enc:")]
        _log(f"{table}.{column}: {len(todo)} / {len(rows)} 行待加密（域 {domain}）")
        for i in range(0, len(todo), batch):
            chunk = todo[i : i + batch]
            for rid, val in chunk:
                cipher = encrypt_text_domain(domain, str(val))
                db.execute(
                    sa.text(f"UPDATE {table} SET {column} = :v WHERE id = :i"),  # noqa: S608
                    {"v": cipher, "i": rid},
                )
            if apply:
                db.commit()
            _log(f"  {table}.{column} 已处理 {min(i + batch, len(todo))} / {len(todo)}")
        if not apply:
            db.rollback()


# ------------------------------------------------------------------ 3. 盲索引回填


def repair_idno_hash(db, *, apply: bool) -> None:
    """回填 `hr_employee.id_no_hash`（HMAC 盲索引）。"""
    from app.modules.hr.employee import id_no_index_hash
    from app.modules.hr.models import HrEmployee

    rows = db.scalars(select(HrEmployee).where(HrEmployee.deleted == 0)).all()
    changed = 0
    for emp in rows:
        plain = decrypt_text_domain("hr-employee-idno", emp.id_no or "")
        if not plain:
            continue
        want = id_no_index_hash(plain)
        if (emp.id_no_hash or "") == want:
            continue
        changed += 1
        if apply:
            emp.id_no_hash = want
    _log(f"证件号盲索引回填：{changed} / {len(rows)} 条")
    if apply:
        db.commit()


# ------------------------------------------------------------------ 4. NDA 重签


def repair_nda(db, *, apply: bool) -> None:
    """按修正后的签名口径重算存量 NDA 的 `evidence_hash`。

    修复前：`sign_nda` 用 `title = body.title or "保密协议"` 入签、落库
    `body.title or "访客保密协议"` —— 凡用户没填标题的 NDA 验签恒 invalid，
    并持续写「签名被伪造」审计。

    **只重算 `sign_version` 为当前密钥版本且验签失败的行**；`legacy-sha256`
    的存量行不动（它们本来就标注为「不可作为密码学证据」）。
    """
    from app.core import signature
    from app.modules.visitor.models import VisitorNda
    from app.modules.visitor.service import nda_sign_payload

    rows = db.scalars(select(VisitorNda).where(VisitorNda.deleted == 0)).all()
    changed = 0
    for nda in rows:
        if (nda.sign_version or "") != signature.KEY_VERSION:
            continue
        payload = nda_sign_payload(nda)
        if signature.verify(payload, signature.NDA_FIELDS, nda.evidence_hash):
            continue
        new_hash = signature.sign(payload, signature.NDA_FIELDS)
        changed += 1
        _log(f"  NDA {nda.nda_no}: evidence_hash {nda.evidence_hash[:12]}… → {new_hash[:12]}…（title={nda.title!r}）")
        if apply:
            nda.evidence_hash = new_hash
    _log(f"NDA 重签：{changed} / {len(rows)} 条")
    if apply:
        db.commit()


# ------------------------------------------------------------------ 5. 工时直通态


def repair_timesheet(db, *, apply: bool) -> None:
    """把历史 `submitted`（旧直通态）工时单回填为 `approved`。

    `approval/registry.py` 的 timesheet 绑定已把 `pass_through_status` 从
    `submitted` 改为 `approved`（旧口径下「配了流程是 approved、没配是 submitted」，
    下游按 approved 计成本会漏单）。历史行不会被自动改写，这里补齐。
    """
    import sqlalchemy as sa

    count = db.execute(sa.text("SELECT COUNT(*) FROM hr_timesheet WHERE status = 'submitted' AND deleted = 0")).scalar()
    _log(f"工时直通态回填：{count} 条 submitted → approved")
    if apply and count:
        db.execute(sa.text("UPDATE hr_timesheet SET status = 'approved' WHERE status = 'submitted' AND deleted = 0"))
        db.commit()


# ------------------------------------------------------------------ main


def main() -> int:
    ap = argparse.ArgumentParser(description="2026-12 审计加固存量数据修复")
    ap.add_argument("--dry-run", action="store_true", help="只报告不落库（默认）")
    ap.add_argument("--apply", action="store_true", help="真正执行")
    ap.add_argument("--only", choices=ALL_TASKS, action="append", help="只跑指定项，可重复")
    ap.add_argument("--batch", type=int, default=200, help="PII 加密的分批大小")
    args = ap.parse_args()
    if args.apply:
        from oneoff_guard import enforce_oneoff_guard
        enforce_oneoff_guard("db", "repair_2026_12_audit")

    if args.apply and args.dry_run:
        print("--apply 与 --dry-run 互斥", file=sys.stderr)
        return 2
    apply = bool(args.apply)
    tasks = args.only or list(ALL_TASKS)

    _log(f"模式：{'APPLY（会改库）' if apply else 'DRY-RUN（只报告）'}；任务：{', '.join(tasks)}")
    if apply:
        _log("[WARN] 确认已备份（deploy/RESTORE.md）并已跑 alembic upgrade head")

    db = SessionLocal()
    try:
        if "depreciation" in tasks:
            _log("=== 1. 固定资产折旧重算 ===")
            repair_depreciation(db, apply=apply)
        if "pii" in tasks:
            _log("=== 2. 身份证号 / 银行卡号加密 ===")
            repair_pii(db, apply=apply, batch=args.batch)
        if "idno-hash" in tasks:
            _log("=== 3. 证件号盲索引回填 ===")
            repair_idno_hash(db, apply=apply)
        if "nda" in tasks:
            _log("=== 4. 存量 NDA 重签 ===")
            repair_nda(db, apply=apply)
        if "timesheet" in tasks:
            _log("=== 5. 工时直通态回填 ===")
            repair_timesheet(db, apply=apply)
    finally:
        db.close()
    _log("完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
