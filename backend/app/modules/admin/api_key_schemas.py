"""API Key 管理入参（0.54.0）。"""

from app.core.schemas import CamelModel


class ApiKeyCreateIn(CamelModel):
    name: str = ""
    owner_id: int | None = None
    permissions: list[str] = []
    rate_limit_per_minute: int = 60
    rate_limit_per_day: int = 0
    expires_at: str | None = None
    remark: str = ""


class ApiKeyUpdateIn(CamelModel):
    """全字段可选，按 `model_fields_set` 合并（显式传 null 可清空过期时间）。"""

    name: str | None = None
    owner_id: int | None = None
    permissions: list[str] | None = None
    rate_limit_per_minute: int | None = None
    rate_limit_per_day: int | None = None
    expires_at: str | None = None
    status: str | None = None
    remark: str | None = None
