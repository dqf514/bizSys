"""删除影响评估（0.53.0）。

删除是**不可逆的起点**（进回收站后还要等保留期），所以删之前必须回答一个问题：
**谁还在引用这一行？** 跨域引用刻意不建 DB 外键（见 CLAUDE.md「跨域资源引用不建外键」），
数据库不会替我们拦，于是这里把「软引用清单」反过来用：

- `modelcenter/qc.py::ORPHAN_CHECKS` 声明的是「子表某列 → 父表某列」，
  **反查即「父表这一行被哪些子表引用」**；
- 再补一批同域的 id 引用（项目 → WBS / 报价 / 评审 / 成本 / 结项 / 发运 …），
  这些不在悬空诊断里（它们有真外键或同域级联），但删项目时必须提示。

口径：

1. **只读、不 commit、不改数据**；
2. 表 / 列名全部来自代码常量（无用户输入），拼 SQL 安全；
3. 每条查询包 SAVEPOINT：表不存在 / 列漂移只跳过那一条，**整个评估不抛错**；
4. 只统计未软删的行（`deleted = 0`；只追加表没有该列时按全量算）。
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

#: 请求级开关：置 True 时 `recycle.soft_delete` **只评估影响、不删**
#: （由 `app/main.py` 的中间件按 `?dry_run=1` 设置，异常处理器把结果包成正常信封返回）
DRY_RUN: contextvars.ContextVar[bool] = contextvars.ContextVar("recycle_dry_run", default=False)


class ImpactPreview(Exception):
    """删除预演：带着影响清单冒泡，由异常处理器转成 `{dryRun: true, impact: [...]}`。"""

    def __init__(self, impact: list[dict], title: str = "") -> None:
        super().__init__("delete dry run")
        self.impact = impact
        self.title = title


@dataclass(frozen=True)
class RefRule:
    """一条引用关系：子表某列 → 父表某列。"""

    table: str
    column: str
    ref_table: str
    ref_column: str
    label: str
    numeric: bool = False


#: 同域 / id 型引用（悬空诊断只覆盖跨域的「编号」引用，这里补齐）
EXTRA_REF_RULES: tuple[RefRule, ...] = (
    RefRule("prj_project_task", "project_id", "prj_project", "id", "WBS 工序 → 项目", True),
    RefRule("prj_quote", "project_id", "prj_project", "id", "项目报价 → 项目", True),
    RefRule("prj_review", "project_id", "prj_project", "id", "项目评审 → 项目", True),
    RefRule("prj_cost_ledger", "project_id", "prj_project", "id", "成本归集 → 项目", True),
    RefRule("prj_closure", "project_id", "prj_project", "id", "项目结项 → 项目", True),
    RefRule("prj_shipment", "project_id", "prj_project", "id", "发运单 → 项目", True),
    RefRule("prj_task_progress_log", "project_id", "prj_project", "id", "WBS 进度日志 → 项目", True),
    RefRule("prj_review_item", "review_id", "prj_review", "id", "评审意见 → 评审轮次", True),
    RefRule("prj_process_template_item", "template_id", "prj_process_template", "id", "模板工序 → 工艺模板", True),
    RefRule("ast_count_item", "count_id", "ast_count", "id", "盘点明细 → 盘点单", True),
    RefRule("ast_bom_line", "bom_id", "ast_bom", "id", "BOM 子件 → BOM", True),
    RefRule("ast_calibration_cert", "instrument_id", "ast_metrology_instrument", "id", "证书 → 器具", True),
    RefRule("ast_calibration_plan", "instrument_id", "ast_metrology_instrument", "id", "校准计划 → 器具", True),
    RefRule("ast_resource_check_item", "check_id", "ast_resource_check", "id", "盘点明细 → 资源盘点单", True),
    RefRule("qms_capa", "ncr_no", "qms_nonconformity", "ncr_no", "CAPA → 不合格单"),
    RefRule("mes_clay_batch", "material_grade", "mes_clay_material", "material_grade", "油泥批次 → 油泥材料"),
)


def _rules() -> list[RefRule]:
    """软引用清单（函数内导入：避免 common → modules 的模块级依赖）。"""
    from app.modules.modelcenter.qc import ORPHAN_CHECKS

    rules = [
        RefRule(c.table, c.column, c.ref_table, c.ref_column, c.label, c.numeric) for c in ORPHAN_CHECKS
    ]
    return rules + list(EXTRA_REF_RULES)


def _count(db: Session, rule: RefRule, value: Any) -> int:
    """统计引用行数（表 / 列不存在时返回 0，不抛错）。

    **刻意不用 `begin_nested()`**：它会先 flush 待提交改动 —— 删除端点往往是「先改 deleted
    再登记回收站」，一 flush 就把「将被删除的行」也算成已删，影响清单直接变空。
    预演是只读的，出错直接回滚即可（本来也不该留下任何写入）。
    """
    for where in ("AND deleted = 0", ""):
        sql = f"SELECT COUNT(*) FROM `{rule.table}` WHERE `{rule.column}` = :v {where}"
        try:
            return int(db.execute(sa.text(sql), {"v": value}).scalar() or 0)
        except Exception:  # noqa: BLE001 —— 只追加表没有 deleted 列 / 表未建 → 换口径再试
            db.rollback()
            continue
    return 0


def impact_of(db: Session, model: Any, row: Any) -> list[dict]:
    """删除该行的**关联影响**（谁引用了它）。

    Returns:
        `[{"table","column","label","count"}]`，只含 count > 0 的引用；查不到返回空列表。
    """
    table = getattr(model, "__tablename__", "")
    if not table:
        return []
    out: list[dict] = []
    for rule in _rules():
        if rule.ref_table != table:
            continue
        value = getattr(row, rule.ref_column, None)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        count = _count(db, rule, value)
        if count > 0:
            out.append({"table": rule.table, "column": rule.column, "label": rule.label, "count": count})
    return out
