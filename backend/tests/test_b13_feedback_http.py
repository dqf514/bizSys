"""用户反馈与产品建议 BBS（B13）HTTP 层测试。

覆盖 CLAUDE.md 明写的行为：
- 每条反馈生成一个 case（单号 `FB` + 日期 + 流水，规则登记在 `NUMBER_RULES`）；
- 提交 / 查看 / 附议**仅需登录**；定级 / 流转 / 指派要 `feedback:triage:edit`；
- 开发者答复（fix / plan / wontfix / internal）非开发者不可用，提交人只能「补充说明」；
- 内部备注对提交人不可见；
- 私密反馈（`isPublic=false`）仅提交人与开发者可见；
- 状态机：不允许的流转报 66002；标记重复必须给重复单号；
- `/counts` 必须注册在 `/{id}` 之前（否则 422）。
"""

import uuid

UUID = uuid.uuid4().hex[:8]
BASE = "/api/v1/feedback"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _ok(resp):
    body = resp.json()
    assert body["code"] == 0, body
    return body["data"]


def _code(resp):
    return resp.json()["code"]


def _mk(client, headers, **over):
    body = {
        "category": "bug",
        "title": f"E2E 反馈_{UUID}",
        "content": "点保存没反应，控制台报 500",
        "moduleName": "合同管理",
        "pagePath": "/contract/contracts",
        "pageUrl": "http://localhost:5173/contract/contracts",
        "isPublic": True,
    }
    body.update(over)
    return _ok(client.post(f"{BASE}/feedbacks", headers=headers, json=body))


# ---------------- 基础 ----------------


def test_create_generates_case_no(client, admin_headers):
    fb = _mk(client, admin_headers)
    assert fb["caseNo"].startswith("FB"), fb
    assert fb["status"] == "open"
    assert fb["statusText"] == "待处理"
    assert fb["severity"] == ""  # 未定级
    assert fb["categoryText"] == "缺陷"
    assert fb["voteCount"] == 0 and fb["replyCount"] == 0
    # 单号逐条递增
    fb2 = _mk(client, admin_headers)
    assert fb2["caseNo"] != fb["caseNo"]


def test_counts_registered_before_id(client, admin_headers):
    """`/counts` 是静态路径 —— 声明在 `/{fid}` 之后会被当路径参数解析成 422。"""
    data = _ok(client.get(f"{BASE}/feedbacks/counts", headers=admin_headers))
    assert "all" in data and data["all"] >= 0
    for key in ("open", "in_progress", "resolved", "closed", "rejected", "duplicate", "mine", "unread"):
        assert key in data, key


def test_list_filters_and_scope(client, admin_headers, manager_headers):
    mine = _mk(client, manager_headers, title=f"我的反馈_{UUID}")
    _mk(client, admin_headers, title=f"别人的反馈_{UUID}")

    data = _ok(client.get(f"{BASE}/feedbacks", headers=manager_headers, params={"q": f"我的反馈_{UUID}"}))
    assert data["total"] >= 1
    assert all(f"我的反馈_{UUID}" in it["title"] for it in data["items"])

    data = _ok(client.get(f"{BASE}/feedbacks", headers=manager_headers, params={"scope": "mine"}))
    ids = {it["id"] for it in data["items"]}
    assert mine["id"] in ids
    assert all(it["reporterId"] == mine["reporterId"] for it in data["items"])


def test_private_feedback_only_visible_to_owner_and_dev(client, admin_headers, manager_headers, leader_headers):
    fb = _mk(client, manager_headers, isPublic=False, title=f"私密_{UUID}")
    # 提交人自己看得到
    assert _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))["id"] == fb["id"]
    # 开发者（超管）看得到
    assert _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=admin_headers))["id"] == fb["id"]
    # 无关同事看不到
    assert _code(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=leader_headers)) == 66003
    data = _ok(client.get(f"{BASE}/feedbacks", headers=leader_headers, params={"q": f"私密_{UUID}"}))
    assert data["total"] == 0


# ---------------- 附议 ----------------


def test_vote_toggle(client, admin_headers):
    fb = _mk(client, admin_headers)
    r = _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/vote", headers=admin_headers))
    assert r["voted"] is True and r["voteCount"] == 1
    r = _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/vote", headers=admin_headers))
    assert r["voted"] is False and r["voteCount"] == 0
    assert _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=admin_headers))["voted"] is False


# ---------------- 定级 / 流转 ----------------


def test_triage_requires_perm(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=manager_headers, json={"severity": "p1"})
    # 定级端点用 `require_perm` 依赖守卫 → 走框架统一的 20002（无权），
    # 66003 是 service 层逐条判权（可见性 / 绑定他人截图）时才报的码。
    assert _code(r) == 20002, r.text

    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/triage",
            headers=admin_headers,
            json={"severity": "p1", "status": "in_progress", "tags": "合同,保存"},
        )
    )
    assert data["changes"]["severity"] == "p1"
    assert data["feedback"]["severity"] == "p1"
    assert data["feedback"]["status"] == "in_progress"
    assert data["feedback"]["tags"] == "合同,保存"


def test_duplicate_requires_case_no(client, admin_headers):
    fb = _mk(client, admin_headers)
    r = client.post(
        f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "duplicate"}
    )
    assert _code(r) == 66002, r.text

    other = _mk(client, admin_headers)
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/triage",
            headers=admin_headers,
            json={"status": "duplicate", "duplicateOf": other["caseNo"]},
        )
    )
    assert data["feedback"]["duplicateOf"] == other["caseNo"]
    assert data["feedback"]["resolution"] == "duplicate"


def test_invalid_transition_rejected(client, admin_headers):
    fb = _mk(client, admin_headers)
    _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "resolved"}))
    # resolved 不允许直接驳回（只能由提交人确认关闭 / 复议重开）
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "rejected"})
    assert _code(r) == 66002, r.text


def test_triage_distinguishes_omitted_from_cleared(client, admin_headers, manager_headers):
    """没传的字段不动；显式传空 = 清空（取消定级 / 取消指派 / 清标签）。"""
    fb = _mk(client, manager_headers)
    admin_id = _mk(client, admin_headers)["reporterId"]

    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/triage",
            headers=admin_headers,
            json={"severity": "p1", "assigneeId": admin_id, "tags": "合同,保存", "status": "in_progress"},
        )
    )
    assert data["feedback"]["severity"] == "p1"
    assert data["feedback"]["assigneeId"] == admin_id
    assert data["feedback"]["tags"] == "合同,保存"

    # 只传 status → 其它字段保持不变
    data = _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "resolved"}))
    assert data["feedback"]["status"] == "resolved"
    assert data["feedback"]["severity"] == "p1"
    assert data["feedback"]["assigneeId"] == admin_id
    assert data["feedback"]["tags"] == "合同,保存"

    # 显式清空
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/triage",
            headers=admin_headers,
            json={"severity": "", "assigneeId": None, "tags": ""},
        )
    )
    assert data["feedback"]["severity"] == ""
    assert data["feedback"]["assigneeId"] is None
    assert data["feedback"]["assigneeName"] == ""
    assert data["feedback"]["tags"] == ""



# ---------------- 回复 ----------------


def test_dev_reply_advances_status_and_notifies(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/replies",
            headers=admin_headers,
            json={"kind": "fix", "content": "已修复，根因是保存接口未捕获异常"},
        )
    )
    assert data["feedback"]["status"] == "resolved"
    assert data["feedback"]["resolution"] == "fixed"
    assert data["feedback"]["replyCount"] == 1
    assert data["reply"]["kind"] == "fix"
    assert data["reply"]["statusTo"] == "resolved"

    detail = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert detail["replies"][0]["content"].startswith("已修复")
    assert detail["firstReplyAt"]


def test_reporter_cannot_post_dev_kind(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    r = client.post(
        f"{BASE}/feedbacks/{fb['id']}/replies", headers=manager_headers, json={"kind": "fix", "content": "我来修"}
    )
    assert _code(r) == 66003, r.text
    # 提交人补充说明可以
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/replies",
            headers=manager_headers,
            json={"kind": "comment", "content": "补充：浏览器是 Chrome 120"},
        )
    )
    assert data["reply"]["isDeveloper"] is False
    assert data["feedback"]["status"] == "open"


def test_internal_note_hidden_from_reporter(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/replies",
            headers=admin_headers,
            json={"kind": "internal", "content": "内部：先让老王看看日志"},
        )
    )
    dev_view = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=admin_headers))
    assert any(r["isInternal"] for r in dev_view["replies"])
    reporter_view = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert not any(r["isInternal"] for r in reporter_view["replies"])
    assert reporter_view["replyCount"] == 0  # 内部备注不计入公开回复数


def test_third_party_cannot_reply(client, admin_headers, manager_headers, leader_headers):
    fb = _mk(client, manager_headers)
    r = client.post(
        f"{BASE}/feedbacks/{fb['id']}/replies", headers=leader_headers, json={"kind": "comment", "content": "路过"}
    )
    assert _code(r) == 66003, r.text


def test_dev_cannot_close_directly_reporter_confirms(client, admin_headers, manager_headers):
    """CI 闭环（0.56.0）：开发者标记已处理后由提交人确认关闭。"""
    fb = _mk(client, manager_headers)
    _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/replies",
            headers=admin_headers,
            json={"kind": "fix", "content": "已修复"},
        )
    )
    mine = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert mine["status"] == "resolved" and mine["canConfirm"] is True and mine["canReopen"] is True

    # 开发者不能直接关闭（triage 或 reply 指定 closed 都被拒）
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "closed"})
    assert _code(r) == 66002, r.text
    r = client.post(
        f"{BASE}/feedbacks/{fb['id']}/replies",
        headers=admin_headers,
        json={"kind": "fix", "content": "再修一次", "nextStatus": "closed"},
    )
    assert _code(r) == 66002, r.text

    # 非提交人不能确认
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/confirm", headers=admin_headers, json={})
    assert _code(r) == 66003, r.text

    # 提交人确认 → closed
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/confirm",
            headers=manager_headers,
            json={"content": "验证通过"},
        )
    )
    assert data["feedback"]["status"] == "closed"
    assert data["reply"]["kind"] == "verify"
    assert data["reply"]["statusFrom"] == "resolved"
    assert data["reply"]["statusTo"] == "closed"
    detail = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert detail["canConfirm"] is False and detail["canReopen"] is True


def test_reporter_appeal_reopens_and_notifies(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/replies",
            headers=admin_headers,
            json={"kind": "fix", "content": "已修复"},
        )
    )
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/reopen", headers=admin_headers, json={"content": "我复议"})
    assert _code(r) == 66003, r.text
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/reopen",
            headers=manager_headers,
            json={"content": "问题仍然存在"},
        )
    )
    assert data["feedback"]["status"] == "open"
    assert data["reply"]["kind"] == "reopen"
    assert data["reply"]["isDeveloper"] is False
    assert data["reply"]["statusFrom"] == "resolved"
    assert data["reply"]["statusTo"] == "open"
    _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "resolved"}))
    r = client.post(f"{BASE}/feedbacks/{fb['id']}/reopen", headers=manager_headers, json={"content": "   "})
    assert _code(r) != 0
    _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/confirm", headers=manager_headers, json={}))
    data = _ok(
        client.post(
            f"{BASE}/feedbacks/{fb['id']}/reopen",
            headers=manager_headers,
            json={"content": "关闭后仍有问题"},
        )
    )
    assert data["feedback"]["status"] == "open"
    assert data["reply"]["statusFrom"] == "closed"


# ---------------- 截图 ----------------


def test_upload_and_bind_screenshot(client, admin_headers, manager_headers):
    up = client.post(
        f"{BASE}/attachments",
        headers=manager_headers,
        files={"file": ("shot.png", PNG, "image/png")},
    )
    att = _ok(up)
    assert att["name"] == "shot.png"
    assert att["url"].endswith(f"/feedback/attachments/{att['id']}")

    fb = _mk(client, manager_headers, attachmentIds=[att["id"]])
    detail = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert [a["id"] for a in detail["attachments"]] == [att["id"]]

    # 下载走归属鉴权：提交人与开发者可读
    assert client.get(att["url"], headers=manager_headers).status_code == 200
    assert client.get(att["url"], headers=admin_headers).status_code == 200


def test_upload_rejects_unsupported_file(client, admin_headers):
    r = client.post(
        f"{BASE}/attachments",
        headers=admin_headers,
        files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert _code(r) != 0
    # 改扩展名也过不了魔数校验
    r = client.post(
        f"{BASE}/attachments",
        headers=admin_headers,
        files={"file": ("fake.png", b"not-a-png-at-all", "image/png")},
    )
    assert _code(r) != 0


def test_upload_accepts_common_documents(client, admin_headers):
    """0.53.0：反馈附件支持常见文档格式（pdf / docx / xlsx / pptx / txt 等）。"""
    policy = _ok(client.get(f"{BASE}/attachment-policy", headers=admin_headers))
    assert "pdf" in policy["extensions"] and "docx" in policy["extensions"]
    for name, content, mime in [
        ("说明.txt", b"plain text attachment", "text/plain"),
        ("report.pdf", b"%PDF-1.4 fake", "application/pdf"),
    ]:
        up = client.post(
            f"{BASE}/attachments",
            headers=admin_headers,
            files={"file": (name, content, mime)},
        )
        assert _code(up) == 0, up.text


def test_cannot_bind_others_screenshot(client, admin_headers, manager_headers, leader_headers):
    up = _ok(
        client.post(
            f"{BASE}/attachments",
            headers=manager_headers,
            files={"file": ("shot.png", PNG, "image/png")},
        )
    )
    r = client.post(
        f"{BASE}/feedbacks",
        headers=leader_headers,
        json={"category": "bug", "title": f"偷图_{UUID}", "content": "x", "attachmentIds": [up["id"]]},
    )
    assert _code(r) == 66003, r.text


# ---------------- 已读 ----------------


def test_read_receipt_and_unread_count(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    before = _ok(client.get(f"{BASE}/feedbacks/counts", headers=admin_headers))["unread"]
    detail = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=admin_headers))
    assert detail["read"] is True
    assert detail["firstReadAt"]
    after = _ok(client.get(f"{BASE}/feedbacks/counts", headers=admin_headers))["unread"]
    assert after <= before

    # 非开发者打开不写回执、也不算「已受理」
    other = _mk(client, manager_headers)
    _ok(client.get(f"{BASE}/feedbacks/{other['id']}", headers=manager_headers))
    assert _ok(client.get(f"{BASE}/feedbacks/{other['id']}", headers=manager_headers))["firstReadAt"] == ""


# ---------------- 删除 ----------------


def test_owner_can_delete_open_feedback(client, manager_headers):
    fb = _mk(client, manager_headers)
    assert _ok(client.delete(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))["id"] == fb["id"]
    assert _code(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers)) == 66001


def test_owner_cannot_delete_resolved_feedback(client, admin_headers, manager_headers):
    fb = _mk(client, manager_headers)
    _ok(client.post(f"{BASE}/feedbacks/{fb['id']}/triage", headers=admin_headers, json={"status": "resolved"}))
    r = client.delete(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers)
    assert _code(r) == 66002, r.text
    # 开发者（超管）可以删
    assert _ok(client.delete(f"{BASE}/feedbacks/{fb['id']}", headers=admin_headers))["id"] == fb["id"]


def test_third_party_cannot_delete(client, manager_headers, leader_headers):
    fb = _mk(client, manager_headers)
    r = client.delete(f"{BASE}/feedbacks/{fb['id']}", headers=leader_headers)
    assert _code(r) == 66003, r.text


def test_upload_document_attachment(client, manager_headers):
    """0.53.0：反馈支持常见文档格式（不只是图片）。"""
    pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    up = client.post(
        f"{BASE}/attachments",
        headers=manager_headers,
        files={"file": ("report.pdf", pdf, "application/pdf")},
    )
    att = _ok(up)
    assert att["name"] == "report.pdf"

    txt = client.post(
        f"{BASE}/attachments",
        headers=manager_headers,
        files={"file": ("note.txt", b"hello feedback", "text/plain")},
    )
    assert _ok(txt)["name"] == "note.txt"

    fb = _mk(client, manager_headers, attachmentIds=[att["id"]])
    detail = _ok(client.get(f"{BASE}/feedbacks/{fb['id']}", headers=manager_headers))
    assert [a["id"] for a in detail["attachments"]] == [att["id"]]
    assert client.get(att["url"], headers=manager_headers).status_code == 200
