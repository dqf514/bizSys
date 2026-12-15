#!/usr/bin/env python3
"""从线上服务器获取 / 回复 / 处理反馈的 API 工具（0.55.1）。

Key 只从环境变量或 `backend/.env` 的 `FEEDBACK_API_KEY` 读取（**不入库**）；
默认服务器 `FEEDBACK_API_BASE`（缺省 https://portal.hmvic.cn）。

用法::

    uv run python scripts/feedback_api.py list --status open
    uv run python scripts/feedback_api.py list --status all --json
    uv run python scripts/feedback_api.py show 5
    uv run python scripts/feedback_api.py reply 5 --content "已在 0.55.0 修复..."
    uv run python scripts/feedback_api.py close 5 --content "已在 0.55.0 修复...（说明）"
    uv run python scripts/feedback_api.py triage 5 --status closed

`close` = 以开发者身份追加 `fix` 回复并推 resolved，再 triage 到 closed（完结）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env() -> None:
    if not os.environ.get("FEEDBACK_API_KEY"):
        env_file = ROOT / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _base() -> str:
    return (os.environ.get("FEEDBACK_API_BASE") or "https://portal.hmvic.cn").rstrip("/")


def _key() -> str:
    key = os.environ.get("FEEDBACK_API_KEY", "").strip()
    if not key:
        raise SystemExit("缺少 FEEDBACK_API_KEY（请写入 backend/.env 或环境变量）")
    return key


def _request(method: str, path: str, body: dict | None = None, params: dict | None = None) -> dict:
    url = _base() + "/api/v1" + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"X-API-Key": _key(), "Content-Type": "application/json"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(text)
        except ValueError:
            raise SystemExit(f"HTTP {exc.code}: {text[:500]}") from None


def _ok(res: dict) -> dict:
    if res.get("code") != 0:
        raise SystemExit(f"接口失败：code={res.get('code')} message={res.get('message')}")
    return res.get("data") or {}


def _fetch_list(status: str) -> list[dict]:
    page, size = 1, 200
    out: list[dict] = []
    while True:
        params = {"page": page, "size": size, "sort": "create_time:desc"}
        if status and status != "all":
            params["status"] = status
        data = _ok(_request("GET", "/feedback/feedbacks", params=params))
        items = data.get("items") or []
        out.extend(items)
        total = int(data.get("total") or 0)
        if len(out) >= total or not items:
            break
        page += 1
    return out


def cmd_list(args: argparse.Namespace) -> None:
    items = _fetch_list(args.status)
    if args.out:
        Path(args.out).write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    print(f"共 {len(items)} 条反馈（status={args.status}）")
    for it in items:
        print(
            f"[{it.get('id')}] {it.get('caseNo')} · {it.get('statusText')}({it.get('status')}) · "
            f"{it.get('categoryText')} · {it.get('title')} · {it.get('reporterName')} · {it.get('createTime')}"
        )


def cmd_show(args: argparse.Namespace) -> None:
    data = _ok(_request("GET", f"/feedback/feedbacks/{args.id}"))
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_reply(args: argparse.Namespace) -> None:
    body: dict = {"kind": args.kind, "content": args.content}
    if args.next_status:
        body["nextStatus"] = args.next_status
    data = _ok(_request("POST", f"/feedback/feedbacks/{args.id}/replies", body=body))
    reply = data.get("reply") or {}
    fb = data.get("feedback") or {}
    print(
        f"已回复 {fb.get('caseNo')}（{reply.get('authorName')} / developer={reply.get('isDeveloper')}）"
        f"→ {fb.get('statusText')}({fb.get('status')})"
    )


def cmd_triage(args: argparse.Namespace) -> None:
    body: dict = {}
    if args.status:
        body["status"] = args.status
    if args.severity is not None:
        body["severity"] = args.severity
    if args.tags is not None:
        body["tags"] = args.tags
    if args.comment:
        body["comment"] = args.comment
    data = _ok(_request("POST", f"/feedback/feedbacks/{args.id}/triage", body=body))
    fb = data.get("feedback") or {}
    print(f"已更新 {fb.get('caseNo')} → {fb.get('statusText')}({fb.get('status')}) changes={data.get('changes')}")


def cmd_close(args: argparse.Namespace) -> None:
    """回复 fix 并推 resolved，再 closed 完结。"""
    _ok(
        _request(
            "POST",
            f"/feedback/feedbacks/{args.id}/replies",
            body={"kind": "fix", "content": args.content, "nextStatus": "resolved"},
        )
    )
    data = _ok(_request("POST", f"/feedback/feedbacks/{args.id}/triage", body={"status": "closed"}))
    fb = data.get("feedback") or {}
    print(
        f"已回复并完结 {fb.get('caseNo')} → {fb.get('statusText')}({fb.get('status')}) · "
        f"resolution={fb.get('resolution')}"
    )


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    _load_env()
    ap = argparse.ArgumentParser(description="线上反馈 API 工具（使用 FEEDBACK_API_KEY）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="拉取反馈列表")
    p_list.add_argument("--status", default="open", help="open/in_progress/resolved/closed/all 等（默认 open）")
    p_list.add_argument("--json", action="store_true")
    p_list.add_argument("--out", default="")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="查看反馈详情")
    p_show.add_argument("id", type=int)
    p_show.set_defaults(func=cmd_show)

    p_reply = sub.add_parser("reply", help="以开发者身份回复（可选顺带流转状态）")
    p_reply.add_argument("id", type=int)
    p_reply.add_argument("--content", required=True)
    p_reply.add_argument(
        "--kind", default="comment", help="comment/fix/plan/release/needmore/wontfix/duplicate/internal"
    )
    p_reply.add_argument("--next-status", default="")
    p_reply.set_defaults(func=cmd_reply)

    p_triage = sub.add_parser("triage", help="定级 / 流转 / 指派")
    p_triage.add_argument("id", type=int)
    p_triage.add_argument("--status", default="")
    p_triage.add_argument("--severity", default=None)
    p_triage.add_argument("--tags", default=None)
    p_triage.add_argument("--comment", default="")
    p_triage.set_defaults(func=cmd_triage)

    p_close = sub.add_parser("close", help="回复 fix 并完结（resolved → closed）")
    p_close.add_argument("id", type=int)
    p_close.add_argument("--content", required=True)
    p_close.set_defaults(func=cmd_close)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
