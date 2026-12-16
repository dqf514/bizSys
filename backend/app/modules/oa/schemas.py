"""OA 模块接口 Schemas。"""

from typing import Any

from pydantic import Field, field_validator, model_validator

from app.core.schemas import CamelModel

FIELD_TYPES = (
    "text",
    "textarea",
    "number",
    "money",
    "date",
    "daterange",
    "select",
    "radio",
    "checkbox",
    "file",
    "user",
    # 批次4 扩展：全站数据选择 + 布局控件
    "resource",
    "divider",
    "text_block",
    # E1 扩展（企业微信移植）：明细表 / 公式 / 手机号 / 位置 / 假勤原子 / 人事原子
    "table",
    "formula",
    "phone",
    "location",
    "attendance",
    "hr_ref",
    # TPCworkflow 完整控件集
    "email",
    "plain_amount",
    "section_title",
    "datetime",
    "time",
    "leave_calendar",
    "serial_no",
    "multi_select",
    "switch",
    "dept_picker",
    "contact",
    "record_set",
    "image",
    "smart_receipt",
    "related_form",
)
# 可作为流程变量注入 instance.variables 的标量类型（条件分支用）
# E1：checkbox（多选，条件用 contains）/ formula（公式列聚合）/ attendance（假勤原子，小时数）
EXPOSABLE_TYPES = (
    "text",
    "number",
    "money",
    "date",
    "select",
    "radio",
    "checkbox",
    "user",
    "formula",
    "attendance",
    "plain_amount",
    "multi_select",
    "switch",
    "dept_picker",
    "email",
    "datetime",
)
OPTION_TYPES = ("select", "radio", "checkbox", "multi_select")
# 布局控件：不占数据位（key 允许为空）
LAYOUT_TYPES = ("divider", "text_block", "section_title", "leave_calendar")
# 全站资源控件可选资源类型
RESOURCE_TYPES = ("customer", "contract", "task", "report", "dept", "user", "oa_instance")
# E1：假勤原子控件可取的原子类型（考勤 / 假期 / 补卡）
ATTENDANCE_REF_TYPES = ("attendance", "vacation", "punch")
# E1：人事原子控件可取的原子类型（入职 / 转正 / 调岗 / 离职）
HR_REF_TYPES = ("onboard", "regular", "transfer", "resign")
# 原子控件（假勤 / 人事）：值形如 {"kind": <原子类型>, "detail": "<摘要说明>"}
ATOMIC_TYPES = ("attendance", "hr_ref")
# 明细表子列可取类型（与 TPC 一致：不允许嵌套明细、关联单和布局控件）
COLUMN_TYPES = tuple(
    t for t in FIELD_TYPES if t not in LAYOUT_TYPES + ("table", "related_form", "attendance", "hr_ref")
)
# 公式表达式允许的运算符
FORMULA_OPS = ("+", "-", "*", "/")

# 条件比较符（E1 扩展：in / between / empty / not_empty 与审批引擎保持同一套语义）
CONDITION_OPS = (
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "contains",
    "between",
    "empty",
    "not_empty",
)


class ConditionRule(CamelModel):
    """单条条件：{field: 控件key, op: 比较符, value: 比较值（empty/not_empty 忽略）}。

    ``rules`` 非空时本条本身视为**条件组**（可嵌套）：logic ∈ and/or。
    value 支持标量与数组（between 用 ``[下限, 上限]``，in 用候选集合）。
    """

    field: str = Field(default="", max_length=64)
    op: str = "eq"
    value: Any = ""
    logic: str = "and"
    rules: list["ConditionRule"] = []

    @field_validator("op")
    @classmethod
    def _op_known(cls, v: str) -> str:
        if v not in CONDITION_OPS:
            raise ValueError(f"未知比较符：{v}")
        return v

    @field_validator("logic")
    @classmethod
    def _logic_known(cls, v: str) -> str:
        if v not in ("and", "or"):
            raise ValueError(f"未知组合逻辑：{v}")
        return v

    @model_validator(mode="after")
    def _either_field_or_rules(self) -> "ConditionRule":
        if not self.rules and not self.field:
            raise ValueError("条件规则必须指定字段或子条件组")
        return self


class ConditionGroup(CamelModel):
    """条件组：rules 按 logic（and/or）组合；rules 内可再嵌套条件组。"""

    logic: str = "and"
    rules: list[ConditionRule] = []

    @field_validator("logic")
    @classmethod
    def _logic_known(cls, v: str) -> str:
        if v not in ("and", "or"):
            raise ValueError(f"未知组合逻辑：{v}")
        return v


ConditionRule.model_rebuild()


class FieldMapping(CamelModel):
    """资源控件带出映射：{from: 资源字段key, to: 本表单控件key}。"""

    from_key: str = Field(min_length=1, max_length=64, alias="from")
    to: str = Field(min_length=1, max_length=64)


class FormColumnIn(CamelModel):
    """明细表（type=table）子列定义。"""

    key: str = Field(default="", max_length=64, pattern=r"^([a-zA-Z_][a-zA-Z0-9_]*)?$")
    label: str = Field(min_length=1, max_length=64)
    type: str = "text"
    options: list[str] = []
    required: bool = False
    placeholder: str = ""
    default_value: Any = None
    props: dict[str, Any] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _type_known(cls, v: str) -> str:
        if v not in COLUMN_TYPES:
            raise ValueError(f"未知明细列类型：{v}")
        return v


class FormFieldIn(CamelModel):
    id: str = Field(default="", max_length=80)
    key: str = Field(default="", max_length=64, pattern=r"^([a-zA-Z_][a-zA-Z0-9_]*)?$")
    label: str = Field(min_length=1, max_length=64)
    type: str
    section_id: str = Field(default="section_1", max_length=80)
    required: bool = False
    visible: bool = True
    printable: bool = True
    readonly: bool = False
    props: dict[str, Any] = Field(default_factory=dict)
    options: list[str] = []
    placeholder: str = ""
    maxlength: int | None = Field(None, ge=1, le=5000)
    expose_variable: bool = False
    # ---- 批次4 扩展（全部可选，存量 schema 向后兼容） ----
    span: int | dict[str, int] | None = None  # 旧版 12/24；TPC {desktop,mobile,tablet}
    description: str = Field(default="", max_length=255)  # 控件说明
    default_value: Any = None
    show_when: ConditionGroup | None = None  # 条件显示：不满足则隐藏（提交时忽略）
    required_when: ConditionGroup | None = None  # 条件必填：满足时按必填校验
    readonly_when: ConditionGroup | None = None  # 条件只读：满足时禁用编辑（前端约束）
    options_source: str = "manual"  # manual 手工选项 / dict 字典数据源
    dict_type: str = Field(default="", max_length=64)
    cascade: dict | None = None  # 级联过滤：{parent: 父控件key, map: {父值: [可选选项]}}
    resource: str = Field(default="", max_length=32)  # type=resource 时的资源类型
    mappings: list[FieldMapping] = []  # 资源选中后的带出字段映射
    # ---- E1 扩展（企业微信移植）：明细表 / 公式 / 手机号 / 位置 / 假勤 / 人事原子 ----
    columns: list[FormColumnIn] = []  # type=table 的子列定义
    formula: str = Field(default="", max_length=255)  # type=formula 的表达式（Money-a + Money-b）
    ref_type: str = Field(default="", max_length=32)  # type=attendance/hr_ref 的原子类型
    related_form_keys: list[str] = []  # type=resource(oa_instance) 时可关联的表单 key 集合
    multiple: bool = False  # E1：人员控件可多选（企微「成员」多选）

    @field_validator("type")
    @classmethod
    def _type_known(cls, v: str) -> str:
        if v not in FIELD_TYPES:
            raise ValueError(f"未知字段类型：{v}")
        return v

    @field_validator("ref_type")
    @classmethod
    def _ref_type_known(cls, v: str) -> str:
        if v and v not in ATTENDANCE_REF_TYPES + HR_REF_TYPES:
            raise ValueError(f"未知原子类型：{v}")
        return v

    @field_validator("options_source")
    @classmethod
    def _source_known(cls, v: str) -> str:
        if v not in ("manual", "dict", "option_set"):
            raise ValueError(f"未知选项数据源：{v}")
        return v

    @field_validator("resource")
    @classmethod
    def _resource_known(cls, v: str) -> str:
        if v and v not in RESOURCE_TYPES:
            raise ValueError(f"未知资源类型：{v}")
        return v


class FormSectionIn(CamelModel):
    id: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=128)
    collapsed: bool = False
    show_when: ConditionGroup | None = None


class FormIn(CamelModel):
    key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=128)
    category: str = Field(default="", max_length=32)
    icon: str = Field(default="", max_length=64)
    sort: int = 0
    description: str = Field(default="", max_length=512)
    fields: list[FormFieldIn] = []
    sections: list[FormSectionIn] = []
    print_config: dict[str, Any] = Field(default_factory=dict, alias="print")
    flow_definition_id: int | None = None
    # E1：模板可见范围 {depts:[部门id或名称], roles:[角色code], users:[账号]}；空 = 全员可见
    scope: dict | None = None


class ApplyIn(CamelModel):
    form_id: int
    data: dict = {}


class DraftIn(CamelModel):
    """服务端草稿保存（FB202612150008 #8③）：id 传 = 更新自己的草稿，不传 = 新建。"""

    form_id: int
    data: dict = {}
    id: int | None = None


class PrefillIn(CamelModel):
    """AI 表单预填入参：按本人历史申请生成草稿（不落库）。"""

    form_id: int


class TerminateIn(CamelModel):
    comment: str = Field(default="", max_length=500)


class ReassignIn(CamelModel):
    task_id: int
    to_user_id: int
    comment: str = Field(default="", max_length=500)


class RestartIn(CamelModel):
    seq: int = Field(ge=1)
    comment: str = Field(default="", max_length=500)


class RecordSetIn(CamelModel):
    key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=128)
    columns: list[dict[str, Any]] = Field(default_factory=list)
    data_scope: str = Field(default="mixed", pattern="^(mixed|company|personal)$")
    status: str = Field(default="enabled", pattern="^(enabled|disabled)$")


class RecordValueIn(CamelModel):
    data: dict[str, Any] = Field(default_factory=dict)
    row_code: str = Field(default="", max_length=64)
