"""对外免登录访客自助预约 + 门岗看板（0.44.0，HTTP 黑盒）。

链路：微信里打开 `/v/apply`（**无任何账号**）→ 提交（手填被访人姓名，服务端校验）
→ 审批引擎把待办派给**被访人本人** → 被访人在线通过 → 自动下发通行凭证
→ 访客凭 `public_token` 看进度 / 二维码 / 取消 → 门岗看板看今天这批人并签到签离。

同时锁死对外边界：出参白名单（无内部 id / 审批意见 / 完整证件号）、被访人不存在与
重名的错误码、令牌与单号枚举防护、限流、取消必须**撤回审批实例**（被访人待办不能残留）。
"""

import uuid
from datetime import datetime, timedelta

from conftest import uscc_no

from app.core import response as R

UUID = uuid.uuid4().hex[:8]

#: 对外单据出参白名单 —— 多一个键就是泄露面
ALLOWED_MY_KEYS = {
    "visitNo",
    "visitorName",
    "visitorCompany",
    "visitorType",
    "idType",
    "idNo",
    "phone",
    "plateNo",
    "companionCount",
    "companionNames",
    "hostName",
    "hostDeptName",
    "purpose",
    "zoneNames",
    "planStart",
    "planEnd",
    "checkinAt",
    "checkoutAt",
    "status",
    "statusText",
    "credentialNo",
    "credentialStatus",
    "credentialValidFrom",
    "credentialValidTo",
    "createTime",
    "canCancel",
    "timeline",
}


# ---------------- 工具 ----------------



def _mk_zone(client, headers, *, security_level=1, need_nda=False) -> int:
    suf = uuid.uuid4().hex[:8]
    r = client.post(
        "/api/v1/visitor/zones",
        headers=headers,
        json={
            "code": f"VPZ{suf}",
            "name": f"自助区域_{suf}",
            "zone_type": "public",
            "security_level": security_level,
            "need_nda": need_nda,
            "status": "enabled",
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]["id"]


def _user(username: str):
    """读 `sys_user` 行（id / name / dept_name）。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        u = db.scalar(select(User).where(User.username == username, User.deleted == 0))
        assert u, f"找不到用户 {username}"
        return {"id": u.id, "name": u.name or u.username, "deptName": u.dept_name or ""}
    finally:
        db.close()


def _visit_by_no(visit_no: str):
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.visitor.models import VisitorVisit

    db = SessionLocal()
    try:
        return db.scalar(select(VisitorVisit).where(VisitorVisit.visit_no == visit_no, VisitorVisit.deleted == 0))
    finally:
        db.close()


def _instance_state(visit_id: int) -> dict:
    """审批实例状态 + 是否还有 pending 待办。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.visitor.models import VisitorVisit

    db = SessionLocal()
    try:
        v = db.get(VisitorVisit, visit_id)
        if not v or not v.flow_instance_id:
            return {"status": "", "pending": 0, "initiatorId": None}
        inst = db.get(ApprovalInstance, v.flow_instance_id)
        pending = db.scalars(
            select(ApprovalTask.id).where(
                ApprovalTask.instance_id == inst.id,
                ApprovalTask.status == "pending",
                ApprovalTask.deleted == 0,
            )
        ).all()
        return {"status": inst.status, "pending": len(pending), "initiatorId": inst.initiator_id}
    finally:
        db.close()


def _approve_visit_task(visit_id: int, action="approve", comment="同意"):
    """直接推进访客单的审批待办（被访人节点）。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.approval import service as approval
    from app.modules.approval.models import ApprovalInstance, ApprovalTask
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        target = None
        for t in db.scalars(
            select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)
        ).all():
            inst = db.get(ApprovalInstance, t.instance_id)
            if inst and inst.biz_type == "visitor_visit" and inst.biz_id == visit_id:
                target = t
                break
        assert target, f"访客单 {visit_id} 没有待办"
        user = db.get(User, target.assignee_id)
        if action == "approve":
            approval.approve(db, target.id, user, comment)
        else:
            approval.reject(db, target.id, user, comment)
        db.commit()
        return target.assignee_id
    finally:
        db.close()


def _payload(zone_ids: list[int], host_name: str, **kw) -> dict:
    now = datetime.now()
    start = kw.pop("plan_start", now + timedelta(hours=2))
    end = kw.pop("plan_end", start + timedelta(hours=1))
    body = {
        "visitorName": kw.pop("visitor_name", f"自助访客_{UUID}"),
        "phone": kw.pop("phone", "13900001111"),
        "visitorCompany": kw.pop("visitor_company", "合肥某某科技有限公司"),
        "visitorType": kw.pop("visitor_type", "customer"),
        "idType": kw.pop("id_type", "idcard"),
        "idNo": kw.pop("id_no", "340102199001011234"),
        "plateNo": kw.pop("plate_no", "皖A12345"),
        "companionCount": kw.pop("companion_count", 0),
        "companionNames": kw.pop("companion_names", ""),
        "hostName": host_name,
        "hostDept": kw.pop("host_dept", ""),
        "purpose": kw.pop("purpose", "项目对接"),
        "zoneIds": zone_ids,
        "planStart": start.strftime("%Y-%m-%d %H:%M:%S"),
        "planEnd": end.strftime("%Y-%m-%d %H:%M:%S"),
        "ndaSigned": kw.pop("nda_signed", False),
        "remark": kw.pop("remark", ""),
        "inviteToken": kw.pop("invite_token", ""),
    }
    body.update(kw)
    return body


def _apply(client, zone_ids, host_name, **kw):
    return client.post("/api/v1/public/visit/apply", json=_payload(zone_ids, host_name, **kw)).json()


def _reset_apply_limits() -> None:
    """清掉 `visit_apply` 的限流计数 —— 同一个用例里要连发多次提交时用。

    公开提交的限流是 **IP 5 次 + 手机号 3 次 / 10 分钟**（防员工存在性探测），
    一个用例里连发 5 次以上就会被自己的上一条断言挡掉。
    """
    from app.core.redis import get_redis

    r = get_redis()
    keys = list(r.scan_iter("rl:visit_apply:*", count=500))
    if keys:
        r.delete(*keys)


# ---------------- 公开选项 ----------------


def test_public_zones_and_company_suggest(client, admin_headers):
    """区域与单位联想免登录可读，且出参只有该给的键。"""
    zone_id = _mk_zone(client, admin_headers)
    z = client.get("/api/v1/public/visit/zones").json()
    assert z["code"] == 0, z
    ids = [i["id"] for i in z["data"]["items"]]
    assert zone_id in ids, z
    for item in z["data"]["items"]:
        # 厂区安防配置（needExtraApproval / needEscort / cameraControl）不对外
        assert set(item) == {"id", "name", "zoneType", "zoneTypeText", "securityLevel", "needNda"}, item

    suf = uuid.uuid4().hex[:8]
    c = client.post(
        "/api/v1/crm/customers",
        headers=admin_headers,
        json={"name": f"联想单位_{suf}", "tax_no": uscc_no(suf), "status": "enabled"},
    ).json()
    assert c["code"] == 0, c

    one = client.get("/api/v1/public/visit/companies", params={"q": suf[:1]}).json()
    assert one["code"] == 0, one
    assert one["data"]["items"] == [], one  # <2 字符不查库

    hit = client.get("/api/v1/public/visit/companies", params={"q": suf}).json()
    assert hit["code"] == 0, hit
    names = [i["name"] for i in hit["data"]["items"]]
    assert f"联想单位_{suf}" in names, hit
    for item in hit["data"]["items"]:
        assert set(item) == {"name"}, item  # 内部 options 的 taxNo / contactPhone 一个都不给


# ---------------- 提交 → 被访人审批 ----------------


def test_public_apply_creates_flow_and_todo(client, admin_headers):
    """免登录提交 → 单据进审批中 → 待办派给**被访人本人**；出参严格白名单。"""
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")

    r = _apply(client, [zone_id], host["name"])
    assert r["code"] == 0, r
    data = r["data"]
    assert data["visitNo"], data
    assert len(data["token"]) >= 32, data
    assert data["status"] == "approving", data

    visit = _visit_by_no(data["visitNo"])
    assert visit.source == "wechat", visit.source
    assert visit.public_token == data["token"]
    assert visit.host_user_id == host["id"]
    assert visit.status == "approving"
    assert visit.companion_count == 0
    assert visit.id_type == "idcard"

    state = _instance_state(visit.id)
    assert state["status"] == "running", state
    assert state["pending"] >= 1, state
    assert state["initiatorId"] == 0, state  # 外部发起人

    mine = client.get("/api/v1/public/visit/my", params={"token": data["token"]}).json()
    assert mine["code"] == 0, mine
    my = mine["data"]
    assert set(my) <= ALLOWED_MY_KEYS, set(my) - ALLOWED_MY_KEYS
    for leaked in ("id", "flowInstanceId", "hostUserId", "customerId", "remark", "escortNames", "code"):
        assert leaked not in my, leaked
    assert "*" in my["idNo"], my["idNo"]  # 证件号必须掩码
    assert my["idNo"] != "340102199001011234"
    assert my["canCancel"] is True
    assert my["zoneNames"], my
    for node in my["timeline"]:
        assert set(node) == {"action", "nodeName", "at"}, node  # 审批意见不外泄


def test_public_apply_rejects_bad_input(client, admin_headers):
    """格式类校验一律 10001，被访人不存在 98016，区域不可申请 98002。"""
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    now = datetime.now()

    bad_phone = _apply(client, [zone_id], host["name"], phone="12345")
    assert bad_phone["code"] == R.GENERIC_PARAM, bad_phone

    _reset_apply_limits()
    reversed_time = _apply(
        client, [zone_id], host["name"], plan_start=now + timedelta(hours=3), plan_end=now + timedelta(hours=2)
    )
    assert reversed_time["code"] == R.GENERIC_PARAM, reversed_time

    _reset_apply_limits()
    too_long = _apply(
        client, [zone_id], host["name"], plan_start=now + timedelta(hours=2), plan_end=now + timedelta(hours=20)
    )
    assert too_long["code"] == R.GENERIC_PARAM, too_long

    _reset_apply_limits()
    past = _apply(client, [zone_id], host["name"], plan_start=now - timedelta(days=1))
    assert past["code"] == R.GENERIC_PARAM, past

    _reset_apply_limits()
    too_many = _apply(client, [zone_id], host["name"], companion_count=21)
    assert too_many["code"] == R.GENERIC_PARAM, too_many

    _reset_apply_limits()
    no_zone = _apply(client, [], host["name"])
    assert no_zone["code"] == R.GENERIC_PARAM, no_zone

    _reset_apply_limits()
    ghost_zone = _apply(client, [99999999], host["name"])
    assert ghost_zone["code"] == R.VISITOR_ZONE_NOT_FOUND, ghost_zone

    _reset_apply_limits()
    unknown_host = _apply(client, [zone_id], f"查无此人_{UUID}")
    assert unknown_host["code"] == R.VISITOR_HOST_NOT_FOUND, unknown_host
    # 探测面：错误文案与响应体里不能出现任何员工信息
    assert "manager" not in str(unknown_host).lower(), unknown_host


def test_public_apply_nda_zone_requires_signature(client, admin_headers):
    """需要保密协议的区域，公开侧必须先勾选（与门户同口径 98007）。"""
    zone_id = _mk_zone(client, admin_headers, security_level=3, need_nda=True)
    host = _user("manager1")
    blocked = _apply(client, [zone_id], host["name"])
    assert blocked["code"] == R.VISITOR_NDA_REQUIRED, blocked
    ok = _apply(client, [zone_id], host["name"], nda_signed=True)
    assert ok["code"] == 0, ok


def test_public_apply_ambiguous_host(client, admin_headers):
    """同名被访人：不给部门 98017；给了部门精确命中。"""
    zone_id = _mk_zone(client, admin_headers)
    shared = f"同名员工_{UUID}"
    usernames = []
    for i in (1, 2):
        uname = f"vp_same{i}_{UUID}"
        r = client.post(
            "/api/v1/admin/users",
            headers=admin_headers,
            json={"username": uname, "password": f"Vp#{UUID}Aa1", "name": shared, "status": "enabled"},
        ).json()
        assert r["code"] == 0, r
        usernames.append(uname)

    # 部门名直接落到账号侧（两人都没有真实部门，只为消歧）
    from app.core.db import SessionLocal
    from app.modules.auth.models import User

    db = SessionLocal()
    try:
        for uname, dept in zip(usernames, (f"一部_{UUID}", f"二部_{UUID}"), strict=True):
            u = db.query(User).filter(User.username == uname).one()
            u.dept_name = dept
        db.commit()
    finally:
        db.close()

    ambiguous = _apply(client, [zone_id], shared)
    assert ambiguous["code"] == R.VISITOR_HOST_AMBIGUOUS, ambiguous

    dept = _user(usernames[0])["deptName"]
    ok = _apply(client, [zone_id], shared, host_dept=dept)
    assert ok["code"] == 0, ok
    visit = _visit_by_no(ok["data"]["visitNo"])
    assert visit.host_user_id == _user(usernames[0])["id"], visit.host_user_id


# ---------------- 邀请链接 ----------------


def test_invite_link_prefills_and_locks_host(client, admin_headers):
    """员工邀请链接：公开侧只回姓名/部门；提交时忽略手填姓名，来源记 invite。"""
    zone_id = _mk_zone(client, admin_headers)
    inv = client.post("/api/v1/visitor/invites", headers=admin_headers).json()
    assert inv["code"] == 0, inv
    assert "/v/apply?invite=" in inv["data"]["url"], inv
    token = inv["data"]["url"].split("invite=", 1)[1]

    info = client.get("/api/v1/public/visit/invite", params={"token": token}).json()
    assert info["code"] == 0, info
    assert set(info["data"]) == {"hostName", "hostDeptName"}, info

    r = _apply(client, [zone_id], f"随便填的名字_{UUID}", invite_token=token)
    assert r["code"] == 0, r
    visit = _visit_by_no(r["data"]["visitNo"])
    assert visit.source == "invite", visit.source
    assert visit.host_user_id == _user("admin")["id"], visit.host_user_id

    tampered = client.get("/api/v1/public/visit/invite", params={"token": token + "x"}).json()
    assert tampered["code"] == R.VISITOR_INVITE_INVALID, tampered
    bad_apply = _apply(client, [zone_id], "张三", invite_token="1.1.deadbeef")
    assert bad_apply["code"] == R.VISITOR_INVITE_INVALID, bad_apply


# ---------------- 查询 / 取消 ----------------


def test_lookup_and_cancel_withdraws_flow(client, admin_headers):
    """凭单号 + 手机号换令牌；取消后**审批实例必须撤回**（被访人待办不能残留）。"""
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    r = _apply(client, [zone_id], host["name"], phone="13900002222")
    assert r["code"] == 0, r
    visit_no = r["data"]["visitNo"]
    visit = _visit_by_no(visit_no)

    wrong = client.post(
        "/api/v1/public/visit/lookup", json={"visitNo": visit_no, "phone": "13900009999"}
    ).json()
    assert wrong["code"] == R.VISITOR_PUBLIC_TOKEN_INVALID, wrong
    ghost = client.post(
        "/api/v1/public/visit/lookup", json={"visitNo": f"DJ{UUID}", "phone": "13900002222"}
    ).json()
    # 单号不存在与手机号不符必须同一个错误（防单号枚举）
    assert ghost["code"] == R.VISITOR_PUBLIC_TOKEN_INVALID, ghost

    ok = client.post("/api/v1/public/visit/lookup", json={"visitNo": visit_no, "phone": "13900002222"}).json()
    assert ok["code"] == 0, ok
    assert ok["data"]["token"] == r["data"]["token"], ok

    c = client.post(
        "/api/v1/public/visit/cancel",
        params={"token": r["data"]["token"]},
        json={"remark": "临时有事"},
    ).json()
    assert c["code"] == 0, c
    assert c["data"]["status"] == "cancelled", c

    db_visit = _visit_by_no(visit_no)
    assert db_visit.status == "cancelled"
    state = _instance_state(visit.id)
    assert state["status"] == "withdrawn", state
    assert state["pending"] == 0, state

    again = client.post(
        "/api/v1/public/visit/cancel", params={"token": r["data"]["token"]}, json={"remark": ""}
    ).json()
    assert again["code"] == R.VISITOR_INVALID_STATE, again

    bad_token = client.get("/api/v1/public/visit/my", params={"token": "not-a-token"}).json()
    assert bad_token["code"] == R.VISITOR_PUBLIC_TOKEN_INVALID, bad_token


def test_cancel_rejected_after_approval_and_qr_issued(client, admin_headers):
    """被访人通过 → 下发凭证 → 二维码是裸 SVG；已通过的单不能再自助取消。"""
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    r = _apply(client, [zone_id], host["name"], phone="13900003333")
    assert r["code"] == 0, r
    token = r["data"]["token"]
    visit = _visit_by_no(r["data"]["visitNo"])

    no_cred = client.get("/api/v1/public/visit/qr", params={"token": token}).json()
    assert no_cred["code"] == R.VISITOR_CREDENTIAL_INVALID, no_cred

    assignee = _approve_visit_task(visit.id)
    assert assignee == host["id"], assignee  # 待办确实派给被访人本人

    mine = client.get("/api/v1/public/visit/my", params={"token": token}).json()
    assert mine["code"] == 0, mine
    assert mine["data"]["status"] == "approved", mine
    assert mine["data"]["credentialNo"], mine
    assert mine["data"]["canCancel"] is False, mine

    resp = client.get("/api/v1/public/visit/qr", params={"token": token})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("image/svg+xml"), resp.headers
    assert "<svg" in resp.text  # 不是 JSON 信封

    c = client.post("/api/v1/public/visit/cancel", params={"token": token}, json={"remark": ""}).json()
    assert c["code"] == R.VISITOR_INVALID_STATE, c


def test_internal_visit_token_cancel_withdraws_internal_initiated_flow(client, admin_headers):
    """回归：内部员工代客录入并提交审批的单，访客凭令牌取消**也要能撤回实例**。

    `engine.withdraw` 的发起人校验此前会把这类单挡成 403（既取消不了，又泄露内部账号 id）。
    """
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    now = datetime.now()
    created = client.post(
        "/api/v1/visitor/visits",
        headers=admin_headers,
        json={
            "visitor_name": f"代录访客_{UUID}",
            "visitor_company": "代录单位",
            "phone": "13900004444",
            "host_user_id": host["id"],
            "host_name": host["name"],
            "purpose": "内部代录",
            "zone_ids": str(zone_id),
            "plan_start": (now + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
            "plan_end": (now + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"),
        },
    ).json()
    assert created["code"] == 0, created
    vid = created["data"]["id"]
    visit_no = created["data"]["visitNo"]

    submitted = client.post(f"/api/v1/visitor/visits/{vid}/submit", headers=admin_headers).json()
    assert submitted["code"] == 0, submitted
    state = _instance_state(vid)
    assert state["status"] == "running", state
    assert state["initiatorId"] == _user("admin")["id"], state  # 发起人是**真实内部账号**

    looked = client.post(
        "/api/v1/public/visit/lookup", json={"visitNo": visit_no, "phone": "13900004444"}
    ).json()
    assert looked["code"] == 0, looked
    assert looked["data"]["token"], looked  # 存量单据就地补令牌

    c = client.post(
        "/api/v1/public/visit/cancel", params={"token": looked["data"]["token"]}, json={"remark": "改期"}
    ).json()
    assert c["code"] == 0, c
    after = _instance_state(vid)
    assert after["status"] == "withdrawn", after
    assert after["pending"] == 0, after


# ---------------- 门岗看板 ----------------


def test_guard_board_requires_perm_and_lists_visits(client, admin_headers, manager_headers):
    """门岗看板要 `visitor:guard:view`；出参是门岗口径（无审批信息 / 无 remark）。"""
    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    r = _apply(client, [zone_id], host["name"], phone="13900005555")
    assert r["code"] == 0, r
    visit = _visit_by_no(r["data"]["visitNo"])

    anon = client.get("/api/v1/visitor/guard/board")
    assert anon.status_code in (401, 403), anon.text

    denied = client.get("/api/v1/visitor/guard/board", headers=manager_headers)
    assert denied.status_code == 403, denied.text

    board = client.get("/api/v1/visitor/guard/board", headers=admin_headers, params={"scope": "all"}).json()
    assert board["code"] == 0, board
    item = next(i for i in board["data"]["items"] if i["id"] == visit.id)
    assert item["visitNo"] == visit.visit_no
    assert item["status"] == "approving", item
    assert item["zoneNames"], item
    for leaked in ("remark", "flowInstanceId", "idNo", "hostUserId", "customerId"):
        assert leaked not in item, leaked
    counts = board["data"]["counts"]
    assert counts["all"] == len(board["data"]["items"]) or counts["all"] >= 1, counts
    assert counts.get("approving", 0) >= 1, counts

    filtered = client.get(
        "/api/v1/visitor/guard/board", headers=admin_headers, params={"scope": "all", "status": "left"}
    ).json()
    assert filtered["code"] == 0, filtered
    assert all(i["status"] == "left" for i in filtered["data"]["items"]), filtered

    bad_date = client.get(
        "/api/v1/visitor/guard/board", headers=admin_headers, params={"date": "2026-13-45"}
    ).json()
    assert bad_date["code"] == R.GENERIC_PARAM, bad_date


# ---------------- 限流 / 审计 ----------------


def test_apply_is_rate_limited(client, admin_headers):
    """同手机号连发：第 4 次必须被限流（账号维 3 次/10 分钟），且**不落库**。"""
    zone_id = _mk_zone(client, admin_headers)
    for _ in range(3):
        r = _apply(client, [zone_id], f"不存在_{UUID}", phone="13900006666")
        assert r["code"] == R.VISITOR_HOST_NOT_FOUND, r

    resp = client.post(
        "/api/v1/public/visit/apply",
        json=_payload([zone_id], f"不存在_{UUID}", phone="13900006666"),
    )
    body = resp.json()
    assert resp.status_code == 429 or body.get("code") == R.AUTH_RATE_LIMITED, body


def test_audit_detail_has_no_pii(client, admin_headers):
    """审计留痕但 detail 不含手机号 / 证件号（审计表长期留存）。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.admin.models import AuditLog

    zone_id = _mk_zone(client, admin_headers)
    host = _user("manager1")
    r = _apply(client, [zone_id], host["name"], phone="13900007777", id_no="340102199001015678")
    assert r["code"] == 0, r
    visit = _visit_by_no(r["data"]["visitNo"])

    db = SessionLocal()
    try:
        row = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "visit_public_apply",
                AuditLog.biz_type == "visitor_visit",
                AuditLog.biz_id == visit.id,
            )
        )
        assert row is not None, "缺少 visit_public_apply 审计"
        detail = str(row.detail or "")
        assert "13900007777" not in detail, detail
        assert "340102199001015678" not in detail, detail
        assert r["data"]["token"] not in detail, detail  # 令牌是 bearer，不能进审计
    finally:
        db.close()
