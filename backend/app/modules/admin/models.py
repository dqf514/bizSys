"""系统管理：角色/菜单/字典/编号规则/审计/偏好。"""

from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AppendOnlyModel, BaseModel


class Role(BaseModel):
    __tablename__ = "sys_role"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, comment="角色编码")
    name: Mapped[str] = mapped_column(String(64), comment="角色名")
    data_scope: Mapped[str] = mapped_column(String(16), default="all", comment="all/dept/self")
    status: Mapped[str] = mapped_column(String(16), default="enabled")
    # 访客预约资格（0.85.0）：all=可作预约人 / no_vehicle=不可作开车访客预约人 / none=不可作预约人。
    # 默认 all —— 存量角色行为不变，管理员按需收紧（如商务岗设 no_vehicle）。
    center_scope: Mapped[str] = mapped_column(
        String(128), default="", comment="可见业务中心CSV(wt/mc/cfd)，空=未配置中心视图范围"
    )
    visit_book_scope: Mapped[str] = mapped_column(String(16), default="all", comment="all/no_vehicle/none")
    remark: Mapped[str] = mapped_column(String(255), default="")

    menus = relationship("Menu", secondary="sys_role_menu", viewonly=True, lazy="selectin")


class Menu(BaseModel):
    __tablename__ = "sys_menu"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(64), comment="路由名/组件键")
    title_key: Mapped[str] = mapped_column(String(128), default="", comment="i18n 键")
    path: Mapped[str] = mapped_column(String(255), default="")
    component_key: Mapped[str] = mapped_column(String(128), default="", comment="前端组件键")
    icon: Mapped[str] = mapped_column(String(64), default="")
    permission: Mapped[str] = mapped_column(String(64), default="", index=True, comment="权限码")
    menu_type: Mapped[str] = mapped_column(String(16), default="menu", comment="dir/menu/button")
    sort: Mapped[int] = mapped_column(Integer, default=0)
    visible: Mapped[int] = mapped_column(Integer, default=1)


class UserRole(BaseModel):
    __tablename__ = "sys_user_role"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("user_id", "role_id"),)

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sys_user.id"), index=True)
    role_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sys_role.id"), index=True)


class RoleMenu(BaseModel):
    __tablename__ = "sys_role_menu"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("role_id", "menu_id"),)

    role_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sys_role.id"), index=True)
    menu_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sys_menu.id"), index=True)


class DictType(BaseModel):
    __tablename__ = "sys_dict_type"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64))
    remark: Mapped[str] = mapped_column(String(255), default="")

    items = relationship(
        "DictItem",
        primaryjoin="DictType.code == foreign(DictItem.dict_type_code)",
        lazy="selectin",
        viewonly=True,
    )


class DictItem(BaseModel):
    __tablename__ = "sys_dict_item"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("dict_type_code", "value"),)

    dict_type_code: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(128), comment="中文标签")
    label_en: Mapped[str] = mapped_column(String(128), default="", comment="英文标签")
    value: Mapped[str] = mapped_column(String(64))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="enabled")
    extra: Mapped[str] = mapped_column(String(255), default="")


class NumberRule(BaseModel):
    __tablename__ = "sys_number_rule"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    # deleted 入唯一键：软删行不阻塞同 biz_type+category_key 重建
    __table_args__ = (UniqueConstraint("biz_type", "category_key", "deleted", name="uq_number_rule_biz_category"),)

    biz_type: Mapped[str] = mapped_column(String(32), index=True, comment="task/sample/...")
    category_key: Mapped[str] = mapped_column(String(64), default="", comment="分类键（字典值），空=兜底规则")
    prefix: Mapped[str] = mapped_column(String(16), default="", comment="前缀")
    date_format: Mapped[str] = mapped_column(String(16), default="", comment="[兼容] strftime 格式串，结构化位数优先")
    year_digits: Mapped[int] = mapped_column(Integer, default=0, comment="年位数 0/2/4")
    month_digits: Mapped[int] = mapped_column(Integer, default=0, comment="月位数 0/2")
    day_digits: Mapped[int] = mapped_column(Integer, default=0, comment="日位数 0/2")
    seq_len: Mapped[int] = mapped_column(Integer, default=4, comment="流水号位数")
    seq_start: Mapped[int] = mapped_column(Integer, default=1, comment="流水起始值")
    separator: Mapped[str] = mapped_column(String(4), default="", comment="前缀/日期/流水间分隔符")
    reset_cycle: Mapped[str] = mapped_column(String(8), default="none", comment="none/daily/monthly/yearly")
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    example: Mapped[str] = mapped_column(String(64), default="", comment="预览样例")


class NumberSeq(BaseModel):
    """Redis INCR 双写兜底（防 Redis 丢序列）。"""

    __tablename__ = "sys_number_seq"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("rule_id", "period_key"),)

    rule_id: Mapped[int] = mapped_column(BigInteger)
    period_key: Mapped[str] = mapped_column(String(16), comment="20261009 / 202610 / -")
    value: Mapped[int] = mapped_column(Integer, default=0)


class AuditLog(AppendOnlyModel):
    """审计追踪 —— 字段级证据链（B9 合规基线）。

    只追加（无 deleted / version / update_*），并在迁移里加 BEFORE UPDATE/DELETE
    触发器物理阻断改删。

    字段级：field_name / old_value / new_value / reason 满足合规原则 2.2 的
    「谁、何时、哪张表、哪个字段、旧值→新值、原因、终端 / IP」。

    哈希链：chain_seq（链上序号）+ prev_hash + row_hash 构成 HMAC-SHA256 链，
    `sys_audit_chain_head` 的链头是唯一权威游标（见 app/common/audit.py）。
    """

    __tablename__ = "sys_audit_log"
    __table_args__ = (
        # 审计列表按 create_time 排序/范围过滤（`admin/router.py` 的 sort_cols 含它），
        # 此前该列无索引 → 大表上全表扫描。
        Index("ix_sys_audit_log_create_time", "create_time"),
    )

    # 毫秒精度：row_hash 含 create_time，秒精度会导致重算哈希必然不一致
    create_time: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), server_default=text("CURRENT_TIMESTAMP(3)"), comment="写入时间"
    )

    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    module: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(32))
    biz_type: Mapped[str] = mapped_column(String(32), default="", index=True)
    biz_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(32), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    # —— 字段级（合规原则 2.2）——
    field_name: Mapped[str] = mapped_column(String(64), default="", comment="变更字段名")
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变更前值")
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变更后值")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变更原因")
    user_agent: Mapped[str] = mapped_column(String(255), default="", comment="终端 UA")
    # —— 哈希链（B9）——
    chain_seq: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, unique=True, index=True, comment="链上序号（存量行为 NULL）"
    )
    prev_hash: Mapped[str] = mapped_column(String(64), default="", comment="上一行哈希")
    row_hash: Mapped[str] = mapped_column(String(64), default="", comment="本行哈希")
    hash_alg: Mapped[str] = mapped_column(String(16), default="", comment="哈希算法标识")
    # 密钥版本：v1 = jwt_secret 派生（历史），v2 = 独立根密钥 AUDIT_CHAIN_KEY。
    # 不参与 row_hash（见 app/common/audit.py::_HASH_FIELDS），因此加列不破坏历史链；
    # 校验时按本列选密钥，存量行 NULL/空按 v1 处理。
    key_version: Mapped[str] = mapped_column(String(16), default="v1", comment="哈希密钥版本")


# audit.record 里的别名
SysAuditLog = AuditLog


class AuditChainHead(BaseModel):
    """审计链链头 —— **唯一权威游标**。

    只有本表的 last_seq/last_hash 决定下一行的链上位置；不用 MAX(id)，
    否则并发下会出现两行同 prev_hash 的分叉。
    """

    __tablename__ = "sys_audit_chain_head"
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    chain_key: Mapped[str] = mapped_column(String(32), unique=True, index=True, default="main")
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0, comment="链上最后序号")
    last_hash: Mapped[str] = mapped_column(String(64), default="", comment="链上最后哈希")
    last_row_id: Mapped[int] = mapped_column(BigInteger, default=0, comment="链上最后一行 id")
    anchored_seq: Mapped[int] = mapped_column(BigInteger, default=0, comment="已锚定序号")
    anchored_hash: Mapped[str] = mapped_column(String(64), default="", comment="已锚定哈希")
    anchored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="锚定时间")
    write_failures: Mapped[int] = mapped_column(Integer, default=0, comment="审计写入失败次数")
    key_version: Mapped[str] = mapped_column(String(16), default="v1", comment="密钥版本")


class AuditFailure(AppendOnlyModel):
    """审计写入失败台账 —— 证据缺口本身也要留痕（只追加）。"""

    __tablename__ = "sys_audit_failure"

    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    module: Mapped[str] = mapped_column(String(32), default="", index=True)
    action: Mapped[str] = mapped_column(String(32), default="")
    biz_type: Mapped[str] = mapped_column(String(32), default="")
    biz_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error: Mapped[str] = mapped_column(String(255), default="", comment="失败原因")
    attempted_seq: Mapped[int] = mapped_column(BigInteger, default=0, comment="尝试写入的链上序号")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class LoginLog(BaseModel):
    __tablename__ = "sys_login_log"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    username: Mapped[str] = mapped_column(String(64), index=True)
    success: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(128), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    ua: Mapped[str] = mapped_column(String(255), default="")


class UserPref(BaseModel):
    __tablename__ = "sys_user_pref"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("user_id", "pref_key"),)

    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    pref_key: Mapped[str] = mapped_column(String(32))
    # 0.41.0 导航收藏夹扩容：CSV `path:color` 每项约 27 字符，上限 20 项 → 255 必然溢出
    pref_value: Mapped[str] = mapped_column(String(1024), default="")


class Dept(BaseModel):
    """部门/业务板块。

    B10-1 组织架构扩展：仍是**全站唯一的部门表**（asset 域"部门取 sys_dept"、
    审批引擎 DEPT_LEADER 沿 parent_id 向上解析），新增的列用于承载
    「多场所 / 科室层级 / 负责人 / 有效期」的组织语义。

    `manager_id` 是**部门负责人的权威写入方**（与 `sys_user_dept.is_leader=1` 双向同步）：
    在 admin 域写 `manager_id` 会同步任职表的 is_leader 标记，反之亦然。
    """

    __tablename__ = "sys_dept"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    code: Mapped[str] = mapped_column(String(32), default="", unique=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="enabled")
    # —— B10-1 组织架构扩展 ——
    dept_type: Mapped[str] = mapped_column(
        String(16),
        default="dept",
        index=True,
        comment="层级 site场所/company公司/division事业部/dept科室/lab实验室/team班组",
    )
    site_code: Mapped[str] = mapped_column(
        String(32), default="", index=True, comment="场所编码（多场所：总部+分支实验室）"
    )
    address: Mapped[str] = mapped_column(String(255), default="", comment="办公地址")
    manager_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="部门负责人 sys_user.id"
    )
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生效日期")
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True, comment="失效日期")


class UserDept(BaseModel):
    """用户-部门任职（对齐 TPC UserOrgMembership）：支持多部门任职，主部门唯一，负责人 is_leader=1。

    user.dept_id/dept_name 保留为主部门冗余（兼容旧调用），任职表为准。
    """

    __tablename__ = "sys_user_dept"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)
    __table_args__ = (UniqueConstraint("user_id", "dept_id"),)

    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    dept_id: Mapped[int] = mapped_column(BigInteger, index=True)
    is_primary: Mapped[int] = mapped_column(Integer, default=0, comment="主部门标记（每用户至多 1）")
    is_leader: Mapped[int] = mapped_column(Integer, default=0, comment="部门负责人标记")


class Notify(BaseModel):
    """站内通知/待办提醒。"""

    __tablename__ = "sys_notify"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text, default="")
    biz_type: Mapped[str] = mapped_column(String(32), default="")
    biz_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    link: Mapped[str] = mapped_column(String(255), default="")
    read_flag: Mapped[int] = mapped_column(Integer, default=0, index=True)
    expire_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ApiKey(BaseModel):
    """后台发放的 API Key（0.54.0）。

    只存 `key_hash = sha256(raw)` 与可公开的 `key_prefix`，**明文只在创建 / 轮换响应里出现一次**。
    权限走显式 `permissions`（JSON 数组：权限码 / `prefix:*` / `*`），不继承归属账号的角色；
    调用频率按分钟 / 天两档计数（0 = 不限）。
    """

    __tablename__ = "sys_api_key"
    __table_args__ = (
        UniqueConstraint("key_hash", name="uq_sys_api_key_hash"),
        Index("ix_sys_api_key_status", "status"),
        Index("ix_sys_api_key_owner", "owner_id"),
    )

    name: Mapped[str] = mapped_column(String(64), default="", comment="用途名称")
    key_prefix: Mapped[str] = mapped_column(String(32), default="", comment="可见前缀（非密钥）")
    key_hash: Mapped[str] = mapped_column(String(64), comment="sha256(raw key)")
    owner_id: Mapped[int] = mapped_column(BigInteger, comment="归属账号 sys_user.id")
    owner_name: Mapped[str] = mapped_column(String(64), default="", comment="归属账号名快照")
    permissions: Mapped[str] = mapped_column(Text, default="[]", comment="JSON 权限码数组", nullable=True)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=60, comment="每分钟上限，0=不限")
    rate_limit_per_day: Mapped[int] = mapped_column(Integer, default=0, comment="每天上限，0=不限")
    status: Mapped[str] = mapped_column(String(16), default="enabled", comment="enabled/disabled")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="过期时间")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近调用时间")
    last_used_ip: Mapped[str] = mapped_column(String(64), default="", comment="最近调用 IP")
    remark: Mapped[str] = mapped_column(String(255), default="", comment="备注")


class ApiKeyCallLog(AppendOnlyModel):
    """API Key 调用历史（只追加，不可改删）。"""

    __tablename__ = "sys_api_key_call_log"
    __table_args__ = (Index("ix_sys_api_key_call_key_time", "api_key_id", "create_time"),)

    api_key_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="sys_api_key.id")
    api_key_name: Mapped[str] = mapped_column(String(64), default="", comment="Key 名称快照")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="归属账号快照")
    method: Mapped[str] = mapped_column(String(10), default="", comment="HTTP 方法")
    path: Mapped[str] = mapped_column(String(255), default="", comment="请求路径")
    status_code: Mapped[int] = mapped_column(Integer, default=0, comment="HTTP 状态码")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, comment="耗时（毫秒）")
    client_ip: Mapped[str] = mapped_column(String(64), default="", comment="客户端 IP")
    user_agent: Mapped[str] = mapped_column(String(255), default="", comment="User-Agent")
    trace_id: Mapped[str] = mapped_column(String(32), default="", comment="trace id")
