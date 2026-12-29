"""外协 11 节点与全流程协同（P4-A / F08 / G-12，0.106.0）。

口径铁律：
- **主表四态不动**（`ordered/processing/returned/accepted`），扩展过程全由 `mes_outsourcing_node` 子表承载；
  归档用 `archived_at` 标记，不设第 5 个主状态。
- **B-02**：采购链只生成 `pur_request` / `pur_contract` 的 **draft 草稿**并通知采购员补全提交审批，
  绝不自动提交或批准采购单据。
- **B-04**：回厂/检验合格只触发齐套提示（事项中心提醒），齐套解锁仍由授权人人工确认。
- **B-16**：逾期只生成提醒事项与催办通知（可配置升级通知负责人角色），**绝不自动改项目计划日期**。
- **IQC 与成本**：保留既有回厂自动建 IQC 草稿、`iqc_passed` 验收硬闸门与验收自动写成本逻辑，
  列表「检验结论」列优先回显真实检验单结论（消除手填 `iqc_result` 与真实结论两张皮）。
- 所有写函数**不 commit**，事务边界在 router / 事件事务。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.common.events import DocumentStatusChanged, subscribe
from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.mes.models import ChangeRequest, Outsourcing, OutsourcingHandover, OutsourcingNode
from app.modules.modelcenter.numbers import next_unique_no

#: 11 个标准节点（顺序固定）；(code, 中文名)
STANDARD_NODES: tuple[tuple[str, str], ...] = (
    ("demand", "需求发起"),
    ("tech_review", "技术评审与图纸下发"),
    ("supplier_select", "选商与采购审批"),
    ("order_place", "下单与采购链"),
    ("material_issue", "发料与交接"),
    ("machining", "加工过程跟踪"),
    ("first_piece", "首件确认"),
    ("ship_return", "回厂发运"),
    ("iqc", "回厂与来料检验"),
    ("warehousing", "入库与齐套提示"),
    ("settle", "成本归集与结算"),
)
STANDARD_NODE_MAP = dict(STANDARD_NODES)
#: 常用可选节点（不在默认 11 项中自动铺开，用户按需添加；也可从字典 mes_os_node 扩展自定义码）
OPTIONAL_NODES: dict[str, str] = {"nc_handle": "不合格/返工闭环", "pre_audit": "供方资质预审"}

NODE_STATUSES = {"pending": "待开始", "doing": "进行中", "done": "已完成", "skipped": "已跳过"}

_LINK_OS = "/modelcenter/outsourcings"


# ---------------- 查询与序列化 ----------------


def get_outsourcing(db: Session, rid: int) -> Outsourcing:
    row = db.get(Outsourcing, rid)
    if row is None or row.deleted:
        raise BizException(R.MES_NOT_FOUND, "外协单不存在或已删除")
    return row


def assert_not_archived(row: Outsourcing) -> None:
    if row.archived_at is not None:
        raise BizException(
            R.MES_GUARD_BLOCKED, f"外协单 {row.order_no} 已归档，主表与历史节点不可修改（可追加备注说明）"
        )


def _dt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _d(value: date | None) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def node_out(n: OutsourcingNode) -> dict:
    return {
        "id": n.id,
        "outsourcingId": n.outsourcing_id,
        "nodeCode": n.node_code,
        "nodeName": n.node_name or STANDARD_NODE_MAP.get(n.node_code, n.node_code),
        "isStandard": n.is_standard or 0,
        "nodeSeq": n.node_seq or 0,
        "status": n.status,
        "statusText": NODE_STATUSES.get(n.status, n.status),
        "planDate": _d(n.plan_date),
        "actualDate": _d(n.actual_date),
        "ownerName": n.owner_name or "",
        "externalReportNote": n.external_report_note or "",
        "externalProgressPct": n.external_progress_pct,
        "confirmedBy": n.confirmed_by or "",
        "confirmedAt": _dt(n.confirmed_at),
        "remark": n.remark or "",
    }


def handover_out(h: OutsourcingHandover) -> dict:
    pending_parts: list[str] = []
    if not h.project_by:
        pending_parts.append("项目方")
    if not h.warehouse_by:
        pending_parts.append("仓库")
    if not h.supplier_by:
        pending_parts.append("供应商")
    return {
        "id": h.id,
        "handoverNo": h.handover_no,
        "outsourcingId": h.outsourcing_id,
        "stockOrderId": h.stock_order_id,
        "stockOrderNo": h.stock_order_no or "",
        "quantity": float(h.quantity) if h.quantity is not None else None,
        "status": h.status,
        "statusText": "已取消" if h.status == "cancelled" else ("已三方确认" if h.status == "confirmed" else "待确认"),
        "pendingParts": pending_parts,
        "projectBy": h.project_by or "",
        "projectAt": _dt(h.project_at),
        "warehouseBy": h.warehouse_by or "",
        "warehouseAt": _dt(h.warehouse_at),
        "supplierBy": h.supplier_by or "",
        "supplierAt": _dt(h.supplier_at),
        "remark": h.remark or "",
        "createTime": _dt(h.create_time),
    }


# ---------------- 节点服务 ----------------


def ensure_standard_nodes(db: Session, row: Outsourcing) -> list[OutsourcingNode]:
    existing = {
        n.node_code: n
        for n in db.scalars(
            select(OutsourcingNode).where(OutsourcingNode.outsourcing_id == row.id, OutsourcingNode.deleted == 0)
        ).all()
    }
    out: list[OutsourcingNode] = []
    changed = False
    for seq, (code, label) in enumerate(STANDARD_NODES, start=1):
        n = existing.get(code)
        if n is None:
            n = OutsourcingNode(
                outsourcing_id=row.id,
                node_code=code,
                node_name=label,
                is_standard=1,
                node_seq=seq,
                status="pending",
                owner_name="",
                external_report_note="",
                confirmed_by="",
                remark="",
                create_by=row.create_by,
                update_by=row.create_by,
            )
            db.add(n)
            changed = True
        out.append(n)
    for n in db.scalars(
        select(OutsourcingNode)
        .where(OutsourcingNode.outsourcing_id == row.id, OutsourcingNode.deleted == 0)
        .order_by(OutsourcingNode.node_seq, OutsourcingNode.id)
    ).all():
        if n.node_code not in STANDARD_NODE_MAP:
            out.append(n)
    if changed:
        db.flush()
    out.sort(key=lambda n: (n.node_seq or 999, n.id or 0))
    return out


def add_custom_node(db: Session, row: Outsourcing, data: dict[str, Any], user: User) -> OutsourcingNode:
    """新增自定义扩展节点（初始 pending 待执行，不直接标完成）。"""
    assert_not_archived(row)
    import uuid as _uuid

    from app.core.exceptions import BizException as _BE

    name = str(data.get("nodeName") or "").strip()
    code = str(data.get("nodeCode") or "").strip()[:32]
    if not name and not code:
        raise _BE(R.GENERIC_PARAM, "节点名称不能为空")
    if not code:
        code = f"ext_{_uuid.uuid4().hex[:8]}"
    n = _get_or_add_node(db, row, code, name)
    if name:
        n.node_name = name[:64]
    if data.get("planDate"):
        from datetime import date as _date

        n.plan_date = _date.fromisoformat(str(data["planDate"])[:10])
    if data.get("ownerName"):
        n.owner_name = str(data["ownerName"])[:64]
    n.update_by = user.id
    db.flush()
    return n


def list_nodes(db: Session, outsourcing_id: int) -> list[dict]:
    row = get_outsourcing(db, outsourcing_id)
    return [node_out(n) for n in ensure_standard_nodes(db, row)]


def _get_or_add_node(db: Session, row: Outsourcing, node_code: str, node_name: str = "") -> OutsourcingNode:
    code = (node_code or "").strip()[:32]
    if not code:
        raise BizException(R.GENERIC_PARAM, "节点编码不能为空")
    ensure_standard_nodes(db, row)
    n = db.scalar(
        select(OutsourcingNode).where(
            OutsourcingNode.outsourcing_id == row.id, OutsourcingNode.node_code == code, OutsourcingNode.deleted == 0
        )
    )
    if n is not None:
        return n
    # 自定义节点：名称优先入参，再查 OPTIONAL_NODES / 字典 mes_os_node，最后显示 code
    label = node_name.strip() or OPTIONAL_NODES.get(code, "")
    if not label:
        from app.modules.admin.models import DictItem

        d = db.scalar(
            select(DictItem).where(
                DictItem.dict_type_code == "mes_os_node", DictItem.value == code, DictItem.deleted == 0
            )
        )
        label = d.label if d else code
    max_seq = db.scalar(
        select(func.max(OutsourcingNode.node_seq)).where(OutsourcingNode.outsourcing_id == row.id)
    ) or len(STANDARD_NODES)
    n = OutsourcingNode(
        outsourcing_id=row.id,
        node_code=code,
        node_name=label[:64],
        is_standard=0,
        node_seq=int(max_seq) + 1,
        status="pending",
        owner_name="",
        external_report_note="",
        confirmed_by="",
        remark="",
        create_by=row.create_by,
        update_by=row.create_by,
    )
    db.add(n)
    db.flush()
    return n


def confirm_node(db: Session, row: Outsourcing, node_code: str, user: User, data: dict[str, Any]) -> OutsourcingNode:
    assert_not_archived(row)
    n = _get_or_add_node(db, row, node_code, str(data.get("nodeName") or ""))
    if n.status == "skipped":
        raise BizException(R.MES_INVALID_STATE, f"节点「{n.node_name}」已跳过，不能确认完成（如需恢复请先重置）")

    # 发料节点：三方交接确认硬闸门（有交接单且全部确认；无交接单需显式勾选未发料/自带料确认）
    if n.node_code == "material_issue":
        active_ho = list(
            db.scalars(
                select(OutsourcingHandover).where(
                    OutsourcingHandover.outsourcing_id == row.id,
                    OutsourcingHandover.deleted == 0,
                    OutsourcingHandover.status != "cancelled",
                )
            ).all()
        )
        if not active_ho and not data.get("noMaterialHandover"):
            raise BizException(
                R.MES_GUARD_BLOCKED, "尚未登记发料交接单；如为供应商自带料无需交接，请勾选「无需发料交接」并填写说明"
            )
        pending_ho = [h for h in active_ho if h.status != "confirmed"]
        if pending_ho:
            raise BizException(
                R.MES_GUARD_BLOCKED,
                f"发料交接三方确认未完成（待完成 {len(pending_ho)} 批，需项目/仓库/供应商三方全部确认）",
            )

    if n.node_code == "tech_review":
        from app.modules.mes.service import _check_asset_revision

        aid = str(data.get("assetId") or row.asset_id or "").strip()
        rev = str(data.get("revision") or row.revision or "").strip()
        if aid and rev:
            _check_asset_revision(db, aid, rev)
            _assert_asset_not_void(db, aid, rev)
        if aid:
            row.asset_id = aid
        if rev:
            row.revision = rev
        row.review_passed = 1

    plan_date = data.get("planDate")
    if plan_date:
        n.plan_date = date.fromisoformat(str(plan_date)[:10]) if isinstance(plan_date, str) else plan_date
    n.status = "done"
    n.actual_date = date.today()
    n.confirmed_by = (user.name or user.username or str(user.id))[:64]
    n.confirmed_at = datetime.now()
    if data.get("ownerName"):
        n.owner_name = str(data["ownerName"])[:64]
    if data.get("remark") is not None:
        n.remark = str(data["remark"])[:1000]
    n.update_by = user.id
    db.flush()

    # 外协节点联动齐套提示（B-04：只提示，不自动解锁齐套）
    if n.node_code in ("warehousing", "iqc"):
        ops_notify(
            db,
            "kitting_outsourcing_ready",
            f"os_ready:{row.id}:{n.node_code}",
            title=f"外协单 {row.order_no} 节点「{n.node_name}」已完成（齐套提示）",
            content=(
                f"零件 {row.part_no or '-'} 外协已完成「{n.node_name}」，"
                "请在齐套检查中人工复核解锁（不自动改齐套状态）。"
            ),
            row=row,
        )
    return n


def _assert_asset_not_void(db: Session, asset_id: str, revision: str) -> None:
    from app.modules.digitalasset.models import AssetFile

    af = db.scalar(
        select(AssetFile).where(
            AssetFile.asset_id == asset_id, AssetFile.revision_no == revision, AssetFile.deleted == 0
        )
    )
    if af is not None and af.status == "void":
        raise BizException(R.MES_REF_INVALID, f"数模 {asset_id} 版本 {revision} 已作废，不可用于外协评审/下单")


def update_node_progress(
    db: Session, row: Outsourcing, node_code: str, data: dict[str, Any], user: User
) -> OutsourcingNode:
    """受控进度填报（供应商门户与内部共用）：只改进度说明/百分比/预计完成时间，不改主状态与价格数量。"""
    assert_not_archived(row)
    n = _get_or_add_node(db, row, node_code, str(data.get("nodeName") or ""))
    if n.status in ("done", "skipped"):
        raise BizException(R.MES_INVALID_STATE, f"节点「{n.node_name}」已结束，不能再填报进度")
    note = str(data.get("note") or data.get("externalReportNote") or "").strip()
    if not note:
        raise BizException(R.GENERIC_PARAM, "进度说明不能为空")
    pct = data.get("progressPct", data.get("externalProgressPct"))
    if pct is not None and pct != "":
        pct_int = int(pct)
        if pct_int < 0 or pct_int > 100:
            raise BizException(R.GENERIC_PARAM, "进度百分比必须在 0~100 之间")
        n.external_progress_pct = pct_int
    n.external_report_note = note[:1000]
    n.status = "doing"
    if data.get("expectedFinishDate"):
        n.plan_date = date.fromisoformat(str(data["expectedFinishDate"])[:10])
    if data.get("ownerName"):
        n.owner_name = str(data["ownerName"])[:64]
    n.update_by = user.id
    db.flush()
    # 通知项目/采购关注人（排除填报人本人）
    notify_by_os_role(
        db,
        "mc_pm",
        f"外协进度填报：{row.order_no} {n.node_name}",
        (
            f"{user.name or user.username} 填报：{note[:80]}"
            f"（进度 {n.external_progress_pct if n.external_progress_pct is not None else '-'}%）"
        ),
        row,
        exclude_user_id=user.id,
    )
    return n


def skip_node(db: Session, row: Outsourcing, node_code: str, reason: str, user: User) -> OutsourcingNode:
    assert_not_archived(row)
    if not (reason or "").strip():
        raise BizException(R.GENERIC_PARAM, "跳过节点必须填写原因留痕")
    n = _get_or_add_node(db, row, node_code)
    if n.status == "done":
        raise BizException(R.MES_INVALID_STATE, f"节点「{n.node_name}」已完成，不能标记跳过")
    n.status = "skipped"
    n.remark = reason.strip()[:1000]
    n.confirmed_by = (user.name or user.username or str(user.id))[:64]
    n.confirmed_at = datetime.now()
    n.update_by = user.id
    db.flush()
    return n


# ---------------- 三方交接 ----------------


def list_handovers(db: Session, outsourcing_id: int) -> list[dict]:
    get_outsourcing(db, outsourcing_id)
    rows = list(
        db.scalars(
            select(OutsourcingHandover)
            .where(OutsourcingHandover.outsourcing_id == outsourcing_id, OutsourcingHandover.deleted == 0)
            .order_by(OutsourcingHandover.id.desc())
        ).all()
    )
    return [handover_out(h) for h in rows]


def add_handover(db: Session, row: Outsourcing, data: dict[str, Any], user: User) -> OutsourcingHandover:
    assert_not_archived(row)
    stock_order_id = data.get("stockOrderId")
    stock_no = ""
    if stock_order_id:
        from app.modules.procurement.models import StockOrder

        so = db.get(StockOrder, int(stock_order_id))
        if so is None or so.deleted:
            raise BizException(R.MES_REF_INVALID, "关联的出库单不存在或已删除")
        stock_no = so.order_no or ""
    h = OutsourcingHandover(
        handover_no=next_unique_no(db, "outsourcing_handover", OutsourcingHandover, "handover_no"),
        outsourcing_id=row.id,
        stock_order_id=int(stock_order_id) if stock_order_id else None,
        stock_order_no=stock_no,
        quantity=float(data["quantity"]) if data.get("quantity") not in (None, "") else row.qty,
        status="pending",
        project_by="",
        warehouse_by="",
        supplier_by="",
        remark=str(data.get("remark") or "")[:500],
        create_by=user.id,
        update_by=user.id,
    )
    db.add(h)
    db.flush()
    return h


def confirm_handover(db: Session, handover_id: int, part: str, user: User) -> OutsourcingHandover:
    h = db.get(OutsourcingHandover, handover_id)
    if h is None or h.deleted:
        raise BizException(R.MES_NOT_FOUND, "交接单不存在或已删除")
    if h.status == "cancelled":
        raise BizException(R.MES_INVALID_STATE, "交接单已取消，不能确认")
    col_by = {"project": "project_by", "warehouse": "warehouse_by", "supplier": "supplier_by"}.get(part)
    col_at = {"project": "project_at", "warehouse": "warehouse_at", "supplier": "supplier_at"}.get(part)
    if not col_by or not col_at:
        raise BizException(R.GENERIC_PARAM, "确认方只能是 project（项目）/ warehouse（仓库）/ supplier（供应商）")
    setattr(h, col_by, (user.name or user.username or str(user.id))[:64])
    setattr(h, col_at, datetime.now())
    h.update_by = user.id
    if h.project_by and h.warehouse_by and h.supplier_by:
        h.status = "confirmed"
    db.flush()
    return h


def cancel_handover(db: Session, handover_id: int, user: User, reason: str) -> OutsourcingHandover:
    h = db.get(OutsourcingHandover, handover_id)
    if h is None or h.deleted:
        raise BizException(R.MES_NOT_FOUND, "交接单不存在或已删除")
    if h.status == "confirmed":
        raise BizException(R.MES_INVALID_STATE, "已完成三方确认的交接单不能取消")
    h.status = "cancelled"
    h.remark = f"{h.remark or ''} [取消原因:{(reason or '').strip() or '未填写'}]"[:500]
    h.update_by = user.id
    db.flush()
    return h


# ---------------- 采购链（B-02 只建草稿） ----------------


def resolve_supplier(db: Session, row: Outsourcing):
    """解析供应商主数据：优先 supplier_id，其次按 customer_no 匹配 partner_type ∈ supplier/both。"""
    from app.modules.crm.models import Customer

    q = select(Customer).where(Customer.deleted == 0)
    if row.supplier_id:
        c = db.get(Customer, row.supplier_id)
        if c is not None and not c.deleted:
            return c
    if row.supplier:
        return db.scalar(q.where(Customer.customer_no == row.supplier, Customer.partner_type.in_(("supplier", "both"))))
    return None


def create_purchase_drafts(db: Session, row: Outsourcing, user: User, *, with_contract: bool = False) -> dict[str, Any]:
    """只生成 draft 草稿并回填主表关联（不提交、不审批 —— B-02 铁律）。"""
    from app.modules.mes.service import _check_asset_revision

    assert_not_archived(row)
    sup = resolve_supplier(db, row)
    if sup is None:
        raise BizException(
            R.MES_REF_INVALID,
            "未找到对应供应商往来单位：请在「往来单位」中维护 partner_type 为「供应商/客户兼供应商」的单位后重试",
        )
    if row.asset_id and row.revision:
        _check_asset_revision(db, row.asset_id, row.revision)
        _assert_asset_not_void(db, row.asset_id, row.revision)

    from app.modules.procurement.models import PurchaseContract, PurchaseRequest, PurchaseRequestItem

    tag = f"[OS:{row.order_no}]"
    # 若已有 draft 采购申请草稿则直接复用，避免重复点按钮生成一堆草稿
    req = None
    if row.request_id:
        cand = db.get(PurchaseRequest, row.request_id)
        if cand is not None and not cand.deleted and cand.status == "draft":
            req = cand
    if req is None:
        req = PurchaseRequest(
            request_no=None,  # 采购申请 draft 不发号，提交审批时才发号
            title=f"外协采购申请-{row.order_no}"[:255],
            task_id=None,
            task_no="",
            task_name="",
            budget_amount=row.price,
            expect_date=row.promised_date,
            reason=f"{tag} 外协内容：{row.content or ''}；零件 {row.part_no or '-'} 版本 {row.revision or '-'}",
            remark=f"{tag} 由外协单 {row.order_no} 预填生成，请采购员补全采购方式等信息后提交审批",
            status="draft",
            demand_source="outsourcing",
            project_id=row.project_id,
            supplier_id=sup.id,
            create_by=user.id,
            update_by=user.id,
        )
        req.items.append(
            PurchaseRequestItem(
                item_name=(row.part_no or row.content or "外协加工")[:255],
                spec=(row.revision or "")[:255],
                unit="",
                quantity=row.qty if row.qty is not None else 1,
                estimate_price=None,
                remark=f"外协单号 {row.order_no}",
                create_by=user.id,
                update_by=user.id,
            )
        )
        db.add(req)
        db.flush()
        row.request_id = req.id
        row.request_no = req.request_no or ""
        row.supplier_id = sup.id
        if not row.supplier:
            row.supplier = sup.customer_no

    contract = None
    if with_contract:
        contract = PurchaseContract(
            contract_no=None,
            name=f"外协采购合同-{row.order_no}"[:255],
            request_id=req.id,
            request_no=req.request_no or "",
            supplier_id=sup.id,
            supplier_name=sup.name,
            amount=row.price,
            remark=f"{tag} 由外协单预填生成草稿，须走采购合同审批（B-02）",
            status="draft",
            create_by=user.id,
            update_by=user.id,
        )
        db.add(contract)
        db.flush()
        row.contract_id = contract.id
        row.contract_no = contract.contract_no or ""

    # 节点联动：选商/下单节点进入进行中（不代替采购审批本身完成）
    nodes = {n.node_code: n for n in ensure_standard_nodes(db, row)}
    if nodes.get("supplier_select") and nodes["supplier_select"].status == "pending":
        nodes["supplier_select"].status = "doing"
    if nodes.get("order_place") and nodes["order_place"].status == "pending":
        nodes["order_place"].status = "doing"
    db.flush()

    # 通知采购角色人员补全并走正常审批
    from app.modules.modelcenter.recipients import notify_by_role

    notify_by_role(
        db,
        "mc_procurement",
        f"外协采购申请草稿待补全：{row.order_no}",
        (
            f"外协单 {row.order_no}（零件 {row.part_no or '-'}）已生成采购申请草稿 #{req.id}，"
            "请补全后提交采购审批（系统不自动提交/审批）。"
        ),
        biz_type="pur_request",
        biz_id=req.id,
        link="/procurement/requests",
        exclude_user_id=user.id,
        create_by=user.id,
    )
    db.flush()
    return {
        "requestId": req.id,
        "requestNo": req.request_no or "",
        "requestStatus": req.status,
        "contractId": contract.id if contract else row.contract_id,
        "contractNo": (contract.contract_no if contract else row.contract_no) or "",
        "contractStatus": contract.status if contract else "",
        "supplierId": sup.id,
        "supplierName": sup.name,
    }


def list_purchase_chain(db: Session, row: Outsourcing) -> dict[str, Any]:
    from app.modules.procurement.models import PurchaseContract, PurchaseRequest

    tag = f"[OS:{row.order_no}]"
    reqs = list(
        db.scalars(
            select(PurchaseRequest)
            .where(
                PurchaseRequest.deleted == 0,
                or_(PurchaseRequest.id == row.request_id, PurchaseRequest.remark.like(f"%{tag}%")),
            )
            .order_by(PurchaseRequest.id.desc())
            .limit(50)
        ).all()
    )
    req_ids = [r.id for r in reqs]
    cons = list(
        db.scalars(
            select(PurchaseContract)
            .where(
                PurchaseContract.deleted == 0,
                or_(
                    PurchaseContract.id == row.contract_id,
                    PurchaseContract.request_id.in_(req_ids) if req_ids else False,
                    PurchaseContract.remark.like(f"%{tag}%"),
                ),
            )
            .order_by(PurchaseContract.id.desc())
            .limit(50)
        ).all()
    )
    return {
        "requests": [
            {
                "id": r.id,
                "requestNo": r.request_no or "",
                "title": r.title or "",
                "status": r.status,
                "budgetAmount": float(r.budget_amount) if r.budget_amount is not None else None,
                "flowInstanceId": r.flow_instance_id,
            }
            for r in reqs
        ],
        "contracts": [
            {
                "id": c.id,
                "contractNo": c.contract_no or "",
                "name": c.name or "",
                "status": c.status,
                "amount": float(c.amount) if c.amount is not None else None,
                "flowInstanceId": c.flow_instance_id,
            }
            for c in cons
        ],
    }


# ---------------- 归档与删除守卫 ----------------


def archive_outsourcing(db: Session, row: Outsourcing, user: User, remark: str = "") -> Outsourcing:
    if row.archived_at is not None:
        raise BizException(R.MES_INVALID_STATE, "外协单已归档，无需重复归档")
    if row.status != "accepted":
        raise BizException(R.MES_INVALID_STATE, "只有「已验收(accepted)」状态的外协单才能归档")
    row.archived_at = datetime.now()
    if remark:
        row.remark = f"{row.remark or ''} {remark}".strip()[:500]
    row.update_by = user.id
    ops_svc_close_open(row, db)
    db.flush()
    return row


def ops_svc_close_open(row: Outsourcing, db: Session) -> None:
    from app.modules.opsitem import service as ops_svc

    ops_svc.close_items(db, "outsourcing_overdue", f"os_overdue:{row.id}", resolution="外协已归档关闭")


def guard_outsourcing_delete(db: Session, row: Outsourcing) -> None:
    if row.archived_at is not None:
        raise BizException(R.MES_GUARD_BLOCKED, "已归档的外协单属于追溯证据，不可删除")


# ---------------- 出参与富化 ----------------


def enrich_outsourcing(db: Session, items: list[dict]) -> None:
    """列表 / 详情 / 导出统一富化：真实 IQC 结论、供应商名称、项目名与归档标记。"""
    if not items:
        return
    from app.modules.crm.models import Customer
    from app.modules.quality.models import Inspection

    order_nos = [str(it.get("orderNo") or "") for it in items if it.get("orderNo")]
    iq_ids = [int(it["iqcInspectionId"]) for it in items if it.get("iqcInspectionId")]
    sup_ids = [int(it["supplierId"]) for it in items if it.get("supplierId")]
    sup_codes = [str(it.get("supplier") or "") for it in items if it.get("supplier")]

    ins_by_id: dict[int, Any] = {}
    if iq_ids:
        for ins in db.scalars(select(Inspection).where(Inspection.id.in_(iq_ids))).all():
            ins_by_id[int(ins.id)] = ins
    ins_by_no: dict[str, Any] = {}
    if order_nos:
        for ins in db.scalars(
            select(Inspection)
            .where(
                Inspection.deleted == 0,
                Inspection.source_type == "outsourcing",
                Inspection.source_no.in_(order_nos),
            )
            .order_by(Inspection.id.desc())
        ).all():
            if ins.source_no not in ins_by_no:
                ins_by_no[ins.source_no] = ins

    sup_by_id: dict[int, Any] = {}
    if sup_ids:
        for c in db.scalars(select(Customer).where(Customer.id.in_(sup_ids))).all():
            sup_by_id[int(c.id)] = c
    sup_by_code: dict[str, Any] = {}
    if sup_codes:
        for c in db.scalars(select(Customer).where(Customer.deleted == 0, Customer.customer_no.in_(sup_codes))).all():
            sup_by_code[c.customer_no] = c

    for it in items:
        ono = str(it.get("orderNo") or "")
        ins = ins_by_id.get(int(it["iqcInspectionId"])) if it.get("iqcInspectionId") else None
        if ins is None:
            ins = ins_by_no.get(ono)
        if ins is not None and not it.get("iqcInspectionId"):
            it["iqcInspectionId"] = ins.id
        it["iqcInspectionNo"] = (ins.inspection_no or "") if ins else ""
        it["iqcRealResult"] = (ins.result or "") if ins else ""
        it["iqcRealStatus"] = (ins.status or "") if ins else ""
        it["iqcNcHandling"] = (ins.nc_handling or "") if ins else ""
        sup = sup_by_id.get(int(it["supplierId"])) if it.get("supplierId") else None
        if sup is None:
            sup = sup_by_code.get(str(it.get("supplier") or ""))
        it["supplierName"] = sup.name if sup else ""


# ---------------- 全流程追溯（四元组 + 关联单据树） ----------------


def trace_out(db: Session, row: Outsourcing) -> dict:
    from app.modules.digitalasset.models import AssetFile
    from app.modules.project.models import Project, ProjectCostLedger
    from app.modules.quality.models import Capa, Inspection, Nonconformity

    proj = None
    if row.project_id:
        proj = db.get(Project, row.project_id)
    if proj is None and row.project_no:
        proj = db.scalar(select(Project).where(Project.project_no == row.project_no, Project.deleted == 0).limit(1))
    sup = resolve_supplier(db, row)

    digital_versions: list[dict] = []
    if row.asset_id:
        digital_versions = [
            {
                "id": a.id,
                "assetId": a.asset_id,
                "revisionNo": a.revision_no,
                "status": a.status,
                "fileName": a.file_name or "",
                "isCurrentSelection": a.revision_no == (row.revision or ""),
            }
            for a in db.scalars(
                select(AssetFile)
                .where(AssetFile.asset_id == row.asset_id, AssetFile.deleted == 0)
                .order_by(AssetFile.id.desc())
                .limit(50)
            ).all()
        ]

    chain = list_purchase_chain(db, row)
    inspections = [
        {
            "id": i.id,
            "inspectionNo": i.inspection_no,
            "status": i.status,
            "result": i.result or "",
            "ncHandling": i.nc_handling or "",
            "inspectDate": _dt(i.inspect_date),
        }
        for i in db.scalars(
            select(Inspection)
            .where(
                Inspection.deleted == 0,
                or_(
                    and_(Inspection.source_type == "outsourcing", Inspection.source_no == row.order_no),
                    Inspection.id == row.iqc_inspection_id if row.iqc_inspection_id else False,
                ),
            )
            .order_by(Inspection.id.desc())
            .limit(50)
        ).all()
    ]
    ncrs = [
        {
            "id": n.id,
            "ncrNo": n.ncr_no,
            "status": n.status,
            "severity": n.severity or "",
            "disposition": n.disposition or "",
        }
        for n in db.scalars(
            select(Nonconformity)
            .where(Nonconformity.deleted == 0, Nonconformity.source_no == row.order_no)
            .order_by(Nonconformity.id.desc())
            .limit(50)
        ).all()
    ]
    ncr_nos = [n["ncrNo"] for n in ncrs]
    capas = (
        [
            {"id": c.id, "capaNo": c.capa_no, "ncrNo": c.ncr_no or "", "status": c.status}
            for c in db.scalars(
                select(Capa)
                .where(
                    Capa.deleted == 0,
                    or_(Capa.ncr_no.in_(ncr_nos) if ncr_nos else False, Capa.project_no == row.project_no),
                )
                .order_by(Capa.id.desc())
                .limit(50)
            ).all()
        ]
        if ncr_nos
        else []
    )
    costs = [
        {
            "id": c.id,
            "costType": c.cost_type or "",
            "amount": float(c.amount) if c.amount is not None else None,
            "note": c.note or "",
        }
        for c in db.scalars(
            select(ProjectCostLedger)
            .where(
                ProjectCostLedger.deleted == 0,
                ProjectCostLedger.source_type == "outsourcing",
                ProjectCostLedger.source_no == row.order_no,
            )
            .order_by(ProjectCostLedger.id.desc())
            .limit(50)
        ).all()
    ]
    changes = [
        {"id": c.id, "changeNo": c.change_no, "status": c.status, "title": (c.change_content or "")[:80]}
        for c in db.scalars(
            select(ChangeRequest)
            .where(
                ChangeRequest.deleted == 0,
                or_(
                    ChangeRequest.id == row.change_request_id if row.change_request_id else False,
                    ChangeRequest.project_no == row.project_no if row.project_no else False,
                ),
            )
            .order_by(ChangeRequest.id.desc())
            .limit(50)
        ).all()
    ]
    return {
        "quadruple": {
            "orderNo": row.order_no,
            "projectNo": row.project_no or "",
            "partNo": row.part_no or "",
            "revision": row.revision or "",
        },
        "project": {"id": proj.id, "projectNo": proj.project_no, "name": proj.name, "status": proj.status}
        if proj
        else None,
        "supplier": (
            {"id": sup.id, "customerNo": sup.customer_no, "name": sup.name, "admitStatus": sup.admit_status or ""}
            if sup
            else None
        ),
        "archivedAt": _dt(row.archived_at),
        "reviewPassed": row.review_passed or 0,
        "digitalVersions": digital_versions,
        "purchaseChain": chain,
        "handovers": list_handovers(db, row.id),
        "nodes": list_nodes(db, row.id),
        "inspections": inspections,
        "ncrs": ncrs,
        "capas": capas,
        "costs": costs,
        "changeRequests": changes,
    }


# ---------------- 事件联动与逾期扫描 ----------------


def notify_by_os_role(
    db: Session, role_code: str, title: str, content: str, row: Outsourcing, exclude_user_id: int | None = None
) -> None:
    from app.modules.modelcenter.recipients import notify_by_role

    notify_by_role(
        db,
        role_code,
        title,
        content,
        biz_type="mes_outsourcing",
        biz_id=row.id,
        link=_LINK_OS,
        exclude_user_id=exclude_user_id,
    )


def ops_notify(
    db: Session,
    item_type: str,
    dedupe_key: str,
    *,
    title: str,
    content: str,
    row: Outsourcing,
    priority: str = "normal",
) -> None:
    from app.modules.opsitem import service as ops_svc

    ops_svc.ensure_item(
        db,
        item_type=item_type,
        dedupe_key=dedupe_key,
        title=title[:255],
        content=content[:1000],
        biz_type="mes_outsourcing",
        biz_id=row.id,
        biz_no=row.order_no or "",
        priority=priority,
        link=_LINK_OS,
    )


def sync_nodes_on_main_status(db: Session, row: Outsourcing, to_status: str) -> None:
    """主状态变化时同步节点过程（不反向强制推主状态）。"""
    nodes = {n.node_code: n for n in ensure_standard_nodes(db, row)}
    now = datetime.now()
    today = date.today()

    def mark_done(code: str) -> None:
        n = nodes.get(code)
        if n is not None and n.status in ("pending", "doing"):
            n.status = "done"
            n.actual_date = today
            n.confirmed_at = now

    if to_status == "processing":
        mark_done("demand")
        mark_done("tech_review")
        mark_done("supplier_select")
        mark_done("order_place")
        n = nodes.get("machining")
        if n is not None and n.status == "pending":
            n.status = "doing"
    elif to_status == "returned":
        mark_done("machining")
        n_fp = nodes.get("first_piece")
        if n_fp is not None and n_fp.status == "pending":
            # 未单设首件的外协不强制首件节点，留原状由人工确认/跳过
            pass
        mark_done("ship_return")
        n_iqc = nodes.get("iqc")
        if n_iqc is not None and n_iqc.status == "pending":
            n_iqc.status = "doing"
        # 回填真实关联检验单 ID
        from app.modules.quality.models import Inspection

        ins = db.scalar(
            select(Inspection)
            .where(
                Inspection.deleted == 0, Inspection.source_type == "outsourcing", Inspection.source_no == row.order_no
            )
            .order_by(Inspection.id.desc())
            .limit(1)
        )
        if ins is not None:
            row.iqc_inspection_id = ins.id
    elif to_status == "accepted":
        mark_done("iqc")
        mark_done("warehousing")
        mark_done("settle")
        row.iqc_result = row.iqc_result or "pass"
        from app.modules.opsitem import service as ops_svc

        ops_svc.close_items(db, "outsourcing_overdue", f"os_overdue:{row.id}", resolution="外协已回厂验收完成")


def _on_outsourcing_status_event(event: DocumentStatusChanged) -> None:
    if event.biz_type != "mes_outsourcing" or event.db is None:
        return
    row = event.db.get(Outsourcing, int(event.biz_id))
    if row is not None and not row.deleted:
        sync_nodes_on_main_status(event.db, row, event.to_status)


def supplier_admit_start_guard(db: Session, row: Outsourcing) -> str | None:
    """投产边守卫（B-20 分层）：开关默认关闭；开启时校验合格供应商名录与技术评审标记。"""
    from app.modules.settings import service as settings_svc

    if not settings_svc.flag(db, "supplier.admit_gate_enabled", False):
        return None
    sup = resolve_supplier(db, row)
    if sup is None:
        return "已开启供应商准入硬控：请选择往来单位中的有效供应商后再投产"
    coop = sup.cooperation_status or "active"
    if (sup.admit_status or "") != "qualified" or coop != "active":
        return f"供应商「{sup.name}」非合格启用状态（准入={sup.admit_status or '空'}，合作={coop}），不允许投产"
    if settings_svc.flag(db, "outsourcing.review_gate_enabled", False) and not row.review_passed:
        return "已开启外协技术评审硬门禁：请先完成「技术评审与图纸下发」节点确认再投产"
    return None


def scan_overdue_outsourcing(db: Session) -> dict[str, int]:
    """每日扫描承诺交期已逾期但未回厂/验收的外协单（B-16：提醒 + 升级通知，绝不改项目计划）。"""
    from app.modules.settings import service as settings_svc

    today = date.today()
    warn_days = int(settings_svc.get_value(db, "outsourcing.overdue_escalate_days") or 3)
    rows = list(
        db.scalars(
            select(Outsourcing).where(
                Outsourcing.deleted == 0,
                Outsourcing.status.in_(("ordered", "processing")),
                Outsourcing.promised_date.is_not(None),
                Outsourcing.promised_date < today,
                Outsourcing.archived_at.is_(None),
            )
        ).all()
    )
    created = 0
    escalated = 0
    for row in rows:
        overdue_days = (today - row.promised_date).days if row.promised_date else 0
        _, is_new = ops_item_overdue(db, row, overdue_days)
        if is_new:
            created += 1
        if overdue_days >= warn_days:
            notify_by_os_role(
                db,
                "mc_director",
                f"外协严重逾期升级提醒（{overdue_days} 天）：{row.order_no}",
                f"外协单 {row.order_no} 零件 {row.part_no or '-'} 承诺交期 {_d(row.promised_date)} "
                f"已逾期 {overdue_days} 天仍未回厂。"
                "请介入协调（按 B-16 不自动修改项目计划，需调整计划请走计划变更审批）。",
                row,
            )
            escalated += 1
        # 首次逾期提醒采购角色
        notify_by_os_role(
            db,
            "mc_procurement",
            f"外协逾期提醒：{row.order_no}（逾期 {overdue_days} 天）",
            f"承诺交期 {_d(row.promised_date)}，请催办供应商并核实预计回厂时间。",
            row,
        )
    return {"overdue": len(rows), "created": created, "escalated": escalated}


def ops_item_overdue(db: Session, row: Outsourcing, overdue_days: int):
    from app.modules.opsitem import service as ops_svc

    return ops_svc.ensure_item(
        db,
        item_type="outsourcing_overdue",
        dedupe_key=f"os_overdue:{row.id}",
        title=f"外协逾期（{overdue_days} 天）：{row.order_no} {row.part_no or ''}",
        content=(
            f"承诺交期 {_d(row.promised_date)}，当前主状态 {row.status}，未回厂/未验收；"
            "请催办并反馈预计交期（不自动改项目计划）。"
        ),
        biz_type="mes_outsourcing",
        biz_id=row.id,
        biz_no=row.order_no or "",
        priority="high" if overdue_days >= 3 else "normal",
        link=_LINK_OS,
    )


_subscribed = False


def register_outsourcing_flow_handlers() -> None:
    """装配主状态 → 子节点联动订阅（幂等，由 approval/wiring.py::install() 调用）。"""
    global _subscribed
    if _subscribed:
        return
    subscribe(
        DocumentStatusChanged, _on_outsourcing_status_event, key="", critical=True, name="mes_outsourcing_node_sync"
    )
    _subscribed = True
