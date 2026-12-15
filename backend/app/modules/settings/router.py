"""系统设置路由：/admin/settings（管理）+ /public（免登录品牌信息/Logo）。"""

import secrets

from fastapi import APIRouter, Depends, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.route import EnvelopeRoute
from app.core.upload import read_upload_limited
from app.modules.auth.models import User
from app.modules.auth.service import mask_email, mask_mobile
from app.modules.settings import automation, email_login, notify, sso
from app.modules.settings import service as svc
from app.modules.settings.schemas import AutomationIn, EmailLoginIn, MessagingTestIn, SettingsIn, SsoIn

router = APIRouter(prefix="/admin", tags=["admin-settings"], route_class=EnvelopeRoute)
public_router = APIRouter(prefix="/public", tags=["public"], route_class=EnvelopeRoute)


@router.get("/settings")
def get_settings(
    _: User = Depends(require_perm("admin:setting:list")),
    db: Session = Depends(get_db),
):
    return svc.settings_out(db)


@router.put("/settings")
def put_settings(
    body: SettingsIn,
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    out = svc.update_settings(db, body, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="settings_update",
        detail={"siteName": out["siteName"], "wecomEnabled": out["wecom"]["enabled"]},
    )
    db.commit()
    return out


@router.get("/automation")
def get_automation(
    _: User = Depends(require_perm("admin:automation:list")),
    db: Session = Depends(get_db),
):
    """流程与事件开关面板（F5）。"""
    return automation.automation_out(db)


@router.put("/automation")
def put_automation(
    body: AutomationIn,
    current: User = Depends(require_perm("admin:automation:edit")),
    db: Session = Depends(get_db),
):
    """保存流程与事件开关（F5）。开关写入 sys_config，即时生效。"""
    out = automation.update_automation(db, body, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="automation_update",
        detail={"flows": len(body.flows or []), "events": len(body.events or [])},
    )
    db.commit()
    return out


@router.get("/email-login")
def get_email_login(
    _: User = Depends(require_perm("admin:email_login:list")),
    db: Session = Depends(get_db),
):
    """邮箱验证码登录 + 域名白名单自动注册配置（B14）。"""
    return email_login.out(db)


@router.put("/email-login")
def put_email_login(
    body: EmailLoginIn,
    current: User = Depends(require_perm("admin:email_login:edit")),
    db: Session = Depends(get_db),
):
    """保存邮箱验证码登录配置：写入 sys_config 即时生效。"""
    out = email_login.update(db, body, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="email_login_update",
        detail={"enabled": out["enabled"], "autoRegister": out["autoRegister"], "domains": out["domains"]},
    )
    db.commit()
    return out


@router.get("/sso")
def get_sso(
    _: User = Depends(require_perm("admin:setting:list")),
    db: Session = Depends(get_db),
):
    """SSO 联合认证配置（bizSys → MeetingRoom，单向票据 SSO）。"""
    return sso.out(db)


@router.put("/sso")
def put_sso(
    body: SsoIn,
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    """保存 SSO 联合认证配置：写入 sys_config 即时生效。凭证不在这里 —— 走 API Key 管理页。"""
    out = sso.update(db, body, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="sso_settings_update",
        detail={"enabled": out["enabled"], "baseUrl": out["baseUrl"], "ticketTtl": out["ticketTtl"]},
    )
    db.commit()
    return out


@router.post("/settings/logo")
def upload_logo(
    file: UploadFile,
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    logo_url = svc.save_logo(
        db, file.filename or "", read_upload_limited(file, svc.LOGO_MAX_BYTES), current.id
    )
    audit(db, user_id=current.id, module="admin", action="settings_logo", detail={"file": file.filename})
    db.commit()
    return {"logoUrl": logo_url}


@router.post("/settings/favicon")
def upload_favicon(
    file: UploadFile,
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    favicon_url = svc.save_favicon(
        db, file.filename or "", read_upload_limited(file, svc.FAVICON_MAX_BYTES), current.id
    )
    audit(db, user_id=current.id, module="admin", action="settings_favicon", detail={"file": file.filename})
    db.commit()
    return {"faviconUrl": favicon_url}


@router.delete("/settings/favicon")
def delete_favicon(
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    svc.clear_favicon(db, current.id)
    audit(db, user_id=current.id, module="admin", action="settings_favicon_clear")
    db.commit()
    return {"faviconUrl": ""}


@router.post("/settings/messaging/test")
def test_messaging(
    body: MessagingTestIn,
    current: User = Depends(require_perm("admin:setting:edit")),
    db: Session = Depends(get_db),
):
    """消息通道测试发送：按当前配置走真实通道；未配置时非生产降级为调试通道。"""
    code = f"{secrets.randbelow(1000000):06d}"
    if body.channel == "sms":
        mode = notify.send_sms(db, body.target.strip(), code)
        masked = mask_mobile(body.target.strip())
    else:
        mode = notify.send_login_code_email(db, body.target.strip(), code)
        masked = mask_email(body.target.strip())
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="settings_messaging_test",
        detail={"channel": body.channel, "target": masked, "mode": mode},
    )
    db.commit()
    out: dict = {"sent": True, "mode": mode}
    if settings.is_dev:
        out["debugCode"] = code  # 仅非生产环境回显
    return out


@public_router.get("/branding")
def branding(db: Session = Depends(get_db)):
    """免登录：登录页/外壳品牌信息。"""
    return svc.branding_out(db)


@public_router.get("/logo")
def logo(request: Request, db: Session = Depends(get_db)):
    """免登录：Logo 文件流。"""
    dest, content_type = svc.logo_file(db)
    return Response(dest.read_bytes(), media_type=content_type, headers={"Cache-Control": "no-cache"})


@public_router.get("/favicon")
def favicon(request: Request, db: Session = Depends(get_db)):
    """免登录：Favicon 文件流。"""
    dest, content_type = svc.favicon_file(db)
    return Response(dest.read_bytes(), media_type=content_type, headers={"Cache-Control": "no-cache"})
