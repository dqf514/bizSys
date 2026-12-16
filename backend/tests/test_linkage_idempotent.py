"""联动幂等（模型中心 0.36.0）—— **同一事件发两次不重复建单、不重复写成本行**。

覆盖首批四条写库联动（`critical=True`）的幂等口径：

- E06 齐套就绪 → 按**生效** BOM 批量建工单草稿（判重 `(project_no, part_no)`；草稿 BOM
  不驱动工单；引用不到 `ast_item` 的子件行跳过而不是回滚「确认齐套」）；
- 刀路下发 → 同 NC 校验和的未判定工单转「首件待判定」（只动空值行，重放不二次置标）；
- E03 工单完工 → 幂等写一条 0 值人工成本行（`prj_cost_ledger` 无唯一索引，靠先查后插）；
- E08 外协验收 → 幂等写一条外协成本行。

**重放一律用独立会话并 commit**：既避开 MySQL REPEATABLE READ 的快照陈旧（否则重放读不到
HTTP 刚提交的行，会把幂等写成「看起来重复」），也让「万一真的重复建了单」能被断言抓到
（回滚掉就什么都看不见了）。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged
from app.core.db import SessionLocal
from app.modules.asset.models import Bom, BomLine, Item, Tool
from app.modules.crm.models import Customer
from app.modules.digitalasset.models import AssetFile, CamToolpath
from app.modules.mes.models import Kitting, Outsourcing, WorkOrder
from app.modules.modelcenter import wiring
from app.modules.project.models import ProjectCostLedger

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/mes"
DA = "/api/v1/digitalasset"

CODE_A = f"PA{SUF}"
CODE_B = f"PB{SUF}"
CODE_C = f"PC{SUF}"  # 只挂在草稿 BOM 上 —— 不该生成工单
CODE_MISSING = f"PX{SUF}"  # 生效 BOM 里挂的未建档料号 —— 跳过而不是回滚


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    """项目 + 3 个存货 + 1 张生效 BOM（含未建档料号）+ 1 张草稿 BOM + 1 把刀。"""
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"联动幂等项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    project = r["data"]

    with _session(commit=True) as db:
        items = [Item(code=c, name=f"联动料号_{c}") for c in (CODE_A, CODE_B, CODE_C)]
        db.add_all(items)
        db.flush()

        bom = Bom(
            bom_no=f"BM{SUF}",
            parent_item_id=items[0].id,
            parent_item_code=items[0].code,
            parent_item_name=items[0].name,
            status="effective",
            project_id=project["id"],
        )
        draft = Bom(
            bom_no=f"BD{SUF}",
            parent_item_id=items[0].id,
            parent_item_code=items[0].code,
            parent_item_name=items[0].name,
            status="draft",
            project_id=project["id"],
        )
        db.add_all([bom, draft])
        db.flush()
        db.add_all(
            [
                BomLine(bom_id=bom.id, item_id=items[0].id, item_code=CODE_A, proc_route_no="R10"),
                BomLine(bom_id=bom.id, item_id=items[1].id, item_code=CODE_B, proc_route_no="R20"),
                BomLine(bom_id=bom.id, item_code=CODE_MISSING, item_name="未建档料号"),
                BomLine(bom_id=draft.id, item_id=items[2].id, item_code=CODE_C),
            ]
        )
        tool = Tool(tool_no=f"TL{SUF}", name=f"联动刀具_{SUF}")
        db.add(tool)
        db.flush()
        tool_no = tool.tool_no

    return {"project": project, "toolNo": tool_no}


def _part_nos(project_no: str) -> list[str]:
    with _session() as db:
        return list(
            db.scalars(
                select(WorkOrder.part_no).where(WorkOrder.project_no == project_no, WorkOrder.deleted == 0)
            ).all()
        )


def _replay(fn, biz_type: str, biz_id: int, to_status: str) -> None:
    """用独立会话重放一次事件处理器并提交。"""
    with _session(commit=True) as db:
        fn(DocumentStatusChanged(biz_type=biz_type, biz_id=biz_id, to_status=to_status, db=db))


def _transition(client, headers, base: str, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{base}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


def _any_supplier() -> str:
    """任取一个可用供应商（测试库里可能已有，取不到就现建一个）。"""
    with _session() as db:
        row = db.scalar(select(Customer).where(Customer.partner_type == "supplier", Customer.deleted == 0))
        if row is not None:
            return row.customer_no
    with _session(commit=True) as db:
        row = Customer(customer_no=f"SL{SUF}", name=f"联动供应商_{SUF}", partner_type="supplier")
        db.add(row)
        db.flush()
        return row.customer_no


def _cost_rows(source_type: str, source_no: str) -> list[ProjectCostLedger]:
    with _session() as db:
        return list(
            db.scalars(
                select(ProjectCostLedger).where(
                    ProjectCostLedger.source_type == source_type,
                    ProjectCostLedger.source_no == source_no,
                    ProjectCostLedger.deleted == 0,
                )
            ).all()
        )


# ---------------- E06 齐套就绪 → 批量建工单 ----------------


def test_kitting_ready_creates_work_orders_once(client, admin_headers, ctx):
    project_no = ctx["project"]["projectNo"]
    r = client.post(f"{BASE}/kittings", headers=admin_headers, json={"projectNo": project_no}).json()
    assert r["code"] == 0, r
    kit = r["data"]

    r = _transition(client, admin_headers, BASE, "/kittings", kit["id"], "confirm")
    assert r["code"] == 0 and r["data"]["status"] == "ready", r

    parts = _part_nos(project_no)
    assert set(parts) == {CODE_A, CODE_B}, parts
    with _session() as db:
        rows = list(
            db.scalars(select(WorkOrder).where(WorkOrder.project_no == project_no, WorkOrder.deleted == 0)).all()
        )
        assert all(w.status == "pending" for w in rows)
        assert all(kit["kittingNo"] in (w.remark or "") for w in rows)

    # 重放同一事件：不重复建单
    _replay(wiring._on_kitting_ready, "mes_kitting", kit["id"], "ready")
    assert len(_part_nos(project_no)) == len(parts)

    # 业务侧来回切一次也仍然幂等
    r = _transition(client, admin_headers, BASE, "/kittings", kit["id"], "shortage")
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, BASE, "/kittings", kit["id"], "confirm")
    assert r["code"] == 0, r
    assert len(_part_nos(project_no)) == len(parts)


# ---------------- 刀路下发 → 首件待判定 ----------------


def test_toolpath_release_marks_first_piece_once(client, admin_headers, ctx):
    project_no = ctx["project"]["projectNo"]
    checksum = "b" * 64

    r = client.post(
        f"{DA}/asset-files",
        headers=admin_headers,
        json={"revisionNo": "A", "sourceFormat": "catia", "changeReason": "联动幂等"},
    ).json()
    assert r["code"] == 0, r
    asset = r["data"]

    r = client.post(
        f"{DA}/cam-toolpaths",
        headers=admin_headers,
        json={
            "toolpathNo": f"TPL{SUF}",
            "assetId": asset["assetId"],
            "assetRevision": "A",
            "machineId": "M01",
            "toolNo": ctx["toolNo"],
            "ncChecksum": checksum,
            "travelLimitCheck": "pass",
            "collisionCheck": "pass",
            "overcutCheck": "pass",
        },
    ).json()
    assert r["code"] == 0, r
    tp = r["data"]

    r = client.post(
        f"{BASE}/work-orders",
        headers=admin_headers,
        json={"projectNo": project_no, "ncChecksum": checksum},
    ).json()
    assert r["code"] == 0, r
    wo_id = r["data"]["id"]

    r = _transition(client, admin_headers, DA, "/cam-toolpaths", tp["id"], "verify")
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, DA, "/cam-toolpaths", tp["id"], "release")
    assert r["code"] == 0 and r["data"]["status"] == "released", r

    with _session() as db:
        row = db.get(WorkOrder, wo_id)
        assert row is not None
        assert row.first_piece_result == "pending"
        version_after = row.version

    # 重放：只动空值行 → 不二次置标、版本不再自增
    _replay(wiring._on_toolpath_released, "das_cam_toolpath", tp["id"], "released")

    with _session() as db:
        row = db.get(WorkOrder, wo_id)
        assert row.first_piece_result == "pending"
        assert row.version == version_after


# ---------------- 成本归集幂等 ----------------


def test_cost_rows_are_written_once(client, admin_headers, ctx):
    project_no = ctx["project"]["projectNo"]

    # 工单完工 → 0 值人工成本行
    r = client.post(
        f"{BASE}/work-orders",
        headers=admin_headers,
        json={"projectNo": project_no, "machineId": "M01"},
    ).json()
    assert r["code"] == 0, r
    wo = r["data"]
    r = _transition(client, admin_headers, BASE, "/work-orders", wo["id"], "start", {"startTime": "2026-12-01 08:00"})
    assert r["code"] == 0, r
    r = client.put(f"{BASE}/work-orders/{wo['id']}", headers=admin_headers, json={"firstPieceResult": "pass"}).json()
    assert r["code"] == 0, r
    r = _transition(
        client,
        admin_headers,
        BASE,
        "/work-orders",
        wo["id"],
        "complete",
        {"endTime": "2026-12-01 18:00", "quantityGood": 1},
    )
    assert r["code"] == 0 and r["data"]["status"] == "done", r

    _replay(wiring._on_work_order_done, "mes_work_order", wo["id"], "done")

    # 外协验收 → 外协成本行
    r = client.post(
        f"{BASE}/outsourcings",
        headers=admin_headers,
        json={
            "projectNo": project_no,
            "supplier": _any_supplier(),
            "content": "联动幂等外协",
            "price": 88.5,
        },
    ).json()
    assert r["code"] == 0, r
    order = r["data"]
    for action in ("start", "return"):
        r = _transition(client, admin_headers, BASE, "/outsourcings", order["id"], action)
        assert r["code"] == 0, r
    # FB202612150013 闸门：验收需要**已判定合格**的来料检验单（source_type=outsourcing +
    # 外协单号，与回厂联动建草稿同口径）——先建单再验收
    from app.modules.quality.models import Inspection

    with _session(commit=True) as db:
        db.add(
            Inspection(
                inspection_no=f"IQCLNK{SUF}",
                inspection_type="iqc",
                source_type="outsourcing",
                source_no=order["orderNo"],
                status="judged",
                result="pass",
            )
        )
    r = _transition(client, admin_headers, BASE, "/outsourcings", order["id"], "accept", {"iqcResult": "pass"})
    assert r["code"] == 0 and r["data"]["status"] == "accepted", r

    _replay(wiring._on_outsourcing_accepted, "mes_outsourcing", order["id"], "accepted")

    labor = _cost_rows("work_order", wo["workOrderNo"])
    outsourced = _cost_rows("outsourcing", order["orderNo"])
    assert len(labor) == 1, [r.note for r in labor]
    assert len(outsourced) == 1, [r.note for r in outsourced]
    assert float(outsourced[0].amount) == 88.5


# ---------------- 联动读不到单据时静默跳过 ----------------


def test_handlers_ignore_unknown_rows():
    """单据不存在 / 已软删时处理器直接返回（不抛、不写库）。"""
    missing = 99999999
    _replay(wiring._on_kitting_ready, "mes_kitting", missing, "ready")
    _replay(wiring._on_work_order_done, "mes_work_order", missing, "done")
    _replay(wiring._on_toolpath_released, "das_cam_toolpath", missing, "released")
    _replay(wiring._on_outsourcing_accepted, "mes_outsourcing", missing, "accepted")

    with _session() as db:
        assert db.scalar(select(Kitting.id).where(Kitting.id == missing)) is None
        assert db.scalar(select(CamToolpath.id).where(CamToolpath.id == missing)) is None
        assert db.scalar(select(AssetFile.id).where(AssetFile.id == missing)) is None
        assert db.scalar(select(Outsourcing.id).where(Outsourcing.id == missing)) is None
