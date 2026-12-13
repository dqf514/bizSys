"""WBS 关键节点 → 业务单据自动生成（幂等，模型中心 0.35.0）。

模板工序行上的 `auto_docs` 声明「这道工序完成后要自动建什么单据」
（`work_order` 工单草稿 / `inspection` 检验草稿 / `shipment` 发运草稿）。
**构造器由单据所属域自己登记** —— 工单在 MES 域、检验在质量域、发运在项目域，
本模块只持有注册表与幂等口径，**不 import 任何业务模型**（与 `gantt.py` 同规格的纯逻辑层），
因此不会出现「项目域反向依赖 MES / 质量域」。

幂等口径：

- 构造器**必须**自带 `exists(db, project, task)` 判定（先查后插，不靠文本匹配判重）；
- 没登记构造器的单据类型**不报错**，返回 `pending` —— 批次落地顺序不同（工单在 S3、
  检验在 S4、发运在 S5）不该让「自动单据」端点 500；
- 同一工序重复触发（工序回退后重提）不会重复建单。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

#: 构造器签名：`exists(db, project, task) -> bool` / `build(db, project, task, user) -> 单号`
ExistsFn = Callable[[Session, Any, Any], bool]
BuildFn = Callable[[Session, Any, Any, Any], str]

#: 自动单据结果状态
STATUS_CREATED = "created"
STATUS_SKIPPED = "skipped"
STATUS_PENDING = "pending"


@dataclass(frozen=True, slots=True)
class DocBuilder:
    """一类自动单据的构造器。"""

    doc_type: str
    exists: ExistsFn
    build: BuildFn


@dataclass(frozen=True, slots=True)
class AutoDocResult:
    """一次自动建单的结果（`pending` = 该单据类型的构造器尚未落地）。"""

    doc_type: str
    wbs_code: str
    status: str
    doc_no: str = ""


_BUILDERS: dict[str, DocBuilder] = {}


def register_builder(doc_type: str, *, exists: ExistsFn, build: BuildFn) -> None:
    """登记一类自动单据构造器（幂等：同类型重复登记以最后一次为准）。"""
    if not doc_type:
        raise ValueError("doc_type 不能为空")
    _BUILDERS[doc_type] = DocBuilder(doc_type=doc_type, exists=exists, build=build)


def unregister_builder(doc_type: str) -> None:
    """注销构造器（测试用）。"""
    _BUILDERS.pop(doc_type, None)


def builders() -> dict[str, DocBuilder]:
    """当前已登记的构造器（返回副本，避免调用方直接改注册表）。"""
    return dict(_BUILDERS)


def build_for(
    db: Session,
    project: Any,
    task: Any,
    user: Any,
    doc_types: tuple[str, ...] | list[str] | None = None,
) -> list[AutoDocResult]:
    """为一道工序生成它声明的全部自动单据。

    `doc_types` 缺省取 `task.auto_docs`（逗号分隔文本或序列都收）。
    **不 commit** —— 事务边界归 router。
    """
    types = doc_types if doc_types is not None else _doc_types_of(task)
    wbs_code = str(getattr(task, "wbs_code", "") or "")
    out: list[AutoDocResult] = []
    for doc_type in types:
        builder = _BUILDERS.get(doc_type)
        if builder is None:
            out.append(AutoDocResult(doc_type=doc_type, wbs_code=wbs_code, status=STATUS_PENDING))
            continue
        if builder.exists(db, project, task):
            out.append(AutoDocResult(doc_type=doc_type, wbs_code=wbs_code, status=STATUS_SKIPPED))
            continue
        doc_no = builder.build(db, project, task, user) or ""
        out.append(AutoDocResult(doc_type=doc_type, wbs_code=wbs_code, status=STATUS_CREATED, doc_no=doc_no))
    return out


def _doc_types_of(task: Any) -> tuple[str, ...]:
    value = getattr(task, "auto_docs", None)
    if isinstance(value, str):
        return tuple(x.strip() for x in value.split(",") if x.strip())
    if isinstance(value, (list, tuple)):
        return tuple(str(x).strip() for x in value if str(x).strip())
    return ()


__all__ = [
    "STATUS_CREATED",
    "STATUS_PENDING",
    "STATUS_SKIPPED",
    "AutoDocResult",
    "DocBuilder",
    "build_for",
    "builders",
    "register_builder",
    "unregister_builder",
]
