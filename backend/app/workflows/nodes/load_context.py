"""load_context：取最近若干轮历史，塞进 state 供后续拼 prompt。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.repositories.conversation_repo import ConversationRepository
from app.workflows.rag_state import RAGState


async def load_context(state: RAGState, session: AsyncSession) -> RAGState:
    repo = ConversationRepository(session)
    # 多轮窗口按「消息条数」截取：一对 user/assistant 算 2 条
    history = await repo.recent_messages(
        state["conversation_id"],
        limit=settings.chat_history_window * 2,
    )
    return {"chat_history": history}
