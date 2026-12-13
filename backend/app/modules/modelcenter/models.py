"""模型中心平台层的表模型。

0.34.0（本批次）**刻意不建表**：调度扫描日志 ``mc_scan_log``（只追加，继承
``AppendOnlyModel``）随平台能力一起在 0.39.0 落表，对应迁移 ``nz2b3c4d5e6_mc_scan_log``。

本模块先建出来是为了让「模型模块清单」在迁移链与漂移检查里**从第一天就占位**
（``alembic/env.py`` 与 ``scripts/check_migration_drift.py::MODEL_MODULES`` 两处已登记），
避免到 0.39.0 才想起补登记而漏掉漂移门禁。

单据模型不在这里 —— 它们属于各自业务域（project / digitalasset / mes / quality / ehs /
asset / integration），本域只做跨域基建。
"""

# 0.39.0 起在此声明 mc_scan_log（AppendOnlyModel）。
