"""任务服务：字典标签、状态机、分配通知、立项流程事件订阅。"""

import json
import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common import notify as notify_svc
from app.common.events import (
    ApprovalCompleted,
    ApprovalRejected,
    ApprovalWithdrawn,
    TaskAssigned,
    TaskCompleted,
    publish,
    subscribe,
    switch_key,
)
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.admin.models import DictItem
from app.modules.auth.models import User
from app.modules.task.models import Task, TaskItem, TaskSample, TaskSampleFlow
from app.services import prompts

# action: (允许的前置状态, 目标状态或 None=动态)
# 精简状态机（2026-10-21 评审）：assigning/assigned 并入 in_progress，closed 并入 finished
TRANSITIONS: dict[str, tuple[set[str], str | None]] = {
    "submit": ({"draft", "rejected"}, None),  # 绑定立项定义→approving；未绑定直通 in_progress
    "finish": ({"in_progress"}, "finished"),  # 完成门禁：需报告条目全部签章
    "stop": ({"draft", "approving", "rejected", "in_progress", "finished"}, "stopped"),
}


def _check_reports_sealed(db: Session, task: Task) -> None:
    """结束门禁：need_report=1 的条目必须全部签章完成（report_status=sealed）。"""
    rows = db.scalars(
        select(TaskItem).where(
            TaskItem.task_id == task.id,
            TaskItem.deleted == 0,
            TaskItem.need_report == 1,
            TaskItem.report_status != "sealed",
        )
    ).all()
    if rows:
        names = "、".join(f"{i.name or i.item_code}({i.report_no})" for i in rows)
        raise BizException(R.TASK_REPORT_UNFINISHED, f"以下条目报告未完成签章，任务不能结束：{names}")


def manual_pass_hook(db: Session, task: Task, initiator=None) -> None:
    """任务立项审批未走引擎时的直通回调（进入执行态，复用域内统一函数）。"""
    _enter_in_progress(db, task, initiator)


def mark_settled(db: Session, task: Task) -> Task:
    """finished → settled：由财务模块创建结算单时触发（终态之一）。"""
    if task.status != "finished":
        raise BizException(R.TASK_INVALID_STATE, f"状态「{task.status}」不允许结算")
    task.status = "settled"
    task.version += 1
    task.update_time = datetime.now()
    return task


def dict_labels(db: Session, dict_code: str) -> dict[str, str]:
    rows = db.scalars(
        select(DictItem).where(
            DictItem.dict_type_code == dict_code,
            DictItem.status == "enabled",
            DictItem.deleted == 0,
        )
    )
    return {r.value: r.label for r in rows}


def transition(db: Session, task: Task, action: str, user: User) -> Task:
    spec = TRANSITIONS.get(action)
    if not spec:
        raise BizException(R.GENERIC_PARAM, f"未知动作：{action}")
    allowed, target = spec
    if task.status not in allowed:
        raise BizException(R.TASK_INVALID_STATE, f"状态「{task.status}」不允许执行「{action}」")
    if action == "submit":
        return _submit(db, task, user)
    if action == "finish":
        _check_reports_sealed(db, task)
        from app.modules.settings import service as settings_svc

        if settings_svc.flag(db, "task.parent.finish_gate", True):
            unfinished_children = list(
                db.scalars(
                    select(Task).where(
                        Task.parent_task_id == task.id,
                        Task.deleted == 0,
                        Task.status.not_in(("finished", "settled", "stopped")),
                    )
                ).all()
            )
            if unfinished_children:
                names = "、".join((x.task_no or x.task_name or str(x.id)) for x in unfinished_children[:5])
                raise BizException(R.TASK_INVALID_STATE, f"存在未完成的子任务，父任务不能完成：{names}")
    task.status = target
    task.version += 1
    task.update_time = datetime.now()
    if action == "stop":
        from app.modules.asset import material_service as mat_svc

        mat_svc.release_task_reservations(db, task.id)
    if action == "finish":
        # 任务完成 → 关闭来源委托单（客户侧可见"已关闭"）
        from app.modules.task import entrust as entrust_svc

        entrust_svc.close_by_task(db, task.id)
        publish(
            TaskCompleted(
                task_id=task.id,
                task_no=task.task_no or "",
                task_name=task.task_name or "",
                operator_id=user.id,
                db=db,
            )
        )
    return task


def _snapshot(t: Task) -> dict:
    return json.loads(
        json.dumps(
            {
                "taskNo": t.task_no,
                "taskName": t.task_name,
                "taskType": t.task_type,
                "bizBlock": t.biz_block,
                "customerName": t.customer_name,
                "contractNo": t.contract_no,
                "ownerName": t.owner_name,
                "planFinishDate": t.plan_finish_date.isoformat() if t.plan_finish_date else "",
            },
            ensure_ascii=False,
            default=str,
        )
    )


def _enter_in_progress(db: Session, task: Task, operator: User) -> None:
    """立项通过/直通后的共同路径：in_progress（分配执行中）+ 分配通知 + TaskAssigned 事件。"""
    task.status = "in_progress"
    task.version += 1
    task.update_time = datetime.now()
    _notify_assignment(db, task, operator)
    publish(TaskAssigned(task_id=task.id, task_no=task.task_no, dept_id=task.dept_id,
                         operator_id=operator.id, db=db))


def _submit(db: Session, task: Task, user: User) -> Task:
    """提交 = 发放正式编号（任务/样品/报告）+ 发起任务立项流程；未绑定 task 定义时直通（不产生审批等待）。"""
    from app.modules.approval import service as approval_svc
    from app.services.numbering import next_no

    if not task.task_no:
        # 首次提交才发号；驳回/撤回后重提沿用（同合同 contract_no）
        task.task_no = next_no(db, "task", category=task.task_type or None)
        db.flush()
    for s in task.samples:
        if not s.deleted and not s.sample_no:
            s.sample_no = next_sample_no(db, task)
            db.flush()
    for i in task.items:
        if not i.deleted and i.need_report and not i.report_no:
            i.report_no = next_no(db, "report")
            i.report_status = i.report_status or "pending"
    db.flush()

    # FB202612170001 P0-2：种子已带 task_approve 定义 → 提交即发起立项审批。
    # 判定顺序与结算单同口径：**先判总开关再解析定义** —— 开关关闭时即使有定义也直通
    # （否则 engine.start 的 70006 会把「关开关」变成「任务提交整体打死」）。
    from app.modules.approval import registry

    decision = registry.decide_submission(db, "task")
    if decision["mode"] == "blocked":
        raise BizException(
            R.GENERIC_NOT_FOUND,
            "任务立项审批开关已开启但未配置启用的流程定义，请先配置流程或关闭审批开关",
        )
    if decision["mode"] == "pass_through":
        registry.apply_pass_through(db, "task", task, user)
        return task
    definition = decision["definition"]
    # 先置 approving 再开实例（与 registry.submit_flow 的 P0-2 / sales 域同口径）：
    # 实例在 start() 内同步完成时，ApprovalCompleted 早于状态落置会丢回写，任务永久卡 approving。
    task.status = "approving"
    task.version += 1
    task.update_time = datetime.now()
    db.flush()
    inst = approval_svc.start(
        db,
        biz_type="task",
        biz_id=task.id,
        definition_code=definition.code,
        title=f"{task.task_no} {task.task_name}",
        initiator=user,
        form_snapshot=_snapshot(task),
        variables={
            "task_type": task.task_type,
            "biz_block": task.biz_block,
            "customer_name": task.customer_name,
        },
    )
    task.flow_instance_id = inst.id  # 同步完成时回写处理器已写过（同值），此处兜底
    db.flush()
    return task


def _handle_completed(event: ApprovalCompleted) -> None:
    """立项审批通过 → 任务生效（in_progress，走分配通知）。"""
    if event.biz_type != "task":
        return
    db: Session = event.db
    t = db.get(Task, event.biz_id)
    if not t or t.deleted or t.status != "approving":
        return
    operator = db.get(User, event.operator_id)
    t.flow_instance_id = event.instance_id
    _enter_in_progress(db, t, operator or User(id=event.operator_id))


def _handle_rejected(event: ApprovalRejected) -> None:
    if event.biz_type != "task":
        return
    db: Session = event.db
    t = db.get(Task, event.biz_id)
    if not t or t.deleted or t.status != "approving":
        return
    t.status = "rejected"  # 可修改后重新提交（开新实例）
    t.flow_instance_id = event.instance_id
    t.version += 1
    t.update_time = datetime.now()


def _handle_withdrawn(event: ApprovalWithdrawn) -> None:
    if event.biz_type != "task":
        return
    db: Session = event.db
    t = db.get(Task, event.biz_id)
    if not t or t.deleted or t.status != "approving":
        return
    t.status = "draft"
    t.flow_instance_id = event.instance_id
    t.version += 1
    t.update_time = datetime.now()


def register_flow_handlers() -> None:
    """F5：审批处理器注册入口，由 ``app.modules.approval.wiring.install()`` 显式装配。

    不再在模块 import 时自动订阅 —— 漏一个 import 就会让单据永久卡在 approving。
    """
    subscribe(ApprovalCompleted, _handle_completed)
    subscribe(ApprovalRejected, _handle_rejected)
    subscribe(ApprovalWithdrawn, _handle_withdrawn)
    subscribe(
        TaskCompleted,
        _on_task_completed,
        key=switch_key("TaskCompleted", "notify.done"),
        critical=False,
        name="notify.done",
    )


def _on_task_completed(event: TaskCompleted) -> None:
    """任务完成事件：通知负责人与父任务负责人（消除死开关，开关在流程与事件开关面板可控）。"""
    db: Session = event.db
    if db is None or not event.task_id:
        return
    t = db.get(Task, event.task_id)
    if not t or t.deleted:
        return
    recipients = {uid for uid in (t.owner_id, t.create_by) if uid}
    parent_id = getattr(t, "parent_task_id", None)
    if parent_id:
        pt = db.get(Task, parent_id)
        if pt and not pt.deleted and pt.owner_id:
            recipients.add(pt.owner_id)
    if not recipients:
        return
    notify_svc.notify(
        db,
        list(recipients),
        f"任务已完成：{t.task_no or ''} {t.task_name or ''}".strip(),
        f"任务 {t.task_no or event.task_id}（{t.task_name or ''}）已完成，相关前置与来源单据状态已同步。",
        biz_type="task",
        biz_id=t.id,
        link="/task/tasks",
        exclude_user_id=event.operator_id or None,
        create_by=event.operator_id or None,
    )



def _add_notify(db: Session, user_id: int, title: str, task: Task) -> None:
    notify_svc.notify(
        db,
        [user_id],
        title,
        f"{task.task_name}（{task.customer_name}）",
        biz_type="task",
        biz_id=task.id,
        link=f"/task/tasks?id={task.id}",
    )


def _notify_assignment(db: Session, task: Task, operator: User) -> None:
    """提交分配 → 站内通知本部门在用用户；无人则通知负责人。"""
    targets = []
    if task.dept_id:
        targets = list(
            db.scalars(
                select(User.id).where(User.dept_id == task.dept_id, User.status == "enabled", User.deleted == 0)
            ).all()
        )
    if not targets and task.owner_id:
        targets = [task.owner_id]
    for uid in dict.fromkeys(targets):
        if uid == operator.id:
            continue
        _add_notify(db, uid, f"新任务分配：{task.task_no}", task)


def sync_items(db: Session, task: Task, items) -> None:
    """整体替换子条目（按 id 保留）。"""
    keep_ids = {i.id for i in items if i.id}
    for old in list(task.items):
        if old.id not in keep_ids:
            db.delete(old)
    existing = {i.id: i for i in task.items}
    order = 1
    for body in items:
        row = existing.get(body.id) if body.id else None
        if row is None:
            row = TaskItem(task_id=task.id)
            db.add(row)
            task.items.append(row)
        row.item_code = body.item_code or f"{order:02d}"
        row.name = body.name
        row.std = body.std
        row.dept = body.dept
        row.inspector = body.inspector
        row.qty = body.qty
        row.settle_type = body.settle_type
        row.need_report = body.need_report
        if body.need_report and not row.report_no and task.task_no:
            # 草稿不占报告编号：任务提交时统一发放（见 _submit）
            from app.services.numbering import next_no

            row.report_no = next_no(db, "report")
            row.report_status = row.report_status or "pending"
        if not body.need_report:
            row.report_status = ""
        # 0.60.0：报告编号不接受客户端覆盖（原 `if body.report_no` 通道已移除）
        order += 1
    db.flush()


def sync_sample_prototype(db: Session, row: TaskSample, prototype_id: int | None = None) -> None:
    """样品 → 样件台账单向关联（0.27.0）：显式 id 优先，否则按 VIN / 样品编号唯一匹配。"""
    from app.services.sample_movements import resolve_prototype

    row.prototype_id, row.prototype_code = resolve_prototype(
        db, prototype_id=prototype_id, sample_no=row.sample_no or "", vin=row.vin or ""
    )


def sync_samples(db: Session, task: Task, samples, user: User | None = None) -> None:
    """整体替换任务样品（子行物理删除）。新增行写一条初始流水，`user` 为空时跳过。"""
    keep_ids = {s.id for s in samples if s.id}
    for old in list(task.samples):
        if old.deleted:
            continue  # 已逻辑删除的留底：其 sample_no 永久占用，永不复用
        if old.id not in keep_ids:
            db.delete(old)
            task.samples.remove(old)  # 同步内存集合，避免响应带出已删行
    existing = {s.id: s for s in task.samples}
    created: list[TaskSample] = []
    for body in samples:
        row = existing.get(body.id) if body.id else None
        if row is None:
            db.flush()  # autoflush=False：让 next_sample_no 看到本批已新增行
            # 草稿任务无编号 → 样品同步无编号，提交时统一发放
            row = TaskSample(task_id=task.id, sample_no=next_sample_no(db, task) if task.task_no else None)
            db.add(row)
            task.samples.append(row)
            created.append(row)
        row.name = body.name
        row.model = body.model
        row.vin = body.vin
        row.vehicle_type = body.vehicle_type
        row.sample_date = body.sample_date
        if row.id and body.in_stock != row.in_stock:
            # 库存状态统一走出入库单确认回写；有待确认单时禁止随任务编辑直接翻转
            from app.modules.procurement import service as proc_svc

            if proc_svc.pending_sample_stock_map(db, [row.id]):
                raise BizException(R.TASK_INVALID_STATE, "样品存在待确认的出入库单，禁止直接调整库存状态")
        row.in_stock = body.in_stock
        sync_sample_prototype(db, row, body.prototype_id)
    db.flush()
    if user is not None:
        # 样品登记也留痕（0.27.0）：否则随任务表单新建的样品在流转轨迹里是空白的
        for row in created:
            db.add(
                TaskSampleFlow(
                    sample_id=row.id,
                    task_id=task.id,
                    action=row.in_stock,
                    operator_id=user.id,
                    operator_name=user.name or user.username,
                    remark="任务保存时登记",
                )
            )
        db.flush()


def next_sample_no(db: Session, task: Task) -> str:
    """取同任务历史最大位次（含逻辑删除行）+1：sample_no 有唯一索引，删样品后再加不能撞号。"""
    prefix = f"{task.task_no}-"
    nos = db.scalars(select(TaskSample.sample_no).where(TaskSample.task_id == task.id)).all()
    seqs = [int(no[len(prefix):]) for no in nos if no and no.startswith(prefix) and no[len(prefix):].isdigit()]
    return f"{prefix}{max(seqs, default=0) + 1:02d}"


# ---------------- 进度记录（拍照记进度：AI 分析草稿 → 人工确认落库） ----------------


def task_standards(db: Session, task_id: int) -> list[str]:
    """任务各条目的依据标准集合（去重、保序）。

    B9-C3 授权的**方法维度**：一个人只要持有其中任一标准的授权即可操作该任务。
    """
    rows = db.scalars(
        select(TaskItem.std).where(TaskItem.task_id == task_id, TaskItem.deleted == 0)
    ).all()
    return [s for s in dict.fromkeys([r for r in rows if r])]


def list_progress(db: Session, task_id: int) -> list[dict]:
    from app.modules.task.models import TaskProgressLog

    rows = db.scalars(
        select(TaskProgressLog)
        .where(TaskProgressLog.task_id == task_id, TaskProgressLog.deleted == 0)
        .order_by(TaskProgressLog.id.desc())
    ).all()
    return [
        {
            "id": r.id,
            "percent": r.percent,
            "note": r.note,
            "imagePath": r.image_path,
            "source": r.source,
            "operatorName": r.operator_name,
            "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
        }
        for r in rows
    ]


# 进度照片的合法相对路径：只有服务端 upload 端点生成的形式才被接受。
# 写入侧（add_progress）与读取侧（router.progress_image）共用这一条规则，
# 避免「落库时不管、读取时才校验」这类可被绕过的写法。
PROGRESS_IMAGE_RE = re.compile(r"^task_progress[\\/][0-9a-f]{32}\.[A-Za-z0-9]{1,8}$")


def normalize_progress_image_path(raw: str | None) -> str:
    """校验并规范化进度照片相对路径；空串表示无照片。

    历史上这里直接 `body.image_path.strip()` 落库，随后被
    `Path(upload_dir) / image_path` 直出 FileResponse —— `../../etc/passwd`
    这类值可以读任意文件。现在写入与读取两侧都强制白名单。
    """
    value = (raw or "").strip()
    if not value:
        return ""
    if not PROGRESS_IMAGE_RE.match(value):
        raise BizException(R.GENERIC_PARAM, "进度照片路径非法")
    # 统一成 posix 风格，避免 Windows 反斜杠落库后在其他平台解析不一致
    return value.replace("\\", "/")


def add_progress(db: Session, task: Task, body, user: User):
    """人工确认后落库（AI 草稿必须经此确认才会写业务表）。"""
    from app.modules.task.models import TaskProgressLog

    if task.status != "in_progress":
        raise BizException(R.TASK_INVALID_STATE, "仅进行中的任务可登记进度")
    row = TaskProgressLog(
        task_id=task.id,
        percent=body.percent,
        note=body.note.strip(),
        image_path=normalize_progress_image_path(body.image_path),
        source=body.source,
        operator_id=user.id,
        operator_name=user.name or user.username,
        create_by=user.id,
    )
    db.add(row)
    db.flush()
    return row


def ai_analyze_progress(db: Session, task: Task, filename: str, data: bytes, user: User) -> dict:
    """照片 → AI 视觉分析 → 进度草稿（不落库，前端确认后走 add_progress）。"""
    from app.services import ai as ai_svc

    if task.status != "in_progress":
        raise BizException(R.TASK_INVALID_STATE, "仅进行中的任务可拍照记进度")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ai_svc.IMAGE_EXTS:
        raise BizException(R.GENERIC_PARAM, f"进度照片仅支持图片格式（{'/'.join(sorted(ai_svc.IMAGE_EXTS))}）")
    if not ai_svc.feature_enabled(db, "task_photo"):
        raise BizException(R.AI_NOT_CONFIGURED, "AI 未配置或拍照进度功能已停用，请手工填写进度")
    messages = [
        {"role": "system", "content": prompts.get("task_photo")["system"]},
        {"role": "user", "content": (
            f"任务：{task.task_name}\n工作内容：{(task.content or '')[:500]}\n"
            "请分析这张现场照片，给出进度百分比与描述。"
        )},
    ]
    try:
        raw = ai_svc.gateway_chat(
            db, feature="task_photo", messages=messages, user=user,
            biz_type="task", biz_id=task.id, prompt_version=prompts.feature_version("task_photo"),
            json_mode=True, images=[(data, f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}")],
        )
    except ai_svc.AiUnavailable as exc:
        raise BizException(R.AI_PARSE_FAILED, "AI 视觉分析失败（模型可能不支持多模态），请手工填写进度") from exc
    try:
        result = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
        percent = int(result.get("percent", 0))
        note = str(result.get("note") or "")
    except (ValueError, TypeError) as exc:
        raise BizException(R.AI_PARSE_FAILED, "AI 输出无法解析，请手工填写进度") from exc
    return {"percent": max(0, min(percent, 100)), "note": note[:2000]}
