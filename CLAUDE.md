# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 概览

bizSys 是一个 pnpm workspace 单体仓库：Python 后端（FastAPI + SQLAlchemy 2 同步 + MySQL + Redis）+ Vue 3 前端。业务覆盖 CRM/合同/任务/审批/OA/财务/HR/采购/招投标/销售/AI 中心等域。

```
backend/    FastAPI + SQLAlchemy 2（同步）
frontend/   Vue 3 + TS 单包应用
deploy/     Docker Compose + Dockerfile + nginx
docs/       ADR-0001~0004 + api-contract.md + roadmap-2026-11.md + compliance-baseline.md + 各域设计文档
pre/        前期会议素材（截图/字幕/纪要）
CHANGELOG.md  变更日志（Keep a Changelog + 语义化版本，系统内「变更日志」页渲染此文件）
```

代码里常引用 ADR 编号：`ADR-0001` Python/FastAPI + 同步 SQLAlchemy（ADR-0002）自研审批引擎与事件总线、`ADR-0003` 前端单包（不做 monorepo）、`ADR-0004` 工作流引擎合并。**改动前先读对应 ADR**；`docs/api-contract.md` 必须与后端接口变更保持同步。

## 常用命令

根目录 `package.json` 全部代理到 `frontend`：

```bash
pnpm install          # 安装依赖
pnpm dev              # Vite :5173，/api 代理到 :8000
pnpm build            # token:build → i18n:check → scan:literal:strict → scan:colors → vue-tsc → vite build
pnpm lint             # eslint --max-warnings 0
pnpm typecheck        # vue-tsc --noEmit
pnpm test             # vitest run
pnpm i18n:check       # zh-CN / en-US 键集必须一致
pnpm scan:literal     # = frontend 的 scan:literal:strict，扫描硬编码中文字面量并失败退出
pnpm token:build      # 由 src/styles/tokens/*.tokens.json 生成 tokens.css
```

（根目录没有 `scan:colors` 代理，它只在 `pnpm build` 内部执行；`frontend/` 下另有非 strict 版 `scan:literal`。）

单测（vitest 配置内嵌在 `vite.config.ts`，environment=jsdom）：

```bash
cd frontend
pnpm test:unit src/i18n.test.ts            # 单个文件
pnpm test:unit src/i18n.test.ts -t "关键字"  # 单个用例
```

后端（`uv`，Python 3.13），全部在 `backend/` 目录执行：

```bash
uv sync
uv run alembic upgrade head
uv run python -m app.seeds.init_data
uv run uvicorn app.main:app --port 8000
uv run ruff check app tests
uv run pytest -q
uv run pytest tests/test_approval_engine.py -k start   # 单个用例
```

后端测试需要本地 MySQL（默认 `127.0.0.1:3307/bizsys`）与 Redis；`tests/conftest.py` 把库名替换成 `bizsys_test` 并 `create_all` 建表，**不跑迁移**，该库跨次运行残留，测试数据要带 `uuid4().hex[:8]` 后缀。

CI（`.github/workflows/ci.yml`）：backend job = MySQL 8.4 + Redis 7 → ruff → alembic → seed → pytest；frontend job = pnpm lint/typecheck/i18n:check/scan:literal/test/build。

## 后端架构

### 0.111.0 反馈批次：OA 同步终态覆盖修复 / form: 组织审批主体 / 考核打分 / 评审参与人与附件 / 模板编辑

- **OA `_dispatch_flow` 同步终态铁律**：`engine.start()` 内若节点全部跳过/直通会同步 `_finish()` 并触发 `_writeback`（`_writeback` 只回写 `running` 单据，故 `submit_draft` 原状态为 `draft` 时事件不生效）——`_dispatch_flow` 必须按 `flow.status == 'running'` 分支设置状态，其余对齐 `flow.status`。存量不一致行已由迁移 `v12b3c4d5e6` 对齐。
- **组织节点按表单人员解析（代提）**：`DEPT_LEADER` / `PARENT_DEPT_LEADER` / `SUPERVISOR_CHAIN` 的 `approver_value` 支持 `form:<字段key>`（解析 `variables` 或 `form_snapshot.data` 中的人员 id）：主体为该字段用户，自审排除只排除主体本人、不排除代填发起人。注意 `form:` 变量 `variables['form']` 在 OA 里存的是表单元数据，所以取值直接 `variables.get(key)` 再回落 `form_data.get(key)`，**不要用 `get_var` 去 `variables['form']` 里找业务字段**。差旅 `wc_travel_apply`/`wc_travel_apply_dept` 用外出人员 key，`wc_travel_expense` 用报销人 key（迁移已写入）。
- **引擎节点必填兜底**：`engine.approve` 检查 `node.field_node_required`（对照 `instance.form_snapshot.data`），未填直接报 `GENERIC_PARAM`，防止调用方不传 `form_data` 绕过 `update_form_data_at_task`。
- **月度考核 `score` 字段**：`props.applyHidden=True` 字段在 `FormRenderer` 传 `applyContext`（`ApplyForm` 已传）时隐藏；`oa/service.py::_strip_apply_hidden` 在 `apply`/`submit_draft` 强制剥离客户端值（`update_form_data_at_task` 不剥离，考核人在节点上 `editable` 写入）。`score` 走 `_enrich_approval_items` 与 `oa instance_items` 下发列表。
- **评审附件**：统一附件域 `project_review`、`owner_type='project_review'`；未绑定附件先归上传人，评审保存时 `ReviewIn.attachmentIds` → `att.bind`；下载路径 `/project/review-attachments/{aid}/download` 校验父评审未删；上传策略模块 `project_review` 已登记 `upload_policy.MODULES`（`admin.json` 已配标签）。
- **工艺模板 CRUD**：`prj_process_template.code` 是**单列物理唯一**（不含 `deleted`），软删前先把 `code` 改成 `#del{id}` 并给 `recycle.soft_delete` 传 `restore_fields={"code": orig_code}`，删除后可复用原编码。工序行更新按 `id` 原地改、未提交 id 的行 `db.delete`（ORM 级联对象由 relationship 管理），`work_catalog` 扩展 `hours` 用 `parse_catalog(raw, with_hours=True)` 输出，费率卡目录 `parse_catalog` 默认不带 `hours`。
- 后端测试 `tests/test_feedback_111_batch.py`（新用户登录前必须 `db.commit()` 让独立 HTTP session 可见）。


### 0.110.0 F02 样品五属性/留样处置 + F04 培训 + F05 学习园地 + AI 检索 ACL（P4-F 收官）

- **F01 已就绪不重复建**：`resource_code.py::sync_all_resources` 已同步 `item/tool/fixture/software/chemical/prototype` 六类对象进 `ast_resource`，`ResourceConsole.vue` 详情抽屉已有 `instruments` 与「生命周期事件 `el-timeline`」（`GET /asset/resources/{id}` 回传 `eventItems`）。不要再给 F01 建平行资产总表或重复履历菜单。
- **F02 样品**：`task_sample` 扩 `owner_type/storage_condition/retention_until/destructive_allowed/disposed_at` 5 列（`SampleIn` 只收前 4 个，`disposed_at` 只由处置动作写；`task/router.py::_sample_out` 与 `PUT /samples/{sid}` 同步带这 5 属性，`disposed_at` 非空禁改/禁出入库）。逻辑在 `task/sample_lifecycle.py` + `sample_lifecycle_router.py`（前缀 `/task`，权限 `task:sample:list` 读 / `task:edit` 写）。销毁复用 `ehs_destroy_record`：预填草稿 `object_type='task_sample'`、`status='draft'`（**不调 `ehs.create_destroy_record`**，因为它对 `object_ref` 做 `refs` 硬引用校验会把 `task_sample` 当物料编码拒掉；直接用 ORM + `next_unique_no(db, 'destroy_record', ...)` 建草稿），必须 `DestroyRecord.status == 'destroyed'` 才允许凭 `destroyId` 置 `disposed_at`。扫描 `scan_sample_retention_due` 挂 `modelcenter/scheduler.py::run_daily`（默认 15 天，不自动处置）。
- **F04 培训**：`hr/models.py` 新增 `TrainingCourse`/`TrainingRecord`（`TC`/`TR` 自动号，唯一含 `deleted` 进 `DELETED_AS_ID_TABLES` 与 `_PURGE_TABLES`（`TrainingRecord` 排在 `TrainingCourse` 前）+ `DELETED_AS_ID_TABLES` 同理，`LearningRecord` 无业务唯一不进后者）；`test_purge_coverage.py` `NEW_EXTRA` 加 3 个 `hr_*` 名，`NEW_TABLES` 数为 **87**。服务 `hr/training_service.py` 路由 `hr/training_router.py`（前缀 `/hr`）。授权草稿用 `next_unique_no(db, 'hr_authorization', ...)` 与 `auth_svc.write_event` 建 `status='draft'` 的 `HrAuthorization` 并回填 `record.auth_id`（幂等），**绝不自动 submit / activate**（后续走 `POST /hr/authorizations/{aid}/submit` 原流程）。权限 `hr:trainingCourse:*`/`hr:trainingRecord:*` 挂在两个新菜单，已授 `hr_manager` 角色；培训到期扫描默认 30 天不自动暂停授权。
- **F05 学习园地**：`hr_learning_record` 薄表；`training_router.py` 的 `/learning/materials` 与 `/learning/preview/{doc_id}` 用 `ks.visible_document_where` 与 `ks.assert_doc_cap` 校验 ACL（**`visible_document_where` 返回 `(stmt, scope)` 二元组，要解包**！且共享空间在 `filehub.shared_default_read=true` 下默认全员可读是 ACL 正确行为，测试隔离用 `type='personal'` 空间验证）。`GET /training-records/counts` 静态路径已声明在 `/{rid}` 前。前端 `LearningGarden.vue` 用 `DOMParser().parseFromString(html,'text/html').body.textContent` 取纯文本，**不用 `v-html`**（`vue/no-v-html` 拦截）。`StaffList.vue` 抽屉尾部挂 `StaffTrainingAuthPanel.vue`。
- **AI 知识库检索权限过滤（批复 6）**：`ai_knowledge` 加 `visibility`（`all` 默认兼容存量 / `creator` / `role`）与 `visible_roles`；`aicenter/knowledge.py::_entry_visible_to_user` 在 `search_entries` 过滤（`user=None` 只放行 `all`），`search(db, q, *, user)`/`ask` 传用户，`assistant.py` 的 `kb.ask` 自动继承过滤，`/ai/knowledge/search` 路由已把 `_` 改为 `current` 传 `user=current`（**再写新调用方必须传 `user=`**，否则非公开条目默认不给看）。`KnowledgeEntryIn` 加 `model_config = ConfigDict(populate_by_name=True)` 和 `visible_roles` alias `visibleRoles`；`role` 可见但角色为空时 `create_entry`/`update_entry` 报 `GENERIC_PARAM`。`POST /hr/learning/ai-sync`（服务端校验 `admin:ai:knowledge` 权限，**不**把该权限码挂第二个菜单）只允许 `creator`/`role` 可见范围，默认 `creator`。
- **菜单插值注意**：`MENU_TREE` 菜单元组固定 **7 元组**，对 `"task:sample:list",` 等短字符串做全局 `replace` 会误伤 `Samples` 菜单元组里的权限字段（曾因此让 `Samples` 变成 9 元组导致种子 `too many values to unpack`）——改 `biz_perms` 等列表务必用 `biz_perms = [` 精确锚点或 AST。前端 3 个新菜单 `TrainingCourseList`/`TrainingRecordList`/`LearningGarden` 图标用 `Notebook`/`CircleCheck`/`Collection`（均已注册，`Reading` **未注册**）。

### 0.109.0 F06 发运运单段/只追加轨迹 + G-11 维保备件复用（P4 收尾 A）

- **主 4 态与结项门禁不动**（`prj_shipment.status` 仍 `pending/shipped/signed/void`，`shipment_signed` 不动）；运单段在子表 `prj_shipment_leg`（`YD` 自动号，规则 key `shipment_leg`），单条未取消段自动镜像 `carrier/tracking_no` 到主表；子表唯一 `(leg_no, deleted)` 已进 `DELETED_AS_ID_TABLES` 和 `_PURGE_TABLES`（排在 `ProjectShipment` 前）。发运前派生提示走 `Ledger.enrich`（`shipment_ext.enrich_shipments` 补 `kittingReady/taskCompletion/unresolvedExceptionCount` 等），边守卫 `ship` / `sign` 分别挂在 `project/flows.py` `_shipment_readiness_guard` / `_shipment_sign_guard`（内部先调 `shipment_ext` 函数，开关 `shipment.ready_gate_enabled` 和 `shipment.strict_sign_gate` **默认均 False**，故存量发运/结项测试全过）。**`strict_sign_gate=True` 时**未闭环 `reject/damage` 事件或部分签收累计数 < `qty` 拦截 `signed`。
- **轨迹只追加表 `prj_shipment_event`**：继承 `AppendOnlyModel`（**只有 `id`/`create_time`**，没有 `create_by`/`deleted`/`version` —— 构造事件时**不要传 `create_by=`**，会 TypeError 10005！）。登记在 `RETAINED_AUDIT_TABLES`（类对象，不进 `_PURGE_TABLES`）与 `recycle.PURGE_PROTECTED_TABLES`；`test_purge_coverage.py` `NEW_EXTRA` 加了 `prj_shipment_leg`/`prj_shipment_event`，`NEW_TABLES` 数改为 **84**。异常闭环用纯追加 `exception_resolved`（`ref_event_id` 指向原异常 id，校验非本单异常或重复闭环拒绝），接口只有 GET/POST（`project/shipment_ext_router.py` 前缀 `/project` 挂在 `project_shipment_router` 后，`main.py` 注册），复用 `project:shipment:list/edit` 权限。部分签收数量通过事件 `quantity` 累计。
- **货运/样品交接关联**：`vis_freight` 加 `shipment_id`/`leg_id`，`vis_sample_handover` 加 `shipment_id`（conftest pre-seed 已补列）；`relations` 只读聚合车辆/样品交接/样件借还（**绝不自动核销 `PrototypeLoan`**）。货运菜单真实路径是 **`/visitor/freights`（复数）**。
- **维保备件不建 `ast_maint_part`**：直接复用 `ast_material_req`（`source_type='maintenance'`，`source_id=maint.id`；`material_req_router` `filter_cols` 已加 `source_id`）与 `MaterialReqItem.issued_qty`。在 `asset/maint_router.py`（router 变量名是 **`maint_router`** 不是 `router`）追加 `GET/POST /maint-orders/{mid}/spare-reqs`（POST 权限 `asset:maintOrder:edit` 内部调 `material_service.create_material_req`，不跨域要权限）与 `POST /maint-orders/{mid}/recalc-cost`（按 `StockOrder(source_type='material_req', status='confirmed')` 关联的 `StockLedger(direction='out', biz_type='stock_order')` 汇总 `amount` 重算 `MaintOrder.cost`，幂等不累加）。
- **前端**：`ShipmentDetailPanel.vue`（`project.json` `shipmentExt` 块）与 `MaintSparePanel.vue`（`asset.json` `maintSpare` 块）均通过 `LedgerPage` `#formExtra`（`mode==='view'`）挂载。`asset.json` 与 `project.json` 都是单层根键。

### 0.108.0 分包协同 + 外部供应商门户（P4-D / P4-E）

- **F11 分包列与路由**：`task_task` 扩 7 列（`subcontract_supplier_id` 等，迁移 `s12b3c4d5e6`），`client_consent_status` / `subcontract_result_status` 是**独立子状态**，不改 `Task.status` 主状态机。服务 `task/subcontract_service.py`、路由 `task/subcontract_router.py`（prefix `/task`，挂在 `/task/tasks/{tid}/subcontract...`）。同意凭证走 `sys_attachment`（`domain='subcontract_consent'`，`owner_type='task'`，`owner_id=tid`，`category='client_consent'`）；`consented` 校验必须有该类别附件。权限码 `task:subcontract:edit` / `task:subcontract:consent` 挂在 `Tasks` 菜单按钮子项，已授给 `biz_user` 与 `mc_director`。样品外发只写 `task_sample_flow`（`action='out'`）不写 `ast_ledger`。
- **B-20 开关全部默认 `false`**：`subcontract.consent_gate_enabled`（分包确认硬阻断 60026）、`subcontract.scope_strict`（证书能力项硬比对，未开时需人工勾选 `subcontractScopeConfirmed`）、`subcontract.not_required_allowed`、`subcontract.sign_gate_enabled`（报告签章硬阻断 61005）。**开硬门禁后不认 `overrideNote`**；关软门禁时有缺项必须填 `overrideNote` 且写 `strict=True` 审计。
- **报告声明 PDF 与哈希铁律**：`rpt_report` 加 `has_subcontract`/`subcontract_note`；签章调用顺序在 `report/router.py` 为 `inject_subcontract_statement`（新增声明页 PDF）→ `apply_seal_watermark` → `sign_seal`（内部先调 `assert_subcontract_sign_allowed` 再算 `compute_content_hash` 和签名）。**顺序绝不能颠倒**。编辑端点 `PUT /report/reports/{rid}/subcontract`（`report:create` 权限，走 `assert_report_editable`）。报告关联分包口径 = 自身任务或 `parent_task_id` 直接子任务带 `subcontract_supplier_id`（查询用 `populate_existing=True` 防会话缓存）。
- **F12 供应商门户**：`portal/supplier_router.py`（prefix `/portal/supplier`，挂 `/api/v1`）通过 `_supplier_guard(scope)` 要求 `perm_scope` 含 `supplier_profile` 或 `outsourcing` **且** `account_type='supplier'` 且 `customer_id` 非空。`crm_supplier_cert` 状态新增 `'pending_review'`（门户提交初始值；`capability_covers` 只认 `valid` 所以待审证照不算有效资质）。门户附件上传/下载在 `/portal/supplier/certs/{cid}/attachment...`，下载必查 `owner_type='supplier_cert'` 与 `owner_id=cid` 归属。整改只改文本列不改 NCR/CAPA 状态；外协出参**无 `price`**，交接只调 `confirm_handover(..., 'supplier', actor)` 固定供应商方。
- **账号 `permScope` 管理**：`PartnerCreateIn`/`PartnerUpdateIn` 加可选 `perm_scope`；`tender_router.py::_validate_supplier_perm_scope` 白名单校验 + 未绑单位拒授协同 scope；`update_partner` 在 `perm_scope` 变化时 `strict=True` 审计并在 commit 后调 `portal_service.revoke_sessions(p.id)` 吊销旧会话。`_partner_out` 已补 `permScope` 字段（**编辑弹窗总是提交 `permScope`，后端必须回传此字段防误清空**）；`PartnerAccount` TS 类型含 `permScope?`。
- **前端**：`SubcontractPanel.vue` 挂进 `TaskDetailPanel.vue` 第 8 个页签 `subcontract`；`ReportDetailDrawer.vue` 加 `subcontract` 页签；门户页 `portal/pages/PortalSupplierCollab.vue` 路由 `/portal/supplier-collab` 已加进 `guards.ts` 的 `PORTAL_SHELL_PATHS` 与 `PORTAL_AUTH_REQUIRED` 两个数组（**漏加会被 `isPortalShellPath` 当员工页跳内部登录**），`PortalLayout.vue` 用 `hasScope` 显示入口。新错误码 `60026`/`61005` 已双侧登记（`response.py` 与 `types.ts`）。

### 0.107.0 供应商准入/证照/名录快照 + 考察审核 8D（P4-B/C）

- **主数据不建 `supplier_master`**：全部供应商档案仍是 `crm_customer`（`partner_type IN ('supplier','both')`）。门禁字段唯一看 `admit_status`（`pending/qualified/limited/disabled`）与 `cooperation_status`（`active/suspended/terminated`）；13 态 `lifecycleState` 由 `supplier_service.lifecycle_of` 用 `admit_stage` + 上述两列**实时计算映射**，不建孤立 13 态列。
- **5 张新表**（`crm/models.py` 末尾）：`crm_supplier_cert`（证照 + `scope_items` JSON 能力项 + 人工验真字段，附件走 `sys_attachment` 域 `supplier_cert`，上传设置模块键同为 `supplier_cert`）、`crm_supplier_list_snapshot`（HMAC 签名快照，**进 `RETAINED_AUDIT_TABLES` + `PURGE_PROTECTED_TABLES` 不进 `_PURGE_TABLES`**，`version_no` 取全表 `max+1` 防重置序列撞键，`version_no` 单列唯一约束不含 `deleted`）、`crm_supplier_audit`（`template_snapshot` 快照钉死模板版本）、`crm_supplier_audit_item`（`ncr_id` 回填防重复建 NCR）、`crm_supplier_scorecard`（唯一 `(customer_id, period, deleted)` → 进 `DELETED_AS_ID_TABLES`）。`crm_customer`/`qms_nonconformity`/`qms_capa` 扩列已同步 `conftest.py` pre-seed 补列。`test_purge_coverage.py` `NEW_EXTRA` 已加 5 个 `crm_supplier_*` 名，总数 82。
- **审批绑定 `supplier_audit`**（`BINDINGS`）：`model_path=SupplierAudit`、`definition_code="supplier_audit_approve"`、`approved_status="done"`、`pass_through=False`、同时配 `pass_through_hook` 指向 `on_audit_approved` —— 因为流程总开关关闭走 `apply_pass_through` 时**只调 `pass_through_hook` 不调 `on_approved`**，不配会导致直通后不回写供应商主数据。角色 `supplier_admin` 已种子创建并绑定菜单权限；审批人角色（`supplier_admin`/`mc_director`）下必须有启用用户否则 fail-closed 70007 拦截。注意**测试里 HTTP 改完后 `db.get` 读到旧值时先 `db.rollback()` + `db.expire_all()`**（ORM identity map 在特定查询路径下可能返回未过期属性缓存）。
- **开关（全部默认分层关闭）**：`supplier.cert.warn_days`（30）、`supplier.cert.auto_freeze_enabled`（false）、`supplier.audit.veto_hard`（false）；`supplier.audit.templates` 存模板 JSON（写经 `settings_svc.set_value`）。评分与回写不变量：一票否决/结论 `fail` 时批准目标 `qualified` **硬钳制为 `limited`**。
- **前端**：`api/supplier.ts`；`crm/SupplierAuditList.vue`（菜单 `SupplierAudits`）与 `crm/SupplierCertList.vue`（菜单 `SupplierCerts`）均挂 `MENU_TREE` `Procurement` 子项，图标 `CircleCheck`/`Stamp` 已在 `icons.ts`；i18n 在 `crm.json` `supplierMgmt` 块、`menu.json` 根键 `supplierAudits`/`supplierCerts`、`admin.json` `uploadSettings.modules.supplier_cert`（不新增 namespace）。

### 0.106.0 外协 11 节点与全流程协同（P4-A，F08/G-12）

- **主四态不动**（B-08）：`OUTSOURCING_FLOW` 仍是 `ordered/processing/returned/accepted`（`locked_states=('accepted',)`），扩展过程全在子表 `mes_outsourcing_node`（`outsourcing_ext.py` 的 `STANDARD_NODES` 11 项）；归档用 `archived_at` 列而非第 5 状态。
- **采购链只建 draft 草稿**（B-02）：`create_purchase_drafts` 创建 `pur_request`（`request_no=None` 草稿不发号、不发流程）/ `pur_contract` `status='draft'`，`demand_source='outsourcing'`，`remark` 带 `[OS:单号]` 标签供多批次草稿关联查询 —— **绝不调 `submit` 或写审批实例**。
- **三方交接硬闸门**：`material_issue` 节点确认前要求存在交接单且全部 `status='confirmed'`（项目/仓库/供应商三方列都填了确认人），或显式 `noMaterialHandover=True`。交接单发 `WJ` 号（`NUMBER_RULES` key `outsourcing_handover`）。
- **IQC 与成本只增强不改原逻辑**：保留 `iqc_passed` 验收硬闸门、`wiring.py` 回厂自动建 IQC 草稿和验收写 `prj_cost_ledger`；`Ledger.enrich` 挂 `enrich_outsourcing` 富化真实 `iqcRealResult`/`supplierName`；`price` 语义为总金额不乘 `qty`（防止存量入账翻倍）。
- **事件与调度联动**：主状态 → 节点同步走 `DocumentStatusChanged` 订阅（`register_outsourcing_flow_handlers`，挂 `approval/wiring.py` 列表，**不**加进 `modelcenter.wiring.SUBSCRIPTIONS` 避免改动订阅计数断言）；逾期扫描 `scan_overdue_outsourcing` 挂在 `modelcenter/scheduler.py::run_daily` 的独立 try/commit 段（**不加进 `scan.SCAN_KINDS`** 避免改动扫描种类 8 项计数断言）。
- **前端**：`OutsourcingList.vue` 通过 `LedgerPage` 的 `#formExtra` 插槽（`mode==='view'`）挂 `OutsourcingDetailPanel.vue` 5 Tab 面板，复用既有 `mes:outsourcing:list/edit` 权限码不新增菜单按钮权限。注意插槽参数不要写 `{ row }` 遮蔽外层 `props.row`（`vue/no-template-shadow` 会拦）。

### 0.105.0 集成真实通道 + Outbox 队列 + 审批中心视图（P3）

- **集成通道真值表**（`integration/channels.py`）：只有 `wecom` 与 `email` 有真实适配器实现（`adapterRegistered=True`）；`usable = linkEnabled && configReady`。企微 `url` 为空时发纯文本或取 `wecom.callback_url`/`portal.base_url` 拼接，**不再用 `example.invalid`**。
- **执行器与队列**（`integration/executor.py` + `outbox.py` + `worker.py`）：
  - `perform_job_sync` 供手动重试：失败写 `status='failed'`/`error_kind` 后由 router `commit()` 再抛（**保留原「失败也留痕」契约**）；SMTP 返回 `'debug'` 视为未真实投递（抛 `ChannelError('config', …)`）。
  - `run_queued_jobs` 短 session `FOR UPDATE SKIP LOCKED` 抢占后立即 commit 释放锁，外部 HTTP/SMTP 在锁外执行；连接停用/凭据未就绪退回 `queued` **退回多扣的 attempt**（10 分钟后重试）；`network` 未超限按 `integration.retry.backoff_minutes`（默认 `2,10,30`）退避；`ReadTimeout` / 未知异常标 `failed` + `error_kind='uncertain'` **绝不自动重发**，并写 `intg_failed` 事项（`dedupe_key=f'job:{job.id}'`）。
  - `outbox.enqueue(..., force=False)` 受 `integration.auto_enqueue.enabled`（默认 False）控制；未就绪按 `integration.unready_policy`（`skip`/`queue`）处理；`(link_key, idempotency_key)` 唯一索引（MySQL 多 NULL 不冲突），撞键走 SAVEPOINT 返回已有行。
  - `worker.py` 每 60s 轮询，Redis 锁 `intg:worker:tick`；测试环境 `conftest.py` 在 import 前设 `BIZSYS_DISABLE_INTG_WORKER=1` 禁用后台偷跑。生产环境 `stub` 默认禁用（`integration.allow_stub_in_prod`）且写 `is_stub=1`。
  - 测试发送端点 `POST /integration/links/{lid}/test`（`integration:link:edit`）：直接真实发测试消息、**不落 `intg_job`**，写 `intg_link.last_test_at/last_test_result` 与审计 `integration_link_test` 后 commit（失败再 raise）。
- **G-09 审批中心维度与中心视图**：
  - `approval_instance.biz_block`（迁移 `p12b3c4d5e6`）由 `approval/center_resolver.py` 在 `engine.start` 时解析（变量优先 → `_builtin_resolve` 业务单据映射）。
  - `list_tasks`/`task_counts`/`list_cc`/`export_tasks` 支持 `biz_block`（router query `bizBlock`）；`_enrich_approval_items` 批量补 `bizBlockLabel`/`rejectReason`/`pendingHours`/`slaLevel`。
  - **`viewScope=center`**：按角色 `sys_role.center_scope`（存**中心码**如 `wt,mc`，`user_center_scope_codes` 翻译成 `biz_block` 值）过滤全部实例，**未配置角色返回空集**（超管返回全部映射板块），条目 `canAct=False` 且前端隐藏审批动作与页签。注意 `task_counts` 合并 join 条件一次完成，**不要分两次 join `approval_instance`**（会报 table already in FROM clause）。
- **运营指标**：`GET /workbench/ops-metrics?center=`（`workbench/service.py::ops_metrics` 只读聚合，workbench **不建表**）；工作台 `datasets.ts` 新增 `companyOps`/`centerOps` widget；`/center-ops` 走 `extraRoutes`（`CenterOpsBoard.vue`）不占菜单。

### 分层与模块

`app/core/`（跨域基建，不含业务知识）：`config`（pydantic-settings，读 `.env`）、`db`（同步 Engine/Session）、`security`（bcrypt + JWT）、`crypto`（AES-GCM 加密 sys_config 密钥）、`redis`、`deps`（当前用户/权限点）、`exceptions`（`BizException` + 异常处理器）、`response`（响应信封 + 错误码注册表）、`route`（`EnvelopeRoute`）、`schemas`（`CamelModel` 基类）。

`app/common/`（跨模块构件）：`models.py`（`BaseModel`：id + 审计四列 + `version` 乐观锁 + `deleted` 逻辑删除）、`pagination.py`、`filters.py`（白名单驱动的列表检索）、`audit.py`、`events.py`（进程内同步事件总线）。

`app/modules/<domain>/` 共 22 个域：`admin` `aicenter` `approval` `asset` `auth` `contract` `crm` `finance` `hr` `integration` `maintenance` `oa` `portal` `procurement` `production` `project` `report` `sales` `settings` `task` `visitor` `workbench`。每域遵循四件套（**例外：`workbench` 只有 `__init__.py` / `service.py` / `router.py`，不建表、无 `models.py` / `schemas.py`**）：

- `models.py` — SQLAlchemy 2.0 `Mapped[]` 声明式，继承 `BaseModel`，表名按域前缀（`sys_*` `crm_*` `task_*` `rpt_*` …）
- `schemas.py` — Pydantic v2，入参 `XxxIn(CamelModel)`（camelCase 别名，`populate_by_name=True`），出参 `XxxOut(BaseModel)`；输出 dict 手工构造成 camelCase
- `service.py` — 业务规则/状态机/副作用，**接收同步 `Session` 作为首参，不自己 commit**
- `router.py` — `APIRouter(prefix="/<域>", tags=[...], route_class=EnvelopeRoute)`，负责 `Depends` 注入、序列化、审计写入与 `db.commit()`

例外：`crm` / `integration` 没有 `service.py`；`auth/service.py`、`portal/service.py` 会自行 commit。

`asset` 域有**三个 router 同前缀**：`asset/router.py`（进出库管理：仓库/库位/物料/采购订单/验收单/流水/盘点/样件/样件借出）、`asset/finance_router.py`（资产财务：固定资产/折旧/处置/工具/工具领用）、`asset/bom_router.py`（BOM 物料清单：`ast_bom`/`ast_bom_line`，父子结构+版本+多级展开+用量对比），都在 `main.py` 以 `prefix="/api/v1"` 挂载。它**不新建组织/公司/权限表**：部门取 `sys_dept`，供应公司取 `crm_customer`（`partner_type ∈ supplier/both` 且启用），单号走 `app/services/numbering.py`（`PO/YS/PD/LJ/LY/CZ/BM`），取号走 `service.next_asset_no`（计数器落后于存量数据时自动跳过已占用号）。物料清单（`BomList.vue`）菜单挂在**库存与资产 → 样品与物料**下（0.59.4 前挂「生产资源」，分区已拆空下线）；**物料台账（`MaterialList.vue` / 菜单 `Materials` / 权限码 `asset:material:*`）已下线** —— 与「库存物料」（`InventoryItemList.vue`）是同一张表 `/asset/items` 的两个页面，已合并为该页的「基础档案 / 预警分析」两个视图，权限码统一收口到 `asset:item:*`（菜单登记在 `init_data.py::REMOVED_MENUS`）。

B2 客户自助体系沿用同一"同前缀分文件"惯例：`crm/selfservice_router.py`（前缀 `/crm`：客户自助账号 `crm:account:*` + 客户方人员备案 `crm:staff:*`，业务规则在 `crm/staff_service.py`）与 `task/entrust_router.py`（前缀 `/task`：在线任务委托 `task:entrust:*`，业务规则在 `task/entrust.py`）。客户账号**不并入 `sys_user`**：`partner_user` 扩展 `account_type`（`supplier`/`customer`）、`perm_scope`、`manager_id/manager_name`、`staff_limit`，沿用门户 token 体系（`typ=portal_access`、`aud=portal`），与内部 token 双向隔离。

`app/services/` 是**跨域**服务（不属于任何模块）：`numbering.py`（可配编号，前缀+日期位+流水，DB 行锁）、`excel.py`（导出）、`ai.py` / `masking.py` / `prompts.py`（AI 网关与提示词注册表）。

### 响应信封

`app/core/route.py::EnvelopeRoute` 在 `main.py` 中**必须于 `include_router` 之前**挂到 `app.router.route_class`，它把普通 JSON 返回自动包成：

```json
{"code": 0, "message": "ok", "data": {}, "traceId": "..."}
```

错误码按域分段定义在 `app/core/response.py`（`0` 成功、`1xxxx` 通用、`2xxxx` 认证、`3xxxx` 管理、`4xxxx` CRM、`5xxxx` 合同、`6xxxx` 任务/报告、`7xxxx` 审批、`62xxx` OA、`63xxx` HR、`64xxx` 销售、`65xxx` AI、`8xxxx` 财务、`9xxxx` 集成、`95xxx` 采购、`96xxx` 招投标/门户、`97xxx` 资产与库存、`98xxx` 访客与安全、`99xxx` 生产排程/项目），前端镜像在 `src/api/types.ts`。新增业务错误码必须同时在两侧登记。审批段另有 `70005`（流程已启用，不允许人工直通）与 `70006`（流程已停用，不允许提交审批）。

### 鉴权与权限

`app/core/deps.py`：

```python
current: User = Depends(require_perm("report:seal"))   # 权限点工厂，超管 role_code "super" 绕过
current: User = Depends(require_any_perm("a", "b"))    # 任一满足
current: User = Depends(get_current_user)              # 仅登录
```

- 权限码格式 `module:resource:action`（如 `report:seal`、`admin:user:list:export`、`crm:customer:import`）。
- 权限码由 `sys_menu.permission` 定义、种子在 `app/seeds/init_data.py::MENU_TREE`；**新端点的权限码必须在那里登记**，否则无法被角色授权。
- `user.perm_codes` 是**实时从数据库**推导（用户 → 启用角色 → 角色菜单 → 菜单权限），JWT access token 只含 `sub`/`typ`/`iat`/`exp`/`jti`（不再内嵌 `perms`/`roles`，避免 token 过大导致网关 431），前端权限集取 `/auth/me`。
- 角色 `dataScope`（`all` / `dept` / `self` 等）已在 `app/common/data_scope.py` 落地：多角色取最宽范围、super 与 API Key 不受限、未设部门回退本人；`apply_list_filters` 对 `SCOPED_TABLES`（11 张业务台账表，不含审批/OA/访客）自动加范围条件，各业务 `counts` 接口用 `scope_extra_where` 保持计数与列表同口径，客户/合同详情用 `assert_row_in_scope` 拦截越权读。
- **流程开关统一真值表**（`approval/registry.py::decide_submission` / `apply_pass_through`）：`flow.<biz_type>.enabled=false` → 一律直通（`switch_off`）；开关开且定义就绪 → 走引擎（`definition_ready`）；开关开但无定义 → `pass_through=True` 绑定直通、其余阻断（`blocked`）。业务提交统一走 `submit_flow`，OA 未绑定流程同样直通。
- JWT 用 `typ` claim 区分令牌族：`access` / `refresh` / `step_up`（敏感操作二次验证）/ `mfa_pending` / `portal_access`（带 `aud=portal`，与内部令牌互不通用）。门户另有独立依赖 `app/modules/portal/deps.py`。
- **登录会话口径（记住登录状态）**：access token 固定 15 分钟（前端 20001 时静默续期）；refresh token 分两档 —— `remember=true`（登录页勾选）**30 天**、存 `localStorage`；`remember=false` **12 小时**、存 `sessionStorage`（关浏览器即失效）。口径写进 refresh token 的 `rem` claim 并**在轮换时继承**。改密会吊销该用户其余会话（Redis 索引 `refresh:user:{uid}`）。
- 审计：`app/common/audit.py::record(...)` 写 `sys_audit_log`，尽力而为、失败不阻断业务；登录/增删改/导出都要记。

### 列表检索

后端统一用 `app/common/filters.py::apply_list_filters(stmt, model, query_params, db, page, search_cols=[...], filter_cols={...}, range_cols={...}, sort_cols={...})`，协议：

```
?page=1&size=20&q=关键词&status=xx&sort=updated_at:desc
&filters[customer_id]=1,2
&range[end_date]=2026-01-01|2026-12-31
```

返回统一为 `{"items": [], "total": n, "page": 1, "size": 20}`（`page_result()`）。白名单外的列自动忽略；`status=all` 视为不过滤。

### 审批引擎

`app/modules/approval/` 是自研可配置流程引擎（`engine.py` + `graph.py` + `condition.py`），而非外部工作流：

- 节点类型 `approval` / `condition`（按 `instance.variables` 路由）/ `cc`（不阻塞）
- 签署模式 `or`（任一通过其余作废）/ `and` / `sequential`（依次逐个）
- 审批人类型 `USER` / `ROLE` / `DEPT_LEADER` / `PARENT_DEPT_LEADER` / `SUPERVISOR_CHAIN`（按发起人组织解析）/ **`FORM_USER` / `FORM_ROLE` / `FORM_DEPT_LEADER`（按表单字段解析，F6 新增）**。后三类的 `approver_value` 存**流程变量名**（如 `hostUserId`）而非用户 id，变量清单由流程定义的 `variables_schema` 声明。
- **外部发起人**（门户单据）：`engine.FlowInitiator(id=0, name="合作方·XX")`，`approval_instance.initiator_id = 0`（真实用户 id 从 1 起不冲突）；组织类节点在外部单据上会 `auto_pass` 跳过。
- `start` / `approve` / `reject`（意见必填）/ `withdraw`（仅发起人且无人处理）/ `add_sign`（加签）/ `transfer`（转办）
- 每次状态变化写 `approval_record` 时间线

业务单据与审批引擎通过 `app/common/events.py` 事件总线解耦（同一事务内同步派发）：`ApprovalCompleted` `ApprovalRejected` `ApprovalWithdrawn` `ApprovalTodoCreated` `TaskAssigned`。订阅方通过 **import 模块即订阅**（见 `main.py` 中 `notifier`、`oa.router`、`procurement.router`、`sales.router` 的 noqa 导入）。跨模块只走 service / 事件，禁止 router 互相 import。

### 流程注册表与事件开关（F5，全流程驱动）

- `app/modules/approval/registry.py` — **流程注册表**（`FlowBinding` 冻结 dataclass + **25** 条 `BINDINGS`）：把每类单据登记为 `bizType` / 流程定义 code / 可发起状态 / 审批中·通过·驳回·撤回四个状态口径 / 发起权限 / 通过后钩子。核心 API：`submit_flow()`（发起审批）、`apply_result()`（回写状态）、`require_manual()`（人工直通守卫，流程启用时抛 70005）、`flow_enabled()`（读流程总开关）、`switch_key()`、`bindings_out()`、`capabilities_out()`。
- **未配置启用的流程定义 → 按人工审核口径直通**（`passThrough` + `passThroughStatus`），不产生审批实例；**流程总开关关闭 → 禁止提交审批（70006），同时恢复人工直通后门**。
- `app/modules/approval/wiring.py::install()` — 显式装配订阅（幂等），在 `main.py` 调用；不再依赖各域 service 模块级 `subscribe()` 的隐式导入。
- `app/modules/settings/automation.py` — 「流程与事件开关」面板数据：流程总开关 `flow.<bizType>.enabled` 与事件触发开关 `event.trigger.<事件>.<处理器>` 都落 `sys_config`，写入即生效。端点 `GET/PUT /admin/automation`（`admin:automation:list` / `admin:automation:edit`）。
- `GET /approval/flow-capabilities`（**仅登录**）→ 前端 `useFlowCapability()` 据此决定单据页显示「提交审批」还是历史人工动作（验收 / 批准 / 用章）。
- 事件目录 `EVENT_CATALOG`（9 个事件）；每个处理器可挂开关键，`critical=true` 的失败会回滚业务事务。
- 新增流程驱动端点：`POST /project/projects/{id}/submit`、`POST /hr/timesheets/{id}/submit`、`POST /hr/employments/{id}/submit`、`POST /finance/payments/{id}/submit`、`POST /asset/receipts/{id}/submit`、`POST /asset/disposals/{id}/submit`、`POST /report/reports/{id}/seal-apply`（用章申请与实际签章分离）。
- 前端页面 `src/modules/admin/pages/AutomationSettings.vue`（菜单 `menu.automation`，权限 `admin:automation:list` / `admin:automation:edit`）。

### 任务扩展 / 工序流转 / 排程 / 项目（B5）

- `app/modules/task/extension.py` — 任务扩展的**纯逻辑层**（不依赖 router）：角色分组派生 `role_group_of`、按任务类型解析默认负责人 `resolve_owner`（字典 `task_owner_rule`）、分组可见性 `visible_role_groups` / `assert_task_visible`、工序与分配的读写与 `process_out` / `assignment_out` / `trace_out`、全过程追溯与操作流程图 `operation_flow`。
- `app/modules/task/process_router.py` — 工序流转 / 七维分配 / 全过程追溯 / 操作流程图 / 负责人推荐的路由（prefix `/task`）。**同一任务同时只允许一道工序进行中**（否则 60020）。七维分配的资源引用口径见下文「七维分配与授权的资源引用（0.32.0）」。
- `app/modules/production/` — 智能排程（`prd_plan` + `prd_schedule`，`PL`/`SC` 单号）：规则式贪心排期，设备/人员/样车**时段独占**、物料**数量占用**。**能顺延到空档就算正常排期（`scheduled`），只有排不下或物料缺量才 `conflict`**；发布时二次校验冲突（99004）并回写任务计划日期。
- `app/modules/project/` — 项目与项目任务（甘特行）（`prj_project` + `prj_project_task`，`PJ` 单号）：项目状态机 `draft→planning→executing→accepting→closed`（仅 draft/cancelled 可删，99101）；甘特行可从任务自动生成（起止日期优先取已发布排程），进度按权重加权回算。
- 三者**已通过流程注册表接入审批引擎**（项目立项、工时填报、回款复核、到货验收、资产处置均有 `POST .../submit`；见上文「流程注册表与事件开关」）。

### 设备台账 / 能耗 / 预警（B6）与分析看板（B7）

**B6 设备台账**（`app/modules/asset/equipment_models.py` + `equipment_schemas.py` + `equipment_router.py`，**asset 域第 4 个同前缀 router**，prefix `/asset`，变量名 `equipment_router`）：

| 表 | 说明 |
| --- | --- |
| `ast_equipment` | 设备台账：编号（唯一）/ 名称 / 类别（wind_tunnel·cfd·machining·test·other）/ 型号 / 规格 / 车间 / 供应商（`crm_customer`）/ 状态（idle·running·maintenance·fault·scrapped）/ 责任人 / 使用部门（`sys_dept`）/ 保养周期 / 上次·下次保养 / 累计运行工时 |
| `ast_equipment_metric` | 能耗与运行数据（按日 + 班次）：运行工时 / 停机工时 / 能耗 / 产量 / 来源（manual·schedule） |
| `ast_equipment_alert` | 设备预警：保养逾期 / 能耗异常 / 利用率偏低 / 故障 / 状态异常，状态 `open→processing→closed` |

- **不新建组织 / 公司 / 权限表**（同 asset 域惯例）：部门取 `sys_dept`，供应公司取 `crm_customer`。
- `POST /asset/equipment-alerts/scan` **幂等**：同设备同规则已有未关闭预警则跳过；跳过已报废设备。
- 三张表已登记进 `maintenance/service.py::_PURGE_TABLES`（子表在前：`EquipmentAlert` → `EquipmentMetric` → `Equipment`）。
- 迁移 `ng2b3c4d5e6_equipment_ledger.py`（手写；设备模型在独立 `equipment_models.py`，`alembic/env.py` 需同时导入该文件）。

**B7 产能利用率看板**（`app/modules/production/capacity_router.py`，prefix `/production`，变量名 `capacity_router`，**不建表**，实时汇总 `prd_schedule` + `ast_equipment`）：

- **占用工时** = `prd_schedule` 中 `resource_type='equipment'` 且 `status ∈ {scheduled,published,confirmed,done}` 的 `duration_hours` 之和；`conflict` 行**单独计冲突数、不占工时**；`cancelled` 不计。按 `plan_start` 落在区间内统计。
- **可用工时** = 天数 × 24 × 可用系数（idle/running = 1.0，maintenance/fault/scrapped = 0 —— 0.59.3 起维护/故障**不计入产能**（FB202612160005，此前 0.5 会让坏设备看起来仍可排产）；可用工时 0 的设备利用率按 0 处理且不进平均利用率分母）。
- **利用率** = 占用 ÷ 可用 × 100%，**允许 > 100%**（超负荷）；台次利用率用**排程行数**表达。
- **排程行 ↔ 台账匹配优先级：编号 > 名称 > id**（`resource_code`=equipment_no → `resource_name`=name → `resource_id`）；给了编号却查不到台账 → 按「未登记设备」处理，**不按 id 猜**。
- **降级**：`ast_equipment` 表未建 / 查询失败时按「无台账数据」降级（SAVEPOINT 包裹查询，回滚到保存点，接口不 500）。

**B7 营收分析看板**（0.29.0 起指标服务在 finance 域：`app/modules/finance/metrics.py`（取数 / 状态白名单 / 归期规则 / 三口径汇总）+ `app/modules/finance/revenue_router.py`（HTTP 适配，prefix `/sales`，变量名 `revenue_router`，**不建表**）；URL `/api/v1/sales/revenue/*` 与权限码 `sales:revenue:view` 不变）：

- **三口径不可相加**：合同额（`ctr_contract` 且 `status='approved'`，归期 `coalesce(start_date, date(create_time))` —— 合同表**无** `sign_date` 列）/ 结算额（`fin_settlement` 且客户已确认或已开票收付款，归期 `date(create_time)` —— 结算单**无**日期列）/ 回款额（`fin_payment` 且 `status='confirmed'`，归期 `paid_at`）。
- **业务线 `biz_block` 只存在于 `task_task`**；合同 → 其任务 `biz_block` 去重集合（多值 = `multi`，无值 = `unknown`），结算单沿合同或自身任务，回款沿结算单 —— 保证同一笔业务三个口径落同一个桶。
- 字典 `biz_block` 真实取值：`consulting_dept` / `model_center` / `windtunnel_dept` / `cfd`（**不是** `wind_tunnel` / `machining`）。
- 口径说明由服务端下发（`caliber` / `caliberEn`），**前端不写死口径文案**。
- **状态白名单与归期规则只有一份**（`finance/metrics.py`）：`SIGNED_CONTRACT_STATUSES` / `EFFECTIVE_SETTLEMENT_STATUSES` / `CONFIRMED_SETTLEMENT_STATUSES` / `CONFIRMED_PAYMENT_STATUSES`，归期表达式 `contract_sign_date_expr()` / `settlement_date_expr()` / `payment_date_expr()` 及其列常量 `CONTRACT_PERIOD_COLS` / `SETTLEMENT_PERIOD_COLS` / `PAYMENT_PERIOD_COLS`。合同 / 结算 / 回款**列表的 `range[...]` 归期过滤与「已确认回款」判定复用同一套常量**（合同财务汇总、结算详情 `paidAmount`、回款核销 `flow_handlers.confirmed_paid_total`）—— **别再在别的域里另抄一份状态白名单**。

### 安全巡检与作业申请（B8）

**安全巡检域**（`app/modules/safety/`，四件套齐全，prefix `/safety`，表前缀 `saf_`）：

| 表 | 说明 |
| --- | --- |
| `saf_inspection_plan` | 巡检计划：类型（daily·weekly·monthly·special）/ 区域 / 巡检项（JSON 文本）/ 周期天数 / 下次巡检日 / 负责人 / 状态（active·paused·finished） |
| `saf_inspection` | 巡检记录：结果（normal·abnormal）/ 异常项数 / 逐项结果（JSON 文本）/ 状态（draft·submitted·closed） |
| `saf_hazard` | 隐患：等级（low·medium·high·critical）/ 状态（open·rectifying·verified·closed）/ 责任人 / 整改期限 / 整改措施 / 验证结论 |

- 状态机：`saf_inspection` `draft → submit → submitted → close（关联隐患全关闭）→ closed`；
  `saf_hazard` `open → rectify → rectifying → rectify → verified → verify(pass) → closed`（verify 不通过退回 `rectifying`）。
- **巡检记录提交时按异常项自动生成隐患**（`POST /safety/inspections/{id}/submit` 返回 `{record, hazards:[id]}`）。
- 单号 `JH`（计划）/ `XJ`（记录）/ `YH`（隐患），由 `NUMBER_RULES` 登记；软删编号不复用。
- 迁移 `nh2b3c4d5e6_safety_inspection.py`（手写）。
- 权限码 `safety:inspection:{list,create,edit,delete,submit}` + `safety:hazard:{list,create,rectify,verify}`，角色 `security_officer` 已带全。

**作业申请流程**（B8 CSV 32）—— **不新建模块**，复用 OA 域：单据落 `oa_instance`（`category='work_apply'`），
流程定义走 `approval_definition`（`biz_type='oa'`，`code = work_apply_<x>_approve`）。

- 4 类模板：`work_apply_forklift` / `work_apply_lifting` / `work_apply_height` / `work_apply_hot_work`
  （叉车 / 吊装 / 高处 / 动火），共用字段（申请人·作业部门·作业地点·作业时间·作业内容·涉及设备·风险等级·安全措施·应急联系人·联系电话）+ 各自专属字段。
- 审批链：**安全员审核（ROLE=`security_officer`）→ 部门负责人审批（DEPT_LEADER）**；带 10 项通用选项。
- 种子 `app/seeds/work_apply_forms.py::import_work_apply_forms`（幂等，按 `OaForm.key` 跳过已存在模板）。
- 路由 `app/modules/oa/workapply_router.py`（prefix `/oa`，变量名 `router`）；**撤销仅申请人本人且仅审批中**。

### 用户反馈与产品建议 BBS（B13）

> 目的：让使用者随手把问题 / 建议丢进来（**截图 + 一句话**），每条生成一个 case，
> 开发者角色收到通知后受理（已读 / 定级 / 指派）并答复（修复 / 排期 / 发布 / 不予处理）。

**新域** `app/modules/feedback/`（四件套齐全，prefix `/feedback`，表前缀 `fb_`，迁移 `nl2b3c4d5e6_feedback_bbs.py`）：

| 表 | 说明 |
| --- | --- |
| `fb_feedback` | 反馈单：`case_no`（`FB`+日期+流水）/ 分类（bug·suggestion·feature·other）/ 标题 / 内容 / 模块 / 页面路径 + URL / UA / IP / 系统版本 / 状态 / 优先级 / 处理人 / 重复单号 / 标签 / 公开性 / 附议数 / 回复数 / 首次受理·首次答复·解决时间 |
| `fb_attachment` | 截图：先归上传人（`feedback_id` / `reply_id` 为空 = 未绑定），提交或答复时绑定 |
| `fb_reply` | 处理轨迹：`kind`（comment·fix·plan·release·needmore·wontfix·duplicate·internal）/ 是否开发者 / 是否内部 / `status_from`→`status_to` |
| `fb_vote` | 附议（「我也遇到」，同一单据再点一次取消） |
| `fb_read` | 开发者已读回执（**非开发者打开不写**，不算「已受理」） |

**权限与角色**（`app/seeds/init_data.py`）：

- 权限码 4 个：`feedback:triage:edit`（定级 / 流转 / 指派 / 已读）/ `feedback:reply:create`（开发者答复）/ `feedback:internal:view`（内部备注）/ `feedback:item:delete`（删任意）。
- 角色 `developer`（开发者，`data_scope=all`）持有全部 4 个；**提交 / 查看 / 附议 / 补充说明仅需登录**。
- 菜单行 `Feedback` 在 `HIDDEN_MENUS` 里（`visible=0`，只承载这 4 个权限点）—— **前端入口是侧栏左下角硬编码按钮**（`SideNav.vue` 的 `.nav-feedback-btn`，在 `.nav-footer` 之上；移动端 `MobileNavDrawer.vue` 抽屉底部同入口），路由 `/feedback` 与 `/feedback/:id` 登记在 `router/index.ts::extraRoutes`。**别把 `Feedback` 菜单放回可见**（那会多出一个重复入口）。

**核心口径**：

- **可见性**：开发者看全部；其他人只看「公开 + 自己提交的」。私密单（`isPublic=false`）仅提交人与开发者可见，越权访问报 `66003`。
- **视图 scope**：`all` / `mine` / `voted` 全员可用；`assigned` / `unread` 只对开发者有意义（**非开发者的 `unread` 返回空集**，前端按 `feedback:triage:edit` 隐藏这两个选项）。
- **状态机**：不允许的流转报 `66002`；标记重复必须同时给 `duplicateOf`（指向的单号必须存在且不能是自己）。
- **定级接口区分「没传」与「显式清空」**：`service.UNSET` 哨兵 + router 的 `payload.model_fields_set` —— 没带的字段不动，显式传空 = 取消定级 / 取消指派 / 清标签。前端 `TriagePanel.vue` 只提交**真正改动**的字段。
- **内部备注**（`kind=internal`）：仅 `feedback:internal:view` 可见，不计入公开 `replyCount`，不通知提交人，也不流转状态。
- **邮件通知提出者（0.112.0）**：`_notify_reporter` 除站内 `notify` 外调 `_send_feedback_email`（`build_feedback_notice_email` 模板，含单号/状态/说明/`/feedback/<id>` 链接，链接基址 `feedback.public_base_url` → `settings.portal_base_url` → `https://portal.hmvic.cn`，开关 `feedback.email_notify.enabled` 默认开）走 `settings/notify.py::send_email`；**strict=False 容错不阻断反馈事务**，`internal` 与提交人自回复不发。补发历史通知可直接调 `build_feedback_notice_email` / `_send_feedback_email(..., strict=True)`（后者返回 `send_email` 结果 `real`）。
- **截图下载带归属鉴权**（提交人 + 开发者）→ 前端**不能 `<img src>` 直连**，必须 `http.request({responseType:'blob'})` + `URL.createObjectURL`（`api/feedback.ts::getFeedbackScreenshotBlob` / `useScreenshotUrls`）。上传走图片魔数 + 大小白名单（`/feedback/attachment-policy`）。
- **删除走回收站**（`recycle.soft_delete`，`cascade` 带回复）：提交人只能删自己**未结案**的单，开发者可删任意。
- 错误码 `66001`–`66004`（`FEEDBACK_*`），双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。
- 5 张表已登记进 `maintenance/service.py::_PURGE_TABLES`（子表在前），`uploads/feedback` 登记进 `_PURGE_UPLOAD_DIRS`。
- **`/feedbacks/counts` 必须声明在 `/feedbacks/{fid}` 之前**（静态路径 vs 路径参数）。

### 邮箱验证码登录 / 域名白名单自动注册 + 清空确认码（B14）

> **不新建表、不含迁移**：配置落 `sys_config`，「待开通」角色由种子创建。

**配置层** `app/modules/settings/email_login.py`（`sys_config` 键 `auth.email_login.enabled|domains|auto_register|notify_admins`，写入即生效；
`domains` 是 JSON 数组、最多 20 个，匹配 = 精确相等或 `.suffix` 后缀，`mail.hmvic.cn` 属于 `hmvic.cn`；**启用时白名单为空会被服务端拒绝**）。
端点 `GET/PUT /admin/email-login`（`admin:email_login:list` / `admin:email_login:edit`），菜单 `menu.emailLogin` → `/admin/email-login` →
`admin/EmailLoginSettings.vue`（图标 `Message`，已在 `src/icons.ts` 登记）。

**登录服务** `app/modules/auth/email_login.py`：

- `POST /auth/email-code` → 6 位验证码写 Redis `email_login_code:{sha256(email)[:32]}`（**邮箱哈希化，不把用户输入拼进键**），TTL 5 分钟、一次性；
  发送冷却 `email_login_send:{hash}` 60 秒（重复发 20013）；错误计数 `email_login_fail:{hash}`，**错 5 次即作废本次验证码**；
  IP + 邮箱双维限流（`app/core/ratelimit.py`）。
- `POST /auth/email-login` → 已登记邮箱直接放行；**未登记且开启自动注册 → 登录即注册**：
  建 `sys_user`（`dept_id=None`、随机不可用口令、只挂 `pending` 角色）→ 给启用中的超管发 `sys_notify`（链接 `/admin/users`）→
  写审计 `email_auto_register` → 仍走 `auth/service.py::_issue_tokens` **单一出口**（token / 登录日志口径与密码登录一致）。
- `/auth/me` 出参新增 `pendingActivation`（挂 `pending` 角色且无任何权限点）；前端 `guards.ts` 把这类账号**一律重定向到 `/pending`**（`src/modules/auth/pages/PendingActivation.vue`）。
- 登录页邮箱页签由 `GET /public/branding` 的 `emailLoginEnabled`（总开关开启 **且** 已配白名单）控制是否渲染。
- 开发环境走 `settings/notify.py` 的 debug 通道并回显 `debugCode`；**生产环境绝不回显验证码**（未配 SMTP 时抛 `ADAPTER_NOT_CONFIGURED`）。

**清空测试数据三道闸门**（`app/modules/maintenance/service.py`）：当前管理员密码 → 确认词 `CLEAR` → 自动备份（失败默认阻止）→
**邮箱确认码**（`POST /admin/maintenance/purge/send-code`，`purge()` 新增必填 `emailCode`）。
确认码在密码 / 确认词 / 备份**全部通过后才消费**；Redis 键 `purge_code:{adminId}` / `purge_code_fail:{adminId}` / `purge_code_send:{adminId}`；
**Redis 不可用时 fail-closed（拒绝操作）**，管理员没登记邮箱直接 30012。

错误码 `20016`–`20020`（`AUTH_EMAIL_*`）+ `30011`–`30012`（`MAINTENANCE_PURGE_*`），双侧登记。

### 访客自助预约（对外免登录）与门岗看板（0.44.0）

> 既有访客闭环（F6.2）是**门户内**的：来访者必须先有 `partner_user` 账号才能提交。
> 「把链接发微信给来访者」的真实场景没有账号，于是另做一条**真正免登录**的 H5 入口 ——
> **与门户共用同一张 `vis_visit` 表、同一套审批绑定（`biz_type=visitor_visit`）与同一套凭证/二维码，只换入口鉴权**。

**后端**（`app/modules/visitor/`，迁移 `p2b3c4d5e6_visitor_public_apply.py`，`down_revision = o2b3c4d5e6`）：

- `public_router.py`（prefix `/public/visit`，`main.py` 挂 `/api/v1`，**无任何 `Depends(get_current_user)`**）+
  `public_service.py`（业务逻辑，**不 commit**）+ `invite.py`（无状态 HMAC 邀请令牌）。
  8 个端点：`GET /companies` · `GET /zones` · `GET /invite` · `POST /apply`(201) · `POST /lookup` ·
  `GET /my` · `POST /cancel` · `GET /qr`（`image/svg+xml`，非 JSON 媒体类型 → 不被信封包裹）。
- **不新建单据表** → 不动 `maintenance::_PURGE_TABLES` / `recycle`；`vis_visit` 只扩 4 列
  （`id_type` / `companion_count` / `companion_names` / `public_token`，索引 `ix_vis_visit_public_token` **非唯一**，
  避免空串撞唯一键）。**`tests/conftest.py` 必须补 `_ensure_columns` + `_ensure_indexes`**（`create_all` 不给已存在的表加列）。
- 内部端点 2 个（`visitor/router.py`）：`POST /visitor/invites`（`visitor:visit:create` → `{url, expireAt, hostName}`）·
  `GET /visitor/guard/board`（**`visitor:guard:view`**，`scope=today|tomorrow|all`，`counts` 在 `status` 过滤**之前**统计，limit 500）。
- **签到 / 签离不新增权限码** —— 仍走既有 `POST /visitor/visits/{vid}/checkin|checkout`（`visitor:visit:checkin`）；
  纯门岗账号由管理员授权 `visitor:guard:view` + `visitor:visit:checkin` 两个码。`VISITOR_PERMS` 已追加 `visitor:guard:view`（`security_officer` 自动获得），
  菜单叶子 `VisitorGuard`（`component_key=visitor/GuardBoard`，图标 `UserFilled`），字典新增 `visitor_id_type`。
- **取消统一口径**：`public_service.py::cancel_row` **先撤回审批实例**（`engine.withdraw(..., system=True)`）**再**置 `cancelled` ——
  顺序不能反（撤回会发 `ApprovalWithdrawn` → `registry.apply_result(..., "withdrawn")` 把单据回到 `pending`）。
  门户 `portal/visit_service.py::cancel_visit` 同步改走它（修掉「门户取消后被访人待办永远挂着」的既有缺口）。
  `engine.withdraw` 新增 keyword-only `system=False`：**只跳过发起人校验**，其余（实例在跑、无人处理过）不变 ——
  内部代客录入的单 `initiator_id` 是真实用户，访客凭令牌取消自己的来访不该被挡成 403（还会把内部账号 id 泄露在响应里）。

**核心口径**：

- **被访人 = 来访者手填姓名 + 服务端校验**（`User.deleted==0` 且 `status=="enabled"` 且 `name` 精确相等）：
  0 条 → `98016`；多条且给了 `hostDept` 仍不唯一 → `98017`。**刻意不做独立的「校验被访人」端点**（那等于员工存在性探测接口），
  只有带完整表单的提交才走到这里，且受 5 次/10 分钟限流。**新入口一律不用 `GET /portal/hosts`**（它公开返回内部员工 id/姓名/部门/工号）。
- **`public_token` 是 bearer 凭证**（`secrets.token_urlsafe(24)`，查重重试）：只走 URL / 本机 `localStorage['bs.visitTokens']`，
  **不写日志、不进审计 detail、不出现在任何列表出参**；`my` / `cancel` / `qr` 只认它，不认单号。
  「单号 + 手机号」只用于 `lookup` **换令牌**，且未命中与手机号不符**一律 98015**（防单号枚举）。
- **出参白名单**（`public_service.visit_out`）：**绝不下发**内部单据 id、`flowInstanceId`、`hostUserId`、`customerId`、
  审批人、审批意见、`vis_credential.code`、内部陪同人 `escortNames`；证件号一律 `hr/employee.py::mask_id_no` 掩码；
  时间线只回 `action / nodeName / at`。**不要把 `visitor/router.py::_out_visit` 接到公开端点上**。
- **单位联想只回名称**（≥2 字符才查、≤10 条、不分页不给总数）—— 内部 `GET /crm/customers/options` 的
  `contactPerson / contactPhone / taxNo / payOrg` 一个都不能给。单位最终落 `visitor_company` **纯文本**，与 `crm_customer` **不建外键**。
- **邀请链接是无状态 HMAC**（密钥 `sha256("bizsys:visitor-invite:" + jwt_secret)`，载荷 `host_id.exp`，7 天）：零迁移、零清理，
  代价是**不可提前作废**。它只负责**预填并锁定被访人**，真正的闸门仍是「被访人审批」。
- **限流**（`core/ratelimit.py`，一律 `core/client_ip.py::client_ip(request)`）：提交 IP 5 + 手机号 3 / 600s；
  `lookup` IP 5 + 单号 5 / 600s；`cancel` 10/60s；单位 30/60s；区域 / my / qr 60/60s。
- **对外不做**：自助签到 / 自助签离（门岗签）、黑名单预检（门岗签到时才拦并留痕）、短信验证码前置。
- 错误码 `98015`–`98018`（`VISITOR_PUBLIC_TOKEN_INVALID` / `VISITOR_HOST_NOT_FOUND` / `VISITOR_HOST_AMBIGUOUS` /
  `VISITOR_INVITE_INVALID`），双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。

**前端**：

- 新模块 `src/modules/visitpublic/`：`VisitPublicLayout`（品牌头 + 安全区）· `VisitHome` · `VisitApply` · `VisitMy` · `VisitQuery` ·
  顶层 `VisitPass`（**补既有缺口**：二维码早就发出去了，但前端没有这条路由，扫出来会被门户登录挡住）。
  路由 `/v`（`meta: { tabless: true, public: true }`）+ 顶层 `/portal/visits/:id/pass`。
- **`src/api/publicHttp.ts` 是裸 axios**（`baseURL: '/api/v1'`，**不带 token、不做 401 refresh**、只拆信封，`publicBlob` 识别
  「blob 里装 JSON 信封」）—— 公开页可能被员工在同浏览器里打开，复用 `http.ts` 会带上内部 token 并在 401 时触发 refresh。
  品牌头用 `getPublicBranding()`，**刻意不用 `useBrandingStore`**（它走内部 `http`）。
- **`guards.ts` 两处顺序敏感**：`PUBLIC_PREFIX_PATHS` 加 `'/v'`（精确前缀，不会误伤 `/visitor/*`）；
  **在 `to.path.startsWith('/portal')` 分支最前**放行 `/^\/portal\/visits\/\d+\/pass$/`（否则被 `PORTAL_AUTH_REQUIRED` 挡到门户登录）。
- 门岗看板 `src/modules/visitor/pages/GuardBoard.vue`（菜单 `component_key=visitor/GuardBoard`；**缺文件会静默丢路由**）：
  `ListPage` + `SearchBar`（本地关键词）+ `StatusTabs`（`all` 最左带 count）+ `ResponsiveTable`（`:show-pagination="false"`，
  `#extraColumns` 放 `ActionBar`、**`#cardFooter` 补窄屏操作** —— 既有访客页只在桌面放操作，窄屏会全丢）。
- 「访客」列表页新增「邀请链接」按钮（弹窗显示 `url` / `expireAt` / 复制，剪贴板不可用时降级为 `ElMessageBox.alert`）。
- i18n 放**既有 `visitor.json`**（`visitor.publicApply.*` / `visitor.guard.*`）与 `menu.json` 的 `visitorGuard` ——
  **不新增命名空间**（`src/i18n.test.ts` 的 34 不动）。

### 门岗流程数字化（0.85.0）

> 公司访客管理逻辑一期落地：不开车 / 开车访客的现场手续与预约人资格。**不新增权限码 / 命名空间 / 菜单**。

- **门岗手续** `POST /visitor/visits/{vid}/frontdesk`（复用 `visitor:visit:checkin`）：身份证留存 / 手机保密套寄存 /
  访客卡发放（登记卡号）/ 回收。状态存 `vis_visit` 新 7 列（`id_deposit` / `id_deposited_at` / `phone_deposit` /
  `phone_deposited_at` / `card_no` / `card_issued_at` / `card_returned_at`），事件留痕写 `vis_access_log`
  （`deposit` / `card_issue` / `card_return`，只追加）。发放/寄存要求 `approved|visiting`；回收卡 `visiting|overdue|left`
  都允许（签离后补还）；**未回收前再发卡 → 98001**；签离时卡未归还 → 低级别预警（不阻断）。
- **扫码签到** `POST /visitor/guard/scan-checkin`：二维码载荷是短链 `…/pass?code={凭证码}`（扫码枪键盘模拟打进整段 URL），
  `credential_code_from_payload` 解析 `code=`（兼容裸凭证码）→ 定位凭证 → 走与手动签到**完全一致**的四道校验。
- **签入即通知预约人**：`check_in` 成功后给 `host_user_id` 发「访客已到提醒」（下楼接待）。
- **预约人资格按角色**：`sys_role.visit_book_scope` ∈ `all`（默认）/ `no_vehicle` / `none`；用户多角色取**最严**
  （`host_book_policy`），无角色回落 `all`（存量行为不变）。三个建单入口统一走 `assert_host_can_book`：
  对外 H5 `apply` / 门户 `create_visit` / 内网 `POST /visitor/visits`（给了 `host_user_id` 才校验）→ 98019。
  角色管理页维护（`RoleList.vue` 新增「访客预约资格」列与表单项）。
- 迁移 `e12b3c4d5e6_visitor_frontdesk.py`（`down_revision = d12b3c4d5e6`）；`conftest.py` 已补两表 `_ensure_columns`。
- 前端：GuardBoard 顶部扫码条（`#toolbar` 槽，扫码枪回车触发）+ 手续状态列（`#cell` 分支 —— **ResponsiveTable 没有
  列名槽，列名槽是 ListTable 特性**）+ 门岗手续弹窗；VisitList 详情抽屉补手续信息；`Aim` 图标已登记 `icons.ts`。

### VIP 通行卡（0.86.0）

> 公司访客逻辑二期：办公室发放长期卡（期限可跨月、客户自持），门岗核验放行。**新表 `vis_vip_pass`**。

- **过期是读时状态**：库里只有 `active/suspended/revoked`，`valid_to < now` 即出参 `expired`（与计量 statusHint 同套路）。
- **`apply_list_filters` 有内建「status 单独放行」**（`status != all` 即叠加等值条件）—— `status=expired` 视图必须用
  `_StatusStripParams` 把 status 参数对过滤器隐藏、由路由自行下推条件，否则恒空集（0.86.0 踩过的坑）。
- 核验 `POST /visitor/vip-passes/verify`（**`visitor:visit:checkin`**，不新增核验权限码）：不抛错，返回 `{pass, reason}`；
  事件写 `vis_access_log`（`zone_enter` / `denied`，`credential_no` 位记 VIP 编号）；黑名单命中 → 高级别预警。
- 证件号密文域 `vis-vip-idno`（与访客单 / NDA / 黑名单分隔）；编号 `visitor_vip`（VP 前缀）；
  表登记 `_PURGE_TABLES`；权限 `visitor:vip:{list,create,edit,delete}` 入 `VISITOR_PERMS`；
  菜单 `menu.vipPasses` → `visitor/VipPassList`（首列入口 + 右侧抽屉，0.73.0 范式）。

### 货运车辆登记（0.87.0）

> 公司访客逻辑三期（双墩路大门）：发货人 H5 登记 → 司机证件/手机门卫留存（车辆不得直接入园）→
> 收货人带车入园 → 离场。**新表 `vis_freight`**（迁移 `g12b3c4d5e6`），业务逻辑在 `visitor/freight.py`
> （内网 + 对外共用），对外路由 `visitor/freight_public_router.py`（前缀 `/public/freight`，main.py 挂载）。

- 状态机 `registered → escorted → left`（registered 可 cancelled）；**接车前置闸门**：证件与手机都已留存
  才允许 `escort`（`freight.escort` 硬校验，公司规则）。
- 门岗动作（deposit/escort/leave）复用 `visitor:visit:checkin`；列表/代录/取消/删除走
  `visitor:freight:{list,create,edit,delete}`（入 `VISITOR_PERMS`）；事件写 `vis_access_log`
  （`credential_no` 位记货运单号）。
- 司机证件号密文域 `vis-freight-docno`；接收人解析与访客被访人同口径（98016/98017，不做独立校验端点）；
  登记成功通知接收人「货运车辆待接车」。
- 对外 H5：`/v/freight`（登记）+ `/v/freight/my`（查询/取消），入口在 `/v` 首页；令牌本机
  `bs.freightTokens`（`freightTokens.ts`）。`Van` 图标已登记 `icons.ts`。

### HR L1 组织与人事（B10-1）

> 对应《人力资源管理模块功能说明》**L1 基础人事**。组织架构与员工主数据是其余所有域的地基 ——
> 部门树决定审批链解析（`DEPT_LEADER` / `SUPERVISOR_CHAIN` 走 `sys_dept.parent_id`），
> 员工在职状态决定 B9 授权台账是否应当继续生效。

**单一写入口**：`sys_dept` 是**全站唯一的部门表**（B10-1 起扩 6 列：`dept_type` / `site_code` / `address` / `manager_id` / `effective_from` / `effective_to`），
**写入口只有 `POST/PUT /admin/depts`**（`admin:dept:edit`）；HR 域只提供**岗位**与**变更轨迹**，**不要新建部门表或第二个写入口**。
写 `manager_id` 时必须同步任职表 `sys_user_dept.is_leader`（`admin/org.py::apply_dept_manager`）—— 审批引擎的 `DEPT_LEADER` 读的是任职表。

**新表**（`app/modules/hr/models.py`，均已登记进 `maintenance/service.py::_PURGE_TABLES`）

| 表 | 基类 | 说明 |
| --- | --- | --- |
| `hr_position` | `BaseModel` | 岗位说明书 + `key_role`（技术/质量负责人、授权签字人等关键岗位）+ A/B 角（`primary_user_id` / `backup_user_id`） |
| `hr_employee` | `BaseModel` | 员工一人一档（`employee_no` 唯一；`user_id` 1:1 → `sys_user`，可空 = 未开账号） |
| `hr_employee_control` | `BaseModel` | 黑白名单（`control_type` = blacklist / whitelist） |
| `hr_employment` | `BaseModel` | 人事事务单据（单号前缀 `EM`）：入职 / 调岗 / 离职 / 返聘 |
| `hr_employment_event` | `AppendOnlyModel` | 人事事务变更轨迹（**只追加**） |
| `hr_delegate` | `BaseModel` | 代理人（AB 角，**不借账号**；委托人离岗自动 `expired`） |
| `hr_org_change` | `AppendOnlyModel` | 组织变更快照（**只追加**） |

**敏感个人信息**：`hr_employee.id_no` 以 AES-GCM 密文（`enc:` 前缀，域 `hr-employee-idno`，与配置密钥 / 签名密钥**域分隔**）落库；
出参一律掩码（`hr/employee.py::mask_id_no`，前 4 + `*`×(len-8) + 后 4）；
**明文唯一出口** `GET /hr/employees/{eid}/id-no`（权限 `hr:staff:idno`），**每次访问写 `sys_audit_log`**（action `hr_employee_idno_view`）。
证件号唯一性只能**解密后逐条比对**（密文不可 SQL 比对）。

**审批接入**：`registry.py::BINDINGS` 里的 `biz_type="hr_employment"` / `definition_code="hr_employment_approve"` / **`pass_through=False`**（人事事务不允许人工直通）。**别按「第几条」定位绑定** —— 后续批次会继续往 `BINDINGS` 末尾追加，按 `biz_type` 查。

**审批通过 ≠ 生效**：状态机 `draft→approving→approved→effective` / `rejected`；副作用**统一**由
`POST /hr/employments/{id}/effect` → `hr/employment.py::effect_employment()` 触发：

| 事件 | 副作用 |
| --- | --- |
| onboard 入职 | 建 `sys_user`（**自动生成**的初始密码明文**只在生效响应里出现一次**；HR 表单填的密码不回显）→ 按岗位 `position_type` 绑默认角色（`staff` → `biz_user`）→ 建主部门任职（`is_primary=1`）→ 回填 `hr_employee.user_id` → 同步 `sys_user.employee_no` / `hire_date` → `employ_status=probation` |
| transfer 调岗 | 更新 `hr_employee.dept_id/position_id` + `sys_user.dept_id/dept_name` + 主部门任职同步 |
| resign 离职 | **禁号**（`sys_user.status='disabled'`，**不删除**保 ALCOA 完整）+ **撤 MFA** + **撤销 B9 授权台账**（批量 `revoked` + 写 `hr_authorization_event`）+ **代理失效** + **清岗位 A/B 角** → `employ_status='resigned'`；**物理权限（门禁/钥匙/工牌）无对接 → 写「待现场确认」审计** |
| rehire 返聘 | 恢复原账号（`status='enabled'`，一人一号历史连续）+ `employ_status='regular'`；**不恢复授权**（能力须重新确认） |

前端四页：`src/modules/hr/pages/OrgStructureList.vue`（组织架构）/ `PositionList.vue`（岗位）/ `StaffList.vue`（员工档案）/ `PersonnelAffairsList.vue`（人事事务 + 代理人抽屉）。
人事事务页页脚**三按钮**：取消 / 保存草稿 / 提交审批（`v-permission="'hr:employment:submit'"`）+ 行内「生效」（`hr:employment:effect`）。

### 员工主数据单一真相源（0.31.0）

> `sys_user` 与 `hr_employee` 重叠 7 个业务字段，此前只同步 `employee_no` / `hire_date`，其余 5 个各写各的、会漂移 —— 审批链（`DEPT_LEADER` / `SUPERVISOR_CHAIN`）、工时归属与 B9 授权台账认的都是「人」，两侧不一致就认错人。**HR 档案是唯一真相源，账号侧同名列只是派生副本。**

- 派生字段 `hr/employee.py::DERIVED_USER_FIELDS` = `name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date`；**`status` 刻意不收敛** —— 账号状态（enabled / disabled / locked）由账号生命周期与人事事务（离职禁号 / 返聘恢复）维护，语义与档案 `status` 不同。
- `sync_user_redundant(db, emp)`：派生 6 列 + 由 `sys_dept` 派生 `dept_name` + `admin/org.py::sync_primary_membership`（审批引擎读的是任职表）。HR 建档 / 改档 / 人事事务生效都走它。
- `link_user(db, emp, user_id)`：绑定时**先补空再派生**（`_backfill_archive_from_account` 只填档案空字段，**不覆盖**档案已有值 —— 单点真相源不以丢数据为代价）；工号回填带唯一键保护（`hr_employee.employee_no` 的唯一索引**含软删行**，已被占用则不回填）；换绑 / 解绑清旧账号的工号与入职日期。
- **账号侧只读**：admin `PUT /admin/users/{uid}` 对已绑档案的账号**忽略请求体里的派生字段**（`job_level` / `status` / 角色 / 密码照常生效）；本人 `PATCH /auth/profile` 改电话 / 邮箱 → `63019`（`HR_ACCOUNT_DERIVED`）。出参 `employeeBound` / `employeeId`（`GET /admin/users`、导出、`GET /auth/profile`），前端「用户管理」与个人档案据此置灰。
- `PUT /admin/users/{uid}` 同时改为**合并语义**（`UserUpdateIn` 全字段可选，按 `model_fields_set`）：前端「启停用」只发 `{status}` 不再 422，也不再把姓名 / 部门 / 手机 / 邮箱 / 工号 / 入职日期重置成 schema 默认值。
- 组织架构维护**写穿到档案**：`PUT /admin/depts/{did}/members` 把主部门变更同步进 `hr_employee.dept_id` 并写一条 `hr_org_change` 快照。
- 数据迁移 `nr2b3c4d5e6_employee_master_data.py`（`down_revision = nq2b3c4d5e6`，纯数据、`downgrade()` 为空）：回填档案空值 → 档案派生到账号 → `dept_name` 派生 + 主部门任职对齐（软删的任职行**复活**，因为 `sys_user_dept` 唯一键 `(user_id, dept_id)` 不含 `deleted`，补插会撞键）+ 缺失任职补建。

### 七维分配与授权的资源引用（0.32.0）

> `task_assignment.resource_id` 是一条**多态列**（同一个 id 在不同维度指向不同表，既无外键也无存在性校验），前端又只提交 `resourceName` / `resourceCode` 两段纯文本、`resource_id` 永远是 NULL；`hr_authorization.scope_device_id` 是手敲数字。后果：排程「时段独占」按 `(dimension, resource_id)` 占用 → id 为空等于**不占资源**；B9-C3「派『机』要持有覆盖该设备的授权」**形同虚设**；手敲的设备 id 可以指向不存在的设备（fail-closed 下永远匹配不上 = 静默失效）。

**维度 → 主数据**（`app/services/resource_refs.py`，**跨域只读服务**，与 `sample_movements.py` 同规格：只读、不 commit）：

| 维度 | 主数据 | 编码列 | 名称列 |
| --- | --- | --- | --- |
| `person` 人 | `sys_user` | `username` | `name` |
| `equipment` 机 | `ast_equipment` | `equipment_no` | `name` |
| `material` 料 | `ast_item` | `code` | `name` |
| `vehicle` 样车 | `ast_prototype` | `code` | `name` |

`method` / `env` / `test` / `safety`（法 / 环 / 测 / 安）**没有主数据**，保持纯文本、**不接受资源 id**（给了 → `60024`，避免「在方法维度上挂了一个人员 id」这种静默错配）。

**核心口径**：

- `task_assignment` 新增四条**类型化引用列** `person_id` / `equipment_id` / `material_id` / `vehicle_id`（`task/models.py::MASTER_DIMENSIONS`）；读取一律走 `row.ref_id`（类型化列优先、回落 `resource_id` **兼容镜像**）与 `row.ref_linked` —— **不要再直接读 `a.resource_id`**（排程域 14 处已改）。
- **不建 DB 外键**：跨域引用（task → asset / auth）加外键会把回收站彻底删除与「一键清空」的删除顺序绑死 —— `ast_equipment` 在 `maintenance/service.py::_PURGE_TABLES` 里排在 `task_assignment` **之前**。存在性改由**写入时校验**（`task/extension.py::apply_resource` / `hr/authorization_router.py::_resolve_device`）。
- **编码 / 名称一律由主数据派生**，客户端传的 `resourceCode` / `resourceName` 被忽略（主数据维度）；换维度时先清空四条类型化列，不留上一维度的 id。错误码 `60022`（主数据维度必须选资源）/ `60023`（资源不存在或已删除）。
- **B9-C3 派工授权校验新建与编辑共用**：`task/process_router.py::_assert_assignment_auth` 读 `row.ref_id`（不读请求体），引用变更或状态进入 `allocated` / `confirmed` 时重跑 —— 编辑接口此前**完全没有**这道闸门。
- 候选下拉 `GET /task/assignment-options`（`task:assignment:edit` 或 `task:list` **任一**）/ `GET /hr/authorizations/options/devices`（`hr:authorization:list`）—— **挂在本域自己的权限上**，别让用户为了选台设备去要资产域权限。`options()` 排除已报废（`scrapped`）/ 停用（`disabled`）资源，但 `resolve()` **不过滤状态**（存量引用必须仍能解析）。
- `hr_authorization.scope_device_id` 写入 / 编辑即校验（`63020`），`scope_device_name` 由台账派生（截断 64）；**存量悬空 id 不做数据清洗** —— 置空等于把「限某设备」放宽成「不限设备」，那是**放宽权限**。
- 迁移 `ns2b3c4d5e6_assignment_resource_refs.py`（`down_revision = nr2b3c4d5e6`）：加 4 列 + 索引，按维度 `UPDATE ... JOIN` 只回填**未软删**主数据；`downgrade()` 先删索引再删列。

### 其余低危项收敛（0.33.0）

> 四类「两份真相 / 死代码」的历史遗留：任务分组字典两处拷贝、`sys_notify` 两种写法、客户方人员备案的死列、追溯「报告输出」与 `rpt_report` 的双记录。
> 另：`approval/registry.py` 里 `settlement` 的 `submit_from` 与 `invoice` 的 `model_path` 经勘察**已是修正后的状态**，本批次未改动。

- **`sys_notify` 唯一写入口 = `app/common/notify.py::notify()`**（新增 `create_by` 参数）：7 处直接 `db.add(Notify(...))` 已全部改走它（AI 每日摘要 / 审批结果通知 / 邮箱自助注册通知管理员 / 结算单待客户确认 / 审批待办提醒 / OA 催办 / 任务指派）。**新增通知不要再 import `admin.models.Notify` 直接写** —— 收件人去重、剔除操作者、flush 时机都在 `notify()` 里（`tests/test_lowrisk_cleanup_033.py` 有源码扫描用例守这条）。
- **任务类型 → 角色分组单一来源 = `app/services/task_groups.py`**（`TYPE_TO_GROUP` / `GROUP_CN` / `role_group_of`，跨域只读服务）：`task/extension.py` 重新导出（`ext.GROUP_CN` / `ext.role_group_of` 照旧可用），`project/service.py` 改为 import —— **不要在哪个域里再抄一份**，否则任务列表与项目甘特的分组会漂移。
- **`crm_partner_staff.visitor_id` 死列已删**（模型 / `_staff_out` 的 `visitorId` / 前端类型 / 迁移 `nt2b3c4d5e6_drop_partner_staff_visitor_id.py`）：全仓没有任何一处写入，出参恒为 null；访客预登记关联若要做，得先有真正的写入链路再把列加回来。
- **追溯「报告输出」节点必须关联本任务下真实存在的报告**（`app/services/report_refs.py` 只读解析 + `60025`）：不存在 / 已软删 / 属于别的任务 / 空号一律拒绝（报错里提示本任务现有报告号）；出参 `refId` / `refStatus` / `refLinked` 回显**报告的权威状态** —— 追溯行不再与 `rpt_report` 各说各话。非报告节点照旧接受自由文本。

### 企业微信审批移植（E1）

**源文档** `企业微信审批与组织数据技术文档.html`（仓库根，**含真实人员数据 → 不入库，已 gitignore**）。入库的只有脱敏后的 `backend/app/seeds/data/*.json`。

**数据落位（不新建组织表）**：

| 企微概念 | 落位 | 键 |
| --- | --- | --- |
| 11 部门 | `sys_dept` | `code = WC01…WC11`（**写入口仍只有 `POST/PUT /admin/depts`**，本批次只读种子） |
| 23 标签 | `sys_role` | `code = wc_tag_<slug>` —— **标签 → 角色的唯一通道，只做审批人来源，不绑菜单权限** |
| 40 人 | `sys_user` + `sys_user_dept` + `hr_employee` | `username = mock001…mock040`、`name = 模拟员工NN`、密码 `Mock@123456` |
| 39 模板（表单） | `oa_form` | `key = wc_<slug>`、`status=published`、`schema_json={"fields":[…]}`、`scope_json` |
| 39 模板（流程） | `approval_definition` + `approval_node` | `code = wc_<slug>_approve`、`biz_type = "oa"` |

**导入器** `app/seeds/wecom_templates.py::import_templates(db)`（由 `init_data.main()` 幂等调用）；报告脚本 `backend/scripts/wecom_import_report.py`。产物 `app/seeds/data/wecom_flow_packages.json`（39 个流程包）。

**控件映射**：企微 22 类 → `text/textarea/number/money/date/daterange/select/radio/checkbox/file/user/text_block/resource/table/formula/phone/location/attendance/hr_ref`。Contact 控件 `type=multi` → `user` + `multiple=true`；`mode=department` → `resource` + `resource=dept`。

**新增/变更的引擎能力**：

- 条件规则组 `{logic, rules[]}`（可嵌套）+ `between` 区间 + `in`/`empty`/`not_empty`（`approval/condition.py`、`oa/schemas.py::CONDITION_OPS`、前端 `ConditionEditor.vue`）。
- 节点类型新增 `executor`（办理节点，单人处理）。
- `approval_definition.options`（Text JSON，10 个流程通用选项）—— **未配置时保持既有行为**；`commentRequired` 让**通过**也必须填意见（`70003`）；`commentSignRequired` 要求**签名**（只作用于审批节点，办理节点走「办理意见必填」），签名随 `commentSignature` 提交并写入 `approval_record.payload.signature`。
- `approval_node.field_permissions`（Text JSON，`editable`/`viewonly`/`hidden`）—— `oa/service.py::instance_detail()` 按**当前待办节点**掩码：`hidden` 从 schema+data 剔除，`viewonly` 下发 `readOnly: true`。
- `oa_form.scope_json`（Text JSON，`depts`/`roles`/`users`）—— `GET /oa/catalog` 按当前用户过滤，空 = 全员可见。
- 公式支持 `SUM(表key.列key)` / `HOURS(字段key)`（后端 `oa/service.py::_extract_aggregates`；前端 `frontend/src/modules/oa/formLogic.ts` 的 `evalFormula`/`sumOfColumn`/`hoursOf` —— **两端语义必须一致**）。

**流程包（JSON 化）** schema `bizsys.flowpackage/v1`，实现 `app/modules/approval/packages.py`；4 个端点（`GET /approval/packages/export-all`、`GET /approval/definitions/{code}/package`、`POST /approval/packages/import`、`GET /oa/admin/forms/{id}/package`），权限 `admin:flow:export` / `admin:flow:import`；**导入幂等**（按 `code` / `form.key` upsert）。前端页 `src/modules/admin/pages/FlowPackageList.vue`（菜单 `menu.flowPackages`）。

**企微 op 编码推定**（文档未给语义，按 21 条条件文案交叉推定）：op1=eq / op2=gt / op3=lt / op4=gte / op5=lte / op6=between。**op2/op4 的 gt/gte 归属仅在恰好等于阈值时有差异**；2 处 op6 阈值缺失按条件标题重建（`reconstructed=true`）；1 处 op2 阈值不可知落 `gt 0`（`needs_review=true`）—— 详见 `docs/api-contract.md` E1 章节与导入报告。

**新增迁移（手写）**：`nc2b3c4d5e6_wecom_flow_upgrade.py`（`options` + `field_permissions`）、`nd2b3c4d5e6_oa_form_scope.py`（`scope_json`）。

### OA / TPCworkflow 完整设计器（0.15.2）

- **单一平台运行**：TPC 的表单/流程设计能力嵌入现有 `oa` 与 `approval`，不引入第二套组织、权限或待办。表单 schema 保留 `fields[]` 并新增 `sections[]`，字段增加 `props` / `sectionId` / `visible` / `printable` / `readonly`；历史表单和 URL 附件继续兼容。
- **35 类控件**：TPC 32 类控件 + `resource` / `attendance` / `hr_ref`。映射沿用 `input→text`、`date_range→daterange`、`checkbox_group→checkbox`、`user_picker→user`、`attachment→file`、`detail→table`。运行时共享 `OaControl.vue`，设计预览、申请、明细行和审批详情不得各自实现不同控件逻辑。
- **附件**：`oa/attachments.py` 负责类型/魔数/大小校验、UUID 存储、归属和下载鉴权；`oa_attachment` 先归上传人，提交或节点改单时绑定 `oa_instance`。不得退回 URL 文本占位，也不得允许任意 id 附件跨用户/跨单据引用。
- **配置表 / 流水 / AI**：`oa_record_set` + `oa_record` 区分公司与个人数据；`oa_serial_counter` 行锁发号；`oa_receipt_ocr` 只返回人工确认草稿，不自动写业务字段。公共日历只返回当前用户有权查看的同步事项。
- **流程节点**：新增 `INITIATOR` / `DEPT_LEADER_SPECIFIC`，节点 JSON `field_node_required` / `field_must_modify` / `notification_config`。审批改单只能修改当前节点 `editable` 字段，服务端重算公式、汇率与流程变量，并写 `edit` 时间线。`duplicateApproverMode` 去重依据 `approval_record`，不能依赖会被或签作废的任务状态。
- **Vue 响应式对象不可直接 `structuredClone`**：流程节点、字段和审批表单编辑统一用 JSON 可序列化深拷贝，避免 `DataCloneError`。
- **栅格与页面模板**：所有字段（含附件/明细）统一走 `fieldOps.ts::fieldSpanBasis`，运行时按视口自动选择桌面/移动栅格，禁止 CSS 再强制整行。表单设计器提供步进与宽度快捷键，图标选项复用 `icons.ts::iconRegistry`；全屏设计/提交页复用 `PageHeader` 与 `.bs-page`。
- **迁移**：`ni2b3c4d5e6_oa_tpc_form_parity.py` 新增 `oa_attachment` / `oa_record_set` / `oa_record` / `oa_serial_counter` 及上述 3 个节点列；四张 OA 新表均登记 `_PURGE_TABLES`。`nj2b3c4d5e6_partner_supply_categories.py` 将供应分类扩为 `varchar(255)` 多值。

### 知识与文档中心（B11）

> 覆盖「标准与方法库 / 体系文件 / 公司制度 / 设备操作说明 / 上墙看板 / 标志标识标牌」等企业文档共享场景。

**新域** `app/modules/knowledge/`（`kb_*` 前缀表）：

| 表 | 说明 |
| --- | --- |
| `kb_category` | **多级可定义**分类树（物化路径 `path=/1/3/`、`level`；改上级整棵子树重算；挂到自己的子孙下 → 94008） |
| `kb_space` / `kb_folder` | 个人空间 / 共享空间 + 文件夹树（文件夹可单独对外共享） |
| `kb_document` / `kb_version` / `kb_file` | 文档主表（作者 `owner_id` / 编辑者 `editor_ids`）+ 版本历史 + 物理文件登记 |
| `kb_permission` | **全站统一 ACL 授权表**（`resource_type` = space/folder/document/attachment/path + `subject_type` × `effect` allow/deny × `actions` 8 能力 CSV，空按 `perm` 档位展开；`propagate` / `expire_at`；0.100.0 扩 `resource_key` 等 4 列） |
| `kb_share_link` / `kb_link_log` | 外部分享链接 + 访问上传留痕（`kb_link_log` 是 `AppendOnlyModel`，**只追加**） |

**核心口径**：

- **在线预览在服务端抽文本**（`openpyxl` / `python-docx` / `pypdf`，前端**不引入新 npm 依赖**），按 `previewMaxChars` 截断。
- **上传格式与大小上限在系统管理区单独设置**：`GET/PUT /knowledge/settings` → `sys_config` 的 `knowledge.allowed_ext` / `knowledge.max_mb` / `knowledge.preview_max_chars`。`allowedExt` 传**空数组 = 清空配置 → 回落默认格式**（不传该键 = 保持不变）。
- **批量上传不整体回滚**：返回 `{total, success, items:[{ok,name,error}]}`。
- **版本回滚 = 以历史版本内容生成新版本**，历史不丢。
- **外部分享链接**：手机号 → 短信验证码 → `access` 令牌（Redis，**2 小时**）→ 浏览 / 上传；`access` 走**查询参数**（公开端点无 Authorization 头）。前端公开页 `/knowledge/share/:token` 是**免登录公开路由**（`guards.ts::PUBLIC_PREFIX_PATHS`）。
- **multipart 表单字段用 snake_case**（`space_id` / `folder_id` / `category_id`），**查询参数才用 camelCase**（`spaceId` / `categoryId`）—— 本仓惯例，别混。
- 错误码 `94001`–`94009`（`KNOWLEDGE_*`），已在 `app/core/response.py` 与 `frontend/src/api/types.ts` **双侧登记**。
- 前端页：`src/modules/knowledge/pages/` 下 `DocumentCenter` / `ShareLinkList` / `ShareAccess`；设置页 `src/modules/admin/pages/KnowledgeSettings.vue`。菜单组 `menu.knowledgeDocs` 挂在**经营与协同**分区下。

**微盘式文档中心（B12）**

> 用户要求「文档管理的导航和形式参考微盘设计；**分类管理不用做单独导航**（可选项，后期在企业门户展示相关制度文档时可用，在文件/文档管理区域不做必需）」。

- **左栏**（微盘式）：搜索框 / `文件`｜`分类` 两个页签 / 分组「最近查看·全部文件·我的空间·我分享的·置顶·共享（按部门分组）」/ 底部存储用量 + 「分类管理」「空间管理」入口。
- **主区**：标题 + 后退/前进（导航历史栈）+ `上传`（单个 / 批量）+ `新建`（文件夹 / 空间 / 分类）+ 列表 / 网格视图切换；表格列 **名称 / 最近更新 / 更新者 / 大小**，**子文件夹与文档混排**（子文件夹在前），文件夹带「外部可访问 / 限制成员权限」角标。
- **目录浏览端点** `GET /knowledge/browse`（`service.py::browse`）：一次返回 `{space, breadcrumb, stats, folders, documents}`；**可见口径与文档列表完全一致**（共用 `visible_document_where`）；子文件夹不分页、文档分页。
- **排序白名单** `BROWSE_SORTS` = `name` / `updateTime` / `size`。
- **空间置顶**：`kb_space.pinned`（迁移 `nf2b3c4d5e6_kb_space_pin.py`）+ `POST /knowledge/spaces/{sid}/pin`。
- **分类 / 空间管理不再是独立导航入口**：能力并入文档中心页面的抽屉（`modules/knowledge/components/CategoryManager.vue` / `SpaceManager.vue`）；分类树仍是多级可定义的，**留作后续企业门户展示制度文档的可选项**。
- **菜单下线机制**：种子 `init_data.py::REMOVED_MENUS` + `_retire_menus()` —— 逻辑删除菜单并**物理删除 `sys_role_menu`** 后把授权改挂到同权限码的新按钮上（`sys_role_menu` 不按 `deleted` 过滤，软删收不回权限）。**连带子项不区分按钮与页面**：目录下线前必须先迁空（见「导航结构治理（0.42.0）」的 `RETIRE_ONLY_IF_EMPTY`）。
- 权限码 `knowledge:category:list` / `:edit` / `knowledge:space:list` / `:edit` 改挂在 `menu.knowledgeDocuments` 的**按钮子项**（`knowledge-doc-category-*` / `knowledge-doc-space-*`）。
- **左右两栏的根容器必须显式 `flex-direction: row`**：页面根同时挂了 `.bs-page`（基类是 `flex-direction: column`）—— scoped 样式虽特异性更高，但**没写到的属性仍继承基类**。漏写会让左栏被纵向排列，且左栏的 `flex: 0 0 240px` 变成**高度**约束（被压成 240px 高、目录挤成一团），主区被挤到左栏下方。左栏内部：搜索 / 页签 / 页脚 `flex: none`，导航区是唯一可滚动段（`flex: 1 1 auto; min-height: 0; overflow-y: auto`）。


### 文件管理独立模块与统一 ACL（0.100.0）

> 「知识与文档中心」升级为顶层独立导航分区 **`FileManagement`（文件管理）**：文件中心（`KnowledgeDocuments`）、
> 权限管理（`FilePermissions` → `/knowledge/acl` → `knowledge/AclCenter`）、外部分享（`KnowledgeLinks`）、文件设置（`KnowledgeSettings`，
> `component_key` 仍为 `admin/KnowledgeSettings`）。**四个子菜单 `name` 均未改** → 既有角色授权保留；
> 原空目录 `KnowledgeDocs` 同时进 `REMOVED_MENUS` 与 `RETIRE_ONLY_IF_EMPTY`（迁空后下线）。

- **统一 ACL 引擎 = `app/modules/knowledge/acl.py`**（空间 / 文件夹 / 文档 / 业务附件 / `path` 五类目标共用，
  **不另建第二张 ACL 表**，`kb_permission` 是唯一存储）：
  - 8 能力 `browse/preview/download/upload/edit/delete/share/manage`；`row_actions` 在 `actions` 为空时按 `perm` 展开
    （read=浏览/预览/下载，edit=+上传/编辑，manage=全部）—— **旧规则零迁移兼容**。
  - 优先级：超管 → Owner（豁免 Deny 防死锁）→ 非 Owner **Deny 一票否决** → `editor_ids` → 就近 Allow（继承链近→远，
    `propagate=0` 不向下传、`Folder.inherit_perm=0` 切断继承）→ 默认策略（共享空间默认读受 `filehub.shared_default_read` 控制；
    `path` 与业务附件默认拒绝）。
  - **`service.py` 的权限函数只是薄封装委托 `acl`**（`visible_document_where` / `perm_of_document` 等），
    新代码不要再在 `service.py` 或 router 里另写权限判断；文档写操作按能力点检查 `edit` / `upload` / `delete` / `share`，
    下载检查 `download`（可预览不可下载靠这一条落地），删除权限规则用 `recycle.soft_delete` 进回收站。
  - **`_excl` / SQL 可见性拼接注意空集**：Deny 集合为空时必须返回 `sqlalchemy.false()`，**别返回原 stmt**
    （否则 `stmt & ~stmt` 恒假、列表全空）。ACL 查询缓存挂在 `db.info["_acl_user_ctx"]` / `["_acl_rules"]`，
    增删改规则后必须调 `acl.invalidate_cache(db)`。
- **业务附件（`sys_attachment`）接入统一文件中心**：`filehub_router.py`（同前缀 `/knowledge`，`main.py` 以
  `knowledge_filehub_router` 挂载）。`/filehub/items` 用 UNION ALL 合并知识库文档与业务附件（排除 `domain='knowledge'`），
  可见性 SQL 下推 = 上传者本人 OR 各域查看权限白名单 `ATTACHMENT_VIEW_PERMS` OR 显式 ACL Allow，且统一减去 Deny；
  预览/下载走 `/filehub/attachments/{domain}/{aid}/preview|download`（校验父单据未删 + `download` 能力）。
- **`path` 类型预置 NAS 规则**：`resource_key` 存规范化路径（`normalize_acl_path` 拒绝 `..` 与盘符混乱），
  `path_chain` 按父前缀逐级匹配；权限按路径段继承。接入 NAS 时只需把挂载目录配置到存储根目录，路径规则即刻生效。
- **存储根目录与双根兼容**：`app/common/attachments.py::current_storage_root(db)` 读 `filehub.storage_root`
  （缓存 15s + `_known_roots` 记录历史根），`abs_path` 按当前根 → 默认根 → 已知历史根顺序找第一个存在的文件 ——
  **切 NAS 根目录后老文件不丢下载**。保存设置后 router 调 `att.invalidate_root_cache()`；`POST /knowledge/settings/storage-test`
  真实写探针文件并 `statvfs` 读容量。
- **企业设置**（`knowledge/hub_config.py` 读写，全部落 `sys_config` 的 `filehub.*` 键）：存储后端 / 根目录、
  `shared_default_read`、`allow_external_link`（关 → 94012）、`allow_self_acl`（关 → 非 ACL 管理员授权报 94002）、
  外链默认有效期与档位（`ShareLinkIn.perm/expire_days` 传 `None` 时由 `create_link` 取此默认值）、
  个人空间配额 `quota_enabled` + `personal_quota_mb`（超限 94010）、下载/预览审计开关（在 router 下载/预览端点检查）。
- **权限码与角色**：`knowledge:acl:{list,edit,inspect}` 挂在 `FilePermissions` 及其按钮上（**不要另建菜单重复挂码**）；
  `biz_user` **不**自动获得 `knowledge:acl:*` 与 `knowledge:setting:*`；新增角色 `file_admin`（`data_scope=all`）。
- **错误码 `94010`–`94013`** 已双侧登记。测试 `tests/test_filehub_acl.py`（改 `sys_config` 必须在 `finally` 恢复，
  并走 `settings_svc.set_value` 以失效 Redis 开关缓存）。

### 全站统一回收站（B11）

**所有删除动作都有回收体系**。核心设计：**业务表仍用 `deleted` 标记逻辑删除，不新增列**（116 张 `BaseModel` 表 + `AppendOnlyModel` 表根本没有 `deleted`）；删除人 / 删除时间 / 保留期到期时间统一记在**登记表 `sys_recycle_bin`**（一张表管全站）。

- 实现：`app/common/recycle.py`（`track` / `soft_delete` / `restore_entry` / `purge_entry`）+ `app/modules/recycle/`（router + models）。
- **保留期**走 `sys_config` 的 `recycle.retention_days`（默认 **180 天**，`GET/PUT /admin/recycle/settings` 可改）；保留期内 `POST /admin/recycle/{id}/purge` 一律拒绝 → **30006**。
- 端点：`GET /admin/recycle`（列表）/ `GET /admin/recycle/modules`（按模块统计）/ `GET|PUT /admin/recycle/settings` / `POST /admin/recycle/{id}/restore` / `POST /admin/recycle/{id}/purge`。权限 `admin:recycle:list` / `:restore` / `:purge` / `:setting`。前端页 `src/modules/admin/pages/RecycleBinList.vue`（系统管理 → 回收站）。
- **新增删除动作时**：把 `obj.deleted = 1` 换成 `recycle.soft_delete(db, Model, obj, user=current, module="...", resource="...", restore_fields={...})`（**改名让位**的表要传 `restore_fields`，如用户名改成 `#del{id}`）。
- 错误码 `30006`–`30009`（`RECYCLE_*`），双侧登记。

### 全站统一附件（0.30.0）

> 此前 7 个域各自实现附件（合同 `ctr_contract_attachment` / 往来单位 `crm_partner_attachment` / 报告 `rpt_file` / OA `oa_attachment` / 反馈 `fb_attachment` / 知识库 `kb_file` / AI 知识库 `ai_knowledge.attachment_path`），校验强度、删除语义、下载响应头、归属鉴权四套口径互不一致。0.30.0 收敛为**一张多态归属表 + 一个公共模块**。

**表 `sys_attachment`**（模型在 `app/common/attachments.py::Attachment`，**不在任何模块域下**，`alembic/env.py` 需显式导入）：

| 列 | 说明 |
| --- | --- |
| `domain` + `id` | **复合主键**（物理列序 `PRIMARY KEY (id, domain)` —— MySQL 要求自增列是某个索引的**首列**，把 id 排第二直接 1075）。按域保留存量 id，既有引用零改动 |
| `owner_type` / `owner_id` | 多态归属：`contract` / `customer` / `report` / `oa_instance` / `feedback` / `kb_document` / `ai_knowledge`；空 = 尚未绑定（先归上传人） |
| `ref_type` / `ref_id` | 二级引用（反馈回复截图 `feedback_reply`） |
| `storage_dir` / `storage_name` | `uploads/<storage_dir>/<storage_name>`，`storage_name` 必须是 `<uuid4hex>[.ext]` |
| 其余 | `file_name` / `ext` / `content_type` / `size` / `sha256` / `category` / `remark` / `sort_no` / `extra`(Text) + 审计四列 + `version` + `deleted` |

**核心口径**：

- **不建外键**：外键会让回收站的 `_purge_children` 反向扫描、把 7 个域绑死在一张表上。「删父即删附件」由各域注册的回收站钩子承担（合同 / 客户 / 文档），**父单据被删后附件下载一律 `10002`**。
- **校验统一**：扩展名白名单 + **内容魔数**（jpg/png/gif/webp/bmp/pdf/zip/rar/7z 验魔数；OOXML 必须是含 `[Content_Types].xml` 的 ZIP；OLE2 验 8 字节头；txt/md/csv/rtf/wps/et/dps 无签名，**跳过不拒**）。伪装扩展名 → `10001`。
- **存储名守卫**：非 uuid 形态的 `storage_name` 一律按「文件不存在」处理（`STORAGE_NAME_RE`），杜绝 `../` 穿越。
- **下载统一**：`FileResponse` + `Content-Disposition` + `X-Content-Type-Options: nosniff`；只有 `INLINE_TYPES` 内的类型允许 `inline=True`。
- **删除统一**：软删走 `recycle.soft_delete`（`meta={"domain": ...}`）且**不删盘**；文件在回收站彻底删除时由 `PURGE_HOOKS["sys_attachment"]` 清理。`recycle.COMPOSITE_KEY_TABLES` 让复合主键行可恢复 / 可彻底删除。
- **绑定鉴权**：绑定时拒绝他人上传的附件（`bind` 校验归属），前端不得跨用户引用附件 id。
- 模块 API：`create` / `save_upload` / `get` / `require` / `list_of` / `map_of` / `bind` / `base_out` / `file_response` / `soft_delete` / `purge_attachment`。
- 迁移 `nq2b3c4d5e6_unified_attachments.py`（`down_revision = np2b3c4d5e6`）回填 7 个来源、逐域校验行数一致后删旧表旧列；`downgrade()` 重建旧表并搬回。**端点路径、权限码与出参形状全部未变**，前端零改动。
- **未纳入（仍是列存路径，勿当成已统一）**：招投标报名 / 投标附件（`procurement/tender_router.py` + `portal/router.py` 的 registrations）、门户 `portal/service.py::save_upload`、用户头像。

### AI 能力

三层结构：

1. `app/services/ai.py::gateway_chat(db, feature=..., messages=..., user=...)` — **唯一出网入口**。统一处理功能开关（`ai.feature.<name>`，默认开）、配额（`ai.quota.user_daily_calls` / `user_daily_tokens` / `global_daily_tokens`，0=不限）、脱敏（`ai.masking.level`）、用量日志 `ai_usage_log`（success/error/fallback 三态、token、成本估算，**用独立 session 写库，业务回滚也保留日志**）、tenacity 重试。绕过它直接 httpx 调用等于绕过开关/配额/脱敏/审计。
2. `app/services/prompts.py` — 提示词注册表，key=feature 名（`report_assist` 拆成 `.conclusion` / `.proofread` / `.completeness`），带 `version`，**代码拥有、只读**，前端只展示预览。
3. `app/services/masking.py` — 脱敏分级 `off | standard | strict`，只作用于出网 prompt 文本，不改库内数据；`hr_prefill` `oa_prefill` `flow_anomaly` `daily_digest` `assistant` `knowledge` 强制至少 standard。

`app/modules/aicenter/` 是 AI 中心（用量/统计/功能开关/配额/脱敏级别/模型单价/提示词预览/知识库/自然语言问数/每日摘要/全局助手）。自然语言问数只允许命中白名单意图（`nl_query.py` 的 `DOMAINS`），由服务端映射到手写聚合 SQL，**禁止自由 SQL**。

**模型连接（端点 / API Key / 模型 / 视觉模型 / 超时 / 出网域名白名单）自 0.22.0 起在 AI 中心维护**：`GET/PUT /admin/ai/connection`（权限 `admin:ai:settings`，实现复用 `settings/service.py::ai_out` / `update_ai`，与 `GET/PUT /admin/settings` 的 `ai` 块是**同一份 `sys_config` 数据**）；出参只回 `apiKeySet`、**永不回明文 Key**，更新写审计 `ai_connection_update` 且 **`detail` 不含 Key**。前端入口是 `AiSettings.vue` 顶部的「模型连接」卡片，**「系统设置」不再有 AI 卡片** —— 别把连接配置再加回系统设置页。

各业务域的 AI 辅助在模块内 `ai_*.py`（`approval/ai_assist.py`、`approval/flow_suggest.py`、`oa/ai_prefill.py`、`oa/ai_anomaly.py`、`hr/ai_prefill.py`、`task/ai_sample_ocr.py`、`finance/ai_invoice_ocr.py`、`procurement/ai_price_ref.py`、`procurement/ai_tender.py`），统一形态：服务端组装并截断上下文 → 解析 JSON 并白名单归一 → 返回**草稿**。**AI 结果一律不自动落库，必须人工确认**。

### 变更日志（Keep a Changelog）

- **单一数据源 = 仓库根目录 `CHANGELOG.md`**（代码拥有、随版本走；镜像内由 `deploy/backend.Dockerfile` 的 `COPY CHANGELOG.md` 提供）。后端**只解析不改写**：`app/modules/admin/changelog.py::parse_changelog`（按 mtime 缓存，改文件即时生效）。
- 端点 `GET /admin/changelog`（**仅需登录**）：返回 `currentVersion` / `latestVersion` / `latestDate` / `releases[{version, date, sections[{type, items[{text, children}]}]}]`。分类 `added`/`changed`/`deprecated`/`removed`/`fixed`/`security`，未登记的分类原样透传（前端回退显示原名）。
- 前端页面 `src/modules/admin/pages/ChangelogList.vue`（菜单 `menu.changelog` → `/admin/changelog`，权限 `admin:changelog:list`，挂在「系统管理 → 系统与审计」）；分类徽标走 i18n `admin.changelog.type.*`。
- **版本号四处必须一致**：`CHANGELOG.md` 顶部版本 == `Settings.app_version` == `frontend/package.json` == `backend/pyproject.toml`（**含 `backend/uv.lock` 的 `bizsys-backend` 版本**，否则 `uv sync --frozen` 失败），版本号严格递减 —— 由 `tests/test_changelog.py` 在 CI 断言。
- **每次功能性变动都要在 `CHANGELOG.md` 顶部追加条目**（与代码同一次提交），分类按 Keep a Changelog 六类选。

### 客户端 IP（反向代理链）

- 应用跑在**容器 nginx 之后**（nginx 前面还有一层对外网关 `portal.hmvic.cn`），`request.client.host` 只是 **TCP 对端地址**（nginx / 网关容器的内网 IP）。审计日志、登录日志、NDA 签名绑定要的是**真实客户端 IP** —— 一律走 `app/core/client_ip.py::client_ip(request)`，**不要直接写 `request.client.host`**（全仓 13 处已替换）。
- 取值逻辑：**跳数模式**（默认）从 `X-Forwarded-For` 右侧往左数 `TRUSTED_PROXY_HOPS` 跳（默认 `2` = 网关 + 容器 nginx；链比跳数短时取最左一条，局域网直连场景结论不变）；配了 `TRUSTED_PROXY_CIDRS` 则改按**网段**判定（从右往左跳过受信任代理网段，优先于跳数）；回落链 = `X-Real-IP` → TCP 对端。`TRUST_PROXY_HEADERS=false` 或 `TRUSTED_PROXY_HOPS=0` = **不采信任何代理头**。
- nginx 侧**已配好** `X-Real-IP` / `X-Forwarded-For`（追加语义 `$proxy_add_x_forwarded_for`）—— **不用改 nginx**；但**网关侧必须用追加语义**（`$proxy_add_x_forwarded_for`，不要 `$http_x_forwarded_for` 原样透传），否则链首可被客户端伪造。
- 三个环境变量由 `deploy/docker-compose.yml` 透传给后端容器（`deploy/.env` 可覆盖），改完 `docker compose up -d backend` 生效；口径详见 `deploy/DEPLOY.md` 与 `docs/api-contract.md`。

### IP 属地（离线 ip2region）

- 审计日志 / 登录日志在 IP 旁边展示**属地**（省 / 市，字号更小）：`backend/app/core/ipgeo.py::resolve_region(ip)` → 属地文案（回环→「本机」，内网/保留地址→「内网」，公网如「安徽省 宣城市」，查不到→空串）。
- **数据源是离线库**：`backend/app/core/data/ip2region_v4.xdb`（v4 格式，~10.6MB，随仓库入库）+ vendored 纯 Python 绑定 `backend/app/core/ip2region/`（上游 `lionsoul2014/ip2region` 的 `binding/python`，Apache-2.0/MIT 双许可，同目录 `LICENSE.md`）。**不引入 pip 依赖、不访问外网**。
- **属地在读取时计算，不落库** —— `sys_audit_log` 是只追加的（BEFORE UPDATE/DELETE 触发器），落库属地要回填历史行 → 不可行；读取时算（内存向量索引 + 二分查找，µs 级 + `lru_cache`）顺带让**历史记录立即就有属地**，也不用给审计表加列 / 加迁移。新增展示属地的接口一律在出参里拼 `ipRegion`，**不要往审计表加属地列**。
- 出参口径：`GET /admin/audit-logs`（列表 / 证据详情 / 导出都含 `ipRegion`）、`GET /admin/login-logs`（`sys_login_log` 此前**没有任何查询端点**，本次新增，沿用 `admin:audit:list` 权限，不另设权限码）。

### 模型中心（0.34.0 起，塑车云脑功能规格原生重建）

> 架构、红线与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。
> **不整合、不移植**：塑车云脑只作功能规格，代码 / `data/ops.db` / 原生 JS 前端都不搬，**不做数据导入**；
> `塑车云脑/` 目录永不入库（`.gitignore` + CI 检查 `git ls-files 塑车云脑` 非空即失败）；
> 其 9 个测试账号（`admin`/`pm01`/`clay01`/…）**不得种子化** —— 种子只建 8 个 `mc_*` 角色、**不建用户**。

**统一单据状态机** `app/common/transitions.py`（跨域基建）：

- `Edge(src, dst, action, label, label_key, perm, need, need_labels, guard, guard_code)` · `Flow(code, model, label, field, states, edges, doc_no_field)`；
  各域在自己的 `flows.py` 里声明 `Flow`，经 `approval/wiring.py::install()` **显式幂等注册**（不靠模块级 import 的隐式副作用）。
- 两个统一端点：`GET <资源>/{id}/transitions`（前端 `components/flow/TransitionBar.vue` 按 `allowed` 置灰、
  `reason='need_fields'` 时弹 `NeedFields.vue` 补齐必填）· `POST <资源>/{id}/transition`（请求体 `modelcenter.schemas.TransitionIn(action, values)`）。
- **`apply_transition` 顺序固定**：校验边 → 权限 → `need` 必填 → guard → 写 status/version → `db.flush()` → `publish(DocumentStatusChanged)`；
  **不 commit、不写审计**（事务边界与 `audit.record` 归 router）。
- **入口权限宽、边权限严**：入口用 `require_any_perm(*该 Flow 全部边权限 + "<域>:<资源>:transition")`，具体那条边的权限仍由 `apply_transition` 单独校验。
- `need` 字段既校验也**写回对象同名列**（没有该列就只校验不落库）；`values` 是自由字典（不走 `CamelModel` 别名），
  **列名与 camelCase 别名双收**（`reject_reason` / `rejectReason`），归一只在 `apply_transition` 这一处做。
- **状态值一律英文码**，中文只做标签（`modelcenter/status_canon.py` + `tests/test_status_canon.py` 机械校验）。
- 错误码 `67001`–`67007`（`MC_TRANSITION_*` / `MC_FLOW_NOT_REGISTERED` / `MC_STATUS_LABEL_MISSING` / `MC_TRANSITION_ENGINE_BOUND`）。

**项目报价** `project/quote_router.py`（与 `project/router.py` **同前缀分文件**，prefix `/project`）：

- 新表 `prj_quote` **独立于**销售域的 `sales_quotation`（客户报价 / 打印 / 邮件 / AI 完全不动）。
- **报价不取单号**：单据标识 =「项目 + 版本号」，版本号唯一性由 service 校验（`99107`）。
- **合计一律服务端算**（`(labor+fixture+part)×rateLabor + cnc×rateCnc + material+outsourced+other`），`QuoteIn` 刻意**不含 `totalAmount`**。
- **编制人不得自批**：`99105`（`PROJECT_QUOTE_SOD`）—— 0.34.0 在 `approve` 边的 guard 里判，**0.35.0 起挪到审批钩子
  `project/flow_handlers.py::on_quote_approved`**（`registry.apply_result` 裸调用钩子 → 违规整笔审批回滚，fail-closed；
  判定发生在审批时、不是提交时）。
- `/quotes/counts` 必须声明在 `/quotes/{qid}` 之前。
- 费率卡 `GET/PUT /project/rate-cards`：**目录派生自工艺模板工序行 `work_catalog` 并集**，未配置行 `id=0` / `configured=false`；
  保存按 `(category, name)` upsert，**`hourRate` 与列名 `hour_rate` 双收**（router 传的是 `model_dump()` 的 snake_case）。
- 工艺模板 `GET /project/templates` / `/{code}`：种子数据（`app/seeds/process_templates.py`，3 模板 32 行，幂等）。
- 错误码 `99104`–`99111`，双侧登记。

**统一信封的一处修正（影响全站）**：`core/route.py::_is_wrappable` —— FastAPI 0.143 对**带返回注解**的端点
（如 `def ping() -> dict`）序列化后产出的是**普通 `Response` + `media_type=application/json`**，不是 `JSONResponse`；
旧判定（只认 `JSONResponse`）会让这类端点**静默绕过信封**，前端按 `code === 0` 拆封拿到裸 dict 直接崩。
现在按「非流式 + JSON 媒体类型 + 有 body」判定，同时**带 `Content-Disposition` 的响应一律原样放行**
（文件下载 —— 流程包导出正是 JSON 媒体类型的下载，包信封会破坏内容）。

**菜单口径**：`ProjectQuotes` / `RateCards` / `ProcessTemplates` 与「项目」**平级**挂在业务中心下
（`Projects` 是 leaf 菜单，`SideNavItem` 只渲染 `dir` 节点的子项）；导航结构断言（`tests/test_batch_a.py`、
`tests/test_batch_e_nav.py`）已同步，`migrate_nav_zones.py` 仍须跑。

**0.35.0 项目核心**（评审 / WBS 排期与进度 / 成本归集 / 结项；迁移 `nv2b3c4d5e6_mc_project_core`；0.36.0 起 head 为 `nw2b3c4d5e6`）：

- 新表 5 张：`prj_review` · `prj_review_item` · `prj_task_progress_log` · `prj_cost_ledger` · `prj_closure`，
  已登记 `_PURGE_TABLES`（子表在前）与 `recycle.py::DELETED_AS_ID_TABLES`（`prj_review` `(project_id, round_no, deleted)`、
  `prj_closure` `(project_id, deleted)`）。
- 4 个同前缀 router：`project/{review,wbs,cost,closure}_router.py`（prefix `/project`，都在 `main.py` 挂 `/api/v1`）。
  **静态路径必须声明在 `/{id}` 之前**：`/reviews/counts`、`/closures/counts`、`/closures/gates`、`/costs/summary`。
- **engine-bound 边**：报价 `submit`/`approve`/`reject` 与结项**全部三条边**都是 `Edge(engine_bound=True)` ——
  人工 `POST …/transition` 报 `67007`、`GET …/transitions` 不输出；前端「提交审批」是独立按钮走 `POST …/submit`。
  **评审的 `close` 边是普通边**（评审不是审批单据，不进审批引擎）。
- `registry.py::BINDINGS` 19 → **21**：`project_quote`（`project_quote_approve`）与 `mc_project_closure`（`mc_closure_approve`），
  均 `pass_through=False`；两个流程定义**随种子落库**（各 2 级顺序审批），否则功能开箱即不可用。
- **结项门禁是注册表**（`project/gates.py::register_gate`）：本批内置 `wbs_done`（**无 WBS 行 = 未通过**）与 `review_closed`；
  **未注册的门禁不出现在出参里**（没有数据 ≠ 已通过）—— S5 落地 `prj_shipment` 后注册 `shipment_signed` 即可，端点与前端零改动。
  `submit` **先过门禁（`99119`）**再 `registry.submit_flow`。
- **自动单据也是注册表**（`project/autodocs.py`）：构造器由单据所属域登记，**未登记 → `pending` 而非 500**；
  幂等靠构造器 `exists`；**显式 `docTypes` 覆盖每行自己的 `auto_docs`**。
- **排期**（`project/gantt.py`）：固定工期优先 → 柔性按权重分摊 → **最多压缩 3 轮** → 前推 `ES = max(前置 EF)+1` →
  跨度短于窗口时拉伸一次；**已有 WBS 且未传 `replace` → `99121`**（不悄悄抹掉现场进度）。
- **成本口径**：只有 `source_type='manual'` 行可人工改删（否则 `99117`，出参 `editable` 直接告诉前端）；
  `baseline` = `source_type='quote'`，`actual` = 其余；成本表**没有 `status` 列**（前端不下发 `status`）；
  成本**永不与 `fin_settlement` 合并**。
- **评审闭环**：轮次 `open → closed`（`close` 边带「无未关闭意见」守卫）；意见关闭**必须填 `closeEvidence`**；
  **已关闭的轮次即证据** —— 改 / 删 / 新增意见 / 重开意见一律 `99113`。
- 错误码 `99112`–`99121`，双侧登记。
- 前端：`project/pages/{ReviewList,ReviewDetail,CostLedgerList,ClosureList,ClosureDetail}.vue` +
  `project/components/ReviewItemTable.vue`；深链 `/project/reviews/:id` `/project/closures/:id`。
  **只有结项是审批单据**（页脚「保存草稿 + 提交审批」），评审 / 成本只有「保存」。

**0.36.0 数模资产与 MES 执行**（迁移 `nw2b3c4d5e6_mc_digitalasset_mes`，`down_revision = nv2b3c4d5e6`；0.37.0 起 head 为 `nx2b3c4d5e6`；**只建表、不扩列**）：

- 新域 2 个、四件套齐全：`app/modules/digitalasset/`（`das_asset_file` / `das_cam_toolpath` / `das_scan_check`）与
  `app/modules/mes/`（`mes_clay_batch` / `mes_clay_material` / `mes_work_order` / `mes_change_request` /
  `mes_am_job` / `mes_coat_job` / `mes_kitting` / `mes_outsourcing`），各带 `flows.py` / `guards.py`；
  `mes/flow_handlers.py` 放审批钩子。11 张表已登记 `_PURGE_TABLES`（子表在前）与 `recycle.py::DELETED_AS_ID_TABLES`。
- **台账九件套** `modelcenter/ledger.py::register_routes(router, lg)`（`Ledger` dataclass + `perm(action)` / `transition_perms`）：
  `GET {path}` · `GET {path}/counts` · `GET {path}/meta`（`{flow, states, options, fields}`）· `POST {path}/export` ·
  `POST {path}` · `GET/PUT/DELETE {path}/{rid}` · `GET {path}/{rid}/transitions` · `POST {path}/{rid}/transition`；
  **静态路径声明在 `/{rid}` 之前**。**这只是 HTTP 装配，不是元数据驱动的台账引擎** —— 业务规则全在各域
  `service.py` 的显式函数里（`create` / `update` / `guard_delete`），状态机在 `flows.py`，联动在 `wiring.py`。
- 四个只收敛「无业务含义」的小工具：`modelcenter/fieldspec.py`（未知字段**直接拒**、必填缺失**一次性汇总**、
  `select` 白名单 + `blocked` 硬拒）· `numbers.py`（取号**逐号试探**，最多跳 200 个已占用号）·
  `refs.py`（硬引用 / 软引用；`probe=True` 指向后续批次的表 → **表不存在按纯文本放行**，不 500）· `crud.py`。
- **不建外键**：11 张表对项目 / 物料 / 人员 / 供应商 / 数模的引用全是字符串软引用，存在性由**写入时校验**；
  TEXT 列**不带 DEFAULT**（`nullable=True` + 应用层 `default=""`）；唯一键一律含 `deleted`。
- **取号口径**：`asset_id` 不传自动取 `AF` 号、**编辑时允许改**（带唯一性校验）；`toolpath_no` 与 `material_grade`
  **手填必填**；其余单号创建自动取、**更新时 `values.pop` 不允许改**。
- **4 个守卫**把「文案承诺了但实现没做」的校验落地：刀路行程/碰撞/过切三项必须都是 `pass`（`68002`）·
  机台计量超期禁开工（`69004`，`ast_calibration` 由 S4 落表 → **表不存在降级放行**）·
  **首件未判定禁完工**（`69004`，**只看已落库的行**，请求里带不算数）· 喷涂放行单必须是 `pass`（`69004`）。
- `registry.py::BINDINGS` 21 → **22**：`mc_change_request`（`mc_change_request_approve`，`pass_through=False`，
  `submit_perm=mes:changeRequest:submit`）。**批准副作用挂 `on_approved` 钩子、不走 `DocumentStatusChanged`** ——
  `apply_result` 发布事件用的 `biz_type` 是**绑定名** `mc_change_request`，与 `flow.code = mes_change_request`
  不是同一个键，订阅永远匹配不上。钩子抛异常 = 整笔审批回滚（fail-closed）。
- **16 条联动**（`modelcenter/wiring.py::SUBSCRIPTIONS`）：开关键 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`；
  **写库 = critical、纯通知 = 非 critical**（`publish` 已对非 critical 做 SAVEPOINT 隔离，**不要手写 SAVEPOINT**）；
  收件人按**岗位**（`recipients.py::notify_by_role`），「谁有该操作权限」才用 `notify_by_perm`。
  幂等：刀路下发只动 `first_piece_result` 为空的工单 · 成本行**先查后插**（`prj_cost_ledger` 无唯一索引）·
  齐套就绪按 `status='effective'` 的 BOM 批量建工单（判重 `(project_no, part_no)`，引用不到 `ast_item` 的子件**跳过并计入清单**）。
  **外协回厂 → 来料检验草稿**走 `register_inspection_draft_builder` 延后装配（S4 落 `qms_inspection`；未登记 → 降级为只发通知）。
- **数模文件不走统一附件**（GB 级 + 版本链 + 校验和）：落 `uploads/digital_asset/`，**软删不删盘**，
  回收站彻底删除时由 `recycle.register_purge_hook("das_asset_file", …)` 清盘，`_PURGE_UPLOAD_DIRS` 已登记 `digital_asset`。
  上传 `POST /digitalasset/asset-files/upload`（multipart **snake_case**：`file` / `asset_id` / `revision_no`，
  `digitalasset:assetFile:edit`）**只允许草稿行**、扩展名白名单 + 大小上限走 `settings`、流式读超限即中断并删半截文件、
  回填 `file_name` / `file_size_mb` / `checksum_sha256`；下载 `GET /digitalasset/asset-files/{rid}/download`
  （`digitalasset:assetFile:export`）**路径必须落在数模目录内** + `nosniff`。
- 错误码 `68001`–`68005`（数模）/ `69001`–`69005`（MES），双侧登记。
- 前端：共享件 `components/ledger/{LedgerPage.vue,util.ts,options.ts}`（由 `GET {path}/meta` 驱动字段与枚举；
  `util.ts` 有单测）+ 11 个列表页 + `digitalasset/components/AssetFileUpload.vue`；
  i18n 新增 `digitalasset.json` / `mes.json`（**域名即根** → 运行时键 `mes.workOrder.action.start`，与 `Edge.label_key` 对齐），
  命名空间 27 → **29**。

**0.37.0 质量体系与资产运维**（迁移 `nx2b3c4d5e6_mc_quality_asset`，`down_revision = nw2b3c4d5e6`；0.38.0 起 head 为 `ny2b3c4d5e6`；**只建表、不扩列**）：

- 新域 `app/modules/quality/`（`qms_inspection` / `qms_controlled_doc` / `qms_nonconformity` / `qms_capa` /
  `qms_internal_audit` / `qms_kpi`，prefix `/quality`）+ 资产运维 `app/modules/asset/{maint_models,maint_router,maint_service}.py`
  （`ast_maint_order` / `ast_calibration` / `ast_fixture` / `ast_software_license` / `ast_plate_log` / `ast_turntable_job`，
  **asset 域第 5 个同前缀 router**，prefix `/asset`）。12 条状态机在各自 `flows.py`；**入参不走 Pydantic schema** ——
  台账字段规格（`GET {path}/meta` 下发）由 `modelcenter/fieldspec.py` 统一校验，与 0.36.0 同口径。
  **不新建组织 / 公司 / 权限表**：人员取 `sys_user`、设备取 `ast_equipment`、供应公司取 `crm_customer`。
- **12 张表里 11 张进 `_PURGE_TABLES`**，`qms_controlled_doc` **刻意不清空** —— 体系文件登记册（现行版本 / 谁批准 / 发放范围）
  是客户审厂与内审的证据，登记进 `RETAINED_AUDIT_TABLES` 与 `recycle.py::PURGE_PROTECTED_TABLES`。
  它**不发号**（`doc_no` 手填），不登记进清空清单不会造成单号计数器归零撞唯一键。12 张全进 `DELETED_AS_ID_TABLES`。
- **读时状态（库里没有列）**：校准 `statusHint` ∈ `valid`/`due_soon`/`overdue`、软件许可 `statusHint` ∈
  `active`/`renew_due`/`expired`（30 天阈值，`maint_service._due_hint`）、工装 `lifeRate`（百分比，可 >100；
  `life_uses <= 0` → `null`）+ `lifeHint` ∈ `ok`/`near_limit`/`over_limit`。**别给这三张表加状态列** ——
  `ast_calibration.status` 只有 `active`/`void`（台账生命周期），超期是算出来的（`tests/test_status_hint.py` 守这条）。
- `registry.py::BINDINGS` 22 → **23**：`mc_controlled_doc`（`mc_controlled_doc_approve`，`pass_through=False`，
  `submit_perm=quality:doc:submit`，`submit_from=("draft",)`），流程定义**随种子落库**；
  `submit`/`approve`/`reject` 三条边 `engine_bound=True`（人工流转一律 `67007`），
  `on_approved` 只**补空**的批准日期、不覆盖文控员已填的值。
- **联动 16 → 26**（`modelcenter/wiring.py::SUBSCRIPTIONS`）：E09 检验判定且处置 ∈ {退货 / 让步接收 / 报废} →
  **自动生成 NCR**（幂等）· 外协回厂 → 来料检验草稿（`register_inspection_draft_builder` 由质量域登记，
  0.36.0 的延后装配在此收口）· 各单据状态通知。
- **7 个守卫**：不合格处置必填 · CAPA 未验证通过不可结案（`91004`）· 保养开始日期不得晚于完成日期 ·
  工装超额定使用次数不可验证投用（只能报废）· 转台作业所用平台不得停用 · 被引用的平台 / 工装禁删（`97013`）·
  机台计量超期禁开工 / 复工 / 解冻（`69004`）。
- `modelcenter/refs.py`：`fixture` / `doc` **去掉 `probe`**（表已落地 → 硬引用，阻断 `scrapped` / `void`），
  新增 `work_order`（阻断 `frozen`）/ `plate`（阻断 `disabled`）/ `equipment`（阻断 `scrapped`）/ `ncr`。
- 错误码 `91001`–`91005`（质量）/ `97012`–`97016`（资产运维），双侧登记。
- 前端：`api/quality.ts` + `api/asset.ts` 追加 6 个客户端 · 12 个列表页 ·
  `asset/components/{CalibDueBadge,LifeBar}.vue` · `quality/components/{DispositionTag,Capa8dPanel}.vue`（8D 只读）；
  **`LedgerPage.vue` 的列 `slot` 透传只对显式声明 `slot` 的列生效**（既有页面行为不变）；
  `options.ts` 的 `label` / `fmt` 把表格里的枚举码渲染成译文；i18n 新增 `quality.json`（命名空间 29 → **30**）+
  `asset.json` 追加 6 块 + `menu.json` 追加 14 键。
- 菜单：`ModelCenter → McQuality`（6 叶子）与「生产资源 → `AssetMaint`」（6 叶子），**本批已跑 `migrate_nav_zones.py`**。

**0.38.0 EHS / 交付发运 / 系统集成 / 门户项目进度**（迁移 `ny2b3c4d5e6_mc_ehs_delivery_portal`，`down_revision = nx2b3c4d5e6`；0.39.0 起 head 为 `nz2b3c4d5e6`；**只建表、不扩列**）：

- 新域 `app/modules/ehs/`（prefix `/ehs`，`ehs_env_record` / `ehs_oven_record` / `ehs_chemical` /
  `ehs_waste_record` / `ehs_energy_record` / `ehs_destroy_record`；文件 `__init__ models service router flows guards flow_handlers`，
  **没有 `schemas.py`** —— 入参走 `modelcenter/fieldspec.py`，与 0.37.0 质量域同口径）；
  交付 `project/{shipment_router,shipment_service}.py`（`prj_shipment`，prefix `/project` 同前缀分文件）；
  集成 `app/modules/integration/` 本批新增 `{models,schemas,router}.py`（`intg_link` / `intg_job`，
  prefix `/integration`；`__init__` / `adapters` / `notifier` 是既有文件，**不加 `service.py`** —— 保持该域既有例外）。
  6 + 1 类台账走 `modelcenter/ledger.py` 九件套。
- **9 张表里 8 张进 `_PURGE_TABLES`**，`ehs_destroy_record` **刻意不清空**（登记 `RETAINED_AUDIT_TABLES` +
  `recycle.PURGE_PROTECTED_TABLES`）—— 销毁留痕是合规证据；它发 `DS` 单号但取号走 `next_unique_no` 逐号试探，
  保留行不会撞唯一键。`ProjectShipment` **必须排在 `Project` 之前**（它对 `prj_project` 有**真外键**，其余 8 张不建外键）。
  `intg_job` 进 `PURGE_PROTECTED_TABLES` 但**不**登记 `DELETED_AS_ID_TABLES`（无业务唯一键，失败后可重试多次）。
- **销毁单走审批引擎**：`registry.py::BINDINGS` 23 → **24**（`mc_destroy_record` / `mc_destroy_approve`，
  **`pass_through=False`** —— 销毁不可逆）。`submit`/`approve`/`reject` 三条边 `engine_bound=True`（人工流转一律 `67007`）；
  **批准只是许可** —— 实际销毁是人工边 `execute`，带 `ehs/guards.py::witness_required` 守卫：
  **只读已落库的 `witness`**（不在 `need` 里，请求里偷带不落库、不算数），缺则 `92004`。
  驳回后走人工边「退回修改」回 `draft` 再重新提交。流程定义**随种子落库**。
- **危化品低库存不给状态列**：`ehs_chemical.status` 只有 `normal` / `disabled`，低库存是读时算出来的 `statusHint='low'`
  （现存 < 安全库存），库里**没有** `status_hint` 列 —— 与 0.37.0 校准 / 许可 / 工装同一口径。
- **第三道结项门禁**：`project/gates.py` 现内置 `wbs_done` / `review_closed` / **`shipment_signed`**
  （项目下至少一张 `signed` 发运单；**没有发运单 = 未通过**）。发运 `pending → shipped → signed`（+`void`），
  **不接审批引擎**（对客户的交付动作，签收由客户 / 现场回填）；自动单据构造器
  `register_builder("shipment", …)` 在 `wiring.install()` 里登记。
- **集成本期只留桩**：适配器全部未启用（`adapterReady=false`）、连接默认 `disabled`、登记任务恒 `queued`，
  执行只发生在 `POST /integration/jobs/{jid}/retry`（仅 `failed`/`queued` 且 `attempt < maxAttempts`，**失败也留痕**：先 commit 再抛）；
  **任务没有 DELETE**（对外推送的留痕，失败原因本身要保留）；`POST /integration/jobs/{jid}/stub` 结果永远带 `{"stub": true}`。
  种子 `_seed_intg_links` 按 `link_key` 幂等，**不覆盖**管理员改过的 `status` / `endpoint`。
- **门户只给「进度」、不给「经营」**：`portal/deps.py::require_partner_scope("project")`，4 个端点
  `GET /portal/mc/projects` · `/mc/projects/{pid}` · `/mc/projects/{pid}/milestones` · `/mc/shipments?projectId=`，
  一律按 `partner_user.customer_id` 过滤；无 `project` 范围或跨客户一律 **`96009`**。出参**白名单**：
  项目（进度 / 起止 / 当前版次，**状态不下发中文标签**）· 里程碑（**只回 `milestone != 0` 的门禁行**）· 发运单（排除 `void`）。
  **报价 / 工时 / 成本 / 费率 / 内部评审 / 客户与供应商主数据 / `mes_*` / `ehs_*` 永不下发**；
  门户列表信封是 `{items, total}`（无 page/size）→ 门户页面**不用** `ListTable` / `useListPage`。
  4 个菜单行在 `init_data.py::HIDDEN_MENUS`（只承载权限点）。
- **联动 26 → 29**（全部**非 critical** —— 通知失败不该回滚已发生的业务动作）：发运签收 → 提醒 PM 可提结项 ·
  废弃物处置 → 通知 · 销毁执行 → 通知。
- 错误码 `92001`–`92005`（EHS）/ `93001`–`93002`（集成）/ `99122`–`99124`（发运）/ `96009`（门户 `project` 范围），双侧登记。
- 前端：`api/ehs.ts` · `api/integration.ts` · `api/project.ts` 追加 `shipmentApi` · `api/portal.ts` 追加 4 个 mc 函数 ·
  9 个内部列表页 + 3 个门户页（`portal/pages/{McProjectList,McProjectDetail,McShipmentList}.vue` + `hasScope('project')` 导航）；
  i18n 新增 `ehs.json` / `integration.json`（命名空间 30 → **32**）+ `project.json` 的 `shipment` 块 +
  `portal.json` 的 `mc` 块 + `menu.json` 追加 16 键。**状态 / 动作译文必须与后端 `Edge.label` / `STATE_LABELS` 逐字一致** ——
  `TransitionBar` 优先用前端 `labelKey`，两份真相会让按钮文案与后端口径不一致。
- 菜单：`ModelCenter → McEhs`（6 叶子）· `McDelivery → Shipments` · `McIntegration → IntgLinks / IntgJobs`，
  **本批已跑 `migrate_nav_zones.py`**。

**0.39.0 平台能力（第六批收官）**（迁移 `nz2b3c4d5e6_mc_scan_log`，`down_revision = ny2b3c4d5e6`，**当前 head**；**只建一张表、不扩列**）：

- 新表只有 `mc_scan_log`（继承 `AppendOnlyModel`：无 `deleted`/`version`/`update_*` 列，接口层**刻意不提供** PUT/PATCH/DELETE）。
  唯一键 `(kind, ref_no, due_date)` 是幂等键；登记 `recycle.PURGE_PROTECTED_TABLES` + `maintenance.RETAINED_AUDIT_TABLES`，
  **不进 `_PURGE_TABLES`、不进 `DELETED_AS_ID_TABLES`**。
- **六类扫描**（`modelcenter/scan.py`，`WARN_DAYS = 30`）：`calibration_due` / `license_due` / `loan_overdue` /
  `maint_delayed` / `capa_overdue` / `doc_due`。**「扫描留痕」与「当前风险」是两套口径** ——
  `run_scan` 写留痕（什么时候发现过），`live_counts` **现算**（现在还有没有风险；四类同集合，
  **只有保养工单会把已标记 `delayed` 的也算进去**）。校准 / 许可 / 受控文件的有效期一律读时算（`statusHint`），扫描**不改状态**。
  落库副作用只有两处：`ast_prototype_loan.overdue`（全量重算，改期/归还后自动清）、
  `ast_maint_order.status → delayed`（补兜底 `delay_reason` + 发 `DocumentStatusChanged`，
  所以**不再**为 `maint_delayed` 单独发通知）。通知按 `mc_*` 岗位**一类一条汇总**。
- **调度器**（`modelcenter/scheduler.py`）：cron 08:00、Redis 日锁 `mc:scan:daily:{YYYYMMDD}`（TTL 24h）、
  **Redis 不可用即 fail-closed**、失败释放锁 + `logger.critical` + 独立 session 写审计 `mc_daily_scan_failed`、
  复用 `BACKUP_ALLOW_NO_LOCK`（**不另造开关**）、`start()` 吞异常不影响主服务。`main.py` lifespan 改为 `try/finally` 启停两个调度器。
  手动 `POST /modelcenter/qc/scan` **不抢日锁**。
- **13 个端点**（`modelcenter/router.py`，prefix `/modelcenter`，**无任何 `/{id}` 路径参数**）：`GET /ping` · `/flows`（仅登录）·
  `GET /bi/summary` · `/bi/cost`（`modelcenter:bi:view`）· `POST /bi/cost/recalc`（`project:cost:recalc`，空 `projectId` = 全部）·
  `GET /views/{project-lifecycle,quality,resource-cost}` · `GET /qc/{summary,orphans,duplicates,scan-log}` ·
  `POST /qc/scan`。**本批无新错误码**。
- **台账关联记录机制（0.78.0，列表查看统一 · 后续改造④）**：`GET /modelcenter/related?kind=&id=` +
  `modelcenter/related.py::register_related(kind, perm, resolver)` —— 各域登记「某类台账的关联记录」，
  **未登记的 kind 返回 `registered=false`**（`LedgerPage` 的 `relatedKind` prop 接入，未登记不渲染关联区）；
  resolver 失败只降级为空（增强面不拖垮主详情）。已登记（0.78.0 首批 + 0.80.0 第二批）：
  `das_asset_file`（版本链/刀路/扫描比对）、`mes_work_order` / `mes_change_request`（关联任务）、
  `qms_capa` / `qms_nonconformity`（CAPA↔NCR 双向）、`qms_inspection`（任务+报告）、
  `ast_maint_order`（维保设备）、`ast_turntable_job` / `ast_plate_log`（转台↔平台双向）、
  `ehs_energy_record`（用能设备，0.81.0）、`ast_metrology_instrument`（证书/计划/豁免/核查/不确定度）、
  `ast_calibration_plan` / `ast_calibration_cert`（→所属器具）、`ast_crm_batch`（→领用记录，0.82.0）、
  `das_cam_toolpath` / `das_scan_check`（→所属数模，0.83.0）。
  **后续批次按域继续登记**（EHS / 计量 / 交付…），登记函数在 `wiring.install()` 显式调用（幂等）。
- **BI 不新造口径**：成本逐项目一律调 `project/service.py::cost_summary`（基线 `source_type='quote'`），成本**永不**与 `fin_settlement` 合并；
  口径文案由服务端下发（`caliber` / `caliberEn`），**前端不写死**。**重算只补齐、不覆盖**：
  工单完工行金额 0 是占位、人工核过价的行不许被改回 0；外协验收行以单据 `price` 为权威、就地更新；报价基线只补缺失。
  状态标签单一来源 = `project/flows.py::PROJECT_STATUS_LABELS` / `TASK_STATUS_LABELS` + `status_canon.label_of` + 各域枚举表。
- **数据质量只读**（`modelcenter/qc.py`）：**21** 条 `ORPHAN_CHECKS` + **2** 条 `DUPLICATE_CHECKS`，**不清洗、不合并**
  （置空 `hr_authorization.scope_device_id` 等于**放宽权限**）；每条诊断都包 SAVEPOINT，表不存在只标 `skipped`/`error`，**接口不 500**。
  成本台账的重复行检查**刻意只看非人工来源**。
- **联动 29 → 32**（S6 三条全部**非 critical**）：`prj_shipment → shipped` · `ehs_chemical → disabled` · `project → closed`。
- 菜单 `ModelCenter → McAnalytics`（`menu.mcAnalytics`，5 叶子 `BiSummary` / `LifecycleView` / `QualityView` /
  `ResourceCostView` / `QcCenter`）；`project:cost:recalc` 挂在项目域 CostLedger 的按钮 `project-cost-recalc`。
  **一个权限码只能挂一个菜单** —— 成本归集明细与幂等重算因此并入 `BiSummary`（`modelcenter:bi:view` 已被它占用）。
  **本批已跑 `migrate_nav_zones.py`**。

### 全站导航优化四批（0.40.0 ~ 0.43.0）

| 批次 | 版本 | 做了什么 | 迁移 |
| --- | --- | --- | --- |
| N1 检索层 | 0.40.0 | 侧栏搜索框 / `pinyin-pro` 拼音与首字母 / `nav.json` 别名消歧 / 访问频次排序（`useNavSearch.ts`） | 无 |
| N2 收藏 + 角色预设 | 0.41.0 | `ShortcutBar` 与侧栏「我的常用」**合并为一个收藏夹**（上限 20）；角色级导航预设（`nav.preset.<role_code>` 落 `sys_config`，独立端点，**不并进 `RoleIn`**） | `o2b3c4d5e6_nav_pref_widen` |
| N3 结构治理 | 0.42.0 | 系统管理 21 页 → 3 组 + AI（新建 `SysAudit`）、模型中心新建 `McChange`；**只改 `parent` 与顺序** | 无 |
| N4 员工任务入口 | 0.43.0 | 工作台「我今天要做的」四段聚合 + 三条深链；`QuickLinks` 改吃收藏夹 | 无 |

**N4「我今天要做的」**（`GET /workbench/my-work`，**仅登录**，新域 `app/modules/workbench/`，**不建表**）：

- 四段：审批待办（`approval:view`）/ 我负责的任务（`task:list`）/ 指派给我的工单（`mes:workOrder:list`）/ 待我处理的检验（`quality:inspection:list`）。
  **无权限的段不返回**（不是空数组）；每行带服务端下发的 `link`，前端不做跳转规则判断。
- **口径单一来源 = `app/services/my_work.py`**（跨域只读服务：只读、不 commit、模型函数内导入）。
  `aicenter/digest.py::collect_todos` 已改为调用它（保留 `running_only=True` / `due_within_days=3` 的收窄）——
  **别在别处再抄一份待办谓词**。
- **工单 / 检验按 `username` 命中**（`operator_id` / `inspector` 存账号不是 id）；任务 `overdue` 读时现算、不落库；
  `statusText` 由 `status_canon.label_of` 派生（不下发裸码）。
- **检验段收 `pending` + `inspecting`**（`judged` 不收）—— 派给我还没开工的单同样在等我。
- 深链：审批 `TodoList.vue` 认 `?instanceId=`（`GET /approval/tasks?instanceId=` **只对 todo 页签生效且仍限定本人**）；
  台账 `LedgerPage.vue` 认 `?id=`（**只做加法**，无 query 时行为不变，对全部台账页生效）；任务走既有 `/task/tasks/:id`。

### 资产计量与校准（B1a，0.45.0）

> 来源：`资域智管系统` 计量子域选择性移植。设计见 [`docs/metrology-design.md`](docs/metrology-design.md)；
> 接口见 `docs/api-contract.md` 的「0.45.0 资产计量与校准」。

**新文件**（`app/modules/asset/`）：

| 文件 | 职责 |
| --- | --- |
| `metrology_models.py` | 8 张表：`ast_resource` / `ast_resource_event` / `ast_metrology_instrument` / `ast_calibration_plan` / `ast_calibration_cert` / `ast_metrology_agency` / `ast_calibration_exemption` / `ast_strong_inspect_standard` |
| `metrology_service.py` | 周期 / 到期 / 版本 / 送检 / 完成 / 预警 / 自动停用 / OCR |
| `metrology_router.py` | `prefix="/asset"`；证书定制端点 + 3 个 Ledger（器具/计划/机构）+ 动作端点 |
| `metrology_flows.py` | 器具 / 计划 / 机构 3 条状态机（**只有这 3 条**） |
| `metrology_jobs.py` + `metrology_scheduler.py` | 每日 08:10 计划逾期 + 超期停用（Redis 日锁，fail-closed） |
| `resource_registry.py` | 设备 / 固定资产 → `ast_resource` 单向同步（**不反向写专业域表**） |

**核心口径**：

- **单一数据源**：计量数据以 `ast_metrology_instrument` + `ast_calibration_cert` 为准；
  `ast_calibration` 迁移时一次性回填，端点保留 CRUD 供兼容（菜单隐藏），B5 再收敛。
- **资源编码 = `code or legacy_code`**：B1 阶段 `code` 为 NULL（B2 才生成 17 位码）；
  迁移回填 `instrument.resource_code = ast_calibration.asset_no`（历史 MES 匹配值）。
- **证书修订 = 新建版本**：`version = max+1`（含软删行）、旧行 `is_latest=0`、`prev_version_id` 指向旧行；
  `PUT` 只改说明性字段，编号/版本/日期/结论/器具变更一律 `97018`。
- **自动停用一条策略**：只处理 `qualified/limited`，跳过 `check` 类、免校、资源已删/报废；
  资源状态 ∈ {repairing, to_repair, sealed, to_accept, to_calibrate, renovating, to_scrap, scrapped}
  或有效豁免单时跳过。强检**只提高预警级别**，不另开停用路径。
- **通知归属**：临期/逾期由 `modelcenter/scan.py` 每日 08:00 统一发送；计量页「一键提醒」只是人工补发；
  `metrology_jobs` **不发同类提醒**。不发邮件/短信。
- **附件**：证书文件走统一附件（`domain="metrology"`）；旧 `legacy_file_path` 只读，仅允许
  `settings.upload_dir` 内的相对路径。
- **权限**：`asset:metrologyInstrument:*` / `asset:metrologyPlan:*` / `asset:metrologyAlert:*` /
  `asset:metrologyAgency:*`；证书库复用 `asset:calibration:*`。`biz_user` 的 `asset:` 批量授权**排除
  `asset:metrology`**；`mc_equipment` 与新增 `metrology_admin` 持有。
- **前端**：`asset/MetrologyInstrumentList` / `MetrologyPlanList` / `MetrologyCertList` /
  `MetrologyAlertList` / `MetrologyAgencyList`；`LedgerPage` 新增 `ref_select`（`components/ledger/refOptions.ts`）。
  i18n 全部在 `asset.json`（不新增命名空间）。

**B1b（0.46.0）—— 期间核查 / 不确定度 / 标准物质 / 溯源链**：

- 新表（`metrology_b1b_models.py`，由 `metrology_models.py` import）：`ast_check_template` /
  `ast_check_record` / `ast_uncertainty_record` / `ast_uncertainty_component` / `ast_crm_batch` /
  `ast_crm_issue` / `ast_trace_node` / `ast_trace_edge`；迁移 `r2b3c4d5e6_metrology_compliance`。
- **期间核查**：`|实测-参考|/SDR` 自动判定（<=0.8 pass / <=1 deviate / >1 fail）；
  偏差必须 `PUT /check-records/{id}/close` 填处置措施才能闭环。
- **不确定度**：A/B 分量 `u_i=|值/除数|×灵敏系数`、`u_c=sqrt(Σu_i²)`、`U=u_c×k`；
  状态机 `draft/reviewing/effective/void`，走 `transitions` 端点。
- **标准物质**：批次效期分级（7/30/90 天）+ 安全库存；领用 **复核人 ≠ 领用人**，
  通过才扣库存；未通过不改库存。
- **溯源链**：层级固定 `instrument(1)→org(2)→std(3)→national(4)`，**边只能连相邻层级**，
  同一节点只保留一条 `primaryEdge`；`/trace/chain` / `/trace/integrity` / `/trace/import-certs`。
- **扫描**：`modelcenter/scan.py` 新增 `crm_expiry` / `check_overdue`，扫描类型 6 → 8；
  BI `live` 与 `qc/summary` 同步为 8 类。
- 前端新增 `MetrologyStrongList` / `MetrologyCheckList` / `MetrologyUncertaintyList` /
  `MetrologyCrmList` / `MetrologyTraceList`；菜单「计量与校准」共 10 页。

**B2 资源总控 / B3 资产合规（0.47.0）**：

- **资源总控**：`resource_models.py`（`ast_resource_code_seq` / `ast_resource_alias` / `ast_asset_category`）+
  `resource_code.py`（17 位 7 段码 / 别名 / 跨域同步）+ `resource_router.py`（prefix `/asset`）。
  统一码 `属性1-大类2-小类2-公司2-部门2-年份4-序号4`，段内流水走 `ast_resource_code_seq` 行锁；
  旧码自动登记别名；`POST /resources/sync` 把物料/工具/工装/软件/危化品/样件同步进注册表（幂等）。
  分类 216 条种子在 `app/seeds/data/asset_categories.json`（无个人数据）。
- **资产合规（B3）**：`compliance_models.py`（检测任务 / 影响追溯 + 明细 / 安装验证 / 改装单）+
  `compliance_service.py` + `compliance_router.py` + `compliance_flows.py`。
  **检测登记即拦截**：设备停用 / 计量停用 / 超期 / 限用越界 → `97025`，**blocked 行先落库**
  （router 在 97025 时 commit 再抛）。**报告签章前置闸门**在 `report/service.py::sign_seal`
  （`assert_report_usable`，fail-closed）。证据包 `GET /asset/evidence/{rid}` 返回 JSON（不生成 PDF）。
- 前端：`ResourceConsole`（库存与资产 → 资源总控）· `MetrologyDetectionList` / `MetrologyImpactList` /
  `MetrologyLifecycleList`（计量与校准下）。

**B5 收敛与现场作业（0.48.0）**：

- **旧 `ast_calibration` 收敛为只读归档**：写端点（建 / 改 / 删 / 导出 / 流转）全部下线，
  只留 `GET /asset/calibrations` · `/counts` · `/{rid}`；状态机 `ast_calibration` 与状态词表删除
  （出参 `statusText` 走 `maint_service.CALIBRATION_STATUS_CN`，带 `archived=true`）；
  前端孤儿页 `CalibrationList.vue` 与 `calibrationApi` 删除。**表与数据保留**（未回填的存量行仍可查）。
- **MES 守卫的旧表回落刻意保留（只读）**：迁移只回填 `deleted = 0` 且 `asset_no` 非空的行，
  删回落等于对被整组跳过的机台**放开超期开工**（fail-open），与合规闸门 fail-closed 口径相反。
- **旧证书文件导入统一附件**：`POST /asset/metrology/certificates/import-legacy`（批量，逐条 SAVEPOINT）
  与 `/{cid}/import-legacy`；读字节 → 扩展名白名单 + 魔数（与上传同口径）→ `att.create`；
  **原文件不删**（`legacy_file_path` 继续作审计线索）、已有附件幂等跳过。
- **标签二维码**：`GET /asset/resources/{rid}/qr`（SVG，不过信封），载荷是**短链**
  `{对外地址}/asset/scan?code={编码}`；地址只取服务端配置（`ASSET_LABEL_BASE_URL` → `PORTAL_BASE_URL` →
  请求地址），**不采信 Origin / Referer**。生成实现收敛到 `app/common/qr.py`（`visitor/qr.py` 转出）。
- **扫码直达**：`GET /asset/scan/{code}` 一物一档摘要，**必须登录**（不出免登录公开版）。
- **扫码盘点**：`ast_resource_check` + `ast_resource_check_item`（`ZD` 取号，`draft→counting→done`），
  Ledger 九件套 + `GET /{rid}/items`（只读现算 summary）+ `POST /{rid}/scan`。
  **建单即快照、范围建后不可改**；只有 `counting` 能扫码（97013）；**重复扫幂等**；
  **范围外记 `extra`**；解析不到 97026、范围空 97027。结盘副作用（置 `missing` + 写资源事件 + 通知）
  挂 `modelcenter/wiring.py` 订阅（**写库 → critical**，联动 32 → 33、critical 5 → 6）。
  盘点**不改资源状态、不写库存**（与 `ast_count` 仓库物料盘点分工不同，别合并）。
- 前端：`ResourceCheckList`（库存与资产 → 资源盘点）· `AssetScan`（静态路由 `/asset/scan`，
  入口在资源总控页头，不占菜单）。

**B6 证书复核 + 电子签名（0.49.0）**：

- `ast_calibration_cert` 扩 11 列（`status` / `flow_instance_id` / `reject_reason` /
  `reviewed_by_id` / `reviewed_by` / `reviewed_at` / `review_comment` /
  `review_content_hash` / `review_signature` / `review_sign_alg` / `review_sign_version`）；
  状态机 `ast_calibration_cert`（`draft → approving → effective / rejected`，三条边全部
  `engine_bound`）+ 绑定 `metrology_cert_review`（`pass_through=False`，定义随种子落库）。
- **归档即生效**：建证书时 `_apply_cert` 已回写器具，复核是**第二道眼睛**、不是生效前置
  （既有预警 / 自动停用闭环不受影响）；**驳回才撤销效力**（最新版本 → 器具停用 + 资源计量状态回写
  + 资源事件），**不做「驳回自动回滚器具日期」**（那等于悄悄改历史）。
- 通过写 B9 电子签名（签与验共用 `metrology_service.cert_sign_payload`），
  **复核人 ≠ 录入人**，违规整笔审批回滚（`97028`，fail-closed）。
- 副作用挂在绑定的 `on_approved` / `on_rejected`（`asset/metrology_flow_handlers.py`）——
  `apply_result` 发的 `DocumentStatusChanged` 用绑定名，与 `flow.code` 不是同一个键。
- 存量证书迁移回填 `effective` 且**不写复核痕迹**（`reviewedBy` 为空）—— 不伪造历史。
- `registry.py::BINDINGS` 24 → **25**（`metrology_cert_review` / `metrology_cert_review_approve`）。
- 前端证书库新增「复核状态」列与「提交复核」行操作（仅 `draft`）。

### 已知坑

- **复核签名的时间必须按秒落库**（0.49.0）：`reviewed_at` 是 MySQL `DATETIME(0)`，
  签名载荷里做了 `replace(microsecond=0)`，**写库前也要先抹微秒** ——
  否则「签的时候带微秒、读回来没有」必然验签失败（`signatureValid` 恒 false）。
- **证书复核只对最新版本撤销效力**（0.49.0）：`on_cert_rejected` 里 `if not row.is_latest: return` ——
  器具状态由最新版本决定，旧版本被驳回只记意见。
- **证书修订绝不能原地改行**（0.45.0）：`ast_calibration_cert` 同号每次修订**新建一行**
  （`version = max+1`，**含软删行**），旧行 `is_latest=0`；`PUT /certificates/{id}` 只允许改
  不确定度 / 限用范围 / 机构名 / 备注，编号 / 版本 / 日期 / 结论 / 器具变更一律 `97018`。
  资域原实现把 `prev_version_id` 指向自身，移植时已修正（`tests/test_metrology_http.py` 守这条）。
- **`ast_calibration` 自 0.48.0 起是只读归档**：写端点已下线、状态机已删，**新代码不要再往旧表写**，
  也不要把状态机加回来。MES 守卫按「机台有器具行 → 只认器具；没有 → 回落旧表（只读兜底）」，
  **回落刻意不删**（删了等于 fail-open）。
- **自动停用只有一条策略**（0.45.0）：`metrology_service.enforce_stop` 处理 `qualified/limited`，
  跳过 `check` 类、免校、资源已删/报废；资源状态 ∈ {repairing,to_repair,sealed,to_accept,to_calibrate,
  renovating,to_scrap,scrapped} 或有效豁免单时跳过。**别再照资域加第二条强检红线**（会误伤维修设备）。
- **`calibration_due` 的源已切换到器具台账**（0.45.0）：`modelcenter/scan.py` 谓词为
  `deleted=0` + `next_date <= today+30` + `status in (qualified,limited)` + 资源未删/未报废；
  `pending/stopped` 不进临期预警。临期/逾期通知只由这个每日扫描发；`metrology_jobs` 只做逾期标记与停用。
- **资源编码取 `code or legacy_code`**（0.45.0）：B1 阶段 `ast_resource.code` 为 NULL（B2 才生成 17 位码）；
  `refs` / 选项 / MES 守卫 / 迁移回填一律用复合值；`resource_code` 的存量值是
  `ast_calibration.asset_no`。
- **`resource_id` 不建外键**（0.45.0）：`ast_equipment` / `ast_asset` → `ast_resource` 是单向同步索引，
  域表仍是真相源；设备/固定资产删除时资源走 `recycle.soft_delete`（`deleted=id`），
  历史器具仍可通过 `resource_id` 追溯。
- **`LedgerPage` 的 `ref_select` 是前端提示**（0.45.0）：后端 `fieldspec` 按 `text` 校验 + `ref` 硬引用；
  值仍是业务编码，不是数据库 id。新增 ref 时先在 `refs.KINDS` 与
  `components/ledger/refOptions.ts` 两处登记，否则下拉为空。
- **`biz_user` 的 `asset:` 批量授权必须排除 `asset:metrology`**（0.45.0）：否则计量页与提醒
  会默认落到全体业务员；计量归 `mc_equipment` / `metrology_admin`。**一个权限码只能挂一个菜单** ——
  证书库复用既有 `Calibrations` 菜单（`asset:calibration:*`），不要另建第二个证书菜单。
- **标准物质领用表的列名是 `status`，不是 `review_status`**（0.46.0）：它要进 Ledger 九件套，
  `counts` / `out_base` 依赖 `model.status`；出参同时给 `reviewStatus` / `reviewStatusText`
  供页面使用。**别再新增 `review_status` 列**。
- **领用复核必须双人**（0.46.0）：`review_crm_issue` 要求复核人非空且 **≠ `used_by`**（`97022`），
  通过才扣库存；驳回必须填原因。不要让审批通过走通用 `transition` 绕过扣库存。
- **溯源边只能连相邻层级**（0.46.0）：`instrument(1)→org(2)→std(3)→national(4)`，
  越级报 `97023`；同一 `from_node` 只保留一条 `primary_edge`，新增边会自动降级旧主链。
- **扫描类型 6 → 8**（0.46.0）：`crm_expiry` / `check_overdue` 已加入 `SCAN_KINDS`；
  `test_mc_scan_idempotent` 的 kinds 断言是子集，BI / QC 的 `live` 数量断言已同步为 8。
- **不确定度前端只做预览**（0.46.0）：`MetrologyUncertaintyList.vue` 的 u_c/U 是本地估算，
  **以服务端 `metrology_service._calc_uncertainty` 为准**；改公式必须两边同步。
- **检测登记被拦截也必须留痕**（0.47.0）：`create_detection` 先 `db.flush()` 出 `blocked` 行，
  router 捕获 `97025` 后 `db.commit()` **再抛错**；改成直接抛错会把拦截尝试一起回滚。
- **报告签章必须先过资产合规闸门**（0.47.0）：`sign_seal` 调 `assert_report_usable`；
  设备停用 / 超期 / 限用越界时拒绝盖章（97025），**不要为了「能盖章」去掉它**。
- **统一码段内流水只认 `ast_resource_code_seq`**（0.47.0）：`sys_number_seq` 是「前缀+日期+流水」，
  不支持 7 段码；`_next_seq` 用 `with_for_update()` 行锁，别改成 `MAX(seq)+1`（并发会重号）。
- **盘点范围建后不可改**（0.48.0）：`update_resource_check` 显式 `values.pop("scope_type"/"scope_value")` ——
  改范围等于换一张盘点单，历史盘点结果必须是可复核的快照。
- **盘点明细的聚合查询前必须先 `db.flush()`**（0.48.0）：`SessionLocal(autoflush=False)`，
  结盘时把 `pending` 改 `missing` 之后不 flush，`recount`/`summary` 的 `GROUP BY` 读到的是旧值
  （表现为结盘后 `missingLines` 恒为 0）。
- **扫码与扫码直达共用一套编码解析**（0.48.0）：`resolve_code`（统一码 + 旧码）→ `ast_resource_alias`，
  **解析不到一律 97026，不猜、不新建资源**；标签二维码载荷是短链，不把资源属性塞进二维码。
- **二维码 SVG 不过响应信封**（0.48.0）：`image/svg+xml` 原样放行，前端必须 blob + `URL.createObjectURL`
  （`<img src>` 不带 Authorization 头）；用完 `revokeObjectURL`。
- **`modelcenter/refs.py` 的 `resource` 引用同时匹配 `code` 与 `legacy_code`**（0.47.0）：
  新主码与旧业务码都能解析；新增对象域同步时先登记 `legacy_type` / `legacy_code`，否则别名反查不到。
- **`alembic/env.py` 已统一 import 全部业务模型（含 `oa`/`hr`/`procurement`/`sales`/`aicenter`/`portal`/`knowledge`/`safety`/equipment），autogenerate 可看到全量表；存量数据库与最新模型之间仍可能有索引/字段漂移，生成迁移前必须人工审查 diff，禁止直接执行大规模删表/删索引。
- 迁移链单线无分支，当前 head = `l12b3c4d5e6_file_hub_acl.py`（← `i12b3c4d5e6_perf_hot_indexes.py` ← `h12b3c4d5e6_fk_model_align.py` ← `a12b3c4d5e6_wbs_feedback.py` ← `z2b3c4d5e6_api_keys.py` ← `y2b3c4d5e6_review_conclusion.py` ← `x2b3c4d5e6_unify_collation.py` 等，完整链以 `uv run alembic heads` 为准）。新迁移用可读递增 id，`down_revision` 指向当前 head。
- `SessionLocal(autoflush=False)`：同一事务里新插入的行需要显式 `db.flush()` 才能被后续 SELECT 看到。
- `db.py::_ensure_utf8mb4` 会强制补 `charset=utf8mb4`（历史上 pymysql 默认 latin1 导致中文乱码）。
- 事务边界在 router 的 `db.commit()`，service 不 commit（`auth`/`portal` 例外）。
- **新增业务表必须同时登记进「一键清空」清单**（`app/modules/maintenance/service.py::_PURGE_TABLES`）：该工具会清空编号序列 `sys_number_seq`，漏登记的表会残留旧单号，下次取号从 1 重来直接撞唯一键（`Duplicate entry 'LJ202611210001'`）。
- **单号计数器可能被重置**（管理员在编号规则页重置序列、或清库后计数归零），取号不能假设号段连续；资产域走 `asset/service.py::next_asset_no` 逐号试探跳过已占用号。
- **访客域的合规审计表 `visitor_access_log` 是只追加的**：它继承 `visitor/models.py::AppendOnlyModel`（**没有** `deleted`/`version`/`update_*` 列），所以 `apply_list_filters` 里那句 `hasattr(model, "deleted")` 的守卫是必需的，且 API **不得**为该路径提供任何 PUT/PATCH/DELETE。合规要求"不可删改 + 保留 ≥180 天"。
- **访客域的拒绝放行也必须留痕**：`svc.check_in` 命中黑名单/超窗/越权时会抛 `BizException`，但它此前已 `db.add()` 了 `VisitorAlert` 与 `VisitorAccessLog`。router 里必须写成 `except BizException: db.commit(); raise` —— 否则事务回滚把告警和审计一起丢掉（合规事故）。
- **`BaseModel` 保留 `version` 列但不启用全局 `version_id_col` 自动自增**（曾误伤 WBS 进度回写等项目级聚合）；需要乐观锁的写接口显式校验并自增 DTO `version`（如客户 `PUT /crm/customers/{id}` 传 `version` 不符返回 HTTP 409 / `code=10003`，成功后自增）。业务上的"版本号"不能复用该列：BOM 用 `bom_version`（对外输出 `version`，乐观锁另存 `lockVersion`）。
- **BOM 子件行用 ORM 级联删除**：`Bom.lines` 是 `cascade="all, delete-orphan"`，整表替换必须走 `bom.lines.clear()`；用 `query(BomLine).filter(...).delete()` 批量删会绕过 ORM，flush 时报 "expected to delete 1 row(s); 0 were matched"。
- **存货预警筛选已 SQL 下推**：`filters[low_stock]` / `filters[stagnant]` / `filters[stagnant_level]` 由 `asset/router.py::_item_alert_exprs` / `_item_alert_where` 生成分组子查询条件，列表（`apply_list_filters(extra_where=...)`）与导出（流式分批导出同一 `extra_where` + `range[create_time]`）共用同一份 SQL 条件，导出条数与列表筛选总数严格一致。
- **门户 token 与内部 token 双向隔离**：门户 JWT 带 `aud=portal` + `typ=portal_access`，内部 `decode_token` 不校验 audience → 门户 token 打内部接口直接 401；门户 `decode_portal_token` 强制 audience=portal → 内部 token 打门户接口 401。**新增内部接口时不要拿门户 token 去试**，也别为了"方便"去掉任一侧的校验。门户 refresh token 存 Redis `portal_refresh:{jti}`（7 天）；access jti 有按账号索引和吊销清单，登出、改密、管理员重置/停用必须调用 `revoke_sessions()` 同时吊销两类 token。
- **二维码用 `segno` 服务端生成**：`app/modules/visitor/qr.py::credential_qr_svg()`（纯 Python、零传递依赖、已在 `backend/pyproject.toml`）。前端**不要用 `<img src>` 直连**（不会带 `Authorization` 头），要用 `portalHttp` 以 `responseType:'blob'` 取回再 `URL.createObjectURL`。
- **访客单接审批引擎后的迁移是手写的**：`n7a2b3c4d5e6_portal_visitor_flow.py` 给 `vis_visit` 加 `flow_instance_id` 与 `approving` 状态。
- **`FORM_*` 审批人类型存的是"变量名"**：`approval/registry.py` 之外的 `FlowNode.approverValue` 在 `approverType ∈ {FORM_USER, FORM_ROLE, FORM_DEPT_LEADER}` 时存**流程变量名**（如 `hostUserId`），不是用户/角色 ID；可用变量由流程定义 `variables_schema` 声明。别把它当 id 传给引擎。
- **审计表是只追加的，不可改不可删**（B9）：`sys_audit_log` / `sys_audit_failure` / `hr_authorization_event` 继承 `app/common/models.py::AppendOnlyModel`（**没有** `deleted`/`version`/`update_*` 列），`vis_access_log` / `vis_nda` 同理（`vis_nda` 的 UPDATE 触发器自 `j12b3c4d5e6` 起仅放行 `signed/expired → revoked` 纯撤销流转，其余证据列 `<=>` 必须完全不变——否则迁移库上 `POST /visitor/nda/{nid}/revoke` 会被触发器 45000 打死成 10005）。迁移里给 `sys_audit_log` 加了 `BEFORE UPDATE`/`BEFORE DELETE` 触发器 `SIGNAL SQLSTATE '45000'`。**审计类表禁止登记进「一键清空」清单**（`maintenance/service.py::RETAINED_AUDIT_TABLES` 是保留清单）；而 `hr_authorization` / `hr_authorization_event` **必须**登记进 `_PURGE_TABLES`（否则编号序列清零撞唯一键）。
- **`sys_audit_log.create_time` 必须是 `DATETIME(3)`**（B9）：`row_hash` 含毫秒时间戳，秒精度会让整条链重算**必然**报 `row_hash_mismatch`。迁移、模型、`tests/conftest.py::_ensure_columns` **三处必须同时改**。
- **审计链头是唯一权威游标**（B9）：`sys_audit_chain_head`（`chain_key='main'`）的 `last_seq`/`last_hash` 决定下一行位置，写入用 `SELECT … FOR UPDATE NOWAIT`。**不要用 `MAX(id)`** —— 并发下会产出两行同 `prev_hash` 的分叉。存量行 `chain_seq IS NULL`，**不回填历史哈希**（不伪造历史），校验时计入 `legacyRows`。
- **存量 NDA / 报告签章不可密码学验证**（B9）：存量 `vis_nda` 是无密钥 sha256（离线可复算），验签返回 `verdict="legacy-unverifiable"`；存量 `rpt_report` 无 `seal_signature`，`verify_seal` 返回 `signatureValid=false`。前端要打灰标说明"不可作为密码学证据"。
- **报告内容哈希必须在 `apply_seal_watermark()` 之后算**（B9）：盖章会产出新 PDF，先算必然对不上。`seal_time` 列是 `DATETIME(0)`，签名载荷按**秒口径**计算。
- **授权校验不做跨请求缓存**（B9）：`hr/authorization.py::check_authorization()` 只允许请求内 memo（`db.info`）—— 撤销必须立即生效。过滤永远走显式列（`scope_method`/`scope_params`/`scope_device_id`/`scope_domain`），**`scope_json` 只是展示快照，不做过滤依据**。
- **`hr_authorization` 的流程绑定 `pass_through=False`**（B9）：未配置流程定义时提交审批直接报错 —— 授权不允许绕过审批，这是刻意的。
- **`sys_dept` 是全站唯一的部门表**（B10-1）：扩了 6 列（`dept_type`/`site_code`/`address`/`manager_id`/`effective_from`/`effective_to`），**写入口只有 `POST/PUT /admin/depts`** —— HR 域只提供**岗位**（`hr_position`）与**变更轨迹**（`hr_org_change`），**不要新建部门表或第二个写入口**。`dept.manager_id` 是权威写入方，必须与 `sys_user_dept.is_leader` 双向同步（`admin/org.py::apply_dept_manager` / `sync_dept_manager_from_members`）—— 审批引擎的 `DEPT_LEADER` 解析读的是任职表。
- **`hr_employee.id_no` 是加密字段**（B10-1）：落库必须是 `enc:` 密文（域 `hr-employee-idno`），出参**一律掩码**；**明文唯一出口**是 `GET /hr/employees/{eid}/id-no`（权限 `hr:staff:idno`），**每次访问必须写审计**。证件号唯一性只能解密后逐条比对，别写 SQL 比对密文。
- **审批通过 ≠ 生效**（B10-1）：`hr_employment` 状态机 `draft→approving→approved→effective`；副作用**统一**由 `POST /hr/employments/{id}/effect` → `hr/employment.py::effect_employment()` 触发。**不要手工改 `sys_user.status` 来"离职"** —— 那会跳过撤 MFA、撤 B9 授权、代理失效、清岗位 A/B 角四件事，留下"账号已停但授权仍在"的合规缺口；也**不要直接改 `hr_employee.employ_status`**（在职状态是清权的触发源）。
- **不要拿 `request.client.host` 当客户端 IP**（B10-2）：那是 TCP 对端（nginx / 网关容器 IP），审计里会显示成内网地址。用 `app/core/client_ip.py::client_ip(request)`（见上文「客户端 IP」）—— 新增 router / 记 IP 的地方一律走它。
- **IP 属地不要往审计表加列**：`sys_audit_log` 是只追加的（触发器禁止 UPDATE），属地一律在**出参里现算**（`app/core/ipgeo.py::resolve_region`，离线 xdb）—— 见上文「IP 属地」。
- **外部门户入口（客户自助 / 在线委托）在内网导航是隐藏的**：`init_data.py::HIDDEN_MENUS = {"PartnerAccounts", "PortalHome", "PortalOrders"}` 强制 `visible=0`（菜单行仍在，权限点仍由它承载）。门户是与内网隔离的第二套外壳（`partner_user` / `typ=portal_access`），内网人员点进去只会跳到门户登录页 —— 改导航结构（`scripts/migrate_nav_zones.py`）时**别把这两个入口放回可见**。
- **`hr_employment` 的 `pass_through=False`**（B10-1）：人事事务不允许人工直通，未配流程定义时提交直接报错 —— 与 `hr_authorization` 同理，是刻意的。
- **`hr_employment` / `hr_delegate` 的 `scope` 校验很严**：`scope="position"` 必须同时给 `positionId`（否则 63018），`scope="auth"` 必须给 `authId`。
- **B10-1 新表都在 `hr` 域**：对应手写迁移为 `na2b3c4d5e6_hr_l1_org_employee.py` / `nb2b3c4d5e6_hr_employment_account.py`；`alembic/env.py` 现已导入 HR 模型。
- **变更日志的单一数据源是仓库根 `CHANGELOG.md`**：不要另建表、也不要前端本地副本 —— 后端 `admin/changelog.py` 按 mtime 缓存解析结果，改文件即时生效；**镜像里靠 `deploy/backend.Dockerfile` 的 `COPY CHANGELOG.md` 提供文件，漏改会让容器内读到空变更日志**（页面显示空态，不报错）。
- **`options`（流程通用选项）缺省 = 保持既有行为**（E1）：`engine._options_of()` 查不到定义或列就返回 `{}`，于是「意见必填 / 需签名 / 允许加签 / 通过后可撤销」全部**不生效**。企微模板的 options 由导入器**显式写全 10 个键**（缺失即 False），而 bizSys 存量定义没有 options —— **别把 `bool(opts.get(k))` 当成「未配置=关闭」**：加签的判定是 `opts.get("allowAddSign") is False`。
- **`commentSignRequired` 只作用于审批节点**（E1）：办理节点（`executor`）走「办理意见必填」口径，前端 `ApprovalActionbar` 同样按 `nodeType !== 'executor'` 决定是否弹签名板 —— **前后端两边都要排除 executor**，否则办理节点永远签不了。
- **`daterange` 不能作为流程变量**（E1）：`EXPOSABLE_TYPES` 不含它。企微「时长」按小时比较，导入器为此合成 `HOURS(<fieldkey>)` 公式字段暴露给引擎，**原始 daterange 保持不暴露**。
- **公式求值前后端必须同语义**（E1）：后端 `oa/service.py::_eval_formula` / `_sum_of_column` / `_hours_of`，前端 `frontend/src/modules/oa/formLogic.ts` 的 `evalFormula` / `sumOfColumn` / `hoursOf`。**改了任一侧就要同步另一侧**，否则表单预览与服务端重算的金额对不上。`_formula_refs` 要把 `SUM(...)` / `HOURS(...)` 整段剥掉，否则聚合参数会被当成控件引用。
- **企微模拟数据不得升级成真实数据**（E1）：源 HTML `企业微信审批与组织数据技术文档.html` 含真实人员数据，**不入库**（已 gitignore）；入库的只有脱敏后的 `backend/app/seeds/data/*.json`。模拟人员一律 `mockNNN` / `模拟员工NN`，`hr_employee.id_no` / `mobile` / `email` 与 `sys_user.mobile/email/wecom_userid` **留空**。**企微 vid（人员与部门 ID）解析阶段即丢弃、不落盘** —— `backend/scripts/parse_wecom_doc.py` 不再输出 `wecom_id`，改写种子 JSON 时别把它加回去。
- **刷新会轮换 refresh token，前端必须把新的存回**（0.9.0）：后端 `auth/service.py::refresh()` 吊销旧 jti 并签发新 jti；前端 `api/http.ts::refreshAccessToken()` 若只存 access token，**下一轮续期就会拿已吊销的旧 token → 401 → 被踢回登录页**（曾因此让「登录状态只能维持 15~30 分钟」）。
- **`remember`（记住登录状态）口径必须随轮换继承**：refresh token 的 `rem` claim 决定有效期（30 天 / 12 小时）；`refresh()` 重签时按 `payload["rem"]` 取值，**别按默认值重签**，否则「不记住」会被悄悄延长成 30 天。前端存储档位（localStorage / sessionStorage）也要跟着 `rem` 走。
- **软删判定一律用 `deleted != 0`，绝不是 `deleted == 1`**（B11）：全仓有 **3 处**历史写法把 `deleted` 赋成**自身 id**（`hr/service.py` 工时填报、`oa/service.py` 表单、`sales/service.py` 报价模板）—— 那些表的唯一键含 `deleted`，写 1 会撞键。按 `== 1` 判断会漏判这些记录。
- **删除动作一律走 `app/common/recycle.py::soft_delete`**（B11）：业务表**不新增列**，删除人/删除时间/保留期到期时间记在登记表 `sys_recycle_bin`。**改名让位**的表（用户 / 角色 / 字典项把唯一键改成 `#del{id}`）必须传 `restore_fields`，否则恢复后原名回不来。
- **保留期内禁止彻底删除是服务端强制的**（B11）：`POST /admin/recycle/{id}/purge` 在 `purge_after` 之前一律 30006，保留期存 `sys_config` 的 `recycle.retention_days`（默认 180）。前端「清空回收站」按钮**不能**绕过这个闸门。
- **知识库的磁盘文件不随软删删盘**（B11）：`kb_file` 登记文件实体，文档软删时**不 unlink**（由回收站到期清理）—— 与合同附件 / 头像「软删即删盘」的历史写法**相反**，别照抄。
- **MySQL 的 TEXT 列不能带 DEFAULT**（B11）：`kb_*` / `sys_recycle_bin` 的 JSON 字段用 `Text` 且**必须给 `default=""` 在应用层兜底**（或 `nullable=True`）—— 手写迁移里写 `server_default` 到 TEXT 会直接报 `BLOB/TEXT column can't have a default value`。
- **`kb_share_link.token` 唯一索引要显式去重**（B11）：种子 / 迁移建索引前先清重，否则重复 token 会让外部分享链接串号。
- **multipart 表单字段用 snake_case**（B11）：知识库上传是 `space_id` / `folder_id` / `category_id`（**不是** camelCase）—— 与 contract / crm / portal / report 的上传一致；**只有查询参数走 camelCase 别名**。
- **外部分享链接的 `access` 令牌走查询参数**（B11）：公开端点没有 Authorization 头，令牌由 `POST /knowledge/public/links/{token}/verify` 换取（Redis，2 小时），后续公开请求用 `?access=` 带上。前端公开页 `/knowledge/share/:token` 是**免登录公开路由**（`guards.ts::PUBLIC_PREFIX_PATHS`），不要给它加登录守卫。
- **B11 新表迁移为手写**（`ne2b3c4d5e6_knowledge_recycle.py`），`alembic/env.py` 现已导入知识库/回收站模型。`sys_recycle_bin` 要登记进 `maintenance/service.py::_PURGE_TABLES`；`kb_link_log` 是只追加的合规留痕，登记进 `RETAINED_AUDIT_TABLES`（**不清空**）。
- **`ListTable` 不透出 `#cell` 具名槽**（B8）：`ListTable` 内部把 `ResponsiveTable` 的 `cell` 槽翻译成**按列名派发**的具名槽（名字 = `col.slot || col.prop`），所以页面里写 `<template #cell="{ row, col }">` 会被**静默忽略**（既不报错也不渲染）。自定义单元格要用**列名槽**：`<template #planNo="{ row }">…</template>`，或给列加 `slot: 'xxx'` 后用 `#xxx`。`#cell` 只有直接用 `ResponsiveTable` 时才有效。
- **`/counts` 这类静态路径必须注册在 `/{id}` 之前**（B8）：FastAPI 按**声明顺序**匹配，先声明 `/{id}` 会把 `counts` 当路径参数解析 → 422。设备台账 / 巡检 / 隐患 / 作业申请四个列表都踩过这个坑。
- **设备与安全域模型现已纳入 `alembic/env.py`**（独立 `equipment_models.py` / `safety/models.py`）；对应手写迁移为 `ng2b3c4d5e6_equipment_ledger.py` / `nh2b3c4d5e6_safety_inspection.py`。0.15.0 OA/TPC 对齐迁移为 `ni2b3c4d5e6_oa_tpc_form_parity.py`（**早已不是 head**，当前 head 见上一条）。
- **产能看板读 `ast_equipment` 必须能降级**（B7）：`production/capacity_router.py` 用 SAVEPOINT 包裹查询，表未建时回滚到保存点并按「无台账数据」降级，**不要改成直接抛错** —— 否则设备台账批次没上线时整个看板 500。
- **`biz_block` 只在 `task_task` 上**（B7）：合同表与结算单都没有业务线列。归类必须走「合同 → 任务 → `biz_block`」，且三口径（合同额/结算额/回款额）用**同一套归类规则**，否则同一笔业务在三个口径里落到不同桶。字典真实取值是 `consulting_dept` / `model_center` / `windtunnel_dept` / `cfd`。
- **安全巡检的 `itemsJson` 是 camelCase 别名**（B8）：逐项结果字段在接口层叫 `itemsJson`（库列 `items_json`），计划巡检项清单叫 `checkItems` —— multipart / 表单字段用 snake_case、查询参数才用 camelCase，本仓惯例别混。
- **作业申请复用 OA 域**（B8）：单据是 `oa_instance`（`category='work_apply'`），**不要另建单据表**；撤销走 `approval/service.py::withdraw`（仅申请人本人 + 仅审批中）。
- **作业申请发起同样走页内视图**（0.100.3）：`WorkApplyList.vue` 用 `view`（`list` / `picker` / `form`）切换列表、类型选择卡与表单视图，**不要改回 `el-dialog fullscreen`**；表单视图右栏复用审批链预览（`/oa/work-apply-catalog` 已下发 `flowDefinitionCode` / `sections`）与同类最近申请（`listWorkApplies` `filters.form_key`，点击走本页 `openDetail` 详情抽屉）。
- **OA 新申请是页内 `.bs-page` 视图，不是全屏弹窗**（0.100.2）：`ApplyForm.vue` 用 `v-if="!currentForm"`（目录 `ListPage`）/ `v-else`（`.bs-page--scroll` + `.bs-page-card` 两栏）切换，左侧 `FormRenderer` + 底部吸底操作条，右侧 `aside.apply-rail`（审批链时间线 + 最近同类提交 + 相关入口，`railCollapsed` / `chainOpen` / `recentOpen` 折叠状态）。**不要改回 `el-dialog fullscreen`**。审批链直接调 `POST /approval/preview`（`preview` 返回已含按当前用户解析的 `approverNames` / `approverNote`，只读解析降级不报错），监听 `exposeVariable` 字段防抖刷新。单据详情统一复用 `oa/components/OaInstanceDetailDrawer.vue`（`MyInstances` 与新申请共用）。
- **OA 表单不停用改版与草稿版本钉死**（0.100.1）：已发布行不能直接 `PUT`（`_editable_form` 仍报 62005，防原地改线上模板）；前端「编辑」走 `new_version`（同 `key` 已有 `draft` 草稿时**幂等复用**，不新建版本号）拿到草稿再编辑/发布，`publish_form` 自动把旧 `published` 置 `disabled`。**老数据老办法**：`save_draft(draft_id)` / `submit_draft` 只认草稿原绑定的 `inst.form_id`（允许 `published|disabled`）与 `inst.schema_json` 快照（`snapshot_fields`），**不要**改回要求 `form.status == 'published'` 或用 `form.schema_json` 覆盖快照；`ApplyForm.vue` 目录找不到旧版时按 `detail.schema` 重建。`_dispatch_flow` 引擎分支只在 `flow.status == 'running'` 时写 `inst.status = "running"`；若 `engine.start` 内已同步 `_finish`（全节点自动跳过/直通）必须对齐终态，**绝不能覆盖回 running**（0.111.0 卡死修复）。
- **OA 统计只有 `/oa/admin/stats` 一个入口**（0.24.0）：用户侧 `GET /oa/stats`（`oa:stats:view`）与它读同一份 `oa/service.py::stats`、只差 `with_backlog`，且没有任何角色被授权 —— 已随 `OaStats` 菜单下线，**别再新建第二个 OA 统计端点**。
- **OA「与我相关」已并入流程中心**（0.24.0）：`/oa/related` 与 `/oa/related/counts` 下线、权限码 `oa:related` 退役；审批中心四个端点（`/approval/tasks`、`/tasks/counts`、`/tasks/export`、`/cc`）都支持 `bizType`（camelCase 别名）筛选，OA 单据详情在流程中心抽屉里额外回显表单（按当前待办节点字段权限掩码）。新增「按业务类型看审批」的页面请走这条线，不要再复制一个待办列表。
- **`_user_or_404` 必须返回值**（0.24.0）：`oa/router.py::_user_or_404` 曾把 `return u` 误写在 `_with_q` 末尾（ruff F821），导致管理侧转办 `to_user=None` → 500；改 `oa/router.py` 时留意这个函数的返回值。
- **`pending` 角色不绑任何菜单权限**（B14）：邮箱自助注册的账号只有这个角色，`pendingActivation=true` 的用户被路由守卫**一律重定向到 `/pending`** —— 别给 `pending` 角色加菜单，否则「等待管理员开通」的口径就漏了；也**不要**在注册时自动分配部门或默认角色（那等于把白名单域名变成越权入口）。
- **邮箱验证码登录只在白名单域名内放行**（B14）：`_check_domain` 必须在 `send_code` 与 `login` **两侧都跑**（否则外部邮箱能借「登录即注册」刷号）；`sys_user.email` **不是唯一列**，命中多个账号时报 20019，**不要静默挑一个**。
- **清空测试数据的确认码最后才消费**（B14）：`_verify_purge_code` 必须留在密码 / 确认词 / 备份**全部通过之后** —— 提前消费会让「密码打错」也烧掉确认码；Redis 不可用时 `_purge_redis()` **fail-closed**，别改成 fail-open。
- **验证码在生产环境绝不回显**（B14）：`send_code` / `send_purge_code` 只在 `settings.is_dev` 时带 `debugCode`；测试用例**直接从 Redis 读码**（`email_login_code:{sha256(email)[:32]}` / `purge_code:{adminId}`），不要在开发环境真发邮件。
- **`sys_user.dept_name` 一律由 `sys_dept` 派生**（0.20.0）：`admin/org.py::sync_primary_membership` 在同步主部门任职时按 `user.dept_id` 回填 `dept_name`（`dept_id` 为空 / 部门已删除 → 清空），**不要按请求体里的 `deptName` 原样落库** —— 用户管理表单只提交 `deptId`，原样落库会让列表「部门」列空白（而 `dept_id` 与任职表其实是对的）。读取侧 `_user_out` 还有一层按 `dept_id` 的兜底；存量数据由迁移 `nm2b3c4d5e6_user_dept_name_backfill` 回填。
- **库存只有一本账：采购出入库确认即写 `ast_ledger`**（0.26.0）：采购线（`pur_request` → `pur_contract` → `pur_stock_order`）此前只记「纸面出入库」，与资产线（`ast_purchase_order` → `ast_receipt` → `ast_ledger`）是两本账。现在 `POST /procurement/stock-orders/{id}/confirm` 逐行写 `ast_ledger`（`biz_type=stock_order`、`reason=stock_in|stock_out`），`asset/service.py::item_stock` 是唯一在库口径。**别再让采购出入库只记单据不记账**；样品单（`source_type=sample`）不记账，仍走样品台账。
- **出入库明细必须落到存货台账**（0.26.0）：`pur_stock_item.item_id` / `item_code` 与 `pur_stock_order.warehouse_id` / `warehouse_name` 是新增列（迁移 `nn2b3c4d5e6_stock_ledger_link.py`）。解析口径 = 显式 `itemId` 优先 → 按「品名 + 规格」**唯一**精确匹配 `ast_item`；**匹配不到或重名就拒绝确认（95004）**，出库还要先校验可用库存（不足 95005）。`warehouse` 仍是字典 code 字符串，只有能匹配 `ast_warehouse.code` 时才回填 `warehouse_id` —— 别把它当外键用。
- **采购合同与物资采购订单是「引用」不是「复制」**（0.26.0）：`ast_purchase_order.contract_id` 只读引用 `pur_contract`（`asset/service.py::load_purchase_contract`），**不要在资产域新建第二张合同表**；两个下拉端点（`GET /procurement/stock-item-options`、`GET /asset/purchase-orders/contract-options`）各自挂在**本域**权限上，为的是不让用户为了选个货去要另一域的权限。
- **样品三台账是「单向收敛 + 读侧合并」，不是物理合并**（0.27.0）：`task_sample.prototype_id` 与 `vis_sample_handover.prototype_id` **单向**指向 `ast_prototype.id` —— **样件台账不反向写、不双写**；任务样品出入库（`task_sample_flow`）、样件借出归还（`ast_prototype_loan`）、访客交接（`vis_sample_handover`）三类单据形态不同，**不要为了「一本账」把三条流水合成一张表**。跨域只读模型在 `app/services/sample_movements.py`（`resolve_prototype` + `timeline`），两个端点 `GET /asset/prototypes/{id}/movements` / `GET /task/samples/{sid}/movements`。解析口径 = 显式 `prototypeId` 优先（不存在 → 10002）→ VIN / 样品编号 / 条码在台账里**唯一**命中；**匹配不到就保持未关联，不猜也不新建样件**。迁移 `no2b3c4d5e6_sample_prototype_link.py`，存量数据不回填。
- **结算金额是「推导 + 调整留痕」，不是纯人工录入**（0.28.0）：`fin_settlement.amount = base_amount + adjust_amount`；`base_amount` = **合同可开票余额**（合同金额 − 同合同其它**未驳回**结算单金额合计，创建/调整时快照、**排除自身**），`adjust_amount` = 人工调整累计。创建结算单**可以不传 `amount`**（纯推导，余额 ≤ 0 → `80004`）；传了则差额进 `fin_settlement_adjust` 留痕 —— **不因超出合同余额而拒绝**（偏差本身就是要留痕的东西）。`POST /finance/settlements/{sid}/adjust` 只允许 `pending` / `rejected`（其余 80001），总额 ≤ 0 → `80005`。逻辑在 `finance/service.py::contract_balance / derive_amount / record_adjust`，**别在 router 里另写一套余额算法**，也别把 `base_amount` 当成"当前余额"（它只是快照，现值看详情里的 `contractBalance`）。`fin_settlement_adjust` 已登记进 `_PURGE_TABLES`（子表在前）。
- **合同 ↔ 报价单是双向链**（0.28.0）：`ctr_contract.quotation_id` 与 `sales_quotation.contract_id` 互指，由 `sales/service.py::to_contract` 一次性写全；合同入参给了 `quotationId` 就必须存在（10002），**不要只写一半**。
- **账号 ↔ 员工档案的绑定有两条入口**（0.21.0）：① **人事事务 → 入职（开通系统账号）** 审批通过后「生效」自动建号并回填 `hr_employee.user_id`；② **员工档案新建 / 编辑里的「系统账号」下拉**，把已存在的账号绑上或解绑（`userId` 显式传 → `link_user`；**不传 = 不动**，所以前端必须显式提交）。用户管理里直接建的账号**只有 `sys_user`**（不建档案），靠入口 ② 补绑。
- **`hr_employee.user_id` 是 1:1，服务端强校验**（0.21.0）：`check_employee_conflicts` 挡住「已被别的档案绑过的账号」（`63016`）与「账号不存在」（`63011`）；候选账号来自 `GET /hr/employees/account-options`（**必须声明在 `/employees/{eid}` 之前**）。绑定 / 解绑写 `hr_employee_link_user` 审计。

- **门户账号列表只有一个端点**（0.25.0）：`partner_user` 一张表装客户自助账号与供应商投标账号，列表统一走 `GET /crm/accounts`（`accountType`=`customer`（默认）/ `supplier` / `all`；权限 `crm:account:list` 或 `procurement:partner:list` **任一**；出参含 `customerName`）。`GET /procurement/partners` 与 `/partners/counts` 已下线 —— **别再新开第二个账号列表**；供应商账号的审核 / 新建 / 编辑 / 重置密码 / 删除仍在 `/procurement/partners`（`procurement:partner:*`）。前端入口是「门户账号」页 `/crm/accounts` 的视图切换（供应商视图复用 `PartnerAccountPanel.vue`），旧深链 `/procurement/partners` → `/crm/accounts?type=supplier`；`PartnerAccounts` 菜单已进 `init_data.py::REMOVED_MENUS`，`procurement:partner:*` 改挂 `CustomerAccounts` 的按钮子项 `pa2-*`（**名字不能沿用 `pa-*`** —— 那些旧行只是软删，种子按 `name` 匹配 `deleted == 0` 的行会撞车）。

- **`sys_attachment` 的物理主键列序必须是 `(id, domain)`**（0.30.0）：MySQL 要求自增列是某个索引的**首列**，把 `id` 写在复合主键第二位会直接报 `1075 Incorrect table definition`。手写迁移里别写 `PrimaryKeyConstraint("domain", "id")`（SQLAlchemy `create_all` 产出的也是 `(id, domain)`）。
- **统一附件软删不删盘**（0.30.0）：`att.soft_delete()` 只登记回收站（`meta={"domain": ...}`），磁盘文件在**彻底删除**时由 `PURGE_HOOKS["sys_attachment"]` 清理 —— 与合同附件 / 头像「软删即删盘」的历史写法**相反**，别照抄；也因此恢复后附件能直接重新下载。
- **统一附件不建外键**（0.30.0）：`owner_type/owner_id` 是多态列，回收站的 `_purge_children` 扫不到它 —— 「删父即删附件」必须由各域**显式注册回收站钩子**（合同 / 客户 / 文档已注册），漏注册会留下孤儿附件；同时下载路径要把关父单据是否已删（已删 → `10002`）。
- **删列不会发生在测试库里**（0.30.0）：`tests/conftest.py` 用 `create_all`，**只建新表、不给已存在的表增删列**。模型删掉某列后，残留测试库里的 `NOT NULL` 老列会让种子插入直接报 `1364 Field ... doesn't have a default value` —— 删列必须在 `conftest.py` 里补一条 `_drop_columns(...)`（`ai_knowledge.attachment_path/name` 就是这么处理的）。
- **员工主数据只能从 HR 档案改**（0.31.0）：`name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date` 六列的真相源是 `hr_employee`，`sys_user` 侧是派生副本 —— **不要在 admin / auth 侧另开写入口**，也不要把 admin PUT 改回全量覆盖（`UserUpdateIn` 的合并语义同时修了「启停用只发 `{status}` 把其它字段重置成默认值」的老坑）。已绑档案的账号本人改电话 / 邮箱一律 `63019`。
- **绑定时只补空、不覆盖**（0.31.0）：`link_user` → `_backfill_archive_from_account` 只填档案**为空**的字段；`hr_employee.employee_no` 的唯一索引**含软删行**，账号工号已被别的档案占用时**不回填**（宁可让账号冗余列被档案空值覆盖，也不撞唯一键）。
- **`status` 不参与主数据收敛**（0.31.0）：账号启停用 / 离职禁号 / 返聘恢复仍由账号生命周期维护，**别把它加进 `DERIVED_USER_FIELDS`** —— 档案 `status`（档案启用与否）与账号状态语义不同。
- **资源引用一律读 `row.ref_id`，别读 `resource_id`**（0.32.0）：`task_assignment` 的 `resource_id` 现在只是**兼容镜像**（主数据维度恒等于对应 `person_id` / `equipment_id` / `material_id` / `vehicle_id`），新代码读 `ref_id` / `ref_linked`；新增引用维度要先在 `task/models.py::MASTER_DIMENSIONS` 与 `app/services/resource_refs.py::_master` **两处同时登记**，否则 `resolve()` 返回 None → 60023。
- **跨域资源引用不建 DB 外键**（0.32.0）：`ast_equipment` 在 `_PURGE_TABLES` 里排在 `task_assignment` / `hr_authorization` **之前**，加外键会让「一键清空」直接报外键约束错误；存在性由写入时校验保证 —— **不要为了「数据干净」补外键**，也别把历史悬空的 `scope_device_id` 置空（那是放宽权限）。
- **资源候选端点挂本域权限**（0.32.0）：`GET /task/assignment-options` 与 `GET /hr/authorizations/options/devices` 刻意**不**要求资产域权限，别「顺手」改成 `asset:equipment:list`。
- **法 / 环 / 测 / 安四维不接受资源 id**（0.32.0）：给了就报 `60024`；这四维没有主数据，前端保留纯文本输入 —— 别为了「统一」给它们也挂选择器。
- **通知只能走 `common/notify.py::notify()`**（0.33.0）：别在模块里 `db.add(Notify(...))` —— 去重 / 剔除操作者 / `create_by` / flush 时机只有一份口径，`tests/test_lowrisk_cleanup_033.py::test_notify_is_sole_write_entry` 会扫源码拦这种写法。
- **任务分组字典只认 `app/services/task_groups.py`**（0.33.0）：`task/extension.py` 重新导出、`project/service.py` import；再抄一份就是「任务列表分组 ≠ 项目甘特分组」的开始。
- **追溯「报告输出」的 `ref_no` 不是自由文本**（0.33.0）：必须是**本任务下**未软删的报告号（否则 `60025`），报告状态以 `rpt_report` 为准、追溯行只回显（`refStatus`）—— 别把 `task_trace` 当成报告状态的第二份真相源。
- **`crm_partner_staff.visitor_id` 已不存在**（0.33.0）：出参里的 `visitorId` 一并下线，别再往 `PartnerStaff` 上加回这个列（它从来没有写入方）。
- **`mc_scan_log` 是只追加的，没有任何改删端点**（0.39.0）：它继承 `AppendOnlyModel`（无 `deleted`/`version`/`update_time`），所以 `apply_list_filters` 的**默认排序必须显式给**（`default_sort=("scan_date","desc")`），且**刻意不进 `_PURGE_TABLES`**（登记 `RETAINED_AUDIT_TABLES` + `recycle.PURGE_PROTECTED_TABLES`）—— 发现留痕是证据。
  幂等唯一键是 `(kind, ref_no, due_date)`：**`due_date` 变了（续期 / 改期）就是一条新发现**，别按 `(kind, ref_no)` 判重。
- **「扫描留痕」≠「当前风险」**（0.39.0）：`mc_scan_log` 只回答「什么时候发现过」，没有「已处理」列（那会诱发改写历史）；
  「现在还有没有风险」一律由 `scan.live_counts` 从源表**现算**。两套谓词共用、**只有保养工单不同**（现算还要算上已标记 `delayed` 的）—— 别把两边数字当成同一个。
- **数据质量诊断只读、且必须能降级**（0.39.0）：`qc.orphans` / `qc.duplicates` **不清洗、不合并**（置空悬空引用可能等于**放宽权限**）；
  每条检查都包 SAVEPOINT，某张表不存在只标 `skipped` / `error`，**整个接口不 500** —— 与产能看板「无台账数据」降级同思路，别改成直接抛错。
- **成本重算只补齐、不覆盖**（0.39.0）：工单完工行金额 0 是占位，**人工核过价的行不许被重算改回 0**；外协验收行以单据 `price` 为权威（不一致就地更新）；报价基线只补缺失。
  成本汇总只有一个算法 = `project/service.py::cost_summary`，BI **不另写一套**，也**永不**与 `fin_settlement` 合并。

- **`workbench` 域不建表**（0.43.0）：只有 `__init__.py` / `service.py` / `router.py`，所以 `alembic/env.py` / `scripts/check_migration_drift.py::MODEL_MODULES` / `maintenance::_PURGE_TABLES` / `recycle` **一处都不用登记** —— 想给它加表就得把四处一起补上，别只改一半。
- **待办口径只有 `app/services/my_work.py` 一份**（0.43.0）：工作台与 AI 每日摘要共用；`approval_task` / `task_task` 的「我的待办 / 我负责的」谓词**不要再在别的域里就地写一遍**（原来 `aicenter/digest.py` 就有一份，已收敛）。
- **工单 / 检验的「指派给我」认的是 `username` 不是 user id**（0.43.0）：`mes_work_order.operator_id` / `qms_inspection.inspector` 存的是账号 —— 按 id 查会永远查不到。
- **`GET /approval/tasks?instanceId=` 只对 todo 页签生效**（0.43.0）：且仍限定 `assignee_id = 我` —— 别把它当「按实例查审批」的通用参数，也别为了深链去掉本人限定（那就是越权入口）。
- **`LedgerPage.vue` 的 `?id=` 是纯加法**（0.43.0）：meta 加载完才调 `api.detail(id)`（早调会让 `fillForm` 没有字段）；查不到时静默不开弹窗。改这个页面时**别让无 query 的既有行为发生变化** —— 它被 20 多个台账页共用。
- **公开端点不要拿内部出参函数接上**（0.44.0）：`visitor/public_service.py::visit_out` 是**显式白名单**，`visitor/router.py::_out_visit` 与 `GET /portal/hosts`（公开返回内部员工 id/姓名/部门/工号）**都不能**接到 `/public/visit/*` 上。新增公开字段时先问一句「泄露它等于泄露什么」，拿不准就不下发。
- **`public_token` 是 bearer 凭证**（0.44.0）：不写日志、不进审计 detail、不出现在任何列表出参；`my` / `cancel` / `qr` **只认令牌、不认单号**（单号 + 手机号只用于 `lookup` 换令牌，且未命中与手机号不符**一律 98015**，别拆成两个错误 —— 那等于单号枚举接口）。
- **被访人不做独立校验端点**（0.44.0）：来访者手填姓名、只在**带完整表单的提交**里解析（0 条 98016 / 重名 98017）。加一个 `GET /public/visit/check-host` 之类的端点 = 员工存在性探测接口。
- **取消必须先撤审批实例再置 `cancelled`**（0.44.0）：`public_service.cancel_row` 的顺序不能反 —— `engine.withdraw` 会发 `ApprovalWithdrawn` → `registry.apply_result(..., "withdrawn")` 把单据**改回 `pending`**，后置的 `cancelled` 才是最终态。门户 `cancel_visit` 已同步改走它，别再写第二份只置状态的取消逻辑（被访人待办会永远挂着）。
- **`engine.withdraw(system=True)` 只跳过发起人校验**（0.44.0）：别拿它绕过「实例在跑 / 无人处理过」的校验。内部代客录入的单 `initiator_id` 是真实用户，访客凭令牌取消自己的来访时用系统 actor（`SimpleNamespace(id=0, name=…)`）—— `_record` 只读 `id / name / username`，不需要真实 `sys_user` 行。
- **门岗看板的 `counts` 在 `status` 过滤之前统计**（0.44.0）：页签要显示各状态数量，所以不能先按状态过滤再数。别为了让「列表条数 = 页签数」改成过滤后统计。
- **`/v` 前缀不会误伤 `/visitor/*`**（0.44.0）：`guards.ts` 用 `path === p || path.startsWith(p + '/')` 精确前缀匹配。但 **`/portal/visits/:id/pass` 的放行必须在 `/portal` 分支最前**，否则被 `PORTAL_AUTH_REQUIRED` 的 `/portal/visits` 前缀挡到门户登录页（已发出的二维码扫出来就是登录页）。
- **公开页不能用内部 `http` / `useBrandingStore`**（0.44.0）：`src/api/publicHttp.ts` 是裸 axios（不带 token、**不做 401 refresh**、只拆信封）—— 公开页可能被员工在同浏览器里打开，复用 `http.ts` 会带上内部 token 并在 401 时触发 refresh 冲掉正在填的表单。
- **岗位类型 / 关键岗位标记是字典驱动**（0.59.8）：`hr_position_type` / `hr_position_key_role` 是真相源（种子值取自 `hr/constants.py`，管理员可在字典管理增改）。写入校验在 `org_router::_assert_position_enums`（读字典**启用值**，字典缺失回落常量，错误 63010）；出参标签走 `org.py::dict_label_map`（**含停用项**——存量值不退裸码）；`org_options` 的 `positionTypes`/`keyRoles` = `dict_options`（启用项）。**别再给 `PositionIn` 加回 Pydantic 写死白名单**（Pydantic 拿不到 db，字典外取值应报 63010 而非 422）。自定义岗位类型入职生效时默认角色经 `DEFAULT_ROLE_BY_POSITION.get(..., "biz_user")` 兜底 —— 预期行为，不是漏配。
- **`db.scalars` 只保单列 select**（0.59.8）：`db.scalars(select(A.col, B.col))` 多列时解包行为不对（`ValueError: too many values to unpack`）—— 多列取值用 `db.execute(...)`，或像 `hr/org.py` 字典三件套那样 **select 实体再在 Python 组装**。
- **字典驱动的主数据边界与保留值**（0.59.8/0.59.9）：岗位类型/关键岗位标记/部门类型/雇佣类型/学历 = 字典真相源（`hr_position_type` / `hr_position_key_role` / `hr_dept_type` / `hr_employ_type` / `hr_education`，种子值取自 `hr/constants.py`）。**状态机/逻辑枚举不字典化**（在职状态、人事事务类型、名单管控、授权类型、代理范围、资源维度——它们驱动引擎逻辑，字典化=让管理员能打断引擎）。被逻辑按字面值引用的字典值是**保留值**（`admin/router.py::RESERVED_DICT_VALUES`：`hr_dept_type.site` 场所识别 / `hr_employ_type.part_time` 兼职冲突校验），字典 CRUD 拒绝删除/停用/改名（标签可改）——**新增按字面值引用字典值的逻辑时必须同步登记保留值**。校验一律在 router 层按字典启用值做（`org_router::_assert_position_enums` / `admin/router.py::_assert_dept_type` / `employee_router::_assert_employee_enums`，字典缺失回落常量）；出参标签走 `org.py::dict_label_map`（含停用项、请求内记忆化）。
- **单据编号一律自动发放，人工通道已封死**（0.60.0）：`_doc_no` 家族（ehs/mes/maint/metrology/quality 五份拷贝）与直连点（quality inspection / shipment / scan_check / compliance install·mod）统一为 `values.pop(key)` 后**恒** `next_unique_no(...)` —— **不要恢复 `values.pop(key) or next_no(...)` 的「可传号」模式**（客户端传号被忽略是有意行为，测试守这条）。安全三单（safety plan/inspection/hazard）与任务条目 `ItemIn.report_no` 的入参字段已移除，更新不可改号。**保留人工的编号**（外部来源/设计例外）：`invoice_no`（税务发票号）· `cert_no`（机构证书号）· 检测外部报告号 · `prj_quote.version_no` · 数模 `asset_id`（0.36.0 设计）。编号规则业务类型目录 = 字典 `numbering_biz_type`（种子 `NUMBER_BIZ_LABELS` 与 `NUMBER_RULES` 同源）——**新增编号类型要同时加 NUMBER_RULES 规则与 NUMBER_BIZ_LABELS 标签**；`NumberRuleIn.biz_type` 无白名单（UI 下拉为字典目录）。停用规则 = 对应域停止发号（`next_no` 抛 ADMIN_NUMBER_CONFLICT），编号规则页要有此提示意识。
- **主数据编码自动发号与项目主数据强制选择**（0.61.0）：存货/仓库/库位/样车样件 `code` 在创建时恒 `svc.next_asset_no`（`_NO_SOURCES` 已登记 4 类：inventory_item→WL / warehouse→CK / warehouse_location→KW / prototype→YC）、更新不接收 `body.code`、前端输入框禁用（i18n `codeAuto`）——**不要恢复人工编码通道**；员工工号按用户决策**暂留人工**（人员不多），设备/固定资产/工具/工装/许可/平台/刀路/受控文件等铭牌与体系标识也保留人工。**项目 `managerName`/`deptName` 只传文本（无 ID 且无兜底）→ 10001**（`project/router.py::_assert_project_refs_selected`，三入口 create/update/from-contract 都接了；from-contract 的 `contract.handler_id` 与更新时项目已有 ID 视为兜底，存量文本保留不拒）——前端 ProjectList 只提交 ID。**不要**把校验放进 `_derive_project_refs`（更新路径的 `body.xxx or p.xxx` 回退会误伤存量）。`DeptIn.site_code` 非空须匹配 `SITE_CODE_RE`（字母数字开头 + 字母数字下划线连字符 ≤32）。
- **制造域任务关联 / 审批 SLA / 观感修正**（0.62.0，FB202612170001 第三波）：
  - **制造域 `task_id`**：工单/油泥批次/工程变更/检验单软引用 `task_task.id`（BIGINT NULL，**不建外键**，迁移 `d12b3c4d5e6`，存量不回填）；编号仅展示、**ID 为关联主键**（草稿任务不占号）。refs 新 kind `task_id`（`blocked=("stopped",)`、`search_col="task_no"` —— `RefKind` 新增 `search_col` 字段供 `options()` 关键词附加列）；mes/quality 的 fieldspec 用 `ref_select` + `_coerce_task_id`（字符串 id 转 INT，空值=解除关联）；四台账 `filter_cols` 放行；前端 `refOptions.ts::REF_KINDS` 同步登记。**新增跨域引用照这个三件套**（refs kind + fieldspec ref_select + 前端 REF_KINDS）。
  - **审批催办**：`POST /approval/instances/{id}/urge`（仅登录 + 发起人本人或超管，否则 403）；同一实例每小时一次 —— **限流窗口两侧都用数据库时钟**（`func.now() - INTERVAL 1 HOUR`），见「已知坑」的时钟条目。前端入口 = 流程中心「我发起的」页签 running 行 ActionBar（Bell + confirm）。
  - **审批 SLA 扫描**：`approval/timeout.py::scan_overdue`（不 commit）+ `approval/scheduler.py`（每日 08:20，第 4 个调度器，`main.py` lifespan 启停）；两级阶梯（默认 48h 提醒审批人 / 96h 升级给审批人部门负责人〔主部门起向上 ≤3 级、排除本人〕+ 发起人兜底）；计时口径 = `approval_task.create_time`（依次签只建当前人待办）。配置落 `sys_config` 的 `approval.timeout.*`，经「流程与事件开关」面板 `sla` 块读写（复用 `admin:automation:list/edit`，阈值倒挂拒绝）。**代理审批未做**（转办已覆盖手动场景）。
  - **回收站类型列**：`admin.recycle.resource.*` 翻译 78 个资源码（未登记回落原文）；保留期文案=全局口径。合同/任务表单占位符上下文化。
- **比较 `server_default=func.now()` 落库的时间戳必须用数据库时钟**（0.62.0）：部署环境实测 **MySQL(UTC) 与应用(UTC+8) 差 8 小时** —— 凡与这类列做时间窗比较（限流 / 滞留判定），两侧都要走 DB 时钟：SQL 侧用 `func.now() - text("INTERVAL 1 HOUR")`，Python 侧用 `db.scalar(select(func.now()))` 取「现在」。**不要**拿 Python `datetime.now()` 与这类列混比（窗口会整体偏移失效 —— 催办限流曾因此永不命中）。`approval/timeout.py::scan_overdue` 与 `approval/router.py::urge_instance` 是范本；测试回拨时间也要用同一时钟（`tests/test_approval_timeout.py::_backdate_pending`）。

### 导航检索（0.40.0）

> 全站导航优化第 1 批（共 4 批：N1 检索层 / N2 收藏夹 + 角色预设 / N3 结构治理 / N4 员工任务入口）。
> **零后端改动、零迁移、零权限码变更** —— 侧栏搜索框与命令面板共用一套索引、评分与排序。

- **单一实现**：`frontend/src/layout/useNavSearch.ts`（索引 / 评分 / 排序，纯函数优先、带单测）+ `frontend/src/layout/navVisits.ts`（访问记录，单独成文件以免把 i18n / 拼音 / 菜单树依赖拖进 `router/guards.ts`）。**不要再在别处写一套菜单匹配** —— 侧栏与命令面板必须同源，否则同一个词两处搜出不同结果。
- **拼音**：`pinyin-pro`（MIT），每个页面预计算 `full`（全拼）与 `first`（首字母）并缓存；英文标题两者都是标题本身的小写去空格。
- **别名只做消歧**：i18n 命名空间 `frontend/src/locales/{zh-CN,en-US}/nav.json`，键 `nav.alias.<MenuName>`、值为逗号分隔别名。键名必须是 `MENU_TREE` 里**真实存在**的 `name`（`Materials` 已下线，别给它加）；中英键集必须一致。**不动菜单结构、不动权限码挂载、不合并同名入口的数据**（`sales_quotation` 与 `prj_quote` 仍是两张表）。
- **访问频次只落本地**：`localStorage['bs.navVisits']`（上限 200、按最近时间淘汰，同毫秒按写入顺序倒序），**由 `router/guards.ts::afterEach` 全局单点记录且只记 `auth.allMenuPaths` 里的菜单页** —— 详情深链（`/task/tasks/12`）不占名额；**不要**在侧栏 / 命令面板 / 移动端抽屉里各自再记一次（会重复计数）。
- **评分阶梯**：标题精确 100 > 标题前缀 90 > 标题子串 80 > 别名精确 78 > 别名子串 70 > 全拼前缀 60 > 全拼子串 50 > 首字母前缀 40 > 首字母子串 30 > 路径 20 > 分区名 15；同分按访问频次、再按标题长度升序。分区名分数最低是刻意的（搜「模型中心」仍列出该区页面，但绝不压过真正同名的页面）。
- **侧栏**：展开态顶部搜索框（`/` 聚焦、`Esc` 清空、回车跳第一项；有输入时菜单区换成扁平命中列表）；折叠态是放大镜按钮 → 打开命令面板。**分区手风琴逻辑不动**。
- **新增 i18n 命名空间要同步 `src/i18n.test.ts` 的 `toHaveLength`**（0.40.0 起是 **34**）；测试里的中文**断言数据**行尾要带 `// scan-literal-ignore`，`it()` 描述一律写英文（`scan:literal:strict` 在 build 里拦中文面量，注释会被剥离所以注释里可以写中文）。

### 收藏夹合并 + 角色导航预设（0.41.0）

> 全站导航优化第 2 批。**收藏夹只有一份数据**（`prefs.navShortcuts`），侧栏「我的常用」/ 标签栏 `ShortcutBar` / 菜单项 hover 星标 / 移动端抽屉首段都渲染同一批条目；角色预设是**角色级配置、全员共享**，个人一旦自定义过就不再覆盖。

- **单一数据源**：`frontend/src/composables/useShortcuts.ts`（`MAX_SHORTCUTS` **12 → 20**）。prefs key 仍是 `navShortcuts`、CSV `path:color`、`EMPTY_CSV = '-'` 表示「用户清空过」（与「从未自定义」的 `undefined` 区分 —— 预设播种只看后者）。**不要再建第二套收藏表 / 第二个 prefs key。**（**0.88.0 起渲染方只剩标签栏 `ShortcutBar` 与菜单项星标** —— 侧栏 / 移动抽屉的收藏列表段已改为「功能导航」）。
- **`sys_user_pref.pref_value` 是 `VARCHAR(1024)`**（迁移 `o2b3c4d5e6_nav_pref_widen`）：20 项 `path:color` 约 600 字符，255 必然溢出。**`upsert_prefs` 查同 `(user_id, pref_key)` 时不过滤 `deleted`**（唯一约束不含 `deleted`，命中软删行必须**复活**而不是再插一行撞键）；键 ≤ 32 / 值 ≤ 1024，超长 → `30013`（`ADMIN_PREF_INVALID`）。测试库用 `create_all` 不改既有列 → `tests/conftest.py` 里有一条 `_modify_column("sys_user_pref", "pref_value", ...)`，删掉就红。
- **角色预设落 `sys_config` 键 `nav.preset.<role_code>`**（`admin/service.py::get_nav_preset` / `set_nav_preset` / `nav_preset_for_user`），**刻意不并进 `RoleIn`** —— `PUT /admin/roles/{rid}` 是 `setattr` 全量覆盖，前端漏传字段会被重置。新端点 `GET/PUT /admin/roles/{rid}/nav-preset`（`admin:role:edit` + 审计 `role_nav_preset`）。
- **写入即校验**：页面路径必须 ∈ `all_menu_paths`、分区名必须 ∈ 顶层可见菜单 `name`、常用页**去重后** ≤ 20、配置键 ≤ 64（`sys_config.key` 是 `String(64)`）—— 任一不满足 → `30014`（`ADMIN_NAV_PRESET_INVALID`）。注意上限按**去重后**计数（重复项不占名额）。
- **`GET /auth/me` 下发 `navPreset` 时必须按可见菜单过滤**（`menu_tree_for_user`）：按启用角色合并（`openZone` 取第一个有值的、`favorites` 去重保序）后，用用户可见的顶层分区名 / 叶子 path 再过滤一道 —— 角色级配置不该变成越权入口。`/auth/me` 无 `response_model`（直接 `return service.me(db, user)`），加键不用改 `MeOut`。
- **播种口径**：收藏夹在 `prefs.navShortcuts` **未设置**时用 `navPreset.favorites` 播种（菜单树里查不到的路径跳过），没有预设才回落旧的 `/workbench` + `/approval`；默认展开分区在 `localStorage['bs.navZoneOpen']` **不存在**时用 `navPreset.openZone`（按顶层菜单 `name` 匹配业务区），且**命中预设时不落盘** —— 预设保持权威直到用户手动切换。**用户手动改过之后一律以个人为准，不再覆盖。**
- 错误码 `30013`–`30014` 双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。

### 导航结构治理（0.42.0）

> 全站导航优化第 3 批。**零迁移、零新端点、零权限码变更** —— 只改 `MENU_TREE` 里的 `parent` 与顺序，菜单 `name` / `path` / `component_key` / `permission` **一个都没动**，所以角色授权（`sys_role_menu` 指向页面 id）与既有深链全部原样有效。

- **系统管理 5 组 → 4 组**：`SysOrg`（用户 / 角色 / 部门 / **菜单管理**）· `SysData`（字典 / 编号规则 / 流程定义 / 流程包 / **系统设置 / 流程与事件开关 / 邮箱验证码登录 / 知识中心设置**，标题「流程与数据」→「平台配置」）· **新建 `SysAudit`「审计与数据」**（审计日志 / 回收站 / 数据维护 / 变更日志 / **OA 流程统计 / OA 流程处理**）· `AiCenter`。`SysOps` 与 `OaAdmin` 迁空后下线（进 `REMOVED_MENUS`）。
- **模型中心**：新建 `McChange`「变更管理」把 `ChangeRequests` 从 `McMes` 提出来（单页目录）；目录标题改员工语言（数模与刀路 / 加工执行 / 质量 / EHS / 交付发运 / 系统集成 / 看板与数据质量）。
- **目录下线必须先迁空**（本批最大的坑）：`init_data._retire_menus` 连带子项**不区分按钮与页面** —— 目录还挂着页面时把它加进 `REMOVED_MENUS`，会把页面一起软删、页面自己的角色授权物理删除（权限码就指向自己，无处可改挂）。0.42.0 起 `RETIRE_ONLY_IF_EMPTY = {"SysOps", "OaAdmin"}`：**还有非按钮子页面时只打印 `[seed] WARN skip retiring ...`、不下线**。所以 `scripts/migrate_nav_zones.py` 的「种子 → reparent → 再种子」天然安全（第 2 步跳过、第 3 步迁空、第 5 步才收空目录），单跑 `python -m app.seeds.init_data` 也不会破坏存量数据。
- **落地顺序**：`uv run python scripts/migrate_nav_zones.py`（幂等、无 dry-run）→ 核对它打印的 `reparented:` / `soft-deleted:` / `renamed:` 行（**预期零 `soft-deleted`**）→ 再跑一次确认无输出。迁移前用 `CREATE TABLE sys_menu_bak AS SELECT * FROM sys_menu` 备份（本机无 mysql 客户端）。
- 新建目录必须**带 children**（空目录会被 `useNavZones.ts::visibleMenus` 隐藏，却仍出现在 `/admin/menus/tree` 里让结构断言变红），图标只能用 `frontend/src/icons.ts` 已注册的名字（`Files` / `EditPen` 均已注册）；目录 `permission=""`（纯目录，避免 `perm_to_id` 撞车）。
- `tests/test_batch_e_nav.py` 断言 `System` 子项与 `McMes` / `McChange` 子项；`tests/test_menu_i18n.py` 校验 `MENU_TREE` 里每个 `menu.*` 键双语存在（新增 `menu.sysAudit` / `menu.mcChange`）。`menu.sysOps` / `menu.oaAdmin` 词条**保留** —— 未迁移的存量库里目录还在，缺词条会渲染成原始键名。

### 导航体验与全站指南（0.50.0）

> 纯前端改动（无迁移、无后端接口变更）。

- **导航层级**（`SideNav.vue` + `SideNavItem.vue`）：顶级分区 = 底色块 + 大一号字号 + 加粗 + 图标，
  当前分区加主色竖条；分区内下级整体右移并加左侧引导线；二级目录加粗次级色、叶子常规字号。
  改样式时别把 `.nav-zone-title` 退回成「小号灰字」—— 那正是 0.50.0 之前层级分不清的原因。
- **收藏夹默认折叠**：`bs.navFavCollapsed`（默认 `'1'` = 折叠），桌面侧栏与 `MobileNavDrawer` **共用同一个键**；
  手动开关，与分区手风琴互不排斥。（**0.88.0 起侧栏 / 抽屉的收藏段已改为「功能导航」**，此键不再使用；收藏夹仍在标签栏快捷条与星标）。
- **右侧「相关操作」**：`layout/relatedActions.ts`（路由前缀 → 目标菜单路径，40 条规则）+
  `layout/RelatedPanel.vue`。**目标标题 / 图标 / 权限全部由菜单树派生**（无权限的目标自动不出现），
  当前页没有相关操作时**整个面板不渲染**（宽度 0，不影响既有布局）；折叠状态 `bs.relatedOpen`。
  新增页面想给「下一步去哪」时，改 `RELATED_RULES` 即可，别在页面里写死链接。
- **全站导航总览**：`workbench/components/NavAtlas.vue`（工作台 widget，`myWork` 4 列 + `navAtlas` 8 列）。
- **全站指南（系统说明书）**：`frontend/src/modules/guide/guide.md` + `pages/GuidePage.vue`（路由 `/guide`，
  侧栏左下角「反馈」下方入口，不占菜单）。自带极简 Markdown 解析 `markdown.ts` ——
  **刻意不用 `v-html`**（行内标记解析成 token，由 `components/MdInline.vue` 渲染；ESLint `vue/no-v-html` 会拦）。
  **铁律：以后任何功能新增 / 下线 / 流程变化，都要同步更新 `guide.md`**（它是给用户看的说明书，
  不更新就等于系统没有说明书）；`markdown.test.ts` 会校验目录锚点唯一、章节标题不重复。

### 功能导航（0.88.0）

> 侧栏「我的常用」改为「**功能导航**」入口：点击后把**除系统管理外**的全部导航平铺成列
> （`layout/FuncNavPanel.vue`，与系统管理 mega menu 0.74.0 同款式 —— 每分区一列、
> 二级目录作列内分组小标题、当前路由所在分区标题主色）。

- **数据完全同源**：`FuncNavPanel` 直接用 `useNavZones` 的 `zones`（已剔除系统管理、已按权限过滤）
  + `collectLeaves` —— **不要在面板里另算一份可见性**。工作台是顶级独立菜单（始终钉在侧栏顶部），不进面板。
- 入口两处：展开态侧栏顶部按钮（`bottom-start` 浮层）+ 折叠态图标轨按钮（`right-start`），
  共用 `funcNavVisible` / `usePopoverA11y`（`popper-class="nav-funcnav-pop"`，方向键 / Esc / 焦点归还）。
  移动抽屉 `MobileNavDrawer` 首段同替换（同一组件）。
- **收藏夹数据本身保留**：`useShortcuts` / `prefs.navShortcuts` / 角色预设播种 / 菜单项 hover 星标 /
  标签栏 `ShortcutBar` 全部不变；只是侧栏与移动抽屉不再渲染收藏列表段（`bs.navFavCollapsed` 不再使用）。

### 模型中心·项目中心与 WBS 工序流转（0.51.0）

> 用户在旧系统里最看重的是**项目工作台六页签 + WBS 甘特 + 运营看板**；整合后它们不在模型中心、
> 甘特也没画关键路径/连线/今日线，于是「找不到了」。本批把它们放回模型中心（数据仍是同一份 `prj_*`）。

- **菜单**：`ModelCenter → McProject`（**排第一位**，项目是主干）→ `McProjects`（项目台账）·
  `McWorkspace`（项目工作台，路径 `/modelcenter/workspace`，深链 `/modelcenter/projects/:id` 走 extraRoutes）·
  `McOpsBoard`（运营看板）· `McAtlas`（全景对照）。权限码 `project:center:{list,workspace,board,atlas}`
  —— **一个权限码只能挂一个菜单**，所以不能用 `project:list`；`mc_pm` 的 `project:` 前缀授权会自动带上。
- **后端**：`project/center_service.py`（聚合口径）+ `project/center_router.py`（同前缀分文件）：
  `GET /project/center/workspace/{pid}` · `GET /project/center/board`。
  权限用 `require_any_perm(新码, "project:list")` —— 只拿到模型中心菜单的角色也能读。
- **合同信息只读引用**（`_contract`）：项目表**不双写**合同金额/日期，从 `ctr_contract` 读并给跳转链接。
- **WBS 工序流转**（`project/wbs_flow.py`）：`accept`（未开始/待接收 → 进行中）·
  `submit`（仅进行中；**前置必须全部完成**；**必须填报工时**；→ 完成 + 100%）·
  `rollback`（本行回未开始、上一道回进行中，两边进度归零，必须填原因）。
  进度与日志仍走 `service.record_progress`（**单一真相**），通知走 `common/notify.py`
  —— **UI 与旧系统一致，底层是我们自己的统一底座**。
- `prj_project_task` 扩 4 列（`actual_man_hours` / `actual_cnc_hours` / `last_progress_at` / `last_progress_by`）；
  手工行也能填 `wbs_code` / `phase` / `is_critical`。
- 甘特（`ProjectGantt.vue`）在**本行 renderItem 里**画关键路径描边、今日线与前置折线
  （`api.coord` 直接算坐标，**不新增 series** —— custom 系列上 `markLine` 不生效）；
  `dependsOn` 既认 WBS 编码也认行 id（模板写编码、手工行可能写 id）。
- 全景对照的数据在 `project/data/mcAtlas.json`（**菜单改版要同步改它**，否则对照表会过期）。

### 工作台自定义看板 / 文档查看器 / 授权对象选择器（0.52.0）

> 纯前端 + 2 个只读端点，无迁移。

- **看板模型** `workbench/boards.ts`（纯逻辑，有单测）：`dash.index`（当前看板 + 顺序）+
  `dash.<看板 id>`（名称 + `[[数据集, 宽度], …]`）。**每个看板一个偏好键** ——
  `sys_user_pref.pref_value` 只有 1024 字符，一个键装不下多看板；上限 6 看板 × 12 卡片。
  老格式 `prefs.dashboard`（`{widgets:[{key,visible}]}`）自动迁成默认看板。
- **数据集目录** `workbench/datasets.ts`：`kind: 'widget'`（既有卡片）+ `kind: 'list'`
  （**新增的各业务域数据集**，统一由 `DatasetCard.vue` 渲染，**每行带深链**）。
  新增数据集只加一条配置；**`load` 里不要写死中文**（非组件里用 `i18n.global.t`）。
- **文档查看器** `knowledge/preview.py`：`kind` = `image` / `pdf`（浏览器原生）/ `html`（docx · xlsx · pptx · csv 的
  带版式片段）/ `text` / `none`。**片段必须 `html.escape` 全量转义、只含语义标签**（前端 `v-html`）；
  pptx 直接解 zip 读 `ppt/slides/slideN.xml`（**不引 python-pptx**）。图片与 PDF 前端走 blob（直连 `/raw` 不带鉴权头）。
- **授权对象候选** `GET /knowledge/permission-options?type=user|role|dept`（挂 `knowledge:document:share`，
  不要求管理员权限）—— 别再让用户手填对象 id。
- 侧栏「我的常用」与 `ShortcutBar` 共用 `useShortcuts().reorder`，两边都支持拖动排序。

### 删除安全 / 引用选择器 / 反馈附件 / 全流程整改（0.53.0）

- **删除三步**（`common/impact.py` + `useDangerDelete.ts` + `DangerDeleteDialog.vue` + `DangerZone.vue`）：
  列表 `ActionBar` 默认隐藏 `delete` / `remove` 动作；有详情页的删除统一放到详情 / 抽屉底部 `DangerZone`，
  没有详情页的台账才用 `dangerRequest` 在行内触发。点击先 `DELETE ?dry_run=1` 预演关联影响（`recycle.track()`
  在 `DRY_RUN` 上下文抛 `ImpactPreview` → 200 信封），弹窗列出引用计数并要求勾选确认，确认后真删仍走回收站。
  **不要在列表行里再直接 `key: 'delete'`**；新删除动作记得配 `dangerRequest` 或放进详情 `DangerZone`。
- **回收站保留期**：只允许 `30 / 90 / 180` 天（`recycle.RETENTION_OPTIONS`，非法 → `30015`）；
  每日 03:20 `recycle/scheduler.py` → `jobs.purge_expired` 自动彻底清除超期条目（Redis 日锁、fail-closed）。
- **通用引用候选** `GET /modelcenter/ref-options?ref=<kind>&q=`（`refs.options`，按 `KINDS` 的 `blocked`/`where`
  过滤）；`LedgerPage` 对所有 `f.ref && hasRefOptions(f.ref)` 的字段自动渲染远程下拉（`refOptions.ts`）。
  **新增 ref kind**：`refs.KINDS` + `NAME_COLS`（名称列）+ 前端 `REF_KINDS` 三处同步。
- **反馈附件**：`feedback/attachments.py` 允许图片 + 常见文档（PDF/Office/txt/md/csv），上限 20MB，
  校验仍走统一附件的扩展名白名单 + 魔数；前端详情把图片渲染为缩略图、文档渲染为下载条。
- **整改要点**：流程状态机错误文案用本流程自己的 `edge_label` + 中文状态；`apply-transition`/`ledger` 的
  `dryRun` 不落库；项目已结项只读 / 状态走状态机；评审 close 必须选结论；成本汇总 `total` = 实际成本；
  数模资产首版不要求 `changeReason`、升版必填；`apply-template` 支持指定新建行默认负责人。
- **迁移 head** 更新为 `y2b3c4d5e6_review_conclusion.py`（其前 `x2b3c4d5e6_unify_collation.py`、
  `w2b3c4d5e6_wbs_lifecycle.py` …）。

### 后台 API Key 管理（0.54.0）

> 后台发放可调用接口的 API Key，替代用户名 / 密码登录给脚本 / 集成方使用。

- **表**（`admin/models.py`，迁移 `z2b3c4d5e6_api_keys.py`）：
  `sys_api_key`（BaseModel：名称 / `key_prefix` / `key_hash`(sha256) / 归属账号 / `permissions` JSON /
  `rate_limit_per_minute` / `rate_limit_per_day` / `status` / `expires_at` / `last_used_at` / `last_used_ip`）；
  `sys_api_key_call_log`（`AppendOnlyModel`，无 deleted / 改删端点；登记 `RETAINED_AUDIT_TABLES` +
  `recycle.PURGE_PROTECTED_TABLES`，一键清空不碰；`sys_api_key` 在 `_PURGE_TABLES`）。
- **认证**：`X-API-Key` 头由 `core/deps.py::get_current_user` 优先于 Bearer 解析 →
  `admin/api_keys.py::authenticate` 返回 `ApiKeyPrincipal`（代理归属 User，但 `role_codes` 只有授予 `*` 时为
  `["super"]`，`perm_codes` 是 Key 的授权集合展开；**`user_perms` 对 `is_api_key` 不走 user_id 缓存**，避免与归属账号串权限）。
  归属账号被停用 / 锁定 / 删除 → Key 立即失败（20021）；频率超限 20022 / 429。
- **权限**：`permissions` 是显式权限码数组（支持 `prefix:*` / `*`），**不继承归属账号角色**；非超管只能授予自己拥有的权限。
  权限目录来自 `sys_menu.permission`（`GET /admin/api-keys/permissions`）。
- **限流**：`ratelimit.hit("api_key_min"|"api_key_day", "key", str(key.id), limit, 60|86400)`，0 = 不限。
- **调用历史**：`main.py::api_key_log_middleware` 在响应返回后写 `log_call()`（独立 `SessionLocal`，失败不影响业务）；
  限流 429 也会留痕（`get_current_user` 在限流前写 `request.state.api_key_ctx`）。
- **明文 Key 只返回一次**：创建 / 重置响应 `{item, key}`；数据库只存 sha256 与 `key_prefix`；审计 detail 不含明文。
- **权限码** `admin:api_key:{list,create,edit,delete}`，菜单 `menu.apiKeys`（系统管理 → 组织与权限 → API Key 管理）；
  前端页 `admin/pages/ApiKeyList.vue`（详情抽屉 + 底部 DangerZone 删除）。新增 ref/删除动作遵守 0.53.0 口径。

### 反馈系统简单 CI 闭环（0.56.0）

> 流程：`open 待处理 → in_progress 处理中 → resolved 已处理（待验证） → closed 已关闭（用户确认）`；
> 用户对 `resolved` / `closed` 均可**复议重开**（`→ open`）。

- **开发者只能推进到 `resolved`（已处理）**：`triage` 设置 `closed` 与 `reply.nextStatus=closed` 均返回 66002
  「请先标记为已处理，等待提交人确认后关闭」；`TRANSITIONS` 中 `open/in_progress` 不再直达 `closed`。
- **提交人确认**：`POST /feedback/feedbacks/{fid}/confirm`（仅 reporter，`resolved → closed`，回复 kind=`verify`，
  `resolution` 保持 fixed）→ 通知开发者/指派人。
- **提交人复议**：`POST /feedback/feedbacks/{fid}/reopen`（仅 reporter，`resolved/closed → open`，`content` 必填，
  回复 kind=`reopen`，清空 `resolved_at/closed_at/resolution`）→ 通知开发者重新处理。
- **回复类型**新增 `verify` / `reopen`（由确认/复议接口产生，通用 `add_reply` 拒绝手工指定）；
  详情出参新增 `canConfirm` / `canReopen`。前端 `FeedbackDetail.vue` 的验证卡片 + `ReplyEditor` / `TriagePanel`
  均隐藏 `closed` 选项。
- `feedback_api.py` 用 **`resolve`**（fix 回复 → resolved）不再 direct close；等待提交人确认/复议。
- 站内通知：开发者回复 → 通知提交人；提交人确认/复议 → 通知开发者（+ 指派人）。

### 全面测试报告整改·第一波（0.59.6 · FB202612170001）

> 逐项核实线上全面测试报告后的第一批修复。报告基于**生产旧版**实测，多项已在 0.59.x 修复
> （核实结论逐条回复在反馈单里）；以下是本批代码口径。

- **结算审批闭环（P0-1）**：种子新增 `settlement_approve`（biz_type=settlement，两级顺序）。
  `finance/router.py::_submit_settlement_flow` 的判定顺序是**先 `registry.flow_enabled` 再
  `resolve_definition`**——总开关关闭时即使有定义也走人工直通（否则 `engine.start` 的 70006
  会把「关开关」变成「结算创建整体打死」）。新增结算测试必须 `approve_instance("settlement", sid, times=2)`。
- **流程定义同 code 单启用版本（P0-3）**：`update_definition` 启用某版本时
  `_disable_other_enabled` 自动停用同 code 其它启用版本。存量实例按 `definition_id` 锁定
  版本继续流转（引擎处理中**不校验** enabled），停用旧版不影响在途单据；空节点定义发起时
  本就有守卫（engine.start 拒绝）。`test_flow_versioning.py` 的断言已按新策略更新
  （v2 创建后 v1.enabled==0）。
- **种子流程全面 fail-closed（P0-4 代码侧）**：`_seed_flow` 对新建与存量种子定义一律
  `_ensure_block_option`（`approverEmptyAction=block` + `handlerEmptyAction=block`，只动这两个
  键、节点保留管理员改动）；组织节点解析不到人 → 70007 阻断，不再 auto_pass。**引擎默认策略
  仍是 auto_approve**——全局翻转会立即打死未配置组织数据的存量流程，需与部门数据治理协同后
  另行决策（别擅自改 `_empty_node_assignees` 的默认值）。
- **台账批量富化钩子**：`modelcenter/ledger.py::Ledger.enrich(db, items)`——列表/详情/导出
  三条出参路径统一调用（`out` 是单行纯函数拿不到 db）。首个使用者：`quality/router.py::
  _enrich_inspection`（检验人账号 → `inspectorName`，导出列同改）。新增「账号→姓名」类展示
  字段一律走 enrich，别在 `out` 里查库。
- **结项日期**：`ClosureIn.close_date` 校验 `<= 今天`（不填则审批通过时落当天）。
- **术语**：task_type / task_owner_rule 的 windtunnel 项 label「风洞实验」→「风洞试验」
  （value 不变；`_seed_dicts` 只插不改，存量库靠种子内的定向替换语句）。
- **测试基建坑（本批踩过）**：① 流程开关有 **Redis 共享缓存**（`settings._raw_value`）——
  测试里直接 SQL 写 `sys_config` 后必须 `settings_svc.invalidate_switch(key)`，否则 `flag()`
  读旧值（`test_settlement_amount._manual_flows` 与开关直通用例已修）；② 测试库是
  **bizsys_test**（conftest 把 DB_URL 库名替换）——独立脚本直连 .env 会连到**开发库**，
  清理/核查残留数据时必须同样替换库名；③ 跨次运行残留的 running 审批实例会让固定 biz_id
  撞 70004——`test_flow_versioning` 已改随机 biz_id。

### 全面测试报告整改·第二波（0.59.7 · FB202612170001 + 会话内反馈）

> 三个待确认问题的答复（2026-12-18）落地：审批链可自定义（开关打开、链路随意）；
> 税号做旧证开关；下拉必须来自数据源/字典、经办人关联内部掌印人。

- **任务立项审批（P0-2）**：种子新增 `task_approve`（biz_type=task，两级）。
  `task/service.py::_submit` 的判定顺序与结算单**同口径**：先 `registry.flow_enabled` 再
  `resolve_definition`——开关关闭时即使有定义也直通（否则 engine.start 的 70006 会把
  「关开关」变成「任务提交整体打死」）。新增任务提交测试一律
  `approve_instance("task", tid, times=2)`；「无定义直通」前提已失效，开关直通用例见
  `test_f3_flow_driven.py::test_task_submit_switch_off_pass_through`。
- **税号校验 + 旧证开关（§四.4）**：`crm_customer.tax_legacy`（迁移 `c12b3c4d5e6`，不回填）；
  `CustomerIn` 的 `_tax_no_format`：税号非空且非旧证 → 必须 18 位 USCC（`USCC_RE`，
  GB 32100-2015 字符集，大小写不敏感）。**测试里的假税号一律用 conftest `uscc_no(suf)`**
  （合法 18 位样本 + 唯一后缀防查重撞车）——别再写 `f"913401XX{suf}"` 这类假值。
- **合同经办人/盖章类型（§四.12）**：经办人 = 内部账号选择（RemoteSelect
  `/admin/users/options`），后端 `_apply` 给了 `handler_id` 就按主数据派生姓名（不信任
  客户端文本）。盖章类型字典 `contract_seal_type` **value 用中文本身**——存量 seal_type 是
  自由中文文本、AI 解析结果也是中文，value=英文码会对不上（OA 用章表单同口径）。
  下拉原则：只来自数据源/字典，不写死选项。
- **字典管理页左栏**：`minmax(240px, max-content)` 自适应 + code/name nowrap——固定窄宽会把
  中文名压到零宽逐字竖排（会话内反馈）。改 grid 轨道时注意 `min()` 不接受 max-content
  关键字（整条声明会失效），用 `max-content` 或 `fit-content(<length>)`。

### 线上反馈闭环流程（0.55.1 起；0.58.1 起强化归因与完结口径）

- **获取**：开发环境用 `backend/scripts/feedback_api.py list --status open`（读 `backend/.env` 的
  `FEEDBACK_API_KEY`，key 归属账号 `david` / 杜庆丰，具备 feedback 回复/定级权限；**密钥不入库**）。
- **修复**：核对反馈后改代码并跑测试。
- **CHANGELOG 归因（强制）**：每一项针对线上反馈的修复说明，必须注明**提出人和提出链接**，格式：
  `【提交源：线上反馈 <单号> · 提交者：<姓名>（<部门>） · 时间：<createTime> · 链接：https://portal.hmvic.cn/feedback/<id>】`
  （`<id>` 是反馈数字 id，详情页路由 `/feedback/:id`；一单多修或一修多单时每条都写全）。
- **最终修复答复（强制）**：每修复完一项反馈，必须通过 API 给该反馈回复**最终修复说明**，
  内容三要素缺一不可：**修复说明（改了什么、如何验证）/ 修复时间（日期）/ 修复版本号（语义化版本）**，
  并用 `feedback_api.py resolve <id> --content "..."` 推到 resolved（已处理/待验证）——
  `closed` 只能由提交人确认后进入（0.56.0），开发者不直接关闭。
- 规则：不要用管理员密码登录代替 API Key；不要在回复/脚本/日志中泄露 Key。

### WBS 反馈整改：负责人联动 / 工时日报 / 里程碑状态 / 更新履历（0.55.0）

> 对应线上反馈 FB202612150002/003/004/005（蒋侃）。迁移 `a12b3c4d5e6_wbs_feedback.py`。

- **负责人必须关联系统账号**：`project/service.py::resolve_task_owner()` —— 有 `ownerId` 按账号派生
  `owner_name`；只给 `ownerName` 时精确匹配启用账号（唯一），找不到/重名/停用 → `99126`。
  新增 / 编辑工序、套用模板（显式 owner）都走它；前端一律用 `RemoteSelect(/admin/users/options)`，
  **不再允许手工输入负责人姓名**。
- **WBS 操作权限**：前端行操作按 `project:progress:edit`（接收/进度/提交/回退）与 `project:edit`
  （插入/编辑/删除）显示；后端端点本就 `require_perm` + `wbs_flow.can_flow`（超管/项目编辑/负责人）。
  管理员、`mc_director`、`mc_pm` 通过 `project:` 前缀拥有全部项目权限。
- **更新履历**：`prj_task_change_log`（字段 `project_task_id/project_id/wbs_code/action/field_name/old_value/new_value/summary/operator_*`）
  + `project/change_log.py::write_change()`；写在 create / update（字段级 diff）/ delete / record_progress /
  accept / submit / rollback / 建议工时修改里，**不 commit**。`GET /project/project-tasks/{tid}/change-logs`。
  `gantt_data` 额外返回 `lastUpdateAt/lastUpdateBy`（取 change_log 最新一条，回退 last_progress_*）。
  **新增任何 WBS 写操作都要记得 `write_change()`**，否则「最近更新 / 更新履历」会漏。
- **工时日报**：`center_service._worklogs()` 从 `prj_task_change_log` 汇总每道工序的开始时间（最早 accept/progress）、
  结束时间（最新 submit，仅在 done 时）、实际人员/设备工时、提交人、退回次数、来源（manual=插入）；
  `prj_project_task` 新增 `suggested_man_hours` / `suggested_cnc_hours`，通过
  `PUT /project/project-tasks/{tid}/suggested-hours`（`project:edit`）修改并写履历；
  `GET /project/center/workspace/{pid}` 出参新增 `worklogs`。
- **里程碑**：`center_service._milestone_brief()` 返回 `actualDate` / `completionStatus`
  （ahead 超前 / on_time 按期 / delayed 延期：已完按实际完成 vs 计划完成比较，未完过计划日即延期）。

### 外部审计整改要点（0.57.4）

- **部门编码唯一**：`create_dept/update_dept` 预检 `sys_dept.code`（含软删行，唯一键为物理唯一）→
  业务码 `30018 ADMIN_DEPT_CODE_EXISTS`；创建/更新返回 `hr_org.dept_out` 对象（不再 `data:null`）。
- **已结项项目只读**：`project/service.py::assert_project_writable()` 被 WBS 创建/编辑/删除/进度/接收/提交/回退/
  建议工时/套用模板/自动单据/重新生成全部调用；违规 99101。
- **项目名称派生**：`project/router.py::_derive_project_refs()` —— customer/contract/manager/dept 给了 ID 就按
  主数据派生名称（创建与更新均生效），无 ID 才允许文本名。
- **工时单一口径**：实际工时只能由 `POST /project-tasks/{tid}/submit` 写入（PUT 不接收 actualManHours）；
  提交弹窗预填建议工时。
- **其他**：`safety.schemas.VerifyIn.pass` 必填；结算绑定 `submit_from=("rejected",)`；API Key 不存在与未知路由
  统一信封；种子首装默认仓库 `WH01`；结算重复确认提示「客户已确认，无需重复操作」。

### 全站上传设置中心（0.58.0）

> 所有文件上传的格式/大小集中管理。**新增上传功能时：在 `upload_policy.MODULES` 注册表加一条
> spec（含域内天花板），上传端点改为 `resolve(db, "<module>")` 取参** —— 设置页自动出现该行，
> 不要再在模块里硬编码白名单/大小常量。

- **核心**：`app/common/upload_policy.py` —— 注册表（18 个模块）+ 解析器 + 读写校验；配置落 `sys_config`
  （`upload.global.allowed_ext|max_mb` 总设置、`upload.<module>.allowed_ext|max_mb` 分项），写入即生效。
- **解析链**：分项 → 总设置 → 域内默认（`spec.default_ext`）→ 环境变量 `UPLOAD_ALLOWED_EXT`/`UPLOAD_MAX_MB`。
  零配置时行为与改造前完全一致（环境变量兜底）。
- **域内天花板（`spec.ceiling`）是代码声明的安全/功能边界**：配置结果一律与之取交集（中心设置只能收紧）；
  交集为空回退天花板本身；写入时校验（分项覆盖越界 → `10001`）。`spec.size_cap_mb` 是产品硬上限
  （feedback 20 / metrology_cert 30 / avatar 5 / logo 2 / favicon 1 MB），同样不可突破。
- **固定集合模块必须同时设 `default_ext`**（logo/favicon/avatar/metrology_cert/crm_import）——
  否则零配置时会走「环境变量 ∩ 天花板」把 env 白名单外的格式误删（曾因此弄丢 svg Logo / ico Favicon，
  `tests/test_upload_settings.py` 有守卫）。knowledge/digital_asset 的 `default_ext` 是各自的既有默认集合。
- **知识中心旧键兼容**：`knowledge.upload.allowed_ext|max_mb` 仍被尊重（`legacy_ext_key/legacy_mb_key`），
  解析链插在分项与总设置之间；`GET/PUT /knowledge/settings` 行为不变。
- **端点**：`GET/PUT /admin/upload-settings`（`admin:upload:list/edit`）、
  `GET /admin/upload-settings/policy?module=`（**仅登录**，上传组件取 accept）、
  `PUT/DELETE /admin/upload-settings/modules/{module}`；前端页 `admin/pages/UploadSettings.vue`
  （菜单「系统管理 → 平台配置 → 上传设置」）。无新增错误码。
- **反馈附件 html/htm**：域内集合含 `html/htm`（0.58.0 起），是否放行由设置中心决定；
  `INLINE_TYPES` 不含 html → 下载强制 attachment + nosniff，无内联 XSS。
- **前端消费**：`UploadFiles` 组件有可选 `accept` prop；ContractEdit 等页面经
  `api/uploadSettings.ts::getUploadPolicy(module)` 拉取 accept（拉取失败回落硬编码）。
- **回归守卫**：`tests/test_upload_settings.py` 断言注册表天花板与各模块常量一致（`ATTACHMENT_EXTS` /
  `ALLOWED_EXT` / `DEFAULT_ALLOWED_EXT` / `CERT_ALLOWED_EXT` / `AVATAR_ALLOWED_EXT`）—— 改一边必须改另一边。

## 合规基线（B9）

> 详细逐条对照见 [`docs/compliance-baseline.md`](docs/compliance-baseline.md)（原则 → 现状 → 机制 → 验收方法）。
> 需求方原始 docx 已入库：B9 落地的三个控制点为 **C1 审计证据链**、**C2 电子签名密码学绑定 + 签章后锁定**、**C3 人员授权台账 + 拦截点前置**。

- **C1 审计证据链** —— `app/common/audit.py::record()` 保持旧参数不变，新增 keyword-only 默认参数（`field_name`/`old_value`/`new_value`/`reason`/`user_agent`/`strict`），**全仓调用点零改动**。默认尽力而为（失败记 `sys_audit_failure`）；`strict=True` 或 `sys_config` 开关 `audit.strict.enabled` 时抛 30005 并由调用方 `db.commit()` 回滚。校验端点 `GET /admin/audit-logs/chain/verify`，锚点写在 **DB 之外** 的 `backend/data/audit-anchor/anchor-YYYYMMDD.txt`（只追加）→ 整链被重写/截断时锚点对不上。
- **C2 电子签名** —— `app/core/signature.py`（HMAC-SHA256，密钥 `sha256("bizsys:evidence-signature:" + jwt_secret)`，域分隔前缀与 `core/crypto.py` 不同）。NDA 用 `nda_no`（不是自增 id）参与签名；报告内容哈希含最终 PDF 字节。签章后 `report/service.py::assert_report_editable()` 抛 61003 锁定记录。
- **C3 人员授权** —— `app/modules/hr/authorization.py` + `hr_authorization` / `hr_authorization_event`。状态机 `draft→confirmed→active⇄suspended→expired/revoked`（+`approving`/`rejected`），暂停/撤销/过期**原因必填**。**四处拦截点前置**：报告编制、报告用章、检测进度录入、任务派工；超管旁路 + `auth.enforce.report`/`auth.enforce.task` 双开关。SoD 靠 `report/service.py::resolve_report_roles()` **动态探测**审批节点数（≥2 硬拦截 63008），管理员发流程新版本即生效，**代码零改动**。
- 审计、签名、授权三处的错误码（30003–30005 / 61003–61004 / 63005–63009 / 98014）**必须**在 `app/core/response.py` 与 `frontend/src/api/types.ts` **双侧登记**。
- **审计日志"开了不等于合格"**：当前只有手动校验入口，**定期审阅机制未建**（排 B10-6）。
- **B10-1 落地了"离职当日清权"的系统侧**：禁号 + 撤 MFA + 撤 B9 授权 + 代理失效 + 清 A/B 角，全部在 `hr/employment.py::effect_employment()` 里；**物理权限（门禁/钥匙/工牌）无对接**，已写「待现场确认」审计（诚实标注外部依赖，别假装已闭环）。

## 前端架构

### 目录

```
src/
├── api/          http.ts（axios 实例）+ portalHttp.ts（门户独立实例）+ types.ts（共享 DTO）+ 各域客户端
├── modules/<域>/pages/*.vue        路由页面（componentKey 映射到这里）
├── modules/<域>/components/*.vue    模块私有组件
├── components/{common,list,form,approval,assistant,flow}/
├── layout/        AppShell + SideNav + TopBar + ContextPanel + MobileDock + TabWorkspace …
├── composables/   useListPage useDict useIsMobile useDock(在 layout) useAiCapabilities …
├── stores/        auth theme tabs branding context（pinia setup 风格）
├── router/        index.ts（静态+动态路由）+ guards.ts
├── styles/        tokens/*.tokens.json → tokens.css + element-vars.css（生成物）· page.css（页面骨架）
├── locales/{zh-CN,en-US}/*.json
```

### 路由是后端驱动的

菜单树存在数据库（`sys_menu`），登录后 `auth.fetchMe()` 拿到 `MenuNode[]`，`src/router/index.ts::menuToRoutes` 转成路由，`componentKey`（形如 `task/TaskList`）经 `import.meta.glob('@/modules/*/pages/**/*.vue')` 解析到页面文件，再 `router.addRoute('Shell', r)` 挂载。菜单变更不需要改前端路由代码。侧栏分区结构见下文「导航分区」。

动态路由 `meta` 字段：`tabKey` `titleKey`（i18n 键，菜单标题由后端给 `titleKey`）`title`（回退）`icon` `keepAlive` `componentName`（对应 `defineOptions({ name })`）`permission` `menuId`。静态深链写在 `extraRoutes`（如 `/contract/contracts/:id`）。

`src/router/guards.ts` 负责：未登录跳 `/login`；首次进入时拉 `fetchMe` 并注册动态路由后**重定向到同一路径**；匹配到 NotFound 但路径在 `allMenuPaths` 中说明无权 → 403；`onError` 捕获 chunk 加载失败并一次性 reload 自愈；`afterEach` 打开/切换标签页。

### API 层

`src/api/http.ts` 只有一个 axios 实例（`baseURL: '/api/v1'`）：

- 请求拦截器带 `Authorization: Bearer <bs.access_token>`
- 响应拦截器拆信封：`code === 0` 通过；`code === 20001` 走**单飞 refresh**（`POST /api/v1/auth/refresh`）后重放原请求一次；其他非零码弹 `ElMessage.error(message)` 并 reject
- `request<T>()` 返回已拆封的 `data`；`download()` 处理 blob 与 `content-disposition` 文件名；`toQuery()` 把 `filters`/`range` 对象展开成 `filters[k]` / `range[k]`
- 门户用 `src/api/portalHttp.ts`（`baseURL: '/api/v1/portal'`，独立 access/refresh token，401 时单飞刷新；登出/改密后旧 token 立即失效）
- 二步验证通过 `X-Step-Up-Token` 头传递

每个域的客户端文件形如 `src/api/contract.ts`：一个端点一个导出函数，路径相对 `/api/v1`，共享 DTO 全部放 `src/api/types.ts`。

### 设计令牌

源文件 `src/styles/tokens/*.tokens.json`：`base`（语义色/强调色/图表色/排版/间距/圆角/阴影/**动效**/密度/布局）、`default-light`、`default-dark`、`brand-smvic`。

`pnpm token:build` 生成 `src/styles/tokens.css` 与 `src/styles/element-vars.css`（**AUTO-GENERATED，禁止手改**，ESLint 已忽略）。命名：嵌套路径 → kebab-case → 前缀 `--bs-`，如 `color.brand.primaryHover` → `--bs-color-brand-primary-hover`。

主题切换：`src/stores/theme.ts` 在 `<html>` 上写 `data-theme`（light/dark/brand-smvic）、`data-density`（comfortable/compact）、`data-accent`（6 种），并持久化到 `localStorage`（`bs.theme` / `bs.density` / `bs.accent`）；`index.html` 内联脚本在首屏前还原以防闪烁。

canvas/SVG 里 `var()` 无效，用 `src/utils/chartTheme.ts::resolveToken(name, fallback)`（`getComputedStyle` 读取）、`chartPalette()`、`statusColor()`。

### 样式与动效

`src/styles/` 加载顺序：`tokens.css` → `element-vars.css` → `reset.css` → `page.css` → `ep-fiori.css` → `motion.css` → `mobile.css`（**`mobile.css` 必须最后**，它要在窄屏覆盖令牌）。`ep-fiori.css` 是桌面端 Element Plus 表面的全局 Fiori 精修（descriptions / tabs / card / dialog / popper / breadcrumb / pagination / collapse / form-label + 选中/光标色），只动颜色/边框/圆角/投影，不动布局。

`motion.css` 提供 `bs-fade-up` / `bs-fade-in` / `bs-stagger` / `page-anim` / `pop-enter-active` / `pop-leave-active` 等类，并在文件末尾用 `prefers-reduced-motion: reduce` 全局关闭非必要动画（**新动画必须走令牌 + 该 kill switch，不能只靠动效传达状态**）。`mobile.css` 是 <768px 的全局覆盖（近全屏弹层、44×44 触控热区、字号下限）。

**动效时长/缓动只允许引用令牌**：`--bs-motion-fast` `--bs-motion-base` `--bs-motion-slow` `--bs-motion-enter` `--bs-motion-exit` `--bs-motion-curve`；**退场必须快于入场**（`--bs-motion-exit < --bs-motion-enter`）。组件里不得硬编码 ms 或 cubic-bezier。

### 布局与宽度规范

全站只有一套页面骨架与宽度体系，入口是 `src/styles/page.css` + `base.tokens.json` 的 `layout` 块。**新页面一律用 `.bs-page` 家族，不要自造 padding / max-width。**

| 类 | 用途 |
| --- | --- |
| `.bs-page` | 页面根容器：16px 内边距（`--bs-layout-content-padding`）、`--bs-color-bg-app` 底色、12px 区块间距 |
| `.bs-page--fill` | 填满滚动视口（列表页模型，表格内部滚动） |
| `.bs-page--scroll` | 页面自身滚动（详情页模型） |
| `.bs-page--flush` | 去掉内边距（容器已由 `ListPage` 提供） |
| `.bs-page-card` / `--flush` | 页面内的白卡内容块 |
| `.bs-page-header` / `.bs-page-title` / `.bs-page-actions` | 页面头部（用 `components/common/PageHeader.vue`，不要重复定义标题样式） |

宽度令牌（`pnpm token:build` 生成）：`--bs-layout-content-padding`（16px，窄屏回落 12px）、`--bs-layout-content-max-width`（1200px，门户内容列）、`--bs-layout-form-max-width`（640px）、`--bs-layout-field-max-width`（420px）、`--bs-layout-section-gap`（12px）、抽屉 5 档 `--bs-layout-drawer-{xs,sm,md,lg,xl}`、弹窗 5 档 `--bs-layout-dialog-{xs,sm,md,lg,xl}`。**抽屉/弹窗宽度只能引用这 9 个令牌**，禁止裸 px / 百分比。

**页面根一律满宽，不有限宽修饰类**（`bs-page--narrow` 与 `--bs-layout-content-narrow-max-width` 令牌已于 0.13.2 删除）。表单列要收窄就在**表单自身**上用 `--bs-layout-form-max-width`（640px）/ `--bs-layout-field-max-width`（420px）—— 限宽的页面根会让内容挤在页面中间一小块、两侧大片留白，与全站其它页面不一致（「流程与事件开关」就是这样被挤窄的）。设置页的区块卡沿用 `SystemSettings` 的写法：`el-card shadow="never"` + `#header` 里包一层 `card-title`（`font-weight: 600`）。

**三条不变量（改错就崩）**：

1. `.bs-page` 基类不得带 `min-height: 100%` —— 列表页的 `height:100%` 父链是 `el-table` 内部滚动的承重链，链断表格会塌成 0 高；需要"填满"请显式加 `.bs-page--fill`。
2. 不改变页面的滚动模型（全站并存三种：表格内滚 / 页面自滚 / `tab-content` 滚），换了会连带改掉 `TabWorkspace` 的滚动记忆与 `TaskEdit` 的 sticky 头。
3. 详情页根容器是 `--bs-color-bg-app`（灰底），内部内容块用 `.bs-page-card`（白卡）；不要把根容器刷成 surface 底色 —— 切页时背景会跳变。

`.bs-page--scroll` 的直接子块**一律 `flex-shrink: 0`**（`page.css` 已全局兜底，0.22.0）：`.bs-page` 是 flex 列容器，而 `el-card` 自带 `overflow: hidden` → **自动最小尺寸为 0**，页面比内容矮时卡片会被压扁并在内部冒出滚动条（AI 设置页的卡片曾因此被挤成一窄条）。自滚页本来就该整页滚动，内容保持自然高度即可；**不要为了"填满"给自滚页的子块加 `flex: 1` / 去掉这条兜底**（要内部滚动请显式走 `.bs-page--fill` 模型）。

**不得令牌化的"承重"像素**：`AiUsage` 的图表容器高度（ECharts 初始化时读容器高度且无 `ResizeObserver`，改成变量高度会塌陷）、`QuotationPrint` 的整块打印样式（物理尺寸语义）、`TaskEdit` 的 `scroll-margin-top: 72px`（sticky 头锚点）、`TaskEdit` 的 220px 固定侧栏、`TaskList` 的 `size="70%"` 抽屉、门户自有体系。

### 0.104.0 齐套解锁、六维校核与维保周期口径

- 齐套解锁遵守 **B-04 人工确认并留痕**：专用端点 `POST /mes/kittings/{id}/confirm-kit`（`kitting_service.confirm_kit`）确认前会实时重算，`fail` 恒拦，`unknown` 需 `acknowledgeUnknown`（`kitting.strict_unknown` 为 True 时连 ack 也不放）。确认后走 `ready` 状态并 `publish(DocumentStatusChanged(to_status='ready'))` 复用 `_on_kitting_ready` 建工单，**不要绕过它直接插工单**。自动核算的 `auto` 明细行每次重算物理替换，`manual` 行保留；`shortage_list` 只存系统缺件摘要（齐套后为空），人工备注存 `manual_note` 列。
- 受控文件「现行有效」状态值是 **`approved`**（不是 effective）；EHS 环境监测正常/异常值是 **`normal` / `abnormal`**；维保工单类型字典值是 **`maintain` / `repair` / `overhaul`**；区域隐患联锁查 `SafetyInspection.target_area`（不是 area）。写新守卫/校核前先核对枚举常量，**禁止用宽 `except Exception: return None` 把代码笔误吞成放行**（本批已踩过一次并清理）。
- `mes_work_order` `start` 边守卫为 `mes/guards.py::work_order_start_guard`（内含 `calibration_valid` + 开关式齐套/安全门禁），改工单开工规则改这里；`task_assignment` 法/环/测扩展关联列为 `doc_id` / `instrument_id` / `env_zone`（与 `apply_resource` 的主数据列独立）。

### 0.103.0 排程日历、物料预留与申领发料闭环口径

- 物料可用量唯一口径 = `app/modules/asset/material_service.py::available_stock(db, item_id, exclude_plan_id=...)`（`item_stock` 在库结存 − 其它方案 `ast_stock_reservation` 有效预留），**排程/齐套核算不要再用裸 `on_hand_map` 判断可用量**。预留只在方案发布时生效，取消方案/停止任务/发料出库时释放或核销；**出库确认核销预留时必须与扣库存同事务**（防双扣）。
- 自动排期资格：`pick_tasks` 未传 `task_ids`（全量自动排期）默认只取 `in_progress`；显式传 `task_ids` 允许把 `draft` 排入草稿预排。`find_slot` 时段推进一律走 `production/calendar.py` 工作时段函数，不要恢复 24h 顺移。
- 物料申领 `material_req` 是 `registry.BINDINGS` 的 `managed=False` 单据（无定义默认直通 `approved` 待出库）；它本身不动库存，发料由 `pur_stock_order(order_type='out', source_type='material_req')` 确认写 `ast_ledger`，确认钩子统一走 `material_service.on_stock_out_confirmed`（同事务，不可在 router 里绕过）。
- 新增 Alembic 迁移若模型继承 `BaseModel` 且未显式覆盖 `deleted`，其 `nullable` 默认为 `False`（SQLAlchemy `Mapped[int]` 推断）；迁移 `_BASE_COLS` 的 `deleted` 若写 `nullable=True` 需模型同步写 `nullable=True`，否则 CI 的 `alembic check` 会报 `modify_nullable` 漂移（每批提交前都要在临时 MySQL 库跑 `alembic upgrade head` + `alembic check` 验证）。
- 测试用 `db` fixture 会话在调用 HTTP `client` 之前执行过查询会持有 REPEATABLE READ 快照或行锁：HTTP 改库后要用 `db` 断言，必须先 `db.rollback()`/`db.commit()` 结束旧事务再读，否则读不到刚提交的变更甚至锁等待超时。

### 0.102.0 运营事项中心与合同-任务主线口径

- 跨域「需要跟踪到办完」的提醒事项统一写 `app/modules/opsitem`（`ops_action_item` 表，`ensure_item` / `close_items` 单一服务入口），不要为每种提醒另建状态表；`active_key` 唯一索引负责活跃期防重，关闭时必须把 `active_key` 置 NULL（只能走 `opsitem/service.py` 的流转函数）。
- 业务中心 / 终任务类型映射唯一来源 = 字典 `biz_center` 与 `final_task_type`（`extra` JSON）+ `app/services/biz_routing.py`，**严禁在代码里再写 `entrust_type → biz_block` 硬编码表**；委外测试 `outsource_test` 必须人工指定牵头中心（B-18 批复）。负责人解析不到留空，不拿当前操作人兜底（仅手工新建任务 `_derive` 保留原有负责人回落口径）。
- 关联字段一律存 `BIGINT` 主键 ID（`task.entrust_id`、`task.deliverable_id` 等），业务编号只作展示快照；`ctr_deliverable` 唯一键含 `deleted` 已登记 `DELETED_AS_ID_TABLES`，新增带 `deleted` 唯一键的表必须同步登记该集合 + `_PURGE_TABLES` + `test_purge_coverage.py` 的 `NEW_EXTRA` 与总数。
- `contract.dispatch.require_type` 默认 `False`（灰度开关），测试强必填分支时须用 `settings_svc.set_value` 并在 `finally` 恢复。

### 0.101.0 事件开关与审批类型目录口径

- `SchedulePlanPublished`（排程发布）与 `TaskCompleted`（任务完成）已真实发布并挂接通知订阅，不再是死开关；`registered_switches()` 中的开关键必须真实可触发。
- 审批中心业务类型下拉统一调 `GET /approval/biz-types`（仅登录，覆盖全部 `registry.BINDINGS` + `oa`）；导出映射走 `router.py::_biz_type_label_map()`，不要在前端或导出里另写死 9 类清单。
- 资源总控前端状态页签按 `byStatus` 全集动态补齐非零未知状态，保证分项计数之和等于「全部」。

### 导航分区

侧边导航 = **工作台 + 7 个业务分区 + 底部钉住的系统管理**（0.59.4 起「生产资源」「销售中心」拆空下线，子项并入业务中心 / 库存与资产；0.71.0 起「行政人事」并入「流程与办公」并更名「流程与人事」，目录 name 仍为 OaSystem；**0.84.0 起模型中心上移到第二位（业务中心下方）**）：

```
工作台                      业务中心（客户与交易/生产交付/财务管理/采购管理 —— 0.101.0 起「项目管控 BizProjects」整体迁入模型中心紧随项目中心，子菜单 name/path/权限码不变）
模型中心（项目/数模刀路/MES/变更/质量/EHS/交付/集成/看板）—— 0.84.0 起排第二位
库存与资产（资源总控/盘点/进出库/资产财务/设备/样品与物料/资产运维/计量与校准/产能）
文件管理（文件中心/权限管理/外部分享/文件设置）—— 0.100.0 起独立顶层分区（原知识与文档中心迁入）
经营与协同（客户自助/在线委托/客户方人员备案/客户自助账号/AI 知识库）    流程与人事（流程待办/新申请/我的申请/作业申请/消息中心/工时填报/工时统计/人员档案/人事事务/组织架构/岗位/人员授权）
访客与安全（访客/区域/凭证/审计/交接/预警/巡检）
系统管理（底部固定）
```

- 分区切分由 `src/layout/useNavZones.ts` 完成：顶层 `dir` 是"分区"（可排序），`System` 是固定分区（`isSystemZone` 匹配 `name === 'System' || titleKey === 'menu.system'`）。
- 分区顺序存在用户 prefs `navOrder`（顶层菜单 id 列表）；分区集合变化后旧偏好失效，`validOrder` 已内置回退。
- **分区手风琴**：展开态只渲染「工作台 + 分区头 + 当前展开的一个分区」，分区头可点击折叠（带 caret、条目计数徽标、`aria-expanded`）；再次点击同一分区 → 全部收起。展开状态记在 `localStorage['bs.navZoneOpen']`（分区 id，`'none'` 表示全部收起），**记住上次展开的分区，不随路由自动切换**；仅在记忆的分区已失效（权限调整/菜单改版）时重新定位到当前路由所在分区。
- **折叠态 = 图标轨 + 浮层**：64px 折叠态只显示「工作台 + 各分区图标」，悬停/聚焦分区图标弹出 `ElPopover` 浮层（`placement="right-start"`，`popper-class="nav-zone-flyout"`），面板内二级目录作分组标题、叶子菜单作条目，面板自身滚动。**必须用 `ElPopover` 而非自绘 absolute 浮层**（`.app-shell`/`.side-nav` 是 `overflow: hidden`，自绘浮层会被裁掉）。
- 分区相关纯函数都在 `useNavZones.ts`（可单测）：`zoneHasPath` / `findZoneByPath`（当前路由落在哪个分区，按路径前缀匹配详情页）/ `countZoneItems`（分区条目数）/ `parseOpenZoneId`（记忆值求交集）。
- **菜单结构在后端**：`app/seeds/init_data.py::MENU_TREE`。种子按 `name` 匹配已有行并同步 `title_key/path/component_key/icon/permission/menu_type`，**不回写 `parent_id`/`sort`** —— 结构调整必须跑 `uv run python scripts/migrate_nav_zones.py`（幂等，规范结构直接从 `MENU_TREE` 推导）。
- `perm_to_id[perm] = m.id`：**一个权限码只能挂一个菜单**，撞车会让后者顶掉前者，超管与角色都拿不到被顶掉的菜单（种子会打印 `WARN duplicate permission`）。
- `HIDDEN_MENUS` 里的菜单强制 `visible=0`（入口并入他页，但权限点仍由它承载）。
- 登记新菜单的完整步骤见 `docs/roadmap-2026-11.md` 的「新需求接入路径」。

### 对外门户（/portal）

门户是**与内部系统完全隔离的第二套外壳**，面向供应商 / 客户等外部合作方。

- **认证隔离**：门户账号存 `partner_user`（不并入 `sys_user`），令牌 `typ=portal_access` + `aud=portal`；内部 `decode_token` 不校验 audience，带 aud 的门户 token → 401；门户 `decode_portal_token` 强制 audience=portal，内部 token → 401。**双向不可用**，新增接口别把两边混在一个 axios 上。
- **独立布局**：`src/modules/portal/pages/PortalLayout.vue`（桌面 sticky 顶栏 + 移动精简顶栏 + `PortalMobileDock.vue` 底部 Dock + 页脚），**不复用内部 `AppShell`**；门户路由是 `/portal` 的兄弟树，走 `guards.ts` 的 `/portal` 早分支。
- **权限范围**：`partner_user.perm_scope` 逗号分隔（`tender` / `entrust` / `staff` / `visit`），门户页面按 `hasScope()` 裁剪导航项与 Dock。
- **门户页面**（`src/modules/portal/pages/`）：`PortalHome`（首页）`PortalTenderList` `PortalTenderDetailPanel` `PortalMy` `PortalOrders` `PortalStaff` `PortalRegister` `PortalVisits` `PortalVisitDetail` `PortalProgress` `PortalReports` `PortalBilling` `PortalHandovers`。
- **i18n 命名空间**：`portal.json` 的根是嵌套的 `"portal"`（历史遗留），所以运行时键是 **`portal.portal.*`**（如 `t('portal.portal.home.title')`），不是 `portal.home.*`。其余域是「域名即根」（`visitor.json` → `visitor.visit.*`，`common.json` → `common.action.*`）。
- **门户数据隔离**：报告 / 对账 / 交接 / 进度一律按 `partner_user.customer_id` 过滤；报告下载走**一次性下载码**（Redis `portal_dl:{rid}`），对外不暴露内部审批意见与审批人。
- **访客预约闭环**：门户 `POST /portal/visits` → `vis_visit(status=pending)` → 审批引擎（`biz_type=visitor_visit`）→ 通过后自动下发凭证 + 短信 → 门户看二维码 → 扫码签到/签离。审批链在「流程设置」里设计，节点审批人类型 `FORM_USER` / `FORM_ROLE` / `FORM_DEPT_LEADER` 的 `approverValue` 存**流程变量名**（如 `hostUserId`），不是用户 id。
- **门户登录**：合作方登录并入主登录页 `/login?tab=partner`；旧路由 `/portal/login` → 重定向，`/portal/tenders/:id` → `/portal/tenders?id=N`。
- **PWA**：`frontend/index.html` + `frontend/public/manifest.webmanifest` + `apple-touch-icon.png`，可「添加到主屏」。

### 共享组件与组合式函数

- `components/list/`：`ListPage`（页面骨架 slots: actions/searchBar/statusTabs/toolbar/table）、`SearchBar`（声明式 `SearchField[]`：`key` `labelKey` `type` `options` `width`）、`StatusTabs`（**每个 tab 必须带 count，含 all，且 all 在最左**）、`ListTable`（`ListColumn[]` + 分页 + 服务端排序；**内部是 `ResponsiveTable` 的适配层**，窄屏自动降级为卡片）、`ActionBar`（行操作，图标/颜色全局统一，`perm` 控显隐，`confirm` 二次确认，超出内联数量收进「更多」）、`ExportButton`；`types.ts` 导出 `ListColumn` / `SortChange`
- `components/common/`：`BackButton`（页面级返回，**放右上角**）、`PageHeader`（**唯一的页面标题组件**，props `title` + slot `actions`）、`StatusTag`、`CountUp`、**`ResponsiveTable`**（桌面表格 / 窄屏卡片流，列表页统一走它；**分页条由它统一渲染**：`.table-pagination` = 左「共 N 条」+ 右 `el-pagination`，`showPagination` 默认 `true`，内嵌表格传 `:show-pagination="false"` 关掉）、**`SignaturePad`**（canvas 手写签名板，触屏可用）
- `components/form/`：`RemoteSelect`（`requireQuery` 打开不预拉候选）`UserSelect`（统一选人下拉：搜索优先 + `role`/`deptId` 范围 + `ids` 回显）`ContractSelect` `CustomerSelect` `SmartInput`（本地历史）`UploadFiles`
- `components/flow/`：`FlowChainDesigner` `FlowChainNode` `FlowChainConnector` `FlowGraphViewer` + `flowModel.ts`（`process_graph` 双写兼容 LogicFlow）
- `components/assistant/AiAssistant.vue`（全局悬浮助手；入口和面板统一读取 `useAiCapabilities().featureOn('assistant')`，后台 AI 设置保存后刷新缓存）
- `layout/`：`AppShell`（grid: topbar / [sidenav | main | context] / statusbar）、`SideNav` `SideNavItem` `TopBar` `NotifyBell` `ShortcutBar` `CommandPalette`（Ctrl/Cmd+K）`ContextPanel` `TabWorkspace`（KeepAlive + 滚动记忆）`MobileNavDrawer` `MobileDock` `DockSettingsDialog` `NavSortDialog`
- `composables/`：`useListPage`（列表页状态机：query/load/search/reset/setStatus/onSortChange/exportList，挂载与 KeepAlive `onActivated` 自动刷新）、`useDict`、`useIsMobile`（`matchMedia('(max-width: 767px)')`）、`useAiCapabilities`、`useHotkeys`、`useShortcuts`、`useDocumentTitle`、`usePopoverA11y`
- `layout/useDock.ts`（底部 Dock 快捷项，持久化到用户 prefs `dockShortcuts`，按权限过滤，默认 todo/tasks/contracts/OA-apply）、`layout/useNavZones.ts`（业务分区 + 固定的「系统管理」分区）

## 强制规范（CI 会拦）

1. **不得硬编码界面文案** —— 一律 `t('domain.key')`，并在 `src/locales/zh-CN` 与 `en-US` **同时**加键。`scan:literal:strict` 在 build 中拦截硬编码中文字面量。
2. **不得硬编码颜色** —— 一律 `var(--bs-*)`；改 `src/styles/tokens/*.tokens.json` 后跑 `pnpm token:build`。`scan:colors` 在 build 中拦截裸 hex（白名单：`modules/auth/Login.vue`、`modules/sales/pages/QuotationPrint.vue`、`modules/sales/components/QuotationPreview.vue`、`utils/chartTheme.ts`）。
3. 新增 Element Plus 组件要同时改 `src/plugins/element-plus.ts`（组件数组 + 样式 import）；新图标名要登记到 `src/icons.ts`（后端菜单的 `icon` 字符串按名解析）。
4. 新页面放 `src/modules/<域>/pages/`，并确保 `defineOptions({ name: '...' })` 与路由 `componentName` 一致（KeepAlive 依赖）。
5. **每次功能性变动都要写变更日志** —— 在仓库根 `CHANGELOG.md` 顶部追加版本条目（Keep a Changelog 六类：`Added`/`Changed`/`Deprecated`/`Removed`/`Fixed`/`Security` + 语义化版本号 + 日期），并把版本号同步到 `Settings.app_version`、`frontend/package.json`、`backend/pyproject.toml`（+ `backend/uv.lock`）。`tests/test_changelog.py` 在 CI 校验一致性。
6. **可选 Boolean prop 必须显式给默认值** —— Vue 的 `Boolean` 类型 props **未传值时默认是 `false`**（不是 `undefined`）。写 `v-if="props.x !== false"`（意为「未传即允许」）时必须用 `withDefaults` 把 `x` 默认成 `true`，否则条件恒为 false、组件永远处于关闭状态（列表页分页条曾经因此全站不渲染）。`frontend/src/components/booleanPropDefaults.test.ts` 在 CI 拦截。

## UI 一致性规则

- **检索**：所有服务端分页列表页必须有 `SearchBar` 且带关键词字段 `q`；后端缺 `q` 支持时按 `filters` 白名单模式补上。小型全量列表至少给本地关键词过滤。树表（菜单/部门）豁免。
- **分页与总条数**：列表页的分页条由 `ResponsiveTable` 统一渲染（`.table-pagination`：左「共 N 条」`common.table.total` + 右 `el-pagination`），**默认开启**；`ListTable` 必须把 `:total` / `:page` / `:size` 透传下去，并接 `@update:page` / `@update:size`。纯前端全量列表（无服务端分页）显式传 `:show-pagination="false"`，别留一个点不动的翻页控件。
- **表格占满内容区**：`el-table` 只拉伸**没有固定 `width`** 的列（EP 内部 `flexColumns = columns.filter(c => !isNumber(c.width))`）；一旦所有列都写死 `width`，表格宽度 = 列宽之和，右侧会留出大片空白，与其他板块观感不一致。列表页至少保留一列弹性列（写 `min-width` 而不是 `width`）；`ListTable.vue` 已内置兜底（自动把最后一列转成弹性列），但原生 `<el-table>` 必须自己保证。
- **状态页签**：每个 tab 显示计数（含 `all`），`all` 永远最左；缺计数接口时按 `task counts` 的模式补 `…/counts`。
- **列表入口与查看形式（0.73.0 起强制，新增功能基本要求）**：数据清单页①**首列即入口** —— 第一列（标题/编号/名称）渲染为链接，点击 = 打开查看（LedgerPage 用 `doc-no-prop`，页面级用列具名槽）；②**条目查看一律右侧抽屉**（`el-drawer` + `--bs-layout-drawer-*` 令牌），**不用居中 `el-dialog`**（弹窗只留给轻量确认/小表单）；③抽屉内按 **Tab 陈列本数据的关联记录**（带计数徽标、按 Tab 懒加载、无权限不渲染 Tab），底部 `#footer` 放 `DangerZone`。参照实现 `crm/components/CustomerDetailDrawer.vue`（采购/合同/任务/结算/联系人/附件/门户账号 7 Tab）；台账九件套 `LedgerPage.vue` 已统一为抽屉。例外：有复杂编排页的对象（合同/任务/反馈等 `ObjectPageHeader` 范式）首列跳详情路由。详见 `frontend/DESIGN.md`「列表查看统一范式」。
- **关闭/返回/页脚**：抽屉与弹窗只用内置右上角 `X`，不要额外的自定义关闭按钮；页面级返回用 `src/components/common/BackButton.vue` 放右上角。弹窗页脚：次要操作在左、主要操作在右。
- **导航**：系统管理区固定在侧边导航**底部**（图标 + 文字，仅在存在可见的管理菜单时显示）。点击打开 **mega menu**（0.74.0 起：分组平铺成列、全部条目一屏可见的大型弹层，替代一次只展开一组的手风琴；宽度按分组数自适应 ≈ 每组 205px，当前路由所在分组的标题显主色；`usePopoverA11y` 的 Esc/方向键/焦点归还原样生效）。折叠/展开按钮同在该底部工具条，**绝不在左上角**。折叠态只显示图标（原生 `title` 提示），系统管理入口折叠态仅图标但 mega menu 仍可用。导航分区排序在 `NavSortDialog`，入口在 TopBar 头像菜单（同时承载外观/语言）。展开态分区**手风琴**（一次只展开一个分区，分区头可点击折叠 + 计数徽标；展开状态记 `localStorage['bs.navZoneOpen']`）；折叠态为**图标轨 + 分区浮层**（悬停分区图标弹出该分区菜单）。
- **移动端外壳**（<768px，`useIsMobile`）：侧边导航收进汉堡抽屉（`MobileNavDrawer`，同样的分区/菜单数据与权限过滤，分区头同样可手风琴折叠，与桌面共用 `bs.navZoneOpen`）；右侧上下文面板变浮动按钮 + 右抽屉；状态栏隐藏。底部常驻 `MobileDock`：放大的中间 Workbench 按钮 + 4 个可自定义快捷项（长按 Dock 或头像菜单「Dock Shortcuts」打开 `DockSettingsDialog`；存用户 prefs `dockShortcuts`，按权限过滤，默认 todo/tasks/contracts/OA-apply）。全局覆盖样式在 `src/styles/mobile.css`。Dock、内容底部预留及悬浮按钮统一使用 `--bs-layout-mobile-dock-height`，中央按钮与固定元素必须叠加 `env(safe-area-inset-bottom)`。
- **动效**：见上文「样式与动效」。
- **移动优先**（窄屏判定统一用 `useIsMobile()`，断点 **767px**）：
  - **表格 → 卡片**：列表一律走 `components/common/ResponsiveTable.vue`（`ListTable.vue` 是它的适配层）。桌面 `el-table`、窄屏自动降级为卡片流（首列作卡片标题，其余列渲染「标签：值」行）。单元格内容统一走 `#cell="{ row, col }"` 具名作用域插槽 —— 桌面表格与移动卡片因此永远同源。表格里没有对应位置的「操作」列，用 `#cardFooter` 补到卡片底部。**新列表页不要直接写裸 `<el-table>`**。
  - **主操作吸底**：审批意见/同意/驳回、报名/投标提交、预约提交等高频动作在窄屏用 `position: sticky; bottom: 0` + `env(safe-area-inset-bottom)`（参考 `ApprovalActionbar.vue`）。
  - **表单**：窄屏 `label-position="top"`，输入框最小触控高度 44px；手机号 `inputmode="tel"`、邮箱 `inputmode="email"`、验证码/密码 `enterkeyhint`。
  - **筛选**：超过 4 个筛选项时窄屏改**底部弹层**（`el-drawer direction="btt"` + `append-to-body`），不要横向长条。
  - **画布/流程图**：LogicFlow 画布窄屏不可用（需横向拖拽且隐藏容器 `fitView` 会失效）—— 用「点击展开」折叠，展开时才懒初始化、折叠时销毁。
  - **签字**：触屏签名用 `components/common/SignaturePad.vue`（canvas Pointer Events），不要用 textarea 代替。
  - **安全区**：全站固定元素（底部 Dock、吸底操作条）必须加 `env(safe-area-inset-bottom)`。
- **草稿 / 提交审批（凡走审批流程的单据表单一律如此）**：只要单据进入审批引擎（见 `app/modules/approval/registry.py::BINDINGS` 的 23 类），填报弹窗/详情页的页脚必须是**两个按钮**：左「`common.action.saveDraft`（保存草稿）」→ 只落库不发起流程；右「`common.action.submitApproval`（提交审批）」primary → 落库后**立即**调 `POST …/submit` 发起审批。参考实现：`ContractEdit` / `TaskEdit`（`saveDraft` + `saveAndSubmit`）、`QuotationEdit` / `TimesheetFill` / `PaymentCreateDialog` / `ReceiptList` / `DisposalList` / `ProjectList` / `PurchaseRequestList` / `PurchaseContractList`（`save(submit = false)` 两分支）。
  - **例外**：后端**没有草稿态**的单据（结算单 `settlement`、开票申请 `invoice`、报告用章 `report_seal`、访客登记 `visitor`）只有**一个** primary 按钮，文案必须是「提交审批」，**不得**写成含糊的「提交」或「保存」；结算单这类要在表单上方加 `el-alert` 说明"提交后立即发起审批"（`finance.settlement.submitTip`）。
  - 「提交审批」按钮按权限点隐藏（`v-permission="'<域>:<资源>:submit'"`），`v-permission` 支持**数组**表示"任一满足"（`['hr:timesheet:submit','hr:timesheet:create']`）。
  - **新增单据类型时**：先在 `registry.py::BINDINGS` 登记 `submit_from`（必须含 `draft`），再照上面加两个按钮；流程总开关关掉时只显示「保存草稿」（用 `useFlowCapability().flowEnabled(bizType)` 判断）。

## 代码风格

前端：Prettier（`semi: false`、`singleQuote`、`printWidth: 100`、`trailingComma: all`、LF）+ ESLint flat config（`typescript-eslint`、`eslint-plugin-vue`）。组件 PascalCase 且带 `defineOptions({ name: '...' })`；变量 camelCase；组合式函数 `useXxx`；CSS 类 kebab-case。

后端：Ruff，`line-length = 120`、`target-version = "py313"`、`select = ["E","F","I","UP","B"]`、`ignore = ["B008"]`（FastAPI Depends 惯用法）、`known-first-party = ["app"]`。优先 `Annotated`/`Depends`，不要在调用处给默认值。

## 测试

- 后端 `backend/tests/test_*.py`（pytest）。`conftest.py` 建库 `bizsys_test` 并**复用幂等种子**；绝不能指向开发库。fixture：`client` / `admin_headers` / `manager_headers` / `leader_headers` / `db`。测试通过 HTTP 黑盒方式打 `client`；登录需要图形验证码，helper `captcha_fields()` 直接从 Redis 读答案。每个 bug 修复与每条新 API 路径都要补测试。
- 前端 Vitest 文件与源码同目录，命名 `*.test.ts`。目前只有纯函数单测（未装组件挂载库）：`src/i18n.test.ts`、`src/composables/oaFormDesignDraft.test.ts`、`src/composables/smartInputHistory.test.ts`、`src/components/flow/flowModel.test.ts`、`src/layout/useDock.test.ts`、`src/layout/useNavZones.test.ts`、`src/modules/oa/components/fieldOps.test.ts`。

## 提交与 PR

Conventional Commits，中文 subject：`feat(oa): OA 前端 + 统一流程设计`、`fix(router): 发版后首次打开空白页自愈`、`docs:`、`chore:`。常用 scope：`admin` `oa` `flow` `contract` `finance` `frontend` `scripts` `layout`。正文用短 bullet，末尾写验证结果（如「测试 100 全绿」）。

PR 需说明改动、新增的 Alembic 迁移或种子数据、跑过的命令，UI 改动附截图。

## 安全与配置

`backend/.env.example` → `backend/.env`（不入库）；生产前必须更换 `JWT_SECRET` 与数据库凭据。密钥在 `sys_config` 中以 AES-GCM 加密存储（`enc:` 前缀），`app/core/crypto.py` 负责加解密。上传文件落在 `backend/uploads/`（gitignored），扩展名白名单由 `settings.upload_allowed_ext` 控制，上限 `upload_max_mb`（默认 50MB）。权限码 `module:resource:action`，**必须服务端强制**，特权操作写 `sys_audit_log`。

## 部署

`deploy/docker-compose.yml` 全栈（默认前端 `WEB_PORT=8080` / 后端 `API_PORT=8000` / MySQL `MYSQL_PORT=3307` / Redis `REDIS_PORT=6379`；CI E2E 使用 `18080`），端口与密钥在 `deploy/.env`（不入库）。容器内 nginx 同源转发 `/api/` 到后端，网关反代到 `WEB_PORT`；注意 `proxy_read_timeout 300s` 与 `client_max_body_size 50m` 需在网关侧对齐，否则上传/导出被截断。开发环境种子账号：`admin / Admin@123456`、`manager1 / Test@123456`、`leader1 / Test@123456`；`env=prod` 首次建 admin 时密码取 `ADMIN_INITIAL_PASSWORD`（未设则生成 ≥20 位随机密码仅打印一次，拒绝默认密码）。CI backend job 执行 `uv run ruff check app tests scripts`。