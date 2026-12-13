"""集成适配的入参模型（模型中心 0.38.0）。

入参走 `CamelModel`（camelCase 别名 + `populate_by_name`），与全站 JSON 契约一致。
"""

from __future__ import annotations

from pydantic import Field

from app.core.schemas import CamelModel


class LinkIn(CamelModel):
    """连接配置入参（新建 / 编辑共用；编辑时 `link_key` 不允许改）。"""

    link_key: str = Field(min_length=1, max_length=64)
    name: str = ""
    system: str = ""
    direction: str = "outbound"
    endpoint: str = ""
    status: str = "disabled"
    remark: str = ""
    #: 乐观锁（编辑时传；**不传 = 不校验**，连接配置并发极低，不强制）
    version: int | None = None


class JobIn(CamelModel):
    """新建执行任务入参。

    `status` / `attempt` / `last_error` / `result` **不接受入参** —— 执行态只能由
    重试 / 桩执行端点改写，堵住「POST 一个 done 的任务」。
    """

    link_key: str = Field(min_length=1, max_length=64)
    direction: str = "outbound"
    biz_type: str = ""
    biz_no: str = ""
    payload: str = ""
    max_attempts: int = 3
