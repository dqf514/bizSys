"""二维码 SVG 生成（跨域公共工具，0.48.0 起从 `visitor/qr.py` 提出来）。

用纯 Python 的 `segno`（无二进制依赖、无外部服务），**只生成不识别**：

- 载荷一律是**短链**（把数据塞进二维码等于把内部标识印在标签上，且换域名即失效）；
- 前端**不要用 `<img src>` 直连**（`<img>` 不会带 Authorization 头），要用 `http.request`
  以 `responseType: 'blob'` 取回再 `URL.createObjectURL` 渲染；
- 路由层自己包 `Response(content=svg, media_type="image/svg+xml")` ——
  `core/route.py::EnvelopeRoute._is_wrappable` 只包 `application/json`，SVG 原样放行。
"""

import segno

#: 二维码边距（模块数），太小会影响识别率
BORDER = 2


def qr_svg(payload: str, scale: int = 6) -> str:
    """生成二维码 SVG 文本（白底黑码）。"""
    qr = segno.make(payload, error="m")
    return qr.svg_inline(scale=scale, border=BORDER)
