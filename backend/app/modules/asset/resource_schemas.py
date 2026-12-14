"""资源总控（B2）入参。"""

from __future__ import annotations

from app.core.schemas import CamelModel


class ResourceUpdateIn(CamelModel):
    name: str | None = None
    object_type: str | None = None
    category_code: str | None = None
    category_name: str | None = None
    sub_category_code: str | None = None
    sub_category_name: str | None = None
    gate_code: str | None = None
    gate_name: str | None = None
    company_code: str | None = None
    dept_id: int | None = None
    dept_name: str | None = None
    site_code: str | None = None
    location: str | None = None
    custodian_id: int | None = None
    custodian_name: str | None = None
    status: str | None = None
    remark: str | None = None


class ResourceCodeIn(CamelModel):
    rebuild: bool = False


class ResourceScanIn(CamelModel):
    """扫码登记（B5）：扫枪 / 手工输入的资源编码（统一码或旧码都认）。"""

    code: str = ""
