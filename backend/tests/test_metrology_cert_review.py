"""校准证书复核 + 电子签名（B6，0.49.0）。

口径：

- **归档即生效**：建证书时 `_apply_cert` 已回写器具；复核是第二道眼睛，不是生效前置。
- **通过**：写复核痕迹 + B9 电子签名，且 **复核人 ≠ 录入人** —— 违规整笔审批回滚（fail-closed）。
- **驳回才撤销效力**：最新版本被驳回 → 器具停用 + 写停用原因 + 资源计量状态回写 + 资源事件。
- 存量证书回填 `effective` 但**没有复核痕迹**（`reviewedBy` 为空）—— 不伪造历史。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import response as R
from app.core.db import SessionLocal
from app.core.exceptions import BizException
from app.modules.asset import metrology_flow_handlers as handlers
from app.modules.asset import metrology_service as svc
from app.modules.asset.metrology_models import CalibrationCert, MetrologyInstrument
from tests.conftest import approve_instance

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


@pytest.fixture(scope="module", autouse=True)
def _clean_stale_instances():
    """清掉上一轮残留的证书复核审批实例。

    `conftest` 每次运行都会 **DROP + 重建 `ast_calibration_cert`**（id 从 1 重新开始），
    而 `approval_instance` / `approval_task` 跨次运行残留 —— 上一轮留下的 running 实例
    会和本轮新证书的 id 撞上（`70004 已存在进行中的审批实例`），待办也会被
    `approve_instance` 误取。
    """
    from app.modules.approval.models import ApprovalInstance, ApprovalRecord, ApprovalTask

    db = SessionLocal()
    try:
        ids = [
            i.id
            for i in db.scalars(
                select(ApprovalInstance).where(ApprovalInstance.biz_type == "metrology_cert_review")
            )
        ]
        if ids:
            # 子表在前（approval_record / approval_task 对 instance 有真外键）
            db.query(ApprovalRecord).filter(ApprovalRecord.instance_id.in_(ids)).delete(synchronize_session=False)
            db.query(ApprovalTask).filter(ApprovalTask.instance_id.in_(ids)).delete(synchronize_session=False)
            db.query(ApprovalInstance).filter(ApprovalInstance.id.in_(ids)).delete(synchronize_session=False)
            db.commit()
    finally:
        db.close()


# ---------------- 钩子层（单测） ----------------


def _mk_cert(db, *, creator_id: int, latest: bool = True) -> CalibrationCert:
    inst = MetrologyInstrument(
        instrument_no=f"JL-RV-{SUF}-{uuid.uuid4().hex[:4]}",
        instrument_name=f"复核器具_{SUF}",
        category="calibrate",
        cycle_months=12,
        last_date=TODAY,
        next_date=TODAY + timedelta(days=365),
        status="qualified",
    )
    db.add(inst)
    db.flush()
    cert = CalibrationCert(
        cert_no=f"CERT-RV-{SUF}-{uuid.uuid4().hex[:4]}",
        cert_version=1,
        is_latest=latest,
        instrument_id=inst.id,
        instrument_no=inst.instrument_no,
        instrument_name=inst.instrument_name,
        cert_type="calibrate",
        conclusion="qualified",
        issue_date=TODAY,
        valid_to=TODAY + timedelta(days=365),
        status="approving",
        create_by=creator_id,
    )
    db.add(cert)
    db.flush()
    return cert


def test_hook_blocks_self_review(db):
    creator_id = 9_300_001
    cert = _mk_cert(db, creator_id=creator_id)

    with pytest.raises(BizException) as ex:
        handlers.on_cert_approved(db, cert, SimpleNamespace(operator_id=creator_id, comment=""))
    assert ex.value.code == R.METROLOGY_CERT_REVIEW_SOD
    # fail-closed：复核痕迹一个都不能落
    assert cert.reviewed_by == ""
    assert cert.reviewed_at is None
    assert cert.review_signature == ""


def test_hook_signs_and_verify(db):
    cert = _mk_cert(db, creator_id=9_300_002)
    handlers.on_cert_approved(db, cert, SimpleNamespace(operator_id=9_300_003, comment="数据核对无误"))

    assert cert.reviewed_by_id == 9_300_003
    assert cert.reviewed_at is not None
    assert cert.review_content_hash
    assert cert.review_signature and cert.review_sign_alg and cert.review_sign_version
    assert svc.verify_cert_signature(cert) is True

    # 改了被签名覆盖的字段 → 验签失败（签名确实绑定了内容）
    cert.conclusion = "limited"
    db.flush()
    assert svc.verify_cert_signature(cert) is False


def test_hook_reject_stops_instrument(db):
    cert = _mk_cert(db, creator_id=9_300_004)
    inst = db.get(MetrologyInstrument, cert.instrument_id)
    handlers.on_cert_rejected(db, cert, SimpleNamespace(operator_id=9_300_005, comment="  证书号与机构不符  "))

    assert cert.reject_reason == "证书号与机构不符"
    assert inst.status == "stopped"
    assert "复核未通过" in (inst.stop_reason or "")


def test_hook_reject_ignores_non_latest(db):
    cert = _mk_cert(db, creator_id=9_300_006, latest=False)
    inst = db.get(MetrologyInstrument, cert.instrument_id)
    handlers.on_cert_rejected(db, cert, SimpleNamespace(operator_id=9_300_007, comment="旧版本"))
    assert cert.reject_reason == "旧版本"
    assert inst.status == "qualified"  # 旧版本被驳回不影响器具


# ---------------- HTTP / 审批引擎链路 ----------------


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    equipment_no = f"RV{SUF}"
    r = client.post(
        f"{BASE}/equipments",
        headers=admin_headers,
        json={"equipmentNo": equipment_no, "name": f"复核用例设备_{SUF}", "category": "test", "status": "running"},
    ).json()
    assert r["code"] == 0, r
    return {"equipmentNo": equipment_no}


def _mk_instrument(client, headers, ctx, name: str) -> dict:
    r = client.post(
        f"{BASE}/metrology/instruments",
        headers=headers,
        json={
            "resourceCode": ctx["equipmentNo"],
            "instrumentName": f"{name}_{SUF}",
            "category": "calibrate",
            "cycleMonths": 12,
            "lastDate": D(-30),
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def _mk_cert_http(client, headers, inst: dict, tag: str) -> dict:
    r = client.post(
        f"{BASE}/metrology/certificates",
        headers=headers,
        json={
            "certNo": f"CERT-RV-{SUF}-{tag}",
            "instrumentNo": inst["instrumentNo"],
            "conclusion": "qualified",
            "issueDate": D(0),
            "validTo": D(365),
        },
    ).json()
    assert r["code"] == 0, r
    return r["data"]


def test_cert_starts_as_draft_and_submit_moves_to_approving(client, admin_headers, ctx):
    inst = _mk_instrument(client, admin_headers, ctx, "提交器具")
    cert = _mk_cert_http(client, admin_headers, inst, "SUBMIT")
    assert cert["status"] == "draft"
    assert cert["statusText"] == "待复核"
    assert cert["signatureValid"] is False

    r = client.post(f"{BASE}/metrology/certificates/{cert['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["status"] == "approving"

    # 非 draft 不能重复提交
    r = client.post(f"{BASE}/metrology/certificates/{cert['id']}/submit", headers=admin_headers).json()
    assert r["code"] != 0, r


def test_meta_edit_blocked_after_submit(client, admin_headers, ctx):
    """复核中 / 已生效的证书不允许改元数据（要改只能新建版本）。"""
    inst = _mk_instrument(client, admin_headers, ctx, "元数据器具")
    cert = _mk_cert_http(client, admin_headers, inst, "META")

    r = client.put(f"{BASE}/metrology/certificates/{cert['id']}", headers=admin_headers, json={"remark": "草稿备注"})
    assert r.json()["code"] == 0, r.text

    r = client.post(f"{BASE}/metrology/certificates/{cert['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    r = client.put(f"{BASE}/metrology/certificates/{cert['id']}", headers=admin_headers, json={"remark": "审批中改"})
    assert r.json()["code"] == R.METROLOGY_CERT_VERSION_CONFLICT, r.text


def test_full_review_writes_signature(client, admin_headers, ctx):
    inst = _mk_instrument(client, admin_headers, ctx, "通过器具")
    cert = _mk_cert_http(client, admin_headers, inst, "PASS")
    r = client.post(f"{BASE}/metrology/certificates/{cert['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    approve_instance("metrology_cert_review", cert["id"], times=2, comment="复核通过")

    r = client.get(f"{BASE}/metrology/certificates/{cert['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    data = r["data"]
    assert data["status"] == "effective"
    assert data["statusText"] == "已生效"
    assert data["reviewedBy"]
    assert data["signatureValid"] is True


def test_self_review_rolls_back_whole_approval(client, admin_headers, ctx, db):
    inst = _mk_instrument(client, admin_headers, ctx, "自批器具")
    cert = _mk_cert_http(client, admin_headers, inst, "SOD")
    r = client.post(f"{BASE}/metrology/certificates/{cert['id']}/submit", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 先过第一个节点（实例未完成，钩子不跑）
    approve_instance("metrology_cert_review", cert["id"], times=1)

    from app.modules.approval.models import ApprovalInstance, ApprovalTask

    assignee = 0
    for task in db.scalars(select(ApprovalTask).where(ApprovalTask.status == "pending", ApprovalTask.deleted == 0)):
        instance = db.get(ApprovalInstance, task.instance_id)
        if instance and instance.biz_type == "metrology_cert_review" and instance.biz_id == cert["id"]:
            assignee = int(task.assignee_id)
            break
    assert assignee, "没有待办"

    row = db.get(CalibrationCert, cert["id"])
    row.create_by = assignee
    db.commit()

    with pytest.raises(BizException) as ex:
        approve_instance("metrology_cert_review", cert["id"], times=1)
    assert ex.value.code == R.METROLOGY_CERT_REVIEW_SOD

    # 整笔审批回滚：证书仍停在复核中、没有任何复核痕迹
    db.expire_all()
    row = db.get(CalibrationCert, cert["id"])
    assert row.status == "approving"
    assert row.review_signature == ""


def test_legacy_cert_has_no_review_trace(client, admin_headers, ctx, db):
    """存量证书回填 `effective` 但没有复核痕迹 —— 不伪造历史。"""
    row = db.scalar(
        select(CalibrationCert).where(CalibrationCert.status == "effective", CalibrationCert.reviewed_by == "")
    )
    if row is None:
        pytest.skip("库里没有存量证书")
    r = client.get(f"{BASE}/metrology/certificates/{row.id}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["reviewedBy"] == ""
    assert r["data"]["signatureValid"] is False


def test_close_session_is_clean():
    """占位：确保模块级 SessionLocal 用法没有泄漏（其余用例各自开 session）。"""
    db = SessionLocal()
    db.close()
