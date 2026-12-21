"""0.85.0 门岗流程数字化：预约人资格（按角色）/ 门岗手续 / 扫码签到 / 签入通知。

数据一律带 uuid 后缀、用完即删（测试库 bizsys_test 跨次运行残留）。
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.admin.models import Notify, Role, UserRole
from app.modules.auth.models import User
from app.modules.visitor.models import VisitorAccessLog, VisitorAlert, VisitorCredential, VisitorVisit

UUID = uuid.uuid4().hex[:8]


# ---------------- 工具 ----------------


def _mk_zone(client, headers) -> int:
    suf = uuid.uuid4().hex[:8]
    r = client.post(
        "/api/v1/visitor/zones",
        headers=headers,
        json={
            "code": f"FDZ{suf}",
            "name": f"门岗测试区_{suf}",
            "zone_type": "public",
            "security_level": 1,
            "status": "enabled",
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]["id"]


def _mk_booker(scope: str | None) -> dict:
    """直接建用户（可选挂一个指定预约资格的角色），返回 {id, name, role_id}。

    密码不可用 —— 本组测试不登录该账号，只当被访人/预约人用。
    """
    suf = uuid.uuid4().hex[:8]
    db: Session = SessionLocal()
    try:
        user = User(username=f"fdbook{suf}", password_hash="!invalid", name=f"门岗测试员{suf}", status="enabled")
        db.add(user)
        db.flush()
        role_id = 0
        if scope is not None:
            role = Role(code=f"fd_book_{suf}", name=f"门岗预约测试_{suf}", status="enabled", visit_book_scope=scope)
            db.add(role)
            db.flush()
            role_id = role.id
            db.add(UserRole(user_id=user.id, role_id=role.id))
        db.commit()
        return {"id": user.id, "name": user.name, "role_id": role_id}
    finally:
        db.close()


def _cleanup_booker(booker: dict) -> None:
    db: Session = SessionLocal()
    try:
        db.execute(delete(UserRole).where(UserRole.user_id == booker["id"]))
        db.delete(db.get(User, booker["id"]))
        if booker["role_id"]:
            db.delete(db.get(Role, booker["role_id"]))
        db.commit()
    finally:
        db.close()


def _reset_apply_limits() -> None:
    """清掉 `visit_apply` 的限流计数（IP 5 + 手机号 3 / 10 分钟）—— 多个用例连发提交时用。"""
    from app.core.redis import get_redis

    r = get_redis()
    keys = list(r.scan_iter("rl:visit_apply:*", count=500))
    if keys:
        r.delete(*keys)


def _apply_payload(zone_id: int, host_name: str, **kw) -> dict:
    now = datetime.now()
    start = kw.pop("plan_start", now + timedelta(hours=2))
    body = {
        "visitorName": kw.pop("visitor_name", f"门岗访客_{UUID}"),
        "phone": kw.pop("phone", "13900002222"),
        "visitorCompany": "合肥门岗测试科技有限公司",
        "visitorType": "customer",
        "idType": "idcard",
        "idNo": "340102199001011234",
        "plateNo": kw.pop("plate_no", ""),
        "companionCount": 0,
        "companionNames": "",
        "hostName": host_name,
        "hostDept": "",
        "purpose": "门岗流程测试",
        "zoneIds": [zone_id],
        "planStart": start.strftime("%Y-%m-%d %H:%M:%S"),
        "planEnd": (start + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
        "ndaSigned": False,
        "remark": "",
        "inviteToken": "",
    }
    body.update(kw)
    return body


def _cleanup_visits_by_no(nos: list[str]) -> None:
    db: Session = SessionLocal()
    try:
        rows = db.scalars(select(VisitorVisit).where(VisitorVisit.visit_no.in_(nos))).all()
        for v in rows:
            db.execute(delete(VisitorAccessLog).where(VisitorAccessLog.visit_id == v.id))
            db.execute(delete(VisitorAlert).where(VisitorAlert.visit_id == v.id))
            db.execute(delete(VisitorCredential).where(VisitorCredential.visit_id == v.id))
            db.delete(v)
        db.commit()
    finally:
        db.close()


def _mk_approved_visit(client, headers, zone_id: int, host_id: int, host_name: str, *, plate: str = "") -> dict:
    """内网建单 + 直接置 approved（门岗手续测试不走审批引擎）。"""
    start = datetime.now() + timedelta(minutes=30)
    r = client.post(
        "/api/v1/visitor/visits",
        headers=headers,
        json={
            "visitorName": f"门岗访客_{UUID}_{uuid.uuid4().hex[:4]}",
            "visitorCompany": "合肥门岗测试科技有限公司",
            "visitorType": "customer",
            "phone": "13900003333",
            "plateNo": plate,
            "hostUserId": host_id,
            "hostName": host_name,
            "purpose": "门岗流程测试",
            "source": "onsite",
            "zoneIds": str(zone_id),
            "planStart": start.strftime("%Y-%m-%d %H:%M:%S"),
            "planEnd": (start + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
        },
    ).json()
    assert r["code"] == 0, r
    visit = r["data"]
    db: Session = SessionLocal()
    try:
        row = db.get(VisitorVisit, visit["id"])
        assert row
        row.status = "approved"
        db.commit()
    finally:
        db.close()
    return visit


def _mk_credential(vid: int, code: str) -> None:
    db: Session = SessionLocal()
    try:
        visit = db.get(VisitorVisit, vid)
        assert visit
        cred = VisitorCredential(
            credential_no=f"FD{UUID}",
            visit_id=vid,
            visitor_name=visit.visitor_name,
            credential_type="qrcode",
            zone_ids=visit.zone_ids,
            valid_from=datetime.now() - timedelta(minutes=5),
            valid_to=datetime.now() + timedelta(hours=2),
            status="issued",
            code=code,
        )
        db.add(cred)
        db.flush()
        visit.credential_id = cred.id
        visit.credential_no = cred.credential_no
        db.commit()
    finally:
        db.close()


# ---------------- 预约人资格（按角色） ----------------


def test_book_scope_no_vehicle_blocks_plate_application(client, admin_headers):
    """no_vehicle 角色：开车访客预约被拒（98019），非开车访客放行。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker("no_vehicle")
    visit_no = ""
    try:
        _reset_apply_limits()
        r = client.post(
            "/api/v1/public/visit/apply", json=_apply_payload(zone_id, booker["name"], plate_no="皖B88888")
        ).json()
        assert r["code"] == 98019, r
        # 非开车访客 → 放行
        r2 = client.post("/api/v1/public/visit/apply", json=_apply_payload(zone_id, booker["name"])).json()
        assert r2["code"] == 0, r2
        visit_no = r2["data"]["visitNo"]
    finally:
        _cleanup_booker(booker)
        if visit_no:
            _cleanup_visits_by_no([visit_no])


def test_book_scope_none_blocks_everything(client, admin_headers):
    """none 角色：任何预约都拒绝。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker("none")
    try:
        _reset_apply_limits()
        r = client.post("/api/v1/public/visit/apply", json=_apply_payload(zone_id, booker["name"])).json()
        assert r["code"] == 98019, r
    finally:
        _cleanup_booker(booker)


def test_user_without_role_falls_back_to_all(client, admin_headers):
    """存量行为不变：无角色用户（policy 回落 all）照常可约（含开车）。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker(None)  # 不挂任何角色
    visit_no = ""
    try:
        _reset_apply_limits()
        r = client.post(
            "/api/v1/public/visit/apply", json=_apply_payload(zone_id, booker["name"], plate_no="皖C66666")
        ).json()
        assert r["code"] == 0, r
        visit_no = r["data"]["visitNo"]
    finally:
        _cleanup_booker(booker)
        if visit_no:
            _cleanup_visits_by_no([visit_no])


# ---------------- 门岗手续 ----------------


def test_frontdesk_deposit_and_card_flow(client, admin_headers):
    """证件/手机寄存 → 发卡 → 重复发卡拒绝 → 签离（卡未还预警）→ 回收卡 → 重复回收拒绝。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker("all")
    try:
        visit = _mk_approved_visit(client, admin_headers, zone_id, booker["id"], booker["name"])
        vid = visit["id"]
        try:
            # 1. 证件 + 手机寄存
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk",
                headers=admin_headers,
                json={"idDeposit": True, "phoneDeposit": True},
            ).json()
            assert r["code"] == 0, r
            assert r["data"]["idDeposit"] is True and r["data"]["idDepositedAt"]
            assert r["data"]["phoneDeposit"] is True

            # 2. 发卡
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk", headers=admin_headers, json={"cardNo": f"CARD-{UUID}"}
            ).json()
            assert r["code"] == 0, r
            assert r["data"]["cardNo"] == f"CARD-{UUID}" and r["data"]["cardIssuedAt"]

            # 3. 未回收前再发卡 → 拒绝
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk", headers=admin_headers, json={"cardNo": "CARD-OTHER"}
            ).json()
            assert r["code"] != 0, r

            # 4. 签到 → 签离（卡未归还 → 低级别预警，签离本身成功）
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/checkin", headers=admin_headers, json={"method": "manual"}
            ).json()
            assert r["code"] == 0, r
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/checkout", headers=admin_headers, json={"method": "manual"}
            ).json()
            assert r["code"] == 0, r
            assert r["data"]["status"] == "left"

            # 5. 回收卡（签离后补还也允许）
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk", headers=admin_headers, json={"cardReturn": True}
            ).json()
            assert r["code"] == 0, r
            assert r["data"]["cardReturnedAt"]

            # 6. 重复回收 → 拒绝
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk", headers=admin_headers, json={"cardReturn": True}
            ).json()
            assert r["code"] != 0, r

            # 预警里有「访客卡未归还」（低级别）
            db: Session = SessionLocal()
            try:
                alert = db.scalar(select(VisitorAlert).where(VisitorAlert.visit_id == vid, VisitorAlert.level == "low"))
                assert alert and "访客卡未归还" in alert.message
            finally:
                db.close()
        finally:
            _cleanup_visits_by_no([visit["visitNo"]])
    finally:
        _cleanup_booker(booker)


# ---------------- 扫码签到 ----------------


def test_credential_payload_parsing():
    """二维码载荷解析：短链 / 裸凭证码 / 带多余参数。"""
    from app.modules.visitor import service as vsvc

    code = f"SCANCODE{UUID}"
    assert vsvc.credential_code_from_payload(code) == code
    assert vsvc.credential_code_from_payload(f"https://x.example/portal/visits/9/pass?code={code}") == code
    assert vsvc.credential_code_from_payload(f"https://x.example/p?code={code}&t=1") == code
    assert vsvc.credential_code_from_payload("  ") == ""


def test_scan_checkin_with_url_payload(client, admin_headers):
    """扫码签到：二维码短链载荷 → 解析凭证码 → 签到成功 + 通知预约人。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker("all")
    try:
        visit = _mk_approved_visit(client, admin_headers, zone_id, booker["id"], booker["name"])
        vid = visit["id"]
        code = f"SCANCODE{UUID}"
        _mk_credential(vid, code)
        try:
            payload = f"https://portal.example.com/portal/visits/{vid}/pass?code={code}"
            r = client.post(
                "/api/v1/visitor/guard/scan-checkin", headers=admin_headers, json={"payload": payload}
            ).json()
            assert r["code"] == 0, r
            assert r["data"]["status"] == "visiting" and r["data"]["checkinAt"]

            # 预约人收到「访客已到提醒」（签入即通知下楼接待）
            db: Session = SessionLocal()
            try:
                note = db.scalar(
                    select(Notify).where(Notify.user_id == booker["id"], Notify.title == "访客已到提醒")
                )
                assert note, "签入后应通知预约人下楼接待"
            finally:
                db.close()
        finally:
            _cleanup_visits_by_no([visit["visitNo"]])
    finally:
        _cleanup_booker(booker)


def test_scan_checkin_unknown_code(client, admin_headers):
    """未知二维码 → 98006。"""
    r = client.post(
        "/api/v1/visitor/guard/scan-checkin",
        headers=admin_headers,
        json={"payload": "https://portal.example.com/portal/visits/1/pass?code=NOPE_NOT_EXIST"},
    ).json()
    assert r["code"] == 98006, r


# ---------------- 0.88.1 修复回归 ----------------


def test_frontdesk_clear_deposit_after_checkout(client, admin_headers):
    """签离（left）后仍可补记证件 / 手机取回（签离不清寄存标志，否则永久卡住）。"""
    zone_id = _mk_zone(client, admin_headers)
    booker = _mk_booker("all")
    try:
        visit = _mk_approved_visit(client, admin_headers, zone_id, booker["id"], booker["name"])
        vid = visit["id"]
        try:
            r = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk",
                headers=admin_headers,
                json={"idDeposit": True, "phoneDeposit": True},
            ).json()
            assert r["code"] == 0 and r["data"]["idDeposit"] and r["data"]["phoneDeposit"], r

            client.post(f"/api/v1/visitor/visits/{vid}/checkin", headers=admin_headers, json={"method": "manual"})
            out = client.post(
                f"/api/v1/visitor/visits/{vid}/checkout", headers=admin_headers, json={"method": "manual"}
            ).json()
            assert out["code"] == 0 and out["data"]["status"] == "left", out

            # 签离后补记取回 → 允许且状态清空
            r2 = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk",
                headers=admin_headers,
                json={"idDeposit": False, "phoneDeposit": False},
            ).json()
            assert r2["code"] == 0, r2
            assert r2["data"]["idDeposit"] is False and r2["data"]["phoneDeposit"] is False

            # 签离后不允许再次「寄存」
            r3 = client.post(
                f"/api/v1/visitor/visits/{vid}/frontdesk",
                headers=admin_headers,
                json={"idDeposit": True},
            ).json()
            assert r3["code"] != 0, r3
        finally:
            _cleanup_visits_by_no([visit["visitNo"]])
    finally:
        _cleanup_booker(booker)
