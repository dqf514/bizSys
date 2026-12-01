"""TPCworkflow 表单流水号：模板解析、周期重置与数据库原子递增。"""

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.oa.models import OaForm, OaSerialCounter
from app.modules.oa.schemas import FormFieldIn

SEQ_RE = re.compile(r"\{SEQ(?::(\d+))?\}", re.IGNORECASE)


def normalize_serial_config(field: FormFieldIn) -> dict:
    props = field.props or {}
    serial = props.get("serial") if isinstance(props.get("serial"), dict) else {}
    try:
        digits = int(serial.get("seqDigits", props.get("seqDigits", 4)))
    except (TypeError, ValueError):
        digits = 4
    return {
        "pattern": str(props.get("pattern") or serial.get("pattern") or "").strip(),
        "prefix": str(serial.get("prefix") or props.get("prefix") or "").strip(),
        "suffix": str(serial.get("suffix") or props.get("suffix") or "").strip(),
        "seqDigits": max(1, min(10, digits)),
        "resetCycle": str(serial.get("resetCycle") or props.get("resetCycle") or "day").lower(),
        "scope": str(serial.get("scope") or props.get("scope") or "company").lower(),
        "datePart": str(serial.get("datePart") or props.get("datePart") or "YYYYMMDD"),
        "separator": str(
            serial.get("separator") if serial.get("separator") is not None else props.get("separator", "-")
        ),
    }


def build_serial_pattern(config: dict) -> str:
    if config["pattern"]:
        return config["pattern"]
    date_token = {
        "none": "",
        "YYYY": "{YYYY}",
        "YYYYMM": "{YYYYMM}",
        "YYYYMMDD": "{YYYYMMDD}",
    }.get(config["datePart"], "{YYYYMMDD}")
    seq_token = f"{{SEQ:{config['seqDigits']}}}"
    separator = config["separator"]
    if date_token:
        return f"{config['prefix']}{date_token}{separator}{seq_token}{config['suffix']}"
    if config["prefix"] and separator:
        return f"{config['prefix']}{separator}{seq_token}{config['suffix']}"
    return f"{config['prefix']}{seq_token}{config['suffix']}"


def render_serial_pattern(pattern: str, seq: int, now: datetime) -> str:
    def replace_seq(match: re.Match) -> str:
        digits = int(match.group(1) or 4)
        return str(seq).zfill(max(1, min(10, digits)))

    text = SEQ_RE.sub(replace_seq, pattern)
    for token, value in (
        ("{YYYYMMDD}", now.strftime("%Y%m%d")),
        ("{YYYYMM}", now.strftime("%Y%m")),
        ("{YYYY}", now.strftime("%Y")),
        ("{YY}", now.strftime("%y")),
        ("{MM}", now.strftime("%m")),
        ("{DD}", now.strftime("%d")),
    ):
        text = text.replace(token, value)
    return text


def _cycle_bucket(reset_cycle: str, now: datetime) -> str:
    if reset_cycle in {"never", "none"}:
        return "all"
    if reset_cycle == "month" or reset_cycle == "monthly":
        return now.strftime("%Y%m")
    if reset_cycle == "year" or reset_cycle == "yearly":
        return now.strftime("%Y")
    return now.strftime("%Y%m%d")


def _next_value(db: Session, key: str) -> int:
    row = db.scalar(select(OaSerialCounter).where(OaSerialCounter.counter_key == key).with_for_update())
    if row is None:
        try:
            with db.begin_nested():
                row = OaSerialCounter(counter_key=key, last_value=0)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.scalar(select(OaSerialCounter).where(OaSerialCounter.counter_key == key).with_for_update())
    row.last_value = int(row.last_value or 0) + 1
    db.flush()
    return row.last_value


def apply_serial_numbers(db: Session, fields: list[FormFieldIn], data: dict, form: OaForm, user: User) -> None:
    now = datetime.now()
    for field in fields:
        if field.type != "serial_no" or not field.key:
            continue
        config = normalize_serial_config(field)
        cycle = _cycle_bucket(config["resetCycle"], now)
        if config["scope"] == "global":
            prefix = f"serial:g:{field.key}"
        elif config["scope"] == "definition":
            prefix = f"serial:f:{form.id}:{field.key}"
        else:
            prefix = f"serial:c:{user.dept_id or 0}:{form.id}:{field.key}"
        sequence = _next_value(db, f"{prefix}:{cycle}"[:255])
        data[field.key] = render_serial_pattern(build_serial_pattern(config), sequence, now)
