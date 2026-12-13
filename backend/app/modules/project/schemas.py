"""项目管理入参模型（B5 CSV 31）+ 模型中心 0.34.0 的项目报价 / 费率卡入参。"""

from pydantic import Field

from app.core.schemas import CamelModel, OptionalDate


class ProjectIn(CamelModel):
    name: str = Field(..., min_length=1, max_length=255)
    customer_id: int | None = None
    customer_name: str = Field("", max_length=128)
    contract_id: int | None = None
    contract_no: str = Field("", max_length=32)
    manager_id: int | None = None
    manager_name: str = Field("", max_length=64)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=64)
    start_date: OptionalDate = None
    end_date: OptionalDate = None
    status: str = Field("draft", max_length=16)
    budget_amount: float | None = None
    description: str = Field("", max_length=4000)
    remark: str = Field("", max_length=500)
    version: int | None = None


class ProjectTaskIn(CamelModel):
    task_id: int | None = None
    task_no: str = Field("", max_length=32)
    task_name: str = Field("", max_length=255)
    seq: int = 1
    group_code: str = Field("", max_length=32)
    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)
    start_date: OptionalDate = None
    end_date: OptionalDate = None
    progress: int = Field(0, ge=0, le=100)
    milestone: int = 0
    weight: float = 0
    status: str = Field("pending", max_length=16)
    depends_on: str = Field("", max_length=255)
    remark: str = Field("", max_length=500)


class GenerateTasksIn(CamelModel):
    """从任务与排期自动生成项目任务（甘特图）。"""

    task_ids: list[int] = Field(default_factory=list)
    project_id: int | None = None
    group_code: str = Field("", max_length=32)
    overwrite: int = 0


# ---------------- 模型中心（0.34.0）：项目报价 / 费率卡 ----------------


class QuoteIn(CamelModel):
    """项目报价入参（`prj_quote`）。

    **不含 `totalAmount`**：合计一律服务端按
    `(labor + fixture + part) × rateLabor + cnc × rateCnc + material + outsourced + other` 算，
    前端传什么都不信（否则改一个费率就能把报价改掉）。
    """

    project_id: int
    version_no: str = Field("", max_length=32)
    labor_hours: float = 0
    cnc_hours: float = 0
    fixture_hours: float = 0
    part_hours: float = 0
    rate_labor: float = 0
    rate_cnc: float = 0
    material_cost: float = 0
    outsourced_cost: float = 0
    other_cost: float = 0
    note: str = Field("", max_length=2000)
    version: int | None = None


class RateCardItemIn(CamelModel):
    """一条费率（类别 + 工种/设备 + 元/小时）。"""

    category: str = Field("", max_length=16)
    name: str = Field("", max_length=100)
    hour_rate: float = 0
    note: str = Field("", max_length=200)


class RateCardSaveIn(CamelModel):
    """批量保存费率卡（整表提交；服务端按 `(category, name)` upsert）。"""

    items: list[RateCardItemIn] = Field(default_factory=list)
