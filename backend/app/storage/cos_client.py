"""腾讯云 COS 客户端封装。"""

import asyncio

from qcloud_cos import CosConfig, CosS3Client
from qcloud_cos.cos_exception import CosClientError, CosServiceError

from app.core.config import settings
from app.core.exceptions import ConfigurationError
from app.core.logging import get_logger

logger = get_logger(__name__)

# 单次读取的块大小。SDK 的 StreamBody.read() 内部走 iter_content，
# 会对带 Content-Encoding 的对象做正确解码。
_READ_CHUNK_SIZE = 1024 * 1024


class CosClient:
    def __init__(self) -> None:
        if not settings.cos_configured:
            raise ConfigurationError(
            "腾讯云 COS 未配置。请在 application-local.yml 或 .env 中"
            "填写 COS_SECRET_ID / COS_SECRET_KEY / COS_BUCKET"
        )

        config = CosConfig(
            Region=settings.cos_region,
            SecretId=settings.cos_secret_id,
            SecretKey=settings.cos_secret_key,
        )
        self._client = CosS3Client(config)
        self._bucket = settings.cos_bucket

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def region(self) -> str:
        return settings.cos_region

    async def ping(self) -> bool:
        """通过 head_bucket 验证凭据与桶可达性。"""
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self._bucket)
            return True
        except (CosClientError, CosServiceError) as exc:
            logger.warning("COS ping failed: %s", exc)
            return False

    async def put_object(self, *, key: str, body: bytes, content_type: str) -> None:
        """上传字节流到指定 object key。同名覆盖。"""
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=body,
            ContentType=content_type,
        )

    async def get_object(self, key: str) -> bytes:
        """读取 object 的全部字节。

        不用 get_raw_stream().read()：那条路绕过 SDK 的解码逻辑，
        对象带 Content-Encoding 时会拿到压缩后的字节。这里循环调用
        StreamBody.read()，它内部走 iter_content，能正确处理解码。
        """

        def _read_all() -> bytes:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            stream_body = response["Body"]
            chunks: list[bytes] = []
            while True:
                chunk = stream_body.read(_READ_CHUNK_SIZE)
                if not chunk:
                    break
                if isinstance(chunk, str):  # 空内容时 SDK 可能返回 ''
                    chunk = chunk.encode()
                chunks.append(chunk)
            return b"".join(chunks)

        return await asyncio.to_thread(_read_all)

    async def head_object(self, key: str) -> None:
        """探测 object 是否存在。不存在时 SDK 抛 CosServiceError(404)。"""
        await asyncio.to_thread(
            self._client.head_object, Bucket=self._bucket, Key=key
        )

    async def delete_object(self, key: str) -> None:
        """删除指定 object。腾讯云 SDK 删除不存在的 key 不会抛 404，天然幂等。"""
        await asyncio.to_thread(
            self._client.delete_object, Bucket=self._bucket, Key=key
        )


_cos_client: CosClient | None = None


def get_cos_client() -> CosClient:
    """惰性构造；未配置时直接抛 ConfigurationError，由全局错误处理器转 503。"""
    global _cos_client
    if _cos_client is None:
        _cos_client = CosClient()
    return _cos_client
