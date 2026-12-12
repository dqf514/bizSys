"""数据维护路由：/admin/maintenance（备份设置/备份管理/一键清空/记录时间修正）。"""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.deps import require_perm
from app.core.exceptions import BizException
from app.core.route import EnvelopeRoute
from app.modules.auth.models import User
from app.modules.finance.models import Invoice, Payment, Settlement
from app.modules.maintenance import scheduler
from app.modules.maintenance import service as svc
from app.modules.maintenance.backup import delete_backup, list_backups, resolve_backup, resolve_files_backup
from app.modules.maintenance.schemas import MaintenanceSettingsIn, PurgeIn, RetimeIn
from app.modules.report.models import Report
from app.modules.settings.service import get_value

logger = logging.getLogger("bizsys.maintenance")

router = APIRouter(prefix="/admin/maintenance", tags=["admin-maintenance"], route_class=EnvelopeRoute)


def _require_step_up(request: Request, user: User) -> None:
    """备份包下载的二次验证（P1-5）。

    `.sql.gz` 里是 `password_hash`、全部业务数据与（加密后的）证件号 —— 拿到一个
    备份包基本等于拿到全站数据。历史上下载只要「查看」权限且**完全不写审计**
    （同文件的 `run_backup` / `remove_backup` 都写了）。
    """
    from app.modules.auth.service import verify_step_up

    verify_step_up(user, request.headers.get("x-step-up-token", ""))


@router.get("/settings")
def get_settings(
    _: User = Depends(require_perm("admin:backup:view")),
    db: Session = Depends(get_db),
):
    return svc.settings_out(db)


@router.put("/settings")
def put_settings(
    body: MaintenanceSettingsIn,
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    out = svc.update_settings(db, body, current.id)
    audit(db, user_id=current.id, module="admin", action="backup_settings_update", detail=out["backup"])
    db.commit()
    scheduler.reschedule(out["backup"]["time"], out["backup"]["enabled"])
    return out


@router.post("/backup/run")
def run_backup(
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    try:
        info = svc.do_backup(db, kind="manual")
    except Exception as exc:  # noqa: BLE001
        # **P1-17**：`mysqldump` 的 stderr 里带 host / user / 库名 / socket 路径，
        # 原样回给客户端等于把数据库连接信息送出去。细节只进日志。
        logger.exception("备份失败（操作人 %s）", current.id)
        raise BizException(R.GENERIC_SYSTEM, "备份失败，请查看服务端日志") from exc
    audit(db, user_id=current.id, module="admin", action="backup_run", detail=info)
    db.commit()
    return info


@router.get("/backups")
def list_backup_files(
    _: User = Depends(require_perm("admin:backup:view")),
    db: Session = Depends(get_db),
):
    try:
        return list_backups(get_value(db, svc.KEY_BACKUP_DIR))
    except ValueError as exc:
        raise BizException(R.GENERIC_PARAM, str(exc)) from exc


@router.get("/backups/{name}/verify")
def verify_backup_file(
    name: str,
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    """重算备份产物的 sha256 并与 `.meta.json` 比对（恢复前 / 恢复后都该跑一次）。

    `maintenance/backup.py::verify_backup` 早已实现（sha256 + 行数基线），但**从未挂成端点**
    —— 管理员只能自己下载 `.meta.json` 手工算哈希。meta 缺失 / 无 sha256（旧备份）时
    返回 `ok=false` 并说明原因，不假装通过。
    """
    from app.modules.maintenance.backup import verify_backup

    try:
        result = verify_backup(name, get_value(db, svc.KEY_BACKUP_DIR))
    except FileNotFoundError:
        raise BizException(R.GENERIC_NOT_FOUND, "备份文件不存在") from None
    except ValueError as exc:
        raise BizException(R.GENERIC_PARAM, str(exc)) from exc
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="backup_verify",
        detail={"name": name, "ok": result.get("ok"), "checks": len(result.get("checks") or [])},
        strict=True,
    )
    db.commit()
    return result


@router.get("/backups/{name}/files/download")
def download_backup_files(
    name: str,
    request: Request,
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    """附件与审计锚点归档下载（**需 manage 权限 + step-up + 审计**）。"""
    _require_step_up(request, current)
    try:
        dest = resolve_files_backup(name, get_value(db, svc.KEY_BACKUP_DIR))
    except FileNotFoundError:
        raise BizException(R.GENERIC_NOT_FOUND, "附件与审计锚点归档不存在") from None
    except ValueError as exc:
        raise BizException(R.GENERIC_PARAM, str(exc)) from exc
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="backup_files_download",
        detail={"name": name},
        strict=True,  # 审计写失败即拒绝下载 —— 不允许「拖走全站数据却没留痕」
    )
    db.commit()
    return FileResponse(dest, media_type="application/gzip", filename=dest.name)


@router.get("/backups/{name}/download")
def download_backup(
    name: str,
    request: Request,
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    """全库转储下载（**需 manage 权限 + step-up + 审计**）。

    历史漏洞（P1-5）：只要 `admin:backup:view`（「查看」）就能下载 `.sql.gz`，
    且**完全不写审计** —— 而同文件的 `run_backup` / `remove_backup` 都写了。
    备份包内含 `password_hash`、全部业务数据与证件号密文。
    """
    _require_step_up(request, current)
    try:
        dest = resolve_backup(name, get_value(db, svc.KEY_BACKUP_DIR))
    except FileNotFoundError:
        raise BizException(R.GENERIC_NOT_FOUND, "备份文件不存在") from None
    except ValueError as exc:
        raise BizException(R.GENERIC_PARAM, str(exc)) from exc
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="backup_download",
        detail={"name": name},
        strict=True,
    )
    db.commit()
    return FileResponse(dest, media_type="application/gzip", filename=name)


@router.delete("/backups/{name}")
def remove_backup(
    name: str,
    current: User = Depends(require_perm("admin:backup:manage")),
    db: Session = Depends(get_db),
):
    try:
        delete_backup(name, get_value(db, svc.KEY_BACKUP_DIR))
    except FileNotFoundError:
        raise BizException(R.GENERIC_NOT_FOUND, "备份文件不存在") from None
    except ValueError as exc:
        raise BizException(R.GENERIC_PARAM, str(exc)) from exc
    audit(db, user_id=current.id, module="admin", action="backup_delete", detail={"name": name})
    db.commit()
    return None


@router.post("/purge/send-code")
def purge_send_code(
    request: Request,
    current: User = Depends(require_perm("admin:maintenance:purge")),
    db: Session = Depends(get_db),
):
    """一键清空前的邮箱确认码（B14）：发到当前管理员登记的邮箱，60 秒冷却、5 分钟有效。

    未登记邮箱直接拒绝（30012）；非生产环境回显 `debugCode` 便于联调。
    """
    return svc.send_purge_code(db, current, client_ip(request))


@router.post("/purge")
def purge(
    body: PurgeIn,
    current: User = Depends(require_perm("admin:maintenance:purge")),
    db: Session = Depends(get_db),
):
    """一键清空测试数据（高危）：密码 + 确认词 + 邮箱确认码校验，执行前自动备份，事务失败整体回滚。"""
    try:
        result = svc.purge(db, current, body.password, body.confirm, body.force_backup_skip, body.email_code)
    except Exception:
        db.rollback()
        raise
    # 清空动作本身的审计凭证（审计表**不参与清空**，这条是清空动作的留痕）
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="maintenance_purge",
        detail=result["counts"],
        strict=True,
    )
    db.commit()
    return result


# ---------------- 记录时间修正（管理员专用，全程留痕） ----------------

# biz_type: (业务名, 模型, 检索字段, {可修正字段: 字段名})
#
# **P1-12 已剔除两类字段**（合规控制点不允许被管理员工具旁路）：
#
# 1. `report.seal_time` —— 它是报告签章签名载荷的 `sealed_at`
#    （`report/service.py` + `core/signature.py::REPORT_SEAL_FIELDS`）。改掉它等于
#    篡改 C2 电子签名的绑定内容：验签会失败，但**没有强制失效标记**，报告表面上
#    仍是「已签章」状态，审计也看不出是被人手工改过。
# 2. `approval_record.at` —— 审批时间线是 C1 审计证据的一部分（谁在什么时候批的）。
#    管理员可以任意改写审批时间 = 审批记录失去证据价值。整类单据已从
#    `_RETIME_TARGETS` 移除（`retime_lookup` / `retime` 都会返回「不支持的业务类型」）。
#
# 剩余可修正的字段都只是**业务登记时间**（创建 / 登记时间），不影响任何密码学绑定
# 或合规时间线。
_RETIME_TARGETS = {
    "report": ("报告", Report, "report_no", {"create_time": "创建时间"}),
    "settlement": ("结算单", Settlement, "settlement_no", {"create_time": "登记时间"}),
    "invoice": ("发票", Invoice, "invoice_no", {"create_time": "登记时间"}),
    "payment": ("到账", Payment, "payment_no", {"create_time": "登记时间"}),
}


def _retime_target(biz_type: str):
    target = _RETIME_TARGETS.get(biz_type)
    if not target:
        if biz_type == "approval_record":
            raise BizException(
                R.GENERIC_PARAM,
                "审批记录时间线属合规证据，已禁止修正（P1-12）",
            )
        raise BizException(R.GENERIC_PARAM, f"不支持的业务类型：{biz_type}")
    return target


def _fmt_dt(v: datetime | None) -> str:
    return v.strftime("%Y-%m-%d %H:%M:%S") if v else ""


@router.get("/retime/lookup")
def retime_lookup(
    biz_type: str = Query(..., alias="bizType"),
    key: str = Query(..., min_length=1, max_length=64),
    _: User = Depends(require_perm("admin:maintenance:retime")),
    db: Session = Depends(get_db),
):
    """按单号/ID 检索单据，返回可修正的时间字段及当前值。"""
    biz_label, model, key_col, fields = _retime_target(biz_type)
    obj = db.scalar(select(model).where(getattr(model, key_col) == key.strip(), model.deleted == 0))
    if not obj:
        raise BizException(R.GENERIC_NOT_FOUND, f"{biz_label}不存在：{key}")
    return {
        "bizType": biz_type,
        "id": obj.id,
        "label": f"{biz_label} {key.strip()}",
        "fields": [
            {"field": f, "fieldLabel": label, "value": _fmt_dt(getattr(obj, f))} for f, label in fields.items()
        ],
    }


@router.post("/retime")
def retime(
    body: RetimeIn,
    current: User = Depends(require_perm("admin:maintenance:retime")),
    db: Session = Depends(get_db),
):
    """修正单据时间字段（服务器本地时区）；审计留痕含原值/新值/修改人/原因。"""
    biz_label, model, _key_col, fields = _retime_target(body.biz_type)
    if body.field not in fields:
        if body.biz_type == "report" and body.field == "seal_time":
            raise BizException(
                R.GENERIC_PARAM,
                "签章时间属电子签名绑定内容，已禁止修正（P1-12）",
            )
        raise BizException(R.GENERIC_PARAM, f"{biz_label}不支持修正字段：{body.field}")
    obj = db.get(model, body.id)
    if not obj or obj.deleted:
        raise BizException(R.GENERIC_NOT_FOUND)
    old = getattr(obj, body.field)
    new = datetime.strptime(body.value, "%Y-%m-%d %H:%M:%S")
    setattr(obj, body.field, new)
    obj.update_by = current.id
    obj.update_time = datetime.now()
    audit(
        db,
        user_id=current.id,
        module="admin",
        action="maintenance_retime",
        biz_type=body.biz_type,
        biz_id=obj.id,
        detail={
            "field": body.field,
            "fieldLabel": fields[body.field],
            "old": _fmt_dt(old),
            "new": body.value,
            "reason": body.reason,
        },
    )
    db.commit()
    return {"id": obj.id, "field": body.field, "value": body.value}
