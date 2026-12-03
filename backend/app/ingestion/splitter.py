"""文本切分：把解析出的文档切成可检索的 chunk。

提供两种模式：
  split()        纯字符递归切分（轻量、快）
  split_hybrid() Docling 结构感知切分（额外产出 label / page_no / section_path）

两种模式的粒度都由 settings.chunk_size 控制（以字符计）。
"""

import hashlib
from typing import Any

from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.types.doc.document import DoclingDocument
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import settings

_chunker: HybridChunker | None = None

# 一个 chunk 覆盖多个元素类型时的连接符
_LABEL_SEP = ","


class CharTokenizer(BaseTokenizer):
    """按字符数计数的 tokenizer，供 HybridChunker 使用。

    为什么不用默认的 HuggingFace tokenizer：
      HybridChunker 默认 max_tokens=256，那是 BERT 的 token 语义。
      中文里「1 字符 ≈ 1 token」，256 会把 CHUNK_SIZE=600 的内容切成
      一半多一点，配置项形同虚设。改用字符计数后，chunk_size 的语义
      在两种切分模式下完全一致。

    只实现 HybridChunker 需要的计数能力，不加载任何模型。
    """

    max_chars: int = 512

    def count_tokens(self, text: str) -> int:
        return len(text)

    def get_max_tokens(self) -> int:
        return self.max_chars

    def get_tokenizer(self) -> Any:
        # HybridChunker 在需要细分时会把这里的返回值交给
        # semchunk.chunkerify()，而它要求一个 Callable[[str], int]。
        # len 正好符合这个契约（按字符计数），传 None 会报
        # "the first argument must be callable"。
        return len


def _build_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        # LangChain 默认分隔符 ["\n\n", "\n", " ", ""] 偏英文场景，
        # 对中文连续段落不友好。这里加中文标点，并补 ASCII 标点，
        # 让中英混排文档都能在自然语义点断开。
        separators=[
            "\n\n", "\n",
            "。", "！", "？", "；", "，",
            ".", "!", "?", ";", ",",
            " ", "",
        ],
        length_function=len,
        is_separator_regex=False,
    )


def _get_chunker() -> HybridChunker:
    """单例：避免每次切分都重建 chunker（tokenizer 初始化有开销）。"""
    global _chunker
    if _chunker is None:
        _chunker = HybridChunker(
            tokenizer=CharTokenizer(max_chars=settings.chunk_size)
        )
    return _chunker


def _chunk_metadata(text: str, index: int) -> dict:
    return {
        "chunk_index": index,
        "chunk_hash": hashlib.sha256(text.encode("utf-8")).hexdigest()[:32],
    }


def split(documents: list[Document]) -> list[Document]:
    """纯字符递归切分，并补齐 chunk 级 metadata。"""
    chunks = _build_splitter().split_documents(documents)
    for index, chunk in enumerate(chunks):
        chunk.metadata.update(_chunk_metadata(chunk.page_content, index))
    return chunks


def _labels_of(chunk: Any) -> str | None:
    """chunk 覆盖的元素类型，去重后连接（text / table / list_item ...）。"""
    labels: list[str] = []
    for item in getattr(chunk.meta, "doc_items", None) or []:
        raw = getattr(item, "label", None)
        if raw is None:
            continue
        value = getattr(raw, "value", None) or str(raw)
        if value not in labels:
            labels.append(value)
    return _LABEL_SEP.join(labels) if labels else None


def _page_no_of(chunk: Any) -> int | None:
    """第一个有页码的 provenance。非分页格式（HTML）返回 None。"""
    for item in getattr(chunk.meta, "doc_items", None) or []:
        for prov in getattr(item, "prov", None) or []:
            page_no = getattr(prov, "page_no", None)
            if page_no is not None:
                return int(page_no)
    return None


def _section_path_of(chunk: Any) -> str | None:
    """标题层级拼成 '第一章 > 1.1 小节'。"""
    headings = getattr(chunk.meta, "headings", None) or []
    cleaned = [h.strip() for h in headings if h and h.strip()]
    return " > ".join(cleaned) if cleaned else None


def split_hybrid(doc: DoclingDocument) -> list[Document]:
    """结构感知切分：保留标题层级、页码与元素类型。

    比 split() 多产出三个字段（由 pipeline 写入同名数据库列）：
      label        元素类型，用于按类型过滤或前端展示图标
      page_no      所在页码，PDF 有效、HTML 为 None
      section_path 标题路径，如 "第一章 > 1.1 小节"
    """
    out: list[Document] = []
    for index, chunk in enumerate(_get_chunker().chunk(dl_doc=doc)):
        text = chunk.text
        if not text.strip():
            continue
        metadata = _chunk_metadata(text, index)
        metadata["source"] = doc.name
        metadata["label"] = _labels_of(chunk)
        metadata["page_no"] = _page_no_of(chunk)
        metadata["section_path"] = _section_path_of(chunk)
        out.append(Document(page_content=text, metadata=metadata))
    return out
