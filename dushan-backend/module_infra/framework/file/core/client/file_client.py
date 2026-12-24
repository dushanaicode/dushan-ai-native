from __future__ import annotations

from typing import Protocol, runtime_checkable

from framework.common.utils.cleanup_utils import AsyncCleanupAction

type UploadResult = tuple[str, AsyncCleanupAction | None]
type CopyResult = tuple[AsyncCleanupAction, AsyncCleanupAction]


@runtime_checkable
class FileClient(Protocol):
    """文件客户端接口"""

    def get_id(self) -> int:
        """获得客户端编号"""
        ...

    def public_url_prefix(self) -> str:
        """返回公开访问地址中位于存储路径之前的前缀"""
        ...

    async def upload(self, path: str, content: bytes, file_type: str) -> UploadResult:
        """返回访问地址及仅针对本次创建的补偿动作。无独立凭据时不提供动作。"""
        ...

    async def delete(self, path: str) -> None:
        """删除文件"""
        ...

    async def get_content(self, path: str) -> bytes:
        """获得文件内容"""
        ...

    async def presign_get_url(self, path: str, expiration_seconds: int | None = None) -> str:
        """生成文件读取的预签名地址"""
        ...

    async def list_objects(
        self,
        prefix: str = "",
        delimiter: str = "/",
        marker: str | None = None,
        max_keys: int = 1000,
    ) -> dict:
        """
        列举指定前缀下的对象和公共前缀（子目录）

        :param prefix: 目录前缀，如 "images/2024/"（空字符串表示根目录）
        :param delimiter: 分隔符，默认 "/"
        :param marker: 续页游标
        :param max_keys: 单页最大返回条数（1-1000）
        :return: {
            "files": [{"key": "...", "name": "...", "size": 0, "lastModified": "..."}],
            "directories": [{"prefix": "...", "name": "..."}],
            "isTruncated": False,
            "nextMarker": ""
        }
        """
        ...

    async def copy_if_absent(self, source_key: str, target_key: str) -> CopyResult | None:
        """排他复制，返回撤销目标、退役源的精确动作。不能绑定身份时无凭据，禁止据此改名。"""
        ...

    async def rename(self, old_key: str, new_key: str) -> None:
        """重命名文件或目录"""
        ...

    async def close(self) -> None:
        """关闭客户端连接和资源"""
        ...
