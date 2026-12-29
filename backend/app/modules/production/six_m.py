"""人机料法环测六维资源校核（G-03 六维扩展）。

返回结构清晰区分 `pass / warn / fail / unknown`：
未配置参数、纯文本方法未绑定受控文件、未指定具体仪器等场景一律 `unknown`（待确认），
绝不把「未采数」显示成「已满足」（遵守 v6 保守默认与 G-03-T04 验收用例）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.asset.equipment_models import Equipment
from app.modules.asset.metrology_models import MetrologyInstrument
from app.modules.asset.models import Item
from app.modules.hr import authorization as hr_auth
from app.modules.quality.models import ControlledDoc
from app.modules.task.models import Task, TaskAssignment

DIMENSION_LABELS = {
    "man": "人 Man",
    "machine": "机 Machine",
    "material": "料 Material",
    "method": "法 Method",
    "env": "环 Environment",
    "measure": "测 Measurement",
}
_RANK = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}


def _overall(statuses: list[str]) -> str:
    if not statuses:
        return "unknown"
    return max(statuses, key=lambda s: _RANK.get(s, 2))


def check_task_six_m(
    db: Session,
    task: Task,
    *,
    plan_start: datetime | None = None,
    plan_end: datetime | None = None,
) -> dict[str, Any]:
    rows = list(
        db.scalars(select(TaskAssignment).where(TaskAssignment.task_id == task.id, TaskAssignment.deleted == 0)).all()
    )
    dims: list[dict[str, Any]] = []
    end_d = (plan_end.date() if isinstance(plan_end, datetime) else None) or task.plan_finish_date or date.today()

    # 人 Man
    man_checks: list[dict[str, str]] = []
    uids = sorted(
        {int(r.ref_id) for r in rows if r.dimension == "person" and r.ref_id}
        | ({int(task.owner_id)} if task.owner_id else set())
    )
    methods = sorted({i.std for i in (task.items or []) if not i.deleted and i.std})
    from app.modules.auth.models import User

    for uid in uids:
        u = db.get(User, uid)
        name = (u.name or u.username) if u else f"人员#{uid}"
        try:
            hr_auth.assert_authorized(db, u, auth_type=hr_auth.AUTH_TYPE_TEST_ITEM, methods=methods, label=name)
            man_checks.append({"name": f"上岗资质：{name}", "status": "pass", "reason": "具备对应授权"})
        except Exception as exc:  # noqa: BLE001
            man_checks.append(
                {"name": f"上岗资质：{name}", "status": "fail", "reason": str(getattr(exc, "message", exc))[:150]}
            )
    if not uids:
        man_checks.append(
            {
                "name": "任务负责人",
                "status": "fail" if not task.owner_id else "pass",
                "reason": "未指定任务负责人" if not task.owner_id else "",
            }
        )
    dims.append(_dim_block("man", man_checks))

    # 机 Machine（设备时段/状态校核）
    machine_checks: list[dict[str, str]] = []
    eq_rows = [r for r in rows if r.dimension == "equipment" and r.ref_id]
    for r in eq_rows:
        eq = db.get(Equipment, int(r.ref_id))
        if not eq or eq.deleted or eq.status == "scrapped":
            machine_checks.append(
                {"name": r.resource_name or f"设备#{r.ref_id}", "status": "fail", "reason": "设备不存在或已报废"}
            )
        elif eq.status in ("fault", "maintenance"):
            machine_checks.append(
                {
                    "name": eq.name,
                    "status": "warn",
                    "reason": f"设备当前状态为 {eq.status}（故障/维护中），请确认计划时段可用",
                }
            )
        else:
            machine_checks.append({"name": eq.name, "status": "pass", "reason": f"设备状态 {eq.status}"})
    if not machine_checks:
        machine_checks.append({"name": "设备需求", "status": "unknown", "reason": "任务未指定具体加工/试验设备"})
    dims.append(_dim_block("machine", machine_checks))

    # 料 Material（复用物料预留统一口径）
    from app.modules.mes import kitting_service as ks

    mat_map: dict[int, tuple[float, str]] = {}
    for r in rows:
        if r.dimension == "material" and r.ref_id:
            iid = int(r.ref_id)
            prev = mat_map.get(iid, (0.0, r.unit or ""))
            mat_map[iid] = (prev[0] + float(r.qty or 0), r.unit or prev[1])
    material_checks: list[dict[str, str]] = []
    for iid, (need, unit) in mat_map.items():
        it = db.get(Item, iid)
        avail = ks.task_available_material(db, iid, task.id)
        ok = avail + 1e-6 >= need
        material_checks.append(
            {
                "name": f"{it.name if it else iid}（需 {need:g}{unit}）",
                "status": "pass" if ok else "fail",
                "reason": f"本任务可动用 {avail:g}{it.unit if it else unit}" if not ok else "",
            }
        )
    if not material_checks:
        material_checks.append({"name": "物料需求", "status": "pass", "reason": "未登记物料需求（视为无强制物料）"})
    dims.append(_dim_block("material", material_checks))

    # 法 Method（doc_id → 受控文件；纯文本 → unknown）
    method_checks: list[dict[str, str]] = []
    for r in rows:
        if r.dimension == "method":
            doc_id = getattr(r, "doc_id", None)
            if doc_id:
                doc = db.get(ControlledDoc, doc_id)
                if (
                    doc
                    and not doc.deleted
                    and doc.status == "approved"
                    and not (doc.expire_date and doc.expire_date < end_d)
                ):
                    method_checks.append(
                        {
                            "name": doc.doc_name or r.resource_name or "",
                            "status": "pass",
                            "reason": f"受控文件现行有效（{doc.doc_no}）",
                        }
                    )
                else:
                    method_checks.append(
                        {
                            "name": r.resource_name or f"文件#{doc_id}",
                            "status": "fail",
                            "reason": "关联受控文件未批准或已过有效期",
                        }
                    )
            elif (r.resource_name or "").strip():
                method_checks.append(
                    {
                        "name": r.resource_name.strip(),
                        "status": "unknown",
                        "reason": "纯文本方法未绑定受控文件版本，需人工核对",
                    }
                )
    if not method_checks:
        method_checks.append({"name": "作业方法/标准", "status": "unknown", "reason": "未指定方法文件"})
    dims.append(_dim_block("method", method_checks))

    # 环 Environment（env_zone → 近期环境监测）
    env_checks: list[dict[str, str]] = []
    from app.modules.ehs.models import EnvRecord

    for r in rows:
        if r.dimension == "env":
            z = (getattr(r, "env_zone", "") or "").strip()
            if z:
                latest = db.scalar(
                    select(EnvRecord)
                    .where(EnvRecord.zone == z, EnvRecord.deleted == 0)
                    .order_by(EnvRecord.id.desc())
                    .limit(1)
                )
                if latest is None:
                    env_checks.append({"name": f"区域 {z}", "status": "unknown", "reason": "暂无该区域环境监测数据"})
                elif latest.result == "abnormal":
                    env_checks.append(
                        {"name": f"区域 {z}", "status": "fail", "reason": f"最近环境监测异常（{latest.record_date}）"}
                    )
                else:
                    env_checks.append(
                        {"name": f"区域 {z}", "status": "pass", "reason": f"最近监测正常（{latest.record_date}）"}
                    )
            elif (r.resource_name or "").strip():
                env_checks.append(
                    {"name": r.resource_name, "status": "unknown", "reason": "未绑定监测区域编码，无法自动核对阈值"}
                )
    if not env_checks:
        env_checks.append({"name": "环境条件", "status": "unknown", "reason": "未配置环境区域与监测阈值，未做自动判定"})
    dims.append(_dim_block("env", env_checks))

    # 测 Measurement（instrument_id → 器具有效期与状态）
    measure_checks: list[dict[str, str]] = []
    inst_ids = sorted({int(getattr(r, "instrument_id", None)) for r in rows if getattr(r, "instrument_id", None)})
    for iid in inst_ids:
        inst = db.get(MetrologyInstrument, iid)
        if not inst or inst.deleted:
            measure_checks.append({"name": f"器具#{iid}", "status": "fail", "reason": "器具不存在"})
            continue
        bad = []
        if inst.status not in ("qualified", "limited"):
            bad.append(f"计量状态 {inst.status}")
        if not inst.next_date or inst.next_date < end_d:
            bad.append(f"有效期 {inst.next_date or '未登记'} 不覆盖计划完成日 {end_d}")
        measure_checks.append(
            {
                "name": f"{inst.instrument_name}（{inst.instrument_no}）",
                "status": "fail" if bad else "pass",
                "reason": "；".join(bad),
            }
        )
    if not measure_checks:
        measure_checks.append(
            {"name": "测量仪器/器具", "status": "unknown", "reason": "未指定具体测量器具，未做计量有效期校核"}
        )
    dims.append(_dim_block("measure", measure_checks))

    overall = _overall([d["status"] for d in dims])
    return {
        "taskId": task.id,
        "taskNo": task.task_no or "",
        "taskName": task.task_name or "",
        "centerBlock": task.biz_block or "",
        "overall": overall,
        "dimensions": dims,
    }


def _dim_block(key: str, checks: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "key": key,
        "label": DIMENSION_LABELS[key],
        "status": _overall([c["status"] for c in checks]),
        "checks": checks,
    }
