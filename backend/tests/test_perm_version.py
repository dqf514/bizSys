"""perm_version 权限版本号：多 worker 缓存不清、长 TTL 下撤销仍即时生效（跨会话模拟另一 worker）。"""

import uuid

from conftest import post_login
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import deps
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.admin import service as admin_svc
from app.modules.admin.models import Menu, Role, RoleMenu, UserRole
from app.modules.auth.models import User


def _seed_user_with_menu(db: Session) -> tuple[int, int, int]:
    menu = db.scalar(select(Menu).where(Menu.permission == "crm:customer:list", Menu.deleted == 0).limit(1))
    assert menu is not None, "seed must contain crm:customer:list menu"
    suffix = uuid.uuid4().hex[:8]
    role = Role(code=f"pv_role_{suffix}", name="PV测试角色", status="enabled", data_scope="all", deleted=0)
    db.add(role)
    db.flush()
    db.add(RoleMenu(role_id=role.id, menu_id=menu.id))
    user = User(
        username=f"pv_user_{suffix}",
        password_hash=hash_password("Test@123456"),
        name="PV测试用户",
        status="enabled",
        deleted=0,
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    db.commit()
    return int(user.id), int(role.id), int(menu.id)


def _cleanup(uids: list[int], rids: list[int]) -> None:
    s = SessionLocal()
    try:
        for rid in rids:
            s.execute(delete(RoleMenu).where(RoleMenu.role_id == rid))
            s.execute(delete(UserRole).where(UserRole.role_id == rid))
            s.execute(delete(Role).where(Role.id == rid))
        for uid in uids:
            s.execute(delete(UserRole).where(UserRole.user_id == uid))
            s.execute(delete(User).where(User.id == uid))
        s.commit()
    finally:
        s.rollback()
        s.close()


def test_cross_worker_cache_survives_and_version_bump_invalidates_immediately(monkeypatch):
    monkeypatch.setattr(deps, "_PERM_CACHE_TTL", 3600.0)
    s1 = SessionLocal()
    uid = 0
    rid = 0
    try:
        uid, rid, _ = _seed_user_with_menu(s1)
        u1 = s1.get(User, uid)
        ver0 = int(u1.perm_version)
        perms0 = deps.user_perms(u1, s1)
        assert "crm:customer:list" in perms0
        # worker A 进程内缓存里已有 (uid, ver0) 条目（_PERM_CACHE_TTL=3600 不会轻易过期）
        assert any(k == (uid, ver0) for k in deps._perm_cache)
    finally:
        s1.close()

    try:
        # worker B 改库：只写库 + 清 worker B 自己的缓存；模拟 worker A 缓存仍在（不调用 invalidate）
        orig_invalidate = deps.invalidate_perm_cache
        monkeypatch.setattr(deps, "invalidate_perm_cache", lambda user_id=None: None)
        s2 = SessionLocal()
        try:
            admin_svc.set_role_menus(s2, rid, [])
            s2.commit()
        finally:
            s2.close()
        monkeypatch.setattr(deps, "invalidate_perm_cache", orig_invalidate)

        # worker A 下一请求：旧 (uid, ver0) 本地缓存条目仍在，但因 user.perm_version 已递增而不再命中
        s3 = SessionLocal()
        try:
            u3 = s3.get(User, uid)
            assert int(u3.perm_version) > ver0
            perms_after = deps.user_perms(u3, s3)
            assert "crm:customer:list" not in perms_after
            assert deps.user_roles(u3, s3) is not None
        finally:
            s3.close()
    finally:
        _cleanup([uid] if uid else [], [rid] if rid else [])


def test_http_role_menu_revoke_blocks_next_request_without_waiting_ttl(client, admin_headers):
    s = SessionLocal()
    uid = 0
    rid = 0
    try:
        uid, rid, _ = _seed_user_with_menu(s)
        username = s.get(User, uid).username
    finally:
        s.close()

    try:
        token_resp = post_login(client, username, "Test@123456").json()
        assert token_resp["code"] == 0, token_resp
        u_headers = {"Authorization": f"Bearer {token_resp['data']['access_token']}"}

        ok = client.get("/api/v1/crm/customers", headers=u_headers)
        assert ok.json()["code"] == 0, ok.json()

        # 管理员清空该角色菜单（含权限点）
        put = client.put(f"/api/v1/admin/roles/{rid}/menus", json={"menuIds": []}, headers=admin_headers)
        assert put.json()["code"] == 0, put.json()

        denied = client.get("/api/v1/crm/customers", headers=u_headers)
        assert denied.status_code == 403 and denied.json()["code"] == 20002, denied.text
    finally:
        _cleanup([uid] if uid else [], [rid] if rid else [])
