"""CRM 客户路由 /api/v1/crm。"""

import logging
from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common import attachments as att
from app.common import recycle
from app.common.audit import record as audit
from app.common.data_scope import scope_extra_where
from app.common.filters import apply_list_filters
from app.common.pagination import PAGE_MAX, PageParams
from app.core import response as R
from app.core.db import get_db
from app.core.deps import get_current_user, require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.core.upload import max_upload_bytes, read_upload_limited
from app.modules.auth.models import User
from app.modules.contract.models import Contract
from app.modules.crm import schemas as S
from app.modules.crm.models import Customer, PartnerContact
from app.modules.crm.supplier_service import lifecycle_of as supplier_lifecycle_of  # noqa: E402
from app.modules.finance.models import Payment, Settlement
from app.modules.procurement.models import PurchaseContract, PurchaseRequest
from app.modules.task.models import Task
from app.services.excel import export_xlsx_styled, import_rows, now_filename, template_xlsx
from app.services.numbering import next_no

logger = logging.getLogger("bizsys.crm")

# 批量导入分批提交阈值：每 200 条 commit 一次，释放 sys_number_seq 行锁
IMPORT_BATCH = 200


def _first_validation_error(exc: ValidationError) -> str:
    """取第一条 pydantic 校验错误的可读文案（不暴露内部类名）。"""
    try:
        errs = exc.errors()
        if errs:
            first = errs[0]
            loc = ".".join(str(x) for x in first.get("loc", ()))
            return f"{loc}: {first.get('msg', '取值不合法')}"
    except Exception:  # noqa: BLE001
        pass
    return "取值不合法"


def _db_error_brief(exc: IntegrityError) -> str:
    """把 DB 唯一键/外键冲突压成一句可读文案（不泄露表结构细节）。"""
    raw = str(getattr(exc, "orig", None) or exc)
    low = raw.lower()
    if "duplicate entry" in low:
        return "唯一键重复（该编号/名称已存在）"
    if "foreign key" in low:
        return "关联数据不存在"
    return "数据不满足约束"

router = APIRouter(prefix="/crm", tags=["crm"], route_class=EnvelopeRoute)

EXPORT_COLS = [
    {"key": "customerNo", "label": "客户编号", "width": 14},
    {"key": "name", "label": "客户名称", "width": 32},
    {"key": "partnerType", "label": "单位类型", "width": 12},
    {"key": "code", "label": "客户代码", "width": 14},
    {"key": "customerType", "label": "客户类型", "width": 12},
    {"key": "taxNo", "label": "纳税识别号", "width": 22},
    {"key": "grade", "label": "客户等级", "width": 10},
    {"key": "status", "label": "状态", "width": 10},
    {"key": "country", "label": "国家", "width": 10},
    {"key": "province", "label": "省份", "width": 10},
    {"key": "city", "label": "城市", "width": 10},
    {"key": "address", "label": "注册地址", "width": 30},
    {"key": "bankName", "label": "开户行", "width": 20},
    {"key": "bankAccount", "label": "银行账号", "width": 22},
    {"key": "payOrg", "label": "付款单位", "width": 24},
    {"key": "remark", "label": "备注", "width": 24},
    {"key": "createTime", "label": "创建时间", "width": 19},
]

STATUS_CN = {"enabled": "启用", "disabled": "停用"}
PARTNER_TYPE_CN = {"customer": "客户", "supplier": "供应商", "both": "客户+供应商"}


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return v or ""


def _out(c: Customer) -> dict:
    return {
        "id": c.id,
        "version": c.version,
        "customerNo": c.customer_no,
        "name": c.name,
        "partnerType": c.partner_type,
        "code": c.code,
        "customerType": c.customer_type,
        "taxNo": c.tax_no,
        "taxLegacy": bool(c.tax_legacy),
        "grade": c.grade,
        "status": c.status,
        "country": c.country,
        "province": c.province,
        "city": c.city,
        "address": c.address,
        "bankName": c.bank_name,
        "bankAccount": c.bank_account,
        "payOrg": c.pay_org,
        "contactPerson": c.contact_person or "",
        "contactPhone": c.contact_phone or "",
        "licenseFileId": c.license_file_id,
        "supplyCategory": c.supply_category,
        "supplyCategories": [item for item in c.supply_category.split(",") if item],
        "supplierRating": c.supplier_rating,
        "admitStatus": c.admit_status or "",
        "cooperationStatus": c.cooperation_status or "",
        "admitStage": c.admit_stage or "",
        "riskLevel": c.risk_level or "",
        "lifecycleState": supplier_lifecycle_of(c),
        "remark": c.remark or "",
        "createTime": _t(c.create_time),
        "updateTime": _t(c.update_time),
    }


def _check_tax_no(db: Session, tax_no: str, exclude_id: int | None = None) -> None:
    if not tax_no:
        return
    stmt = select(Customer.id).where(Customer.tax_no == tax_no, Customer.deleted == 0)
    if exclude_id:
        stmt = stmt.where(Customer.id != exclude_id)
    if db.scalar(stmt):
        raise BizException(R.CRM_TAX_NO_DUPLICATE)


def _apply(c: Customer, body: S.CustomerIn) -> None:
    c.name = body.name
    c.partner_type = body.partner_type
    c.code = body.code
    c.customer_type = body.customer_type
    c.tax_no = body.tax_no
    c.tax_legacy = body.tax_legacy
    c.grade = body.grade
    c.status = body.status
    c.country = body.country
    c.province = body.province
    c.city = body.city
    c.address = body.address
    c.bank_name = body.bank_name
    c.bank_account = body.bank_account
    c.pay_org = body.pay_org
    c.contact_person = body.contact_person
    c.contact_phone = body.contact_phone
    c.license_file_id = body.license_file_id
    c.supply_category = (
        ",".join(body.supply_categories)
        if body.supply_categories is not None
        else body.supply_category
    )
    c.supplier_rating = body.supplier_rating
    c.remark = body.remark


def _filtered(db: Session, request: Request, page: PageParams):
    stmt = select(Customer)
    return apply_list_filters(
        stmt,
        Customer,
        request.query_params,
        db,
        page,
        search_cols=["name", "customer_no", "tax_no", "code"],
        filter_cols={"status", "customer_type", "grade", "partner_type", "admit_status", "cooperation_status"},
        range_cols={"create_time"},
        sort_cols={
            "update_time", "create_time", "id", "customer_no", "name",
            "customer_type", "grade", "status", "partner_type",
        },
    )


@router.get("/customers")
def list_customers(
    request: Request,
    page: int = Query(1, ge=1, le=PAGE_MAX),
    size: int = Query(20, ge=1, le=200),
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    stmt, total = _filtered(db, request, PageParams(page=page, size=size))
    rows = db.scalars(stmt).all()
    return {"items": [_out(c) for c in rows], "total": total, "page": page, "size": size}


@router.get("/customers/counts")
def customer_counts(
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    """状态页签计数（全部/enabled/disabled）。"""
    rows = db.execute(
        select(Customer.status, func.count())
        .where(Customer.deleted == 0, *scope_extra_where(Customer, db))
        .group_by(Customer.status)
    ).all()
    data = {"enabled": 0, "disabled": 0}
    data.update({s: n for s, n in rows if s in data})
    data["all"] = sum(data.values())
    return data


@router.get("/customers/options")
def customer_options(
    q: str = Query("", max_length=64),
    partner_type: str = Query("", pattern="^(|customer|supplier|both)$"),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """远程模糊选择器专用（合同/任务/采购复用）。

    partner_type：supplier → 仅供应商（含 both）；customer → 仅客户（含 both）；缺省不过滤。
    """
    stmt = select(Customer).where(Customer.deleted == 0, Customer.status == "enabled")
    if partner_type == "supplier":
        stmt = stmt.where(Customer.partner_type.in_(["supplier", "both"]))
    elif partner_type == "customer":
        stmt = stmt.where(Customer.partner_type.in_(["customer", "both"]))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Customer.name.like(like), Customer.customer_no.like(like)))
    rows = db.scalars(stmt.order_by(Customer.update_time.desc()).limit(limit)).all()
    return [
        {
            "id": c.id,
            "label": c.name,
            "sub": c.customer_no,
            "partnerType": c.partner_type,
            "payOrg": c.pay_org,
            "taxNo": c.tax_no,
            "contactPerson": c.contact_person or "",
            "contactPhone": c.contact_phone or "",
        }
        for c in rows
    ]


@router.post("/customers", status_code=201)
def create_customer(
    body: S.CustomerIn,
    current: User = Depends(require_perm("crm:customer:create")),
    db: Session = Depends(get_db),
):
    _check_tax_no(db, body.tax_no)
    c = Customer(customer_no=next_no(db, "customer"), create_by=current.id)
    _apply(c, body)
    db.add(c)
    db.flush()
    audit(db, user_id=current.id, module="crm", action="customer_create", biz_type="customer", biz_id=c.id)
    db.commit()
    return _out(c)


@router.put("/customers/{cid}")
def update_customer(
    cid: int,
    body: S.CustomerIn,
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    c = db.get(Customer, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if body.version is not None and int(body.version) != int(c.version or 0):
        raise BizException(R.GENERIC_OPTIMISTIC_LOCK, http_status=409)
    _check_tax_no(db, body.tax_no, exclude_id=cid)
    _apply(c, body)
    c.version = (c.version or 0) + 1
    c.update_by = current.id
    c.update_time = datetime.now()
    audit(db, user_id=current.id, module="crm", action="customer_update", biz_type="customer", biz_id=cid)
    db.commit()
    return _out(c)


@router.delete("/customers/{cid}")
def delete_customer(
    cid: int,
    current: User = Depends(require_perm("crm:customer:delete")),
    db: Session = Depends(get_db),
):
    c = db.get(Customer, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    used = db.scalar(
        select(Contract.id).where(Contract.customer_id == cid, Contract.deleted == 0).limit(1)
    )
    if used:
        raise BizException(R.GENERIC_PARAM, "该客户已关联合同，不能删除")
    recycle.soft_delete(db, Customer, c, user=current, module="crm", resource="Customer")
    c.update_time = datetime.now()
    audit(db, user_id=current.id, module="crm", action="customer_delete", biz_type="customer", biz_id=cid)
    db.commit()
    return None


@router.post("/customers/export")
def export_customers(
    request: Request,
    current: User = Depends(require_perm("crm:customer:list:export")),
    db: Session = Depends(get_db),
):
    stmt, _ = _filtered(db, request, SimpleNamespace(page=1, size=100_000))
    rows = []
    for c in db.scalars(stmt).all():
        item = _out(c)
        item["status"] = STATUS_CN.get(c.status, c.status)
        item["partnerType"] = PARTNER_TYPE_CN.get(c.partner_type, c.partner_type)
        rows.append(item)
    payload = export_xlsx_styled(rows, EXPORT_COLS, "customers")
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="customer_export",
        detail={"count": len(rows)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return Response(
        payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('customers')}"},
    )


@router.get("/customers/template")
def customer_template(
    current: User = Depends(require_perm("crm:customer:import")),
    db: Session = Depends(get_db),
):
    cols = [
        {"key": c["key"], "label": c["label"], "width": c["width"]}
        for c in EXPORT_COLS
        if c["key"] != "createTime"
    ]
    return Response(
        template_xlsx(cols, "customer_template"),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{now_filename('customer_template')}"},
    )


@router.post("/customers/import")
def import_customers(
    request: Request,
    file: UploadFile,
    current: User = Depends(require_perm("crm:customer:import")),
    db: Session = Depends(get_db),
):
    """批量导入客户。

    P1-29 三处加固：

    1. **分批 commit**（每 ``IMPORT_BATCH`` 条）—— 旧实现整批只在末尾 commit 一次，
       而每行都调 `next_no()`（持 `sys_number_seq` 行锁）→ 行锁一直持有到导入结束，
       阻塞所有并发建客户/取号。分批提交把锁持有时间从「整批」压到「200 条」。
    2. **每行包 SAVEPOINT** —— 一行脏数据（唯一键冲突 / 字段超长）不得毒化整批事务。
    3. **捕获三类异常** —— 旧实现只 `except BizException`，捕不到 pydantic
       `ValidationError`（:347 构造 CustomerIn）与 `IntegrityError`（:366 flush），
       一行脏数据就让整批 500 全量回滚。现在按行报错、其余行照常入库。
    """
    # 0.58.0：格式/大小走全站上传设置中心（crm_import 模块，域内天花板 xlsx）
    from app.common import upload_policy

    _imp_p = upload_policy.resolve(db, "crm_import")
    _ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if _ext not in _imp_p.allowed_ext:
        raise BizException(R.GENERIC_PARAM, f"仅支持 {'/'.join('.' + e for e in sorted(_imp_p.allowed_ext))} 文件")
    data = read_upload_limited(file, max_upload_bytes(_imp_p.max_mb))
    cols = [{"key": c["key"], "label": c["label"]} for c in EXPORT_COLS if c["key"] != "createTime"]

    def require_name(v, row):
        return None if str(v or "").strip() else "客户名称必填"

    ok_rows, errors = import_rows(data, cols, validators={"name": require_name})
    created, skipped = 0, []
    pending_in_batch = 0
    for idx, row in enumerate(ok_rows, start=2):
        tax_no = str(row.get("taxNo") or "").strip()
        partner_raw = str(row.get("partnerType") or "").strip()
        partner_type = {v: k for k, v in PARTNER_TYPE_CN.items()}.get(partner_raw, partner_raw) or "customer"
        if partner_type not in PARTNER_TYPE_CN:
            partner_type = "customer"
        try:
            # SAVEPOINT：单行失败只回滚本行，外层事务保持可用
            with db.begin_nested():
                _check_tax_no(db, tax_no)
                c = Customer(customer_no=next_no(db, "customer"), create_by=current.id)
                _apply(
                    c,
                    S.CustomerIn(
                        name=str(row.get("name") or "").strip(),
                        partner_type=partner_type,
                        code=str(row.get("code") or "").strip(),
                        customer_type=str(row.get("customerType") or "").strip(),
                        tax_no=tax_no,
                        grade=str(row.get("grade") or "").strip(),
                        status="enabled",
                        country=str(row.get("country") or "").strip(),
                        province=str(row.get("province") or "").strip(),
                        city=str(row.get("city") or "").strip(),
                        address=str(row.get("address") or "").strip(),
                        bank_name=str(row.get("bankName") or "").strip(),
                        bank_account=str(row.get("bankAccount") or "").strip(),
                        pay_org=str(row.get("payOrg") or "").strip(),
                        remark=str(row.get("remark") or "").strip(),
                    ),
                )
                db.add(c)
                db.flush()
            created += 1
            pending_in_batch += 1
            if pending_in_batch >= IMPORT_BATCH:
                # 分批提交：释放 sys_number_seq 行锁，避免阻塞并发建客户
                db.commit()
                pending_in_batch = 0
        except BizException as e:
            field = "纳税识别号" if e.code == R.CRM_TAX_NO_DUPLICATE else ""
            errors.append({"row": idx, "field": field, "message": e.message})
        except ValidationError as e:
            errors.append({"row": idx, "field": "", "message": f"字段校验失败：{_first_validation_error(e)}"})
        except IntegrityError as e:
            errors.append({"row": idx, "field": "", "message": f"数据冲突（唯一键或外键）：{_db_error_brief(e)}"})
        except Exception as e:  # noqa: BLE001 单行未知错误也不拖垮整批
            logger.warning("customer import row %s failed: %s", idx, e)
            errors.append({"row": idx, "field": "", "message": "该行导入失败（数据格式异常）"})
    audit(
        db,
        user_id=current.id,
        module="crm",
        action="customer_import",
        detail={"created": created, "errors": len(errors)},
        trace_id=getattr(request.state, "trace_id", ""),
    )
    db.commit()
    return {"created": created, "errors": errors, "skipped": skipped}


# 注意：必须放在 /customers/options、/customers/template 等静态 GET 路由之后，避免 {cid} 抢占匹配
@router.get("/customers/{cid}")
def get_customer(
    cid: int,
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    """客户详情 + 汇总（合同/任务/结算/到账）。"""
    c = db.get(Customer, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    from app.common.data_scope import assert_row_in_scope

    assert_row_in_scope(db, user, c)
    data = _out(c)
    contract_count, contract_total = db.execute(
        select(func.count(), func.coalesce(func.sum(Contract.amount), 0)).where(
            Contract.customer_id == cid, Contract.deleted == 0
        )
    ).one()
    task_count = db.scalar(select(func.count()).where(Task.customer_id == cid, Task.deleted == 0)) or 0
    settled_total = db.scalar(
        select(func.coalesce(func.sum(Settlement.amount), 0)).where(
            Settlement.customer_id == cid, Settlement.deleted == 0
        )
    )
    paid_total = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0))
        .join(Settlement, Settlement.id == Payment.settlement_id)
        .where(
            Settlement.customer_id == cid,
            Settlement.deleted == 0,
            Payment.deleted == 0,
            Payment.status == "confirmed",
        )
    )
    data["summary"] = {
        "contractCount": contract_count,
        "contractTotal": float(contract_total or 0),
        "taskCount": task_count,
        "settledTotal": float(settled_total or 0),
        "paidTotal": float(paid_total or 0),
    }
    # 供应商侧指标（purchaseContractCount/purchaseTotal）；客户类型下为 0
    pur_count, pur_total = db.execute(
        select(func.count(), func.coalesce(func.sum(PurchaseContract.amount), 0)).where(
            PurchaseContract.supplier_id == cid, PurchaseContract.deleted == 0
        )
    ).one()
    data["summary"]["purchaseContractCount"] = pur_count
    data["summary"]["purchaseTotal"] = float(pur_total or 0)
    return data


# ---------------- 联系人 ----------------


def _contact_out(c: PartnerContact) -> dict:
    return {
        "id": c.id,
        "customerId": c.customer_id,
        "name": c.name,
        "position": c.position,
        "phone": c.phone,
        "email": c.email,
        "isPrimary": bool(c.is_primary),
        "remark": c.remark,
        "createTime": _t(c.create_time),
        "updateTime": _t(c.update_time),
    }


def _load_customer(db: Session, cid: int) -> Customer:
    c = db.get(Customer, cid)
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    return c


def _clear_primary(db: Session, customer_id: int, keep_id: int | None = None) -> None:
    stmt = (
        update(PartnerContact)
        .where(PartnerContact.customer_id == customer_id, PartnerContact.deleted == 0, PartnerContact.is_primary == 1)
        .values(is_primary=0)
    )
    if keep_id:
        stmt = stmt.where(PartnerContact.id != keep_id)
    db.execute(stmt)


@router.get("/customers/{cid}/contacts")
def list_contacts(
    cid: int,
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    _load_customer(db, cid)
    rows = db.scalars(
        select(PartnerContact)
        .where(PartnerContact.customer_id == cid, PartnerContact.deleted == 0)
        .order_by(PartnerContact.is_primary.desc(), PartnerContact.id.asc())
    ).all()
    return {"items": [_contact_out(c) for c in rows], "total": len(rows)}


@router.post("/customers/{cid}/contacts", status_code=201)
def create_contact(
    cid: int,
    body: S.ContactIn,
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    _load_customer(db, cid)
    if body.is_primary:
        _clear_primary(db, cid)
    row = PartnerContact(
        customer_id=cid,
        name=body.name,
        position=body.position,
        phone=body.phone,
        email=body.email,
        is_primary=1 if body.is_primary else 0,
        remark=body.remark,
        create_by=current.id,
    )
    db.add(row)
    db.flush()
    audit(db, user_id=current.id, module="crm", action="partner_contact_create", biz_type="customer", biz_id=cid,
          detail={"contactId": row.id, "name": row.name})
    db.commit()
    return _contact_out(row)


@router.put("/contacts/{ctid}")
def update_contact(
    ctid: int,
    body: S.ContactIn,
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(PartnerContact, ctid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if body.is_primary:
        _clear_primary(db, row.customer_id, keep_id=row.id)
    row.name = body.name
    row.position = body.position
    row.phone = body.phone
    row.email = body.email
    row.is_primary = 1 if body.is_primary else 0
    row.remark = body.remark
    row.update_by = current.id
    row.update_time = datetime.now()
    audit(db, user_id=current.id, module="crm", action="partner_contact_update", biz_type="customer",
          biz_id=row.customer_id, detail={"contactId": row.id, "name": row.name})
    db.commit()
    return _contact_out(row)


@router.delete("/contacts/{ctid}")
def delete_contact(
    ctid: int,
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    row = db.get(PartnerContact, ctid)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    recycle.soft_delete(db, PartnerContact, row, user=current, module="crm", resource="PartnerContact")
    row.update_time = datetime.now()
    audit(db, user_id=current.id, module="crm", action="partner_contact_delete", biz_type="customer",
          biz_id=row.customer_id, detail={"contactId": ctid, "name": row.name})
    db.commit()
    return None


# ---------------- 附件（0.30.0 起走全站统一附件表 sys_attachment） ----------------

ATTACHMENT_CATEGORIES = ("license", "qualification", "contract", "other")
OWNER_CUSTOMER = "customer"


def _attachment_out(a: att.Attachment) -> dict:
    return {
        "id": a.id,
        "customerId": a.owner_id,
        "category": a.category,
        "fileName": a.file_name,
        "size": a.size,
        "contentType": a.content_type,
        "remark": a.remark,
        "uploaderName": a.uploader_name,
        "createTime": _t(a.create_time),
    }


@router.get("/customers/{cid}/attachments")
def list_attachments(
    cid: int,
    category: str = Query(""),
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    _load_customer(db, cid)
    rows = att.list_of(
        db,
        att.DOMAIN_PARTNER,
        owner_type=OWNER_CUSTOMER,
        owner_id=cid,
        category=category or None,
    )
    rows = sorted(rows, key=lambda r: r.id, reverse=True)
    return {
        "items": [_attachment_out(a) for a in rows],
        "total": len(rows),
    }


@router.post("/customers/{cid}/attachments", status_code=201)
def upload_partner_attachment(
    cid: int,
    file: UploadFile,
    category: str = Form("other"),
    remark: str = Form(""),
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    _load_customer(db, cid)
    if category not in ATTACHMENT_CATEGORIES:
        raise BizException(R.GENERIC_PARAM, f"不支持的附件分类：{category}")
    # 0.58.0：白名单/大小走全站上传设置中心（crm 模块）
    from app.common import upload_policy

    _p = upload_policy.resolve(db, "crm")
    row = att.save_upload(
        db,
        file,
        domain=att.DOMAIN_PARTNER,
        allowed_ext=_p.allowed_ext,
        uploader=current,
        owner_type=OWNER_CUSTOMER,
        owner_id=cid,
        category=category,
        remark=remark,
        max_bytes=max_upload_bytes(_p.max_mb),
    )
    audit(db, user_id=current.id, module="crm", action="partner_attachment_upload", biz_type="customer", biz_id=cid,
          detail={"fileId": row.id, "file": row.file_name, "category": category})
    db.commit()
    return _attachment_out(row)


@router.get("/attachments/{aid}")
def download_partner_attachment(
    aid: int,
    user: User = Depends(require_perm("crm:customer:list")),
    db: Session = Depends(get_db),
):
    a = att.require(db, att.DOMAIN_PARTNER, aid)
    # 归属校验：附件必须挂在**未删除**的往来单位上（统一附件不建外键，父单据由这里把关）
    c = db.get(Customer, a.owner_id) if a.owner_type == OWNER_CUSTOMER and a.owner_id else None
    if not c or c.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "附件所属往来单位不存在")
    return att.file_response(a)


@router.delete("/attachments/{aid}")
def delete_partner_attachment(
    aid: int,
    current: User = Depends(require_perm("crm:customer:edit")),
    db: Session = Depends(get_db),
):
    a = att.require(db, att.DOMAIN_PARTNER, aid)
    att.soft_delete(db, a, user=current, module="crm")
    a.update_time = datetime.now()
    audit(db, user_id=current.id, module="crm", action="partner_attachment_delete", biz_type="customer",
          biz_id=a.owner_id, detail={"fileId": aid, "file": a.file_name})
    db.commit()
    return None


# ---------------- 供应商采购清单 ----------------


@router.get("/customers/{cid}/procurement")
def customer_procurement(
    cid: int,
    user: User = Depends(require_perm("procurement:contract:list")),
    db: Session = Depends(get_db),
):
    """供应商视角采购清单：采购合同（可跳详情）+ 这些合同关联的采购申请。"""
    _load_customer(db, cid)
    contracts = db.scalars(
        select(PurchaseContract)
        .where(PurchaseContract.supplier_id == cid, PurchaseContract.deleted == 0)
        .order_by(PurchaseContract.id.desc())
        .limit(200)
    ).all()
    request_ids = sorted({c.request_id for c in contracts if c.request_id})
    requests = (
        db.scalars(
            select(PurchaseRequest)
            .where(PurchaseRequest.id.in_(request_ids), PurchaseRequest.deleted == 0)
            .order_by(PurchaseRequest.id.desc())
        ).all()
        if request_ids
        else []
    )
    return {
        "contracts": [
            {
                "id": c.id,
                "contractNo": c.contract_no or "",
                "name": c.name,
                "amount": float(c.amount) if c.amount is not None else None,
                "status": c.status,
                "signDate": c.sign_date.strftime("%Y-%m-%d") if c.sign_date else "",
                "createTime": _t(c.create_time),
            }
            for c in contracts
        ],
        "requests": [
            {
                "id": r.id,
                "requestNo": r.request_no or "",
                "title": r.title,
                "status": r.status,
                "createTime": _t(r.create_time),
            }
            for r in requests
        ],
    }


# ---------------- 统一附件：彻底删除往来单位时一并清附件（0.30.0） ----------------
# 旧实现靠 `crm_partner_attachment.customer_id` 的外键让回收站的 `_purge_children` 级联清理；
# 统一附件表不建外键（多态归属），这里显式补钩子保持「删客户 → 附件行与磁盘文件一起清」。


def _purge_customer_attachments(db: Session, customer_id: int, domain: str = "") -> None:
    rows = db.scalars(
        select(att.Attachment).where(
            att.Attachment.domain == att.DOMAIN_PARTNER,
            att.Attachment.owner_type == OWNER_CUSTOMER,
            att.Attachment.owner_id == customer_id,
        )
    ).all()
    for row in rows:
        att.unlink_quietly(row)
        db.delete(row)


def _register_purge_hooks() -> None:
    from app.common import recycle

    recycle.register_purge_hook("crm_customer", _purge_customer_attachments)


_register_purge_hooks()
