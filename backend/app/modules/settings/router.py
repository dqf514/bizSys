"""系统设置路由：/admin/settings（管理）+ /public（免登录品牌信息/Logo）。"""

import secrets

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.common import upload_policy as upsvc
from app.common.audit import record as audit
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import get_current_user, require_perm
from app.core.route import EnvelopeRoute
from app.core.upload import read_upload_limited
from app.modules.auth.models import User
from app.modules.auth.service import mask_email, mask_mobile
from app.modules.settings import automation, email_login, notify, sso
from app.modules.settings import service as svc
from app.modules.settings.schemas import (
    AutomationIn,
    EmailLoginIn,
    MessagingTestIn,
    SettingsIn,
    SsoIn,
    UploadModuleOverrideIn,
    UploadSettingsIn,
)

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


# ---------------- 全站上传设置中心（0.58.0） ----------------


@router.get("/upload-settings")
def get_upload_settings(
    _: User = Depends(require_perm("admin:upload:list")),
    db: Session = Depends(get_db),
):
    """全站上传设置：总设置 + 各模块清单（生效值 / 覆盖值 / 域内天花板 / 来源层）。"""
    return {"global": upsvc.global_out(db), "modules": upsvc.modules_out(db)}


@router.put("/upload-settings")
def put_upload_settings(
    body: UploadSettingsIn,
    current: User = Depends(require_perm("admin:upload:edit")),
    db: Session = Depends(get_db),
):
    """保存总设置：未传的键不变；``allowedExt=[]`` / ``maxMb=0`` 清除（回落环境变量）。"""
    upsvc.set_global(db, body.allowed_ext, body.max_mb, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="upload_settings_update",
        detail={"allowedExt": body.allowed_ext, "maxMb": body.max_mb},
    )
    db.commit()
    return {"global": upsvc.global_out(db), "modules": upsvc.modules_out(db)}


@router.get("/upload-settings/policy")
def get_upload_policy(
    module: str = Query(..., max_length=32),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """取某模块的生效上传策略（**仅登录**）—— 各页面上传组件据此拿 accept / 大小上限。"""
    return upsvc.policy_out(db, module)


@router.put("/upload-settings/modules/{module}")
def put_upload_module(
    module: str,
    body: UploadModuleOverrideIn,
    current: User = Depends(require_perm("admin:upload:edit")),
    db: Session = Depends(get_db),
):
    """保存模块分项设置（覆盖即时生效；超出域内天花板在写入时拒绝）。"""
    upsvc.set_override(db, module, body.allowed_ext, body.max_mb, current.id)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="upload_module_override_update",
        detail={"module": module, "allowedExt": body.allowed_ext, "maxMb": body.max_mb},
    )
    db.commit()
    return upsvc.policy_out(db, module)


@router.delete("/upload-settings/modules/{module}")
def delete_upload_module(
    module: str,
    current: User = Depends(require_perm("admin:upload:edit")),
    db: Session = Depends(get_db),
):
    """清除模块分项设置（恢复继承总设置）。"""
    upsvc.clear_override(db, module, current.id)
    audit(db, user_id=current.id, module="admin", action="upload_module_override_clear",
          detail={"module": module})
    db.commit()
    return {"module": module, "cleared": True}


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
