"""项目管理入参模型（B5 CSV 31）+ 模型中心 0.34.0 的项目报价 / 费率卡入参。"""

from datetime import date

from pydantic import Field, field_validator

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
    # —— WBS 语义（0.51.0 起手工行也能填；模板行由 apply-template 写入）——
    wbs_code: str = Field("", max_length=32)
    phase: str = Field("", max_length=32)
    is_critical: int | None = None


class WbsSubmitIn(CamelModel):
    """工序提交完工（0.51.0）：必须填报人员 / 设备工时。"""

    man_hours: float = 0
    cnc_hours: float = 0
    note: str = Field("", max_length=500)
    work_date: OptionalDate = None


class WbsRollbackIn(CamelModel):
    """工序回退：必须填原因。"""

    reason: str = Field("", max_length=500)


class SuggestedHoursIn(CamelModel):
    """工时日报建议工时（0.55.0）：管理员 / 项目经理可修改。"""

    suggested_man_hours: float = Field(0, ge=0)
    suggested_cnc_hours: float = Field(0, ge=0)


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


class TemplateCatalogEntryIn(CamelModel):
    """工序行工种/设备条目（`category` = person 工种 / equipment 设备；`hours` 为该工种/设备单独工时小时数）。"""

    name: str = Field(min_length=1, max_length=64)
    category: str = Field(default="person", max_length=16)
    hours: float | None = Field(default=None, ge=0, le=100000)


class TemplateItemIn(CamelModel):
    """工艺模板工序行（全部业务字段允许自定义；上移/下移按提交数组顺序重排 seq）。"""

    id: int | None = None
    seq: int = Field(default=1, ge=1)
    code: str = Field(default="", max_length=32)
    name: str = Field(min_length=1, max_length=128)
    days: int = Field(default=0, ge=0, le=3650)
    weight: float = Field(default=1, ge=0, le=100000)
    depends_on: str = Field(default="", max_length=255)
    is_critical: bool = False
    gate: bool = False
    phase: str = Field(default="", max_length=32)
    task_type: str = Field(default="", max_length=32)
    biz_block: str = Field(default="", max_length=32)
    center: str = Field(default="", max_length=32)
    auto_docs: list[str] = Field(default_factory=list)
    work_catalog: list[TemplateCatalogEntryIn] = Field(default_factory=list)


class TemplateIn(CamelModel):
    """工艺模板创建/编辑入参。"""

    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    project_type: str = Field(default="", max_length=32)
    fixed_days: int | None = Field(default=None, ge=0, le=10000)
    remark: str = Field(default="", max_length=500)
    status: str = Field(default="enabled", max_length=16)
    items: list[TemplateItemIn] = Field(default_factory=list)


class TemplateCopyIn(CamelModel):
    new_code: str = Field(min_length=1, max_length=32)
    name: str = Field(default="", max_length=64)


# ---------------- 模型中心（0.35.0）：评审 / 进度 / 成本 / 结项 / 套用模板 ----------------


class ReviewIn(CamelModel):
    """评审轮次入参（`prj_review`）。

    `status` 不接受入参：轮次建出来就是 `open`，关闭只能走 `close` 边（带「无未关闭意见」守卫）。
    """

    project_id: int
    round_no: int = Field(1, ge=1)
    revision: str = Field("", max_length=32)
    title: str = Field("", max_length=255)
    wbs_code: str = Field("", max_length=32)
    review_date: OptionalDate = None
    participants: str = Field("", max_length=500)
    customer_participants: str = Field("", max_length=500)
    internal_participant_ids: list[int] = Field(default_factory=list)
    attachment_ids: list[int] = Field(default_factory=list)
    #: 评审结论：留空 = 未关闭；关闭评审时必填（见 `project/flows.py::REVIEW_FLOW`）
    conclusion: str = Field("", max_length=16)
    remark: str = Field("", max_length=500)
    version: int | None = None


class ReviewItemIn(CamelModel):
    """评审意见入参（`prj_review_item`）。"""

    part_location: str = Field("", max_length=128)
    view_name: str = Field("", max_length=64)
    description: str = Field("", max_length=4000)
    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)
    due_date: OptionalDate = None


class ReviewItemCloseIn(CamelModel):
    """关闭评审意见：必须给关闭证据（这是「意见闭环」的判定依据）。"""

    close_evidence: str = Field(..., min_length=1, max_length=500)


class ProgressIn(CamelModel):
    """WBS 进度录入（写 `prj_task_progress_log` + 更新甘特行 + 回算项目进度）。"""

    progress: int = Field(..., ge=0, le=100)
    note: str = Field("", max_length=500)
    actual_date: OptionalDate = None


class ApplyTemplateIn(CamelModel):
    """套用工艺模板到项目。

    `replace=True` 只重排日期与模板属性，**不动已有行的进度 / 状态 / 负责人 / 关联任务**。
    """

    template_code: str = Field(..., min_length=1, max_length=32)
    replace: bool = False
    create_tasks: bool = True
    #: 可选：套用后新建行的默认负责人（缺省 = 项目经理）
    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)


class AutoDocsIn(CamelModel):
    """触发 WBS 自动单据（工单 / 检验 / 发运；构造器由各单据所属域登记）。"""

    wbs_codes: list[str] = Field(default_factory=list)
    doc_types: list[str] = Field(default_factory=list)


class CostIn(CamelModel):
    """人工录入成本（`source_type` 固定为 `manual`，基线 / 工时 / 工单行不可改）。"""

    project_id: int
    wbs_code: str = Field("", max_length=32)
    cost_type: str = Field(..., min_length=1, max_length=16)
    amount: float = Field(..., gt=0)
    period: str = Field("", max_length=7)
    source_no: str = Field("", max_length=64)
    note: str = Field("", max_length=500)
    version: int | None = None


class CostPriceIn(CamelModel):
    """工单成本行核价（FB202612160007）：金额 ≥ 0；仅 `source_type='work_order'` 行可核价。"""

    amount: float = Field(..., ge=0)
    note: str = Field("", max_length=500)
    version: int | None = None


class ClosureIn(CamelModel):
    """项目结项单入参（`prj_closure`；`status` 不接受入参，建出来就是 `docs_ready`）。"""

    project_id: int
    close_date: OptionalDate = None
    archive_list: str = Field("", max_length=8000)
    final_revision: str = Field("", max_length=32)
    remark: str = Field("", max_length=500)
    version: int | None = None

    @field_validator("close_date")
    @classmethod
    def _close_date_not_future(cls, v: date | None) -> date | None:
        # FB202612170001 §3.5：结项日期是**实际结项日**（不填则审批通过时落当天，
        # 见 project/flow_handlers.py::on_closure_approved）。未来日期会与「项目已结项」
        # 矛盾（实测出现过 archived 结项单带未来 closeDate、早于项目关闭日）→ 拒绝。
        if v is not None and v > date.today():
            raise ValueError("结项日期不能晚于今天")
        return v
