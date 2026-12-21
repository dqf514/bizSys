"""0.87.0 货运车辆登记：对外 H5 登记 / 查询 / 取消 + 内网门岗留存与流转。

数据一律带 uuid 后缀、用完即删（测试库 bizsys_test 跨次运行残留）。
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.visitor.models import VisitorAccessLog, VisitorFreight

UUID = uuid.uuid4().hex[:8]


# ---------------- 工具 ----------------


def _seeded_user_name(username: str) -> str:
    """读种子用户的显示名（接收人解析按 name 精确匹配）。"""
    from app.modules.auth.models import User

    db: Session = SessionLocal()
    try:
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        assert u, f"找不到用户 {username}"
        return u.name or u.username
    finally:
        db.close()


def _reset_freight_limits() -> None:
    """清掉对外登记/查询的限流计数（多个用例连发提交时用）。"""
    from app.core.redis import get_redis

    r = get_redis()
    keys = list(r.scan_iter("rl:freight_*", count=500))
    if keys:
        r.delete(*keys)


def _register_payload(receiver_name: str, **kw) -> dict:
    body = {
        "shipperCompany": kw.pop("shipper_company", f"合肥货运测试有限公司_{UUID}"),
        "shipperName": kw.pop("shipper_name", "张发货"),
        "shipperPhone": kw.pop("shipper_phone", "13900008888"),
        "goodsName": kw.pop("goods_name", "试验样件一批"),
        "receiverName": receiver_name,
        "receiverDept": "",
        "plateNo": kw.pop("plate_no", f"皖A{UUID[:5].upper()}"),
        "driverName": kw.pop("driver_name", "王司机"),
        "driverPhone": kw.pop("driver_phone", "13900009999"),
        "remark": kw.pop("remark", ""),
    }
    body.update(kw)
    return body


def _cleanup_freights(ids: list[int]) -> None:
    db: Session = SessionLocal()
    try:
        for fid in ids:
            row = db.get(VisitorFreight, fid)
            if row:
                db.execute(delete(VisitorAccessLog).where(VisitorAccessLog.credential_no == row.freight_no))
                db.delete(row)
        db.commit()
    finally:
        db.close()


# ---------------- 对外登记 / 查询 ----------------


def test_public_register_and_notify(client, admin_headers):
    """发货人登记 → HY 单号 + 令牌；接收人收到「货运车辆待接车」通知。"""
    receiver = _seeded_user_name("manager1")
    _reset_freight_limits()
    r = client.post("/api/v1/public/freight/register", json=_register_payload(receiver)).json()
    assert r["code"] == 0, r
    assert r["data"]["freightNo"].startswith("HY"), r
    assert r["data"]["token"] and r["data"]["status"] == "registered"

    # 接收人通知
    from app.modules.admin.models import Notify
    from app.modules.auth.models import User

    db: Session = SessionLocal()
    try:
        u = db.scalar(select(User).where(User.username == "manager1"))
        note = db.scalar(
            select(Notify).where(Notify.user_id == u.id, Notify.title == "货运车辆待接车")
        )
        assert note, "登记后应通知接收人"
        row = db.scalar(select(VisitorFreight).where(VisitorFreight.freight_no == r["data"]["freightNo"]))
        fid = row.id
    finally:
        db.close()
    try:
        # my?token 白名单出参：不回接收人 id / 司机证件 / public_token
        m = client.get("/api/v1/public/freight/my", params={"token": r["data"]["token"]}).json()
        assert m["code"] == 0, m
        assert set(m["data"]) == {
            "freightNo",
            "shipperCompany",
            "shipperName",
            "shipperPhone",
            "goodsName",
            "receiverName",
            "plateNo",
            "status",
            "statusText",
            "escortedAt",
            "leftAt",
            "createTime",
            "canCancel",
        }, set(m["data"])
        assert m["data"]["canCancel"] is True
    finally:
        _cleanup_freights([fid])


def test_public_register_unknown_receiver(client, admin_headers):
    """接收人不存在 → 98016（与访客被访人同口径）。"""
    _reset_freight_limits()
    r = client.post(
        "/api/v1/public/freight/register",
        json=_register_payload(f"不存在的人_{UUID}"),
    ).json()
    assert r["code"] == 98016, r


def test_public_lookup_and_cancel(client, admin_headers):
    """单号+手机号换令牌（错误手机号一律 98015 防枚举）→ 自助取消（仅接车前）。"""
    receiver = _seeded_user_name("manager1")
    _reset_freight_limits()
    r = client.post("/api/v1/public/freight/register", json=_register_payload(receiver)).json()
    assert r["code"] == 0, r
    no = r["data"]["freightNo"]
    db: Session = SessionLocal()
    try:
        fid = db.scalar(select(VisitorFreight).where(VisitorFreight.freight_no == no)).id
    finally:
        db.close()
    try:
        # 错误手机号 → 98015
        bad = client.post(
            "/api/v1/public/freight/lookup", json={"freightNo": no, "phone": "13000000000"}
        ).json()
        assert bad["code"] == 98015, bad
        # 正确 → 换令牌
        ok = client.post(
            "/api/v1/public/freight/lookup", json={"freightNo": no, "phone": "13900008888"}
        ).json()
        assert ok["code"] == 0 and ok["data"]["token"], ok
        # 自助取消
        c = client.post(
            "/api/v1/public/freight/cancel",
            params={"token": ok["data"]["token"]},
            json={"remark": "测试取消"},
        ).json()
        assert c["code"] == 0 and c["data"]["status"] == "cancelled", c
        # 已取消不能再取消
        c2 = client.post(
            "/api/v1/public/freight/cancel",
            params={"token": ok["data"]["token"]},
            json={},
        ).json()
        assert c2["code"] != 0, c2
    finally:
        _cleanup_freights([fid])


# ---------------- 内网门岗流程 ----------------


def test_freight_gate_flow(client, admin_headers):
    """登记 → 留存（证件+手机）→ 接车 → 离场；接车前未留存全 → 拒绝。"""
    receiver = _seeded_user_name("manager1")
    _reset_freight_limits()
    reg = client.post("/api/v1/public/freight/register", json=_register_payload(receiver)).json()
    assert reg["code"] == 0, reg
    no = reg["data"]["freightNo"]
    db: Session = SessionLocal()
    try:
        fid = db.scalar(select(VisitorFreight).where(VisitorFreight.freight_no == no)).id
    finally:
        db.close()
    try:
        # 未留存直接接车 → 拒绝
        e0 = client.post(f"/api/v1/visitor/freights/{fid}/escort", headers=admin_headers).json()
        assert e0["code"] != 0, e0

        # 门岗留存：证件 + 手机
        d = client.post(
            f"/api/v1/visitor/freights/{fid}/deposit",
            headers=admin_headers,
            json={
                "docType": "driver_license",
                "docNo": "340102199001011234",
                "docDeposited": True,
                "phoneDeposited": True,
            },
        ).json()
        assert d["code"] == 0, d
        assert d["data"]["docDeposited"] is True and d["data"]["docDepositedAt"]
        assert d["data"]["phoneDeposited"] is True
        # 证件号出参掩码
        assert "*" in d["data"]["docNo"], d

        # 接车 → escorted
        e = client.post(f"/api/v1/visitor/freights/{fid}/escort", headers=admin_headers).json()
        assert e["code"] == 0 and e["data"]["status"] == "escorted" and e["data"]["escortedAt"], e

        # 离场 → left（留存自动取回）
        lv = client.post(f"/api/v1/visitor/freights/{fid}/leave", headers=admin_headers).json()
        assert lv["code"] == 0 and lv["data"]["status"] == "left" and lv["data"]["leftAt"], lv
        assert lv["data"]["docDeposited"] is False and lv["data"]["phoneDeposited"] is False

        # 列表 + 计数
        lst = client.get("/api/v1/visitor/freights", headers=admin_headers, params={"q": no}).json()
        assert lst["code"] == 0 and lst["data"]["total"] >= 1
        counts = client.get("/api/v1/visitor/freights/counts", headers=admin_headers).json()
        assert counts["code"] == 0 and "registered" in counts["data"] and "all" in counts["data"]

        # 审计留痕：deposit / zone_enter / zone_leave 各至少一条
        db2: Session = SessionLocal()
        try:
            events = {
                r[0]
                for r in db2.execute(
                    select(VisitorAccessLog.event_type).where(VisitorAccessLog.credential_no == no)
                ).all()
            }
            assert {"deposit", "zone_enter", "zone_leave"} <= events, events
        finally:
            db2.close()
    finally:
        _cleanup_freights([fid])


def test_freight_cancel_after_escort_rejected(client, admin_headers):
    """接车后不可取消（内网与对外同口径）。"""
    receiver = _seeded_user_name("manager1")
    _reset_freight_limits()
    reg = client.post("/api/v1/public/freight/register", json=_register_payload(receiver)).json()
    no = reg["data"]["freightNo"]
    db: Session = SessionLocal()
    try:
        fid = db.scalar(select(VisitorFreight).where(VisitorFreight.freight_no == no)).id
    finally:
        db.close()
    try:
        client.post(
            f"/api/v1/visitor/freights/{fid}/deposit",
            headers=admin_headers,
            json={"docType": "idcard", "docNo": "340102199001011234", "docDeposited": True, "phoneDeposited": True},
        )
        client.post(f"/api/v1/visitor/freights/{fid}/escort", headers=admin_headers)
        c = client.post(f"/api/v1/visitor/freights/{fid}/cancel", headers=admin_headers, json={"remark": ""}).json()
        assert c["code"] != 0, c
    finally:
        _cleanup_freights([fid])


# ---------------- 0.88.1 修复回归 ----------------

def test_freight_deposit_requires_doc_and_idempotent(client, admin_headers):
    """留存证件必须登记类型 + 号码；重复保存不重置时间、不重复留痕；日志时间用本地时钟。"""
    from datetime import datetime

    receiver = _seeded_user_name("manager1")
    _reset_freight_limits()
    reg = client.post("/api/v1/public/freight/register", json=_register_payload(receiver)).json()
    assert reg["code"] == 0, reg
    no = reg["data"]["freightNo"]
    db: Session = SessionLocal()
    try:
        fid = db.scalar(select(VisitorFreight).where(VisitorFreight.freight_no == no)).id
    finally:
        db.close()
    payload = {
        "docType": "driver_license",
        "docNo": "340102199001011234",
        "docDeposited": True,
        "phoneDeposited": True,
    }
    try:
        # 清掉同号的历史留痕（单号计数器可能跨次运行回绕）
        db0 = SessionLocal()
        try:
            db0.execute(delete(VisitorAccessLog).where(VisitorAccessLog.credential_no == no))
            db0.commit()
        finally:
            db0.close()

        # 只开开关、不登记证件 → 拒绝
        bad = client.post(
            f"/api/v1/visitor/freights/{fid}/deposit",
            headers=admin_headers,
            json={"docDeposited": True, "phoneDeposited": True},
        ).json()
        assert bad["code"] != 0, bad

        ok = client.post(f"/api/v1/visitor/freights/{fid}/deposit", headers=admin_headers, json=payload).json()
        assert ok["code"] == 0, ok
        db = SessionLocal()
        try:
            first_at = db.get(VisitorFreight, fid).doc_deposited_at
            assert first_at is not None
        finally:
            db.close()

        # 再保存一次相同内容 → 保留时间不变、日志不增加（幂等）
        again = client.post(f"/api/v1/visitor/freights/{fid}/deposit", headers=admin_headers, json=payload).json()
        assert again["code"] == 0, again
        db = SessionLocal()
        try:
            assert db.get(VisitorFreight, fid).doc_deposited_at == first_at
            logs = db.scalars(
                select(VisitorAccessLog).where(VisitorAccessLog.credential_no == no)
            ).all()
            assert len(logs) == 2, [(x.detail, x.event_type) for x in logs]
            for log in logs:
                # 日志 happened_at 必须是应用本地时钟（否则部署环境 DB(UTC) 会差 8 小时）
                assert abs((log.happened_at - datetime.now()).total_seconds()) < 300, log.happened_at
        finally:
            db.close()

        e = client.post(f"/api/v1/visitor/freights/{fid}/escort", headers=admin_headers).json()
        assert e["code"] == 0 and e["data"]["status"] == "escorted", e
    finally:
        _cleanup_freights([fid])
