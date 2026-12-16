"""字段规格与写入校验（模型中心 0.36.0 起）。

为什么要有这一层：模型中心 0.36.0 一批落 11 类单据，每类都有「必填 / 数字 / 枚举 / 引用」
四类校验。抄 11 份必然漂移（同一类错误在 A 单据报「参数错误」、在 B 单据报「状态非法」）。
这里只收敛**校验口径**，业务规则（取号、默认值、联动、删除保护）仍然在各域 `service.py`
里显式写 —— **不做元数据驱动的台账引擎**。

口径（与规格来源对齐）：

- **未知字段直接拒**（不静默丢字段 —— 前端拼错键名要立刻知道）；
- **必填缺失一次性汇总**报一条（数字 `0` 算已填）；
- `number` / `int` 非数字拒；`date` 接受 `YYYY-MM-DD`；
- `select` 取值必须在选项内；`blocked` 里的选项值**服务端硬拒**（规格里「私人设备（拦截）」
  这类选项就是靠这条挡住）；
- `ref` 走 `refs.check_ref`（存在 + 不在阻断状态），`soft_ref` 走 `refs.check_soft_ref`。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from pydantic.alias_generators import to_camel
from sqlalchemy.orm import Session

from app.core.exceptions import BizException
from app.modules.modelcenter import refs


@dataclass(frozen=True)
class Field:
    """一个可写字段。

    Attributes:
        key: 模型列名（snake_case）。
        label: 中文名（报错文案用；界面文案走 i18n）。
        kind: text / textarea / number / int / date / select / soft_ref / ref_select。
            `ref_select` = 前端远程下拉（值仍是业务编码，校验走 `ref`），后端按 text 处理。
        required: 新建时必填（`partial=True` 的编辑场景只看「传了就不能是空」）。
        options: 枚举：英文码 → 中文标签。
        ref: 硬引用类型码（`refs.KINDS`）。
        blocked: 枚举里**服务端硬拒**的取值。
        max_len: 文本长度上限（0 = 不限）。
        min / max: `number` / `int` 的闭区间边界（None = 不限）。0.58.1 起支持——
            此前湿度 150%、电量 -500 kWh、时长 -2h 全部合法入库（FB202612160008）。
            经 `GET {path}/meta` 下发给前端控件同步限界。
    """

    key: str
    label: str
    kind: str = "text"
    required: bool = False
    options: Mapping[str, str] = field(default_factory=dict)
    ref: str = ""
    blocked: tuple[str, ...] = ()
    max_len: int = 0
    min: float | None = None
    max: float | None = None


def _fail(code: int, msg: str) -> None:
    raise BizException(code, msg)


def _as_number(value: Any, label: str, code: int) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        _fail(code, f"{label}必须是数字")
        raise  # pragma: no cover —— _fail 一定抛


def _as_int(value: Any, label: str, code: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        _fail(code, f"{label}必须是整数")
        raise  # pragma: no cover


def _check_bounds(f: Field, value: float, code: int) -> None:
    """number/int 闭区间校验（FB202612160008）：越界显式拒绝，不静默钳位。"""
    if f.min is not None and value < f.min:
        _fail(code, f"{f.label}不能小于 {f.min:g}")
    if f.max is not None and value > f.max:
        _fail(code, f"{f.label}不能大于 {f.max:g}")


def _as_date(value: Any, label: str, code: int) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError:
        _fail(code, f"{label}格式应为 YYYY-MM-DD")
        raise  # pragma: no cover


def validate_fields(
    db: Session,
    fields: Sequence[Field],
    data: Mapping[str, Any],
    *,
    code: int,
    partial: bool = False,
    ref_code: int | None = None,
    extra_keys: Sequence[str] = ("version",),
) -> dict[str, Any]:
    """校验并归一入参，返回可直接写回模型的 `{列名: 值}`。

    Args:
        code: 形状类错误（未知字段 / 必填 / 类型 / 枚举）的错误码。
        partial: `True` = 编辑（只校验传了的键；必填字段传空串仍拒）。
        ref_code: 引用类错误（目标不存在 / 处于阻断状态）的错误码；缺省同 `code`。
        extra_keys: 允许出现但不归一的键（如乐观锁 `version`）。
    """
    ref_code = code if ref_code is None else ref_code
    # 入参按全站 JSON 契约是 camelCase，字段规格是列名 —— 这里做唯一一处归一
    # （流转端点的 `values` 归一在 `common/transitions.py::apply_transition`，别在别处再写一份）。
    by_alias = {to_camel(f.key): f.key for f in fields}
    normalized: dict[str, Any] = {}
    unknown: list[str] = []
    for key, value in data.items():
        if key in by_alias:
            normalized[by_alias[key]] = value
        elif key in extra_keys or key in by_alias.values():
            normalized[key] = value
        else:
            unknown.append(str(key))
    if unknown:
        _fail(code, f"未知字段：{'、'.join(sorted(unknown))}")

    missing: list[str] = []
    out: dict[str, Any] = {}
    for f in fields:
        if f.key not in normalized:
            if f.required and not partial:
                missing.append(f.label)
            continue
        raw = normalized[f.key]
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            if f.required:
                missing.append(f.label)
            out[f.key] = None if f.kind in ("date", "number", "int") else ""
            continue

        if f.kind in ("text", "textarea", "ref_select"):
            value = str(raw)
            if f.max_len and len(value) > f.max_len:
                _fail(code, f"{f.label}最长 {f.max_len} 个字符")
            out[f.key] = value
        elif f.kind == "soft_ref":
            out[f.key] = refs.check_soft_ref(str(raw), code=ref_code, field_label=f.label)
        elif f.kind == "number":
            value = _as_number(raw, f.label, code)
            _check_bounds(f, value, code)
            out[f.key] = value
        elif f.kind == "int":
            value = _as_int(raw, f.label, code)
            _check_bounds(f, float(value), code)
            out[f.key] = value
        elif f.kind == "date":
            out[f.key] = _as_date(raw, f.label, code)
        elif f.kind == "select":
            value = str(raw)
            if value not in f.options:
                _fail(code, f"{f.label}取值非法（可选：{'、'.join(f.options)}）")
            if value in f.blocked:
                _fail(code, f"{f.label}不允许取「{f.options[value]}」")
            out[f.key] = value
        else:  # pragma: no cover —— 开发期错误
            raise ValueError(f"未登记的字段类型：{f.kind}")

        if f.ref:
            refs.check_ref(db, f.ref, str(out[f.key] or ""), code=ref_code, field_label=f.label)

    if missing:
        _fail(code, f"请填写：{'、'.join(missing)}")
    return out


def spec_of(fields: Sequence[Field]) -> dict[str, Field]:
    """字段规格的 `{列名: Field}` 索引（service 里按列名取规格用）。"""
    return {f.key: f for f in fields}


def options_of(fields: Sequence[Field]) -> dict[str, dict[str, str]]:
    """出参用：每个枚举字段的 `{英文码: 中文标签}`（前端下拉 / 标签翻译的数据源）。"""
    return {f.key: dict(f.options) for f in fields if f.options}
