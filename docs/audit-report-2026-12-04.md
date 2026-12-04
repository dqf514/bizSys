# bizSys 全量代码审计报告

**审计日期**：2026-12-04
**审计范围**：`backend/`（6.3 万行 Python，24 个业务域，50 个 Alembic 迁移）、`frontend/`（8.6 万行 Vue/TS）、`deploy/`、`.github/`、`docs/`
**审计方式**：7 路并行深度审计（鉴权与越权 / 数据安全与合规 / 核心基建与审批引擎 / 业务域实现 / 性能与数据库 / 前端 / 工程化与部署），全部结论逐条读源码确认；本报告标注 ✅ 的条目已由主审二次回读验证，标注 ⚠️ 的条目需在真实环境复现或需生产数据佐证。

---

## 一、总体评价

这是一套**工程纪律相当好、但业务正确性与安全边界存在系统性欠账**的代码库。

**做得好的地方**（已核查确认，不是客套）：

- 分层约定基本被遵守：42 个 `APIRouter` 全部显式挂 `EnvelopeRoute`；432 个变异端点**无一漏 `db.commit()`**，无一单请求双 commit；无 router 互相 import、无循环依赖；`app/core`/`app/common` 依赖方向仅 2 处轻微反向。
- 事务与并发意识是有的：`SessionLocal(autoflush=False)` 的坑在关键路径都有显式 `flush` + 注释；`numbering.py` 用 `begin_nested()` 包并发取号；审批 `submit_flow` 用 `with_for_update()`。
- SQL 注入面基本干净：全仓 `text()` 仅 2 处常量（`SELECT NOW(3)` / `SELECT 1`）；`filters.py` 的 `sort`/`filters[]`/`range[]` 全走白名单 + 绑定参数；公式求值用 `ast.parse` + 节点白名单 + `__builtins__={}`，无法逃逸；无 `pickle`/`yaml.load`/`eval`；`mysqldump`/`soffice` 均列表参数无 shell。
- 迁移链健康：50 个 revision 单根单 head、线性无分叉，`down_revision` 全部正确，`env.py` 导入 23 个模型模块零遗漏，无空 `downgrade()`，无危险 upgrade 操作（`drop_table`/`drop_column` 全在 downgrade 内）。
- 种子与权限体系自洽：`MENU_TREE` 362 节点、342 个权限码**零重复**；324 个 `require_perm` 权限码**全部**在 `MENU_TREE` 登记；`HIDDEN_MENUS`/`REMOVED_MENUS` 逻辑正确；种子按 `name` 匹配幂等。
- 门户/内部令牌**双向隔离真实有效**（`aud` + `typ` + jti 吊销清单，29 个门户端点无一漏挂）。
- 生产加固到位：`ENV=prod` 下 `/docs`、`/openapi.json` 关闭，CORS 白名单无 `*`，`JWT_SECRET` 强制 ≥32 字节且拒默认值。
- 无密钥/敏感文件入库：含真实人员数据的企微 HTML 与合规 docx **从未被任何 commit 提交过**，`.gitignore` 有效；tracked 文件密钥扫描无真实密钥。

**系统性欠账集中在三处**：

1. **"合规控制点"是声明式的，不是强制性的。** B9 的 C1/C2/C3 三条控制点在代码里都有实现，但每一处都存在一条绕过路径（SoD 去重、审计台账共用 session、`_PURGE_TABLES` 含证据表、锚点从不自动写、自动化面板可写安全配置）。`docs/compliance-baseline.md` 有 5 处与代码不符的夸大表述。
2. **乐观锁与并发控制只做了一半。** `BaseModel.version` 全仓**零处**配 `version_id_col`，25 处 schema 的 `version` 校验是"客户端不传即关闭"；审批引擎锁 task 不锁 instance；`apply_result` 无行锁；前端合同/任务编辑页不回传 `version`。结果是并发下静默丢失更新。
3. **业务规则的"最后一道校验"普遍缺失。** 库存可改负、验收可无限超收、盘点账面数取自请求体、回款无累计上限、排程物料可超额占用、折旧基数算错。CLAUDE.md 里写下的口径（"物料缺量才 conflict"、"直线法 = (原值-残值)/使用月数"）与实现相反。

**风险分布**：严重 15 条、高 32 条、中 60+ 条、低 30+ 条。其中**任意文件读取**与**审批实例详情对全员可读**两条可由最低权限的普通员工（`biz_user`）直接利用，应在 48 小时内修复。

---

## 二、P0 — 立即修复（严重）

### P0-1 ✅ 任意文件读取（远程，低权限可利用）

- **位置**：`backend/app/modules/task/router.py:1021`（读）+ `task/service.py:366`（写）+ `task/schemas.py:133`（无校验）
- **问题**：`add_progress` 把 `body.image_path` 未经任何校验直接落库（`Field("", max_length=255)`，无 pattern）；`progress_image` 用 `Path(settings.upload_dir) / row.image_path` 直出 `FileResponse`，**无 `is_relative_to` 校验**。`router.py:1010` 的 docstring 声称"避免路径遍历"，与代码完全相反。
- **利用**：持 `task:edit`（`biz_user` 默认持有）POST `{"imagePath":"../../../../etc/passwd"}`，再 GET `/task/progress-images/{id}`（`task:list`）即读任意文件。`upload_dir` 默认 `./uploads`，容器内为 `/app/uploads` → `../../etc/passwd` 解析为 `/etc/passwd`。可进一步读取 `.env`（含 `JWT_SECRET`）与 `backend/data/audit-anchor/`。
- **修复**：落库前 `dest.resolve().is_relative_to(Path(settings.upload_dir).resolve())`；或 schema 加 `pattern=r"^task_progress/[0-9a-f]{32}\.\w+$"`。**两处都做**（写入白名单 + 读取兜底）。

### P0-2 ✅ 审批实例详情对全员可读（IDOR，泄露财务与人事数据）

- **位置**：`backend/app/modules/approval/service.py:380` + `approval/router.py:131-144` + `seeds/init_data.py:1831`
- **问题**：`can_access_instance` 第一行 `if SUPER_ROLE in ... or "approval:view" in user.perm_codes or inst.initiator_id == user.id: return True`。而 `approval:view` 由**默认角色 `biz_user`（业务人员）**持有。同文件 `list_tasks:123` 严格按 `assignee_id == user.id` 过滤——典型的"列表过滤、详情不过滤"。
- **后果**：`GET /approval/instances/{id}` 返回 `form_snapshot` + `variables` + 全量时间线（含审批意见与签名）。任意员工遍历 id 即可读到付款单银行账号（`finance/router.py:822 payerAccount`）、定标各投标人报价、人事事务与合同金额。
- **修复**：删除 `approval:view` 分支，只认发起人 / 待办人 / 抄送人 / 超管；跨实例查看另设 `approval:view:all` 权限码并在 `MENU_TREE` 登记。

### P0-3 ⚠️ 审计写失败台账与业务共用 session，且可被客户端主动触发

- **位置**：`backend/app/common/audit.py:235-248`（`_note_failure`）、`audit.py:144-153`（`_lock_head` NOWAIT）、`main.py:51`（`X-Trace-Id`）
- **问题**：链头用 `with_for_update(nowait=True)`，并发抢锁**立即抛错**（这是常态而非异常）。异常被 `record():292` 捕获后调 `_note_failure`，而 `_note_failure` 在**同一个已被毒化的 session** 上 `db.add` + `db.flush()` → 抛 `PendingRollbackError` → 被 `:247` 的 `except Exception` 吞掉 → `record()` 正常返回 → router 的 `db.commit()` 抛 `PendingRollbackError` → **500 + 业务数据丢失 + 合规台账为空**。这直接违反 `audit.py:271` 自己的文档承诺"失败只记 `sys_audit_failure`，不阻断业务"。
- **放大器**：`main.py:51` 无条件采信客户端 `X-Trace-Id`（无长度/格式校验），直接落 `sys_audit_log.trace_id VARCHAR(32)`。传 >32 字符在 MySQL 严格模式下 flush 抛 DataError → **任意客户端可主动触发上述 500 + 审计缺口**，同时还能伪造审计链 trace id。
- **连带**：`sys_audit_chain_head.write_failures` **全仓无任何递增代码**（仅 `audit.py:422` 读），链校验恒报 `writeFailures: 0`；`sys_audit_failure` **没有任何查询端点**——审计缺口在系统里完全不可见。
- **修复**：① `_note_failure` 改用独立 `SessionLocal()`（照 `services/ai.py:234` 的写法）；② `main.py` 只信服务端 `uuid4()`，或白名单 `^[0-9a-f]{16,32}$`；③ 补 `_note_failure` 对 `write_failures` 的递增 + 新增 `GET /admin/audit-failures`。
- **待复现**：SQLAlchemy 在 NOWAIT 失败后是否必然 deactivate 事务，需在真实 MySQL 上构造并发写验证。

### P0-4 ✅ 全站密钥同源：一处泄露全线失守

- **位置**：`core/crypto.py:22-27`、`core/signature.py:52-53`、`common/audit.py:64-65`
- **问题**：审计链 HMAC、锚点签名、电子签名（NDA/报告签章）、`sys_config` 加密密钥、员工证件号加密密钥**全部由 `settings.jwt_secret` 一处 SHA-256 派生**。`KEY_VERSION="v1"` 只是常量输出，无轮换实现。
- **后果**：`jwt_secret` 一旦泄露（`.env`、备份包、镜像层、`/etc/passwd` 式的任意文件读取），攻击者同时获得：伪造超管 JWT、解密全部身份证号、伪造 NDA/报告签章、重算整条审计链并重签锚点——**C1/C2/C3 三条控制点同时失效**。
- **修复**：审计链 / 签章 / PII 各用独立根密钥（`AUDIT_CHAIN_KEY` / `EVIDENCE_SIGN_KEY` / `PII_KEY`），保留域分隔但根密钥分离；`key_version` 落库并支持双密钥校验以平滑轮换。过渡期可先做"新密钥写入、旧密钥可验"的兼容层。

### P0-5 ⚠️ 「一键清空」会物理删除三类证据表

- **位置**：`backend/app/modules/maintenance/service.py:204,215,219,283,360`
- **问题**：`purge()` 走 `delete(model)`，清单含 `HrAuthorizationEvent`（只追加的授权变更事件）、`LoginLog`（登录日志）、`ApprovalRecord`（审批时间线）。一个 `admin:maintenance:purge` 账号 + 密码 + "CLEAR" 即可销毁授权变更证据、登录证据与审批证据；而 `sys_audit_log` 被保留——**表面"审计没丢"，实际三条证据链被清空**。`docs/compliance-baseline.md:240` 只声明"审计三表移出"，与代码不符。
- **修复**：三张表移入 `RETAINED_AUDIT_TABLES`；purge 增加双人复核 / 工单号；清空动作写 `strict=True` 审计（当前已写，需确认覆盖这三个表）。

### P0-6 ⚠️ 审计锚点从不自动运行，且与数据库同故障域

- **位置**：`common/audit.py:474`（`write_anchor` 全仓唯一调用点 `admin/router.py:856`）、`maintenance/scheduler.py:17-34`、`maintenance/backup.py:122-131`、`core/config.py:33`
- **问题**：`docs/compliance-baseline.md:102` 声称"备份成功后自动写审计锚点"，但 scheduler 与 backup **都不写锚点**——锚定只能靠管理员手动点。锚点目录默认 `./data/audit-anchor`，与 DB 同机同容器，且被 `backup.py` 打包进**可下载的备份包**。
- **后果**：整链被重写/截断时无人发现；攻破主机或拿到一份备份即可同时改 DB 与锚点，C1 的"锚点在 DB 之外"设计意图落空。
- **修复**：备份后 + 定时自动锚定；锚点目录移到 DB 之外的主机或对象存储（开启对象锁 WORM）；备份包不打锚点。

### P0-7 ✅ 固定资产折旧基数错误（财务数据持续失真）

- **位置**：`backend/app/modules/asset/service.py:304-316`
- **问题**：`depreciable = 原值 - 残值 - 累计`，再 `amount = depreciable / life`。这是**几何级数衰减**，不是直线法。docstring 第 295 行写的却是"(原值 - 残值) / 使用月数"。
- **后果**：10 万 / 60 月 / 无残值 → 首月 1666.67、次月 1638.89……逐月递减；60 个月后仅计提约 **63%**，剩余 36% 永不折旧。`sum_of_years` 分支同病（基数应与累计无关）。所有固定资产的净值与折旧报表都是错的。
- **修复**：直线法改 `(original - salvage) / life`；年数总和法改 `(original - salvage) * remaining_years / total`；双倍余额递减的基数应为 `original - accum`（不含残值）。修完需**重算存量资产的 `accum_depreciation`** 并评估已提差额的冲回。

### P0-8 ✅ NDA 验签必然失败（合规误报 + 审计污染）

- **位置**：`backend/app/modules/visitor/service.py:562` vs `:579`，验签侧 `:618`
- **问题**：签名载荷用 `title = body.title or "保密协议"`，落库用 `body.title or "访客保密协议"`；`nda_sign_payload:618` 读库值重算。
- **触发条件**：前端 `NdaList.vue:109` 表单 `title` 初始为 `''` 且**非必填**，`signVisitorNda` 的 `title` 也是可选参数。凡用户未显式填标题的 NDA，验签恒为 `invalid`，并写入"签名被伪造"审计。
- **后果**：合规审计里持续产生假阳性，且真实篡改无法与这类噪声区分。
- **修复**：统一一个 `title` 变量入签（建议 `title = body.title or "访客保密协议"`），并**回填存量数据**——按 `nda_no` 重算 `evidence_hash`，否则历史 NDA 永久 invalid。

### P0-9 ✅ 报告职责分离（SoD）可被一人绕过

- **位置**：`backend/app/modules/report/service.py:316-323` + `:386` + `hr/authorization.py:476`
- **问题**：`approvers` 是**去重**后的 operator_id 列表。同一人通过两个审批节点时只剩 1 人 → `approver_id` 保持 `None` → `assert_sod` 的 `ids = [i for i in (...) if i]` 只剩 2 个 id，`len(ids) != len(set(ids))` 不成立 → **不抛 63008**；`:386` 的 `if not uid: continue` 又跳过批准人授权校验。
- **后果**：复核 + 批准可由一人包办，直接削弱 C2/C3 的核心断言。CLAUDE.md 声称"SoD 靠动态探测审批节点数（≥2 硬拦截 63008）"，实际存在旁路。
- **修复**：按 `ApprovalRecord.seq` 分节点取人（不按人去重），任一节点缺人直接抛 63008；`:386` 改为"缺人即报错"而非 `continue`。

### P0-10 ✅ 排程物料可超额占用，且缺料根本不置 `conflict`

- **位置**：`backend/app/modules/production/service.py:221,240,248`
- **问题**：① `stock = on_hand_map(...)` 只算一次，循环里 `available = stock.get(...)` **从不扣减已分配量** → 3 个任务各需 10 件、库存 15 件，全部判"不缺料"。② 第 248 行 `status = "conflict" if time_conflict else "scheduled"` —— **`shortage` 不参与状态判定**，缺料行仍是 `scheduled`（只写进 `conflict_reason`）。
- **后果**：与 CLAUDE.md 明写的"能顺延到空档就算正常排期，只有排不下或物料缺量才 `conflict`"完全相反。排产结果不可信，产能看板也会随之失真。
- **修复**：分配后 `stock[rid] -= need`；状态判定改为 `if time_conflict or shortage`。

### P0-11 ✅ 「流程与事件开关」面板可写任意 `sys_config`（权限边界击穿）

- **位置**：`backend/app/modules/settings/automation.py:63-72` + `settings/service.py:58-66` + `settings/schemas.py:107`
- **问题**：`AutomationEventIn.key` 仅 `max_length=128`，无白名单，直接进 `svc.set_value(db, item.key, ...)`；`set_value:60-61` 键不存在还会**新建行**。`flows` 分支有 `registry.get()` 校验，`events` 分支完全没有。
- **后果**：持 `admin:automation:edit` 者可写 `audit.strict.enabled`、`auth.enforce.report`、`auth.enforce.task`、`ai.masking.level`——一个"配置面板"权限即可绕过 B9 全部三个控制点与 AI 脱敏。这些键本应由各自的设置页权限（`admin:audit:*` / `admin:ai:settings`）把关。
- **修复**：对 `registered_switches()` 的 key 集合做白名单校验，拒绝集合外的 key（返回 400 而非静默 `continue`）。

### P0-12 ⚠️ 改部门名会静默清空负责人（打断审批链）

- **位置**：`backend/app/modules/admin/router.py:1082-1085` + `admin/org.py:110-115`
- **问题**：`data = body.model_dump(); manager_id = data.pop("manager_id", None)` —— `model_dump()` **必含**该键，省略 `managerId` 得 `None` → `apply_dept_manager` 走 `if not manager_id` 分支把本部门全部 `is_leader` 置 0 并清 `dept.manager_id`。
- **后果**：一次普通的部门改名/改排序即静默打断该部门全部 `DEPT_LEADER` 审批链，无任何报错，排查成本极高。审批引擎的 `DEPT_LEADER` 读的是任职表 `sys_user_dept.is_leader`。
- **修复**：改用 `model_dump(exclude_unset=True)`，或用 sentinel 区分"未传"与"显式清空"。

### P0-13 ⚠️ 知识库文件夹外链零权限校验 + 免令牌下载

- **位置**：`backend/app/modules/knowledge/router.py:777-781` + `knowledge/service.py:1103-1104` + `router.py:924/940`
- **问题**：`POST /knowledge/links` 的 `document` 分支调 `assert_perm(PERM_MANAGE)`（`:776`），`else`（folder）分支**只校验文件夹存在**。同时 `link_check_token` 在 `require_phone=0` 时直接 `return ""`（免令牌）。
- **后果**：任何持 `knowledge:link:create` 者可为**他人个人空间**的文件夹生成公开外链，凭 URL 列出并下载全部文档。
- **修复**：folder 分支补资源级 `PERM_MANAGE`；`require_phone=0` 也必须签发/校验 access 令牌（不能等于"匿名可访问"）。

### P0-14 ✅ 编辑员工档案会静默解绑账号、重置状态、绕过离职清权

- **位置**：`backend/app/modules/hr/employee_router.py:474-485` + `hr/schemas.py:132,143,153` + `frontend/src/modules/hr/pages/StaffList.vue:268-327`
- **问题**：前端 `openEdit` 从 row 拷了 22 个字段，**独缺 `userId` 与 `status`**；`save()` 也不发。后端 `data = body.model_dump()`（全量，非 `exclude_unset`）→ `new_user_id = data.pop("user_id", None)` = None → `None != e.user_id` 成立 → `link_user(db, e, None)` 把 `emp.user_id` 置空并清掉 `sys_user.employee_no`/`hire_date`；同时 `status` 落 schema 默认值 `"enabled"`。
- **后果**：HR 改一下离职员工的备注，**档案状态从 disabled 变回 enabled、账号绑定被解除**；后续 `effect_employment` 的离职清权（禁号 / 撤 MFA / 撤 B9 授权 / 代理失效 / 清 A/B 角）因 `user_id=None` 全部跳过——这是 B10-1「离职当日清权」的口子。
- **第二处**：`employ_status` 在 `EmployeeIn` 里是可写字段（虽有枚举校验但**无状态机守卫**），HR 可从编辑弹窗直接置 `resigned`，完全绕过 `effect_employment()` 的五项清权动作，留下"账号已停但授权仍在"的合规缺口——正是 CLAUDE.md 明令禁止的写法。
- **修复**：① 前端 `openEdit` 补 `userId`/`status`；② 后端 `update_employee` 对 `user_id`/`status` 用 `exclude_unset`；③ 从 `EmployeeIn` **移除 `employ_status`**，只允许 `effect_employment` 写。

### P0-15 ✅ OA 附件预览 100% 失败（一行 bug）

- **位置**：`frontend/src/api/oa.ts:46-48` + `frontend/src/api/http.ts:220-222` + `modules/oa/components/OaAttachmentField.vue:138-140`
- **问题**：`getOaAttachmentBlob` 用 `request<Blob>` 取二进制。`http.ts:168-175` 对 `responseType:'blob'` 的响应**原样返回**（不拆信封），而 `request<T>` 返回 `resp.data.data` —— Blob 的 `.data` 是 `undefined`。消费方紧接着 `URL.createObjectURL(undefined)` 抛 TypeError。对照 `portalHttp.ts:189-191` 的 `portalBlob` 写法正确。
- **后果**：OA 表单里所有图片/PDF 附件的"预览"必然失败，弹层不打开，且是未捕获 rejection。
- **修复**：`return (await http.request<Blob>(config)).data as Blob`，或新增与 `portalBlob` 同形态的 helper。

---

## 三、P1 — 高危（两周内）

### 安全与合规

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-1 | `knowledge/router.py:716-756` | `GET /knowledge/links` 仅挂 `knowledge:link:list`（`biz_user` 持有），`select(ShareLink)` **无 creator_id 过滤**，且每行回显 `token`。任意员工可拿到全站外链 token | 加 `where(ShareLink.creator_id == current.id)`；token 仅对创建者回显 |
| P1-2 | `admin/router.py:130/161` + `admin/service.py:111-114` | `POST/PUT /admin/users` 的 `role_ids` **零校验**，`set_user_roles` 直接写库。持 `admin:user:edit` 者可给自己挂 `super` → `deps.py:59` 全绕过；同端点还能改任意用户密码/状态（含超管） | `set_user_roles` 对 `super` 角色要求调用者本身是 super；改超管密码加 step-up |
| P1-3 | `crm/models.py:85` + `crm/selfservice_router.py:73,118`；`visitor/models.py:52,158,185` + `visitor/router.py:86,881,1005` | **客户方人员、访客、黑名单、NDA 的身份证号全部明文落库 + 明文出参 + 明文可检索**。与 `hr_employee.id_no`（AES-GCM + 掩码 + 唯一明文出口 + 每次审计）口径完全不一致。NDA 签名载荷还带入明文（`core/signature.py:26-38`） | 统一走 `encrypt_text_domain` / `mask_id_no`；出参掩码 + 单独明文端点（仿 `hr/employee_router.py:365`）；`search_cols` 去掉 `id_no` |
| P1-4 | `aicenter/router.py:272-291` | AI 知识库附件**下载只校验登录**（上传要 `admin:ai:knowledge`），无权限点、无归属校验、无审计。任意最低权限账号按 id 遍历即可下载全部附件 | 加 `require_perm` + 条目级可见性 + 审计 |
| P1-5 | `maintenance/router.py:72-95` | 全库转储下载只要"查看"权限且**完全不写审计**（同文件 `run_backup`/`remove_backup` 都写了）。`.sql.gz` 含 `password_hash`、`id_no` 密文与全部业务数据；`.files.tar.gz` 含 uploads 与审计锚点 | 下载改 `admin:backup:manage` + step-up + `audit(action="backup_download")`；备份文件加密 |
| P1-6 | `knowledge/router.py:285-317`、`:158-200`、`:777-780` | `PUT/DELETE /folders/{fid}`、`PUT /spaces/{sid}`、`POST /spaces/{sid}/pin` 均只挂 `biz_user` 持有的权限码、**不校验归属**。任意员工可改名/改分类/软删 HR、财务等任意部门的文件夹与空间，并往任意空间塞文档 | 加空间级 `assert_perm`（沿用 `perm_chain`）；`create_document` 校验 `folder_id` 属于该 space |
| P1-7 | 全仓零速率限制（`grep slowapi\|Limiter\|rate_limit` 零命中） | 可滥用点：① `auth/router.py:29` 验证码无限生成 → Redis key 洪泛；② `auth/service.py:487` `step_up` 密码校验**不计入 `_fail_guard`** → 持 15 分钟 access token 者可暴力猜密码换 step-up token，进而读银行卡明文；③ `portal/router.py:49/55` 注册无验证码无限流、门户登录无验证码且仅按 username 计失败；④ `knowledge/service.py:1058` 分享验证码冷却按 `link.token` 而非手机号/IP → 短信轰炸 | IP + 账号双维限流中间件；`step_up` 纳入 `_record_fail`；公开端点加验证码 |
| P1-8 | `core/client_ip.py:97` + `deploy/docker-compose.yml:85` | 跳数模式在 XFF 只有 2 条时取最左一条；`WEB_BIND` 默认 `0.0.0.0`。攻击者直连 8080 绕过网关并自带 `X-Forwarded-For` 即可让审计/登录日志 IP **完全伪造**，B9 证据链可归因性失效 | `WEB_BIND=127.0.0.1`，或启用 `TRUSTED_PROXY_CIDRS` 网段模式 |
| P1-9 | `common/audit.py:144-160,292-304` | 并发下审计静默丢失且**缺口不可见**（见 P0-3 连带项）：`write_failures` 无递增代码、`sys_audit_failure` 无查询端点 | 见 P0-3 |
| P1-10 | `auth/service.py:454` / `portal/router.py:128` | 内部改密仅 `len>=8`，门户改密连长度都不校验，无复杂度/弱口令/历史校验 | 统一 `validate_password_strength()` |
| P1-11 | `seeds/init_data.py:1994-2024` | **HR 职责未分离**：`hr_manager` 同时持 `hr:staff:edit` + `hr:staff:idno` + `hr:employment:effect` + `hr:authorization:revoke`——同一人可改他人证件号、查明文、并生效离职。SoD 只在报告域做了 `assert_sod` | 拆 `hr:staff:idno` 与 `hr:staff:edit`；`employment:effect` 要第二人复核 |
| P1-12 | `maintenance/router.py:141-147,183-217` | `retime` 可改 `report.seal_time`（签章签名载荷字段）与 `approval_record.at`（审批时间线）——C2 签章绑定被管理员工具旁路（改后验签失败但无强制失效标记），C1 审批时间可被改写 | `seal_time` 移出 `_RETIME_TARGETS`；`approval_record.at` 改只读 |
| P1-13 | `hr/employee.py:229-237` | 证件号唯一性靠"解密全表逐条比对"——每次新增/改员工都把全库身份证号解密进内存，O(n) 且明文常驻进程 | 加 `id_no_hash`（HMAC 盲索引）列做唯一性 |
| P1-14 | `auth/service.py:715-725` | `UserBankAccount.card_no` 银行卡号**明文落库**（明文出口的 step-up + 审计是对的，但库内明文在拖库/备份时全量暴露） | `encrypt_text_domain("user-bank-card")` |
| P1-15 | 前端 `api/http.ts:31`、`portalHttp.ts:26-27` | refresh token（30 天）与门户 token 存 `localStorage`。任一 XSS（OA `text_block`、知识库预览等渲染点）即可窃取 refresh token 持久接管账号 | refresh token 改 HttpOnly SameSite=Strict Cookie；`smartInput` 对 card/idNo/bank 类字段禁用历史 |
| P1-16 | `services/ai.py:100,314` | `ai.base_url` 管理员可配后直接出网、响应回显 ⇒ 管理员级 SSRF | 加域名白名单 |
| P1-17 | `maintenance/router.py:58`、`report/service.py:110` | `f"备份失败：{exc}"` 把 mysqldump stderr（host/user/库名）回给客户端；异常类名写进业务 `remark` | 对外只回通用文案 |

### 后端架构与并发

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-18 | `approval/engine.py:641-699 / 702-741 / 744-781` | approve/reject/withdraw **只锁 `ApprovalTask` 行**（`:573`），**从不锁 `ApprovalInstance`**（`_load_running:582` 与 `withdraw:745` 都是裸 `db.get`）。或签（默认 `sign_mode="or"`）两人同时同意 → 各锁自己的 task 行（不同行）→ 都通过 running 校验 → 双方 `_cancel_pending:684` 交叉 UPDATE 对方行 → **InnoDB 交叉等锁死锁 1213，一方 500**；时序错开则后到者不复查 status → `_walk` 二次推进 / `ApprovalCompleted` 重复发布。`withdraw` 与 `approve` 竞态 → **实例 withdrawn 而单据 approved，状态分叉**。`:572` 的注释"后到者看到 status 已变 → 70001"在或签下不成立 | 三处入口改 `db.get(ApprovalInstance, ..., with_for_update=True)` 并在锁内复查 status；给 `approval_instance` 加 `(biz_type,biz_id)` + running 的部分唯一索引兜底 |
| P1-19 | `approval/registry.py:534-553` | `apply_result` 的读-判断-写**无行锁**（`db.get(model, biz_id)`）。两个审批人并发处理同一实例的两个 task → 都读到 `approving` → `on_approved` 钩子（`:563`）**执行两次**（回款核销、入库流水等副作用重复）。同文件 `submit_flow:433` 是有 `with_for_update()` 的——同一模块一半路径锁一半不锁 | `apply_result` 同样加行锁 |
| P1-20 | `report/service.py:157-161`（同型 `:104-107`） | `apply_seal_watermark` 的 `db.add`+`db.flush()` 异常被吞并 `return False`，**毒化 session**；`report/router.py:331` 之后继续 `sign_seal`/`sync_item_status`/`audit`/`commit` 全部撞 `PendingRollbackError` → 500，且 **C2 的 `seal_content_hash` 从未写入**（这段代码的目的被静默跳过），违反 `service.py:119` 的 docstring | 包 `with db.begin_nested():`（参照 `numbering.py:70` 已验证正确的写法） |
| P1-21 | 全仓乐观锁无效 | `version_id_col` / `version_id_generator` grep **零命中**，`version` 只被盲增（`registry.py:462/497/552`）。25 处 schema 一律 `version: int \| None = None` + `if version is not None and version != obj.version`：**客户端不传即完全关闭校验**；即便传了也是 SELECT 后 Python 判定的 TOCTOU。`asset/router.py:875-900` 一次覆盖 17 个字段含 `unit_price` → 静默丢失更新 | 给 `BaseModel` 配 `__mapper_args__ = {"version_id_col": version}`；或至少在写路径用 `WHERE id=? AND version=?` 的条件 UPDATE |
| P1-22 | `services/ai.py:245-250` + `:104` | `ai.timeout` 上限 300s 配 `stop_after_attempt(3)` → 单次 `gateway_chat` 最坏阻塞 **900s+**；20 处调用方把请求 session 传进来 → **外部 HTTP 调用发生在打开的数据库事务内**，连接池（`pool_size=20`）被长时间占用、行锁被长时间持有。429 也重试但不读 `Retry-After` → 重试风暴 + 可能重复计费 | AI 调用移出事务；不重试 429 |
| P1-23 | `registry.py:626/654` + 10 处 `approval_svc.start` 调用点 | 流程总开关对 **10 类单据**（contract / task / report / sales_quotation / settlement / invoice / purchase_request / purchase_contract / tender_award / oa）不生效：它们直接调 `engine.start` / `approval_svc.start`（`finance/router.py:526`、`oa/service.py:753`），从不查 `flow.<bizType>.enabled`；且这 10 类**根本没有** `require_manual` 守卫——CLAUDE.md 所称"流程启用后必须堵死人工直通"只在 `asset/finance_router.py:839` 与 `asset/router.py:1531` 两个端点成立 | 把开关断言下沉到 `engine.start()` 入口 |
| P1-24 | `approval/engine.py:619-621 / 802-814 / 841-851` | `_spawn_next_sequential`、`add_sign`、`transfer` 均不校验目标用户 `deleted`/`status`。给已停用账号建 pending 待办 → 无人能处理 → **流程永久卡死且无超时兜底** | 三处统一加状态校验，解析不到时走 `_empty_node_assignees` |
| P1-25 | `approval/engine.py:791-801` | add_sign 查重是裸 SELECT，`approval_task` 无 `(instance_id,seq,assignee_id)` 唯一约束 → 并发加签产生重复待办 | 加唯一索引 |
| P1-26 | `approval/registry.py:203-204` / `:262-276` | ① timesheet 的 `pass_through_status="submitted"` ≠ `approved_status="approved"`——同一张工时单，配了流程最终是 `approved`、没配是 `submitted`，下游按 `approved` 判成本计入会漏单（其余 8 条 managed 绑定均一致，**只有这一条分叉**）。② `report_seal` 设 `pass_through=True`：报告用章是 C2 电子签名绑定的闸门，却允许"未配流程定义 → 直接 `seal_approved`"；同为合规关键路径的 `hr_authorization:287` / `hr_employment:304` 都是 `pass_through=False`，口径不一致 | ① 统一为 `approved`；② `report_seal` 改 `pass_through=False` |
| P1-27 | `approval/wiring.py:12-13` vs `:30,:43-54` | 注释声明"通用运行时最后装"，代码却**先**装 `registry.install_runtime()` → `publish` 按注册序执行，通用回写先跑，域钩子 `on_approved` 看到的是已被改状态的单据 | 调换顺序或删注释 |
| P1-28 | `services/numbering.py:37-40` / `:90-102` | ① `format_no` 内部重新 `datetime.now()`，与 `:60` 的 `now` 非同一时刻——跨日/跨月/跨年边界时 `period_key` 是前一天但日期位是后一天，且计数器取自错误周期。② `reset_seq` 新周期首建无 `begin_nested()` 保护（`next_no:68` 有），并发重置 → IntegrityError 未捕获 → 500 | ① `format_no` 接收 `now` 参数；② 补 `begin_nested()` |
| P1-29 | `crm/router.py:344/379` | 批量导入循环内调 `next_no`（持 `numbering.py:64` 的行锁）却只在 `:379` 提交一次 → 行锁持有到导入结束，阻塞所有并发建客户；`:368` 的 `except BizException` 捕不到 pydantic `ValidationError`(:347) 与 `IntegrityError`(:366) → 一行脏数据让整批 500 全量回滚 | 分批 commit + 预校验 |
| P1-30 | `maintenance/scheduler.py:25-26,89` | Redis 不可用时 `pass` 掉日锁 → **多副本部署下每个副本都备份**；`:23` 抢到的锁在备份失败后不释放（TTL 24h）→ 当天不再重试；`:31-32` 只 `logger.exception` **无任何告警**；`:89` `shutdown(wait=False)` 不等在跑的任务 → 可能留下半个备份文件 | Redis 不可用时**拒绝**执行而非放行；失败释放锁 + 告警；`shutdown(wait=True)` |
| P1-31 | `common/events.py:100-106` | `critical=False` 处理器异常只记日志，但若异常发生在 `db.add` 之后，pending 对象仍留在 session 会被 router 一起提交（半成品副作用）；若抛的是 DB 错误则 session 被毒化 → commit 失败 → 整请求 500。目前唯一 `critical=False` 是 `integration/notifier.py:74`（只 add 不 flush，暂无害），但这是无护栏的陷阱 | 用 `begin_nested()` 包住非 critical 处理器 |
| P1-32 | `common/recycle.py:157-158,194,200,221` | ① `soft_delete` 无条件写 `deleted = 1`，但有 7 个唯一键含 `deleted`（`admin/models.py:96`、`approval/models.py:28`、`hr/models.py:32/262`、`oa/models.py:21/80`、`sales/models.py:25`）→ **二次软删同键会撞唯一键**。② `restore_entry` 用 `tbl.update()` 绕过 ORM，不递增 `version`、不校验行是否存在。③ `purge_entry` 按表名物理删，未处理未登记在 cascade 里的子表 → 孤儿行或 FK 报错 | ① 唯一键含 `deleted` 的表传 `deleted=obj.id`；② 走 ORM 并递增 version；③ purge 前校验子表 |
| P1-33 | `settings/service.py:71-74` | 注释称开关缓存"写入即失效，不存在等缓存过期"，但 `_switch_cache` 是**进程级 dict**，`invalidate_switch` 只清当前进程 → 多 worker 部署下其他进程最长 30s 陈旧。上 `--workers` 后会从性能问题变成正确性问题 | 改 Redis 广播失效，或把缓存移到 Redis |

### 业务逻辑正确性

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-34 | `asset/router.py:1708-1757` | `update_ledger` **无库存守卫**（`create_ledger:1671-1674` 有）。把一条 in 流水改成 out 或调大数量即可把 `Location.qty_on_hand` 改负 | 与 create 共用同一守卫（先扣旧值再判新值） |
| P1-35 | `asset/router.py:1396-1398` | **建草稿验收单即关闭采购订单**（`if order_status == "confirmed": po.status = "closed"` 发生在创建时而非验收/审批通过时）；删掉草稿单后订单永久 `closed`（`update_purchase_order:1122` 只允许 draft、`close:1213` 只允许 confirmed，无回退路径）。全程**未校验累计验收量 ≤ 订单量**，可无限超收 | 结单移到 `accept_receipt`/审批钩子；按订单行累计校验 |
| P1-36 | `asset/router.py:1918` | 盘点 `book_qty` **完全取自请求体**，从不与 `location_stock()`/`item_stock()` 核对；`finish_count:2060-2067` 按 `diff_qty` 直接写流水。传 `book_qty=0, actual_qty=100` 即凭空盘盈 100 入库 | 服务端实时取账面数，忽略入参 |
| P1-37 | `asset/models.py` 13 处 `unique=True` + `router.py:396/833` 查重带 `deleted == 0` | 物理唯一索引不含 `deleted`，应用层却按"未删"判重 → **软删后重建同编码必 500** | 照 `equipment_router.py:404-415` 已有的正确写法（`restore_fields` + `#del{id}` 让位）推广到其余 13 处 |
| P1-38 | `asset/router.py:761-764` | 分页后过滤，`total` 被改成当前页过滤后条数 → 呆滞页签显示 12 条、列表却"共 3 条"且翻页拿不到其余 9 条（导出侧 `:952-955` 共用 `_apply_item_alert_filters` 是对的，问题只在列表 total） | 全量取 id 过滤后回填 total；或把预警条件下推为 `EXISTS` 子查询 |
| P1-39 | `finance/router.py:775-790` | **回款无累计上限校验**——第 775 行注释写"锁结算单行：累计到账判断串行化"，但函数体只有 `s.status != "invoiced"` 一道校验，`body.amount` 直接落库；`flow_handlers.py:51` 的 `paid >= s.amount` 只判"够不够"不判"超没超"。可对同一结算单登记任意多笔回款，累计远超结算金额仍被确认；结算单已 `paid` 后，先前遗留的 draft 回款仍可 submit→confirmed 继续累加 | 加 `confirmed_paid_total + pending + amount <= s.amount`，`submit_payment` 复检 |
| P1-40 | `finance/router.py:529-538` | 开票申请**无直通分支**（同文件 `_submit_settlement_flow:316-324` 有）。管理员停用/删除 `invoice_apply` 定义后 `engine.start` 抛 404（不是 70006），结算单永久卡 `pending`，既不能开票也不能回款 | 比照结算单加直通分支 |
| P1-41 | `hr/employment.py:344-361` | 入职单 `roleIds` **未校验**即可写 `sys_user_role`——不校验角色存在/已删/是否 super。持 `hr:employment:create` 者可指定 super 角色 id，审批生效后产出超管账号 | 校验角色存在且排除 super/管理类 |
| P1-42 | `production/router.py:341-357,478-525` | 发布是 SELECT-then-UPDATE 无锁 → 两个方案并发各自通过 `detect_conflicts` 后同时写 `published`，同设备时段重叠；`update_schedule` 可把已 `published` 行改到与他人重叠的时段，`:510` `if body.status: row.status = body.status` 允许**任意状态注入**（草稿直接置 `published`），`:515` 还无条件清空 `conflict_reason` | `with_for_update()` + 状态白名单 + 改期重跑冲突检测 |
| P1-43 | `task/extension.py:153` | 空 `role_group` 是可见性旁路：`if task.role_group and ...` 短路；`entrust.py:201-220` 的 `dispatch_to_task` 不调 `_derive`，生成的任务 `role_group=""` → 列表不可见但 get/update/delete/工序接口全放行 | 改 `not in groups`；dispatch 补 `_derive` |
| P1-44 | `task/extension.py:210-219` | 工序唯一性是 SELECT-then-UPDATE，无锁无唯一约束 → 两个并发 start 都通过 → 两道 running，违反 60020 口径 | 锁 `task_task` 行或加部分唯一索引 |
| P1-45 | `safety/service.py:242-250` + `safety/router.py:355,525,560` | ① `verify_hazard` 只拦 `closed`，允许 `open`/`rectifying` 直接验证通过 → **隐患无需整改即可关闭**，`close_inspection:211-222` 随之被绕过。② `status=body.status` 直写：可建 `submitted`/`closed` 巡检记录（跳过 submit，异常项不生成隐患）、可建 `closed` 隐患、可把 `open` 隐患直接改 `closed` | ① 加状态机守卫（必须 `rectifying` 才能 verify）；② 状态字段从入参移除，由状态机端点驱动 |
| P1-46 | `portal/experience_service.py:79,230,306,394` + `portal/visit_service.py:240-273` | ① `progress`/`my_reports`/`billing`/`handovers` 四个端点**无 `require_scope`**——纯供应商账号（scope=`tender`）只要绑了 `customer_id` 即可读到该客户报告与对账（同文件 `selfservice.py` 的端点都做了校验）。② 门户 `timeline` 逐条透出内部 `ApprovalRecord.comment` 并回传 `flowInstanceId`，与 `experience_service.py:9` 自述"绝不把内部审批人/意见透出"矛盾 | ① 四端点补 `require_scope`；② 门户时间线剥离 `comment` 与 `flowInstanceId` |
| P1-47 | `oa/service.py:264-272` | 公式求值失败**静默跳过**：`_eval_formula` 吞掉全部异常返回 None，`_compute_formulas` 用 `if value is not None` 跳过 → 除零/NameError 时服务端不覆盖，**客户端提交的金额原样入库并通过 `validate_data`**，推翻 `:252` "前端算的值不作数" | 求值失败即置空并抛 `OA_DATA_INVALID` |
| P1-48 | `procurement/router.py:366-370,708-712,818-847` | ① 已批准的采购申请/合同**可被直接作废**（只拦 `approving`/`voided`），下游已生成合同/已挂入库单时无一致性校验。② 入库数量**完全不校验采购量**：`StockOrderItem`（`models.py:105`）只有 `item_name/spec/unit/quantity/price`，与 `PurchaseRequestItem` 无任何外键或品名映射，根本无法比对；合同状态也不由入库派生。同一合同可无限次入库 | ① 作废前校验下游单据；② `StockOrderItem` 加 `request_item_id` 外键 + 累计入库量校验 |
| P1-49 | `sales/revenue_router.py:458-459` | `unsettledAmount`/`unreceivedAmount` 把三口径做了**跨期相减**：合同额按 `start_date`、结算额按 `create_time`、回款额按 `paid_at` 归期，且 `_load_settlements`/`_load_payments` 不要求所属合同/结算单落在同期间 → 上月签合同本月结算时"已签未结算"为负数。文档明写"三口径不可相加"，此处却在相减 | 改成"同合同维度"的未结/未收（不跨期），或直接去掉这两个派生指标 |
| P1-50 | `knowledge/router.py:837-841` | `PUT /knowledge/settings` **无条件** `set_value` 三个配置——省略 `allowedExt` 键即清空并回落默认格式集，与 CLAUDE.md 的"不传即保持不变"相反；`max_mb`/`preview_max_chars` 同理被重置 | 改 `Optional`，区分 `None`（不变）与 `[]`（清空） |
| P1-51 | `maintenance/service.py:182` | `RecycleBin` 登记在 `_PURGE_TABLES`——"一键清空"会物理删掉**未到 `purge_after`** 的回收站条目，绕过 180 天保留闸门 | 从清空清单移除 |

### 性能与数据库

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-52 | `core/deps.py:47-50` + `auth/models.py:43-49` | **权限码每请求重算且无任何缓存**：`user_perms()` docstring 写"带 token 缓存"，函数体只有 `return set(user.perm_codes)`；`perm_codes` 是 property，每次访问遍历 `role.menus` 重建集合。`db.get(User)` 触发 roles + menus 两条 selectin → **每个请求 3 条 SQL**。`require_perm`/`require_any_perm` 全仓 672 处调用，`deps.py:77` 对 `require_any_perm` 的**每个 code 各求值一次** | 进程内 LRU（key=`user_id`+`perm_version`，`sys_user` 加 `perm_version` 列，改角色/菜单时自增）+ Redis 兜底 |
| P1-53 | `common/audit.py:144-153` | **审计链头单行 `FOR UPDATE NOWAIT`，全站写操作串行**：`chain_key='main'` 只有一行，每个写请求都锁它；`nowait=True` 拿不到立即抛错 → 并发下不是变慢而是**直接失败**。这是全应用最大的吞吐天花板 | 链头按 `chain_key` 分片（如按 `module` 或日期桶），或改批量预取 seq 段 |
| P1-54 | `report/service.py:92` + `approval/engine.py:573` | **120s LibreOffice 在审批行锁内**：链路 `approval/router.py:198` → `engine.py:573 db.get(ApprovalTask, with_for_update=True)` → `engine.py:342 publish(ApprovalCompleted)` → `report/service.py:425 convert_to_pdf` → 外部进程 120s，提交在 `approval/router.py:201`。同锁内还有企微 httpx（`integration/adapters.py:48/101`）与 SMTP/短信（`settings/notify.py:133/183`）。一次报告审批通过最长占 120s 线程 + 连接 + 行锁；40 线程可被 40 个审批打满 | 把 `convert_to_pdf`/通知移出事务（提交后投递后台任务），审批事务只改状态 |
| P1-55 | 14 个索引模型声明、迁移未建（生产库真缺，测试测不出来） | `ix_ast_asset_custodian_id`(`asset/models.py:316`)、`ix_ast_prototype_location_id`(`:270`)、`ix_prd_schedule_resource_id`(`production/models.py:64`，冲突检测/产能看板过滤列)、`ix_kb_category_status`/`ix_kb_folder_category_id`/`ix_kb_folder_status`/`ix_kb_space_dept_id`/`ix_kb_space_status`/`ix_kb_permission_resource_type`/`ix_kb_permission_subject_type`(`knowledge/models.py:53/82/89/66/68/165/167`)、`ix_sys_recycle_bin_status`(`recycle/models.py:37`)、`ix_oa_attachment_storage_name`/`ix_oa_serial_counter_counter_key`(`oa/models.py:68/108`)、`ix_sales_quotation_quote_no`(`sales/models.py:44`) | 补一个手写迁移；**并在 CI 加"迁移重放 vs metadata 索引集合一致"的断言** |
| P1-56 | `approval/models.py:107-152` + `task_task` + `deleted` 列 | ① 待办/实例表缺关键复合索引：`approval_task.assignee_id` 与 `status` 是两个独立单列索引，待办列表 `WHERE assignee_id=? AND status='pending' AND deleted=0` 只能走其一；`approval_instance.biz_type`/`biz_id` 同样分离，而引擎按 `(biz_type,biz_id)` 查 running 实例是热路径。② **`deleted` 从不出现在任何性能索引里**（只出现在 7 个唯一约束中），而 `filters.py:58` 让几乎每个查询都带 `deleted == 0`，MySQL 无法做索引条件下推 | `ALTER TABLE approval_task ADD INDEX ix_task_assignee_status (assignee_id, status, deleted);` `approval_instance` 加 `(biz_type, biz_id, deleted)` 与 `(initiator_id, status, create_time)`；`task_task` 加 `(owner_id,status,deleted)`、`(customer_id,status,create_time)`；热表把 `deleted` 放复合索引末位 |
| P1-57 | `oa/service.py:1831-1842` + `:1013-1039` | **公共日历单请求最多 3000 次查询**：`limit(1000)` 取实例后逐条调 `_can_view`，普通用户走到底发 3 条 scalar。1000 行还含 `form_data` TEXT 全载入 | 先一次性查 `WHERE assignee_id=user.id` 的 instance_id 集合，再 `IN` 过滤 |
| P1-58 | `asset/router.py:774-786` | `/items/counts` **全表载入**：`select(Item).where(Item.deleted == 0)` 无 LIMIT，全量 ORM 对象 + `item_stock_map` + `item_warning_map`，只为算 3 个计数。随每个页签切换触发 | 改 `GROUP BY item_id` 的 SQL 聚合，`HAVING SUM(qty) < safety_stock` |
| P1-59 | `core/route.py:26-38` | `EnvelopeRoute` 对每个 JSON 响应做 `json.loads` + 重序列化——**双倍内存 + 双倍 CPU**，且这是全站 715 个端点的公共出口。对 `size=200` 且含 `form_data` TEXT 的 OA 列表（单响应可达数 MB）是显著开销 | 让路由直接返回 dict + 自定义 `APIRoute` 用 `orjson` 直接构造 bytes；或对 `len(body) > 256KB` 走快速路径 |
| P1-60 | 46 处导出用 `SimpleNamespace(size=100_000)` 绕过 `MAX_PAGE_SIZE=200`，全内存 xlsx | 例：`admin/router.py:257/914`、`asset/router.py:498/944/1232/1548/1790/2103/2312/2554`、`asset/finance_router.py:354/891/1102/1333`、`approval/router.py:109`、`asset/bom_router.py:494`。`services/excel.py:47 export_xlsx_styled` 用普通 `Workbook()`（`:31` 的 `export_xlsx` 才有 `write_only=True`）。`admin/router.py:920-946` 更是 `.all()` → 10 万行 dict（含 `:940` 逐行 `ipgeo.resolve_region`）→ 全内存 BytesIO | 导出统一 `write_only=True` + `StreamingResponse`；或改异步导出任务 + 下载中心 |
| P1-61 | `common/audit.py:328-370` | `verify_chain` **载入整条审计链**并逐行重算 HMAC（`db.scalars(stmt).all()` 无分页），暴露于 `admin/router.py:829`。百万级审计行时单请求数百 MB + 全量 sha256 | 按 `chain_seq` 分批（每批 5000）迭代校验，流式返回进度 |
| P1-62 | 无分区/归档策略，`sys_audit_log` 物理上无法清理 | 全仓 grep `partition`/`archive` 无命中；唯一"保留期"是回收站（`recycle.py:40`，只管软删业务表）。而 `n8a2b3c4d5e6:171-178` 给 `sys_audit_log` 装了 `BEFORE DELETE` 触发器 → **该表只能无限增长**。`approval_record`/`ast_ledger`/`vis_access_log` 同样无上限。`sys_audit_log` 索引只有 `biz_type`/`module`/`user_id`/`chain_seq`，**`create_time` 无索引**（而 `admin/router.py:735` 的 `sort_cols` 含 `create_time`） | `sys_audit_log` 按月 RANGE 分区（触发器改成分区级 DROP PARTITION 归档）；`approval_record`/`ast_ledger` 定期归档到历史表；补 `create_time` 索引 |

### 前端

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-63 | `frontend/src/api/types.ts:557,594` | `Contract`/`Task` **未声明后端输出的乐观锁 `version`**，前端编辑页不回传（`contract/router.py:102`、`task/router.py:153` 输出；`:108-110`、`:433-434` 用它做乐观锁；`ContractEdit.vue:153-162`/`TaskEdit.vue:193-202` 不带该字段）→ 两人同时编辑同一合同/任务，**后保存者静默覆盖前者**，无任何冲突提示 | TS 补 `version: number`，编辑页 `openEdit` 回填、`save` 提交 |
| P1-64 | `frontend/src/modules/oa/formLogic.ts:13-17,55,56-64` vs `backend/app/modules/approval/condition.py:37-80,176-179` | **公式/条件语义两端漂移**：前端 `toNum()` 对 money 对象得 `NaN`→`null`、`ne` 对空值返回 `false`；后端口径相反。后果：**字段在前端被隐藏，服务端却判为必填**，用户提交后收到 62002 且看不到出错字段。CLAUDE.md 明写"两端语义必须一致"，此处已漂移 | 把 `toNum`/`ne`/`empty` 抽成单一实现；补前端单测对齐后端真值表 |
| P1-65 | `frontend/src/layout/TabWorkspace.vue:27-43` | 滚动位置恢复在 `nextTick` 执行，此时列表数据尚未回来（`useListPage.ts:156-162` 的 `onActivated` 会重新 `load()`），`scrollTop` 被浏览器钳到 0 → **每次从别的标签切回列表页，滚动位置都回到顶部**，"滚动记忆"实际不生效 | 改由页面在 `onLoaded` 之后调 `restoreScroll`，或 `watch(() => list.loading)` 在 `loading` 变 false 后再设 |
| P1-66 | `frontend/src/composables/useListPage.ts:26,80-84` | `error` 状态被赋值但**全仓无任何页面渲染它**（grep `list.error` 在模板中的使用 0 处）→ 列表接口失败时只弹一条瞬时 toast，表格变空白且**无「重试」入口**；toast 消失后用户无法判断是"没数据"还是"加载失败" | `ListPage` 骨架加 `error` 插槽 + 重试按钮 |
| P1-67 | 15 处主列表用 `size: 200` 拉全量且无分页 | `admin/pages/RecycleBinList.vue:42`（且 `:46` **直接丢弃 `data.total`**）、`knowledge/pages/ShareLinkList.vue:43`、`asset/pages/WarehouseList.vue:59`、`ToolList.vue:68`、`EquipmentList.vue:136`、`safety/pages/InspectionList.vue:522`、`task/pages/TaskList.vue:103` 等。回收站保留期 180 天、分享链接/设备台账很容易超 200 条 → **第 201 条起在界面上凭空消失**，回收站里的条目用户根本看不到、无法恢复 | 改服务端分页；过渡期至少在 `total > items.length` 时显示"仅显示前 200 条，共 N 条" |
| P1-68 | `frontend/src/modules/visitor/pages/VisitList.vue:606` | 按钮文案是 `common.action.submitApproval`（「提交审批」），但 `submitCreate`（242-269）只调 `createVisitorVisit`。后端 `visitor/router.py:397-438` 建单后 `status="pending"`、**不发起流程**；内部 router 无 `/visits/{id}/submit`。`registry.py::BINDINGS` 里的 `visitor_visit` 对内网用户是死条目 | 新增内部 `POST /visitor/visits/{id}/submit` 接 `registry.submit_flow("visitor_visit")`，或把 606 文案改回 `common.action.save` |
| P1-69 | 12 类单据的「提交审批」按钮不受流程总开关约束 | `useFlowCapability.ts:38` 提供 per-bizType 的 `flowEnabled`，但只有 5 个页面引用。缺口：contract / task / report / sales_quotation / settlement / invoice / purchase_request / purchase_contract / tender_award / oa / hr_authorization / hr_employment / timesheet → 管理员关掉某类流程后页脚仍显示「提交审批」，点下去撞 70006/70005，用户看到的是报错而非入口消失 | 照 `asset/pages/ReceiptList.vue:531` 的写法统一加 `v-if="flowEnabled('<bizType>')"` |
| P1-70 | 行内提交动作普遍无防重入守卫 | `SettlementList.vue:219`、`PurchaseRequestList.vue:265`、`PurchaseContractList.vue:229`、`TenderList.vue:393`、`ReceiptList.vue:159`、`DisposalList.vue:160`、`AuthorizationList.vue:230`、`PersonnelAffairsList.vue:191`、`TimesheetFill.vue:226`、`ReportList.vue:143/173`、`ProjectList.vue:272`、`VisitList.vue:242`（且 606 的按钮连 `:loading` 都没有）。`ActionBar` 的 `ActionItem` 无 `loading` 字段 → **双击产生重复审批实例** | 给 `ActionItem` 加 `loading`，或统一 `busy` 锁 + `try/finally` |
| P1-71 | `frontend/src/modules/hr/pages/TimesheetFill.vue:189-218,506` | 「提交审批」把 `submit:true` 塞进 create/update body，**不调 `/hr/timesheets/{id}/submit`**。后端 `hr/router.py:133/147` 的 create/update 只要求 `hr:timesheet:create`，前端 `v-permission` 又是 ANY-of `['hr:timesheet:submit','hr:timesheet:create']` → **只有 create 权限、没有 submit 权限的人也能把工时推进审批**；同一页行内提交（`:599`）却用严格 `hr:timesheet:submit`，两处口径不一致 | 改为先 persist 再调 `submitTimesheet(id)`，`v-permission` 收紧为 `hr:timesheet:submit` |
| P1-72 | `frontend/src/i18n.ts:2-97` | **52 个 locale JSON（源 488 KB）全部静态 import，两种语言都进首屏入口 chunk**。实测 `dist/assets/index-*.js` = 983 KB（未压缩），`vite.config.ts:25` 注释自称"入口 app chunk 目标 <300KB min"，超 3.3 倍。首屏 CSS 303 KB（阻塞渲染）。中文用户也要下载整套 en-US | 按域懒加载（`import.meta.glob` + 异步 messages），或至少把 en-US 拆成独立 chunk 按 `locale` 动态 import。顺带：`pack()` 用 **26 个位置参数**（58-92），相邻参数互换会静默错挂命名空间，应改成按文件名建对象 |
| P1-73 | `frontend/src/components/common/ResponsiveTable.vue:17,45,47,48` | 行类型退化为 `any`，是全仓 227 处 `as unknown as` 的根因（`:any` 14 处 / `as any` 9 处 / `as unknown as` **227 处（73 文件）** / 非空断言 83 处 / `@ts-ignore` 0）。典型：`contract/pages/ContractList.vue:203,223,228` 的 `row as unknown as Contract`；`oa/components/FormDesigner.vue:470,482` 的 `(selectedField.props?.linkage as any)?.rules` 后直接 `.splice()`（非数组时抛 TypeError）→ 后端字段改名/删除 `vue-tsc` 完全抓不到 | 把 `ResponsiveTable`/`ListTable` 泛型化（`<T>` + `row: T`），一次可消掉 200+ 处强转 |
| P1-74 | `scripts/scan-literal.mjs:16` + `:31-36,43` | ① `CJK=/[一-鿿]/` **不含 CJK 标点（U+3000–303F）与全角（U+FF00–FFEF）**——已逐字验证 `，：、。（）？！；～【` 全部 `matched=false`，**36 行显示字面量逃过 CI 闸门**（`PortalVisits.vue:166,170,173,219`、`PortalVisitDetail.vue:110,132,133`、`TimesheetFill.vue:179,184,530`、`DocumentCenter.vue:634` 等），英文模式下这些位置渲染中文标点。② `stripComments` 删多行注释时连带删换行，导致 **115 个文件的报错行号偏移**（最严重 `api/admin.ts` 偏 22 行）——真出现违规时开发者会改错行 | ① 正则补 CJK 标点与全角区间；② `stripComments` 保留换行 |
| P1-75 | `frontend/vite.config.ts:29-33` | **Element Plus 全量落进入口 chunk**：实测首屏 `index-*.js` 960.5KB（gzip 316KB）+ `vendor-vue` 218KB + `vendor-icons` 60KB + CSS 296KB ≈ **1238KB**。入口内含 `ElTableColumn`/`ElPopconfirm`/`async-validator` 指纹。根因：`src/plugins/element-plus.ts:9-67` 从 `'element-plus'` 根导入 57 个组件，全仓 `unplugin\|components.d.ts\|auto-import` **零命中**。`chunkSizeWarningLimit: 700` 被打穿 | `manualChunks` 加 `'vendor-element': ['element-plus']`（**一行**）；再评估 `unplugin-vue-components` 自动按需 |

### 工程化、测试与部署

| # | 位置 | 问题 | 修复 |
|---|---|---|---|
| P1-76 | `maintenance/service.py:306` + `deploy/` | **自动备份默认关闭，且无种子、无文档提示**：`backup.enabled` 键全仓无种子（`backend/app/seeds/` 零命中），`deploy/DEPLOY.md` 也从未提示开启。生产上线若无人手动进「数据维护」页打开，**备份一次都不会跑** | 种子写 `backup.enabled=1` + `backup.retention`；DEPLOY.md 加「上线必做」清单 |
| P1-77 | `deploy/docker-compose.yml:69,89-93` + `maintenance/backup.py:156,163-171,93-101` | ① `mysql-data`/`uploads`/`backups`/`audit-anchor` 四个**匿名命名卷**同盘同故障域——`docker compose down -v` 或宿主机磁盘损坏 → 数据库、附件、审计锚点同时消失。② `DEPLOY.md:28` 仅一句"恢复时必须同时保留两类文件"，**无任何命令**。③ meta 只有 size，**无 sha256/行数校验**。④ dump → 打包文件**非原子**，窗口内上传的附件恢复后成死链。⑤ 未加 `--routines --events` | 备份改 bind mount 到独立磁盘 + rclone/rsync 异地；meta 加 checksum；补 restore 手册与**季度演练** |
| P1-78 | `backend/tests/conftest.py:44` + 迁移链 | **52 处索引漂移，测试架构上永远发现不了**：conftest 用 `Base.metadata.create_all`，不跑 alembic（`grep alembic tests/` 零命中）；CI 的 `alembic upgrade head`（`ci.yml:73`）打在 `bizsys` 库，pytest 打的是 `bizsys_test`。按链序重放 50 个 `upgrade()` 与 metadata（129 表/2413 列/491 索引）比对：表与列完全一致，**漂移全在索引**——27 个模型索引迁移从未创建（`kb_*` 15 个、`saf_*` 3 个单号、`ast_asset.custodian_id`、`prd_schedule.resource_id`、`sales_quotation.quote_no`、`sys_recycle_bin.status` 等），25 个迁移索引模型未声明（`vis_*` 21 个、`prj_project` 2 个、`saf_*` 3 个**命名冲突**：迁移建 `ux_saf_*` 唯一索引，模型 `safety/models.py:25,47,67` 期望 `ix_saf_*`）。**下次 autogenerate 会 DROP 唯一索引再重建，期间唯一约束失效** | CI 加 `uv run alembic check`（空库 upgrade 后与 metadata 比对）作为门禁；先补一个手写迁移把 52 处对齐 |
| P1-79 | `backend/tests/test_zz_purge.py:26,65-92,105,119-137` | **断言失败会静默损坏后续全部审批用例**：该用例清空全库、删非 admin 用户、重置 `sys_number_seq`，随后重跑种子并**手工重写** `approval_node.approver_value`。`:65`–`:92` 任一断言失败 → 重种子与重指向都不执行 → 保留集里的审批节点永久指向已删用户 id，下一轮 conftest 的幂等种子修不回来。全文无 try/finally | 包 `try/finally`，或改成不依赖前置状态（自建流程定义） |
| P1-80 | `.github/workflows/ci.yml:67,73-79` + `tests/test_changelog.py:52-70` | ① `uv sync` **非 `--frozen`**（uv.lock 漂移不会让 CI 失败）。② `test_changelog.py` 只断言 package.json 与 pyproject.toml，**漏 `backend/uv.lock`**（CLAUDE.md 明写否则 `uv sync --frozen` 失败）。③ `pytest-cov>=6.0` 已在 dev 依赖但 `addopts="-q"` 从未启用 → **无覆盖率度量、无门槛**。④ 全文件无 `timeout-minutes`、无 `concurrency`、无 `permissions:`；actions 均未钉 SHA；无安全扫描/依赖漏洞扫描/镜像构建验证/E2E；无 pre-commit/husky | 逐项补齐；至少先加 `--frozen`、`pytest --cov` + 门槛、`timeout-minutes`、`permissions: contents: read` |
| P1-81 | `deploy/docker-compose.yml:42-76` | **backend 无 healthcheck，健康端点形同虚设**：`main.py:75-96` 的 `/api/v1/health` 已实现 db/redis 探测，但 compose 里 backend 服务没有 healthcheck，frontend `depends_on: - backend`（`:86-87`）无 `condition`。backend 挂死或 DB 断连时 nginx 继续转发 → 全站 502 | 加 healthcheck 探 `/api/v1/health`，frontend 改 `condition: service_healthy` |
| P1-82 | `deploy/backend.Dockerfile:24` | **迁移与启动耦合，失败即无限重启**：`alembic upgrade head && python -m app.seeds.init_data && uvicorn ...` 同一 CMD。迁移失败 → 容器退出 → `restart: unless-stopped` 无限重启循环，站点持续不可用；多副本时并发 `alembic upgrade` 竞态。DEPLOY.md 无 `alembic downgrade` 指引 | 迁移拆成 `docker compose run --rm backend alembic upgrade head` 前置步骤 |
| P1-83 | `deploy/docker-compose.yml` 全文 | **无日志轮转、无资源限制**：无 `logging:` 段 → json-file 无 max-size，长期运行撑爆 `/var/lib/docker`；无 `mem_limit`/`cpus`，mysqldump 大库 + MySQL 缓冲池可 OOM 拖垮整机 | 四服务统一 `logging: {driver: json-file, options: {max-size: 50m, max-file: 5}}` + `deploy.resources` |
| P1-84 | 五个新模块 HTTP 层零测试（按 URL 前缀统计） | `safety`（22 端点，`safety/router.py:143-615`）、`equipment`（14，`asset/equipment_router.py:238-765`）、`workapply`（6，`oa/workapply_router.py:104-249`）、`capacity`（2，`production/capacity_router.py:534,554`）、`revenue`（3，`sales/revenue_router.py:669-691`）。含 `POST /equipment-alerts/scan` 的**幂等**口径、`ast_equipment` 缺失的 SAVEPOINT 降级、`biz_block` 三口径同桶、"撤销仅申请人本人"——全是 CLAUDE.md 明写的行为，**全部无测试** | 各补一组 HTTP 层测试 |
| P1-85 | 并发与竞态几乎零覆盖 | 全仓仅 1 个并发测试（`test_numbering.py:113`，5 线程×10）。零覆盖：或签并发审批、**withdraw 竞态**、`apply_result` 幂等（`registry.py:525` 全 tests/ 零引用）、审计链并发写、`70001 APPROVAL_NO_TODO` 全仓零出现。公式 `_sum_of_column`/`_hours_of`/`_extract_aggregates` 全 tests/ 零引用，而 CLAUDE.md 明写前后端公式语义必须一致 | 补 3 个并发用例（对应 P1-18/P1-19/P1-53）+ 公式真值表测试 |
| P1-86 | `backend/app/seeds/wecom_templates.py:1078-1080` | 单模板失败**回滚整批**、静默半成品：`import_templates` 是一个事务（`init_data.py:2923` 才 commit），单模板失败调 `db.rollback()` 会回滚掉本次已导入的第 1..N-1 个模板，随后 `main()` 提交剩余部分并仍打印 "seed ok" | 改 `db.begin_nested()`（SAVEPOINT） |
| P1-87 | `frontend/src/api/http.test.ts`（52 行） | **核心 HTTP 层实际零测试**：只测 `getAccessToken/setTokens/clearTokens` 四个存储函数的分档。`http.ts:106-225` 的 **refresh 单飞、20001 重放、blob 下载与 content-disposition 文件名解析、`toQuery` 的 filters/range 展开**全部零测试——而 CLAUDE.md 记录过"只存 access token 导致下一轮续期 401 被踢回登录页"的真实故障。`useListPage`、`router/guards.ts`、`ApprovalActionbar`、`ResponsiveTable`/`ListTable`（`#cell` 槽静默失效那个坑）、`portalHttp` 同样零测试 | 优先补 `http.ts` 的 refresh 单飞 / 20001 重放 / blob 解析三组 |
| P1-88 | `seeds/init_data.py:2036,2053,2073,2102,2117` + `wecom_org.py:42` | **10 个演示账号 + 40 个 mock 账号随镜像上线**：`admin/Admin@123456` + `manager1…security1` 全部 `Test@123456`（mock 账号 `Mock@123456`）。`deploy/DEPLOY.md:70-78` 只列了 3 个。无任何机制阻止上线；`_seed_admin` 还会补回被删除的 UserRole 绑定 | 生产环境跳过演示/mock 账号种子（`ENV=prod` 时不 seed 或 seed 后强制改密）；DEPLOY.md 列全 |
| P1-89 | `deploy/nginx.conf:1-29` | **零安全响应头、无压缩**：无 HSTS / X-Frame-Options / CSP / X-Content-Type-Options / `server_tokens off`，无 gzip/brotli。缺 `X-Forwarded-Proto`。（已核查正确：uploads 未暴露为静态 location；`proxy_pass` 无 URI 保留 `/api/v1` 前缀；`X-Forwarded-For` 追加语义正确；`proxy_read_timeout 300s`、`client_max_body_size 50m` 已设） | 补安全头 + gzip + `X-Forwarded-Proto` |
| P1-90 | `.github/workflows/` | **无发布自动化与 E2E**：只有 `ci.yml`，无 tag→版本→镜像→部署链路，无回滚方案，无 Playwright/Cypress。跨端契约（前端类型 vs 后端 schema、错误码镜像、i18n）目前只靠 `vue-tsc` + `i18n:check` 两个静态检查兜底，**运行时契约无守卫** | 加 tag 触发的镜像构建 + 部署 workflow；至少加一组 Playwright 冒烟测试（登录 → 列表 → 提交审批） |

---

## 四、P2 — 中（一个季度内）

### 安全

- `knowledge/router.py:397/431/981` — 上传先 `file.file.read()` 全文入内存再由 `store_file` 校验大小，并发大文件可耗尽 worker 内存。**全仓 20 处**（`contract/router.py:451/563/599`、`crm/router.py:326/624`、`knowledge/router.py:397/431/518/981`、`report/router.py:237`、`finance/router.py:686`、`task/router.py:782/965` 等），`upload_max_mb` 默认 50MB → 每次上传先分配 50MB；`knowledge/router.py:431` 批量上传更会**同时**持有多份。修复：分块读（64KB）+ 累计超限即中断。
- `oa/attachments.py:62-64` — `MAGIC` 只覆盖 8 种扩展名，`doc/docx/xls/xlsx` 的 `magic=None` **完全跳过内容校验**。任意内容改名为 `.docx` 即可上传。修复：用 `python-docx`/`openpyxl` 试解析，或至少校验 ZIP 魔数 + OOXML 结构。
- `auth/router.py:145` — `GET /auth/avatar/{uid}` 免鉴权且 uid 可枚举 → 头像批量抓取 + 用户存在性枚举。修复：改签名 URL 或要求登录。
- `admin/router.py:75 / 474 / 1106` — 用户下拉、部门成员、字典项仅需登录即可读全量组织架构，无权限码可收敛。
- `knowledge/service.py:1093/1110` — 分享 access token 存 `kb_link_token:{token}` 单键，**第二人验证会覆盖第一人**；比较用 `!=` 非常量时间。修复：键带手机号哈希 + `hmac.compare_digest`。
- `auth/wecom.py:41` — 未鉴权的 `redirect_uri` 任意指定并透传进企微扫码 URL；该端点每次写 Redis。修复：加域名白名单。
- `main.py:75` — `/api/v1/health` 免鉴权回显 DB/Redis 连通细节与版本号。
- `admin/router.py:850-856` — `POST /audit-logs/anchor` 写文件却只要 `admin:audit:list`（**读权限**）。
- `services/excel.py:19-22` — `_safe_cell` 已挡 `= + - @` 且 `lstrip()`，但未处理前导 `\t`/`\r`（Excel 会忽略后按公式解析）。
- `common/filters.py:62` — `q` 直接进 `like(f"%{q}%")`，`%`/`_` 未转义（通配符探测，非注入，`q=%` 全表扫描）、无长度上限；`:105` `getattr(model, col_name)` 缺 `hasattr` 守卫，`sort_cols` 传了模型上不存在的列会 500。
- `backup.py:30-33` — 备份目录 `backup.dir` 可被任意指定，管理员可把备份写到容器内任意路径。修复：白名单校验。

### 后端架构

- `common/events.py` / `core/deps.py:11,13` / `common/notify.py:10-11` — `core` 反向依赖 `app.modules.auth.models.User`，`SUPER_ROLE="super"` 是业务规则；`common/notify.py` 同样直连 admin/auth 模型且未在架构约定中登记。`core`/`common` 声称不含业务知识，实际依赖方向已反转。
- `services/ai.py:177-214` vs `:230-242` — `log_usage`（同事务、随业务回滚丢失）与 `_write_log`（独立 session、不丢）两套并存；`sales/service.py:825` 走前者、网关走后者 → **AI 用量审计口径不一致**。
- `core/security.py:53` 与 `core/crypto.py:27` — 各自实现同一个 `sha256("bizsys:<domain>:<secret>")` 派生（`signature._key()` 恒等于 `crypto.derive_key("evidence-signature")`），应复用 `derive_key`。
- `core/deps.py:47-49` — `user_perms()` docstring 称"带 token 缓存 + 数据库兜底刷新"，实际只有 `return set(user.perm_codes)`，且**全仓无调用**：死代码 + 误导性注释（并见 P1-52）。
- `hr/ai_prefill.py:17` — 跨文件 import 私有函数 `_check_date` / `_fillable_task`。
- `asset/service.py:69-74` — `next_asset_no` 逐号试探：每轮重取 `FOR UPDATE` 行锁 + 一次 SELECT，计数器落后 ≥100 就直接抛 `ADMIN_NUMBER_CONFLICT`。修复：一次性 `SELECT MAX` 定位后把计数器推到该值。
- `oa/service.py:1307,1335,1359,1413,1451` — 只返回 `{items,total}` 缺 `page`/`size`，而 `oa/router.py:117-118` 确实接收了这两个参数（分页契约唯一形状不一致处）。
- `task/router.py:935` — `list_progress` 返回裸 list，非 `{items,total,page,size}`。
- `oa/service.py:987-998,1673-1696` — `my_instances`/`admin_instances` 手写过滤，管理端参数名用 `keyword` 而非 `q`，不支持 `filters[]`/`range[]`。
- `knowledge/router.py:670`、`oa/attachments.py:139`、`oa/record_sets.py:192` — 直接赋 `deleted=1`，**未走 `recycle.soft_delete`**，不进回收站、不可恢复。
- `production/capacity_router.py:254-259` — 排程行给了 `resource_code` 但台账查不到时仍 fall through 到按名称匹配，与本文件 `:250` docstring"给了编号但查不到 → 按未登记设备处理（不猜）"矛盾，会把工时误记到同名台账设备上。
- `visitor/router.py:454` — 遗留审批链与流程引擎并存：守卫仅在 `v.flow_instance_id` 有值时生效，内部创建的访客单在流程启用时仍可走遗留链审批，绕过已配置流程（违背 ADR-0004 单一引擎意图）。
- `seeds/safety_seed.py:22,26,30` + `equipment_seed.py:304` — 查询未带 `deleted == 0`，演示数据被软删后重跑种子会命中已删行、跳过重建。
- `oa/record_sets.py:102-107` — 软删未走 `recycle.track`，与 B11「所有删除动作都有回收体系」不符。
- `approval/registry.py:120 / :132 / :123-130` — ① `sales_quotation` 的 `doc_no_field="quotation_no"`，模型字段实为 `quote_no`（`sales/models.py:44`）。② `invoice` 的 `model_path=Invoice`，但 `finance/router.py:531` 传的 `biz_id=s.id` 是 **Settlement 的 id**（因 `managed=False` 暂不触发，一旦改托管就会 `db.get(Invoice, settlement_id)` 取错行）。③ `settlement` 沿用默认 `submit_from=("draft","rejected")` 是**死配置**——结算单真实状态集是 `pending/approving/invoicing/invoiced/paid`，从不出现 `draft`；`capabilities_out` 会把这套错误口径下发给前端。
- `approval/registry.py:110,119` — `submit_perm` 声明 `report:report:submit` / `sales:quotation:submit`，而种子/路由/前端用 `report:submit` / `sales:quote:submit`——该字段会下发到 `flow-capabilities` 的 `submitPerm`，任何据此判断的调用方会拿到不存在的权限码。
- 错误码镜像：`frontend/src/api/types.ts` 的 8 个 `*_ERR` 常量共 47 个码**全仓零 import（100% 死代码）**，后端 146 个码里 99 个未镜像；实际生效的只有 `http.ts` 里硬编码的 `20001`/`20007`/`96004`。**CLAUDE.md「新增错误码必须两侧登记」目前零强制价值。**

### 业务逻辑

- `asset/bom_router.py:338-362` — `update_bom` 调了 `check_version` 却**从不 `version += 1`**。全域 16 个 update 端点里唯一一个，乐观锁永久失效，并发编辑互相覆盖。
- `procurement/tender_router.py:853` — `f"{p.username[:50]}#del{p.id}"`，`username` 是 `String(64)`，id ≥ 10 位时溢出（需确认 id 量级）。

### 性能

- 列表出参 N+1（模式一致，改动小收益大）：`hr/employee.py:79-103`（`employee_out` 每行 3 次 `db.get`，`employee_router.py:203` size≤200 → 600 次；`:269` 导出 `size=100_000` → **30 万次**）、`hr/org.py:127-133`（`position_out` 每行 4 次）、`approval/service.py:228-230`（「我发起的」每行 2 次，而同函数 `:235` 的 `_view_states` **已是批量**——典型漏批量化）、`oa/service.py:924-935`（`instance_item` 每行 2 次）。修复：统一改成 `IN` 预取 id→name 映射（同 `finance/router.py:108`、`hr/org.py:51` 已有正确写法）。
- 看板/统计全表拉进 Python 聚合：`production/capacity_router.py:323-333`（全量 `prd_schedule` + `:161-179` 整张 `ast_equipment`，`:359-372` 与 `:471-487` **遍历两遍**；`:569-573` 单设备下钻先重建整个看板）、`sales/revenue_router.py:316-328,339-355`（两条**不受 `from/to` 约束**的全表扫描）、`oa/service.py:1146-1172`（`GET /oa/stats` 全量 `oa_instance` 含 `form_data` TEXT 载入后 Python 聚合两遍）。修复模板：`aicenter/service.py:87-172` 已是纯 SQL `COUNT/SUM/AVG` + `GROUP BY`，照此改写。
- `auth/service.py:171-177` — Redis `refresh:user:{uid}` **永不过期（内存泄漏）**：`sadd` 建键后 `ttl()` 返回 `-1`，而守卫 `if cur == -2 or (cur != -1 and cur < ttl)` 对 `-1` **显式跳过** → `expire` 永不执行。每个登录过的用户留一个永久 set，且每次登录追加成员。修复：`if cur == -2 or cur < ttl: r.expire(index, ttl)`。
- 296 个 `*_id` 关联列只有 37 个 `ForeignKey`；全仓 **0 个 `CheckConstraint`**。约 87% 的关联列靠应用层保证完整性 → 孤儿数据 + 无法用 DB 兜底。金额/数量/状态列无任何 `CHECK`，脏值（负数量、非法状态串）可入库。
- TEXT/JSON 列进入 WHERE/排序：`approval/condition.py` 按 `instance.variables`（Text JSON）路由条件节点——条件评估无法下推 SQL；`oa_instance.form_data`、`hr_authorization.scope_json` 同理。
- 软删表唯一键漏 `deleted`（65 个唯一对象中 58 个不含）：最硬一处 `oa_record` 的 `uq_oa_record_owner_code(set_id, owner_user_id, row_code)`（`oa/models.py:93` / `ni2b3c4d5e6:68`）**不含 deleted**，而 `oa/record_sets.py:192` 写 `deleted = 1` → 同 set+owner 的同 `row_code` 软删后**再也无法重建**（同文件 `:106` 对 `oa_record_set` 用了正确的 `deleted=row.id`）。另：写 `deleted = <自身 id>` 实际是 **4 处**（CLAUDE.md 记 3 处）：`hr/service.py:201`、`oa/service.py:1665`、`sales/service.py:201`、**`oa/record_sets.py:106`（漏记）**。
- `pagination.py:9` — `PAGE_MAX = 10**9`，`?page=1000000000&size=200` → `OFFSET 2e11`，MySQL 会全表扫描后丢弃（不报错，只挂住）。修复：改 `PAGE_MAX = 100000` 或 keyset 分页。
- 前端：counts 挂载时发两次 + 切页签必重拉 —— `onMounted(() => void loadCounts())` 与 `useListPage({ onLoaded: () => void loadCounts() })` 并存 → 挂载即 2 次（`task/pages/TaskList.vue:81`+`:61`、`finance/pages/SettlementList.vue:66`+`:83`、`procurement/pages/StockOrderList.vue:84`+`:109`、`asset/pages/FixedAssetList.vue:83`+`:109`、`asset/pages/InventoryItemList.vue:78`+`:104` 等约 30 处）。叠加 `useListPage.ts:156-162` 的 `onActivated` 每次 KeepAlive 重入都 `load()` → **切一次标签页 = list + counts 两个请求**，counts 全程无缓存。修复：删掉 `onMounted(loadCounts)`；counts 加模块级 30s 缓存。
- 前端：`composables/useDict.ts:17-26` 缺 in-flight 去重 —— `:64` 在 setup 阶段无条件 `void reload()`；同屏两个组件要同一字典类型 → 并发 2 个相同请求（`crm/pages/CustomerList.vue:180` + `crm/components/CustomerDetailDrawer.vue:61`）。加 pending Promise Map。
- 前端：**全站零虚拟滚动**（grep `virtual|useVirtualList|Virtualized` 全仓 0 命中）。`components/common/ResponsiveTable.vue:120-148` 窄屏卡片模式 `v-for="row in props.data"` 渲染**全部**行；`admin/pages/DeptList.vue:167`、`admin/pages/MenuList.vue:272` 是 `default-expand-all` 全展开树；`task/pages/TaskList.vue:101-107` 甘特一次拉 `size: 200` 全量渲染。修复：树改 `el-tree-v2`；大列表改 `el-table-v2`。
- 多 worker 下进程内缓存陈旧：见 P1-33。

### 前端

- `frontend/src/modules/admin/pages/Maintenance.vue:25` — `defineOptions({name:'AdminMaintenance'})` 与文件名不符。路由从 `componentKey="admin/Maintenance"` 推出 `componentName='Maintenance'`，`TabWorkspace.vue:10-11,54` 的 `:include` 按组件自身 name 匹配 → **该页 KeepAlive 永久失效**，切回标签丢表单与滚动。改成 `'Maintenance'` 即可（全仓唯一一处不匹配，其余 47 个页面均一致）。
- `frontend/src/stores/*` 全域无 `storage` 事件监听（grep `addEventListener('storage'` = 0 命中）。A 标签登出后 B 标签仍显示已登录 UI，直到下一次请求 401 才被 `handleAuthFailure` 整页 `location.href='/login'` —— **B 标签正在填的表单直接丢失**。主题/语言切换也不同步。修复：`AppShell` 里监听 `storage`。
- `frontend/src/modules/oa/formLogic.ts:356-357`（`Math.round`）与 `backend/app/modules/oa/service.py:189`（银行家舍入）、`MoneyField.vue:39,47` 与 `service.py:284` 口径不同 — **金额两端可差 1 分**；`MoneyField.vue:26` 用 `?? 1` 把 `exchange_rate: null` 当 1，后端 `float(None)` 抛错后不写 `rmb_amount`。后果：表单预览金额与保存后服务端重算值不一致。同类：`ContractDetail.vue:156,168`（`contractAmount - paidTotal`）、`QuotationPreview.vue:40`/`QuotationEdit.vue:59`（`reduce(s + qty*unitPrice)`）与后端 `sales/service.py:298,312` 的 `Decimal.quantize` 口径不同 → 预览合计与保存后 `totalAmount` 差 1 分。
- `frontend/src/api/types.ts:565,984` — `amount: number | string`，但 `contract/router.py:81,290` 空值输出 `null`；现有 `?? 0` 兜底成死代码，新页面直接 `.toFixed()` 会崩。改 `number | null`。
- `frontend/src/api/types.ts:3821,3822` — 声明 `HrAuthorization[]`/`HrDelegate[]`，但 `hr/employee_router.py:308-320,327-341` 只下发 8/29 与 10/16 字段 → `authTypeText`(`types.ts:3539`)、`statusText`(`:3550`) **恒空白**。改用 `Pick<>` brief 类型或后端补字段。
- `frontend/src/modules/task/components/TaskProcessPanel.vue:233,285` 与 `production/pages/ScheduleBoard.vue:285-286` — `new Date(naive本地串).toISOString().slice(0,19)`：后端全仓无 `utcnow`/`tzinfo`（已 grep 确认），输出 naive 本地串；前端按本地解析→转 UTC→截掉 `Z` → **东八区整体早 8 小时落库**。直接传原串。
- `frontend/src/composables/useListPage.ts` 缺 `loadCounts`，**47 个页面各自手写同一段且口径已分叉** —— `admin/pages/UserList.vue:43-52` 与 `task/pages/TaskList.vue:65-74` 逐字相同（累加求 all），`asset/pages/MaterialList.vue:63` 用 `data.all`。后果：「全部」页签计数口径不一致。修复：在 `useListPage` 增 `loadCounts(fetcher)` 并统一 all 口径。
- **422 字段级错误无法定位** —— 全仓 `src/` 对 `response.data.detail` / `status === 422` 的读取 **0 处**；后端 `core/exceptions.py:38-46` 把 `exc.errors()[:5]` 用 `"; "` 拍平成一个字符串、`data=None`，**字段数组在服务端即被销毁，第 6 个起的错误静默丢弃**。用户只看到一条 `formId: Input should be a valid integer; data: Field required`。需两端同时改。
- **90 处裸 `<el-table>`（47 文件）窄屏无卡片降级** —— 均为详情页页签/抽屉内嵌表（`crm/components/CustomerDetailDrawer.vue` 8 个、`hr/pages/StaffList.vue` 5 个、`contract/pages/ContractDetail.vue` 5 个），非服务端分页主列表，但 <768px 上是横向滚动桌面表。改 `<ResponsiveTable :show-pagination="false">`。另有 4 处**全列固定 `width`**（`asset/pages/EquipmentList.vue:1348-1373` 5 列合计 500px、`hr/pages/StaffList.vue:800/810/821`）右侧留大片空白——`ListTable.vue:44-51` 有兜底，裸表没有。
- **无障碍覆盖稀薄** —— `aria-label` 全仓仅 79 处 / 28 文件（集中在 layout 与 OA 组件），业务列表页与图标按钮基本裸奔。图标按钮（`ActionBar`、表格行操作、抽屉关闭）无 accessible name，屏幕阅读器只念「按钮」。
- `frontend/src/modules/oa/components/FormDesigner.vue:529-542` — 6 处 `(selectedField!.props!.serial as any)`，`props.serial` 可选；存量表单无 `serial` 时 `undefined.prefix = $event` 抛错。`sales/pages/QuotationEdit.vue:238`、`sales/components/QuotationDetailDrawer.vue:84` 的 `JSON.parse(d.aiMeta)` 在后端存空串时抛 `SyntaxError`。
- `frontend/tsconfig.node.json` **未被 typecheck 覆盖** —— `package.json:8,11` 只传 `-p tsconfig.app.json`；`vite.config.ts` 与 `scripts/*.mjs`（即 i18n:check / scan:literal / scan:colors **四道 CI 门禁脚本本身**）从不类型检查。`eslint.config.js:10,30` 用 `tseslint.configs.recommended`（非 type-checked）且关闭 `no-explicit-any` —— 这正是 227 处强转长期未被发现的原因。
- `frontend/src/i18n.ts:110-111` — `missingWarn:false` + `fallbackWarn:false`；叠加 `scripts/i18n-check.mjs:43-46` **只比键集不比值** → 4 个 en-US 空串键（`common.table.pageUnit`、`common.unit.item/record/count`）完全不可见，坏译文静默回落中文且无告警。
- **i18n 键膨胀** —— 652 个「同值多键」簇，涉及 2061/4877 键（**42%**）；`状态` 一个概念 46 个键 / 6 种叶名。`portal.portal.*` 双层嵌套已扩散到 **6 个命名空间**（实测调用点 `portal.portal.*` 321、`task.task.*` 190、`approval.approval.*` 120、`contract.contract.*` 96、`report.report.*` 77、`asset.asset.*` 57，合计约 861 处）——CLAUDE.md 只写了 portal，新人照文档写 `approval.timeline` 必然取不到值。

### 工程化

- **CLAUDE.md 6 处失效引用**（直接误导 AI 辅助开发）：`:396` 声称 `visitor/qr.py::credential_qr_svg()` — **该函数不存在**，实际是 `credential_payload()`(`qr.py:16`) + `qr_svg()`(`qr.py:22`)，照此调用必报错；`:70`「共 21 个域」实际 24 个（漏 `knowledge`/`recycle`/`safety`，而后文又详述了这三个）；`:339`「116 张表」实际 122；`:369`「13 处已替换」实际 19 处；`:621`「只有纯函数单测」并只列 7 个文件，实际 14 个且含 `createApp().mount()` 组件挂载；`:93` 自定「错误码必须双侧登记」，但点名的 **70005/70006 只在 `backend/app/core/response.py`，`frontend/src/api/types.ts` 无**。（已核查无误：约 130 条文件路径全部存在；13 个具名迁移存在且 head 确为 `nj2b3c4d5e6`；`BINDINGS`=19、`EVENT_CATALOG`=9、`FIELD_TYPES`=35、`GENERAL_OPTIONS`=10 键、`deleted=self.id` 恰好 3 处。）
- **`docs/api-contract.md` 漂移 8 处 + 覆盖缺口**：`:1790` 称 `GET /knowledge/settings` 需 `knowledge:setting:list`，实际 `Depends(get_current_user)`（`knowledge/router.py:817`）——权限码已 seed 却无人可执行，任意登录用户可读上传策略；`:1793`「不传该键=保持不变」实际 `knowledge/schemas.py:84` 默认 `[]` 且 `router.py:836` 无条件写入，`PUT {maxMb:50}` 会静默放宽允许格式；`:1021`/`:1342`「17 类单据」「18 条 BINDINGS」实际 19；`:2037-2044` 隐患接口文档称仅需 `safety:inspection:list`，实际 `require_any_perm`；`:2267,2269` 称设备下钻支持 `workshop`/`category`，实际 `capacity_router.py:554` 只接受 `from`/`to`（参数静默忽略）。零覆盖前缀 `/integration`；OA 管理面整套（`oa/router.py:338-606`）未文档化。
- **`docs/compliance-baseline.md` 5 处夸大**：`:41`「字段级记录 ✅ 已落地」作为平台级控制，实际 `field_name=` 仅 25 处且全在 `hr/`，其余约 310 处 `audit()` 只写 `detail`；`:79` 称签名动作写字段级审计且 `strict=True`，实际报告用章（`report/router.py:339-346`）与 NDA 签署（`visitor/router.py:944-953`）无字段级列、无 `strict`，审计写失败被静默吞掉；`:278` 称审计表 UPDATE/DELETE 被触发器拦截，触发器只在 `sys_audit_log`（`n8a2b3c4d5e6:171,176`），`vis_access_log`/`vis_nda`/`kb_link_log`/`sys_audit_failure` 4 张留存表中 3 张无触发器；`:26`「系统级写入仅限种子」实际 `report/service.py:358` 运行时写 `user_id=None`，不可归因行进入哈希链；**`:76` 仍写 `request.client.host`**，照此改会重新引入 CLAUDE.md 明令禁止的 TCP 对端 IP 缺陷。（诚实之处无需修：`:50`/`:240`/`:66` 已披露定期审阅机制未建、物理权限无对接。）
- `deploy/.env.example` **不存在**，`docs/README.md:59` 的「一键全栈」必然失败 —— `docker-compose.yml:6,31,53` 的 `MYSQL_ROOT_PASSWORD`/`JWT_SECRET` 为 `${VAR:?required}`，而 `deploy/.env` 被 gitignore 且无模板 → `docker compose up` 立即中止。`docs/README.md:60` 端口「8080/8000/3307/6379」与 `DEPLOY.md:7-12`（18080/18000/13307/16379）矛盾；`docs/README.md:7-8` 相对链接 404；`:72`「refresh 7d」实际 30 天/12 小时；`:51`「14 例」实际约 574 例。**仓库根无 `README.md`**。
- 镜像全 root + 浮动 tag + `.dockerignore` 未排除 PII：`backend.Dockerfile:2` `python:3.13-slim` 无 digest、无 `USER`（容器内 root 跑 uvicorn）、`:12` `pip install uv` 未钉版本；`frontend.Dockerfile:2,11` 同。根 `.dockerignore` 未列 `企业微信审批与组织数据技术文档.html`（532KB 含真实人员数据）、`portal.png`、`*.docx`、`backend/data`、`backend/backups`。（已验证不会进镜像层——两个 Dockerfile 都是白名单 COPY，`COPY CHANGELOG.md` 路径正确；但整个仓库根作为 build context 会打包上传 daemon。）另：`docker-compose.dev.yml:6,29` 与 prod **同名 container_name**（同机无法并存），且把 MySQL/Redis 绑 `0.0.0.0`、密码硬编码 `bizsys123`。
- `backend/alembic/env.py:49,62` — 无 `compare_server_default=True`，只设 `compare_type=True`，autogenerate 看不到 server_default 漂移，而本仓大量迁移用 server_default。`alembic.ini` 也无 `file_template`，新自动生成迁移的文件名会与 45 个手写迁移的 `nXa2b3c4d5e6_*` 约定不一致。
- `backend/alembic/versions/n8a2b3c4d5e6_audit_chain_evidence.py:182-233` — **破坏性 downgrade**：DROP 两个只追加触发器、删 9 个哈希链列、把 `create_time` 从 `DATETIME(3)` 退回 `DATETIME`（按 CLAUDE.md 会让 `row_hash` 整链重算必然 `row_hash_mismatch`）。建议 downgrade 顶部加 `raise NotImplementedError` 或显式「禁止生产回滚」注释。
- **空壳与名实不符测试**：`test_batch_d_sort.py:104,112,117` 函数体**零 assert**，还故意传 `sort=bogus:desc` 只验不 5xx；`:131 test_export_follows_sort` 名为「导出与列表同语义」却只断言 200；`test_tender.py:147` 零 assert；`test_login_security.py:91` 循环内 5 次验证码错误返回值不断言；`test_asset_stock.py:459` 仅 `assert r["code"] != 0`（500 也能过）；`test_b2_selfservice.py:294 test_portal_token_cannot_access_internal_api` **名实不符**——`:299` 改用 `admin_headers` 打内部接口并断言成功。`test_settings.py:44` 断言 `siteName == "bizSys 测试站"`，该值只由同文件 `:15` 写入 → 单独跑必失败；`test_numbering.py:22,40,67,173` 用 `datetime.now()` 拼日期，跨午夜即 flaky。
- `frontend/package.json` — **双 vite 共存**：`pnpm-lock.yaml:1898,1926` 构建用 `vite@6.4.4`，`vitest@2.1.8` 拉进 `vite@5.0.0`。vitest 2.1 早于 vite 6，内嵌在 `vite.config.ts` 的 vitest 配置由 vite 5 解析，与构建链不一致。建议升 `vitest ^3`。后端 10 个直接依赖只有下界无上界（`backend/pyproject.toml:9,11,14-16,18,19,21-23`），且 `openpyxl 3.1.5`/`httpx 0.28.1`/`pypdf 7.0.1`/`python-docx 1.2.0`/`segno 1.6.6` 解析值正好等于下界 → lock 长期未刷新。
- `docker-compose.yml:55` — `CORS_ORIGINS` 默认 `http://localhost:8080` 与 DEPLOY.md 的 18080 不符（同源访问用不到，但默认值误导）。

---

## 五、P3 — 低（顺手修）

**安全**：`knowledge/service.py` 分享令牌单键覆盖 + 非常量时间比较（见 P2）；`auth/wecom.py:41` redirect_uri 白名单；`main.py:75` health 回显；`admin/router.py:850` anchor 写权限；`services/excel.py` CSV 注入 `\t`/`\r`；`common/filters.py:62` 通配符转义；`backup.py:30` 目录白名单。

**性能**：`core/crypto.py:18 derive_key` / `core/signature.py:52 _key()` 未缓存（每条审计行重算一次 sha256，加 `@lru_cache`）；`frontend/dist` 累积 130MB / 6611 个 JS（混着约 12 次历史构建，`FlowGraphViewer-*.js` 有 48 个副本）——发布前清空；`frontend/tsconfig.app.json:17` 无 `incremental`（`package.json:8,11` 直接 `vue-tsc -p tsconfig.app.json` 绕过 `tsconfig.json:3` 的 references → 每次全量重查 4315 行 `api/types.ts` + 85.7k 行源码；`:11` 的 `noUncheckedIndexedAccess: true` 是该规模下最贵的单项）；`frontend/src/stores/tabs.ts:49-55` 滚动持久化节流是**前沿触发**（`if (persistTimer) return` 丢弃 300ms 窗口内最后一次 `scrollTop`，恢复位置偏小）且每次滚动都序列化 sessionStorage；6 个图表页只清 `onBeforeUnmount`、**无 `onDeactivated`**（`admin/pages/AiUsage.vue:164-167`、`sales/pages/RevenueBoard.vue:275-278`、`production/pages/CapacityBoard.vue:268-271`、`oa/components/StatsPanel.vue:126-129`、`task/components/TaskGantt.vue:225`、`project/components/ProjectGantt.vue:252`、`production/components/ScheduleGantt.vue:212`）——上限由 `stores/tabs.ts:19 MAX_TABS=15` 兜住，属**有界**而非泄漏；6 个列表级页面用裸 `<el-table>` 绕过 `ResponsiveTable`（`sales/pages/QuoteTemplateList.vue:146` 本地全量过滤无分页、`admin/pages/FlowDefList.vue:498`、`NumberRuleList.vue:271`、`DictList.vue:237`、`hr/pages/TimesheetStats.vue:194/208/219`）；两处定时器无卸载清理（`admin/pages/NumberRuleList.vue:186-193 previewTimer`、`layout/MobileDock.vue:29-44 pressTimer`）；列类型漂移 1 处（`vis_visit.host_dept_name`：模型 `visitor/models.py:58 String(64)` vs 迁移 `n3a2b3c4d5e6:81 String(128)`，生产库 VARCHAR(128)）；迁移有、模型未声明的索引 22 个（访客域 20 个 + `ix_prj_project_start_date/end_date`）——autogenerate 会尝试 drop。

**前端**：`api/http.ts:225-244` `download(config, fallbackName)` 的 `fallbackName` 是**死参数**（`parseBlobResponse` 无 content-disposition 时返回 `'export.xlsx'` 非空，`parsed.fileName || fallbackName` 永不取后者；`api/admin.ts:135,247`、`api/crm.ts:56` 传的 `'dicts.xlsx'`/`'depts.xlsx'`/`'customer-template.xlsx'` 全部无效——当前后端都设了 `Content-Disposition` 所以暂不触发）；`http.ts:168-175` + `:225-232` blob 响应被拦截器和 `download()` **解析两次**（`blob.text()` 读两遍大文件），且拦截器已 `notify` 并 reject，`download()` 里的 `notify` 分支不可达；`stores/tabs.ts:120-124` `close()` 在"关的是当前标签"时 `return true` **早于 `persist()`**，移除未落盘（靠随后导航的 `afterEach` → `openFromRoute` → `persist()` 兜住，掩盖了问题）；`stores/theme.ts:84-113` `applyFromPrefs` 自己调 `applyToDocument()`+`persistLocal()`，随后 `watch` 又调一遍 + `persistServer()` → 每次 `fetchMe()` 都可能多一次 PUT；硬编码动效 2 处（`layout/ContextPanel.vue:115` `transition: width 0.2s ease`、`modules/oa/pages/WorkApplyList.vue:497` `0.15s ease`，不受 `--bs-motion-*` 与 `prefers-reduced-motion` kill switch 覆盖）；裸 rgba 2 处（`components/flow/FlowChainNode.vue:125,131`，`scan-colors.mjs` 只匹配 hex 看不见）；弹窗裸 px 1 处（`layout/NavSortDialog.vue:60` `width="360px"`）；4 个 en-US 空串键当前无引用（需确认是计划删除还是待补译）。

---

## 六、巨型组件拆分方案（具体）

| 文件 | 行数 | 拆分方案 |
|---|---|---|
| `knowledge/pages/DocumentCenter.vue` | 1852 | 模板 `1275-1332` 上传弹窗、`1333-1363` 新建文件夹、`1364-1398` 分享链接、`1399-1413` 预览抽屉、`1414-1444` 版本抽屉（含 `loadVersions:739`/`submitVersion:753`/`doRollback:766`）、`1445-1505` 权限抽屉（含 `loadPermissions:801`/`addPermission:811`/`removePermission:840`）各自成子组件；抽 `useDriveNavigation.ts`（`historyIndex:105`/`canBack:106`/`canForward:107` + `applyLocation:109`/`navigate:118`/`goBack:125`/`goForward:132`/`goSpace:139`/`goFolder:143`/`goCategory:147`）、`useDocumentUpload.ts`（`uploadVisible:557`/`uploading:565`/`spaceOptions:567` + `openUpload:580`/`onSingleChange:591`/`onBatchChange:596`/`submitUpload:600`）、`useShareLink.ts`（`linkVisible:859`/`linkExpireDays:862`/`linkRequirePhone:863`/`linkResult:864` + `openLinkDialog:866`/`submitLink:875`/`copyLink:890`） |
| `asset/pages/EquipmentList.vue` | 1523 | `947-1130` 台账表单 / `1131-1215` 能耗登记 / `1216-1258` 预警登记 / `1259-1297` 预警处理 / `1298-1389` 详情抽屉（含 3 个裸 el-table）五个子组件 + `useEquipmentAlerts.ts`（`alertActions:430`/`onAlertAction:443`/`loadAlertCounts:372`/`scanAlerts:699`） |
| `safety/pages/InspectionList.vue` | 1485 | 三个页签 `881-936`/`939-1003`/`1006-1069` 各自成页 + 5 个弹窗 `1073-1163`/`1166-1273`/`1276-1332`/`1335-1356`/`1359-1385`；先抽零依赖纯函数 `useSafetyStatusMaps.ts`（10 个映射函数 `planStatusTag:108`~`hazardStatusLabel:151`）与 `useSafetyCounts.ts`（`loadPlanCounts:184`/`loadInspectionCounts:257`/`loadHazardCounts:332`） |
| `task/components/TaskDetailPanel.vue` | 1138 | 按页签拆子组件 + 抽 `useTaskDetail.ts` |
| `crm/components/CustomerDetailDrawer.vue` | 1023 | 8 个裸 el-table 各自成子组件（同时解决窄屏降级） |
| `api/types.ts` | 4315 | 按域拆成 `types/<域>.ts` + `types/index.ts` barrel；配合 `tsconfig` `incremental` 缓解类型检查耗时 |

---

## 七、行动清单

### 第 0 批 — 48 小时内（堵可被普通员工直接利用的洞）

| # | 事项 | 涉及文件 | 工作量 |
|---|---|---|---|
| 0.1 | 修任意文件读取：写入白名单 + 读取 `is_relative_to` 兜底 | `task/router.py:1021`、`task/service.py:366`、`task/schemas.py:133` | 0.5h |
| 0.2 | 删 `can_access_instance` 的 `approval:view` 分支，另设 `approval:view:all` | `approval/service.py:380`、`seeds/init_data.py` | 1h |
| 0.3 | 员工编辑：前端补 `userId`/`status`，后端改 `exclude_unset`，`EmployeeIn` 移除 `employ_status` | `hr/pages/StaffList.vue:268-327`、`hr/employee_router.py:474`、`hr/schemas.py:143` | 2h |
| 0.4 | OA 附件预览：`request<Blob>` 改 `http.request(...).data` | `frontend/src/api/oa.ts:46-48` | 0.2h |
| 0.5 | `X-Trace-Id` 加白名单校验（`^[0-9a-f]{16,32}$`） | `main.py:51` | 0.3h |
| 0.6 | 自动化面板 events key 加白名单 | `settings/automation.py:63-72` | 0.5h |
| 0.7 | 知识库文件夹外链补 `PERM_MANAGE`；`require_phone=0` 也发令牌 | `knowledge/router.py:777`、`knowledge/service.py:1103` | 2h |
| 0.8 | 知识库 `GET /links` 加 creator_id 过滤、token 仅创建者可见 | `knowledge/router.py:716-756` | 1h |
| 0.9 | 部门更新改 `exclude_unset`（避免静默清空负责人） | `admin/router.py:1082` | 0.5h |

### 第 1 批 — 两周内（合规闭环 + 数据正确性）

| # | 事项 | 涉及文件 | 工作量 |
|---|---|---|---|
| 1.1 | **密钥根分离**：审计链 / 签章 / PII 各自独立根密钥 + `key_version` 双密钥校验 | `core/crypto.py`、`core/signature.py`、`common/audit.py` | 2d |
| 1.2 | `_PURGE_TABLES` 移除 `HrAuthorizationEvent`/`LoginLog`/`ApprovalRecord`/`RecycleBin` | `maintenance/service.py` | 0.5h |
| 1.3 | 审计缺口可见化：`_note_failure` 独立 session + `write_failures` 递增 + `GET /admin/audit-failures` | `common/audit.py`、`admin/router.py` | 1d |
| 1.4 | 锚点自动写（备份后 + 定时）+ 移出备份包 + 目录移出 DB 故障域 | `maintenance/scheduler.py`、`backup.py`、`core/config.py` | 2d |
| 1.5 | 修折旧基数 + **重算存量资产 `accum_depreciation`** | `asset/service.py:304-316` + 数据迁移脚本 | 2d |
| 1.6 | 修 NDA 签名 title 不一致 + **回填存量 `evidence_hash`** | `visitor/service.py:562/579` + 数据修复脚本 | 1d |
| 1.7 | 修 SoD 去重绕过（按 `seq` 分节点取人，缺人即 63008） | `report/service.py:316-323,386` | 0.5d |
| 1.8 | 修排程物料超额占用 + 缺料置 `conflict` | `production/service.py:221,240,248` | 0.5d |
| 1.9 | 身份证号统一加密 + 掩码（crm / visitor 4 张表）+ 补 5 张只追加表的 UPDATE/DELETE 触发器 | `crm/models.py`、`visitor/models.py`、`crm/selfservice_router.py`、`visitor/router.py` + 迁移 | 3d |
| 1.10 | 银行卡号加密 | `auth/service.py:715` | 0.5d |
| 1.11 | 备份下载提权 + 加密 + 留痕 | `maintenance/router.py:72-95` | 1d |
| 1.12 | 修资产库存守卫：`update_ledger` / 验收单结单时机 + 超收校验 / 盘点 `book_qty` 服务端取数 | `asset/router.py:1708,1396,1918` | 2d |
| 1.13 | 修回款累计上限 + 开票直通分支 | `finance/router.py:775,529` | 1d |
| 1.14 | 补 `apply_result` 行锁 + approve/reject/withdraw 锁 instance（并发死锁与状态分叉） | `approval/engine.py:641,702,744`、`approval/registry.py:534` | 2d |
| 1.15 | `report/service.py:157,104` 包 `begin_nested()`（避免 `seal_content_hash` 静默跳过） | `report/service.py` | 0.5d |
| 1.16 | 流程总开关下沉到 `engine.start()` + 补齐 10 类 `require_manual` | `approval/engine.py`、`approval/registry.py` | 1.5d |
| 1.17 | 统一 `validate_password_strength()` + step-up 纳入失败计数 + IP/账号双维限流 | `auth/service.py`、`portal/router.py`、新增限流中间件 | 2d |
| 1.18 | `set_user_roles` 禁止非 super 授 super；改超管密码加 step-up | `admin/service.py:111` | 0.5d |
| 1.19 | 权限码缓存（`perm_version` 列 + 进程内 LRU + Redis 兜底） | `core/deps.py`、`auth/models.py` | 1.5d |
| 1.20 | 前端：合同/任务补 `version` 回传；`formLogic` 与 `condition.py` 语义对齐 + 真值表测试 | `api/types.ts`、`ContractEdit.vue`、`TaskEdit.vue`、`oa/formLogic.ts`、`approval/condition.py` | 2d |
| 1.21 | 前端：滚动恢复改到 `onLoaded` 后；`ListPage` 加 `error` 插槽 + 重试 | `TabWorkspace.vue`、`useListPage.ts`、`ListPage.vue` | 1d |
| 1.22 | 前端：12 类单据「提交审批」加 `flowEnabled` 守卫；行内提交加 `loading` 防重入；`TimesheetFill` 改走 `/submit` | 12 个列表页 + `ActionBar` | 2d |
| 1.23 | 前端：15 处 `size:200` 改服务端分页（或至少显示"仅显示前 200 条，共 N 条"） | `RecycleBinList.vue` 等 15 处 | 1.5d |
| 1.24 | 开自动备份 + 备份卷独立磁盘 + 异地复制 + **写 restore 手册并演练一次** | `maintenance/service.py`、`deploy/docker-compose.yml`、`deploy/DEPLOY.md` | 2d |

### 第 2 批 — 一个季度内（架构与性能）

| # | 事项 | 工作量 |
|---|---|---|
| 2.1 | CI 加 `alembic check` 迁移一致性门禁 + 补 52 处索引漂移迁移（尤其 3 个 `saf_*` 唯一索引）+ `uv sync --frozen` + `test_changelog.py` 补 `uv.lock` + `pytest --cov` 门槛 + `timeout-minutes`/`concurrency`/`permissions` | 3d |
| 2.2 | 乐观锁落地：给 `BaseModel` 配 `version_id_col`（或写路径条件 UPDATE），前端补回传 | 3d |
| 2.3 | 复合索引：`approval_task(assignee_id,status,deleted)`、`approval_instance(biz_type,biz_id,deleted)`、`(initiator_id,status,create_time)`、`task_task(owner_id,status,deleted)`、`(customer_id,status,create_time)`、`sys_audit_log(create_time)`；热表 `deleted` 放复合索引末位 | 1d |
| 2.4 | 审计链头分片或批量预取 seq（解除全站写操作串行） | 3d |
| 2.5 | 外部调用移出事务：`convert_to_pdf`、企微/SMTP/短信、AI 网关；引入后台任务队列 | 5d |
| 2.6 | `EnvelopeRoute` 改直接构造 bytes（去双倍序列化） | 2d |
| 2.7 | 导出统一 `write_only=True` + `StreamingResponse`，或改异步导出 + 下载中心 | 3d |
| 2.8 | 资产预警筛选下推为 `EXISTS` 子查询（修 total 错 + 翻页丢数据）；`/items/counts` 改 SQL 聚合 | 2d |
| 2.9 | N+1 批量预取（hr/employee、hr/org、approval/service、oa/service 4 处）+ 看板/统计改 SQL 聚合（capacity、revenue、oa/stats）+ 公共日历改集合过滤 | 4d |
| 2.10 | `sys_audit_log` 按月分区 + `approval_record`/`ast_ledger`/`vis_access_log` 归档策略；`verify_chain` 分批流式 | 3d |
| 2.11 | 前端首屏：`manualChunks` 加 `vendor-element`（**一行**）+ i18n 按域懒加载 + 清空 `dist`（130MB） | 2d |
| 2.12 | `ResponsiveTable`/`ListTable` 泛型化（消 227 处 `as unknown as`）+ `eslint` 启用 type-checked 规则 | 3d |
| 2.13 | `scan-literal.mjs` 补 CJK 标点/全角 + `stripComments` 保留换行（修 115 文件行号偏移） | 0.5d |
| 2.14 | 上传改分块流式（20 处）+ `doc/docx/xls/xlsx` 补内容校验 | 2d |
| 2.15 | 补 5 个零测试模块（safety/equipment/workapply/capacity/revenue）+ 3 个并发用例 + `http.ts` 三组测试 + `test_zz_purge.py` 包 try/finally | 5d |
| 2.16 | 部署：迁移与启动解耦、backend healthcheck + `service_healthy`、日志轮转、资源限制、nginx 安全头 + gzip、镜像非 root + pin digest、`.env.example` | 3d |
| 2.17 | 修 CLAUDE.md 6 处失效引用 + `docs/api-contract.md` 8 处漂移 + `docs/compliance-baseline.md` 5 处夸大 + 补根 `README.md` | 2d |
| 2.18 | 巨型组件拆分（DocumentCenter / EquipmentList / InspectionList / TaskDetailPanel / CustomerDetailDrawer）+ `types.ts` 按域拆分 | 8d |
| 2.19 | 统一 `recycle.soft_delete`（3 处未走）+ 13 处软删唯一键让位 + `oa_record` 唯一键补 `deleted` | 2d |
| 2.20 | 补 `CheckConstraint`（状态枚举 / 金额非负）+ 关键外键（`task_task.contract_id` 等） | 3d |
| 2.21 | 状态机守卫统一：safety（隐患 verify / status 直写）、procurement（作废下游校验、入库量校验）、hr（employ_status 移除）、production（状态注入） | 4d |
| 2.22 | 门户 `require_scope` 补 4 端点 + 时间线剥离内部审批意见；访客遗留审批链收敛到流程引擎 | 2d |
| 2.23 | Redis `refresh:user:{uid}` TTL 修复（内存泄漏）；`_switch_cache` 改 Redis 广播失效 | 1d |
| 2.24 | 错误码镜像机制落地（当前 47 个前端常量 100% 死代码、99 个后端码未镜像） | 2d |
| 2.25 | 前端：90 处裸 `<el-table>` 改 `ResponsiveTable`；无障碍 `aria-label` 补齐；`storage` 事件跨标签同步；422 字段级错误两端打通 | 5d |
| 2.26 | 补 E2E 冒烟（Playwright：登录 → 列表 → 提交审批 → 审批通过）+ 发布自动化（tag → 镜像 → 部署）+ 回滚方案 | 5d |

---

## 八、已核查未发现问题的项（覆盖说明）

以下方向逐一核查后确认干净，列出核查方法以证明确实看过：

**安全**：
- 门户/内部 token 隔离（`security.py:107` 内部 `decode_token` 不传 audience → 含 `aud` 的 token 抛 `InvalidAudienceError`；`decode_portal_token:130` 强制 `audience="portal"` + `typ` 校验 + `portal/deps.py:31` jti 吊销清单；29 个门户端点无一漏挂）。
- 审批动作越权（`engine.py:576 _get_open_task` 强制 `assignee_id == user.id`，approve/reject/transfer/add_sign 共用；`withdraw:748` 强制 `initiator_id`）。
- 门户数据隔离（`experience_service.py:251 _load_own_report` 校验 `task.customer_id`；`visit_service.py` 全走 `_own_visit`；`portal/router.py:214/224` 校验 `partner_user_id`）。
- 访客公开通行证（`visit_router.py:52` 虽免鉴权，但 `visit_service.py:343` 强制 `cred.code == code`，`code = secrets.token_hex(16)` 128 bit 不可枚举）。
- OA 附件（`oa/attachments.py:145-156` 走 `uploader_id` 或 `_can_view`；上传有扩展名 + 魔数 + UUID 存储名 + `re.fullmatch` 二次校验 + `nosniff`）。
- 知识库内部文档（`:375/461/485/501/572/602/616/634/656` 全部 `assert_perm`）。
- 路径穿越（`maintenance/backup.py:203`、`portal/service.py:250`、`oa/attachments.py:158`、`knowledge/service.py:190,466-467` 四处均已防护）。
- 权限码登记（提取全仓 325 个权限码与 `init_data.py` 比对，**无未登记项**）。
- CORS / 生产加固（origin 白名单无 `*`；`ENV: prod` 关闭 `/docs`；`JWT_SECRET` 强制 ≥32 字节拒默认值；MySQL/Redis/API 默认绑 `127.0.0.1`）。
- 静态路径声明顺序（核对 780 个端点，`/counts`/`/options`/`/export`/`/my` 均声明在 `/{id}` 之前，无 422 隐患）。
- SQL 注入 / SSTI / 命令注入 / 反序列化（见"总体评价"）。
- 敏感信息日志（按 `logger.*(password|token|secret|id_no|card_no|api_key|authorization)` 全仓正则扫 `app/`，0 命中；银行卡审计只记后 4 位）。
- 错误响应（`core/exceptions.py:48-54` 未捕获异常只回 `GENERIC_SYSTEM` + traceId，堆栈只进日志）。
- 审计覆盖抽查（登录成功/失败/拒绝/MFA、改密、登出、step-up、用户/角色/字典/部门/审计导出、回收站恢复/彻底删除、授权状态迁移、证件号明文查看（`strict=True`）、清空动作（`strict=True`）均有 `audit()`）。
- 密码学细节（`encrypt_text_domain` 每次 `os.urandom(12)` 取 nonce、AES-GCM 带认证标签；`signature.verify` 用 `hmac.compare_digest`；`row_hash` 覆盖 15 字段含毫秒 `create_time`，迁移已改 `DATETIME(3)`——秒/毫秒口径一致，无 `row_hash_mismatch` 风险；`mask_id_no` 短输入无泄露）。
- `main.py` 无 `StaticFiles` 挂载 uploads，文件一律走鉴权端点。

**后端架构**：
- 分层（42 个 `APIRouter` 全部 `route_class=EnvelopeRoute`；`include_router` 传 `route_class_override=type(route)`，信封不漏；无 router 互相 import、无 service import 他域 router、无循环依赖）。
- 事务边界（432 个非 GET 端点全量调用图：0 个变异端点漏 `db.commit()`、0 个单请求双 commit 造成部分成功；service 内 commit 只出现在 `auth/*` 23 处与 `portal/*` 15 处，与约定一致；`db.rollback()` 全仓 5 处均不丢弃同请求无关变更）。
- `autoflush=False`（`engine.py:490/686`、`settings/service.py:65`、`task/service.py:292` 均显式 flush 且注释到位）。
- 分页契约（零处可请求 `size=100000`，全部 `Query(ge=1, le=200)`；排序一律白名单）。
- `filters.py` 白名单机制本身正确（`total` 在 order/limit 之前由子查询算出，`status=all` 正确不过滤，`hasattr(model,"deleted")` 守卫对 `AppendOnlyModel` 成立）。
- 事件总线 `critical` 分级真实生效。
- 无裸 `except Exception: pass`（全仓 6 处 `except Exception` 都有 logger）。
- 后端错误码注册表自身干净（146 个常量值唯一、`DEFAULT_MESSAGES` 全覆盖、无未定义引用、无硬编码数字码）。

**业务域**：
- 审批接入的 `flow_enabled` 开关（10 个 `approval_svc.start` 调用点虽绕过 `registry.submit_flow`，但 `approval/service.py:855-856` 门面**确实先校验 `flow_enabled`** → 流程总开关对全部 19 类均生效；差异在于这 10 处缺行锁与 `submit_from` 状态守卫，见 P1-23）。
- 迁移安全性（50 个迁移中全部 `drop_table`/`drop_column` 均在 `downgrade()` 内；`nullable=False` 无默认值者均在 `create_table` 新表内；**无危险 upgrade 操作**）。
- `_PURGE_TABLES` 完整性（AST 交叉核对全部 101 张表，业务表无遗漏含 `prd_*`/`prj_*`/`saf_*`/`ast_equipment*`/`kb_*`/`oa_record*`/`hr_*`/`sys_recycle_bin`；`sys_number_seq` 在清单内；审计表 `sys_audit_log`/`vis_access_log`/`vis_nda`/`kb_link_log` 均在 `RETAINED_AUDIT_TABLES`）。
- `/counts` 静态路由顺序（safety、production、project、crm 均声明在 `/{id}` 之前）。
- 软删判定（全仓无 `deleted == 1` 比较）。
- 产能看板除零（五处均有 `> 0` 守卫；SAVEPOINT 降级逻辑本身正确）。
- B9 四个拦截点齐全且真强制（`report/router.py:224` 编制、`:307` 用章、`task/router.py:990` 进度录入、`task/process_router.py:250/258` 派工）；`check_authorization` 无跨请求缓存。
- `hr_employee.id_no`（出参一律掩码，明文出口 `strict=True` 且先 commit 再返回，审计不可被吞）。

**性能**：
- `async def` 端点里做同步阻塞 IO（全仓 7 处 `async def` 均为 lifespan/中间件/异常处理器，**无一个 `async def` 端点**；783 个端点全是 `def`，走线程池，不存在事件循环阻塞）。
- `/counts` 端点循环跑 N 条 COUNT（`task_counts`、`instance_status_counts` 及 finance/report/admin 的 counts 全部是单条 `GROUP BY`）。
- 审批时间线 N+1（`approval/service.py:348-376` 的 `operator_name` 已反范式化在 `ApprovalRecord` 上）。
- 资产域名称 N+1（`asset/service.py:80/96` 只在写路径调用，列表循环外）。
- `q` 关键词搜索防抖（`list/SearchBar.vue:97,102` 只在 Enter/点按钮时触发）。
- 路由懒加载（`router/index.ts:4` `import.meta.glob` 未传 `eager`，所有 `extraRoutes`/门户路由均为 `() => import()`）。
- ECharts / LogicFlow 首屏（ECharts 已 tree-shake；LogicFlow 仅 3 个懒加载页引用；前端无 `xlsx` 依赖）。
- 能力/权限缓存（`useFlowCapability.ts:13-35`、`useAiCapabilities.ts:32-53` 模块级缓存 + 单飞，正确）。
- 监听器清理（`NotifyBell.vue:47-49`、`ShortcutBar.vue:60-63`、`form/RemoteSelect.vue:89-91`、`SignaturePad.vue:131-133`、`auth/Login.vue:93`、`OaFormPanel.vue:214-217`、`FlowGraphViewer.vue:77-79` 均正确；`useIsMobile.ts:10` 是全局单例，刻意不卸载）。
- 迁移链（50 个 revision，单根 `ba34fb90a9e8`、单 head `nj2b3c4d5e6`，无 `branch_labels`，线性；模型 129 表 / 迁移重放 129 表，集合完全一致）。
- `apply_list_filters` 的 count 子查询（`filters.py:101-102` 用 `stmt.order_by(None).subquery()` 包一层 `COUNT(*)`；实测无任何调用点传入含 `join`/`distinct`/`limit`/`group_by` 的 stmt，MySQL 8 可做 derived table merge，等价于 `SELECT COUNT(*) FROM t WHERE ...`——**不是问题**）。
- Redis 连接池（`core/redis.py:10-12` 未传连接池参数，默认 `max_connections=2^31`，并发下不会成为瓶颈；上多 worker 建议显式设置）。

**前端**：
- `#cell` 具名槽陷阱（全仓 7 处 `<template #cell=` 逐一核对宿主，**全部挂在 `<ResponsiveTable>` 上，零个挂在 `ListTable`**；包裹 `ListTable` 的中间组件也未转发 `#cell`）。
- 路由竞态与死循环（`guards.ts:79-140` 逐条走查：`resolveComponentKey` 返回 null 时该路由不注册，第二轮守卫已成立 → 落 NotFound → 第二个 `beforeEach` 判 403，**无循环**；`return { path, query, hash, replace: true }` 显式带 query/hash，`?detail=` 深链刷新不丢；`reloadOnce` 有 sessionStorage 一次性标记 + `afterEach` 清除，**无刷新死循环**；`extraRoutes` 挂在 `Shell` 下、`resetRoutes()` 按 name 摘除，logout 后重建正确）。
- 动态路由名冲突（`modules/*/pages/**/*.vue` 无子目录、47+ 个页面 basename 无重复，`router/index.ts:360` 的 `hasRoute` 守卫不会吞掉任何第二个路由；所有页面都有 `defineOptions`，唯一不匹配项见 P2）。
- refresh token 轮换与 `remember` 两档（`http.ts:74-100` 单飞实现正确——`refreshPromise` 同步赋值无竞态、`finally` 置空；`setTokens` 写一档清另一档；`refreshAccessToken:81` 在刷新**前**读 `isRemembered()`，`rem` 口径随轮换继承；`handleAuthFailure:160` 置 `_retried` 后重放**仅一次**）。
- 响应信封与 `request<T>` 安全性（grep 全部 44 处 `APIRouter(`——**每一处都带 `route_class=EnvelopeRoute`**；~70 处 `FileResponse`/`Response` 全部经 `download()` 或 blob 路径消费）。
- echarts / 图标体积（`echarts` 8 处导入全部走 `echarts/core` + 具名 `use([...])`，已正确 tree-shake；`installCanvasRenderer` 479KB 独立 chunk 且未被 modulepreload；`@element-plus/icons-vue` 全部具名导入，`vendor-icons` 仅 61KB；`vue-i18n@10.0.8` + `vue@3.5.43` 兼容）。
- DTO 金额类型（无 `Decimal` 泄漏——所有 router 显式 `float()`，一律 JS `number`；大整数 id 全部 `BigInteger` 自增，无 2^53 风险）。
- `tsconfig.app.json:27` 覆盖（`include` = `src/**/*.ts|tsx|vue` + `env.d.ts`，**无 `exclude`**；glob 枚举确认 `src/` 下无 `.js/.jsx/.mjs` 逃出 `vue-tsc`）。
- 审批「保存草稿 ↔ 提交审批」方向（逐个读了 12 个 handler 体，**无「保存草稿」误调 submit 或「提交审批」只保存的倒挂**；`submit_from` 与前端启用状态交叉核对 9 类，未发现 UI 允许从后端拒绝的状态提交；`SettlementList.vue:369` 的 `el-alert` 单按钮例外合规）。
- `registry.py::BINDINGS` 计数（实测 **19 条**，与 CLAUDE.md 一致）。

**工程化**：
- 迁移链完整性（脚本解析全部 revision/down_revision 并回溯验证）。
- `env.py` 模型导入（导入 23 个模型模块，与磁盘上 `app/modules/*/models.py` + `equipment_models.py` 恰好 23 个，**缺失 0**）。
- `downgrade()` 空实现（0 个空/纯注释，0 个不对称）。
- 版本五处一致（`CHANGELOG.md:10` / `config.py:16` / `frontend/package.json:4` / `pyproject.toml:3` / `uv.lock:114` 全部 `0.15.3`；CHANGELOG 24 个版本全部有日期、严格递减）。
- `MENU_TREE` 权限码唯一性（362 节点、342 个权限码、**重复 0 个**；反向核查 324 个 `require_perm`/`require_any_perm` 权限码**全部**在 `MENU_TREE` 登记，缺失 0；`REMOVED_MENUS`/`HIDDEN_MENUS` 逻辑正确；种子按 `name` 匹配幂等，二次运行不报错不重复）。
- 种子 PII（5 个 `seeds/data/*.json` 手机号 0 / 邮箱 0 / 身份证号 0；人名全为 `模拟员工NN`、账号 `mockNNN`；`wecom_org.py:296-300` 显式清空 `id_no/mobile/email`；唯一残留 `wecom_tags.json` 带真实企微标签 id，仅作映射键，非个人数据）。
- Git 历史与密钥（含真实人员数据的企微 HTML 与两份合规 docx **从未被任何 commit 提交过**；无 `.env` 入库；tracked 文件密钥扫描无真实密钥；追踪文件 828 个，`.git` 14MB；`node_modules`/`frontend/dist`/`backend/uploads`/`backend/data`/`deploy/.env` 均未追踪；唯一曾入库的 `.docx` 是 `docs/风洞数字化解决方案V1.docx`，供应商方案文档，非个人信息，风险低）。
- ADR-0001~0004（全文搜 `AsyncSession`/`create_async_engine`/`await db.`/第二事件总线/workspace 拆分——全部合规；唯一事件总线 `app/common/events.py:49,93`，订阅全在 `approval/wiring.py:21-56` 显式装配）。
- 测试 mock 边界（AI 部分合格：`test_ai4.py:31`/`test_ai5.py:39`/`test_ai_center.py:64` patch 最内层 `_post_chat`，脱敏/配额/`ai_usage_log` 仍真实执行；**不合格**：`test_sales_quotation.py:388,412,443` 直接替换 `gateway_chat` 入口，绕过开关/配额/脱敏）。
- 已良好覆盖（门户/内部令牌双向隔离 `test_f6_portal_guard.py:79,89`、上传魔数校验、回收站删→恢复含 `restore_fields`、报告签章锁定 61003 + 内容篡改、非法状态流转 70002-70006/63002/63005/63014/61002/97001/99101、uuid4 后缀约定基本被遵守）。

---

## 九、待确认（需真实环境或生产数据）

1. **审计 NOWAIT 失败后 session 是否必然被毒化**（P0-3）——需在真实 MySQL 8.4 上构造并发写复现，确认 `db.commit()` 是否抛 `PendingRollbackError`。
2. **或签并发在真实 MySQL 8.4 REPEATABLE READ 下的确切表现**（P1-18）——按 InnoDB 语义推导为"交叉等锁死锁 1213 / 时序错开则二次 `_walk`"，未压测复现。需对同一 or-sign 节点的两个 task 并发 `POST /approval/tasks/{id}/approve`，观察是否出现 1213 或重复 `approval_record`。
3. **52 处索引漂移为静态结论**（P1-78）——真实生产库可能已由某次 autogenerate 补齐，需在只读副本上跑 `alembic check` 复核。
4. **各表实际行数**——本次为静态审计，无生产数据。`sys_audit_log`/`approval_record`/`ast_ledger`/`vis_access_log` 的量级决定 P1-62（无分区/归档）的紧迫度。建议先跑 `SELECT table_name, table_rows, data_length FROM information_schema.tables`。
5. **依赖漏洞未扫描**——`openpyxl 3.1.5`、`httpx 0.28.1`、`vite 5.0.0`、`typescript 5.7.2`、`pypdf 7.0.1` 需用 `uv pip audit` / `pnpm audit` 确认。
6. **未执行 `pytest` / `vue-tsc` / `pnpm audit`**（沙箱无 MySQL/Redis）——`apply_seal_watermark` 的真实 PDF 分支（`test_report_flow.py:162` 注释称本机无 soffice 走降级）与"哈希必须在水印之后算"这条铁律在 CI 里是否走到真实分支未验证。
7. **生产实际 `deploy/.env` 内容**（不入库）的端口/密钥强度/备份开关真实取值待现场核。
8. **`docs/api-contract.md` 208KB 仅抽样约 15 个端点 + 全量路由存在性比对**（782 个路由、43 个 router），未逐字段比对全部响应体。
9. **`hr:staff:idno` 种子只在 `hr_manager`**（已确认），但线上 `sys_role_menu` 可能已被手工授予其他角色——需查生产库。
10. **`settings/notify.py::send_sms` 是否真实接短信网关、失败是否静默**——决定 P1-7 短信轰炸的实际损失面。
11. **`sys_audit_chain_head` 无触发器**，DB 层攻击者可 UPDATE 链头并 INSERT 伪造行（触发器只拦 UPDATE/DELETE）——需确认生产 MySQL 应用账号的权限边界。
12. **`RETAINED_AUDIT_TABLES` 只列 4 张表**，未含 `sys_audit_failure`/`hr_authorization_event`/`sys_login_log`——需确认是有意还是遗漏（与 P0-5 相关）。
13. **前端 OA `text_block` / 知识库预览的富文本是否走 `v-html`**——若是，与 P1-15（localStorage refresh token）叠加为完整账号接管链。本次未审前端渲染层。
14. **`procurement/tender_router.py:853` 的 `username` 溢出**——`username` 是 `String(64)`，id ≥ 10 位时溢出，需确认 id 量级。
15. **`asset/service.py:201-208` 的 `Location.qty_on_hand` 缓存与 `location_stock()` 实时汇总是否会漂移**——若漂移，`delete_location:652` 可删掉有库存的库位，需构造软删+恢复场景实测。
16. **`task/entrust.py:242` `entrust.task_no = task.task_no or ""`**——派单时任务为草稿无编号，全仓未找到任务提交后回写 `entrust.task_no` 的代码，委托单"关联任务"编号可能永久空白。
17. **门户外壳（`modules/portal/**`）13 个页面未逐页审计**——移动端吸底、安全区、错误态未看；`portalHttp.ts` 本身已读，`toLogin()` 的 `unauthorizedHandler` 注入逻辑正确。
18. **`modules/knowledge/**`（DocumentCenter 1852 行）、`modules/safety/**`（InspectionList 1485 行）未逐行审计**——内部表单校验/防重复提交未核。
19. **`equipments`/`safety` 列表的 `size:200` 是否后端有硬上限**——若 `apply_list_filters` 允许 `size=200` 之外的值，前端可安全改分页。
20. **`CLAUDE.md` 的一处过时**：`admin/pages/AiUsage.vue:160-161` **确实有 ResizeObserver** 并 observe 三个容器，"无 ResizeObserver、固定容器高度"的说法不成立（该条应从"不得令牌化的承重像素"清单移除）。
21. **`approval/condition.py` 的条件路由能否下推**——条件节点按 `instance.variables`（Text JSON）求值，若某流程定义把大表条件（如金额区间）挂在审批链上，每次流转都会全表扫。需看具体流程定义数据。
22. **`sys_config` 读取频次**——`settings/service.py:54 get_value()` 每次查库，被 `audit.py:_strict_enabled`、`recycle.py:retention_days`、`ai.py` 配额等热路径调用。本次未统计每请求调用次数。
23. **`task/entrust_router.py` 与门户端点的 N+1**——本次未逐个核查 `portal/` 与 B2 自助端点。
24. **schema 与 ORM 字段漂移**——未做全量比对（21 域 × schemas/models）。需写脚本对每个 `XxxIn/XxxOut` 字段集与对应 `Mapped[]` 列做集合差，重点看 `version`/`deleted`/审计四列是否被误暴露进 Out。

---

## 十、给后续维护者的三条结构性建议

1. **把"合规控制点"从文档搬到可执行的守卫里。** 当前 B9 的三个控制点都实现了，但每处都有一条绕过路径，且 `docs/compliance-baseline.md` 的描述比代码乐观。建议为每个控制点写一个**负面测试**（"试图绕过应当失败"），把合规从"代码里有这段逻辑"变成"CI 证明绕不过"。

2. **补一条"迁移 vs 模型一致性"的 CI 门禁。** 52 处索引漂移的根因不是某个人写错，而是 `conftest.py` 用 `create_all` 绕过了迁移——**测试环境与生产环境结构不同，这类漂移在架构上永远测不出来**。`alembic check` 一条命令就能永久解决。

3. **CLAUDE.md 需要与代码同步的机制。** 本次发现 6 处失效引用（其中 `visitor/qr.py::credential_qr_svg()` 是**不存在的函数**，会直接让 AI 助手写出报错代码）、`docs/api-contract.md` 8 处漂移、`docs/compliance-baseline.md` 5 处夸大。建议在 CI 加一个"文档引用的符号必须存在"的检查（解析 Markdown 里的 `路径::函数名` 与 `文件:行号`，grep 验证），或至少每次大版本人工过一遍。
