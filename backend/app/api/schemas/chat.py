"""会话与问答的请求 / 响应模型。"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.observability import build_trace_url

# 与 app.db.models.MessageRole 同步。
# 用 Literal 而不是裸 str：前端的 gen:api 能产出精确的联合类型，
# 而不是退化成 string 丢掉字面量保护。
MessageRoleValue = Literal["user", "assistant", "system"]


class ConversationCreate(BaseModel):
    title: str = Field("新对话", min_length=1, max_length=256)


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListItem(BaseModel):
    """会话列表元素：侧栏渲染用，比 ConversationRead 多带 message_count。"""

    id: UUID
    title: str
    updated_at: datetime
    message_count: int


class ConversationPage(BaseModel):
    """会话列表分页响应。统一 page/page_size 风格，与第 3 章文档列表一致。"""

    items: list[ConversationListItem]
    total: int
    page: int
    page_size: int


# 查询优化策略。与 app.workflows.rag_state.QueryRoute 保持一致；
# 用 Literal 而不是 str，前端 gen:api 才能产出精确的联合类型。
QueryRouteValue = Literal["original", "rewrite", "hyde", "multi_query"]

AgentActionValue = Literal[
    "initial", "proceed", "rewrite_query", "switch_route", "refuse"
]


class QueryRouteRead(BaseModel):
    """assistant 消息对应的 query 路由结果（调试面板用）。

    5 个字段始终存在，可选字段为显式 null —— 前端按 route 选择渲染哪种面板。
    """

    route: QueryRouteValue
    query: str
    rewritten_query: str | None = None
    hyde_answer: str | None = None
    multi_queries: list[str] | None = None


class AgentStep(BaseModel):
    """Agentic RAG 单轮决策 + 观察快照。

    plan_retrieval 先填决策字段（round / action / reason / route / query），
    retrieve 跑完后 observe_context 回填观察字段（retrieved_count / top_score / sufficient）。
    """

    round: int
    action: AgentActionValue
    reason: str
    route: QueryRouteValue
    query: str
    retrieved_count: int | None = None
    top_score: float | None = None
    sufficient: bool | None = None


class VerifyResultRead(BaseModel):
    """answer_verifier 校验结果，落库到 messages.extra_metadata.verify_result。

    - verified=True: 答案被引用片段支撑；reason 通常为空
    - verified=False: 触发拒答替换（service 层覆盖 answer/refused），reason 写入失败原因
    """

    verified: bool
    reason: str | None = None


class RetrievalMeta(BaseModel):
    """混合检索调试元数据。

    - sources: 该 chunk 命中的检索路（vector / keyword），两路都命中即「混合」
    - *_rank: 在该路召回结果中的名次（从 1 开始），用于复盘排序
    - vector_score: cosine similarity，绝对值有意义，做拒答阈值用
    - keyword_score: ts_rank，相对值，跨 query 不可比
    - rrf_score: 两路融合分，仅在同一次检索内可比
    """

    sources: list[str] = Field(default_factory=list)
    vector_rank: int | None = None
    vector_score: float | None = None
    keyword_rank: int | None = None
    keyword_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


class CitationRead(BaseModel):
    """assistant 消息引用的 chunk 快照。

    document_id / chunk_id 可能为空（原文档 / chunk 已被删除）。
    """

    # SSE 的 citations 事件在引用落库前就发给前端了，此时 DB 主键还不存在；
    # 只有从历史接口（GET /conversations/{id}）读回的对象才带 id。
    # 所以这里是可选字段，前端不要拿它当 key。
    id: UUID | None = None
    # 与 prompt 中的「片段 N」编号一致；前端渲染 [N] 角标用，
    # 避免按数组下标渲染 —— UUID 排序乱序后串号
    ordinal: int
    document_id: UUID | None = None
    chunk_id: UUID | None = None
    document_name: str
    page_no: int | None = None
    quote: str
    # 混合检索调试元数据；历史消息（第 6 章前写入的）没有这个字段，
    # 前端按缺失隐藏即可
    retrieval_meta: RetrievalMeta | None = None

    @classmethod
    def from_orm_citation(cls, citation: Any) -> "CitationRead":
        return cls(
            id=citation.id,
            ordinal=citation.ordinal,
            document_id=citation.document_id,
            chunk_id=citation.chunk_id,
            document_name=citation.document_name,
            page_no=citation.page_no,
            quote=citation.quote,
            retrieval_meta=_parse_retrieval_meta(citation.retrieval_meta),
        )


def _parse_query_route(metadata: dict | None) -> "QueryRouteRead | None":
    """从 messages.extra_metadata 解析 query_route；缺失 / 非法静默返回 None。"""
    if not metadata:
        return None
    raw = metadata.get("query_route")
    if not isinstance(raw, dict):
        return None
    try:
        return QueryRouteRead.model_validate(raw)
    except Exception:
        return None


def _parse_agent_steps(metadata: dict | None) -> "list[AgentStep] | None":
    """从 messages.extra_metadata 解析 agent_steps；缺失 / 非法静默返回 None。"""
    if not metadata:
        return None
    raw = metadata.get("agent_steps")
    if not isinstance(raw, list) or not raw:
        return None
    parsed: list[AgentStep] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        try:
            parsed.append(AgentStep.model_validate(item))
        except Exception:
            return None
    return parsed


def _parse_verify_result(metadata: dict | None) -> "VerifyResultRead | None":
    """从 messages.extra_metadata 中提取 verify_result 字段。第 8 章前的历史消息没有。"""
    if not metadata:
        return None
    raw = metadata.get("verify_result")
    if not isinstance(raw, dict):
        return None
    try:
        return VerifyResultRead.model_validate(raw)
    except Exception:
        return None


def _parse_cache_hit(metadata: dict | None) -> bool:
    """从 messages.extra_metadata 提取 cache_hit 标记。

    历史消息没有该字段，按 False 处理。
    """
    if not metadata:
        return False
    raw = metadata.get("cache_hit")
    return bool(raw)


def _parse_trace_id(metadata: dict | None) -> "str | None":
    """从 messages.extra_metadata 中提取 LangSmith trace_id。

    第 9 章前的历史消息没有这个字段；未启用观测时写入的是 None。
    """
    if not metadata:
        return None
    raw = metadata.get("trace_id")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw


def _parse_retrieval_meta(raw: dict | None) -> "RetrievalMeta | None":
    """历史消息没有 retrieval_meta，非法/缺失静默返回 None。"""
    if not isinstance(raw, dict):
        return None
    try:
        return RetrievalMeta.model_validate(raw)
    except Exception:
        return None


class MessageRead(BaseModel):
    id: UUID
    role: MessageRoleValue
    content: str
    created_at: datetime
    citations: list[CitationRead] = Field(default_factory=list)
    query_route: QueryRouteRead | None = None
    # Agentic RAG 决策轨迹；user / 旧消息 / 关闭 agent loop 时为 None
    agent_steps: list[AgentStep] | None = None
    # 第 8 章 answer_verifier 校验结果；user / 旧消息 / 拒答路径为 None
    verify_result: VerifyResultRead | None = None
    # 第 9 章 LangSmith trace_id；未启用观测 / user / 旧消息为 None
    trace_id: str | None = None
    # trace_url 不进数据库，每次响应时按当前 settings.langsmith_run_url_prefix 现拼。
    # 这样以后切换 LangSmith workspace / 改 URL 格式，老消息也能跟着新规则跳转，不用回填历史。
    trace_url: str | None = None
    # 语义缓存：True 表示本条 assistant 消息来自缓存命中（跳过了图和 LLM）
    cache_hit: bool = False

    @classmethod
    def from_orm_message(cls, message: Any) -> "MessageRead":
        metadata = getattr(message, "extra_metadata", None) or {}
        is_assistant = message.role == "assistant"
        trace_id = _parse_trace_id(metadata) if is_assistant else None
        return cls(
            id=message.id,
            role=message.role,
            content=message.content,
            created_at=message.created_at,
            # 只有 assistant 消息会带引用；user 消息即使有关系也是空
            citations=(
                [CitationRead.from_orm_citation(c) for c in message.citations]
                if is_assistant
                else []
            ),
            # query_route / agent_steps / verify_result 存在 extra_metadata 里；
            # 模型校验失败时忽略，避免一条脏数据让整个历史接口 500
            query_route=_parse_query_route(metadata) if is_assistant else None,
            agent_steps=_parse_agent_steps(metadata) if is_assistant else None,
            verify_result=_parse_verify_result(metadata) if is_assistant else None,
            trace_id=trace_id,
            trace_url=build_trace_url(trace_id),
            cache_hit=_parse_cache_hit(metadata) if is_assistant else False,
        )


class ConversationDetail(BaseModel):
    """会话详情：会话本身 + 历史消息（含引用）。"""

    conversation: ConversationRead
    messages: list[MessageRead]


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
