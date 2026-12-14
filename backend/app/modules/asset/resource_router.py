"""资源总控（B2，0.47.0）—— asset 域第 7 个同前缀 router。

- `GET /asset/resources`：统一资源台账（设备 / 固定资产 / 物料 / 工具 / 工装 / 软件 / 危化品 / 样件）；
- `GET /asset/resources/{rid}`：一物一档（资源事件 + 关联计量器具）；
- `PUT /asset/resources/{rid}`：只改分类 / 归属 / 位置 / 状态（专业属性仍由各域表维护）；
- `POST /asset/resources/{rid}/code`：生成 / 重建 17 位统一码；
- `POST /asset/resources/sync`：把其他对象域同步进注册表（幂等）；
- `POST /asset/resources/backfill-codes`：批量补码；
- `GET /asset/resources/aliases`：旧码 → 主码；
- `GET /asset/resource-categories`：GB/T 14885 分类树；
- `GET /asset/resources/{rid}/qr`：资产标签二维码（SVG，短链载荷）；
- `GET /asset/scan/{code}`：扫码直达（一物一档摘要，**必须登录**）。
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PageParams, page_result
from app.common.qr import qr_svg
from app.core import response as R
from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.asset import resource_code as rc
from app.modules.asset import resource_registry as registry
from app.modules.asset.metrology_models import MetrologyInstrument, Resource
from app.modules.asset.resource_schemas import ResourceCodeIn, ResourceUpdateIn
from app.modules.auth.models import User

resource_router = APIRouter(prefix="/asset", tags=["资源总控"], route_class=EnvelopeRoute)


@resource_router.get("/resources")
def list_resources(
    request: Request,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    params = PageParams(page=page, size=size)
    stmt, total = apply_list_filters(
        select(Resource),
        Resource,
        request.query_params,
        db,
        params,
        search_cols=["code", "legacy_code", "name", "category_name", "sub_category_name", "dept_name"],
        filter_cols={"object_type", "status", "dept_id", "company_code"},
        range_cols={"purchase_date", "next_calibration_date"},
        sort_cols={"code", "name", "object_type", "status", "update_time", "id"},
        default_sort=("update_time", "desc"),
    )
    rows = db.scalars(stmt).all()
    return page_result([rc.resource_out(r) for r in rows], total, page, size)


@resource_router.get("/resources/counts")
def resource_counts(
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Resource.object_type, func.count())
        .where(Resource.deleted == 0)
        .group_by(Resource.object_type)
    ).all()
    out = {"all": 0, "byObjectType": {}, "byStatus": {}}
    for object_type, count in rows:
        out["byObjectType"][object_type or ""] = int(count or 0)
        out["all"] += int(count or 0)
    status_rows = db.execute(
        select(Resource.status, func.count()).where(Resource.deleted == 0).group_by(Resource.status)
    ).all()
    for status, count in status_rows:
        out["byStatus"][status or ""] = int(count or 0)
    return out


@resource_router.get("/resources/aliases")
def resolve_alias(
    q: str = Query(..., min_length=1, max_length=64),
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    return rc.resolve_alias(db, q)


@resource_router.get("/resource-categories")
def list_categories(
    q: str = Query("", max_length=64),
    limit: int = Query(100, ge=1, le=300),
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    return {"items": rc.categories(db, q, limit)}


@resource_router.post("/resources/sync")
def sync_resources(
    current: User = Depends(require_perm("asset:resource:edit")),
    db: Session = Depends(get_db),
):
    result = rc.sync_all_resources(db)
    audit(db, user_id=current.id, module="asset", action="asset_resource_sync", detail=result)
    db.commit()
    return result


@resource_router.post("/resources/backfill-codes")
def backfill_codes(
    current: User = Depends(require_perm("asset:resource:edit")),
    db: Session = Depends(get_db),
):
    result = rc.backfill_codes(db)
    audit(db, user_id=current.id, module="asset", action="asset_resource_backfill_codes", detail=result)
    db.commit()
    return result


@resource_router.get("/resources/{rid}")
def get_resource(
    rid: int,
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    res = rc.get_resource(db, rid)
    instruments = rc.resource_instruments(db, rid)
    events = rc.resource_events(db, rid)
    data = rc.resource_out(res, instruments=len(instruments), events=len(events))
    data["instrumentItems"] = instruments
    data["eventItems"] = events
    return data


@resource_router.put("/resources/{rid}")
def update_resource(
    rid: int,
    body: ResourceUpdateIn,
    current: User = Depends(require_perm("asset:resource:edit")),
    db: Session = Depends(get_db),
):
    res = rc.get_resource(db, rid)
    data = body.model_dump(exclude_unset=True)
    rc.update_resource(db, res, data, current)
    audit(db, user_id=current.id, module="asset", action="asset_resource_update", biz_id=rid)
    db.commit()
    return rc.resource_out(res)


@resource_router.post("/resources/{rid}/code")
def generate_code(
    rid: int,
    body: ResourceCodeIn,
    current: User = Depends(require_perm("asset:resource:edit")),
    db: Session = Depends(get_db),
):
    res = rc.get_resource(db, rid)
    code = rc.rebuild_code(db, res) if body.rebuild else rc.ensure_code(db, res)
    audit(
        db,
        user_id=current.id,
        module="asset",
        action="asset_resource_code",
        biz_id=rid,
        detail={"code": code, "rebuild": body.rebuild},
    )
    db.commit()
    return rc.resource_out(res)


@resource_router.get("/resources/{rid}/instruments")
def resource_instrument_list(
    rid: int,
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    rc.get_resource(db, rid)
    return {"items": rc.resource_instruments(db, rid)}


@resource_router.get("/resources/{rid}/events")
def resource_event_list(
    rid: int,
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    rc.get_resource(db, rid)
    return {"items": rc.resource_events(db, rid)}


# ---------------- 标签二维码 / 扫码直达（B5，0.48.0） ----------------


def _label_base_url(request: Request) -> str:
    """标签短链的对外地址：配置优先，其次门户地址，最后请求地址。

    **刻意不读 `Origin` / `Referer` 头** —— 那等于把调用方可控的地址印到资产标签上。
    """
    for candidate in (settings.asset_label_base_url, settings.portal_base_url):
        base = (candidate or "").strip().rstrip("/")
        if base:
            return base
    return str(request.base_url).rstrip("/")


@resource_router.get("/resources/{rid}/qr")
def resource_label_qr(
    rid: int,
    request: Request,
    scale: int = Query(6, ge=2, le=20),
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    """资产标签二维码（SVG）。

    载荷是**短链** `{对外地址}/asset/scan?code={业务编码}` —— 不把资源属性塞进二维码。
    `image/svg+xml` 不过响应信封，前端要用 `responseType: 'blob'` 取回再渲染。
    """
    res = rc.get_resource(db, rid)
    code = registry.resource_code_of(res)
    if not code:
        raise BizException(R.METROLOGY_RESOURCE_NOT_FOUND, "该资源还没有业务编码，无法生成标签")
    payload = f"{_label_base_url(request)}/asset/scan?code={quote(code, safe='')}"
    return Response(content=qr_svg(payload, scale=scale), media_type="image/svg+xml")


@resource_router.get("/scan/{code}")
def scan_resource(
    code: str,
    current: User = Depends(require_perm("asset:resource:list")),
    db: Session = Depends(get_db),
):
    """扫码直达（一物一档摘要）：资源 + 关联计量器具 + 最新证书。

    **必须登录**（不提供免登录公开版）—— 资源台账含责任人 / 位置 / 部门等内部信息，
    免登录扫码页等于对外公开内部资产清单。
    """
    return rc.scan_summary(db, code)


# 保留：某些调用方需要按资源 id 直接查器具数量（列表页不 N+1）
def instrument_count(db: Session, resource_id: int) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(MetrologyInstrument).where(
                MetrologyInstrument.resource_id == resource_id, MetrologyInstrument.deleted == 0
            )
        )
        or 0
    )
