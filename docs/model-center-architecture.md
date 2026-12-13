# 模型中心（塑车云脑功能规格）在 bizSys 内原生重建

> 目标：在 bizSys 里按 bizSys 的架构规范**原生重新开发**「汽车模型加工中心运营系统」的全部功能。
> **不整合、不移植**：塑车云脑只作**功能规格**，其代码 / SQLite 库（`data/ops.db`）/ 原生 JS 前端
> 一律不搬，**不做数据导入**。

## 0. 红线（贯穿所有批次，违反即回滚）

1. `塑车云脑/` 目录（含真实客户名与合同金额的 `data/ops.db`、`logs/`、`storage/`、`deps/wheels-*`、`_verify/`）
   **永不入库** —— 已进 `.gitignore`，CI 检查 `git ls-files 塑车云脑` 非空即失败。
2. **不做数据导入**：真实项目与客户在 bizSys 手工重建（走 `POST /project/projects` + `POST /crm/customers`）。
   理由有二：真实客户名 / 合同金额不入库；塑车云脑的**中文枚举值**（含 `完成` / `待接收` 这类
   字典里根本没有的漂移词）必须人工映射成英文码。
3. 塑车云脑的 9 个测试账号（`admin`/`pm01`/`clay01`/`cnc01`/`qc01`/`wh01`/`eq01`/`front01`/`cust01`）
   **不得种子化**：种子只建 `mc_*` **角色、不建用户**；测试人员一律 `mockNNN` / `模拟员工NN`。
4. **所有新枚举一律英文码 + 中文标签**（`sys_dict_item` / `modelcenter/status_canon.py`），
   禁止把中文当枚举值落库 —— 这条机械性地挡住状态词漂移。
5. 门户 token 与内部 token 的双向隔离不得削弱；门户**永不暴露**报价 / 工时 / 成本 / 费率 /
   内部评审 / 客户与供应商 / `mes_*` / `ehs_*`。

## 1. 交付节奏（6 批，每批可独立上线、收尾 commit + push）

| 批次 | 版本 | 迁移 | 内容 |
| --- | --- | --- | --- |
| S1 基础层 | `0.34.0` | `nu2b3c4d5e6_mc_master_data` | 统一状态机框架 + 4 张新表 + 15 处扩列 + 种子 + 3 个菜单（**已落地**） |
| S2 项目核心 | `0.35.0` | `nv2b3c4d5e6_mc_project_core` | 评审 / 进度日志 / 成本归集 / 结项 + 甘特排期 + 审批绑定（**本批**） |
| S3 数模 + MES | `0.36.0` | `nw2b3c4d5e6_mc_digitalasset_mes` | 数模资产与版本链、CAM 刀路、扫描比对；油泥 / 工单 / 变更 / 增材 / 涂装 / 齐套 / 外协 |
| S4 质量 + 资产运维 | `0.37.0` | `nx2b3c4d5e6_mc_quality_asset` | 检验 / 受控文件 / NCR / CAPA / 内审 / KPI；保养 / 校准 / 工装 / 许可 / 平台 / 转台 |
| S5 EHS + 交付 + 集成 + 门户 | `0.38.0` | `ny2b3c4d5e6_mc_ehs_delivery_portal` | 环境 / 烘箱 / 危化品 / 废弃物 / 能耗 / 销毁；发运；集成桩；门户项目视图 |
| S6 平台能力 | `0.39.0` | `nz2b3c4d5e6_mc_scan_log` | 调度扫描 + BI / 看板 + 数据质量 + 订阅补齐 |

## 2. S1（0.34.0）已落地

### 2.1 统一状态机框架 `app/common/transitions.py`

声明式状态机，跨域基建（不含业务知识）：

- `Edge(src, dst, action, label, label_key, perm, need, need_labels, guard, guard_code)` —— 一条边。
- `Flow(code, model, label, field, states, edges, doc_no_field)` —— 一类单据。
- API：`register_flows` / `registered_flows` / `flow_of` / `edges_from` / `transitions_out` /
  `apply_transition` / `flow_states` / `iter_edges` / `edge_label`。

**铁律**：

1. **本模块不 commit、不写审计** —— 事务边界与 `audit.record` 归 router。
2. `apply_transition` 顺序固定：**校验边 → 权限 → `need` 必填 → guard → 写 status/version →
   `db.flush()` → `publish(DocumentStatusChanged)`**。顺序不能调：guard 要读到已落库的状态、
   联动订阅方要读到已 flush 的行。
3. **状态值一律英文码**，中文只做标签（`modelcenter/status_canon.py` + `tests/test_status_canon.py`）。
4. 边上的 `need` 既做校验、也**写回对象同名列**（对象没有该列就只校验不落库）；
   `values` 是自由字典（不走 `CamelModel` 别名），**列名与 camelCase 别名双收**
   （`reject_reason` / `rejectReason`），归一只在 `apply_transition` 这一处做。

两个统一端点（各域照抄）：`GET …/{id}/transitions`（前端 `TransitionBar.vue` 据此渲染按钮、
按 `allowed` 置灰、缺字段时内联弹补齐表单）与 `POST …/{id}/transition`（请求体 `TransitionIn(action, values)`）。
**入口权限宽、边权限严**：入口用 `require_any_perm(*该 Flow 全部边权限 + "<域>:<资源>:transition")`，
具体那条边的权限仍由 `apply_transition` 单独校验。

错误码 `67001`–`67007`：`MC_TRANSITION_NOT_ALLOWED`（当前状态没有这条边）·
`MC_TRANSITION_NEED_FIELDS`（必填缺失）· `MC_TRANSITION_GUARD_BLOCKED`（守卫未通过）·
`MC_FLOW_NOT_REGISTERED` · `MC_TRANSITION_ACTION_UNKNOWN` · `MC_STATUS_LABEL_MISSING` ·
`MC_TRANSITION_ENGINE_BOUND`（该流转由审批引擎驱动，不接受人工流转）。

### 2.2 落库（迁移 `nu2b3c4d5e6_mc_master_data`，`down_revision = nt2b3c4d5e6`）

**4 张新表**（项目域内）：

| 表 | 说明 |
| --- | --- |
| `prj_quote` | 项目报价（**独立于**销售域 `sales_quotation`）：挂项目 + 版本号（**不取单号**）、工时/费率/费用、合计、状态、编制人/审批人/驳回意见 |
| `prj_rate_card` | 工时费率卡（类别 `person`/`equipment` + 名称 → 小时费率） |
| `prj_process_template` | 工艺模板（编码 / 名称 / 适用项目类型 / 固定工期） |
| `prj_process_template_item` | 模板工序行（序号 / 编码 / 名称 / 工期 / 权重 / 前置 / 关键路径 / 门禁 / 阶段 / 自动单据 / 工种清单） |

**15 处既有表扩列（65 列）** —— 补字段而不是新建第二份真相：

`ast_bom`(+2) `ast_bom_line`(+6) `ast_equipment`(+1) `ast_item`(+2) `ast_prototype_loan`(+4)
`ast_purchase_order`(+4) `ast_tool`(+10) `crm_customer`(+5) `hr_timesheet`(+4) `prd_plan`(+4)
`prj_project`(+4) `prj_project_task`(+7) `pur_request`(+4) `vis_access_log`(+3) `vis_zone`(+4)。

**`hr_timesheet` 唯一键换列**：`uq_hr_timesheet_user_date_task`（用户+日期+任务）→
`uq_hr_timesheet_user_date_task_kind`（加 `kind`）—— 同一天同一任务可以既报人工工时又报机时工时。

迁移口径：

- **手写而非 autogenerate**：`alembic check` 在 0.34.0 之前就已是红的（存量库与模型之间有
  NOT NULL / 列注释 / 外键 `ondelete` 的历史漂移），autogenerate 会把不属于本次的 diff 一起吐出来。
  本迁移**只关闭本批次自己的 diff**，存量漂移保持原样、不顺手改。
- **NOT NULL 扩列一律带 `server_default`**（存量行有值、raw SQL 插入不报 1364）；
  **MySQL 的 TEXT 列不能带 DEFAULT** → JSON 文本列一律 `nullable=True`，由应用层兜底。
- **跨域引用不建 DB 外键**（`ast_bom.project_id` / `prd_plan.project_id` / `pur_request.supplier_id` /
  `hr_timesheet.project_id` …）：外键会把回收站彻底删除与「一键清空」的删除顺序绑死，存在性由写入时校验。

### 2.3 种子

- **23 个 `mc_*` 字典**（保密等级 / 项目类型 / 合作状态 / 供应商准入 / 阶段 / 费率类别 / 成本类型 /
  BOM 类型 / 来源类型 / 检验状态 / 刀具类型 / 检验类型 / 处置 / 区域等级 / 准入方式 / 设备交存 …）。
- **22 条编号规则**（`AF` `SM` `CB` `WO` `QC` `IQC` `ECR` `AM` `CJ` `KT` `OS` `SUP` `MT` `TT` `NCR` `CAPA` `IA` `FY` `DS` `OV` `WR` `ER`）。
- **8 个 `mc_*` 角色**（`mc_director` `mc_pm` `mc_clay` `mc_cnc` `mc_qc` `mc_warehouse` `mc_equipment` `mc_reception`）—— **只建角色、不建用户**。
- **3 个工艺模板 / 32 条工序行**（`clay_full` / `showcar_mod` / `prototype_part`，`app/seeds/process_templates.py`，幂等）。
- **3 个菜单**：`ProjectQuotes` / `RateCards` / `ProcessTemplates`，与「项目」**平级**挂在业务中心下
  （`Projects` 是 leaf 菜单，`SideNavItem` 只渲染 `dir` 节点的子项）。

### 2.4 端点

`app/modules/project/quote_router.py`（与 `project/router.py` **同前缀分文件**）：

- 报价：`GET /project/quotes` · `GET /project/quotes/counts` · `GET /project/quotes/{qid}` ·
  `POST /project/quotes` · `PUT /project/quotes/{qid}` · `DELETE /project/quotes/{qid}` ·
  `POST /project/quotes/export` · `GET /project/quotes/{qid}/transitions` · `POST /project/quotes/{qid}/transition`
- 费率卡：`GET /project/rate-cards`（目录 ∪ 已配置）· `PUT /project/rate-cards`（批量 upsert）
- 工艺模板：`GET /project/templates` · `GET /project/templates/{code}`

`app/modules/modelcenter/router.py`：`GET /modelcenter/ping`（仅登录，平台自检；
BI / 数据质量 / 调度扫描端点在 S6 补齐）。

**报价口径**：合计由服务端统一算（人工工时 × 人时费率 + CNC 工时 × 机时费率 + 各项费用），
前端只做预览；单据标识 =「项目 + 版本号」，版本号唯一性由 service 校验（`99107`）；
**编制人不得自批**（SoD，`99105`）。

### 2.5 前端

- 页面：`modules/project/pages/{QuoteList,QuoteDetail,RateCardList,TemplateList}.vue`
- 组件：`modules/project/components/{QuoteForm,TemplatePreview,ProjectSelect}.vue`
- 共享件：`components/flow/{TransitionBar,NeedFields}.vue`（任何走统一状态机的单据都能用）
- 深链：`/project/quotes/:id`（`router/index.ts::extraRoutes`）

## 3. S2（0.35.0）已落地

### 3.1 落库（迁移 `nv2b3c4d5e6_mc_project_core`，`down_revision = nu2b3c4d5e6`，当前 head）

| 表 | 说明 |
| --- | --- |
| `prj_review` | 评审轮次：`(project_id, round_no, deleted)` 唯一；`open → closed` |
| `prj_review_item` | 评审意见：`open / closed`，**关闭必须填 `close_evidence`**（评审闭环的判定依据） |
| `prj_task_progress_log` | WBS 进度日志（`progress_before` → `progress_after`，只追加式使用） |
| `prj_cost_ledger` | 成本归集台账：`source_type` 决定能不能人工改删 |
| `prj_closure` | 结项单：`(project_id, deleted)` 唯一 = 一个项目同时只有一张生效单 |

5 张表全部登记进 `maintenance/service.py::_PURGE_TABLES`（**子表在前**）与
`recycle.py::DELETED_AS_ID_TABLES`；不建跨域 DB 外键。

### 3.2 状态机与审批绑定

- 报价的 `submit` / `approve` / `reject` 与结项的**全部三条边**都改成 `Edge.engine_bound=True`：
  人工 `POST …/transition` 报 `67007`、`GET …/transitions` 不输出它们。**评审的 `close` 边是普通边**
  （`project:review:close` + 守卫「无未关闭意见」）—— 评审不是审批单据。
- `approval/registry.py::BINDINGS` 19 → **21**：新增 `project_quote`（`project_quote_approve`）与
  `mc_project_closure`（`mc_closure_approve`），均 `pass_through=False`；两个流程定义随种子落库
  （各 2 级顺序审批），否则功能开箱即不可用。
- **报价 SoD「编制人不得自批」在 `on_quote_approved` 钩子里判**（`99105`）：
  `registry.apply_result` **裸调用钩子** → 违规即整笔审批回滚（fail-closed）。
  判定发生在审批时，不是提交时。

### 3.3 三个「可注册」的设计（别写死成 if）

- **结项门禁** `project/gates.py`：`register_gate(code, fn)`，本批内置 `wbs_done`
  （**无 WBS 行 = 未通过**）与 `review_closed`；**未注册的门禁不出现在出参里**
  （没有数据 ≠ 已通过）—— S5 落地 `prj_shipment` 后注册 `shipment_signed` 即可，结项端点与前端零改动。
- **自动单据** `project/autodocs.py`：构造器由**单据所属域**登记，未登记的类型返回 `pending` 而非 500；
  **幂等靠构造器 `exists`**；显式 `docTypes` **覆盖**每行自己的 `auto_docs`。
- **排期** `project/gantt.py`：固定工期优先 → 柔性按权重分摊 → **最多压缩 3 轮** →
  前推 `ES = max(前置 EF) + 1` → 跨度短于窗口时拉伸一次；**已有 WBS 且未传 `replace` 拒绝（`99121`）**。

### 3.4 成本口径

- 只有 `source_type='manual'` 的行可人工改删（否则 `99117`）；出参 `editable` 直接告诉前端给不给按钮。
- `baseline` = `source_type='quote'`（报价基线），`actual` = 其余来源；汇总 `{byType, bySource, baseline, actual, total}`。
- 成本表**没有 `status` 列**（前端不下发 `status`）；成本**永不与 `fin_settlement` 合并**。

### 3.5 端点

`project/{review,wbs,cost,closure}_router.py`（与 `project/router.py` **同前缀分文件**，均在 `main.py`
以 `prefix="/api/v1"` 挂载）。完整清单与出参形状见
[`docs/api-contract.md`](api-contract.md) 的「0.35.0 模型中心项目核心（S2）」章节。

### 3.6 前端

- 页面：`modules/project/pages/{ReviewList,ReviewDetail,CostLedgerList,ClosureList,ClosureDetail}.vue`
- 组件：`modules/project/components/ReviewItemTable.vue`
- 深链：`/project/reviews/:id` · `/project/closures/:id`（`router/index.ts::extraRoutes`）
- `ProjectList` 详情抽屉补「套用工艺模板 / 生成自动单据」与 WBS 行「录进度 / 进度轨迹」+ `wbsCode` 列
- 走审批的单据（结项）页脚是「保存草稿 + 提交审批」两个按钮；评审 / 成本不是审批单据，只有「保存」

### 3.7 测试

`tests/test_project_core.py` · `tests/test_gantt_schedule.py` · `tests/test_autodocs_idempotent.py` ·
`tests/test_quote_sod.py` · `tests/test_closure_flow.py`。

## 4. 后续批次要点（防止走回头路）

- **不做元数据驱动台账引擎**（塑车云脑那 46 张 `e_*` 动态表）：迁移链与
  `scripts/check_migration_drift.py` 看不见动态表、`tests/conftest.py` 的 `create_all` 建不出运行时表、
  34 个状态机 / 15+ 处联动 / 守卫必须写显式代码、权限码与菜单无法被 CI 校验。
- 新表登记三件套：`maintenance/service.py::_PURGE_TABLES`（**子表在前**）·
  `recycle.py::DELETED_AS_ID_TABLES` / `PURGE_PROTECTED_TABLES` · `alembic/env.py` +
  `scripts/check_migration_drift.py::MODEL_MODULES`（两处同改）。
- 扩列必须登记 `tests/conftest.py::_ensure_columns` / `_ensure_indexes`（测试库 `create_all`
  不给既有表加列；**删列**要补 `_drop_columns`）。
- 通知只走 `app/common/notify.py::notify()`；收件人解析走 `modelcenter/recipients.py`
  （**按权限点反查**，不是「取角色下第一个活跃用户」）。
- 报价 / 成本 / 费率 / 内部评审永不进门户。

## 5. 已知存量债（本批次不修）

- `alembic check` 在 0.34.0 之前即为红（存量库与模型的 NOT NULL / 列注释 / 外键 `ondelete` 漂移）；
  本批次**零新增**漂移，静态漂移检查 `scripts/check_migration_drift.py` 全绿。
- `tests/test_maintenance.py` 的两个备份用例在 Windows 上因 `BACKUP_ROOT_DIR=/tmp`（conftest）
  与 pytest `tmp_path`（`%TEMP%`）不同根而失败 —— 环境问题，与本批次无关。
- `tests/test_sales_quotation.py::test_quotation_default_valid_until_from_template` 在**跨零点**跑会失败：
  期望值用模块级 `TODAY`（导入时取当天），服务端按请求时刻取当天 → 两者差一天。
  本批次收尾时正好跨零点命中，单独重跑 20 passed。属既有测试写法问题，本批次未改。
