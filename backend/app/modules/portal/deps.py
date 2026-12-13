"""门户依赖：当前合作方账号（与内部 get_current_user 完全隔离）。"""

import jwt as pyjwt
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import get_db
from app.core.exceptions import BizException
from app.core.redis import get_redis
from app.core.security import decode_portal_token
from app.modules.portal.models import PartnerUser


def get_current_partner(
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
) -> PartnerUser:
    if not authorization:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    try:
        payload = decode_portal_token(token)
    except pyjwt.ExpiredSignatureError:
        raise BizException(R.AUTH_UNAUTHORIZED, "登录已过期", http_status=401) from None
    except pyjwt.InvalidTokenError:
        # 内部 access token（无 aud）在这里也会校验失败 —— 双向隔离
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    if get_redis().get(f"portal_access:{payload.get('jti', '')}"):
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None

    partner = db.get(PartnerUser, int(payload["sub"]))
    if not partner or partner.deleted or partner.status != "enabled":
        raise BizException(R.AUTH_UNAUTHORIZED, http_status=401) from None
    return partner


def require_partner_scope(scope: str, *, code: int = R.PORTAL_SCOPE_DENIED):
    """门户权限范围守卫（**依赖工厂**，模型中心 0.38.0）。

    `partner_user.perm_scope` 是逗号分隔的范围清单（`tender` / `entrust` / `staff` / `visit` /
    `project`）。本工厂把它变成路由上的依赖：范围不匹配直接抛 `code`（默认 `96008`；
    项目进度用 `96009`，让「没开通项目进度」在日志里与其它范围可区分）。

    刻意**不 import `selfservice`**：依赖模块保持零业务依赖，避免 `deps → selfservice → task`
    的导入链在门户鉴权路径上摊开（范围判定就一行，不值得为它引一整个业务模块）。
    """

    def _dep(partner: PartnerUser = Depends(get_current_partner)) -> PartnerUser:
        if scope not in (partner.perm_scope or "").split(","):
            raise BizException(code, f"当前账号未开通「{scope}」权限范围")
        return partner

    return _dep


def get_optional_partner(
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
) -> PartnerUser | None:
    """公开页面（公告列表/详情）可选登录：无/无效 token 一律按匿名处理，不抛 401。"""
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        payload = decode_portal_token(token)
    except (pyjwt.ExpiredSignatureError, pyjwt.InvalidTokenError):
        return None
    if get_redis().get(f"portal_access:{payload.get('jti', '')}"):
        return None
    partner = db.get(PartnerUser, int(payload["sub"]))
    if not partner or partner.deleted or partner.status != "enabled":
        return None
    return partner
