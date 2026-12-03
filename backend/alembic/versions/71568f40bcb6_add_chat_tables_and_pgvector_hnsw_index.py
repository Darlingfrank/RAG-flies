"""add chat tables and pgvector hnsw index

Revision ID: 71568f40bcb6
Revises: cc1653df67d1
Create Date: 2026-09-23 21:01:55.403729

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '71568f40bcb6'
down_revision: Union[str, Sequence[str], None] = 'cc1653df67d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # pgvector HNSW 索引（cosine 距离）。
    # 用 IF NOT EXISTS 保证可重复执行；op.execute 里无法用绑定参数，
    # 但这条语句没有任何外部输入，不存在注入风险。
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw "
        "ON document_chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")
