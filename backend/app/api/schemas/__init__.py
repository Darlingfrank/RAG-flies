"""API schemas package.

拆成按资源划分的模块，避免单文件膨胀。
"""

from app.api.schemas.common import (
    DocumentStatusValue,
    PageQuery,
    PageSizeQuery,
)
from app.api.schemas.documents import (
    CONTENT_EXCERPT_LIMIT,
    DocumentChunkDetail,
    DocumentChunkListResponse,
    DocumentChunkRead,
    DocumentChunkStats,
    DocumentListResponse,
    DocumentRead,
)

__all__ = [
    "CONTENT_EXCERPT_LIMIT",
    "DocumentChunkDetail",
    "DocumentChunkListResponse",
    "DocumentChunkRead",
    "DocumentChunkStats",
    "DocumentListResponse",
    "DocumentRead",
    "DocumentStatusValue",
    "PageQuery",
    "PageSizeQuery",
]
