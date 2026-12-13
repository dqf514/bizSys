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
| S2 项目核心 | `0.35.0` | `nv2b3c4d5e6_mc_project_core` | 评审 / 进度日志 / 成本归集 / 结项 + 甘特排期 + 审批绑定（**已落地**） |
| S3 数模 + MES | `0.36.0` | `nw2b3c4d5e6_mc_digitalasset_mes` | 数模资产与版本链、CAM 刀路、扫描比对；油泥 / 工单 / 变更 / 增材 / 涂装 / 齐套 / 外协（**已落地**） |
| S4 质量 + 资产运维 | `0.37.0` | `nx2b3c4d5e6_mc_quality_asset` | 检验 / 受控文件 / NCR / CAPA / 内审 / KPI；保养 / 校准 / 工装 / 许可 / 平台 / 转台（**已落地**） |
| S5 EHS + 交付 + 集成 + 门户 | `0.38.0` | `ny2b3c4d5e6_mc_ehs_delivery_portal` | 环境 / 烘箱 / 危化品 / 废弃物 / 能耗 / 销毁；发运；集成桩；门户项目视图（**已落地**） |
| S6 平台能力 | `0.39.0` | `nz2b3c4d5e6_mc_scan_log` | 调度扫描 + BI / 看板 + 数据质量 + 订阅补齐（**已落地，六批收官**） |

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

### 3.1 落库（迁移 `nv2b3c4d5e6_mc_project_core`，`down_revision = nu2b3c4d5e6`；0.38.0 起 head 为 `ny2b3c4d5e6`）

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

## 4. S3（0.36.0）已落地

### 4.1 落库（迁移 `nw2b3c4d5e6_mc_digitalasset_mes`，`down_revision = nv2b3c4d5e6`；0.38.0 起 head 为 `ny2b3c4d5e6`）

**只建表、不扩列**：数模资产与 CAM 3 张（`das_asset_file` / `das_cam_toolpath` / `das_scan_check`）+
MES 执行 8 张（`mes_clay_batch` / `mes_clay_material` / `mes_work_order` / `mes_change_request` /
`mes_am_job` / `mes_coat_job` / `mes_kitting` / `mes_outsourcing`）。
**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` 写入时校验）；
TEXT 列不给 DEFAULT；唯一键一律含 `deleted`（11 张表全登记 `recycle.py::DELETED_AS_ID_TABLES` 与
`maintenance/service.py::_PURGE_TABLES`）。完整字段与端点见
[`docs/api-contract.md`](api-contract.md) 的「0.36.0 模型中心数模资产与 MES 执行（S3）」章节。

### 4.2 台账九件套：为什么收敛成一处、又不做「元数据引擎」

11 类单据的列表 / 计数 / 元数据 / 导出 / 新建 / 详情 / 编辑 / 删除 / 流转**完全同构**，
收敛到 `modelcenter/ledger.py::register_routes(router, lg)` 做**纯 HTTP 装配**；
业务规则（取号 / 默认值 / 唯一键 / 引用校验 / 删除保护）由各域 `service.py` 的**显式函数**提供，
状态机由各域 `flows.py` 的显式 `Flow` 提供，状态词表在 `status_canon.py`，联动在 `wiring.py`。

**这不是元数据驱动的台账引擎**：没有运行时建表、没有字段配置表，每类单据的状态机 / 守卫 / 联动 /
权限码都写在代码里，CI 都能校验 —— 与 §6「不做元数据驱动台账引擎」的裁定一致。
配套的四个小工具也只收敛**无业务含义**的部分：

- `modelcenter/fieldspec.py` —— 字段规格与写入校验（未知字段**直接拒**、必填缺失**一次性汇总**、
  `select` 选项白名单 + `blocked` 硬拒、`ref` / `soft_ref` 分级）。
- `modelcenter/numbers.py` —— 取号**逐号试探**（计数器落后于存量数据时最多跳 200 个已占用号）；
  不发号的物理标识（刀路号 / 材料牌号）不走这里。
- `modelcenter/refs.py` —— 硬引用（存在 + 不在阻断状态）/ 软引用（长度 ≤ 60、无首尾空格）；
  `probe=True` 的引用指向后续批次才落地的表，**表不存在时按纯文本放行**（不因别的批次没上线而 500）。
- `modelcenter/crud.py` —— 写回字段 + 乐观锁自增 + `flush()` + 唯一键判重 + 路径防穿越。

### 4.3 状态机、守卫与审批绑定

- 11 条状态机经 `modelcenter/wiring.py::install()` **显式幂等注册**（`approval/wiring.py::install()` 调用它）；
  漏注册不会「悄悄按旧逻辑放行」，而是那些单据的 `…/transition` 一律 `67004`。
- **4 个守卫**把规格里「文案承诺了但实现没做」的校验真正落地：
  刀路三项校验必须都是 `pass`（`68002`）· 机台计量超期禁开工（`69004`，`ast_calibration` 未落表时降级放行）·
  **首件未判定禁完工**（`69004`，超规格增强已拍板，**只看已落库的行**）· 喷涂放行单必须是 `pass`（`69004`）。
- `approval/registry.py::BINDINGS` 21 → **22**：新增 `mc_change_request`（`mc_change_request_approve`，
  `pass_through=False`，`submit_perm=mes:changeRequest:submit`）。**批准副作用挂 `on_approved` 钩子而不是
  `DocumentStatusChanged`** —— `apply_result` 发布事件用的 `biz_type` 是**绑定名** `mc_change_request`，
  与状态机 `flow.code = mes_change_request` 不是同一个键，订阅永远匹配不上。

### 4.4 联动（16 条）与通知收件人

- 16 条 `DocumentStatusChanged` 订阅，开关键 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`；
  **写库 = critical（失败回滚业务事务）、纯通知 = 非 critical**（`publish` 已对非 critical 做 SAVEPOINT 隔离）。
- 幂等口径：刀路下发 → 首件待判定（只动 `first_piece_result` 为空的工单）· 工单完工 / 外协验收 → 成本行
  **先查后插**（`prj_cost_ledger` 无唯一索引）· 齐套就绪 → 按 `status='effective'` 的 BOM 批量建工单
  （判重 `(project_no, part_no)`；引用不到 `ast_item` 的子件行**跳过并计入清单**，不把齐套卡死）。
- **外协回厂 → 来料检验草稿**用 `register_inspection_draft_builder` 延后装配（`qms_inspection` 由 S4 落表，
  S3 不手写 INSERT；未登记 → 降级为只发通知），与 `project/autodocs.py`「未登记构造器 → pending 而非 500」同口径。
- **收件人按岗位**（`mc_*` 角色，`recipients.py::notify_by_role`）：这里的「待办」问的是「谁在这个岗位上」，
  不是「谁有某个按钮的权限」；`notify_by_perm`（按权限点）留给「谁有该操作权限」的场景。
  种子只建角色、不建用户，管理员绑定人员前通知解析为空（刻意）。

### 4.5 数模文件不走统一附件

GB 级 + 要保留版本链与校验和 → 落 `uploads/digital_asset/`，**软删不删盘**，回收站彻底删除时由
`recycle.register_purge_hook("das_asset_file", …)` 清盘；`_PURGE_UPLOAD_DIRS` 已登记 `digital_asset`。
上传只允许**草稿**行（已确认 / 已冻结的版本不许换文件）、扩展名白名单 + 大小上限走 `settings`，
流式读、超限即中断并删半截文件，回填 `file_name` / `file_size_mb` / `checksum_sha256`。

### 4.6 前端

- 共享件 `components/ledger/`：`LedgerPage.vue`（由 `GET {path}/meta` 驱动字段与枚举，列表 + 状态页签 +
  检索 + 新建/编辑抽屉 + 详情 + `TransitionBar` + 导出）· `util.ts`（`toCamel` / `toSnake` / `statusTag`，**有单测**）·
  `options.ts`（`useLedgerOptions`）。
- 11 个列表页（`modules/digitalasset/pages/*` 3 个 + `modules/mes/pages/*` 8 个）+ `AssetFileUpload.vue`。
- i18n 新增 `digitalasset.json` / `mes.json`（**域名即根** → 运行时键 `mes.workOrder.action.start`，
  与后端 `Edge.label_key` 对齐），命名空间 27 → **29**。

### 4.7 测试

`tests/test_digitalasset.py` · `tests/test_mes.py` · `tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS`
断言 16 个开关键）· `tests/test_linkage_idempotent.py`（同一事件发两次不重复建单）·
`frontend/src/components/ledger/util.test.ts`。

## 5. S4（0.37.0）已落地

### 5.1 落库（迁移 `nx2b3c4d5e6_mc_quality_asset`，`down_revision = nw2b3c4d5e6`；0.38.0 起 head 为 `ny2b3c4d5e6`）

**只建表、不扩列**：质量体系 6 张（`qms_inspection` / `qms_controlled_doc` / `qms_nonconformity` /
`qms_capa` / `qms_internal_audit` / `qms_kpi`）+ 资产运维 6 张（`ast_maint_order` / `ast_calibration` /
`ast_fixture` / `ast_software_license` / `ast_plate_log` / `ast_turntable_job`）。
**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` 写入时校验）；
TEXT 列不给 DEFAULT；唯一键一律含 `deleted`（12 张全登记 `recycle.py::DELETED_AS_ID_TABLES`）。

**清空清单只进 11 张**：`qms_controlled_doc` 登记进 `maintenance/service.py::RETAINED_AUDIT_TABLES` 与
`recycle.py::PURGE_PROTECTED_TABLES`，**不**进 `_PURGE_TABLES` —— 体系文件登记册（现行版本是哪一版、
谁批准的、发放给谁）是客户审厂与内审要看的证据，「一键清空测试数据」等于把它抹掉。
它**不发号**（`doc_no` 手填），所以不登记进清空清单**不会**造成单号计数器归零撞唯一键 ——
这条与「漏登记 `_PURGE_TABLES` 会撞单号」的通用规则不冲突，是刻意的例外。
完整字段与端点见 [`docs/api-contract.md`](api-contract.md) 的「0.37.0 模型中心质量体系与资产运维（S4）」章节。

### 5.2 受控文件为什么必须走审批引擎（`BINDINGS` 22 → 23）

`mc_controlled_doc` / `mc_controlled_doc_approve` / **`pass_through=False`**：手册、程序、作业指导书是
体系运行的证据，批准日期与发放范围必须留审批轨迹，**不允许人工直通**（与 `hr_employment` /
`hr_authorization` / `project_quote` 同理）。`submit` / `approve` / `reject` 三条边 `engine_bound=True`
（人工 `POST …/transition` 一律 `67007`，`GET …/transitions` 不输出它们），前端渲染的是独立的「提交审批」按钮。
`on_approved` 钩子**只补空**的 `approve_date` —— 文控员在草稿里已经填了批准日期就不覆盖。
流程定义**随种子落库**（两级顺序审批），否则 `pass_through=False` 会让功能开箱即不可用。

### 5.3 读时状态：为什么不给校准 / 许可 / 工装加状态列

| 出参 | 阈值 | 说明 |
| --- | --- | --- |
| `ast_calibration.statusHint` | `DUE_SOON_DAYS = 30` | `valid` / `due_soon` / `overdue`，按 `valid_until` 现算 |
| `ast_software_license.statusHint` | 同上 | `active` / `renew_due` / `expired`，按 `expire_date` 现算 |
| `ast_fixture.lifeRate` / `lifeHint` | `LIFE_NEAR_RATIO = 0.9` | `used / life × 100`（可 >100）；`life_uses <= 0` → `null` |

落库状态列会与「有效期」漂移（改了 `valid_until` 忘了改状态），而且每日扫描才更新就等于当天不生效。
**库里没有 `status_hint` / `life_rate` / `life_hint` 列**，重复 GET 不写库（`tests/test_status_hint.py`）。
`ast_calibration.status` 只有 `active` / `void`（台账生命周期），**没有 `overdue`** ——
S3 的 `mes/guards.py::calibration_valid` 正是查 `status='overdue'` 才成了**永远匹配不到的死守卫**，
本批改为 `status='active' AND valid_until < 今天`（仍保留「表不存在 / 列漂移时降级放行」）。

### 5.4 守卫与引用分级

7 个守卫（`quality/guards.py` + `asset/guards.py`）：不合格处置必填 · CAPA 未验证通过不可结案（`91004`）·
保养开始日期不得晚于完成日期 · 工装超过额定使用次数不可验证投用（只能报废）·
转台作业所用平台不得处于停用状态 · 被转台作业引用的平台 / 被工单引用的工装不允许删除（`97013`）·
机台计量超期禁开工 / 复工 / 解冻（`69004`）。

`modelcenter/refs.py`：S3 阶段 `fixture` / `doc` 带 `probe=True`（表未落地 → 按纯文本放行），
本批表已落地 → **去掉 `probe` 变硬引用**（阻断态分别是 `scrapped` / `void`）；
新增 `work_order`（阻断 `frozen`）/ `plate`（阻断 `disabled`）/ `equipment`（阻断 `scrapped`）/ `ncr`。

### 5.5 联动（16 → 26）与 E09 的幂等

- **E09 检验判定且处置 ∈ {`return` 退货 / `concession` 让步接收 / `scrap` 报废} → 自动生成 NCR**：
  幂等靠「同来源单号已有 NCR 则跳过」（先查后插），同一判定事件重放不重复建单；
  处置字典本批补了 `return`（退货）。
- 外协回厂 → 来料检验草稿：S3 预留的 `register_inspection_draft_builder` 由质量域的
  `build_inspection_draft` 登记，延后装配在此收口（未登记时降级为只发通知）。
- 其余为质量与资产运维各单据的状态通知（按岗位 `notify_by_role`；种子只建角色、不建用户）。

### 5.6 前端与测试

- 12 个列表页走 `LedgerPage`；**`LedgerPage.vue` 新增的列 `slot` 透传只对显式声明 `slot` 的列生效**，
  S3 的 11 个页面渲染行为不变；`options.ts` 的 `label` / `fmt` 把表格里的枚举码渲染成译文。
- 4 个组件：`CalibDueBadge`（校准 / 许可的读时徽标）· `LifeBar`（工装寿命条）·
  `DispositionTag`（处置标签）· `Capa8dPanel`（D1–D8 只读面板）。
- i18n：新增命名空间 `quality.json`（29 → **30**）+ `asset.json` 追加 6 块 + `menu.json` 追加 14 键。
- 测试：`tests/test_quality.py` · `tests/test_asset_maint.py` · `tests/test_status_hint.py` ·
  `tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 26 个开关键）。

## 6. S5（0.38.0）已落地

### 6.1 落库（迁移 `ny2b3c4d5e6_mc_ehs_delivery_portal`，`down_revision = nx2b3c4d5e6`，**当前 head**）

**只建表、不扩列**：EHS 6 张（`ehs_env_record` / `ehs_oven_record` / `ehs_chemical` / `ehs_waste_record` /
`ehs_energy_record` / `ehs_destroy_record`）+ 交付 1 张（`prj_shipment`）+ 集成 2 张（`intg_link` / `intg_job`）。
除 `prj_shipment.project_id → prj_project.id` 外**不建外键**；TEXT 列不给 DEFAULT；唯一键一律含 `deleted`。

**`prj_shipment` 是全批唯一带真外键的表** → 「一键清空」清单里 `ProjectShipment` 必须排在 `Project` **之前**，
否则删除顺序直接报外键约束错误。

**`ehs_destroy_record` 刻意不清空**（进 `RETAINED_AUDIT_TABLES` + `PURGE_PROTECTED_TABLES`）：
销毁留痕是合规证据。它发 `DS` 单号，但取号走 `next_unique_no` 逐号试探，
保留行**不会**让下次取号撞唯一键 —— 与「漏登记 `_PURGE_TABLES` 会撞单号」的通用规则不冲突，是刻意的例外。
`intg_job` 同样进 `PURGE_PROTECTED_TABLES`（对外推送的留痕），但**没有业务唯一键**，
所以**不**登记 `DELETED_AS_ID_TABLES`（同一个业务单号失败后可重试多次）。
完整字段与端点见 [`docs/api-contract.md`](api-contract.md) 的「0.38.0 …（S5）」章节。

### 6.2 销毁单为什么必须走审批引擎（`BINDINGS` 23 → 24）

`mc_destroy_record` / `mc_destroy_approve` / **`pass_through=False`**：数据与样件销毁**不可逆**，
销毁对象、原因、方式、见证人必须留审批轨迹，不允许人工直通（与 `hr_employment` / `hr_authorization` /
`project_quote` / `mc_controlled_doc` 同理）。流程定义**随种子落库**，否则 `pass_through=False` 会让功能开箱即不可用。

**批准只是许可，不是执行**：`submit` / `approve` / `reject` 三条边 `engine_bound=True`（人工流转一律 `67007`），
真正执行是人工边 `execute`，带 `ehs/guards.py::witness_required` 守卫 ——
**守卫只读已落库的 `witness`**，请求里偷带 `witness` 不落库、不算数（`92004`）。
把见证人放进 `need` 会让它变成「点按钮时顺手填一个」，那就不是见证了。

### 6.3 危化品低库存为什么不给状态

`ehs_chemical.status` 只有 `normal` / `disabled`，低库存是读时算出来的 `statusHint='low'`
（现存数量 < 安全库存），**库里没有 `status_hint` 列** —— 与 S4 的校准 / 许可 / 工装同一口径：
落库状态列会与「数量」漂移（改了库存忘了改状态），每日扫描才更新等于当天不生效。

### 6.4 发运门禁为什么是 S5 才注册

S2 的结项门禁是**注册表**（`project/gates.py::register_gate`），当时内置只有 `wbs_done` / `review_closed` ——
`prj_shipment` 还没落地，写成「手工勾选已发运」那种假字段等于第二份真相。
S5 表落地后注册第三道 `shipment_signed`（项目下至少一张 `signed` 发运单；**没有发运单 = 未通过**），
`GET /project/closures/gates` 与结项提交的前置校验零改动 —— 这正是「可注册设计」的收益。

发运**不接审批引擎**：它是对客户的交付动作，签收由客户 / 现场回填，不是内部审批单据。

### 6.5 集成域本期只留桩

适配器全部未启用（出参 `adapterReady=false`），连接默认 `disabled`，登记任务恒 `queued`，
执行只发生在 `POST /integration/jobs/{jid}/retry`。**任务没有 DELETE** —— 任务是对外推送的留痕，
失败原因本身就是要保留的东西；`retry` **失败也留痕**（先 commit 再抛）。
`POST /integration/jobs/{jid}/stub` 是联调期的人工出口，结果里永远带 `{"stub": true}`（假成功可查）。
`integration/` **不加 `service.py`**，保持该域既有例外口径。

### 6.6 门户只给「进度」，不给「经营」

4 个端点全部按 `partner_user.customer_id` 过滤，`perm_scope` 不含 `project` 或跨客户一律 `96009`。
出参是**白名单**：项目（进度 / 起止 / 当前版次）、里程碑（**只回 `milestone != 0` 的门禁行**，完整 WBS 不暴露）、
发运单（排除已作废）。**报价 / 工时 / 成本 / 费率 / 内部评审 / 客户与供应商主数据 / `mes_*` / `ehs_*` 永不下发**。
门户列表信封是 `{items, total}`（门户侧不分页），所以门户页面**不用** `ListTable` / `useListPage`。

### 6.7 联动（26 → 29）与前端

- 新增 3 条**全部非 critical**：发运签收 → 提醒 PM 可提结项 · 废弃物处置 → 通知 · 销毁执行 → 通知。
  通知类联动失败**不该回滚已经发生的业务动作**（`publish` 已对非 critical 做 SAVEPOINT 隔离）。
- 前端 9 个内部列表页 + 3 个门户页；i18n 新增 `ehs.json` / `integration.json`（30 → **32**）+
  `project.json` 的 `shipment` 块 + `portal.json` 的 `mc` 块 + `menu.json` 16 键。
  **状态 / 动作译文与后端 `Edge.label` / `STATE_LABELS` 逐字一致** ——
  `TransitionBar` 优先用前端 `labelKey`，两份真相会让按钮文案与后端口径不一致。
- 补 `ElProgress` 在 `plugins/element-plus.ts` 的按需注册（组件数组 + 样式 import 两处都缺，
  而 `LifeBar.vue` / `PortalProgress.vue` 已在用）。
- 测试：`tests/test_ehs.py` · `tests/test_integration.py` · `tests/test_destroy_flow.py` ·
  `tests/test_portal_scope.py` · `tests/test_wiring_switches.py`（29 个开关键）。

## 7. S6（0.39.0）已落地

### 7.1 落库（迁移 `nz2b3c4d5e6_mc_scan_log`，`down_revision = ny2b3c4d5e6`，**当前 head**）

**只建一张表、不扩列**：`mc_scan_log` —— 每日调度扫描的发现记录。

- 继承 `AppendOnlyModel`（无 `deleted` / `version` / `update_*`），接口层**没有任何改删端点**：
  「哪天发现过什么逾期」本身就是证据，与 `sys_audit_log` 同口径。
- **幂等靠唯一键 `(kind, ref_no, due_date)`** —— 同一单据同一到期日扫多少次只留一行；
  续期 / 改期后 `due_date` 变了 = 一条新发现。
- **不建外键**：`ref_table` / `ref_no` / `ref_id` 是跨域软引用（源表分属 asset / quality 域），
  加外键会把「一键清空」与回收站彻底删除的顺序绑死。
- 登记进 `recycle.PURGE_PROTECTED_TABLES` **与** `maintenance.RETAINED_AUDIT_TABLES`
  （**不进 `_PURGE_TABLES`**）；它**不发号**（`ref_no` 记的是被扫单据的号），保留行不会让计数器归零撞唯一键。
- `detail` 用 `Text` 且 `nullable=True`（MySQL 的 TEXT 列不能带 DEFAULT）。

### 7.2 六类扫描与「现算风险」是两套口径

`modelcenter/scan.py`：

| 口径 | 函数 | 回答什么 |
| --- | --- | --- |
| 扫描留痕 | `run_scan` | 「今天**新发现**了什么」→ 写 `mc_scan_log` + 发通知 |
| 当前风险 | `live_counts` | 「**现在**还有多少风险」→ 现算，不落库（BI 与数据质量共用同一套谓词） |

- 六类：`calibration_due` 校准到期 · `license_due` 许可到期 · `loan_overdue` 借出逾期 ·
  `maint_delayed` 保养延迟 · `capa_overdue` CAPA 逾期 · `doc_due` 文件到期；临期窗口 `WARN_DAYS = 30`。
- 差别示例：保养工单的 `maint_delayed` 在**留痕**里只算「还没标记 `delayed`」的，
  而 `live_counts` 把**已经标记**的也算进去（否则标记完风险就消失了）。
- 扫描顺带把计划日期已过的保养工单标记 `delayed`，并补一条兜底原因
  （人工 `delay` 边必填理由，扫描不能留空）。
- 收件人按 `KIND_ROLES` 用 `modelcenter/recipients.py` **按权限码反查**后走 `notify()`。

### 7.3 调度器（`modelcenter/scheduler.py`）

cron 08:00、APScheduler + Redis 日锁，形态照抄 `maintenance/scheduler.py`：

1. **Redis 不可用 → fail-closed 拒绝执行**（日锁是「多副本只跑一份」的唯一保证）；
   单实例开发态复用既有 `BACKUP_ALLOW_NO_LOCK` 放行，**不另造同义开关**。
2. **失败释放锁**（TTL 24h，不释放就当天不再重试）。
3. **失败必须告警**：`logger.critical` + 独立 session 写一条 `sys_audit_log`
   （扫描事务回滚不影响告警留痕）。
4. `start()` 吞异常 —— **调度器失败不影响主服务**；`main.py` lifespan 用 `try / finally`
   「先启后停」（停的时候先停模型中心、再停备份）。
5. 手动触发 `POST /modelcenter/qc/scan` **不抢日锁**（那是「当天已自动跑过」的语义），
   但同 `(kind, ref_no, due_date)` 不会写两行。

### 7.4 13 个平台端点（`modelcenter/router.py`，prefix `/modelcenter`）

本 router **没有任何 `/{id}` 路径参数**，所以不存在「`/counts` 被 `/{id}` 吃掉」的顺序坑。

| 端点 | 权限 |
| --- | --- |
| `GET /ping` · `GET /flows` | 仅登录 |
| `GET /bi/summary` · `GET /bi/cost` | `modelcenter:bi:view` |
| `POST /bi/cost/recalc` | `project:cost:recalc` |
| `GET /views/project-lifecycle` | `modelcenter:view:lifecycle` |
| `GET /views/quality` | `modelcenter:view:quality` |
| `GET /views/resource-cost` | `modelcenter:view:resourceCost` |
| `GET /qc/summary` · `/qc/orphans` · `/qc/duplicates` · `/qc/scan-log` | `modelcenter:qc:view` |
| `POST /qc/scan` | `modelcenter:qc:scan` |

- **成本重算只补齐、不覆盖**：补工单完工占位行 / 外协验收行 / 已批准报价基线，
  **不覆盖人工核过价的金额**；不传 `projectId` = 全部项目；明细上限 200（`truncated`）。
- **BI 口径不新造**：成本分桶沿用 `project/service.py::cost_summary`（基线 = `source_type='quote'`），
  归期 / 状态白名单沿用 `finance/metrics.py`；成本**永不与 `fin_settlement` 合并**；
  口径文案 `caliber` / `caliberEn` **由服务端下发**。
- **数据质量只读**：**21 条**悬空软引用检查（项目 / 设备台账 / 工单 / 铸铁平台 / 七维分配四类主数据 /
  人员授权设备）+ **2 条**重复行检查（成本归集同来源多行 —— 刻意只看非人工来源；项目报价同版本多行）。
  单条检查失败只标 `skipped`、**整个接口不 500**；**不提供任何清洗 / 合并动作**
  （置空悬空引用可能等于放宽权限）。
- 项目 / WBS 状态标签收敛为单一来源 `project/flows.py::PROJECT_STATUS_LABELS` / `TASK_STATUS_LABELS`
  （`project/router.py` 与 `modelcenter/bi.py` 共用）—— 项目状态机不走 `common/transitions.py`，
  所以**不能**登记进 `status_canon.py::STATE_LABELS`（那里要求「词表里有、状态机里没有」即报错）。

### 7.5 联动（29 → **32**）与前端

- 新增 3 条**全部非 critical**：发运已发运 → 通知 · 危化品停用 → 通知 · 项目结项 → 通知。
- 前端：`src/api/modelcenter.ts`（13 端点）· `src/api/types.ts` 追加平台能力 DTO ·
  新命名空间 `modelcenter.json`（32 → **33**）· `menu.json` 各加 6 键 ·
  5 个页面 `modules/modelcenter/pages/{BiSummary,LifecycleView,QualityView,ResourceCostView,QcCenter}.vue` +
  6 个组件 `components/{KpiTile,SectionCard,StatusBars,CostBreakdown,OrphanTable,DuplicateGroupTable}.vue`。
  **状态词 / 风险类型词 / 口径文案一律用服务端下发的** `statusText` / `kindText` / `caliber`，
  只有 `severity`（服务端无标签）走 i18n —— 前端不复制第二份词表。
- `plugins/element-plus.ts` / `icons.ts` / `i18n.ts` **本批零改动**（组件与图标均已注册；命名空间按文件名自动加载）。
- 测试：`tests/test_mc_scan_idempotent.py` · `tests/test_bi_endpoints.py` · `tests/test_purge_coverage.py` ·
  `tests/test_wiring_switches.py`（32 个开关键）· `tests/test_batch_e_nav.py`。

## 8. 后续批次要点（防止走回头路）

- **不做元数据驱动台账引擎**（塑车云脑那 46 张 `e_*` 动态表）：迁移链与
  `scripts/check_migration_drift.py` 看不见动态表、`tests/conftest.py` 的 `create_all` 建不出运行时表、
  34 个状态机 / 15+ 处联动 / 守卫必须写显式代码、权限码与菜单无法被 CI 校验。
- 新表登记三件套：`maintenance/service.py::_PURGE_TABLES`（**子表在前**）·
  `recycle.py::DELETED_AS_ID_TABLES` / `PURGE_PROTECTED_TABLES` · `alembic/env.py` +
  `scripts/check_migration_drift.py::MODEL_MODULES`（两处同改）。
- 扩列必须登记 `tests/conftest.py::_ensure_columns` / `_ensure_indexes`（测试库 `create_all`
  不给既有表加列；**删列**要补 `_drop_columns`）。
- 通知只走 `app/common/notify.py::notify()`；收件人解析走 `modelcenter/recipients.py` ——
  「谁在这个岗位上」用 `notify_by_role`（S3 / S4 的 26 条联动都是这一类），
  「谁有该操作权限」用 `notify_by_perm`（**按权限点反查**，不是「取角色下第一个活跃用户」）。
- 报价 / 成本 / 费率 / 内部评审永不进门户。

## 9. 已知存量债（本批次不修）

- `alembic check` 在 0.34.0 之前即为红（存量库与模型的 NOT NULL / 列注释 / 外键 `ondelete` 漂移）；
  本批次**零新增**漂移，静态漂移检查 `scripts/check_migration_drift.py` 全绿。
- `tests/test_maintenance.py` 的两个备份用例在 Windows 上因 `BACKUP_ROOT_DIR=/tmp`（conftest）
  与 pytest `tmp_path`（`%TEMP%`）不同根而失败 —— 环境问题，与本批次无关。
- `tests/test_sales_quotation.py::test_quotation_default_valid_until_from_template` 在**跨零点**跑会失败：
  期望值用模块级 `TODAY`（导入时取当天），服务端按请求时刻取当天 → 两者差一天。
  属既有测试写法问题，本批次未改。
- **本机 MySQL 时钟比 Python 本地时钟慢 8 小时（UTC vs UTC+8）** → 本地时间 **00:00–08:00** 之间跑全量
  `pytest` 时，两个用例必然失败（已实测确认，非本批次引入）：
  - `tests/test_ai_center.py::test_quota_exceeded_returns_65003` —— 配额按 `func.date(ai_usage_log.create_time)
    == date.today()` 计数，DB 写的还是「昨天」→ 用量恒为 0，永远不触发 65003；
  - `tests/test_finance_flow.py::test_revenue_customer_filter_applies_to_all_three_measures` —— 结算额按
    `func.date(fin_settlement.create_time)` 归期，落在 `date.today()` 区间外 → 结算额恒为 0。
  两者都是「DB 时钟 vs 应用时钟」的日界问题（与上面跨零点 flake 同源），**08:00 之后重跑即绿**；
  根治要么给测试库设 `time_zone='+08:00'`，要么让配额 / 归期口径统一走 DB 的 `CURDATE()` —— 属存量债，本批次未改。
