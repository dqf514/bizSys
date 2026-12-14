"""资产运维域的状态机（模型中心 0.37.0）。

6 条状态机：保养工单 / 计量校准 / 工装夹具 / 软件许可 / 铸铁平台 / 转台作业。

口径：

- **校准与软件许可的 `status` 是台账生命周期**（`active` 在用 / `void` 作废），
  **不是有效期** —— 有效期一律读时算（出参 `statusHint`），库里不落。
- **保养工单的 `delayed` 是落库状态**：逾期未完成时由每日扫描置位，手工也可走 `delay` 边
  （必须填 `delay_reason`）。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.asset.guards import fixture_life_ok, maint_dates_ordered, turntable_plate_enabled

MAINT_ORDER_FLOW = Flow(
    code="ast_maint_order",
    model="MaintOrder",
    label="保养工单",
    doc_no_field="order_no",
    states=("pending", "in_progress", "done", "delayed"),
    edges=(
        Edge(
            src="pending",
            dst="in_progress",
            action="start",
            label="开始保养",
            label_key="asset.maintOrder.action.start",
            perm="asset:maintOrder:start",
        ),
        Edge(
            src="in_progress",
            dst="done",
            action="complete",
            label="完成",
            label_key="asset.maintOrder.action.complete",
            perm="asset:maintOrder:complete",
            need=("end_date",),
            need_labels={"end_date": "完成日期"},
            guard=maint_dates_ordered,
            guard_code=R.ASSET_MAINT_GUARD_BLOCKED,
        ),
        Edge(
            src="pending",
            dst="delayed",
            action="delay",
            label="标记延迟",
            label_key="asset.maintOrder.action.delay",
            perm="asset:maintOrder:delay",
            need=("delay_reason",),
            need_labels={"delay_reason": "延迟原因"},
        ),
        Edge(
            src="in_progress",
            dst="delayed",
            action="delay",
            label="标记延迟",
            label_key="asset.maintOrder.action.delay",
            perm="asset:maintOrder:delay",
            need=("delay_reason",),
            need_labels={"delay_reason": "延迟原因"},
        ),
        Edge(
            src="delayed",
            dst="in_progress",
            action="resume",
            label="恢复执行",
            label_key="asset.maintOrder.action.resume",
            perm="asset:maintOrder:delay",
        ),
    ),
)

CALIBRATION_FLOW = Flow(
    code="ast_calibration",
    model="Calibration",
    label="计量校准",
    doc_no_field="calib_no",
    states=("active", "void"),
    edges=(
        Edge(
            src="active",
            dst="void",
            action="void",
            label="作废",
            label_key="asset.calibration.action.void",
            perm="asset:calibration:void",
        ),
        Edge(
            src="void",
            dst="active",
            action="restore",
            label="恢复",
            label_key="asset.calibration.action.restore",
            perm="asset:calibration:void",
        ),
    ),
)

FIXTURE_FLOW = Flow(
    code="ast_fixture",
    model="Fixture",
    label="工装夹具",
    doc_no_field="fixture_no",
    states=("in_use", "maintenance", "scrapped"),
    edges=(
        Edge(
            src="in_use",
            dst="maintenance",
            action="maintain",
            label="送修 / 送检",
            label_key="asset.fixture.action.maintain",
            perm="asset:fixture:maintain",
        ),
        Edge(
            src="maintenance",
            dst="in_use",
            action="verify",
            label="验证合格投用",
            label_key="asset.fixture.action.verify",
            perm="asset:fixture:verify",
            guard=fixture_life_ok,
            guard_code=R.ASSET_MAINT_GUARD_BLOCKED,
        ),
        Edge(
            src="in_use",
            dst="scrapped",
            action="scrap",
            label="报废",
            label_key="asset.fixture.action.scrap",
            perm="asset:fixture:scrap",
        ),
        Edge(
            src="maintenance",
            dst="scrapped",
            action="scrap",
            label="报废",
            label_key="asset.fixture.action.scrap",
            perm="asset:fixture:scrap",
        ),
    ),
)

SOFTWARE_LICENSE_FLOW = Flow(
    code="ast_software_license",
    model="SoftwareLicense",
    label="软件许可",
    doc_no_field="license_no",
    states=("active", "void"),
    edges=(
        Edge(
            src="active",
            dst="void",
            action="void",
            label="作废",
            label_key="asset.softwareLicense.action.void",
            perm="asset:softwareLicense:void",
        ),
        Edge(
            src="void",
            dst="active",
            action="restore",
            label="恢复",
            label_key="asset.softwareLicense.action.restore",
            perm="asset:softwareLicense:void",
        ),
    ),
)

PLATE_LOG_FLOW = Flow(
    code="ast_plate_log",
    model="PlateLog",
    label="铸铁平台",
    doc_no_field="plate_no",
    states=("in_use", "verified", "disabled"),
    edges=(
        Edge(
            src="in_use",
            dst="verified",
            action="verify",
            label="检定合格",
            label_key="asset.plateLog.action.verify",
            perm="asset:plateLog:verify",
        ),
        Edge(
            src="in_use",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="asset.plateLog.action.disable",
            perm="asset:plateLog:disable",
        ),
        Edge(
            src="verified",
            dst="disabled",
            action="disable",
            label="停用",
            label_key="asset.plateLog.action.disable",
            perm="asset:plateLog:disable",
        ),
        Edge(
            src="disabled",
            dst="in_use",
            action="enable",
            label="恢复投用",
            label_key="asset.plateLog.action.enable",
            perm="asset:plateLog:disable",
        ),
    ),
)

TURNTABLE_JOB_FLOW = Flow(
    code="ast_turntable_job",
    model="TurntableJob",
    label="转台作业",
    doc_no_field="job_no",
    states=("pending", "in_progress", "done"),
    edges=(
        Edge(
            src="pending",
            dst="in_progress",
            action="start",
            label="开始作业",
            label_key="asset.turntableJob.action.start",
            perm="asset:turntableJob:start",
            guard=turntable_plate_enabled,
            guard_code=R.ASSET_MAINT_GUARD_BLOCKED,
        ),
        Edge(
            src="in_progress",
            dst="done",
            action="complete",
            label="完成",
            label_key="asset.turntableJob.action.complete",
            perm="asset:turntableJob:complete",
        ),
    ),
)


def register_asset_maint_flows() -> None:
    """注册资产运维 + 计量状态机（幂等）。由 `modelcenter/wiring.py::install()` 显式调用。"""
    register_flows(
        MAINT_ORDER_FLOW,
        CALIBRATION_FLOW,
        FIXTURE_FLOW,
        SOFTWARE_LICENSE_FLOW,
        PLATE_LOG_FLOW,
        TURNTABLE_JOB_FLOW,
    )
    # B1a 计量与校准：器具 / 计划 / 机构（证书库无状态机）
    from app.modules.asset.compliance_flows import register_compliance_flows
    from app.modules.asset.metrology_flows import register_metrology_flows

    register_metrology_flows()
    register_compliance_flows()
