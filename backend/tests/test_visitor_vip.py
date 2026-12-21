"""0.86.0 VIP 通行卡：发放 / 列表计数 / 门岗核验 / 停用作废 / 编辑 / 删除。

数据一律带 uuid 后缀、用完即删（测试库 bizsys_test 跨次运行残留）。
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.visitor.models import VisitorAccessLog, VisitorAlert, VisitorVipPass

UUID = uuid.uuid4().hex[:8]


# ---------------- 工具 ----------------


def _cleanup_passes(ids: list[int]) -> None:
    db: Session = SessionLocal()
    try:
        rows = db.scalars(select(VisitorVipPass).where(VisitorVipPass.id.in_(ids))).all() if ids else []
        for row in rows:
            db.execute(delete(VisitorAccessLog).where(VisitorAccessLog.credential_no == row.pass_no))
            db.execute(delete(VisitorAlert).where(VisitorAlert.message.like(f"%{row.pass_no}%")))
            db.delete(row)
        db.commit()
    finally:
        db.close()


def _create(client, headers, **kw) -> dict:
    body = {
        "holderName": kw.pop("holder_name", f"VIP客户_{UUID}"),
        "holderPhone": kw.pop("holder_phone", "13800001111"),
        "idType": kw.pop("id_type", "idcard"),
        "idNo": kw.pop("id_no", "340102198001011234"),
        "customerName": kw.pop("customer_name", "合肥某某集团有限公司"),
        "cardNo": kw.pop("card_no", f"IC{UUID}"),
        "custody": kw.pop("custody", "self"),
        "plateNo": kw.pop("plate_no", "皖A88888"),
        "zoneIds": kw.pop("zone_ids", []),
        "validFrom": kw.pop("valid_from", (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")),
        "validTo": kw.pop("valid_to", (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S")),
        "remark": kw.pop("remark", ""),
    }
    body.update(kw)
    r = client.post("/api/v1/visitor/vip-passes", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


# ---------------- 发放与列表 ----------------


def test_vip_create_and_list(client, admin_headers):
    """发放 → 编号 VP 前缀 + 状态 active；列表可检索；计数含 all。"""
    row = _create(client, admin_headers)
    ids = [row["id"]]
    try:
        assert row["passNo"].startswith("VP"), row
        assert row["status"] == "active" and row["statusText"] == "有效"
        assert row["custody"] == "self" and row["custodyText"] == "客户自持"
        # 证件号出参掩码
        assert "*" in row["idNo"], row

        lst = client.get(
            "/api/v1/visitor/vip-passes",
            headers=admin_headers,
            params={"q": row["passNo"]},
        ).json()
        assert lst["code"] == 0 and lst["data"]["total"] >= 1

        counts = client.get("/api/v1/visitor/vip-passes/counts", headers=admin_headers).json()
        assert counts["code"] == 0
        assert counts["data"]["all"] >= 1 and counts["data"]["active"] >= 1
        assert "expired" in counts["data"]
    finally:
        _cleanup_passes(ids)


def test_vip_create_validation(client, admin_headers):
    """失效早于生效 → 参数错；区域不存在 → 98003。"""
    r = client.post(
        "/api/v1/visitor/vip-passes",
        headers=admin_headers,
        json={
            "holderName": f"VIP校验_{UUID}",
            "validFrom": "2026-12-31 00:00:00",
            "validTo": "2026-01-01 00:00:00",
        },
    ).json()
    assert r["code"] != 0, r

    r2 = client.post(
        "/api/v1/visitor/vip-passes",
        headers=admin_headers,
        json={"holderName": f"VIP区域_{UUID}", "zoneIds": [999999999]},
    ).json()
    assert r2["code"] == 98003, r2


# ---------------- 门岗核验 ----------------


def test_vip_verify_active_pass(client, admin_headers):
    """有效卡核验通过 + 审计留痕（zone_enter）。"""
    row = _create(client, admin_headers)
    ids = [row["id"]]
    try:
        r = client.post(
            "/api/v1/visitor/vip-passes/verify",
            headers=admin_headers,
            json={"identifier": row["cardNo"]},
        ).json()
        assert r["code"] == 0 and r["data"]["pass"] is True, r
        assert r["data"]["passNo"] == row["passNo"] and r["data"]["plateNo"]

        # 留痕：access log 有 zone_enter 记录（credential_no 位记 VIP 编号）
        db: Session = SessionLocal()
        try:
            log = db.scalar(
                select(VisitorAccessLog).where(
                    VisitorAccessLog.credential_no == row["passNo"], VisitorAccessLog.event_type == "zone_enter"
                )
            )
            assert log, "核验应写通行审计日志"
        finally:
            db.close()
    finally:
        _cleanup_passes(ids)


def test_vip_verify_expired_denied(client, admin_headers):
    """过期卡（读时状态）：核验拒绝 + 列表 status=expired 可筛 + statusText=已过期。"""
    row = _create(
        client,
        admin_headers,
        valid_from=(datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"),
        valid_to=(datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
    )
    ids = [row["id"]]
    try:
        r = client.post(
            "/api/v1/visitor/vip-passes/verify",
            headers=admin_headers,
            json={"identifier": row["passNo"]},
        ).json()
        assert r["code"] == 0 and r["data"]["pass"] is False and "过期" in r["data"]["reason"], r

        lst = client.get(
            "/api/v1/visitor/vip-passes", headers=admin_headers, params={"status": "expired", "q": row["passNo"]}
        ).json()
        assert lst["code"] == 0
        assert any(item["passNo"] == row["passNo"] and item["status"] == "expired" for item in lst["data"]["items"])
    finally:
        _cleanup_passes(ids)


def test_vip_verify_suspended_revoked_unknown(client, admin_headers):
    """停用 / 作废 / 不存在的卡一律拒绝。"""
    row = _create(client, admin_headers)
    ids = [row["id"]]
    try:
        # 停用
        t = client.post(
            f"/api/v1/visitor/vip-passes/{row['id']}/toggle",
            headers=admin_headers,
            params={"status": "suspended"},
        ).json()
        assert t["code"] == 0 and t["data"]["status"] == "suspended", t
        r = client.post(
            "/api/v1/visitor/vip-passes/verify", headers=admin_headers, json={"identifier": row["cardNo"]}
        ).json()
        assert r["data"]["pass"] is False and "停用" in r["data"]["reason"], r

        # 恢复
        t2 = client.post(
            f"/api/v1/visitor/vip-passes/{row['id']}/toggle", headers=admin_headers, params={"status": "active"}
        ).json()
        assert t2["code"] == 0, t2

        # 作废 → 不可恢复
        t3 = client.post(
            f"/api/v1/visitor/vip-passes/{row['id']}/toggle", headers=admin_headers, params={"status": "revoked"}
        ).json()
        assert t3["code"] == 0, t3
        r3 = client.post(
            f"/api/v1/visitor/vip-passes/{row['id']}/toggle", headers=admin_headers, params={"status": "active"}
        ).json()
        assert r3["code"] != 0, r3

        # 不存在
        r4 = client.post(
            "/api/v1/visitor/vip-passes/verify", headers=admin_headers, json={"identifier": "NO_SUCH_CARD"}
        ).json()
        assert r4["code"] == 0 and r4["data"]["pass"] is False, r4
    finally:
        _cleanup_passes(ids)


def test_vip_verify_blacklist_hit(client, admin_headers):
    """黑名单命中：拒绝 + 高级别预警 + denied 留痕。"""
    from app.modules.visitor.models import VisitorBlacklist

    suf = uuid.uuid4().hex[:8]
    id_no = f"34010219880{int(suf[:4], 16) % 10000:04d}1234"[:18]
    db: Session = SessionLocal()
    try:
        # EncryptedIdNo 是 TypeDecorator：赋明文自动加密、读出自动解密
        bl = VisitorBlacklist(
            visitor_name=f"黑名单VIP_{suf}",
            id_no=id_no,
            phone="13800002222",
            reason="测试列入",
            status="enabled",
        )
        db.add(bl)
        db.commit()
        bl_id = bl.id
    finally:
        db.close()

    row = _create(client, admin_headers, id_no=id_no, holder_phone="13800002222")
    ids = [row["id"]]
    try:
        r = client.post(
            "/api/v1/visitor/vip-passes/verify", headers=admin_headers, json={"identifier": row["cardNo"]}
        ).json()
        assert r["code"] == 0 and r["data"]["pass"] is False and "黑名单" in r["data"]["reason"], r

        db2: Session = SessionLocal()
        try:
            # 限定本单（测试库跨次运行有残留的黑名单预警）
            alert = db2.scalar(
                select(VisitorAlert).where(
                    VisitorAlert.alert_type == "blacklist",
                    VisitorAlert.level == "high",
                    VisitorAlert.message.like(f"%{row['passNo']}%"),
                )
            )
            assert alert, "黑名单命中应生成高级别预警"
            log = db2.scalar(
                select(VisitorAccessLog).where(
                    VisitorAccessLog.credential_no == row["passNo"], VisitorAccessLog.event_type == "denied"
                )
            )
            assert log, "拒绝核验也要留痕"
        finally:
            db2.close()
    finally:
        _cleanup_passes(ids)
        db3: Session = SessionLocal()
        try:
            db3.execute(delete(VisitorBlacklist).where(VisitorBlacklist.id == bl_id))
            db3.commit()
        finally:
            db3.close()


# ---------------- 编辑与删除 ----------------


def test_vip_update_and_delete(client, admin_headers):
    """编辑（编号不可改）→ 删除进回收站。"""
    row = _create(client, admin_headers)
    ids = [row["id"]]
    try:
        u = client.put(
            f"/api/v1/visitor/vip-passes/{row['id']}",
            headers=admin_headers,
            json={
                "holderName": row["holderName"],
                "holderPhone": "13700007777",
                "cardNo": row["cardNo"],
                "custody": "guard",
                "plateNo": "皖B66666",
                "zoneIds": [],
                "validFrom": row["validFrom"],
                "validTo": row["validTo"],
                "remark": "改电话与车牌",
            },
        ).json()
        assert u["code"] == 0, u
        assert u["data"]["holderPhone"] == "13700007777" and u["data"]["plateNo"] == "皖B66666"
        assert u["data"]["custodyText"] == "门卫保管"
        assert u["data"]["passNo"] == row["passNo"], "编号不允许改"

        d = client.delete(f"/api/v1/visitor/vip-passes/{row['id']}", headers=admin_headers).json()
        assert d["code"] == 0, d

        # 回收站有登记
        from app.modules.recycle.models import RecycleBin

        db: Session = SessionLocal()
        try:
            entry = db.scalar(
                select(RecycleBin).where(
                    RecycleBin.table_name == "vis_vip_pass", RecycleBin.resource_id == row["id"]
                )
            )
            assert entry, "删除应登记回收站"
        finally:
            db.close()
    finally:
        _cleanup_passes(ids)


# ---------------- 0.88.1 修复回归 ----------------

def test_vip_create_with_empty_dates(client, admin_headers):
    """前端日期控件清空后回传空串：应宽容解析为 None（不再 422）。"""
    r = client.post(
        "/api/v1/visitor/vip-passes",
        headers=admin_headers,
        json={
            "holderName": f"VIP空期限_{UUID}",
            "custody": "self",
            "validFrom": "",
            "validTo": "",
            "zoneIds": [],
        },
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["validFrom"] == "" and r["data"]["validTo"] == ""
    _cleanup_passes([r["data"]["id"]])


def test_vip_update_keeps_id_no_when_omitted(client, admin_headers):
    """编辑时未传 idNo / idType = 保持原值；显式传空串才清空（前端掩码不能回写）。"""
    row = _create(client, admin_headers, id_no="340102198001011234")
    ids = [row["id"]]
    try:
        base = {
            "holderName": row["holderName"],
            "cardNo": row["cardNo"],
            "custody": "self",
            "zoneIds": [],
            "validFrom": row["validFrom"],
            "validTo": row["validTo"],
        }
        # 不带 idNo / idType
        u = client.put(f"/api/v1/visitor/vip-passes/{row['id']}", headers=admin_headers, json=base).json()
        assert u["code"] == 0, u
        assert "*" in u["data"]["idNo"], f"未传 idNo 不应清空证件号: {u['data']}"
        assert u["data"]["idType"] == "idcard", u["data"]["idType"]

        # 显式传新值
        u2 = client.put(
            f"/api/v1/visitor/vip-passes/{row['id']}",
            headers=admin_headers,
            json={**base, "idType": "passport", "idNo": "E12345678"},
        ).json()
        assert u2["code"] == 0, u2
        assert u2["data"]["idType"] == "passport" and "*" in u2["data"]["idNo"]

        # 显式清空
        u3 = client.put(
            f"/api/v1/visitor/vip-passes/{row['id']}",
            headers=admin_headers,
            json={**base, "idNo": ""},
        ).json()
        assert u3["code"] == 0 and u3["data"]["idNo"] == "", u3
    finally:
        _cleanup_passes(ids)


def test_vip_card_no_unique(client, admin_headers):
    """实体卡号重复（新建 / 编辑）→ 98008；同一条保留原卡号可保存。"""
    a = _create(client, admin_headers, card_no=f"UNIQ{UUID}")
    b = _create(client, admin_headers, card_no=f"OTHER{UUID}")
    ids = [a["id"], b["id"]]
    try:
        dup = client.post(
            "/api/v1/visitor/vip-passes",
            headers=admin_headers,
            json={"holderName": f"VIP重卡_{UUID}", "cardNo": f"UNIQ{UUID}"},
        ).json()
        assert dup["code"] == 98008, dup

        upd = client.put(
            f"/api/v1/visitor/vip-passes/{b['id']}",
            headers=admin_headers,
            json={
                "holderName": b["holderName"],
                "cardNo": f"UNIQ{UUID}",
                "custody": "self",
                "zoneIds": [],
                "validFrom": b["validFrom"],
                "validTo": b["validTo"],
            },
        ).json()
        assert upd["code"] == 98008, upd

        # 保留自己的卡号可保存
        ok = client.put(
            f"/api/v1/visitor/vip-passes/{b['id']}",
            headers=admin_headers,
            json={
                "holderName": b["holderName"],
                "cardNo": f"OTHER{UUID}",
                "custody": "self",
                "zoneIds": [],
                "validFrom": b["validFrom"],
                "validTo": b["validTo"],
            },
        ).json()
        assert ok["code"] == 0, ok
    finally:
        _cleanup_passes(ids)


def test_vip_active_excludes_expired(client, admin_headers):
    """有效页签/计数不含读时过期的卡；expired 计数与 active 互斥。"""
    before = client.get("/api/v1/visitor/vip-passes/counts", headers=admin_headers).json()["data"]
    active = _create(client, admin_headers, holder_name=f"VIP有效_{UUID}", card_no=f"VA{UUID}")
    expired = _create(
        client,
        admin_headers,
        holder_name=f"VIP过期_{UUID}",
        card_no=f"VE{UUID}",
        valid_from=(datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"),
        valid_to=(datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
    )
    ids = [active["id"], expired["id"]]
    try:
        after = client.get("/api/v1/visitor/vip-passes/counts", headers=admin_headers).json()["data"]
        assert after["active"] - before["active"] == 1, (before, after)
        assert after["expired"] - before["expired"] == 1, (before, after)
        assert after["all"] - before["all"] == 2, (before, after)

        lst_active = client.get(
            "/api/v1/visitor/vip-passes",
            headers=admin_headers,
            params={"status": "active", "q": active["holderName"]},
        ).json()["data"]["items"]
        assert [x["passNo"] for x in lst_active] == [active["passNo"]], lst_active

        lst_expired = client.get(
            "/api/v1/visitor/vip-passes",
            headers=admin_headers,
            params={"status": "active", "q": expired["holderName"]},
        ).json()["data"]["items"]
        assert lst_expired == [], lst_expired
    finally:
        _cleanup_passes(ids)
