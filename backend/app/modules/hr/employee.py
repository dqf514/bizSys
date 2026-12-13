"""员工主数据纯逻辑层（B10-1 / HR L1 员工一人一档）。

职责：
- **证件号加密与脱敏**：`id_no` 以 AES-GCM 密文（`enc:` 前缀）落库，域分隔密钥
  `hr-employee-idno`（与配置密钥、电子签名密钥互不复用）；出参一律掩码，
  明文只有 `GET /hr/employees/{id}/id-no` 一条出口且访问留痕。
- **证件号唯一性**：`id_no_hash` 是 HMAC-SHA256 **盲索引**（域 `hr-employee-idno-index`），
  唯一性靠它做 SQL 等值比对；列不存在时回落「解密全表逐条比对」（P1-13）。
- **建档冲突校验**：工号唯一、证件号唯一、兼职冲突（一人只能有一条生效兼职档案；
  兼职人员不得担任关键岗位）。
- **与 `sys_user` 的联动**：1:1 关联 + **主数据派生**（0.31.0 起档案是 `name` / `dept_id` /
  `mobile` / `email` / `employee_no` / `hire_date` 六列的唯一真相源，账号侧只读）。
- **名单管控**：黑名单 / 白名单。

**不依赖 router**：路由层负责鉴权与事务，本模块只做纯逻辑。
"""

import hashlib
import hmac
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.crypto import decrypt_text_domain, derive_key, encrypt_text_domain
from app.core.exceptions import BizException
from app.modules.admin.models import Dept, UserDept
from app.modules.auth.models import User
from app.modules.hr.constants import CONTROL_TYPE_CN, EMPLOY_STATUS_CN, EMPLOY_TYPE_CN
from app.modules.hr.models import HrEmployee, HrEmployeeControl, HrPosition

# 证件号加密的域分隔标识（禁止与其他用途共用密钥）
IDNO_DOMAIN = "hr-employee-idno"
# 证件号盲索引的域分隔标识（HMAC 密钥；与加密域、配置密钥、签名密钥全部隔离）
IDNO_INDEX_DOMAIN = "hr-employee-idno-index"

# 在职状态里"不算在职"的（用于兼职冲突等判定）
_CLOSED_STATUSES = ("resigned", "retired")


def encrypt_id_no(plain: str) -> str:
    """证件号明文 → 密文（`enc:` 前缀）。空值原样返回。"""
    v = (plain or "").strip()
    if not v:
        return ""
    return encrypt_text_domain(IDNO_DOMAIN, v)


def decrypt_id_no(value: str) -> str:
    """密文 → 明文（兼容历史明文）。"""
    if not value:
        return ""
    return decrypt_text_domain(IDNO_DOMAIN, value)


def id_no_index_hash(plain: str) -> str:
    """证件号 → **盲索引**（HMAC-SHA256，hex）。

    用途：唯一性校验。`id_no` 是随机 nonce 的 AES-GCM 密文，同一明文两次加密结果
    不同，**无法 SQL 比对**；历史实现因此在每次新增 / 修改员工时把全库身份证号
    **解密进内存逐条比对**（O(n) + 明文常驻进程，档案量上来后既慢又危险）。

    盲索引用独立域派生的 HMAC 密钥：同一明文恒得同一摘要（可建唯一索引、可 SQL
    等值比对），但**不可逆**（拿不到明文），密钥与加密密钥、签名密钥互相隔离。
    空值返回空串（不参与唯一性）。
    """
    v = (plain or "").strip()
    if not v:
        return ""
    return hmac.new(derive_key(IDNO_INDEX_DOMAIN), v.encode("utf-8"), hashlib.sha256).hexdigest()


def mask_id_no(plain: str) -> str:
    """证件号掩码：保留前 4 后 4，中间等长星号。

    短号码退化为保留前 2 位；空值返回空串。
    """
    v = (plain or "").strip()
    if not v:
        return ""
    if len(v) <= 4:
        return "*" * len(v)
    if len(v) <= 8:
        return v[:2] + "*" * (len(v) - 2)
    return v[:4] + "*" * (len(v) - 8) + v[-4:]


def _dept_name(db: Session, dept_id: int | None) -> str:
    if not dept_id:
        return ""
    d = db.get(Dept, dept_id)
    return d.name if d else ""


def _position_name(db: Session, position_id: int | None) -> str:
    if not position_id:
        return ""
    p = db.get(HrPosition, position_id)
    return p.name if p else ""


def employee_out(db: Session, e: HrEmployee) -> dict:
    """员工档案出参（camelCase，证件号**始终掩码**）。单条用；列表/导出请用 `employee_out_batch`。"""
    return employee_out_batch(db, [e])[0]


def employee_out_batch(db: Session, rows: list[HrEmployee]) -> list[dict]:
    """员工档案批量出参 —— **id→name 映射一次 `IN` 预取**。

    P2 性能：旧实现 `employee_out` 每行 3 次 `db.get`（User / Dept / HrPosition），
    导出端点 `size=100_000` → **30 万次查询**。这里先收集三类 id，各发一条 `IN`
    查询建映射（与 `finance/router.py::_user_names` / `hr/org.py` 同一写法）。
    """
    rows = list(rows)
    if not rows:
        return []
    user_ids = {e.user_id for e in rows if e.user_id}
    dept_ids = {e.dept_id for e in rows if e.dept_id}
    pos_ids = {e.position_id for e in rows if e.position_id}
    user_names = (
        {
            u.id: (u.name or u.username)
            for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
        }
        if user_ids
        else {}
    )
    dept_names = (
        {d.id: d.name for d in db.scalars(select(Dept).where(Dept.id.in_(dept_ids))).all()}
        if dept_ids
        else {}
    )
    pos_names = (
        {p.id: p.name for p in db.scalars(select(HrPosition).where(HrPosition.id.in_(pos_ids))).all()}
        if pos_ids
        else {}
    )
    out = []
    for e in rows:
        out.append(
            {
                "id": e.id,
                "employeeNo": e.employee_no,
                "userId": e.user_id,
                "userName": user_names.get(e.user_id, "") if e.user_id else "",
                "name": e.name,
                "idNo": mask_id_no(decrypt_id_no(e.id_no)),
                "idType": e.id_type,
                "gender": e.gender,
                "birthDate": e.birth_date.isoformat() if e.birth_date else "",
                "education": e.education,
                "major": e.major,
                "mobile": e.mobile,
                "email": e.email,
                "employType": e.employ_type,
                "employTypeText": EMPLOY_TYPE_CN.get(e.employ_type, e.employ_type),
                "employStatus": e.employ_status,
                "employStatusText": EMPLOY_STATUS_CN.get(e.employ_status, e.employ_status),
                "deptId": e.dept_id,
                "deptName": dept_names.get(e.dept_id, "") if e.dept_id else "",
                "positionId": e.position_id,
                "positionName": pos_names.get(e.position_id, "") if e.position_id else "",
                "hireDate": e.hire_date.isoformat() if e.hire_date else "",
                "leaveDate": e.leave_date.isoformat() if e.leave_date else "",
                "contractNo": e.contract_no,
                "contractStart": e.contract_start.isoformat() if e.contract_start else "",
                "contractEnd": e.contract_end.isoformat() if e.contract_end else "",
                "emergencyContact": e.emergency_contact,
                "emergencyMobile": e.emergency_mobile,
                "status": e.status,
                "remark": e.remark,
                "createTime": e.create_time.isoformat() if e.create_time else "",
            }
        )
    return out


def control_out(c: HrEmployeeControl) -> dict:
    """名单管控出参。"""
    return {
        "id": c.id,
        "employeeId": c.employee_id,
        "userId": c.user_id,
        "controlType": c.control_type,
        "controlTypeText": CONTROL_TYPE_CN.get(c.control_type, c.control_type),
        "reason": c.reason,
        "effectiveFrom": c.effective_from.isoformat() if c.effective_from else "",
        "effectiveTo": c.effective_to.isoformat() if c.effective_to else "",
        "status": c.status,
        "remark": c.remark,
        "createTime": c.create_time.isoformat() if c.create_time else "",
    }


def active_controls(db: Session, employee_id: int) -> list[HrEmployeeControl]:
    """员工当前生效中的名单管控记录。"""
    return list(
        db.scalars(
            select(HrEmployeeControl).where(
                HrEmployeeControl.employee_id == employee_id,
                HrEmployeeControl.deleted == 0,
                HrEmployeeControl.status == "enabled",
            )
        ).all()
    )


def is_blacklisted(db: Session, employee_id: int, on_date: date | None = None) -> bool:
    """该员工是否在生效黑名单内（入职 / 返聘前必查）。"""
    for c in active_controls(db, employee_id):
        if c.control_type != "blacklist":
            continue
        if c.effective_from and on_date and on_date < c.effective_from:
            continue
        if c.effective_to and on_date and on_date > c.effective_to:
            continue
        return True
    return False


def write_control(
    db: Session,
    emp: HrEmployee,
    *,
    control_type: str,
    reason: str = "",
    effective_from: date | None = None,
    effective_to: date | None = None,
    status: str = "enabled",
    remark: str = "",
    operator_id: int | None = None,
) -> HrEmployeeControl:
    """写入名单管控。

    `hr_employee_control` 对 `(employee_id, control_type, deleted)` 有唯一约束，
    因此同一员工同一名单类型**只有一条记录**：重复写入走更新（改原因 / 有效期 / 状态）。
    """
    row = db.scalar(
        select(HrEmployeeControl).where(
            HrEmployeeControl.employee_id == emp.id,
            HrEmployeeControl.control_type == control_type,
            HrEmployeeControl.deleted == 0,
        )
    )
    if row is None:
        row = HrEmployeeControl(
            employee_id=emp.id,
            user_id=emp.user_id,
            control_type=control_type,
            create_by=operator_id,
        )
        db.add(row)
    row.user_id = emp.user_id
    row.reason = reason
    row.effective_from = effective_from
    row.effective_to = effective_to
    row.status = status
    row.remark = remark
    row.update_by = operator_id
    db.flush()
    return row


def _has_id_no_hash_column(db: Session) -> bool:
    """`hr_employee.id_no_hash` 列是否可用（模型已声明 **且** 库表已建）。

    本批次不改 `hr/models.py`（不在文件清单内），迁移也由主审统一写。
    因此这里做**运行时探测**：
    - 模型没有该属性 → 直接走兜底；
    - 模型有但库表还没迁移 → 用 SAVEPOINT 包住探测查询，异常回滚到保存点后走兜底，
      绝不因为「迁移还没上」让建档 / 改档整体 500。
    """
    col = getattr(HrEmployee, "id_no_hash", None)
    if col is None:
        return False
    try:
        with db.begin_nested():
            db.scalar(select(col).limit(1))
        return True
    except Exception:  # noqa: BLE001 — 列未迁移 / 查询失败 → 回落兜底路径
        return False


def _duplicate_id_no_by_index(db: Session, plain: str, exclude_id: int | None) -> bool:
    """盲索引路径：一条 SQL 等值比对（不把任何明文解密进内存）。"""
    idx = id_no_index_hash(plain)
    if not idx:
        return False
    q = select(HrEmployee.id).where(HrEmployee.id_no_hash == idx, HrEmployee.deleted == 0)
    if exclude_id:
        q = q.where(HrEmployee.id != exclude_id)
    return bool(db.scalar(q))


def _duplicate_id_no_by_decrypt(db: Session, plain: str, exclude_id: int | None) -> bool:
    """兜底路径：解密全表逐条比对（`id_no_hash` 列未上时的历史口径）。"""
    rows = db.scalars(select(HrEmployee).where(HrEmployee.id_no != "", HrEmployee.deleted == 0)).all()
    for other in rows:
        if exclude_id and other.id == exclude_id:
            continue
        if decrypt_id_no(other.id_no) == plain:
            return True
    return False


def check_employee_conflicts(
    db: Session,
    *,
    employee_no: str,
    id_no: str = "",
    employ_type: str = "labor",
    position_id: int | None = None,
    user_id: int | None = None,
    exclude_id: int | None = None,
) -> None:
    """建档 / 改档的冲突校验（不通过直接抛 `BizException`）。

    规则：
    1. **工号唯一** —— 同一工号只能有一份档案（63013）；
    2. **证件号唯一** —— 同一证件号只能有一份档案（63013）。
       优先走 `id_no_hash` 盲索引（一条 SQL、不解密任何明文）；列未上时回落
       「解密全表逐条比对」（P1-13 —— 存量兼容，不再是常态路径）。
    3. **兼职冲突**（63016）—— 同一人员只能有一条生效中的兼职档案；
       兼职人员不得担任关键岗位（技术负责人 / 质量负责人 / 授权签字人等）。
    """
    q = select(HrEmployee.id).where(HrEmployee.employee_no == employee_no, HrEmployee.deleted == 0)
    if exclude_id:
        q = q.where(HrEmployee.id != exclude_id)
    if db.scalar(q):
        raise BizException(R.HR_EMP_DUPLICATE, f"工号已存在：{employee_no}")

    # **账号 1:1**：一个系统账号只能绑一份档案（`hr_employee.user_id` 是 1:1）。
    # 绑定入口（档案编辑 / 建档带 userId）必须挡住「已被别人绑过的账号」，否则会出现
    # 两份档案指向同一个账号 —— 离职清权、授权台账、审批链都会认错人。
    if user_id:
        if not db.get(User, user_id):
            raise BizException(R.HR_EMP_NOT_FOUND, "要绑定的系统账号不存在")
        q_user = select(HrEmployee).where(HrEmployee.user_id == user_id, HrEmployee.deleted == 0)
        if exclude_id:
            q_user = q_user.where(HrEmployee.id != exclude_id)
        other = db.scalars(q_user).first()
        if other:
            raise BizException(
                R.HR_EMP_CONFLICT,
                f"该系统账号已绑定员工档案「{other.name}（{other.employee_no}）」，一个账号只能绑定一份档案",
            )

    plain_id = (id_no or "").strip()
    if plain_id:
        if _has_id_no_hash_column(db):
            dup = _duplicate_id_no_by_index(db, plain_id, exclude_id)
        else:
            dup = _duplicate_id_no_by_decrypt(db, plain_id, exclude_id)
        if dup:
            raise BizException(R.HR_EMP_DUPLICATE, "证件号已被其他员工档案使用")

    if employ_type == "part_time":
        if user_id:
            q2 = select(HrEmployee).where(
                HrEmployee.user_id == user_id,
                HrEmployee.employ_type == "part_time",
                HrEmployee.deleted == 0,
            )
            if exclude_id:
                q2 = q2.where(HrEmployee.id != exclude_id)
            for row in db.scalars(q2).all():
                if row.employ_status not in _CLOSED_STATUSES:
                    raise BizException(R.HR_EMP_CONFLICT, "该人员已存在生效中的兼职档案")
        if position_id:
            pos = db.get(HrPosition, position_id)
            if pos and pos.key_role:
                raise BizException(R.HR_EMP_CONFLICT, f"兼职人员不得担任关键岗位「{pos.name}」")


#: **档案 → 账号 的派生字段**（0.31.0 起 `hr_employee` 是这 6 列的唯一真相源）。
#: 账号侧的同名列只是冗余副本：HR 改档案 → 派生到账号；admin / 本人**不能**再改。
#: `status` 刻意**不在**其中 —— 账号状态（enabled / disabled / locked）由账号生命周期与
#: 人事事务（离职禁号 / 返聘恢复）维护，语义与档案的 `status`（档案启用与否）不同。
DERIVED_USER_FIELDS: tuple[str, ...] = ("name", "dept_id", "mobile", "email", "employee_no", "hire_date")


def archive_of_user(db: Session, user_id: int | None) -> HrEmployee | None:
    """账号绑定的员工档案（1:1；未绑定 / 已删返回 `None`）。"""
    if not user_id:
        return None
    return db.scalars(
        select(HrEmployee).where(HrEmployee.user_id == user_id, HrEmployee.deleted == 0)
    ).first()


def sync_user_redundant(db: Session, emp: HrEmployee) -> None:
    """把 HR 档案派生到绑定的 `sys_user`（0.31.0：档案是唯一真相源）。

    派生 `DERIVED_USER_FIELDS` 6 列 + 由 `sys_dept` 派生 `dept_name` + 同步主部门任职
    （审批引擎的 `DEPT_LEADER` / `SUPERVISOR_CHAIN` 读的是任职表，两边必须一致）。

    - `job_level`（职级）仍由 admin 域维护 —— HR L1 不引入职级字典（B10-2）；
    - `status` 不派生（见 `DERIVED_USER_FIELDS` 注释）。
    """
    if not emp.user_id:
        return
    u = db.get(User, emp.user_id)
    if not u:
        return
    # 档案姓名为空（脏数据 / 种子）时保留账号侧值，避免把展示名清空
    u.name = emp.name or u.name
    u.mobile = emp.mobile or ""
    u.email = emp.email or ""
    u.employee_no = emp.employee_no
    u.hire_date = emp.hire_date
    u.dept_id = emp.dept_id
    db.flush()
    # 局部导入：admin.org 只依赖 admin.models / auth.models，不会与本模块成环
    from app.modules.admin.org import sync_primary_membership

    sync_primary_membership(db, u)


def _backfill_archive_from_account(db: Session, emp: HrEmployee, user: User) -> None:
    """绑定时把**档案为空**的派生字段用账号侧存量值回填（只补空，不覆盖档案已有值）。

    没有这一步，「先建账号（带部门 / 手机 / 邮箱）后建档案并绑定」会把账号上的存量值
    直接清空 —— 单点真相源不该以丢数据为代价。回填后档案仍是唯一真相源。
    """
    if not emp.name:
        emp.name = user.name
    if not emp.mobile:
        emp.mobile = user.mobile or ""
    if not emp.email:
        emp.email = user.email or ""
    if not emp.employee_no and user.employee_no:
        # `hr_employee.employee_no` 是唯一索引（**含软删行**），账号工号已被别的档案占用时
        # 不回填 —— 宁可让账号侧冗余列被档案空值覆盖，也不能撞唯一键
        taken = db.scalar(
            select(HrEmployee.id).where(
                HrEmployee.employee_no == user.employee_no, HrEmployee.id != (emp.id or 0)
            )
        )
        if taken is None:
            emp.employee_no = user.employee_no
    if emp.dept_id is None:
        emp.dept_id = user.dept_id
    if emp.hire_date is None:
        emp.hire_date = user.hire_date


def link_user(db: Session, emp: HrEmployee, user_id: int | None) -> None:
    """绑定 / 解绑系统账号（1:1）。

    绑定时先按 `_backfill_archive_from_account` 补空、再把档案派生到账号；
    **换绑或解绑**时把旧账号上的工号与入职日期清掉（档案仍在 HR 侧，冗余列以 HR 为准）。
    """
    old_user_id = emp.user_id
    emp.user_id = user_id
    db.flush()
    if old_user_id and old_user_id != user_id:
        old = db.get(User, old_user_id)
        if old and old.employee_no == emp.employee_no:
            old.employee_no = ""
            old.hire_date = None
    if user_id:
        target = db.get(User, user_id)
        if target is not None:
            _backfill_archive_from_account(db, emp, target)
            db.flush()
        sync_user_redundant(db, emp)
    db.flush()


def employee_memberships(db: Session, emp: HrEmployee) -> list[dict]:
    """员工的部门任职（`sys_user_dept`）—— 详情页聚合用。"""
    if not emp.user_id:
        return []
    rows = db.scalars(
        select(UserDept).where(UserDept.user_id == emp.user_id, UserDept.deleted == 0)
    ).all()
    out = []
    for r in rows:
        d = db.get(Dept, r.dept_id) if r.dept_id else None
        out.append(
            {
                "deptId": r.dept_id,
                "deptName": d.name if d else "",
                "isPrimary": r.is_primary,
                "isLeader": r.is_leader,
            }
        )
    return out
