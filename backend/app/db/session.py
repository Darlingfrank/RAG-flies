"""Async database engine / session factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import settings

engine: AsyncEngine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    autoflush=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: yields a request-scoped AsyncSession."""
    async with AsyncSessionLocal() as session:
        yield session


@asynccontextmanager
async def task_session() -> AsyncIterator[AsyncSession]:
    """Celery 任务专用 session：每个任务一套独立 engine，用完即 dispose。

    为什么不能复用模块级 `engine`：
    Celery 用 `--pool=threads --concurrency=N` 时，N 个任务线程各自调用
    `asyncio.run()`，拿到的是**互不相同的 event loop**。而模块级 engine 的
    连接池会把连接绑定到「创建它的那个 loop」上，跨 loop 复用时 asyncpg
    直接报 `got Future attached to a different loop`。

    这里用 NullPool（不池化）+ 任务结束即 dispose，让每个任务都从零建连、
    结束即断开。代价是每任务多几次 TCP 握手，换来并发安全。
    """
    task_engine = create_async_engine(
        settings.database_url,
        echo=False,
        poolclass=NullPool,
    )
    factory = async_sessionmaker(
        bind=task_engine,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        async with factory() as session:
            yield session
    finally:
        await task_engine.dispose()
