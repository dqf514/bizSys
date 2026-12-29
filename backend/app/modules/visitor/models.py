"""访客与安全域（B3）模型。

覆盖 CSV 6–17 的数据落点：
区域分级（vis_zone）、访客登记与审批（vis_visit / vis_approval）、
凭证通行（vis_credential）、合规审计（vis_access_log，只追加不可删改）、
NDA 电子签（vis_nda）、黑名单（vis_blacklist）、样品样车交接（vis_sample_handover）、
滞留/闯入/尾随预警（vis_alert）。
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AppendOnlyModel, BaseModel
from app.modules.crm.models import EncryptedIdNo

# AppendOnlyModel 已上移到 app.common.models（审计链 / 授权事件表共用），
# 这里保留 re-export 以兼容既有 `from app.modules.visitor.models import AppendOnlyModel`。


class VisitIdNo(EncryptedIdNo):
    """访客单证件号（域 `vis-visit-idno`）。"""

    domain = "vis-visit-idno"


class NdaIdNo(EncryptedIdNo):
    """NDA 签署人证件号（域 `vis-nda-idno`）。

    **注意签名口径**：`core/signature.py::NDA_FIELDS` 含 `id_no`，签名与验签都
    必须用**明文**。`EncryptedIdNo` 保证 Python 侧属性是明文，因此
    `visitor/service.py::sign_nda` / `nda_sign_payload` 不用改任何一行 ——
    存量 NDA 的签名也不会失效（`decrypt_text_domain` 对明文兼容返回）。
    """

    domain = "vis-nda-idno"


class BlacklistIdNo(EncryptedIdNo):
    """黑名单证件号（域 `vis-blacklist-idno`）。

    `visitor/service.py::match_blacklist` 是 **Python 侧** `row.id_no == id_no`
    比对（不是 SQL），读出来的已经是明文，逻辑不受影响。
    """

    domain = "vis-blacklist-idno"


class VisitorZone(BaseModel):
    """区域与分级（公共接待区 / 样车接收区 / 试验区 / 准备区 / 生产加工区 / 工具仪器间 / 数据机房）。"""

    __tablename__ = "vis_zone"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    code: Mapped[str] = mapped_column(String(32), index=True, comment="区域编码", nullable=True)
    name: Mapped[str] = mapped_column(String(64), comment="区域名称", nullable=True)
    zone_type: Mapped[str] = mapped_column(String(32), default="public", index=True, comment="区域类型", nullable=True)
    security_level: Mapped[int] = mapped_column(Integer, default=1, comment="安全等级 1-4", nullable=True)
    need_extra_approval: Mapped[int] = mapped_column(Integer, default=0, comment="敏感区域需额外审批", nullable=True)
    need_escort: Mapped[int] = mapped_column(Integer, default=0, comment="需陪同", nullable=True)
    need_nda: Mapped[int] = mapped_column(Integer, default=0, comment="需签保密协议", nullable=True)
    need_dual_person: Mapped[int] = mapped_column(Integer, default=0, comment="高危作业需双人", nullable=True)
    camera_control: Mapped[int] = mapped_column(Integer, default=0, comment="手机相机管控", nullable=True)
    device_binding: Mapped[str] = mapped_column(
        String(255), default="", comment="联动设备 gate/turnstile/lift/video/lims/oa/fire", nullable=True
    )
    capacity: Mapped[int] = mapped_column(Integer, default=0, comment="同时在场人数上限，0 不限", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="enabled", index=True, comment="enabled/disabled", nullable=True
    )
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注", nullable=True)
    # --- 模型中心扩列（0.34.0）：TISAX 区域分级与管控 ---
    zone_level: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_zone_level")
    access_method: Mapped[str] = mapped_column(
        String(16), default="", comment="字典 mc_access_method（card/face/fingerprint/dual）"
    )
    cam_retention_days: Mapped[int] = mapped_column(Integer, default=0, comment="监控录像保留天数，0=不录像")
    device_surrender: Mapped[str] = mapped_column(
        String(16), default="", comment="字典 mc_device_surrender（must_deposit/lens_cover/none）"
    )


class VisitorVisit(BaseModel):
    """访客预约 / 登记单。"""

    __tablename__ = "vis_visit"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    visit_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="访客单号", nullable=True)
    visitor_name: Mapped[str] = mapped_column(String(64), index=True, comment="访客姓名", nullable=True)
    visitor_company: Mapped[str] = mapped_column(String(128), default="", comment="访客单位", nullable=True)
    visitor_type: Mapped[str] = mapped_column(String(32), default="customer", comment="访客类型", nullable=True)
    id_type: Mapped[str] = mapped_column(
        String(16), default="", comment="证件类型 idcard/passport/hk_macau/other（字典 visitor_id_type）"
    )
    id_no: Mapped[str] = mapped_column(
        VisitIdNo(), default="", comment="证件号（AES-GCM 密文，域 vis-visit-idno；出参掩码）"
    )
    phone: Mapped[str] = mapped_column(String(32), default="", comment="联系电话", nullable=True)
    plate_no: Mapped[str] = mapped_column(String(32), default="", comment="车牌号", nullable=True)
    companion_count: Mapped[int] = mapped_column(Integer, default=0, comment="同行人数（不含本人）")
    companion_names: Mapped[str] = mapped_column(String(500), default="", comment="同行人姓名，逗号分隔")
    host_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="被访人 id", index=True)
    host_name: Mapped[str] = mapped_column(String(64), default="", comment="被访人姓名", nullable=True)
    host_dept_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="被访部门 id")
    host_dept_name: Mapped[str] = mapped_column(String(128), default="", comment="被访部门", nullable=True)
    purpose: Mapped[str] = mapped_column(String(255), default="", comment="来访事由", nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), default="web", comment="来源 web/wechat/miniprogram/invite/onsite", nullable=True
    )
    zone_ids: Mapped[str] = mapped_column(Text, default="", comment="可进入区域 id 列表，逗号分隔", nullable=True)
    escort_names: Mapped[str] = mapped_column(Text, default="", comment="陪同与见证人，逗号分隔", nullable=True)
    plan_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True, comment="计划进入")
    plan_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="计划离开")
    checkin_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="实际签入")
    checkout_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="实际签出")
    status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        index=True,
        comment="pending/approving/approved/rejected/visiting/left/overdue/cancelled",
        nullable=True,
    )
    required_levels: Mapped[str] = mapped_column(
        String(64), default="", comment="需要的审批层级，逗号分隔", nullable=True
    )
    approved_levels: Mapped[str] = mapped_column(String(64), default="", comment="已通过的审批层级", nullable=True)
    flow_instance_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="审批引擎实例 id（F6 接入通用流程后写入）"
    )
    nda_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联 NDA")
    credential_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联通行凭证")
    credential_no: Mapped[str] = mapped_column(String(32), default="", comment="凭证编号", nullable=True)
    staff_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="客户方人员备案 id")
    partner_user_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="提交预约的门户合作方账号 id"
    )
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联往来单位 id", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="关联往来单位", nullable=True)
    public_token: Mapped[str] = mapped_column(
        String(64),
        default="",
        index=True,
        comment="对外自助查询令牌（bearer 凭证，不进日志/列表出参；非唯一索引避免空串撞键）",
    )
    # --- 门岗手续（0.85.0）：证件 / 手机寄存与访客卡发放回收。
    # 现场动作的「当前状态」存这里，事件留痕走 vis_access_log（deposit / card_issue / card_return）。
    id_deposit: Mapped[int] = mapped_column(Integer, default=0, comment="身份证是否留存门卫 0/1")
    id_deposited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="证件留存时间")
    phone_deposit: Mapped[int] = mapped_column(Integer, default=0, comment="手机是否存入保密套 0/1")
    phone_deposited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="手机寄存时间")
    card_no: Mapped[str] = mapped_column(String(32), default="", comment="访客卡卡号（门卫发放时登记）")
    card_issued_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="发卡时间")
    card_returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="回收卡时间")
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注", nullable=True)


class VisitorApproval(BaseModel):
    """访客审批记录（被访人 / 部门 / 敏感区域 逐级审批）。"""

    __tablename__ = "vis_approval"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    visit_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="访客单 id", nullable=True)
    level: Mapped[str] = mapped_column(String(32), comment="审批层级 host/dept/zone/security", nullable=True)
    approver_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="审批人 id")
    approver_name: Mapped[str] = mapped_column(String(64), default="", comment="审批人姓名", nullable=True)
    action: Mapped[str] = mapped_column(String(16), comment="approve/reject", nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="", comment="审批意见", nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), comment="审批时间", nullable=True)


class VisitorCredential(BaseModel):
    """通行凭证（二维码 / 人脸 / IC 卡 / 车牌），按"人 + 时间 + 区域"下发最小权限。"""

    __tablename__ = "vis_credential"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    credential_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="凭证编号", nullable=True)
    visit_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="访客单 id", nullable=True)
    visitor_name: Mapped[str] = mapped_column(String(64), default="", comment="访客姓名", nullable=True)
    credential_type: Mapped[str] = mapped_column(
        String(16), default="qrcode", comment="qrcode/face/ic/plate", nullable=True
    )
    zone_ids: Mapped[str] = mapped_column(Text, default="", comment="授权区域 id 列表", nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="生效时间")
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="失效时间")
    status: Mapped[str] = mapped_column(
        String(16), default="issued", index=True, comment="issued/used/expired/revoked", nullable=True
    )
    code: Mapped[str] = mapped_column(String(255), default="", comment="凭证载荷（二维码内容 / 卡号）", nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近核验时间")
    used_count: Mapped[int] = mapped_column(Integer, default=0, comment="核验次数", nullable=True)


class VisitorAccessLog(AppendOnlyModel):
    """合规审计日志 —— **只追加**，不可删改，保留期 ≥180 天。

    记录通行核验、签入签出、区域进出、闯入与尾随等事件；接口层不提供 update / delete。
    """

    __tablename__ = "vis_access_log"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="写入时间", nullable=True, index=True
    )

    visit_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="访客单 id")
    credential_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="凭证 id")
    credential_no: Mapped[str] = mapped_column(String(32), default="", comment="凭证编号", nullable=True)
    visitor_name: Mapped[str] = mapped_column(String(64), default="", comment="访客姓名", nullable=True)
    zone_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="区域 id", index=True)
    zone_name: Mapped[str] = mapped_column(String(64), default="", comment="区域名称", nullable=True)
    direction: Mapped[str] = mapped_column(String(8), default="", comment="in/out", nullable=True)
    event_type: Mapped[str] = mapped_column(
        String(32),
        default="checkin",
        index=True,
        comment="checkin/checkout/zone_enter/zone_leave/denied/tailgating/intrusion",
        nullable=True,
    )
    method: Mapped[str] = mapped_column(String(16), default="qrcode", comment="核验方式", nullable=True)
    result: Mapped[str] = mapped_column(String(8), default="pass", index=True, comment="pass/deny", nullable=True)
    device_id: Mapped[str] = mapped_column(String(64), default="", comment="门禁 / 闸机 / 梯控设备号", nullable=True)
    operator_name: Mapped[str] = mapped_column(String(64), default="", comment="操作人", nullable=True)
    happened_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), index=True, comment="事件时间", nullable=True
    )
    detail: Mapped[str] = mapped_column(Text, default="", comment="明细", nullable=True)
    # --- 模型中心扩列（0.34.0）：只追加表同样扩列，不提供任何改删接口 ---
    zone_level: Mapped[str] = mapped_column(String(16), default="", comment="当时区域分级快照")
    escort_name: Mapped[str] = mapped_column(String(64), default="", comment="陪同人姓名")
    device_surrender: Mapped[str] = mapped_column(String(16), default="", comment="字典 mc_device_deposited（yes/no）")


class VisitorNda(BaseModel):
    """NDA 电子签（CNAS 保密要求：访客进场前签署并留证）。"""

    __tablename__ = "vis_nda"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    nda_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="NDA 编号", nullable=True)
    title: Mapped[str] = mapped_column(String(128), default="", comment="协议标题", nullable=True)
    template: Mapped[str] = mapped_column(String(32), default="standard", comment="模板版本", nullable=True)
    visitor_name: Mapped[str] = mapped_column(String(64), default="", comment="签署人姓名", nullable=True)
    visitor_company: Mapped[str] = mapped_column(String(128), default="", comment="签署人单位", nullable=True)
    signer_title: Mapped[str] = mapped_column(String(64), default="", comment="职务", nullable=True)
    id_no: Mapped[str] = mapped_column(
        NdaIdNo(), default="", comment="证件号（AES-GCM 密文，域 vis-nda-idno；签名载荷用明文）"
    )
    signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="签署时间")
    signature_data: Mapped[str] = mapped_column(
        Text, default="", comment="签名数据（手写签名图片 base64）", nullable=True
    )
    evidence_hash: Mapped[str] = mapped_column(
        String(64), default="", comment="存证哈希（HMAC-SHA256 签名）", nullable=True
    )
    ip: Mapped[str] = mapped_column(String(64), default="", comment="签署 IP", nullable=True)
    # —— B9 密码学绑定：签名须绑定账号 / 时间 / 内容哈希，签名后记录锁定 ——
    signed_by_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="签署人 id（内部账号）")
    signed_by_name: Mapped[str] = mapped_column(String(64), default="", comment="签署人姓名")
    signed_ip: Mapped[str] = mapped_column(String(64), default="", comment="签署真实 IP")
    sign_alg: Mapped[str] = mapped_column(String(16), default="", comment="签名算法（HMAC-SHA256）")
    sign_version: Mapped[str] = mapped_column(
        String(16), default="", comment="签名口径：v1=密码学绑定 / legacy-sha256=存量无密钥哈希"
    )
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="生效时间")
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="失效时间")
    status: Mapped[str] = mapped_column(
        String(16), default="signed", index=True, comment="signed/expired/revoked", nullable=True
    )
    visit_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联访客单")
    staff_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="客户方人员备案 id")
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注", nullable=True)


class VisitorBlacklist(BaseModel):
    """黑名单（闯入 / 尾随 / 失信人员禁止入内）。"""

    __tablename__ = "vis_blacklist"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    visitor_name: Mapped[str] = mapped_column(String(64), default="", index=True, comment="姓名", nullable=True)
    id_no: Mapped[str] = mapped_column(
        BlacklistIdNo(), default="", comment="证件号（AES-GCM 密文，域 vis-blacklist-idno；出参掩码）"
    )
    phone: Mapped[str] = mapped_column(String(32), default="", comment="联系电话", nullable=True)
    company: Mapped[str] = mapped_column(String(128), default="", comment="单位", nullable=True)
    reason: Mapped[str] = mapped_column(String(255), default="", comment="列入原因", nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="生效时间")
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="失效时间")
    source: Mapped[str] = mapped_column(String(32), default="manual", comment="来源", nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default="enabled", index=True, comment="enabled/disabled", nullable=True
    )
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注", nullable=True)


class VisitorSampleHandover(BaseModel):
    """样品 / 样车交接联动（送样人 + 样品条码 + 交接时间 + 接收人，可反查）。"""

    __tablename__ = "vis_sample_handover"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    handover_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="交接单号", nullable=True)
    visit_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="访客单 id")
    sample_no: Mapped[str] = mapped_column(String(64), default="", index=True, comment="样品 / 样车编号", nullable=True)
    sample_name: Mapped[str] = mapped_column(String(128), default="", comment="样品名称", nullable=True)
    barcode: Mapped[str] = mapped_column(String(64), default="", comment="条码", nullable=True)
    sample_type: Mapped[str] = mapped_column(
        String(16), default="sample", comment="sample/vehicle/model", nullable=True
    )
    qty: Mapped[int] = mapped_column(Integer, default=1, comment="数量", nullable=True)
    handover_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="送样人 id")
    handover_user_name: Mapped[str] = mapped_column(String(64), default="", comment="送样人", nullable=True)
    receive_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="接收人 id")
    receive_user_name: Mapped[str] = mapped_column(String(64), default="", comment="接收人", nullable=True)
    handover_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="交接时间", nullable=True
    )
    # 样品三台账收敛（0.27.0）：单向指向样件台账 ast_prototype.id（按编号/条码唯一匹配）
    prototype_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, index=True, comment="样件 ast_prototype.id（显式指定或按编号/条码唯一匹配）"
    )
    prototype_code: Mapped[str] = mapped_column(String(64), default="", comment="样件编号冗余")
    status: Mapped[str] = mapped_column(String(16), default="done", comment="done/returned", nullable=True)
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注", nullable=True)
    shipment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联发运单")


class VipIdNo(EncryptedIdNo):
    """VIP 通行卡持有人证件号（域 `vis-vip-idno`）。"""

    domain = "vis-vip-idno"


class VisitorVipPass(BaseModel):
    """VIP 通行卡（0.86.0）：办公室发放、一定期限内有效、客户自持。

    公司访客逻辑场景 3：VIP 客户车辆进员工停车场、人员直接进园区及可进入区域。
    与单次访客单（`vis_visit`）不同 —— **不绑审批流、期限可跨月、卡由客户持有**；
    过期是读时状态（`valid_to < now`，库里没有 `expired` 值，与计量 statusHint 同套路）。
    """

    __tablename__ = "vis_vip_pass"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    pass_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="VIP 卡编号（VP 取号）")
    holder_name: Mapped[str] = mapped_column(String(64), index=True, comment="持有人姓名")
    holder_phone: Mapped[str] = mapped_column(String(32), default="", comment="持有人电话")
    id_type: Mapped[str] = mapped_column(String(16), default="", comment="证件类型（字典 visitor_id_type）")
    id_no: Mapped[str] = mapped_column(
        VipIdNo(), default="", comment="证件号（AES-GCM 密文，域 vis-vip-idno；出参掩码）"
    )
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联往来单位 id（软引用）")
    customer_name: Mapped[str] = mapped_column(String(128), default="", comment="关联往来单位名")
    card_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="实体卡卡号（办公室制卡）")
    custody: Mapped[str] = mapped_column(String(16), default="self", comment="持有方式 self=客户自持 / guard=门卫保管")
    plate_no: Mapped[str] = mapped_column(String(32), default="", comment="车辆车牌（员工停车场）")
    zone_ids: Mapped[str] = mapped_column(Text, default="", comment="可进入区域 id 列表，逗号分隔")
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="生效时间")
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True, comment="失效时间")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True, comment="active/suspended/revoked")
    issued_by_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="发放人 id")
    issued_by_name: Mapped[str] = mapped_column(String(64), default="", comment="发放人姓名")
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注")


class VisitorAlert(BaseModel):
    """预警：滞留超时、闯入、尾随、越权访问、黑名单命中。"""

    __tablename__ = "vis_alert"
    create_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), comment="创建时间", nullable=True
    )
    update_time: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now(), comment="更新时间", nullable=True
    )
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    visit_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="访客单 id")
    alert_type: Mapped[str] = mapped_column(
        String(32),
        default="overstay",
        index=True,
        comment="overstay/tailgating/intrusion/zone_denied/blacklist",
        nullable=True,
    )
    level: Mapped[str] = mapped_column(String(16), default="medium", comment="low/medium/high", nullable=True)
    zone_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="区域 id")
    zone_name: Mapped[str] = mapped_column(String(64), default="", comment="区域名称", nullable=True)
    message: Mapped[str] = mapped_column(String(255), default="", comment="预警描述", nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="发生时间", nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), default="open", index=True, comment="open/handled/ignored", nullable=True
    )
    handled_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="处理人 id")
    handled_by_name: Mapped[str] = mapped_column(String(64), default="", comment="处理人姓名", nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="处理时间")
    handle_remark: Mapped[str] = mapped_column(Text, default="", comment="处理说明", nullable=True)


class FreightDocNo(EncryptedIdNo):
    """货运车辆司机证件号（域 `vis-freight-docno`）。"""

    domain = "vis-freight-docno"


class VisitorFreight(BaseModel):
    """货运车辆登记（0.87.0，公司访客逻辑场景 4）。

    双墩路大门流程：发货人 H5 提前登记（发货单位 / 运输物品 / 接收人 / 货车车牌）→
    司机到达后证件（身份证 / 驾驶证 / 行驶证 三选一）与手机门卫留存，**车辆不得直接进入园区** →
    收货人到双墩路门口带车辆进入园区 → 离场登记。

    状态机：`registered`（已登记待接车）→ `escorted`（已接车入园）→ `left`（已离场）；
    `registered` 可 `cancelled`（接车前取消）。
    """

    __tablename__ = "vis_freight"
    deleted: Mapped[int] = mapped_column(sa.Integer, default=0, comment="逻辑删除 0/1", nullable=True)

    freight_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="货运登记单号（HY 取号）")
    shipper_company: Mapped[str] = mapped_column(String(128), default="", index=True, comment="发货单位")
    shipper_name: Mapped[str] = mapped_column(String(64), default="", comment="发货人联系人")
    shipper_phone: Mapped[str] = mapped_column(String(32), default="", index=True, comment="发货人联系电话")
    goods_name: Mapped[str] = mapped_column(String(255), default="", comment="运输物品")
    receiver_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="接收人 id（内部账号）")
    receiver_name: Mapped[str] = mapped_column(String(64), default="", comment="接收人姓名")
    plate_no: Mapped[str] = mapped_column(String(32), default="", index=True, comment="货车车牌")
    driver_name: Mapped[str] = mapped_column(String(64), default="", comment="司机姓名")
    driver_phone: Mapped[str] = mapped_column(String(32), default="", comment="司机电话")
    doc_type: Mapped[str] = mapped_column(
        String(16), default="", comment="留存证件类型 idcard/driver_license/vehicle_license"
    )
    doc_no: Mapped[str] = mapped_column(
        FreightDocNo(), default="", comment="证件号（AES-GCM 密文，域 vis-freight-docno；出参掩码）"
    )
    doc_deposited: Mapped[int] = mapped_column(Integer, default=0, comment="证件是否门卫留存 0/1")
    doc_deposited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="证件留存时间")
    phone_deposited: Mapped[int] = mapped_column(Integer, default=0, comment="手机是否门卫留存 0/1")
    phone_deposited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="手机留存时间")
    status: Mapped[str] = mapped_column(
        String(16), default="registered", index=True, comment="registered/escorted/left/cancelled"
    )
    escorted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="接车入园时间")
    left_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="离场时间")
    source: Mapped[str] = mapped_column(String(16), default="wechat", comment="来源 web/wechat/miniprogram")
    public_token: Mapped[str] = mapped_column(
        String(64),
        default="",
        index=True,
        comment="发货人查询令牌（bearer 凭证，不进日志/列表出参；非唯一索引避免空串撞键）",
    )
    remark: Mapped[str] = mapped_column(Text, default="", comment="备注")
    shipment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True, comment="关联项目发运单")
    leg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联运单段")
