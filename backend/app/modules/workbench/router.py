"""工作台路由 /api/v1/workbench（N4 / 0.43.0）。

只有一个只读聚合端点 `GET /workbench/my-work`（**仅登录**，段内按权限裁剪），
不建表、无写操作、无审计（没有可审计的副作用）。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.workbench import service

router = APIRouter(prefix="/workbench", tags=["workbench"], route_class=EnvelopeRoute)


@router.get("/my-work")
def my_work(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """我今天要做的：审批待办 / 我负责的任务 / 指派给我的工单 / 待我处理的检验。

    无权限的段**不返回**（不是空数组）；每行带 `link`，前端直接跳具体单据。
    """
    return service.my_work_sections(db, user)


@router.get("/ops-metrics")
def ops_metrics(
    center: str = Query("", max_length=32),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """公司级 / 中心级运营概览指标（只读 SQL 聚合，不建表）。"""
    return service.ops_metrics(db, center=center)
