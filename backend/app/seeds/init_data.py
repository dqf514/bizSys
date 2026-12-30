"""幂等种子：超管/角色/菜单树/字典/编号规则/部门。

用法：uv run python -m app.seeds.init_data
"""

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.admin.models import (
    Dept,
    DictItem,
    DictType,
    Menu,
    NumberRule,
    Role,
    RoleMenu,
    UserRole,
)
from app.modules.approval.graph import build_process_graph, dumps_graph
from app.modules.approval.models import ApprovalDefinition, ApprovalNode
from app.modules.auth.models import User
from app.modules.hr.constants import (
    DEPT_TYPE_CN,
    DEPT_TYPE_EN,
    DEPT_TYPES,
    EDUCATION_CN,
    EDUCATION_EN,
    EDUCATIONS,
    EMPLOY_TYPE_CN,
    EMPLOY_TYPE_EN,
    EMPLOY_TYPES,
    KEY_ROLE_CN,
    KEY_ROLE_EN,
    KEY_ROLES,
    POSITION_TYPE_CN,
    POSITION_TYPE_EN,
    POSITION_TYPES,
)
from app.modules.hr.models import HrAuthorization, HrAuthorizationEvent
from app.modules.integration.models import IntgLink
from app.services.numbering import next_no

# (title_key, name, path, component_key, icon, permission, children)
# children 中 permission 为空串表示纯目录
# 入口并入他页、仅作权限载体的隐藏菜单（种子里强制 visible=0）
# PortalHome / PortalOrders：**外部门户**入口 —— 门户是与内网隔离的第二套外壳
#   （独立认证 partner_user / typ=portal_access），内网人员点进去只会跳到门户登录页，
#   体验很差。内网导航不再展示这两个入口，门户用户仍可凭链接直接访问 /portal。
HIDDEN_MENUS = {
    "PortalHome",
    "PortalOrders",
    "Feedback",
    # 模型中心 0.38.0：门户项目进度四页（/portal/mc/*）—— 门户 shell 内的页面，
    # 内网导航不展示；门户权限走 `partner_user.perm_scope`（`project`），菜单行只承载权限点。
    "PortalMcProjects",
    "PortalMcProjectDetail",
    "PortalMcMilestones",
    "PortalMcShipments",
}
# Feedback（B13 用户反馈 BBS）：**导航入口在前端硬编码**（左下角固定按钮 + extraRoutes），
# 菜单树里只留一个隐藏目录承载 4 个开发者权限点 —— 隐藏菜单不产生前端路由，权限点照常生效。

# B12 文档中心改微盘式：分类管理 / 空间管理**不再作为独立导航入口**，
# 相关能力并入「文档中心」页面（左栏「分类」页签 + 页面内管理抽屉）。
# Materials（物料台账）：与「库存物料」InventoryItems 是**同一张表** `/asset/items` 的两个页面、
# 两套权限码（asset:material:* / asset:item:*）。已合并为库存物料页的
# 「基础档案 / 预警分析」两个视图，权限码统一收口到 asset:item:*。
# 种子只增不删，这里显式登记「已下线的菜单」：运行种子时把这些菜单逻辑删除，
# 并把它们的角色授权**改挂**到承载同一权限码的新按钮上（避免角色丢权限）；
# 权限码已整体退役的（Materials / OaStats）授权行直接物理删除，业务角色仍按前缀拿到 asset:item:*。
# OaStats（OA 统计看板）：与「OA 流程统计」OaFlowStats 读的是**同一份聚合**（oa/service.py::stats），
# 只差 `with_backlog`；用户侧那个页面没有任何角色被授权（oa:stats:view 只对超管可见），
# 已合并为系统管理里的单一看板（/admin/oa/stats，权限 oa:admin:stats）。
# OaRelated（OA 与我相关）：与流程中心 `/approval` 读的是**同一组审批待办**（只是固定 biz_type=oa），
# 已合并为流程中心的「业务类型」筛选（深链 /approval?bizType=oa），权限码 oa:related 退役。
# PartnerAccounts（合作方账号）：与「客户自助账号」CustomerAccounts 是**同一张 partner_user 表的两个列表入口**，
# 已合并为门户账号单页（/crm/accounts，视图切换 客户账号 / 供应商账号）；列表端点统一走 GET /crm/accounts
# （accountType），procurement:partner:* 权限码改挂到 CustomerAccounts 的按钮子项（pa2-*）。
# SysOps（系统与审计）/ OaAdmin（OA 管理）：0.42.0 结构治理里被**拆空**的两个目录 ——
# 页面分别迁到 SysOrg（菜单管理）/ SysData（系统设置·流程与事件开关·邮箱登录·知识中心设置）/
# SysAudit（审计日志·回收站·数据维护·变更日志·OA 流程统计与处理）。**目录必须先迁空再下线**
# （见 RETIRE_ONLY_IF_EMPTY 与 scripts/migrate_nav_zones.py），否则子页面会被连坐软删、
# 角色授权被物理删除。
# HrSystem（行政人事）：0.71.0 与「流程与办公」（OaSystem）合并为「流程与人事」——
# 7 个子项并入 OaSystem 后目录迁空下线（同样先迁空再下线）。
REMOVED_MENUS = {
    "Resources",
    "SalesSystem",
    "McDigitalAsset",
    "KnowledgeCategories",
    "KnowledgeSpaces",
    "KnowledgeDocs",
    "Materials",
    "OaStats",
    "OaRelated",
    "PartnerAccounts",
    "SysOps",
    "OaAdmin",
    "HrSystem",
}

#: 这些菜单**必须先迁空子页面**才能下线 —— 还有非按钮子菜单时直接跳过（只打印警告），
#: 绝不连坐软删页面 / 物理删除角色授权。存量库必须先跑 `scripts/migrate_nav_zones.py`
#: （种子 → reparent → 再种子），单跑 `init_data` 只会跳过、不会破坏。
RETIRE_ONLY_IF_EMPTY = {
    "SysOps", "OaAdmin", "Resources", "SalesSystem", "McDigitalAsset", "HrSystem", "KnowledgeDocs"
}

MENU_TREE = [    (
        "menu.workbench",
        "Workbench",
        "/workbench",
        "workbench/Dashboard",
        "Odometer",
        "workbench:view",
        [
            (None, "ops-item-assign", "", "", "", "ops:item:assign", []),
            (None, "ops-item-view-all", "", "", "", "ops:item:viewAll", []),
        ],
    ),
    # 业务中心：0.72.0 起按业务流程分组 ——
    # 客户与交易（往来单位/报价/报价模板/合同/营收分析）→ 生产交付（任务/报告/排程甘特）→ 财务管理 → 采购管理。
    # 0.101.0：项目管控（BizProjects 分组）整体迁入模型中心，紧随「项目中心」之后。
    # 分组目录是纯导航容器（permission 为空；menu_tree_for_user 自动补齐祖先目录，无需重新授权）；
    # 子菜单 name / path / 权限码全部未动。财务分组按业务顺序：结算→开票→到账。
    (
        "menu.bizCenter",
        "BizSystem",
        "",
        "",
        "Suitcase",
        "",
        [
            (
                "menu.bizDeals",
                "BizDeals",
                "",
                "",
                "Sell",
                "",
                [
                (
                    "menu.customer",
                    "Customers",
                    "/crm/customers",
                    "crm/CustomerList",
                    "User",
                    "crm:customer:list",
                    [
                        (None, "customer-create", "", "", "", "crm:customer:create", []),
                        (None, "customer-edit", "", "", "", "crm:customer:edit", []),
                        (None, "customer-delete", "", "", "", "crm:customer:delete", []),
                        (None, "customer-export", "", "", "", "crm:customer:list:export", []),
                        (None, "customer-import", "", "", "", "crm:customer:import", []),
                    ],
                ),
                # —— 0.59.4 导航调整（FB202612160016 #34）：原「销售中心」并入业务中心 ——
                (
                    "menu.quotations",
                    "Quotations",
                    "/sales/quotations",
                    "sales/QuotationList",
                    "Tickets",
                    "sales:quote:list",
                    [
                        (None, "quote-create", "", "", "", "sales:quote:create", []),
                        (None, "quote-edit", "", "", "", "sales:quote:edit", []),
                        (None, "quote-submit", "", "", "", "sales:quote:submit", []),
                        (None, "quote-send", "", "", "", "sales:quote:send", []),
                        (None, "quote-feedback", "", "", "", "sales:quote:feedback", []),
                        (None, "quote-to-contract", "", "", "", "sales:quote:to-contract", []),
                        (None, "quote-export", "", "", "", "sales:quote:list:export", []),
                    ],
                ),
                (
                    "menu.quoteTemplates",
                    "QuoteTemplates",
                    "/sales/templates",
                    "sales/QuoteTemplateList",
                    "Collection",
                    "sales:template:list",
                    [
                        (None, "template-create", "", "", "", "sales:template:create", []),
                        (None, "template-edit", "", "", "", "sales:template:edit", []),
                        (None, "template-publish", "", "", "", "sales:template:publish", []),
                    ],
                ),
                (
                    "menu.contract",
                    "Contracts",
                    "/contract/contracts",
                    "contract/ContractList",
                    "Document",
                    "contract:list",
                    [
                        (None, "contract-create", "", "", "", "contract:create", []),
                        (None, "contract-edit", "", "", "", "contract:edit", []),
                        (None, "contract-submit", "", "", "", "contract:submit", []),
                        (None, "contract-delete", "", "", "", "contract:delete", []),
                        (None, "contract-export", "", "", "", "contract:list:export", []),
                    ],
                ),
                (
                    "menu.revenue",
                    "SalesRevenue",
                    "/sales/revenue",
                    "sales/RevenueBoard",
                    "TrendCharts",
                    "sales:revenue:view",
                    [],
                ),
                ],
            ),
            (
                "menu.bizDelivery",
                "BizDelivery",
                "",
                "",
                "Box",
                "",
                [
                (
                    "menu.task",
                    "Tasks",
                    "/task/tasks",
                    "task/TaskList",
                    "List",
                    "task:list",
                    [
                        (None, "task-create", "", "", "", "task:create", []),
                        (None, "task-edit", "", "", "", "task:edit", []),
                        (None, "task-assign", "", "", "", "task:assign", []),
                        (None, "task-submit", "", "", "", "task:submit", []),
                        (None, "task-export", "", "", "", "task:list:export", []),
                        # 工序流转 / 七维分配 / 全过程追溯（B5）
                        (None, "task-process-edit", "", "", "", "task:process:edit", []),
                        (None, "task-assignment-edit", "", "", "", "task:assignment:edit", []),
                        (None, "task-trace-edit", "", "", "", "task:trace:edit", []),
                        # 角色分组可见性（B5 CSV 21）：授予后仅见本组任务
                        (None, "task-group-sim", "", "", "", "task:group:sim", []),
                        (None, "task-group-model", "", "", "", "task:group:model", []),
                        (None, "task-group-test", "", "", "", "task:group:test", []),
                        (None, "task-group-outsource", "", "", "", "task:group:outsource", []),
                        (None, "task-subcontract-edit", "", "", "", "task:subcontract:edit", []),
                        (None, "task-subcontract-consent", "", "", "", "task:subcontract:consent", []),
                    ],
                ),
                (
                    "menu.report",
                    "Reports",
                    "/report/reports",
                    "report/ReportList",
                    "Document",
                    "report:list",
                    [
                        (None, "report-create", "", "", "", "report:create", []),
                        (None, "report-submit", "", "", "", "report:submit", []),
                        (None, "report-seal", "", "", "", "report:seal", []),
                        (None, "report-seal-apply", "", "", "", "report:seal:apply", []),
                        (None, "report-export", "", "", "", "report:export", []),
                    ],
                ),
                # —— 0.59.4 导航调整（FB202612160015 #33）：原「生产资源」排程/采购移入业务中心 ——
                (
                    "menu.schedule",
                    "ProductionSchedules",
                    "/production/schedule",
                    "production/ScheduleBoard",
                    "Calendar",
                    "production:schedule:list",
                    [
                        (None, "ps-create", "", "", "", "production:schedule:create", []),
                        (None, "ps-edit", "", "", "", "production:schedule:edit", []),
                        (None, "ps-delete", "", "", "", "production:schedule:delete", []),
                        (None, "ps-auto", "", "", "", "production:schedule:auto", []),
                        (None, "ps-publish", "", "", "", "production:schedule:publish", []),
                        (None, "ps-export", "", "", "", "production:schedule:list:export", []),
                    ],
                ),
                ],
            ),
            (
                "menu.finance",
                "Finance",
                "",
                "",
                "Money",
                "",
                [
                    (
                        "menu.financeSettlement",
                        "FinanceSettlements",
                        "/finance/settlements",
                        "finance/SettlementList",
                        "Tickets",
                        "finance:settlement:list",
                        [
                            (None, "settlement-create", "", "", "", "finance:settlement:create", []),
                            (None, "settlement-export", "", "", "", "finance:settlement:export", []),
                            (None, "settlement-confirm", "", "", "", "finance:settlement:confirm", []),
                            (None, "settlement-adjust", "", "", "", "finance:settlement:adjust", []),
                            (None, "invoice-apply", "", "", "", "finance:invoice:apply", []),
                            (None, "invoice-edit", "", "", "", "finance:invoice:edit", []),
                        ],
                    ),
                    (
                        "menu.financeInvoice",
                        "FinanceInvoices",
                        "/finance/invoices",
                        "finance/InvoiceList",
                        "Postcard",
                        "finance:invoice:list",
                        [
                            (None, "invoice-export", "", "", "", "finance:invoice:export", []),
                        ],
                    ),
                    (
                        "menu.financePayment",
                        "FinancePayments",
                        "/finance/payments",
                        "finance/PaymentList",
                        "Wallet",
                        "finance:payment:list",
                        [
                            (None, "payment-create", "", "", "", "finance:payment:create", []),
                            (None, "payment-submit", "", "", "", "finance:payment:submit", []),
                            (None, "payment-export", "", "", "", "finance:payment:export", []),
                        ],
                    ),
                ],
            ),
            # 采购管理：申请 →(审批)→ 合同 →(会签)→ 出入库
            (
                "menu.procurement",
                "Procurement",
                "",
                "",
                "ShoppingCart",
                "",
                [
                    (
                        "menu.purchaseRequest",
                        "PurchaseRequests",
                        "/procurement/requests",
                        "procurement/PurchaseRequestList",
                        "ShoppingCart",
                        "procurement:request:list",
                        [
                            (None, "pr-create", "", "", "", "procurement:request:create", []),
                            (None, "pr-edit", "", "", "", "procurement:request:edit", []),
                            (None, "pr-submit", "", "", "", "procurement:request:submit", []),
                            (None, "pr-delete", "", "", "", "procurement:request:delete", []),
                            (None, "pr-export", "", "", "", "procurement:request:list:export", []),
                        ],
                    ),
                    (
                        "menu.purchaseContract",
                        "PurchaseContracts",
                        "/procurement/contracts",
                        "procurement/PurchaseContractList",
                        "Document",
                        "procurement:contract:list",
                        [
                            (None, "pc-create", "", "", "", "procurement:contract:create", []),
                            (None, "pc-edit", "", "", "", "procurement:contract:edit", []),
                            (None, "pc-submit", "", "", "", "procurement:contract:submit", []),
                            (None, "pc-delete", "", "", "", "procurement:contract:delete", []),
                            (None, "pc-export", "", "", "", "procurement:contract:list:export", []),
                        ],
                    ),
                    (
                        "menu.stockOrder",
                        "StockOrders",
                        "/procurement/stock",
                        "procurement/StockOrderList",
                        "Box",
                        "procurement:stock:list",
                        [
                            (None, "so-create", "", "", "", "procurement:stock:create", []),
                            (None, "so-edit", "", "", "", "procurement:stock:edit", []),
                            (None, "so-confirm", "", "", "", "procurement:stock:confirm", []),
                            (None, "so-delete", "", "", "", "procurement:stock:delete", []),
                            (None, "so-export", "", "", "", "procurement:stock:list:export", []),
                        ],
                    ),
                    (
                        "menu.tender",
                        "Tenders",
                        "/procurement/tenders",
                        "procurement/TenderList",
                        "Flag",
                        "procurement:tender:list",
                        [
                            (None, "td-create", "", "", "", "procurement:tender:create", []),
                            (None, "td-edit", "", "", "", "procurement:tender:edit", []),
                            (None, "td-delete", "", "", "", "procurement:tender:delete", []),
                            (None, "td-publish", "", "", "", "procurement:tender:publish", []),
                            (None, "td-terminate", "", "", "", "procurement:tender:terminate", []),
                            (None, "td-review", "", "", "", "procurement:tender:review", []),
                            (None, "td-evaluate", "", "", "", "procurement:tender:evaluate", []),
                            (None, "td-award", "", "", "", "procurement:tender:award", []),
                            (None, "td-export", "", "", "", "procurement:tender:list:export", []),
                        ],
                    ),
                    (
                        "menu.supplierAudits",
                        "SupplierAudits",
                        "/procurement/supplier-audits",
                        "crm/SupplierAuditList",
                        "CircleCheck",
                        "crm:supplierAudit:list",
                        [
                            (None, "supplier-audit-create", "", "", "", "crm:supplierAudit:create", []),
                            (None, "supplier-audit-edit", "", "", "", "crm:supplierAudit:edit", []),
                            (None, "supplier-audit-submit", "", "", "", "crm:supplierAudit:submit", []),
                            (None, "supplier-audit-ncr", "", "", "", "crm:supplierAudit:ncr", []),
                        ],
                    ),
                    (
                        "menu.supplierCerts",
                        "SupplierCerts",
                        "/procurement/supplier-certs",
                        "crm/SupplierCertList",
                        "Stamp",
                        "crm:supplierCert:list",
                        [
                            (None, "supplier-cert-create", "", "", "", "crm:supplierCert:create", []),
                            (None, "supplier-cert-edit", "", "", "", "crm:supplierCert:edit", []),
                            (None, "supplier-cert-delete", "", "", "", "crm:supplierCert:delete", []),
                            (None, "supplier-cert-status", "", "", "", "crm:supplierCert:status", []),
                            (None, "supplier-cert-snapshot", "", "", "", "crm:supplierCert:snapshot", []),
                            (None, "supplier-cert-scorecard", "", "", "", "crm:supplierCert:scorecard", []),
                        ],
                    ),
                ],
            ),
        ],
    ),
    # —— 模型中心（0.36.0）：数模资产与 CAM + MES 执行 ——
    # 顶层新建一个业务分区；两个二级目录 + 11 个叶子。
    # **权限码一菜单一归属**：每个叶子挂 6 个基础码（list/create/edit/delete/export/transition），
    # 再按 `flows.py` 里每条边的 `perm` 逐个补按钮 —— 漏登记的边权限会让 TransitionBar 全置灰。
    (
        "menu.modelCenter",
        "ModelCenter",
        "",
        "",
        "Brush",
        "",
        [
            # 0.51.0 项目中心：塑车云脑用户最看重的「项目工作台 / WBS 甘特 / 运营看板」入口，
            # 放在模型中心第一位（项目是主干，其它模块的数据都挂在项目与工序上）。
            # 数据仍是同一份 prj_*（业务中心「项目」页保留不动），这里只是换了入口与呈现。
            (
                "menu.mcProject",
                "McProject",
                "",
                "",
                "Files",
                "",
                [
                    (
                        "menu.mcProjects",
                        "McProjects",
                        "/modelcenter/projects",
                        "project/McProjectList",
                        "List",
                        "project:center:list",
                        [],
                    ),
                    (
                        "menu.mcWorkspace",
                        "McWorkspace",
                        "/modelcenter/workspace",
                        "project/McProjectWorkspace",
                        "Monitor",
                        "project:center:workspace",
                        [],
                    ),
                    (
                        "menu.mcOpsBoard",
                        "McOpsBoard",
                        "/modelcenter/ops-board",
                        "project/McOpsBoard",
                        "DataAnalysis",
                        "project:center:board",
                        [],
                    ),
                    (
                        "menu.mcAtlas",
                        "McAtlas",
                        "/modelcenter/atlas",
                        "project/McAtlas",
                        "Grid",
                        "project:center:atlas",
                        [],
                    ),
                ],
            ),
            # 0.101.0：项目管控（原业务中心分组，菜单 name / path / 权限码不变）迁入模型中心紧随项目中心。
            (
                "menu.bizProjects",
                "BizProjects",
                "",
                "",
                "FolderOpened",
                "",
                [
                (
                    "menu.project",
                    "Projects",
                    "/projects",
                    "project/ProjectList",
                    "Files",
                    "project:list",
                    [
                        (None, "project-create", "", "", "", "project:create", []),
                        (None, "project-submit", "", "", "", "project:submit", []),
                        (None, "project-edit", "", "", "", "project:edit", []),
                        (None, "project-delete", "", "", "", "project:delete", []),
                        (None, "project-export", "", "", "", "project:list:export", []),
                        # 模型中心（0.35.0）：WBS 进度录入（甘特行进度日志）
                        (None, "project-progress-edit", "", "", "", "project:progress:edit", []),
                    ],
                ),
                # —— 模型中心（0.34.0）：项目报价 / 费率卡 / 工艺模板 ——
                # 0.72.0 起与「项目管理」同挂「项目管控」（BizProjects）分组目录下；Projects 仍是
                # leaf 菜单（未改成 dir），角色 `sys_role_menu` 授权指向的行不变 —— 分组目录只是
                # 导航容器（permission 为空），`menu_tree_for_user` 自动补齐祖先目录，无需重新授权。
                (
                    "menu.projectQuote",
                    "ProjectQuotes",
                    "/project/quotes",
                    "project/QuoteList",
                    "Tickets",
                    "project:quote:list",
                    [
                        (None, "project-quote-create", "", "", "", "project:quote:create", []),
                        (None, "project-quote-edit", "", "", "", "project:quote:edit", []),
                        (None, "project-quote-delete", "", "", "", "project:quote:delete", []),
                        (None, "project-quote-export", "", "", "", "project:quote:export", []),
                        (None, "project-quote-transition", "", "", "", "project:quote:transition", []),
                        (None, "project-quote-submit", "", "", "", "project:quote:submit", []),
                        (None, "project-quote-approve", "", "", "", "project:quote:approve", []),
                        (None, "project-quote-void", "", "", "", "project:quote:void", []),
                    ],
                ),
                (
                    "menu.rateCard",
                    "RateCards",
                    "/project/rate-cards",
                    "project/RateCardList",
                    "Money",
                    "project:rateCard:list",
                    [
                        (None, "rate-card-edit", "", "", "", "project:rateCard:edit", []),
                    ],
                ),
                (
                    "menu.processTemplate",
                    "ProcessTemplates",
                    "/project/templates",
                    "project/TemplateList",
                    "List",
                    "project:template:list",
                    [
                        # 模型中心（0.35.0）：套用模板到项目 / 触发 WBS 自动单据
                        (None, "project-template-apply", "", "", "", "project:template:apply", []),
                        (None, "project-template-autodoc", "", "", "", "project:template:autodoc", []),
                        (None, "project-template-create", "", "", "", "project:template:create", []),
                        (None, "project-template-edit", "", "", "", "project:template:edit", []),
                        (None, "project-template-delete", "", "", "", "project:template:delete", []),
                    ],
                ),
                # —— 模型中心（0.35.0）：评审 / 成本归集 / 结项 ——
                (
                    "menu.projectReview",
                    "ProjectReviews",
                    "/project/reviews",
                    "project/ReviewList",
                    "ChatDotRound",
                    "project:review:list",
                    [
                        (None, "project-review-create", "", "", "", "project:review:create", []),
                        (None, "project-review-edit", "", "", "", "project:review:edit", []),
                        (None, "project-review-delete", "", "", "", "project:review:delete", []),
                        (None, "project-review-close", "", "", "", "project:review:close", []),
                        (None, "project-review-transition", "", "", "", "project:review:transition", []),
                        (None, "project-review-item-create", "", "", "", "project:reviewItem:create", []),
                        (None, "project-review-item-edit", "", "", "", "project:reviewItem:edit", []),
                        (None, "project-review-item-delete", "", "", "", "project:reviewItem:delete", []),
                        (None, "project-review-item-close", "", "", "", "project:reviewItem:close", []),
                    ],
                ),
                (
                    "menu.costLedger",
                    "CostLedger",
                    "/project/costs",
                    "project/CostLedgerList",
                    "Coin",
                    "project:cost:list",
                    [
                        (None, "project-cost-create", "", "", "", "project:cost:create", []),
                        (None, "project-cost-edit", "", "", "", "project:cost:edit", []),
                        (None, "project-cost-delete", "", "", "", "project:cost:delete", []),
                        (None, "project-cost-export", "", "", "", "project:cost:export", []),
                        # 0.39.0：模型中心成本看板的「重算」按钮（POST /modelcenter/bi/cost/recalc）
                        (None, "project-cost-recalc", "", "", "", "project:cost:recalc", []),
                    ],
                ),
                (
                    "menu.projectClosure",
                    "ProjectClosures",
                    "/project/closures",
                    "project/ClosureList",
                    "Stamp",
                    "project:closure:list",
                    [
                        (None, "project-closure-create", "", "", "", "project:closure:create", []),
                        (None, "project-closure-edit", "", "", "", "project:closure:edit", []),
                        (None, "project-closure-delete", "", "", "", "project:closure:delete", []),
                        (None, "project-closure-submit", "", "", "", "project:closure:submit", []),
                        (None, "project-closure-approve", "", "", "", "project:closure:approve", []),
                        (None, "project-closure-transition", "", "", "", "project:closure:transition", []),
                    ],
                ),
                ],
            ),
            # —— 0.59.5 导航拆分（FB202612150006 #6，规格书《数模与刀路管控》v1.1 边界）——
            # 原「数模与刀路」（McDigitalAsset）拆为两个独立模块：数模管控 / CAM 刀路；
            # 扫描比对（ScanChecks）并入「质量」（McQuality，与检验/NCR 同属质量证据链）。
            # 旧目录迁空下线（REMOVED_MENUS + RETIRE_ONLY_IF_EMPTY）。
            # 菜单 name/path/权限码全部未动，角色授权与深链不受影响。
            (
                "menu.mcModelFiles",
                "McModelFiles",
                "",
                "",
                "Camera",
                "",
                [
                    (
                        "menu.assetFiles",
                        "AssetFiles",
                        "/modelcenter/asset-files",
                        "digitalasset/AssetFileList",
                        "Document",
                        "digitalasset:assetFile:list",
                        [
                            (None, "da-asset-create", "", "", "", "digitalasset:assetFile:create", []),
                            (None, "da-asset-edit", "", "", "", "digitalasset:assetFile:edit", []),
                            (None, "da-asset-delete", "", "", "", "digitalasset:assetFile:delete", []),
                            (None, "da-asset-export", "", "", "", "digitalasset:assetFile:export", []),
                            (None, "da-asset-transition", "", "", "", "digitalasset:assetFile:transition", []),
                            (None, "da-asset-confirm", "", "", "", "digitalasset:assetFile:confirm", []),
                            (None, "da-asset-freeze", "", "", "", "digitalasset:assetFile:freeze", []),
                            (None, "da-asset-void", "", "", "", "digitalasset:assetFile:void", []),
                        ],
                    ),
                ],
            ),
            (
                "menu.mcCamToolpath",
                "McCamToolpath",
                "",
                "",
                "Operation",
                "",
                [
                    (
                        "menu.camToolpaths",
                        "CamToolpaths",
                        "/modelcenter/cam-toolpaths",
                        "digitalasset/CamToolpathList",
                        "Operation",
                        "digitalasset:toolpath:list",
                        [
                            (None, "da-toolpath-create", "", "", "", "digitalasset:toolpath:create", []),
                            (None, "da-toolpath-edit", "", "", "", "digitalasset:toolpath:edit", []),
                            (None, "da-toolpath-delete", "", "", "", "digitalasset:toolpath:delete", []),
                            (None, "da-toolpath-export", "", "", "", "digitalasset:toolpath:export", []),
                            (None, "da-toolpath-transition", "", "", "", "digitalasset:toolpath:transition", []),
                            (None, "da-toolpath-verify", "", "", "", "digitalasset:toolpath:verify", []),
                            (None, "da-toolpath-release", "", "", "", "digitalasset:toolpath:release", []),
                            (None, "da-toolpath-void", "", "", "", "digitalasset:toolpath:void", []),
                        ],
                    ),
                ],
            ),
            (
                "menu.mcMes",
                "McMes",
                "",
                "",
                "Tools",
                "",
                [
                    (
                        "menu.clayBatches",
                        "ClayBatches",
                        "/modelcenter/clay-batches",
                        "mes/ClayBatchList",
                        "Box",
                        "mes:clayBatch:list",
                        [
                            (None, "mes-clay-batch-create", "", "", "", "mes:clayBatch:create", []),
                            (None, "mes-clay-batch-edit", "", "", "", "mes:clayBatch:edit", []),
                            (None, "mes-clay-batch-delete", "", "", "", "mes:clayBatch:delete", []),
                            (None, "mes-clay-batch-export", "", "", "", "mes:clayBatch:export", []),
                            (None, "mes-clay-batch-transition", "", "", "", "mes:clayBatch:transition", []),
                            (None, "mes-clay-batch-complete", "", "", "", "mes:clayBatch:complete", []),
                            (None, "mes-clay-batch-freeze", "", "", "", "mes:clayBatch:freeze", []),
                        ],
                    ),
                    (
                        "menu.clayMaterials",
                        "ClayMaterials",
                        "/modelcenter/clay-materials",
                        "mes/ClayMaterialList",
                        "Goods",
                        "mes:clayMaterial:list",
                        [
                            (None, "mes-clay-material-create", "", "", "", "mes:clayMaterial:create", []),
                            (None, "mes-clay-material-edit", "", "", "", "mes:clayMaterial:edit", []),
                            (None, "mes-clay-material-delete", "", "", "", "mes:clayMaterial:delete", []),
                            (None, "mes-clay-material-export", "", "", "", "mes:clayMaterial:export", []),
                            (None, "mes-clay-material-transition", "", "", "", "mes:clayMaterial:transition", []),
                            (None, "mes-clay-material-use", "", "", "", "mes:clayMaterial:use", []),
                            (None, "mes-clay-material-recheck", "", "", "", "mes:clayMaterial:recheck", []),
                            (None, "mes-clay-material-disable", "", "", "", "mes:clayMaterial:disable", []),
                        ],
                    ),
                    (
                        "menu.workOrders",
                        "WorkOrders",
                        "/modelcenter/work-orders",
                        "mes/WorkOrderList",
                        "Tickets",
                        "mes:workOrder:list",
                        [
                            (None, "mes-wo-create", "", "", "", "mes:workOrder:create", []),
                            (None, "mes-wo-edit", "", "", "", "mes:workOrder:edit", []),
                            (None, "mes-wo-delete", "", "", "", "mes:workOrder:delete", []),
                            (None, "mes-wo-export", "", "", "", "mes:workOrder:export", []),
                            (None, "mes-wo-transition", "", "", "", "mes:workOrder:transition", []),
                            (None, "mes-wo-start", "", "", "", "mes:workOrder:start", []),
                            (None, "mes-wo-complete", "", "", "", "mes:workOrder:complete", []),
                            (None, "mes-wo-pause", "", "", "", "mes:workOrder:pause", []),
                            (None, "mes-wo-resume", "", "", "", "mes:workOrder:resume", []),
                            (None, "mes-wo-freeze", "", "", "", "mes:workOrder:freeze", []),
                            (None, "mes-wo-unfreeze", "", "", "", "mes:workOrder:unfreeze", []),
                        ],
                    ),
                    (
                        "menu.amJobs",
                        "AmJobs",
                        "/modelcenter/am-jobs",
                        "mes/AmJobList",
                        "Cpu",
                        "mes:amJob:list",
                        [
                            (None, "mes-am-create", "", "", "", "mes:amJob:create", []),
                            (None, "mes-am-edit", "", "", "", "mes:amJob:edit", []),
                            (None, "mes-am-delete", "", "", "", "mes:amJob:delete", []),
                            (None, "mes-am-export", "", "", "", "mes:amJob:export", []),
                            (None, "mes-am-transition", "", "", "", "mes:amJob:transition", []),
                            (None, "mes-am-start", "", "", "", "mes:amJob:start", []),
                            (None, "mes-am-post", "", "", "", "mes:amJob:post", []),
                            (None, "mes-am-complete", "", "", "", "mes:amJob:complete", []),
                            (None, "mes-am-freeze", "", "", "", "mes:amJob:freeze", []),
                        ],
                    ),
                    (
                        "menu.coatJobs",
                        "CoatJobs",
                        "/modelcenter/coat-jobs",
                        "mes/CoatJobList",
                        "Collection",
                        "mes:coatJob:list",
                        [
                            (None, "mes-coat-create", "", "", "", "mes:coatJob:create", []),
                            (None, "mes-coat-edit", "", "", "", "mes:coatJob:edit", []),
                            (None, "mes-coat-delete", "", "", "", "mes:coatJob:delete", []),
                            (None, "mes-coat-export", "", "", "", "mes:coatJob:export", []),
                            (None, "mes-coat-transition", "", "", "", "mes:coatJob:transition", []),
                            (None, "mes-coat-spray", "", "", "", "mes:coatJob:spray", []),
                            (None, "mes-coat-bake", "", "", "", "mes:coatJob:bake", []),
                            (None, "mes-coat-complete", "", "", "", "mes:coatJob:complete", []),
                        ],
                    ),
                    (
                        "menu.kittings",
                        "Kittings",
                        "/modelcenter/kittings",
                        "mes/KittingList",
                        "Grid",
                        "mes:kitting:list",
                        [
                            (None, "mes-kt-create", "", "", "", "mes:kitting:create", []),
                            (None, "mes-kt-edit", "", "", "", "mes:kitting:edit", []),
                            (None, "mes-kt-delete", "", "", "", "mes:kitting:delete", []),
                            (None, "mes-kt-export", "", "", "", "mes:kitting:export", []),
                            (None, "mes-kt-transition", "", "", "", "mes:kitting:transition", []),
                            (None, "mes-kt-confirm", "", "", "", "mes:kitting:confirm", []),
                            (None, "mes-kt-shortage", "", "", "", "mes:kitting:shortage", []),
                            (None, "kitting-recalc", "", "", "", "mes:kitting:recalc", []),
                        ],
                    ),
                    (
                        "menu.outsourcings",
                        "Outsourcings",
                        "/modelcenter/outsourcings",
                        "mes/OutsourcingList",
                        "Connection",
                        "mes:outsourcing:list",
                        [
                            (None, "mes-os-create", "", "", "", "mes:outsourcing:create", []),
                            (None, "mes-os-edit", "", "", "", "mes:outsourcing:edit", []),
                            (None, "mes-os-delete", "", "", "", "mes:outsourcing:delete", []),
                            (None, "mes-os-export", "", "", "", "mes:outsourcing:export", []),
                            (None, "mes-os-transition", "", "", "", "mes:outsourcing:transition", []),
                            (None, "mes-os-start", "", "", "", "mes:outsourcing:start", []),
                            (None, "mes-os-return", "", "", "", "mes:outsourcing:return", []),
                            (None, "mes-os-accept", "", "", "", "mes:outsourcing:accept", []),
                        ],
                    ),
                ],
            ),
            # —— 工程变更（0.42.0 从「MES 执行」独立成组）——
            (
                "menu.mcChange",
                "McChange",
                "",
                "",
                "EditPen",
                "",
                [
                    (
                        "menu.changeRequests",
                        "ChangeRequests",
                        "/modelcenter/change-requests",
                        "mes/ChangeRequestList",
                        "Postcard",
                        "mes:changeRequest:list",
                        [
                            (None, "mes-ecr-create", "", "", "", "mes:changeRequest:create", []),
                            (None, "mes-ecr-edit", "", "", "", "mes:changeRequest:edit", []),
                            (None, "mes-ecr-delete", "", "", "", "mes:changeRequest:delete", []),
                            (None, "mes-ecr-export", "", "", "", "mes:changeRequest:export", []),
                            (None, "mes-ecr-transition", "", "", "", "mes:changeRequest:transition", []),
                            # 提交 / 批准 / 驳回三条边 engine-bound：人工流转一律 67007，
                            # 批准 / 驳回由审批引擎驱动，但权限码仍要登记（审批人按权限点解析）
                            (None, "mes-ecr-submit", "", "", "", "mes:changeRequest:submit", []),
                            (None, "mes-ecr-approve", "", "", "", "mes:changeRequest:approve", []),
                            (None, "mes-ecr-reject", "", "", "", "mes:changeRequest:reject", []),
                            (None, "mes-ecr-revise", "", "", "", "mes:changeRequest:revise", []),
                            (None, "mes-ecr-close", "", "", "", "mes:changeRequest:close", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.37.0）：质量体系 ——
            # 受控文件的提交 / 批准 / 驳回三条边 engine-bound（人工流转 67007），
            # 但权限码仍要登记 —— 审批人按权限点解析。
            (
                "menu.mcQuality",
                "McQuality",
                "",
                "",
                "CircleCheck",
                "",
                [
                    (
                        "menu.inspections",
                        "Inspections",
                        "/modelcenter/inspections",
                        "quality/InspectionList",
                        "CircleCheck",
                        "quality:inspection:list",
                        [
                            (None, "qms-insp-create", "", "", "", "quality:inspection:create", []),
                            (None, "qms-insp-edit", "", "", "", "quality:inspection:edit", []),
                            (None, "qms-insp-delete", "", "", "", "quality:inspection:delete", []),
                            (None, "qms-insp-export", "", "", "", "quality:inspection:export", []),
                            (None, "qms-insp-transition", "", "", "", "quality:inspection:transition", []),
                            (None, "qms-insp-start", "", "", "", "quality:inspection:start", []),
                            (None, "qms-insp-judge", "", "", "", "quality:inspection:judge", []),
                        ],
                    ),
                    (
                        "menu.controlledDocs",
                        "ControlledDocs",
                        "/modelcenter/controlled-docs",
                        "quality/ControlledDocList",
                        "Document",
                        "quality:doc:list",
                        [
                            (None, "qms-doc-create", "", "", "", "quality:doc:create", []),
                            (None, "qms-doc-edit", "", "", "", "quality:doc:edit", []),
                            (None, "qms-doc-delete", "", "", "", "quality:doc:delete", []),
                            (None, "qms-doc-export", "", "", "", "quality:doc:export", []),
                            (None, "qms-doc-transition", "", "", "", "quality:doc:transition", []),
                            (None, "qms-doc-submit", "", "", "", "quality:doc:submit", []),
                            (None, "qms-doc-approve", "", "", "", "quality:doc:approve", []),
                            (None, "qms-doc-reject", "", "", "", "quality:doc:reject", []),
                            (None, "qms-doc-revise", "", "", "", "quality:doc:revise", []),
                            (None, "qms-doc-void", "", "", "", "quality:doc:void", []),
                        ],
                    ),
                    (
                        "menu.nonconformities",
                        "Nonconformities",
                        "/modelcenter/nonconformities",
                        "quality/NonconformityList",
                        "Warning",
                        "quality:ncr:list",
                        [
                            (None, "qms-ncr-create", "", "", "", "quality:ncr:create", []),
                            (None, "qms-ncr-edit", "", "", "", "quality:ncr:edit", []),
                            (None, "qms-ncr-delete", "", "", "", "quality:ncr:delete", []),
                            (None, "qms-ncr-export", "", "", "", "quality:ncr:export", []),
                            (None, "qms-ncr-transition", "", "", "", "quality:ncr:transition", []),
                            (None, "qms-ncr-analyze", "", "", "", "quality:ncr:analyze", []),
                            (None, "qms-ncr-rectify", "", "", "", "quality:ncr:rectify", []),
                            (None, "qms-ncr-verify", "", "", "", "quality:ncr:verify", []),
                            (None, "qms-ncr-close", "", "", "", "quality:ncr:close", []),
                        ],
                    ),
                    (
                        "menu.capas",
                        "Capas",
                        "/modelcenter/capas",
                        "quality/CapaList",
                        "Memo",
                        "quality:capa:list",
                        [
                            (None, "qms-capa-create", "", "", "", "quality:capa:create", []),
                            (None, "qms-capa-edit", "", "", "", "quality:capa:edit", []),
                            (None, "qms-capa-delete", "", "", "", "quality:capa:delete", []),
                            (None, "qms-capa-export", "", "", "", "quality:capa:export", []),
                            (None, "qms-capa-transition", "", "", "", "quality:capa:transition", []),
                            (None, "qms-capa-analyze", "", "", "", "quality:capa:analyze", []),
                            (None, "qms-capa-implement", "", "", "", "quality:capa:implement", []),
                            (None, "qms-capa-verify", "", "", "", "quality:capa:verify", []),
                            (None, "qms-capa-close", "", "", "", "quality:capa:close", []),
                        ],
                    ),
                    (
                        "menu.internalAudits",
                        "InternalAudits",
                        "/modelcenter/internal-audits",
                        "quality/InternalAuditList",
                        "Notebook",
                        "quality:audit:list",
                        [
                            (None, "qms-ia-create", "", "", "", "quality:audit:create", []),
                            (None, "qms-ia-edit", "", "", "", "quality:audit:edit", []),
                            (None, "qms-ia-delete", "", "", "", "quality:audit:delete", []),
                            (None, "qms-ia-export", "", "", "", "quality:audit:export", []),
                            (None, "qms-ia-transition", "", "", "", "quality:audit:transition", []),
                            (None, "qms-ia-start", "", "", "", "quality:audit:start", []),
                            (None, "qms-ia-report", "", "", "", "quality:audit:report", []),
                            (None, "qms-ia-verify", "", "", "", "quality:audit:verify", []),
                            (None, "qms-ia-close", "", "", "", "quality:audit:close", []),
                        ],
                    ),
                    # —— 0.59.5（FB202612150006 #6）：扫描比对自「数模与刀路」并入质量模块 ——
                    # 与检验单 / NCR / CAPA 同属质量证据链（规格书 v1.1 的 SCAN 模块边界）
                    (
                        "menu.scanChecks",
                        "ScanChecks",
                        "/modelcenter/scan-checks",
                        "digitalasset/ScanCheckList",
                        "Monitor",
                        "digitalasset:scan:list",
                        [
                            (None, "da-scan-create", "", "", "", "digitalasset:scan:create", []),
                            (None, "da-scan-edit", "", "", "", "digitalasset:scan:edit", []),
                            (None, "da-scan-delete", "", "", "", "digitalasset:scan:delete", []),
                            (None, "da-scan-export", "", "", "", "digitalasset:scan:export", []),
                            (None, "da-scan-transition", "", "", "", "digitalasset:scan:transition", []),
                            (None, "da-scan-start", "", "", "", "digitalasset:scan:start", []),
                            (None, "da-scan-complete", "", "", "", "digitalasset:scan:complete", []),
                        ],
                    ),
                    (
                        "menu.qualityKpis",
                        "QualityKpis",
                        "/modelcenter/quality-kpis",
                        "quality/QualityKpiList",
                        "TrendCharts",
                        "quality:kpi:list",
                        [
                            (None, "qms-kpi-create", "", "", "", "quality:kpi:create", []),
                            (None, "qms-kpi-edit", "", "", "", "quality:kpi:edit", []),
                            (None, "qms-kpi-delete", "", "", "", "quality:kpi:delete", []),
                            (None, "qms-kpi-export", "", "", "", "quality:kpi:export", []),
                            (None, "qms-kpi-transition", "", "", "", "quality:kpi:transition", []),
                            (None, "qms-kpi-confirm", "", "", "", "quality:kpi:confirm", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.38.0）：EHS 环境 / 危化 / 能耗 / 销毁 ——
            # 销毁单的提交 / 批准 / 驳回三条边 engine-bound（人工流转 67007），权限码照登记
            # —— 审批人按权限点解析；「执行销毁」是人工边（带「必须有见证人」守卫）。
            (
                "menu.mcEhs",
                "McEhs",
                "",
                "",
                "Warning",
                "",
                [
                    (
                        "menu.envRecords",
                        "EnvRecords",
                        "/modelcenter/env-records",
                        "ehs/EnvRecordList",
                        "Monitor",
                        "ehs:env:list",
                        [
                            (None, "ehs-env-create", "", "", "", "ehs:env:create", []),
                            (None, "ehs-env-edit", "", "", "", "ehs:env:edit", []),
                            (None, "ehs-env-delete", "", "", "", "ehs:env:delete", []),
                            (None, "ehs-env-export", "", "", "", "ehs:env:export", []),
                            (None, "ehs-env-transition", "", "", "", "ehs:env:transition", []),
                            (None, "ehs-env-confirm", "", "", "", "ehs:env:confirm", []),
                        ],
                    ),
                    (
                        "menu.ovenRecords",
                        "OvenRecords",
                        "/modelcenter/oven-records",
                        "ehs/OvenRecordList",
                        "Sunny",
                        "ehs:oven:list",
                        [
                            (None, "ehs-oven-create", "", "", "", "ehs:oven:create", []),
                            (None, "ehs-oven-edit", "", "", "", "ehs:oven:edit", []),
                            (None, "ehs-oven-delete", "", "", "", "ehs:oven:delete", []),
                            (None, "ehs-oven-export", "", "", "", "ehs:oven:export", []),
                            (None, "ehs-oven-transition", "", "", "", "ehs:oven:transition", []),
                            (None, "ehs-oven-confirm", "", "", "", "ehs:oven:confirm", []),
                        ],
                    ),
                    (
                        "menu.chemicals",
                        "Chemicals",
                        "/modelcenter/chemicals",
                        "ehs/ChemicalList",
                        "FirstAidKit",
                        "ehs:chemical:list",
                        [
                            (None, "ehs-chem-create", "", "", "", "ehs:chemical:create", []),
                            (None, "ehs-chem-edit", "", "", "", "ehs:chemical:edit", []),
                            (None, "ehs-chem-delete", "", "", "", "ehs:chemical:delete", []),
                            (None, "ehs-chem-export", "", "", "", "ehs:chemical:export", []),
                            (None, "ehs-chem-transition", "", "", "", "ehs:chemical:transition", []),
                            (None, "ehs-chem-disable", "", "", "", "ehs:chemical:disable", []),
                        ],
                    ),
                    (
                        "menu.wasteRecords",
                        "WasteRecords",
                        "/modelcenter/waste-records",
                        "ehs/WasteRecordList",
                        "Delete",
                        "ehs:waste:list",
                        [
                            (None, "ehs-waste-create", "", "", "", "ehs:waste:create", []),
                            (None, "ehs-waste-edit", "", "", "", "ehs:waste:edit", []),
                            (None, "ehs-waste-delete", "", "", "", "ehs:waste:delete", []),
                            (None, "ehs-waste-export", "", "", "", "ehs:waste:export", []),
                            (None, "ehs-waste-transition", "", "", "", "ehs:waste:transition", []),
                            (None, "ehs-waste-store", "", "", "", "ehs:waste:store", []),
                            (None, "ehs-waste-dispose", "", "", "", "ehs:waste:dispose", []),
                        ],
                    ),
                    (
                        "menu.energyRecords",
                        "EnergyRecords",
                        "/modelcenter/energy-records",
                        "ehs/EnergyRecordList",
                        "DataLine",
                        "ehs:energy:list",
                        [
                            (None, "ehs-energy-create", "", "", "", "ehs:energy:create", []),
                            (None, "ehs-energy-edit", "", "", "", "ehs:energy:edit", []),
                            (None, "ehs-energy-delete", "", "", "", "ehs:energy:delete", []),
                            (None, "ehs-energy-export", "", "", "", "ehs:energy:export", []),
                            (None, "ehs-energy-transition", "", "", "", "ehs:energy:transition", []),
                            (None, "ehs-energy-confirm", "", "", "", "ehs:energy:confirm", []),
                        ],
                    ),
                    (
                        "menu.destroyRecords",
                        "DestroyRecords",
                        "/modelcenter/destroy-records",
                        "ehs/DestroyRecordList",
                        "TurnOff",
                        "ehs:destroy:list",
                        [
                            (None, "ehs-destroy-create", "", "", "", "ehs:destroy:create", []),
                            (None, "ehs-destroy-edit", "", "", "", "ehs:destroy:edit", []),
                            (None, "ehs-destroy-delete", "", "", "", "ehs:destroy:delete", []),
                            (None, "ehs-destroy-export", "", "", "", "ehs:destroy:export", []),
                            (None, "ehs-destroy-transition", "", "", "", "ehs:destroy:transition", []),
                            (None, "ehs-destroy-submit", "", "", "", "ehs:destroy:submit", []),
                            (None, "ehs-destroy-approve", "", "", "", "ehs:destroy:approve", []),
                            (None, "ehs-destroy-reject", "", "", "", "ehs:destroy:reject", []),
                            (None, "ehs-destroy-revise", "", "", "", "ehs:destroy:revise", []),
                            (None, "ehs-destroy-execute", "", "", "", "ehs:destroy:execute", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.38.0）：交付（项目发运）——
            # 发运**不接审批引擎**（签收即闭环）；结项门禁 `shipment_signed` 读这张表。
            (
                "menu.mcDelivery",
                "McDelivery",
                "",
                "",
                "Box",
                "",
                [
                    (
                        "menu.shipments",
                        "Shipments",
                        "/modelcenter/shipments",
                        "project/ShipmentList",
                        "Box",
                        "project:shipment:list",
                        [
                            (None, "prj-ship-create", "", "", "", "project:shipment:create", []),
                            (None, "prj-ship-edit", "", "", "", "project:shipment:edit", []),
                            (None, "prj-ship-delete", "", "", "", "project:shipment:delete", []),
                            (None, "prj-ship-export", "", "", "", "project:shipment:export", []),
                            (None, "prj-ship-transition", "", "", "", "project:shipment:transition", []),
                            (None, "prj-ship-ship", "", "", "", "project:shipment:ship", []),
                            (None, "prj-ship-sign", "", "", "", "project:shipment:sign", []),
                            (None, "prj-ship-void", "", "", "", "project:shipment:void", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.38.0）：集成适配（本期只留桩，不真实对接）——
            # `intg_link` 是连接配置（默认 disabled）、`intg_job` 是推送留痕（**无删除端点**）。
            (
                "menu.mcIntegration",
                "McIntegration",
                "",
                "",
                "Connection",
                "",
                [
                    (
                        "menu.intgLinks",
                        "IntgLinks",
                        "/modelcenter/intg-links",
                        "integration/LinkList",
                        "Link",
                        "integration:link:list",
                        [
                            (None, "intg-link-create", "", "", "", "integration:link:create", []),
                            (None, "intg-link-edit", "", "", "", "integration:link:edit", []),
                            (None, "intg-link-delete", "", "", "", "integration:link:delete", []),
                        ],
                    ),
                    (
                        "menu.intgJobs",
                        "IntgJobs",
                        "/modelcenter/intg-jobs",
                        "integration/IntegrationList",
                        "Operation",
                        "integration:job:list",
                        [
                            (None, "intg-job-create", "", "", "", "integration:job:create", []),
                            (None, "intg-job-retry", "", "", "", "integration:job:retry", []),
                            (None, "intg-job-stub", "", "", "", "integration:job:stub", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.39.0）：平台能力（BI / 看板 / 数据质量）——
            # 五个叶子全是**只读诊断**（除「立即扫描」与成本「重算」两个动作按钮）；
            # `project:cost:recalc` 挂在项目域的 CostLedger 菜单上（一个权限码只能挂一个菜单）。
            (
                "menu.mcAnalytics",
                "McAnalytics",
                "",
                "",
                "DataAnalysis",
                "",
                [
                    (
                        "menu.biSummary",
                        "BiSummary",
                        "/modelcenter/analytics/bi",
                        "modelcenter/BiSummary",
                        "DataAnalysis",
                        "modelcenter:bi:view",
                        [],
                    ),
                    (
                        "menu.lifecycleView",
                        "LifecycleView",
                        "/modelcenter/analytics/lifecycle",
                        "modelcenter/LifecycleView",
                        "Operation",
                        "modelcenter:view:lifecycle",
                        [],
                    ),
                    (
                        "menu.qualityView",
                        "QualityView",
                        "/modelcenter/analytics/quality",
                        "modelcenter/QualityView",
                        "CircleCheck",
                        "modelcenter:view:quality",
                        [],
                    ),
                    (
                        "menu.resourceCostView",
                        "ResourceCostView",
                        "/modelcenter/analytics/resource-cost",
                        "modelcenter/ResourceCostView",
                        "Coin",
                        "modelcenter:view:resourceCost",
                        [],
                    ),
                    (
                        "menu.qcCenter",
                        "QcCenter",
                        "/modelcenter/analytics/qc",
                        "modelcenter/QcCenter",
                        "Monitor",
                        "modelcenter:qc:view",
                        [
                            (None, "mc-qc-scan", "", "", "", "modelcenter:qc:scan", []),
                        ],
                    ),
                ],
            ),
        ],
    ),
    # 库存与资产：进出库管理（仓储/库存）+ 资产财务（折旧/处置/工具）
    (
        "menu.stockAsset",
        "StockAsset",
        "",
        "",
        "Coin",
        "",
        [
            (
                "menu.resourceConsole",
                "ResourceConsole",
                "/asset/resources",
                "asset/ResourceConsole",
                "Coin",
                "asset:resource:list",
                [
                    (None, "res-edit", "", "", "", "asset:resource:edit", []),
                    (None, "res-export", "", "", "", "asset:resource:export", []),
                ],
            ),
            (
                "menu.resourceChecks",
                "ResourceChecks",
                "/asset/resource-checks",
                "asset/ResourceCheckList",
                "Tickets",
                "asset:resourceCheck:list",
                [
                    (None, "rc-check-create", "", "", "", "asset:resourceCheck:create", []),
                    (None, "rc-check-edit", "", "", "", "asset:resourceCheck:edit", []),
                    (None, "rc-check-delete", "", "", "", "asset:resourceCheck:delete", []),
                    (None, "rc-check-export", "", "", "", "asset:resourceCheck:export", []),
                    (None, "rc-check-transition", "", "", "", "asset:resourceCheck:transition", []),
                    (None, "rc-check-start", "", "", "", "asset:resourceCheck:start", []),
                    (None, "rc-check-finish", "", "", "", "asset:resourceCheck:finish", []),
                    (None, "rc-check-scan", "", "", "", "asset:resourceCheck:scan", []),
                ],
            ),
            (
                "menu.stockMgmt",
                "StockManagement",
                "",
                "",
                "Box",
                "",
                [
                    (
                        "menu.purchaseOrder",
                        "PurchaseOrders",
                        "/asset/purchase-orders",
                        "asset/PurchaseOrderList",
                        "ShoppingCart",
                        "asset:purchaseOrder:list",
                        [
                            (None, "apo-create", "", "", "", "asset:purchaseOrder:create", []),
                            (None, "apo-edit", "", "", "", "asset:purchaseOrder:edit", []),
                            (None, "apo-confirm", "", "", "", "asset:purchaseOrder:confirm", []),
                            (None, "apo-close", "", "", "", "asset:purchaseOrder:close", []),
                            (None, "apo-delete", "", "", "", "asset:purchaseOrder:delete", []),
                            (None, "apo-export", "", "", "", "asset:purchaseOrder:list:export", []),
                        ],
                    ),
                    (
                        "menu.receipt",
                        "Receipts",
                        "/asset/receipts",
                        "asset/ReceiptList",
                        "CircleCheck",
                        "asset:receipt:list",
                        [
                            (None, "rc-create", "", "", "", "asset:receipt:create", []),
                            (None, "rc-edit", "", "", "", "asset:receipt:edit", []),
                            (None, "rc-accept", "", "", "", "asset:receipt:accept", []),
                            (None, "rc-submit", "", "", "", "asset:receipt:submit", []),
                            (None, "rc-delete", "", "", "", "asset:receipt:delete", []),
                            (None, "rc-export", "", "", "", "asset:receipt:list:export", []),
                        ],
                    ),
                    (
                        "menu.warehouse",
                        "Warehouses",
                        "/asset/warehouses",
                        "asset/WarehouseList",
                        "Grid",
                        "asset:warehouse:list",
                        [
                            (None, "wh-create", "", "", "", "asset:warehouse:create", []),
                            (None, "wh-edit", "", "", "", "asset:warehouse:edit", []),
                            (None, "wh-delete", "", "", "", "asset:warehouse:delete", []),
                            (None, "wh-export", "", "", "", "asset:warehouse:list:export", []),
                        ],
                    ),
                    (
                        "menu.inventoryItem",
                        "InventoryItems",
                        "/asset/items",
                        "asset/InventoryItemList",
                        "Goods",
                        "asset:item:list",
                        [
                            (None, "it-create", "", "", "", "asset:item:create", []),
                            (None, "it-edit", "", "", "", "asset:item:edit", []),
                            (None, "it-delete", "", "", "", "asset:item:delete", []),
                            (None, "it-export", "", "", "", "asset:item:list:export", []),
                        ],
                    ),
                    (
                        "menu.stockLedger",
                        "StockLedger",
                        "/asset/ledger",
                        "asset/StockLedgerList",
                        "List",
                        "asset:ledger:list",
                        [
                            (None, "lg-create", "", "", "", "asset:ledger:create", []),
                            (None, "lg-edit", "", "", "", "asset:ledger:edit", []),
                            (None, "lg-delete", "", "", "", "asset:ledger:delete", []),
                            (None, "lg-export", "", "", "", "asset:ledger:list:export", []),
                        ],
                    ),
                    (
                        "menu.materialReq",
                        "MaterialRequisition",
                        "/asset/material-reqs",
                        "asset/MaterialRequisitionList",
                        "Tickets",
                        "asset:materialReq:list",
                        [
                            (None, "mr-create", "", "", "", "asset:materialReq:create", []),
                            (None, "mr-edit", "", "", "", "asset:materialReq:edit", []),
                            (None, "mr-delete", "", "", "", "asset:materialReq:delete", []),
                            (None, "mr-submit", "", "", "", "asset:materialReq:submit", []),
                        ],
                    ),
                    (
                        "menu.stockCount",
                        "StockCounts",
                        "/asset/counts",
                        "asset/StockCountList",
                        "Tickets",
                        "asset:count:list",
                        [
                            (None, "sc-create", "", "", "", "asset:count:create", []),
                            (None, "sc-edit", "", "", "", "asset:count:edit", []),
                            (None, "sc-start", "", "", "", "asset:count:start", []),
                            (None, "sc-finish", "", "", "", "asset:count:finish", []),
                            (None, "sc-delete", "", "", "", "asset:count:delete", []),
                            (None, "sc-export", "", "", "", "asset:count:list:export", []),
                        ],
                    ),
                    (
                        "menu.prototype",
                        "Prototypes",
                        "/asset/prototypes",
                        "asset/PrototypeList",
                        "Monitor",
                        "asset:prototype:list",
                        [
                            (None, "pt-create", "", "", "", "asset:prototype:create", []),
                            (None, "pt-edit", "", "", "", "asset:prototype:edit", []),
                            (None, "pt-delete", "", "", "", "asset:prototype:delete", []),
                            (None, "pt-export", "", "", "", "asset:prototype:list:export", []),
                        ],
                    ),
                    (
                        "menu.prototypeLoan",
                        "PrototypeLoans",
                        "/asset/prototype-loans",
                        "asset/PrototypeLoanList",
                        "SwitchButton",
                        "asset:prototypeLoan:list",
                        [
                            (None, "pl-create", "", "", "", "asset:prototypeLoan:create", []),
                            (None, "pl-edit", "", "", "", "asset:prototypeLoan:edit", []),
                            (None, "pl-return", "", "", "", "asset:prototypeLoan:return", []),
                            (None, "pl-delete", "", "", "", "asset:prototypeLoan:delete", []),
                            (None, "pl-export", "", "", "", "asset:prototypeLoan:list:export", []),
                        ],
                    ),
                ],
            ),
            (
                "menu.assetFinance",
                "AssetFinance",
                "",
                "",
                "Wallet",
                "",
                [
                    (
                        "menu.fixedAsset",
                        "FixedAssets",
                        "/asset/assets",
                        "asset/FixedAssetList",
                        "Money",
                        "asset:asset:list",
                        [
                            (None, "fa-create", "", "", "", "asset:asset:create", []),
                            (None, "fa-edit", "", "", "", "asset:asset:edit", []),
                            (None, "fa-delete", "", "", "", "asset:asset:delete", []),
                            (None, "fa-depreciate", "", "", "", "asset:depreciation:create", []),
                            (None, "fa-depreciation-edit", "", "", "", "asset:depreciation:edit", []),
                            (None, "fa-depreciation-delete", "", "", "", "asset:depreciation:delete", []),
                            (None, "fa-depreciation-list", "", "", "", "asset:depreciation:list", []),
                            (None, "fa-export", "", "", "", "asset:asset:list:export", []),
                        ],
                    ),
                    (
                        "menu.disposal",
                        "Disposals",
                        "/asset/disposals",
                        "asset/DisposalList",
                        "FolderDelete",
                        "asset:disposal:list",
                        [
                            (None, "dp-create", "", "", "", "asset:disposal:create", []),
                            (None, "dp-edit", "", "", "", "asset:disposal:edit", []),
                            (None, "dp-approve", "", "", "", "asset:disposal:approve", []),
                            (None, "dp-submit", "", "", "", "asset:disposal:submit", []),
                            (None, "dp-complete", "", "", "", "asset:disposal:complete", []),
                            (None, "dp-delete", "", "", "", "asset:disposal:delete", []),
                            (None, "dp-export", "", "", "", "asset:disposal:list:export", []),
                        ],
                    ),
                    (
                        "menu.toolLoan",
                        "ToolLoans",
                        "/asset/tools",
                        "asset/ToolList",
                        "Tools",
                        "asset:tool:list",
                        [
                            (None, "tl-create", "", "", "", "asset:tool:create", []),
                            (None, "tl-edit", "", "", "", "asset:tool:edit", []),
                            (None, "tl-delete", "", "", "", "asset:tool:delete", []),
                            (None, "tl-export", "", "", "", "asset:tool:list:export", []),
                            (None, "tll-list", "", "", "", "asset:toolLoan:list", []),
                            (None, "tll-create", "", "", "", "asset:toolLoan:create", []),
                            (None, "tll-edit", "", "", "", "asset:toolLoan:edit", []),
                            (None, "tll-return", "", "", "", "asset:toolLoan:return", []),
                            (None, "tll-delete", "", "", "", "asset:toolLoan:delete", []),
                            (None, "tll-export", "", "", "", "asset:toolLoan:list:export", []),
                        ],
                    ),
                ],
            ),
            # —— 0.59.4 导航调整（FB202612160015 #33）：原「生产资源」并入库存与资产 ——
            (
                "menu.equipment",
                "Equipment",
                "/assets/equipment",
                "asset/EquipmentList",
                "Monitor",
                "asset:equipment:list",
                [
                    (None, "eq-create", "", "", "", "asset:equipment:create", []),
                    (None, "eq-edit", "", "", "", "asset:equipment:edit", []),
                    (None, "eq-delete", "", "", "", "asset:equipment:delete", []),
                    (None, "eq-metric-create", "", "", "", "asset:equipment:metric:create", []),
                    (None, "eq-alert-create", "", "", "", "asset:equipment:alert:create", []),
                    (None, "eq-alert-handle", "", "", "", "asset:equipment:alert:handle", []),
                ],
            ),
            (
                "menu.assetsSamples",
                "AssetsSamples",
                "",
                "",
                "Grid",
                "",
                [
(
                        "menu.sample",
                        "Samples",
                        "/task/samples",
                        "task/SampleList",
                        "Box",
                        "task:sample:list",
                        [
                            (None, "sample-export", "", "", "", "task:sample:list:export", []),
                        ],
                    ),
                    (
                        "menu.bom",
                        "Bom",
                        "/assets/boms",
                        "asset/BomList",
                        "Files",
                        "asset:bom:list",
                        [
                            (None, "bom-create", "", "", "", "asset:bom:create", []),
                            (None, "bom-edit", "", "", "", "asset:bom:edit", []),
                            (None, "bom-delete", "", "", "", "asset:bom:delete", []),
                            (None, "bom-export", "", "", "", "asset:bom:export", []),
                        ],
                    ),
                ],
            ),
            # —— 模型中心（0.37.0）：资产运维六台账 ——
            # 挂在「生产资源」下（设备 / 排程 / 样品与物料 / 采购 / 产能 / 资产运维）。
            # **不新建组织 / 公司 / 权限表**：人员取 sys_user、设备取 ast_equipment。
            (
                "menu.assetMaint",
                "AssetMaint",
                "",
                "",
                "Service",
                "",
                [
                    (
                        "menu.maintOrders",
                        "MaintOrders",
                        "/asset-maint/maint-orders",
                        "asset/MaintOrderList",
                        "Tools",
                        "asset:maintOrder:list",
                        [
                            (None, "am-mo-create", "", "", "", "asset:maintOrder:create", []),
                            (None, "am-mo-edit", "", "", "", "asset:maintOrder:edit", []),
                            (None, "am-mo-delete", "", "", "", "asset:maintOrder:delete", []),
                            (None, "am-mo-export", "", "", "", "asset:maintOrder:export", []),
                            (None, "am-mo-transition", "", "", "", "asset:maintOrder:transition", []),
                            (None, "am-mo-start", "", "", "", "asset:maintOrder:start", []),
                            (None, "am-mo-complete", "", "", "", "asset:maintOrder:complete", []),
                            (None, "am-mo-delay", "", "", "", "asset:maintOrder:delay", []),
                        ],
                    ),
                    (
                        "menu.fixtures",
                        "Fixtures",
                        "/asset-maint/fixtures",
                        "asset/FixtureList",
                        "Grid",
                        "asset:fixture:list",
                        [
                            (None, "am-fx-create", "", "", "", "asset:fixture:create", []),
                            (None, "am-fx-edit", "", "", "", "asset:fixture:edit", []),
                            (None, "am-fx-delete", "", "", "", "asset:fixture:delete", []),
                            (None, "am-fx-export", "", "", "", "asset:fixture:export", []),
                            (None, "am-fx-transition", "", "", "", "asset:fixture:transition", []),
                            (None, "am-fx-maintain", "", "", "", "asset:fixture:maintain", []),
                            (None, "am-fx-verify", "", "", "", "asset:fixture:verify", []),
                            (None, "am-fx-scrap", "", "", "", "asset:fixture:scrap", []),
                        ],
                    ),
                    (
                        "menu.softwareLicenses",
                        "SoftwareLicenses",
                        "/asset-maint/software-licenses",
                        "asset/SoftwareLicenseList",
                        "Key",
                        "asset:softwareLicense:list",
                        [
                            (None, "am-sw-create", "", "", "", "asset:softwareLicense:create", []),
                            (None, "am-sw-edit", "", "", "", "asset:softwareLicense:edit", []),
                            (None, "am-sw-delete", "", "", "", "asset:softwareLicense:delete", []),
                            (None, "am-sw-export", "", "", "", "asset:softwareLicense:export", []),
                            (None, "am-sw-transition", "", "", "", "asset:softwareLicense:transition", []),
                            (None, "am-sw-void", "", "", "", "asset:softwareLicense:void", []),
                        ],
                    ),
                    (
                        "menu.plateLogs",
                        "PlateLogs",
                        "/asset-maint/plate-logs",
                        "asset/PlateLogList",
                        "Files",
                        "asset:plateLog:list",
                        [
                            (None, "am-pl-create", "", "", "", "asset:plateLog:create", []),
                            (None, "am-pl-edit", "", "", "", "asset:plateLog:edit", []),
                            (None, "am-pl-delete", "", "", "", "asset:plateLog:delete", []),
                            (None, "am-pl-export", "", "", "", "asset:plateLog:export", []),
                            (None, "am-pl-transition", "", "", "", "asset:plateLog:transition", []),
                            (None, "am-pl-verify", "", "", "", "asset:plateLog:verify", []),
                            (None, "am-pl-disable", "", "", "", "asset:plateLog:disable", []),
                        ],
                    ),
                    (
                        "menu.turntableJobs",
                        "TurntableJobs",
                        "/asset-maint/turntable-jobs",
                        "asset/TurntableJobList",
                        "Operation",
                        "asset:turntableJob:list",
                        [
                            (None, "am-tt-create", "", "", "", "asset:turntableJob:create", []),
                            (None, "am-tt-edit", "", "", "", "asset:turntableJob:edit", []),
                            (None, "am-tt-delete", "", "", "", "asset:turntableJob:delete", []),
                            (None, "am-tt-export", "", "", "", "asset:turntableJob:export", []),
                            (None, "am-tt-transition", "", "", "", "asset:turntableJob:transition", []),
                            (None, "am-tt-start", "", "", "", "asset:turntableJob:start", []),
                            (None, "am-tt-complete", "", "", "", "asset:turntableJob:complete", []),
                        ],
                    ),
                ],
            ),
            # —— 0.45.0 计量与校准（B1a）——
            # 器具 → 计划 → 证书（Calibrations 从 AssetMaint 迁入，权限码保持 asset:calibration:*）
            # → 预警 → 机构。强检 / 期间核查 / 不确定度 / 标准物质 / 溯源链在 B1b 追加。
            (
                "menu.metrology",
                "Metrology",
                "",
                "",
                "Odometer",
                "",
                [
                    (
                        "menu.metrologyInstruments",
                        "MetrologyInstruments",
                        "/asset/metrology/instruments",
                        "asset/MetrologyInstrumentList",
                        "Odometer",
                        "asset:metrologyInstrument:list",
                        [
                            (None, "mt-inst-create", "", "", "", "asset:metrologyInstrument:create", []),
                            (None, "mt-inst-edit", "", "", "", "asset:metrologyInstrument:edit", []),
                            (None, "mt-inst-delete", "", "", "", "asset:metrologyInstrument:delete", []),
                            (None, "mt-inst-export", "", "", "", "asset:metrologyInstrument:export", []),
                            (None, "mt-inst-transition", "", "", "", "asset:metrologyInstrument:transition", []),
                            (None, "mt-inst-verify", "", "", "", "asset:metrologyInstrument:verify", []),
                            (None, "mt-inst-initiate", "", "", "", "asset:metrologyInstrument:initiate", []),
                        ],
                    ),
                    (
                        "menu.metrologyPlans",
                        "MetrologyPlans",
                        "/asset/metrology/plans",
                        "asset/MetrologyPlanList",
                        "Calendar",
                        "asset:metrologyPlan:list",
                        [
                            (None, "mt-plan-create", "", "", "", "asset:metrologyPlan:create", []),
                            (None, "mt-plan-edit", "", "", "", "asset:metrologyPlan:edit", []),
                            (None, "mt-plan-delete", "", "", "", "asset:metrologyPlan:delete", []),
                            (None, "mt-plan-export", "", "", "", "asset:metrologyPlan:export", []),
                            (None, "mt-plan-transition", "", "", "", "asset:metrologyPlan:transition", []),
                            (None, "mt-plan-assign", "", "", "", "asset:metrologyPlan:assign", []),
                            (None, "mt-plan-complete", "", "", "", "asset:metrologyPlan:complete", []),
                            (None, "mt-plan-generate", "", "", "", "asset:metrologyPlan:generate", []),
                            (None, "mt-plan-remind", "", "", "", "asset:metrologyPlan:remind", []),
                        ],
                    ),
                    (
                        "menu.metrologyCerts",
                        "Calibrations",
                        "/asset/metrology/certificates",
                        "asset/MetrologyCertList",
                        "Stamp",
                        "asset:calibration:list",
                        [
                            (None, "am-cal-create", "", "", "", "asset:calibration:create", []),
                            (None, "am-cal-edit", "", "", "", "asset:calibration:edit", []),
                            (None, "am-cal-delete", "", "", "", "asset:calibration:delete", []),
                            (None, "am-cal-export", "", "", "", "asset:calibration:export", []),
                            (None, "am-cal-transition", "", "", "", "asset:calibration:transition", []),
                            (None, "am-cal-void", "", "", "", "asset:calibration:void", []),
                            (None, "am-cal-upload", "", "", "", "asset:calibration:upload", []),
                            (None, "am-cal-version", "", "", "", "asset:calibration:version", []),
                            (None, "am-cal-ocr", "", "", "", "asset:calibration:ocr", []),
                            # 0.49.0 证书复核接审批引擎（submit/approve/reject 三条边 engine_bound）
                            (None, "am-cal-submit", "", "", "", "asset:calibration:submit", []),
                            (None, "am-cal-approve", "", "", "", "asset:calibration:approve", []),
                            (None, "am-cal-reject", "", "", "", "asset:calibration:reject", []),
                        ],
                    ),
                    (
                        "menu.metrologyAlerts",
                        "MetrologyAlerts",
                        "/asset/metrology/alerts",
                        "asset/MetrologyAlertList",
                        "Bell",
                        "asset:metrologyAlert:list",
                        [
                            (None, "mt-alert-export", "", "", "", "asset:metrologyAlert:export", []),
                            (None, "mt-alert-send", "", "", "", "asset:metrologyAlert:send", []),
                            (None, "mt-alert-edit", "", "", "", "asset:metrologyAlert:edit", []),
                        ],
                    ),
                    (
                        "menu.metrologyAgencies",
                        "MetrologyAgencies",
                        "/asset/metrology/agencies",
                        "asset/MetrologyAgencyList",
                        "OfficeBuilding",
                        "asset:metrologyAgency:list",
                        [
                            (None, "mt-agency-create", "", "", "", "asset:metrologyAgency:create", []),
                            (None, "mt-agency-edit", "", "", "", "asset:metrologyAgency:edit", []),
                            (None, "mt-agency-delete", "", "", "", "asset:metrologyAgency:delete", []),
                            (None, "mt-agency-export", "", "", "", "asset:metrologyAgency:export", []),
                            (None, "mt-agency-transition", "", "", "", "asset:metrologyAgency:transition", []),
                        ],
                    ),
                    (
                        "menu.metrologyStrong",
                        "MetrologyStrong",
                        "/asset/metrology/strong",
                        "asset/MetrologyStrongList",
                        "Stamp",
                        "asset:metrologyStrong:list",
                        [
                            (None, "mt-strong-create", "", "", "", "asset:metrologyStrong:create", []),
                            (None, "mt-strong-edit", "", "", "", "asset:metrologyStrong:edit", []),
                            (None, "mt-strong-delete", "", "", "", "asset:metrologyStrong:delete", []),
                            (None, "mt-strong-export", "", "", "", "asset:metrologyStrong:export", []),
                            (None, "mt-strong-transition", "", "", "", "asset:metrologyStrong:transition", []),
                        ],
                    ),
                    (
                        "menu.metrologyChecks",
                        "MetrologyChecks",
                        "/asset/metrology/checks",
                        "asset/MetrologyCheckList",
                        "CircleCheck",
                        "asset:metrologyCheck:list",
                        [
                            (None, "mt-check-create", "", "", "", "asset:metrologyCheck:create", []),
                            (None, "mt-check-edit", "", "", "", "asset:metrologyCheck:edit", []),
                            (None, "mt-check-delete", "", "", "", "asset:metrologyCheck:delete", []),
                            (None, "mt-check-export", "", "", "", "asset:metrologyCheck:export", []),
                            (None, "mt-check-transition", "", "", "", "asset:metrologyCheck:transition", []),
                            (None, "mt-check-close", "", "", "", "asset:metrologyCheck:close", []),
                        ],
                    ),
                    (
                        "menu.metrologyUncertainty",
                        "MetrologyUncertainty",
                        "/asset/metrology/uncertainty",
                        "asset/MetrologyUncertaintyList",
                        "DataAnalysis",
                        "asset:metrologyUncertainty:list",
                        [
                            (None, "mt-unc-create", "", "", "", "asset:metrologyUncertainty:create", []),
                            (None, "mt-unc-edit", "", "", "", "asset:metrologyUncertainty:edit", []),
                            (None, "mt-unc-delete", "", "", "", "asset:metrologyUncertainty:delete", []),
                            (None, "mt-unc-transition", "", "", "", "asset:metrologyUncertainty:transition", []),
                        ],
                    ),
                    (
                        "menu.metrologyCrm",
                        "MetrologyCrm",
                        "/asset/metrology/crm",
                        "asset/MetrologyCrmList",
                        "Files",
                        "asset:metrologyCrm:list",
                        [
                            (None, "mt-crm-create", "", "", "", "asset:metrologyCrm:create", []),
                            (None, "mt-crm-edit", "", "", "", "asset:metrologyCrm:edit", []),
                            (None, "mt-crm-delete", "", "", "", "asset:metrologyCrm:delete", []),
                            (None, "mt-crm-export", "", "", "", "asset:metrologyCrm:export", []),
                            (None, "mt-crm-transition", "", "", "", "asset:metrologyCrm:transition", []),
                            (None, "mt-crm-review", "", "", "", "asset:metrologyCrm:review", []),
                        ],
                    ),
                    (
                        "menu.metrologyTrace",
                        "MetrologyTrace",
                        "/asset/metrology/trace",
                        "asset/MetrologyTraceList",
                        "Connection",
                        "asset:metrologyTrace:list",
                        [
                            (None, "mt-trace-create", "", "", "", "asset:metrologyTrace:create", []),
                            (None, "mt-trace-edit", "", "", "", "asset:metrologyTrace:edit", []),
                            (None, "mt-trace-delete", "", "", "", "asset:metrologyTrace:delete", []),
                        ],
                    ),
                    (
                        "menu.metrologyDetection",
                        "MetrologyDetection",
                        "/asset/metrology/detection",
                        "asset/MetrologyDetectionList",
                        "DataAnalysis",
                        "asset:metrologyDetection:list",
                        [
                            (None, "mt-det-create", "", "", "", "asset:metrologyDetection:create", []),
                            (None, "mt-det-edit", "", "", "", "asset:metrologyDetection:edit", []),
                            (None, "mt-det-delete", "", "", "", "asset:metrologyDetection:delete", []),
                            (None, "mt-det-export", "", "", "", "asset:metrologyDetection:export", []),
                        ],
                    ),
                    (
                        "menu.metrologyImpact",
                        "MetrologyImpact",
                        "/asset/metrology/impact",
                        "asset/MetrologyImpactList",
                        "Connection",
                        "asset:metrologyImpact:list",
                        [
                            (None, "mt-imp-create", "", "", "", "asset:metrologyImpact:create", []),
                            (None, "mt-imp-edit", "", "", "", "asset:metrologyImpact:edit", []),
                            (None, "mt-imp-export", "", "", "", "asset:metrologyImpact:export", []),
                        ],
                    ),
                    (
                        "menu.metrologyLifecycle",
                        "MetrologyLifecycle",
                        "/asset/metrology/lifecycle",
                        "asset/MetrologyLifecycleList",
                        "Setting",
                        "asset:metrologyLifecycle:list",
                        [
                            (None, "mt-life-create", "", "", "", "asset:metrologyLifecycle:create", []),
                            (None, "mt-life-edit", "", "", "", "asset:metrologyLifecycle:edit", []),
                            (None, "mt-life-delete", "", "", "", "asset:metrologyLifecycle:delete", []),
                            (None, "mt-life-export", "", "", "", "asset:metrologyLifecycle:export", []),
                            (None, "mt-life-transition", "", "", "", "asset:metrologyLifecycle:transition", []),
                        ],
                    ),
                ],
            ),
            (
                "menu.capacity",
                "ProductionCapacity",
                "/production/capacity",
                "production/CapacityBoard",
                "PieChart",
                "production:capacity:list",
                [],
            ),
        ],
    ),
    # 文件管理（企业文件与数字资产中枢）：独立顶层导航分区。
    # 复用原 KnowledgeDocuments / KnowledgeLinks / KnowledgeSettings 菜单行（name 不变 → 角色授权不丢），
    # 仅 reparent 到本分区（存量库跑 scripts/migrate_nav_zones.py 自动归位）；原 KnowledgeDocs 子目录迁空后下线。
    (
        "menu.fileManagement",
        "FileManagement",
        "",
        "",
        "FolderOpened",
        "",
        [
            (
                            "menu.knowledgeDocuments",
                            "KnowledgeDocuments",
                            "/knowledge/documents",
                            "knowledge/DocumentCenter",
                            "Collection",
                            "knowledge:document:list",
                            [
                                (None, "knowledge-doc-create", "", "", "", "knowledge:document:create", []),
                                (None, "knowledge-doc-edit", "", "", "", "knowledge:document:edit", []),
                                (None, "knowledge-doc-delete", "", "", "", "knowledge:document:delete", []),
                                (None, "knowledge-doc-share", "", "", "", "knowledge:document:share", []),
                                (None, "knowledge-doc-download", "", "", "", "knowledge:download", []),
                                (None, "knowledge-doc-preview", "", "", "", "knowledge:preview", []),
                                # B12：分类 / 空间管理并入文档中心页面，不再作为独立导航入口
                                (None, "knowledge-doc-category-list", "", "", "", "knowledge:category:list", []),
                                (None, "knowledge-doc-category-edit", "", "", "", "knowledge:category:edit", []),
                                (None, "knowledge-doc-space-list", "", "", "", "knowledge:space:list", []),
                                (None, "knowledge-doc-space-edit", "", "", "", "knowledge:space:edit", []),
                            ],
                                ),
            (
                "menu.filePermissions",
                "FilePermissions",
                "/knowledge/acl",
                "knowledge/AclCenter",
                "Key",
                "knowledge:acl:list",
                [
                    (None, "filehub-acl-edit", "", "", "", "knowledge:acl:edit", []),
                    (None, "filehub-acl-inspect", "", "", "", "knowledge:acl:inspect", []),
                ],
            ),
            (
                            "menu.knowledgeLinks",
                            "KnowledgeLinks",
                            "/knowledge/links",
                            "knowledge/ShareLinkList",
                            "Link",
                            "knowledge:link:list",
                            [
                                (None, "knowledge-link-create", "", "", "", "knowledge:link:create", []),
                                (None, "knowledge-link-delete", "", "", "", "knowledge:link:delete", []),
                            ],
                                ),
            (
                            "menu.knowledgeSettings",
                            "KnowledgeSettings",
                            "/knowledge/settings",
                            "admin/KnowledgeSettings",
                            "Setting",
                            "knowledge:setting:list",
                            [
                                (None, "knowledge-setting-edit", "", "", "", "knowledge:setting:edit", []),
                            ],
                                ),
        ],
    ),
    # 经营与协同：客户自助/在线委托/知识库
    (
        "menu.collaboration",
        "Collaboration",
        "",
        "",
        "Connection",
        "",
        [
            # 合作方门户是独立认证的独立 shell，菜单只做入口跳转（无前端组件）
            ("menu.portalHome", "PortalHome", "/portal", "", "User", "portal:self:view", []),
            (
                # 在线委托：门户 shell 内的下单页（/portal/orders），不走内部动态路由
                "menu.portalOrders",
                "PortalOrders",
                "/portal/orders",
                "",
                "Tickets",
                "portal:order:create",
                [],
            ),
            # 门户 · 模型中心项目进度（0.38.0）：客户只看得到自己的项目 / 里程碑 / 发运。
            # 与 PortalHome / PortalOrders 同口径 —— 隐藏菜单（见 HIDDEN_MENUS），
            # 门户权限走 `partner_user.perm_scope`（`project`），不走 sys_menu。
            (
                "menu.portalMcProjects",
                "PortalMcProjects",
                "/portal/mc/projects",
                "",
                "User",
                "portal:mc:project:list",
                [],
            ),
            (
                "menu.portalMcProjectDetail",
                "PortalMcProjectDetail",
                "/portal/mc/projects/:id",
                "",
                "User",
                "portal:mc:project:view",
                [],
            ),
            (
                "menu.portalMcMilestones",
                "PortalMcMilestones",
                "/portal/mc/milestones",
                "",
                "Flag",
                "portal:mc:milestone:list",
                [],
            ),
            (
                "menu.portalMcShipments",
                "PortalMcShipments",
                "/portal/mc/shipments",
                "",
                "Box",
                "portal:mc:shipment:list",
                [],
            ),
            (
                # 在线任务委托（B2）：委托单受理与派发
                "menu.entrustList",
                "EntrustList",
                "/task/entrusts",
                "task/EntrustList",
                "Tickets",
                "task:entrust:list",
                [
                    (None, "entrust-create", "", "", "", "task:entrust:create", []),
                    (None, "entrust-review", "", "", "", "task:entrust:review", []),
                    (None, "entrust-dispatch", "", "", "", "task:entrust:dispatch", []),
                    (None, "entrust-export", "", "", "", "task:entrust:export", []),
                ],
            ),
            (
                # 门户账号（B2）：客户自助账号 + 供应商投标账号（同一张 partner_user 表，页面内切视图）
                "menu.customerAccounts",
                "CustomerAccounts",
                "/crm/accounts",
                "crm/CustomerAccountList",
                "User",
                "crm:account:list",
                [
                    (None, "account-review", "", "", "", "crm:account:review", []),
                    (None, "account-edit", "", "", "", "crm:account:edit", []),
                    # 供应商投标账号（原 PartnerAccounts 菜单，已下线）：名字用 pa2-* 避开软删的旧 pa-* 行
                    (None, "pa2-list", "", "", "", "procurement:partner:list", []),
                    (None, "pa2-create", "", "", "", "procurement:partner:create", []),
                    (None, "pa2-edit", "", "", "", "procurement:partner:edit", []),
                    (None, "pa2-review", "", "", "", "procurement:partner:review", []),
                    (None, "pa2-delete", "", "", "", "procurement:partner:delete", []),
                ],
            ),
            (
                # 客户方人员备案（B2）：外来试验人员 / 跟踪支持人员登记审核
                "menu.partnerStaff",
                "PartnerStaff",
                "/crm/partner-staffs",
                "crm/PartnerStaffList",
                "Avatar",
                "crm:staff:list",
                [
                    (None, "staff-create", "", "", "", "crm:staff:create", []),
                    (None, "staff-review", "", "", "", "crm:staff:review", []),
                    (None, "staff-edit", "", "", "", "crm:staff:edit", []),
                    (None, "staff-export", "", "", "", "crm:staff:export", []),
                    # 证件号明文唯一出口（P1-3）—— 独立权限码，不随 staff:list / staff:edit 派发
                    (None, "staff-idno", "", "", "", "crm:staff:idno", []),
                ],
            ),
            (
                "menu.knowledge",
                "KnowledgeBase",
                "/ai/knowledge",
                "ai/KnowledgeAsk",
                "Collection",
                "ai:knowledge:view",
                [],
            ),
        ],
    ),
    # 流程与人事（0.71.0 合并）：原「流程与办公」（OaSystem）与「行政人事」（HrSystem）两区合并。
    # HrSystem 目录迁空后下线（REMOVED_MENUS + RETIRE_ONLY_IF_EMPTY）；子菜单 name / path /
    # 权限码全部未动，角色授权与深链不受影响。目录 name 保留 OaSystem（S1 会议虚拟菜单按
    # name 注入本区，角色导航预设 openZone 也按 name 匹配）。
    # 子项排序：待办优先 → 申请链（发起 → 跟踪 → 专项作业）→ 消息接收；
    # 人事段：员工日常（工时填报 → 统计）→ 档案与事务 → 组织主数据（架构 → 岗位）→ 合规（授权）。
    (
        "menu.workflowHr",
        "OaSystem",
        "",
        "",
        "Stamp",
        "",
        [
            # 流程待办：原顶层隐藏菜单，解除隐藏并迁入本区
            ("menu.approval", "ApprovalCenter", "/approval", "approval/TodoList", "Stamp", "approval:view", [
                # 跨实例查看：详情可见性不再复用 approval:view（biz_user 默认持有 → 越权），
                # 只有显式授予本权限点的角色（安保/合规、流程管理员）能看全部审批单。
                (None, "approval-view-all", "", "", "", "approval:view:all", []),
            ]),
            ("menu.oaApply", "OaApply", "/oa/apply", "oa/ApplyForm", "Promotion", "oa:apply", []),
            ("menu.oaMy", "OaMy", "/oa/my", "oa/MyInstances", "Document", "oa:my", []),
            # 作业申请（叉车/吊装/高处/动火）：权限码独立，避免与新申请的 oa:apply 撞车
            ("menu.workApply", "WorkApply", "/oa/work-apply", "oa/WorkApplyList", "Tools", "oa:workapply:list", [
                (None, "workapply-create", "", "", "", "oa:workapply:create", []),
            ]),
            ("menu.messages", "Messages", "/messages", "message/MessageCenter", "Bell", "message:center:view", []),
            # —— 以下为原「行政人事」（HrSystem）子项，0.71.0 并入 ——
            (
                "menu.timesheetFill",
                "TimesheetFill",
                "/hr/timesheets",
                "hr/TimesheetFill",
                "AlarmClock",
                "hr:timesheet:list",
                [
                    (None, "timesheet-create", "", "", "", "hr:timesheet:create", []),
                    (None, "timesheet-submit", "", "", "", "hr:timesheet:submit", []),
                    (None, "timesheet-export", "", "", "", "hr:timesheet:list:export", []),
                ],
            ),
            (
                "menu.timesheetStats",
                "TimesheetStats",
                "/hr/timesheet-stats",
                "hr/TimesheetStats",
                "PieChart",
                "hr:timesheet:stats",
                [
                    (None, "timesheet-stats-export", "", "", "", "hr:timesheet:stats:export", []),
                ],
            ),
            (
                # 人员档案（B10-1）：员工一人一档（证件号加密，出参掩码）
                "menu.staff",
                "Staff",
                "/hr/staff",
                "hr/StaffList",
                "UserFilled",
                "hr:staff:list",
                [
                    (None, "hr-staff-create", "", "", "", "hr:staff:create", []),
                    (None, "hr-staff-edit", "", "", "", "hr:staff:edit", []),
                    (None, "hr-staff-export", "", "", "", "hr:staff:export", []),
                    (None, "hr-staff-idno", "", "", "", "hr:staff:idno", []),
                ],
            ),
            (
                # 人事事务（B10-1）：入职 / 调岗 / 离职 / 返聘 + 代理人（AB 角）
                "menu.hrEmployment",
                "HrEmployment",
                "/hr/employments",
                "hr/PersonnelAffairsList",
                "Switch",
                "hr:employment:list",
                [
                    (None, "hr-employment-create", "", "", "", "hr:employment:create", []),
                    (None, "hr-employment-edit", "", "", "", "hr:employment:edit", []),
                    (None, "hr-employment-submit", "", "", "", "hr:employment:submit", []),
                    (None, "hr-employment-effect", "", "", "", "hr:employment:effect", []),
                    (None, "hr-delegate-list", "", "", "", "hr:delegate:list", []),
                    (None, "hr-delegate-edit", "", "", "", "hr:delegate:edit", []),
                ],
            ),
            (
                # 组织架构（B10-1 / HR L1）：场所 → 部门树 + 岗位清单 + 变更轨迹。
                # 部门的**写入口仍是** /admin/depts（sys_dept 是全站唯一部门表），
                # 本菜单只承载 `hr:org:list` 权限点与前端入口。
                "menu.hrOrg",
                "HrOrg",
                "/hr/org",
                "hr/OrgStructureList",
                "OfficeBuilding",
                "hr:org:list",
                [],
            ),
            (
                # 岗位与说明书（B10-1）：岗位职责 / 任职要求 / 关键岗位标记 / A、B 角
                "menu.hrPosition",
                "HrPosition",
                "/hr/positions",
                "hr/PositionList",
                "Position",
                "hr:position:list",
                [
                    (None, "hr-position-create", "", "", "", "hr:position:create", []),
                    (None, "hr-position-edit", "", "", "", "hr:position:edit", []),
                ],
            ),
            (
                # 人员授权台账（B9-C3 / HR L2 授权管理）：合规 3.1「人员能力」的控制点
                "menu.authorization",
                "Authorizations",
                "/hr/authorizations",
                "hr/AuthorizationList",
                "Key",
                "hr:authorization:list",
                [
                    (None, "authorization-create", "", "", "", "hr:authorization:create", []),
                    (None, "authorization-edit", "", "", "", "hr:authorization:edit", []),
                    (None, "authorization-submit", "", "", "", "hr:authorization:submit", []),
                    (None, "authorization-approve", "", "", "", "hr:authorization:approve", []),
                    (None, "authorization-activate", "", "", "", "hr:authorization:activate", []),
                    (None, "authorization-revoke", "", "", "", "hr:authorization:revoke", []),
                    (None, "authorization-export", "", "", "", "hr:authorization:export", []),
                ],
            ),
            (
                "menu.trainingCourses",
                "TrainingCourses",
                "/hr/training-courses",
                "hr/TrainingCourseList",
                "Notebook",
                "hr:trainingCourse:list",
                [
                    (None, "hr-training-course-create", "", "", "", "hr:trainingCourse:create", []),
                    (None, "hr-training-course-edit", "", "", "", "hr:trainingCourse:edit", []),
                    (None, "hr-training-course-delete", "", "", "", "hr:trainingCourse:delete", []),
                ],
            ),
            (
                "menu.trainingRecords",
                "TrainingRecords",
                "/hr/training-records",
                "hr/TrainingRecordList",
                "CircleCheck",
                "hr:trainingRecord:list",
                [
                    (None, "hr-training-record-create", "", "", "", "hr:trainingRecord:create", []),
                    (None, "hr-training-record-edit", "", "", "", "hr:trainingRecord:edit", []),
                    (None, "hr-training-record-confirm", "", "", "", "hr:trainingRecord:confirm", []),
                    (None, "hr-training-record-auth", "", "", "", "hr:trainingRecord:auth", []),
                ],
            ),
            (
                "menu.learningGarden",
                "LearningGarden",
                "/hr/learning-garden",
                "hr/LearningGarden",
                "Collection",
                "hr:learning:list",
                [
                    (None, "hr-learning-create", "", "", "", "hr:learning:create", []),
                    (None, "hr-learning-review", "", "", "", "hr:learning:review", []),
                ],
            ),
        ],
    ),
    # 访客与安全：访客登记/区域权限/保密协议/安全巡检
    (
        "menu.visitorSafety",
        "VisitorSafety",
        "",
        "",
        "Lock",
        "",
        [
            (
                "menu.visit",
                "Visits",
                "/visitor/visits",
                "visitor/VisitList",
                "User",
                "visitor:visit:list",
                [
                    (None, "visit-create", "", "", "", "visitor:visit:create", []),
                    # 内网访客单「提交审批」（L17）：`registry.BINDINGS` 里的 `visitor_visit`
                    # 此前只对门户侧生效，内网创建的访客单是死条目 —— 只能走域内遗留审批链。
                    (None, "visit-submit", "", "", "", "visitor:visit:submit", []),
                    (None, "visit-review", "", "", "", "visitor:visit:review", []),
                    (None, "visit-checkin", "", "", "", "visitor:visit:checkin", []),
                    (None, "visit-export", "", "", "", "visitor:visit:export", []),
                    # 证件号明文唯一出口（P1-3）：访客单 / NDA / 黑名单三处共用。
                    # **刻意不放进 VISITOR_PERMS** —— 安保员日常核验用掩码值（前 4 后 4）
                    # 就够，明文查看属于职责分离里需要单独授权的动作。
                    (None, "visit-idno", "", "", "", "visitor:idno:view", []),
                ],
            ),
            (
                # 门岗看板（0.44.0）：对外自助预约落地后，大门需要「今天这批人 + 直接签到」的大字视图。
                # **只有 `visitor:guard:view` 一个权限码** —— 签到/签离复用 `visitor:visit:checkin`，
                # 纯门岗账号由管理员授权这两个码即可，不必给整套访客权限。
                "menu.visitorGuard",
                "VisitorGuard",
                "/visitor/guard",
                "visitor/GuardBoard",
                "UserFilled",
                "visitor:guard:view",
                [],
            ),
            (
                "menu.zone",
                "VisitorZones",
                "/visitor/zones",
                "visitor/ZoneList",
                "OfficeBuilding",
                "visitor:zone:list",
                [
                    (None, "zone-edit", "", "", "", "visitor:zone:edit", []),
                ],
            ),
            (
                "menu.nda",
                "VisitorNda",
                "/visitor/nda",
                "visitor/NdaList",
                "Memo",
                "visitor:nda:list",
                [
                    (None, "nda-sign", "", "", "", "visitor:nda:sign", []),
                ],
            ),
            (
                # 通行凭证（门禁 / 闸机 / 梯控核验）
                "menu.visitorCredential",
                "VisitorCredentials",
                "/visitor/credentials",
                "visitor/CredentialList",
                "Key",
                "visitor:credential:list",
                [
                    (None, "credential-verify", "", "", "", "visitor:credential:verify", []),
                    (None, "credential-edit", "", "", "", "visitor:credential:edit", []),
                ],
            ),
            (
                # VIP 通行卡（0.86.0）：办公室发放的长期卡（期限可跨月、客户自持）；
                # 门岗核验复用 `visitor:visit:checkin`，不新增核验权限码。
                "menu.vipPasses",
                "VipPasses",
                "/visitor/vip-passes",
                "visitor/VipPassList",
                "CreditCard",
                "visitor:vip:list",
                [
                    (None, "vip-create", "", "", "", "visitor:vip:create", []),
                    (None, "vip-edit", "", "", "", "visitor:vip:edit", []),
                    (None, "vip-delete", "", "", "", "visitor:vip:delete", []),
                ],
            ),
            (
                # 货运车辆登记（0.87.0）：双墩路大门，发货人 H5 扫码登记 → 门岗留存 → 收货人接车。
                # 门岗动作（留存/接车/离场）复用 `visitor:visit:checkin`；纯门岗账号另授本列表权限。
                "menu.freightRegisters",
                "FreightRegisters",
                "/visitor/freights",
                "visitor/FreightList",
                "Van",
                "visitor:freight:list",
                [
                    (None, "freight-create", "", "", "", "visitor:freight:create", []),
                    (None, "freight-edit", "", "", "", "visitor:freight:edit", []),
                    (None, "freight-delete", "", "", "", "visitor:freight:delete", []),
                ],
            ),
            (
                # 黑名单（闯入 / 尾随 / 失信人员禁止入内）
                "menu.visitorBlacklist",
                "VisitorBlacklist",
                "/visitor/blacklist",
                "visitor/BlacklistList",
                "Warning",
                "visitor:blacklist:list",
                [
                    (None, "blacklist-edit", "", "", "", "visitor:blacklist:edit", []),
                ],
            ),
            (
                # 合规审计日志（只读 + 应急报表导出，保留期 ≥180 天）
                "menu.visitorAudit",
                "VisitorAuditLogs",
                "/visitor/access-logs",
                "visitor/AccessLogList",
                "Document",
                "visitor:audit:list",
                [
                    (None, "audit-export", "", "", "", "visitor:audit:export", []),
                    (None, "audit-report", "", "", "", "visitor:audit:report", []),
                ],
            ),
            (
                # 样品 / 样车交接联动
                "menu.visitorHandover",
                "VisitorHandovers",
                "/visitor/handovers",
                "visitor/HandoverList",
                "Box",
                "visitor:handover:list",
                [
                    (None, "handover-create", "", "", "", "visitor:handover:create", []),
                ],
            ),
            (
                # 预警（滞留 / 闯入 / 尾随 / 越权）
                "menu.visitorAlert",
                "VisitorAlerts",
                "/visitor/alerts",
                "visitor/AlertList",
                "AlarmClock",
                "visitor:alert:list",
                [
                    (None, "alert-handle", "", "", "", "visitor:alert:handle", []),
                ],
            ),
            (
                "menu.inspection",
                "SafetyInspections",
                "/safety/inspections",
                "safety/InspectionList",
                "FirstAidKit",
                "safety:inspection:list",
                [
                    (None, "sf-inspection-create", "", "", "", "safety:inspection:create", []),
                    (None, "sf-inspection-edit", "", "", "", "safety:inspection:edit", []),
                    (None, "sf-inspection-delete", "", "", "", "safety:inspection:delete", []),
                    (None, "sf-inspection-submit", "", "", "", "safety:inspection:submit", []),
                    (None, "sf-hazard-list", "", "", "", "safety:hazard:list", []),
                    (None, "sf-hazard-create", "", "", "", "safety:hazard:create", []),
                    (None, "sf-hazard-rectify", "", "", "", "safety:hazard:rectify", []),
                    (None, "sf-hazard-verify", "", "", "", "safety:hazard:verify", []),
                ],
            ),
        ],
    ),
    # 用户反馈与产品建议 BBS（B13）：隐藏目录，仅承载开发者权限点（见 HIDDEN_MENUS 注释）
    (
        "menu.feedback",
        "Feedback",
        "",
        "",
        "ChatDotRound",
        "",
        [
            (None, "fb-triage", "", "", "", "feedback:triage:edit", []),
            (None, "fb-reply", "", "", "", "feedback:reply:create", []),
            (None, "fb-internal", "", "", "", "feedback:internal:view", []),
            (None, "fb-delete", "", "", "", "feedback:item:delete", []),
        ],
    ),
    (
        "menu.system",
        "System",
        "",
        "",
        "Setting",
        "",
        [
            (
                "menu.sysOrg",
                "SysOrg",
                "",
                "",
                "User",
                "",
                [
                    (
                        "menu.users",
                        "Users",
                        "/admin/users",
                        "admin/UserList",
                        "UserFilled",
                        "admin:user:list",
                        [
                            (None, "user-create", "", "", "", "admin:user:create", []),
                            (None, "user-edit", "", "", "", "admin:user:edit", []),
                            (None, "user-delete", "", "", "", "admin:user:delete", []),
                            (None, "user-export", "", "", "", "admin:user:list:export", []),
                        ],
                    ),
                    (
                        "menu.apiKeys",
                        "ApiKeys",
                        "/admin/api-keys",
                        "admin/ApiKeyList",
                        "Key",
                        "admin:api_key:list",
                        [
                            (None, "api-key-create", "", "", "", "admin:api_key:create", []),
                            (None, "api-key-edit", "", "", "", "admin:api_key:edit", []),
                            (None, "api-key-delete", "", "", "", "admin:api_key:delete", []),
                            # SSO 票据校验权限点：只授予服务账号的 API Key（见 docs/sso-meetingroom-design.md）
                            (None, "api-key-sso-verify", "", "", "", "auth:sso:verify", []),
                        ],
                    ),
                    (
                        "menu.roles",
                        "Roles",
                        "/admin/roles",
                        "admin/RoleList",
                        "Key",
                        "admin:role:list",
                        [
                            (None, "role-create", "", "", "", "admin:role:create", []),
                            (None, "role-edit", "", "", "", "admin:role:edit", []),
                            (None, "role-delete", "", "", "", "admin:role:delete", []),
                        ],
                    ),
                    (
                        "menu.depts",
                        "Depts",
                        "/admin/depts",
                        "admin/DeptList",
                        "OfficeBuilding",
                        "admin:dept:list",
                        [
                            (None, "dept-edit", "", "", "", "admin:dept:edit", []),
                        ],
                    ),
                    # 菜单管理（0.42.0 从「系统与审计」移入组织与权限）
                    (
                        "menu.menus",
                        "Menus",
                        "/admin/menus",
                        "admin/MenuList",
                        "Menu",
                        "admin:menu:list",
                        [
                            (None, "menu-create", "", "", "", "admin:menu:create", []),
                            (None, "menu-edit", "", "", "", "admin:menu:edit", []),
                            (None, "menu-delete", "", "", "", "admin:menu:delete", []),
                        ],
                    ),
                ],
            ),
            (
                "menu.sysData",
                "SysData",
                "",
                "",
                "Coin",
                "",
                [
                    (
                        "menu.dict",
                        "Dicts",
                        "/admin/dict",
                        "admin/DictList",
                        "Notebook",
                        "admin:dict:list",
                        [
                            (None, "dict-edit", "", "", "", "admin:dict:edit", []),
                        ],
                    ),
                    (
                        "menu.numbering",
                        "NumberRules",
                        "/admin/numbering",
                        "admin/NumberRuleList",
                        "Postcard",
                        "admin:numbering:list",
                        [
                            (None, "numbering-edit", "", "", "", "admin:numbering:edit", []),
                        ],
                    ),
                    (
                        "menu.flow",
                        "FlowDefs",
                        "/admin/flowdefs",
                        "admin/FlowDefList",
                        "Connection",
                        "admin:flow:list",
                        [
                            (None, "flow-edit", "", "", "", "admin:flow:edit", []),
                            # OA 表单设计并入统一流程设计页（页签），权限点挂这里供角色分配
                            (None, "oa-design", "", "", "", "oa:admin:design", []),
                        ],
                    ),
                    (
                        # E1：流程包 JSON 化导入导出（批量迁移用）
                        "menu.flowPackages",
                        "FlowPackageList",
                        "/admin/flowpackages",
                        "admin/FlowPackageList",
                        "CopyDocument",
                        "admin:flow:export",
                        [
                            (None, "flow-package-import", "", "", "", "admin:flow:import", []),
                        ],
                    ),
                    (
                        "menu.settings",
                        "Settings",
                        "/admin/settings",
                        "admin/SystemSettings",
                        "Tools",
                        "admin:setting:list",
                        [
                            (None, "setting-edit", "", "", "", "admin:setting:edit", []),
                        ],
                    ),
                    (
                        "menu.automation",
                        "Automation",
                        "/admin/automation",
                        "admin/AutomationSettings",
                        "Switch",
                        "admin:automation:list",
                        [
                            (None, "automation-edit", "", "", "", "admin:automation:edit", []),
                        ],
                    ),
                    # 邮箱验证码登录 + 域名白名单自动注册（B14）
                    (
                        "menu.emailLogin",
                        "EmailLogin",
                        "/admin/email-login",
                        "admin/EmailLoginSettings",
                        "Message",
                        "admin:email_login:list",
                        [
                            (None, "email-login-edit", "", "", "", "admin:email_login:edit", []),
                        ],
                    ),
                    # 全站上传设置中心（0.58.0）：总设置 + 分项设置（继承链）
                    (
                        "menu.uploadSettings",
                        "UploadSettings",
                        "/admin/upload-settings",
                        "admin/UploadSettings",
                        "Upload",
                        "admin:upload:list",
                        [
                            (None, "upload-settings-edit", "", "", "", "admin:upload:edit", []),
                        ],
                    ),
                ],
            ),
            # 审计与数据（0.42.0 新建）：审计 / 回收站 / 数据维护 / 变更日志 + OA 流程统计与处理
            (
                "menu.sysAudit",
                "SysAudit",
                "",
                "",
                "Files",
                "",
                [
                    (
                        "menu.audit",
                        "AuditLogs",
                        "/admin/audit",
                        "admin/AuditLogList",
                        "Memo",
                        "admin:audit:list",
                        [
                            # 写操作（锚定链头 / 查看审计缺口）必须与「读审计」分开：
                            # 只持 admin:audit:list 的人原本能 POST /audit-logs/anchor 往
                            # DB 之外写锚点文件 —— 那是「写」权限，不是「读」权限。
                            (None, "audit-manage", "", "", "", "admin:audit:manage", []),
                        ],
                    ),
                    # 全站回收站（B11）：所有删除动作的回收入口，保留期内禁止彻底删除
                    (
                        "menu.recycle",
                        "RecycleBin",
                        "/admin/recycle",
                        "admin/RecycleBinList",
                        "Delete",
                        "admin:recycle:list",
                        [
                            (None, "recycle-restore", "", "", "", "admin:recycle:restore", []),
                            (None, "recycle-purge", "", "", "", "admin:recycle:purge", []),
                            (None, "recycle-setting", "", "", "", "admin:recycle:setting", []),
                        ],
                    ),
                    (
                        "menu.maintenance",
                        "Maintenance",
                        "/admin/maintenance",
                        "admin/Maintenance",
                        "FirstAidKit",
                        "admin:backup:view",
                        [
                            (None, "backup-manage", "", "", "", "admin:backup:manage", []),
                            (None, "maintenance-purge", "", "", "", "admin:maintenance:purge", []),
                            # 记录时间修正：高危，仅超管（biz_perms 不含此项）
                            (None, "maintenance-retime", "", "", "", "admin:maintenance:retime", []),
                        ],
                    ),
                    # 变更日志（Keep a Changelog）：数据源 = 仓库根 CHANGELOG.md
                    (
                        "menu.changelog",
                        "Changelog",
                        "/admin/changelog",
                        "admin/ChangelogList",
                        "Tickets",
                        "admin:changelog:list",
                        [],
                    ),
                    (
                        "menu.oaFlowStats",
                        "OaFlowStats",
                        "/admin/oa/stats",
                        "oa/AdminStats",
                        "DataLine",
                        "oa:admin:stats",
                        [],
                    ),
                    (
                        "menu.oaFlowHandle",
                        "OaFlowHandle",
                        "/admin/oa/instances",
                        "oa/AdminInstances",
                        "Warning",
                        "oa:admin:handle",
                        [],
                    ),
                ],
            ),
            (
                "menu.aiCenter",
                "AiCenter",
                "",
                "",
                "MagicStick",
                "",
                [
                    (
                        "menu.aiUsage",
                        "AiUsage",
                        "/admin/ai/usage",
                        "admin/AiUsage",
                        "DataAnalysis",
                        "admin:ai:usage",
                        [
                            (None, "ai-usage-export", "", "", "", "admin:ai:usage:export", []),
                        ],
                    ),
                    (
                        "menu.aiSettings",
                        "AiSettings",
                        "/admin/ai/settings",
                        "admin/AiSettings",
                        "Operation",
                        "admin:ai:settings",
                        [],
                    ),
                    (
                        "menu.aiKnowledge",
                        "AiKnowledge",
                        "/admin/ai/knowledge",
                        "admin/AiKnowledge",
                        "Collection",
                        "admin:ai:knowledge",
                        [],
                    ),
                ],
            ),
        ],
    ),
]


def _menu_type(children, comp: str, perm: str, path: str) -> str:
    if perm and not comp and not path:
        return "button"
    if children and not comp:
        return "dir"
    return "menu"


# 编号规则业务类型目录（0.60.0）：编号规则页「新建规则」下拉与列表中文标签的数据源。
# 原 UI 写死 6 类（customer/contract/task/report/settlement/payment），其余 70+ 类
# 只能显示裸英文码、也无法从界面新建。字典与 NUMBER_RULES 种子同源维护
# （新增编号类型时：NUMBER_RULES 加规则 + 这里加标签）。
NUMBER_BIZ_LABELS: dict[str, str] = {
    "customer": "客户编号",
    "contract": "合同编号",
    "task": "任务编号",
    "entrust": "在线委托编号",
    "ops_item": "运营事项编号",
    "material_req": "物料申领编号",
    "report": "报告编号",
    "settlement": "结算单编号",
    "payment": "回款编号",
    "oa": "OA 单据编号",
    "purchase_request": "采购申请编号",
    "purchase_contract": "采购合同编号",
    "stock_in": "入库单编号",
    "stock_out": "出库单编号",
    "tender": "招标项目编号",
    "quotation": "销售报价编号",
    "asset_purchase_order": "资产采购订单编号",
    "asset_receipt": "到货验收单编号",
    "asset_count": "库存盘点单编号",
    "asset_prototype_loan": "样件借出单编号",
    "asset_tool_loan": "工具领用单编号",
    "asset_disposal": "资产处置单编号",
    "asset_bom": "BOM 编号",
    "inventory_item": "存货编码",
    "warehouse": "仓库编码",
    "warehouse_location": "库位编码",
    "prototype": "样车样件编码",
    "instrument": "计量器具编号",
    "calibration_plan": "校准计划编号",
    "metrology_send": "送检单编号",
    "metrology_agency": "计量机构编码",
    "calibration_exemption": "校准豁免单编号",
    "check_record": "期间核查记录编号",
    "check_template": "核查模板编号",
    "detection_task": "检测任务编号",
    "impact_trace": "影响追溯编号",
    "install_record": "安装验证单编号",
    "modification_order": "改装单编号",
    "uncertainty": "不确定度评定编号",
    "crm_issue": "标准物质领用单编号",
    "asset_resource": "资源编号",
    "resource_check": "资源盘点单编号",
    "visit": "来访单编号",
    "visitor_credential": "访客凭证编号",
    "visitor_handover": "样品交接单编号",
    "visitor_vip": "VIP 通行卡编号",
    "freight": "货运登记单编号",
    "visitor_nda": "保密协议编号",
    "production_plan": "排程方案编号",
    "production_schedule": "排程行编号",
    "project": "项目编号",
    "hr_authorization": "人员授权编号",
    "hr_employment": "人事事务编号",
    "equipment_alert": "设备预警编号",
    "safety_plan": "巡检计划编号",
    "safety_inspection": "巡检记录编号",
    "safety_hazard": "隐患编号",
    "feedback_post": "反馈单编号",
    "asset_file": "数模资产编号",
    "scan_check": "扫描比对编号",
    "clay_batch": "泥模批次编号",
    "work_order": "工单编号",
    "qms_inspection": "检验单编号",
    "change_request": "变更申请编号",
    "am_job": "增材作业编号",
    "coat_job": "喷涂作业编号",
    "kitting": "齐套单编号",
    "outsourcing": "外协单编号",
    "outsourcing_handover": "外协发料交接编号",
    "supplier_audit": "供应商审核单编号",
    "maint_order": "保养工单编号",
    "turntable_job": "转台作业编号",
    "nonconformity": "不合格品单编号",
    "capa": "纠正预防措施编号",
    "internal_audit": "内审编号",
    "shipment": "发运单编号",
    "shipment_leg": "发运运单段编号",
    "training_course": "培训课程编号",
    "training_record": "培训记录编号",
    "destroy_record": "销毁单编号",
    "oven_record": "烘箱记录编号",
    "waste_record": "废弃物记录编号",
    "energy_record": "能耗记录编号",
}

DICTS: dict[str, tuple[str, list[tuple[str, ...]]]] = {
    "biz_center": (
        "业务中心",
        [
            ("风洞中心", "Wind Tunnel Center", "wt", '{"bizBlock":"windtunnel_dept"}'),
            ("汽车模型加工中心", "Model Processing Center", "mc", '{"bizBlock":"model_center"}'),
            ("CFD仿真中心", "CFD Simulation Center", "cfd", '{"bizBlock":"cfd"}'),
            ("工程咨询", "Engineering Consulting", "consulting", '{"bizBlock":"consulting_dept"}'),
        ],
    ),
    "final_task_type": (
        "终任务类型",
        [
            (
                "风洞试验", "Wind Tunnel Test", "wt_test",
                '{"center":"wt","taskType":"windtunnel","roleGroup":"test"}',
            ),
            (
                "模型设计制作", "Model Design & Making", "mc_model",
                '{"center":"mc","taskType":"model","roleGroup":"model"}',
            ),
            (
                "样件与零部件加工", "Prototype & Parts", "mc_part",
                '{"center":"mc","taskType":"model","roleGroup":"model"}',
            ),
            (
                "CFD仿真分析", "CFD Simulation", "cfd_sim",
                '{"center":"cfd","taskType":"cfd","roleGroup":"sim"}',
            ),
            (
                "委外测试",
                "Outsourced Test",
                "outsource_test",
                '{"center":"","taskType":"outsource","roleGroup":"outsource"}',
            ),
            (
                "工程咨询",
                "Engineering Consulting",
                "consulting",
                '{"center":"consulting","taskType":"consulting","roleGroup":"consulting"}',
            ),
        ],
    ),
    "deliverable_category": (
        "交付物类别",
        [
            ("检测报告", "Test Report", "report"),
            ("实体模型", "Physical Model", "model"),
            ("数模文件", "Digital Model File", "cad"),
            ("试验与分析数据", "Test & Analysis Data", "data"),
            ("其他交付物", "Other Deliverable", "other"),
        ],
    ),
    # code: (name, [(label, label_en, value)...])
    "customer_type": (
        "客户类型",
        [
            ("企业单位", "Enterprise", "enterprise"),
            ("科研院所", "Research", "research"),
            ("政府机构", "Government", "government"),
            ("其他", "Other", "other"),
        ],
    ),
    "customer_grade": (
        "客户等级",
        [("A级", "Grade A", "A"), ("B级", "Grade B", "B"), ("C级", "Grade C", "C"), ("D级", "Grade D", "D")],
    ),
    "contract_type": (
        "合同类型",
        [
            ("检测校准合同", "Testing & Calibration", "testing"),
            ("销售合同", "Sales", "sales"),
            ("技术服务合同", "Technical Service", "service"),
            ("框架合同", "Framework", "framework"),
        ],
    ),
    # 合同盖章类型（FB202612170001 §四.12）：下拉必须来自字典/数据源，不写死选项。
    # 选项集与 OA「用章申请」表单的印章类型一致（公章/合同专用章/财务专用章/法人章），
    # 管理员可在「字典管理」里增改。**value 用中文本身**：存量合同 seal_type 是自由中文
    # 文本、AI 解析结果也是中文——value=中文才能与存量数据和解析结果对上（OA 用章表单同口径）。
    "contract_seal_type": (
        "合同盖章类型",
        [
            ("公章", "Official Seal", "公章"),
            ("合同专用章", "Contract Seal", "合同专用章"),
            ("财务专用章", "Finance Seal", "财务专用章"),
            ("法人章", "Legal Person Seal", "法人章"),
        ],
    ),
    # 岗位类型 / 关键岗位标记（0.59.8 会话反馈）：下拉字典化，不写死选项。
    # 种子值取自 hr/constants.py（单一来源），管理员可在「字典管理」增改；
    # 字典缺失时后端校验/出参回落内置常量（hr/org.py::dict_values / dict_label_map）。
    "hr_position_type": (
        "岗位类型",
        [(POSITION_TYPE_CN[k], POSITION_TYPE_EN[k], k) for k in POSITION_TYPES],
    ),
    "hr_position_key_role": (
        "关键岗位标记",
        [(KEY_ROLE_CN[k], KEY_ROLE_EN[k], k) for k in KEY_ROLES],
    ),
    # 部门类型 / 雇佣类型 / 学历（0.59.9 会话反馈）：同「任何下拉都有字典或内部数据源」原则。
    # ⚠ `hr_dept_type.site` 与 `hr_employ_type.part_time` 是**保留值**
    # （admin/router.py::RESERVED_DICT_VALUES，系统逻辑按字面值引用，不可删/停/改名）。
    "hr_dept_type": (
        "部门类型",
        [(DEPT_TYPE_CN[k], DEPT_TYPE_EN[k], k) for k in DEPT_TYPES],
    ),
    "hr_employ_type": (
        "雇佣类型",
        [(EMPLOY_TYPE_CN[k], EMPLOY_TYPE_EN[k], k) for k in EMPLOY_TYPES],
    ),
    "hr_education": (
        "学历",
        [(EDUCATION_CN[k], EDUCATION_EN[k], k) for k in EDUCATIONS],
    ),
    # 编号业务类型目录（0.60.0）：编号规则页下拉与列表标签数据源（NUMBER_BIZ_LABELS 同源）
    "numbering_biz_type": (
        "编号业务类型",
        [(NUMBER_BIZ_LABELS[k], "", k) for k in NUMBER_BIZ_LABELS],
    ),
    "task_type": (
        "任务类型",
        [
            ("工程咨询", "Engineering Consulting", "consulting"),
            ("模型加工中心", "Model Processing Center", "model"),
            # FB202612170001 §四.11：行业规范用语为「试验」（部门名「风洞试验部」、工序「风洞试验」），
            # 此前任务类型字典误写「风洞实验」，系统内术语不统一。value 不变（windtunnel）。
            ("风洞试验", "Wind Tunnel Test", "windtunnel"),
            ("CFD仿真", "CFD Simulation", "cfd"),
            ("委外测试", "Outsourced Testing", "outsource"),
        ],
    ),
    "entrust_type": (
        "委托类型",
        [
            ("仿真分析", "Simulation", "sim"),
            ("模型制作", "Model Making", "model"),
            ("试验测试", "Test", "test"),
            ("委外测试", "Outsourced Test", "outsource"),
        ],
    ),
    # —— B5 任务扩展字典 ——
    "task_role_group": (
        "任务角色分组",
        [
            ("仿真", "Simulation", "sim"),
            ("模型", "Model", "model"),
            ("试验", "Test", "test"),
            ("委外", "Outsourced", "outsource"),
        ],
    ),
    "task_process": (
        "任务工序",
        [
            ("需求评审", "Requirement Review", "demand_review"),
            ("方案设计", "Scheme Design", "design"),
            ("油泥制作", "Clay Model Making", "clay_model"),
            ("CNC加工", "CNC Machining", "cnc"),
            ("表面处理", "Surface Treatment", "surface"),
            ("模型装配", "Model Assembly", "assembly"),
            ("风洞试验", "Wind Tunnel Test", "wind_tunnel"),
            ("CFD仿真", "CFD Simulation", "cfd"),
            ("检测检验", "Inspection", "inspection"),
            ("报告编制", "Report Writing", "report"),
            ("委外加工", "Outsourced Machining", "outsource"),
            ("验收交付", "Acceptance & Delivery", "accept"),
        ],
    ),
    "task_dimension": (
        "七维资源维度",
        [
            ("人", "Personnel", "person"),
            ("机", "Equipment", "equipment"),
            ("料", "Material", "material"),
            ("法", "Method", "method"),
            ("环", "Environment", "env"),
            ("测", "Test Condition", "test"),
            ("安", "Safety", "safety"),
            ("样车", "Vehicle", "vehicle"),
        ],
    ),
    # 任务类型 → 默认负责人角色（extra = 角色编码）
    "task_owner_rule": (
        "任务默认负责人规则",
        [
            ("CFD仿真", "CFD Simulation", "cfd", "sim_engineer"),
            ("风洞试验", "Wind Tunnel Test", "windtunnel", "test_engineer"),
            ("模型加工中心", "Model Processing Center", "model", "model_engineer"),
            ("委外测试", "Outsourced Testing", "outsource", "outsource_specialist"),
        ],
    ),
    "partner_staff_type": (
        "外来人员类型",
        [
            ("试验人员", "Test Engineer", "tester"),
            ("支持人员", "Support Staff", "support"),
            ("见证专家", "Witness Expert", "witness"),
            ("厂商工程师", "Vendor Engineer", "vendor"),
        ],
    ),
    "visitor_type": (
        "访客类型",
        [
            ("客户", "Customer", "customer"),
            ("监管评审", "Regulator", "regulator"),
            ("供应商", "Supplier", "supplier"),
            ("快递", "Courier", "courier"),
            ("临时工", "Temp Worker", "temp"),
            ("外包维修", "Outsourced", "outsourced"),
            ("合作方", "Partner", "partner"),
            ("本单位员工", "Internal Staff", "staff"),
        ],
    ),
    "visitor_source": (
        "预约来源",
        [
            ("网页预约", "Web", "web"),
            ("微信预约", "WeChat", "wechat"),
            ("小程序预约", "Mini Program", "miniprogram"),
            ("员工邀请", "Staff Invite", "invite"),
            ("前台现场登记", "Front Desk", "onsite"),
            ("客户自助", "Customer Portal", "partner"),
        ],
    ),
    # 0.44.0 对外自助预约：证件类型（`vis_visit.id_no` 只存号码，类型此前无处落）
    "visitor_id_type": (
        "证件类型",
        [
            ("身份证", "ID Card", "idcard"),
            ("护照", "Passport", "passport"),
            ("港澳台通行证", "HK/Macau Permit", "hk_macau"),
            ("其他", "Other", "other"),
        ],
    ),
    "visitor_zone_type": (
        "区域类型",
        [
            ("公共接待区", "Public Area", "public"),
            ("访客接待区", "Welcome Area", "welcome"),
            ("样车接收区", "Sample Receiving", "sample"),
            ("试验区", "Test Area", "test"),
            ("准备区", "Preparation Area", "prepare"),
            ("生产加工区", "Production Area", "production"),
            ("工具仪器间", "Tool Room", "tool"),
            ("数据机房", "Data Center", "datacenter"),
        ],
    ),
    "biz_block": (
        "业务板块",
        [
            ("工程咨询部", "Consulting Dept", "consulting_dept"),
            ("模型加工中心", "Model Center", "model_center"),
            ("风洞试验部", "Wind Tunnel Dept", "windtunnel_dept"),
            ("CFD仿真中心", "CFD Simulation Center", "cfd"),
        ],
    ),
    "pay_cycle": (
        "结算周期",
        [("月结", "Monthly", "monthly"), ("季结", "Quarterly", "quarterly"), ("一次性", "One-time", "once")],
    ),
    "delivery_way": (
        "交付方式",
        [("报告", "Report", "report"), ("现场交付", "On-site", "onsite"), ("电子交付", "Electronic", "electronic")],
    ),
    "pay_type": (
        "到账方式",
        [
            ("网银", "Bank Transfer", "bank_transfer"),
            ("汇票", "Draft", "draft"),
            ("现金", "Cash", "cash"),
            ("POS", "POS", "pos"),
        ],
    ),
    "oa_category": (
        "OA 表单分类",
        [
            ("请假", "Leave", "leave"),
            ("报销", "Expense", "expense"),
            ("行政", "Administration", "admin"),
            ("其他", "Other", "other"),
            # E1：企业微信移植的 6 个模板分组
            ("业务管理", "Tickets", "wc_biz"),
            ("财务", "Money", "wc_fin"),
            ("行政（企微）", "Stamp", "wc_admin"),
            ("假勤", "Calendar", "wc_att"),
            ("人事", "User", "wc_hr"),
            ("其他（企微）", "Document", "wc_other"),
        ],
    ),
    "purchase_method": (
        "采购方式",
        [
            ("询价", "Inquiry", "inquiry"),
            ("单一来源", "Single Source", "single_source"),
            ("竞争性谈判", "Competitive Negotiation", "negotiation"),
            ("公开招标", "Public Bidding", "public_bid"),
        ],
    ),
    "supply_category": (
        "供应分类",
        [
            ("设备", "Equipment", "equipment"),
            ("耗材", "Consumable", "consumable"),
            ("服务", "Service", "service"),
            ("其他", "Other", "other"),
        ],
    ),
    "warehouse": (
        "仓库",
        [("一号仓库", "Warehouse 1", "wh1"), ("二号仓库", "Warehouse 2", "wh2")],
    ),
    "tender_method": (
        "招标方式",
        [("公开招标", "Public Tender", "public"), ("邀请招标", "Invited Tender", "invite")],
    ),
    "partner_attachment_category": (
        "往来单位附件分类",
        [
            ("营业执照", "Business License", "license"),
            ("资质证明", "Qualification", "qualification"),
            ("合同文件", "Contract File", "contract"),
            ("其他", "Other", "other"),
        ],
    ),
    "stock_category": (
        "存货类别",
        [
            ("原材料", "Raw Material", "raw"),
            ("备品备件", "Spare Part", "spare"),
            ("耗材", "Consumable", "consumable"),
            ("包装材料", "Packing Material", "packing"),
            # 模型中心（0.34.0）：样件 / 零件类存货
            ("样件", "Part", "part"),
            ("其他", "Other", "other"),
        ],
    ),
    "stock_reason": (
        "出入库原因",
        [
            ("采购入库", "Purchase", "purchase"),
            ("验收入库", "Receipt", "receipt"),
            ("盘点调整", "Stock Count", "count"),
            ("领用出库", "Borrow", "borrow"),
            ("归还入库", "Return", "return"),
            ("报废出库", "Scrap", "scrap"),
            ("手工登记", "Manual", "manual"),
        ],
    ),
    "prototype_kind": (
        "样件类型",
        [
            ("样车", "Vehicle", "vehicle"),
            ("样件", "Part", "part"),
            ("样机", "Prototype", "prototype"),
            ("其他", "Other", "other"),
        ],
    ),
    "asset_category": (
        "资产类别",
        [
            ("设备", "Equipment", "equipment"),
            ("车辆", "Vehicle", "vehicle"),
            ("家具", "Furniture", "furniture"),
            ("仪器仪表", "Instrument", "instrument"),
            ("软件", "Software", "software"),
            ("其他", "Other", "other"),
        ],
    ),
    "depreciation_method": (
        "折旧方法",
        [
            ("平均年限法", "Straight Line", "straight_line"),
            ("双倍余额递减法", "Double Declining", "double_declining"),
            ("年数总和法", "Sum of Years", "sum_of_years"),
        ],
    ),
    "disposal_type": (
        "处置方式",
        [
            ("报废", "Scrap", "scrap"),
            ("出售", "Sell", "sell"),
            ("捐赠", "Donate", "donate"),
            ("调拨", "Transfer", "transfer"),
        ],
    ),
    # —— 模型中心（0.34.0）——
    # 取值一律**英文码 + 中文标签**：规格里的中文枚举（`设计/数模`、`绿区`、`让步接收` …）
    # 只作标签来源，绝不落库 —— 中文枚举值一旦漂移（规格里就有 `完成` / `待接收` 这类
    # 字典中根本不存在的词）就无法用机械手段发现。
    "mc_secrecy_level": (
        "保密等级",
        [
            ("公开", "Public", "public"),
            ("内部", "Internal", "internal"),
            ("机密", "Confidential", "secret"),
            ("高密", "Top Secret", "top_secret"),
        ],
    ),
    "mc_project_type": (
        "模型中心项目类型",
        [
            ("整车油泥模型制作", "Full Clay Model", "clay_full"),
            ("展车改制", "Show Car Modification", "showcar_mod"),
            ("样件制作", "Prototype Part", "prototype_part"),
        ],
    ),
    "mc_cooperation_status": (
        "客户合作状态",
        [
            ("合作中", "Active", "active"),
            ("暂停", "Suspended", "suspended"),
            ("已终止", "Terminated", "terminated"),
        ],
    ),
    "mc_supplier_admit_status": (
        "供应商准入状态",
        [
            ("待准入", "Pending", "pending"),
            ("合格", "Qualified", "qualified"),
            ("限用", "Limited", "limited"),
            ("停用", "Disabled", "disabled"),
        ],
    ),
    "supplier_cert_type": (
        "供应商证照类型",
        [
            ("营业执照", "Business License", "business_license"),
            ("ISO 9001", "ISO 9001", "iso9001"),
            ("IATF 16949", "IATF 16949", "iatf16949"),
            ("CNAS 认可", "CNAS Accreditation", "cnas"),
            ("CMA 资质认定", "CMA Certification", "cma"),
            ("其他证照", "Other Certificate", "other"),
        ],
    ),
    "supplier_audit_type": (
        "供应商审核类型",
        [
            ("供方自评", "Self Assessment", "self"),
            ("文件评审", "Document Review", "doc"),
            ("现场考察", "Field Visit", "field"),
            ("体系/能力审核", "System & Capability Audit", "system"),
            ("定期复评", "Periodic Review", "periodic"),
        ],
    ),
    "supplier_lifecycle": (
        "供应商 13 态生命周期",
        [
            ("潜在/线索", "Lead", "LEAD"),
            ("已注册", "Registered", "REGISTERED"),
            ("已自评", "Self Assessed", "SELF_ASSESSED"),
            ("资料审核中", "Doc Review", "DOC_REVIEW"),
            ("现场考察中", "Field Visit", "FIELD_VISIT"),
            ("能力审核中", "System Audit", "SYSTEM_AUDIT"),
            ("整改中", "Rectifying", "RECTIFYING"),
            ("入库审批中", "Approving", "APPROVING"),
            ("合格供方(在册)", "Qualified", "QUALIFIED"),
            ("年度/周期复评", "Review", "REVIEW"),
            ("暂停(新业务受限)", "Suspended", "SUSPENDED"),
            ("冻结(暂停全部业务)", "Frozen", "FROZEN"),
            ("淘汰/黑名单", "Eliminated", "ELIMINATED"),
        ],
    ),
    "mes_os_node": (
        "外协可选扩展节点",
        [
            ("不合格/返工闭环", "NC / Rework Handling", "nc_handle"),
            ("供方资质预审", "Supplier Pre-audit", "pre_audit"),
            ("第三方检测", "Third-party Testing", "third_party_test"),
        ],
    ),
    "mc_phase": (
        "工序阶段",
        [
            ("设计/数模", "Design / CAD", "design"),
            ("加工/制作", "Machining / Making", "process"),
            ("评审/整改", "Review / Rectification", "review"),
            ("发运", "Shipment", "ship"),
        ],
    ),
    "mc_rate_category": (
        "费率类别",
        [("人员", "Personnel", "person"), ("设备", "Equipment", "equipment")],
    ),
    "mc_cost_type": (
        "成本类型",
        [
            ("人工", "Labor", "labor"),
            ("机时", "Machine", "machine"),
            ("材料", "Material", "material"),
            ("外协", "Outsourced", "outsourced"),
            ("其他", "Other", "other"),
        ],
    ),
    "mc_bom_type": (
        "BOM 类型",
        [
            ("基础车", "Base Vehicle", "base_vehicle"),
            ("改制件", "Modified Part", "mod_part"),
            ("外购样件", "Purchased Sample", "purchased_sample"),
            ("试制 BOM", "Trial BOM", "trial"),
        ],
    ),
    "mc_source_type": (
        "BOM 行来源",
        [
            ("通用件", "Common Part", "common"),
            ("替换件", "Replacement", "replacement"),
            ("定制件", "Custom Part", "custom"),
        ],
    ),
    "mc_inspect_status": (
        "物料检验状态",
        [
            ("未检", "Not Inspected", "none"),
            ("待检", "Pending", "pending"),
            ("检验中", "Inspecting", "inspecting"),
            ("已判定", "Judged", "judged"),
        ],
    ),
    "mc_tool_type": (
        "刀具类型",
        [
            ("铣刀", "End Mill", "mill"),
            ("钻头", "Drill", "drill"),
            ("磨具", "Grinding Tool", "grind"),
            ("其他", "Other", "other"),
        ],
    ),
    "mc_inspection_type": (
        "检验类型",
        [
            ("来料", "Incoming (IQC)", "iqc"),
            ("首件", "First Article", "first_article"),
            ("过程", "In Process", "process"),
            ("终检", "Final", "final"),
            ("三坐标", "CMM", "cmm"),
        ],
    ),
    "mc_disposition": (
        "不合格处置方式",
        [
            ("返工", "Rework", "rework"),
            ("返修", "Repair", "repair"),
            ("让步接收", "Concession", "concession"),
            ("降级使用", "Downgrade", "downgrade"),
            ("报废", "Scrap", "scrap"),
            # 0.37.0 追加：来料检验判「退货」是外协/采购件的常态处置，
            # 且它是 E09「检验判定 → 生成 NCR」的三个触发处置之一。
            ("退货", "Return", "return"),
        ],
    ),
    "mc_zone_level": (
        "安全分区",
        [
            ("绿区", "Green Zone", "green"),
            ("黄区", "Yellow Zone", "yellow"),
            ("红区", "Red Zone", "red"),
            ("白区", "White Zone", "white"),
        ],
    ),
    "mc_access_method": (
        "准入方式",
        [
            ("刷卡", "Card", "card"),
            ("人脸", "Face", "face"),
            ("指纹", "Fingerprint", "fingerprint"),
            ("双人验证", "Dual Verification", "dual"),
        ],
    ),
    "mc_device_surrender": (
        "手机/相机管控",
        [
            ("必须寄存", "Must Deposit", "must_deposit"),
            ("镜头遮盖", "Lens Cover", "lens_cover"),
            ("无需", "Not Required", "none"),
        ],
    ),
    "mc_device_deposited": (
        "手机寄存",
        [("是", "Yes", "yes"), ("否", "No", "no")],
    ),
    "mc_price_source": (
        "单价来源",
        [
            ("协议价", "Agreement Price", "agreement"),
            ("询价", "Inquiry", "inquiry"),
            ("单一来源", "Single Source", "single_source"),
        ],
    ),
    "mc_demand_source": (
        "采购需求来源",
        [
            ("项目 WBS", "Project WBS", "project_wbs"),
            ("齐套缺口", "Kitting Gap", "kitting_gap"),
            ("安全库存", "Safety Stock", "safety_stock"),
            ("临时急件", "Urgent", "urgent"),
            ("外协加工", "Outsourcing", "outsourcing"),
        ],
    ),
    "mc_material_category": (
        "物料类别",
        [
            ("油泥", "Clay", "clay"),
            ("泡沫料", "Foam", "foam"),
            ("木芯料", "Wood Core", "wood_core"),
            ("铝板", "Aluminum Sheet", "aluminum"),
            ("涂料", "Paint", "paint"),
            ("标准件", "Standard Part", "standard"),
            ("刀具", "Tool", "tool"),
            ("耗材", "Consumable", "consumable"),
        ],
    ),
    "mc_waste_type": (
        "危废类型",
        [
            ("废油泥", "Waste Clay", "clay"),
            ("废漆渣", "Paint Sludge", "paint"),
            ("废溶剂", "Waste Solvent", "solvent"),
            ("除尘粉料", "Dust Powder", "dust"),
        ],
    ),
    "mc_energy_scope": (
        "能耗分项",
        [
            ("电", "Electricity", "electricity"),
            ("水", "Water", "water"),
            ("气", "Gas", "gas"),
            ("压缩空气", "Compressed Air", "compressed_air"),
        ],
    ),
    "mc_check_result": (
        "校验结果",
        [
            ("通过", "Pass", "pass"),
            ("不通过", "Fail", "fail"),
            ("警告", "Warning", "warn"),
        ],
    ),
    # —— 模型中心（0.35.0）：评审结论 / 成本来源 ——
    # 评审**轮次状态**（open/closed）与评审**意见状态**（open/closed）是状态机值，
    # 标签登记在 `modelcenter/status_canon.py`；这里只放不是状态机的业务枚举。
    "mc_review_conclusion": (
        "评审结论",
        [
            ("待确认", "Pending", "pending"),
            ("通过", "Pass", "pass"),
            ("有条件通过", "Conditional Pass", "conditional"),
            ("不通过", "Fail", "fail"),
        ],
    ),
    "mc_cost_source": (
        "成本来源",
        [
            ("报价基线", "Quote Baseline", "quote"),
            ("工时填报", "Timesheet", "timesheet"),
            ("工单", "Work Order", "work_order"),
            ("外协", "Outsourcing", "outsourcing"),
            ("人工录入", "Manual", "manual"),
        ],
    ),
    # —— 0.45.0 计量与校准 ——
    "metrology_category": (
        "计量类别",
        [
            ("检定", "Verification", "verify"),
            ("校准", "Calibration", "calibrate"),
            ("验证", "Check", "check"),
        ],
    ),
    "metrology_trace_type": (
        "溯源方式",
        [
            ("外校", "External", "external"),
            ("自校", "Self", "self"),
            ("免校", "Exempt", "exempt"),
        ],
    ),
    "metrology_conclusion": (
        "证书结论",
        [
            ("合格", "Qualified", "qualified"),
            ("限用", "Limited", "limited"),
            ("不合格", "Unqualified", "unqualified"),
        ],
    ),
    "metrology_agency_type": (
        "机构类型",
        [
            ("校准机构", "Calibration Body", "calibration"),
            ("检测机构", "Testing Body", "testing"),
            ("维保服务商", "Maintenance Vendor", "maintenance"),
            ("备件供应", "Parts Supplier", "parts"),
        ],
    ),
    "metrology_qual_type": (
        "资质类型",
        [
            ("CNAS", "CNAS", "CNAS"),
            ("CMA", "CMA", "CMA"),
            ("法定机构", "Legal Metrology", "LEGAL"),
            ("ISO 17025", "ISO 17025", "ISO17025"),
        ],
    ),
    "metrology_rating": (
        "机构评级",
        [("A", "A", "A"), ("B", "B", "B"), ("C", "C", "C")],
    ),
    "metrology_status": (
        "计量状态",
        [
            ("合格", "Qualified", "qualified"),
            ("准用", "Limited", "limited"),
            ("停用", "Stopped", "stopped"),
            ("待检", "Pending", "pending"),
        ],
    ),
    "metrology_resource_status": (
        "资源生命周期",
        [
            ("在用", "In Use", "in_use"),
            ("准用", "Limited", "limited"),
            ("维修中", "Repairing", "repairing"),
            ("待修", "To Repair", "to_repair"),
            ("计划维保", "Planned Maintenance", "planned_maint"),
            ("停用/封存", "Sealed", "sealed"),
            ("闲置", "Idle", "idle"),
            ("待校准", "To Calibrate", "to_calibrate"),
            ("待验收", "To Accept", "to_accept"),
            ("改造中", "Renovating", "renovating"),
            ("待报废", "To Scrap", "to_scrap"),
            ("已报废", "Scrapped", "scrapped"),
        ],
    ),
    "metrology_check_result": (
        "期间核查结论",
        [("合格", "Pass", "pass"), ("偏离", "Deviate", "deviate"), ("不合格", "Fail", "fail")],
    ),
    "metrology_uncertainty_status": (
        "不确定度状态",
        [
            ("草稿", "Draft", "draft"),
            ("审核中", "Reviewing", "reviewing"),
            ("已生效", "Effective", "effective"),
            ("已作废", "Void", "void"),
        ],
    ),
    "metrology_crm_status": (
        "标准物质状态",
        [("正常", "Active", "active"), ("已过期", "Expired", "expired"), ("停用", "Disabled", "disabled")],
    ),
    "metrology_trace_node_type": (
        "溯源节点类型",
        [
            ("器具", "Instrument", "instrument"),
            ("校准机构", "Organization", "org"),
            ("社会公用标准", "Public Standard", "std"),
            ("国家基准", "National Standard", "national"),
        ],
    ),
    "metrology_distribution": (
        "不确定度分布",
        [
            ("正态", "Normal", "normal"),
            ("矩形", "Rectangular", "rect"),
            ("三角形", "Triangular", "triangular"),
            ("U 形", "U-shaped", "u_shape"),
            ("其他", "Other", "other"),
        ],
    ),
}

NUMBER_RULES = [
    # 字段序：biz_type, category_key, prefix, year/month/day_digits, seq_len, seq_start, separator, reset_cycle, example
    ("customer", "", "CC", 0, 0, 0, 5, 1, "", "none", "CC00001"),
    ("contract", "", "HT", 4, 2, 2, 4, 1, "", "daily", "HT202610090001"),
    # 分类映射示例：检测校准类合同单独编号
    ("contract", "testing", "JC", 4, 2, 2, 4, 1, "", "daily", "JC202610090001"),
    ("task", "", "RW", 4, 2, 2, 4, 1, "", "daily", "RW202610090001"),
    ("entrust", "", "WT", 4, 2, 2, 4, 1, "", "daily", "WT202611210001"),
    ("ops_item", "", "SX", 4, 2, 2, 4, 1, "", "daily", "SX202612290001"),
    ("material_req", "", "SL", 4, 2, 2, 4, 1, "", "daily", "SL202612290001"),
    ("report", "", "BG", 4, 2, 2, 4, 1, "", "daily", "BG202610090001"),
    ("settlement", "", "HK", 4, 2, 2, 4, 1, "", "daily", "HK202610090001"),
    ("payment", "", "DZ", 4, 2, 2, 4, 1, "", "daily", "DZ202610090001"),
    ("oa", "", "OA", 4, 2, 2, 4, 1, "", "daily", "OA202610090001"),
    ("purchase_request", "", "PR", 4, 2, 2, 4, 1, "", "daily", "PR202610090001"),
    ("purchase_contract", "", "CG", 4, 2, 2, 4, 1, "", "daily", "CG202610090001"),
    ("stock_in", "", "RK", 4, 2, 2, 4, 1, "", "daily", "RK202610090001"),
    ("stock_out", "", "CK", 4, 2, 2, 4, 1, "", "daily", "CK202610090001"),
    ("tender", "", "ZB", 4, 2, 2, 4, 1, "", "daily", "ZB202610090001"),
    ("quotation", "", "BJ", 4, 2, 2, 4, 1, "", "daily", "BJ202610090001"),
    # 资产与库存域单号
    ("asset_purchase_order", "", "PO", 4, 2, 2, 4, 1, "", "daily", "PO202611210001"),
    ("asset_receipt", "", "YS", 4, 2, 2, 4, 1, "", "daily", "YS202611210001"),
    ("asset_count", "", "PD", 4, 2, 2, 4, 1, "", "daily", "PD202611210001"),
    ("asset_prototype_loan", "", "LJ", 4, 2, 2, 4, 1, "", "daily", "LJ202611210001"),
    ("asset_tool_loan", "", "LY", 4, 2, 2, 4, 1, "", "daily", "LY202611210001"),
    ("asset_disposal", "", "CZ", 4, 2, 2, 4, 1, "", "daily", "CZ202611210001"),
    ("asset_bom", "", "BM", 4, 2, 2, 4, 1, "", "daily", "BM202611210001"),
    # 0.61.0 主数据编码自动发号（存货/仓库/库位/样车样件）：纯流水不带日期位，
    # 创建时一律自动发放、客户端传号被忽略、更新不可改（人工编码通道封死）。
    # 员工工号按用户决策暂留人工（人员不多）。
    ("inventory_item", "", "WL", 0, 0, 0, 4, 1, "", "none", "WL0001"),
    ("warehouse", "", "CK", 0, 0, 0, 4, 1, "", "none", "CK0001"),
    ("warehouse_location", "", "KW", 0, 0, 0, 4, 1, "", "none", "KW0001"),
    ("prototype", "", "YC", 0, 0, 0, 4, 1, "", "none", "YC0001"),
    # 资产计量与校准（0.45.0）：器具 / 计划 / 送检 / 机构 / 豁免 / 期间核查 / 不确定度 / 标准物质领用
    ("instrument", "", "JL", 2, 0, 0, 4, 1, "-", "yearly", "JL-26-0001"),
    ("calibration_plan", "", "JD", 2, 0, 0, 4, 1, "-", "yearly", "JD-26-0001"),
    ("metrology_send", "", "SJ", 2, 0, 0, 4, 1, "-", "yearly", "SJ-26-0001"),
    ("metrology_agency", "", "JG", 2, 0, 0, 4, 1, "-", "yearly", "JG-26-0001"),
    ("calibration_exemption", "", "MC", 2, 0, 0, 4, 1, "-", "yearly", "MC-26-0001"),
    ("check_record", "", "HC", 2, 0, 0, 4, 1, "-", "yearly", "HC-26-0001"),
    ("check_template", "", "MB", 2, 0, 0, 4, 1, "-", "yearly", "MB-26-0001"),
    ("detection_task", "", "DT", 2, 0, 0, 4, 1, "-", "yearly", "DT-26-0001"),
    ("impact_trace", "", "YX", 2, 0, 0, 4, 1, "-", "yearly", "YX-26-0001"),
    ("install_record", "", "AZ", 2, 0, 0, 4, 1, "-", "yearly", "AZ-26-0001"),
    ("modification_order", "", "GG", 2, 0, 0, 4, 1, "-", "yearly", "GG-26-0001"),
    ("uncertainty", "", "BD", 2, 0, 0, 4, 1, "-", "yearly", "BD-26-0001"),
    ("crm_issue", "", "CQ", 2, 0, 0, 4, 1, "-", "yearly", "CQ-26-0001"),
    ("asset_resource", "", "RS", 2, 0, 0, 4, 1, "-", "yearly", "RS-26-0001"),
    # 0.48.0 资源扫码盘点
    ("resource_check", "", "ZD", 2, 0, 0, 4, 1, "-", "yearly", "ZD-26-0001"),
    # 访客与安全域单号
    ("visit", "", "VT", 4, 2, 2, 4, 1, "", "daily", "VT202611210001"),
    ("visitor_credential", "", "VC", 4, 2, 2, 4, 1, "", "daily", "VC202611210001"),
    ("visitor_handover", "", "SH", 4, 2, 2, 4, 1, "", "daily", "SH202611210001"),
    ("visitor_nda", "", "ND", 4, 2, 2, 4, 1, "", "daily", "ND202611210001"),
    # VIP 通行卡（0.86.0）：办公室发放的长期卡，编号仍按日取号
    ("visitor_vip", "", "VP", 4, 2, 2, 4, 1, "", "daily", "VP202612200001"),
    # 货运车辆登记（0.87.0）：双墩路大门发货人扫码登记
    ("freight", "", "HY", 4, 2, 2, 4, 1, "", "daily", "HY202612200001"),
    # 生产排程与项目域单号（B5）
    ("production_plan", "", "PL", 4, 2, 2, 4, 1, "", "daily", "PL202611210001"),
    ("production_schedule", "", "SC", 4, 2, 2, 4, 1, "", "daily", "SC202611210001"),
    ("project", "", "PJ", 4, 2, 2, 4, 1, "", "daily", "PJ202611210001"),
    # 人事行政域单号（B9-C3 人员授权）
    ("hr_authorization", "", "AU", 4, 2, 2, 4, 1, "", "daily", "AU202611230001"),
    # 人事事务单号（B10-1 入职/调岗/离职/返聘）
    ("hr_employment", "", "EM", 4, 2, 2, 4, 1, "", "daily", "EM202611230001"),
    # 设备台账与预警单号（B6 设备预警 / 能耗）
    ("equipment_alert", "", "YJ", 4, 2, 2, 4, 1, "", "daily", "YJ202611260001"),
    # 安全巡检域单号（B8 巡检计划 / 巡检记录 / 隐患）
    ("safety_plan", "", "JH", 4, 2, 2, 4, 1, "", "daily", "JH202611260001"),
    ("safety_inspection", "", "XJ", 4, 2, 2, 4, 1, "", "daily", "XJ202611260001"),
    ("safety_hazard", "", "YH", 4, 2, 2, 4, 1, "", "daily", "YH202611260001"),
    # 用户反馈单号（B13，每条反馈一个 case）
    ("feedback_post", "", "FB", 4, 2, 2, 4, 1, "", "daily", "FB202612120001"),
    # —— 模型中心（0.34.0）：22 条，格式统一为「前缀-两位年-四位流水」→ AF-26-0001 ——
    # 前缀与既有 37 条逐一核对过，无冲突（SC 已被排程占用 → 扫描比对用 SM；
    # SH 已被访客交接占用 → 发运用 FY）。门禁流水（AC）与所有物理/工件编码**不发号**。
    ("asset_file", "", "AF", 2, 0, 0, 4, 1, "-", "yearly", "AF-26-0001"),
    ("scan_check", "", "SM", 2, 0, 0, 4, 1, "-", "yearly", "SM-26-0001"),
    ("clay_batch", "", "CB", 2, 0, 0, 4, 1, "-", "yearly", "CB-26-0001"),
    ("work_order", "", "WO", 2, 0, 0, 4, 1, "-", "yearly", "WO-26-0001"),
    ("qms_inspection", "", "QC", 2, 0, 0, 4, 1, "-", "yearly", "QC-26-0001"),
    ("qms_inspection", "iqc", "IQC", 2, 0, 0, 4, 1, "-", "yearly", "IQC-26-0001"),
    ("change_request", "", "ECR", 2, 0, 0, 4, 1, "-", "yearly", "ECR-26-0001"),
    ("am_job", "", "AM", 2, 0, 0, 4, 1, "-", "yearly", "AM-26-0001"),
    ("coat_job", "", "CJ", 2, 0, 0, 4, 1, "-", "yearly", "CJ-26-0001"),
    ("kitting", "", "KT", 2, 0, 0, 4, 1, "-", "yearly", "KT-26-0001"),
    ("outsourcing", "", "OS", 2, 0, 0, 4, 1, "-", "yearly", "OS-26-0001"),
    ("outsourcing_handover", "", "WJ", 2, 0, 0, 4, 1, "-", "yearly", "WJ-26-0001"),
    ("supplier_audit", "", "SA", 2, 0, 0, 4, 1, "-", "yearly", "SA-26-0001"),
    ("customer", "supplier", "SUP", 2, 0, 0, 4, 1, "-", "yearly", "SUP-26-0001"),
    ("maint_order", "", "MT", 2, 0, 0, 4, 1, "-", "yearly", "MT-26-0001"),
    ("turntable_job", "", "TT", 2, 0, 0, 4, 1, "-", "yearly", "TT-26-0001"),
    ("nonconformity", "", "NCR", 2, 0, 0, 4, 1, "-", "yearly", "NCR-26-0001"),
    ("capa", "", "CAPA", 2, 0, 0, 4, 1, "-", "yearly", "CAPA-26-0001"),
    ("internal_audit", "", "IA", 2, 0, 0, 4, 1, "-", "yearly", "IA-26-0001"),
    ("shipment", "", "FY", 2, 0, 0, 4, 1, "-", "yearly", "FY-26-0001"),
    ("shipment_leg", "", "YD", 2, 0, 0, 4, 1, "-", "yearly", "YD-26-0001"),
    ("training_course", "", "TC", 2, 0, 0, 4, 1, "-", "yearly", "TC-26-0001"),
    ("training_record", "", "TR", 2, 0, 0, 4, 1, "-", "yearly", "TR-26-0001"),
    ("destroy_record", "", "DS", 2, 0, 0, 4, 1, "-", "yearly", "DS-26-0001"),
    ("oven_record", "", "OV", 2, 0, 0, 4, 1, "-", "yearly", "OV-26-0001"),
    ("waste_record", "", "WR", 2, 0, 0, 4, 1, "-", "yearly", "WR-26-0001"),
    ("energy_record", "", "ER", 2, 0, 0, 4, 1, "-", "yearly", "ER-26-0001"),
]

# (name, code, parent_code)：总经办为根，演示上下级多级审批
DEPTS = [
    ("总经办", "D00", None),
    ("工程咨询部", "D01", "D00"),
    ("模型加工中心", "D02", "D00"),
    ("风洞试验部", "D03", "D00"),
    ("综合管理部", "D04", "D00"),
]


def _seed_menus(db: Session) -> dict[str, int]:
    """菜单树幂等种子：只负责补齐缺失菜单、同步代码耦合字段；结构/排序由菜单管理维护。

    - 缺失的种子菜单：按 MENU_TREE 的 parent_id/sort 插入。
    - 已存在的种子菜单：仅同步 title_key/path/component_key/icon/permission/menu_type，
      不回写 parent_id/sort（管理员在菜单管理里的结构调整与排序得以保留）。
    - 树外的菜单（界面自定义新增）：保留，不做逻辑删除。
    - HIDDEN_MENUS 中的菜单强制隐藏（visible=0）：入口并入其他页面，但权限点仍由菜单承载。
    - REMOVED_MENUS 中的菜单**下线**：逻辑删除菜单及其按钮，并把角色的授权改挂到
      承载同一权限码的新菜单上（权限码一菜单一归属，角色不丢权限）。
    """
    existing = {m.name: m for m in db.scalars(select(Menu).where(Menu.deleted == 0)).all()}
    perm_to_id: dict[str, int] = {}

    def walk(nodes, parent_id: int | None):
        for idx, (title_key, name, path, comp, icon, perm, children) in enumerate(nodes):
            m = existing.get(name)
            if m is None:
                m = Menu(
                    parent_id=parent_id,
                    name=name,
                    title_key=title_key or "",
                    path=path,
                    component_key=comp,
                    icon=icon,
                    permission=perm or "",
                    menu_type=_menu_type(children, comp, perm, path),
                    sort=idx,
                    visible=0 if name in HIDDEN_MENUS else 1,
                )
                db.add(m)
                db.flush()
                existing[name] = m
            else:
                # 仅同步代码耦合字段；parent_id/sort 由菜单管理维护
                m.title_key = title_key or ""
                m.path = path
                m.component_key = comp
                m.icon = icon
                m.permission = perm or ""
                m.menu_type = _menu_type(children, comp, perm, path)
                if name in HIDDEN_MENUS:
                    m.visible = 0
            if perm:
                if perm in perm_to_id:
                    # 权限码一菜单一归属：撞车会让后者顶掉前者，超管/角色都拿不到被顶掉的菜单
                    print(
                        f"[seed] WARN duplicate permission {perm!r} on menu {name!r}, "
                        f"{m.id} shadows {perm_to_id[perm]}"
                    )
                perm_to_id[perm] = m.id
            walk(children, m.id)

    walk(MENU_TREE, None)
    _retire_menus(db, perm_to_id)
    return perm_to_id


def _retire_menus(db: Session, perm_to_id: dict[str, int]) -> None:
    """下线 REMOVED_MENUS 中的菜单，并把角色授权改挂到同权限码的新菜单。

    种子只增不删，菜单从 MENU_TREE 摘掉后数据库里的旧行会残留：
    - 菜单行：逻辑删除（deleted=1 / visible=0），菜单树不再展示；
    - 角色授权（sys_role_menu）：**物理删除**并改挂到新菜单 —— 关系表没有按
      deleted 过滤（见 auth/models.py::User.perm_codes），软删不会真正收回权限。

    ⚠️ 连带子项**不区分按钮与页面**：目录还在 MENU_TREE 里时把它加进 REMOVED_MENUS，
    会把目录下的页面一起软删、页面自己的授权物理删除（权限码就指向自己，无处可改挂）。
    所以 `RETIRE_ONLY_IF_EMPTY` 里的目录**必须先迁空再下线**，未迁空时这里只打印警告。
    """
    if not REMOVED_MENUS:
        return
    stale = db.scalars(select(Menu).where(Menu.name.in_(REMOVED_MENUS), Menu.deleted == 0)).all()
    if not stale:
        return
    stale_ids = {m.id for m in stale}
    for m in stale:
        children = db.scalars(select(Menu).where(Menu.parent_id == m.id, Menu.deleted == 0)).all()
        pages = [c for c in children if c.menu_type != "button"]
        if m.name in RETIRE_ONLY_IF_EMPTY and pages:
            # 目录还没迁空：连坐软删会把页面和角色授权一起毁掉，这里只警告、不下线。
            print(
                f"[seed] WARN skip retiring {m.name}: 仍有 {len(pages)} 个子页面未迁走"
                f"（先跑 scripts/migrate_nav_zones.py）"
            )
            stale_ids.discard(m.id)
            continue
        # 连带这些菜单的按钮子项
        for child in children:
            stale_ids.add(child.id)
    for mid in stale_ids:
        row = db.get(Menu, mid)
        if row is not None:
            row.deleted = 1
            row.visible = 0
    # 角色授权改挂：旧菜单的权限码 → 新菜单 id
    links = db.scalars(select(RoleMenu).where(RoleMenu.menu_id.in_(stale_ids))).all()
    for link in links:
        old = db.get(Menu, link.menu_id)
        new_id = perm_to_id.get(old.permission) if old is not None else None
        if new_id and new_id not in stale_ids:
            has = db.scalar(
                select(RoleMenu.id).where(
                    RoleMenu.role_id == link.role_id, RoleMenu.menu_id == new_id
                )
            )
            if not has:
                db.add(RoleMenu(role_id=link.role_id, menu_id=new_id))
        db.delete(link)
    db.flush()
    if stale_ids:
        print(f"[seed] retired menus: {sorted(REMOVED_MENUS)}")


# 访客与安全域（B3）权限点集合 —— 安保员角色整域授权
VISITOR_PERMS = [
    "visitor:visit:list",
    "visitor:visit:create",
    "visitor:visit:submit",
    "visitor:visit:review",
    "visitor:visit:checkin",
    "visitor:visit:export",
    # 门岗看板（0.44.0）：安保员整域授权；纯门岗账号可只授 `visitor:guard:view`
    # + `visitor:visit:checkin`（签到/签离复用后者）。
    "visitor:guard:view",
    "visitor:zone:list",
    "visitor:zone:edit",
    "visitor:nda:list",
    "visitor:nda:sign",
    "visitor:credential:list",
    "visitor:credential:verify",
    "visitor:credential:edit",
    # VIP 通行卡（0.86.0）：办公室发放 / 门岗核验（核验复用 visitor:visit:checkin）
    "visitor:vip:list",
    "visitor:vip:create",
    "visitor:vip:edit",
    "visitor:vip:delete",
    # 货运车辆登记（0.87.0）：门岗动作复用 visitor:visit:checkin
    "visitor:freight:list",
    "visitor:freight:create",
    "visitor:freight:edit",
    "visitor:freight:delete",
    "visitor:blacklist:list",
    "visitor:blacklist:edit",
    "visitor:audit:list",
    "visitor:audit:export",
    "visitor:audit:report",
    "visitor:handover:list",
    "visitor:handover:create",
    "visitor:alert:list",
    "visitor:alert:handle",
]

# 安全巡检域权限（B8 CSV 24）—— 安保员是巡检与隐患整改的主责岗位
SAFETY_PERMS = [
    "safety:inspection:list",
    "safety:inspection:create",
    "safety:inspection:edit",
    "safety:inspection:delete",
    "safety:inspection:submit",
    "safety:hazard:list",
    "safety:hazard:create",
    "safety:hazard:rectify",
    "safety:hazard:verify",
]


# 用户反馈域权限（B13）—— 提交/查看/附议仅需登录，这里只有「开发者」侧的能力
FEEDBACK_PERMS = [
    "feedback:triage:edit",
    "feedback:reply:create",
    "feedback:internal:view",
    "feedback:item:delete",
]


# 模型中心角色（0.34.0）：**只建角色、不绑用户** —— 规格里那 9 个测试账号
# （admin / pm01 / clay01 / cnc01 / qc01 / wh01 / eq01 / front01 / cust01，口令 Init@1234）
# 不得种子化；人员由管理员在「系统管理 → 用户」里挂角色。
#
# 授权分两类：
# ① `perms` 显式权限码 —— 写错/未登记会被种子**告警**（不是静默跳过）；
# ② `prefixes` 权限码前缀 —— 批量授权（与 biz_user 的 `asset:` 前缀同一口径），
#    后续批次新增菜单后重跑种子即自动挂上；前缀今天匹配不到任何菜单是正常的。
# (code, name, data_scope, perms, prefixes)
MC_ROLE_GRANTS: list[tuple[str, str, str, tuple[str, ...], tuple[str, ...]]] = [
    (
        "mc_director",
        "模型中心主任",
        "all",
        ("workbench:view", "project:list", "hr:timesheet:stats"),
        (
            "project:", "modelcenter:", "digitalasset:", "mes:", "quality:",
            "ehs:", "integration:", "crm:supplierAudit:", "crm:supplierCert:", "task:subcontract:",
        ),
    ),
    (
        "mc_pm",
        "模型中心项目经理",
        "all",
        (
            "workbench:view",
            "task:list",
            "task:edit",
            "crm:customer:list",
            "hr:timesheet:list",
            "hr:timesheet:create",
            "hr:timesheet:submit",
            # 0.39.0：PM 看 BI 总览 / 项目全生命周期 / 资源与成本三个看板
            # （`project:cost:recalc` 由下面的 `project:` 前缀自动带上）
            "modelcenter:bi:view",
            "modelcenter:view:lifecycle",
            "modelcenter:view:resourceCost",
        ),
        # 模型中心（0.36.0）：PM 统管数模与 MES 全量单据
        ("project:", "digitalasset:", "mes:"),
    ),
    (
        "mc_clay",
        "油泥师",
        "dept",
        ("workbench:view", "hr:timesheet:list", "hr:timesheet:create", "hr:timesheet:submit"),
        # 0.36.0：油泥师要扫自己做的活（digitalasset:scan:），也会发起工程变更
        ("mes:clayBatch:", "mes:clayMaterial:", "mes:workOrder:", "digitalasset:scan:", "mes:changeRequest:"),
    ),
    (
        "mc_cnc",
        "CNC 操作工",
        "dept",
        ("workbench:view", "hr:timesheet:list", "hr:timesheet:create", "hr:timesheet:submit"),
        # 0.36.0：CNC 兼管刀路与扫描比对，涂装作业挂在同一工段
        (
            "mes:workOrder:",
            "mes:amJob:",
            "mes:coatJob:",
            "digitalasset:toolpath:",
            "digitalasset:scan:",
            "mes:changeRequest:",
        ),
    ),
    (
        "mc_qc",
        "模型中心质检员",
        "all",
        (
            "workbench:view",
            "hr:timesheet:list",
            "hr:timesheet:create",
            "hr:timesheet:submit",
            # 0.39.0：质检员看质量体系看板 + 数据质量中心（含手动触发扫描）
            "modelcenter:view:quality",
            "modelcenter:qc:view",
            "modelcenter:qc:scan",
        ),
        # 0.36.0：质检员要看扫描比对 / 工单 / 油泥材料 / 涂装 / 外协的检验口径
        # 0.38.0：EHS 记录与销毁留痕（合规证据）也归质检/合规岗
        (
            "quality:",
            "digitalasset:scan:",
            "mes:workOrder:",
            "mes:clayMaterial:",
            "mes:coatJob:",
            "mes:outsourcing:",
            "mes:changeRequest:",
            "ehs:",
        ),
    ),
    (
        "mc_warehouse",
        "模型中心仓管",
        "dept",
        ("workbench:view",),
        # 0.36.0：油泥材料台账（回收率 / 复检）也归仓管
        # 0.38.0：危化品台账与废弃物暂存/处置也归仓管
        (
            "asset:item:",
            "asset:receipt:",
            "asset:stockCount:",
            "mes:kitting:",
            "mes:outsourcing:",
            "mes:clayMaterial:",
            "ehs:chemical:",
            "ehs:waste:",
        ),
    ),
    (
        "mc_equipment",
        "设备管理员",
        "all",
        ("workbench:view",),
        (
            "asset:equipment:",
            "asset:tool:",
            "asset:maintOrder:",
            "asset:calibration:",
            # 0.45.0 计量与校准（设备管理员同时是计量器具的日常责任人）
            "asset:metrology",
            "asset:resource",
            "asset:fixture:",
            "asset:softwareLicense:",
            "asset:plateLog:",
            "asset:turntableJob:",
            # 0.36.0：设备管理员参与工程变更（机台 / 工装影响面）
            "mes:changeRequest:",
            # 0.38.0：环境监测 / 烘箱 / 能耗三条记录台账归设备口
            "ehs:env:",
            "ehs:oven:",
            "ehs:energy:",
        ),
    ),
    (
        "metrology_admin",
        "计量管理员",
        "all",
        ("workbench:view", "asset:equipment:list"),
        # 前缀展开：全部 asset:metrology* + 既有校准台账（证书库复用 asset:calibration:*）
        ("asset:metrology", "asset:calibration:", "asset:resource"),
    ),
    (
        "file_admin",
        "文件管理员",
        "all",
        # 企业文件与数字资产中枢管理员：只建角色不绑用户（由管理员分配文控/行政岗人员）
        (
            "workbench:view",
            "knowledge:document:list",
            "knowledge:document:create",
            "knowledge:document:edit",
            "knowledge:document:delete",
            "knowledge:document:share",
            "knowledge:download",
            "knowledge:preview",
            "knowledge:category:list",
            "knowledge:category:edit",
            "knowledge:space:list",
            "knowledge:space:edit",
            "knowledge:link:list",
            "knowledge:link:create",
            "knowledge:link:delete",
            "knowledge:setting:list",
            "knowledge:setting:edit",
            "knowledge:acl:list",
            "knowledge:acl:edit",
            "knowledge:acl:inspect",
        ),
        ("knowledge:",),
    ),
    (
        "mc_reception",
        "前台接待",
        "dept",
        (
            "workbench:view",
            # 只给接待岗的最小权限：登记 / 签到 / 凭证核验 / 交接 / NDA 签署。
            # **不给** 审批（visitor:visit:review）、区域维护、黑名单、审计导出 —— 那是安保员职责。
            "visitor:visit:list",
            "visitor:visit:create",
            "visitor:visit:checkin",
            "visitor:credential:list",
            "visitor:credential:verify",
            "visitor:handover:list",
            "visitor:handover:create",
            "visitor:nda:list",
            "visitor:nda:sign",
        ),
        (),
    ),
]


def _seed_roles(db: Session, perm_to_id: dict[str, int]) -> Role:
    super_role = db.scalar(select(Role).where(Role.code == "super", Role.deleted == 0))
    if not super_role:
        super_role = Role(code="super", name="超级管理员", data_scope="all")
        db.add(super_role)
        db.flush()
    # 超管挂全部菜单
    db.query(RoleMenu).filter(RoleMenu.role_id == super_role.id).delete()
    for mid in perm_to_id.values():
        db.add(RoleMenu(role_id=super_role.id, menu_id=mid))

    biz_role = db.scalar(select(Role).where(Role.code == "biz_user", Role.deleted == 0))
    if not biz_role:
        biz_role = Role(code="biz_user", name="业务人员", data_scope="dept")
        db.add(biz_role)
        db.flush()
    # 每次全量重挂（菜单树是渐进演进的，避免早期创建后漏挂新权限）
    db.query(RoleMenu).filter(RoleMenu.role_id == biz_role.id).delete()
    biz_perms = [
        "workbench:view",
        "crm:customer:list",
        "crm:customer:create",
        "crm:customer:edit",
        "crm:customer:delete",
        "crm:customer:list:export",
        "crm:customer:import",
        "contract:list",
        "contract:create",
        "contract:edit",
        "contract:submit",
        "contract:delete",
        "contract:list:export",
        "task:list",
        "task:create",
        "task:edit",
        "task:assign",
        "task:submit",
        "task:subcontract:edit",
        "task:subcontract:consent",
        "task:list:export",
        "task:sample:list",
        "task:sample:list:export",
        # —— 任务扩展（B5）：工序流转 / 七维分配 / 全过程追溯 ——
        "task:process:edit",
        "task:assignment:edit",
        "task:trace:edit",
        "finance:settlement:list",
        "finance:settlement:create",
        "finance:settlement:export",
        "finance:settlement:confirm",
        "finance:settlement:adjust",
        "finance:invoice:apply",
        "finance:invoice:edit",
        "finance:invoice:list",
        "finance:invoice:export",
        "finance:payment:list",
        "finance:payment:create",
        "finance:payment:submit",
        "finance:payment:export",
        "report:list",
        "report:create",
        "report:submit",
        "report:seal",
        "report:export",
        "approval:view",
        "oa:apply",
        "oa:my",
        "procurement:request:list",
        "procurement:request:create",
        "procurement:request:edit",
        "procurement:request:submit",
        "procurement:request:delete",
        "procurement:request:list:export",
        "procurement:contract:list",
        "procurement:contract:create",
        "procurement:contract:edit",
        "procurement:contract:submit",
        "procurement:contract:delete",
        "procurement:contract:list:export",
        "procurement:stock:list",
        "procurement:stock:create",
        "procurement:stock:edit",
        "procurement:stock:confirm",
        "procurement:stock:delete",
        "procurement:stock:list:export",
        "procurement:tender:list",
        "procurement:tender:create",
        "procurement:tender:edit",
        "procurement:tender:delete",
        "procurement:tender:publish",
        "procurement:tender:terminate",
        "procurement:tender:review",
        "procurement:tender:evaluate",
        "procurement:tender:award",
        "procurement:tender:list:export",
        "procurement:partner:list",
        "procurement:partner:create",
        "procurement:partner:edit",
        "procurement:partner:review",
        "procurement:partner:delete",
        "hr:timesheet:list",
        "hr:timesheet:create",
        "hr:timesheet:submit",
        "hr:timesheet:list:export",
        # 人员授权台账（B9-C3）：业务角色只读反查（授权管理属人事/质量职责，与检测岗分离）
        "hr:authorization:list",
        "sales:quote:list",
        "sales:quote:create",
        "sales:quote:edit",
        "sales:quote:submit",
        "sales:quote:send",
        "sales:quote:feedback",
        "sales:quote:to-contract",
        "sales:quote:list:export",
        # —— 新导航分区与骨架功能（2026-11 需求批次 B1）——
        "message:center:view",
        "ai:knowledge:view",
        "project:list",
        "project:create",
        "project:submit",
        "project:edit",
        "project:delete",
        "project:list:export",
        "asset:equipment:list",
        "asset:receipt:submit",
        "asset:disposal:submit",
        "report:seal:apply",
        "production:schedule:list",
        "production:schedule:create",
        "production:schedule:edit",
        "production:schedule:delete",
        "production:schedule:auto",
        "production:schedule:publish",
        "production:schedule:list:export",
        "production:capacity:list",
        "sales:revenue:view",
        "hr:staff:list",
        "oa:workapply:list",
        "oa:workapply:create",
        "portal:self:view",
        "portal:order:create",
        # —— 客户自助体系（B2）——
        "task:entrust:list",
        "task:entrust:create",
        "task:entrust:review",
        "task:entrust:dispatch",
        "task:entrust:export",
        "crm:account:list",
        "crm:account:review",
        "crm:account:edit",
        "crm:staff:list",
        "crm:staff:create",
        "crm:staff:review",
        "crm:staff:edit",
        "crm:staff:export",
        # —— 知识与文档中心（B11）——
        "knowledge:document:list",
        "knowledge:document:create",
        "knowledge:document:edit",
        "knowledge:document:delete",
        "knowledge:document:share",
        "knowledge:download",
        "knowledge:preview",
        "knowledge:category:list",
        "knowledge:space:list",
        "knowledge:space:edit",
        "knowledge:link:list",
        # 访客与安全域（安防/合规）不挂业务角色，见下方 security_officer 角色
    ]
    for p in biz_perms:
        if p in perm_to_id:
            db.add(RoleMenu(role_id=biz_role.id, menu_id=perm_to_id[p]))
    # 资产与库存域整域授权（按前缀批量，避免新增页面漏挂权限）。
    # **排除 asset:metrology 与 asset:calibration**（0.45.0）：计量是专业岗位，业务人员默认不拿；
    # 证书库复用旧校准权限码 asset:calibration:*，因此两者一起排除。
    # 需要时由管理员给 metrology_admin / mc_equipment 授权。
    granted = set(biz_perms)
    for perm, mid in perm_to_id.items():
        if (
            perm.startswith("asset:")
            and not perm.startswith(("asset:metrology", "asset:calibration"))
            and perm not in granted
        ):
            db.add(RoleMenu(role_id=biz_role.id, menu_id=mid))

    # 业务分组角色（B5 CSV 21）：仿真 / 模型 / 试验 / 委外
    # 授予 task:group:<组> 后，该角色用户只能看到并操作本组任务
    for code, name, group in (
        ("sim_engineer", "仿真工程师", "sim"),
        ("model_engineer", "模型工程师", "model"),
        ("test_engineer", "试验工程师", "test"),
        ("outsource_specialist", "委外专员", "outsource"),
    ):
        grp_role = db.scalar(select(Role).where(Role.code == code, Role.deleted == 0))
        if not grp_role:
            grp_role = Role(code=code, name=name, data_scope="dept")
            db.add(grp_role)
            db.flush()
        db.query(RoleMenu).filter(RoleMenu.role_id == grp_role.id).delete()
        for p in (
            "task:list",
            "task:edit",
            "task:assign",
            "task:process:edit",
            "task:assignment:edit",
            "task:trace:edit",
            f"task:group:{group}",
            "report:list",
            "workbench:view",
        ):
            if p in perm_to_id:
                db.add(RoleMenu(role_id=grp_role.id, menu_id=perm_to_id[p]))

    # 安保员（访客与安全域 B3）：安防/合规职责与业务岗分离，整域最小权限授权
    security_role = db.scalar(select(Role).where(Role.code == "security_officer", Role.deleted == 0))
    if not security_role:
        security_role = Role(code="security_officer", name="安保员", data_scope="all")
        db.add(security_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == security_role.id).delete()
    for p in [*VISITOR_PERMS, *SAFETY_PERMS, "approval:view", "approval:view:all"]:
        if p in perm_to_id:
            db.add(RoleMenu(role_id=security_role.id, menu_id=perm_to_id[p]))

    # 供应商准入管理员（0.107.0 F09/F10）：供应商审核、证照名录、准入状态治理
    sup_role = db.scalar(select(Role).where(Role.code == "supplier_admin", Role.deleted == 0))
    if not sup_role:
        sup_role = Role(code="supplier_admin", name="供应商管理管理员", data_scope="all")
        db.add(sup_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == sup_role.id).delete()
    for p in (
        "crm:supplierAudit:list",
        "crm:supplierAudit:create",
        "crm:supplierAudit:edit",
        "crm:supplierAudit:submit",
        "crm:supplierAudit:ncr",
        "crm:supplierCert:list",
        "crm:supplierCert:create",
        "crm:supplierCert:edit",
        "crm:supplierCert:delete",
        "crm:supplierCert:status",
        "crm:supplierCert:snapshot",
        "crm:supplierCert:scorecard",
        "crm:customer:list",
        "approval:view",
        "approval:view:all",
        "approval:todo:handle",
    ):
        if p in perm_to_id:
            db.add(RoleMenu(role_id=sup_role.id, menu_id=perm_to_id[p]))

    # 人事管理员（B9-C3 人员授权台账）：授权的申请/生效/撤销由人事把关，
    # 与检测岗职责分离 —— 检测员不持有授权管理权限。
    hr_role = db.scalar(select(Role).where(Role.code == "hr_manager", Role.deleted == 0))
    if not hr_role:
        hr_role = Role(code="hr_manager", name="人事管理员", data_scope="all")
        db.add(hr_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == hr_role.id).delete()
    for p in (
        "hr:authorization:list",
        "hr:authorization:create",
        "hr:authorization:edit",
        "hr:authorization:submit",
        "hr:authorization:approve",
        "hr:authorization:activate",
        "hr:authorization:revoke",
        "hr:authorization:export",
        "hr:timesheet:list",
        "hr:timesheet:stats",
        # —— B10-1 组织架构 / 员工主数据 / 人事事务 ——
        "hr:org:list",
        "hr:position:list",
        "hr:position:create",
        "hr:position:edit",
        "hr:staff:list",
        "hr:staff:create",
        "hr:staff:edit",
        "hr:staff:export",
        # **P1-11 职责分离**：`hr:staff:idno` 已从 hr_manager 移除。
        # 历史口径下 hr_manager 同时持 `hr:staff:edit`（改他人证件号）+ `hr:staff:idno`
        # （查明文）+ `hr:employment:effect`（生效离职 = 禁号 + 撤授权）——
        # 同一个人可以「改别人的证件号 → 查明文 → 把人踢掉」，SoD 完全失效
        # （此前 SoD 只在报告域做了 `report/service.py::assert_sod`）。
        # 明文查看改挂下面的 `hr_idno_viewer` 独立角色。
        "hr:employment:list",
        "hr:employment:create",
        "hr:employment:edit",
        "hr:employment:submit",
        "hr:employment:effect",
        "hr:delegate:list",
        "hr:delegate:edit",
        # 部门树由人事维护 —— 因此给到 admin:dept 的查看/编辑权
        "admin:dept:list",
        "admin:dept:edit",
    ):
        if p in perm_to_id:
            db.add(RoleMenu(role_id=hr_role.id, menu_id=perm_to_id[p]))

    # 证件号明文查看员（P1-11）：**只**持 `hr:staff:idno`，与「能改档案 / 能生效离职」
    # 的 hr_manager 拆开。默认不绑定任何种子账号（超管 `super` 绕过权限点，仍可查看）。
    idno_role = db.scalar(select(Role).where(Role.code == "hr_idno_viewer", Role.deleted == 0))
    if not idno_role:
        idno_role = Role(code="hr_idno_viewer", name="证件号查看员", data_scope="all")
        db.add(idno_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == idno_role.id).delete()
    for p in ("hr:staff:idno", "hr:staff:list"):
        if p in perm_to_id:
            db.add(RoleMenu(role_id=idno_role.id, menu_id=perm_to_id[p]))

    # 开发者（B13 用户反馈 BBS）：收到新反馈通知、有权定级 / 答复 / 看内部备注。
    # 默认不绑定任何种子账号 —— 由管理员在「系统管理 → 角色」里把人挂上这个角色。
    dev_role = db.scalar(select(Role).where(Role.code == "developer", Role.deleted == 0))
    if not dev_role:
        dev_role = Role(
            code="developer",
            name="开发者",
            data_scope="all",
            remark="用户反馈受理：定级 / 流转 / 答复 / 内部备注",
        )
        db.add(dev_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == dev_role.id).delete()
    for p in FEEDBACK_PERMS:
        if p in perm_to_id:
            db.add(RoleMenu(role_id=dev_role.id, menu_id=perm_to_id[p]))

    # 待开通（B14 邮箱验证码自助注册）：**不绑任何菜单** —— 自助注册出来的账号只有这个角色，
    # 必须由管理员在「系统管理 → 用户」里分配部门与角色后才能真正使用系统。
    # 前端据 `pendingActivation` 渲染「账号待开通」引导页。
    pending_role = db.scalar(select(Role).where(Role.code == "pending", Role.deleted == 0))
    if not pending_role:
        pending_role = Role(
            code="pending",
            name="待开通",
            data_scope="self",
            remark="邮箱验证码自助注册账号的初始角色（无任何菜单权限，等待管理员分配部门与角色）",
        )
        db.add(pending_role)
        db.flush()
    db.query(RoleMenu).filter(RoleMenu.role_id == pending_role.id).delete()

    # —— 模型中心角色（0.34.0）：只建角色、不绑用户（见 MC_ROLE_GRANTS 的说明）——
    unknown_mc_perms: list[str] = []
    for code, name, scope, perms, prefixes in MC_ROLE_GRANTS:
        mc_role = db.scalar(select(Role).where(Role.code == code, Role.deleted == 0))
        if not mc_role:
            mc_role = Role(
                code=code,
                name=name,
                data_scope=scope,
                remark="模型中心（0.34.0）角色，默认不绑定任何账号",
            )
            db.add(mc_role)
            db.flush()
        db.query(RoleMenu).filter(RoleMenu.role_id == mc_role.id).delete()
        granted: set[int] = set()
        for p in perms:
            mid = perm_to_id.get(p)
            if mid is None:
                # 显式权限码写错/未登记必须**告警**，不能像前缀那样静默跳过
                unknown_mc_perms.append(f"{code}:{p}")
                continue
            if mid not in granted:
                granted.add(mid)
                db.add(RoleMenu(role_id=mc_role.id, menu_id=mid))
        for perm, mid in perm_to_id.items():
            if prefixes and perm.startswith(prefixes) and mid not in granted:
                granted.add(mid)
                db.add(RoleMenu(role_id=mc_role.id, menu_id=mid))
    if unknown_mc_perms:
        print(f"[seed] WARN 模型中心角色引用了未登记的权限码（已跳过）：{unknown_mc_perms}")
    return super_role


def _admin_initial_password() -> str:
    """初始 admin 密码：dev 用演示默认值；生产优先强环境变量，否则生成随机密码且仅打印一次。"""
    import secrets

    from app.core.config import settings as _s

    raw = (_s.admin_initial_password or "").strip()
    if raw and len(raw) >= 12 and raw != "Admin@123456":
        return raw
    if _s.is_dev:
        return "Admin@123456"
    generated = secrets.token_urlsafe(18)
    print(f"[seed] 生产初始 admin 随机密码（仅本次输出，请立即登录修改）: {generated}", flush=True)
    return generated


def _seed_admin(db: Session, super_role: Role) -> None:
    admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
    if not admin:
        admin = User(
            username="admin",
            password_hash=hash_password(_admin_initial_password()),
            name="系统管理员",
            dept_name="综合管理部",
            status="enabled",
        )
        db.add(admin)
        db.flush()
    if not db.scalar(select(UserRole).where(UserRole.user_id == admin.id, UserRole.deleted == 0)):
        db.add(UserRole(user_id=admin.id, role_id=super_role.id))

    # —— 演示账号（manager1 / leader1 / tech1 / qa1 / hr1 / sim1… / security1，密码统一
    # `Test@123456`）只在非生产环境播种。`ENV=prod` 时跳过：这些账号是公开的演示口令，
    # 种子一旦在生产跑过，就等于给攻击者留了 11 个已知密码的登录入口。
    # 注意：**admin 必须保留**（`_seed_admin` 还会补回被误删的 UserRole 绑定）。
    from app.core.config import settings as _settings  # noqa: PLC0415 避免种子与模块加载循环

    if not _settings.is_dev:
        return

    # 演示审批人（两级审批种子：挂业务角色——有菜单/权限但不超管，审批动作靠待办指派）
    biz_role = db.scalar(select(Role).where(Role.code == "biz_user", Role.deleted == 0)) or super_role
    for username, name in (("manager1", "部门负责人"), ("leader1", "分管领导")):
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        if not u:
            u = User(
                username=username,
                password_hash=hash_password("Test@123456"),
                name=name,
                status="enabled",
            )
            db.add(u)
            db.flush()
        if not db.scalar(select(UserRole).where(UserRole.user_id == u.id, UserRole.deleted == 0)):
            db.add(UserRole(user_id=u.id, role_id=biz_role.id))

    # B9-C3 演示账号：技术负责人 / 质量负责人（授权审批人）+ 人事管理员（授权管理）
    hr_role = db.scalar(select(Role).where(Role.code == "hr_manager", Role.deleted == 0))
    for username, name, role_code in (
        ("tech1", "技术负责人", "biz_user"),
        ("qa1", "质量负责人", "biz_user"),
        ("hr1", "人事管理员", "hr_manager"),
    ):
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        if not u:
            u = User(
                username=username,
                password_hash=hash_password("Test@123456"),
                name=name,
                status="enabled",
            )
            db.add(u)
            db.flush()
        if not db.scalar(select(UserRole).where(UserRole.user_id == u.id, UserRole.deleted == 0)):
            target_role = (
                db.scalar(select(Role).where(Role.code == role_code, Role.deleted == 0))
                if role_code != "hr_manager"
                else hr_role
            )
            if target_role is not None:
                db.add(UserRole(user_id=u.id, role_id=target_role.id))

    # 演示分组角色用户（B5：仿真 / 模型 / 试验 / 委外专员）
    for username, name, role_code in (
        ("sim1", "仿真工程师", "sim_engineer"),
        ("model1", "模型工程师", "model_engineer"),
        ("test1", "试验工程师", "test_engineer"),
        ("outsource1", "委外专员", "outsource_specialist"),
    ):
        grp_role = db.scalar(select(Role).where(Role.code == role_code, Role.deleted == 0))
        if not grp_role:
            continue
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        if not u:
            u = User(
                username=username,
                password_hash=hash_password("Test@123456"),
                name=name,
                status="enabled",
            )
            db.add(u)
            db.flush()
        if not db.scalar(select(UserRole).where(UserRole.user_id == u.id, UserRole.deleted == 0)):
            db.add(UserRole(user_id=u.id, role_id=grp_role.id))

    # 演示安保员（访客与安全域 B3 专用角色）
    security_role = db.scalar(select(Role).where(Role.code == "security_officer", Role.deleted == 0)) or super_role
    u = db.scalar(select(User).where(User.username == "security1", User.deleted == 0))
    if not u:
        u = User(
            username="security1",
            password_hash=hash_password("Test@123456"),
            name="安保员",
            status="enabled",
        )
        db.add(u)
        db.flush()
    if not db.scalar(select(UserRole).where(UserRole.user_id == u.id, UserRole.deleted == 0)):
        db.add(UserRole(user_id=u.id, role_id=security_role.id))


def _seed_configs(db: Session) -> None:
    """关键运行配置种子（幂等，只在键不存在时写）。

    **`backup.enabled=1` / `backup.retention=7`**：全仓此前没有任何备份种子 ——
    调度器读不到 `backup.enabled=1` 就**一次备份都不跑**，生产上线若没人手动去
    「数据维护」页打开开关，事故发生时会发现一个备份都没有。这里给默认值兜底。
    """
    from app.modules.settings.models import SysConfig

    for key, value, remark in (
        ("backup.enabled", "1", "每日自动备份开关（种子默认开启）"),
        ("backup.retention", "7", "备份保留份数（种子默认 7）"),
    ):
        if not db.scalar(select(SysConfig).where(SysConfig.key == key, SysConfig.deleted == 0)):
            db.add(SysConfig(key=key, value=value, remark=remark))
    db.flush()


def _seed_dicts(db: Session) -> None:
    for code, (name, items) in DICTS.items():
        t = db.scalar(select(DictType).where(DictType.code == code, DictType.deleted == 0))
        if not t:
            t = DictType(code=code, name=name)
            db.add(t)
            db.flush()
        for item in items:
            # 支持 3 元组 (label, label_en, value) 与 4 元组 (label, label_en, value, extra)
            label, label_en, value = item[0], item[1], item[2]
            extra = item[3] if len(item) > 3 else ""
            exists = db.scalar(
                select(DictItem).where(DictItem.dict_type_code == code, DictItem.value == value, DictItem.deleted == 0)
            )
            if not exists:
                db.add(
                    DictItem(
                        dict_type_code=code,
                        label=label,
                        label_en=label_en,
                        value=value,
                        extra=extra,
                        sort=0,
                    )
                )
    # FB202612170001 §四.11：存量库术语定向修正「风洞实验」→「风洞试验」。
    # 字典种子只插不改（保留管理员自定义 label），所以已知笔误要单独替换 ——
    # 只匹配「value=windtunnel 且 label 恰为旧笔误」的行，不波及其它定制。
    for _code in ("task_type", "task_owner_rule"):
        _it = db.scalar(
            select(DictItem).where(
                DictItem.dict_type_code == _code,
                DictItem.value == "windtunnel",
                DictItem.label == "风洞实验",
                DictItem.deleted == 0,
            )
        )
        if _it:
            _it.label = "风洞试验"


def _seed_number_rules(db: Session) -> None:
    for (
        biz_type,
        category_key,
        prefix,
        year_digits,
        month_digits,
        day_digits,
        seq_len,
        seq_start,
        separator,
        reset_cycle,
        example,
    ) in NUMBER_RULES:
        exists = db.scalar(
            select(NumberRule).where(
                NumberRule.biz_type == biz_type, NumberRule.category_key == category_key, NumberRule.deleted == 0
            )
        )
        if not exists:
            db.add(
                NumberRule(
                    biz_type=biz_type,
                    category_key=category_key,
                    prefix=prefix,
                    year_digits=year_digits,
                    month_digits=month_digits,
                    day_digits=day_digits,
                    seq_len=seq_len,
                    seq_start=seq_start,
                    separator=separator,
                    reset_cycle=reset_cycle,
                    example=example,
                )
            )


def _seed_flows(db: Session) -> None:
    """合同两级审批：部门负责人(manager1) → 分管领导(leader1)；开票申请一级审批：manager1。"""
    _seed_flow(
        db,
        code="contract_approve",
        name="合同审批",
        biz_type="contract",
        remark="默认两级顺序审批",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="invoice_apply",
        name="开票申请审批",
        biz_type="invoice",
        remark="开票申请默认一级审批",
        nodes=((1, "部门负责人审批", "manager1"),),
    )
    # 结算审批（FB202612170001 P0-1）：结算单**创建即自动发起审批**（见 finance 域
    # `_submit_settlement_flow`），此前没有种子定义 → definitionReady=false → 创建走
    # 人工直通直达「待开票」，与新建弹窗「提交后立即发起结算审批」的承诺相悖（财务内控
    # 失效）。绑定按 biz_type 解析（definition_code=""），这里补默认两级顺序审批；
    # 生产无 manager1/leader1 时由 _repair_user_nodes 回落到组织岗位并打 block。
    _seed_flow(
        db,
        code="settlement_approve",
        name="结算审批",
        biz_type="settlement",
        remark="结算单创建即自动发起：部门负责人 → 分管领导两级顺序审批",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # 任务立项审批（FB202612170001 P0-2）：绑定按 biz_type 解析（definition_code=""）。
    # 此前无种子定义 → 提交直通 in_progress，「提交审批」形同虚设。用户确认（2026-12-18）：
    # 开关打开、链路可在「流程设置」自定义，默认两级顺序审批；开关关闭时恢复人工直通
    # （task/service.py::_submit 先判 flow_enabled，同结算单口径）。
    _seed_flow(
        db,
        code="task_approve",
        name="任务立项审批",
        biz_type="task",
        remark="任务立项默认两级顺序审批；通过后任务生效进入执行（in_progress）",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="supplier_audit_approve",
        name="供应商准入与审核审批",
        biz_type="supplier_audit",
        remark="供应商管理初审 → 管理层准入审批两级顺序审批；条件分支与会签可在流程设置扩展（B-20）",
        nodes=((1, "供应商管理初审", "ROLE", "supplier_admin"), (2, "管理层准入审批", "ROLE", "mc_director")),
        variables_schema={
            "riskLevel": {"type": "string", "label": "供应商风险等级"},
            "auditType": {"type": "string", "label": "审核类型"},
            "score": {"type": "number", "label": "审核得分"},
            "vetoFailed": {"type": "number", "label": "是否存在一票否决"},
        },
    )
    _seed_flow(
        db,
        code="report_sign",
        name="报告签批",
        biz_type="report",
        remark="报告签批默认一级审批",
        nodes=((1, "部门负责人审批", "manager1"),),
    )
    # 采购申请：两级顺序；采购合同：双人同时会签(and) → 分管领导终审
    _seed_flow(
        db,
        code="purchase_request_approve",
        name="采购申请审批",
        biz_type="purchase_request",
        remark="默认两级顺序审批",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="purchase_contract_approve",
        name="采购合同会签",
        biz_type="purchase_contract",
        remark="会签节点 sign_mode=and（全员通过）+ 分管领导终审",
        nodes=(
            {"seq": 1, "name": "采购会签", "users": ["manager1", "leader1"], "sign_mode": "and"},
            (2, "分管领导终审", "leader1"),
        ),
    )
    # 招标定标：分管领导单级审批
    _seed_flow(
        db,
        code="tender_award_approve",
        name="招标定标审批",
        biz_type="tender_award",
        remark="定标默认单级审批（分管领导）",
        nodes=((1, "分管领导审批", "leader1"),),
    )
    # 人员授权审批（B9-C3）：固定 USER 节点（技术负责人 → 质量负责人）。
    # 刻意不用 ROLE 节点 —— 无人持有该角色时引擎会「解析失败自动跳过」，审批形同虚设。
    _seed_flow(
        db,
        code="hr_authorization_approve",
        name="人员授权审批",
        biz_type="hr_authorization",
        remark="授权须经技术负责人 + 质量负责人两级确认后生效（不允许人工直通）",
        nodes=((1, "技术负责人审批", "tech1"), (2, "质量负责人审批", "qa1")),
    )
    # 人事事务审批（B10-1）：固定 USER 节点（人事主管 hr1 → 总经理 admin）。
    # 同样刻意不用 ROLE 节点；审批通过 ≠ 生效，副作用统一走 POST /hr/employments/{id}/effect。
    _seed_flow(
        db,
        code="hr_employment_approve",
        name="人事事务审批",
        biz_type="hr_employment",
        remark="入职/调岗/离职/返聘须经人事主管 + 总经理审批；审批通过不等于生效，副作用走生效动作",
        nodes=((1, "人事主管审核", "hr1"), (2, "总经理审批", "admin")),
    )
    # OA 示例流程：请假=组织多级（本部门负责人 → 上级部门负责人）；报销/用章=固定人两级
    _seed_flow(
        db,
        code="oa_leave_approve",
        name="OA 请假审批",
        biz_type="oa",
        remark="组织多级审批：发起人主部门负责人 → 上级部门负责人（解析失败阻断 block）",
        nodes=((1, "部门负责人审批", "DEPT_LEADER", ""), (2, "分管领导审批", "PARENT_DEPT_LEADER", "")),
    )
    for code, name in (
        ("oa_expense_approve", "OA 报销审批"),
        ("oa_seal_approve", "OA 用章审批"),
    ):
        _seed_flow(
            db,
            code=code,
            name=name,
            biz_type="oa",
            remark="OA 默认两级顺序审批",
            nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
        )
    # 销售报价：组织两级（发起人主部门负责人 → 上级部门负责人），同 OA 请假解析口径
    _seed_flow(
        db,
        code="quote_approve",
        name="报价审批",
        biz_type="sales_quotation",
        remark="组织两级审批：发起人主部门负责人 → 上级部门负责人（解析失败阻断 block）",
        nodes=((1, "部门负责人审批", "DEPT_LEADER", ""), (2, "分管领导审批", "PARENT_DEPT_LEADER", "")),
    )
    # ===== F5：流程驱动新增的单据审批 =====
    _seed_flow(
        db,
        code="project_approve",
        name="项目立项审批",
        biz_type="project",
        remark="立项两级顺序审批：通过后进入策划阶段",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="timesheet_approve",
        name="工时审批",
        biz_type="timesheet",
        remark="工时经部门负责人审批后方可计入项目成本",
        nodes=((1, "部门负责人审批", "manager1"),),
    )
    _seed_flow(
        db,
        code="asset_disposal_approve",
        name="资产处置审批",
        biz_type="asset_disposal",
        remark="处置单经部门负责人 + 分管领导审批后方可核销",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="asset_receipt_approve",
        name="到货验收审批",
        biz_type="asset_receipt",
        remark="验收审批通过后生成入库流水",
        nodes=((1, "部门负责人审批", "manager1"),),
    )
    _seed_flow(
        db,
        code="payment_confirm",
        name="回款复核审批",
        biz_type="payment",
        remark="复核通过后确认入账并核销结算单应收",
        nodes=((1, "部门负责人审批", "manager1"),),
    )
    _seed_flow(
        db,
        code="report_seal_approve",
        name="报告用章审批",
        biz_type="report_seal",
        remark="用章申请审批通过后由有权人执行签章",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # ===== F6：访客预约（门户提交）→ 通用审批引擎 =====
    # 节点 1 的审批人由**表单变量** hostUserId 决定（即预约时选择的被访人），
    # 因此每个访客单的审批链不同；节点 2 按 securityLevel 条件分流：
    # 敏感区域（>=3）追加安保审批，普通区域只做安保抄送。
    _seed_flow(
        db,
        code="visitor_visit_approve",
        name="访客预约审批",
        biz_type="visitor_visit",
        remark="被访人审批（取表单变量 hostUserId）；敏感区域（securityLevel>=3）追加安保审批",
        variables_schema={
            "hostUserId": {"type": "number", "label": "被访人"},
            "hostDeptId": {"type": "number", "label": "被访部门"},
            "hostName": {"type": "string", "label": "被访人姓名"},
            "securityLevel": {"type": "number", "label": "区域安全等级"},
            "zoneIds": {"type": "string", "label": "申请区域"},
            "customerId": {"type": "number", "label": "往来单位"},
        },
        nodes=(
            {"seq": 1, "name": "被访人审批", "approver_type": "FORM_USER", "approver_value": "hostUserId"},
            {
                "seq": 2,
                "name": "安全等级分流",
                "node_type": "condition",
                "branches": [{"expr": {"field": "securityLevel", "op": "gte", "value": 3}, "targetSeq": 3}],
                "default_seq": 4,
            },
            {"seq": 3, "name": "安保审批", "approver_type": "ROLE", "approver_value": "security_officer"},
            {
                "seq": 4,
                "name": "安保知悉",
                "node_type": "cc",
                "approver_type": "ROLE",
                "approver_value": "security_officer",
            },
        ),
    )
    # ===== 模型中心（0.35.0）：项目报价 / 项目结项 =====
    # 两条绑定都是 `pass_through=False` —— **未配置启用的流程定义时提交审批直接报错**
    # （报价与结项都不允许人工直通），所以这两个定义必须随种子落库，否则功能开箱即不可用。
    _seed_flow(
        db,
        code="project_quote_approve",
        name="项目报价审批",
        biz_type="project_quote",
        remark="默认两级顺序审批；编制人不得自批（99105）",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    _seed_flow(
        db,
        code="mc_closure_approve",
        name="项目结项审批",
        biz_type="mc_project_closure",
        remark="结项归档默认两级顺序审批；通过后项目推进到已结项",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # 模型中心（0.36.0）：工程变更 ECR/ECO —— **不允许人工直通**（registry 里 pass_through=False），
    # 未配流程定义时提交直接报错，所以这条定义必须随种子落库，否则功能开箱即不可用。
    _seed_flow(
        db,
        code="mc_change_request_approve",
        name="工程变更审批",
        biz_type="mc_change_request",
        remark="默认两级顺序审批；通过后由 on_approved 给同项目在制工单打异常标记",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # 模型中心（0.37.0）：受控文件 —— 同样是 pass_through=False，定义必须随种子落库。
    # 体系文件（手册/程序/作业指导书）是客户审厂的证据，批准日期与发放范围必须留痕。
    _seed_flow(
        db,
        code="mc_controlled_doc_approve",
        name="受控文件审批",
        biz_type="mc_controlled_doc",
        remark="默认两级顺序审批；通过后由 on_approved 补批准日期（只补空、不覆盖）",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # 模型中心（0.38.0）：数据与样件销毁 —— 同样是 pass_through=False，定义必须随种子落库。
    # 销毁不可逆：批准只是许可，实际销毁走人工边「执行销毁」（守卫要求必须有见证人）。
    _seed_flow(
        db,
        code="mc_destroy_approve",
        name="数据与样件销毁审批",
        biz_type="mc_destroy_record",
        remark="默认两级顺序审批；批准后由人工边「执行销毁」落地（必须有见证人）",
        nodes=((1, "部门负责人审批", "manager1"), (2, "分管领导审批", "leader1")),
    )
    # 资产计量（0.49.0）：校准证书复核 —— pass_through=False，定义必须随种子落库。
    # 通过写电子签名且复核人 ≠ 录入人（违规整笔回滚）；驳回才撤销效力（器具停用）。
    # 节点沿用其它单据的固定人默认（管理员在「流程设置」里改成角色节点即可）。
    _seed_flow(
        db,
        code="metrology_cert_review_approve",
        name="校准证书复核",
        biz_type="metrology_cert_review",
        remark="默认两级顺序复核；通过写电子签名（复核人 ≠ 录入人），驳回时器具停用",
        nodes=((1, "计量管理员复核", "manager1"), (2, "部门负责人审批", "leader1")),
    )


def _declared_usernames(entry) -> list[str]:
    """从节点声明里取出「固定人（USER）」节点对应的用户名列表（非固定人节点返回空）。"""
    if isinstance(entry, dict):
        return list(entry.get("users") or [])
    if len(entry) == 3:
        return [entry[2]]
    return []


#: 演示账号缺失时的**组织岗位回落**（FB202612150016 #16①）。
#: 核心流程的节点语义本来就是组织岗位（部门负责人 / 分管领导），种子却用演示账号
#: （manager1 / leader1）落固定人节点 —— 生产不播演示账号，节点全部退化成
#: 「未找到账号，暂由超管审批」的 ROLE super 兜底。这里把演示账号映射回组织审批人：
#: 种子创建与存量修复解析不到用户名时按岗位落节点，并同步给流程打
#: `approverEmptyAction=block`（组织也解析不到人时阻断提交 70007，
#: 与 FB202612160001 #19 的 fail-closed 口径一致，绝不静默跳成无审批人）。
#: **刻意不映射**的账号：tech1 / qa1 / hr1（人员授权与人事事务是刻意的固定岗位节点，
#: 见各 `_seed_flow` 调用处注释）—— 生产由管理员在「流程设置」里映射到实际岗位。
_DEMO_USER_ORG_FALLBACK = {
    "manager1": ("DEPT_LEADER", ""),
    "leader1": ("PARENT_DEPT_LEADER", ""),
}

#: 超管兜底节点的标记文案（repair 靠它识别「历史兜底节点」并对齐到组织岗位）
_FALLBACK_LABEL = "暂由超管审批"


def _org_fallback(usernames: list[str]) -> tuple[str, str] | None:
    """单固定人声明且演示账号可映射到组织岗位时返回回落；多会签/无映射返回 None。"""
    if len(usernames) != 1:
        return None
    return _DEMO_USER_ORG_FALLBACK.get(usernames[0])


def _is_dev_env() -> bool:
    """非生产环境才允许种子流程把演示账号（manager1 / leader1）当固定审批人。"""
    from app.core.config import settings as _settings  # noqa: PLC0415 避免种子与模块加载循环

    return _settings.is_dev


def _ensure_block_option(d: ApprovalDefinition) -> None:
    """强制 fail-closed（FB202612160001 #19 / FB202612170001 P0-4）：

    审批人/办理人解析为 0 人时阻断提交（70007），不静默 auto_pass 跳过。
    引擎默认策略是 auto_approve（向后兼容），只有定义里显式配置了 block 才阻断——
    所以**种子拥有的流程定义一律打上 block**，杜绝「部门无负责人 → 零审批放行」。
    管理员仍可在「流程设置」里按定义调整（种子只在缺省时强制）。
    """
    opts: dict = {}
    if d.options:
        try:
            parsed = json.loads(d.options)
            if isinstance(parsed, dict):
                opts = parsed
        except ValueError:
            opts = {}
    changed = False
    if opts.get("approverEmptyAction") != "block":
        opts["approverEmptyAction"] = "block"
        changed = True
    if opts.get("handlerEmptyAction") != "block":
        opts["handlerEmptyAction"] = "block"
        changed = True
    if changed:
        d.options = json.dumps(opts, ensure_ascii=False)


def _repair_user_nodes(db: Session, d: ApprovalDefinition, nodes) -> None:
    """修复失效的固定人（USER）审批节点与历史超管兜底节点。

    演示账号被删后重建 → 用户 id 变化 → 流程节点里存的旧 id 解析不到人，
    提交审批会报「节点『xx』未配置可用审批人」，整条审批链直接卡死
    （测试库的「一键清空」用例、生产的账号重建都会触发）。

    这里按种子声明的**用户名**把**已失效**的节点重新指到当前用户 id：
    - 只修失效节点 —— 管理员在「流程设置」里改过的有效节点不动；
    - 只修种子声明过的 seq —— 管理员新增的节点不动；
    - FB202612150016 #16①：用户名解析不到时**不再一律退超管** ——
      演示账号在 `_DEMO_USER_ORG_FALLBACK` 里的按组织岗位落节点（并打 block），
      历史上已退成超管兜底（带标记文案）的节点同样对齐到组织岗位。
    """
    for entry in nodes:
        usernames = _declared_usernames(entry)
        if not usernames:
            continue
        seq = entry["seq"] if isinstance(entry, dict) else entry[0]
        node_name = entry["name"] if isinstance(entry, dict) else entry[1]
        fb = _org_fallback(usernames)
        # 按 (definition_id, seq) 查，**不能带 approver_type == "USER" 过滤**：
        # 否则被兜底改成 ROLE super（或管理员改成角色/组织节点）后，再次 seed
        # 会误判「节点缺失」→ INSERT 撞 uq(definition_id, seq)，seed 失去幂等性。
        node = db.scalar(
            select(ApprovalNode).where(
                ApprovalNode.definition_id == d.id,
                ApprovalNode.seq == seq,
                ApprovalNode.deleted == 0,
            )
        )
        if node is None:
            # 节点缺失（历史 seed 因用户不存在被跳过）→ 按声明**补建**：
            # 有组织岗位回落按回落建，否则角色兜底 —— 总之不留「永远没有审批人」的流程。
            if fb:
                approver_type, approver_value = fb
                approver_name = node_name
                _ensure_block_option(d)
            else:
                approver_type, approver_value = "ROLE", "super"
                approver_name = f"{node_name}（未找到账号，{_FALLBACK_LABEL}）"
            db.add(
                ApprovalNode(
                    definition_id=d.id,
                    seq=seq,
                    node_name=node_name,
                    node_type="approval",
                    approver_type=approver_type,
                    approver_value=approver_value,
                    approver_name=approver_name,
                    sign_mode="or",
                )
            )
            continue
        if node.approver_type != "USER":
            # 历史超管兜底节点（带标记文案）且声明有组织岗位回落 → 对齐到组织岗位；
            # 其余角色/组织节点（管理员配置）一律不动。
            if fb and _FALLBACK_LABEL in (node.approver_name or ""):
                node.approver_type, node.approver_value = fb
                node.approver_name = node_name
                _ensure_block_option(d)
            continue
        ids = [v.strip() for v in (node.approver_value or "").split(",") if v.strip()]
        if fb and not _is_dev_env():
            # 生产环境**不把种子流程绑死在演示账号上**（manager1 / leader1 是公开口令的
            # 演示账号；历史 dev 种子遗留的生产库里它们可能还存在）。仅当节点当前审批人
            # 恰好就是声明里的演示账号时才转换 —— 管理员改过审批人的节点一律不动。
            declared_ids: set[int] = set()
            for username in usernames:
                uid = db.scalar(select(User.id).where(User.username == username, User.deleted == 0))
                if uid:
                    declared_ids.add(int(uid))
            if declared_ids and {int(i) for i in ids if i.isdigit()} == declared_ids:
                node.approver_type, node.approver_value = fb
                node.approver_name = node_name
                _ensure_block_option(d)
                continue
        if len(ids) == len(usernames) and all(i.isdigit() for i in ids):
            alive = db.scalars(
                select(User.id).where(
                    User.id.in_([int(i) for i in ids]),
                    User.deleted == 0,
                    User.status == "enabled",
                )
            ).all()
            if len(alive) == len(ids):
                continue  # 节点仍然有效 —— 不动（保留管理员改动）
        # 失效 → 按用户名重新解析当前用户 id；解析不到就按组织岗位回落（没有回落才退超管，不留死节点）
        new_ids, new_names = [], []
        for username in usernames:
            u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
            if not u:
                break
            new_ids.append(str(u.id))
            new_names.append(u.name or u.username)
        else:
            node.approver_value = ",".join(new_ids)
            node.approver_name = ",".join(new_names)
            continue
        if fb:
            node.approver_type, node.approver_value = fb
            node.approver_name = node_name
            _ensure_block_option(d)
        else:
            node.approver_type = "ROLE"
            node.approver_value = "super"
            node.approver_name = f"{node.node_name}（未找到账号，{_FALLBACK_LABEL}）"


def _seed_flow(db: Session, *, code: str, name: str, biz_type: str, remark: str, nodes, variables_schema=None) -> None:
    """节点条目三种形态：
    - (seq, 节点名, 用户名)：固定人 USER 节点；
    - (seq, 节点名, approver_type, approver_value[, chain_levels])：角色/组织类型节点；
    - dict：{"seq","name","users":[用户名...],"sign_mode":"and"} 多固定人会签节点，
      或 {"seq","name","approver_type","approver_value"[,"chain_levels"][,"sign_mode"]}，
      或 {"seq","name","node_type":"condition","branches":[...],"default_seq":N} 条件分支节点。

    `variables_schema` 声明流程变量（FORM_* 审批人类型的变量名必须在其中声明）。

    定义已存在时不重建（保留管理员在「流程设置」里的改动），但会**修复失效的
    固定人节点**（见 `_repair_user_nodes`）。
    """
    existing = db.scalar(
        select(ApprovalDefinition).where(ApprovalDefinition.code == code, ApprovalDefinition.deleted == 0)
    )
    if existing:
        _repair_user_nodes(db, existing, nodes)
        # 种子拥有的定义一律 fail-closed（FB202612170001 P0-4）：组织解析不到人 → 70007 阻断，
        # 不再「解析失败自动跳过」造成零审批放行。只动 options  safety 键，节点仍保留管理员改动。
        _ensure_block_option(existing)
        # 过时的备注文案同步（「解析失败自动跳过」已不成立，误导审计视图）
        if existing.remark and "解析失败自动跳过" in existing.remark:
            existing.remark = existing.remark.replace("解析失败自动跳过", "解析失败阻断（block）")
        return
    d = ApprovalDefinition(code=code, name=name, biz_type=biz_type, remark=remark)
    if variables_schema:
        d.variables_schema = json.dumps(variables_schema, ensure_ascii=False)
    db.add(d)
    db.flush()
    for entry in nodes:
        sign_mode = "or"
        node_type = "approval"
        branches = None
        default_seq = None
        if isinstance(entry, dict):
            seq, node_name = entry["seq"], entry["name"]
            sign_mode = entry.get("sign_mode", "or")
            node_type = entry.get("node_type", "approval")
            branches = entry.get("branches")
            default_seq = entry.get("default_seq")
            if "users" in entry:
                ids, names = [], []
                for username in entry["users"]:
                    u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
                    if not u:
                        break
                    ids.append(str(u.id))
                    names.append(u.name or u.username)
                else:
                    # 生产环境不把固定的演示账号当审批人（历史 dev 种子遗留时也按组织岗/超管兜底）
                    fb = _org_fallback(entry["users"])
                    if fb and not _is_dev_env():
                        approver_type, approver_value = fb
                        approver_name, chain_levels = node_name, None
                        _ensure_block_option(d)
                    else:
                        approver_type, approver_value = "USER", ",".join(ids)
                        approver_name, chain_levels = ",".join(names), None
                    db.add(
                        ApprovalNode(
                            definition_id=d.id,
                            seq=seq,
                            node_name=node_name,
                            approver_type=approver_type,
                            approver_value=approver_value,
                            approver_name=approver_name,
                            chain_levels=chain_levels,
                            sign_mode=sign_mode,
                        )
                    )
                    continue
                # 任一账号缺失：直接跳过会让初始化那次种子丢节点（生产演示账号本就缺失）→
                # 按组织岗位（单声明）/ 超管角色兜底建节点，第二次种子再由 repair 对齐。
                fb = _org_fallback(entry["users"])
                if fb:
                    approver_type, approver_value = fb
                    approver_name = node_name
                    _ensure_block_option(d)
                else:
                    approver_type, approver_value = "ROLE", "super"
                    approver_name = f"{node_name}（未找到账号，{_FALLBACK_LABEL}）"
                db.add(
                    ApprovalNode(
                        definition_id=d.id,
                        seq=seq,
                        node_name=node_name,
                        node_type="approval",
                        approver_type=approver_type,
                        approver_value=approver_value,
                        approver_name=approver_name,
                        chain_levels=None,
                        sign_mode=sign_mode,
                    )
                )
                continue
            approver_type, approver_value = entry.get("approver_type", "USER"), entry.get("approver_value", "")
            approver_name = node_name
            chain_levels = entry.get("chain_levels")
        else:
            seq, node_name = entry[0], entry[1]
            if len(entry) == 3:
                u = db.scalar(select(User).where(User.username == entry[2], User.deleted == 0))
                fb = _org_fallback([entry[2]])
                if not u or (fb and not _is_dev_env()):
                    # **不能静默丢节点**：生产环境不播演示账号（manager1 / leader1），
                    # 旧实现直接 continue → 定义变成「空节点」，提交审批报「流程定义未配置节点」，
                    # 模型中心所有走审批的单据开箱即不可用。
                    # FB202612150016 #16①：有组织岗位回落的按岗位落节点（并打 block）；
                    # 没有回落的才退成**超管角色节点**（带标记），管理员在「流程设置」里改实际审批人。
                    # 生产环境即使演示账号存在（历史 dev 种子遗留）也不用它当审批人。
                    if fb:
                        approver_type, approver_value = fb
                        approver_name = node_name
                        chain_levels = None
                        _ensure_block_option(d)
                    else:
                        approver_type, approver_value = "ROLE", "super"
                        approver_name = f"{node_name}（未找到账号 {entry[2]}，{_FALLBACK_LABEL}）"
                        chain_levels = None
                else:
                    approver_type, approver_value, approver_name, chain_levels = (
                        "USER",
                        str(u.id),
                        u.name or u.username,
                        None,
                    )
            else:
                approver_type, approver_value = entry[2], entry[3]
                approver_name = node_name
                chain_levels = entry[4] if len(entry) > 4 else None
        db.add(
            ApprovalNode(
                definition_id=d.id,
                seq=seq,
                node_name=node_name,
                node_type=node_type,
                approver_type=approver_type,
                approver_value=approver_value,
                approver_name=approver_name,
                chain_levels=chain_levels,
                sign_mode=sign_mode,
                branches=json.dumps(branches, ensure_ascii=False) if branches else None,
                default_seq=default_seq,
            )
        )
    db.flush()
    # 种子定义一律 fail-closed（FB202612170001 P0-4）：解析不到审批人 → 70007 阻断
    _ensure_block_option(d)
    # 线性定义自动生成等价 LogicFlow 图
    d.process_graph = dumps_graph(build_process_graph([n for n in d.nodes if n.deleted == 0]))


def _seed_depts(db: Session) -> None:
    """部门树幂等种子：缺失补建，已有行同步 parent_id（上下级关系由代码维护）。

    已被管理员软删（deleted != 0）的演示部门不再重建，也不把其软删行挂回父级。
    """
    by_code: dict[str, Dept] = {}
    for name, code, _parent_code in DEPTS:
        d = db.scalar(select(Dept).where(Dept.code == code).limit(1))
        if not d:
            d = Dept(name=name, code=code)
            db.add(d)
            db.flush()
        if not d.deleted:
            by_code[code] = d
    for _name, code, parent_code in DEPTS:
        if code not in by_code:
            continue
        if parent_code and parent_code in by_code:
            by_code[code].parent_id = by_code[parent_code].id
        elif not parent_code:
            by_code[code].parent_id = None
    db.flush()


def _seed_org_memberships(db: Session) -> None:
    """任职种子（幂等）：admin 主部门=综合管理部；manager1=综合管理部负责人；leader1=总经办负责人。

    配合 OA 请假演示流程（DEPT_LEADER → PARENT_DEPT_LEADER）：admin 发起请假
    → manager1（本部门负责人）→ leader1（上级总经办负责人）。
    """
    from app.modules.admin import org  # noqa: PLC0415 避免种子与模块加载循环
    from app.modules.admin.models import UserDept  # noqa: PLC0415

    def _ud(username: str, dept_code: str, is_leader: bool) -> None:
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        d = db.scalar(select(Dept).where(Dept.code == dept_code, Dept.deleted == 0))
        if not u or not d:
            return
        row = db.scalar(
            select(UserDept).where(
                UserDept.user_id == u.id, UserDept.dept_id == d.id, UserDept.deleted == 0
            )
        )
        if not row:
            row = UserDept(user_id=u.id, dept_id=d.id)
            db.add(row)
            db.flush()
        row.is_primary = 1
        row.is_leader = 1 if is_leader else 0
        u.dept_id = d.id
        u.dept_name = d.name
        org.sync_primary_membership(db, u)

    _ud("admin", "D04", False)
    _ud("manager1", "D04", True)
    _ud("leader1", "D00", True)


# (key, name, category, icon, sort, flow_code, description, fields)
OA_FORMS = [
    (
        "leave_application",
        "请假申请",
        "leave",
        "Calendar",
        1,
        "oa_leave_approve",
        "员工请假申请（事假/病假/年假/调休）",
        [
            {
                "key": "leave_type",
                "label": "请假类型",
                "type": "select",
                "required": True,
                "options": ["事假", "病假", "年假", "调休"],
                "expose_variable": True,
            },
            {"key": "date_range", "label": "起止日期", "type": "daterange", "required": True},
            {"key": "reason", "label": "请假事由", "type": "textarea", "required": True, "maxlength": 500},
        ],
    ),
    (
        "expense_application",
        "报销申请",
        "expense",
        "Money",
        2,
        "oa_expense_approve",
        "费用报销申请（差旅/办公/招待等）",
        [
            {"key": "amount", "label": "报销金额", "type": "money", "required": True, "expose_variable": True},
            {
                "key": "expense_type",
                "label": "费用类别",
                "type": "select",
                "required": True,
                "options": ["差旅", "办公", "招待", "其他"],
            },
            {"key": "reason", "label": "报销事由", "type": "textarea", "required": True, "maxlength": 500},
            {"key": "attachments", "label": "票据附件", "type": "file", "required": False},
        ],
    ),
    (
        "seal_application",
        "用章申请",
        "admin",
        "Stamp",
        3,
        "oa_seal_approve",
        "印章使用申请",
        [
            {
                "key": "seal_type",
                "label": "印章类型",
                "type": "select",
                "required": True,
                "options": ["公章", "合同专用章", "财务专用章", "法人章"],
                "expose_variable": True,
            },
            {"key": "purpose", "label": "用途说明", "type": "textarea", "required": True, "maxlength": 500},
            {"key": "copies", "label": "文件份数", "type": "number", "required": True},
        ],
    ),
]


def _seed_oa_forms(db: Session) -> None:
    """OA 示例表单：published，绑定对应两级审批定义。"""
    from app.modules.oa.models import OaForm  # noqa: PLC0415 避免种子与模块加载循环

    for key, name, category, icon, sort, flow_code, description, fields in OA_FORMS:
        # 任意历史版本（含已软删）存在即跳过：管理员删除的种子表单不应被再次 init_data 复活
        if db.scalar(select(OaForm.id).where(OaForm.key == key).limit(1)):
            continue
        flow_id = db.scalar(
            select(ApprovalDefinition.id).where(
                ApprovalDefinition.code == flow_code, ApprovalDefinition.deleted == 0
            )
        )
        db.add(
            OaForm(
                key=key,
                name=name,
                form_version=1,
                status="published",
                category=category,
                icon=icon,
                sort=sort,
                description=description,
                schema_json=json.dumps({"fields": fields}, ensure_ascii=False),
                flow_definition_id=flow_id,
                published_at=datetime.now(),
            )
        )


# (key, name, sort, layout)：预置报价模板（published），key+tpl_version=1 存在即跳过
QUOTE_TEMPLATES = [
    (
        "standard",
        "标准报价单",
        1,
        {
            "headerHtml": "<h2>报价单</h2><p>上海机动车检测认证技术研究中心有限公司</p>",
            "introHtml": "感谢贵司垂询。根据所述需求，报价明细如下：",
            "termsHtml": "<p>1. 付款方式：合同签订后 7 个工作日内支付 50% 预付款，交付验收后支付余款。</p>"
            "<p>2. 交付周期：以双方确认的项目计划为准。</p><p>3. 本报价含 6% 增值税。</p>",
            "footerHtml": "<p>联系电话：021-xxxx-xxxx　邮箱：sales@example.com</p>",
            "validDays": 30,
            "itemColumns": [
                {"key": "spec", "label": "", "visible": True},
                {"key": "unit", "label": "", "visible": True},
                {"key": "remark", "label": "", "visible": True},
            ],
        },
    ),
    (
        "simple",
        "简洁版报价单",
        2,
        {
            "headerHtml": "<h2>报价单</h2>",
            "introHtml": "根据贵司需求，报价如下：",
            "termsHtml": "<p>付款方式：一次性付款。报价含税。</p>",
            "footerHtml": "",
            "validDays": 15,
            "itemColumns": [
                {"key": "spec", "label": "", "visible": False},
                {"key": "unit", "label": "", "visible": True},
                {"key": "remark", "label": "", "visible": False},
            ],
        },
    ),
    (
        "bilingual",
        "中英文版报价单",
        3,
        {
            "headerHtml": "<h2>报价单 Quotation</h2><p>SMVIC Co., Ltd.</p>",
            "introHtml": "感谢垂询，报价明细如下。/ Thank you for your inquiry. Please find our quotation below.",
            "termsHtml": "<p>1. 付款 Payment: 50% advance, balance on delivery.</p>"
            "<p>2. 有效期 Validity: 30 days from issue date.</p>",
            "footerHtml": "<p>Tel: 021-xxxx-xxxx　Email: sales@example.com</p>",
            "validDays": 30,
            "itemColumns": [
                {"key": "spec", "label": "规格 Spec", "visible": True},
                {"key": "unit", "label": "单位 Unit", "visible": True},
                {"key": "remark", "label": "备注 Remark", "visible": True},
            ],
        },
    ),
]


def _seed_quote_templates(db: Session) -> None:
    """预置报价模板：published（幂等：同 key+tpl_version=1 存在即跳过，同 _seed_oa_forms 口径）。"""
    from app.modules.sales.models import SalesQuoteTemplate  # noqa: PLC0415 避免种子与模块加载循环

    for key, name, sort, layout in QUOTE_TEMPLATES:
        if db.scalar(
            select(SalesQuoteTemplate).where(
                SalesQuoteTemplate.key == key, SalesQuoteTemplate.tpl_version == 1, SalesQuoteTemplate.deleted == 0
            )
        ):
            continue
        db.add(
            SalesQuoteTemplate(
                key=key,
                name=name,
                tpl_version=1,
                status="published",
                sort=sort,
                layout_json=json.dumps(layout, ensure_ascii=False),
                published_at=datetime.now(),
            )        )


KNOWLEDGE_PRESETS = [
    (
        "工时填报操作指引",
        "工时",
        "路径：工作台 → 我的工时 → 填报。选择日期（默认今天），每行选择合同与任务后填写工时（0.5-24 小时）"
        "与工作内容；支持 AI 预填草稿（需人工核对后提交）。草稿可保存，提交后进入审批；"
        "被驳回的工时可修改后重新提交。",
    ),
    (
        "OA 申请操作指引",
        "OA",
        "路径：OA → 发起申请。选择表单类型后填写字段并提交，进入审批流；"
        "同表单支持 AI 预填（参考本人历史已批准申请，需人工核对）。"
        "「我的申请」可查看进度与撤回；审批通过后会回写表单状态。",
    ),
    (
        "合同创建与审批指引",
        "合同",
        "路径：合同 → 新增合同。支持 AI 合同识别（上传 pdf/docx/txt/jpg/png 抽取字段草稿）"
        "与 AI 风险审查（仅提示不拦截）。提交后按审批流逐级审批，通过后发放正式合同编号 HT...。",
    ),
    (
        "开票登记指引",
        "财务",
        "路径：财务 → 发票。结算单经客户确认后发起开票申请，审批通过生成发票记录；"
        "财务在发票列表点「登记」补录发票号/金额/税率/购买方/销售方/日期，"
        "支持上传发票图片或 PDF 进行 AI 识别回填，金额与结算金额不一致时系统会提示核对。",
    ),
    (
        "采购申请操作指引",
        "采购",
        "路径：采购 → 采购申请 → 新增。逐行填写物资名称/规格/单位/数量/预估单价；"
        "每行可用「价格参考」查看同品名历史采购均价/区间/最近价与 AI 点评。"
        "提交后走会签审批，通过后可转采购合同。",
    ),
    (
        "样品管理指引",
        "任务",
        "样品随任务登记：任务编辑页「样品信息」区逐行填写名称/型号/VIN/车型/日期，"
        "支持「拍照识别」上传样品标签照片自动回填（需人工核对）。"
        "任务提交审批时发放样品编号（任务号-01 起）；出入库在样品列表操作并留存流水。",
    ),
    (
        "AI 功能通用说明",
        "AI",
        "全站 AI 能力由管理员在「AI 中心 → AI 设置」统一开关与限配额；"
        "AI 产出均为草稿/建议，须人工确认后才会保存或提交；"
        "AI 未配置或功能停用时，相关入口自动隐藏或降级为手工/搜索模式。",
    ),
]


def _seed_knowledge(db: Session) -> None:
    """预置知识库操作手册（幂等：同标题存在即跳过；dev 库由 alembic 迁移插入，此处兜底测试/新装库）。"""
    from app.modules.aicenter.models import KnowledgeEntry  # noqa: PLC0415

    for title, category, content in KNOWLEDGE_PRESETS:
        if db.scalar(select(KnowledgeEntry).where(KnowledgeEntry.title == title, KnowledgeEntry.deleted == 0)):
            continue
        db.add(KnowledgeEntry(title=title, category=category, content=content))


def _seed_authorizations(db: Session) -> None:
    """演示授权（B9-C3）：给演示账号播种基础授权，避免开箱即用就被拦截。

    幂等：按 (user, auth_type, role_code) 查重；授权范围留空 = 不限。
    职责分离示范：编制（manager1）/ 复核批准（leader1、tech1、qa1）分属不同人。
    """
    db.flush()  # 单号规则可能尚未落库（autoflush=False）
    demo = (
        ("manager1", "test_item", "", "部门负责人 · 检测项目操作授权"),
        ("manager1", "report_role", "preparer", "报告编制授权"),
        ("manager1", "report_role", "signer", "报告用章授权"),
        ("leader1", "test_item", "", "分管领导 · 检测项目操作授权"),
        ("leader1", "report_role", "approver", "报告批准授权"),
        ("leader1", "report_role", "reviewer", "报告复核授权"),
        ("test1", "test_item", "", "试验岗 · 检测项目操作授权"),
        ("tech1", "test_item", "", "技术负责人 · 检测项目操作授权"),
        ("tech1", "report_role", "approver", "报告批准授权"),
        ("qa1", "test_item", "", "质量负责人 · 检测项目操作授权"),
        ("qa1", "report_role", "approver", "报告批准授权"),
    )
    now = datetime.now().replace(microsecond=0)
    for username, auth_type, role_code, remark in demo:
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        if not u:
            continue
        exists = db.scalar(
            select(HrAuthorization).where(
                HrAuthorization.user_id == u.id,
                HrAuthorization.auth_type == auth_type,
                HrAuthorization.role_code == role_code,
                HrAuthorization.deleted == 0,
            )
        )
        if exists:
            continue
        a = HrAuthorization(
            auth_no=next_no(db, "hr_authorization"),
            user_id=u.id,
            user_name=u.name or u.username,
            auth_type=auth_type,
            role_code=role_code,
            valid_from=now,
            status="active",
            applicant_id=u.id,
            applicant_name=u.name or "",
            approver_id=u.id,
            approver_name=u.name or "",
            activated_at=now,
            remark=remark,
            create_by=u.id,
        )
        db.add(a)
        db.flush()
        db.add(
            HrAuthorizationEvent(
                authorization_id=a.id,
                auth_no=a.auth_no,
                event_type="create",
                from_status="",
                to_status="active",
                operator_id=u.id,
                operator_name=u.name or "",
                reason="演示种子授权",
                effective_at=now,
                snapshot="{}",
            )
        )


#: 集成适配连接（模型中心 0.38.0）—— **默认全部 disabled**：本期只留桩，不真实对接。
#: 只有 `wecom` / `wtcs` 在 `integration/adapters.py::ADAPTERS` 里有占位适配器；
#: 其余四个是规划中的连接，重试时会明确报「未登记的连接」（90001），不会假装成功。
SEED_LINKS: tuple[dict, ...] = (
    {
        "link_key": "wecom",
        "name": "企业微信",
        "system": "wecom",
        "direction": "outbound",
        "endpoint": "预留：应用消息 / 待办推送",
        "remark": "审批待办与通知外发（已接真实企微应用消息通道）",
    },
    {
        "link_key": "email",
        "name": "邮件网关",
        "system": "smtp",
        "direction": "outbound",
        "endpoint": "预留：SMTP 邮件发送",
        "remark": "SMTP 邮件通道（复用系统设置邮件配置，已支持队列投递与测试发送）",
    },
    {
        "link_key": "wtcs",
        "name": "WTCS 试验管理",
        "system": "wtcs",
        "direction": "bidirectional",
        "endpoint": "预留：任务推送 / 状态回写",
        "remark": "试验任务与结果回传（占位适配器已登记）",
    },
    {
        "link_key": "erp",
        "name": "ERP",
        "system": "erp",
        "direction": "bidirectional",
        "endpoint": "预留：物料 / 结算同步",
        "remark": "规划中，适配器未实现",
    },
    {
        "link_key": "plm",
        "name": "PLM",
        "system": "plm",
        "direction": "inbound",
        "endpoint": "预留：数模与版本链同步",
        "remark": "规划中，适配器未实现",
    },
    {
        "link_key": "mes",
        "name": "车间 MES",
        "system": "mes",
        "direction": "bidirectional",
        "endpoint": "预留：工单 / 报工同步",
        "remark": "规划中，适配器未实现（与本仓 mes 域无关，指外部车间系统）",
    },
)


def _seed_intg_links(db: Session) -> int:
    """集成连接配置（幂等：按 `link_key` 查重，**不覆盖**管理员改过的 status / endpoint）。"""
    created = 0
    for item in SEED_LINKS:
        exists = db.scalar(select(IntgLink.id).where(IntgLink.link_key == item["link_key"], IntgLink.deleted == 0))
        if exists:
            continue
        db.add(IntgLink(status="disabled", **item))
        created += 1
    db.commit()
    return created


def _seed_default_warehouse(db: Session) -> str:
    """新库种一个默认仓库（LOW 最佳实践）：否则装完无法直接选仓库建出入库单。"""
    from app.modules.asset.models import Warehouse  # noqa: PLC0415

    if db.scalar(select(Warehouse.id).limit(1)) is not None:
        return "exists"
    db.add(
        Warehouse(
            code="WH01",
            name="默认仓库",
            status="enabled",
            remark="系统默认仓库",
        )
    )
    db.flush()
    return "created"


def main() -> None:
    from app.core.config import settings as _settings  # noqa: PLC0415

    db: Session = SessionLocal()
    try:
        perm_to_id = _seed_menus(db)
        super_role = _seed_roles(db, perm_to_id)
        _seed_admin(db, super_role)
        _seed_configs(db)
        _seed_dicts(db)
        _seed_default_warehouse(db)
        _seed_number_rules(db)
        _seed_depts(db)
        _seed_org_memberships(db)
        _seed_flows(db)
        intg_links = _seed_intg_links(db)
        _seed_oa_forms(db)
        _seed_quote_templates(db)
        _seed_knowledge(db)
        _seed_authorizations(db)
        # E1 企业微信移植：全模拟组织 / 人员 / 标签（幂等，重复跑不重复建）
        # —— 40 个 mock 账号（`mock001…mock040` / `Mock@123456`）同样是公开演示口令，
        #    `ENV=prod` 时**整批跳过**；依赖它们的 39 个企微模板流程也一并跳过
        #    （模板节点的审批人指向 `wc_tag_*` 角色 / WC 部门，缺了组织会留下悬空引用）。
        from app.seeds import wecom_org  # noqa: PLC0415 避免种子与模块加载循环

        wc_summary: dict | str = "skipped(prod)"
        wt_summary: dict | str = "skipped(prod)"
        if _settings.is_dev:
            wc_summary = wecom_org.import_org(db)
            db.commit()
            # E1 企业微信移植：39 个在用审批模板 → OA 表单 + 审批定义（幂等）
            from app.seeds import wecom_templates  # noqa: PLC0415 避免种子与模块加载循环

            wt_summary = wecom_templates.import_templates(db)
            db.commit()
        # B6 设备台账 / 能耗 / 预警（幂等）
        from app.seeds import equipment_seed  # noqa: PLC0415 避免种子与模块加载循环

        eq_summary = equipment_seed.import_equipment(db)
        db.commit()
        # B8 安全巡检：计划 / 记录 / 隐患（幂等）
        from app.seeds import safety_seed  # noqa: PLC0415 避免种子与模块加载循环

        sf_summary = safety_seed.import_safety(db)
        db.commit()
        # B8 作业申请流程：叉车 / 吊装 / 高处 / 动火 4 类表单 + 审批定义（幂等）
        from app.seeds import work_apply_forms  # noqa: PLC0415 避免种子与模块加载循环

        wa_summary = work_apply_forms.import_work_apply_forms(db)
        db.commit()
        # 模型中心（0.34.0）：3 个内置工艺模板 / 32 行工序（幂等，已存在整模板跳过）
        from app.seeds import process_templates  # noqa: PLC0415 避免种子与模块加载循环

        pt_summary = process_templates.import_process_templates(db)
        db.commit()
        # 0.45.0 计量与校准：强检类别标准 20 类（幂等，按 category_code）
        from app.seeds import metrology_standards  # noqa: PLC0415 避免种子与模块加载循环

        ms_summary = metrology_standards.seed_strong_standards(db)
        db.commit()
        # 0.47.0 资源总控：GB/T 14885 分类 216 条（幂等，按 full_code）
        from app.seeds import asset_categories  # noqa: PLC0415

        ac_summary = asset_categories.seed_asset_categories(db)
        db.commit()
        print(
            f"seed ok: menus={len(perm_to_id)} perms, dicts={len(DICTS)}, rules={len(NUMBER_RULES)}, "
            f"wecom_org={wc_summary}, wecom_templates={wt_summary}, "
            f"equipment={eq_summary}, safety={sf_summary}, work_apply={wa_summary}, "
            f"process_templates={pt_summary}, strong_standards={ms_summary}, "
            f"asset_categories={ac_summary}, intg_links={intg_links}"
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
