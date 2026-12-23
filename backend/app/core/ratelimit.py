"""轻量限流（Redis 计数 + 过期）—— **IP + 账号双维**，不引入任何新 pip 依赖。

背景：全仓此前零速率限制（`slowapi` / `Limiter` / `rate_limit` 零命中），可滥用点：

- `auth/router.py::captcha` 验证码无限生成 → Redis key 洪泛（每请求一个 5 分钟 key）；
- `auth/service.py::step_up` 密码重验**不计入 `_fail_guard`** → 持 15 分钟 access token
  即可无限次猜密码换 step-up token，进而读银行卡明文；
- `portal/router.py::register` / `login` 无验证码、无流控（门户登录仅按 username 计失败，
  攻击者换 IP 即可绕过）；门户注册可被脚本批量刷号；
- `knowledge/service.py::link_send_code` 冷却按 `link.token` 计 → 同一手机号可被
  **不同链接**反复触发短信（短信轰炸）。

设计要点：

- 计数键 ``rl:{scope}:{维度}:{sha256(标识)[:32]}``，`INCR` + 首次 `EXPIRE`（固定窗口）；
  标识先截断再哈希 —— 避免把超长 / 含冒号 / 含空白的攻击者输入直接拼进 Redis key；
- **IP 维与账号维同时计数**，任一超限即拒绝：单账号爆破（换 IP）与单 IP 扫号
  （换账号）都拦得住；
- **默认 fail-open，防爆破场景 fail-closed**：普通查询/下载限流在 Redis 抖动时放行保可用性；登录、MFA、
  验证码、step-up 等防爆破端点传 `fail_closed=True`，Redis 故障时拒绝请求（20015），不给在线爆破留窗口。
- 不提供装饰器魔法：既给纯函数（service 层直接调），也给 FastAPI 依赖工厂
  （`limit_by_ip`，用于免登录公开端点）。

错误码：``AUTH_RATE_LIMITED``（20015，HTTP 429）—— `app/core/response.py`，
前端镜像在 `frontend/src/api/types.ts::ERR`（已由 `scripts/check_error_code_mirror.py`
纳入 CI 比对）。此前复用 `AUTH_MFA_SEND_TOO_OFTEN`（20013）会让「MFA 发送过频」与
「通用限流」在审计与前端提示里无法区分。
"""

from __future__ import annotations

import hashlib

from fastapi import Request

from app.core import response as R
from app.core.exceptions import BizException
from app.core.redis import get_redis

#: 限流触发时使用的业务错误码（HTTP 429）
TOO_MANY_REQUESTS = R.AUTH_RATE_LIMITED

_KEY_PREFIX = "rl:"
_MAX_IDENT = 64
DEFAULT_MESSAGE = "请求过于频繁，请稍后再试"


def _key(scope: str, dim: str, ident: str) -> str:
    """限流计数键。标识哈希化，避免 key 注入 / 超长 key。"""
    raw = (ident or "").strip()[:_MAX_IDENT] or "-"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"{_KEY_PREFIX}{scope}:{dim}:{digest}"


def hit(
    scope: str, dim: str, ident: str, limit: int, window_sec: int, fail_closed: bool = False
) -> bool:
    """计数 +1；未超限返回 True。`limit <= 0` 或标识为空不限流。Redis 异常按 fail_closed 决定。"""
    if limit <= 0 or not (ident or "").strip():
        return True
    try:
        r = get_redis()
        key = _key(scope, dim, ident)
        n = int(r.incr(key))
        if n == 1:
            r.expire(key, max(1, int(window_sec)))
        return n <= limit
    except Exception:  # noqa: BLE001 — 防爆破场景 fail_closed，普通场景保可用
        return False if fail_closed else True


def reset(scope: str, dim: str, ident: str) -> None:
    """清空某维度的计数（登录成功后调用，避免正常用户被残留计数误伤）。"""
    if not (ident or "").strip():
        return
    try:
        get_redis().delete(_key(scope, dim, ident))
    except Exception:  # noqa: BLE001
        pass


def guard(
    scope: str,
    *,
    ip: str = "",
    account: str = "",
    limit_ip: int = 0,
    limit_account: int = 0,
    window_sec: int = 60,
    message: str = DEFAULT_MESSAGE,
    fail_closed: bool = False,
) -> None:
    """IP 维 + 账号维同时计数，任一超限抛 20015 / HTTP 429。

    两个维度**都计数**（不是「先查再决定」）：这样即使某一维度恰好未超限，
    另一维度的累计也不会被这次请求清零。
    """
    over_ip = bool(ip) and limit_ip > 0 and not hit(
        scope, "ip", ip, limit_ip, window_sec, fail_closed=fail_closed
    )
    over_acct = bool(account) and limit_account > 0 and not hit(
        scope, "acct", account, limit_account, window_sec, fail_closed=fail_closed
    )
    if over_ip or over_acct:
        raise BizException(TOO_MANY_REQUESTS, message, http_status=429)


def limit_by_ip(
    scope: str, limit: int, window_sec: int = 60, message: str = DEFAULT_MESSAGE, fail_closed: bool = False
):
    """FastAPI 依赖工厂：按**真实客户端 IP** 限流（用于免登录公开端点）。

    必须走 `client_ip(request)` 而不是 `request.client.host` —— 后者只是 TCP 对端
    （nginx / 网关容器内网 IP），按它限流等于全站共用一个桶。
    """
    from app.core.client_ip import client_ip

    def _dep(request: Request) -> None:
        guard(
            scope, ip=client_ip(request), limit_ip=limit, window_sec=window_sec,
            message=message, fail_closed=fail_closed,
        )

    return _dep


__all__ = [
    "DEFAULT_MESSAGE",
    "TOO_MANY_REQUESTS",
    "guard",
    "hit",
    "limit_by_ip",
    "reset",
]
