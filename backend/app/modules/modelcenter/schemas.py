"""模型中心平台层的入参 / 出参。

`TransitionIn` 是**全站统一状态流转端点**（`POST /<域>/<资源>/{id}/transition`）的请求体，
各业务域的 router 都用它 —— 形状只有一份，前端 `TransitionBar.vue` 也只认这一种。
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.core.schemas import CamelModel


class TransitionIn(CamelModel):
    """一次状态流转请求。

    Attributes:
        action: 动作码（边的 `action`，如 `submit` / `approve` / `reject`）。
        values: 边声明的 `need` 必填字段值；多余的键会被忽略。
    """

    action: str = Field(min_length=1, max_length=32)
    values: dict[str, Any] = Field(default_factory=dict)


class PingOut(CamelModel):
    """`GET /modelcenter/ping` 出参（仅登录）。"""

    status: str = "up"
    flow_count: int = 0
    state_label_count: int = 0
