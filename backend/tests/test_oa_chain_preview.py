"""OA 新申请右栏「审批链直接展示」后端：审批链预览附带预估审批人姓名。"""

import uuid


def test_preview_route_includes_resolved_approver_names(client, admin_headers):
    code = "oa_leave_approve"  # 种子请假流程（部门负责人 → 分管领导）
    r = client.post(
        "/api/v1/approval/preview",
        headers=admin_headers,
        json={"definitionCode": code, "variables": {"amount": 88.5}},
    ).json()
    assert r["code"] == 0, r
    route = r["data"]["route"]
    assert route
    approval_items = [n for n in route if n["nodeType"] in ("approval", "executor")]
    assert approval_items
    for n in route:
        assert "approverNames" in n
        assert isinstance(n["approverNames"], list)
    # 至少一个审批节点解析到了具体的审批人姓名（组织负责人或角色成员）
    assert any(n["approverNames"] for n in approval_items)


def test_preview_unknown_flow_still_404_envelope(client, admin_headers):
    r = client.post(
        "/api/v1/approval/preview",
        headers=admin_headers,
        json={"definitionCode": f"not_exist_{uuid.uuid4().hex[:6]}", "variables": {}},
    ).json()
    assert r["code"] != 0
