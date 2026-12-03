"""对象存储的业务层封装。

业务代码只用这一层，不直接调用 CosClient。
将来换 S3 / OSS，只需要替换 CosClient，上层不动。
"""

from uuid import UUID

from qcloud_cos.cos_exception import CosClientError, CosServiceError

from app.core.logging import get_logger
from app.storage.cos_client import CosClient, get_cos_client

logger = get_logger(__name__)


class FileService:
    def __init__(self, cos: CosClient | None = None) -> None:
        self._cos = cos or get_cos_client()

    @property
    def bucket(self) -> str:
        return self._cos.bucket

    @property
    def region(self) -> str:
        return self._cos.region

    @staticmethod
    def build_object_key(document_id: UUID, suffix: str) -> str:
        """对象键 = documents/{document_id}{后缀}。

        用 document_id 而不是内容 hash：同一份文件被上传两次（不同记录）时，
        各自持有独立对象；删除其中一份不会让另一份的存储对象跟着消失。
        内容去重由 documents.file_hash 的唯一索引在数据库层完成。
        """
        return f"documents/{document_id}{suffix}"

    async def upload(
        self,
        *,
        key: str,
        content: bytes,
        mime_type: str,
    ) -> str:
        await self._cos.put_object(key=key, body=content, content_type=mime_type)
        return key

    async def download(self, object_key: str) -> bytes:
        return await self._cos.get_object(object_key)

    async def object_exists(self, key: str) -> bool:
        """判断对象是否存在。COS 的 head_object 在缺失时抛 404 业务错误。"""
        try:
            await self._cos.head_object(key)
            return True
        except CosServiceError as exc:
            if exc.get_status_code() == 404:
                return False
            raise
        except CosClientError:
            raise

    async def delete(self, object_key: str) -> None:
        """删除存储中的对象。

        失败仅打 warning 不重抛：调用方（DocumentService.delete）已经先把 DB
        行删掉，如果 COS 删除失败时再让整个请求挂掉，会出现「DB 还在 / 用户
        以为删了」的更糟状态。
        """
        try:
            await self._cos.delete_object(object_key)
        except (CosClientError, CosServiceError) as exc:
            logger.warning("cos delete failed: key=%s, err=%s", object_key, exc)


def get_file_service() -> FileService:
    return FileService()
