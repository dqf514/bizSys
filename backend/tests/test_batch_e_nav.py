"""导航分区重构（业务分区 + 底部系统管理）。

断言迁移脚本 migrate_nav_zones 幂等修复脏状态：
- 顶层恰好为 工作台 + 业务分区 + 系统管理，无重复无残留
  （0.59.4 起「生产资源」「销售中心」拆空下线：子项并入 业务中心 / 库存与资产）；
- 各分区子项 parent/sort 归一（业务中心 报告→项目→…→财务→销售→排程→采购；
  库存与资产 资源总控→盘点→进出库→资产财务→设备→样品物料→资产运维→计量→产能；
  流程与人事 流程待办居首，0.71.0 起原行政人事 HrSystem 子项并入）；
- 同名重复目录去重、异名同 path 残留归位；
- 连续执行两次结果一致。
"""

import uuid

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.admin.models import Menu, RoleMenu
from scripts.migrate_nav_zones import main as migrate_nav

SUF = uuid.uuid4().hex[:6]

TOP_NAMES = [
    "Workbench",
    "BizSystem",
    # 0.84.0：模型中心上移到业务中心下方（第二位）
    "ModelCenter",
    "StockAsset",
    "FileManagement",
    "Collaboration",
    "OaSystem",
    "VisitorSafety",
    "System",
]


def _tree(client, admin_headers):
    nodes = client.get("/api/v1/admin/menus/tree", headers=admin_headers).json()["data"]
    # 顶层按可见口径过滤（Feedback 是 visible=0 的隐藏权限点目录，不该出现在分区结构里）；
    # 分区 children 保留完整结构（PortalHome/PortalOrders 等门户入口 visible=0 但仍是菜单行）。
    return [n for n in nodes if n.get("visible", 1)]


def _find(nodes, name):
    for n in nodes:
        if n["name"] == name:
            return n
        r = _find(n.get("children") or [], name)
        if r:
            return r
    return None


def _children(node):
    return [c["name"] for c in node["children"]]


@pytest.fixture(scope="module")
def dirty_state():
    """造脏状态：顶层残留（异名同 path）+ 重复 BizSystem 目录 + 错误排序。"""
    db = SessionLocal()
    stray = dup = None
    try:
        stray = Menu(
            name=f"客户管理{SUF}",  # 历史按中文名建的单：name 不稳定、path 相同
            title_key="",
            path="/crm/customers",
            component_key="crm/CustomerList",
            menu_type="menu",
            sort=99,
        )
        dup = Menu(name="BizSystem", title_key="menu.bizCenter", menu_type="dir", sort=99)
        db.add_all([stray, dup])
        db.flush()
        db.add(RoleMenu(role_id=1, menu_id=dup.id))
        db.commit()
        yield {"stray_id": stray.id, "dup_id": dup.id}
    finally:
        # 兜底清理（迁移正常时已软删/解绑，这里硬删保证测试库干净）
        for mid in [stray and stray.id, dup and dup.id]:
            if mid:
                db.query(RoleMenu).filter(RoleMenu.menu_id == mid).delete()
                db.query(Menu).filter(Menu.id == mid).delete()
        db.commit()
        db.close()


def test_zone_structure_and_dirty_repair(client, admin_headers, dirty_state):
    migrate_nav()
    tree = _tree(client, admin_headers)

    # 顶层：工作台 + 七个业务分区 + 系统管理；无重复、无业务残留
    top_names = [n["name"] for n in tree]
    assert top_names == TOP_NAMES, top_names

    # 业务中心：0.72.0 起按业务流程分组（客户与交易 / 项目管控 / 生产交付）+ 财务管理 + 采购管理；
    # 分组目录是纯导航容器（子菜单 name/path/权限码全部未动，menu_tree_for_user 自动补齐祖先目录）。
    # 历史：0.34.0 并入项目报价/费率卡/工艺模板，0.35.0 并入评审/成本归集/结项，
    # 0.59.4 并入原销售中心三页（报价/报价模板/营收分析）与原生产资源的排程甘特/采购管理。
    biz = _find(tree, "BizSystem")
    assert _children(biz) == [
        "BizDeals",
        "BizDelivery",
        "Finance",
        "Procurement",
    ]
    assert _children(_find(tree, "BizDeals")) == [
        "Customers",
        "Quotations",
        "QuoteTemplates",
        "Contracts",
        "SalesRevenue",
    ]
    assert _children(_find(tree, "BizProjects")) == [
        "Projects",
        "ProjectQuotes",
        "RateCards",
        "ProcessTemplates",
        "ProjectReviews",
        "CostLedger",
        "ProjectClosures",
    ]
    assert _children(_find(tree, "BizDelivery")) == ["Tasks", "Reports", "ProductionSchedules"]
    finance = _find(tree, "Finance")
    assert _children(finance) == ["FinanceSettlements", "FinanceInvoices", "FinancePayments"]

    # 0.59.4（FB202612160015/0016）：「生产资源」「销售中心」分区拆空下线 ——
    # 设备/样品与物料/资产运维/计量与校准/产能看板并入库存与资产；
    # 排程甘特/采购管理与销售三页并入业务中心（上方断言）。
    assert _find(tree, "Resources") is None, "生产资源分区应已下线"
    assert _find(tree, "SalesSystem") is None, "销售中心分区应已下线"

    # 库存与资产：进出库管理 + 资产财务 + 0.59.4 并入的生产资源五组
    stock = _find(tree, "StockAsset")
    assert _children(stock) == [
        "ResourceConsole",
        "ResourceChecks",
        "StockManagement",
        "AssetFinance",
        "Equipment",
        "AssetsSamples",
        "AssetMaint",
        "Metrology",
        "ProductionCapacity",
    ]
    assert _children(_find(tree, "AssetMaint")) == [
        "MaintOrders",
        "Fixtures",
        "SoftwareLicenses",
        "PlateLogs",
        "TurntableJobs",
    ]
    assert _children(_find(tree, "Metrology")) == [
        "MetrologyInstruments",
        "MetrologyPlans",
        "Calibrations",
        "MetrologyAlerts",
        "MetrologyAgencies",
        "MetrologyStrong",
        "MetrologyChecks",
        "MetrologyUncertainty",
        "MetrologyCrm",
        "MetrologyTrace",
        "MetrologyDetection",
        "MetrologyImpact",
        "MetrologyLifecycle",
    ]
    samples_dir = _find(tree, "AssetsSamples")
    # 「物料台账」（Materials）已下线：与库存物料（InventoryItems）是同一张表的两个页面，
    # 已合并为库存物料页的「基础档案 / 预警分析」视图（见 init_data.py::REMOVED_MENUS）
    assert _children(samples_dir) == ["Samples", "Bom"]
    assert _find(tree, "Samples")["parentId"] == samples_dir["id"]
    assert _children(_find(tree, "StockManagement")) == [
        "PurchaseOrders",
        "Receipts",
        "Warehouses",
        "InventoryItems",
        "StockLedger",
        "MaterialRequisition",
        "StockCounts",
        "Prototypes",
        "PrototypeLoans",
    ]
    assert _children(_find(tree, "AssetFinance")) == ["FixedAssets", "Disposals", "ToolLoans"]

    # 经营与协同 / 流程与人事（0.71.0 合并）
    # 0.38.0：门户「我的项目 / 项目进度 / 里程碑 / 发运」四个菜单行在 HIDDEN_MENUS
    # （visible=0，只承载权限点；门户权限走 partner_user.perm_scope）
    assert _children(_find(tree, "Collaboration")) == [
        "PortalHome",
        "PortalOrders",
        "PortalMcProjects",
        "PortalMcProjectDetail",
        "PortalMcMilestones",
        "PortalMcShipments",
        "EntrustList",
        "CustomerAccounts",
        "PartnerStaff",
        "KnowledgeBase",
    ]
    # 0.100.0 文件管理独立顶层分区：文件中心 / 权限管理 / 外部分享 / 文件设置；原 KnowledgeDocs 子目录迁空下线
    assert _children(_find(tree, "FileManagement")) == [
        "KnowledgeDocuments",
        "FilePermissions",
        "KnowledgeLinks",
        "KnowledgeSettings",
    ]
    assert _find(tree, "KnowledgeDocs") is None
    # 流程与人事（0.71.0）：原「行政人事 HrSystem」目录迁空下线，7 个子项并入 OaSystem。
    # 排序：待办优先 → 申请链（发起 → 跟踪 → 专项）→ 消息；人事段：工时 → 档案与事务 → 组织主数据 → 合规。
    # B9-C3：人员授权台账；B10-1：组织架构 / 岗位 / 人事事务。
    oa = _find(tree, "OaSystem")
    assert _children(oa) == [
        "ApprovalCenter",
        "OaApply",
        "OaMy",
        "WorkApply",
        "Messages",
        "TimesheetFill",
        "TimesheetStats",
        "Staff",
        "HrEmployment",
        "HrOrg",
        "HrPosition",
        "Authorizations",
        "TrainingCourses",
        "TrainingRecords",
        "LearningGarden",
    ]
    approval = _find(tree, "ApprovalCenter")
    assert approval["visible"] == 1 and approval["parentId"] == oa["id"]
    # HrSystem 目录已下线（不再出现在顶层结构里）
    assert _find(tree, "HrSystem") is None

    # 访客与安全 / 系统管理
    assert _children(_find(tree, "VisitorSafety")) == [
        "Visits",
        "VisitorGuard",
        "VisitorZones",
        "VisitorNda",
        "VisitorCredentials",
        "VipPasses",
        "FreightRegisters",
        "VisitorBlacklist",
        "VisitorAuditLogs",
        "VisitorHandovers",
        "VisitorAlerts",
        "SafetyInspections",
    ]
    # 系统管理（0.42.0 结构治理）：21 页从 5 组收敛为 3 组 + AI 中心。
    # SysOps / OaAdmin 已迁空并下线（RETIRE_ONLY_IF_EMPTY 保证不会连坐软删页面）。
    assert _children(_find(tree, "System")) == ["SysOrg", "SysData", "SysAudit", "AiCenter"]
    assert _children(_find(tree, "SysOrg")) == ["Users", "ApiKeys", "Roles", "Depts", "Menus"]
    assert _children(_find(tree, "SysData")) == [
        "Dicts",
        "NumberRules",
        "FlowDefs",
        "FlowPackageList",
        "Settings",
        "Automation",
        "EmailLogin",
        "UploadSettings",  # 0.58.0 全站上传设置中心（3b1b3d2 新增；导航断言同步）
    ]
    assert _children(_find(tree, "SysAudit")) == [
        "AuditLogs",
        "RecycleBin",
        "Maintenance",
        "Changelog",
        "OaFlowStats",
        "OaFlowHandle",
    ]

    # 模型中心（0.36.0）：数模资产与 CAM（3 叶子）+ MES 执行（8 叶子）
    # 0.37.0：追加质量体系（6 叶子）；0.38.0：追加 EHS（6 叶子）/ 交付发运（1 叶子）/ 系统集成（2 叶子）
    # 0.39.0：追加平台能力（BI / 看板 / 数据质量，5 叶子）
    mc = _find(tree, "ModelCenter")
    assert _children(mc) == [
        # 0.51.0 项目中心（项目是主干，排在最前）
        "McProject",
        # 0.101.0：项目管控（原业务中心分组）迁入模型中心紧随项目中心
        "BizProjects",
        # 0.59.5（FB202612150006 #6）：原 McDigitalAsset 拆为 数模管控 / CAM 刀路，
        # 扫描比对并入 McQuality
        "McModelFiles",
        "McCamToolpath",
        "McMes",
        "McChange",
        "McQuality",
        "McEhs",
        "McDelivery",
        "McIntegration",
        "McAnalytics",
    ]
    assert _children(_find(tree, "McProject")) == ["McProjects", "McWorkspace", "McOpsBoard", "McAtlas"]
    assert _find(tree, "McDigitalAsset") is None, "数模与刀路目录应已拆空下线"
    assert _children(_find(tree, "McModelFiles")) == ["AssetFiles"]
    assert _children(_find(tree, "McCamToolpath")) == ["CamToolpaths"]
    assert _children(_find(tree, "McMes")) == [
        "ClayBatches",
        "ClayMaterials",
        "WorkOrders",
        "AmJobs",
        "CoatJobs",
        "Kittings",
        "Outsourcings",
    ]
    # 0.42.0：工程变更从「MES 执行」独立成组（单页目录，权限码与路径不动）
    assert _children(_find(tree, "McChange")) == ["ChangeRequests"]
    assert _children(_find(tree, "McQuality")) == [
        "Inspections",
        "ControlledDocs",
        "Nonconformities",
        "Capas",
        "InternalAudits",
        "ScanChecks",  # 0.59.5 自「数模与刀路」并入（质量证据链）
        "QualityKpis",
    ]
    assert _children(_find(tree, "McEhs")) == [
        "EnvRecords",
        "OvenRecords",
        "Chemicals",
        "WasteRecords",
        "EnergyRecords",
        "DestroyRecords",
    ]
    assert _children(_find(tree, "McDelivery")) == ["Shipments"]
    assert _children(_find(tree, "McIntegration")) == ["IntgLinks", "IntgJobs"]
    assert _children(_find(tree, "McAnalytics")) == [
        "BiSummary",
        "LifecycleView",
        "QualityView",
        "ResourceCostView",
        "QcCenter",
    ]

    # 脏状态修复：异名同 path 残留被改名归位（path 相同只会留一个 Customers）
    db = SessionLocal()
    try:
        stray = db.get(Menu, dirty_state["stray_id"])
        assert stray.deleted == 1  # 目标 Customers 已存在 → 同 path 残留软删
        dup = db.get(Menu, dirty_state["dup_id"])
        assert dup.deleted == 1  # 重复目录软删
        assert not db.scalars(select(RoleMenu).where(RoleMenu.menu_id == dup.id)).all()
        customers = db.scalars(
            select(Menu).where(Menu.deleted == 0, Menu.path == "/crm/customers")
        ).all()
        assert len(customers) == 1 and customers[0].name == "Customers"
    finally:
        db.close()

    # 幂等：再跑一次，结构不变
    migrate_nav()
    tree2 = _tree(client, admin_headers)
    assert [n["name"] for n in tree2] == top_names


def test_nav_me_tree(client, admin_headers, dirty_state):
    """/auth/me 导航树：只有可见项、无重复顶层。"""
    migrate_nav()
    me = client.get("/api/v1/auth/me", headers=admin_headers).json()["data"]
    nav_names = [n["name"] for n in me["menus"]]
    assert nav_names == TOP_NAMES, nav_names
    assert len(nav_names) == len(set(nav_names))
    assert "/approval" in me["allMenuPaths"]
