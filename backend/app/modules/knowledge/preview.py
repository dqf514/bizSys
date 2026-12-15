"""知识库在线预览的**结构化渲染**（0.52.0）。

背景：0.30.0 起的预览是「服务端抽纯文本」，Word / Excel 打开是一坨没有版式的文字，
用户反馈很不友好。本模块把常见办公格式渲染成**带版式的 HTML 片段**（段落 / 标题 /
加粗斜体 / 列表 / 表格），PDF 与图片则交给浏览器原生查看器。

口径：

- **不引入新依赖**：docx / xlsx 用已有的 `python-docx` / `openpyxl`；
  **pptx 直接解 zip 读 `ppt/slides/slideN.xml`**（不引 `python-pptx`）；
- **所有文本一律 `html.escape`** —— 前端用 `v-html` 渲染，片段必须自证安全；
- 片段只含语义标签（`h1-h6` / `p` / `ul` / `li` / `table` / `tr` / `th` / `td` / `strong` / `em` / `br`），
  **不带 class / style**，样式由前端统一给；
- 输出长度受 `limit` 约束（与抽文本同一口径），超长截断并加提示段。
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from pathlib import Path
from typing import Any

_TRUNCATED = '<p class="preview-truncated">（内容较长，已截断）</p>'


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _clip(parts: list[str], limit: int) -> str:
    out: list[str] = []
    size = 0
    for part in parts:
        if size + len(part) > limit:
            out.append(_TRUNCATED)
            break
        out.append(part)
        size += len(part)
    return "".join(out)


# ---------------- Word ----------------


def _docx_paragraph(p: Any) -> str:
    style = (getattr(getattr(p, "style", None), "name", "") or "").lower()
    runs: list[str] = []
    for run in p.runs:
        text = esc(run.text)
        if not text:
            continue
        if run.bold:
            text = f"<strong>{text}</strong>"
        if run.italic:
            text = f"<em>{text}</em>"
        runs.append(text)
    body = "".join(runs) or esc(p.text)
    if not body.strip():
        return ""
    if style.startswith("heading"):
        level = re.findall(r"\d+", style)
        tag = f"h{min(int(level[0]), 6)}" if level else "h3"
        return f"<{tag}>{body}</{tag}>"
    if "title" in style:
        return f"<h1>{body}</h1>"
    if "list" in style:
        return f"<ul><li>{body}</li></ul>"
    return f"<p>{body}</p>"


def _docx_table(table: Any) -> str:
    rows: list[str] = []
    for index, row in enumerate(table.rows):
        tag = "th" if index == 0 else "td"
        cells = "".join(f"<{tag}>{esc(cell.text)}</{tag}>" for cell in row.cells)
        rows.append(f"<tr>{cells}</tr>")
    return f"<table>{''.join(rows)}</table>"


def docx_html(path: Path, limit: int) -> str:
    import docx  # python-docx
    from docx.oxml.ns import qn

    document = docx.Document(str(path))
    paragraphs = {p._p: p for p in document.paragraphs}
    tables = {t._tbl: t for t in document.tables}
    parts: list[str] = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            part = _docx_paragraph(paragraphs[child]) if child in paragraphs else ""
        elif child.tag == qn("w:tbl"):
            part = _docx_table(tables[child]) if child in tables else ""
        else:
            part = ""
        if part:
            parts.append(part)
    return _clip(parts, limit)


# ---------------- Excel / CSV ----------------


def _html_table(rows: list[list[Any]], header: bool = True) -> str:
    body: list[str] = []
    for index, row in enumerate(rows):
        tag = "th" if (header and index == 0) else "td"
        cells = "".join(f"<{tag}>{esc(v)}</{tag}>" for v in row)
        body.append(f"<tr>{cells}</tr>")
    return f"<table>{''.join(body)}</table>"


def xlsx_html(path: Path, limit: int, max_rows: int = 500) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True, read_only=True)
    parts: list[str] = []
    try:
        for ws in wb.worksheets:
            rows: list[list[Any]] = []
            for row in ws.iter_rows(values_only=True):
                rows.append(["" if v is None else v for v in row])
                if len(rows) >= max_rows:
                    break
            if not rows:
                continue
            parts.append(f"<h3>{esc(ws.title)}</h3>")
            parts.append(_html_table(rows))
    finally:
        wb.close()
    return _clip(parts, limit)


def csv_html(text: str, limit: int, max_rows: int = 2000) -> str:
    import csv as csv_mod

    try:
        rows = list(csv_mod.reader(io.StringIO(text)))[:max_rows]
    except Exception:  # noqa: BLE001 —— 解析失败就退回纯文本
        return f"<pre>{esc(text[:limit])}</pre>"
    return _clip([_html_table(rows)], limit)


# ---------------- PPTX（解 zip，不引依赖） ----------------

_SLIDE_RE = re.compile(r"ppt/slides/slide(\d+)\.xml$")
_TEXT_RE = re.compile(r"<a:t>(.*?)</a:t>", re.S)
_PARA_RE = re.compile(r"<a:p[ >].*?</a:p>", re.S)


def pptx_html(path: Path, limit: int) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(str(path)) as zf:
        names = [n for n in zf.namelist() if _SLIDE_RE.search(n)]
        names.sort(key=lambda n: int(_SLIDE_RE.search(n).group(1)))  # type: ignore[union-attr]
        for index, name in enumerate(names, start=1):
            xml = zf.read(name).decode("utf-8", errors="replace")
            lines: list[str] = []
            for para in _PARA_RE.findall(xml):
                text = "".join(_TEXT_RE.findall(para))
                text = html.unescape(text).strip()
                if text:
                    lines.append(f"<li>{esc(text)}</li>")
            parts.append(f"<h3>{index}</h3>")
            parts.append(f"<ul>{''.join(lines)}</ul>" if lines else "<p>（空白页）</p>")
    return _clip(parts, limit)
