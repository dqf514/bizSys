"""跨域引用校验（模型中心 0.36.0 起）—— 只读、不 commit。

规格来源把「引用」分成三类，这里统一成两种：

- **硬引用**（`RefKind`）：目标必须存在且不在阻断状态（项目 / 零件 / 数模资产 / 供应商 /
  人员 / 排程方案 / 刀具 / 油泥批次 / 工单 / 工装 / 受控文件 / 平台 / 设备 / 不合格单）。
- **软引用**（`check_soft_ref`）：只校验长度 ≤ 60 且无首尾空格（机台 / 工位 / 工艺路线号 …）。
  这类字段在规格里本就是「手敲文本」，本仓**不**把它们升级成外键。

**不建 DB 外键**：跨域引用（mes → asset / auth / project）加外键会把回收站的彻底删除与
「一键清空」的删除顺序绑死（`ast_equipment` 在 `_PURGE_TABLES` 里排在 `task_assignment` 之前
就是先例）。存在性一律由**写入时校验**保证。

**降级**：`probe=True` 的引用指向后续批次才落地的表 —— 表不存在时按「纯文本」放行，
表落地后自动变成硬引用，与 `production/capacity_router.py` 的 SAVEPOINT 降级同口径
（不因为另一批次的表没上线而 500）。0.37.0 起工装 / 受控文件已落地，不再需要 `probe`。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.exceptions import BizException

logger = logging.getLogger("bizsys.modelcenter.refs")

#: 软引用的最大长度（规格口径：长度 ≤ 60 且无首尾空格）
SOFT_REF_MAX_LEN = 60


@dataclass(frozen=True)
class RefKind:
    """一类硬引用。

    Attributes:
        code: 引用类型码（字段规格里用）。
        label: 中文名（报错文案用）。
        table: 物理表名。
        key_col: 业务键列名（不是自增 id —— 引用一律用业务编码）。
        status_col: 状态列名。
        blocked: 阻断状态（处于这些状态的目标不可被引用）。
        where: 附加 SQL 谓词（如供应商必须是 `partner_type IN (supplier,both)`）。
        probe: 目标表可能尚未落地（后续批次），查不到表时降级为纯文本。
    """

    code: str
    label: str
    table: str
    key_col: str
    status_col: str = "status"
    blocked: tuple[str, ...] = ()
    where: str = ""
    probe: bool = False
    #: 附加关键词搜索列（0.62.0）：候选下拉按该列模糊匹配（如 task_id 按 task_no 搜）
    search_col: str = ""


KINDS: dict[str, RefKind] = {
    "project": RefKind("project", "项目", "prj_project", "project_no", blocked=("cancelled", "closed")),
    # 「按 id 引用项目」的例外口径（FB202612160008）：发运单等表的 project_id 列存的是
    # **自增 id**（历史结构），候选下拉必须回传 id 才能写回。与 "project"（业务编码）并存，
    # 新表一律用业务编码引用；状态阻断口径与 "project" 一致。
    "project_id": RefKind("project_id", "项目", "prj_project", "id", blocked=("cancelled", "closed")),
    "part": RefKind("part", "零件", "ast_item", "code"),
    "asset": RefKind("asset", "数模资产", "das_asset_file", "asset_id", blocked=("void",)),
    "supplier": RefKind(
        "supplier",
        "供应商",
        "crm_customer",
        "customer_no",
        blocked=("disabled",),
        where="partner_type IN ('supplier','both')",
    ),
    "person": RefKind("person", "人员", "sys_user", "username", blocked=("disabled",)),
    "plan": RefKind("plan", "排程方案", "prd_plan", "plan_no"),
    "tool": RefKind("tool", "刀具", "ast_tool", "tool_no", blocked=("scrapped",)),
    "clay_batch": RefKind("clay_batch", "油泥批次", "mes_clay_batch", "clay_batch_no", blocked=("frozen",)),
    "work_order": RefKind("work_order", "工单", "mes_work_order", "work_order_no", blocked=("frozen",)),
    # 0.37.0 落地的表（S4）：工装 / 受控文件 / 平台 / 设备 / 不合格单
    "fixture": RefKind("fixture", "工装", "ast_fixture", "fixture_no", blocked=("scrapped",)),
    "doc": RefKind("doc", "受控文件", "qms_controlled_doc", "doc_no", blocked=("void",)),
    "plate": RefKind("plate", "铸铁平台", "ast_plate_log", "plate_no", blocked=("disabled",)),
    "equipment": RefKind("equipment", "设备", "ast_equipment", "equipment_no", blocked=("scrapped",)),
    "ncr": RefKind("ncr", "不合格单", "qms_nonconformity", "ncr_no"),
    # 0.45.0 计量与校准：资源注册表 / 器具 / 机构（B1 阶段资源编码取 legacy_code）
    "resource": RefKind("resource", "资源", "ast_resource", "legacy_code", blocked=("scrapped",)),
    "metrology_instrument": RefKind("metrology_instrument", "计量器具", "ast_metrology_instrument", "instrument_no"),
    "metrology_agency": RefKind(
        "metrology_agency", "计量机构", "ast_metrology_agency", "code", blocked=("disabled",)
    ),
    "check_template": RefKind(
        "check_template", "期间核查模板", "ast_check_template", "template_no", blocked=("disabled",)
    ),
    "crm_batch": RefKind(
        "crm_batch", "标准物质批次", "ast_crm_batch", "batch_no", blocked=("expired", "disabled")
    ),
    # 0.62.0 制造域追溯链（FB202612170001 P1-1）：工单/油泥批次/变更/检验单的 task_id 列
    # 存 **task_task.id 自增主键**（任务编号提交才发放、草稿为空，ID 才是稳定关联键；
    # 同 "project_id" 的按 id 引用口径）。已停止的任务不可被新单据引用。
    "task_id": RefKind("task_id", "任务", "task_task", "id", blocked=("stopped",), search_col="task_no"),
}


def _has_table(db: Session, table: str) -> bool:
    """表是否存在（按 session 缓存，避免同一请求里反复探）。"""
    cache = db.info.setdefault("mc_known_tables", {})
    if table not in cache:
        try:
            cache[table] = bool(sa.inspect(db.get_bind()).has_table(table))
        except Exception:  # noqa: BLE001 —— 探测失败按「表不存在」降级，绝不让写入 500
            cache[table] = False
    return bool(cache[table])


def _statuses(db: Session, kind: RefKind, value: str) -> list[str] | None:
    """目标行的状态集合；`None` = 表未落地（调用方降级为纯文本）。"""
    if kind.probe and not _has_table(db, kind.table):
        return None
    sql = f"SELECT {kind.status_col} FROM {kind.table} WHERE {kind.key_col} = :v AND deleted = 0"
    if kind.where:
        sql += f" AND {kind.where}"
    try:
        rows = db.execute(sa.text(sql), {"v": value}).all()
    except Exception:  # noqa: BLE001 —— 存量库列漂移时降级放行，写入不因探针失败而 500
        return None
    return [str(r[0] or "") for r in rows]


def check_ref(db: Session, kind_code: str, value: str, *, code: int, field_label: str) -> None:
    """硬引用校验：目标必须存在且不在阻断状态。空值跳过（必填由字段规格管）。"""
    value = (value or "").strip()
    if not value:
        return
    kind = KINDS.get(kind_code)
    if kind is None:  # 拼错的引用类型是开发期错误，直接炸
        raise ValueError(f"未登记的引用类型：{kind_code}")
    statuses = _statuses(db, kind, value)
    if statuses is None:
        return
    if not statuses:
        raise BizException(code, f"{field_label}「{value}」在{kind.label}里不存在")
    if kind.blocked and all(s in kind.blocked for s in statuses):
        raise BizException(code, f"{field_label}「{value}」处于不可引用的状态（{'/'.join(sorted(set(statuses)))}）")


def check_soft_ref(value: str, *, code: int, field_label: str) -> str:
    """软引用校验：长度 ≤ 60 且无首尾空格。返回原值。"""
    raw = value or ""
    if len(raw) > SOFT_REF_MAX_LEN:
        raise BizException(code, f"{field_label}最长 {SOFT_REF_MAX_LEN} 个字符")
    if raw != raw.strip():
        raise BizException(code, f"{field_label}首尾不能有空格")
    return raw


def asset_revision_exists(db: Session, asset_id: str, revision_no: str) -> bool:
    """`(asset_id, revision_no)` 组合是否存在于数模资产（未软删）。

    规格口径：除数模资产自身外，所有引用数模的单据都必须校验「资产码 + 版本号」确实存在
    （资产码跨版本共用，光校验资产码会让「引用了一个不存在的版本」溜过去）。
    """
    if not (asset_id or "").strip() or not (revision_no or "").strip():
        return False
    if not _has_table(db, "das_asset_file"):
        return True  # 表未落地时放行（与 probe 降级同口径）
    row = db.execute(
        sa.text("SELECT 1 FROM das_asset_file WHERE asset_id = :a AND revision_no = :r AND deleted = 0 LIMIT 1"),
        {"a": asset_id.strip(), "r": revision_no.strip()},
    ).first()
    return row is not None


def table_exists(db: Session, table: str) -> bool:
    """表是否存在（联动 / 守卫里的降级探针）。"""
    return _has_table(db, table)


#: 各引用类型的「名称列」（通用候选接口 `ref_options` 用；缺省 `name`）。
NAME_COLS: dict[str, str] = {
    "asset": "file_name",
    "clay_batch": "process_step",
    "work_order": "part_no",
    "fixture": "fixture_name",
    "doc": "doc_name",
    "plate": "plate_name",
    "ncr": "description",
    "metrology_instrument": "instrument_name",
    "crm_batch": "material_name",
    "task_id": "task_name",
}


def options(db: Session, kind_code: str, q: str = "", limit: int = 30) -> list[dict]:
    """通用引用候选（给 LedgerPage 的 `ref_select` 用）：返回 `[{code, name, sub}]`。"""
    kind = KINDS.get(kind_code)
    if kind is None or not _has_table(db, kind.table):
        return []
    name_col = NAME_COLS.get(kind_code, "name")
    sql = f"SELECT {kind.key_col}, {name_col} FROM {kind.table} WHERE deleted = 0"
    params: dict[str, object] = {}
    if kind.where:
        sql += f" AND {kind.where}"
    if kind.status_col and kind.blocked:
        placeholders = ", ".join(f":b{i}" for i in range(len(kind.blocked)))
        sql += f" AND ({kind.status_col} IS NULL OR {kind.status_col} NOT IN ({placeholders}))"
        params.update({f"b{i}": b for i, b in enumerate(kind.blocked)})
    keyword = (q or "").strip()
    if keyword:
        # search_col（0.62.0）：附加模糊列 —— 如 task_id 按任务编号（task_no）搜
        extra = f" OR COALESCE({kind.search_col}, '') LIKE :kw" if kind.search_col else ""
        sql += f" AND ({kind.key_col} LIKE :kw OR COALESCE({name_col}, '') LIKE :kw{extra})"
        params["kw"] = f"%{keyword}%"
    sql += f" ORDER BY {kind.key_col} LIMIT {int(limit)}"
    try:
        rows = db.execute(sa.text(sql), params).all()
    except Exception:  # noqa: BLE001 —— 列漂移 / 表结构异常时降级为空候选，不影响页面打开
        # 静默吞错是排查黑洞（FB202612160002「保养人下拉为空」无从定位）——留 warning
        logger.warning("引用候选降级为空：ref=%s 查询异常", kind_code, exc_info=True)
        return []
    out = []
    for code, name in rows:
        key_val = str(code or "")
        label = str(name or "")
        out.append({"code": key_val, "name": label[:120] if label else key_val, "sub": kind.label})
    return out
