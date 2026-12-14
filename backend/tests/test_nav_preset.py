"""角色导航预设（N2 / 0.41.0）：默认展开分区 + 默认常用页。

要点：
- 预设落 `sys_config`（`nav.preset.<role_code>`），**不并进 `RoleIn`**（PUT 角色是 setattr 全量覆盖）；
- 写入即校验：页面路径必须是真实菜单页、分区名必须是真实顶层菜单、数量 ≤ 20、key ≤ 64；
- `/auth/me` 下发时按用户**可见菜单**过滤 —— 角色级配置不该变成越权入口；
- 顺带覆盖 0.41.0 的两处偏好修复：`pref_value` 扩到 1024 + `upsert_prefs` 复活软删行。

测试库跨次运行残留，所有角色码 / 用户名 / 偏好键都带 `uuid4().hex[:8]` 后缀。
"""

from uuid import uuid4

from conftest import captcha_fields
from sqlalchemy import select

from app.modules.admin import service as admin_svc
from app.modules.admin.models import AuditLog, Menu, UserPref


def _uid() -> str:
    return uuid4().hex[:8]


def _tree(client, headers) -> list[dict]:
    r = client.get("/api/v1/admin/menus/tree", headers=headers)
    assert r.json()["code"] == 0, r.text
    return r.json()["data"]


def _leaves(node: dict, out: list[dict]) -> list[dict]:
    for child in node.get("children") or []:
        if child["menuType"] == "menu":
            out.append(child)
        else:
            _leaves(child, out)
    return out


def _create_role(client, admin_headers, code: str, name: str = "导航预设测试角色") -> int:
    r = client.post("/api/v1/admin/roles", headers=admin_headers, json={"code": code, "name": name})
    assert r.json()["code"] == 0, r.text
    return r.json()["data"]["id"]


def _login(client, username: str, password: str) -> dict:
    r = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, **captcha_fields(client)},
    )
    data = r.json()
    assert data["code"] == 0, data
    return {"Authorization": f"Bearer {data['data']['access_token']}"}


def test_preset_roundtrip_and_audit(client, admin_headers, db):
    tree = _tree(client, admin_headers)
    zone_node = next(n for n in tree if n.get("children"))
    zone = zone_node["name"]
    paths = [leaf["path"] for leaf in _leaves(zone_node, [])[:2]]

    rid = _create_role(client, admin_headers, f"nav_preset_a_{_uid()}")
    r = client.put(
        f"/api/v1/admin/roles/{rid}/nav-preset",
        headers=admin_headers,
        json={"openZone": zone, "favorites": paths},
    )
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"] == {"openZone": zone, "favorites": paths}

    r = client.get(f"/api/v1/admin/roles/{rid}/nav-preset", headers=admin_headers)
    assert r.json()["code"] == 0, r.text
    assert r.json()["data"] == {"openZone": zone, "favorites": paths}

    row = db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "role_nav_preset", AuditLog.biz_id == rid)
        .order_by(AuditLog.id.desc())
    )
    assert row is not None
    assert row.module == "admin" and row.biz_type == "role"


def test_preset_requires_role_edit_perm(client, admin_headers, manager_headers):
    rid = _create_role(client, admin_headers, f"nav_preset_perm_{_uid()}")
    r = client.put(
        f"/api/v1/admin/roles/{rid}/nav-preset",
        headers=manager_headers,
        json={"openZone": "", "favorites": []},
    )
    assert r.status_code == 403, r.text


def test_preset_rejects_unknown_path_zone_and_overflow(client, admin_headers):
    tree = _tree(client, admin_headers)
    zone_node = next(n for n in tree if n.get("children"))
    zone = zone_node["name"]
    path = _leaves(zone_node, [])[0]["path"]
    rid = _create_role(client, admin_headers, f"nav_preset_bad_{_uid()}")

    def _put(payload):
        return client.put(f"/api/v1/admin/roles/{rid}/nav-preset", headers=admin_headers, json=payload).json()

    assert _put({"openZone": zone, "favorites": ["/not/a/menu"]})["code"] == 30014
    assert _put({"openZone": "NoSuchZone", "favorites": [path]})["code"] == 30014

    # 上限按**去重后**计数（重复项不占名额），所以这里用 21 个互不相同的页面
    all_leaves: list[dict] = []
    for node in tree:
        _leaves(node, all_leaves)
    distinct = list(dict.fromkeys(leaf["path"] for leaf in all_leaves))
    assert len(distinct) > 20, "种子菜单应超过 20 页"
    assert _put({"openZone": zone, "favorites": distinct[:21]})["code"] == 30014

    # 超长角色码：nav.preset.<code> 超过 sys_config.key 的 64 位（角色码本身 ≤ 64）
    long_rid = _create_role(client, admin_headers, f"nav_{_uid()}" + "x" * 50, name="超长编码角色")
    r = client.put(
        f"/api/v1/admin/roles/{long_rid}/nav-preset",
        headers=admin_headers,
        json={"openZone": zone, "favorites": []},
    ).json()
    assert r["code"] == 30014, r


def test_me_filters_preset_by_visible_menus(client, admin_headers):
    """预设里配了用户没权限的页面 / 分区 → `/auth/me` 一律不下发。"""
    tree = _tree(client, admin_headers)
    zones = [n for n in tree if n.get("children")]
    assert len(zones) >= 2, "种子至少要有两个分区"
    zone_node, other_zone = zones[0], zones[1]
    leaves = _leaves(zone_node, [])
    allowed, denied = leaves[0], leaves[1]

    rid = _create_role(client, admin_headers, f"nav_preset_scoped_{_uid()}")
    r = client.put(
        f"/api/v1/admin/roles/{rid}/menus",
        headers=admin_headers,
        json={"menuIds": [allowed["id"]]},
    )
    assert r.json()["code"] == 0, r.text
    # openZone 指向用户**看不到**的另一个分区，favorites 混进一条未授权页面
    r = client.put(
        f"/api/v1/admin/roles/{rid}/nav-preset",
        headers=admin_headers,
        json={"openZone": other_zone["name"], "favorites": [allowed["path"], denied["path"]]},
    )
    assert r.json()["code"] == 0, r.text

    username = f"nav_preset_user_{_uid()}"
    r = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "username": username,
            "password": "Nav@123456",
            "name": "导航预设用户",
            "roleIds": [rid],
        },
    )
    assert r.json()["code"] == 0, r.text

    headers = _login(client, username, "Nav@123456")
    me = client.get("/api/v1/auth/me", headers=headers).json()["data"]
    # 用户只被授权一个叶子菜单 → 祖先目录被自动补齐，但同级页面与其它分区都不可见
    assert me["navPreset"]["favorites"] == [allowed["path"]]
    assert me["navPreset"]["openZone"] == ""


def test_me_merges_multiple_roles(client, admin_headers):
    """多角色：openZone 取第一个有值的角色，favorites 去重保序。"""
    tree = _tree(client, admin_headers)
    zone_node = next(n for n in tree if n.get("children"))
    leaves = _leaves(zone_node, [])
    first, second = leaves[0], leaves[1]

    rid_a = _create_role(client, admin_headers, f"nav_merge_a_{_uid()}")
    rid_b = _create_role(client, admin_headers, f"nav_merge_b_{_uid()}")
    for rid, payload in (
        (rid_a, {"openZone": zone_node["name"], "favorites": [first["path"]]}),
        (rid_b, {"openZone": "", "favorites": [first["path"], second["path"]]}),
    ):
        r = client.put(f"/api/v1/admin/roles/{rid}/nav-preset", headers=admin_headers, json=payload)
        assert r.json()["code"] == 0, r.text
    menu_ids = [first["id"], second["id"]]
    for rid in (rid_a, rid_b):
        client.put(f"/api/v1/admin/roles/{rid}/menus", headers=admin_headers, json={"menuIds": menu_ids})

    username = f"nav_merge_user_{_uid()}"
    r = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "username": username,
            "password": "Nav@123456",
            "name": "多角色用户",
            "roleIds": [rid_a, rid_b],
        },
    )
    assert r.json()["code"] == 0, r.text

    headers = _login(client, username, "Nav@123456")
    me = client.get("/api/v1/auth/me", headers=headers).json()["data"]
    assert me["navPreset"]["favorites"] == [first["path"], second["path"]]
    assert me["navPreset"]["openZone"] == zone_node["name"]


def test_me_skips_overlong_role_code(client, admin_headers):
    """角色码超长（写预设时必然被拒）→ `/auth/me` 读侧跳过该角色，不能抛业务异常。"""
    tree = _tree(client, admin_headers)
    zone_node = next(n for n in tree if n.get("children"))
    leaf = _leaves(zone_node, [])[0]

    rid = _create_role(client, admin_headers, f"nav_{_uid()}" + "y" * 50, name="超长编码成员角色")
    r = client.put(f"/api/v1/admin/roles/{rid}/menus", headers=admin_headers, json={"menuIds": [leaf["id"]]})
    assert r.json()["code"] == 0, r.text

    username = f"nav_long_user_{_uid()}"
    r = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={"username": username, "password": "Nav@123456", "name": "超长编码用户", "roleIds": [rid]},
    )
    assert r.json()["code"] == 0, r.text

    headers = _login(client, username, "Nav@123456")
    me = client.get("/api/v1/auth/me", headers=headers).json()["data"]
    assert me["navPreset"] == {"openZone": "", "favorites": []}


def test_prefs_accept_20_favorites(client, admin_headers):
    """20 项 `path:color`（约 600 字符）能写进去并原样读回 —— 扩列前必然 DataError。"""
    tree = _tree(client, admin_headers)
    leaves = _leaves(next(n for n in tree if n.get("children")), [])
    csv = ",".join(f"{leaf['path']}:#409eff" for leaf in leaves[:20])
    assert len(csv) > 255

    r = client.put("/api/v1/admin/prefs", headers=admin_headers, json={"prefs": {"navShortcuts": csv}})
    assert r.json()["code"] == 0, r.text
    me = client.get("/api/v1/auth/me", headers=admin_headers).json()["data"]
    assert me["prefs"]["navShortcuts"] == csv

    # 收尾：别把超长值留在 admin 的偏好里影响后续用例
    r = client.put("/api/v1/admin/prefs", headers=admin_headers, json={"prefs": {"navShortcuts": ""}})
    assert r.json()["code"] == 0, r.text


def test_prefs_reject_oversize(client, admin_headers):
    r = client.put("/api/v1/admin/prefs", headers=admin_headers, json={"prefs": {"navShortcuts": "x" * 1025}})
    assert r.json()["code"] == 30013, r.text
    r = client.put("/api/v1/admin/prefs", headers=admin_headers, json={"prefs": {"k" * 33: "v"}})
    assert r.json()["code"] == 30013, r.text


def test_upsert_prefs_revives_soft_deleted_row(db):
    """唯一键 (user_id, pref_key) 不含 deleted：软删行必须复活而不是再插一行撞键。"""
    uid = 900000 + int(_uid()[:6], 16) % 90000
    pref_key = f"navShortcuts_{_uid()}"
    row = UserPref(user_id=uid, pref_key=pref_key, pref_value="old", deleted=1)
    db.add(row)
    db.commit()

    admin_svc.upsert_prefs(db, uid, {pref_key: "new"})
    db.commit()

    rows = db.scalars(select(UserPref).where(UserPref.user_id == uid, UserPref.pref_key == pref_key)).all()
    assert len(rows) == 1
    assert rows[0].pref_value == "new"
    assert rows[0].deleted == 0


def test_nav_preset_key_is_bounded(db):
    """`sys_config.key` 是 String(64)：超长角色码必须在写库前就拒。"""
    try:
        admin_svc.get_nav_preset(db, "r" * 60)
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "code", None) == 30014, exc
    else:
        raise AssertionError("超长角色码应当被拒绝")


def test_menu_paths_are_stable(db):
    """预设校验依赖 `all_menu_paths`；菜单树被清空时预设写入应直接拒绝而不是写脏数据。"""
    known = admin_svc.all_menu_paths(db)
    assert known, "种子菜单应已就绪"
    assert all(p.startswith("/") for p in known)
    assert db.scalar(select(Menu).where(Menu.path == known[0])) is not None
