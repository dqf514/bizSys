"""反馈处理通知邮件（0.112.0）：

- 开发者回复（含 fix/plan 等触发 _notify_reporter 的回复）给提出者邮箱发邮件，含处理说明与 `/feedback/<id>` 链接；
- 内部备注（kind=internal）与提交人自己的补充回复不发邮件；
- 开关 `feedback.email_notify.enabled=false` 时不发；提出者无邮箱时不发；
- SMTP 异常不回滚/阻断反馈回复业务（strict=False 容错）。
"""

import uuid

from sqlalchemy import text

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import User
from app.modules.settings import service as settings_svc


def _new_reporter_with_email(email_prefix: str) -> tuple[int, str, str]:
    s = SessionLocal()
    try:
        tag = uuid.uuid4().hex[:6]
        email = f"{email_prefix}{tag}@hmvic.cn"
        u = User(
            username=f"fbe{tag}",
            name=f"邮件测试{tag}",
            email=email,
            password_hash=hash_password("FbeTest@12345"),
            status="enabled",
        )
        s.add(u)
        s.commit()
        return u.id, u.username, email
    finally:
        s.close()


def _login(client, username: str, password: str) -> dict:
    from app.core.redis import get_redis

    cid = client.get("/api/v1/auth/captcha").json()["data"]["captchaId"]
    code = get_redis().get(f"captcha:{cid}")
    r = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, "captchaId": cid, "captchaText": code},
    ).json()
    assert r["code"] == 0, r
    return {"Authorization": f"Bearer {r['data']['access_token']}"}


def test_feedback_reply_sends_email_and_respects_rules(client, admin_headers, monkeypatch):
    import app.modules.settings.notify as notify_mod

    sent: list[tuple[str, str, str]] = []

    def fake_send(db, to, subject, body):
        sent.append((to, subject, body))
        return "real"

    monkeypatch.setattr(notify_mod, "send_email", fake_send)
    uid, username, email = _new_reporter_with_email("fbnotify")
    r_headers = _login(client, username, "FbeTest@12345")

    s = SessionLocal()
    fid = 0
    try:
        create = client.post(
            "/api/v1/feedback/feedbacks",
            headers=r_headers,
            json={
                "category": "bug",
                "title": "邮件通知测试单",
                "content": "测试反馈邮件通知",
                "isPublic": True,
            },
        ).json()
        assert create["code"] == 0, create
        fid = create["data"]["id"]
        case_no = create["data"]["caseNo"]
        assert sent == [], "提交反馈本身不触发给提交者的处理邮件"

        # 开发者回复 → 发邮件
        r1 = client.post(
            f"/api/v1/feedback/feedbacks/{fid}/replies",
            headers=admin_headers,
            json={"kind": "comment", "content": "已定位原因，将在 0.112.0 修复"},
        ).json()
        assert r1["code"] == 0, r1
        assert len(sent) == 1
        to, subject, body = sent[0]
        assert to == email and case_no in subject
        assert "已定位原因" in body and f"/feedback/{fid}" in body

        # 内部备注 → 不发邮件
        r_int = client.post(
            f"/api/v1/feedback/feedbacks/{fid}/replies",
            headers=admin_headers,
            json={"kind": "internal", "content": "内部机密备注"},
        ).json()
        assert r_int["code"] == 0
        assert len(sent) == 1

        # 提交人自己补充 → 不发邮件给自己
        r_self = client.post(
            f"/api/v1/feedback/feedbacks/{fid}/replies",
            headers=r_headers,
            json={"kind": "comment", "content": "补充一句"},
        ).json()
        assert r_self["code"] == 0
        assert len(sent) == 1

        # fix 推到 resolved → 邮件正文带状态「已处理」
        r_fix = client.post(
            f"/api/v1/feedback/feedbacks/{fid}/replies",
            headers=admin_headers,
            json={"kind": "fix", "content": "已修复", "nextStatus": "resolved"},
        ).json()
        assert r_fix["code"] == 0
        assert len(sent) == 2 and "已处理" in sent[1][2]

        # 关闭开关 → 不再发邮件
        settings_svc.set_value(s, settings_svc_value_key(), "false")
        s.commit()
        try:
            r_off = client.post(
                f"/api/v1/feedback/feedbacks/{fid}/replies",
                headers=admin_headers,
                json={"kind": "comment", "content": "开关关闭期间回复"},
            ).json()
            assert r_off["code"] == 0 and len(sent) == 2
        finally:
            settings_svc.set_value(s, settings_svc_value_key(), "true")
            s.commit()

        # SMTP 异常 → 反馈回复依然成功
        def boom(db, to, subject, body):
            raise RuntimeError("smtp down")

        monkeypatch.setattr(notify_mod, "send_email", boom)
        r_err = client.post(
            f"/api/v1/feedback/feedbacks/{fid}/replies",
            headers=admin_headers,
            json={"kind": "comment", "content": "SMTP 故障期间回复"},
        ).json()
        assert r_err["code"] == 0, "SMTP 故障绝不能阻断反馈回复"
    finally:
        s.rollback()
        try:
            settings_svc.set_value(s, settings_svc_value_key(), "true")
        except Exception:
            pass
        s.execute(text("DELETE FROM fb_reply WHERE feedback_id = :i"), {"i": fid})
        s.execute(text("DELETE FROM fb_feedback WHERE id = :i"), {"i": fid})
        s.execute(text("DELETE FROM sys_user WHERE id = :u"), {"u": uid})
        s.commit()
        s.close()


def settings_svc_value_key() -> str:
    from app.modules.feedback.service import KEY_EMAIL_NOTIFY_ENABLED

    return KEY_EMAIL_NOTIFY_ENABLED
