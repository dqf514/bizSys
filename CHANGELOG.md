# 变更日志

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本 2.0.0](https://semver.org/lang/zh-CN/)。

分类含义：`Added` 新增 · `Changed` 变更 · `Deprecated` 废弃 · `Removed` 移除 · `Fixed` 修复 · `Security` 安全。

**每次功能性变动都要在本文件顶部追加一条版本条目**（与代码同一次提交），分类按上表选择；系统内的「系统管理 → 变更日志」页面（`/admin/changelog`）直接渲染本文件。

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
