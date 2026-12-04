"""审计日志写入 —— 字段级证据链（B9 合规基线）。

对应《合规开发原则》2.2「审计追踪不是日志，而是证据链」与 4.4「日志写入只追加，
采用 WORM 介质或哈希链保证不可篡改」。

设计要点：

1. `record()` **保持既有参数集不变**，新增字段全部 keyword-only 且有默认值，
   280+ 个既有调用点零改动；trace_id / ip / UA 缺省从请求上下文（`app/core/reqctx.py`）取。
2. **链头是唯一权威游标**：`sys_audit_chain_head` 单行（chain_key='main'），
   靠 `SELECT ... FOR UPDATE` 串行化（NOWAIT 重试 + 有限等待兜底，见 `_lock_head`）。
   不用 `MAX(id)` —— 并发下必然分叉。
3. 链头更新与审计行插入在**同一事务** → 业务回滚则链上不留空洞。
4. 失败双档：默认尽力而为（写 `sys_audit_failure` 台账留痕）；`strict=True`
   或全局开关 `audit.strict.enabled` 打开时抛 `ADMIN_AUDIT_WRITE_FAILED` 并回滚业务。
5. `create_time` 取数据库权威时间 `NOW(3)`（毫秒），并**显式写入**，
   这样 `row_hash` 里包含的时间戳能被校验方原样复现（列必须是 DATETIME(3)）。
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core import ipgeo, reqctx
from app.core import response as R
from app.core.config import settings
from app.core.crypto import derive_key, derive_key_candidates, key_version_of
from app.core.exceptions import BizException

logger = logging.getLogger("bizsys.audit")

CHAIN_KEY = "main"
HASH_ALG = "HMAC-SHA256"
KEY_VERSION = key_version_of("audit-chain")  # 落库到 sys_audit_log.key_version；配置 AUDIT_CHAIN_KEY 后为 v2
CONFIG_STRICT = "audit.strict.enabled"

# 参与哈希的字段（固定顺序，改动即破坏历史链 —— 新增字段只能追加到末尾）
_HASH_FIELDS = (
    "chain_seq",
    "user_id",
    "module",
    "action",
    "biz_type",
    "biz_id",
    "detail",
    "trace_id",
    "ip",
    "field_name",
    "old_value",
    "new_value",
    "reason",
    "user_agent",
    "create_time",
)


# ---------------- 哈希 ----------------
_CHAIN_DOMAIN = "audit-chain"


def _chain_key_bytes(version: str | None = None) -> bytes:
    """审计链 HMAC 密钥。

    根密钥为 `AUDIT_CHAIN_KEY`（未配置回落 `jwt_secret`，派生结果与加固前一致）。
    显式传 version='v1' 时强制用 jwt_secret 派生的历史密钥，用于校验存量行。
    """
    return derive_key(_CHAIN_DOMAIN, version)


def _chain_key_candidates() -> list[bytes]:
    """校验侧候选密钥：当前根密钥优先，历史 jwt_secret 派生兜底（支持轮换）。"""
    return derive_key_candidates(_CHAIN_DOMAIN)


def key_version() -> str:
    """当前写入用的密钥版本（落库到 sys_audit_log.key_version）。"""
    return key_version_of(_CHAIN_DOMAIN)


def _fmt_ts(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.isoformat(timespec="milliseconds")


def _row_payload(row) -> dict[str, Any]:
    """参与哈希的字段快照（写入与校验必须用同一份逻辑）。"""
    return {
        "chain_seq": "" if row.chain_seq is None else row.chain_seq,
        "user_id": "" if row.user_id is None else row.user_id,
        "module": row.module or "",
        "action": row.action or "",
        "biz_type": row.biz_type or "",
        "biz_id": "" if row.biz_id is None else row.biz_id,
        "detail": row.detail or "",
        "trace_id": row.trace_id or "",
        "ip": row.ip or "",
        "field_name": row.field_name or "",
        "old_value": row.old_value or "",
        "new_value": row.new_value or "",
        "reason": row.reason or "",
        "user_agent": row.user_agent or "",
        "create_time": _fmt_ts(row.create_time),
    }


def _canonical(payload: dict[str, Any]) -> str:
    return "\n".join(f"{name}={payload.get(name)}" for name in _HASH_FIELDS) + "\n"


def compute_row_hash(prev_hash: str, payload: dict[str, Any], version: str | None = None) -> str:
    """单行哈希。version 缺省用当前根密钥；传 'v1' 用历史 jwt_secret 派生密钥。"""
    msg = f"{prev_hash or ''}\n{_canonical(payload)}".encode()
    return hmac.new(_chain_key_bytes(version), msg, hashlib.sha256).hexdigest()


def compute_row_hash_candidates(prev_hash: str, payload: dict[str, Any]) -> list[str]:
    """校验侧：返回所有候选密钥算出的哈希（支持根密钥轮换后的历史行校验）。"""
    msg = f"{prev_hash or ''}\n{_canonical(payload)}".encode()
    return [hmac.new(k, msg, hashlib.sha256).hexdigest() for k in _chain_key_candidates()]


# ---------------- 写入 ----------------
def _server_now(db: Session) -> datetime:
    """数据库权威时间 NOW(3)（毫秒精度）。同一 Session 内缓存，避免每条审计都打库。"""
    cached = db.info.get("_audit_server_now")
    if cached is not None:
        return cached
    value = db.execute(text("SELECT NOW(3)")).scalar()
    if not isinstance(value, datetime):
        value = datetime.now()
    value = value.replace(microsecond=(value.microsecond // 1000) * 1000)
    db.info["_audit_server_now"] = value
    return value


def _strict_enabled(db: Session) -> bool:
    cached = db.info.get("_audit_strict")
    if cached is not None:
        return bool(cached)
    value = False
    try:
        from app.modules.settings.service import get_value

        value = str(get_value(db, CONFIG_STRICT, "0")).strip().lower() in {"1", "true", "yes", "on"}
    except Exception:  # noqa: BLE001 配置读不到时按默认（尽力而为）
        value = False
    db.info["_audit_strict"] = value
    return value


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        return str(value)


# P1-53：链头是单行 `FOR UPDATE NOWAIT`，全站每个写请求都要抢它 —— 并发下不是变慢而是
# **直接失败**（NOWAIT 拿不到锁立即抛错 → 审计写失败 → 尽力而为档记台账、strict 档 500）。
# 这是全应用最大的吞吐天花板。
#
# 取舍说明（为什么不分片）：按 `module` 或日期桶分片会**破坏链的连续性语义** ——
# `chain_seq` 唯一约束、`prev_hash` 链接、`verify_chain` 的「seq 连续 + prev_hash 相连 +
# 链头与最后一行一致」四件事都建立在「一条链」上。分片后 `chain_seq` 要么跨片重复
# （撞唯一键），要么改成 `(chain_key, seq)` 复合唯一 + 校验端点改成按片遍历，
# 属于破坏性迁移（历史行要重算哈希），风险远大于收益。
#
# 因此采用「**NOWAIT 重试 + 有限等待兜底**」：
# - 先用 NOWAIT 快速重试若干次（每次睡一小段，指数退避），绝大多数锁竞争在几毫秒内解决；
# - 重试全部失败后**降级为阻塞锁**（等 `innodb_lock_wait_timeout`，默认 50s），
#   宁可慢也不丢审计 —— 审计是合规证据，丢一条比慢 1 秒严重得多。
# - 每次重试都包在独立 SAVEPOINT 里：NOWAIT 失败不会毒化外层业务事务。
_HEAD_LOCK_RETRIES = 8
_HEAD_LOCK_BACKOFF = 0.02  # 秒；实际睡眠 = backoff * (attempt + 1)
# MySQL 错误码：3572=ER_LOCK_NOWAIT、1205=锁等待超时、1213=死锁
_LOCK_CONFLICT_CODES = (3572, 1205, 1213)


def _is_lock_conflict(exc: BaseException) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ()) or ()
    if args and args[0] in _LOCK_CONFLICT_CODES:
        return True
    low = str(exc).lower()
    return "nowait" in low or "lock wait timeout" in low or "deadlock" in low


def _lock_head(db: Session):
    """取链头并加行锁。

    先 NOWAIT 重试（每次独立 SAVEPOINT），全部失败后降级为阻塞锁有限等待。
    """
    from app.modules.admin.models import AuditChainHead

    base = select(AuditChainHead).where(AuditChainHead.chain_key == CHAIN_KEY)
    head = None
    for attempt in range(_HEAD_LOCK_RETRIES):
        try:
            with db.begin_nested():
                head = db.scalars(base.with_for_update(nowait=True)).first()
            break
        except OperationalError as exc:
            if not _is_lock_conflict(exc) or attempt == _HEAD_LOCK_RETRIES - 1:
                if not _is_lock_conflict(exc):
                    raise
                # 重试耗尽：降级为阻塞锁（有限等待），不因锁竞争丢审计
                logger.warning("审计链头 NOWAIT 重试 %s 次仍失败，降级为阻塞等待", _HEAD_LOCK_RETRIES)
                head = db.scalars(base.with_for_update()).first()
                break
            time.sleep(_HEAD_LOCK_BACKOFF * (attempt + 1))
    if head is None:
        # 迁移已初始化单行；这里只兜底极端场景（表刚建好还没插种子行）
        head = AuditChainHead(chain_key=CHAIN_KEY, last_seq=0, last_hash="", last_row_id=0)
        db.add(head)
        db.flush([head])
        head = db.scalars(base.with_for_update()).first() or head
    return head


def _write_row(
    db: Session,
    *,
    user_id: int | None,
    module: str,
    action: str,
    biz_type: str,
    biz_id: int | None,
    detail: Any,
    trace_id: str,
    ip: str,
    field_name: str,
    old_value: Any,
    new_value: Any,
    reason: str,
    user_agent: str,
) -> None:
    from app.modules.admin.models import AuditLog

    ctx = reqctx.current()
    now = _server_now(db)
    head = _lock_head(db)

    seq = int(head.last_seq or 0) + 1
    prev_hash = head.last_hash or ""

    row = AuditLog(
        user_id=user_id,
        module=module,
        action=action,
        biz_type=biz_type,
        biz_id=biz_id,
        detail=_text(detail),
        trace_id=trace_id or ctx.trace_id or None,
        ip=ip or ctx.ip or None,
        field_name=field_name or "",
        old_value=_text(old_value),
        new_value=_text(new_value),
        reason=_text(reason) if reason else None,
        user_agent=user_agent or ctx.user_agent or "",
        create_time=now,
        chain_seq=seq,
        prev_hash=prev_hash,
        hash_alg=HASH_ALG,
        key_version=KEY_VERSION,
    )
    row.row_hash = compute_row_hash(prev_hash, _row_payload(row))
    db.add(row)
    try:
        db.flush([row])
    except Exception:
        db.expunge(row)
        raise

    head.last_seq = seq
    head.last_hash = row.row_hash
    head.last_row_id = row.id
    head.key_version = KEY_VERSION


def _note_failure(
    db: Session,
    *,
    user_id: int | None,
    module: str,
    action: str,
    biz_type: str,
    biz_id: int | None,
    exc: Exception,
) -> None:
    """审计写失败本身也要留痕（证据缺口台账，只追加）。

    **必须走独立 session**：调用进来时业务 session 往往已经被毒化
    （链头 `FOR UPDATE NOWAIT` 抢锁失败、列超长 DataError 等都会让
    SessionTransaction 进入 inactive 状态），在同一个 session 上再
    `db.add` + `db.flush()` 只会抛 `PendingRollbackError` 并被这里的
    `except` 吞掉 —— 结果是「业务 500 + 台账为空」，缺口彻底不可见。

    同时递增 `sys_audit_chain_head.write_failures`，让链校验面板能报出
    真实缺口数（此前该列全仓无任何递增代码，恒为 0）。
    """
    from app.core.db import SessionLocal

    s = SessionLocal()
    try:
        from app.modules.admin.models import AuditChainHead, AuditFailure

        s.add(
            AuditFailure(
                user_id=user_id,
                module=module,
                action=action,
                biz_type=biz_type,
                biz_id=biz_id,
                error=f"{exc.__class__.__name__}: {exc}"[:255],
                detail=_text(str(exc)),
            )
        )
        head = s.scalar(select(AuditChainHead).where(AuditChainHead.chain_key == CHAIN_KEY))
        if head is not None:
            head.write_failures = int(head.write_failures or 0) + 1
        s.commit()
    except Exception:  # noqa: BLE001 台账写不了也不能阻断业务
        logger.exception("audit failure note failed")
        try:
            s.rollback()
        except Exception:  # noqa: BLE001
            pass
    finally:
        s.close()


def record(
    db: Session,
    *,
    user_id: int | None,
    module: str,
    action: str,
    biz_type: str = "",
    biz_id: int | None = None,
    detail: Any = None,
    trace_id: str = "",
    ip: str = "",
    field_name: str = "",
    old_value: Any = None,
    new_value: Any = None,
    reason: str = "",
    user_agent: str = "",
    strict: bool | None = None,
) -> None:
    """写审计（字段级 + 哈希链）。

    默认尽力而为：失败只记 `sys_audit_failure`，不阻断业务。
    `strict=True`（或全局开关 `audit.strict.enabled` 打开）时失败抛
    `ADMIN_AUDIT_WRITE_FAILED`，由调用方的 `db.commit()` 回滚整个事务。

    **SAVEPOINT 是这里的承重结构**：链头抢锁（`FOR UPDATE NOWAIT`）失败、
    列超长 DataError 等都会让 session 进入 inactive 状态，之后任何
    `flush`/`commit` 都抛 `PendingRollbackError`。若不在 SAVEPOINT 内写审计，
    「审计失败不阻断业务」这条承诺就是假的 —— 实际结果是一次锁竞争导致
    业务 500 + 数据丢失 + 台账为空。`ROLLBACK TO SAVEPOINT` 之后外层事务
    恢复可用，审计行与链头更新一并回滚（不留链上空洞，seq 由下次复用），
    缺口由 `_note_failure` 走独立 session 记录。
    """
    try:
        with db.begin_nested():
            _write_row(
                db,
                user_id=user_id,
                module=module,
                action=action,
                biz_type=biz_type,
                biz_id=biz_id,
                detail=detail,
                trace_id=trace_id,
                ip=ip,
                field_name=field_name,
                old_value=old_value,
                new_value=new_value,
                reason=reason,
                user_agent=user_agent,
            )
    except Exception as exc:  # noqa: BLE001
        logger.exception("audit write failed module=%s action=%s", module, action)
        _note_failure(
            db,
            user_id=user_id,
            module=module,
            action=action,
            biz_type=biz_type,
            biz_id=biz_id,
            exc=exc,
        )
        if strict or _strict_enabled(db):
            raise BizException(R.ADMIN_AUDIT_WRITE_FAILED) from exc


# ---------------- 校验 ----------------
def verify_chain(db: Session, *, mode: str = "full", from_seq: int | None = None) -> dict:
    """校验审计链完整性。

    四件事：① chain_seq 连续（断号 = 有行被删）② prev_hash 与上一行相连
    ③ 重算 row_hash 比对（内容被改）④ 链头与最后一行一致（链头被改）。
    """
    from app.modules.admin.models import AuditChainHead, AuditLog

    head = db.scalar(select(AuditChainHead).where(AuditChainHead.chain_key == CHAIN_KEY))
    legacy_rows = (
        db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.chain_seq.is_(None))) or 0
    )

    anchor = load_anchor()
    start_seq: int | None = None
    if from_seq is not None:
        start_seq = int(from_seq)
    elif mode == "since_anchor" and anchor:
        start_seq = int(anchor["seq"]) + 1

    stmt = select(AuditLog).where(AuditLog.chain_seq.is_not(None)).order_by(AuditLog.chain_seq)
    if start_seq is not None:
        stmt = stmt.where(AuditLog.chain_seq >= start_seq)

    prev_hash = ""
    expected = 1
    if start_seq is not None and start_seq > 1:
        prior = db.scalar(select(AuditLog).where(AuditLog.chain_seq == start_seq - 1))
        prev_hash = (prior.row_hash or "") if prior else ""
        expected = start_seq

    broken: dict[str, Any] | None = None
    checked = 0
    first_seq: int | None = None
    last_seq: int | None = None
    last_row: Any = None
    # 分批流式读（每批 5000）：百万级审计行时原先的 .all() 会把整条链载入内存
    # （单请求数百 MB + 全量 sha256），这里改成服务端游标 + 逐行校验。
    for r in db.scalars(stmt).yield_per(5000):
        if first_seq is None:
            first_seq = r.chain_seq
        checked += 1
        if r.chain_seq != expected:
            broken = {
                "seq": r.chain_seq,
                "rowId": r.id,
                "reason": "seq_gap",
                "expected": expected,
                "actual": r.chain_seq,
            }
            break
        if (r.prev_hash or "") != (prev_hash or ""):
            broken = {
                "seq": r.chain_seq,
                "rowId": r.id,
                "reason": "prev_hash_mismatch",
                "expected": prev_hash,
                "actual": r.prev_hash,
            }
            break
        # 按该行落库的 key_version 选密钥；存量行（NULL/空）按 v1（jwt_secret 派生）。
        # 独立根密钥上线后，历史行仍能用旧密钥校验，无需重算整条链。
        row_version = (getattr(r, "key_version", "") or "").strip() or "v1"
        calc = compute_row_hash(prev_hash, _row_payload(r), row_version)
        if calc != (r.row_hash or ""):
            broken = {
                "seq": r.chain_seq,
                "rowId": r.id,
                "reason": "row_hash_mismatch",
                "expected": calc,
                "actual": r.row_hash,
                "keyVersion": row_version,
            }
            break
        prev_hash = r.row_hash or ""
        expected = r.chain_seq + 1
        last_seq = r.chain_seq
        last_row = r

    head_matches = True
    if broken is None and last_row is not None and head is not None:
        if int(head.last_seq or 0) != int(last_row.chain_seq or 0) or (head.last_hash or "") != (
            last_row.row_hash or ""
        ):
            head_matches = False
            broken = {
                "seq": head.last_seq,
                "rowId": head.last_row_id,
                "reason": "head_mismatch",
                "expected": last_row.row_hash,
                "actual": head.last_hash,
            }

    anchor_info: dict[str, Any] | None = None
    if anchor:
        anchor_info = {
            "seq": anchor["seq"],
            "hash": anchor["hash"],
            "at": anchor["at"],
            "file": anchor["file"],
            "truncated": False,
            "match": None,
        }
        if head is not None and int(head.last_seq or 0) < int(anchor["seq"]):
            anchor_info["truncated"] = True
        else:
            anchored_row = db.scalar(select(AuditLog).where(AuditLog.chain_seq == anchor["seq"]))
            if anchored_row is None:
                anchor_info["truncated"] = True
            else:
                anchor_info["match"] = (anchored_row.row_hash or "") == anchor["hash"]

    truncated = bool(anchor_info and anchor_info.get("truncated"))
    return {
        "ok": broken is None and head_matches and not truncated,
        "mode": mode,
        "checked": checked,
        "firstSeq": first_seq,
        "lastSeq": last_seq,
        "headSeq": int(head.last_seq or 0) if head else 0,
        "headHash": (head.last_hash or "") if head else "",
        "headMatchesLastRow": head_matches,
        "brokenAt": broken,
        "anchor": anchor_info,
        "legacyRows": int(legacy_rows),
        "writeFailures": int(head.write_failures or 0) if head else 0,
        "hashAlg": HASH_ALG,
        "keyVersion": KEY_VERSION,
    }


def evidence_detail(db: Session, row_id: int) -> dict:
    """单条审计证据详情：链上位置 + 重算哈希比对。"""
    from app.modules.admin.models import AuditLog

    row = db.get(AuditLog, row_id)
    if row is None:
        raise BizException(R.GENERIC_NOT_FOUND, "审计记录不存在")

    payload = _row_payload(row)
    row_version = (getattr(row, "key_version", "") or "").strip() or "v1"
    recalculated = compute_row_hash(row.prev_hash or "", payload, row_version) if row.chain_seq else ""
    return {
        "id": row.id,
        "chainSeq": row.chain_seq,
        "prevHash": row.prev_hash,
        "rowHash": row.row_hash,
        "hashAlg": row.hash_alg,
        "keyVersion": row_version,
        "recalculatedHash": recalculated,
        "hashValid": bool(row.chain_seq) and recalculated == (row.row_hash or ""),
        "createTime": _fmt_ts(row.create_time),
        "userId": row.user_id,
        "module": row.module,
        "action": row.action,
        "bizType": row.biz_type,
        "bizId": row.biz_id,
        "fieldName": row.field_name,
        "oldValue": row.old_value,
        "newValue": row.new_value,
        "reason": row.reason,
        "detail": row.detail,
        "traceId": row.trace_id,
        "ip": row.ip,
        "ipRegion": ipgeo.resolve_region(row.ip),
        "userAgent": row.user_agent,
    }


# ---------------- 锚点（DB 之外的文件） ----------------
def _anchor_dir() -> Path:
    return Path(settings.audit_anchor_dir)


def _sign_anchor(seq: int, chain_hash: str, ts: str) -> str:
    msg = f"{seq}|{chain_hash}|{ts}".encode()
    return hmac.new(derive_key("audit-anchor"), msg, hashlib.sha256).hexdigest()[:32]


def write_anchor(db: Session) -> dict:
    """把当前链头锚定到 DB 之外的文件（只追加）。

    锚点文件不在数据库里 —— 整库被替换/重建时，锚点仍在，
    校验即可发现"链被截断或重写"。
    """
    from app.modules.admin.models import AuditChainHead

    head = db.scalar(select(AuditChainHead).where(AuditChainHead.chain_key == CHAIN_KEY))
    if head is None:
        raise BizException(R.GENERIC_NOT_FOUND, "审计链头不存在")

    seq = int(head.last_seq or 0)
    chain_hash = head.last_hash or ""
    ts = datetime.now().isoformat(timespec="milliseconds")
    directory = _anchor_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"anchor-{datetime.now().strftime('%Y%m%d')}.txt"
    with open(path, "a", encoding="utf-8") as fp:
        fp.write(f"{seq}|{chain_hash}|{ts}|{_sign_anchor(seq, chain_hash, ts)}\n")

    head.anchored_seq = seq
    head.anchored_hash = chain_hash
    head.anchored_at = datetime.now()
    db.flush()
    return {"seq": seq, "hash": chain_hash, "at": ts, "file": str(path)}


def load_anchor() -> dict | None:
    """读取最新锚点（以 DB 之外的文件为准）。"""
    directory = _anchor_dir()
    if not directory.is_dir():
        return None
    files = sorted(directory.glob("anchor-*.txt"))
    latest: dict[str, Any] | None = None
    for file in files:
        try:
            content = file.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in content.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            try:
                seq = int(parts[0])
            except ValueError:
                continue
            latest = {"seq": seq, "hash": parts[1], "at": parts[2], "file": str(file)}
    return latest


def list_anchors(limit: int = 50) -> list[dict]:
    """锚点历史（倒序）。"""
    directory = _anchor_dir()
    if not directory.is_dir():
        return []
    out: list[dict] = []
    for file in sorted(directory.glob("anchor-*.txt"), reverse=True):
        try:
            content = file.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in content.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            try:
                seq = int(parts[0])
            except ValueError:
                continue
            out.append(
                {
                    "seq": seq,
                    "hash": parts[1],
                    "at": parts[2],
                    "file": str(file),
                    "sigValid": len(parts) > 3 and parts[3] == _sign_anchor(seq, parts[1], parts[2]),
                }
            )
    out.sort(key=lambda x: x["seq"], reverse=True)
    return out[:limit]


# ---------------- 审计缺口台账查询（P1-9） ----------------


def list_audit_failures(
    db: Session,
    *,
    page: int = 1,
    size: int = 20,
    module: str = "",
    action: str = "",
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict:
    """`sys_audit_failure` 分页查询（**审计缺口可见化**）。

    此前该表只有写入（`_note_failure`）**没有任何查询端点** —— 合规上「审计开了不等于合格」，
    缺口写进去了但没人看得见，等于没有可发现性。

    `sys_audit_failure` 继承 `AppendOnlyModel`（无 `deleted` / `version`），所以这里
    手写查询，**不**走 `apply_list_filters`（它依赖 `hasattr(model, "deleted")` 守卫）。

    挂载方式（`admin/router.py` 不在本次改动清单内）：
        @router.get("/audit-failures")
        def audit_failures(page: int = 1, size: int = 20, module: str = "", ...,
                           current: User = Depends(require_perm("admin:audit:list")),
                           db: Session = Depends(get_db)):
            return audit_svc.list_audit_failures(db, page=page, size=size, module=module, ...)
    """
    from app.modules.admin.models import AuditFailure

    page = max(1, int(page or 1))
    size = max(1, min(int(size or 20), 200))

    conds = []
    if module:
        conds.append(AuditFailure.module == module)
    if action:
        conds.append(AuditFailure.action == action)
    if start is not None:
        conds.append(AuditFailure.create_time >= start)
    if end is not None:
        conds.append(AuditFailure.create_time <= end)

    count_stmt = select(func.count()).select_from(AuditFailure)
    list_stmt = select(AuditFailure)
    for c in conds:
        count_stmt = count_stmt.where(c)
        list_stmt = list_stmt.where(c)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            list_stmt.order_by(AuditFailure.id.desc()).offset((page - 1) * size).limit(size)
        ).all()
    )
    items = [
        {
            "id": r.id,
            "userId": r.user_id,
            "module": r.module or "",
            "action": r.action or "",
            "bizType": r.biz_type or "",
            "bizId": r.biz_id,
            "error": r.error or "",
            "attemptedSeq": int(getattr(r, "attempted_seq", 0) or 0),
            "detail": r.detail or "",
            "createTime": _fmt_ts(getattr(r, "create_time", None)),
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size}
