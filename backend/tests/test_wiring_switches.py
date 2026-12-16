"""模型中心的联动装配与事件开关（0.36.0 数模 + MES；0.37.0 质量 + 资产运维；0.38.0 EHS + 发运；
0.39.0 平台能力）。

- `modelcenter/wiring.py::install()` **幂等**（状态机 + 34 条订阅只装一次）；
- 34 个开关键统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`，
  全部落在 `events.registered_switches()` 白名单里（设置面板能列出、白名单外 key 被拒）；
- 写库的 6 条联动是 `critical=True`（失败回滚业务事务），纯通知是非 critical；
- 30 类单据的**边级权限码 + 基础六码**都必须在 `sys_menu` 里登记 —— 漏登记会让前端
  `TransitionBar` 全置灰，且没有任何角色能拿到被漏掉的权限点。
"""

from __future__ import annotations

from sqlalchemy import select

from app.common import events
from app.common.transitions import registered_flows
from app.core import response as R
from app.core.db import SessionLocal
from app.modules.admin.models import Menu
from app.modules.modelcenter import wiring

#: 30 类单据的权限码前缀（`modelcenter/ledger.py` 里 `Ledger.perm_prefix`）
PERM_PREFIXES = (
    "digitalasset:assetFile",
    "digitalasset:toolpath",
    "digitalasset:scan",
    "mes:clayBatch",
    "mes:clayMaterial",
    "mes:workOrder",
    "mes:changeRequest",
    "mes:amJob",
    "mes:coatJob",
    "mes:kitting",
    "mes:outsourcing",
    "quality:inspection",
    "quality:doc",
    "quality:ncr",
    "quality:capa",
    "quality:audit",
    "quality:kpi",
    "asset:maintOrder",
    "asset:calibration",
    "asset:fixture",
    "asset:softwareLicense",
    "asset:plateLog",
    "asset:turntableJob",
    # 0.45.0 计量与校准
    "asset:metrologyInstrument",
    "asset:metrologyPlan",
    "asset:metrologyAgency",
    "asset:metrologyStrong",
    "asset:metrologyCheck",
    "asset:metrologyCrm",
    "asset:metrologyLifecycle",
    # 0.48.0 资源扫码盘点
    "asset:resourceCheck",
    # 0.38.0 EHS + 交付
    "ehs:env",
    "ehs:oven",
    "ehs:chemical",
    "ehs:waste",
    "ehs:energy",
    "ehs:destroy",
    "project:shipment",
)


def _menu_perms() -> set[str]:
    db = SessionLocal()
    try:
        return {p for p in db.scalars(select(Menu.permission).where(Menu.deleted == 0)) if p}
    finally:
        db.close()


def test_install_is_idempotent():
    wiring.install()
    assert wiring.installed()
    before = events.handler_count()
    wiring.install()
    assert events.handler_count() == before


def test_flows_are_registered():
    wiring.install()
    codes = {f.code for f in registered_flows()}
    assert {
        "das_asset_file",
        "das_cam_toolpath",
        "das_scan_check",
        "mes_clay_batch",
        "mes_clay_material",
        "mes_work_order",
        "mes_change_request",
        "mes_am_job",
        "mes_coat_job",
        "mes_kitting",
        "mes_outsourcing",
        # 0.37.0
        "qms_inspection",
        "qms_controlled_doc",
        "qms_nonconformity",
        "qms_capa",
        "qms_internal_audit",
        "qms_kpi",
        "ast_maint_order",
        "ast_fixture",
        "ast_software_license",
        "ast_plate_log",
        "ast_turntable_job",
        # 0.38.0
        "prj_shipment",
        "ehs_env_record",
        "ehs_oven_record",
        "ehs_chemical",
        "ehs_waste_record",
        "ehs_energy_record",
        "ehs_destroy_record",
        # 0.48.0
        "ast_resource_check",
    } <= codes


def test_switch_keys_are_registered_and_whitelisted(client, admin_headers):
    wiring.install()
    keys = wiring.switch_keys()
    assert len(keys) == 34  # 0.58.1 +1：ast_maint_order_in_progress（设备状态镜像）
    assert len(set(keys)) == 34
    assert all(k.startswith("event.trigger.DocumentStatusChanged.mc.") for k in keys)

    # 0.39.0 补的三条平台能力联动（全部非 critical：纯通知）
    assert {
        wiring.switch_of("prj_shipment", "shipped"),
        wiring.switch_of("ehs_chemical", "disabled"),
        wiring.switch_of("project", "closed"),
        wiring.switch_of("ast_resource_check", "done"),
    } <= set(keys)

    registered = events.registered_switches()
    assert set(keys) <= {i["key"] for i in registered}

    critical = {i["key"] for i in registered if i["critical"]}
    expected_critical = {wiring.switch_of(bt, st) for _, bt, st, c in wiring.SUBSCRIPTIONS if c}
    assert len(expected_critical) == 6
    assert expected_critical <= critical

    # 设置面板与白名单同源：能列出就能配
    data = client.get("/api/v1/admin/automation", headers=admin_headers).json()["data"]
    panel = {s["key"] for e in data["events"] for s in e["switches"]}
    assert set(keys) <= panel

    # 白名单外的 key 一律拒（不静默跳过 —— 那会让调用方以为「保存成功」）
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"events": [{"key": "audit.strict.enabled", "enabled": False}]},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 白名单内的 key 可以正常保存（写回原值，不改变行为）
    key = keys[0]
    r = client.put(
        "/api/v1/admin/automation",
        headers=admin_headers,
        json={"events": [{"key": key, "enabled": True}]},
    ).json()
    assert r["code"] == 0, r


def test_flow_permissions_are_registered_in_menu():
    wiring.install()
    perms = _menu_perms()

    base_actions = ("list", "create", "edit", "delete", "export", "transition")
    missing = [
        f"{p}:{a}"
        for p in PERM_PREFIXES
        for a in base_actions
        if f"{p}:{a}" not in perms
    ]
    assert not missing, missing

    edge_missing = [
        e.perm
        for f in registered_flows()
        if f.code.startswith(("das_", "mes_", "qms_", "ast_", "ehs_", "prj_shipment"))
        for e in f.edges
        if e.perm and e.perm not in perms
    ]
    assert not edge_missing, edge_missing

    # 0.39.0 平台能力：BI / 看板 / 数据质量 6 个权限点 + 成本重算必须在菜单上登记，
    # 否则 `modelcenter/router.py` 的 13 个端点一个都授权不出去。
    platform_missing = [
        p
        for p in (
            "modelcenter:bi:view",
            "modelcenter:view:lifecycle",
            "modelcenter:view:quality",
            "modelcenter:view:resourceCost",
            "modelcenter:qc:view",
            "modelcenter:qc:scan",
            "project:cost:recalc",
        )
        if p not in perms
    ]
    assert not platform_missing, platform_missing
