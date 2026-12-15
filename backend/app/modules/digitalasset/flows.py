"""数模资产与 CAM 域的状态机（模型中心 0.36.0）。

三条状态机：

- `das_asset_file`（数模资产）：`draft → confirmed → frozen`，草稿 / 已确认可作废；
  **确认入链要求已上传文件**（`need=("file_path",)`）。
- `das_cam_toolpath`（刀路）：`draft → verified → released`，校验通过由守卫把住
  （行程 / 碰撞 / 过切三项必须都是 `pass` —— 规格的按钮文案承诺了这件事但没实现，本仓实现）。
- `das_scan_check`（扫描比对）：`pending → comparing → done`，完成时必须给判定结果。

状态码一律英文、中文只在 `modelcenter/status_canon.py` 登记标签。
"""

from __future__ import annotations

from app.common.transitions import Edge, Flow, register_flows
from app.core import response as R
from app.modules.digitalasset.guards import asset_file_exists, toolpath_checks_passed

ASSET_FILE_FLOW = Flow(
    code="das_asset_file",
    model="AssetFile",
    label="数模资产",
    doc_no_field="asset_id",
    states=("draft", "confirmed", "frozen", "void"),
    edges=(
        Edge(
            src="draft",
            dst="confirmed",
            action="confirm",
            label="确认入链（需已上传文件）",
            label_key="digitalasset.assetFile.action.confirm",
            perm="digitalasset:assetFile:confirm",
            need=("file_path",),
            need_labels={"file_path": "数模文件"},
            # 文案承诺「需已上传文件」—— 真正校验文件存在（P1-11）
            guard=asset_file_exists,
            guard_code=R.DIGITAL_ASSET_FILE_INVALID,
        ),
        Edge(
            src="confirmed",
            dst="frozen",
            action="freeze",
            label="冻结",
            label_key="digitalasset.assetFile.action.freeze",
            perm="digitalasset:assetFile:freeze",
        ),
        Edge(
            src="frozen",
            dst="confirmed",
            action="unfreeze",
            label="解冻",
            label_key="digitalasset.assetFile.action.unfreeze",
            perm="digitalasset:assetFile:freeze",
        ),
        Edge(
            src="draft",
            dst="void",
            action="void",
            label="作废",
            label_key="digitalasset.assetFile.action.void",
            perm="digitalasset:assetFile:void",
        ),
        Edge(
            src="confirmed",
            dst="void",
            action="void",
            label="作废",
            label_key="digitalasset.assetFile.action.void",
            perm="digitalasset:assetFile:void",
        ),
    ),
)

TOOLPATH_FLOW = Flow(
    code="das_cam_toolpath",
    model="CamToolpath",
    label="CAM 刀路",
    doc_no_field="toolpath_no",
    states=("draft", "verified", "released", "void"),
    edges=(
        Edge(
            src="draft",
            dst="verified",
            action="verify",
            label="校验通过（行程/碰撞/过切均为通过）",
            label_key="digitalasset.toolpath.action.verify",
            perm="digitalasset:toolpath:verify",
            guard=toolpath_checks_passed,
            guard_code=R.DIGITAL_ASSET_INVALID_STATE,
        ),
        Edge(
            src="verified",
            dst="released",
            action="release",
            label="下发机台",
            label_key="digitalasset.toolpath.action.release",
            perm="digitalasset:toolpath:release",
        ),
        Edge(
            src="draft",
            dst="void",
            action="void",
            label="作废",
            label_key="digitalasset.toolpath.action.void",
            perm="digitalasset:toolpath:void",
        ),
        Edge(
            src="verified",
            dst="void",
            action="void",
            label="作废",
            label_key="digitalasset.toolpath.action.void",
            perm="digitalasset:toolpath:void",
        ),
    ),
)

SCAN_FLOW = Flow(
    code="das_scan_check",
    model="ScanCheck",
    label="扫描比对",
    doc_no_field="scan_no",
    states=("pending", "comparing", "done"),
    edges=(
        Edge(
            src="pending",
            dst="comparing",
            action="start",
            label="开始比对",
            label_key="digitalasset.scan.action.start",
            perm="digitalasset:scan:start",
        ),
        Edge(
            src="comparing",
            dst="done",
            action="complete",
            label="比对完成",
            label_key="digitalasset.scan.action.complete",
            perm="digitalasset:scan:complete",
            need=("result",),
            need_labels={"result": "比对结论"},
        ),
    ),
)


def register_digitalasset_flows() -> None:
    """注册本域状态机（幂等）。由 `modelcenter/wiring.py::install()` 显式调用。"""
    register_flows(ASSET_FILE_FLOW, TOOLPATH_FLOW, SCAN_FLOW)
