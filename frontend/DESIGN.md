# bizSys 设计系统（DESIGN.md）

> 本文件记录 bizSys 前端的视觉系统决策。产品真相见仓库根 `CLAUDE.md` / `docs/AGENTS.md`。
> 令牌源文件：`src/styles/tokens/*.tokens.json` → `pnpm token:build` 生成 `tokens.css` + `element-vars.css`（**生成物，禁止手改**）。

## 设计方向（0.63.0 起）

**参照 SAP Fiori 的专业 ERP 设计语言**，在既有 `--bs-*` 令牌体系与 Element Plus 底座上重调视觉，
让全站读起来像「专业 ERP」而非「通用后台模板」。用户决策（2026-12-19）：SAP Fiori 风 + 高密度 ERP 档 + 直接分期全站改。

### 核心原则

1. **信息密度优先**：ERP 用户长时间凝视表格。默认档位即高密度（表头/行高/内距收紧），一屏容纳更多数据。
2. **中性灰为底、单一主色**：冷调中性灰（app/surface/inset/border/fill 一套 Quartz 式灰阶），主色只用一个 SAP Horizon 蓝；语义色**只标状态**，不做装饰。
3. **精准细边框、克制投影**：Fiori 是「平而精」的——1px 细边框分区，投影仅用于真正浮起的层（弹窗/抽屉/悬浮卡）。
4. **表格是签名表面**：发丝线行分隔（非斑马纹）、表头微底 + 中粗、行悬停高亮、**数字用等宽数字（tabular-nums）对齐**。
5. **键盘与效率**：命令面板（Ctrl/Cmd+K）、侧栏搜索、状态页签、列个性化——ERP 用户靠键盘与筛选完成任务。
6. **动效克制**：只用令牌时长/缓动，退场快于入场，`prefers-reduced-motion` 全局关闭非必要动画。

### 调色板（SAP Fiori Horizon 参照）

| 角色 | 取值 | 说明 |
| --- | --- | --- |
| 主色 primary | `#0a6ed1` | SAP Horizon 蓝 |
| 主色 hover / active | `#0854a0` / `#064580` | 加深 |
| 主色 soft | `#edf4fb` | 选中/信息底 |
| 正文 fg.default | `#32363a` | Fiori 文本色 |
| 次级 / 弱 fg | `#555b61` / `#6a6d71` | 均 ≥4.5:1 |
| 应用底 bg.app | `#f4f5f6` | 冷调浅灰 |
| 表面 bg.surface | `#ffffff` | |
| 内凹 bg.inset | `#edeff1` | 只读区/ wells |
| 边框 default / strong / subtle | `#d8dce1` / `#c2c8d0` / `#e8eaee` | 1px 细边框 |
| 语义 success（positive） | `#107e3e` | soft `#eaf5ee` |
| 语义 warning（critical） | `#e9730c` | soft `#fdf3e7` |
| 语义 danger（negative） | `#bb0000` | soft `#fbecec` |
| 语义 info（informational） | `#0a6ed1` | soft `#edf4fb` |

> 深色主题（`default-dark`）与品牌主题（`brand-smvic`，SMVIC 青 `#0e7490`）保持各自调色板，
> 后续批次再对齐 Fiori 深色。品牌主题是**品牌承诺**，不随默认主题改动。

### 密度（ERP 档）

- `comfortable`（默认）：表头/行高 34px、控件 30px、字号 14px、内距 5/10px —— ERP 标准密度。
- `compact`：表头/行高 30px、控件 28px、字号 13px、内距 3/8px —— ERP 高密度。
- 组件一律消费**活动变量** `--bs-density-*`（无后缀），由 `:root`（comfortable）与 `html[data-density="compact"]` 切换。

### 圆角 / 投影

- 圆角收紧（更「精密」）：sm 3px / md 4px / lg 8px；胶囊仅用于小控件。
- 投影克制：elevation1/2 用于卡片与表头浮起，elevation3/4 仅用于弹层/抽屉/悬浮。

### 排版（字号刻度，0.70.0 起全令牌化）

- 字号刻度令牌：`xs 12 / sm 13 / md 14 / lg 16 / xl 20 / xxl 24`（`--bs-typography-font-size-*`）。
- **刻度内的字号一律走令牌**（0.70.0 全站清扫 30 处硬编码）；移动端 `mobile.css` 只把 `sm`
  抬到 14px（触控可读下限）——硬编码 px 会绕过这条下限，令牌化后自动生效。
- **刻意保留裸 px 的三类**：微标（10/11px 徽标计数，低于 xs 下限）、展示数字
  （18–64px 的 hero/统计大数字）、白名单页（登录品牌区 / QuotationPrint 打印样式）。

## 对象页范式（Object Page，0.64.0 起）

业务对象详情页统一用 `src/components/common/ObjectPageHeader.vue`：

- **行 1**：返回按钮 + 标题（`xl` 字号）+ 状态标签（左）/ 操作区（右）。
- **行 2（可选 `meta` 插槽）**：关键事实 chips（编号 / 客户 / 日期 / 金额…），
  标签灰 + 值默认色加粗、等宽数字——「这是什么对象、什么状态、关键数值」一屏可读。
- 与列表页轻页头 `.bs-page-header`（`PageHeader`）区分；对象页头视觉更重。
- **不改滚动模型**：对象页头非 sticky，详情页仍是 `.bs-page--scroll` 自滚。
- meta chips 用 `.obj-meta-item / .obj-meta-label / .obj-meta-value` 类名（样式由
  ObjectPageHeader 的 `:deep()` 提供，页面直接写类名即可）。

已落地：`ContractDetail`（合同号/客户/起止日期 meta）、`TaskDetail`（任务编号/客户 meta）、
`FeedbackDetail`（标题/状态/单号/提交人 meta，卡片去重）、`QuoteDetail`（项目名/状态/版本/总额 meta）、
`ReviewDetail`（轮次/版本/日期/结论 meta）、`ClosureDetail`（结项日期/最终版本/归档人 meta）。
对象页头带可选 `status` 插槽（0.69.0）：状态色口径自定义的页面（feedback/review/closure）
自行渲染，不传则回落 StatusTag。其余详情页按此范式渐进迁移。

## 列表查看统一范式（List View，0.73.0 起为全站强制）

> 来源：2026-12-19 用户决策 —— 「往来单位」的右侧抽屉 + 关联 Tab 是全站数据列表
> view 的**统一形式**；后续功能不得再失去这一设计原则。**新增功能的基本要求。**

数据清单页（列表 → 条目查看）一律遵循三条：

1. **首列即入口**：第一列（标题 / 编号 / 名称）渲染为链接（`el-button link type="primary"`
   或 `el-link`），点击 = 打开查看。LedgerPage 用 `doc-no-prop`，页面级用列具名槽。
   查看之外才轮到行内 ActionBar（编辑 / 删除等）。
2. **右侧抽屉 = 统一 view 形式**：`el-drawer`（默认 rtl 从右侧弹出）+ 尺寸只引用
   `--bs-layout-drawer-*` 令牌（常用 lg）。**不用居中 `el-dialog` 做条目查看** ——
   弹窗只留给「轻量确认 / 小表单」（如导入、重置密码、审批意见）。
   参照实现：`src/modules/crm/components/CustomerDetailDrawer.vue`。
3. **抽屉内陈列关联内容 Tab**：本数据的所有相关记录按 Tab 陈列（往来单位 =
   采购 / 合同 / 任务 / 结算 / 联系人 / 附件 / 门户账号），Tab 标签带计数徽标、
   按 Tab 懒加载（`loadedTabs` 去重）、权限相关的 Tab 无权限不渲染；
   抽屉底部 `#footer` 放 `DangerZone`（删除三步：先预演影响再确认）。

**例外（允许保留全页详情）**：对象本身有复杂编排页（合同 / 任务 / 反馈 / 项目结项等，
用 `ObjectPageHeader` 范式）时，列表首列跳详情路由即可 —— 但「首列即入口」不变，
且该对象若同时有抽屉形态（如结算单嵌在往来单位抽屉里），两种形态必须同源组件。

**现状（0.77.0 审计 + 改造后）**：往来单位（7 Tab）/ 报价 / 设备（3 Tab）/ 结算单（5 Tab）/
报告（2 Tab）/ **采购申请（4 Tab）/ 采购合同（4 Tab）/ 出入库（2 Tab）/ 到货验收（2 Tab）/
样车样件（3 Tab：借出记录 + 流转轨迹）** = 抽屉 + 关联 Tab（达标）；
**访客登记 = 0.79.0 已达标**（详情端点补齐 NDA/凭证/通行记录/预警四组 + 抽屉 7 Tab 陈列：
基本信息/审批记录/样品交接/NDA/通行凭证/通行记录/预警；凭证载荷 `code` 不出参）；
**LedgerPage 34 个台账页 = 0.73.0 起居中弹窗改右侧抽屉**；关联记录走 0.78.0 通用机制
（`GET /modelcenter/related` + 各域 resolver 登记），已登记 16 类（数模版本链/刀路/扫描、
工单/变更/检验关联任务、CAPA↔NCR 双向、保养工单/能耗→设备、转台↔平台双向、
计量器具五组关联、计划/证书→器具、CRM 批次→领用、刀路/扫描→所属数模），其余台账页按域分批登记 resolver；
**计量 5 个自定义页（器具/计划/证书/CRM/检测）= 0.82.0 起首列可点**，经共享
`RowDetailDrawer`（基本信息按列定义生成 + 关联区走通用端点）查看；
开票申请 / 到账信息 = 0.75.0 已补详情端点 + 抽屉（基本信息 + 关联结算单 Tab）。

## 分期路线

- **Phase 1（0.63.0，完成）**：令牌重调（浅色默认）+ 密度 + 表格/列表核心表面。
- **Phase 2（0.64.0，完成）**：对象页头范式（ObjectPageHeader + 旗舰页落地）；外壳经审计已
  成熟（分区手风琴/搜索/收藏轨/命令面板均令牌驱动），仅做必要微调。
- **Phase 3（0.65.0，完成）**：深色主题对齐 Fiori 深色、空/加载状态精修；可访问性复查
  （focus-visible 焦点环已齐备、语义色对比度 ≥4.5:1，无需新增）。
- **Phase 4（0.66.0，完成）**：全局 EP 表面 Fiori 化（ep-fiori.css）。
- **Phase 5（0.67.0，完成）**：嵌套/详情裸表格调色统一。
- **Phase 6（0.68.0，完成）**：工作台首屏精修 + 全站收官验证（detect 零发现）。
- **Phase 7（0.69.0，完成）**：对象页范式扩展（反馈/报价/评审/结项详情 + status 插槽）。
- **Phase 8（0.70.0，完成）**：共享表面终审（LedgerPage / TransitionBar / ApprovalActionbar /
  StatusTabs 均令牌驱动，无需改动）+ 排版字号全令牌化清扫。

## 不变量（CI 守门，勿破）

- 界面文案一律 `t('domain.key')`，中英键集一致（`scan:literal:strict` + `i18n:check`）。
- 颜色一律 `var(--bs-*)`，禁止裸 hex（`scan:colors`，白名单除外）。
- 动效时长/缓动只引用令牌；退场快于入场；`prefers-reduced-motion` 关闭非必要动画。
- 页面骨架用 `.bs-page` 家族；抽屉/弹窗宽度只引用 9 个布局令牌。
- `tokens.css` / `element-vars.css` 是生成物，改令牌改 JSON 源再 `pnpm token:build`。
