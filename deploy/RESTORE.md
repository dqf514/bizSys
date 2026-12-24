# bizSys 恢复手册（可执行）

> **上线前必须完整演练一次。** 没演练过的备份方案，在真正需要时大概率不能用。
> 演练请在**独立机器或独立数据目录**上做，不要在生产库上直接试。

备份由三类文件组成（同名不同后缀）：

| 文件 | 内容 |
| --- | --- |
| `bizsys_YYYYMMDD_HHMMSS.sql.gz` | 一致性数据库快照（`--single-transaction`，含 routines / events / 触发器） |
| `bizsys_YYYYMMDD_HHMMSS.files.tar.gz` | `uploads/` 业务附件（**不含审计锚点**） |
| `bizsys_YYYYMMDD_HHMMSS.sql.gz.meta.json` | 大小、**sha256**、工具、备份时刻**各表精确行数**（`rowCounts`） |

> **审计锚点不在备份包里**（设计如此：锚点的价值在于「与数据库不同故障域」，
> 打进可下载的备份包等于让拿到备份的人同时拿到改链所需的全部材料）。
> 锚点在 `AUDIT_ANCHOR_DIR`（独立 Docker 卷 / 独立磁盘），恢复时**不要**用备份覆盖它。

---

## 0. 恢复前：先校验备份本身

被损坏的备份恢复出来比不恢复更糟（你以为数据回来了，其实少了半年）。

```bash
cd /var/www/bizSys
BACKUP_DIR=/mnt/backup-disk/bizsys/backups
NAME=bizsys_20261204_020000.sql.gz      # 换成实际文件名

ls -l "$BACKUP_DIR/$NAME" \
      "$BACKUP_DIR/${NAME%.sql.gz}.files.tar.gz" \
      "$BACKUP_DIR/$NAME.meta.json"
```

### 0.1 用应用自带的校验（推荐）

`app.modules.maintenance.backup.verify_backup()` 会重算 sha256 并与 meta 比对，
同时把 meta 里的行数基线一并返回。`BACKUPS_DIR` 已由 compose 映射到容器内 `/app/backups`：

```bash
docker compose -f deploy/docker-compose.yml run --rm --no-deps \
  -e BACKUP_NAME="$NAME" \
  backend python -c "import json,os,sys; \
from app.modules.maintenance import backup as b; \
r=b.verify_backup(os.environ['BACKUP_NAME'], ''); \
print(json.dumps(r, ensure_ascii=False, indent=2)); \
sys.exit(0 if r['ok'] else 1)"
```

`ok=true` 且每个 check 的 `expected == actual` 才继续。
`meta 无该字段（旧备份）` 出现在 note 里 = 这份备份**没有** sha256，不能当作已校验（见 0.2 的判定）。

### 0.2 手工校验（不依赖应用）

```bash
# 期望值来自 meta
python3 - "$BACKUP_DIR/$NAME.meta.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
print("sql   sha256:", m.get("sha256", "<旧备份，无此字段>"))
print("files sha256:", m.get("filesSha256", "<旧备份，无此字段>"))
print("totalRows   :", m.get("totalRows", "<无行数基线>"))
PY

# 实际值
sha256sum "$BACKUP_DIR/$NAME" "${BACKUP_DIR}/${NAME%.sql.gz}.files.tar.gz"

# gzip 完整性（能完整解一遍才算没坏）
gzip -t "$BACKUP_DIR/$NAME" && echo "sql.gz OK"
tar -tzf "${BACKUP_DIR}/${NAME%.sql.gz}.files.tar.gz" > /dev/null && echo "files.tar.gz OK"
```

**判定**：

- 两个 sha256 都与 meta 一致 → 继续。
- meta 里没有 `sha256`（0.16.0 之前的旧备份）→ **不要当作已校验**。
  至少跑 `gzip -t` + `tar -tzf`，并在恢复后**逐表比对行数**（备份里没有基线，只能与生产现状比）。
- sha256 不一致 / `gzip -t` 失败 → **换一份备份**，或从异地副本（rclone/rsync 目标）取。

---

### 0.3 自动化恢复演练（恢复到临时隔离库，推荐定期执行）

「sha256 一致」只证明文件没坏，**不证明 SQL 能顺利导完、行数对得上**。上线前和每月例行演练用内置脚本：
它会先把备份恢复到随机命名的 `<源库>_drill_<hex>` 独立临时库（绝不动生产库），逐表比对 `.meta.json`
行数基线（默认千分之一容差）并检查 `sys_user` / `sys_menu` / `alembic_version` 非空，结束后自动 DROP 临时库。

```bash
# 在 backend 容器内直接运行（镜像内已含 mysql 客户端与 app 包；备份根目录默认 /app/backups）
docker compose -f deploy/docker-compose.yml exec -T   backend python -m app.modules.maintenance.drill
# 指定某一份：追加 --name bizsys_YYYYMMDD_HHMMSS.sql.gz
# 人工保留临时库排查：追加 --keep-scratch
```

退出码 `0` 且输出 JSON 里 `"ok": true`、`"scratchDropped": true` 才算演练通过。
演练脚本不会重启或触碰生产 backend / 数据库，可在线低峰期执行。

---

## 1. 决定恢复范围

| 场景 | 做法 |
| --- | --- |
| 迁移写坏了数据（刚发布就发现） | 走 §2「只恢复数据库」 |
| 误删/误改少量业务数据 | **不要整库恢复** —— 用 `mysqldump` 从备份里抽单表再导入，否则会丢掉备份之后的所有正常业务 |
| 磁盘损坏 / 整机更换 | 走 §3「全量恢复（DB + 附件）」 |
| 只想找回某个被删的附件 | `tar -xzf` 单文件到临时目录再拷回 `uploads/`，**不要**整包覆盖 |

---

## 2. 只恢复数据库

> ⚠️ 这会**丢弃备份时刻之后的全部数据库写入**。先跟业务确认，并尽量先给当前库做一次备份。

```bash
cd /var/www/bizSys
COMPOSE="docker compose -f deploy/docker-compose.yml"
BACKUP_DIR=/mnt/backup-disk/bizsys/backups
NAME=bizsys_20261204_020000.sql.gz

# 2.1 先给「当前」库做一次备份（万一恢复错了还能回来）
$COMPOSE exec -T mysql sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" \
  --single-transaction --routines --events --hex-blob --no-tablespaces --quick bizsys' \
  | gzip > "/tmp/pre-restore-$(date +%Y%m%d_%H%M%S).sql.gz"
ls -l /tmp/pre-restore-*.sql.gz

# 2.2 停掉会写库的服务（backend 停，mysql / redis 保持运行）
$COMPOSE stop backend frontend

# 2.3 导入（不加 --force：任何 SQL 出错立即停下并看报错，避免带病跳过）
gunzip -c "$BACKUP_DIR/$NAME" \
  | $COMPOSE exec -T mysql sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" --default-character-set=utf8mb4 bizsys'
echo "import exit=$?"

# 2.4 校验（见 §4）
# 2.5 起服务
$COMPOSE up -d
$COMPOSE ps
curl -fsS http://127.0.0.1:18080/api/v1/health
```

> 备份里的 `sys_audit_log` 是**只追加**的，且带 `BEFORE UPDATE` / `BEFORE DELETE` 触发器。
> 整库导入前，dump 里已包含 `DROP TABLE IF EXISTS`，触发器随表一起重建 —— 导入本身不受影响。
> 但导入后**审计链会回到备份时刻**，与 `AUDIT_ANCHOR_DIR` 里更新的锚点对不上：
> 这是**预期行为**，请按 §5 处理，不要去改锚点文件。

---

## 3. 全量恢复（DB + 附件）

在**新机器 / 新数据目录**上：

```bash
# 3.1 准备目录（与 DEPLOY.md「上线必做清单 3」一致）
sudo mkdir -p /var/lib/bizsys/{mysql,uploads}
sudo mkdir -p /mnt/backup-disk/bizsys/{backups,audit-anchor}
sudo chown -R 999:999 /var/lib/bizsys/mysql

# 3.2 把备份与锚点拷回来
rsync -avz backup-host:/srv/bizsys/backups/ /mnt/backup-disk/bizsys/backups/
# 锚点**单独**恢复，且只在你确认它没被篡改时才覆盖
rsync -avz backup-host:/srv/bizsys/audit-anchor/ /mnt/backup-disk/bizsys/audit-anchor/

# 3.3 按 §0 校验备份
# 3.4 配 deploy/.env（DATA_ROOT / BACKUPS_DIR / AUDIT_ANCHOR_DIR），起 mysql + redis
cd /var/www/bizSys
COMPOSE="docker compose -f deploy/docker-compose.yml"
$COMPOSE up -d mysql redis
$COMPOSE ps            # 等 mysql healthy

# 3.5 导入数据库（§2.3）

# 3.6 恢复附件（**先看清单再解**，确认没有覆盖掉不该覆盖的东西）
tar -tzf "/mnt/backup-disk/bizsys/backups/${NAME%.sql.gz}.files.tar.gz" | head -20
sudo tar -xzf "/mnt/backup-disk/bizsys/backups/${NAME%.sql.gz}.files.tar.gz" \
  -C /var/lib/bizsys --strip-components=0
#   包内结构是 uploads/... → 解到 /var/lib/bizsys/uploads/...
sudo chown -R root:root /var/lib/bizsys/uploads

# 3.7 起服务 + 验收
$COMPOSE up -d
$COMPOSE ps
curl -fsS http://127.0.0.1:18080/api/v1/health
```

---

## 4. 恢复后校验（必做）

### 4.1 行数比对

meta 里的 `rowCounts` 是**备份时刻**的精确行数。恢复后逐表比对：

```bash
python3 - "$BACKUP_DIR/$NAME.meta.json" > /tmp/expected_rows.sql <<'PY'
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
rc = m.get("rowCounts") or {}
if not rc:
    sys.stderr.write("-- 本备份无行数基线（旧备份），跳过自动比对\n")
    sys.exit(0)
for t, n in sorted(rc.items()):
    print(f"SELECT '{t}' AS tbl, COUNT(*) AS n, {n} AS expected FROM `{t}`;")
PY

docker compose -f deploy/docker-compose.yml exec -T mysql \
  sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -B bizsys' < /tmp/expected_rows.sql \
  | awk '$2 != $3 { printf "❌ %s: 实际 %s / 备份时 %s\n", $1, $2, $3; bad=1 }
         END { if (!bad) print "✅ 全部表行数与备份时刻一致" }'
```

> 允许的差异：`sys_audit_log` / `sys_login_log` 等只追加表，如果你在恢复后又跑过任何操作，
> 行数会**多于**备份时刻 —— 那是正常的（多出来的应该是恢复后的新记录）。
> **少于**备份时刻才是问题。

### 4.2 审计链校验

```bash
# 登录后调用（需要 admin token）
curl -fsS -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:18080/api/v1/admin/audit-logs/chain/verify | python3 -m json.tool
```

预期：整链自洽（`ok=true`），`legacyRows` 计入存量无链行。
**锚点对不上是预期的**（备份比锚点旧）—— 见 §5。

### 4.3 业务冒烟

- 用 admin 登录，打开「客户」「合同」「任务」「报告」四个列表，确认有数据且不报 500；
- 打开任一带附件的记录，确认附件能下载（验证 `uploads/` 恢复正确）；
- 「系统管理 → 变更日志」能正常渲染（验证 `CHANGELOG.md` 在镜像里）。

---

## 5. 恢复后审计锚点对不上怎么办

备份**不含**锚点（设计如此）。恢复数据库后，链上最后一行是备份时刻的，
而 `AUDIT_ANCHOR_DIR` 里可能有一份**更新**的锚点（备份之后写的）。

- **不要**改锚点文件去迎合数据库 —— 那等于把「发现整链被重写」的能力一起改掉了；
- **不要**手工改 `sys_audit_log`（触发器会直接 `SIGNAL SQLSTATE '45000'`）；
- 正确做法：**接受这次校验失败并如实记录**。用 admin 走一次
  「系统管理 → 数据维护 → 立即备份」，备份成功会自动写一份**新锚点**（对应恢复后的链头），
  此后链校验恢复绿色。审计日志里会留下「恢复 + 重新锚定」的痕迹，这正是合规要的。

---

## 6. 常见坑

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `gunzip: unexpected end of file` | 备份文件被截断（0.16.0 之前非原子写） | 换一份备份；0.16.0 起是先写 `.part` 再原子改名，不会再有半成品 |
| 恢复后附件 404 / 死链 | 只恢复了 DB，没恢复 `uploads/` | 走 §3.6 |
| 恢复后定时任务 / 存储过程消失 | 0.16.0 之前 `mysqldump` 没加 `--routines --events` | 旧备份无法补救；从 0.16.0 的新备份恢复 |
| `sys_audit_log` 导入报 45000 | 试图 UPDATE/DELETE 审计行 | 不要改审计表；整库导入走 `DROP TABLE` 重建，不受触发器影响 |
| `mysql` 报 `Access denied for PROCESS` | mysqldump 8.0+ 默认要 PROCESS 权限 | 备份/恢复命令都加 `--no-tablespaces`（0.16.0 的备份脚本已加） |
| 恢复后前端 502 | backend 还没 healthy，frontend 已启动 | 0.16.0 起 frontend 是 `condition: service_healthy`；等 `$COMPOSE ps` 全绿 |
| 恢复后 `alembic` 版本号比代码新 | 备份来自更新的代码 | 恢复后先 `alembic current`；代码必须回滚到与备份匹配的版本 |
