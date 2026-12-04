"""统一编号服务：规则可配（前缀+结构化日期位+流水），分类映射 + 兜底规则，DB 行锁防重（并发安全）。"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.admin.models import NumberRule, NumberSeq

_CYCLE_FORMAT = {"daily": "%Y%m%d", "monthly": "%Y%m", "yearly": "%Y"}


def _period_key(rule: NumberRule, now: datetime) -> str:
    fmt = _CYCLE_FORMAT.get(rule.reset_cycle)
    return now.strftime(fmt) if fmt else "-"


def _date_part(rule: NumberRule, now: datetime) -> str:
    """结构化年/月/日位数优先；全 0 时回退兼容旧的 strftime date_format。"""
    parts = []
    if rule.year_digits:
        parts.append(now.strftime("%Y" if rule.year_digits == 4 else "%y"))
    if rule.month_digits:
        parts.append(now.strftime("%m"))
    if rule.day_digits:
        parts.append(now.strftime("%d"))
    if parts:
        return "".join(parts)
    if rule.date_format:
        return now.strftime(rule.date_format)
    return ""


def format_no(rule: NumberRule, period: str, seq: int, now: datetime | None = None) -> str:
    """拼单号。

    P1-28①：`now` 必须由调用方传入（`next_no` / `preview_no` / `reset_seq` 各自只取一次
    `datetime.now()`）。旧实现内部重新 `datetime.now()`，与 `next_no:60` 的 `now`
    不是同一时刻 —— 跨日/跨月/跨年边界时 `period_key` 是前一天而日期位是后一天，
    且计数器取自错误周期（号段直接错乱）。缺省仍取当前时间，兼容外部调用。
    """
    now = now or datetime.now()
    parts = [p for p in (rule.prefix, _date_part(rule, now), str(seq).rjust(rule.seq_len, "0")) if p]
    return (rule.separator or "").join(parts)


def resolve_rule(db: Session, biz_type: str, category: str | None = None) -> NumberRule | None:
    """精确匹配 biz_type+category_key；未命中回退 biz_type 兜底规则（category_key 为空）。"""
    stmt = select(NumberRule).where(
        NumberRule.biz_type == biz_type, NumberRule.enabled == 1, NumberRule.deleted == 0
    )
    if category:
        rule = db.scalar(stmt.where(NumberRule.category_key == category))
        if rule:
            return rule
    return db.scalar(stmt.where(NumberRule.category_key == ""))


def next_no(db: Session, biz_type: str, category: str | None = None) -> str:
    rule = resolve_rule(db, biz_type, category)
    if not rule:
        raise BizException(R.ADMIN_NUMBER_CONFLICT, f"编号规则不存在：{biz_type}")

    now = datetime.now()
    period = _period_key(rule, now)

    row = db.scalar(
        select(NumberSeq).where(NumberSeq.rule_id == rule.id, NumberSeq.period_key == period).with_for_update()
    )
    if row is None:
        try:
            with db.begin_nested():  # savepoint：并发首建撞唯一键只回滚本次插入
                row = NumberSeq(rule_id=rule.id, period_key=period, value=0)
                db.add(row)
                db.flush()
        except IntegrityError:
            # 另一事务已先行创建，重读并加行锁
            row = db.scalar(
                select(NumberSeq).where(NumberSeq.rule_id == rule.id, NumberSeq.period_key == period).with_for_update()
            )
    # seq_start：新周期/重置后首个号不低于起始值
    row.value = max(row.value + 1, rule.seq_start or 1)
    db.flush()
    return format_no(rule, period, row.value, now)


def preview_no(rule: NumberRule, seq: int | None = None) -> str:
    """管理页预览（不占号），默认取规则起始值。"""
    now = datetime.now()
    period = _period_key(rule, now)
    return format_no(rule, period, seq if seq is not None else (rule.seq_start or 1), now)


def current_head(db: Session, biz_type: str, category: str | None = None) -> str:
    """当前周期单号的「前缀 + 日期位」部分（**不含**流水位）。

    供「计数器可能被重置 / 落后于存量数据」的域按前缀做 `SELECT MAX(...)` 定位：
    单号形如 `LJ202611210001`，前缀固定、流水位定长，同前缀下字符串序 == 数值序。
    """
    rule = resolve_rule(db, biz_type, category)
    if not rule:
        return ""
    now = datetime.now()
    sample = format_no(rule, _period_key(rule, now), 1, now)
    return sample[: len(sample) - rule.seq_len] if rule.seq_len else sample


def sync_seq_to_existing(db: Session, biz_type: str, max_existing: str, category: str | None = None) -> bool:
    """把当前周期计数器**一次性**推到 `max_existing` 的流水位（落后才推，返回是否推进）。

    替代「逐号试探」：计数器被重置 / 清库后落后于存量数据时，先用一条
    `SELECT MAX(单号) WHERE 单号 LIKE '<head>%'` 定位，再把计数器直接推到位，
    下一次 `next_no()` 就是空号 —— 避免每轮重取 `FOR UPDATE` 行锁 + 一次 SELECT
    的 N 轮试探（旧的资产域实现 100 轮，落后 ≥100 直接抛 `ADMIN_NUMBER_CONFLICT`）。

    `max_existing` 不属于当前周期（前缀 + 日期位不同）时**不动计数器**。
    """
    rule = resolve_rule(db, biz_type, category)
    if not rule or not max_existing:
        return False
    now = datetime.now()
    period = _period_key(rule, now)
    head = format_no(rule, period, 1, now)
    head = head[: len(head) - rule.seq_len] if rule.seq_len else head
    if not head or not max_existing.startswith(head):
        return False
    tail = max_existing[len(head) :]
    if not tail.isdigit():
        return False
    want = int(tail)
    row = db.scalar(
        select(NumberSeq).where(NumberSeq.rule_id == rule.id, NumberSeq.period_key == period).with_for_update()
    )
    if row is None:
        # 本周期还没取过号：next_no 会新建计数器并从 seq_start 开始，无需推
        return False
    if row.value >= want:
        return False
    row.value = want
    db.flush()
    return True


def reset_seq(db: Session, rule: NumberRule, value: int = 0) -> str:
    """把当前周期的序列计数器重置为 value（下个号 = max(value+1, seq_start)）。返回周期键。"""
    now = datetime.now()
    period = _period_key(rule, now)
    row = db.scalar(
        select(NumberSeq).where(NumberSeq.rule_id == rule.id, NumberSeq.period_key == period).with_for_update()
    )
    if row is None:
        # P1-28②：并发重置（两个管理员同时点「重置序列」）时双方都查不到行 → 双方都插入
        # → 唯一键冲突 IntegrityError 未捕获 → 500。next_no:68 已有 savepoint 保护，这里补齐。
        try:
            with db.begin_nested():
                row = NumberSeq(rule_id=rule.id, period_key=period, value=0)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.scalar(
                select(NumberSeq)
                .where(NumberSeq.rule_id == rule.id, NumberSeq.period_key == period)
                .with_for_update()
            )
    if row is None:  # 极端兜底：唯一键冲突后仍读不到（并发事务尚未提交）
        raise BizException(R.ADMIN_NUMBER_CONFLICT, f"编号序列初始化冲突：{rule.biz_type}/{period}")
    row.value = value
    db.flush()
    return period
