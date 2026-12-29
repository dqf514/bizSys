"""流程与事件订阅的**显式装配点**（F5）。

历史问题：各业务域在 ``service.py`` 模块级调用 ``subscribe()``，真正生效依赖
``main.py`` 里那些 ``# noqa`` import —— 少一个 import，对应单据就会**永久卡在
approving**，而且不报错、只能靠人肉排查。

F5 起所有订阅集中在这里显式安装：

- :func:`registry.install_runtime` —— 通用流程回写（注册表里 managed=True 的单据）；
- 各业务域的 ``register_flow_handlers()`` —— 域内自管的状态回写与副作用。

装配顺序有意义（P1-27）：**域处理器先装、通用运行时最后装**。

判断依据（不是照抄注释，而是从代码语义推出来的）：

- 各域 `register_flow_handlers()` 注册的订阅者都按 `biz_type` 过滤，且只处理
  `managed=False` 的历史单据（contract / task / report / settlement / invoice /
  purchase_* / tender_award / oa），并且**以 `status == "approving"` 作为前置守卫**
  （如 `report/service.py::_handle_completed`：`if r.status != "approving": return`）。
- 通用运行时只处理 `managed=True` 的单据（`registry.apply_result` 开头就 `return None`）。

今天两者按 biz_type 互斥，顺序不影响结果；但一旦将来某类单据既有域订阅者又
`managed=True`，**通用回写先跑会把状态改成 approved，域订阅者的 `approving` 守卫
就会静默 no-op**（状态回写丢失且不报错）。所以正确语义是「域钩子看到改状态**前**
的单据」，即域处理器先装、通用运行时最后装 —— 与模块 docstring 的声明一致，
此前的代码顺序与注释相反。
"""

from app.common.events import handler_count

_installed = False


def install() -> None:
    """安装全部流程与事件订阅（幂等）。由 ``app.main`` 在应用启动时调用。"""
    global _installed
    if _installed:
        return

    from app.modules.approval import registry

    # 0) 统一状态机（模型中心 0.34.0 起，`app/common/transitions.py`）。
    #    与事件订阅同理：**显式注册**，漏一个域就意味着那类单据的 `…/transition`
    #    端点一律 67004（未登记状态机），而不是悄悄按旧逻辑放行。
    from app.modules.project.flows import register_project_flows as _register_project_flows

    _register_project_flows()

    #    模型中心 0.36.0：数模 / MES 两个域的状态机 + 首批 16 条单据状态联动。
    #    同样**显式装配**（`modelcenter/wiring.py` 自带幂等守卫）。
    from app.modules.modelcenter.wiring import install as _mc_install

    _mc_install()

    # 1) 各域自管的审批处理器（先装：它们以 status == approving 为守卫）
    from app.modules.asset.material_service import register_material_req_flow_handlers as _material_req_handlers
    from app.modules.contract.service import register_flow_handlers as _contract_handlers
    from app.modules.finance.service import register_flow_handlers as _finance_handlers
    from app.modules.integration.notifier import register_flow_handlers as _notifier_handlers
    from app.modules.mes.outsourcing_ext import register_outsourcing_flow_handlers as _os_node_handlers
    from app.modules.oa.service import register_flow_handlers as _oa_handlers
    from app.modules.procurement.service import register_flow_handlers as _procurement_handlers
    from app.modules.production.service import register_flow_handlers as _production_handlers
    from app.modules.project.flow_handlers import register_flow_handlers as _project_handlers
    from app.modules.report.service import register_flow_handlers as _report_handlers
    from app.modules.sales.service import register_flow_handlers as _sales_handlers
    from app.modules.task.service import register_flow_handlers as _task_handlers

    for fn in (
        _contract_handlers,
        _finance_handlers,
        _oa_handlers,
        _procurement_handlers,
        _report_handlers,
        _sales_handlers,
        _task_handlers,
        _notifier_handlers,
        _project_handlers,
        _production_handlers,
        _material_req_handlers,
        _os_node_handlers,
    ):
        fn()

    # 2) 通用流程回写运行时（最后装：注册表托管的单据）
    registry.install_runtime()

    _installed = True


def installed() -> bool:
    """是否已装配（测试用）。"""
    return _installed


def status() -> dict:
    """装配状态（供诊断接口）。"""
    from app.common.events import registered_switches

    return {"installed": _installed, "handlers": handler_count(), "switches": registered_switches()}
