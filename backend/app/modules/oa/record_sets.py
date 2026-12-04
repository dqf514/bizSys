"""TPCworkflow 控件配置表：公司级/个人级数据与表单回填数据源。"""

import json
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.exceptions import BizException
from app.modules.auth.models import User
from app.modules.oa.models import OaRecord, OaRecordSet
from app.modules.oa.schemas import RecordSetIn, RecordValueIn


def _columns(raw: list[dict]) -> list[dict]:
    result = []
    keys = set()
    for index, item in enumerate(raw[:30]):
        key = str(item.get("key") or "").strip()
        label = str(item.get("label") or "").strip()
        if not key or not label or not key.replace("_", "a").isalnum() or key in keys:
            raise BizException(R.OA_SCHEMA_INVALID, "配置表列标识不能为空、重复或含特殊字符")
        keys.add(key)
        span = item.get("span", 12)
        try:
            span = max(6, min(24, int(span)))
        except (TypeError, ValueError):
            span = 12
        result.append({"key": key, "label": label[:64], "span": span - span % 2, "sort": index})
    if not result:
        raise BizException(R.OA_SCHEMA_INVALID, "控件配置表至少需要一列")
    return result


def list_record_sets(db: Session) -> list[dict]:
    rows = db.scalars(
        select(OaRecordSet).where(OaRecordSet.deleted == 0, OaRecordSet.status == "enabled").order_by(OaRecordSet.name)
    ).all()
    return [
        {
            "id": row.id,
            "key": row.key,
            "name": row.name,
            "columns": json.loads(row.columns_json or "[]"),
            "dataScope": row.data_scope,
            "status": row.status,
        }
        for row in rows
    ]


def create_record_set(db: Session, body: RecordSetIn, user: User) -> dict:
    if db.scalar(select(OaRecordSet.id).where(OaRecordSet.key == body.key, OaRecordSet.deleted == 0)):
        raise BizException(R.OA_FORM_CONFLICT, f"配置表标识已存在：{body.key}")
    row = OaRecordSet(
        key=body.key,
        name=body.name,
        columns_json=json.dumps(_columns(body.columns), ensure_ascii=False),
        data_scope=body.data_scope,
        status=body.status,
        create_by=user.id,
    )
    db.add(row)
    db.flush()
    return next(item for item in list_record_sets(db) if item["id"] == row.id) if row.status == "enabled" else {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "columns": _columns(body.columns),
        "dataScope": row.data_scope,
        "status": row.status,
    }


def update_record_set(db: Session, set_id: int, body: RecordSetIn, user: User) -> dict:
    row = db.get(OaRecordSet, set_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    duplicate = db.scalar(
        select(OaRecordSet.id).where(OaRecordSet.key == body.key, OaRecordSet.id != set_id, OaRecordSet.deleted == 0)
    )
    if duplicate:
        raise BizException(R.OA_FORM_CONFLICT, f"配置表标识已存在：{body.key}")
    row.key = body.key
    row.name = body.name
    row.columns_json = json.dumps(_columns(body.columns), ensure_ascii=False)
    row.data_scope = body.data_scope
    row.status = body.status
    row.update_by = user.id
    db.flush()
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "columns": json.loads(row.columns_json),
        "dataScope": row.data_scope,
        "status": row.status,
    }


def delete_record_set(db: Session, set_id: int, user: User) -> None:
    """删除配置表 —— 走 `recycle.soft_delete`（B11「所有删除动作都有回收体系」）。

    `oa_record_set` 的唯一键是 `(key, deleted)`，写 1 会让同一 key 的第二条软删行撞键，
    所以 `recycle.py::DELETED_AS_ID_TABLES` 已登记该表：软删写 `deleted = obj.id`。
    旧实现裸写 `row.deleted = row.id` 且**不登记回收站** → 不可恢复、审计上也没有删除人。
    """
    from app.common import recycle

    row = db.get(OaRecordSet, set_id)
    if not row or row.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    recycle.soft_delete(db, OaRecordSet, row, user=user, module="oa", resource="OaRecordSet")
    row.update_by = user.id


def _set_by_key(db: Session, key: str) -> OaRecordSet:
    row = db.scalar(select(OaRecordSet).where(OaRecordSet.key == key, OaRecordSet.deleted == 0))
    if not row or row.status != "enabled":
        raise BizException(R.GENERIC_NOT_FOUND, "控件配置表不存在或已停用")
    return row


def _record_out(row: OaRecord, columns: list[dict]) -> dict:
    data = json.loads(row.data_json or "{}")
    label_key = columns[0]["key"] if columns else ""
    return {
        "id": row.id,
        "rowCode": row.row_code,
        "data": data,
        "label": str(data.get(label_key) or row.row_code),
        "source": "personal" if row.owner_user_id else "company",
        "sort": row.sort,
    }


def record_set_payload(db: Session, key: str, user: User, include_company: bool, include_personal: bool) -> dict:
    row = _set_by_key(db, key)
    if row.data_scope == "company":
        include_company, include_personal = True, False
    elif row.data_scope == "personal":
        include_company, include_personal = False, True
    clauses = []
    if include_company:
        clauses.append(OaRecord.owner_user_id.is_(None))
    if include_personal:
        clauses.append(OaRecord.owner_user_id == user.id)
    records = []
    if clauses:
        records = db.scalars(
            select(OaRecord)
            .where(OaRecord.set_id == row.id, OaRecord.deleted == 0, OaRecord.is_active == 1, or_(*clauses))
            .order_by(OaRecord.sort, OaRecord.id)
        ).all()
    columns = json.loads(row.columns_json or "[]")
    return {
        "key": row.key,
        "name": row.name,
        "dataScope": row.data_scope,
        "columns": columns,
        "records": [_record_out(record, columns) for record in records],
    }


def save_record(db: Session, key: str, body: RecordValueIn, user: User, company: bool = False) -> dict:
    row = _set_by_key(db, key)
    if company and row.data_scope == "personal":
        raise BizException(R.AUTH_FORBIDDEN, "个人配置表不能写入公司级数据", http_status=403)
    if not company and row.data_scope == "company":
        raise BizException(R.AUTH_FORBIDDEN, "公司配置表只能由管理员维护", http_status=403)
    columns = json.loads(row.columns_json or "[]")
    data = {c["key"]: body.data.get(c["key"], "") for c in columns}
    if not any(str(value).strip() for value in data.values()):
        raise BizException(R.GENERIC_PARAM, "配置表记录不能为空")
    owner_id = None if company else user.id
    row_code = body.row_code or f"u{user.id}_{uuid.uuid4().hex[:10]}"
    stmt = select(OaRecord).where(OaRecord.set_id == row.id, OaRecord.deleted == 0)
    if owner_id is None:
        stmt = stmt.where(OaRecord.owner_user_id.is_(None))
    else:
        stmt = stmt.where(OaRecord.owner_user_id == owner_id)
    record = db.scalar(stmt.where(OaRecord.row_code == row_code))
    if record is None:
        record = OaRecord(set_id=row.id, owner_user_id=owner_id, row_code=row_code, create_by=user.id)
        db.add(record)
    record.data_json = json.dumps(data, ensure_ascii=False)
    record.is_active = 1
    record.update_by = user.id
    db.flush()
    return _record_out(record, columns)


def delete_record(db: Session, record_id: int, user: User, admin: bool = False) -> None:
    """删除配置记录 —— 走 `recycle.soft_delete`（旧实现裸写 `deleted = 1`，不进回收站）。"""
    from app.common import recycle

    record = db.get(OaRecord, record_id)
    if not record or record.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    if not admin and record.owner_user_id != user.id:
        raise BizException(R.AUTH_FORBIDDEN, "只能删除本人的配置记录", http_status=403)
    recycle.soft_delete(db, OaRecord, record, user=user, module="oa", resource="OaRecord")
    record.update_by = user.id


def sync_personal_records(db: Session, fields, data: dict, user: User) -> None:
    """提交后把填写的配置表值沉淀到个人记录，与 TPCworkflow 一致。"""
    def sync_field(field, value):
        if field.type != "record_set" or not isinstance(value, dict) or not isinstance(value.get("data"), dict):
            return
        code = str(field.props.get("recordSetCode") or "")
        if not code:
            return
        record_set = db.scalar(select(OaRecordSet).where(OaRecordSet.key == code, OaRecordSet.deleted == 0))
        if not record_set or record_set.data_scope == "company":
            return
        save_record(
            db,
            code,
            RecordValueIn(data=value["data"], row_code=str(value.get("rowCode") or "")),
            user,
        )

    for field in fields:
        if not field.key:
            continue
        sync_field(field, data.get(field.key))
        if field.type == "table":
            for row in data.get(field.key) or []:
                if not isinstance(row, dict):
                    continue
                for column in field.columns:
                    sync_field(column, row.get(column.key))
