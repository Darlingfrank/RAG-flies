"""rerank：对召回候选重新打分排序。

retrieve 给出 recall_top_k 条候选 -> reranker 重新打分排序 ->
截到 retrieval_top_k 条交给后续 generate。

原则是召回阶段宁滥勿缺，精排阶段宁缺勿滥。
"""

from app.core.config import settings
from app.llm.reranker import get_reranker
from app.workflows.rag_state import RAGState


async def rerank(state: RAGState) -> RAGState:
    chunks = state.get("retrieved_chunks", [])
    if not settings.rerank_enabled or len(chunks) <= 1:
        return {}

    reranked = await get_reranker().rerank(state["query"], chunks)
    return {"retrieved_chunks": reranked[: settings.retrieval_top_k]}
