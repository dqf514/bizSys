"""文件管理中枢（0.100.0）：统一 ACL（细粒度能力 / Deny 一票否决 / 继承与独立权限 / NAS 路径预置）、
企业设置（配额 / 外部分享开关 / 自助授权开关 / 存储根目录切换双读）与统一文件列表。

数据一律带 uuid 后缀、用完即清；修改的 sys_config 配置在 finally 中恢复，避免污染其它测试文件。
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.core.db import SessionLocal
from app.modules.admin.models import Role
from app.modules.auth.models import User
from app.modules.knowledge.models import Document, Folder, Permission, Space
from tests.conftest import post_login

SUF = uuid.uuid4().hex[:8]
PWD = "Test@123456!"


def _biz_user_headers(client, admin_headers) -> dict:
    db: Session = SessionLocal()
    try:
        role_id = db.scalar(select(Role.id).where(Role.code == "biz_user", Role.deleted == 0))
    finally:
        db.close()
    username = f"fh_{uuid.uuid4().hex[:8]}"
    r = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "username": username,
            "password": PWD,
            "name": f"文件测试员{username[-4:]}",
            "status": "enabled",
            "role_ids": [role_id] if role_id else [],
        },
    ).json()
    assert r["code"] == 0, r
    uid = r["data"]["id"]
    lr = post_login(client, username, PWD).json()
    assert lr["code"] == 0, lr
    return {"Authorization": f"Bearer {lr['data']['access_token']}", "X-Uid": str(uid)}


def _uid(headers: dict) -> int:
    return int(headers["X-Uid"])


def _upload_doc(client, headers, space_id: int, title: str, content: bytes = b"hello file hub", folder_id=None) -> dict:
    form = {"space_id": str(space_id), "title": title}
    if folder_id:
        form["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        files={"file": ("note.txt", content, "text/plain")},
        data=form,
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _update_settings(client, admin_headers, **kw) -> dict:
    cur = client.get("/api/v1/knowledge/settings", headers=admin_headers).json()["data"]
    body = {
        "allowedExt": cur["allowedExt"],
        "maxMb": cur["maxMb"],
        "previewMaxChars": cur["previewMaxChars"],
        **kw,
    }
    r = client.put("/api/v1/knowledge/settings", headers=admin_headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _hard_cleanup(*, doc_ids=(), folder_ids=(), space_ids=(), user_ids=()):
    """测试结束清理业务行与物理文件（含软删行，直接 DB 清理避免污染后续全量用例）。"""
    db: Session = SessionLocal()
    try:
        for did in doc_ids:
            row = db.get(Document, did)
            if row is not None:
                if row.file_id:
                    f = att.get(db, att.DOMAIN_KNOWLEDGE, row.file_id)
                    if f is not None:
                        db.delete(f)
                db.delete(row)
        for did in doc_ids:
            db.execute(delete(Permission).where(Permission.resource_type == "document", Permission.resource_id == did))
        for fid in folder_ids:
            db.execute(delete(Permission).where(Permission.resource_type == "folder", Permission.resource_id == fid))
            fr = db.get(Folder, fid)
            if fr:
                db.delete(fr)
        for sid in space_ids:
            db.execute(delete(Permission).where(Permission.resource_type == "space", Permission.resource_id == sid))
            sr = db.get(Space, sid)
            if sr:
                db.delete(sr)
        for uid in user_ids:
            u = db.get(User, uid)
            if u:
                u.deleted = uid  # 软删测试账号，释放 username
        db.commit()
    finally:
        db.close()


def test_file_management_top_level_zone(client, admin_headers):
    """文件管理是顶层分区，包含文件中心 / 权限管理 / 外部分享 / 文件设置。"""
    tree = client.get("/api/v1/admin/menus/tree", headers=admin_headers).json()["data"]
    fm = next((n for n in tree if n["name"] == "FileManagement"), None)
    assert fm is not None and fm["menuType"] == "dir"
    child_names = [c["name"] for c in fm["children"] if c["menuType"] != "button"]
    assert set(child_names) == {"KnowledgeDocuments", "FilePermissions", "KnowledgeLinks", "KnowledgeSettings"}


def test_preview_without_download_and_deny_overrides(client, admin_headers):
    uh = _biz_user_headers(client, admin_headers)
    uid = _uid(uh)
    sp = client.post(
        "/api/v1/knowledge/spaces",
        headers=admin_headers,
        json={"name": f"ACL测试空间_{SUF}", "type": "personal"},
    ).json()["data"]
    doc = _upload_doc(client, admin_headers, sp["id"], f"密级文档_{SUF}")
    rule_ids = []
    try:
        r = client.post(
            "/api/v1/knowledge/acl",
            headers=admin_headers,
            json={
                "resourceType": "document",
                "resourceId": doc["id"],
                "subjectType": "user",
                "subjectId": uid,
                "subjectName": "测试员",
                "effect": "allow",
                "perm": "read",
                "actions": ["preview"],
            },
        ).json()
        assert r["code"] == 0, r
        rule_ids.append(r["data"]["id"])
        aid = r["data"]["id"]

        pv = client.get(f"/api/v1/knowledge/documents/{doc['id']}/preview", headers=uh).json()
        assert pv["code"] == 0, pv
        dl = client.get(f"/api/v1/knowledge/documents/{doc['id']}/download", headers=uh).json()
        assert dl["code"] == 94002, dl

        u = client.put(
            f"/api/v1/knowledge/acl/{aid}",
            headers=admin_headers,
            json={
                "resourceType": "document",
                "resourceId": doc["id"],
                "subjectType": "user",
                "subjectId": uid,
                "effect": "allow",
                "perm": "read",
                "actions": ["preview", "download"],
            },
        ).json()
        assert u["code"] == 0, u
        assert client.get(f"/api/v1/knowledge/documents/{doc['id']}/download", headers=uh).status_code == 200

        # Deny download → 一票否决
        d = client.post(
            "/api/v1/knowledge/acl",
            headers=admin_headers,
            json={
                "resourceType": "document",
                "resourceId": doc["id"],
                "subjectType": "user",
                "subjectId": uid,
                "effect": "deny",
                "actions": ["download"],
            },
        ).json()
        assert d["code"] == 0, d
        deny_id = d["data"]["id"]
        rule_ids.append(deny_id)
        assert client.get(f"/api/v1/knowledge/documents/{doc['id']}/download", headers=uh).json()["code"] == 94002

        eff = client.get(
            "/api/v1/knowledge/acl/effective",
            headers=admin_headers,
            params={"resourceType": "document", "resourceId": doc["id"], "userId": uid},
        ).json()
        assert eff["code"] == 0, eff
        assert eff["data"]["trace"]["download"]["source"] == "deny"
        assert eff["data"]["trace"]["preview"]["allowed"] is True

        dup = client.post(
            "/api/v1/knowledge/acl",
            headers=admin_headers,
            json={
                "resourceType": "document",
                "resourceId": doc["id"],
                "subjectType": "user",
                "subjectId": uid,
                "effect": "deny",
                "actions": ["download"],
            },
        ).json()
        assert dup["code"] == 94011, dup

        assert client.delete(f"/api/v1/knowledge/acl/{deny_id}", headers=admin_headers).json()["code"] == 0
        assert client.get(f"/api/v1/knowledge/documents/{doc['id']}/download", headers=uh).status_code == 200
    finally:
        for rid in rule_ids:
            db = SessionLocal()
            try:
                r = db.get(Permission, rid)
                if r:
                    db.delete(r)
                    db.commit()
            finally:
                db.close()
        _hard_cleanup(doc_ids=[doc["id"]], space_ids=[sp["id"]], user_ids=[uid])


def test_folder_inherit_and_propagate(client, admin_headers):
    uh = _biz_user_headers(client, admin_headers)
    uid = _uid(uh)
    sp = client.post(
        "/api/v1/knowledge/spaces",
        headers=admin_headers,
        json={"name": f"继承测试空间_{SUF}", "type": "personal"},
    ).json()["data"]
    f1 = client.post(
        "/api/v1/knowledge/folders", headers=admin_headers, json={"name": "一级", "space_id": sp["id"]}
    ).json()["data"]
    f2 = client.post(
        "/api/v1/knowledge/folders",
        headers=admin_headers,
        json={"name": "二级", "space_id": sp["id"], "parent_id": f1["id"]},
    ).json()["data"]
    d1 = _upload_doc(client, admin_headers, sp["id"], "f1文件", b"in f1", folder_id=f1["id"])
    d2 = _upload_doc(client, admin_headers, sp["id"], "f2文件", b"in f2", folder_id=f2["id"])
    try:
        r = client.post(
            "/api/v1/knowledge/acl",
            headers=admin_headers,
            json={
                "resourceType": "folder", "resourceId": f1["id"], "subjectType": "user",
                "subjectId": uid, "effect": "allow", "actions": ["preview"], "propagate": 1,
            },
        ).json()
        assert r["code"] == 0, r
        assert client.get(f"/api/v1/knowledge/documents/{d1['id']}/preview", headers=uh).json()["code"] == 0
        assert client.get(f"/api/v1/knowledge/documents/{d2['id']}/preview", headers=uh).json()["code"] == 0

        upd = client.put(
            f"/api/v1/knowledge/folders/{f2['id']}",
            headers=admin_headers,
            json={"name": f2["name"], "spaceId": sp["id"], "inheritPerm": 0},
        ).json()
        assert upd["code"] == 0, upd
        assert client.get(f"/api/v1/knowledge/documents/{d2['id']}/preview", headers=uh).json()["code"] == 94002
        assert client.get(f"/api/v1/knowledge/documents/{d1['id']}/preview", headers=uh).json()["code"] == 0
    finally:
        _hard_cleanup(
            doc_ids=[d1["id"], d2["id"]], folder_ids=[f2["id"], f1["id"]],
            space_ids=[sp["id"]], user_ids=[uid],
        )


def test_nas_path_acl_preconfigured(client, admin_headers):
    uh = _biz_user_headers(client, admin_headers)
    uid = _uid(uh)
    r = client.post(
        "/api/v1/knowledge/acl",
        headers=admin_headers,
        json={
            "resourceType": "path", "resourceId": 0, "resourceKey": "finance",
            "subjectType": "user", "subjectId": uid, "effect": "allow",
            "actions": ["preview", "download"], "propagate": 1,
        },
    ).json()
    assert r["code"] == 0, r
    aid = r["data"]["id"]
    try:
        sub = client.get(
            "/api/v1/knowledge/acl/effective",
            headers=admin_headers,
            params={"resourceType": "path", "resourceKey": "finance/budget/2027.xlsx", "userId": uid},
        ).json()["data"]
        assert "download" in sub["caps"] and sub["trace"]["download"]["inherited"] is True

        bad = client.post(
            "/api/v1/knowledge/acl",
            headers=admin_headers,
            json={
                "resourceType": "path", "resourceKey": "finance/../../etc",
                "subjectType": "user", "subjectId": uid,
            },
        ).json()
        assert bad["code"] == 94013, bad
    finally:
        db = SessionLocal()
        try:
            row = db.get(Permission, aid)
            if row:
                db.delete(row)
                db.commit()
        finally:
            db.close()
        _hard_cleanup(user_ids=[uid])


def test_enterprise_settings_take_effect(client, admin_headers, tmp_path):
    uh = _biz_user_headers(client, admin_headers)
    uid = _uid(uh)
    sp = client.post(
        "/api/v1/knowledge/spaces",
        headers=admin_headers,
        json={"name": f"配额空间_{SUF}", "type": "personal", "owner_id": uid},
    ).json()["data"]
    uh2 = _biz_user_headers(client, admin_headers)
    uid2 = _uid(uh2)
    sp2 = client.post(
        "/api/v1/knowledge/spaces", headers=uh2, json={"name": f"本人空间_{SUF}", "type": "personal"}
    ).json()["data"]
    doc_ids = []
    try:
        db: Session = SessionLocal()
        try:
            filler = Document(
                code=f"QF{SUF}", title="已有占用", space_id=sp["id"], owner_id=uid, size=1024 * 1024,
                current_version=1, status="published",
            )
            db.add(filler)
            db.commit()
            doc_ids.append(filler.id)
        finally:
            db.close()

        # 1) 个人空间配额
        _update_settings(client, admin_headers, quotaEnabled=True, personalQuotaMb=1)
        over = client.post(
            "/api/v1/knowledge/documents",
            headers=uh,
            files={"file": ("big.txt", b"x" * 2048, "text/plain")},
            data={"space_id": str(sp["id"]), "title": "超额文件"},
        ).json()
        assert over["code"] == 94010, over
        _update_settings(client, admin_headers, quotaEnabled=False)
        ok_doc = _upload_doc(client, uh, sp["id"], "恢复后上传")
        doc_ids.append(ok_doc["id"])

        # 2) 外部分享总开关
        _update_settings(client, admin_headers, allowExternalLink=False)
        lk = client.post(
            "/api/v1/knowledge/links",
            headers=admin_headers,
            json={"resourceType": "document", "resourceId": ok_doc["id"], "perm": "read"},
        ).json()
        assert lk["code"] == 94012, lk
        _update_settings(client, admin_headers, allowExternalLink=True)

        # 3) 关闭自助授权
        own_doc = _upload_doc(client, uh2, sp2["id"], "本人文档")
        doc_ids.append(own_doc["id"])
        _update_settings(client, admin_headers, allowSelfAcl=False)
        denied = client.put(
            f"/api/v1/knowledge/documents/{own_doc['id']}/permissions", headers=uh2, json=[]
        ).json()
        assert denied["code"] == 94002, denied
        _update_settings(client, admin_headers, allowSelfAcl=True)

        # 4) 存储根目录切换（NAS 挂载准备）：新文件写新根；切回默认根后新根与老根文件都还能读
        _update_settings(client, admin_headers, storageBackend="nas", storageRoot=str(tmp_path / "nas_root"))
        new_doc = _upload_doc(client, admin_headers, sp["id"], "落新目录", b"new root content")
        doc_ids.append(new_doc["id"])
        assert list((tmp_path / "nas_root").rglob("*.txt")), "新文件应写到配置的存储根目录下"
        st = client.post(
            "/api/v1/knowledge/settings/storage-test", headers=admin_headers, json={"path": str(tmp_path)}
        )
        assert st.json()["data"]["ok"] is True
        _update_settings(client, admin_headers, storageBackend="local", storageRoot="")

        dl_new = client.get(f"/api/v1/knowledge/documents/{new_doc['id']}/download", headers=admin_headers)
        assert dl_new.status_code == 200 and dl_new.content == b"new root content", "切回默认根后新根文件仍可读"
        dl_old = client.get(f"/api/v1/knowledge/documents/{ok_doc['id']}/download", headers=admin_headers)
        assert dl_old.status_code == 200, "默认根下老文件照常可读"

        lst = client.get(
            "/api/v1/knowledge/filehub/items", headers=admin_headers,
            params={"source": "kb", "q": "落新目录"},
        ).json()
        assert lst["code"] == 0 and any(x["id"] == new_doc["id"] for x in lst["data"]["items"]), lst
    finally:
        _update_settings(
            client, admin_headers, quotaEnabled=False, allowExternalLink=True, allowSelfAcl=True,
            storageBackend="local", storageRoot="",
        )
        _hard_cleanup(doc_ids=doc_ids, space_ids=[sp2["id"], sp["id"]], user_ids=[uid, uid2])
