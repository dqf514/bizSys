"""全站统一附件 `sys_attachment`（0.30.0）。

覆盖 7 套独立实现收敛后必须成立的口径：

- 复合主键 `(domain, id)` —— 两个域可以各有同一个 id，引用零改动；
- 内容魔数校验统一生效（伪装扩展名一律 10001）；
- 下载响应带 `nosniff` 与 `Content-Disposition`；
- 软删**不删盘**，回收站恢复后文件还在；
- 彻底删除钩子才删盘；
- 父单据被删 → 附件下载一并失效（统一附件不建外键，父单据由各域把关）；
- 绑定时拒绝他人上传的附件。
"""

import uuid

import pytest
from conftest import uscc_no
from sqlalchemy import select

from app.common import attachments as att
from app.core.exceptions import BizException

SUF = uuid.uuid4().hex[:8]
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF = b"%PDF-1.4 unified attachment test"


# ---------------- 工具 ----------------



def _mk_customer(client, headers) -> int:
    suf = uuid.uuid4().hex[:8]
    r = client.post(
        "/api/v1/crm/customers",
        headers=headers,
        json={"name": f"ua_单位_{suf}", "partner_type": "supplier", "tax_no": uscc_no(suf)},
    ).json()
    assert r["code"] == 0, r
    return r["data"]["id"]


def _uniq_id() -> int:
    """直接插行用的高位 id（测试库跨次运行残留，必须每次不同）。"""
    return 900_000 + int(uuid.uuid4().hex[:6], 16) % 900_000


def _upload(client, headers, cid: int, name: str, data: bytes, content_type: str, category: str = "other"):
    return client.post(
        f"/api/v1/crm/customers/{cid}/attachments",
        headers=headers,
        files={"file": (name, data, content_type)},
        data={"category": category},
    )


# ---------------- 复合主键 ----------------


def test_composite_key_allows_same_id_in_two_domains(db):
    """`(domain, id)` 复合主键：不同域可以有同一个 id，按域原样保留存量引用。"""
    row_id = _uniq_id()
    for domain in ("contract", "partner"):
        db.add(
            att.Attachment(
                domain=domain,
                id=row_id,
                file_name=f"ua_{domain}_{SUF}.txt",
                ext="txt",
                content_type="text/plain",
                size=3,
                storage_dir=domain,
                storage_name=f"{uuid.uuid4().hex}.txt",
            )
        )
    db.flush()
    contract_row = db.get(att.Attachment, ("contract", row_id))
    partner_row = db.get(att.Attachment, ("partner", row_id))
    assert contract_row is not None and partner_row is not None
    assert contract_row.file_name != partner_row.file_name
    assert att.get(db, "report", row_id) is None
    db.rollback()


# ---------------- 校验 / 下载 ----------------


def test_upload_rejects_fake_content(client, admin_headers):
    """内容魔数统一生效：png 后缀但内容不是 PNG → 10001；真 PNG 放行。"""
    cid = _mk_customer(client, admin_headers)
    bad = _upload(client, admin_headers, cid, "fake.png", b"not-a-png", "image/png").json()
    assert bad["code"] == 10001, bad
    good = _upload(client, admin_headers, cid, f"ua_{SUF}.png", PNG, "image/png").json()
    assert good["code"] == 0, good
    assert good["data"]["size"] == len(PNG)


def test_download_headers(client, admin_headers):
    """下载必须带 `nosniff` + `Content-Disposition`（防 XSS / 嗅探）。"""
    cid = _mk_customer(client, admin_headers)
    up = _upload(client, admin_headers, cid, f"ua_hdr_{SUF}.png", PNG, "image/png").json()
    assert up["code"] == 0, up
    r = client.get(f"/api/v1/crm/attachments/{up['data']['id']}", headers=admin_headers)
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert "attachment" in (r.headers.get("content-disposition") or "")


# ---------------- 软删 / 恢复 / 彻底删除 ----------------


def test_soft_delete_keeps_file_and_restore_brings_it_back(client, admin_headers, db):
    """软删进回收站但**不删盘**；回收站恢复后能重新下载。"""
    cid = _mk_customer(client, admin_headers)
    up = _upload(client, admin_headers, cid, f"ua_del_{SUF}.png", PNG, "image/png").json()
    assert up["code"] == 0, up
    aid = up["data"]["id"]

    row = att.get(db, att.DOMAIN_PARTNER, aid)
    assert row is not None
    path = att.abs_path(row)
    assert path.is_file()

    assert client.delete(f"/api/v1/crm/attachments/{aid}", headers=admin_headers).json()["code"] == 0
    assert path.is_file(), "软删不应删磁盘文件"
    assert client.get(f"/api/v1/crm/attachments/{aid}", headers=admin_headers).json()["code"] == 10002

    from app.modules.recycle.models import RecycleBin

    db.rollback()  # 结束当前事务，保证读到删除请求提交后的最新数据
    entry = db.scalars(
        select(RecycleBin).where(
            RecycleBin.table_name == "sys_attachment",
            RecycleBin.resource_id == aid,
            RecycleBin.status == "recycled",
        )
    ).first()
    assert entry is not None, "统一附件软删必须登记回收站"
    restored = client.post(f"/api/v1/admin/recycle/{entry.id}/restore", headers=admin_headers).json()
    assert restored["code"] == 0, restored
    assert client.get(f"/api/v1/crm/attachments/{aid}", headers=admin_headers).status_code == 200


def test_purge_hook_deletes_file(db):
    """彻底删除钩子：删盘（行本身由 `recycle.purge_entry` 删）。"""
    row = att.create(
        db,
        domain=att.DOMAIN_PARTNER,
        data=PDF,
        file_name=f"ua_purge_{SUF}.pdf",
        content_type="application/pdf",
    )
    path = att.abs_path(row)
    assert path.is_file()
    att.purge_attachment(db, row.id, att.DOMAIN_PARTNER)
    assert not path.is_file()
    db.rollback()


# ---------------- 归属 ----------------


def test_download_requires_live_parent(client, admin_headers, db):
    """父单据被删 → 附件下载一并失效（统一附件不建外键，父单据由各域把关）。"""
    from app.modules.crm.models import Customer

    cid = _mk_customer(client, admin_headers)
    up = _upload(client, admin_headers, cid, f"ua_parent_{SUF}.png", PNG, "image/png").json()
    assert up["code"] == 0, up
    aid = up["data"]["id"]

    customer = db.get(Customer, cid)
    customer.deleted = 1
    db.commit()

    r = client.get(f"/api/v1/crm/attachments/{aid}", headers=admin_headers).json()
    assert r["code"] == 10002, r


def test_bind_rejects_foreign_attachment(client, manager_headers, leader_headers):
    """绑定时拒绝他人上传的附件（反馈截图：A 上传 → B 提交时引用 → 拒绝）。"""
    up = client.post(
        "/api/v1/feedback/attachments",
        headers=leader_headers,
        files={"file": (f"ua_shot_{SUF}.png", PNG, "image/png")},
    ).json()
    assert up["code"] == 0, up
    r = client.post(
        "/api/v1/feedback/feedbacks",
        headers=manager_headers,
        json={
            "category": "bug",
            "title": f"ua_越权绑定_{SUF}",
            "content": "别人的截图不能绑到我的反馈上",
            "attachmentIds": [up["data"]["id"]],
        },
    ).json()
    assert r["code"] != 0, r


def test_storage_name_guard_blocks_traversal(db):
    """存储名守卫：非 uuid 形态的存储名一律当「文件不存在」，杜绝 `../` 穿越。"""
    row = att.Attachment(
        domain=att.DOMAIN_PARTNER,
        id=_uniq_id(),
        file_name="evil.txt",
        ext="txt",
        content_type="text/plain",
        size=1,
        storage_dir="partner",
        storage_name="../../etc/passwd",
    )
    db.add(row)
    db.flush()
    with pytest.raises(BizException) as exc:
        att.abs_path(row)
    assert exc.value.code == 10002
    db.rollback()
