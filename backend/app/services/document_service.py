"""文档服务：编排存储、解析、切分、向量化与数据库状态流转。"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    IngestionTask,
    IngestionTaskType,
)
from app.db.repositories.chunk_repo import (
    ChunkStats,
    DocumentChunkRepository,
)
from app.db.repositories.document_repo import DocumentRepository
from app.db.repositories.ingestion_task_repo import IngestionTaskRepository
from app.ingestion.tasks import ingest_document_task, reindex_document_task
from app.storage.file_service import FileService, get_file_service

logger = get_logger(__name__)


@dataclass(frozen=True)
class KnowledgeBaseStats:
    """知识库整体规模快照，按调用者权限范围统计。

    chunk_count 仅计入 status='ready' 的文档，与检索可见性一致；
    last_indexed_at 取最近一次 ready 文档的 updated_at（含 reindex 后的刷新）。
    """

    document_count: int
    chunk_count: int
    last_indexed_at: datetime | None


# 支持的类型。Docling 还支持其它格式，本章先收敛为常见四种。
_ACCEPTED_MIME_TYPES: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "text/html": ".html",
    "application/xhtml+xml": ".html",
}

_ACCEPTED_SUFFIXES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
}

# 删除时不允许的状态：后端任务仍在写 chunks，删掉会与写操作竞争
_DELETABLE_STATUSES = frozenset(
    {
        DocumentStatus.READY,
        DocumentStatus.FAILED,
        DocumentStatus.UPLOADING,
    }
)


def _resolve_mime_and_suffix(file: UploadFile) -> tuple[str, str]:
    """根据上传文件的 content_type 和扩展名共同判定。

    浏览器上传 .md 时常给 application/octet-stream，所以扩展名优先级更高。
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix in _ACCEPTED_SUFFIXES:
        return _ACCEPTED_SUFFIXES[suffix], suffix

    mime = file.content_type or ""
    if mime in _ACCEPTED_MIME_TYPES:
        return mime, _ACCEPTED_MIME_TYPES[mime]

    raise ValidationError(
        f"不支持的文件类型。{(file.filename or '未知')} "
        "当前仅支持 PDF、DOCX、Markdown、HTML"
    )



def normalize_tags(tags: Sequence[str] | None) -> list[str]:
    """去空白、去空串、去重、保持稳定顺序。

    与 role_service._normalize_tags 同源；权限标签的处理规则必须一致，
    否则文档侧和角色侧会出现"看起来一样但不相等"的标签。
    """
    if not tags:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for tag in tags:
        t = tag.strip()
        if not t or t in seen:
            continue
        seen.add(t)
        result.append(t)
    return result

class DocumentService:
    def __init__(self, session: AsyncSession, file_service: FileService | None = None):
        self.session = session
        self.docs = DocumentRepository(session)
        self.chunks = DocumentChunkRepository(session)
        self.task_repo = IngestionTaskRepository(session)
        self._file_service = file_service

    @property
    def file_service(self) -> FileService:
        if self._file_service is None:
            self._file_service = get_file_service()
        return self._file_service

    async def upload(
        self,
        file: UploadFile,
        *,
        created_by: UUID | None = None,
        permission_tags: Sequence[str] | None = None,
    ) -> Document:
        """上传并入库。

        命中 file_hash 去重时直接复用已有记录、不重复解析。
        """
        content = await file.read()
        if not content:
            raise ValidationError("文件内容为空")

        max_bytes = settings.upload_max_size_bytes
        if len(content) > max_bytes:
            raise ValidationError(
                f"文件超过上限 {settings.upload_max_size_mb} MB"
            )

        mime, suffix = _resolve_mime_and_suffix(file)
        file_hash = hashlib.sha256(content).hexdigest()

        existing = await self.docs.get_by_hash(file_hash)
        if existing is not None:
            logger.info("file_hash hit, reuse document: %s", existing.id)
            return existing

        # 对象键用 document_id 而不是 file_hash：同一份文件被删掉一份时，
        # 只删自己的对象，不会把另一份文档仍在引用的存储对象一起删掉。
        document_id = uuid4()
        object_key = f"documents/{document_id}{suffix}"

        await self.file_service.upload(
            content=content,
            key=object_key,
            mime_type=mime,
        )

        filename = Path(file.filename or "untitled").name
        document = Document(
            id=document_id,
            name=filename,
            file_hash=file_hash,
            mime_type=mime,
            size=len(content),
            storage_provider="cos",
            cos_bucket=self.file_service.bucket,
            cos_object_key=object_key,
            cos_region=self.file_service.region,
            status=DocumentStatus.UPLOADING,
            permission_tags=normalize_tags(permission_tags),
            created_by=created_by,
        )
        await self.docs.add(document)
        task = await self.task_repo.create(document.id, IngestionTaskType.INGEST)
        await self.session.commit()
        await self.session.refresh(document)

        # 必须 commit 之后再 .delay()：Celery worker 是独立进程，启动任务时会立刻
        # SELECT documents / SELECT ingestion_tasks。如果先 delay 再 commit，
        # worker 可能在 commit 完成前就开始执行，select 不到任何东西就直接
        # _mark_task_failed("文档不存在")。主进程 commit 之后再 delay 可以保证
        # worker 一定能查到。
        ingest_document_task.delay(str(document.id), str(task.id))
        logger.info("upload accepted: id=%s name=%s", document.id, filename)
        return document

    async def list_documents(
        self,
        page: int,
        page_size: int,
        *,
        status: DocumentStatus | None = None,
        permission_tags: list[str] | None = None,
    ) -> tuple[list[Document], int]:
        return await self.docs.list_paginated(
            page, page_size, status=status, permission_tags=permission_tags
        )

    async def get_document(
        self,
        document_id: UUID,
        *,
        permission_tags: list[str] | None = None,
    ) -> Document:
        document = await self.docs.get_by_id(
            document_id, permission_tags=permission_tags
        )
        if document is None:
            raise NotFoundError("文档不存在")
        return document

    async def get_stats(
        self,
        *,
        permission_tags: list[str] | None = None,
    ) -> KnowledgeBaseStats:
        """聚合 documents / chunks 总数与最新入库时间。

        permission_tags: admin 视角传 None 不限；普通用户传合并后的有效标签，
        三处统计 SQL 共用 `_permission_where` 保证可见性一致。
        """
        document_count = await self.docs.count(permission_tags=permission_tags)
        chunk_count = await self.chunks.count_visible(
            permission_tags=permission_tags
        )
        last_indexed_at = await self.docs.get_last_indexed_at(
            permission_tags=permission_tags
        )
        return KnowledgeBaseStats(
            document_count=document_count,
            chunk_count=chunk_count,
            last_indexed_at=last_indexed_at,
        )

    async def get_chunk_stats(self, document_id: UUID) -> ChunkStats | None:
        return await self.chunks.get_stats(document_id)

    async def list_chunks(
        self,
        document_id: UUID,
        page: int,
        page_size: int,
        *,
        permission_tags: list[str] | None = None,
    ) -> tuple[list[DocumentChunk], int, ChunkStats | None]:
        # 先确认文档存在 + 当前用户可见，否则空文档与「文档不存在」会混在一起
        await self.get_document(document_id, permission_tags=permission_tags)
        items, total = await self.chunks.list_paginated(document_id, page, page_size)
        stats = await self.chunks.get_stats(document_id)
        return items, total, stats

    async def get_chunk(
        self,
        document_id: UUID,
        chunk_id: UUID,
        *,
        permission_tags: list[str] | None = None,
    ) -> DocumentChunk:
        # 双重校验: 先确保用户能看到 document，再校验 chunk 归属
        await self.get_document(document_id, permission_tags=permission_tags)
        chunk = await self.chunks.get_for_document(document_id, chunk_id)
        if chunk is None:
            raise NotFoundError("Chunk 不存在")
        return chunk

    async def update_permission_tags(
        self, document_id: UUID, tags: Sequence[str]
    ) -> Document:
        """admin 修改文档可见性标签。"""
        doc = await self.docs.get_by_id(document_id)
        if doc is None:
            raise NotFoundError("文档不存在")
        doc.permission_tags = normalize_tags(tags)
        await self.session.commit()
        await self.session.refresh(doc)
        return doc

    async def reindex(
        self,
        document_id: UUID,
        file: UploadFile,
    ) -> Document:
        """用新文件替换原文档并触发增量重建。

        - 只允许 READY / FAILED 状态触发，避免与正在进行的 ingest 抢资源
        - 文件 MIME 必须与原文档一致：避免「PDF 文档被 Markdown 覆盖」造成的
          预览 / 下载链路状态混乱
        - 新文件覆盖到 COS 的同一个 object_key，version+1 由 worker 在 reindex
          成功后才提交，失败的话用户列表里看到版本号但内容没变
        """
        doc = await self.docs.get_by_id(document_id)
        if doc is None:
            raise NotFoundError("文档不存在")
        if doc.status not in {DocumentStatus.READY, DocumentStatus.FAILED}:
            raise ValidationError("文档处理中，请等待完成或失败后再重新索引")

        # 复用原文档的 cos_object_key（文档 id 不变），所以不需要新后缀
        mime_type, _suffix = _resolve_mime_and_suffix(file)
        if mime_type != doc.mime_type:
            raise ValidationError(
                f"新版本文件类型必须与原文档一致（当前为 {doc.mime_type}）"
            )

        content = await file.read()
        max_bytes = settings.upload_max_size_bytes
        if len(content) == 0:
            raise ValidationError("上传文件为空")
        if len(content) > max_bytes:
            raise ValidationError(f"文件超过 {settings.upload_max_size_mb} MB 上限")

        new_hash = hashlib.sha256(content).hexdigest()
        if new_hash == doc.file_hash:
            # 内容完全一致没有重建必要，避免误操作浪费 embedding 配额
            raise ValidationError("文件内容与现有版本一致，无需重新索引")

        # 覆盖到同一个 object_key：文档 id 不变，历史引用仍然有效
        await self.file_service.upload(
            key=doc.cos_object_key,
            content=content,
            mime_type=mime_type,
        )

        doc.file_hash = new_hash
        doc.size = len(content)
        doc.cos_bucket = self.file_service.bucket
        doc.cos_region = self.file_service.region
        doc.status = DocumentStatus.PARSING
        doc.error_message = None
        if file.filename:
            # 与 upload 保持一致：只取 basename，避免路径穿越
            doc.name = Path(file.filename).name

        task = await self.task_repo.create(doc.id, IngestionTaskType.REINDEX)
        await self.session.commit()
        await self.session.refresh(doc)

        reindex_document_task.delay(str(doc.id), str(task.id))
        logger.info("document reindex scheduled: id=%s", document_id)
        return doc

    async def get_latest_task(self, document_id: UUID) -> IngestionTask | None:
        return await self.task_repo.get_latest_by_document(document_id)

    async def download_object(self, object_key: str) -> bytes:
        """读取存储中的原始文件字节，供下载 / 预览接口使用。"""
        return await self.file_service.download(object_key)

    async def delete(self, document_id: UUID) -> None:
        """删除文档。

        这里的执行顺序我们设计为先删 DB、再删 COS：

        - 如果先删 COS 再删 DB，COS 删完后 DB 这一步报错，文档记录里指向的
          object 就是「幽灵」。
        - 反过来，DB 删完即代表文档对用户消失，COS 即使残留也只是一个待清理
          的孤儿对象，用户体验更连贯。
        """
        document = await self.get_document(document_id)
        if document.status not in _DELETABLE_STATUSES:
            raise ValidationError("文档处理中，请等待完成或失败后再删除")

        object_key = document.cos_object_key
        await self.docs.delete(document)
        await self.session.commit()

        # 顺序很重要：先删数据库记录，再删对象。FileService.delete 内部
        # 只打 warning 不重抛，所以 COS 失败不会让接口报错（否则会出现
        # 「DB 里没了但用户看到 500」的困惑）。
        await self.file_service.delete(object_key)
        logger.info("document deleted: id=%s", document_id)

    async def retry(
        self,
        document_id: UUID,
    ) -> Document:
        """从 failed 重新触发 ingest。"""
        doc = await self.get_document(document_id)
        if doc.status != DocumentStatus.FAILED:
            raise ValidationError("仅失败状态的文档支持重试")

        # 防御性清场：理论上 failed 文档不该有 chunks，但如果是在写 chunks
        # 阶段失败的，可能已经写进去一部分，多这一步兜底总没坏处。
        await self.chunks.delete_by_document(document_id)
        doc.status = DocumentStatus.UPLOADING
        doc.error_message = None
        await self.session.commit()
        await self.session.refresh(doc)

        task = await self.task_repo.create(doc.id, IngestionTaskType.INGEST)
        await self.session.commit()
        await self.session.refresh(doc)
        ingest_document_task.delay(str(doc.id), str(task.id))
        logger.info("document retry scheduled: id=%s", doc.id)
        return doc
