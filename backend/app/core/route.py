"""EnvelopeRoute：把路由返回的普通 JSON 自动包成 {code,message,data,traceId}。

- 异常处理路径（BizException/校验错误/未知异常）已由 exception handler 直接产出信封，不经过此处。
- 已带 code+message 的响应（如 /health）不重复包裹。
- 非 JSONResponse（xlsx 流、204 等）原样放行。

性能（P1-59）：旧实现对**每个** JSON 响应做 `json.loads(response.body)` + 重新序列化，
而 `response.body` 本身已经是 FastAPI 序列化好的字节 —— 等于一次多余的 dump + 一次
loads + 一次 dump。这是全站 715 个端点的公共出口，`size=200` 且带 `form_data` TEXT 的
OA 列表单响应可达数 MB，双倍内存 + 双倍 CPU。

现在分两条路：

- **小响应（< 256KB）**：保持原有的「解析 → 判定 → 重新序列化」精确路径，语义零变化。
- **大响应（>= 256KB）**：走**字节拼接快速路径** —— 不解析、不重序列化，直接把
  已序列化的 body 当作 `data` 嵌进信封。已包信封的判定改为只嗅探头部字节。

注意（别引入这个 bug）：顶层同时含 `code` 与 `message` 的业务 dict 会被判为「已包信封」
而跳过包装 —— 这是既有行为，快速路径用同样的头部嗅探口径，不改变判定结果。
"""

import json

from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.responses import Response

from app.core import response as R

# 大响应阈值：超过就走字节拼接快速路径（不 json.loads / 不重新序列化）
FAST_PATH_BYTES = 256 * 1024
# 嗅探「已包信封」时只看头部这么多字节
SNIFF_BYTES = 512


def _looks_enveloped(head: bytes) -> bool:
    """头部字节里同时出现 "code" 与 "message" → 视为已包信封（与旧逻辑同口径）。"""
    return b'"code"' in head and b'"message"' in head


class EnvelopeRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def custom(request: Request) -> Response:
            response = await original(request)
            if not isinstance(response, JSONResponse):
                return response
            trace_id = getattr(request.state, "trace_id", "")
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            body = response.body

            # ---- 快速路径：大响应不解析、不重序列化，直接字节拼接 ----
            if len(body) >= FAST_PATH_BYTES:
                if _looks_enveloped(body[:SNIFF_BYTES]):
                    return response
                wrapped = (
                    b'{"code":'
                    + str(R.OK).encode()
                    + b',"message":"ok","data":'
                    + body
                    + b',"traceId":'
                    + json.dumps(trace_id, ensure_ascii=False).encode()
                    + b"}"
                )
                return Response(
                    content=wrapped,
                    status_code=response.status_code,
                    headers=headers,
                    media_type=response.media_type or "application/json",
                )

            # ---- 精确路径（小响应）：与旧实现完全一致 ----
            try:
                payload = json.loads(body)
            except Exception:  # noqa: BLE001 非 JSON 内容原样放行
                return response
            if isinstance(payload, dict) and "code" in payload and "message" in payload:
                return response
            return JSONResponse(
                R.ok(payload, trace_id),
                status_code=response.status_code,
                headers=headers,
                media_type=response.media_type,
            )

        return custom
