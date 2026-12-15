"""WBS 自动单据（`project/autodocs.py`，模型中心 0.35.0）。

口径：

- 构造器**由单据所属域登记**（工单在 MES / 检验在质量 / 发运在项目），本模块只持有注册表；
- **幂等**靠构造器自带的 `exists(db, project, task)`（先查后插，不靠文本匹配判重）——
  同一工序重复触发（工序回退后重提、端点被点两次）**不会重复建单**；
- **未登记构造器的单据类型返回 `pending` 而不报错** —— 批次落地顺序不同不该让端点 500。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.core import response as R
from app.modules.project import autodocs

UUID = uuid.uuid4().hex[:8]


# ---------------- 纯逻辑层 ----------------


def _task(wbs_code: str = "0400", auto_docs: str = "work_order") -> SimpleNamespace:
    return SimpleNamespace(wbs_code=wbs_code, auto_docs=auto_docs)


def test_unregistered_doc_type_is_pending_not_error():
    project = SimpleNamespace(id=1, project_no="PJ1")
    results = autodocs.build_for(None, project, _task("0400", "unknown_doc,another_doc"), None)
    assert [(r.doc_type, r.status) for r in results] == [
        ("unknown_doc", autodocs.STATUS_PENDING),
        ("another_doc", autodocs.STATUS_PENDING),
    ]
    assert all(r.doc_no == "" for r in results)


def test_build_for_is_idempotent_through_builder_exists():
    built: list[tuple[int, str]] = []

    def _exists(db, project, task) -> bool:
        return (project.id, task.wbs_code) in built

    def _build(db, project, task, user) -> str:
        built.append((project.id, task.wbs_code))
        return f"WO-{task.wbs_code}"

    prev = autodocs.builders().get("work_order")
    autodocs.register_builder("work_order", exists=_exists, build=_build)
    try:
        project = SimpleNamespace(id=7, project_no="PJ7")
        first = autodocs.build_for(None, project, _task(), None)
        assert [(r.status, r.doc_no) for r in first] == [(autodocs.STATUS_CREATED, "WO-0400")]

        # 同一工序重复触发 → skipped，且**不再调 build**（单号只有一份）
        second = autodocs.build_for(None, project, _task(), None)
        assert [r.status for r in second] == [autodocs.STATUS_SKIPPED]
        assert second[0].doc_no == ""
        assert built == [(7, "0400")]

        # 另一道工序照常建单
        other = autodocs.build_for(None, project, _task("0500"), None)
        assert other[0].status == autodocs.STATUS_CREATED
        assert len(built) == 2
    finally:
        if prev is None:
            autodocs.unregister_builder("work_order")
        else:
            autodocs.register_builder(prev.doc_type, exists=prev.exists, build=prev.build)
    if prev is None:
        assert "work_order" not in autodocs.builders()


def test_doc_types_override_and_empty_declaration():
    calls: list[str] = []
    prev = autodocs.builders().get("shipment")
    autodocs.register_builder(
        "shipment",
        exists=lambda db, project, task: False,
        build=lambda db, project, task, user: calls.append(task.wbs_code) or f"FY-{task.wbs_code}",
    )
    try:
        project = SimpleNamespace(id=8, project_no="PJ8")
        # 显式指定类型时**忽略** task.auto_docs
        out = autodocs.build_for(None, project, _task("1200", ""), None, doc_types=("shipment",))
        assert [(r.doc_type, r.status) for r in out] == [("shipment", autodocs.STATUS_CREATED)]
        assert calls == ["1200"]

        # 工序没声明自动单据 → 不做任何事
        assert autodocs.build_for(None, project, _task("0100", ""), None) == []
        assert autodocs.build_for(None, project, _task("0100", None), None) == []
    finally:
        if prev is None:
            autodocs.unregister_builder("shipment")
        else:
            autodocs.register_builder(prev.doc_type, exists=prev.exists, build=prev.build)


def test_register_builder_rejects_empty_type_and_builders_returns_copy():
    try:
        autodocs.register_builder("", exists=lambda *a: False, build=lambda *a: "")
    except ValueError:
        pass
    else:  # pragma: no cover - 口径守卫
        raise AssertionError("空 doc_type 必须被拒绝")

    snapshot = autodocs.builders()
    snapshot["__tampered__"] = None
    assert "__tampered__" not in autodocs.builders()


# ---------------- HTTP 端点 ----------------


def _mk_project(client, headers, **extra) -> dict:
    body = {"name": f"自动单据项目_{UUID}", "startDate": "2026-01-01", "endDate": "2026-03-31"}
    body.update(extra)
    r = client.post("/api/v1/project/projects", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _apply_template(client, headers, pid: int, code: str = "clay_full", **extra) -> dict:
    body = {"templateCode": code, "createTasks": False}
    body.update(extra)
    r = client.post(f"/api/v1/project/projects/{pid}/apply-template", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def test_apply_template_then_autodocs_creates_docs(client, admin_headers):
    project = _mk_project(client, admin_headers)
    data = _apply_template(client, admin_headers, project["id"])
    assert data["applied"]["created"] == 12
    assert data["applied"]["tasksCreated"] == 0  # createTasks=False

    # 0.53.0 起工单 / 检验 / 发运三类构造器均已登记 → 全部自动建草稿单
    r = client.post(f"/api/v1/project/projects/{project['id']}/autodocs", headers=admin_headers, json={}).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    assert r["data"]["total"] == 3  # clay_full 只有 0400 / 0800 / 1200 声明了自动单据
    assert {(i["wbsCode"], i["docType"]) for i in items} == {
        ("0400", "work_order"),
        ("0800", "inspection"),
        ("1200", "shipment"),
    }
    assert {i["status"] for i in items} == {autodocs.STATUS_CREATED}
    assert all(i["docNo"] for i in items)


def test_autodocs_endpoint_is_idempotent_with_registered_builder(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])

    built: list[str] = []

    def _exists(db, proj, task) -> bool:
        return f"{proj.id}:{task.wbs_code}" in built

    def _build(db, proj, task, user) -> str:
        built.append(f"{proj.id}:{task.wbs_code}")
        return f"WO-{task.wbs_code}"

    prev = autodocs.builders().get("work_order")
    autodocs.register_builder("work_order", exists=_exists, build=_build)
    try:
        url = f"/api/v1/project/projects/{project['id']}/autodocs"
        # 显式 docTypes **覆盖**每行自己的 auto_docs → 12 行各建一张工单
        first = client.post(url, headers=admin_headers, json={"docTypes": ["work_order"]}).json()
        assert first["code"] == 0, first
        items = first["data"]["items"]
        assert len(items) == 12
        assert {i["status"] for i in items} == {autodocs.STATUS_CREATED}
        assert all(i["docNo"] == f"WO-{i['wbsCode']}" for i in items)
        assert len(built) == 12

        # 重复触发 → 全部 skipped，且不再调 build
        second = client.post(url, headers=admin_headers, json={"docTypes": ["work_order"]}).json()
        assert second["code"] == 0, second
        assert len(second["data"]["items"]) == 12
        assert {i["status"] for i in second["data"]["items"]} == {autodocs.STATUS_SKIPPED}
        assert all(i["docNo"] == "" for i in second["data"]["items"])
        assert len(built) == 12

        # 按 WBS 过滤 + 不指定 docTypes → 回到该行自己声明的类型（检验构造器已登记 → 新建）
        third = client.post(url, headers=admin_headers, json={"wbsCodes": ["0800"]}).json()
        assert third["code"] == 0, third
        assert [(i["wbsCode"], i["docType"], i["status"]) for i in third["data"]["items"]] == [
            ("0800", "inspection", autodocs.STATUS_CREATED)
        ]
        assert len(built) == 12
    finally:
        if prev is None:
            autodocs.unregister_builder("work_order")
        else:
            autodocs.register_builder(prev.doc_type, exists=prev.exists, build=prev.build)


def test_autodocs_on_project_without_wbs_returns_empty(client, admin_headers):
    project = _mk_project(client, admin_headers)
    r = client.post(f"/api/v1/project/projects/{project['id']}/autodocs", headers=admin_headers, json={}).json()
    assert r["code"] == 0, r
    assert r["data"] == {"items": [], "total": 0}


def test_apply_template_twice_needs_replace(client, admin_headers):
    project = _mk_project(client, admin_headers)
    _apply_template(client, admin_headers, project["id"])

    # 已有 WBS 且未传 replace → 拒绝（不悄悄把现场进度抹掉）
    r = client.post(
        f"/api/v1/project/projects/{project['id']}/apply-template",
        headers=admin_headers,
        json={"templateCode": "clay_full", "createTasks": False},
    ).json()
    assert r["code"] == R.PROJECT_TEMPLATE_APPLY_INVALID, r

    # replace=True 只重排日期与模板属性，不新建行
    data = _apply_template(client, admin_headers, project["id"], replace=True)
    assert data["applied"]["created"] == 0
    assert data["applied"]["updated"] == 12


def test_apply_template_requires_valid_window_and_known_template(client, admin_headers):
    # 没有计划开始 / 交期 → 无法排期
    r = client.post("/api/v1/project/projects", headers=admin_headers, json={"name": f"无窗口_{UUID}"}).json()
    pid = r["data"]["id"]
    r = client.post(
        f"/api/v1/project/projects/{pid}/apply-template",
        headers=admin_headers,
        json={"templateCode": "clay_full", "createTasks": False},
    ).json()
    assert r["code"] == R.PROJECT_TEMPLATE_APPLY_INVALID, r

    # 模板不存在
    project = _mk_project(client, admin_headers)
    r = client.post(
        f"/api/v1/project/projects/{project['id']}/apply-template",
        headers=admin_headers,
        json={"templateCode": f"nope_{UUID}", "createTasks": False},
    ).json()
    assert r["code"] == R.PROJECT_TEMPLATE_NOT_FOUND, r
