"""知识库在线查看器（0.52.0）：按格式给对应查看器 + 授权对象候选。

覆盖：
- Word / Excel / PPT / CSV → `kind=html`（带版式片段，文本已转义）；
- PDF → `kind=pdf`（浏览器原生查看器，不再抽文本）；
- 纯文本仍是 `kind=text`；
- 授权对象候选（人员 / 角色 / 部门）挂在 `knowledge:document:share`，不要求管理员权限。
"""

from __future__ import annotations

import io
import uuid
import zipfile

SUF = uuid.uuid4().hex[:8]
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MIME_PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def _make_space(client, headers) -> int:
    r = client.post(
        "/api/v1/knowledge/spaces",
        headers=headers,
        json={"name": f"查看器空间_{SUF}", "type": "personal", "description": "test"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]["id"]


def _upload(client, headers, space_id: int, name: str, data: bytes, mime: str) -> dict:
    r = client.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        data={"title": f"{name}_{SUF}", "space_id": str(space_id)},
        files={"file": (name, data, mime)},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _preview(client, headers, doc_id: int) -> dict:
    r = client.get(f"/api/v1/knowledge/documents/{doc_id}/preview", headers=headers).json()
    assert r["code"] == 0, r
    return r["data"]


def _docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("第一章 总则", level=1)
    p = d.add_paragraph("正文内容 ")
    run = p.add_run("重点")
    run.bold = True
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "值"
    table.cell(1, 0).text = "温度"
    table.cell(1, 1).text = "23"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "台账"
    ws.append(["编号", "名称"])
    ws.append([1, "压力表"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pptx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody>"
            '<a:p><a:r><a:t>第一页标题</a:t></a:r></a:p>'
            '<a:p><a:r><a:t>要点一</a:t></a:r></a:p>'
            "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
    return buf.getvalue()


def test_word_preview_is_structured_html(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "手册.docx", _docx_bytes(), MIME_DOCX)
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "html", data
    html = data["html"]
    assert "<h1>第一章 总则</h1>" in html
    assert "<strong>重点</strong>" in html
    assert "<table>" in html and "温度" in html


def test_excel_preview_is_table(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "台账.xlsx", _xlsx_bytes(), MIME_XLSX)
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "html", data
    assert "<h3>台账</h3>" in data["html"]
    assert "<th>编号</th>" in data["html"]
    assert "压力表" in data["html"]


def test_pptx_preview_without_extra_dependency(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "汇报.pptx", _pptx_bytes(), MIME_PPTX)
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "html", data
    assert "第一页标题" in data["html"]
    assert "要点一" in data["html"]


def test_csv_preview_is_table(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "清单.csv", "编号,名称\n1,压力表\n".encode(), "text/csv")
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "html", data
    assert "<th>编号</th>" in data["html"]


def test_pdf_preview_uses_browser_viewer(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "规范.pdf", b"%PDF-1.4\n1 0 obj\n%%EOF\n", "application/pdf")
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "pdf", data
    assert data["url"].endswith(f"/knowledge/documents/{doc['id']}/raw")


def test_plain_text_stays_text(client, admin_headers):
    space_id = _make_space(client, admin_headers)
    data = "设备操作说明".encode()
    doc = _upload(client, admin_headers, space_id, "说明.txt", data, "text/plain")
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "text", data
    assert "设备操作说明" in data["text"]


def test_html_fragment_is_escaped(client, admin_headers):
    """预览片段必须转义 —— 前端用 v-html 渲染。"""
    space_id = _make_space(client, admin_headers)
    doc = _upload(client, admin_headers, space_id, "注入.csv", "列\n<script>alert(1)</script>\n".encode(), "text/csv")
    data = _preview(client, admin_headers, doc["id"])
    assert data["kind"] == "html", data
    assert "<script>" not in data["html"]
    assert "&lt;script&gt;" in data["html"]


def test_permission_options(client, admin_headers):
    for subject_type in ("user", "role", "dept"):
        r = client.get(
            "/api/v1/knowledge/permission-options",
            headers=admin_headers,
            params={"type": subject_type, "limit": 5},
        ).json()
        assert r["code"] == 0, r
        items = r["data"]
        assert isinstance(items, list)
        if items:
            assert {"id", "label"} <= set(items[0].keys())

    r = client.get(
        "/api/v1/knowledge/permission-options",
        headers=admin_headers,
        params={"type": "user", "q": "admin"},
    ).json()
    assert r["code"] == 0, r
    assert any("admin" in (i.get("sub") or "") or "admin" in i["label"] for i in r["data"])
