# 变更日志

## [0.112.0] - 2026-12-31

### Added

- **反馈处理自动邮件通知提出者**：开发者回复（含 `resolve` 修复说明、排期答复）或定级变更提出者状态/优先级触发 `_notify_reporter` 时，除原有站内通知外，自动向提出者 `sys_user.email` 发送处理通知邮件（通过 `settings/notify.py::send_email` 现有企业邮 SMTP 通道），邮件含反馈单号、标题、当前状态、处理说明正文（最多 800 字）与完整链接 `<对外基址>/feedback/<id>`。默认链接基址依次取 `sys_config` 的 `feedback.public_base_url` → `settings.portal_base_url` → `https://portal.hmvic.cn`；总开关 `feedback.email_notify.enabled`（默认 `true`）。**内部备注（internal）与提交人本人补充回复绝不发邮件**；提出者未填邮箱自动跳过；非严格模式下 SMTP 发送失败只记日志、绝不回滚或阻断反馈回复业务。无数据库表结构变更。


## [0.111.0] - 2026-12-31

### Added

- **项目评审参与人分类与附件上传**：`prj_review` 新增 `customer_participants`（客户方参与人姓名）与 `internal_participant_ids`（HMVIC 内部参与人 `sys_user.id` CSV）两列；内部参与人姓名与 `participants` 汇总串一律由服务端按员工主数据派生（校验账号存在且启用），兼容存量文本参与人。接入统一附件 `sys_attachment`（域 `project_review`，软删不删盘，父评审删除后下载一律 `10002`）与上传设置中心新模块 `project_review`（常见文档与图片，50MB 上限，可在「系统管理 → 上传设置」收紧）：新增 `POST /project/review-attachments/upload`、`GET /project/review-attachments/{aid}/download`、`DELETE /project/review-attachments/{aid}`（复用 `project:review:*` 权限，不新增权限码）；新建/编辑评审弹窗改为「HMVIC 参与人（员工目录多选）+ 客户参与人（标签输入）+ 非强制附件上传」，详情页同步展示分类参与人与附件下载。【提交源：线上反馈 FB202612300001 · 提交者：蒋侃（设备） · 时间：2026-12-30 10:29:27 · 链接：https://portal.hmvic.cn/feedback/38】
- **工艺模板完整维护与工种/设备分列工时**：新增 `POST /project/templates`（`project:template:create`）、`PUT /project/templates/{code}`（`project:template:edit`）、`POST /project/templates/{code}/copy`（`project:template:create`）、`DELETE /project/templates/{code}`（`project:template:delete`，走统一回收站，`code` 单列唯一采用 `#del{id}` 改名让位 + `restore_fields` 恢复原名，支持删除后复用原编码与 `?dry_run=1` 删除预演）。全部工序字段（编码/名称/工期/权重/前置/阶段/关键路径/门禁/任务类型/业务板块/归属中心/自动单据）允许自定义，工序按提交顺序重排 `seq`（支持上移/下移/新增/删除）。`work_catalog` 条目兼容扩展可选 `hours`（工时小时数），`work_catalog.parse_catalog` 新增 `with_hours=True` 输出选项（费率卡目录派生默认仍只取 `name`/`category`，零污染）；列表/预览将「工种」与「设备」拆成两列分别显示名称与各自小时工时。三个权限码挂 `ProcessTemplates` 菜单按钮子项，`mc_director` / `mc_pm` 经 `project:` 前缀自动获得。【提交源：线上反馈 FB202612300002 · 提交者：蒋侃（设备） · 时间：2026-12-30 11:00:03 · 链接：https://portal.hmvic.cn/feedback/39】
- **报价与费率卡联动（部分落地）**：新建/编辑项目报价弹窗在「人时费率」「机时费率」上方新增费率卡条目下拉（读取已配置费率卡中 `hourRate > 0` 的人员/设备条目），选中即自动带出对应小时费率，仍可手动调整。【提交源：线上反馈 FB202612300003 · 提交者：蒋侃（设备） · 时间：2026-12-30 11:25:03 · 链接：https://portal.hmvic.cn/feedback/40】

### Changed

- **OA 审批链预览与考核分数透出**：审批中心列表批量富化 `_enrich_approval_items` 对 `biz_type='oa'` 的单据附带表单中的 `score` 分数（批量查询无 N+1），流程中心列表新增「考核分数」列；「我的申请」新增「考核分数」列与「业务模块（category）/ 表单类型（form_key）」两个下拉筛选（后端 `filter_cols` 原生支持，前端走 `filters[...]` 标准协议）。

### Fixed

- **OA 单据「永远审批中、当前待办为 `-`」卡死（根因修复 + 存量自愈）**：根因是 `oa/service.py::_dispatch_flow` 在 `engine.start()` 之后**无条件**写 `inst.status = "running"`——当流程节点全部自动跳过/直通而在 `engine.start` 内同步 `_finish()` 时，审批实例已是 `approved` 且 `ApprovalCompleted` 事件已把单据回写为 `approved`，返回后又被覆盖回 `running`，造成「审批实例已结束但 OA 单据永远审批中且无待办」。现按 `registry.submit_flow` 同口径修复：`flow.status == "running"` 才写 `running`，否则对齐实例终态与 `finished_at`（草稿 `submit_draft` 原状态为 `draft`、事件回写只认 `running` 时同样正确落终态）。Alembic 迁移 `v12b3c4d5e6` 同时把存量「`oa_instance` 为 `running` 但审批实例已终态」的脏数据批量对齐（线上 `OA202612300001`、`OA202612300003` 自动恢复为已通过的终态）。【提交源：线上反馈 FB202612300009 · 提交者：姜祖啸（项目建设部） · 时间：2026-12-30 19:42:04 · 链接：https://portal.hmvic.cn/feedback/46】
- **代他人提交差旅 / 报销按业务主体走组织审批链**：审批引擎组织类节点（`DEPT_LEADER` / `PARENT_DEPT_LEADER` / `SUPERVISOR_CHAIN`）支持 `approver_value = "form:<表单人员字段key>"`：从流程变量或 `form_snapshot.data` 取人员 id（兼容单选/多选/字符串），按**该人员的主部门/上级部门/汇报链**解析负责人；自审排除只排除**被代提的业务人员本人**，不排除代填发起人——同事帮忙提差旅/报销单时，审批人按出差人/报销人的负责人走，代填人本人作为负责人时也能正常收到并审批。`POST /approval/preview` 预演同步支持。迁移自动把 `wc_travel_apply`、`wc_travel_apply_dept` 的负责人节点设为 `form:<外出人员key>`、`wc_travel_expense` 设为 `form:<报销人key>`。【提交源：线上反馈 FB202612300009 · 提交者：姜祖啸（项目建设部） · 时间：2026-12-30 19:42:04 · 链接：https://portal.hmvic.cn/feedback/46】
- **请假半天日期控件挤压与请假天数不自动计算**：`OaControl.vue` 的 `halfDay` 日期控件改为「开始日期选择器 + 上午/下午下拉 - 结束日期选择器 + 上午/下午下拉」四件套布局，彻底消除原 flex 宽度挤压导致日期只显示日历图标的问题（窄屏自动排成两行网格），存储值结构 `{start, end, startHalf, endHalf, days}` 完全不变。请假天数前端抽取纯函数 `calcLeaveDays`（与后端同口径，附 Vitest 单测），并在后端 `oa/service.py` 增加 `_apply_auto_days` 服务端权威重算（接入 `apply` / `save_draft` / `submit_draft` / `update_form_data_at_task`，覆盖客户端伪造或漏传值；支持自然日/工作日与半天调整，最小 0）。【提交源：线上反馈 FB202612300005 · 提交者：魏祥峰（综合管理部） · 时间：2026-12-30 15:26:07 · 链接：https://portal.hmvic.cn/feedback/42】
- **员工月度考核规范打分与展示**：模板 `wc_staff_monthly_review` 新增 `score`「考核分数」字段（`number`，`min=0`、`max=100`、精度 1 位，`props.applyHidden=True`）；迁移自动补齐已发布模板字段与评分节点（`FORM_USER` 或名称含评分）`field_permissions.score="editable"`、`field_node_required.score=true`。填报页通过 `FormRenderer` 新 prop `applyContext`（`ApplyForm` 传入）隐藏分数字段，服务端 `_strip_apply_hidden` 在 `apply`/`submit_draft` 强制剥离客户端预填值防止自打分；考核人审批时表单显示**只能输入数字分数**的专用输入框，未填或超出 0–100 均拒绝。新增引擎层 `field_node_required` 通用必填兜底（审批人完全不传 `formData` 也无法绕过节点必填）。


## [0.110.1] - 2026-12-30

### Fixed

- **修复 `GET /asset/tool-loans` 路由装饰器误挂导致列表查询变扫描**：全量回归发现 0.103 加入手动逾期扫描端点时把 `@router.get("/tool-loans")` 叠到了 `manual_scan_tool_loans` 上方，原 `list_tool_loans` 函数失去路由装饰器，导致 GET 列表请求实际执行一次扫描并返回扫描计数字典（缺 `total` 字段）。已恢复 `GET /tool-loans` 指向 `list_tool_loans`、`POST /tool-loans/scan-overdue` 独占扫描端点；并用 AST 全仓扫描确认已无任何叠放误挂的重复路由装饰器或丢失装饰器的处理器函数。

### Changed

- 同步导航结构断言（`OaSystem` 下新增的培训课程/培训记录/学习园地三个子菜单）与「一键清空」合规保留表白名单（新增合格名录签名快照与发运只追加轨迹两张合规证据表）。

## [0.110.0] - 2026-12-30

### Added

- **F02 样品全生命周期属性与留样处置（保留样品管理与样车样件台账双入口，不强制合并）**：`task_sample` 新增 `owner_type`（`customer` 客户所有 / `company` 公司自有）、`storage_condition`（保存条件）、`retention_until`（留样期限）、`destructive_allowed`（破坏性试验授权标记，默认 0 未授权）与 `disposed_at`（处置完成时间——**只能由处置动作写入**）五列，样品列表与详情序列化同步下发。新增生命周期接口 `GET/PUT /task/samples/{sid}/lifecycle`、`POST .../dispose`、`POST .../destructive-check`。已处置样品自动锁定属性修改与库存出入库。
- **留样到期扫描与退还/销毁处置闭环（复用 EHS 销毁审批与见证）**：每日 08:00 调度独立事务扫描 `retention_until` 临期（配置 `sample.retention_warn_days` 默认 15 天）且未处置的样品，在事项中心生成 `sample_retention_due` 提醒并指派任务负责人，**不自动处置样品**。处置支持「退还客户」（要求当前在库，写样品出库流水并置 `disposed_at`）与「报废销毁」：无销毁单时先预填一张 `draft` 状态的 `ehs_destroy_record` 销毁草稿（`DS` 自动号），**不自动提交审批**；销毁单须按既有 `mc_destroy_approve` 流程审批通过并带见证人执行至 `destroyed` 状态后，用户再凭 `destroyId` 确认闭环，服务端校验销毁单真实已执行才置样品 `disposed_at`，全程 `strict=True` 审计。
- **破坏性试验授权核验开关分层**：样品已勾 `destructive_allowed=1` 直接通过；未授权时默认开关 `sample.destructive_gate_enabled=false` 下须填写客户授权依据/人工确认说明并写 `strict=True` 审计才放行（返回 `mode='soft_confirm'`），开关打开后直接拒绝未授权样品。
- **F04 员工培训管理（与 F05 学习资源分开管理，上岗凭证唯一仍是 `hr_authorization`）**：新表 `hr_training_course`（自动发 `TC` 课程号，字段含关联标准 `std_codes`、设备 `device_id`、建议授权类型 `auth_type`、学时、有效期月数、合格分数线 `pass_score`）与 `hr_training_record`（自动发 `TR` 记录号，`draft` 草稿可改 → `confirmed` 确认锁定）。考核分数低于课程 `pass_score` 时不允许判为 `pass`；确认时通知有 `hr:authorization:create` 权限的人员可申请授权；菜单新增「培训课程」`/hr/training-courses` 与「培训记录」`/hr/training-records`（挂在人员档案同组，`hr_manager` 角色已自动授予全部新权限）。
- **培训合格 → 上岗授权唯一通道**：`POST /hr/training-records/{id}/apply-authorization`（权限 `hr:trainingRecord:auth`）对「已确认 + 合格 + 课程配置了授权类型」的记录生成 `hr_authorization` **草稿（`draft`）**（按课程 `std_codes`/`device_id` 与培训有效期预填，`auth_no` 自动发放并写 `hr_authorization_event`），回填 `training_record.auth_id` 保证幂等不重复建；**绝不自动提交审批、绝不直接激活生效**，前端生成后引导用户前往「人员授权」页提交既有授权审批流（`pass_through=False`）。员工本人可通过 `GET /hr/training-records/mine`（仅登录）查自己的培训记录；员工详情抽屉（`StaffList.vue`）新增「培训与上岗授权」区块同时展示培训记录与 `hr_authorization` 台账。每日扫描复训/资格到期（`hr.training.expire_warn_days` 默认 30 天）生成提醒事项与通知，**不自动暂停 `hr_authorization`**。
- **F05 学习园地（文件实体复用文件管理统一 ACL，只建学习记录薄表）**：新表 `hr_learning_record` 只记录学习日期、自报时长分钟、进度、心得与管理员认定学时 `confirmed_hours`（`draft` 自报 → `confirmed` 认定 / `rejected` 驳回）；新增「学习园地」单叶子菜单 `/hr/learning-garden`（`hr:learning:list` 已授给 `biz_user` 普通员工）。学习资料列表与在线预览由后端调用知识库 `visible_document_where` 与 `assert_doc_cap(..., 'preview')` 统一 ACL 判断（只依赖登录与真实文件预览权限，不额外强制菜单管理码，无权限文档一律不出现也不可预览或提交学时）。员工在线阅读后提交学习自报，管理员在「学时认定」页签凭 `hr:learning:review` 权限认定学时并写审计；前端用 `DOMParser` 取纯文本展示 HTML 预览片段，**不使用 `v-html`**。

### Security

- **批复 6「AI 知识库授权检索支撑，不得越权检索」前置安全收口【源码核查修复】**：核查发现现有 `aicenter/knowledge.py::search_entries` 拉取全表未删 `KnowledgeEntry` 按关键词匹配，`ask` 与全局助手（`assistant.py` 的 `kb.ask`）以及 `/ai/knowledge/search` 均未按调用用户过滤可见范围（管理员收录的受限资料可被任意有检索权限用户搜出原文并拼入 AI prompt）。本版为 `ai_knowledge` 表新增 `visibility`（`all` 全员默认，保持存量兼容 / `creator` 仅创建人与超管 / `role` 指定角色）与 `visible_roles` 角色码 CSV 列；`_entry_visible_to_user` 在检索循环强制过滤（`user=None` 无用户上下文时 fail-closed 仅放行 `all` 公开条目），`search_entries`/`search`/`ask` 及全局助手链路全部传入当前用户；管理端「AI 知识库」表单支持设置可见范围与角色多选（`role` 必须选角色，空角色服务端拒绝），问答来源列表与检索结果同步收口。
- **学习资料显式收录 AI 知识库**（`POST /hr/learning/ai-sync`，服务端强制校验既有 `admin:ai:knowledge` 权限且调用者对文档有预览能力）：抽取服务端预览文本（截断保护），按文档来源标记幂等更新 `learning_sync` 条目；**强制只允许 `role`（指定角色，未给角色自动降级）或 `creator`（默认，仅收录人与超管）两种可见范围**，不允许通过此快捷入口直接设全员公开（确需全员公开须管理员去 AI 知识库管理页显式选择 `all`）。
- **F01 全类型资产核验结论**：经核验 `resource_code.py::sync_all_resources` 已覆盖物料/工具/工装/软件/危化品/样件六类对象幂等同步进 `ast_resource`，且 `ResourceConsole.vue` 详情抽屉已实现计量器具关联表与「生命周期事件时间线」（`GET /asset/resources/{id}` 返回 `eventItems`），F01 主体底座已就绪，本批未重复建表或建菜单，保留既有实现并纳入回归验证。


## [0.109.0] - 2026-12-29

### Added

- **项目发运运单段（G-10 / F06，主表 4 态与结项门禁完全不动）**：新子表 `prj_shipment_leg`（`leg_no` 自动发 `YD` 单号，规则与标签已双登记），承载一单拆多车/多承运商的起点、目的地、承运商、运单号、车牌、司机姓名电话、计划发车/实际发车/预计到达时间与独立行状态 `draft/dispatched/in_transit/delivered/exception/cancelled`；按行状态允许流转表校验推进，**不改 `prj_shipment.status` 的 `pending/shipped/signed/void` 四态**，因此 `project/gates.py` 的 `shipment_signed` 结项门禁与门户发运口径完全不受影响；只有一条未取消运单段时自动把承运商与运单号镜像回主表既有列方便旧列表与导出查看。
- **在途轨迹与异常只追加事件表 `prj_shipment_event`**（`AppendOnlyModel`）：事件类型 `depart/arrive_node/sign/partial_sign/reject/damage/return/exception_resolved`，记录发生时间、地点、数量、说明与记录人；运单段状态推进自动生成对应轨迹事件；**接口层只提供 GET 与 POST（无 PUT/PATCH/DELETE）**，登记进 `RETAINED_AUDIT_TABLES` 与 `recycle.PURGE_PROTECTED_TABLES` 不进一键清空；**异常闭环也是纯追加**（新增 `exception_resolved` 事件通过 `ref_event_id` 指向原 `reject/damage` 事件 id，不改写原异常记录，重复闭环校验拒绝）。
- **部分签收与异常闭环签收门禁（B-20 开关分层）**：`SHIPMENT_FLOW` 的 `sign` 边新增守卫 `shipment_sign_guard`：开关 `shipment.strict_sign_gate`（默认 `false`）打开时，存在未闭环拒收/破损异常事件，或主单 `qty` 已知且已登记部分签收数量合计不足 `qty` 时，**拦截置为 `signed`**（部分签收不认定全部完成）；关闭时保持既有签收行为不变（已有 30+ 发运/结项/自动单据回归测试全绿）。
- **发运前齐套与任务完成提示**：`Ledger.enrich` 批量富化发运出参只读提示字段 `kittingTotal/kittingReady`（项目 `mes_kitting` 是否有人工确认解锁 `ready` 单）与 `taskCompletion`（项目任务完成百分比）以及 `unresolvedExceptionCount/legCount/freightCount`；`ship` 边守卫受开关 `shipment.ready_gate_enabled`（默认 `false`）控制，开启后项目有齐套单但未完成人工解锁时提示拦截（B-04 人工确认解锁口径）。
- **货运进园车辆与样品交接关联（不重建数据）**：`vis_freight` 加 `shipment_id`/`leg_id` 可空关联列，`vis_sample_handover` 加 `shipment_id` 可空列；新增发运关联查询与关联接口（`GET /project/shipments/{sid}/relations` 聚合关联进园车辆、样品交接记录和**项目关联样件借还单**，`POST .../freights/link` 把已有货运单关联到发运单）——关联车辆只读展示证件/手机留存状态，**车辆进园仍独立走门岗审批核验**；**运输签收绝不自动核销 `ast_prototype_loan` 样件借还记录**，仅提供只读列表与提示供跳转核对。
- **维保备件领用闭环（G-11 深化，不另建 `ast_maint_part` 平行明细表）**：直接复用 0.103 已建成的物料申领单（`ast_material_req` 新增按 `source_id` 筛选支持，`source_type='maintenance'`、`source_id=维保工单 id`）与其明细的 `req_qty/issued_qty` 唯一真相。在维保工单详情新增「备件领用」区：本域权限 `asset:maintOrder:edit` 下直接生成备件申领草稿（`POST /asset/maint-orders/{id}/spare-reqs` 内部调 `material_service.create_material_req`，不要求维保人员另持物料域权限），提交审批与库房确认出库走原 G-04 流程自动写 `ast_ledger` 并回写已发数量；新增 `POST /asset/maint-orders/{id}/recalc-cost` 按关联已确认出库单对应的 `ast_ledger` 出库流水金额**幂等重算**工单材料费 `cost`（重复计算不累加、不重复写库存流水、不编造单价）并写字段级审计。
- **前端详情扩展面板**：项目发运详情抽屉新增 `ShipmentDetailPanel.vue`（运单段多车管理与状态推进 / 只追加轨迹与异常登记闭环 / 关联进园车辆与样品借还三 Tab）；维保工单详情抽屉新增 `MaintSparePanel.vue`（备件申领草稿生成、已发进度与一键去物料申领提交出库、按流水重算材料费）。

## [0.108.0] - 2026-12-29

### Added

- **委托—分包协同业务子状态与确认门禁（P4-D / F11，复用 `task_task` 不建孤立单据体系）**：`task_task` 新增 `subcontract_supplier_id`（分包方指向 `crm_customer` 供应商单位，保存时校验 `partner_type ∈ (supplier,both)`）、`client_consent_status`（`pending/consented/rejected/not_required` 独立子状态，不改任务主 `status` 状态机）、`client_consent_at`、`client_consent_by`、`subcontract_agreement_no`、`subcontract_result_status`（`in_progress/received/accepted/rejected`）与 `subcontract_scope_confirmed`；分包方首次设置或变更时自动将委托人同意状态重置为 `pending` 防旧同意书串用。新增同前缀路由 `task/subcontract_router.py`（`/task/tasks/{tid}/subcontract...`）支撑分包设置、同意凭证上传与下载（统一附件 `domain='subcontract_consent'`、`category='client_consent'` 归属本任务）、登记同意（写 `strict=True` 不可篡改审计）、确认分包执行、登记结果验收（验收结论必填并写严格审计）和样品发往分包方（写 `task_sample_flow` 出库流水与 `in_stock='out'`，按既有口径不写物料账 `ast_ledger`）。
- **分包门禁 B-20 开关分层与硬门禁原则不设豁免**：分包执行确认前汇总三类缺项——①分包方是否为准入合格且合作中状态（`admit_status='qualified'` 且 `cooperation_status` 非暂停/终止）；②能力范围覆盖（开关 `subcontract.scope_strict=true` 时调用供应商有效证照 `scope_items`/`scope_text` 硬比对分包条目标准与名称关键词；默认未开启时需勾选「已人工核对范围」）；③委托人同意（状态 `consented` 且存在 `category='client_consent'` 凭证附件，或开关 `subcontract.not_required_allowed=true` 且明确约定无需同意）。未开启硬门禁（`subcontract.consent_gate_enabled=false` 默认）时存在缺项须填写「转人工确认说明」并写严格审计放行；**开启硬门禁后缺项直接报 `60026` 硬阻断，即便携带豁免说明也不放行**。权限码 `task:subcontract:edit` 与 `task:subcontract:consent` 挂在「任务列表」菜单按钮子项（`task:list` 用于读取）。
- **报告分包声明注入最终 PDF 与签发前门禁（F11.03，严守 C2 哈希顺序）**：`rpt_report` 新增 `has_subcontract` 与 `subcontract_note` 列；报告详情抽屉新增「分包声明」页签（`PUT /report/reports/{rid}/subcontract` 编辑，复用 `assert_report_editable` 签章后锁定）；报告关联任务（自身或 `parent_task_id` 子任务中含分包方的任务）有分包时自动补 `has_subcontract=1` 与默认声明草稿（不覆盖人工修改）。签章端点在 `apply_seal_watermark` **之前**插入 `inject_subcontract_statement`（pypdf 追加声明页写入新 PDF 文件并更新 `pdf_file_id`，SAVEPOINT 保护失败不毒化事务），形成「原 PDF → 分包声明页 PDF → 签章水印 PDF → `compute_content_hash`（最终 PDF 字节）→ HMAC 签名」顺序，验签 `signatureValid` 与 `contentMatch` 实测一致。`sign_seal` 内新增 `assert_subcontract_sign_allowed`：开关 `subcontract.sign_gate_enabled`（默认 false）打开时，含分包报告未关联可核验的分包任务、或分包同意书缺失/分包结果未验收（`accepted`），一律报新错误码 `61005`（双侧登记）拒绝盖章；关闭时不阻断，仅补齐声明字段。
- **外部供应商门户协同（P4-E / F12，复用 `partner_user` 与门户外壳）**：`perm_scope` 扩展两个新值 `supplier_profile`（资料/证照/整改协同）与 `outsourcing`（外协进度/交接协同），**默认任何账号均不携带这两个范围**，管理员在「门户账号」供应商账号新建/编辑弹窗勾选后保存生效。新增 `portal/supplier_router.py`（前缀 `/api/v1/portal/supplier`）：每个端点走 `_supplier_guard(scope)` 同时校验门户范围、`account_type='supplier'` 与 `customer_id` 非空；所有数据按当前账号 `customer_id` 强隔离，跨单位查询或修改一律返回 `10002`（不泄露他单位记录存在性）；门户 token 与内部 token 继续保持双向隔离。
  - **资料与证照**：门户只回白名单字段（不含内部评分细则与内部定性评语），允许供应商维护本单位联系人与电话；门户提交证照强制归属本单位且初始状态为 `pending_review`（`crm_supplier_cert` 新增该状态值，`capability_covers` 只统计 `valid` 证书故**未审核证照不计入有效能力证明**，内部审核改为 `valid` 才生效），支持上传证照扫描件（上传策略模块 `supplier_cert`）与下载本企业证照附件（`owner_type`/`owner_id` 归属校验）。
  - **整改协同**：仅列出本单位审核关联的 NCR 整改要求（白名单字段），供应商可提交「临时遏制/根本原因/纠正措施」三段说明（同步写入 NCR 与对应 `qms_capa` 的 D3/D4/D5 内容列），但**绝不改变 NCR/CAPA 的验证与关闭状态**——闭环仍由内部质量人员操作，提交后站内通知质量岗。
  - **外协协同**：仅列出归属本供应商的外协单，**白名单刻意不含 `price` 金额与内部成本字段**，只回数量/交期/状态与节点进度；供应商只能填报节点进度说明/百分比（不改主表价格、数量与主状态）与三方交接单中**「供应商确认」一栏**（忽略任何伪造的 `part` 参数，不能代填项目或仓库确认）。
- **账号权限变更即时失效旧会话**：`PartnerUpdateIn` 新增可选 `perm_scope`，`update_partner` 校验白名单（`tender/visit/supplier_profile/outsourcing`，不支持的范围直接拒绝；勾选供应商协同范围但未绑定供应商单位也直接拒绝）后，写严格审计并在 commit 后调用 `portal_service.revoke_sessions` 吊销该账号全部旧门户会话（强制重新登录拿最新权限）；新建接口 `PartnerCreateIn` 同步支持 `perm_scope`；供应商账号出参 `_partner_out` 补 `permScope` 保证编辑回显准确不误清空。

### Security

- 供应商门户数据访问全部采用显式字段白名单序列化与归属校验（单位维度强过滤 + 附件归属复核 + 跨租户统一 `10002`），默认关闭两个新增 `perm_scope` 值，杜绝默认放权与跨供应商横向越权。


## [0.107.0] - 2026-12-29

### Added

- **供应商统一主数据与 13 态生命周期映射（P4-B / F09，坚决不建 `supplier_master`）**：复用 `crm_customer` 激活既有休眠列 `admit_status`（`pending/qualified/limited/disabled`）与 `cooperation_status`（`active/suspended/terminated`），新增 `admit_stage`、`risk_level`（`low/medium/high`）与 `parent_supplier_id`；13 态编码 `lifecycleState`（`LEAD`/`REGISTERED`/…/`ELIMINATED`）由三列实时计算映射输出，不在数据库另建孤立 13 态列造成三方打架。往来单位出参与列表筛选同步增加准入/合作字段，另提供 `GET /crm/suppliers/overview` 准入总览与状态分布统计。
- **供应商证照、能力项与官方人工验真留痕（F09）**：新表 `crm_supplier_cert` 支持证书类型字典（营业执照/ISO 9001/IATF 16949/CNAS/CMA/其他）、发证机构、有效期（过期读时计算 `expired` 与 `statusHint`）、`scope_text` 与结构化能力项数组 `scope_items`（支撑能力覆盖关键词匹配 `capability_covers`，为后续分包能力核对供数）；证照文件接入统一附件 `sys_attachment`（域 `supplier_cert`、归属证照行）并在全站上传设置中心注册模块 `supplier_cert`（天花板 50MB）；提供受权限保护的附件上传/列表/下载端点与人工验真留痕接口 `POST .../verify`（核验人/时间/网址/结论/备注，写严格审计，不假装对接有验证码的认监委自动接口）。
- **证照临期/过期每日扫描与分层自动冻结（B-20）**：每日 08:00 调度器独立事务扫描（另支持手动 `POST /certs/scan-due`），按 `supplier.cert.warn_days`（默认 30 天）生成 `supplier_cert_due` 事项中心待办；默认**不自动冻结**供应商，管理员确认规则开启 `supplier.cert.auto_freeze_enabled` 后过期证照供应商自动置 `disabled`/`frozen` 并签发新版名录快照。
- **合格供应商名录 HMAC 签名快照与版本对比**：新表 `crm_supplier_list_snapshot`（登记保留表不清空、`recycle.PURGE_PROTECTED_TABLES`），只追加版本不覆盖历史：每次准入审核批准、手工状态治理（暂停/恢复/冻结/淘汰）或手动签发时生成新版快照（旧版自动置 `superseded`），正文快照 JSON + SHA-256 摘要 + 复用 `app/core/signature.py` 的 HMAC-SHA256 电子签名，提供验签布尔结果与两版本 diff 接口；名录快照历史记录防篡改，历史时点名录随时可查。
- **供应商状态治理接口**：`POST /crm/suppliers/customers/{id}/status` 支持暂停（`suspend`）/恢复（`resume`）/冻结（`freeze`）/淘汰（`eliminate`），原因必填、写 `strict=True` 不可篡改审计并自动触发名录快照签发；外协投产准入守卫 `supplier.admit_gate_enabled` 已可直接读取这些状态。
- **供应商考察审核、模板 JSON 配置与准入审批引擎（P4-C / F10）**：新表 `crm_supplier_audit`（审核类型 `self/doc/field/system/periodic`，模板版本与 JSON 快照钉死在单据上防后续模板改版漂移）与明细子表 `crm_supplier_audit_item`（权重、0–100 分、结果 `ok/nc/na`、一票否决 `vetoFlag`、星标）；默认通用审核模板内置 8 条检测机构供方条款（含 2 条一票否决项），支持页面编辑保存（自动递增修订号）与 JSON 导入/导出；加权评分纯函数 `score_audit`（`na` 不计分母）自动给出总分与结论（`pass/conditional/fail`）。
- **审批接入与主数据回写钩子**：`registry.BINDINGS` 新增 `supplier_audit` 绑定（`definition_code="supplier_audit_approve"`、`pass_through=False`、总开关关闭直通走 `pass_through_hook` 同一回写函数），种子幂等落库两级审批流程定义（供应商管理初审角色 `supplier_admin` → 管理层准入审批 `mc_director`，条件分支与会签可直接在「流程设置」扩展）与审批人角色 `supplier_admin`（及 `mc_director` 前缀授权）；批准后由 `on_approved` 回写 `crm_customer` 准入状态/合作状态/风险等级并签发签名快照；**一票否决项不合格或评审结论不通过时，即便人工审批通过也被钳制为 `limited` 限用整改，绝不直接升为合格供方**；`supplier.audit.veto_hard`（默认 `false`）开启后一票否决未过直接禁止提交审批（B-20 分层）。
- **审核 NC 一键生成 NCR + 8D 复用质量域**：对 `result='nc'` 且未建单的检查项幂等生成 `qms_nonconformity`（`qms_nonconformity` 与 `qms_capa` 各扩可空 `supplier_audit_id` 关联列），可选同时按 NCR 号创建 `qms_capa` 8D 草稿（直接带 D1–D8 字段，复用现有 `Capa8dPanel` 展示）；8D 详情不在新系统里重复做流程状态机。
- **供应商绩效评分卡**：新表 `crm_supplier_scorecard`（同供应商同周期唯一），自动统计真实 IQC 合格率（外协检验单判定）与准时交付率（回发运节点实际完成日对比承诺交期）、统计当前外协逾期单数；数据不足维度允许人工录入并在 `scores_json` 标注来源与样本数，按可用维度权重归一计算总分与 `A/B/C/D` 等级、红黄绿灯。
- **前端两菜单四视图**：在「采购管理」下新增「供应商准入审核」与「供应商证照与名录」两个菜单（权限码一码一菜单，已分配 `supplier_admin` 角色与 `mc_director`）；审核页支持列表/筛选/计数页签、首列单号点开右侧抽屉（评分检查项编辑、保存即算总分、一键保存并提交审批、NC 生成与内嵌 8D 面板查看、审批追溯信息）与审核模板可视化编辑/JSON 导入导出；证照页含「准入总览(13态)/证照管理/合格名录快照/绩效评分卡」四个页签。

## [0.106.0] - 2026-12-29

### Added

- **外协 11 节点过程管理（F08 / G-12 / P4-A，B-08 主四态不动）**：`mes_outsourcing` 保留 `ordered/processing/returned/accepted` 四个主状态不变，新增子表 `mes_outsourcing_node`（11 个标准节点：需求发起/技术评审与图纸下发/选商与采购审批/下单与采购链/发料与交接/加工过程跟踪/首件确认/回厂发运/回厂与来料检验/入库与齐套提示/成本归集与结算，支持项目自定义扩展节点 `mes_os_node` 字典或页面自定义新增）；节点支持确认完成、进度填报（百分比 0–100 校验与预计完成时间，通知项目经理并写审计）与带必填原因的跳过留痕；主表状态变化自动同步对应节点进度（投产完成下单前段节点、回厂标记加工/发运完成并回填真实 IQC 检验单 ID、验收完成检验/入库提示/成本归集节点）。
- **外协主表稳定关联与归档追溯**：主表新增 `project_id`/`supplier_id`/`item_id`（与业务编码列双向按主数据派生同步，消除供应商存编码名称对不上号问题）、`asset_id`（数模资产码，评审时校验 `(asset_id, revision)` 存在且非 `void` 作废版）、`change_request_id`、`request_id/request_no`、`contract_id/contract_no`、`iqc_inspection_id`、`review_passed` 与 `archived_at`；新增 `POST /mes/outsourcings/{id}/archive`（仅 `accepted` 可归档，严格审计，归档后主表与历史节点禁改禁删、追溯仍可读）；新增 `GET /mes/outsourcings/{id}/trace` 按四元组（外协单号+项目编号+零件号+版本号）聚合数模版本、采购申请/合同、交接单、检验单、NCR、CAPA、成本行、工程变更与全部节点。
- **三方发料交接确认**：新表 `mes_outsourcing_handover`（自动发 `WJ` 单号，编号规则与字典同步登记）支持关联出库单 ID 与交接数量；项目、仓库、供应商三方各自确认（记录确认人/时间），三方未全部确认前发料节点禁止标记完成（供应商自带料场景需显式勾选「无需发料交接」确认）；三方齐备后可完成发料节点。
- **外协采购链草稿生成（B-02 铁律）**：`POST /mes/outsourcings/{id}/purchase-drafts` 只生成 `pur_request` 与可选 `pur_contract` 的 **`draft` 草稿**（草稿不发号、不提交审批、不产生审批实例），自动回填外协关联并通知采购员补全提交审批；同一外协重复点击复用已有草稿不重复建单；`mc_demand_source` 字典新增 `outsourcing`（外协加工）。
- **外协逾期扫描（B-16）**：每日 08:00 调度器在主扫描后独立事务扫描承诺交期逾期仍未回厂的外协单（另支持手动 `POST /mes/outsourcings/scan-overdue`），生成 `outsourcing_overdue` 事项中心待办与采购角色催办通知，逾期超阈值（`outsourcing.overdue_escalate_days` 默认 3 天）自动发 `mc_director` 升级提醒，**绝不自动修改项目计划日期**；回厂验收或归档自动关闭逾期事项。
- **投产守卫开关分层（B-20）**：投产边新增守卫 `outsourcing_supplier_admit_guard`，受 `supplier.admit_gate_enabled`（默认 `false`，保持存量兼容）与 `outsourcing.review_gate_enabled`（默认 `false`）控制：开启后校验供应商 `admit_status='qualified'` 且合作状态非暂停/终止、以及技术评审节点已通过。

### Changed

- **外协表单与列表真实口径**：`price` 字段语义明确为「外协总金额（元，非单价）」（与既有验收自动写成本口径一致，避免历史已入账金额翻倍）；列表「来料检验结论」列与出参富化优先展示真实 `qms_inspection` 的判定结论（`iqcRealResult`/`iqcInspectionNo`/`iqcInspectionId`）而非手填 `iqc_result` 文本，供应商列同时展示单位名称与编码；删除守卫接入统一 Ledger `guard_delete`。
- **前端外协详情抽屉多 Tab 化**：外协列表页查看抽屉新增「节点进度 / 采购链 / 发料交接 / 检验与异常 / 四元组追溯与归档」五个 Tab（组件 `OutsourcingDetailPanel.vue`），节点/交接操作结果自动联动刷新外协主单与列表。

## [0.105.0] - 2026-12-29

### Added

- **集成连接真实通道与受控测试发送（G-07）**：统一通道能力真值表（`channels.py`，区分「代码适配器已接入」「凭据配置就绪」「连接已启用可外发」）；企微与邮件（SMTP）两条通道接入真实执行器（`executor.py`），去掉企微消息硬编码 `example.invalid` 假跳转（未配置跳转基址时改发纯文本消息，基址取 `wecom.callback_url` / `portal.base_url`）；新增 `POST /integration/links/{lid}/test`（权限 `integration:link:edit`）做即时测试发送（不落任务队列，写入连接 `lastTestAt`/`lastTestResult` 并记审计，失败也留痕后抛错；邮件调试通道不视为真实投递）。
- **集成 Outbox 幂等队列与后台异步执行器（G-08）**：`intg_job` 新增幂等键 `idempotency_key`（与 `link_key` 组成唯一索引）、`next_retry_at`（退避到期时间）、`error_kind`（network/config/param/external/uncertain 错误分类）与 `is_stub`（模拟执行显式标记）列；新增 `outbox.enqueue()` 同事务幂等登记（未启用/未就绪按 `integration.unready_policy` 默认 `skip` 跳过、`queue` 留存），审批待办企微推送可通过开关 `integration.auto_enqueue.enabled` 切换到 Outbox 模式；新增后台 worker（`worker.py` 每 60s 轮询、Redis 锁防多副本、`FOR UPDATE SKIP LOCKED` 短事务抢占后在锁外执行外部请求）：网络错误按 `integration.retry.backoff_minutes` 退避自动重试、连接停用或凭据未就绪自动退回队列且不消耗尝试次数、读取超时（`ReadTimeout`）与未分类异常标为 `uncertain` **不盲目自动重发**并生成高优先级协调事项转人工核实；手动重试改走真实同步执行器（失败先提交留痕再抛业务错误，兼容既有契约）；桩执行显式写 `is_stub=1` 并在生产环境默认禁用（需 `integration.allow_stub_in_prod=true`），列表与详情显示橙色「模拟执行」标签。

### Changed

- **流程中心中心维度、SLA 与中心视图（G-09）**：`approval_instance` 新增 `biz_block` 列（发起时由 `center_resolver.py` 按流程变量 `biz_block`/`bizBlock` 或合同/任务/物料申领/报告/项目等业务单据解析，解析不到留空不伪造）；审批列表（todo/done/initiated）、`/tasks/counts`、`/cc`、`/tasks/export` 均支持 `bizBlock` 筛选且列表与计数同口径；列表批量富化所属板块中文标签 `bizBlockLabel`、最近驳回原因 `rejectReason`、运行中事项 `pendingHours` 与 `slaLevel`（normal/warn/overdue，阈值复用审批 SLA 配置）；新增 `viewScope=center` 只读中心视图：按角色新增 `center_scope` 字段（角色管理页「中心审批可见范围」多选业务中心字典，保存为中心码列表）映射到业务板块过滤，未配置的角色返回空集（不泄露全公司审批），超管可见全部中心，中心视图条目 `canAct=false` 隐藏同意/驳回与催办操作。
- **运营工作台指标与三中心运营聚合页**：新增 `GET /workbench/ops-metrics`（仅登录、纯 SQL 聚合不建表，支持 `center` 业务中心码参数返回该中心任务在制/草稿/逾期、合同审批中、运行审批、协调事项、缺料事项及全局齐套缺件/工具借用逾期指标）；工作台新增「公司运营概览」「三中心运营」两张卡片（加入默认看板与数据集目录）；新增 `/center-ops` 三中心运营聚合页（中心 KPI 行 + 按权限过滤的快捷入口 + 本中心最近任务 + 本中心协调事项），支持 `?center=` 深链。

## [0.104.0] - 2026-12-29

### Added
- **G-05 齐套自动核算与人工确认解锁（严格遵守 B-04「人工确认解锁并留痕」批复）**：
  - 新表 `mes_kitting_line`（检查明细行：`source='auto'` 每次重算替换，`source='manual'` 人工补充行保留并同步刷新实物状态），`mes_kitting` 主表新增 `task_id`（关联任务）、`manual_note`（人工补充说明，独立于系统缺件清单 `shortage_list` 不被覆盖）、`last_recalc_at`、`confirm_note` 列；新按钮权限 `mes:kitting:recalc` 挂在 `Kittings` 菜单下。
  - 自动核算 `mes/kitting_service.py::recalc_kitting` 覆盖：**物料**（任务物料分配 / 排程物料行 / 项目生效 BOM 需求 × 损耗，按「在库 − 他人预留」含本任务预留口径比对）、**人员**（复用 B9 `hr_authorization` 按任务依据标准授权校验规则）、**仪器计量**（`task_assignment.instrument_id` 关联器具状态与有效期覆盖计划完成日）、**方法**（`doc_id` 关联受控文件状态须 `approved` 且 `expire_date` 有效；纯文本方法标 `unknown` 不冒充合格）、**环境**（`env_zone` 关联 EHS 近期环境监测 `normal/abnormal` 结果）、**前置与父任务状态**。`unknown`（未配置参数/未绑版本）明确单独计数展示。
  - 新接口（prefix `/mes`）：`GET /mes/kittings/{id}/lines`（`mes:kitting:list`）、`POST /mes/kittings/{id}/recalc`（`mes:kitting:recalc` 或 `mes:kitting:edit`）、`POST /mes/kittings/{id}/confirm-kit`（`mes:kitting:confirm`）、`PUT /mes/kittings/{id}/context`（`mes:kitting:edit` 关联任务与人工备注）、`POST /mes/kittings/{id}/lines`（人工补充检查项）。`kitting_out` 同步返回新增字段。
  - 人工解锁语义：点击「确认解锁」时**执行前实时重算最新资源**，存在 `fail` 硬不满足一律拒绝（`MES_GUARD_BLOCKED`）；存在 `unknown` 时须显式勾选「已知悉未校核项」并人工确认（可配 `kitting.strict_unknown` 严格模式一律先补参数）；通过后状态置 `ready` 并发布 `DocumentStatusChanged(to_status='ready')`，**原有「齐套就绪按 BOM 自动建工单草稿与通知」联动无缝复用**，同时 `strict=True` 写审计与关闭缺件协调事项。
  - **齐套失效回退**：原 `ready` 齐套单重算出现 `fail`（如库存被其它任务出库、仪器状态变化）自动退回 `shortage` 并通知任务负责人；工单「开工」边升级为复合守卫 `work_order_start_guard`（保留原机台计量超期守卫，追加开关 `mes.workorder.require_kitting` 控制的齐套未解锁拦截，默认 `false` 灰度开启；原有 `/transition` 上的 `kitting_no_shortage` 守卫同步兼容明细行检查，原无明细老单行为完全不变）。
  - 前端「齐套检查」页头新增「齐套自动核算台」抽屉：选择齐套单、绑定关联任务与人工补充说明、一键自动核算重算、彩色标签展示各分项满足/不满足/待核结果与原因、添加人工检查项、打开人工确认解锁窗口。
- **G-03 法/环/测/安六维校核与任务分配扩展关联**：
  - `task_assignment` 新增 `doc_id`（法：受控文件）、`instrument_id`（测：计量器具）、`env_zone`（环：监测区域编码）列；`AssignmentIn`/`AssignmentUpdateIn`/`assignment_out` 同步支持（保持 `apply_resource` 原维度主数据约束不变，服务端校验受控文件非作废、器具存在）。前端任务「七维分配」编辑弹窗在法维度新增受控文件绑定下拉、环维度新增监测区域编码、测/法维度新增计量器具关联下拉。
  - 新增只读六维校核服务 `production/six_m.py` 与端点 `POST /production/six-m-check`（`production:schedule:list`，body `{taskIds}` 单次最多 50 条）：按「人 / 机 / 料 / 法 / 环 / 测」六维返回 `pass / warn / fail / unknown` 状态与逐项原因（人按上岗授权、机按设备状态、料按含预留可用量、法按受控文件有效性、环按区域监测、测按器具校准覆盖计划完成日；未配置参数项一律 `unknown`）。前端排程详情抽屉新增「六维校核」Tab 可视化展示六维结果网格。
- **F03 安全许可与隐患联锁只读检查**：新增 `safety/clearance.py::check_operation_clearance`（区域高/特高未闭环隐患检查、OA 作业许可 `work_apply` 批准单与表单日期区间覆盖计划时段匹配；未识别日期或规则未配时返回 `unknown` 转人工核对）。开工复合守卫预留 `safety.clearance_gate_enabled` 开关（默认 `false`）接入点。
- **F07（G-11）设备维护保养自动计划与周期回写**：
  - 新增 `asset/maint_jobs.py::auto_generate_maint_plans`：按设备 `maintain_cycle_days` 与 `next_maintain_date`（提前期 `asset.maint.plan_lead_days` 默认 7 天可配）预生成 `order_type='maintain'` 保养工单（**同设备已有未关闭保养工单时幂等跳过**）并通知设备责任人；挂入每日 08:00 调度（独立事务不影响主扫描）并新增手动端点 `POST /asset/maint-orders/auto-plan`（权限 `asset:maintOrder:create`）。
  - 保养类工单完工（`done`）钩子现在自动回写设备台账 `last_maintain_date` 并按周期天数推算更新 `next_maintain_date`（维修/大修单不改保养周期）；维保备件申领直接复用 G-04 物料申领单（`source_type='maintenance'`, `source_id=工单ID`）走统一出库账。


## [0.103.0] - 2026-12-29

### Added
- **G-03 工作日历排程、物料预留与局部重算闭环**：
  - 新增纯函数工作日历模块 `production/calendar.py`（`sys_config` `production.calendar` 配置 ISO 工作日、上下班与午休时段、节假日，默认周一至周五 08:00–17:00 午休 1 小时）；自动排期与重算均按工作时段推进，不再跨午夜/周末连续顺移。新增 `GET/PUT /production/calendar`（查看需 `production:schedule:list`，修改需 `production:schedule:publish`），前端排程甘特页新增「日历设置」弹窗。
  - 排期资格区分：不指定任务的全量自动排期默认只排 `in_progress`（立项生效）任务（不再把草稿任务排进正式计划）；显式勾选 `task_ids` 允许排进草稿方案做预排模拟（未发布不占正式资源）。设备占用额外纳入未完工保养工单维护窗口（避让计划保养时段）。
  - **物料排程预留账**：新表 `ast_stock_reservation`（唯一键 `(plan_id, item_id, task_id)` 行内状态流转），统一可用量口径 `asset/material_service.py::available_stock` = 在库结存 − 其它已发布方案有效预留（`item_stock` 在库口径不变）。发布时写入/刷新预留、取消方案或停止任务自动释放预留，解决不同已发布方案对同一批库存重复承诺超分的问题。
  - **发布冲突明示确认与跨视图同步**：`POST /production/plans/{pid}/publish` 新增可选参数 `confirmPartial`（默认 `false`）。方案含冲突行且未显式确认时返回明确报错不再静默跳过；确认部分发布（`confirmPartial=true`）时对未排入任务生成协调事项留痕。发布同步更新未完成的 WBS 甘特行日期（`start_date/end_date` 与项目进度）并刷新物料预留（排程发布通知责任人由 0.101.0 事件订阅发送）。
  - **手动修正、版本快照与受影响重算**：`prd_plan` 扩 `base_plan_id` / `revision_no` / `change_reason` / `dirty_flag` / `calendar_snapshot` 列；新表 `prd_plan_revision` 留修订快照。新增端点：`PUT /production/plans/{pid}/schedules/batch`（草稿批量改期，必填修改原因、存修改前快照、乐观锁、自动标记重叠冲突行并置需重算）、`POST /production/plans/{pid}/revisions`（从已发布/确认方案复制生成新版本草稿，不改原方案）、`POST /production/plans/{pid}/recalc`（只重算选中/目标未完成任务的受影响排期，未选中行固定占用、不动实际工时，写重算后快照）。前端详情抽屉提供「局部重算」与「创建修订版」按钮，有冲突时发布弹窗明确确认「仅发布无冲突部分」。
  - **三中心工艺模板补齐**：工艺模板种子新增 `wt_std`（风洞试验标准流程，9 道工序）与 `cfd_std`（CFD仿真分析标准流程，8 道工序）及配套工种/设备目录；`prj_process_template_item` 按模板默认写入 `task_type`/`biz_block`/`center`（模型 3 个模板对应模型中心、风洞模板对应风洞中心、CFD 模板对应 CFD 中心），套模板生成的任务自动归属正确中心。已存在模板仍幂等跳过不覆盖管理员调整。
- **G-04 物料申领单与缺料/采购闭环（库存仍只有 `ast_ledger` 一本账）**：
  - 新表 `ast_material_req` + `ast_material_req_item`（单号前缀 `SL` 走编号规则 `material_req`）；流程注册表新增 `material_req`（`pass_through=True`，默认无定义直通「待出库」，管理员在「流程配置」配好 `material_req` 流程后自动走审批）。
  - 新增 `/asset/material-reqs` 接口组（列表/计数/详情/新建/编辑/删除/提交/取消），静态路径 `/counts` 声明在 `/{id}` 之前；新增「生成出库单」（幂等复用未确认出库单，`pur_stock_order(order_type='out', source_type='material_req', source_id=...)`）与「转采购申请」端点（只生成 `pur_request` `draft` 草稿，`demand_source='kitting_gap'`，绝不自动提交/审批，同一申领单未提交草稿幂等复用）。
  - 采购/通用出入库确认钩子在同一事务内执行：出库确认回写申领行 `issued_qty` 与申领单状态（防超发拦截）、**同步冲减核销对应物料预留（杜绝在库与预留双扣）**、按物料复核未闭环缺料事项；入库确认自动复核缺料事项，可用量补足后标「已解决待确认」并通知责任人补申领。
  - 排程发现物料缺料时自动写入 `material_shortage` 类型协调事项（同任务同物料活跃事项唯一防重，记录缺口数量）；`ops_action_item` 扩 `quantity` 列支撑缺口数量记录。
  - 菜单：「库存与资产 → 进出库管理」新增「物料申领」菜单 `/asset/material-reqs`（组件 `asset/MaterialRequisitionList`，`biz_user` 按现有 `asset:` 非计量规则自动获得基础权限；发料确认仍需库房权限）。前端支持完整筛选/页签计数、详情抽屉操作与新建/编辑明细行。
- **G-06 工具与计量仪器借用关联及逾期催还**：
  - `ast_tool_loan` 扩 `target_type`（`tool`/`instrument`）、`instrument_id`、`task_id`/`task_no`、`project_id`/`project_no`、`plan_id`、`return_condition` 列，`tool_id` 放开可空（仪器借用不绑定 `ast_tool`）。
  - 工具领用弹窗新增「关联任务」下拉；仪器借用走统一 `ast_tool_loan`（`target_type='instrument'`，列表复用 `tool_no/tool_name` 列存仪器编码名称），借用前校核器具计量状态（`qualified/limited` 可用）与 `next_date` 必须覆盖预计归还日，重复未归还借出拦截；已结束/停止任务不可新借。领用成功自动关闭对应的 `tool_borrow` 提醒事项。
  - 新增 `asset/loan_jobs.py` 借用临期/逾期扫描（提前天数 `asset.tool.remind_days` 默认 3 天可配）：挂入每日 08:00 调度（独立事务不影响主扫描）、新增手动触发端点 `POST /asset/tool-loans/scan-overdue`；通过事项中心防重 + Redis 日标记限频，避免每天重复轰炸同一借用单。
  - 前端「工具领用归还」页新增「仪器借用登记」弹窗（器具远程搜索下拉）、「全部借用记录」抽屉（合并展示工具与仪器借用、关联任务号、归还状况填写归还）。

### Fixed
- 工具领用归还/删除中对 `tool_id` 为空（仪器借用）调用 `db.get(Tool, None)` 的 SQLAlchemy 主键告警加空值守卫。


## [0.102.0] - 2026-12-29

### Added
- **统一运营事项中心（`ops_action_item` 表 + `/ops-items` 接口 + 工作台入口）**（P0 横向底座）：
  - 新模块 `app/modules/opsitem`（四件套），将缺料、待申领、待借用、计量风险、排程冲突、跨中心移交、集成异常、合同待办等需要跟踪闭环的事项统一管理，与仅负责消息送达的 `sys_notify` 分工。
  - 幂等防重：`active_key`（活跃状态非空、关闭/取消置空）建唯一索引，同一事项未关闭时重复触发只更新上下文、不重复建单和重复轰炸通知；关闭后可再次生成新事项。
  - 端点：`GET /ops-items`（登录可看本人相关，`viewScope=all` 需 `ops:item:viewAll`）、`GET /ops-items/counts`、`POST /ops-items/{id}/action`（认领/办结/关闭/重开/改派，改派需 `ops:item:assign`；办结与关闭必填处理说明并写审计）。新按钮权限挂在「工作台」菜单按钮子项下。
  - 前端：新增不占侧栏菜单的事项列表页 `/ops-items`（`extraRoutes` 内嵌于系统外壳），并在工作台默认看板目录新增「我的协调事项」数据集卡片（支持配置自定义看板，行级深链直达业务页面）。
- **G-01 合同业务分类与交付物清单**：
  - `ctr_contract` 新增 `final_task_type` / `biz_block` / `lead_center` / `is_subcontract` / `subcontract_scope` 列；新表 `ctr_deliverable`（交付物名称、类别、数量、终任务类型、目标中心、交付节点/偏移天数/固定日期、验收要求），交付物附件接入统一附件 `sys_attachment` 并复用合同附件下载/删除归属鉴权。
  - 新增 `POST /contract/contracts/{cid}/deliverables/{did}/attachments`；合同详情/新建/更新出参增加上述字段与 `deliverables` 列表（请求 `deliverables` 不传时不改动交付物，兼容旧客户端）；已被任务引用的交付物禁止删除；合同作废/删除时联动处理关联事项与交付物。
  - 提交审批新增终任务类型/牵头中心校验（`contract.dispatch.require_type` 开关控制，**默认关闭**以免打断存量合同提交流程；开启后普通合同提交必填，框架合同豁免），流程变量新增 `final_task_type` / `lead_center` / `biz_block` / `is_subcontract` 供审批条件路由使用。
  - 合同审批通过（E01）新增独立事件订阅 `contract.dispatch_hint`（开关 `event.trigger.ApprovalCompleted.contract.dispatch_hint`，可在流程与事件开关面板控制）：给经办人发站内通知并生成「合同待办委托/立项」协调事项（幂等、不自动创建委托或任务）。
  - 前端合同编辑页新增「终任务类型 / 牵头中心 / 业务板块 / 分包开关与范围」字段与「交付物清单」可编辑卡片（支持行内上传附件），合同列表新增中心筛选与中心列。
- **G-02 终任务路由、任务来源扩列与跨中心拆单**：
  - 新增字典 `biz_center`（业务中心，`extra` 配 `bizBlock/deptIds/defaultOwnerId`）、`final_task_type`（终任务类型，`extra` 配 `center/taskType/roleGroup`）与 `deliverable_category`（交付物类别），全部可在「字典管理」中维护扩展字段；新增跨域配置解析服务 `app/services/biz_routing.py` 和 `GET /task/routing-options` 路由元数据接口。
  - `task_task` 新增 `entrust_id` / `parent_task_id` / `project_id` / `deliverable_id` / `executor_id` / `executor_name`（执行责任人，区别于负责人）/ `route_source` / `route_request_id`（拆单幂等键）列，`task_item` 新增 `entrust_item_id`（防止重复复制委托明细）；列表过滤白名单同步支持新外键筛选。
  - 新增 `POST /task/entrusts/{eid}/split-dispatch` 跨中心拆单接口（行锁 + 单事务原子创建 + `request_id` 幂等重放返回原任务、`deliverable_id` 已关联幂等复用、明细行防重复分配；承担中心决定 `biz_block`、终任务类型决定专业 `task_type` 与 `role_group`；`partial` 时保留委托「已受理」状态待补方向，全部完成才推进「已生成任务」），支持可选创建统筹父任务。前端委托列表「已受理」行新增「跨中心拆单」抽屉（自动预填默认路由、选择负责人与明细行、显示已关联任务并可跳转）。
  - 新增 `POST /task/tasks/batch-link-contract` 存量无合同任务批量补挂已审批合同工具（不猜不覆盖其它合同关系，写审计）。
  - 父任务完成门禁：开启 `task.parent.finish_gate`（默认开）时存在未完成子任务不允许父任务完成；来源委托自动关单 `close_by_task` 升级为该委托下所有未停止任务完成才关闭。

### Fixed
- **套工艺模板生成任务丢失合同且全部硬编码为模型加工中心**（`project/service.py::apply_template`）：
  - 移除 `task_type='model'` / `biz_block='model_center'` 硬编码，`prj_process_template_item` 新增 `task_type` / `biz_block` / `center` 列（存量 3 个模型模板已回填），生成任务优先按工序行归属中心与任务类型落库并正确计算 `role_group`。
  - 生成任务现在自动携带项目的 `contract_id` / `contract_no` / `customer_id` / `customer_name` 与 `project_id`，写入执行责任人默认值与 `route_source='template'`；模板详情接口返回新增字段。
- **委托转任务路由硬编码与空负责人/空部门问题**（`task/entrust.py`）：
  - 废除硬编码 `TYPE_BIZ_BLOCK` 映射，改由 `final_task_type` 字典 `extra` + `ops.route.entrust_default` 配置驱动；**委外测试（outsource）不再默认归入 `consulting_dept` 工程咨询部**（遵循 B-18 批复，未指定中心时 `biz_block` 留空待人工指定牵头中心）。
  - `dispatch_to_task` 负责人优先级改为「指定负责人 > 中心默认负责人/部门负责人 > 留空待指派」，**不再默认写成当前点击操作人**（修复默认变成系统管理员的问题）；承担部门优先取入参或中心配置部门，不再落空或错配；执行责任人默认同负责人并写入 `entrust_id`；支持只有往来单位、未填合同的门户自助委托在合同可选规则下正常生成任务草稿（此前直接报错无法生成）。


## [0.101.0] - 2026-12-29

### Changed
- **导航调整：「项目管控」从业务中心迁入模型中心**（会话内指令）：
  - 「业务中心 → 项目管控」（项目管理 / 项目报价 / 费率卡 / 工艺模板 / 项目评审 / 成本归集 / 项目结项）整体移到「模型中心」第二位，紧随「项目中心」之后；业务中心保留客户与交易、生产交付、财务管理、采购管理四组。
  - 分组目录与全部子菜单的 `name`、路由 `path`、`component_key`、权限码全部保持不变，角色既有授权与深链不受影响；存量库执行 `uv run python scripts/migrate_nav_zones.py` 即可幂等归位。
  - 全景对照数据 `mcAtlas.json` 中相关页面的位置说明同步更新。

### Fixed
- **排程方案发布与任务完成事件接通真实发布与订阅（消除「死开关」）**：
  - `POST /production/plans/{pid}/publish` 现在会真正发布 `SchedulePlanPublished` 事件；新增订阅处理器通过 `common/notify.py::notify` 给涉及任务的负责人发站内排期发布通知（自动排除操作人本人、带深链与开关 `event.trigger.SchedulePlanPublished.notify.plan`）。
  - 任务「完成」（`finish`）动作现在发布 `TaskCompleted` 事件并挂接完成提醒订阅（含父任务负责人通知预留，`event.trigger.TaskCompleted.notify.done` 开关可控）；两项开关均自动出现在「系统管理 → 流程与事件开关」面板且真实生效。
- **审批中心业务类型下拉覆盖全部已登记业务类型**：新增 `GET /approval/biz-types`（仅登录，覆盖 `registry.BINDINGS` 全部 25+ 个业务类型并统一中文标签，常见 9 类排序在前），前端下拉改为接口加载（失败回落本地 9 项兜底），补齐全部业务类型中英文词条；审批导出业务类型中文映射同步复用该函数（此前十余类业务在下拉里选不到、部分类型导出显示英文码）。
- **资源总控状态页签计数与「全部」不一致修复**：状态页签补全 `to_repair`（待修）与 `sealed`（封存），并按后端 `byStatus` 自动补齐任何非零未知状态页签，保证各分项页签计数之和恒等于「全部」（根治 `fault → to_repair` 设备无处归类的计数差异现象）；编辑状态下拉同步补充「待修」。
- **封堵同一采购合同跨入口重复入库**：「采购管理 → 出入库」入库确认前的累计上限校验（`_assert_stock_in_within_contract`）现在同时扣减同一采购合同下资产线「到货验收」（`ast_receipt`）已验收合格的数量，防止同一批采购经「到货验收」和「出入库」两条路径重复入账导致库存翻倍；报错文案明确提示含到货验收已入库量。


## [0.100.3] - 2026-12-28

### Changed
- **作业申请发起改为页内标准卡片布局，去掉全屏弹窗**（会话内反馈，对齐 0.100.2 新申请体验）：
  - 点「新建作业申请」在**当前工作区页内**打开 `.bs-page--scroll` + `.bs-page-card`（带边框白卡、`PageHeader`、右上角返回按钮），不再弹出全屏弹窗。
  - 第一步「选择作业类型」卡片在页内展示；选类型后进入第二步**左表单 + 右可折叠辅助栏**：
    - 左表单顶部可一键「上一步」重选类型（未保存输入自动存本地草稿不丢），底部操作条为左侧「保存草稿」、右侧「提交审批」。
    - 右栏提供**审批链**（时间线 + 预估审批人姓名，条件字段变化自动刷新，支持单卡/整体折叠）与**最近提交的同类申请**（当前类型的最近 5 条记录，点击单号直接打开本页详情抽屉查看表单回显/审批时间线或撤销）。

### Added
- `GET /oa/work-apply-catalog` 目录项新增 `flowDefinitionCode`（绑定审批流程 code，用于审批链预览）、`sections`、`formVersion` 字段；权限与既有返回保持不变。


## [0.100.2] - 2026-12-28

### Changed
- **OA 新申请改为页内标准布局，不再弹出无边框全屏弹窗**（会话内反馈）：
  - 点击模板后在当前页面骨架内切换为 `.bs-page--scroll` + `.bs-page-card`（带边框白卡 + 统一 `PageHeader` + 右上角 `BackButton`），左侧保留导航与标签页，不再跳出设计体系。
  - 表单卡片底部提供操作条（清空重填 / AI 预填、保存草稿 / 提交审批），吸底样式含 `env(safe-area-inset-bottom)`；模板目录新增本地关键词搜索框。
- **审批链直接显示在申请表右侧（可折叠）**：
  - 右栏默认展示「审批链」时间线（节点名称 + 类型/签署模式标签 + **预估审批人姓名**），条件分支字段（`exposeVariable`）填写后防抖 500ms 自动重新推算，也可点刷新按钮手动刷新；未绑定流程或流程开关关闭时显示直通说明。
  - 右栏支持**整体收起 / 展开**（标题栏折叠按钮），每个卡片也可单独展开/收起；窄屏（<1100px）自动堆叠到表单下方。
- **右栏新增「最近提交的同类表单」与「相关入口」**：按 `form_key` 拉取本人最近 5 条非草稿同类单据（单号 + 状态标签 + 时间），点击单号在当前页打开**共享详情抽屉**（只读表单 + 流程图 + 时间线 + 撤回，新组件 `OaInstanceDetailDrawer.vue` 与「我的申请」复用同一实现）；底部快捷跳转「我的申请」「流程待办」（按权限显隐）。

### Added
- `POST /approval/preview`（含画布草稿 `nodes` 预览）返回的每个路由节点新增可选字段 `approverNames: string[]` 与 `approverNote: string`：服务端按当前登录人与传入流程变量调用引擎 `_resolve_assignees` 只读解析审批人（解析失败降级为空数组，不影响分支走向预览）。`FlowPreviewNode` 类型同步补充可选字段。


## [0.100.1] - 2026-12-28

### Changed
- **OA 表单支持「不停用」直接编辑改版（老数据老办法）**（会话内需求）：
  - 「流程处理 / 表单设计」（`OaFormPanel`）已发布表单行现在直接显示**「编辑」**：点击后自动创建（或复用该模板已有的）新版本草稿并直接进入设计器，**线上已发布版本保持 `published` 不停用、目录照常可申请**；不再要求先停用模板。
  - 「新建版本」创建草稿后直接打开设计器（此前只建草稿不打开）；设计器头部新增版本标识、**新旧版本隔离提示条**（`oa.design.draftIsolationTip`）以及「**保存并发布**」按钮（保存草稿 → 确认 → 发布一键完成）。
  - 后端 `new_version` 改为**幂等复用**：同 `key` 已有未删除 `draft` 草稿时直接返回该草稿，避免反复点「编辑」堆积多个草稿版本；直接 `PUT` 修改已发布行的旧守卫（`62005`）保持不变，防止原地改动线上模板。
  - 发布沿用既有 `publish_form`：新版发布成功后才自动停用同 `key` 旧 `published` 版本；新申请从「新申请目录」发起的立即使用新版本。
- **老版本草稿与在途/历史单据完全按原版本口径**：
  - `save_draft`（传 `id` 续填）与 `submit_draft` 改为**钉死草稿原绑定的 `form_id` 与 `inst.schema_json` 快照**，允许在 `disabled`（被新版顶替或手动停用）旧版本上继续保存与提交；只有模板被软删时才拒绝。新申请 / 新建草稿仍只允许 `published` 模板。
  - 「继续填写草稿」（`ApplyForm.vue?draftId=`）在目录里找不到旧版 `formId` 时，自动按草稿详情返回的 `schema` 快照重建表单继续编辑提交，不再提示「草稿不可用」。

### Fixed
- **服务端草稿走审批流程提交后单据状态停在 `draft`**：`_dispatch_flow` 走审批引擎分支此前只写 `flow_instance_id` 不把 `inst.status` 从 `draft` 改为 `running`（`apply` 因建单默认 `running` 未暴露，草稿转正后会出现「审批在跑、我的申请里还显示草稿、还能被改删」的漏洞）。现统一在 `_dispatch_flow` 写入 `status="running"` 并清空 `finished_at`。


## [0.100.0] - 2026-12-28

### Added
- **「文件管理」独立顶层导航模块**：从「经营与协同」拆出，作为全企业文件与数字资产中枢。原「知识与文档」更名为「文件中心」、原「外部分享链接」更名「外部分享」、「知识中心设置」更名「文件设置」并移入本分区；新增「权限管理」页。原菜单行 `name` 不变，既有角色授权全部保留（原空目录 `KnowledgeDocs` 迁空后下线）。
- **企业统一 ACL 权限引擎（现有文件与未来 NAS 共用）**（`knowledge/acl.py`，**复用唯一授权表 `kb_permission`**）：
  - **8 个细粒度能力位**：浏览 / 预览 / 下载 / 上传 / 编辑 / 删除 / 分享 / 管理；`actions` 为空时按旧 `read/edit/manage` 档位展开，旧规则零迁移兼容；「可预览不可下载」在下载端点真实拦截。
  - **判定优先级**：超管 → Owner（防死锁）→ 非 Owner 的 **Deny 一票否决** → `editor_ids` → 就近 Allow（沿空间/文件夹继承链由近及远）→ 企业默认策略；`propagate=0` 仅对当前对象生效，文件夹 `inherit_perm=0` 可切断上级继承；支持规则有效期（过期自动失效）。
  - **覆盖对象**：空间 / 文件夹 / 文档 / 业务附件（`attachment` 带 `domain` 消歧）/ **NAS 路径前缀（`path`）预置规则**（规范化路径防 `..` 穿越，沿父前缀继承，默认最小权限拒绝）。
  - **统一文件中心**：「全部文件」视图把知识库文档与各业务域统一附件（合同/报告/计量/OA/反馈等 `sys_attachment`）合并检索，SQL 下推可见性（各域查看权限白名单 + 本人上传 + 显式 ACL 叠加 Deny 否决），统一预览 / 下载鉴权入口与 KPI 统计。
  - **权限治理工具**：「权限管理」支持按对象/主体/允许拒绝检索、新建/编辑/删除（进回收站）、**按人员/角色/部门反查规则**、**有效权限溯源**（逐能力展示允许/拒绝及命中来源与继承路径）；文档权限抽屉同步升级为允许/拒绝 + 能力多选 + 有效期。
  - **新端点**：`GET /knowledge/filehub/{overview,counts,items}`、`GET /knowledge/filehub/attachments/{domain}/{aid}/{preview,download}`、`GET /knowledge/filehub/lookup`、`GET /knowledge/acl`、`POST/PUT/DELETE /knowledge/acl`、`GET /knowledge/acl/{counts,effective,by-subject}`、`POST /knowledge/settings/storage-test`。
- **企业级文件设置（4 个页签，全部服务端真实生效）**：上传与存储（存储后端 local/nas 标记、存储根目录配置 + 写探针与容量测试；切换后旧根目录文件仍可下载）、权限与共享（共享空间默认全员可读、外部分享总开关、自助授权开关、外链默认有效期与默认档位）、配额管理（个人空间容量配额，超限 94010）、审计策略（下载/预览写审计开关）。
- **角色与权限码**：新增角色 `file_admin`（文件管理员，全量知识库与 ACL 权限，种子只建角色不建用户）；新权限码 `knowledge:acl:{list,edit,inspect}` 登记在 `MENU_TREE` 新菜单与按钮上；`biz_user` 不自动授予 ACL 管理与系统设置权限。
- **数据库迁移**：`l12b3c4d5e6_file_hub_acl.py`（当前 head）—— `kb_permission` 新增 `resource_key`/`effect`/`actions`/`propagate` 列与索引，`kb_folder` 新增 `inherit_perm` 列。
- **新错误码 94010–94013**（`FILEHUB_QUOTA_EXCEEDED` / `FILEHUB_ACL_DUPLICATE` / `FILEHUB_SHARE_DISABLED` / `FILEHUB_ACL_INVALID`），前后端双侧登记。


## [0.99.3] - 2026-12-28

### Fixed
- **OA 明细表运行态缺少 datetime/time 单元格控件**：`TableEditor` 设计态已支持 `datetime`/`time` 子列类型，但运行态模板只渲染 text/textarea/number/money/date/select，导致配置为日期时间的明细列（如差旅费报销单的出发时间/到达时间）在填写页显示空白。现补齐 `datetime`（`YYYY-MM-DD HH:mm:ss`）与 `time`（`HH:mm:ss`）选择控件。
- **软删除的种子 OA 模板会被 `init_data` 重新创建**：`_seed_oa_forms` 与 `import_work_apply_forms` 此前只检查 `deleted == 0`，管理员删除系统示例表单（请假/报销/用章）或作业申请表单后再次执行种子会重新复活。现按 `key` 检查全部历史版本（含软删），已删除模板不再被重建；仍存在的模板继续执行字段/流程安全底线修复。
- **软删除的演示部门导致 `init_data` 中断**：`_seed_depts` 此前只按 `code + deleted == 0` 查询，管理员停用/软删旧演示部门（D00/D04 等）后再执行种子会触发 `sys_dept.code` 唯一键冲突（1062）并整批回滚。现按 `code` 兼容已软删记录：已删除部门不重建、不改挂软删行父级，演示部门仍存在的环境行为不变。

## [0.99.2] - 2026-12-28

### Fixed
- **模型中心项目甘特图层级与任务栏宽度**【提交源：线上反馈 FB202612280001 · 提交者：蒋侃（项目建设部） · 时间：2026-12-28 10:04:07 · 链接：https://portal.hmvic.cn/feedback/36】：
  - **同层级左侧对齐、下一层级向右缩进 2 字符**：甘特左侧任务栏改为独立 HTML 列渲染，按 WBS 编码识别父子层级（支持 `1.2` 点分码与 `0101`→`0100` 四位层级码，无 WBS 编码的行按 `seq` 排在同级末尾），左对齐渲染，每深一层向右缩进 `2em`（2 个汉字宽）；
  - **任务顺序改为 WBS 层级顺序**：不再按开始日期排序（此前插入的 `0101 CAS评审` 因开始日期晚于 `0200` 而被排到 `0200` 之后），父任务在前、子任务紧跟父任务且同父兄弟相邻；左栏行高与 ECharts category band 几何严格对齐，关键路径 / 里程碑 / 今日线 / 前置连线保持可用；
  - **左侧任务栏宽度支持动态拉伸**：左右栏之间新增可拖拽分隔条（支持拖动、方向键微调、双击恢复默认宽度），宽度记忆在本机 `localStorage`（`bs.projectGanttTaskColWidth`）。
  - 纯逻辑抽至 `project/components/ganttModel.ts`（排序 / 层级 / 缩进），新增 vitest 单测 5 例。

---

## [0.99.1] - 2026-12-24

### Fixed
- **桌面客户端自动更新下载完成后不主动关闭并安装的问题**：此前仅发普通系统通知并依赖 `autoInstallOnAppQuit`（而客户端平时点窗口 X 只是最小化隐藏到托盘、并未退出应用，所以只有手动右键托盘「退出」才触发安装）。现在更新下载完成后会主动把窗口唤到前台并弹出模态确认框「新版本已下载完成」（默认按钮「立即重启安装」），点击后立即设置退出标志（绕过托盘隐藏拦截）、调用 `autoUpdater.quitAndInstall(true, true)` **自动关闭当前客户端、NSIS 后台静默安装并在完成后自动重新打开应用**；若 `app.quit()` 被表单 `beforeunload` 等拦截超过 5 秒未退出，兜底销毁窗口后退出进程让已启动的安装器继续执行（源码核实 `quitAndInstall` 同步先 spawn 安装器再调 `app.quit()`，无启动竞态；`will-quit` 清理兜底定时器）。选择「稍后」后可通过**点击系统通知**或**托盘菜单新增的「立即重启安装新版本」**一键触发同样的重启安装；托盘手动「检查更新」在已下载完成时也会直接弹出重启安装框而非重新下载提示。新增 `updateFlow` 纯逻辑单测 4 项覆盖参数、幂等防重、异常兜底退出与定时器清理。

## [0.99.0] - 2026-12-24

### Added
- **桌面客户端默认服务器与随时改地址**：内置默认连接地址改为 `https://portal.hmvic.cn`（常量 `DEFAULT_SERVER_URL`），无本地配置启动时直接连接该正式地址（也可通过环境变量/配置文件/预置 `server.json` 指定其他服务器）。服务器设置页默认预填该地址、不再空白，新增「恢复默认地址」一键回到 `https://portal.hmvic.cn` 和「返回系统」按钮（未保存也能直接退回系统，不再只能强制提交）。
- **App 与网页版界面区分**：在 Electron 桌面客户端内，登录页右上角与登录后左下角「系统指南」下方的两处「客户端下载」入口自动隐藏，原位替换为「服务器设置」入口（调用客户端桥 `bizsysDesktop.openServerSetup` 打开原生设置页；托盘菜单「服务器设置…」同样可用）；纯浏览器/网页版两处「客户端下载」保持不变，仍指向线上 GitHub Release 固定下载链接。
- **邮箱登录移到 tab 左侧并支持后缀下拉与记住用户名**：
  - 邮箱登录页签移到账号页签左侧，当系统开启邮箱登录且未指定 `?tab=account` 时默认选中邮箱页签（未开启邮箱登录时仍默认账号页签）。
  - 邮箱输入改为「邮箱前缀输入框 + 邮箱后缀下拉框」（通过 `el-input` append 内嵌 `el-select` 一体呈现），后缀只提供系统邮箱登录白名单配置的域名，不能手输；后端 `/public/branding` 新增下发 `emailDomains`（仅在邮箱登录开启时返回 `auth.email_login.domains` 解析出的后缀列表）。支持用户粘贴完整邮箱（含 `@` 和域名）失焦时自动拆分为前缀并匹配切换到下拉后缀，提交/发码统一按「前缀 + 所选后缀」拼接成小写邮箱。
  - 新增「记住用户名」复选框（默认勾选，邮箱页签下同样记住邮箱前缀与所选后缀），与原有「记住登录状态（30 天免登录 token）」语义分离：登录成功后写入 `localStorage`，下次打开登录页自动回填用户名或邮箱前缀，取消勾选立即清除已存记录。
- 测试：纯函数 `emailLogin` 工具单测（后缀白名单约束、拼接规范化、记住凭据读写/部分更新/取消清除）；后端测试补 `emailDomains` 默认值与白名单开启下发/恢复；桌面包 `node:test` 增加默认地址常量与设置页预填断言；桌面 Electron 冒烟更新为验证 App 内隐藏下载、服务器设置打开与默认地址恢复；E2E 新增邮箱 tab 最左默认激活与后缀下拉提交请求体校验（路由拦截 mock 品牌配置，无需后端开启邮箱登录）。

### Fixed
- 修复 Electron 单实例锁在 `whenReady` 后才设置 `userData` 导致测试/多用户数据目录实例与默认实例抢锁退出的问题：提前到 `requestSingleInstanceLock()` 之前设置 `userData` 目录。
- 修复后缀 `el-select` 放在 input `append` 插槽内时 Element Plus 自带 `-20px` 左右负边距在 `padding: 0` 下向输入框两侧溢出的问题：显式清零 select 外边距、固定宽度并去除内层重复边框阴影，保证前缀输入区与后缀下拉严丝合缝贴合；自动拆分粘贴邮箱后同步把输入框横向滚动归零。
- E2E 登录助手 `auth.ts` 先切换账号 tab 再点击验证码刷新（避免邮箱默认激活时点击隐藏面板中的验证码），图形验证码输入框选择器精确为 `.captcha-input input`、用户名精确为 `#pane-account input` 首个输入框，`captchaAnswer` 支持可选环境变量 `E2E_REDIS_DB`（默认 DB 0 不变）。

## [0.98.0] - 2026-12-24

### Added
- **Windows 桌面客户端（Electron 瘦壳）**：新增 `desktop/`（`@bizsys/desktop`）包，主进程启动本地回环 HTTP 服务托管 `frontend/dist`（SPA history 回退、防路径穿越、带与生产一致的 CSP），并把 `/api/` 流式代理到用户配置的中心服务器（透传鉴权头、查询参数与二进制/导出流，单请求超时 300s 与 nginx 对齐），前端业务代码零分支复用。首次启动提供服务器设置页（地址规范化、`/api/v1/health` 连通自检、不可达不落盘），保存后自动进入系统；不同服务器使用独立 `session.partition` 隔离 token。内置单实例唤起、托盘常驻（关闭最小化到托盘，菜单可显式退出）、开机自启接口、未读消息 60s 静默轮询触发 Windows 原生通知（点击通知站内跳转路由）、打印机枚举/静默打印 IPC、自动更新（`electron-updater` generic 源，启动与定时后台检查、下载完成通知、退出时安装，不强制打断填写表单）。主进程安全基线开启 `contextIsolation` / `sandbox` 并拦截外站导航与外部窗口交由系统浏览器处理。附 HMVIC 品牌多尺寸图标 `icon.ico` / `icon.png` 与 NSIS 配置（非一键安装、允许改目录、固定产物名 `bizSys-Client-Setup.exe`）。
- **线上安装包发布与两个固定下载入口**：
  - 新增独立工作流 `.github/workflows/desktop.yml`（`windows-latest`，支持手动触发或 `desktop-v*` 标签触发），执行桌面 Node 测试、`tsc`、前端构建、真实 Electron 冒烟（自带内存桩服务器测首次设置流程与预置地址直启）后打包 NSIS 安装包，上传固定命名产物到公开 GitHub Release `desktop-latest`（直链 `https://github.com/dqf514/bizSys/releases/download/desktop-latest/bizSys-Client-Setup.exe` 永久不变）；手动触发版本号自动取 `1.0.<run_number>` 保证自动更新可递增。
  - 登录窗口右上角新增「客户端下载」入口链接（含桌面与移动端无重叠适配），登录后左下角「系统指南」正下方新增「客户端下载」按钮（继承导航底部按钮样式、折叠态图标居中一致），均在浏览器新标签/系统浏览器打开线上地址；客户端内部也支持原生待办提醒。地址由 `/public/branding` 新增字段 `clientDownloadUrl` 下发（`sys_config` 的 `client.download_url` > 环境变量 `CLIENT_DOWNLOAD_URL` > 默认 GitHub 直链），管理员改镜像地址无需改前端代码。
- 测试：桌面包 `node:test` 覆盖地址规范化、分区键、SPA 回退与静态 404、路径穿越拦截、GET/POST/二进制代理透传、不可达服务器拒绝保存共 7 项；前端新增 `useDesktopClient` 纯函数单测与后端 `test_client_download_branding.py`（默认值与覆盖恢复）；Playwright `regressions.e2e.ts` 新增两个下载入口位置与行为断言，列配置用例改为开始前/结束后恢复默认保证跨次重复执行幂等；`e2e/auth.ts` 登录助手改为 `networkidle` 后点击刷新验证码再取响应体，消除导航竞态。

### Changed
- 工作区 `pnpm-workspace.yaml` 纳入 `desktop` 包并配置 `allowBuilds`（允许 electron 构建、禁用 Squirrel 专用的 electron-winstaller 构建）；`deploy/frontend.Dockerfile` 补 COPY `desktop/package.json` 并设 `ELECTRON_SKIP_BINARY_DOWNLOAD=1`，主 `ci.yml` 设 `ELECTRON_SKIP_BINARY_DOWNLOAD=1`，避免 Web 镜像与日常 Web CI 额外下载约 100MB Electron 二进制。`docker-compose.yml` 与 `.env.example` 透传 `CLIENT_DOWNLOAD_URL`；`deploy/DEPLOY.md` 补「Windows 桌面客户端」打包发布与镜像配置说明。

## [0.97.0] - 2026-12-24

### Added
- **权限版本号 `perm_version`（多 worker 权限撤销零延迟）**：新增 `sys_user.perm_version` 列与迁移 `k12b3c4d5e6`；角色编辑/删除、角色菜单分配、用户角色分配、菜单编辑/删除自动对相关用户 `perm_version` 自增（此前 `invalidate_perm_cache` 全后端零调用点、仅靠 5 秒 TTL 自然过期且多进程互不清缓存）。权限缓存改为请求内 memo + 本地 `(user_id, perm_version)` 版本化缓存 + Redis 不可变版本快照（key 带数据库实例命名空间防多测试库串权限，Redis 故障 fail-open 回源 DB）。`user.perm_version` 随每请求本就执行的 `db.get(User)` 带出，零额外 SQL，跨 worker 提交后下一请求立即生效。
- **应用可观测性**：新增 `LOG_FORMAT=json` 结构化日志（`JsonLogFormatter` 每行含请求 `traceId`，与审计链 trace_id 对齐）、`SLOW_REQUEST_MS`（默认 1500ms）慢请求 WARNING 日志与统计；新增 `GET /api/v1/metrics/runtime`（需 `admin:setting:list`）返回请求总数、状态类别计数、慢请求、平均/最大耗时、Top 15 慢路由与连接池占用，支持 `?format=prometheus` 文本格式；`docker-compose.yml` 与 `.env.example` 已透传配置。
- **自动化备份恢复演练模块** `app/modules/maintenance/drill.py`：支持 `python -m app.modules.maintenance.drill` 在 backend 生产容器内直接运行（镜像已含 `mysql` 客户端与 `app/`），先 `verify_backup` sha256 预校验，再恢复到随机命名的 `<源库>_drill_<hex>` 隔离临时库，逐表比对 `.meta.json` 行数基线（容差默认千分之一）并检查 `sys_user`/`sys_menu`/`alembic_version` 非空，结束后在 `finally` 自动 DROP 临时库并清理临时凭据文件。支持本机 `mysql` 与宿主机 `--mysql-container` `docker exec -i` 两种模式；`deploy/RESTORE.md` §0.3 与 `DEPLOY.md` 已补操作说明。
- Element Plus 按需组件自动同步零依赖脚本 `frontend/scripts/sync-element-plus.mjs`（`pnpm element:sync` 生成 / `pnpm element:check` 校验），接入前端 `build` 脚本与 CI 前端独立检查步骤，杜绝新增 `el-*` 标签忘同步组件或样式。
- 新增后端测试覆盖 `perm_version` 跨会话/跨 worker 缓存存活下即时撤销与真实 HTTP 角色菜单撤销、运行指标权限与两种格式、JSON 日志 traceId、恢复演练行数比对/标识符校验/凭据不进 argv、慢请求 JSON 日志 traceId 中间件顺序回归等；迁移专项 CI job 加跑 `test_perm_version.py`。

### Security
- 恢复演练数据库密码**不进入任何命令行参数**：本机模式用 `MYSQL_PWD` 环境变量；`docker exec` 容器模式通过 stdin 写入容器内 `umask 077` 的临时 my.cnf（`--defaults-extra-file` 作为 mysql 首个参数），导入完成后 `finally` 删除，单测锁定 argv 不含密码且清理被调用。

### Fixed
- **严重灾备修复**：`backup.py` 在无 `mysqldump` 主机自动降级使用的内置导出 `_builtin_mysql_dump` 此前用 `SELECT *` 把 **GENERATED 生成列**（`approval_instance.running_key`、`task_process.running_key`）写进 INSERT 列清单，MySQL 禁止给生成列显式插值导致恢复必报 **ERROR 3105 整个库恢复失败**，而 sha256 校验仍显示 `ok=true`（由本次真实恢复演练实测暴露）。已改为经 `information_schema` 过滤非生成列导出并改用 `SSCursor` 服务端游标 `fetchmany(500)` 流式读取，同时消除大表 `fetchall()` 全量进内存的 OOM 风险。已在本地对 204 张表完成「内置备份 → 隔离库恢复 → 行数核对 → 自动清理」端到端实测通过。
- 修复 `element-plus.ts` 手工维护清单漏掉模板中实际使用的 4 个组件（`el-button-group`、`el-option-group`、`el-result`、`el-scrollbar`）导致其未注册、对应 EP 样式缺失的问题（如列设置弹窗中的 `<el-scrollbar>` 此前是未注册裸标签，320px 滚动框限制不生效；已浏览器实测恢复为真实 `.el-scrollbar` 组件）。角色页 `<el-option-group>`、文档中心 `<el-button-group>`、货运登记成功页 `<el-result>` 同步恢复正常组件渲染。
- 调整 `observability_middleware` 注册位置使其位于 `trace_middleware` 内层执行（Starlette 装饰器中间件后注册者为外层），避免慢请求日志在 `finally` 中触发时 `reqctx` 已被重置导致 JSON 字段 `traceId` 为空；补回归测试。

### Changed
- 校准 `docs/roadmap-2026-11.md` 与代码实际进度漂移：B7（营收/产能看板）标为已交付，B6（仅数字孪生未做）、B8、B10-6（quality 域不符合/CAPA/内审等已交付）、B10-7（`data_scope` 已于 0.91.0 落地查询过滤）标为部分交付，移除「备份恢复演练不做」的过时说明；修正 `api-contract.md` 备份附件归档「含审计锚点」的错误描述与 `RESTORE.md` 注释中的 `--force` 笔误。

## [0.96.0] - 2026-12-24

### Added
- 列表视图个性化补齐**列顺序自定义**：在既有全站共享的 `ResponsiveTable` → `ColumnSettings` 中新增上移/下移排序按钮（键盘与触屏均可操作），顺序与显隐、列宽一起按用户持久化到服务端偏好，换设备同样生效；调回自然顺序自动清除自定义排序记录。
- `SearchBar`（覆盖 113 个列表页）内置「筛选方案」：可命名保存当前筛选字段组合（同名覆盖、最多 8 个，防服务端 1024 字符上限溢出），点击方案一键恢复并立即触发查询；只快照 SearchBar 字段、不清除外部状态页签等条件，按用户跨设备同步。
- 新增通用未保存离开守卫 `useDirtyGuard`（路由离开确认 + 浏览器刷新/关标签页原生确认 + 基线快照比对 `stableStringify`），接入合同编辑页 `ContractEdit`、报价编辑页 `QuotationEdit` 与往来单位编辑弹窗 `CustomerList`（含 `el-dialog` `before-close`、取消按钮与页签切换守卫；保存成功自动更新基线不误拦跳转）。OA 表单填报与表单设计器已有本地草稿自动恢复机制，不叠加弹窗打扰。
- 补纯逻辑与组件单测：列排序/筛选方案纯函数、列设置兼容解析、`useDirtyGuard` 稳定序列化、`SearchBar` 保存/应用筛选方案组件交互，前端单测增至 236+。

### Changed
- 将 13 个一次性演示造数/时间回填/编码修复脚本从 `backend/scripts/` 迁入 `backend/scripts/oneoff/`，更新脚本内文档路径与 `fix_mojibake.py` 的 `sys.path` 定位。

### Security
- 新增 `scripts/oneoff/oneoff_guard.py` 执行守卫并接入全部 13 个一次性脚本：非交互环境未显式传 `--yes-oneoff` 或 `BIZSYS_ONEOFF_CONFIRM=1` 直接拒绝执行（拦截模块顶层直跑脚本被误跑）；目标库名为疑似生产库或非本机/容器内部主机且未设 `BIZSYS_ONEOFF_ALLOW_REMOTE=1` 硬拒绝；自带 `--apply` dry-run 机制的脚本仅在 `--apply` 写库时要求确认，只读干跑不受阻；自动从 `sys.argv` 摘除 `--yes-oneoff` 避免污染子脚本 argparse。附 `test_oneoff_guard.py` 单测。

### Fixed
- 修复批次 1 E2E「往来单位编辑」在 CI 空种子库（0 条往来单位、无表格行）下超时的问题：改为点击「新增往来单位」打开对话框验证复选框，并顺带验证未保存守卫确认弹窗；新增列排序调整/恢复默认与保存/应用筛选方案的真实浏览器 E2E（本地 8 个 E2E 全绿）。

## [0.95.0] - 2026-12-24

### Added
- 新增 CI 专项任务 `backend-migrations`：在真实 `alembic upgrade head` 迁移库（保留只追加触发器）上运行守卫测试与访客/NDA 套件；pytest 支持 `BIZSYS_TEST_ALEMBIC=1` 模式连接独立 `bizsys_mig_test`，跳过 `create_all` 与 schema 补丁，堵住「测试库无迁移触发器、线上触发器行为未测」的盲区（0.94.4 NDA 撤销 bug 即属此类）。
- 新增迁移库守卫测试 `test_migration_db_guards.py`（校验 `alembic_version`、12 个只追加触发器存在、审计表 UPDATE/DELETE 拦截、NDA 防篡改且纯撤销可执行）。
- Playwright 配置显式 `testMatch` 覆盖 `.e2e.ts`，修复此前 `login.e2e.ts` 与 `approval-smoke.e2e.ts` 因文件名不匹配默认规则而从未在 CI 执行的隐藏问题；两个骨架文件改为真实可运行用例（经 Redis 读图形验证码），并新增往来单位多选复选框、OA 表单设计器选中属性编辑与设计态禁用共 7 个真实浏览器用例（本地全绿）。

### Changed
- 后端覆盖率棘轮 `--cov-fail-under` 默认值由 45% 提升至 83%（实测约 85.8%），防止覆盖率静默回退。
- 前端 `build` 脚本前置 `clean:dist` 显式清理 `dist` 目录并显式配置 `emptyOutDir: true`，根治本地 `dist` 累积数十代旧 hash 文件（实测曾膨胀至 19,174 个文件 / 318MB，清理后一次干净构建仅约 8MB）。
- 导航拼音检索 `pinyin-pro` 改为后台异步预载（`vendor-pinyin` 独立分包），未就绪前先用子串匹配、就绪后自动重算索引；`AppShell` 中的 AI 助手改为浏览器空闲时异步挂载，外壳 chunk 由 376KB（gzip 162KB）降至 69KB（gzip 20KB）。
- Nginx 对 `/index.html`（含 SPA fallback 内部跳转）返回 `Cache-Control: no-cache, must-revalidate` 防止发版后旧 HTML 引用失效 chunk 白屏；对 `/assets/` 带 hash 产物返回 `max-age=365d, immutable` 长缓存；补齐 location 级安全响应头继承。

### Fixed
- 修正原 `test_audit_nda_revoke_trigger.py` 在真实迁移库测试结束后误留触发器被删状态的问题（迁移模式下自动重建恢复原触发器）。

## [0.94.4] - 2026-12-24

### Fixed
- 修复生产/alembic 迁移库上 NDA 撤销接口 `POST /visitor/nda/{nid}/revoke` 恒报 10005 的真实隐患：此前 `nk2b3c4d5e6` 的 `trg_vis_nda_no_update` 禁止一切 UPDATE，而撤销业务需把 `status` 改为 `revoked`（测试库 `create_all` 无触发器故此前未暴露）。新迁移 `j12b3c4d5e6` 将触发器收紧为仅放行 `signed/expired → revoked` 且全部证据列 `<=>` 不变的纯撤销流转，其余 UPDATE 与 DELETE 仍拒绝，并补触发器行为回归测试。

## [0.94.3] - 2026-12-24

### Fixed
- 继续收敛浏览器 Impeccable 实测对比度：顶栏用户头像首字与激活状态页签计数徽标文字改用 `brand-primary-hover`（浅蓝底对比度 4.3→>7:1），使工作台与往来单位列表页低对比告警清零。
- 移动卡片兜底操作区按钮触控热区最小尺寸提升至 32×32px。

## [0.94.2] - 2026-12-24

### Fixed
- 修复移动底部导航错位根因：中心圆钮 `position:absolute` 脱离 grid 流，右侧第 1 个快捷项被挤进中心列并在圆钮下露出「合同管理」文字；补中心占位列后左 2 / 中圆钮 / 右 2 五列归位。
- 修复 `ListTable` 无条件转发 `#cardFooter` 插槽导致 `ResponsiveTable` 中 `$slots.cardFooter` 恒真、角色管理等页面移动端卡片操作按钮兜底永不生效的问题，改为按父级实际提供插槽条件转发。
- 提升两处 Impeccable 低对比边缘值：侧栏激活菜单文字由 `brand-primary` 改 `brand-primary-hover`（浅蓝底上对比度 4.3→>7），工作台审批待办统计大数字改 `semantic-warning-text`（2.8→>6）。
- 登录页 3D 场景未就绪前（首屏前 800ms 与 reduced-motion/省流模式）立即渲染静态网格与流线 SVG，不留空背景。

## [0.94.1] - 2026-12-24

### Fixed
- 修复台账流式导出 `batched_model_dicts` 调用 `enrich` 少传 `db` 参数导致带富化回调的导出（如质检检验单）500 的问题，改为 `enrich(db, chunk)` 并补批量富化契约回归测试。

## [0.94.0] - 2026-12-24

### Changed
- 登录页 Three.js 风洞场景改为异步组件并在首屏稳定 800ms 后加载，`prefers-reduced-motion` 或省流模式下只保留静态渐变与 SVG 背景；包体文档注释同步实测分包数据（入口 ~110KB，组件库独立分包跨版本缓存）。
- i18n `missingWarn` 改为开发开启、生产关闭；pytest 仅过滤 Starlette TestClient httpx 弃用提示并固定 ≥32 字节测试 JWT 密钥（消除弱 HMAC 密钥告警，安全警告不屏蔽）。
- 后端 `scripts/` 全量通过 Ruff 检查（格式化 20 个脚本、修复歧义变量/未用变量/zip strict/延迟绑定与超长行），CI Ruff 范围扩为 `app tests scripts`；清除脚本 print 与 argparse 中的非 GBK 符号（emoji/特殊箭头在 Windows GBK 终端打印崩溃）。
- 同步 CLAUDE.md / docs/AGENTS.md / docs/api-contract.md / frontend/DESIGN.md 与代码口径（迁移 head、compose 默认端口、JWT claims 精简、dataScope 与流程开关真值表、显式 DTO 乐观锁、预警 SQL 下推、BackButton 左置例外、组件相对路径）。

### Fixed
- 公开访客 `/v` 首页去掉页头指向自身的链接与重复出现的「访客预约」角标（子页角标改显当前页标题），消除标题三次重复。
- OA 新申请卡片描述不再展示「企业微信模板移植（模板ID…）」内部迁移说明，空描述回退业务文案并支持两行等高展示；设计器画布标题由「实时预览」改为「设计画布」。
- 侧栏搜索占位符缩短为「搜索页面 / 拼音」（不再误改帮助页关键词占位提示），OA 遗留「暂无上传通道」附件 URL 文案更新为准确描述。

## [0.93.0] - 2026-12-24

### Added
- 为 13 个高频查询列补充数据库索引（用户部门、审批定义、OA 表单标识、访客接待人/客户/区域、发票状态、授权申请人/设备、台账业务与时间等），迁移 `i12b3c4d5e6`。
- 通用表格新增 `ExtraColumnCells` 移动卡片兜底：仅写 `#extraColumns` 未写 `#cardFooter` 的列表在手机端自动渲染行操作按钮（跳过勾选列并阻止点击冒泡）。

### Changed
- 结算任务可选合同与项目全生命周期看板消除逐行 N+1 查询，改为批量映射/分组统计。
- 台账、资产、付款导出改为分批读取 + 流式 XLSX 响应，避免大导出撑爆内存并自动清理临时文件；资产导出存货预警条件与列表 SQL 下推口径完全对齐。
- 登录/验证码/MFA/刷新令牌与敏感二次验证限流在 Redis 异常时改为 fail-closed（拒绝请求），普通业务限流保持 fail-open。
- 生产与开发 Compose 的 Redis 开启 AOF 持久化（`everysec`）并挂载 `redis-data` 卷，降低重启丢键风险。

### Fixed
- MySQL 会话 `time_zone` 默认跟随 Python 进程本地时区偏移（`db_timezone` 显式指定时仍优先），修复 UTC 运行环境/CI 下 `func.now()` 与 `datetime.now()` 相差 8 小时导致 AI 用量趋势按日分桶落空的问题。
- OA 假勤公式时间解析拦截 2 月 31 日、25 时等非法日期 rollover，与后端 `strptime` 一致；前后端公式计算统一拒绝 `inf`/`nan` 非有限数。
- 工作台默认卡片顺序优先展示我的待办与审批，导航图谱去除伪元素尖括号并改用合规字号与紧凑标签；页头桌面端补充面包屑导航。
- 快捷栏增加已打开页签列表入口（可跳转/关闭），移动端隐藏桌面快捷栏；修复页签关闭后当前路由未回退问题。
- 侧边导航激活态改为文字品牌色加深底纹、移除 3px 色条与半透明徽标；补齐 `--bs-color-semantic-warning-text` 令牌与 warning 标签/日历悬停对比度，多个 `<div @click>` 补齐键盘可达性。

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本 2.0.0](https://semver.org/lang/zh-CN/)。

分类含义：`Added` 新增 · `Changed` 变更 · `Deprecated` 废弃 · `Removed` 移除 · `Fixed` 修复 · `Security` 安全。

**每次功能性变动都要在本文件顶部追加一条版本条目**（与代码同一次提交），分类按上表选择；系统内的「系统管理 → 变更日志」页面（`/admin/changelog`）直接渲染本文件。

---

## [0.92.1] - 2026-12-24

> 审查整改回归热修（远端 CI 实测发现）。

### Fixed

- 页签计数与列表数据范围口径统一：为 `SCOPED_TABLES` 各业务计数端点接入与列表相同的 `scope_extra_where`，修复具有 `data_scope=dept` 的角色（如 `sim_engineer`）列表与 `/tasks/counts` 不一致的问题。
- 移除 `version_id_col` 全局 ORM 自动版本号（WBS 进度重算回写项目行时会触发非业务编辑的版本自增，导致陈旧表单误判），回归原有显式 `version` 校验语义；补齐往来单位 `version` 出参与更新自增，使客户端乐观锁链路闭合。

## [0.92.0] - 2026-12-24

> 全面审查整改（第三批）：移动端审批/列表阻断修复、生产初始密码安全、乐观锁、时钟统一、并发竞态与测试门禁补齐。

### Security

- **生产初始 admin 密码防默认口令**：`ENV=prod` 首次创建 admin 不再硬编码 `Admin@123456`（优先读取强 `ADMIN_INITIAL_PASSWORD`，
  缺失或过弱时生成随机密码并仅打印一次）；compose 透传该变量。

### Fixed

- **移动端壳层 z-index 与弹层冲突（P1）**：`MobileDock`（2100→1000）、`related-fab`（2049→990）、`ctx-fab`（2050→980）
  全部降到 Element Plus 弹层遮罩之下；审批抽屉的 `ApprovalActionbar` 已移入 `el-drawer #footer` 独立吸底，不再排在长快照后被遮挡。
- **移动端列表版面挤压（P1）**：`.bs-page-header` 窄屏换行、标题单行省略、按钮组允许折行（消除标题竖排单字与按钮溢出屏幕）；
  `SearchBar` 窄屏默认折叠为关键词行（可展开更多筛选），控件窄屏 100% 宽；`ResponsiveTable` 卡片列表设置高度下限，分页条改为右侧为 `related-fab` 让位。
- **乐观锁落地**：采用显式 DTO 版本比对（与原有手工 `version += 1` 语义一致，避免 ORM 自动版本号被派生缓存回写误触发），
  `StaleDataError` 预留统一返回 `10003`（HTTP 409）；台账 `LedgerPage` 恢复发送 `version`（在「无改动」判断后附加），
  `update_row` 与往来单位编辑支持版本冲突拒绝（往来单位 `_out` 补齐 `version` 且更新自增），`crud.apply_values` 忽略 `version`/`id` 防覆盖。
- **MySQL 会话时区统一（P1）**：连接事件对所有新建 PyMySQL 连接 `SET time_zone`（默认 `+08:00`，`DB_TIMEZONE` 可配且正则白名单校验），
  消除 `server_default=func.now()` 与 Python `datetime.now()` 相差 8 小时导致同屏发起时间不一致。
- **前端并发竞态与删除预演安全（P1）**：`useListPage` 请求序号只采纳最新响应且瞬时失败保留旧数据；`withDryRun` 串行队列消除并发预演提前复位标志导致真删；
  `useDangerDelete` 预演失败 fail-closed 禁用确认、请求序号防串单并取消失效；`v-permission` 改为可恢复 display 显隐并内部 watch 权限集。
- **客户主数据版本并发保护**：`CustomerIn` 支持 `version` 并在编辑时校验，前端编辑表单携带版本号。

### Added

- **组件测试与 E2E 门禁**：新增 `@vue/test-utils` 组件测试（`SearchBar` 移动折叠、`useListPage` 竞态、`v-permission` 异步恢复）与
  Vitest `src/**/*.test.ts` 范围收口；新增 Playwright 配置与真实全栈冒烟用例（本地 Edge 默认 Vite 实测 2/2 通过）；
  CI `e2e` job 取消 `if: false`，补齐可入库 `deploy/ci.env.example`、迁移/种子、健康等待、产物上传与清理，接入真实全栈 Playwright 门禁。

## [0.91.0] - 2026-12-24

> 全面审查整改（第二批）：角色数据范围真实执行、OA 字段隐藏跨出口一致、流程开关与直通统一口径。

### Security

- **角色数据范围 `dataScope` 真实生效**：此前 `sys_role.data_scope` 仅保存不执行。现在 `all`（默认）保持原行为，
  显式配置 `self` / `dept` 的角色在往来单位、合同、任务、结算/回款、报价、采购、项目、工时等业务列表与
  客户/合同详情接口按范围过滤（多角色取最宽，未设部门按本人兜底）；修复单角色范围计算初始化错误。
- **OA 字段 `hidden` 跨出口泄露修复**：通用审批详情 `/approval/instances/{id}` 的原始快照与抽屉「业务快照」
  此前绕过节点字段权限原样下发隐藏字段。现在 OA 详情与通用审批快照共用同一掩码服务（含明细表 `tableKey.colKey`
  子列），非当前待办人按全流 hidden 并集收敛，审批完成后也不复泄露；抽屉移除 OA 原始 JSON 快照区块并改用
  已掩码表单渲染；节点改单支持明细子列合并且不允许越权写非 editable 字段。
- **审批结果回写安全**：合同详情补充横向数据范围校验；通用审批快照按当前查看人掩码。

### Fixed

- **流程开关与直通单一真值表**：`registry.decide_submission` / `apply_pass_through` 统一各单据提交判定——
  开关开启且有启用定义必须走审批引擎并禁止人工直通；开关开启无定义时按 `pass_through` 显式声明直通或阻断
  （回款、到货验收等资金/库存单据改为不允许缺定义直通，人工后门同步阻断）；开关关闭统一走直通不再报 70006。
  设置面板新增 `flowMode` / `passThrough` 真实模式标签（不再把 `managed=false` 误标为人工直通、OA 不再显示随机单个流程名），
  保存栏吸底并支持未保存离开提醒，状态码中文化、开关键不再断词。
- **OA「不绑定（提交直通）」修复**：此前未绑定流程的 OA 表单会因 `require_manual('oa')` 匹配到任意已启用 OA 流程而报 70005
  无法提交。现在显式不绑定或关闭 OA 审批总开关时均正常直通提交。
- **企微移植 6 项种子复核收口**：2 个区间条件（`1000-10000`、`10w-100w`）经核对重建精确不再告警；3 个模板的 4 个孤儿权限键
  经核实均为无明细表模板中已被删除的旧控件残留权限（非明细列），改为说明性统计不计入复核告警；唯一真缺阈值的
  「通用审批单」（`预算金额 op2 undefined`）不再猜测 `>0` 路由，落为 `draft` 并停用其流程定义，待管理员补阈值后发布。

## [0.90.0] - 2026-12-24

> 全面审查整改（第一批）：恢复 CI 与迁移门禁、JWT 去权限膨胀。

### Fixed

- **CI 工作流 YAML 语法错误（自 0.52.0 起 CI 0 个 job 运行）**：修复红线检查脚本中跨行单引号字符串
  `printf '%s
' "$TRACKED"` 导致的 YAML 解析失败；Ruff 清理未使用导入；修正 Windows GBK 终端下
  迁移/排序规则检查脚本打印 emoji 抛 `UnicodeEncodeError` 的问题。
- **迁移与模型漂移（`alembic check` 长期失败）**：模型显式 `nullable` 与迁移库终态对齐（子类继承列显式覆盖），
  新增迁移 `h12b3c4d5e6` 将 6 个早期手写迁移误加的 `ON DELETE CASCADE` 外键对齐回模型 RESTRICT 口径，
  `alembic/env.py` 通过官方 `autogenerate_plugins` 排除纯注释文案比较（结构与约束仍严格比对）。
  全新空库 `alembic upgrade head` + `alembic check` 通过。
- **JWT 内嵌全量权限码导致请求头膨胀（P1）**：`create_access_token` 不再把 `perms` / `roles` 塞进 access token
  （超管 token 从 25,184 字符缩回约 300 字符，消除标准 Vite 代理下 `/auth/me` HTTP 431 登录死循环与生产网关 32KB 缓冲风险）；
  服务端权限校验与 `/auth/me` 本就实时查库，前端权限来源不变。

## [0.89.0] - 2026-12-21

> 选人下拉统一优化（会话内反馈：叉车作业申请「叉车司机」下拉出现董事长）——
> 全站人员选择不再拉「前 N 个账号」罗列全员，改为远程搜索 + 可按角色/部门限定范围。
> 纯前端组件 + `GET /admin/users/options` 扩展（无迁移、无新表）。
> 【提交源：会话内反馈（选人下拉优化）】

### Added

- **统一选人组件 `components/form/UserSelect.vue`**：搜索优先（未设范围时打开下拉不罗列全员，
  输入姓名 / 账号 / 部门后才检索）+ 范围筛选（`role` 角色 code / `deptId` 部门）+ 已选值按
  `ids=` 回显（含已停用账号）+ 选项右侧显示「账号 · 部门」消歧；`@change` 带选中项 label。
- **`GET /admin/users/options` 扩展**：`q` 增加部门名匹配并按「姓名精确 → 姓名前缀 →
  账号精确 → 账号前缀 → 包含」排序；新增 `role` / `dept_id` 范围过滤与 `ids` 批量回显
  （回显不过滤启停状态）；出参新增 `deptName`。
- **OA 表单 `user` / `contact` 控件改为搜索式选人**，表单设计器新增「限定角色 / 限定部门」
  字段属性（`props.userRole` / `props.userDeptId`）——「叉车司机」这类字段可收窄到岗位角色 / 部门。

### Changed

- **全站选人下拉统一切到 `UserSelect`**：合同经办人、项目 / WBS 负责人、结算客户确认接收人、
  反馈指派、API Key 归属人、审批转办 / 加签、部门负责人、岗位 A/B 角、人事代理人、
  OA 表单可见范围、OA 流程设计器（节点选人 / 邮件收件人 / 空处理人转交）、OA 管理转办、
  部门成员。
- `RemoteSelect` 新增 `requireQuery` 属性：台账 `person` 引用下拉打开不再拉前 30 个账号。

### Fixed

- **选人下拉只加载前 20 / 100 / 200 个用户**（`userOptions()` 默认 limit 20、`listUsers` 固定
  页大小）：既会漏掉排在后面的用户，也会把与场景无关的人（如董事长）列进候选；同时修复
  已选值通过 `search('')` 猜标签、超出一页时回显成数字 id 的问题。

---

## [0.88.1] - 2026-12-21

> 巡检发现的访客域 / 门岗链路缺陷修复（0.85~0.87 公司访客逻辑收尾）+ 前端 lint 基线恢复。
> 纯修复批次（无迁移、无新表）。
> 【提交源：会话内巡检反馈】

### Fixed

- **VIP 通行卡不填有效期无法新建**：`visitor/schemas.py::VipPassIn` 的 `valid_from/valid_to`
  改用 `OptionalDatetime`（空串宽容解析为 None），前端日期控件清空后回传 `""` 不再 422。
- **VIP 通行卡编辑清空已存证件号**：`VipPassIn.id_type / id_no` 改为合并语义（未传 = 保持原值），
  编辑弹窗补「证件类型 / 证件号」输入，已登记证件号只做提示（留空不修改，绝不拿掩码回写）。
- **VIP 实体卡号重复**：新建 / 编辑校验非空 `card_no` 唯一（重复 98008），避免门岗核验命中任意一张卡。
- **VIP「有效」页签与计数含已过期卡**：`status=active` 列表与 `counts.active` 扣除读时过期，
  与 `expired` 互斥（计数不再重叠）。
- **门岗留存不登记证件就能接车**：货运 `deposit` 要求 `docDeposited=true` 时必须已有证件类型 +
  号码；前端只提交变化的字段，后端幂等（值未变不重写留存时间、不重复追加审计日志）。
- **货运门岗审计日志时间差 8 小时**：`vis_freight` 的 `deposit / zone_enter / zone_leave`
  留痕显式写 `happened_at`（应用本地时钟），不再落 DB `server_default`。
- **签离后寄存状态无法解除**：门岗手续允许 `left / overdue` 状态补记证件 / 手机取回
  （寄存仍要求 `approved / visiting`）；签离不清寄存标志，留下「未取走」痕迹可补录。
- **门岗看板计数受 500 条明细上限影响**：计数改为 SQL 聚合（在 status 过滤与 limit 之前统计）。
- **门岗看板窄屏缺「门岗手续」按钮**：移动端 `#cardFooter` 补齐（与桌面行操作一致）。
- **前端 `pnpm lint` 失败**：`FreightList.vue` / `VipPassList.vue` 的 `Record<string, any>`
  改为 `Record<string, unknown>`（CI 前端 job 恢复绿）。
- **货运内网代录缺接收人部门输入**：补 `receiverDept` 表单项（重名接收人可消歧），
  联系电话标必填（后端强制 11 位手机号）。
- **货运对外查询丢失令牌 /「最近登记」死代码**：查询成功后记住令牌（`bs.freightTokens`），
  查询页展示本机最近登记并可直接打开。
- **公开货运取消无速率限制**：补 `limit_by_ip("freight_cancel", 10, 60)`（与访客取消同口径）。
- **回收站资源文案缺两项**：`admin.json::recycle.resource` 补 `VipPass` / `Freight`（中英）。
- **种子流程生产环境绑定演示账号**：非 dev 环境（`ENV=prod`）种子固定人节点不落演示账号
  （manager1 / leader1），按组织岗位 / 超管兜底；多固定人会签节点缺账号时首次种子不再丢节点。

---

## [0.88.0] - 2026-12-21

> **导航调整：侧栏「我的常用」改为「功能导航」** —— 点击后以系统管理 mega menu 同款方式
> 平铺展示除系统管理外的全部导航。纯前端改动（无迁移、无后端接口变更）。
> 【提交源：会话内反馈（导航调整）】

### Changed

- 新增共享组件 `layout/FuncNavPanel.vue`：每业务分区一列、二级目录作列内分组小标题、
  当前路由所在分区标题主色（与 0.74.0 系统管理 mega menu 同款式）；数据完全同源
  （`useNavZones.zones` + `collectLeaves`，已按权限过滤）。
- 侧栏展开态顶部收藏列表段 → 「功能导航」按钮（`bottom-start` 浮层）；折叠态图标轨星标按钮 →
  功能导航按钮（`right-start`）；移动抽屉首段同替换。均接 `usePopoverA11y`
  （方向键 / Esc / 焦点归还，`popper-class="nav-funcnav-pop"`）。
- **收藏夹数据本身保留**：`useShortcuts` / `prefs.navShortcuts` / 角色预设播种 / 菜单项 hover 星标 /
  标签栏 `ShortcutBar` 不变；`bs.navFavCollapsed` 不再使用。
- i18n `common.nav.funcNav`（中英）；guide.md「功能导航与收藏夹」小节同步；CLAUDE.md 记载。

---

## [0.87.1] - 2026-12-21

> 修复全局助手降级路由候选菜单截断导致的导航命中失效 + 同步访客新菜单导航断言。

### Fixed

- **AI 全局助手无 AI 降级路由丢失靠后菜单**：`_candidates` 固定只取前 80 个权限菜单，0.85~0.87 新增访客菜单后菜单总数增至 146 个，`/hr/timesheets`（工时填报）落到第 105 位被截断 → 菜单关键词命中失效、错误降级为知识库检索（`test_ai4::test_assistant_fallback_without_ai` 失败）。现在候选全量用于确定性降级路由（含 AI 不可用回退），仅提示词候选保留 80 条上限。
- **`test_batch_e_nav.py`**：同步 0.86.0/0.87.0 新增的 `VipPasses`、`FreightRegisters` 访客菜单到 `VisitorSafety` 子项断言。

---

## [0.87.0] - 2026-12-20

> **访客管理逻辑三期 · 货运车辆登记**（公司场景 4，双墩路大门：发货人 H5 登记 → 司机证件/手机
> 门卫留存（车辆不得直接入园）→ 收货人带车入园 → 离场）。【提交源：会话内反馈（公司访客管理逻辑）】

### Added

- 新表 `vis_freight`（迁移 `g12b3c4d5e6`）：发货单位/联系人/电话、运输物品、接收人（内部账号解析）、
  货车车牌、司机、留存证件（三选一 + 证号 AES-GCM 密文域 `vis-freight-docno`）/手机、状态机
  `registered → escorted → left`（registered 可 cancelled）；**接车前置闸门**：证件与手机都已留存。
- 内网端点：列表/计数/代录/门岗留存/接车/离场/取消/删除（门岗动作复用 `visitor:visit:checkin`；
  `visitor:freight:{list,create,edit,delete}` 入 `VISITOR_PERMS`）；留存/接车/离场事件写只追加审计日志。
- 对外免登录（`/public/freight`）：登记（限流 IP 5 + 手机号 3）/ 单号+手机号换令牌（防枚举）/
  令牌查状态（白名单出参）/ 自助取消；登记成功通知接收人「货运车辆待接车」。
- 前端：内网 `visitor/FreightList`（菜单 `menu.freightRegisters`，首列入口 + 右侧抽屉 + 状态页签）；
  对外 H5 `/v/freight` + `/v/freight/my`（入口在 `/v` 首页，令牌本机 `bs.freightTokens`）。
- 编号规则 `freight`（HY）登记 `NUMBER_RULES` + `NUMBER_BIZ_LABELS`；表登记 `_PURGE_TABLES`；
  `Van` 图标登记 `icons.ts`；测试 `test_visitor_freight.py` 5 用例。

### Changed

- 文档同步：`docs/api-contract.md`（货运章节）/ `CLAUDE.md` / `guide.md`（货运车辆小节）。

## [0.86.0] - 2026-12-20

> **访客管理逻辑二期 · VIP 通行卡**（公司场景 3：办公室发放一定期限的权限卡、客户自持；
> 车辆进员工停车场、人员直接进园区及可进入区域）。【提交源：会话内反馈（公司访客管理逻辑）】

### Added

- 新表 `vis_vip_pass`（迁移 `f12b3c4d5e6`）：持有人 / 卡号 / 持有方式（自持/门卫保管）/ 车牌 /
  可进入区域 / 有效期（可跨月）；证件号 AES-GCM 密文（域 `vis-vip-idno`）；**过期是读时状态**
  （库里只有 active/suspended/revoked）。
- 端点：列表（`status=expired` 读时视图）/ 计数 / 发放（VP 取号）/ 编辑（编号不可改）/
  停用作废（**作废不可逆**）/ 删除（回收站）/ **门岗核验**（复用 `visitor:visit:checkin`，
  核验事件写只追加审计日志，黑名单命中高级别预警）。
- 前端 `visitor/VipPassList`（菜单 `menu.vipPasses`，权限 `visitor:vip:{list,create,edit,delete}` 入
  `VISITOR_PERMS`）：首列入口 + 右侧抽屉 + 状态页签计数 + 发放/编辑表单 + 门岗核验弹窗。
- 编号规则 `visitor_vip`（VP）登记 `NUMBER_RULES` + `NUMBER_BIZ_LABELS`；表登记 `_PURGE_TABLES`。
- 测试 `test_visitor_vip.py` 7 用例。

### Fixed

- `status=expired` 列表恒空集：`apply_list_filters` 内建「status 单独放行」会叠加 `status=='expired'`
  等值条件（库里无该值）—— 用 `_StatusStripParams` 对过滤器隐藏 status、由路由自行下推读时条件。

### Changed

- 文档同步：`docs/api-contract.md`（VIP 章节）/ `CLAUDE.md` / `guide.md`（VIP 客户小节）。

## [0.85.0] - 2026-12-20

> **访客管理逻辑一期 · 门岗流程数字化**（公司访客到访管理落地：不开车 / 开车访客现场手续 +
> 预约人资格按角色）。不新增权限码 / 菜单 / i18n 命名空间。【提交源：会话内反馈（公司访客管理逻辑）】

### Added

- **门岗手续** `POST /visitor/visits/{vid}/frontdesk`（复用 `visitor:visit:checkin`）：身份证留存/取回、
  手机保密套寄存/取回、访客卡发放（登记卡号）/回收；状态存 `vis_visit` 新 7 列，事件留痕写 `vis_access_log`
  （deposit / card_issue / card_return，只追加）。未回收前再发卡拒绝；签离时卡未归还 → 低级别预警。
- **扫码签到** `POST /visitor/guard/scan-checkin`：扫访客出示的凭证二维码（短链载荷解析 `code=`，
  兼容裸凭证码）→ 与手动签到完全一致的四道校验；门岗看板顶部扫码条（扫码枪回车触发）。
- **签入即通知预约人**：签到成功发「访客已到提醒」站内通知（下楼接待）。
- **预约人资格按角色**：`sys_role.visit_book_scope`（all / no_vehicle / none，多角色取最严，无角色回落 all）；
  对外 H5 / 门户 / 内网三个建单入口统一校验 → 98019；角色管理页新增「访客预约资格」维护。
- 迁移 `e12b3c4d5e6_visitor_frontdesk.py`；错误码 98019 双侧登记；测试 `test_visitor_frontdesk.py` 7 用例。

### Changed

- `_out_visit` 与门岗看板出参补手续字段；GuardBoard 手续状态列 + 手续弹窗 + 详情抽屉；VisitList 详情抽屉补手续信息。
- 文档同步：`docs/api-contract.md`（门岗流程章节）/ `CLAUDE.md` / `guide.md`（门岗现场流程）。

## [0.84.0] - 2026-12-20

> **导航调整：模型中心分区上移到第二位（业务中心下方）**。仅调整分区顺序，
> 菜单 name / path / 权限码 / 子项全部未动，角色授权与深链零影响。
> 【提交源：会话内反馈（导航板块调整）】

### Changed

- `MENU_TREE` 顶层顺序：模型中心从第六位（访客与安全之后）上移到业务中心下方；
  存量库跑 `scripts/migrate_nav_zones.py` 归一 sort（幂等）。新默认区序：
  业务中心 → 模型中心 → 库存与资产 → 经营与协同 → 流程与人事 → 访客与安全。
- 个人自定义过「导航排序」（prefs.navOrder）的用户保持个人顺序不变；
  开发库无 navOrder 偏好，全员直接生效。
- `test_batch_e_nav.py::TOP_NAMES` 同步新顺序；CLAUDE.md 导航分区图 / guide.md 导航说明同步。

## [0.83.0] - 2026-12-20

> **列表查看统一 · 台账关联 resolver 第五批（数模关联）**：CAM 刀路与扫描比对
> 关联「所属数模资产」（`asset_id` 资产码软引用，深链到最新版本行）。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- `das_cam_toolpath` / `das_scan_check` resolver（→所属数模，`_resolve_source_asset_group`
  公共助手；`das_asset_file` 无 is_latest 列，按 id 倒序取最新版本 —— revision_no 是字符串，
  R10 会排错序，不用它排）；CamToolpathList / ScanCheckList 接线 `related-kind`。
- i18n `common.ledger.relGroup_assetFiles`（中英）；测试增数模链路用例（共 9 用例）。

### Changed

- `docs/api-contract.md` / `CLAUDE.md` / `DESIGN.md` 关联机制记载更新（已登记 16 类）。

## [0.82.0] - 2026-12-20

> **列表查看统一 · 计量五页补齐「首列即入口」+ 关联记录机制第四批（计量）**。
> 计量器具 / 计划 / 证书 / CRM 批次 / 检测任务五个自定义列表页此前只有编辑弹窗、
> 没有查看入口 —— 本期经共享 `RowDetailDrawer` 补齐，器具页关联区陈列证书/计划/豁免/
> 核查/不确定度五组。【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- **共享组件**：`RelatedRecords.vue`（关联记录区，从 LedgerPage 抽出，LedgerPage 同步改用）
  + `RowDetailDrawer.vue`（通用行详情抽屉：基本信息按页面列定义生成、status 列走 StatusTag、
  关联区走通用端点；行数据即列表行，不需要后端详情端点）。
- **第四批 resolver（计量 4 类）**：`ast_metrology_instrument`（证书/计划/豁免/期间核查/
  不确定度五组，均 `instrument_id` 软引用）、`ast_calibration_plan` / `ast_calibration_cert`
  （→所属器具）、`ast_crm_batch`（→领用记录）。
- 计量五页接线：首列（器具编号/计划号/证书号/批次号/任务号）改链接 → `RowDetailDrawer`；
  器具/计划/证书/CRM 四页带 `relatedKind`（检测任务暂无 resolver，关联区自动不渲染）。
- i18n `common.ledger.relGroup_{certs,plans,exemptions,checks,uncertainty,instruments,issues}`（中英）。
- 测试：`test_ledger_related.py` 增计量器具五组 + 计划反向 + CRM 领用用例（共 8 用例）。

### Changed

- `LedgerPage` 关联区渲染抽到 `RelatedRecords`（行为不变；跳转时经 `goto` 事件关抽屉）。
- `docs/api-contract.md` / `CLAUDE.md` / `DESIGN.md` 关联机制记载更新（已登记 14 类）。

## [0.81.0] - 2026-12-19

> **列表查看统一 · 台账关联 resolver 第三批（EHS）**：能耗记录 → 用能设备。
> 设备分组解析器抽为公共助手（保养工单 / 能耗记录共用）。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- `ehs_energy_record` resolver（能耗记录 → 用能设备，`equipment_no` 软引用）+
  `EnergyRecordList` 接线 `related-kind`；测试覆盖保养工单与能耗记录两条链路。

### Changed

- `resolve_maint_order` 重构为共用 `_resolve_equipment_group` 助手（DRY）。
- `docs/api-contract.md` / `CLAUDE.md` / `DESIGN.md` 关联机制记载更新（已登记 10 类）。

## [0.80.0] - 2026-12-19

> **列表查看统一 · 台账关联 resolver 第二批（质量 / 资产运维）**：0.78.0 的通用机制上
> 再登记 6 类台账的关联记录解析器，6 个台账页接线 `relatedKind`。全部基于真实软引用关系
> （写入时校验的编码/id 引用），未登记的台账页行为不变。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- **6 个 resolver**（`modelcenter/related.py`，`wiring.install()` 显式登记）：
  - `qms_capa` ↔ `qms_nonconformity`：**CAPA ↔ NCR 双向**（`ncr_no` 软引用，深链回对方台账 `?id=`）；
  - `qms_inspection`：关联任务（`task_id`）+ 关联报告（`report_id`，报告页无深链故只回显）；
  - `ast_maint_order`：维保设备（`equipment_no` 软引用，设备页为自定义抽屉故只回显）；
  - `ast_turntable_job` ↔ `ast_plate_log`：**转台作业 ↔ 平台台账双向**（`plate_no` 软引用，双向深链）。
- 页面接线：CapaList / NonconformityList / InspectionList / MaintOrderList / TurntableJobList /
  PlateLogList 各加 `related-kind`。
- i18n `common.ledger.relGroup_{ncrs,capas,reports,equipment,plates,jobs}`（中英）。
- 测试：`test_ledger_related.py` 增 CAPA↔NCR 与 转台↔平台 双向链用例（种子带 uuid 后缀、用完即删）。

### Changed

- `docs/api-contract.md` / `CLAUDE.md` / `DESIGN.md` 的关联机制记载更新为已登记 9 类。

## [0.79.0] - 2026-12-19

> **列表查看统一 · 后续改造①：访客登记抽屉补关联 Tab**（上一轮遗留的最后一块业务抽屉）。
> 详情端点补齐四组关联数据，抽屉从「基本信息 + 两个内联区块」升级为 **7 Tab 陈列**
> （对齐往来单位抽屉范式）。【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- **后端**：`GET /visitor/visits/{vid}` 详情新增四组关联数据 —— `ndas`（NDA 签署）/
  `credentials`（通行凭证，**不下发 `code` 载荷**，只出编号 —— 与列表出参同口径）/
  `accessLogs`（通行记录，只追加合规表取最近 20 条）/ `alerts`（预警，含 `alertTypeText`）。
- **前端**：`VisitList` 详情抽屉改 **7 Tab**（基本信息 / 审批记录 / 样品交接 / NDA /
  通行凭证 / 通行记录 / 预警），Tab 带计数徽标、空组显示空态；抽屉加宽 md → lg；
  通行事件类型复用合规审计页的 `visitor.audit.event<Camel>` 键。
- i18n `visitor.visit.basicInfo` / `visitor.audit.accessRecords`（中英）。
- 测试：`test_b3_visitor.py::test_visit_detail_related_groups`（业务流程产生凭证与通行
  记录 + 种子 NDA/预警；断言凭证 `code` 不出参）。

### Changed

- `docs/api-contract.md` 访客详情出参、`DESIGN.md` 列表查看范式「现状」（访客登记达标）。

## [0.78.0] - 2026-12-19

> **列表查看统一 · 后续改造④：台账关联记录通用机制（第一批）**。台账九件套的详情抽屉
> 此前只有表单与流转，没有「本数据的所有相关内容」。本期建立**通用机制**：各域登记
> resolver，`LedgerPage` 详情态自动渲染「关联记录」区；未登记的台账页行为不变。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- **后端**：`modelcenter/related.py` 注册表（`register_related(kind, perm, resolver)`，幂等）+
  通用端点 `GET /modelcenter/related?kind=&id=`（按登记校验权限，超管绕过；未登记 kind →
  `registered=false`；resolver 失败降级为空，不拖垮主详情）。`wiring.install()` 显式装配首批：
  - `das_asset_file`：版本链（同资产码其它版本）+ 关联刀路 + 扫描比对（深链回台账页 `?id=`）；
  - `mes_work_order` / `mes_change_request`：关联任务（0.62.0 软引用 `task_id`）。
- **前端**：`LedgerPage` 新增 `relatedKind` prop —— 详情态拉取并渲染「关联记录」区
  （分组标题 `common.ledger.relGroup_<key>` + 计数 + 状态标签 + 深链跳转）；
  `components/ledger/related.ts` 客户端（静默降级）。首批接线：数模资产 / 工单 / 工程变更三页。
- i18n `common.ledger.related` + 4 个分组键（中英）；`tests/test_ledger_related.py` 4 用例
  （未登记 / 行不存在降级 / 数模三组 + 深链 / 未登录）。

### Changed

- `docs/api-contract.md` 模型中心端点表补 `/related`；`CLAUDE.md` 0.39.0 章节补机制记载；
  `DESIGN.md` 列表查看范式「现状」更新。
- **后续批次**：质量 / EHS / 资产运维 / 计量等台账域按域登记 resolver（机制已就位，
  登记即生效，前端零改动）。

## [0.77.0] - 2026-12-19

> **列表查看统一 · 后续改造③：采购 / 验收 / 样件抽屉补关联 Tab**。
> 五个列表页的详情抽屉此前把相关内容 Inline 平铺（区块标题 + 表格），现统一为
> Tab 陈列（带计数徽标），与往来单位抽屉同一范式。数据均随详情一次下发，无后端改动。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Changed

- **`PurchaseRequestList`**：基本信息 / 明细（计数）/ 关联合同（含「生成合同」动作）/ 时间线（计数）四 Tab。
- **`PurchaseContractList`**：基本信息 / 关联申请 / 出入库单（计数）/ 时间线（计数）四 Tab。
- **`StockOrderList`**：基本信息 / 明细（计数）两 Tab。
- **`ReceiptList`**（到货验收）：基本信息 / 明细（计数）两 Tab。
- **`PrototypeList`**（样车样件）：基本信息 / 借出记录（计数）/ 流转轨迹（计数，跨域只读
  `prototypeMovements`）三 Tab。
- 五个抽屉打开时均重置到「基本信息」Tab。
- i18n：`procurement.{request,contract,stock}.basicInfo` + `asset.{prototype,receipt}.basicInfo`（中英）。
- `DESIGN.md` 列表查看范式「现状」更新（五页达标；访客登记待补——NDA/通行记录/凭证
  需先补按访客单聚合的后端端点）。

## [0.76.0] - 2026-12-19

> **列表查看统一 · 后续改造②：设备 / 结算单 / 报告详情抽屉补关联 Tab**。
> 三个抽屉此前把相关内容 Inline 平铺（区块标题 + 表格），现统一为 Tab 陈列
> （带计数徽标），与往来单位抽屉同一范式。数据均随详情一次下发，无后端改动。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Changed

- **`EquipmentDetailDrawer`**：基本信息 / 能耗记录（计数）/ 未关闭预警（计数）三 Tab。
- **`SettlementDetailDrawer`**：基本信息（含客户确认操作与记录）/ 金额调整留痕（无记录不渲染该 Tab，
  与原条件区块行为一致）/ 发票记录 / 到账记录 / 签批时间线 五 Tab；打开时重置到基本信息。
- **`ReportDetailDrawer`**：基本信息 / 签批时间线（计数）两 Tab；AI 摘要与辅助操作条保持在 Tab 之上
  （报告级动作）；打开时重置到基本信息。
- i18n：`asset.equipment.detail.basicInfo` / `report.report.basicInfo`（中英）。
- `DESIGN.md` 列表查看范式「现状」更新（设备/结算/报告达标）。

## [0.75.0] - 2026-12-19

> **列表查看统一 · 后续改造①：开票申请 / 到账信息补齐条目查看**（此前是真缺口：
> 无详情端点、无查看入口）。按 0.73.0 固化的范式落地：首列即入口 + 右侧抽屉 + 关联 Tab。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Added

- **后端详情端点**（查看权限 = 列表权限，不另设权限点）：
  - `GET /finance/invoices/{id}` → 列表行字段 + `settlement` 摘要
    （`_settlement_brief`：单号/状态/金额/客户/任务/合同）；结算单软删时 `settlement=null`
    （发票仍可见，证据链不因上游删除而断）。
  - `GET /finance/payments/{id}` → 列表行字段 + `customerName`/`taskNo`（结算单冗余）+ `settlement` 摘要。
  - ⚠️ 路径参数路由声明在全部静态路径之后（`/payments/export` 曾被 `{pid}` 吞掉，测试抓到）。
- **前端详情抽屉**：`InvoiceDetailDrawer` / `PaymentDetailDrawer`（drawer-md，两 Tab：
  基本信息 + 关联结算单；结算 Tab 可一键打开既有 `SettlementDetailDrawer`）。
- i18n `finance.detail.*`（基本信息/关联结算单/打开结算单详情/结算单不存在）+
  `finance.invoice.detail` / `finance.payment.detail` / `finance.payment.createTime`（中英）。

### Changed

- `InvoiceList` / `PaymentList` 首列（发票号 / 到账记录号）改为链接 → 打开详情抽屉。
- `docs/api-contract.md` 财务章节补两个详情端点；`test_finance_flow.py` 补详情断言（含 404）。

## [0.74.0] - 2026-12-19

> **系统管理 mega menu**：侧边栏左下角「系统管理」弹层从手风琴（一次只展开一组）改为
> **mega menu** —— 分组平铺成列、全部条目一屏铺开的大型菜单。
> 【提交源：会话内反馈（系统管理改 mega menu）】

### Changed

- **`SideNav.vue` 系统管理弹层**：手风琴 → mega menu。`grid auto-fit minmax(172px, 1fr)`
  多列平铺（4 组 ≈ 820px 宽，宽度按分组数自适应 ≈ 每组 205px）；分组标题弱色、
  **当前路由所在分组标题显主色**；条目样式沿用 `panel-item`（悬停/激活态不变）；
  `max-height: 68vh` 内部滚动。移除手风琴状态（`sysOpenGroupId` / `toggleSystemGroup` /
  打开时自动展开 watch）。`usePopoverA11y`（Esc / 方向键循环 / 焦点归还）与
  折叠态 `right-start` 弹出均保持不变；移动端抽屉渲染不受影响。
- `CLAUDE.md` / `docs/AGENTS.md` 导航条目同步 mega menu 描述。

## [0.73.0] - 2026-12-19

> **全站列表查看统一（第一期）**：台账九件套 `LedgerPage` 的居中弹窗改为**右侧抽屉** ——
> 35 个台账页（模型中心 / MES / 质量 / EHS / 资产运维 / 计量 / 盘点）的条目查看形式
> 与全站统一（参照往来单位抽屉）。同时把「首列即入口 + 右侧抽屉 + 关联 Tab」固化为
> **新增功能的基本要求**（DESIGN.md / CLAUDE.md / AGENTS.md 三处登记）。
> 【提交源：会话内反馈（全站列表 view 统一风格）】

### Changed

- **`LedgerPage.vue`**：`el-dialog`（居中，`--bs-layout-dialog-lg`）→ `el-drawer`
  （右侧弹出，`--bs-layout-drawer-lg`，`destroy-on-close`）。表单 / 校验 / 流转
  （TransitionBar）/ 提交审批 / DangerZone 页脚行为不变；窄屏经 `mobile.css` 自动近全屏。

### Added

- **设计原则固化**：`frontend/DESIGN.md` 新增「列表查看统一范式」章节（首列即入口 /
  右侧抽屉 / 关联内容 Tab + 计数徽标 + 懒加载 + 权限隐藏 / DangerZone 页脚；
  弹窗只留给轻量确认与小表单；复杂编排页例外走 ObjectPageHeader 详情路由）；
  `CLAUDE.md` 与 `docs/AGENTS.md` 的 UI 一致性规则同步登记为强制条目。

## [0.72.0] - 2026-12-19

> **业务中心导航分组整理**：17 个直属子项收进 3 个分组目录（纯导航容器），
> 按业务流程排序。子菜单 `name` / `path` / 权限码全部未动 —— 角色授权与深链零影响；
> `menu_tree_for_user` 自动补齐祖先目录，**角色无需重新授权**。
> 存量库跑 `scripts/migrate_nav_zones.py` 归一（本批已跑：15 项 reparent、零连坐）。
> 【提交源：会话内反馈（业务中心导航整理）】

### Added

- **三个分组目录**（i18n `menu.bizDeals` / `menu.bizProjects` / `menu.bizDelivery`，中英双语）：
  - **客户与交易 BizDeals**（icon Sell）：往来单位 → 报价管理 → 报价模板 → 合同管理 → 营收分析；
  - **项目管控 BizProjects**（icon Files）：项目 → 项目报价 → 费率卡 → 工艺模板 → 项目评审 → 成本归集 → 项目结项；
  - **生产交付 BizDelivery**（icon Box）：任务管理 → 报告管理 → 排程甘特。
  财务管理（结算→开票→回款）与采购管理保持原结构，排在分组之后。

### Changed

- `test_batch_a.py::test_menu_tree_biz_group` / `test_batch_e_nav.py` 断言更新为分组结构。
- 文档同步：`guide.md` 业务中心章节、`docs/api-contract.md` 导航结构、`CLAUDE.md` 导航分区。

## [0.71.0] - 2026-12-19

> **导航板块合并**：「行政人事」并入「流程与办公」，合并后分区更名「流程与人事」，
> 下属导航按业务逻辑重排。子菜单 `name` / `path` / 权限码全部未动 ——
> 角色授权与深链不受影响；存量库跑 `scripts/migrate_nav_zones.py` 归一（本批已跑，
> `RETIRE_ONLY_IF_EMPTY` 保证 HrSystem 先迁空再下线、零连坐）。
> 【提交源：会话内反馈（导航板块合并）】

### Changed

- **分区合并**：`HrSystem`（行政人事）7 个子项并入 `OaSystem`，目录迁空后下线
  （登记 `REMOVED_MENUS` + `RETIRE_ONLY_IF_EMPTY`）；分区标题键改 `menu.workflowHr`
  （流程与人事 / Workflow & HR，旧键 `menu.workflowOffice` / `menu.hrCenter` 保留）。
  目录 `name` 保留 `OaSystem`（S1 会议虚拟菜单按 name 注入、角色导航预设 openZone 按 name 匹配）。
- **子项逻辑重排**：流程待办居首（待办优先）→ 新申请 → 我的申请 → 作业申请（申请链：
  发起 → 跟踪 → 专项）→ 消息中心（接收）；人事段：工时填报 → 工时统计（员工日常）→
  人员档案 → 人事事务（档案与事务）→ 组织架构 → 岗位（组织主数据）→ 人员授权（合规）。
- 文档同步：`guide.md`（分区表 + 会议系统/待办入口）、`docs/api-contract.md` 导航结构、
  `docs/AGENTS.md`、`CLAUDE.md` 导航分区（7 区 → 6 区）。

### Added

- i18n `menu.workflowHr`（中英）；`test_batch_e_nav.py` 断言更新（顶层无 HrSystem、
  OaSystem 12 子项新顺序）。

## [0.70.0] - 2026-12-19

> **全站 ERP 化改造 · 第八期（共享表面终审 + 排版字号全令牌化）**：LedgerPage /
> TransitionBar / ApprovalActionbar / StatusTabs 经终审均令牌驱动、无需改动；
> 全站清扫 30 处刻度内硬编码字号（12/13/14/16/20/24px → `--bs-typography-font-size-*`），
> 移动端触控可读下限（sm 抬到 14px）对令牌化字号自动生效。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Changed

- **排版字号令牌化**：19 个文件 30 处 `font-size` 硬编码替换为刻度令牌
  （xs/sm/md/lg/xl/xxl，取值不变、视觉零变化）；覆盖布局（ShortcutBar）、流程链
  （FlowChainNode/Connector）、资产计量五页 + ResourceConsole + WarehouseList + ToolList、
  工作台 QuickLinks、AI 用量、发票提示、产能看板、KpiTile、8D 面板、LifeBar、
  门户 Dock / 布局。微标（10/11px）、展示数字（18–64px）与白名单页（登录 / 打印）
  刻意保留裸 px。
- `DESIGN.md` 增补「排版」章节（字号刻度 + 令牌化策略 + 保留裸 px 的三类例外），
  分期路线补记 Phase 4–8 完成状态。

## [0.69.0] - 2026-12-19

> **全站 ERP 化改造 · 第七期（对象页范式扩展落地）**：`ObjectPageHeader` 迁移到反馈 /
> 报价 / 评审 / 结项四个详情页；对象页头新增可选 `status` 插槽（状态色/文案有自定义
> 口径的页面自行渲染，不传回落 StatusTag）。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Added

- **`ObjectPageHeader` 新增 `status` 插槽**：自定义状态渲染（feedback 走
  `useFeedbackLabels`、review/closure 走各自状态色口径）；未传插槽时行为不变
  （`status` + `statusPrefix` 回落 StatusTag）。

### Changed

- **`FeedbackDetail`**：标题（反馈标题）/ 状态 / 单号 / 提交人 / 部门 / 提交时间
  上移对象页头；卡片内只留分类与标签徽标，移除重复的标题与元信息行。
- **`QuoteDetail`**：标题改项目名，状态（StatusTag，`project.quote.status.*`）+
  项目编号 / 版本号 / 总额 / 编制人入页头 meta。
- **`ReviewDetail`**：状态（closed=success 口径保留）+ 版本 / 评审日期 / 结论入页头。
- **`ClosureDetail`**：状态（本地状态色口径保留）+ 结项日期 / 最终版本 / 归档人入页头。

## [0.68.0] - 2026-12-19

> **全站 ERP 化改造 · 第六期（工作台首屏精修 + 全站收官验证）**。工作台 / 门户 / 各业务域
> 已由全局令牌与 EP 表面层覆盖；本期精修工作台首屏统计卡细节，并做全站设计检测收官验证。
> 验证：全站 `impeccable detect` **零发现**；build / test:unit / test_changelog 全绿。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Changed

- 工作台统计卡：数字等宽（CountUp 动画与多卡片对齐不跳动）；悬停底色 / 边框反馈与全局
  hover 令牌一致（此前仅 hover-lift 位移、无底色反馈）。

## [0.67.0] - 2026-12-19

> **全站 ERP 化改造 · 第五期（嵌套/详情表格调色统一）**：抽屉 / 弹窗 / 页签里的裸
> `el-table` 此前走 EP 默认灰、与主题脱节；统一到令牌（表头 / 悬停 / 正文 / 等宽数字）。
> 只动颜色 / 字重，不动结构（斑马与边框色经 element-vars 已令牌化）。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Changed

- `ep-fiori.css` 增补全局 `.el-table` 调色：表头 fill-light 底 + 次级色中粗、悬停 fill-hover、
  正文 fg-default、数字等宽（tabular-nums）——覆盖所有未走 ResponsiveTable 的嵌套表。

## [0.66.0] - 2026-12-19

> **全站 ERP 化改造 · 第四期（全局 Element Plus 表面 Fiori 化）**：补齐桌面端 EP 组件
> 表面（详情页与浮层会用到的 descriptions / tabs / card / dialog / drawer / message /
> popper / breadcrumb / pagination / collapse / form-label），以及文本选中色与光标色。
> 只动颜色 / 边框 / 圆角 / 投影 / 字重，不动布局与滚动模型；全令牌引用，深色自动适配。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Added

- **`src/styles/ep-fiori.css`**（全局 EP 表面精修，main.ts 在 page.css 之后引入）：
  描述列表标签列微底 + 次级色中粗 + 数字等宽；页签次级色常规 / 激活主色加粗 + 主色下划线；
  卡片细边框 + 统一圆角 + 头部中粗；弹窗 / 抽屉头尾分隔线；消息 / 通知 / 确认框圆角细边框；
  下拉 / 日期 / 级联 popper 圆角细边框；面包屑前级次级 / 末级默认；分页激活主色 soft 底；
  折叠面板头部分隔；表单标签次级色中粗；`::selection` 与 `caret-color` 用令牌。

### Changed

- `CLAUDE.md` 样式加载顺序记载补 `ep-fiori.css`（page.css 之后、motion.css 之前）。

## [0.65.0] - 2026-12-19

> **全站 ERP 化改造 · 第三期（深色主题对齐 + 状态精修 + 可访问性复查）**。
> 可访问性核查结论：`reset.css` 已有完整 `:focus-visible` 令牌描边（按钮 / 链接 / 菜单 /
> 页签 / 分页 + el-input wrapper 的 focus-within），自定义导航项均为真 `<button>` 自动覆盖，
> 本期无需新增；语义色对中性底的对比度均 ≥4.5:1。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Changed

- **深色主题对齐 Fiori 深色**：冷蓝灰中性阶（app / surface / inset / border / fill）、主色提亮
  为 `#4f9cee`（hover / active / soft 同步）、语义色对深底提亮（positive `#3fb96f` /
  critical `#f0872d` / negative `#e05252` / informational `#6cb2f5`，soft 底同步）；浅色与
  brand-smvic 主题不变。
- **空 / 加载状态精修**：空态图标收敛（宽度 + 透明度）、说明文字次级色与统一留白；加载遮罩
  文字次级色、遮罩底改 surface 半透明（`color-mix`），去掉 EP 默认过亮遮罩。

## [0.64.0] - 2026-12-19

> **全站 ERP 化改造 · 第二期（对象页范式）**：业务对象详情页统一 Fiori Object Page 头部。
> 外壳经审计已成熟（分区手风琴 / 搜索 / 收藏轨 / 命令面板均令牌驱动），本期仅做必要微调。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Added

- **`ObjectPageHeader.vue`**（Fiori 对象页头）：返回 + 标题 + 状态标签（左）/ 操作区（右）；
  可选 `meta` 插槽放关键事实 chips（编号 / 客户 / 日期 / 金额，标签灰 + 值加粗等宽数字）。
  与列表页轻页头 `PageHeader` 区分；非 sticky（不改详情页自滚模型）。
  meta chips 类名 `.obj-meta-item / .obj-meta-label / .obj-meta-value` 由组件 `:deep()` 提供。

### Changed

- **对象详情页落地**：`ContractDetail`（合同号 / 客户 / 起止日期 meta + 作废操作入头部）、
  `TaskDetail`（任务编号 / 客户 meta + 状态入头部）改用 ObjectPageHeader，移除各自手拼页头。
- `DESIGN.md` 增补「对象页范式」章节与分期进展。

## [0.63.0] - 2026-12-19

> **全站 ERP 化改造 · 第一期（设计地基）**：参照 SAP Fiori 专业 ERP 设计语言，在既有
> `--bs-*` 令牌体系与 Element Plus 底座上重调视觉，让全站读起来像「专业 ERP」。
> 用户决策（2026-12-19）：SAP Fiori 风 + 高密度 ERP 档 + 直接分期全站改。
> 第一期只动地基（令牌 + 密度 + 表格/列表核心表面）；外壳精修、对象详情页范式、
> 深色主题对齐留待 Phase 2 / 3。
> 【提交源：会话内反馈（全站 ERP 化改造）】

### Changed

- **设计令牌重调（默认浅色主题）**：主色改 SAP Horizon 蓝 `#0a6ed1`（hover/active/soft 同步）；
  中性灰改冷调 Quartz 灰阶（app / surface / inset / border / fill 一套）；语义色对齐 Fiori
  （positive `#107e3e` / critical `#e9730c` / negative `#bb0000` / informational `#0a6ed1`，soft 底同步）；
  圆角收紧（sm 3 / md 4 / lg 8）更显精密；图表色板刷新为企业级 8 色。深色主题与
  brand-smvic 品牌主题保持各自调色板（品牌承诺），后续批次再对齐。
- **密度调为 ERP 档**：`comfortable`（默认）表头/行高 34px、控件 30px、内距 5/10px
  （ERP 标准密度）；`compact` 表头/行高 30px、控件 28px、字号 13px、内距 3/8px（ERP 高密度）。
  组件消费的 `--bs-density-*` 活动变量口径不变。
- **表格（签名表面）Fiori 化**：`ResponsiveTable` 去斑马纹与竖边框、改发丝线行分隔；表头微底 +
  中粗 + 次级色 + 底部分隔线；行悬停高亮、选中/当前行主色 soft 底；数字列等宽数字
  （tabular-nums）右向对齐不跳动；固定列分隔收敛为细线。

### Added

- `frontend/DESIGN.md`：记录 SAP Fiori 设计方向、调色板、密度口径与分期路线。

## [0.62.0] - 2026-12-18

> **线上反馈第三波**（全面测试报告剩余排期项）：制造域任务关联键、审批 SLA
> （催办 / 超时提醒 / 升级）、观感与文案（类型列翻译 / 表单占位符 / 保留期口径）。
> 代理审批本轮不做（转办已覆盖手动场景；授权合规场景由 B9 授权台账承接）。
> 【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

### Added

- **制造域任务关联键（报告 §3.1 P1-1）**：工单 / 油泥批次 / 工程变更 / 检验单
  新增 `task_id`（BIGINT NULL，软引用 `task_task.id`，**不建外键** —— 存在性写入时
  经 refs `task_id` kind 校验，同 0.36.0 跨域引用口径；**编号仅作展示、ID 为关联主键**
  —— 草稿任务不占号，ID 是唯一稳定键）。refs 新 kind `task_id`（已停止任务不可被引用，
  候选支持按任务编号搜索）；四个台账 `filter_cols` 放行 `task_id` 过滤；前端
  `refOptions` 同步登记（台账表单自动渲染远程下拉）。迁移 `d12b3c4d5e6`（存量不回填）。
- **审批 SLA（报告 §2.5 P1-5）**：
  - **人工催办**：`POST /approval/instances/{id}/urge` —— 发起人本人（或超管）给当前
    待办审批人发站内通知，不改流程状态；同一实例每小时一次（限流窗口**两侧都用数据库
    时钟** —— 部署环境实测 MySQL UTC 与应用 UTC+8 差 8 小时，混比时钟窗口永不命中）；
    审计 `approval_urge`。流程中心「我发起的」页签对审批中实例显示催办按钮（Bell +
    二次确认，移动端卡片底部同入口）。
  - **每日超时扫描**：`approval/scheduler.py`（每日 08:20，Redis 日锁 fail-closed、
    复用 `BACKUP_ALLOW_NO_LOCK`；失败释放锁 + critical + 独立 session 审计）——
    两级阶梯：滞留 ≥ 提醒阈值（默认 48h）给当前审批人发提醒；≥ 升级阈值（默认 96h）
    改发升级通知给**审批人的部门负责人**（主部门起沿 `parent_id` 向上最多 3 级）+
    **发起人**（兜底 —— 不少部门未配负责人，升级不能因此静默）。计时口径 =
    `approval_task.create_time`（依次签只建当前人的待办，即真实「开始等待」时刻）。
    通知 `biz_type` 分别为 `approval_timeout` / `approval_escalation`。
  - **SLA 配置**：「流程与事件开关」面板新增「审批 SLA」卡片（复用
    `admin:automation:list/edit`）：总开关 + 提醒 / 升级阈值（1~720 小时，倒挂拒绝）；
    落 `sys_config` 的 `approval.timeout.enabled|reminder_hours|escalation_hours`，
    写入即生效。
- 测试：`test_approval_timeout.py`（两级阶梯 / 升级对象解析 / 总开关 / 催办限流与权限 /
  面板 SLA）+ 制造域关联用例（`test_mes.py` ×2、`test_quality.py` ×1）。

### Changed

- **回收站类型列翻译（报告 §四.10）**：`resource` 列按 `admin.recycle.resource.*`
  渲染（78 个资源码全量登记中英，未登记的新资源码回落原文不显裸键）；保留期文案
  明确**全局设置**口径（对所有条目生效、不按对象类型区分）—— 与删除确认弹窗的
  `recycleHint` 对齐，消除「全局还是按类型」的混淆。
- **表单占位符上下文化（报告 §四.13）**：合同（名称 / 付款单位 / 联系人 / 联系电话 /
  备注）与任务（名称 / 委托方体系 / 内容 / 接收人 / 接收单位）主要字段由通用「请输入」
  改为字段语境提示（中英同步）。必填星号核实：两表单的必填规则自首版即在
  （合同名称 / 客户 / 起止日期、任务名称 / 类型），且无全局样式隐藏 —— 报告所见为
  生产旧版表现。

## [0.61.0] - 2026-12-18

> **会话内反馈（第四批）**：主数据编码自动发号（存货 / 仓库 / 库位 / 样车样件）+
> 随意输入治理（场所编码格式校验、项目必须选主数据）。员工工号按用户决策**暂留人工**
> （人员不多）；设备编号 / 固定资产 / 工具 / 工装 / 许可 / 平台 / 刀路 / 受控文件等
> 铭牌与体系标识性质编码保留人工。

### Added

- **编号规则 4 条**：`inventory_item`（WL）/ `warehouse`（CK）/ `warehouse_location`（KW）/
  `prototype`（YC），纯流水不带日期位（`WL0001` 起）；字典 `numbering_biz_type` 同步
  4 个中文标签。【提交源：会话内反馈（主数据编码）】
- 测试：`test_project_refs_must_be_selected`（手填经理/部门被拒 + ID 派生名称）与
  `test_dept_site_code_format`（场所编码格式校验）。

### Changed

- **主数据编码自动发号（会话内反馈）**：存货 / 仓库 / 库位 / 样车样件的 `code`
  **创建时一律自动发放**（`_NO_SOURCES` 登记 4 类，`next_asset_no` 含存量跳过试探）、
  **客户端传号被忽略、更新不可改**；前端 WarehouseList（仓库 + 库位）/
  InventoryItemList / PrototypeList 的编码输入框改禁用 + 「保存后自动生成」提示
  （i18n `codeAuto` 中英）。存量手输编码不动（不迁移）。
- **项目必须选主数据（第 3 组）**：`POST/PUT /project/projects` 与 from-contract ——
  经理 / 部门**只传名称文本（无 ID）拒绝**（10001）；名称一律由 ID 派生（同 WBS
  负责人 99126 原则）。from-contract 的 `contract.handler_id` 兜底经理视为已有 ID；
  更新时项目已有 ID 不拒（存量文本照常保留）。前端 ProjectList 只提交 ID（不再提交
  名称）。客户 / 合同号文本通道保留（合同号可能引用历史外部合同）。
- **场所编码格式校验（第 3 组）**：`DeptIn.site_code` 非空时须字母/数字开头、仅
  字母数字下划线连字符（≤32 位）—— 杜绝手输空格/中文/特殊字符参与场所识别。

### Deprecated

- 仓库 / 库位 / 存货 / 样车样件的**人工编码通道**（创建传号、更新改号、前端输入框）
  —— 一律改自动发放。员工工号暂不在此列（用户决策保留人工）。

---

## [0.60.0] - 2026-12-18

> **会话内反馈（第三批）**：单据编号全面自动生成 —— 所有单据编号一律由后端按编号规则
> （`sys_number_rule` 表，前缀+日期+流水）发放，封死全部人工通道（创建传号 / 更新改号 /
> API 透传）。**外部编号与物理标识保留人工**（税务发票号 / 计量机构证书号 / 检测外部
> 报告号 / 报价版本号 / 数模 asset_id / 设备铭牌类主数据编码），逐项理由见下。

### Added

- **字典 `numbering_biz_type`（编号业务类型，70 类）**：编号规则页「新建规则」下拉与
  列表中文标签的数据源，与 `NUMBER_RULES` 种子同源（`NUMBER_BIZ_LABELS`）。原 UI 写死
  6 类 —— 其余 70+ 类既无法从界面新建、列表又显示裸英文码。
  【提交源：会话内反馈（编号规则页）】

### Changed

- **单据编号全面自动发放（会话内反馈）**：
  - **模型中心 `_doc_no` 家族 22 处**（EHS×4 / MES×7 / 质量×4 / 维护×2 / 计量×8 /
    合规×2 / 发运×1）：一律忽略客户端传来的编号，恒按编号规则发放；此前前端漏声明
    `system-fields` 的 5 个台账页（EHS 烘箱/废弃物/能耗/销毁 + 发运单）补齐（创建隐藏、
    编辑禁用编号字段）。
  - **安全巡检三单**（全站唯一「创建可传号 + 更新可改号」）：`PlanIn` / `InspectionIn` /
    `HazardIn` 移除 `plan_no` / `record_no` / `hazard_no` 入参，编号恒自动发放
    （JH/XJ/YH），**更新不可改号**；前端 `PlanFormDialog` / `InspectionFormDialog` 移除
    编号输入框。
  - **任务条目 `report_no`**：`ItemIn` 移除该字段、`sync_items` 移除客户端覆盖通道 ——
    报告编号一律服务端发放（BG）。
  - **编号规则页**：业务类型下拉改字典全量目录（可搜索），列表标签中文化（i18n 回退保留）。
- **保留人工的编号（外部来源 / 物理标识 / 设计例外，非遗漏）**：税务发票号
  `invoice_no`（外部税号，有 OCR 辅助）· 计量机构证书号 `cert_no`（外部机构编号）·
  检测任务外部报告号 · 项目报价 `version_no`（版本号非单据号，99107 唯一性校验）·
  数模 `asset_id`（0.36.0 明示设计：不传自动取 AF 号、编辑允许改）· 设备/固定资产/工具/
  存货/仓库库位/样车等**主数据物理编码**（铭牌/实物标识性质，自动发号提案待决策）。

### Fixed

- 测试口径更新：安全 / 质量 / EHS 的「传号生效、撞号拒」用例改为「传号被忽略、另发新号、
  更新不可改号、软删不复用」；新增 `test_task_item_report_no_not_injectable`（注入报告号
  不生效，两级批准后自动发 BG 号）。

---

## [0.59.9] - 2026-12-18

> **会话内反馈（第二批）**：延续「任何下拉都有字典或内部数据源」原则 —— 部门类型 /
> 雇佣类型 / 学历字典化；并新增**保留字典值保护**机制，解决字典化可能破坏系统逻辑的问题。

### Added

- **字典 `hr_dept_type`（部门类型）/ `hr_employ_type`（雇佣类型）/ `hr_education`（学历）**：
  种子值取自 `hr/constants.py`（单一来源），管理员可在「字典管理」增改。
  【提交源：会话内反馈（组织架构 / 员工档案页）】
- **保留字典值保护**（`admin/router.py::RESERVED_DICT_VALUES`）：被系统逻辑**按字面值**
  引用字典值的项，不允许删除 / 停用 / 改名（标签可改）——
  `hr_dept_type.site`（场所识别：`org.site_of_dept` / `org_options` 按
  `dept_type='site' or site_code` 判定）· `hr_employ_type.part_time`（兼职冲突校验：
  `employee.check_employee_conflicts` / `employment.py`）。违规操作 → 10001 + 明确文案。

### Changed

- **部门类型 / 雇佣类型 / 学历字典驱动（会话内反馈）**：
  - 部门：`POST/PUT /admin/depts` 的 `deptType` 按字典启用值校验（`admin/router.py::
    _assert_dept_type`，字典缺失回落常量，字典外 → 63010）；`dept_out` 的 `deptTypeText`
    与部门导出列由字典派生；`GET /hr/org/options` 的 `deptTypes` = 字典启用项。
    部门写入口仍只有 `/admin/depts`（唯一写入口不变）。
  - 员工：`EmployeeIn` 移除 `employ_type` Pydantic 白名单 → `employee_router::
    _assert_employee_enums` 按字典启用值校验 `employ_type` / `education`（字典缺失回落
    常量；字典外 → **10001**，沿用此前 Pydantic 白名单的信封）。`education` 此前无后端
    校验，本次起字典驱动（空值仍允许）。
  - 前端：`OrgStructureList`（部门类型下拉/标签）与 `StaffList`（雇佣类型 / 学历下拉 +
    雇佣类型/学历标签，详情抽屉学历改显示字典标签而非裸码）改 `useDictOptions`。
- **不字典化的边界（有意保留，属「内部数据源」）**：在职状态（状态机，驱动离职清权）·
  人事事务类型 / 单据状态 · 名单管控类型（黑白名单逻辑）· 授权类型 / 代理范围（授权引擎
  绑定）· 变更轨迹对象/类型（代码产生）· 资源维度 / 编号业务类型 / 班次 / 指标来源。
  性别 / 证件类别暂缓（存量种子 gender 为中文「男/女」与前端 male/female 口径不一致，
  待数据规范决策）；公开访客页的类型下拉需先决策「哪些字典对公开端点开放」。

### Fixed

- `dict_label_map` 增加**请求内记忆化**（`db.info`）：`dept_out` / `position_out` 逐行
  调用时字典只查一次库（Session 每请求新建，无跨请求脏缓存）。
- 测试：`test_b10_1_hr_l1.py` 新增 `test_dept_type_dict_driven`（自定义取值可建部门 /
  字典外拒绝 / site 保留值不可删改停）与 `test_employ_type_and_education_dict_driven`
  （自定义雇佣类型可建档 / 字典外雇佣类型与学历拒绝 / part_time 保留）。

---

## [0.59.8] - 2026-12-18

> **会话内反馈**：新建岗位时「岗位类型」下拉是写死的（前端常量 + 后端 Pydantic 白名单），
> 违反「任何下拉都有字典或内部数据源」原则。岗位类型与同页「关键岗位标记」一并字典化。

### Added

- **字典 `hr_position_type`（岗位类型）/ `hr_position_key_role`（关键岗位标记）**：种子值
  取自 `hr/constants.py`（单一来源：普通岗/管理岗/关键岗位；技术负责人/质量负责人/授权
  签字人/监督员/样品管理员/设备管理员），管理员可在「字典管理」增改。
  【提交源：会话内反馈（岗位管理页）】

### Changed

- **岗位类型 / 关键岗位标记字典驱动（会话内反馈）**：后端写入校验（创建/编辑岗位）改按
  字典**启用值**校验（字典缺失回落内置常量，`org.py::dict_values`）；出参标签
  `positionTypeText` / `keyRoleText` 由字典派生（`dict_label_map`，**含停用项**——存量数据
  可能仍挂停用值）；`GET /hr/org/options` 的 `positionTypes` / `keyRoles` 改字典启用项。
  前端 `PositionList` / `OrgStructureList` 的下拉与标签改 `useDictOptions`（locale 感知，
  不再写死选项数组）。入职生效的默认角色绑定不受影响：自定义岗位类型不在
  `DEFAULT_ROLE_BY_POSITION` 时经 `.get(...)` 兜底落 `biz_user`（角色可在入职单显式指定）。
- **`PositionIn` 移除写死白名单**：校验移至 `org_router::_assert_position_enums`（Pydantic
  拿不到 db）；字典外取值报错码仍为 63010。

### Fixed

- **`useDictOptions` 的 `items` 回填**：原先声明后从未赋值（恒为空数组），页面无法按
  value 反查字典标签——本次起 `reload` 同时写 `items`（既有只用 `opts` 的页面不受影响）。
- 测试：`test_b10_1_hr_l1.py` 新增 `test_position_type_dict_driven`（种子字典存在 / 管理员
  自定义取值可建岗 / 字典外取值拒绝 / 出参标签来自字典 / 用后即清理）。

---

## [0.59.7] - 2026-12-18

> **线上反馈第十批（#35 第二波 + 会话内反馈）**：任务立项审批闭环（P0-2）、税号校验 +
> 旧证开关（§四.4）、合同经办人/盖章类型下拉化（§四.12）、字典管理页左栏宽度修复。
> 三个待确认问题的答复（2026-12-18）：审批链可自定义即可（开关打开、链路随意）；
> 税号做旧证开关；下拉必须来自数据源/字典、经办人关联内部掌印人。

### Added

- **任务立项审批（P0-2）**：种子新增 `task_approve`（biz_type=task，两级顺序）。任务提交
  即发起立项审批（approving），两级通过后才 in_progress；**总开关关闭时回落人工直通**
  （`task/service.py::_submit` 先判 `flow_enabled` 再解析定义——同结算单口径，避免 70006
  把任务提交整体打死）。链路可在「流程设置」自定义。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **税号格式校验 + 旧证开关（§四.4）**：`crm_customer.tax_legacy`（迁移 `c12b3c4d5e6`，
  不回填存量）。税号非空且非旧证 → 必须 18 位统一社会信用代码（GB 32100-2015 字符集，
  大小写不敏感，`USCC_RE`）；空税号仍允许。客户表单「旧证」开关：勾选 = 跳过格式校验
  直接放行（留给人工审核）并给提示；详情抽屉税号旁显示「旧证」标识。新增用例：非法格式 →
  10001 / 旧证跳过 / 合法通过 / 更新回合法。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **合同盖章类型字典 `contract_seal_type`**：公章/合同专用章/财务专用章/法人章（与 OA
  「用章申请」表单选项一致）。**value 用中文本身**——存量合同 seal_type 是自由中文文本、
  AI 解析结果也是中文，value=中文才能对上（OA 用章表单同口径）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

### Changed

- **合同经办人/盖章类型下拉化（§四.12）**：盖章类型 → 字典下拉（contract_seal_type）；
  经办人 → **内部账号选择**（RemoteSelect `/admin/users/options`，即内部掌印人）——
  后端 `_apply` 给了 `handler_id` 就按主数据派生姓名（不信任客户端文本，与项目
  `_derive_project_refs` 同口径）。下拉原则：**只来自数据源/字典，不写死选项**。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **字典管理页左栏宽度（会话内反馈）**：固定 240px → `minmax(240px, max-content)` 自适应
  + code/name `nowrap` —— 修复长 code 把中文名压到零宽逐字竖排；右栏 1fr 相应收窄。

### Fixed

- 任务提交适配（FB202612170001 P0-2 连锁）：私有 helper 修复覆盖多数调用点
  （test_finance_flow._finished_task / test_hr_timesheet._in_progress_task /
  test_report_flow._make_task / test_ai_center._in_progress_task），内联点逐个补
  `approve_instance("task", tid, times=2)`；test_f3「无定义直通」用例改写为
  **开关关闭直通**（原前提被种子推翻，含 Redis 开关缓存失效）。
- 税号适配：21 个文件 32 处假税号统一替换为 conftest `uscc_no(suf)`（合法 18 位样本，
  保留唯一后缀防查重撞车）。
- **长套件 token 过期**：conftest 在导入 app 前把 `ACCESS_TOKEN_EXPIRE_MINUTES` 放宽到
  240——session 级 auth 头在 15 分钟默认值下跑不完一轮全量（20001 连环挂）。

---

## [0.59.6] - 2026-12-18

> **线上反馈第九批（#35 全面测试报告整改·第一波）**：结算审批闭环（P0-1）、流程定义单启用版本
> 与种子流程全面 fail-closed（P0-3/P0-4 代码侧）、结项日期校验、审批快照/检验人/台账表头等
> 展示修正。报告基于生产旧版实测，部分项已在 0.59.x 修复（见反馈答复逐条核对）。
> 【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

### Added

- **结算审批默认流程（P0-1）**：种子新增 `settlement_approve` 定义（部门负责人 → 分管领导两级
  顺序审批）。此前结算单创建后**静默直通**直达「待开票」（definitionReady=false），与新建弹窗
  「提交后立即发起结算审批」的承诺相悖（财务内控失效）；现在创建即发起审批，通过后才
  pending + 任务 settled，驳回可重提。**总开关关闭时恢复人工直通**（`_submit_settlement_flow`
  先判 `flow_enabled`——否则「关开关」会被 70006 变成「结算创建整体打死」）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **流程定义同 code 单启用版本（P0-3）**：`update_definition` 启用某版本时自动停用同 code
  其它启用版本（`_disable_other_enabled`）——杜绝实测出现的 contract_approve 三版本同时
  enabled、生效版本不透明。存量实例按 definition_id 锁定版本继续流转（引擎处理中不校验
  enabled），停用旧版不影响在途单据。空节点定义本就有发起守卫（engine.start 拒绝）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **台账批量富化钩子**：`modelcenter/ledger.py::Ledger.enrich(db, items)` —— 列表/详情/导出
  三条出参路径统一调用（`out` 是单行纯函数拿不到 db）。首个使用者：检验单检验人
  账号 → 姓名（`quality/router.py::_enrich_inspection`，出参新增 `inspectorName`，
  导出列同改；前端列优先姓名、回落账号）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

### Changed

- **种子流程全面 fail-closed（P0-4 代码侧）**：`_seed_flow` 对**所有**种子定义强制
  `approverEmptyAction=block` + `handlerEmptyAction=block`（此前只在演示账号回落组织岗位时
  打 block——`oa_leave_approve`/`quote_approve` 等组织节点流程解析不到部门负责人时仍会
  auto_pass 零审批放行，备注还写着「解析失败自动跳过」）。存量定义同步补打（只动这两个
  safety 键，节点保留管理员改动）；过时备注定向替换为「解析失败阻断（block）」。
  引擎默认策略保持 auto_approve 不变（全局翻转会立即打死未配置组织数据的存量流程，
  需与部门数据治理协同，另行决策）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **结项日期不得为未来（§3.5）**：`ClosureIn.close_date` 校验 `<= 今天`（实测出现 archived
  结项单带未来 closeDate、早于项目关闭日的时序矛盾；模型注释本就约定「审批通过时落」）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **审批快照不显示裸内部 ID（§3.6/§四.9）**：TodoList 业务快照过滤纯数字 `*Id` 键
  （各域快照都带 `*Name`/`*No` 展示字段；「客户: 61」这类既不可读也不该暴露）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **项目台账表头中文化（§四.6）**：McProjectList 列全部挂 labelKey（此前回落英文 prop，
  显示 projectNo/secrecyLevel/currentRevision 等；其余 LedgerPage 台账本就有 field 键）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **油泥批次枚举中译（§四.7）**：芯材/工序列挂 `fmt()`（译文键早已存在，此前漏挂 formatter，
  单元格显示 wood/clay_apply 裸码）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **回收站（§四.10）**：「所属模块」列独立 labelKey（此前与「类型」列同键 → 表头重复两列）；
  `recycle._title_of` 回落清单补 `label`（DictItem 中文在 label 字段，此前条目显示 #127 裸 id）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **工作台概览卡（§四.16）**：加载失败显示「—」不再静默归 0（失败与真实 0 可区分）；
  KeepAlive 切回自动重取（StatCards/FinanceOverview 补 onActivated，此前只有 onMounted，
  切回展示陈旧数字——「刷新后 0/0/0」的两个成因都修掉）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **术语统一（§四.11）**：任务类型字典「风洞实验」→「风洞试验」（task_type / task_owner_rule
  两处种子文案 + 存量库定向替换；value=windtunnel 不变，与部门名「风洞试验部」、工序名一致）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **往来单位对话框**：重开时清除上次校验错误残留（clearValidate）。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

### Fixed

- **回收站保留期文案（§四.18）**：删除确认提示不再写「超过保留期（30/90/180 天）」
  （暗示按对象不同），改为「全局设置（默认 180 天），管理员可在 30/90/180 天中调整」。
  【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】
- **组织节点 block 误伤自审排除**：部门负责人只有发起人自己时（结构性自审排除，非组织
  数据缺失）不再被 70007 阻断——标记「可跳过空」auto_pass 留痕（流程其它节点如上级部门
  负责人仍把关）；block 只针对「部门/角色根本解析不到任何人」。修复 test_withdraw
  （manager1 发起请假被误拦）。
- 测试：结算流适配「创建即审批」（test_finance_flow 4 处 approving → approve_instance×2 →
  pending）；test_f3 直通段改为**开关关闭直通**新用例；流程开关直写 sys_config 必须
  `invalidate_switch`（Redis 共享缓存）；test_flow_versioning 改随机 biz_id（残留 running
  实例撞 70004）+ 断言按单启用版本策略更新；通知断言改「任一命中」。

---

## [0.59.5] - 2026-12-17

> **线上反馈第八批（#6 模块拆分 + #18① 审批链预览 + #17④ 催办推广）**：数模与刀路拆为独立模块、
> 扫描比对并入质量；OA 申请页可预览审批链；采购申请业务页可撤回/催办。
> 并同步 0.59.4 发版时遗漏的 `pyproject.toml` / `uv.lock` 版本号。

### Changed

- **数模与刀路模块拆分（#6）**：「数模与刀路」（McDigitalAsset）拆为两个独立模块 ——
  **数模管控**（McModelFiles：数模文件/版本链）与 **CAM 刀路**（McCamToolpath：刀路审批/下发/首件判定）；
  **扫描比对**（ScanChecks）并入**质量**（McQuality，与检验/NCR/CAPA 同属质量证据链，
  规格书《数模与刀路管控》v1.1 的 SCAN 模块边界）。旧目录迁空下线
  （REMOVED_MENUS + RETIRE_ONLY_IF_EMPTY）；菜单 name/path/权限码不变，深链与授权不受影响。
  导航断言（test_batch_a / test_batch_e_nav）、mcAtlas、guide 同步；开发库/测试库已跑
  `migrate_nav_zones.py`（先迁空再下线的 WARN 防护按预期生效）。
  【提交源：线上反馈 FB202612150006 · 提交者：蒋侃（项目建设部） · 时间：2026-12-15 22:52:03 · 链接：https://portal.hmvic.cn/feedback/6】

### Added

- **OA 审批链预览（#18①）**：`GET /oa/catalog` 每表单附 `flowDefinitionCode`；申请页对绑定流程的
  表单提供「审批链预览」——按当前已填的**流程变量**（exposeVariable 字段）调 `POST /approval/preview`
  实时推算路径，节点标注 会签/或签/依次/抄送/条件分支/办理；未绑定流程（直通）不显示按钮。
  【提交源：线上反馈 FB202612150018 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:40:21 · 链接：https://portal.hmvic.cn/feedback/18】
- **采购申请催办（#17④）**：`POST /procurement/requests/{rid}/urge` —— 给当前全部待办审批人各写
  一条站内通知（不改流程状态，notify 统一去重）；谁可催：**发起人本人**或持
  `procurement:request:edit` / `oa:admin:handle` / 超管；仅审批中可催。列表「审批中」行新增
  撤回 + 催办两个动作（此前撤回都要切审批中心，催办只有 OA 管理侧有）。审计 `purchase_request_urge`。
  【提交源：线上反馈 FB202612150017 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:39:56 · 链接：https://portal.hmvic.cn/feedback/17】

### Fixed

- 测试：催办全链用例（草稿守卫/发起人催办/审毕不可催）+ catalog `flowDefinitionCode` 用例。
- **版本号不一致（`test_changelog_versions_consistent` 失败）**：0.59.4 将 `app_version` 与
  `frontend/package.json` 升到 0.59.4，但 `backend/pyproject.toml` / `backend/uv.lock` 仍停在
  0.59.3 → 校验失败；统一到 0.59.5。根因：发版提交 `git add` 漏了这两个文件（工作区一致
  所以本地测试全绿、提交树不一致）——**版本号 bump 提交必须同时包含
  `backend/pyproject.toml` + `backend/uv.lock`**。

---

## [0.59.4] - 2026-12-17

> **线上反馈第七批（P2 波次 A + 导航重构）**：导航「生产资源/销售中心」拆空下线（#33/#34）、
> 任务页签计数同口径（#7）、全站 i18n 暴露收口（#10）、图表与深色徽标修复（#11）、
> 采购申请撤回/孤立审批标注（#17）、OA 金额校验（#18 部分）。

### Changed

- **导航结构重构（#33/#34）**：「生产资源」「销售中心」两个分区**拆空下线** ——
  设备台账 / 样品与物料 / 资产运维 / 计量与校准 / 产能看板 → **库存与资产**；
  排程甘特 / 采购管理 + 报价管理 / 报价模板 / 营收分析 → **业务中心**。
  菜单 name / path / 权限码全部未动（角色授权与深链不受影响）；存量库跑
  `scripts/migrate_nav_zones.py` 归一（本批已对开发库执行；两目录登记
  `REMOVED_MENUS` + `RETIRE_ONLY_IF_EMPTY`，先迁空再下线不连坐）。
  【提交源：线上反馈 FB202612160015 · 提交者：蒋侃（项目建设部） · 时间：2026-12-16 18:05:52 · 链接：https://portal.hmvic.cn/feedback/33】
  【提交源：线上反馈 FB202612160016 · 提交者：蒋侃（项目建设部） · 时间：2026-12-16 18:10:05 · 链接：https://portal.hmvic.cn/feedback/34】

### Fixed

- **任务状态页签计数与列表不符（#7①②）**：`GET /task/tasks/counts` 此前只过滤 deleted、
  **不套角色分组可见性** —— 被授予 `task:group:*` 的用户看到「全部 24 / 草稿 23」但列表只有
  本组 1 条。计数与列表同口径（`visible_role_groups`）；回归断言入 `test_role_group_visibility`。
  【提交源：线上反馈 FB202612150007 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:32:37 · 链接：https://portal.hmvic.cn/feedback/7】
- **深色模式状态徽标不可见（#7③）**：`StatusTag` 深色下显式用语义令牌（亮文字 + 同色半透明底/边，
  `color-mix` 描边），不再依赖 EP 主题变量继承；页签条 `flex: none` 修复末位页签被截成
  「已停...」（#7④，放不下走横向滚动）。
  【提交源：线上反馈 FB202612150007 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:32:37 · 链接：https://portal.hmvic.cn/feedback/7】
- **未翻译后端字段/枚举收口（#10）**：① 证书库 10 个列头补 labelKey（该页是自定义 ListTable，
  不走 LedgerPage 的 field.* 自动派生）；② 消息中心 `message.bizType.*` 从 11 键扩到 **58 键**
  （覆盖注册表 25 类绑定 + 联动通知的 mes/qms/ast/prj/ehs/das/mc 全家族）；③ 增材制造与扫描比对
  的枚举列挂 `fmt` formatter（option 键早已就位、列上漏挂）；④ 「相关操作」面板**默认折叠**
  （此前默认展开挤压主表格；手动展开过则记住）。检验人显示登录名属手填数据（字段为自由文本），
  可在编辑中改为姓名。
  【提交源：线上反馈 FB202612150010 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:34:48 · 链接：https://portal.hmvic.cn/feedback/10】
- **图表与前端异常（#11）**：营收环形图小扇区标签重叠 → 标签外置 + 引导线 + `hideOverlap`；
  产能看板车间环形图标签截成单字 → 同修；两块看板的 `ResizeObserver` 回环报错 → rAF 节流一帧；
  KPI 金额「元」字换行不齐 → 去掉 `word-break: break-all`；巡检计划表头被操作列遮挡 → 末列改弹性
  （配合相关面板默认折叠）；**`StatusTag` 对 undefined status 的 `.split` 崩溃**（渲染期持续报错的
  元凶）→ 空值兜底显示「-」。巡检完成率 133.3% 已在 0.58.1 修复（rate 封顶 ≤100 + expectedCount）。
  【提交源：线上反馈 FB202612150011 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:35:14 · 链接：https://portal.hmvic.cn/feedback/11】
- **采购申请（#17 部分）**：④ 审批中的单据在业务页直接提供「撤回」动作（此前必须切审批中心）；
  ⑤ 「我发起的」对业务单已删除的孤立审批记录标注「业务单已删除」（审批留痕是合规证据不删，
  按注册表 model_path 批量探测 + 降级不报错）。①「采购方式」字典与③草稿角标经核查代码链路
  完好（字典种子含 4 项、counts 含 draft、保存后自动刷新）——生产症状与旧构建/未重跑种子一致，
  升级 + 重跑种子即消；② 预估单价 `gt=0` 校验现行代码已有（生产 0.57.3 为旧版）；
  关联项目/工单为功能增强，另行排期。审批流程图空白已随 0.59.2 读时兜底修复。
  【提交源：线上反馈 FB202612150017 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:39:56 · 链接：https://portal.hmvic.cn/feedback/17】
- **OA 金额校验（#18 部分）**：money 字段金额 **必须 > 0**（0 / 负数提交被拒，报错直达）；
  `MoneyField` 去掉 `min=0` 静默钳位（-500 不再被洗成 0.00 放行）；CNY 币种**隐藏汇率框**
  （此前是个无标签空框），外币才显示。① 审批链预览 / ③ 用印附件与项目关联 / ④ 作业申请
  台账联动为功能增强，已回计划排期。
  【提交源：线上反馈 FB202612150018 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:40:21 · 链接：https://portal.hmvic.cn/feedback/18】
- **AI 每日配额时区错位（本批全量验证发现的真 bug）**：`_today_usage` 用 Python
  `date.today()`（应用服务器时区）去比 MySQL `date(create_time)`（DB 时区）——两者不一致时
  （如应用 UTC+8 / MySQL UTC 的本地 0–8 点窗口）当日用量恒数不到，**每日调用/token 配额
  形同虚设**（超限不拦）。统一改 DB 侧 `CURDATE()`；营收归期测试同因（`date.today()` vs
  DB `date(create_time)` 跨天错位误杀结算/回款）改用 DB `CURDATE()` 定基准。

### Added

- `GET /approval/tasks?tab=initiated` 出参新增 `bizDeleted`（业务单已删除标注）。
- 测试：任务计数同口径断言、OA 金额 >0 用例（test_oa_draft）；导航断言同步
  （test_batch_a / test_batch_e_nav：新分区结构 + Resources/SalesSystem 下线断言）。

---

## [0.59.3] - 2026-12-17

> **线上反馈第六批（#23 排程）**：甘特手工入口补齐（新建方案 / 新增排程行）、
> 自动排期空方案快速失败、维护/故障设备不再计入产能。

### Added

- **排程手工入口（`POST /production/schedules`）**：甘特此前只有自动排期一条路。
  现在可「新建方案」（`POST /production/plans` 端点早已存在、UI 未接）并在方案详情里
  「新增排程行」：任务可选（选中后编号/名称/优先级以任务为准）、资源类型/编码/名称、
  数量单位、起止时间、备注。与全部已发布/已确认行做冲突预检——**冲突不阻断**，
  行标 `conflict` + 原因（与自动排期同口径，发布时仍有 99004 硬校验）。审计 `schedule_create`。
  【提交源：线上反馈 FB202612160005 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:42:42 · 链接：https://portal.hmvic.cn/feedback/23】

### Fixed

- **自动排期空方案死路**：任务都没配七维资源分配时 `generate_plan` 一行都生不出来，
  旧行为落一个空方案、用户点发布才撞 99001「方案内没有排程行」。现在快速失败 99005
  并给出可操作指引（回滚不落空方案）；部分任务被跳过时出参新增 `skippedTasks`，前端提示。
  【提交源：线上反馈 FB202612160005 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:42:42 · 链接：https://portal.hmvic.cn/feedback/23】
- **维护/故障设备计入 50% 产能**：可用系数 `maintenance/fault` 0.5 → **0.0**（与报废同档）——
  坏设备不再看起来仍可排产；可用工时 0 的设备利用率按 0 处理且不进平均利用率分母。
  `capacity/board` 出参结构不变。测试同步（`test_b7_capacity_http` 系数断言 + fault 档）。
  【提交源：线上反馈 FB202612160005 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:42:42 · 链接：https://portal.hmvic.cn/feedback/23】

---

## [0.59.2] - 2026-12-16

> **线上反馈第五批（#16 工作流治理 + #8③ OA 草稿落库）**：超管兜底改为组织岗位回落（fail-closed）、
> 流程图 NULL 读时重建、流程处理后台全行详情、OA 草稿服务端持久化。

### Fixed

- **超管兜底治理（#16①）**：核心流程种子的演示账号（manager1/leader1）在生产不存在时，
  节点不再一律退「未找到账号，暂由超管审批」——新增组织岗位回落映射
  （manager1→部门负责人 DEPT_LEADER / leader1→上级部门负责人 PARENT_DEPT_LEADER），
  并给流程合并 `approverEmptyAction=block`（组织也解析不到人 → 提交阻断 70007，
  与 FB202612160001 的 fail-closed 口径一致，绝不静默跳成无审批人）。
  **存量修复**：历史上已退成超管兜底的节点（带标记文案）再跑种子时自动对齐到组织岗位；
  管理员手工配置的有效节点一律不动（幂等）。tech1/qa1/hr1 刻意不映射（固定岗位节点，生产由管理员映射）。
  生产生效：重跑 `python -m app.seeds.init_data`。
  【提交源：线上反馈 FB202612150016 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:39:33 · 链接：https://portal.hmvic.cn/feedback/16】
- **审批流程图空白（#16/#17 同根因）**：流程定义 `process_graph` 为 NULL（历史定义/企微导入）时，
  实例快照**读时按节点重建**（`build_process_graph`，不回填库）——「流程处理 / 我的申请」详情
  与审批中心的流程图不再空白。
  【提交源：线上反馈 FB202612150016 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:39:33 · 链接：https://portal.hmvic.cn/feedback/16】
- **OA 草稿不持久化（#8③）**：「保存草稿」此前只写 localStorage（/oa/my 看不到、换设备/清缓存即丢）。
  现在草稿落服务端（`oa_instance.status='draft'`，与正式单据同表）：
  `POST /oa/instances/draft`（不校验必填，序号/公式照常归一）· `POST /oa/instances/{id}/submit-draft`
  （完整校验后原地转正）· `DELETE /oa/instances/{id}`（仅本人，走回收站）；
  「我的申请」新增草稿页签 + 继续填写 / 提交草稿 / 删除草稿；`ApplyForm` 支持 `?draftId=` 深链续填；
  越权口径：他人草稿不可见、提交/删除 403。
  【提交源：线上反馈 FB202612150008 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:33:18 · 链接：https://portal.hmvic.cn/feedback/8】

### Changed

- **流程处理后台干预（#16③）**：「详情」动作对**所有行**开放（此前非流转中单据操作列显示「-」，
  管理员无法查看流转详情）——抽屉复用 `GET /oa/instances/{id}` + 实例快照
  （表单回显 / 流程图 / 时间线）；改派 / 拉回 / 强制结束 / AI 异常分析仍仅限流转中单据。
  【提交源：线上反馈 FB202612150016 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:39:33 · 链接：https://portal.hmvic.cn/feedback/16】
- 测试：新增 `test_seed_flow_fallback.py`（6 用例：兜底对齐/组织回落/无映射保持/有效节点不动/补建/创建路径）
  与 `test_oa_draft.py`（3 用例：草稿全生命周期/越权/表单闸门）；OA 与审批引擎既有测试全绿。

---

## [0.59.1] - 2026-12-16

> **线上反馈第四批（#21① 处置单设备源）**：处置与设备台账两本账割裂的根治 ——
> 处置单新增「资产来源」维度，设备也能走处置审批闭环。#21④（工装借还）仍待产品定粒度。

### Added

- **处置单资产源维度（`ast_disposal.asset_kind`）**：处置对象可以是**固定资产或设备台账**
  （迁移 `b12b3c4d5e6`，存量行默认 `asset` 不回填）。入参 `assetKind`（`asset|equipment`），
  `assetId` 按 kind 多态指向；设备源校验：设备不存在 `97010`、已报废 / 有未完结处置单 `97001`；
  设备无折旧账 → `netValue` 为 null（不拿原值冒充净值）。列表 `filters[asset_kind]` + 出参 `assetKind`。
  【提交源：线上反馈 FB202612160003 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/21】
- **处置完成回写设备台账**：`complete` 按 kind 分派 —— 设备源回写 `ast_equipment.status`
  （报废 → `scrapped`，调拨 → `idle`）并同步资源注册表；固定资产行为不变。
  【提交源：线上反馈 FB202612160003 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/21】

### Changed

- **删除守卫双向补齐**：有未完结处置单的**设备**不可删除（`DELETE /asset/equipments/{eid}` → `97001`，
  此前只有固定资产侧守卫）；固定资产详情的关联处置列表按 `asset_kind='asset'` 过滤（多态 id 不串账）。
- 前端处置单页：表单新增「资产来源」选择（**换源清空已选对象**——`asset_id` 多态列，
  两类 id 会互相指错）；列表新增来源列 + 检索来源过滤；详情抽屉新增来源字段；
  设备候选（`useEquipmentOptions`）排除已报废。测试：`test_asset_finance.py` 新增
  设备源全链用例（创建/重复守卫/删除守卫/审批链/完成回写/报废后再处置拒绝）。
  【提交源：线上反馈 FB202612160003 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/21】

---

## [0.59.0] - 2026-12-16

> **线上反馈第三批（新增反馈 #30–#32）**：全站数据表「视图个性化」、资源总控中英文统一、
> NDA 关联访客单下拉。#33/#34（导航结构调整）已回计划、作为专门批次排期。

### Added

- **全站数据表视图个性化（列显隐 + 列宽，按用户持久化）**：集成点在 `ResponsiveTable`
  —— `ListTable` 与 `LedgerPage`（20+ 台账）都走它，**全站数据表自动获得、页零改动**。
  分页条右下角新增「列设置」齿轮：勾选显示列 + 输入列宽（60–1200px），「恢复默认」一键还原；
  隐藏列在窄屏卡片模式同样生效；最后一列禁止隐藏（表格不允许全空）。
  持久化走既有用户偏好（`PUT /admin/prefs`）：key = `cols.<路由路径>`（数字段归一 `#`，
  详情页跨实例共享；超 32 字符回落 djb2 哈希），value = 紧凑 JSON `{"h":[],"w":{}}`。
  新增 `useColumnSettings` 纯函数 + 11 个单测。
  【提交源：线上反馈 FB202612160013 · 提交者：蒋侃（项目建设部） · 时间：2026-12-16 13:36:42 · 链接：https://portal.hmvic.cn/feedback/31】

### Fixed

- **资源总控语言不统一**：11 个列头全部补 `labelKey`（此前回退英文 prop 名，如 `legacyCode`/`nextCalibrationDate`）；
  计量结论枚举（待检/合格/准用/停用）接入 i18n——列表徽标、详情抽屉、器具子表三处同源；
  中英键集同步（`asset.resource.field.instrument_count` + `asset.resource.metrology.*`）。
  【提交源：线上反馈 FB202612160012 · 提交者：蒋侃（项目建设部） · 时间：2026-12-16 13:33:36 · 链接：https://portal.hmvic.cn/feedback/30】
- **NDA 签署「关联访客单」是手填数字**：`el-input-number` 要求用户知道来访单 id（「选择数字」观感根因）；
  改为可搜索下拉（打开弹窗加载最近 100 条，选项 = 单号 · 姓名 (单位)），可清空；
  无数据显示 Element Plus 本地化「无数据」而非数字。
  【提交源：线上反馈 FB202612160014 · 提交者：杜庆丰（信息化） · 时间：2026-12-16 14:50:36 · 链接：https://portal.hmvic.cn/feedback/32】

---

## [0.58.2] - 2026-12-16

> **线上反馈批量整改（第二批：P1 主体）**：质量门禁四处失效（未检先验/缺料齐套/ECN 不冻结/NCR 绑错单）、
> EHS 与发运数值校验、库存台账污染、保养工单空表单与状态机、低库存与数值越界扫描、全局错误边界。
> 逐单处理计划见各反馈单的 plan 回复；修复答复按「说明/时间/版本」三要素回写各反馈单。

### Security

- **外协未检先验硬闸门**：`accept` 边新增守卫——按外协单号反查来料检验单（回厂联动同口径），
  未建检 / 未判定 / 判定不合格（处置非让步接收）一律 69004 阻断；验收结论选「待检」同样拒绝。
  成本入账挂在验收上，闸门即成本闸门。
  【提交源：线上反馈 FB202612150013 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:36 · 链接：https://portal.hmvic.cn/feedback/13】

### Fixed

- **ECN 批准后冻结在制工单**：`on_change_approved` 从「只打异常标记」升级为 `in_progress` 工单
  自动置 `frozen`（发 `DocumentStatusChanged`，冻结后禁编辑 + refs 禁引用）；`pending` 维持标记
  （状态机无 pending→frozen 边，开工前复核由标记+通知承担）。
  【提交源：线上反馈 FB202612150013 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:36 · 链接：https://portal.hmvic.cn/feedback/13】
- **缺料仍标齐套**：`confirm` 边新增守卫——缺件清单非空阻断（69004）；齐套态 PUT 拒绝再写非空
  缺件清单（69002，要改先走「标记缺件」边）。
  【提交源：线上反馈 FB202612150013 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:36 · 链接：https://portal.hmvic.cn/feedback/13】
- **NCR 绑错检验单**：E09 自动建单增加 `result == 'fail'` 前置（先填处置再判「合格」不再建单）；
  手工建/改 NCR 且 `sourceType='inspection'` 时校验来源单存在（91003）、零件号一致、
  判定合格的单拒绝（91004）。
  【提交源：线上反馈 FB202612150013 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:36 · 链接：https://portal.hmvic.cn/feedback/13】
- **EHS 脏数据入库**：烘箱记录日期/温度/时长必填且温度 ≥0、时长 >0；环境湿度 0–100、粉尘/噪声/照度 ≥0、
  记录日期必填；能耗用量 ≥0、记录日期必填；危化品库存/安全库存与废弃物数量 ≥0；
  烘箱/环境「确认」边必须给结论（空结论不得锁成证据）。
  【提交源：线上反馈 FB202612160008 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:47 · 链接：https://portal.hmvic.cn/feedback/26】
- **发运全负数入库 + 项目数字框**：`projectId` 改远程选择器（refs 新增 `project_id` 类型：存在 +
  非 cancelled/closed）；数量/重量/件数 ≥0 显式拦截。
  【提交源：线上反馈 FB202612160008 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:47 · 链接：https://portal.hmvic.cn/feedback/26】
- **数据质量「立即扫描」无效**：新增 `value_range`「数值越界」扫描类（EHS 烘箱/环境/能耗 + 发运
  存量越界行，写入留痕并进当前风险计数）——前 8 类全是日期型，数值脏数据 0 检出是覆盖缺口。
  【提交源：线上反馈 FB202612160008 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:47 · 链接：https://portal.hmvic.cn/feedback/26】
- **营收分析「截止 yesterday」**：真实机理是 KeepAlive 冻结默认日期（代码默认=今天，页签是旧打开日）。
  `RevenueBoard` 增加 `onActivated`：截止日早于今天则推进并重载。
  【提交源：线上反馈 FB202612160008 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:47 · 链接：https://portal.hmvic.cn/feedback/26】
- **库存台账污染**：出入库数量/单价放开静默钳位、保存时按字段显式报错（-5 曾变 0.01 入库）；
  出库单自动带出**最近一次有价入库单价**（`/asset/items/all` 新增 `lastInPrice`，档案价为 0 不再出库金额=0）。
  【提交源：线上反馈 FB202612160004 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:41 · 链接：https://portal.hmvic.cn/feedback/22】
- **盘点账面数恒 0.00**：新增 `GET /asset/stock-available`（与盘点/出库校验同一函数），选存货/换库位
  实时回显账面数；实盘负数显式拦截（不再钳 0）。
  【提交源：线上反馈 FB202612160004 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:41 · 链接：https://portal.hmvic.cn/feedback/22】
- **工具借还倒挂日期 + 状态口径**：`ToolLoanIn`/`PrototypeLoanIn` 校验应归还 ≥ 领用（422）；
  前端借还表单禁选过去日期；列表状态按读时逾期口径显示「已逾期」（与 counts/接口一致，行操作不变）。
  【提交源：线上反馈 FB202612160004 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:41 · 链接：https://portal.hmvic.cn/feedback/22】
- **跌破安全库存无通知**：新增 `low_stock` 扫描类（每日 08:00 随全量扫描，留痕 + 通知 `mc_warehouse`，
  幂等键同日不重复）。
  【提交源：线上反馈 FB202612160004 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:41 · 链接：https://portal.hmvic.cn/feedback/22】
- **保养工单空表单/负费用/倒挂日期**：设备/类型/内容必填、费用 ≥0、创建与编辑入口拦倒挂日期
  （此前守卫只挂 complete 边 → 「完成」按钮被永久置灰）；「完成」按钮卡死随根因消除。
  【提交源：线上反馈 FB202612160002 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/20】
- **保养与设备状态零联动**：开始保养 → 设备台账置 `maintenance`，完成 → 回 `idle`
  （非 critical 尽力而为，失败 SAVEPOINT 隔离留日志）；设备状态改「故障」立即生成 fault 预警
  （幂等）并通知设备管理员岗。
  【提交源：线上反馈 FB202612160002 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/20】
- **成本看板被负数/待作业污染**：保养成本只聚非负费用；转台工时只计已开工/已完成
  （「待作业」计划工时不再计入）。
  【提交源：线上反馈 FB202612160002 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/20】
- **软件许可负值**：席位数/费用 ≥0（0.37.0 词表里的 fault 预警类型补上了生成方）。
  【提交源：线上反馈 FB202612160003 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:39 · 链接：https://portal.hmvic.cn/feedback/21】
- **整站白屏放大器**：`main.ts` 注册全局 `errorHandler`——渲染期未捕获异常不再卸载整棵组件树，
  console 留完整堆栈 + 页顶可见提示（i18n 文案、令牌配色），刷新即恢复。
  【提交源：线上反馈 FB202612150008 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:33 · 链接：https://portal.hmvic.cn/feedback/8】

### Added

- `fieldspec.Field` 支持 `min`/`max` 闭区间（`GET {path}/meta` 下发，台账数字控件同步限界；
  服务端为权威校验）——一处改、模型中心 20+ 台账受益。
- refs 新增 `project_id` 引用类型（按 id 引用项目的例外口径，状态阻断同 `project`）。
- 扫描类型 8 → 10：`value_range`（数值越界）+ `low_stock`（低库存预警）；BI/QC `live` 同步 10 类。
- `refs.options` 降级路径补 `logger.warning`（「下拉为空」不再是排查黑洞）。

### Changed

- 保养工单/软件许可/发运/EHS 各台账的写入校验收紧（见 Fixed 逐条）；存量脏数据由 `value_range`
  扫描兜底检出，不静默清洗。

---

## [0.58.1] - 2026-12-16

> **线上反馈批量整改（P0 全部 + P1 首批）**：审批「无人可审 ≠ 自动通过」fail-closed 闸门、
> 九个自管域单据卡审批的时序 bug、成本看板预算/实际混加口径、报工/授权/巡检闭环缺口。
> 逐单处理计划见各反馈单的 plan 回复；反馈闭环规则（CHANGELOG 归因 + 最终修复答复三要素）
> 已固化进 `CLAUDE.md`「线上反馈闭环流程」。

### Security

- **审批引擎 fail-closed（P0 安全漏洞）**：流程节点解析不到任何审批人且定义配置
  `approverEmptyAction=block` / `handlerEmptyAction=block` 时抛 **70007** 阻断提交，
  杜绝「安全员角色无成员 + 部门无负责人 → 高风险吊装/动火 0 秒自动通过」。
  USER/ROLE 解析为 0 人的**静默跳过**路径现在必写 `auto_pass` 时间线（放行必须可审计）；
  抄送（cc）节点不受 block 约束。错误码 `70007 APPROVAL_NO_APPROVER` 双侧登记。
  【提交源：线上反馈 FB202612160001 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:37 · 链接：https://portal.hmvic.cn/feedback/19】
- **作业申请安全底线修复**：种子对已存在模板执行「只增不改」修复——补齐生产 schema 缺失字段
  （吊装索具/重量/安全措施/应急联系人/电话等，此前种子永不更新旧模板导致详情关键字段全空白）、
  合并数值下限、补建缺失流程定义、给已存在定义补 block 策略、修复表单→流程绑定。
  四类作业申请模板（新装 + 存量）默认 `block`。
  【提交源：线上反馈 FB202612160001 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:37 · 链接：https://portal.hmvic.cn/feedback/19】
- **作业申请数值边界**：OA 数值字段支持 `props.min/max`（服务端 `_validate_value` 强制 + 前端
  `el-input-number` 限界）；吊装物重量/作业高度种子声明 `min=0.01`，负重量不再入库。
  【提交源：线上反馈 FB202612160001 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:37 · 链接：https://portal.hmvic.cn/feedback/19】

### Fixed

- **单据卡审批时序 bug（9 处，P0-2 同口径）**：销售报价 / 任务立项 / 合同 / 报告签批 / 结算 /
  开票 / 采购申请 / 采购合同 / 招标定标统一改为**先置 approving 再开实例**——实例在 `start()` 内
  同步走完（节点全部 auto_pass）时，`ApprovalCompleted` 回写不再被状态守卫丢弃，
  修复「工作台显示已通过、业务列表永久卡审批中」的撕裂。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- **报告上传 / 财务结算任务下拉全空**：`item-options` 不再要求 `report_no` 预先发放，
  编号改为上传时**懒发放**（委托派生条目、提交后才勾「需要报告」的条目不再死锁），
  打通「报告 → 签章 → 任务完结 → 结算」链条。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- **客户下拉混入供应商**：`CustomerSelect` 默认传 `partnerType=customer`（合同/报价/项目/
  人员备案/账号/营收六处使用方一次修复）。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- **报价负单价静默归零 / 模板 `<p>` 标签**：数量与单价输入放开钳制、保存时按行显式报错
  （数量必须 > 0、单价不能为负）；模板带出的富文本默认渲染态展示，可切「编辑源码」。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- **委托派发后找不到生成的任务**：派发即后端建任务草稿；委托行新增「查看任务」动作、
  详情抽屉任务编号可点击直达（此前生成后无任何入口）。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- **成本看板预算与实际混加**：`/modelcenter/views/resource-cost` 与 `/bi/cost` 的
  `byPeriod` / `topProjects` 改为报价基线与实际成本**分列**（topProjects 增 `variance`，
  按实际排序），废除混合 `amount`——修复「376,000 基线 + 301,300 实际 → 677,300 合计」翻倍误判。
  【提交源：线上反馈 FB202612150009 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:33 · 链接：https://portal.hmvic.cn/feedback/9】
- **全员无法报工的可发现性**：工时任务下拉空态明示口径（仅「进行中」且已关联合同的任务可报工，
  草稿需先提交立项）；填报行 1265px 按钮横向溢出 → ≤1439px 降级两列布局、操作组可换行。
  【提交源：线上反馈 FB202612160006 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:44 · 链接：https://portal.hmvic.cn/feedback/24】
- **人员授权不拦过期日期**：新建/编辑/提审三入口统一校验 `valid_to ≥ 当天`、`valid_from ≤ valid_to`
  （10001 显式报错）；编辑弹窗失效时间禁选过去日期；列表/详情日期显示格式化（不再裸显 ISO 串）。
  【提交源：线上反馈 FB202612160006 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:44 · 链接：https://portal.hmvic.cn/feedback/24】
- **安全巡检完成率超 100%**：旧口径「近 30 天记录数 ÷ 执行中计划数」量纲不一致（实测 4÷3=133.3%）；
  改为按各计划 `cycle_days` 折算应巡次数、逐计划封顶后汇总（恒 ≤ 100%），KPI 卡显示「已完成/应巡」次数。
  【提交源：线上反馈 FB202612150011 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:35 · 链接：https://portal.hmvic.cn/feedback/11】
  【提交源：线上反馈 FB202612160006 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:44 · 链接：https://portal.hmvic.cn/feedback/24】
- **巡检隐患「KPI 3 条 / 列表 2 条」**：隐患实际已生成，根因是提交后隐患列表不刷新 + 页签懒加载
  缓存陈旧——提交回调同步刷新隐患列表与计数；`parse_items` 兼容 `name/desc` 等键名别名
  （脚本直造数据不再产生空描述隐患）。
  【提交源：线上反馈 FB202612160006 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:44 · 链接：https://portal.hmvic.cn/feedback/24】
- **巡检计划表头被操作列遮挡**：列宽合计压至 ~1010px，常见桌面内容区（1265px 视口）不再横向滚动。
  【提交源：线上反馈 FB202612150011 · 提交者：王建新（项目建设部） · 时间：2026-12-15 23:35 · 链接：https://portal.hmvic.cn/feedback/11】

### Added

- **工单成本行核价**：`POST /project/costs/{cid}/price`（权限沿用 `project:cost:edit`，审计
  `project_cost_price` 记 old→new）——工单完工自动生成的 0 元「待核价」行获得核价通道
  （仅 `work_order` 行；报价基线仍严禁改动），可重复核价纠错；成本归集台账操作列新增「核价」动作与弹窗。
  【提交源：线上反馈 FB202612160007 · 提交者：王建新（项目建设部） · 时间：2026-12-16 00:45 · 链接：https://portal.hmvic.cn/feedback/25】
- OA 表单数值字段 `props.min/max` 校验（设计器/种子可声明，服务端 `_validate_value` 强制）。

### Changed

- 作业申请四类流程定义 options 增加 `approverEmptyAction/handlerEmptyAction = block`（安全底线；
  存量定义由种子修复补上）。**部署后须跑一次种子**（`python -m app.seeds.init_data`）使存量
  模板/定义获得修复。
- `/modelcenter/views/resource-cost` 与 `/bi/cost` 出参：`byPeriod` 行改为 `{period, baseline, actual}`
  （废除混合 `amount`）；`topProjects` 行改为 `{…, baseline, actual, variance}`。
- 安全巡检看板 `completion` 出参新增 `expectedCount`（应巡次数），`doneCount` 改为封顶后的完成轮次。
- **`test_batch_e_nav.py`**：0.58.0 在 `SysData` 下新增 `UploadSettings`（上传设置中心）菜单，测试里 `SysData` 子项期望列表未同步 → `test_zone_structure_and_dirty_repair` 失败。期望列表补 `UploadSettings`。

---

## [0.58.0] - 2026-12-16

> **全站统一上传设置中心**：所有文件上传的格式/大小集中管理 —— 总设置（`upload.global.*`）+
> 分项设置（`upload.<module>.*`，未设置继承总设置），18 个上传功能注册表 + 域内天花板
> （代码声明的安全/功能边界，交集语义，中心设置只能收紧不能突破）+ 环境变量回落。
> 反馈附件新增支持 html/htm（下载制 + nosniff，无内联 XSS 出口）；知识中心旧配置键兼容。

### Added

- `app/common/upload_policy.py` 全站上传设置中心：18 个上传模块注册表 + 解析链
  （分项 → 总设置 → 域内默认 → 环境变量 `UPLOAD_ALLOWED_EXT`/`UPLOAD_MAX_MB`）+ 天花板交集 + 大小硬上限
- 管理端点：`GET/PUT /admin/upload-settings`（总设置）、`GET /admin/upload-settings/policy?module=`
  （**仅登录**，各页面上传组件取 accept/上限）、`PUT/DELETE /admin/upload-settings/modules/{module}`（分项）；
  权限码 `admin:upload:list` / `admin:upload:edit`（登记于新菜单「上传设置」）
- 新管理页「系统管理 → 平台配置 → 上传设置」（`admin/UploadSettings.vue`）：总设置卡 +
  分项设置表（域内天花板 / 生效格式 / 生效大小 / 来源层 / 覆盖状态 / 配置与清除）
- 反馈附件域内集合扩 `html`/`htm`（是否放行由设置中心决定；`INLINE_TYPES` 不含 html →
  下载强制 `Content-Disposition: attachment` + `nosniff`，无内联渲染）
- `UploadFiles` 组件新增可选 `accept` prop；合同编辑页附件与两处 AI 识别输入改为从设置中心拉取
- `tests/test_upload_settings.py`：9 个回归用例（解析链 / 天花板交集 / 覆盖与清除 / 超界拒绝 /
  大小硬上限 / 权限 / policy 端点 / 反馈 html 端到端 / 知识旧键兼容）+ 注册表与模块常量同步守卫

### Changed

- 全站上传端点统一改从设置中心取参：合同附件 + AI 识别/风险审查、CRM 附件 + Excel 导入、
  OA 表单附件、知识库文档、报告文件、门户附件、AI 知识库附件、发票识别、计量证书（含旧证书导入）、
  数模资产文件（回落数模专用环境变量）、用户头像、站点 Logo/Favicon、任务进度照片 + 样品识别
- 固定集合模块（头像/Logo/Favicon/计量证书/CRM 导入）补 `default_ext`：零配置时保持原固定白名单，
  不被环境变量交集误删（如 svg Logo / ico Favicon）
- 系统管理区新增「上传设置」菜单（平台配置组，图标 Upload）

### Deprecated

- `knowledge.upload.allowed_ext` / `knowledge.upload.max_mb` 旧键降级为兼容回落
  （解析链：分项 → 旧键 → 总设置 → 域内默认）；知识中心设置页仍可用，新入口以「上传设置」页为准

## [0.57.4] - 2026-12-16

> **外部审计报告核实与缺陷修复**：部门重复编码 500、结项后 WBS 可改、项目名称与 ID 不一致、
> 创建接口返回 null、安全验证缺省静默不通过、结算 capabilities 与实现不一致、重复确认文案等。

### Fixed

- **H1 部门编码重复 500**：创建/修改部门前预检编码（含历史行），重复返回新业务码 `30018 ADMIN_DEPT_CODE_EXISTS`。
- **H2 已结项项目 WBS 只读**：`create/update/delete/progress/accept/submit/rollback/apply-template/autodocs/suggested-hours/generate-tasks`
  全部校验 `project.status != "closed"`，违规 99101。
- **H3 项目派生列一致性**：`customerId` / `managerId` / `deptId` / `contractId` 存在时名称一律从主数据派生
  （更新接口也覆盖伪造名称），无 ID 时才保留文本名。
- **H4 工时写入口径**：核实 `PUT /project-tasks/{id}` 不接受实际工时字段（仅 submit 写入）；提交弹窗预填建议工时改善体验。
- **M1 创建接口回传**：`POST/PUT /admin/depts`、`/admin/dict/types`、`/admin/dict/items` 返回完整对象（含 id）。
- **M2 安全隐患验证**：`pass` 改为必填（漏传返回 422，不再静默按不通过）。
- **M3 结算 capabilities**：绑定 `submit_from` 收窄为 `("rejected",)`，与 `/submit` 实现一致。
- **M4/M5/低项**：API Key 不存在改为统一 HTTP 200 信封；未知路由 404 也走统一信封；
  结算已确认后重复确认提示「客户已确认，无需重复操作」；种子首次安装创建默认仓库 `WH01`。
  【提交源：外部审计报告 audit_report.md · 提交者：外部审计 · 时间：2026-12-15】

- **核实说明**：H4 审计描述「PUT 可编辑 actualManHours」在当前代码不可复现（字段不在 `ProjectTaskIn`，已加回归用例锁定只读）；
  M6 或签作废路径已有 `test_add_sign_or_sign_interaction` 覆盖；其余高低优先级建议已按定位修复或保留产品口径。

---

## [0.57.3] - 2026-12-15

> **工作台「全站导航」紧凑横向布局**。

### Changed

- 「全站导航」由多列卡片改为**大分类独占一行**：`[大分类] <小分类> 导航1 导航2 …` 横向排列、自然换行，
  板块之间换行、板块内连续排布，大幅减少纵向高度。
  【提交源：用户截图反馈 · 提交者：杜庆丰 · 时间：2026-12-15】

---

## [0.57.2] - 2026-12-15

> 修复打开「项目工作台」菜单时因缓存旧项目 id 报「项目不存在」。

### Fixed

- **`McProjectWorkspace` 盲目信任 localStorage 缓存的项目 id**：从 `/modelcenter/workspace` 入口（无 `:id`）进入时直接 `router.replace('/modelcenter/projects/' + localStorage.bs.mcProjectId)`，一旦缓存指向已删除/不存在的项目（换库、清理演示数据后）立即报「项目不存在」并且页面空白。现在先拉项目列表校验缓存 id 仍存在，失效则清除缓存并落到列表第一个项目（无项目时不跳转）。

---

## [0.57.1] - 2026-12-15

> 修复 0.57.0 前端构建门禁失败（`pnpm scan:colors`）。

### Fixed

- **`meeting/pages/MeetingRoomEnter.vue` 硬编码色被 `scan:colors` 拦下**：`color: var(--bs-color-danger, #d03050)` 引用了**不存在的 token** `--bs-color-danger`（项目实际 token 为 `--bs-color-semantic-danger`）并带硬编码 hex fallback → `pnpm build` 在 `scan:colors` 步骤 exit 1，**前端镜像构建失败**。改为 `color: var(--bs-color-semantic-danger)`（亮/暗主题自动跟随）。

---

## [0.57.0] - 2026-12-15

> **SSO 联合认证（bizSys → MeetingRoom，单向票据 SSO）**：侧栏「流程与办公」分区新增「会议系统」入口，
> 登录用户点击后以一次性票据免登录跳转目标系统；目标系统侧按邮箱白名单自动建号。
> 设计与协议见 [`docs/sso-meetingroom-design.md`](docs/sso-meetingroom-design.md)。

### Added

- `auth/sso.py`：票据签发 / 验签（Redis `sso:mr:{jti}`，60 秒一次性、`GETDEL` 原子消费、`aud` 绑定防跨系统复用）；
  `POST /auth/sso/ticket`（仅登录）与 `POST /auth/sso/verify`（仅服务间，`X-API-Key` + 权限点 `auth:sso:verify`）。
- 错误码 `20023`–`20026`（`SSO_MEETINGROOM_DISABLED` / `SSO_TICKET_INVALID` / `SSO_VERIFY_UNAUTHORIZED` /
  `SSO_ACCOUNT_DISABLED`）双侧登记；权限点 `auth:sso:verify` 挂 API Key 菜单按钮子项。
- 系统设置新增「会议系统对接（SSO）」卡片：开关 / 目标地址 / 票据 TTL（sys_config `sso.meetingroom.*`，运行期生效）；
  服务凭证在 API Key 管理页签发（0.54.0），配置页不存秘密。
- 前端：「流程与办公」分区注入虚拟菜单（`useNavZones`，不入 sys_menu、零角色授权成本）+ `/meeting-room` 中间页
  （发票后新窗口打开，弹窗被拦截时降级手动按钮）+ i18n 中英。
- 测试 `backend/tests/test_sso_meetingroom.py`（开关 / 往返 / 一次性 / 权限隔离 / 撤销联动 / 配置校验）。

### Changed

- `/auth/me` 出参新增 `ssoMeetingEnabled`（侧栏入口注入依据）。

---

## [0.56.1] - 2026-12-15

> **反馈详情页布局修复**：右侧信息栏标签竖排挤压、左侧大片空白。

### Fixed

- 反馈详情右栏 `el-descriptions` 在 360px 侧栏中被长内容挤压，标签列塌成逐字竖排；为描述表设置固定标签宽
  （96px + `nowrap`）并允许内容折行，长 User-Agent 不再撑坏表格。
- 将「回复编辑器」从左栏下方空白区移到主栏处理轨迹之后，左右两栏高度更均衡、页面不再出现大片无意义留白。
  【提交源：用户截图反馈 · 提交者：杜庆丰 · 时间：2026-12-15】

---

## [0.56.0] - 2026-12-15

> **反馈系统简单 CI 闭环（持续改进）**：开发者修复后只标记「已处理」待验证，由提交人确认关闭或复议重开；
> 开发者不能再绕过提交人直接关闭。无迁移。

### Added

- **提交人验收闭环**：
  - 新端点 `POST /feedback/feedbacks/{fid}/confirm`（提交人确认已解决：`resolved` → `closed`，记录 `verify` 回复）；
  - 新端点 `POST /feedback/feedbacks/{fid}/reopen`（提交人复议重开：`resolved` / `closed` → `open`，必须填复议说明，记录 `reopen` 回复）；
  - 详情出参新增 `canConfirm` / `canReopen`；确认后通知开发者，复议重开后通知开发者/指派人重新处理；
  - 前端详情页在「已处理」状态显示验证卡片（确认已解决 / 未解决复议重开），已关闭也保留「复议重开」入口；
  - `resolved` 中文标签改为「已处理」（待验证），新增回复类型标签「用户确认 / 用户复议」。
- 新增 `backend/scripts/feedback_api.py resolve`：以开发者身份回复 fix 并标记「已处理」，等待提交人确认/复议。

### Changed

- 开发者 `triage` 与 `reply.nextStatus` **禁止直接设置 `closed`**（返回 66002），状态机 `open/in_progress` 不再直接流转 `closed`；
  `closed` 只能由提交人确认解决进入；提交人可从 `resolved`/`closed` 复议重开为 `open`。
- 后端 `resolved` 状态文案改为「已处理」；开发者定级面板 / 回复编辑器的下一状态选项隐藏 `closed`。

### Fixed

- 反馈修复后由开发者直接关闭、提交人无法复议的问题。

---

## [0.55.1] - 2026-12-15

> **WBS 甘特图显示修复 + 反馈 API 工具**。

### Added

- 新增 `backend/scripts/feedback_api.py`：开发环境通过 API Key（`X-API-Key`，读取 `backend/.env` 的
  `FEEDBACK_API_KEY`，不入库）拉取线上反馈、查看详情、以开发者身份回复 / 定级 / 完结；
  支持 `list / show / reply / triage / close`。

### Fixed

- **模型中心 WBS 页签甘特图不显示**：工作台 `.ws-gantt` 容器未设置高度，`ProjectGantt`
  的 `height: 100%` 退化为 0，页面只剩图例与下方信息表；修复为容器显式高度 `360px`。
  【提交源：线上反馈 FB202612150001 · 提交者：系统管理员（综合管理部） · 时间：2026-12-15 11:24:06】

---

## [0.55.0] - 2026-12-15

> **WBS 反馈整改（蒋侃 4 条反馈）**：里程碑完善、负责人关联系统账号 + 操作权限、
> 工时日报自动统计 + 建议工时、工序更新履历。迁移 `a12b3c4d5e6_wbs_feedback.py`。
> 反馈来源：线上反馈系统（https://portal.hmvic.cn）。

### Added

- **里程碑页签完善**：新增「负责人」「实际完成」「完成状态」列；完成状态按实际完成日期与计划完成日期对比，
  或未完工是否已过计划完成日，显示 **绿（超前）/ 黄（按期）/ 红（延期）**（`completionStatus`）。
  【提交源：线上反馈 FB202612150005 · 提交者：蒋侃（项目建设部） · 时间：2026-12-15 12:50:06】
- **工时日报自动统计**：按 WBS 工序自动汇总流转记录 —— 开始时间（接收/进度）、结束时间（提交完工）、
  人员 / 设备 / 合计消耗工时、提交人、退回次数、来源（模板 / 手工插入），并展示**建议工时**；
  后端新增 `PUT /project/project-tasks/{tid}/suggested-hours`（管理员 / 模型中心主任 / 项目经理可改）。
  【提交源：线上反馈 FB202612150003 · 提交者：蒋侃（项目建设部） · 时间：2026-12-15 12:06:56】
- **WBS 更新履历**：新增 `prj_task_change_log`（只追加业务履历）与 `GET /project/project-tasks/{tid}/change-logs`；
  新增工序、字段修改（含负责人/日期/进度/依赖等差异）、接收、进度、提交、回退、删除、建议工时修改全部留痕；
  WBS 列表「最近更新」显示最近一次任何更新，行操作新增「更新履历」明细弹窗。
  【提交源：线上反馈 FB202612150002 · 提交者：蒋侃（项目建设部） · 时间：2026-12-15 11:53:04】
- **WBS 负责人账号联动**：新增/编辑工序时负责人改为系统账号下拉选择，后端按账号派生姓名；
  手工填写不存在/重名账号返回 `99126`（不再接受自由文本姓名）。
  【提交源：线上反馈 FB202612150004 · 提交者：蒋侃（项目建设部） · 时间：2026-12-15 12:45:09】

### Changed

- **WBS 行操作权限收口**：管理员、模型中心主任、项目经理（具备 `project:edit` / `project:progress:edit`）
  才显示插入 / 编辑 / 删除与接收 / 进度 / 提交 / 回退操作；普通账号仅可查看与查看更新履历。

### Fixed

- 对应线上反馈：FB202612150005（里程碑页面完善）、FB202612150004（人员权限设置-WBS 操作）、
  FB202612150003（工时日报自动统计）、FB202612150002（更新履历）。
- 新增错误码 `99126 PROJECT_TASK_OWNER_INVALID`，前后端双侧登记。

---

## [0.54.0] - 2026-12-15

> **后台 API Key 管理** —— 发放可配置权限 / 频率 / 有效期的 API Key，用 `X-API-Key` 调用接口，并记录调用历史。
> 迁移 `z2b3c4d5e6_api_keys.py`。

### Added

- **API Key 发放与管理**（系统管理 → 组织与权限 → API Key 管理，`/admin/api-keys`）：
  - 发放时生成 `bsk_` 前缀随机密钥，**数据库只存 sha256 哈希与可见前缀**，明文只在创建 / 重置响应中显示一次；
  - 可配置 **接口权限**（权限码多选，支持 `prefix:*` 与 `*` 通配；非超管只能授予自己拥有的权限）、
    **调用频率**（每分钟 / 每天，0 = 不限）、**过期时间**、归属账号、停用 / 启用、重置密钥；
  - API Key 使用独立授权，不继承归属账号的角色；`*` 权限才享有超管旁路；
  - **调用历史**：记录每次调用的方法 / 路径 / 状态码 / 耗时 / IP / UA / traceId（`sys_api_key_call_log` 只追加），
    列表页抽屉可分页检索；同时回写最近调用时间与 IP。
- **API Key 认证**：请求头 `X-API-Key: bsk_...` 即可访问任意已授权接口（无需用户名密码 / JWT），
  无效 / 停用 / 过期返回 `20021`，频率超限返回 `20022`（HTTP 429）。
- 权限码 `admin:api_key:{list,create,edit,delete}`；新菜单 `menu.apiKeys`；删除走回收站。
- 新错误码 `20021` / `20022` / `30016` / `30017`，前后端双侧登记。

### Security

- API Key 明文不落库、不写审计 detail、不在列表 / 详情回显；重置后旧密钥立即失效。
- 归属账号被停用 / 锁定 / 删除后，其 API Key 立即不可用；停用 Key 与过期 Key 一律拒绝。
- 调用历史表属合规留痕：不清空（`RETAINED_AUDIT_TABLES` + `PURGE_PROTECTED_TABLES`），无改删端点。

---

## [0.53.1] - 2026-12-15

> 修复 0.53.0 种子幂等性回归：已修复/已配置成角色节点的流程复跑 seed 会撞唯一键。

### Fixed

- **`init_data.py::_repair_user_nodes` 非幂等**：查询节点时带了 `approver_type == "USER"` 过滤，节点被兜底改为 `ROLE super`（或管理员改成角色/组织节点）后再次执行 seed 会误判「节点缺失」→ `INSERT approval_node` 撞 `uq(definition_id, seq)`（1062），seed 中断。改为按 `(definition_id, seq, deleted=0)` 查找，非 USER 节点直接跳过（不动管理员配置）。

---

## [0.53.0] - 2026-12-15

> **删除安全 + 全流程整改 + 引用选择器 + 反馈附件** —— 删除变成「先评估、再确认、可恢复」；
> 线上全流程测试暴露的 P0/P1/P2 问题集中修复。

### Added

- **删除安全三步**：
  - 新增 `DELETE ?dry_run=1` 删除预演：只评估「谁还在引用这一行」，一个字节都不写；
  - 前端 `useDangerDelete` + `DangerDeleteDialog` / `DangerZone`：删除前弹窗列出关联影响并强制勾选确认；
  - 列表行操作默认隐藏删除按钮，有详情页的删除统一移到详情 / 抽屉底部，减少误操作；
  - 删除仍进回收站，保留期内可恢复。
- **回收站保留期**：可选 **30 / 90 / 180 天**（非法值报 30015）；每日 03:20 定时任务自动彻底删除超期条目。
- **通用引用候选** `GET /modelcenter/ref-options?ref=&q=`：模型中心台账的项目 / 人员 / 供应商 / 零件 / 刀具 /
  设备 / 数模资产 / 排程方案 / 工单等引用字段全部改为下拉选择（按名称搜索），不再手填内部编码。
- **项目表单负责人 / 部门选择器**：项目经理与部门改为选择器并同时保存 ID 与名称；套用工艺模板可选默认负责人。
- **反馈附件支持常见文档**：除截图外可上传 PDF / Word / Excel / PPT / txt / md / csv（≤20MB），
  反馈详情中图片看缩略图、文档可点击下载。
- **新建弹窗自动编号提示**：台账页新建时提示「保存后自动生成单号」。

### Changed

- 项目已结项后只读；状态变更统一走状态机；评审关闭必须选择结论。
- 项目成本汇总 `total` 改为实际成本，并返回 `variance` / `baselineByType` / `actualByType`。
- 数模资产首版不再要求「变更原因」，仅在升版（父版本非空）时必填。
- 流程状态机错误文案优先使用本流程自己的动作名与中文状态，减少串台。

### Fixed

- 全流程测试 P0/P1 整改：生产种子审批节点兜底、审批提交状态竞态、WBS 自动工单 / 检验单据、
  项目状态与 WBS 进度联动、模板排期异常、WBS 实际金额、collation 混合导致的数据质量诊断跳过、
  评审结论、变更批准联动、数模文件确认入链校验、证书复核前端路由重名。
- 全库字符集排序规则统一为 `utf8mb4_unicode_ci`（迁移 `x2b3c4d5e6_unify_collation`）；
  评审结论改为关闭时必填（迁移 `y2b3c4d5e6_review_conclusion`）。

### Security

- 删除前必须完成关联影响评估与勾选确认；回收站保留期设置只接受 30/90/180 天，
  超期清理由服务端定时任务执行并留审计。
- **删除安全细节补充**：后端 `app/common/impact.py` 复用数据质量 `ORPHAN_CHECKS` + 补充规则计算关联影响；
  `DELETE` 带 `dry_run=1` 时由 `recycle.track()` 返回 `{dryRun, impact}`；台账 / 项目 / 合同 / 客户 / 反馈 / 报价单 /
  资产库存采购人事等页面删除收进详情底部 `DangerZone`，无详情页的列表以 `dangerRequest` 兜底。


## [0.52.0] - 2026-12-15

> **工作台自定义看板 + 文档查看器 + 授权对象选择器** —— 让用户自己搭工作台、让常见文件有对应查看器。
> 纯前端 + 2 个只读端点（无迁移）。

### Added

- **工作台自定义看板**（`workbench/boards.ts` + `datasets.ts` + `BoardsEditor.vue`）：
  - 用户可建 **1–6 个看板**，每个看板放最多 12 张**卡片**，卡片可调宽度（1/3 · 1/2 · 2/3 · 整行）与顺序；
  - **数据集目录**：既有 14 个工作台卡片 + **8 个新的业务数据集**（逾期工序 / 待接收工序 / 计量预警 /
    未关闭评审 / 待签收发运 / 近期访客 / 库存预警 / 设备预警），**每行带深链**，点一下跳到对应内容；
  - 无权限的数据集不出现在目录里，看板也不渲染没权限的卡片；
  - 落用户偏好 `dash.index` + `dash.<看板 id>`（**每个看板一个键**，单值不超过 1024 字符）；
    老用户的 `prefs.dashboard` 自动迁成默认看板，不丢顺序。
- **收藏夹拖动排序**：侧栏「我的常用」支持拖动调整顺序（与标签栏快捷条同一份数据、同一套口径）。
- **文档查看器**（`knowledge/preview.py`）：Word / Excel / PPT / CSV 渲染成**带版式的 HTML 片段**
  （标题 / 段落 / 加粗斜体 / 列表 / 表格，**全部文本已转义**）；**PDF 交给浏览器原生查看器**；
  纯文本类仍是文本。**pptx 直接解 zip 读幻灯片 XML，不引入新依赖**。
- **授权对象选择器**：`GET /knowledge/permission-options?type=user|role|dept`（挂 `knowledge:document:share`，
  不要求管理员权限）—— 文档「权限与分享」里的「对象」不再是**手填数字**，改成远程搜索选人 / 选角色 / 选部门。

### Changed

- 知识库预览出参新增 `kind=pdf` / `kind=html` 与 `html` 字段；前端抽屉按 `kind` 分派查看器
  （图片 / PDF 走 blob，**不能直连 `/raw`** —— 那不带 Authorization 头）。

### Security

- 预览 HTML 片段由服务端 `html.escape` 全量转义，只含语义标签（无 class / style / script），
  前端 `v-html` 渲染前已自证安全（有单测守「注入被转义」）。

---

## [0.51.0] - 2026-12-15

> **模型中心·项目中心** —— 把用户最看重的「项目工作台六页签 / WBS 甘特 / 运营看板」放回模型中心，
> 并补上 WBS 工序闭环（接收 / 提交 / 回退）。
> 1 个迁移（`w2b3c4d5e6_wbs_lifecycle`）· 4 个新列 · 4 个新页面 · 5 个新端点 · 1 个新错误码。

### Added

- **模型中心 → 项目中心**（菜单 `McProject`，排在模型中心第一位）：
  - **项目台账** `/modelcenter/projects`：编号 / 名称 / 类型 / 客户 / 密级 / 当前版本 / 状态 / 工序数 / 交期；
  - **项目工作台** `/modelcenter/workspace`（深链 `/modelcenter/projects/:id`）：**六页签**
    概览 / 报价 / WBS / 工时日报 / 里程碑 / 评审 —— 概览含合同信息（**只读引用** `ctr_contract`，带跳转链接）、
    闭环状态、今日进度与当前工序；
  - **运营看板** `/modelcenter/ops-board`：**工序视角** —— 在管项目 / 待接收工序 / 逾期未完成工序 / 负责人负荷；
  - **全景对照** `/modelcenter/atlas`：把旧系统 12 个模块的结构逐条列出，标明本系统落位与跳转
    （已对齐 / 整合到其它域 / 部分提供 / 缺口）。
- **WBS 甘特增强**：关键路径描边（橙）、今日线（红）、**前置连线**（按 `dependsOn` 画折线）、
  表格补「实际工时(人员/设备, h)」与「最近更新」列、行内「今日未更新」徽标。
- **WBS 工序流转**（对齐塑车云脑，UI 一致、底层仍是统一底座）：
  - `POST /project/project-tasks/{tid}/accept` 接收 / 开工（未开始·待接收 → 进行中，仅负责人 / 项目经理 / 超管）；
  - `POST /project/project-tasks/{tid}/submit` 提交完工（仅进行中；**前置工序必须全部完成**；
    **必须填报人员 / 设备工时**；→ 完成 + 进度 100）；
  - `POST /project/project-tasks/{tid}/rollback` 回退（本行回未开始、上一道回进行中，两边进度归零，必须填原因）。
  - 通知走 `common/notify.py`（统一底座），进度与日志仍走 `project/service.py::record_progress`（单一真相）。
  - **全流程自动触发**：工序提交完工时，按该行 `auto_docs` 声明**自动建下游单据**
    （工单 / 检验 / 发运，构造器幂等；未登记的类型返回 `pending` 不报错），出参 `autoDocs` 带回结果。
- 手工 WBS 行也能填 `wbsCode` / `phase` / `isCritical`（模板行之外也能标关键路径）。
- 错误码 `99125`（`PROJECT_WBS_FLOW_INVALID`）双侧登记。

### Changed

- `prj_project_task` 扩 4 列：`actual_man_hours` / `actual_cnc_hours` / `last_progress_at` / `last_progress_by`。
- 项目出参补模型中心扩列（`secrecyLevel` / `projectType` / `budgetManHour` / `budgetCncHour` / `currentRevision`）。
- 业务中心原有的「项目」页**保留不动** —— 项目中心只是同一份数据的第二个入口与另一种呈现。

### Security

- 工序流转资格：仅本行负责人、有 `project:edit` 的角色（项目经理 / 主任）或超管；
  客户门户账号不参与工序流转。

---

## [0.50.1] - 2026-12-15

### Changed

- 工作台「全站导航」改为**横向排列**：分区从左往右排、放不下自动换行
  （原来是三列自上而下堆叠），窄屏自动回落成单列。

---

## [0.50.0] - 2026-12-14

> **导航体验四件套 + 全站指南** —— 导航层级更分明、收藏夹可折叠、右侧「相关操作」智能感知、
> 工作台全站导航总览，并新增随版本维护的系统说明书。
> 纯前端改动（无迁移、无后端接口变更）。

### Added

- **全站指南**（`/guide`，侧栏左下角「反馈」下方入口，不占菜单）：
  - 内容源 `frontend/src/modules/guide/guide.md`（随代码入库、随版本更新），覆盖快速上手、
    各业务域、关键流程、权限角色、常见问题与附录（单号前缀 / 状态词表 / 常见错误码）；
  - 左侧自动目录（h2/h3）+ 顶部检索（按章节过滤并给出命中数）；
  - 自带极简 Markdown 解析（`markdown.ts`，**不用 `v-html`**：行内标记解析成 token 由组件渲染）。
- **右侧「相关操作」面板**：按当前页面智能给出「从这页出发最可能去」的页面（跨域），
  目标标题 / 图标 / 权限全部由菜单树派生 —— 无权限的目标自动不出现；可折叠，状态落本地；
  当前页没有相关操作时**整个面板不渲染**（不占位、不影响既有布局）；移动端走悬浮按钮 + 抽屉。
- **全站导航总览**（工作台第一行右侧）：一页列出所有分区、二级目录与页面链接。
- `relatedActions.ts` 路由 → 相关页面配置（40 条规则）与 `markdown.ts` 均有单测。

### Changed

- **导航层级**：顶级分区改为底色块 + 大一号字号 + 加粗 + 图标，当前分区加主色竖条；
  分区内下级整体右移并加左侧引导线；二级目录加粗次级色、叶子常规字号 —— 顶级与下级一眼可分。
- **收藏夹默认折叠**（只留一行标题 + 条数），手动开关，与分区手风琴互不排斥；
  桌面侧栏与移动抽屉共用同一个本地键 `bs.navFavCollapsed`。
- 工作台「我今天要做的」由整行改为 4 列、全站导航占 8 列（窄屏自动回落整行）。

---

## [0.49.0] - 2026-12-14

> **B6 校准证书复核 + 电子签名** —— 计量域最后一块缺口：证书复核接审批引擎，
> 通过写 B9 电子签名、驳回撤销效力。
> 1 个迁移（`v2b3c4d5e6_cert_review`）· 11 个新列 · 1 个新错误码。

### Added

- **证书复核状态机** `ast_calibration_cert`（`draft → approving → effective / rejected`），
  三条边全部 `engine_bound=True`（人工流转一律 `67007`）；流程绑定 `metrology_cert_review`
  （`pass_through=False`，定义随种子落库）。
- **`POST /asset/metrology/certificates/{cid}/submit`**（`asset:calibration:submit`）发起复核。
- **通过副作用**（`asset/metrology_flow_handlers.py::on_cert_approved`）：写复核人 / 时间 / 内容哈希
  + **B9 电子签名**（HMAC-SHA256，签与验共用 `metrology_service.cert_sign_payload`）；
  **复核人 ≠ 录入人**，违规整笔审批回滚（fail-closed，`97028`）。
- **驳回副作用**（`on_cert_rejected`）：写驳回意见；**最新版本**被驳回 → 器具停用 + 写停用原因
  + 资源计量状态回写 + 一条资源生命周期事件（旧版本被驳回不影响器具）。
- 证书出参新增 `status` / `statusText` / `reviewedBy` / `reviewedAt` / `reviewComment` /
  `rejectReason` / `signatureValid`（验签结果）。
- 错误码 `97028`（`METROLOGY_CERT_REVIEW_SOD`）双侧登记。

### Changed

- `ast_calibration_cert` 扩 11 列（状态 / 审批实例 / 驳回意见 / 复核痕迹 / 签名四件套）。
  **存量行回填 `effective` 但不写任何复核痕迹** —— 历史证书本来就在生效状态，不伪造复核记录。
- 前端证书库新增「复核状态」列与「提交复核」行操作（`draft` 才出现）。

### Security

- **归档即生效、复核是第二道眼睛**：建证书时 `_apply_cert` 已回写器具，复核**不是生效前置**
  （既有预警 / 自动停用闭环不受影响）；**驳回才撤销效力**，不做「驳回自动回滚器具日期」
  —— 那等于悄悄改历史。
- 复核签名按**秒口径**（MySQL `DATETIME(0)`），落库前先抹微秒，否则「签时有微秒、读回没有」必然验签失败。

---

## [0.48.0] - 2026-12-14

> **B5 收敛与现场作业** —— 旧校准台账收敛为只读归档、旧证书文件搬进统一附件、
> 资产标签二维码 + 扫码直达、资源扫码盘点。
> 1 个迁移（`u2b3c4d5e6_resource_check`）· 2 张新表 · 2 个新页面 · 2 个新错误码。

### Added

- **标签二维码 / 扫码直达**：
  - `GET /asset/resources/{rid}/qr` 返回 SVG（`image/svg+xml`，不过响应信封），
    载荷是**短链** `{对外地址}/asset/scan?code={业务编码}`；地址取 `ASSET_LABEL_BASE_URL` →
    `PORTAL_BASE_URL` → 请求地址，**刻意不读 Origin / Referer 头**。
  - `GET /asset/scan/{code}` 一物一档摘要（资源 + 关联器具 + 最新证书），**必须登录** ——
    资源台账含责任人 / 位置 / 部门，不提供免登录公开版。
  - 二维码生成收敛到 `app/common/qr.py`（`visitor/qr.py` 改为转出，入口不变）。
- **资源扫码盘点**：
  - `ast_resource_check`（`ZD` 取号）+ `ast_resource_check_item`：建单即**按范围快照**明细，
    范围建后不可改；`draft → counting → done`。
  - `POST /asset/resource-checks/{rid}/scan`：编码解析与扫码直达同一口径（统一码 / 旧码 / 别名），
    **重复扫幂等**、**范围外记 `extra`**、解析不到 `97026`；只有「盘点中」可扫码。
  - 结盘副作用（未盘到置 `missing` + 写资源生命周期事件 + 通知）挂在 `modelcenter/wiring.py`
    订阅上（写库 → critical，联动 32 → 33）。
  - 前端 `ResourceCheckList`（Ledger 九件套 + 明细/扫码抽屉）与 `AssetScan`（静态路由 `/asset/scan`）。
- **旧证书文件搬进统一附件**：`POST /asset/metrology/certificates/import-legacy`（批量，逐条 SAVEPOINT）
  与 `POST /asset/metrology/certificates/{cid}/import-legacy`；扩展名白名单 + 内容魔数与上传同口径，
  **原文件不删**（保留原始件，`legacy_file_path` 继续作审计线索），已有附件时幂等跳过。
- 错误码 `97026`（`RESOURCE_SCAN_INVALID`）/ `97027`（`RESOURCE_CHECK_INVALID`）双侧登记。

### Changed

- **旧校准台账 `ast_calibration` 收敛为只读归档**：建 / 改 / 删 / 导出 / 流转端点全部下线，
  只留 `GET /asset/calibrations` · `/counts` · `/{rid}` 三个只读端点（未回填的存量行仍查得到）；
  状态机 `ast_calibration` 与状态词表一并删除；前端孤儿页 `CalibrationList.vue` 与 `calibrationApi` 删除。
- **MES 计量守卫的旧表回落刻意保留**（只读不写）：迁移只回填了 `deleted = 0` 且 `asset_no` 非空的行，
  删掉回落等于对被整组跳过的机台**放开超期开工**（fail-open），与本仓合规闸门 fail-closed 的口径相反。
- `ast_resource_check` / `ast_resource_check_item` 登记进「一键清空」（子表在前）与
  `recycle.DELLETED_AS_ID_TABLES`。

### Security

- 扫码摘要**必须登录**：不出免登录公开版（那等于对外公开内部资产清单）。
- 标签二维码载荷是短链而非资源属性；对外地址只取服务端配置，**不采信调用方可控的请求头**。

---

## [0.47.0] - 2026-12-14

> **资源总控（B2）+ 资产合规（B3）** —— 把「一物一档 / 17 位统一码 / 别名」和
> 「检测登记拦截 / 影响追溯 / 证据包 / 安装验证 / 改装单」落到 bizSys。
> 2 个迁移（`s2b3c4d5e6_resource_master` / `t2b3c4d5e6_compliance_trace`）· 8 张新表 · 4 个页面 · 1 个新错误码。

### Added

- **资源总控（B2）**：
  - `ast_resource_code_seq`（7 段码段内流水，行锁取号）· `ast_resource_alias`（旧码 → 主码）·
    `ast_asset_category`（GB/T 14885-2022，**216 条种子**，`app/seeds/data/asset_categories.json`）。
  - **17 位统一码** `属性1-大类2-小类2-公司2-部门2-年份4-序号4`；`POST /asset/resources/{rid}/code`
    生成 / 重建，旧码自动登记别名；`/resources/aliases?q=` 反查。
  - **资源同步** `POST /asset/resources/sync`：物料 / 工具 / 工装 / 软件 / 危化品 / 样件 → 资源注册表（幂等）；
    `POST /resources/backfill-codes` 批量补码。
  - 前端「库存与资产 → 资源总控」：一物一档详情（生命周期事件 + 关联计量器具）、分类筛选、分类树抽屉。
- **资产合规（B3）**：
  - `ast_detection_task`（`DT` 取号）：登记「哪台设备何时出了哪份报告」，**登记即拦截**——
    设备停用 / 计量停用 / 校准超期 / 限用越界 → `97025`，**拦截尝试以 `blocked` 行落库**。
  - `ast_impact_trace` + `ast_impact_trace_item`（`YX` 取号）：按影响窗口自动带出已登记报告，判定
    无影响 / 需复测 / 部分影响。
  - `GET /asset/evidence/{rid}`：单台资源合规证据包（资源 / 器具 / 最新证书 / 期间核查 / 检测任务 / 追溯 / 安装验证）。
  - `ast_install_record`（`AZ` 取号，IQ/OQ/PQ）与 `ast_modification_order`（`GG` 取号，draft→approved→doing→done）
    走 Ledger 九件套。
  - **报告签章前置闸门**：`report/service.py::sign_seal` 先调 `assert_report_usable` ——
    已登记检测任务的报告，设备当前不合规时 `97025` 拒绝盖章。
- 前端 3 页：`MetrologyDetectionList` / `MetrologyImpactList` / `MetrologyLifecycleList`；
  菜单「计量与校准」共 13 页。
- 错误码 `97025`（`DETECTION_TASK_BLOCKED`）双侧登记。

### Changed

- 资源注册表新增统一码 / 别名 / 分类三块；`resource_code` 解析同时匹配 `code` 与 `legacy_code`。
- 角色 `metrology_admin` / `mc_equipment` 追加 `asset:resource` 前缀；`biz_user` 仍排除计量 / 资源域专业权限。
- 新增编号规则 `detection_task`（DT）/ `impact_trace`（YX）/ `install_record`（AZ）/ `modification_order`（GG）。

### Security

- 检测登记拦截尝试**必须留痕**：`create_detection` 先 flush `blocked` 行，router 在 `97025` 时提交事务再抛错。
- 报告签章闸门 fail-closed：设备停用 / 超期 / 限用越界时不得盖章。
- `资域智管系统/`（移植来源，**含真实人名**）加入 `.gitignore`，并新增 CI 红线闸门
  `git ls-files 资域智管系统` 非空即失败 —— 入库的只有脱敏后的 216 条分类树种子。

---

## [0.46.0] - 2026-12-14

> **资产计量 B1b：期间核查 / 测量不确定度 / 标准物质 / 量值溯源链** —— 补齐 0.45.0 的计量合规纵深。
> 1 个迁移（`r2b3c4d5e6_metrology_compliance`）· 8 张新表 · 5 个页面 · 2 类新扫描（CRM 临期 / 核查逾期）。

### Added

- **期间核查**：`ast_check_template`（方法模板，`MB` 取号）+ `ast_check_record`（`HC` 取号）；
  自动判定 `|实测-参考|/SDR`（<=0.8 合格 / <=1 偏离 / >1 不合格），偏差必须闭环
  （`PUT /check-records/{id}/close` 强制处置措施）。
- **测量不确定度**：`ast_uncertainty_record`（`BD` 取号）+ `ast_uncertainty_component`；
  A/B 类分量自动计算 `u_c` / `U` / 相对不确定度，状态机 `draft→reviewing→effective`
  （作废 / 恢复）；证书/器具关联走 `instrument_id`。
- **标准物质 CRM**：`ast_crm_batch` + `ast_crm_issue`（`CQ` 取号）；批次效期分级
  （7/30/90 天）、安全库存；领用**双人复核**（复核人 ≠ 领用人），通过才扣库存。
- **量值溯源链**：`ast_trace_node` + `ast_trace_edge`；层级固定
  器具→机构→社会公用标准→国家基准，**边只能连相邻层级**、同一节点只保留一条主链边；
  链路 / 完整性校验 / 图谱 / **从校准证书一键导入**。
- **强检器具页**：`GET /asset/metrology/strong/ledger` + 类别标准 Ledger（20 类种子）。
- 每日扫描新增 `crm_expiry`（标准物质临期）与 `check_overdue`（期间核查逾期）两类，写入
  `mc_scan_log` 并按 `metrology_admin` 岗位通知。
- 前端 5 页：`MetrologyStrongList` / `MetrologyCheckList` / `MetrologyUncertaintyList` /
  `MetrologyCrmList` / `MetrologyTraceList`；菜单「生产资源 → 计量与校准」扩为 10 页。

### Changed

- 计量菜单新增 `MetrologyStrong` / `MetrologyChecks` / `MetrologyUncertainty` /
  `MetrologyCrm` / `MetrologyTrace` 五个叶子（权限 `asset:metrology{Strong,Check,Uncertainty,Crm,Trace}:*`）。
- `mc_scan_log` 扫描类型 6 → 8；BI / QC 的 `live` 口径同步为 8 类。
- 新增字典 `metrology_check_result` / `metrology_uncertainty_status` / `metrology_crm_status` /
  `metrology_trace_type` / `metrology_distribution`；新增编号规则 `check_template`（`MB`）。

### Fixed

- 期间核查自动判定缺 SDR / 实测 / 参考时明确报 `97021`，不再静默按合格处理。
- 标准物质领用复核人 = 领用人时拒绝（`97022`），符合 ISO 17025 双人复核要求。

---

## [0.45.0] - 2026-12-14

> **资产计量与校准核心闭环（B1a）** —— 把「资域智管系统」的计量能力选择性移植进 bizSys：
> 资源注册表 → 器具台账 → 检定/校准计划 → 证书版本库 → 到期预警 → 超期自动停用，
> 全部复用 bizSys 的权限、审计、通知、附件、回收站与定时任务。**不搬 Java、不搬自建权限/审计表**。
> 1 个迁移（`q2b3c4d5e6_asset_resource_metrology`）· 8 张新表 · 2 列 · 5 个页面 · 8 个新错误码（97017–97024）。

### Added

- **资源注册表 `ast_resource`**（最小版）：设备 / 固定资产单向同步身份、分类、生命周期、财务与计量状态；
  B2 再补 17 位统一码、别名与资源总控台。`ast_resource_event` 只追加记录建账 / 证书 / 自动停用事件。
- **计量器具台账 `ast_metrology_instrument`**：`JL` 自动取号、周期（月/天）算到期、强检类别（新建时拷贝法定周期）、
  限用量程、免校理由、计量结论 `pending/qualified/limited/stopped`；同一资源可挂多台器具，
  也可只填器具名称自动建独立标准器资源。
- **检定/校准计划 `ast_calibration_plan`**（`JD` 取号）：批量发起、年度生成（幂等）、日历视图、指派、
  送检（机构资质校验）、完成（一个事务内建证书版本 + 回写器具/资源）。
- **证书版本库 `ast_calibration_cert`**：同号修订**新建版本**（旧行 `isLatest=false`），删除最新版自动提升上一版；
  附件走统一附件（`domain=metrology`），PDF 文本层 OCR 草稿；存量 `ast_calibration.file_path` 保留为只读 `legacyFilePath`。
- **合格机构名录 `ast_metrology_agency`**（`JG` 取号）+ **降级豁免单 `ast_calibration_exemption`**（`MC` 取号）+
  **强检类别标准 20 类**种子（`app/seeds/metrology_standards.py`）。
- **预警与自动停用**：临期/逾期列表、一键站内提醒（Redis 日去重）、每日 08:10 计划逾期标记 +
  统一策略超期停用（资源维修中 / 有效豁免单不降级），手动 `POST /asset/metrology/enforce-stop`。
- 前端「生产资源 → 计量与校准」5 页：器具台账 / 检定校准计划 / 证书库 / 有效期与预警 / 合格机构名录；
  `LedgerPage` 新增 `ref_select` 远程下拉（`components/ledger/refOptions.ts`）。
- 错误码 `97017`–`97024` 双侧登记；`docs/metrology-design.md` 记录移植范围与差异。

### Changed

- `modelcenter/scan.py::calibration_due` 改为读 `ast_metrology_instrument`（只算合格/准用、资源未删/未报废），
  跳转链接改为 `/asset/metrology/instruments`；临期/逾期通知仍由该每日扫描统一发送。
- `mes/guards.py::calibration_valid` 先查器具台账，机台无器具行时回落旧 `ast_calibration`（兼容存量）。
- 「资产运维 → 计量校准」菜单迁入「计量与校准 → 证书库」，权限码保持 `asset:calibration:*`；
  旧深链 `/asset-maint/calibrations` 重定向到新证书页。
- `biz_user` 的 `asset:` 前缀批量授权**排除 `asset:metrology`**（计量是专业岗位）；`mc_equipment` 追加
  `asset:metrology` 前缀；新增角色 `metrology_admin`。

### Fixed

- 证书修订不再原地改 `id`（资域实现有这个 bug）：每次修订新建版本，`version = max+1`（含软删行），
  `is_latest` 只在未删除行里唯一。
- 自动停用收敛为**一条策略**（资域的强检红线是第二条策略，会误伤维修中的设备）；强检器具只提高预警级别。

### Security

- 证书附件下载带归属鉴权；旧证书文件只允许读取 `settings.upload_dir` 内的相对路径（防目录穿越）。
- 送检机构必须是名录内 `active` 且资质未过期（`97017`）；限用结论必须同时具备限用范围与器具限用量程。
- 器具已有证书 / 未完成计划时禁删（`97013`），避免把合规证据删成孤儿。

---

## [0.44.0] - 2026-12-14

> **访客自助预约（对外免登录 · 手机友好 · 微信可发）+ 门岗看板** —— 「把链接发微信给来访者」这条真实场景此前走不通：预约只能由**已有门户账号**的合作方在 `/portal/visits` 提交，没账号的来访者只能靠前台代录或纸质登记。0.44.0 新增一条**真正免登录**的 H5 入口，与门户**共用同一张 `vis_visit`、同一套审批绑定（`visitor_visit`）与通行凭证**，只换掉入口鉴权；保安侧新增「门岗看板」页与独立权限码。
> 1 个迁移（`p2b3c4d5e6_visitor_public_apply`）· 8 个公开端点 · 2 个内部端点 · 4 个新错误码（98015–98018）· 1 个新权限码（`visitor:guard:view`）。

### Added

- **`vis_visit` 扩 4 列**（迁移 `p2b3c4d5e6`，`down_revision = o2b3c4d5e6`）：`id_type`（证件类型，新字典 `visitor_id_type`）/ `companion_count`（同行人数，不含本人）/ `companion_names`（同行人姓名）/ `public_token`（对外查询令牌，**非唯一索引** —— 唯一索引会被存量空串撞键）。**不新建单据表** → 不动 `_PURGE_TABLES` / `recycle`。
- **对外免登录端点** `app/modules/visitor/public_router.py`（prefix `/public/visit`，**无任何 `Depends(get_current_user)`**，业务在 `public_service.py`）：`GET /companies?q=`（≥2 字符、≤10 条、**只回名称**、不分页不给总数）· `GET /zones` · `GET /invite?token=` · `POST /apply` · `POST /lookup` · `GET /my?token=` · `POST /cancel?token=` · `GET /qr?token=`（`image/svg+xml`，非 JSON 媒体类型 → 不被信封包裹）。
  - **被访人 = 来访者手填姓名、服务端校验存在且启用**（0 条 → 98016，同名 → 补部门后仍不唯一 98017）；**刻意不做独立的「校验被访人」端点**（那等于员工存在性探测接口），只有带完整表单的提交才校验。
  - 提交走 `registry.submit_flow(..., initiator=FlowInitiator(0, "访客·XX"))`（`initiator_id = 0`，真实用户 id 从 1 起不冲突）；流程总开关关闭时保持 `pending`，落回访客域人工审批链（与门户同口径）。
  - 单位联想**允许搜不到也手填**，落库是 `visitor_company` 纯文本、与 `crm_customer` **不建外键**。
- **员工邀请链接**（`visitor/invite.py`，**无状态 HMAC 签名、不建表**）：内部 `POST /visitor/invites`（`visitor:visit:create`）生成 `/v/apply?invite=<token>`，被访人预填并锁定只读；7 天自然过期。签名密钥域分隔（`bizsys:visitor-invite:` + `jwt_secret`）。前端入口在「访客」列表页顶部。
- **门岗看板**：`GET /visitor/guard/board`（新权限码 `visitor:guard:view`，已挂 `security_officer`）+ 前端页 `visitor/GuardBoard.vue`（菜单 `VisitorGuard` → `/visitor/guard`）：今日 / 明日 / 全部 + 状态页签（带 count、`all` 最左）、大字卡片流、**窄屏用 `#cardFooter` 放签到 / 签离**（既有访客页窄屏丢行操作的缺口在此页不复现）。签到签离仍用 `visitor:visit:checkin`，**不新增第二个权限码**。
- **对外 H5**（新模块 `src/modules/visitpublic/`，公开路由 `/v`、`/v/apply`、`/v/query`、`/v/my`）：单列表单（`label-position="top"`、触控 ≥44px、`inputmode` / `enterkeyhint`）、单位 `el-autocomplete` 联想（300ms 防抖 + seq 竞态守卫）、主按钮吸底 + `env(safe-area-inset-bottom)`、凭证二维码走 blob + `URL.createObjectURL`。裸 axios 实例 `src/api/publicHttp.ts`（**不带 token、不做 401 refresh**，公开页可能被员工在同浏览器里打开）。
- 测试 `tests/test_visitor_public.py`；`docs/api-contract.md` 新增「对外免登录自助预约」与「邀请链接与门岗看板」两节；`docs/portal-guide.md` 新增 §6。

### Changed

- **取消统一口径**：`visitor/public_service.py::cancel_row` **先 `engine.withdraw(..., system=True)` 再置 `cancelled`**（顺序不能反），门户 `portal/visit_service.py::cancel_visit` 同步改走同一函数 —— 修掉「门户取消后被访人待办永远挂着」的既有缺口。
- `approval/engine.py::withdraw` 新增 keyword-only `system=False`：**只跳过发起人校验**，其余状态与「已有人处理」校验照常。
- `vis_visit` 出参补 `companionCount` / `companionNames`（`visitor.json` 两侧同步）。

### Fixed

- **已发出的通行二维码扫出来是登录页**：`/portal/visits/:id/pass?code=` 前端此前没有这条路由，且被门户登录守卫挡住 —— 守卫在 `/portal` 分支**最前面**放行该路径，公开只读落地页补齐。

### Security

- **对外不暴露**：员工名单、审批人、审批意见、内部单据 id、`flowInstanceId`、`hostUserId`、`customerId`、完整证件号（一律 `mask_id_no` 掩码）、凭证 `code`、客户联系人电话 / 税号、内部陪同人 `escortNames`。`GET /portal/hosts` 仍返回内部员工 id/姓名/部门/工号，**新入口一律不用它**。
- **`public_token` 是 bearer 凭证**：不写日志、不进审计 detail、不出现在列表出参；`my` / `cancel` 只认令牌不认单号，「单号 + 手机号」只用于 `lookup` **换令牌**（未命中与手机号不符一律 98015，防单号枚举）。
- **限流**（`core/ratelimit.py`，IP 一律 `client_ip(request)`）：提交 IP 5 + 手机号 3 / 600s · 查询 IP 5 + 单号 5 / 600s · 取消 10/60s · 单位联想 30/60s · 区域 / 我的单 / 二维码 60/60s · 邀请 30/60s。
- **对外不做**：自助签到 / 自助签离（门岗签）、黑名单预检（提交不拦、签到时拦并留痕）、短信验证码前置。
- 错误码 `98015`–`98018` 已在 `app/core/response.py` 与 `frontend/src/api/types.ts` **双侧登记**。

---

## [0.43.0] - 2026-12-14

> 全站导航优化第 4 批 / 共 4 批（收官）：**员工侧任务入口化** —— 登录后第一屏不再只是「全量菜单减去没授权的」，而是「我今天要做的」。**零迁移、零新表、零新权限码**（新域不建表 → `alembic/env.py` / `_PURGE_TABLES` / `recycle` 都不用动）。

### Added

- **新域 `app/modules/workbench/`**（只有 `__init__.py` / `service.py` / `router.py`，**不建表**）：`GET /workbench/my-work`（**仅登录**）返回四段聚合 —— 审批待办 / 我负责的任务 / 指派给我的工单 / 待我处理的检验，**每行带服务端下发的 `link`**。**无权限的段不返回**（不是空数组）。
- **跨域只读服务 `app/services/my_work.py`**：四段口径的**单一来源**（只读、不 commit、模型函数内导入）。`aicenter/digest.py::collect_todos` 改为调用它（保留自己的收窄：`running_only=True` / `due_within_days=3`），AI 每日摘要与工作台不再各查各的。
- **工作台 widget「我今天要做的」**（`MyWorkCard.vue`，`span: 12`，默认置首）：四段分组、每行可点直跳单据；存量用户的自定义布局里，新 widget 插到**默认位置**而不是追加到末尾。
- **审批深链 `/approval?instanceId=`**：`TodoList.vue` 挂载后精确拉回那一条待办并直接开详情抽屉；`GET /approval/tasks` 新增 `instanceId` 查询参数 —— **只对 todo 页签生效且仍限定 `assignee_id = 我`**，别人的实例查不到时静默不开抽屉。
- **台账深链 `?id=`**（`LedgerPage.vue`，对全部台账页生效）：meta 加载完后拉一次详情并开只读弹窗；**只做加法**，地址栏没有 `id` 时行为与 0.36.0 完全一致。
- 测试 `tests/test_my_work.py`（四段权限裁剪 / 跨用户隔离 / `link` 形状 / 审批深链过滤）。

### Changed

- **`QuickLinks.vue` 从硬编码 5 个入口改为消费收藏夹**：分「我的常用」（`useShortcuts()`，与标签栏 `ShortcutBar`、侧栏 hover 星标同一份数据）+「快捷操作」（原硬编码入口按权限过滤并去掉与收藏重复的 path）两块。
- `CLAUDE.md` 域清单 +1（`workbench`）· `docs/api-contract.md` 同步 `GET /workbench/my-work` 与 `GET /approval/tasks?instanceId=`。

---

## [0.42.0] - 2026-12-14

> 全站导航优化第 3 批 / 共 4 批：**结构治理** —— 系统管理 21 页从 5 组收敛为「组织与权限 / 平台配置 / 审计与数据 / AI 中心」，模型中心把工程变更从「MES 执行」里独立出来。**零迁移、零新端点、零权限码变更、零菜单 `name` / `path` / `permission` 变更**（只改 `parent` 与顺序）。

### Added

- **新目录 `SysAudit`「审计与数据」**（系统管理）：审计日志 / 回收站 / 数据维护 / 变更日志（从「系统与审计」迁入）+ OA 流程统计 / OA 流程处理（从「OA 管理」迁入）。
- **新目录 `McChange`「变更管理」**（模型中心）：工程变更单从「MES 执行」独立成组（单页目录）。
- `_retire_menus` 新增 `RETIRE_ONLY_IF_EMPTY` 守卫：这类目录**还有非按钮子页面时只打印警告、不下线** —— 原实现连坐软删目录下的全部子菜单并物理删除它们的角色授权，目录下线前必须先迁空。

### Changed

- **系统管理 5 组 → 4 组**：菜单管理迁入 `SysOrg`（组织与权限）；系统设置 / 流程与事件开关 / 邮箱验证码登录 / 知识中心设置迁入 `SysData`（标题「流程与数据」→「平台配置」）；`SysOps` 与 `OaAdmin` 迁空后下线。
- **模型中心目录标题改用员工语言**：`数模与 CAM`→「数模与刀路」· `MES 执行`→「加工执行」· `质量体系`→「质量」· `EHS 管理`→「EHS」· `平台能力`→「看板与数据质量」· `交付发运` 保留（中英同步）。
- 侧栏检索别名补充：`ChangeRequests`（工程变更 / ECR / 变更单）、`RecycleBin`（回收站 / 已删除 / 还原）、`Maintenance`（数据维护 / 备份 / 清空）。
- `scripts/migrate_nav_zones.py` 文档补充「目录下线为什么天然安全」（种子 → reparent → 再种子，retire 只收空目录）。

### Fixed

- 目录下线的数据安全：单跑 `python -m app.seeds.init_data`（未先跑导航迁移脚本）时，`SysOps` / `OaAdmin` 这类目录**不再连坐软删其下页面** —— 只打印 `[seed] WARN skip retiring ...`，页面与角色授权保持原样。

---

## [0.41.0] - 2026-12-14

> 全站导航优化第 2 批 / 共 4 批：**收藏夹合并 + 角色导航预设** —— 「我常用的那几页」从藏在标签栏上方的快捷条，变成侧栏第一屏；新员工不再面对 122 个页面无从下手。
> 1 个迁移（`o2b3c4d5e6_nav_pref_widen`）· 2 个新端点 · 2 个新错误码 · **零权限码变更**（新端点挂既有 `admin:role:edit`）。

### Added

- **侧栏「我的常用」**（`SideNav.vue` 展开态，搜索框下方 / 分区列表之上；折叠态为星标浮层；移动端 `MobileNavDrawer` 抽屉首段）：与标签栏上方的 `ShortcutBar` **共用同一份数据**（`prefs.navShortcuts`，CSV `path:color`），不再是两套。**上限 12 → 20**（`useShortcuts.ts::MAX_SHORTCUTS`）。
- **菜单项 hover 星标**（`SideNavItem.vue`）：任意页面菜单项悬停出现星标，点击即加入 / 移出收藏夹（`@click.stop` 不触发菜单跳转）；已收藏的常显实心星。
- **角色导航预设**（角色级配置、全员共享）：新端点 `GET /admin/roles/{rid}/nav-preset` / `PUT /admin/roles/{rid}/nav-preset`（权限 `admin:role:edit`，写入审计 `role_nav_preset`）。落 `sys_config` 键 `nav.preset.<role_code>`（JSON `{"openZone","favorites"}`），**刻意不并进 `RoleIn`** —— `PUT /admin/roles/{rid}` 是 `setattr` 全量覆盖，前端漏传字段会被重置。
  - 写入即校验：页面路径必须是真实菜单页、分区名必须是真实顶层可见菜单、常用页去重后 ≤ 20、配置键 ≤ 64（`sys_config.key` 是 `String(64)`）；任一不满足 → `30014`（`ADMIN_NAV_PRESET_INVALID`）。
  - `GET /auth/me` 出参新增 `navPreset`：按用户**启用**角色合并（`openZone` 取第一个有值的角色、`favorites` 去重保序），并用 `menu_tree_for_user` 的可见菜单**再过滤一道** —— 预设里配了用户没权限的页面 / 分区一律不下发。
  - 前端播种：用户**从未自定义过**（`prefs.navShortcuts` 未设置 / `localStorage['bs.navZoneOpen']` 不存在）时用预设播种收藏与默认展开分区；一旦手动改过就以个人为准，**不再覆盖**（预设展开分区**不落盘**，保持权威直到用户手动切换）。
- **角色管理页「导航预设」弹窗**（`RoleList.vue`）：默认展开分区从顶层业务分区里选、默认常用页从**该角色已授权**的页面里勾（按分区分组、最多 20）。
- `common.json` 新增 `common.nav.favorites`；`admin.json` 新增 `admin.role.navPreset` / `navPresetZone` / `navPresetFavorites` / `navPresetTip` / `navPresetZoneEmpty` / `navPresetNoPage`（中英同步）。
- 后端测试 `backend/tests/test_nav_preset.py`（10 例）：预设读写与审计、无 `admin:role:edit` → 403、未知路径 / 未知分区 / 超 20 项 / 超长角色码 → `30014`、`/auth/me` 按可见菜单过滤、多角色合并、20 项收藏写读、超长偏好 → `30013`、软删偏好行复活、菜单路径基线。

### Changed

- `sys_user_pref.pref_value` `VARCHAR(255)` → `VARCHAR(1024)`（迁移 `o2b3c4d5e6_nav_pref_widen`，`down_revision = nz2b3c4d5e6`；`tests/conftest.py` 同步 `_modify_column`）：20 项 `path:color` 约 600 字符，原 255 必然溢出。
- `common.shortcut.limitTip` 文案 12 → 20（`快捷方式` → `收藏夹`）。

### Fixed

- **`upsert_prefs` 撞唯一键**：唯一约束 `(user_id, pref_key)` **不含 `deleted`**，原实现只查 `deleted == 0` → 存在同键软删行时直接 `db.add` 报唯一键冲突。现在查同键**不过滤 `deleted`**，命中软删行则复活（`deleted = 0` + 覆盖值）。
- **偏好写入无长度校验**：`PrefIn` 原本对键名 / 取值零校验，超长在 MySQL 上是 `DataError`（500）而不是业务错误。现在键 ≤ 32、值 ≤ 1024，超长 → `30013`（`ADMIN_PREF_INVALID`，双侧登记）。

---

## [0.40.0] - 2026-12-14

> 全站导航优化第 1 批 / 共 4 批：**检索层** —— 把「找页面」从隐藏技能（Ctrl+K）变成看得见的能力。
> **零后端改动、零迁移、零权限码变更**；新增 1 个前端依赖（`pinyin-pro`）与 1 个 i18n 命名空间（`nav.json`）。

### Added

- **侧栏搜索框**（`SideNav.vue` 展开态顶部）：`/` 聚焦、`Esc` 清空、回车跳第一项；有输入时把菜单区换成扁平命中列表（每条带所属分区名，同名概念一眼可辨）。折叠态新增放大镜按钮 → 打开命令面板。**分区手风琴逻辑不动。**
- **拼音检索**：新依赖 `pinyin-pro`（MIT）；`layout/useNavSearch.ts` 为每个页面预计算全拼（`客户合同` → `kehuhetong`）与首字母（`khht`），结果带缓存。
- **别名消歧**：新 i18n 命名空间 `frontend/src/locales/{zh-CN,en-US}/nav.json`（键 `nav.alias.<MenuName>`、值为逗号分隔别名，中英键集一致）—— 报价（客户报价 / 项目报价）、客户（往来单位 / 门户账号 / 客户方人员备案）、物料（库存物料 / BOM 物料清单）、工时填报 / 加工工单等可被各自别名命中。**只做消歧：不动菜单结构、不动权限码挂载、不合并同名入口的数据。**
- **访问频次排序**：`layout/navVisits.ts` 记 `localStorage['bs.navVisits']`（上限 200，按最近时间淘汰、同毫秒按写入顺序），由 `router/guards.ts::afterEach` **全局单点**记录且**只记菜单页**（详情深链不占名额）；同分时常用页面排前面。
- **命令面板「最近访问」组**（`CommandPalette.vue`）：空关键词时先列最近 6 个页面，再列去重后的全量菜单（保留「不输入也能逛」的旧行为）。
- `common.json`（中英）新增 `common.nav.searchPlaceholder` / `search` / `noResult` / `recent` / `openPalette`。
- 单测 `src/layout/useNavSearch.test.ts`（17 例）：拼音首字母 / 全拼 / 别名 / 路径 / 分区名命中、评分阶梯、同分按访问频次、`visible=0` 不出现、空关键词返回全量、脏数据回落、LRU 淘汰。

### Changed

- **命令面板**菜单组改用与侧栏**同一个** `useNavSearch`（不再另写一套「标题子串」匹配，避免同一个词两处搜出不同结果），排序为「评分 → 访问频次 → 标题长度」；高亮项变化时 `scroll-into-view`（键盘上下移动不再跑出可视区）；打开时重读访问记录。
- `src/i18n.test.ts` 命名空间数 33 → **34**。

### Fixed

- 侧栏此前**没有任何搜索框**，122 个页面只能靠记忆或 Ctrl+K 找；同名概念（两个「报价」、三个「客户」、两个「物料」）搜出来无从分辨 —— 员工「找不到北」最直接的来源。

---

## [0.39.0] - 2026-12-14

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 6 批 / 共 6 批（**收官**）：**平台能力 —— BI / 看板 / 数据质量 / 调度扫描**。
> 1 张新表 · 13 个平台端点 · 1 个每日调度器 · 3 条新事件联动 · 1 个菜单目录 + 5 个叶子 · 5 个看板页 + 6 个组件 · 1 个新 i18n 命名空间。
> 架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)；`塑车云脑/` 目录仍**不入库**、**不做数据导入**。

### Added

- **1 张新表 `mc_scan_log`**（迁移 `nz2b3c4d5e6_mc_scan_log.py`，**当前 head**，`down_revision = ny2b3c4d5e6_mc_ehs_delivery_portal`，手写，**只建表不扩列**）：
  - 继承 `AppendOnlyModel`（无 `deleted` / `version` / `update_*` 列），接口层**没有任何改删端点** —— 「哪天发现过什么逾期」本身就是证据；
  - 幂等靠唯一键 `(kind, ref_no, due_date)`（续期 / 改期后 `due_date` 变了 = 一条新发现）；
  - `ref_table` / `ref_no` / `ref_id` 是跨域软引用（源表分属 asset / quality 域），**不建外键**（会把「一键清空」与回收站彻底删除的顺序绑死）；`detail` 用 `Text` 且 `nullable=True`（MySQL 的 TEXT 列不能带 DEFAULT）。
- **六类每日扫描**（`modelcenter/scan.py`）：校准到期 / 许可到期 / 借出逾期 / 保养延迟 / CAPA 逾期 / 文件到期（临期窗口 30 天）。发现按 `KIND_ROLES` 用 `modelcenter/recipients.py` **按权限码反查**收件人后走 `common/notify.py::notify()`；顺带把计划日期已过的保养工单标记 `delayed`（补兜底原因，人工 `delay` 边必填的理由不能为空）。`live_counts` 是**现算**口径（与留痕无关，保养工单把已标记 `delayed` 的也算进去），BI 与数据质量共用同一套谓词。
- **每日调度器** `modelcenter/scheduler.py`（cron 08:00，APScheduler + Redis 日锁，形态照抄 `maintenance/scheduler.py`）：Redis 不可用时 **fail-closed 拒绝执行**、失败释放锁、失败 `logger.critical` + 独立 session 写审计（扫描事务回滚不影响告警留痕）；`start()` 吞异常，**调度器失败不影响主服务**。单实例开发态复用既有 `BACKUP_ALLOW_NO_LOCK` 放行（不另造同义开关）。手动触发 `POST /modelcenter/qc/scan` **不抢日锁**（那是「当天已自动跑过」的语义），重复扫也不会写两行。
- **13 个平台端点**（`modelcenter/router.py`，prefix `/modelcenter`；本 router **没有任何 `/{id}` 路径参数**，不存在「静态路径被路径参数吃掉」的顺序坑）：`GET /ping` · `GET /flows`（仅登录）· `GET /bi/summary` · `GET /bi/cost` · `POST /bi/cost/recalc`（`project:cost:recalc`）· `GET /views/project-lifecycle` · `GET /views/quality` · `GET /views/resource-cost` · `GET /qc/summary` · `GET /qc/orphans` · `GET /qc/duplicates` · `GET /qc/scan-log` · `POST /qc/scan`。
  - 成本三口径与**归期 / 状态白名单只有一份**（沿用 `finance/metrics.py` 与 `project/service.py::cost_summary`，本批不另抄）；成本**永不与 `fin_settlement` 合并**；口径文案 `caliber` / `caliberEn` 由服务端下发。
- **成本归集幂等重算** `POST /modelcenter/bi/cost/recalc`：只**补齐缺失**的成本行（工单完工占位 / 外协验收 / 已批准报价基线），**不覆盖人工核过价的金额**；不传 `projectId` = 全部项目；出参 `{projectCount, created, updated, skipped, items, truncated}`（明细上限 200）。
- **数据质量只读诊断** `modelcenter/qc.py`：**21 条**悬空软引用检查（项目 / 设备台账 / 工单 / 铸铁平台 / 七维分配四类主数据 / 人员授权设备）与 **2 条**重复行检查（成本归集同来源多行 —— 刻意**只看非人工来源**；项目报价同版本多行）。单条检查失败只标 `skipped`，**整个接口不 500**；**不提供任何清洗 / 合并动作**（置空悬空引用可能等于放宽权限，合并涉及金额与单据归属）。
- **3 条新事件联动**（`modelcenter/wiring.py` 29 → **32**，全部非 critical —— 通知类联动不该回滚业务动作）：发运已发运 → 通知 · 危化品停用 → 通知 · 项目结项 → 通知。
- **菜单** `McAnalytics`（`menu.mcAnalytics`，图标 `DataAnalysis`）+ 5 叶子 `BiSummary` / `LifecycleView` / `QualityView` / `ResourceCostView` / `QcCenter`，权限码 `modelcenter:bi:view` / `modelcenter:view:{lifecycle,quality,resourceCost}` / `modelcenter:qc:{view,scan}`；`project:cost:recalc` 挂在项目域 CostLedger 的按钮上（**一个权限码只能挂一个菜单**）；`mc_pm` / `mc_qc` 角色补授对应看板权限。
- **前端**（`frontend/src/modules/modelcenter/`）：`src/api/modelcenter.ts`（13 个端点各一个导出函数）· `src/api/types.ts` 追加 0.39.0 平台能力 DTO · 新命名空间 `src/locales/{zh-CN,en-US}/modelcenter.json`（键集一致）· `menu.json` 各加 6 键 · 5 个页面 `pages/{BiSummary,LifecycleView,QualityView,ResourceCostView,QcCenter}.vue` + 6 个组件 `components/{KpiTile,SectionCard,StatusBars,CostBreakdown,OrphanTable,DuplicateGroupTable}.vue`。状态词 / 风险类型词 / 成本口径文案**一律用服务端下发的** `statusText` / `kindText` / `caliber`，只有 `severity`（服务端无标签）走 i18n —— 前端不复制第二份词表；扫描留痕列表走 `useListPage` + `SearchBar`（带 `q`）+ 服务端分页与排序，悬空 / 重复两个页签**只有只读视图**。
- **测试**：`test_mc_scan_idempotent.py`（同 `(kind, ref_no, due_date)` 跑两次只插一条）· `test_bi_endpoints.py`（端点形状与权限）· `test_purge_coverage.py`（42 张新表全覆盖 `_PURGE_TABLES` 或 `RETAINED_AUDIT_TABLES`）· `test_wiring_switches.py`（32 个开关键齐）· `test_batch_e_nav.py`（导航结构）。

### Changed

- **项目 / WBS 状态标签收敛为单一来源** `project/flows.py::PROJECT_STATUS_LABELS` / `TASK_STATUS_LABELS`：`project/router.py` 与 `modelcenter/bi.py` 都从这里取，**别再在别处抄一份**（项目状态机不走 `common/transitions.py`、由审批流程 + 人工推进驱动，所以不能登记进 `modelcenter/status_canon.py::STATE_LABELS`）。
- `main.py` 的 lifespan 改为 `try / finally`：备份调度与模型中心扫描调度「先启后停」（停的时候先停模型中心再停备份）。

### Security

- `mc_scan_log` 同时登记进 `recycle.PURGE_PROTECTED_TABLES` 与 `maintenance.RETAINED_AUDIT_TABLES` —— 回收站彻底删除与「一键清空」都不碰它（它**不发号**，保留行不会让单号计数器归零撞唯一键）。
- 手动扫描写审计 `mc_scan_run`（`detail` 含 `scanDate` / `kinds` / `created` / `skipped` / `notified`），客户端 IP 一律走 `core/client_ip.py::client_ip()`。

---

## [0.38.0] - 2026-12-14

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 5 批 / 共 6 批：**EHS + 交付发运 + 系统集成 + 门户项目进度**。
> 9 张新表 · 7 条状态机 · 3 条新事件联动 · 11 个新错误码 · 1 条新流程绑定 · 1 道新结项门禁 · 9 个内部列表页 + 3 个门户页 + 2 个新 i18n 命名空间。
> 架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。

### Added

- **9 张新表**（迁移 `ny2b3c4d5e6_mc_ehs_delivery_portal.py`，**当前 head**，`down_revision = nx2b3c4d5e6_mc_quality_asset`，手写，**只建表不扩列**）：
  - EHS：`ehs_env_record`（**不发号**，点位码手填；唯一键 `(point_code, record_date, shift, deleted)`）· `ehs_oven_record`（`OV` 单号）· `ehs_chemical`（**不发号**，编码手填）· `ehs_waste_record`（`WR`）· `ehs_energy_record`（`ER`）· `ehs_destroy_record`（`DS`，**接审批引擎**）；
  - 交付：`prj_shipment`（`FY` 单号）—— 本表**有真外键**（`project_id → prj_project.id`，与 `prj_project_task` 同口径），所以「一键清空」清单里必须排在 `Project` **之前**；
  - 集成：`intg_link`（`link_key` 手填、**不发号**，本期默认 `disabled`）· `intg_job`（**无业务唯一键**：同一推送失败后可重试多次）。
  - 8 张登记进 `recycle.py::DELETED_AS_ID_TABLES`（`intg_job` 没有唯一键，**刻意不登记**）；`ehs_destroy_record` / `intg_job` 登记进 `recycle.PURGE_PROTECTED_TABLES`；`ehs_destroy_record` 同时进 `maintenance.RETAINED_AUDIT_TABLES`（**不清空** —— 销毁留痕是合规证据；它发 `DS` 单号，取号走 `next_unique_no` 逐号试探，保留行不会让下次取号撞键），其余 8 张进 `_PURGE_TABLES`。除 `prj_shipment.project_id` 外**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` / `ehs/service.py` 写入时校验）；TEXT 列不给 DEFAULT。
- **新域 `app/modules/ehs/`**（`models` / `service` / `router` + `flows.py` / `guards.py` / `flow_handlers.py`，prefix `/ehs`，表前缀 `ehs_`；**没有 `schemas.py`** —— 入参走 `modelcenter/fieldspec.py`，与 S4 质量域同口径）：6 类台账走台账九件套（`modelcenter/ledger.py::register_routes`）。状态机 6 条：环境 / 烘箱 / 能耗 `pending ⇄ confirmed`、危化品 `normal ⇄ disabled`、废弃物 `recorded → stored → disposed`（`store` 必填存放位置、`dispose` 必填处置方式与处置日期）、销毁 `draft → approving → approved / rejected → destroyed`。危化品低库存是**读时** `statusHint='low'`（库里不落这个态）。
- **数据与样件销毁走审批引擎**（超规格增强，已拍板）：`approval/registry.py::BINDINGS` 23 → **24** 新增 `mc_destroy_record`（`mc_destroy_approve`，**`pass_through=False`** —— 销毁不可逆，不允许人工直通，未配流程定义时提交直接报错）。`submit` / `approve` / `reject` 三条边 `engine_bound=True`（人工流转一律 `67007`，`GET …/transitions` 也不输出它们）；**批准只是许可** —— 实际销毁必须走人工边「执行销毁」，带「**必须先在单据里登记见证人**」守卫（只看已落库的行，请求里偷带 `witness` 不算数，`92004`）；驳回后先「退回修改」回 `draft` 再重新提交。`POST /ehs/destroy-records/{rid}/submit` 声明在 `register_routes` **之前**（静态路径 vs 路径参数）。
- **项目发运**（`project/shipment_router.py` + `project/shipment_service.py`，prefix `/project` 的同前缀分文件）：`pending → shipped → signed`，另有 `void`；`ship` 必填实际发运日、`sign` 必填签收日与签收人；**不接审批引擎**（发运是对客户的交付动作，签收由客户 / 现场回填）。同时登记进 `project/autodocs.py` 的构造器注册表与**第三道结项门禁 `shipment_signed`**（项目下至少一张已签收发运单；没有发运单 = 未通过）—— `GET /project/closures/gates` 与结项提交的前置校验零改动。
- **系统集成**（`app/modules/integration/` 本批新增 `{models,schemas,router}.py`，沿用既有 `adapters.py::ADAPTERS` —— **不加 `service.py`**，保持该域既有例外）：连接配置（`link_key` 创建后不可改，编辑必须原样回传并带 `version` 乐观锁）与执行任务（**没有删除端点** —— 任务是对外推送的留痕，失败原因本身就是要留的东西）。本期**不真正对接**：适配器全部未启用（出参 `adapterReady=false`），连接默认 `disabled`；登记任务恒为 `queued`，执行只发生在 `POST /integration/jobs/{jid}/retry`（仅 `failed` / `queued` 且 `attempt < maxAttempts`，**失败也留痕**：先 commit 再抛）；`POST /integration/jobs/{jid}/stub` 是联调期的人工出口（显式标 `done`，结果里永远带 `{"stub": true}`，假成功可查）。种子 `_seed_intg_links` 按 `link_key` 幂等、**不覆盖**管理员改过的状态与端点。
- **门户「项目进度」**（`portal/deps.py::require_partner_scope` + `portal/router.py` + `portal/selfservice.py`）：`GET /portal/mc/projects` · `/mc/projects/{pid}` · `/mc/projects/{pid}/milestones` · `/mc/shipments?projectId=`，一律按 `partner_user.customer_id` 过滤；账号 `perm_scope` 不含 `project`、或访问别人的项目一律 `96009`。出参是**白名单**（项目号 / 名称 / 状态 / 进度 / 起止 / 当前版次；里程碑**只回门禁行**，完整 WBS 不暴露；发运单**排除已作废**），**报价 / 工时 / 成本 / 费率 / 内部评审 / 客户与供应商主数据 / `mes_*` / `ehs_*` 永不下发**；门户列表信封是 `{items, total}`（门户侧不分页）。4 个菜单行在 `HIDDEN_MENUS`（只承载权限点，门户权限走 `partner_user.perm_scope`）。
- **3 条新事件联动**（`modelcenter/wiring.py` 26 → **29**，全部**非 critical** —— 通知类联动不该回滚业务动作）：发运签收 → 提醒 PM 可以提结项 · 废弃物处置 → 通知 · 销毁执行 → 通知。
- 新错误码 `92001`–`92005`（EHS）/ `93001`–`93002`（集成）/ `99122`–`99124`（发运）/ `96009`（门户 `project` 范围），`app/core/response.py` 与 `frontend/src/api/types.ts` 双侧登记。
- 种子：菜单 `ModelCenter → McEhs`（6 叶子：`EnvRecords` `OvenRecords` `Chemicals` `WasteRecords` `EnergyRecords` `DestroyRecords`）· `McDelivery → Shipments` · `McIntegration → IntgLinks / IntgJobs` + 每资源基础码与全部边级码；`migrate_nav_zones.py` 已跑。
- **前端**：`api/ehs.ts`（6 个台账客户端 + 销毁提交审批）· `api/integration.ts`（手写，连接 / 任务）· `api/project.ts` 追加 `shipmentApi` · `api/portal.ts` 追加 4 个 mc 函数 · 9 个内部列表页（`modules/ehs/pages/*` 6 个 + `modules/project/pages/ShipmentList.vue` + `modules/integration/pages/{LinkList,IntegrationList}.vue`）· 3 个门户页（`modules/portal/pages/{McProjectList,McProjectDetail,McShipmentList}.vue`）+ `/portal` 子路由与 `hasScope('project')` 导航（桌面顶栏 + 移动 Dock）；i18n 新增 `ehs.json` / `integration.json`（命名空间 30 → **32**）+ `project.json` 的 `shipment` 块 + `portal.json` 的 `mc` 块 + `menu.json` 16 键。
- 新增测试：`tests/test_ehs.py` · `tests/test_integration.py` · `tests/test_destroy_flow.py` · `tests/test_portal_scope.py`。
- 文档：`docs/api-contract.md`（0.38.0 章节）· `docs/model-center-architecture.md`（S5 章节）· `CLAUDE.md`（0.38.0 小节）。

### Changed

- `modelcenter/status_canon.py::STATE_LABELS` 登记 7 条新状态机的中文标签（状态值一律英文码，`tests/test_status_canon.py` 机械校验）；前端 i18n 的状态 / 动作文案与后端 `Edge.label` / `STATE_LABELS` 对齐，不留第二份口径。
- `project/gates.py` 由「只持有注册表」改为**内置三道门禁**（`wbs_done` / `review_closed` / `shipment_signed`）—— S2 刻意没把发运门禁写成「手工勾选已发运」那种假字段，`prj_shipment` 落地后由数据所属批次注册。
- `components/ledger/util.ts::statusTag` 与 `components/common/StatusTag.vue` 扩色：`failed` 归 danger；`disposed` / `destroyed` / `normal` / `signed` 归 success；`pending` / `shipped` / `recorded` / `stored` / `running` 归 warning。既有 `util.test.ts` 断言全部保留（`draft` / `ordered` / `''` 仍 `info`）。

### Fixed

- **`ElProgress` 没有在 `src/plugins/element-plus.ts` 按需注册**（组件数组与样式 import 两处都缺），而 `asset/components/LifeBar.vue` 与 `PortalProgress.vue` 已经在用 `<el-progress>` → 补齐三处注册。

## [0.37.0] - 2026-12-14

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 4 批 / 共 6 批：**质量体系 + 资产运维**。
> 12 张新表 · 12 条状态机 · 10 条新事件联动 · 10 个新错误码 · 1 条新流程绑定 · 12 个前端列表页 + 4 个组件 + 1 个新 i18n 命名空间。
> 架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。

### Added

- **12 张新表**（迁移 `nx2b3c4d5e6_mc_quality_asset.py`，**当前 head**，`down_revision = nw2b3c4d5e6_mc_digitalasset_mes`，手写，**只建表不扩列**）：
  - 质量体系：`qms_inspection` · `qms_controlled_doc` · `qms_nonconformity` · `qms_capa` · `qms_internal_audit` · `qms_kpi`；
  - 资产运维：`ast_maint_order` · `ast_calibration` · `ast_fixture` · `ast_software_license` · `ast_plate_log` · `ast_turntable_job`。
  - 12 张全部登记进 `recycle.py::DELETED_AS_ID_TABLES`（唯一键均含 `deleted`）；**11 张**登记进 `maintenance/service.py::_PURGE_TABLES`（`qms_controlled_doc` **刻意不清空** —— 体系文件登记册是客户审厂与内审的证据，登记进 `RETAINED_AUDIT_TABLES` 与 `recycle.PURGE_PROTECTED_TABLES`；它不发号，不进清空清单不会造成单号计数器归零撞唯一键）。**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` 写入时校验）；TEXT 列不给 DEFAULT。
- **两个新域**：`app/modules/quality/`（`models` / `service` / `router` + `flows.py` / `guards.py` / `flow_handlers.py`，prefix `/quality`，表前缀 `qms_`）与资产运维（`app/modules/asset/{maint_models,maint_router,maint_service}.py` —— asset 域**第 5 个同前缀 router**，prefix `/asset`）；12 条状态机在各自 `flows.py`。**入参不走 Pydantic schema**：台账字段规格（`GET {path}/meta` 下发）由 `modelcenter/fieldspec.py` 统一校验（未知字段直接拒、必填缺失一次性汇总、`select` 白名单），与 S3 的数模 / MES 同口径。`main.py` 各挂一个 router 到 `/api/v1`。**不新建组织 / 公司 / 权限表**：人员取 `sys_user`、设备取 `ast_equipment`、供应公司取 `crm_customer`。
- **12 类台账走台账九件套**（`modelcenter/ledger.py::register_routes`）：列表 / `counts` / `meta` / 导出 / 增删改查 / `transitions` / `transition`。**这只是 HTTP 装配** —— 业务规则（取号 / 唯一键 / 引用校验 / 删除保护）由各域 `service.py` 的显式函数提供。
- **读时状态（不落库）**：校准出参 `statusHint` ∈ `valid` / `due_soon` / `overdue`、软件许可 `statusHint` ∈ `active` / `renew_due` / `expired`（30 天阈值，`maint_service._due_hint`）、工装 `lifeRate`（百分比，可 >100；`life_uses <= 0` → `null`）+ `lifeHint` ∈ `ok` / `near_limit` / `over_limit`。**库里没有 `status_hint` / `life_rate` / `life_hint` 列** —— 重复 GET 不写库（`tests/test_status_hint.py`）。
- **1 条新 `FlowBinding`**（`approval/registry.py::BINDINGS` 22 → **23**）：`mc_controlled_doc`（`mc_controlled_doc_approve`，`pass_through=False`，`submit_perm=quality:doc:submit`，`submit_from=("draft",)`）；流程定义**随种子落库**（两级顺序审批），否则功能开箱即不可用。`submit` / `approve` / `reject` 三条边 `engine_bound=True`（人工流转一律 `67007`）；`on_approved` 只**补空**的批准日期、不覆盖文控员已填的值。
- **10 条新事件联动**（`modelcenter/wiring.py` 16 → **26**）：E09 检验判定且处置 ∈ {退货 / 让步接收 / 报废} → **自动生成 NCR**（幂等）· 外协回厂 → 来料检验草稿（构造器由质量域登记，S3 阶段的占位收口）· 质量与资产运维各单据的状态通知。开关键统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`。
- **7 个守卫**把「文案承诺了但实现没做」的校验真正落地：不合格处置必填（`91004`）· CAPA 未验证通过不可结案（`91004`）· 保养开始日期不得晚于完成日期 · 工装超过额定使用次数不可验证投用（只能报废）· 转台作业所用平台不得处于停用状态 · 被转台作业引用的平台 / 被工单引用的工装不允许删除（`97013`）· 机台计量超期禁止开工 / 复工 / 解冻（`69004`）。
- 新错误码 `91001`–`91005`（质量）/ `97012`–`97016`（资产运维），`app/core/response.py` 与 `frontend/src/api/types.ts` 双侧登记。
- 种子：菜单 `ModelCenter → McQuality`（6 个叶子：`Inspections` `ControlledDocs` `Nonconformities` `Capas` `InternalAudits` `QualityKpis`）与「生产资源 → `AssetMaint`」（6 个叶子：`MaintOrders` `Calibrations` `Fixtures` `SoftwareLicenses` `PlateLogs` `TurntableJobs`）+ 每资源 6 个基础码与全部边级码；处置字典补 `return`（退货，E09 三个触发处置之一）；`migrate_nav_zones.py` 已跑。
- **前端**：`api/quality.ts`（6 个台账客户端 + 受控文件提交审批）· `api/asset.ts` 追加 6 个资产运维客户端 · 12 个列表页（`modules/quality/pages/*` 6 个 + `modules/asset/pages/*` 6 个）· 4 个组件（`asset/components/{CalibDueBadge,LifeBar}.vue`、`quality/components/{DispositionTag,Capa8dPanel}.vue` —— 8D 面板只读）· `components/ledger/LedgerPage.vue` 新增**列 `slot` 透传**（只对显式声明 `slot` 的列生效，既有 11 个页面行为不变）· `components/ledger/options.ts` 新增 `label` / `fmt`（表格里的枚举码渲染成译文，不再显示裸英文码）；i18n 新增 `quality.json`（命名空间 29 → **30**）+ `asset.json` 追加 6 块 + `menu.json` 追加 14 键。
- 新增测试：`tests/test_quality.py` · `tests/test_asset_maint.py` · `tests/test_status_hint.py`（4 个读时状态只读不落库 + 校准超期拦截工单开工）。
- 文档：`docs/api-contract.md`（0.37.0 章节）· `docs/model-center-architecture.md`（S4 章节）· `CLAUDE.md`（0.37.0 小节）。

### Changed

- `modelcenter/refs.py`：`fixture` / `doc` 去掉 `probe`（表已落地 → 变硬引用，阻断状态分别是 `scrapped` / `void`）；新增 `work_order`（阻断 `frozen`）/ `plate`（阻断 `disabled`）/ `equipment`（阻断 `scrapped`）/ `ncr` 四类硬引用。
- `modelcenter/status_canon.py::STATE_LABELS` 登记 12 条新状态机的中文标签（状态值一律英文码，`tests/test_status_canon.py` 机械校验）。

### Fixed

- **台账导出 500（影响 S3 + S4 全部 23 类台账）**：导出用 `PageParams(page=1, size=100_000)`，而 `size` 被 `le=200` 收紧，构造时即抛 `ValidationError` → 改用 `SimpleNamespace(page=1, size=100_000)`（`apply_list_filters` 只读这两个属性，与 `asset/router.py` 导出同口径）。
- **台账导出 500（中文文件名）**：`Content-Disposition: attachment; filename="检验单.xlsx"` —— HTTP 头只能放 latin-1，starlette `init_headers` 抛 `UnicodeEncodeError`；改走仓库口径 `filename*=UTF-8''` **并 percent-encode**（前端 `parseContentDisposition` 会 `decodeURIComponent` 还原成中文）。
- **机台校准守卫此前是死代码**：`mes/guards.py::calibration_valid` 查 `status = 'overdue'`，而 `ast_calibration.status` 只有 `active` / `void`（超期是读时状态），列上永远匹配不到 → 守卫静默失效。现改为 `status='active' AND valid_until < 今天`，并保留「表不存在 / 列漂移时降级放行」。
- `asset.po.title` 在 zh-CN 语言包里重复出现两次（JSON 后者覆盖前者），去重后行为不变。
- **`tests/test_zz_purge.py` 的保留集断言未随 S4 更新**：`qms_controlled_doc` 登记进 `RETAINED_AUDIT_TABLES` 后，「保留集必须恰好是这 9 张」的两处断言（出参 + 服务端常量）必然失败 → 保留集改为 10 张，并把该表的清空前后行数一并纳入逐张校验。
- **备份用例在 Windows 上必然失败**：`tests/conftest.py` 把 `BACKUP_ROOT_DIR` 硬编码成 `/tmp`（Windows 上被解析成 `C:\tmp`），而 pytest 的 `tmp_path` 落在 `%TEMP%` 下 → `backup_dir()` 判定越界、`test_backup_run_list_download_delete` / `test_backup_retention` 报 `10005`。改为 `tempfile.gettempdir()`（Linux 上仍是 `/tmp` / `$TMPDIR`，与 pytest 临时根一致，CI 行为不变）。

## [0.36.0] - 2026-12-14

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 3 批 / 共 6 批：**数模资产与 CAM + MES 执行**。
> 11 张新表 · 11 条状态机 · 16 条事件联动 · 10 个新错误码 · 1 条新流程绑定 · 11 个前端列表页 + 1 个上传组件 + 2 个新 i18n 命名空间。
> 架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。

### Added

- **11 张新表**（迁移 `nw2b3c4d5e6_mc_digitalasset_mes.py`，**当前 head**，`down_revision = nv2b3c4d5e6_mc_project_core`，手写，**只建表不扩列**）：
  - 数模资产与 CAM：`das_asset_file`（唯一键 `(asset_id, revision_no, deleted)` —— 资产码跨版本共用）· `das_cam_toolpath`（刀路号**手填**）· `das_scan_check`；
  - MES 执行：`mes_clay_batch` · `mes_clay_material`（牌号**手填**）· `mes_work_order` · `mes_change_request` · `mes_am_job` · `mes_coat_job` · `mes_kitting` · `mes_outsourcing`。
  - 全部登记进 `maintenance/service.py::_PURGE_TABLES`（子表在前）与 `recycle.py::DELETED_AS_ID_TABLES`；**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` 写入时校验）；TEXT 列不给 DEFAULT；唯一键一律含 `deleted`。
- **两个新域的四件套**：`app/modules/digitalasset/`（prefix `/digitalasset`）与 `app/modules/mes/`（prefix `/mes`），各带 `flows.py`（共 11 条状态机）与 `guards.py`；`mes/flow_handlers.py` 放审批钩子；`main.py` 各挂一个 router 到 `/api/v1`。
- **台账九件套**（`modelcenter/ledger.py::register_routes`）：11 类单据的 `GET {path}` / `GET {path}/counts` / `GET {path}/meta`（字段规格 + 枚举选项）/ `POST {path}/export` / `POST {path}` / `GET·PUT·DELETE {path}/{rid}` / `GET {path}/{rid}/transitions` / `POST {path}/{rid}/transition` 收敛到一处装配。**这只是 HTTP 装配，不是元数据驱动的台账引擎** —— 业务规则（取号 / 唯一键 / 引用校验 / 删除保护）由各域 `service.py` 的显式函数提供，状态机在 `flows.py`，联动在 `wiring.py`，CI 全部可校验。
- **四个只收敛「无业务含义」的小工具**：`modelcenter/fieldspec.py`（未知字段**直接拒**、必填缺失**一次性汇总**、`select` 白名单 + `blocked` 硬拒）· `modelcenter/numbers.py`（取号**逐号试探**，计数器落后于存量数据时最多跳 200 个已占用号）· `modelcenter/refs.py`（硬引用 / 软引用分级；`probe=True` 指向后续批次才落地的表 → **表不存在按纯文本放行**，不因别的批次没上线而 500）· `modelcenter/crud.py`。
- **数模文件上传 / 下载**：`POST /digitalasset/asset-files/upload`（multipart snake_case；**只允许草稿行**；扩展名白名单与大小上限走 `settings`；流式读、超限即中断并删半截文件；回填 `file_name` / `file_size_mb` / `checksum_sha256`）· `GET /digitalasset/asset-files/{rid}/download`（归属鉴权 + 路径必须落在数模目录内 + `nosniff`）。数模文件**不进 `sys_attachment`**（GB 级 + 版本链 + 校验和）：落 `uploads/digital_asset/`，**软删不删盘**，回收站彻底删除时由 `recycle.register_purge_hook("das_asset_file", …)` 清盘，`_PURGE_UPLOAD_DIRS` 已登记 `digital_asset`。
- **4 个守卫**把「文案承诺了但实现没做」的校验真正落地：刀路行程 / 碰撞 / 过切三项必须都是 `pass`（`68002`）· 机台计量超期禁止开工 / 复工 / 解冻（`69004`；`ast_calibration` 由 S4 落表，**表不存在 / 列漂移时降级放行**）· **首件未判定禁止完工**（`69004`，超规格增强；**只看已落库的行**，请求里带不算数）· 喷涂放行单必须是 `pass`（`69004`）。
- **1 条新 `FlowBinding`**（`approval/registry.py::BINDINGS` 21 → **22**）：`mc_change_request`（`mc_change_request_approve`，`pass_through=False`，`submit_perm=mes:changeRequest:submit`），流程定义随种子落库。`POST /mes/change-requests/{rid}/submit` 发起审批；`submit` / `approve` / `reject` 三条边 `engine_bound=True`（人工流转一律 `67007`）。
- **16 条事件联动**（`modelcenter/wiring.py`，经 `approval/wiring.py::install()` 显式装配）：开关键 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`；**写库 = critical（失败回滚业务事务）、纯通知 = 非 critical**（`publish` 已对非 critical 做 SAVEPOINT 隔离）。含刀路下发 → 同 NC 校验和的未判定工单转「首件待判定」· 工单完工 → 幂等写 0 值人工成本行 · 外协验收 → 幂等写外协成本行 · **齐套就绪 → 按 `status='effective'` 的 BOM 批量建工单草稿**（判重 `(project_no, part_no)`；引用不到 `ast_item` 的子件行跳过并计入清单，不把齐套卡死）。收件人按**岗位**（`mc_*` 角色）反查；种子只建角色、不建用户，管理员绑定人员前通知解析为空（刻意）。
- 新错误码 `68001`–`68005`（数模）/ `69001`–`69005`（MES），`app/core/response.py` 与 `frontend/src/api/types.ts` 双侧登记。
- 种子：菜单 `ModelCenter` → `McDigitalAsset` / `McMes` → 11 个叶子（`AssetFiles` `CamToolpaths` `ScanChecks` `ClayBatches` `ClayMaterials` `WorkOrders` `ChangeRequests` `AmJobs` `CoatJobs` `Kittings` `Outsourcings`）+ 每资源 6 个基础码与全部边级码；`migrate_nav_zones.py` 已跑。
- **前端**：共享件 `src/components/ledger/{LedgerPage.vue,util.ts,options.ts}`（由 `GET {path}/meta` 驱动字段与枚举）· 11 个列表页（`modules/digitalasset/pages/*` 3 个 + `modules/mes/pages/*` 8 个）· `modules/digitalasset/components/AssetFileUpload.vue`；i18n 新增 `digitalasset.json` / `mes.json`（**域名即根** → 运行时键 `mes.workOrder.action.start`，与后端 `Edge.label_key` 对齐），命名空间 27 → **29**。
- 新增测试：`tests/test_digitalasset.py` · `tests/test_mes.py` · `tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 16 个开关键）· `tests/test_linkage_idempotent.py`（同一事件发两次不重复建单）· `frontend/src/components/ledger/util.test.ts`。
- 文档：`docs/api-contract.md`（0.36.0 章节）· `docs/model-center-architecture.md`（S3 章节）· `CLAUDE.md`（0.36.0 小节）。

### Changed

- `docs/model-center-architecture.md` 的收件人口径改为按场景区分：「谁在这个岗位上」用 `recipients.py::notify_by_role`（S3 的 16 条联动都是这一类），「谁有该操作权限」用 `notify_by_perm`。

### Fixed

- `frontend/src/components/ledger/util.ts::toSnake` 只在「小写/数字 → 大写」的边界插下划线（数字本身不拆），修掉 `checksumSha256` 被转成 `checksum_sha_2_5_6`、对不上后端列名的问题（`util.test.ts` 有回归断言）。
- 工具路列表页移除不在 `filter_cols` 白名单里的 `travel_limit_check` 筛选项（白名单外的列会被后端静默忽略）。

## [0.35.0] - 2026-12-13

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 2 批 / 共 6 批：**项目核心** —— 评审 / WBS 排期与进度 / 成本归集 / 结项。
> 报价与结项两条线在本批接入审批引擎（`project_quote` / `mc_project_closure`，均 `pass_through=False`，**不允许人工直通**）；
> 5 张新表 · 10 个新错误码 · 2 条新流程绑定 · 5 个新前端页面 + 1 个新组件。架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。

### Added

- **5 张新表**（迁移 `nv2b3c4d5e6_mc_project_core.py`，**当前 head**，`down_revision = nu2b3c4d5e6_mc_master_data`，手写）：`prj_review`（评审轮次）· `prj_review_item`（评审意见）· `prj_task_progress_log`（WBS 进度日志）· `prj_cost_ledger`（成本归集台账）· `prj_closure`（结项单，唯一键 `(project_id, deleted)` = 一个项目同时只有一张生效单）。全部登记进 `maintenance/service.py::_PURGE_TABLES`（子表在前）与 `recycle.py::DELETED_AS_ID_TABLES`。
- **项目评审**（`project/review_router.py`）：`GET/POST /project/reviews` · `GET /project/reviews/counts` · `GET/PUT/DELETE /project/reviews/{rid}` · `GET /project/reviews/{rid}/transitions` · `POST /project/reviews/{rid}/transition` · `POST /project/reviews/{rid}/items` · `PUT/DELETE /project/review-items/{iid}` · `POST /project/review-items/{iid}/close` · `POST /project/review-items/{iid}/reopen`。
  - 轮次 `open → closed`，`close` 边带「**无未关闭意见**」守卫；**关闭意见必须填 `closeEvidence`**（这是评审闭环的判定依据）；已关闭轮次即证据，改 / 删 / 新增意见 / 重开意见一律 `99113`。删除轮次级联带意见进回收站。
  - 评审**不是审批单据**（不进审批引擎），新建 / 编辑只有「保存」一个按钮。
- **WBS 排期与进度**（`project/gantt.py` + `project/wbs_router.py`）：`POST /project/projects/{pid}/apply-template`（`project:template:apply`）· `POST /project/projects/{pid}/autodocs`（`project:template:autodoc`）· `POST /project/project-tasks/{tid}/progress`（`project:progress:edit`）· `GET /project/project-tasks/{tid}/progress-logs`（`project:list`）。
  - 排期算法：固定工期优先 → 柔性按权重分摊 → **最多压缩 3 轮** → 前推 `ES = max(前置 EF) + 1` → 跨度短于窗口时拉伸一次；出参 `applied{created, updated, tasksCreated, totalDays, compressRounds, stretched, spanDays}`。**已有 WBS 且未传 `replace` 时拒绝（`99121`）** —— 不悄悄把现场进度抹掉。
  - 自动单据注册表 `project/autodocs.py`：构造器由单据所属域登记，**未登记 → `pending` 而非 500**（批次落地顺序不该让端点崩）；**幂等靠构造器 `exists`**；显式 `docTypes` **覆盖**每行自己的 `auto_docs`。
- **成本归集台账**（`project/cost_router.py`）：`GET/POST /project/costs` · `GET /project/costs/summary?projectId=` · `GET/PUT/DELETE /project/costs/{cid}` · `POST /project/costs/export`。**只有 `source_type='manual'` 行可人工改删**（否则 `99117`）；`baseline` = `source_type='quote'`，`actual` = 其余；汇总 `{byType, bySource, baseline, actual, total}`。成本**永不与 `fin_settlement` 合并**（内部口径 vs 对客户口径）。
- **项目结项**（`project/gates.py` + `project/closure_router.py`）：`GET/POST /project/closures` · `GET /project/closures/counts` · `GET /project/closures/gates?projectId=` · `GET/PUT/DELETE /project/closures/{cid}` · `POST /project/closures/{cid}/submit` · `GET /project/closures/{cid}/transitions`。
  - **结项门禁注册表** `gates.py`：内置 `wbs_done`（无 WBS 行 = 未通过）+ `review_closed`；未注册门禁（如 S5 的 `shipment_signed`）不出现在出参；出参 `{code, label, passed, detail}` + 汇总 `{projectId, projectNo, items, passed, blocked}`。
  - `submit` **先过门禁（`99119`）** 再 `registry.submit_flow("mc_project_closure")`；通过后落 `close_date` / `archived_at` / `archived_by` / `costSummary` **快照**并把项目推进到 `closed`；只有 `docs_ready` 可改删（`99120`）。`transitions` 恒空（三条边全部 engine-bound）。
- **2 条新 `FlowBinding`**（`BINDINGS` 19 → **21**）：`project_quote`（`project_quote_approve`）与 `mc_project_closure`（`mc_closure_approve`），均 `pass_through=False`；两个流程定义随种子落库（各 2 级顺序审批），否则功能开箱即不可用。报价 SoD「**编制人不得自批**」在 `on_quote_approved` 里判（`99105`，`registry.apply_result` **裸调用钩子** → 违规即整笔审批回滚）。
- 新错误码 `99112`–`99121`（评审 / 进度 / 成本 / 结项 / 模板套用），`app/core/response.py` 与 `frontend/src/api/types.ts` 双侧登记。
- 种子：3 个菜单（`ProjectReviews` `ChatDotRound` / `CostLedger` `Coin` / `ProjectClosures` `Stamp`）+ 19 个按钮权限；`project:progress:edit` 挂「项目」、`project:template:{apply,autodoc}` 挂「工艺模板」；2 个字典 `mc_review_conclusion` / `mc_cost_source`；状态标签 `prj_review` / `prj_closure` 登记进 `modelcenter/status_canon.py`。
- **前端**：页面 `project/pages/{ReviewList,ReviewDetail,CostLedgerList,ClosureList,ClosureDetail}.vue` · 组件 `project/components/ReviewItemTable.vue` · 深链 `/project/reviews/:id` `/project/closures/:id`；`ProjectList` 详情抽屉补「套用工艺模板 / 生成自动单据」与 WBS 行「录进度 / 进度轨迹」+ `wbsCode` 列；i18n zh-CN / en-US 同步。
- 新增测试：`tests/test_project_core.py` · `tests/test_gantt_schedule.py` · `tests/test_autodocs_idempotent.py` · `tests/test_quote_sod.py` · `tests/test_closure_flow.py`。

### Changed

- **报价与结项的 `submit` / `approve` / `reject` 三条边改为 engine-bound**（`Edge.engine_bound=True`）：人工调 `POST …/transition` 报 `67007`，`GET …/transitions` 不再输出它们；前端「提交审批」改为独立按钮走 `POST …/submit`（`useFlowCapability` + `v-permission`）。报价仅剩人工边 `revise`（`project:quote:edit`）与 `void`（`project:quote:void`）。

### Fixed

- **报价表单「提交审批」会必然失败（`67007`）**：`QuoteForm` 提交时调的是人工流转接口，而提交边已交给审批引擎驱动；现改走 `POST /project/quotes/{id}/submit`。
- **项目 / 报价导出的筛选条件被静默忽略**：导出端点按 `request.query_params` 过滤（与列表同一套），此前却把条件放进请求体；现统一走查询串。
- **列表「重置」按钮不清搜索框**：`SearchBar` 只 `emit('reset')`、`useListPage.reset()` 只清自己的 `query`，而关键词在页面自己的 `searchModel` 里 → 点重置后仍按旧关键词过滤。`ProjectList` / `QuoteList` 及本批新页面统一改为「先清 `searchModel` 再 `list.reset()`」。

## [0.34.0] - 2026-12-13

> 模型中心（塑车云脑功能规格在 bizSys 内**原生重建**）第 1 批 / 共 6 批：**基础层**。
> 不整合、不移植 —— 塑车云脑只作功能规格，其代码 / SQLite 库 / 原生 JS 前端一律不搬，**不做数据导入**；
> `塑车云脑/` 目录永不入库。本批交付：统一单据状态机框架 + 项目报价 / 费率卡 / 工艺模板 + 15 处扩列 + 种子。
> 架构与六批节奏见 [`docs/model-center-architecture.md`](docs/model-center-architecture.md)。

### Added

- **统一单据状态机框架 `app/common/transitions.py`**（跨域基建）：`Edge`（源 → 目标 + 动作码 + 权限点 + 必填字段 + 前置守卫）与 `Flow`（状态全集 + 边全集），`register_flows` / `flow_of` / `edges_from` / `transitions_out` / `apply_transition` / `flow_states` / `iter_edges`。各域在自己的 `flows.py` 声明 `Flow`，经 `approval/wiring.py::install()` **显式幂等注册**（不靠模块级 import 的隐式副作用）。两个统一端点 `GET <资源>/{id}/transitions`（前端 `TransitionBar.vue` 据此渲染按钮、按 `allowed` 置灰、缺字段时弹 `NeedFields.vue` 补齐）与 `POST <资源>/{id}/transition`（请求体 `TransitionIn(action, values)`）。
  - `apply_transition` 顺序固定：**校验边 → 权限 → `need` 必填 → guard → 写 status/version → `db.flush()` → `publish(DocumentStatusChanged)`**；**不 commit、不写审计**（归 router）。
  - 入口权限宽、边权限严：入口 `require_any_perm(*该 Flow 全部边权限 + "<域>:<资源>:transition")`，具体那条边的权限仍由 `apply_transition` 单独校验。
  - `need` 字段既校验也**写回对象同名列**；`values` 的**列名与 camelCase 别名双收**（`reject_reason` / `rejectReason`）。
  - 新错误码 `67001`–`67007`（`MC_TRANSITION_NOT_ALLOWED` / `MC_TRANSITION_NEED_FIELDS` / `MC_TRANSITION_GUARD_BLOCKED` / `MC_FLOW_NOT_REGISTERED` / `MC_TRANSITION_ACTION_UNKNOWN` / `MC_STATUS_LABEL_MISSING` / `MC_TRANSITION_ENGINE_BOUND`），双侧登记。
- **项目报价**（新表 `prj_quote`，**独立于**销售域 `sales_quotation`）：`GET/POST /project/quotes` · `GET /project/quotes/counts` · `GET/PUT/DELETE /project/quotes/{qid}` · `POST /project/quotes/export` · `GET /project/quotes/{qid}/transitions` · `POST /project/quotes/{qid}/transition`。报价**不取单号**（标识 =「项目 + 版本号」，唯一性 `99107`）；**合计一律服务端算**（`QuoteIn` 不含 `totalAmount`）；**编制人不得自批**（SoD 守卫 `99105`）。新错误码 `99104`–`99107`。
- **费率卡**（新表 `prj_rate_card`）：`GET/PUT /project/rate-cards` —— 目录**派生自工艺模板工序行 `work_catalog` 并集**，未配置行 `id=0` / `configured=false`，保存按 `(category, name)` upsert。错误码 `99108`–`99109`。
- **工艺模板**（新表 `prj_process_template` + `prj_process_template_item`）：`GET /project/templates` · `GET /project/templates/{code}`；种子 `app/seeds/process_templates.py`（3 模板 / 32 条工序行，幂等）。错误码 `99110`–`99111`。
- **`app/modules/modelcenter/`**：`GET /modelcenter/ping`（仅登录，平台自检）、`status_canon.py`（状态词表，机械禁止中文枚举值）、`recipients.py`（**按权限点反查**收件人再走 `notify()`，优于「取角色下第一个活跃用户」）。
- **种子**：23 个 `mc_*` 字典 · 22 条编号规则 · 8 个 `mc_*` 角色（**只建角色、不建用户**）· 3 个菜单（`ProjectQuotes` / `RateCards` / `ProcessTemplates`，与「项目」平级挂在业务中心下）。
- **迁移 `nu2b3c4d5e6_mc_master_data.py`**（**当前 head**，`down_revision = nt2b3c4d5e6`）：4 张新表 + **15 处既有表扩列（65 列）** + `hr_timesheet` 唯一键 `uq_hr_timesheet_user_date_task` → `uq_hr_timesheet_user_date_task_kind`（加 `kind`，同一天同一任务可既报人工工时又报机时工时）。**手写而非 autogenerate**（`alembic check` 在本批次之前即为红，迁移只关闭本批次自己的 diff）；NOT NULL 扩列一律带 `server_default`，JSON 文本列 `nullable=True`（MySQL TEXT 不能带 DEFAULT）；跨域引用**不建 DB 外键**。
- **前端**：页面 `project/pages/{QuoteList,QuoteDetail,RateCardList,TemplateList}.vue` · 组件 `project/components/{QuoteForm,TemplatePreview,ProjectSelect}.vue` · 共享件 `components/flow/{TransitionBar,NeedFields}.vue`（任何走统一状态机的单据都能用）· 深链 `/project/quotes/:id`。
- 新增测试：`tests/test_transitions.py` · `tests/test_status_canon.py` · `tests/test_process_templates.py` · `tests/test_numbering_mc.py`。
- 文档：`docs/model-center-architecture.md`（新增）· `docs/api-contract.md`（0.34.0 章节）。

### Fixed

- **带返回注解的端点此前会静默绕过统一信封**：FastAPI 0.143 对 `def ping() -> dict` 这类端点序列化后产出的是**普通 `Response` + `media_type=application/json`**，不是 `JSONResponse`；`EnvelopeRoute` 只认 `JSONResponse` 就原样放行，前端按 `code === 0` 拆封拿到裸 dict 直接崩。现按「非流式 + JSON 媒体类型 + 有 body」判定；同时**带 `Content-Disposition` 的响应一律原样放行**（文件下载 —— 流程包导出正是 JSON 媒体类型的下载）。
- 费率卡保存此前只认 `hourRate`：router 传的是 `CamelModel.model_dump()`（snake_case `hour_rate`），会把费率**静默存成 0**；现两个键双收。

### Security

- `塑车云脑/`（含真实客户名与合同金额的 `data/ops.db`）加入 `.gitignore`，并加 CI 检查 `git ls-files 塑车云脑` 非空即失败；塑车云脑的 9 个测试账号**不种子化**；**不做数据导入**（真实项目与客户手工重建）。

---

## [0.33.0] - 2026-12-13

> 收敛批次第 6 步（其余低危项）：四类「两份真相 / 死代码」的历史遗留 —— 任务分组字典在任务域与项目域**各抄一份**、`sys_notify` 有 7 处**绕过统一入口**直接 `db.add(Notify(...))`、`crm_partner_staff.visitor_id` 是一个**全仓无写入**的死列、追溯的「报告输出」节点只存一段**自由文本**（与 `rpt_report` 各说各话）。另：流程注册表里 `settlement` 的 `submit_from` 与 `invoice` 的 `model_path` 经勘察**已是修正后的状态**，本批次无需改动。

### Added

- **`app/services/task_groups.py`（跨域只读服务）**：任务类型 → 角色分组的 `TYPE_TO_GROUP` / `GROUP_CN` / `role_group_of` **单一来源**；任务域 `task/extension.py` 重新导出（`ext.GROUP_CN` / `ext.role_group_of` 照旧可用），项目域 `project/service.py` 改为 import。
- **`app/services/report_refs.py`（跨域只读服务）**：按报告号解析 `rpt_report`（只认未软删），`resolve()` / `resolve_many()` / `task_report_numbers()`；任务域据此在写入时校验、出参时回显报告的**权威状态**。与 `resource_refs.py` / `sample_movements.py` 同规格：只读、不 commit。
- 新错误码 `60025`（`TASK_TRACE_REPORT_NOT_FOUND`）：「报告输出」节点必须关联本任务下真实存在的报告，双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。
- 手写迁移 `nt2b3c4d5e6_drop_partner_staff_visitor_id.py`（**当前 head**，`down_revision = ns2b3c4d5e6`）：inspector 守卫下删 `crm_partner_staff.visitor_id` 列与索引；`downgrade()` 把列与索引加回来（列可空，存量数据不需要回填）。已在 scratch 库验证 upgrade / downgrade 与两侧幂等。
- 新增测试 `backend/tests/test_lowrisk_cleanup_033.py`（6 例：分组字典单一来源 / `sys_notify` 唯一写入口源码扫描 + 去重与剔除操作者 / 死列三处下线 / 追溯报告校验四种拒绝 + 权威状态回显 / 非报告节点仍接受自由文本）。

### Changed

- **`sys_notify` 收敛为唯一写入口**：`app/common/notify.py::notify()` 新增 `create_by` 参数，7 处直接 `db.add(Notify(...))` 全部改走它 —— AI 每日摘要（`aicenter/digest.py`）、审批结果通知（`approval/notifications.py`）、邮箱自助注册通知管理员（`auth/email_login.py`）、结算单待客户确认（`finance/router.py`）、审批待办提醒（`integration/notifier.py`）、OA 催办（`oa/service.py`）、任务指派通知（`task/service.py`）。口径（收件人去重 / 剔除操作者 / flush 时机）从此只有一份。
- 追溯出参新增 `refId` / `refStatus` / `refLinked`（列表、创建响应、操作流程图三处一致）：报告状态以 `rpt_report` 为准，追溯行只回显。前端追溯列表在单号旁显示报告状态标签，填报弹窗在选中「报告输出」时提示必须填本任务下已存在的报告号。

### Removed

- `crm_partner_staff.visitor_id` 死列（模型、`_staff_out` 的 `visitorId`、前端 `PartnerStaff` 类型、迁移）：该列注释写「访客档案 id（B3 预登记）」，但登记、审核与访客域都**没有任何一处写入**，出参恒为 null，列表里还挂着一个永远为空的索引。

### Fixed

- 追溯「报告输出」节点此前只存自由文本 `ref_no`，既不校验报告是否存在、也不校验是否属于本任务 —— `task_trace` 与 `rpt_report` 是两份可以各说各话的记录（追溯里写着「报告已输出」，报告其实不存在 / 已删除 / 属于别的任务）；现写入时校验（不存在 / 已软删 / 属于别的任务 / 空号一律 `60025`，报错里提示本任务现有报告号），出参回显报告权威状态。
- 任务分组字典此前在 `task/extension.py` 与 `project/service.py` 各有一份拷贝，改一处忘另一处就会让「任务列表的分组」与「项目甘特的分组」漂移；现单一来源（回归用例断言两侧是同一对象）。
- 迁移漂移检测脚本的 fake 检查器补 `get_indexes`（`scripts/check_migration_drift.py::_FakeInspector`）：本批次的死列下线迁移用 `inspect(bind).get_indexes` 做幂等守卫，fake 没这个方法会让「迁移链全量重放」直接报错 —— 漂移检测等于静默漏查。

---

## [0.32.1] - 2026-12-13

> 基于 0.32.0 收敛批次之后：测试债清零（186 failed → 0）+ 四处产品缺陷修复；上游 CI 的 Ruff 步骤恢复通过。

### Fixed

- **`require_manual` 无定义分支误杀直通**：流程开关启用但业务**未配置流程定义**时，任务/结算单提交被 70005 拦死（生产未建 task 定义 → 核心提交不可用）。现按「无定义 → 直通」放行（与 `test_missing_definition_falls_back_to_pass_through` 口径一致）；有定义的拦截保留。
- **OA 改派/终止等端点必 500**：`oa/router.py::_user_or_404` 的 `return u` 被上游误写到下一个函数 `_with_q` 里（不可达死代码 + F821），函数永远返回 `None`。已归位。
- **「我发起的」未读角标恒为 0**：`approval/service.py::unread_counts` 批量版把水位条件 `or_` 直接 AND 到查询上，**没有水位的实例被整体过滤**（与单条版 `unread_count` 口径不一致）。补 `instance_id.not_in(已水位)` 兜底。
- **内网访客提交响应缺 `flowInstanceId`**：`_out_visit` 未回传流程实例 id，前端无法跳审批详情（门户侧仍按 P1-46② 不回传）。
- **测试套件**：186 failed / 574 passed → **776 passed / 0 failed**。覆盖弱口令表、AI mock 签名、流程直通口径、分页/过滤参数格式、P1-12/P1-32①/P1-35/P1-46② 等上游新安全语义对齐、测试库 Redis/备份目录隔离、admin 改密测试恢复口令等。
- **Ruff 13 处存量违规清零**（`ruff check app tests` 全绿）——上游 CI 自 `d94dca6` 起死于该步骤，pytest / alembic 已 8 天未跑。
- **CSP 拦掉了 anti-FOUC 主题脚本**：nginx `script-src 'self'` 与注释声明的口径不符（注释说用 unsafe-inline、实现没加），index.html 的主题/密度/强调色恢复内联脚本被拦 → 暗色主题刷新闪白。按 sha256 精确放行该脚本，不引入 `unsafe-inline`。

---

## [0.32.0] - 2026-12-13

> 收敛批次第 5 步（资源引用）：七维分配的资源此前是**纯文本**（前端只提交 `resourceName` / `resourceCode`，`resource_id` 永远是 NULL），授权台账的设备 id 是**手敲数字**。后果有三：排程的「时段独占」按 `(dimension, resource_id)` 占用 → id 为空等于**不占资源**；B9-C3「派『机』要持有覆盖该设备的授权」因没有设备 id 而**形同虚设**；手敲的设备 id 可以指向不存在的设备（fail-closed 口径下永远匹配不上 = 静默失效）。本次按维度拆出类型化引用列并**写入即校验**。

### Added

- **`app/services/resource_refs.py`（跨域只读服务）**：把「某个维度上的 id 到底指向哪张主数据表」收成一处 —— 人 → `sys_user`（`username` / `name`）、机 → `ast_equipment`（`equipment_no` / `name`）、料 → `ast_item`（`code` / `name`）、样车 → `ast_prototype`（`code` / `name`）。`resolve()` 只认未软删的行；`options()` 给前端选择器用（设备 / 样车排除 `scrapped`、物料排除 `disabled`，而 `resolve()` **不过滤状态** —— 已关联的存量引用必须仍能解析，否则历史单据会突然「查不到资源」）。与 `app/services/sample_movements.py` 同规格：只读、不 commit。
- **`task_assignment` 四条类型化引用列** `person_id` / `equipment_id` / `material_id` / `vehicle_id`（BigInteger，可空，带索引）；`task/models.py::MASTER_DIMENSIONS` 声明有主数据的维度，`ref_id`（类型化列优先、回落 `resource_id` 兼容镜像）与 `ref_linked` 是**唯一读取口径**。
- 候选下拉端点 `GET /task/assignment-options`（`task:assignment:edit` 或 `task:list` 任一）与 `GET /hr/authorizations/options/devices`（`hr:authorization:list`）—— **挂在本域自己的权限上**，不让用户为了选台设备去要资产域权限。
- 新错误码 `60022`（主数据维度必须选资源）/ `60023`（资源不存在或已删除）/ `60024`（无主数据的维度不接受资源 id）/ `63020`（授权设备不存在），双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。
- 手写迁移 `ns2b3c4d5e6_assignment_resource_refs.py`（**当前 head**，`down_revision = nr2b3c4d5e6`）：加 4 列 + 索引，按维度 `UPDATE ... JOIN` 只回填**未软删**的主数据；`downgrade()` 先删索引再删列。
- 新增测试 `backend/tests/test_assignment_resource_refs.py`（5 例：主数据维度必填 / 存在性 / 编码名称派生 / 自由文本维度拒收 id / 换维度重校验并清空旧引用 / 候选端点 / 授权设备写入即校验）。

### Changed

- **写入即校验**（`task/extension.py::apply_resource`）：人 / 机 / 料 / 样车四维 `resourceId` 必填且必须命中主数据，`resourceCode` / `resourceName` **一律由主数据派生**（客户端传的文本被忽略 —— 这正是「纯文本输入」要堵的口子）；法 / 环 / 测 / 安四维没有主数据，只接受文本，**给了 id 直接报 60024**（避免「在方法维度上挂了一个人员 id」这种静默错配）。换维度时先清空四条类型化列，不留上一维度的 id。
- **B9-C3 派工授权校验从「只在创建时跑」扩到编辑 / 确认**：`task/process_router.py::_assert_assignment_auth` 读 `row.ref_id`（不再读请求体），引用变更或状态进入 `allocated` / `confirmed` 时重跑。
- 排程域 14 处 `a.resource_id` 全部改读 `a.ref_id`（`production/service.py`）—— 此前 id 为空的分配行在「时段独占」里等于不存在。
- 授权台账 `scope_device_id` 在创建 / 编辑时校验存在性（`63020`），`scope_device_name` 由设备台账派生（截断 64）；**存量悬空 id 不做数据清洗** —— 置空等于把「限某设备」放宽成「不限设备」，那是**放宽权限**，迁移绝不能做。
- 前端：分配弹窗主数据维度改用 `RemoteSelect` 远程选择（`TaskProcessPanel.vue`），无主数据维度保留纯文本输入；授权台账的设备改用 `RemoteSelect`（`AuthorizationList.vue`），手填设备名的输入框删除。

### Fixed

- 分配行出参 `resourceId` 此前恒为 NULL（前端不提交）→ 排程时段独占与派工授权校验两处口径**同时失效**；现由 `ref_id` 统一输出，并新增 `resourceLinked` 标明是否已关联主数据（兼容镜像只对历史行回落）。
- 派工授权校验此前**只在创建接口里跑、且读的是请求体里的 id** —— 编辑接口完全没有这道闸门（换维度、换资源、置 `confirmed` 都不校验）；现新建与编辑共用 `_assert_assignment_auth`，且读落库后的 `row.ref_id`。

---

## [0.31.0] - 2026-12-13

> 收敛批次第 4 步（员工主数据）：`sys_user` 与 `hr_employee` 重叠 7 个业务字段，此前只同步 `employee_no` / `hire_date`，其余 5 个各写各的、会漂移 —— 审批链（`DEPT_LEADER` / `SUPERVISOR_CHAIN`）、工时归属与 B9 授权台账认的都是「人」，两侧不一致时认错人。本次把 **HR 档案定为唯一真相源**，账号侧同名列降级为派生副本。

### Added

- **`hr/employee.py` 主数据派生**：`DERIVED_USER_FIELDS`（`name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date`）+ `archive_of_user()` + `sync_user_redundant()`（派生 6 列 + 由 `sys_dept` 派生 `dept_name` + 同步主部门任职）+ `_backfill_archive_from_account()`（绑定时**只补空**、不覆盖档案已有值 —— 单点真相源不以丢数据为代价；工号回填带唯一键保护，`hr_employee.employee_no` 的唯一索引含软删行，已被占用则不回填）。
- 新错误码 `63019`（`HR_ACCOUNT_DERIVED`）：账号已绑档案时本人改电话 / 邮箱直接拒绝，双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。
- 账号出参新增 `employeeBound` / `employeeId`（`GET /admin/users`、导出、`GET /auth/profile`）；前端「用户管理」据此把姓名 / 部门 / 手机 / 邮箱 / 工号 / 入职日期置灰并提示「由员工档案派生」，列表加「档案派生」角标；个人档案页联系方式同步只读。
- 手写数据迁移 `nr2b3c4d5e6_employee_master_data.py`（**当前 head**，`down_revision = nq2b3c4d5e6`）：① 回填档案空值（只补空）② 档案 → 账号派生 ③ `dept_name` 由 `sys_dept` 派生、主部门任职对齐（软删的任职行**复活**为主部门任职 —— `sys_user_dept` 唯一键 `(user_id, dept_id)` 不含 `deleted`，补插会撞键）、缺失任职补建。`downgrade()` 为空（纯数据收敛，不可逆）。
- 新增测试 `backend/tests/test_employee_master_data.py`（HR 改档案 → 账号六列 + 任职跟着变 / admin 提交的主数据被忽略 / 局部 PUT 不误伤 / 本人改联系方式 63019 / 先建档后绑定的补空与派生 / 部门成员写穿到档案）。

### Changed

- **`PUT /admin/users/{uid}` 改为合并语义**（新 `UserUpdateIn`，全字段可选，按 `model_fields_set` 合并）：前端「启停用」只发 `{status}` 不再 422，也不再把姓名 / 部门 / 手机 / 邮箱 / 工号 / 入职日期重置成 schema 默认值。
- **已绑档案的账号**：admin 编辑请求体里的派生字段一律忽略（账号侧只读）；`job_level` / `status` / 角色 / 密码照常生效 —— `status` **刻意不收敛**，账号启停用与人事事务（离职禁号 / 返聘恢复）仍由账号生命周期维护，语义与档案 `status` 不同。
- **组织架构维护写穿到档案**：`PUT /admin/depts/{did}/members` 把主部门变更同步到绑定的员工档案，并写一条 `hr_org_change` 组织变更快照 —— 否则账号与档案立刻漂移。
- 员工档案**建档即绑定**改走 `link_user()`（先补空再派生），与「编辑时绑定」同口径；原先直接派生会把账号上已有的部门 / 手机 / 邮箱清成档案的空值。
- 企微模拟组织种子建完档案后走一遍派生，保证「账号 = 档案」的口径在种子里也成立。

---

## [0.30.0] - 2026-12-13

> 收敛批次第 3 步（附件体系）：7 套各自为政的附件实现收敛为一张多态归属表 `sys_attachment` + 一个公共模块，校验强度、删除语义、下载响应头与归属鉴权统一口径。

### Added

- **全站统一附件 `app/common/attachments.py`**：新表 `sys_attachment`（复合主键 `domain` + `id`，按域保留存量 id —— `oa_instance.data` JSON、`rpt_report.file_id/pdf_file_id`、`kb_document.file_id`、`kb_version.file_id`、`crm_customer.license_file_id` 的既有引用零改动）。多态归属 `owner_type/owner_id` + 二级引用 `ref_type/ref_id`，**不建外键**（外键会让回收站的 `_purge_children` 反向扫描把 7 个域绑死在一张表上）；「删父即删附件」改由各域注册的回收站钩子承担。
- 统一能力：扩展名白名单 + **内容魔数校验**（jpg/png/gif/webp/bmp/pdf/zip/rar/7z 验魔数，OOXML 必须是含 `[Content_Types].xml` 的 ZIP，OLE2 验 8 字节头；无签名格式 txt/md/csv/rtf/wps/et/dps 跳过不拒）、统一存储 `uploads/<storage_dir>/<uuid4hex>[.ext]`、存储名守卫（`[a-f0-9]{32}(\.[a-z0-9]{1,8})?`）阻断 `../` 穿越、统一下载响应（`Content-Disposition` + `X-Content-Type-Options: nosniff`，仅白名单类型允许 `inline`）。
- 回收站打通：`soft_delete()` 登记 `sys_recycle_bin`（`meta.domain`），`recycle.COMPOSITE_KEY_TABLES` 支持复合主键的恢复 / 彻底删除；彻底删除时由 `PURGE_HOOKS["sys_attachment"]` 删盘。
- 手写迁移 `nq2b3c4d5e6_unified_attachments.py`（**当前 head**）：回填 7 个来源（合同 / 往来单位 / 报告 / OA / 反馈 / 知识库 / AI 知识库）并**按域原 id 保留**，逐域校验行数一致后删旧表与旧列；`downgrade()` 重建旧表并把行搬回。Windows 上 `contract\uuid` 形态的路径统一归一为 `/`。
- 新增测试 `backend/tests/test_unified_attachments.py`（复合主键同 id 跨域 / 伪装扩展名拒绝 / 下载响应头 / 软删不删盘 + 回收站恢复 / 彻底删除删盘 / 父单据删除后下载失效 / 拒绝绑定他人附件 / 存储名穿越守卫）。

### Changed

- 合同、往来单位、报告、OA、反馈、知识库、AI 知识库 7 个域的附件读写全部改走统一模块；**端点路径、权限码与出参形状全部不变**，前端无需改动。
- **删除语义统一**：附件软删**不再立即删盘**（与知识库 `kb_file` 一致），文件由回收站保留期到期 / 彻底删除时清理；恢复后可直接重新下载。
- 附件下载统一加 `X-Content-Type-Options: nosniff` 与 `Content-Disposition`。
- `maintenance/service.py`：`_PURGE_TABLES` 以 `sys_attachment` 取代 6 张旧附件表，`_PURGE_UPLOAD_DIRS` 补 `ai` 目录。
- `alembic/env.py` 显式导入公共附件模型；`scripts/clean_test_prefix_data.py`、`scripts/gen_demo_data.py`、`scripts/phase2_backdate.py` 改用 `sys_attachment`。
- `tests/conftest.py` 显式删掉残留测试库的 `ai_knowledge.attachment_path/name`（`create_all` 不会给已存在的表删列，NOT NULL 残留列会让种子插入报 1364）。

### Removed

- 6 张旧附件表与对应模型：`ctr_contract_attachment`、`crm_partner_attachment`、`rpt_file`、`oa_attachment`、`fb_attachment`、`kb_file`。
- `ai_knowledge.attachment_path` / `attachment_name` 两列（附件改落 `sys_attachment`，`domain='ai'` / `owner_type='ai_knowledge'`）。

### Fixed

- 修复 `app/core/signature.py`、`app/modules/visitor/models.py`、`app/modules/maintenance/scheduler.py`、`app/modules/oa/service.py`、`app/modules/portal/service.py`、`app/modules/task/router.py` 及 4 个测试文件里既有的 ruff 违规（`ruff check app tests` 现已全绿）。

### Security

- **伪装扩展名一律拒绝**：此前只有部分域验内容魔数，现全站统一校验（例：`.png` 里塞任意字节 → `10001`）。
- **存储名守卫**：非 uuid 形态的 `storage_name` 一律按「文件不存在」处理，杜绝目录穿越读取任意文件。
- **下载不再可嗅探**：统一 `nosniff` + 附件式 `Content-Disposition`，避免上传的 HTML/SVG 在浏览器里被当页面执行。

## [0.29.0] - 2026-12-13

> 收敛批次第 3 步（营收看板归属）：营收指标服务从 sales 域下沉到 finance 域，状态白名单与归期规则收敛为单一常量并供列表复用。

### Added

- **营收指标服务 `app/modules/finance/metrics.py`**：`build_board()` / `resolve_range()` 与三口径口径说明（`CALIBER` / `CALIBER_EN`）成为**唯一**口径源；状态白名单 `SIGNED_CONTRACT_STATUSES` / `EFFECTIVE_SETTLEMENT_STATUSES` / `CONFIRMED_SETTLEMENT_STATUSES` / `CONFIRMED_PAYMENT_STATUSES`，归期表达式 `contract_sign_date_expr()` / `settlement_date_expr()` / `payment_date_expr()` 与列常量 `CONTRACT_PERIOD_COLS` / `SETTLEMENT_PERIOD_COLS` / `PAYMENT_PERIOD_COLS` 全部只此一份。
- 合同 / 结算 / 回款列表的 `range[...]` 归期过滤改用上述列常量；合同下拉（仅已通过合同）、合同财务汇总 `paidTotal`、结算详情 `paidAmount`、回款核销 `flow_handlers.confirmed_paid_total` 统一复用同一套状态白名单。
- 新增测试 `backend/tests/test_revenue_metrics.py`（单一口径源 / 列表归期过滤 / 财务汇总与看板同口径 / 结算详情 `paidAmount`）。

### Changed

- 营收看板路由移到 `app/modules/finance/revenue_router.py`（prefix `/sales`，变量名 `revenue_router`），只保留参数解析、鉴权、导出与审计，**不再自己读 finance / contract / task 表**；`app/modules/sales/revenue_router.py` 删除。**URL `/api/v1/sales/revenue/*`、权限码 `sales:revenue:view` 与出参全部不变**，前端无需改动。
- 修复 `tests/test_b7_revenue_http.py` 的建数助手（`Customer` 已无 `level` 列、`customer_no` 非空）—— 该文件此前 13 个用例全部因模型漂移报错，等于零覆盖，现已恢复。

## [0.28.0] - 2026-12-13

> 收敛批次第 3 步（结算金额口径）：结算金额不再纯人工录入，由「合同可开票余额」推导，人工偏差进调整留痕；合同补报价单反向链。

### Added

- **结算金额推导口径**：`fin_settlement` 新增 `base_amount`（推导基数 = 合同金额 − 同合同其它未驳回结算单金额合计，创建/调整时快照）与 `adjust_amount`（人工调整累计，可正可负），结算金额 = 两者之和。创建结算单**可不传 `amount`**：省略时纯推导（余额 ≤ 0 → `80004`）；传了则差额进调整留痕，**不因超出合同余额而拒绝**（偏差本身就是留痕要记的东西）。
- **调整留痕表 `fin_settlement_adjust`**：推导（`derive`）与人工调整（`manual`）每次变化落一行（调整前/后/变化额/当时的推导基数/原因/操作人），**只新增不回改**。
- **新端点 `POST /finance/settlements/{sid}/adjust`**（权限 `finance:settlement:adjust`，已登记进 `MENU_TREE` 与 `biz_user` 角色）：给绝对值 `amount` 或增量 `delta` 二选一 + 必填原因；仅「待开票 / 已驳回」可调，其余状态 `80001`；调整后总额 ≤ 0 → `80005`。
- **合同 ↔ 报价单双向链**：`ctr_contract` 新增 `quotation_id`（`sales_quotation.contract_id` 的另一半），报价转合同时回填；合同入参 `quotationId` 指向不存在的报价单 → `10002`。
- `GET /finance/settlements/{sid}` 新增 `contractBalance`（排除本单的合同可开票余额）与 `adjustRecords`；`GET /finance/settlements/task-options` 每项新增 `suggestedAmount`。
- 前端：新建结算单金额改为可选并提示建议金额、可填调整原因；列表新增「调整金额」行内动作（待开票/已驳回）；详情抽屉新增推导基数 / 人工调整 / 合同可开票余额与「金额调整留痕」表；结算单导出补「推导基数(元)」「人工调整(元)」两列。
- 手写迁移 `np2b3c4d5e6_settlement_amount_caliber.py`（当前 head，存量 `base_amount` / `adjust_amount` 默认 0，不回填）。
- 错误码 `80004` / `80005`（后端 `app/core/response.py` + 前端 `src/api/types.ts` 双侧登记）。

### Changed

- 结算单列表与详情的出参补 `baseAmount` / `adjustAmount`。
- `fin_settlement_adjust` 登记进「一键清空」清单（`maintenance/service.py::_PURGE_TABLES`，子表在前）。
- 新增 i18n 键 `finance.settlement.baseAmount|adjustAmount|contractBalance|adjust*|suggestedAmount*`（中英键集同步）。

## [0.27.0] - 2026-12-13

> 收敛批次第 3 步（样品三台账）：任务样品 / 样件借出 / 访客交接单向收敛到样件台账，三条流水在读取时合并成一条时间线。

### Added

- **样品单向关联样件台账**：`task_sample` 与 `vis_sample_handover` 新增 `prototype_id` / `prototype_code`，**单向**指向 `ast_prototype.id`（样件台账不反向写、不双写）。显式 `prototypeId` 优先，否则按 VIN / 样品编号 / 条码在样件台账里**唯一**匹配；匹配不到保持未关联（不猜、不新建）；显式 id 指向不存在的样件 → `10002`。
- **跨域只读模型 `app/services/sample_movements.py`**：`resolve_prototype()`（关联解析）+ `timeline()` —— 把任务样品出入库（`task_sample_flow`）、样件借出归还（`ast_prototype_loan`）、访客交接（`vis_sample_handover`）三条流水按时间倒序合并成一条轨迹，行结构含来源 / 动作 / 时间 / 单号 / 样品编号 / 操作人 / 对方 / 备注。三类单据形态不同，**不做物理合并**，只在读侧收敛。
- **两个流转轨迹端点**：`GET /asset/prototypes/{id}/movements`（`asset:prototype:list`）与 `GET /task/samples/{id}/movements`（`task:sample:list`）；样品端点额外回 `prototypeId` / `prototypeCode`，未关联台账时只返回样品自己的流水。
- 任务保存时随表单新增的样品也写一条初始 `task_sample_flow`（`remark="任务保存时登记"`），否则这类样品在流转轨迹里是空白的。
- 前端：样件详情抽屉新增「流转轨迹」表；样品列表新增「样件台账」列与「流转轨迹」抽屉；访客交接列表新增「样件台账」列。
- 手写迁移 `no2b3c4d5e6_sample_prototype_link.py`（当前 head，存量数据不回填）。

### Changed

- 任务样品 / 访客交接的入参接受 `prototypeId`，出参补 `prototypeId` / `prototypeCode`；两个列表支持 `filters[prototype_id]`。
- 新增 i18n 命名空间 `common.sampleMovement.*`（中英键集同步）。

## [0.26.0] - 2026-12-13

> 收敛批次第 3 步（采购双线 + 两套库存）：采购出入库确认即写库存流水，物资采购订单可挂采购合同。

### Added

- **采购出入库单确认即写 `ast_ledger`（库存一本账）**：`pur_stock_order` 此前只记「纸面出入库」，与资产线（`ast_purchase_order` → `ast_receipt` → `ast_ledger`）是两本账。现在采购出入库单**确认**时逐行写库存流水（`biz_type=stock_order`、`reason=stock_in` / `stock_out`），存货在库数量只剩一个口径；出库先校验可用库存（不足 `95005`）。样品单（`source_type=sample`）不记账，仍走样品台账。
- **出入库明细落存货台账**：`pur_stock_item` 新增 `item_id` / `item_code`（`ast_item.id`）；`pur_stock_order` 新增 `warehouse_id` / `warehouse_name`（`ast_warehouse.id`，字典 `warehouse` 的 code 可匹配时自动回填）。登记时显式 `itemId` 优先，否则按「品名 + 规格」**唯一**精确匹配；匹配不到或重名 → 确认被拒（`95004`），不允许纸面入库而账上没货。
- **采购侧存货下拉** `GET /procurement/stock-item-options`（`procurement:stock:list` 或 `procurement:stock:create` 任一）—— 采购侧选货不必再要资产域权限。
- **物资采购订单挂采购合同**：`ast_purchase_order` 新增 `contract_id` / `contract_no` / `contract_name`（`pur_contract.id`），列表支持 `filters[contract_id]`、检索支持合同号；`GET /asset/purchase-orders/contract-options` 给出已通过合同下拉（`asset:purchaseOrder:list`）。
- 新错误码 `95004`（明细未匹配存货台账）/ `95005`（出库超过可用库存），前后端双侧登记。
- 手写迁移 `nn2b3c4d5e6_stock_ledger_link.py`（当前 head）。

### Changed

- 出入库登记/编辑接口接受 `itemId`（明细）与 `warehouseId`（单头），出参补 `itemId` / `itemCode` / `warehouseId` / `warehouseName`；前端出入库页明细新增「存货台账」下拉（选中自动带出名称/规格/单位/单价），详情展示存货编码与台账仓库。
- 库存流水 `reason` 新增 `stock_in` / `stock_out` 两个口径文案。
- 修复 `tests/test_procurement.py::test_purchase_contract_countersign` 的存量失败：入库量 3 超过采购申请行 2 被累计校验拦截（该用例自 P1-48② 起一直红），改为 2 并补上库存流水断言。

## [0.25.0] - 2026-12-13

> 收敛批次第 2 步（下）：门户账号双入口合并为单页单端点。

### Changed

- **门户账号只剩一个列表端点**：`partner_user` 一张表装客户自助账号与供应商投标账号，此前 `GET /crm/accounts` 与 `GET /procurement/partners` 是两个列表入口。现在统一为 `GET /crm/accounts`（`accountType`=`customer`（默认）/ `supplier` / `all`，权限 `crm:account:list` 或 `procurement:partner:list` 任一；出参补 `customerName`），供应商账号的审核 / 新建 / 编辑 / 重置密码 / 删除仍走 `/procurement/partners`。
- **前端入口合并为「门户账号」页**：`/crm/accounts` 顶部用视图切换承载「客户自助账号 / 供应商账号」（后者复用 `PartnerAccountPanel`），往来单位列表页不再挂「合作方账号」视图；往来单位详情抽屉「门户账号」页签改走统一端点（`accountType=all`），`crm:account:list` 或 `procurement:partner:list` 任一即可见；旧深链 `/procurement/partners` → `/crm/accounts?type=supplier`。

### Removed

- `GET /procurement/partners` 与 `GET /procurement/partners/counts`（同一张表的第二个列表入口）。
- 「合作方账号」菜单 `PartnerAccounts`（componentKey `procurement/PartnerAccountList` 根本没有对应 `.vue`）及其 `pa-*` 按钮 —— 登记进 `init_data.py::REMOVED_MENUS`，`procurement:partner:*` 权限码改挂到「门户账号」菜单 `CustomerAccounts` 的按钮子项（`pa2-*`）。
- 往来单位列表页的「合作方账号」视图与词条 `crm.customer.viewUnits` / `crm.customer.viewAccounts`、`menu.partnerAccount`。

---

## [0.24.0] - 2026-12-13

> 收敛批次第 2 步（上）：OA 统计双入口、OA「与我相关」双入口合并。

### Changed

- **OA 统计只剩管理侧一个入口**：`GET /oa/stats`（用户侧）与 `GET /oa/admin/stats` 读的是同一份 `oa/service.py::stats` 聚合，只差 `with_backlog`，且 `oa:stats:view` 从未授权给任何角色 —— 统一保留 `/oa/admin/stats`（`oa:admin:stats`，含各模板积压待办表）。
- **OA「与我相关」并入流程中心**：审批中心四个端点 `GET /approval/tasks` · `/approval/tasks/counts` · `/approval/tasks/export` · `/approval/cc` 全部支持 `bizType`（camelCase 别名）筛选，OA 待办即 `?bizType=oa`；流程中心搜索栏新增「业务类型」下拉并同步地址栏（深链 `/approval?bizType=oa`），旧深链 `/oa/related` 自动重定向；OA 单据在流程中心详情抽屉里额外回显表单（按当前待办节点字段权限掩码，可编辑字段随审批动作提交）。

### Removed

- 用户侧 OA 统计端点 `GET /oa/stats`、权限码 `oa:stats:view`、「申请统计」菜单（`OaStats`）与页面 `StatsBoard.vue`（登记进 `init_data.py::REMOVED_MENUS`）。
- `GET /oa/related` · `GET /oa/related/counts`、权限码 `oa:related`、「相关申请」菜单（`OaRelated`）与页面 `Related.vue`。

### Fixed

- **管理侧转办必 500**：`oa/router.py::_user_or_404` 的 `return u` 被误写在 `_with_q` 末尾（ruff F821），`POST /oa/admin/instances/{id}/reassign` 拿到的 `to_user` 恒为 `None`，写审计时 `to_user.username` 抛 `AttributeError` —— 已把 `return u` 放回原函数。

---

## [0.23.0] - 2026-12-13

> 收敛批次第 1 步：门户账号可见性越界、死邮件通道、物料台账双入口与孤儿端点。

### Fixed

- **合作方账号列表把客户自助账号列进了「合作方账号审核」**：`GET /procurement/partners` 与 `GET /procurement/partners/counts` 此前完全不过滤 `account_type`，客户自助账号（含手机号 / 邮箱）会出现在供应商投标账号的审核列表里。现在默认只返 `supplier`，`accountType=customer` / `all` 必须显式传参（往来单位详情抽屉「门户账号」页签要跨类型看绑定账号，传 `all`）；`POST /partners` 固定建供应商账号；出参新增 `accountType`。
- **流程节点邮件通知 100% 失败**：`approval/notifications.py` 走的是 `integration/adapters.py::MailAdapter` —— 那个占位适配器的 `enabled = False` 是硬编码常量，调用必然抛 `ADAPTER_NOT_CONFIGURED`，异常被吞只记 warning，等于配了邮件通知也永远发不出去。现在改调全站唯一的真实 SMTP 通道 `settings/notify.py::send_email`（凭据落 `sys_config` 的 `msg.email.*`）。
- 限流计数（Redis `rl:*`）跨用例、跨进程残留，会让测试里「只是又注册了一个账号」这类无关断言随机变成 20015（`test_tender.py` 单文件就要注册 6 个以上门户账号，必然超过注册端点 5 次/600s 的 IP 限额）—— 测试 `conftest.py` 增加每个用例前清空限流计数的 autouse fixture。

### Changed

- **物料台账与库存物料合并为一页**（两者是同一张表 `/asset/items` 的两个页面、两套权限码）：库存物料页新增「基础档案 / 预警分析」视图切换，预警分析保留呆滞 / 低库存页签 + 汇总条 + BOM 关联反查抽屉；`/asset/items*` 全部收口到 `asset:item:*`，`GET /asset/items/{id}/bom-refs` 改为 `asset:bom:list` 或 `asset:item:list`。

### Removed

- 「物料台账」菜单（`Materials` → `/assets/materials` → `asset/MaterialList`）、页面 `MaterialList.vue` 与 `asset:material:*` 整族权限码（登记进 `init_data.py::REMOVED_MENUS`：菜单行逻辑删除、角色授权物理删除；业务角色仍按 `asset:` 前缀拿到 `asset:item:*`）。
- 孤儿端点 `GET /integration/status` 与 `POST /integration/{key}/ping`（无菜单、无前端调用）及占位 `MailAdapter`。

---

## [0.22.0] - 2026-12-12

> AI 模型连接从「系统设置」并入「AI 中心」，AI 设置页改为横向铺开。

### Added

- **AI 中心新增「模型连接」卡片**：AI 设置页顶部维护 OpenAI 兼容端点 / API Key / 模型 / 视觉模型 / 超时 / 出网域名白名单，独立保存按钮。
- 新端点 `GET /admin/ai/connection` 与 `PUT /admin/ai/connection`（权限 `admin:ai:settings`，不必再给「系统设置」权限）；与 `GET/PUT /admin/settings` 的 `ai` 块是**同一份 `sys_config` 数据**，出参只回 `apiKeySet`、**永不回明文 Key**，更新写审计 `ai_connection_update`（`detail` **不含 Key**）。

### Changed

- 「系统设置」移除 AI 卡片（端点 / Key / 模型入口统一到「AI 中心 → AI 设置」）。
- AI 设置页「功能开关」由 19 项纵向堆叠改为**自适应多列网格**；「配额」与「出网脱敏」并排为两列，窄屏自动回落单列。

### Fixed

- **自滚页（`.bs-page--scroll`）的卡片被压扁**：`.bs-page` 是 flex 列容器，而 `el-card` 自带 `overflow: hidden`（自动最小尺寸为 0），页面比内容矮时卡片会收缩并在内部冒出滚动条。现在 `.bs-page--scroll > *` 一律 `flex-shrink: 0`，页面按内容自然高度整页滚动。

---

## [0.21.0] - 2026-12-12

> 员工档案可以绑定已有系统账号（不必删号重建）。

### Added

- **员工档案「系统账号」绑定 / 解绑**：员工档案新建 / 编辑弹窗新增「系统账号」下拉，可把**已存在的系统账号**绑到档案上（或清空解绑），不必删号重建；下拉只列出**尚未绑定任何档案**的账号 + 当前档案已绑的账号。绑定后工号 / 入职日期以 HR 档案为准同步到账号（`link_user` + `sync_user_redundant`）。
- 新端点 `GET /hr/employees/account-options?q=&employeeId=&limit=200`（权限 `hr:staff:list`，**声明在 `/employees/{eid}` 之前**）→ `[{id,username,name,status,deptName,employeeNo,boundEmployeeId,boundEmployeeName}]`。
- 绑定 / 解绑单独写审计（`hr_employee_link_user`，记录 `user_id` 旧值 / 新值，`strict=True`）。

### Changed

- `check_employee_conflicts` 新增**账号 1:1 校验**：一个系统账号只能绑一份员工档案（已被别人绑过 → `63016`），账号不存在 → `63011`。建档与改档两条入口都生效。

---

## [0.20.0] - 2026-12-12

> 修复「用户管理」选了部门但部门列空白（`dept_name` 一律由 `sys_dept` 派生 + 存量回填）。

### Fixed

- **用户管理：选择部门后「部门」列仍为空** —— 用户管理表单只提交 `deptId`（`deptName` 恒为空串），而 `POST /admin/users` / `PUT /admin/users/{id}` 按请求体原样把 `dept_name` 落库，`sync_primary_membership` 也不回填；结果是 `dept_id` 与 `sys_user_dept` 任职都对，唯独列表 / 导出的部门列空白。现在 `dept_name` **一律由 `sys_dept` 派生**（`admin/org.py::sync_primary_membership` + `dept_name_of`），`dept_id` 为空或部门已删除时一并清空，不再信任请求体里的 `deptName`。
- 用户列表 / 导出（`_user_out`）在冗余列为空时按 `dept_id` 回查部门名兜底（走会话 identity map，不重复发 SQL）；前端选中 / 清空部门时同步回填 `deptName`。
- 存量数据一次性回填：迁移 `nm2b3c4d5e6_user_dept_name_backfill`（`sys_user.dept_id` 有值且 `dept_name` 为空的行按 `sys_dept.name` 补齐）。

---

## [0.19.0] - 2026-12-12

> 登录页左侧品牌区换成 Three.js 风洞流光场景（纯前端，无后端接口 / 迁移变动）。

### Added

- **登录页风洞流光场景**（`frontend/src/modules/auth/components/WindTunnelScene.vue`）：车体线框 + 贴体流线（着色器彗尾脉冲 + 尾流摆动）+ 地面滚动网格（风洞传送带意象）+ 仪表刻度环 + 气流尘埃粒子，全部加色混合；流线按 `aHue` 分四段取色（青 → 蓝 → 紫 → 粉 + 少量琥珀），配合高光扫掠形成流光溢彩的效果。`three` 走动态 `import()`，只在品牌区可见（有宽度）时才下载，落在独立 chunk。
- 场景颜色统一走 `resolveToken()`（canvas / WebGL 读不到 `var()`），主题 / accent 切换由 `watchChartTheme` 重刷；`prefers-reduced-motion` 下只画一帧静态画面，标签页隐藏时暂停循环，卸载时完整释放几何 / 材质 / 渲染器。

### Changed

- 登录页左侧品牌区用 `WindTunnelScene` 包住原有的静态 SVG（SVG 退化为 WebGL 不可用时的兜底插槽），**品牌文案 / logo / 底部标识一字未改**；新增 `.brand-scrim` 径向压暗层保证文字对比度。
- 新增依赖 `three@0.187.0`（运行时）与 `@types/three@0.187.0`（开发）。

### Fixed

- 颜色解析探针复用同一个元素时，Chrome 只在第一次计算样式，之后改内联 `color` 读到的仍是上一次的计算值 —— 会把所有颜色令牌都解析成同一个值（流线与车身全变成同一种颜色）。改为每次用全新的临时元素读取计算样式，并在计算样式不是 `rgb()` / `color(srgb …)`（如 `oklch`）时用 1×1 画布取像素兜底。

---

## [0.18.0] - 2026-12-12

> 清空测试数据加管理员邮箱确认码 + 邮箱验证码登录 / 域名白名单自动注册（B14）。
> **不含迁移、不新建表**：配置落 `sys_config`，「待开通」角色由种子创建。

### Added

- **清空测试数据加第三道闸门 —— 管理员邮箱确认码**：`POST /admin/maintenance/purge/send-code` 给**当前管理员登记的邮箱**发 6 位确认码（5 分钟有效、一次性、60 秒冷却、错 5 次作废）；`POST /admin/maintenance/purge` 新增必填 `emailCode`。确认码在**密码 / 确认词 `CLEAR` / 自动备份全部通过之后才消费**（前面任何一步失败都不烧掉确认码）；Redis 不可用时 **fail-closed 拒绝操作**；管理员没登记邮箱直接拒绝（`30012`）。前端「系统管理 → 数据维护」弹窗增加确认码输入 + 发送按钮（带倒计时），未填 / 非 6 位数字不发请求。
- **邮箱验证码登录**：`POST /auth/email-code` + `POST /auth/email-login`，登录页新增「邮箱验证码」页签（由 `GET /public/branding` 的 `emailLoginEnabled` 控制是否渲染）。6 位验证码写 Redis（键按邮箱 sha256 哈希，TTL 5 分钟、一次性），发送 60 秒冷却、错误 5 次作废、IP + 邮箱双维限流；已登记账号直接放行，登录成功仍走 `auth/service.py::_issue_tokens` 单一出口（token / 登录日志 / 审计口径与密码登录一致）。
- **域名白名单自动注册（登录即注册）**：系统管理新增「邮箱验证码登录」设置页（`/admin/email-login`，权限 `admin:email_login:list` / `admin:email_login:edit`），可配总开关 / 允许的企业邮箱后缀（最多 20 个，子域名同样放行）/ 未登记邮箱是否登录即注册 / 是否通知超管。白名单外的域名在**发送与登录两侧都拒绝**（`20017`），启用时白名单为空会被服务端拒绝。
- **「待开通」角色与等待开通页**：自助注册的账号无部门、随机不可用口令、只挂 `pending` 角色（**不绑任何菜单权限**），同时给全部启用中的超管发站内通知（链接 `/admin/users`）并写审计 `email_auto_register`；`/auth/me` 出参新增 `pendingActivation`，前端路由守卫把这类账号一律重定向到 `/pending`（`PendingActivation.vue`：刷新状态 / 退出登录），管理员分配部门与角色后即可进入系统。
- **测试**：`backend/tests/test_b14_email_login.py`（15 条：默认关闭与登录页隐藏、启用必须先配域名、域名归一化、越权改配置、外域邮箱、发送冷却与验证码一致、子域名放行、自动注册出的账号无部门 / 无权限 / `pendingActivation` / 超管收到通知 / 验证码一次性、未开自动注册时不建号、已登记账号验证码登录、同邮箱多账号、错 5 次作废、停用账号登录、清空确认码缺邮箱 / 错码不删数据 / 错密码不消费确认码）。

### Changed

- `POST /admin/maintenance/purge` 请求体**新增必填 `emailCode`**（破坏性变更，调用方必须同步）；`GET /public/branding` 新增 `emailLoginEnabled`，`/auth/me` 新增 `pendingActivation`。
- 新增错误码 `20016`–`20020`（`AUTH_EMAIL_*`）与 `30011`–`30012`（`MAINTENANCE_PURGE_*`），后端 `app/core/response.py` 与前端 `src/api/types.ts` 双侧登记。
- 开发环境走 `settings/notify.py` 的 debug 通道并回显 `debugCode`（测试直接从 Redis 读码，不真发邮件）；**生产环境绝不回显验证码**，未配 SMTP 时抛 `ADAPTER_NOT_CONFIGURED`。

### Fixed

- `tests/test_zz_purge.py` 的备份目录口径：`maintenance/backup.py::backup_dir()` 强制备份目录落在 `settings.backup_root_dir` 之下，原先把 `backup.dir` 指向 `tmp_path` 必然报「清空前自动备份失败」，改为 monkeypatch `backup_root_dir`。

---

## [0.17.0] - 2026-12-12

> 用户反馈与产品建议 BBS（B13）：导航左下角固定入口 + 截图粘贴提交 + case 单号 + 开发者受理 / 答复闭环。
> 本版本含 **1 个手写迁移**（`nl2b3c4d5e6_feedback_bbs.py`）。

### Added

- **用户反馈 / 产品建议 BBS（B13）**：导航左下角固定「反馈」入口（**不占菜单** —— 菜单行 `Feedback` 在种子里 `visible=0`，只承载权限点；路由走 `extraRoutes`，移动端抽屉底部同一入口）。全员登录即可提交：分类（缺陷 / 建议 / 新功能 / 其他）+ 标题 + 说明 + 所属模块，提交时自动带上所在页面路径 / 完整 URL / 浏览器 UA / 客户端 IP / 系统版本，开发者复现问题不用再追问「你是在哪个页面点的」。**截图支持 Ctrl+V 直接粘贴、拖拽、点击选择，可多图**（图片魔数 + 大小白名单，单条最多 9 张）。每条反馈生成一个 case 单号（`FB` + 日期 + 流水，规则登记在 `NUMBER_RULES`）。
- **开发者角色与受理闭环**：新增角色 `developer`（开发者，`data_scope=all`）与 4 个权限码 `feedback:triage:edit` / `feedback:reply:create` / `feedback:internal:view` / `feedback:item:delete`；新反馈、状态变更、答复都会给开发者 / 提交人推通知。受理动作：标记已读（回执 + 首次受理时间，非开发者打开不写回执、不算「已受理」）、定级 P0–P3（轻重缓急）、流转状态、指派处理人、打标签、标记重复（必须填重复单号）。答复类型：补充说明 / 已修复 / 已排期 / 已随版本发布 / 需要补充信息 / 不予处理 / 重复 / **内部备注**（仅开发者可见，不计入公开回复数、不通知提交人），答复同样可带截图，并可在发布答复的同时流转状态。
- **可见性与删除口径**：私密反馈（`isPublic=false`）仅提交人与开发者可见；非开发者只能看公开 + 自己提交的，开发者另有「指派给我 / 未读」视图（后端对非开发者的「未读」返回空集）。附议（「我也遇到」）再点一次即取消。删除走全站回收站（`recycle.soft_delete`）：提交人只能删自己**未结案**的反馈，开发者可删任意。
- **前端**：`src/modules/feedback/`（列表页 / 详情页 / 提交弹窗 / 截图上传器 / 截图墙 / 受理面板 / 答复编辑器）、`src/api/feedback.ts`、中英 i18n `feedback.json`；截图一律以 blob 取回（下载走归属鉴权，不能 `<img src>` 直连）。
- **测试**：`backend/tests/test_b13_feedback_http.py`（20 条 HTTP 黑盒用例：单号生成、`/counts` 静态路由顺序、私密可见性、附议、定级权限与「没传 vs 显式清空」语义、状态机、开发者答复、内部备注隔离、截图上传 / 魔数 / 绑定归属鉴权、已读回执、删除口径）。

### Changed

- 「一键清空测试数据」清单登记 5 张反馈表（子表在前）与 `uploads/feedback` 目录；`maintenance/service.py` 的 `logger` 移到 import 块之后（该文件原有 37 条 `E402` 随之消除）。
- 定级接口区分「没传」与「显式清空」：没带的字段保持不动，显式传空 = 取消定级 / 取消指派 / 清标签（前端只提交真正改动的字段）。

---

## [0.16.0] - 2026-12-04

> 全量代码审计（`docs/audit-report-2026-12-04.md`）的集中修复：15 条严重、32 条高、60+ 条中、30+ 条低。
> 本版本含 **1 个手写迁移**（`nk2b3c4d5e6_audit_2026_12_hardening.py`）与 **1 个数据修复脚本**
> （`backend/scripts/repair_2026_12_audit.py`，**写但未执行**，需 DBA 在备份后手工跑）。
> 部署前必读 `deploy/DEPLOY.md` 的「发布顺序」与 `deploy/RESTORE.md`。

### Security

- **任意文件读取（严重）**：`POST /task/tasks/{tid}/progress` 的 `imagePath` 未经校验直接落库，`GET /task/progress-images/{id}` 用 `Path(upload_dir) / image_path` 直出 `FileResponse` —— 持 `task:edit` + `task:list`（`biz_user` 默认持有）即可读 `/etc/passwd`、`.env`（含 `JWT_SECRET`）。现在写入与读取两侧共用白名单 `task_progress/<uuid4hex>.<ext>`，读取侧再加 `resolve().is_relative_to(upload_dir)` 兜底。
- **审批实例详情越权（严重）**：`can_access_instance` 用 `approval:view` 放行，而该权限码由默认角色 `biz_user` 持有 —— 任意员工遍历 id 即可读到付款单银行账号、定标各投标人报价、人事事务与合同金额。改为只认发起人 / 待办人 / 抄送人 / 超管，跨实例查看另设 `approval:view:all`（已登记 `MENU_TREE`，授予 `security_officer`）。
- **根密钥分离（严重）**：审计链 HMAC、锚点签名、电子签名、配置加密、员工证件号加密此前全部由 `jwt_secret` 一处派生 —— 一处泄露即可伪造超管 JWT、解密全部身份证号、伪造 NDA/报告签章、重算整条审计链。新增 `AUDIT_CHAIN_KEY` / `EVIDENCE_SIGN_KEY` / `PII_KEY` / `CONFIG_SECRET_KEY` 四个独立根密钥；**留空即回落 `jwt_secret`，派生结果与加固前逐字节一致（零迁移）**；校验侧接受 v1/v2 双密钥以支持平滑轮换。生产配置后 `key_version` 自动升 v2。
- **证据表不再被「一键清空」销毁（严重）**：`RETAINED_AUDIT_TABLES` 从 4 张扩到 9 张 —— 新增 `hr_authorization_event`（授权变更轨迹）、`sys_login_log`、`approval_instance` + `approval_record`（审批实例与时间线，成对保留以满足外键）、`sys_recycle_bin`（保留期内的回收站条目，此前清空会绕过 180 天闸门）。
- **审计缺口可见化（严重）**：`_note_failure` 原在**已被毒化的同一 session** 上写台账，必然失败且被吞掉 —— 结果是「业务 500 + 数据丢失 + 合规台账为空」。改为独立 session；同时 `record()` 内用 `begin_nested()`（SAVEPOINT）包住写审计，失败时回滚到保存点，外层事务恢复可用（真正兑现「审计失败不阻断业务」）；`sys_audit_chain_head.write_failures` 开始递增（此前全仓无递增代码、恒为 0）；新增 `GET /admin/audit-failures` 查询台账。
- **审计链 trace id 可伪造 + 可主动触发 500（严重）**：`X-Trace-Id` 无校验直落 `sys_audit_log.trace_id VARCHAR(32)` —— 可伪造审计链 trace id，传 >32 字符还能让任意客户端主动触发上面的 500 + 审计缺口。改为白名单 `^[0-9a-f]{16,32}$`。
- **「流程与事件开关」面板可写任意 `sys_config`（严重）**：`AutomationEventIn.key` 无白名单直进 `set_value`（键不存在还会新建行）—— 持 `admin:automation:edit` 者可改写 `audit.strict.enabled` / `auth.enforce.report` / `auth.enforce.task` / `ai.masking.level`，绕过 B9 三个控制点与 AI 脱敏。改为对 `registered_switches()` 做白名单，未登记 key 抛 400（不再静默 `continue`）。
- **知识库文件夹外链越权（严重）**：`POST /knowledge/links` 的 folder 分支只查存在性、不校验资源级 `manage` —— 任何持 `knowledge:link:create` 者可为**他人个人空间**的文件夹开公开外链。补 `assert_folder_perm(PERM_MANAGE)`；同批补 spaces / folders 的资源级权限（`perm_of_folder` / `perm_of_space`）、`GET /links` 的 creator 过滤（token 仅创建者回显）、`DELETE /links/{id}` 归属校验、文档移动的目标文件夹校验。
- **报告职责分离（SoD）可被一人绕过（严重）**：`resolve_report_roles` 把审批人按**人**去重后取 `[0]`/`[1]` —— 同一人通过两个节点时 `approverId` 为空，`assert_sod` 只校验剩下两个 id 不抛 63008，`assert_report_sod` 又 `continue` 跳过批准人授权校验。改为按 `ApprovalRecord.seq` 分节点取人，**缺人即抛 63008**。
- **NDA 验签必然失败（严重）**：签名载荷用 `body.title or "保密协议"`、落库用 `body.title or "访客保密协议"` —— 前端标题非必填，凡未填标题的 NDA 验签恒 invalid 并持续写「签名被伪造」审计。统一为单一来源 `访客保密协议`（存量数据由修复脚本重签）。
- **固定资产折旧基数错误（严重）**：`depreciable = 原值 - 残值 - 累计` 再除以月数是**几何级数衰减**而非直线法 —— 10 万/60 月/无残值首月 1666.67、次月 1638.89……60 个月后只计提约 63%，剩余 36% 永不折旧。改为 `(原值-残值)/life`（与累计无关）；年数总和法同修；双倍余额递减基数改为 `原值 - 累计`。**存量 `accum_depreciation` 需跑修复脚本重算。**
- **排程物料可超额占用 + 缺料不置 `conflict`（严重）**：`on_hand_map` 只算一次、循环里从不扣减已分配量（3 个任务各需 10 件、库存 15 件全部判「不缺料」）；且 `status` 只看时段冲突，缺料行仍是 `scheduled`。改为分配后扣减 + 缺料参与状态判定。
- **编辑部门会静默清空负责人（严重）**：`update_dept` 用 `model_dump()` 全量覆盖，省略 `managerId` 即得 `None` → 清空本部门全部 `is_leader`、打断该部门全部 `DEPT_LEADER` 审批链且无任何报错。改 `exclude_unset`（顺带修掉「编辑部门会重置 `site_code`/`address`/`dept_type`/有效期」这一整类问题）。
- **编辑员工档案会静默解绑账号并重置状态（严重）**：前端编辑表单不发 `userId`/`status`，后端 `model_dump()` 全量覆盖 → `link_user(None)` 解绑账号并清 `sys_user.employee_no`/`hire_date`、`status` 落回 `enabled`；后续离职清权（禁号/撤 MFA/撤 B9 授权/代理失效/清 A/B 角）因 `user_id=None` 全部跳过。改 `exclude_unset`；并**禁止经档案编辑改 `employ_status`**（必须走人事事务单据，否则绕过五项清权）。
- **OA 附件预览 100% 失败（严重）**：`getOaAttachmentBlob` 用 `request<Blob>` 取二进制，而拦截器对 blob 响应原样返回、`request<T>` 返回 `resp.data.data` → 恒 `undefined`，`URL.createObjectURL(undefined)` 抛 TypeError。改 `http.request(...).data as Blob`。
- **自授超管 / 改超管密码**：`POST/PUT /admin/users` 的 `role_ids` 零校验；超管账号的改/删/重置密码无额外守卫。新增 `assert_can_grant_roles`（授 `super` 要求调用者是 super，角色必须真实存在），超管账号操作要求 super + step-up。
- **外部人员身份证号 / 银行卡号明文**：`crm_partner_staff` / `vis_visit` / `vis_nda` / `vis_blacklist` 的 `id_no` 与 `user_bank_account.card_no` 全部明文落库、明文出参、明文可检索。新增 `EncryptedIdNo` TypeDecorator（落库密文 / 读出明文），出参一律掩码，`search_cols` 去掉 `id_no`，4 个明文出口端点（新权限码 `crm:staff:idno`、`visitor:idno:view` 已登记）。**NDA 签名口径不变**（TypeDecorator 保证 `nda_sign_payload` 拿到明文，存量签名继续有效）。存量明文由修复脚本加密。
- **证件号唯一性改为盲索引**：`hr_employee.id_no_hash`（HMAC，域 `hr-employee-idno-index`）让唯一性校验从「解密全表逐条比对」变成一条 SQL。
- **全站限流**（此前 `grep slowapi|Limiter|rate_limit` 零命中）：新增 `core/ratelimit.py`（Redis 计数、IP+账号双维、fail-open、零新依赖），接入验证码生成、登录、MFA、refresh、step-up（**此前不计入失败守卫**，可暴力猜密码换 step-up token 读银行卡明文）、门户注册/登录、知识库分享验证码（冷却改按**手机号+IP**，此前按 link token 可短信轰炸）。新错误码 `AUTH_RATE_LIMITED = 20015`。
- **密码强度统一**：`validate_password_strength`（≥10 位、四类字符、弱口令表、禁含登录名）接入内部改密、管理员建号/重置、门户注册/改密、HR 入职手填密码与自动生成密码。
- **客户端 IP 不可伪造**：跳数模式增加「XFF 链长必须 ≥ `trusted_proxy_hops` 才采信，否则回落 TCP 对端」守卫（此前链比跳数短时取最左一条，攻击者直连 8080 自带 XFF 即可完全伪造审计 IP）。
- **AI 出网白名单**：`assert_base_url_allowed`（仅 http/https；配了白名单则主机必须命中，否则 DNS 全解析结果必须公网，禁私网/回环/链路本地含 `169.254.169.254`），堵住管理员级 SSRF；设置页新增 `baseUrlAllowlist` 配置项。
- **备份下载提权**：两个全库转储下载端点改 `admin:backup:manage` + step-up + `audit(strict=True)`（此前只要「查看」权限且完全不写审计，而 `.sql.gz` 含 `password_hash` 与全部业务数据）。
- **AI 知识库附件下载 IDOR**：改挂 `admin:ai:knowledge` + 审计（此前只校验登录，任意账号按 id 遍历即可下载全部附件）。
- **上传不再全量入内存**：新增 `core/upload.py`（64KB 分块 + 累计超限即中断），替换 20 处 `file.file.read()`（`upload_max_mb` 默认 50MB，此前每次上传先分配 50MB，批量上传会同时持有多份）。
- **OA 附件内容校验补齐**：`doc/docx/xls/xlsx` 此前 `magic=None` 完全跳过校验（任意内容改名即可上传）。现在 docx/xlsx/pptx 验 ZIP 魔数 + zipfile 可开 + 含 `[Content_Types].xml`，doc/xls/ppt 验 OLE2 头。
- **其余**：`GET /auth/avatar/{uid}` 改需登录（此前免鉴权且 uid 可枚举）；`POST /admin/audit-logs/anchor` 改 `admin:audit:manage`（此前写文件只要读权限）；`/api/v1/health` 只回 `status`，细节移到需 `admin:setting:list` 的 `/health/detail`；企微 `redirect_uri` 加域名白名单；分享 access token 改按令牌分键（此前单键会被第二人覆盖）+ `hmac.compare_digest`；Excel 导出补 `\t`/`\r` 前导（CSV 注入）；列表 `q` 转义 `%`/`_` + 限长 100；排序列加 `getattr` 守卫（不再 500）；备份目录强制落在 `BACKUP_ROOT_DIR` 之下；`retime` 移除 `approval_record` 与 `report.seal_time`（此前可改写签章签名载荷与审批时间线）。
- **HR 职责分离**：`hr:staff:idno` 从 `hr_manager` 移除，新增 `hr_idno_viewer` 角色；证件号明文出口新增运行时 SoD（拒绝「调用者就是该档案最近修改人」）。

### Fixed

- **审批引擎并发**：`approve`/`reject`/`withdraw`/`add_sign`/`transfer` 此前只锁 `ApprovalTask` 行、从不锁 `ApprovalInstance` —— 或签两人同时同意会**交叉等锁死锁 1213**（一方 500），时序错开则后到者不复查 status 导致二次推进 / `ApprovalCompleted` 重复发布；`withdraw` 与 `approve` 竞态还会让**实例 withdrawn 而单据 approved**。现在统一「先锁实例行再锁待办行」并在锁内复查 status，`_cancel_pending` 固定加锁顺序。
- **`apply_result` 无行锁**：两个审批人并发处理同一实例的两个 task 会让 `on_approved` 钩子**执行两次**（回款核销、入库流水等副作用重复）。加行锁。
- **报告签章静默跳过**：`apply_seal_watermark` 的 `db.flush()` 异常被吞并 `return False`，毒化 session 后 router 后续全部撞 `PendingRollbackError` → 500，且 **C2 的 `seal_content_hash` 从未写入**。改用 `begin_nested()`；返回 False 时记 warning。
- **120s LibreOffice 跑在审批行锁内**：报告审批通过时 `convert_to_pdf`（`soffice`，超时 120s）在 `approval/engine.py` 持有的 `approval_task` 行锁内执行 —— 一次审批最长占 120s 线程 + 连接 + 行锁，40 个 worker 可被 40 个审批打满；同锁内还有企微 httpx 与 SMTP/短信。改为后台任务（独立 session，与请求事务和行锁完全解耦）；转换未完成期间 `pdf_file_id` 为空，下载回落原件、列表 `pdfReady=false`。
- **流程总开关只覆盖 9/19**：10 类单据直接调 `engine.start`、从不查 `flow.<bizType>.enabled`。开关断言**下沉到 `engine.start()` 入口**，19 类全部受约束；`task` 的人工直通分支补 `require_manual`。
- **停用账号建待办导致流程永久卡死**：`_spawn_next_sequential` / `add_sign` / `transfer` 不校验目标用户状态。新增 `_active_user` 校验，不可用时降级到节点空审批人兜底。
- **加签并发产生重复待办**：查重改行锁；并加 `uq_approval_task_pending` 唯一索引（生成列）。
- **`timesheet` 直通态分叉**：`pass_through_status="submitted"` ≠ `approved_status="approved"`（下游按 approved 计成本会漏单）。统一为 `approved`（存量 `submitted` 行由修复脚本回填）。
- **`report_seal` 直通口径不一致**：报告用章是 C2 电子签名绑定的闸门却 `pass_through=True`。改 `pass_through=False`（**行为变更**：未配流程定义时无法提交用章申请）。
- **`wiring.install()` 装配顺序与注释相反**：改为「域处理器先装、通用运行时最后装」（域订阅者以 `status == "approving"` 为守卫，通用回写先跑会让域钩子静默 no-op）。
- **编号跨日边界**：`format_no` 内部重新 `datetime.now()` 与 `next_no` 的 `now` 非同一时刻，跨日/跨月/跨年时 `period_key` 与日期位不一致且计数器取自错误周期。改为接收 `now` 参数；`reset_seq` 补 `begin_nested()`。
- **客户批量导入**循环内持编号行锁直到导入结束（阻塞所有并发建客户），且 `except BizException` 捕不到 `ValidationError`/`IntegrityError`（一行脏数据让整批 500 全量回滚）。改每 200 条 commit + 四类异常按行报错。
- **定时任务多副本重复执行**：Redis 不可用时 `pass` 掉日锁 → 每个副本各备份一份；失败不释放锁（TTL 24h，当天不再重试）；只 `logger.exception` 无告警；`shutdown(wait=False)` 可能留下半个备份文件。改为 Redis 不可用**拒绝执行**（`BACKUP_ALLOW_NO_LOCK` 显式放行）、失败释放锁、`_alert()` 写 `sys_audit_log`、`shutdown(wait=True)`。
- **非 critical 事件处理器无护栏**：异常发生在 `db.add` 之后时 pending 对象会被 router 一起提交（半成品副作用）。用 `begin_nested()` 包住。
- **回收站**：`soft_delete` 无条件写 `deleted=1` 但 7 张表唯一键含 `deleted` → 二次软删撞键（新增 `DELETED_AS_ID_TABLES`）；`restore_entry` 改走 ORM + 递增 `version` + 校验行存在；`purge_entry` 按外键反射清子表并拒绝删合规留痕子表（新错误码 `RECYCLE_PURGE_BLOCKED = 30010`）。
- **开关缓存多进程陈旧**：`_switch_cache` 是进程级 dict，`invalidate_switch` 只清当前进程。改 Redis 共享缓存 + pub/sub 失效。
- **权限码每请求 3 条 SQL**：`user_perms()` docstring 称「带 token 缓存」但函数体只有 `return set(user.perm_codes)`。改为请求内 memo + 进程内 TTL（`PERM_CACHE_TTL_SECONDS` 默认 5s，置 0 关闭）；`require_any_perm` 只取一次集合再判任一。
- **审计链头单行 `FOR UPDATE NOWAIT` 是全站吞吐天花板**：并发下不是变慢而是直接失败。改为 NOWAIT 重试 8 次（指数退避，每 attempt 独立 SAVEPOINT）后降级阻塞等待。**不分片** —— 分片会破坏 `chain_seq` 唯一 + `prev_hash` 链接 + `verify_chain` 四项校验。
- **响应信封双倍序列化**：`EnvelopeRoute` 对每个 JSON 响应 `json.loads` + 重序列化（全站 715 个端点的公共出口）。≥256KB 走字节拼接快速路径。
- **乐观锁**：合同/任务前端补 `version` 回传（此前后保存者静默覆盖前者）；`asset/bom_router.py::update_bom` 补 `version += 1`（此前调了 `check_version` 却从不递增，乐观锁永久失效）。
- **资产域库存守卫**：`update_ledger` / `delete_ledger` 此前无守卫（改一条 in 流水为 out 即可把 `qty_on_hand` 改负），现在与 `create_ledger` 共用 `_stock_available`；**建草稿验收单不再关闭采购订单**（此前删掉草稿单后订单永久 `closed` 且无回退路径），结单移到 `accept_receipt` 与审批通过路径，并按订单行校验累计验收量 ≤ 订单量（此前可无限超收）；**盘点 `book_qty` 改服务端实时取账面数**（此前完全取自请求体，传 `book_qty=0, actual_qty=100` 即凭空盘盈 100 入库），盘亏不得为负。
- **资产预警筛选**：分页后过滤导致 `total` 是 0~20 的随机数、第 2 页起必然空页、符合条件但不在首页的物料**永远翻不到**（导出用 `size=100000` 所以口径不一致）。改 SQL 下推（`EXISTS` 子查询）；`/items/counts` 同改（此前全表载入只为算 3 个计数）。
- **资产软删后重建同编码 500**：13 处 `unique=True` 的物理唯一索引不含 `deleted`、应用层却按「未删」判重。5 处用户可填唯一码补 `restore_fields` + `#del{id}` 让位。
- **回款无累计上限**：注释写「锁结算单行：累计到账判断串行化」但函数体只有状态校验，可对同一结算单登记任意多笔回款、累计远超结算金额仍被确认；结算单 `paid` 后遗留 draft 回款仍可继续累加。新增 `_assert_payment_within_settlement`（已确认 + 在途 + 本次 ≤ 结算额），create/submit 双检。
- **开票申请无直通分支**：停用/删除 `invoice_apply` 定义后 `engine.start` 抛 404（不是 70006），结算单永久卡 `pending`。补直通分支。
- **入职单可指定 super 角色**：`roleIds` 未校验即可写 `sys_user_role`，审批生效后产出超管账号。改为校验角色存在且拒绝 `super`/`admin`/`hr_manager`/`security_officer`。
- **排程发布与编辑无锁无状态白名单**：两个方案并发各自通过 `detect_conflicts` 后同时写 `published`；`update_schedule` 可把已发布行改到与他人重叠的时段，`if body.status: row.status = body.status` 允许任意状态注入（草稿直接置 `published`），还无条件清空 `conflict_reason`。加 plan 行锁 + 状态白名单 + 已发布行改期重跑冲突检测。
- **空 `role_group` 是可见性旁路**：`if task.role_group and ...` 短路，委托生成的任务 `role_group=""` → 列表不可见但 get/update/delete/工序接口全放行。改 `not in groups`，dispatch 补 `role_group_of`。
- **工序并发双 running**：`start_process` 加 `task_task` 行锁 + `uq_task_process_running` 唯一索引（生成列）。
- **安全巡检状态机**：隐患 `verify` 只拦 `closed`（允许 `open`/`rectifying` 直接验证通过，**无需整改即可关闭**）；巡检/隐患 `status` 可由入参直写（可建 `submitted`/`closed` 记录跳过 submit、异常项不生成隐患）。加状态机守卫 + 状态从入参移除。
- **门户越权与信息泄露**：`progress`/`my_reports`/`billing`/`handovers` 四个端点无 `require_scope`（纯供应商账号只要绑了 `customer_id` 即可读到该客户报告与对账）；`timeline` 逐条透出内部 `ApprovalRecord.comment` 与 `flowInstanceId`（与「绝不把内部审批人/意见透出」的自述矛盾）；`idNo` 回明文。全部修正。
- **OA 公式求值失败静默跳过**：`_eval_formula` 吞掉全部异常返回 None → 除零/NameError 时服务端不覆盖，**客户端提交的金额原样入库并通过 `validate_data`**。改为抛 `OA_DATA_INVALID`。
- **采购**：`void_request`/`void_contract` 此前只拦 `approving`/`voided`，已批准且下游已生成合同/入库单时仍可作废；入库数量完全不校验采购量（`StockOrderItem` 与 `PurchaseRequestItem` 无外键无映射）。加下游单据校验 + 按品名规格累计入库量校验。
- **营收看板跨期相减**：`unsettledAmount`/`unreceivedAmount` 把三口径按不同归期做减法（上月签合同本月结算时为负数），而文档明写「三口径不可相加」。改同合同维度 + 逐合同 0 截断。
- **知识库设置无条件覆盖**：`PUT /knowledge/settings` 省略 `allowedExt` 即清空并回落默认格式集，与「不传即保持不变」相反。改 `Optional` 区分 `None`（不变）与 `[]`（清空）。
- **审批绑定元数据错误**：`sales_quotation.doc_no_field` 指向不存在的 `quotation_no`（实为 `quote_no`）；`invoice.model_path=Invoice` 但 `finance/router.py` 传的是 Settlement 的 id；`settlement.submit_from=("draft","rejected")` 是死配置（结算单从不出现 `draft`）却会下发给前端；`submit_perm` 声明了不存在的 `report:report:submit` / `sales:quotation:submit`。全部修正。
- **422 字段级错误**：后端此前把 `exc.errors()[:5]` 用 `"; "` 拍平成字符串、`data=None` —— 字段数组在服务端即被销毁、第 6 个起静默丢弃。现在下发结构化 `data.errors = [{field, message, type}]`（全量不截断），前端 `parseValidationErrors` + `useServerFieldErrors` 就绪。
- **Redis `refresh:user:{uid}` 永不过期**：`sadd` 后 `ttl()` 返回 `-1`，而守卫对 `-1` 显式跳过 → `expire` 永不执行，每个登录过的用户留一个永久 set（内存泄漏）。修守卫。
- **深分页无保护**：`PAGE_MAX = 10**9` → `?page=1000000000&size=200` 会 `OFFSET 2e11` 全表扫描后丢弃（不报错只挂住）。改 `100000`。
- **迁移漂移 71 处归零**：`tests/conftest.py` 用 `create_all` 不跑 alembic，导致模型与迁移链的索引漂移**在架构上永远测不出来**。新增 `scripts/check_migration_drift.py`（记录型 fake op 静态重放迁移链）并接入 CI 作为硬门禁；34 处通过**改模型向库看齐**消除（`saf_*` 唯一索引显式命名、`vis_*` 24 个索引补 `index=True`、8 处 `unique=True, index=True` 改 `unique=True`），其余由迁移 `nk2b3c4d5e6` 处理（23 个 create + 6 个 drop）。**当前漂移 0。**
- **错误码双侧镜像**：`frontend/src/api/types.ts` 的 8 个 `*_ERR` 常量共 47 个码此前**全仓零 import（100% 死代码）**，后端 146 个码里 99 个未镜像。新增 `scripts/check_error_code_mirror.py` 并改为单一 `export const ERR`；**当前 147 vs 147 一致。**
- **前端**：OA 条件真值表与后端 `condition.py` 对齐（此前字段在前端被隐藏、服务端却判必填，用户提交后收到 62002 且看不到出错字段）+ 51 个用例固化；金额运算改走 `utils/money.ts`（整数分 + 银行家舍入，此前与后端 `Decimal.quantize` 口径不同、预览合计与保存后差 1 分）；`TabWorkspace` 滚动恢复改有界轮询（此前 `nextTick` 时列表数据未回来、`scrollTop` 被钳到 0，「滚动记忆」实际不生效）；`ListPage` 加错误条 + 重试（此前 `error` 状态被赋值但全仓零渲染，加载失败只剩空白且无重试入口）；`ResponsiveTable`/`ListTable` 泛型化（`as unknown as` 227 → 35）；`scan-literal.mjs` 补 CJK 标点与全角区间（此前 36 行中文标点逃过 CI 闸门）+ `stripComments` 保留换行（此前 115 个文件报错行号偏移）；`Maintenance.vue` 的 `defineOptions.name` 与文件名不符导致 KeepAlive 永久失效；`storage` 事件跨标签同步（此前 A 标签登出后 B 标签仍显示已登录，直到 401 才整页跳转、正在填的表单直接丢失）；排程/工序时间不再整体早 8 小时（`toISOString().slice()` 取 UTC）；报价有效期不再少一天；`StaffList` 授权/代理两列恒空白（后端不下发 `authTypeText`/`statusText`）；`http.ts` 的 `download()` `fallbackName` 死参数 + blob 重复解析；`tabs.ts::close()` 的 `persist()` 早于 return；`theme.applyFromPrefs` 副作用重复触发。
- **`http.ts` 核心逻辑此前零测试**（只有 5 个 token 存储用例，而 CLAUDE.md 记录过「只存 access token 导致下一轮续期 401 被踢回登录页」的真实故障）。补到 23 个用例（refresh 单飞、20001 重放、不无限重试、blob 下载与 fallbackName、`toQuery` 的 filters/range、content-disposition 解析、422 字段还原）。
- **工程化**：CI 加 `alembic check` + 漂移脚本两道硬门禁、`uv sync --frozen`、`pytest --cov`（`--cov-fail-under` 起步 45，需按实测调整）、`timeout-minutes`、`concurrency`、`permissions: contents: read`、7 个 action 钉 SHA、`uvx pip-audit` / `pnpm audit`、Docker 镜像构建验证 job；`test_changelog.py` 补 `backend/uv.lock` 版本断言；`test_zz_purge.py` 全文包 `try/finally` 并断言恰好 9 张保留表（此前断言失败会静默损坏后续全部审批用例）；补 5 个零测试模块的 HTTP 层测试（safety 22 / equipment 14 / workapply 6 / capacity 2 / revenue 3 端点）+ 3 个并发用例（或签并发、withdraw 竞态、`apply_result` 幂等）+ OA 公式真值表 60+ 断言；备份 meta 加 sha256 + 行数、三个产物改原子替换、mysqldump 补 `--routines --events --hex-blob`；`deploy/RESTORE.md` 新建；`deploy/.env.example` 新建；`wecom_templates` 单模板失败改 SAVEPOINT（此前会回滚已导入的前 N-1 个并仍打印 "seed ok"）。
- **部署**：迁移与启动解耦（镜像 CMD 只留 uvicorn，迁移改为 `docker compose run --rm backend alembic upgrade head` 前置）；backend 加 healthcheck 探 `/api/v1/health`、frontend 改 `condition: service_healthy`；四服务统一日志轮转（json-file 50m×5）+ `deploy.resources` 限额；nginx 补 `server_tokens off` + gzip + 7 个安全响应头 + `X-Forwarded-Proto`；数据卷从匿名卷改 bind mount（**升级时需先迁移数据，否则会丢**）；自动备份默认开启（种子 `backup.enabled=1`）+ 锚点目录移出备份包 + 每日 03:17 独立锚点任务；`ENV=prod` 跳过 11 个演示账号与 40 个 mock 账号种子。

### Changed

- **`sys_audit_log` 新增 `key_version` 列**（v1 = jwt_secret 派生 / v2 = 独立根密钥）。不参与 `row_hash`（不在 `_HASH_FIELDS`），因此加列不破坏历史链；校验时按行版本选密钥，存量行按 v1。
- **审批实例/待办/工序新增生成列 + 唯一索引**（MySQL 无部分唯一索引，用 `GENERATED ALWAYS AS ... STORED` 表达「同单据只能一个 running」「同节点同人只能一个 pending」「同任务只能一道 running」）。建索引前迁移会检测存量重复并**抛错中止 + 打印清理 SQL**，不静默跳过。
- **复合索引**：`approval_task(assignee_id,status,deleted)`、`approval_instance(biz_type,biz_id,deleted)`、`approval_instance(initiator_id,status,create_time)`、`task_task(owner_id,status,deleted)`、`task_task(customer_id,status,create_time)`、`sys_audit_log(create_time)`（此前该列无索引而审计列表按它排序）、`prd_schedule(resource_type,resource_id,plan_start,plan_end)`。`deleted` 一律放末位以便 `filters.py` 的 `deleted != 0` 走索引条件下推。
- **5 张「只追加」合规留痕表补 `BEFORE UPDATE`/`BEFORE DELETE` 触发器**（`vis_access_log` / `vis_nda` / `hr_authorization_event` / `kb_link_log` / `sys_audit_failure`）—— 此前只有 `sys_audit_log` 有，其余只靠应用层约束。
- **敏感列加宽**：`crm_partner_staff.id_no` / `vis_visit.id_no` / `vis_nda.id_no` / `vis_blacklist.id_no`（64→255）、`user_bank_account.card_no`（32→255）—— 密文（`enc:` + base64）存不下，不加宽生产写入即截断。
- **`approval_instance` 新增 `running_key` / `approval_task` 新增 `pending_key` / `task_process` 新增 `running_key`**（生成列，见上）。
- **列表与导出**：`oa/service.py` 的 7 个 `_search_*` 补 `page`/`size`（分页契约唯一形状不一致处）；`my_instances`/`admin_instances` 改用 `apply_list_filters`（`q` + `filters[]` + `range[]`，`keyword` 仍兼容）；`task` 进度列表由裸数组改 `{items,total,page,size}`；`export_xlsx_styled` 改 `write_only=True`；`hr/employee` 与 `hr/org` 的列表/导出改批量版（`employee_out_batch` / `position_out_batch`，N+1 由 40 万次查询降到 5 次）；`approval/service` 的「我发起的」批量预取（40 → 3）；OA 公共日历由最多 3000 次查询降到 3；`oa/stats` 改纯 SQL 聚合；产能看板两遍遍历合并为一遍、下钻不再重建整看板；营收看板两条全表扫描按「本次需归类的合同 id 集合」`IN` 收紧。
- **前端首屏**：i18n 改按 locale 懒加载（52 个 locale JSON 此前全部静态 import 进首屏，两种语言都下载）—— 入口 chunk **960KB → 72KB**；`manualChunks` 拆 `vendor-element` / `vendor-icons` / `locale-zh-CN` / `locale-en-US`。
- **门户外壳与导航**：门户首页按 `hasScope()` 隐藏入口（progress/reports/billing 需 `entrust`、handovers 需 `visit`）；访客登记改为「保存草稿」+「提交审批」双按钮（新增内部 `POST /visitor/visits/{id}/submit`，`registry.py::BINDINGS` 的 `visitor_visit` 不再是死条目）；流程启用时内网访客单不再允许走遗留审批链（违背 ADR-0004 单一引擎）。
- **`core` 不再反向依赖业务模型**：`core/deps.py` 的 `User` 改函数内导入 + duck typing，`SUPER_ROLE` 上提为常量。
- **5 个巨型前端组件拆分**（零行为变更的纯重构，除下述窄屏降级）：`DocumentCenter.vue` 1852→1410、`EquipmentList.vue` 1523→770、`InspectionList.vue` 1486→515、`TaskDetailPanel.vue` 1138→281、`CustomerDetailDrawer.vue` 1023→888，共拆出 34 个子组件 + 6 个 composable（`useDriveNavigation` / `useDocumentUpload` / `useShareLink` / `useEquipmentAlerts` / `useSafetyStatusMaps` / `useSafetyCounts` / `useTaskDetail`）。对外接口（`componentKey`、props、emits、`defineOptions.name`）逐字未变；新组件 `name` 与文件名一致（KeepAlive 依赖）。**唯一用户可见变更**：客户详情抽屉的 8 张裸 `el-table` 换 `ResponsiveTable`（窄屏自动降级卡片流），crm 域裸表归零。
- **`frontend/src/api/types.ts` 刻意不拆**（4315 行）：跨 21 个域被上百处引用，按域拆会引入循环依赖与大量 re-export，回归面大于收益；建议单独立项走「按域增量拆分 + 旧文件保留为 barrel」。

### Added

- `docs/audit-report-2026-12-04.md` —— 全量审计报告（15 严重 / 32 高 / 60+ 中 / 30+ 低，含「已核查未发现问题」与 24 项「待确认」）。
- `backend/alembic/versions/nk2b3c4d5e6_audit_2026_12_hardening.py` —— 索引漂移对齐 + 敏感列加宽 + 复合索引 + 生成列部分唯一索引 + 只追加触发器。
- `backend/scripts/repair_2026_12_audit.py` —— 存量数据修复（折旧重算 / PII 加密 / 盲索引回填 / NDA 重签 / 工时直通态回填），**写但未执行**，需 DBA 备份后按 `--dry-run` → `--apply --only <项>` 手工跑。
- `backend/scripts/check_migration_drift.py` —— 静态重放迁移链与模型元数据比对（不连库），CI 硬门禁。
- `backend/scripts/check_error_code_mirror.py` —— 后端错误码与前端镜像比对，CI 门禁。
- `backend/app/core/ratelimit.py` / `backend/app/core/upload.py` —— 限流与分块上传 helper（零新依赖）。
- `backend/app/modules/settings/automation.py` 白名单校验、`backend/app/modules/knowledge/service.py` 的 `perm_of_folder` / `perm_of_space` / `assert_folder_perm` / `assert_space_perm`。
- `GET /admin/audit-failures`（证据缺口台账）、`GET /admin/backups/{name}/verify`（sha256 + 行数校验）、`POST /visitor/visits/{id}/submit`、`GET /api/v1/health/detail`。
- `deploy/RESTORE.md`、`.github/workflows/release.yml`、`frontend/e2e/*` + `frontend/playwright.config.ts`（骨架，**需 `pnpm add -D @playwright/test` 才能跑**）。
- 新权限码：`approval:view:all`、`crm:staff:idno`、`visitor:idno:view`、`visitor:visit:submit`、`admin:audit:manage`（均已登记 `MENU_TREE`）；新角色 `hr_idno_viewer`。
- 新错误码：`RECYCLE_PURGE_BLOCKED = 30010`、`AUTH_RATE_LIMITED = 20015`（双侧已登记）。
- 前端：`composables/useRowBusy.ts`、`utils/money.ts`、`composables/useServerFieldErrors.ts`、审计失败台账视图、备份校验弹窗。

### Deprecated

- `hr/schemas.py::EmployeeIn.submit`（工时 create/update 不再执行提交，必须走 `POST /hr/timesheets/{tid}/submit`）。
- `asset/schemas.py::StockCountItemIn.book_qty`（服务端实时取账面数，入参仅用于显示差异）。
- `oa/service.py` 管理端列表的 `keyword` 参数（改用 `q`，仍兼容）。

### Removed

- `settings/automation.py` 对未登记 `sys_config` key 的静默写入能力。
- `maintenance/service.py` 对 `hr_authorization_event` / `sys_login_log` / `approval_instance` / `approval_record` / `sys_recycle_bin` 的清空。
- `maintenance/router.py::retime` 对 `approval_record` 与 `report.seal_time` 的支持。
- `hr/schemas.py::EmployeeIn.employ_status` 的**更新**能力（建档仍可指定初始值，更新必须走人事事务单据）。
- `safety/schemas.py::InspectionIn.status` / `HazardIn.status`。
- `frontend/src/api/types.ts` 的 8 个零引用 `*_ERR` 分散对象（合并为单一 `export const ERR`）。
- `backend/scripts/` 的迁移漂移与错误码镜像不可见性（改为 CI 门禁）。

### Known Issues

- **`sys_audit_log` 无分区/归档策略**：该表有 `BEFORE DELETE` 触发器，只能无限增长；`approval_record` / `ast_ledger` / `vis_access_log` 同样无上限。分区要求把分区键并入主键并重建表、且与触发器语义冲突，属独立工程（本版本未做）。
- **`--cov-fail-under=45` 是猜测值**，首次 CI 运行后需按实测覆盖率调整。
- **`pip-audit` / `pnpm audit` 暂为 `continue-on-error`**（先建立可见性，基线清干净后应转硬门禁）。
- **nginx 新增 CSP（`script-src 'self'`）** —— 若前端有内联脚本会白屏，需实测。
- **`@vitejs/plugin-vue@5` peer 要求 `vite ^5` 而 `package.json` 声明 `vite ^6`**，pnpm 装了两份 vite —— 阻塞把 `tsconfig.node.json` 纳入 typecheck，也可能影响构建产物，需单独处理。
- **`production/capacity_router.py::detect_conflicts` 只比相邻两条**（排序后 i-1 vs i），长区间跨多个短区间时漏检重叠；`publish_plan` 的 `others` 用 `plan_id != pid`，`plan_id IS NULL` 的已发布行被 SQL NULL 比较排除、不参与冲突检测。
- **`create_user_account` 不校验口令强度** —— HR 入职单手填密码的路径已在本版本补上校验，但 `hr/employment.py` 的其余调用点仍需复核。
- **`registry.require_manual` 现在多一次 `resolve_definition` 查询** —— `settlement` / `task` / `oa` 这类 `definition_code=""` 的绑定会走 `approval_svc.resolve_definition`；高频调用点可考虑传入已解析结果。
- **`PII_KEY` 配错时 `EncryptedIdNo` 解密抛错会让访客/CRM 列表端点整体 500** —— 响亮失败优于静默错数据，但需要运维告警。
- **约 83 处详情页/抽屉内嵌裸 `<el-table>` 未改 `ResponsiveTable`**（窄屏仍横向滚动）；`frontend/src/api/types.ts` 的 `no-explicit-any` 存量 58 个文件已豁免（清单只许变短）。
- **`_PURGE_TABLES` 仍清空 `SettlementConfirmRecord` 与 `VisitorApproval`** —— 与已保留的 `vis_access_log` / `vis_nda` 同属放行证据链，建议合规评审后决定是否保留。
- **`hr/employee.py::_has_id_no_hash_column` 运行时探测已多余**（迁移已上），每次建档多一次 SAVEPOINT 探测，可简化。
- **`/admin/users/options` 与 `/admin/dict/items` 未收紧权限** —— `userOptions` 被 `ApprovalActionbar`（加签/转办）与 `OaControl`（表单选人）用于普通用户，`dictItems` 是全站 `useDict` 数据源，收紧会打断全站功能。

---

## [0.15.3] - 2026-12-02

### Added

- **AI 浮动按钮显隐**：后台“AI 全局助手（浮动按钮）”开关现已接入入口与聊天面板，保存后当前会话立即刷新，关闭时两者一并隐藏。

### Fixed

- **移动端 Dock 对齐**：统一导航高度令牌，修正安全区下中央按钮偏移，增加列表底部预留，避免分页等内容被 Dock 或悬浮按钮遮挡。

---

## [0.15.2] - 2026-12-02

### Added

- **往来单位多选**：单位类型改为客户/供应商复选框，供应分类改为字典复选框；新增 `supplyCategories` 多值接口并保留旧字符串字段兼容，新增迁移 `nj2b3c4d5e6_partner_supply_categories.py`。

### Fixed

- **表单设计器字段编辑**：修复画布点击冒泡导致右侧属性面板立即清空的问题，已有字段可切换、失焦重选并持续编辑。
- **设计态业务隔离**：设计画布统一禁用下拉、上传等控件交互，拦截数据更新及附件变更，避免误提交或产生真实附件。

---

## [0.15.1] - 2026-12-01

### Added

- **OA 设计器易用性**：桌面/移动栅格增加数值步进与 1/4、1/2、整行快捷按钮；表单图标改为复用系统图标库的可搜索、可预览选择器。

### Changed

- **统一页面模板**：表单设计和申请提交全屏页复用系统 `PageHeader`、`.bs-page` 与内容卡片，主要操作收入页头，并补齐窄屏布局。

### Fixed

- **栅格配置实际生效**：附件、明细等控件不再被强制整行，真实移动视口自动使用移动栅格，设计预览与提交渲染共用同一宽度计算逻辑。

---

## [0.15.0] - 2026-12-01

### Added

- **TPCworkflow 表单设计能力完整嵌入 OA**：三栏设计器支持分区、桌面/移动栅格、拖放排序、35 类控件（TPC 32 类 + 3 类业务扩展）、手工/字典/配置表选项、字段与分区联动、条件显隐/必填/只读、公式、币种汇率、半日区间、明细汇总、打印设置和流水号；设计草稿继续按用户与表单隔离保存。
- **真实附件与数据资产**：OA 附件支持多文件/图片上传、预览、下载、格式与大小校验；新增控件配置表（公司/个人记录隔离）、智能票据 AI 草稿识别、公共日历，以及新增 `oa_attachment` / `oa_record_set` / `oa_record` / `oa_serial_counter` 表。
- **TPCworkflow 流程设计与运行增强**：流程节点支持全屏编辑、发起人/指定部门负责人、类型化条件分支、逐字段隐藏/只读/可编辑、节点必填/必改、邮件与申请人通知、空审批人策略和重复审批人策略；审批人可在权限范围内修改 OA 表单并同步流程变量。

### Security

- **OA 附件权限闭环**：附件使用 UUID 存储名，上传人归属与单据绑定在服务端强制校验，下载仅允许上传人或单据相关人；禁止跨用户、跨单据复用附件，未绑定附件仅上传人可删除。
- **节点改单服务端复核**：隐藏/只读字段不可越权修改，节点必填/必改在服务端再次验证；公式、折合人民币和流程变量由服务端重算，时间线保留字段编辑记录。

### Fixed

- **设计器实际可用性**：替换手工附件 URL 占位实现，修复 Vue 响应式对象深拷贝导致的节点配置/字段复制异常，修复或签已处理任务状态对重复审批人去重判断的干扰。
- **兼容与迁移**：保留既有扁平 `fields[]` 与历史附件 URL 数据，新增 `sections[]` 分区快照和流程包字段；当前迁移 head 为 `ni2b3c4d5e6_oa_tpc_form_parity.py`。

---

## [0.14.1] - 2026-12-01

### Security

- **审批与合同数据权限补齐**：审批实例快照及两条时间线统一限制为发起人、节点处理人、抄送人或 `approval:view`；内部合同下拉要求合同/任务业务权限，门户合同与委托撤回强制 `entrust` 范围。
- **门户会话即时失效**：登出、改密、管理员重置密码或停用账号时，同时吊销 access/refresh token；refresh 轮换改为原子消费，报告一次性下载码改为 Redis Lua 原子校验并消费。
- **导出与富文本安全**：Excel 公式前缀统一转义，报价 HTML 使用服务端白名单消毒，生产环境拒绝短 JWT 密钥；Compose 必填数据库密码和 JWT 强密钥，MySQL/Redis/API 默认仅绑定本机。

### Fixed

- **财务口径纠正**：门户与 AI 只统计已确认回款、已签开发票，待回款不再因未审核/驳回记录变负；营收看板客户筛选同时作用于合同、结算和回款；发票/回款更新时间改用自身字段。
- **通用列表与任务回收**：日期区间截止日包含全天；任务删除进入回收站并支持条目、样品、工序、分配与追溯级联恢复；报价自定义说明/条款在详情和打印布局中保留。
- **工程与备份**：Alembic 注册全部业务模型，消除 autogenerate 误删表风险；企微种子默认不再改写源流程包；内置数据库备份使用一致性快照，新增上传附件与审计锚点侧车归档及下载，审计锚点使用独立 Docker 卷持久化。
- **UI/UX**：修复移动 Dock 文字裁切与 AI 悬浮按钮遮挡，提升浅色/深色辅助文字对比度，文档、流程、工作台卡片支持键盘操作及可访问名称，裸表格增加窄屏横向滚动兜底，门户品牌请求去重并增加失败重试，财务金额统一格式化。
- **包体优化**：Element Plus 全局组件改为首次使用时异步加载，移除约 922 KB 的单一 `vendor-element` chunk；报价预览与打印逻辑保持可用。

---

## [0.14.0] - 2026-11-26

### Added

- **B6 设备台账 / 能耗采集 / 设备预警**（`ast_equipment` / `ast_equipment_metric` / `ast_equipment_alert`）—— 设备台账（编号·类别·车间·供应商·状态·责任人·保养周期·累计工时）、按日 + 班次的能耗与运行数据采集、5 类设备预警（保养逾期 / 能耗异常 / 利用率偏低 / 故障 / 状态异常）与「待处理 → 处理中 → 已关闭」处理闭环；`POST /asset/equipment-alerts/scan` 按规则**幂等**扫描生成预警（跳过已报废设备）；设备看板含状态 / 类别分布、能耗趋势、Top5 能耗设备与保养逾期数。前端 `asset/pages/EquipmentList.vue`（设备 / 能耗 / 预警三页签）。
- **B7 产能利用率看板**（`production/capacity_router.py`，不建表，实时汇总排程 + 设备台账）—— 占用工时 / 可用工时 / 利用率 / 超负荷设备数 / 冲突清单 / 分类（风洞·CFD·加工·试验·其他，含**台次**口径）/ 车间维度 / 趋势（≤31 天按日，否则按自然周）+ 单设备下钻（排程明细 + 每日利用率曲线）。利用率口径与降级策略见 `docs/api-contract.md`。
- **B7 营收分析看板**（`sales/revenue_router.py`，不建表）—— **合同额 / 结算额 / 回款额三口径**（口径不可相加）、已签未结算 / 已结算未回款 / 结算率 / 回款率、按业务线（`biz_block`）与客户拆分、月度趋势与「按客户」导出；口径说明由服务端下发（中英各一份），前端不写死。
- **B8 安全巡检管理**（新域 `app/modules/safety/`，`saf_inspection_plan` / `saf_inspection` / `saf_hazard`）—— 巡检计划（类型·区域·巡检项·周期·责任人）、巡检记录（结果·异常数·逐项结果）、**隐患整改闭环**（上报 → 整改 → 验证 → 关闭，不通过退回整改）、安全看板（等级 / 状态 / 区域分布、逾期 Top、完成率、隐患趋势）。巡检记录提交时按异常项**自动生成隐患**。
- **B8 作业申请流程**（叉车 / 吊装 / 高处 / 动火）—— **复用 OA 域**：4 张作业许可模板（`work_apply_*`）+ 流程定义（`work_apply_*_approve`），审批链「安全员审核（ROLE=security_officer）→ 部门负责人审批（DEPT_LEADER）」；列表 / 状态计数 / 模板目录 / 详情（含表单结构与审批时间线）/ 发起 / 撤销（仅申请人本人、仅审批中）。
- 新增错误码并**双侧登记**（`app/core/response.py` + `frontend/src/api/types.ts`）：`ASSET_EQUIPMENT_NOT_FOUND`(97010)、`ASSET_EQUIPMENT_ALERT_INVALID_STATE`(97011)、`PRODUCTION_CAPACITY_NOT_FOUND`(99006)、`SALES_REVENUE_INVALID_STATE`(64005)、`SAFETY_NOT_FOUND`(98020)、`SAFETY_INVALID_STATE`(98021)、`OA_WORK_APPLY_INVALID_STATE`(62006)、`OA_WORK_APPLY_NOT_FOUND`(62007)。
- 新增权限码并登记进 `app/seeds/init_data.py::MENU_TREE`：`asset:equipment:*`（list/create/edit/delete/metric:create/alert:create/alert:handle）、`production:capacity:list`、`sales:revenue:view`、`safety:inspection:*` + `safety:hazard:*`（并授予角色 `security_officer`）、`oa:workapply:list` / `oa:workapply:create`。
- 新增编号规则：`equipment_alert`(YJ)、`safety_plan`(JH)、`safety_inspection`(XJ)、`safety_hazard`(YH)。

### Changed

- **「需求登记」页的 5 个待开发项置为已交付**（`frontend/src/locales/{zh-CN,en-US}/planned.json`）：设备资产台账、产能利用率看板、营收分析看板、安全巡检管理、作业申请流程 —— 描述改写为实际交付内容。
- **手写迁移**（`alembic/env.py` 未 import asset / safety 域的新模型文件，autogenerate 会误删表）：`ng2b3c4d5e6_equipment_ledger.py`（B6 三表）、`nh2b3c4d5e6_safety_inspection.py`（B8 三表，**当前 head**）。

### Fixed

- **`ListTable` 的单元格自定义插槽写法纠正** —— `ListTable` 内部把 `ResponsiveTable` 的 `cell` 槽翻译成**按列名派发**的具名槽（名字 = `col.slot || col.prop`），安全巡检页原先写的 `<template #cell="{ row, col }">` 会被**静默忽略**（不报错、不渲染，状态标签与单号链接全部丢失）。改为按列名插槽（`#planNo` / `#status` / `#level` / `#deadline` / `#result` / `#recordNo`），桌面表格与窄屏卡片流同源渲染。

---

## [0.13.2] - 2026-11-26

### Removed

- **删除 `bs-page--narrow` 修饰类与 `--bs-layout-content-narrow-max-width` 令牌**（960px）—— 这套「页面根限宽 960px 居中」的机制源自最初的页面骨架设计，本系统不需要：页面根一律满宽，表单列要收窄就在**表单自身**上用 `--bs-layout-form-max-width`（640px）/ `--bs-layout-field-max-width`（420px）。移除后 6 个页面（AI 设置、知识库设置、AI 问答、个人资料、合同编辑、门户访客详情）内容占满内容区，不再挤在页面中间一小块、两侧留白。

### Fixed

- **「流程与事件开关」页面恢复全站统一宽度** —— 该页根容器误挂了 `bs-page--narrow`（内容列限宽 960px 居中），而本页是**宽表格页**（流程表 7 列 / 事件处理器表 3 列），限宽导致内容全部挤在页面中间一小块、两侧大片留白。现在与「系统管理」其余页面一致占满内容区；两张区块卡的标题统一走 `card-title`（与 `SystemSettings` 同款）。
- 合同编辑页的表单列改为在 `.edit-form` 自身限宽 640px（随 `--narrow` 移除后的补偿），OA 申请表单的 `.apply-body` 同样改用 `--bs-layout-form-max-width`。

---

## [0.13.1] - 2026-11-26

### Fixed

- **文档中心恢复左右两栏布局**（B12 跟进）—— 页面根容器 `.drive` 同时挂了 `.bs-page` 基类，而基类是 `flex-direction: column`，导致左栏被按纵向排列、且 `flex: 0 0 240px` 变成了**高度**约束，左栏被压成 240px 高，目录结构挤在一起完全看不全，主区也被挤到左栏下方。现在根容器显式 `flex-direction: row` + `align-items: stretch`，左栏固定 260px 宽并撑满整列高度。
- **左栏目录不再与页脚重叠**：搜索框 / 页签 / 页脚改为 `flex: none` 不参与压缩，导航区成为左栏里唯一可滚动的一段（`flex: 1 1 auto; min-height: 0; overflow-y: auto`），目录条目行高与内边距放大，长名称省略号截断。

---

## [0.13.0] - 2026-11-26

### Added

- **文档中心改微盘式导航与呈现**（B12）—— 文档管理的导航与形式参考微盘重做：
  - **左栏固定导航**：搜索框、`文件`｜`分类` 两个页签、分组「最近查看 / 全部文件 / 我的空间 / 我分享的 / 置顶 / 共享（按归属部门分组、可折叠）」，底部展示存储用量并提供「分类管理」「空间管理」入口。
  - **主区目录浏览**：标题 + 后退 / 前进（导航历史栈）、`上传`（单个 / 批量）与 `新建`（文件夹 / 空间 / 分类）下拉、列表 / 网格视图切换；表格列为 **名称 / 最近更新 / 更新者 / 大小**，**子文件夹与文档混排**（子文件夹在前，带文档数），文件夹带「外部可访问 / 限制成员权限」角标。
  - **新端点 `GET /knowledge/browse`**：一次返回 `{space, breadcrumb, stats, folders, documents}`，可见口径与文档列表完全一致，子文件夹不分页、文档分页，排序白名单 `name` / `updateTime` / `size`。
  - **空间置顶**：`kb_space` 新增 `pinned` 列（迁移 `nf2b3c4d5e6_kb_space_pin.py`）+ `POST /knowledge/spaces/{sid}/pin`，左栏「置顶」分组由此驱动。
  - 新增测试 `backend/tests/test_knowledge.py` 3 例（目录浏览混排与面包屑 / 外部可访问与限制成员权限标记 / 空间置顶切换）。

### Changed

- **分类管理、空间管理不再作为独立导航入口** —— 按「分类是可选项，后期在企业门户展示相关制度文档时可用」的口径，管理能力并入文档中心页面的抽屉（`CategoryManager.vue` / `SpaceManager.vue`）；分类树仍是多级可定义的，结构与端点保持不变。
- 导航结构收敛后，种子新增 `REMOVED_MENUS` + `_retire_menus()`：下线旧菜单时**逻辑删除菜单并物理删除 `sys_role_menu`**，再把角色授权改挂到承载同一权限码的新按钮上 —— 关系表不按 `deleted` 过滤，软删收不回权限。
- 权限码 `knowledge:category:list` / `:edit` / `knowledge:space:list` / `:edit` 改挂在「文档中心」菜单的按钮子项上（`knowledge-doc-category-*` / `knowledge-doc-space-*`）。
- `GET /knowledge/categories` 与 `GET /knowledge/spaces` 的读权限放宽为「分类 / 空间读权限 **或** 文档读权限」任一满足；`GET /knowledge/spaces` 追加返回归属部门名称 `deptName`（供共享分组）。

### Removed

- 删除独立页面 `knowledge/CategoryList` 与 `knowledge/SpaceList`（能力并入文档中心页面）。

---

## [0.12.0] - 2026-11-25

### Added

- **知识与文档中心**（新域 `app/modules/knowledge/`，`kb_*` 前缀表）—— 对应「标准与方法库 / 体系文件 / 公司制度 / 设备操作说明 / 上墙看板 / 标志标识标牌」等企业文档共享场景：
  - **多级可定义分类树**（`kb_category`，物化路径 + 层级）：改上级时整棵子树重算层级与路径，**环路保护**（挂到自己的子孙下直接拒绝），有子分类或被文档引用时不可删除；前端树形浏览 + 关键词剪枝检索。
  - **个人空间 / 共享空间**（`kb_space`）+ **文件夹树**（`kb_folder`），文件夹可单独对外共享。
  - **单个 / 批量上传**：批量上传**不整体回滚**，逐项返回成败与原因；**允许格式与大小上限在系统管理区单独设置**（`GET/PUT /knowledge/settings` → `sys_config`，传空格式列表 = 回落系统默认）。
  - **常见办公文档在线浏览**：服务端抽文本预览（`openpyxl` / `python-docx` / `pypdf`），**前端不引入新的 npm 依赖**；另提供原文件内联预览与附件下载。
  - **版本控制**：版本历史留档，回滚以历史版本内容生成新版本（历史不丢）。
  - **文档权限与分享权限**：授权维度为 用户 / 角色 / 部门，权限档位 `只读 / 可编辑 / 可管理`，并标记内部 / 外部人员；作者天然可管理、编辑者可编辑；**无授权者列表不可见、详情直接拒绝**。
  - **外部分享链接**：可设内部 / 外部、只读 / 可编辑 / 可上传、有效期与上传次数上限；**文件夹共享给外部后生成链接，访问者用手机号收短信验证码验证身份后浏览或上传**，令牌 2 小时有效；外部访问与上传逐条写入只追加的留痕表。
  - 前端页面：文档中心、分类树、空间管理、分享链接管理，以及**免登录的外部分享公开页**（`/knowledge/share/:token`）。
- **全站统一回收站**（`app/common/recycle.py` + `app/modules/recycle/`）：**所有删除动作**（不分模块）都有回收入口，**默认保留 180 天内不允许彻底删除**（保留期可在系统管理区调整，保留期内「彻底删除」由服务端强制拒绝）。设计要点：业务表**仍用 `deleted` 标记逻辑删除、不新增列**；删除人 / 删除时间 / 保留期到期时间统一记在登记表 `sys_recycle_bin`；恢复时一并还原「改名让位」的唯一键与级联软删的子行。
- 新增测试 `backend/tests/test_knowledge.py`（分类树 / 空间 / 上传 / 格式与大小限制 / 预览 / 版本回滚 / 授权 / 外部分享链接 / 删除恢复）与 `backend/tests/test_recycle.py`（保留期设置 / 删除登记 / 恢复改名还原 / 保留期闸门 / 到期清除）。

### Changed

- 侧边导航的「知识与文档」目录组移到**经营与协同**分区下（此前作为独立顶层分区会打乱既定的 10 分区导航结构）；「知识中心设置」与「回收站」归入系统管理区。
- 错误码新增 `94001`–`94009`（知识库）与 `30006`–`30009`（回收站），已在后端错误码注册表与前端镜像**双侧登记**。

---

## [0.11.0] - 2026-11-25

### Changed

- **左下角「系统管理」弹层改为分组手风琴**：此前弹层把所有系统管理分组一次性铺开，菜单一多就得上下滚动（`max-height: 60vh` 之外再加内部滚动条）。现在分组头可点击折叠（与主导航分区一致的箭头 + 计数徽标），**同时只展开一个**，展开另一个即收起已展开的；打开弹层时自动展开当前路由所在分组。移动端汉堡抽屉的「系统管理」区同步改为同样的分组手风琴。

---

## [0.10.0] - 2026-11-24

### Added

- **审计日志 / 登录日志的 IP 属地**：IP 下方以更小的字号展示属地（省 / 市，如「安徽省 宣城市」），内网 / 回环分别标注「内网」/「本机」。数据源为**离线 ip2region v4 库**（`backend/app/core/data/ip2region_v4.xdb`，随仓库入库）+ vendored 纯 Python 绑定（`backend/app/core/ip2region/`，Apache-2.0 / MIT 双许可）—— **不引入 pip 依赖、不访问外网**。属地在**读取时**计算：审计表是只追加的（不可 UPDATE），落库属地需要回填历史行，因此不出列、不加迁移，顺带让历史记录立即就有属地。
- **新增登录日志查询端点** `GET /admin/login-logs`（沿用 `admin:audit:list` 权限）：此前 `sys_login_log` 只写不查，没有任何读取入口。审计日志页新增「审计日志 / 登录日志」视图切换，登录日志支持按用户名检索、按成功 / 失败过滤。
- 新增测试 `backend/tests/test_audit_ip_region.py`（属地分类、公网解析、审计 / 登录日志出参、门户入口不在内网导航）。

### Changed

- **内网导航移除「客户自助 / 在线委托」两个外部门户入口**（`PortalHome` / `PortalOrders` 改为隐藏菜单）：门户是与内网隔离的第二套外壳（独立认证 `partner_user` / `typ=portal_access`），内网人员点进去只会跳到门户登录页，体验很差。菜单行保留（权限点仍由其承载），门户用户仍可直接访问 `/portal`。

---

## [0.9.0] - 2026-11-24

### Added

- **登录页新增「记住登录状态」勾选**：勾选 = **30 天内免登录**（refresh token 30 天 + 令牌存 localStorage，跨浏览器重启保留）；不勾选 = **仅本次浏览器会话**（refresh token 12 小时 + 令牌存 sessionStorage，关闭浏览器即退出）。会话口径写进 refresh token 的 `rem` claim，**刷新轮换时必须继承**，否则「不记住」会被悄悄延长成 30 天。
- **改密后吊销该用户其余登录会话**：会话最长 30 天，不吊销等于旧密码在别处仍可用；带 `refresh_token` 调用则保留当前设备会话（改密后不强制自己下线）。Redis 侧新增「用户全部会话」索引 `refresh:user:{uid}`，支持按用户批量吊销。
- 新增环境变量 `REFRESH_TOKEN_EXPIRE_DAYS`（默认 30）/ `REFRESH_TOKEN_EXPIRE_HOURS`（默认 12），`deploy/docker-compose.yml` 已透传。

### Fixed

- **修复登录状态实际只能维持 15~30 分钟、随后被踢回登录页**：后端刷新会**轮换** refresh token（吊销旧的），但前端只存了新的 access token、**没存新的 refresh token** —— 下一轮续期拿的是已吊销的旧 token，直接 401。现在前端会把轮换后的 refresh token 存回（并保持原有的「记住 / 会话」存储口径）。
- 修复登出时用的是 store 里可能已过期的 refresh token（旧会话残留）——改为实时从存储读取。

---

## [0.8.0] - 2026-11-24

### Added

- **企业微信在用的 39 个审批模板完整复刻**到本系统（源文档 `企业微信审批与组织数据技术文档.html`，**含真实人员数据 → 源文件不入库**，入库的只有脱敏后的 `backend/app/seeds/data/*.json`）。随种子自动落地：跑一次 `uv run python -m app.seeds.init_data` 即有 **39 张 OA 表单 + 39 条审批定义**（347 字段 / 350 节点 / 122 条件节点 / 106 分支 / 1487 条节点字段权限 / 64 个暴露变量字段），**0 结构性问题**。
- **流程引擎能力升级**（承接企微在用模板，原系统接不住的部分）：
  - 条件判断支持**规则组**（`{logic: "and"|"or", rules: […]}`，可嵌套）与**区间** `between`，并补齐 `in` / `empty` / `not_empty` 操作符（`approval/condition.py`、`oa/schemas.py::CONDITION_OPS`、前端 `ConditionEditor.vue`）；
  - 新增**办理节点** `executor`（单人处理，可配「办理意见必填」「办理人可修改」）；
  - 新增**流程通用选项** `approval_definition.options`（10 个开关：审批意见必填 / 意见需签名 / 允许加签 / 通过后可撤销 / 审批人可改流程 / 可改抄送 / 办理人可修改 / 允许代提交 / 明细表权限控制）—— **未配置时全部保持既有行为**；
  - 新增**节点字段权限** `approval_node.field_permissions`（`editable` / `viewonly` / `hidden`）：按当前待办节点掩码，`hidden` 字段从 schema 与数据中剔除、`viewonly` 下发只读标记；
  - 新增**审批意见手写签名**：「审批意见需签名」落地，待办按需展示签名板，签名随意见提交并写入审批时间线留痕（**只作用于审批节点**，办理节点走「办理意见必填」口径）。
- **表单控件升级**：新增 6 类控件 —— **明细表**（可增删行的子表）、**公式**（支持 `SUM(表.列)` 求和与 `HOURS(字段)` 时长，提交时服务端重算）、**手机号**、**位置**、**假勤原子**（出勤 / 请假 / 补卡）、**人事原子**（入职 / 转正 / 调岗 / 离职）；「成员」控件支持**多选**。
- **表单可见范围** `oa_form.scope_json`（部门 / 角色 / 人员），OA 目录按当前用户裁剪 —— 企微「可见范围」落地。
- **审批流程 JSON 化**（用户诉求「所有审批流程可以 json 化，为后期批量导入导出创造便利」）：定义流程包 schema `bizsys.flowpackage/v1`，一套 JSON 同时承载「OA 表单 + 审批定义」，新增 4 个端点 —— 导出全部 / 导出单个 / 导入（幂等，`?dry_run=true` 可试导入）/ OA 表单导出；新增系统管理页「**审批模板包**」（`/admin/flowpackages`）。产物 `backend/app/seeds/data/wecom_flow_packages.json`（39 个流程包）既是迁移留档，也是现成的批量导入样例。
- **模拟组织与人员种子**（全模拟，规避隐私风险）：11 个部门 → `sys_dept`（`WC01…WC11`）、23 个企微标签 → `sys_role`（`wc_tag_*`，**只做审批人来源，不绑定菜单权限**）、40 名员工 → `sys_user` + 任职 + 标签关系（用户名 `mockNNN`、姓名 `模拟员工NN`）、30 个岗位 → `hr_position`。**证件号 / 手机 / 邮箱 / 企微 vid 一律留空**。
- 新增权限码 `admin:flow:export` / `admin:flow:import` 与菜单 `menu.flowPackages`；新增手写迁移 `nc2b3c4d5e6_wecom_flow_upgrade.py`、`nd2b3c4d5e6_oa_form_scope.py`。
- 新增测试：`tests/test_wecom_org_seed.py`、`tests/test_wecom_templates_import.py`（15）、`tests/test_flow_packages.py`（9）、`tests/test_approval_executor_options.py`（12）、前端 `src/modules/oa/formLogic.test.ts`（23）。

### Changed

- 前端表单运行时支持**多选成员**、**公式聚合求值**（与后端同语义）、**节点只读掩码**；表单设计器新增「允许多选」开关与公式语法提示（`SUM(表.列)` / `HOURS(字段)`）。
- 审批操作条按流程通用选项决定「通过」是否必须填意见、是否必须签名、是否展示「加签」按钮；待办出参新增 `commentRequired` / `commentSignRequired` / `executorCommentRequired` / `allowAddSign` 四个标记。
- 条件分支的 op 编码推定口径固化：op1=eq / op2=gt / op3=lt / op4=gte / op5=lte / op6=between（文档未给 op 语义，按条件文案交叉推定；阈值恰好相等时可能有差，已列入导入报告的「待人工复核」项）。

### Fixed

- 修复 OA 表单校验把 `SUM(表.列)` 的**聚合参数误判为「引用的控件不存在」**（`_extract_aggregates` 返回值解包时丢掉了 kind，导致所有带明细表求和的公式字段都校验失败）。
- 修复企微「时长」类条件无法落到流程变量的问题：`daterange` 不可暴露，现合成 `HOURS(<字段>)` 公式字段供引擎比较。

### Security

- 移植材料全程脱敏：源技术文档 `企业微信审批与组织数据技术文档.html`（含真实人员数据）**不入库**（已在 `.gitignore`），入库的只有脱敏后的 `backend/app/seeds/data/*.json`；真实姓名一律替换为 `模拟员工NN`、账号替换为 `mockNNN`，**手机号 / 邮箱 / 证件号 / 企微 vid 全部丢弃不落盘**（本次追加清除残留的部门企微 ID）。

---

## [0.7.3] - 2026-11-24

### Fixed

- 列表页的**分页条与总条数从来没渲染过**（审计日志、在线任务委托、往来单位、合同等所有服务端分页列表都看不到翻页控件和「共 N 条」）：根因是 Vue 对 `Boolean` 类型 props 在**未传值时默认取 `false`**，`ResponsiveTable` 的 `showPagination` 未传值即 `false`，于是 `v-if="props.showPagination !== false"` 恒不成立。改为用 `withDefaults` 显式默认 `true`，分页条恢复正常。
- 审批操作条 `ApprovalActionbar` 的 `canAct` 同类隐患：未传值时默认 `false` 会整块隐藏「同意 / 驳回」按钮，改为显式默认 `true`（调用方显式传值的行为不变）。
- 分页条在窄屏改用紧凑翻页（上一页 / 页码 / 下一页）：Element Plus 的翻页条在 375px 宽度下会折成三行、把卡片列表区挤没。

### Added

- 新增 Boolean prop 默认值守卫（`frontend/src/components/booleanPropDefaults.test.ts`）：可选 Boolean prop 用「未传即允许」写法（`x !== false`）时必须在 `withDefaults` 里显式给默认值；同时锁定列表分页条默认渲染、`ListTable` 显式转发 `showPagination`。

---

## [0.7.2] - 2026-11-24

### Fixed

- 补齐三个菜单的中英文标题词条（在线任务委托 / 客户自助账号 / 客户方人员备案）：此前词条缺失，侧边导航、顶栏标题、命令面板与底部 Dock 直接回显原始键名（如 `menu.entrustList`）。

### Added

- 新增菜单标题 i18n 守卫（`backend/tests/test_menu_i18n.py`）：后端种子 `MENU_TREE` 里的每个 `menu.*` 标题键，必须在 `zh-CN` / `en-US` 的 `menu.json` 都有词条，且中英键集一致。

---

## [0.7.1] - 2026-11-24

### Fixed

- 审计日志 / 登录日志 / NDA 签名绑定的客户端 IP 改为**真实访问者 IP**：此前记录的是 TCP 对端地址（容器 nginx、网关容器的内网 IP），现由 `app/core/client_ip.py::client_ip()` 从 `X-Forwarded-For` 按受信任代理跳数还原；全仓 13 处 `request.client.host` 已替换。
- `FastAPI(version=...)` 改为取 `Settings.app_version`（此前硬编码 `0.1.0`，健康检查与 OpenAPI 报的是旧版本号）。

### Changed

- 新增反向代理链配置：`TRUSTED_PROXY_HOPS`（默认 `2` = 上层网关 + 容器 nginx）/ `TRUST_PROXY_HEADERS` / `TRUSTED_PROXY_CIDRS`（可选，按网段判定代理），由 `deploy/docker-compose.yml` 透传给后端容器；口径见 `deploy/DEPLOY.md`。

---

## [0.7.0] - 2026-11-23

### Added

- 系统管理新增「变更日志」页面（`/admin/changelog`，菜单 `menu.changelog`）：按 Keep a Changelog 规范按版本倒序展示全部功能性变动，分类徽标 + 时间线视图。
- 后端新增 `GET /api/v1/admin/changelog`（仅需登录）：解析仓库根目录 `CHANGELOG.md`，返回当前版本号、最新版本、发布日期与分类条目。
- 变更日志纳入 CI 校验：条目可解析、版本号严格递减、当前版本与 `frontend/package.json` / `backend/pyproject.toml` / `Settings.app_version` 三处一致；新增「变更日志门禁」CI 作业 —— 改动 `backend/app` / `frontend/src` / `backend/alembic` 却没更新本文件的提交直接失败。

### Changed

- 应用版本号提升至 `0.7.0`（`frontend/package.json`、`backend/pyproject.toml`、`app.core.config.Settings.app_version`）。
- 交付流程增加一步：功能性变动必须同步更新本文件（见 `docs/roadmap-2026-11.md` 的「新需求接入路径」）。

---

## [0.6.0] - 2026-11-23

### Added

- B10-1 HR L1 基础人事：组织架构（`sys_dept` 扩展 + `hr_position` 岗位说明书与关键岗位/A·B 角）、员工主数据（`hr_employee` 一人一档）、人事事务单（入职 / 调岗 / 离职 / 返聘）、代理人（`hr_delegate`）、组织与人事变更轨迹（只追加）。
- 人事事务接入审批引擎（`hr_employment_approve` 流程，`pass_through=False`），并提供独立的「生效」动作：审批通过 ≠ 生效，副作用（建号 / 任职同步 / 离职清权）统一由生效动作触发。
- B9-C3 人员授权台账（`hr_authorization`）与四处拦截点前置：报告编制、报告用章、检测进度录入、任务派工。
- 前端新增四页：组织架构、岗位与说明书、人员档案、人事事务。

### Security

- 员工证件号 AES-GCM 加密落库（`enc:` 密文），列表与详情出参一律掩码；明文仅 `GET /hr/employees/{id}/id-no` 一个出口，每次访问写入审计日志。
- 离职生效时当日回收系统权限：禁用账号、撤销 MFA、撤销人员授权、失效代理与岗位 A/B 角；物理门禁无对接的部分如实标注为待现场确认。

---

## [0.5.0] - 2026-11-22

### Added

- B5 任务扩展：工序流转（同一任务同时只允许一道工序进行中）、七维分配、全过程追溯与操作流程图。
- B5 智能排程与项目：规则式贪心排期（设备 / 人员 / 样车时段独占、物料数量占用）、项目全生命周期与甘特行。
- F5 流程注册表与事件开关：19 类单据的流程绑定、流程总开关与事件触发开关面板、六类单据的「提交审批」端点。
- F5/F6 审批人类型扩展：`FORM_USER` / `FORM_ROLE` / `FORM_DEPT_LEADER`（按表单字段解析审批人）。
- F6 对外门户专业化：门户首页、移动 Dock、筛选底部弹层、访客预约闭环（门户提交 → 审批 → 下发凭证 → 扫码签到签离）、经营数据视图。

### Changed

- 全站移动优先：列表表格窄屏自动降级为卡片流、主操作吸底、筛选改底部弹层、手写签名板、流程图窄屏折叠。
- 全站走审批流程的单据统一为「保存草稿 / 提交审批」双按钮。

---

## [0.4.0] - 2026-11-21

### Added

- B1 基础设施：全站布局与宽度体系（`.bs-page` 骨架 + 布局令牌）、导航分区重构（8 个业务分区 + 底部系统管理）、需求模块骨架、统一消息中心。
- B2 客户自助体系：客户自助账号（注册 → 审核 → 启用）、客户方人员备案、基于已审批合同的在线任务委托（门户下单 + 内部受理台）。
- B3 访客与安全：访客登记审批、区域分级、凭证通行、签离、只追加的合规审计。
- B4 资产与库存：仓库 / 库位 / 物料 / 采购订单 / 到货验收 / 库存流水 / 盘点 / 样件台账，资产财务（固定资产 / 折旧 / 处置 / 工具领用），BOM 物料清单与呆滞预警。

### Changed

- 侧边导航改为分区手风琴 + 折叠态图标轨浮层，展开状态本地记忆。
- 列表页统一检索、状态页签计数、表格弹性列与操作列图标化。

---

## [0.3.0] - 2026-11-13

### Added

- AI 中心：统一网关（功能开关 / 配额 / 脱敏 / 用量日志 / 重试）、用量与成本看板、模型单价、提示词注册表、知识库、自然语言问数（白名单意图，禁止自由 SQL）、每日摘要、全局助手。
- 全站 AI 辅助：合同识别、报告全文辅助、工时与 OA 智能预填、流程路由建议与异常催办、采购价格参考、招投标评标辅助、拍照进度 OCR —— 一律返回草稿，人工确认后才落库。
- 销售 AI 报价：报价模板可视化设计、AI 三级回退、审批发送、打印转合同。
- 人事工时填报与三维度统计。

### Changed

- Element Plus 按需引入 + 图标注册表 + 图表主题令牌，前端包体瘦身。
- 全站动效规范（令牌化时长与缓动 + 减少动效偏好开关）与可访问性专项（键盘可达、触控尺寸档）。

---

## [0.2.0] - 2026-10-27

### Added

- 采购管理一期：往来单位统一、采购申请、采购合同会签、样品出入库全流程。
- 采购管理二期：招投标全流程与独立认证的合作方门户。
- 合作方账号体系与门户内外打通，合作方登录并入主登录页。
- 登录图形随机码、用户级 MFA（短信 / 邮件）、消息通道设置（企微 / 邮件 / 短信）。

### Changed

- 移动端自适应：汉堡导航、可定制底部 Dock、响应式弹层表单；登录页全屏品牌化重设计。

---

## [0.1.0] - 2026-10-09

### Added

- M0 基座：FastAPI + SQLAlchemy 2（同步）+ MySQL + Redis，响应信封、权限点、审计与统一列表检索协议。
- 自研可配置审批引擎（节点 / 签署模式 / 审批人类型 / 加签转办）与事件总线。
- CRM 往来单位、合同管理、任务管理三大业务域全量模块。
- Vue 3 + TypeScript 全量前端（页签工作区、双主题、双语）。
- CI 工作流与全栈 Docker 部署（前端 / 后端 / MySQL / Redis / nginx）。
