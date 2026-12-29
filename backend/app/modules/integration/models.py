"""集成适配的台账模型（模型中心 0.38.0）。

两张表：连接配置 `intg_link` + 执行任务 `intg_job`。

口径：

- **本期不真实对接**（见 `integration/__init__.py`）：连接默认 `disabled`，
  调适配器一律抛 `ADAPTER_NOT_CONFIGURED`；任务因此停在 `failed` 并写 `last_error`。
  留下的价值是**可观测** —— 谁在什么时候想让哪个系统推哪张单、试了几次、为什么失败。
- **不注册状态机**：任务的 `queued/running/done/failed` 是**执行态**而不是业务状态，
  没有「谁能走哪条边」的权限语义；硬塞进 `common/transitions.py` 只会让状态词表与
  事件开关跟着执行细节抖动。状态由 router 里的显式函数改写。
- **不建外键**：`intg_job.link_key` 指向 `intg_link.link_key` 是软引用
  （`ast_equipment` 排在 `task_assignment` 之前的删除顺序问题同理）。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import BaseModel


class IntgLink(BaseModel):
    """集成连接（`intg_link`）。`link_key` 手填、不发号。"""

    __tablename__ = "intg_link"
    __table_args__ = (UniqueConstraint("link_key", "deleted", name="uq_intg_link_key"),)

    link_key: Mapped[str] = mapped_column(String(64), index=True, comment="连接键（wecom / email / wtcs …）")
    name: Mapped[str] = mapped_column(String(128), default="", comment="名称")
    system: Mapped[str] = mapped_column(String(32), default="", index=True, comment="对接系统类型")
    direction: Mapped[str] = mapped_column(String(16), default="outbound", comment="inbound / outbound / bidirectional")
    endpoint: Mapped[str] = mapped_column(String(255), default="", comment="对端地址（可空）")
    status: Mapped[str] = mapped_column(String(16), default="disabled", index=True, comment="active / disabled")
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近测试发送时间")
    last_test_result: Mapped[str] = mapped_column(String(500), default="", comment="最近测试发送结果说明")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近一次成功执行时间")
    remark: Mapped[str] = mapped_column(String(500), default="")


class IntgJob(BaseModel):
    """集成执行任务（`intg_job`）—— 一次「把某张单据推给某个系统」的尝试与结果。

    **无业务唯一键**（同一次推送失败后可以重试多次，所以 `link_key + biz_no` 允许重复），
    因此不登记 `recycle.DELETED_AS_ID_TABLES`；登记进 `recycle.PURGE_PROTECTED_TABLES`
    —— 它是对外推送的执行留痕，不该被回收站级联清掉。

    本表**不提供删除端点**（只读 + 重试 / 桩执行）。
    """

    __tablename__ = "intg_job"
    __table_args__ = (Index("uq_intg_job_idem", "link_key", "idempotency_key", unique=True),)

    link_key: Mapped[str] = mapped_column(String(64), index=True, comment="连接键（软引用 intg_link.link_key）")
    direction: Mapped[str] = mapped_column(String(16), default="outbound", comment="inbound / outbound")
    biz_type: Mapped[str] = mapped_column(
        String(64), default="", index=True, comment="业务类型（project / work_order …）"
    )
    biz_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="业务单号")
    payload: Mapped[str | None] = mapped_column(Text, nullable=True, comment="推送内容（JSON 文本）")
    status: Mapped[str] = mapped_column(
        String(16), default="queued", index=True, comment="queued / running / done / failed"
    )
    attempt: Mapped[int] = mapped_column(Integer, default=0, comment="已尝试次数")
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, comment="最大尝试次数")
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, comment="幂等键(同 link_key 唯一, NULL 不限)"
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="下次自动重试时间"
    )
    error_kind: Mapped[str] = mapped_column(String(24), default="", comment="network/config/param/external/uncertain")
    is_stub: Mapped[int] = mapped_column(Integer, default=0, comment="是否桩模拟执行 1/0")
    last_error: Mapped[str] = mapped_column(String(500), default="", comment="最近一次失败原因")
    result: Mapped[str | None] = mapped_column(Text, nullable=True, comment="执行结果（JSON 文本）")
    requested_by: Mapped[str] = mapped_column(String(64), default="", comment="发起人账号")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="结束时间")
