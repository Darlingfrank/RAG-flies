"""observe_context：Agentic RAG 循环的观察节点。

把本轮召回结果压缩成「观察」字段，判断候选是否足够回答；
足够则图走向 END，否则回到 plan_retrieval 再试一轮。
"""

from app.core.config import settings
from app.retrieval.vector_retriever import RetrievedChunk
from app.workflows.rag_state import RAGState


async def observe_context(state: RAGState) -> RAGState:
    chunks: list[RetrievedChunk] = state.get("retrieved_chunks", [])
    sufficient = _is_sufficient(chunks)
    top_score = (
        round(chunks[0].vector_score, 4)
        if chunks and chunks[0].vector_score is not None
        else None
    )

    steps = list(state.get("agent_steps", []))
    if steps:
        # 回填「观察」字段到同一轮的决策记录上，
        # 让「决策」和「观察」始终是同一个 dict
        last = dict(steps[-1])
        last["retrieved_count"] = len(chunks)
        last["top_score"] = top_score
        last["sufficient"] = sufficient
        steps[-1] = last

    return {
        "agent_steps": steps,
        "retrieval_round": state.get("retrieval_round", 0) + 1,
        "context_sufficient": sufficient,
    }


def _is_sufficient(chunks: list[RetrievedChunk]) -> bool:
    """Top1 语义相似度过阈值即视为足够。

    与 judge_context 的区别：本函数只看 vector_score（粗筛阶段），
    judge_context 优先看 rerank_score（精排之后）。
    """
    if not chunks:
        return False
    top = chunks[0]
    if top.vector_score is None:
        return False
    return top.vector_score >= settings.retrieval_min_score
