"""normalize_query：查询归一化。

有对话历史时调 contextualize 把当前问题改写成独立完整问句（消解指代、补省略）；
无历史时透传原问题，不产生额外的 LLM 调用。
"""

from app.llm.query_rewriter import get_query_rewriter
from app.workflows.rag_state import RAGState


async def normalize_query(state: RAGState) -> RAGState:
    history = state.get("chat_history") or []
    if not history:
        return {"query": state["question"]}

    rewritten = await get_query_rewriter().contextualize(
        question=state["question"], history=history
    )
    return {"query": rewritten}
