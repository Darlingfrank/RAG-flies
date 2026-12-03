"""兼容层：让 `from app.db.models import ...` 也能工作。

项目实际的模型定义在 app/models/models.py。这里做一次重导出，
使两种导入路径都能用，避免因为路径差异而改动已经过验证的现有结构。

新增模型时记得同步这里的导入与 __all__，否则 `from app.db.models import X`
会报 ImportError。
"""

from app.models.models import (
    AnswerCitation,
    Conversation,
    Document,
    DocumentChunk,
    DocumentStatus,
    EvaluationItem,
    EvaluationRun,
    EvaluationRunStatus,
    IngestionTask,
    IngestionTaskStatus,
    IngestionTaskType,
    Message,
    MessageRole,
    Role,
    User,
    UserStatus,
    user_roles_table,
)

__all__ = [
    "AnswerCitation",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "EvaluationItem",
    "EvaluationRun",
    "EvaluationRunStatus",
    "IngestionTask",
    "IngestionTaskStatus",
    "IngestionTaskType",
    "Message",
    "MessageRole",
    "Role",
    "User",
    "UserStatus",
    "user_roles_table",
]
