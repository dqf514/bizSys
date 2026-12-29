"""模型中心工艺模板幂等种子（0.34.0）：3 个模板 / 32 行工序。

数据来源是**功能规格**（塑车云脑的甘特模板与工时目录），逐行抄录、不推断；
但**枚举一律落英文码**：规格里的阶段是中文（`设计/数模` 等），这里映射成
`design / process / review / ship`，中文标签由字典 `mc_phase` 提供 ——
机械性挡住「中文当枚举值落库」带来的状态词漂移。

- 幂等：按 `prj_process_template.code` 判重，已存在则整模板跳过（不覆盖管理员的调整）。
- 不写任何真实人员 / 客户信息：模板只含工序与工种名称。
- 每行工序带 `work_catalog`（JSON 文本）：该工序可填报的工种/设备清单，
  费率卡目录由它派生（`app/modules/project/work_catalog.py`）。

用法（`app/seeds/init_data.py::main()` 中调用）::

    from app.seeds import process_templates
    process_templates.import_process_templates(db)
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.project.models import ProcessTemplate, ProcessTemplateItem

#: 项目类型 code → 中文名（与字典 `mc_project_type` 一致）
TYPES: dict[str, str] = {
    "clay_full": "整车油泥模型制作",
    "showcar_mod": "展车改制",
    "prototype_part": "样件制作",
    "wt_std": "风洞试验标准流程",
    "cfd_std": "CFD仿真分析标准流程",
}

#: 模板默认生成的任务专业类型 / 业务板块 / 归属中心（0.103.0 起工艺模板按中心分发）
TEMPLATE_DEFAULT_ROUTE: dict[str, tuple[str, str, str]] = {
    "clay_full": ("model", "model_center", "mc"),
    "showcar_mod": ("model", "model_center", "mc"),
    "prototype_part": ("model", "model_center", "mc"),
    "wt_std": ("windtunnel", "windtunnel_dept", "wt"),
    "cfd_std": ("cfd", "cfd", "cfd"),
}

#: 规格里的中文阶段 → 英文码（字典 `mc_phase` 提供中文标签）
PHASE_CODES: dict[str, str] = {
    "设计/数模": "design",
    "加工/制作": "process",
    "评审/整改": "review",
    "发运": "ship",
}

#: 规格里的工种/设备类别 → 英文码（字典 `mc_rate_category` 提供中文标签）
CATEGORY_CODES: dict[str, str] = {"人员": "person", "设备": "equipment"}

#: 每一工序默认都含的两个人员工种
BASE_PERSON: list[tuple[str, str]] = [("项目经理", "人员"), ("质量工程师", "人员")]

#: 工序 → 工种/设备清单（规格原样；类别为规格里的中文，落库时转英文码）
ITEMS: dict[str, dict[str, list[tuple[str, str]]]] = {
    "clay_full": {
        "0100": [("设计工程师", "人员"), ("会议/差旅", "人员")],
        "0200": [("数据工程师", "人员"), ("设计工程师", "人员"), ("CAD 工作站", "设备")],
        "0300": [("模型设计师", "人员"), ("结构工程师", "人员"), ("CAD 工作站", "设备")],
        "0400": [
            ("木工", "人员"),
            ("焊工", "人员"),
            ("CNC 操作工", "人员"),
            ("五轴加工中心", "设备"),
            ("三轴 CNC", "设备"),
            ("3D 打印机", "设备"),
        ],
        "0500": [("油泥师（粗雕）", "人员"), ("油泥加热设备", "设备"), ("烘箱", "设备")],
        "0600": [("油泥师（精雕）", "人员"), ("三坐标测量机", "设备"), ("蓝光扫描仪", "设备")],
        "0700": [("油泥师（内饰）", "人员"), ("手工工具", "设备")],
        "0800": [("测量员", "人员"), ("三坐标测量机", "设备"), ("蓝光扫描仪", "设备")],
        "0900": [("油泥师（表面处理）", "人员"), ("喷漆工", "人员"), ("喷涂房", "设备")],
        "1000": [],
        "1100": [("油泥师（整改）", "人员"), ("质检员", "人员"), ("三坐标测量机", "设备")],
        "1200": [("包装工", "人员"), ("物流员", "人员"), ("叉车", "设备")],
    },
    "showcar_mod": {
        "0100": [("设计工程师", "人员"), ("会议/差旅", "人员")],
        "0200": [("设计工程师", "人员"), ("数据工程师", "人员"), ("三维扫描仪", "设备")],
        "0300": [("工艺工程师", "人员"), ("结构工程师", "人员")],
        "0400": [("钣金工", "人员"), ("焊工", "人员"), ("举升机", "设备"), ("焊机", "设备")],
        "0500": [("油泥师", "人员"), ("钣金工", "人员"), ("油泥加热设备", "设备")],
        "0600": [("打磨工", "人员"), ("油漆工", "人员"), ("喷涂房", "设备")],
        "0700": [("油漆工", "人员"), ("喷涂房", "设备"), ("烘箱", "设备")],
        "0800": [("装配工", "人员"), ("电工", "人员"), ("举升机", "设备")],
        "0900": [("电气工程师", "人员"), ("电工", "人员"), ("诊断仪", "设备")],
        "1000": [],
        "1100": [("包装工", "人员"), ("叉车", "设备")],
    },
    "prototype_part": {
        "0100": [("设计工程师", "人员")],
        "0200": [("工艺工程师", "人员"), ("CNC 编程员", "人员"), ("CAM 工作站", "设备")],
        "0300": [("CNC 编程员", "人员"), ("CAM 工作站", "设备")],
        "0400": [("备料员", "人员"), ("锯床", "设备"), ("3D 打印机", "设备")],
        "0500": [("CNC 操作工", "人员"), ("五轴加工中心", "设备"), ("三轴 CNC", "设备")],
        "0600": [("钳工", "人员"), ("装配工", "人员"), ("手工工具", "设备")],
        "0700": [("测量员", "人员"), ("三坐标测量机", "设备")],
        "0800": [],
        "0900": [("包装工", "人员"), ("物流员", "人员")],
    },
}


EXTRA_CENTER_ITEMS: dict[str, dict[str, list[tuple[str, str]]]] = {
    "wt_std": {
        "0100": [("风洞试验工程师", "人员")],
        "0200": [("模型检查员", "人员")],
        "0300": [("风洞操作员", "人员"), ("风洞试验段", "设备")],
        "0400": [("测量工程师", "人员"), ("流场标定装置", "设备"), ("数据采集系统", "设备")],
        "0500": [("风洞试验工程师", "人员"), ("风洞操作员", "人员"), ("风洞试验段", "设备"), ("传感器组", "设备")],
        "0600": [("数据分析师", "人员")],
        "0700": [("风洞试验工程师", "人员")],
        "0800": [("质量工程师", "人员")],
        "0900": [("装配工", "人员")],
    },
    "cfd_std": {
        "0100": [("CFD仿真工程师", "人员")],
        "0200": [("CFD仿真工程师", "人员"), ("CFD前处理工作站", "设备")],
        "0300": [("网格工程师", "人员"), ("CFD前处理工作站", "设备")],
        "0400": [("CFD仿真工程师", "人员")],
        "0500": [("CFD仿真工程师", "人员"), ("高性能计算集群", "设备")],
        "0600": [("CFD仿真工程师", "人员"), ("CFD后处理工作站", "设备")],
        "0700": [("CFD仿真工程师", "人员")],
        "0800": [("质量工程师", "人员")],
    },
}
for _pt_code, _items_map in EXTRA_CENTER_ITEMS.items():
    ITEMS.setdefault(_pt_code, {}).update(_items_map)


def row(
    code: str,
    name: str,
    days: int = 0,
    weight: float = 1,
    dep: str = "",
    critical: bool = False,
    gate: bool = False,
    phase: str = "加工/制作",
    docs: tuple[str, ...] = (),
) -> dict:
    """一行工序（字段与规格的 `I(...)` 一一对应；`phase` 仍是规格的中文，落库时转码）。"""
    return {
        "code": code,
        "name": name,
        "days": days,
        "weight": weight,
        "dep": dep,
        "critical": critical,
        "gate": gate,
        "phase": phase,
        "docs": tuple(docs),
    }


#: 三个内置模板（逐行抄自规格，**不推断**）
TEMPLATES: dict[str, list[dict]] = {
    "clay_full": [
        row("0100", "项目启动与需求确认", 3, critical=True, gate=True, phase="设计/数模"),
        row("0200", "数据接收与数据审查", 4, dep="0100", phase="设计/数模"),
        row("0300", "油泥模型总体方案与分块设计", 5, dep="0200", critical=True, gate=True, phase="设计/数模"),
        row("0400", "骨架与平台制作、验收", 10, dep="0300", critical=True, docs=("work_order",)),
        row("0500", "油泥堆积与粗雕", 12, dep="0400", critical=True),
        row("0600", "外饰精细雕刻", 0, weight=5, dep="0500", critical=True),
        row("0700", "内饰与细节雕刻", 0, weight=3, dep="0500"),
        row("0800", "三坐标/扫描比对与修形", 5, dep="0600,0700", critical=True, docs=("inspection",)),
        row("0900", "表面处理与分色标记", 4, dep="0800"),
        row("1000", "内部与客户评审", 5, dep="0900", critical=True, gate=True, phase="评审/整改"),
        row("1100", "整改与终检", 0, weight=3, dep="1000", critical=True, gate=True, phase="评审/整改"),
        row("1200", "包装发运与交付", 3, dep="1100", critical=True, gate=True, phase="发运", docs=("shipment",)),
    ],
    "showcar_mod": [
        row("0100", "项目启动与需求确认", 2, critical=True, gate=True, phase="设计/数模"),
        row("0200", "数据接收与造型确认", 3, dep="0100", critical=True, phase="设计/数模"),
        row("0300", "改制方案与工艺评审", 4, dep="0200", critical=True, gate=True, phase="设计/数模"),
        row("0400", "车身拆解与骨架改制", 8, dep="0300", critical=True, docs=("work_order",)),
        row("0500", "补形与造型修正", 0, weight=5, dep="0400", critical=True),
        row("0600", "表面处理与喷涂前处理", 5, dep="0500"),
        row("0700", "喷涂与烘烤", 4, dep="0600", critical=True),
        row("0800", "内饰、灯具与展具安装", 0, weight=4, dep="0700"),
        row("0900", "功能通电调试", 3, dep="0800", critical=True, docs=("inspection",)),
        row("1000", "评审与整改", 4, dep="0900", critical=True, gate=True, phase="评审/整改"),
        row("1100", "包装发运与交付", 2, dep="1000", critical=True, gate=True, phase="发运", docs=("shipment",)),
    ],
    "prototype_part": [
        row("0100", "需求与图纸确认", 2, critical=True, gate=True, phase="设计/数模"),
        row("0200", "数模审查与可制造性分析", 3, dep="0100", critical=True, phase="设计/数模"),
        row("0300", "工艺路线与数控编程", 0, weight=2, dep="0200", phase="设计/数模"),
        row("0400", "毛坯与材料准备", 3, dep="0200"),
        row("0500", "CNC 加工", 6, dep="0300,0400", critical=True, docs=("work_order",)),
        row("0600", "后处理与装配", 4, dep="0500", critical=True),
        row("0700", "三坐标检测", 3, dep="0600", critical=True, docs=("inspection",)),
        row("0800", "评审与整改", 3, dep="0700", critical=True, gate=True, phase="评审/整改"),
        row("0900", "交付", 2, dep="0800", critical=True, gate=True, phase="发运", docs=("shipment",)),
    ],
}


def catalog_for(ptype: str, code: str) -> list[dict]:
    """该工序可填报的工种/设备清单（去重、人员在前、设备在后；始终含项目经理/质量工程师）。"""
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for name, cat in [*BASE_PERSON, *ITEMS.get(ptype, {}).get(code, [])]:
        if name in seen:
            continue
        seen.add(name)
        out.append((name, cat))
    out.sort(key=lambda x: 0 if x[1] == "人员" else 1)  # 稳定排序：同类别保持原顺序
    return [{"name": name, "category": CATEGORY_CODES[cat]} for name, cat in out]


TEMPLATES["wt_std"] = [
    row("0100", "试验大纲与方案评审", 2, critical=True, gate=True, phase="设计/数模"),
    row("0200", "试验模型接收与验收", 1, dep="0100", phase="设计/数模"),
    row("0300", "模型安装与风洞工装调试", 2, dep="0200", phase="加工/制作"),
    row("0400", "风洞流场标定与测试系统检查", 1, dep="0300", phase="加工/制作"),
    row("0500", "正式吹风试验与数据采集", 3, dep="0400", critical=True, phase="加工/制作"),
    row("0600", "试验数据初步处理与有效性确认", 2, dep="0500", phase="评审/整改"),
    row("0700", "风洞试验报告编制", 3, dep="0600", critical=True, phase="评审/整改"),
    row("0800", "报告内部校核与审批签章", 2, dep="0700", gate=True, phase="评审/整改"),
    row("0900", "模型撤收与成果交付归档", 1, dep="0800", phase="发运"),
]
TEMPLATES["cfd_std"] = [
    row("0100", "仿真需求与输入数模接收", 1, gate=True, phase="设计/数模"),
    row("0200", "几何清理与计算域准备", 2, dep="0100", phase="设计/数模"),
    row("0300", "网格划分与网格质量检查", 3, dep="0200", critical=True, phase="设计/数模"),
    row("0400", "物理模型与边界条件设置", 1, dep="0300", phase="加工/制作"),
    row("0500", "计算资源调度与求解计算", 4, dep="0400", critical=True, phase="加工/制作"),
    row("0600", "结果后处理与收敛性检查", 2, dep="0500", phase="加工/制作"),
    row("0700", "对标分析与仿真报告编制", 3, dep="0600", critical=True, phase="评审/整改"),
    row("0800", "内部校核评审与成果交付", 1, dep="0700", gate=True, phase="发运"),
]


def template_summary() -> list[dict]:
    """模板清单（code / 名称 / 行数 / 固定工期合计），供测试与文档核对。"""
    return [
        {
            "code": code,
            "name": name,
            "count": len(TEMPLATES.get(code, [])),
            "fixedDays": sum(r["days"] for r in TEMPLATES.get(code, []) if r["days"] > 0),
        }
        for code, name in TYPES.items()
    ]


def import_process_templates(db: Session) -> dict:
    """幂等导入 3 个工艺模板（已存在的模板整模板跳过，不覆盖管理员的调整）。"""
    created, skipped = [], []
    for code, name in TYPES.items():
        if db.scalar(select(ProcessTemplate.id).where(ProcessTemplate.code == code, ProcessTemplate.deleted == 0)):
            skipped.append(code)
            continue
        rows = TEMPLATES[code]
        tpl = ProcessTemplate(
            code=code,
            name=name,
            project_type=code,
            item_count=len(rows),
            fixed_days=sum(r["days"] for r in rows if r["days"] > 0),
            remark="内置标准工艺模板（支持按中心自动拆单与甘特生成）",
            status="enabled",
        )
        db.add(tpl)
        db.flush()
        for seq, r in enumerate(rows, start=1):
            db.add(
                ProcessTemplateItem(
                    template_id=tpl.id,
                    seq=seq,
                    code=r["code"],
                    name=r["name"],
                    days=r["days"],
                    weight=r["weight"],
                    depends_on=r["dep"],
                    is_critical=1 if r["critical"] else 0,
                    gate=1 if r["gate"] else 0,
                    phase=PHASE_CODES[r["phase"]],
                    task_type=TEMPLATE_DEFAULT_ROUTE.get(code, ("", "", ""))[0],
                    biz_block=TEMPLATE_DEFAULT_ROUTE.get(code, ("", "", ""))[1],
                    center=TEMPLATE_DEFAULT_ROUTE.get(code, ("", "", ""))[2],
                    auto_docs=",".join(r["docs"]),
                    work_catalog=json.dumps(catalog_for(code, r["code"]), ensure_ascii=False),
                )
            )
        created.append(code)
    db.flush()
    return {"created": created, "skipped": skipped, "rows": sum(len(TEMPLATES[c]) for c in created)}


__all__ = ["TYPES", "TEMPLATES", "ITEMS", "catalog_for", "template_summary", "import_process_templates"]
