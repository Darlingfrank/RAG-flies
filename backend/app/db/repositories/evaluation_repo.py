"""evaluation_runs / evaluation_items 表的数据库访问层。"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EvaluationItem, EvaluationRun


class EvaluationRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, run: EvaluationRun) -> None:
        self.session.add(run)
        await self.session.flush()

    async def get(self, run_id: UUID) -> EvaluationRun | None:
        return await self.session.get(EvaluationRun, run_id)

    async def list_page(
        self, page: int, page_size: int
    ) -> tuple[list[EvaluationRun], int]:
        page = max(page, 1)
        page_size = max(min(page_size, 100), 1)
        offset = (page - 1) * page_size

        stmt = (
            select(EvaluationRun)
            .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id.desc())
            .limit(page_size)
            .offset(offset)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        total = int(
            (await self.session.execute(select(func.count(EvaluationRun.id)))).scalar_one()
        )
        return items, total

    async def delete(self, run_id: UUID) -> bool:
        run = await self.get(run_id)
        if run is None:
            return False
        await self.session.delete(run)
        await self.session.flush()
        return True


class EvaluationItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bulk_add(self, items: Sequence[EvaluationItem]) -> None:
        if not items:
            return
        self.session.add_all(items)
        await self.session.flush()

    async def add(self, item: EvaluationItem) -> None:
        self.session.add(item)
        await self.session.flush()

    async def get(self, item_id: UUID) -> EvaluationItem | None:
        return await self.session.get(EvaluationItem, item_id)

    async def list_by_run(self, run_id: UUID) -> list[EvaluationItem]:
        """取整个 run 的全部 items，用于跑完后批量算 RAGAS。

        排序必须用 case_id 兜底: bulk_add 批量写入时 created_at 由
        server_default=now() 生成，同一事务内**所有行值完全相同**，
        只按 created_at 排会退化成 PostgreSQL 的物理返回顺序 ——
        稳定但无语义，且可能随 vacuum / 数据迁移改变。
        case_id 取自评测集 jsonl 顺序，能给出有意义的稳定顺序。
        """
        stmt = (
            select(EvaluationItem)
            .where(EvaluationItem.run_id == run_id)
            .order_by(EvaluationItem.created_at.asc(), EvaluationItem.case_id.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_page(
        self,
        run_id: UUID,
        page: int,
        page_size: int,
        *,
        bad_case_only: bool = False,
        category: str | None = None,
    ) -> tuple[list[EvaluationItem], int]:
        page = max(page, 1)
        page_size = max(min(page_size, 100), 1)
        offset = (page - 1) * page_size

        filters = [EvaluationItem.run_id == run_id]
        if bad_case_only:
            filters.append(EvaluationItem.is_bad_case.is_(True))
        if category:
            filters.append(EvaluationItem.bad_case_category == category)

        stmt = (
            select(EvaluationItem)
            .where(*filters)
            # case_id 兜底: 同事务写入的 created_at 相同，单靠它排序不确定
            .order_by(EvaluationItem.created_at.asc(), EvaluationItem.case_id.asc())
            .limit(page_size)
            .offset(offset)
        )
        items = list((await self.session.execute(stmt)).scalars().all())

        total_stmt = select(func.count(EvaluationItem.id)).where(*filters)
        total = int((await self.session.execute(total_stmt)).scalar_one())
        return items, total
