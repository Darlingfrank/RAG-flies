"""retrieve：混合检索（向量 + 中文全文 + RRF）召回候选。

只用 recall_top_k 召回，不做截断也不判拒答 —— 精排交给 rerank，
裁定交给 judge_context，拒答文案由 refuse 节点统一输出。

multi_query 路径下每个子查询独立走一次混合检索，再合并去重。
"""

from app.core.config import settings
from app.retrieval.hybrid_retriever import HybridRetriever
from app.retrieval.vector_retriever import RetrievedChunk
from app.workflows.rag_state import RAGState


async def retrieve(state: RAGState) -> RAGState:
    retriever = HybridRetriever()
    recall_top_k = settings.retrieval_recall_top_k
    permission_tags = state.get("permissions")

    if state.get("route") == "multi_query" and state.get("multi_queries"):
        bundles: list[list[RetrievedChunk]] = []
        for sub_query in state["multi_queries"] or []:
            bundles.append(
                await retriever.search(
                    sub_query,
                    recall_top_k=recall_top_k,
                    final_top_k=recall_top_k,
                    permission_tags=permission_tags,
                )
            )
        chunks = _merge_chunks(bundles, top_k=recall_top_k)
    else:
        chunks = await retriever.search(
            state["query"],
            recall_top_k=recall_top_k,
            final_top_k=recall_top_k,
            permission_tags=permission_tags,
        )

    return {"retrieved_chunks": chunks}


def _merge_chunks(
    bundles: list[list[RetrievedChunk]],
    top_k: int,
) -> list[RetrievedChunk]:
    """multi_query 子查询结果合并: 去重 + 取 Top-K。

    同一个 chunk 可能在多条子查询中都命中；保留 RRF 分最高的那条，
    再整体按 RRF 分降序取前 top_k。
    """
    best: dict[str, RetrievedChunk] = {}
    for bundle in bundles:
        for chunk in bundle:
            key = str(chunk.chunk_id)
            prev = best.get(key)
            if prev is None or (chunk.rrf_score or 0.0) > (prev.rrf_score or 0.0):
                best[key] = chunk
    ranked = sorted(
        best.values(), key=lambda c: c.rrf_score or 0.0, reverse=True
    )
    return ranked[:top_k]
