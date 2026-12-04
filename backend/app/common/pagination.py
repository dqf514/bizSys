"""分页参数与返回结构。"""

from dataclasses import dataclass

from pydantic import BaseModel, Field

MAX_PAGE_SIZE = 200
# page 上限：防 OFFSET bigint 溢出（MySQL OFFSET 上限约 2^64-1，过大值直接 500）。
# **P2 收紧**：旧值 10**9 配合 `size=200` 会生成 `OFFSET 2e11` —— MySQL 不会报错，
# 而是**扫完整张表再丢弃前 2e11 行**，请求直接挂住（一个参数即可 DoS）。
# 100000 页 × 200 条 = 2000 万行，足够任何真实翻页场景；真要全量请走导出端点。
PAGE_MAX = 100_000


class PageParams(BaseModel):
    page: int = Field(1, ge=1, le=PAGE_MAX)
    size: int = Field(20, ge=1, le=MAX_PAGE_SIZE)


class PageResult(BaseModel):
    items: list = []
    total: int = 0
    page: int = 1
    size: int = 20


@dataclass
class Page:
    items: list
    total: int
    page: int
    size: int

    def dict(self) -> dict:
        return {"items": self.items, "total": self.total, "page": self.page, "size": self.size}


def page_result(items: list, total: int, page: int, size: int) -> dict:
    return {"items": items, "total": total, "page": page, "size": size}
