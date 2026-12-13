"""资产运维台账路由（模型中心 0.37.0）—— asset 域第 5 个同前缀 router。

六类台账的九件套由 `modelcenter/ledger.py::register_routes` 装配；本文件只做 HTTP 装配，
业务规则在 `asset/maint_service.py`，状态机在 `asset/flows.py`，守卫在 `asset/guards.py`。

**不新建组织 / 公司 / 权限表**（沿用 asset 域惯例）：人员取 `sys_user`、设备取
`ast_equipment`，引用存在性由 `modelcenter/refs.py` 在写入时校验。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core import response as R
from app.core.route import EnvelopeRoute
from app.modules.asset import maint_service as svc
from app.modules.asset.flows import (
    CALIBRATION_FLOW,
    FIXTURE_FLOW,
    MAINT_ORDER_FLOW,
    PLATE_LOG_FLOW,
    SOFTWARE_LICENSE_FLOW,
    TURNTABLE_JOB_FLOW,
)
from app.modules.asset.maint_models import Calibration, Fixture, MaintOrder, PlateLog, SoftwareLicense, TurntableJob
from app.modules.modelcenter.ledger import Ledger, register_routes

maint_router = APIRouter(prefix="/asset", tags=["资产运维"], route_class=EnvelopeRoute)

_MAINT_ORDER_LEDGER = Ledger(
    model=MaintOrder,
    flow=MAINT_ORDER_FLOW,
    path="/maint-orders",
    perm_prefix="asset:maintOrder",
    module="asset",
    audit_prefix="asset_maint_order",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.maint_order_out,
    fields=svc.MAINT_ORDER_FIELDS,
    create=svc.create_maint_order,
    update=svc.update_maint_order,
    locked_states=("done",),
    search_cols=("order_no", "equipment_no", "maintainer", "content"),
    filter_cols=frozenset({"equipment_no", "order_type", "maintainer"}),
    range_cols=frozenset({"plan_date", "start_date", "end_date", "create_time"}),
    export_cols=(
        {"key": "orderNo", "label": "保养单号", "width": 18},
        {"key": "equipmentNo", "label": "设备编号", "width": 16},
        {"key": "orderType", "label": "工单类型", "width": 12},
        {"key": "planDate", "label": "计划日期", "width": 14},
        {"key": "startDate", "label": "开始日期", "width": 14},
        {"key": "endDate", "label": "完成日期", "width": 14},
        {"key": "maintainer", "label": "保养人", "width": 14},
        {"key": "cost", "label": "费用(元)", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="保养工单",
)

_CALIBRATION_LEDGER = Ledger(
    model=Calibration,
    flow=CALIBRATION_FLOW,
    path="/calibrations",
    perm_prefix="asset:calibration",
    module="asset",
    audit_prefix="asset_calibration",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.calibration_out,
    fields=svc.CALIBRATION_FIELDS,
    create=svc.create_calibration,
    update=svc.update_calibration,
    locked_states=("void",),
    search_cols=("calib_no", "asset_no", "asset_name", "agency"),
    filter_cols=frozenset({"asset_no", "calib_type", "agency", "result"}),
    range_cols=frozenset({"calib_date", "valid_until", "create_time"}),
    export_cols=(
        {"key": "calibNo", "label": "校准证书号", "width": 20},
        {"key": "assetNo", "label": "受校器具编号", "width": 18},
        {"key": "assetName", "label": "受校器具名称", "width": 22},
        {"key": "calibType", "label": "校准方式", "width": 12},
        {"key": "agency", "label": "校准机构", "width": 20},
        {"key": "calibDate", "label": "校准日期", "width": 14},
        {"key": "validUntil", "label": "有效期至", "width": 14},
        {"key": "statusHint", "label": "有效期状态", "width": 14},
        {"key": "statusText", "label": "台账状态", "width": 12},
    ),
    export_name="计量校准",
)

_FIXTURE_LEDGER = Ledger(
    model=Fixture,
    flow=FIXTURE_FLOW,
    path="/fixtures",
    perm_prefix="asset:fixture",
    module="asset",
    audit_prefix="asset_fixture",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.fixture_out,
    fields=svc.FIXTURE_FIELDS,
    create=svc.create_fixture,
    update=svc.update_fixture,
    guard_delete=svc.guard_fixture_delete,
    locked_states=("scrapped",),
    search_cols=("fixture_no", "fixture_name", "part_no", "workshop", "location"),
    filter_cols=frozenset({"fixture_type", "part_no", "workshop"}),
    range_cols=frozenset({"next_verify_date", "create_time"}),
    export_cols=(
        {"key": "fixtureNo", "label": "工装编号", "width": 18},
        {"key": "fixtureName", "label": "工装名称", "width": 22},
        {"key": "fixtureType", "label": "工装类型", "width": 12},
        {"key": "partNo", "label": "适用零件号", "width": 16},
        {"key": "workshop", "label": "所属车间", "width": 14},
        {"key": "lifeUses", "label": "额定次数", "width": 10},
        {"key": "usedCount", "label": "已用次数", "width": 10},
        {"key": "lifeHint", "label": "寿命状态", "width": 12},
        {"key": "nextVerifyDate", "label": "下次验证", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="工装夹具",
)

_SOFTWARE_LICENSE_LEDGER = Ledger(
    model=SoftwareLicense,
    flow=SOFTWARE_LICENSE_FLOW,
    path="/software-licenses",
    perm_prefix="asset:softwareLicense",
    module="asset",
    audit_prefix="asset_software_license",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.software_license_out,
    fields=svc.SOFTWARE_LICENSE_FIELDS,
    create=svc.create_software_license,
    update=svc.update_software_license,
    locked_states=("void",),
    search_cols=("license_no", "software_name", "vendor", "owner"),
    filter_cols=frozenset({"license_type", "vendor", "owner", "equipment_no"}),
    range_cols=frozenset({"purchase_date", "expire_date", "create_time"}),
    export_cols=(
        {"key": "licenseNo", "label": "许可编号", "width": 18},
        {"key": "softwareName", "label": "软件名称", "width": 22},
        {"key": "swVersion", "label": "版本号", "width": 12},
        {"key": "vendor", "label": "供应商", "width": 18},
        {"key": "licenseType", "label": "许可类型", "width": 12},
        {"key": "seats", "label": "席位数", "width": 10},
        {"key": "expireDate", "label": "到期日期", "width": 14},
        {"key": "statusHint", "label": "到期状态", "width": 14},
        {"key": "statusText", "label": "台账状态", "width": 12},
    ),
    export_name="软件许可",
)

_PLATE_LOG_LEDGER = Ledger(
    model=PlateLog,
    flow=PLATE_LOG_FLOW,
    path="/plate-logs",
    perm_prefix="asset:plateLog",
    module="asset",
    audit_prefix="asset_plate_log",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.plate_log_out,
    fields=svc.PLATE_LOG_FIELDS,
    create=svc.create_plate_log,
    update=svc.update_plate_log,
    guard_delete=svc.guard_plate_log_delete,
    locked_states=("disabled",),
    search_cols=("plate_no", "plate_name", "workshop", "location"),
    filter_cols=frozenset({"workshop", "precision_grade"}),
    range_cols=frozenset({"verify_date", "next_verify_date", "create_time"}),
    export_cols=(
        {"key": "plateNo", "label": "平台编号", "width": 18},
        {"key": "plateName", "label": "平台名称", "width": 22},
        {"key": "spec", "label": "规格尺寸", "width": 20},
        {"key": "workshop", "label": "所属车间", "width": 14},
        {"key": "precisionGrade", "label": "精度等级", "width": 12},
        {"key": "verifyDate", "label": "上次检定", "width": 14},
        {"key": "nextVerifyDate", "label": "下次检定", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="铸铁平台",
)

_TURNTABLE_JOB_LEDGER = Ledger(
    model=TurntableJob,
    flow=TURNTABLE_JOB_FLOW,
    path="/turntable-jobs",
    perm_prefix="asset:turntableJob",
    module="asset",
    audit_prefix="asset_turntable_job",
    not_found=R.ASSET_MAINT_NOT_FOUND,
    invalid_state=R.ASSET_MAINT_INVALID_STATE,
    out=svc.turntable_job_out,
    fields=svc.TURNTABLE_JOB_FIELDS,
    create=svc.create_turntable_job,
    update=svc.update_turntable_job,
    locked_states=("done",),
    search_cols=("job_no", "project_no", "part_no", "work_order_no", "plate_no", "operator"),
    filter_cols=frozenset({"project_no", "part_no", "work_order_no", "plate_no", "operator"}),
    range_cols=frozenset({"job_date", "create_time"}),
    export_cols=(
        {"key": "jobNo", "label": "作业单号", "width": 18},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "workOrderNo", "label": "关联工单", "width": 18},
        {"key": "plateNo", "label": "所用平台", "width": 16},
        {"key": "jobDate", "label": "作业日期", "width": 14},
        {"key": "angle", "label": "转角(度)", "width": 12},
        {"key": "durationHours", "label": "占用工时", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="转台作业",
)

register_routes(maint_router, _MAINT_ORDER_LEDGER)
register_routes(maint_router, _CALIBRATION_LEDGER)
register_routes(maint_router, _FIXTURE_LEDGER)
register_routes(maint_router, _SOFTWARE_LICENSE_LEDGER)
register_routes(maint_router, _PLATE_LOG_LEDGER)
register_routes(maint_router, _TURNTABLE_JOB_LEDGER)
