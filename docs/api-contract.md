# bizSys API 契约（前后端共用，v1）

> 所有路由前缀 `/api/v1`。**统一响应信封**：`{"code":0,"message":"ok","data":...,"traceId":"..."}`。
> `code=0` 成功；非 0 为业务错误（HTTP 状态码可能仍为 200/401/403/404/422/500）。
> 鉴权：`Authorization: Bearer <access_token>`。
> 分页：请求 `?page=1&size=20`（1 ≤ page ≤ 1e9，1 ≤ size ≤ 200，越界 422/10001），响应 `data = {items, total, page, size}`。
> 检索：`q=关键词`（模糊）`status=xx`（状态页签，`all` 表示不过滤）
>  `filters[字段]=值`（等值/逗号多值） `range[字段]=起|止`（日期截止日包含全天） `sort=字段:asc|desc`。
> 排序：sort 字段为后端 snake_case 列名，**各端点有白名单**；非法/空值静默回退默认排序，不报错。
> 白名单：tasks `task_name,task_type,customer_name,biz_block,status,create_time,id`；samples `sample_no,name,in_stock,task_name,task_no,customer_name,sample_date,create_time,id`；customers `customer_type,grade,status,name,create_time,id`；contracts `name,customer_name,status,start_date,end_date,contract_type,contract_no,create_time,id`；settlements `invoiceable_amount,task_no,contract_no,customer_name,status,confirm_status,create_time,id`；invoices `invoice_no,status,create_time,id`；payments `pay_type,payer_name,create_time,id`；reports `file_name,status,seal_time,create_time,id`；admin/users `username,name,status,create_time,id`；admin/roles `code,name,status,create_time,id`；admin/audit-logs `module,action,user_id,create_time,id`；approval/tasks `create_time,at,status,title,id`（按 kind 子集：todo=create_time/id，done=at/id，initiated=create_time/status/title/id）；approval/cc `create_time,id`；oa instances（my/admin）`display_no,form_name,category,applicant_name,status,create_time,finished_at,id`。

## 错误码分段
0 成功 · 1xxxx 通用 · 2xxxx 鉴权 · 3xxxx 系统管理 · 4xxxx CRM · 5xxxx 合同 · 6xxxx 任务 · 7xxxx 审批 · 8xxxx 财务 · 9xxxx 集成占位 · 95xxx 采购 · 96xxx 招投标/门户 · 97xxx 资产与库存 · 98xxx 访客与安全 · 99xxx 生产排程/项目 · 63xxx 人事行政（HR） · 64xxx 销售（报价） · 65xxx AI 中心

- 7xxxx 审批补充（F5）：70005 人工尝试绕过已启用且未允许直通（`pass_through=False`）的流程 · 70006 仅 `approval.service.start_flow` 直启引擎门面在流程开关关闭时返回；业务 `submit_flow` 与 OA 提交在流程开关关闭时统一走直通、不返回 70006。

## 鉴权 /auth
- `GET /auth/captcha`（免登录）→ `{captchaId,svg}`：4 位随机字符 SVG（排除 0/O/1/I/L），Redis 存 5 分钟、
  验证一次性销毁；同一 captchaId 连续错 3 次作废；非生产环境（ENV≠prod）额外回显 `debugText` 便于自动化测试
- access token 为 JWT，claims 仅含 `sub`（用户 ID 字符串）/`typ=access`/`iat`/`exp`/`jti`（**不再内嵌 `perms`/`roles`**；权限实时查库推导，前端权限列表来自 `/auth/me`）。
- 登录/验证码/MFA/refresh/step-up 与邮箱验证码接口的限流在 Redis 故障时 fail-closed（拒绝并返回限流错误码 20015），其余普通业务限流仍 fail-open。
- `POST /auth/login` `{username,password,captchaId,captchaText,remember?}` → `{access_token,refresh_token,token_type,remember,user}`
  （user 含 `mfaEnabled`）；验证码错误或过期 20009（不计入密码失败锁定）；
  **`remember`（默认 false）= 登录页「记住登录状态」**：true → refresh token **30 天**（claim `rem=true`，
  前端存 localStorage，跨浏览器重启免登录）；false → **12 小时**（claim `rem=false`，前端存 sessionStorage，
  关浏览器即失效）；access token 固定 15 分钟，由前端在 20001 时静默续期。
  若用户已开启 MFA 则不发 token，改回 `{mfaRequired:true,mfaToken,channels:[{channel:"sms"|"email",target(掩码)}]}`
- MFA 二步验证（mfaToken 为 5 分钟 typ=mfa_pending JWT + Redis 一次性凭证）：
  - `POST /auth/mfa/send` `{mfaToken,channel}` → `{sent,cooldown:60,mode}`：6 位数字码存 Redis 5 分钟，
    每通道 60 秒冷却（429/20013）；通道未配置时非生产走调试通道并回显 `debugCode`（生产绝不回显，未配置报 90001）
  - `POST /auth/mfa/verify` `{mfaToken,code}` → 与 login 相同结构；错码 20011，连续错 5 次作废本次登录（20010）；
    **会话口径沿用登录时的 `remember`**（mfa_pending claim `rem`）
  - `POST /auth/mfa/toggle`（登录）`{enabled}` + `X-Step-Up-Token` 头 → `{mfaEnabled}`；
    开启前须已登记手机或邮箱（否则 20014）
- `POST /auth/refresh` `{refresh_token}` → `{access_token,refresh_token,token_type,remember,user}`
  （旋转：旧 refresh_token 立即吊销；**新 token 的会话口径继承原 token 的 `rem`**，不按默认值重签；
  前端**必须把返回的新 refresh_token 存回**，否则下一次续期会拿到已吊销的旧 token）
- `POST /auth/logout`（可带 `{refresh_token}` 吊销）
- `POST /auth/password` `{old_password,new_password,refresh_token?}`（新密码至少 8 位；原密码错误 20004）
  —— **改密后吊销该用户其余全部登录会话**（会话最长 30 天，不吊销等于旧密码仍可用）；
  带上 `refresh_token` 时保留该设备会话（当前设备改密后不强制下线）
- `GET /auth/me` → `{id,username,name,deptId,deptName,email,mobile,roles[],perms[],prefs{},menus[],allMenuPaths[],navPreset{openZone,favorites[]}}`
  - menus 节点：`{id,parentId,name,titleKey,path,componentKey,icon,permission,menuType:"dir"|"menu",sort,visible,children[]}`
  - titleKey 为 vue-i18n 键（如 `menu.customer`）；componentKey 为前端组件键（如 `crm/CustomerList`）
  - allMenuPaths 为全量菜单路由路径（不过滤权限）：前端据此区分 404（路径不存在）与 403（无权限）
  - navPreset（0.41.0）：按用户**启用**角色合并后的导航预设（`openZone` = 顶层分区菜单 `name`，
    `favorites` = 菜单页 `path`，去重保序），**已按本人可见菜单过滤**（越权页面 / 分区一律不下发）；
    前端只在用户从未自定义过收藏夹 / 展开分区时据此播种，详见 `## 0.41.0` 一节
  - 导航树只返回 visible=1 菜单（含 super）；隐藏菜单（如批次A 隐藏的 ApprovalCenter）不出现在导航，
    但其路径仍在 allMenuPaths 中，前端以静态路由深链直达（/approval）
- 企业微信扫码登录（免登录，凭据见系统设置；配置/联调步骤见 docs/wecom-setup.md）：
  - `GET /auth/wecom/qr-url?redirect_uri=` → `{url,state}`（state 存 Redis 10min 一次性，防 CSRF；未启用/未配置 90001）
  - `POST /auth/wecom/callback` `{code,state}` → 与 /auth/login 相同结构；错误码：20005 企微账号未绑定本地用户 / 20006 state 无效或已过期

### 个人档案（批次B，登录即可，仅本人数据；越权一律 404/403）
- `GET /auth/profile` → `{id,username,name,mobile,email,employeeNo,hireDate,jobLevel,avatarUrl,deptName,leaderName,mfaEnabled,roles[]}`
  （employeeNo/hireDate/jobLevel 组织字段由管理员维护、本人只读；leaderName 沿部门负责人链向上取，无则空串）
- `PATCH /auth/profile` `{mobile,email}`：电话/邮箱任一变更要求 `X-Step-Up-Token` 头，否则 403/20007；
  邮箱格式校验 + 全库唯一（20008，为邮箱验证码登录预留）；电话格式校验（为短信登录预留）
- `POST /auth/step-up` `{password, method="password"}` → `{stepUpToken, expiresIn:300}`：
  密码重验签发 5 分钟 step-up JWT（typ=step_up）；method 预留 sms/email；密码错误 20004
- `POST /auth/profile/avatar`（multipart file）：jpg/png/webp + ≤5MB + 魔数校验，UUID 存储名（uploads/avatar/），
  旧文件自动清理 → `{avatarUrl}`；`GET /auth/avatar/{uid}` 公开读图（同 /public/logo，<img> 无法带 Authorization）
- 紧急联系人：`GET/POST /auth/profile/contacts` · `PUT/DELETE /auth/profile/contacts/{id}`
  `{name,relation,phone,remark}`（多条，非敏感不需 step-up）
- 银行卡（增删改/查看完整卡号均需 step-up）：`GET/POST /auth/profile/bank-accounts` ·
  `PUT/DELETE /auth/profile/bank-accounts/{id}` · `GET /auth/profile/bank-accounts/{id}/reveal`
  `{bankName,cardNo,holderName}`；列表卡号默认脱敏（`**** 后4位`），reveal 返回完整卡号；
  审计只记后 4 位，不落完整卡号明文

## 系统管理 /admin（权限码 admin:*）
- `GET /admin/users`（分页检索）· `POST /admin/users` `{username,password,name,deptId,deptName,mobile,email,status,roleIds[],employeeNo,hireDate,jobLevel}`
  `PUT /admin/users/{id}` · `DELETE /admin/users/{id}` · `POST /admin/users/{id}/reset-password` `{password}`
  `POST /admin/users/export`（同检索参数，返回 xlsx 流）
  （employeeNo/hireDate/jobLevel 为批次B 组织字段，沿用 admin:user:create / admin:user:edit）
  （**`deptName` 由服务端按 `deptId` 从 `sys_dept` 派生**，请求体里的 `deptName` 不被信任；`deptId` 为空 / 部门已删除 → 出参 `deptName` 为空串。0.20.0 起）
- `GET /admin/users/counts`（沿用 admin:user:list）→ `{enabled,disabled,all}`（状态页签计数）
- `GET /admin/users/options?q=&limit=20&role=&dept_id=&ids=` → `[{id,label,sub,deptName}]`（登录即可读：流程/通知/选人用；`q` 匹配姓名/账号/部门名并按相关性排序，`role`/`dept_id` 限定范围，`ids` 批量回显已选值（含已停用账号）；0.89.0 起）
- `GET /admin/roles` · `POST/PUT/DELETE /admin/roles[/{id}]` · `PUT /admin/roles/{id}/menus` `{menuIds[]}`
  （RoleIn 校验：dataScope ∈ all/dept/self，status ∈ enabled/disabled，非法值 422/10001）
- `GET /admin/roles/{id}/nav-preset` · `PUT /admin/roles/{id}/nav-preset` `{openZone,favorites[]}`（0.41.0，
  权限 `admin:role:edit`，见文末 `## 0.41.0` 一节）
- `GET /admin/menus/tree?include_buttons=`（任一权限可读：admin:menu:list 或 admin:role:edit——角色授权弹窗共用此树）
  · `POST/PUT/DELETE /admin/menus[/{id}]`
- `GET /admin/dict/types`（含 items）· `GET /admin/dict/items?type=code` → `[{label,labelEn,value,extra}]`
  `POST /admin/dict/types` · `POST/PUT/DELETE /admin/dict/items[/{id}]`
  `GET /admin/dict/types/export`（平铺类型+字典项 xlsx，沿用 admin:dict:list）
- `GET/POST/PUT /admin/number-rules`（预览 preview 字段）
- 流程与事件开关（F5）：`GET /admin/automation`（admin:automation:list）→ `{flows:[...],events:[...]}`；
  `PUT /admin/automation`（admin:automation:edit）`{flows:[{bizType,enabled}],events:[{key,enabled}]}` → 同结构。
  `flows[]` 每项另含 `flowMode`（`flow` 走审批引擎 / `pass_through` 直通 / `blocked` 阻断）、`flowModeReason`（`switch_off` / `definition_ready` / `missing_definition`）、`multiDefinition`（OA 多流程按表单绑定）与 `passThrough`（绑定是否允许缺定义直通）。判定唯一口径见 `approval/registry.py::decide_submission`。
  详见「流程驱动 / 事件驱动（F5）」章节
- `GET /admin/audit-logs`（分页）· `GET /admin/audit-logs/export`（同检索参数 xlsx，沿用 admin:audit:list）
  · `GET /admin/audit-logs/{id}/evidence`（单条证据：链上位置 + 重算哈希比对）
  列表 / 证据 / 导出均含 **`ip`** 与 **`ipRegion`**（IP 属地，后端离线 ip2region 库解析，
  如「安徽省 宣城市」；回环→「本机」，内网/保留地址→「内网」，查不到→空串）
- `GET /admin/login-logs`（分页，沿用 admin:audit:list）
  → `{items:[{id,username,success,reason,ip,ipRegion,userAgent,createTime}],total,page,size}`
  （`q` 匹配用户名；`filters[success]=1/0` 只看成功 / 失败；默认按 id 倒序）
- `PUT /admin/prefs` `{prefs:{theme,locale,density,navCollapsed,...}}`
- `GET /admin/depts` → `[{id,parentId,name,code,sort}]` · `POST/PUT /admin/depts`
  `GET /admin/depts/export`（含停用部门，沿用 admin:dept:list）
- 数据维护（/admin/maintenance）：备份设置/备份管理/一键清空（略，见系统设置章节）；
  每次备份包含 `bizsys_*.sql.gz`（一致性数据库快照）与 `bizsys_*.files.tar.gz`（上传附件及审计锚点）；
  `GET /admin/maintenance/backups/{name}/download` 下载数据库，`GET /admin/maintenance/backups/{name}/files/download` 下载业务附件归档（不含审计锚点，需 step-up）；`GET /admin/maintenance/backups/{name}/verify`（admin:backup:manage）重算 sha256 与 `.meta.json` 比对，删除备份时两类文件一并清理；
  记录时间修正（admin:maintenance:retime，仅超管）：
  `GET /admin/maintenance/retime/lookup?bizType=&key=` → `{id,label,fields:[{field,fieldLabel,value}]}`
  （bizType ∈ approval_record(按ID)/report(report_no)/settlement/invoice/payment(单号)）
  `POST /admin/maintenance/retime` `{bizType,id,field,value(YYYY-MM-DD HH:MM:SS 本地时区),reason(必填)}`
  → 白名单字段改值（approval_record.at；report.create_time/seal_time；结算/发票/到账 create_time），
  sys_audit_log 留痕 `{field,old,new,reason}`
- 系统设置（sys_config，Secret AES-GCM 加密落库、接口只回 xxxSet 布尔）：
  - `GET /admin/settings`（admin:setting:list）→ `{siteName,logoUrl,wecom:{enabled,corpId,agentId,secretSet,callbackUrl},messaging:{...},ai:{enabled,baseUrl,apiKeySet,model,visionModel,timeout}}`
  - `PUT /admin/settings`（admin:setting:edit）`{siteName?,wecom?:{...},messaging?:{...},ai?:{enabled,baseUrl,apiKey?,model,visionModel?,timeout}}`（各密文字段空=不修改）
  - 消息通道 messaging：`email:{host,port(0=默认),security:ssl|starttls|none,username,passwordSet,sender}` +
    `sms:{provider:aliyun|tencent|huawei|custom_http, aliyun/tencent/huawei:{各厂商字段+密钥Set},
    customHttp:{url,paramTemplate(phone/code 占位),authHeaderSet}}`；
    发送能力：SMTP 与 custom_http 为真实通道；三家厂商短信已落库预设字段、网关签名未联调（遗留项）
  - `POST /admin/settings/messaging/test`（admin:setting:edit）`{channel:"sms"|"email",target}` →
    `{sent,mode:"real"|"debug"}`（非生产调试通道回显 debugCode；审计 settings_messaging_test）
  - `POST /admin/settings/logo`（admin:setting:edit，multipart file；限 png/jpg/svg/webp ≤2MB）→ `{logoUrl}`
- 免登录公共接口：`GET /public/branding` → `{siteName,logoUrl,faviconUrl,clientDownloadUrl,wecomEnabled,showDemoAccounts,emailLoginEnabled,emailDomains}`（`clientDownloadUrl` 桌面客户端安装包下载地址；`emailDomains` 邮箱登录允许的后缀域名列表） · `GET /public/logo` → Logo 文件流
- 站内通知 / 消息中心（登录即可，读自己的）：
  - `GET /admin/notifies?page&size&q&filters[biz_type]&status=unread&sort=create_time:desc`
    → `{items:[{id,title,content,bizType,bizId,link,readFlag,createTime}],total,page,size}`
    （`q` 匹配标题/正文；`filters[biz_type]` 业务分类；`status=unread` 只看未读；默认按创建时间倒序）
  - `GET /admin/notifies/counts` → `{all,unread,byBizType:{biz_type:条数}}`（消息中心页签计数，`all` 最左）
  - `GET /admin/notifies/unread-count` → `{count}`
  - `POST /admin/notifies/{id}/read` · `POST /admin/notifies/read-all`

### AI 中心 /admin/ai（统一网关 + 用量监控 + 功能开关/配额；详见 docs/ai-center.md）
- 能力探测（登录即可，前端据此举入口显隐/提示）：`GET /ai/capabilities` →
  `{enabled,visionModel,features:{quote,contract_ocr,task_photo,report_summary,approval_assist,contract_risk,report_assist,nl_query,hr_prefill,oa_prefill,flow_route,flow_anomaly,tender_assist,sample_ocr,invoice_ocr,price_ref,assistant,daily_digest,knowledge}}`（feature=false 表示总开关未开/未配置/该功能被停用）
- 自然语言问数（登录即可，feature `nl_query`）：`POST /ai/nl-query` `{question,context?:{domain?,timeFrom?,timeTo?}}` →
  `{domain,domainLabel,text,rows:[{label,value}],link,timeRange:{from,to},criteria}`；
  AI 只产白名单意图（task_volume/contract_amount/receivable/settlement/work_hours/procurement/quotation），
  后端按域校验列表权限（无权限 20002）并以手写聚合模板执行（禁止自由 SQL）；
  subject=self 由后端解析为当前用户；非法域/解析失败 65004，未配置 65001，停用 65002；审计 ai_nl_query
- 用量监控（admin:ai:usage）：
  - `GET /admin/ai/usage` 分页（q=userName/error；filters[feature,status]；range[create_time]=起|止；sort 白名单
    `id,create_time,feature,status,user_name`）→ 行 `{id,userName,feature,model,promptTokens,completionTokens,totalTokens,cost:float|null,masking:off|standard|strict,durationMs,status:success|error|fallback,error,bizType,bizId,createTime}`
  - `GET /admin/ai/usage/export`（admin:ai:usage:export，xlsx 流，同检索参数；含估算成本/脱敏级别列）
  - `GET /admin/ai/stats?days=1..90` → `{days,cards:{totalCalls,successCalls,errorCalls,fallbackCalls,totalTokens,totalCost,successRate,activeUsers,avgDurationMs},trend:[{date,calls,tokens}],byFeature[],byUser[](top10),byModel[]({model,calls,tokens,cost})}`（全部 SQL 聚合；成本仅合计 cost 非空的 success 行）
- 用量设置（admin:ai:settings，存 sys_config）：
  - `GET /admin/ai/settings` → `{enabled,features:{...},quota:{userDailyCalls,userDailyTokens,globalDailyTokens},masking:off|standard|strict,modelPrices:[{model,input,output}]}`
  - `PUT /admin/ai/settings` `{features?,quota?,masking?,modelPrices?}`（quota 0=不限；masking 语义见 docs/ai-center.md §4，
    个人信息类 feature 强制 standard 起步；modelPrices 为每千 token 输入/输出单价，同模型重复行后者为准，
    空数组清空；审计 ai_settings_update）。`features.assistant=false` 同时隐藏全局浮动入口与聊天面板，前端保存后刷新 `/ai/capabilities` 缓存
- 提示词注册表（只读，admin:ai:settings）：`GET /admin/ai/prompts` →
  `[{key,feature,name,version,systemPreview(前100字)}]`；模板集中维护在 `app/services/prompts.py`（report_assist 拆
  conclusion/proofread/completeness 三条），在线不可编辑，调整需改代码并递增 version
- **模型连接（0.22.0 起并入 AI 中心，admin:ai:settings）**：
  - `GET /admin/ai/connection` → `{enabled,baseUrl,apiKeySet,model,visionModel,timeout,baseUrlAllowlist[]}`
    （**不回 API Key 明文**；与 `GET /admin/settings` 的 `ai` 块是**同一份 `sys_config` 数据**，
    键 `ai.enabled/ai.base_url/ai.api_key(AES-GCM 加密)/ai.model/ai.vision_model(空=复用 model)/ai.timeout/ai.base_url_allowlist`）
  - `PUT /admin/ai/connection` `{enabled,baseUrl,apiKey?,model,visionModel,timeout,baseUrlAllowlist?}`
    （`apiKey` 空串/不传 = 不修改；`baseUrlAllowlist` 不传 = 不修改、`[]` = 清空回落「只允许公网地址」；
    `baseUrl` 须以 `http(s)://` 开头；写审计 `ai_connection_update`，**`detail` 不含 Key**）
  - 入口：AI 中心「AI 设置」页顶部的「模型连接」卡片；「系统设置」自 0.22.0 起不再承载 AI 卡片

- 错误码（65xxx）：65001 AI 未配置或功能已停用 / 65002 功能停用 / 65003 配额超限（quota:reason）/ 65004 AI 输出解析失败
- 权限码：`admin:ai:usage` / `admin:ai:usage:export` / `admin:ai:settings` / `admin:ai:knowledge`（默认仅 super）
- AI-4（全局助手/每日摘要/知识库问答，登录即可；知识库管理 admin:ai:knowledge）：
  - `POST /ai/assistant` `{message,menus?:[{title,path}]}` → `{type:query|navigate|guide,text,path,menuName,data?,sources[],entries?,degraded?}`；
    意图白名单路由：query 复用 nl_query（再次权限校验）；navigate 的 path 须在「服务端权限菜单树 ∩ 前端候选 + 静态深链」
    交集内才返回（幻觉路径降级为 guide）；guide 走知识库检索作答；只读接口，不产生任何业务写入（审计 ai_assistant）；
    AI 未配置时降级：菜单关键词命中→导航建议，否则知识库关键词搜索
  - `GET /ai/daily-digest`（feature `daily_digest`）→ `{summary,highlights[],degraded,todos:{approvalCount,approvals[],overdueTasks[],dueSoonTasks[]}}`；
    聚合当前用户待审批（approval_task pending）+ 进行中任务（3 天内/已逾期）；AI 不可用时回退模板摘要（degraded=true）
  - `POST /ai/daily-digest/push` `{summary,highlights}` → `{channel:wecom|notify}`；企微凭据就绪且已绑定 wecom_userid 推企微，
    否则（或企微失败）落 sys_notify 站内通知（biz_type=daily_digest，链接 /workbench）；审计 ai_digest_push
  - 知识库（feature `knowledge`；表 ai_knowledge）：
    - `POST /ai/knowledge/ask` `{question}` → `{answer,sources:[{id,title,category}],entries[],degraded}`；
      关键词检索 top3（标点分词 + 长词 2-gram）→ AI 仅基于条目作答并标注来源（usedIds 与命中取交集，空则兜底全部命中）；
      AI 未配置/停用/失败 → degraded=true，返回命中条目原文摘录（降级搜索）
    - `GET /ai/knowledge/search?q=` → `{entries[]}`（纯检索）
    - 管理端：`GET/POST /admin/ai/knowledge`、`PUT/DELETE /admin/ai/knowledge/{id}`（q 关键词/分类过滤，逻辑删除）；
      附件 `POST/GET /admin/ai/knowledge/{id}/attachment`（上传限 admin:ai:knowledge，下载登录即可）
    - 预置操作手册 7 条：alembic `l1a2b3c4d5e6` 插入 + seeds 兜底（同标题幂等）

## CRM 往来单位 /crm（客户/供应商统一档案，partner_type ∈ customer/supplier/both）
- 客户列表/详情受角色 `dataScope` 数据范围约束（列表 `total` 与 `/crm/customers/counts` 同口径过滤；越权读详情返回 404/权限错误）；未启用审批的流程开关关闭时业务单据走直通。
- `GET /crm/customers` 分页：字段
  `{id,customerNo,name,partnerType,code,customerType,taxNo,grade,status,address,country,province,city,bankName,bankAccount,payOrg,licenseFileId,supplyCategory,supplyCategories,supplierRating,remark,createTime,updateTime}`
  检索：`q`（name/customerNo/taxNo）、`status`（enabled/disabled/all）、`filters[partner_type]`（customer/supplier/both）
- `POST /crm/customers` · `PUT /crm/customers/{id}`（请求体可带 `version`；传入且与当前不一致 → HTTP 409 `code=10003` 乐观锁冲突，未传保持兼容；更新成功 `version` 自增） · `DELETE /crm/customers/{id}`（客户列表与详情均返回 `version`）
  （partner_type 默认 customer；供应商附加 supplyCategories（字典 supply_category 多值数组，入库按逗号连接）/supplierRating（复用 customer_grade）；保留 supplyCategory 字符串兼容旧调用方，supplyCategories 与 supplyCategory 同时传入时以数组为准）
- `POST /crm/customers/export` · `GET /crm/customers/template` · `POST /crm/customers/import`（multipart file；导出/模板含 partnerType 列）
- `GET /crm/customers/options?q=&limit=20&partner_type=` → `[{id,label,sub,partnerType,payOrg,taxNo,...}]`
  （模糊选择器专用；partner_type=supplier 仅供应商含 both，=customer 仅客户含 both，缺省不过滤）
- `GET /crm/customers/counts`（沿用 crm:customer:list）→ `{enabled,disabled,all}`（状态页签计数）
- `GET /crm/customers/{id}` 详情：summary 含 `{contractCount,contractTotal,taskCount,settledTotal,paidTotal,purchaseContractCount,purchaseTotal}`（后两项为供应商指标）
- 联系人（表 crm_partner_contact，读 `crm:customer:list`、写 `crm:customer:edit`）：
  `GET/POST /crm/customers/{id}/contacts` · `PUT/DELETE /crm/contacts/{cid}`
  字段 `{id,name,position,phone,email,isPrimary,remark}`；isPrimary 每单位唯一（置主同事务清其他），列表按 isPrimary desc, id asc
- 附件（表 crm_partner_attachment，读 `crm:customer:list`、写 `crm:customer:edit`）：
  `GET /crm/customers/{id}/attachments?category=` · `POST /crm/customers/{id}/attachments`（multipart file+category+remark）
  · `GET /crm/attachments/{aid}` 下载 · `DELETE /crm/attachments/{aid}`（逻辑删+磁盘移除）
  category ∈ 字典 partner_attachment_category（license 营业执照/qualification 资质证明/contract 合同文件/other 其他）；
  扩展名白名单沿用 upload_ext_set 且校验魔数（pdf/jpg/png/zip/docx/xlsx/doc/xls），存 uploads/partner/
- `GET /crm/customers/{id}/procurement`（权限 `procurement:contract:list`）
  → `{contracts:[{id,contractNo,name,amount,status,signDate,createTime}],requests:[{id,requestNo,title,status,createTime}]}`（requests 为合同关联申请去重）
- 门户账号（`partner_user` 一张表两类账号，**列表端点唯一** `GET /crm/accounts`）：
  详情抽屉"门户账号"tab 用 `GET /crm/accounts?filters[customer_id]={id}&accountType=all`
  （权限 `procurement:partner:list` 或 `crm:account:list` 任一；**必须显式传 `accountType=all`** —— 端点默认只返客户自助账号，
  抽屉要跨类型看绑定到本单位的全部账号）；
  门户账号页 `/crm/accounts` 用视图切换承载两类账号：客户自助账号（默认，`crm:account:*`）与供应商投标账号
  （`accountType=supplier`，写操作沿用 `/procurement/partners` + `procurement:partner:*`）；
  旧深链 `/procurement/partners` → `/crm/accounts?type=supplier`（`GET /procurement/partners`、`/partners/counts` 已下线）
- 审计：partner_contact_create/update/delete、partner_attachment_upload/delete（module=crm）
- 权限码：`crm:customer:list/create/edit/delete/list:export/import`

## 采购 /procurement（一期：申请→合同会签→出入库；设计见 docs/procurement-design.md）
- 申请/合同状态机同销售合同：`draft → approving → approved / rejected / voided`，审批中禁编辑；
  编号提交审批时发放（PR…/CG…）；出入库登记即发放（RK…/CK…），`registered → confirmed`（确认后只读）。
- `GET /procurement/requests` 分页（q=标题/编号/任务号/任务名；filters[task_id,purchase_method]；sort 白名单）
  · `GET /procurement/requests/counts` → `{draft,approving,approved,rejected,voided,all}`
  · `GET /procurement/requests/{id}` 详情（items + 审批 timeline + contractId/contractNo/contractStatus 互跳字段）
- `POST /procurement/requests` · `PUT /procurement/requests/{id}`（仅 draft/rejected，乐观锁 version）
  · `DELETE`（仅 draft）· `POST /{id}/submit`（发 PR 编号 + 启动 purchase_request_approve 两级顺序审批）
  · `POST /{id}/void` · `POST /requests/export`
- `POST /procurement/requests/{id}/generate-contract` `{supplierId,name?,amount?,payCycle?,delivery?,remark?}`
  （仅 approved 申请，否则 95003；供应商须为启用的 supplier/both 往来单位，否则 95002；幂等：一申请一合同）
- `GET /procurement/price-reference?itemName=&price=`（procurement:request:list）→
  `{stats:{count,avg,min,max,latestPrice,latestAt},deviationPercent,comment}`；
  同品名历史价格聚合（申请明细预估价 + 已确认入库单成交价，各取最近 200 条，纯计算不受开关影响）；
  comment 为 AI 偏离点评（feature `price_ref` 关闭/未配置/失败时为空串）
- `GET /procurement/contracts` · counts · `GET /{id}`（含 timeline + stockOrders 互跳）
  · POST/PUT/DELETE · `POST /{id}/submit`（发 CG 编号 + purchase_contract_approve：节点1 会签 sign_mode=and
  （manager1+leader1 全员通过）→ 节点2 分管领导终审）· `POST /{id}/void` · `POST /contracts/export`
- `GET /procurement/stock-orders` 分页（q=单号/合同号/合同名；filters[order_type,contract_id,warehouse,source_type]；
  source_type：purchase=采购（含历史空来源）/sample=样品；样品单行补挂 sampleNo/sampleName/vin/taskId/taskNo/taskName）
  · counts → `{registered,confirmed,all}` · `GET /{id}`（含 sourceType/sourceId 及样品来源信息）
  · `POST`（items 至少一行；contractId 仅可挂已通过的采购合同，否则 95001）
  · `PUT /{id}`（仅 registered，orderType 不可改）
  · `POST /{id}/confirm`（行锁，确认后只读；source_type=sample 时同事务回写样品 in_stock + 写 task_sample_flow 流水，
    样品已删/已在目标状态则 10002/60001 整体回滚）
  · `DELETE`（仅 registered）· `POST /stock-orders/export`（含来源/来源单据列）
- **库存一本账（0.26.0）**：采购出入库单**确认即写 `ast_ledger`**（`biz_type=stock_order`、`reason=stock_in|stock_out`，
  `biz_id`/`biz_no` 指回本单）；样品单（source_type=sample）不记账。
  - 入参补 `warehouseId`（单头，可空）与 `itemId`（明细，可空）；出参补 `warehouseId` / `warehouseName` /
    明细 `itemId` / `itemCode`。`warehouseId` 不传时按字典 `warehouse` 的 code 匹配 `ast_warehouse.code`。
  - 明细解析：显式 `itemId` 优先，否则按「品名 + 规格」**唯一**精确匹配 `ast_item`；匹配不到或重名 →
    确认被拒 **95004**（不允许纸面入库而账上没货）。出库先校验可用库存，不足 **95005**。
  - 库位取存货 `default_location_id`（且与单头仓库一致时），否则只记到仓库级。
- `GET /procurement/stock-item-options?q=`（`procurement:stock:list` 或 `procurement:stock:create` 任一）→
  `[{id,code,name,spec,unit,unitPrice}]`（上限 50 条），采购侧选货不必再要资产域权限。
- 权限码：`procurement:request:list/create/edit/submit/delete/list:export`、
  `procurement:contract:list/create/edit/submit/delete/list:export`、
  `procurement:stock:list/create/edit/confirm/delete/list:export`
- 错误码：95001 当前采购单据状态不允许该操作 / 95002 供应商不存在或非供应商往来单位 / 95003 采购申请未审批通过 /
  95004 出入库明细未匹配到存货台账 / 95005 出库数量超过可用库存
- 编号规则：purchase_request=PR、purchase_contract=CG、stock_in=RK、stock_out=CK（yyyymmdd+4 位，按日重置）
- 字典：purchase_method（询价/单一来源/竞争性谈判/公开招标）、supply_category、warehouse
- 种子流程 USER 节点按用户 id 引用：一键清空重建用户后由 tests/test_zz_purge.py 收尾按 approver_name 同位映射修复
  （CSV 会签节点同规则）
- 菜单：业务系统 → 采购管理（Procurement）→ 采购申请/采购合同/出入库；存量库归位靠
  `backend/scripts/migrate_nav_procurement.py`（幂等，沿用批次E 模式）

### 二期：招投标 + 合作方门户（/procurement/tenders、/procurement/partners、/portal）
- 招标状态机（简化）：`draft → published → evaluating → awarding → awarded`，另 `terminated`；
  报名/投标窗口由 `reg_deadline`/`bid_deadline` 控制（发布时仅校验 reg≤bid，门户侧强制截止 96002）；
  `start-evaluation` 为内部动作，进入评标即关闭门户报名/投标。
- `GET /procurement/tenders` 分页（q=名称/编号/申请号；filters[status,tender_method]；sort 白名单）
  · counts → `{draft,published,evaluating,awarding,awarded,terminated,all}`
  · `GET /{id}` 详情（registrations + bids(evals/avgScore/isWinner) + 定标 timeline + contractId/No/Status）
- `POST /procurement/tenders` · `PUT /{id}`（仅 draft，乐观锁）· `DELETE`（仅 draft）
  · `POST /{id}/publish`（发 ZB 编号）· `POST /{id}/terminate`（awarding 需先撤回审批）
  · `POST /{id}/start-evaluation` · `POST /{id}/registrations/{rid}/review` `{approve,comment?}`
  · `POST /{id}/evals` `{bidId,score(0-100),comment?,recommend?}`（仅 evaluating，一评标人一投标一条，重复覆盖）
  · `POST /{id}/award` `{bidId}`（→ awarding + tender_award_approve 单级审批；通过自动 awarded 落 winner_*，驳回/撤回回 evaluating）
  · `POST /{id}/generate-contract`（awarded → 采购合同草稿：供应商=中标账号绑定往来单位、金额=中标价；幂等一项目一合同；未绑定往来单位 95002）
  · `POST /tenders/export` · 附件下载 `GET /tenders/registrations/{rid}/attachment`、`GET /tenders/bids/{bid}/proposal`
  · `POST /{id}/ai-bid-screen`（procurement:tender:evaluate，feature `tender_assist`，限 evaluating/awarding/awarded）→
    `{requirements:[≤10],bids:[{bidId,companyName,extractable,results:[{requirement,verdict:comply|deviate|manual,note}]}]}`：
    投标文件文本提取（pdf/docx/txt，每份截 4000，≤10 份，提取失败 extractable=false 全项 manual）+ 公告（截 6000）；
    bidId 白名单过滤、verdict 归一、缺失投标/要求按 manual 补齐；仅辅助不落库，评分仍人工
  · `GET /{id}/bid-compare`（同权限，确定性计算非 AI、不受开关约束）→
    `{budgetAmount,rows:[{bidId,companyName,price,deviationPercent,rank,submitAt}]}`（偏离度=(报价-预算)/预算*100，无预算 null；按价升序排名）
  · `GET /{id}/bid-compare/export`（同权限，xlsx 流；审计 tender_bid_compare_export）
- 供应商账号审核与 CRUD（**列表端点不在本域**：`GET /procurement/partners` 与 `/partners/counts` 已下线，
  门户账号列表统一走 `GET /crm/accounts`，`accountType=customer`（默认）/ `supplier` / `all`，见 CRM 段）
  · `POST /partners` 固定建 `account_type='supplier'`（客户自助账号走 `/crm/accounts` 审核）
  · `POST /partners/{pid}/review` `{approve,comment?,customerId?}`（通过可绑供应商往来单位；对 enabled 账号 approve=false 即停用）
  · `POST /partners`（201，管理侧新建：username/password(≥8)/companyName/contactName/phone/email/customerId?，直接 enabled，无需审核；重名 96005，绑非供应商 95002）
  · `PUT /partners/{pid}`（编辑资料；payload 显式带 customerId 时改绑(int)/解绑(null)，缺省不动；解绑后不能投标/生成合同）
  · `POST /partners/{pid}/password`（重置密码：缺省服务端生成 12 位随机密码，仅本次响应返回一次；也可指定 8-64 位）
  · `DELETE /partners/{pid}`（软删；已有报名/投标记录 → 96007 只能停用；删除后用户名加 `#del{id}` 后缀释放唯一索引）
  · 前端入口已并入「门户账号」页（/crm/accounts 的"供应商账号"视图 + 往来单位详情抽屉"门户账号"tab），
    采购管理菜单 PartnerAccounts 已下线（种子 REMOVED_MENUS，权限码改挂 CustomerAccounts 的按钮子项 pa2-*），
    旧深链 /procurement/partners → /crm/accounts?type=supplier
- 权限码：`procurement:tender:list/create/edit/delete/publish/terminate/review/evaluate/award/list:export`、
  `procurement:partner:list/create/edit/review/delete`
- 编号规则：tender=ZB（发布时发放）；字典：tender_method（public 公开招标 / invite 邀请招标）

### 合作方门户 /portal（独立认证，与内部账号体系完全隔离）
- 账号：partner_user 独立表（注册即 pending，内部审核 enabled 后方可登录；rejected/disabled 不可登录）。
- 认证：`POST /portal/auth/register` · `POST /portal/auth/login`（登录锁定同内部：5 次/15 分钟）
  · `GET /portal/auth/me` · `POST /portal/auth/logout`；
  access token 为独立 JWT（`typ=portal_access`、`aud=portal`，12h），refresh token 为 `portal_refresh`（7d，Redis 轮换）。
  登出、改密、管理员重置或停用时同时吊销两类 token；内部 `decode_token` 不校验 audience，
  带 aud 的门户 token 直接 InvalidAudience → 401；门户 `decode_portal_token` 强制 audience=portal，内部 token（无 aud）→ 401，双向隔离。
- 白名单能力（仅公告口径 + 本人数据，任何内部单据/他人投标不暴露）：
  `GET /portal/tenders`（仅 published/evaluating/awarding/awarded，附 myRegistrationStatus/myBidId/isWinner）
  · `GET /portal/tenders/{id}`（含 myRegistration/myBid；awarded 时公开 winnerName/winnerAmount 中标公示）
  —— 以上两个公告端点**免登录公开**（可选 token：匿名时 my* 字段为空），路由守卫仅 /portal/my 强制登录；
  · `POST /portal/tenders/{id}/register`（multipart：contact_name/contact_phone/file；行锁+报名截止+防重复）
  · `GET /portal/registrations` · `POST /portal/tenders/{id}/bid`（multipart：price/comment/file；报名审核通过前置 96003，截止 96002，同项目重复提交即改标覆盖）
  · `GET /portal/bids`（列表含 tenderStatus/regDeadline/bidDeadline 供工作台倒计时）· 本人附件下载 `GET /portal/registrations/{rid}/attachment`、`GET /portal/bids/{bid}/proposal`
- 门户附件落 `uploads/portal/`（扩展名白名单 + 50MB 上限同内部）；purge 清单含 pur_tender* / partner_user / uploads/portal。
- 前端入口 `/portal`（PortalRegister/PortalLayout/PortalTenderList/PortalTenderDetailPanel/PortalMy），
  独立 axios 实例（token key `bs.portal_token`，401 回 `/login?tab=partner&redirect=...`，无 refresh），路由守卫对 /portal 前缀走独立分支。
  合作方登录已内嵌主登录页 `/login` 的分段切换（员工/合作方，无图形码、无 MFA），旧路由 `/portal/login` → 重定向 `/login?tab=partner`（保留 redirect），
  `/portal/tenders/:id` → 重定向 `/portal/tenders?id=N`；门户"内部员工入口"与内部登录页"合作方登录"分段互跳。
  PortalLayout 接品牌设置（站点名/Logo）+ 语言切换；招标公告为单页左右布局（左清单支持本地检索/状态筛选，右详情面板，`?id=` 与地址栏同步，
  移动端单栏清单→详情带返回），公告匿名可看，报名/投标区匿名时显示登录/注册引导卡；
  内部招标详情抽屉提供"对外公告链接"复制（`/portal/tenders?id=N`）。
- 错误码（96xxx）：96001 招标状态不允许该操作 / 96002 已超过截止时间 / 96003 报名未通过审核不能投标 /
  96004 账号待审核或已停用 / 96005 账号已存在 / 96006 项目尚未定标 / 96007 账号已有报名/投标记录不能删除

## B2 客户自助体系（/crm 自助管理 + /task 在线委托 + /portal 客户自助）

> 需求来源：CSV 5（`docs/roadmap-2026-11.md` B2）。客户账号**不并入 `sys_user`**，沿用 `partner_user` 独立账号表 + 门户 token 体系。

### 账号模型（partner_user 扩展）
- `partner_user` 新增列：`account_type`（`supplier` 供应商 / `customer` 客户）、`perm_scope`（客户账号的权限范围，逗号分隔 `entrust,staff,tender`）、
  `manager_id` / `manager_name`（归属客户经理）、`staff_limit`（可登记的外来人员名额上限）。
- 注册即 `pending`，内部审核通过才可登录；`rejected` / `disabled` 不可登录（沿用门户 96004）。
- 客户账号的门户权限范围由 `perm_scope` 收敛：未授权能力在门户侧直接 404/403。

### 内部管理端 /crm（`crm/selfservice_router.py`，权限码 `crm:account:*` / `crm:staff:*`）
- 客户自助账号：
  - `GET /crm/accounts`（`crm:account:list` 或 `procurement:partner:list` 任一）分页，`q`（账号/公司/联系人/电话/邮箱）、
    `status` 页签（all/pending/enabled/rejected/disabled）、`filters[customer_id,manager_id]`、
    **`accountType`=`customer`（默认）/ `supplier` / `all`**（门户账号列表唯一入口，出参含 `customerName`）；
    `GET /crm/accounts/counts` 同 `accountType` 参数 → 各状态计数
  - `GET /crm/accounts/{aid}`（跨类型可读）· `POST /crm/accounts/{aid}/review`（仅客户自助账号）（`crm:account:review`，`{action:approve|reject, comment, customerId, customerName, managerId, managerName, permScope, staffLimit}`）
    · `POST /crm/accounts/{aid}/toggle`（`crm:account:edit`，启用/停用；重复审核 40005）
- 客户方人员备案（外来试验/支持人员）：
  - `GET /crm/partner-staffs`（`crm:staff:list`）分页，`q`（姓名/客户/电话）、`status` 页签（all/pending/approved/rejected/disabled）
    · `GET /crm/partner-staffs/counts` · `GET /crm/partner-staffs/{sid}`
  - `POST /crm/partner-staffs`（`crm:staff:create`，内部代登记）· `POST /crm/partner-staffs/{sid}/review`（`crm:staff:review`，
    `{action:approve|reject, comment, bizOwnerName, visitPerm, ndaSigned}`）· `POST /crm/partner-staffs/{sid}/toggle`（`crm:staff:edit`）
    · `POST /crm/partner-staffs/export`（`crm:staff:export`）
- 错误码（4xxxx）：40002 人员备案状态不允许该操作 / 40003 人员记录不存在 / 40004 客户账号不存在 /
  40005 客户账号状态不允许该操作 / 40006 客户账号未绑定客户主体

### 在线任务委托 /task（`task/entrust_router.py`，权限码 `task:entrust:*`）
- 状态机：`submitted 待受理 → accepted 已受理（发号 WT）→ dispatched 已生成任务 → closed 已关闭`；
  旁路 `rejected 已驳回` / `cancelled 已取消`；受理后驳回不可再受理（60010）。
- `GET /task/entrusts`（`task:entrust:list`）分页，`q`（单号/标题/客户）、`status` 页签、委托类型与来源过滤；
  `GET /task/entrusts/counts` → 各状态计数；`GET /task/entrusts/{eid}` → 详情（含明细行 items）
- `POST /task/entrusts`（`task:entrust:create`，业务经理代提交；`source=staff`）
  `POST /task/entrusts/{eid}/review`（`task:entrust:review`，`{action:accept|reject, comment, bizOwnerId, bizOwnerName, handlerId, handlerName}`）
  —— 受理时自动取号 `WT`（`app/services/numbering.py`，biz_type `entrust`）并抄送业务负责人（站内通知）
  · `POST /task/entrusts/{eid}/dispatch`（`task:entrust:dispatch`，生成任务草稿并回写 `taskId/taskNo`；返回 `{entrust:{...}, taskId, taskName}`）
  · `POST /task/entrusts/{eid}/cancel`（`task:entrust:review`）· `POST /task/entrusts/export`（`task:entrust:export`）
- 错误码（6xxxx）：60010 委托单状态不允许该操作 / 60011 委托单不存在 / 60012 关联合同无效（非本客户 / 非已审批）

### 门户客户自助 /portal（独立认证，客户账号）
- `POST /portal/auth/register` 支持 `companyType=supplier|customer`（客户注册走 `customer`）
- `GET /portal/contracts` —— 本客户**已审批**合同（仅此可下单；必须具有 `entrust` scope，否则 96008）
- `GET /portal/entrusts` —— 本人的委托单；`POST /portal/entrusts`（提交委托）· `POST /portal/entrusts/{eid}/cancel`（撤回）
- `GET /portal/staff` —— 本人登记的外来人员；`POST /portal/staff`（登记来访人员）
- 门户侧仅暴露本人数据；内部 token 与门户 token 双向隔离（门户 token 访问内部接口一律 401）。

## B3 访客与安全体系（/visitor）

> 需求来源：CSV 6–17（`docs/roadmap-2026-11.md` B3）。独立 `visitor` 域，落库表 `visitor_zone` `visitor_visit`
> `visitor_approval` `visitor_credential` `visitor_access_log` `visitor_nda` `visitor_blacklist`
> `visitor_sample_handover` `visitor_alert`。
> **角色隔离**：访客与安全域权限**不挂业务角色**，单独设 `security_officer`（安保员）角色（种子演示账号 `security1 / Test@123456`）。

### 访客单状态机（visitor_visit）
`pending 待审批 → approved 已通过 → visiting 在访中 → left 已签离`；旁路 `rejected 已驳回` / `cancelled 已取消` / `overdue 滞留超时`。
- 审批链：`host 被访人 → dept 部门 → zone 敏感区域`。区域 `need_extra_approval=1` 时追加 `zone` 级；
  区域 `need_nda=1` 且未签 NDA **不放行**（98007）。
- 凭证核验：签入时按 `visitor_zone` 的授权范围 + 有效期判定，超窗（98005）/ 黑名单命中（98004）一律拒绝，
  **拒绝也写 `visitor_access_log` 与 `visitor_alert`**（先提交事务再抛错，审计留痕不丢）。

### 区域分级（visitor_zone，权限码 `visitor:zone:*`）
- `GET /visitor/zones`（`visitor:zone:list`）分页，`q`（编码/名称）、`status` 页签（all/enabled/disabled）
  · `GET /visitor/zones/counts` → 各状态计数
- `POST /visitor/zones`（`visitor:zone:edit`）· `PUT /visitor/zones/{zid}` · `POST /visitor/zones/{zid}/toggle`
  · `DELETE /visitor/zones/{zid}`（有历史通行记录时拒绝删除）
- 区域类型字典 `visitor_zone_type`：公共接待区 / 样车接收区 / 试验区 / 准备区 / 生产加工区 / 工具仪器间 / 数据机房。

### 访客登记与审批（权限码 `visitor:visit:*`）
- `GET /visitor/visits`（`visitor:visit:list`）分页，`q`（姓名/单位/单号/手机号）、`status` 页签、
  `filters[visitor_type|source|zone_id]`；`GET /visitor/visits/counts` → 各状态计数
- `GET /visitor/visits/stats` → `{visiting,pending,approved,todayCheckins,openAlerts}`（在访/待审批/今日签入/未处置预警）
- `GET /visitor/visits/{vid}` → 详情（含审批时间线 `approvals` 与样品交接 `handovers`；
  **0.79.0 列表查看统一**：另含四组关联数据供抽屉 Tab 陈列 —— `ndas`（NDA 签署）/
  `credentials`（通行凭证，**不下发 `code` 载荷**，只出编号）/ `accessLogs`（通行记录，
  只追加表取最近 20 条）/ `alerts`（预警，含 `alertTypeText`））
- `POST /visitor/visits`（`visitor:visit:create`）登记来访，签入/签离前自动取号 `VT`（biz_type `visit`）
- `POST /visitor/visits/{vid}/approve`（`visitor:visit:review`，`{action:approve|reject, comment, level}`）
  —— 驳回意见必填；`POST /visitor/visits/{vid}/cancel` · `POST /visitor/visits/export`（`visitor:visit:export`）
- `POST /visitor/visits/{vid}/checkin`（`visitor:visit:checkin`，`{method, device_id, credential_no}`）
  · `POST /visitor/visits/{vid}/checkout`（同上）—— 签入成功后自动下发 `visitor_credential`。

### 通行凭证（权限码 `visitor:credential:*`）
- `GET /visitor/credentials`（`visitor:credential:list`）分页，`q`（凭证号/姓名）
- `POST /visitor/credentials/verify`（`visitor:credential:verify`，`{credential_no, zone_id, method, device_id, direction}`）
  → `{pass, reason, credentialNo, visitId}` —— 门禁/闸机/梯控核验，放行与否均写审计日志
- `POST /visitor/credentials/{cid}/revoke`（`visitor:credential:edit`）作废凭证

### 合规审计日志（权限码 `visitor:audit:*`，**只追加不可删改**）
- `GET /visitor/access-logs`（`visitor:audit:list`）分页，`q`（访客/凭证/区域/设备）、
  `filters[event_type|result|method|visit_id|zone_id]`、`range[happened_at]`
- `GET /visitor/access-logs/summary?days=7`（`visitor:audit:report`）→ `{days,since,total,denied,byDay,byEvent}`（通行应急报表）
- `POST /visitor/access-logs/export`（`visitor:audit:export`）
- **只追加保证**：`visitor_access_log` 不含 `deleted` / `version` / `update_*` 列（`AppendOnlyModel`），
  API **不提供**任何 PUT/PATCH/DELETE，保留期 ≥180 天（`access-logs/summary` 的 `days` 上限 180）。

### 访客预警（权限码 `visitor:alert:*`）
- `GET /visitor/alerts`（`visitor:alert:list`）分页，`q`（描述/区域）、`filters[alert_type|status|level|visit_id]`
  · `GET /visitor/alerts/counts` → open/handled/ignored 计数
- `POST /visitor/alerts/scan`（`visitor:alert:handle`）滞留扫描 → `{scanned}`
- `POST /visitor/alerts/{aid}/handle`（`visitor:alert:handle`，`{status:handled|ignored, handle_remark}`）
- 预警类型：`overstay 滞留超时` / `tailgating 尾随进入` / `intrusion 闯入禁区` / `zone_denied 越权访问` / `blacklist 黑名单命中`。

### NDA 电子签（权限码 `visitor:nda:*`）
- `GET /visitor/nda`（`visitor:nda:list`）分页，`q`（编号/签署人/单位）· `GET /visitor/nda/counts`（signed/expired/revoked）
- `POST /visitor/nda`（`visitor:nda:sign`）签署 —— 存 `evidence_hash` 存证哈希防篡改，状态 `signed`
  · `POST /visitor/nda/{nid}/revoke`（`visitor:nda:sign`）作废

### 黑名单（权限码 `visitor:blacklist:*`）
- `GET /visitor/blacklist`（`visitor:blacklist:list`）分页，`q`（姓名/证件号/电话）· `GET /visitor/blacklist/counts`
- `POST /visitor/blacklist`（`visitor:blacklist:edit`）· `PUT /visitor/blacklist/{bid}` · `POST /visitor/blacklist/{bid}/toggle`

### 样品 / 样车交接（权限码 `visitor:handover:*`）
- `GET /visitor/handovers`（`visitor:handover:list`）分页，`q`（交接单号/样品编号/条码）、`filters[visit_id|sample_type|status|prototype_id]`
- `POST /visitor/handovers`（`visitor:handover:create`）登记交接，可关联访客单（`visit_id`）反查带入的样品/样车。
- 样品三台账单向收敛（0.27.0）：入参可带 `prototypeId`（`ast_prototype.id`），出参补 `prototypeId` / `prototypeCode`
  （列表、详情、访客单详情 `handovers[]` 均带）。显式 `prototypeId` 优先，否则按样品编号 / 条码在样件台账里
  **唯一**匹配；匹配不到保持未关联（不猜、不新建）；显式 id 指向不存在的样件 → 10002。

### 对外免登录自助预约（`/public/visit`，0.44.0）

> **无任何 `Depends(get_current_user)`** —— 微信里点开就能填。与门户侧共用 `vis_visit` 表、
> 同一套审批绑定（`biz_type=visitor_visit`）与同一套凭证/二维码，**只差入口鉴权**：
> 门户认 `partner_user` 账号，这里只认 `public_token`（bearer 凭证）。
> 业务逻辑在 `visitor/public_service.py`，路由在 `visitor/public_router.py`（prefix `/public/visit`，`main.py` 挂 `/api/v1`）。

- `GET /public/visit/companies?q=` —— 往来单位联想，**只回 `{items:[{name}]}`**（≥2 字符才查、≤10 条、
  不分页不给总数；内部 `GET /crm/customers/options` 的联系人电话/税号一律不下发）。限流 30 次/分钟/IP
- `GET /public/visit/zones` —— 可申请区域（仅启用）：`{id,name,zoneType,zoneTypeText,securityLevel,needNda}`。限流 60 次/分钟/IP
- `GET /public/visit/invite?token=` —— 员工邀请链接的预填数据，**只回 `{hostName, hostDeptName}`**。限流 30 次/分钟/IP
- `POST /public/visit/apply`（201）—— 提交预约并发起审批（被访人在线审批）。
  入参 `PublicVisitIn`：基础必填（`visitorName` / `phone` / `visitorCompany`）+ 来访信息
  （`hostName` / `hostDept` / `purpose` / `zoneIds` / `planStart` / `planEnd` / `ndaSigned` / `remark`）
  + 证件（`idType` / `idNo`）+ 车辆与同行（`plateNo` / `companionCount`(≤20) / `companionNames`）
  + 可选 `inviteToken`（带邀请链接时**被访人由令牌决定**，不走姓名解析）。
  出参 `{visitNo, token, status, statusText}`。**限流 IP 5 次 + 手机号 3 次 / 10 分钟**
- `POST /public/visit/lookup` `{visitNo, phone}` —— 换查询令牌，出参 `{visitNo, token}`（**不返单据**）；
  未命中与手机号不符**一律 98015**（防单号枚举）。限流 IP 5 次 + 单号 5 次 / 10 分钟
- `GET /public/visit/my?token=` —— 单据白名单 + `timeline[{action,nodeName,at}]` + `canCancel`。限流 60 次/分钟/IP
- `POST /public/visit/cancel?token=` `{remark}` —— 自助取消（**先撤回审批实例**再置 `cancelled`）。限流 10 次/分钟/IP
- `GET /public/visit/qr?token=` —— 通行凭证二维码（`image/svg+xml`，非 JSON 媒体类型 → 不被信封包裹，前端走 blob）

**对外不暴露（硬口径）**：员工名单、审批人、审批意见、内部单据 id、`flowInstanceId`、`hostUserId`、
`customerId`、完整证件号（出参一律 `mask_id_no` 掩码）、`vis_credential.code`、内部陪同人 `escortNames`。
`public_token` 不写日志、不进审计 detail、不出现在任何列表出参。
**对外不做**：自助签到/签离（门岗签）、黑名单预检（门岗签到时才拦并留痕）、短信验证码前置。
**被访人解析**只在带完整表单的提交里做（不做独立「校验被访人」端点 —— 那等于员工存在性探测接口）：
0 条 → 98016；多条且给了 `hostDept` 仍不唯一 → 98017。

### 邀请链接与门岗看板（内部，0.44.0）

- `POST /visitor/invites`（`visitor:visit:create`）→ `{url, expireAt, hostName}`。
  令牌是**无状态 HMAC**（`visitor/invite.py`，签名密钥 `sha256("bizsys:visitor-invite:" + jwt_secret)`，
  7 天自然过期、**不可提前作废**）—— 它只负责**预填并锁定被访人**，真正的闸门仍是「被访人审批」。
  `url = {portal_base_url 或请求来源}/v/apply?invite=<token>`
- `GET /visitor/guard/board?scope=today|tomorrow|all&date=&status=`（**`visitor:guard:view`**）
  → `{items, counts, scope, date}`；`counts` 在 `status` 过滤**之前**统计（limit 500，按 `plan_start` 升序）。
  **不复用 `GET /visitor/visits`**（那是 `visitor:visit:list` 的分页列表，含证件号掩码与导出列）。
  签到 / 签离仍走 `POST /visitor/visits/{vid}/checkin|checkout`（`visitor:visit:checkin`）——
  **不新增第二个权限码**；纯门岗账号由管理员授权 `visitor:guard:view` + `visitor:visit:checkin` 两个码即可。

### 门岗流程数字化（内部，0.85.0）

> 公司访客管理逻辑落地一期：不开车 / 开车访客的现场手续（证件留存、手机保密套、发卡回收）
> 与预约人资格（按角色）。**不新增权限码** —— 全部复用 `visitor:visit:checkin`。

- `POST /visitor/visits/{vid}/frontdesk`（`visitor:visit:checkin`）`{idDeposit?, phoneDeposit?, cardNo?, cardReturn?}`
  —— 门岗手续：身份证留存/取回、手机保密套寄存/取回、访客卡发放（登记卡号）/回收。
  字段**传了才动**（`None` = 不动）；状态存 `vis_visit`（`id_deposit` / `phone_deposit` / `card_no` /
  `card_issued_at` / `card_returned_at`），事件留痕写 `vis_access_log`（`deposit` / `card_issue` / `card_return`，只追加）。
  发放/寄存要求状态 ∈ `approved|visiting`；回收卡在 `visiting|overdue|left` 都允许（签离后补还）；
  **未回收前再发卡 → 98001**。签离时卡未归还 → 低级别预警（不阻断签离）。
- `POST /visitor/guard/scan-checkin`（`visitor:visit:checkin`）`{payload}` —— 扫码签到：
  二维码载荷是短链 `…/portal/visits/{id}/pass?code={凭证码}`（扫码枪键盘模拟会打进整段 URL），
  解析 `code=` → 定位凭证 → 单据 → 走与手动签到**完全一致**的四道校验（黑名单/时间窗/凭证有效性）。
  未识别 → 98006；兼容直接粘贴裸凭证码。
- **签入即通知预约人**：`check_in` 成功后给 `host_user_id` 发站内通知「访客已到提醒」（下楼接待）。
- **预约人资格（按角色）**：`sys_role.visit_book_scope` ∈ `all`（默认）/ `no_vehicle`（不可作开车访客预约人）/
  `none`（不可预约）；用户多角色取**最严**，无角色回落 `all`（存量行为不变）。
  三个建单入口统一校验（`visitor/service.py::assert_host_can_book`）：对外 H5 `apply` / 门户 `create_visit` /
  内网 `POST /visitor/visits`（给了 `host_user_id` 才校验）；不满足 → **98019**。
  角色管理页（`RoleList.vue`）维护该字段（`admin:role:edit`）。
- 出参：`_out_visit` 与门岗看板 items 均增 `idDeposit` / `idDepositedAt` / `phoneDeposit` /
  `phoneDepositedAt` / `cardNo` / `cardIssuedAt` / `cardReturnedAt`。

### 错误码（98xxx）
98001 状态不允许该操作 · 98002 记录不存在 · 98003 区域不存在 · 98004 命中黑名单 · 98005 超出计划来访时间窗
· 98006 凭证无效 · 98007 未签 NDA 不予放行 · 98008 重复登记
· 98015 对外查询令牌无效 / 单号与手机号不匹配 · 98016 未找到该被访人 · 98017 存在同名被访人（需补部门）
· 98018 邀请链接无效或已过期 · 98019 预约人不具备该来访类型的预约资格（0.85.0）

### VIP 通行卡（内部，0.86.0）

> 公司访客管理逻辑二期：VIP 客户由办公室发放一定期限的权限卡、客户自己持有 ——
> 车辆进员工停车场、人员直接进园区及可进入区域。新表 `vis_vip_pass`（迁移 `f12b3c4d5e6`）。

- **与单次访客单的区别**：不绑审批流、期限可跨月、卡由客户持有；**过期是读时状态**
  （`valid_to < now` 即过期，库里只有 `active/suspended/revoked`，与计量 statusHint 同套路）。
- 端点（权限码 `visitor:vip:{list,create,edit,delete}`，种子 `VISITOR_PERMS` 整域授予安保员）：
  - `GET /visitor/vip-passes`（列表；`status=expired` 为读时视图，路由内单独下推条件 ——
    **`apply_list_filters` 有内建「status 单独放行」，不过滤掉会恒空集**，见 `_StatusStripParams`）
  - `GET /visitor/vip-passes/counts`（含 `all` 与 `expired`）
  - `POST /visitor/vip-passes`（发放：`pass_no` 自动取号 VP 前缀；区域校验 98003；失效须晚于生效）
  - `PUT /visitor/vip-passes/{pid}`（编号与发放人不可改）
  - `POST /visitor/vip-passes/{pid}/toggle?status=active|suspended|revoked`（**作废不可逆**）
  - `DELETE /visitor/vip-passes/{pid}`（回收站）
  - `POST /visitor/vip-passes/verify` `{identifier, device_id?}`（**`visitor:visit:checkin`**，门岗核验）
    → `{pass, reason, passNo?, holderName?, plateNo?, zoneNames?, validTo?}`；**不抛错**，
    核验事件写 `vis_access_log`（通过 `zone_enter` / 拒绝 `denied`，`credential_no` 位记 VIP 编号）；
    黑名单命中 → 拒绝 + 高级别预警。
- 证件号 AES-GCM 密文（域 `vis-vip-idno`，与访客单 / NDA / 黑名单域分隔），出参一律掩码。
- 编号规则 `visitor_vip`（VP 前缀、按日）已登记 `NUMBER_RULES` + `NUMBER_BIZ_LABELS`；
  表已登记 `_PURGE_TABLES`（访客组）。菜单 `menu.vipPasses` → `/visitor/vip-passes` → `visitor/VipPassList`。

### 货运车辆登记（内部 + 对外免登录，0.87.0）

> 公司访客管理逻辑三期（场景 4，双墩路大门）：发货人 H5 提前登记 → 司机证件与手机门卫留存
> （**车辆不得直接进入园区**）→ 收货人到门口带车辆进入园区 → 离场登记。新表 `vis_freight`（迁移 `g12b3c4d5e6`）。

- 状态机：`registered`（已登记）→ `escorted`（已接车）→ `left`（已离场）；`registered` 可 `cancelled`。
- **接车前置闸门**：证件与手机**都已留存**才允许 `escort`（公司规则硬编码在 `freight.escort`，98001）。
- 内网端点（权限 `visitor:freight:{list,create,edit,delete}` 入 `VISITOR_PERMS`）：
  - `GET /visitor/freights` / `/counts`（静态路径在 `/{fid}` 之前）
  - `POST /visitor/freights`（代录；接收人给 id 用 id，否则按姓名解析）
  - `POST /visitor/freights/{fid}/deposit`（**`visitor:visit:checkin`**，门岗留存：证件三选一
    idcard/driver_license/vehicle_license + 证号（AES-GCM 密文域 `vis-freight-docno`，出参掩码）+ 手机）
  - `POST /visitor/freights/{fid}/escort` / `/leave`（**`visitor:visit:checkin`**；离场自动登记证件/手机取回）
  - `POST /visitor/freights/{fid}/cancel`（`visitor:freight:edit`）/ `DELETE`（回收站）
- 对外免登录（`freight_public_router.py`，前缀 `/public/freight`，与访客自助预约同安全口径）：
  `POST /register`（限流 IP 5 + 手机号 3 / 600s）· `POST /lookup`（单号+手机号换令牌，防枚举一律 98015）·
  `GET /my?token=`（**白名单出参** `freight_public_out`：不回接收人 id / 司机证件 / 内部 id / token）·
  `POST /cancel?token=`（仅接车前）。
- **接收人解析**与访客被访人同口径（手填姓名 + 服务端解析，0 条 98016 / 重名 98017；
  不做独立校验端点）；登记成功 → 给接收人发「货运车辆待接车」站内通知。
- 留存 / 接车 / 离场事件写 `vis_access_log`（`credential_no` 位记货运单号，只追加）。
- 前端：内网 `visitor/FreightList`（菜单 `menu.freightRegisters`，首列入口 + 右侧抽屉）；
  对外 H5 `/v/freight`（登记）+ `/v/freight/my`（查询/取消），入口在 `/v` 首页；
  令牌本机存储 `bs.freightTokens`（`freightTokens.ts`，与 `bs.visitTokens` 同套路）。

## 合同 /contract
- 状态机：`draft 草稿 → approving 审批中 → approved 已通过 / rejected 已驳回（可改后重新提交）/ voided 已作废`；审批中禁止编辑。
- `GET /contract/contracts` 分页：
  `{id,contractNo,name,customerId,customerName,contractType,subjectType,amount,startDate,endDate,payCycle,delivery,sealType,handlerId,handlerName,frameworkNo,quotationId,paymentOrg,remark,status,flowInstanceId,attachments:[{id,fileName,size}],createTime,updateTime}`
- `POST /contract/contracts` · `PUT /contract/contracts/{id}`（仅 draft/rejected）· `DELETE`（仅 draft → 逻辑删）
  校验：amount 必须 >0 且 ≤ 999999999999.99（Numeric(14,2) 口径）；endDate 不得早于 startDate（违反 422/10001）；
  `quotationId`（0.28.0，来源报价单，与 `sales_quotation.contract_id` 双向链）给了就必须存在，否则 10002；
  报价转合同（`sales/service.py::to_contract`）自动回填。
- `POST /contract/contracts/{id}/submit` → 启动审批（创建 approval instance，状态→approving）
- `POST /contract/contracts/{id}/void` → 作废（审批中需先撤回；已作废 50001）
- `GET /contract/contracts/{id}` 详情（含附件、审批时间线可选）
- `POST /contract/contracts/{id}/attachments`（multipart file）· `GET /contract/attachments/{fileId}`（下载流）
- `DELETE /contract/attachments/{fileId}`（contract:edit；仅 draft/rejected 合同可删，审批中 50002；逻辑删 + 审计）
- `POST /contract/contracts/export` · `GET /contract/contracts/options`（仅 approved；要求 `contract:list` / `contract:create` / `task:create` 任一权限）
- `GET /contract/contracts/framework-options?customer_id=&q=&limit=` → `[{id,label,sub,customerId,customerName}]`
  （仅 approved 且 contract_type=framework 的合同；id=框架合同号，编辑合同"框架合同号"下拉用，可按客户过滤）
- `GET /contract/contracts/counts`（沿用 contract:list）→ `{draft,approving,approved,rejected,voided,all}`（状态页签计数）
- `POST /contract/contracts/ai-parse`（contract:create，multipart file；pdf/docx/txt 文本提取，jpg/png 走多模态视觉模型）
  → `{fields:{name,customerName,amount,startDate,endDate,payCycle,delivery,sealType,paymentOrg,contactPerson,contactPhone,remark},customerCandidates:[{id,name}],source:"ai"}`；
  仅返回草稿不落库，客户候选由人工选择绑定；未配置/停用 65001，解析失败 65004
- `POST /contract/contracts/ai-risk-review`（contract:create，multipart：`payload`=表单字段 JSON 字符串，
  `file`/`attachment_id` 二选一可选作合同原文——file 限 pdf/docx/txt/jpg/png，attachment_id 取已上传附件）
  → `{risks:[{level:"high|mid|low",clause,issue,suggestion}],missingClauses:[],summary,withText}`；
  仅展示不落库（前端可复制/追加到备注由人工保存）；未配置 65001，停用 65002，解析失败 65004
- 权限码：`contract:list/create/edit/submit/delete/list:export`

## 销售 /sales（AI 报价：模板 → 报价单 → 审批 → 发送 → 反馈 → 转合同；设计见 docs/sales-quotation-design.md）
- 报价模板（`sales_quote_template`，(key, tpl_version, deleted) 唯一；版式全部收进 layout_json：
  headerHtml/introHtml/termsHtml/footerHtml/validDays/itemColumns[spec/unit/remark 白名单]）：
  - `GET /sales/templates`（全量）· `GET /sales/templates/options`（published 下拉，挂 sales:quote:create）
  - `POST /sales/templates` · `PUT /sales/templates/{id}`（仅 draft）· `GET /sales/templates/{id}`
  - `POST /sales/templates/{id}/new-version`（复制为 draft 新版本）· `POST /sales/templates/{id}/publish`
    （同 key 旧 published 版自动停用）· `POST /sales/templates/{id}/disable` · `DELETE`（仅 draft 且无引用，逻辑删）
  - 预置 3 套：standard 标准报价单 / simple 简洁版 / bilingual 中英文版（种子幂等）
- 报价单（`sales_quotation` + `sales_quotation_item` + `sales_quote_send_log`）：
  - 状态机：`draft 草稿 → approving 审批中 → approved 已通过 / rejected 已驳回（可改后重提）→ sent 已送达
    → accepted 客户接受 / declined 客户拒绝`；`voided 已作废` 预留。明细金额服务端重算（qty×unit_price），不信任前端合计
  - `GET /sales/quotations` 分页（q/status 页签）· `GET /sales/quotations/counts` · `GET /sales/quotations/export`（xlsx）
  - `POST /sales/quotations` · `PUT /sales/quotations/{id}`（仅 draft/rejected；选模板时落 layout_snapshot）·
    `DELETE`（仅 draft，逻辑删）· `GET /sales/quotations/{id}`（详情 + timeline + sendLogs）
  - `POST /sales/quotations/{id}/submit`：校验明细≥1、合计>0、valid_until≥today、模板 published（64002）；
    发 BJ 编号（编号规则 quotation，daily）+ 启动审批（biz_type=sales_quotation，定义 quote_approve：部门负责人→分管领导）
  - 审批事件订阅：通过 → approved（auto_send 且 contact_email 时自动发邮件留痕，异常不阻断）；
    驳回 → rejected；撤回 → draft
  - `POST /sales/quotations/{id}/send` `{channel:email|print|download, recipient?}`（仅 approved/sent）：
    email 复用 SMTP 设置（未配置走调试通道），print/download 仅留痕；全部落 send_log（result=real/debug/marked/skipped/failed）
  - `POST /sales/quotations/{id}/feedback` `{action:accept|decline, note?}`（仅 approved/sent）→ accepted/declined
  - `POST /sales/quotations/{id}/to-contract`（仅 accepted；幂等：已转返回 64004）→ 生成 ctr_contract 草稿
    （contract_type=sales，名称/金额/客户/联系人预填，备注注明来源单号）并回写 contract_id
  - `POST /sales/quotations/ai-generate` `{customerId, templateId?, requirement}` → 三级回退：
    AI 未配置 → 模板默认（source=template/ai_not_configured）；AI 失败或 JSON 结构非法 → 复制该客户最近报价
    （source=history，remark 标注复制来源）→ 无历史 → 模板兜底（source=template/ai_failed）；
    成功时 source=ai，金额仍服务端重算。结果不落库，ai_meta 由前端保存时透传。
    已接入 AI 中心网关（feature=quote）：功能停用 → 模板回退（fallbackReason=feature_disabled）；
    配额超限不静默回退，直接抛 65003
  - AI 配置在系统设置卡片：`sys_config ai.enabled/ai.base_url/ai.api_key(加密)/ai.model/ai.vision_model/ai.timeout`，
    OpenAI 兼容 `POST {base_url}/chat/completions`，429/5xx/网络重试 3 次；环回/内网端点自动绕过系统代理
- 权限码：`sales:quote:list/create/edit/submit/send/feedback/to-contract/export`（biz_user 默认）+
  `sales:template:list/create/edit/publish/delete`（默认仅 super）
- 错误码：64001 当前报价状态不允许该操作 / 64002 模板未发布 / 64003 模板键冲突 / 64004 报价单已转合同
- 打印：无壳路由 `/sales/quotations/{id}/print`（浏览器打印另存 PDF；非 approved 系状态显示草稿水印）
- 菜单：销售系统区（menu.salesSystem）子项 报价管理（Quotations，`/sales/quotations`，componentKey `sales/QuotationList`）/
  报价模板（QuoteTemplates，`/sales/templates`，componentKey `sales/QuoteTemplateList`）；存量库归并经 `backend/scripts/migrate_nav_sales.py`（委托批次E）

## 审批中心 /approval（自研引擎）
- `GET /approval/tasks?tab=todo|done|initiated&page&size&q=&bizType=` →
  `{items:[{id,instanceId,bizType,bizId,title,status,nodeName,comment,initiatorName,assigneeName,createTime,actedAt}],...}`
  - todo=我待办(status=pending & assignee=me)；done=我已办；initiated=我发起的实例
  - `q` 按单标题模糊检索（各 tab 均生效）
  - `bizType`（camelCase 别名）限定业务类型（如 `oa`）—— 原 OA「与我相关」页（`GET /oa/related`）已并入本筛选，
    前端深链 `/approval?bizType=oa`，详情抽屉对 OA 单据额外回显表单（按当前待办节点字段权限掩码）
- `GET /approval/tasks/counts?bizType=` → `{todo,done,initiated,cc}`（页签计数，登录可用；`bizType` 同上）
- `GET /approval/tasks/export?tab=todo|done|initiated&q=&bizType=`（xlsx 流，与列表同为登录可用）
- `GET /approval/cc?page&size&unread=&q=&bizType=`（抄送我的；`q` 按标题模糊检索，`bizType` 同上）
- `GET /approval/instances/{instance_id}` → 实例快照 + 时间线（含 formSnapshot、records）；仅实例相关人或 `approval:view`，否则 403/20002
- `GET /approval/instances/{instance_id}/timeline` → 同上访问控制
- `GET /approval/instances/{bizType}/{bizId}/timeline` →
  `{instanceId,status, currentNode, records:[{action:"start|agree|reject|withdraw|add_sign|transfer",operatorName,nodeName,comment,at}]}`
- `POST /approval/tasks/{taskId}/approve` `{comment}` · `/reject` `{comment}`（意见必填）
- `POST /approval/tasks/{taskId}/transfer` `{toUserId,comment}` · `/add-sign` `{approverId,comment}`
- `POST /approval/instances/{instanceId}/withdraw`
- `POST /approval/instances/{instanceId}/ai-assist`（登录可用，但限实例相关人：发起人/节点审批人/被抄送人，或持 approval:view；否则 20002）
  → `{summary,highlights:[],risks:[{level:"high|mid|low",text}],opinion,customerHistory?}`：
  上下文=单据快照（值截断）+提交说明+合同类单据按权限附客户历史统计（合同数/均价/偏离/近90天相近单/累计到账）；
  建议不落库，意见草稿由人工引用到审批意见框修改后随审批动作提交；未配置 65001，停用 65002，解析失败 65004
- 管理端：`GET /approval/definitions` · `POST /approval/definitions` · `PUT /approval/definitions/{id}`
  · `DELETE /approval/definitions/{id}`（admin:flow:edit；有运行中实例时拒绝，逻辑删）
  定义结构：`{id,code,name,bizType,enabled,nodes:[{seq,nodeName,approverType:"USER|ROLE",approverValue,approverName}]}`
- `POST /approval/definitions/ai-suggest`（admin:flow:edit，feature `flow_route`）`{bizType,name?,amount?,category?}` →
  `{nodes:[{nodeName,approverType,approverValue,approverName,signMode}],rationale}`：
  上下文=启用用户/角色清单（各≤50）+ 同 bizType 现有定义节点摘要（每 code 最新版 ≤5 条）；
  USER/ROLE 审批人逐一服务端校验存在且启用并回填 approverName，组织类型仅校验兜底角色 code，
  非法节点丢弃、全丢 65004；建议不落库，前端「采纳」才替换编辑中的节点（采纳后强制简易模式）
- `GET /approval/flow-capabilities`（**仅登录**）→ `{items:[{bizType,label,managed,enabled,definitionReady,submitFrom[],statuses:{approving,approved,rejected,withdrawn},submitPerm}]}`：
  流程能力清单，供各单据页判断「提交审批」还是「人工直通」；`enabled` 来自流程总开关 `flow.<bizType>.enabled`。
  见「流程驱动 / 事件驱动（F5）」章节
- 错误码：70001 无待办 / 70002 非当前审批人 / 70003 意见必填 / 70004 已有进行中实例 / 70005 流程已启用不允许人工直通 / 70006 流程已停用不允许提交审批

## 人事行政 /hr（工时填报：业务系统合同/任务 ↔ 人事数据的关联起点）
- 表 hr_timesheet：用户/工作日期/任务（快照 task_no/task_name/contract_id/contract_no/customer_id/customer_name）
  /hours Numeric(4,1)（>0 且 ≤24、0.5 步进，服务端校验）/content（必填 ≤500）/remark/status draft|submitted；
  (user_id, work_date, task_id, deleted) 唯一（软删写行 id，同 oa_form 模式）。
- 规则：可填报任务口径 = 任务 status=in_progress 且已关联合同；日期不允许未来（63004）；
  同人同日同任务防重 63001；提交后只读（改/删/重复提交 63002），本人可 withdraw 退回草稿再改；
  草稿可改可删；操作仅本人（他人 403）。
- 用户侧（hr:timesheet:create）：
  `GET /hr/timesheets/options/contracts?q=`（仅 approved 合同，远程检索）
  · `GET /hr/timesheets/options/tasks?contractId=&q=`（该合同下进行中任务，带客户名）
  · `GET /hr/timesheets/day?date=` → `{items,totalHours}` · `GET /hr/timesheets/week?date=` → 周一至周日逐日 `{date,totalHours,count,future}`
  · `POST /hr/timesheets`（201；body.submit=true 即保存并提交）· `PUT /hr/timesheets/{id}`（仅草稿）
  · `DELETE /hr/timesheets/{id}`（仅草稿）· `POST /hr/timesheets/{id}/submit` · `POST /hr/timesheets/{id}/withdraw`
  · `POST /hr/timesheets/ai-prefill`（hr:timesheet:create，feature `hr_prefill`）`{taskId,workDate}` →
    `{hours,content,basis:{progressCount,recentCount,dayUsedHours}}`：
    上下文=该任务最近 5 条进度日志 + 本人该任务最近 5 条工时 + 当日已报合计；
    hours 服务端 0.5 步进取整 clamp [0.5,24]、content 截 500；只回草稿不落库，人工修改后随保存/提交落库
- 我的工时（hr:timesheet:list）：`GET /hr/timesheets/my?status=&q=&range[work_date]=YYYY-MM-DD|YYYY-MM-DD&sort=&page&size`
  （q 按任务/合同/客户/内容模糊）· `GET /hr/timesheets/my/counts` → `{draft,submitted,all}`
  · `GET /hr/timesheets/my/export`（xlsx 流，复用 my 过滤）
- 工时统计（hr:timesheet:stats；仅 submitted 计入）：
  `GET /hr/timesheets/stats?dimension=task|contract|user&dateStart&dateEnd&deptId&userId&taskId`
  → `{dimension,rows,grandTotalHours}`（task 维度含 entryCount/userCount；contract 加 taskCount；user 加 deptName/taskCount/dayCount）
  · `GET /hr/timesheets/stats/detail?userId=&dateStart&dateEnd&taskId&page&size`（人员下钻明细）
  · `GET /hr/timesheets/stats/options?kind=dept|user|task&q=`（筛选项远程检索：dept/user 取有工时记录者）
  · `GET /hr/timesheets/stats/export`（hr:timesheet:stats:export，xlsx 按维度列）。
  遗留：部门经理行级数据范围未做（统计暂为全量视角，按需授权）。
- 权限码：hr:timesheet:create / hr:timesheet:list / hr:timesheet:list:export（biz_user 种子含此三项）
  / hr:timesheet:stats / hr:timesheet:stats:export（默认仅 super，按需分配）。
- 错误码：63001 同人同日同任务已填报 / 63002 当前工时状态不允许该操作 / 63003 任务不可填报（需进行中且关联合同）/ 63004 不允许填报未来日期。
- purge 清单含 hr_timesheet（硬删，先于 task_task）。

## OA /oa
- `GET /oa/instances/my?status=&page&size&q=`（oa:my；`q` 按单号/表单名模糊检索）·
  `GET /oa/instances/my/export?status=&q=`（xlsx 流，沿用 oa:my）
- `GET /oa/instances/my/counts`（沿用 oa:my）→ `{running,approved,rejected,withdrawn,terminated,all}`
- ~~`GET /oa/related`~~ / ~~`GET /oa/related/counts`~~：**已下线**（权限码 `oa:related` 随 `OaRelated` 菜单退役）——
  OA 待办/已办/抄送改走审批中心 `GET /approval/tasks?bizType=oa` · `/approval/tasks/counts?bizType=oa` · `/approval/cc?bizType=oa`
- OA 统计**只有管理侧一个入口** `GET /oa/admin/stats`（`oa:admin:stats`）→ 申请量/在办量/平均审批时长/近 6 月趋势
  + `backlog`（各模板积压待办）；原用户侧 `GET /oa/stats`（`oa:stats:view`，与它同一份聚合、只差 `with_backlog`）已下线
- 管理端单据检索：`GET /oa/admin/instances?status=&keyword=&stuckDays=&page&size`（oa:admin:handle）·
  `GET /oa/admin/instances/counts` → `{running,approved,rejected,withdrawn,terminated,all}`
- `POST /oa/ai-prefill`（oa:apply，feature `oa_prefill`）`{formId}` → `{data,filledKeys,historyCount}`：
  按本人同 form.key 最近 3 条历史申请预填；仅 text/textarea/number/money/date/daterange/select/radio/checkbox
  可预填（file/user/resource/布局控件不预填）；select/radio 值须 ∈ options、checkbox ⊆ options、number/money 数值化，
  非法 key/值服务端丢弃；无历史直接回空不调 AI；只回草稿不落库
- 异常干预（oa:admin:handle）：`POST /oa/admin/instances/{id}/ai-anomaly`（feature `flow_anomaly`）→
  `{stuck:{nodeName,pending:[{assigneeId,assigneeName,hours}]},signals:[],analysis,suggestions:[{type:urge|transfer|restart|other,text,userId?,userName?}]}`：
  signals 服务端确定性生成（审批人停用/锁定、滞留时长 vs 同表单历史中位处理时长、组织节点解析不到人）；
  AI 只产 analysis/suggestions，转办人选只信服务端按 userName 匹配回的 userId；仅 running 且绑流程的单据
  · `POST /oa/admin/instances/{id}/urge`（非 AI、不受开关约束）`{comment?}` → `{instanceId,urged}`：
  给当前全部待办人各写一条 sys_notify（link=/approval）+ 审计 oa_urge；人工点击才发送
- 资源控件检索（oa:apply，OA 填写人只读）：
  - `GET /oa/resources/meta` → `[{type,label,fields:[{key,label}]}]`
    （type ∈ customer/contract/task/report/dept/user/oa_instance；fields 为可带出字段清单，设计器配 mappings 用）
  - `GET /oa/resources/{rtype}?q&page&size` → `{items:[{id,label,sub,fields:{...}}],total}`
    合同只列 status=approved；oa_instance 只列本人可见（申请人/有待办/已办/被抄送）；dept/user 只列 enabled
- 表单字段 schema 扩展（全部可选，存量兼容；提交时服务端同语义校验）：
  - 条件逻辑：`showWhen/requiredWhen/readonlyWhen` = `{logic:"and|or",rules:[{field,op,value}]}`，
    op ∈ eq/ne/gt/gte/lt/lte/contains/empty/not_empty；showWhen 不满足 → 隐藏且服务端跳过校验
  - 控件联动：`cascade:{parent,map:{父值:[可选选项]}}`（父值不在 map 回退全选项）；
    `optionsSource:"manual|dict"` + `dictType`（字典源不做选项成员校验）
  - 资源控件：`type:"resource"` + `resource` + `mappings:[{from,to}]`，值形状 `{id:int,name:str}`，选中后按 mappings 带出
  - 布局控件 `divider`/`text_block`（key 允许为空、不占数据位）；`span`(12/24)、`description`、`defaultValue`
  - schema_json 读写统一 camelCase（历史 snake_case 存量读取时归一化）

## 任务 /task
- 状态机（2026-10 精简）：`draft 创建待提交 → in_progress 分配执行中 → finished 已完成 → settled 已结算`，
  流程态 `approving 立项审批中` / `rejected 已驳回`，终态 `stopped 已停止`
  （原 assigning/assigned 并入 in_progress、closed 并入 finished，迁移 e5f6a7b8c9d0 改写存量；
  finished → settled 由财务模块创建结算单触发，见「财务」章节；
  财务进度 `settleStatus`（invoiced/paid）以徽标形式随列表/详情返回，不占主状态）
- `GET /task/tasks` 分页（宽表冗余）：
  `{id,taskNo,taskName,taskType,taskTypeLabel,contractId,contractNo,customerId,customerName,
    bizBlock,bizBlockLabel,deptId,deptName,ownerId,ownerName,content,partySystem,receiver,receiverUnit,
    planFinishDate,status,settleStatus,reportCount,sampleCount,createTime,updateTime}`
  检索：`q`（taskNo/taskName/customerName）、`status` 页签
- `GET /task/tasks/counts` → `{draft:1,in_progress:0,...}`（状态页签计数）
- `POST /task/tasks` `{taskName,taskType,contractId,content,receiver,receiverUnit,bizBlock,deptId,planFinishDate,partySystem,items:[],samples:[]}`
  → 自动 `taskNo`；仅允许选择 `approved` 合同（否则 60002）
- `PUT /task/tasks/{id}`（仅 draft/rejected）· `DELETE`（仅 draft）
- 状态动作：`POST /task/tasks/{id}/submit|finish|stop`（非法流转 60001；submit 触发站内通知；
  finish 时存在 needReport=1 且未签章（reportStatus≠sealed）的条目 → 60003，消息列出未完成条目）
  - 合法流转表：`draft/rejected --submit--> approving`（绑定立项定义）或 `in_progress`（直通）；
    `approving` 审批通过 `--> in_progress`；`in_progress --finish--> finished`；
    `draft/approving/rejected/in_progress/finished --stop--> stopped`（终态）
  - 前端按钮：draft/rejected 显示「提交分配」(submit)；in_progress 显示「完成」(finish)；
    非终态显示「停止」(stop)
- `GET /task/tasks/{id}` → 详情含 `items[]` `samples[]` `logs[]`
  （`logs` 为该任务全部样品的 `task_sample_flow` 流水，按时间倒序：
  `[{id,sampleNo,action:"in"|"out",operatorName,createTime,remark}]`）
- 子条目 `task_item`：`{id,itemCode,name,std,dept,inspector,qty,settleType,needReport,reportNo,reportStatus}`
  嵌套路由 `POST /task/tasks/{id}/items` · `PUT /task/items/{itemId}` · `DELETE /task/items/{itemId}`
  `needReport=true` → 自动分配 `reportNo`（BG 规则）
- 样品 `task_sample`：`{id,sampleNo,name,model,vin,vehicleType,sampleDate,inStock:"in"|"out",pendingOrder,prototypeId,prototypeCode}`
  - 样品三台账单向收敛（0.27.0）：`prototypeId` / `prototypeCode` **单向**指向样件台账 `ast_prototype`
    （样件台账不反向写、不双写）。入参可带 `prototypeId`（任务表单 `samples[]` 与样品单条新增/编辑均支持），
    不传时按 VIN / 样品编号在台账里**唯一**匹配；匹配不到保持未关联；显式 id 不存在 → 10002。
  - 任务保存时随表单**新增**的样品也写一条初始 `task_sample_flow`（`remark="任务保存时登记"`）。
- `POST /task/samples/ai-ocr`（task:edit，feature `sample_ocr`，multipart file：jpg/jpeg/png）→
  `{name,model,vin,vehicleType,sampleDate,source:"ai"}`；样品标签照片多模态提取草稿，不落库（人工核对后随任务/样品保存）
  `POST /task/tasks/{id}/samples`（sampleNo 自动 `任务号-01`）
  · `PUT /task/samples/{sid}`（存在未确认出入库单时禁止改 in_stock，60001）
  · `DELETE`（存在未确认出入库单时禁止，60001）
  · `POST /task/samples/{sid}/in` `/out` —— 统一走采购出入库流程：登记生成 StockOrder
    （order_type=in/out、source_type=sample、source_id=样品 id，明细带样品名/型号/VIN/编号，RK/CK 编号登记即发，
    审计 stock_order_create），返回样品带 `pendingOrder:{id,orderNo,orderType,status}`；样品 `in_stock`
    在采购侧 `POST /procurement/stock-orders/{oid}/confirm` 确认后才翻转并写 `task_sample_flow` 流水；
    有未确认单时重复登记 60001
  · `POST /task/samples/{sid}/stock-cancel` —— 取消未确认登记（单据逻辑删，样品状态不变）
  · `pendingOrder` 由查询派生（source_type=sample + status=registered），不落 task_sample 字段；
    详情 `samples[]` 与样品列表/导出行均带
- 跨任务样品列表（样品管理页，批次A）：
  `GET /task/samples` 分页（`task:sample:list`），行 = 样品字段 + `{taskId,taskNo,taskName,customerName,createTime}`；
  检索：`q`（样品编号/名称/VIN/任务名/客户名）、`status=in|out` 页签、`filters[prototype_id]`、
  `sort=create_time|sample_date|id:asc|desc`
- `GET /task/samples/{sid}/movements`（`task:sample:list`）→ `{items,total,prototypeId,prototypeCode}`：
  样品流转轨迹（0.27.0）。已关联样件台账时返回**该样件的全部流水**（任务样品出入库 + 样件借出归还 + 访客交接），
  未关联时只返回样品自己的 `task_sample_flow`。行结构
  `{source:"task_sample"|"prototype_loan"|"visitor_handover",action,at,refNo,sampleNo,sampleName,operatorName,counterparty,remark}`，
  按时间倒序。实现见 `app/services/sample_movements.py::timeline`。
- `GET /task/samples/counts`（`task:sample:list`）→ `{in,out,all}`
- `POST /task/samples/export`（`task:sample:list:export`，xlsx 中文表头，同列表过滤条件）
- `POST /task/tasks/export`
- 进度记录（表 task_progress_log，拍照记进度：AI 草稿 → 人工确认才落库）：
  - `GET /task/tasks/{id}/progress`（task:list）→ `[{id,percent,note,imagePath,source:ai|manual,operatorName,createTime}]`
  - `POST /task/tasks/{id}/progress/ai-image`（task:edit，multipart file 限 jpg/jpeg/png；仅 in_progress 任务）：
    照片存 uploads/task_progress/ + AI 视觉分析 → `{percent,note,imagePath}` 草稿（不落库；未配置/停用 65001，分析失败 65004）
  - `POST /task/tasks/{id}/progress`（task:edit，201）`{percent:0-100,note,imagePath?,source}`：人工确认登记（仅 in_progress，否则 60001）
  - `GET /task/progress-images/{logId}`（task:list）：进度照片流（按日志行鉴权，防路径遍历）
- 权限码：`task:list/create/edit/assign/submit/list:export`（delete/其他状态动作用 `task:edit`）、
  `task:sample:list`、`task:sample:list:export`（种子挂 super/biz_user）

### B5 任务字段扩展 / 工序流转 / 七维分配 / 全过程追溯
- **字段扩展**（`task_task` 新增列，仅在请求显式携带时覆盖，避免部分更新被默认值冲掉）：
  `planStartDate` `durationHours` `priority` `roleGroup` `meshCount` `solver`
  `computeResource` `computeCores` `computeNodes`
  - `roleGroup`（角色分组）请求未指定时按 `taskType` 派生：`cfd→sim` `model→model` `windtunnel/test→test`
    `outsource→outsource`（未登记的类型按类型本身归组）
  - 负责人未指定时按字典 `task_owner_rule`（value=任务类型，extra=角色编码）解析该角色在职用户，
    命中不到再回落到当前登录人
- **工序流转**（表 `task_process`，一任务多工序，`seq` 排序；同一任务**同时只允许一道工序进行中**）：
  - `GET /task/tasks/{id}/processes` → `{items:[{id,seq,processCode,processName,status,statusText,isCurrent,
    plannedStart,plannedEnd,actualStart,actualEnd,operatorId,operatorName,deptId,deptName,remark}],total}`
  - `POST /task/tasks/{id}/processes` `{processCode,processName,seq?,plannedStart?,plannedEnd?,operatorId?,operatorName?,deptId?,deptName?,remark?}`（201）
  - `PUT /task/processes/{pid}`（不可改已 done/skipped 的工序，60020）· `DELETE /task/processes/{pid}`（进行中不可删，60020）
  - `POST /task/processes/{pid}/start|finish|skip`（非法状态流转 60020）
  - 工序状态机：`pending 待开始 → running 进行中 → done 已完成`（`skipped 已跳过` 为旁路终态）
  - 当前工序回写任务 `processStage`（列表/详情直接可见「当前处于哪道工序」）
- **七维分配**（表 `task_assignment`，维度字典 `task_dimension`：person 人 / equipment 机 / material 料 /
  method 法 / env 环 / test 测 / safety 安 / vehicle 样车）：
  - `GET /task/tasks/{id}/assignments` → `{items:[{id,dimension,dimensionText,resourceId,resourceCode,
    resourceName,qty,unit,status,statusText,assignerId,assignerName,plannedAt,confirmedAt,remark}],total}`
  - `POST /task/tasks/{id}/assignments`（201）· `PUT /task/assignments/{aid}` · `DELETE /task/assignments/{aid}`
  - 状态机：`pending 待分配 → allocated 已分配 → confirmed 已确认`（`rejected 已驳回` 为终态）；
    置 `confirmed` 时自动写 `confirmedAt`
  - 排程域读取其中 `equipment/person/vehicle`（时段独占）与 `material`（数量占用）维度
- **全过程追溯**（表 `task_trace`，节点字典：input 任务输入 / output_report 报告输出 /
  vehicle_return 样车归还 / model_ship 模型车发运 / accept 验收 / settle 结算）：
  - `GET /task/tasks/{id}/traces` → `{items:[{id,nodeCode,nodeName,nodeText,seq,happenAt,refNo,
    operatorId,operatorName,remark}],total}`
  - `POST /task/tasks/{id}/traces` `{nodeCode,nodeName?,seq?,happenAt?,refNo?,remark?}`（201）· `DELETE /task/traces/{tid}`
- **操作流程图**：`GET /task/tasks/{id}/operation-flow` → `{taskId,taskNo,taskName,status,processStage,
  processStageText,currentNode,nodes:[{type:"process"|"trace",code,name,status,statusText,seq,...}],total}`
  （工序节点在前、追溯节点在后，`currentNode` 为当前进行中的工序）
- **角色分组可见性**（CSV 21）：用户被授予 `task:group:<组>` 权限点后，**列表只返回本组任务、详情/编辑跨组被拒**
  （60021 `TASK_ROLE_GROUP_DENIED`）；超管与未授予任何分组权限的用户不受限
- 新增权限码：`task:process:edit` `task:assignment:edit` `task:trace:edit`
  `task:group:sim|model|test|outsource`
- 新增错误码：`60020 TASK_PROCESS_INVALID_STATE 工序状态不允许该操作`、
  `60021 TASK_ROLE_GROUP_DENIED 无权访问该角色分组的任务`
- 新增字典：`task_role_group` `task_process` `task_dimension` `task_owner_rule`

## 智能排程 /production（B5）
排程方案（`prd_plan`）+ 排程行（`prd_schedule`，任务 × 资源 × 时段）。单号前缀 `PL` / `SC`。
- 方案状态机：`draft 草稿 → published 已发布 → confirmed 已确认`（`cancelled 已取消`）
- 排程行状态机：`scheduled 已排期 → published 已发布 → confirmed 已确认 → done 已完成`
  （`conflict 冲突` / `cancelled 已取消`）
- 资源模型：`equipment/person/vehicle` 为**时段独占**（同一资源同一时间只允许一段占用），
  `material` 为**数量占用**（按存货可用量校验，缺料即冲突）
- `GET /production/plans` 分页（`production:schedule:list`）→ `{items:[{id,planNo,name,planDate,status,statusText,
  autoGenerated,taskCount,conflictCount,scheduleCount,generatedByName,publishedAt,remark,version,createTime,updateTime}],
  total,page,size}`；检索 `q`（planNo/name）、`status` 页签
- `GET /production/plans/counts` → `{all,draft,published,confirmed,cancelled}`
- `GET /production/plans/{id}` → 方案字段 + `schedules[]`
- `POST /production/plans`（201，`production:schedule:create`）`{name,planDate?,remark?}` — 手工建空方案
- `DELETE /production/plans/{id}`（已确认不可删，99001）
- **自动排期** `POST /production/plans/auto`（201，`production:schedule:auto`）
  `{name?,baseDate?,taskIds?[],projectId?,dateFrom?,dateTo?}` → 方案 + `schedules[]`
  - 算法（规则式贪心）：待排任务（默认 `draft/in_progress`，可按 `taskIds`/`projectId`/时间窗过滤）
    按「优先级升序 → 计划开始日升序」排序 → 自最早可行时间起逐时顺延，避开已占用时段
    → 物料先做可用量校验
  - **顺延成功不算冲突**（能排进空档即 `scheduled`）；只有顺延到上限仍排不下、或物料缺量才标 `conflict`
  - 无可排任务 → `99005 PRODUCTION_NO_TASK_TO_SCHEDULE`
- **发布方案** `POST /production/plans/{id}/publish`（`production:schedule:publish`）
  - 发布前二次校验资源时段冲突，命中 → `99004 PRODUCTION_SCHEDULE_CONFLICT`（消息列出重叠的方案/资源）
  - 通过后：排程行转 `published`、写 `publishedAt/publishedByName`、**回写任务的 `planStartDate/planFinishDate`**
- `POST /production/plans/{id}/cancel`（`production:schedule:publish`）→ 方案与未完成排程行转 `cancelled`
- **排程行**：
  - `GET /production/schedules` 分页 · `GET /production/schedules/counts` · `GET /production/schedules/gantt`
    （按资源分组的甘特数据）· `GET /production/schedules/{sid}`
  - `PUT /production/schedules/{sid}`（`production:schedule:edit`）人工调整资源/时间/数量；
    调整后 `source=manual` 并清空 `conflictReason`；乐观锁冲突 10003
  - `POST /production/schedules/{sid}/confirm`（`production:schedule:publish`）→ 置 `confirmed`
  - `DELETE /production/schedules/{sid}`（已确认不可删，99001）
  - `POST /production/schedules/export`（`production:schedule:list:export`，xlsx）
- **资源占用视图** `GET /production/resources/occupancy` → 按资源维度汇总**已发布/已确认**的占用时段
  `{items:[{resourceType,resourceTypeText,resourceId,resourceName,resourceCode,occupiedHours,taskCount,windows[]}],total}`
  （可加 `?resourceType=equipment` 过滤）
- 错误码：`99001 PRODUCTION_INVALID_STATE` `99002 PRODUCTION_PLAN_NOT_FOUND`
  `99003 PRODUCTION_SCHEDULE_NOT_FOUND` `99004 PRODUCTION_SCHEDULE_CONFLICT` `99005 PRODUCTION_NO_TASK_TO_SCHEDULE`

## 项目管理 /project（B5）
项目（`prj_project`）+ 项目任务/甘特行（`prj_project_task`）。单号前缀 `PJ`。
- 项目状态机：`draft 立项中 → planning 策划中 → executing 执行中 → accepting 验收中 → closed 已结项`
  （`cancelled 已取消`；**仅 `draft`/`cancelled` 可删除**，否则 99101）
- 甘特行状态机：`pending 未开始 → doing 进行中 → done 已完成`（`delayed 已延期`）
- `GET /project/projects` 分页（`project:list`）→ `{items:[{id,projectNo,name,customerId,customerName,
  contractId,contractNo,managerId,managerName,deptId,deptName,startDate,endDate,status,statusText,progress,
  budgetAmount,actualAmount,description,remark,taskCount,version,createTime,updateTime}],total,page,size}`
  检索：`q`（projectNo/name/customerName/contractNo/managerName）、`status` 页签
- `GET /project/projects/counts` → `{all,draft,planning,executing,accepting,closed,cancelled}`
- `GET /project/projects/{id}` → 项目字段 + `gantt`（甘特数据）
- `POST /project/projects`（201，`project:create`）`{name,customerId?,customerName?,contractId?,contractNo?,
  managerId?,managerName?,deptId?,deptName?,startDate?,endDate?,status?,budgetAmount?,description?,remark?}`
- `POST /project/projects/from-contract`（201，`project:create`）**基于合同立项**：
  合同必须 `approved`（否则 50001），合同信息覆盖入参（客户/合同号/负责人/金额）
- `PUT /project/projects/{id}`（`project:edit`，乐观锁）· `DELETE /project/projects/{id}`（`project:delete`）
- `POST /project/projects/export`（`project:list:export`，xlsx）
- **甘特**：
  - `GET /project/projects/{id}/gantt` → `{projectId,projectNo,projectName,status,progress,startDate,endDate,
    items:[{id,taskId,taskNo,taskName,seq,groupCode,groupText,ownerId,ownerName,startDate,endDate,progress,
    milestone,weight,status,dependsOn,source,remark}],milestones[],total}`
  - `GET /project/projects/{id}/tasks` 同上（行集合）
  - `POST /project/projects/{id}/tasks`（201，`project:edit`）手工新增甘特行（里程碑 `milestone=1`）
  - `PUT /project/project-tasks/{tid}`（`project:edit`）改进度/权重/状态 → **触发项目进度回算**
  - `DELETE /project/project-tasks/{tid}`（`project:edit`）
  - **自动生成甘特** `POST /project/projects/{id}/generate-tasks`（`project:edit`）
    `{taskIds?[],projectId?,groupCode?,overwrite?}` → 甘特数据 + `created`（本次新建行数）
    - 来源任务按「任务类型 → 分组」归类：`cfd→sim` `model→model` `windtunnel→test` `outsource→outsource`
    - 起止日期优先取**已发布/已确认的排程**（`prd_schedule`），其次取任务自身的 `planStartDate/planFinishDate`
    - 进度与业务任务同口径（`task.progress`），≥100 记 `done`、>0 记 `doing`
- **项目进度** = 各甘特行按 `weight` 加权平均（权重全 0 时按行数平均），每次增删改行自动回算
- 错误码：`99101 PROJECT_INVALID_STATE` `99102 PROJECT_NOT_FOUND` `99103 PROJECT_TASK_NOT_FOUND`

## 财务 /finance
- 结算单状态机：`pending 待开票 → invoicing 开票审批中 → invoiced 已开票 → paid 已到账`；
  审批驳回/撤回 → 回 `pending`。
- 客户确认（开票前置）：结算审批通过（pending）后需"发送客户确认"（站内通知 + 留痕，confirmStatus→pending），
  由内部人员代客标记"已确认/有异议"（confirmStatus→confirmed/objected，confirmBy/confirmTime/confirmNote 留痕）；
  confirmStatus 仅 confirmed 才允许申请开票（否则 80001）。
- 主链路：任务 finished → 建任务人创建结算单（任务 → settled，一任务一单）→ 发送客户确认 → 客户确认
  → 申请开票（审批流 invoice_apply）→ 审批通过生成发票行 → 财务登记发票信息 → 到账登记（累计到账 ≥ 结算金额 → paid）。
- `GET /finance/settlements` 分页：
  `{id,settlementNo,taskId,taskNo,customerName,contractNo,amount,baseAmount,adjustAmount,invoiceableAmount,
    status,statusText,remark,approvalInstanceId,confirmStatus,confirmBy,confirmTime,confirmNote,createBy,createTime}`
  检索：`q`（settlementNo/taskNo/customerName/contractNo）、`status` 页签、`filters[confirm_status]`
- `GET /finance/settlements/counts`（沿用 finance:settlement:list）→
  `{approving,pending,invoicing,invoiced,paid,rejected,all}`（状态页签计数）
- `GET /finance/settlements/task-options?q=` → `[{value,label,sub,suggestedAmount}]`
  （仅 `finished` 且无结算单的任务；value=taskId，label=任务编号，sub=客户名称/合同号；
  `suggestedAmount` = 合同可开票余额，`0` = 无法推导需手工录入）
- `POST /finance/settlements` `{taskId,amount?,invoiceableAmount?,adjustReason?,remark?}` → 201；
  仅任务创建人（或超管）可对 finished 任务创建；`settlementNo` 走 HK 编号规则；成功后任务 finished → settled。
  错误：80001 任务状态不允许结算 / 80002 该任务已有结算单 / 80003 非任务创建人
- **金额口径（0.28.0）**：`amount = baseAmount + adjustAmount`。
  `baseAmount` = 合同可开票余额 = 合同金额 − 同合同其它**未驳回**结算单金额合计（创建/调整时快照，不含自身）；
  `adjustAmount` = 人工调整累计（可正可负）。
  - **不传 `amount`** → 纯推导（`adjustAmount = 0`）；余额 ≤ 0 → `80004`。
  - **传 `amount`** → `adjustAmount = amount − baseAmount`，差额写留痕；**不因超出合同余额而拒绝**。
  - 两种口径都写一条 `fin_settlement_adjust`（`action=derive|manual`，`reason` 取 `adjustReason`）。
  - `invoiceableAmount` 缺省 = 结算金额。
- `POST /finance/settlements/{id}/adjust`（**finance:settlement:adjust**）`{amount?|delta?,invoiceableAmount?,reason}` →
  金额调整并留痕（`action=manual`）。`amount`（绝对值）与 `delta`（增量）二选一，`reason` 必填；
  **仅 `status ∈ {pending, rejected}` 可调**，其余 → 80001；调整后总额 ≤ 0 → 80005。
- `GET /finance/settlements/{id}` → 详情 + `invoices[]` + `payments[]` + `paidAmount` + 开票审批 `timeline`
  + `confirmRecords[]`（确认留痕：`{id,action:send|confirm|object,operatorName,receiverName,note,createTime}`）
  + `contractBalance`（当前合同可开票余额，排除本单）
  + `adjustRecords[]`（金额调整留痕：`{id,action:derive|manual,beforeAmount,afterAmount,delta,baseAmount,reason,operatorName,createTime}`）
- `POST /finance/settlements/{id}/send-confirm` `{receiverId,note?}`（finance:settlement:confirm）→
  站内通知收件人 + 留痕 + confirmStatus→pending；仅 status=pending 可发送
- `POST /finance/settlements/{id}/confirm` `{action:confirm|object,note?}`（finance:settlement:confirm）→
  代客标记 confirmed/objected（confirmBy/confirmTime/confirmNote + 留痕）；需已发送（pending/objected）
- `POST /finance/settlements/{id}/apply-invoice` `{comment?}` → 启动开票审批
  （bizType=invoice，definition=invoice_apply），结算单 → invoicing；审批通过 → invoiced 并生成发票行；
  **前置：confirmStatus=confirmed，否则 80001**
- `PUT /finance/invoices/{id}` `{invoiceNo,amount,taxRate?,buyerName?,sellerName?,invoiceDate?}` → 财务登记发票信息
- `POST /finance/invoices/{id}/ai-ocr`（finance:invoice:edit，feature `invoice_ocr`，multipart file：pdf/jpg/jpeg/png）→
  `{fields:{invoiceNo,amount,taxRate,buyer,seller,invoiceDate},amountCheck:{settlementAmount,matches,diff},source:"ai"}`；
  pdf 走文本提取、图片走多模态；字段截断归一；amountCheck 为服务端对结算金额的确定性复核（|diff|≤0.01 为一致），
  仅提示人工核对，登记落库仍走 PUT（审计 invoice_ai_ocr）
- `GET /finance/invoices` 分页：
  `{id,invoiceNo,settlementId,settlementNo,taskNo,customerName,amount,invoiceDate,status,statusText,createBy,createTime}`
  （settlementNo/taskNo/customerName 关联 fin_settlement 带出；status ∈ `approving 审批中 / issued 已开票`）
  检索：`q`（invoiceNo/settlementNo/customerName）、`status` 页签
- `GET /finance/invoices/counts`（沿用 finance:invoice:list）→ `{approving,issued,all}`（状态页签计数）
- `GET /finance/invoices/{id}`（沿用 finance:invoice:list，0.75.0 列表查看统一）→ 发票详情：
  列表行字段 + `settlement` 摘要 `{id,settlementNo,status,amount,customerName,taskNo,contractNo,contractId,customerId}`；
  结算单被软删时 `settlement` 为 null（发票仍可见，证据链不因上游单据删除而断）。
  ⚠️ 路径参数路由声明在 `/invoices/counts`、`/invoices/export` 之后
- `GET /finance/payments` 分页：
  `{id,paymentNo,settlementId,settlementNo,payType,payerName,payerAccount,amount,bank,paidAt,remark,createBy,createTime}`
- `GET /finance/payments/{id}`（沿用 finance:payment:list，0.75.0）→ 到账详情：列表行字段 +
  `customerName`/`taskNo`（结算单冗余带出）+ `settlement` 摘要（同发票详情；结算单软删为 null）。
  ⚠️ 声明在全部静态路径（`/payments`、`/payments/counts`、`/payments/export`）之后
- `POST /finance/payments` `{settlementId,payType,payerName,payerAccount?,amount,bank?,paidAt,remark?}` → 201；
  仅 invoiced 状态结算单可登记；`paymentNo` 走 DZ 编号规则；累计到账 ≥ 结算金额 → 结算单 paid
- `GET /finance/settlements/export` · `GET /finance/invoices/export` · `GET /finance/payments/export`
  （同检索参数，返回 xlsx 流）
- 权限码：`finance:settlement:list/create/export/confirm/adjust`、`finance:invoice:apply/edit/list/export`、
  `finance:payment:list/create/export`
- 菜单：财务管理 → 结算信息（FinanceSettlements）/ 开票申请（FinanceInvoices，`/finance/invoices`）/
  到账信息（FinancePayments）

## 资产与库存 /asset（进出库管理 + 资产财务 + BOM）

> 三个 router 同前缀 `/asset`：`router.py`（进出库管理）、`finance_router.py`（资产财务）、
> `bom_router.py`（BOM 物料清单）。
> **统一框架**：不新建组织/公司/权限表 —— 部门取 `sys_dept`，供应公司取 `crm_customer`
> （`partner_type ∈ supplier/both` 且 `status=enabled`，否则 97006），权限码由 `sys_menu.permission` 承载。

- 错误码（97xxx 资产域）：
  97001 状态不允许该操作 · 97002 资产/单据不存在 · 97003 库存不足 · 97004 编码重复 ·
  97005 仓库无效 · 97006 供应公司无效 · 97007 借用未归还 · 97008 库位无效 ·
  97009 BOM/子件行不存在
- 单号规则（`app/services/numbering`，日周期）：`PO` 采购订单 · `YS` 验收单 · `PD` 盘点单 ·
  `LJ` 样件借出 · `LY` 工具领用 · `CZ` 处置单 · `BM` BOM 单号；
  计数器落后于存量数据时自动跳过已占用号。
- 所有列表统一 `apply_list_filters` 协议（`q` / `status` / `filters[k]` / `range[k]` / `sort=`），
  配 `…/counts` 页签计数接口；导出统一 `…/export`（xlsx 流）。

### 仓储与库位
- `GET /asset/warehouses` 分页：`{id,code,name,deptId,deptName,address,managerId,managerName,capacity,locationCount,qtyOnHand,stockAmount,phone,remark,status,statusText,version,createTime,updateTime}`
  检索：`q`（code/name/address/manager_name）、`status`、`filters[dept_id]`
- `GET /asset/warehouses/counts` → `{enabled,disabled,all}`
- `GET /asset/warehouses/stats` → `{warehouseCount,locationCount,batchCount,stockAmount,stockMap}`（页头统计卡）
- `GET /asset/warehouses/{id}` · `POST /asset/warehouses`（201）· `PUT /asset/warehouses/{id}` · `DELETE /asset/warehouses/{id}`
  - 入参 `{code*,name*,deptId?,address?,managerId?,managerName?,capacity?,phone?,remark?,status?,version?}`；
    `version` 为乐观锁（不匹配 10003）；编码全库重复 97004
  - 删除前置：仓库下仍有库位 97001；删除后详情 10002
- `GET /asset/locations`（`filters[warehouse_id]`）· `GET /asset/locations/all`（下拉全量）
  · `POST` / `PUT /asset/locations/{id}` / `DELETE /asset/locations/{id}`
  - 入参 `{warehouseId*,code*,name?,area?,capacity?,remark?,status?,version?}`；同仓编码重复 97004
  - 库位有库存时不可删除 97001；仓库有库位时不可删除 97001
- `GET /asset/locations/all` / `GET /asset/items/all` / `GET /asset/prototypes/all` / `GET /asset/tools/all`：下拉选项，不分页

### 库存物料
- `GET /asset/items` 分页：`{id,code,name,spec,unit,category,categoryText,unitPrice,safetyStock,maxStock,defaultWarehouseId,defaultLocationId,supplierId,supplierName,manufacturer,deptId,deptName,qtyOnHand,lowStock,stagnantDays,idleDays,lastMoveAt,stagnantLevel,stagnantLevelText,stagnant,stagnantAmount,warning,remark,status,statusText,version,createTime,updateTime}`
  检索：`q`（code/name/spec/supplier_name）、`status`、`filters[category]`、`filters[supplier_id]`、`filters[dept_id]`、`filters[default_warehouse_id]`
  （`filters[low_stock]=1` 为**分页后过滤**：`lowStock = 安全库存 > 0 且现存量 < 安全库存`）
- **呆滞预警（分页后过滤，与导出一致）**：
  - `filters[stagnant]=1` 命中呆滞物料 · `filters[stagnant_level]=normal|slow|stagnant|dead` 按分级
    · `filters[warning]=1` 命中「低库存 或 呆滞」的任一预警
  - `idleDays` = 距最后一次出入库流水的闲置天数（无流水按创建至今）；`stagnantLevel` 由
    `stagnantDays`（默认 90 天，可在物料上调整）倍数决定：<1× 正常 / 1~2× 缓慢 / 2~3× 呆滞 / ≥3× 死滞
  - `stagnantAmount` = 呆滞金额（现存量 × 单价）；`warning` = `lowStock || stagnant`
- `GET /asset/items/counts` → `{enabled,disabled,all,lowStock,stagnant,stagnantAmount,warning}`
- `GET /asset/items/{id}` · `POST /asset/items`（201）· `PUT /asset/items/{id}` · `DELETE /asset/items/{id}`
  - 入参 `{code*,name*,spec?,unit?,category?,unitPrice?,safetyStock?,maxStock?,stagnantDays?,defaultWarehouseId?,defaultLocationId?,supplierId?,manufacturer?,deptId?,remark?,status?,version?}`
  - 编码重复 97004；`supplierId` 必须是启用的 supplier/both 往来单位，否则 97006
  - 删除前置：物料仍有在库数量（结存 ≠ 0）97001
- `GET /asset/items/{id}/bom-refs` → `{itemId,itemCode,itemName,asParent:[{id,bomNo,parentItemId,parentItemCode,parentItemName,parentSpec,version,status,statusText,effectiveDate,lineCount}],asChild:[{bomId,bomNo,parentItemName,version,status,qty,lossRate,requiredQty,position}]}`
  - 该物料**作为父件**的 BOM 清单 与 **作为子件**被引用的 BOM 行

### BOM 物料清单（`bom_router.py`，权限码 `asset:bom:*`）
- `GET /asset/boms` 分页：`{id,bomNo,parentItemId,parentItemCode,parentItemName,parentSpec,version,status,statusText,effectiveDate,lineCount,remark,lockVersion,createTime,updateTime}`
  （`version` = BOM 版本号字符串；`lockVersion` = 乐观锁列）
  检索：`q`（bom_no/parent_item_code/parent_item_name）、`status`、`filters[parent_item_id]`
- `GET /asset/boms/counts` → `{draft,effective,obsolete,all}`
- `GET /asset/boms/{id}` → 详情 + `lines[]`（`{id,bomId,itemId,itemCode,itemName,spec,unit,qty,lossRate,requiredQty,refDesignator,position,remark}`）
  · `POST /asset/boms`（201）· `PUT /asset/boms/{id}` · `DELETE /asset/boms/{id}`
  - 入参 `{parentItemId*,bomVersion*,effectiveDate?,remark?,lines:[{itemId*,itemCode?,itemName*,spec?,unit?,qty*,lossRate?,refDesignator?,position?,remark?}],version?}`
  - `bomNo` 走 BM 规则；`bomVersion` 在**同一父件内唯一**，重复 97004；父件=子件（自引用）97001；
    BOM / 子件行不存在 97009；**仅 `draft` 可编辑可删**，生效态改删 97001
- `POST /asset/boms/{id}/activate` —— 激活：同一父件下**仅一个生效版本**，激活新版本自动把旧生效版本置 `obsolete`
- `POST /asset/boms/{id}/obsolete` —— 作废（生效态 → 作废态）
- `POST /asset/boms/{id}/copy` —— 复制版本：`V1.0 → V1.1`，生成 `draft` 副本（入参可选 `{bomVersion?,effectiveDate?}`）
- `GET /asset/boms/{id}/explode?max_depth=5` → `{bomId,bomNo,parentItemName,version,tree:[{itemId,itemCode,itemName,spec,unit,qty,lossRate,requiredQty,refDesignator,position,level,children[]}]}`
  - **多级展开**：子件本身是总成且有生效 BOM 时递归下钻（带**循环检测**，遇到自引用只保留当前层）；
    `level` 1 = 直接子件（根节点不出现在 tree 中）；`max_depth` 取值 1–10
- `GET /asset/boms/{id}/usage?qty=1` → `{bomId,bomNo,parentItemName,parentQty,lines:[{itemId,itemCode,itemName,spec,unit,unitQty,lossRate,requiredQty,actualOutQty,diffQty}]}`
  - 用量对比：`requiredQty = unitQty ×（1 + 损耗率）× 父件数量`（理论需求）；
    `actualOutQty` = 该子件的**出库流水累计领用**；`diffQty = requiredQty − actualOutQty`（差额，>0 为领料不足）
- `POST /asset/boms/export`（xlsx 流）

### 采购订单（状态机 draft → confirmed → closed）
- `GET /asset/purchase-orders` 分页：`{id,orderNo,title,contractId,contractNo,contractName,supplierId,supplierName,deptId,deptName,orderDate,arriveDate,totalAmount,handlerId,handlerName,remark,status,statusText,items[],version,createTime,updateTime}`
  - 采购双线合一（0.26.0）：可挂采购合同 `pur_contract.id`（`contractId` 入参，q 检索含合同号，`filters[contract_id]` 可筛）；
    合同不存在 → 10002。
- `GET /asset/purchase-orders/contract-options?q=`（`asset:purchaseOrder:list`）→ 已通过采购合同下拉
  `[{id,contractNo,name,supplierName}]`（上限 50 条）；**必须声明在 `/purchase-orders/{id}` 之前**。
- `GET /asset/purchase-orders/counts` → `{draft,confirmed,closed,all}`
- `GET /asset/purchase-orders/{id}`（含 `items[]` 与该单的 `receipts[]`）· `POST`（201）· `PUT` · `DELETE`
  - 入参 `{title*,contractId?,supplierId*,deptId?,orderDate?,arriveDate?,totalAmount?,handlerId?,handlerName?,remark?,items:[{itemId?,itemCode?,itemName*,spec?,unit?,quantity*,price?,remark?}],version?}`
  - `orderNo` 走 PO 规则；仅 `draft` 可编辑/删除，否则 97001；`closed` 不可再确认
- `POST /asset/purchase-orders/{id}/confirm` · `POST /asset/purchase-orders/{id}/close`（状态推进）
- `POST /asset/purchase-orders/export`

### 验收单（出入库入口）
- `GET /asset/receipts` 分页：`{id,receiptNo,orderId,orderNo,warehouseId,warehouseName,supplierId,supplierName,arriveDate,totalQty,qualifiedQty,inspectorId,inspectorName,remark,status,statusText,items[],version,createTime,updateTime}`
- `GET /asset/receipts/counts` → `{draft,accepted,partial,rejected,all}`
- `GET /asset/receipts/{id}`（含 `items[]`）· `POST`（201）· `PUT` · `DELETE`
  - 入参 `{orderId?,warehouseId?,supplierId?,arriveDate?,inspectorId?,inspectorName?,remark?,items:[{itemId?,itemCode?,itemName*,spec?,unit?,quantity*,qualifiedQty*,locationId?,price?,remark?}],version?}`
  - `receiptNo` 走 YS 规则；`qualifiedQty ≤ quantity`；来源采购订单未确认（draft）不可验收 97001；
    对 `confirmed` 的订单建单即置 `closed`；验收（accept）后不可再改/删 97001
- `POST /asset/receipts/{id}/accept`：按合格数量写入库存流水（`direction=in`, `biz_type=receipt`）+ 回写库位在库数量；
  单据状态按合格比例落 `accepted`（全合格）/ `partial`（部分合格）/ `rejected`（无合格）
- `POST /asset/receipts/export`

### 库存流水（台账）
- `GET /asset/ledger` 分页：`{id,direction,directionText,itemId,itemCode,itemName,unit,warehouseId,warehouseName,locationId,locationCode,quantity,unitPrice,amount,reason,reasonText,bizType,bizId,bizNo,operatorId,operatorName,deptId,deptName,happenAt,remark,editable,version,createTime}`
  检索：`q`（bizNo/itemName）、`filters[biz_type]`、`filters[item_id]`、`filters[warehouse_id]`、`filters[direction]`、`range[happen_at]`
  （`editable=false` 表示系统流水（验收/盘点/借出写入），只读）
- `GET /asset/ledger/counts` → `{all,in,out}`
- `GET /asset/ledger/{id}` · `POST`（201，手工出入库）· `PUT` · `DELETE`
  - 入参 `{direction*(in|out),itemId*,warehouseId?,locationId?,quantity*,unitPrice?,reason?,deptId?,happenAt?,remark?,version?}`
  - 出库超库存 97003；**系统流水只读**（`biz_type ≠ manual`，由验收/盘点/借出写入），编辑/删除 97001；
    手工流水（`biz_type=manual`）可改可删并回滚结存
- `POST /asset/ledger/export`

### 库存盘点
- `GET /asset/counts` 分页：`{id,countNo,warehouseId,warehouseName,countDate,totalQty,diffCount,operatorId,operatorName,remark,status,statusText,items[],version,createTime}`
  （明细行含 `bookQty/actualQty/diffQty/diffAmount`）
- `GET /asset/counts/counts` → `{draft,counting,finished,all}`
- `GET /asset/counts/{id}`（含 `items[]`）· `POST`（201）· `PUT` · `DELETE`
  - 入参 `{warehouseId?,countDate?,operatorId?,operatorName?,remark?,items:[{itemId?,itemCode?,itemName*,unit?,locationId?,bookQty?,actualQty?,reason?}],version?}`
  - `countNo` 走 PD 规则；`draft → counting（start）→ finished（finish）`；
    完成后按盘盈/盘亏写流水（`in`/`out`）并更新结存；`finished` 不可删 97001
- `POST /asset/counts/export`

### 样件与借出
- `GET /asset/prototypes` 分页：`{id,code,name,kind,kindText,model,vin,deptId,deptName,locationId,locationName,purchaseDate,value,remark,status,statusText,version,createTime,updateTime}`
- `GET /asset/prototypes/counts` → `{all,in_stock,loaned,maintenance,scrapped}`
- `GET /asset/prototypes/{id}` · `POST` · `PUT` · `DELETE`（入参 `{code*,name*,kind?,model?,vin?,deptId?,locationId?,purchaseDate?,value?,remark?,status?,version?}`；编码重复 97004）
- `GET /asset/prototypes/{id}/movements`（`asset:prototype:list`）→ `{items,total}`：样件流转轨迹（0.27.0）——
  任务样品出入库（`task_sample_flow`）+ 样件借出归还（`ast_prototype_loan`）+ 访客交接（`vis_sample_handover`）
  **读侧合并**成一条时间线（按时间倒序）；三类单据形态不同，不做物理合并。行结构与
  `/task/samples/{sid}/movements` 一致；样件不存在 → 97002。
- `GET /asset/prototype-loans` 分页：`{id,loanNo,prototypeId,prototypeCode,prototypeName,borrowerId,borrowerName,deptId,deptName,loanDate,dueDate,returnDate,purpose,handlerId,handlerName,remark,status,statusText,version,createTime,updateTime}`
  检索：`q`（loanNo/prototypeName）、`status`、`filters[prototype_id]`、`range[due_date]`（逾期口径）
  （借出单状态 `borrowed`/`returned`；逾期由 `statusText` 标注）
- `GET /asset/prototype-loans/counts` → `{borrowed,returned,overdue,all}`
- `GET /asset/prototype-loans/{id}` · `POST`（201）· `PUT` · `DELETE`
  - 入参 `{prototypeId*,borrowerId?,borrowerName?,deptId?,loanDate?,dueDate?,purpose?,handlerId?,handlerName?,remark?,version?}`
  - `loanNo` 走 LJ 规则；借出后样件状态 `in_stock → loaned`；归还后 `loaned → in_stock`
- `POST /asset/prototype-loans/{id}/return` `{returnDate?,remark?}`；未归还时删样件 97007，归还后借出单不可改/删 97001
- `POST /asset/prototypes/export` · `POST /asset/prototype-loans/export`

### 固定资产与折旧
- `GET /asset/assets` 分页：`{id,assetNo,name,category,categoryText,model,spec,deptId,deptName,custodianId,custodianName,location,purchaseDate,originalValue,salvageRate,usefulLifeMonths,accumDepreciation,netValue,remark,status,statusText,version,createTime,updateTime}`
- `GET /asset/assets/counts` → `{in_use,idle,repaired,scrapped,all}`
- `GET /asset/assets/{id}`（含 `depreciations[]` 与 `disposals[]`）· `POST`（201）· `PUT` · `DELETE`
  - 入参 `{assetNo*,name*,category?,model?,spec?,deptId?,custodianId?,custodianName?,location?,purchaseDate?,originalValue?,salvageRate?,usefulLifeMonths?,remark?,status?,version?}`
  - 资产编号重复 97004；不存在 97002；`netValue = 原值 − 累计折旧 − 残值`
- `POST /asset/assets/{id}/depreciate` `{period*(YYYY-MM),method?(straight_line|double_declining|sum_of_years),remark?}`
  - 按折旧方法计算本期折旧并落一条折旧记录（同一期间重复计提 97001）；已报废资产不可计提 97001
- `GET /asset/depreciations`（`filters[asset_id]`）· `POST /asset/depreciations`（手工折旧）· `PUT/DELETE /asset/depreciations/{id}`
  - 入参 `{assetId*,period*,amount*,method?,remark?,version?}`
- `POST /asset/assets/export` · `POST /asset/depreciations/export`

### 处置与报废
- `GET /asset/disposals` 分页：`{id,disposalNo,assetId,assetNo,assetName,disposalType,disposalTypeText,applyDate,originalValue,netValue,disposalAmount,reason,handlerId,handlerName,approverId,approverName,approveAt,remark,status,statusText,version,createTime,updateTime}`
- `GET /asset/disposals/counts` → `{draft,approved,done,rejected,all}`
- `GET /asset/disposals/{id}` · `POST`（201）· `PUT` · `DELETE`
  - 入参 `{assetId*,disposalType?(scrap|sell|donate|transfer),applyDate?,disposalAmount?,reason?,handlerId?,handlerName?,remark?,version?}`
  - `disposalNo` 走 CZ 规则；同一资产存在未完结处置单 97001
- `POST /asset/disposals/{id}/approve` · `POST /asset/disposals/{id}/complete`
  - 状态机 `draft → approved → done`；`done` 时资产置 `scrapped`（scrap）或 `idle`（transfer）
- `POST /asset/disposals/export`

### 工具与领用
- `GET /asset/tools` 分页：`{id,toolNo,name,spec,model,category,unit,warehouseId,warehouseName,deptId,deptName,purchaseDate,value,remark,status,statusText,version,createTime,updateTime}`
- `GET /asset/tools/counts` → `{in_stock,loaned,maintenance,scrapped,all}`
- `GET /asset/tools/{id}` · `POST` · `PUT` · `DELETE`（入参 `{toolNo*,name*,spec?,model?,category?,unit?,warehouseId?,deptId?,purchaseDate?,value?,remark?,status?,version?}`；编号重复 97004）
- `GET /asset/tool-loans` 分页 · `GET /asset/tool-loans/counts` → `{borrowed,returned,overdue,all}`
  · `GET /asset/tool-loans/{id}` · `POST`（201）· `PUT` · `DELETE` · `POST /asset/tool-loans/{id}/return`
  - 入参 `{toolId*,borrowerId?,borrowerName?,deptId?,loanDate?,dueDate?,purpose?,remark?,version?}`；`loanNo` 走 LY 规则
- `POST /asset/tools/export` · `POST /asset/tool-loans/export`

### 权限码与菜单
- 权限码：`asset:warehouse:*` `asset:location:*` `asset:item:*` `asset:purchaseOrder:*` `asset:receipt:*`
  `asset:ledger:*` `asset:count:*` `asset:prototype:*` `asset:prototypeLoan:*` `asset:asset:*`
  `asset:depreciation:*` `asset:disposal:*` `asset:tool:*` `asset:toolLoan:*`
  `asset:bom:*`
  （`:list` `:create` `:edit` `:delete` `:list:export`，另有 `asset:receipt:accept` `asset:prototypeLoan:return`
  `asset:toolLoan:return` `asset:disposal:approve` `asset:disposal:complete` `asset:asset:depreciate` 等动作点；
  种子对 `biz_user` 角色按 `asset:` 前缀批量授权）
  · 原 `asset:material:*` 整族**已退役**（物料台账与库存物料是同一张表的两个页面，已合并；
  `/asset/items*` 全部收口到 `asset:item:*`，`GET /asset/items/{id}/bom-refs` 为 `asset:bom:list` 或 `asset:item:list`）
- 菜单：库存与资产（StockAsset 目录）→ 进出库管理（StockManagement：采购订单 / 验收单 / 仓库 / **库存物料**
  （`menu.inventoryItems` → `asset/InventoryItemList`，页内「基础档案 / 预警分析」两个视图，
  预警分析含呆滞·低库存页签 + 汇总条 + BOM 关联反查抽屉）/
  库存流水 / 库存盘点 / 样件管理 / 样件借出）· 资产财务（AssetFinance：固定资产 / 处置报废 / 工具领用）；
  生产资源（Resources 目录）→ 样品与物料 → **物料清单**（`menu.bom` → `asset/BomList`）
  · 原「物料台账」菜单（`Materials` → `/assets/materials` → `asset/MaterialList`）已下线（登记在
  `init_data.py::REMOVED_MENUS`，菜单行逻辑删除、角色授权物理删除）

## 导航结构（0.59.4 起：工作台 + 业务分区 + 底部系统管理；「生产资源」「销售中心」已拆空下线）
- 顶层（顺序即侧栏顺序）：工作台（Workbench）→ 业务中心（BizSystem）→
  库存与资产（StockAsset）→ 模型中心（ModelCenter）→ 经营与协同（Collaboration）→
  流程与人事（OaSystem，0.71.0 起与原行政人事 HrSystem 合并）→ 访客与安全（VisitorSafety）→
  系统管理（System，固定在侧栏底部）。
  前端侧栏把顶级目录渲染为「区」（工作台钉顶部，各区带标题，无权限的区整区隐藏）；
  流程中心（ApprovalCenter）已解除隐藏，作为 OaSystem 子项（`/approval` 仍可深链）。
- **0.59.4 导航调整（FB202612160015 / FB202612160016）**：「生产资源（Resources）」与
  「销售中心（SalesSystem）」两个目录迁空后下线（登记 `REMOVED_MENUS` + `RETIRE_ONLY_IF_EMPTY`，
  存量库跑 `scripts/migrate_nav_zones.py` 归一）。菜单 `name` / `path` / 权限码全部未动，
  角色授权与深链不受影响。
- 业务中心（BizSystem，0.72.0 起分组收纳）：**客户与交易 BizDeals**（往来单位 Customers →
  报价管理 Quotations → 报价模板 QuoteTemplates → 合同管理 Contracts → 营收分析 SalesRevenue）/
  **项目管控 BizProjects**（项目管理 Projects / 项目报价 ProjectQuotes / 费率卡 RateCards /
  工艺模板 ProcessTemplates / 项目评审 ProjectReviews / 成本归集 CostLedger / 项目结项 ProjectClosures）/
  **生产交付 BizDelivery**（任务管理 Tasks / 报告管理 Reports / 排程甘特 ProductionSchedules）/
  **财务管理 Finance**（结算 → 开票 → 回款）/ **采购管理 Procurement**。
  分组目录是纯导航容器（`permission=""`，`menu_tree_for_user` 自动补齐祖先目录，角色无需重新授权）；
  子菜单 `name` / `path` / 权限码全部未动，存量库跑 `scripts/migrate_nav_zones.py` 归一。
- 库存与资产（StockAsset）：资源总控 ResourceConsole / 资源盘点 ResourceChecks /
  进出库管理 StockManagement（采购订单 PurchaseOrders → 验收单 Receipts →
  仓库 Warehouses → 库存物料 InventoryItems → 库存流水 StockLedger → 库存盘点 StockCounts →
  样件管理 Prototypes → 样件借出 PrototypeLoans）/ 资产财务 AssetFinance（固定资产 FixedAssets →
  处置报废 Disposals → 工具领用 ToolLoans）/ **设备台账 Equipment · 样品与物料 AssetsSamples ·
  资产运维 AssetMaint · 计量与校准 Metrology · 产能看板 ProductionCapacity（原生产资源）**。
- 经营与协同（Collaboration）：知识库 KnowledgeBase / 在线任务委托 EntrustList / 客户自助账号 CustomerAccounts /
  客户方人员备案 PartnerStaff。
  **「客户自助 PortalHome / 在线委托 PortalOrders」是外部门户入口，已在内网导航隐藏**
  （`HIDDEN_MENUS` 强制 visible=0，权限点仍由菜单承载）—— 门户是独立认证的第二套外壳，
  内网人员点进去只会跳到门户登录页；门户用户仍可直接访问 `/portal`。
- **流程与人事（OaSystem，0.71.0 合并）**：原「流程与办公」与「行政人事（HrSystem）」两区合并 ——
  HrSystem 目录迁空下线（登记 `REMOVED_MENUS` + `RETIRE_ONLY_IF_EMPTY`，存量库跑
  `scripts/migrate_nav_zones.py` 归一），7 个子项并入 OaSystem；子菜单 `name` / `path` /
  权限码全部未动，角色授权与深链不受影响。分区标题键 `menu.workflowHr`（流程与人事 / Workflow & HR）。
  子项排序：流程待办 ApprovalCenter（居首）→ 新申请 OaApply → 我的申请 OaMy →
  作业申请 WorkApply → 消息中心 Messages → 工时填报 TimesheetFill → 工时统计 TimesheetStats →
  人员档案 Staff → 人事事务 HrEmployment → 组织架构 HrOrg → 岗位 HrPosition → 人员授权 Authorizations。
  （相关申请 OaRelated、申请统计 OaStats 已下线：前者并入流程中心 `?bizType=oa` 筛选，
  后者并入系统管理「OA 流程统计」`/admin/oa/stats`。）
- 访客与安全（VisitorSafety）：访客登记 Visits / 区域与权限 VisitorZones / 保密协议 VisitorNda / 安全巡检 SafetyInspections。
- 系统管理（System，0.42.0 起 4 组）：组织与权限 SysOrg（用户 / 角色 / 部门 / 菜单管理）/ 平台配置 SysData
  （字典 / 编号规则 / 流程定义 / 流程包 / 系统设置 / 流程与事件开关 / 邮箱验证码登录 / 知识中心设置）/
  审计与数据 SysAudit（审计日志 / 回收站 / 数据维护 / 变更日志 / OA 流程统计 / OA 流程处理）/ AI 中心 AiCenter
  （AI 用量监控 AiUsage `admin:ai:usage` / AI 设置 AiSettings `admin:ai:settings`；连接参数仍在 系统设置 页 AI 卡片）。
  原「系统与审计 SysOps」与「OA 管理 OaAdmin」两个目录已迁空下线（**只改 parent 与顺序，菜单 `name` / `path` /
  `permission` / 角色授权全部不动**）。
- 模型中心（ModelCenter）：数模与刀路 McDigitalAsset / 加工执行 McMes / **变更管理 McChange（0.42.0 新建，
  承载工程变更 ChangeRequests）** / 质量 McQuality / EHS McEhs / 交付发运 McDelivery / 系统集成 McIntegration /
  看板与数据质量 McAnalytics。
- 存量库结构归并靠 `backend/scripts/migrate_nav_zones.py`（幂等，规范结构由种子 `MENU_TREE` 推导：
  name 主键 + path 兜底，去重同名目录、归位异名同 path 残留、parent_id/sort 归一）；
  种子只保证新库直接产出目标结构（_seed_menus 不回写 parent_id/sort，保留管理员结构调整），
  旧入口 `backend/scripts/migrate_nav_batch_e.py` 转发到新脚本。
  **目录下线必须先迁空**：`init_data._retire_menus` 会连坐软删目录下的全部子菜单并物理删除它们的角色授权，
  所以 `RETIRE_ONLY_IF_EMPTY`（`SysOps` / `OaAdmin`）在目录还有非按钮子页面时**只打印警告、不下线** ——
  迁移脚本「种子 → reparent → 再种子」跑完才会真正收掉空目录；单跑 `init_data` 不会破坏存量数据。

## 报告 /report
- 状态机：`uploaded 已上传待审 → approving 审批中 → approved 批准通过 → sealed 签章完成`；
  审批驳回 → `rejected 已驳回`（可重新提交），撤回 → 回 `uploaded`。
- 主链路：条目 needReport=1 自动分配 reportNo（BG 规则）→ 上传报告 → 签批（审批流 report_sign）
  → 批准自动转 PDF → 签章（seal_by/seal_time 留痕）→ sealed；**存在未签章报告条目的任务 finish 拒绝（60003）**。
- `GET /report/reports` 分页：
  `{id,reportNo,taskId,taskNo,taskItemId,itemName,contractId,contractNo,customerId,customerName,fileName,status,statusText,pdfReady,
    sealBy,sealTime,remark,conclusion,approvalInstanceId,createBy,createTime}`
  检索：`q`（reportNo/fileName/任务号/任务名/条目名/客户名）、`status` 页签
- `GET /report/reports/counts`（沿用 report:list）→ `{uploaded,approving,approved,rejected,sealed,all}`（状态页签计数）
- `GET /report/reports/item-options?q=` → `[{value,label,sub}]`
  （仅 needReport=1 且尚无未删除报告的条目；value=taskItemId，label=报告编号，sub=任务号/条目名）
- `POST /report/reports`（multipart：`item_id` + `file`；限 pdf/doc/docx ≤ upload_max_mb）→ 201；
  一条目仅一条未删除报告（重复 61001）；创建即 uploaded 并同步 `task_item.reportStatus`
- `POST /report/reports/{id}/submit` `{comment?}`（report:submit）→ 启动签批
  （bizType=report，definition=report_sign），→ approving；仅 uploaded/rejected 可提交（否则 61002）
- 审批事件：通过 → approved + 自动转 PDF（探测 soffice/LibreOffice；未安装或失败降级为
  pdfFileId=原件并在 remark 标注，不阻断流程）；驳回 → rejected；撤回 → uploaded
- `POST /report/reports/{id}/seal` `{comment?}`（report:seal；仅 approved）→ 签章占位适配器
  （CA 未定前：seal_by/seal_time 留痕 + 审计；pypdf 可用时末页叠加文字水印），→ sealed
- `GET /report/reports/{id}` → 详情 + 签批 `timeline`
- `GET /report/reports/{id}/download?pdf=0|1`（原件 / 转换后 PDF 流）
- `GET /report/reports/export`（同检索参数，返回 xlsx 流）
- `POST /report/reports/{id}/ai-summary`（report:create）→ `{summary,source:"ai"}`：
  基于报告文件文本（pdf/docx/txt 可提取时，失败降级为纯任务信息上下文）+ 任务信息生成摘要草稿，不落库；
  未配置/停用 65001，调用失败 65004
- `PUT /report/reports/{id}/remark`（report:create）`{remark}`：采用 AI 摘要/人工编辑结论，
  仅 uploaded/rejected 可改（审批中/已签章锁定，否则 61002）
- `POST /report/reports/{id}/ai-assist`（report:create）`{kind:"conclusion"|"proofread"|"completeness"}`：
  AI 全文辅助（feature `report_assist`），只展示不落库。
  conclusion → `{kind,conclusion}`（结论与不确定度段落草稿，人工编辑后经 PUT conclusion 采用）；
  proofread → `{kind,issues:[{position,original,suggestion}]}`（格式/错别字清单，采纳/忽略仅 UI 态）；
  completeness → `{kind,items:[{key,ok,detail}]}`（规则先行：编号一致性/签章信息/日期/条目缺漏，合并 AI 缺失项 aiCheck）。
  未配置 65001，功能停用 65002，解析失败 65004
- `PUT /report/reports/{id}/conclusion`（report:create）`{conclusion}`：采用结论段落库（report.conclusion 字段），
  仅 uploaded/rejected 可改（否则 61002）
- 权限码：`report:list/create/submit/seal/export`
- 错误码：60003 存在未完成签章的报告，任务不能结束 / 61001 该条目已存在报告 / 61002 当前报告状态不允许该操作
- 菜单：报告管理（Reports，`/report/reports`，componentKey `report/ReportList`）

## 流程驱动 / 事件驱动（F5）

系统不再是"事后记账本"：业务单据由**流程**推动状态流转，由**业务事件**驱动跨域联动；两者都可被管理员**开关**。

### 1. 流程注册表（后端 `app/modules/approval/registry.py`）

17 类单据统一登记在 `BINDINGS`（`FlowBinding`），字段：`bizType` `label` `modelPath` `definitionCode`
`managed`（是否域内自管状态回写）`submitFrom`（可发起审批的状态）`approving/approved/rejected/withdrawn` 四个状态口径
`submitPerm` `docNoField` `note` `passThrough` `passThroughStatus` `passThroughHook` `onApproved` `onRejected`。

| bizType | 名称 | 流程定义 code | 发起状态 | 审批中 | 通过后 | 驳回 | 发起权限 |
|---|---|---|---|---|---|---|---|
| contract | 合同 | contract_approve | （历史） | — | — | — | contract:contract:submit |
| task | 任务立项 | 按 bizType 解析 | （历史） | — | — | — | task:task:submit |
| report | 检测报告 | report_sign | （历史） | — | — | — | report:report:submit |
| sales_quotation | 销售报价 | quote_approve | （历史） | — | — | — | sales:quotation:submit |
| settlement | 结算单 | 按 bizType 解析 | （历史） | — | — | — | finance:settlement:submit |
| invoice | 发票 | invoice_apply | （历史） | — | — | — | finance:invoice:submit |
| purchase_request | 采购申请 | purchase_request_approve | （历史） | — | — | — | procurement:request:submit |
| purchase_contract | 采购合同 | purchase_contract_approve | （历史） | — | — | — | procurement:contract:submit |
| tender_award | 定标 | tender_award_approve | （历史） | — | — | — | procurement:tender:award |
| oa | OA 申请 | 按实例钉版本 | （历史） | — | — | — | oa:apply:submit |
| **project** | 项目立项 | project_approve | draft / rejected | approving | planning | rejected | project:submit |
| **timesheet** | 工时填报 | timesheet_approve | draft / rejected | approving | approved | rejected | hr:timesheet:submit |
| **asset_receipt** | 到货验收 | asset_receipt_approve | draft / rejected | approving | accepted | rejected | asset:receipt:submit |
| **asset_disposal** | 资产处置 | asset_disposal_approve | draft / rejected | approving | approved | rejected | asset:disposal:submit |
| **payment** | 回款单 | payment_confirm | draft / rejected | approving | confirmed | rejected | finance:payment:submit |
| **report_seal** | 报告用章 | report_seal_approve | approved | sealing | seal_approved | approved | report:seal:apply |
| **visitor_visit** | 访客预约 | visitor_visit_approve | pending | approving | approved | rejected | visitor:visit:submit |

- **通过后的副作用**（`onApproved` / `onRejected` 钩子）：到货验收通过才生成入库流水；资产处置通过才可核销；
  回款确认后才核销结算单应收；工时审批通过才计入项目成本。
- **未配置启用的流程定义** → 该类单据按**人工审核口径直通**（`passThrough`），落到 `passThroughStatus`，不产生审批实例。
- **流程总开关关闭**（`flow.<bizType>.enabled = 0`）→ 该类单据**不能提交审批**，接口返回 **70006**；
  同时**恢复人工直通后门**（原人工动作端点不再被 70005 拦截）。

### 2. 流程与事件开关（管理端）

- `GET /admin/automation`（`admin:automation:list`）→
  `{flows:[{bizType,label,definitionCode,definitionReady,definitionName,multiDefinition,passThrough,flowMode,flowModeReason,managed,switchKey,enabled,submitFrom[],statuses:{approving,approved,rejected,withdrawn},submitPerm,note}],events:[{event,label,description,switches:[{key,name,critical,enabled}]}]}`
- `PUT /admin/automation`（`admin:automation:edit`）`{flows:[{bizType,enabled}],events:[{key,enabled}]}` → 同结构。
  落 `sys_config`，写入即生效；变更写 `sys_audit_log`。
- 前端页面：系统管理 → 流程与事件开关（`admin/AutomationSettings`，菜单 `menu.automation`）。

### 3. 流程能力清单（供单据页判断提交还是人工直通）

- `GET /approval/flow-capabilities`（**仅登录**，无额外权限）→ `{items:[{bizType,label,managed,enabled,definitionReady,submitFrom[],statuses:{...},submitPerm}]}`
  前端 `useFlowCapability()` 缓存该结果：流程启用 → 显示「提交审批」；流程停用 → 显示历史人工动作（验收 / 批准 / 签章）。

### 4. 流程驱动的单据端点（F5 新增）

| 端点 | 权限 | 说明 |
|---|---|---|
| `POST /project/projects/{pid}/submit` | project:submit | 提交立项审批；流程停用 → 70006 |
| `POST /hr/timesheets/{tid}/submit` | hr:timesheet:submit \| hr:timesheet:create | 提交工时审批 |
| `POST /finance/payments/{pid}/submit` | finance:payment:submit | 提交回款复核 |
| `POST /asset/receipts/{rid}/submit` | asset:receipt:submit | 提交到货验收 |
| `POST /asset/disposals/{did}/submit` | asset:disposal:submit | 提交资产处置 |
| `POST /report/reports/{rid}/seal-apply` | report:seal:apply | 提交用章申请（申请 ≠ 签章，签章仍走 `POST /report/reports/{id}/seal`） |
| `GET /finance/payments/counts` | finance:payment:list | 回款页签计数 `{all,draft,approving,confirmed,rejected}` |

- 已有历史人工端点在流程启用时被拦截并返回 **70005**（例：`POST /asset/receipts/{rid}/accept`、
  `POST /report/reports/{id}/seal`），需改走提交审批；流程停用后恢复可用。

### 4.1 填报端的「保存草稿 / 提交审批」约定（前端强制，全站一致）

凡注册在 `BINDINGS` 的单据，其**填报弹窗/详情页**必须提供两个明确动作，避免填报者误解：

| 按钮 | 文案键 | 行为 |
|---|---|---|
| 保存草稿 | `common.action.saveDraft` | 只落库（状态 `draft`），**不**发起审批 |
| 提交审批 | `common.action.submitApproval` | 落库后立即调 `POST …/submit` 发起审批（primary） |

- **没有草稿态的单据**（`settlement` / `invoice` / `report_seal` / `visitor` 登记）：只有**一个** primary 按钮，
  文案必须是「提交审批」，**不得**写「提交」或「保存」；结算单等在表单上方用 `el-alert` 说明
  "提交后立即发起审批"（`finance.settlement.submitTip`）。
- 「提交审批」按钮按权限点隐藏（`v-permission`）；`v-permission` 支持**数组**表示"任一权限满足"。
- 流程总开关关闭时（`GET /approval/flow-capabilities` 的 `flowEnabled(bizType)` 为 false）只显示「保存草稿」。
- 新增单据类型时：先在 `registry.py::BINDINGS` 登记（`submit_from` 必须含 `draft`），再按上表加两个按钮。

### 5. 事件目录与触发开关

事件总线 `app/common/events.py` 在**同一事务内同步派发**；每个处理器可挂开关键 `event.trigger.<事件>.<处理器>`，
默认开启，关闭即不再执行该联动。

| 事件 | 用途 |
|---|---|
| ApprovalCompleted / ApprovalRejected / ApprovalWithdrawn | 审批通过 / 驳回 / 撤回 → 单据状态回写与后续联动 |
| ApprovalTodoCreated | 生成待办 → 站内信 / 企微 / 短信推送（`event.trigger.ApprovalTodoCreated.notify.todo`，非关键） |
| TaskAssigned | 任务分配到人 → 提醒被指派人 + **自动推进项目状态**（`event.trigger.TaskAssigned.project.start`） |
| FlowStarted | 单据提交审批 → 广播「进入审批」 |
| DocumentStatusChanged | 任意单据状态迁移 → 跨域数据流转 |
| SchedulePlanPublished | 排程方案发布 → 同步甘特与任务计划日期 |
| TaskCompleted | 任务完成 → 自动生成结算单等下游单据 |

- 开关清单由 `GET /admin/automation` 的 `events[].switches` 给出；`critical=true` 的处理器失败会回滚业务事务。

## F6 对外门户扩展（门户专业化 + 访客闭环 + 移动优先）

### 1. 门户新增端点

| 端点 | 权限/登录 | 说明 |
|---|---|---|
| `POST /portal/auth/refresh` | 门户 token | 刷新门户 token（refresh token 存 Redis `portal_refresh:{jti}`，7 天；`typ=portal_refresh`、`aud=portal`） |
| `GET /portal/account` · `PUT /portal/account` | 门户登录 | 读取/修改本账号资料（公司名称、联系人、电话、邮箱） |
| `POST /portal/account/password` | 门户登录 | 修改密码（旧密码校验） |
| `GET /portal/branding` | 公开 | 站点名/Logo/公司全称/地址/电话/邮箱/备案号（门户页脚用） |
| `GET /portal/tenders?page=&size=` | 公开 | 公告列表分页（原为一次拉全量） |

### 2. 门户访客预约（`app/modules/portal/visit_router.py`，prefix `/portal`）

| 端点 | 登录 | 说明 |
|---|---|---|
| `GET /portal/hosts?q=` | 公开 | 被访人选择；**只暴露姓名/部门/职位**，不暴露手机号/邮箱 |
| `GET /portal/zones` | 公开 | 可申请区域（仅 enabled） |
| `POST /portal/visits` | 门户登录 + `perm_scope` 含 `visit` | 提交预约 → `vis_visit(status=pending, source=portal)` → 提交审批引擎 |
| `GET /portal/visits` · `GET /portal/visits/{id}` | 门户登录 | 我的预约 / 详情（审批时间线、当前节点、凭证状态） |
| `POST /portal/visits/{id}/cancel` | 门户登录 | 取消（仅 pending/approving） |
| `GET /portal/visits/{id}/credential` | 门户登录 | 通行凭证（凭证号/有效期/授权区域） |
| `GET /portal/visits/{id}/credential/qr` | 门户登录 | 凭证二维码（`image/svg+xml`；segno 生成，零传递依赖） |
| `GET /portal/visits/{id}/pass?code=` | 公开 | 扫码落地页（校验凭证码） |
| `POST /portal/visits/{id}/checkin` · `.../checkout` | 门户登录 | 访客自助签到/签离；**拒绝放行也必须留痕**（`except BizException: db.commit(); raise`） |

### 3. 门户经营数据（`app/modules/portal/experience_router.py`，prefix `/portal`）

| 端点 | 说明 |
|---|---|
| `GET /portal/progress` | 进度看板：委托/任务/结算/发票/回款聚合，按账号绑定往来单位过滤 |
| `GET /portal/reports` | 已归档报告列表（`rpt_report` join `task_task`），**不含内部意见与审批人** |
| `POST /portal/reports/{id}/download-code` | 生成一次性下载码（Redis `portal_dl:{rid}`） |
| `GET /portal/reports/{id}/download?code=` | 下载报告文件（码校验后即焚） |
| `GET /portal/billing` | 结算 / 开票 / 回款状态聚合；已开票仅 `issued`，已回款仅 `confirmed`，待回款按单据 `max(0, 结算额-确认回款)` |
| `GET /portal/handovers` | 样品样车借还记录 |

**隔离口径**：一律按 `partner_user.customer_id` 过滤；报告只暴露 `sealed/seal_approved/approved` 状态；下载码一次性。

### 4. 动态审批人类型（`FORM_USER` / `FORM_ROLE` / `FORM_DEPT_LEADER`）

门户单据的审批人**每单不同**（如访客单的被访人由表单指定），因此审批引擎新增三类「按表单字段解析」的审批人：

| 类型 | `approver_value` 含义 | 解析 |
|---|---|---|
| `FORM_USER` | 流程变量名（如 `hostUserId`），值为用户 id | `select(User).where(id==v, enabled)` |
| `FORM_ROLE` | 流程变量名，值为角色 code | 复用 `_resolve_role_users` |
| `FORM_DEPT_LEADER` | 流程变量名，值为部门 id | `org.dept_leader_ids(db, dept_id)` |

- 可用变量键由流程定义的 `variables_schema`（JSON：`{key: {type, label}}`）声明，设计器据此给出下拉。
- 外部发起人不是 `sys_user`：引擎用 `FlowInitiator(id=0, name="合作方·XX")`，`approval_instance.initiator_id = 0`（真实用户 id 从 1 起，不冲突）；
  组织类节点（`DEPT_LEADER` 等）在门户单据上会 `auto_pass` 跳过——流程设计时需注意。
- `condition` 节点按 `instance.variables` 路由，敏感区域加签用条件节点表达（如 `securityLevel >= 3`）。

### 5. 访客单接入审批引擎

- `vis_visit` 新增 `flow_instance_id`（BigInteger，nullable，index）与状态 `approving`；迁移 `n7a2b3c4d5e6_portal_visitor_flow.py`（**手写**，见 CLAUDE.md 已知坑）。
- 流程绑定：`biz_type = visitor_visit`，`submitFrom=(pending,)`，`approving→approved/rejected`，`passThrough=True`（流程未配置或停用时直通）。
- 通过后的副作用（`app/modules/visitor/flow_handlers.py`）：置 `approved` + 下发通行凭证 + 短信通知访客 + 通知被访人；
  驳回置 `rejected`。引擎回写时同步写 `vis_approval` 镜像行，保持访客列表的审批历史 UI 不变。
- 域内 `POST /visitor/visits/{vid}/approve` 在访客单**已挂流程实例**时返回 **70005**（与 F5 其他单据同口径：流程已启用不允许人工直通）；
  流程停用或未配置时恢复可用。
- 总开关 `flow.visitor_visit.enabled`（`GET/PUT /admin/automation`）。

### 6. 错误码（F6 新增）

| 码 | 含义 |
|---|---|
| 98010 | 访客预约状态不允许该操作 |
| 98011 | 无权访问该访客预约 |
| 98012 | 凭证已过期或无效 |
| 98013 | 报告下载码无效或已使用 |

前端镜像在 `src/api/types.ts`。

## B9 检测机构合规基线（审计证据链 + 电子签名 + 人员授权）

> 对应《第三方检测机构运营平台合规开发原则》与《人力资源管理模块功能说明》。
> 逐条对照见 [`compliance-baseline.md`](compliance-baseline.md)。三个控制点：
> **C1 审计证据链**（字段级 + 哈希链 + 不可清空）、**C2 电子签名密码学绑定 + 签章后锁定**、**C3 人员授权台账 + 拦截点前置**。

### 1. C1 审计证据链

**`sys_audit_log` 表结构变更**（继承 `AppendOnlyModel`，**物理删除** `deleted` / `version` / `update_time` / `update_by`）

| 新增列 | 类型 | 说明 |
|---|---|---|
| `field_name` | String(64) | 变更字段名（合规 2.2「哪个字段」） |
| `old_value` | Text | 变更前值 |
| `new_value` | Text | 变更后值 |
| `reason` | Text | 变更原因 |
| `user_agent` | String(255) | 终端 UA |
| `chain_seq` | BigInteger **唯一索引** | 链上序号；**存量行为 NULL**（不回填，不伪造历史） |
| `prev_hash` | String(64) | 上一行哈希 |
| `row_hash` | String(64) | 本行哈希 |
| `hash_alg` | String(16) | 哈希算法标识（`HMAC-SHA256`） |

- `create_time` 精度改 **`DATETIME(3)`**（毫秒）。**row_hash 含时间戳，秒精度会让整链重算必失败** —— 迁移 / 模型 / `tests/conftest.py::_ensure_columns` 三处必须同时改。
- `row_hash = HMAC-SHA256(prev_hash ‖ canonical(row))`；`canonical` 按固定字段序生成 `name=value\n` 串，**字段重排 → 哈希不同**。
- 链头表 `sys_audit_chain_head`（单行 `chain_key='main'`）：`last_seq` / `last_hash` / `last_row_id` / `anchored_seq` / `anchored_hash` / `anchored_at` / `write_failures` / `key_version`。
  **链头是唯一权威游标**（`SELECT … FOR UPDATE NOWAIT`），**不用 `MAX(id)`** —— 并发下 `MAX(id)` 必然产生同 `prev_hash` 分叉。
- 失败台账 `sys_audit_failure`（只追加）：审计写不进去时留痕，**证据缺口本身也要留痕**。
- 迁移里加 `BEFORE UPDATE` / `BEFORE DELETE` 触发器 `SIGNAL SQLSTATE '45000'` 物理阻断 `sys_audit_log` 改删；`downgrade()` 必须 `DROP TRIGGER`。
- **`record()` 保持全部旧参数**，新增 keyword-only 且带默认值（`field_name` / `old_value` / `new_value` / `reason` / `user_agent` / `strict`）→ **全仓 283 处调用点零改动**。
  - 默认尽力而为：失败只记 `sys_audit_failure`，不阻断业务；
  - `strict=True`（或全局开关 `audit.strict.enabled`）时抛 **30005**，由调用方 `db.commit()` 回滚整个事务。
  - `trace_id` / `ip` / `user_agent` 缺省从 `app/core/reqctx.py` 的请求上下文取（`server_now` 每请求缓存一次）。

**客户端 IP 口径（`app/core/client_ip.py`）**

- 审计里的 `ip` / `sys_login_log.ip` / NDA 签名绑定的 IP 一律是**真实客户端 IP**，由 `client_ip(request)` 从 `X-Forwarded-For` 还原：
  - **跳数模式**（默认）：从链右侧往左数 `TRUSTED_PROXY_HOPS` 跳（默认 `2` = 上层网关 + 容器 nginx）；链短于跳数时取最左一条。
  - **网段模式**：配了 `TRUSTED_PROXY_CIDRS` 时以网段判定（优先于跳数），从右往左跳过受信任代理网段。
  - 回落链：无 `X-Forwarded-For` → `X-Real-IP` → TCP 对端地址。`TRUST_PROXY_HEADERS=false` 或 `TRUSTED_PROXY_HOPS=0` 时**不采信任何代理头**。
- **不要直接用 `request.client.host`** —— 应用在容器 nginx 之后，那只是 nginx / 网关容器的内网 IP。
- nginx 侧已透传 `X-Real-IP` / `X-Forwarded-For`（追加语义）；**网关侧也必须用追加语义**（nginx：`$proxy_add_x_forwarded_for`），原样透传客户端自带头会让链首可伪造。

**端点**（`app/modules/admin/router.py`，权限 `admin:audit:list`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/admin/audit-logs` | 列表；出参新增 `fieldName` `oldValue` `newValue` `reason` `userAgent` `chainSeq` `rowHash` `hashAlg` `username` |
| GET | `/admin/audit-logs/chain/verify?mode=full\|since_anchor&fromSeq=` | 链完整性校验 → `{ok, mode, checked, firstSeq, lastSeq, headSeq, headHash, headMatchesLastRow, brokenAt:{seq,rowId,reason,expected,actual}, anchor:{seq,hash,at,file,truncated,match}, legacyRows, writeFailures, hashAlg, keyVersion}` |
| GET | `/admin/audit-logs/anchors` | 锚点历史（倒序）→ `{items:[{seq,hash,at,file}]}` |
| POST | `/admin/audit-logs/anchor` | 立即锚定当前链头 → `{seq, hash, at, file}` |
| GET | `/admin/audit-logs/{row_id}/evidence` | 单条证据详情 → 链上位置 + `recalculatedHash` + `hashValid`（存量行 `chainSeq` 为空 → `hashValid=false`） |
| GET | `/admin/audit-logs/export` | 导出新增字段级列与链序号 |

- `brokenAt.reason` 取值：`seq_gap`（断号 = 有行被删）/ `prev_hash_mismatch`（链接断裂）/ `row_hash_mismatch`（内容被改）/ `head_mismatch`（链头被改）。
- **锚点写在 DB 之外的文件** `backend/data/audit-anchor/anchor-YYYYMMDD.txt`（只追加，每行 `seq|hash|ts|hmac`）→ 整链被重写/截断时锚点对不上。DB 里的 `anchored_seq/anchored_hash` 只用于 UI 展示，**校验以文件为准**。备份成功后自动锚定。

**「一键清空」变更**（`app/modules/maintenance/service.py`）

- `sys_audit_log` / `vis_access_log` / `vis_nda` **移出清空清单** → 新常量 `RETAINED_AUDIT_TABLES`；`purge()` 返回体新增 `retainedAuditTables` 公开保留清单。
- `hr_authorization` / `hr_authorization_event` **必须登记进清空清单**（否则编号序列清零后撞唯一键，见 CLAUDE.md 已知坑）。

### 2. C2 电子签名密码学绑定

**`app/core/signature.py`**：HMAC-SHA256 签名/验签。密钥 `sha256("bizsys:evidence-signature:" + jwt_secret)`（与 `app/core/crypto.py` 同源、**域分隔前缀不同**）；`hmac.compare_digest` 比对。固定字段组 `NDA_FIELDS` / `REPORT_SEAL_FIELDS`。

**NDA**（`vis_nda` 新增列 `signed_by_id` `signed_by_name` `signed_ip` `sign_alg` `sign_version`）

- 签名绑定内容：`biz_type + nda_no + 姓名/单位/证件号/标题 + 签署时间 + 签署人 id/姓名 + 真实 IP + 手写图 sha256`。
  **用单号而不是自增 id** —— id 在 insert 前未知会造成循环依赖。
- 真实 IP 从 `reqctx.current().ip` 取（原先 `ip=""` 硬编码为空）；该值已是**还原后的真实客户端 IP**（见上文「客户端 IP 口径」）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/visitor/nda/{nid}/verify` | → `{id, ndaNo, valid, verdict, alg, signedBy, signedAt, signedIp, reason}` |

- `verdict`：`valid`（签名与内容一致）/ `invalid`（内容被改或签名被伪造）/ **`legacy-unverifiable`**（存量行 —— 无密钥 sha256，离线可复算，**不能当密码学证据**）。
- 存量行迁移时标 `sign_version='legacy-sha256'`；前端打灰标「不可作为密码学证据」。
- 验签失败时写审计（`visitor` / `nda_verify`）。

**报告签章**（`rpt_report` 新增列 `seal_by_name` `seal_content_hash` `seal_signature` `seal_alg` + 三级角色 `preparer_id/name` `reviewer_id/name` `approver_id/name`）

- 内容哈希 `compute_content_hash(db, r)` = `sha256(最终PDF字节sha256 | report_no | task_item_id | sha256(conclusion))`；文件丢失返回空串（只能验签名）。
- **顺序铁律**：内容哈希必须在 `apply_seal_watermark()` **之后**算 —— 盖章会产出新 PDF，先算必然对不上。
- `seal_time` 列是 `DATETIME(0)`，签名载荷按**秒口径**计算。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/report/reports/{rid}/seal/verify` | → `{id, reportNo, signatureValid, contentMatch, contentUnavailable, alg, sealedBy, sealedAt, contentHash, reason}` |

- `signatureValid` = 签名未被伪造且单据关键字段未被改；`contentMatch` = 签章后内容没被改；`contentUnavailable` = 最终 PDF 已丢失。
- **签章后锁定**：`report/service.py::assert_report_editable()`，`status == 'sealed'` 抛 **61003**（统一挂到 `update_remark` / `update_conclusion` / AI 摘要采用 / AI 辅助采用）。

### 3. C3 人员授权台账

**表 `hr_authorization`**（继承 `BaseModel`；单号前缀 `AU`）

| 列 | 说明 |
|---|---|
| `auth_no` | 授权编号（唯一） |
| `user_id` / `user_name` | 被授权人 |
| `dept_id` / `dept_name` | 被授权人部门（新建/编辑时从 `sys_user` 回填） |
| `auth_type` | `test_item` 检测项目 / `device` 设备操作 / `report_role` 报告角色 / `signer` 授权签字 |
| `role_code` | `preparer` 编制 / `reviewer` 复核 / `approver` 批准 / `signer` 签字 |
| `scope_method` / `scope_params` | 检测方法/标准 + 方法参数 |
| `scope_device_id` / `scope_device_name` | 具体设备 |
| `scope_domain` | 业务域/专业域 |
| `scope_json` | 范围快照 —— **只做展示兜底，不做过滤依据** |
| `valid_from` / `valid_to` | 有效期 |
| `status` | `draft` / `approving` / `confirmed` / `active` / `suspended` / `expired` / `revoked` / `rejected` |
| `applicant_id/name` `approver_id/name` `approved_at` `activated_at` `flow_instance_id` `last_reason` `remark` | 申请与审批 |

索引：`(user_id, auth_type, status)`、`(auth_type, status)`、`(status, valid_to)`。

**表 `hr_authorization_event`**（继承 `AppendOnlyModel`，**只追加**，无 `deleted`/`version`）：`authorization_id` `auth_no` `event_type` `from_status` `to_status` `operator_id/name` `reason` `effective_at` `snapshot` → 支撑**回放任一历史时点的授权状态**。

**状态机**：`draft → confirmed → active ⇄ suspended → expired / revoked`（另有 `approving` / `rejected`）。
暂停 / 撤销 / 过期**原因必填**；每次变更写事件表 + **字段级审计**（`field_name='status'`、`old_value`、`new_value`、`reason`、`strict=True`）。

**端点**（`app/modules/hr/authorization_router.py`，prefix `/hr`）

| 方法 | 路径 | 权限码 | 说明 |
|---|---|---|---|
| GET | `/hr/authorizations` | `hr:authorization:list` | 列表；`q` 搜 `auth_no`/`user_name`/`scope_*`/`remark`；`filters[auth_type]` `filters[role_code]` `filters[user_id]` `filters[dept_id]` `filters[status]`；`range[valid_from]` `range[valid_to]`；`sort` |
| GET | `/hr/authorizations/counts` | `hr:authorization:list` | 状态页签计数（含 `all`） |
| GET | `/hr/authorizations/export` | `hr:authorization:export` | xlsx（与列表同一套过滤口径） |
| GET | `/hr/authorizations/options/users?q=` | `hr:authorization:list` | 被授权人远程检索 → `[{value,label,sub,deptName}]` |
| GET | `/hr/authorizations/{aid}` | `hr:authorization:list` | 详情（附 `timeline`） |
| GET | `/hr/authorizations/{aid}/timeline` | `hr:authorization:list` | 变更轨迹（只追加，倒序） |
| GET | `/hr/authorizations/{aid}/state-at?at=` | `hr:authorization:list` | **回放某历史时点的授权状态** |
| POST | `/hr/authorizations` | `hr:authorization:create` | 新建（草稿）；201 |
| PUT | `/hr/authorizations/{aid}` | `hr:authorization:edit` | 编辑（仅 `draft` / `rejected`） |
| POST | `/hr/authorizations/{aid}/submit` | `hr:authorization:submit` | 提交审批（**不允许人工直通**：未配置流程定义直接报错） |
| POST | `/hr/authorizations/{aid}/activate` | `hr:authorization:activate` | 生效（`confirmed → active`） |
| POST | `/hr/authorizations/{aid}/suspend` | `hr:authorization:activate` | 暂停（**原因必填**） |
| POST | `/hr/authorizations/{aid}/resume` | `hr:authorization:activate` | 恢复（`suspended → active`） |
| POST | `/hr/authorizations/{aid}/revoke` | `hr:authorization:revoke` | 撤销（**原因必填**；立即生效） |
| POST | `/hr/authorizations/{aid}/expire` | `hr:authorization:revoke` | 过期（**原因必填**） |

**拦截点前置**（`app/modules/hr/authorization.py::assert_authorized`）

| 位置 | 校验 |
|---|---|
| `report/router.py:224`（报告编制） | 编制人须有 `report_role=preparer` 授权（+ 方法维度 = `TaskItem.std`） |
| `report/router.py:307`（报告用章） | 用章人须有 `report_role=approver` 或 `signer` 授权 |
| `task/process_router.py:249,257`（派工 / 派设备） | 受派人须有该任务方法的 `test_item` 授权；派设备须有 `device` 授权 |
| `task/router.py:974`（检测进度录入） | 录入人须有 `test_item`（+ `device`）授权 |

- **超管旁路**（`role_code='super'`）+ **`sys_config` 双开关** `auth.enforce.report` / `auth.enforce.task`（默认开）。
- **不做跨请求缓存**（撤销必须立即生效）；请求内 memo 走 `db.info`。
- 越权抛 **63007**；授权过期抛 **63009**。

**SoD 动态探测**（`report/service.py::resolve_report_roles`）：从签批实例的 `approval_record` 取通过序列 → 编制/复核/批准；`node_count >= 2` 时**硬拦截**（三人不得同人 + 各自持对应角色授权 → 63008），否则**降级告警**写审计。管理员在「流程设置」给 `report_sign` 发新版本加节点 → `flow_version` 递增 → **代码零改动即变硬拦截**。

**流程绑定**（`app/modules/approval/registry.py`，BINDINGS 共 **18** 条）

```
FlowBinding(biz_type="hr_authorization", definition_code="hr_authorization_approve",
            submit_from=("draft","rejected"), approving_status="approving",
            approved_status="confirmed", rejected_status="rejected",
            pass_through=False, submit_perm="hr:authorization:submit", doc_no_field="auth_no")
```

`pass_through=False` → 未配置流程定义时提交直接报错，**授权不允许绕过审批**。总开关 `flow.hr_authorization.enabled`（`GET/PUT /admin/automation`）。
种子流程 `hr_authorization_approve`：科室（`DEPT_LEADER`）→ 技术负责人 `tech1` → 质量负责人 `qa1`。**不用 ROLE 节点**（无人拥有该角色时引擎会"解析失败自动跳过" → 审批形同虚设）。

### 4. B9 新增错误码

| 码 | 常量 | 含义 |
|---|---|---|
| 30003 | `ADMIN_AUDIT_CHAIN_BROKEN` | 审计链校验不通过（断链/篡改） |
| 30004 | `ADMIN_AUDIT_CHAIN_LOCK_TIMEOUT` | 审计链写入锁冲突，请重试 |
| 30005 | `ADMIN_AUDIT_WRITE_FAILED` | 审计写入失败，操作已回滚 |
| 61003 | `REPORT_SEALED_LOCKED` | 报告已签章锁定，需作废重做 |
| 61004 | `REPORT_SIGNATURE_INVALID` | 签章签名或内容哈希校验失败 |
| 63005 | `HR_AUTH_INVALID_STATE` | 授权状态不允许该操作 |
| 63006 | `HR_AUTH_NOT_FOUND` | 授权记录不存在 |
| 63007 | `HR_AUTH_DENIED` | 无相应授权（越权拦截） |
| 63008 | `HR_AUTH_SOD_VIOLATION` | 职责分离冲突（编制/复核/批准不得同人） |
| 63009 | `HR_AUTH_EXPIRED` | 授权已过期 |
| 98014 | `VISITOR_NDA_SIGNATURE_INVALID` | NDA 签名校验失败 |

前端镜像在 `src/api/types.ts`（**新增业务错误码必须同时在两侧登记**）。

### 5. 种子与菜单

- 菜单：`menu.hrCenter` 下新增 `menu.authorization` → 路径 `/hr/authorizations`，componentKey `hr/AuthorizationList`，权限 `hr:authorization:list`；按钮权限 `create` / `edit` / `submit` / `approve` / `activate` / `revoke` / `export`。
  `menu.staff`（`hr:staff:list` 占位页，承载 HR L1 人员档案）**保留不动**。
- 角色：新增 `hr_manager`（人事管理员，挂全部 `hr:authorization:*`）；`biz_user` 只加 `hr:authorization:list`（只读反查）—— 授权管理属质量/人事职责，与检测员**职责分离**。
- 账号：`tech1`（技术负责人）/ `qa1`（质量负责人）/ `hr1`（人事管理员），密码 `Test@123456`。
- 编号规则：新增 `hr_authorization` → 前缀 `AU`。

## B10-1 HR L1 组织架构 + 员工主数据 + 人事事务

> 对应《人力资源管理模块功能说明》**L1 基础人事管理**。组织架构与员工主数据是其余所有域的地基 ——
> 部门树决定审批链解析（`DEPT_LEADER` / `SUPERVISOR_CHAIN` 走 `sys_dept.parent_id`），
> 员工在职状态决定 B9 授权台账是否应当继续生效，离职当日清权目前**由本批次首次落进代码**。
>
> **单一写入口原则**：部门只有一张表 `sys_dept`（扩列），写入口统一留在 `POST/PUT /admin/depts`；
> HR 域只提供**岗位**（`hr_position`）与**变更轨迹**（`hr_org_change`），不新建部门表、不开双轨。

### 1. 数据模型

**`sys_dept` 扩展列**（迁移 `na2b3c4d5e6_hr_l1_org_employee.py`，全手写）

| 列 | 类型 | 说明 |
|---|---|---|
| `dept_type` | String(16) default `'dept'` | `site`场所 / `company`公司 / `division`事业部 / `dept`科室 / `lab`实验室 / `team`班组 |
| `site_code` | String(32) default `''` | 场所编码（多场所：总部 + 分支实验室） |
| `address` | String(255) default `''` | 办公地址 |
| `manager_id` | BigInteger nullable | 部门负责人 → `sys_user.id`，**权威写入方**，与任职表 `is_leader` 双向同步 |
| `effective_from` / `effective_to` | Date nullable | 有效期 |

**新表**（`app/modules/hr/models.py`）

| 表 | 基类 | 说明 |
|---|---|---|
| `hr_position` | `BaseModel` | 岗位说明书：`code` / `name` / `dept_id` / `site_id` / `position_type`(staff/manager/key) / `duty` / `requirement` / `report_to_id` / `key_role` / `primary_user_id`(A角) / `backup_user_id`(B角) / `status` |
| `hr_employee` | `BaseModel` | 员工一人一档：`employee_no`(unique) / `user_id`(1:1 → `sys_user`) / `name` / `id_no`(密文) / `id_type` / `gender` / `birth_date` / `education` / `major` / `mobile` / `email` / `employ_type`(labor/engage/part_time/intern) / `employ_status`(probation/regular/idle/resigned/retired) / `dept_id` / `position_id` / `hire_date` / `leave_date` / `contract_no` / `contract_start` / `contract_end` |
| `hr_employee_control` | `BaseModel` | 黑白名单：`employee_id` / `control_type`(blacklist/whitelist) / `reason` / `effective_from` / `effective_to` / `status` |
| `hr_employment` | `BaseModel` | 人事事务单据（单号前缀 `EM`）：`emp_no` / `event_type`(onboard/transfer/resign/rehire) / `employee_id` / `user_id` / `dept_id` / `new_dept_id` / `position_id` / `new_position_id` / `effective_date` / `status` / `flow_instance_id` / `applicant_id` / `approver_id` / `approved_at` / `create_account` / `account_username` / `account_password`(密文) / `account_roles` |
| `hr_employment_event` | `AppendOnlyModel` | 人事事务变更轨迹（**只追加**，无 `deleted` / `version`） |
| `hr_delegate` | `BaseModel` | 代理人（AB 角，**不借账号**）：`principal_id` / `agent_id` / `scope`(position/auth/task) / `position_id` / `auth_id` / `effective_from` / `effective_to` / `status`(enabled/expired/revoked) / `auto_takeover` |
| `hr_org_change` | `AppendOnlyModel` | 组织变更快照：`object_type`(dept/position/employee) / `object_id` / `change_type` / `before_json` / `after_json` / `operator_id` / `effective_at`(`DATETIME(3)`) / `reason` |

### 2. 敏感个人信息：加密 + 脱敏 + 明文唯一出口

- `hr_employee.id_no` 落库为 **AES-GCM 密文**（`enc:` 前缀，域 `hr-employee-idno`，与配置密钥 / 电子签名密钥**域分隔**）。
- 列表 / 详情出参**一律掩码**：前 4 + `*`×(len-8) + 后 4（如 `3301**********1234`）。
- **明文唯一出口**：`GET /hr/employees/{eid}/id-no`（权限 `hr:staff:idno`），**每次访问写 `sys_audit_log`**
  （action `hr_employee_idno_view`，字段级 + 哈希链）—— 谁查看了谁的证件号必须可归因。
- 证件号唯一性校验**只能解密后逐条比对**（密文不可 SQL 比对），HR 档案量级（千级）开销可忽略。

### 3. 端点

**组织架构**（`app/modules/hr/org_router.py`，prefix `/hr`）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/hr/org/positions` | `hr:position:list` | 岗位列表（分页 / `q` / `filters[dept_id]` / `filters[key_role]` / `filters[position_type]`） |
| GET | `/hr/org/positions/counts` | `hr:position:list` | 页签计数 |
| GET | `/hr/org/positions/export` | `hr:position:list` | 导出 |
| POST | `/hr/org/positions` | `hr:position:create` | 新建岗位 |
| PUT | `/hr/org/positions/{pid}` | `hr:position:edit` | 编辑岗位 |
| DELETE | `/hr/org/positions/{pid}` | `hr:position:edit` | 删除岗位（清理 A/B 角引用） |
| GET | `/hr/org/changes` | `hr:org:list` | 组织变更轨迹（`filters[object_type]` / `filters[object_id]` / `filters[change_type]`） |
| GET | `/hr/org/options` | `hr:org:list` | 下拉选项（场所 / 部门 / 岗位 / 关键岗位 / 人员） |

**部门（写入口在 admin 域）**：`POST/PUT /admin/depts`（`admin:dept:edit`）接收扩展字段；写 `manager_id` 时同步任职表 `is_leader=1`。

**员工主数据**（`app/modules/hr/employee_router.py`，prefix `/hr`）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/hr/employees` | `hr:staff:list` | 员工列表（`filters[employ_status]` / `filters[employ_type]` / `filters[dept_id]` / `filters[position_id]` / `filters[education]`） |
| GET | `/hr/employees/counts` | `hr:staff:list` | 页签计数（按 `employ_status`） |
| GET | `/hr/employees/options` | `hr:staff:list` | 人员下拉 |
| GET | `/hr/employees/account-options` | `hr:staff:list` | 可绑定的系统账号（`?q=&employeeId=&limit=200`；只含**未绑定任何档案**的账号 + `employeeId` 本人已绑的账号）→ `[{id,username,name,status,deptName,employeeNo,boundEmployeeId,boundEmployeeName}]`（0.21.0，**声明在 `/employees/{eid}` 之前**） |
| GET | `/hr/employees/export` | `hr:staff:export` | 导出（证件号仍为掩码） |
| GET | `/hr/employees/{eid}` | `hr:staff:list` | 详情（档案 + 任职 + 授权 + 代理 + 人事轨迹聚合） |
| GET | `/hr/employees/{eid}/id-no` | `hr:staff:idno` | **证件号明文唯一出口**（写审计） |
| GET | `/hr/employees/{eid}/timeline` | `hr:staff:list` | 档案变更时间线 |
| POST | `/hr/employees` | `hr:staff:create` | 建档（工号 / 证件号 / 兼职冲突 / 关键岗位校验 / **账号 1:1 校验**；可带 `userId` 直接绑已有账号） |
| PUT | `/hr/employees/{eid}` | `hr:staff:edit` | 改档（**显式传 `userId` 才会绑定 / 解绑**，不传 = 不动；绑定 / 解绑写 `hr_employee_link_user` 审计） |
| DELETE | `/hr/employees/{eid}` | `hr:staff:edit` | 删除（有未完结人事事务时拒绝 → 63012） |
| POST | `/hr/employees/{eid}/control` | `hr:staff:edit` | 黑白名单管控 |

**人事事务 + 代理人**（`app/modules/hr/employment_router.py`，prefix `/hr`）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/hr/employments` | `hr:employment:list` | 事务列表（`filters[event_type]` / `status` / `range[effective_date]`） |
| GET | `/hr/employments/counts` | `hr:employment:list` | 页签计数 |
| GET | `/hr/employments/{eid}` | `hr:employment:list` | 详情 |
| GET | `/hr/employments/{eid}/timeline` | `hr:employment:list` | 变更轨迹 |
| POST | `/hr/employments` | `hr:employment:create` | 新建（草稿）；入职可勾选「开账号」并填初始密码 / 角色 |
| PUT | `/hr/employments/{eid}` | `hr:employment:edit` | 编辑（仅 `draft` / `rejected` 可编辑） |
| POST | `/hr/employments/{eid}/submit` | `hr:employment:submit` | 提交审批 |
| POST | `/hr/employments/{eid}/withdraw` | `hr:employment:submit` | 撤回（仅发起人且无人处理） |
| POST | `/hr/employments/{eid}/effect` | `hr:employment:effect` | **生效**（执行副作用，见下） |
| GET | `/hr/delegates` | `hr:delegate:list` | 代理人列表 |
| POST/PUT/DELETE | `/hr/delegates[/{did}]` | `hr:delegate:edit` | 代理人维护（`scope=position` 必须给 `positionId`） |

### 4. `hr_employment` 状态机与「审批通过 ≠ 生效」

```
draft ──submit──▶ approving ──approve──▶ approved ──effect──▶ effective
  ▲                   │                      │
  └──withdraw─────────┘◀────reject───────────┘
                      reject ──▶ rejected ──(改档/重新提交)──▶ draft
```

- **`approved`（审批通过）≠ `effective`（副作用已执行）**。离职需**择时生效**（离职当日回收权限），
  因此必须有一个独立的 `POST /hr/employments/{eid}/effect` 动作。
- 流程绑定（`app/modules/approval/registry.py::BINDINGS` 第 **19** 条）：
  `biz_type="hr_employment"` / `definition_code="hr_employment_approve"` / **`pass_through=False`**
  —— 人事事务**不允许人工直通**（合规红线）；流程总开关关闭时提交报 **70006**。
- 状态守卫：`draft` 直接 `effect` → **63014**；`approving` 不可编辑；`approved` 不可编辑。

**生效副作用（`app/modules/hr/employment.py::effect_employment()`，全部写字段级审计 `strict=True`）**

| 事件 | 副作用 |
|---|---|
| **onboard** 入职 | 建 `sys_user`（登录名 = 工号或表单指定；**自动生成**的初始密码明文**只在生效响应里出现一次**，HR 表单填的密码不回显）→ 按岗位 `position_type` 绑默认角色（`staff` → `biz_user`）→ 建立主部门任职（`is_primary=1`）→ 回填 `hr_employee.user_id` → 同步 `sys_user.employee_no` / `hire_date` → `employ_status=probation` |
| **transfer** 调岗 | 更新 `hr_employee.dept_id/position_id` → 更新 `sys_user.dept_id/dept_name` → 同步主部门任职（唯一 `is_primary=1`） |
| **resign** 离职 | `sys_user.status='disabled'`（**不删除**，ALCOA 完整）→ `mfa_enabled=0` → **撤销 B9 授权台账**（该用户全部 `active/suspended/confirmed` → `revoked` + 写 `hr_authorization_event`）→ **代理失效**（作为委托人 → `expired`；作为代理人且委托人已离职 → 一并 `expired`）→ **清岗位 A/B 角** → `employ_status='resigned'` + `leave_date` → 写一条「**物理权限（门禁 / 钥匙 / 工牌）回收待现场确认**」审计（本系统无门禁对接，诚实标注外部依赖） |
| **rehire** 返聘 | **恢复原账号**（`status='enabled'`，保持一人一号历史连续）→ `employ_status='regular'`。**不恢复授权** —— 能力须重新确认 |

### 5. B10-1 新增错误码

| 码 | 常量 | 含义 |
|---|---|---|
| 63010 | `HR_ORG_INVALID_STATE` | 组织架构状态不允许该操作 |
| 63011 | `HR_EMP_NOT_FOUND` | 员工档案不存在 |
| 63012 | `HR_EMP_INVALID_STATE` | 员工档案状态不允许该操作（如存在未完结人事事务时删除） |
| 63013 | `HR_EMP_DUPLICATE` | 工号 / 证件号重复 |
| 63014 | `HR_EMPLOYMENT_INVALID_STATE` | 人事事务状态不允许该操作 |
| 63015 | `HR_EMPLOYMENT_NOT_FOUND` | 人事事务单不存在 |
| 63016 | `HR_EMP_CONFLICT` | 员工冲突（兼职重复 / 兼职任关键岗位 / 黑名单入职） |
| 63017 | `HR_POSITION_NOT_FOUND` | 岗位不存在 |
| 63018 | `HR_DELEGATE_INVALID_STATE` | 代理人配置状态不允许该操作（如 `scope=position` 未指定岗位） |

前端镜像在 `src/api/types.ts::ERROR_CODES`。

### 6. 种子与菜单

- 菜单：`menu.hrCenter` 下新增
  - `menu.hrOrg` → `/hr/org`，componentKey `hr/OrgStructureList`，权限 `hr:org:list`；
  - `menu.hrPosition` → `/hr/positions`，componentKey `hr/PositionList`，权限 `hr:position:list`；
  - `menu.hrEmployment` → `/hr/employments`，componentKey `hr/PersonnelAffairsList`，权限 `hr:employment:list`。
  `menu.staff` → `/hr/staff`，componentKey `hr/StaffList`，权限 `hr:staff:list`（**占位页已替换为真实列表**）。
- 按钮权限：`hr:position:create/edit` `hr:staff:create/edit/export/idno` `hr:employment:create/edit/submit/effect` `hr:delegate:list/edit`。
- 角色：`hr_manager`（人事管理员）加 `hr:org:list` `hr:position:*` `hr:staff:*` `hr:employment:*` `hr:delegate:*`
  + 菜单 `menu.dept`（从而拿到 `admin:dept:list` / `admin:dept:edit` —— 人事管理员本就该维护部门树）；
  **`biz_user` 不加员工档案权限**（个人信息隔离）。
- 审批流程定义 `hr_employment_approve`：`(1,"人事主管审核","hr1") → (2,"总经理审批","admin")`
  —— **用固定 USER 节点**（ROLE 节点在无人拥有该角色时会被引擎跳过）。
- 编号规则：`hr_employment` → 前缀 `EM`（如 `EM202611230001`）。

## E1 企业微信审批 + 组织数据移植（39 模板 / 11 部门 / 23 标签 / 40 人）

> 本章记录「把企业微信在用的 39 个审批模板与组织架构完整移植到 bizSys」的落地口径。
> 数据落位：**不新建组织表** —— 部门进 `sys_dept`、标签进 `sys_role`（只做审批人来源）、人员进 `sys_user` + `sys_user_dept` + `hr_employee`。
> **隐私约束**：组织与人员**全模拟**（用户名 `mockNNN`、姓名 `模拟员工NN`），证件号 / 手机 / 邮箱 / 企微 vid **一律为空**，源 HTML 不入库。

### 1. 表单控件映射

| 企业微信控件 | 目标 `type` | 说明 |
| --- | --- | --- |
| Text / Textarea / Number / Money / Date / DateRange | `text` `textarea` `number` `money` `date` `daterange` | 一一对应 |
| Selector | `select` | 选项由「单选：A / B / C」解析，用**选项标签**作值（条件值同源） |
| File | `file` | 复用现有 URL 列表控件 |
| Contact（成员） | `user` | `contact.type=multi` → `multiple=true`（多选，值为人员 id 数组）；`contact.mode=department` → `resource` + `resource=dept` |
| Tips | `text_block` | 说明块，渲染 `description || label` |
| RelatedApproval | `resource` + `resource=oa_instance` + `relatedFormKeys` | 关联本系统已发起的其他审批单 |
| Table | `table` | 子列由「明细字段：…」解析，类型按列名推断（金额→money / 数量→number / 余→text） |
| Formula | `formula` | 表达式支持 `+ - * /`、字段引用、`SUM(表key.列key)`、`HOURS(字段key)` |
| PhoneNumber | `phone` | 手机号（`inputmode=tel`） |
| Location | `location` | 打卡地点文本（不接地图 SDK） |
| Attendance / Vacation / PunchCorrection | `attendance` | 假勤原子控件（`refType` = attendance / vacation / punch），值 `{kind, detail, hours}` |
| Onboarding / Regularization / Transfer / Resignation | `hr_ref` | 人事原子控件（`refType` = onboard / regular / transfer / resign） |

> **`daterange` 不可作为流程变量**（`EXPOSABLE_TYPES` 不含它）。企微对「时长」按小时做数值比较，导入器为此合成 `HOURS(<fieldkey>)` 公式字段（`hours_<fieldkey>`）暴露给引擎，原始 daterange 保持不暴露。

### 2. 条件判断

- 条件规则支持**规则组** `{logic: "and"|"or", rules: [...]}`（可嵌套），单条规则的操作符：
  `eq` `ne` `gt` `gte` `lt` `lte` `in` `contains` `between` `empty` `not_empty`。
- `between` 的值为区间 `[lo, hi]`（或 `{min,max}` / `{lo,hi}`）。
- 企微 op 编码 → 引擎 op（**文档未给出 op 语义**，按 21 条条件的显示文案交叉推定）：

| 企微 op | 引擎 op | 佐证 |
| --- | --- | --- |
| op1 | `eq` | — |
| op2 | `gt` | 差旅「大于 3 天」= op2 / 72（小时） |
| op3 | `lt` | 「十万以下」= op3 / 100000 |
| op4 | `gte` | 「百万以上」= op4 / 1000000 |
| op5 | `lte` | 请假 op5 / 72 |
| op6 | `between` | 「1000-10000」「10w-100w」 |

> **待人工复核（导入报告首屏列出）**：
> - op2 / op4 的 `gt` / `gte` 归属仅在「恰好等于阈值」时有差异；
> - 2 处 `op6 / undefined` 区间阈值缺失 → 按条件标题重建（`reconstructed=true`）；
> - 1 处 `op2 / undefined`（通用审批单「预算金额」）阈值不可知 → 落 `gt 0`（`needs_review=true`）；
> - 3 处字段权限键未能对应到明细列 → 已忽略。

### 3. 节点类型与审批人来源

| 企微 | 目标 `nodeType` / `approverType` |
| --- | --- |
| 审批节点 | `approval`（签署方式 `or` / `and` / `sequential`） |
| 条件分支 | `condition`（`branches[{expr,targetSeq}]` + `defaultSeq`） |
| 抄送节点 | `cc`（不阻塞） |
| 办理节点 | `executor`（新增：单人处理；`options.executorCommentRequired` 时办理意见必填） |
| 指定成员 / 指定联系人 | `USER` |
| 直属上级 / 部门负责人 | `DEPT_LEADER` / `PARENT_DEPT_LEADER` / `SUPERVISOR_CHAIN`（按发起人组织解析） |
| 角色 | `ROLE` |
| **标签** | `ROLE`（`wc_tag_<slug>` —— 标签 → 角色的**唯一通道**，不额外绑定菜单权限） |
| 申请人自选 | `FORM_USER`（`approverValue` 存**流程变量名**，由 `variables_schema` 声明） |

图结构**线性化**：企微是「树 + 一个多父抄送节点」的 DAG，引擎按 seq 线性推进 → 导入器做 DFS 前序遍历产出节点序列，共享节点按路径复制（与企微「每条路径各发一次抄送」语义一致），分支 `targetSeq` 在 seq 分配后回填，环路用 visited 集合防呆。

### 4. 流程通用选项（`approval_definition.options`）

JSON，10 个键；**未配置时全部保持既有行为**（向后兼容）：

| 键 | 含义 | 生效点 |
| --- | --- | --- |
| `commentRequired` | 审批意见必填 | `engine.approve`（**通过**也必须填）→ `70003` |
| `commentSignRequired` | 审批意见需签名 | `engine.approve` / `engine.reject` 缺签名 → `70003`；签名写入 `approval_record.payload.signature` |
| `executorCommentRequired` | 办理意见必填 | `engine.approve`（办理节点）→ `70003` |
| `allowAddSign` | 允许加签 | `engine.add_sign`（显式 `false` 才禁止） |
| `allowWithdrawAfterApproved` | 通过后申请人可撤销 | `engine.withdraw` |
| `allowModifyFlow` / `allowModifyCc` | 审批人可改流程 / 可改抄送 | 预留 |
| `executorCanModify` | 办理人可修改表单 | 预留 |
| `allowProxySubmit` | 允许他人代提交 | 预留 |
| `detailTablePermission` | 明细表权限控制 | 预留 |

> **签名只作用于审批节点**（办理节点走「办理意见必填」口径）。前端在待办上按 `ApprovalTask.commentSignRequired` 展示 `SignaturePad`，签名以 PNG dataURL 随 `commentSignature` 提交。
> 待办出参新增 `commentRequired` / `commentSignRequired` / `executorCommentRequired` / `allowAddSign` 四个标记。

### 5. 节点字段权限（`approval_node.field_permissions`）

JSON：`{字段key: "editable" | "viewonly" | "hidden"}`。
生效于 `GET /oa/instances/{id}`：按**当前调用者所在待办节点**取掩码 —— `hidden` 字段从 schema 与 data 中剔除，`viewonly` 字段下发 `readOnly: true`（前端渲染为只读）。企微 1487 条「仅可见」记录全部迁为 `viewonly`。

### 6. 表单可见范围（`oa_form.scope_json`）

JSON：`{"depts": [...], "roles": [...], "users": [...]}`，**空 = 全员可见**。`GET /oa/catalog` 按当前用户的部门 / 角色 / 账号过滤。

### 7. 流程包 JSON 化（`bizsys.flowpackage/v1`）

一套 schema 承载「OA 表单 + 审批定义」，用于批量导入导出：

```jsonc
{
  "schema": "bizsys.flowpackage/v1",
  "exportedAt": "2026-11-24T10:00:00",
  "packages": [{
    "code": "wc_payment_apply_approve",   // 流程定义 code
    "name": "付款申请",
    "bizType": "oa",
    "enabled": true,
    "remark": "",
    "flowVersion": 1,
    "source": "wecom",                     // wecom / bizsys
    "form": { "key": "wc_payment_apply", "name": "…", "category": "…", "icon": "", "sort": 0,
              "description": "", "scope": { "depts": [], "roles": [], "users": [] },
              "fields": [ /* OaField[] */ ] },
    "flow": { "variablesSchema": {}, "options": {}, "nodes": [ /* 节点 */ ], "edges": [ ] }
  }]
}
```

**幂等**：导入按 `code` upsert 流程定义、按 `form.key` upsert 表单，重复导入不产生重复行。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/approval/packages/export-all` | `admin:flow:export` | 导出全部流程包（JSON 文件，可按 `?biz_type=` 过滤） |
| GET | `/approval/definitions/{code}/package` | `admin:flow:export` | 导出单个流程包 |
| POST | `/approval/packages/import` | `admin:flow:import` | 导入流程包（`?dry_run=true` 只校验不落库） |
| GET | `/oa/admin/forms/{id}/package` | `admin:flow:export` | 导出单个 OA 表单包（含绑定流程） |

导入返回：`{total, created, updated, formCreated, formUpdated, errors[], dryRun}`；**非法包不中断整体**，逐条记入 `errors`。

### 8. 模拟组织种子

| 企微概念 | 落位 | 键 |
| --- | --- | --- |
| 11 个部门（3 层） | `sys_dept` | `code = WC01…WC11` |
| 23 个标签 | `sys_role` | `code = wc_tag_<slug>`，`remark = "企业微信标签：<名>"` |
| 40 名人员 | `sys_user` + `sys_user_dept` + `hr_employee` | `username = mock001…mock040`、`name = 模拟员工NN`、密码 `Mock@123456`；首条任职 `is_primary=1` |
| 标签 → 成员 | `sys_user_role` | 每人按标签挂 `wc_tag_*` 角色 |
| 岗位职务（30） | `hr_position` | 按 title 去重生成 `WCP001…` |

> `sys_dept` 仍是全站唯一部门表，写入口仍只有 `POST/PUT /admin/depts` —— 本批次**只读种子**，不新增第二个写入口。
> 企微标签映射成的 `sys_role` **只做审批人来源**，不生成菜单权限。

### 9. 新增迁移与错误码

- 迁移（**手写**，`alembic/env.py` 现已统一导入全部业务模型）：
  - `nc2b3c4d5e6_wecom_flow_upgrade.py` —— `approval_definition.options` + `approval_node.field_permissions`；
  - `nd2b3c4d5e6_oa_form_scope.py` —— `oa_form.scope_json`。
- 错误码：**复用既有 `70003`（审批意见必填）**，签名缺失同样以 `70003` + 「审批意见需签名」返回；无新增错误码段。

### 10. 种子与菜单

- 菜单：`menu.sysData` 下新增 `menu.flowPackages` → `/admin/flowpackages`，componentKey `admin/FlowPackageList`，权限 `admin:flow:export`；按钮子菜单 `flow-package-import` 承载 `admin:flow:import`（**一码一菜单**）。
- 种子：`app/seeds/init_data.py::main()` 幂等调用 `wecom_org.import_org(db)` 与 `wecom_templates.import_templates(db)`。
- 产物：`backend/app/seeds/data/wecom_flow_packages.json`（39 个流程包，同 schema）——既是迁移产物，也是「批量导入导出」的现成样例。

## B11 知识与文档中心 + 全站回收站

> 覆盖「标准与方法库 / 体系文件 / 公司制度 / 设备操作说明 / 上墙看板 / 标志标识标牌」等企业文档共享场景；
> 同时给**全站所有删除动作**加一层统一回收体系（软删 → 回收站 → 保留期内禁止彻底删除）。

### 1. 数据模型（`app/modules/knowledge/models.py`，`kb_*` 前缀）

| 表 | 基类 | 说明 |
| --- | --- | --- |
| `kb_category` | `BaseModel` | **多级可定义**文档分类树（物化路径 `path = /1/3/7/`，`level` 层级） |
| `kb_space` | `BaseModel` | 空间：`personal` 个人空间 / `shared` 共享空间 |
| `kb_folder` | `BaseModel` | 空间下的文件夹（可挂分类，可单独对外共享） |
| `kb_document` | `BaseModel` | 文档主表（作者 `owner_id` / 编辑者 `editor_ids` / 当前版本 `current_version`） |
| `kb_version` | `BaseModel` | 版本历史（回滚 = 以历史版本内容生成新版本，历史不丢） |
| `kb_file` | `BaseModel` | 物理文件登记（`sha256` 去重校验） |
| `kb_permission` | `BaseModel` | 授权条目（`user`/`role`/`dept` × `read`/`edit`/`manage`，`is_external` 标外部人员） |
| `kb_share_link` | `BaseModel` | 外部分享链接（`token` / `perm=read|upload|edit` / `require_phone` / `expire_at`） |
| `kb_link_log` | `AppendOnlyModel` | 外部链接访问与上传留痕（**只追加**，不可删改） |
| `sys_recycle_bin` | `BaseModel` | **全站统一回收站登记表**（一张表管所有模块） |

### 2. 文档分类（多级可定义，树形浏览）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/categories` | `knowledge:category:list` **或** `knowledge:document:list` | 返回**分类树**（顶层节点 + `children`） |
| POST | `/knowledge/categories` | `knowledge:category:edit` | 新增分类（`parentId` 可空 = 顶级） |
| PUT | `/knowledge/categories/{cid}` | `knowledge:category:edit` | 改分类（含**改上级 → 重算 `level`/`path`**） |
| DELETE | `/knowledge/categories/{cid}` | `knowledge:category:edit` | 删除分类（**有子分类或被引用时拒绝** → 94008） |

- `level` 由父链推导（顶级 = 1），`path` 形如 `/12/34/`；改上级时**整棵子树的 `level`/`path` 一起重算**。
- **环路保护**：把分类挂到自己的子孙下 → 94008。
- 分类树同时作为「文档类型」的落地：`doc_type` = `document`（通用文档）/ `system`（体系文件）/ `board`（上墙看板）/ `sign`（标志标识标牌）/ `manual`（设备操作说明）/ `rule`（公司制度）/ `standard`（标准与方法库）。

### 3. 空间与文件夹

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/spaces` | `knowledge:space:list` **或** `knowledge:document:list` | 空间列表（**置顶优先**，附 `deptName` 供共享分组） |
| POST | `/knowledge/spaces` | `knowledge:space:edit` | 新建空间（可带 `pinned`） |
| PUT | `/knowledge/spaces/{sid}` | `knowledge:space:edit` | 改空间（含 `pinned`） |
| POST | `/knowledge/spaces/{sid}/pin` | `knowledge:space:edit` | **置顶 / 取消置顶**（微盘左栏「置顶」分组，`{"pinned": 1}`） |
| DELETE | `/knowledge/spaces/{sid}` | `knowledge:space:edit` | 删空间（进回收站） |
| GET | `/knowledge/folders` | `knowledge:document:list` | 文件夹列表（按 `spaceId`） |
| GET | `/knowledge/folders/tree` | `knowledge:document:list` | 文件夹**树** |
| POST | `/knowledge/folders` | `knowledge:document:create` | 新建文件夹（`spaceId` / `parentId` / `categoryId`） |
| PUT | `/knowledge/folders/{fid}` | `knowledge:document:edit` | 改文件夹 |
| DELETE | `/knowledge/folders/{fid}` | `knowledge:document:edit` | 删文件夹（进回收站） |

> 分类管理 / 空间管理 **B12 起不再作为独立导航入口**（能力并入文档中心页面），
> 但权限码与端点保留 —— `knowledge:category:list` / `:edit` / `knowledge:space:list` / `:edit`
> 改挂在「文档中心」菜单的**按钮子项**上（`knowledge-doc-category-*` / `knowledge-doc-space-*`）。

### 3.1 微盘式目录浏览（B12）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/browse` | `knowledge:document:list` | **一次返回「子文件夹 + 文档」**（微盘式目录浏览） |

查询参数：`spaceId` / `folderId` / `categoryId` / `q` / `page` / `size` / `sort`（`name`｜`updateTime`｜`size`）/ `order`（`asc`｜`desc`）。

```jsonc
{
  "code": 0,
  "data": {
    "space": { "id": 1, "name": "技术部共享空间", "pinned": 1, "deptName": "技术部" },
    "breadcrumb": [{ "id": 7, "name": "公司制度", "spaceId": 1 }],
    "stats": { "myDocCount": 12, "mySize": 1048576 },
    "folders": [
      {
        "id": 7, "name": "公司制度", "spaceId": 1, "docCount": 3,
        "externalAccess": true,     // 存在生效的外部分享链接
        "restricted": false          // 设置了成员权限
      }
    ],
    "documents": {
      "items": [{ "id": 20, "title": "…", "updaterName": "张三", "externalAccess": false, "restricted": true }],
      "total": 3, "page": 1, "size": 50
    }
  }
}
```

- **可见口径与文档列表完全一致**（共用 `service.visible_document_where`），不会出现「列表看不到、目录里看到」。
- 子文件夹**不分页**（目录层级浅），文档按页返回 —— 与微盘 / 网盘惯例一致。
- 文件夹可见性：所属空间可见 / 自身或祖先链有授权 / 其下存在可见文档（祖先链自动展开）。
- `externalAccess` / `restricted` 两个标记对应微盘的「外部可访问 / 限制成员权限」角标。

### 4. 文档：上传 / 批量上传 / 预览 / 下载 / 版本

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/documents` | `knowledge:document:list` | 列表（`q`/`spaceId`/`folderId`/`categoryId`/`docType`/`sort`） |
| GET | `/knowledge/documents/{did}` | `knowledge:document:list` | 详情（含当前用户的 `perm` 档位） |
| POST | `/knowledge/documents` | `knowledge:document:create` | **单个上传**（multipart） |
| POST | `/knowledge/documents/batch` | `knowledge:document:create` | **批量上传**（multipart 多文件） |
| PUT | `/knowledge/documents/{did}` | `knowledge:document:edit` | 改元信息 / 状态（`draft`/`published`/`archived`） |
| DELETE | `/knowledge/documents/{did}` | `knowledge:document:delete` | 删除（**进回收站**，文件不立即删盘） |
| GET | `/knowledge/documents/{did}/versions` | `knowledge:document:list` | 版本历史（倒序） |
| POST | `/knowledge/documents/{did}/versions` | `knowledge:document:edit` | 上传新版本 |
| POST | `/knowledge/documents/{did}/rollback/{vid}` | `knowledge:document:edit` | **回滚**到某历史版本（生成新版本号，历史保留） |
| GET | `/knowledge/documents/{did}/preview` | `knowledge:preview` | **在线预览**（服务端抽文本） |
| GET | `/knowledge/documents/{did}/raw` | `knowledge:preview` | 内联原文件（浏览器内嵌预览） |
| GET | `/knowledge/documents/{did}/download` | `knowledge:download` | 附件下载 |

> **表单字段用 snake_case**（本仓惯例，multipart 不用 camelCase）：
> `title` / `space_id` / `folder_id` / `category_id` / `doc_type` / `comment`；
> 查询参数仍走 camelCase 别名（`spaceId` / `folderId` / `categoryId` / `docType`）。

**格式与大小限制（在系统管理区单独设置）**：

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/settings` | `knowledge:setting:list` | 读当前生效配置（`allowedExt` / `maxMb` / `previewMaxChars`） |
| PUT | `/knowledge/settings` | `knowledge:setting:edit` | 改配置（写 `sys_config`：`knowledge.allowed_ext` / `knowledge.max_mb` / `knowledge.preview_max_chars`） |

- `allowedExt` 传**空数组 = 清空配置 → 回落系统默认格式**（不传该键 = 保持不变）。
- 违反格式 → **94003**；超出大小 → **94004**。
- 批量上传**不因单个失败而整体回滚**：返回 `{total, success, items:[{ok, name, error}]}`，失败项带原因。
- 默认允许格式：办公文档族（`pdf doc docx xls xlsx ppt pptx txt csv md zip` 等），可用 `PUT /knowledge/settings` 收窄或放宽。

**在线预览实现**：服务端按扩展名抽文本 —— `txt/md/csv` 直接读文本；`docx` 用 `python-docx`；`xlsx` 用 `openpyxl`；`pdf` 用 `pypdf`。抽出的文本按 `previewMaxChars` 截断（默认 20000）。**前端不引入新的 npm 依赖**。

### 5. 文档权限（作者 / 编辑者 / 内部外部 / 只读可编辑）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/documents/{did}/permissions` | `knowledge:document:share` | 授权列表 |
| PUT | `/knowledge/documents/{did}/permissions` | `knowledge:document:share` | **整体覆盖**授权列表 |
| DELETE | `/knowledge/permissions/{pid}` | `knowledge:document:share` | 撤销一条授权 |

授权条目：`{subjectType: user|role|dept, subjectId, subjectName, perm: read|edit|manage, isExternal: 0|1, expireAt?}`。

- 档位数值：`read(1) < edit(2) < manage(3)`。
- 作者与空间拥有者天然 `manage`；`editor_ids` 里的编辑者天然 `edit`。
- **无任何授权的普通用户看不到该文档**（列表过滤 + 详情 94002）；超级管理员 `role_code="super"` 旁路。
- 授权可带 `expireAt`（到期自动失效）。

### 6. 外部分享链接（内部/外部 × 只读/可编辑 × 手机验证码）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/knowledge/links` | `knowledge:link:list` | 分享链接列表（含 `token` / `status` / 计数） |
| POST | `/knowledge/links` | `knowledge:link:create` | 生成链接（`resourceType=folder|document` / `perm=read|upload|edit` / `requirePhone` / `expireDays` / `maxUpload`） |
| DELETE | `/knowledge/links/{lid}` | `knowledge:link:delete` | **关闭**链接（`status=closed`，链接立即失效） |

**公开端点（无需登录）**：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/knowledge/public/links/{token}` | 链接信息（`status`/`perm`/`requirePhone`/标题） |
| POST | `/knowledge/public/links/{token}/code` | 发短信验证码（`{phone}`） |
| POST | `/knowledge/public/links/{token}/verify` | 校验验证码 → 返回**访问令牌** `access` |
| GET | `/knowledge/public/links/{token}/documents?access=` | 浏览该链接下的文件清单 |
| GET | `/knowledge/public/links/{token}/raw/{did}?access=` | 下载 / 预览文件 |
| POST | `/knowledge/public/links/{token}/upload?access=` | **外部人员上传**文件到该文件夹 |

- 验证流程：手机号 → 短信验证码 → `access` 令牌（Redis，**2 小时**过期）。
- `access` 令牌通过**查询参数**传递（公开端点无 Authorization 头）。
- 未验证即访问 → **94007**；验证码错误/失效 → **94009**；链接过期或已关闭 → **94006**。
- 只读链接调用上传 → **94002**。
- 每次外部访问 / 上传都写 `kb_link_log`（只追加留痕）。
- 前端公开页：`/knowledge/share/:token`（**免登录公开路由**，`guards.ts::PUBLIC_PREFIX_PATHS`），页内完成验证 → 浏览 / 上传。

### 7. 全站统一回收站

**核心设计**：业务表**仍用 `deleted` 标记逻辑删除**，**不新增列**（116 张 `BaseModel` 表 + `AppendOnlyModel` 表没有 `deleted`）；删除人 / 删除时间 / 保留期到期时间统一记在登记表 `sys_recycle_bin`。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/recycle` | `admin:recycle:list` | 回收站列表（按 `module` / `q` / `status` 过滤） |
| GET | `/admin/recycle/modules` | `admin:recycle:list` | 按模块统计（`module` / `count`） |
| GET | `/admin/recycle/settings` | `admin:recycle:list` | 读保留期（默认 **180 天**） |
| PUT | `/admin/recycle/settings` | `admin:recycle:setting` | 改保留期（`{"retentionDays": 180}`） |
| POST | `/admin/recycle/{rid}/restore` | `admin:recycle:restore` | **恢复**（含级联子行、含改名让位还原） |
| POST | `/admin/recycle/{rid}/purge` | `admin:recycle:purge` | **彻底删除**（保留期内一律拒绝 → 30006） |

- 保留期存 `sys_config` 的 `recycle.retention_days`（默认 180），到期日 = 删除时间 + 保留期。
- **判定软删一律用 `deleted != 0`** —— 全仓有 **3 处**历史写法把 `deleted` 赋成自身 id（工时填报 / OA 表单 / 报价模板），因为那些表唯一键含 `deleted`，写 1 会撞键。
- **恢复是通用的**：按登记表里的表名 + 主键把 `deleted` 置回 0，并回填 `restore_fields`（用于「改名让位」的场景，如用户/角色/字典项改名成 `#del{id}`）。
- **级联软删的子行**（排程方案 → 排程行、项目 → 项目任务）一并登记、恢复时一起回滚。
- 保留期内 `purge` → **30006**（响应文案带剩余天数与到期日）；条目不存在 → **30007**；恢复失败 → **30008**；条目不在回收站 → **30009**。

**已知边界（诚实标注，不假装闭环）**：

1. 「整体替换」语义下的子行是物理删除（`db.delete` / `delete-orphan`），恢复父记录时这些子行**不会**回来（任务条目 / 样品、BOM 子件行、流程定义节点）。
2. 磁盘文件（合同附件、合作方附件、头像等）在软删时会被立即 `unlink`，恢复后拿不回文件；**知识库域的文件不做即时 unlink**（由 `kb_file` 登记，到期清理）。
3. `kb_link_log` 是只追加的合规留痕表 → 登记进 `RETAINED_AUDIT_TABLES`（**不进「一键清空」清单**）。

### 8. 权限码与菜单

| 权限码 | 菜单 | 路径 / componentKey |
| --- | --- | --- |
| `knowledge:document:list` / `:create` / `:edit` / `:delete` / `:share` / `:preview` / `:download` | `menu.knowledgeDocuments` | `/knowledge/documents` → `knowledge/DocumentCenter` |
| `knowledge:category:list` / `:edit` | `menu.knowledgeDocuments` 的**按钮子项** | B12 起并入文档中心页面，不再是独立菜单 |
| `knowledge:space:list` / `:edit` | `menu.knowledgeDocuments` 的**按钮子项** | B12 起并入文档中心页面，不再是独立菜单 |
| `knowledge:link:list` / `:create` / `:delete` | `menu.knowledgeLinks` | `/knowledge/links` → `knowledge/ShareLinkList` |
| `knowledge:setting:list` / `:edit` | `menu.knowledgeSettings` | `/knowledge/settings` → `admin/KnowledgeSettings`（系统管理区） |
| `admin:recycle:list` / `:restore` / `:purge` / `:setting` | `menu.recycle` | `/admin/recycle` → `admin/RecycleBinList`（系统管理区） |

- 「知识与文档」目录组（`menu.knowledgeDocs`）挂在**经营与协同**分区下（与客户自助 / 在线委托同区），保持导航仍为 10 个顶层分区。
- 「知识中心设置」与「回收站」挂在**系统管理**分区（分别属「系统与审计」/「系统与审计」分组）。
- **B12 菜单下线**：分类管理 / 空间管理不再是独立导航入口。种子 `init_data.py::REMOVED_MENUS`
  登记了这两个菜单，运行种子时把它们**逻辑删除**（`deleted=1` / `visible=0`），
  并把角色授权**物理删除后改挂**到承载同一权限码的新按钮上 ——
  `sys_role_menu` 不按 `deleted` 过滤（见 `auth/models.py::User.perm_codes`），软删不会真正收回权限。

### 9. 新增错误码

| 错误码 | 常量 | 含义 |
| --- | --- | --- |
| 94001 | `KNOWLEDGE_NOT_FOUND` | 文档 / 目录不存在 |
| 94002 | `KNOWLEDGE_PERMISSION_DENIED` | 没有该文档的操作权限 |
| 94003 | `KNOWLEDGE_FILE_TYPE_UNSUPPORTED` | 不支持该文件格式 |
| 94004 | `KNOWLEDGE_FILE_TOO_LARGE` | 文件超过允许的大小上限 |
| 94005 | `KNOWLEDGE_INVALID_STATE` | 当前文档状态不允许该操作 |
| 94006 | `KNOWLEDGE_LINK_EXPIRED` | 分享链接已过期或已被关闭 |
| 94007 | `KNOWLEDGE_LINK_VERIFY_REQUIRED` | 请先完成手机号验证 |
| 94008 | `KNOWLEDGE_CATEGORY_INVALID` | 文档分类非法（存在子分类或被引用） |
| 94009 | `KNOWLEDGE_LINK_CODE_INVALID` | 验证码错误或已失效 |
| 30006 | `RECYCLE_RETENTION_ACTIVE` | 该记录处于保留期内，暂不能彻底删除 |
| 30007 | `RECYCLE_ENTRY_NOT_FOUND` | 回收站记录不存在 |
| 30008 | `RECYCLE_RESTORE_FAILED` | 恢复失败，记录已被物理删除或数据表已变更 |
| 30009 | `RECYCLE_NOT_RECYLED` | 该记录不在回收站中 |

（后端 `app/core/response.py` 与前端 `src/api/types.ts` **双侧登记**。）

### 10. 新增迁移

- `ne2b3c4d5e6_knowledge_recycle.py`（**手写**，`alembic/env.py` 现已导入 knowledge / recycle 模型）：
  建 `kb_category` / `kb_space` / `kb_folder` / `kb_file` / `kb_document` / `kb_version` / `kb_permission` / `kb_share_link` / `kb_link_log` / `sys_recycle_bin`。
- `sys_recycle_bin` **已登记进 `maintenance/service.py::_PURGE_TABLES`**（清空时连同编号序列一起清）；`kb_link_log` 登记进 `RETAINED_AUDIT_TABLES`（保留，不清）。
- `nf2b3c4d5e6_kb_space_pin.py`（**手写**）：`kb_space` 加 `pinned` 列（微盘左栏「置顶」分组）+ 索引。

## 变更日志（Keep a Changelog + 语义化版本）

**单一数据源 = 仓库根目录 `CHANGELOG.md`**（代码拥有、随版本走；镜像内由 `deploy/backend.Dockerfile` 的 `COPY CHANGELOG.md` 提供）。后端只解析不改写。

### 端点

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/changelog` | 仅登录 | 返回当前版本号与全部版本条目 |

```jsonc
{
  "code": 0,
  "data": {
    "currentVersion": "0.7.0",       // 应用版本号（Settings.app_version）
    "latestVersion": "0.7.0",        // CHANGELOG.md 顶部版本
    "latestDate": "2026-11-23",
    "releases": [
      {
        "version": "0.7.0",
        "date": "2026-11-23",
        "sections": [
          {
            "type": "added",         // added/changed/deprecated/removed/fixed/security
            "items": [{ "text": "变更说明", "children": ["缩进子条目"] }]
          }
        ]
      }
    ]
  }
}
```

### Markdown 格式

```markdown
## [0.7.0] - 2026-11-23

### Added
- 变更说明
  - 缩进子条目
### Fixed
- 修复说明
```

- 解析器：`app/modules/admin/changelog.py::parse_changelog`（按 mtime 缓存，改文件即时生效）。
- 定位顺序：`CHANGELOG_PATH` 环境变量 → 仓库根 → 工作目录 → `/app/CHANGELOG.md`。
- 分类名未登记时原样透传（前端回退显示原名）。

### 版本号一致性（CI 校验）

`CHANGELOG.md` 顶部版本 == `Settings.app_version` == `frontend/package.json` == `backend/pyproject.toml`（含 `uv.lock`），版本号严格递减 —— 由 `tests/test_changelog.py` 断言。

### 菜单

- `menu.changelog` → `/admin/changelog`，componentKey `admin/ChangelogList`，权限 `admin:changelog:list`，挂在「系统管理 → 系统与审计」分组下。

## 前端组件键（componentKey → 懒加载组件）
```
workbench/Dashboard  crm/CustomerList  contract/ContractList  task/TaskList
finance/SettlementList  finance/InvoiceList  finance/PaymentList
procurement/PurchaseRequestList  procurement/PurchaseContractList  procurement/StockOrderList
procurement/TenderList
report/ReportList
hr/TimesheetFill  hr/TimesheetStats  hr/AuthorizationList
hr/OrgStructureList  hr/PositionList  hr/StaffList  hr/PersonnelAffairsList
sales/QuotationList  sales/QuoteTemplateList
approval/TodoList
admin/UserList  admin/RoleList  admin/MenuList  admin/DictList
admin/NumberRuleList  admin/AuditLogList  admin/DeptList  admin/FlowDefList
admin/AiUsage  admin/AiSettings  admin/AutomationSettings  admin/ChangelogList
admin/RecycleBinList  admin/KnowledgeSettings
asset/PurchaseOrderList  asset/ReceiptList  asset/WarehouseList  asset/InventoryItemList
asset/StockLedgerList  asset/StockCountList  asset/PrototypeList  asset/PrototypeLoanList
asset/FixedAssetList  asset/DisposalList  asset/ToolList
asset/MaterialList  asset/BomList
project/ProjectList  production/ScheduleBoard
knowledge/DocumentCenter  knowledge/ShareLinkList
knowledge/ShareAccess
```

## 字典（sys_dict）
`customer_type / customer_grade / contract_type / task_type / biz_block / pay_cycle / delivery_way / pay_type / oa_category / purchase_method / supply_category / warehouse / tender_method / partner_attachment_category / stock_category / stock_reason / prototype_kind / asset_category / depreciation_method / disposal_type`
读取：`GET /admin/dict/items?type={code}`（仅 enabled，按 sort 排序）

## 种子账号
| 用户名 | 密码 | 角色 |
|---|---|---|
| admin | Admin@123456 | 超级管理员 |
| manager1 | Test@123456 | 部门负责人（审批人演示） |
| leader1 | Test@123456 | 分管领导（审批人演示） |


## B8 安全巡检管理（巡检计划 → 巡检记录 → 隐患整改闭环）

后端 `app/modules/safety/`（`models.py` / `schemas.py` / `service.py` / `router.py`），路由前缀 `/api/v1/safety`，
表前缀 `saf_`；前端 `src/modules/safety/pages/InspectionList.vue`（componentKey `safety/InspectionList`）。

### 1. 数据模型

| 表 | 说明 |
|---|---|
| `saf_inspection_plan` | 巡检计划：编号 / 名称 / 类型（daily·weekly·monthly·special）/ 区域 / 巡检项清单（JSON 文本）/ 周期天数 / 下次巡检日期 / 负责人 / 部门 / 状态（active·paused·finished） |
| `saf_inspection` | 巡检记录：记录编号 / 关联计划 / 区域 / 巡检日期 / 巡检人 / 结果（normal·abnormal）/ 异常项数 / 逐项结果（JSON 文本）/ 状态（draft·submitted·closed） / 小结 |
| `saf_hazard` | 隐患：隐患编号 / 来源巡检 / 来源（inspection·manual）/ 描述 / 等级（low·medium·high·critical）/ 状态（open·rectifying·verified·closed）/ 责任人 / 整改期限 / 发现时间 / 整改措施 / 整改人 / 验证结论 / 验证人 |

三张表都继承 `BaseModel`（带 `deleted` 逻辑删除），删除动作走 `app/common/recycle.py::soft_delete`（全站回收站）。

### 2. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/safety/plans` | `safety:inspection:list` | 列表：`q`（编号·名称·区域）、`filters[plan_type]`、`filters[status]`、`range[next_date]`、`sort` |
| GET | `/safety/plans/counts` | `safety:inspection:list` | 计数：`all` / `active` / `paused` / `finished` |
| GET | `/safety/plans/{id}` | `safety:inspection:list` | 详情 |
| POST | `/safety/plans` | `safety:inspection:create` | 新建（编号留空自动生成） |
| PUT | `/safety/plans/{id}` | `safety:inspection:edit` | 修改 |
| DELETE | `/safety/plans/{id}` | `safety:inspection:delete` | 软删（进回收站） |
| GET | `/safety/inspections` | `safety:inspection:list` | 列表：`q`（编号·区域·巡检人）、`filters[result]`、`filters[plan_id]`、`filters[status]`、`range[inspect_date]` |
| GET | `/safety/inspections/counts` | `safety:inspection:list` | 计数：`all` / `draft` / `submitted` / `closed` |
| GET | `/safety/inspections/{id}` | `safety:inspection:list` | 详情（含关联隐患 `hazards`） |
| POST | `/safety/inspections` | `safety:inspection:create` | 登记（默认草稿） |
| PUT | `/safety/inspections/{id}` | `safety:inspection:edit` | 修改（仅草稿） |
| DELETE | `/safety/inspections/{id}` | `safety:inspection:delete` | 软删（仅草稿） |
| POST | `/safety/inspections/{id}/submit` | `safety:inspection:submit` | 提交：**按异常项自动生成隐患**，返回 `{record, hazards:[id]}` |
| POST | `/safety/inspections/{id}/close` | `safety:inspection:submit` | 闭环：关联隐患必须全部关闭 |
| GET | `/safety/hazards` | `safety:inspection:list` | 列表：`q`（编号·描述·责任人）、`filters[level]`、`filters[source]`、`filters[status]`、`range[deadline]`、`range[found_at]` |
| GET | `/safety/hazards/counts` | `safety:inspection:list` | 计数：`all` / `open` / `rectifying` / `verified` / `closed` / `overdue` |
| GET | `/safety/hazards/{id}` | `safety:inspection:list` | 详情 |
| POST | `/safety/hazards` | `safety:hazard:create` | 上报隐患（手工） |
| PUT | `/safety/hazards/{id}` | `safety:hazard:create` | 修改（已关闭不可改） |
| POST | `/safety/hazards/{id}/rectify` | `safety:hazard:rectify` | 整改：`{measure}` **必填**；`open → rectifying`，其余 → `verified` |
| POST | `/safety/hazards/{id}/verify` | `safety:hazard:verify` | 验证：`{verifyResult, pass}`；通过 → `closed`，不通过 → `rectifying` |
| GET | `/safety/board` | `safety:inspection:list` | 看板：等级 / 状态 / 区域分布、逾期 Top、近 30 天完成率、近 6 个月隐患趋势 |

入参统一 camelCase（`CamelModel`）：巡检记录逐项结果字段为 `itemsJson`（= `items_json`），
计划巡检项清单为 `checkItems`（字符串数组或 JSON 文本均可）。

### 3. 状态机

```
巡检记录：draft ──submit──> submitted ──close（关联隐患全关闭）──> closed
隐患：    open ──rectify──> rectifying ──rectify──> verified ──verify(pass)──> closed
                                              └──verify(不通过)──> rectifying
```

### 4. 编号规则

`sys_number_rule` 新增三条（由 `app/seeds/init_data.py::NUMBER_RULES` 登记，规则缺失时后端按
「前缀 + YYYYMMDD + 4 位流水」兜底）：`safety_plan`（`JH`）、`safety_inspection`（`XJ`）、
`safety_hazard`（`YH`）。**软删的单据编号不允许复用**（避免回收站恢复时撞唯一键）。

### 5. 新增错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 98020 | `SAFETY_NOT_FOUND` | 安全巡检单据不存在 |
| 98021 | `SAFETY_INVALID_STATE` | 当前安全巡检单据状态不允许该操作 |

### 6. 迁移

`backend/alembic/versions/nh2b3c4d5e6_safety_inspection.py`（`down_revision = ng2b3c4d5e6`，手写；
`alembic/env.py` 现已导入 safety 域 models）。降级顺序：
`saf_hazard` → `saf_inspection` → `saf_inspection_plan`。

## B7 营收分析看板（CSV 第 3 项）

后端 `app/modules/finance/revenue_router.py`（独立 router，变量名 `revenue_router`，
在 `main.py` 以 `app.include_router(revenue_router, prefix="/api/v1")` 挂载，与 `sales/router.py`
同前缀 `/sales`）；前端 `src/modules/sales/pages/RevenueBoard.vue`
（componentKey `sales/RevenueBoard`，菜单 `menu.revenue`，权限 `sales:revenue:view`）。

> **0.29.0 指标服务下沉**：取数 / 状态白名单 / 归期规则 / 三口径汇总全部在
> `app/modules/finance/metrics.py`（router 只做参数解析、鉴权、导出与审计，不再自己读
> finance / contract / task 表）。**URL、权限码与出参不变**。状态白名单
> （`SIGNED_CONTRACT_STATUSES` / `EFFECTIVE_SETTLEMENT_STATUSES` /
> `CONFIRMED_SETTLEMENT_STATUSES` / `CONFIRMED_PAYMENT_STATUSES`）与归期列常量
> （`CONTRACT_PERIOD_COLS` = `start_date` + `create_time`、`SETTLEMENT_PERIOD_COLS` = `create_time`、
> `PAYMENT_PERIOD_COLS` = `paid_at`）供合同 / 结算 / 回款列表的 `range[...]` 过滤与
> 「已确认回款」判定复用。

**本看板不建表**，全部金额从既有业务表实时汇总：`ctr_contract` / `fin_settlement` / `fin_payment` /
`task_task` / `sys_dict_item`（`biz_block` 字典）。

### 1. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/sales/revenue/board` | `sales:revenue:view` | 看板：按期间 / 业务线 / 客户 / 合同 / 月度四维汇总 |
| GET | `/sales/revenue/caliber` | `sales:revenue:view` | 口径说明文本（`{caliber, caliberEn}`，与 board 的 caliber 一致） |
| GET | `/sales/revenue/export` | `sales:revenue:view` | 导出「按客户」明细 xlsx（写审计 `module=sales` / `action=revenue_export`） |

**查询参数**（全部可选，缺省 = 最近 12 个自然月）：

| 参数 | 类型 | 说明 |
|---|---|---|
| `from` | `YYYY-MM-DD` | 起始日期（含） |
| `to` | `YYYY-MM-DD` | 截止日期（含） |
| `biz_block` | string | 业务线（字典 `biz_block` 的 value），作用在三条流上 |
| `customer_id` | int | 客户 `crm_customer.id`，作用在三条流上 |

### 2. 统计口径（**三口径不可相加**）

> 合同额 ≠ 收入确认口径。本看板按**签订 / 结算 / 收款**三种归期口径分别统计。

| 口径 | 数据来源 | 计入条件 | 归期列 |
|---|---|---|---|
| **合同额** | `ctr_contract.amount` | `status = 'approved'`（已审批通过 = 已签订）；排除 `deleted != 0`、`draft` / `approving` / `rejected` / `voided` | `coalesce(start_date, date(create_time))` —— 合同表**没有** `sign_date` 列，取合同起始日，为空回落合同建立日 |
| **结算额** | `fin_settlement.amount` | `status ∈ {pending, invoicing, invoiced, paid}` **且**（`confirm_status = 'confirmed'` 或 `status ∈ {invoicing, invoiced, paid}`）；排除 `deleted != 0`、`approving`（审批中）、`rejected`（驳回）、客户未确认 / 有异议的 pending 单 | `date(create_time)` —— 结算单**没有**日期列，取结算单建立日 |
| **回款额** | `fin_payment.amount` | `status = 'confirmed'`（已复核确认到账）；排除 `deleted != 0`、`draft`（待复核）、`approving`（复核中）、`rejected`（驳回） | `paid_at`（到账日期） |

派生指标：`已签未结算 = 合同额 − 结算额`、`已结算未回款 = 结算额 − 回款额`、
`结算率 % = 结算额 / 合同额`、`回款率 % = 回款额 / 结算额`（分母为 0 时返回 0）。
**无对应数据时返回 0 与空数组，不报错。**

### 3. 业务线（`biz_block`）归类

`biz_block` **只存在于 `task_task.biz_block`**，合同表与结算单都没有该列。归类规则
（统一适用三条流，保证同一笔业务在三个口径里落到同一个桶）：

- 合同：取其关联任务（`task_task.contract_id`）的 `biz_block` 去重集合；恰好 1 个 → 该业务线；
  多个 → `multi`（混合）；0 个 → 回落其结算单所挂任务的 `biz_block`；仍无 → `unknown`（未分类）。
- 结算单：先看其合同（按上面的合同归类），无合同时看其任务（`settlement.task_id`）。
- 回款单：沿其结算单归类。

字典 `biz_block` 的**真实取值**（`app/seeds/init_data.py::DICTS`，不臆造）：

| value | 中文标签 | 英文标签 |
|---|---|---|
| `consulting_dept` | 工程咨询部 | Consulting Dept |
| `model_center` | 模型加工中心 | Model Center |
| `windtunnel_dept` | 风洞试验部 | Wind Tunnel Dept |
| `cfd` | CFD仿真中心 | CFD Simulation Center |

### 4. 响应结构

`GET /sales/revenue/board` 返回：

```jsonc
{
  "range":   { "from": "2026-01-01", "to": "2026-11-26" },
  "summary": { "contractAmount": 0, "settledAmount": 0, "receivedAmount": 0,
               "unsettledAmount": 0, "unreceivedAmount": 0,
               "contractCount": 0, "customerCount": 0, "avgContractAmount": 0,
               "receivableRate": 0, "collectionRate": 0 },
  "byBizBlock":  [ { "bizBlock": "cfd", "bizBlockText": "CFD仿真中心", "bizBlockTextEn": "...",
                     "contractAmount": 0, "settledAmount": 0, "receivedAmount": 0,
                     "contractCount": 0, "customerCount": 0,
                     "collectionRate": 0, "receivableRate": 0 } ],
  "byCustomer":  [ { "customerId": 1, "customerName": "…",
                     "contractAmount": 0, "settledAmount": 0, "receivedAmount": 0,
                     "unsettledAmount": 0, "unreceivedAmount": 0, "contractCount": 0,
                     "bizBlocks": ["CFD仿真中心"], "bizBlockCodes": ["cfd"],
                     "collectionRate": 0, "receivableRate": 0 } ],
  "byMonth":     [ { "month": "2026-01", "contractAmount": 0, "settledAmount": 0,
                     "receivedAmount": 0, "contractCount": 0,
                     "collectionRate": 0, "receivableRate": 0 } ],
  "byContract":  [ { "contractId": 1, "contractNo": "…", "contractName": "…",
                     "customerId": 1, "customerName": "…",
                     "bizBlock": "cfd", "bizBlockText": "…", "bizBlockTextEn": "…",
                     "amount": 0, "contractAmount": 0, "settledAmount": 0, "receivedAmount": 0,
                     "signDate": "2026-01-01",
                     "collectionRate": 0, "receivableRate": 0 } ],
  "caliber":    { "contractAmount": "…", "settledAmount": "…", "receivedAmount": "…" },
  "caliberEn":  { "contractAmount": "…", "settledAmount": "…", "receivedAmount": "…" }
}
```

`caliber`（中）/ `caliberEn`（英）是**服务端下发的口径说明文案**，前端按 locale 展示，
不把口径写死在前端。

### 5. 前端 DTO（`frontend/src/api/sales.ts`，待合并到 `api/types.ts`）

`RevenueQuery`、`RevenueRange`、`RevenueSummary`、`RevenueBizBlock`、`RevenueCustomer`、
`RevenueMonth`、`RevenueContract`、`RevenueCaliber`、`RevenueBoard`；
API 函数 `getRevenueBoard(params)` / `getRevenueCaliber()` / `exportRevenue(params)`。

### 6. 错误码

| 码 | 名称 | 文案 | 用途 |
|---|---|---|---|
| 64005 | `SALES_REVENUE_INVALID_STATE` | 当前营收统计口径不允许该操作 | 非法日期 / 起始日期晚于截止日期 |

（`64005` 已在 `app/core/response.py` 与 `frontend/src/api/types.ts` 登记，**无需新增**。）


## B6 设备台账 / 能耗采集 / 设备预警（CSV 67-69）

后端 `app/modules/asset/equipment_models.py` + `equipment_schemas.py` + `equipment_router.py`
（**asset 域的第三个 router**，与 `asset/router.py` / `finance_router.py` / `bom_router.py` 同前缀 `/asset`，
在 `main.py` 以 `app.include_router(equipment_router, prefix="/api/v1")` 挂载）；
前端 `src/modules/asset/pages/EquipmentList.vue`（componentKey `asset/EquipmentList`，菜单 `menu.equipment`）。

### 1. 数据模型（`ast_` 前缀，均继承 `BaseModel`，删除走 `app/common/recycle.py::soft_delete`）

| 表 | 说明 |
|---|---|
| `ast_equipment` | 设备台账：编号（唯一）/ 名称 / 类别（wind_tunnel·cfd·machining·test·other）/ 型号 / 规格 / 车间 / 安装位置 / 供应商（`crm_customer.id` + 名冗余）/ 购置日期 / 投产日期 / 原值 / 状态（idle·running·maintenance·fault·scrapped）/ 责任人 / 使用部门（`sys_dept`）/ 保养周期（天）/ 上次保养 / 下次保养 / 累计运行工时 |
| `ast_equipment_metric` | 能耗与运行数据：设备 / 统计日 / 班次（day·night）/ 运行工时 / 停机工时 / 能耗 / 产量 / 来源（manual·schedule） |
| `ast_equipment_alert` | 设备预警：预警编号 / 设备 / 规则类型（maintain_overdue·energy_abnormal·low_utilization·fault·status_abnormal）/ 级别（info·warning·critical）/ 标题 / 内容 / 状态（open·processing·closed）/ 触发时间 / 处理人 / 处理时间 / 处理结果 |

**不新建组织 / 公司 / 权限表**：部门取 `sys_dept`，供应公司取 `crm_customer`，权限走 `sys_menu`。

### 2. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/asset/equipments` | `asset:equipment:list` | 列表：`q`（编号·名称·型号·规格）、`filters[status]` / `[category]` / `[workshop]` / `[dept_id]` / `[vendor_id]`、`range[purchase_date]` / `[commission_date]` / `[next_maintain_date]`、`sort` |
| GET | `/asset/equipments/counts` | `asset:equipment:list` | 计数：`all` / `idle` / `running` / `maintenance` / `fault` / `scrapped` |
| GET | `/asset/equipments/{id}` | `asset:equipment:list` | 详情 |
| POST | `/asset/equipments` | `asset:equipment:create` | 新建（编号留空自动生成） |
| PUT | `/asset/equipments/{id}` | `asset:equipment:edit` | 修改 |
| DELETE | `/asset/equipments/{id}` | `asset:equipment:delete` | 软删（进回收站） |
| GET | `/asset/equipment-metrics` | `asset:equipment:list` | 列表：`q`、`filters[equipment_id]` / `[shift]` / `[source]`、`range[stat_date]`、`sort`（默认 `stat_date` 倒序） |
| POST | `/asset/equipment-metrics` | `asset:equipment:metric:create` | 采集一条能耗 / 运行数据 |
| GET | `/asset/equipment-alerts` | `asset:equipment:list` | 列表：`q`（编号·设备·标题）、`filters[equipment_id]` / `[rule_type]` / `[level]` / `[status]`、`range[triggered_at]` |
| GET | `/asset/equipment-alerts/counts` | `asset:equipment:list` | 计数：`all` / `open` / `processing` / `closed` |
| POST | `/asset/equipment-alerts` | `asset:equipment:alert:create` | 手工登记预警 |
| POST | `/asset/equipment-alerts/{id}/handle` | `asset:equipment:alert:handle` | 处理：`{status: processing\|closed, handleResult}`；已关闭不可重复处理 → `97011` |
| POST | `/asset/equipment-alerts/scan` | `asset:equipment:alert:create` | 规则扫描生成预警，**幂等**（同设备同规则已有未关闭预警则跳过） |
| GET | `/asset/equipment-board` | `asset:equipment:list` | 看板：状态分布 / 类别分布 / 能耗趋势 / Top5 能耗设备 / 预警级别分布 / 保养逾期数 |

> **`/counts` 必须注册在 `/{id}` 之前**（FastAPI 按声明顺序匹配，先声明 `/{id}` 会把 `counts` 当 id 解析 → 422）。

### 3. 预警扫描规则（`POST /asset/equipment-alerts/scan`）

| 规则 | 触发条件 | 级别 |
|---|---|---|
| `maintain_overdue` 保养逾期 | `next_maintain_date < 今天` | warning |
| `energy_abnormal` 能耗异常 | 近 30 天日均能耗 × 1.5 < 当日能耗（且有效样本 ≥ 3 天） | warning |
| `low_utilization` 利用率偏低 | 近 30 天实际工时 < 8h/天 × 30 天 × 30%（= 72h） | info |
| `fault` 设备故障 | 设备状态 = `fault` | critical |
| `status_abnormal` 状态异常 | 状态 = `maintenance` 超过保养周期 / 投产日期为空等异常组合 | info |

扫描**跳过已报废设备**（`scrapped`）。

### 4. 错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 97010 | `ASSET_EQUIPMENT_NOT_FOUND` | 设备台账不存在 |
| 97011 | `ASSET_EQUIPMENT_ALERT_INVALID_STATE` | 当前设备预警状态不允许该操作 |

### 5. 迁移与清单

- 迁移 `backend/alembic/versions/ng2b3c4d5e6_equipment_ledger.py`（`down_revision = nf2b3c4d5e6`，手写；
  `alembic/env.py` 现已导入 asset 域的新模型文件）。
- 三张表已登记进 `app/modules/maintenance/service.py::_PURGE_TABLES`（子表在前：
  `EquipmentAlert` → `EquipmentMetric` → `Equipment`）。
- 编号规则 `equipment_alert`（前缀 `YJ`），由 `app/seeds/init_data.py::NUMBER_RULES` 登记。

## B7 产能利用率看板（CSV 第 4 项）

后端 `app/modules/production/capacity_router.py`（独立 router，变量名 `capacity_router`，
在 `main.py` 以 `app.include_router(capacity_router, prefix="/api/v1")` 挂载，与 `production/router.py`
同前缀 `/production`）；前端 `src/modules/production/pages/CapacityBoard.vue`
（componentKey `production/CapacityBoard`，菜单 `menu.capacity`，权限 `production:capacity:list`）。

**本看板不建表**，全部由 `prd_schedule`（生产排程明细）+ `ast_equipment`（设备台账）实时汇总。

### 1. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/production/capacity/board` | `production:capacity:list` | 总览：汇总 + 分类 / 车间 / 趋势 / 设备明细 / 冲突清单 |
| GET | `/production/capacity/equipment/{equipmentId}` | `production:capacity:list` | 单设备下钻：设备指标 + 期间排程明细 + 每日利用率曲线 |

**查询参数**（全部可选）：`from`（`YYYY-MM-DD`，默认最近 30 天）、`to`（默认今天）、
`workshop`（车间过滤）、`category`（设备分类过滤）。

### 2. 利用率口径

1. **占用工时** = `prd_schedule` 中 `resource_type='equipment'` 且 `status ∈ {scheduled, published, confirmed, done}`
   的 `duration_hours` 求和（缺失时按 `plan_end - plan_start` 推算）。
   `status='conflict'` 的行**单独计入冲突数、不占用工时**；`cancelled` 不计入任何口径。
   统计范围按 **`plan_start`** 落在 `[from 00:00:00, to 23:59:59]` 内。
2. **可用工时** = 期间天数 × 24 × 设备可用系数：`idle`/`running` = 1.0，
   `maintenance`/`fault` = 0.5（维护与故障按半算力折算），`scrapped` = 0（不计可用工时，利用率按 0）。
3. **利用率** = 占用工时 ÷ 可用工时 × 100%，**允许 > 100%**（表示超负荷），> 100% 计入「超负荷设备数」。
4. **平均利用率** = 期间内所有「可用工时 > 0」的设备的利用率算术平均（含零排程的闲置设备）。
5. **台次利用率**：风洞等按台次计量的业务，用**排程行数**（`scheduleCount`）表达；
   分类维度的 `scheduleCount` 即该分类期间内的风洞台次数。
6. **排程行 ↔ 台账关联优先级**：**编号（`resource_code` = `equipment_no`） > 名称（`resource_name` = `name`） > id**。
   排程行给了编号但台账查不到 → 按「未登记设备」处理（**不按 id 猜**，避免误配）。
7. **趋势分桶**：区间 ≤ 31 天按日，否则按自然周（key 用该周周一日期）。

**降级策略**：`ast_equipment` 缺失或查询失败时（表未建）按「无台账数据」降级 ——
只按排程行的 `resource_id` / `resource_name` 聚合，`equipmentId` 为 null，可用工时按 24h/天计；
查询用 SAVEPOINT 包裹，MySQL 报表不存在（1146）时回滚到保存点，接口不会 500。

### 3. 响应结构

```jsonc
{
  "range": { "from": "2026-10-28", "to": "2026-11-26" },
  "summary": { "equipmentTotal": 0, "scheduledEquipment": 0, "avgUtilization": 0,
               "totalScheduleHours": 0, "conflictCount": 0, "idleEquipment": 0,
               "overloadEquipment": 0, "periodCount": 30 },
  "byCategory":  [ { "category": "wind_tunnel", "categoryText": "风洞", "equipmentCount": 0,
                     "scheduleHours": 0, "availableHours": 0, "utilization": 0,
                     "scheduleCount": 0 } ],
  "byWorkshop":  [ { "workshop": "一车间", "equipmentCount": 0, "scheduleHours": 0,
                     "availableHours": 0, "utilization": 0 } ],
  "equipment":   [ { "equipmentId": 1, "equipmentNo": "…", "equipmentName": "…",
                     "category": "wind_tunnel", "categoryText": "风洞", "workshop": "…",
                     "status": "running", "statusText": "运行中",
                     "scheduleHours": 0, "availableHours": 0, "utilization": 0,
                     "scheduleCount": 0, "conflictCount": 0, "taskCount": 0,
                     "runHours": 0, "lastScheduleEnd": "…", "overloaded": false } ],
  "trend":       [ { "bucket": "2026-11-01", "scheduleHours": 0, "availableHours": 0,
                     "utilization": 0, "scheduleCount": 0, "conflictCount": 0 } ],
  "conflicts":   [ { "scheduleNo": "…", "equipmentId": 1, "equipmentNo": "…",
                     "equipmentName": "…", "taskNo": "…", "taskName": "…",
                     "planStart": "…", "planEnd": "…", "reason": "…" } ]
}
```

`GET /production/capacity/equipment/{id}` 返回 `{equipment, schedules[], metrics[]}`
（`schedules` 为期间排程明细，`metrics` 为**按日**利用率曲线）。

### 4. 错误码

| 码 | 名称 | 文案 | 用途 |
|---|---|---|---|
| 99006 | `PRODUCTION_CAPACITY_NOT_FOUND` | 设备产能数据不存在 | 下钻的设备不在统计范围内 |

（`99006` 已在 `app/core/response.py` 与 `frontend/src/api/types.ts` 双侧登记。）

## B8 作业申请流程（叉车 / 吊装 / 高处 / 动火，CSV 第 32 项）

**不新建模块** —— 复用 OA 域能力：单据落 `oa_instance`（`category='work_apply'`），
流程定义走 `approval_definition`（`biz_type='oa'`，`code = work_apply_<x>_approve`）。
种子 `app/seeds/work_apply_forms.py::import_work_apply_forms`（幂等，按 `OaForm.key` 跳过已存在的模板）。

### 1. 模板（4 类）

| `OaForm.key` | 名称 | 专属字段 |
|---|---|---|
| `work_apply_forklift` | 叉车作业申请 | 叉车编号/车牌、叉车司机、搬运物品说明 |
| `work_apply_lifting` | 吊装作业申请 | 吊装设备/索具、吊装物重量（吨）、起重指挥/司索人员 |
| `work_apply_height` | 高处作业申请 | 作业高度（米）、作业平台/防护设施、防坠落措施 |
| `work_apply_hot_work` | 动火作业申请 | 动火方式（电焊/气割/明火加热/其他）、动火部位、气体瓶管理 |

**四类共用字段**（OA 设计器直接消费）：申请人、作业部门、作业地点、作业时间（daterange）、
作业内容、涉及设备/车辆、风险等级（低/中/高）、安全措施、应急联系人、联系电话。

### 2. 审批链

```
开始 → 安全员审核（ROLE = security_officer，签署模式 or） → 部门负责人审批（DEPT_LEADER）
```

流程定义带 **10 项通用选项**（`ApprovalDefinition.options`，与 E1 企微模板同结构，
缺省不配置即保持引擎既有行为）。

### 3. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/oa/work-applies` | `oa:workapply:list` | 列表：`q`（单号·模板名·申请人）、`filters[status]` / `[form_key]`、`range[create_time]`、`sort` |
| GET | `/oa/work-applies/counts` | `oa:workapply:list` | 计数：`all` / `running` / `approved` / `rejected` / `withdrawn` / `terminated` |
| GET | `/oa/work-apply-catalog` | `oa:workapply:list` | 模板目录（4 类，含归一化后的字段结构 `fields`） |
| GET | `/oa/work-applies/{id}` | `oa:workapply:list` | 详情：单据 + 表单结构 `schema` + 表单数据 `formData` + 审批时间线 `timeline` |
| POST | `/oa/work-applies` | `oa:workapply:create` | 发起：`{formKey, data}`；走 `oa/service.py::apply`（发 OA 号 + 落库 + 进审批引擎），写审计 `work_apply_create` |
| POST | `/oa/work-applies/{id}/cancel` | `oa:workapply:create` | 撤销：**仅申请人本人**且**仅审批中**可撤销（走 `approval/service.py::withdraw`），写审计 `work_apply_cancel` |

**可见范围**：作业申请是「全厂可见的作业许可」，持有 `oa:workapply:list` 即可查看全量；
撤销仅申请人本人（非本人 → `AUTH_FORBIDDEN` 403）。

### 4. 错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 62006 | `OA_WORK_APPLY_INVALID_STATE` | 当前作业申请状态不允许该操作 |
| 62007 | `OA_WORK_APPLY_NOT_FOUND` | 作业申请单不存在 |


## 0.15.0 TPCworkflow OA 表单与流程能力对齐

### 1. 表单 schema 与控件

`oa_form.schema_json` / `oa_instance.schema_json` 保持 `fields[]` 并增加 `sections[]`，历史只有
`fields` 的快照自动归入 `section_1`。字段新增可选键：`id` / `sectionId` / `visible` / `printable` /
`readonly` / `props`；`span` 同时兼容旧数值 `12|24` 与 `{desktop,mobile,tablet}`。

设计器提供 TPCworkflow 32 类控件及 `resource` / `attendance` / `hr_ref` 3 类业务扩展。既有类型名不变；
TPC 的 `input` → `text`、`date_range` → `daterange`、`checkbox_group` → `checkbox`、
`user_picker` → `user`、`attachment` → `file`、`detail` → `table`。选项源 `optionsSource` 支持
`manual` / `dict` / `option_set`，配置表编码位于 `props.optionSetCode`。金额值支持历史数字及
`{currency,amount,exchange_rate,rmb_amount}`，服务端按原币金额 × 汇率重算 `rmb_amount`。

表单另含 `print`：`enabled/pageSize/orientation/marginMm/showTitle/showDescription/showInitiator/showPrintTime/showApprovalHistory`，设计器提供桌面/移动预览与打印设置，流程包同步导入导出。公式支持 `ROUND(expr,digits)`；关联申请单按 `relatedFormKeys` 过滤且只检索本人或相关流程可见单据。

### 2. OA 附件

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/oa/attachment-policy` | `oa:apply` | 文件类型、单文件大小与 `accept` 提示 |
| POST | `/oa/attachments` | `oa:apply` | multipart `file`；`imageOnly=true` 时只允许图片 |
| GET | `/oa/attachments/{id}` | 登录 + 附件权限 | 上传人、申请人、当前/历史节点处理人、抄送人或 OA 管理员可下载 |
| DELETE | `/oa/attachments/{id}` | `oa:apply` | 仅上传人删除尚未绑定单据的附件 |

上传返回 `{id,name,url,size,contentType,instanceId}`，`file` / `image` / `smart_receipt` 字段保存该对象数组。
历史 URL 字符串数组仍兼容。发起或节点编辑时，服务端验证附件属于当前用户且未绑定其他单据，然后绑定到
`oa_instance`；文件存于 `uploads/oa/<uuid>.<ext>`，下载带 `nosniff`，仅图片/PDF 可内联显示。

### 3. 控件配置表

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET / POST | `/oa/record-sets` | 读取 `oa:apply`；创建 `oa:admin:design` | 配置表与列定义 |
| PUT / DELETE | `/oa/record-sets/{id}` | `oa:admin:design` | 修改/逻辑删除配置表 |
| GET | `/oa/record-sets/{key}/records` | `oa:apply` | `includeCompany` / `includePersonal`；个人记录始终只返回本人 |
| POST | `/oa/record-sets/{key}/records` | `oa:apply` | 新增或更新本人记录 |
| POST | `/oa/record-sets/{key}/company-records` | `oa:admin:design` | 新增或更新公司记录 |
| DELETE | `/oa/record-sets/records/{id}` | `oa:apply` | 本人记录可删；管理员可删公司记录 |

配置表 `dataScope` 为 `mixed` / `company` / `personal`。提交表单时，个人配置值按 TPC 语义沉淀到本人记录。

### 4. 流水号、票据与公共日历

`serial_no` 的 `props.serial` 支持 `prefix/suffix/datePart/separator/seqDigits/resetCycle/scope/pattern`。
正式提交时由 `oa_serial_counter` 行锁递增，忽略客户端伪造值；支持 `YYYY/MM/DD/YYYYMMDD/YYYYMM/SEQ/SEQ:n`。

- `POST /oa/ai-recognize-receipt`（`oa:apply`，feature `oa_receipt_ocr`）：`{attachmentId,fieldHints[]}` →
  `{fields,source,attachmentId}`。仅返回草稿，前端人工确认后才按映射回填；不自动写业务字段。
- `GET /oa/calendar-events?formKeys=auto&includeRunning=false`（`oa:apply`）：只返回当前用户有权查看的、
  设计器标记 `props.syncToCalendar=true` 的日期/日期区间事项。

### 5. 流程定义与节点改单

`approverType` 新增 `INITIATOR`（发起人本人）与 `DEPT_LEADER_SPECIFIC`（`approverValue` 为部门 id）。
节点新增 JSON 字段：`fieldNodeRequired`、`fieldMustModify`、`notificationConfig`，流程包导入导出同步保留。
`options` 新增 `commentRejectRequired`、`allowTransfer`、`approverEmptyAction` / `handlerEmptyAction`
（`auto_approve|transfer|admin_handover`）、对应 `*TransferUserId` 与 `duplicateApproverMode`
（`every_node|consecutive_only|first_only`）。

`GET /oa/instances/{id}` 增加 `fieldNodeRequired` / `fieldMustModify`。`POST /approval/tasks/{id}/approve`
可额外提交 `{formData}`：仅当前待办节点声明为 `editable` 的字段允许变更；服务端重新检查节点必填/必改、
字段类型、附件归属与公式，更新 `oa_instance.form_data`、审批快照及流程变量，并追加 `edit` 时间线。
隐藏/只读字段沿用原值，不能通过直调接口绕过。

### 6. 迁移与清库

当前 head：`nj2b3c4d5e6_partner_supply_categories.py`（将 `crm_customer.supply_category` 扩展为 `varchar(255)`，保存逗号分隔的多分类）。
上一迁移 `ni2b3c4d5e6_oa_tpc_form_parity.py` 新增 4 张 OA 表及 3 个审批节点 JSON 列；新增 OA 表已加入 `maintenance/service.py::_PURGE_TABLES`；迁移前必须备份。

## B13 用户反馈与产品建议 BBS

后端 `app/modules/feedback/`（四件套，prefix `/feedback`，在 `main.py` 以 `app.include_router(feedback_router, prefix="/api/v1")` 挂载）；
前端 `src/modules/feedback/`（列表页 `FeedbackList` / 详情页 `FeedbackDetail` + 提交弹窗 / 截图上传器 / 截图墙 / 受理面板 / 答复编辑器）。
**入口不在菜单树里**：种子 `HIDDEN_MENUS` 把 `Feedback` 菜单行置 `visible=0`（只承载权限点），
侧栏左下角按钮（`SideNav.vue::.nav-feedback-btn`）与移动端抽屉底部按钮是硬编码入口，路由走 `router/index.ts::extraRoutes`。

### 1. 数据模型（`fb_` 前缀，均继承 `BaseModel`，删除走 `app/common/recycle.py::soft_delete`）

| 表 | 说明 |
|---|---|
| `fb_feedback` | 反馈单：`case_no`（`FB`+日期+流水，唯一）/ `category`（bug·suggestion·feature·other）/ 标题 / 内容 / `module_name` / `page_path` / `page_url` / `user_agent` / `client_ip` / `app_version` / `status`（open·in_progress·resolved·closed·rejected·duplicate）/ `severity`（p0–p3，空 = 未定级）/ `resolution` / `assignee_id`+名 / `duplicate_of` / `tags` / `is_public` / `vote_count` / `reply_count` / `view_count` / `first_read_at` / `first_reply_at` / `resolved_at`+`resolved_by_name` / `closed_at` / `last_activity_at` |
| `fb_attachment` | 截图：上传后先归上传人（`feedback_id` / `reply_id` 均为空 = 未绑定），提交反馈或答复时绑定；`sort_no` 保序 |
| `fb_reply` | 处理轨迹：`kind`（comment·fix·plan·release·needmore·wontfix·duplicate·internal）/ `is_developer` / `is_internal` / `status_from` → `status_to` / 内容 |
| `fb_vote` | 附议（`feedback_id` + `user_id` 唯一，再点一次取消） |
| `fb_read` | 开发者已读回执（`feedback_id` + `user_id` 唯一；**非开发者打开不写**） |

### 2. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/feedback/attachment-policy` | 登录 | 截图策略：`maxMb` / `extensions` / `accept` |
| POST | `/feedback/attachments` | 登录 | 上传附件（multipart `file`，常见文档/图片 + 魔数 + 大小白名单）→ 未绑定附件 |
| GET | `/feedback/attachments/{aid}` | 登录 | 下载截图（**归属鉴权**：上传人 / 提交人 / 开发者；不能 `<img src>` 直连） |
| DELETE | `/feedback/attachments/{aid}` | 登录 | 删除**未绑定**的截图 |
| GET | `/feedback/feedbacks/counts` | 登录 | 计数：`all` + 6 状态 + `mine` / `assigned` / `voted` / `unread`（`scope` 参数） |
| GET | `/feedback/feedbacks` | 登录 | 列表：`q`（单号·标题·内容·提交人·模块·标签）、`filters[category]` / `[severity]` / `[reporter_id]` / `[assignee_id]` / `[is_public]`、`range[create_time]` / `[last_activity_at]`、`sort`（白名单含 `vote_count`）、`scope` |
| POST | `/feedback/feedbacks` | 登录 | 提交：`{category,title,content,moduleName?,pagePath?,pageUrl?,userAgent?,isPublic?,attachmentIds?}` → 生成 case 单号 |
| GET | `/feedback/feedbacks/{fid}` | 登录 | 详情（附 `attachments` / `replies` / `canTriage` / `canReplyAsDev` / `canViewInternal`；开发者打开即写已读回执） |
| PUT | `/feedback/feedbacks/{fid}` | 提交人 | 编辑（仅 open / in_progress；截图只允许追加，不解绑） |
| DELETE | `/feedback/feedbacks/{fid}` | 提交人（未结案）或 `feedback:item:delete` | 软删进回收站（级联回复） |
| POST | `/feedback/feedbacks/{fid}/vote` | 登录 | 附议 / 取消附议 → `{id, voted, voteCount}` |
| POST | `/feedback/feedbacks/{fid}/read` | 登录 | 显式标记已读（开发者） |
| POST | `/feedback/feedbacks/{fid}/triage` | `feedback:triage:edit` | 定级 / 流转 / 指派 / 标签 / 重复 / 处理说明 → `{id, changes, feedback}` |
| POST | `/feedback/feedbacks/{fid}/replies` | 登录 | 答复：`{kind, content, attachmentIds?, nextStatus?}`；非开发者只能用 `comment` |
| DELETE | `/feedback/replies/{rid}` | 回复人本人或 `feedback:triage:edit` | 删除答复 |

> **`/feedbacks/counts` 必须声明在 `/feedbacks/{fid}` 之前**（静态路径 vs 路径参数，先声明 `/{id}` 会 422）。

### 3. 口径

- **可见性**：开发者（`feedback:triage:edit`）看全部；其他人只看「公开 + 自己提交的」。私密单越权访问 / 绑定他人截图 → `66003`。
- **scope**：`all` / `mine` / `voted` 全员可用；`assigned` / `unread` 仅开发者有意义（**非开发者的 `unread` 返回空集**）。
- **定级区分「没传」与「显式清空」**：`service.UNSET` 哨兵 + router `payload.model_fields_set` —— 没带的字段不动，
  显式传 `""` / `null` = 取消定级 / 取消指派 / 清标签；前端 `TriagePanel.vue` 只提交真正改动的字段。
- **状态机**：非法流转 `66002`；标记 `duplicate` 必须同时给 `duplicateOf`（目标单号必须存在且不能是自身）。
- **内部备注**（`kind=internal`）：仅 `feedback:internal:view` 可见，不计入公开 `replyCount`、不通知提交人、不流转状态。
- **通知**：新反馈 → 开发者；状态 / 优先级变更、开发者答复 → 提交人；指派 → 处理人。
- **答复联动状态**：`nextStatus` 留空 = 按 `kind` 自动流转（`fix` / `release` → `resolved`，`plan` → `in_progress`，
  `wontfix` → `rejected`，`duplicate` → `duplicate`，`needmore` → `in_progress`），`'none'` = 只回复不流转。

### 4. 错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 66001 | `FEEDBACK_NOT_FOUND` | 反馈不存在 |
| 66002 | `FEEDBACK_INVALID_STATE` | 当前反馈状态不允许该操作 |
| 66003 | `FEEDBACK_PERMISSION_DENIED` | 无权操作该反馈 |
| 66004 | `FEEDBACK_RATE_LIMITED` | 提交过于频繁，请稍后再试 |

> 定级端点用 `require_perm` 依赖守卫，越权返回框架统一的 `20002`；`66003` 是 service 层逐条判权（可见性 / 绑定他人截图）时才报的码。

### 5. 迁移与清单

- 迁移 `backend/alembic/versions/nl2b3c4d5e6_feedback_bbs.py`（手写，当前迁移链 head）。
- 5 张表登记进 `app/modules/maintenance/service.py::_PURGE_TABLES`（子表在前：Vote → Read → Attachment → Reply → Feedback），
  `uploads/feedback` 登记进 `_PURGE_UPLOAD_DIRS`。
- 编号规则 `feedback_post`（前缀 `FB`，日期位 + 4 位流水），由 `app/seeds/init_data.py::NUMBER_RULES` 登记。
- 权限码 4 个挂隐藏菜单 `Feedback` 的按钮子项；角色 `developer`（开发者）持有全部 4 个。

---

## B14 清空测试数据邮箱确认 + 邮箱验证码登录 / 域名白名单自动注册

**不新建任何表、不含迁移**：配置落 `sys_config`，「待开通」角色由种子创建。
后端 `app/modules/auth/email_login.py`（登录服务）+ `app/modules/settings/email_login.py`（配置层）+
`app/modules/maintenance/service.py`（清空确认码）；前端登录页邮箱页签、`/pending` 等待开通页、
`src/modules/admin/pages/EmailLoginSettings.vue`（菜单 `menu.emailLogin` → `/admin/email-login`）。

### 1. 端点

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/auth/email-code` | 公开 | 申请登录验证码：`{email}` → `{sent, cooldown, mode, target, debugCode?}`；IP 限流 `auth_email_code_ip` 10/60s + 服务端 `auth_email_code`（IP 10 / 邮箱 5 每 60s） |
| POST | `/auth/email-login` | 公开 | 验证码登录：`{email, code, remember}` → `LoginResult`；IP 限流 `auth_email_login_ip` 20/60s + 服务端 `auth_email_login`（IP 20 / 邮箱 10 每 60s） |
| GET | `/admin/email-login` | `admin:email_login:list` | 读取配置 `{enabled, autoRegister, notifyAdmins, domains}` |
| PUT | `/admin/email-login` | `admin:email_login:edit` | 更新配置（未传的键保持不变；审计 action `email_login_update`） |
| POST | `/admin/maintenance/purge/send-code` | `admin:maintenance:purge` | 给**当前管理员邮箱**发 6 位清空确认码 → `{sent, cooldown, mode, target, debugCode?}` |
| POST | `/admin/maintenance/purge` | `admin:maintenance:purge` | 原有三参数之外**新增必填 `emailCode`**（6 位数字） |
| GET | `/public/branding` | 公开 | 新增 `emailLoginEnabled`（总开关开启 **且** 已配域名白名单）—— 登录页据此渲染邮箱页签 |

### 2. 口径

**配置**（`sys_config`，写入即生效）：`auth.email_login.enabled`（默认关）/ `auth.email_login.domains`（JSON 数组，最多 20 个）/
`auth.email_login.auto_register`（默认关）/ `auth.email_login.notify_admins`（默认开）。
域名匹配 = 精确相等或 `.suffix` 后缀（`mail.hmvic.cn` 属于 `hmvic.cn`）；**启用时白名单为空会被服务端拒绝**。

**验证码**：6 位数字，Redis 键 `email_login_code:{sha256(email)[:32]}`（**邮箱哈希化，不把用户输入拼进键**），
TTL 5 分钟、一次性；发送冷却 `email_login_send:{hash}` 60 秒（重复发送 20013）；错误计数 `email_login_fail:{hash}`，
**错 5 次即作废本次验证码**。开发环境（`ENV != prod`）走 `settings/notify.py` 的 debug 通道并回显 `debugCode`，
生产环境未配 SMTP 时抛 `ADAPTER_NOT_CONFIGURED`（**绝不回显验证码**）。

**登录即注册**：已登记邮箱直接放行；未登记且开启自动注册 → 建 `sys_user`（`dept_id=None`、随机不可用口令、
只挂 `pending` 角色、**该角色不绑任何菜单权限**）→ 给全部启用中的超管发 `sys_notify`（链接 `/admin/users`）→
写审计 `email_auto_register` → 仍走 `auth/service.py::_issue_tokens` 单一出口（token / 登录日志口径与密码登录一致）。
`/auth/me` 出参新增 `pendingActivation`（挂 `pending` 角色且无任何权限点）；前端路由守卫把这类账号**一律重定向到 `/pending`**。

**清空测试数据三道闸门**：当前管理员密码 → 确认词 `CLEAR` → 自动备份（失败默认阻止，可勾选 `forceBackupSkip`）→
**邮箱确认码**。确认码在密码 / 确认词 / 备份**全部通过后才消费**（前面任何一步失败都不烧掉确认码）；
Redis 键 `purge_code:{adminId}` / `purge_code_fail:{adminId}` / `purge_code_send:{adminId}`，TTL 5 分钟、冷却 60 秒、错 5 次作废；
**Redis 不可用时 fail-closed（拒绝操作）**，不允许「校验服务挂了当成通过」；管理员没登记邮箱直接 30012。

### 3. 错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 20016 | `AUTH_EMAIL_LOGIN_DISABLED` | 邮箱验证码登录未启用 |
| 20017 | `AUTH_EMAIL_DOMAIN_NOT_ALLOWED` | 该邮箱域名不在白名单内 |
| 20018 | `AUTH_EMAIL_CODE_INVALID` | 验证码不正确或已失效 |
| 20019 | `AUTH_EMAIL_AMBIGUOUS` | 该邮箱对应多个账号，请联系管理员 |
| 20020 | `AUTH_EMAIL_NOT_REGISTERED` | 该邮箱尚未开通，请联系管理员 |
| 30011 | `MAINTENANCE_PURGE_CODE_INVALID` | 邮箱确认码不正确或已失效 |
| 30012 | `MAINTENANCE_PURGE_EMAIL_MISSING` | 当前管理员未登记邮箱，无法获取确认码 |

> 发送冷却复用 `20013`（`AUTH_MFA_SEND_TOO_OFTEN`）；`sys_user.email` **不是唯一列** —— 同一邮箱命中多个账号时报 20019
> （不做静默挑一个）。未登记且未开自动注册时报 20020，**此时不消费验证码**（用户补开开关后可直接复用）。

### 4. 种子与权限

- `_seed_roles` 新增角色 `pending`（待开通，`data_scope=self`，**每次跑种子都清空其 `RoleMenu` 绑定**）。
- `MENU_TREE` 新增菜单 `menu.emailLogin` / `/admin/email-login` / `admin/EmailLoginSettings` / 图标 `Message`，
  权限码 `admin:email_login:list` + 按钮子项 `admin:email_login:edit`（**一码一菜单**）。
- 前端 `src/icons.ts` 已登记 `Message` 图标。

## 0.30.0 全站统一附件（`sys_attachment`）

> 7 套各自为政的附件实现（合同 / 往来单位 / 报告 / OA / 反馈 / 知识库 / AI 知识库）收敛为**一张多态归属表 + 一个公共模块**
> `app/common/attachments.py`。**端点路径、权限码与出参形状全部未变**，前端零改动；变的是校验强度、删除语义、
> 下载响应头与归属鉴权这四套口径。

### 1. 表结构

`sys_attachment`：复合主键 `(id, domain)`（物理列序 id 在前 —— MySQL 要求自增列是某个索引的首列），
按域保留存量 id，`oa_instance.data` JSON、`rpt_report.file_id/pdf_file_id`、`kb_document.file_id`、
`kb_version.file_id`、`crm_customer.license_file_id` 的既有引用零改动。

| 列 | 说明 |
|---|---|
| `domain` | `contract` / `partner` / `report` / `oa` / `feedback` / `knowledge` / `ai`（= 主键第二列，也是 uploads 默认子目录） |
| `owner_type` / `owner_id` | 多态归属：`contract` / `customer` / `report` / `oa_instance` / `feedback` / `kb_document` / `ai_knowledge`；空 = 尚未绑定（先归上传人） |
| `ref_type` / `ref_id` | 二级引用（反馈回复截图 `feedback_reply`） |
| `uploader_id` / `uploader_name` | 上传人 |
| `file_name` / `ext` / `content_type` / `size` / `sha256` | 文件元信息 |
| `storage_dir` / `storage_name` | `uploads/<storage_dir>/<storage_name>`，`storage_name` 必须是 `<uuid4hex>[.ext]` |
| `category` / `remark` / `sort_no` / `extra`(Text) | 域内分类 / 说明 / 顺序 / 扩展 JSON |
| 审计 | `create_time/create_by/update_time/update_by/version/deleted`（镜像 `BaseModel`，**不继承**） |

**不建外键**：外键会让回收站的 `_purge_children` 反向扫描、把 7 个域绑死在一张表上；
「删父即删附件」由各域注册的回收站钩子承担（合同 / 客户 / 文档）。

### 2. 统一口径

- **校验**：扩展名白名单 + 内容魔数（jpg/png/gif/webp/bmp/pdf/zip/rar/7z 验魔数；OOXML 必须是含
  `[Content_Types].xml` 的 ZIP；OLE2 验 8 字节头；txt/md/csv/rtf/wps/et/dps 无签名，**跳过不拒**）。
  伪装扩展名 → `10001`。
- **存储名守卫**：非 uuid 形态的 `storage_name` 一律按「文件不存在」处理（`10002`），阻断 `../` 穿越。
- **下载**：`FileResponse` + `Content-Disposition: attachment|inline; filename*=UTF-8''…` +
  `X-Content-Type-Options: nosniff`；仅 `INLINE_TYPES` 内的类型允许 `inline=True`。
- **删除**：软删走 `recycle.soft_delete`（`meta={"domain": ...}`）且**不删盘**；彻底删除时由
  `PURGE_HOOKS["sys_attachment"]` 删盘。`recycle.COMPOSITE_KEY_TABLES` 支持复合主键的恢复 / 彻底删除。
- **绑定鉴权**：绑定时拒绝他人上传的附件；父单据已删 → 下载 `10002`。
- **一键清空**：`sys_attachment` 登记进 `maintenance/service.py::_PURGE_TABLES`，`_PURGE_UPLOAD_DIRS` 补 `ai`。

### 3. 迁移

`nq2b3c4d5e6_unified_attachments.py`（手写；0.31.0 起 head 变为 `nr2b3c4d5e6_employee_master_data`）：回填 7 个来源并按域原 id 保留，
逐域校验行数一致后删除 `ctr_contract_attachment` / `crm_partner_attachment` / `rpt_file` / `oa_attachment` /
`fb_attachment` / `kb_file` 六张旧表与 `ai_knowledge.attachment_path/name` 两列；
`downgrade()` 重建旧表并把行搬回（id 不变，引用依然指向同一行）。Windows 路径 `contract\uuid` 归一为 `/`。

### 4. 未纳入

招投标报名 / 投标附件（`procurement/tender_router.py` + `portal/router.py` 的 registrations）、
门户 `portal/service.py::save_upload`、用户头像 —— 仍是列存路径，**不要当成已统一**。

---

## 0.31.0 员工主数据单一真相源（`hr_employee` → `sys_user`）

> `sys_user` 与 `hr_employee` 重叠 7 个业务字段，此前只同步 `employee_no` / `hire_date`，其余 5 个各写各的、会漂移 ——
> 审批链（`DEPT_LEADER` / `SUPERVISOR_CHAIN`）、工时归属与 B9 授权台账认的都是「人」，两侧不一致就认错人。
> 本次把 **HR 档案定为唯一真相源**，账号侧同名列降级为派生副本。

### 1. 口径

| 项 | 口径 |
| --- | --- |
| 派生字段 | `name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date`（`hr/employee.py::DERIVED_USER_FIELDS`） |
| 不收敛 | `status` —— 账号状态（enabled / disabled / locked）由账号生命周期与人事事务（离职禁号 / 返聘恢复）维护，语义与档案 `status` 不同 |
| 派生动作 | `sync_user_redundant(db, emp)`：6 列 + 由 `sys_dept` 派生 `dept_name` + `admin/org.py::sync_primary_membership`（审批引擎读任职表） |
| 绑定 | `link_user(db, emp, user_id)`：先 `_backfill_archive_from_account` **只补空**（不覆盖档案已有值），再派生；换绑 / 解绑清旧账号的工号与入职日期 |
| 工号唯一键保护 | `hr_employee.employee_no` 的唯一索引**含软删行** —— 账号工号已被别的档案占用时**不回填**，宁可让账号冗余列被档案空值覆盖 |
| 账号侧只读 | admin `PUT /admin/users/{uid}` 忽略请求体里的派生字段；本人 `PATCH /auth/profile` 改电话 / 邮箱 → `63019` |

### 2. 端点变更

| 端点 | 变更 |
| --- | --- |
| `PUT /admin/users/{uid}` | 入参改为 `UserUpdateIn`（**全字段可选**，按 `model_fields_set` 合并）；已绑档案的账号忽略派生字段，`job_level` / `status` / `roleIds` / `password` 照常生效 |
| `GET /admin/users` · `GET /admin/users/export` | 出参新增 `employeeBound`（bool）/ `employeeId`（int \| null） |
| `GET /auth/profile` | 出参新增 `employeeBound`（bool） |
| `PATCH /auth/profile` | 账号已绑档案且电话 / 邮箱有变化 → `63019 HR_ACCOUNT_DERIVED`（**在 step-up 校验之前**拒绝） |
| `POST /hr/employees` | 建档即带 `userId` 时走 `link_user()`（先补空再派生），与「编辑时绑定」同口径 |
| `PUT /admin/depts/{did}/members` | 主部门变更**写穿到 `hr_employee.dept_id`** 并写一条 `hr_org_change` 组织变更快照 |

前端：`UserList.vue` 依 `employeeBound` 置灰姓名 / 部门 / 手机 / 邮箱 / 工号 / 入职日期并提示「由员工档案派生」，
列表加「档案派生」角标；`Profile.vue` 联系方式页签同步只读。

### 3. 迁移

`nr2b3c4d5e6_employee_master_data.py`（**当前 head**，`down_revision = nq2b3c4d5e6`，纯数据、`downgrade()` 为空）：

1. 回填档案空值（只补空、不覆盖；工号带唯一键保护，`taken` 子查询**不过滤软删行**）；
2. 档案 → 账号派生 6 列；
3. `sys_user.dept_name` 由 `sys_dept` 派生；主部门任职对齐（档案部门 `is_primary=1`，其余清 0）；
4. 档案部门对应的任职行被**软删** → 复活为主部门任职（`sys_user_dept` 唯一键 `(user_id, dept_id)` 不含 `deleted`，补插会撞键）；
5. 档案部门完全没有任职行 → 补一条主部门任职。

---

## 0.32.0 七维分配与授权的资源引用

> `task_assignment.resource_id` 原是多态列（无外键、无存在性校验），前端只提交 `resourceName` / `resourceCode` 两段纯文本；`hr_authorization.scope_device_id` 是手敲数字。本次按维度拆出类型化引用列并**写入即校验**。**端点路径全部未变**，仅新增两个候选下拉端点与四个错误码。

### 1. 维度 → 主数据

| 维度 | 主数据 | 编码列 | 名称列 | 引用列 |
| --- | --- | --- | --- | --- |
| `person` 人 | `sys_user` | `username` | `name` | `task_assignment.person_id` |
| `equipment` 机 | `ast_equipment` | `equipment_no` | `name` | `task_assignment.equipment_id` |
| `material` 料 | `ast_item` | `code` | `name` | `task_assignment.material_id` |
| `vehicle` 样车 | `ast_prototype` | `code` | `name` | `task_assignment.vehicle_id` |
| `method` / `env` / `test` / `safety` 法 / 环 / 测 / 安 | **无主数据** | — | — | 只落 `resource_code` / `resource_name` 文本，**不接受资源 id** |

解析口径统一在 `app/services/resource_refs.py`（跨域只读服务，不 commit）：`resolve()` 只认未软删的行；
`options()` 额外排除已报废（`scrapped`）/ 停用（`disabled`）资源 —— `resolve()` **不过滤状态**，存量引用必须仍能解析。

### 2. 端点变更

| 端点 | 变更 |
| --- | --- |
| `POST /task/tasks/{tid}/assignments` | 主数据维度 `resourceId` **必填**（缺 → `60022`）且必须命中未删除主数据（否则 `60023`）；`resourceCode` / `resourceName` **由主数据派生**，请求体里的文本被忽略；无主数据维度给了 `resourceId` → `60024` |
| `PUT /task/assignments/{aid}` | 维度 / 资源 / 文本有变化才重算引用（先清空四条类型化列再落新引用）；只改状态 / 数量不动引用。引用变更或 `status ∈ {allocated, confirmed}` 时**重跑 B9-C3 派工授权校验** |
| `GET /task/tasks/{tid}/assignments` | 出参 `resourceId` = `ref_id`（类型化列优先、回落兼容镜像 `resource_id`），新增 `resourceLinked`（bool，是否已关联主数据） |
| `GET /task/assignment-options` | **新增**。查询参数 `dimension`（默认 `person`）、`q`；权限 `task:assignment:edit` 或 `task:list` **任一**；返回 `[{value, label, sub}]`；无主数据维度返回 `[]` |
| `POST /hr/authorizations` · `PUT /hr/authorizations/{aid}` | `scopeDeviceId` 存在性校验（`63020`），`scopeDeviceName` 由设备台账派生（截断 64） |
| `GET /hr/authorizations/options/devices` | **新增**（**必须声明在 `/authorizations/{aid}` 之前**）。查询参数 `q`；权限 `hr:authorization:list`；返回 `[{value, label, sub}]` |

两个候选端点刻意**挂在本域自己的权限上** —— 选一台设备不需要先去要资产域权限。

### 3. 新增错误码

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `60022` | `TASK_ASSIGNMENT_REF_REQUIRED` | 主数据维度必须选择资源 |
| `60023` | `TASK_ASSIGNMENT_REF_NOT_FOUND` | 所选资源不存在或已删除 |
| `60024` | `TASK_ASSIGNMENT_REF_UNSUPPORTED` | 该维度没有主数据，不接受资源 id |
| `63020` | `HR_AUTH_DEVICE_NOT_FOUND` | 授权范围指定的设备不存在或已删除 |

### 4. 迁移

`ns2b3c4d5e6_assignment_resource_refs.py`（`down_revision = nr2b3c4d5e6`）：

1. `task_assignment` 加 `person_id` / `equipment_id` / `material_id` / `vehicle_id`（BigInteger，可空）+ `ix_task_assignment_<col>` 索引；
2. 按维度 `UPDATE task_assignment a JOIN <主数据> m ON m.id = a.resource_id AND m.deleted = 0 SET a.<dim>_id = a.resource_id WHERE a.dimension = '<dim>' AND a.resource_id IS NOT NULL AND a.deleted = 0` —— **只回填未软删主数据**，匹配不上的保持 NULL（历史行继续走兼容镜像）；
3. `downgrade()` 先删索引再删列。

**不建 DB 外键**（`ast_equipment` 在 `maintenance/service.py::_PURGE_TABLES` 里排在 `task_assignment` / `hr_authorization` 之前，外键会让「一键清空」直接报错）；
**`hr_authorization.scope_device_id` 不做数据清洗** —— 悬空 id 在 fail-closed 口径下永远匹配不上（静默失效），但置空等于把「限某设备」放宽成「不限设备」，那是放宽权限。

---

## 0.33.0 其余低危项收敛

> 四类「两份真相 / 死代码」的历史遗留。**端点路径与权限码全部未变**，仅两处出参变化 + 一个新错误码。

### 1. 任务全过程追溯：报告输出节点必须关联真实报告

| 端点 | 变更 |
| --- | --- |
| `POST /task/tasks/{tid}/traces` | `nodeCode = 'output_report'` 时 `refNo` **必须**是本任务下未软删的报告号：不存在 / 已软删 / 属于别的任务 / 空号一律 `60025`（报错文案附带「本任务现有报告：…」提示）。其余节点照旧接受自由文本 |
| `GET /task/tasks/{tid}/traces` | 出参新增 `refId`（报告 id，无关联为 `null`）/ `refStatus`（报告状态，取自 `rpt_report`，无关联为 `""`）/ `refLinked`（bool） |
| `POST /task/tasks/{tid}/traces`（响应） | 同上（创建即回显） |
| `GET /task/tasks/{tid}/operation-flow` | 追溯节点新增 `refId` / `refStatus` |

**报告状态以 `rpt_report` 为准**，追溯行只回显 —— `task_trace` 不再是报告状态的第二份真相源。解析口径在 `app/services/report_refs.py`（跨域只读服务，不 commit）。

### 2. 新增错误码

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `60025` | `TASK_TRACE_REPORT_NOT_FOUND` | 报告输出节点必须关联本任务下真实存在的报告 |

### 3. 客户方人员备案出参

`GET /crm/partner-staffs` · `GET /crm/partner-staffs/{sid}` 出参**移除 `visitorId`**（`crm_partner_staff.visitor_id` 是全仓无写入的死列，恒为 null）。

### 4. 站内通知

`sys_notify` 的写入口收敛为 `app/common/notify.py::notify()`（新增可选 `create_by`）：7 处直接 `db.add(Notify(...))` 全部改走它（AI 每日摘要 / 审批结果通知 / 邮箱自助注册通知管理员 / 结算单待客户确认 / 审批待办提醒 / OA 催办 / 任务指派）。**接口层无变化**，只是口径（收件人去重 / 剔除操作者 / flush 时机）从此只有一份。

### 5. 任务分组字典

任务类型 → 角色分组的 `TYPE_TO_GROUP` / `GROUP_CN` / `role_group_of` 单一来源移到 `app/services/task_groups.py`（跨域只读服务）；`task/extension.py` 重新导出、`project/service.py` 改为 import。**接口层无变化**。

### 6. 迁移

`nt2b3c4d5e6_drop_partner_staff_visitor_id.py`（**当前 head**，`down_revision = ns2b3c4d5e6`）：inspector 守卫下删 `crm_partner_staff.visitor_id` 列与 `ix_crm_partner_staff_visitor_id` 索引（列已不存在则直接返回，幂等）；`downgrade()` 把列（BigInteger，可空）与索引加回来。

> `approval/registry.py` 里 `settlement` 的 `submit_from` 与 `invoice` 的 `model_path` 经勘察已是修正后的状态，本批次未改动。

## 0.34.0 模型中心基础层（S1）

> 塑车云脑（汽车模型加工中心运营系统）功能规格在 bizSys 内**原生重建**的第一批：统一单据状态机框架 +
> 项目报价 / 费率卡 / 工艺模板。架构与红线见 [`docs/model-center-architecture.md`](model-center-architecture.md)。
> **新增端点，不改既有端点的路径与权限码。**

### 1. 统一状态机（`app/common/transitions.py`）

每类走状态机的单据由各域 `flows.py` 声明 `Flow`（状态全集 + 边全集），经 `approval/wiring.py::install()`
显式幂等注册；统一暴露两个端点：

| 端点 | 说明 |
| --- | --- |
| `GET <资源>/{id}/transitions` | → `{id, status, statusText, items:[TransitionItem]}` |
| `POST <资源>/{id}/transition` | 请求体 `TransitionIn {action, values}`；`values` 只收该边声明的 `need` 字段，**列名与 camelCase 别名双收**（`reject_reason` / `rejectReason`），多余键忽略 |

`TransitionItem` = `{action, from, to, label, labelKey, perm, needFields, needLabels, missingFields, allowed, reason}`
—— 前端 `components/flow/TransitionBar.vue` 据此渲染按钮、按 `allowed` 置灰（`reason='need_fields'` 时点击弹
`NeedFields.vue` 补齐必填）。

**入口权限宽、边权限严**：入口用 `require_any_perm(*该 Flow 全部边权限 + "<域>:<资源>:transition")`，
具体那条边的权限仍由 `apply_transition` 单独校验。顺序固定：**校验边 → 权限 → need 必填 → guard →
写 status/version → `db.flush()` → `publish(DocumentStatusChanged)`**；**不 commit、不写审计**（归 router）。

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `67001` | `MC_TRANSITION_NOT_ALLOWED` | 当前状态没有这条边 |
| `67002` | `MC_TRANSITION_NEED_FIELDS` | 流转必填字段缺失 |
| `67003` | `MC_TRANSITION_GUARD_BLOCKED` | 前置守卫未通过 |
| `67004` | `MC_FLOW_NOT_REGISTERED` | 该单据类型没登记状态机 |
| `67005` | `MC_TRANSITION_ACTION_UNKNOWN` | 动作码不存在 |
| `67006` | `MC_STATUS_LABEL_MISSING` | 状态没登记中文标签（字典缺口） |
| `67007` | `MC_TRANSITION_ENGINE_BOUND` | 该流转由审批引擎驱动，不接受人工流转 |

### 2. 项目报价 `/project/quotes`（新表 `prj_quote`）

| 端点 | 权限 |
| --- | --- |
| `GET /project/quotes` | `project:quote:list` |
| `GET /project/quotes/counts`（**声明在 `/{qid}` 之前**） | `project:quote:list` |
| `GET /project/quotes/{qid}` | `project:quote:list` |
| `POST /project/quotes`（201） | `project:quote:create` |
| `PUT /project/quotes/{qid}` | `project:quote:edit` |
| `DELETE /project/quotes/{qid}` | `project:quote:delete` |
| `POST /project/quotes/export` | `project:quote:export` |
| `GET /project/quotes/{qid}/transitions` · `POST /project/quotes/{qid}/transition` | 任一边权限或 `project:quote:transition` |

入参 `QuoteIn`（camelCase 别名）：`projectId` `versionNo` `laborHours` `cncHours` `fixtureHours` `partHours`
`rateLabor` `rateCnc` `materialCost` `outsourcedCost` `otherCost` `note` `version`。
**入参不含 `totalAmount`** —— 合计一律服务端算：`(labor + fixture + part) × rateLabor + cnc × rateCnc + material + outsourced + other`。

出参：`id` `projectId` `projectNo` `projectName` `versionNo` `laborHours` `cncHours` `fixtureHours` `partHours`
`rateLabor` `rateCnc` `materialCost` `outsourcedCost` `otherCost` `totalAmount` `status` `statusText` `note`
`createBy` `createByName` `approvedBy` `approvedByName` `approvedAt` `rejectReason` `flowInstanceId` `version`
`createTime` `updateTime`。

状态机 `prj_quote`（`project/flows.py`）：`draft → approving → approved / rejected`；`rejected → draft`（重新编制）；
`approved → void`。边权限：`submit` = `project:quote:submit`、`approve` / `reject` = `project:quote:approve`、
`revise` = `project:quote:edit`、`void` = `project:quote:void`。`reject` 必填 `reject_reason`（写回 `prj_quote.reject_reason`）；
**`approve` 带 SoD 守卫：编制人不得审批自己的报价（`99105`）**。

报价**不取单号**：单据标识 =「项目 + 版本号」，版本号唯一性由 service 校验（`99107`）。

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `99104` | `PROJECT_QUOTE_NOT_FOUND` | 报价不存在 |
| `99105` | `PROJECT_QUOTE_SOD` | 编制人不得自批 |
| `99106` | `PROJECT_QUOTE_INVALID_STATE` | 当前状态不允许该操作 |
| `99107` | `PROJECT_QUOTE_VERSION_DUPLICATE` | 同一项目下版本号重复 |

### 3. 费率卡 `/project/rate-cards`（新表 `prj_rate_card`）

| 端点 | 权限 | 说明 |
| --- | --- | --- |
| `GET /project/rate-cards` | `project:rateCard:list` | → `{items:[{id,category,name,hourRate,note,configured}],total}`；**目录派生自工艺模板工序行的 `work_catalog` 并集**，未配置的行 `id=0` / `configured=false` |
| `PUT /project/rate-cards` | `project:rateCard:edit` | 请求体 `{items:[{category,name,hourRate,note}]}`，整表提交、按 `(category, name)` upsert → `{items,total,created,updated}`。**`hourRate` 与列名 `hour_rate` 双收** |

错误码 `99108` `PROJECT_RATE_CARD_NOT_FOUND` · `99109` `PROJECT_RATE_CARD_INVALID`（费率不是数字）。

### 4. 工艺模板 `/project/templates`（新表 `prj_process_template` + `prj_process_template_item`）

| 端点 | 权限 |
| --- | --- |
| `GET /project/templates` → `{items,total}` | `project:template:list` |
| `GET /project/templates/{code}` → 模板 + `items:[{id,seq,code,name,days,weight,dependsOn,isCritical,gate,phase,autoDocs,workCatalog}]` | `project:template:list` |

错误码 `99110` `PROJECT_TEMPLATE_NOT_FOUND` · `99111` `PROJECT_TEMPLATE_INVALID`。
模板是**种子数据**（3 个内置模板 / 32 条工序行，`app/seeds/process_templates.py`，幂等）。

### 5. 平台自检

`GET /modelcenter/ping`（**仅登录**）→ `{status,flowCount,stateLabelCount}`：确认统一状态机与状态词表已装配。
BI / 看板 / 数据质量 / 调度扫描端点在 0.39.0 补齐。

### 6. 统一信封的一处修正（影响全站）

`app/core/route.py::_is_wrappable`：FastAPI 0.143 对**带返回注解**的端点（如 `def ping() -> dict`）序列化后
产出的是普通 `Response` + `media_type=application/json`，不是 `JSONResponse` —— 旧判定（只认 `JSONResponse`）
会让这类端点**静默绕过信封**（前端按 `code === 0` 拆封，拿到裸 dict 直接崩）。现按「非流式 + JSON 媒体类型 +
有 body」判定；同时**带 `Content-Disposition` 的响应一律原样放行**（文件下载，流程包导出就是 JSON 媒体类型的下载）。

### 7. 迁移

`nu2b3c4d5e6_mc_master_data.py`（`down_revision = nt2b3c4d5e6`；0.35.0 起 head 移到 `nv2b3c4d5e6_mc_project_core`）：4 张新表 + 15 处既有表扩列（65 列）
+ `hr_timesheet` 唯一键 `uq_hr_timesheet_user_date_task` → `uq_hr_timesheet_user_date_task_kind`（加 `kind`，
同一天同一任务可既报人工工时又报机时工时）。**手写而非 autogenerate**：`alembic check` 在本批次之前即为红
（存量 NOT NULL / 列注释 / 外键 `ondelete` 漂移），本迁移只关闭本批次自己的 diff。

## 0.35.0 模型中心项目核心（S2）

> 第二批：项目评审 / WBS 排期与进度 / 成本归集 / 项目结项，并把**报价与结项接入审批引擎**。
> 架构与红线见 [`docs/model-center-architecture.md`](model-center-architecture.md)。
> **新增端点；既有端点的路径与权限码不变**，只有报价的 `submit` / `approve` / `reject` 三条边改由审批引擎驱动。

### 1. 报价：三条边改 engine-bound + 新增提交端点

| 端点 | 权限 | 说明 |
| --- | --- | --- |
| `POST /project/quotes/{qid}/submit`（**新增**） | `project:quote:submit` | `registry.submit_flow("project_quote", …)`；`pass_through=False` → 未配置启用的流程定义时**直接报错**（不允许人工直通） |

- 报价状态机 `prj_quote` 的 `submit` / `approve` / `reject` 三条边 `engine_bound=True`：
  人工调 `POST /project/quotes/{qid}/transition` 报 **`67007`**，`GET …/transitions` **不再输出它们**。
  仍可人工走的边只剩 `revise`（`rejected → draft`，`project:quote:edit`）与 `void`（`approved → void`，`project:quote:void`）。
- **SoD「编制人不得自批」的位置从边守卫挪到审批钩子** `project/flow_handlers.py::on_quote_approved`
  （`registry.apply_result` **裸调用钩子** → 钩子抛 `99105` 即整笔审批回滚，fail-closed）。
  判定发生在**审批时**、不是提交时。
- 报价**导出**改为按 `request.query_params` 过滤（与列表同一套检索协议），此前放请求体的筛选条件被静默忽略。

### 2. 项目评审 `/project/reviews`（新表 `prj_review` + `prj_review_item`）

| 端点 | 权限 |
| --- | --- |
| `GET /project/reviews` | `project:review:list` |
| `GET /project/reviews/counts`（**声明在 `/{rid}` 之前**） | `project:review:list` |
| `GET /project/reviews/{rid}` → 轮次 + `items:[ReviewItem]` | `project:review:list` |
| `POST /project/reviews`（201） | `project:review:create` |
| `PUT /project/reviews/{rid}` | `project:review:edit` |
| `DELETE /project/reviews/{rid}`（**仅未关闭**；级联带意见进回收站） | `project:review:delete` |
| `GET /project/reviews/{rid}/transitions` · `POST /project/reviews/{rid}/transition` | 任一边权限或 `project:review:transition` |
| `POST /project/reviews/{rid}/items`（201） | `project:reviewItem:create` |
| `PUT /project/review-items/{iid}` | `project:reviewItem:edit` |
| `DELETE /project/review-items/{iid}` | `project:reviewItem:delete` |
| `POST /project/review-items/{iid}/close`（**必须填 `closeEvidence`**） | `project:reviewItem:close` |
| `POST /project/review-items/{iid}/reopen` | `project:reviewItem:close` |

- 列表检索：`q` → `project_no / title / participants / revision`；`filters[status|conclusion|project_id|wbs_code]`；
  `range[review_date|create_time]`；`sort` 白名单 `id / round_no / review_date / status / create_time / update_time`。
- 入参 `ReviewIn`：`projectId` `roundNo`（≥1）`revision` `title` `wbsCode` `reviewDate` `participants` `conclusion`（默认 `pending`）`remark` `version`。
  **`status` 不接受入参** —— 轮次建出来就是 `open`，关闭只能走 `close` 边。
  同一项目同轮次唯一（重复 → `99113`）。
- 出参：`id` `projectId` `projectNo` `roundNo` `revision` `title` `wbsCode` `reviewDate` `participants` `conclusion`
  `status` `statusText` `remark` `closedAt` `closedBy` `closedByName` `itemCount` `openItemCount` `version`
  `createTime` `updateTime`（详情另带 `items`）。
- 状态机 `prj_review`：`open → closed`，只有 `close` 一条边（`project:review:close`），**带守卫「无未关闭意见」**
  （不满足 → `99113`）；关闭时写 `closed_at / closed_by / closed_by_name`。
- 评审意见 `open / closed`（**不走状态机**，独立端点）：`close` 必须给 `closeEvidence`（`ReviewItemCloseIn`，`min_length=1`）；
  **已关闭的轮次即证据** —— 改 / 删轮次、新增意见、重新打开意见一律 `99113`。
- 评审**不是审批单据**（不进审批引擎）：前端新建 / 编辑只有「保存」一个按钮。

### 3. WBS 排期 / 自动单据 / 进度（`project/gantt.py` · `project/autodocs.py` · `project/wbs_router.py`）

| 端点 | 权限 | 出参 |
| --- | --- | --- |
| `POST /project/projects/{pid}/apply-template` | `project:template:apply` | 甘特数据（`gantt_data`）+ `applied{created, updated, tasksCreated, totalDays, compressRounds, stretched, spanDays}` |
| `POST /project/projects/{pid}/autodocs` | `project:template:autodoc` | `{items:[{docType, wbsCode, status, docNo}], total}` |
| `POST /project/project-tasks/{tid}/progress` | `project:progress:edit` | `{log, task:{id, progress, status, actualDate}, projectProgress}` |
| `GET /project/project-tasks/{tid}/progress-logs` | `project:list` | `{items:[ProgressLog], total}`（倒序） |

- `ApplyTemplateIn`：`templateCode` `replace`（默认 `false`）`createTasks`（默认 `true`）。
  **已有 WBS 且未传 `replace` → `99121`**（不悄悄抹掉现场进度）；`replace=True` 只重排日期与模板属性，
  **不动已有行的进度 / 状态 / 负责人 / 关联任务**。
- 排期算法：固定工期优先 → 柔性按权重分摊 → **最多压缩 3 轮** → 前推 `ES = max(前置 EF) + 1` →
  跨度短于窗口时拉伸一次。
- `AutoDocsIn`：`wbsCodes` `docTypes`（均默认空 = 全量）。
  **显式 `docTypes` 会覆盖每行自己的 `auto_docs` 声明**；构造器由单据所属域登记，
  **未登记的类型返回 `status='pending'` 而不报错**（批次落地顺序不该让端点 500）；**幂等靠构造器 `exists`**。
  `status ∈ created | skipped | pending`。
- `ProgressIn`：`progress`（0–100）`note` `actualDate`；写 `prj_task_progress_log`（`progressBefore/After`）+ 更新甘特行 + 回算项目进度。

### 4. 成本归集台账 `/project/costs`（新表 `prj_cost_ledger`）

| 端点 | 权限 |
| --- | --- |
| `GET /project/costs` | `project:cost:list` |
| `GET /project/costs/summary?projectId=`（**声明在 `/{cid}` 之前**） | `project:cost:list` |
| `GET /project/costs/{cid}` | `project:cost:list` |
| `POST /project/costs`（201） | `project:cost:create` |
| `PUT /project/costs/{cid}` | `project:cost:edit` |
| `DELETE /project/costs/{cid}` | `project:cost:delete` |
| `POST /project/costs/export` | `project:cost:export` |

- 列表检索：`q` → `project_no / wbs_code / source_no / note`；`filters[project_id|cost_type|source_type|period|wbs_code]`；
  `range[create_time|period]`；`sort` 白名单 `id / amount / period / cost_type / source_type / create_time / update_time`。
  **成本表没有 `status` 列** —— 前端不下发 `status`。
- 入参 `CostIn`：`projectId` `wbsCode` `costType` `amount`（>0）`period`（`YYYY-MM`）`sourceNo` `note` `version`。
  新建行的 `source_type` 固定为 `manual`。
- **只有 `source_type='manual'` 的行可人工改删**（否则 `99117`）；出参 `editable` 直接告诉前端能不能给按钮。
- 汇总 `{byType, bySource, baseline, actual, total}` + `projectId / projectNo`：
  `baseline` = `source_type='quote'`（报价基线），`actual` = 其余来源。
- 成本**永不与 `fin_settlement` 合并**（成本是内部口径，结算单是对客户口径）。

### 5. 项目结项 `/project/closures`（新表 `prj_closure`）

| 端点 | 权限 |
| --- | --- |
| `GET /project/closures` | `project:closure:list` |
| `GET /project/closures/counts`（**声明在 `/{cid}` 之前**） | `project:closure:list` |
| `GET /project/closures/gates?projectId=`（**声明在 `/{cid}` 之前**） | `project:closure:list` |
| `GET /project/closures/{cid}` → 单据 + `gates` | `project:closure:list` |
| `POST /project/closures`（201） | `project:closure:create` |
| `PUT /project/closures/{cid}` | `project:closure:edit` |
| `DELETE /project/closures/{cid}` | `project:closure:delete` |
| `POST /project/closures/{cid}/submit` | `project:closure:submit` |
| `GET /project/closures/{cid}/transitions` · `POST /project/closures/{cid}/transition` | 任一边权限或 `project:closure:transition` |

- 入参 `ClosureIn`：`projectId` `closeDate` `archiveList` `finalRevision` `remark` `version`。
  **`status` 不接受入参**（建出来就是 `docs_ready`）；唯一键 `(project_id, deleted)` = 一个项目同时只有一张生效结项单。
- 出参：`id` `projectId` `projectNo` `closeDate` `archiveList` `costSummary`（JSON 文本快照）`finalRevision`
  `status` `statusText` `flowInstanceId` `rejectReason` `remark` `archivedAt` `archivedBy` `archivedByName`
  `version` `createTime` `updateTime`。
- **结项门禁注册表** `project/gates.py`：`register_gate(code, fn)` / `evaluate_gates` / `blocked_gates`（**只读**）。
  门禁由**数据所属批次注册**，本批内置 `wbs_done`（**无 WBS 行 = 未通过**，`3 / 12 行未完成` 这类 `detail` 直接给前端）
  与 `review_closed`；**未注册的门禁不出现在出参里**（没有数据 ≠ 已通过）。
  出参 `[{code, label, passed, detail}]`，汇总 `{projectId, projectNo, items, passed, blocked}`。
- `submit` **先过门禁（`99119`，消息里列出卡在哪一道）**，再 `registry.submit_flow("mc_project_closure", …)`；
  `pass_through=False` → 未配置启用的流程定义时直接报错。
- 状态机 `prj_closure`：`docs_ready → approving → archived`，`approving → docs_ready`（驳回 / 撤回）。
  **三条边全部 engine-bound** → `GET …/transitions` **恒为空**，`POST …/transition` **必然 `67007`**
  （保留它是为了让「绕过审批」有明确报错，而不是找不到端点）。
- 审批通过后落 `close_date / archived_at / archived_by / costSummary` **快照**并把项目推进到 `closed`；
  只有 `docs_ready` 可改删（`99120`）。

### 6. 新增流程绑定（`approval/registry.py::BINDINGS` 19 → 21）

| biz_type | definition_code | 要点 |
| --- | --- | --- |
| `project_quote` | `project_quote_approve` | `submit_from=("draft","rejected")` · `withdrawn_status="draft"` · **`pass_through=False`** · `submit_perm=project:quote:submit` · `doc_no_field="version_no"` · `on_approved=app.modules.project.flow_handlers:on_quote_approved` |
| `mc_project_closure` | `mc_closure_approve` | `submit_from=("docs_ready",)` · `approved_status="archived"` · `rejected_status = withdrawn_status = "docs_ready"` · **`pass_through=False`** · `submit_perm=project:closure:submit` · `on_approved=…:on_closure_approved` |

两个流程定义随种子落库（各 2 级顺序审批），否则功能开箱即不可用。

### 7. 新错误码（双侧已登记）

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `99112` | `PROJECT_REVIEW_NOT_FOUND` | 评审轮次不存在 |
| `99113` | `PROJECT_REVIEW_INVALID_STATE` | 当前评审状态不允许该操作（含「意见未关闭不得关闭轮次」） |
| `99114` | `PROJECT_REVIEW_ITEM_NOT_FOUND` | 评审意见不存在 |
| `99115` | `PROJECT_PROGRESS_INVALID` | 进度取值不合法 |
| `99116` | `PROJECT_COST_NOT_FOUND` | 成本记录不存在 |
| `99117` | `PROJECT_COST_INVALID` | 成本数据不合法（含「非人工行不可改删」） |
| `99118` | `PROJECT_CLOSURE_NOT_FOUND` | 结项单不存在 |
| `99119` | `PROJECT_CLOSURE_GATE_BLOCKED` | 结项门禁未通过 |
| `99120` | `PROJECT_CLOSURE_INVALID_STATE` | 当前结项状态不允许该操作 |
| `99121` | `PROJECT_TEMPLATE_APPLY_INVALID` | 套用工艺模板的数据不合法（含「已有 WBS 且未传 replace」） |

### 8. 迁移

`nv2b3c4d5e6_mc_project_core.py`（0.35.0 时的 head，`down_revision = nu2b3c4d5e6_mc_master_data`，手写；
**0.36.0 起 head 变为 `nw2b3c4d5e6_mc_digitalasset_mes`**）：
`prj_review` · `prj_review_item` · `prj_task_progress_log` · `prj_cost_ledger` · `prj_closure`。
5 张表全部登记进 `maintenance/service.py::_PURGE_TABLES`（子表在前）与 `recycle.py::DELETED_AS_ID_TABLES`
（`prj_review` `(project_id, round_no, deleted)`、`prj_closure` `(project_id, deleted)`）。

## 0.36.0 模型中心数模资产与 MES 执行（S3）

> 塑车云脑功能规格在 bizSys 内**原生重建**的第 3 批 / 共 6 批：**数模资产与 CAM（3 类）+ MES 执行（8 类）**。
> 11 张新表 · 11 条状态机 · 16 条事件联动 · 10 个新错误码 · 1 条新流程绑定 · 11 个前端列表页。
> 架构与红线见 [`docs/model-center-architecture.md`](model-center-architecture.md)。

### 1. 落库（迁移 `nw2b3c4d5e6_mc_digitalasset_mes`，**当前 head**，`down_revision = nv2b3c4d5e6_mc_project_core`，手写）

**只建表、不扩列**。三个共性口径：

- **不建外键**：对项目 / 物料 / 人员 / 供应商 / 数模的引用全是**字符串软引用**（`project_no` / `part_no` /
  `asset_id` / `supplier` / `machine_id`），存在性由**写入时校验**（`modelcenter/refs.py::check_ref`）。
  加外键会把回收站彻底删除与「一键清空」的顺序绑死 —— 与 0.32.0 资源引用同裁定。
- **TEXT 列不给 DEFAULT**：`change_content` / `affected_orders` / `oven_temp_curve` 等一律 `nullable=True` +
  应用层 `default=""`。
- **唯一键一律含 `deleted`**（软删写行自身 id，登记在 `recycle.py::DELETED_AS_ID_TABLES`）→ 单号 / 牌号可复用。

| 表 | 单号 / 标识列 | 说明 |
| --- | --- | --- |
| `das_asset_file` | `asset_id` + `revision_no`（唯一键 `(asset_id, revision_no, deleted)`） | 数模资产的一个版本：源格式 / 文件大小 / SHA-256 校验和 / 父版本 / 变更原因 / 受影响刀路 / 是否加密 / 文件路径与文件名 |
| `das_cam_toolpath` | `toolpath_no`（**手填，不取号**） | CAM 刀路：数模码+版本 / 工装 / 机台 / 刀具 / 毛坯长度 / **行程·碰撞·过切三项校验** / 仿真时长 / 后处理版本 / NC 校验和 |
| `das_scan_check` | `scan_no`（`SM` 号） | 扫描回灌与偏差比对：扫描设备 / 最大偏差 / 点数 / 报告路径 / 检验人 / 结论 |
| `mes_clay_batch` | `clay_batch_no`（`CB`） | 油泥批次与工序报工：芯材 / 烘烤曲线 / 回收率 / 工序 / 人工工时 / CNC 工时 / 版本快照 / 影像留证 / 采集设备 |
| `mes_clay_material` | `material_grade`（**牌号手填**） | 油泥材料与回收台账：批号 / 在库量 / 回收率 / 供应商 / 入库日期 |
| `mes_work_order` | `work_order_no`（`WO`） | 工单执行与报工：零件号+版本 / 工序号 / 工位 / 操作工 / 机台 / 程序号 / NC 校验和 / 刀具 / 数模码+版本 / 开工·完工时间 / 合格·报废数 / 异常标记 / 暂停原因 / **首件判定** |
| `mes_change_request` | `change_no`（`ECR`） | 工程变更（**接审批引擎**）：来源 / 内容 / 范围 / 风险等级 / 影响关键特性 / FMEA 引用 / 审批路径 / 受影响订单 / 变更后评审天数 / `flow_instance_id` / 驳回原因 |
| `mes_am_job` | `am_job_no`（`AM`） | 增材制造：工艺类型 / 切片文件+版本 / 材料牌号+批号 / 收缩补偿 / 摆放方向 / 后处理 / 结果 |
| `mes_coat_job` | `coat_job_no`（`CJ`） | 喷涂烘烤：色号 / 膜厚 / 烘烤曲线 / 固化放行 / **喷涂放行单** / 操作工 |
| `mes_kitting` | `kitting_no`（`KT`） | 齐套检查：计划号 / 缺件清单 / 检查人 / 检查日期 |
| `mes_outsourcing` | `order_no`（`OS`） | 外协加工与验收：供应商 / 零件号+版本 / 内容 / 数量 / 单价 / 承诺交期 / **来料检验结论** |

### 2. 端点：11 类单据的「台账九件套」

11 类单据的 HTTP 形状完全同构，由 `modelcenter/ledger.py::register_routes(router, lg)` 统一装配
（**只做 HTTP 装配**：取号 / 唯一键 / 引用校验 / 删除保护由各域 `service.py` 的显式函数提供，
状态机由各域 `flows.py` 提供，联动在 `modelcenter/wiring.py`）。**静态路径一律声明在 `/{rid}` 之前**。

```
GET    {path}                     列表（q + filters[...] / range[...] / sort）
GET    {path}/counts              状态页签计数（{all, <状态>: n}，all 永远在最左）
GET    {path}/meta                表单元数据 {flow, states:[{value,label}], options:{列名:{码:中文}}, fields:[{key,label,kind,required,ref,maxLen,options}]}
POST   {path}/export              按当前查询串导出 xlsx
POST   {path}                     新建（201）
GET    {path}/{rid}               详情
PUT    {path}/{rid}               编辑（**不允许改 status** —— 状态只走流转；锁定态不可编辑）
DELETE {path}/{rid}               软删进回收站（`recycle.soft_delete`）
GET    {path}/{rid}/transitions   当前可走的边（入口权限 = 全部边权限 + `<前缀>:transition` 任一）
POST   {path}/{rid}/transition    人工流转（body `TransitionIn{action, values}`）
```

| 资源 | `{path}` | 权限前缀 | 编辑锁定态 |
| --- | --- | --- | --- |
| 数模资产 | `/digitalasset/asset-files` | `digitalasset:assetFile` | `frozen` · `void` |
| CAM 刀路 | `/digitalasset/cam-toolpaths` | `digitalasset:toolpath` | `released` · `void` |
| 扫描比对 | `/digitalasset/scan-checks` | `digitalasset:scan` | `done` |
| 油泥批次 | `/mes/clay-batches` | `mes:clayBatch` | `done` · `frozen` |
| 油泥材料 | `/mes/clay-materials` | `mes:clayMaterial` | `disabled` |
| 工单 | `/mes/work-orders` | `mes:workOrder` | `done` · `frozen` |
| 工程变更 | `/mes/change-requests` | `mes:changeRequest` | `approving` · `approved` · `closed` |
| 增材制造 | `/mes/am-jobs` | `mes:amJob` | `done` · `frozen` |
| 喷涂烘烤 | `/mes/coat-jobs` | `mes:coatJob` | `done` |
| 齐套检查 | `/mes/kittings` | `mes:kitting` | — |
| 外协加工 | `/mes/outsourcings` | `mes:outsourcing` | `accepted` |

**出参**统一为 `id / status / statusText / version / createTime / updateTime` + 各表业务列（camelCase）。
**取号口径**：`asset_id` 不传自动取 `AF` 号、**编辑时允许改**（带唯一性校验）；`toolpath_no` 与
`material_grade` **手填必填**；其余单号（`scan_no` / `clay_batch_no` / `work_order_no` / `change_no` /
`am_job_no` / `coat_job_no` / `kitting_no` / `order_no`）创建时自动取号、**更新时不允许改**（service 里 `values.pop`）。
取号走 `modelcenter/numbers.py::next_unique_no`：**逐号试探**（计数器落后于存量数据时最多跳 200 个已占用号）。

**字段校验口径**（`modelcenter/fieldspec.py`，11 类单据共用一套，避免抄 11 份漂移）：未知字段**直接拒**（不静默丢）；
必填缺失**一次性汇总**报一条（数字 `0` 算已填）；`select` 取值必须在选项内（`blocked` 里的选项服务端硬拒）；
`ref` 走 `refs.check_ref`（存在 + 不在阻断状态），`soft_ref` 只校验长度 ≤ 60 且无首尾空格。

**删除保护**：数模被刀路 / 扫描比对 / 增材任务 / 销毁单引用时禁删（`68002`）；工单被不合格品返修引用时禁删（`69002`）。
引用检查对**后续批次才落地的表**（`ehs_destroy_record` / `qms_nonconformity`）按「表不存在 → 跳过」降级，不因此 500。

### 3. 数模文件上传 / 下载

数模文件**不进 `sys_attachment`**（GB 级、且要保留版本链与校验和）：落 `uploads/digital_asset/`，
软删**不删盘**，回收站彻底删除时由 `recycle.register_purge_hook("das_asset_file", …)` 清盘；
`maintenance/service.py::_PURGE_UPLOAD_DIRS` 已登记 `digital_asset`（一键清空时一并清盘）。

| 端点 | 权限 | 口径 |
| --- | --- | --- |
| `POST /digitalasset/asset-files/upload` | `digitalasset:assetFile:edit` | multipart 字段用 **snake_case**（`file` / `asset_id` / `revision_no`）；**只允许草稿行**（已确认 / 已冻结的版本不许换文件）；扩展名白名单 `settings.digital_asset_allowed_ext`（igs/iges/catpart/catproduct/stp/step/stl/ply/pcd/xyz/zip/rar/7z）、上限 `settings.digital_asset_max_mb`（默认 2048MB，流式读、超限即中断并删半截文件）；回填 `file_path` / `file_name` / `file_size_mb` / `checksum_sha256`；**替换文件时旧文件不删盘**；写审计 `digitalasset_asset_file_upload` |
| `GET /digitalasset/asset-files/{rid}/download` | `digitalasset:assetFile:export` | 带归属鉴权；解析后的路径**必须落在数模目录内**（防 `../` 穿越）；`FileResponse` + `X-Content-Type-Options: nosniff`；未上传 / 文件已被清理 → `68004` |

### 4. 工程变更接审批引擎

- 新增 `FlowBinding`（`approval/registry.py::BINDINGS` 21 → **22**）：`biz_type="mc_change_request"` /
  `definition_code="mc_change_request_approve"` / `submit_perm=mes:changeRequest:submit` / **`pass_through=False`**。
- `POST /mes/change-requests/{rid}/submit`（`mes:changeRequest:submit`）：走 `registry.submit_flow`，**不允许人工直通**
  （未配置启用的流程定义直接报错）。出参补 `flowInstanceId`。
- 状态机 `mes_change_request` 的 `submit` / `approve` / `reject` 三条边 `engine_bound=True`
  → 人工 `POST …/transition` 一律 `67007`、`GET …/transitions` 不输出它们；人工边只剩 `revise`（退回修改）与 `close`（关闭变更）。
- **批准后的副作用挂在 `FlowBinding.on_approved` 上**（`mes/flow_handlers.py::on_change_approved`），
  **不走 `DocumentStatusChanged`**：`registry.apply_result` 发布事件用的 `biz_type` 是**绑定名** `mc_change_request`，
  与状态机 `flow.code = mes_change_request` 不是同一个键，订阅永远匹配不上。钩子抛异常 = 整笔审批回滚（fail-closed）。
  - 通过：同项目 `status ∈ {pending, in_progress}` 且未标记的工单打 `anomaly_flag='yes'`（重放不二次置标）+ 通知 `mc_pm` / `mc_equipment`。
  - 驳回：把审批意见写回 `reject_reason`。

### 5. 状态机（11 条，全部英文码 + `status_canon` 中文标签）

| flow.code | 状态 | 边（`action`: src → dst；`need` / guard） |
| --- | --- | --- |
| `das_asset_file` | `draft` `confirmed` `frozen` `void` | `confirm`: draft → confirmed（**need `file_path`**，未上传文件不能入链）· `freeze`: confirmed → frozen · `unfreeze`: frozen → confirmed · `void`: draft/confirmed → void |
| `das_cam_toolpath` | `draft` `verified` `released` `void` | `verify`: draft → verified（guard `toolpath_checks_passed`）· `release`: verified → released · `void`: draft/verified → void |
| `das_scan_check` | `pending` `comparing` `done` | `start`: pending → comparing · `complete`: comparing → done（**need `result`**） |
| `mes_clay_batch` | `in_progress` `done` `frozen` | `complete`: in_progress → done · `freeze`: in_progress/done → frozen · `unfreeze`: frozen → in_progress |
| `mes_clay_material` | `in_stock` `in_use` `recheck` `disabled` | `use`: in_stock → in_use · `recheck`: in_use → recheck · `pass`: recheck → in_stock（**need `recycle_rate`**）· `disable`: in_stock/in_use → disabled |
| `mes_work_order` | `pending` `in_progress` `done` `paused` `frozen` | `start`: pending → in_progress（need `start_time`，guard `calibration_valid`）· `complete`: in_progress → done（need `end_time` + `quantity_good`，guard `first_piece_judged`）· `pause` / `resume`（guard `calibration_valid`）· `freeze` / `unfreeze`（guard `calibration_valid`） |
| `mes_change_request` | `draft` `approving` `approved` `rejected` `closed` | `submit` / `approve` / `reject`（**engine-bound**）· `revise`: rejected → draft · `close`: approved → closed |
| `mes_am_job` | `queued` `printing` `post_process` `done` `frozen` | `start`: queued → printing · `post`: printing → post_process · `complete`: post_process → done · `freeze`: queued/printing → frozen |
| `mes_coat_job` | `pending` `spraying` `baking` `done` | `spray`: pending → spraying（need `spray_permit`，guard `spray_permit_passed`）· `bake`: spraying → baking · `complete`: baking → done（**need `cure_release`**） |
| `mes_kitting` | `shortage` `ready` | `confirm`: shortage → ready · `shortage`: ready → shortage |
| `mes_outsourcing` | `ordered` `processing` `returned` `accepted` | `start`: ordered → processing · `return`: processing → returned · `accept`: returned → accepted（**need `iqc_result`**） |

**守卫**（签名 `(db, obj, user, values) -> 拦截原因 | None`）：

- `digitalasset/guards.py::toolpath_checks_passed` —— 行程 / 碰撞 / 过切三项必须**都是 `pass`**
  （规格的按钮文案承诺了这件事但原实现只校验「填了没」，本仓把校验落地），否则 `68002`。
- `mes/guards.py::calibration_valid` —— 机台计量已超期禁止开工 / 复工 / 解冻（`69004`）；
  `ast_calibration` 由 S4 落表，**表不存在 / 列漂移时按「无校准数据」降级放行**（与产能看板的 SAVEPOINT 降级同口径）。
- `mes/guards.py::first_piece_judged` —— **首件未判定禁止完工**（超规格增强，已拍板）：`first_piece_result` 必须是
  `pass` / `fail`；**只看已落库的行**（判定不在完工边的 `need` 里，请求里带不算数 —— 要判定先走编辑接口）。
- `mes/guards.py::spray_permit_passed` —— 喷涂放行单必须是 `pass`（`need` 只保证填了，这里保证填的是通过）。

### 6. 事件联动（16 条，`modelcenter/wiring.py`）

统一挂在既有 `DocumentStatusChanged` 上，开关键 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`
（`settings/automation.py` 对 `registered_switches()` 做白名单校验，所以这里注册即可配置）。
**critical 口径：写库 = critical（失败回滚业务事务），纯通知 = 非 critical**（`publish` 已对非 critical 做 SAVEPOINT 隔离，**不要手写 SAVEPOINT**）。
**收件人按岗位（`mc_*` 角色）反查**，不按权限点；0.34.0 的种子只建角色、不建用户，管理员绑定人员前通知解析为空（刻意）。

| 事件 | critical | 联动 |
| --- | --- | --- |
| `das_asset_file` → `frozen` | 否 | 通知 `mc_cnc`「按冻结版本加工，别用旧程序」 |
| `das_asset_file` → `void` | 否 | 通知 `mc_equipment` 复核在用刀路 / 机台程序 |
| `das_cam_toolpath` → `verified` | 否 | 通知 `mc_cnc` 可下发 |
| `das_cam_toolpath` → `released` | **是** | 同 `nc_checksum` 且未判定的在制工单转「首件待判定」（`first_piece_result='pending'`，**重放不二次置标**）+ 通知 `mc_qc` |
| `das_scan_check` → `done` | 否 | 通知 `mc_qc` 比对结论 |
| `mes_clay_batch` → `done` | 否 | 通知 `mc_qc` 报工待检 + `mc_warehouse` 核对回收与在库 |
| `mes_clay_material` → `recheck` / `disabled` | 否 | 通知 `mc_qc` 出复检结论 / `mc_warehouse` 隔离停用牌号 |
| `mes_work_order` → `done` | **是** | 幂等写一条 **0 值人工成本行**（金额待核价，`prj_cost_ledger`，`source_type='work_order'`）+ 通知 `mc_qc` |
| `mes_work_order` → `paused` / `frozen` | 否 | `hold_reason` 为空时补兜底文案（这两条边没有 `need`） |
| `mes_am_job` → `done` | 否 | 通知 `mc_cnc` 安排后处理与装配 |
| `mes_coat_job` → `done` | 否 | 通知 `mc_qc` 外观与膜厚检验 |
| `mes_kitting` → `ready` | **是** | 按项目 `status='effective'` 的 BOM **批量建工单草稿**（判重 `(project_no, part_no)`；引用不到 `ast_item` 的子件行**跳过并计入清单**，不因此把齐套卡死）+ 通知 `mc_pm` |
| `mes_outsourcing` → `returned` | 否 | 生成来料检验草稿（构造器 `register_inspection_draft_builder` **未登记时降级为只发通知** —— `qms_inspection` 由 S4 落表，S3 不手写 INSERT）+ 通知 `mc_qc` |
| `mes_outsourcing` → `accepted` | **是** | 幂等写外协成本行（金额取单据 `price`，`source_type='outsourcing'`） |

成本行幂等靠**先查后插**（`prj_cost_ledger` 没有唯一索引），与 `project/service.py::write_quote_baseline` 同一口径；
找不到项目就静默跳过（外协 / 工单允许不挂项目），不因此回滚业务。

### 7. 新错误码（双侧已登记）

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `68001` | `DIGITAL_ASSET_NOT_FOUND` | 单据不存在或已删除 |
| `68002` | `DIGITAL_ASSET_INVALID_STATE` | 当前状态不允许该操作（含被引用禁删 / 刀路三项校验未通过） |
| `68003` | `DIGITAL_ASSET_REF_INVALID` | 引用的主数据不存在或处于不可引用状态 |
| `68004` | `DIGITAL_ASSET_FILE_INVALID` | 数模文件未上传 / 校验和不符 / 路径非法 / 超限 / 格式不支持 |
| `68005` | `DIGITAL_ASSET_DUPLICATE` | 唯一键冲突（资产码+版本号 / 刀路号） |
| `69001` | `MES_NOT_FOUND` | 单据不存在或已删除 |
| `69002` | `MES_INVALID_STATE` | 当前状态不允许该操作（含被引用禁删） |
| `69003` | `MES_REF_INVALID` | 引用的主数据不存在或处于不可引用状态 |
| `69004` | `MES_GUARD_BLOCKED` | 开工 / 完工 / 喷涂前置守卫未通过（计量超期 / 首件未判定 / 放行未通过） |
| `69005` | `MES_DUPLICATE` | 唯一键冲突（单号 / 材料牌号） |

### 8. 菜单与权限

菜单 `ModelCenter`（`menu.modelCenter`）→ `McDigitalAsset`（`menu.mcDigitalAsset`）/ `McMes`（`menu.mcMes`）→ 11 个叶子
（`menu.assetFiles` `menu.camToolpaths` `menu.scanChecks` `menu.clayBatches` `menu.clayMaterials` `menu.workOrders`
`menu.changeRequests` `menu.amJobs` `menu.coatJobs` `menu.kittings` `menu.outsourcings`）。
每个资源 6 个基础码 `:list :create :edit :delete :export :transition` + 边级码
（`digitalasset:assetFile:{confirm,freeze,void}` · `digitalasset:toolpath:{verify,release,void}` ·
`digitalasset:scan:{start,complete}` · `mes:clayBatch:{complete,freeze}` · `mes:clayMaterial:{use,recheck,disable}` ·
`mes:workOrder:{start,complete,pause,resume,freeze,unfreeze}` · `mes:changeRequest:{submit,approve,reject,revise,close}` ·
`mes:amJob:{start,post,complete,freeze}` · `mes:coatJob:{spray,bake,complete}` · `mes:kitting:{confirm,shortage}` ·
`mes:outsourcing:{start,return,accept}`）。**一个权限码只能挂一个菜单**（`perm_to_id`）。

### 9. 前端

- 共享件 `src/components/ledger/`：`LedgerPage.vue`（列表 + 状态页签 + 检索 + 新建/编辑抽屉 + 详情 + `TransitionBar` + 导出，
  由 `GET {path}/meta` 驱动字段与枚举）· `util.ts`（`toCamel` / `toSnake` / `statusTag`，**有单测**）· `options.ts`（`useLedgerOptions`）。
- 页面：`modules/digitalasset/pages/{AssetFileList,CamToolpathList,ScanCheckList}.vue` ·
  `modules/mes/pages/{ClayBatchList,ClayMaterialList,WorkOrderList,ChangeRequestList,AmJobList,CoatJobList,KittingList,OutsourcingList}.vue`；
  组件 `modules/digitalasset/components/AssetFileUpload.vue`（仅草稿版本可上传 / 替换）。
- i18n 新增 2 个命名空间（`digitalasset.json` / `mes.json`，**域名即根** → 运行时键 `mes.workOrder.action.start`，
  与后端 `Edge.label_key` 对齐）；命名空间 27 → **29**。

### 10. 测试

`tests/test_digitalasset.py` · `tests/test_mes.py` · `tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 16 个开关键）·
`tests/test_linkage_idempotent.py`（同一事件发两次不重复建单）· `frontend/src/components/ledger/util.test.ts`。

---

## 0.37.0 模型中心质量体系与资产运维（S4）

### 1. 落库（迁移 `nx2b3c4d5e6_mc_quality_asset`，**当前 head**，`down_revision = nw2b3c4d5e6_mc_digitalasset_mes`，手写）

12 张新表，**只建表、不扩列**；**不建外键**（引用全是字符串软引用，存在性由 `modelcenter/refs.py` 写入时校验）；
TEXT 列不给 DEFAULT；唯一键一律含 `deleted`。

| 表 | 单号 / 编码 | 唯一键 | 说明 |
| --- | --- | --- | --- |
| `qms_inspection` | `QC`（`inspection_type=iqc` 时 `IQC`，自动取号） | `(inspection_no, deleted)` | 检验单：来料 / 首件 / 过程 / 终检 / 三坐标；`report_id` 软引用 `rpt_report` |
| `qms_controlled_doc` | `doc_no` **手填** | `(doc_no, deleted)` | 受控文件：手册 / 程序 / 作业指导书 / 表单 / 记录 / 方针 + 保密等级 + 生效 / 到期日 + 发放范围 |
| `qms_nonconformity` | `NCR`（自动） | `(ncr_no, deleted)` | 不合格品：严重度 / 围堵 / 根因 / 处置 / 整改期限 / 验证结论 |
| `qms_capa` | `CAPA`（自动） | `(capa_no, deleted)` | 纠正预防措施：D1–D8 八段 + 验证 |
| `qms_internal_audit` | `IA`（自动） | `(audit_no, deleted)` | 内部审核：类型 / 范围 / 审核员 / 受审核方 / 发现项 / 不合格项 |
| `qms_kpi` | `kpi_code` **手填** | `(kpi_code, period, deleted)` | 质量 KPI：目标 / 实际 / 单位 / 责任人 |
| `ast_maint_order` | `MT`（自动） | `(order_no, deleted)` | 保养工单：保养 / 维修 / 大修 + 计划 / 开始 / 完成日期 + 费用 + 延迟原因 |
| `ast_calibration` | `calib_no` **手填**（证书号） | `(calib_no, deleted)` | 计量校准：受校器具 / 校准方式 / 机构 / 有效期至 / 周期 / 结论 |
| `ast_fixture` | `fixture_no` **手填** | `(fixture_no, deleted)` | 工装夹具：类型 / 适用零件 / 额定使用次数 / 已用次数 / 上次·下次验证 |
| `ast_software_license` | `license_no` **手填** | `(license_no, deleted)` | 软件许可：永久 / 订阅 / 试用 + 席位 + 到期日 + 绑定设备 |
| `ast_plate_log` | `plate_no` **手填** | `(plate_no, deleted)` | 铸铁平台：规格 / 精度等级 / 上次·下次检定 |
| `ast_turntable_job` | `TT`（自动） | `(job_no, deleted)` | 转台作业：项目 / 零件 / 关联工单 / 所用平台 / 转角 / 占用工时 |

登记口径：12 张全进 `recycle.py::DELETED_AS_ID_TABLES`；**11 张**进 `maintenance/service.py::_PURGE_TABLES`
（`qms_controlled_doc` **刻意不清空** —— 体系文件登记册是客户审厂与内审的证据，进 `RETAINED_AUDIT_TABLES` 与
`recycle.PURGE_PROTECTED_TABLES`；它不发号，不进清空清单不会造成单号计数器归零撞唯一键）。

### 2. 端点：12 类单据的「台账九件套」

全部由 `modelcenter/ledger.py::register_routes(router, lg)` 装配（与 0.36.0 同一处），**静态路径声明在 `/{rid}` 之前**：

```
GET    {path}                       列表（q / filters / range / sort / 分页）
GET    {path}/counts                状态页签计数（含 all）
GET    {path}/meta                  {flow, states, options, fields} —— 字段规格 + 枚举选项
POST   {path}/export                按**当前查询串**导出 xlsx
POST   {path}                       新建（201）
GET    {path}/{rid}                 详情
PUT    {path}/{rid}                 编辑
DELETE {path}/{rid}                 软删（走回收站；先查 locked_states，再 guard_delete）
GET    {path}/{rid}/transitions     可走的边（权限 → 缺 need 必填 → guard）
POST   {path}/{rid}/transition      流转（校验边 → 权限 → need → guard → 写状态 → publish）
```

| 域 | path | 权限前缀 | 锁定态（不可改 / 不可删） |
| --- | --- | --- | --- |
| quality | `/quality/inspections` | `quality:inspection` | `judged` |
| quality | `/quality/controlled-docs` | `quality:doc` | `approving` / `approved` / `void` |
| quality | `/quality/nonconformities` | `quality:ncr` | `closed` |
| quality | `/quality/capas` | `quality:capa` | `closed` |
| quality | `/quality/internal-audits` | `quality:audit` | `closed` |
| quality | `/quality/kpis` | `quality:kpi` | `confirmed` |
| asset | `/asset/maint-orders` | `asset:maintOrder` | `done` |
| asset | `/asset/calibrations` | `asset:calibration` | `void` |
| asset | `/asset/fixtures` | `asset:fixture` | `scrapped` |
| asset | `/asset/software-licenses` | `asset:softwareLicense` | `void` |
| asset | `/asset/plate-logs` | `asset:plateLog` | `disabled` |
| asset | `/asset/turntable-jobs` | `asset:turntableJob` | `done` |

额外端点：`POST /quality/controlled-docs/{rid}/submit`（`quality:doc:submit`）→ `registry.submit_flow`，
**不允许人工直通**（`pass_through=False`）。

### 3. 读时状态（库里没有列）

| 出参 | 取值 | 口径 |
| --- | --- | --- |
| `ast_calibration.statusHint` | `valid` / `due_soon` / `overdue` | 按 `valid_until` 现算，**30 天内** → `due_soon`（`DUE_SOON_DAYS = 30`） |
| `ast_software_license.statusHint` | `active` / `renew_due` / `expired` | 同上，按 `expire_date` |
| `ast_fixture.lifeRate` | `0`–`100+` 或 `null` | `used_count / life_uses × 100`；**`life_uses <= 0` → `null`**（不限次数） |
| `ast_fixture.lifeHint` | `ok` / `near_limit` / `over_limit` | `used >= life × 0.9` → `near_limit`（`LIFE_NEAR_RATIO = 0.9`） |

`ast_calibration.status` 只有 `active` / `void`（台账生命周期），**没有 `overdue`** —— 超期是读时算出来的，
重复 GET 不写库（`tests/test_status_hint.py::test_repeated_gets_do_not_write`）。

### 4. 受控文件接审批引擎

`registry.py::BINDINGS` 22 → **23**：`biz_type=mc_controlled_doc` / `definition_code=mc_controlled_doc_approve` /
`submit_from=("draft",)` / `approving_status=approving` / `approved_status=approved` /
`rejected_status=rejected` / `withdrawn_status=draft` / **`pass_through=False`** /
`on_approved=quality.flow_handlers:on_doc_approved`（**只补空**的 `approve_date`，不覆盖文控员已填的值）/
`on_rejected=quality.flow_handlers:on_doc_rejected`。
流程定义**随种子落库**（两级顺序审批），否则功能开箱即不可用。
`submit` / `approve` / `reject` 三条边 `engine_bound=True`：人工 `POST …/transition` 报 `67007`、
`GET …/transitions` 不输出它们；前端是独立的「提交审批」按钮。

### 5. 状态机（12 条，全部英文码 + `status_canon` 中文标签）

- 检验 `pending → inspecting → judged`（`start` / `judge` 需 `result` / `reopen`）
- 受控文件 `draft → approving → approved / rejected → draft`（三条 engine-bound）+ `approved → void`
- 不合格品 `open → analyzing → rectified → verified → closed`（`rectify` 需 `disposition`、`verify` 需 `verify_result`、`back` 退回分析）
- CAPA `open → analyzing → implemented → verified → closed`（`verify` 需 `verify_result`；**未验证通过不可结案**）
- 内审 `planned → auditing → reported → verified → closed`
- KPI `draft ⇄ confirmed`
- 保养工单 `pending → in_progress → done`（`complete` 需 `end_date`）+ `delay`（需 `delay_reason`）/ `resume`
- 校准 `active ⇄ void`
- 工装 `in_use → maintenance → in_use`（`verify`）+ `→ scrapped`（两条边）
- 软件许可 `active ⇄ void`
- 铸铁平台 `in_use → verified → in_use`（`verify`）+ `disable` / `enable`
- 转台作业 `pending → in_progress → done`

### 6. 事件联动（16 → 26，`modelcenter/wiring.py`）

新增 10 条，开关键仍统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`：

- **E09 检验判定且处置 ∈ {`return` 退货 / `concession` 让步接收 / `scrap` 报废} → 自动生成 NCR**（幂等：同来源单号已有 NCR 则跳过）；
- 外协回厂 → 来料检验草稿（`register_inspection_draft_builder` 由质量域的 `build_inspection_draft` 登记，0.36.0 的延后装配在此收口）；
- 质量与资产运维各单据的**状态通知**（按岗位 `notify_by_role` 反查；种子只建角色、不建用户，管理员绑定人员前解析为空 —— 刻意）。

**写库 = critical（失败回滚业务事务）、纯通知 = 非 critical**（`publish` 已对非 critical 做 SAVEPOINT 隔离，不要手写 SAVEPOINT）。

### 7. 新错误码（双侧已登记）

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `91001` | `QMS_NOT_FOUND` | 质量单据不存在或已删除 |
| `91002` | `QMS_INVALID_STATE` | 当前状态不允许该操作（含被引用禁删） |
| `91003` | `QMS_REF_INVALID` | 引用的主数据不存在或处于不可引用状态 |
| `91004` | `QMS_GUARD_BLOCKED` | 判定 / 验证 / 关闭前置守卫未通过 |
| `91005` | `QMS_DUPLICATE` | 唯一键冲突（单号 / 文件号 / KPI 编码+期间） |
| `97012` | `ASSET_MAINT_NOT_FOUND` | 资产运维单据不存在或已删除 |
| `97013` | `ASSET_MAINT_INVALID_STATE` | 当前状态不允许该操作（含被引用禁删） |
| `97014` | `ASSET_MAINT_REF_INVALID` | 引用的主数据不存在或处于不可引用状态 |
| `97015` | `ASSET_MAINT_GUARD_BLOCKED` | 保养 / 验证前置守卫未通过 |
| `97016` | `ASSET_MAINT_DUPLICATE` | 唯一键冲突（单号 / 证书号 / 工装号 / 许可号 / 平台号） |

### 8. 菜单与权限

- `ModelCenter`（`menu.modelCenter`）→ `McQuality`（`menu.mcQuality`）→ 6 个叶子：
  `menu.inspections` `menu.controlledDocs` `menu.nonconformities` `menu.capas` `menu.internalAudits` `menu.qualityKpis`
  （路径 `/modelcenter/inspections|controlled-docs|nonconformities|capas|internal-audits|quality-kpis`，componentKey `quality/<Name>`）。
- 「生产资源」→ `AssetMaint`（`menu.assetMaint`）→ 6 个叶子：
  `menu.maintOrders` `menu.calibrations` `menu.fixtures` `menu.softwareLicenses` `menu.plateLogs` `menu.turntableJobs`
  （路径 `/asset-maint/*`，componentKey `asset/<Name>`）。
- 每个资源 6 个基础码 `:list :create :edit :delete :export :transition` + 边级码
  （`quality:inspection:{start,judge}` · `quality:doc:{submit,approve,reject,revise,void}` ·
  `quality:ncr:{analyze,rectify,verify,close}` · `quality:capa:{analyze,implement,verify,close}` ·
  `quality:audit:{start,report,verify,close}` · `quality:kpi:confirm` · `asset:maintOrder:{start,complete,delay}` ·
  `asset:calibration:void` · `asset:fixture:{maintain,verify,scrap}` · `asset:softwareLicense:void` ·
  `asset:plateLog:{verify,disable}` · `asset:turntableJob:{start,complete}`）。
  **一个权限码只能挂一个菜单**（`perm_to_id`）。**本批已跑 `scripts/migrate_nav_zones.py`**。

### 9. 前端

- `src/api/quality.ts`（6 个 `createLedgerApi` + `submitControlledDoc`）· `src/api/asset.ts` 追加 6 个资产运维客户端。
- 页面：`modules/quality/pages/{InspectionList,ControlledDocList,NonconformityList,CapaList,InternalAuditList,QualityKpiList}.vue` ·
  `modules/asset/pages/{MaintOrderList,CalibrationList,FixtureList,SoftwareLicenseList,PlateLogList,TurntableJobList}.vue`。
- 组件：`modules/asset/components/{CalibDueBadge,LifeBar}.vue` · `modules/quality/components/{DispositionTag,Capa8dPanel}.vue`（8D 只读面板）。
- `components/ledger/LedgerPage.vue` 新增**列 `slot` 透传**：只对**显式声明 `slot`** 的列生效，既有 11 个页面行为不变；
  `components/ledger/options.ts` 新增 `label(col, code)` / `fmt(prop)`，把表格里的枚举码渲染成译文。
- i18n：新增命名空间 `quality.json`（**域名即根** → 运行时键 `quality.inspection.action.judge`，
  与后端 `Edge.label_key` 对齐），命名空间 29 → **30**；`asset.json` 追加 6 块；`menu.json` 追加 14 键。

### 10. 测试

`tests/test_quality.py` · `tests/test_asset_maint.py` · `tests/test_status_hint.py`
（4 个读时状态**只读不落库** + 校准超期拦截工单开工）· `tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 26 个开关键）。

## 0.38.0 模型中心 EHS / 交付发运 / 系统集成 / 门户项目进度（S5）

### 1. 落库（迁移 `ny2b3c4d5e6_mc_ehs_delivery_portal`，**当前 head**，`down_revision = nx2b3c4d5e6_mc_quality_asset`，手写）

9 张新表，**只建表、不扩列**；除 `prj_shipment.project_id → prj_project.id` 外**不建外键**
（引用全是字符串软引用，存在性由 `modelcenter/refs.py` / `ehs/service.py` 写入时校验）；
TEXT 列（`curve` / `reason` / `payload` / `result`）一律 `nullable=True`、不给 DEFAULT；唯一键一律含 `deleted`。

| 表 | 单号 / 编码 | 唯一键 | 说明 |
| --- | --- | --- | --- |
| `ehs_env_record` | `point_code` **手填**（不发号） | `(point_code, record_date, shift, deleted)` | 环境监测：点位 / 区域 / 区域等级 / 温湿度 / 气压 / 粉尘 / 噪声 / 照度 / 结论 / 记录人 |
| `ehs_oven_record` | `OV`（自动） | `(oven_record_no, deleted)` | 烘箱记录：烘箱编号 / 项目 / 零件 / 温度 / 时长 / 温度曲线 / 操作人 / 结论 |
| `ehs_chemical` | `chemical_code` **手填**（不发号） | `(chemical_code, deleted)` | 危化品：CAS / 类别 / 规格 / 存放位置 / 现存数量 / 安全库存 / MSDS / 有效期 / 责任人 |
| `ehs_waste_record` | `WR`（自动） | `(waste_no, deleted)` | 废弃物：类别 / 来源 / 项目 / 数量 / 暂存位置 / 处置方式 / 处置日期 / 处置人 |
| `ehs_energy_record` | `ER`（自动） | `(energy_no, deleted)` | 能耗：能源类别 / 项目 / 设备 / 统计期间 / 用量 / 表计编号 / 记录人 |
| `ehs_destroy_record` | `DS`（自动） | `(destroy_no, deleted)` | 数据与样件销毁：对象类型 / 对象引用 / 原因 / 方式 / 数量 / **见证人** / 执行人 / 销毁日期（**接审批引擎**） |
| `prj_shipment` | `FY`（自动） | `(shipment_no, deleted)` | 项目发运：项目 / WBS / 客户 / 计划·实际发运日 / 承运商 / 运单号 / 地址 / 联系人 / 数量 / 重量 / 件数 / 签收日 / 签收人 |
| `intg_link` | `link_key` **手填**（不发号） | `(link_key, deleted)` | 集成连接：系统 / 方向 / 端点 / 适配器就绪 / 最近同步时间；本期默认 `disabled` |
| `intg_job` | **不发号** | **无业务唯一键** | 集成任务：连接 / 方向 / 业务类型 / 业务单号 / 载荷 / 最大次数 / 已试次数 / 最近错误 / 结果 / 请求人 / 完成时间 |

登记口径：

- `recycle.py::DELETED_AS_ID_TABLES` **+8**（`intg_job` 没有唯一键，**刻意不登记**）；
- `recycle.py::PURGE_PROTECTED_TABLES` + `ehs_destroy_record` + `intg_job`；
- `maintenance/service.py::_PURGE_TABLES` **+8**，`ProjectShipment` **排在 `Project` 之前**（它对 `prj_project` 有真外键）；
- `ehs_destroy_record` 进 `maintenance/service.py::RETAINED_AUDIT_TABLES`（**不清空** —— 销毁留痕是合规证据；
  它发 `DS` 单号，取号走 `next_unique_no` 逐号试探，保留行不会让下次取号撞键）。

### 2. 新域 `app/modules/ehs/`（prefix `/ehs`）

文件：`__init__` · `models` · `service` · `router` · `flows` · `guards` · `flow_handlers`
—— **没有 `schemas.py`**：入参走 `modelcenter/fieldspec.py`，与 0.37.0 质量域同口径。

六类台账的九件套由 `modelcenter/ledger.py::register_routes(router, lg)` 装配（与 0.36.0 / 0.37.0 同一处），
**静态路径声明在 `/{rid}` 之前**；`POST /ehs/destroy-records/{rid}/submit` 声明在 `register_routes` **之前**。

| path | 权限前缀 | 状态机 | 锁定态（不可改 / 不可删） |
| --- | --- | --- | --- |
| `/ehs/env-records` | `ehs:env` | `pending ⇄ confirmed` | `confirmed` |
| `/ehs/oven-records` | `ehs:oven` | `pending ⇄ confirmed` | `confirmed` |
| `/ehs/chemicals` | `ehs:chemical` | `normal ⇄ disabled` | —— |
| `/ehs/waste-records` | `ehs:waste` | `recorded → stored → disposed` | `disposed` |
| `/ehs/energy-records` | `ehs:energy` | `pending ⇄ confirmed` | `confirmed` |
| `/ehs/destroy-records` | `ehs:destroy` | `draft → approving → approved / rejected → destroyed` | `approving` / `destroyed` |

边级码：`ehs:env:confirm` · `ehs:oven:confirm` · `ehs:energy:confirm` · `ehs:chemical:disable` ·
`ehs:waste:{store,dispose}` · `ehs:destroy:{submit,approve,reject,revise,execute}`。

`need` 必填：废弃物「入暂存间」需 `storage_location`、「处置」需 `dispose_method` + `dispose_date`；
销毁「执行销毁」需 `executor` + `destroy_date`。

**读时状态**：`ehs_chemical.statusHint = 'low'`（现存数量 < 安全库存）—— 库里**没有** `status_hint` 列，
状态列只有 `normal` / `disabled`，重复 GET 不写库。

### 3. 数据与样件销毁接审批引擎（`BINDINGS` 23 → **24**）

`biz_type=mc_destroy_record` / `definition_code=mc_destroy_approve` / `model_path=app.modules.ehs.models:DestroyRecord` /
`doc_no_field=destroy_no` / `submit_from=("draft",)` / `approving_status=approving` / `approved_status=approved` /
`rejected_status=rejected` / `withdrawn_status=draft` / **`pass_through=False`** /
`submit_perm=ehs:destroy:submit` / `on_approved=ehs.flow_handlers:on_destroy_approved` /
`on_rejected=ehs.flow_handlers:on_destroy_rejected`。

- `submit` / `approve` / `reject` 三条边 `engine_bound=True`：人工 `POST …/transition` 报 `67007`，
  `GET …/transitions` 不输出它们；前端是独立的「提交审批」按钮。
- **批准只是许可，实际销毁是人工边**：`approved → destroyed`（`execute`）带
  `ehs/guards.py::witness_required` 守卫 —— **只读已落库的 `witness`**（不在 `need` 里，
  请求里偷带 `witness` 不落库、不算数），缺则 `92004`。
- 驳回后走人工边「退回修改」（`rejected → draft`）再重新提交。
- 流程定义**随种子落库**（两级顺序审批），否则 `pass_through=False` 会让功能开箱即不可用。

### 4. 项目发运（`project/shipment_router.py` + `shipment_service.py`，prefix `/project` 同前缀分文件）

九件套 `/project/shipments`，权限前缀 `project:shipment`，锁定态 `signed` / `void`。
状态机 `pending → shipped → signed`，另有 `void`：

| 边 | need | 权限 |
| --- | --- | --- |
| `ship` 发运 | `ship_date` | `project:shipment:ship` |
| `sign` 客户签收 | `sign_date` + `signer` | `project:shipment:sign` |
| `void` 作废 | —— | `project:shipment:void` |

**不接审批引擎** —— 发运是对客户的交付动作，签收由客户 / 现场回填。

- 自动单据：`modelcenter/wiring.py::install()` 调
  `register_builder("shipment", exists=shipment_svc.shipment_exists, build=shipment_svc.build_shipment)`
  （`project/autodocs.py` 构造器注册表，未登记 → `pending` 而非 500）。
- **第三道结项门禁**：`project/gates.py` 现内置三道 —— `wbs_done` / `review_closed` / **`shipment_signed`**
  （项目下至少一张 `signed` 发运单；**没有发运单 = 未通过**）。`GET /project/closures/gates` 与结项提交的前置校验零改动。

### 5. 系统集成（`app/modules/integration/`，prefix `/integration`）

本批新增 `models` · `schemas` · `router`（`__init__` / `adapters` / `notifier` 是既有文件）
—— **不加 `service.py`**（保持该域既有例外）。适配器沿用既有 `adapters.py::ADAPTERS`（全部 `enabled=False`）。

```
GET    /integration/links            列表（integration:link:list）
GET    /integration/links/counts     状态页签计数（含 all）
GET    /integration/links/{lid}      详情
POST   /integration/links            新建（integration:link:create；link_key 创建后不可改）
PUT    /integration/links/{lid}      编辑（integration:link:edit；须回传 link_key 与 version 乐观锁）
DELETE /integration/links/{lid}      软删（integration:link:delete）
GET    /integration/jobs             列表（integration:job:list）
GET    /integration/jobs/counts      状态页签计数（含 all）
GET    /integration/jobs/{jid}       详情
POST   /integration/jobs             登记任务（integration:job:create，恒 queued）
POST   /integration/jobs/{jid}/retry 重试（integration:job:retry）
POST   /integration/jobs/{jid}/stub  人工标成功（integration:job:stub）
```

- **任务没有 DELETE**：任务是对外推送的留痕，失败原因本身就是要保留的东西。
- `retry` 只允许 `failed` / `queued` 且 `attempt < maxAttempts`；**失败也留痕**（先 `db.commit()` 再抛）。
- 本期**不真正对接**：适配器全部未启用（出参 `adapterReady=false`），连接默认 `disabled`，
  登记任务恒 `queued`，执行只发生在 `retry`；`stub` 结果里永远带 `{"stub": true}`（假成功可查）。
- 字典：`DIRECTIONS=(inbound, outbound, bidirectional)` · `LINK_STATUSES=(active, disabled)` ·
  `JOB_STATUSES=(queued, running, done, failed)`。
- 种子 `_seed_intg_links` 按 `link_key` 幂等，**不覆盖**管理员改过的 `status` / `endpoint`。

### 6. 门户「项目进度」（4 端点）

`portal/deps.py::require_partner_scope("project", code=PORTAL_PROJECT_SCOPE_DENIED)`；
账号 `perm_scope` 不含 `project`、或访问别人的项目一律 **`96009`**。

```
GET /portal/mc/projects                     本单位项目列表（{items, total}，门户侧不分页）
GET /portal/mc/projects/{pid}               项目详情
GET /portal/mc/projects/{pid}/milestones    里程碑（只回 milestone != 0 的门禁行）
GET /portal/mc/shipments?projectId=         发运单（排除 void）
```

一律按 `partner_user.customer_id` 过滤。出参是**白名单**：

- `_project_out` = `{id, projectNo, name, status, progress, startDate, endDate, currentRevision}`
  （**状态不下发中文标签**，前端按 `portal.portal.mc.projectStatus.*` 渲染）；
- `_milestone_out` = `{id, wbsCode, name, phase, startDate, endDate, actualDate, progress, status}`;
- `_shipment_out` = 18 键（含 `status` / `statusText`）。

**报价 / 工时 / 成本 / 费率 / 内部评审 / 客户与供应商主数据 / `mes_*` / `ehs_*` 永不下发**；
门户 token 打内部接口必须 401（`tests/test_portal_scope.py` 断言）。
4 个菜单行（`PortalMcProjects` / `PortalMcProjectDetail` / `PortalMcMilestones` / `PortalMcShipments`）
在 `init_data.py::HIDDEN_MENUS`（`visible=0`，只承载权限点；门户权限走 `partner_user.perm_scope`）。

### 7. 事件联动（26 → **29**，`modelcenter/wiring.py`，全部**非 critical**）

开关键仍统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`：

- `prj_shipment → signed`：提醒 PM 可以提结项；
- `ehs_waste_record → disposed`：处置通知；
- `ehs_destroy_record → destroyed`：销毁执行通知。

通知类联动**一律 `critical=False`**（`publish` 已对非 critical 做 SAVEPOINT 隔离，不要手写 SAVEPOINT）——
通知失败不该回滚已经发生的业务动作。

### 8. 新错误码（双侧已登记）

| 码 | 常量 | 含义 |
| --- | --- | --- |
| `92001` | `EHS_NOT_FOUND` | EHS 单据不存在或已删除 |
| `92002` | `EHS_INVALID_STATE` | 当前状态不允许该操作（含被引用禁删） |
| `92003` | `EHS_REF_INVALID` | 引用的主数据不存在或处于不可引用状态 |
| `92004` | `EHS_GUARD_BLOCKED` | 守卫未通过（销毁缺见证人等） |
| `92005` | `EHS_DUPLICATE` | 唯一键冲突（单号 / 点位码+日期+班次 / 危化品编码） |
| `93001` | `INTG_NOT_FOUND` | 集成连接 / 任务不存在或已删除 |
| `93002` | `INTG_INVALID_STATE` | 当前状态不允许该操作（如任务重试条件不满足） |
| `99122` | `PROJECT_SHIPMENT_NOT_FOUND` | 发运单不存在或已删除 |
| `99123` | `PROJECT_SHIPMENT_INVALID_STATE` | 当前状态不允许该操作 |
| `99124` | `PROJECT_SHIPMENT_DUPLICATE` | 发运单号冲突 |
| `96009` | `PORTAL_PROJECT_SCOPE_DENIED` | 门户账号无 `project` 范围或访问他人项目 |

### 9. 菜单与权限

- `ModelCenter` → `McEhs`（`menu.mcEhs`）→ 6 个叶子：`menu.envRecords` `menu.ovenRecords` `menu.chemicals`
  `menu.wasteRecords` `menu.energyRecords` `menu.destroyRecords`。
- `ModelCenter` → `McDelivery`（`menu.mcDelivery`）→ `menu.shipments`。
- `ModelCenter` → `McIntegration`（`menu.mcIntegration`）→ `menu.intgLinks`（`integration:link:*`）·
  `menu.intgJobs`（`integration:job:{list,create,retry,stub}`）。
- **一个权限码只能挂一个菜单**（`perm_to_id`）。**本批已跑 `scripts/migrate_nav_zones.py`**。

### 10. 前端

- API：`src/api/ehs.ts`（6 个台账客户端 + 销毁提交审批）· `src/api/integration.ts`（手写，连接 / 任务）·
  `src/api/project.ts` 追加 `shipmentApi` · `src/api/portal.ts` 追加 4 个 mc 函数。
- 内部页面：`modules/ehs/pages/*`（6 个）· `modules/project/pages/ShipmentList.vue` ·
  `modules/integration/pages/{LinkList,IntegrationList}.vue`（全部走 `LedgerPage`）。
- 门户页面：`modules/portal/pages/{McProjectList,McProjectDetail,McShipmentList}.vue` + `/portal` 子路由 +
  `hasScope('project')` 导航（`PortalLayout.vue` 桌面顶栏 + `PortalMobileDock.vue` 移动 Dock）。
  门户侧**不用** `ListTable` / `useListPage`（信封是 `{items, total}`，无 page/size）。
- i18n：新增命名空间 `ehs.json` / `integration.json`（30 → **32**）+ `project.json` 的 `shipment` 块 +
  `portal.json` 的 `mc` 块 + `menu.json` 追加 16 键。**状态 / 动作译文与后端 `Edge.label` / `STATE_LABELS` 逐字一致**
  （`TransitionBar` 优先用前端 `labelKey`，两份真相会让按钮文案与后端口径不一致）。
- `components/ledger/util.ts::statusTag` 与 `components/common/StatusTag.vue` 扩色：
  `failed` → danger；`disposed` / `destroyed` / `normal` / `signed` → success；
  `pending` / `shipped` / `recorded` / `stored` / `running` → warning。

### 11. 测试

`tests/test_ehs.py` · `tests/test_integration.py` · `tests/test_destroy_flow.py`（销毁走审批 + 见证人守卫）·
`tests/test_portal_scope.py`（范围 + 跨客户越权 `96009` + 门户 token 打内部端点 401）·
`tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 29 个开关键）。

## 0.39.0 模型中心平台能力（S6，六批收官）

### 1. 落库（迁移 `nz2b3c4d5e6_mc_scan_log`，**当前 head**，`down_revision = ny2b3c4d5e6_mc_ehs_delivery_portal`，手写）

**只建一张表、不扩列**：`mc_scan_log` —— 每日调度扫描的发现留痕，继承 `AppendOnlyModel`
（**无** `deleted` / `version` / `update_*` 列；接口层**刻意不提供** PUT / PATCH / DELETE）。

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | BigInteger PK | 主键 |
| `create_time` | DateTime | 写入时间（`server_default now()`） |
| `kind` | String(32) | `calibration_due` / `license_due` / `loan_overdue` / `maint_delayed` / `capa_overdue` / `doc_due` |
| `ref_table` / `ref_no` / `ref_id` | String(64) / String(64) / BigInteger | 跨域软引用（**不建外键** —— 加外键会把「一键清空」与回收站彻底删除的顺序绑死） |
| `due_date` | Date | 到期 / 计划日期（**幂等键之一**） |
| `severity` | String(16) | `warn` 临期 / `critical` 已逾期 |
| `title` / `detail` | String(255) / Text | 发现标题 / 详情（TEXT 列 `nullable=True`，**不给 DEFAULT**） |
| `scan_date` | Date | 扫描日 |

- 唯一键 `uq_mc_scan_log_key (kind, ref_no, due_date)`；索引 `ix_mc_scan_log_{kind,ref_no,due_date,scan_date}`。
- 登记口径：`recycle.PURGE_PROTECTED_TABLES` + `maintenance.RETAINED_AUDIT_TABLES`，
  **不进** `_PURGE_TABLES`（发现留痕是合规证据；它不发号，不会让下次取号撞键），
  **不进** `DELETED_AS_ID_TABLES`（没有 `deleted` 列）。

### 2. 六类扫描与「现算风险」两套口径（`modelcenter/scan.py`）

| kind | 中文（服务端下发 `kindText`） | 源表 | 判定 | severity |
| --- | --- | --- | --- | --- |
| `calibration_due` | 校准到期 | `ast_calibration` | `active` 且 `valid_until ≤ 今天 + 30 天` | 过期 `critical` / 临期 `warn` |
| `license_due` | 许可到期 | `ast_software_license` | `active` 且 `expire_date ≤ 今天 + 30 天` | 到期 `critical` / 临期 `warn` |
| `loan_overdue` | 借出逾期 | `ast_prototype_loan` | `borrowed` 且 `due_date < 今天` | 恒 `critical` |
| `maint_delayed` | 保养延迟 | `ast_maint_order` | `pending` / `in_progress` 且 `plan_date < 今天` | 恒 `critical` |
| `capa_overdue` | CAPA 逾期 | `qms_capa` | 未 `closed` 且 `due_date < 今天` | 恒 `critical` |
| `doc_due` | 文件到期 | `qms_controlled_doc` | `approved` 且 `expire_date ≤ 今天 + 30 天` | 到期 `critical` / 临期 `warn` |

`WARN_DAYS = 30`。**两条口径别混**：

- `run_scan` 写留痕（回答「什么时候发现过」）；`live_counts` **现算**当前风险（回答「现在还有没有风险」）。
  四类两边同一集合，**只有保养工单不同** —— 扫描只查「还没被标记」的，`live_counts` 还把
  已经标记 `delayed` 的算进去。
- 校准 / 许可 / 受控文件的有效期状态一律**读时算**（`statusHint`），扫描**不改它们的状态**。

**落库副作用只有两处**（都是扩列时就声明「每日扫描落库」的列）：
`ast_prototype_loan.overdue`（对全部未软删行重算，改期 / 归还后标记自动清掉）；
`ast_maint_order.status → delayed`（补兜底 `delay_reason`、发 `DocumentStatusChanged` ——
所以本模块**不再**为 `maint_delayed` 单独发通知，否则同一发现通知两遍）。

幂等：「先查后插 + 唯一键冲突回滚到 SAVEPOINT」，并发下也不会写两行、更不会让 `IntegrityError` 毒化外层事务。
通知按岗位（`mc_equipment` / `mc_qc` / `mc_warehouse`，真源 `init_data.py::MC_ROLE_GRANTS`）**一类一条汇总**，不逐条刷屏；
跳转链接由 `KIND_LINKS` 给出。`run_scan` **不 commit**（调度器 / router 提交）。

### 3. 调度器（`modelcenter/scheduler.py`，五条口径与备份调度一致）

`main.py` lifespan 改为 `try/finally` 启停**两个**调度器（备份 + 模型中心扫描）；`start()` 吞异常，**失败不影响主服务**。

1. cron **08:00** 本地时区，`BackgroundScheduler(daemon=True)`，`JOB_ID = mc_daily_scan`；
2. Redis 日锁 `mc:scan:daily:{YYYYMMDD}`（TTL 24h）—— **Redis 不可用即拒绝执行（fail-closed）**；
   单实例开发态复用**同一个** `BACKUP_ALLOW_NO_LOCK` 放行，不另造开关；
3. **失败释放锁**（否则当天不再重试）；
4. **失败必须告警**：`logger.critical` + 独立 session 写一条 `sys_audit_log`（`mc_daily_scan_failed`，扫描事务回滚不影响告警留痕）；
5. 手动触发 `POST /modelcenter/qc/scan` **不抢日锁**（日锁语义是「当天已自动跑过」），靠唯一键保证不写两行。

### 4. 端点清单（`modelcenter/router.py`，prefix `/modelcenter`；0.39.0 十三端点，0.78.0 增 `/related`）

**本 router 没有任何 `/{id}` 路径参数**，不存在「静态路径被路径参数吃掉」的顺序坑。

| 端点 | 权限 | 出参要点 |
| --- | --- | --- |
| `GET /modelcenter/ping` | 仅登录 | 平台自检 |
| `GET /modelcenter/flows` | 仅登录 | `{items}` 已注册状态机清单（诊断用，不含业务数据） |
| `GET /modelcenter/bi/summary` | `modelcenter:bi:view` | `{asOf, project, workOrder, quality, asset, delivery, cost, scan}` |
| `GET /modelcenter/bi/cost?projectId=` | `modelcenter:bi:view` | `{caliber, caliberEn, items, byPeriod, total, costTypes, costSources}` |
| `POST /modelcenter/bi/cost/recalc` | `project:cost:recalc` | `{projectCount, created, updated, skipped, items, truncated}`，**写审计 `mc_cost_recalc`** |
| `GET /modelcenter/views/project-lifecycle?projectId=&limit=` | `modelcenter:view:lifecycle` | `{items, total}`，一行一项目 |
| `GET /modelcenter/views/quality` | `modelcenter:view:quality` | `{asOf, inspection, ncr, capa, audit, doc, kpi}` |
| `GET /modelcenter/views/resource-cost` | `modelcenter:view:resourceCost` | `{asOf, caliber, caliberEn, cost, byPeriod, topProjects, maint, turntable, energy}` |
| `GET /modelcenter/qc/summary` | `modelcenter:qc:view` | `{scanLog, live, liveTotal, orphans, duplicates}` |
| `GET /modelcenter/qc/orphans?code=&limit=` | `modelcenter:qc:view` | `{total, checks, items}`，**只读诊断** |
| `GET /modelcenter/qc/duplicates?code=&limit=` | `modelcenter:qc:view` | `{total, groups}`，**只读诊断** |
| `GET /modelcenter/qc/scan-log` | `modelcenter:qc:view` | `{items, total, page, size}`，走 `apply_list_filters` |
| `POST /modelcenter/qc/scan` | `modelcenter:qc:scan` | `{scanDate, kinds, created, skipped, notified, byKind, items}`，**写审计 `mc_scan_run`** |
| `GET /modelcenter/related?kind=&id=` | 按登记（0.78.0） | `{registered, groups}` —— 台账关联记录通用端点；各域经 `modelcenter/related.py::register_related(kind, perm, resolver)` 登记，**未登记的 kind 返回 `registered=false`**（前端不渲染关联区）；resolver 失败降级为空。已登记（0.80.0）：`das_asset_file`（版本链/刀路/扫描）、`mes_work_order` / `mes_change_request`（关联任务）、`qms_capa` / `qms_nonconformity`（CAPA↔NCR 双向）、`qms_inspection`（任务+报告）、`ast_maint_order`（维保设备）、`ast_turntable_job` / `ast_plate_log`（转台↔平台双向）、`ehs_energy_record`（用能设备，0.81.0）、
`ast_metrology_instrument`（证书/计划/豁免/核查/不确定度五组）/ `ast_calibration_plan` / `ast_calibration_cert`（→所属器具）/ `ast_crm_batch`（→领用记录，0.82.0）、
`das_cam_toolpath` / `das_scan_check`（→所属数模，0.83.0） |

口径：

- **成本只有一个算法** —— 逐项目汇总一律调 `project/service.py::cost_summary`
  （基线 = `source_type='quote'`，实际 = 其余来源）；BI **不另写一套**，成本**永不**与 `fin_settlement` 合并。
  口径文案由服务端下发（`caliber` / `caliberEn`），**前端不写死**。
- **重算只补齐、不覆盖**（幂等键 `(project_id, source_type, source_no, cost_type)`）：
  工单完工行金额 0 是占位、**人工核过价的行不许被改回 0**；外协验收行以单据 `price` 为权威、
  不一致时**就地更新**；已批准报价基线**只补缺失**。`items` 截断在 200 条（`truncated=true`）。
  `projectId` 为空 = 全部项目。
- **状态标签单一来源** —— `project/flows.py` 的 `PROJECT_STATUS_LABELS` / `TASK_STATUS_LABELS`
  （0.39.0 抽出来给 BI 与项目域共用）、`modelcenter/status_canon.py::label_of`、各域 service 的枚举表；
  **BI 不新增任何中文枚举值**（状态值永远英文码）。
- **扫描留痕列表**：`search_cols = [ref_no, title, detail]`、`filter_cols = {kind, severity, ref_table, ref_no}`、
  `range_cols = {due_date, scan_date, create_time}`、`sort_cols = {id, kind, due_date, scan_date, severity, create_time}`；
  `ScanLog` 无 `update_time`，**默认排序必须显式给** `("scan_date", "desc")`。
- **数据质量只读** —— `orphans` / `duplicates` 一律**不清洗、不合并**：把 `hr_authorization.scope_device_id`
  置空等于把「限某设备」放宽成「不限设备」，那是**放宽权限**。
  诊断查询**每一条都包 SAVEPOINT**，某张表不存在时只标 `skipped` / `error`，**整个接口不 500**
  （与产能看板「无台账数据」降级同思路）。`ORPHAN_CHECKS` **21** 条 + `DUPLICATE_CHECKS` **2** 条，
  表名 / 列名全是代码常量（无用户输入）。
  成本台账的重复行检查**刻意只看非人工来源**（`source_type <> 'manual'` —— 人工行没有来源单号，同项目同类型多行合法）。

### 5. 事件联动（29 → **32**，`modelcenter/wiring.py`，S6 三条**全部非 critical**）

- `prj_shipment → shipped`：发运时提醒 PM 盯签收（与 0.38.0 的 `signed` 成对）；
- `ehs_chemical → disabled`：危化品停用通知；
- `project → closed`：项目结项归档通知 PM（`biz_type="project"` 由 `project/flow_handlers.py` 发布 ——
  项目状态机**不走** `common/transitions.py`，见 `project/flows.py` 的说明）。

开关键仍统一 `event.trigger.DocumentStatusChanged.mc.<biz_type>_<to_status>`；
通知类联动**一律 `critical=False`**（`publish` 已对非 critical 做 SAVEPOINT 隔离，不要手写 SAVEPOINT）。

### 6. 错误码

**本批次无新错误码**（`app/core/response.py` 与 `frontend/src/api/types.ts` 未改；
`scripts/check_error_code_mirror.py` exit 0）。

### 7. 菜单与权限

`ModelCenter` → `McAnalytics`（`menu.mcAnalytics`，图标 `DataAnalysis`）→ 5 个叶子：

| 菜单 | path | 权限 |
| --- | --- | --- |
| `BiSummary` | `/modelcenter/analytics/bi` | `modelcenter:bi:view` |
| `LifecycleView` | `/modelcenter/analytics/lifecycle` | `modelcenter:view:lifecycle` |
| `QualityView` | `/modelcenter/analytics/quality` | `modelcenter:view:quality` |
| `ResourceCostView` | `/modelcenter/analytics/resource-cost` | `modelcenter:view:resourceCost` |
| `QcCenter` | `/modelcenter/analytics/qc` | `modelcenter:qc:view` + 按钮 `mc-qc-scan`（`modelcenter:qc:scan`） |

`project:cost:recalc` 挂在项目域 CostLedger 的按钮 `project-cost-recalc`。
**一个权限码只能挂一个菜单**（`perm_to_id`）—— 成本归集明细与幂等重算因此并入 `BiSummary`
（`modelcenter:bi:view` 已被该页占用）。`mc_pm` / `mc_qc` 角色补授看板权限。
**本批已跑 `scripts/migrate_nav_zones.py`**。

### 8. 前端

- API：`src/api/modelcenter.ts`（13 个端点一个函数）· `src/api/types.ts` 追加 0.39.0 DTO 节
  （`McBiSummary` / `McBiCost` / `McRecalcResult` / `McLifecycleView` / `McQualityView` / `McResourceCostView` /
  `McQcSummary` / `McOrphans` / `McDuplicates` / `McScanLogRow` / `McScanResult` …）。
- 页面：`modules/modelcenter/pages/{BiSummary,LifecycleView,QualityView,ResourceCostView,QcCenter}.vue`；
  组件 `KpiTile` `CostBreakdown` `OrphanTable` `DuplicateGroupTable` `SectionCard` `StatusBars`。
- **状态 / 风险类型 / 口径文案一律用服务端下发**（`statusText` / `kindText` / `typeText` / `caliber`），
  只有服务端无标签的 `severity` 走 i18n `modelcenter.qc.severity.*`；成本类型 / 来源 / 能耗范围走字典
  `mc_cost_type` / `mc_cost_source` / `mc_energy_scope`。
- 生命周期 / 成本页的项目下拉**从首次未筛选结果派生**，不额外请求项目域（避免要求项目域权限）。
- i18n：命名空间 `modelcenter.json`（32 → **33**）+ `menu.json` 追加 6 键；`src/i18n.ts` / `src/icons.ts` 未改。
- `QcCenter` 用 `useListPage` + `SearchBar`（`q` + `filters[kind]`）+ `ListTable` 服务端分页 / 排序，
  `orphans` / `duplicates` 两个页签**懒加载**。

### 9. 测试

`tests/test_mc_scan_idempotent.py`（六类各写一行、重扫全部跳过；两处落库副作用不二次置标 / 不重发事件；
留痕只读：列表可检索，改删端点 404/405）· `tests/test_bi_endpoints.py`（13 端点出参形状 + 重算幂等 +
无 `projectId` 跑全部 + 未登录 401）· `tests/test_purge_coverage.py`（从 SQLAlchemy 元数据**推导**：
S1–S6 共 42 张新表全覆盖 `_PURGE_TABLES` 或 `RETAINED_AUDIT_TABLES`、唯一键含 `deleted` 的表在
`DELETED_AS_ID_TABLES`、四张合规表在 `PURGE_PROTECTED_TABLES`、`mc_scan_log` 只进保留集）·
`tests/test_wiring_switches.py`（按 `SUBSCRIPTIONS` 断言 32 个开关键）。

## 0.41.0 收藏夹合并 + 角色导航预设

> 全站导航优化第 2 批。**零权限码变更**（新端点挂既有 `admin:role:edit`）；1 个迁移
> `o2b3c4d5e6_nav_pref_widen`（`down_revision = nz2b3c4d5e6`）：`sys_user_pref.pref_value` `VARCHAR(255)` → `VARCHAR(1024)`。

### 1. 角色导航预设（角色级配置、全员共享）

| 端点 | 权限 | 说明 |
| --- | --- | --- |
| `GET /admin/roles/{rid}/nav-preset` | `admin:role:edit` | → `{openZone, favorites[]}`（未配置过 → `{openZone:"", favorites:[]}`） |
| `PUT /admin/roles/{rid}/nav-preset` | `admin:role:edit` | 入参 `{openZone, favorites[]}`（`NavPresetIn`，camelCase 别名）；写审计 `role_nav_preset`（`biz_type=role`） |

- **存储**：`sys_config` 键 `nav.preset.<role_code>`，值是 JSON 文本 `{"openZone":"<顶层菜单 name>","favorites":["/path",...]}`。
  **刻意不并进 `RoleIn`** —— `PUT /admin/roles/{rid}` 是 `setattr` 全量覆盖，前端漏传字段会被重置。
- **写入即校验**（任一不满足 → `30014` `ADMIN_NAV_PRESET_INVALID`）：
  - `favorites` **去重后** ≤ 20（重复项不占名额）；每个 path 必须 ∈ `all_menu_paths`（真实菜单页）；
  - `openZone` 非空时必须是**顶层可见菜单的 `name`**；
  - 配置键 `nav.preset.<role_code>` ≤ 64（`sys_config.key` 是 `String(64)`）。
- 角色不存在 → `10002`；无 `admin:role:edit` → 403。
- **`GET /auth/me` 出参 `navPreset`**：按用户**启用**角色合并（`openZone` 取第一个有值的角色、`favorites` 去重保序），
  再用 `menu_tree_for_user` 的可见顶层分区名 / 叶子 path **过滤一道** —— 预设里配了用户没权限的页面 / 分区一律不下发
  （角色级配置不该变成越权入口）。
- **前端播种口径**：收藏夹在 `prefs.navShortcuts` 未设置、展开分区在 `localStorage['bs.navZoneOpen']` 不存在时
  才用预设播种（命中预设展开分区时**不落盘**，预设保持权威直到用户手动切换）；用户手动改过之后一律以个人为准，**不再覆盖**。

### 2. 个人偏好（`/admin/prefs`）

- `PUT /admin/prefs` `{prefs:{k:v}}`：键 ≤ 32、值 ≤ 1024，超长 → `30013` `ADMIN_PREF_INVALID`（此前零校验，超长在 MySQL 上是 500）。
- `upsert_prefs` 查同 `(user_id, pref_key)` 时**不过滤 `deleted`**（唯一约束不含 `deleted`），命中软删行则**复活**并覆盖值。

### 3. 错误码

| 码 | 名称 | 文案 |
|---|---|---|
| 30013 | `ADMIN_PREF_INVALID` | 偏好设置不合法：键名或取值超长 |
| 30014 | `ADMIN_NAV_PRESET_INVALID` | 导航预设不合法：页面不存在、数量超限或角色编码过长 |

双侧登记（`backend/app/core/response.py` + `frontend/src/api/types.ts`）。

### 4. 测试

`backend/tests/test_nav_preset.py`（10 例）：预设读写 + 审计落库 / 无 `admin:role:edit` → 403 /
未知 path·未知分区·超 20 项·超长角色码 → 30014 / `/auth/me` 按可见菜单过滤 / 多角色合并去重保序 /
20 项收藏（>255 字符）写读 / 超长键值 → 30013 / 软删偏好行复活 / 菜单路径基线。

## 0.43.0 员工侧「我今天要做的」

> 全站导航优化第 4 批（收官）。**零迁移、零新表、零新权限码、零新错误码** —— 新域 `app/modules/workbench/`
> 只有 `__init__.py` / `service.py` / `router.py`（不建表 → `alembic/env.py` / `maintenance::_PURGE_TABLES` /
> `recycle` 都不用动）。

### 1. `GET /workbench/my-work`

**仅需登录**（`get_current_user`），无审计、无 commit。→ `{sections: [{key, count, items[]}], total}`。

| `key` | 谓词 | 权限点（无权限则**该段不返回**） | `link` |
| --- | --- | --- | --- |
| `approval` | `approval_task.assignee_id = 我` 且 `status='pending'` | `approval:view` | `/approval?instanceId=<instanceId>` |
| `task` | `task_task.owner_id = 我` 且 `status='in_progress'` | `task:list` | `/task/tasks/<id>` |
| `workOrder` | `mes_work_order.operator_id = 我的 username` 且 `status ∈ {pending,in_progress}` | `mes:workOrder:list` | `/modelcenter/work-orders?id=<id>` |
| `inspection` | `qms_inspection.inspector = 我的 username` 且 `status ∈ {pending,inspecting}` | `quality:inspection:list` | `/modelcenter/inspections?id=<id>` |

- **段顺序固定** `approval → task → workOrder → inspection`；`count` 是**全量**计数，`items` 每段最多 8 行（`DEFAULT_LIMIT`）。
- `total` = 各段 `count` 之和。
- **工单 / 检验按 `username` 命中**（`operator_id` / `inspector` 存的是账号不是 id），**不是** user id。
- 任务段排序：计划完成日升序（**没填的排最后**，MySQL 不认 `NULLS LAST`，用 `case` 表达式），其次 `id desc`；
  `overdue` 按「计划完成日 < 今天」**读时现算**，不落库。
- **检验段比计划多收 `pending`**：`inspector` 已经是我的 `pending` 单同样在等我开工；`judged` 一律不收。
- `statusText` 由 `modelcenter/status_canon.label_of()` 派生（不下发裸码）。
- **口径单一来源** = `app/services/my_work.py`（跨域只读服务）；`aicenter/digest.py::collect_todos` 改为调用它，
  保留自己的收窄（`running_only=True` / `due_within_days=3`），**不再各查各的**。

### 2. `GET /approval/tasks?instanceId=`（深链）

新增查询参数 `instanceId`（`ge=0`，缺省 0 = 不过滤）。**只对 `tab=todo` 生效，且仍限定 `assignee_id = 我`** ——
别人的实例查不到，前端静默不开抽屉。既有参数与出参形状全部不变。

### 3. 前端

- 工作台 widget `myWork`（`MyWorkCard.vue`，`span: 12`，默认置首）；存量用户的自定义布局里，
  新 widget 插到**默认位置**而不是追加到末尾。
- `LedgerPage.vue` 新增 `?id=` 深链（meta 加载完后 `api.detail(id)` → 只读弹窗）—— **只做加法**，
  地址栏没有 `id` 时行为与 0.36.0 完全一致，对全部台账页生效。
- `QuickLinks.vue` 改为消费收藏夹（`useShortcuts()`，与 `ShortcutBar` / 侧栏星标同一份数据）+ 原有硬编码入口（去重）。

### 4. 测试

`backend/tests/test_my_work.py`（5 例）：四段齐全 + `link` 形状 + `total` / 跨用户隔离 /
只授 `task:list` 的角色只返回任务段 / 未登录 401 / 审批深链精确命中且限定本人。

---

## 0.45.0 资产计量与校准（B1a）

> 来源：`资域智管系统` 的计量子域选择性移植；设计见 `docs/metrology-design.md`。
> 所有端点挂在 `/api/v1/asset`（`asset/metrology_router.py`，`route_class=EnvelopeRoute`）。

### 1. 资源候选

`GET /asset/resources/options?q=`（`asset:metrologyInstrument:list`）→
`{items: [{code, name, objectType, deptName, status}]}`；排除已删除 / 已报废；`code` 取
`ast_resource.code or legacy_code`。

### 2. 计量器具 / 计划 / 机构（Ledger 九件套）

| 资源 | 路径 | 权限前缀 |
| --- | --- | --- |
| 器具 | `/asset/metrology/instruments` | `asset:metrologyInstrument` |
| 计划 | `/asset/metrology/plans` | `asset:metrologyPlan` |
| 机构 | `/asset/metrology/agencies` | `asset:metrologyAgency` |

统一端点：`GET {path}`（q/filters/range/sort）· `GET {path}/counts` · `GET {path}/meta` ·
`POST {path}/export` · `POST {path}` · `GET/PUT/DELETE {path}/{rid}` ·
`GET {path}/{rid}/transitions` · `POST {path}/{rid}/transition`。

- 器具状态机：`pending / qualified / limited / stopped`；`stop` 需 `stop_reason`，`limit` 需 `limit_params`；
  `complete` 为 engine-bound（证书归档走定制端点）。
- 计划状态机：`pending / arranged / done / overdue`；`complete` 为 engine-bound。
- 机构状态机：`active / suspended / disabled`。
- `ref_select` 字段：`resource_code`（资源）/ `instrument_no`（器具）。值仍是**业务编码**，
  服务端用 `refs.check_ref` 做硬引用校验；前端 `LedgerPage` 用 `components/ledger/refOptions.ts` 取候选。

### 3. 证书库（定制端点，不走 Ledger）

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/asset/metrology/certificates` | `asset:calibration:list` |
| GET | `/asset/metrology/certificates/{cid}` | `asset:calibration:list` |
| POST | `/asset/metrology/certificates` | `asset:calibration:create` |
| PUT | `/asset/metrology/certificates/{cid}` | `asset:calibration:edit` |
| DELETE | `/asset/metrology/certificates/{cid}` | `asset:calibration:delete` |
| GET | `/asset/metrology/certificates/versions?certNo=` | `asset:calibration:list` |
| POST/GET | `/asset/metrology/certificates/{cid}/file` | `asset:calibration:upload` / `:list` |
| POST | `/asset/metrology/certificates/ocr`（multipart `file`） | `asset:calibration:ocr` |

入参 `certNo` / `instrumentNo` / `certType` / `conclusion` / `issueDate` / `validTo` /
`agencyName` / `uncertainty` / `limitScope` / `planId` / `archiveAsNewVersion` / `remark`。
**同号修订必须 `archiveAsNewVersion=true`**；`PUT` 只允许改说明性字段（编号 / 版本 / 日期 / 结论 / 器具变更 → `97018`）。
附件走统一附件（`domain=metrology`、`owner_type=metrology_cert`）；旧文件 `legacyFilePath` 只读。

### 4. 动作端点

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/asset/metrology/summary?threshold=30` | `asset:metrologyAlert:list` | 统计卡 |
| GET | `/asset/metrology/alerts?threshold=30` | `asset:metrologyAlert:list` | 临期/逾期（读时算） |
| POST | `/asset/metrology/alerts/export` | `asset:metrologyAlert:export` | xlsx |
| POST | `/asset/metrology/alerts/send` | `asset:metrologyAlert:send` | `{threshold, ids, force}`；Redis 日去重 |
| POST | `/asset/metrology/enforce-stop` | `asset:metrologyInstrument:verify` | 手动超期停用 |
| GET | `/asset/metrology/exemptions?activeOnly=true` | `asset:metrologyAlert:list` | 豁免单 |
| POST | `/asset/metrology/exemptions` | `asset:metrologyAlert:edit` | `{instrumentId, reason, validTo}` |
| POST | `/asset/metrology/exemptions/{eid}/cancel` | `asset:metrologyAlert:edit` | 作废 |
| POST | `/asset/metrology/instruments/initiate` | `asset:metrologyInstrument:initiate` | `{ids, ownerId, ownerName, planDate, planType}` |
| GET | `/asset/metrology/plans/calendar?year=&month=` | `asset:metrologyPlan:list` | `{byDay, summary, ...}` |
| POST | `/asset/metrology/plans/generate` | `asset:metrologyPlan:generate` | `{year, includeOverdue}` |
| POST | `/asset/metrology/plans/remind` | `asset:metrologyPlan:remind` | `{ids}` |
| PUT | `/asset/metrology/plans/{pid}/assign` | `asset:metrologyPlan:assign` | `{ownerId, ownerName}` |
| PUT | `/asset/metrology/plans/{pid}/send` | `asset:metrologyPlan:assign` | `{agencyCode, sentDate, expectBackAt}` |
| PUT | `/asset/metrology/plans/{pid}/complete` | `asset:metrologyPlan:complete` | `{doneDate, certNo, certData?}` |
| GET | `/asset/metrology/strong-standards/options` | `asset:metrologyInstrument:list` | 强检类别 |
| GET | `/asset/metrology/instruments/options?q=` | 器具/计划/证书任一 list | 器具候选（含 `id` / `code`） |
| GET | `/asset/metrology/agencies/options?q=` | 机构/计划/证书任一 list | 机构候选（含资质可用性） |

### 5. 错误码

| 码 | 常量 | 含义 |
| --- | --- | --- |
| 97012 | `ASSET_MAINT_NOT_FOUND` | 台账行不存在 |
| 97013 | `ASSET_MAINT_INVALID_STATE` | 状态不允许 / 被引用禁删 |
| 97014 | `ASSET_MAINT_REF_INVALID` | 引用不存在 / 不可引用 |
| 97015 | `ASSET_MAINT_GUARD_BLOCKED` | 前置守卫未通过 |
| 97016 | `ASSET_MAINT_DUPLICATE` | 编号重复 |
| 97017 | `METROLOGY_AGENCY_INVALID` | 机构不在名录 / 停用 / 资质过期 / 类型不符 |
| 97018 | `METROLOGY_CERT_VERSION_CONFLICT` | 证书号需新建版本 / 已属于其他器具 |
| 97019 | `METROLOGY_EXEMPTION_INVALID` | 豁免单无效 / 已作废 |
| 97020 | `METROLOGY_RESOURCE_NOT_FOUND` | 资源编码不存在 / 已报废 |

### 6. 扫描 / MES 守卫口径

- `modelcenter/scan.py::calibration_due` 读 `ast_metrology_instrument`：
  `deleted=0` + `next_date <= today + 30` + `status in (qualified, limited)` + 资源未删/未报废；
  `ref_no = instrument_no`、跳转 `/asset/metrology/instruments`。
- `mes/guards.py::calibration_valid` 先查器具台账（`resource_code = machine_id`，`next_date < 今天`）；
  该机台无器具行时回落旧 `ast_calibration`（B5 再删回落）。

---

## 0.46.0 资产计量 B1b（期间核查 / 不确定度 / 标准物质 / 溯源链）

> 设计见 `docs/metrology-design.md`。全部端点仍在 `/api/v1/asset`。

### 1. 期间核查

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET/POST | `/asset/metrology/check-templates` | `asset:metrologyCheck:{list,create}` | 方法模板（`MB` 取号，Ledger） |
| GET/POST | `/asset/metrology/check-records` | `asset:metrologyCheck:{list,create}` | 核查记录（`HC` 取号，Ledger） |
| PUT | `/asset/metrology/check-records/{cid}/close` | `asset:metrologyCheck:close` | `{action, handler, conclusion}`；偏差必须填处置 |
| GET | `/asset/metrology/check-templates/options` | `asset:metrologyCheck:list` | 模板候选 |

自动判定：`|实测 - 参考| / SDR`；`<=0.8` pass、`0.8~1.0` deviate（suspect）、`>1` fail。
缺实测/参考/SDR → `97021`。

### 2. 测量不确定度（定制）

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/asset/metrology/uncertainties` | `asset:metrologyUncertainty:list` |
| POST | `/asset/metrology/uncertainties` | `:create` |
| GET/PUT/DELETE | `/asset/metrology/uncertainties/{uid}` | `:list` / `:edit` / `:delete` |
| GET | `/asset/metrology/uncertainties/summary` | `:list` |
| GET | `/asset/metrology/uncertainties/{uid}/transitions` | `:list` |
| POST | `/asset/metrology/uncertainties/{uid}/transition` | `:edit` |

入参含 `components: [{name, source, type, distribution, compValue, divisor, sensitivity}]`；
服务端计算 `u_i = |值/除数|×灵敏系数`、`u_c = sqrt(Σu_i²)`、`U = u_c×k`、相对不确定度。
状态机 `draft / reviewing / effective / void`。

### 3. 标准物质

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET/POST | `/asset/metrology/crm-batches` | `asset:metrologyCrm:{list,create}`（Ledger） |
| GET/POST | `/asset/metrology/crm-issues` | `asset:metrologyCrm:{list,create}`（Ledger） |
| POST | `/asset/metrology/crm-issues/{iid}/review` | `asset:metrologyCrm:edit` |
| GET | `/asset/metrology/crm/summary` | `asset:metrologyCrm:list` |
| GET | `/asset/metrology/crm-batches/options` | `asset:metrologyCrm:list` |

复核 `{approve, remark}`：仅 `pending`；复核人不能为空且 **≠ 领用人**（`97022`）；
通过校验库存并扣减、写 `stockBefore/After`；驳回必须填原因。

### 4. 量值溯源链

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET/POST | `/asset/metrology/trace/nodes` | `asset:metrologyTrace:{list,create}` |
| PUT/DELETE | `/asset/metrology/trace/nodes/{nid}` | `:edit` / `:delete` |
| GET/POST | `/asset/metrology/trace/edges` | `:list` / `:create` |
| DELETE | `/asset/metrology/trace/edges/{eid}` | `:delete` |
| GET | `/asset/metrology/trace/chain/{nid}` | `:list` |
| GET | `/asset/metrology/trace/graph?rootId=` | `:list` |
| GET | `/asset/metrology/trace/integrity` | `:list` |
| POST | `/asset/metrology/trace/import-certs` | `:create` |
| GET | `/asset/metrology/trace-nodes/options` | `:list` |

层级固定 `instrument(1) → org(2) → std(3) → national(4)`；边只能连相邻层级（`97023`）；
同一节点只保留一条 `primaryEdge`；完整性返回缺口 / 风险（机构缺 CNAS、证书或资质过期、边缺证书号）。

### 5. 强检

`GET /asset/metrology/strong/ledger`（`asset:metrologyStrong:list`，`mandatory=true` 器具，支持 q/filters/range/sort）
· `GET /asset/metrology/strong/ledger/counts` · `/asset/metrology/strong-standards`（Ledger，20 类种子）。

### 6. 扫描

`modelcenter/scan.py` 新增 `crm_expiry`（`ast_crm_batch` active 且 30 天内到期）与
`check_overdue`（`ast_check_record` 未闭环且 30 天内到期）；两者只提醒、不改状态。

---

## 0.47.0 资源总控（B2）与资产合规（B3）

### 1. 资源总控 `/asset/resources`

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/asset/resources` | `asset:resource:list` | q / filters[object_type,status,dept_id,company_code] / range / sort |
| GET | `/asset/resources/counts` | `:list` | `all` + `byObjectType` + `byStatus` |
| GET | `/asset/resources/{rid}` | `:list` | 一物一档 + `eventItems` + `instrumentItems` |
| PUT | `/asset/resources/{rid}` | `:edit` | 只改分类 / 归属 / 位置 / 状态 / 备注 |
| POST | `/asset/resources/{rid}/code` | `:edit` | `{rebuild}`；生成 / 重建 17 位统一码 |
| POST | `/asset/resources/sync` | `:edit` | 物料/工具/工装/软件/危化品/样件 → 注册表（幂等） |
| POST | `/asset/resources/backfill-codes` | `:edit` | 批量补码 |
| GET | `/asset/resources/aliases?q=` | `:list` | 旧码 → 主码 |
| GET | `/asset/resource-categories?q=&limit=` | `:list` | GB/T 14885 分类（216 条种子） |

统一码：`属性1-大类2-小类2-公司2-部门2-年份4-序号4`（如 `G-JS-02-FD-01-2026-0001`），
取号走 `ast_resource_code_seq` 行锁；旧码自动登记 `ast_resource_alias`。

### 2. 检测任务 / 报告登记

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/asset/detection-tasks` | `asset:metrologyDetection:list` |
| GET | `/asset/detection-tasks/counts` | `:list` |
| POST | `/asset/detection-tasks` | `:create` |
| GET/DELETE | `/asset/detection-tasks/{tid}` | `:list` / `:delete` |
| POST | `/asset/detection-tasks/{tid}/report` | `:edit` |
| GET | `/asset/usable-resources?project=` | `:list` |

登记即拦截：设备 `sealed/scrapped/to_scrap/repairing/to_repair/to_accept/renovating`、
计量停用 / 无合格结论 / 校准超期、限用越界 → **97025**；拦截尝试以 `status=blocked`
+ `blockReason` **落库**（router 在 97025 时先 commit 再抛错）。

### 3. 影响追溯 / 证据包

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/asset/impact-traces` / `counts` | `asset:metrologyImpact:list` |
| POST | `/asset/impact-traces` | `:create` |
| GET | `/asset/impact-traces/{iid}` | `:list` |
| POST | `/asset/impact-traces/{iid}/close` | `:edit` |
| GET | `/asset/evidence/{rid}` | `asset:metrologyDetection:list` |

创建追溯时按 `windowFrom/windowTo` 自动带出该资源窗口内**已登记报告**的检测任务为明细；
关闭必须给 `conclusion` ∈ `no_impact/remeasure/partial`，`affectedReports` 命中的明细标 `affected`。
证据包返回资源 / 器具 / 最新证书 / 期间核查 / 检测任务 / 追溯 / 安装验证（JSON，不生成 PDF）。

### 4. 安装验证 / 改装单（Ledger）

`/asset/install-records`（`asset:metrologyLifecycle:*`，`AZ` 取号，状态 `pending/pass/fail`）·
`/asset/modification-orders`（`GG` 取号，`draft→approved→doing→done` / `cancelled`）。

### 5. 报告签章闸门

`report/service.py::sign_seal` 盖章前调用 `assert_report_usable(db, reportNo)`：
该报告号已登记检测任务、设备当前不合规 → **97025**，拒绝盖章（fail-closed）。

### 6. 错误码

`97025 DETECTION_TASK_BLOCKED` —— 设备状态 / 计量有效性不满足，检测登记或报告签章被拦截。

## 0.48.0 B5 收敛与现场作业

### 1. 标签二维码 / 扫码直达

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/asset/resources/{rid}/qr?scale=` | `asset:resource:list` | 返回 **SVG**（`image/svg+xml`，不过响应信封）；载荷 `{对外地址}/asset/scan?code={业务编码}` |
| GET | `/asset/scan/{code}` | `asset:resource:list` | 一物一档摘要：`scannedCode` / `aliasOf` / `resource` / `instruments` / `latestCert` |

- 二维码**不能用 `<img src>` 直连**（不带 Authorization 头），前端用 `responseType:'blob'` + `URL.createObjectURL`。
- 对外地址：`ASSET_LABEL_BASE_URL` → `PORTAL_BASE_URL` → 请求地址；**不采信 Origin / Referer 头**。
- 扫码摘要**必须登录**：资源台账含责任人 / 位置 / 部门，不提供免登录公开版。
- 编码解析：`resource_registry.resolve_code`（同时匹配统一码与旧码）→ `ast_resource_alias`；解析不到 **97026**。

### 2. 资源扫码盘点

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET/POST | `/asset/resource-checks` | `asset:resourceCheck:list` / `:create` | Ledger 九件套（`ZD` 取号，`draft→counting→done`） |
| GET | `/asset/resource-checks/{rid}/items?result=&q=&limit=` | `:list` | 明细 + `summary`（**只读，不写库**） |
| POST | `/asset/resource-checks/{rid}/scan` | `:scan` | `{code}` → `{item, duplicate, summary}` |
| POST | `/asset/resource-checks/{rid}/transition` | 边权限 `:start` / `:finish` | 开始盘点 / 结盘 |

- **建单即快照**：明细按 `scopeType`（`all/dept/object_type/status/category`）+ `scopeValue` 落库，
  之后**范围不可改**（编辑接口忽略范围字段）；范围内没有资源 → **97027**。
- 扫码只认 `counting` 状态（否则 **97013**）；**重复扫幂等**（返回 `duplicate=true`，不改 `scannedAt`）；
  **范围外盘到的资源记 `extra` 行**（不报错、不丢弃）；已报废资源不参与盘点。
- 结盘副作用（未盘到置 `missing` + 写 `ast_resource_event` + 通知）由 `modelcenter/wiring.py`
  的 `DocumentStatusChanged` 订阅完成（**写库 → critical**）；盘点**不改资源状态、不写库存**。

### 3. 旧证书文件导入统一附件

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| POST | `/asset/metrology/certificates/import-legacy` | `asset:calibration:upload` |
| POST | `/asset/metrology/certificates/{cid}/import-legacy` | `asset:calibration:upload` |

读字节 → 扩展名白名单 + 内容魔数（与上传同口径）→ `att.create` 落 `uploads/metrology/<uuid4hex>.<ext>`；
**原文件不删**（保留原始件，`legacy_file_path` 继续作审计线索）；已有附件时幂等跳过；
批量接口**逐条 SAVEPOINT**，单条失败不回滚整批（返回 `failed[]`）。

### 4. 旧校准台账收敛（只读归档）

`ast_calibration` 的建 / 改 / 删 / 导出 / 流转端点全部下线，只留：

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/asset/calibrations` | `asset:calibration:list` |
| GET | `/asset/calibrations/counts` | `asset:calibration:list` |
| GET | `/asset/calibrations/{rid}` | `asset:calibration:list` |

状态机 `ast_calibration` 与状态词表已删除（出参 `statusText` 走本地词表，带 `archived=true`）；
**表与数据保留**，未回填的存量行仍可查。MES 计量守卫的旧表回落**保留（只读）**。

### 5. 错误码

`97026 RESOURCE_SCAN_INVALID` —— 扫到的编码解析不到资源（不存在 / 已删 / 已报废）。
`97027 RESOURCE_CHECK_INVALID` —— 盘点范围非法或范围内没有可盘点的资源。

## 0.49.0 B6 证书复核 + 电子签名

### 1. 端点

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/asset/metrology/certificates/{cid}/submit` | `asset:calibration:submit` | 发起复核（走审批引擎；`draft` 才能提交） |

状态机 `ast_calibration_cert`：`draft → approving → effective / rejected`，
三条边全部 `engine_bound=True`（人工 `POST …/transition` 一律 `67007`）；
流程绑定 `metrology_cert_review`（`pass_through=False`，定义随种子落库 `metrology_cert_review_approve`）。

### 2. 副作用（挂在绑定的 `on_approved` / `on_rejected`）

- **通过**：写 `reviewedById` / `reviewedBy` / `reviewedAt` / `reviewComment` /
  `reviewContentHash`（有附件用附件 sha256，否则用规范化字段串）+ B9 电子签名
  （`reviewSignature` / `reviewSignAlg` / `reviewSignVersion`）；
  **复核人 ≠ 录入人**，违规整笔审批回滚（`97028`）。
- **驳回**：写 `rejectReason`；**最新版本**被驳回 → 器具 `stopped` + `stopReason` +
  资源 `metrologyStatus=stopped` + 一条资源生命周期事件。旧版本被驳回只记意见。

### 3. 出参

证书详情新增 `status` / `statusText` / `reviewedBy` / `reviewedAt` / `reviewComment` /
`rejectReason` / `signatureValid`（验签结果；没签过 = `false`）。

### 4. 口径

- **归档即生效**：建证书时 `_apply_cert` 已回写器具，复核是第二道眼睛、不是生效前置。
- 存量证书迁移回填 `effective` 且**不写复核痕迹**（`reviewedBy` 为空）—— 不伪造历史。
- 签名按**秒口径**（MySQL `DATETIME(0)`），落库前先抹微秒。

### 5. 错误码

`97028 METROLOGY_CERT_REVIEW_SOD` —— 证书复核人不能是录入人本人（整笔审批回滚）。

## 0.51.0 模型中心·项目中心与 WBS 工序流转

### 1. 项目中心聚合（`project/center_router.py`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/project/center/workspace/{pid}` | `project:center:workspace` 或 `project:list` | 工作台概览：`contract`（只读引用 `ctr_contract`，带 `link`）/ `summary`（闭环状态计数）/ `progress`（今日进度）/ `currentWbs` / `milestones` |
| GET | `/project/center/board` | `project:center:board` 或 `project:list` | 运营看板：`kpi` / `projects`（含 `currentWbs` 与 `alerts`）/ `pendingAccept` / `overdueWbs` / `owners` |

出参新增（`GET /project/projects`、`/projects/{pid}`）：`secrecyLevel` / `projectType` /
`budgetManHour` / `budgetCncHour` / `currentRevision`；甘特行新增 `actualManHours` /
`actualCncHours` / `lastProgressAt` / `lastProgressBy`。
WBS 行写入（`POST /projects/{pid}/tasks` · `PUT /project-tasks/{tid}`）新增 `wbsCode` / `phase` / `isCritical`。

### 2. WBS 工序流转（`project/wbs_router.py`）

| 方法 | 路径 | 权限 | 状态与校验 |
| --- | --- | --- | --- |
| POST | `/project/project-tasks/{tid}/accept` | `project:progress:edit` | 未开始 / 待接收 → 进行中；仅本行负责人 / `project:edit` / 超管 |
| POST | `/project/project-tasks/{tid}/submit` | `project:progress:edit` | 仅「进行中」；**前置工序必须全部完成**；**必须填报工时**（`manHours` / `cncHours`）→ 完成 + 进度 100 |
| POST | `/project/project-tasks/{tid}/rollback` | `project:progress:edit` | 非「未开始」；必须有上一道工序；必须填 `reason`；本行回未开始、上一道回进行中，两边进度归零 |

口径：进度与日志仍走 `project/service.py::record_progress`（单一真相），通知走 `common/notify.py`；
`dependsOn` 解析时剥离 `FS/SS/FF/SF` 后缀。

### 3. 错误码

`99125 PROJECT_WBS_FLOW_INVALID` —— 工序当前状态不允许该操作（状态 / 前置未完成 / 缺工时 / 回退无上一道）。

## 0.52.0 工作台看板 / 文档查看器 / 授权对象候选

### 1. 工作台看板（用户偏好，无端点）

`GET/PUT /admin/prefs` 的键：`dash.index`（`{"a":"b1","b":["b1","b2"]}`）与 `dash.<看板 id>`
（`{"n":"名称","c":[["数据集 key", 宽度], …]}`）。上限 6 看板 × 12 卡片；宽度 4 / 6 / 8 / 12（12 栅格）。

### 2. 文档查看器

`GET /knowledge/documents/{did}/preview` 的 `kind`：

| kind | 格式 | 说明 |
| --- | --- | --- |
| `image` | jpg/png/gif/bmp/webp | 前端 blob 直出 |
| `pdf` | pdf | **浏览器原生查看器**（`url` 指向 `/raw`） |
| `html` | docx / xlsx / pptx / csv | 带版式片段（`html`，服务端已转义，只含语义标签） |
| `text` | txt / md / log / json | 纯文本 |
| `none` | 其它 | 提示下载 |

### 3. 授权对象候选

`GET /knowledge/permission-options?type=user|role|dept&q=&limit=`（权限 `knowledge:document:share`）
→ `[{id, label, sub}]`（人员 / 角色 / 部门；**不要求管理员权限**）。

## 0.53.0 删除安全（影响评估 + 回收站保留期）/ 引用选择器 / 反馈附件 / 整改

### 1. 删除预演（`dry_run=1`）

任意 `DELETE` 端点带查询参数 `?dry_run=1` 时**不删除任何数据**，只评估关联影响并返回：

```json
{
  "dryRun": true,
  "title": "被删对象名",
  "impact": [
    { "table": "prj_project_task", "column": "project_id", "label": "WBS 工序", "count": 3 }
  ]
}
```

实现：`app/common/impact.py`（复用 `qc.ORPHAN_CHECKS` 反向引用 + `EXTRA_REF_RULES`）+
`recycle.track()` 在 dry-run 上下文中抛 `ImpactPreview`，由 `core/exceptions.py` 转成 200 信封。
前端所有删除统一走 `useDangerDelete`（先预演 → 弹窗列影响 → 勾选确认 → 真删进回收站）。

### 2. 回收站保留期与自动清理

- `GET /admin/recycle/settings` 出参新增 `options: [30, 90, 180]`；
- `PUT /admin/recycle/settings` 仅接受 `retentionDays ∈ {30, 90, 180}`，否则 **30015 `RECYCLE_SETTING_INVALID`**（双侧登记）；
- 超过保留期的条目由每日定时任务 `recycle/jobs.py::purge_expired` + `recycle/scheduler.py`（03:20，Redis 日锁，fail-closed）自动彻底删除，写入审计。

### 3. 通用引用候选（P2-1 / P2-13）

`GET /modelcenter/ref-options?ref=<kind>&q=`（**仅登录**）→ `{"items":[{code, name, sub}]}`。
`kind` 取 `modelcenter/refs.py::KINDS`（项目 / 零件 / 数模资产 / 供应商 / 人员 / 排程方案 / 刀具 /
油泥批次 / 工单 / 工装 / 受控文件 / 铁水平台 / 设备 / NCR / 资源 / 计量器具 / 计量机构 / 核查模板 / 标准物质批次）。
按各类的 `blocked` / `where` 过滤；前端 `LedgerPage` 对所有带 `ref` 的字段自动渲染远程下拉。

### 4. 反馈附件（常见文档格式）

`POST /feedback/attachments` 与 `GET /feedback/attachment-policy` 放宽为图片 + 常见文档：
`pdf / doc / docx / xls / xlsx / ppt / pptx / txt / md / csv`（上限 20MB，实际取 `min(upload_max_mb, 20)`，
扩展名白名单 + 魔数校验仍生效）。前端反馈详情把图片走缩略图、文档显示为可点击下载的附件条。

### 5. 整改补充

- 流程状态机错误文案优先使用**本流程自己的边 label**（修复动作码复用串台），状态使用中文标签；
- 数模资产首版（`parentRevision` 为空）不再要求 `changeReason`，升版时才要求；
- `POST /project/projects/{pid}/apply-template` 新增可选 `ownerId` / `ownerName`，新建 WBS 行与任务使用该负责人（缺省 = 项目经理）；
- `PUT /project/projects/{id}`：已结项项目只读；状态只能通过状态机变更（99101）；评审关闭必须选结论；
- 项目成本汇总 `total` = 实际成本，并额外返回 `variance` / `baselineByType` / `actualByType`；
- 新增迁移：`x2b3c4d5e6_unify_collation`（全站表 collation 统一为 `utf8mb4_unicode_ci`）、
  `y2b3c4d5e6_review_conclusion`（评审结论默认空并校验）。

## 0.54.0 后台 API Key 管理

### 认证

任意 `/api/v1/**` 内部接口（非公开 / 非门户）均可用请求头 `X-API-Key: <bsk_...>` 调用；
`X-API-Key` 优先于 `Authorization: Bearer`。Key 的权限只来自发放时配置的 `permissions`
（不继承归属账号角色）。无效 / 停用 / 过期 / 归属账号不可用 → `20021`（HTTP 401）；
调用频率超限 → `20022`（HTTP 429）。每次有效 Key 请求都会写一条 `sys_api_key_call_log`（只追加）。

### 管理端点（前缀 `/admin/api-keys`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api-keys` | `admin:api_key:list` | 列表（`page`/`size`/`q`/`status`/`sort`/`range[create_time|last_used_at|expires_at]`），只回前缀不回明文 / 哈希 |
| GET | `/admin/api-keys/counts` | `admin:api_key:list` | `{all, enabled, disabled}` |
| GET | `/admin/api-keys/permissions` | `admin:api_key:list` | 可授予权限目录 `{items:[{code,label}], wildcardAllowed}`（非超管只返回自己拥有的权限） |
| POST | `/admin/api-keys` | `admin:api_key:create` | 发放：`{name, ownerId?, permissions[], rateLimitPerMinute, rateLimitPerDay, expiresAt?, remark}` → `{item, key}`（**key 明文只返回这一次**） |
| GET | `/admin/api-keys/{id}` | `admin:api_key:list` | 详情（不含明文 / 哈希） |
| PUT | `/admin/api-keys/{id}` | `admin:api_key:edit` | 局部更新（按提交字段合并；`expiresAt: null` 清空过期时间；`status: enabled/disabled` 启停） |
| POST | `/admin/api-keys/{id}/rotate` | `admin:api_key:edit` | 重置密钥 → `{item, key}`，旧 Key 立即失效 |
| DELETE | `/admin/api-keys/{id}` | `admin:api_key:delete` | 软删进回收站（支持 `?dry_run=1` 预演）；`sys_api_key_call_log` 保留 |
| GET | `/admin/api-keys/{id}/logs` | `admin:api_key:list` | 调用历史（`page`/`size`/`q`/`filters[method|status_code]`/`range[create_time]`） |

- `permissions` 元素为权限码（取自 `sys_menu.permission`），支持 `prefix:*` 与 `*`；不存在或无权授予 → `30016`。
- 频率 `rateLimitPerMinute` / `rateLimitPerDay` 为 0 表示不限；到期时间支持 `YYYY-MM-DD HH:mm:ss` 或纯日期（当日 23:59:59）。
- 新错误码：`20021 API_KEY_INVALID`、`20022 API_KEY_RATE_LIMITED`、`30016 ADMIN_API_KEY_INVALID`、`30017 ADMIN_API_KEY_NOT_FOUND`。

## 0.55.0 WBS 反馈整改（负责人联动 / 工时日报 / 里程碑 / 更新履历）

- `POST /project/projects/{pid}/tasks` / `PUT /project/project-tasks/{tid}`：
  `ownerId` 关联系统账号并派生 `ownerName`；只传 `ownerName` 时必须与启用账号精确匹配（唯一），
  否则返回 `99126 PROJECT_TASK_OWNER_INVALID`；不再接受手工自由姓名。
- `PUT /project/project-tasks/{tid}/suggested-hours`（`project:edit`）：
  请求 `{suggestedManHours, suggestedCncHours}` → 更新 `prj_project_task.suggested_man_hours/suggested_cnc_hours`，
  写更新履历与审计。
- `GET /project/project-tasks/{tid}/change-logs`（`project:list`）：
  返回 `{items:[{id, projectTaskId, projectId, wbsCode, action, fieldName, oldValue, newValue, summary, operatorId, operatorName, createTime}], total}`，
  按时间倒序（最多 200 条）。`action` ∈ create/update/accept/progress/submit/rollback/rollback_prev/delete/suggested_hours。
- `GET /project/center/workspace/{pid}` 出参新增：
  - `milestones[]` 追加 `actualDate`、`completionStatus`（`ahead|on_time|delayed`）、`daysToDue`；
  - `worklogs[]`（工时日报）：`{id,wbsCode,name,ownerId,ownerName,status,source,inserted,plannedStart,plannedEnd,
    actualStart,actualEnd,manHours,cncHours,totalHours,submitterName,suggestedManHours,suggestedCncHours,
    rollbackCount,changeCount}`；
  - `GET /project/projects/{pid}/tasks` / `GET /project/projects/{pid}/gantt` 行新增
    `suggestedManHours`、`suggestedCncHours`、`lastUpdateAt`、`lastUpdateBy`。
- 迁移：`a12b3c4d5e6_wbs_feedback`（`prj_project_task` 加两列 + 新表 `prj_task_change_log`）。

## 0.56.0 反馈系统简单 CI 闭环（提交人确认 / 复议）

- 状态机调整：`open/in_progress` 不能直接 → `closed`；开发者 `triage` 设置 `closed` 与
  `reply.nextStatus=closed` 均返回 `66002`。`resolved` 中文名改为「已处理（待验证）」。
- `POST /feedback/feedbacks/{fid}/confirm`（提交人本人）：`resolved → closed`，请求 `{content?}`；
  写一条 kind=`verify` 的回复（`isDeveloper=false`），`statusFrom=resolved`、`statusTo=closed`；通知开发者/指派人。
- `POST /feedback/feedbacks/{fid}/reopen`（提交人本人）：`resolved` 或 `closed → open`，请求 `{content}` 必填；
  写一条 kind=`reopen` 的回复，清空 `resolvedAt/closedAt/resolution`；通知开发者重新处理。
- `GET /feedback/feedbacks/{fid}` 出参新增 `canConfirm`（提交人且 resolved）与 `canReopen`（提交人且 resolved/closed）。
- 回复类型新增 `verify` / `reopen`（仅由上述接口产生，普通 `/replies` 不接受）。
- `backend/scripts/feedback_api.py` 新增 `resolve` 命令（fix 回复 → resolved）；不再直接关闭。

## SSO 联合认证（bizSys → MeetingRoom，0.57.0）

> 设计与协议细节见 [sso-meetingroom-design.md](sso-meetingroom-design.md)（v1.2）。单向：bizSys 为身份源，
> 不共享令牌、不共享会话；只共享一次性身份票据。

- `POST /auth/sso/ticket`（仅登录，不另设权限码）：签发 60 秒一次性票据；出参 `{ticket, ssoUrl, expireAt}`；
  `ssoUrl` 由 `sso.meetingroom.base_url` 服务端拼装，不接受前端传入跳转地址。
  限流每用户 10 次/60s；总开关关闭或地址未配置 → `20023`。
- `POST /auth/sso/verify`（**仅服务间**）：请求头 `X-API-Key`（0.54.0 治理：限流 / 调用历史 / 归属账号停用即失败），
  权限点 `auth:sso:verify`；请求 `{ticket}`；出参白名单 `{userId, username, name, email, deptName}`。
  票据 `GETDEL` 原子消费：二次使用 → `20024`；身份源侧实时回库查 `deleted/status`，停用 → `20026`；
  Key 无效 → `20021`；Key 未授予权限点 → `20025`。
- 管理侧 `GET/PUT /admin/sso`（`admin:setting:list/edit`）：开关 / 地址 / 票据 TTL，写 sys_config 即时生效；
  服务凭证不在配置内（API Key 管理页签发）。
- `/auth/me` 出参新增 `ssoMeetingEnabled`（侧栏入口注入依据）。
- 错误码 `20023`–`20026` 双侧登记（`app/core/response.py` + `frontend/src/api/types.ts`）。

## 0.58.0 全站统一上传设置中心

> 所有文件上传的格式/大小集中管理：总设置 + 分项设置（继承链）+ 域内天花板（交集语义）。
> 实现：`backend/app/common/upload_policy.py`（注册表 + 解析器）；配置落 `sys_config`，写入即生效。

**配置键与解析链**（扩展名；大小同理，键为 `.max_mb`）：

```
upload.<module>.allowed_ext  →  upload.global.allowed_ext  →  域内默认(spec.default_ext)  →  环境变量 UPLOAD_ALLOWED_EXT
```

- **域内天花板**（`spec.ceiling`，代码声明）：配置结果一律与之取**交集** —— 中心设置只能收紧、
  不能突破域内安全/功能边界（report 永远只有 pdf/doc/docx；feedback 不收可执行文件）。
  交集为空（配错）时回退天花板本身，保证上传可用。写入时即校验（分项覆盖必须是天花板子集，越界 → `10001`）。
- **大小硬上限**（`spec.size_cap_mb`）：feedback 20MB / avatar 5MB / logo 2MB / favicon 1MB / 计量证书 30MB，
  中心配置不可突破；`max_mb` 全局合法域 1–4096（0 = 清除该项）。
- **模块注册表**（18 项）：contract / contract_ai / crm / crm_import / oa / feedback / knowledge / report /
  portal / ai_knowledge / finance_ocr / metrology_cert / digital_asset / task_image / task_ocr / avatar / logo / favicon。
  数字模型（digital_asset）未配置时回落数模专用环境变量（`DIGITAL_ASSET_ALLOWED_EXT`/`DIGITAL_ASSET_MAX_MB`，默认 2048MB）。
- **知识中心旧键兼容**：`knowledge.upload.allowed_ext` / `knowledge.upload.max_mb` 仍被尊重，
  插入在「分项」与「总设置」之间；`GET/PUT /knowledge/settings` 行为不变。

**管理端点**（菜单「系统管理 → 平台配置 → 上传设置」，权限 `admin:upload:list` / `admin:upload:edit`）：

| 端点 | 权限 | 说明 |
| --- | --- | --- |
| GET | `/admin/upload-settings` | `admin:upload:list` | `{global: {configuredExt, configuredMb, envExt, envMb}, modules: [...]}` |
| PUT | `/admin/upload-settings` | `admin:upload:edit` | `{allowedExt?: string[]|null, maxMb?: number|null}`；未传键不改，`[]`/`0` 清除 |
| GET | `/admin/upload-settings/policy?module=` | **仅登录** | 单模块生效策略（上传组件取 accept/上限用）；未知模块 → `10001` |
| PUT | `/admin/upload-settings/modules/{module}` | `admin:upload:edit` | 分项覆盖；越界（超天花板/超硬上限）→ `10001` |
| DELETE | `/admin/upload-settings/modules/{module}` | `admin:upload:edit` | 清除分项覆盖（恢复继承） |

`modules[]` 行结构：`{module, labelKey, noteKey, allowedExt, maxMb, accept, source, ceiling, sizeCapMb, overrideExt, overrideMb, overridden}`；
`source ∈ module|global|default|env`（生效扩展名来自哪一层）。写操作均记审计
（`upload_settings_update` / `upload_module_override_update` / `upload_module_override_clear`）。

**消费方迁移**（全部改为 `resolve(db, "<module>")` 取参，端点路径/权限码/出参形状不变）：
合同附件与 AI 识别、CRM 附件与 Excel 导入、OA 表单附件、知识库文档、报告文件、门户附件、
AI 知识库附件、发票识别、计量证书（含旧证书导入）、数模资产、头像、Logo/Favicon、任务进度照片与样品识别。

**反馈附件新增 html/htm**：域内集合扩 `html`/`htm`（是否放行由设置中心决定）；`INLINE_TYPES` 不含 html →
下载强制 `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff`，无内联渲染（无存储型 XSS 出口）。

**前端**：`admin/pages/UploadSettings.vue`（总设置卡 + 分项表 + 配置对话框）；`UploadFiles` 组件新增可选
`accept` prop；合同编辑页附件与 AI 识别输入从 `policy` 端点拉取 accept。无新增错误码。

## 线上反馈批量整改（0.58.1 / 0.58.2）

### 错误码（双侧已登记）

- `70007 APPROVAL_NO_APPROVER`「审批节点无可用审批人，流程已阻断」：流程定义配置
  `approverEmptyAction/handlerEmptyAction = block` 时，节点解析不到任何审批人即阻断提交/流转
  （作业申请四类模板默认 block；抄送节点不受约束）。

### 新增端点

- `POST /project/costs/{cid}/price`（`project:cost:edit`，审计 `project_cost_price`）：工单完工
  自动生成的 0 元「待核价」成本行核价通道。仅 `source_type='work_order'` 行；`amount ≥ 0`；
  报价基线行仍拒绝（99117）；可重复核价纠错，审计记 old→new。
- `GET /asset/stock-available?itemId=&locationId=`（`asset:count:list`）：存货（×库位）可用库存，
  与盘点/出入库校验同一个 `_stock_available`——盘点单账面数回显不再与服务端算的差异打架。

### 出参/入参变更

- `GET /modelcenter/views/resource-cost` 与 `GET /modelcenter/bi/cost`：`byPeriod` 行改为
  `{period, baseline, actual}`（废除混合 `amount`——预算与实际不再相加）；`topProjects` 行改为
  `{…, baseline, actual, variance}`，按 actual 排序。
- `GET /safety/board`：`completion` 增加 `expectedCount`（应巡次数）；`doneCount` 改为封顶后的
  完成轮次；`rate` 恒 ≤ 100（旧口径「记录数÷计划数」量纲不一致可超 100%）。
- `GET /asset/items/all`：每行新增 `onHand`（现存数量）与 `lastInPrice`（最近一次有价入库单价）。
- `GET {ledger}/meta`：`fields[]` 新增 `min` / `max`（number/int 闭区间，null=不限），前端控件同步限界。
- `POST /project/shipments`（及 PUT）：`projectId` 改为远程选择器口径（refs 新增 `project_id` 类型，
  值仍是项目 id；校验存在 + 非 cancelled/closed）；`qty/weight/packageCount` 负数拒绝。
- `POST/PUT /asset/maint-orders`：`equipmentNo/orderType/content` 必填；`cost ≥ 0`；
  开始日期晚于完成日期拒绝（此前只有 complete 边守卫，创建畅通无阻）。
- `POST/PUT /asset/software-licenses`：`seats ≥ 0`、`cost ≥ 0`。
- `POST/PUT /asset/tool-loans`、样件借出：`dueDate` 早于 `loanDate` 拒绝（422）。
- `POST /ehs/{oven,env}-records`：确认边（confirm）必须给 `result`；烘箱 `bakeDate/temperature/durationHours`
  必填且 `temperature ≥ 0`、`durationHours > 0`；环境 `humidity 0–100`、`dust/noise/illuminance ≥ 0`、
  `recordDate` 必填；能耗 `recordDate/amount` 必填且 `amount ≥ 0`。
- `POST /quality/nonconformities`（及 PUT 改绑定三要素）：`sourceType='inspection'` 时校验来源检验单
  存在（91003）、零件号一致、判定「合格」的单不得建 NCR（91004）。
- `POST /mes/outsourcings/{id}/transition`（accept）：新增守卫——按外协单号反查来料检验单，
  未建检/未判定/判定不合格（处置非让步接收）一律 69004 阻断（未检先验）。
- `POST /mes/kittings/{id}/transition`（confirm）：缺件清单非空阻断（69004）；齐套态 PUT 不允许
  再写非空缺件清单（69002）。
- 审批通过 `mc_change_request` 的副作用升级：同项目 `in_progress` 工单自动置 `frozen`
  （发 `DocumentStatusChanged`，既有通知订阅照发）；`pending` 工单维持异常标记。
- 检验判定事件 E09 建 NCR 增加前置：`result == 'fail'`（此前先填处置再判合格也会建单）。
- 设备状态改 `fault` 时立即生成 `rule_type='fault'` 预警（幂等：同设备已有未关闭 fault 预警则跳过）
  并通知 `mc_equipment` 岗。
- 保养工单 `start` → 设备台账置 `maintenance`；`done` → 回 `idle`（非 critical 尽力而为，
  失败 SAVEPOINT 隔离留日志，不回滚工单流转）。
- 扫描类型 8 → 10：新增 `value_range`「数值越界」（EHS 烘箱/环境/能耗 + 发运的存量越界行）与
  `low_stock`「低库存预警」（`safety_stock > 0` 且现存低于安全库存，通知 `mc_warehouse`）；
  BI/QC 的 `live` 计数同步为 10 类。
- OA 数值字段支持 `props.min/max`（设计器/种子声明，服务端 `_validate_value` 强制 + 前端控件限界）。
- 前端：`main.ts` 注册全局 `errorHandler`（渲染期未捕获异常不再整站白屏，console 留堆栈 + 页顶提示）。

## 处置单资产源维度（0.59.1 · FB202612160003 #21①）

迁移 `b12b3c4d5e6_disposal_asset_kind`：`ast_disposal` 新增 `asset_kind`
（VARCHAR(16) NOT NULL DEFAULT 'asset'，索引 `ix_ast_disposal_asset_kind`）。
存量行全部是固定资产处置，`default='asset'` 即正确口径，**不回填**。

- `POST/PUT /asset/disposals`：入参新增 `assetKind`（`asset|equipment`，默认 `asset`）；
  `assetId` 按 kind 多态指向 `ast_asset.id` 或 `ast_equipment.id`。设备源校验：
  设备不存在 → `97010`；已报废 / 存在未完结处置单 → `97001`。
  设备无折旧账：创建快照 `originalValue` 取设备原值、`netValue` 为 **null**（不拿原值冒充净值）。
- `GET /asset/disposals`：`filters` 白名单新增 `asset_kind`；出参每行新增 `assetKind`。
- `POST /asset/disposals/{id}/complete`：设备源完成回写 `ast_equipment.status`
  （scrap 类 → `scrapped`，transfer → `idle`）并同步资源注册表；固定资产行为不变。
- `DELETE /asset/equipments/{eid}`：新增守卫——存在未完结处置单
  （`draft/approved` 且 `asset_kind='equipment'`）不可删除（`97001`）。
- `GET /asset/assets/{aid}`：关联处置列表按 `asset_kind='asset'` 过滤（多态 id 不串账）。
- 前端 `DisposalList.vue`：表单新增「资产来源」选择（**换源清空已选对象**——
  `asset_id` 是多态列，固定资产 id 与设备 id 会互相指错）；列表新增来源列、
  检索新增来源过滤；详情抽屉新增来源字段；`useEquipmentOptions` 候选排除已报废设备。

## 工作流治理与 OA 服务端草稿（0.59.2 · FB202612150016 #16 / FB202612150008 #8③）

### 超管兜底治理（#16①，种子侧）

- 新增 `_DEMO_USER_ORG_FALLBACK` 映射：`manager1 → DEPT_LEADER`、`leader1 → PARENT_DEPT_LEADER`。
  种子创建与 `_repair_user_nodes` 修复解析不到演示账号时，**不再一律退 ROLE super 兜底**，
  而是按组织岗位落节点，并给流程定义合并 `options.approverEmptyAction = "block"`
  （组织也解析不到人 → 提交阻断 70007，与 FB202612160001 的 fail-closed 口径一致）。
- **存量修复**：历史上已退成超管兜底的节点（approver_name 带「暂由超管审批」标记）在再跑种子时
  自动对齐到组织岗位并去掉标记；管理员手工配置的有效节点一律不动（幂等）。
- `tech1 / qa1 / hr1` **刻意不映射**（人员授权 / 人事事务是固定岗位节点，见 `_seed_flow` 注释），
  生产由管理员在「流程设置」里映射到实际岗位。
- 生产生效方式：重跑 `python -m app.seeds.init_data`（幂等）。

### 流程图读时兜底（#16 / #17 同根因）

- `GET /approval/instances/{id}`（instance_snapshot）：定义 `process_graph` 为 NULL 时
  （历史定义 / 企微导入）**读时按节点重建**（`build_process_graph`，不回填库）——
  「流程处理 / 我的申请」详情的流程图不再空白。

### OA 服务端草稿（#8③，新端点）

- `POST /oa/instances/draft`（`oa:apply`）：保存草稿，入参 `{formId, data, id?}`；
  **不校验必填**、不发起流程、不绑附件；序号/金额归一/公式重算照常。传 `id` = 更新自己的草稿，
  不传 = 新建（发 OA 号）。审计 `oa_draft_save`。
- `POST /oa/instances/{inst_id}/submit-draft`（`oa:apply`）：草稿原地转正 —— 完整校验
  （与 apply 同口径）→ 绑附件 → 走流程或直通。仅本人、仅 draft。审计并入 `oa_apply`（fromDraft=true）。
- `DELETE /oa/instances/{inst_id}`（`oa:apply`）：仅本人草稿，走回收站（`recycle.soft_delete`）。审计 `oa_draft_delete`。
- `oa_instance.status` 词表 + `draft`：`OA_STATUS_CN` / `instance_status_counts`（draft 计数）/
  模型注释三处同步；前端「我的申请」新增草稿页签与 继续填写 / 提交草稿 / 删除草稿 行操作，
  `ApplyForm` 支持 `?draftId=` 深链续填（保存草稿按钮改为服务端落库 + 本地缓存双写）。
- 越权口径：他人草稿不可见（列表按 applicant 过滤）、提交/删除 403。

### 流程处理后台干预（#16③）

- `AdminInstances.vue`：「详情」动作对**所有行**开放（此前非流转中单据操作列为「-」），
  抽屉复用 `GET /oa/instances/{id}`（`_can_view` 对 `oa:admin:handle` / super 放行）+
  实例快照（表单回显 / 流程图 / 时间线）；干预动作（改派/拉回/强制结束/AI 异常）仍仅限流转中。

## 排程手工入口与产能口径（0.59.3 · FB202612160005 #23）

- `POST /production/schedules`（`production:schedule:create`，**新端点**）：手工新增排程行。
  入参 `planId`（仅 draft/published 方案）· `taskId` 可选（选中则 task_no/task_name/priority
  以任务为准）· `resourceType`（equipment/person/vehicle/material）· 资源编码/名称至少一项 ·
  `planStart/planEnd`（结束必须晚于开始）。与全部已发布/已确认行做冲突预检：
  **冲突不阻断**，行标 `conflict` + 原因（与自动排期同口径；发布时仍有硬校验 99004）。
  `source='manual'`，审计 `schedule_create`。
- `POST /production/plans/auto`：任务全部没有七维资源分配时**快速失败 99005**
  （消息含可操作指引），不再落空方案让用户发布时撞 99001「方案内没有排程行」；
  部分任务被跳过时出参新增 `skippedTasks`（前端提示「N 个任务未配置资源分配」）。
- **产能可用系数口径变更**：`maintenance / fault` 由 0.5 → **0.0**（与 scrapped 同档）——
  维护/故障设备不再计入可用产能；可用工时 0 的设备利用率按 0 处理且不进平均利用率分母。
  `GET /production/capacity/board` 出参结构不变（`availableHours` 数值变化）。
- 前端 `ScheduleBoard.vue`：「新建方案」按钮（POST /plans 已有端点，此前 UI 未接）+
  方案详情「新增排程行」弹窗（任务远程候选 RemoteSelect / 资源类型 / 编码名称 / 数量单位 /
  起止时间 / 备注）。

## 审批链预览 / 采购催办 / 数模刀路拆分（0.59.5 · #18① / #17④ / #6）

- `GET /oa/catalog`：每表单新增 `flowDefinitionCode`（绑定流程 code；未绑定 = 空串）——
  申请页「审批链预览」据此调 `POST /approval/preview`（variables 只传 exposeVariable 字段当前值，
  条件分支按已填值推算；最终链以提交时引擎判定为准）。
- `POST /procurement/requests/{rid}/urge`（`procurement:request:list` + **发起人本人**或
  `procurement:request:edit` / `oa:admin:handle` / 超管）：给当前全部待办审批人各写一条站内通知
  （notify 统一去重，不改流程状态）；仅 `approving` 且流程 running 可催，否则 95001/
  「当前无待办审批人」。审计 `purchase_request_urge`。出参 `{requestId, urged}`。
- 导航：`McDigitalAsset`（数模与刀路）拆为 `McModelFiles`（数模管控）与 `McCamToolpath`（CAM 刀路），
  `ScanChecks`（扫描比对）并入 `McQuality`；旧目录进 `REMOVED_MENUS` + `RETIRE_ONLY_IF_EMPTY`
  （先迁空再下线）。菜单 name/path/权限码不变；存量库跑 `scripts/migrate_nav_zones.py`。

## 全面测试报告整改·第一波（0.59.6 · FB202612170001）

- **结算审批闭环（P0-1）**：种子新增 `settlement_approve` 流程定义（biz_type=settlement，
  部门负责人 → 分管领导两级）。`POST /finance/settlements` 行为变化：有启用定义且流程总开关
  启用时 → 创建即发起审批（status=approving，任务保持 finished；审批通过后 pending + 任务
  settled）；**总开关关闭 → 人工直通**（先判 flow_enabled，避免 70006 打死创建）；无定义 →
  直通（require_manual 放行）。`GET /approval/flow-capabilities` 的 settlement
  definitionReady 变为 true（submitFrom 仍为 ["rejected"]——创建已自动发起，重提仅限驳回后）。
- **流程定义单启用版本（P0-3）**：`PUT /approval/definitions/{id}` 启用某版本时自动停用同
  code 其它启用版本（出参不变；列表可见旧版本 enabled=0）。存量实例按 definition_id 锁定
  版本继续流转，不受停用影响。
- **种子流程 fail-closed（P0-4 代码侧）**：`_seed_flow` 对所有种子定义强制
  `options.approverEmptyAction=block` + `handlerEmptyAction=block`（存量定义同步补打，只动
  这两个键）；节点解析不到审批人 → 提交/流转阻断 70007。引擎默认策略（未配置时 auto_approve）
  不变。
- **检验单出参**：`GET /quality/inspections` 与 `/{rid}` 新增 `inspectorName`（账号批量解析
  姓名，解析不到回落账号）；导出列「检验人」改用 inspectorName。台账九件套新增可选
  `Ledger.enrich(db, items)` 批量富化钩子（列表/详情/导出调用）。
- **结项单入参**：`ClosureIn.closeDate` 不得晚于今天（422→10001 信封，消息「结项日期不能
  晚于今天」）；不填则审批通过时落当天（既有行为）。
- **字典**：task_type / task_owner_rule 的 windtunnel 项 label「风洞实验」→「风洞试验」
  （value 不变；存量库种子定向替换）。回收站登记 title 回落清单补 `label`（DictItem 等）。
- **前端展示（无接口变化）**：审批快照过滤纯数字 `*Id` 键；项目台账列 labelKey 中文化；
  油泥批次芯材/工序列译文；回收站「所属模块」列独立表头；工作台概览卡失败显示「—」+
  KeepAlive 切回重取；往来单位对话框重开清校验。

## 任务立项审批 / 税号校验 / 合同经办人（0.59.7 · FB202612170001 第二波）

- **任务提交语义**：种子新增 `task_approve`（biz_type=task，两级顺序）。
  `POST /task/tasks/{id}/submit`：开关启用且有定义 → `approving` + 审批实例；两级通过 →
  `in_progress`（`_handle_completed`）。**总开关关闭 → 人工直通**（`_submit` 先判
  `flow_enabled` 再解析定义，同结算单口径）。`flow-capabilities` 的 task definitionReady=true。
- **客户税号**：`CustomerIn` 新增 `taxLegacy`（bool，默认 false）；`tax_no` 非空且非旧证 →
  必须匹配 18 位统一社会信用代码 `USCC_RE`（GB 32100-2015 字符集，大小写不敏感），否则
  422→10001 信封。`crm_customer.tax_legacy` 列（迁移 `c12b3c4d5e6`，不回填）。出参新增
  `taxLegacy`。Excel 导入同样经 `CustomerIn` 校验（单行 ValidationError 不拖垮整批）。
- **合同经办人**：`ContractIn.handlerId` 给了即按主数据派生 `handlerName`（用户不存在 →
  10002）；前端经办人改为内部账号选择（`/admin/users/options`）。盖章类型字典
  `contract_seal_type`（value=中文，与存量自由文本/AI 解析结果兼容）。
- **字典管理页**：左栏 `minmax(240px, max-content)` 自适应 + nowrap（会话内反馈，无接口变化）。

## 岗位类型 / 关键岗位标记字典化（0.59.8 · 会话内反馈）

- 新增字典 `hr_position_type`（岗位类型）/ `hr_position_key_role`（关键岗位标记），
  种子值取自 `hr/constants.py`；字典管理 CRUD 不变，`GET /admin/dict/items?type=...`
  （仅登录）即前端下拉数据源。
- `POST/PUT /hr/org/positions`：`positionType` / `keyRole` 改按字典**启用值**校验
  （字典缺失回落内置常量）；字典外取值 → **63010**（此前 Pydantic 白名单报 422→10001，
  校验移至 `org_router::_assert_position_enums`）。
- 出参 `positionTypeText` / `keyRoleText` 由字典派生（含停用项，存量值不退裸码）；
  `GET /hr/org/options` 的 `positionTypes` / `keyRoles` = 字典启用项 {value, label}。
- 端点路径 / 权限码 / 响应形状不变；无迁移（纯种子 + 校验逻辑）。

## 部门类型 / 雇佣类型 / 学历字典化 + 保留字典值（0.59.9 · 会话内反馈）

- 新增字典 `hr_dept_type` / `hr_employ_type` / `hr_education`（种子值取自
  `hr/constants.py`）；`GET /admin/dict/items?type=...` 即下拉数据源。
- `POST/PUT /admin/depts`：`deptType` 按字典**启用值**校验（缺失回落常量），
  字典外 → **63010**；`dept_out.deptTypeText` 与部门导出列由字典派生。
- `POST/PUT /hr/employees`：`employ_type` / `education` 按字典启用值校验
  （`employee_router::_assert_employee_enums`），字典外 → **10001**（沿用此前
  Pydantic 白名单的信封）；`employ_status` 仍是 schema 状态机白名单，**不字典化**。
- **保留字典值**（`admin/router.py::RESERVED_DICT_VALUES`）：`hr_dept_type.site`
  （场所识别）与 `hr_employ_type.part_time`（兼职冲突校验）不允许删除/停用/改名，
  `DELETE/PUT /admin/dict/items/{id}` 违规 → **10001** + 明确文案（标签可改）。
- `GET /hr/org/options` 的 `deptTypes` = 字典启用项；`dict_label_map` 请求内记忆化。
- 无迁移（纯种子 + 校验逻辑）；端点路径 / 权限码不变。

## 单据编号全面自动生成 + 编号规则目录字典化（0.60.0 · 会话内反馈）

- **编号一律服务端按 `sys_number_rule` 自动发放，客户端传号被忽略**（不再报撞号错，
  而是另发新号）：
  - `_doc_no` 家族 22 处（EHS oven/waste/energy/destroy · MES clay_batch/work_order/
    change/am/coat/kitting/outsourcing · 质量 inspection/ncr/capa/audit · 维护
    maint_order/turntable_job · 计量 instrument/plan/agency/template/check/issue/
    record · 合规 install/mod · 发运 shipment）。
  - 安全三单：`PlanIn.plan_no` / `InspectionIn.record_no` / `HazardIn.hazard_no`
    **入参已移除**（传了也被 Pydantic 忽略）；更新不可改号。`HazardIn.record_no`
    是关联引用字段，保留。
  - 任务条目：`ItemIn.report_no` 已移除，`sync_items` 不再接受客户端覆盖。
- **保留人工的编号**（外部来源/设计例外）：`invoice_no`（税务发票号）· `cert_no`
  （机构证书号）· 检测外部报告号 · `prj_quote.version_no` · 数模 `asset_id`
  （0.36.0 设计：不传自动取 AF 号、编辑允许改）。
- **字典 `numbering_biz_type`**（70 类，种子 `NUMBER_BIZ_LABELS` 与 NUMBER_RULES
  同源）：编号规则页新建下拉与列表标签数据源。`NumberRuleIn.biz_type` 仍无白名单
  （API 可建任意类型；UI 下拉为字典全量目录）。
- 无迁移（纯代码 + 种子字典）；端点路径 / 权限码 / 响应形状不变。

## 主数据编码自动发号 + 项目主数据强制选择（0.61.0 · 会话内反馈）

- **主数据编码自动发放**：`POST /asset/items`（WL）· `/asset/warehouses`（CK）·
  `/asset/locations`（KW）· `/asset/prototypes`（YC）——`code` 入参保留但**被忽略**
  （恒自动发号，`next_asset_no` 含存量跳过试探）；`PUT` 不可改码。编号规则种子新增
  4 条（纯流水：`WL0001` 起，reset=none），字典 `numbering_biz_type` 同步 4 标签。
  存量手输编码不迁移。员工工号**暂留人工**（用户决策）。
- **项目经理/部门强制选主数据**：`POST/PUT /project/projects` 与 `POST .../from-contract`
  ——`managerName`/`deptName` 只传文本（无对应 ID，且项目/合同无兜底 ID）→ **10001**；
  名称一律由 ID 派生。from-contract 的 `contract.handler_id` 兜底经理；更新时项目
  已有 ID 不拒（存量文本保留）。前端只提交 ID。`customerName`/`contractNo` 文本通道保留。
- **场所编码格式校验**：`POST/PUT /admin/depts` 的 `siteCode` 非空时须匹配
  `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$`（非法 → 422→10001 信封）。
- 无迁移（纯代码 + 种子规则/字典）；响应形状不变。

## 制造域任务关联 / 审批 SLA / 观感修正（0.62.0 · FB202612170001 第三波）

【提交源：线上反馈 FB202612170001 · 提交者：杜庆丰（信息化） · 时间：2026-12-17 17:48:27 · 链接：https://portal.hmvic.cn/feedback/35】

- **制造域任务关联键（报告 §3.1 P1-1）**：`mes_work_order` / `mes_clay_batch` /
  `mes_change_request` / `qms_inspection` 新增 `task_id`（BIGINT NULL，**软引用**
  `task_task.id`，不建外键 —— 迁移 `d12b3c4d5e6`，存量不回填）。编号仅作展示、
  **ID 为关联主键**（草稿任务不占号）。
  - 字段规格：四个台账的字段规格新增 `task_id`（`ref_select`，ref=`task_id`）——
    创建/编辑提交字符串 id（服务端转 INT；空值 = 解除关联），出参回显 `taskId`。
  - refs 新 kind **`task_id`**（`modelcenter/refs.py::KINDS`）：key_col=`id`、
    name_col=`task_name`、`blocked=("stopped",)`、`search_col="task_no"`（候选可按
    编号搜索 —— `RefKind` 新增 `search_col` 字段，`options()` 的关键词匹配附加该列）。
    引用不存在 / 已停止 → mes 侧 `69003`、quality 侧 `91003`（各自 ref_code）。
  - 列表过滤：四个台账 `filter_cols` 放行 `task_id`（`?filters[task_id]=<id>`）。
  - 前端：`components/ledger/refOptions.ts::REF_KINDS` 登记 `task_id`（台账表单
    自动渲染远程下拉，走 `GET /modelcenter/ref-options?ref=task_id&q=`，仅登录）。
- **审批催办（报告 §2.5 P1-5）**：`POST /approval/instances/{instance_id}/urge`
  （**仅登录** + 服务端校验：发起人本人或超管，否则 403）。给当前全部 pending 待办
  审批人各写一条站内通知（`biz_type="approval_urge"`、link=`/approval`），不改流程
  状态。**同一实例每小时一次**：限流窗口 `sys_notify.create_time >= now() - 1h`
  **两侧都用数据库时钟**（`func.now() - INTERVAL 1 HOUR`）—— 部署环境 MySQL(UTC) 与
  应用(UTC+8) 差 8 小时，混比 Python 时钟窗口永不命中。重复催 → 10001；
  非 running → 70005；无待办 → 70001。审计 `approval_urge`。
  前端：流程中心「我发起的」页签 running 行的 ActionBar 催办按钮（Bell + 二次确认）。
- **审批超时扫描与升级**：`approval/timeout.py::scan_overdue`（不 commit）+
  `approval/scheduler.py`（每日 **08:20**，Redis 日锁 `approval:timeout:daily:{date}`
  fail-closed、复用 `BACKUP_ALLOW_NO_LOCK`；失败释放锁 + critical + 独立 session 审计
  `approval_timeout_scan_failed`；`main.py` lifespan 启停）。两级阶梯：
  - 滞留 ≥ `reminder_hours`（默认 **48**）→ 提醒当前待办审批人
    （`biz_type="approval_timeout"`）；
  - 滞留 ≥ `escalation_hours`（默认 **96**，倒挂时按提醒阈值处理）→ 升级通知
    （`biz_type="approval_escalation"`）给**审批人部门负责人**（主部门 `manager_id`
    起沿 `parent_id` 向上最多 3 级、排除本人、只取启用账号）+ **发起人**（兜底）。
  - 计时口径 = `approval_task.create_time`（依次签只建当前人的待办）；「现在」取
    数据库时钟（同上口径）。总开关关闭 → 直接返回 `enabled=False` 不发通知。
- **SLA 配置**：`GET/PUT /admin/automation` 响应新增 `sla` 块
  `{enabled, reminderHours, escalationHours}`；PUT 可带 `sla`（未带 = 不动）。
  落 `sys_config`：`approval.timeout.enabled|reminder_hours|escalation_hours`
  （阈值 1~720，倒挂 → 10001）。权限沿用 `admin:automation:list/edit`。
  前端「流程与事件开关」页新增「审批 SLA」卡片。
- **回收站观感（报告 §四.10/§四.18）**：类型列按 `admin.recycle.resource.*` 翻译
  （78 个资源码登记中英，未登记回落原文）；保留期文案明确全局口径。纯前端。
- **表单占位符（报告 §四.13）**：合同 / 任务表单主要字段占位符上下文化（中英 i18n）。
  纯前端。必填星号核实为已有（报告所见为生产旧版）。
- 测试：`tests/test_approval_timeout.py`（阶梯 / 解析 / 开关 / 催办 / 面板）；
  `test_mes.py` / `test_quality.py` 各加 task_id 用例；`tests/conftest.py` 补
  四表 `task_id` 列与索引（`_ensure_columns` / `_ensure_indexes`）。

## 选人下拉统一优化（0.89.0 · 会话内反馈）

- **`GET /admin/users/options`**（登录即可读）扩展：
  - `q` 匹配 `username / name / dept_name`，排序按「姓名精确 → 姓名前缀 → 账号精确 →
    账号前缀 → 包含 → id」；
  - `role`（角色 code，逗号分隔任一匹配）/ `dept_id`（`sys_user.dept_id`）限定候选范围；
  - `ids`（逗号分隔，≤100）按 id 批量回显已选人员：**不过滤启用状态**（已停用账号也要能
    显示姓名），已删除 / 不存在忽略；传入 `ids` 时忽略 `q`；
  - 出参新增 `deptName`（`sys_user.dept_name`）。
- **前端统一组件 `components/form/UserSelect.vue`**：
  - 未设范围且未输入关键词时不给候选（只显示「输入姓名、账号或部门搜索」提示），
    设了 `role` / `deptId` 时打开即列出范围内候选；
  - 已选值经 `ids=` 回显（编辑态不显示成数字 id）；选项右侧显示「账号 · 部门」消歧；
    支持 `multiple`、`clearable`；`@change` 第二参数带选中项（含 label）。
- **OA 表单 `user` / `contact` 控件**改用 UserSelect；表单设计器新增字段属性
  `props.userRole`（限定角色 code）/ `props.userDeptId`（限定部门 id）与说明文案。
- **全站选人下拉**（合同经办人、项目负责人、结算接收人、反馈指派、API Key 归属人、
  审批转办/加签、部门负责人、岗位 A/B 角、人事代理人、OA 表单可见范围、流程设计器
  节点选人/邮件收件人/空处理人转交、OA 管理转办、部门成员）统一替换为 UserSelect。
- `RemoteSelect` 新增 `requireQuery` 属性（默认 false）：打开下拉不先拉一页候选；
  台账 `person` 引用下拉开启，避免打开即列出前 30 个账号。

## 作业申请目录补充审批流字段（0.100.3 · 会话内反馈）

- `GET /oa/work-apply-catalog`（`oa:workapply:list`）返回项新增 `flowDefinitionCode: string`（未绑定为空串）、`sections`（标准化分区列表）、`formVersion: number`，供作业申请页内右栏直接预览审批链与渲染表单。发起与权限逻辑不变。

## OA 新申请页内布局与审批链审批人预览（0.100.2 · 会话内反馈）

- `POST /approval/preview`（登录即可）返回 `route[]` 元素新增可选字段：
  `approverNames: string[]`（按当前登录人作为发起人、`variables` 作为流程变量调 `_resolve_assignees` 解析出的启用审批人显示名，最多 20 个）、
  `approverNote: string`（未解析到审批人时的原因说明）。`condition` 节点 `approverNames` 恒为空数组；单个节点解析异常降级为空数组，不影响整体走向预览。

## OA 表单不停用编辑与版本隔离（0.100.1 · 会话内需求）

- `POST /oa/admin/forms/{form_id}/new-version`（`oa:admin:design`）：同 `key` 已有未删 `draft` 草稿时**幂等返回该草稿**（200/201 信封 `code=0`），否则创建 `max(form_version)+1` 草稿；源表单状态不变（`published` 保持已发布可发起）。
- `PUT /oa/admin/forms/{form_id}` 仍仅允许编辑 `draft` / `disabled` 行（`published` 直改返回 `62005`）；`POST /oa/admin/forms/{form_id}/publish` 成功后自动将同 `key` 其它 `published` 行置为 `disabled`。
- `POST /oa/instances/draft`：不传 `id` 新建草稿仍要求 `formId` 为 `published`；传 `id` 更新已有草稿时忽略 `formId` 跳转，钉死 `inst.form_id` 原版本与 `inst.schema_json` 快照，旧版 `disabled` 也可续填。
- `POST /oa/instances/{id}/submit-draft`：允许绑定版本 `status ∈ {published, disabled}` 且未软删的草稿提交，字段校验按 `inst.schema_json` 快照，流程按该版本 `flow_definition_id` 派发；提交走引擎后 `status` 正确回写为 `running`。
- 目录 `GET /oa/catalog` 与直接 `POST /oa/instances` 新建申请只认 `published` 版本（旧版直接发起返回 `62001`）。

## 文件管理独立模块与统一 ACL（0.100.0 · 会话内需求）

> 文件管理成为独立顶层导航分区（`FileManagement`）。权限统一收口在**同一张 `kb_permission` 表**
> 与同一个判定引擎 `app/modules/knowledge/acl.py`，同时服务知识库文档、业务附件与未来 NAS 路径。

### 数据模型变更（迁移 `l12b3c4d5e6`）

- `kb_folder.inherit_perm`（INT，默认 1）：0 = 该文件夹切断上级 ACL 继承，只看自身与直接授权。
- `kb_permission` 新列：`resource_key`（VARCHAR(512)，默认 `''`，存附件 `domain` 或 `path` 规则的路径）、
  `effect`（`allow` / `deny`，默认 `allow`）、`actions`（VARCHAR(255) 能力 CSV，空则按 `perm` 档位展开）、
  `propagate`（INT 默认 1，0 = 只对当前对象生效、不向子级继承）。索引 `ix_kb_permission_effect`。
- `resource_type` ∈ `space` / `folder` / `document` / `attachment` / `path`（`path` 时 `resource_id=0`、`resource_key` 为规范化路径前缀）。
- 能力位 8 个：`browse` `preview` `download` `upload` `edit` `delete` `share` `manage`；
  档位展开：`read` = 浏览+预览+下载，`edit` = +上传+编辑，`manage` = 全部 8 项。

### 企业文件设置 `GET / PUT /knowledge/settings`

- 既有返回：`allowedExt` / `maxMb` / `previewMaxChars` / `defaultAllowedExt`。
- 新增返回（PUT 同名字段可选传入，未传 = 不动）：
  `storageBackend`（`local|nas`）、`storageRoot`（自定义存储根目录，空 = 默认 `uploads`）、
  `effectiveStorageRoot`（当前实际生效根目录绝对路径，只读）、
  `sharedDefaultRead`（默认 `true`）、`allowExternalLink`（默认 `true`）、`allowSelfAcl`（默认 `true`）、
  `linkDefaultExpireDays`（默认 7，0 = 永不过期）、`linkDefaultPerm`（`read|upload|edit`）、
  `quotaEnabled`（默认 `false`）、`personalQuotaMb`（默认 10240）、
  `auditDownload`（默认 `true`）、`auditPreview`（默认 `false`）。
- 全部开关真实生效：关 `allowExternalLink` 后创建外链报 `94012`；关 `allowSelfAcl` 后非 ACL 管理员/超管
  自行授权报 `94002`；`quotaEnabled` 后超配额上传/新建版本/建文档报 `94010`；外链创建不传 `perm`/`expireDays`
  时按 `linkDefaultPerm` / `linkDefaultExpireDays` 落库。
- `POST /knowledge/settings/storage-test`（`knowledge:setting:edit`）：入参 `{storageRoot?}`，
  对目标目录真实写入并删除探针文件 + `statvfs` 读容量，返回
  `{ok, path, writable, totalGb, freeGb, latencyMs, message}`。

### 统一文件中心 `/knowledge/filehub/*`

- `GET /knowledge/filehub/overview`（登录）：文档/附件/空间/容量/ACL/外链概览统计，持 `knowledge:acl:list` 额外下发治理指标。
- `GET /knowledge/filehub/counts`（登录）：`{all, kb, attachment}`。
- `GET /knowledge/filehub/items`（`knowledge:document:list`）：参数 `source=all|kb|attachment`、
  `domain`（业务域过滤）、`q`、`page`、`size`。返回 `page_result` 列表项
  `{rowKey, source, domain, domainLabel, id, title, fileName, ext, size, updateTime, ownerName, pathLabel, documentId?, attachmentDomain?, caps[], perm, permLevel}`。
- `GET /knowledge/filehub/attachments/{domain}/{aid}/preview` 与 `/download`（登录）：
  校验父单据未删 + `preview` / `download` 能力（**只给预览权限时下载返回 94002**）；预览返回 JSON 片段（复用 `knowledge/preview.py`），下载返回文件流。
- `GET /knowledge/filehub/lookup?type=space|folder|document|attachment&q=`（`knowledge:acl:list` 或 `knowledge:document:share`）：
  ACL 目标候选 `{items: [{id, resourceKey, label, sub}]}`。

### 统一 ACL 管理 `/knowledge/acl*`

- `GET /knowledge/acl`（`knowledge:acl:list`）：分页参数 `page`/`size`/`q`/`resourceType`/`effect`（及 `status=allow|deny`），
  返回规则列表（含 `targetLabel` / `subjectName` / `actions` / `effect` / `propagate` / `expireAt` / `expired`）。
- `GET /knowledge/acl/counts`（`knowledge:acl:list`）：`{all, allow, deny}`。
- `POST /knowledge/acl`（`knowledge:acl:edit`）、`PUT /knowledge/acl/{aid}`（`knowledge:acl:edit`）：
  入参 `AclRuleIn` `{resourceType, resourceId, resourceKey?, subjectType, subjectId, subjectName?, effect, perm, actions[], propagate, expireAt?}`；
  重复规则报 `94011`，非法路径/主体报 `94013`（或 `10001`）。
- `DELETE /knowledge/acl/{aid}`（`knowledge:acl:edit`）：软删进回收站。
- `GET /knowledge/acl/effective?resourceType=&resourceId=&resourceKey=&userId=`（`knowledge:acl:inspect` 或 `knowledge:acl:list` 或目标 manage 权限）：
  返回 `{caps, level, perm, targetLabel, userName, trace: {cap: {allowed, sourceLabel, viaLabel, inherited}}}`。
- `GET /knowledge/acl/by-subject?subjectType=&subjectId=`（`knowledge:acl:list`）：按人员/角色/部门反查授权规则。
- 文档既有 `GET/PUT /knowledge/documents/{id}/permissions` 升级支持 `effect`/`actions`/`propagate`/`expireAt`，与 ACL 中心同源。

## 运行指标 /metrics
- `GET /metrics/runtime`（需 `admin:setting:list`）→ `{version,uptimeSec,totalRequests,byClass,slowRequests,slowThresholdMs,avgDurationMs,maxDurationMs,inFlight,topSlowRoutes,dbPool}`；`?format=prometheus` 返回 Prometheus 文本格式。
- 日志：`LOG_FORMAT=json` 时输出结构化 JSON 行（含 `traceId`）；请求耗时超过 `SLOW_REQUEST_MS`（默认 1500ms）打 WARNING 慢请求日志。

---

## 0.101.0 项目管控导航迁移与审批业务类型目录

- **新增** `GET /api/v1/approval/biz-types`（仅需登录，权限 `get_current_user`）：返回 `[{value, label}]`，覆盖全部 `registry.BINDINGS` 的 `biz_type` 与 `oa`，按常用类型优先排序；用于流程待办业务类型下拉与导出标签。
- `POST /api/v1/production/plans/{pid}/publish`：发布时新增发布 `SchedulePlanPublished` 事件（参数契约与响应不变）。
- 任务 `POST /api/v1/task/tasks/{tid}/finish`：完成时发布 `TaskCompleted` 事件（参数契约与响应不变）。
- 采购出入库上限校验 `POST/PUT /procurement/stock-orders` 入库（`order_type=in` 且挂 `contract_id`）：累计已入量同时计入关联 `ast_receipt` 已验收合格数量，超上限报 `95003`（`PROCUREMENT_INVALID_STATE`，沿用原错误码）。
- 菜单结构：`BizProjects`（项目管控）父目录由 `BizSystem` 改为 `ModelCenter`（位于 `McProject` 之后），子菜单与权限码不变；存量库跑 `scripts/migrate_nav_zones.py` 迁移。

---

## 0.102.0 运营事项中心、合同交付物与跨中心拆单

- **运营事项**（`app/modules/opsitem`）：`GET /api/v1/ops-items`（`viewScope=mine|all`，`status`/`item_type`/`priority` 过滤，`filters[...]`）、`GET /ops-items/counts`、`POST /ops-items/{id}/action`（body `{action: claim|resolve|close|reopen|cancel|assign, resolution, assigneeId}`）。
- **合同**：`ContractIn` 与详情出参新增 `finalTaskType` / `bizBlock` / `leadCenter` / `isSubcontract` / `subcontractScope` / `deliverables[]`（`deliverables` 为 `None` 时后端不改交付物；传数组差量同步）。新增 `POST /contract/contracts/{cid}/deliverables/{did}/attachments`（multipart `file`），下载/删除复用 `/contract/attachments/{file_id}`（内部按归属解析父交付物与合同）。
- **任务/委托**：`TaskIn` 新增 `executorId`/`projectId`/`parentTaskId`/`deliverableId`/`finalTaskType`；任务列表 `filter_cols` 新增 `entrust_id`、`project_id`、`parent_task_id`、`executor_id`；新增 `GET /api/v1/task/routing-options`（登录可读）、`POST /api/v1/task/tasks/batch-link-contract`（`task:edit`，body `{taskIds, contractId}`）、`POST /api/v1/task/entrusts/{eid}/split-dispatch`（`task:entrust:dispatch`，body `{items:[{finalTaskType,center,taskName,ownerId,executorId,deptId,planStartDate,planFinishDate,projectId,deliverableId,itemIds,durationHours}], requestId, partial, createParent, parentTaskName, parentOwnerId}`）。
- 模板详情 `_template_out.items[]` 新增 `taskType` / `bizBlock` / `center`；迁移 head `m12b3c4d5e6`。

---

## 0.103.0 排程日历、物料预留申领与工具仪器借用

- **排程**：`GET/PUT /api/v1/production/calendar`（`sys_config` `production.calendar`）；`POST /production/plans/{pid}/publish` 新增 query `confirmPartial`（默认 false，冲突行未确认时不发布并报 99004）；新增 `PUT /production/plans/{pid}/schedules/batch`（body `{rows:[{id,planStart,planEnd,quantity}], changeReason, version}`）、`POST /production/plans/{pid}/revisions`（body 可空 `{}`）、`POST /production/plans/{pid}/recalc`（body `{taskIds?, version?}`）。`ProdPlan` 出参加 `basePlanId/revisionNo/changeReason/dirtyFlag`。
- **物料申领**（prefix `/asset`，权限码 `asset:materialReq:{list,create,edit,delete,submit}`）：`GET /material-reqs`、`GET /material-reqs/counts`、`GET/PUT/DELETE /material-reqs/{rid}`、`POST /material-reqs`、`POST /material-reqs/{rid}/submit|cancel|create-outbound|to-purchase-request`。流程类型 `material_req`（未配定义默认直通 `approved`）。
- **工具/仪器借用**：`ToolLoanIn` 新增 `targetType(tool|instrument)`/`instrumentId`/`taskId`/`projectId`/`planId`，`toolId` 在仪器借用时可空；`LoanReturnIn` 新增 `returnCondition`；新增 `POST /asset/tool-loans/scan-overdue`（权限 `asset:toolLoan:edit`）；列表 `filter_cols` 增 `target_type/task_id/instrument_id`。每日 08:00 调度自动追加借用扫描。
- 新菜单 `MaterialRequisition`（`/asset/material-reqs`，挂在 `StockManagement` 分组下）；迁移 head `n12b3c4d5e6`。

---

## 0.104.0 齐套自动核算、六维校核与维保自动计划

- **齐套**：`mes_kitting` 增 `task_id`/`manual_note`/`confirmNote`/`lastRecalcAt` 出参；新接口 `GET /mes/kittings/{kid}/lines`、`POST /mes/kittings/{kid}/recalc`（权限 `mes:kitting:recalc` 或 `mes:kitting:edit`）、`POST /mes/kittings/{kid}/confirm-kit`（body `{acknowledgeUnknown, note}`，权限 `mes:kitting:confirm`）、`PUT /mes/kittings/{kid}/context`（body `{taskId, manualNote}`）、`POST /mes/kittings/{kid}/lines`（人工补充检查行）。
- **六维校核**：`POST /production/six-m-check`（权限 `production:schedule:list`，body `{taskIds:[...]}`，≤50 个），返回 `{items: [{taskId, taskNo, taskName, overall, dimensions:[{key, label, status, checks:[{name, status, reason}]}]}]}`；分配接口 `AssignmentIn` 增 `docId`/`instrumentId`/`envZone` 入参及出参。
- **维保**：`POST /asset/maint-orders/auto-plan`（权限 `asset:maintOrder:create`）幂等预生成保养工单；保养完工钩子自动更新设备 `last_maintain_date`/`next_maintain_date`；工单开工 `mes_work_order` start 边使用复合守卫 `work_order_start_guard`。迁移 head `o12b3c4d5e6`。

## 0.105.0 集成真实通道、Outbox 队列与审批中心视图

- `POST /api/v1/integration/links/{lid}/test`（权限 `integration:link:edit`）→ 请求体 `{toEmail}`（email 通道）或 `{userId}`（wecom 通道内部用户 ID）→ `{ok, message, lastTestAt}`；失败先落 `lastTestAt/lastTestResult` 与审计 `integration_link_test` 并 commit 再抛错误码。连接出参新增 `configReady` / `usable` / `unreadyReason` / `lastTestAt` / `lastTestResult`。
- `intg_job` 出参新增 `isStub`（0/1）、`errorKind`、`nextRetryAt`、`idempotencyKey`；手动 `POST /integration/jobs/{jid}/retry` 改走真实同步执行器（未配凭据/外部失败仍先落 `failed` 再抛错）。`POST /integration/jobs/{jid}/stub` 生产默认禁用。
- 审批列表/计数/抄送/导出新增查询参数 `bizBlock`（逗号分隔板块码），`/approval/tasks` 另增 `viewScope`（`mine` 默认 / `center` 中心只读视图）。列表项新增 `bizBlock` / `bizBlockLabel` / `rejectReason` / `pendingHours` / `slaLevel`。
- `GET /api/v1/workbench/ops-metrics?center=`（仅登录）→ `{center, centerLabel, bizBlock, taskInProgress, taskDraft, taskOverdue, contractApproving, openOpsItems, materialShortageItems, kittingShortage, toolLoanOverdue, runningApprovals}`。
- 角色接口 `RoleIn` / 出参新增 `centerScope`（中心码 CSV，如 `"wt,cfd"`）。
- 新增 `sys_config` 开关：`integration.auto_enqueue.enabled`（默认 false）、`integration.worker.enabled`（默认 true）、`integration.unready_policy`（`skip` / `queue`）、`integration.retry.backoff_minutes`（默认 `2,10,30`）、`integration.allow_stub_in_prod`（默认 false）。

## 0.106.0 外协 11 节点与三方交接协同

全部端点前缀 `/api/v1/mes`，复用权限码 `mes:outsourcing:list`（查询）与 `mes:outsourcing:edit`（操作）：

- `GET /outsourcings/{rid}/nodes` → `{items, standardCount, optionalNodes}`；`POST /outsourcings/{rid}/nodes`（body `{nodeName, nodeCode?}`）新增自定义节点（初始 `pending`）。
- `POST /outsourcings/{rid}/nodes/{nodeCode}/confirm`（body `remark/ownerName/noMaterialHandover/assetId/revision`）· `/progress`（body `note, progressPct, expectedFinishDate`）· `/skip`（body `reason` 必填）。
- `GET /outsourcings/{rid}/handovers` · `POST /outsourcings/{rid}/handovers`（body `{quantity, stockOrderId?, remark}`）· `POST /outsourcings/{rid}/handovers/{hid}/confirm`（body `{part: project|warehouse|supplier}`）· `POST .../cancel`（body `{reason}`）。
- `POST /outsourcings/{rid}/purchase-drafts`（body `{withContract: bool}`）→ 只建 `draft` 采购申请/合同草稿并回填关联，返回 `{requestId, requestStatus, contractId, contractStatus}`。
- `GET /outsourcings/{rid}/trace` → 四元组 + 数模版本/采购链/交接/检验/NCR/CAPA/成本/变更聚合；`POST /outsourcings/{rid}/archive`（仅 `accepted`）归档锁定；`POST /outsourcings/scan-overdue` 手动触发逾期提醒扫描。
- 外协列表/详情出参新增 `projectId/supplierId/itemId/assetId/requestId/contractId/iqcInspectionId/reviewPassed/archivedAt/iqcRealResult/iqcInspectionNo/supplierName`；`price` 明确为外协总金额。

## 0.107.0 供应商准入、证照名录与考察审核

所有接口前缀 `/api/v1/crm/suppliers`，响应统一信封：

- 总览与状态：`GET /overview`（`crm:supplierCert:list`，支持 `q`/`lifecycleState`/`admit_status`/`cooperation_status` 筛选，出参含 `lifecycleCounts`）；`POST /customers/{customer_id}/status`（`crm:supplierCert:status`，body `{action: suspend|resume|freeze|eliminate, reason}`）。
- 证照：`GET/POST /certs`、`PUT/DELETE /certs/{cid}`（权限 `crm:supplierCert:list/create/edit/delete`）；`POST /certs/{cid}/verify`（人工验真）；`POST /certs/{cid}/attachment`（multipart `file`）、`GET /certs/{cid}/attachments`、`GET /certs/{cid}/attachment/{aid}/download`；`POST /certs/scan-due`（`crm:supplierCert:edit`）。
- 名录快照：`GET /snapshots` · `POST /snapshots/publish`（`crm:supplierCert:snapshot`）· `GET /snapshots/diff?fromId=&toId=` · `GET /snapshots/{sid}`（含 `signatureValid` 与历史时点 `items`）。
- 审核模板：`GET/POST /audit-templates` · `GET /audit-templates/export`（JSON 下载文件）· `POST /audit-templates/import`（body `{templates:[...]}`）。
- 审核单：`GET /audits` · `GET /audits/counts` · `POST /audits` · `GET /audits/{aid}` · `PUT /audits/{aid}` · `POST /audits/{aid}/scores` · `POST /audits/{aid}/submit`（走 `supplier_audit` 审批流）· `POST /audits/{aid}/ncrs`（幂等生成 NCR 与 8D CAPA 草稿）；权限前缀 `crm:supplierAudit:list/create/edit/submit/ncr`。
- 绩效卡：`GET/POST /scorecards`（`POST` 需 `crm:supplierCert:scorecard`）。
- 往来单位列表/详情出参新增 `admitStatus/cooperationStatus/admitStage/riskLevel/lifecycleState`，`filter_cols` 新增 `admit_status/cooperation_status`。审批类型新增 `supplier_audit`（业务类型目录与流程开关面板自动出现）。

## 0.108.0 分包协同与外部供应商门户

- 内部任务分包端点（前缀 `/api/v1/task`，权限见括号）：
  - `GET /tasks/{tid}/subcontract`（`task:list`）· `PUT /tasks/{tid}/subcontract`（`task:subcontract:edit`，body `{subcontractSupplierId, subcontractAgreementNo, subcontractScopeConfirmed}`）。
  - `POST /tasks/{tid}/subcontract/consent-attachment`（multipart `file`，`task:subcontract:consent`）· `GET .../consent-attachment/{aid}/download`（`task:list`）· `POST .../consent`（body `{clientConsentStatus, clientConsentBy, note}`，`task:subcontract:consent`）。
  - `POST .../confirm`（body `{overrideNote?}`，硬门禁开关关闭时有缺项必填 `overrideNote`）· `POST .../result`（body `{resultStatus: received|accepted|rejected, note}`，`accepted/rejected` 时 `note` 必填）· `POST .../sample-out`（body `{sampleIds:[], note}`）。
- 报告：`PUT /api/v1/report/reports/{rid}/subcontract`（`report:create`，body `{hasSubcontract?: bool, subcontractNote?: string}`）；报告详情/列表出参新增 `hasSubcontract`/`subcontractNote`；签章接口自动在叠章前注入分包声明 PDF 并按开关校验门禁。新错误码：`60026 TASK_SUBCONTRACT_GATE`、`61005 REPORT_SUBCONTRACT_GATE`（双侧登记）。
- 外部供应商门户（前缀 `/api/v1/portal/supplier`，认证为门户 `Bearer token`，按 `perm_scope` 守卫）：
  - `supplier_profile` 范围：`GET /profile` · `PUT /profile/contact` · `GET /certs` · `POST /certs` · `PUT /certs/{cid}` · `POST /certs/{cid}/attachment` · `GET /certs/{cid}/attachment/{aid}/download` · `GET /rectifications` · `POST /rectifications/{ncr_id}/submit`（body `{containment, rootCause, corrective}` 三必填）。
  - `outsourcing` 范围：`GET /outsourcing` · `POST /outsourcing/{oid}/progress`（body `{nodeCode, note, progressPct, expectedFinishDate?}`）· `POST /outsourcing/{oid}/handovers/{hid}/confirm`（只确认供应商方）。
- 供应商门户账号管理：`POST /api/v1/procurement/partners` 与 `PUT /partners/{pid}` 支持可选 `permScope`（仅 `tender`/`visit`/`supplier_profile`/`outsourcing`；协同 scope 必须已绑 `customerId`；变更即吊销该账号门户会话），出参新增 `permScope`。

## 0.109.0 发运运单段/轨迹与维保备件

- 发运扩展（前缀 `/api/v1/project`，权限复用 `project:shipment:list` 查询 / `project:shipment:edit` 操作）：
  - `GET /shipments/{sid}/legs` · `POST /shipments/{sid}/legs` · `POST /shipments/{sid}/legs/{leg_id}/status`（body `{status, locationText?, description?, quantity?, exceptionType?: damage|reject, happenAt?}`）。
  - `GET /shipments/{sid}/events` · `POST /shipments/{sid}/events`（只读 + 只追加，**无 PUT/DELETE**；body `{eventType, refEventId?, legId?, happenAt?, locationText?, quantity?, description?, operatorName?}`）。`exception_resolved` 必须传 `refEventId` 指向本发运单未闭环的 `reject/damage` 事件。
  - `GET /shipments/{sid}/relations` → `{freights, sampleHandovers, prototypeLoans}`（白名单只读，不自动核销借还）· `POST /shipments/{sid}/freights/link`（body `{freightId, legId?}`）。
  - 发运九件套出参经 `enrich` 新增 `kittingTotal`/`kittingReady`/`taskCompletion`/`unresolvedExceptionCount`/`legCount`/`freightCount`；开关 `shipment.strict_sign_gate` / `shipment.ready_gate_enabled` 默认 false。
- 维保备件（前缀 `/api/v1/asset`）：
  - `GET /maint-orders/{mid}/spare-reqs`（`asset:maintOrder:list`）· `POST /maint-orders/{mid}/spare-reqs`（`asset:maintOrder:edit`，body `{warehouseId?, items:[{itemId, reqQty, purpose?}]}`，创建 `source_type='maintenance'` 物料申领草稿）· `POST /maint-orders/{mid}/recalc-cost`（`asset:maintOrder:edit`，按已确认出库流水重算 `cost`）。
  - 物料申领列表 `/asset/material-reqs` 的 `filter_cols` 新增 `source_id`。

## 0.110.0 样品全生命周期、员工培训、学习园地与 AI 检索 ACL

- 样品生命周期（前缀 `/api/v1/task`，读 `task:sample:list`，写 `task:edit`）：
  - `GET/PUT /samples/{sid}/lifecycle` · `POST /samples/{sid}/dispose`（body `{mode: return|destroy, note, destroyId?}`；`destroy` 不传 `destroyId` 返回 `destroyDraft` 草稿，传 `destroyId` 要求该销毁单 `status='destroyed'`）· `POST /samples/{sid}/destructive-check`（body `{note?}`）。
  - 样品出参新增 `ownerType/storageCondition/retentionUntil/destructiveAllowed/disposedAt`。
- 培训课程（`/api/v1/hr`，权限 `hr:trainingCourse:list/create/edit/delete`）：`GET/POST /training-courses`、`GET/PUT/DELETE /training-courses/{cid}`。
- 培训记录（`/api/v1/hr`）：
  - `GET /training-records`（`hr:trainingRecord:list`，支持 `userId` 与 `filters[user_id]`）· `GET /training-records/counts`（`hr:trainingRecord:list`）· `POST /training-records`（`hr:trainingRecord:create`）· `GET/PUT /training-records/{rid}` · `POST /training-records/{rid}/confirm`（`hr:trainingRecord:confirm`）· `POST /training-records/{rid}/apply-authorization`（`hr:trainingRecord:auth` → 返回 `{authId, authNo, authStatus:'draft', recordId}` 授权草稿，不提交不激活）。
  - `GET /training-records/mine`（仅登录，查本人培训记录）· `POST /learning/scan-training-expiry`（`hr:trainingRecord:edit`）。
- 学习园地（`/api/v1/hr/learning`，文件操作仅登录 + 知识库统一 ACL `preview` 能力校验）：
  - `GET /materials`（`q/page/size`）· `GET /preview/{doc_id}` · `GET /records`（有 `hr:learning:review` 看全部，否则仅本人）· `POST /records`（自报 `{resourceId, durationMinutes, progressPct, learnDate?, note?}`）· `POST /records/{lid}/review`（`hr:learning:review`，`{action: confirm|reject, confirmedHours?}`）。
  - `POST /learning/ai-sync`（**权限 `admin:ai:knowledge`**，body `{documentId, visibility?: role|creator, visibleRoles?: string[]}`）→ 显式收录到 AI 知识库，仅允许 `role`/`creator` 可见范围（默认 `creator`）。
- AI 知识库条目：`KnowledgeEntryIn` 与列表/详情出参新增 `visibility`（`all|creator|role` 默认 `all`）和 `visibleRoles`（camelCase 别名；角色码 CSV，同时接受 snake_case `visible_roles`）。`/ai/knowledge/ask`、`/ai/knowledge/search` 与全局助手知识检索按当前用户 `visibility` 过滤。
- 新开关：`sample.destructive_gate_enabled`（默认 false）、`sample.retention_warn_days`（15）、`hr.training.expire_warn_days`（30）。F01 复用既有 `POST /asset/resources/sync` 与 `GET /asset/resources/{rid}`（`eventItems` 履历）。

## 0.111.0 线上反馈批次接口变更

- 评审附件（前缀 `/api/v1/project`，`EnvelopeRoute` 信封；下载带 `Content-Disposition` 原样返回文件流）：
  - `POST /review-attachments/upload`（multipart `file`，权限 `project:review:create` 或 `project:review:edit` 任一；走上传设置中心 `project_review` 策略）→ `{id, name, url, size, contentType, ownerType, ownerId}`。
  - `GET /review-attachments/{aid}/download`（权限 `project:review:list`；校验所属评审未删，未绑定附件仅上传人或编辑权限可见）。
  - `DELETE /review-attachments/{aid}`（`project:review:edit` 或上传人本人；已关闭评审的附件不可删）→ `{id, deleted: true}`。
  - 评审入参 `ReviewIn` 新增 `customerParticipants`（客户姓名逗号分隔）、`internalParticipantIds`（内部用户 id 数组）、`attachmentIds`（附件 id 数组）；出参新增 `customerParticipants`、`internalParticipantIds`、`internalParticipantNames`、`attachments`。
- 工艺模板（前缀 `/api/v1/project`）：
  - `POST /templates`（`project:template:create`）· `PUT /templates/{code}`（`project:template:edit`，支持改 `code`）· `POST /templates/{code}/copy`（`project:template:create`，body `{newCode, name?}`）· `DELETE /templates/{code}`（`project:template:delete`，支持 `?dry_run=1` 预演）。
  - `items[]` 全字段自定义，按数组顺序重排 `seq`；`workCatalog[]` 元素支持 `{name, category: 'person'|'equipment', hours?: number}`。
- OA 与审批：
  - 组织类审批节点 `approverValue` 支持 `form:<表单人员字段key>`（代他人申请时按被代提人员解析组织负责人，自审排除主体本人）；`/approval/preview` 同样生效。
  - 审批中心列表项（todo/initiated/done/cc）新增 `score`（OA 表单 `score` 字段值，无则 `null`）；`GET /oa/instances/my` 列表项同样带 `score`，并支持 `filters[category]`、`filters[form_key]`。
  - 月度考核 `wc_staff_monthly_review` 由迁移写入 `score` 字段及节点权限（节点可编辑必填、`0-100`），填报时隐藏并剥离客户端值。
  - 请假半天 `daterange`（`props.halfDay=true` + `autoDaysKey`）由服务端权威计算目标天数字段值。
- Alembic head 更新为 `v12b3c4d5e6`（`down_revision = u12b3c4d5e6`；含 `prj_review` 两列、OA 存量终态对齐、差旅/报销 `form:` 节点与月度考核 `score` 配置）。

## 0.112.0 反馈处理自动邮件通知

- 反馈开发者回复端点 `POST /api/v1/feedback/feedbacks/{fid}/replies`（含 `feedback_api.py resolve` 走的 `kind=fix` 回复）及定级 `POST /feedback/feedbacks/{fid}/triage` 在触发 `_notify_reporter`（非内部、非本人自回复）时，自动向提出者邮箱发送 SMTP 通知邮件，内容含处理说明与详情链接 `https://portal.hmvic.cn/feedback/{id}`。
- 邮件为尽力而为旁路通知（失败仅记日志，不影响原接口响应与状态）；开关 `sys_config.feedback.email_notify.enabled`（默认 `true`），基址 `feedback.public_base_url`。无新端点、无表结构变更。

