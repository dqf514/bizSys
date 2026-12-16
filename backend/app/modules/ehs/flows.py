"""EHS 域的状态机（模型中心 0.38.0）。

6 条状态机：环境监测 / 烘箱 / 危化品 / 废弃物 / 能耗 / 销毁单。

口径：

- **销毁单接审批引擎**：提交 / 批准 / 驳回三条边 `engine_bound=True`，人工流转端点一律 67007；
  「退回修改」与「执行销毁」是人工边，其中**执行销毁带「必须有见证人」守卫**。
- **危化品的状态只有 `normal` / `disabled`**：低库存是读时算出来的 `statusHint`，
  不进状态机（否则改了库存还要记得改状态，两份真相必漂移）。
- **环境 / 烘箱 / 能耗三条是「确认」二元机**：`pending ⇄ confirmed`，
  记录类台账不做多级流转 —— 现场补录后由 EHS 岗确认即可。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.ehs.guards import witness_required

ENV_RECORD_FLOW = Flow(
    code="ehs_env_record",
    model="EnvRecord",
    label="环境监测记录",
    doc_no_field="point_code",
    states=("pending", "confirmed"),
    edges=(
        Edge(
            src="pending",
            dst="confirmed",
            action="confirm",
            label="确认记录",
            label_key="ehs.env.action.confirm",
            perm="ehs:env:confirm",
            # 确认后即证据（FB202612160008）：必须先给监测结论，空结论不得锁定
            need=("result",),
            need_labels={"result": "监测结果"},
        ),
        Edge(
            src="confirmed",
            dst="pending",
            action="reopen",
            label="退回补录",
            label_key="ehs.env.action.reopen",
            perm="ehs:env:confirm",
        ),
    ),
)

OVEN_RECORD_FLOW = Flow(
    code="ehs_oven_record",
    model="OvenRecord",
    label="烘箱记录",
    doc_no_field="oven_record_no",
    states=("pending", "confirmed"),
    edges=(
        Edge(
            src="pending",
            dst="confirmed",
            action="confirm",
            label="确认记录",
            label_key="ehs.oven.action.confirm",
            perm="ehs:oven:confirm",
            # 必须先给烘烤结论（FB202612160008）：越界数值 + 空结论不得被「确认」成证据
            need=("result",),
            need_labels={"result": "烘烤结果"},
        ),
        Edge(
            src="confirmed",
            dst="pending",
            action="reopen",
            label="退回补录",
            label_key="ehs.oven.action.reopen",
            perm="ehs:oven:confirm",
        ),
    ),
)

CHEMICAL_FLOW = Flow(
    code="ehs_chemical",
    model="Chemical",
    label="危化品",
    doc_no_field="chemical_code",
    states=("normal", "disabled"),
    edges=(
        Edge(
            src="normal",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="ehs.chemical.action.disable",
            perm="ehs:chemical:disable",
        ),
        Edge(
            src="disabled",
            dst="normal",
            action="enable",
            label="恢复启用",
            label_key="ehs.chemical.action.enable",
            perm="ehs:chemical:disable",
        ),
    ),
)

WASTE_RECORD_FLOW = Flow(
    code="ehs_waste_record",
    model="WasteRecord",
    label="废弃物记录",
    doc_no_field="waste_no",
    states=("recorded", "stored", "disposed"),
    edges=(
        Edge(
            src="recorded",
            dst="stored",
            action="store",
            label="入暂存间",
            label_key="ehs.waste.action.store",
            perm="ehs:waste:store",
            need=("storage_location",),
            need_labels={"storage_location": "暂存位置"},
        ),
        Edge(
            src="stored",
            dst="disposed",
            action="dispose",
            label="处置",
            label_key="ehs.waste.action.dispose",
            perm="ehs:waste:dispose",
            need=("dispose_method", "dispose_date"),
            need_labels={"dispose_method": "处置方式", "dispose_date": "处置日期"},
        ),
    ),
)

ENERGY_RECORD_FLOW = Flow(
    code="ehs_energy_record",
    model="EnergyRecord",
    label="能耗记录",
    doc_no_field="energy_no",
    states=("pending", "confirmed"),
    edges=(
        Edge(
            src="pending",
            dst="confirmed",
            action="confirm",
            label="确认记录",
            label_key="ehs.energy.action.confirm",
            perm="ehs:energy:confirm",
        ),
        Edge(
            src="confirmed",
            dst="pending",
            action="reopen",
            label="退回补录",
            label_key="ehs.energy.action.reopen",
            perm="ehs:energy:confirm",
        ),
    ),
)

DESTROY_RECORD_FLOW = Flow(
    code="ehs_destroy_record",
    model="DestroyRecord",
    label="销毁单",
    doc_no_field="destroy_no",
    states=("draft", "approving", "approved", "rejected", "destroyed"),
    edges=(
        Edge(
            src="draft",
            dst="approving",
            action="submit",
            label="提交审批",
            label_key="ehs.destroy.action.submit",
            perm="ehs:destroy:submit",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="approved",
            action="approve",
            label="批准",
            label_key="ehs.destroy.action.approve",
            perm="ehs:destroy:approve",
            engine_bound=True,
        ),
        Edge(
            src="approving",
            dst="rejected",
            action="reject",
            label="驳回",
            label_key="ehs.destroy.action.reject",
            perm="ehs:destroy:reject",
            engine_bound=True,
        ),
        Edge(
            src="rejected",
            dst="draft",
            action="revise",
            label="退回修改",
            label_key="ehs.destroy.action.revise",
            perm="ehs:destroy:revise",
        ),
        Edge(
            src="approved",
            dst="destroyed",
            action="execute",
            label="执行销毁",
            label_key="ehs.destroy.action.execute",
            perm="ehs:destroy:execute",
            need=("executor", "destroy_date"),
            need_labels={"executor": "执行人", "destroy_date": "销毁日期"},
            guard=witness_required,
            guard_code=R.EHS_GUARD_BLOCKED,
        ),
    ),
)


def register_ehs_flows() -> None:
    """注册本域状态机（幂等）。由 `modelcenter/wiring.py::install()` 显式调用。"""
    register_flows(
        ENV_RECORD_FLOW,
        OVEN_RECORD_FLOW,
        CHEMICAL_FLOW,
        WASTE_RECORD_FLOW,
        ENERGY_RECORD_FLOW,
        DESTROY_RECORD_FLOW,
    )
