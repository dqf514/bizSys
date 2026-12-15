"""模型中心·项目中心（0.51.0）—— project 域的同前缀分文件 router。

只做**聚合读取**，不新建表、不双写：

- `GET /project/center/workspace/{pid}`：项目工作台六页签的概览（合同信息 / 闭环状态 / 今日进度 / 当前工序）；
- `GET /project/center/board`：运营看板（工序视角）。

权限用 `require_any_perm(新码, 既有码)` —— 模型中心的新页面有自己的权限码
（一个权限码只能挂一个菜单），但**数据权限与业务中心的项目页同源**，
只拿到模型中心菜单的角色也能读，不会出现「有菜单没数据」。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import get_db
from app.core.deps import require_any_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.project import center_service as svc
from app.modules.project.models import Project

project_center_router = APIRouter(prefix="/project", tags=["模型中心·项目中心"], route_class=EnvelopeRoute)


def _load(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if not p or p.deleted:
        raise BizException(R.PROJECT_NOT_FOUND)
    return p


@project_center_router.get("/center/workspace/{pid}")
def project_workspace(
    pid: int,
    current: User = Depends(require_any_perm("project:center:workspace", "project:list")),
    db: Session = Depends(get_db),
):
    """项目工作台概览。"""
    return svc.workspace(db, _load(db, pid), current)


@project_center_router.get("/center/board")
def ops_board(
    current: User = Depends(require_any_perm("project:center:board", "project:list")),
    db: Session = Depends(get_db),
):
    """运营看板（工序视角）。"""
    return svc.board(db, current)
