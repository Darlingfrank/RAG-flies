"""FastAPI 应用入口。"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.error_handlers import register_error_handlers
from app.api.routes import (
    auth,
    chat,
    documents,
    evaluations,
    health,
    roles,
    users,
)
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import configure_observability
from app.db.seed import seed_default_admin


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期钩子：启动时做种子初始化，启动期间维护 MCP session manager。

    `mcp.session_manager.run()` 是 FastMCP streamable HTTP 必须的后台任务组，
    没有它工具调用会因 ASGI scope 缺失抛 RuntimeError；与 lifespan 绑定保证
    应用退出时干净收尾。
    """
    from app.mcp_server import knowledge_mcp

    logger = get_logger(__name__)
    if not settings.jwt_secret:
        # 教学场景刻意不阻断启动，但提示学员补配
        logger.error("JWT_SECRET 未配置，登录功能将不可用。请在 .env 中设置 JWT_SECRET")
    try:
        await seed_default_admin()
    except Exception:
        logger.exception("种子初始化失败；后续可重新启动重试")
    async with knowledge_mcp.session_manager.run():
        yield


def create_app() -> FastAPI:
    # 必须在任何可能导入 docling / huggingface_hub 的代码之前执行：
    # bootstrap 把 .env 里 HF_ENDPOINT 之类变量注入 os.environ，
    # 而 HuggingFace 系库是在导入时读取这些环境变量的。
    from app.core.bootstrap import bridge_env

    injected = bridge_env()

    configure_logging()
    # 顺序要在 configure_logging 之后、其它任何业务模块 import 之前，
    # 确保 LangSmith SDK 一旦被业务代码触发就能读到正确的环境变量。
    configure_observability()
    logger = get_logger(__name__)

    if injected:
        logger.info("env bridged from .env: %s", ", ".join(injected))
    hf_endpoint = os.environ.get("HF_ENDPOINT")
    if hf_endpoint:
        logger.info("HF_ENDPOINT = %s", hf_endpoint)
    else:
        logger.warning(
            "HF_ENDPOINT 未设置，HuggingFace 模型下载将走官方站（国内较慢）"
        )

    app = FastAPI(title=settings.app_name, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(app)
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(users.router, prefix="/api")
    app.include_router(roles.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(evaluations.router, prefix="/api")

    # 延迟到 bridge_env() 之后导入：MCP 工具会间接导入 docling / HuggingFace，
    # 必须先把 .env 中的 HF_ENDPOINT 注入 os.environ。
    from app.mcp_server import knowledge_mcp

    # MCP Server 同进程挂载到 /mcp；外部 Agent 用 Streamable HTTP transport 调用，
    # 鉴权复用 Authorization: Bearer JWT。
    app.mount("/mcp", knowledge_mcp.streamable_http_app(), name="mcp")

    logger.info("app initialized: %s", settings.app_name)
    return app


app = create_app()
