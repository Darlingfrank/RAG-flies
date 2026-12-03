"""SQLAlchemy ORM models.

导入子模块是必需的副作用：模型类只有在被导入时才会注册到
Base.metadata，Alembic autogenerate 依赖这一点才能看到表结构。
"""

from app.models.models import (
    AnswerCitation,
    Conversation,
    Document,
    DocumentChunk,
    DocumentStatus,
    Message,
    MessageRole,
)

__all__ = [
    "AnswerCitation",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "Message",
    "MessageRole",
]
