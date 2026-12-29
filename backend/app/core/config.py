"""应用配置（pydantic-settings，读 .env / 环境变量）。"""

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "dev"
    debug: bool = False
    # 日志格式：text（默认人读）/ json（结构化 JSON 行，含 traceId，供 ELK/Loki 采集）
    log_format: str = "text"
    # 慢请求告警阈值（毫秒）：超过即打 WARNING 日志并计入运行指标
    slow_request_ms: int = 1500
    # Windows 桌面客户端安装包默认下载地址（GitHub Releases 固定资产名，匿名可下载）
    # 可被 sys_config 的 client.download_url 覆盖
    client_download_url: str = (
        "https://github.com/dqf514/bizSys/releases/download/desktop-latest/bizSys-Client-Setup.exe"
    )
    # 应用版本号（语义化版本）：必须与 CHANGELOG.md 顶部版本、frontend/package.json、
    # backend/pyproject.toml 三处一致（tests/test_changelog.py 校验）
    app_version: str = "0.109.0"

    db_url: str = "mysql+pymysql://root:bizsys123@127.0.0.1:3307/bizsys?charset=utf8mb4"
    # MySQL session time_zone：显式指定如 "+08:00"；默认留空跟随 Python 本地时区偏移（与 datetime.now 对齐）
    db_timezone: str = ""
    # 生产首次建 admin 的初始密码：留空则生成随机密码仅打印一次，绝不使用默认 Admin@123456
    admin_initial_password: str = ""
    redis_url: str = "redis://127.0.0.1:6379/0"

    jwt_secret: str = "dev-secret-change-me-0123456789abcdef"  # 仅开发默认值，生产必须经 JWT_SECRET 环境变量更换
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15

    # —— 根密钥分离（B9 加固）——
    # 历史上审计链 HMAC、电子签名、配置加密、PII 加密全部由 jwt_secret 一处派生：
    # 一旦 jwt_secret 泄露（.env / 备份包 / 镜像层），攻击者同时获得伪造超管 JWT、
    # 解密全部身份证号、伪造 NDA 与报告签章、重算整条审计链并重签锚点的能力，
    # C1/C2/C3 三条控制点同时失效。下面四个独立根密钥就是为切断这条链而设。
    #
    # 全部留空 = 回落 jwt_secret，派生结果与历史**逐字节一致**（零迁移、存量密文/签名/链照常可验）。
    # 生产建议四个都配（各 ≥32 字节随机值），配了哪个，对应用途的 key_version 就升到 v2。
    audit_chain_key: str = ""  # AUDIT_CHAIN_KEY：审计哈希链 + 锚点签名
    evidence_sign_key: str = ""  # EVIDENCE_SIGN_KEY：NDA / 报告签章 HMAC
    pii_key: str = ""  # PII_KEY：身份证号 / 银行卡号等个人信息 AES-GCM
    config_secret_key: str = ""  # CONFIG_SECRET_KEY：sys_config 密钥加密
    # 登录页「记住登录状态」两档口径：
    #   remember=true  → refresh token 30 天（跨浏览器重启免登录）
    #   remember=false → refresh token 12 小时（仅本次浏览器会话，前端存 sessionStorage）
    refresh_token_expire_days: int = 30
    refresh_token_expire_hours: int = 12

    upload_dir: str = "./uploads"
    upload_max_mb: int = 50
    upload_allowed_ext: str = "pdf,doc,docx,xls,xlsx,ppt,pptx,txt,md,csv,rtf,jpg,jpeg,png,webp,gif,bmp,zip"
    # 数模文件（模型中心 0.36.0）：GB 级，**不进统一附件** `sys_attachment`，落
    # `uploads/digital_asset/`（软删不删盘，回收站彻底删除时由 purge hook 清盘）。
    digital_asset_max_mb: int = 2048
    digital_asset_allowed_ext: str = "igs,iges,catpart,catproduct,stp,step,stl,ply,pcd,xyz,zip,rar,7z"
    audit_anchor_dir: str = "./data/audit-anchor"  # 审计链锚点文件（DB 之外，可发现整链重写）
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    portal_token_expire_minutes: int = 720  # 门户 access token 默认 12 小时，支持 refresh 轮换与吊销
    portal_base_url: str = ""  # 门户对外地址（访客通行二维码短链用）；留空则取请求来源
    # 资产标签二维码短链的对外地址（0.48.0 扫码盘点）；留空依次回落 portal_base_url → 请求地址。
    # **刻意不读 Origin / Referer 头** —— 那等于把调用方可控的地址印到资产标签上。
    asset_label_base_url: str = ""
    portal_refresh_expire_days: int = 7  # 门户 refresh token 有效期（存 Redis）

    # 反向代理链（真实客户端 IP）：审计日志要记访问者的公网 IP，而不是 nginx / 网关容器 IP。
    # 详见 app/core/client_ip.py。
    trust_proxy_headers: bool = True  # 总开关；关掉则一律用 TCP 对端地址
    trusted_proxy_hops: int = 2  # 受控代理跳数（从 X-Forwarded-For 右侧往左数）；0 = 不信任代理头
    trusted_proxy_cidrs: str = ""  # 可选：显式受信任代理的 IP/CIDR 列表；填了则以网段判定（优先于跳数）

    # —— 备份 / 恢复 ——
    # 备份根目录白名单：`maintenance/backup.py` 的 `backup.dir` 只能在该根目录下
    # （留空 = 用默认 `./backups`），避免管理员把备份写到容器内任意路径。
    backup_root_dir: str = "./backups"
    # 备份全局锁不可用（Redis 挂 / 抢锁失败）时是否**允许无锁执行备份**。
    # 默认 False = 宁可本次不备份，也不让两个调度器同时写同一个备份文件。
    # 显式开启会失去「同一时刻只有一个备份在跑」的保护，仅用于应急。
    backup_allow_no_lock: bool = False

    # —— 企微扫码登录 redirect_uri 白名单 ——
    # 未鉴权的 `GET /auth/wecom/authorize` 会把调用方给的 redirect_uri 原样透传进企微
    # 扫码 URL（开放重定向 + 登录态被钓）。留空 = 回落 `portal_base_url` 的 host；
    # 多个用逗号分隔，可写 host 或完整 origin。
    wecom_redirect_allowed_hosts: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_ext_set(self) -> set[str]:
        return {e.strip().lower() for e in self.upload_allowed_ext.split(",") if e.strip()}

    @property
    def digital_asset_ext_set(self) -> set[str]:
        return {e.strip().lower() for e in self.digital_asset_allowed_ext.split(",") if e.strip()}

    @property
    def is_dev(self) -> bool:
        return self.env in ("dev", "sit", "test")

    @property
    def wecom_redirect_host_list(self) -> list[str]:
        """企微 redirect_uri 允许的 host 列表。

        优先级：显式 `WECOM_REDIRECT_ALLOWED_HOSTS` > 门户地址的 host + `CORS_ORIGINS` 的 host。
        后两者都是**管理员配置的本站前端 origin**（`Login.vue` 固定传
        `${window.location.origin}/login`），所以默认不会打断现有企微登录，
        但仍然挡掉攻击者自己的域名。列表为空 = 拒绝一切自定义 redirect_uri。
        """
        from urllib.parse import urlparse

        raw = [h.strip() for h in self.wecom_redirect_allowed_hosts.split(",") if h.strip()]
        if raw:
            return raw
        hosts: list[str] = []
        for origin in [self.portal_base_url, *self.cors_origin_list]:
            host = (urlparse(origin).hostname or "") if origin else ""
            if host and host not in hosts:
                hosts.append(host)
        return hosts

    @model_validator(mode="after")
    def validate_production_security(self):
        if not self.is_dev and (
            len(self.jwt_secret.encode("utf-8")) < 32
            or self.jwt_secret in {"change-me-in-prod", "dev-secret-change-me-0123456789abcdef"}
        ):
            raise ValueError("生产环境 JWT_SECRET 必须为至少 32 字节的随机强密钥")
        # 独立根密钥一旦配置就必须是强密钥 —— 弱密钥比不配更危险（以为已分离实则好猜）
        for field in ("audit_chain_key", "evidence_sign_key", "pii_key", "config_secret_key"):
            value = (getattr(self, field, "") or "").strip()
            if value and len(value.encode("utf-8")) < 32:
                raise ValueError(f"生产环境 {field.upper()} 必须为至少 32 字节的随机强密钥")
            if value and value == self.jwt_secret:
                raise ValueError(f"{field.upper()} 不得与 JWT_SECRET 相同（根密钥分离的意义即在此）")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
