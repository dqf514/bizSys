# 资产计量与校准设计（B1a，0.45.0）

> 来源：`资域智管系统`（Java/Spring Boot + Vue 3）的计量子域，选择性移植进 bizSys 的
> Python/FastAPI + Vue 3 单栈。只搬**业务规则与信息架构**，不搬代码、表结构与前端页面。

## 1. 范围

本批落地**核心计量闭环**：

```
资源注册表 → 器具台账 → 检定/校准计划 → 证书版本库 → 到期预警 → 超期自动停用
```

后续批次：

| 批次 | 内容 |
| --- | --- |
| B1b（0.46.0） | **已落地**：强检器具/类别标准、期间核查、测量不确定度、标准物质（CRM）、量值溯源链 |
| B2（0.47.0） | **已落地**：17 位 7 段统一码、别名表、资源总控台、GB/T 14885 分类（216 条）、其他对象域批量同步 |
| B3（0.47.0） | **已落地**：检测登记拦截 / 报告签章前置闸门 / 影响追溯 / 证据包 JSON / IQ-OQ-PQ / 改装单 |
| B5（0.48.0） | **已落地**：旧 `ast_calibration` 收敛为只读归档、旧证书文件搬进统一附件、标签二维码 / 扫码直达 / 扫码盘点 |
| B6（0.49.0） | **已落地**：证书复核接审批引擎 + B9 电子签名（复核人 ≠ 录入人，驳回撤销效力） |

## 2. 数据模型

| 表 | 说明 |
| --- | --- |
| `ast_resource` | 资源注册表（最小版）：身份 / 分类 / 生命周期 / 财务 / 计量状态 |
| `ast_resource_event` | 资源生命周期事件（`AppendOnlyModel`，只追加） |
| `ast_metrology_instrument` | 器具台账：周期、到期日、计量结论、强检、限用、免校 |
| `ast_calibration_plan` | 检定/校准计划：`(instrument_id, plan_date)` 唯一 |
| `ast_calibration_cert` | 证书版本库：`(cert_no, version)` 唯一；文件走统一附件 |
| `ast_metrology_agency` | 合格机构名录：资质类型 / 证书号 / 有效期 / 评级 |
| `ast_calibration_exemption` | 超期降级豁免单 |
| `ast_strong_inspect_standard` | 强检类别标准（20 类种子） |
| `ast_check_template` / `ast_check_record` | 期间核查方法模板 / 记录（自动判定 + 偏差闭环） |
| `ast_uncertainty_record` / `ast_uncertainty_component` | 测量不确定度评定 / A-B 类分量 |
| `ast_crm_batch` / `ast_crm_issue` | 标准物质批次 / 领用（双人复核，通过才扣库存） |
| `ast_trace_node` / `ast_trace_edge` | 量值溯源链节点 / 相邻层级边 |
| `ast_resource_check` / `ast_resource_check_item` | 资源扫码盘点单 / 明细（0.48.0） |

两列：`ast_equipment.resource_id`、`ast_asset.resource_id`（资源锚点，nullable）。

### 2.1 单一数据源

- 专业域表（`ast_equipment` / `ast_asset`）仍是各自属性的真相源；`ast_resource` 只做**单向索引**，
  由 `resource_registry.sync_*` 同步，禁止反向写专业域表。
- 计量数据以 `ast_metrology_instrument` + `ast_calibration_cert` 为准；旧 `ast_calibration`
  仅迁移时回填，端点保留 CRUD 供 API 兼容（菜单已隐藏），MES 守卫按行回落。
- 资源编码统一取 `code or legacy_code`；B1 阶段 `code` 为 NULL（B2 才生成 17 位码）。

## 3. API

### 3.1 Ledger 九件套

`/asset/metrology/instruments` · `/asset/metrology/plans` · `/asset/metrology/agencies`，
由 `modelcenter/ledger.py::register_routes` 装配（list / counts / meta / export / create / detail /
update / delete / transitions / transition）。

### 3.2 证书库（定制端点）

`GET/POST /asset/metrology/certificates` · `GET/PUT/DELETE /{id}` · `GET /versions?certNo=`
· `POST /{id}/file` / `GET /{id}/file` · `POST /ocr`。

**修订必须新建版本**；`PUT` 只允许改不确定度 / 限用范围 / 机构名 / 备注，
编号 / 版本 / 日期 / 结论 / 器具变更一律 `97018`。

### 3.3 动作端点

批量发起 / 年度生成 / 日历 / 指派 / 送检 / 完成 / 提醒 / 预警 / 一键发送 / 豁免 / 自动停用，
详见 `docs/api-contract.md` 的「资产计量与校准（0.45.0）」。

## 4. 关键规则

1. **到期计算**：`last_date + cycle_months`（月优先）或 `+ cycle_days`；月末钳制；都没填默认 12 个月。
   证书 `valid_to` 优先。
2. **预警分档**：`days < 0` 逾期；`days <= 30` 临期（阈值可由 `sys_config` 覆盖）。
3. **自动停用**：只处理 `qualified/limited`，跳过 `check` 类、免校、资源已删/报废；
   资源状态 ∈ {repairing, to_repair, sealed, to_accept, to_calibrate, renovating, to_scrap, scrapped}
   或存在有效豁免单时跳过。**统一一条策略**，强检只提级。
4. **送检**：机构必须 `active`、类型为校准/检测、资质未过期（`97017`）；送检只置器具 `pending`。
5. **计划生成**：以 `next_date`（无则 `last_date`）为锚点按周期推进，最多 120 次迭代；
   同器具同日已有计划跳过；过去日期生成 `overdue`。
6. **完成计划**：一个事务内建证书新版本（可选）→ 回写器具日期/结论/资源 → 计划 `done`；
   签发日之前未完成的计划自动关闭。
7. **通知**：临期/逾期**只由 `modelcenter/scan.py` 每日 08:00 统一发送**；计量页「一键提醒」
   是人工补发，两者共用 `notify()` 与 Redis 日去重。不发邮件/短信。
8. **审计**：所有写操作写 `sys_audit_log`；自动停用 `asset_metrology_auto_stop`；
   调度失败 `asset_metrology_scan_failed`。

## 5. 与资域的差异（刻意修正）

| 资域做法 | bizSys 做法 | 原因 |
| --- | --- | --- |
| 证书修订原地改行 | 每次新建版本 | 资域实现有 bug（`prev_version_id` 指向自身） |
| 强检红线第二条停用策略 | 统一一条策略 + 豁免 | 第二条会误伤维修中的设备 |
| 自建 `sys_user` / group / permission / audit / notify | 复用 bizSys 地基 | 单一账号、单一审计、单一通知入口 |
| 周期只有月 | 月 + 天 | 兼容短周期量具 |
| 服务端直连打印机 / PDF 标签 | 暂不做（B5） | 容器内不可用；先保证台账闭环 |
| 邮件/短信通道 | 只发站内信 | 通道未配置，best-effort |
| 期间核查自动开 NCR | B1b/B3 再接质量域 | 本批只做核查记录 |

## 6. 运维

- 每日 08:10 由 `asset/metrology_scheduler.py` 执行：计划逾期标记 + 超期自动停用。
  Redis 日锁 `asset:metrology:daily:{YYYYMMDD}`，Redis 不可用时 **fail-closed**
  （单实例开发态可 `BACKUP_ALLOW_NO_LOCK=1`）。
- 迁移 `q2b3c4d5e6_asset_resource_metrology` 回填：设备/固定资产 → 资源、
  `ast_calibration` → 器具/证书/机构。回填用确定性旧码 `JL-LEG-{id}` / `RS-LEG-{id}`，
  **不调用取号器**（部署顺序是 migration → seed）。
- 「一键清空」已登记 8 张表与 `uploads/metrology`；`ast_resource_event` 可随测试数据清空。
- 回收站：唯一键含 `deleted` 的 7 张表登记 `DELETED_AS_ID_TABLES`，软删写行 id。

## 7. B5（0.48.0）收敛与现场作业

- **旧 `ast_calibration` 只读归档**：写端点全部下线，只留 `GET /asset/calibrations` · `/counts` · `/{rid}`；
  状态机与状态词表删除；前端孤儿页与客户端一并删除。**表与数据保留**（未回填的存量行仍可查）。
- **MES 守卫回落保留（只读）**：删掉它等于对「迁移时被整组跳过」的机台放开超期开工（fail-open）。
- **旧证书文件导入统一附件**：`POST /asset/metrology/certificates/import-legacy`（批量，逐条 SAVEPOINT），
  扩展名 + 魔数与上传同口径，**原文件不删**、已有附件幂等跳过。
- **标签二维码**：`GET /asset/resources/{rid}/qr`（SVG，不过信封），载荷是短链
  `{对外地址}/asset/scan?code={编码}`；地址只取服务端配置（`ASSET_LABEL_BASE_URL` → `PORTAL_BASE_URL` → 请求地址）。
- **扫码直达**：`GET /asset/scan/{code}`，**必须登录**（不出免登录公开版）。
- **扫码盘点**：`ast_resource_check` + `ast_resource_check_item`，建单即快照、范围不可改；
  扫码只认「盘点中」、重复扫幂等、范围外记 `extra`；结盘副作用挂在 wiring 订阅（critical）。

## 8. B6（0.49.0）证书复核 + 电子签名

- 状态机 `ast_calibration_cert`：`draft → approving → effective / rejected`，
  三条边全部 `engine_bound=True`（人工流转 `67007`）；绑定 `metrology_cert_review`
  （`pass_through=False`，流程定义随种子落库）。
- **归档即生效**：建证书时 `_apply_cert` 已回写器具，复核是**第二道眼睛**、不是生效前置
  （既有预警 / 自动停用闭环不受影响）。
- **通过**：`metrology_flow_handlers.on_cert_approved` 写复核人 / 时间 / 内容哈希 +
  B9 电子签名；**复核人 ≠ 录入人**，违规整笔审批回滚（`97028`，fail-closed）。
- **驳回才撤销效力**：`on_cert_rejected` 写驳回意见；**最新版本**被驳回 → 器具停用 +
  写停用原因 + 资源计量状态回写 + 资源事件。**不做「驳回自动回滚器具日期」**（那等于悄悄改历史）。
- 存量证书迁移回填 `effective` 且**不写复核痕迹**（`reviewedBy` 为空）—— 不伪造历史。
- 副作用只能挂绑定的 `on_approved` / `on_rejected`：`apply_result` 发的 `DocumentStatusChanged`
  用的是绑定名，与 `flow.code` 不是同一个键，订阅匹配不上。

## 9. 已知限制

- 证书 OCR 只做 PDF 文本层（`pypdf`），扫描件/图片请手工录入。
- 扫码**不做摄像头解码**（不引入前端解码依赖），现场用扫枪或手工输入编码。
- 盘点**不改资源状态、不写库存** —— 「盘不到」怎么处置由人另行发起。
- 证书复核**只对最新版本撤销效力**：旧版本被驳回只记意见，不影响器具（器具状态由最新版本决定）。
