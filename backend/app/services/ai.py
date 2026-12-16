"""AI 统一网关：OpenAI 兼容 chat completions 封装 + 用量日志 + 功能开关 + 配额控制。

所有 AI 调用必须经 gateway_chat 进出：
- 配置读 sys_config（系统设置页"AI 设置"卡片维护连接；AI 中心"AI 设置"页维护功能开关/配额/脱敏/单价）：
  ai.enabled / ai.base_url / ai.api_key(AES-GCM) / ai.model / ai.timeout / ai.vision_model(空=复用 ai.model)
  ai.feature.{quote|contract_ocr|task_photo|report_summary|approval_assist|contract_risk|report_assist|nl_query|
  hr_prefill|oa_prefill|flow_route|flow_anomaly|tender_assist|sample_ocr|invoice_ocr|price_ref|assistant|
  daily_digest|knowledge}
  功能开关，缺省 1
  ai.quota.user_daily_calls / ai.quota.user_daily_tokens / ai.quota.global_daily_tokens  0=不限
  ai.masking.level  脱敏级别 off/standard/strict（缺省 standard，见 services/masking.py）
  ai.model_prices   模型单价 JSON {"<model>": {"input": x, "output": y}}（每千 token，无单价成本记 null）
- 出网 prompt 统一过脱敏层（messages 的文本片段，按实际生效级别掩码）；
- 每次调用落 ai_usage_log（success/error/fallback 三态，token 统计只计 success，
  记录实际脱敏级别；成功调用按当时单价估算成本）；
- 未配置/网络失败/结构不符抛 AiUnavailable（业务方走回退）；功能停用/配额超限抛
  AiFeatureDisabled/AiQuotaExceeded（BizException，回前端明确错误码 65002/65003）。
"""

import base64
import io
import ipaddress
import json
import logging
import socket
import time
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core import response as R
from app.core.crypto import decrypt_text
from app.core.exceptions import BizException
from app.modules.aicenter.models import AiUsageLog
from app.modules.settings.service import get_value
from app.services import masking as masking_svc

logger = logging.getLogger("bizsys.ai")

KEY_AI_ENABLED = "ai.enabled"
KEY_AI_BASE_URL = "ai.base_url"
KEY_AI_API_KEY = "ai.api_key"  # AES-GCM 加密落库
KEY_AI_MODEL = "ai.model"
KEY_AI_TIMEOUT = "ai.timeout"
KEY_AI_VISION_MODEL = "ai.vision_model"  # 多模态模型，空=复用 ai.model
KEY_FEATURE_PREFIX = "ai.feature."
KEY_QUOTA_USER_CALLS = "ai.quota.user_daily_calls"
KEY_QUOTA_USER_TOKENS = "ai.quota.user_daily_tokens"
KEY_QUOTA_GLOBAL_TOKENS = "ai.quota.global_daily_tokens"
KEY_MODEL_PRICES = "ai.model_prices"  # JSON {"<model>": {"input": x, "output": y}} 每千 token 单价
KEY_AI_BASE_URL_ALLOWLIST = "ai.base_url_allowlist"  # 逗号分隔的域名白名单（空 = 只允许公网地址）

DEFAULT_TIMEOUT = 30

# 全站 AI 功能清单（新功能接入时在此登记，并在前端 ai.json 配文案）
FEATURES = (
    "quote", "contract_ocr", "task_photo", "report_summary", "approval_assist", "contract_risk",
    "report_assist", "nl_query", "hr_prefill", "oa_prefill", "flow_route", "flow_anomaly", "tender_assist",
    "sample_ocr", "invoice_ocr", "price_ref", "assistant", "daily_digest", "knowledge",
)

USAGE_SUCCESS = "success"
USAGE_ERROR = "error"
USAGE_FALLBACK = "fallback"


class AiUnavailable(Exception):
    """AI 不可用：未配置 / 网络失败 / 非 2xx / 响应结构不符。消息仅供日志，不直接回前端。"""


class _AiServerError(AiUnavailable):
    """可重试的服务端错误（5xx/429）。"""


class AiFeatureDisabled(BizException):
    """功能被管理员停用（65002）。"""

    def __init__(self, feature: str):
        super().__init__(R.AI_FEATURE_DISABLED)
        self.feature = feature


class AiQuotaExceeded(BizException):
    """配额超限（65003）。"""

    def __init__(self, reason: str):
        super().__init__(R.AI_QUOTA_EXCEEDED)
        self.reason = reason


def ai_config(db: Session) -> dict:
    raw_timeout = get_value(db, KEY_AI_TIMEOUT)
    try:
        timeout = int(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    return {
        "enabled": get_value(db, KEY_AI_ENABLED) == "1",
        "base_url": get_value(db, KEY_AI_BASE_URL).strip(),
        "api_key": decrypt_text(get_value(db, KEY_AI_API_KEY)) if get_value(db, KEY_AI_API_KEY) else "",
        "model": get_value(db, KEY_AI_MODEL).strip(),
        "vision_model": get_value(db, KEY_AI_VISION_MODEL).strip(),
        "timeout": max(1, min(timeout, 300)),
    }


def ai_ready(db: Session) -> bool:
    cfg = ai_config(db)
    return cfg["enabled"] and bool(cfg["base_url"]) and bool(cfg["api_key"]) and bool(cfg["model"])


def feature_enabled(db: Session, feature: str) -> bool:
    """功能开关：缺省启用；总开关未开视为全部停用。"""
    if not ai_ready(db):
        return False
    return get_value(db, KEY_FEATURE_PREFIX + feature) != "0"


def _quota_int(db: Session, key: str) -> int:
    try:
        return max(0, int(get_value(db, key) or 0))
    except ValueError:
        return 0


def _today_usage(db: Session, user_id: int | None) -> tuple[int, int]:
    """今日（成功调用）次数与 token 合计；user_id=None 表示全局。SQL 聚合。

    **「今日」一律用 DB 侧 `CURDATE()`**（FB202612150011 排查时发现的真 bug）：
    `create_time` 由 MySQL `now()` 落库（服务器时区），此前拿 Python `date.today()`
    （应用服务器时区）去比 —— 应用与 DB 时区不一致时（如应用 UTC+8 / MySQL UTC 的
    本地 0–8 点窗口）当日用量永远数不到，**每日配额形同虚设**。两侧统一为 DB 时间。
    """
    stmt = select(
        func.count(AiUsageLog.id),
        func.coalesce(func.sum(AiUsageLog.prompt_tokens + AiUsageLog.completion_tokens), 0),
    ).where(
        AiUsageLog.deleted == 0,
        AiUsageLog.status == USAGE_SUCCESS,
        func.date(AiUsageLog.create_time) == func.curdate(),
    )
    if user_id is not None:
        stmt = stmt.where(AiUsageLog.user_id == user_id)
    calls, tokens = db.execute(stmt).one()
    return int(calls), int(tokens)


def check_quota(db: Session, user_id: int | None) -> None:
    """配额检查：超限抛 AiQuotaExceeded（0=不限）。token 口径=成功调用的 prompt+completion 合计。"""
    calls_limit = _quota_int(db, KEY_QUOTA_USER_CALLS)
    tokens_limit = _quota_int(db, KEY_QUOTA_USER_TOKENS)
    global_limit = _quota_int(db, KEY_QUOTA_GLOBAL_TOKENS)
    if not (calls_limit or tokens_limit or global_limit):
        return
    if calls_limit or tokens_limit:
        calls, tokens = _today_usage(db, user_id)
        if calls_limit and calls >= calls_limit:
            raise AiQuotaExceeded("user_daily_calls")
        if tokens_limit and tokens >= tokens_limit:
            raise AiQuotaExceeded("user_daily_tokens")
    if global_limit:
        _, g_tokens = _today_usage(db, None)
        if g_tokens >= global_limit:
            raise AiQuotaExceeded("global_daily_tokens")


def model_price(db: Session, model: str) -> tuple[float, float] | None:
    """模型单价（input, output，每千 token）。未配置/解析失败返回 None（成本记 null）。"""
    raw = get_value(db, KEY_MODEL_PRICES)
    if not raw or not model:
        return None
    try:
        prices = json.loads(raw)
        entry = prices.get(model)
        if not isinstance(entry, dict):
            return None
        return float(entry["input"]), float(entry["output"])
    except (ValueError, TypeError, KeyError):
        return None


def log_usage(
    db: Session,
    *,
    feature: str,
    status: str,
    user=None,
    model: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    duration_ms: int = 0,
    error: str = "",
    biz_type: str = "",
    biz_id: int | None = None,
    prompt_version: str = "",
    masking: str = "",
    cost: float | None = None,
) -> None:
    """落一行用量日志。

    **P2 统一口径**：旧实现是「同事务 `db.add` + `db.flush`」—— 业务一旦回滚
    （比如报价单保存失败），这条 AI 用量记录**跟着一起丢**，AI 中心的用量统计就少一条；
    而网关 `gateway_chat` 走的是 `_write_log`（独立 session，不随业务回滚）。
    两套口径并存 = **AI 用量审计不可信**（同一个功能，有的调用记得到、有的记不到）。

    现在统一走 `_write_log`。`db` 参数保留仅为兼容既有调用点（不再使用）。
    """
    _write_log(
        user_id=user.id if user else None,
        user_name=(user.name or user.username) if user else "",
        feature=feature,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        duration_ms=duration_ms,
        status=status,
        error=error[:500],
        biz_type=biz_type,
        biz_id=biz_id,
        prompt_version=prompt_version,
        masking=masking,
        cost=cost,
        create_by=user.id if user else None,
    )


def _row_kw(*, feature: str, user, biz_type: str, biz_id: int | None, prompt_version: str, masking: str) -> dict:
    return {
        "user_id": user.id if user else None,
        "user_name": (user.name or user.username) if user else "",
        "feature": feature,
        "biz_type": biz_type,
        "biz_id": biz_id,
        "prompt_version": prompt_version,
        "masking": masking,
        "create_by": user.id if user else None,
    }


def _write_log(**kw) -> None:
    """网关日志走独立会话提交：业务方回退/报错回滚后用量记录仍保留（审计口径）。"""
    from app.core.db import SessionLocal

    s = SessionLocal()
    try:
        s.add(AiUsageLog(**kw))
        s.commit()
    except Exception:
        logger.exception("ai_usage_log 写入失败")
        s.rollback()
    finally:
        s.close()


# ---------------- base_url 出网白名单（防管理员级 SSRF） ----------------


def base_url_allowlist(db: Session) -> list[str]:
    """`ai.base_url_allowlist`（逗号分隔域名）。空 = 未显式配置白名单。"""
    raw = (get_value(db, KEY_AI_BASE_URL_ALLOWLIST) or "").strip()
    return [h.strip().lower().strip(".") for h in raw.split(",") if h.strip()]


def _host_in_allowlist(host: str, allowlist: list[str]) -> bool:
    h = host.lower().rstrip(".")
    return any(h == a or h.endswith("." + a) for a in allowlist if a)


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    """私网 / 回环 / 链路本地（含 169.254.169.254 云元数据）/ 多播 / 保留 / 未指定。"""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def assert_base_url_allowed(base_url: str, allowlist: list[str] | None = None) -> None:
    """校验 AI 网关 `base_url` 是否允许出网；不允许抛 `AiUnavailable`。

    **威胁模型（P1-16）**：`ai.base_url` 由管理员在系统设置里配，配完直接 httpx 出网，
    且**响应内容会回显给调用方** —— 一个被拿下的管理员账号（或一次 CSRF / 越权改配置）
    就能把 `base_url` 指到 `http://169.254.169.254/latest/meta-data/`、
    `http://127.0.0.1:6379/`、内网管控台等，把 AI 网关变成通用 SSRF 探测代理。

    规则：
    - 协议只允许 `http` / `https`（挡 `file://` / `gopher://` / `ftp://`）；
    - 配了 `ai.base_url_allowlist` → 主机必须命中白名单（子域名后缀匹配）；
      白名单是管理员的**显式意图**（内网自建推理网关是合法场景），命中即放行，
      不再做私网判定；
    - 未配白名单 → 解析 DNS，**所有**解析结果都必须是公网地址；任一落在
      私网 / 回环 / 链路本地 / 多播 / 保留段即拒绝（DNS 指向多个地址时全查，
      避免「一条公网一条内网」的绕过）。

    注意：DNS 解析与实际连接之间仍有 TOCTOU 窗口（DNS rebinding）。彻底闭合需要
    自定义 transport 锁定已解析 IP —— 超出本批次范围；当前做法已把「静态配置指向
    内网/元数据」这一主路径完全堵死。
    """
    parsed = urlparse(base_url or "")
    if parsed.scheme not in ("http", "https"):
        raise AiUnavailable("AI base_url 协议不被允许（仅 http/https）")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise AiUnavailable("AI base_url 缺少主机名")
    allow = [a for a in (allowlist or []) if a]
    if allow:
        if not _host_in_allowlist(host, allow):
            raise AiUnavailable("AI base_url 主机不在白名单内")
        return
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise AiUnavailable("AI base_url 主机无法解析") from exc
    if not infos:
        raise AiUnavailable("AI base_url 主机无法解析")
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            raise AiUnavailable("AI base_url 解析结果非法") from None
        if _is_blocked_ip(ip):
            raise AiUnavailable("AI base_url 指向私网/回环/元数据地址，已拒绝")


@retry(
    stop=stop_after_attempt(3),  # 首次 + 重试 2 次
    wait=wait_exponential(multiplier=1, min=1, max=4),
    retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException, _AiServerError)),
    reraise=True,
)
def _post_chat(url: str, api_key: str, payload: dict, timeout: int, allowlist: list[str] | None = None) -> dict:
    # 出网前最后一道闸门（紧贴 socket connect，尽量压缩 DNS rebinding 的 TOCTOU 窗口）
    assert_base_url_allowed(url, allowlist)
    # 环回地址绕过系统代理（httpx trust_env 在 Windows 会读注册表代理，本地/内网网关会卡死）
    host = (urlparse(url).hostname or "").lower()
    trust_env = host not in ("127.0.0.1", "localhost", "::1")
    with httpx.Client(trust_env=trust_env) as client:
        resp = client.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
    if resp.status_code == 429 or resp.status_code >= 500:
        raise _AiServerError(f"AI 端点 {resp.status_code}")
    if resp.status_code >= 400:
        raise AiUnavailable(f"AI 端点 {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise AiUnavailable("AI 响应不是合法 JSON") from exc


def _image_part(data: bytes, mime: str) -> dict:
    b64 = base64.b64encode(data).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def gateway_chat(
    db: Session,
    *,
    feature: str,
    messages: list[dict],
    user=None,
    biz_type: str = "",
    biz_id: int | None = None,
    prompt_version: str = "",
    max_tokens: int = 2000,
    json_mode: bool = True,
    images: list[tuple[bytes, str]] | None = None,
) -> str:
    """统一 AI 网关入口。images=[(bytes, mime)] 走多模态（vision_model，空则复用 model）。

    返回 content 文本。未配置/失败抛 AiUnavailable；功能停用/配额超限抛
    AiFeatureDisabled/AiQuotaExceeded（均已落用量日志）。
    """
    cfg = ai_config(db)
    model = cfg["model"]
    masking = masking_svc.effective_level(db, feature)
    log_kw = _row_kw(
        feature=feature, user=user, biz_type=biz_type, biz_id=biz_id,
        prompt_version=prompt_version, masking=masking,
    )
    if not (cfg["enabled"] and cfg["base_url"] and cfg["api_key"] and cfg["model"]):
        _write_log(status=USAGE_FALLBACK, error="ai_not_configured", **log_kw)
        raise AiUnavailable("AI 未启用或未配置")
    if get_value(db, KEY_FEATURE_PREFIX + feature) == "0":
        _write_log(status=USAGE_FALLBACK, error="feature_disabled", model=model, **log_kw)
        raise AiFeatureDisabled(feature)
    try:
        check_quota(db, user.id if user else None)
    except AiQuotaExceeded as exc:
        _write_log(status=USAGE_FALLBACK, error=f"quota_exceeded:{exc.reason}", model=model, **log_kw)
        raise

    url = f"{cfg['base_url'].rstrip('/')}/chat/completions"
    allowlist = base_url_allowlist(db)
    if images:
        model = cfg["vision_model"] or cfg["model"]
        # 多模态：最后一条 user 消息改造为 text+image parts
        msgs = [dict(m) for m in messages]
        last = msgs[-1]
        parts = [{"type": "text", "text": str(last.get("content") or "")}]
        parts.extend(_image_part(data, mime) for data, mime in images)
        last["content"] = parts
    else:
        msgs = messages
    # 出网前统一脱敏（仅作用于发给 AI 的文本，不改库内数据）
    msgs = masking_svc.mask_messages(msgs, masking, db)
    payload: dict = {"model": model, "messages": msgs, "temperature": 0.3, "max_tokens": max_tokens}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    t0 = time.monotonic()
    try:
        data = _post_chat(url, cfg["api_key"], payload, cfg["timeout"], allowlist)
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise AiUnavailable("AI 响应内容为空")
    except AiUnavailable as exc:
        _write_log(status=USAGE_ERROR, model=model, duration_ms=int((time.monotonic() - t0) * 1000),
                   error=str(exc), **log_kw)
        raise
    except httpx.HTTPError as exc:
        _write_log(status=USAGE_ERROR, model=model, duration_ms=int((time.monotonic() - t0) * 1000),
                   error=f"network:{type(exc).__name__}", **log_kw)
        raise AiUnavailable(f"AI 调用网络失败：{type(exc).__name__}") from exc

    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    price = model_price(db, model)
    cost = round((prompt_tokens * price[0] + completion_tokens * price[1]) / 1000, 6) if price else None
    _write_log(
        status=USAGE_SUCCESS,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        duration_ms=int((time.monotonic() - t0) * 1000),
        cost=cost,
        **log_kw,
    )
    return content


# ---------------- 文件文本提取（合同识别/报告摘要共用） ----------------

TEXT_EXTS = {"pdf", "docx", "txt"}
IMAGE_EXTS = {"jpg", "jpeg", "png"}
MAX_EXTRACT_CHARS = 8000


def extract_text(filename: str, data: bytes) -> str:
    """pdf/docx/txt → 纯文本（截断 MAX_EXTRACT_CHARS）。不支持/提取为空抛 BizException(AI_PARSE_FAILED)。"""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    try:
        if ext == "pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:30])
        elif ext == "docx":
            import docx

            doc = docx.Document(io.BytesIO(data))
            text = "\n".join(p.text for p in doc.paragraphs)
        elif ext == "txt":
            text = data.decode("utf-8", errors="ignore")
        else:
            raise BizException(R.AI_PARSE_FAILED, f"不支持从 {ext or '无扩展名'} 文件提取文本（限 pdf/docx/txt）")
    except BizException:
        raise
    except Exception as exc:
        raise BizException(R.AI_PARSE_FAILED, f"文件解析失败：{type(exc).__name__}") from exc
    text = text.strip()
    if not text:
        raise BizException(R.AI_PARSE_FAILED, "未能从文件中提取到文本（扫描件请改用图片上传走视觉识别）")
    return text[:MAX_EXTRACT_CHARS]
