"""judge_context：裁定检索到的上下文是否足够回答。

纯规则节点，不调 AI：优先看 rerank 分数，没有 rerank 时回落到向量分。
"""

from app.core.config import settings
from app.workflows.rag_state import RAGState


async def judge_context(state: RAGState) -> RAGState:
    chunks = state.get("retrieved_chunks", [])
    if not chunks:
        return {"context_is_enough": False}

    top = chunks[0]
    if top.rerank_score is not None:
        is_enough = top.rerank_score >= settings.rerank_min_score
    elif top.vector_score is not None:
        is_enough = top.vector_score >= settings.retrieval_min_score
    else:
        is_enough = False
    return {"context_is_enough": is_enough}
