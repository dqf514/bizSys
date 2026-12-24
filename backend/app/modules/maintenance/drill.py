"""备份恢复演练（非破坏性）：把备份恢复到临时隔离库，比对行数基线与关键表，完成后自动清理。

运行方式（推荐在 backend 容器内执行，镜像自带 `mysql` 客户端且 `app/` 已打包）：

    docker compose -f deploy/docker-compose.yml exec -T backend \
      python -m app.modules.maintenance.drill

宿主机本地联调（本机无 mysql 客户端但 MySQL 跑在 Docker 容器里）：

    uv run python -m app.modules.maintenance.drill --mysql-container bizsys-test-mysql

安全边界：
1. 演练前先跑 `verify_backup` 校验 sha256，校验失败直接拒绝；
2. 演练目标永远是随机命名的独立临时库 `<base>_drill_<hex>`，绝不可能写回源库；
3. 只在临时库里做导入和只读 `COUNT(*)`，结束在 `finally` 中 DROP 临时库（`--keep-scratch` 才保留排查）；
4. 密码不进命令行参数：本机经 `MYSQL_PWD` 环境变量，容器模式经 stdin 写临时 option 文件并在结束后删除。
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import pymysql
from sqlalchemy.engine.url import make_url

from app.core.config import settings
from app.modules.maintenance.backup import list_backups, resolve_backup, verify_backup

logger = logging.getLogger("bizsys.restore_drill")

_IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")
CRITICAL_TABLES = ("sys_user", "sys_menu", "alembic_version")


def safe_ident(name: str) -> str:
    if not _IDENT_RE.fullmatch(name or ""):
        raise ValueError(f"非法标识符: {name!r}")
    return name


def scratch_db_name(source_db: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_]", "_", source_db or "bizsys")[:32].strip("_") or "bizsys"
    name = f"{base}_drill_{secrets.token_hex(3)}"
    safe_ident(name)
    return name


def compare_row_counts(
    baseline: dict[str, int],
    actual: dict[str, int],
    tolerance_ratio: float = 0.001,
) -> dict[str, Any]:
    """逐表比对恢复行数与备份 meta 基线：容忍备份时刻与 dump 快照之间的极小写入偏差，少行（负偏差超容差）必报错。"""
    tables: list[dict[str, Any]] = []
    missing: list[str] = []
    for tbl, expected in sorted(baseline.items()):
        exp = int(expected)
        if tbl not in actual:
            missing.append(tbl)
            continue
        act = int(actual[tbl])
        tol = max(2, int(exp * tolerance_ratio)) if exp > 0 else 0
        diff = act - exp
        # 备份基线取在 dump 之前，备份过程中业务写入会让 dump 行数略多于基线；少行才是丢数据风险
        ok = abs(diff) <= tol
        tables.append({"table": tbl, "expected": exp, "actual": act, "diff": diff, "tolerance": tol, "ok": ok})

    # 关键表非空与 alembic_version 存在性（存在基线时校验）
    critical_ok = True
    critical_detail: dict[str, Any] = {}
    for ct in CRITICAL_TABLES:
        if ct in baseline:
            act = actual.get(ct)
            good = act is not None and act >= 1
            critical_detail[ct] = act
            if not good:
                critical_ok = False

    ok = (bool(tables) if baseline else True) and not missing and all(t["ok"] for t in tables) and critical_ok
    return {
        "ok": ok,
        "checkedTables": len(tables),
        "missingTables": missing,
        "mismatches": [t for t in tables if not t["ok"]][:30],
        "criticalTables": critical_detail,
        "criticalOk": critical_ok,
    }


def build_mysql_restore_cmd(
    url: Any,
    scratch_db: str,
    mysql_container: str = "",
    cnf_path: str = "",
) -> tuple[list[str], dict[str, str]]:
    """构造导入命令与环境变量；任何模式下密码都不进入命令行 argv。"""
    safe_ident(scratch_db)
    user = url.username or "root"
    if mysql_container:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", mysql_container):
            raise ValueError(f"非法容器名: {mysql_container!r}")
        if not cnf_path or not re.fullmatch(r"/tmp/bizsys_drill_[0-9a-f]+\.cnf", cnf_path):
            raise ValueError("容器模式需提供由 prepare_container_cnf 创建的临时 cnf 路径")
        cmd = [
            "docker",
            "exec",
            "-i",
            mysql_container,
            "mysql",
            # --defaults-extra-file 必须是 mysql 客户端的第一个参数
            f"--defaults-extra-file={cnf_path}",
            "--host=127.0.0.1",
            # docker exec 在 MySQL 容器内部连接，端口为容器内默认 3306（非宿主机映射端口 url.port）
            "--port=3306",
            f"--user={user}",
            "--default-character-set=utf8mb4",
            "--binary-mode",
            scratch_db,
        ]
        return cmd, {**os.environ}
    bin_path = shutil.which("mysql")
    if not bin_path:
        raise RuntimeError("未找到本机 mysql 客户端：请在 backend 容器内运行，或传 --mysql-container <mysql容器名>")
    cmd = [
        bin_path,
        f"--host={url.host or '127.0.0.1'}",
        f"--port={url.port or 3306}",
        f"--user={user}",
        "--default-character-set=utf8mb4",
        "--binary-mode",
        scratch_db,
    ]
    # 本机模式沿用 backup.py 的 MYSQL_PWD 环境变量约定（不进入进程命令行）
    return cmd, {**os.environ, "MYSQL_PWD": url.password or ""}


def prepare_container_cnf(container: str, password: str) -> tuple[str, Any]:
    """在容器内通过 stdin 写入 0600 临时 my.cnf（密码不进 argv），返回 (路径, 清理函数)。"""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", container):
        raise ValueError(f"非法容器名: {container!r}")
    cnf_path = f"/tmp/bizsys_drill_{secrets.token_hex(6)}.cnf"
    escaped = (password or "").replace("\\", "\\\\").replace('"', '\\"')
    content = ('[client]\npassword="' + escaped + '"\n').encode("utf-8")
    r = subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-c", f"umask 077 && cat > {cnf_path}"],
        input=content,
        capture_output=True,
        timeout=30,
    )
    if r.returncode != 0:
        raise RuntimeError(f"写入临时数据库凭据文件失败: {r.stderr.decode('utf-8', errors='replace')[:200]}")

    def cleanup() -> None:
        subprocess.run(
            ["docker", "exec", container, "rm", "-f", cnf_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )

    return cnf_path, cleanup


def _stream_sql_gz_to_mysql(sql_gz: Path, cmd: list[str], env: dict[str, str], timeout_sec: int = 900) -> None:
    """流式把 .sql.gz 喂给 mysql 进程 stdin；stderr 写临时文件避免管道写满死锁。"""
    with tempfile.TemporaryFile() as err_f:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f, env=env)
        timed_out = False
        try:
            deadline = time.monotonic() + timeout_sec
            with gzip.open(sql_gz, "rb") as gz:
                while True:
                    if time.monotonic() > deadline:
                        timed_out = True
                        proc.kill()
                        break
                    chunk = gz.read(256 * 1024)
                    if not chunk:
                        break
                    try:
                        assert proc.stdin is not None
                        proc.stdin.write(chunk)
                    except BrokenPipeError:
                        break
            if proc.stdin:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            rc = proc.wait(timeout=max(5, int(deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            rc = proc.wait()
        if timed_out:
            raise RuntimeError(f"恢复演练导入超时（>{timeout_sec}s），已终止")
        if rc != 0:
            err_f.seek(0)
            tail = err_f.read().decode("utf-8", errors="replace")[-600:]
            raise RuntimeError(f"mysql 导入失败 exit={rc}: {tail}")


def _table_counts(conn: pymysql.Connection, tables: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for tbl in tables:
            t = safe_ident(tbl)
            cur.execute(f"SELECT COUNT(*) FROM `{t}`")
            row = cur.fetchone()
            counts[tbl] = int(row[0]) if row else 0
    return counts


def run_restore_drill(
    name: str = "",
    configured_dir: str = "",
    mysql_container: str = "",
    tolerance_ratio: float = 0.001,
    keep_scratch: bool = False,
    timeout_sec: int = 900,
) -> dict[str, Any]:
    started = time.monotonic()
    if not name:
        items = list_backups(configured_dir)
        if not items:
            raise RuntimeError("备份目录下没有任何备份文件可演练")
        name = items[0]["name"]

    verify = verify_backup(name, configured_dir)
    if not verify.get("ok"):
        raise RuntimeError(f"备份 sha256 校验未通过，拒绝恢复演练: {verify.get('error') or verify.get('checks')}")

    sql_path = resolve_backup(name, configured_dir)
    url = make_url(settings.db_url)
    if url.drivername.startswith("sqlite"):
        raise RuntimeError("恢复演练当前仅支持 MySQL 数据源（SQLite 可直接复制文件恢复）")

    meta = json.loads(sql_path.with_name(sql_path.name + ".meta.json").read_text(encoding="utf-8"))
    baseline: dict[str, int] = meta.get("rowCounts") or {}

    scratch = scratch_db_name(url.database or "bizsys")
    assert scratch != url.database and "_drill_" in scratch

    def admin_conn(db_name: str | None = None):
        return pymysql.connect(
            host=url.host or "127.0.0.1",
            port=url.port or 3306,
            user=url.username or "root",
            password=url.password or "",
            database=db_name,
            charset="utf8mb4",
            connect_timeout=10,
            autocommit=True,
        )

    created = False
    dropped = False
    report: dict[str, Any] = {}
    try:
        conn = admin_conn(None)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE `{scratch}` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")
        finally:
            conn.close()
        created = True

        cnf_cleanup = None
        try:
            if mysql_container:
                cnf_path, cnf_cleanup = prepare_container_cnf(mysql_container, url.password or "")
            else:
                cnf_path = ""
            cmd, env = build_mysql_restore_cmd(url, scratch, mysql_container, cnf_path)
            logger.info("恢复演练开始：备份 %s -> 隔离库 %s", name, scratch)
            _stream_sql_gz_to_mysql(sql_path, cmd, env, timeout_sec)
        finally:
            if cnf_cleanup is not None:
                cnf_cleanup()

        sconn = admin_conn(scratch)
        try:
            with sconn.cursor() as cur:
                cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
                restored_tables = [r[0] for r in cur.fetchall()]
            target_tables = sorted(baseline.keys()) if baseline else restored_tables
            actual = _table_counts(sconn, target_tables)
        finally:
            sconn.close()

        cmp_res = compare_row_counts(baseline, actual, tolerance_ratio)
        ok = cmp_res["ok"]
        report = {
            "ok": ok,
            "backupName": name,
            "sourceDb": url.database,
            "scratchDb": scratch,
            "verifySha256Ok": True,
            "restoredTableCount": len(restored_tables),
            "rowCountCheck": cmp_res,
            "durationSec": round(time.monotonic() - started, 2),
        }
    finally:
        if created and not keep_scratch:
            try:
                conn = admin_conn(None)
                try:
                    with conn.cursor() as cur:
                        cur.execute(f"DROP DATABASE IF EXISTS `{scratch}`")
                finally:
                    conn.close()
                dropped = True
            except Exception:  # noqa: BLE001
                logger.error("演练临时库清理失败（需人工删除）: %s", scratch, exc_info=True)
        report["scratchDropped"] = dropped
        report["durationSec"] = round(time.monotonic() - started, 2)

    if not report.get("ok"):
        raise RuntimeError(f"恢复演练行数/关键表校验未通过: {json.dumps(report, ensure_ascii=False)}")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="把备份恢复到随机隔离库并校验行数基线，完成后自动清理")
    ap.add_argument("--name", default="", help="备份文件名（.sql.gz），留空取最新一份")
    ap.add_argument("--dir", default="", help="备份目录（默认读系统配置 backup.dir / BACKUP_ROOT_DIR）")
    ap.add_argument("--mysql-container", default=os.environ.get("MYSQL_CONTAINER", ""),
                    help="可选：宿主机无 mysql 客户端时指定 Docker 容器名，改用 docker exec -i 执行导入")
    ap.add_argument("--tolerance-ratio", type=float, default=0.001, help="行数允许偏差比例（默认千分之一）")
    ap.add_argument("--keep-scratch", action="store_true", help="演练后保留临时隔离库供人工检查（默认自动删除）")
    ap.add_argument("--timeout", type=int, default=900, help="导入超时秒数（默认 900）")
    args = ap.parse_args()
    report = run_restore_drill(
        name=args.name,
        configured_dir=args.dir,
        mysql_container=args.mysql_container,
        tolerance_ratio=args.tolerance_ratio,
        keep_scratch=args.keep_scratch,
        timeout_sec=args.timeout,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
