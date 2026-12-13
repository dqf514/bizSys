"""状态词表单一来源 —— 机械性禁止中文枚举值（模型中心 0.34.0）。

`modelcenter/status_canon.py::assert_canon_coverage()` 是「状态值一律英文码、中文只做标签」
这条规矩的闸门；本文件验证闸门本身有效（中文状态必被拦下），并验证当前已注册状态机全覆盖。
"""

from __future__ import annotations

import pytest

from app.common.transitions import Edge, Flow
from app.modules.modelcenter import status_canon
from app.modules.project.flows import register_project_flows


def test_registered_flows_cover_labels():
    register_project_flows()
    status_canon.assert_canon_coverage()  # 不抛即通过


def test_chinese_state_is_rejected(monkeypatch):
    bad = Flow(code="t_bad", model="X", states=("草稿",), edges=())
    monkeypatch.setitem(status_canon.STATE_LABELS, "t_bad", {"草稿": "草稿"})
    with pytest.raises(ValueError) as ex:
        status_canon.assert_canon_coverage([bad])
    assert "禁止中文枚举值" in str(ex.value)


def test_missing_label_is_rejected(monkeypatch):
    fl = Flow(
        code="t_missing",
        model="X",
        states=("draft",),
        edges=(Edge(src="draft", dst="done", action="go"),),
    )
    monkeypatch.setitem(status_canon.STATE_LABELS, "t_missing", {"draft": "草稿"})
    with pytest.raises(ValueError) as ex:
        status_canon.assert_canon_coverage([fl])
    assert "缺中文标签" in str(ex.value)


def test_unregistered_flow_and_stray_label_are_rejected(monkeypatch):
    fl = Flow(code="t_new", model="X", states=("draft",), edges=())
    with pytest.raises(ValueError) as ex:
        status_canon.assert_canon_coverage([fl])
    assert "未在 STATE_LABELS 登记词表" in str(ex.value)

    monkeypatch.setitem(status_canon.STATE_LABELS, "t_ghost", {"draft": "草稿"})
    with pytest.raises(ValueError) as ex:
        status_canon.assert_canon_coverage([fl])
    assert "没有已注册的状态机" in str(ex.value)


def test_is_canon_code_and_assert_ascii():
    assert status_canon.is_canon_code("draft")
    assert status_canon.is_canon_code("r0")
    assert not status_canon.is_canon_code("草稿")
    assert not status_canon.is_canon_code("Draft")
    assert not status_canon.is_canon_code("")
    assert status_canon.assert_ascii_code("approved") == "approved"
    with pytest.raises(ValueError):
        status_canon.assert_ascii_code("完成")


def test_label_of_falls_back_to_code():
    assert status_canon.label_of("prj_quote", "draft") == "草稿"
    assert status_canon.label_of("prj_quote", "nope") == "nope"
    assert status_canon.label_of("nope", "draft") == "draft"
    assert status_canon.label_of("prj_quote", "") == ""


def test_ping_endpoint(client, admin_headers):
    """带返回注解（`-> dict`）的端点**同样要被包信封**。

    FastAPI 0.143 对带注解的端点产出普通 `Response`（media_type=application/json）而非
    `JSONResponse` —— `EnvelopeRoute` 早期只判 `isinstance(JSONResponse)`，这类端点会
    **静默绕过信封**，前端 `http.ts` 按 `code === 0` 拆封直接崩。本用例是那条回归的闸门。
    """
    r = client.get("/api/v1/modelcenter/ping", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "up"
    assert r["data"]["flowCount"] >= 1
    assert r["data"]["stateLabelCount"] >= 5
