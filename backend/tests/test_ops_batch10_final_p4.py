"""最终 P4 收尾测试：F02 样品属性/留样/销毁/破坏门禁、F04 培训转授权草稿、F05 学习园地 ACL 与 AI 知识库检索权限过滤。"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.exceptions import BizException
from app.core.security import create_access_token
from app.modules.aicenter import knowledge as ai_kb
from app.modules.aicenter.models import KnowledgeEntry
from app.modules.auth.models import User
from app.modules.ehs.models import DestroyRecord
from app.modules.hr.models import HrAuthorization, LearningRecord, TrainingCourse, TrainingRecord
from app.modules.hr.training_service import scan_training_expiry
from app.modules.knowledge import service as ks
from app.modules.knowledge.models import Document, Permission, Space
from app.modules.opsitem.models import OpsActionItem
from app.modules.settings import service as settings_svc
from app.modules.task.models import Task, TaskSample, TaskSampleFlow
from app.modules.task.sample_lifecycle import scan_sample_retention_due


def _headers_for(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid, roles=[])}"}


def test_sample_f02_lifecycle_destructive_and_disposal(client, admin_headers, db):
    suf = uuid4().hex[:8]
    t = Task(task_name=f"样品试验任务{suf}", task_no=f"TS{suf}"[:20], status="in_progress", create_by=1, update_by=1)
    db.add(t)
    db.flush()
    s = TaskSample(task_id=t.id, sample_no=f"{t.task_no}-01", name="留样样块", in_stock="in", create_by=1, update_by=1)
    db.add(s)
    db.flush()
    sid, tid = s.id, t.id
    db.commit()
    destroy_id = None
    try:
        r = client.put(
            f"/api/v1/task/samples/{sid}/lifecycle",
            json={
                "ownerType": "customer",
                "storageCondition": "恒温恒湿 23±2C",
                "retentionUntil": (date.today() + timedelta(days=10)).isoformat(),
                "destructiveAllowed": 0,
            },
            headers=admin_headers,
        ).json()
        assert r["code"] == 0 and r["data"]["storageCondition"].startswith("恒温"), r

        # 样品列表/详情序列化也带出 5 属性
        lst = client.get(f"/api/v1/task/samples?q={t.task_no}", headers=admin_headers).json()
        row0 = next(x for x in lst["data"]["items"] if x["id"] == sid)
        assert row0["retentionUntil"] and row0["destructiveAllowed"] == 0 and row0["disposedAt"] == ""

        # 破坏性试验：未授权无说明拒绝；有说明软确认放行；硬开关开启拦截
        bad_dc = client.post(f"/api/v1/task/samples/{sid}/destructive-check", json={}, headers=admin_headers).json()
        assert bad_dc["code"] != 0
        ok_dc = client.post(
            f"/api/v1/task/samples/{sid}/destructive-check",
            json={"note": "客户邮件回复同意局部取样破坏试验"},
            headers=admin_headers,
        ).json()
        assert ok_dc["code"] == 0 and ok_dc["data"]["mode"] == "soft_confirm"

        settings_svc.set_value(db, "sample.destructive_gate_enabled", "true", user_id=1)
        db.commit()
        hard_dc = client.post(
            f"/api/v1/task/samples/{sid}/destructive-check",
            json={"note": "硬门禁下普通说明不可放行"},
            headers=admin_headers,
        ).json()
        assert hard_dc["code"] != 0
        settings_svc.set_value(db, "sample.destructive_gate_enabled", "false", user_id=1)
        db.commit()

        # 授权标记置 1 后直接 granted
        client.put(
            f"/api/v1/task/samples/{sid}/lifecycle",
            json={"destructiveAllowed": 1},
            headers=admin_headers,
        )
        g_dc = client.post(f"/api/v1/task/samples/{sid}/destructive-check", json={}, headers=admin_headers).json()
        assert g_dc["code"] == 0 and g_dc["data"]["mode"] == "granted"

        # 留样扫描产生事项
        res_sc = scan_sample_retention_due(db)
        assert res_sc["count"] >= 1
        db.flush()
        item = db.scalar(select(OpsActionItem).where(OpsActionItem.dedupe_key.like(f"sample_retention:{sid}:%")))
        assert item is not None and item.item_type == "sample_retention_due"
        db.commit()

        # 预填销毁草稿：样品未立即处置；销毁单达到 destroyed 后凭 destroyId 闭环
        d1 = client.post(
            f"/api/v1/task/samples/{sid}/dispose",
            json={"mode": "destroy", "note": "留样期满客户同意报废"},
            headers=admin_headers,
        ).json()
        assert d1["code"] == 0 and d1["data"]["sampleDisposed"] is False and d1["data"]["destroyDraft"]
        destroy_id = d1["data"]["destroyDraft"]["id"]

        # 销毁单未执行时传 destroyId 拒绝
        early = client.post(
            f"/api/v1/task/samples/{sid}/dispose",
            json={"mode": "destroy", "destroyId": destroy_id, "note": "尝试未销毁先闭环"},
            headers=admin_headers,
        ).json()
        assert early["code"] != 0

        dr = db.get(DestroyRecord, destroy_id)
        assert dr is not None and dr.destroy_no.startswith("DS") and dr.status == "draft"
        dr.status = "destroyed"
        db.commit()

        done_d = client.post(
            f"/api/v1/task/samples/{sid}/dispose",
            json={"mode": "destroy", "destroyId": destroy_id, "note": "销毁执行完毕见证记录已核"},
            headers=admin_headers,
        ).json()
        assert done_d["code"] == 0 and done_d["data"]["sampleDisposed"] is True

        # 已处置后禁止修改属性
        after_edit = client.put(
            f"/api/v1/task/samples/{sid}/lifecycle",
            json={"storageCondition": "改条件测试"},
            headers=admin_headers,
        ).json()
        assert after_edit["code"] != 0
    finally:
        db.rollback()
        settings_svc.set_value(db, "sample.destructive_gate_enabled", "false", user_id=1)
        for it in db.scalars(select(OpsActionItem).where(OpsActionItem.dedupe_key.like("sample_retention:%"))).all():
            db.delete(it)
        for fl in db.scalars(select(TaskSampleFlow).where(TaskSampleFlow.sample_id == sid)).all():
            db.delete(fl)
        s_row = db.get(TaskSample, sid)
        if s_row is not None:
            db.delete(s_row)
        t_row = db.get(Task, tid)
        if t_row is not None:
            db.delete(t_row)
        if destroy_id:
            dr_row = db.get(DestroyRecord, destroy_id)
            if dr_row is not None:
                db.delete(dr_row)
        db.commit()


def test_training_courses_records_to_auth_draft(client, admin_headers, db):
    suf = uuid4().hex[:8]
    admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
    assert admin is not None
    uid = admin.id
    course_id = None
    rec_id = None
    auth_id = None
    try:
        c_res = client.post(
            "/api/v1/hr/training-courses",
            json={
                "title": f"风洞试验上岗培训{suf}",
                "category": "method",
                "stdCodes": "GB/T-WT-001",
                "authType": "test_item",
                "validMonths": 12,
                "passScore": 80,
                "hours": 16,
            },
            headers=admin_headers,
        ).json()
        assert c_res["code"] == 0 and c_res["data"]["courseNo"].startswith("TC"), c_res
        course_id = c_res["data"]["id"]

        # 分数 60 < 合格线 80 判 pass 被拒绝
        low = client.post(
            "/api/v1/hr/training-records",
            json={"courseId": course_id, "userId": uid, "examScore": 60, "result": "pass"},
            headers=admin_headers,
        ).json()
        assert low["code"] != 0

        ok = client.post(
            "/api/v1/hr/training-records",
            json={"courseId": course_id, "userId": uid, "examScore": 92, "result": "pass"},
            headers=admin_headers,
        ).json()
        assert ok["code"] == 0 and ok["data"]["recordNo"].startswith("TR") and ok["data"]["expireDate"]
        rec_id = ok["data"]["id"]

        # 未确认不能直接转授权
        bad_auth = client.post(
            f"/api/v1/hr/training-records/{rec_id}/apply-authorization", json={}, headers=admin_headers
        ).json()
        assert bad_auth["code"] != 0

        conf = client.post(f"/api/v1/hr/training-records/{rec_id}/confirm", json={}, headers=admin_headers).json()
        assert conf["code"] == 0 and conf["data"]["status"] == "confirmed"

        # 确认后考核成绩锁定
        locked = client.put(
            f"/api/v1/hr/training-records/{rec_id}", json={"examScore": 10}, headers=admin_headers
        ).json()
        assert locked["code"] != 0

        # 一键生成授权草稿：不提交不激活（draft 状态）且幂等
        a1 = client.post(
            f"/api/v1/hr/training-records/{rec_id}/apply-authorization", json={}, headers=admin_headers
        ).json()
        assert a1["code"] == 0 and a1["data"]["authStatus"] == "draft"
        auth_id = a1["data"]["authId"]
        a2 = client.post(
            f"/api/v1/hr/training-records/{rec_id}/apply-authorization", json={}, headers=admin_headers
        ).json()
        assert a2["data"]["authId"] == auth_id

        db.rollback()
        db.expire_all()
        ha = db.get(HrAuthorization, auth_id)
        assert ha is not None and ha.status == "draft" and "GB/T-WT-001" in (ha.scope_method or "")

        # 培训到期扫描生成提醒事项且不自动暂停授权
        rec_db = db.get(TrainingRecord, rec_id)
        rec_db.expire_date = date.today() + timedelta(days=5)
        db.commit()
        sc = scan_training_expiry(db)
        assert sc["count"] >= 1
        db.flush()
        assert (
            db.scalar(select(OpsActionItem).where(OpsActionItem.dedupe_key.like(f"training_expire:{rec_id}:%")))
            is not None
        )
        db.commit()
        db.rollback()
        db.expire_all()
        assert db.get(HrAuthorization, auth_id).status == "draft"
    finally:
        db.rollback()
        for it in db.scalars(select(OpsActionItem).where(OpsActionItem.dedupe_key.like("training_expire:%"))).all():
            db.delete(it)
        if rec_id:
            r0 = db.get(TrainingRecord, rec_id)
            if r0 is not None:
                db.delete(r0)
        if course_id:
            c0 = db.get(TrainingCourse, course_id)
            if c0 is not None:
                db.delete(c0)
        if auth_id:
            a0 = db.get(HrAuthorization, auth_id)
            if a0 is not None:
                db.delete(a0)
        db.commit()


def test_learning_garden_acl_review_and_ai_retrieval_filter(client, admin_headers, db, monkeypatch):
    suf = uuid4().hex[:8]
    admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
    assert admin is not None

    u_ok = User(
        username=f"lrn_ok{suf}", password_hash="x", name=f"学员甲{suf}", status="enabled", create_by=1, update_by=1
    )
    u_no = User(
        username=f"lrn_no{suf}", password_hash="x", name=f"学员乙{suf}", status="enabled", create_by=1, update_by=1
    )
    sp = Space(
        name=f"学习测试空间{suf}",
        type="personal",
        owner_id=admin.id,
        owner_name=admin.name,
        status="enabled",
        create_by=admin.id,
        update_by=admin.id,
    )
    db.add_all([u_ok, u_no, sp])
    db.flush()
    doc = Document(
        title=f"风洞标准宣贯教材{suf}",
        code=f"DOC-{suf}"[:30],
        space_id=sp.id,
        owner_id=admin.id,
        owner_name=admin.name,
        ext="txt",
        size=120,
        status="published",
        summary="学习资料摘要",
        create_by=admin.id,
        update_by=admin.id,
    )
    db.add(doc)
    db.flush()
    perm_row = Permission(
        resource_type="document",
        resource_id=doc.id,
        subject_type="user",
        subject_id=u_ok.id,
        subject_name=u_ok.name,
        effect="allow",
        perm="read",
        actions="browse,preview,download",
        propagate=1,
        create_by=admin.id,
        update_by=admin.id,
    )
    db.add(perm_row)
    db.flush()
    uok_id, uno_id, sp_id, doc_id = u_ok.id, u_no.id, sp.id, doc.id
    db.commit()

    # mock 预览抽文本（ACL assert_doc_cap 仍真实执行）
    monkeypatch.setattr(
        ks, "document_preview", lambda _db, _row: {"kind": "text", "text": f"风洞试验标准学习正文 {suf}"}
    )

    ok_h = _headers_for(uok_id)
    no_h = _headers_for(uno_id)
    try:
        # 被 ACL 授权用户可列出与预览；未被授权用户不可见也不能预览
        m_ok = client.get("/api/v1/hr/learning/materials?q=" + suf, headers=ok_h).json()
        assert m_ok["code"] == 0 and any(x["id"] == doc_id for x in m_ok["data"]["items"]), m_ok
        m_no = client.get("/api/v1/hr/learning/materials?q=" + suf, headers=no_h).json()
        assert all(x["id"] != doc_id for x in m_no["data"]["items"]), m_no
        pv_no = client.get(f"/api/v1/hr/learning/preview/{doc_id}", headers=no_h).json()
        assert pv_no["code"] != 0, pv_no

        # 未授权用户提交学习记录同样被 ACL 拒绝
        bad_rec = client.post(
            "/api/v1/hr/learning/records",
            json={"resourceId": doc_id, "durationMinutes": 30, "progressPct": 100},
            headers=no_h,
        ).json()
        assert bad_rec["code"] != 0

        # 授权用户自报学习记录 → 普通员工无权认定学时；管理员认定学时
        lr = client.post(
            "/api/v1/hr/learning/records",
            json={"resourceId": doc_id, "durationMinutes": 60, "progressPct": 100, "note": "完成通读并做笔记"},
            headers=ok_h,
        ).json()
        assert lr["code"] == 0 and lr["data"]["userId"] == uok_id and lr["data"]["status"] == "draft"
        lid = lr["data"]["id"]
        not_allowed_review = client.post(
            f"/api/v1/hr/learning/records/{lid}/review",
            json={"action": "confirm", "confirmedHours": 1},
            headers=ok_h,
        ).json()
        assert not_allowed_review["code"] != 0

        ok_review = client.post(
            f"/api/v1/hr/learning/records/{lid}/review",
            json={"action": "confirm", "confirmedHours": 1.5},
            headers=admin_headers,
        ).json()
        assert (
            ok_review["code"] == 0
            and ok_review["data"]["confirmedHours"] == 1.5
            and ok_review["data"]["status"] == "confirmed"
        )

        # 学习资料显式收录进 AI 知识库：默认仅创建人可见（除非指定角色），绝不默认全员
        ai_s = client.post(
            "/api/v1/hr/learning/ai-sync",
            json={"documentId": doc_id},
            headers=admin_headers,
        ).json()
        assert ai_s["code"] == 0 and ai_s["data"]["visibility"] == "creator", ai_s
    finally:
        db.rollback()
        for lr_row in db.scalars(select(LearningRecord).where(LearningRecord.resource_id == doc_id)).all():
            db.delete(lr_row)
        for e in db.scalars(select(KnowledgeEntry).where(KnowledgeEntry.category == "learning_sync")).all():
            db.delete(e)
        for p in db.scalars(
            select(Permission).where(Permission.resource_type == "document", Permission.resource_id == doc_id)
        ).all():
            db.delete(p)
        d_row = db.get(Document, doc_id)
        if d_row is not None:
            db.delete(d_row)
        sp_row = db.get(Space, sp_id)
        if sp_row is not None:
            db.delete(sp_row)
        for uid in (uok_id, uno_id):
            ur = db.get(User, uid)
            if ur is not None:
                db.delete(ur)
        db.commit()

    # ---- 批复 6：AI 知识库检索权限过滤（ask/search/search_entries 全口径） ----
    suf2 = uuid4().hex[:8]
    tag_kw = f"KW{suf2}"
    e_all = KnowledgeEntry(
        title=f"公开条目 {tag_kw}",
        category="t",
        content=f"{tag_kw} 全员公开内容",
        visibility="all",
        visible_roles="",
        create_by=admin.id,
    )
    e_cre = KnowledgeEntry(
        title=f"创建人条目 {tag_kw}",
        category="t",
        content=f"{tag_kw} 创建人私密内容",
        visibility="creator",
        visible_roles="",
        create_by=admin.id,
    )
    e_role = KnowledgeEntry(
        title=f"角色条目 {tag_kw}",
        category="t",
        content=f"{tag_kw} 指定角色内容",
        visibility="role",
        visible_roles="role_secret_only",
        create_by=admin.id,
    )
    u_plain = User(username=f"aip{suf2}", password_hash="x", name="普通甲", status="enabled", create_by=1, update_by=1)
    db.add_all([e_all, e_cre, e_role, u_plain])
    db.flush()
    up_id = u_plain.id
    # 给普通用户 u_plain 授予角色 role_secret_only（通过 monkeypatch role_codes property 或直接 patch _active_roles）
    ids = [e_all.id, e_cre.id, e_role.id]
    try:
        db.commit()
        # 超管可见全部 3 条
        r_admin = ai_kb.search_entries(db, tag_kw, limit=10, user=admin)
        assert len([x for x in r_admin if x.id in ids]) == 3

        # 无角色普通用户（非创建人）：只能看到 all 条目
        up1 = db.get(User, up_id)
        db.rollback()
        db.expire_all()
        up1 = db.get(User, up_id)
        r_plain = ai_kb.search_entries(db, tag_kw, limit=10, user=up1)
        got_ids = {x.id for x in r_plain}
        assert e_all.id in got_ids and e_cre.id not in got_ids and e_role.id not in got_ids

        # user=None（无用户上下文）只放行公开条目（限定本用例条目，避免随机 2-gram 撞上其它残留公开条目）
        r_none = ai_kb.search_entries(db, tag_kw, limit=10, user=None)
        assert {x.id for x in r_none if x.id in ids} == {e_all.id}

        # 指定 role_secret_only 角色的普通用户可以看到 role 条目但看不到 creator 条目
        class _FakeUser:
            id = 999999
            role_codes = ["role_secret_only"]

        r_role = ai_kb.search_entries(db, tag_kw, limit=10, user=_FakeUser())  # type: ignore[arg-type]
        r_role_ids = {x.id for x in r_role}
        assert e_all.id in r_role_ids and e_role.id in r_role_ids and e_cre.id not in r_role_ids

        # 问答接口 ask 同样过滤（monkeypatch gateway_chat 使其返回草稿文本）
        monkeypatch.setattr("app.modules.aicenter.knowledge.ai_svc.feature_enabled", lambda *_a, **_k: False)
        ans_plain = ai_kb.ask(db, up1, tag_kw)
        src_ids = {s["id"] for s in ans_plain["sources"]}
        assert e_all.id in src_ids and e_cre.id not in src_ids and e_role.id not in src_ids

        # role 空角色配置创建被拒绝
        from types import SimpleNamespace

        with pytest.raises(BizException):
            ai_kb.create_entry(
                db, SimpleNamespace(title="空角色", category="", content="x", visibility="role", visible_roles=""), up1
            )
        db.rollback()
    finally:
        db.rollback()
        for i in ids:
            row = db.get(KnowledgeEntry, i)
            if row is not None:
                db.delete(row)
        uu = db.get(User, up_id)
        if uu is not None:
            db.delete(uu)
        db.commit()
