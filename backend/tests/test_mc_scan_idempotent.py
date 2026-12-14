"""每日扫描幂等（模型中心 0.39.0）—— **同一 `(kind, ref_no, due_date)` 扫多少次只留一行**。

`mc_scan_log` 是 `AppendOnlyModel`（只追加、无「已处理」列、无任何改删端点），所以幂等是它
唯一能守住的东西：重复扫描既不能写两行，也不能改写历史。这里覆盖三条口径：

1. 六类发现各写一行，重扫**全部跳过**（本文件造的单号不再出现在 `items` 里）；
2. 两处落库副作用（`ast_prototype_loan.overdue` / `ast_maint_order.status → delayed`）
   重扫不会二次置标、不会把已经 `delayed` 的工单再发一次事件；
3. 扫描留痕**只读** —— 列表可检索（`q` / `filters[kind]`），改删端点一律 404/405。

数据直接写库（不走六个域的创建端点）：这一层要验的是扫描器本身，六个域的创建口径各有
自己的用例；而且直接写库才能造出「计划日期已过但还没被标记」这种扫描器真正要抓的状态。

**断言一律按本文件自己造的单号收敛**（不写 `created == 0` 这种全库口径）—— 测试库跨次残留、
别的用例也会造逾期数据，全库口径会让本文件依赖执行顺序。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.modules.asset.maint_models import MaintOrder, SoftwareLicense
from app.modules.asset.metrology_models import MetrologyInstrument
from app.modules.asset.models import PrototypeLoan
from app.modules.modelcenter.models import ScanLog
from app.modules.quality.models import Capa, ControlledDoc

SUF = uuid.uuid4().hex[:8]
TODAY = date.today()
BASE = "/api/v1/modelcenter"

CALIB_NO = f"CAL{SUF}"
LICENSE_NO = f"LIC{SUF}"
LOAN_NO = f"LN{SUF}"
MAINT_NO = f"MT{SUF}"
CAPA_NO = f"CAPA{SUF}"
DOC_NO = f"DOC{SUF}"

#: 六类发现各自对应的 `ref_no`（扫描留痕按它判重）
REF_NOS = {
    "calibration_due": CALIB_NO,
    "license_due": LICENSE_NO,
    "loan_overdue": LOAN_NO,
    "maint_delayed": MAINT_NO,
    "capa_overdue": CAPA_NO,
    "doc_due": DOC_NO,
}
MY_NOS = set(REF_NOS.values())


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


def _rows(ref_no: str) -> list[ScanLog]:
    with _session() as db:
        return list(db.scalars(select(ScanLog).where(ScanLog.ref_no == ref_no)).all())


def _scan(client, headers, kinds: list[str] | None = None) -> dict:
    r = client.post(f"{BASE}/qc/scan", headers=headers, json={"kinds": kinds or []}).json()
    assert r["code"] == 0, r
    return r["data"]


def _mine(data: dict) -> list[dict]:
    """本次**新写入**的发现里属于本文件的部分。"""
    return [i for i in data["items"] if i["refNo"] in MY_NOS]


@pytest.fixture(scope="module")
def seeded():
    """六类各造一行「该被扫到」的源数据（临期 / 已逾期）。"""
    with _session(commit=True) as db:
        db.add_all(
            [
                # 临期（warn）：有效期还有 10 天（0.45.0 起扫描源是计量器具台账）
                MetrologyInstrument(
                    instrument_no=CALIB_NO,
                    resource_code=f"EQ{SUF}",
                    instrument_name="扫描幂等器具",
                    next_date=TODAY + timedelta(days=10),
                    status="qualified",
                ),
                # 已到期（critical）
                SoftwareLicense(
                    license_no=LICENSE_NO,
                    software_name="扫描幂等软件",
                    expire_date=TODAY - timedelta(days=1),
                    status="active",
                ),
                PrototypeLoan(
                    loan_no=LOAN_NO,
                    prototype_id=0,
                    prototype_code=f"PT{SUF}",
                    borrower_name="扫描幂等借用人",
                    due_date=TODAY - timedelta(days=3),
                    status="borrowed",
                ),
                # 计划日期已过、尚未标记延迟（扫描要把它置为 delayed）
                MaintOrder(order_no=MAINT_NO, equipment_no=f"EQ{SUF}", plan_date=TODAY - timedelta(days=2)),
                Capa(capa_no=CAPA_NO, project_no="", due_date=TODAY - timedelta(days=5), status="open"),
                ControlledDoc(
                    doc_no=DOC_NO,
                    doc_name="扫描幂等文件",
                    expire_date=TODAY + timedelta(days=5),
                    status="approved",
                ),
            ]
        )
        db.flush()
    return True


def test_first_scan_writes_one_row_per_finding(client, admin_headers, seeded):
    data = _scan(client, admin_headers)
    assert data["scanDate"] == TODAY.isoformat()
    # 0.45.0 起扫描类型增加到 8 类（CRM / 期间核查）；本文件只断言自己造的数据
    assert set(REF_NOS) <= set(data["kinds"])

    mine = {i["refNo"]: i for i in _mine(data)}
    assert set(mine) == MY_NOS, mine

    for kind, ref_no in REF_NOS.items():
        rows = _rows(ref_no)
        assert len(rows) == 1, f"{kind} 写了 {len(rows)} 行"
        assert rows[0].kind == kind
        assert rows[0].ref_table
        assert rows[0].title
        assert mine[ref_no]["kind"] == kind
        assert mine[ref_no]["kindText"]
        assert mine[ref_no]["dueDate"]

    # 临期 = warn，已逾期 = critical
    assert _rows(CALIB_NO)[0].severity == "warn"
    assert _rows(DOC_NO)[0].severity == "warn"
    assert _rows(LICENSE_NO)[0].severity == "critical"
    assert _rows(CAPA_NO)[0].severity == "critical"


def test_second_scan_is_idempotent(client, admin_headers, seeded):
    _scan(client, admin_headers)  # 确保本轮基线已落库（与上一条用例的顺序无关）

    data = _scan(client, admin_headers)

    # 本文件造的单号一条都不再新写入
    assert _mine(data) == [], data["items"]
    for kind in REF_NOS:
        if kind == "maint_delayed":
            # 首轮已把工单置为 `delayed` → 它不再进 `_maint_todo`，采集器根本扫不到它
            # （这正是「副作用只落一次」的表现：重扫既不新写发现，也不重发事件）
            assert data["byKind"][kind]["found"] == 0, data["byKind"][kind]
            assert data["byKind"][kind]["created"] == 0, data["byKind"][kind]
        else:
            # 其余五类仍命中风险谓词 → 一律走「已存在 → 跳过」
            assert data["byKind"][kind]["skipped"] >= 1, data["byKind"][kind]
            assert data["byKind"][kind]["created"] == 0, data["byKind"][kind]

    # 同一 (kind, ref_no, due_date) 仍然只有一行
    for ref_no in MY_NOS:
        assert len(_rows(ref_no)) == 1, f"{ref_no} 被写了两行"


def test_scan_side_effects_are_applied_once(client, admin_headers, seeded):
    _scan(client, admin_headers)

    with _session() as db:
        loan = db.scalar(select(PrototypeLoan).where(PrototypeLoan.loan_no == LOAN_NO))
        assert loan is not None and int(loan.overdue or 0) == 1
        order = db.scalar(select(MaintOrder).where(MaintOrder.order_no == MAINT_NO))
        assert order is not None
        assert order.status == "delayed"
        assert (order.delay_reason or "").strip(), "扫描置延迟必须补兜底原因"
        version_after = order.version

    # 重扫：已标记 delayed 的工单不再进 `_maint_todo` → 不二次置标、不再发事件
    _scan(client, admin_headers)
    with _session() as db:
        order = db.scalar(select(MaintOrder).where(MaintOrder.order_no == MAINT_NO))
        assert order is not None
        assert order.status == "delayed"
        assert order.version == version_after
        assert len(_rows(MAINT_NO)) == 1


def test_scan_log_is_read_only(client, admin_headers, seeded):
    _scan(client, admin_headers)

    r = client.get(f"{BASE}/qc/scan-log", headers=admin_headers, params={"q": CAPA_NO}).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    assert len(items) == 1, items
    assert items[0]["refNo"] == CAPA_NO
    assert items[0]["kind"] == "capa_overdue"
    assert items[0]["kindText"]
    assert items[0]["dueDate"]
    assert items[0]["scanDate"] == TODAY.isoformat()

    # 按类型过滤（白名单 filter_cols）
    r = client.get(f"{BASE}/qc/scan-log", headers=admin_headers, params={"filters[kind]": "capa_overdue"}).json()
    assert r["code"] == 0, r
    assert all(i["kind"] == "capa_overdue" for i in r["data"]["items"])

    # 只追加：本表没有任何改删端点
    log_id = items[0]["id"]
    for method, path in (
        ("put", f"{BASE}/qc/scan-log/{log_id}"),
        ("patch", f"{BASE}/qc/scan-log/{log_id}"),
        ("delete", f"{BASE}/qc/scan-log/{log_id}"),
        ("delete", f"{BASE}/qc/scan-log"),
    ):
        resp = getattr(client, method)(path, headers=admin_headers)
        assert resp.status_code in (404, 405), f"{method.upper()} {path} → {resp.status_code}"

    with _session() as db:
        assert db.scalar(select(func.count()).select_from(ScanLog).where(ScanLog.ref_no == CAPA_NO)) == 1


def test_scan_kinds_subset(client, admin_headers, seeded):
    """`kinds` 只跑其中几类时，其余类型一条都不碰。"""
    data = _scan(client, admin_headers, ["capa_overdue"])
    assert data["kinds"] == ["capa_overdue"]
    assert _mine(data) == []  # 已在首轮落库
    assert data["byKind"]["capa_overdue"]["skipped"] >= 1
    assert "loan_overdue" not in data["byKind"]

    # 白名单外的值被忽略：既不报错，也不越权跑别的类型
    data = _scan(client, admin_headers, ["not_a_kind"])
    assert data["kinds"] == []
    assert data["created"] == 0
    assert data["items"] == []
