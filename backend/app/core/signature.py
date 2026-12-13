"""电子签名 —— HMAC-SHA256 密码学绑定。

合规原则 2.4：「签名需绑定账号、证书或多因子认证，签名后记录锁定；
禁止代签、批量自动签、图片印章。」

设计要点：
- 密钥由 `app/core/crypto.py::derive_key("evidence-signature")` 派生（SHA-256 + 域分隔前缀），
  **根密钥为 `EVIDENCE_SIGN_KEY`**（未配置时回落 `jwt_secret`，与加固前逐字节一致）；
  与配置加密 / 审计链 / PII 各自独立根密钥，避免一处泄露全线失守；
- 签名覆盖**固定字段序**的规范化串，字段缺失一律按空串处理（None 与 "" 不混淆），
  保证验签方按同一顺序重算即可；
- 比较用 `hmac.compare_digest`，避免时序侧信道；
- 验签接受 v1（jwt_secret 派生）与 v2（独立根密钥）两个候选，实现平滑轮换。
"""

import hashlib
import hmac
import os
from collections.abc import Iterable

from app.core.crypto import V1, derive_key, derive_key_candidates, key_version_of

ALG = "HMAC-SHA256"
_DOMAIN = "evidence-signature"


def _key_version() -> str:
    """当前写入用的密钥版本（配置了 EVIDENCE_SIGN_KEY 即 v2，否则 v1）。"""
    return key_version_of(_DOMAIN)


# 密钥版本：轮换根密钥后历史签名无法用新密钥复算，靠版本号标记
# （见 docs/compliance-baseline.md）。模块级常量保留给读取方做默认值，
# 实际版本以 `key_version()` 为准。
KEY_VERSION = _key_version()

# 访客 NDA 签名绑定字段（顺序即规范化顺序，不可随意调整）
NDA_FIELDS: tuple[str, ...] = (
    "biz_type",
    "nda_no",
    "visitor_name",
    "visitor_company",
    "id_no",
    "title",
    "signed_at",
    "signed_by_id",
    "signed_by_name",
    "signed_ip",
    "signature_sha256",
)

# 报告用章签名绑定字段
REPORT_SEAL_FIELDS: tuple[str, ...] = (
    "biz_type",
    "report_no",
    "task_item_id",
    "content_hash",
    "sealed_by_id",
    "sealed_by_name",
    "sealed_at",
)


def key_version() -> str:
    """当前签名用的密钥版本（落库到 sign_version 列）。"""
    return _key_version()


def _keys() -> list[bytes]:
    """签名/验签候选密钥：当前根密钥优先，历史 jwt_secret 派生兜底。"""
    return derive_key_candidates(_DOMAIN)


def canonical(payload: dict[str, object], fields: Iterable[str]) -> str:
    """固定字段序的规范化串；末尾补换行避免拼接歧义。"""
    parts = [f"{name}={'' if payload.get(name) is None else payload.get(name)}" for name in fields]
    return "\n".join(parts) + "\n"


def sign(payload: dict[str, object], fields: Iterable[str]) -> str:
    msg = canonical(payload, fields).encode("utf-8")
    return hmac.new(_keys()[0], msg, hashlib.sha256).hexdigest()


def verify(payload: dict[str, object], fields: Iterable[str], signature: str | None) -> bool:
    """验签：任一候选密钥匹配即通过（支持根密钥轮换）。"""
    if not signature:
        return False
    msg = canonical(payload, fields).encode("utf-8")
    for key in _keys():
        if hmac.compare_digest(hmac.new(key, msg, hashlib.sha256).hexdigest(), signature):
            return True
    return False


def verify_with_version(
    payload: dict[str, object], fields: Iterable[str], signature: str | None, version: str | None
) -> bool:
    """按落库的 sign_version 指定密钥验签；版本未知时退回全候选。

    用于「已经用新密钥签过、但库里还留着旧版本号」以及反之的过渡期。
    """
    if not signature:
        return False
    if version in (None, ""):
        return verify(payload, fields, signature)
    msg = canonical(payload, fields).encode("utf-8")
    key = derive_key(_DOMAIN, V1 if version == V1 else None)
    return hmac.compare_digest(hmac.new(key, msg, hashlib.sha256).hexdigest(), signature)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | None) -> str:
    """文件内容 sha256；文件不存在返回空串。"""
    if not path or not os.path.isfile(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()
