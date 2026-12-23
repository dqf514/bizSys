"""业务异常与全院异常处理 → 统一错误响应体。"""

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from app.common.impact import ImpactPreview
from app.core import response as R

logger = logging.getLogger("bizsys")


class BizException(Exception):
    """业务异常：code 见 app.core.response 错误码注册表。"""

    def __init__(self, code: int, message: str | None = None, http_status: int = 200, data=None):
        self.code = code
        self.message = message or R.DEFAULT_MESSAGES.get(code, "错误")
        self.http_status = http_status
        self.data = data
        super().__init__(self.message)


def _trace_id(request: Request) -> str:
    return getattr(request.state, "trace_id", uuid.uuid4().hex[:16])


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BizException)
    async def _biz(request: Request, exc: BizException):
        return JSONResponse(
            status_code=exc.http_status,
            content=R.err(exc.code, exc.message, _trace_id(request), exc.data),
        )

    @app.exception_handler(ImpactPreview)
    async def _impact_preview(request: Request, exc: ImpactPreview):
        """删除预演（`?dry_run=1`）：**不是错误**，按正常信封返回影响清单。"""
        return JSONResponse(
            status_code=200,
            content=R.ok(
                {"dryRun": True, "impact": exc.impact, "title": exc.title},
                _trace_id(request),
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        """422：既给一句可读摘要，也给**结构化字段错误**。

        旧实现把 `exc.errors()[:5]` 用 `"; "` 拍平成一个字符串、`data=None`：
        ① 字段数组在服务端即被销毁，前端无法把错误挂到对应 `el-form-item`；
        ② 第 6 个起的错误被静默丢弃，用户只看到前 5 条；
        ③ 摘要里的 `"; "` 与字段名/消息内容无法可靠切分。
        现在 `data.errors` 给全量结构化条目（`field` 是点号路径，`message` 是
        Pydantic 原文），前端 `parseValidationMessage` / `useServerFieldErrors` 已就绪。
        """
        errors = exc.errors()
        structured = [
            {
                "field": ".".join(str(x) for x in e.get("loc", []) if x != "body"),
                "message": str(e.get("msg") or ""),
                "type": str(e.get("type") or ""),
            }
            for e in errors
        ]
        detail = "; ".join(f"{item['field']}: {item['message']}" for item in structured[:5])
        return JSONResponse(
            status_code=422,
            content=R.err(
                R.GENERIC_PARAM,
                detail or None,
                _trace_id(request),
                {"errors": structured, "total": len(structured)},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        """未知路由 / 方法不允许等 HTTP 级错误也返回统一信封（M4/审计低项 7）。"""
        code = R.GENERIC_NOT_FOUND if exc.status_code == 404 else R.GENERIC_PARAM
        message = exc.detail if isinstance(exc.detail, str) and exc.detail else None
        return JSONResponse(
            status_code=exc.status_code,
            content=R.err(code, message, _trace_id(request)),
        )

    @app.exception_handler(StaleDataError)
    async def _stale_data(request: Request, exc: StaleDataError):
        """ORM 乐观锁（version_id_col）冲突：另一个事务已先写入同一行，整笔回滚并提示刷新。"""
        logger.warning("optimistic lock conflict trace=%s", _trace_id(request))
        return JSONResponse(
            status_code=409,
            content=R.err(
                R.GENERIC_OPTIMISTIC_LOCK,
                R.DEFAULT_MESSAGES.get(R.GENERIC_OPTIMISTIC_LOCK),
                _trace_id(request),
            ),
        )

    @app.exception_handler(Exception)
    async def _unknown(request: Request, exc: Exception):
        logger.exception("unhandled error trace=%s", _trace_id(request))
        return JSONResponse(
            status_code=500,
            content=R.err(R.GENERIC_SYSTEM, None, _trace_id(request)),
        )
