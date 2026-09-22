"""健康检查接口: 验证后端、数据库、COS 连通性。"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import ConfigurationError
from app.core.logging import get_logger
from app.storage.cos_client import get_cos_client

logger = get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"])

HealthStatusValue = Literal["ok", "error", "not_configured"]


class HealthStatus(BaseModel):
    status: HealthStatusValue
    detail: str | None = None


@router.get("", response_model=HealthStatus, operation_id="healthApp")
async def health() -> HealthStatus:
    return HealthStatus(status="ok")


@router.get("/db", response_model=HealthStatus, operation_id="healthDb")
async def health_db(session: DbSession) -> HealthStatus:
    try:
        result = await session.execute(text("SELECT 1"))
        result.scalar_one()
        return HealthStatus(status="ok")
    except Exception as exc:
        logger.exception("DB health check failed")
        return HealthStatus(status="error", detail=str(exc))


@router.get("/cos", response_model=HealthStatus, operation_id="healthCos")
async def health_cos() -> HealthStatus:
    # Check configuration first so an unconfigured deployment is reported as
    # not_configured rather than as a hard error.
    if not settings.cos_configured:
        return HealthStatus(status="not_configured", detail="COS 凭据未在 .env 中配置")

    try:
        ok = await get_cos_client().ping()
    except ConfigurationError as exc:
        return HealthStatus(status="not_configured", detail=exc.message)
    except Exception as exc:
        logger.exception("COS health check failed")
        return HealthStatus(status="error", detail=str(exc))

    if ok:
        return HealthStatus(status="ok")
    return HealthStatus(status="error", detail="COS ping 失败，详见服务端日志")


@router.get("/live", response_model=HealthStatus, operation_id="healthLive")
async def health_live() -> HealthStatus:
    """进程存活探测，不触碰任何外部依赖。"""
    return HealthStatus(status="ok", detail="service is up")
