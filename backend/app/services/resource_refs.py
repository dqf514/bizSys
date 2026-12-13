"""主数据引用解析（跨域只读服务，0.32.0）。

任务七维分配（`task_assignment`）与人员授权台账（`hr_authorization.scope_device_id`）
此前都是**手填**的：分配侧前端只提交 `resourceName` / `resourceCode` 两段纯文本、
`resource_id` 永远是 NULL，授权侧的设备 id 是手敲数字。后果是

- 排程的「时段独占」按 `(dimension, resource_id)` 占用 —— id 为空等于**不占资源**；
- B9-C3 的派工授权校验（派「机」要持有覆盖该设备的授权）因为没有设备 id 而**形同虚设**；
- 授权台账里手敲的设备 id 可以指向不存在的设备，匹配口径 fail-closed 之后
  这条授权**永远匹配不上**（比越权更糟：静默失效）。

本模块把「某个维度上的 id 到底指向哪张主数据表」收成一处：

| 维度 | 主数据 | 编码列 | 名称列 |
| --- | --- | --- | --- |
| `person` 人员 | `sys_user` | `username` | `name` |
| `equipment` 设备 | `ast_equipment` | `equipment_no` | `name` |
| `material` 物料 | `ast_item` | `code` | `name` |
| `vehicle` 样车 | `ast_prototype` | `code` | `name` |

`method` / `env` / `test` / `safety` 四维**没有主数据**（方法、环境、试验条件、安全措施
本来就是一段说明文字），保持纯文本，不接受资源 id。

**只读、不 commit、不写库** —— 与 `app/services/sample_movements.py` 同规格。
**不建 DB 外键**：跨域引用（task → asset / auth），外键会把回收站的彻底删除与
「一键清空」的删除顺序绑死（`ast_equipment` 在清空清单里排在 `task_assignment` 之前）；
存在性由**写入时校验**保证，读取时按软删过滤。
"""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

#: 有主数据可引用的维度
MASTER_DIMS: tuple[str, ...] = ("person", "equipment", "material", "vehicle")


@dataclass(frozen=True)
class ResourceRef:
    """一条主数据引用（id + 编码 + 名称，全部由主数据派生）。"""

    id: int
    code: str
    name: str


def _master(dimension: str):
    """返回 `(model, code_col, name_col, 可选状态列)`；无主数据的维度返回 None。"""
    if dimension == "person":
        from app.modules.auth.models import User

        return User, User.username, User.name, None
    if dimension == "equipment":
        from app.modules.asset.equipment_models import Equipment

        return Equipment, Equipment.equipment_no, Equipment.name, Equipment.status
    if dimension == "material":
        from app.modules.asset.models import Item

        return Item, Item.code, Item.name, Item.status
    if dimension == "vehicle":
        from app.modules.asset.models import Prototype

        return Prototype, Prototype.code, Prototype.name, Prototype.status
    return None


def resolve(db: Session, dimension: str, ref_id: int | None) -> ResourceRef | None:
    """按维度解析引用；不存在 / 已软删 → None（调用方决定报什么错）。"""
    if ref_id is None:
        return None
    master = _master(dimension)
    if master is None:
        return None
    model, code_col, name_col, _status_col = master
    row = db.scalars(select(model).where(model.id == int(ref_id), model.deleted == 0)).first()
    if row is None:
        return None
    return ResourceRef(id=row.id, code=(getattr(row, code_col.key) or ""), name=(getattr(row, name_col.key) or ""))


def options(db: Session, dimension: str, q: str = "", limit: int = 50) -> list[dict]:
    """远程检索选项（前端选择器用）：`[{value, label, sub}]`。

    设备 / 样车**排除已报废**（`scrapped`）—— 报废资源不该再被派工；
    物料排除停用（`disabled`）。`resolve()` 不做这层过滤：已关联的存量引用
    仍然要能解析出来（不然历史单据会突然「查不到资源」）。
    """
    master = _master(dimension)
    if master is None:
        return []
    model, code_col, name_col, status_col = master
    stmt = select(model).where(model.deleted == 0)
    if status_col is not None:
        stmt = stmt.where(status_col != "scrapped")
        if model.__tablename__ == "ast_item":
            stmt = stmt.where(status_col != "disabled")
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(name_col.like(like), code_col.like(like)))
    rows = db.scalars(stmt.order_by(model.id).limit(limit)).all()
    return [
        {
            "value": r.id,
            "label": getattr(r, name_col.key) or getattr(r, code_col.key) or str(r.id),
            "sub": getattr(r, code_col.key) or "",
        }
        for r in rows
    ]
