"""数模资产与 CAM 域（模型中心 0.36.0）。

数模资产与版本链（`das_asset_file`）、CAM 刀路与 NC 校验（`das_cam_toolpath`）、
扫描回灌与偏差比对（`das_scan_check`）。

**不建 DB 外键**：跨域引用（项目 / 刀具 / 工装）由 `modelcenter/refs.py` 在写入时校验。
"""
