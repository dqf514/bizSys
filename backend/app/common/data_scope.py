"""角色数据范围（`sys_role.data_scope` = all / dept / self）的运行时过滤。

口径：
- 多角色取最宽范围（all > dept > self）；无角色或超管按 all；
- API Key 主体按 Key 自身显式权限执行，不受归属人角色数据范围影响；
- `all`（系统种子默认值）完全保持既有查询行为；`dept` = 本部门（含子部门）+ 本人经办，
  `self` = 本人创建或本人负责/经办。未设部门的用户按 `self` 兜底自己的记录；
- 只在 HTTP 请求上下文中生效（当前用户由 `get_current_user` 写入 `db.info["_auth_user"]`），
  定时任务、审批引擎内部回写与跨域系统查询不经过本过滤，避免破坏流程回写。
"""

from sqlalchemy import false, or_, select

#: 业务主数据 / 经营台账表（配置字典、审批流、OA 表单可见范围、访客门岗等有各自口径，不在此列）
SCOPED_TABLES = frozenset(
    {
        "crm_customer",
        "ctr_contract",
        "task_task",
        "fin_settlement",
        "fin_invoice",
        "fin_payment",
        "sales_quotation",
        "pur_request",
        "pur_contract",
        "hr_timesheet",
        "prj_project",
    }
)
_SCOPE_RANK = {"self": 1, "dept": 2, "all": 3}


def effective_data_scope(user, db) -> str:
    """当前用户的有效数据范围（请求内按 Session 缓存）。"""
    if user is None or getattr(user, "is_api_key", False):
        return "all"
    memo = db.info.get("_effective_data_scope")
    if memo and memo[0] == user.id:
        return memo[1]

    from app.modules.admin.models import Role, UserRole

    if "super" in (user.role_codes or []):
        scope = "all"
    else:
        rows = db.scalars(
            select(Role.data_scope)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == user.id,
                UserRole.deleted == 0,
                Role.deleted == 0,
                Role.status == "enabled",
            )
        ).all()
        if not rows:
            scope = "all"
        else:
            best = 99
            scope = "all"
            for v in rows:
                if v not in _SCOPE_RANK:
                    continue
                if _SCOPE_RANK[v] < best:
                    best = _SCOPE_RANK[v]
                    scope = v
    db.info["_effective_data_scope"] = (user.id, scope)
    return scope


def _scope_dept_ids(user, db) -> list[int]:
    from app.modules.admin.models import Dept

    memo = db.info.get("_data_scope_dept_ids")
    if memo is not None:
        return memo

    seed_ids = {int(user.dept_id)} if user.dept_id else set()
    try:
        from app.modules.admin.models import UserDept

        rows = db.scalars(
            select(UserDept.dept_id).where(UserDept.user_id == user.id, UserDept.deleted == 0)
        ).all()
        seed_ids.update(int(x) for x in rows if x)
    except Exception:
        pass

    all_depts = db.execute(select(Dept.id, Dept.parent_id).where(Dept.deleted == 0)).all()
    children: dict[int, list[int]] = {}
    for did, pid in all_depts:
        if pid:
            children.setdefault(int(pid), []).append(int(did))

    result = set(seed_ids)
    queue = list(seed_ids)
    while queue:
        cur = queue.pop(0)
        for child in children.get(cur, []):
            if child not in result:
                result.add(child)
                queue.append(child)
    out = sorted(result)
    db.info["_data_scope_dept_ids"] = out
    return out


def data_scope_condition(model, db):
    """为统一列表过滤器生成当前用户的数据范围 SQL 条件；无需过滤时返回 None。"""
    table = getattr(model, "__tablename__", "")
    if table not in SCOPED_TABLES:
        return None
    user = db.info.get("_auth_user")
    if user is None:
        return None
    scope = effective_data_scope(user, db)
    if scope == "all":
        return None

    uid = int(user.id)
    owner_cols = [
        getattr(model, c, None)
        for c in ("owner_id", "handler_id", "user_id", "assignee_id")
        if getattr(model, c, None) is not None
    ]
    create_col = getattr(model, "create_by", None)

    self_parts = []
    if create_col is not None:
        self_parts.append(create_col == uid)
    for c in owner_cols:
        self_parts.append(c == uid)
    if not self_parts:
        self_parts = [false()]
    self_cond = or_(*self_parts)

    if scope == "self":
        return self_cond

    from app.modules.auth.models import User

    dept_ids = _scope_dept_ids(user, db)
    dept_parts = []
    dept_col = getattr(model, "dept_id", None)
    if dept_col is not None and dept_ids:
        dept_parts.append(dept_col.in_(dept_ids))
    if dept_ids:
        user_ids_subq = select(User.id).where(User.deleted == 0, User.dept_id.in_(dept_ids))
        if create_col is not None:
            dept_parts.append(create_col.in_(user_ids_subq))
        for c in owner_cols:
            dept_parts.append(c.in_(user_ids_subq))

    if not dept_parts:
        return self_cond
    # 部门数据 + 本人经办记录（避免跨部门经办丢单）
    return or_(*dept_parts, self_cond)


def scope_extra_where(model, db) -> list:
    """供独立页签 counts 查询复用的 dataScope where 条件列表（与列表过滤同一函数）。"""
    cond = data_scope_condition(model, db)
    return [cond] if cond is not None else []


def assert_row_in_scope(db, user, obj) -> None:
    """详情接口的横向数据范围校验：越权时抛 403（对外不暴露记录是否真实存在）。"""
    if user is None or obj is None:
        return
    table = getattr(obj, "__tablename__", "")
    if table not in SCOPED_TABLES:
        return
    cond = data_scope_condition_for_user(model_cls(obj), db, user)
    if cond is None:
        return
    from sqlalchemy import select as sa_select

    found = db.scalar(
        sa_select(model_cls(obj).id).where(model_cls(obj).id == obj.id, cond).limit(1)
    )
    if found is None:
        from app.core import response as R
        from app.core.exceptions import BizException

        raise BizException(R.AUTH_FORBIDDEN, "超出角色数据范围", http_status=403)


def model_cls(obj):
    return obj if isinstance(obj, type) else type(obj)


def data_scope_condition_for_user(model, db, user):
    old = db.info.get("_auth_user")
    db.info["_auth_user"] = user
    try:
        return data_scope_condition(model, db)
    finally:
        if old is None:
            db.info.pop("_auth_user", None)
        else:
            db.info["_auth_user"] = old
