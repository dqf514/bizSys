"""0.33.0 其余低危项收敛的回归用例。

覆盖：

- 任务类型 → 角色分组字典**单一来源**（`app/services/task_groups.py`），任务域与项目域不再各抄一份；
- `sys_notify` **唯一写入口**（`app/common/notify.py::notify`）：源码层面不允许别处再构造 `Notify(...)`；
- `crm_partner_staff.visitor_id` 死列下线：模型 / 出参 / 数据库列三处都没有了；
- 追溯「报告输出」节点必须关联**本任务下真实存在**的报告（60025），出参回显报告的权威状态
  （`task_trace` 不再与 `rpt_report` 各说各话）。
"""

import uuid
from pathlib import Path

from sqlalchemy import inspect, select

import app
from app.common import notify as notify_svc
from app.core.db import SessionLocal, engine
from app.modules.admin.models import Notify
from app.modules.auth.models import User
from app.modules.crm.models import PartnerStaff
from app.modules.crm.selfservice_router import _staff_out
from app.modules.project import service as project_svc
from app.modules.report.models import Report
from app.modules.task import extension as ext
from app.services import task_groups


def _mk_task(client, headers) -> dict:
    r = client.post(
        "/api/v1/task/tasks",
        headers=headers,
        json={"task_name": f"低危项_{uuid.uuid4().hex[:8]}", "task_type": "cfd"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_report(task_id: int, status: str = "uploaded", deleted: int = 0) -> str:
    """直接落一条报告（绕过任务条目 / 附件上传，只造引用对象）。"""
    db = SessionLocal()
    try:
        no = f"BG{uuid.uuid4().hex[:10].upper()}"
        db.add(
            Report(
                report_no=no,
                task_id=task_id,
                task_item_id=0,
                file_id=0,
                status=status,
                deleted=deleted,
            )
        )
        db.commit()
        return no
    finally:
        db.close()


def _set_report_status(report_no: str, status: str) -> None:
    db = SessionLocal()
    try:
        row = db.scalar(select(Report).where(Report.report_no == report_no))
        row.status = status
        db.commit()
    finally:
        db.close()


def _add_trace(client, headers, tid: int, **body) -> dict:
    return client.post(f"/api/v1/task/tasks/{tid}/traces", headers=headers, json=body).json()


# ---------------- 任务分组字典单一来源 ----------------


def test_task_group_dicts_single_source():
    """任务域与项目域必须共用同一份分组字典（不再各抄一份、漂移）。"""
    assert ext.GROUP_CN is task_groups.GROUP_CN
    assert ext.TYPE_TO_GROUP is task_groups.TYPE_TO_GROUP
    assert project_svc.GROUP_CN is task_groups.GROUP_CN
    assert project_svc.TYPE_TO_GROUP is task_groups.TYPE_TO_GROUP
    assert ext.role_group_of is task_groups.role_group_of
    # 取值口径不变
    assert ext.role_group_of("windtunnel") == "test"
    assert ext.role_group_of("cfd") == "sim"
    assert ext.role_group_of("outsourcing") == "outsource"
    assert project_svc.group_of("modeling") == "model"


# ---------------- sys_notify 唯一写入口 ----------------


def test_notify_is_sole_write_entry():
    """除 `app/common/notify.py`（写）与模型定义本身外，不得再出现 `Notify(` 构造。"""
    root = Path(app.__file__).parent
    allowed = {"common/notify.py", "modules/admin/models.py"}
    offenders = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "Notify(" not in text:
            continue
        rel = path.relative_to(root).as_posix()
        if rel not in allowed:
            offenders.append(rel)
    assert offenders == [], f"绕过 notify() 直接写 sys_notify 的文件：{offenders}"


def test_notify_dedups_and_excludes_operator(db):
    """统一入口的口径：收件人去重、剔除操作者本人、`create_by` 落库。"""
    user = db.scalar(select(User).where(User.deleted == 0).order_by(User.id))
    assert user is not None
    title = f"0.33.0 通知_{uuid.uuid4().hex[:8]}"
    written = notify_svc.notify(
        db, [user.id, user.id, 0], title, "内容", biz_type="task", biz_id=1, create_by=user.id
    )
    assert written == 1
    rows = db.scalars(select(Notify).where(Notify.title == title)).all()
    assert len(rows) == 1
    assert rows[0].user_id == user.id
    assert rows[0].create_by == user.id
    # 操作者本人被剔除 → 不写
    assert notify_svc.notify(db, [user.id], title, "内容", exclude_user_id=user.id) == 0
    db.rollback()


# ---------------- crm_partner_staff.visitor_id 死列 ----------------


def test_partner_staff_visitor_id_removed():
    assert not hasattr(PartnerStaff, "visitor_id")
    out = _staff_out(PartnerStaff(name="死列用例"))
    assert "visitorId" not in out
    cols = {c["name"] for c in inspect(engine).get_columns("crm_partner_staff")}
    assert "visitor_id" not in cols


# ---------------- 追溯「报告输出」必须关联真实报告 ----------------


def test_trace_output_report_must_reference_own_report(client, admin_headers):
    task = _mk_task(client, admin_headers)
    other = _mk_task(client, admin_headers)
    tid = task["id"]

    # 1) 报告号不存在
    r = _add_trace(client, admin_headers, tid, node_code="output_report", ref_no="BG-NOT-EXIST")
    assert r["code"] == 60025, r

    # 2) 报告号为空
    r = _add_trace(client, admin_headers, tid, node_code="output_report", ref_no="")
    assert r["code"] == 60025, r

    # 3) 报告存在但属于别的任务
    other_no = _mk_report(other["id"])
    r = _add_trace(client, admin_headers, tid, node_code="output_report", ref_no=other_no)
    assert r["code"] == 60025, r

    # 4) 报告已软删
    deleted_no = _mk_report(tid, deleted=1)
    r = _add_trace(client, admin_headers, tid, node_code="output_report", ref_no=deleted_no)
    assert r["code"] == 60025, r

    # 5) 本任务的报告 → 通过，并回显报告的权威状态
    own_no = _mk_report(tid, status="uploaded")
    r = _add_trace(client, admin_headers, tid, node_code="output_report", ref_no=own_no)
    assert r["code"] == 0, r
    data = r["data"]
    assert data["refNo"] == own_no
    assert data["refLinked"] is True
    assert data["refStatus"] == "uploaded"
    assert data["refId"]

    # 6) 报告状态变了 → 追溯行跟着变（状态以 rpt_report 为准，追溯行只回显）
    _set_report_status(own_no, "sealed")
    lst = client.get(f"/api/v1/task/tasks/{tid}/traces", headers=admin_headers).json()
    assert lst["code"] == 0, lst
    assert lst["data"]["items"][0]["refStatus"] == "sealed"

    flow = client.get(f"/api/v1/task/tasks/{tid}/operation-flow", headers=admin_headers).json()
    assert flow["code"] == 0, flow
    node = next(n for n in flow["data"]["nodes"] if n["type"] == "trace")
    assert node["refStatus"] == "sealed"
    assert node["refId"]


def test_trace_other_nodes_keep_free_text(client, admin_headers):
    """非「报告输出」节点没有可校验的单据，照旧接受自由文本（不误伤）。"""
    task = _mk_task(client, admin_headers)
    r = _add_trace(client, admin_headers, task["id"], node_code="input", ref_no="REQ-001")
    assert r["code"] == 0, r
    assert r["data"]["refNo"] == "REQ-001"
    assert r["data"]["refLinked"] is False
    assert r["data"]["refStatus"] == ""
    assert r["data"]["refId"] is None
