"""OA 服务：表单校验 / 发起（接 F1 审批引擎，未绑定直通）/ 统计 / 异常干预 / 流程事件回写。"""

import ast
import json
import math
import re
from datetime import date, datetime

from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.events import ApprovalCompleted, ApprovalRejected, ApprovalWithdrawn, subscribe
from app.common.pagination import PageParams, page_result
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.admin.models import Dept, UserDept
from app.modules.approval import engine, registry
from app.modules.approval import service as approval_svc
from app.modules.approval.condition import eval_rule_value
from app.modules.approval.graph import parse_json
from app.modules.approval.models import (
    ApprovalCc,
    ApprovalDefinition,
    ApprovalInstance,
    ApprovalNode,
    ApprovalRecord,
    ApprovalTask,
)
from app.modules.auth.models import User
from app.modules.contract.models import Contract
from app.modules.crm.models import Customer
from app.modules.oa import attachments as attachment_svc
from app.modules.oa import record_sets as record_set_svc
from app.modules.oa import serial_no as serial_no_svc
from app.modules.oa.models import OaForm, OaInstance
from app.modules.oa.schemas import (
    ATTENDANCE_REF_TYPES,
    EXPOSABLE_TYPES,
    HR_REF_TYPES,
    LAYOUT_TYPES,
    OPTION_TYPES,
    ConditionGroup,
    FormFieldIn,
)
from app.modules.report.models import Report
from app.modules.task.models import Task
from app.services.numbering import next_no

# ---------------- 公式表达式（E1：企业微信 Formula 控件） ----------------

# 企业微信公式写法形如「Money-a + Money-b」：控件类型前缀 + 控件标识
_FORMULA_PREFIX_RE = re.compile(r"\b(?:Money|Number|money|number)-")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
# E1：聚合函数 SUM(表key.列key) / HOURS(字段key) —— 移植自企微公式控件
_SUM_CALL_RE = re.compile(r"\bSUM\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)")
_HOURS_CALL_RE = re.compile(r"\bHOURS\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)")
_ROUND_CALL_RE = re.compile(r"\bROUND\(\s*([^,()]+?)\s*(?:,\s*(\d+)\s*)?\)")
_AGG_TOKEN_RE = re.compile(r"^__agg\d+__$")


def _formula_refs(expr: str) -> list[str]:
    """提取公式引用的控件标识（去重，保持出现顺序）。"""
    src = _FORMULA_PREFIX_RE.sub("", expr or "")
    src = _SUM_CALL_RE.sub(" ", src)
    src = _HOURS_CALL_RE.sub(" ", src)
    src = re.sub(r"\bROUND\s*\(", "(", src, flags=re.IGNORECASE)
    refs: list[str] = []
    for m in _IDENT_RE.finditer(src):
        name = m.group(0)
        if name not in refs:
            refs.append(name)
    return refs


def _hours_of(value) -> float | None:
    """假勤时长（小时）归一：数值 / {"hours":n} / 起止日期对。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, dict):
        if "hours" in value:
            try:
                v = float(value["hours"])
                return v if math.isfinite(v) else None
            except (TypeError, ValueError, OverflowError):
                return None
        start, end = value.get("start"), value.get("end")
        if start and end:
            return _hours_between(start, end)
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return _hours_between(value[0], value[1])
    return None


def _hours_between(start, end) -> float | None:
    """起止时间差（小时）；按天对齐时按自然日 ×24。"""
    s = _parse_datetime(start)
    e = _parse_datetime(end)
    if s is None or e is None:
        return None
    delta = (e - s).total_seconds() / 3600.0
    if delta < 0:
        return None
    return delta


def _parse_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if not isinstance(value, str):
        return None
    raw = value.strip().replace("/", "-")
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _sum_of_column(data: dict, table_key: str, col_key: str) -> float | None:
    """明细表某列求和（无表 / 无列 → None）。"""
    rows = data.get(table_key)
    if not isinstance(rows, list):
        return None
    total = 0.0
    found = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        cell = row.get(col_key)
        if isinstance(cell, bool) or cell is None or cell == "":
            continue
        try:
            if isinstance(cell, dict):
                cell = cell.get("rmb_amount", cell.get("amount"))
            total += float(cell)
        except (TypeError, ValueError, OverflowError):
            return None
        found = True
    if not found:
        return 0.0
    return total if math.isfinite(total) else None


def _extract_aggregates(expr: str) -> tuple[str, list[tuple[str, str]]]:
    """把 SUM(...)/HOURS(...) 抽成占位符，返回 (剩余表达式, [(kind, arg)])。"""
    calls: list[tuple[str, str]] = []

    def _sum_sub(m: re.Match) -> str:
        calls.append(("sum", f"{m.group(1)}.{m.group(2)}"))
        return f"__agg{len(calls) - 1}__"

    def _hours_sub(m: re.Match) -> str:
        calls.append(("hours", m.group(1)))
        return f"__agg{len(calls) - 1}__"

    def _round_sub(m: re.Match) -> str:
        calls.append(("round", f"{m.group(1)}|{m.group(2) or '0'}"))
        return f"__agg{len(calls) - 1}__"

    src = _ROUND_CALL_RE.sub(_round_sub, expr)
    src = _SUM_CALL_RE.sub(_sum_sub, src)
    src = _HOURS_CALL_RE.sub(_hours_sub, src)
    return src, calls


def _eval_formula(expr: str, data: dict) -> float | None:
    """受限公式求值：只允许 ``+ - * /``、数字、字段引用与 SUM()/HOURS() 聚合；不可求值返回 None。"""
    src = _FORMULA_PREFIX_RE.sub("", expr or "").strip()
    if not src:
        return None
    src = src.replace("×", "*").replace("÷", "/").replace("－", "-").replace("＋", "+")

    src, calls = _extract_aggregates(src)
    agg_values: list[float] = []
    for kind, arg in calls:
        if kind == "sum":
            table_key, _, col_key = arg.partition(".")
            value = _sum_of_column(data, table_key, col_key)
        elif kind == "round":
            expression, _, digits = arg.rpartition("|")
            raw_value = _eval_formula(expression, data)
            value = round(raw_value, int(digits)) if raw_value is not None else None
        else:
            value = _hours_of(data.get(arg))
        if value is None:
            return None
        agg_values.append(value)

    def _repl(m: re.Match) -> str:
        name = m.group(0)
        if _AGG_TOKEN_RE.match(name):
            return name
        return f"_v({name!r})" if name in data else name

    src = _IDENT_RE.sub(_repl, src)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        return None
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Constant,
        ast.Name,
        ast.Load,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.USub,
        ast.UAdd,
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id == "_v"):
                return None
            if node.keywords or len(node.args) != 1:
                return None
            continue
        if not isinstance(node, allowed):
            return None

    def _v(key: str) -> float:
        val = data.get(key)
        if isinstance(val, bool):
            return 0.0
        if isinstance(val, dict):
            val = val.get("rmb_amount", val.get("amount"))
        try:
            fv = float(val)
            return fv if math.isfinite(fv) else 0.0
        except (TypeError, ValueError, OverflowError):
            return 0.0

    env: dict = {"_v": _v, "__builtins__": {}}
    for idx, value in enumerate(agg_values):
        env[f"__agg{idx}__"] = value
    try:
        out = float(eval(compile(tree, "<formula>", "eval"), env))
        return out if math.isfinite(out) else None
    except Exception:
        return None


def _compute_formulas(fields: list[FormFieldIn], data: dict) -> None:
    """提交前用服务端计算结果覆盖公式字段（前端算的值不作数）。

    P1-47：旧实现「求值失败就静默跳过」（``if value is not None``）—— 除零 / NameError /
    聚合参数缺失时服务端不覆盖，客户端提交的金额原样入库并通过 ``validate_data``，
    直接推翻「前端算的值不作数」。现在：表达式非空但不可求值 → 抛 OA_DATA_INVALID。
    （前端 ``frontend/src/modules/oa/formLogic.ts`` 需同口径：求值失败要报错而不是留空。）
    """
    failures: list[str] = []
    for table in fields:
        if table.type != "table" or not table.key:
            continue
        formula_columns = [c for c in table.columns if c.type == "formula" and c.key]
        if not formula_columns or not isinstance(data.get(table.key), list):
            continue
        for row in data[table.key]:
            if not isinstance(row, dict):
                continue
            for column in formula_columns:
                expression = str(column.props.get("expression") or column.props.get("formula") or "").strip()
                if not expression:
                    continue  # 未配置表达式 = 配置问题，不在提交时拦
                value = _eval_formula(expression, row)
                if value is None:
                    col_label = getattr(column, "label", "") or column.key
                    failures.append(f"明细「{table.label or table.key}」列「{col_label}」公式无法求值")
                    continue
                row[column.key] = value
    for f in fields:
        if f.type != "formula" or not f.key or not f.formula.strip():
            continue
        value = _eval_formula(f.formula, data)
        if value is None:
            failures.append(f"字段「{f.label or f.key}」公式无法求值")
            continue
        data[f.key] = value
    if failures:
        raise BizException(R.OA_DATA_INVALID, "；".join(failures[:5]))


def _workdays_between(start, end) -> int:
    count = 0
    cur = start
    from datetime import timedelta

    while cur <= end:
        if cur.weekday() < 5:
            count += 1
        cur += timedelta(days=1)
    return count


def _apply_auto_days(fields: list[FormFieldIn], data: dict) -> None:
    """按 `daterange` 的 `props.autoDaysKey` 在服务端权威重算目标数字字段（如「请假天数」，0.111.0）。

    算法与前端 `OaControl.vue` 完全一致：默认按自然日（起止均含）计；`countWorkdays` 为 true 按工作日计；
    `halfDay` 为 true 时开始选下午减 0.5 天、结束选上午减 0.5 天，最小 0。日期未选齐时清空目标字段（None），
    避免前端漏发事件或客户端伪造导致「请假天数」空白/错误（FB202612300005）。
    """
    by_key = {f.key: f for f in fields if f.key}
    for f in fields:
        if f.type != "daterange":
            continue
        props = f.props or {}
        target = str(props.get("autoDaysKey") or props.get("auto_days_key") or "").strip()
        if not target or target not in by_key:
            continue
        v = data.get(f.key)
        if isinstance(v, dict):
            start_raw, end_raw = v.get("start"), v.get("end")
            start_half, end_half = str(v.get("startHalf") or "am"), str(v.get("endHalf") or "pm")
        elif isinstance(v, (list, tuple)) and len(v) == 2:
            start_raw, end_raw = v[0], v[1]
            start_half, end_half = "am", "pm"
        else:
            start_raw, end_raw = None, None
            start_half, end_half = "am", "pm"
        start, end = _parse_date(start_raw), _parse_date(end_raw)
        if start is None or end is None or end < start:
            data[target] = None
            continue
        days = _workdays_between(start, end) if props.get("countWorkdays") else (end - start).days + 1
        if props.get("halfDay"):
            if start_half == "pm":
                days -= 0.5
            if end_half == "am":
                days -= 0.5
        data[target] = round(max(0.0, days), 1)


def _strip_apply_hidden(fields: list[FormFieldIn], data: dict) -> None:
    """填报提交时强制剥离 `props.applyHidden` 字段（如月度考核分数只允许考核人在审批节点填写）。"""
    for f in fields:
        if f.key and (f.props or {}).get("applyHidden"):
            data.pop(f.key, None)


def _score_of_form_data(raw: str | None) -> float | int | None:
    data = parse_json(raw, {}) or {}
    val = data.get("score") if isinstance(data, dict) else None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    return None


def _normalize_money_values(fields: list[FormFieldIn], data: dict) -> None:
    def normalize(value):
        if not isinstance(value, dict):
            return value
        try:
            amount = float(value.get("amount"))
            rate = float(value.get("exchange_rate", 1))
            if rate <= 0:
                return value
            value["rmb_amount"] = round(amount * rate, 2)
            value["currency"] = str(value.get("currency") or "CNY").upper()[:8]
        except (TypeError, ValueError):
            pass
        return value

    for field in fields:
        if not field.key:
            continue
        if field.type == "money" and field.key in data:
            data[field.key] = normalize(data[field.key])
        if field.type == "table":
            money_columns = [c.key for c in field.columns if c.type == "money"]
            if money_columns and isinstance(data.get(field.key), list):
                for row in data[field.key]:
                    if isinstance(row, dict):
                        for key in money_columns:
                            if key in row:
                                row[key] = normalize(row[key])


# ---------------- 表单 schema / 数据校验 ----------------


def validate_fields(fields: list[FormFieldIn]) -> None:
    """发布前校验字段定义（非法 → 62002）。"""
    errors: list[str] = []
    keys: set[str] = set()
    known_keys = {f.key for f in fields if f.key}
    for f in fields:
        label = f.label or f.key
        if f.type in LAYOUT_TYPES:
            continue  # 布局控件不占数据位
        if f.key in keys:
            errors.append(f"字段 key 重复：{f.key}")
        keys.add(f.key)
        if f.type in OPTION_TYPES and f.options_source == "manual" and not f.options and not f.cascade:
            errors.append(f"字段「{label}」需要配置选项")
        if f.type in OPTION_TYPES and f.options_source == "dict" and not f.dict_type:
            errors.append(f"字段「{label}」使用字典数据源但未配置字典类型")
        if f.type in OPTION_TYPES and f.options_source == "option_set" and not f.props.get("optionSetCode"):
            errors.append(f"字段「{label}」使用配置表数据源但未选择配置表")
        if f.expose_variable and f.type not in EXPOSABLE_TYPES:
            errors.append(f"字段「{label}」类型 {f.type} 不能作为流程变量")
        if f.cascade:
            parent = (f.cascade.get("parent") or "") if isinstance(f.cascade, dict) else ""
            if parent not in known_keys:
                errors.append(f"字段「{label}」级联父控件不存在：{parent or '未配置'}")
        if f.type == "resource":
            if not f.resource:
                errors.append(f"字段「{label}」未配置资源类型")
            for m in f.mappings:
                if m.to not in known_keys or m.to == f.key:
                    errors.append(f"字段「{label}」带出目标控件不存在：{m.to}")
        if f.type == "record_set" and not str(f.props.get("recordSetCode") or "").strip():
            errors.append(f"字段「{label}」未关联控件配置表")
        if f.type == "serial_no":
            serial = f.props.get("serial") if isinstance(f.props.get("serial"), dict) else {}
            try:
                digits = int(serial.get("seqDigits", f.props.get("seqDigits", 4)))
            except (TypeError, ValueError):
                digits = 0
            if not 1 <= digits <= 10:
                errors.append(f"字段「{label}」流水号序号位数应为 1-10")
        # ---- E1 新控件校验 ----
        if f.type == "table":
            if not f.columns:
                errors.append(f"字段「{label}」明细表未配置子列")
            col_keys: set[str] = set()
            for c in f.columns:
                if not c.key:
                    errors.append(f"字段「{label}」明细列「{c.label}」缺少标识")
                elif c.key in col_keys:
                    errors.append(f"字段「{label}」明细列标识重复：{c.key}")
                else:
                    col_keys.add(c.key)
                if c.type in OPTION_TYPES and not c.options:
                    errors.append(f"字段「{label}」明细列「{c.label}」选项未配置")
        if f.type == "formula":
            if not f.formula.strip():
                errors.append(f"字段「{label}」未配置计算公式")
            else:
                for ref in _formula_refs(f.formula):
                    if ref not in known_keys:
                        errors.append(f"字段「{label}」公式引用的控件不存在：{ref}")
                for kind, agg in _extract_aggregates(_FORMULA_PREFIX_RE.sub("", f.formula))[1]:
                    if kind == "sum":
                        table_key, _, col_key = agg.partition(".")
                        table_field = next((x for x in fields if x.key == table_key), None)
                        if table_field is None or table_field.type != "table":
                            errors.append(f"字段「{label}」公式引用的明细表不存在：{table_key}")
                        elif col_key not in {c.key for c in table_field.columns}:
                            errors.append(f"字段「{label}」公式引用的明细列不存在：{table_key}.{col_key}")
                    elif kind == "round":
                        continue
                    elif kind == "hours":
                        if agg not in known_keys:
                            errors.append(f"字段「{label}」公式引用的控件不存在：{agg}")
                    elif agg not in known_keys:
                        errors.append(f"字段「{label}」公式引用的控件不存在：{agg}")
        if f.type == "attendance" and f.ref_type not in ATTENDANCE_REF_TYPES:
            errors.append(f"字段「{label}」假勤原子类型非法（可选 {', '.join(ATTENDANCE_REF_TYPES)}）")
        if f.type == "hr_ref" and f.ref_type not in HR_REF_TYPES:
            errors.append(f"字段「{label}」人事原子类型非法（可选 {', '.join(HR_REF_TYPES)}）")
        for group, gname in ((f.show_when, "显示"), (f.required_when, "必填"), (f.readonly_when, "只读")):
            for r in (group.rules if group else []):
                if r.field not in known_keys:
                    errors.append(f"字段「{label}」{gname}条件引用控件不存在：{r.field}")
    if not fields:
        errors.append("至少需要一个字段")
    if errors:
        raise BizException(R.OA_SCHEMA_INVALID, "；".join(errors))


def _is_empty(v) -> bool:
    return v is None or v == "" or v == []


def _parse_date(v: str) -> date | None:
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


# ---------------- 条件逻辑求值（与前端 formLogic 语义一致） ----------------


def _eval_rule(rule, data: dict) -> bool:
    """单条条件求值。

    - 多选控件（实际值为数组）按「包含任一」判定 eq/ne/contains；
    - 区间（between）/ 集合（in）/ 空值（empty, not_empty）走审批引擎共用语义
      （``app.modules.approval.condition.eval_rule_value``），保证流程分支与表单条件口径一致。
    - ``rules`` 非空时本条是**条件组**，按 logic（and/or）递归求值。
    """
    if rule.rules:
        return _eval_rule_list(rule.rules, rule.logic, data)
    actual = data.get(rule.field)
    return eval_rule_value(rule.op, actual, rule.value, list_eq_contains=True)


def _eval_rule_list(rules, logic: str, data: dict) -> bool:
    if not rules:
        return True
    results = [_eval_rule(r, data) for r in rules]
    return all(results) if logic != "or" else any(results)


def eval_condition(group: ConditionGroup | None, data: dict) -> bool:
    """条件组求值：无规则视为恒真（未配置条件）。"""
    if not group or not group.rules:
        return True
    return _eval_rule_list(group.rules, group.logic, data)


def _visible(f: FormFieldIn, data: dict) -> bool:
    """showWhen 不满足 → 隐藏，提交时跳过校验。"""
    return f.visible and eval_condition(f.show_when, data)


def _effective_required(f: FormFieldIn, data: dict) -> bool:
    if f.required:
        return True
    if f.required_when and f.required_when.rules:
        return eval_condition(f.required_when, data)
    return False


def _allowed_options(f: FormFieldIn, data: dict) -> list[str] | None:
    """当前可选选项（str 列表）；None = 不做成员校验（字典源选项由字典维护）。"""
    if f.options_source in ("dict", "option_set"):
        return None
    if isinstance(f.cascade, dict):
        parent_val = data.get(f.cascade.get("parent") or "")
        mapping = f.cascade.get("map") or {}
        key = "" if parent_val is None else str(parent_val)
        allowed = mapping.get(key)
        if isinstance(allowed, list):
            return [str(o) for o in allowed]
    return [str(o) for o in f.options]


def _validate_value(f: FormFieldIn, v, errors: list[str], data: dict) -> None:
    label = f.label or f.key
    if _is_empty(v):
        if _effective_required(f, data):
            errors.append(f"{label} 为必填项")
        return
    if f.type in ("text", "textarea", "email", "location", "serial_no"):
        if not isinstance(v, str):
            errors.append(f"{label} 必须是文本")
        elif f.maxlength and len(v) > f.maxlength:
            errors.append(f"{label} 超长（最大 {f.maxlength} 字）")
        elif f.type == "email" and not _EMAIL_RE.match(v.strip()):
            errors.append(f"{label} 邮箱格式不正确")
    elif f.type == "money":
        amount = v.get("amount") if isinstance(v, dict) else v
        rate = v.get("exchange_rate", 1) if isinstance(v, dict) else 1
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            errors.append(f"{label} 必须是金额数字")
        elif isinstance(rate, bool) or not isinstance(rate, (int, float)) or rate <= 0:
            errors.append(f"{label} 汇率必须大于 0")
        elif amount <= 0:
            # FB202612150018 #18②：负金额/0 此前照单全收（前端 min=0 静默钳位把 -500
            # 洗成 0.00 又放行提交）——金额必须大于 0，报错直达用户输入。
            errors.append(f"{label} 金额必须大于 0")
    elif f.type in ("number", "plain_amount"):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            errors.append(f"{label} 必须是数字")
        else:
            # props.min/max 数值边界（FB202612160001：吊装物重量 -2 吨曾静默入库）。
            # 设计器/种子在 props 里声明边界，这里强制校验；未声明则行为不变。
            props = f.props or {}
            lo, hi = props.get("min"), props.get("max")
            if isinstance(lo, (int, float)) and not isinstance(lo, bool) and v < lo:
                errors.append(f"{label} 不能小于 {lo}")
            elif isinstance(hi, (int, float)) and not isinstance(hi, bool) and v > hi:
                errors.append(f"{label} 不能大于 {hi}")
    elif f.type == "date":
        if _parse_date(v) is None:
            errors.append(f"{label} 日期格式应为 YYYY-MM-DD")
    elif f.type == "datetime":
        if _parse_datetime(v) is None:
            errors.append(f"{label} 日期时间格式应为 YYYY-MM-DD HH:mm:ss")
    elif f.type == "time":
        try:
            datetime.strptime(str(v), "%H:%M:%S")
        except ValueError:
            errors.append(f"{label} 时间格式应为 HH:mm:ss")
    elif f.type == "daterange":
        start_raw, end_raw = (v.get("start"), v.get("end")) if isinstance(v, dict) else (
            (v[0], v[1]) if isinstance(v, (list, tuple)) and len(v) == 2 else (None, None)
        )
        start, end = _parse_date(start_raw), _parse_date(end_raw)
        if start is None or end is None:
            errors.append(f"{label} 应为有效的开始/结束日期")
        elif start > end:
            errors.append(f"{label} 结束日期不能早于开始日期")
    elif f.type in ("select", "radio"):
        allowed = _allowed_options(f, data)
        if allowed is not None and str(v) not in allowed:
            errors.append(f"{label} 选项非法")
    elif f.type in ("checkbox", "multi_select"):
        allowed = _allowed_options(f, data)
        if not isinstance(v, list) or (allowed is not None and any(str(x) not in allowed for x in v)):
            errors.append(f"{label} 选项非法")
    elif f.type == "switch":
        if not isinstance(v, bool):
            errors.append(f"{label} 应为开关布尔值")
    elif f.type in ("file", "image", "smart_receipt"):
        if not isinstance(v, list):
            errors.append(f"{label} 应为附件列表")
        else:
            for item in v:
                if isinstance(item, str) and item:
                    continue  # 历史 URL 数据兼容
                if (
                    not isinstance(item, dict)
                    or isinstance(item.get("id"), bool)
                    or not isinstance(item.get("id"), int)
                ):
                    errors.append(f"{label} 含无效附件，请重新上传")
                    break
    elif f.type in ("user", "contact", "dept_picker"):
        multiple = f.multiple or bool(f.props.get("multiple"))
        values = v if isinstance(v, list) else [v]
        if multiple and not isinstance(v, list):
            errors.append(f"{label} 应为 ID 列表")
        elif any(isinstance(x, bool) or not isinstance(x, int) for x in values):
            errors.append(f"{label} 应为 ID" + ("列表" if multiple else ""))
    elif f.type == "resource":
        rid = v.get("id") if isinstance(v, dict) else None
        if (
            not isinstance(v, dict)
            or isinstance(rid, bool)
            or not isinstance(rid, int)
            or not isinstance(v.get("name"), str)
        ):
            errors.append(f"{label} 应为资源对象（id + name）")
    elif f.type == "related_form":
        rows = v if isinstance(v, list) else [v]
        if any(not isinstance(x, dict) or not isinstance(x.get("id"), int) for x in rows):
            errors.append(f"{label} 应为关联申请单对象")
    elif f.type == "record_set":
        if not isinstance(v, dict) or not isinstance(v.get("data"), dict):
            errors.append(f"{label} 应为配置表记录对象")
    elif f.type == "table":
        if not isinstance(v, list):
            errors.append(f"{label} 应为明细表行列表")
        else:
            col_keys = {c.key for c in f.columns if c.key}
            for idx, row in enumerate(v):
                if not isinstance(row, dict):
                    errors.append(f"{label} 第 {idx + 1} 行不是对象")
                    continue
                for c in f.columns:
                    if not c.key:
                        continue
                    cell = row.get(c.key)
                    if c.required and _is_empty(cell):
                        errors.append(f"{label} 第 {idx + 1} 行「{c.label}」为必填项")
                        continue
                    if _is_empty(cell):
                        continue
                    numeric = cell.get("amount") if c.type == "money" and isinstance(cell, dict) else cell
                    if c.type in ("number", "money", "plain_amount") and (
                        isinstance(numeric, bool) or not isinstance(numeric, (int, float))
                    ):
                        errors.append(f"{label} 第 {idx + 1} 行「{c.label}」必须是数字")
                    elif c.type == "date" and _parse_date(cell) is None:
                        errors.append(f"{label} 第 {idx + 1} 行「{c.label}」日期格式应为 YYYY-MM-DD")
                    elif c.type in ("select", "radio") and c.options and str(cell) not in c.options:
                        errors.append(f"{label} 第 {idx + 1} 行「{c.label}」选项非法")
                    elif c.type in attachment_svc.ATTACHMENT_TYPES and (
                        not isinstance(cell, list)
                        or any(not isinstance(item, dict) or not isinstance(item.get("id"), int) for item in cell)
                    ):
                        errors.append(f"{label} 第 {idx + 1} 行「{c.label}」含无效附件")
                extra = set(row.keys()) - col_keys
                if extra:
                    errors.append(f"{label} 第 {idx + 1} 行含未定义列：{'、'.join(sorted(extra))}")
    elif f.type == "formula":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            errors.append(f"{label} 必须是数字")
    elif f.type == "phone":
        if not isinstance(v, str) or not _PHONE_RE.match(v.strip()):
            errors.append(f"{label} 手机号格式不正确")
    elif f.type in ("attendance", "hr_ref"):
        kind = v.get("kind") if isinstance(v, dict) else None
        allowed = ATTENDANCE_REF_TYPES if f.type == "attendance" else HR_REF_TYPES
        if not isinstance(v, dict) or kind not in allowed:
            errors.append(f"{label} 原子类型非法（可选 {'、'.join(allowed)}）")
        elif f.ref_type and kind != f.ref_type:
            errors.append(f"{label} 原子类型应为 {f.ref_type}")


def validate_data(fields: list[FormFieldIn], data: dict) -> None:
    """提交数据校验（非法 → 62003）；schema 之外的键忽略；布局控件与条件隐藏字段跳过。"""
    errors: list[str] = []
    data = data or {}
    for f in fields:
        if f.type in LAYOUT_TYPES or not f.key:
            continue
        if not _visible(f, data):
            continue
        _validate_value(f, data.get(f.key), errors, data)
    if errors:
        raise BizException(R.OA_DATA_INVALID, "；".join(errors))


def schema_of(form: OaForm) -> dict:
    return parse_json(form.schema_json, {}) or {}


def fields_of(form: OaForm) -> list[FormFieldIn]:
    return [FormFieldIn.model_validate(x) for x in schema_of(form).get("fields") or []]


def snapshot_fields(schema_text: str | None, form: OaForm) -> list[FormFieldIn]:
    """按实例自带 schema 快照解析字段（草稿/在途单据钉死在保存时版本，不随模板改版漂移）。"""
    raw = (parse_json(schema_text, {}) or {}).get("fields")
    if raw is None:
        return fields_of(form)
    return [FormFieldIn.model_validate(x) for x in raw]


def normalized_fields(form: OaForm) -> list[dict]:
    """统一输出 camelCase：种子/历史存量是 snake_case（FormFieldIn 双向兼容），前端只认 camel。"""
    return [f.model_dump(by_alias=True) for f in fields_of(form)]


def normalized_sections(form: OaForm) -> list[dict]:
    from app.modules.oa.schemas import FormSectionIn

    raw = schema_of(form).get("sections") or []
    sections = [FormSectionIn.model_validate(x).model_dump(by_alias=True) for x in raw]
    return sections or [{"id": "section_1", "title": "", "collapsed": False, "showWhen": None}]


def form_schema_payload(fields: list[FormFieldIn], sections: list, print_config: dict | None = None) -> str:
    return json.dumps(
        {
            "fields": [f.model_dump(by_alias=True) for f in fields],
            "sections": [s.model_dump(by_alias=True) for s in sections],
            "print": print_config or {},
        },
        ensure_ascii=False,
    )


# ---------------- 发起 / 直通 ----------------


def _exposed_variables(fields: list[FormFieldIn], data: dict) -> dict:
    return {
        f.key: data.get(f.key)
        for f in fields
        if f.key and f.expose_variable and _visible(f, data or {}) and not _is_empty(data.get(f.key))
    }


def _flow_variables(fields: list[FormFieldIn], data: dict, form: OaForm, user: User) -> dict:
    """流程变量 = 暴露字段 + ``org.*``（申请人组织）+ ``form.*``（表单身份）。

    E1：企微条件里大量引用「申请人」「申请部门」「表单类型」，统一收敛到这两个命名空间。
    """
    variables = _exposed_variables(fields, data)
    variables["org"] = {
        "applicantId": user.id,
        "applicantName": user.name or user.username,
        "deptId": user.dept_id,
        "deptName": user.dept_name or "",
    }
    variables["form"] = {
        "formKey": form.key,
        "formName": form.name,
        "category": form.category or "",
        "instanceNo": "",
    }
    return variables


def _form_payload(form: OaForm, with_schema: bool = True) -> dict:
    return {
        "id": form.id,
        "key": form.key,
        "name": form.name,
        "formVersion": form.form_version,
        "status": form.status,
        "category": form.category,
        "icon": form.icon,
        "sort": form.sort,
        "description": form.description,
        "flowDefinitionId": form.flow_definition_id,
        "fields": normalized_fields(form) if with_schema else None,
        "sections": normalized_sections(form) if with_schema else None,
        "print": (schema_of(form).get("print") or {}) if with_schema else None,
        "scope": _scope_of(form),
        "publishedAt": form.published_at.strftime("%Y-%m-%d %H:%M:%S") if form.published_at else "",
        "createTime": form.create_time.strftime("%Y-%m-%d %H:%M:%S") if form.create_time else "",
    }


def _dispatch_flow(db: Session, inst: OaInstance, form: OaForm, fields: list, data: dict, user: User) -> OaInstance:
    """提交分派（apply / submit_draft 共用）：有绑定流程走引擎，未绑定人工直通。

    表单显式「不绑定（提交直通）」或 OA 流程总开关关闭时直接直通（不再随机匹配其他 OA 流程）；
    绑定流程但定义被删除/停用时明确报 `OA_INVALID_STATE`，不静默串到其他流程。
    """
    flow_on = registry.flow_enabled(db, "oa")
    definition = db.get(ApprovalDefinition, form.flow_definition_id) if form.flow_definition_id else None
    if flow_on and form.flow_definition_id and (not definition or definition.deleted or not definition.enabled):
        raise BizException(R.OA_INVALID_STATE, "绑定的流程定义不存在或未启用")
    if not flow_on or not definition:
        # 表单显式「不绑定（提交直通）」或管理员关闭 OA 审批总开关 → 直接直通，不再随机匹配其他 OA 流程报 70005/70006
        inst.status = "approved"
        inst.finished_at = datetime.now()
        db.flush()
        return inst

    flow = engine.start(
        db,
        biz_type="oa",
        biz_id=inst.id,
        definition_id=definition.id,
        title=f"{inst.display_no} {form.name}",
        initiator=user,
        form_snapshot={
            "displayNo": inst.display_no,
            "formKey": form.key,
            "formName": form.name,
            "category": form.category,
            "data": data or {},
        },
        variables=_flow_variables(fields, data, form, user),
    )
    inst.flow_instance_id = flow.id
    if flow.status == "running":
        inst.status = "running"
        inst.finished_at = None
    else:
        # engine.start 内若节点全部自动跳过/直通，会在返回前同步 _finish() 并触发事件回写；
        # 绝不能把单据状态再覆盖回 running（FB202612300009：实例已 approved、OA 单据永久「审批中」且无待办）。
        # submit_draft 原状态为 draft 时事件回写（只认 running）不生效，这里同样按实例终态对齐兜底。
        inst.status = flow.status if flow.status in ("approved", "rejected", "withdrawn") else inst.status
        inst.finished_at = inst.finished_at or flow.finished_at or datetime.now()
    inst.update_time = datetime.now()
    db.flush()
    return inst


def apply(db: Session, form_id: int, user: User, data: dict) -> OaInstance:
    """发起 OA 申请：校验 → 发 OA 号 → 存单据 → 有绑定流程走引擎，未绑定直通（提交即通过）。"""
    form = db.get(OaForm, form_id)
    if not form or form.deleted or form.status != "published":
        raise BizException(R.OA_FORM_NOT_PUBLISHED)
    # E1：可见范围外的人不允许发起（目录已裁剪，这里防直调接口）
    if not _scope_allows(db, _scope_of(form), user):
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    fields = fields_of(form)
    data = dict(data or {})
    serial_no_svc.apply_serial_numbers(db, fields, data, form, user)
    _normalize_money_values(fields, data)
    # E1：公式字段由服务端重算（前端算的值不作数）
    _compute_formulas(fields, data)
    _apply_auto_days(fields, data)
    _strip_apply_hidden(fields, data)
    validate_data(fields, data)

    inst = OaInstance(
        display_no=next_no(db, "oa"),
        form_id=form.id,
        form_key=form.key,
        form_name=form.name,
        form_version=form.form_version,
        category=form.category,
        schema_json=form.schema_json,
        applicant_id=user.id,
        applicant_name=user.name or user.username,
        form_data=json.dumps(data or {}, ensure_ascii=False),
        status="running",
        create_by=user.id,
    )
    db.add(inst)
    db.flush()  # 先落库拿到 id，作为审批 biz_id
    attachment_svc.bind_attachments(db, fields, data, user, inst)
    record_set_svc.sync_personal_records(db, fields, data, user)
    inst.form_data = json.dumps(data, ensure_ascii=False)
    return _dispatch_flow(db, inst, form, fields, data, user)


def save_draft(db: Session, form_id: int, user: User, data: dict, draft_id: int | None = None) -> OaInstance:
    """保存服务端草稿（FB202612150008 #8③）：不校验必填、不发起流程、不绑附件。

    - 草稿与正式单据同一张表（`status='draft'`），「我的申请」可见、可续填、可提交、可删除；
    - 换设备 / 清缓存不丢（此前草稿只写 localStorage）；
    - 传 `draft_id` = 更新自己的草稿；不传 = 新建（发 OA 号，仅允许已发布模板）；
    - **版本钉死（老数据老办法）**：更新已有草稿时仍绑在原 `form_id` 与 `inst.schema_json` 快照上，
      即使模板已发布新版（旧版自动 `disabled`）也不影响继续保存与提交；
    - 序号 / 金额归一 / 公式重算照常做（保持数据接近可提交态），**必填校验留到提交时**。
    """
    inst: OaInstance | None = None
    if draft_id:
        inst = db.get(OaInstance, draft_id)
        if not inst or inst.deleted:
            raise BizException(R.GENERIC_NOT_FOUND)
        if inst.applicant_id != user.id:
            raise BizException(R.AUTH_FORBIDDEN, http_status=403)
        if inst.status != "draft":
            raise BizException(R.OA_INVALID_STATE, "只有草稿可以更新")
        form = db.get(OaForm, inst.form_id)
        if not form or form.deleted or form.status not in ("published", "disabled"):
            raise BizException(R.OA_FORM_NOT_PUBLISHED)
        fields = snapshot_fields(inst.schema_json, form)
    else:
        form = db.get(OaForm, form_id)
        if not form or form.deleted or form.status != "published":
            raise BizException(R.OA_FORM_NOT_PUBLISHED)
        fields = fields_of(form)
    if not _scope_allows(db, _scope_of(form), user):
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    data = dict(data or {})
    serial_no_svc.apply_serial_numbers(db, fields, data, form, user)
    _normalize_money_values(fields, data)
    _compute_formulas(fields, data)
    _apply_auto_days(fields, data)

    if inst is None:
        inst = OaInstance(
            display_no=next_no(db, "oa"),
            form_id=form.id,
            form_key=form.key,
            form_name=form.name,
            form_version=form.form_version,
            category=form.category,
            applicant_id=user.id,
            applicant_name=user.name or user.username,
            status="draft",
            schema_json=form.schema_json,
            create_by=user.id,
        )
        db.add(inst)
    # 已有草稿保留原 form_id / form_version / schema_json 快照，不随模板改版漂移到新版
    inst.form_data = json.dumps(data or {}, ensure_ascii=False)
    inst.update_time = datetime.now()
    db.flush()
    return inst


def submit_draft(db: Session, inst_id: int, user: User) -> OaInstance:
    """提交服务端草稿：完整校验（与 apply 同口径，但用草稿自带 schema 快照）→ 绑附件 → 走流程/直通。

    旧版本被新版顶替（status=disabled）后，已保存的草稿仍可按原版本表单与原绑定流程提交（老数据老办法）；
    只有模板被软删（或本身不再是 published/disabled）时才拒绝。
    """
    inst = db.get(OaInstance, inst_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if inst.applicant_id != user.id:
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    if inst.status != "draft":
        raise BizException(R.OA_INVALID_STATE, "只有草稿可以提交")
    form = db.get(OaForm, inst.form_id)
    if not form or form.deleted or form.status not in ("published", "disabled"):
        raise BizException(R.OA_FORM_NOT_PUBLISHED)
    if not _scope_allows(db, _scope_of(form), user):
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    fields = snapshot_fields(inst.schema_json, form)
    data = parse_json(inst.form_data, {}) or {}
    serial_no_svc.apply_serial_numbers(db, fields, data, form, user)
    _normalize_money_values(fields, data)
    _compute_formulas(fields, data)
    _apply_auto_days(fields, data)
    _strip_apply_hidden(fields, data)
    validate_data(fields, data)

    if not inst.schema_json:
        inst.schema_json = form.schema_json
    inst.form_data = json.dumps(data, ensure_ascii=False)
    attachment_svc.bind_attachments(db, fields, data, user, inst)
    record_set_svc.sync_personal_records(db, fields, data, user)
    return _dispatch_flow(db, inst, form, fields, data, user)


def delete_draft(db: Session, inst_id: int, user: User) -> None:
    """删除自己的草稿（回收站体系：逻辑删除，保留期可恢复）。"""
    inst = db.get(OaInstance, inst_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if inst.applicant_id != user.id:
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    if inst.status != "draft":
        raise BizException(R.OA_INVALID_STATE, "只有草稿可以删除")
    recycle.soft_delete(db, OaInstance, inst, user=user, module="oa", resource="OaInstance")


# ---------------- 流程事件回写（同事务，biz_type='oa'） ----------------


def _writeback(db: Session, biz_id: int, instance_id: int, status: str) -> None:
    inst = db.get(OaInstance, biz_id)
    if not inst or inst.deleted or inst.status != "running":
        return
    inst.status = status
    inst.flow_instance_id = instance_id
    if status in ("approved", "rejected", "withdrawn"):
        inst.finished_at = datetime.now()
    inst.update_time = datetime.now()


def _on_completed(event: ApprovalCompleted) -> None:
    if event.biz_type == "oa":
        _writeback(event.db, event.biz_id, event.instance_id, "approved")


def _on_rejected(event: ApprovalRejected) -> None:
    if event.biz_type == "oa":
        _writeback(event.db, event.biz_id, event.instance_id, "rejected")


def _on_withdrawn(event: ApprovalWithdrawn) -> None:
    if event.biz_type == "oa":
        _writeback(event.db, event.biz_id, event.instance_id, "withdrawn")


def register_flow_handlers() -> None:
    """F5：审批处理器注册入口，由 ``app.modules.approval.wiring.install()`` 显式装配。

    不再在模块 import 时自动订阅 —— 漏一个 import 就会让单据永久卡在 approving。
    """
    subscribe(ApprovalCompleted, _on_completed)
    subscribe(ApprovalRejected, _on_rejected)
    subscribe(ApprovalWithdrawn, _on_withdrawn)



# ---------------- 用户侧查询 ----------------


def _scope_of(form: OaForm) -> dict:
    """模板可见范围：{depts:[],roles:[],users:[]}；空字典 = 全员可见。"""
    return parse_json(form.scope_json, {}) or {}


def _scope_json(scope: dict | None) -> str | None:
    """可见范围入库前归一：只保留 depts/roles/users 三个列表；全空 → None（= 全员可见）。"""
    if not isinstance(scope, dict):
        return None
    out: dict[str, list[str]] = {}
    for key in ("depts", "roles", "users"):
        vals = scope.get(key) or []
        if isinstance(vals, str):
            vals = [vals]
        out[key] = [str(v) for v in vals if v not in (None, "")]
    if not any(out.values()):
        return None
    return json.dumps(out, ensure_ascii=False)


def _dept_ids_of_user(db: Session, user: User) -> set[int]:
    """用户所属部门（含任职表全部任职 + user.dept_id 旧字段兼容）。"""
    ids: set[int] = set()
    for did in db.scalars(
        select(UserDept.dept_id).where(UserDept.user_id == user.id, UserDept.deleted == 0)
    ).all():
        if did:
            ids.add(int(did))
    if user.dept_id:
        ids.add(int(user.dept_id))
    return ids


def _dept_with_descendants(db: Session, dept_ids: set[int]) -> set[int]:
    """部门集合 → 自身 + 全部下级部门 id。"""
    if not dept_ids:
        return set()
    rows = db.execute(select(Dept.id, Dept.parent_id).where(Dept.deleted == 0)).all()
    children: dict[int, list[int]] = {}
    for did, pid in rows:
        children.setdefault(int(pid or 0), []).append(int(did))
    out: set[int] = set()
    stack = list(dept_ids)
    while stack:
        cur = stack.pop()
        if cur in out:
            continue
        out.add(cur)
        stack.extend(children.get(cur, []))
    return out


def _scope_allows(db: Session, scope: dict, user: User) -> bool:
    """模板可见范围判定：部门 / 角色 / 账号任一维度命中即放行；全空 = 全员可见。"""
    if not scope:
        return True
    # 超管旁路：可见范围只约束普通用户，管理员始终可见（与权限体系口径一致）
    if "super" in set(user.role_codes or []):
        return True
    depts = [str(x) for x in (scope.get("depts") or [])]
    roles = [str(x) for x in (scope.get("roles") or [])]
    users = [str(x) for x in (scope.get("users") or [])]
    if not depts and not roles and not users:
        return True
    if users and (user.username in users or str(user.id) in users):
        return True
    if roles and set(roles) & set(user.role_codes or []):
        return True
    if depts:
        rows = db.execute(select(Dept.id, Dept.name).where(Dept.deleted == 0)).all()
        id_by_name = {str(name): int(did) for did, name in rows}
        target_ids: set[int] = set()
        for d in depts:
            if d.isdigit():
                target_ids.add(int(d))
            elif d in id_by_name:
                target_ids.add(id_by_name[d])
        if target_ids & _dept_with_descendants(db, _dept_ids_of_user(db, user)):
            return True
    return False


def catalog(db: Session, user: User | None = None) -> list[dict]:
    """模板目录：published 表单按 category 分组（category 展示名由前端字典渲染）。

    E1：按模板可见范围（scope_json）裁剪 —— 部门 / 角色 / 账号任一命中即对当前用户可见。
    0.59.5（FB202612150018 #18①）：附 `flowDefinitionCode` —— 申请页据此做审批链预览
    （`POST /approval/preview` 只认 code；未绑定流程的表单为空串）。
    """
    rows = db.scalars(
        select(OaForm)
        .where(OaForm.status == "published", OaForm.deleted == 0)
        .order_by(OaForm.sort, OaForm.id)
    ).all()
    def_ids = {f.flow_definition_id for f in rows if f.flow_definition_id}
    code_by_id: dict[int, str] = {}
    if def_ids:
        code_by_id = {
            d.id: d.code
            for d in db.scalars(
                select(ApprovalDefinition).where(
                    ApprovalDefinition.id.in_(def_ids), ApprovalDefinition.deleted == 0
                )
            ).all()
        }
    groups: dict[str, list[dict]] = {}
    for f in rows:
        scope = _scope_of(f)
        if user is not None and not _scope_allows(db, scope, user):
            continue
        payload = _form_payload(f)
        payload["scope"] = scope
        payload["flowDefinitionCode"] = code_by_id.get(f.flow_definition_id or 0, "")
        groups.setdefault(f.category or "", []).append(payload)
    return [{"category": k, "forms": v} for k, v in groups.items()]


def _fmt(v: datetime | None) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if v else ""


def instance_item(db: Session, inst: OaInstance) -> dict:
    """单条出参（列表页请用 `instance_items` 批量版，避免 N+1）。"""
    return instance_items(db, [inst])[0]


def instance_items(db: Session, insts: list[OaInstance]) -> list[dict]:
    """OA 单据列表出参 —— **批量预取**待办人 / 待办任务。

    P2：旧实现 `instance_item` 每行 2 条 SQL（`pending_names` + 待办任务 SELECT），
    列表页 20 行 = 40 条；`admin_instances` 走全量时更糟。这里改成一条 `IN` 查询
    预取全部 `flow_instance_id` 的待办任务，再在内存里按实例分组。
    """
    running_ids = [i.flow_instance_id for i in insts if i.status == "running" and i.flow_instance_id]
    tasks_by_instance: dict[int, list[ApprovalTask]] = {}
    if running_ids:
        rows = db.scalars(
            select(ApprovalTask).where(
                ApprovalTask.instance_id.in_(running_ids),
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            )
        ).all()
        for t in rows:
            tasks_by_instance.setdefault(int(t.instance_id), []).append(t)

    out: list[dict] = []
    for inst in insts:
        pending = ""
        pending_tasks: list[dict] = []
        if inst.status == "running" and inst.flow_instance_id:
            task_rows = tasks_by_instance.get(int(inst.flow_instance_id), [])
            pending = "/".join(dict.fromkeys(t.assignee_name for t in task_rows if t.assignee_name))
            pending_tasks = [
                {
                    "id": t.id,
                    "seq": t.seq,
                    "nodeName": t.node_name,
                    "assigneeId": t.assignee_id,
                    "assigneeName": t.assignee_name,
                }
                for t in task_rows
            ]
        out.append(
            {
                "id": inst.id,
                "displayNo": inst.display_no,
                "formId": inst.form_id,
                "formKey": inst.form_key,
                "formName": inst.form_name,
                "formVersion": inst.form_version,
                "category": inst.category,
                "applicantId": inst.applicant_id,
                "applicantName": inst.applicant_name,
                "status": inst.status,
                "pendingNames": pending,
                "pendingTasks": pending_tasks,
                "flowInstanceId": inst.flow_instance_id or 0,
                "score": _score_of_form_data(inst.form_data),
                "createTime": _fmt(inst.create_time),
                "finishedAt": _fmt(inst.finished_at),
            }
        )
    return out


# 实例列表排序白名单（'col:asc|desc'，非法回退 id desc）
_OA_SORT_COLS = {
    "id": OaInstance.id,
    "display_no": OaInstance.display_no,
    "form_name": OaInstance.form_name,
    "category": OaInstance.category,
    "applicant_name": OaInstance.applicant_name,
    "status": OaInstance.status,
    "create_time": OaInstance.create_time,
    "finished_at": OaInstance.finished_at,
}


def _oa_sort_order(raw: str):
    col, desc = OaInstance.id, True
    if ":" in (raw or ""):
        key, _, d = raw.partition(":")
        if key in _OA_SORT_COLS:
            col, desc = _OA_SORT_COLS[key], d != "asc"
    return col.desc() if desc else col.asc()


class _QueryShim:
    """把显式参数（status / q / sort / keyword）伪装成 `QueryParams`，喂给 `apply_list_filters`。

    服务层函数历史上收的是显式关键字参数而不是 `request.query_params`；这里做一层垫片，
    让老调用点（导出端点、测试）不改签名也能走统一检索协议。
    """

    def __init__(self, **kw):
        self._d = {k: v for k, v in kw.items() if v not in (None, "")}

    def get(self, key, default=None):
        return self._d.get(key, default)


def my_instances(
    db: Session,
    user: User,
    params: PageParams,
    status: str = "",
    sort: str = "",
    q: str = "",
    query_params=None,
) -> dict:
    """我的申请列表。

    P2：改用 `apply_list_filters`（统一检索协议：`q` / `status` / `filters[]` / `range[]` /
    `sort`），不再手写过滤。`query_params` 传 `request.query_params` 时支持完整协议；
    缺省用显式参数兜底（导出端点 / 老调用点）。
    """
    from app.common.filters import apply_list_filters

    qp = query_params if query_params is not None else _QueryShim(q=q, status=status, sort=sort)
    stmt, total = apply_list_filters(
        select(OaInstance),
        OaInstance,
        qp,
        db,
        params,
        search_cols=["display_no", "form_name", "applicant_name"],
        filter_cols={"status", "category", "applicant_id", "form_key"},
        range_cols={"create_time", "finished_at"},
        sort_cols=set(_OA_SORT_COLS),
        default_sort=("id", "desc"),
        extra_where=[OaInstance.applicant_id == user.id],
    )
    rows = db.scalars(stmt).all()
    return page_result(instance_items(db, rows), total, params.page, params.size)


def instance_status_counts(db: Session, user: User | None = None) -> dict:
    """OA 单据状态页签计数：user 为空=管理端全量，否则=本人申请。"""
    stmt = select(OaInstance.status, func.count()).where(OaInstance.deleted == 0).group_by(OaInstance.status)
    if user is not None:
        stmt = stmt.where(OaInstance.applicant_id == user.id)
    rows = db.execute(stmt).all()
    data = {s: 0 for s in ("draft", "running", "approved", "rejected", "withdrawn", "terminated")}
    data.update({s: n for s, n in rows if s in data})
    data["all"] = sum(data.values())
    return data


def _can_view(db: Session, inst: OaInstance, user: User) -> bool:
    if inst.applicant_id == user.id:
        return True
    if "oa:admin:handle" in user.perm_codes or "super" in user.role_codes:
        return True
    if not inst.flow_instance_id:
        return False
    fid = inst.flow_instance_id
    if db.scalar(
        select(ApprovalTask.id).where(
            ApprovalTask.instance_id == fid, ApprovalTask.assignee_id == user.id, ApprovalTask.deleted == 0
        )
    ):
        return True
    if db.scalar(
        select(ApprovalCc.id).where(
            ApprovalCc.instance_id == fid, ApprovalCc.user_id == user.id, ApprovalCc.deleted == 0
        )
    ):
        return True
    return bool(
        db.scalar(
            select(ApprovalRecord.id).where(
                ApprovalRecord.instance_id == fid, ApprovalRecord.operator_id == user.id, ApprovalRecord.deleted == 0
            )
        )
    )


def _field_permission_mask(db: Session, inst: OaInstance, user: User) -> dict[str, str]:
    return field_permission_mask_for_instance(db, inst, user)


def field_permission_mask_for_instance(
    db: Session, inst: OaInstance, user: User | None, flow: ApprovalInstance | None = None
) -> dict[str, str]:
    """统一的 OA 节点字段权限掩码（OA 详情与通用审批快照共用）。

    - 当前用户有待办：取其待办节点 field_permissions（hidden/viewonly/editable）；
    - 非当前待办人（发起人/抄送人/历史审批人等）：收敛流程内所有节点声明过的 hidden，
      不因非 pending 待办返回空掩码而泄露被标记隐藏的字段。
    """
    flow_id = flow.id if flow else inst.flow_instance_id
    if not flow_id:
        return {}
    fobj = flow or db.get(ApprovalInstance, flow_id)
    if not fobj or not fobj.definition_id:
        return {}

    def _perms_of_node(node) -> dict[str, str]:
        if not node or not node.field_permissions:
            return {}
        raw = parse_json(node.field_permissions, {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if v in ("editable", "viewonly", "hidden")}

    if user is not None:
        my_tasks = db.scalars(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == flow_id,
                ApprovalTask.assignee_id == user.id,
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            )
        ).all()
        if my_tasks:
            merged: dict[str, str] = {}
            priority = {"hidden": 3, "viewonly": 2, "editable": 1}
            for task in my_tasks:
                node = db.scalar(
                    select(ApprovalNode).where(
                        ApprovalNode.definition_id == fobj.definition_id,
                        ApprovalNode.seq == task.seq,
                        ApprovalNode.deleted == 0,
                    )
                )
                for k, v in _perms_of_node(node).items():
                    if k not in merged or priority[v] > priority.get(merged[k], 0):
                        merged[k] = v
            return merged

    if user is not None and inst.applicant_id == user.id:
        # 申请人查看自己填报的数据不受节点 hidden 限制
        return {}

    nodes = db.scalars(
        select(ApprovalNode).where(
            ApprovalNode.definition_id == fobj.definition_id,
            ApprovalNode.deleted == 0,
        )
    ).all()
    hidden_mask: dict[str, str] = {}
    if fobj.status == "running":
        # 流程进行中：非待办人按当前进行中节点的 hidden 收敛
        cur_tasks = db.scalars(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == flow_id,
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            ).limit(1)
        ).all()
        seqs = {t.seq for t in cur_tasks}
        for node in nodes:
            if node.seq in seqs:
                for k, v in _perms_of_node(node).items():
                    if v == "hidden":
                        hidden_mask[k] = "hidden"
        return hidden_mask
    for node in nodes:
        for k, v in _perms_of_node(node).items():
            if v == "hidden":
                hidden_mask[k] = "hidden"
    return hidden_mask


def apply_field_mask(
    fields: list[dict], form_data: dict | None, mask: dict[str, str]
) -> tuple[list[dict], dict]:
    """把掩码同时应用到字段 schema 与数据（含明细表 `tableKey.colKey` 子列）。"""
    data = dict(form_data or {})
    if not mask:
        return list(fields), data

    hidden_top = {k for k, v in mask.items() if "." not in k and v == "hidden"}
    masked_fields: list[dict] = []
    for f in fields:
        fkey = f.get("key") or ""
        if fkey in hidden_top:
            continue
        fcopy = dict(f)
        sub_hidden = {k.split(".", 1)[1] for k, v in mask.items() if k.startswith(f"{fkey}.") and v == "hidden"}
        sub_perms = {k.split(".", 1)[1]: v for k, v in mask.items() if k.startswith(f"{fkey}.")}
        if fcopy.get("columns") and (sub_hidden or sub_perms):
            new_cols = []
            for c in fcopy["columns"]:
                ck = c.get("key") or ""
                if ck in sub_hidden:
                    continue
                cc = dict(c)
                if sub_perms.get(ck) in ("viewonly", "hidden"):
                    cc["readOnly"] = True
                new_cols.append(cc)
            fcopy["columns"] = new_cols
        if sub_hidden and isinstance(data.get(fkey), list):
            data[fkey] = [
                {rk: rv for rk, rv in row.items() if rk not in sub_hidden}
                if isinstance(row, dict) else row
                for row in data[fkey]
            ]
        if fkey in mask and mask[fkey] != "editable":
            fcopy["readOnly"] = True
        masked_fields.append(fcopy)

    for k in hidden_top:
        data.pop(k, None)
    return masked_fields, data


def _current_node(db: Session, inst: OaInstance, user: User) -> ApprovalNode | None:
    if not inst.flow_instance_id:
        return None
    task = db.scalar(
        select(ApprovalTask)
        .where(
            ApprovalTask.instance_id == inst.flow_instance_id,
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
        .limit(1)
    )
    if not task:
        return None
    flow = db.get(ApprovalInstance, inst.flow_instance_id)
    if not flow:
        return None
    return db.scalar(
        select(ApprovalNode).where(
            ApprovalNode.definition_id == flow.definition_id,
            ApprovalNode.seq == task.seq,
            ApprovalNode.deleted == 0,
        )
    )


def mask_oa_snapshot_for_viewer(
    db: Session, flow_instance_id: int, snapshot: dict, variables: dict | None, viewer: User | None
) -> tuple[dict, dict | None]:
    """通用审批快照的 OA 数据掩码出口：与 OA 详情同一份掩码逻辑。"""
    inst = db.scalar(
        select(OaInstance).where(
            OaInstance.flow_instance_id == flow_instance_id,
            OaInstance.deleted == 0,
        )
    )
    if not inst or not isinstance(snapshot, dict):
        return snapshot, variables
    mask = field_permission_mask_for_instance(db, inst, viewer)
    if not mask:
        return snapshot, variables
    fields = schema_of(inst).get("fields") or []
    _, masked_data = apply_field_mask(fields, snapshot.get("data") or {}, mask)
    snap_copy = dict(snapshot)
    snap_copy["data"] = masked_data
    vars_copy = dict(variables) if isinstance(variables, dict) else variables
    if isinstance(vars_copy, dict):
        hidden_keys = {k for k, v in mask.items() if "." not in k and v == "hidden"}
        vars_copy = {k: v for k, v in vars_copy.items() if k not in hidden_keys}
    return snap_copy, vars_copy


def instance_detail(db: Session, inst: OaInstance, user: User) -> dict:
    if not _can_view(db, inst, user):
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    data = instance_item(db, inst)
    fields = normalized_fields(inst)
    form_data = parse_json(inst.form_data, {})
    # E1：按节点字段权限掩码 —— hidden 字段既不出现在 schema，也不出现在数据里
    mask = field_permission_mask_for_instance(db, inst, user)
    fields, form_data = apply_field_mask(fields, form_data, mask)
    data["schema"] = {
        "fields": fields,
        "sections": normalized_sections(inst),
        "print": schema_of(inst).get("print") or {},
    }
    data["formData"] = form_data
    data["fieldPermissions"] = mask
    node = _current_node(db, inst, user)
    data["fieldNodeRequired"] = parse_json(node.field_node_required, {}) if node else {}
    data["fieldMustModify"] = parse_json(node.field_must_modify, {}) if node else {}
    data["timeline"] = (
        approval_svc.instance_timeline(db, inst.flow_instance_id)["records"] if inst.flow_instance_id else []
    )
    return data


# ---------------- 统计 ----------------


def stats(db: Session, with_backlog: bool = False) -> dict:
    """申请量（按模板/状态）、平均审批时长（小时）、在办量、近 6 个月趋势。

    **P2 性能**：旧实现 `db.scalars(select(OaInstance)...)` 把**整张 `oa_instance`**
    （含 `form_data` TEXT，几十 KB 一行）全量载入进程，再在 Python 里遍历**两遍**
    聚合。10 万单据 = 几 GB 内存 + 两次全量扫描。

    现在全部下推到 SQL（`COUNT` / `SUM` / `GROUP BY`），与 `aicenter/service.py` 同一写法：
    只取聚合结果，不碰 `form_data`。
    """
    alive = OaInstance.deleted == 0

    total = db.scalar(select(func.count()).select_from(OaInstance).where(alive)) or 0

    by_status = {
        s: int(n)
        for s, n in db.execute(
            select(OaInstance.status, func.count()).where(alive).group_by(OaInstance.status)
        ).all()
    }

    by_form = [
        {"formKey": k or "", "formName": name or "", "count": int(n)}
        for k, name, n in db.execute(
            select(OaInstance.form_key, OaInstance.form_name, func.count())
            .where(alive)
            .group_by(OaInstance.form_key, OaInstance.form_name)
            .order_by(func.count().desc())
        ).all()
    ]

    # 平均审批时长（小时）：只在「已完结且有起止时间」的行上算
    avg_hours = db.scalar(
        select(
            func.avg(
                func.timestampdiff(
                    text("SECOND"), OaInstance.create_time, OaInstance.finished_at
                )
            )
        ).where(
            alive,
            OaInstance.status.in_(("approved", "rejected")),
            OaInstance.finished_at.is_not(None),
            OaInstance.create_time.is_not(None),
        )
    )

    today = date.today().replace(day=1)
    months: list[str] = []
    y, m = today.year, today.month
    for _ in range(6):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    counts = {k: 0 for k in months}
    for key, n in db.execute(
        select(func.date_format(OaInstance.create_time, "%Y-%m"), func.count())
        .where(alive, OaInstance.create_time.is_not(None))
        .group_by(func.date_format(OaInstance.create_time, "%Y-%m"))
    ).all():
        if key in counts:
            counts[key] = int(n)
    trend = [{"month": k, "count": counts[k]} for k in reversed(months)]

    result = {
        "total": int(total),
        "inFlight": by_status.get("running", 0),
        "byStatus": by_status,
        "byForm": by_form,
        "avgDurationHours": round(float(avg_hours) / 3600, 1) if avg_hours else 0,
        "trend": trend,
    }
    if with_backlog:
        # 各模板当前积压待办数（管理员视角）：只取 running 的单据，不再全量扫
        pend = db.execute(
            select(ApprovalTask.instance_id, func.count())
            .where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)
            .group_by(ApprovalTask.instance_id)
        ).all()
        todo_by_flow = {int(iid): int(c) for iid, c in pend}
        backlog: dict[str, dict] = {}
        for key, name, fid in db.execute(
            select(OaInstance.form_key, OaInstance.form_name, OaInstance.flow_instance_id).where(
                alive, OaInstance.status == "running"
            )
        ).all():
            slot = backlog.setdefault(
                key or "", {"formKey": key or "", "formName": name or "", "instances": 0, "pendingTasks": 0}
            )
            slot["instances"] += 1
            slot["pendingTasks"] += todo_by_flow.get(int(fid or 0), 0)
        result["backlog"] = sorted(backlog.values(), key=lambda x: -x["instances"])
    return result


# ---------------- 资源控件：全站数据检索（OA 填写人只读） ----------------

# (资源类型, 展示名, 可带出字段 [(key, 标签)])
RESOURCE_DEFS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "customer",
        "客户",
        [
            ("customerNo", "客户编号"),
            ("name", "客户名称"),
            ("customerType", "客户类型"),
            ("grade", "客户等级"),
            ("taxNo", "纳税识别号"),
            ("contactPerson", "联系人"),
            ("contactPhone", "联系电话"),
            ("address", "地址"),
        ],
    ),
    (
        "contract",
        "合同",
        [
            ("contractNo", "合同编号"),
            ("name", "合同名称"),
            ("customerName", "客户名称"),
            ("amount", "合同金额"),
            ("contractType", "合同类型"),
            ("status", "状态"),
        ],
    ),
    (
        "task",
        "检测任务",
        [
            ("taskNo", "任务编号"),
            ("taskName", "任务名称"),
            ("customerName", "客户名称"),
            ("contractNo", "合同编号"),
            ("status", "状态"),
        ],
    ),
    (
        "report",
        "报告",
        [("reportNo", "报告编号"), ("fileName", "文件名"), ("status", "状态")],
    ),
    ("dept", "部门", [("name", "部门名称"), ("code", "部门编码")]),
    (
        "user",
        "用户",
        [("name", "姓名"), ("username", "登录名"), ("deptName", "部门"), ("mobile", "手机"), ("email", "邮箱")],
    ),
    (
        "oa_instance",
        "OA 申请单",
        [
            ("displayNo", "申请编号"),
            ("formName", "表单"),
            ("applicantName", "申请人"),
            ("status", "状态"),
            ("createTime", "申请时间"),
        ],
    ),
]


def resource_meta() -> list[dict]:
    """资源类型 + 可带出字段清单（供设计器配置 mappings）。"""
    return [
        {"type": t, "label": label, "fields": [{"key": k, "label": lab} for k, lab in fields]}
        for t, label, fields in RESOURCE_DEFS
    ]


def _paged(db: Session, stmt, page: int, size: int):
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    return rows, total


def _search_customer(db: Session, q: str, page: int, size: int) -> dict:
    stmt = select(Customer).where(Customer.deleted == 0)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Customer.name.like(like) | Customer.customer_no.like(like) | Customer.tax_no.like(like))
    rows, total = _paged(db, stmt.order_by(Customer.id.desc()), page, size)
    items = [
        {
            "id": c.id,
            "label": c.name,
            "sub": c.customer_no,
            "fields": {
                "customerNo": c.customer_no,
                "name": c.name,
                "customerType": c.customer_type,
                "grade": c.grade,
                "taxNo": c.tax_no,
                "contactPerson": c.contact_person or "",
                "contactPhone": c.contact_phone or "",
                "address": c.address,
            },
        }
        for c in rows
    ]
    return page_result(items, total, page, size)


def _search_contract(db: Session, q: str, page: int, size: int) -> dict:
    # 只列已通过的合同（可用状态）
    stmt = select(Contract).where(Contract.deleted == 0, Contract.status == "approved")
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            Contract.name.like(like) | Contract.contract_no.like(like) | Contract.customer_name.like(like)
        )
    rows, total = _paged(db, stmt.order_by(Contract.id.desc()), page, size)
    items = [
        {
            "id": c.id,
            "label": c.name,
            "sub": c.contract_no or "",
            "fields": {
                "contractNo": c.contract_no or "",
                "name": c.name,
                "customerName": c.customer_name,
                "amount": float(c.amount) if c.amount is not None else None,
                "contractType": c.contract_type,
                "status": c.status,
            },
        }
        for c in rows
    ]
    return page_result(items, total, page, size)


def _search_task(db: Session, q: str, page: int, size: int) -> dict:
    stmt = select(Task).where(Task.deleted == 0)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Task.task_name.like(like) | Task.task_no.like(like) | Task.customer_name.like(like))
    rows, total = _paged(db, stmt.order_by(Task.id.desc()), page, size)
    items = [
        {
            "id": t.id,
            "label": t.task_name,
            "sub": t.task_no or "",
            "fields": {
                "taskNo": t.task_no or "",
                "taskName": t.task_name,
                "customerName": t.customer_name,
                "contractNo": t.contract_no,
                "status": t.status,
            },
        }
        for t in rows
    ]
    return page_result(items, total, page, size)


def _search_report(db: Session, q: str, page: int, size: int) -> dict:
    stmt = select(Report).where(Report.deleted == 0)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Report.report_no.like(like) | Report.file_name.like(like))
    rows, total = _paged(db, stmt.order_by(Report.id.desc()), page, size)
    items = [
        {
            "id": r.id,
            "label": r.report_no,
            "sub": r.file_name,
            "fields": {"reportNo": r.report_no, "fileName": r.file_name, "status": r.status},
        }
        for r in rows
    ]
    return page_result(items, total, page, size)


def _search_dept(db: Session, q: str, page: int, size: int) -> dict:
    stmt = select(Dept).where(Dept.deleted == 0, Dept.status == "enabled")
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Dept.name.like(like) | Dept.code.like(like))
    rows, total = _paged(db, stmt.order_by(Dept.sort, Dept.id), page, size)
    items = [
        {"id": d.id, "label": d.name, "sub": d.code, "fields": {"name": d.name, "code": d.code}} for d in rows
    ]
    return page_result(items, total, page, size)


def _search_user(db: Session, q: str, page: int, size: int) -> dict:
    stmt = select(User).where(User.deleted == 0, User.status == "enabled")
    if q:
        like = f"%{q}%"
        stmt = stmt.where(User.name.like(like) | User.username.like(like))
    rows, total = _paged(db, stmt.order_by(User.id), page, size)
    items = [
        {
            "id": u.id,
            "label": u.name or u.username,
            "sub": u.dept_name,
            "fields": {
                "name": u.name,
                "username": u.username,
                "deptName": u.dept_name,
                "mobile": u.mobile,
                "email": u.email,
            },
        }
        for u in rows
    ]
    return page_result(items, total, page, size)


def _search_oa_instance(
    db: Session, user: User, q: str, page: int, size: int, form_keys: list[str] | None = None
) -> dict:
    """只列本人可见的申请单：申请人 / 有待办 / 有已办 / 被抄送。"""
    visible_flow_ids = select(ApprovalTask.instance_id).where(
        ApprovalTask.assignee_id == user.id, ApprovalTask.deleted == 0
    ).union(
        select(ApprovalCc.instance_id).where(ApprovalCc.user_id == user.id, ApprovalCc.deleted == 0),
        select(ApprovalRecord.instance_id).where(ApprovalRecord.operator_id == user.id, ApprovalRecord.deleted == 0),
    )
    stmt = select(OaInstance).where(
        OaInstance.deleted == 0,
        (OaInstance.applicant_id == user.id) | (OaInstance.flow_instance_id.in_(visible_flow_ids)),
    )
    if form_keys:
        stmt = stmt.where(OaInstance.form_key.in_(form_keys))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(OaInstance.display_no.like(like) | OaInstance.form_name.like(like))
    rows, total = _paged(db, stmt.order_by(OaInstance.id.desc()), page, size)
    items = [
        {
            "id": i.id,
            "label": i.display_no,
            "sub": i.form_name,
            "fields": {
                "displayNo": i.display_no,
                "formName": i.form_name,
                "applicantName": i.applicant_name,
                "status": i.status,
                "createTime": _fmt(i.create_time),
            },
        }
        for i in rows
    ]
    return page_result(items, total, page, size)


def search_resource(
    db: Session, rtype: str, user: User, q: str, page: int, size: int, form_keys: list[str] | None = None
) -> dict:
    """资源控件通用检索；返回 `{items: [{id, label, sub, fields}], total, page, size}`。

    **P2**：各 `_search_*` 此前只回 `{items, total}`，而 router 确实接收了 `page` / `size`
    —— 这是全站分页契约里唯一形状不一致的一处，前端拿不到 `page`/`size` 就没法回显分页条。
    """
    q = q.strip()
    if rtype == "customer":
        return _search_customer(db, q, page, size)
    if rtype == "contract":
        return _search_contract(db, q, page, size)
    if rtype == "task":
        return _search_task(db, q, page, size)
    if rtype == "report":
        return _search_report(db, q, page, size)
    if rtype == "dept":
        return _search_dept(db, q, page, size)
    if rtype == "user":
        return _search_user(db, q, page, size)
    if rtype == "oa_instance":
        return _search_oa_instance(db, user, q, page, size, form_keys)
    raise BizException(R.GENERIC_PARAM, f"未知资源类型：{rtype}")


# ---------------- 管理端：表单 CRUD / 发布 ----------------


def _flow_version_info(db: Session, def_ids: set[int]) -> dict[int, tuple[int, int, str]]:
    """definition_id → (绑定版本, 同 code 最新启用版本, 流程名)。"""
    if not def_ids:
        return {}
    bound = db.scalars(select(ApprovalDefinition).where(ApprovalDefinition.id.in_(def_ids))).all()
    latest_by_code: dict[str, int] = {}
    for d in db.scalars(
        select(ApprovalDefinition).where(ApprovalDefinition.enabled == 1, ApprovalDefinition.deleted == 0)
    ).all():
        latest_by_code[d.code] = max(latest_by_code.get(d.code, 0), d.flow_version)
    return {
        d.id: (d.flow_version, latest_by_code.get(d.code, d.flow_version), d.name) for d in bound
    }


def list_forms(db: Session) -> list[dict]:
    rows = db.scalars(
        select(OaForm).where(OaForm.deleted == 0).order_by(OaForm.key, OaForm.form_version.desc())
    ).all()
    ver = _flow_version_info(db, {f.flow_definition_id for f in rows if f.flow_definition_id})
    out = []
    for f in rows:
        p = _form_payload(f)
        fv = ver.get(f.flow_definition_id or 0)
        p["flowName"] = fv[2] if fv else None
        p["flowVersion"] = fv[0] if fv else None
        p["flowLatestVersion"] = fv[1] if fv else None
        out.append(p)
    return out


def bind_latest_flow(db: Session, form_id: int, user: User) -> dict:
    """把表单绑定的流程定义切换到同 code 最新启用版本（绑定本身钉版本，不随定义升级自动漂移）。"""
    form = db.get(OaForm, form_id)
    if not form or form.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if not form.flow_definition_id:
        raise BizException(R.OA_INVALID_STATE, "表单未绑定流程")
    d = db.get(ApprovalDefinition, form.flow_definition_id)
    if not d or d.deleted:
        raise BizException(R.OA_INVALID_STATE, "绑定的流程定义不存在")
    latest = db.scalar(
        select(ApprovalDefinition)
        .where(
            ApprovalDefinition.code == d.code,
            ApprovalDefinition.enabled == 1,
            ApprovalDefinition.deleted == 0,
        )
        .order_by(ApprovalDefinition.flow_version.desc(), ApprovalDefinition.id.desc())
        .limit(1)
    )
    if not latest:
        raise BizException(R.OA_INVALID_STATE, "该流程没有启用的版本")
    form.flow_definition_id = latest.id
    form.update_by = user.id
    db.flush()
    p = _form_payload(form)
    p["flowName"] = latest.name
    p["flowVersion"] = latest.flow_version
    p["flowLatestVersion"] = latest.flow_version
    return p


def create_form(db: Session, body, user: User) -> dict:
    if db.scalar(
        select(OaForm).where(OaForm.key == body.key, OaForm.form_version == 1, OaForm.deleted == 0)
    ):
        raise BizException(R.OA_FORM_CONFLICT)
    form = OaForm(
        key=body.key,
        name=body.name,
        form_version=1,
        category=body.category,
        icon=body.icon,
        sort=body.sort,
        description=body.description,
        schema_json=form_schema_payload(body.fields, body.sections, body.print_config),
        scope_json=_scope_json(body.scope),
        flow_definition_id=body.flow_definition_id,
        status="draft",
        create_by=user.id,
    )
    db.add(form)
    db.flush()
    return _form_payload(form)


def _editable_form(db: Session, form_id: int) -> OaForm:
    form = db.get(OaForm, form_id)
    if not form or form.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if form.status == "published":
        raise BizException(R.OA_INVALID_STATE, "已发布表单不可编辑，请新建版本")
    return form


def update_form(db: Session, form_id: int, body, user: User) -> dict:
    form = _editable_form(db, form_id)
    form.name = body.name
    form.category = body.category
    form.icon = body.icon
    form.sort = body.sort
    form.description = body.description
    form.schema_json = form_schema_payload(body.fields, body.sections, body.print_config)
    form.scope_json = _scope_json(body.scope)
    form.flow_definition_id = body.flow_definition_id
    form.update_by = user.id
    db.flush()
    return _form_payload(form)


def new_version(db: Session, form_id: int, user: User) -> dict:
    """从现有版本复制出 form_version+1 草稿（改版入口）。

    幂等：同 key 已有未删除的 draft 草稿时直接返回该草稿（不新建版本号），
    前端「编辑已发布模板 = 编辑它的新版本草稿」可放心反复点入，不会堆积草稿。
    """
    src = db.get(OaForm, form_id)
    if not src or src.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    existing_draft = db.scalar(
        select(OaForm)
        .where(OaForm.key == src.key, OaForm.status == "draft", OaForm.deleted == 0)
        .order_by(OaForm.form_version.desc())
        .limit(1)
    )
    if existing_draft is not None:
        return _form_payload(existing_draft)
    latest = db.scalar(
        select(func.max(OaForm.form_version)).where(OaForm.key == src.key, OaForm.deleted == 0)
    ) or src.form_version
    form = OaForm(
        key=src.key,
        name=src.name,
        form_version=latest + 1,
        category=src.category,
        icon=src.icon,
        sort=src.sort,
        description=src.description,
        schema_json=src.schema_json,
        scope_json=src.scope_json,
        flow_definition_id=src.flow_definition_id,
        status="draft",
        create_by=user.id,
    )
    db.add(form)
    db.flush()
    return _form_payload(form)


def publish_form(db: Session, form_id: int, user: User) -> dict:
    form = _editable_form(db, form_id)
    validate_fields(fields_of(form))
    if form.flow_definition_id:
        d = db.get(ApprovalDefinition, form.flow_definition_id)
        if not d or d.deleted or not d.enabled:
            raise BizException(R.OA_SCHEMA_INVALID, "绑定的流程定义不存在或未启用")
        if d.biz_type != "oa":
            raise BizException(R.OA_SCHEMA_INVALID, "只能绑定 biz_type=oa 的流程定义")
    # 同 key 旧版本自动停用，保证目录里同 key 只有一个 published
    for old in db.scalars(
        select(OaForm).where(
            OaForm.key == form.key,
            OaForm.status == "published",
            OaForm.id != form.id,
            OaForm.deleted == 0,
        )
    ):
        old.status = "disabled"
        old.update_time = datetime.now()
    form.status = "published"
    form.published_at = datetime.now()
    form.update_by = user.id
    db.flush()
    return _form_payload(form)


def disable_form(db: Session, form_id: int, user: User) -> dict:
    form = db.get(OaForm, form_id)
    if not form or form.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if form.status != "published":
        raise BizException(R.OA_INVALID_STATE, "仅已发布表单可停用")
    form.status = "disabled"
    form.update_by = user.id
    db.flush()
    return _form_payload(form)


def delete_form(db: Session, form_id: int, user: User | None = None) -> None:
    form = db.get(OaForm, form_id)
    if not form or form.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if form.status != "draft":
        raise BizException(R.OA_INVALID_STATE, "仅草稿可删除")
    used = db.scalar(select(OaInstance.id).where(OaInstance.form_id == form.id, OaInstance.deleted == 0))
    if used:
        raise BizException(R.OA_INVALID_STATE, "已有申请单据，不能删除")
    form.deleted = form.id  # deleted 入唯一键：写 id 保证多条同 key+version 软删行互不冲突
    recycle.track(db, OaForm, form, user=user, module="oa", resource="OaForm")
    form.update_time = datetime.now()


# ---------------- 管理端：异常流程干预 ----------------


def admin_instances(
    db: Session,
    params: PageParams,
    status: str = "",
    keyword: str = "",
    stuck_days: int = 0,
    sort: str = "",
    query_params=None,
) -> dict:
    """管理端单据列表。

    P2：改用 `apply_list_filters`，**参数名统一为 `q`**（旧名 `keyword` 仍由 router 兼容
    转发），并支持 `filters[]` / `range[]`。`stuckDays`（卡单天数）不是白名单协议的一部分，
    仍走 `extra_where`。
    """
    from app.common.filters import apply_list_filters

    extra = []
    if stuck_days > 0:
        threshold = datetime.now().timestamp() - stuck_days * 86400
        extra.append(
            and_(
                OaInstance.status == "running",
                OaInstance.create_time < datetime.fromtimestamp(threshold),
            )
        )
    qp = query_params if query_params is not None else _QueryShim(q=keyword, status=status, sort=sort)
    stmt, total = apply_list_filters(
        select(OaInstance),
        OaInstance,
        qp,
        db,
        params,
        search_cols=["display_no", "form_name", "applicant_name"],
        filter_cols={"status", "category", "applicant_id", "form_key"},
        range_cols={"create_time", "finished_at"},
        sort_cols=set(_OA_SORT_COLS),
        default_sort=("id", "desc"),
        extra_where=extra,
    )
    rows = db.scalars(stmt).all()
    return page_result(instance_items(db, rows), total, params.page, params.size)


def _oa_by_id(db: Session, inst_id: int) -> OaInstance:
    inst = db.get(OaInstance, inst_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    return inst


def _flow_of(db: Session, inst: OaInstance) -> ApprovalInstance:
    flow = db.get(ApprovalInstance, inst.flow_instance_id) if inst.flow_instance_id else None
    if not flow or flow.deleted:
        raise BizException(R.OA_INVALID_STATE, "该单据无审批实例（直通单不可干预）")
    return flow


def terminate(db: Session, inst_id: int, operator: User, comment: str = "") -> dict:
    """强制结束：作废全部待办，实例 terminated，写时间线，回写 OA 状态。"""
    inst = _oa_by_id(db, inst_id)
    flow = _flow_of(db, inst)
    if flow.status != "running":
        raise BizException(R.APPROVAL_INVALID_STATE, "仅处理中的实例可强制结束")
    engine._cancel_pending(db, flow.id)
    flow.status = "terminated"
    flow.current_node_ids = "[]"
    flow.finished_at = datetime.now()
    engine._record(db, flow, "terminate", operator, comment or "管理员强制结束")
    inst.status = "terminated"
    inst.finished_at = datetime.now()
    inst.update_time = datetime.now()
    db.flush()
    return {"instanceId": flow.id, "status": flow.status}


def reassign(db: Session, inst_id: int, task_id: int, to_user: User, operator: User, comment: str = "") -> dict:
    """改派当前待办审批人（语义同转办，但操作人是管理员，不要求 assignee）。"""
    inst = _oa_by_id(db, inst_id)
    flow = _flow_of(db, inst)
    task = db.get(ApprovalTask, task_id, with_for_update=True)
    if not task or task.deleted or task.instance_id != flow.id or task.status != "pending":
        raise BizException(R.APPROVAL_NO_TODO)
    if flow.status != "running":
        raise BizException(R.APPROVAL_INVALID_STATE)
    task.status = "transferred"
    task.comment = comment or f"管理员改派给：{to_user.name or to_user.username}"
    task.acted_at = datetime.now()
    task.acted_by_id = operator.id
    db.add(
        ApprovalTask(
            instance_id=flow.id,
            seq=task.seq,
            node_name=task.node_name,
            node_type=task.node_type,
            assignee_id=to_user.id,
            assignee_name=to_user.name or to_user.username,
            status="pending",
            task_kind=task.task_kind,
            action_meta=task.action_meta,
        )
    )
    engine._emit_todo(db, flow, to_user, task.node_name, operator.id)
    engine._record(
        db,
        flow,
        "transfer",
        operator,
        task.comment,
        node_name=task.node_name,
        seq=task.seq,
        payload={"toUserId": to_user.id, "admin": True},
    )
    db.flush()
    return {"instanceId": flow.id, "status": flow.status}


def restart(db: Session, inst_id: int, seq: int, operator: User, comment: str = "") -> dict:
    """撤回/退回到指定节点：作废现有待办，按定义从 seq 重建待办，实例回到 running。"""
    inst = _oa_by_id(db, inst_id)
    flow = _flow_of(db, inst)
    definition = db.get(ApprovalDefinition, flow.definition_id) if flow.definition_id else None
    nodes = [n for n in (definition.nodes if definition else []) if n.deleted == 0]
    target = next((n for n in nodes if n.seq == seq), None)
    if not target or target.node_type not in ("approval", "executor"):
        raise BizException(R.GENERIC_PARAM, "目标节点不存在或非审批节点")
    engine._cancel_pending(db, flow.id)
    flow.status = "running"
    flow.finished_at = None
    engine._record(db, flow, "restart", operator, comment or f"管理员退回到节点「{target.node_name or seq}」", seq=seq)
    engine._walk(db, flow, nodes, seq, operator)
    inst.status = "running"
    inst.finished_at = None
    inst.update_time = datetime.now()
    db.flush()
    return {"instanceId": flow.id, "status": flow.status, "currentSeq": seq}


def urge(db: Session, inst_id: int, operator: User, comment: str = "") -> dict:
    """催办：给当前全部待办审批人各写一条站内通知（sys_notify），不改变流程状态。"""
    from app.common import notify as notify_svc

    inst = _oa_by_id(db, inst_id)
    flow = _flow_of(db, inst)
    if flow.status != "running":
        raise BizException(R.APPROVAL_INVALID_STATE, "仅处理中的单据可催办")
    tasks = db.scalars(
        select(ApprovalTask).where(
            ApprovalTask.instance_id == flow.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    ).all()
    if not tasks:
        raise BizException(R.APPROVAL_NO_TODO, "当前无待办审批人")
    title = f"催办：{inst.display_no} {inst.form_name}"
    content = comment.strip() or f"单据已滞留，请尽快处理（当前节点：{tasks[0].node_name or '审批'}）。"
    # 同一审批人在多个待办上只写一条（notify() 统一去重），`urged` 报**实际写入条数**
    urged = notify_svc.notify(
        db,
        [t.assignee_id for t in tasks],
        title,
        content[:500],
        biz_type="oa",
        biz_id=inst.id,
        link="/approval",
    )
    return {"instanceId": flow.id, "urged": urged}


def _visible_instance_ids(db: Session, user: User, flow_ids: list[int]) -> set[int]:
    """当前用户**有份**的流程实例 id（待办 / 抄送 / 已办），一次 `IN` 查完。

    `_can_view` 逐条调时每个实例最多发 3 条 scalar —— 日历 `limit(1000)` 下就是
    **最多 3000 次查询**（普通用户走到底发 3 条），一个页面请求打爆 DB。
    """
    if not flow_ids:
        return set()
    ids: set[int] = set()
    for stmt in (
        select(ApprovalTask.instance_id).where(
            ApprovalTask.instance_id.in_(flow_ids),
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.deleted == 0,
        ),
        select(ApprovalCc.instance_id).where(
            ApprovalCc.instance_id.in_(flow_ids),
            ApprovalCc.user_id == user.id,
            ApprovalCc.deleted == 0,
        ),
        select(ApprovalRecord.instance_id).where(
            ApprovalRecord.instance_id.in_(flow_ids),
            ApprovalRecord.operator_id == user.id,
            ApprovalRecord.deleted == 0,
        ),
    ):
        ids.update(int(i) for i in db.scalars(stmt).all())
    return ids


def calendar_events(
    db: Session, user: User, form_keys: list[str] | None = None, include_running: bool = False
) -> list[dict]:
    """公共日历：仅返回当前用户有权查看的申请中、且设计器标记同步的日期字段。

    **P2 性能**：可见性判定从「逐条 `_can_view`（最多 3 条 SQL × 1000 行 = 3000 次查询）」
    改成「先一次性查 `assignee_id = user.id` / 抄送 / 已办的 instance_id 集合，再 `IN` 过滤」。
    """
    statuses = ("running", "approved") if include_running else ("approved",)
    rows = db.scalars(
        select(OaInstance)
        .where(OaInstance.deleted == 0, OaInstance.status.in_(statuses))
        .order_by(OaInstance.id.desc())
        .limit(1000)
    ).all()
    allowed_forms = {key for key in (form_keys or []) if key and key != "auto"}

    is_admin = "oa:admin:handle" in user.perm_codes or "super" in user.role_codes
    my_flow_ids = _visible_instance_ids(
        db, user, [i.flow_instance_id for i in rows if i.flow_instance_id]
    )

    events = []
    for inst in rows:
        if allowed_forms and inst.form_key not in allowed_forms:
            continue
        # 可见性：本人申请 / 管理端 / 有份（待办·抄送·已办）
        if not (
            inst.applicant_id == user.id
            or is_admin
            or (inst.flow_instance_id and int(inst.flow_instance_id) in my_flow_ids)
        ):
            continue
        data = parse_json(inst.form_data, {}) or {}
        for field in fields_of(inst):
            if not field.key or not field.props.get("syncToCalendar"):
                continue
            value = data.get(field.key)
            start = end = None
            if field.type == "date":
                start = end = value
            elif field.type == "daterange":
                if isinstance(value, dict):
                    start, end = value.get("start"), value.get("end")
                elif isinstance(value, list) and len(value) == 2:
                    start, end = value
            if not start or not end:
                continue
            events.append({
                "id": f"{inst.id}:{field.key}",
                "instanceId": inst.id,
                "title": f"{inst.form_name} · {field.label}",
                "start": start,
                "end": end,
                "status": inst.status,
                "formKey": inst.form_key,
                "displayNo": inst.display_no,
                "showReason": bool(field.props.get("showReason")),
            })
    return events


def update_form_data_at_task(db: Session, task_id: int, user: User, submitted: dict) -> None:
    """审批/办理节点按字段权限更新 OA 表单，服务端重新校验并同步流程变量。"""
    task = db.scalar(
        select(ApprovalTask).where(
            ApprovalTask.id == task_id,
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    )
    if not task:
        raise BizException(R.APPROVAL_INVALID_STATE, "待办不存在或已处理")
    inst = db.scalar(select(OaInstance).where(OaInstance.flow_instance_id == task.instance_id, OaInstance.deleted == 0))
    flow = db.get(ApprovalInstance, task.instance_id)
    if not inst or not flow:
        raise BizException(R.GENERIC_NOT_FOUND)
    node = db.scalar(
        select(ApprovalNode).where(
            ApprovalNode.definition_id == flow.definition_id,
            ApprovalNode.seq == task.seq,
            ApprovalNode.deleted == 0,
        )
    )
    if not node:
        raise BizException(R.GENERIC_NOT_FOUND)
    permissions = parse_json(node.field_permissions, {}) or {}
    editable = {key for key, value in permissions.items() if value == "editable"}
    if not editable:
        raise BizException(R.AUTH_FORBIDDEN, "当前节点没有可编辑字段", http_status=403)
    original = parse_json(inst.form_data, {}) or {}
    data = dict(original)
    top_editable = {key for key in editable if "." not in key}
    for key in top_editable:
        if key in submitted:
            data[key] = submitted[key]
    # 明细子列 `tableKey.colKey` editable：只合并该列单元格，不允许整表替换或写入任意顶级键
    nested_rules = [key.split(".", 1) for key in editable if "." in key]
    by_table: dict[str, set[str]] = {}
    for tk, ck in nested_rules:
        by_table.setdefault(tk, set()).add(ck)
    for tk, col_keys in by_table.items():
        sub_rows = submitted.get(tk)
        orig_rows = data.get(tk)
        if isinstance(sub_rows, list) and isinstance(orig_rows, list):
            merged_rows = []
            for idx, orig_row in enumerate(orig_rows):
                row_copy = dict(orig_row) if isinstance(orig_row, dict) else {}
                sub_row = sub_rows[idx] if idx < len(sub_rows) and isinstance(sub_rows[idx], dict) else {}
                for ck in col_keys:
                    if ck in sub_row:
                        row_copy[ck] = sub_row[ck]
                merged_rows.append(row_copy)
            data[tk] = merged_rows
    fields = fields_of(inst)
    required = parse_json(node.field_node_required, {}) or {}
    must_modify = parse_json(node.field_must_modify, {}) or {}
    for key in editable:
        if required.get(key) and _is_empty(data.get(key)):
            label = next((field.label for field in fields if field.key == key), key)
            raise BizException(R.OA_DATA_INVALID, f"当前节点字段「{label}」必填")
        if must_modify.get(key) and json.dumps(data.get(key), sort_keys=True, ensure_ascii=False) == json.dumps(
            original.get(key), sort_keys=True, ensure_ascii=False
        ):
            label = next((field.label for field in fields if field.key == key), key)
            raise BizException(R.OA_DATA_INVALID, f"当前节点字段「{label}」必须修改")
    _normalize_money_values(fields, data)
    _compute_formulas(fields, data)
    _apply_auto_days(fields, data)
    validate_data(fields, data)
    attachment_svc.bind_attachments(db, fields, data, user, inst)
    record_set_svc.sync_personal_records(db, fields, data, user)
    inst.form_data = json.dumps(data, ensure_ascii=False)
    inst.update_by = user.id
    snapshot = parse_json(flow.form_snapshot, {}) or {}
    snapshot["data"] = data
    flow.form_snapshot = json.dumps(snapshot, ensure_ascii=False)
    form = db.get(OaForm, inst.form_id)
    if form:
        flow.variables = json.dumps(
            _flow_variables(fields, data, form, db.get(User, inst.applicant_id) or user), ensure_ascii=False
        )
    db.add(ApprovalRecord(
        instance_id=flow.id,
        seq=task.seq,
        node_name=task.node_name,
        action="edit",
        operator_id=user.id,
        operator_name=user.name or user.username,
        comment="更新表单字段",
        payload=json.dumps({"fields": sorted(editable)}, ensure_ascii=False),
    ))
    db.flush()
