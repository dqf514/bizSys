"""单据台账的 HTTP 装配（模型中心 0.36.0 起）。

11 类单据（数模资产 / 刀路 / 扫描比对 / 油泥批次 / 油泥材料 / 工单 / 变更 / 增材 / 涂装 /
齐套 / 外协）的**列表 / 计数 / 导出 / 详情 / 新建 / 编辑 / 删除 / 流转**九件套完全同构，
这里收敛成一处装配，**只做 HTTP 装配**：

- 业务规则（取号、默认值、唯一键、引用组合校验、删除保护）全部由各域 `service.py` 的
  **显式函数**提供（`Ledger.create` / `Ledger.update` / `Ledger.guard_delete`）；
- 状态机由各域 `flows.py` 的显式 `Flow` 提供；
- 状态词表在 `modelcenter/status_canon.py`；
- 联动在 `modelcenter/wiring.py`。

**这不是元数据驱动的台账引擎**：没有任何运行时建表、没有任何「字段配置表」，每类单据的
状态机、守卫、联动、权限码都写在代码里，CI 都能校验。

统一端点（`{path}` 来自 `Ledger.path`）::

    GET    {path}                     列表（SearchBar 的 q + filters/range/sort）
    GET    {path}/counts              状态页签计数（all 永远在最左）
    GET    {path}/meta                表单元数据（字段规格 + 枚举选项）
    POST   {path}/export              按当前查询串导出 xlsx
    POST   {path}                     新建
    GET    {path}/{rid}               详情
    PUT    {path}/{rid}               编辑（**不允许改 status** —— 状态只走流转）
    DELETE {path}/{rid}               软删进回收站
    GET    {path}/{rid}/transitions   当前可走的边
    POST   {path}/{rid}/transition    人工流转

**静态路径必须声明在 `/{rid}` 之前**（FastAPI 按声明顺序匹配）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.audit import record as audit
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.common.transitions import Edge, Flow, apply_transition, flow_states, transitions_out
from app.core.db import get_db
from app.core.deps import require_any_perm, require_perm
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.modelcenter.fieldspec import Field, options_of
from app.modules.modelcenter.schemas import TransitionIn
from app.modules.modelcenter.status_canon import label_of
from app.services.excel import export_xlsx_styled, now_filename

#: 新建 / 编辑的入参：自由字典（字段校验统一在 `fieldspec.validate_fields`）
Payload = dict[str, Any]


@dataclass(frozen=True)
class Ledger:
    """一类单据的装配规格。

    Attributes:
        model: SQLAlchemy 模型类。
        flow: 状态机（`flows.py` 里显式声明）。
        path: 路由路径（如 `/asset-files`，含前导斜杠、不含尾斜杠）。
        perm_prefix: 权限码前缀（`{prefix}:list` / `:create` / `:edit` / `:delete` / `:export`）。
        module: 审计 `module`。
        audit_prefix: 审计 action 前缀（拼 `_create` / `_update` / `_delete` / `_export` / `_{action}`）。
        not_found / invalid_state: 错误码。
        out: 出参构造器（camelCase dict，含 `statusText`）。
        fields: 可写字段规格（**不含 `status`** —— 状态只走流转）。
        create: 显式新建函数 `(db, data, user) -> row`（已 `db.add` + `flush`）。
        update: 显式编辑函数 `(db, row, data, user) -> None`。
        guard_delete: 删除保护 `(db, row) -> None`（被引用则抛）。
        locked_states: 这些状态下**禁止编辑 / 删除**（已冻结 / 已完工 / 已批准 …）。
        export_cols / export_name: 导出列与文件名前缀。
    """

    model: type
    flow: Flow
    path: str
    perm_prefix: str
    module: str
    audit_prefix: str
    not_found: int
    invalid_state: int
    out: Callable[[Any], dict]
    fields: tuple[Field, ...]
    create: Callable[[Session, Mapping[str, Any], Any], Any]
    update: Callable[[Session, Any, Mapping[str, Any], Any], None]
    guard_delete: Callable[[Session, Any], None] | None = None
    locked_states: tuple[str, ...] = ()
    search_cols: tuple[str, ...] = ()
    filter_cols: frozenset[str] = frozenset()
    range_cols: frozenset[str] = frozenset()
    sort_cols: frozenset[str] = frozenset({"id", "status", "create_time", "update_time"})
    export_cols: tuple[dict, ...] = ()
    export_name: str = ""
    #: 出参**批量**富化钩子 `(db, items) -> None`（就地改 dict）：用于账号 → 姓名这类
    #: 需要跨表批量解析的展示字段（`out` 是单行纯函数、拿不到 db，FB202612170001 §四.8）。
    #: 列表 / 详情 / 导出三条出参路径都会调用。
    enrich: Callable[[Session, list[dict]], None] | None = None

    def perm(self, action: str) -> str:
        return f"{self.perm_prefix}:{action}"

    @property
    def transition_perms(self) -> tuple[str, ...]:
        """流转端点的入口权限：全部边权限 + `{prefix}:transition`（入口宽、边权限严）。"""
        return tuple(sorted({e.perm for e in self.flow.edges if e.perm} | {self.perm("transition")}))


def load(db: Session, lg: Ledger, rid: int) -> Any:
    """按 id 取行（不存在 / 已软删 → `lg.not_found`）。"""
    row = db.get(lg.model, rid)
    if not row or row.deleted:
        raise BizException(lg.not_found)
    return row


def _stmt(db: Session, lg: Ledger, query_params: Any, page: PageParams) -> tuple[Any, int]:
    return apply_list_filters(
        select(lg.model),
        lg.model,
        query_params,
        db,
        page,
        search_cols=list(lg.search_cols),
        filter_cols=set(lg.filter_cols),
        range_cols=set(lg.range_cols),
        sort_cols=set(lg.sort_cols),
    )


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _meta(lg: Ledger) -> dict:
    return {
        "flow": lg.flow.code,
        "states": [{"value": s, "label": label_of(lg.flow.code, s)} for s in flow_states(lg.flow)],
        "options": options_of(lg.fields),
        "fields": [
            {
                "key": f.key,
                "label": f.label,
                "kind": f.kind,
                "required": f.required,
                "ref": f.ref,
                "maxLen": f.max_len,
                "options": dict(f.options),
                # 数值边界（0.58.1，FB202612160008）：前端控件同步限界，服务端仍是权威校验
                "min": f.min,
                "max": f.max,
            }
            for f in lg.fields
        ],
    }


def register_routes(router: APIRouter, lg: Ledger) -> None:
    """把九件套端点装到 router 上（声明顺序即匹配顺序，静态路径在前）。"""
    path = lg.path
    rid_path = f"{path}/{{rid}}"
    require_transition = require_any_perm(*lg.transition_perms)

    @router.get(path, name=f"{lg.audit_prefix}_list")
    def list_rows(
        request: Request,
        page: int = Query(1, ge=1, le=PAGE_MAX),
        size: int = Query(20, ge=1, le=200),
        user: User = Depends(require_perm(lg.perm("list"))),
        db: Session = Depends(get_db),
    ):
        stmt, total = _stmt(db, lg, request.query_params, PageParams(page=page, size=size))
        rows = list(db.scalars(stmt).all())
        items = [lg.out(r) for r in rows]
        if lg.enrich:
            lg.enrich(db, items)
        return {"items": items, "total": total, "page": page, "size": size}

    @router.get(f"{path}/counts", name=f"{lg.audit_prefix}_counts")
    def count_rows(
        user: User = Depends(require_perm(lg.perm("list"))),
        db: Session = Depends(get_db),
    ):
        rows = db.execute(
            select(lg.model.status, func.count()).where(lg.model.deleted == 0).group_by(lg.model.status)
        ).all()
        counts = {status: cnt for status, cnt in rows}
        out = {"all": sum(counts.values())}
        for state in flow_states(lg.flow):
            out[state] = counts.get(state, 0)
        return out

    @router.get(f"{path}/meta", name=f"{lg.audit_prefix}_meta")
    def meta(
        user: User = Depends(require_perm(lg.perm("list"))),
    ):
        """表单元数据：状态词表 + 枚举选项 + 字段规格（前端下拉与校验的数据源）。"""
        return _meta(lg)

    @router.post(f"{path}/export", name=f"{lg.audit_prefix}_export")
    def export_rows(
        request: Request,
        current: User = Depends(require_perm(lg.perm("export"))),
        db: Session = Depends(get_db),
    ):
        """按**当前查询串**导出（筛选条件走 query，不走请求体 —— 放请求体会被静默忽略）。"""
        # 导出要的是「当前筛选下的全部行」，不能用 `PageParams`：它的 `size` 被 `le=200`
        # 收紧了（防 OFFSET 溢出 / 大页 DoS），传 100_000 会在构造时就抛 ValidationError → 500。
        # `apply_list_filters` 只读 `.page` / `.size` 两个属性，不做校验 —— 与 `asset/router.py`
        # 的导出同口径（`SimpleNamespace(page=1, size=100_000)`）。
        stmt, _total = _stmt(db, lg, request.query_params, SimpleNamespace(page=1, size=100_000))
        rows = list(db.scalars(stmt).all())
        items = [lg.out(r) for r in rows]
        if lg.enrich:
            lg.enrich(db, items)
        payload = export_xlsx_styled(items, list(lg.export_cols), lg.export_name)
        audit(
            db,
            user_id=current.id,
            module=lg.module,
            action=f"{lg.audit_prefix}_export",
            biz_type=lg.flow.code,
            detail={"count": len(rows)},
            trace_id=_trace(request),
        )
        db.commit()
        # `export_name` 是中文（"检验单" / "保养工单" …）—— HTTP 头只能放 latin-1，
        # 直接写进 `filename="…"` 会在 starlette `init_headers` 抛 UnicodeEncodeError → 500。
        # 走仓库口径 `filename*=UTF-8''` **并 percent-encode**（`now_filename` 不编码；
        # 前端 `parseContentDisposition` 会 `decodeURIComponent` 还原成中文）。
        return Response(
            payload,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(now_filename(lg.export_name, 'xlsx'))}"
            },
        )

    @router.post(path, status_code=201, name=f"{lg.audit_prefix}_create")
    def create_row(
        request: Request,
        body: Payload | None = Body(default=None),
        current: User = Depends(require_perm(lg.perm("create"))),
        db: Session = Depends(get_db),
    ):
        row = lg.create(db, body or {}, current)
        audit(
            db,
            user_id=current.id,
            module=lg.module,
            action=f"{lg.audit_prefix}_create",
            biz_type=lg.flow.code,
            biz_id=row.id,
            detail={"status": getattr(row, "status", "")},
            trace_id=_trace(request),
        )
        db.commit()
        return lg.out(row)

    @router.get(rid_path, name=f"{lg.audit_prefix}_detail")
    def get_row(
        rid: int,
        user: User = Depends(require_perm(lg.perm("list"))),
        db: Session = Depends(get_db),
    ):
        item = lg.out(load(db, lg, rid))
        if lg.enrich:
            lg.enrich(db, [item])
        return item

    @router.put(rid_path, name=f"{lg.audit_prefix}_update")
    def update_row(
        rid: int,
        request: Request,
        body: Payload | None = Body(default=None),
        current: User = Depends(require_perm(lg.perm("edit"))),
        db: Session = Depends(get_db),
    ):
        """编辑。**状态不能通过编辑接口改**（状态只走流转端点 —— 堵住「PUT 绕过状态机」）。"""
        row = load(db, lg, rid)
        if row.status in lg.locked_states:
            raise BizException(lg.invalid_state, f"当前状态（{label_of(lg.flow.code, row.status)}）不允许修改")
        if isinstance(body, dict) and body.get("version") is not None:
            if int(body["version"]) != int(row.version or 0):
                from app.core import response as R

                raise BizException(R.GENERIC_OPTIMISTIC_LOCK, http_status=409)
        lg.update(db, row, body or {}, current)
        audit(
            db,
            user_id=current.id,
            module=lg.module,
            action=f"{lg.audit_prefix}_update",
            biz_type=lg.flow.code,
            biz_id=row.id,
            detail={"status": row.status},
            trace_id=_trace(request),
        )
        db.commit()
        return lg.out(row)

    @router.delete(rid_path, name=f"{lg.audit_prefix}_delete")
    def delete_row(
        rid: int,
        request: Request,
        current: User = Depends(require_perm(lg.perm("delete"))),
        db: Session = Depends(get_db),
    ):
        """软删进回收站（被引用的单据由 `guard_delete` 拦）。"""
        row = load(db, lg, rid)
        if row.status in lg.locked_states:
            raise BizException(lg.invalid_state, f"当前状态（{label_of(lg.flow.code, row.status)}）不允许删除")
        if lg.guard_delete is not None:
            lg.guard_delete(db, row)
        recycle.soft_delete(db, lg.model, row, user=current, module=lg.module, resource=lg.model.__name__)
        audit(
            db,
            user_id=current.id,
            module=lg.module,
            action=f"{lg.audit_prefix}_delete",
            biz_type=lg.flow.code,
            biz_id=row.id,
            detail={"status": row.status},
            trace_id=_trace(request),
        )
        db.commit()
        return {"id": rid, "deleted": True}

    @router.get(f"{rid_path}/transitions", name=f"{lg.audit_prefix}_transitions")
    def row_transitions(
        rid: int,
        current: User = Depends(require_transition),
        db: Session = Depends(get_db),
    ):
        row = load(db, lg, rid)
        return {
            "id": row.id,
            "status": row.status,
            "statusText": label_of(lg.flow.code, row.status),
            "items": transitions_out(db, row, current, lg.flow),
        }

    @router.post(f"{rid_path}/transition", name=f"{lg.audit_prefix}_transition")
    def row_transition(
        rid: int,
        body: TransitionIn,
        request: Request,
        current: User = Depends(require_transition),
        db: Session = Depends(get_db),
    ):
        row = load(db, lg, rid)
        edge: Edge = apply_transition(db, row, body.action, current, body.values, flow=lg.flow)
        audit(
            db,
            user_id=current.id,
            module=lg.module,
            action=f"{lg.audit_prefix}_{edge.action}",
            biz_type=lg.flow.code,
            biz_id=row.id,
            detail={"from": edge.src, "to": edge.dst},
            trace_id=_trace(request),
        )
        db.commit()
        return lg.out(row)


def out_base(row: Any, flow: Flow, extra: Mapping[str, Any]) -> dict:
    """出参骨架：公共审计列 + 状态标签 + 各域自己的字段。"""
    data: dict[str, Any] = {
        "id": row.id,
        "status": row.status,
        "statusText": label_of(flow.code, row.status),
        "version": row.version,
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
        "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
    }
    data.update(extra)
    return data
