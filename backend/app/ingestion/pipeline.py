"""入库流水线：解析 → 切分 → 向量化 → 落库。

注：本模块所有 DB 访问都走 `task_session()`（每任务独立 engine），
不要改用模块级 AsyncSessionLocal —— 并发 Celery 任务会跨 event loop 复用
连接池从而报 "got Future attached to a different loop"。

拆成三部分：
1. 任务状态管理辅助（_mark_task / _mark_task_failed / _mark_task_success）
2. 嵌入辅助（_embed_with_progress）
3. 业务流程（_run_ingest / _run_reindex）+ Celery 同步入口（run_*_sync）
"""

import asyncio
from uuid import UUID

from langchain_core.documents import Document as LangChainDocument
from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import DocumentChunk, DocumentStatus
from app.db.repositories.chunk_repo import DocumentChunkRepository
from app.db.repositories.document_repo import DocumentRepository
from app.db.repositories.ingestion_task_repo import IngestionTaskRepository
from app.db.session import task_session
from app.ingestion import embedder, parser, splitter
from app.storage.file_service import get_file_service

logger = get_logger(__name__)


# ------------------------------------------------------------ 任务状态管理辅助


async def _mark_task(task_id: UUID, *, running: bool = False) -> None:
    async with task_session() as session:
        repo = IngestionTaskRepository(session)
        if running:
            await repo.mark_running(task_id)
        await session.commit()


async def _mark_task_failed(task_id: UUID, error_message: str) -> None:
    async with task_session() as session:
        repo = IngestionTaskRepository(session)
        await repo.mark_failed(task_id, error_message)
        await session.commit()


async def _mark_task_success(task_id: UUID) -> None:
    async with task_session() as session:
        repo = IngestionTaskRepository(session)
        await repo.mark_success(task_id)
        await session.commit()


async def _set_task_total(task_id: UUID, total: int) -> None:
    async with task_session() as session:
        repo = IngestionTaskRepository(session)
        await repo.set_progress_total(task_id, total)
        await session.commit()


async def _increment_task_progress(task_id: UUID, delta: int) -> None:
    async with task_session() as session:
        repo = IngestionTaskRepository(session)
        await repo.increment_progress(task_id, delta)
        await session.commit()


async def _set_status(
    document_id: UUID,
    status: DocumentStatus,
    *,
    error_message: str | None = None,
) -> None:
    """状态变更独立事务，避免长事务、保证前端轮询能立刻看到中间态。"""
    async with task_session() as session:
        repo = DocumentRepository(session)
        await repo.update_status(document_id, status, error_message=error_message)
        await session.commit()


# ------------------------------------------------------------------ 嵌入辅助


async def _embed_with_progress(texts: list[str], task_id: UUID) -> list[list[float]]:
    """按 EMBEDDING_BATCH_SIZE 分批 embedding，逐批写入任务进度。

    LangChain `OpenAIEmbeddings.aembed_documents` 内部也会分批，但回调粒度藏在
    SDK 里；这里手动分批是为了让 `progress_done` 跟着每个批次走，前端轮询有连续反馈。
    """
    if not texts:
        return []
    embeddings_client = embedder.get_embeddings()
    batch_size = max(1, settings.embedding_batch_size)
    results: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        vectors = await embeddings_client.aembed_documents(batch)
        results.extend(vectors)
        await _increment_task_progress(task_id, len(batch))
    return results


# ------------------------------------------------------------------ chunk 工厂


def _make_chunk(
    document_id: UUID, chunk: LangChainDocument, embedding: list[float]
) -> DocumentChunk:
    metadata = chunk.metadata
    return DocumentChunk(
        document_id=document_id,
        content=chunk.page_content,
        embedding=embedding,
        page_no=metadata.get("page_no"),
        section_path=metadata.get("section_path"),
        chunk_index=metadata["chunk_index"],
        chunk_hash=metadata["chunk_hash"],
        # label 是 HybridChunker 产出的元素类型（text / table / list_item ...），
        # 教程的 _make_chunk 漏了这个字段，本项目第 5 章起就一直在用
        label=metadata.get("label"),
        extra_metadata=metadata,
    )


# ------------------------------------------------------------ 首次入库主流程


async def _run_ingest(document_id: UUID, task_id: UUID) -> None:
    """首次入库：全量解析 → 切分 → embedding → 写库。"""
    logger.info("ingest start: document_id=%s task_id=%s", document_id, task_id)
    await _mark_task(task_id, running=True)

    try:
        async with task_session() as session:
            document = await DocumentRepository(session).get_by_id(document_id)
            if document is None:
                logger.warning("document not found, skip ingest: %s", document_id)
                await _mark_task_failed(task_id, "文档不存在")
                return
            object_key = document.cos_object_key
            filename = document.name

        await _set_status(document_id, DocumentStatus.PARSING)
        content = await get_file_service().download(object_key)
        parsed = await parser.parse_to_docling(filename, content)

        await _set_status(document_id, DocumentStatus.INDEXING)
        chunks = splitter.split_hybrid(parsed)
        if not chunks:
            raise ValueError("切分后没有任何 chunk，请检查文档内容")

        await _set_task_total(task_id, len(chunks))
        embeddings = await _embed_with_progress(
            [c.page_content for c in chunks], task_id
        )

        async with task_session() as session:
            chunk_repo = DocumentChunkRepository(session)
            await chunk_repo.bulk_add(
                [
                    _make_chunk(document_id, c, vec)
                    for c, vec in zip(chunks, embeddings, strict=True)
                ]
            )
            await session.commit()

        await _set_status(document_id, DocumentStatus.READY, error_message=None)
        await _mark_task_success(task_id)
        logger.info("ingest done: document_id=%s chunks=%d", document_id, len(chunks))

    except Exception as exc:
        logger.exception("ingest failed: document_id=%s", document_id)
        message = str(exc).strip() or exc.__class__.__name__
        await _set_status(
            document_id, DocumentStatus.FAILED, error_message=message[:500]
        )
        await _mark_task_failed(task_id, message)


# ------------------------------------------------------------ 增量重建主流程


def _has_duplicate_hash(chunks: list[LangChainDocument]) -> bool:
    """同文档内 chunk_hash 是否有重复。

    增量算法的核心思路：用 chunk_hash 作为新旧 chunk 的唯一标识，把新切分出来的
    chunks 和数据库里已有的 chunks 逐条配对 —— hash 相同的视为「内容没变」，
    hash 在旧集合里找不到的是「新增」，旧集合里有但新集合里没有的是「待删除」。

    但如果同一篇文档里出现两条内容完全相同的 chunk（比如重复的段落），它们的
    hash 也相同，用 dict[hash] = chunk 存的时候后一条会覆盖前一条，配对就出问题。
    这种场景在实际业务里比较罕见，退化为「全删全插」是最简单也最稳妥的兜底。
    """
    seen: set[str] = set()
    for c in chunks:
        h = c.metadata["chunk_hash"]
        if h in seen:
            return True
        seen.add(h)
    return False


async def _run_incremental(
    document_id: UUID,
    task_id: UUID,
    old_chunks: list[DocumentChunk],
    new_chunks: list[LangChainDocument],
) -> None:
    """按 chunk_hash 对齐增删改。

    分类规则：
    - old 中存在但 new 已经没有的 hash -> DELETE
    - new 中已存在的 hash -> 只更新 chunk_index / metadata，不重新 embedding
    - new 中不存在于 old 的 hash -> INSERT，需要 embedding
    """
    old_by_hash = {c.chunk_hash: c for c in old_chunks}
    new_hashes = {c.metadata["chunk_hash"] for c in new_chunks}

    to_delete_ids: list[UUID] = [
        c.id for c in old_chunks if c.chunk_hash not in new_hashes
    ]
    to_insert: list[LangChainDocument] = []
    to_update: list[tuple[DocumentChunk, LangChainDocument]] = []
    for nc in new_chunks:
        h = nc.metadata["chunk_hash"]
        existing = old_by_hash.get(h)
        if existing is None:
            to_insert.append(nc)
        else:
            to_update.append((existing, nc))

    await _set_task_total(task_id, len(to_insert))
    new_embeddings = await _embed_with_progress(
        [c.page_content for c in to_insert], task_id
    )

    # 三种操作一次提交：删除、更新、插入在同一个 session 里完成一次 commit，
    # 保证原子性。如果中途出错，数据库回滚到 reindex 之前的状态。
    async with task_session() as session:
        chunk_repo = DocumentChunkRepository(session)
        await chunk_repo.delete_by_ids(to_delete_ids)

        # 更新命中 chunk 的位置 / 段落元数据；内容（即 hash）未变所以不动 embedding。
        #
        # 注意：这里必须把旧 chunk 重新挂到**当前 session** 上再改。
        # 上游传入的 old_chunks 是在另一个（已关闭的）session 里查出来的脱离
        # 对象，直接改它们的属性只会改内存，不会进入任何事务，commit 也不会
        # 落库 —— 表现为 chunk_index 一直是旧值。
        if to_update:
            update_ids = [old.id for old, _ in to_update]
            att = (
                await session.execute(
                    select(DocumentChunk).where(DocumentChunk.id.in_(update_ids))
                )
            ).scalars().all()
            attached = {c.id: c for c in att}
            for old, nc in to_update:
                row = attached.get(old.id)
                if row is None:
                    continue
                row.chunk_index = nc.metadata["chunk_index"]
                row.page_no = nc.metadata.get("page_no")
                row.section_path = nc.metadata.get("section_path")
                row.extra_metadata = nc.metadata
                # 防御：hash 相同则内容相同，embedding 不该变；显式对齐避免脏数据
                old.chunk_index = row.chunk_index
                old.page_no = row.page_no
                old.section_path = row.section_path
                old.extra_metadata = row.extra_metadata

        await chunk_repo.bulk_add(
            [
                _make_chunk(document_id, c, vec)
                for c, vec in zip(to_insert, new_embeddings, strict=True)
            ]
        )
        await session.commit()

    logger.info(
        "reindex incremental: doc=%s deleted=%d updated=%d inserted=%d",
        document_id,
        len(to_delete_ids),
        len(to_update),
        len(to_insert),
    )


async def _run_full_rebuild(
    document_id: UUID,
    task_id: UUID,
    new_chunks: list[LangChainDocument],
) -> None:
    """hash 冲突场景的兜底：清空旧 chunks，全量 embedding 后写入。"""
    await _set_task_total(task_id, len(new_chunks))
    embeddings = await _embed_with_progress(
        [c.page_content for c in new_chunks], task_id
    )

    async with task_session() as session:
        chunk_repo = DocumentChunkRepository(session)
        await chunk_repo.delete_by_document(document_id)
        await chunk_repo.bulk_add(
            [
                _make_chunk(document_id, c, vec)
                for c, vec in zip(new_chunks, embeddings, strict=True)
            ]
        )
        await session.commit()

    logger.info(
        "reindex full rebuild: doc=%s chunks=%d", document_id, len(new_chunks)
    )


async def _run_reindex(document_id: UUID, task_id: UUID) -> None:
    """增量重建：按 chunk_hash 对齐，仅对变化部分重新 embedding。

    与 _run_ingest 的区别：
    - 命中的 chunk 不重新计算 embedding，仅更新 chunk_index / metadata
    - 新增 chunk 才走 embedding，progress_total 也只统计新增数量
    - 全删全插作为 hash 冲突场景的兜底
    """
    logger.info("reindex start: document_id=%s task_id=%s", document_id, task_id)
    await _mark_task(task_id, running=True)

    try:
        async with task_session() as session:
            document = await DocumentRepository(session).get_by_id(document_id)
            if document is None:
                logger.warning("document not found, skip reindex: %s", document_id)
                await _mark_task_failed(task_id, "文档不存在")
                return
            object_key = document.cos_object_key
            filename = document.name

        await _set_status(document_id, DocumentStatus.PARSING)
        content = await get_file_service().download(object_key)
        parsed = await parser.parse_to_docling(filename, content)

        await _set_status(document_id, DocumentStatus.INDEXING)
        new_chunks = splitter.split_hybrid(parsed)
        if not new_chunks:
            raise ValueError("切分后没有任何 chunk，请检查文档内容")

        # 拉旧 chunks 做 hash 对齐
        async with task_session() as session:
            old_chunks = await DocumentChunkRepository(session).list_all_by_document(
                document_id
            )

        if _has_duplicate_hash(new_chunks):
            logger.warning(
                "reindex fallback to full rebuild due to duplicate chunk_hash: %s",
                document_id,
            )
            await _run_full_rebuild(document_id, task_id, new_chunks)
        else:
            await _run_incremental(document_id, task_id, old_chunks, new_chunks)

        # 内容已成功重建：版本号 +1
        async with task_session() as session:
            doc_repo = DocumentRepository(session)
            doc = await doc_repo.get_by_id(document_id)
            if doc is not None:
                doc.version += 1
                await session.commit()

        await _set_status(document_id, DocumentStatus.READY, error_message=None)
        await _mark_task_success(task_id)

    except Exception as exc:
        logger.exception("reindex failed: document_id=%s", document_id)
        message = str(exc).strip() or exc.__class__.__name__
        await _set_status(
            document_id, DocumentStatus.FAILED, error_message=message[:500]
        )
        await _mark_task_failed(task_id, message)


# ---------------------------------------------------------- Celery 同步入口


def run_ingest_sync(document_id: UUID, task_id: UUID) -> None:
    """Celery worker 内的同步入口。

    每个任务在自己的线程 + 自己的 event loop 里跑；DB 连接由
    `task_session()` 提供（每任务独立 engine + NullPool），
    因此并发任务之间不会共享连接、不会跨 loop。
    """
    asyncio.run(_run_ingest(document_id, task_id))


def run_reindex_sync(document_id: UUID, task_id: UUID) -> None:
    asyncio.run(_run_reindex(document_id, task_id))
