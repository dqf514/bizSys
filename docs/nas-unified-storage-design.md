# NAS 统一文件管理接入设计（面向群晖 DS925+）

> 状态：设计稿（未实施）· 2026-12-28
> 目标：采购群晖 NAS（如 DS925+）后，把它作为公司**文件存储底座**，并把 bizSys 打造为**文件管理的唯一入口**（浏览、查询、预览、编辑、上传、共享、版本管理、权限与审计都收口在 bizSys）。

---

## 0. 先给结论（推荐方案速览）

1. **推荐架构：bizSys 做「唯一入口与元数据/权限中枢」 + NAS 做「物理字节存储引擎」**（不做“员工直接访问 NAS 共享盘”的双入口）。
2. **统一引擎抽象**：新增跨域存储层 `app/services/storage/`，用统一的 `StorageBackend` 接口（`local` / `smb` / `webdav`）同时改造**全站统一附件 `sys_attachment`** 与**文件中心（知识库 `kb_*`）**；业务单据（合同/OA/报告/反馈/计量等）附件零改动切换到底层 NAS 存储。
3. **接入协议首选 SMB 3（宿主机 CIFS 挂载 + bind mount 进后端容器）**，跨广域网/异地场景选 **WebDAV over HTTPS**；不建议首选群晖 FileStation HTTP API（分块上传/会话重登繁琐、吞吐低）。
4. **物理对象键与逻辑目录解耦**：NAS 上按 `<域>/<年>/<月>/<uuid>.<ext>` 存对象，逻辑目录树/文件夹/标签存在 MySQL 元数据里——防止“重命名文件夹导致数据库找不到文件”。
5. **编辑分三类**：
   - Office（docx/xlsx/pptx）→ **OnlyOffice 在线协同编辑**（可部署在 DS925+ Container Manager 或内网独立机），保存回写一律**生成新版本 `kb_version`**，绝不原地覆盖；
   - 文本类（txt/md/csv/json 等）→ bizSys 内置编辑器直接改（乐观锁）；
   - 专业大文件（数模 STEP/IGS、图纸等）→ **签出（锁定）编辑 → 回传新版本**。
6. **“唯一入口”要落地，NAS 权限必须配合收口**：NAS 上只建 1 个 `bizsys-svc` 服务账号（禁 DSM 登录，仅 SMB 或 WebDAV 权限），普通员工不开共享盘权限；否则员工绕开 bizSys 改文件，权限、版本和审计都会失效。
7. **受保护/系统文件不进 NAS 唯一入口**：用户头像、Logo/Favicon、审计链锚点文件不搬（NAS 一挂不能影响登录、系统设置与审计校验）；**已电子签章报告 PDF、NDA 签署件只读锁定**，绝不允许在线编辑覆盖（合规基线 C2）。

---

## 1. 现状盘点（代码里已经有什么、缺口在哪）

| 现有能力 | 代码落点 | 现状 | 接入 NAS 后要改什么 |
| --- | --- | --- | --- |
| 统一附件 | `app/common/attachments.py` / 表 `sys_attachment` | 已覆盖合同/客户/报告/OA/反馈/知识库/AI/计量 8 个域；复合主键 `(domain, id)`；校验含魔数；软删不删盘；本地落盘 `uploads/<storage_dir>/<uuid>.<ext>` | 把 `write_bytes` / `abs_path` / `FileResponse` / `unlink_quietly` 底层换成存储引擎接口；`storage_name` 仍保留 UUID 名，`object_key` 存完整相对路径 |
| 知识库 / 文档中心 | `app/modules/knowledge/`（`kb_space` / `kb_folder` / `kb_document` / `kb_version` / `kb_permission` / `kb_share_link`） | 微盘式 UI、空间/文件夹/权限继承（`perm_chain`）、版本历史与回滚、外链分享 | **升级为全站唯一「文件中心」**：空间内除了共享知识，还能看到各业务域文件视图；文件物理读写改走存储引擎 |
| 在线预览 | `knowledge/preview.py` | docx/xlsx/pptx/csv → 安全 HTML；PDF/图片原生；上限字符截断 | 保留作“快速预览”；增加 OnlyOffice 高清只读预览（可选） |
| 在线编辑 | **无** | 只能下载改完再上传新版本（`POST /knowledge/documents/{id}/versions`） | 新增 OnlyOffice 在线编辑 + 文本编辑器 + 大文件签出锁 |
| 数模/刀路文件 | `digitalasset/`（`das_asset_file`，独立目录 `uploads/digital_asset`） | 已支持流式上传、SHA-256、版本链、回收站钩子清盘 | 二期切到 NAS 存储引擎（GB 级文件最吃 NAS 容量，建议优先规划空间） |
| 上传策略 | `app/common/upload_policy.py`（18 个模块，设置页可配格式/上限，域内天花板） | 已统一 | **保持不变**，上传入口先过策略再写存储引擎 |
| 回收站 / 一键清空 | `app/common/recycle.py`、`maintenance/service.py` | 软删进回收站，保留期满后 `purge` 才清物理文件 | `purge` 钩子调存储引擎 `delete()`；一键清空禁止在 prod 直接擦 NAS 根目录（只删对象键登记范围内的文件，并加环境守卫） |
| 合规（B9） | 审计链 C1、电子签名 C2、人员授权 C3、`assert_report_editable` | 报告签章后锁定、审计只追加 | NAS 写入后文件哈希不变；所有预览/编辑/下载/外链访问写审计；离职/停用立即失去 bizSys 入口权限 |

---

## 2. 目标架构与“唯一入口”的边界

### 2.1 架构图

```
                 员工浏览器 / bizSys 桌面客户端
                            │  HTTPS（门户网关 portal.hmvic.cn / 内网）
                            ▼
┌──────────────────────────────────────────────────────────────────┐
│ bizSys 前端（唯一操作入口）                                          │
│  · 文件中心（原知识库/文档中心升级）：空间/目录树 + 业务域文件视图 + 全文搜索 │
│  · 业务单据详情抽屉：「附件」Tab 直接打开文件中心同一文件详情组件（不存副本）   │
│  · 预览/编辑弹层：PDF/图片原生 · Office 用 OnlyOffice iframe · 文本内置编辑   │
└──────────────────────────────┬───────────────────────────────────┘
                               ▼ /api/v1
┌──────────────────────────────────────────────────────────────────┐
│ bizSys 后端（唯一鉴权 / 审计 / 版本入口）                               │
│  权限层：require_perm + kb_permission 继承 + 单据归属 ACL + data_scope   │
│  版本层：kb_version 版本链 / 附件版本链 + 乐观锁 + 签章只读闸门            │
│  存储抽象层 app/services/storage/：StorageBackend                     │
│     ├─ LocalStorageBackend（现状本地盘，回退与开发用）                    │
│     ├─ SmbStorageBackend（/nas 挂载点读写，首选）                       │
│     └─ WebdavStorageBackend（WebDAV over HTTPS，跨网段备选）            │
│  元数据层（MySQL）：sys_attachment · kb_document · kb_version ·       │
│     kb_permission · kb_folder · kb_space · sys_file_lock · file_text │
└──────────────┬───────────────────────────────────┬───────────────┘
               │ SMB3 挂载 / WebDAV（仅服务账号）        │ 一次性票据 URL + JWT 回调
               ▼                                     ▼
┌──────────────────────────────┐   ┌────────────────────────────────┐
│ 群晖 DS925+                  │   │ OnlyOffice Document Server     │
│ · 共享文件夹 bizsys-files     │◀──│ （拉取源文件 / 回写已编辑文件）  │
│ · Snapshot 快照 + Hyper Backup│   │ （部署在 NAS 容器或内网服务器） │
└──────────────────────────────┘   └────────────────────────────────┘
```

### 2.2 “唯一入口”的三个一致性（很重要，先统一思想）

- **存储唯一**：所有正式业务文件只落 NAS（不再分散在 bizSys 宿主机 `/app/uploads` 和各人电脑里）。
- **元数据与权限唯一**：文件清单、目录归属、谁能看/谁能改、版本历史、标签全部以 **MySQL 为准**。NAS 只是“大硬盘”，不靠 NAS 自己的文件夹权限做日常授权（把 NAS 权限配成百人交叉矩阵很难维护，也和 bizSys 的离职清权、角色授权脱节）。
- **交互入口唯一**：员工不看 DSM 后台、不直接开 SMB 共享盘；业务单据里点附件 → 打开的是**文件中心同一个查看器组件**（抽屉内预览 + 版本 Tab + 权限 Tab + 审计 Tab），而不是各页各写一个下载链接。

> **边界例外（明确不做）**：
> - 头像、Logo/Favicon 留在本地/原存储（系统登录与品牌页必须独立于 NAS 可用）；
> - 数据库备份、审计锚点按各自原有安全路径保留（审计锚点刻意在 DB 之外且不与数据同故障域，不搬进 NAS 业务目录）；
> - 员工**本地临时草稿/缓存**不算受控文件；受控文件进入系统的唯一写入通道就是上传 API。

---

## 3. 硬件与 NAS 侧配置（采购与装机建议）

### 3.1 DS925+ 配置建议

| 项 | 建议 | 原因 |
| --- | --- | --- |
| 型号 | 群晖 DS925+（4 盘位 Plus，双 2.5GbE，2 个 M.2 NVMe 位，支持 Container Manager） | 满足文件集中存储 + 快照 + 跑 OnlyOffice 容器 |
| 硬盘 | 4 块**企业级 CMR** NAS 盘（如希捷酷狼 Pro / 西数红盘 Pro），**避开 SMR 叠瓦盘**；**下单前核对 DS925+ 当前 DSM 版本的官方兼容硬盘列表**（新 Plus 机型对第三方盘兼容性政策有收紧趋势） | 大文件读写稳定，避免 RAID 重建掉速/锁盘 |
| RAID | 推荐 **RAID 5**（容量 3 盘之和，允许坏 1 盘；预算足选 RAID 10 换更高随机 IO） | 公司文档与附件吞吐足够，配合快照防护 |
| NVMe 缓存 | 2 块同型号 M.2 NVMe 组读写缓存（或只读缓存起步） | 小 Office 文件、缩略图、Office 在线编辑临时文件高频 IO 提速 |
| 内存 | 默认 4GB 偏小，**建议扩到 16GB**（若要同时跑 OnlyOffice 建议 16~32GB；更稳的做法是 OnlyOffice 跑在内网服务器上，NAS 专注存储） | OnlyOffice 并发 10~20 人编辑约需 2~4GB 常驻内存 |
| 网络 | NAS 静态内网 IP；双 2.5GbE 聚合或分口（业务 / 备份分离）；与 bizSys 服务器交换机建议 **2.5G/万兆**（服务器若只有千兆口，SMB 最高跑满千兆 ≈ 110MB/s，日常 Office 已够） | 避免跨公网绕路；大数模文件靠内网吞吐 |
| 不间断电源 | UPS + USB 通讯联动 NAS 自动安全关机 | 防写入半截损坏与 RAID 降级 |

### 3.2 DSM 侧必做设置

1. **建共享文件夹** `bizsys-files`（如路径 `/volume1/bizsys-files`），启用 **回收站只限管理员可见**、**关闭普通用户 SMB 可见性**。
2. **专用服务账号 `bizsys-svc`**：
   - 强随机密码（≥24 位，存 bizSys 设置页时 AES-GCM 加密）；
   - **禁用 DSM 网页登录权限**（不允许登 DSM 管理后台）；
   - 只授予 `bizsys-files` 的 **读写权限（SMB）或 WebDAV 权限**，其它共享文件夹一律“禁止访问”；
   - 启用密码永不过期（机器账号）+ 加入专用群组 `bizsys-svc-group`（方便日后多账号轮换）。
3. **普通员工 NAS 账号**：不给 `bizsys-files` 共享权限（“唯一入口”的硬约束）。若管理层要求保留“只读查看 NAS 目录”的应急通道，可单独做一个**只读镜像目录**（由系统定时/事件同步硬链接或副本），且明确只读，不回写。
4. **快照与备份（防勒索、防误删）**：
   - Snapshot Replication：对 `bizsys-files` 每日至少 1~4 次快照（工作日高峰可每小时），保留 30~90 天策略，开启**不可变快照/快照锁定**（DSM 支持版本内可选）；
   - Hyper Backup：每周异地/外接 USB 硬盘二次备份（NAS 本地 RAID 不是备份）。
5. **网络暴露面**：NAS **绝不映射公网 445 / 5000 / 5001 端口**；DSM 后台只允许公司 IT 网段访问；开启自动封锁与防火墙白名单（只放行 bizSys 服务器内网 IP 访问 SMB 445 / WebDAV 端口）。

---

## 4. 协议选型：SMB3 挂载 vs WebDAV vs 群晖 API

| 方案 | 原理 | 吞吐与体验 | 运维复杂度 | 适用场景 | 推荐度 |
| --- | --- | --- | --- | --- | --- |
| **SMB3 宿主机挂载**（推荐主选） | Linux 宿主机 `mount.cifs //NAS_IP/bizsys-files /mnt/bizsys-nas`，Docker bind mount 到 `/app/nas` | 最接近本地盘；支持流式 Range 读取、边下边播；大文件快 | 低；需注意 CIFS 挂载超时与开机挂载顺序 | bizSys 服务器与 NAS 在同一内网/机房 | ★★★★★ |
| **WebDAV over HTTPS**（备选） | 群晖 WebDAV Server 套件，后端用 HTTP PROPFIND/GET/PUT/MOVE | 略低于 SMB（约 60~80%），但纯 HTTP 无内核挂载假死风险 | 中；无状态 Basic Auth（仅服务账号） | 服务器与 NAS 跨 VLAN/跨广域网，或不便做宿主机挂载 | ★★★★☆ |
| DSM FileStation API | 调 `SYNO.FileStation.*` JSON API | 大文件需分块 taskid 上传，吞吐最低 | 高（sid 续期、错误码映射多） | 必须让 NAS 原生 ACL 管权限时 | ★★☆☆☆ |

**推荐落地方式（SMB3 挂载的详细配置与防坑）**：

```ini
# 宿主机 /etc/fstab（凭证文件 /etc/.smb-bizsys-cred 权限 0600，root 属主）
//192.168.x.10/bizsys-files  /mnt/bizsys-nas  cifs  credentials=/etc/.smb-bizsys-cred,iocharset=utf8,vers=3.0,noserverino,_netdev,noauto,x-systemd.automount,x-systemd.mount-timeout=10,soft,timeo=30  0  0
```

- 用 `x-systemd.automount`（按需自动挂载）+ 10s 超时 + `soft,timeo=30`：**NAS 断网/重启时后端 IO 最多等 10 秒报错，绝不无限挂起拖死整个系统**。
- Docker compose 给 backend（以及如果要给 nginx 开 X-Accel-Redirect 时给 frontend nginx）加：
  `- /mnt/bizsys-nas:/app/nas:rw`
- 后端容器内读写 `/app/nas`；**不要**让容器自己跑 mount（要 privileged 权限，安全风险大）。
- **CIFS uid/gid 映射**：挂载参数加 `uid=<backend容器运行uid>,gid=<gid>,file_mode=0640,dir_mode=0750`（或 `noperm` + 后端自己鉴权），避免 root squash 权限错。

---

## 5. 数据模型与存储抽象设计

### 5.1 新增跨域存储服务 `app/services/storage/`（不依赖业务模型）

```python
class StorageBackend(Protocol):
    name: str  # 'local' | 'smb' | 'webdav'

    def put_stream(self, object_key: str, stream: BinaryIO, max_bytes: int) -> tuple[int, str]:
        """流式写入到 _staging/<uuid>.tmp，边写边算 sha256；完成后原子 rename 到 object_key。
        超过 max_bytes 立即中止并清理临时文件，返回 (size, sha256)。"""

    def open_range(self, object_key: str, start: int = 0, end: int | None = None) -> BinaryIO:
        """支持 HTTP Range 分段读取（大 PDF/视频拖动秒开）。"""

    def stat(self, object_key: str) -> StorageStat | None: ...
    def copy(self, src_key: str, dst_key: str) -> None: ...
    def move(self, src_key: str, dst_key: str) -> None: ...  # 跨目录 MOVE；跨后端=复制+删源
    def delete(self, object_key: str) -> None: ...            # 幂等：不存在不抛错

def get_storage(db: Session, backend: str | None = None) -> StorageBackend:
    """从 sys_config（键 storage.backend / storage.nas.*）解析当前默认后端；
    存量行按自身行记录的 backend 字段打开，确保切换配置后旧文件照样能读（双读兼容）。"""
```

**事务与安全一致性（关键）**：
- **先落盘、后提交事务（或先提交元数据 + 后台补偿）**：本项目事务边界在 router `db.commit()`、service 不 commit。上传顺序：
  1. 写 NAS 临时文件 `_staging/<uuid>.tmp` 并算 sha256（不碰 DB 事务）；
  2. 校验大小与魔数（沿用 `att.verify_content` / 上传策略）——失败删临时文件；
  3. `os.replace` 原子改名到 `obj/<domain>/<yyyy>/<mm>/<uuid>.<ext>`；
  4. 在同一个 DB 事务里写 `sys_attachment`（`storage_backend='nas'`, `object_key=...`）+ `kb_version` + 审计；
  5. 若 DB commit 失败（异常回滚），清理已写入的对象文件（或登记异步孤儿清理清单）。这样**不会出现“DB 有记录但 NAS 没文件”**。
- 下载鉴权仍然 100% 走 bizSys：前端**永远不能直接拼 NAS 的 URL 下载**；由后端接口校验权限后再返回流（或短时效一次性票据 URL）。

### 5.2 表结构变更（一张手写迁移搞定）

**`sys_attachment` 扩列**（保持现有主键、id 与业务引用全部不变）：

| 新列 | 类型 | 说明 |
| --- | --- | --- |
| `storage_backend` | `String(16)` default `'local'` | `local`（`/app/uploads` 存量）/ `smb` / `webdav`；读取时按行字段选择后端 |
| `object_key` | `String(512)` default `''` | 存储引擎相对路径，如 `obj/knowledge/2026/12/<uuid>.pdf`（local 存量为空，回退用 `storage_dir + storage_name`） |
| `etag` | `String(64)` default `''` | 外部修改指纹（NAS mtime+size 或 WebDAV etag），用于对账与预览缓存 |

- `storage_name` 继续存 `<uuid4hex>.<ext>`（复用现有 `STORAGE_NAME_RE` 守卫），`object_key` 单独做严格白名单校验（只允许 `[a-zA-Z0-9_\-./]`、禁止 `..` 段、禁止以 `/` 开头、禁止 `\`、扩展名与文件一致）。
- **`kb_version`** 无需改（仍指向 `file_id` → `sys_attachment.id`，版本链天然复用新对象）。`kb_document` 增列 `storage_dir_path`（仅作**展示用逻辑路径缓存**，不参与物理寻址）。

**新增两张通用小表**（记得登记 `alembic/env.py`、迁移、`_PURGE_TABLES`）：

1. `sys_file_lock`（签出锁 / 非协同独占编辑锁）：
   - `domain` / `file_id`（对应附件或文档；唯一键 `(domain, file_id, deleted)`）；
   - `user_id` / `user_name` / `lock_type`（`checkout` 签出下载改 / `edit` 文本在线改）；
   - `token_hash`（锁令牌哈希，凭令牌才能上传新版本）/ `expire_at`（默认 30 分钟，编辑页心跳自动续期）；
   - 被管理员强解必须写审计 `file_lock_force_release`（仅 `manage` 权限）。
2. `file_text_index`（全文检索文本索引）：
   - `attachment_id`（关联 `sys_attachment` 行）、`sha256`、`doc_text`（`LongText` 或 `MEDIUMTEXT`，抽文本上限如 200 万字符）、`indexed_at`；
   - 索引：MySQL 8.4 **FULLTEXT + `ngram` parser**（中文检索友好，`MATCH(doc_text) AGAINST(...)`），迁移与 ORM 手写声明；建表失败/无全文索引权限时降级 `LIKE` 兜底，接口不 500。
   - 只抽 Office/PDF/txt/md/csv（复用 `knowledge/preview.py` 与 `knowledge` 现有 `openpyxl`/`python-docx`/`pypdf` 解析器），大文件/数模只索引文件名与标签，不抽二进制正文。
   - 权限过滤：**必须先按用户可见的 `document_id` / `owner_type` 范围过滤，再取摘要片段**，禁止“先全文搜正文再过滤权限”（会把无权限文件的正文片段泄露在摘要里——安全红线）。

### 5.3 NAS 物理目录布局（推荐）

```
/volume1/bizsys-files/
├── _staging/                       # 上传/回调临时区（写入校验通过后原子移动到 obj/）
│   └── <uuid>.uploading
└── obj/                            # 正式对象区（对象键与逻辑目录解耦）
    ├── contract/2026/12/<uuid>.pdf
    ├── knowledge/2026/12/<uuid>.docx
    ├── oa/2026/12/<uuid>.pdf
    ├── report/2026/12/<uuid>.pdf
    ├── feedback/2026/12/<uuid>.png
    ├── metrology/2026/12/<uuid>.pdf
    └── digital-asset/<项目号>/<数模编号>/<uuid>.step   # GB 级数模二期并入，目录带业务标识方便人工定位
```

- 逻辑目录树（`kb_space` / `kb_folder` / 项目目录）存在 MySQL。用户在系统里把文件从「合同制度」拖到「质量体系」只是改 `folder_id` / `category_id`，**NAS 物理文件不动**（秒级响应，也不会因跨目录移动大文件导致超时/损坏）。
- 若管理层特别希望“打开 NAS 文件夹就能看懂目录”，系统可提供一个**只读镜像视图生成器**（每晚增量同步生成 `/volume1/bizsys-files-mirror/<空间>/<文件夹>/<文件名>` 硬链接指向原对象，零额外磁盘空间，删除镜像不影响原文件）。这是可选项，不进一期。

---

## 6. 核心业务流程设计

### 6.1 上传与迁移

- **新增上传统一落 NAS**：后端解析当前生效 `storage.backend`，若 `nas` 启用则走 `get_storage()`；上传组件 `UploadFiles`、业务表单附件、知识库上传、反馈截图等全部共用 `att.save_upload` 改造后的内部调用——**前端接口与返回 DTO 完全不变**（统一附件 0.30.0 的优势）。
- **双读兼容 + 后台迁移**：`storage_dir`/`storage_name` 非空且 `object_key` 为空 → 走 `LocalStorageBackend`；迁移脚本（`backend/scripts/migrate_uploads_to_nas.py`）分批扫描本地 `/app/uploads`：
  1. 复制到 NAS `_staging` → 计算 sha256 与 DB 里的 `sha256` 比对（不一致重试，不删本地）；
  2. 原子落位到 `obj/<domain>/...`；
  3. 数据库小事务更新该行的 `storage_backend='smb'`、`object_key`（加乐观条件 `WHERE storage_backend='local'` 防并发覆盖）；
  4. 本地原文件**默认不删**，由人工观察 7~14 天确认无遗漏后再归档清理；脚本支持 `--dry-run` 与断点续跑。
- 大文件上传继续受 `upload_policy`（域内天花板 + 全局上限）与 nginx/网关 `client_max_body_size` 限制；如果数模要支持 >50MB，**网关与容器 nginx 的 `client_max_body_size` 也要同步调**（CLAUDE.md 已明确网关需对齐，否则上传被 413 截断）。

### 6.2 浏览与查询（统一「文件中心」）

前端直接升级现有 `knowledge/DocumentCenter.vue`（微盘式布局保留），菜单改为「文件中心」（`menu.knowledgeDocuments` 标题可改，权限码 `knowledge:document:list` 保留），扩展三个维度：

- **左栏导航**：
  - `全部文件` / `最近更新` / `我上传的` / `与我共享的` / `置顶`（现有能力）；
  - **空间**（个人空间、共享空间、制度与标准、质量体系、项目文档）；
  - **业务域快捷视图**（新增分组「业务文件」）：合同附件 / 报告文件 / OA 附件 / 反馈附件 / 计量证书（点击后进入对应过滤视图，读取 `sys_attachment` 对应 `domain` + 可见性规则）——**员工在一个页面就能找到全公司的文件**，这才是真正的“统一入口”。
- **搜索与筛选**（后端 `GET /knowledge/search` 或扩展 `/knowledge/documents` 参数）：
  - `scope=kb|business|all`；`q`（同时走文件名 LIKE 与全文索引 `MATCH` 融合排序：文件名精确/前缀命中优先，正文命中靠后）；
  - 筛选：`ext`、`size` 区间、`range[update_time]`、`uploader_id` / `owner_id`、标签 `tags`、所在空间/业务域；
  - 返回行带 `sourceKind`（`kb` 文档 / `biz` 业务附件）、`bizLabel`（如“合同 HT2026...”）、`perm`（当前用户有效权限档位），前端**只用一套文件行组件与右侧详情抽屉**。
- **权限合并口径**（防越权，最核心）：
  - `kb` 文件：完全沿用 `visible_document_where` / `kb_permission` 继承链 + 个人空间仅本人可见；
  - 业务附件（`biz`）：按 `domain` 映射到**该域既有的查看权限**（如 `contract` 附件需 `contract:contract:list` 且合同在数据范围内；`oa` 附件需是单据发起人/审批人/抄送人；`report` 附件需 `report:list` 等），映射不到的 `domain` 默认**只对上传者本人可见**（白名单式放开，宁可少列不可泄露）。
  - 列表查询每条 SQL 都带权限 WHERE（不在 Python 里循环过滤后才分页，否则分页总数失真——与现有列表协议一致）。

### 6.3 在线预览

- **默认快速预览**：沿用 `preview.py` 输出（PDF/图片浏览器原生 blob；Office 转 HTML 片段），小文件秒开无外部依赖。
- **增强预览（可选开启）**：对 docx/xlsx/pptx/pdf 提供「高清预览」按钮，调 OnlyOffice 只读模式（支持版式完全一致、Excel 公式查看、批注只读查看），**已签章 PDF 只能看签章后的原件**（后端按 `seal_signature` 锁定状态取对应版本，不给旧版本编辑入口）。
- 文本文件直接后端按 UTF-8/GBK 解码截断返回（GBK 兼容现场设备导出的日志/参数文件）。

### 6.4 在线编辑（三种模式）

#### 模式 A：Office 在线协同编辑（OnlyOffice）—— 主力

OnlyOffice 容器推荐部署在内网服务器（或 DS925+ Container Manager，内存已扩 16GB 以上时）：

```yaml
# OnlyOffice docker-compose 片段（示例）
services:
  onlyoffice:
    image: onlyoffice/documentserver:8.2
    container_name: bizsys-onlyoffice
    restart: unless-stopped
    environment:
      JWT_ENABLED: "true"
      JWT_SECRET: ${ONLYOFFICE_JWT_SECRET}
      JWT_HEADER: AuthorizationJwt
    ports:
      - "127.0.0.1:18090:80"   # 不对公网直接暴露，统一走内网反代
    volumes:
      - /var/lib/bizsys/onlyoffice/data:/var/www/onlyoffice/Data
      - /var/lib/bizsys/onlyoffice/logs:/var/log/onlyoffice
```

**配置项**（存 `sys_config` 并在设置页新增「NAS 与在线编辑」卡片，权限 `admin:storage:list/edit`；密钥字段 AES-GCM `enc:` 加密，出参只回 `xxxSet` 不回明文）：
- `storage.nas.protocol`（`smb` / `webdav`）、`storage.nas.host`、`storage.nas.share`、`storage.nas.username`、`storage.nas.password`（密文）、`storage.nas.mount_point`（`/app/nas`）、`storage.nas.webdav_url`
- `office.onlyoffice.enabled`、`office.onlyoffice.server_url`（**浏览器可达的地址**，用于加载编辑器 JS）、`office.onlyoffice.jwt_secret`（密文）、`office.onlyoffice.internal_file_base`（**OnlyOffice 容器能访问到 bizSys 后端的地址**，如 `http://192.168.x.20:8000`）

**打开编辑器流程**：

1. 前端点击「在线编辑 / 预览」→ `POST /file-center/files/{id}/office-session` `{mode: 'edit'|'view'}`（或挂在 `/knowledge/files/{domain}/{id}/office-session`，在 knowledge 域提供统一入口）：
   - 后端校验读/写权限 + 文档是否锁定（签章报告/非协作签出锁被他人持有时强制 `mode='view'`）；
   - 签发**一次性编辑器会话 token**（存 Redis，TTL 8 小时，绑定 `uid + domain + file_id + perm`）；
2. 返回 OnlyOffice `config` + 签名 `token`（用 OnlyOffice JWT_SECRET 对 config 签名）：
   - `document.key` = **`f{file_id}_v{kb_version}_h{sha256前8位}_{session短码}`** —— **每次保存新版本后 key 必须变化**，否则 OnlyOffice 会命中旧缓存不刷新（最常见的集成坑！）；
   - `document.url` = `{office.onlyoffice.internal_file_base}/api/v1/file-center/office-files/{file_id}/content?ticket={一次性下载票据}`（票据 TTL 10 分钟、限该文档、只读一次或限会话内读取）；
   - `editorConfig.callbackUrl` = `{office.onlyoffice.internal_file_base}/api/v1/file-center/office-callback?session={会话token}`；
   - `permissions`：`edit = (mode=='edit')`、`download = 可下载`、`print = 可打印`、`copy = 可复制` —— **涉密数模/图纸可配置为只在线看、禁下载/禁打印/禁复制**（TISAX/保密场景很实用）。
3. **预览取文件端点** `GET /file-center/office-files/{id}/content?ticket=...`：**免登录但凭票据鉴权**（类视图公开票据机制与门户下载码一致），响应流式从 NAS 读出并支持 Range。
4. **保存回调** `POST /file-center/office-callback?session=...`（无会话 Cookie/Bearer，鉴权完全靠 **OnlyOffice JWT 验签 + Redis session 校验**）：
   - 解析 `status`：`1`（编辑中，更新在线状态不保存）、`2`（关闭并保存）、`6`（强制保存 Ctrl+S）；
   - `status ∈ {2, 6}` 时从回调的 `url` 下载编辑后的文件，**SSRF 硬防护：回调 url 的 scheme+host+port 必须与配置的 OnlyOffice 服务内网地址完全一致**（否则返回 error，防攻击者构造回调让后端去内网任意地址拉文件）；
   - 校验文件大小与魔数 → 写入 NAS **新对象键**（绝不覆盖原对象）→ 新建 `sys_attachment`（旧行保留）→ 若是 `kb` 文档则 `add_version` 写新版本（`comment='OnlyOffice 在线编辑'`，`operator_id` 取 session 里的真实用户），业务附件则把新行 `file_id` 关联到业务指针并在 `extra` 记录 `prev_file_id`；
   - 返回 `{"error": 0}`（OnlyOffice 要求严格这个 JSON 格式，不能包 bizSys 信封！**该端点必须绕开 `EnvelopeRoute` 或返回已格式化 Response**，参考二维码 SVG 不过信封的做法）。
5. 多人同时在线编辑：OnlyOffice 原生协同（光标与段落锁由 OnlyOffice 管理），只要会话 token 对应不同用户，最后一个文档关闭触发 `status=2` 合并回写为一个新版本；同时本系统会话只允许有 `edit` 权限的人作为编辑者进入，否则一律 `mode='view'`（只读模式产生的 `status` 变更不落新版本）。

> **网络连通性必检（部署最容易翻车的地方）**：
> - **浏览器**必须能访问 `office.onlyoffice.server_url`（加载 OnlyOffice 前端脚本）；
> - **OnlyOffice 容器**必须能访问 `office.onlyoffice.internal_file_base`（拉原文件）；
> - **OnlyOffice 容器**必须能回调到 `callbackUrl` 指向的后端地址；
> - **bizSys 后端**必须能直接访问 OnlyOffice 回调里 `url` 对应的 OnlyOffice 服务（下载保存后的文件）。
> 四个方向建议在「存储与在线编辑设置」页做**一键连通性自检**（后端分别探测 OnlyOffice `/healthcheck`、模拟内网自拉地址可达性并返回明确诊断）。如果 OnlyOffice 跑在 NAS 容器里用 `portal.hmvic.cn` 公网域名回连，会遇到 NAT hairpin（内网绕公网回不来）问题，因此**回调/取文件地址务必配置内网 IP 或内网域名**。

#### 模式 B：文本在线编辑（txt / md / csv / json / 日志）

- 后端新增 `GET /file-center/files/{id}/text`（读全文，上限如 5MB）与 `POST /file-center/files/{id}/text-save` `{content, baseVersion, lockToken}`：
  - 校验 `edit` 权限 + 乐观锁 `baseVersion == doc.current_version`（不符抛冲突 409 让用户对比新版本，不静默覆盖）；
  - 直接以新文本生成新对象、新版本记录，全程在 bizSys 内完成，不依赖 OnlyOffice。

#### 模式 C：专业格式“签出 → 下载编辑 → 回传新版本”（数模 STEP/IGS、二维 CAD、固件包等）

- 点击「签出编辑」→ `POST .../checkout`（创建 `sys_file_lock`，30 分钟 TTL，编辑页每 5 分钟自动续期）；
- 下载原文件到本地用专业软件改（文件加锁后其他人在线只能“查看”，不能覆盖）；
- 改完回页面「上传签回版本」（必须携带 `lockToken` 且 `baseVersion` 仍等于签出时的版本）→ 生成新版本并释放锁；
- 超时未续期自动过期释放；放弃修改点「取消签出」不生成新版本。

### 6.5 外部分享链接与门户下载（保持闭环）

- 现有 `kb_share_link`（手机号 + 短信验证码 + 2 小时 access token）外部分享：
  - 下载与上传底层改走存储引擎读取/写入 NAS；
  - 外链**不开放** OnlyOffice 协同编辑（避免外部手机号身份进入内部协同会话复杂化）；外链只提供**在线预览（强制 view）与下载/上传**（沿用现有外链权限位 `read` / `upload`）；
  - 外链上传的文件同样写 NAS + 过上传策略与魔数校验 + 写 `kb_link_log`。

### 6.6 软删、回收站与彻底删除

- **软删**：完全保持现状——`recycle.soft_delete(...)`，NAS 物理对象**原地保留不动**（恢复后立即可用，也与统一附件“软删不删盘”口径一致）。
- **回收站到期彻底删除（`purge`）**：
  - 对 `sys_attachment` 注册的 `PURGE_HOOKS` 改为：若 `object_key` 非空 → 调 `get_storage(db, row.storage_backend).delete(row.object_key)`，再处理本地兼容路径；
  - 注意**共享引用保护**：如果新旧附件或版本之间复用了同一个物理对象（默认我们每个版本都是新 UUID 对象，不复用；只有未来“去重秒传”才会复用），删除前必须检查同 `object_key` 是否还被未彻底删除的行引用。
- **一键清空测试数据（`maintenance`）**：
  - 不能简单 `rmtree` NAS 根目录。正确做法：按 `_PURGE_TABLES` 清空表之前，先把表里登记过的 `object_key` 收集出来逐个删（或只删除 `obj/` 下本环境专用的子前缀目录）；
  - 建议给 NAS 对象键加**环境前缀**（`dev/obj/...`、`prod/obj/...` 或一个环境固定根目录），让开发/测试环境永远写不到生产的 NAS 目录，一键清空也只清当前环境前缀。

---

## 7. 可靠性、性能与安全设计

### 7.1 NAS 故障不拖垮全站

- **挂载层**：SMB 挂载配 `automount` + 10s 挂载超时 + 软超时（见 4 节）；后端对存储引擎调用包一层**线程池执行 + 超时上限（读写默认 20s）**，超时抛业务异常而非无限阻塞 worker。
- **健康检查隔离**：现有 `/health` 只查 MySQL 不查 NAS（保持现状，**绝不要**把 NAS 挂进 backend 的 readiness/healthcheck 探测，否则 NAS 一抖，容器健康检查失败导致 nginx 把全站 API 流量都摘了）。
- **降级策略**：读文件失败 → 返回明确错误码与提示「文件存储服务暂不可用，请稍后重试」（例如规划错误码 `93101` NAS_UNAVAILABLE，按规范双侧登记）；**切换本地盘的自动回退仅限“本地备份副本仍存在”的迁移期**；平时上传失败**不自动静默写回本地盘**（否则又分裂成两本账，违背唯一入口——直接报错让用户重试更诚实）。
- **告警**：NAS 连续探测失败（每 5 分钟一次后台探活）→ 通过 `common/notify.py` 通知超管与系统管理员 + 写审计 `nas_health_alert`（去重防刷屏）。

### 7.2 大文件与性能

- **流式分块**：上传始终流式写 `_staging`（chunk 1MB），不在内存里 `await file.read()` 整读 GB 文件（数模文件尤其要注意）；SHA-256 在流上边读边算。
- **下载加速**（按优先级两步走）：
  - 一期：后端 `StreamingResponse`（64KB~256KB chunk）+ `Range` 支持，简单可靠；
  - 二期（大文件并发多时）：容器 nginx 也 bind mount 同一 NAS 路径（只读），鉴权通过后返回 `X-Accel-Redirect` 让 nginx 直接发文件，释放 Python worker。
- **预览缓存**：OnlyOffice 自己有缓存（靠 `document.key` 区分版本）；快速 HTML 预览文本可按 `(file_id, sha256)` 缓存到 Redis（TTL 1h），大文件避免每次点开都重新解一遍 docx。
- **权限查询避免 N+1**：文件中心业务附件列表一次批量取回 `owner_id` 对应单据状态（复用现有 `map_of` 思路），不逐行查单据。

### 7.3 安全清单（逐条对照）

| 风险 | 防护措施 |
| --- | --- |
| 员工绕过 bizSys 直接改 NAS 文件 | NAS 共享只授权 `bizsys-svc` 账号，普通员工零权限；SMB 密码不落代码库、落 `sys_config` 用 AES-GCM 密文 |
| 越权看文件（ID 遍历） | 所有文件下载/预览接口先做归属/文档权限校验；业务附件按各域 ACL 白名单映射；外链与预览票据都是短 TTL + 绑定文件 id |
| 越权搜到正文摘要 | 全文检索先按可见 ID 集合过滤（SQL 层权限条件），再返回命中摘要（命中片段只截 ±60 字） |
| 路径穿越 / 危险文件名 | 物理对象键由服务端 UUID 生成；`object_key` 白名单正则 + 禁 `..`；下载 `Content-Disposition` 文件名用 `att.clean_file_name` + RFC5987 编码 + `X-Content-Type-Options: nosniff`；只有 `INLINE_TYPES` 允许 inline（html/svg 强制下载） |
| OnlyOffice 回调伪造 | 强制 JWT 校验（与 OnlyOffice 配置同一 `JWT_SECRET`），回调 URL 携带 Redis 一次性/短时会话票据；下载回写文件只信任文件流本身并重新魔数校验 |
| OnlyOffice SSRF | 回调 JSON 里的文件下载 `url` 严格校验 host:port 等于配置的 OnlyOffice 内网地址 |
| 上传恶意文件 | 继续走 `upload_policy` + 扩展名白名单 + 魔数校验（Office 压缩包验 `[Content_Types].xml`），重名存储按 UUID 隔离（防同名覆盖） |
| 权限泄露：涉密图纸外流 | 编辑会话支持按文档配置 `permissions.download/print/copy = false`（OnlyOffice 限制下载/打印/复制）；NAS 层 2FA 只留给 DSM 管理员，服务账号不启 2FA 但绑定来源 IP（DSM 防火墙仅放行后端服务器 IP） |
| 审计留痕 | 上传、下载、预览、在线编辑保存（含新旧版本号与 sha256）、签出/归还、权限变更、外链访问、NAS 配置修改全部写 `sys_audit_log`（`client_ip(request)` 真实 IP） |

---

## 8. 与现有域的衔接边界（避免“大拆大改”）

1. **`sys_attachment` 是统一物理入口，不动各域路由与权限码**：合同、报告、OA、反馈、计量上传下载 URL 完全不变，所以前端现有业务页面零改动即可享受 NAS 存储与在线预览/编辑。
2. **业务附件接入“在线编辑”的最简路径**：
   - 用户在文件中心打开业务附件（统一抽屉）就能预览；
   - 若要在系统里在线编辑合同 Word 附件：合同附件本身存在 `ctr_contract` 下的 `sys_attachment(domain='contract')`。设计时把 OnlyOffice 会话通用化（以 `domain + id` 寻址 `sys_attachment`），**有 `edit` 权限（= 拥有该单据编辑权限，如合同草稿可编辑、已审批/已签章锁定不可编辑）才允许在线改**；保存新版本后更新单据当前附件指针（或把编辑入口限制为走“文件中心知识文档”模式）。
   - **推荐一期范围**：在线编辑先对「文件中心（kb 文档）」全面开放（版本链最完整）；业务附件一期开放**统一预览与下载**，其中草稿态文档/合同附件可按需开启 OnlyOffice 编辑（已审批/已签章强制只读）。这样既兑现“文件管理唯一入口（浏览/查询/预览/编辑）”，又不在一期冒改动合同审批锁定语义的险。
3. **数模/刀路大文件（`das_asset_file`）**：二期切到同一存储引擎（只改它的 `abs_path`/下载实现为 `get_storage`，保留 `das_asset_file` 的版本链与权限），GB 级 CAD 模型同样受益 NAS 空间与快照保护。

---

## 9. 管理端与运维可观测设计

- **系统管理 → 平台配置 → 「存储与在线编辑」页**（菜单 `StorageSettings`，权限 `admin:storage:list` / `admin:storage:edit` 在 `MENU_TREE` 登记）：
  - 存储后端选择与连接参数（协议 SMB/WebDAV、地址、共享目录、账号、密码掩码）；
  - **「测试连接」按钮**（`POST /admin/storage/test`）：真实挂载点读写测试（写一个临时文件、读回校验 sha256、删除临时文件）、返回延迟 ms、可用容量（`df` / statvfs 总 GB/剩余 GB 显示在页面顶部）、OnlyOffice 四项网络连通性诊断；
  - **环境隔离前缀**展示（生产 `prod`，测试 `test`），防误写。
- **NAS 运行卡片**：剩余空间、剩余比例低于阈值（默认 20%）告警；最近 24 小时文件读写失败次数、待索引全文任务数、在线编辑会话数。
- **每日一致性对账任务**（复用现有调度器模式：每日低峰 + Redis 日锁 + 独立 session，失败不阻塞主服务）：
  - 抽查/全量核对近 7 天有变动的 `object_key` 是否存在、size 是否与 DB 一致；
  - 不一致的只记入「数据质量诊断」列表（沿用模型中心 QC 原则：**只读报告、不自动删库、不自动改指向**），管理员可触发重新同步或恢复。

---

## 10. 分阶段实施计划与工作量估算

| 阶段 | 内容 | 预估工作量 | 验收标准 |
| --- | --- | --- | --- |
| **P0 采购与基础设施**（IT 先行，可与开发并行） | NAS 上架、RAID、兼容盘确认、内存/缓存、UPS、网络；建 `bizsys-files` 共享与 `bizsys-svc` 账号；宿主机 CIFS 挂载并配置 systemd automount 与超时；OnlyOffice 容器部署与内网反代 | 2~3 天（不含采购物流） | 宿主机与后端容器在 `/app/nas` 内写读测试通过；拔网线模拟 10s 内超时不挂死 |
| **P1 存储引擎与统一附件切 NAS** | `app/services/storage/`（local + smb/webdav）+ `sys_attachment` 扩列与手写迁移 + `att.save_upload`/`file_response`/purge 改造 + 设置页「存储设置」+ 连接自检 + 存量迁移脚本（sha256 校验 + dry-run） | 5~8 人日 | 新上传附件落 NAS、老附件本地/NAS 双读正常；迁移脚本迁移后 sha256 100% 一致；软删恢复与到期 purge 正确清 NAS |
| **P2 唯一文件中心 + 搜索 + OnlyOffice 在线编辑/预览** | 文件中心整合「知识库 + 业务域附件视图」（一套抽屉组件）+ 权限白名单合并 + 全文索引表与异步抽文本 + `office-session` / `office-files` / `office-callback` 端点 + 前端 OnlyOffice 组件与文本编辑器 + 签出锁 | 8~12 人日 | 员工只用一个入口搜到业务附件与知识文档；Word 在线改完生成新版本可回滚、老版本可下载；签章报告无法编辑；无权限用户搜不到/打不开；回调伪造与 SSRF 用例被拦 |
| **P3 加固与二期范围** | 每日对账与容量告警、数模 GB 级文件切 NAS、OnlyOffice 协同状态展示与外链预览增强、X-Accel-Redirect 优化、快照策略定期核查脚本 | 4~6 人日 | GB 级数模在 NAS 正常流转；容量/故障告警到管理员；对账无漂移 |

> **测试与回归要点**（落地时遵循仓库规范）：
> - 后端每类新增端点与 bug 补 pytest（全文检索权限隔离、业务附件映射白名单、OnlyOffice 回调 JWT 验签失败 / URL 非白名单 SSRF 拒绝 / 正常保存生成新版本、签章文件拒绝编辑、回收站 purge 删 NAS 对象）；
> - 迁移脚本测试确保只改 `object_key` 列不动业务引用 id；
> - `MENU_TREE` 新增权限码、错误码双侧登记、`maintenance::_PURGE_TABLES`（两张新表）登记、`guide.md` 说明书与 `docs/api-contract.md` 同步更新；
> - 上传格式/大小仍只改 `upload_policy` 注册表。

---

## 11. 需要你拍板的 4 个关键决策（附我的建议）

1. **普通员工是否保留直接访问 NAS 共享盘（Windows 资源管理器）？**
   - **建议：不保留写权限，只保留 bizSys 唯一入口。** 否则“唯一入口”名存实亡，版本冲突、权限绕过和审计断链必然出现。若习惯资源管理器，可给**按权限划分的只读镜像目录**应急。
2. **OnlyOffice 装在哪里？**
   - **建议：优先装在 bizSys 服务器（或内网独立虚拟机）上**，NAS 专职存储（最稳定）；如果内网服务器资源紧张、NAS 扩到 16~32GB 内存且网络同网段，也可以装在 DS925+ 的 Container Manager 里（省一台机器）。
3. **存储协议默认选哪个？**
   - **建议：默认 SMB3 宿主机挂载**（同机房性能最好、代码最直白）；若采购后发现 NAS 要放在异地机房跨广域网访问，则在设置页切 **WebDAV over HTTPS**（存储抽象层支持一行配置切换，代码已预留）。
4. **一期在线编辑的范围？**
   - **建议：文件中心（kb 文档）全量支持 OnlyOffice 在线编辑与版本管理；业务单据附件一期统一预览/下载，二期按域灰度开放编辑**（避开审批中/已签章单据状态锁定的复杂冲突）。
