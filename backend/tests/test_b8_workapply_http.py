"""B8 作业申请（叉车 / 吊装 / 高处 / 动火）HTTP 层测试 —— 6 个端点此前零覆盖。

覆盖 CLAUDE.md 明写的行为：
- **复用 OA 域**：单据落 `oa_instance`（`category='work_apply'`），**不另建单据表**；
- 4 类模板（`work_apply_forklift` / `_lifting` / `_height` / `_hot_work`），共用字段 + 各自专属字段；
- 审批链：安全员审核（ROLE=`security_officer`）→ 部门负责人审批（DEPT_LEADER）；
- **撤销仅申请人本人且仅审批中**（走 `approval/service.py::withdraw`）；
- `/counts` 静态路径必须注册在 `/{inst_id}` 之前（否则 422）。
"""

import uuid

from sqlalchemy import select

from app.modules.auth.models import User

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/oa"


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _admin_id(db) -> int:
    return db.scalar(select(User.id).where(User.username == "admin", User.deleted == 0))


#: 四类模板各自的**必填**专属字段（来自 `app/seeds/work_apply_forms.py`）
EXTRAS = {
    "work_apply_forklift": {"vehicle_no": "CP-01", "driver": None},
    "work_apply_lifting": {"lifting_equipment": "汽车吊 25t", "load_weight": 3.5, "crane_operator": None},
    "work_apply_height": {"work_height": 6, "fall_protection": "全身式安全带 + 双钩"},
    "work_apply_hot_work": {"hot_work_type": "电焊", "hot_work_area": "二号车间", "fire_watch": None},
}


def _payload(applicant_id: int, form_key: str = "work_apply_forklift", **over) -> dict:
    """作业申请的最小合法表单数据（模板全部必填项）。"""
    data = {
        "applicant": applicant_id,
        "work_dept": "综合管理部",
        "work_location": f"一号车间_{UUID}",
        "work_time": ["2026-12-10", "2026-12-11"],
        "work_content": f"E2E 作业_{UUID}",
        "equipment": "叉车 3t",
        "risk_level": "中",
        "safety_measure": "限速 5km/h、专人指挥",
        "emergency_contact": "张工",
        "emergency_phone": "13800000000",
    }
    for k, v in EXTRAS[form_key].items():
        data[k] = applicant_id if v is None else v
    data.update(over)
    return data


def test_work_apply_catalog_has_four_templates(client, admin_headers):
    cat = _ok(client.get(f"{BASE}/work-apply-catalog", headers=admin_headers))
    keys = {c["key"] for c in cat}
    assert keys >= {
        "work_apply_forklift",
        "work_apply_lifting",
        "work_apply_height",
        "work_apply_hot_work",
    }, keys
    # 目录项带字段结构（设计器直接消费）
    for c in cat:
        assert isinstance(c["fields"], list) and c["fields"]


def test_work_apply_counts_registered_before_id(client, admin_headers):
    counts = _ok(client.get(f"{BASE}/work-applies/counts", headers=admin_headers))
    assert set(counts) >= {"running", "approved", "rejected", "withdrawn", "terminated", "all"}
    assert counts["all"] == sum(v for k, v in counts.items() if k != "all")


def test_create_work_apply_and_detail(client, admin_headers, db):
    aid = _admin_id(db)
    r = client.post(
        f"{BASE}/work-applies",
        headers=admin_headers,
        json={"formKey": "work_apply_forklift", "data": _payload(aid)},
    )
    data = _ok(r)
    assert data["formKey"] == "work_apply_forklift"
    assert data["displayNo"], "没有发 OA 号"
    # 走审批引擎 → 审批中 + 有流程实例
    assert data["status"] == "running"
    assert data["flowInstanceId"] > 0

    detail = _ok(client.get(f"{BASE}/work-applies/{data['id']}", headers=admin_headers))
    assert detail["id"] == data["id"]
    assert detail["statusText"] == "审批中"
    assert detail["formData"]["work_location"] == f"一号车间_{UUID}"
    assert "fields" in detail["schema"]
    assert isinstance(detail["timeline"], list)

    # 列表摘要：只抽 SUMMARY_FIELDS + work_time 区间
    assert detail["data"]["work_location"] == f"一号车间_{UUID}"
    assert detail["data"]["risk_level"] == "中"
    assert detail["data"]["work_time"] == "2026-12-10 ~ 2026-12-11"


def test_all_four_templates_can_be_submitted(client, admin_headers, db):
    """4 类模板各有必填专属字段 —— 逐个验证都能通过服务端校验。"""
    aid = _admin_id(db)
    for key in EXTRAS:
        r = client.post(
            f"{BASE}/work-applies",
            headers=admin_headers,
            json={"formKey": key, "data": _payload(aid, key)},
        )
        assert _ok(r)["formKey"] == key


def test_create_work_apply_rejects_missing_required(client, admin_headers, db):
    aid = _admin_id(db)
    bad = _payload(aid)
    bad.pop("safety_measure")
    r = client.post(
        f"{BASE}/work-applies",
        headers=admin_headers,
        json={"formKey": "work_apply_forklift", "data": bad},
    )
    assert _code(r) != 0, "必填项缺失却通过校验"


def test_create_work_apply_rejects_missing_template_extra(client, admin_headers, db):
    """专属必填字段缺失（用叉车数据提交吊装模板）必须被拒。"""
    aid = _admin_id(db)
    r = client.post(
        f"{BASE}/work-applies",
        headers=admin_headers,
        json={"formKey": "work_apply_lifting", "data": _payload(aid, "work_apply_forklift")},
    )
    assert _code(r) != 0


def test_create_work_apply_rejects_unknown_template(client, admin_headers, db):
    r = client.post(
        f"{BASE}/work-applies",
        headers=admin_headers,
        json={"formKey": f"not_exist_{UUID}", "data": _payload(_admin_id(db))},
    )
    assert _code(r) != 0


def test_create_rejects_non_work_apply_form(client, admin_headers, db):
    """`create_work_apply` 只认 category='work_apply' 的模板 —— 传 OA 其它模板必须被拒。"""
    r = client.post(
        f"{BASE}/work-applies",
        headers=admin_headers,
        json={"formKey": "leave_apply", "data": _payload(_admin_id(db))},
    )
    assert _code(r) != 0


def test_cancel_only_applicant(client, admin_headers, manager_headers, db):
    aid = _admin_id(db)
    inst = _ok(
        client.post(
            f"{BASE}/work-applies",
            headers=admin_headers,
            json={"formKey": "work_apply_forklift", "data": _payload(aid)},
        )
    )
    # 非申请人（manager1 同样持 oa:workapply:create）→ 403
    r = client.post(f"{BASE}/work-applies/{inst['id']}/cancel", headers=manager_headers)
    assert r.status_code == 403, r.text

    # 申请人本人可撤销
    d = _ok(client.post(f"{BASE}/work-applies/{inst['id']}/cancel", headers=admin_headers))
    assert d["status"] == "withdrawn"

    # 已撤回不能再次撤销
    assert _code(client.post(f"{BASE}/work-applies/{inst['id']}/cancel", headers=admin_headers)) != 0


def test_cancel_rejects_non_running(client, admin_headers, db):
    aid = _admin_id(db)
    inst = _ok(
        client.post(
            f"{BASE}/work-applies",
            headers=admin_headers,
            json={"formKey": "work_apply_forklift", "data": _payload(aid)},
        )
    )
    _ok(client.post(f"{BASE}/work-applies/{inst['id']}/cancel", headers=admin_headers))
    r = client.post(f"{BASE}/work-applies/{inst['id']}/cancel", headers=admin_headers)
    assert _code(r) != 0, "非审批中的单据被撤销了"


def test_work_apply_list_filters(client, admin_headers, db):
    aid = _admin_id(db)
    inst = _ok(
        client.post(
            f"{BASE}/work-applies",
            headers=admin_headers,
            json={"formKey": "work_apply_hot_work", "data": _payload(aid, "work_apply_hot_work")},
        )
    )
    data = _ok(
        client.get(
            f"{BASE}/work-applies",
            headers=admin_headers,
            params={"q": inst["displayNo"], "form_key": "work_apply_hot_work"},
        )
    )
    assert data["total"] >= 1
    assert all(it["formKey"] == "work_apply_hot_work" for it in data["items"])


def test_work_apply_detail_not_found(client, admin_headers):
    assert _code(client.get(f"{BASE}/work-applies/99999999", headers=admin_headers)) != 0


def test_work_apply_requires_login(client):
    assert client.get(f"{BASE}/work-applies").status_code == 401


def test_workapply_catalog_flow_code_for_chain_preview(client, admin_headers):
    """作业申请目录下发 flowDefinitionCode，供页内右侧审批链直接预览（0.100.3）。"""
    cat = _ok(client.get(f"{BASE}/work-apply-catalog", headers=admin_headers))
    codes = [c.get("flowDefinitionCode") for c in cat]
    assert codes and all(codes)
    assert "sections" in cat[0] and "formVersion" in cat[0]
    r = client.post(
        "/api/v1/approval/preview",
        headers=admin_headers,
        json={"definitionCode": codes[0], "variables": {}},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["route"] and "approverNames" in r["data"]["route"][0]
