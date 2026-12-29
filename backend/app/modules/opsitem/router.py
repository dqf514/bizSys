"""统一运营事项 HTTP 路由（prefix /ops-items）。

权限口径：
- 查看列表：登录即可；默认只看「指派给我或我创建的」。传 `viewScope=all` 需权限 `ops:item:viewAll`（超管自动放行）。
- 处理本人事项：assignee 或 create_by 本人即可；改派 `assign` 需 `ops:item:assign`（超管自动放行）。
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import SUPER_ROLE, get_current_user
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.core.schemas import CamelModel
from app.modules.auth.models import User
from app.modules.opsitem import service as svc
from app.modules.opsitem.models import STATUSES, OpsActionItem

router = APIRouter(prefix="/ops-items", tags=["运营事项"], route_class=EnvelopeRoute)


def _has_perm(user: User, code: str) -> bool:
    if SUPER_ROLE in (user.role_codes or []):
        return True
    return code in set(user.perm_codes or [])


def _scoped_select(user: User, view_scope: str):
    can_all = view_scope == "all" and _has_perm(user, "ops:item:viewAll")
    stmt = select(OpsActionItem).where(OpsActionItem.deleted == 0)
    if not can_all:
        stmt = stmt.where(or_(OpsActionItem.assignee_id == user.id, OpsActionItem.create_by == user.id))
    return stmt


class OpsActionIn(CamelModel):
    action: str
    resolution: str = ""
    assignee_id: int | None = None
    assignee_name: str = ""


@router.get("")
def list_items(
    request: Request,
    view_scope: str = Query("mine", alias="viewScope"),
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = _scoped_select(user, view_scope)
    stmt, total = apply_list_filters(
        stmt,
        OpsActionItem,
        request.query_params,
        db,
        PageParams(page=page, size=size),
        search_cols=["item_no", "title", "content", "biz_no"],
        filter_cols={"status", "item_type", "priority", "center", "assignee_id", "biz_type", "biz_id"},
        range_cols={"create_time", "due_at"},
        sort_cols={"update_time", "create_time", "id", "due_at", "priority"},
        default_sort=("id", "desc"),
    )
    rows = list(db.scalars(stmt).all())
    return {"items": [svc.item_out(r) for r in rows], "total": total, "page": page, "size": size}


@router.get("/counts")
def item_counts(
    view_scope: str = Query("mine", alias="viewScope"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = _scoped_select(user, view_scope).with_only_columns(OpsActionItem.status, func.count())
    rows = db.execute(stmt.group_by(OpsActionItem.status)).all()
    counts = {s: int(c) for s, c in rows}
    return {"all": sum(counts.values()), **{s: counts.get(s, 0) for s in STATUSES}}


@router.post("/{iid}/action")
def operate_item(
    iid: int,
    body: OpsActionIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(OpsActionItem, iid, with_for_update=True)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    is_owner = row.assignee_id == user.id or row.create_by == user.id
    can_manage = _has_perm(user, "ops:item:assign")
    if not is_owner and not can_manage:
        raise BizException(R.AUTH_FORBIDDEN, "无权处理该事项")
    if body.action == "assign" and not can_manage:
        raise BizException(R.AUTH_FORBIDDEN, "无事项改派权限")
    if body.action == "assign" and body.assignee_id:
        u = db.get(User, body.assignee_id)
        if not u or u.deleted or u.status != "enabled":
            raise BizException(R.GENERIC_NOT_FOUND, "指定处理人不存在或已停用")
        body.assignee_name = u.name or u.username
    svc.apply_action(
        db,
        row,
        body.action,
        operator_id=user.id,
        resolution=body.resolution,
        assignee_id=body.assignee_id,
        assignee_name=body.assignee_name,
    )
    audit(
        db,
        user_id=user.id,
        module="opsitem",
        action=f"ops_item_{body.action}",
        biz_type="ops_action_item",
        biz_id=row.id,
        detail={"itemType": row.item_type, "toStatus": row.status},
    )
    db.commit()
    return svc.item_out(row)
