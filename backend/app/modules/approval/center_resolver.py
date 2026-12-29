"""审批业务中心维度解析注册表（G-09）：发起审批时解析单据所属业务板块（biz_block）。

不强行给所有审批写中心：解析不到存 NULL（表示通用流程/无特定中心归属），绝不伪造。
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

_RESOLVERS: dict[str, Callable[[Session, int], str]] = {}


def register_biz_block_resolver(biz_type: str, fn: Callable[[Session, int], str]) -> None:
    _RESOLVERS[biz_type] = fn


def _builtin_resolve(db: Session, biz_type: str, biz_id: int) -> str:
    from app.modules.contract.models import Contract
    from app.modules.task.models import Task

    if biz_type == "contract":
        c = db.get(Contract, biz_id)
        return (c.biz_block or "") if c and not c.deleted else ""
    if biz_type in ("task", "material_req"):
        if biz_type == "material_req":
            from app.modules.asset.models import MaterialReq

            mr = db.get(MaterialReq, biz_id)
            if mr and mr.task_id:
                t = db.get(Task, mr.task_id)
                return (t.biz_block or "") if t and not t.deleted else ""
            return ""
        t = db.get(Task, biz_id)
        return (t.biz_block or "") if t and not t.deleted else ""
    if biz_type in ("report", "report_seal"):
        from app.modules.report.models import Report

        r = db.get(Report, biz_id)
        if r and r.task_id:
            t = db.get(Task, r.task_id)
            return (t.biz_block or "") if t and not t.deleted else ""
    if biz_type in ("project", "project_quote", "mc_project_closure", "purchase_request"):
        from app.modules.project.models import Project

        pid = biz_id
        if biz_type != "project":
            from app.modules.project.models import ProjectClosure, ProjectQuote

            model_cls = (
                ProjectQuote
                if biz_type == "project_quote"
                else (ProjectClosure if biz_type == "mc_project_closure" else None)
            )
            if model_cls is not None:
                q = db.get(model_cls, biz_id)
                pid = (q.project_id or 0) if q else 0
            else:
                from app.modules.procurement.models import PurchaseRequest

                pr = db.get(PurchaseRequest, biz_id)
                pid = (pr.project_id or 0) if pr else 0
        if not pid:
            return ""
        p = db.get(Project, int(pid))
        if p and not p.deleted:
            from app.services.biz_routing import center_map

            for info in center_map(db).values():
                if p.dept_id and p.dept_id in (info.get("deptIds") or []):
                    return info.get("bizBlock") or ""
            # 项目下首个非空任务板块兜底
            pt = db.query(Task).filter(Task.project_id == p.id, Task.biz_block != "", Task.deleted == 0).first()
            if pt:
                return pt.biz_block or ""
    return ""


def resolve_biz_block(db: Session, biz_type: str, biz_id: int, variables: dict | None = None) -> str | None:
    if variables:
        v = variables.get("biz_block") or variables.get("bizBlock")
        if v and isinstance(v, str):
            return v.strip()[:32]
    try:
        fn = _RESOLVERS.get(biz_type)
        val = fn(db, biz_id) if fn else _builtin_resolve(db, biz_type, biz_id)
        return (val or "").strip()[:32] or None
    except Exception:  # noqa: BLE001 — 增强维度解析失败绝不阻断审批发起
        return None


def user_center_scope_codes(db: Session, user) -> list[str]:
    """角色 center_scope 配置的可见板块 biz_block 列表（超管取全部启用中心映射板块；未配置角色返回空=不开放中心视图）。

    角色表存业务中心码（如 wt/mc/cfd），审批实例 biz_block 存业务板块字典值（如 windtunnel_dept），
    这里通过 center_map 把中心码统一翻译成 biz_block，同时兼容管理员直接填 biz_block 值。
    """
    from app.modules.admin.models import Role, UserRole
    from app.services.biz_routing import center_map

    cmap = center_map(db)
    all_blocks: list[str] = []
    for info in cmap.values():
        bb = (info.get("bizBlock") or "") or (info.get("value") or "")
        if bb and bb not in all_blocks:
            all_blocks.append(bb)
    if "super" in (user.role_codes or []):
        return all_blocks
    roles = list(
        db.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id, UserRole.deleted == 0, Role.deleted == 0, Role.status == "enabled")
        ).all()
    )
    out: list[str] = []
    for r in roles:
        for code in (getattr(r, "center_scope", "") or "").split(","):
            c = code.strip()
            if not c:
                continue
            mapped = (cmap.get(c) or {}).get("bizBlock") or c
            if mapped and mapped not in out:
                out.append(mapped)
    return out
