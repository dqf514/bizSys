"""OA 公式求值真值表（P1-85）。

`oa/service.py::_eval_formula` / `_sum_of_column` / `_hours_of` / `_extract_aggregates`
此前全 tests/ 零引用，而 CLAUDE.md 明写「**公式求值前后端必须同语义**」——
改了任一侧就要同步另一侧，否则表单预览与服务端重算的金额对不上。

本文件把后端语义钉成真值表：前端 `frontend/src/modules/oa/formLogic.ts` 的
`evalFormula` / `sumOfColumn` / `hoursOf` 必须产出同样的结果。

关键不变量：
- `SUM(表key.列key)` / `HOURS(字段key)` / `ROUND(expr, n)` 整段剥掉后再做引用提取
  （`_formula_refs` 必须把聚合参数当**占位符**，不能当控件引用）；
- 聚合参数缺失 / 不可求值 → **整个表达式返回 None**（不是 0）；
- 只允许 `+ - * /`、数字、字段引用与上述三个聚合 —— 任何函数调用 / 属性访问 / 下标都拒绝；
- 公式字段求值失败 → `_compute_formulas` 抛 `OA_DATA_INVALID`（P1-47：不能静默跳过）。
"""

import pytest

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.oa.service import (
    _eval_formula,
    _extract_aggregates,
    _formula_refs,
    _hours_of,
    _sum_of_column,
)


# ---------------- _sum_of_column ----------------


@pytest.mark.parametrize(
    ("rows", "col", "expected"),
    [
        ([{"amt": 1}, {"amt": 2.5}], "amt", 3.5),
        ([], "amt", 0.0),  # 空表 → 0（不是 None）
        ([{"amt": None}, {"amt": ""}], "amt", 0.0),  # 全空单元格 → 0
        ([{"amt": 1}, {"amt": None}], "amt", 1.0),  # 空单元格跳过
        ([{"amt": {"rmb_amount": 12.5}}], "amt", 12.5),  # money 单元格取 rmb_amount
        ([{"amt": {"amount": 7}}], "amt", 7.0),  # 回落 amount
        ([{"amt": "3"}], "amt", 3.0),  # 数字字符串可转
        ([{"amt": True}], "amt", 0.0),  # bool 不当数字
        ([{"amt": "abc"}], "amt", None),  # 不可转 → None（整个表达式作废）
        ([{"other": 1}], "amt", 0.0),  # 列不存在 → 0
    ],
)
def test_sum_of_column_truth_table(rows, col, expected):
    assert _sum_of_column({"t": rows}, "t", col) == expected


def test_sum_of_column_missing_table():
    assert _sum_of_column({}, "t", "amt") is None
    assert _sum_of_column({"t": "not-a-list"}, "t", "amt") is None


# ---------------- _hours_of ----------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (8, 8.0),
        (7.5, 7.5),
        (None, None),
        (True, None),  # bool 不当数字
        ({"hours": 6}, 6.0),
        ({"hours": "x"}, None),
        ({"start": "2026-12-01 09:00:00", "end": "2026-12-01 18:00:00"}, 9.0),
        (["2026-12-01 09:00", "2026-12-01 12:00"], 3.0),
        (["2026-12-01", "2026-12-02"], 24.0),  # 按天对齐 → 自然日 ×24
        (["2026-12-02", "2026-12-01"], None),  # 结束早于开始 → None
        ({"start": "2026-12-01", "end": "2026-12-01"}, 0.0),
        ("not-a-time", None),
        ({"foo": 1}, None),
    ],
)
def test_hours_of_truth_table(value, expected):
    assert _hours_of(value) == expected


# ---------------- _extract_aggregates ----------------


def test_extract_aggregates_replaces_with_placeholders():
    src, calls = _extract_aggregates("SUM(items.amt) + HOURS(work_time)")
    assert "__agg0__" in src and "__agg1__" in src
    assert calls == [("sum", "items.amt"), ("hours", "work_time")]


def test_extract_aggregates_round():
    src, calls = _extract_aggregates("ROUND(a * b, 2)")
    assert "__agg0__" in src
    assert calls[0][0] == "round"
    assert calls[0][1] == "a * b|2"


def test_formula_refs_strips_aggregate_args():
    """聚合参数不能被当成控件引用 —— 否则字段权限 / 变量暴露会认错对象。"""
    assert _formula_refs("SUM(items.amt) + qty") == ["qty"]
    assert _formula_refs("HOURS(work_time) * rate") == ["rate"]
    assert _formula_refs("ROUND(price * qty, 2)") == ["price", "qty"]
    assert _formula_refs("SUM(items.amt)") == []


# ---------------- _eval_formula ----------------


@pytest.mark.parametrize(
    ("expr", "data", "expected"),
    [
        ("1 + 2", {}, 3.0),
        ("a + b", {"a": 1, "b": 2}, 3.0),
        ("a - b", {"a": 5, "b": 2}, 3.0),
        ("a * b", {"a": 3, "b": 4}, 12.0),
        ("a / b", {"a": 9, "b": 3}, 3.0),
        ("-a", {"a": 3}, -3.0),
        # 全角运算符归一
        ("a × b", {"a": 3, "b": 4}, 12.0),
        ("a ÷ b", {"a": 9, "b": 3}, 3.0),
        # bool 字段按 0
        ("a + flag", {"a": 1, "flag": True}, 1.0),
        # money 字段取 rmb_amount
        ("amt", {"amt": {"rmb_amount": 12.5}}, 12.5),
        # SUM / HOURS 聚合
        ("SUM(items.amt)", {"items": [{"amt": 1}, {"amt": 2}]}, 3.0),
        ("HOURS(work_time) * rate", {"work_time": {"hours": 2}, "rate": 50}, 100.0),
        ("SUM(items.amt) * tax", {"items": [{"amt": 100}], "tax": 0.06}, 6.0),
        # ROUND
        ("ROUND(a / b, 2)", {"a": 1, "b": 3}, 0.33),
        # 企微控件前缀 Money- / Number- 被剥掉
        ("Money-a + Number-b", {"a": 1, "b": 2}, 3.0),
    ],
)
def test_eval_formula_truth_table(expr, data, expected):
    got = _eval_formula(expr, data)
    assert got is not None, f"{expr} 求值失败"
    assert abs(got - expected) < 1e-9, f"{expr}: {got} != {expected}"


@pytest.mark.parametrize(
    ("expr", "data"),
    [
        ("", {}),
        ("   ", {}),
        ("a / 0", {"a": 1}),  # 除零 → None（不是 inf）
        ("a + missing", {"a": 1}),  # 引用了 data 里没有的字段 → NameError → None
        ("SUM(missing.amt)", {}),  # 表不存在 → None
        ("HOURS(missing)", {}),  # 字段不存在 → None
        ("SUM(items.amt)", {"items": [{"amt": "abc"}]}),  # 单元格不可转 → None
        ("__import__('os')", {}),  # 任意函数调用被拒
        ("a.b", {"a": 1}),  # 属性访问被拒
        ("a[0]", {"a": [1]}),  # 下标被拒
        ("a if b else c", {"a": 1}),  # 条件表达式被拒
        ("lambda: 1", {}),
        ("1 == 1", {}),  # 比较运算符不在白名单
        ("[1, 2]", {}),  # 列表字面量被拒
        ("= a + b", {"a": 1, "b": 2}),  # `=` 前缀不在支持范围（前缀只认 Money-/Number-）
    ],
)
def test_eval_formula_rejects(expr, data):
    assert _eval_formula(expr, data) is None, f"{expr} 应当不可求值"


def test_eval_formula_syntax_error():
    assert _eval_formula("a +", {"a": 1}) is None


def test_round_is_bankers_rounding():
    """`round()` 是银行家舍入 —— 前端 formLogic.ts 必须同口径。"""
    # 0.125 → 0.12（偶数舍入），不是 0.13
    assert _eval_formula("ROUND(x, 2)", {"x": 0.125}) == 0.12
    # 0.135 → 0.14
    assert _eval_formula("ROUND(x, 2)", {"x": 0.135}) == 0.14


# ---------------- _compute_formulas 的失败口径 ----------------


def test_formula_failure_raises_instead_of_silent_skip():
    """P1-47：表达式非空但不可求值 → 抛 OA_DATA_INVALID，不能静默保留客户端值。"""
    from app.modules.oa.schemas import FormFieldIn
    from app.modules.oa.service import _compute_formulas

    field = FormFieldIn(
        key="total",
        label="合计",
        type="formula",
        formula="a / b",  # data 里没有 b → 引用未知标识 → NameError → None
    )

    with pytest.raises(BizException) as exc:
        _compute_formulas([field], {"a": 1})
    assert exc.value.code == R.OA_DATA_INVALID


def test_formula_success_overwrites_client_value():
    from app.modules.oa.schemas import FormFieldIn
    from app.modules.oa.service import _compute_formulas

    field = FormFieldIn(key="total", label="合计", type="formula", formula="a * b")
    data = {"a": 3, "b": 4, "total": 999999}  # 客户端算错的值
    _compute_formulas([field], data)
    assert data["total"] == 12.0, "服务端必须覆盖客户端提交的公式值"
