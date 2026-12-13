"""数模资产与 CAM 域的 HTTP 口径（模型中心 0.36.0）。

覆盖：

- 数模资产：`AF` 自动取号、**资产码跨版本共用**（唯一键是 `资产码 + 版本号`）、
  确认入链必须已上传文件、冻结 / 解冻 / 作废、冻结态禁改；
- 数模文件：上传只允许挂草稿行、扩展名白名单、sha256 校验和、下载带 `nosniff`、
  **路径必须落在 `digital_asset/` 下**（防借下载端点读别的上传目录）；
- CAM 刀路：行程 / 碰撞 / 过切三项必须都通过才能校验通过；下发机台后同 NC 校验和的
  未判定工单转「首件待判定」；
- 扫描比对：`SM` 自动取号、引用数模必须「资产码 + 版本号」组合存在、完成必须给结论；
- 删除保护：被刀路 / 扫描引用的数模禁删；`/counts` `/meta` 静态路径不被 `/{rid}` 吃掉。
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest

from app.core import response as R
from app.core.config import settings
from app.core.db import SessionLocal
from app.modules.asset.models import Tool

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/digitalasset"
MES = "/api/v1/mes"


# ---------------- helpers ----------------


@pytest.fixture(scope="module")
def tool_no():
    """刀路必须引用真实刀具（`tool_no` 是硬引用 `ast_tool`）。"""
    db = SessionLocal()
    try:
        no = f"T{SUF}"
        db.add(Tool(tool_no=no, name=f"测试刀具_{SUF}"))
        db.commit()
        return no
    finally:
        db.close()


def _mk_project(client, headers) -> dict:
    r = client.post(
        "/api/v1/project/projects",
        headers=headers,
        json={"name": f"数模用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_asset(client, headers, **extra) -> dict:
    body = {"revisionNo": "A", "sourceFormat": "catia", "changeReason": "首版数模"}
    body.update(extra)
    r = client.post(f"{BASE}/asset-files", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_toolpath(client, headers, tool_no: str, **extra) -> dict:
    body = {
        "toolpathNo": f"TP{SUF}{uuid.uuid4().hex[:4]}",
        "assetId": extra.pop("assetId", ""),
        "assetRevision": extra.pop("assetRevision", "A"),
        "machineId": "M01",
        "toolNo": tool_no,
    }
    body.update(extra)
    r = client.post(f"{BASE}/cam-toolpaths", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


def _transition(client, headers, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


def _upload(client, headers, asset_id: str, revision_no: str, name: str, content: bytes) -> dict:
    return client.post(
        f"{BASE}/asset-files/upload",
        headers=headers,
        files={"file": (name, content, "application/octet-stream")},
        data={"asset_id": asset_id, "revision_no": revision_no},
    ).json()


# ---------------- 数模资产 ----------------


def test_asset_file_numbering_and_revision_chain(client, admin_headers):
    first = _mk_asset(client, admin_headers)
    assert first["assetId"].startswith("AF"), first
    assert first["status"] == "draft" and first["statusText"] == "草稿"
    assert first["encryptedFlag"] == "no"

    # 资产码 + 版本号唯一：同资产码同版本再建 → 68005
    r = client.post(
        f"{BASE}/asset-files",
        headers=admin_headers,
        json={
            "assetId": first["assetId"],
            "revisionNo": "A",
            "sourceFormat": "catia",
            "changeReason": "重复版本",
        },
    ).json()
    assert r["code"] == R.DIGITAL_ASSET_DUPLICATE, r

    # 资产码跨版本共用：同资产码换版本号可以建，父版本串起来
    second = _mk_asset(
        client,
        admin_headers,
        assetId=first["assetId"],
        revisionNo="B",
        parentRevision="A",
        changeReason="前保改形",
    )
    assert second["assetId"] == first["assetId"]
    assert second["parentRevision"] == "A"

    # 必填缺失一次性汇总；未知字段直接拒
    r = client.post(f"{BASE}/asset-files", headers=admin_headers, json={"revisionNo": "C"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/asset-files",
        headers=admin_headers,
        json={"revisionNo": "C", "sourceFormat": "catia", "changeReason": "x", "nope": 1},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r
    # 枚举取值非法
    r = client.post(
        f"{BASE}/asset-files",
        headers=admin_headers,
        json={"revisionNo": "C", "sourceFormat": "ug", "changeReason": "x"},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r


def test_asset_file_confirm_needs_upload_then_freeze(client, admin_headers):
    row = _mk_asset(client, admin_headers, revisionNo="A", changeReason="冻结链路")

    # 没上传文件不能确认入链（need = file_path）
    items = client.get(f"{BASE}/asset-files/{row['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    confirm = next(i for i in items if i["action"] == "confirm")
    assert confirm["allowed"] is False and confirm["reason"] == "need_fields"
    assert confirm["missingFields"] == ["file_path"]

    r = _transition(client, admin_headers, "/asset-files", row["id"], "confirm")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r

    up = _upload(client, admin_headers, row["assetId"], "A", "a.stp", b"solid-a")
    assert up["code"] == 0, up
    assert up["data"]["filePath"].startswith("digital_asset/")

    r = _transition(client, admin_headers, "/asset-files", row["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r

    # 已确认的版本不允许换文件（版本链的意义就在这里）
    r = _upload(client, admin_headers, row["assetId"], "A", "b.stp", b"solid-b")
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    r = _transition(client, admin_headers, "/asset-files", row["id"], "freeze")
    assert r["code"] == 0 and r["data"]["status"] == "frozen", r
    # 冻结态禁改 / 禁删
    r = client.put(f"{BASE}/asset-files/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r
    r = client.delete(f"{BASE}/asset-files/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    r = _transition(client, admin_headers, "/asset-files", row["id"], "unfreeze")
    assert r["code"] == 0 and r["data"]["status"] == "confirmed", r
    r = _transition(client, admin_headers, "/asset-files", row["id"], "void")
    assert r["code"] == 0 and r["data"]["status"] == "void", r
    # 当前状态没有这条边
    r = _transition(client, admin_headers, "/asset-files", row["id"], "confirm")
    assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, r
    # 动作码不存在
    r = _transition(client, admin_headers, "/asset-files", row["id"], "nope")
    assert r["code"] == R.MC_TRANSITION_ACTION_UNKNOWN, r


def test_asset_file_path_must_stay_in_digital_asset_dir(client, admin_headers):
    for bad in ("../secret.stp", "/etc/passwd", "other/x.stp"):
        r = client.post(
            f"{BASE}/asset-files",
            headers=admin_headers,
            json={
                "revisionNo": f"P{uuid.uuid4().hex[:4]}",
                "sourceFormat": "step",
                "changeReason": "路径用例",
                "filePath": bad,
            },
        ).json()
        assert r["code"] == R.DIGITAL_ASSET_FILE_INVALID, (bad, r)

    ok = _mk_asset(
        client,
        admin_headers,
        revisionNo="P1",
        sourceFormat="step",
        changeReason="路径用例",
        filePath="digital_asset/manual.stp",
    )
    assert ok["filePath"] == "digital_asset/manual.stp"


def test_upload_download_checksum_and_ext_whitelist(client, admin_headers):
    row = _mk_asset(client, admin_headers, revisionNo="A", changeReason="上传下载")
    content = b"ISO-10303-21; fake step payload" * 40000  # ≈ 1 MB，够让 fileSizeMb 不被四舍五入成 0
    digest = hashlib.sha256(content).hexdigest()

    # 扩展名白名单外直接拒
    r = _upload(client, admin_headers, row["assetId"], "A", "a.exe", b"bad")
    assert r["code"] == R.DIGITAL_ASSET_FILE_INVALID, r
    # 版本不存在
    r = _upload(client, admin_headers, row["assetId"], "Z", "a.stp", b"x")
    assert r["code"] == R.DIGITAL_ASSET_NOT_FOUND, r

    r = _upload(client, admin_headers, row["assetId"], "A", "前保险杠_A.stp", content)
    assert r["code"] == 0, r
    data = r["data"]
    assert data["checksumSha256"] == digest
    assert data["fileName"] == "前保险杠_A.stp"
    assert data["fileSizeMb"] > 0

    resp = client.get(f"{BASE}/asset-files/{row['id']}/download", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.content == content
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in resp.headers.get("content-disposition", "")

    # 收尾：清掉本用例落的盘文件（软删不删盘，测试库也不该留垃圾）
    target = Path(settings.upload_dir) / data["filePath"]
    target.unlink(missing_ok=True)


def test_toolpath_verify_guard_and_first_piece_marking(client, admin_headers, tool_no):
    asset = _mk_asset(client, admin_headers, revisionNo="A", changeReason="刀路用例")
    project = _mk_project(client, admin_headers)

    # 引用数模必须「资产码 + 版本号」组合存在
    r = client.post(
        f"{BASE}/cam-toolpaths",
        headers=admin_headers,
        json={
            "toolpathNo": f"TPX{SUF}",
            "assetId": asset["assetId"],
            "assetRevision": "Z",
            "machineId": "M01",
            "toolNo": tool_no,
        },
    ).json()
    assert r["code"] == R.DIGITAL_ASSET_REF_INVALID, r

    tp = _mk_toolpath(
        client,
        admin_headers,
        tool_no,
        assetId=asset["assetId"],
        assetRevision="A",
        ncChecksum="a" * 64,
    )
    assert tp["status"] == "draft"
    assert tp["travelLimitCheck"] == "unchecked"

    # 三项校验没全通过不能校验通过
    r = _transition(client, admin_headers, "/cam-toolpaths", tp["id"], "verify")
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    r = client.put(
        f"{BASE}/cam-toolpaths/{tp['id']}",
        headers=admin_headers,
        json={"travelLimitCheck": "pass", "collisionCheck": "pass", "overcutCheck": "fail"},
    ).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/cam-toolpaths", tp["id"], "verify")
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    r = client.put(
        f"{BASE}/cam-toolpaths/{tp['id']}",
        headers=admin_headers,
        json={"overcutCheck": "pass"},
    ).json()
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/cam-toolpaths", tp["id"], "verify")
    assert r["code"] == 0 and r["data"]["status"] == "verified", r

    # 同 NC 校验和的未判定工单
    wo = client.post(
        f"{MES}/work-orders",
        headers=admin_headers,
        json={"projectNo": project["projectNo"], "partNo": "", "ncChecksum": "a" * 64},
    ).json()
    assert wo["code"] == 0, wo

    r = _transition(client, admin_headers, "/cam-toolpaths", tp["id"], "release")
    assert r["code"] == 0 and r["data"]["status"] == "released", r

    wo_after = client.get(f"{MES}/work-orders/{wo['data']['id']}", headers=admin_headers).json()["data"]
    assert wo_after["firstPieceResult"] == "pending"

    # 已下发：无路可走、不可改
    items = client.get(f"{BASE}/cam-toolpaths/{tp['id']}/transitions", headers=admin_headers).json()["data"]["items"]
    assert items == []
    r = client.put(f"{BASE}/cam-toolpaths/{tp['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    # 刀路编号唯一
    r = client.post(
        f"{BASE}/cam-toolpaths",
        headers=admin_headers,
        json={
            "toolpathNo": tp["toolpathNo"],
            "assetId": asset["assetId"],
            "assetRevision": "A",
            "machineId": "M01",
            "toolNo": tool_no,
        },
    ).json()
    assert r["code"] == R.DIGITAL_ASSET_DUPLICATE, r


def test_scan_check_flow(client, admin_headers):
    asset = _mk_asset(client, admin_headers, revisionNo="A", changeReason="扫描用例")

    r = client.post(
        f"{BASE}/scan-checks",
        headers=admin_headers,
        json={"assetId": asset["assetId"], "assetRevision": "Z"},
    ).json()
    assert r["code"] == R.DIGITAL_ASSET_REF_INVALID, r

    r = client.post(
        f"{BASE}/scan-checks",
        headers=admin_headers,
        json={"assetId": asset["assetId"], "assetRevision": "A", "reportPath": "../x.pdf"},
    ).json()
    assert r["code"] == R.DIGITAL_ASSET_FILE_INVALID, r

    r = client.post(
        f"{BASE}/scan-checks",
        headers=admin_headers,
        json={
            "assetId": asset["assetId"],
            "assetRevision": "A",
            "scanDevice": "structured_light",
            "deviationMax": 0.12,
            "pointCount": 120000,
        },
    ).json()
    assert r["code"] == 0, r
    scan = r["data"]
    assert scan["scanNo"].startswith("SM"), scan
    assert scan["status"] == "pending"

    r = _transition(client, admin_headers, "/scan-checks", scan["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "comparing", r

    # 完成必须给结论
    r = _transition(client, admin_headers, "/scan-checks", scan["id"], "complete")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/scan-checks", scan["id"], "complete", {"result": "fail"})
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    assert r["data"]["result"] == "fail"

    # 出结论后锁定
    r = client.put(f"{BASE}/scan-checks/{scan['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r


def test_static_paths_filters_and_delete_guard(client, admin_headers, tool_no):
    asset = _mk_asset(client, admin_headers, revisionNo="A", changeReason="删除保护")
    _mk_toolpath(client, admin_headers, tool_no, assetId=asset["assetId"], assetRevision="A")

    # /counts /meta 不能被 /{rid} 吃掉
    r = client.get(f"{BASE}/asset-files/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "draft", "confirmed", "frozen", "void"}
    assert r["data"]["all"] >= 1

    r = client.get(f"{BASE}/asset-files/meta", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["flow"] == "das_asset_file"
    assert {s["value"] for s in r["data"]["states"]} == {"draft", "confirmed", "frozen", "void"}
    assert "source_format" in r["data"]["options"]

    # 关键词检索 + 白名单外列忽略
    r = client.get(f"{BASE}/asset-files?q=删除保护&filters[asset_id]={asset['assetId']}", headers=admin_headers).json()
    assert r["code"] == 0 and r["data"]["total"] == 1, r
    r = client.get(f"{BASE}/asset-files?filters[not_a_column]=1&sort=nope:desc", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 被刀路引用的数模禁删
    r = client.delete(f"{BASE}/asset-files/{asset['id']}", headers=admin_headers).json()
    assert r["code"] == R.DIGITAL_ASSET_INVALID_STATE, r

    # 未被引用的可删（进回收站）
    free = _mk_asset(client, admin_headers, revisionNo="A", changeReason="可删")
    r = client.delete(f"{BASE}/asset-files/{free['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"{BASE}/asset-files/{free['id']}", headers=admin_headers).json()
    assert r["code"] == R.DIGITAL_ASSET_NOT_FOUND, r
