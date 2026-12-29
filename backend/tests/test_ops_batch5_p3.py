"""P3 集成真实通道与 Outbox 异步执行 + G-09 审批中心维度与运营工作台指标测试。"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
from sqlalchemy import func, select

from app.modules.admin.models import Role, UserRole
from app.modules.approval import service as ap_svc
from app.modules.approval.models import ApprovalInstance, ApprovalRecord, ApprovalTask
from app.modules.auth.models import User
from app.modules.integration import executor as intg_exec
from app.modules.integration import outbox
from app.modules.integration import router as intg_router
from app.modules.integration.models import IntgJob, IntgLink
from app.modules.opsitem.models import OpsActionItem
from app.modules.settings import service as settings_svc


def _set_cfg(db, key: str, value: str, uid: int) -> None:
    settings_svc.set_value(db, key, value, user_id=uid)


def test_outbox_idempotency_and_unready_policy(db):
    suf = uuid4().hex[:8]
    idem = f"p3-outbox-{suf}"
    uid = 1
    orig_unready = settings_svc.get_value(db, "integration.unready_policy") or "skip"
    orig_auto = settings_svc.get_value(db, "integration.auto_enqueue.enabled") or "false"
    link = db.scalar(select(IntgLink).where(IntgLink.link_key == "wecom", IntgLink.deleted == 0))
    assert link is not None
    orig_status = link.status
    created_ids: list[int] = []
    try:
        _set_cfg(db, "integration.auto_enqueue.enabled", "false", uid)
        assert outbox.enqueue(db, "wecom", "contract", f"C-{suf}", {"title": "t"}, idempotency_key=idem) is None

        link.status = "disabled"
        db.flush()
        _set_cfg(db, "integration.unready_policy", "skip", uid)
        assert (
            outbox.enqueue(db, "wecom", "contract", f"C-{suf}", {"title": "t"}, idempotency_key=idem, force=True)
            is None
        )

        _set_cfg(db, "integration.unready_policy", "queue", uid)
        j1 = outbox.enqueue(db, "wecom", "contract", f"C-{suf}", {"title": "t"}, idempotency_key=idem, force=True)
        assert j1 is not None and j1.status == "queued" and j1.id
        created_ids.append(j1.id)
        j2 = outbox.enqueue(db, "wecom", "contract", f"C-{suf}", {"title": "changed"}, idempotency_key=idem, force=True)
        assert j2 is not None and j2.id == j1.id and j2.payload == j1.payload
        cnt = db.scalar(
            select(func.count())
            .select_from(IntgJob)
            .where(IntgJob.link_key == "wecom", IntgJob.idempotency_key == idem)
        )
        assert cnt == 1
    finally:
        db.rollback()
        for jid in created_ids:
            row = db.get(IntgJob, jid)
            if row is not None:
                db.delete(row)
        lk = db.scalar(select(IntgLink).where(IntgLink.link_key == "wecom", IntgLink.deleted == 0))
        if lk is not None:
            lk.status = orig_status
        _set_cfg(db, "integration.unready_policy", orig_unready, uid)
        _set_cfg(db, "integration.auto_enqueue.enabled", orig_auto, uid)
        db.commit()


def test_run_queued_jobs_status_branches(db, monkeypatch):
    suf = uuid4().hex[:8]
    created_ids: list[int] = []
    wlink = db.scalar(select(IntgLink).where(IntgLink.link_key == "wecom", IntgLink.deleted == 0))
    elink = db.scalar(select(IntgLink).where(IntgLink.link_key == "email", IntgLink.deleted == 0))
    assert wlink is not None and elink is not None
    orig_w, orig_e = wlink.status, elink.status

    # 后台 worker 使用独立 Session，先把连接状态提交到库
    wlink.status = "active"
    elink.status = "disabled"
    db.commit()

    def fake_exec(_db, job):
        marker = job.biz_no
        if marker.startswith("net-"):
            raise intg_exec.ChannelError("network", "模拟网络不可达")
        if marker.startswith("to-"):
            raise httpx.ReadTimeout("read timed out")
        return {"channel": "wecom", "sent": [1]}

    monkeypatch.setattr(intg_exec, "execute_job_payload", fake_exec)
    monkeypatch.setattr("app.modules.settings.service.wecom_ready", lambda _db: True)

    try:
        for tag in ("ok", "net", "to", "off"):
            lk = "email" if tag == "off" else "wecom"
            j = IntgJob(
                link_key=lk,
                direction="outbound",
                biz_type="p3_test",
                biz_no=f"{tag}-{suf}",
                payload="{}",
                status="queued",
                attempt=0,
                max_attempts=3,
                last_error="",
                result="",
                requested_by="test",
                idempotency_key=f"p3-run-{suf}-{tag}",
                next_retry_at=datetime.now() - timedelta(minutes=1),
                create_by=0,
                update_by=0,
            )
            db.add(j)
            db.flush()
            created_ids.append(j.id)
        db.commit()

        res = intg_exec.run_queued_jobs(limit=50)
        assert res["done"] >= 1 and res["requeued"] >= 1

        db.rollback()
        jobs = {db.get(IntgJob, i).biz_no: db.get(IntgJob, i) for i in created_ids if db.get(IntgJob, i)}
        ok_job = jobs.get(f"ok-{suf}")
        net_job = jobs.get(f"net-{suf}")
        to_job = jobs.get(f"to-{suf}")
        off_job = jobs.get(f"off-{suf}")
        assert ok_job is not None and ok_job.status == "done" and "sent" in (ok_job.result or "")
        assert net_job is not None and net_job.status == "queued" and net_job.error_kind == "network"
        assert net_job.next_retry_at is not None and net_job.next_retry_at > datetime.now()
        assert to_job is not None and to_job.status == "failed" and to_job.error_kind == "uncertain"
        assert off_job is not None and off_job.status == "queued" and int(off_job.attempt or 0) == 0

        item = db.scalar(
            select(OpsActionItem).where(OpsActionItem.dedupe_key == f"job:{to_job.id}", OpsActionItem.deleted == 0)
        )
        assert item is not None and item.item_type == "intg_failed"
    finally:
        db.rollback()
        for iid in created_ids:
            item = db.scalar(select(OpsActionItem).where(OpsActionItem.dedupe_key == f"job:{iid}"))
            if item is not None:
                db.delete(item)
            row = db.get(IntgJob, iid)
            if row is not None:
                db.delete(row)
        lk_w = db.scalar(select(IntgLink).where(IntgLink.link_key == "wecom", IntgLink.deleted == 0))
        lk_e = db.scalar(select(IntgLink).where(IntgLink.link_key == "email", IntgLink.deleted == 0))
        if lk_w:
            lk_w.status = orig_w
        if lk_e:
            lk_e.status = orig_e
        db.commit()


def test_link_test_endpoint_email_and_wecom_failure(client, admin_headers, db, monkeypatch):
    elink = db.scalar(select(IntgLink).where(IntgLink.link_key == "email", IntgLink.deleted == 0))
    wlink = db.scalar(select(IntgLink).where(IntgLink.link_key == "wecom", IntgLink.deleted == 0))
    assert elink is not None and wlink is not None
    elid, wlid = elink.id, wlink.id

    monkeypatch.setattr(intg_router, "send_email", lambda *_a, **_k: "real")
    r = client.post(
        f"/api/v1/integration/links/{elid}/test", json={"toEmail": "ops@example.com"}, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["code"] == 0, r.text
    db.rollback()
    row = db.get(IntgLink, elid)
    assert row is not None and row.last_test_at is not None and "ops@example.com" in (row.last_test_result or "")

    monkeypatch.setattr(intg_router, "send_email", lambda *_a, **_k: "debug")
    r2 = client.post(
        f"/api/v1/integration/links/{elid}/test", json={"toEmail": "ops@example.com"}, headers=admin_headers
    )
    assert r2.json()["code"] != 0
    db.rollback()
    row = db.get(IntgLink, elid)
    assert row is not None and "调试" in (row.last_test_result or "")

    monkeypatch.setattr("app.modules.settings.service.wecom_ready", lambda _db: False)
    r3 = client.post(f"/api/v1/integration/links/{wlid}/test", json={"userId": 1}, headers=admin_headers)
    assert r3.json()["code"] != 0
    db.rollback()
    wrow = db.get(IntgLink, wlid)
    assert wrow is not None and wrow.last_test_at is not None


def _make_instance(db, suf: str, bb: str | None, initiator_id: int, status: str = "running") -> ApprovalInstance:
    inst = ApprovalInstance(
        biz_type="task",
        biz_id=900000 + abs(hash((suf, bb or ""))) % 1000000,
        definition_id=None,
        definition_code="p3_test_flow",
        title=f"P3审批{suf}-{bb}",
        biz_block=bb,
        status=status,
        current_seq=1,
        current_node_ids="",
        variables="{}",
        initiator_id=initiator_id,
        initiator_name="测试发起人",
        form_snapshot="{}",
        create_by=initiator_id,
        update_by=initiator_id,
    )
    db.add(inst)
    db.flush()
    return inst


def test_approval_biz_block_filter_center_scope_and_enrich(client, admin_headers, db):
    suf = uuid4().hex[:8]
    admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
    assert admin is not None

    role = Role(
        name=f"P3中心角色{suf}",
        code=f"p3_role_{suf}",
        data_scope="all",
        status="enabled",
        center_scope="wt",
        create_by=admin.id,
        update_by=admin.id,
    )
    u = User(
        username=f"p3u{suf}",
        password_hash="x",
        name=f"P3用户{suf}",
        status="enabled",
        create_by=admin.id,
        update_by=admin.id,
    )
    db.add(role)
    db.add(u)
    db.flush()
    ur = UserRole(user_id=u.id, role_id=role.id, create_by=admin.id, update_by=admin.id)
    db.add(ur)

    inst_wt = _make_instance(db, suf + "wt", "windtunnel_dept", admin.id, "running")
    inst_mc = _make_instance(db, suf + "mc", "model_center", admin.id, "running")
    inst_gen = _make_instance(db, suf + "gen", None, admin.id, "running")
    db.add(
        ApprovalTask(
            instance_id=inst_wt.id,
            seq=1,
            node_name="中心审批",
            node_type="approval",
            task_kind="approval",
            assignee_id=admin.id,
            assignee_name=admin.name,
            status="pending",
            comment="",
            create_by=admin.id,
            update_by=admin.id,
        )
    )
    db.add(
        ApprovalRecord(
            instance_id=inst_wt.id,
            seq=1,
            node_name="初审",
            action="reject",
            operator_id=admin.id,
            operator_name=admin.name,
            comment="资料不全退回补充",
            payload="",
            at=datetime.now(),
            create_by=admin.id,
            update_by=admin.id,
        )
    )
    db.commit()
    ids = [inst_wt.id, inst_mc.id, inst_gen.id]
    page = SimpleNamespace(page=1, size=100)
    u_id = u.id
    role_id = role.id

    try:
        res_todo = ap_svc.list_tasks(db, admin, page, tab="todo", biz_block="windtunnel_dept")
        counts = ap_svc.task_counts(db, admin, biz_block="windtunnel_dept")
        assert counts["todo"] == res_todo["total"]
        assert any(it["instanceId"] == inst_wt.id for it in res_todo["items"])
        assert not any(it["instanceId"] == inst_mc.id for it in res_todo["items"])
        row_wt = next(it for it in res_todo["items"] if it["instanceId"] == inst_wt.id)
        assert row_wt["bizBlock"] == "windtunnel_dept" and row_wt["bizBlockLabel"]
        assert row_wt["rejectReason"] == "资料不全退回补充"
        assert row_wt["pendingHours"] is not None and row_wt["slaLevel"] in ("normal", "warn", "overdue")

        res_init = ap_svc.list_tasks(db, admin, page, tab="initiated", biz_block="model_center")
        assert all(it["instanceId"] != inst_wt.id for it in res_init["items"])
        assert any(it["instanceId"] == inst_mc.id for it in res_init["items"])

        db.expire_all()
        u_plain = db.get(User, u_id)
        assert u_plain is not None and u_plain.role_codes == [f"p3_role_{suf}"]
        c_wt = ap_svc.list_tasks(db, u_plain, page, tab="todo", view_scope="center")
        got_ids = {it["instanceId"] for it in c_wt["items"]}
        assert inst_wt.id in got_ids and inst_mc.id not in got_ids
        assert all(it["canAct"] is False for it in c_wt["items"])

        # 未配置 center_scope 的角色不给全公司审批（fail-closed）
        role_obj = db.get(Role, role.id)
        role_obj.center_scope = ""
        db.flush()
        db.expire_all()
        u_noscope = db.get(User, u_id)
        c_empty = ap_svc.list_tasks(db, u_noscope, page, tab="todo", view_scope="center")
        assert c_empty["total"] == 0 and c_empty["items"] == []

        h = client.get(
            "/api/v1/approval/tasks?tab=initiated&bizBlock=windtunnel_dept&size=100", headers=admin_headers
        ).json()
        assert h["code"] == 0 and all(it["bizBlock"] == "windtunnel_dept" for it in h["data"]["items"])
        exp = client.get("/api/v1/approval/tasks/export?tab=initiated&bizBlock=windtunnel_dept", headers=admin_headers)
        assert exp.status_code == 200 and len(exp.content) > 0
        cc = client.get("/api/v1/approval/cc?bizBlock=windtunnel_dept", headers=admin_headers).json()
        assert cc["code"] == 0

        m = client.get("/api/v1/workbench/ops-metrics?center=wt", headers=admin_headers).json()
        assert m["code"] == 0 and m["data"]["center"] == "wt" and m["data"]["bizBlock"] == "windtunnel_dept"
        assert "taskInProgress" in m["data"] and "openOpsItems" in m["data"]
    finally:
        db.rollback()
        for iid in ids:
            for t in db.scalars(select(ApprovalTask).where(ApprovalTask.instance_id == iid)).all():
                db.delete(t)
            for r in db.scalars(select(ApprovalRecord).where(ApprovalRecord.instance_id == iid)).all():
                db.delete(r)
            inst = db.get(ApprovalInstance, iid)
            if inst is not None:
                db.delete(inst)
        from sqlalchemy import delete as sa_delete

        db.execute(sa_delete(UserRole).where(UserRole.role_id == role_id))
        db.flush()
        u_row = db.get(User, u_id)
        if u_row is not None:
            db.delete(u_row)
        role_row = db.get(Role, role_id)
        if role_row is not None:
            db.delete(role_row)
        db.commit()
