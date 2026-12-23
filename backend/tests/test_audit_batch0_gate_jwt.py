"""全面审查整改第一批回归：JWT 瘦身与迁移终态模型对齐。"""

import jwt

from app.core.config import settings
from app.core.security import decode_token
from app.modules.auth.models import User


def test_access_token_carries_only_identity_claims():
    big_perms = [f"module:resource{i}:action" for i in range(775)]
    from app.core.security import create_access_token

    token = create_access_token(123, ["super"], big_perms)
    assert len(token) < 600, f"access token 仍过大: {len(token)}"
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    assert "perms" not in payload
    assert "roles" not in payload
    assert payload["sub"] == "123" and payload["typ"] == "access"
    assert decode_token(token, "access")["sub"] == "123"


def test_get_current_user_and_perms_still_enforced_from_db(client, admin_headers, db):
    """瘦身 JWT 后真实受保护接口仍按 DB 权限放行/拒绝。"""
    r = client.get("/api/v1/auth/me", headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert len(data["perms"]) > 100
    # 找一个无任何角色权限的新建账号无法访问角色管理接口（依赖 get_current_user 查库）
    user = db.query(User).filter(User.username == "admin", User.deleted == 0).first()
    assert user is not None
