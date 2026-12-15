"""统一单据状态机（模型中心 0.34.0 起）。

为什么要有这一层
----------------
模型中心这条业务线要补 30+ 类单据（报价 / 工单 / 变更 / 检验 / NCR / CAPA / 受控文件 /
销毁 / 发运 / 结项 …）。如果每类单据各写一套「状态 + 谁能走 + 必填什么 + 前置条件」，
三件事必然漂移：① 前端按钮与后端可走的边对不上；② 状态词各写各的（塑车云脑那边就有
`完成` / `待接收` 这种字典里根本没有的漂移词）；③ 跨单据联动（事件）挂不全。

所以状态机声明式收敛到这里：

- `Edge`  = 一条边：源状态 → 目标状态 + 动作码 + 权限点 + 必填字段 + 前置守卫。
- `Flow`  = 一类单据：状态全集 + 边全集 + 状态字段名。
- 各域在自己的 `flows.py` 里声明 `Flow`，由 `approval/wiring.py::install()` 显式幂等注册
  （**不靠模块级 import 的隐式副作用**）。
- 路由器只暴露两个端点：`GET …/{id}/transitions`（前端 `TransitionBar.vue` 据此渲染按钮、
  按 `allowed` 置灰、缺字段时内联弹补齐表单）与 `POST …/{id}/transition`。

铁律
----
1. **本模块不 commit、不写审计**：事务边界与 `audit.record` 归 router（与全仓 service 口径一致）。
2. `apply_transition` 的顺序固定：**校验边 → 权限 → need 必填 → guard → 写 status/version →
   `db.flush()` → `publish(DocumentStatusChanged)`**。顺序不能调：guard 要能读到已落库的
   状态，联动订阅方要能读到已 flush 的行。
3. **状态值一律英文码**（`draft` / `approving` / `approved` …），中文只做标签
   （`modelcenter/status_canon.py` 机械校验，测试 `tests/test_status_canon.py` 守这条）。
4. 边上的 `need` 字段既做校验、也会**写回对象同名列**（对象没有该列就只校验不落库），
   所以「驳回意见」这类必填项不需要 router 再写一遍赋值。请求 `values` 里**列名与
   camelCase 别名都收**（`reject_reason` / `rejectReason`）—— `values` 是自由字典、
   不走 `CamelModel` 别名，归一只在 `apply_transition` 这一处做。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic.alias_generators import to_camel
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, publish
from app.core import response as R
from app.core.deps import SUPER_ROLE, user_perms, user_roles
from app.core.exceptions import BizException

#: 守卫签名：(db, obj, user, values) -> 拦截原因（None / "" = 放行）
Guard = Callable[[Session, Any, Any, Mapping[str, Any]], "str | None"]


@dataclass(frozen=True)
class Edge:
    """状态机的一条边。

    Attributes:
        src: 源状态。
        dst: 目标状态。
        action: 动作码（端点入参，域内唯一，如 `submit` / `approve` / `reject`）。
        label: 中文动作名（仅用于接口出参的兜底展示，界面文案一律走 i18n）。
        label_key: i18n 键（前端优先用它）。
        perm: 走这条边需要的权限点；空 = 只要能调流转端点即可。
        need: 必填字段名（取自请求 `values`，非空才算填了）。
        need_labels: 字段名 → 中文名，报错时拼给用户。
        guard: 前置守卫；返回非空字符串即拦截。
        guard_code: 守卫拦截时抛的错误码（默认 67003）。
        engine_bound: 这条边**由审批引擎驱动**（`registry.submit_flow` / `apply_result`），
            人工流转端点一律拒绝（67007），`transitions_out` 也不输出 —— 否则前端会渲染
            一个点了必然报错的按钮。边仍要声明，是为了让状态全集与 `flow_states` 完整。
    """

    src: str
    dst: str
    action: str
    label: str = ""
    label_key: str = ""
    perm: str = ""
    need: tuple[str, ...] = ()
    need_labels: Mapping[str, str] = field(default_factory=dict)
    guard: Guard | None = None
    guard_code: int = R.MC_TRANSITION_GUARD_BLOCKED
    engine_bound: bool = False


@dataclass(frozen=True)
class Flow:
    """一类单据的状态机。

    Attributes:
        code: 流程码（= 事件 `biz_type`，如 `prj_quote`）。
        model: 模型类**名**（字符串，避免跨域 import 环）。
        label: 单据中文名（事件 `doc_label`）。
        field: 状态列名，默认 `status`。
        states: 状态全集（顺序即展示顺序）。
        edges: 边全集。
        doc_no_field: 单号列名（事件通知里带单号用；空 = 不取）。
    """

    code: str
    model: str
    label: str = ""
    field: str = "status"
    states: tuple[str, ...] = ()
    edges: tuple[Edge, ...] = ()
    doc_no_field: str = ""

    def edge(self, src: str, action: str) -> Edge | None:
        for e in self.edges:
            if e.src == src and e.action == action:
                return e
        return None

    def edges_from(self, status: str) -> tuple[Edge, ...]:
        return tuple(e for e in self.edges if e.src == status)


#: flow.code -> Flow（`register_flows` 写入）
FLOWS: dict[str, Flow] = {}
#: 模型类名 -> Flow
_BY_MODEL: dict[str, Flow] = {}


def register_flows(*flows: Flow) -> None:
    """注册状态机。**幂等**：同 code 重复注册直接覆盖（种子/重装场景），不抛错。"""
    for fl in flows:
        FLOWS[fl.code] = fl
        _BY_MODEL[fl.model] = fl


def registered_flows() -> list[Flow]:
    """已注册的状态机（按 code 排序）。"""
    return [FLOWS[k] for k in sorted(FLOWS)]


def flow_of(target: Any) -> Flow | None:
    """按 Flow / code / 模型类 / 模型实例取状态机；取不到返回 None。"""
    if isinstance(target, Flow):
        return target
    if isinstance(target, str):
        return FLOWS.get(target) or _BY_MODEL.get(target)
    name = target.__name__ if isinstance(target, type) else type(target).__name__
    return _BY_MODEL.get(name)


def edges_from(flow: Flow, status: str) -> tuple[Edge, ...]:
    return flow.edges_from(status)


def _present(value: Any) -> bool:
    """必填判定：None / 空串 / 空容器算没填；0 / False 算填了。"""
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) > 0
    return True


def _has_perm(db: Session, user: Any, perm: str) -> bool:
    if not perm:
        return True
    if SUPER_ROLE in user_roles(user, db):
        return True
    return perm in user_perms(user, db)


def _doc_no(flow: Flow, obj: Any) -> str:
    if not flow.doc_no_field:
        return ""
    return str(getattr(obj, flow.doc_no_field, "") or "")


def transitions_out(db: Session, obj: Any, user: Any, flow: Flow | None = None) -> list[dict]:
    """当前对象**可走的边**（前端 `TransitionBar.vue` 的数据源）。

    出参 `allowed=False` 时 `reason` 说明原因（无权限 / 缺必填 / 守卫拦截），
    前端据此置灰按钮或内联弹补齐表单。**只读**，不写库、不发事件。

    **`engine_bound` 的边不输出**：它们由审批引擎驱动（提交审批 / 审批通过 / 驳回），
    人工流转端点会直接拒绝（67007），渲染成按钮只会让用户点了报错。
    """
    fl = flow or flow_of(obj)
    if fl is None:
        raise BizException(R.MC_FLOW_NOT_REGISTERED, f"{type(obj).__name__} 未登记状态机")

    cur = str(getattr(obj, fl.field, "") or "")
    out: list[dict] = []
    for e in fl.edges_from(cur):
        if e.engine_bound:
            continue
        missing = [f for f in e.need if not _present(_value_of(obj, f))]
        allowed = True
        reason = ""
        if not _has_perm(db, user, e.perm):
            allowed, reason = False, "forbidden"
        elif missing:
            allowed, reason = False, "need_fields"
        elif e.guard is not None:
            block = e.guard(db, obj, user, {}) or ""
            if block:
                allowed, reason = False, block
        out.append(
            {
                "action": e.action,
                "from": e.src,
                "to": e.dst,
                "label": e.label,
                "labelKey": e.label_key,
                "perm": e.perm,
                "needFields": list(e.need),
                "needLabels": dict(e.need_labels),
                "missingFields": missing,
                "allowed": allowed,
                "reason": reason,
            }
        )
    return out


def _value_of(obj: Any, name: str) -> Any:
    """必填字段的现值：优先看对象同名列（已填过就不必再让用户输一遍）。"""
    return getattr(obj, name, None)


def apply_transition(
    db: Session,
    obj: Any,
    action: str,
    user: Any,
    values: Mapping[str, Any] | None = None,
    *,
    flow: Flow | None = None,
) -> Edge:
    """执行一次状态流转，返回命中的边。

    顺序（不可调换）：校验边 → 权限 → need 必填 → guard → 写 status/version → flush → 发事件。

    Raises:
        BizException: 67004 未登记状态机 / 67005 动作不存在 / 67001 当前状态没有这条边 /
            67007 该边由审批引擎驱动 / 20002 无权限 / 67002 缺必填 / `edge.guard_code` 守卫拦截。
    """
    fl = flow or flow_of(obj)
    if fl is None:
        raise BizException(R.MC_FLOW_NOT_REGISTERED, f"{type(obj).__name__} 未登记状态机")

    cur = str(getattr(obj, fl.field, "") or "")
    known = {e.action for e in fl.edges}
    if action not in known:
        raise BizException(R.MC_TRANSITION_ACTION_UNKNOWN, f"{fl.code} 没有动作 {action}")

    edge = fl.edge(cur, action)
    if edge is None:
        from app.modules.modelcenter.status_canon import label_of

        cur_text = label_of(fl.code, cur) if cur else "-"
        raise BizException(
            R.MC_TRANSITION_NOT_ALLOWED,
            f"{fl.label or fl.code} 当前状态「{cur_text}」不允许「{edge_label(action, fl)}」",
        )
    if edge.engine_bound:
        # 审批引擎驱动的边：人工流转等于绕过流程（提交审批 / 审批通过 / 驳回都归 registry）。
        raise BizException(
            R.MC_TRANSITION_ENGINE_BOUND,
            f"{fl.label or fl.code} 的「{edge_label(action, fl)}」由审批流程驱动，请走提交审批 / 审批中心",
        )

    # 1) 权限
    if not _has_perm(db, user, edge.perm):
        raise BizException(R.AUTH_FORBIDDEN, f"缺少权限：{edge.perm}", http_status=403)

    # 2) need 必填（请求带了就用请求的，没带则回落对象同名列的现值）
    payload: dict[str, Any] = dict(values or {})
    # `values` 是自由字典、不走 CamelModel 别名，所以这里补一次 camelCase → 列名 的归一：
    # 前端按全站 JSON 契约发 `rejectReason`，边声明的是列名 `reject_reason`。
    for name in edge.need:
        if name not in payload:
            alt = to_camel(name)
            if alt in payload:
                payload[name] = payload[alt]
    missing = [f for f in edge.need if not _present(payload.get(f, _value_of(obj, f)))]
    if missing:
        names = "、".join(edge.need_labels.get(f, f) for f in missing)
        raise BizException(R.MC_TRANSITION_NEED_FIELDS, f"请先填写：{names}")

    # 3) guard
    if edge.guard is not None:
        block = edge.guard(db, obj, user, payload) or ""
        if block:
            raise BizException(edge.guard_code, block)

    # 4) 写状态 + need 字段回写 + 乐观锁版本
    for name in edge.need:
        if name in payload and hasattr(obj, name):
            setattr(obj, name, payload[name])
    setattr(obj, fl.field, edge.dst)
    if hasattr(obj, "version"):
        obj.version = int(getattr(obj, "version", 0) or 0) + 1
    if hasattr(obj, "update_by") and getattr(user, "id", None):
        obj.update_by = user.id
    db.flush()

    # 5) 事件（关键订阅方抛异常会连带回滚本次流转 —— 这正是「联动失败即业务失败」的口径）
    publish(
        DocumentStatusChanged(
            biz_type=fl.code,
            biz_id=int(getattr(obj, "id", 0) or 0),
            doc_label=fl.label or fl.code,
            from_status=cur,
            to_status=edge.dst,
            operator_id=int(getattr(user, "id", 0) or 0),
            db=db,
        )
    )
    return edge


def edge_label(action: str, flow: Flow | None = None) -> str:
    """动作码的中文兜底名（**优先取本状态机自己的边**，避免动作码复用串台）。"""
    scopes: Iterable[Flow] = (flow,) if flow is not None else FLOWS.values()
    for fl in scopes:
        for e in fl.edges:
            if e.action == action and e.label:
                return e.label
    if flow is not None:
        return action
    for fl in FLOWS.values():
        for e in fl.edges:
            if e.action == action and e.label:
                return e.label
    return action


def flow_states(flow: Flow) -> tuple[str, ...]:
    """状态全集（边里出现过但没登记进 `states` 的会补上，便于自检）。"""
    seen: list[str] = list(flow.states)
    for e in flow.edges:
        for s in (e.src, e.dst):
            if s not in seen:
                seen.append(s)
    return tuple(seen)


def iter_edges(flows: Iterable[Flow] | None = None) -> Sequence[tuple[Flow, Edge]]:
    out: list[tuple[Flow, Edge]] = []
    for fl in flows if flows is not None else registered_flows():
        out.extend((fl, e) for e in fl.edges)
    return out
