"""模型中心平台层路由（prefix `/modelcenter`）。

0.34.0 只有 `GET /modelcenter/ping`（仅登录）—— 平台自检，确认统一状态机与状态词表
已装配。BI / 看板 / 数据质量 / 调度扫描端点在 0.39.0 补齐（见
`docs/model-center-architecture.md`）。

权限：ping **只要登录**（不含任何业务数据）；后续 BI / QC 端点走
`modelcenter:bi:view` / `modelcenter:qc:*`。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.deps import get_current_user
from app.core.route import EnvelopeRoute
from app.modules.modelcenter import service

router = APIRouter(prefix="/modelcenter", tags=["modelcenter"], route_class=EnvelopeRoute)


@router.get("/ping")
def ping(current: Any = Depends(get_current_user)) -> dict:
    """平台自检（仅登录）。"""
    return service.ping()
