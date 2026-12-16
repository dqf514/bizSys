# bizSys 全量模拟操作审计报告

> 日期：2026-12-15 · 方式：HTTP 黑盒模拟（API 级）· 环境：本地 dev（后端 :8010，MySQL :3307，Redis :6379）
> 原则：只挑刺、不修改。所有测试数据带 SIM/sim 前缀，未触碰既有业务数据。

---

## 一、测试概况

| 项目 | 数量 |
| --- | --- |
| OpenAPI 端点总数 | 1080（GET 674） |
| GET 全量扫描 | 674 个端点，**0 个 5xx** |
| 模拟脚本 | 20+ 个（A~Q 系列） |
| 覆盖域 | auth/admin/CRM/合同/任务/审批引擎/财务/HR/采购/资产(含计量)/生产/项目全生命周期/MES/质量/EHS/数模/访客(内部+公开)/反馈/知识库/安全/模型中心/工作台/API Key/门户/邮箱登录 |
| 多角色 | admin / manager1 / leader1 / security1 / tech1 / qa1 / hr1 / 门户伙伴 |

**跑通的全链路闭环**（数字均核对一致）：

- 合同→两级审批→任务立项（直通发号）→工时填报审批→任务完成→结算（合同余额推导 50000 ✓）→客户确认→开票审批→回款复核→营收看板（contractAmount/settled/received 全对账 ✓）
- 项目：立项审批→报价（服务端合计 45500 ✓ + SOD）→工艺模板套用（12 行 WBS）→接收/进度/提交/回退→评审意见闭环→成本归集→发运签收→**结项三道门禁**→审批→项目 closed
- 采购：申请→审批→合同→会签（and 模式双人）→入库单→**确认写存货台账**（qtyOnHand 10 ✓）→超库存拦截 95005 ✓→重复确认拦截 ✓
- HR：岗位→员工→入职事务→人事主管+总经理审批→**生效自动建账号**→档案回填 userId ✓
- 访客：内部建单→提交→被访人+安保审批→凭证下发→签到时间窗拦截→门岗看板；公开免登录 apply→my→qr(未批 98006/已批 SVG)→lookup 防枚举→cancel 撤审批待办 ✓
- 反馈 CI 闭环：create→read→triage→fix→resolved→confirm→closed→reopen→vote，开发者不能直接 close（66002）✓
- 安全：巡检→提交自动生隐患→双整改→验证→关闭→巡检 close 门禁 ✓
- 邮箱验证码登录：白名单外拦截 20017 ✓、自动注册 pendingActivation ✓
- 门户：注册→待审核拦截 96004→审核→登录→**双向令牌隔离 401** ✓
- API Key：创建→调用→越权拦截→轮换（旧 Key 失效 20021）→删除 ✓
- 幂等：设备预警扫描（二次 skipped）、扫码盘点重复扫、qc 扫描 ✓

---

## 二、缺陷清单（按严重度）

### 🔴 H1. 部门编码重复 → HTTP 500（未处理异常）

- **现象**：`POST /admin/depts` 传已存在的 `code` → HTTP 500 `{"code":10005,"message":"系统错误"}`
- **证据**：后端日志完整 traceback —— `IntegrityError: (1062, "Duplicate entry 'SIMDEPT…' for key 'sys_dept.code'")`
- **定位**：`backend/app/modules/admin/router.py::create_dept`（L1219）直接 `Dept(**data)` + `flush()`，**无重复预检**；`models.py::Dept.code` 是 `unique=True` 且**不含 deleted**
- **对比**：角色（"角色编码已存在"）、字典类型、用户名都有预检并返回业务码 —— 唯独部门没有
- **连带**：软删部门后同 code 重建也 500（唯一键占用含软删行）
- **建议**：加预检返回业务码；唯一键口径与全仓「含 deleted」惯例对齐（或明确部门 code 永久占用的产品口径）

### 🔴 H2. 已结项项目的 WBS 仍可增删改流转（结项完整性断点）

- **现象**：项目 `closed`（结项审批通过）后，`POST /project/projects/1/tasks` 仍返回 0 ok，成功加 WBS 行
- **定位**：只读守卫（P1-3）只在 `router.py::update_project`（L378）；`wbs_router.py` 的 create/accept/progress/submit/rollback/apply-template/delete **均不检查项目状态**
- **影响**：结项=审计证据点，之后还能改 WBS → 门禁口径自相矛盾（gates 会显示 wbs_done=False 但项目已 closed），证据链可被事后篡改
- **建议**：wbs_router 所有写端点统一校验 `project.status != "closed"`

### 🔴 H3. 项目创建接受任意 customerName/managerName（ID-名称可不一致）

- **现象**：`customerId=1` + `customerName="完全伪造的公司名"` → 原样入库（已验证）
- **定位**：`router.py::create_project`（L244-252）名称列直接取请求体，不按 ID 派生/校验
- **对比**：任务创建会从合同派生 contractNo/customerName；0.31.0 员工主数据原则明确「派生列不接受客户端原样落库」
- **影响**：列表/报表/导出显示的名称可与 ID 指向不一致 → 数据可信度问题；`/project/center/board` 同样回显空/伪造名
- **建议**：名称列由 ID 派生（或至少一致性校验），参照 task 的做法

### 🟠 H4. WBS 工时双写陷阱（编辑路径与提交路径割裂）

- **现象**：`PUT /project/project-tasks/{tid}` 可编辑 `actualManHours`；但 `POST /submit` **只认请求体里的 manHours**（缺省 0 → 99125 拦截），且提交时把体内工时**累加**到行上（`wbs_flow.py` L210-211 `row.actual_man_hours += man_hours`）
- **影响**：① 用户先经行编辑填了工时、提交时不填 → 被「必须填报工时」拦（体验断点）；② 填了再提交同样数值 → **双重累计**
- **建议**：提交时优先采用行上已存工时，或明确「编辑=建议值、提交=实际值」的单一口径并在 UI 说明

### 🟠 M1. 创建类端点返回 `data:null`（拿不到新 id）

- **现象**：`POST /admin/depts`、`POST /admin/dict/types` 成功但 `data:null`（`create_dept` 直接 `return None`）
- **对比**：customer/contract/user/task/settlement 等都回传完整对象
- **建议**：统一回传创建结果（至少 id）

### 🟠 M2. 安全隐患验证 `pass` 字段缺省静默按「不通过」处理

- **现象**：`POST /safety/hazards/{id}/verify` 的 `pass` 缺省 `False`（`schemas.py` L110）；漏传时隐患被打回 rectifying，**无任何报错提示**（已验证）
- **建议**：`pass` 改必填（或 None 时 422），避免「想通过却成了不通过」的静默误操作

### 🟠 M3. 结算注册表 `submit_from` 与实现不一致

- **现象**：registry 声明 `submit_from=("pending","rejected")`，但 `/settlements/{sid}/submit` 实现只允许 `rejected`（创建即自动发起流程）
- **影响**：`/approval/flow-capabilities` 把 pending 口径下发给前端 → 前端若据此显示「提交审批」按钮，点击必报错「状态 pending 不允许重新提交」
- **备注**：代码注释已解释缘由，但 capabilities API 的元数据仍会误导前端

### 🟠 M4. 响应信封 / 命名多套口径并存

| 不一致点 | 详情 |
| --- | --- |
| 裸 list 无分页信封 | `/admin/number-rules`、`/approval/definitions`、`/admin/depts` 直接返回数组（其余列表是 `{items,total,page,size}`） |
| HTTP 状态语义 | `/admin/api-keys/*` 业务错误用 **HTTP 404** + 信封；其余域统一 HTTP 200 + 业务码 |
| JSON body 命名 | 台账九件套端点收 **snake_case**（`project_id`），其余 API 收 camelCase（`projectId`）—— 前端 LedgerPage 靠 meta 驱动才没踩坑，集成方易踩 |
| 登录响应 | `access_token`/`refresh_token` snake_case，与全站 camelCase 出参不一致 |

### 🟡 M5. 误导性错误文案

- 结算单**已确认**后再次 confirm → 报「请先发送客户确认」（实际是已确认，应提示「已确认，无需重复操作」）
- 隐患状态命名反直觉：`verified`=**待验证**、`rectifying`=整改中，且需**整改两次**才到待验证 —— 状态机本身正确，但命名极易让开发/运营误读

### 🟡 M6. 或签作废机制在种子流程中不可达（验证盲区）

- 全部种子流程中**没有多用户或签节点**（采购会签是 `signMode=and`）；引擎的 `_cancel_other_or_sign_tasks` 作废路径在正常业务操作下触发不到
- 注：审计过程中一度疑似「或签作废失效」，经核为 and 签节点双人审批的**正确行为**（已排除误报）；但这也暴露该核心路径长期无真实场景覆盖
- **建议**：补一个多用户或签种子流程或测试用例

---

## 三、最佳实践不符 / 体验问题（LOW）

1. **种子无默认仓库**：新系统装完无法直接建出入库单（95001 仅已通过采购合同可登记 + 无仓库可选），上手摩擦；建议种子给一个默认仓库或首跑引导
2. **已批准的访客单不能自助取消**（98001）：访客行程有变只能联系被访人；建议允许批准后取消（通知被访人+撤凭证）或 UI 给出明确替代通道
3. **公开预约限流对共享出口 IP 偏紧**（5 次/600s/IP）：企业 NAT 出口多真实用户共用一个 IP 易误伤；限流行为本身正确，建议评估账号维度的权重
4. **供应商账号审核双端点形状不一**：`/crm/accounts/{aid}/review`（`action` 字段）vs `/procurement/partners/{pid}/review`（`approve` 布尔）；对 supplier 账号调前者报「客户自助账号不存在」——提示清晰但集成易错
5. **公开访客 cancel 的 API 形状**：token 走查询参数、remark 走 body（其余公开端点 token 也在 query，但 cancel 的 body 只有 remark，容易传错位置）
6. **XSS 串原样入库**（`<script>alert(1)</script>` 作为客户名成功创建）：Vue 默认转义、DB 参数化查询都安全，但**导出/打印/第三方集成**场景需自行转义；建议入库时做无害化或至少文档提示
7. **未知路由返回裸 FastAPI 404**（`{"detail":"Not Found"}` 无信封）：与全站业务错误信封不一致（影响小）

---

## 四、值得肯定的设计（模拟中验证为正确行为）

- **674 个 GET 端点零 5xx**；所有「资源不存在」都返回明确业务码
- **状态机守卫严密**：任务未完结不能结算、结算未开票不能回款、审批中人事事务不能生效、盘点中不能重复开始、签到超时间窗拦截、结项三门禁、评审未闭环不能关闭……全部正确拦截且错误码语义准确
- **校验层完整**：负数/零额拦截、枚举 pattern、分页上限 200、日期倒挂拦截、**未知字段直接拒**（fieldspec）、必填缺失一次性汇总
- **权限执行一致**：manager1/leader1/security1 对管理端点全部正确拒绝（20002/80003）；API Key 权限隔离生效；反馈私密单越权 66003
- **令牌双向隔离**：内部 token→门户 401、门户 token→内部 401（含业务端点）
- **防枚举与出参白名单**：访客 lookup 单号+手机号不符统一 98015；公开 my 出参证件号掩码、无内部 id/审批人/凭证码
- **幂等与留痕**：设备预警扫描、扫码盘点、qc 扫描均幂等；审计链校验、组织变更轨迹、结算调整留痕完整
- **限流真实生效**（20015/429），Redis 故障 fail-open 口径明确

---

## 五、未覆盖范围（本次审计的局限）

- 前端 UI 交互（LogicFlow 画布、拖拽、移动端）—— 仅 API 级
- 招投标（tender）全流程、报告签章/用章链、样品台账三账合并、BOM 多级展开（创建入参格式未对上，未深测）
- 并发/压力场景（乐观锁冲突、或签并发取消）
- AI 能力（出网调用未测）
- 或签多人作废路径（见 M6，种子不可达）

---

## 六、测试残留数据（dev 库 bizsys）

模拟在 dev 库创建了大量带标识的测试数据，**未修改/删除任何既有数据**：

- 用户：`simusim*`、`simemp*`（入职生效自动建）、`simplat*`（门户，pending→enabled）
- 业务单据：客户/合同/任务/结算/回款/采购/项目/评审/发运/结项/反馈/访客/知识库文档/隐患等，名称多含 `sim`+时间戳
- 台账：各域 ledger 各 1-2 行（`台账sim*`）
- 期间清理过一次 Redis 限流桶（`rl:visit_*`，测试环境操作）
- ⚠️ 「一键清空」工具会连种子一起清，如需清理应**定向删除** SIM 前缀数据（可另行执行）

---

## 七、修复优先级建议

| 优先级 | 项 | 理由 |
| --- | --- | --- |
| P0 | H1 部门 500 | 用户可见崩溃 + 与全仓惯例不一致，修复成本极低（加预检） |
| P0 | H2 结项后 WBS 可改 | 破坏审计证据完整性（合规基线 C1 相关） |
| P1 | H3 项目名/ID 不一致 | 数据可信度；参照 task 派生口径修复 |
| P1 | H4 工时双写 | 双重累计=成本数据失真 |
| P2 | M1/M2/M3 | 体验与元数据一致性 |
| P2 | M4 信封口径 | 统一规范（可随版本渐进） |
| P3 | M5/M6 + LOW 各项 | 文案/命名/种子/盲区补齐 |

---

## 八、整改复测记录（0.57.4，2026-12-16）

> 修复提交 `9fa7b41 fix(system): 外部审计报告缺陷核实修复（0.57.4）`。
> 复测方式：重启后端加载新代码 → 逐项 API 实测 + 运行回归测试。

### 实测结果：22/22 通过

| 项 | 复测结果 |
| --- | --- |
| H1 部门编码重复 | ✅ 返回 `30018 部门编码已存在`（HTTP 200），不再 500；历史占用编码同样拦截 |
| H2 结项只读 | ✅ 加行/录进度/套模板/改建议工时/删行 全部返回 `99101 项目已结项，只读` |
| H3 项目名派生 | ✅ `customerId=1` + 伪造名称 → 存的是主数据名称（`模拟客户sim12152244`）；更新同样派生 |
| H4 工时口径 | ✅ `ProjectTaskIn` 无 `actualManHours` 字段，PUT 不可写；提交弹窗预填建议工时（前端） |
| M1 创建回传对象 | ✅ 部门/字典类型/字典项创建均返回完整对象（含 id） |
| M2 verify pass 必填 | ✅ 漏传 → `422 pass: Field required`，不再静默按不通过处理 |
| M3 结算 submitFrom | ✅ flow-capabilities 下发 `["rejected"]`，与实现一致 |
| M4 信封统一 | ✅ API Key 不存在 → HTTP 200 + `30017`；未知路由/方法 → 信封 404（`10002`） |
| M5 重复确认文案 | ✅ 新建结算单实测：重复确认 → `80001 客户已确认，无需重复操作` |
| L1 默认仓库 | ✅ 种子幂等补种后 `WH01 默认仓库` 存在 |
| 回归抽查 | ✅ CRM 列表 / 审批待办 / 部门列表均正常 |

### 回归测试：90/90 通过

- `test_audit_fixes.py`（新增 195 行）6/6 ✅
- `test_finance_flow.py` 7/7 ✅（本次有改动）
- 项目域 `test_project_core / test_project_center / test_wbs_flow / test_wbs_feedback` 23/23 ✅
- `test_admin_soft_delete / test_b8_safety_http` 26/26 ✅
- `test_approval_engine / test_approval_workflow / test_approval_condition` 28/28 ✅

### 复测中的两点说明（非缺陷）

1. **已确认后不能再直接标「有异议」**：需先 `send-confirm` 重置为 pending —— 与文档「可重复发送/有异议后重发」口径一致，属刻意设计。
2. **部门无 DELETE 端点**（405）：复测时测试部门无法经 API 删除，遗留 1 条「验部门A*」在 dev 库（无害；部门删除本就未开放，与此前审计观察一致）。

### 本次未纳入修复的遗留项（均为 P3/信息级，属合理取舍）

- M4 剩余：裸 list 端点（number-rules / approval/definitions / depts）、台账 snake_case body、登录响应 snake_case
- M5 剩余：隐患状态命名（`verified`=待验证）反直觉
- M6：或签多用户种子流程仍不可达（建议补种子或单测覆盖 `_cancel_other_or_sign_tasks`）
- LOW 各项：已批准访客单自助取消、公开预约限流对共享 IP 偏紧、XSS 串入库提示、供应商审核双端点形状、cancel API 形状