"""数据库备份执行：mysqldump 优先，不可用降级内置逐表导出；SQLite 直接复制库文件。

备份文件：{dir}/bizsys_YYYYMMDD_HHMMSS.sql.gz + 同名 .files.tar.gz + .meta.json。
SQL 恢复：gunzip 后 mysql < file.sql；附件从 .files.tar.gz 按原目录恢复。

**完整性口径**（0.16.0 起）：
- 每个产物先写 `<name>.part` 临时文件，写完 `os.replace` 原子改名 —— 不会出现
  「半截的 .sql.gz 看起来像个合法备份」；
- `.meta.json` 记录每个产物的 **sha256**、**字节数**，以及备份时刻各表**精确行数**
  （`rowCounts`），恢复后可比对（见 `deploy/RESTORE.md` 的校验步骤）；
- `verify_backup()` 重算 sha256 并与 meta 比对，用于恢复前/后的完整性确认。
"""

import gzip
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tarfile
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine.url import make_url

from app.core.config import settings

logger = logging.getLogger("bizsys.backup")

META_SUFFIX = ".meta.json"
PART_SUFFIX = ".part"


def mysqldump_path() -> str | None:
    return shutil.which("mysqldump")


def backup_root() -> Path:
    """备份根目录（`settings.backup_root_dir`）。"""
    return Path(settings.backup_root_dir or "./backups")


def backup_dir(configured: str = "") -> Path:
    """解析备份目录，**强制落在备份根目录下**。

    安全口径：`backup.dir` 存在 `sys_config` 里，管理员可改。旧实现直接
    `Path(configured)` —— 把它写成 `/etc`、`/app` 或 `../../..` 就能让备份（及
    `.files.tar.gz` 归档）写到容器内任意路径（覆盖配置、写满根分区、路径穿越）。

    现在只接受**位于 `settings.backup_root_dir` 之下**的目录（含根目录本身），
    解析时用 `resolve()` 消掉 `..` 与符号链接。越界一律拒绝（`ValueError`，
    由调用方转成业务错误）。要放开范围请显式把 `BACKUP_ROOT_DIR` 设成更大的目录。
    """
    root = backup_root().resolve()
    raw = (configured or "").strip()
    target = Path(raw) if raw else root
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"备份目录 {resolved} 不在允许的根目录 {root} 之下，请调整 BACKUP_ROOT_DIR")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_replace(part: Path, dest: Path) -> None:
    """写完临时文件后原子改名；失败时清理临时文件，不留半成品。"""
    try:
        os.replace(part, dest)
    except OSError:
        part.unlink(missing_ok=True)
        raise


def _esc(v: object) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    if isinstance(v, datetime):
        v = v.strftime("%Y-%m-%d %H:%M:%S")
    s = str(v)
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r") + "'"


def _non_generated_columns(cur, table: str) -> list[str]:
    """表的普通（非 GENERATED）列名；内置导出只插这些列，避免恢复生成列报 ERROR 3105。"""
    cur.execute(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
        "AND INSTR(EXTRA, 'GENERATED') = 0 ORDER BY ORDINAL_POSITION",
        (table,),
    )
    return [r[0] for r in cur.fetchall()]


def _builtin_mysql_dump(url, dest: Path) -> None:
    """纯 Python 逐表导出（DDL + INSERT），不依赖 mysqldump。"""
    import pymysql

    conn = pymysql.connect(
        host=url.host or "127.0.0.1",
        port=url.port or 3306,
        user=url.username or "",
        password=url.password or "",
        database=url.database,
        charset="utf8mb4",
    )
    try:
        with conn.cursor() as cur, gzip.open(dest, "wt", encoding="utf-8") as gz:
            cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            gz.write(f"-- bizSys builtin backup {datetime.now():%Y-%m-%d %H:%M:%S}\nSET FOREIGN_KEY_CHECKS=0;\n")
            cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
            tables = [r[0] for r in cur.fetchall()]
            for table in tables:
                cur.execute(f"SHOW CREATE TABLE `{table}`")
                create_sql = cur.fetchone()[1]
                gz.write(f"\nDROP TABLE IF EXISTS `{table}`;\n{create_sql};\n")
                cols_list = _non_generated_columns(cur, table)
                if not cols_list:
                    continue
                cols = ",".join(f"`{c}`" for c in cols_list)
                # SSCursor 服务端游标流式读取，避免大表 fetchall 把内存撑爆；
                # 跳过 GENERATED 列（MySQL 禁止对生成列显式 INSERT，否则恢复报 3105）
                ss = conn.cursor(pymysql.cursors.SSCursor)
                try:
                    ss.execute(f"SELECT {cols} FROM `{table}`")
                    while True:
                        batch = ss.fetchmany(500)
                        if not batch:
                            break
                        values = ",\n".join("(" + ",".join(_esc(v) for v in row) + ")" for row in batch)
                        gz.write(f"INSERT INTO `{table}` ({cols}) VALUES\n{values};\n")
                finally:
                    ss.close()
            gz.write("SET FOREIGN_KEY_CHECKS=1;\n")
    finally:
        conn.rollback()
        conn.close()


def _row_counts(url) -> dict[str, int]:
    """备份时刻各表精确行数（恢复后比对用）。

    失败不阻断备份 —— 返回空 dict，meta 里就没有 rowCounts，校验步骤会提示「无行数基线」。
    """
    try:
        import pymysql
    except ImportError:  # pragma: no cover
        return {}
    try:
        conn = pymysql.connect(
            host=url.host or "127.0.0.1",
            port=url.port or 3306,
            user=url.username or "",
            password=url.password or "",
            database=url.database,
            charset="utf8mb4",
            connect_timeout=10,
            read_timeout=120,
        )
    except Exception:  # noqa: BLE001
        logger.warning("取行数基线失败（连接失败），本次备份 meta 不含 rowCounts")
        return {}
    try:
        counts: dict[str, int] = {}
        with conn.cursor() as cur:
            cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
            tables = [r[0] for r in cur.fetchall()]
            for table in tables:
                cur.execute(f"SELECT COUNT(*) FROM `{table}`")
                counts[table] = int(cur.fetchone()[0])
        return counts
    except Exception:  # noqa: BLE001
        logger.warning("取行数基线失败，本次备份 meta 不含 rowCounts", exc_info=True)
        return {}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _mysqldump(url, dest: Path, dump_bin: str) -> None:
    env = {**os.environ, "MYSQL_PWD": url.password or ""}  # 避免密码出现在进程列表
    cmd = [
        dump_bin,
        f"--host={url.host or '127.0.0.1'}",
        f"--port={url.port or 3306}",
        f"--user={url.username or ''}",
        "--single-transaction",
        "--default-character-set=utf8mb4",
        # --routines/--events：默认 **不导出** 存储过程、函数与定时事件。
        # 本仓 n8 迁移用 CREATE TRIGGER 建了 sys_audit_log 的只追加触发器，
        # 触发器默认会导出，但 routines/events 不会 —— 漏掉它们恢复出来的库
        # 会静默缺能力（定时任务蒸发）。
        "--routines",
        "--events",
        # --hex-blob：二进制列按十六进制导出，避免字符集转换损坏
        "--hex-blob",
        # --no-tablespaces：8.0+ 默认要 PROCESS 权限，容器里 root 也常被拒
        "--no-tablespaces",
        # --quick：逐行流式，不把整表读进内存（大库防 OOM）
        "--quick",
        url.database,
    ]
    # 注意：不能把 gzip 文件对象直接交给 subprocess 当 stdout——子进程走的是
    # 底层 fd，会绕过 GzipFile 的压缩写出裸 SQL（文件名却叫 .sql.gz，恢复时
    # gunzip 直接失败）。先落原始转储，再流式压缩。
    raw = dest.with_name(dest.name + ".raw")
    part = dest.with_name(dest.name + PART_SUFFIX)
    try:
        with open(raw, "wb") as out:
            proc = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE, env=env, timeout=600)
        if proc.returncode != 0:
            raise RuntimeError(f"mysqldump 失败：{proc.stderr.decode(errors='replace')[:300]}")
        with open(raw, "rb") as src, gzip.open(part, "wb") as gz:
            shutil.copyfileobj(src, gz)
        _atomic_replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        raise
    finally:
        raw.unlink(missing_ok=True)


def files_backup_name(sql_name: str) -> str:
    return sql_name.removesuffix(".sql.gz") + ".files.tar.gz"


def _write_files_archive(sql_path: Path) -> dict:
    """打包 uploads 业务文件。

    **不打包审计锚点目录**：锚点的价值在于「与数据库不同故障域」—— 它要能发现
    「整条链被重写或截断」。把锚点打进可下载的备份包，等于让拿到备份的人同时
    拿到改链所需的全部材料（DB dump + 锚点），C1 的设计意图直接落空。
    锚点应当落在 DB 之外的主机或对象存储（开启对象锁），由部署侧负责。

    先写 `.part` 再原子改名：打包期间正在上传的附件不会让产物变成半成品，
    也不会让「文件列表已写进 tar、但文件被删」的窗口暴露给恢复流程。
    """
    archive = sql_path.with_name(files_backup_name(sql_path.name))
    part = archive.with_name(archive.name + PART_SUFFIX)
    try:
        with tarfile.open(part, "w:gz") as tar:
            for source, arcname in ((Path(settings.upload_dir), "uploads"),):
                if source.exists():
                    tar.add(source, arcname=arcname, recursive=True)
        _atomic_replace(part, archive)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return {
        "filesName": archive.name,
        "filesSize": archive.stat().st_size,
        "filesSha256": _sha256(archive),
    }


def run_backup(kind: str = "manual", configured_dir: str = "") -> dict:
    """执行一次备份并应用保留策略；返回备份信息 dict。"""
    url = make_url(settings.db_url)
    out_dir = backup_dir(configured_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = out_dir / f"bizsys_{stamp}.sql.gz"
    # 同秒并发兜底
    n = 1
    while dest.exists():
        dest = out_dir / f"bizsys_{stamp}_{n}.sql.gz"
        n += 1

    # 行数基线在 dump **之前**取：与 dump 同一时刻的近似快照（mysqldump 用
    # --single-transaction 一致性快照，两者不严格同一事务，允许小幅偏差）。
    row_counts = {} if url.drivername.startswith("sqlite") else _row_counts(url)

    if url.drivername.startswith("sqlite"):
        db_file = Path(url.database or "")
        if not db_file.exists():
            raise RuntimeError(f"SQLite 库文件不存在：{db_file}")
        part = dest.with_name(dest.name + PART_SUFFIX)
        try:
            with open(db_file, "rb") as src, gzip.open(part, "wb") as gz:
                shutil.copyfileobj(src, gz)
            _atomic_replace(part, dest)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        tool = "sqlite-copy"
    else:
        dump_bin = mysqldump_path()
        if dump_bin:
            _mysqldump(url, dest, dump_bin)
            tool = "mysqldump"
        else:
            logger.warning("mysqldump 不可用，使用内置逐表导出")
            part = dest.with_name(dest.name + PART_SUFFIX)
            try:
                _builtin_mysql_dump(url, part)
                _atomic_replace(part, dest)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
            tool = "builtin"

    info = {
        "name": dest.name,
        "size": dest.stat().st_size,
        "sha256": _sha256(dest),
        "kind": kind,
        "tool": tool,
        "createdAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if row_counts:
        info["rowCounts"] = row_counts
        info["totalRows"] = sum(row_counts.values())
    info.update(_write_files_archive(dest))
    meta_path = out_dir / f"{dest.name}{META_SUFFIX}"
    meta_part = meta_path.with_name(meta_path.name + PART_SUFFIX)
    meta_part.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    _atomic_replace(meta_part, meta_path)
    return info


def verify_backup(name: str, configured_dir: str = "") -> dict:
    """重算 sha256 与 meta 比对（恢复前 / 恢复后都该跑一次）。

    返回 `{"ok": bool, "checks": [{target, expected, actual, ok}], "rowCounts": {...}}`。
    meta 缺失或没有 sha256（旧备份）时 `ok=False` 并说明原因 —— 不假装通过。
    """
    sql_path = resolve_backup(name, configured_dir)
    meta_path = sql_path.with_name(sql_path.name + META_SUFFIX)
    checks: list[dict] = []
    meta: dict = {}
    if not meta_path.exists():
        return {"ok": False, "checks": [], "error": "缺少 .meta.json，无法校验"}
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "checks": [], "error": f".meta.json 解析失败：{exc}"}

    def _check(target: Path, key: str, label: str) -> None:
        expected = meta.get(key)
        if not expected:
            checks.append({"target": label, "expected": "", "actual": "", "ok": False,
                           "note": "meta 无该字段（旧备份）"})
            return
        actual = _sha256(target) if target.exists() else "<文件缺失>"
        checks.append({"target": label, "expected": expected, "actual": actual, "ok": actual == expected})

    _check(sql_path, "sha256", sql_path.name)
    files_path = sql_path.with_name(files_backup_name(sql_path.name))
    if meta.get("filesName"):
        _check(files_path, "filesSha256", files_path.name)

    return {
        "ok": all(c["ok"] for c in checks) and bool(checks),
        "checks": checks,
        "rowCounts": meta.get("rowCounts", {}),
        "totalRows": meta.get("totalRows"),
        "createdAt": meta.get("createdAt", ""),
    }


def list_backups(configured_dir: str = "") -> list[dict]:
    out_dir = backup_dir(configured_dir)
    items = []
    for f in sorted(out_dir.glob("bizsys_*.sql.gz"), key=lambda x: x.name, reverse=True):
        meta_file = f.with_name(f.name + META_SUFFIX)
        meta = {}
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                meta = {}
        items.append(
            {
                "name": f.name,
                "size": f.stat().st_size,
                "sha256": meta.get("sha256", ""),
                "kind": meta.get("kind", "manual"),
                "tool": meta.get("tool", ""),
                "createdAt": meta.get("createdAt")
                or datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "filesName": meta.get("filesName", ""),
                "filesSize": meta.get("filesSize", 0),
                "filesSha256": meta.get("filesSha256", ""),
                "totalRows": meta.get("totalRows"),
                # sha256 缺失 = 0.16.0 之前的旧备份，恢复前必须人工确认
                "verifiable": bool(meta.get("sha256")),
            }
        )
    return items


def resolve_backup(name: str, configured_dir: str = "") -> Path:
    """按文件名解析备份路径（防目录穿越）。"""
    if not name or "/" in name or "\\" in name or not name.endswith(".sql.gz"):
        raise FileNotFoundError(name)
    dest = backup_dir(configured_dir) / name
    if not dest.exists():
        raise FileNotFoundError(name)
    return dest


def resolve_files_backup(name: str, configured_dir: str = "") -> Path:
    sql_path = resolve_backup(name, configured_dir)
    dest = sql_path.with_name(files_backup_name(sql_path.name))
    if not dest.exists():
        raise FileNotFoundError(name)
    return dest


def delete_backup(name: str, configured_dir: str = "") -> None:
    dest = resolve_backup(name, configured_dir)
    files_path = dest.with_name(files_backup_name(dest.name))
    dest.unlink()
    files_path.unlink(missing_ok=True)
    dest.with_name(dest.name + META_SUFFIX).unlink(missing_ok=True)
    # 崩溃残留的临时文件一并清掉，否则会占空间且看起来像备份
    for leftover in (
        dest.with_name(dest.name + PART_SUFFIX),
        dest.with_name(dest.name + ".raw"),
        files_path.with_name(files_path.name + PART_SUFFIX),
        dest.with_name(dest.name + META_SUFFIX + PART_SUFFIX),
    ):
        leftover.unlink(missing_ok=True)


def apply_retention(retention: int, configured_dir: str = "") -> int:
    """按保留份数清理最旧备份，返回删除数。"""
    if retention <= 0:
        return 0
    items = list_backups(configured_dir)  # 新的在前
    removed = 0
    for it in items[retention:]:
        try:
            delete_backup(it["name"], configured_dir)
            removed += 1
        except OSError:
            logger.warning("备份清理失败：%s", it["name"])
    return removed
