"""选人下拉端点（/admin/users/options）的范围过滤 / 已选回显 / 相关性排序。

0.89.0：选人下拉全面改为「远程搜索 + 可按角色/部门限定范围」——
旧实现只按 id 排前 N 个，打开下拉会列出与当前场景无关的人（如把董事长列进司机候选）。
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.admin.models import Role, UserRole
from app.modules.auth.models import User

SUF = uuid.uuid4().hex[:6]


def _mk_user(db: Session, *, name: str, username: str, **kw) -> User:
    u = User(
        username=username,
        password_hash="!invalid",
        name=name,
        status=kw.pop("status", "enabled"),
        dept_id=kw.pop("dept_id", None),
        dept_name=kw.pop("dept_name", ""),
    )
    db.add(u)
    db.flush()
    return u


def _cleanup(user_ids: list[int], role_ids: list[int] | None = None) -> None:
    db: Session = SessionLocal()
    try:
        if user_ids:
            db.execute(delete(UserRole).where(UserRole.user_id.in_(user_ids)))
            db.execute(delete(User).where(User.id.in_(user_ids)))
        for rid in role_ids or []:
            db.execute(delete(UserRole).where(UserRole.role_id == rid))
            db.execute(delete(Role).where(Role.id == rid))
        db.commit()
    finally:
        db.close()


def test_user_options_role_and_dept_scope(client, admin_headers):
    """role / dept_id 限定候选范围；出参带 deptName；q 可搜部门名。"""
    db: Session = SessionLocal()
    role = Role(code=f"optrole_{SUF}", name=f"选人测试角色_{SUF}", status="enabled")
    db.add(role)
    db.flush()
    dept_id = 700000 + int(SUF, 16) % 100000
    u1 = _mk_user(
        db,
        name=f"范围内_{SUF}",
        username=f"in_{SUF}",
        dept_id=dept_id,
        dept_name=f"范围部门_{SUF}",
    )
    u2 = _mk_user(db, name=f"范围外_{SUF}", username=f"out_{SUF}")
    db.add(UserRole(user_id=u1.id, role_id=role.id))
    db.commit()
    uid1, uid2, rid, role_code = u1.id, u2.id, role.id, role.code
    db.close()
    try:
        r = client.get(
            "/api/v1/admin/users/options", headers=admin_headers, params={"role": role_code, "limit": 100}
        ).json()
        assert r["code"] == 0, r
        ids = [x["id"] for x in r["data"]]
        assert uid1 in ids and uid2 not in ids, r["data"]
        row = next(x for x in r["data"] if x["id"] == uid1)
        assert row["deptName"] == f"范围部门_{SUF}", row

        r2 = client.get(
            "/api/v1/admin/users/options", headers=admin_headers, params={"dept_id": dept_id}
        ).json()
        ids2 = [x["id"] for x in r2["data"]]
        assert ids2 == [uid1], r2["data"]

        # q 命中部门名
        r3 = client.get(
            "/api/v1/admin/users/options", headers=admin_headers, params={"q": f"范围部门_{SUF}"}
        ).json()
        assert [x["id"] for x in r3["data"]] == [uid1], r3["data"]

        # 多角色 code 逗号分隔（任一匹配）
        r4 = client.get(
            "/api/v1/admin/users/options",
            headers=admin_headers,
            params={"role": f"nope_{SUF},{role_code}"},
        ).json()
        assert uid1 in [x["id"] for x in r4["data"]]
    finally:
        _cleanup([uid1, uid2], [rid])


def test_user_options_ids_resolve_selected(client, admin_headers):
    """ids 按传入顺序回显已选值；停用账号也能回显；已删除 / 不存在的不返回。"""
    db: Session = SessionLocal()
    u_ok = _mk_user(db, name=f"已选A_{SUF}", username=f"sela_{SUF}")
    u_disabled = _mk_user(db, name=f"已选B_{SUF}", username=f"selb_{SUF}", status="disabled")
    u_deleted = _mk_user(db, name=f"已删C_{SUF}", username=f"selc_{SUF}")
    db.commit()
    a, b, c = u_ok.id, u_disabled.id, u_deleted.id
    u_deleted.deleted = 1
    db.commit()
    db.close()
    try:
        r = client.get(
            "/api/v1/admin/users/options",
            headers=admin_headers,
            params={"ids": f"{b},{a},99999999,{c}"},
        ).json()
        assert r["code"] == 0, r
        assert [x["id"] for x in r["data"]] == [b, a], r["data"]
        assert r["data"][1]["label"] == f"已选A_{SUF}"
    finally:
        _cleanup([a, b, c])


def test_user_options_relevance_order(client, admin_headers):
    """q 命中时：姓名精确 > 姓名前缀 > 包含（不被 id 靠前的人挤掉）。"""
    db: Session = SessionLocal()
    u_prefix = _mk_user(db, name=f"{SUF}测试张", username=f"relA_{SUF}")
    u_exact = _mk_user(db, name=f"{SUF}测", username=f"relB_{SUF}")
    db.commit()
    a, b = u_prefix.id, u_exact.id
    db.close()
    try:
        r = client.get(
            "/api/v1/admin/users/options",
            headers=admin_headers,
            params={"q": f"{SUF}测", "limit": 10},
        ).json()
        ids = [x["id"] for x in r["data"]]
        assert ids[:2] == [b, a], r["data"]  # 精确匹配的 b 排在前面（虽然 id 更大）
    finally:
        _cleanup([a, b])
