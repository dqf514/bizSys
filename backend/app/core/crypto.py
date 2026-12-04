"""配置敏感值对称加密（AES-GCM）。

密文格式 ``enc:<base64url(nonce + ciphertext)>``，非 enc: 前缀的值按明文兼容返回。

## 根密钥分离（B9 加固）

历史上所有用途的密钥都由 `settings.jwt_secret` 一处派生（SHA-256 + 域分隔前缀）。
域分隔能防止**跨用途复用同一密钥**，但挡不住**根密钥单点泄露**：`jwt_secret` 一旦
落到攻击者手里（.env、备份包、镜像层、任意文件读取），域分隔形同虚设 —— 攻击者可以
伪造超管 JWT、解密全部身份证号、伪造 NDA/报告签章、重算整条审计链并重签锚点。

因此这里把「域」升级为「域 + 独立根密钥」：

| domain 前缀 / 值 | 根密钥环境变量 | 用途 |
| --- | --- | --- |
| `config-secret` | `CONFIG_SECRET_KEY` | `sys_config` 密钥加密 |
| `audit-chain` | `AUDIT_CHAIN_KEY` | 审计哈希链 HMAC、锚点签名 |
| `evidence-signature` | `EVIDENCE_SIGN_KEY` | NDA / 报告签章 HMAC |
| `hr-*` / `user-*` / 其余 | `PII_KEY` | 身份证号、银行卡号等个人信息 |

**留空即回落 `jwt_secret`**，派生结果与加固前逐字节一致 —— 存量密文、签名、审计链
无需迁移即可继续验证。配置了独立根密钥的用途，`key_version` 升到 `v2`；
解密/验签侧同时接受 v1（jwt_secret 派生）与 v2（独立根密钥），实现平滑轮换。
"""

import base64
import hashlib
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_PREFIX = "enc:"

# 明确指定根密钥来源的域
_ROOT_KEY_FIELDS: dict[str, str] = {
    "config-secret": "config_secret_key",
    "audit-chain": "audit_chain_key",
    "audit-anchor": "audit_chain_key",  # 锚点签名与链 HMAC 同属审计证据链，共用根密钥
    "evidence-signature": "evidence_sign_key",
}
# 其余域按前缀归入 PII（身份证号 / 银行卡号 / 未来新增的个人信息域）
_PII_PREFIXES = ("hr-", "user-", "crm-", "vis-", "portal-")

V1 = "v1"  # jwt_secret 派生（历史）
V2 = "v2"  # 独立根密钥派生


def _dedicated_root(domain: str) -> str:
    """该 domain 是否配置了独立根密钥；返回根密钥明文（未配置返回空串）。"""
    field = _ROOT_KEY_FIELDS.get(domain)
    if field is None and domain.startswith(_PII_PREFIXES):
        field = "pii_key"
    if field is None:
        return ""
    return (getattr(settings, field, "") or "").strip()


def key_version_of(domain: str) -> str:
    """该 domain 当前写入用的密钥版本。"""
    return V2 if _dedicated_root(domain) else V1


@lru_cache(maxsize=64)
def _derive(domain: str, root: str) -> bytes:
    return hashlib.sha256(f"bizsys:{domain}:{root}".encode()).digest()


def derive_key(domain: str, version: str | None = None) -> bytes:
    """派生带域分隔的子密钥。

    `version=None` 用当前配置的根密钥（写入侧）；显式传 `v1` 则强制用 jwt_secret
    （校验历史数据）。域分隔始终保留 —— 独立根密钥只是把「同源不同域」升级为
    「不同源不同域」，不替代域分隔。
    """
    if version == V1:
        root = settings.jwt_secret
    else:
        root = _dedicated_root(domain) or settings.jwt_secret
    return _derive(domain, root)


def derive_key_candidates(domain: str) -> list[bytes]:
    """校验侧候选密钥：当前配置优先，历史 jwt_secret 派生兜底。

    只在「已配置独立根密钥」时才有两个候选；未配置时两者相同，去重后返回一个。
    """
    keys = [derive_key(domain)]
    legacy = derive_key(domain, V1)
    if legacy not in keys:
        keys.append(legacy)
    return keys


def _key() -> bytes:
    return derive_key("config-secret")


def encrypt_text_domain(domain: str, plain: str) -> str:
    """按 domain 派生子密钥做 AES-GCM 加密（B10-1 员工证件号等敏感个人信息）。

    与 `encrypt_text` 的区别只在 domain：**必须用不同 domain**，否则同一密钥
    会跨用途复用（配置密文 / 员工证件号 / 电子签名 / 审计链）。
    """
    nonce = os.urandom(12)
    ct = AESGCM(derive_key(domain)).encrypt(nonce, plain.encode("utf-8"), None)
    return _PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_text_domain(domain: str, value: str) -> str:
    """`encrypt_text_domain` 的逆运算；非 `enc:` 前缀的值按明文兼容返回。

    轮换友好：先用当前根密钥试，失败再用 jwt_secret 派生的历史密钥试，
    这样配置 `PII_KEY` 之后存量密文（v1）仍然可解，无需一次性重加密全表。
    """
    if not value.startswith(_PREFIX):
        return value
    raw = base64.urlsafe_b64decode(value[len(_PREFIX) :])
    nonce, ct = raw[:12], raw[12:]
    last: Exception | None = None
    for key in derive_key_candidates(domain):
        try:
            return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
        except InvalidTag as exc:  # 密钥不对：换下一个候选
            last = exc
    raise last if last is not None else ValueError("解密失败")


def encrypt_text(plain: str) -> str:
    return encrypt_text_domain("config-secret", plain)


def decrypt_text(value: str) -> str:
    return decrypt_text_domain("config-secret", value)
