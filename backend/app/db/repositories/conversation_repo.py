"""conversations / messages 表的数据库访问层。"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Conversation, Message, MessageRole

DEFAULT_CONVERSATION_TITLE = "新对话"


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        title: str = DEFAULT_CONVERSATION_TITLE,
        *,
        user_id: UUID | None = None,
    ) -> Conversation:
        conversation = Conversation(title=title, user_id=user_id)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    async def get(
        self,
        conversation_id: UUID,
        *,
        user_id: UUID | None = None,
    ) -> Conversation | None:
        """按 id 查会话；user_id 非 None 时强制要求归属（admin 路径不传 user_id 即不限）。"""
        if user_id is None:
            return await self.session.get(Conversation, conversation_id)
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def count_messages(self, conversation_id: UUID) -> int:
        stmt = select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def list_page(
        self,
        page: int,
        page_size: int,
        *,
        user_id: UUID | None = None,
    ) -> tuple[list[tuple[Conversation, int]], int]:
        """按 updated_at 倒序分页，返回 (会话, 消息数) 列表 + 总数。

        user_id 非 None 时只返回该用户的会话；admin 视角不传即可拿到所有。
        消息数用一次 LEFT JOIN + GROUP BY 拿，避免 N+1 查询。
        """
        page = max(page, 1)
        page_size = max(min(page_size, 100), 1)
        offset = (page - 1) * page_size

        msg_count = func.count(Message.id).label("message_count")
        stmt = (
            select(Conversation, msg_count)
            .outerjoin(Message, Message.conversation_id == Conversation.id)
            .group_by(Conversation.id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(page_size)
            .offset(offset)
        )
        count_stmt = select(func.count(Conversation.id))
        if user_id is not None:
            stmt = stmt.where(Conversation.user_id == user_id)
            count_stmt = count_stmt.where(Conversation.user_id == user_id)

        rows = (await self.session.execute(stmt)).all()
        items = [(row[0], int(row[1])) for row in rows]
        total = int((await self.session.execute(count_stmt)).scalar_one())
        return items, total

    async def delete(
        self,
        conversation_id: UUID,
        *,
        user_id: UUID | None = None,
    ) -> bool:
        """硬删会话；messages / answer_citations 由 ON DELETE CASCADE 自动清理。

        返回是否真正删了一行，不存在时返回 False，便于路由 404 兜底。
        """
        # 先 get 一次再 delete: rowcount 在 asyncpg 下没有类型签名，
        # 先确认存在再删更直观
        conversation = await self.get(conversation_id, user_id=user_id)
        if conversation is None:
            return False
        await self.session.delete(conversation)
        await self.session.flush()
        return True

    async def update_title_if_default(
        self, conversation_id: UUID, title: str
    ) -> None:
        """首次提问后把「新对话」自动改成问题前 N 字。

        只在当前 title 仍是默认值时改，避免覆盖用户手动改过的标题。
        """
        new_title = title.strip()
        if not new_title:
            return
        conversation = await self.get(conversation_id)
        if conversation is None or conversation.title != DEFAULT_CONVERSATION_TITLE:
            return
        conversation.title = new_title[:30]
        await self.session.flush()

    async def list_messages(self, conversation_id: UUID) -> list[Message]:
        """按会话内顺序正序返回所有消息（含引用）。前端展示历史用。"""
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            # 按 seq 而不是 created_at：同一事务内写入的消息 created_at 完全相同
            .order_by(Message.seq.asc())
            .options(selectinload(Message.citations))
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def recent_messages(
        self,
        conversation_id: UUID,
        limit: int,
    ) -> list[Message]:
        """取最近 N 条消息，按会话内顺序正序返回。

        用倒序取 N 条再在 Python 反转的写法：SQL 直接 LIMIT N OFFSET total-N
        需要先 count，要多执行一次查询；倒序取再反转只需要查一次就够了。
        """
        if limit <= 0:
            return []
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.seq.desc())
            .limit(limit)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return list(reversed(rows))

    async def _next_seq(self, conversation_id: UUID) -> int:
        """下一个可用序号。

        同一会话内 seq 有唯一约束，并发写入时可能撞号并报 IntegrityError；
        聊天场景同一会话几乎不会并发发问，这里不引入额外的加锁成本。
        """
        current = await self.session.scalar(
            select(func.max(Message.seq)).where(
                Message.conversation_id == conversation_id
            )
        )
        return int(current or 0) + 1

    async def add_messages(self, messages: Sequence[Message]) -> None:
        """批量写入，自动补 seq（调用方无需关心）。

        入参若已带 seq（例如 seq=0 之外的显式值）则沿用，否则按会话续号。
        """
        if not messages:
            return

        # 按会话分组续号，保证同一批次内的相对顺序
        counters: dict[UUID, int] = {}
        for msg in messages:
            # 调用方若已指定有效序号（>=1）则沿用，否则续号
            if msg.seq >= 1:
                continue
            if msg.conversation_id not in counters:
                counters[msg.conversation_id] = await self._next_seq(
                    msg.conversation_id
                )
            msg.seq = counters[msg.conversation_id]
            counters[msg.conversation_id] += 1

        self.session.add_all(messages)
        await self.session.flush()

    @staticmethod
    def make_user_message(conversation_id: UUID, content: str) -> Message:
        # seq 由 add_messages 统一分配
        return Message(
            conversation_id=conversation_id,
            role=MessageRole.USER,
            content=content,
            seq=0,
        )

    @staticmethod
    def make_assistant_message(
        conversation_id: UUID,
        content: str,
        *,
        extra_metadata: dict | None = None,
    ) -> Message:
        return Message(
            conversation_id=conversation_id,
            role=MessageRole.ASSISTANT,
            content=content,
            extra_metadata=extra_metadata or {},
            seq=0,
        )
