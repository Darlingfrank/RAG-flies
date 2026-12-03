"""RAG 问答流程的共享状态。

TypedDict(total=False) 表示每个字段都是可选的：节点只负责往里写自己产出的
那部分，不需要在每个节点里把整份状态都填满。
"""


from typing import Literal, TypedDict
from uuid import UUID

from app.db.models import Message
from app.retrieval.vector_retriever import RetrievedChunk

QueryRoute = Literal["original", "rewrite", "hyde", "multi_query"]


class RAGState(TypedDict, total=False):
    # 输入
    conversation_id: UUID
    question: str

    # 用户有效权限标签，由 service 在进图前注入
    # 含 "*" 时检索 SQL 不附加权限过滤（admin 视角）；
    # 评测路径传 ["*"] 让评测不被权限拦住
    permissions: list[str]

    # load_context 产出
    chat_history: list[Message]

    # normalize_query 产出（本章 = question）
    query: str

    # route_query 产出
    #route:实际采用的策略 query覆盖 normalize_query的透传 query（rewrite/hyde路径下变成改写文本）
    route: QueryRoute
    rewritten_query: str | None
    hyde_answer: str | None
    multi_queries: list[str] | None


    # retrieve 产出
    retrieved_chunks: list[RetrievedChunk]


    # 是否触发拒答（检索不足）。True 时跳过 generate
    refused: bool

    # Agentic RAG 循环: plan_retrieval / observe_context 产出
    # agent_steps 每一项形如
    #   {round, action, reason, route, query, retrieved_count, top_score, sufficient}
    # 由 plan_retrieval 追加「决策」字段、observe_context 回填「观察」字段，
    # 避免同一步分两条记录
    agent_steps: list[dict]
    retrieval_round: int
    # observe_context 判定本轮候选是否足够；True 时图走出循环进入 rerank
    context_sufficient: bool

    # rerank 后基于 Top1 score 的拒答闸门
    # False 时图走向 refuse 节点；True 时图走向 END
    context_is_enough: bool

    # generate 产出
    answer: str

    # chat_service 落库后回写
    user_message_id: UUID
    assistant_message_id: UUID

    # LangSmith trace_id: 未启用观测 / 取不到 run tree 时为 None
    # 仅由 service 层 stream_answer 进入 @traceable 上下文后写入，节点不感知
    trace_id: str | None
