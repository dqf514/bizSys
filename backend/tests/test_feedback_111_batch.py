"""0.111.0 线上反馈批次回归测试：

- FB202612300009（#46）：OA 同步完成时不被覆盖回 running；`form:<key>` 组织审批人支持代提；
- FB202612300005（#42①②）：请假半天日期服务端权威重算天数（客户端错值/缺值被覆盖）；
- FB202612300007（#44）：月度考核分数填报隐藏且服务端防伪造、节点必填与 0-100 校验、已办列表下发 score；
- FB202612300001（#38）：评审客户/HMVIC 参与人分类、统一附件上传绑定下载；
- FB202612300002（#39）：工艺模板增删改/复制、行排序与字段自定义、工种/设备分列各自工时。
"""

import json
import uuid

from sqlalchemy import text

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.admin.models import Dept, UserDept, UserRole
from app.modules.approval import engine
from app.modules.approval import service as approval_svc
from app.modules.approval.schemas import DefinitionIn, NodeIn
from app.modules.auth.models import User
from app.modules.oa import service as oa_svc
from app.modules.oa.models import OaForm, OaInstance
from app.modules.project.models import ProcessTemplate, ProcessTemplateItem, Project


def _uniq(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _new_user(db, dept_id: int | None = None, leader: bool = False, with_super: bool = False) -> User:
    tag = uuid.uuid4().hex[:6]
    u = User(
        username=f"ut111{tag}",
        name=f"UT111{tag}",
        password_hash=hash_password("Ut111Test@123"),
        dept_id=dept_id,
        status="enabled",
    )
    db.add(u)
    db.flush()
    if dept_id:
        db.add(UserDept(user_id=u.id, dept_id=dept_id, is_primary=1, is_leader=1 if leader else 0))
    if with_super:
        role_id = db.scalar(text("SELECT id FROM sys_role WHERE code = 'super' AND deleted = 0 LIMIT 1"))
        db.add(UserRole(user_id=u.id, role_id=role_id))
    db.flush()
    return u


def _headers_for(client, username: str, password: str = "Ut111Test@123") -> dict:
    from app.core.redis import get_redis

    cid = client.get("/api/v1/auth/captcha").json()["data"]["captchaId"]
    captcha_text = get_redis().get(f"captcha:{cid}")
    login = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, "captchaId": cid, "captchaText": captcha_text},
    ).json()
    assert login["code"] == 0, login
    return {"Authorization": f"Bearer {login['data']['access_token']}"}


def _purge_flow(db, form_ids: list[int], def_ids: list[int]) -> None:
    db.rollback()
    marks_flow = ",".join(str(int(i)) for i in def_ids) if def_ids else "-1"
    flow_ids = {
        int(r[0])
        for r in db.execute(text(f"SELECT id FROM approval_instance WHERE definition_id IN ({marks_flow})")).all()
    }
    if form_ids:
        fmarks = ",".join(str(int(i)) for i in form_ids)
        for (oid,) in db.execute(text(f"SELECT id FROM oa_instance WHERE form_id IN ({fmarks})")).all():
            db.execute(text("DELETE FROM oa_instance WHERE id = :i"), {"i": oid})
    if flow_ids:
        fids = ",".join(str(i) for i in flow_ids)
        db.execute(text(f"DELETE FROM approval_task WHERE instance_id IN ({fids})"))
        db.execute(text(f"DELETE FROM approval_record WHERE instance_id IN ({fids})"))
        db.execute(text(f"DELETE FROM approval_cc WHERE instance_id IN ({fids})"))
        db.execute(text(f"DELETE FROM approval_instance WHERE id IN ({fids})"))
    if form_ids:
        fmarks = ",".join(str(int(i)) for i in form_ids)
        db.execute(text(f"DELETE FROM oa_form WHERE id IN ({fmarks})"))
    if def_ids:
        dmarks = ",".join(str(int(i)) for i in def_ids)
        db.execute(text(f"DELETE FROM approval_node WHERE definition_id IN ({dmarks})"))
        db.execute(text(f"DELETE FROM approval_definition WHERE id IN ({dmarks})"))
    db.commit()


def _cleanup_test_users() -> None:
    s = SessionLocal()
    try:
        rows = s.execute(text("SELECT id FROM sys_user WHERE username LIKE 'ut111%' AND deleted = 0")).all()
        ids = [int(r[0]) for r in rows]
        for uid in ids:
            u = s.get(User, uid)
            if u:
                u.username = f"#del{uid}"
                u.deleted = uid
                u.status = "disabled"
            s.execute(text("UPDATE sys_user_dept SET deleted = 1 WHERE user_id = :i"), {"i": uid})
            s.execute(text("DELETE FROM sys_user_role WHERE user_id = :i"), {"i": uid})
        dept_rows = s.execute(text("SELECT id FROM sys_dept WHERE code LIKE 'ut111D%'")).all()
        for (did,) in dept_rows:
            s.execute(text("DELETE FROM sys_user_dept WHERE dept_id = :d"), {"d": did})
            s.execute(text("UPDATE sys_dept SET deleted = 1 WHERE id = :d"), {"d": did})
        s.commit()
    finally:
        s.close()


# ---------------- #46 ----------------


def test_oa_auto_finished_flow_not_overwritten_to_running(client, db):
    dept = Dept(name=_uniq("部门"), code=_uniq("ut111D"), status="enabled")
    db.add(dept)
    db.flush()
    user = _new_user(db, dept_id=dept.id, leader=True, with_super=True)
    dept.manager_id = user.id
    db.commit()
    u_headers = _headers_for(client, user.username)
    form_def_id = 0
    form_id = 0
    try:
        body = DefinitionIn(
            code=_uniq("ut111af"),
            name="UT auto finish",
            biz_type="oa",
            enabled=1,
            options={"commentRequired": False},
            nodes=[
                NodeIn(
                    seq=1,
                    node_name="直接部门负责人",
                    node_type="approval",
                    approver_type="DEPT_LEADER",
                    approver_value="",
                )
            ],
        )
        out = approval_svc.create_definition(db, body)
        form_def_id = out["id"]
        form = OaForm(
            key=_uniq("ut111af"),
            name="同步直通测试表单",
            form_version=1,
            status="published",
            category="other",
            schema_json=json.dumps(
                {"fields": [{"key": "memo", "label": "说明", "type": "text", "required": True}]},
                ensure_ascii=False,
            ),
            flow_definition_id=form_def_id,
        )
        db.add(form)
        db.commit()
        form_id = form.id

        # 该部门负责人只有申请人自己 → DEPT_LEADER 自审豁免跳过 → engine.start 内同步 _finish(approved)
        r = client.post(
            "/api/v1/oa/instances",
            headers=u_headers,
            json={"formId": form_id, "data": {"memo": "hi"}},
        ).json()
        assert r["code"] == 0, r
        assert r["data"]["status"] == "approved", f"OA 同步审批完成后不能被覆盖回 running：{r}"

        # 草稿路径（原 status=draft，事件回写只认 running）同样应同步落 approved
        d = client.post(
            "/api/v1/oa/instances/draft",
            headers=u_headers,
            json={"formId": form_id, "data": {"memo": "d1"}},
        ).json()
        assert d["code"] == 0, d
        s = client.post(f"/api/v1/oa/instances/{d['data']['id']}/submit-draft", headers=u_headers, json={}).json()
        assert s["code"] == 0 and s["data"]["status"] == "approved", s
    finally:
        _purge_flow(db, [form_id], [form_def_id])
        _cleanup_test_users()


def test_form_subject_org_approver_proxy_submit(db):
    leader_a = _new_user(db)
    dept = Dept(name=_uniq("设备组"), code=_uniq("ut111DA"), status="enabled", manager_id=leader_a.id)
    db.add(dept)
    db.flush()
    db.add(UserDept(user_id=leader_a.id, dept_id=dept.id, is_primary=1, is_leader=1))
    leader_a.dept_id = dept.id
    traveler = _new_user(db, dept_id=dept.id)
    proxy = _new_user(db)
    def_ids: list[int] = []
    try:
        out = approval_svc.create_definition(
            db,
            DefinitionIn(
                code=_uniq("ut111fs"),
                name="外出人员负责人",
                biz_type="oa",
                enabled=1,
                options={"commentRequired": False},
                nodes=[
                    NodeIn(
                        seq=1,
                        node_name="直接部门负责人",
                        node_type="approval",
                        approver_type="DEPT_LEADER",
                        approver_value="form:traveler",
                    )
                ],
            ),
        )
        out2 = approval_svc.create_definition(
            db,
            DefinitionIn(
                code=_uniq("ut111fs2"),
                name="代理人为负责人",
                biz_type="oa",
                enabled=1,
                options={"commentRequired": False},
                nodes=[
                    NodeIn(
                        seq=1,
                        node_name="直接部门负责人",
                        node_type="approval",
                        approver_type="DEPT_LEADER",
                        approver_value="form:traveler",
                    )
                ],
            ),
        )
        def_ids = [out["id"], out2["id"]]
        inst = engine.start(
            db,
            biz_type="oa",
            biz_id=int(db.scalar(text("SELECT COALESCE(MAX(id), 1000000) + 1 FROM approval_instance"))),
            definition_id=out["id"],
            title="proxy travel",
            initiator=proxy,
            form_snapshot={"data": {"traveler": [traveler.id]}},
            variables={"traveler": [traveler.id]},
        )
        rows = db.execute(text("SELECT assignee_id FROM approval_task WHERE instance_id = :i"), {"i": inst.id}).all()
        assert len(rows) == 1 and rows[0][0] == leader_a.id, "应按外出人员找部门负责人而非代填发起人"

        traveler2 = _new_user(db, dept_id=dept.id)
        db.add(UserDept(user_id=proxy.id, dept_id=dept.id, is_primary=1, is_leader=1))
        db.flush()
        inst2 = engine.start(
            db,
            biz_type="oa",
            biz_id=int(db.scalar(text("SELECT COALESCE(MAX(id), 1000000) + 1 FROM approval_instance"))),
            definition_id=out2["id"],
            title="proxy as leader",
            initiator=proxy,
            form_snapshot={"data": {"traveler": [traveler2.id]}},
            variables={"traveler": [traveler2.id]},
        )
        t2 = list(
            db.scalars(
                text("SELECT id FROM approval_task WHERE instance_id = :i AND assignee_id = :u AND status = 'pending'"),
                {"i": inst2.id, "u": proxy.id},
            ).all()
        )
        assert len(t2) == 1, "代填负责人本人应收到待办，不被自审豁免误跳过"
        assert engine.approve(db, t2[0], proxy, comment="同意出差").status == "approved"
    finally:
        _purge_flow(db, [], def_ids)
        _cleanup_test_users()


# ---------------- #42 ----------------


def test_leave_auto_days_server_recomputed(db):
    user = db.get(User, db.scalar(text("SELECT id FROM sys_user WHERE username = 'manager1'")))
    form = OaForm(
        key=_uniq("ut111lv"),
        name="请假",
        form_version=1,
        status="published",
        category="other",
        schema_json=json.dumps(
            {
                "fields": [
                    {"key": "f1", "label": "请假类型", "type": "select", "options": ["年假", "事假"], "required": True},
                    {
                        "key": "f2",
                        "label": "请假",
                        "type": "daterange",
                        "props": {"halfDay": True, "autoDaysKey": "f5"},
                        "required": True,
                    },
                    {"key": "f5", "label": "请假天数", "type": "number", "props": {"precision": 1}},
                    {"key": "f3", "label": "请假事由", "type": "textarea"},
                ]
            },
            ensure_ascii=False,
        ),
        flow_definition_id=None,
    )
    db.add(form)
    db.flush()
    form_id = form.id
    try:
        inst = oa_svc.apply(
            db,
            form.id,
            user,
            {
                "f1": "年假",
                "f2": {"start": "2026-12-30", "end": "2026-12-31", "startHalf": "pm", "endHalf": "am"},
                "f5": 99,
                "f3": "家中有事",
            },
        )
        assert json.loads(inst.form_data)["f5"] == 1.0
        inst2 = oa_svc.apply(
            db,
            form.id,
            user,
            {"f1": "事假", "f2": {"start": "2026-12-30", "end": "2026-12-31", "startHalf": "am", "endHalf": "pm"}},
        )
        assert json.loads(inst2.form_data)["f5"] == 2.0
    finally:
        _purge_flow(db, [form_id], [])


# ---------------- #44 ----------------


def test_monthly_review_score_flow_and_filters(client, admin_headers, db):
    reviewer = _new_user(db)
    reviewer_id = reviewer.id
    reviewer_name = reviewer.username
    db.commit()

    out = approval_svc.create_definition(
        db,
        DefinitionIn(
            code=_uniq("ut111mr"),
            name="月度考核打分",
            biz_type="oa",
            enabled=1,
            variables_schema={"reviewer": {"type": "user", "label": "考核人"}},
            options={"commentRequired": False, "commentSignRequired": False},
            nodes=[
                NodeIn(
                    seq=1,
                    node_name="考核人评分",
                    node_type="approval",
                    approver_type="FORM_USER",
                    approver_value="reviewer",
                    field_permissions={"score": "editable"},
                    field_node_required={"score": True},
                )
            ],
        ),
    )
    def_id = out["id"]
    form = OaForm(
        key=_uniq("ut111mr"),
        name="员工月度考核UT",
        form_version=1,
        status="published",
        category="performance",
        schema_json=json.dumps(
            {
                "fields": [
                    {"key": "note", "label": "本月工作", "type": "textarea", "required": True},
                    {"key": "reviewer", "label": "考核人", "type": "user", "required": True, "expose_variable": True},
                    {
                        "key": "score",
                        "label": "考核分数",
                        "type": "number",
                        "props": {"min": 0, "max": 100, "applyHidden": True},
                    },
                ]
            },
            ensure_ascii=False,
        ),
        flow_definition_id=def_id,
    )
    db.add(form)
    db.commit()
    form_id = form.id
    form_key = form.key
    r_headers = _headers_for(client, reviewer_name)
    try:
        resp = client.post(
            "/api/v1/oa/instances",
            headers=admin_headers,
            json={"formId": form_id, "data": {"note": "完成良好", "reviewer": reviewer_id, "score": 99}},
        ).json()
        assert resp["code"] == 0, resp
        oa_id = resp["data"]["id"]
        row = db.get(OaInstance, oa_id)
        assert json.loads(row.form_data).get("score") is None, "填报人不能自己预填考核分数"

        task_id = db.scalar(
            text("SELECT id FROM approval_task WHERE instance_id = :f AND assignee_id = :u AND status = 'pending'"),
            {"f": resp["data"]["flowInstanceId"], "u": reviewer_id},
        )
        r1 = client.post(f"/api/v1/approval/tasks/{task_id}/approve", headers=r_headers, json={"comment": "ok"}).json()
        assert r1["code"] != 0, "未填分数不能审批通过"
        r2 = client.post(
            f"/api/v1/approval/tasks/{task_id}/approve",
            headers=r_headers,
            json={"comment": "ok", "formData": {"score": 120}},
        ).json()
        assert r2["code"] != 0, "分数超过上限应拒绝"
        r3 = client.post(
            f"/api/v1/approval/tasks/{task_id}/approve",
            headers=r_headers,
            json={"comment": "ok", "formData": {"score": 95.5}},
        ).json()
        assert r3["code"] == 0 and r3["data"]["status"] == "approved", r3

        done = client.get("/api/v1/approval/tasks", headers=r_headers, params={"tab": "done", "size": 50}).json()
        assert done["code"] == 0
        matched = [it for it in done["data"]["items"] if it.get("instanceId") == resp["data"]["flowInstanceId"]]
        assert matched and matched[0].get("score") == 95.5, f"已办条目应下发分数：{matched}"

        my_filtered = client.get(
            "/api/v1/oa/instances/my",
            headers=admin_headers,
            params={"filters[category]": "performance", "filters[form_key]": form_key, "page": 1, "size": 20},
        ).json()
        assert my_filtered["code"] == 0
        assert my_filtered["data"]["total"] == 1
        assert my_filtered["data"]["items"][0]["score"] == 95.5
        other_filter = client.get(
            "/api/v1/oa/instances/my",
            headers=admin_headers,
            params={"filters[form_key]": _uniq("nonexist")},
        ).json()
        assert other_filter["data"]["total"] == 0
    finally:
        _purge_flow(db, [form_id], [def_id])
        _cleanup_test_users()


# ---------------- #38 ----------------


def test_review_participants_and_attachments(client, admin_headers, db):
    from app.common import attachments as att
    from app.common.attachments import unlink_quietly

    admin_id = db.scalar(text("SELECT id FROM sys_user WHERE username = 'admin'"))
    manager_id = db.scalar(text("SELECT id FROM sys_user WHERE username = 'manager1'"))
    p = Project(project_no=_uniq("PJUT"), name="UT 评审项目", status="draft")
    db.add(p)
    db.commit()
    proj_id = p.id
    max_round = db.scalar(text("SELECT COALESCE(MAX(round_no), 0) FROM prj_review WHERE project_id = :p"), {"p": p.id})

    up = client.post(
        "/api/v1/project/review-attachments/upload",
        headers=admin_headers,
        files={"file": ("review-note.txt", b"review attachment content", "text/plain")},
    ).json()
    assert up["code"] == 0, up
    att_id = up["data"]["id"]
    rid = 0

    try:
        created = client.post(
            "/api/v1/project/reviews",
            headers=admin_headers,
            json={
                "projectId": p.id,
                "roundNo": max_round + 1,
                "title": _uniq("CAS"),
                "customerParticipants": "客户甲, 客户乙",
                "internalParticipantIds": [admin_id, manager_id],
                "attachmentIds": [att_id],
                "participants": "",
            },
        ).json()
        assert created["code"] == 0, created
        rid = created["data"]["id"]
        assert created["data"]["customerParticipants"] == "客户甲,客户乙"
        assert created["data"]["internalParticipantIds"] == [admin_id, manager_id]
        assert "客户甲" in created["data"]["participants"] and len(created["data"]["internalParticipantNames"]) == 2
        assert len(created["data"]["attachments"]) == 1 and created["data"]["attachments"][0]["id"] == att_id

        dl = client.get(f"/api/v1/project/review-attachments/{att_id}/download", headers=admin_headers)
        assert dl.status_code == 200 and dl.content == b"review attachment content"

        bad = client.put(
            f"/api/v1/project/reviews/{rid}",
            headers=admin_headers,
            json={"projectId": p.id, "roundNo": max_round + 1, "internalParticipantIds": [99999999]},
        ).json()
        assert bad["code"] != 0
    finally:
        if rid:
            client.delete(f"/api/v1/project/reviews/{rid}", headers=admin_headers)
        db.rollback()
        s = SessionLocal()
        try:
            arow = att.get(s, "project_review", att_id)
            if arow:
                unlink_quietly(arow)
                s.delete(arow)
            s.execute(text("DELETE FROM prj_review WHERE id = :i"), {"i": rid})
            s.execute(text("DELETE FROM prj_project WHERE id = :i"), {"i": proj_id})
            s.commit()
        finally:
            s.close()


# ---------------- #39 ----------------


def test_template_crud_copy_reorder_and_hours(client, admin_headers):
    base_code = _uniq("tpl")
    renamed_code = _uniq("tplr")
    copy_code = _uniq("tplc")
    codes = [base_code, renamed_code, copy_code]

    body = {
        "code": base_code,
        "name": "自定义模板A",
        "projectType": "clay_full",
        "remark": "r1",
        "status": "enabled",
        "items": [
            {
                "code": "0100",
                "name": "工序甲",
                "days": 2,
                "weight": 1,
                "phase": "设计",
                "workCatalog": [
                    {"name": "油泥师", "category": "person", "hours": 4.5},
                    {"name": "五轴机", "category": "equipment", "hours": 6.0},
                ],
            },
            {
                "code": "0200",
                "name": "工序乙",
                "days": 3,
                "weight": 2,
                "isCritical": True,
                "workCatalog": [],
            },
        ],
    }
    try:
        c = client.post("/api/v1/project/templates", headers=admin_headers, json=body).json()
        assert c["code"] == 0, c
        assert c["data"]["itemCount"] == 2
        cats = c["data"]["items"][0]["workCatalog"]
        assert cats[0]["hours"] == 4.5 and cats[1]["category"] == "equipment" and cats[1]["hours"] == 6.0

        body["code"] = renamed_code
        body["name"] = "自定义模板A-改"
        body["items"] = [
            {**c["data"]["items"][1], "name": "工序乙改", "autoDocs": ["review"]},
            c["data"]["items"][0],
        ]
        u = client.put(f"/api/v1/project/templates/{base_code}", headers=admin_headers, json=body).json()
        assert u["code"] == 0, u
        assert u["data"]["items"][0]["name"] == "工序乙改" and u["data"]["items"][0]["seq"] == 1
        assert u["data"]["items"][0]["isCritical"] is True
        assert u["data"]["items"][1]["code"] == "0100"

        cp = client.post(
            f"/api/v1/project/templates/{renamed_code}/copy",
            headers=admin_headers,
            json={"newCode": copy_code, "name": "复制的模板"},
        ).json()
        assert cp["code"] == 0, cp
        assert cp["data"]["name"] == "复制的模板" and cp["data"]["itemCount"] == 2
        assert cp["data"]["items"][1]["workCatalog"][0]["hours"] == 4.5

        d = client.delete(f"/api/v1/project/templates/{renamed_code}", headers=admin_headers).json()
        assert d["code"] == 0 and d["data"]["deleted"] is True
        gone = client.get(f"/api/v1/project/templates/{renamed_code}", headers=admin_headers).json()
        assert gone["code"] != 0
        recreate_body = dict(body, code=renamed_code, items=body["items"][:1])
        rc = client.post("/api/v1/project/templates", headers=admin_headers, json=recreate_body).json()
        assert rc["code"] == 0, rc

        rc_list = client.get("/api/v1/project/rate-cards", headers=admin_headers).json()
        for item in rc_list["data"]["items"]:
            assert "hours" not in item
    finally:
        s = SessionLocal()
        try:
            tpl_rows = s.query(ProcessTemplate).filter(ProcessTemplate.code.in_(codes)).all()
            tids = [t.id for t in tpl_rows]
            if tids:
                s.query(ProcessTemplateItem).filter(ProcessTemplateItem.template_id.in_(tids)).delete(
                    synchronize_session=False
                )
                s.query(ProcessTemplate).filter(ProcessTemplate.id.in_(tids)).delete(synchronize_session=False)
            # 清掉 #del 软删让位行（含被改名的测试 code）
            s.execute(
                text(
                    "DELETE i FROM prj_process_template_item i "
                    "LEFT JOIN prj_process_template t ON t.id = i.template_id "
                    "WHERE t.code LIKE '#del%' AND t.name LIKE '自定义模板A%' OR t.name = '复制的模板'"
                )
            )
            s.commit()
        finally:
            s.close()
