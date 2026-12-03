"""文档解析：把上传的原始文件转成结构化 markdown。

注意 import 的 Document 来自 langchain_core，用于在切分和向量化流程中
传递文本片段。它和 app.models.models.Document（数据库表模型）同名但职责
完全不同，两者不要混淆。
"""

import asyncio
import io

from docling.datamodel.base_models import ConversionStatus, DocumentStream
from docling.document_converter import DocumentConverter
from docling_core.types.doc.document import DoclingDocument
from langchain_core.documents import Document

from app.core.exceptions import AppException
from app.core.logging import get_logger

logger = get_logger(__name__)


class DocumentParseError(AppException):
    code = "document_parse_error"
    message = "文档解析失败"
    status_code = 400


_converter: DocumentConverter | None = None


def _get_converter() -> DocumentConverter:
    """单例：DocumentConverter 内部会加载模型，初始化较重。

    这里复用同一个实例，避免每次解析都新建、重复加载模型。
    注：调用方通过 asyncio.to_thread 串行/并发调用它，首次并发构造存在
    极小的竞态（会多构造一次），代价只是一次多余初始化，不影响正确性。
    """
    global _converter
    if _converter is None:
        _converter = DocumentConverter()
    return _converter


def _convert_sync(filename: str, content: bytes) -> DoclingDocument:
    source = DocumentStream(name=filename, stream=io.BytesIO(content))
    result = _get_converter().convert(source)

    # docling 在 raises_on_error=False 时才返回失败状态；这里显式检查，
    # 避免把「解析失败但没抛异常」的结果当成空文档悄悄入库。
    if result.status != ConversionStatus.SUCCESS:
        detail = "; ".join(str(e) for e in result.errors) or "no detail"
        raise DocumentParseError(f"Docling 解析未成功({result.status}): {detail}")

    return result.document


async def parse(filename: str, content: bytes) -> list[Document]:
    """解析并转成 LangChain Document 列表。"""
    try:
        markdown = await asyncio.to_thread(_convert_sync_markdown, filename, content)
    except DocumentParseError:
        raise
    except Exception as exc:
        logger.exception("docling parse failed: %s", filename)
        raise DocumentParseError(f"Docling 解析失败: {exc}") from exc

    if not markdown.strip():
        raise DocumentParseError("解析结果为空，文档可能损坏或不受支持")

    return [
        Document(
            page_content=markdown,
            metadata={"source": filename},
        )
    ]


def _convert_sync_markdown(filename: str, content: bytes) -> str:
    """解析并直接导出 markdown。"""
    return _convert_sync(filename, content).export_to_markdown()


async def parse_to_docling(filename: str, content: bytes) -> DoclingDocument:
    """解析并返回 DoclingDocument，供结构感知切分使用。"""
    try:
        return await asyncio.to_thread(_convert_sync, filename, content)
    except DocumentParseError:
        raise
    except Exception as exc:
        logger.exception("docling parse failed: %s", filename)
        raise DocumentParseError(f"Docling 解析失败: {exc}") from exc
