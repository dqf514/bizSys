"""审批门面：待办页签、我发起的（未读角标）、抄送我的、意见时间线、流程定义管理、分支预览。"""

import importlib
import json
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.common import recycle
from app.common.pagination import PageParams, page_result
from app.core import response as R
from app.core.deps import SUPER_ROLE
from app.core.exceptions import BizException
from app.modules.approval import engine
from app.modules.approval import registry as flow_registry
from app.modules.approval.engine import FORM_APPROVER_TYPES, ORG_APPROVER_TYPES
from app.modules.approval.graph import build_process_graph, dumps_graph, parse_json, preview_route
from app.modules.approval.models import (
    ApprovalCc,
    ApprovalDefinition,
    ApprovalInstance,
    ApprovalNode,
    ApprovalRecord,
    ApprovalTask,
    ApprovalViewState,
)
from app.modules.approval.schemas import DefinitionIn, NodeIn
from app.modules.auth.models import User

_TASK_STATUS_CN = {
    "pending": "待审批",
    "agreed": "已同意",
    "rejected": "已驳回",
    "transferred": "已转办",
    "cancelled": "已作废",
}

# 节点字段权限取值（E1：企业微信「仅可见/可编辑」）
FIELD_PERMISSION_VALUES = ("editable", "viewonly", "hidden")


def _task_item(t: ApprovalTask, inst: ApprovalInstance | None, options: dict | None = None) -> dict:
    opts = options or {}
    return {
        "id": t.id,
        "instanceId": t.instance_id,
        "bizType": inst.biz_type if inst else "",
        "bizId": inst.biz_id if inst else 0,
        "title": inst.title if inst else "",
        "status": t.status,
        "statusText": _TASK_STATUS_CN.get(t.status, t.status),
        "nodeName": t.node_name,
        "nodeType": t.node_type,
        "taskKind": t.task_kind,
        "comment": t.comment,
        "initiatorName": inst.initiator_name if inst else "",
        "assigneeName": t.assignee_name,
        "createTime": t.create_time.strftime("%Y-%m-%d %H:%M:%S") if t.create_time else "",
        "actedAt": t.acted_at.strftime("%Y-%m-%d %H:%M:%S") if t.acted_at else "",
        # E1：流程通用选项 —— 前端据此决定「同意」是否强制填意见 / 是否要求签名
        "commentRequired": bool(opts.get("commentRequired")),
        "commentSignRequired": bool(opts.get("commentSignRequired")),
        "executorCommentRequired": bool(opts.get("executorCommentRequired")),
        "commentRejectRequired": opts.get("commentRejectRequired", True) is not False,
        "allowTransfer": opts.get("allowTransfer", True) is not False,
        # 未配置 allowAddSign = 保持既有行为（允许加签）；显式 false 才禁用
        "allowAddSign": opts.get("allowAddSign", True) is not False,
    }


def _pick_sort(raw: str, mapping: dict, default_col, default_desc: bool = True):
    """白名单排序：'col:asc|desc'，非法回退默认。"""
    col = default_col
    desc = default_desc
    if ":" in (raw or ""):
        key, _, d = raw.partition(":")
        if key in mapping:
            col = mapping[key]
            desc = d != "asc"
    return col.desc() if desc else col.asc()


def task_counts(db: Session, user: User, biz_type: str | None = None, biz_block: str | None = None) -> dict:
    """审批页签计数：todo(我待办)/done(我已办)/initiated(我发起)/cc(抄送我)；biz_type 限定时联实例过滤。"""
    todo_stmt = (
        select(func.count())
        .select_from(ApprovalTask)
        .where(ApprovalTask.assignee_id == user.id, ApprovalTask.status == "pending", ApprovalTask.deleted == 0)
    )
    done_stmt = (
        select(func.count())
        .select_from(ApprovalRecord)
        .where(
            ApprovalRecord.operator_id == user.id,
            ApprovalRecord.action.in_(("agree", "reject", "transfer", "add_sign")),
            ApprovalRecord.deleted == 0,
        )
    )
    cc_stmt = select(func.count()).select_from(ApprovalCc).where(ApprovalCc.user_id == user.id, ApprovalCc.deleted == 0)
    init_stmt = (
        select(func.count())
        .select_from(ApprovalInstance)
        .where(ApprovalInstance.initiator_id == user.id, ApprovalInstance.deleted == 0)
    )
    bb_codes = [x.strip() for x in (biz_block or "").split(",") if x.strip()]
    if biz_type or bb_codes:
        todo_stmt = todo_stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        done_stmt = done_stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalRecord.instance_id)
        cc_stmt = cc_stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalCc.instance_id)
    if biz_type:
        todo_stmt = todo_stmt.where(ApprovalInstance.biz_type == biz_type)
        done_stmt = done_stmt.where(ApprovalInstance.biz_type == biz_type)
        cc_stmt = cc_stmt.where(ApprovalInstance.biz_type == biz_type)
        init_stmt = init_stmt.where(ApprovalInstance.biz_type == biz_type)
    if bb_codes:
        todo_stmt = todo_stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        done_stmt = done_stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        cc_stmt = cc_stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        init_stmt = init_stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
    return {
        "todo": db.scalar(todo_stmt) or 0,
        "done": db.scalar(done_stmt) or 0,
        "initiated": db.scalar(init_stmt) or 0,
        "cc": db.scalar(cc_stmt) or 0,
    }


def _enrich_approval_items(db: Session, items: list[dict]) -> list[dict]:
    """批量补齐 bizBlock/bizBlockLabel、SLA 滞留时长与最近驳回原因（无逐行 N+1）。"""
    if not items:
        return items
    from datetime import datetime as _dt

    from app.modules.admin.models import DictItem
    from app.modules.approval.timeout import sla_settings

    iids = sorted({int(it["instanceId"]) for it in items if it.get("instanceId")})
    inst_map = (
        {int(i.id): i for i in db.scalars(select(ApprovalInstance).where(ApprovalInstance.id.in_(iids))).all()}
        if iids
        else {}
    )
    bb_labels = {
        d.value: d.label
        for d in db.scalars(select(DictItem).where(DictItem.dict_type_code == "biz_block", DictItem.deleted == 0)).all()
    }
    rej_map: dict[int, str] = {}
    if iids:
        for iid, comment in db.execute(
            select(ApprovalRecord.instance_id, ApprovalRecord.comment)
            .where(
                ApprovalRecord.instance_id.in_(iids),
                ApprovalRecord.action == "reject",
                ApprovalRecord.deleted == 0,
            )
            .order_by(ApprovalRecord.id.desc())
        ).all():
            if int(iid) not in rej_map:
                rej_map[int(iid)] = comment or ""

    sla = sla_settings(db)
    rem_h = float(sla.get("reminderHours") or 48)
    esc_h = float(sla.get("escalationHours") or 96)
    now_db = db.scalar(select(func.now())) or _dt.now()

    for it in items:
        inst = inst_map.get(int(it.get("instanceId") or 0))
        bb = (getattr(inst, "biz_block", None) or "") if inst else ""
        it["bizBlock"] = bb
        it["bizBlockLabel"] = bb_labels.get(bb, bb) if bb else ""
        it["rejectReason"] = rej_map.get(int(it.get("instanceId") or 0), "")
        is_running = it.get("status") in ("pending", "running")
        h_val = None
        if is_running and it.get("createTime"):
            try:
                ctime = _dt.strptime(str(it["createTime"])[:19], "%Y-%m-%d %H:%M:%S")
                h_val = max(round((now_db - ctime).total_seconds() / 3600.0, 1), 0.0)
            except Exception:  # noqa: BLE001
                h_val = None
        it["pendingHours"] = h_val
        if h_val is None:
            it["slaLevel"] = ""
        else:
            it["slaLevel"] = "overdue" if h_val >= esc_h else ("warn" if h_val >= rem_h else "normal")

    # 月度考核等 OA 单据：已办/我发起的列表直接展示表单里的考核分数（`score` 字段，0.111.0）
    oa_biz_ids = {int(inst.biz_id) for inst in inst_map.values() if inst.biz_type == "oa" and inst.biz_id}
    score_by_oa: dict[int, float | int] = {}
    if oa_biz_ids:
        from app.modules.oa.models import OaInstance

        for oid, raw in db.execute(
            select(OaInstance.id, OaInstance.form_data).where(OaInstance.id.in_(list(oa_biz_ids)))
        ).all():
            try:
                data = json.loads(raw or "{}")
                val = data.get("score") if isinstance(data, dict) else None
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    score_by_oa[int(oid)] = val
            except (ValueError, TypeError):
                continue
    for it in items:
        iid = int(it.get("instanceId") or 0)
        inst = inst_map.get(iid)
        it["score"] = score_by_oa.get(int(inst.biz_id)) if inst and inst.biz_type == "oa" else None
    return items


def list_tasks(
    db: Session,
    user: User,
    params: PageParams,
    tab: str = "todo",
    biz_type: str | None = None,
    sort: str = "",
    q: str = "",
    instance_id: int | None = None,
    biz_block: str | None = None,
    view_scope: str = "mine",
) -> dict:
    tab = tab or "todo"
    bb_codes = [x.strip() for x in (biz_block or "").split(",") if x.strip()]
    if view_scope == "center":
        from app.modules.approval.center_resolver import user_center_scope_codes

        codes = user_center_scope_codes(db, user)
        if bb_codes:
            codes = [c for c in codes if c in bb_codes] if codes else []
        if not codes:
            return page_result([], 0, params.page, params.size)
        cstmt = select(ApprovalInstance).where(
            ApprovalInstance.deleted == 0,
            ApprovalInstance.biz_block.in_(codes),
        )
        if biz_type:
            cstmt = cstmt.where(ApprovalInstance.biz_type == biz_type)
        if q:
            cstmt = cstmt.where(ApprovalInstance.title.like(f"%{q}%"))
        ctotal = db.scalar(select(func.count()).select_from(cstmt.subquery())) or 0
        crows = list(
            db.scalars(
                cstmt.order_by(ApprovalInstance.create_time.desc())
                .offset((params.page - 1) * params.size)
                .limit(params.size)
            ).all()
        )
        citems = []
        for inst in crows:
            d = _initiated_item(inst, "", 0, False)
            d["canAct"] = False
            citems.append(d)
        return page_result(_enrich_approval_items(db, citems), ctotal, params.page, params.size)
    if tab == "todo":
        stmt = select(ApprovalTask).where(
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
        # 深链 `?instanceId=`（工作台「我今天要做的」点审批待办直接开详情抽屉）：
        # **只作用于 todo 页签**，且仍限定 `assignee_id = 我` —— 别人的待办拿不到。
        if instance_id:
            stmt = stmt.where(ApprovalTask.instance_id == instance_id)
        if biz_type or q or bb_codes:
            stmt = stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        if bb_codes:
            stmt = stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        if biz_type:
            stmt = stmt.where(ApprovalInstance.biz_type == biz_type)
        if q:
            stmt = stmt.where(ApprovalInstance.title.like(f"%{q}%"))
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        order = _pick_sort(
            sort, {"create_time": ApprovalTask.create_time, "id": ApprovalTask.id}, ApprovalTask.create_time
        )
        rows = list(db.scalars(stmt.order_by(order).offset((params.page - 1) * params.size).limit(params.size)))
        inst_map = _instances_by_id(db, [r.instance_id for r in rows])
        opt_map = _options_by_definition(db, list(inst_map.values()))
        items = []
        for r in rows:
            inst = inst_map.get(r.instance_id)
            opts = opt_map.get(inst.definition_id, {}) if inst else {}
            items.append(_task_item(r, inst, opts))
        return page_result(_enrich_approval_items(db, items), total, params.page, params.size)

    if tab == "done":
        stmt = select(ApprovalRecord).where(
            ApprovalRecord.operator_id == user.id,
            ApprovalRecord.action.in_(("agree", "reject", "transfer", "add_sign")),
            ApprovalRecord.deleted == 0,
        )
        if biz_type or q or bb_codes:
            stmt = stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalRecord.instance_id)
        if bb_codes:
            stmt = stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        if biz_type:
            stmt = stmt.where(ApprovalInstance.biz_type == biz_type)
        if q:
            stmt = stmt.where(ApprovalInstance.title.like(f"%{q}%"))
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        order = _pick_sort(sort, {"at": ApprovalRecord.at, "id": ApprovalRecord.id}, ApprovalRecord.at)
        rows = list(db.scalars(stmt.order_by(order).offset((params.page - 1) * params.size).limit(params.size)))
        inst_map = _instances_by_id(db, [r.instance_id for r in rows])
        items = []
        for r in rows:
            inst = inst_map.get(r.instance_id)
            items.append(
                {
                    "id": r.id,
                    "instanceId": r.instance_id,
                    "bizType": inst.biz_type if inst else "",
                    "bizId": inst.biz_id if inst else 0,
                    "title": inst.title if inst else "",
                    "status": inst.status if inst else "",
                    "statusText": "",
                    "nodeName": r.node_name,
                    "comment": r.comment,
                    "initiatorName": inst.initiator_name if inst else "",
                    "assigneeName": "",
                    "createTime": inst.create_time.strftime("%Y-%m-%d %H:%M:%S") if inst and inst.create_time else "",
                    "actedAt": r.at.strftime("%Y-%m-%d %H:%M:%S") if r.at else "",
                    "action": r.action,
                }
            )
        return page_result(_enrich_approval_items(db, items), total, params.page, params.size)

    if tab == "initiated":
        stmt = select(ApprovalInstance).where(
            ApprovalInstance.initiator_id == user.id,
            ApprovalInstance.deleted == 0,
        )
        if bb_codes:
            stmt = stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
        if biz_type:
            stmt = stmt.where(ApprovalInstance.biz_type == biz_type)
        if q:
            stmt = stmt.where(ApprovalInstance.title.like(f"%{q}%"))
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        order = _pick_sort(
            sort,
            {
                "create_time": ApprovalInstance.create_time,
                "status": ApprovalInstance.status,
                "title": ApprovalInstance.title,
                "id": ApprovalInstance.id,
            },
            ApprovalInstance.create_time,
        )
        rows = list(db.scalars(stmt.order_by(order).offset((params.page - 1) * params.size).limit(params.size)))
        seen_map = _view_states(db, user.id, [i.id for i in rows])
        # P2：批量预取（原来是每行 2 条 SQL：pending_names + unread_count，
        # 「我发起的」20 行 = 40 条）。`_view_states` 本来就是批量的，这里把另两条也批量化。
        pend_map = pending_names_map(db, [i.id for i in rows if i.status == "running"])
        unread_map = unread_counts(db, user, rows, seen_map)
        del_map = _biz_deleted_map(db, rows)
        items = []
        for inst in rows:
            pending = pend_map.get(inst.id, "") if inst.status == "running" else ""
            items.append(_initiated_item(inst, pending, unread_map.get(inst.id, 0), del_map.get(inst.id, False)))
        return page_result(_enrich_approval_items(db, items), total, params.page, params.size)

    raise BizException(R.GENERIC_PARAM, f"未知页签：{tab}")


def _view_states(db: Session, user_id: int, instance_ids: list[int]) -> dict[int, ApprovalViewState]:
    if not instance_ids:
        return {}
    rows = db.scalars(
        select(ApprovalViewState).where(
            ApprovalViewState.user_id == user_id,
            ApprovalViewState.instance_id.in_(instance_ids),
            ApprovalViewState.deleted == 0,
        )
    ).all()
    return {r.instance_id: r for r in rows}


def unread_count(db: Session, inst: ApprovalInstance, user: User, seen: ApprovalViewState | None) -> int:
    """未读进度条数：未看过=全部非本人操作条目；看过=水位之后的非本人条目。"""
    stmt = (
        select(func.count())
        .select_from(ApprovalRecord)
        .where(
            ApprovalRecord.instance_id == inst.id,
            ApprovalRecord.deleted == 0,
            ApprovalRecord.operator_id != user.id,
        )
    )
    if seen:  # DateTime 秒级精度，从未查看时不取 create_time 作水位，避免同秒漏计
        stmt = stmt.where(ApprovalRecord.at > seen.last_seen_at)
    return db.scalar(stmt) or 0


def unread_counts(
    db: Session, user: User, insts: list[ApprovalInstance], seen_map: dict[int, ApprovalViewState]
) -> dict[int, int]:
    """`unread_count` 的批量版：一条 `GROUP BY` 搞定（已看过的实例用 OR 条件带水位）。

    口径与 `unread_count` 完全一致：未看过 = 全部非本人条目；看过 = 水位之后的非本人条目。
    """
    ids = [i.id for i in insts]
    if not ids:
        return {}
    watermarked = {i.id: seen_map[i.id].last_seen_at for i in insts if i.id in seen_map}
    conds = [and_(ApprovalRecord.instance_id == iid, ApprovalRecord.at > at) for iid, at in watermarked.items()]
    base = [ApprovalRecord.instance_id.in_(ids), ApprovalRecord.deleted == 0, ApprovalRecord.operator_id != user.id]
    stmt = select(ApprovalRecord.instance_id, func.count()).where(*base)
    if conds:
        # 有水位的实例只算水位之后的；**没有水位的实例必须全算** —— 少了 not_in 兜底，
        # or_ 会把无水位实例的行全部过滤掉（unread 恒 0，与单条版 unread_count 口径不一致）。
        stmt = stmt.where(or_(*conds, ApprovalRecord.instance_id.not_in(list(watermarked))))
    stmt = stmt.group_by(ApprovalRecord.instance_id)
    counts = {int(iid): int(n) for iid, n in db.execute(stmt).all()}
    return {i.id: counts.get(i.id, 0) for i in insts}


def mark_instance_seen(db: Session, instance_id: int, user: User) -> None:
    """发起人查看实例详情时推进未读水位（upsert）。"""
    inst = db.get(ApprovalInstance, instance_id)
    if not inst or inst.deleted or inst.initiator_id != user.id:
        return
    seen = db.scalar(
        select(ApprovalViewState).where(
            ApprovalViewState.user_id == user.id,
            ApprovalViewState.instance_id == instance_id,
            ApprovalViewState.deleted == 0,
        )
    )
    now = datetime.now()
    if seen:
        seen.last_seen_at = now
    else:
        db.add(ApprovalViewState(user_id=user.id, instance_id=instance_id, last_seen_at=now))
    db.flush()


def pending_names(db: Session, instance_id: int) -> str:
    rows = db.scalars(
        select(ApprovalTask.assignee_name).where(
            ApprovalTask.instance_id == instance_id,
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    )
    return "/".join(dict.fromkeys(rows))


def pending_names_map(db: Session, instance_ids: list[int]) -> dict[int, str]:
    """`pending_names` 的批量版：一条 `IN` + `GROUP BY` 取回全部实例的待办人。

    口径与单条版一致（去重后按 `/` 拼接，顺序取首次出现）。
    """
    ids = [int(i) for i in instance_ids if i]
    if not ids:
        return {}
    rows = db.execute(
        select(ApprovalTask.instance_id, ApprovalTask.assignee_name).where(
            ApprovalTask.instance_id.in_(ids),
            ApprovalTask.status == "pending",
            ApprovalTask.deleted == 0,
        )
    ).all()
    out: dict[int, list[str]] = {}
    for iid, name in rows:
        bucket = out.setdefault(int(iid), [])
        if name not in bucket:
            bucket.append(name)
    return {iid: "/".join(names) for iid, names in out.items()}


def _initiated_item(inst: ApprovalInstance, pending: str, unread: int = 0, biz_deleted: bool = False) -> dict:
    return {
        "id": inst.id,
        "instanceId": inst.id,
        "bizType": inst.biz_type,
        "bizId": inst.biz_id,
        "title": inst.title,
        "status": inst.status,
        "statusText": "",
        "nodeName": f"第{inst.current_seq}节点" if inst.status == "running" else "",
        "comment": pending and f"待办：{pending}" or "",
        "initiatorName": inst.initiator_name,
        "assigneeName": pending,
        "unreadCount": unread,
        # FB202612150017 #17⑤：业务单已删除 → 「我发起的」标注孤立审批记录（前端灰色标签）
        "bizDeleted": biz_deleted,
        "createTime": inst.create_time.strftime("%Y-%m-%d %H:%M:%S") if inst.create_time else "",
        "actedAt": inst.finished_at.strftime("%Y-%m-%d %H:%M:%S") if inst.finished_at else "",
    }


def _biz_deleted_map(db: Session, insts: list[ApprovalInstance]) -> dict[int, bool]:
    """业务单是否已删除（FB202612150017 #17⑤）——按注册表 model_path 批量探测。

    业务单撤回后删除进回收站，审批实例仍留在「我发起的」里成为孤立记录
    （审批留痕本身是合规证据**不删**，只标注状态）。降级口径：无绑定 /
    表不存在 / 查询失败 → 一律 False（不标注、不报错）。
    """
    by_biz: dict[str, list[ApprovalInstance]] = {}
    for inst in insts:
        if inst.biz_id:
            by_biz.setdefault(inst.biz_type, []).append(inst)
    out: dict[int, bool] = {}
    for biz_type, group in by_biz.items():
        binding = flow_registry.get(biz_type)
        if not binding or not binding.model_path or ":" not in binding.model_path:
            continue
        mod_path, _, cls_name = binding.model_path.partition(":")
        try:
            model = importlib.import_module(mod_path)
            cls = getattr(model, cls_name)
        except Exception:  # noqa: BLE001 —— 模块/类缺失按「未删除」降级
            continue
        ids = [i.biz_id for i in group]
        try:
            alive = set(db.scalars(select(cls.id).where(cls.id.in_(ids), cls.deleted == 0)).all())
        except Exception:  # noqa: BLE001 —— 表不存在（迁移未跑）降级
            continue
        for i in group:
            out[i.id] = i.biz_id not in alive
    return out


def _instances_by_id(db: Session, ids: list[int]) -> dict[int, ApprovalInstance]:
    if not ids:
        return {}
    rows = db.scalars(select(ApprovalInstance).where(ApprovalInstance.id.in_(ids))).all()
    return {r.id: r for r in rows}


def _options_by_definition(db: Session, instances: list[ApprovalInstance]) -> dict[int, dict]:
    """按流程定义 id 汇总流程通用选项（commentRequired 等）。"""
    def_ids = {i.definition_id for i in instances if i.definition_id}
    if not def_ids:
        return {}
    rows = db.scalars(select(ApprovalDefinition).where(ApprovalDefinition.id.in_(def_ids))).all()
    out: dict[int, dict] = {}
    for d in rows:
        opts = parse_json(d.options, {}) or {}
        out[d.id] = opts if isinstance(opts, dict) else {}
    return out


def timeline(db: Session, biz_type: str, biz_id: int) -> dict:
    inst = db.scalar(
        select(ApprovalInstance)
        .where(
            ApprovalInstance.biz_type == biz_type,
            ApprovalInstance.biz_id == biz_id,
            ApprovalInstance.deleted == 0,
        )
        .order_by(ApprovalInstance.id.desc())
    )
    if not inst:
        return {"instanceId": 0, "status": "", "currentNode": "", "records": []}
    return instance_timeline(db, inst.id)


def instance_timeline(db: Session, instance_id: int) -> dict:
    """实例时间线（approval_record 只追加流水，含 payload）。"""
    inst = db.get(ApprovalInstance, instance_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    # 显式查询，避免 identity map 中旧的关系集合
    rows = db.scalars(
        select(ApprovalRecord)
        .where(ApprovalRecord.instance_id == inst.id, ApprovalRecord.deleted == 0)
        .order_by(ApprovalRecord.id)
    ).all()
    records = [
        {
            "action": r.action,
            "operatorName": r.operator_name,
            "nodeName": r.node_name,
            "seq": r.seq,
            "comment": r.comment,
            "payload": parse_json(r.payload, None),
            "at": r.at.strftime("%Y-%m-%d %H:%M:%S") if r.at else "",
        }
        for r in rows
    ]
    return {
        "instanceId": inst.id,
        "status": inst.status,
        "currentNode": f"第{inst.current_seq}节点" if inst.status == "running" else "",
        "records": records,
    }


# 跨实例查看权限：只给需要「看全部审批单」的角色（审计 / 流程管理员 / 财务复核）。
# 注意不能复用 `approval:view` —— 那是「审批中心」菜单的权限点，由默认角色 biz_user
# 持有；用它放行详情等于让任意员工遍历 id 读到付款单银行账号、投标报价、人事事务。
PERM_VIEW_ALL = "approval:view:all"


def can_access_instance(db: Session, inst: ApprovalInstance, user: User) -> bool:
    """实例详情可见性：超管 / 发起人 / 待办人 / 抄送人 / 持 approval:view:all 者。

    列表侧（list_tasks / list_my_instances）本来就按 assignee / initiator 过滤，
    详情侧必须用同一口径，否则「列表看不到、详情能遍历」就是越权。
    """
    if SUPER_ROLE in user.role_codes or inst.initiator_id == user.id:
        return True
    if PERM_VIEW_ALL in user.perm_codes:
        return True
    involved = db.scalar(
        select(ApprovalTask.id)
        .where(
            ApprovalTask.instance_id == inst.id,
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.deleted == 0,
        )
        .limit(1)
    )
    if involved:
        return True
    return bool(
        db.scalar(
            select(ApprovalCc.id)
            .where(
                ApprovalCc.instance_id == inst.id,
                ApprovalCc.user_id == user.id,
                ApprovalCc.deleted == 0,
            )
            .limit(1)
        )
    )


def assert_instance_access(db: Session, instance_id: int, user: User) -> ApprovalInstance:
    inst = db.get(ApprovalInstance, instance_id)
    if not inst or inst.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if not can_access_instance(db, inst, user):
        raise BizException(R.AUTH_FORBIDDEN, http_status=403)
    return inst


def latest_instance(db: Session, biz_type: str, biz_id: int) -> ApprovalInstance | None:
    return db.scalar(
        select(ApprovalInstance)
        .where(
            ApprovalInstance.biz_type == biz_type,
            ApprovalInstance.biz_id == biz_id,
            ApprovalInstance.deleted == 0,
        )
        .order_by(ApprovalInstance.id.desc())
        .limit(1)
    )


# --- 抄送我的 ---


def list_cc(
    db: Session,
    user: User,
    params: PageParams,
    unread_only: bool = False,
    biz_type: str | None = None,
    sort: str = "",
    q: str = "",
    biz_block: str | None = None,
) -> dict:
    stmt = select(ApprovalCc).where(ApprovalCc.user_id == user.id, ApprovalCc.deleted == 0)
    if unread_only:
        stmt = stmt.where(ApprovalCc.read_at.is_(None))
    bb_codes = [x.strip() for x in (biz_block or "").split(",") if x.strip()]
    if biz_type or q or bb_codes:
        stmt = stmt.join(ApprovalInstance, ApprovalInstance.id == ApprovalCc.instance_id)
    if bb_codes:
        stmt = stmt.where(ApprovalInstance.biz_block.in_(bb_codes))
    if biz_type:
        stmt = stmt.where(ApprovalInstance.biz_type == biz_type)
    if q:
        stmt = stmt.where(ApprovalInstance.title.like(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = _pick_sort(sort, {"create_time": ApprovalCc.create_time, "id": ApprovalCc.id}, ApprovalCc.create_time)
    rows = list(db.scalars(stmt.order_by(order).offset((params.page - 1) * params.size).limit(params.size)))
    inst_map = _instances_by_id(db, [r.instance_id for r in rows])
    items = []
    for r in rows:
        inst = inst_map.get(r.instance_id)
        items.append(
            {
                "id": r.id,
                "instanceId": r.instance_id,
                "bizType": inst.biz_type if inst else "",
                "bizId": inst.biz_id if inst else 0,
                "title": inst.title if inst else "",
                "instanceStatus": inst.status if inst else "",
                "nodeName": r.node_name,
                "initiatorName": inst.initiator_name if inst else "",
                "readAt": r.read_at.strftime("%Y-%m-%d %H:%M:%S") if r.read_at else "",
                "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
            }
        )
    return page_result(_enrich_approval_items(db, items), total, params.page, params.size)


def mark_cc_read(db: Session, cc_id: int, user: User) -> None:
    cc = db.get(ApprovalCc, cc_id)
    if not cc or cc.deleted or cc.user_id != user.id:
        raise BizException(R.GENERIC_NOT_FOUND)
    if not cc.read_at:
        cc.read_at = datetime.now()
        db.flush()


# --- 流程定义管理 ---


def _nodes_payload(definition: ApprovalDefinition) -> list[dict]:
    return [
        {
            "id": n.id,
            "seq": n.seq,
            "nodeName": n.node_name,
            "nodeType": n.node_type,
            "signMode": n.sign_mode,
            "approverType": n.approver_type,
            "approverValue": n.approver_value,
            "approverName": n.approver_name,
            "chainLevels": n.chain_levels,
            "branches": parse_json(n.branches, None),
            "defaultSeq": n.default_seq,
            "fieldPermissions": parse_json(n.field_permissions, None),
            "fieldNodeRequired": parse_json(n.field_node_required, None),
            "fieldMustModify": parse_json(n.field_must_modify, None),
            "notificationConfig": parse_json(n.notification_config, None),
        }
        for n in definition.nodes
        if n.deleted == 0
    ]


def _definition_payload(d: ApprovalDefinition, latest_versions: dict[str, int] | None = None) -> dict:
    latest = (latest_versions or {}).get(d.code, d.flow_version)
    return {
        "id": d.id,
        "code": d.code,
        "name": d.name,
        "bizType": d.biz_type,
        "version": d.flow_version,
        "latestVersion": latest,
        "enabled": d.enabled,
        "remark": d.remark,
        "variablesSchema": parse_json(d.variables_schema, None),
        "options": parse_json(d.options, None),
        "processGraph": parse_json(d.process_graph, None),
        "nodes": _nodes_payload(d),
    }


def list_definitions(db: Session) -> list[dict]:
    rows = db.scalars(
        select(ApprovalDefinition).where(ApprovalDefinition.deleted == 0).order_by(ApprovalDefinition.id)
    ).all()
    latest: dict[str, int] = {}
    for d in rows:
        latest[d.code] = max(latest.get(d.code, 0), d.flow_version)
    return [_definition_payload(d, latest) for d in rows]


def resolve_definition(db: Session, biz_type: str) -> ApprovalDefinition | None:
    """按业务类型解析启用的流程定义（同 code 取最新版本）；无绑定返回 None（调用方直通）。"""
    return db.scalar(
        select(ApprovalDefinition)
        .where(
            ApprovalDefinition.biz_type == biz_type,
            ApprovalDefinition.enabled == 1,
            ApprovalDefinition.deleted == 0,
        )
        .order_by(ApprovalDefinition.flow_version.desc(), ApprovalDefinition.id.desc())
        .limit(1)
    )


def latest_enabled_definition(db: Session, code: str) -> ApprovalDefinition | None:
    """同 code 最新版本的启用定义（发起流程入口）。"""
    return db.scalar(
        select(ApprovalDefinition)
        .where(
            ApprovalDefinition.code == code,
            ApprovalDefinition.enabled == 1,
            ApprovalDefinition.deleted == 0,
        )
        .order_by(ApprovalDefinition.flow_version.desc(), ApprovalDefinition.id.desc())
        .limit(1)
    )


def _validate_nodes(body: DefinitionIn) -> None:
    if not body.nodes:
        raise BizException(R.GENERIC_PARAM, "至少配置一个节点")
    seqs = [n.seq for n in body.nodes]
    if len(seqs) != len(set(seqs)):
        raise BizException(R.GENERIC_PARAM, "节点序号不能重复")
    if not any(n.node_type == "approval" for n in body.nodes):
        raise BizException(R.GENERIC_PARAM, "至少配置一个审批节点")
    seq_set = set(seqs)
    declared = set((body.variables_schema or {}).keys())
    for n in body.nodes:
        label = n.node_name or n.seq
        if (
            n.node_type in ("approval", "cc", "executor")
            and (
                (n.approver_type not in ORG_APPROVER_TYPES and n.approver_type != "INITIATOR")
                or n.approver_type == "DEPT_LEADER_SPECIFIC"
            )
            and not n.approver_value.strip()
        ):
            raise BizException(R.GENERIC_PARAM, f"节点「{label}」未选择审批人/抄送人")
        if n.approver_type in FORM_APPROVER_TYPES and declared:
            if n.approver_value.strip() not in declared:
                raise BizException(
                    R.GENERIC_PARAM,
                    f"节点「{label}」引用的流程变量「{n.approver_value}」未在变量声明中定义",
                )
        if n.node_type == "condition":
            if not n.branches:
                # E1：流程终止节点（无分支、无默认跳转）仅允许作为**最后一个**节点——
                # 引擎 route_from 走到它时没有后继，实例即结束（企业微信「流程结束」）。
                if n.default_seq is not None or n.seq != max(seqs):
                    raise BizException(R.GENERIC_PARAM, f"条件节点「{label}」至少配置一条分支")
                continue
            for b in n.branches:
                if b.target_seq not in seq_set:
                    raise BizException(R.GENERIC_PARAM, f"条件节点「{label}」分支目标序号不存在：{b.target_seq}")
            if n.default_seq is not None and n.default_seq not in seq_set:
                raise BizException(R.GENERIC_PARAM, f"条件节点「{label}」默认跳转序号不存在：{n.default_seq}")
        for fkey, perm in (n.field_permissions or {}).items():
            if perm not in FIELD_PERMISSION_VALUES:
                raise BizException(
                    R.GENERIC_PARAM,
                    f"节点「{label}」字段权限取值非法：{fkey}={perm}（可选 editable/viewonly/hidden）",
                )


def _persist_nodes(db: Session, definition: ApprovalDefinition, body: DefinitionIn) -> None:
    for n in sorted(body.nodes, key=lambda x: x.seq):
        db.add(
            ApprovalNode(
                definition_id=definition.id,
                seq=n.seq,
                node_name=n.node_name,
                node_type=n.node_type,
                sign_mode=n.sign_mode,
                approver_type=n.approver_type,
                approver_value=n.approver_value,
                approver_name=n.approver_name,
                chain_levels=n.chain_levels,
                branches=(
                    json.dumps([{"expr": b.expr, "targetSeq": b.target_seq} for b in n.branches], ensure_ascii=False)
                    if n.branches
                    else None
                ),
                default_seq=n.default_seq,
                field_permissions=(
                    json.dumps(n.field_permissions, ensure_ascii=False) if n.field_permissions else None
                ),
                field_node_required=(
                    json.dumps(n.field_node_required, ensure_ascii=False) if n.field_node_required else None
                ),
                field_must_modify=(
                    json.dumps(n.field_must_modify, ensure_ascii=False) if n.field_must_modify else None
                ),
                notification_config=(
                    json.dumps(n.notification_config, ensure_ascii=False) if n.notification_config else None
                ),
            )
        )
    db.flush()
    # 设计器提交的图原样存储（保留布局）；未提交则由节点行自动生成等价 LogicFlow 图
    if body.process_graph and isinstance(body.process_graph.get("nodes"), list):
        definition.process_graph = json.dumps(body.process_graph, ensure_ascii=False)
    else:
        definition.process_graph = dumps_graph(build_process_graph([n for n in definition.nodes if n.deleted == 0]))


def create_definition(db: Session, body: DefinitionIn) -> dict:
    _validate_nodes(body)
    if db.scalar(
        select(ApprovalDefinition.id).where(ApprovalDefinition.code == body.code, ApprovalDefinition.deleted == 0)
    ):
        raise BizException(R.GENERIC_PARAM, f"流程编码已存在：{body.code}")
    d = ApprovalDefinition(
        code=body.code,
        name=body.name,
        biz_type=body.biz_type,
        flow_version=1,
        enabled=body.enabled,
        remark=body.remark,
        variables_schema=(json.dumps(body.variables_schema, ensure_ascii=False) if body.variables_schema else None),
        options=json.dumps(body.options, ensure_ascii=False) if body.options else None,
    )
    db.add(d)
    db.flush()
    _persist_nodes(db, d, body)
    db.flush()
    out = next(x for x in list_definitions(db) if x["id"] == d.id)
    return {**out, "newVersion": False, "version": d.flow_version, "runningCount": 0}


def _running_count(db: Session, definition_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(ApprovalInstance)
            .where(
                ApprovalInstance.definition_id == definition_id,
                ApprovalInstance.status == "running",
                ApprovalInstance.deleted == 0,
            )
        )
        or 0
    )


def _disable_other_enabled(db: Session, code: str, except_id: int) -> None:
    """同一 code 只保留一个启用版本（FB202612170001 P0-3）。

    启用某版本时自动停用同 code 的其它启用版本 —— 杜绝「多版本同时 enabled、
    版本选择规则不透明」（实测生产曾出现 contract_approve 三条记录全部 enabled）。
    存量实例按 `definition_id` 锁定版本继续流转，引擎处理中**不校验定义 enabled**，
    停用旧版本不影响在途实例；新发起一律解析到唯一启用版本。
    """
    rows = db.scalars(
        select(ApprovalDefinition).where(
            ApprovalDefinition.code == code,
            ApprovalDefinition.id != except_id,
            ApprovalDefinition.enabled == 1,
            ApprovalDefinition.deleted == 0,
        )
    ).all()
    for row in rows:
        row.enabled = 0
        row.update_time = datetime.now()


def update_definition(db: Session, def_id: int, body: DefinitionIn) -> dict:
    """编辑定义：无进行中实例原地修改；有进行中实例自动另存为新版本（老版本老实例继续流转）。"""
    _validate_nodes(body)
    d = db.scalar(select(ApprovalDefinition).where(ApprovalDefinition.id == def_id, ApprovalDefinition.deleted == 0))
    if not d:
        raise BizException(R.GENERIC_NOT_FOUND)
    if body.code != d.code:
        dup = db.scalar(
            select(ApprovalDefinition.id).where(ApprovalDefinition.code == body.code, ApprovalDefinition.deleted == 0)
        )
        if dup:
            raise BizException(R.GENERIC_PARAM, f"流程编码已存在：{body.code}")
    running = _running_count(db, d.id)
    if running:
        # 另存为新版本：原行不动（存量实例按 definition_id 锁定继续流转），新发起解析最新启用版
        next_version = (
            db.scalar(select(func.max(ApprovalDefinition.flow_version)).where(ApprovalDefinition.code == body.code))
            or d.flow_version
        ) + 1
        nd = ApprovalDefinition(
            code=body.code,
            name=body.name,
            biz_type=body.biz_type,
            flow_version=next_version,
            enabled=body.enabled,
            remark=body.remark,
            variables_schema=(json.dumps(body.variables_schema, ensure_ascii=False) if body.variables_schema else None),
            options=json.dumps(body.options, ensure_ascii=False) if body.options else None,
        )
        db.add(nd)
        db.flush()
        _persist_nodes(db, nd, body)
        db.flush()
        # 新版本启用时停用同 code 的其它启用版本（FB202612170001 P0-3）
        if nd.enabled:
            _disable_other_enabled(db, body.code, nd.id)
        out = next(x for x in list_definitions(db) if x["id"] == nd.id)
        return {**out, "newVersion": True, "version": next_version, "runningCount": running}
    # 原地修改（保持版本号）
    d.code = body.code
    d.name = body.name
    d.biz_type = body.biz_type
    d.enabled = body.enabled
    d.remark = body.remark
    d.variables_schema = json.dumps(body.variables_schema, ensure_ascii=False) if body.variables_schema else None
    d.options = json.dumps(body.options, ensure_ascii=False) if body.options else None
    # 整组替换节点
    for n in list(d.nodes):
        db.delete(n)
    db.flush()
    _persist_nodes(db, d, body)
    db.flush()
    # 原地修改为启用时停用同 code 的其它启用版本（FB202612170001 P0-3）
    if d.enabled:
        _disable_other_enabled(db, d.code, d.id)
    db.refresh(d)
    out = next(x for x in list_definitions(db) if x["id"] == d.id)
    return {**out, "newVersion": False, "version": d.flow_version, "runningCount": 0}


def delete_definition(db: Session, def_id: int, user: User | None = None) -> bool:
    """删除定义；有进行中实例时改为停用（返回 True），保证存量实例可流转完。"""
    d = db.scalar(select(ApprovalDefinition).where(ApprovalDefinition.id == def_id, ApprovalDefinition.deleted == 0))
    if not d:
        raise BizException(R.GENERIC_NOT_FOUND)
    if _running_count(db, d.id):
        d.enabled = 0
        d.update_time = datetime.now()
        return True
    recycle.soft_delete(db, ApprovalDefinition, d, user=user, module="approval", resource="ApprovalDefinition")
    d.update_time = datetime.now()
    return False


def _enrich_preview_assignees(
    db: Session, nodes: list[ApprovalNode], route: list[dict], user_id: int, variables: dict
) -> list[dict]:
    """给审批链预览节点补充预估审批人姓名（只读解析，失败降级为空名单不影响走向预览）。"""
    from app.modules.approval.engine import _resolve_assignees

    by_seq = {n.seq: n for n in nodes}
    for item in route:
        item.setdefault("approverNames", [])
        item.setdefault("approverNote", "")
        node = by_seq.get(item.get("seq"))
        if node is None or item.get("nodeType") == "condition":
            continue
        try:
            users, notes = _resolve_assignees(db, node, user_id, variables or {}, form_data=variables or {})
            item["approverNames"] = [u.name or u.username for u in users[:20]]
            item["approverNote"] = "；".join(notes)[:200] if notes else ""
        except Exception:  # noqa: BLE001 —— 审批人解析失败只降级为未列出名单，不阻断预览
            continue
    return route


def preview(
    db: Session,
    definition_code: str,
    variables: dict,
    draft_nodes: list[NodeIn] | None = None,
    *,
    user_id: int = 0,
) -> dict:
    """按 variables 预演分支走向（不建实例）；draft_nodes 传入时预览画布草稿节点。"""
    if draft_nodes is not None:
        nodes = [
            ApprovalNode(
                seq=n.seq,
                node_name=n.node_name,
                node_type=n.node_type,
                sign_mode=n.sign_mode,
                approver_type=n.approver_type,
                approver_value=n.approver_value,
                approver_name=n.approver_name,
                chain_levels=n.chain_levels,
                branches=(
                    json.dumps([{"expr": b.expr, "targetSeq": b.target_seq} for b in n.branches], ensure_ascii=False)
                    if n.branches
                    else None
                ),
                default_seq=n.default_seq,
            )
            for n in draft_nodes
        ]
        return {
            "definitionCode": definition_code or "(draft)",
            "variables": variables,
            "route": _enrich_preview_assignees(
                db, nodes, preview_route(nodes, variables or {}), user_id, variables or {}
            ),
        }
    d = latest_enabled_definition(db, definition_code)
    if not d:
        raise BizException(R.GENERIC_NOT_FOUND, f"流程定义不存在：{definition_code}")
    nodes = [n for n in d.nodes if n.deleted == 0]
    return {
        "definitionCode": d.code,
        "variables": variables,
        "route": _enrich_preview_assignees(db, nodes, preview_route(nodes, variables or {}), user_id, variables or {}),
    }


def instance_snapshot(db: Session, instance_id: int, viewer=None) -> dict | None:
    inst = db.get(ApprovalInstance, instance_id)
    if not inst or inst.deleted:
        return None
    snap = None
    if inst.form_snapshot:
        try:
            snap = json.loads(inst.form_snapshot)
        except ValueError:
            snap = None
    definition = db.get(ApprovalDefinition, inst.definition_id) if inst.definition_id else None
    graph = parse_json(definition.process_graph, None) if definition else None
    if graph is None and definition is not None:
        # FB202612150016/#17：历史定义与企微导入的流程 process_graph 为 NULL ——
        # 读时按节点重建（不回填库：节点清单是权威，图列只是设计时产物）。
        # 否则「流程处理 / 我的申请」详情里流程图整块空白。
        nodes = [n for n in definition.nodes if n.deleted == 0]
        graph = build_process_graph(nodes) if nodes else None
    variables = parse_json(inst.variables, None)
    if inst.biz_type == "oa" and isinstance(snap, dict):
        from app.modules.oa import service as oa_svc

        snap, variables = oa_svc.mask_oa_snapshot_for_viewer(db, inst.id, snap, variables, viewer)
    return {
        "instanceId": inst.id,
        "bizType": inst.biz_type,
        "bizId": inst.biz_id,
        "title": inst.title,
        "status": inst.status,
        "initiatorName": inst.initiator_name,
        "currentNode": f"第{inst.current_seq}节点" if inst.status == "running" else "",
        "currentNodeIds": parse_json(inst.current_node_ids, []),
        "variables": variables,
        "definitionCode": inst.definition_code,
        "processGraph": graph,
        "snapshot": snap,
    }


# engine 入口再导出，供业务模块 from app.modules.approval.service import start ...
def start(
    db: Session,
    *,
    biz_type: str,
    biz_id: int,
    definition_code: str = "",
    definition_id: int | None = None,
    title: str,
    initiator: User,
    form_snapshot: dict | None = None,
    variables: dict | None = None,
) -> ApprovalInstance:
    """发起审批（F5 门面）。

    与 :func:`engine.start` 的差别只有一处：**先校验流程总开关**
    （``flow.<biz_type>.enabled``）。管理员可在「流程与事件开关」面板停用某类单据的
    审批，经本门面直启引擎时拒绝（70006）。业务提交入口请用 `submit_flow`（统一走
    `registry.decide_submission`：开关关闭走直通而非 70006）。
    """
    from app.modules.approval import registry

    if biz_type and not registry.flow_enabled(db, biz_type):
        raise BizException(R.APPROVAL_FLOW_DISABLED, f"流程已停用：{biz_type}")
    return engine.start(
        db,
        biz_type=biz_type,
        biz_id=biz_id,
        definition_code=definition_code,
        definition_id=definition_id,
        title=title,
        initiator=initiator,
        form_snapshot=form_snapshot,
        variables=variables,
    )


approve = engine.approve
reject = engine.reject
withdraw = engine.withdraw
add_sign = engine.add_sign
transfer = engine.transfer
