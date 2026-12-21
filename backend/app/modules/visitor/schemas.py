"""访客与安全域（B3）入参模型。"""

from datetime import datetime

from pydantic import Field

from app.core.schemas import CamelModel, OptionalDatetime

VISITOR_TYPES = "^(customer|regulator|supplier|courier|temp|outsourced|partner|staff)$"
VISITOR_SOURCES = "^(web|wechat|miniprogram|invite|onsite|partner)$"
ZONE_TYPES = "^(public|welcome|sample|test|prepare|production|tool|datacenter)$"


class ZoneIn(CamelModel):
    """区域与分级维护。"""

    code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=64)
    zone_type: str = Field("public", pattern=ZONE_TYPES)
    security_level: int = Field(1, ge=1, le=4)
    need_extra_approval: bool = False
    need_escort: bool = False
    need_nda: bool = False
    need_dual_person: bool = False
    camera_control: bool = False
    device_binding: str = Field("", max_length=255)
    capacity: int = Field(0, ge=0)
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    remark: str = Field("", max_length=2000)


class VisitIn(CamelModel):
    """访客预约 / 登记（多渠道统一入口）。"""

    visitor_name: str = Field(..., min_length=1, max_length=64)
    visitor_company: str = Field("", max_length=128)
    visitor_type: str = Field("customer", pattern=VISITOR_TYPES)
    id_no: str = Field("", max_length=64)
    phone: str = Field("", max_length=32)
    plate_no: str = Field("", max_length=32)
    host_user_id: int | None = None
    host_name: str = Field("", max_length=64)
    host_dept_id: int | None = None
    host_dept_name: str = Field("", max_length=64)
    purpose: str = Field("", max_length=255)
    source: str = Field("web", pattern=VISITOR_SOURCES)
    zone_ids: str = Field("", max_length=1000, description="可进入区域 id 列表，逗号分隔")
    escort_names: str = Field("", max_length=500, description="陪同与见证人，逗号分隔")
    plan_start: OptionalDatetime = None
    plan_end: OptionalDatetime = None
    staff_id: int | None = None
    customer_id: int | None = None
    customer_name: str = Field("", max_length=128)
    remark: str = Field("", max_length=2000)


class VisitApprovalIn(CamelModel):
    """访客审批：被访人 / 部门 / 敏感区域逐级通过或驳回。"""

    level: str = Field("", max_length=32, description="留空表示按当前待审层级自动推进")
    action: str = Field(..., pattern="^(approve|reject)$")
    comment: str = Field("", max_length=1000)


class VisitCheckIn(CamelModel):
    """签入 / 签出。"""

    method: str = Field("qrcode", pattern="^(qrcode|face|ic|plate|manual)$")
    device_id: str = Field("", max_length=64)
    credential_no: str = Field("", max_length=32)
    remark: str = Field("", max_length=500)


class VisitFrontdeskIn(CamelModel):
    """门岗手续（0.85.0）：证件 / 手机寄存与访客卡发放回收。

    字段全部可选 —— 只提交本次真正要办的项；`None` = 不动该项。
    """

    id_deposit: bool | None = None
    phone_deposit: bool | None = None
    card_no: str = Field("", max_length=32, description="发放访客卡时登记卡号")
    card_return: bool = False


class GuardScanIn(CamelModel):
    """门岗扫码签到（0.85.0）：扫码枪键盘模拟 / 手工粘贴二维码内容。"""

    payload: str = Field(..., min_length=1, max_length=500)


class CredentialVerifyIn(CamelModel):
    """凭证核验（门禁 / 闸机 / 梯控回传）。"""

    credential_no: str = Field(..., min_length=1, max_length=32)
    zone_id: int | None = None
    method: str = Field("qrcode", pattern="^(qrcode|face|ic|plate|manual)$")
    device_id: str = Field("", max_length=64)
    direction: str = Field("in", pattern="^(in|out)$")


class NdaIn(CamelModel):
    """NDA 电子签。"""

    title: str = Field("", max_length=128)
    template: str = Field("standard", max_length=32)
    visitor_name: str = Field(..., min_length=1, max_length=64)
    visitor_company: str = Field("", max_length=128)
    signer_title: str = Field("", max_length=64)
    id_no: str = Field("", max_length=64)
    signature_data: str = Field("", max_length=200000, description="手写签名图片 base64")
    visit_id: int | None = None
    staff_id: int | None = None
    valid_from: OptionalDatetime = None
    valid_to: OptionalDatetime = None
    remark: str = Field("", max_length=500)


class BlacklistIn(CamelModel):
    """黑名单维护。"""

    visitor_name: str = Field(..., min_length=1, max_length=64)
    id_no: str = Field("", max_length=64)
    phone: str = Field("", max_length=32)
    company: str = Field("", max_length=128)
    reason: str = Field("", max_length=255)
    effective_from: OptionalDatetime = None
    effective_to: OptionalDatetime = None
    source: str = Field("manual", max_length=32)
    status: str = Field("enabled", pattern="^(enabled|disabled)$")
    remark: str = Field("", max_length=2000)


class HandoverIn(CamelModel):
    """样品 / 样车交接登记。"""

    visit_id: int | None = None
    sample_no: str = Field(..., min_length=1, max_length=64)
    # 样件台账 ast_prototype.id（0.27.0）：不传则按编号/条码唯一匹配，匹配不到保持未关联
    prototype_id: int | None = None
    sample_name: str = Field("", max_length=128)
    barcode: str = Field("", max_length=64)
    sample_type: str = Field("sample", pattern="^(sample|vehicle|model)$")
    qty: int = Field(1, ge=1)
    handover_user_name: str = Field("", max_length=64)
    receive_user_name: str = Field("", max_length=64)
    remark: str = Field("", max_length=500)


class AlertHandleIn(CamelModel):
    """预警处置。"""

    status: str = Field(..., pattern="^(handled|ignored)$")
    handle_remark: str = Field("", max_length=1000)


# ---------------- 对外免登录自助预约（0.44.0） ----------------

ID_TYPES = "^(idcard|passport|hk_macau|other|)$"


class PublicVisitIn(CamelModel):
    """对外自助预约入参（免登录，微信打开即填）。

    与 `VisitIn` 的差别：**没有 `host_user_id` / `customer_id` / `source` / `escort_names`** ——
    被访人由来访者手填姓名（服务端解析并校验存在且启用），单位只落纯文本，
    来源由服务端按「是否带邀请令牌」判定。**不要**在这里加任何内部 id 字段。
    """

    visitor_name: str = Field(..., min_length=1, max_length=64)
    phone: str = Field(..., min_length=11, max_length=11)
    visitor_company: str = Field(..., min_length=1, max_length=128)
    visitor_type: str = Field("customer", pattern=VISITOR_TYPES)
    id_type: str = Field("", max_length=16, pattern=ID_TYPES)
    id_no: str = Field("", max_length=64)
    plate_no: str = Field("", max_length=32)
    companion_count: int = Field(0, ge=0, le=20)
    companion_names: str = Field("", max_length=500)
    host_name: str = Field("", max_length=64, description="被访人姓名（带邀请令牌时可留空）")
    host_dept: str = Field("", max_length=128, description="同名被访人消歧用")
    purpose: str = Field(..., min_length=1, max_length=255)
    zone_ids: list[int] = Field(..., min_length=1, max_length=20)
    plan_start: datetime
    plan_end: datetime
    nda_signed: bool = False
    remark: str = Field("", max_length=500)
    invite_token: str = Field("", max_length=200)


class PublicLookupIn(CamelModel):
    """凭「预约单号 + 手机号」换查询令牌。"""

    visit_no: str = Field(..., min_length=1, max_length=32)
    phone: str = Field(..., min_length=11, max_length=11)


class PublicCancelIn(CamelModel):
    """访客自助取消。"""

    remark: str = Field("", max_length=200)


# ---------------- VIP 通行卡（0.86.0） ----------------

VIP_CUSTODY = "^(self|guard)$"


class VipPassIn(CamelModel):
    """VIP 通行卡发放 / 编辑：办公室制卡，期限可跨月，客户自持。"""

    holder_name: str = Field(..., min_length=1, max_length=64)
    holder_phone: str = Field("", max_length=32)
    # 编辑时 **不传 / None = 保持原值**（前端回显的是掩码，不能拿掩码回写）；空串 = 显式清空
    id_type: str | None = Field(None, max_length=16, pattern=ID_TYPES)
    id_no: str | None = Field(None, max_length=64)
    customer_id: int | None = None
    customer_name: str = Field("", max_length=128)
    card_no: str = Field("", max_length=32, description="实体卡卡号（办公室制卡后登记）")
    custody: str = Field("self", pattern=VIP_CUSTODY)
    plate_no: str = Field("", max_length=32, description="车辆车牌（员工停车场）")
    zone_ids: list[int] = Field(default_factory=list, max_length=20, description="可进入区域")
    valid_from: OptionalDatetime = None
    valid_to: OptionalDatetime = None
    remark: str = Field("", max_length=500)


class VipPassVerifyIn(CamelModel):
    """门岗核验 VIP 卡：卡号或编号。"""

    identifier: str = Field(..., min_length=1, max_length=64)
    device_id: str = Field("", max_length=64)


# ---------------- 货运车辆登记（0.87.0） ----------------

FREIGHT_DOC_TYPE_PATTERN = "^(idcard|driver_license|vehicle_license|)$"


class FreightIn(CamelModel):
    """货运登记（内网录入入口；对外 H5 走 `PublicFreightIn`）。"""

    shipper_company: str = Field(..., min_length=1, max_length=128)
    shipper_name: str = Field("", max_length=64)
    shipper_phone: str = Field("", max_length=32)
    goods_name: str = Field(..., min_length=1, max_length=255)
    receiver_user_id: int | None = None
    receiver_name: str = Field("", max_length=64)
    receiver_dept: str = Field("", max_length=128)
    plate_no: str = Field(..., min_length=1, max_length=32)
    driver_name: str = Field("", max_length=64)
    driver_phone: str = Field("", max_length=32)
    remark: str = Field("", max_length=500)


class FreightDepositIn(CamelModel):
    """门岗留存：司机证件（三选一）与手机。传了才动。"""

    doc_type: str = Field("", pattern=FREIGHT_DOC_TYPE_PATTERN)
    doc_no: str = Field("", max_length=64)
    doc_deposited: bool | None = None
    phone_deposited: bool | None = None


class PublicFreightIn(CamelModel):
    """对外免登录货运登记（发货人扫码填写）。

    接收人手填姓名 + 服务端解析（与对外访客预约同口径，不做独立校验端点）。
    """

    shipper_company: str = Field(..., min_length=1, max_length=128)
    shipper_name: str = Field("", max_length=64)
    shipper_phone: str = Field(..., min_length=11, max_length=11)
    goods_name: str = Field(..., min_length=1, max_length=255)
    receiver_name: str = Field(..., min_length=1, max_length=64)
    receiver_dept: str = Field("", max_length=128)
    plate_no: str = Field(..., min_length=1, max_length=32)
    driver_name: str = Field("", max_length=64)
    driver_phone: str = Field("", max_length=32)
    remark: str = Field("", max_length=500)


class PublicFreightLookupIn(CamelModel):
    """凭「货运单号 + 手机号」换查询令牌。"""

    freight_no: str = Field(..., min_length=1, max_length=32)
    phone: str = Field(..., min_length=11, max_length=11)


class PublicFreightCancelIn(CamelModel):
    """发货人自助取消（仅接车前）。"""

    remark: str = Field("", max_length=200)
