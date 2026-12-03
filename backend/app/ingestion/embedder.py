"""向量化：调用 DashScope 的 OpenAI 兼容接口生成 embedding。"""

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from app.core.config import settings
from app.core.exceptions import ConfigurationError

_embeddings: Embeddings | None = None


def get_embeddings() -> Embeddings:
    global _embeddings
    if _embeddings is not None:
        return _embeddings

    if not settings.embedding_api_key:
        raise ConfigurationError(
            "Embedding API Key 未配置，请在 .env 设置 EMBEDDING_API_KEY"
        )

    _embeddings = OpenAIEmbeddings(
        model=settings.embedding_model,
        # SecretStr 包裹: 避免密钥在日志 / 异常回溯里被明文打印
        api_key=SecretStr(settings.embedding_api_key),
        base_url=settings.embedding_base_url,
        dimensions=settings.embedding_dim,
        # 单次请求的文本条数上限。DashScope 的 text-embedding-v3
        # 一次最多接受 10 条，超过会报错，所以默认值是 10。
        chunk_size=settings.embedding_batch_size,
        # 关掉 tiktoken 长度检查：它按 OpenAI 的 tokenizer 估算 token 数并按
        # 8191 上限切分，对 DashScope 的模型并不适用，开着反而可能误切或报错。
        check_embedding_ctx_length=False,
    )
    return _embeddings
