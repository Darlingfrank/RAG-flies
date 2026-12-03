"""Business exception hierarchy.

All errors raised by application code should derive from AppException so that
a single FastAPI exception handler can convert them into a JSON response.
"""

from http import HTTPStatus


class AppException(Exception):
    """Base class for business exceptions."""

    code: str = "internal_error"
    message: str = "服务内部错误"
    status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR

    # Alias kept for compatibility with handlers that read http_status.
    @property
    def http_status(self) -> int:
        return self.status_code

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
    ) -> None:
        if message is not None:
            self.message = message
        if code is not None:
            self.code = code
        super().__init__(self.message)


class ValidationError(AppException):
    code = "validation_error"
    message = "参数校验失败"
    status_code = HTTPStatus.BAD_REQUEST


class NotFoundError(AppException):
    code = "not_found"
    message = "资源不存在"
    status_code = HTTPStatus.NOT_FOUND


class PermissionDeniedError(AppException):
    code = "permission_denied"
    message = "无权访问该资源"
    status_code = HTTPStatus.FORBIDDEN


class UnauthorizedError(AppException):
    """未认证 / 凭证无效；前端拦截器看到 401 会清登录态并跳转 /login。"""

    code = "unauthorized"
    message = "请先登录"
    status_code = HTTPStatus.UNAUTHORIZED


class ConflictError(AppException):
    code = "conflict"
    message = "资源冲突"
    status_code = HTTPStatus.CONFLICT


class RateLimitedError(AppException):
    """滑动窗口限流命中。"""

    code = "rate_limited"
    message = "请求过于频繁，请稍后再试"
    status_code = HTTPStatus.TOO_MANY_REQUESTS


class ConfigurationError(AppException):
    code = "configuration_error"
    message = "服务配置缺失"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
