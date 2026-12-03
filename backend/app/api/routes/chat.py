"""会话与问答路由（含 SSE 流式）。"""

from collections.abc import AsyncIterable
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent

from app.api.deps import CurrentUser, DbSession, RateLimited
from app.api.schemas.chat import (
    ChatRequest,
    ConversationCreate,
    ConversationDetail,
    ConversationListItem,
    ConversationPage,
    ConversationRead,
    MessageRead,
)
from app.services.chat_service import ChatService

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.post(
    "",
    response_model=ConversationRead,
    status_code=201,
    operation_id="createConversation",
)
async def create_conversation(
    user: CurrentUser,
    payload: ConversationCreate,
    session: DbSession,
) -> ConversationRead:
    service = ChatService(session)
    conversation = await service.create_conversation(
        title=payload.title, user_id=user.id
    )
    return ConversationRead.model_validate(conversation)


@router.get(
    "",
    response_model=ConversationPage,
    operation_id="listConversations",
    summary="按更新时间倒序分页列出所有会话",
)
async def list_conversations(
    user: CurrentUser,
    session: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ConversationPage:
    service = ChatService(session)
    items, total = await service.list_conversations(
        page=page, page_size=page_size, user_id=user.id
    )
    return ConversationPage(
        items=[
            ConversationListItem(
                id=conv.id,
                title=conv.title,
                updated_at=conv.updated_at,
                message_count=count,
            )
            for conv, count in items
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.delete(
    "/{conversation_id}",
    status_code=204,
    operation_id="deleteConversation",
)
async def delete_conversation(
    conversation_id: UUID,
    user: CurrentUser,
    session: DbSession,
) -> Response:
    service = ChatService(session)
    await service.delete_conversation(conversation_id, user_id=user.id)
    return Response(status_code=204)


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetail,
    operation_id="getConversation",
)
async def get_conversation(
    conversation_id: UUID,
    user: CurrentUser,
    session: DbSession,
) -> ConversationDetail:
    """返回会话本身 + 全部历史消息（含引用）。"""
    service = ChatService(session)
    conversation, messages = await service.list_messages(
        conversation_id, user_id=user.id
    )
    return ConversationDetail(
        conversation=ConversationRead.model_validate(conversation),
        messages=[MessageRead.from_orm_message(m) for m in messages],
    )


@router.post(
    "/{conversation_id}/chat",
    operation_id="streamChat",
    response_class=EventSourceResponse,
)
async def stream_chat(
    conversation_id: UUID,
    payload: ChatRequest,
    user: CurrentUser,
    session: DbSession,
    _rate_limit: RateLimited,
) -> AsyncIterable[ServerSentEvent]:
    """SSE 流式问答。

    事件协议：message_start → citations → token...(多次) → message_end；
    任何阶段出错则 yield error。前端用 @microsoft/fetch-event-source 接。

    注：这里只用注入的 session 做会话存在性校验；真正的流式生成在
    ChatService.stream_answer 内部用独立 session（与请求生命周期解耦）。
    """
    service = ChatService(session)
    async for sse_event in service.stream_answer(
        conversation_id, payload.question, current_user=user
    ):
        yield ServerSentEvent(
            data=sse_event["data"],
            event=sse_event["event"],
        )
