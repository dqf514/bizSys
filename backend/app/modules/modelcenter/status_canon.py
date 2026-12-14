"""状态词表单一来源 —— **机械性禁止中文枚举值**。

背景
----
塑车云脑（功能规格来源）的 34 个状态机用的是中文状态值（`草稿` / `待审批` / `已批准` /
`完成` / `待接收` …）。直接照搬会踩三个坑：

1. **状态词漂移**：`完成` / `待接收` 这类词在字典里根本不存在，改一处漏一处就出现
   「同一状态两个写法」，列表筛不出来、统计口径对不上。
2. **无法机械校验**：中文值散在几十处，CI 拦不住。
3. **前端要自己维护一份中文 → i18n 映射**，中英切换直接断。

所以本仓的规矩是：**状态值一律英文码（`draft` / `approving` / `approved`），中文只做标签**，
标签统一登记在本模块（按 flow code 分组）。`assert_canon_coverage()` 在测试里跑
（`tests/test_status_canon.py`），任何一条不满足即失败：

- 已注册的状态机必须有词表条目；
- 状态机里出现的每个状态（`states` 与边的两端）都必须有非空标签；
- **状态码必须是 ASCII 小写下划线**（出现中文即报错 —— 这条就是「禁止中文枚举值」的闸门）；
- 词表里不能有状态机里不存在的状态（挡住手滑写错的键）。

新增单据状态机的步骤：① 在所属域的 `flows.py` 声明 `Flow`；② 在 `STATE_LABELS` 登记
它的状态标签；③ 跑 `uv run pytest -q tests/test_status_canon.py`。
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.common.transitions import Flow, flow_states, registered_flows

#: 状态码格式：ASCII 小写字母开头，只允许小写字母 / 数字 / 下划线。
CODE_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: flow.code -> {状态码: 中文标签}。**唯一的中文状态标签登记处。**
STATE_LABELS: dict[str, dict[str, str]] = {
    # 项目报价（project/flows.py）
    "prj_quote": {
        "draft": "草稿",
        "approving": "审批中",
        "approved": "已批准",
        "rejected": "已驳回",
        "void": "已作废",
    },
    # 评审轮次（0.35.0）：open → closed（关闭守卫 = 无未关闭意见）
    "prj_review": {
        "open": "进行中",
        "closed": "已关闭",
    },
    # 项目结项（0.35.0）：docs_ready → approving → archived（由审批引擎驱动）
    "prj_closure": {
        "docs_ready": "资料齐套",
        "approving": "审批中",
        "archived": "已归档",
    },
    # 项目发运（0.38.0）：pending → shipped → signed；pending → void（**不接审批引擎**）
    "prj_shipment": {
        "pending": "待发运",
        "shipped": "已发运",
        "signed": "已签收",
        "void": "已作废",
    },
    # ---------- 0.36.0 数模资产与 CAM（digitalasset/flows.py） ----------
    "das_asset_file": {
        "draft": "草稿",
        "confirmed": "已确认",
        "frozen": "已冻结",
        "void": "已作废",
    },
    "das_cam_toolpath": {
        "draft": "草稿",
        "verified": "已校验",
        "released": "已下发",
        "void": "已作废",
    },
    "das_scan_check": {
        "pending": "待比对",
        "comparing": "比对中",
        "done": "已完成",
    },
    # ---------- 0.36.0 MES 执行（mes/flows.py） ----------
    "mes_clay_batch": {
        "in_progress": "进行中",
        "done": "已完成",
        "frozen": "冻结",
    },
    "mes_clay_material": {
        "in_stock": "在库",
        "in_use": "在用",
        "recheck": "待复检",
        "disabled": "停用",
    },
    "mes_work_order": {
        "pending": "待开工",
        "in_progress": "进行中",
        "done": "已完成",
        "paused": "已暂停",
        "frozen": "异常冻结",
    },
    "mes_change_request": {
        "draft": "提出",
        "approving": "审批中",
        "approved": "已批准",
        "rejected": "已驳回",
        "closed": "已关闭",
    },
    "mes_am_job": {
        "queued": "待排",
        "printing": "打印中",
        "post_process": "后处理",
        "done": "已完成",
        "frozen": "冻结",
    },
    "mes_coat_job": {
        "pending": "待作业",
        "spraying": "喷涂中",
        "baking": "烘烤中",
        "done": "已完成",
    },
    "mes_kitting": {
        "shortage": "缺件",
        "ready": "齐套",
    },
    "mes_outsourcing": {
        "ordered": "已下单",
        "processing": "加工中",
        "returned": "已回厂",
        "accepted": "已验收",
    },
    # ---------- 0.37.0 质量体系（quality/flows.py） ----------
    "qms_inspection": {
        "pending": "待检",
        "inspecting": "检验中",
        "judged": "已判定",
    },
    "qms_controlled_doc": {
        "draft": "草稿",
        "approving": "审批中",
        "approved": "已批准",
        "rejected": "已驳回",
        "void": "已作废",
    },
    "qms_nonconformity": {
        "open": "待处理",
        "analyzing": "分析中",
        "rectified": "已整改",
        "verified": "已验证",
        "closed": "已关闭",
    },
    "qms_capa": {
        "open": "待处理",
        "analyzing": "8D 分析中",
        "implemented": "措施已实施",
        "verified": "已验证",
        "closed": "已结案",
    },
    "qms_internal_audit": {
        "planned": "已计划",
        "auditing": "审核中",
        "reported": "已出报告",
        "verified": "整改已验证",
        "closed": "已关闭",
    },
    "qms_kpi": {
        "draft": "草稿",
        "confirmed": "已发布",
    },
    # ---------- 0.37.0 资产运维（asset/flows.py） ----------
    "ast_maint_order": {
        "pending": "待开始",
        "in_progress": "进行中",
        "done": "已完成",
        "delayed": "已延迟",
    },
    "ast_fixture": {
        "in_use": "在用",
        "maintenance": "送修/送检",
        "scrapped": "已报废",
    },
    "ast_software_license": {
        "active": "在用",
        "void": "已作废",
    },
    "ast_plate_log": {
        "in_use": "在用",
        "verified": "检定合格",
        "disabled": "停用",
    },
    "ast_turntable_job": {
        "pending": "待作业",
        "in_progress": "作业中",
        "done": "已完成",
    },
    # ---------- 0.45.0 计量与校准（asset/metrology_flows.py） ----------
    "ast_metrology_instrument": {
        "pending": "待检",
        "qualified": "合格",
        "limited": "准用",
        "stopped": "停用",
    },
    "ast_calibration_plan": {
        "pending": "待安排",
        "arranged": "已安排",
        "done": "已完成",
        "overdue": "已逾期",
    },
    "ast_metrology_agency": {
        "active": "正常",
        "suspended": "暂停",
        "disabled": "停用",
    },
    "ast_check_template": {"enabled": "启用", "disabled": "停用"},
    "ast_check_record": {"pending": "待处理", "processing": "处理中", "closed": "已闭环"},
    "ast_uncertainty_record": {
        "draft": "草稿",
        "reviewing": "审核中",
        "effective": "已生效",
        "void": "已作废",
    },
    "ast_crm_batch": {"active": "正常", "expired": "已过期", "disabled": "停用"},
    "ast_crm_issue": {"pending": "待复核", "approved": "已通过", "rejected": "已驳回"},
    "ast_strong_inspect_standard": {"enabled": "启用", "disabled": "停用"},
    "ast_detection_task": {"open": "进行中", "closed": "已关闭", "blocked": "已拦截"},
    "ast_impact_trace": {"open": "进行中", "closed": "已关闭"},
    "ast_install_record": {"pending": "待验证", "pass": "通过", "fail": "不通过"},
    "ast_modification_order": {
        "draft": "草稿",
        "approved": "已批准",
        "doing": "改装中",
        "done": "已完成",
        "cancelled": "已取消",
    },
    # ---------- 0.48.0 资源扫码盘点（asset/resource_check_flows.py） ----------
    "ast_resource_check": {"draft": "草稿", "counting": "盘点中", "done": "已结盘"},
    # ---------- 0.49.0 证书复核（asset/metrology_flows.py；三条边全部 engine_bound） ----------
    "ast_calibration_cert": {
        "draft": "待复核",
        "approving": "复核中",
        "effective": "已生效",
        "rejected": "已驳回",
    },
    # ---------- 0.38.0 EHS（ehs/flows.py） ----------
    # 环境 / 烘箱 / 能耗三条是「确认」二元机：现场补录后由 EHS 岗确认即可。
    "ehs_env_record": {
        "pending": "待确认",
        "confirmed": "已确认",
    },
    "ehs_oven_record": {
        "pending": "待确认",
        "confirmed": "已确认",
    },
    # 危化品只有 normal / disabled：低库存是读时算出来的 `statusHint`，**不进状态机**。
    "ehs_chemical": {
        "normal": "正常",
        "disabled": "停用",
    },
    "ehs_waste_record": {
        "recorded": "已产生",
        "stored": "已暂存",
        "disposed": "已处置",
    },
    "ehs_energy_record": {
        "pending": "待确认",
        "confirmed": "已确认",
    },
    # 销毁单接审批引擎：submit / approve / reject 三条边 engine_bound=True。
    "ehs_destroy_record": {
        "draft": "草稿",
        "approving": "审批中",
        "approved": "已批准",
        "rejected": "已驳回",
        "destroyed": "已销毁",
    },
}


def is_canon_code(code: str) -> bool:
    """状态码是否合规（ASCII 小写下划线）。"""
    return bool(CODE_RE.match(code or ""))


def assert_ascii_code(value: str, what: str = "状态") -> str:
    """运行期守卫：枚举值必须是英文码。返回原值，不合规直接抛 ``ValueError``。"""
    if not is_canon_code(value):
        raise ValueError(f"{what}必须是英文码（ASCII 小写下划线），收到：{value!r}")
    return value


def collect_states(flows: Iterable[Flow] | None = None) -> dict[str, tuple[str, ...]]:
    """每个已注册状态机的状态全集（`states` ∪ 边的两端）。"""
    return {fl.code: flow_states(fl) for fl in (flows if flows is not None else registered_flows())}


def canon_labels() -> dict[str, dict[str, str]]:
    """已登记的状态标签（flow code -> {状态码: 中文}）。"""
    return {code: dict(labels) for code, labels in STATE_LABELS.items()}


def label_of(flow_code: str, state: str) -> str:
    """状态码 → 中文标签（各域出参的 `statusText` 用）。

    **未登记时回落状态码本身、不抛错**：展示口径不该让整个列表 500；
    完整性由 `assert_canon_coverage()` 在测试里机械把关。
    """
    return (STATE_LABELS.get(flow_code) or {}).get(state or "", "") or (state or "")


def assert_canon_coverage(flows: Iterable[Flow] | None = None) -> None:
    """断言状态词表完整且无中文枚举值。不满足时抛 ``ValueError``（列出全部问题）。"""
    states = collect_states(flows)
    labels = canon_labels()
    problems: list[str] = []

    for code, fl_states in states.items():
        table = labels.get(code)
        if table is None:
            problems.append(f"{code}：未在 STATE_LABELS 登记词表（状态：{', '.join(fl_states) or '-'}）")
            continue
        for st in fl_states:
            if not is_canon_code(st):
                problems.append(f"{code}.{st}：状态码不是英文码（禁止中文枚举值）")
            if not (table.get(st) or "").strip():
                problems.append(f"{code}.{st}：缺中文标签")
        for st in table:
            if st not in fl_states:
                problems.append(f"{code}.{st}：词表里有、状态机里没有（多半是手滑）")

    for code in labels:
        if code not in states:
            problems.append(f"{code}：词表登记了、但没有已注册的状态机用这个 code")

    if problems:
        raise ValueError("状态词表不完整：\n  - " + "\n  - ".join(problems))
