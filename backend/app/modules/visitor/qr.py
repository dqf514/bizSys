"""通行凭证二维码（F6）。

用纯 Python 的 `segno` 生成 SVG（无二进制依赖、无外部服务）：

- 载荷是**短链** `{门户地址}/portal/visits/{id}/pass?code={凭证码}`，方便微信转发；
- 前端**不用 `<img src>` 直连**（`<img>` 不会带 Authorization 头），而是走
  `portalHttp` 以 `responseType: 'blob'` 取回再 `URL.createObjectURL` 渲染。

生成实现 0.48.0 起收敛到 `app/common/qr.py`（资产标签二维码共用），本模块只保留访客载荷。
"""

from app.common.qr import BORDER, qr_svg  # noqa: F401 —— 保持既有 `from ...qr import qr_svg` 入口


def credential_payload(base_url: str, visit_id: int, code: str) -> str:
    """构造凭证二维码载荷（门户短链）。"""
    base = (base_url or "").rstrip("/")
    return f"{base}/portal/visits/{visit_id}/pass?code={code}"
