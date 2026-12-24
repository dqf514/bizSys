"""一次性改数/造数脚本执行守卫（scripts/oneoff 专用）。

防止以下三类误操作：
1. 不带确认在非交互环境直接执行（CI、crontab、脚本嵌套调用）——直接拒绝退出；
2. 默认连到疑似生产库名或非本机/非容器服务主机 —— 未显式设 BIZSYS_ONEOFF_ALLOW_REMOTE=1 直接拒绝；
3. `--yes-oneoff` 透传给子脚本自身的 argparse 导致 unrecognized arguments —— 本守卫负责从 sys.argv 摘除。

只读 dry-run 脚本（fix_mojibake / repair_2026_12_audit 等）只在 --apply 时调用本守卫，干跑不拦截。
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

PROD_DB_NAMES = {"bizsys_prod", "bizsys_production", "bizsysprd", "production", "prod"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "db", "mysql", "bizsys-mysql"}
ALLOW_FLAG = "--yes-oneoff"
CONFIRM_ENV = "BIZSYS_ONEOFF_CONFIRM"
ALLOW_REMOTE_ENV = "BIZSYS_ONEOFF_ALLOW_REMOTE"


@dataclass(frozen=True)
class GuardDecision:
    status: str  # 'ok' | 'confirm' | 'refuse'
    argv: list[str]
    reason: str = ""


def evaluate_oneoff(
    argv: list[str],
    environ: Mapping[str, str],
    target: str,
) -> GuardDecision:
    cleaned = [a for a in argv if a != ALLOW_FLAG]
    has_flag = ALLOW_FLAG in argv
    confirmed = has_flag or environ.get(CONFIRM_ENV, "") == "1"

    parsed = urlparse(target)
    host = (parsed.hostname or "").lower()
    db_name = (parsed.path or "").lstrip("/").split("?")[0].lower()
    allow_remote = environ.get(ALLOW_REMOTE_ENV, "") == "1"

    if db_name in PROD_DB_NAMES and not allow_remote:
        return GuardDecision(
            "refuse",
            cleaned,
            f"拒绝执行：目标库名 '{db_name}' 疑似生产库（如确属测试库请先核实连接串并显式设 {ALLOW_REMOTE_ENV}=1）",
        )
    if host and host not in LOCAL_HOSTS and not allow_remote:
        return GuardDecision(
            "refuse",
            cleaned,
            f"拒绝执行：目标主机 '{host}' 非本机/容器内部地址，确认需写远程环境请设 {ALLOW_REMOTE_ENV}=1",
        )
    if not confirmed:
        return GuardDecision(
            "confirm",
            cleaned,
            f"一次性脚本 {label_hint(argv)} 将修改数据。非交互执行请追加 {ALLOW_FLAG} 或设 {CONFIRM_ENV}=1",
        )
    return GuardDecision("ok", cleaned)


def label_hint(argv: list[str]) -> str:
    return argv[0].split("/")[-1].split("\\")[-1] if argv else "oneoff"


def _resolve_db_url() -> str:
    from app.core.config import settings

    return settings.db_url


def enforce_oneoff_guard(kind: str, label: str, target: str | None = None) -> None:
    url = target or (_resolve_db_url() if kind == "db" else "http://127.0.0.1:8000")
    decision = evaluate_oneoff(sys.argv, os.environ, url)
    sys.argv[:] = decision.argv
    if decision.status == "ok":
        return
    if decision.status == "refuse":
        raise SystemExit(f"[oneoff-guard] {decision.reason}")
    # confirm 状态：仅交互式终端允许当场输入 YES 放行；管道/CI/后台一律拒绝
    if not sys.stdin.isatty():
        raise SystemExit(f"[oneoff-guard] {label}: {decision.reason}")
    answer = input(f"[oneoff-guard] 目标 {url}，输入 YES 确认执行 {label}: ")
    if answer.strip() != "YES":
        raise SystemExit("[oneoff-guard] 未确认，已取消，未做任何修改。")
