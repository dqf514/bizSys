"""系统设置接口 Schemas。"""

from pydantic import Field

from app.core.schemas import CamelModel


class WecomIn(CamelModel):
    enabled: bool = False
    corp_id: str = Field(default="", max_length=64)
    agent_id: str = Field(default="", max_length=32)
    secret: str = Field(default="", max_length=128)  # 空串 = 不修改
    callback_url: str = Field(default="", max_length=255)


# ---------------- 消息通道（邮件 SMTP / 短信） ----------------


class EmailIn(CamelModel):
    host: str = Field(default="", max_length=128)
    port: int = Field(default=0, ge=0, le=65535)  # 0 = 按 security 取默认端口
    security: str = Field(default="ssl", pattern=r"^(ssl|starttls|none)$")
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=128)  # 空串 = 不修改
    sender: str = Field(default="", max_length=128)


class SmsAliyunIn(CamelModel):
    access_key_id: str = Field(default="", max_length=128)
    access_key_secret: str = Field(default="", max_length=128)  # 空串 = 不修改
    sign_name: str = Field(default="", max_length=64)
    template_code: str = Field(default="", max_length=64)


class SmsTencentIn(CamelModel):
    secret_id: str = Field(default="", max_length=128)
    secret_key: str = Field(default="", max_length=128)  # 空串 = 不修改
    sdk_app_id: str = Field(default="", max_length=64)
    sign_name: str = Field(default="", max_length=64)
    template_id: str = Field(default="", max_length=64)


class SmsHuaweiIn(CamelModel):
    app_key: str = Field(default="", max_length=128)
    app_secret: str = Field(default="", max_length=128)  # 空串 = 不修改
    sender: str = Field(default="", max_length=64)
    template_id: str = Field(default="", max_length=64)


class SmsCustomHttpIn(CamelModel):
    url: str = Field(default="", max_length=255)
    param_template: str = Field(default="", max_length=512)  # JSON 模板，{phone}/{code} 占位
    auth_header: str = Field(default="", max_length=255)  # 空串 = 不修改


class SmsIn(CamelModel):
    provider: str = Field(default="", pattern=r"^(|aliyun|tencent|huawei|custom_http)$")
    aliyun: SmsAliyunIn | None = None
    tencent: SmsTencentIn | None = None
    huawei: SmsHuaweiIn | None = None
    custom_http: SmsCustomHttpIn | None = None


class MessagingIn(CamelModel):
    email: EmailIn | None = None
    sms: SmsIn | None = None


class MessagingTestIn(CamelModel):
    channel: str = Field(pattern=r"^(sms|email)$")
    target: str = Field(min_length=1, max_length=128)


class WecomCallbackIn(CamelModel):
    code: str = Field(min_length=1, max_length=128)
    state: str = Field(min_length=1, max_length=64)


class AiIn(CamelModel):
    """AI 集成（OpenAI 兼容端点）：api_key 空串 = 不修改。vision_model 空 = 复用 model。"""

    enabled: bool = False
    base_url: str = Field(default="", max_length=255)
    api_key: str = Field(default="", max_length=255)
    model: str = Field(default="", max_length=64)
    vision_model: str = Field(default="", max_length=64)
    timeout: int = Field(default=30, ge=1, le=300)
    # 出网域名白名单（防管理员级 SSRF）。None = 不修改；[] = 清空（回落「只允许公网地址」）。
    base_url_allowlist: list[str] | None = None


class SettingsIn(CamelModel):
    site_name: str | None = Field(default=None, max_length=128)
    wecom: WecomIn | None = None
    messaging: MessagingIn | None = None
    ai: AiIn | None = None


class AutomationFlowIn(CamelModel):
    """流程开关项：bizType + enabled。"""

    biz_type: str = Field(default="", max_length=64)
    enabled: bool = True


class AutomationEventIn(CamelModel):
    """事件触发开关项：key + enabled。"""

    key: str = Field(default="", max_length=128)
    enabled: bool = True


class SlaIn(CamelModel):
    """审批 SLA 配置（0.62.0，FB202612170001 §2.5）：超时提醒 / 升级阈值。"""

    enabled: bool = True
    reminder_hours: float = Field(default=48.0, gt=0, le=720)
    escalation_hours: float = Field(default=96.0, gt=0, le=720)


class AutomationIn(CamelModel):
    """流程与事件开关保存体（F5）。sla 未传 = 不动 SLA 配置。"""

    flows: list[AutomationFlowIn] | None = None
    events: list[AutomationEventIn] | None = None
    sla: SlaIn | None = None


class EmailLoginIn(CamelModel):
    """邮箱验证码登录 + 域名白名单自动注册（B14）。未传的键保持不变。"""

    enabled: bool | None = None
    auto_register: bool | None = None
    notify_admins: bool | None = None
    #: 允许的企业邮箱后缀；传空数组 = 清空白名单（此时若仍启用总开关会被拒绝）
    domains: list[str] | None = None


class SsoIn(CamelModel):
    """SSO 联合认证（bizSys → MeetingRoom）保存体。"""

    enabled: bool = False
    #: 目标系统对外地址；服务端据此拼装跳转链接，不接受前端传入 redirect
    base_url: str = Field(default="", max_length=255)
    #: 票据有效期（秒），10–300
    ticket_ttl: int = Field(default=60, ge=10, le=300)


# ---------------- 全站上传设置（0.58.0） ----------------


class UploadSettingsIn(CamelModel):
    """总设置保存体。未传的键保持不变；``allowedExt=[]`` 清空（回落环境变量）、``maxMb=0`` 同理。"""

    allowed_ext: list[str] | None = None
    max_mb: int | None = Field(default=None, ge=0, le=4096)


class UploadModuleOverrideIn(CamelModel):
    """分项设置保存体。未传的键保持不变；``allowedExt=[]`` / ``maxMb=0`` 清除该项（继承总设置）。"""

    allowed_ext: list[str] | None = None
    max_mb: int | None = Field(default=None, ge=0, le=4096)
