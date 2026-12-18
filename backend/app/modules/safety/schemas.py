"""安全巡检域（B8 / CSV 24）入参模型。"""

import json
from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.core.schemas import CamelModel, OptionalDate

PLAN_TYPES = "^(daily|weekly|monthly|special)$"
PLAN_STATUSES = "^(active|paused|finished)$"
INSPECTION_RESULTS = "^(normal|abnormal)$"
INSPECTION_STATUSES = "^(draft|submitted|closed)$"
HAZARD_LEVELS = "^(low|medium|high|critical)$"
HAZARD_STATUSES = "^(open|rectifying|verified|closed)$"
HAZARD_SOURCES = "^(inspection|manual)$"


def _dump_json(value: Any) -> str:
    """把 list / dict 规整成 JSON 字符串；已是字符串则原样透传（允许前端直接传 JSON 文本）。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


class PlanIn(CamelModel):
    """巡检计划维护。

    **`plan_no` 已移除**（0.60.0）：编号一律由后端按编号规则（JH）自动发放，
    不接受客户端传号，更新亦不可改号。
    """

    name: str = Field(..., min_length=1, max_length=128, description="计划名称")
    plan_type: str = Field("daily", pattern=PLAN_TYPES, description="daily/weekly/monthly/special")
    target_area: str = Field("", max_length=128, description="巡检区域 / 对象")
    check_items: Any = Field("", description="巡检项清单（字符串数组或 JSON 数组文本）")
    cycle_days: int = Field(1, ge=1, le=365, description="周期天数")
    next_date: OptionalDate = None
    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=128)
    status: str = Field("active", pattern=PLAN_STATUSES)
    remark: str = Field("", max_length=500)

    @field_validator("check_items", mode="before")
    @classmethod
    def _norm_check_items(cls, v: Any) -> str:
        return _dump_json(v)


class InspectionIn(CamelModel):
    """巡检记录登记（逐项结果）。

    **`status` 已从入参移除**（P1-45②）：router/service 侧早已写死 `draft` ——
    否则可直接建 `submitted` / `closed` 的巡检记录，跳过 `submit`（异常项不会生成隐患），
    闭环闸门形同虚设。字段留着只会让调用方以为「传了就会生效」。

    **`record_no` 已移除**（0.60.0）：编号一律由后端按编号规则（XJ）自动发放。
    """

    plan_id: int | None = None
    plan_name: str = Field("", max_length=128)
    area: str = Field("", max_length=128)
    inspect_date: OptionalDate = None
    inspector_id: int | None = None
    inspector_name: str = Field("", max_length=64)
    result: str = Field("normal", pattern=INSPECTION_RESULTS)
    abnormal_count: int = Field(0, ge=0, le=999)
    items_json: Any = Field("", description="逐项结果（数组或 JSON 数组文本）")
    summary: str = Field("", max_length=500)
    remark: str = Field("", max_length=500)

    @field_validator("items_json", mode="before")
    @classmethod
    def _norm_items_json(cls, v: Any) -> str:
        return _dump_json(v)


class HazardIn(CamelModel):
    """隐患登记 / 修改。

    **`status` 已从入参移除**（P1-45②）：状态只能由 `rectify` / `verify` 动作推进，
    初始值固定 `open`；让调用方直接传 `closed` 会绕过整改与验证两道闸门。

    **`hazard_no` 已移除**（0.60.0）：编号一律由后端按编号规则（YH）自动发放；
    `record_no` 是**关联巡检记录的引用字段**（非本单编号），保留。
    """

    inspection_id: int | None = None
    record_no: str = Field("", max_length=32)
    source: str = Field("manual", pattern=HAZARD_SOURCES)
    description: str = Field(..., min_length=1, max_length=500)
    level: str = Field("medium", pattern=HAZARD_LEVELS)
    responsible_id: int | None = None
    responsible_name: str = Field("", max_length=64)
    deadline: OptionalDate = None
    found_at: datetime | None = None
    measure: str = Field("", max_length=500)
    remark: str = Field("", max_length=255)


class RectifyIn(CamelModel):
    """隐患整改（措施必填）。"""

    measure: str = Field(..., min_length=1, max_length=500, description="整改措施")


class VerifyIn(CamelModel):
    """隐患验证结论。"""

    verify_result: str = Field("", max_length=500, description="验证结论")
    pass_: bool = Field(..., alias="pass", description="是否验证通过（必填，避免漏传被静默当成不通过）")
