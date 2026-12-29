"""任务入参模型。"""

from datetime import datetime

from pydantic import Field

from app.core.schemas import CamelModel, OptionalDate


class ItemIn(CamelModel):
    id: int | None = None
    item_code: str = Field("", max_length=32)
    name: str = Field("", max_length=128)
    std: str = Field("", max_length=128)
    dept: str = Field("", max_length=64)
    inspector: str = Field("", max_length=64)
    qty: int = Field(1, ge=0)
    settle_type: str = Field("", max_length=32)
    need_report: int = 0
    # report_no 已从入参移除（0.60.0）：报告编号一律由服务端按编号规则（BG）发放，
    # 不接受客户端传号（出参仍回显 row.report_no）。
    report_status: str = Field("", max_length=16)


class SampleIn(CamelModel):
    id: int | None = None
    name: str = Field("", max_length=128)
    model: str = Field("", max_length=64)
    vin: str = Field("", max_length=64)
    vehicle_type: str = Field("", max_length=64)
    sample_date: OptionalDate = None
    in_stock: str = Field("in", pattern="^(in|out)$")
    # 样件台账 ast_prototype.id（0.27.0）：不传则按 VIN / 样品编号唯一匹配，匹配不到保持未关联
    prototype_id: int | None = None
    owner_type: str = Field("customer", max_length=16)
    storage_condition: str = Field("", max_length=255)
    retention_until: OptionalDate = None
    destructive_allowed: int = Field(0, ge=0, le=1)


class TaskIn(CamelModel):
    task_name: str = Field(..., min_length=1, max_length=255)
    task_type: str = Field("", max_length=32)
    contract_id: int | None = None
    content: str = Field("", max_length=4000)
    receiver: str = Field("", max_length=64)
    receiver_unit: str = Field("", max_length=128)
    biz_block: str = Field("", max_length=32)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=64)
    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)
    party_system: str = Field("", max_length=64)
    plan_finish_date: OptionalDate = None
    version: int | None = None
    items: list[ItemIn] = Field(default_factory=list)
    samples: list[SampleIn] = Field(default_factory=list)
    # --- B5 任务字段扩展（CSV 18–21）---
    plan_start_date: OptionalDate = None
    duration_hours: float = Field(8, ge=0, le=8760)
    priority: int = Field(5, ge=1, le=9)
    role_group: str = Field("", max_length=32)
    mesh_count: int | None = Field(None, ge=0)
    solver: str = Field("", max_length=32)
    compute_resource: str = Field("", max_length=64)
    compute_cores: int = Field(0, ge=0)
    compute_nodes: int = Field(0, ge=0)
    executor_id: int | None = None
    executor_name: str = Field("", max_length=64)
    project_id: int | None = None
    parent_task_id: int | None = None
    deliverable_id: int | None = None
    final_task_type: str = Field("", max_length=32)


class ProcessIn(CamelModel):
    """工序定义。"""

    seq: int = 0
    process_code: str = Field("", max_length=32)
    process_name: str = Field("", max_length=64)
    planned_start: OptionalDate = None
    planned_end: OptionalDate = None
    operator_id: int | None = None
    operator_name: str = Field("", max_length=64)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)


class ProcessUpdateIn(CamelModel):
    seq: int | None = None
    process_code: str | None = Field(None, max_length=32)
    process_name: str | None = Field(None, max_length=64)
    planned_start: OptionalDate = None
    planned_end: OptionalDate = None
    operator_id: int | None = None
    operator_name: str | None = Field(None, max_length=64)
    dept_id: int | None = None
    dept_name: str | None = Field(None, max_length=64)
    remark: str | None = Field(None, max_length=500)


class AssignmentIn(CamelModel):
    """七维分配（人/机/料/法/环/测/安/样车）。"""

    dimension: str = Field("person", max_length=16)
    resource_id: int | None = None
    resource_code: str = Field("", max_length=64)
    resource_name: str = Field("", max_length=128)
    qty: float = Field(0, ge=0)
    unit: str = Field("", max_length=16)
    status: str = Field("pending", max_length=16)
    planned_at: datetime | None = None
    remark: str = Field("", max_length=500)
    doc_id: int | None = None
    instrument_id: int | None = None
    env_zone: str = Field("", max_length=64)


class AssignmentUpdateIn(CamelModel):
    dimension: str | None = Field(None, max_length=16)
    resource_id: int | None = None
    resource_code: str | None = Field(None, max_length=64)
    resource_name: str | None = Field(None, max_length=128)
    qty: float | None = Field(None, ge=0)
    unit: str | None = Field(None, max_length=16)
    status: str | None = Field(None, max_length=16)
    planned_at: datetime | None = None
    doc_id: int | None = None
    instrument_id: int | None = None
    env_zone: str | None = None
    remark: str | None = Field(None, max_length=500)


class TraceIn(CamelModel):
    """全过程追溯节点。"""

    node_code: str = Field("input", max_length=32)
    node_name: str = Field("", max_length=64)
    seq: int = 0
    happen_at: datetime | None = None
    ref_no: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)


class ProgressIn(CamelModel):
    """进度记录（人工确认后落库；AI 分析结果由前端透传 source=ai）。"""

    percent: int = Field(..., ge=0, le=100)
    note: str = Field("", max_length=2000)
    # 进度照片只允许服务端生成的形式：task_progress/<uuid4hex>.<ext>。
    # 留空表示无照片。不加这条白名单时，image_path 会被原样落库，
    # 再由 GET /task/progress-images/{id} 拼到 upload_dir 后直出 → 任意文件读取。
    image_path: str = Field("", max_length=255, pattern=r"^(task_progress[\\/][0-9a-f]{32}\.[A-Za-z0-9]{1,8})?$")
    source: str = Field("manual", pattern="^(ai|manual)$")


class EntrustItemIn(CamelModel):
    """委托明细行（受理后转任务条目）。"""

    id: int | None = None
    item_code: str = Field("", max_length=32)
    name: str = Field("", max_length=128)
    std: str = Field("", max_length=128)
    qty: int = Field(1, ge=0)
    need_report: int = 1
    report_type: str = Field("", max_length=32)
    remark: str = Field("", max_length=255)


class EntrustIn(CamelModel):
    """在线任务委托单（客户自助下单 / 业务经理代提交）。"""

    title: str = Field(..., min_length=1, max_length=255)
    entrust_type: str = Field("", pattern="^(sim|model|test|outsource)$")
    contract_id: int | None = None
    requirement: str = Field("", max_length=4000)
    sample_desc: str = Field("", max_length=500)
    plan_start_date: OptionalDate = None
    plan_end_date: OptionalDate = None
    priority: str = Field("normal", pattern="^(normal|urgent)$")
    amount: float | None = None
    remark: str = Field("", max_length=500)
    items: list[EntrustItemIn] = Field(default_factory=list)


class EntrustReviewIn(CamelModel):
    """受理 / 驳回：受理时可指定业务负责人（抄送）。"""

    action: str = Field(..., pattern="^(accept|reject)$")
    comment: str = Field("", max_length=500)
    biz_owner_id: int | None = None
    biz_owner_name: str = Field("", max_length=64)
    handler_id: int | None = None
    handler_name: str = Field("", max_length=64)


class EntrustSplitItemIn(CamelModel):
    final_task_type: str = Field(..., min_length=1, max_length=32)
    center: str = Field("", max_length=32)
    task_name: str = Field("", max_length=255)
    owner_id: int | None = None
    executor_id: int | None = None
    dept_id: int | None = None
    plan_start_date: OptionalDate = None
    plan_finish_date: OptionalDate = None
    project_id: int | None = None
    deliverable_id: int | None = None
    item_ids: list[int] = Field(default_factory=list)
    duration_hours: float = Field(8, ge=0, le=8760)


class EntrustSplitIn(CamelModel):
    items: list[EntrustSplitItemIn] = Field(default_factory=list)
    request_id: str = Field("", max_length=64)
    partial: bool = False
    create_parent: bool = False
    parent_task_name: str = Field("", max_length=255)
    parent_owner_id: int | None = None


class TaskBatchContractIn(CamelModel):
    task_ids: list[int] = Field(..., min_length=1, max_length=200)
    contract_id: int


class EntrustDispatchIn(CamelModel):
    """受理后生成任务草稿：指定负责人与执行部门。"""

    owner_id: int | None = None
    owner_name: str = Field("", max_length=64)
    dept_id: int | None = None
    dept_name: str = Field("", max_length=64)
    plan_finish_date: OptionalDate = None
    comment: str = Field("", max_length=500)
