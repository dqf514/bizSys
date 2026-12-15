# SSO 联合认证设计：bizSys → MeetingRoom（单向票据 SSO）

> 版本：v1.3 · 2026-12-15 · **状态：已实施**（bizSys 0.57.0 本仓 / MeetingRoom 同批独立 PR；运维入口暂以系统设置 SSO 卡片落地，§7.3 管理页留作后续）
> v1.3：修正 §4.2 错误码编号与 §4.4 表格对齐（20024 票据 / 20025 服务间鉴权 / 20026 身份源停用）；明确 verify 端点上 Key 类失败统一 20025。
> v1.2：新增 §7.3「SSO 对接管理页」（商业化运维入口，取代早期「系统设置卡片」提案）；配置落位与批次同步。
> v1.1 对齐：仓库已落地 0.54.0（后台 API Key）与 0.55.1（API Key 机器调用先例）—— verify 端点鉴权改以 **X-API-Key 为首选**（见 §6.2）；
> 错误码改编号 20023–20026 以避让 0.54.0 已占用的 20021/20022（见 §4.4）；账号映射补 email 歧义拒绝（见 §5）。
> 决策记录：单向（仅 bizSys → MeetingRoom）· 账号映射 email 优先 + username 兜底 · 未命中自动建号（role=`operator`）
> 关联系统：MeetingRoom（`d:/ai/MeetingRoom`，FastAPI + React 19 + LiveKit，单组织私有部署）
> 本文只定义协议与口径；**接口契约在实施落地时再并入 `docs/api-contract.md`**（该文件必须与已实现后端保持同步，不预收未实现端点）。

---

## 1. 背景与目标

bizSys 与 MeetingRoom 是同一家公司的两套独立系统（各自独立的账号表、会话存储与部署单元）。
需求：在 bizSys 内增加「会议系统」入口，**已登录 bizSys 的用户点击后免登录进入 MeetingRoom**。

**目标**

- 单向免登录跳转：bizSys 已登录 → 一步进入 MeetingRoom 已登录态。
- 撤销立即生效：bizSys 侧停用/删除账号后，SSO 跳转被拒绝。
- 两侧保留各自完整的会话与权限模型，互不渗透。

**非目标（本期不做）**

- 反向 SSO（MeetingRoom → bizSys）。verify 协议对称可扩展，但本期不实现。
- 跨系统单点登出。各系统会话按自身 TTL 过期；强一致需求后续另议。
- 完整 OIDC IdP（discovery/authorize/token/JWKS）。接第 3、4 个系统时再升级。
- 多租户 / 外部人员 SSO。MeetingRoom 的访客入会（会议号+密码）不走 SSO，维持现状。

## 2. 两边认证现状（设计依据）

| | bizSys | MeetingRoom |
| --- | --- | --- |
| 会话模型 | JWT（`typ`: access/refresh/step_up/mfa_pending/portal_access），access 15min + refresh 轮换 | DB 会话：不透明 bearer token，sha256 哈希存 `auth_sessions` 表 |
| 会话创建唯一出口 | `backend/app/modules/auth/service.py::_issue_tokens` | `backend/app/routers/auth.py::create_login_response` |
| 鉴权依赖 | `core/deps.py::require_perm` 等 | `deps.py::user_auth`（Bearer → AuthSession → Auth） |
| 自动建号先例 | 邮箱自助注册 `auth/email_login.py`（`pending` 角色） | 邮箱验证码登录未命中建号（`role="operator"`、随机密码，`auth.py::email_login`） |
| 服务间调用先例 | Redis 一次性码（`portal_dl:{rid}`、`purge_code:{adminId}`） | HMAC 签名请求（`security.py::sign/verify_signature` + `x-signature`/`x-timestamp`/`x-nonce`） |
| 账号唯一键 | `sys_user.username`；另有 `email`、`wecom_userid` | `(tenant_id, username)` 唯一；另有 `email` |
| 审计 | `common/audit.py::record` → `sys_audit_log` | `audit.py::write_audit` |
| 限流 | `core/ratelimit.py` | `security.py::RateLimiter`（内存） |
| 客户端 IP | `core/client_ip.py::client_ip`（代理链） | `security.py::client_ip`（trusted_proxy 白名单） |

两侧均为 FastAPI、均为内网私有部署 —— 适合「可信票据 + 服务间验签」模式。

## 3. 总体方案

**核心思想：不共享令牌、不共享会话；只共享一次性的身份票据。**
bizSys 是身份源（IdP）；MeetingRoom 是 relying party。票据换取身份后，MeetingRoom 用**自己的**
`create_login_response` 发会话；此后该会话与 bizSys 完全无关。

```
浏览器(bizSys 已登录)              bizSys 后端                      MeetingRoom 后端
      │  点「会议系统」                   │                                 │
      │  POST /auth/sso/ticket ─────────▶│                                 │
      │                                  │ 实时校验 deleted==0&enabled      │
      │                                  │ Redis SET sso:mr:{jti}          │
      │                                  │  {uid,aud,username,name,email,  │
      │                                  │   dept,exp} TTL 60s             │
      │◀── {ssoUrl, expireAt} ───────────│  (ssoUrl 服务端拼装)             │
      │  window.open(ssoUrl)                                          │
      ├───────────────────────────────────────────────────────────────▶│
      │              /sso/enter?ticket={jti}                           │
      │                                  │◀── POST /auth/sso/verify ────┤
      │                                  │    X-API-Key（首选）/          │
      │                                  │    HMAC 签名（备选），§6.2     │
      │                                  │    GETDEL sso:mr:{jti}        │
      │                                  │    （原子消费，一次性）         │
      │                                  ├── {username,name,email,dept} ─▶│
      │                                  │    + 审计 sso_verify           │ 映射 email→username
      │                                  │                               │ → 命中: 同步 display_name
      │                                  │                               │   /active 实时校验
      │                                  │                               │ → 未命中: 自动建号
      │                                  │                               │ create_login_response
      │◀────────────────────────────────── 自己的 AuthSession token ─────┤
      │         之后完全走 MeetingRoom 自有会话与权限                      │
```

## 4. 接口契约（实施时并入 api-contract.md）

### 4.1 bizSys · `POST /api/v1/auth/sso/ticket`

- 鉴权：仅登录（`get_current_user`）。**不新增权限码** —— 目标系统的权限由 MeetingRoom 自治。
- 限流：每用户 10 次/60s（`core/ratelimit.py`）。
- 开关：`settings.sso_meetingroom_enabled` 关闭时返回 `20021`。
- 出参（信封内）：

```json
{ "ticket": "<jti>", "ssoUrl": "https://meeting.hmvic.cn/sso/enter?ticket=<jti>", "expireAt": "2026-12-15T10:00:60+08:00" }
```

- `ssoUrl` **只由服务端配置拼装**（`SSO_MEETINGROOM_BASE_URL`），不接受前端传入的 redirect 参数
  （与「资产标签短链不采信 Origin/Referer」同一口径，杜绝 open-redirect）。
- 审计：`record(action="sso_ticket_issue", module="auth")`，**detail 不含 ticket 值**。

### 4.2 bizSys · `POST /api/v1/auth/sso/verify`（服务间，非登录态）

- 鉴权：**X-API-Key 首选**（复用 0.54.0 治理）/ HMAC 签名备选，见 §6.2；**不要求用户登录态**；鉴权失败 `20025`。
- 请求体：`{ "ticket": "<jti>" }`
- 处理顺序（固定）：服务间鉴权（X-API-Key；**本端点上 Key 类失败 —— 缺失/无效/停用/过期/归属账号不可用 ——
  统一归为 `20025`**，不与 API Key 管理自身的 20021 混用）→ `GETDEL sso:mr:{jti}`
  原子消费（消费不到 = 无效/已用/过期，统一 `20024`）→ 校验 `aud == "meetingroom"` →
  **实时**回库校验 `User.deleted == 0 && status == "enabled"`（不通过 `20026`）→ 写审计 `sso_verify`。
- 出参（信封内，**白名单字段**）：

```json
{ "userId": 12, "username": "zhangsan", "name": "张三", "email": "zhangsan@hmvic.cn", "deptName": "模型中心" }
```

- 限流：每 IP 60 次/60s。

### 4.3 MeetingRoom · `POST /auth/sso/exchange`

- 鉴权：无（公开端点，但票据一次性且 60s，风险面与「邮箱验证码」同级）。
- 限流：每 IP 10 次/60s + 每票据一次（复用 `rate_limiter`）。
- 请求体：`{ "ticket": "<jti>" }` → 服务端 httpx 调 bizSys verify（带 `X-API-Key` 或签名，按 §6.2）。
- 成功出参：与现有 `LoginResponse` 同形状（`token` / `user` / `expires_at`），
  前端按现有登录成功路径存 token 即可，**零新增会话机制**。
- 错误码（MeetingRoom 用字符串码，见 `errors.py::AppError`）：
  `sso_ticket_invalid`(401) · `sso_account_disabled`(403) · `sso_provision_denied`(403) ·
  `sso_account_ambiguous`(403，email 命中多条) · 邮箱域名不在白名单复用现有 `email_domain_not_allowed`(403)。

### 4.4 bizSys 错误码（2xxxx 认证段，双侧登记）

| 码 | 常量 | 含义 |
| --- | --- | --- |
| 20023 | `SSO_MEETINGROOM_DISABLED` | SSO 功能开关关闭 |
| 20024 | `SSO_TICKET_INVALID` | 票据无效/已消费/过期（统一口径，不拆分枚举） |
| 20025 | `SSO_VERIFY_UNAUTHORIZED` | 服务间鉴权失败（Key 无效/已吊销 或 验签失败） |
| 20026 | `SSO_ACCOUNT_DISABLED` | 身份源侧账号已停用或已删除 |

> 注意：20021 / 20022 已被 0.54.0 的 `API_KEY_INVALID` / `API_KEY_RATE_LIMITED` 占用，SSO 顺延取段，不得复用。

登记位置：`backend/app/core/response.py` + `frontend/src/api/types.ts`。

## 5. 账号映射与建号策略（MeetingRoom 侧）

命中顺序（与决策记录一致）：

1. **email 精确匹配**（`User.tenant_id == default && User.email == <ticket.email>`，大小写归一 lowercase）。
   先过 `allowed_email_domains` 白名单校验（复用 `settings_service.get_system_settings`）。
2. **username 兜底**（`User.username == <ticket.username>`）。
3. **未命中 → 自动建号**（`SSO_AUTO_PROVISION=true` 时）：复用 `auth.py::email_login` 的建号分支
   （实施时抽成公共函数 `provision_user(db, email, display_name)` 供两处复用）：
   `username` 取邮箱前缀去非法字符、重名加后缀；`role=SSO_DEFAULT_ROLE`（默认 `operator`）；
   `password_hash=hash_secret(secrets.token_urlsafe(32))`（随机不可用密码）；
   `must_change_password=False`；`active=True`。`SSO_AUTO_PROVISION=false` 时拒绝 → `sso_provision_denied`。

命中后的同步与拦截：

- 同步 `display_name`、`email`（以身份源为准，单向写，不反向；**username 兜底命中除外**，见下条）。
- **歧义拒绝**：email 精确匹配命中**多条** → 不猜、也不静默回退 username（身份绑定错 = 冒充风险），
  写审计并以 `sso_account_ambiguous` 拒绝；`username` 因 `(tenant_id, username)` 唯一天然无歧义；
  **username 兜底命中时不回写 `email`**（避免与 MeetingRoom 内其他账号的 email 撞车），只同步 `display_name`。
- **不**同步 `role`（MeetingRoom 的角色自治；SSO 不提升权限）。
- 身份源侧已停用/删除（verify 已拦 20024）之外，MeetingRoom 本地 `active=False` 也拒绝 → `sso_account_disabled`。
- 审计：`write_audit(action="auth.sso_login", actor=user, detail={"source": "bizsys_sso"})`。

## 6. 安全设计

### 6.1 票据

- Redis 键 `sso:mr:{jti}`，`jti = secrets.token_urlsafe(24)`；TTL **60s**；`GETDEL` 原子消费（一次性）。
- payload：`{uid, username, name, email, deptName, aud: "meetingroom", iat, exp}`；
  `aud` 绑定目标系统，防拿票跨系统复用（将来做反向 SSO 时用 `aud: "bizsys"` 区分）。
- 票据值**不进日志、不进审计 detail、不出现在任何列表出参**（同 `public_token` 口径）。
- URL 中暴露短命一次性票可接受（与邮箱验证码链接同级）；MeetingRoom `/sso/enter` 消费后
  立即 `history.replaceState` 去掉 query，避免留在地址栏/历史。

### 6.2 verify 端点的服务间鉴权（两案，首选推荐）

**首选案：复用 0.54.0 后台 API Key（`X-API-Key`）** —— 0.55.1 之后机器调用的house style（反馈脚本 `feedback_api.py` 即走此通道）：

- bizSys 建一个**专用服务账号**（如 `sso-bridge`，不挂任何角色）+ 签发一把 `permissions=["auth:sso:verify"]` 的 API Key；
  明文只在建 Key 时返回一次，交 MeetingRoom 侧 `.env` 保管（同 `FEEDBACK_API_KEY` 纪律：不入库、不进日志）。
- verify 端点复用 `admin/api_keys.py::authenticate` 的 principal + 显式检查 `perm_codes` 含 `auth:sso:verify`；
  继承既有治理：**限流**（`ratelimit.hit`）、**调用历史**（`api_key_log_middleware`）、
  **归属账号停用/删除即 Key 立即失败**（天然的紧急开关，与 SSO 撤销哲学一致）。
- 新权限码 `auth:sso:verify` 在 `MENU_TREE` 登记为按钮子项（一个权限码一个菜单规则）；超管旁路可接受
  （该端点只做票据消费 + 白名单出参，不碰业务数据）。
- 零新增密码学代码；轮换/吊销走 `ApiKeyList.vue` 管理界面，**无需重启部署**。

**备选案：HMAC 共享 secret**（v1.0 原方案，保留给不打算引入服务账号的环境）：

- 规范串与 MeetingRoom `security.py::signing_string` 同构（两侧各持同一份 5 行 helper，语义一致）：

```
signing = "\n".join([METHOD, PATH, QUERY, TIMESTAMP, NONCE, sha256hex(body)])
signature = hmac_sha256_hex(SSO_SERVICE_SECRET, signing)
```

- 请求头：`X-Sso-Timestamp`（Unix 秒，窗口 ±300s，同 MeetingRoom `SIGNATURE_WINDOW_SECONDS`）·
  `X-Sso-Nonce`（随机串，bizSys 侧用 **Redis** `SET NX EX 600` 防重放，比内存 nonce 稳）· `X-Sso-Signature`。
- secret 为共享环境变量 `SSO_SERVICE_SECRET`（两侧同值，`secrets.token_urlsafe(32)` 生成，不进仓库）；
  轮换需两侧协同改 env + 重启；bizSys 侧需新增验签/nonce 代码（仓内无现成同构 helper）。

**两案共同**：verify 不要求用户登录态；响应经过 bizSys 信封包裹（`EnvelopeRoute`），MeetingRoom 侧拆封取 `data`；
可选加固为内网 IP 白名单（`SSO_VERIFY_ALLOWED_CIDRS`，缺省空 = 不启用）。

### 6.3 其余

- 限流：ticket 每用户 10/60s；verify 每 IP 60/60s（bizSys）；exchange 每 IP 10/60s（MeetingRoom）。
- 客户端 IP 一律走各仓自己的 `client_ip`（代理链口径），不直读 `request.client.host`。
- 撤销立即生效：verify 实时回库查 `deleted/status`，**不做缓存**（同 B9 授权校验口径）。
- 不做跨系统单点登出：MeetingRoom 会话按 `session_ttl_hours`（默认 12h）自然过期。
- MeetingRoom 的 `NonceStore`/`RateLimiter` 是内存实现（单节点假设，与其现部署一致）；
  bizSys 侧 nonce 用 Redis，避免 bizSys 多 worker 下防重放失效。

## 7. 配置、对码与数据

### 7.0 方向澄清：Key 由谁发、由谁持

唯一的服务器间调用是 **MeetingRoom 后端 → bizSys verify**（浏览器只携带票据，
不存在 bizSys → MeetingRoom 的服务器间调用）。因此凭证由 **verify 的服务方（bizSys）签发、
调用方（MeetingRoom）持有** —— 「MeetingRoom 发 Key、bizSys 持 Key」在本链路不成立。
另：MeetingRoom 现有 `ApiKey` 表服务于第三方调 **MeetingRoom 的开放 API**（`x-api-key` 签名），
与 SSO 无关，**不复用、也不由它签发 SSO 凭证**。

### 7.1 配置落位（两侧不对称，角色不同）

| 侧 | 配置项 | 落位 | 说明 |
| --- | --- | --- | --- |
| bizSys | SSO 开关 + 目标地址 + 票据 TTL | **sys_config** `sso.meetingroom.*` + **SSO 对接管理页**（§7.3，唯一运维入口） | sys_config 运行期生效、带审计；管理页取代早期「系统设置卡片」提案 |
| bizSys | 服务账号 + API Key | API Key 管理页（0.54.0） | 建 `sso-bridge`（不挂角色）+ 签发 Key，perms `["auth:sso:verify"]`；**明文只返回一次，不进设置 UI** |
| bizSys | `SSO_SERVICE_SECRET` | env | 仅备选案（HMAC）需要 |
| bizSys | `SSO_VERIFY_ALLOWED_CIDRS` | env | 可选 verify IP 白名单，缺省空 |
| MeetingRoom | `BIZSYS_BASE_URL` / `BIZSYS_API_KEY` / `SSO_AUTO_PROVISION` / `SSO_DEFAULT_ROLE` | `.env` | **不进其设置 UI / DB**：其设置行是明文 DB 行，Key 落库不合适；env + 重启即可 |

**零迁移、零新表**：bizSys 只加 Redis 键（sys_config 复用既有表）；MeetingRoom 复用 `users` / `auth_sessions` / 审计表。

### 7.2 对码与轮换 runbook

1. **签发**：bizSys 管理员在 API Key 管理建 `sso-bridge` → 新 Key（perms `auth:sso:verify`）→ 复制明文（只返回一次）。
2. **传递**：明文经安全通道交 MeetingRoom 运维（不入库、不进日志、不进变更日志；同 `FEEDBACK_API_KEY` 纪律）。
3. **部署**：MeetingRoom `.env` 写四项 → 重启。
4. **启用**：bizSys 系统设置 → SSO 卡片 → 填地址、打开开关 → 入口可见。
5. **验证**：浏览器点入口 → MeetingRoom 已登录态；随后在 bizSys **吊销该 Key** 确认入口报 `20025`
   （fail-closed 验证），再恢复。

轮换：发新 Key → 更新 MeetingRoom env → 重启 → 吊销旧 Key。
紧急熔断：停用 `sso-bridge` 账号或吊销 Key（立即生效，fail-closed）。

### 7.3 SSO 对接管理页（bizSys 侧，推荐）

> 定位：SSO 对接的**唯一运维入口**；是**专用页，不是通用集成框架** ——
> 两系统场景不做动态注册 / 多 IdP 抽象（那是接第 3、4 个系统时的形态，见 §11 演进）。
> 菜单：系统管理 → 组织与权限 → `SSO 对接`（与 API Key 管理同组）；路由 `/admin/sso-integration`；
> 权限码 `admin:sso:list` / `admin:sso:edit`（开关/地址/轮换等写操作挂 edit）；菜单与 i18n 按仓规登记。

四张卡片：

1. **连接**：enabled 开关、`base_url`、票据 TTL（`sso.meetingroom.ticket_ttl`，默认 60s）。
   **不做假探针**：bizSys 不调 MeetingRoom（链路无此调用），「测试」按钮只做配置自检 + ssoUrl 预览（可复制）；
   真实连通性看审计卡的 verify 成功/失败统计。
2. **凭证**：`sys_api_key` 中 `permissions` 含 `auth:sso:verify` 的过滤视图
   （名称 / 前缀 / 归属账号 / 最近使用时间 & IP / 状态），动作 = 新建 / 轮换 / 吊销 / 跳 API Key 管理页；
   **页面不建第二套 Key 存储**，读写全走 0.54.0 既有端点与治理（明文只返回一次）。
3. **策略**：只读展示 TTL、aud 绑定、票据白名单字段；明示建号策略（自动建号 / 默认角色）
   在 MeetingRoom 侧 —— 本页**只读提示 + 跳转指引，不做跨系统远程写**。
4. **审计**：近期 `sso_verify` 记录（时间 / 调用方 IP / 归属账号 / 用户 / 结果码 20023–20026），
   按码聚合失败数便于排障；点击跳全量审计日志按 action 过滤。

MeetingRoom 侧（可选，非本批）：其设置页加只读状态块（configured? / auto-provision / 默认角色 / 最近一次 SSO 登录）；
secret 仍在 `.env`，页面只回显「已配置/未配置」，**永不回显明文**。

收益：开关 / 地址 / 轮换 / 熔断 / 排障 / 「谁在何时跳转过」全部一页可见可操作；
bizSys 侧改动运行期生效、零重启；Key 治理 / 审计 / 限流全复用既有机制，页面只是「视图 + 动作」，不新增安全面。

## 8. 前端入口

- **bizSys**：TopBar 头像菜单新增「会议系统」（i18n 键 `common.menuMeetingRoom` / en 同步）；
  点击 → `POST /auth/sso/ticket` → `window.open(ssoUrl, "_blank", "noopener")`。
  开关关闭（20021）时该项不渲染或置灰（按 `GET /auth/me` 附带能力位或前端容错隐藏）。
  不放侧栏菜单：菜单是数据库驱动的内部路由（`menuToRoutes`），外链入口走 TopBar 更贴合现有结构
  （先例：侧栏左下角「反馈」硬编码按钮）。
- **MeetingRoom**：新增路由 `/sso/enter`（React Router，公开路由）：读 `ticket` → 调 exchange →
  存 token（复用现有登录成功存储逻辑）→ `navigate("/", {replace: true})`；失败展示错误态并给回登录页链接。

## 9. 测试计划

**bizSys**（`backend/tests/test_sso_meetingroom.py`）

1. ticket 签发：登录用户可签；开关关闭 20021；限流生效。
2. verify：验签通过 → 出参白名单字段；票据二次消费 20022；过期 20022；签名错误 20023；
   nonce 重放 20023；停用/软删用户 20024。
3. 审计：issue/verify 各一条，detail 不含 ticket。

**MeetingRoom**（`backend/tests/test_sso.py`）

4. exchange：映射 email 命中 / username 兜底 / 未命中自动建号（operator + 随机密码）/
   建号关闭时 `sso_provision_denied` / 本地停用 `sso_account_disabled` / 邮箱域名白名单拦截。
5. 会话：exchange 成功后 `auth_sessions` 有一行且 `Bearer` 可用（走现有 `user_auth`）。

**联调**：bizSys 签发 → 真实跳转 → MeetingRoom 已登录态 → bizSys 停用后跳转被拒。

## 10. 实施批次

| 批次 | 内容 | 交付 |
| --- | --- | --- |
| B1 | bizSys：`auth/sso.py` + 两端点 + 错误码 + **SSO 对接管理页**（sys_config 开关/地址/TTL + 凭证视图 + 审计卡）+ TopBar 入口 + 测试；首选案另需登记 `auth:sso:verify` 权限码 + 建服务账号并签发 Key | 本仓 PR（含 CHANGELOG 与版本号同步） |
| B2 | MeetingRoom：`routers/sso.py`（exchange 带 X-API-Key/签名调 bizSys verify）+ 建号分支抽取 + `/sso/enter` 页 + config + 测试 | MeetingRoom 仓 PR |
| B3 | 联调 + `docs/api-contract.md` 并入 §4 契约 + 部署配置（`.env` 两侧 secret 对齐） | 验收记录 |

## 11. 评审确认点

- [ ] **鉴权方案拍板**：首选 X-API-Key（复用 0.54.0 治理、零新增密码学代码）vs 备选 HMAC（不引服务账号）；拍板后删除另一案的配置项。
- [ ] 若选备选案（HMAC）：规范串与 MeetingRoom `signing_string` 同构，两侧各留一份 helper，语义单测对齐。
- [ ] email 歧义拒绝口径：命中多条直接拒、不静默回退（身份绑定错 = 冒充风险）。
- [ ] 运维入口形态：专用「SSO 对接」管理页（推荐，§7.3）vs 系统设置卡片 vs 纯 env；拍板后同步 §7.1/§7.3。
- [ ] 管理页边界：专用页不做通用集成框架；凭证卡不建第二套 Key 存储；建号策略在 MeetingRoom 侧只读提示。
- [ ] 票据 60s / 一次性 / `aud` 绑定三个属性缺一不可。
- [ ] 自动建号 role 固定 `operator`，**SSO 不提升权限**；管理员角色仍由 MeetingRoom 管理员手工授予。
- [ ] 错误码 20023–20026 双侧登记（20021/20022 已被 0.54.0 API Key 占用，不得复用）；MeetingRoom 字符串码进 `errors.py` 文档注释。
- [ ] Key / secret 生成与分发走运维流程（`deploy/.env` / MeetingRoom `.env` 不入库，明文不进日志、审计与变更日志）。