"""EHS 域路由（模型中心 0.38.0）。

六类单据的九件套由 `modelcenter/ledger.py::register_routes` 装配；销毁单额外提供
`POST /ehs/destroy-records/{rid}/submit`（走 `registry.submit_flow`，**不允许人工直通**）。

销毁单的提交 / 批准 / 驳回三条边是 **engine-bound**：人工流转端点一律 67007，
`GET …/transitions` 也不输出它们 —— 前端渲染的是独立的「提交审批」按钮；
批准后走人工边「执行销毁」（带「必须有见证人」守卫）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.route import EnvelopeRoute
from app.modules.approval import registry
from app.modules.auth.models import User
from app.modules.ehs import service as svc
from app.modules.ehs.flows import (
    CHEMICAL_FLOW,
    DESTROY_RECORD_FLOW,
    ENERGY_RECORD_FLOW,
    ENV_RECORD_FLOW,
    OVEN_RECORD_FLOW,
    WASTE_RECORD_FLOW,
)
from app.modules.ehs.models import Chemical, DestroyRecord, EnergyRecord, EnvRecord, OvenRecord, WasteRecord
from app.modules.modelcenter.ledger import Ledger, load, register_routes

router = APIRouter(prefix="/ehs", tags=["EHS"], route_class=EnvelopeRoute)

#: 销毁单绑定（`approval/registry.py::BINDINGS` 里的 `mc_destroy_record`）
DESTROY_RECORD_BIZ_TYPE = "mc_destroy_record"

_DESTROY_LEDGER = Ledger(
    model=DestroyRecord,
    flow=DESTROY_RECORD_FLOW,
    path="/destroy-records",
    perm_prefix="ehs:destroy",
    module="ehs",
    audit_prefix="ehs_destroy_record",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.destroy_record_out,
    fields=svc.DESTROY_RECORD_FIELDS,
    create=svc.create_destroy_record,
    update=svc.update_destroy_record,
    # 审批中不可改（否则改掉待审批的内容）；**已批准仍可编辑** —— 执行销毁前补见证人要走编辑接口
    locked_states=("approving", "destroyed"),
    search_cols=("destroy_no", "object_ref", "project_no", "witness", "executor", "reason"),
    filter_cols=frozenset({"object_type", "object_ref", "project_no", "method", "witness", "executor"}),
    range_cols=frozenset({"destroy_date", "create_time"}),
    export_cols=(
        {"key": "destroyNo", "label": "销毁单号", "width": 18},
        {"key": "objectType", "label": "对象类型", "width": 12},
        {"key": "objectRef", "label": "对象标识", "width": 20},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "method", "label": "销毁方式", "width": 12},
        {"key": "qty", "label": "数量", "width": 10},
        {"key": "witness", "label": "见证人", "width": 14},
        {"key": "executor", "label": "执行人", "width": 14},
        {"key": "destroyDate", "label": "销毁日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="销毁单",
)


@router.post("/destroy-records/{rid}/submit", name="ehs_destroy_record_submit")
def submit_destroy_record(
    rid: int,
    request: Request,
    current: User = Depends(require_perm("ehs:destroy:submit")),
    db: Session = Depends(get_db),
):
    """提交销毁单审批（**不允许人工直通**：未配置启用的流程定义直接报错）。

    批准 / 驳回后的副作用挂在 registry 的 `on_approved` / `on_rejected` 钩子上 ——
    不走 `DocumentStatusChanged`，因为 flow.code（`ehs_destroy_record`）
    与 binding.biz_type（`mc_destroy_record`）不是同一个键。
    """
    row = load(db, _DESTROY_LEDGER, rid)
    instance, _row = registry.submit_flow(
        db,
        DESTROY_RECORD_BIZ_TYPE,
        row.id,
        title=f"{row.destroy_no} {row.object_ref}",
        initiator=current,
        variables={
            "object_type": row.object_type,
            "object_ref": row.object_ref,
            "project_no": row.project_no,
            "method": row.method,
        },
        form_snapshot={
            "destroyNo": row.destroy_no,
            "objectType": row.object_type,
            "objectRef": row.object_ref,
            "projectNo": row.project_no,
            "method": row.method,
            "qty": float(row.qty) if row.qty is not None else None,
            "reason": row.reason or "",
        },
    )
    audit(
        db,
        user_id=current.id,
        module="ehs",
        action="ehs_destroy_record_submit",
        biz_type=DESTROY_RECORD_FLOW.code,
        biz_id=row.id,
        detail={"destroyNo": row.destroy_no, "instanceId": instance.id if instance else 0},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    data = svc.destroy_record_out(row)
    data["flowInstanceId"] = instance.id if instance else None
    return data


_ENV_LEDGER = Ledger(
    model=EnvRecord,
    flow=ENV_RECORD_FLOW,
    path="/env-records",
    perm_prefix="ehs:env",
    module="ehs",
    audit_prefix="ehs_env_record",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.env_record_out,
    fields=svc.ENV_RECORD_FIELDS,
    create=svc.create_env_record,
    update=svc.update_env_record,
    locked_states=("confirmed",),
    search_cols=("point_code", "zone", "recorder"),
    filter_cols=frozenset({"point_code", "zone", "zone_level", "shift", "result", "recorder"}),
    range_cols=frozenset({"record_date", "create_time"}),
    export_cols=(
        {"key": "pointCode", "label": "监测点位", "width": 18},
        {"key": "zone", "label": "所在区域", "width": 16},
        {"key": "zoneLevel", "label": "区域等级", "width": 12},
        {"key": "recordDate", "label": "记录日期", "width": 14},
        {"key": "shift", "label": "班次", "width": 10},
        {"key": "temperature", "label": "温度(℃)", "width": 12},
        {"key": "humidity", "label": "湿度(%)", "width": 12},
        {"key": "dust", "label": "粉尘", "width": 12},
        {"key": "noise", "label": "噪声", "width": 12},
        {"key": "result", "label": "监测结果", "width": 12},
        {"key": "recorder", "label": "记录人", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="环境监测记录",
)

_OVEN_LEDGER = Ledger(
    model=OvenRecord,
    flow=OVEN_RECORD_FLOW,
    path="/oven-records",
    perm_prefix="ehs:oven",
    module="ehs",
    audit_prefix="ehs_oven_record",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.oven_record_out,
    fields=svc.OVEN_RECORD_FIELDS,
    create=svc.create_oven_record,
    update=svc.update_oven_record,
    locked_states=("confirmed",),
    search_cols=("oven_record_no", "oven_no", "project_no", "part_no", "operator"),
    filter_cols=frozenset({"oven_no", "project_no", "part_no", "result", "operator"}),
    range_cols=frozenset({"bake_date", "create_time"}),
    export_cols=(
        {"key": "ovenRecordNo", "label": "烘箱记录单号", "width": 18},
        {"key": "ovenNo", "label": "烘箱设备", "width": 16},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "partNo", "label": "零件号", "width": 16},
        {"key": "bakeDate", "label": "烘烤日期", "width": 14},
        {"key": "temperature", "label": "设定温度(℃)", "width": 14},
        {"key": "durationHours", "label": "保温时长(h)", "width": 14},
        {"key": "operator", "label": "操作人", "width": 14},
        {"key": "result", "label": "烘烤结果", "width": 12},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="烘箱记录",
)

_CHEMICAL_LEDGER = Ledger(
    model=Chemical,
    flow=CHEMICAL_FLOW,
    path="/chemicals",
    perm_prefix="ehs:chemical",
    module="ehs",
    audit_prefix="ehs_chemical",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.chemical_out,
    fields=svc.CHEMICAL_FIELDS,
    create=svc.create_chemical,
    update=svc.update_chemical,
    search_cols=("chemical_code", "name", "cas_no", "storage_location", "owner"),
    filter_cols=frozenset({"chemical_code", "category", "storage_location", "owner"}),
    range_cols=frozenset({"expire_date", "create_time"}),
    export_cols=(
        {"key": "chemicalCode", "label": "危化品编码", "width": 18},
        {"key": "name", "label": "名称", "width": 22},
        {"key": "casNo", "label": "CAS 号", "width": 14},
        {"key": "category", "label": "危险类别", "width": 12},
        {"key": "spec", "label": "规格", "width": 12},
        {"key": "unit", "label": "单位", "width": 10},
        {"key": "storageLocation", "label": "存放位置", "width": 18},
        {"key": "stockQty", "label": "当前库存", "width": 12},
        {"key": "safetyStock", "label": "安全库存", "width": 12},
        {"key": "expireDate", "label": "有效期至", "width": 14},
        {"key": "owner", "label": "责任人", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="危化品台账",
)

_WASTE_LEDGER = Ledger(
    model=WasteRecord,
    flow=WASTE_RECORD_FLOW,
    path="/waste-records",
    perm_prefix="ehs:waste",
    module="ehs",
    audit_prefix="ehs_waste_record",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.waste_record_out,
    fields=svc.WASTE_RECORD_FIELDS,
    create=svc.create_waste_record,
    update=svc.update_waste_record,
    locked_states=("disposed",),
    search_cols=("waste_no", "source", "project_no", "storage_location", "disposer"),
    filter_cols=frozenset({"waste_type", "project_no", "storage_location", "dispose_method", "disposer"}),
    range_cols=frozenset({"dispose_date", "create_time"}),
    export_cols=(
        {"key": "wasteNo", "label": "废弃物单号", "width": 18},
        {"key": "wasteType", "label": "废弃物类别", "width": 14},
        {"key": "source", "label": "产生来源", "width": 20},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "qty", "label": "数量", "width": 10},
        {"key": "unit", "label": "单位", "width": 10},
        {"key": "storageLocation", "label": "暂存位置", "width": 18},
        {"key": "disposeMethod", "label": "处置方式", "width": 14},
        {"key": "disposeDate", "label": "处置日期", "width": 14},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="废弃物记录",
)

_ENERGY_LEDGER = Ledger(
    model=EnergyRecord,
    flow=ENERGY_RECORD_FLOW,
    path="/energy-records",
    perm_prefix="ehs:energy",
    module="ehs",
    audit_prefix="ehs_energy_record",
    not_found=R.EHS_NOT_FOUND,
    invalid_state=R.EHS_INVALID_STATE,
    out=svc.energy_record_out,
    fields=svc.ENERGY_RECORD_FIELDS,
    create=svc.create_energy_record,
    update=svc.update_energy_record,
    locked_states=("confirmed",),
    search_cols=("energy_no", "project_no", "equipment_no", "meter_no", "recorder"),
    filter_cols=frozenset({"energy_scope", "project_no", "equipment_no", "period", "recorder"}),
    range_cols=frozenset({"record_date", "create_time"}),
    export_cols=(
        {"key": "energyNo", "label": "能耗单号", "width": 18},
        {"key": "energyScope", "label": "能耗口径", "width": 12},
        {"key": "projectNo", "label": "项目编号", "width": 16},
        {"key": "equipmentNo", "label": "设备编号", "width": 16},
        {"key": "period", "label": "归期", "width": 12},
        {"key": "recordDate", "label": "记录日期", "width": 14},
        {"key": "amount", "label": "用量", "width": 12},
        {"key": "unit", "label": "单位", "width": 10},
        {"key": "meterNo", "label": "表计编号", "width": 16},
        {"key": "statusText", "label": "状态", "width": 12},
    ),
    export_name="能耗记录",
)

# 声明顺序：提交端点在九件套之前（静态路径优先于 `/{rid}`）
register_routes(router, _DESTROY_LEDGER)
register_routes(router, _ENV_LEDGER)
register_routes(router, _OVEN_LEDGER)
register_routes(router, _CHEMICAL_LEDGER)
register_routes(router, _WASTE_LEDGER)
register_routes(router, _ENERGY_LEDGER)
