"""MES 执行域的流转守卫（模型中心 0.36.0）。

守卫签名 `(db, obj, user, values) -> 拦截原因 | None`（见 `common/transitions.py`）。

`ast_calibration`（旧计量校准台账，0.48.0 起**只读归档**）与 `ast_metrology_instrument`
（器具台账）的校准守卫**都保留降级**：表不存在 / 列漂移时按「无校准数据」放行 ——
与 `production/capacity_router.py` 读 `ast_equipment` 的 SAVEPOINT 降级同口径。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.modules.modelcenter.refs import table_exists

#: 首件判定里算「已判定」的取值（空 / pending 都算未判定）
_JUDGED = ("pass", "fail")


def calibration_valid(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """机台的计量已超期则禁止开工 / 复工 / 解冻。

    0.45.0 起**先查计量器具台账** `ast_metrology_instrument`（`resource_code = machine_id`，
    `next_date < 今天` 且状态为合格 / 准用 / 停用）；该机台**没有器具行**（或新表尚未落地）时
    回落旧 `ast_calibration`。

    0.48.0 起旧表已是**只读归档**（不再有写入口），但回落**刻意保留**：
    迁移只回填了 `deleted = 0` 且 `asset_no` 非空的行，被整组跳过的机台在旧表里仍有有效证书。
    删掉回落等于对这部分机台**放开超期开工**（fail-open），与本仓合规闸门一律 fail-closed 的口径相反；
    回落只读不写，不构成第二份真相源。

    **按 `next_date < 今天` 读时判定**：有效期不落库（`status` 是计量结论，不是「是否到期」）。
    """
    machine = str(getattr(obj, "machine_id", "") or "").strip()
    if not machine:
        return None

    if table_exists(db, "ast_metrology_instrument"):
        try:
            row = db.execute(
                sa.text(
                    "SELECT 1 FROM ast_metrology_instrument "
                    "WHERE resource_code = :m AND deleted = 0 "
                    "AND status IN ('qualified','limited','stopped') "
                    "AND next_date IS NOT NULL AND next_date < :today LIMIT 1"
                ),
                {"m": machine, "today": date.today()},
            ).first()
            if row is not None:
                return f"设备 {machine} 的计量已超期，禁止开工；请先送检"
            exists = db.execute(
                sa.text(
                    "SELECT 1 FROM ast_metrology_instrument "
                    "WHERE resource_code = :m AND deleted = 0 LIMIT 1"
                ),
                {"m": machine},
            ).first()
            if exists is not None:
                return None  # 有器具台账且未超期 → 不再回落旧表
        except Exception:  # noqa: BLE001 —— 列漂移时继续尝试旧表，不让开工 500
            pass

    if not table_exists(db, "ast_calibration"):
        return None
    try:
        row = db.execute(
            sa.text(
                "SELECT 1 FROM ast_calibration "
                "WHERE asset_no = :m AND status = 'active' AND deleted = 0 "
                "AND valid_until IS NOT NULL AND valid_until < :today LIMIT 1"
            ),
            {"m": machine, "today": date.today()},
        ).first()
    except Exception:  # noqa: BLE001
        return None
    if row is not None:
        return f"设备 {machine} 的计量已超期，禁止开工；请先送检"
    return None


def first_piece_judged(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """首件未判定禁止完工（超规格增强，已拍板）。

    **只看已存储的行**：首件判定不在完工边的 `need` 里，`apply_transition` 不会把请求
    `values` 里的非 `need` 字段写回对象 —— 放行一个「只在请求里带、库里没落」的判定
    等于没判定。要判定就先走编辑接口落库，再完工。
    """
    if str(getattr(obj, "first_piece_result", "") or "") not in _JUDGED:
        return "首件检验尚未判定（合格 / 不合格），不能完工；请先完成首件判定"
    return None


def spray_permit_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """喷涂放行单必须是「通过」——`need` 只保证填了，这里保证填的是通过。

    `spray_permit` 在这条边的 `need` 里，`apply_transition` 已把请求值归一进 `values`
    并会写回对象，所以这里看 `values` 优先。
    """
    value = values.get("spray_permit", getattr(obj, "spray_permit", ""))
    if str(value or "") != "pass":
        return "喷涂放行未通过，不能开始喷涂"
    return None


def iqc_passed(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """外协未检先验硬闸门（FB202612150013）。

    `accept` 边原来只有 `need=iqc_result` 非空校验——而「待检」也是 `iqc_result` 的合法
    选项，且没有任何代码回查真实检验单：OS-VW33-01 在 IQC 仍「待检」时就被验收并入账
    18,500 成本。这里按外协单号反查 `qms_inspection`（回厂联动创建的来料检验草稿，
    `source_type='outsourcing' + source_no=单号`）：

    - 提交的验收结论是「待检」→ 拦；
    - 查不到检验单 → 拦（未建检不得验收）；
    - 检验单未判定 → 拦；
    - 判定 `pass`，或 `fail` 且处置为 `concession`（让步接收本身就是一种验收，
      NCR 由 E09 联动自动建单跟踪）→ 放行；
    - 判定 `fail` 且处置为退货/报废等 → 拦（走不合格品流程）。

    `qms_inspection` 表不存在（质量域未落地）时降级放行——与校准守卫同口径。
    """
    submitted = str(values.get("iqc_result", getattr(obj, "iqc_result", "")) or "")
    if submitted == "pending":
        return "验收结论不能是「待检」；请先完成来料检验判定"
    order_no = str(getattr(obj, "order_no", "") or "").strip()
    if not order_no or not table_exists(db, "qms_inspection"):
        return None
    try:
        row = db.execute(
            sa.text(
                "SELECT status, result, nc_handling FROM qms_inspection "
                "WHERE source_type = 'outsourcing' AND source_no = :no AND deleted = 0 "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"no": order_no},
        ).first()
    except Exception:  # noqa: BLE001 —— 列漂移时降级，不让验收 500
        return None
    if row is None:
        return f"未找到对应来料检验单（外协 {order_no}）；未检先验被禁止，请先回厂建检并判定"
    status, result, handling = (str(row[0] or ""), str(row[1] or ""), str(row[2] or ""))
    if status != "judged":
        return "来料检验尚未判定，未检先验被禁止；请先完成检验判定"
    if result == "pass":
        return None
    if result == "fail" and handling == "concession":
        return None  # 让步接收：按让步口径验收入账（NCR 已由 E09 自动建单）
    return f"来料检验判定为「不合格」（处置：{handling or '未填'}），不能验收；请按不合格品流程处置"


def kitting_no_shortage(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """缺件清单未清空不得确认齐套（FB202612150013）。

    KT-26-0001 状态「齐套」而缺件清单写着缺 2 把球头铣刀——`confirm` 边原来只有权限码，
    `shortage_list` 与 `status` 零约束。齐套是开料/派工的放行依据，清单与状态必须一致；
    确有问题先走「标记缺件」边回 shortage 解决后再确认。
    """
    # 0.104.0 起：若已有明细行则以自动核算明细为准（通用 transition 边同样安全受控）
    if table_exists(db, "mes_kitting_line"):
        from app.modules.mes.models import KittingLine

        lines = list(
            db.scalars(
                sa.select(KittingLine).where(KittingLine.kitting_id == obj.id, KittingLine.deleted == 0)
            ).all()
        )
        if lines:
            fails = [x for x in lines if x.check_result == "fail"]
            if fails:
                names = "、".join(x.ref_name for x in fails[:4])
                return f"仍有 {len(fails)} 项物料/资源不满足齐套条件（{names}），不能确认齐套"
            unknowns = [x for x in lines if x.check_result == "unknown"]
            if unknowns and not values.get("acknowledgeUnknown") and not values.get("acknowledge_unknown"):
                return f"存在 {len(unknowns)} 项未配置/待核条件，请走齐套确认弹窗勾选知情确认后解锁"
            return None
    shortage = str(values.get("shortage_list", getattr(obj, "shortage_list", "")) or "").strip()
    if shortage:
        return "缺件清单未清空，不能确认齐套；请先解决缺件（或标记缺件后走采购/领用）"
    return None


def work_order_start_guard(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """工单开工复合守卫：机台计量校核 + 可选齐套解锁门禁 + 可选安全许可联锁（开关控制，默认仅原计量门禁）。"""
    block = calibration_valid(db, obj, user, values)
    if block:
        return block

    from app.modules.settings import service as settings_svc

    if settings_svc.flag(db, "mes.workorder.require_kitting", False) and table_exists(db, "mes_kitting"):
        from sqlalchemy import or_

        from app.modules.mes.models import Kitting

        conds = []
        tid = getattr(obj, "task_id", None)
        pno = getattr(obj, "project_no", "") or ""
        if tid:
            conds.append(Kitting.task_id == int(tid))
        if pno:
            conds.append(Kitting.project_no == pno)
        if conds:
            stmt = sa.select(Kitting).where(or_(*conds), Kitting.deleted == 0).limit(10)
            kits = list(db.scalars(stmt).all())
            if kits and not any(k.status == "ready" for k in kits):
                return "关联齐套单尚未确认解锁，不能开工（请先完成齐套人工确认）"

    if settings_svc.flag(db, "safety.clearance_gate_enabled", False):
        from app.modules.safety import clearance

        zone = str(values.get("env_zone", "") or "")
        permit_key = str(values.get("permitKey", "") or "")
        if zone or permit_key:
            res = clearance.check_operation_clearance(
                db, zone=zone, permit_key=permit_key, check_hazard=bool(zone), check_permit=bool(permit_key)
            )
            if res["status"] == "fail":
                return "；".join(i["reason"] for i in res["items"] if i["status"] == "fail")
    return None


def outsourcing_supplier_admit_guard(db: Session, obj: Any, user: Any, values: Mapping[str, Any]) -> str | None:
    """外协投产边供应商准入与技术评审守卫（B-20 分层，默认开关关闭不阻断）。"""
    from app.modules.mes import outsourcing_ext

    return outsourcing_ext.supplier_admit_start_guard(db, obj)
