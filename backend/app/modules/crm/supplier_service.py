"""供应商准入、证照名录与考察审核业务规则（P4-B / P4-C，0.107.0）。

口径铁律：
- 供应商主数据唯一载体是 `crm_customer`（`partner_type IN ('supplier','both')`），不建 `supplier_master`。
- **13 态编码映射出参，不另建孤立 13 态状态列**：由 `admit_stage` + `admit_status` + `cooperation_status`
  三列正交实时计算（`lifecycle_of`），避免三套状态互相打架。
- **B-20 开关分层**：证书过期自动冻结、一票否决硬阻断、审核扣分默认**先提醒/显示预警由人工决定**，
  管理员确认规则后开启对应开关才自动执行。
- **审批**：准入与审核单走审批引擎 `supplier_audit` 绑定（`pass_through=False`），批准由 `on_approved`
  回写主数据并签发新版名录快照；审批矩阵复用引擎条件分支/会签，不另建矩阵引擎。
- **NC / 8D**：审核不符合项一键生成 `qms_nonconformity`（关联 `supplier_audit_id` 幂等），8D 直接用
  `qms_capa`（D1–D8 字段现成），不另建平行质量整改表。
- 全部函数**不 commit**（`settings_svc.set_value` 内部自行 flush），事务边界在 router。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.core.signature import key_version, sha256_hex, sign, verify_with_version
from app.modules.auth.models import User
from app.modules.crm.models import (
    Customer,
    SupplierAudit,
    SupplierAuditItem,
    SupplierCert,
    SupplierListSnapshot,
    SupplierScorecard,
)

# ---------------- 13 态生命周期映射（与 v7 4.3.1 对照表一致） ----------------

LIFECYCLE_CODES: tuple[tuple[str, str, str], ...] = (
    ("LEAD", "潜在/线索", "lead"),
    ("REGISTERED", "已注册", "registered"),
    ("SELF_ASSESSED", "已自评", "self_assessed"),
    ("DOC_REVIEW", "资料审核中", "doc_review"),
    ("FIELD_VISIT", "现场考察中", "field_visit"),
    ("SYSTEM_AUDIT", "能力审核中", "system_audit"),
    ("RECTIFYING", "整改中", "rectifying"),
    ("APPROVING", "入库审批中", "approving"),
    ("QUALIFIED", "合格供方(在册)", "qualified"),
    ("REVIEW", "年度/周期复评", "review"),
    ("SUSPENDED", "暂停(新业务受限)", "suspended"),
    ("FROZEN", "冻结(暂停全部业务)", "frozen"),
    ("ELIMINATED", "淘汰/黑名单", "eliminated"),
)
_STAGE_TO_LC = {stg: code for code, _lbl, stg in LIFECYCLE_CODES}

SUPPLIER_PARTNER_TYPES = ("supplier", "both")


def lifecycle_of(c: Customer) -> str:
    """三列正交状态 → 13 态 code（门禁判断始终看 `admit_status`/`cooperation_status`）。"""
    stg = (c.admit_stage or "").strip().lower()
    admit = (c.admit_status or "").strip()
    coop = (c.cooperation_status or "").strip()
    if stg == "eliminated" or coop == "terminated":
        return "ELIMINATED"
    if stg == "frozen" or admit == "disabled":
        return "FROZEN"
    if stg == "suspended" or coop == "suspended":
        return "SUSPENDED"
    if stg in _STAGE_TO_LC:
        return _STAGE_TO_LC[stg]
    if admit == "qualified":
        return "QUALIFIED"
    if admit == "limited":
        return "SUSPENDED"
    return "LEAD"


def assert_supplier(c: Customer | None) -> Customer:
    if c is None or c.deleted or c.partner_type not in SUPPLIER_PARTNER_TYPES:
        raise BizException(R.GENERIC_NOT_FOUND, "供应商单位不存在或 partner_type 不是供应商/客户兼供应商")
    return c


# ---------------- 证照与能力项 ----------------


def cert_expired(row: SupplierCert, today: date | None = None) -> bool:
    return row.valid_to is not None and row.valid_to < (today or date.today())


def cert_out(row: SupplierCert, attachment_count: int = 0) -> dict:
    today = date.today()
    exp = cert_expired(row, today)
    status_hint = "expired" if exp and row.status == "valid" else row.status
    days_left = (row.valid_to - today).days if row.valid_to else None
    items: list[dict] = []
    if row.scope_items:
        try:
            raw = json.loads(row.scope_items)
            if isinstance(raw, list):
                items = [x for x in raw if isinstance(x, dict)]
        except Exception:  # noqa: BLE001
            items = []
    return {
        "id": row.id,
        "customerId": row.customer_id,
        "certType": row.cert_type or "other",
        "certNo": row.cert_no or "",
        "issuingBody": row.issuing_body or "",
        "scopeText": row.scope_text or "",
        "scopeItems": items,
        "validFrom": row.valid_from.isoformat() if row.valid_from else "",
        "validTo": row.valid_to.isoformat() if row.valid_to else "",
        "daysLeft": days_left,
        "expired": exp,
        "status": row.status,
        "statusHint": status_hint,
        "verifiedBy": row.verified_by or "",
        "verifiedAt": row.verified_at.strftime("%Y-%m-%d %H:%M:%S") if row.verified_at else "",
        "verifyUrl": row.verify_url or "",
        "verifyResult": row.verify_result or "",
        "verifyNote": row.verify_note or "",
        "remark": row.remark or "",
        "attachmentCount": attachment_count,
    }


def _parse_scope_items(raw: Any) -> str | None:
    if raw in (None, ""):
        return None
    if isinstance(raw, str):
        try:
            arr = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            raise BizException(R.GENERIC_PARAM, "能力项 scopeItems 不是合法 JSON 数组") from exc
    else:
        arr = raw
    if not isinstance(arr, list):
        raise BizException(R.GENERIC_PARAM, "能力项 scopeItems 必须是数组")
    cleaned: list[dict] = []
    for item in arr[:500]:
        if not isinstance(item, dict):
            continue
        cleaned.append(
            {
                "itemCode": str(item.get("itemCode") or item.get("code") or "")[:64],
                "itemName": str(item.get("itemName") or item.get("name") or "")[:128],
                "standard": str(item.get("standard") or "")[:128],
                "paramLimit": str(item.get("paramLimit") or "")[:128],
            }
        )
    return json.dumps(cleaned, ensure_ascii=False)


def create_cert(db: Session, data: dict[str, Any], user: User) -> SupplierCert:
    c = assert_supplier(db.get(Customer, int(data.get("customerId") or 0)))
    row = SupplierCert(
        customer_id=c.id,
        cert_type=str(data.get("certType") or "other")[:32],
        cert_no=str(data.get("certNo") or "")[:64],
        issuing_body=str(data.get("issuingBody") or "")[:128],
        scope_text=str(data.get("scopeText") or "")[:5000] or None,
        scope_items=_parse_scope_items(data.get("scopeItems")),
        valid_from=_to_date(data.get("validFrom")),
        valid_to=_to_date(data.get("validTo")),
        status=str(data.get("status") or "valid")[:16],
        verified_by=str(data.get("verifiedBy") or "")[:64],
        verify_url=str(data.get("verifyUrl") or "")[:255],
        verify_result=str(data.get("verifyResult") or "")[:32],
        verify_note=str(data.get("verifyNote") or "")[:500],
        remark=str(data.get("remark") or "")[:500],
        create_by=user.id,
        update_by=user.id,
    )
    if row.status not in ("valid", "suspended", "revoked", "pending_review"):
        raise BizException(R.GENERIC_PARAM, "证照状态只能是 valid / suspended / revoked")
    db.add(row)
    db.flush()
    return row


def update_cert(db: Session, row: SupplierCert, data: dict[str, Any], user: User) -> SupplierCert:
    mapping = {
        "certType": ("cert_type", str, 32),
        "certNo": ("cert_no", str, 64),
        "issuingBody": ("issuing_body", str, 128),
        "scopeText": ("scope_text", str, 5000),
        "verifyUrl": ("verify_url", str, 255),
        "verifyResult": ("verify_result", str, 32),
        "verifyNote": ("verify_note", str, 500),
        "remark": ("remark", str, 500),
    }
    for k, (col, _t, ln) in mapping.items():
        if k in data:
            setattr(row, col, str(data[k] or "")[:ln] if col != "scope_text" else str(data[k] or "")[:ln] or None)
    if "validFrom" in data:
        row.valid_from = _to_date(data["validFrom"])
    if "validTo" in data:
        row.valid_to = _to_date(data["validTo"])
    if "status" in data:
        if data["status"] not in ("valid", "suspended", "revoked", "pending_review"):
            raise BizException(R.GENERIC_PARAM, "证照状态只能是 valid / suspended / revoked")
        row.status = data["status"]
    if "scopeItems" in data:
        row.scope_items = _parse_scope_items(data["scopeItems"])
    row.update_by = user.id
    db.flush()
    return row


def verify_cert_manual(db: Session, row: SupplierCert, data: dict[str, Any], user: User) -> SupplierCert:
    """人工官方验真留痕（B-23：不假装调用无验证码的认监委自动接口）。"""
    note = str(data.get("verifyNote") or "").strip()
    if not note:
        raise BizException(R.GENERIC_PARAM, "人工核验备注不能为空（记录查询渠道、核验情况）")
    row.verified_by = (user.name or user.username)[:64]
    row.verified_at = datetime.now()
    row.verify_result = str(data.get("verifyResult") or "pass")[:32]
    row.verify_note = note[:500]
    if data.get("verifyUrl") is not None:
        row.verify_url = str(data["verifyUrl"])[:255]
    row.update_by = user.id
    db.flush()
    return row


def _to_date(val: Any) -> date | None:
    if val in (None, ""):
        return None
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val)[:10])


def capability_covers(db: Session, supplier_id: int, keywords: list[str]) -> dict[str, Any]:
    """F11 分包能力比对基础：查有效（非停用/未撤销/未过期）CNAS/CMA 等证书能力项是否覆盖关键词。

    匹配口径：关键词出现在任一 `scope_items` 的 `itemCode`/`itemName`/`standard` 子串中，
    或出现在 `scope_text` 文本中。返回 `{matched: [...], unmatched: [...], checkedCerts: n}`。
    """
    certs = list(
        db.scalars(
            select(SupplierCert).where(
                SupplierCert.customer_id == supplier_id,
                SupplierCert.deleted == 0,
                SupplierCert.status == "valid",
            )
        ).all()
    )
    today = date.today()
    valid_certs = [c for c in certs if not (c.valid_to and c.valid_to < today)]
    haystacks: list[str] = []
    for c in valid_certs:
        texts: list[str] = [c.scope_text or ""]
        if c.scope_items:
            try:
                for item in json.loads(c.scope_items) or []:
                    if isinstance(item, dict):
                        texts.extend(str(item.get(k) or "") for k in ("itemCode", "itemName", "standard"))
            except Exception:  # noqa: BLE001
                pass
        haystacks.append(" ".join(texts).lower())
    matched: list[str] = []
    unmatched: list[str] = []
    for kw in keywords:
        k = str(kw).strip().lower()
        if not k:
            continue
        if any(k in h for h in haystacks):
            matched.append(str(kw))
        else:
            unmatched.append(str(kw))
    return {"matched": matched, "unmatched": unmatched, "checkedCerts": len(valid_certs)}


# ---------------- 供应商状态治理与快照 ----------------


def change_supplier_status(db: Session, c: Customer, action: str, reason: str, user: User) -> Customer:
    if not (reason or "").strip():
        raise BizException(R.GENERIC_PARAM, "变更准入/合作状态必须填写原因（审计留痕）")
    assert_supplier(c)
    if action == "suspend":
        c.cooperation_status = "suspended"
        c.admit_stage = "suspended"
    elif action == "resume":
        c.cooperation_status = "active"
        c.admit_stage = "qualified" if c.admit_status == "qualified" else "lead"
    elif action == "freeze":
        c.admit_status = "disabled"
        c.cooperation_status = "suspended" if c.cooperation_status != "terminated" else "terminated"
        c.admit_stage = "frozen"
    elif action == "eliminate":
        c.cooperation_status = "terminated"
        c.admit_status = "disabled"
        c.admit_stage = "eliminated"
    else:
        raise BizException(R.GENERIC_PARAM, "不支持的供应商状态动作（suspend/resume/freeze/eliminate）")
    c.update_by = user.id
    db.flush()
    publish_snapshot(db, f"供应商 {c.name} 状态变更为 {action}：{reason[:80]}", user)
    return c


_SNAPSHOT_SIGN_FIELDS = ("biz_type", "version_no", "content_hash", "published_at")


def publish_snapshot(db: Session, reason: str, user: User | Any) -> SupplierListSnapshot:
    """签发新版合格供应商名录快照（HMAC-SHA256 签名，历史版本只读保留）。"""
    suppliers = list(
        db.scalars(
            select(Customer)
            .where(
                Customer.deleted == 0,
                Customer.partner_type.in_(SUPPLIER_PARTNER_TYPES),
                Customer.admit_status == "qualified",
                func.coalesce(Customer.cooperation_status, "").in_(("active", "")),
            )
            .order_by(Customer.customer_no)
        ).all()
    )
    items = [
        {
            "customerId": c.id,
            "customerNo": c.customer_no,
            "name": c.name,
            "taxNo": c.tax_no or "",
            "admitStatus": c.admit_status or "",
            "cooperationStatus": c.cooperation_status or "",
            "admitStage": c.admit_stage or "",
            "lifecycleState": lifecycle_of(c),
            "supplyCategory": c.supply_category or "",
        }
        for c in suppliers
    ]
    max_ver = db.scalar(select(func.max(SupplierListSnapshot.version_no))) or 0
    version_no = int(max_ver) + 1
    body = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    content_hash = sha256_hex(body)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload: dict[str, object] = {
        "biz_type": "supplier_list_snapshot",
        "version_no": version_no,
        "content_hash": content_hash,
        "published_at": now_str,
    }
    for prev in db.scalars(select(SupplierListSnapshot).where(SupplierListSnapshot.status == "current")).all():
        prev.status = "superseded"
    user_name = (getattr(user, "name", "") or getattr(user, "username", "") or "system") if user else "system"
    row = SupplierListSnapshot(
        version_no=version_no,
        content_hash=content_hash,
        signature=sign(payload, _SNAPSHOT_SIGN_FIELDS),
        sign_version=key_version(),
        snapshot_json=json.dumps(items, ensure_ascii=False),
        status="current",
        publish_reason=(reason or "")[:255],
        published_by=str(user_name)[:64],
        published_at=datetime.strptime(now_str, "%Y-%m-%d %H:%M:%S"),
        create_by=getattr(user, "id", None),
        update_by=getattr(user, "id", None),
    )
    db.add(row)
    db.flush()
    return row


def snapshot_signature_valid(row: SupplierListSnapshot) -> bool:
    payload = {
        "biz_type": "supplier_list_snapshot",
        "version_no": row.version_no,
        "content_hash": row.content_hash,
        "published_at": row.published_at.strftime("%Y-%m-%d %H:%M:%S") if row.published_at else "",
    }
    return verify_with_version(payload, _SNAPSHOT_SIGN_FIELDS, row.signature, row.sign_version)


def snapshot_out(row: SupplierListSnapshot, with_items: bool = False) -> dict:
    out = {
        "id": row.id,
        "versionNo": row.version_no,
        "contentHash": row.content_hash,
        "signature": row.signature,
        "signVersion": row.sign_version,
        "status": row.status,
        "publishReason": row.publish_reason or "",
        "publishedBy": row.published_by or "",
        "publishedAt": row.published_at.strftime("%Y-%m-%d %H:%M:%S") if row.published_at else "",
        "signatureValid": snapshot_signature_valid(row),
        "itemCount": 0,
    }
    items = []
    if row.snapshot_json:
        try:
            raw = json.loads(row.snapshot_json)
            if isinstance(raw, list):
                items = raw
        except Exception:  # noqa: BLE001
            items = []
    out["itemCount"] = len(items)
    if with_items:
        out["items"] = items
    return out


def snapshot_diff(a: SupplierListSnapshot, b: SupplierListSnapshot) -> dict[str, Any]:
    def load_map(r: SupplierListSnapshot) -> dict[str, dict]:
        try:
            arr = json.loads(r.snapshot_json or "[]")
        except Exception:  # noqa: BLE001
            arr = []
        return {str(x.get("customerNo")): x for x in arr if isinstance(x, dict)} if isinstance(arr, list) else {}

    ma, mb = load_map(a), load_map(b)
    added = [mb[k] for k in mb.keys() - ma.keys()]
    removed = [ma[k] for k in ma.keys() - mb.keys()]
    changed = [k for k in ma.keys() & mb.keys() if ma[k] != mb[k]]
    return {
        "fromVersion": a.version_no,
        "toVersion": b.version_no,
        "added": sorted(added, key=lambda x: str(x.get("customerNo"))),
        "removed": sorted(removed, key=lambda x: str(x.get("customerNo"))),
        "changedKeys": sorted(changed),
    }


def scan_supplier_cert_due(db: Session) -> dict[str, int]:
    """证照临期/过期每日扫描：事项中心提醒 + 通知证照管理员；自动冻结仅在开关开启时执行。"""
    from app.modules.opsitem import service as ops_svc
    from app.modules.settings import service as settings_svc

    warn_days = int(settings_svc.get_value(db, "supplier.cert.warn_days") or 30)
    auto_freeze = settings_svc.flag(db, "supplier.cert.auto_freeze_enabled", False)
    today = date.today()
    rows = list(db.scalars(select(SupplierCert).where(SupplierCert.deleted == 0, SupplierCert.status == "valid")).all())
    due_count = expired_count = auto_frozen = 0
    touched_customers: set[int] = set()
    for c in rows:
        if c.valid_to is None:
            continue
        days = (c.valid_to - today).days
        if days > warn_days:
            continue
        cname = db.scalar(select(Customer.name).where(Customer.id == c.customer_id)) or str(c.customer_id)
        is_exp = days < 0
        if is_exp:
            expired_count += 1
        else:
            due_count += 1
        ops_svc.ensure_item(
            db,
            item_type="supplier_cert_due",
            dedupe_key=f"sup_cert:{c.id}:{c.valid_to.isoformat()}",
            title=("供应商证照已过期" if is_exp else "供应商证照临期") + f"：{cname} {c.cert_type}",
            content=f"证书号 {c.cert_no or '-'}，有效期至 {c.valid_to.isoformat()}（剩余 {days} 天）。请及时核验续证。",
            biz_type="crm_supplier_cert",
            biz_id=c.id,
            priority="high" if is_exp else "normal",
            link="/procurement/supplier-certs",
        )
        if is_exp and auto_freeze and c.customer_id not in touched_customers:
            cust = db.get(Customer, c.customer_id)
            if cust is not None and not cust.deleted and cust.partner_type in SUPPLIER_PARTNER_TYPES:
                cust.admit_status = "disabled"
                cust.admit_stage = "frozen"
                touched_customers.add(c.customer_id)
                auto_frozen += 1
    if auto_frozen:
        publish_snapshot(db, f"证照过期自动冻结 {auto_frozen} 家供应商（开关 supplier.cert.auto_freeze_enabled）", None)
    return {"due": due_count, "expired": expired_count, "autoFrozen": auto_frozen}


# ---------------- 审核模板（JSON 配置） ----------------

DEFAULT_TEMPLATES: list[dict[str, Any]] = [
    {
        "code": "general_v1",
        "name": "通用检测机构供应商审核模板",
        "version": "1.0.0",
        "passScore": 80,
        "items": [
            {
                "itemNo": "1.1",
                "clauseRef": "资质",
                "question": "营业执照与必要法定资质齐全且在有效期内",
                "vetoFlag": 1,
                "starFlag": 0,
                "weight": 15,
            },
            {
                "itemNo": "1.2",
                "clauseRef": "CNAS/CMA",
                "question": "分包/检测活动所需 CNAS 或 CMA 能力范围覆盖且可查证",
                "vetoFlag": 1,
                "starFlag": 1,
                "weight": 20,
            },
            {
                "itemNo": "2.1",
                "clauseRef": "体系",
                "question": "建立并运行质量管理体系（如 ISO 9001 / 17025），内审记录完整",
                "vetoFlag": 0,
                "starFlag": 0,
                "weight": 10,
            },
            {
                "itemNo": "3.1",
                "clauseRef": "设备",
                "question": "关键设备台账、期间核查与计量校准溯源符合要求",
                "vetoFlag": 0,
                "starFlag": 1,
                "weight": 12,
            },
            {
                "itemNo": "3.2",
                "clauseRef": "人员",
                "question": "关键岗位人员具备上岗培训与授权记录",
                "vetoFlag": 0,
                "starFlag": 0,
                "weight": 10,
            },
            {
                "itemNo": "4.1",
                "clauseRef": "技术能力",
                "question": "样品制备、试验方法与数据记录满足标准方法要求",
                "vetoFlag": 0,
                "starFlag": 0,
                "weight": 13,
            },
            {
                "itemNo": "4.2",
                "clauseRef": "保密与安全",
                "question": "客户样品/数据保密管理与实验室安全作业制度落实",
                "vetoFlag": 0,
                "starFlag": 0,
                "weight": 10,
            },
            {
                "itemNo": "5.1",
                "clauseRef": "交付与整改",
                "question": "交付周期保障能力及历史不符合项整改闭环有效",
                "vetoFlag": 0,
                "starFlag": 0,
                "weight": 10,
            },
        ],
    }
]

_TEMPLATES_CFG_KEY = "supplier.audit.templates"


def get_templates(db: Session) -> list[dict[str, Any]]:
    from app.modules.settings import service as settings_svc

    raw = settings_svc.get_value(db, _TEMPLATES_CFG_KEY) or ""
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list) and data:
                return data
        except Exception:  # noqa: BLE001
            pass
    return [dict(t, items=[dict(i) for i in t["items"]]) for t in DEFAULT_TEMPLATES]


def save_template(db: Session, tpl: dict[str, Any], user: User) -> dict[str, Any]:
    from app.modules.settings import service as settings_svc

    code = str(tpl.get("code") or "").strip()
    items = tpl.get("items")
    if not code or not isinstance(items, list) or not items:
        raise BizException(R.GENERIC_PARAM, "模板 code 与非空 items 数组不能为空")
    cleaned_items = []
    for i, it in enumerate(items, start=1):
        w = float(it.get("weight", 1) or 1)
        if w < 0:
            raise BizException(R.GENERIC_PARAM, "模板条款权重不能为负数")
        cleaned_items.append(
            {
                "itemNo": str(it.get("itemNo") or f"{i}")[:32],
                "clauseRef": str(it.get("clauseRef") or "")[:64],
                "question": str(it.get("question") or "")[:500],
                "vetoFlag": 1 if it.get("vetoFlag") else 0,
                "starFlag": 1 if it.get("starFlag") else 0,
                "weight": w,
            }
        )
    all_tpls = get_templates(db)
    old = next((t for t in all_tpls if t.get("code") == code), None)
    version = str(tpl.get("version") or "").strip()
    if not version:
        if old:
            parts = str(old.get("version", "1.0.0")).split(".")
            parts[-1] = str(int(parts[-1] or 0) + 1) if parts[-1].isdigit() else "1"
            version = ".".join(parts)
        else:
            version = "1.0.0"
    entry = {
        "code": code[:64],
        "name": str(tpl.get("name") or code)[:128],
        "version": version[:32],
        "passScore": float(tpl.get("passScore", 80) or 80),
        "items": cleaned_items,
    }
    new_list = [t for t in all_tpls if t.get("code") != code] + [entry]
    settings_svc.set_value(db, _TEMPLATES_CFG_KEY, json.dumps(new_list, ensure_ascii=False), user_id=user.id)
    return entry


def import_templates(db: Session, payload: dict[str, Any], user: User) -> int:
    tpls = payload.get("templates") if isinstance(payload, dict) else None
    if not isinstance(tpls, list) or not tpls:
        raise BizException(R.GENERIC_PARAM, "导入内容必须包含非空 templates 数组")
    for t in tpls:
        save_template(db, t, user)
    return len(tpls)


# ---------------- 审核单与评分 ----------------


def score_audit(items: list[dict[str, Any]], pass_score: float = 80.0) -> dict[str, Any]:
    """纯函数：加权评分（0–100 分制）+ 一票否决检测。

    - `result='na'`（不适用）与未打分项不计入权重分母；
    - 任一 `vetoFlag=1` 且 `result='nc'` → `vetoFailed=True`（开关决定是否硬阻断）；
    - 结论：有否决 → fail；≥ passScore → pass；≥ passScore-20 → conditional；否则 fail。
    """
    w_sum = 0.0
    s_sum = 0.0
    veto_failed = False
    nc_count = 0
    rated = 0
    for it in items:
        res = str(it.get("result") or "na")
        if res == "nc":
            nc_count += 1
            if it.get("vetoFlag") or it.get("veto_flag"):
                veto_failed = True
        if res == "na":
            continue
        raw_score = it.get("score")
        if raw_score is None:
            continue
        s = max(0.0, min(100.0, float(raw_score)))
        w = max(0.0, float(it.get("weight", 1) or 0))
        if w <= 0:
            continue
        w_sum += w
        s_sum += s * w
        rated += 1
    score = round(s_sum / w_sum, 2) if w_sum > 0 else None
    if veto_failed or score is None:
        conclusion = "fail"
    elif score >= pass_score:
        conclusion = "pass"
    elif score >= pass_score - 20:
        conclusion = "conditional"
    else:
        conclusion = "fail"
    return {
        "score": score,
        "vetoFailed": veto_failed,
        "ncCount": nc_count,
        "ratedCount": rated,
        "conclusion": conclusion,
    }


def item_out(it: SupplierAuditItem) -> dict:
    return {
        "id": it.id,
        "auditId": it.audit_id,
        "itemNo": it.item_no or "",
        "clauseRef": it.clause_ref or "",
        "question": it.question or "",
        "vetoFlag": it.veto_flag or 0,
        "starFlag": it.star_flag or 0,
        "weight": float(it.weight or 1),
        "score": float(it.score) if it.score is not None else None,
        "result": it.result or "na",
        "evidenceNote": it.evidence_note or "",
        "ncrId": it.ncr_id,
    }


def audit_out(row: SupplierAudit, item_count: int | None = None) -> dict:
    return {
        "id": row.id,
        "auditNo": row.audit_no or "",
        "customerId": row.customer_id,
        "supplierName": row.supplier_name or "",
        "auditType": row.audit_type,
        "templateCode": row.template_code or "",
        "templateVersion": row.template_version or "",
        "status": row.status,
        "flowInstanceId": row.flow_instance_id,
        "score": float(row.score) if row.score is not None else None,
        "vetoFailed": row.veto_failed or 0,
        "conclusion": row.conclusion or "",
        "auditDate": row.audit_date.isoformat() if row.audit_date else "",
        "auditor": row.auditor or "",
        "riskLevel": row.risk_level or "",
        "admitTargetStatus": row.admit_target_status or "qualified",
        "summary": row.summary or "",
        "itemCount": item_count,
        "createTime": row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
        "updateTime": row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
    }


def get_audit(db: Session, aid: int) -> SupplierAudit:
    row = db.get(SupplierAudit, aid)
    if row is None or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND, "审核单不存在或已删除")
    return row


def _check_audit_editable(row: SupplierAudit) -> None:
    if row.status in ("approving", "done"):
        raise BizException(R.GENERIC_PARAM, f"审核单当前状态 {row.status} 不可编辑（审批中或已完成锁定）")


def create_audit(db: Session, data: dict[str, Any], user: User) -> SupplierAudit:
    c = assert_supplier(db.get(Customer, int(data.get("customerId") or 0)))
    audit_type = str(data.get("auditType") or "doc")
    if audit_type not in ("self", "doc", "field", "system", "periodic"):
        raise BizException(R.GENERIC_PARAM, "审核类型只能是 self/doc/field/system/periodic")
    tpl_code = str(data.get("templateCode") or "general_v1")
    tpl = next((t for t in get_templates(db) if t.get("code") == tpl_code), None)
    if tpl is None:
        raise BizException(R.GENERIC_PARAM, f"审核模板 {tpl_code} 不存在")

    from app.modules.modelcenter.numbers import next_unique_no

    row = SupplierAudit(
        audit_no=next_unique_no(db, "supplier_audit", SupplierAudit, "audit_no"),
        customer_id=c.id,
        supplier_name=c.name,
        audit_type=audit_type,
        template_code=tpl["code"],
        template_version=str(tpl.get("version") or "1.0.0"),
        template_snapshot=json.dumps(tpl, ensure_ascii=False),
        status="draft",
        score=None,
        veto_failed=0,
        conclusion="",
        audit_date=_to_date(data.get("auditDate")) or date.today(),
        auditor=str(data.get("auditor") or user.name or user.username)[:64],
        risk_level=str(data.get("riskLevel") or c.risk_level or "medium")[:16],
        admit_target_status=str(data.get("admitTargetStatus") or "qualified")[:16],
        summary=str(data.get("summary") or "")[:1000],
        create_by=user.id,
        update_by=user.id,
    )
    db.add(row)
    db.flush()
    for it in tpl.get("items", []):
        db.add(
            SupplierAuditItem(
                audit_id=row.id,
                item_no=str(it.get("itemNo") or "")[:32],
                clause_ref=str(it.get("clauseRef") or "")[:64],
                question=str(it.get("question") or "")[:500],
                veto_flag=int(it.get("vetoFlag") or 0),
                star_flag=int(it.get("starFlag") or 0),
                weight=float(it.get("weight", 1) or 1),
                score=None,
                result="na",
                evidence_note="",
                create_by=user.id,
                update_by=user.id,
            )
        )
    db.flush()
    return row


def list_audit_items(db: Session, audit_id: int) -> list[SupplierAuditItem]:
    return list(
        db.scalars(
            select(SupplierAuditItem)
            .where(SupplierAuditItem.audit_id == audit_id, SupplierAuditItem.deleted == 0)
            .order_by(SupplierAuditItem.id)
        ).all()
    )


def save_audit_scores(
    db: Session, row: SupplierAudit, items_payload: list[dict[str, Any]], user: User
) -> dict[str, Any]:
    _check_audit_editable(row)
    existing = {it.id: it for it in list_audit_items(db, row.id)}
    for p in items_payload:
        it = existing.get(int(p.get("id") or 0))
        if it is None:
            continue
        if "score" in p:
            if p["score"] is None or p["score"] == "":
                it.score = None
            else:
                val = float(p["score"])
                if val < 0 or val > 100:
                    raise BizException(R.GENERIC_PARAM, "单项得分必须在 0~100 之间")
                it.score = val
        if "result" in p:
            res = str(p["result"] or "na")
            if res not in ("ok", "nc", "na"):
                raise BizException(R.GENERIC_PARAM, "检查结果只能是 ok / nc / na")
            it.result = res
        if "evidenceNote" in p:
            it.evidence_note = str(p["evidenceNote"] or "")[:500]
        it.update_by = user.id
    db.flush()
    items = list_audit_items(db, row.id)
    tpl = {}
    if row.template_snapshot:
        try:
            tpl = json.loads(row.template_snapshot)
        except Exception:  # noqa: BLE001
            tpl = {}
    summary = score_audit([item_out(it) for it in items], float(tpl.get("passScore", 80) or 80))
    row.score = summary["score"]
    row.veto_failed = 1 if summary["vetoFailed"] else 0
    row.conclusion = summary["conclusion"]
    if row.status == "draft":
        row.status = "in_progress"
    row.update_by = user.id
    db.flush()
    return summary


def submit_audit_flow(db: Session, row: SupplierAudit, user: User):
    from app.modules.approval import registry
    from app.modules.settings import service as settings_svc

    if row.status not in ("draft", "in_progress", "rectifying", "rejected"):
        raise BizException(R.GENERIC_PARAM, f"当前状态 {row.status} 不允许提交审核审批")
    items = list_audit_items(db, row.id)
    tpl = json.loads(row.template_snapshot) if row.template_snapshot else {}
    summary = score_audit([item_out(it) for it in items], float(tpl.get("passScore", 80) or 80))
    row.score = summary["score"]
    row.veto_failed = 1 if summary["vetoFailed"] else 0
    row.conclusion = summary["conclusion"]
    if row.veto_failed and settings_svc.flag(db, "supplier.audit.veto_hard", False):
        raise BizException(
            R.GENERIC_PARAM,
            "已开启一票否决硬阻断（supplier.audit.veto_hard）：存在一票否决不符合项，不能直接提交准入审批",
        )
    if not items:
        raise BizException(R.GENERIC_PARAM, "审核单无检查项明细，不能提交审批")

    instance, _ = registry.submit_flow(
        db,
        "supplier_audit",
        row.id,
        title=f"{row.audit_no} {row.supplier_name} 准入审核",
        initiator=user,
        variables={
            "riskLevel": row.risk_level or "medium",
            "auditType": row.audit_type,
            "score": float(row.score or 0),
            "vetoFailed": row.veto_failed,
        },
        form_snapshot={
            "auditNo": row.audit_no,
            "supplierName": row.supplier_name,
            "auditType": row.audit_type,
            "score": float(row.score) if row.score is not None else None,
            "conclusion": row.conclusion,
            "summary": row.summary or "",
        },
    )
    return instance


def generate_audit_ncrs(db: Session, row: SupplierAudit, user: User) -> list[int]:
    """对 `result='nc'` 且尚未生成 NCR 的检查项生成不合格品单（幂等，关联 `supplier_audit_id`）。"""
    from app.modules.modelcenter.numbers import next_unique_no
    from app.modules.quality.models import Nonconformity

    if row.status == "approving":
        raise BizException(R.GENERIC_PARAM, "审核单审批中，请待审批结论后再生成整改单")
    created: list[int] = []
    for it in list_audit_items(db, row.id):
        if it.result != "nc" or it.ncr_id:
            continue
        ncr = Nonconformity(
            ncr_no=next_unique_no(db, "nonconformity", Nonconformity, "ncr_no"),
            source_type="supplier_audit",
            source_no=row.audit_no,
            project_no="",
            part_no="",
            severity="major" if (it.veto_flag or it.star_flag) else "minor",
            description=f"[供应商审核 {row.audit_no}] {it.clause_ref} {it.question}：{it.evidence_note or '不符合'}",
            disposition="",
            due_date=date.today() + timedelta(days=30),
            supplier_audit_id=row.id,
            remark=f"供应商 {row.supplier_name} 审核不符合项 {it.item_no}",
            create_by=user.id,
            update_by=user.id,
        )
        db.add(ncr)
        db.flush()
        it.ncr_id = ncr.id
        it.update_by = user.id
        created.append(ncr.id)
    if created and row.status in ("draft", "in_progress"):
        row.status = "rectifying"
        if not row.admit_target_status:
            row.admit_target_status = "qualified"
    db.flush()
    return created


def related_audit_quality(db: Session, audit_id: int) -> dict[str, Any]:
    from app.modules.quality.models import Capa, Nonconformity

    ncrs = list(
        db.scalars(
            select(Nonconformity)
            .where(Nonconformity.deleted == 0, Nonconformity.supplier_audit_id == audit_id)
            .order_by(Nonconformity.id.desc())
        ).all()
    )
    ncr_nos = [n.ncr_no for n in ncrs]
    capas = (
        list(
            db.scalars(
                select(Capa)
                .where(
                    Capa.deleted == 0,
                    (Capa.supplier_audit_id == audit_id) | Capa.ncr_no.in_(ncr_nos),
                )
                .order_by(Capa.id.desc())
            ).all()
        )
        if ncr_nos
        else []
    )
    return {
        "ncrs": [
            {
                "id": n.id,
                "ncrNo": n.ncr_no,
                "status": n.status,
                "severity": n.severity,
                "dueDate": n.due_date.isoformat() if n.due_date else "",
            }
            for n in ncrs
        ],
        "capas": [{"id": c.id, "capaNo": c.capa_no, "ncrNo": c.ncr_no, "status": c.status} for c in capas],
    }


# ---------------- 绩效卡 ----------------


def compute_scorecard(db: Session, c: Customer, period: str, data: dict[str, Any], user: User) -> SupplierScorecard:
    """优先用真实 IQC 合格率与准时交付率统计；数据不足的维度允许人工给分并标注来源。"""
    from app.modules.mes.models import Outsourcing, OutsourcingNode
    from app.modules.quality.models import Inspection

    c = assert_supplier(c)
    os_rows = list(
        db.scalars(
            select(Outsourcing).where(
                Outsourcing.deleted == 0,
                (Outsourcing.supplier_id == c.id) | (Outsourcing.supplier == c.customer_no),
            )
        ).all()
    )
    order_nos = [o.order_no for o in os_rows]
    iq = (
        list(
            db.scalars(
                select(Inspection).where(
                    Inspection.deleted == 0,
                    Inspection.source_type == "outsourcing",
                    Inspection.source_no.in_(order_nos),
                    Inspection.status == "judged",
                )
            ).all()
        )
        if order_nos
        else []
    )
    iqc_pass_rate = round(sum(1 for i in iq if i.result == "pass") * 100.0 / len(iq), 2) if iq else None

    # 准时交付：有 ship_return 节点实际完成日期且 <= promised_date 的比例
    os_ids = [o.id for o in os_rows]
    ret_nodes = (
        {
            n.outsourcing_id: n
            for n in db.scalars(
                select(OutsourcingNode).where(
                    OutsourcingNode.outsourcing_id.in_(os_ids),
                    OutsourcingNode.node_code.in_(("ship_return", "iqc")),
                    OutsourcingNode.deleted == 0,
                )
            ).all()
        }
        if os_ids
        else {}
    )
    on_time_total = 0
    on_time_hit = 0
    for o in os_rows:
        n = ret_nodes.get(o.id)
        if n is not None and n.actual_date and o.promised_date:
            on_time_total += 1
            if n.actual_date <= o.promised_date:
                on_time_hit += 1
    on_time_rate = round(on_time_hit * 100.0 / on_time_total, 2) if on_time_total else None
    today = date.today()
    overdue_count = sum(
        1 for o in os_rows if o.promised_date and o.promised_date < today and o.status in ("ordered", "processing")
    )

    q_score = _to_float(data.get("qualityScore"), iqc_pass_rate)
    d_score = _to_float(data.get("deliveryScore"), on_time_rate)
    s_score = _to_float(data.get("serviceScore"), None)
    weighted_parts = [(q_score, 0.5), (d_score, 0.3), (s_score, 0.2)]
    avail = [(s, w) for s, w in weighted_parts if s is not None]
    total_score = round(sum(s * w for s, w in avail) / sum(w for _, w in avail), 2) if avail else None
    grade = ""
    light = ""
    if total_score is not None:
        grade = "A" if total_score >= 90 else ("B" if total_score >= 80 else ("C" if total_score >= 70 else "D"))
        light = "green" if total_score >= 80 else ("yellow" if total_score >= 60 else "red")

    row = db.scalar(
        select(SupplierScorecard).where(
            SupplierScorecard.customer_id == c.id, SupplierScorecard.period == period, SupplierScorecard.deleted == 0
        )
    )
    if row is None:
        row = SupplierScorecard(customer_id=c.id, period=period, create_by=user.id, update_by=user.id)
        db.add(row)
    row.supplier_name = c.name
    row.iqc_pass_rate = iqc_pass_rate
    row.on_time_rate = on_time_rate
    row.overdue_count = overdue_count
    row.quality_score = q_score
    row.delivery_score = d_score
    row.service_score = s_score
    row.total_score = total_score
    row.grade = grade
    row.light = light
    row.scores_json = json.dumps(
        {
            "manual": {
                k: data.get(k) for k in ("qualityScore", "deliveryScore", "serviceScore") if data.get(k) is not None
            },
            "sampleSize": {"iqc": len(iq), "onTime": on_time_total},
        },
        ensure_ascii=False,
    )
    row.remark = str(data.get("remark") or row.remark or "")[:500]
    row.update_by = user.id
    db.flush()
    return row


def _to_float(v: Any, default: float | None) -> float | None:
    if v is None or v == "":
        return default
    f = float(v)
    if f < 0 or f > 100:
        raise BizException(R.GENERIC_PARAM, "评分分值必须在 0~100 之间")
    return round(f, 2)


def scorecard_out(r: SupplierScorecard) -> dict:
    return {
        "id": r.id,
        "customerId": r.customer_id,
        "supplierName": r.supplier_name or "",
        "period": r.period,
        "iqcPassRate": float(r.iqc_pass_rate) if r.iqc_pass_rate is not None else None,
        "onTimeRate": float(r.on_time_rate) if r.on_time_rate is not None else None,
        "overdueCount": r.overdue_count or 0,
        "qualityScore": float(r.quality_score) if r.quality_score is not None else None,
        "deliveryScore": float(r.delivery_score) if r.delivery_score is not None else None,
        "serviceScore": float(r.service_score) if r.service_score is not None else None,
        "totalScore": float(r.total_score) if r.total_score is not None else None,
        "grade": r.grade or "",
        "light": r.light or "",
        "remark": r.remark or "",
        "createTime": r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
    }
