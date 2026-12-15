"""后台 API Key 管理路由（0.54.0），前缀 `/api/v1/admin/api-keys`。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.admin import api_key_schemas as S
from app.modules.admin import api_keys as svc
from app.modules.admin.models import ApiKey
from app.modules.auth.models import User

router = APIRouter(prefix="/admin/api-keys", tags=["admin"], route_class=EnvelopeRoute)


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _log_out(row) -> dict:
    return {
        "id": row.id,
        "apiKeyId": row.api_key_id,
        "apiKeyName": row.api_key_name,
        "method": row.method,
        "path": row.path,
        "statusCode": row.status_code,
        "durationMs": row.duration_ms,
        "clientIp": row.client_ip,
        "userAgent": row.user_agent,
        "traceId": row.trace_id,
        "createTime": _fmt(row.create_time),
    }


@router.get("/permissions")
def api_key_permissions(
    current: User = Depends(require_perm("admin:api_key:list")),
    db: Session = Depends(get_db),
):
    """可授予的权限目录（用于发放 / 编辑弹窗的多选）。"""
    return svc.permissions_catalog(db, current)


@router.get("/counts")
def api_key_counts(
    current: User = Depends(require_perm("admin:api_key:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(ApiKey.status, func.count()).where(ApiKey.deleted == 0).group_by(ApiKey.status)
    ).all()
    by_status = {str(status): int(n) for status, n in rows}
    total = sum(by_status.values())
    return {
        "all": total,
        "enabled": by_status.get("enabled", 0),
        "disabled": by_status.get("disabled", 0),
    }


@router.get("")
def list_api_keys(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("admin:api_key:list")),
    db: Session = Depends(get_db),
):
    pp = PageParams(page=page, size=size)
    stmt = select(ApiKey)
    stmt, total = apply_list_filters(
        stmt,
        ApiKey,
        request.query_params,
        db,
        pp,
        search_cols=["name", "key_prefix", "owner_name", "remark"],
        filter_cols={"status", "owner_id"},
        range_cols={"create_time", "last_used_at", "expires_at"},
        sort_cols={"create_time", "update_time", "last_used_at", "expires_at", "name", "id"},
        default_sort=("create_time", "desc"),
    )
    rows = list(db.scalars(stmt).all())
    creator_ids = {int(r.create_by) for r in rows if r.create_by}
    names: dict[int, str] = {}
    if creator_ids:
        for u in db.scalars(select(User).where(User.id.in_(creator_ids))).all():
            names[int(u.id)] = u.name or u.username
    return {
        "items": [svc.key_out(r, names.get(int(r.create_by or 0), "")) for r in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("")
def create_api_key(
    body: S.ApiKeyCreateIn,
    request: Request,
    current: User = Depends(require_perm("admin:api_key:create")),
    db: Session = Depends(get_db),
):
    out, raw = svc.create_key(db, body, current)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="api_key_create",
        biz_type="sys_api_key",
        biz_id=out["id"],
        detail={
            "name": out["name"],
            "keyPrefix": out["keyPrefix"],
            "ownerId": out["ownerId"],
            "permissions": out["permissions"],
            "rateLimitPerMinute": out["rateLimitPerMinute"],
            "rateLimitPerDay": out["rateLimitPerDay"],
            "expiresAt": out["expiresAt"],
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"item": out, "key": raw}


@router.get("/{kid}")
def get_api_key(
    kid: int,
    current: User = Depends(require_perm("admin:api_key:list")),
    db: Session = Depends(get_db),
):
    row = svc.find_for_update(db, kid)
    return svc.key_out(row)


@router.put("/{kid}")
def update_api_key(
    kid: int,
    body: S.ApiKeyUpdateIn,
    request: Request,
    current: User = Depends(require_perm("admin:api_key:edit")),
    db: Session = Depends(get_db),
):
    row = svc.find_for_update(db, kid)
    out = svc.update_key(db, row, body, current)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="api_key_update",
        biz_type="sys_api_key",
        biz_id=kid,
        detail={
            "fields": sorted(body.model_fields_set),
            "name": out["name"],
            "status": out["status"],
            "permissions": out["permissions"],
        },
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return out


@router.post("/{kid}/rotate")
def rotate_api_key(
    kid: int,
    request: Request,
    current: User = Depends(require_perm("admin:api_key:edit")),
    db: Session = Depends(get_db),
):
    row = svc.find_for_update(db, kid)
    out, raw = svc.rotate_key(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="api_key_rotate",
        biz_type="sys_api_key",
        biz_id=kid,
        detail={"name": out["name"], "keyPrefix": out["keyPrefix"]},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"item": out, "key": raw}


@router.delete("/{kid}")
def delete_api_key(
    kid: int,
    request: Request,
    current: User = Depends(require_perm("admin:api_key:delete")),
    db: Session = Depends(get_db),
):
    row = svc.find_for_update(db, kid)
    svc.delete_key(db, row, current)
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="api_key_delete",
        biz_type="sys_api_key",
        biz_id=kid,
        detail={"name": row.name, "keyPrefix": row.key_prefix},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"id": kid}


@router.get("/{kid}/logs")
def api_key_logs(
    kid: int,
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("admin:api_key:list")),
    db: Session = Depends(get_db),
):
    row = db.get(ApiKey, int(kid))
    if row is None:
        raise BizException(R.ADMIN_API_KEY_NOT_FOUND, "API Key 不存在", http_status=404)
    pp = PageParams(page=page, size=size)
    logs, total = svc.list_logs(db, kid, request.query_params, pp)
    return {"items": [_log_out(r) for r in logs], "total": total, "page": page, "size": size}
