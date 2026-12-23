"""Excel 导入导出中心（openpyxl；列元数据驱动，列头走调用方 i18n 键或中文）。"""

import io
import os
import tempfile
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from app.core import response as R
from app.core.exceptions import BizException

HeaderFill = PatternFill("solid", fgColor="D9E2F3")
HeaderFont = Font(bold=True)

#: 会被 Excel / WPS 当成**公式**解析的起始字符（CSV/公式注入）
_FORMULA_PREFIXES = ("=", "+", "-", "@")
#: Excel 在判定「是不是公式」之前会**忽略**的前导空白类字符。
#: 旧实现只 `lstrip()`（默认只去空格），于是 `"\t=cmd|..."` / `"\r=HYPERLINK(...)"`
#: 能绕过防护 —— Excel 忽略前导 \t / \r 后照样按公式执行。
_LEADING_IGNORED = " \t\r\n ﻿"


def _safe_cell(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.lstrip(_LEADING_IGNORED)
        if stripped.startswith(_FORMULA_PREFIXES):
            return "'" + value
    return value


def export_xlsx(
    rows: list[dict[str, Any]],
    columns: list[dict],
    filename: str,
    sheet_name: str = "data",
) -> bytes:
    """columns: [{key, label, width?, formatter?(callable)}]"""
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet_name)
    ws.append([c["label"] for c in columns])
    for row in rows:
        values = []
        for c in columns:
            v = row.get(c["key"], "")
            fmt = c.get("formatter")
            values.append(_safe_cell(fmt(v, row) if fmt else v))
        ws.append(values)
    # write_only 模式下列宽在 append 前设置无效，此处用普通模式补一次轻量实现：
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_xlsx_styled(
    rows: list[dict[str, Any]],
    columns: list[dict],
    filename: str,
    sheet_name: str = "data",
) -> bytes:
    """带表头样式 / 列宽的导出 —— **write_only 流式**，不把整表留在内存。

    旧实现用普通 `Workbook()`：openpyxl 会把**每一个单元格对象**常驻内存，
    审计日志 / 员工档案这类导出走 `size=100_000`，10 万行 × 13 列 ≈ 130 万个
    `Cell` 对象（每个上百字节）→ 数百 MB 峰值，并发导出直接 OOM。

    write_only 模式下样式要靠 `WriteOnlyCell` 挂（不能 `ws.cell(row=..., column=...)`），
    列宽仍走 `column_dimensions`（须在第一次 `append` 之前设置）。
    """
    from openpyxl.cell import WriteOnlyCell

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet_name[:31])
    for i, c in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = c.get("width", 16)

    header_cells = []
    for c in columns:
        cell = WriteOnlyCell(ws, value=c["label"])
        cell.fill = HeaderFill
        cell.font = HeaderFont
        cell.alignment = Alignment(vertical="center")
        header_cells.append(cell)
    ws.append(header_cells)

    for row in rows:
        ws.append(
            [
                _safe_cell(
                    c.get("formatter")(row.get(c["key"], ""), row)
                    if c.get("formatter")
                    else row.get(c["key"], "")
                )
                for c in columns
            ]
        )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_xlsx(columns: list[dict], filename: str = "template.xlsx") -> bytes:
    """导入模板：表头 + 一行示例空行。"""
    return export_xlsx_styled([], columns, filename, "template")


def import_rows(
    data: bytes,
    columns: list[dict],
    validators: dict[str, Callable] | None = None,
) -> tuple[list[dict], list[dict]]:
    """解析上传的 xlsx（首行表头按 columns.label 匹配）。

    返回 (ok_rows, errors)；errors: [{row, field, message}]（row 为文件行号，含表头偏移）。
    """
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise BizException(R.GENERIC_PARAM, "文件不是有效的 xlsx") from None
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header = next(rows_iter)
    except StopIteration:
        return [], [{"row": 1, "field": "", "message": "空文件"}]

    label_to_col = {c["label"]: i for i, c in enumerate(columns)}
    col_idx = {}
    for i, h in enumerate(header):
        if h in label_to_col:
            col_idx[label_to_col[h]] = i
    missing = [columns[i]["label"] for i in range(len(columns)) if i not in col_idx]
    if missing:
        return [], [{"row": 1, "field": "", "message": f"缺少表头列：{', '.join(missing)}"}]

    ok_rows: list[dict] = []
    errors: list[dict] = []
    validators = validators or {}
    for rno, raw in enumerate(rows_iter, start=2):
        if raw is None or all(v in (None, "") for v in raw):
            continue
        row: dict = {}
        row_errors = []
        for i, c in enumerate(columns):
            v = raw[col_idx[i]] if col_idx[i] < len(raw) else None
            row[c["key"]] = v
            fn = validators.get(c["key"])
            if fn:
                msg = fn(v, row)
                if msg:
                    row_errors.append({"row": rno, "field": c["label"], "message": msg})
        if row_errors:
            errors.extend(row_errors)
        else:
            ok_rows.append(row)
    return ok_rows, errors


def now_filename(prefix: str, ext: str = "xlsx") -> str:
    return f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}.{ext}"


def export_xlsx_streaming(
    rows: Iterable[dict[str, Any]],
    columns: list[dict],
    headers: dict[str, str],
    sheet_name: str = "data",
) -> StreamingResponse:
    """write_only 工作簿先落临时文件（不整表驻内存），再分块流式返回并自动清理临时文件。"""
    fd, tmp_path = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet_name[:31])
    for i, c in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = c.get("width", 16)

    from openpyxl.cell import WriteOnlyCell

    head_cells = []
    for c in columns:
        hc = WriteOnlyCell(ws, value=c["label"])
        hc.fill = HeaderFill
        hc.font = HeaderFont
        hc.alignment = Alignment(vertical="center")
        head_cells.append(hc)
    ws.append(head_cells)

    for row in rows:
        ws.append(
            [
                _safe_cell(
                    c.get("formatter")(row.get(c["key"], ""), row)
                    if c.get("formatter")
                    else row.get(c["key"], "")
                )
                for c in columns
            ]
        )
    wb.save(tmp_path)

    def _chunks():
        with open(tmp_path, "rb") as f:
            while True:
                chunk = f.read(64 * 1024)
                if not chunk:
                    break
                yield chunk

    def _cleanup():
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    return StreamingResponse(
        _chunks(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
        background=BackgroundTask(_cleanup),
    )


def batched_model_dicts(db, stmt, make_out, batch_size: int = 500, enrich=None):
    """按批 offset/limit 完整取回当前批（游标已关闭）后再映射/富化，批间清 identity map 控内存。

    注意：不要在 PyMySQL `yield_per` 未缓冲游标未消费完时在同一连接跑 enrich/映射查询，
    否则触发 "Previous unbuffered result was left incomplete" 并可能丢行。
    """
    offset = 0
    while True:
        rows = list(db.scalars(stmt.offset(offset).limit(batch_size)).all())
        if not rows:
            break
        chunk = [make_out(r) for r in rows]
        if enrich:
            enrich(db, chunk)
        yield from chunk
        offset += len(rows)
        db.expunge_all()
        if len(rows) < batch_size:
            break
