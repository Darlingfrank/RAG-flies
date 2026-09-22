"""Unify exceptions into HTTP responses.

Converts AppException and any unhandled Exception into a {code, message} JSON
body, so stack traces are never leaked to the client.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import AppException
from app.core.logging import get_logger

logger = get_logger(__name__)


async def _app_exception_handler(_: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled exception at %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"code": "internal_error", "message": "服务内部错误"},
    )


def register_error_handlers(app: FastAPI) -> None:
    # Starlette 的类型签名要求 handler 接受 Exception；
    # 运行时会按注册的类精确匹配，这里收窄参数类型是有意为之。
    app.add_exception_handler(
        AppException,
        _app_exception_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(Exception, _unhandled_exception_handler)
