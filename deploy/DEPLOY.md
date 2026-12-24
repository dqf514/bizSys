# bizSys 部署说明（Docker Compose 全栈 + 网关反代）

本次部署方式：Docker Compose 全栈，**不使用宿主机 nginx、不配置 SSL**（TLS 与域名由上层网关处理）。

## 端口（均已确认未被占用）

| 服务        | 宿主机端口 | 说明                                  |
| ----------- | ---------- | ------------------------------------- |
| 前端（入口）  | **18080**  | 局域网访问 / 网关反代目标              |
| 后端 API    | 18000      | 直连口（正常业务走 18080 的 `/api`）   |
| MySQL       | 13307      | 仅调试用                               |
| Redis       | 16379      | 仅调试用                               |

端口、绑定地址、密钥、数据目录全部在 `deploy/.env`（不入库）中配置，模板见 **`deploy/.env.example`**。
`MYSQL_ROOT_PASSWORD` 与 `JWT_SECRET` 为必填项，JWT 密钥必须至少 32 字节；后端在生产模式下也会拒绝短密钥。
MySQL、Redis、后端直连 API 默认只绑定 `127.0.0.1`，仅 Web 入口对局域网开放。

```bash
cp deploy/.env.example deploy/.env
# 至少填 MYSQL_ROOT_PASSWORD 与 JWT_SECRET（openssl rand -hex 32）
```

---

## 上线必做清单（逐项打勾，缺一项就不要对外开站）

> 下面每一项都对应一次真实事故或一次审计不符合项。**这不是建议，是清单。**

### 1. 改掉全部演示 / 模拟账号口令，或直接停用

种子 `app/seeds/init_data.py::main()` **无条件**创建下列账号，且 `_seed_admin()` 会把被删掉的
`UserRole` 绑定补回来 —— 只删账号不解决问题，必须**改密或停用**。

| 用户名 | 初始口令 | 角色 | 说明 |
| --- | --- | --- | --- |
| `admin` | `Admin@123456` | `super`（超管） | **最高权限，必须改密** |
| `manager1` | `Test@123456` | `biz_user` | 部门负责人（一级审批） |
| `leader1` | `Test@123456` | `biz_user` | 分管领导（二级审批） |
| `tech1` | `Test@123456` | `biz_user` | 技术负责人（B9 授权审批人） |
| `qa1` | `Test@123456` | `biz_user` | 质量负责人（B9 授权审批人） |
| `hr1` | `Test@123456` | `hr_manager` | 人事管理员（含员工档案/离职生效） |
| `sim1` | `Test@123456` | `sim_engineer` | 仿真工程师 |
| `model1` | `Test@123456` | `model_engineer` | 模型工程师 |
| `test1` | `Test@123456` | `test_engineer` | 试验工程师 |
| `outsource1` | `Test@123456` | `outsource_specialist` | 委外专员 |
| `security1` | `Test@123456` | `security_officer` | 安保员（访客/巡检/隐患） |
| `mock001` … `mock040` | `Mock@123456` | `biz_user` + `wc_tag_*` | 企微移植的**模拟人员**（`app/seeds/wecom_org.py`） |

处置方式（任选，建议全做）：

- 用 admin 登录 → 系统管理 → 用户，逐个**改密**或**停用**（不要只删，停用后账号不可登录但审计链完整）；
- 登录页「演示账号」入口由 `site.show_demo_accounts` 控制，默认关 —— **确认它是关的**；
- 生产环境**不应**跑 `python -m app.seeds.init_data` 的演示部分（见本文件末尾「需要主审配合的改动」）。

### 2. 打开每日自动备份，并确认它真的跑了

`backup.enabled` 这个 `sys_config` 键**全仓没有任何种子写入**。也就是说：只要没有人手动进
「系统管理 → 数据维护」把「每日自动备份」打开，**备份一次都不会跑**，直到磁盘坏掉才发现。

上线当天必须做：

1. admin 登录 → 系统管理 → 数据维护 → 打开「每日自动备份」，设定时刻（默认 `02:00`）与保留份数（默认 7）；
2. 手动点一次「立即备份」，确认 `BACKUPS_DIR` 下出现 `bizsys_*.sql.gz` + `.files.tar.gz` + `.meta.json` 三件套；
3. 次日检查一次「备份列表」里有没有新增一条 —— **只看开关是绿的等于没验证**。

> 建议由主审在 `app/seeds/init_data.py` 里补 `backup.enabled=1` / `backup.retention=7` 的种子，
> 让新环境默认开启（见「需要主审配合的改动」）。在此之前**只能靠人工**。

### 3. 数据目录放到独立磁盘，并做异地同步

`deploy/docker-compose.yml` 自 0.16.0 起把四个匿名命名卷改成 **bind mount**。
匿名卷默认落在 `/var/lib/docker/volumes` —— 数据库、附件、备份、审计锚点**同盘同故障域**，
`docker compose down -v` 或宿主机磁盘损坏会让四者同时消失，备份等于没做。

```bash
sudo mkdir -p /var/lib/bizsys/{mysql,uploads}
sudo mkdir -p /mnt/backup-disk/bizsys/{backups,audit-anchor}   # 另一块盘
sudo chown -R 999:999 /var/lib/bizsys/mysql                    # mysql 容器 uid
```

在 `deploy/.env` 里：

```ini
DATA_ROOT=/var/lib/bizsys                                   # 只影响 MySQL 数据目录
UPLOADS_DIR=/var/lib/bizsys/uploads
BACKUPS_DIR=/mnt/backup-disk/bizsys/backups                 # 另一块盘
AUDIT_ANCHOR_DIR=/mnt/backup-disk/bizsys/audit-anchor       # 另一块盘
```

> `DATA_ROOT` 只控制 MySQL；`UPLOADS_DIR` / `BACKUPS_DIR` / `AUDIT_ANCHOR_DIR` 必须各自显式设置
> （compose 里给的是 `/var/lib/bizsys/...` 固定默认值，不做嵌套变量展开）。

**备份与审计锚点必须与数据盘分开**：锚点的全部价值就是「与数据库不同故障域」，
能发现整条审计链被重写或截断。放同一块盘等于没有 C1 证据链。

异地同步（任选其一，**必须配**，本机备份不防机房级故障）：

```bash
# rclone（对象存储，建议开对象锁）
rclone sync /mnt/backup-disk/bizsys/backups remote:bucket/bizsys/backups --transfers 2

# 或 rsync 到另一台主机
rsync -avz --delete /mnt/backup-disk/bizsys/backups/ backup-host:/srv/bizsys/backups/
```

恢复步骤见 **[`deploy/RESTORE.md`](RESTORE.md)** —— **上线前请完整演练一次恢复**，
没演练过的备份方案在真正需要时大概率不能用。

### 4. 网关侧补安全响应头（容器内 nginx 单独加是不够的）

`deploy/nginx.conf` 已下发 HSTS / `X-Frame-Options` / CSP / `X-Content-Type-Options` /
`Referrer-Policy` / `Permissions-Policy`，并已开 gzip、`server_tokens off`。

**但 HSTS 只在 HTTPS 响应下生效**，而本容器监听 80、TLS 由上层网关终止。
如果网关不下发 `Strict-Transport-Security`，浏览器永远不会记住「只走 HTTPS」。
网关侧至少要加：

```nginx
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
add_header X-Content-Type-Options "nosniff" always;
add_header X-Frame-Options "SAMEORIGIN" always;
```

> 网关加完之后，容器内再重复下发同名头会让浏览器收到两个值（nginx `add_header` 是追加不是覆盖）。
> 若网关已全量下发，可把 `deploy/nginx.conf` 里对应的 `add_header` 注释掉。

### 5. 其它

- 确认 `deploy/.env` 的 `JWT_SECRET` 与 `MYSQL_ROOT_PASSWORD` 是随机强值（不是模板里的空值）；
- 确认网关用**追加语义**设置 `X-Forwarded-For`（见下文），否则审计里的「终端 IP」可被伪造；
- `TRUSTED_PROXY_HOPS` 与实际跳数一致（本部署 = 网关 + 容器 nginx = 2）。

---

## 发布顺序（0.16.0 起迁移不再与启动耦合）

**变更说明**：原先 `backend.Dockerfile` 的 CMD 是
`alembic upgrade head && python -m app.seeds.init_data && uvicorn ...`。
迁移失败 → 容器退出 → `restart: unless-stopped` 无限重启循环，站点持续不可用；
多副本时还会并发 `alembic upgrade` 竞态。现在 CMD **只跑 uvicorn**，迁移与种子是显式前置步骤。

```bash
cd /var/www/bizSys
COMPOSE="docker compose -f deploy/docker-compose.yml"

# 0) 拉代码 / 改 .env 后
$COMPOSE build

# 1) 迁移（幂等；失败就停在这里，站点仍是旧版本可用）
$COMPOSE run --rm backend alembic upgrade head

# 2) 种子（幂等；生产环境建议跳过演示账号，见文末）
$COMPOSE run --rm backend python -m app.seeds.init_data

# 3) 起服务（backend healthcheck 通过后 frontend 才会接流量）
$COMPOSE up -d

# 4) 验收
$COMPOSE ps                                   # backend / frontend 都要 healthy
curl -fsS http://127.0.0.1:18080/api/v1/health
```

`frontend` 现在是 `depends_on: backend: condition: service_healthy` ——
backend 挂死或 DB 断连时 nginx 不再继续转发（以前是全站 502）。

### 回滚

```bash
# 1) 停服务（数据不动 —— 0.16.0 起是 bind mount，down -v 也不会删数据，但别用 -v）
$COMPOSE down

# 2) 代码回滚到上一个 tag
git checkout <上一个 tag>

# 3) 迁移回滚（**只有确认新迁移没有破坏性数据变更时才做**）
$COMPOSE run --rm backend alembic downgrade -1
#   或回到指定版本：$COMPOSE run --rm backend alembic downgrade <revision>
#   查当前版本：    $COMPOSE run --rm backend alembic current
#   查历史：        $COMPOSE run --rm backend alembic history --verbose

# 4) 重新起
$COMPOSE build && $COMPOSE up -d
```

> **如果新迁移删了列 / 改了类型，`downgrade` 不一定能还原数据** —— 那种情况必须走
> [`deploy/RESTORE.md`](RESTORE.md) 的「从备份恢复」，不要指望 `downgrade`。
> 判据：迁移的 `downgrade()` 里有没有 `op.drop_column` / 有没有不可逆的 `op.execute`。

---

## 常用命令

```bash
cd /var/www/bizSys
COMPOSE="docker compose -f deploy/docker-compose.yml"

$COMPOSE up -d            # 启动
$COMPOSE ps               # 状态（看 health）
$COMPOSE logs -f backend  # 日志
$COMPOSE down             # 停止（**数据保留**：bind mount 不随 down 删除）
$COMPOSE restart backend
```

日志已统一配 `json-file` + `max-size: 50m` / `max-file: 5`，四个服务都有，
不会再无上限撑爆 `/var/lib/docker`。四个服务也都配了 `deploy.resources` 上限
（MySQL / backend 2G，redis 512M，frontend 512M）—— mysqldump 大库 + 缓冲池不再可能 OOM 拖垮整机。

---


### 应用内可观测性（结构化日志 / 慢请求 / 运行指标）

- **JSON 结构化日志**：backend 环境变量设 `LOG_FORMAT=json` 后，应用日志按单行 JSON 输出（含 `level`、`logger`、`msg` 与请求 `traceId`，可直接与审计日志 `sys_audit_log.trace_id` 串联）；默认 `text` 保持原格式。
- **慢请求日志**：超过 `SLOW_REQUEST_MS`（默认 `1500` 毫秒）的请求自动打 `WARNING`（含方法、路由模板、状态码、`duration_ms` 与 `trace_id`），不会把查询串里的敏感参数打进日志。
- **运行指标端点**：`GET /api/v1/metrics/runtime`（需 `admin:setting:list` 权限）返回累计请求数、状态类别计数、慢请求数、平均/最大耗时、Top 15 慢路由均值与数据库连接池占用（`inFlight` 实时在途数）。加 `?format=prometheus` 返回 Prometheus 文本格式，可由外部抓取器定时拉取。注意多 worker 部署时各进程分别计数，需抓取器按实例聚合。

### 定期恢复演练（不触碰生产库）

备份的 sha256 校验通过只说明文件未损坏；上线前和每月例行应执行一次真实恢复演练（恢复到随机隔离临时库并比对行数基线，完成后自动清理），命令见 [`RESTORE.md`](RESTORE.md) §0.3。

## 备份与恢复

备份由**三类文件**组成（同名不同后缀）：

| 文件 | 内容 |
| --- | --- |
| `bizsys_YYYYMMDD_HHMMSS.sql.gz` | 一致性数据库快照（`--single-transaction`，含 routines / events / 触发器） |
| `bizsys_YYYYMMDD_HHMMSS.files.tar.gz` | `uploads/` 业务附件（**不含审计锚点** —— 锚点必须与 DB 不同故障域） |
| `bizsys_YYYYMMDD_HHMMSS.sql.gz.meta.json` | 大小、**sha256**、工具、备份时刻**各表精确行数** |

每个产物都是「先写 `.part` 临时文件 → `os.replace` 原子改名」，不会出现半截的 `.sql.gz`
看起来像合法备份。恢复与校验步骤见 **[`deploy/RESTORE.md`](RESTORE.md)**。

---

## 网关反代（portal.hmvic.cn）

网关上把 `portal.hmvic.cn` 反代到 `http://<本机IP>:18080`，并透传原始 Host 与 `X-Forwarded-For` 即可。
容器内 nginx 使用 `server_name _`，对域名无要求；API 通过同源路径 `/api/` 转发到后端。

注意：反代需支持较长响应时间与较大请求体（项目内 nginx 已设 `proxy_read_timeout 300s`、
`client_max_body_size 50m`，网关侧建议保持一致，否则大文件上传/Excel 导出会被截断）。

### 网关侧必须用「追加语义」设置 X-Forwarded-For

网关要把**它看到的对端地址追加**到 `X-Forwarded-For`，否则应用侧无法还原真实客户端 IP
（审计日志会把网关 IP 当成访问者 IP）。nginx 网关的标准写法：

```nginx
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;   # 追加，不要用 $http_x_forwarded_for 原样透传
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-Proto $scheme;                     # 容器内 nginx 会沿用它
```

原样透传客户端自带的 `X-Forwarded-For`（`$http_x_forwarded_for`）会让链首可被伪造。

## 真实客户端 IP（审计日志的「终端 IP」）

后端在容器 nginx 之后，`request.client.host` 拿到的是 **TCP 对端**（nginx / 网关容器的内网 IP），
不是访问者的公网 IP。应用侧用 `app/core/client_ip.py::client_ip()` 从 `X-Forwarded-For` 还原：

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `TRUSTED_PROXY_HOPS` | `2` | 受控代理跳数，从 `X-Forwarded-For` 右侧往左数。**本部署 = 上层网关 + 容器 nginx = 2 跳**；若去掉网关直连 18080，链只有 1 条，自动取最左一条，结论不变 |
| `TRUST_PROXY_HEADERS` | `true` | 总开关。关掉则一律用 TCP 对端（不采信任何代理头） |
| `TRUSTED_PROXY_CIDRS` | 空 | 可选，显式受信任代理的 IP/CIDR（逗号分隔）。填了则改按网段判定（优先于跳数），适合"不同访问路径跳数不同"的场景，例 `172.16.0.5/32` |

> 这三个变量由 `deploy/docker-compose.yml` 透传给后端容器，改动后 `docker compose up -d backend` 生效。

## 环境变量说明（deploy/.env）

完整模板见 `deploy/.env.example`。要点：

- `WEB_PORT` / `API_PORT` / `MYSQL_PORT` / `REDIS_PORT`：宿主机端口
- `*_BIND`：绑定地址，`127.0.0.1` 表示不对局域网开放
- `MYSQL_ROOT_PASSWORD`、`JWT_SECRET`：随机强值，**更换后需重建 mysql 数据目录**（密码仅在初始化时生效）
- `DATA_ROOT` / `UPLOADS_DIR` / `BACKUPS_DIR` / `AUDIT_ANCHOR_DIR`：数据落盘位置（见「上线必做清单 3」）
- `CORS_ORIGINS`：跨域白名单（前端经容器内 nginx 同源访问时用不到，备用）
- `TRUSTED_PROXY_HOPS` / `TRUST_PROXY_HEADERS` / `TRUSTED_PROXY_CIDRS`：真实客户端 IP 的代理链判定

---

## 需要主审配合的改动（本轮未改，均在清单外）

1. **`backend/app/seeds/init_data.py`** —— 补 `backup.enabled=1` / `backup.retention=7` 种子（`sys_config`），
   让新环境默认开自动备份；同时给演示账号种子加环境开关（`ENV=prod` 时跳过 `_seed_admin` 的演示账号、
   `_seed_authorizations` 的演示授权、`wecom_org.import_org` 的 40 个 mock 账号）。
2. **`backend/app/seeds/wecom_templates.py`** —— `import_templates` 单模板失败调 `db.rollback()`
   会回滚整批；应改 `db.begin_nested()`（SAVEPOINT）。
3. **`backend/alembic/versions/`** —— 索引/列漂移迁移，见
   `backend/scripts/check_migration_drift.py` 跑出来的清单（`python scripts/check_migration_drift.py`）。
4. **`backend/app/modules/maintenance/router.py`** —— 暴露备份校验（`verify_backup`）端点，
   让运维能在页面上做恢复前校验。

---

## Windows 桌面客户端（Electron 瘦壳）

客户端是现有 Vue SPA 的纯壳封装，**不内嵌后端数据库**（内置默认服务器为 `https://portal.hmvic.cn`，可在首次或后续通过「服务器设置」页更改，设置页提供「恢复默认地址」）：主进程在 `127.0.0.1` 随机端口启动回环服务托管 `frontend/dist`（SPA fallback + 与生产一致的 CSP），并把 `/api/` 流式转发到用户在首次启动页填写的中心服务器地址；不同服务器地址使用独立 Electron `session.partition` 隔离登录 token。

### 下载入口（线上固定地址）

- 线上固定安装包直链：`https://github.com/dqf514/bizSys/releases/download/desktop-latest/bizSys-Client-Setup.exe`（`dqf514/bizSys` 为公开仓库，匿名可直接下载；每次构建覆盖同名资产）。
- 网页版界面入口：登录窗口右上角「客户端下载」、登录后左侧导航左下角「系统指南」下方的「客户端下载」（桌面 App 内这两处自动隐藏下载入口，原位替换为「服务器设置」按钮，方便随时修改服务器地址）。链接来自 `/public/branding` 的 `clientDownloadUrl`，优先级为 `sys_config` 的 `client.download_url` > 环境变量 `CLIENT_DOWNLOAD_URL`（compose 已透传）> 默认 GitHub 地址。若把安装包镜像到内网服务器，改该配置即可，无需重新构建前端。

### 打包与发布流程

- GitHub Actions 工作流 `.github/workflows/desktop.yml`（Windows runner）：
  - 触发方式：手动运行（Actions → Desktop Client → Run workflow，`publish` 默认开启）或推送标签 `desktop-v*`（例如 `git tag desktop-v1.0.1 && git push origin desktop-v1.0.1`）。
  - 流程：`pnpm install --frozen-lockfile` → 桌面包 Node 单测/代理测试与 `tsc` → 构建前端 `frontend/dist` → 编译桌面主进程/preload → Playwright `_electron` 真实客户端冒烟（首次设置页流程 + 预置地址直启流程）→ `electron-builder` 打 NSIS 安装包 → 上传 `latest.yml` 和安装包到 Release `desktop-latest`。
  - 版本号规则：标签触发使用标签版本；手动触发使用 `1.0.<run_number>`（单调递增，保证客户端 `electron-updater` 自动更新能识别新版本）。安装包文件名固定为 `bizSys-Client-Setup.exe`（保证线上直链永不变）。
  - 代码签名（可选）：在仓库 Secrets 配置 `CSC_LINK`（证书文件或 base64 URL）与 `CSC_KEY_PASSWORD` 后 `electron-builder` 会自动签名；未签名时员工首次运行出现 SmartScreen 提示点击「仍要运行」即可。
- 本地打包（需 Windows + Node 24 + pnpm）：先 `pnpm --filter frontend build`，再 `pnpm --filter @bizsys/desktop dist`，产物在 `desktop/release/bizSys-Client-Setup.exe`。
- 预置默认服务器（可选）：在打包前把服务器地址写入 `desktop/resources/server.json`（如 `{"serverUrl":"http://192.168.1.10:18080"}`）并提交，员工安装后首次打开连配置页都不用填；安装包内 `resources/server.json` 也可在安装后修改（用户级配置保存在 `%APPDATA%/bizsys-client/desktop-config.json）。
