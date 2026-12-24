from abc import ABC, abstractmethod
from pathlib import PurePosixPath
from urllib.parse import quote

from module_infra.framework.file.core.client.file_client import CopyResult


class AbstractFileClient(ABC):
    def __init__(self, identifier, config):
        self._id, self.config = identifier, config

    async def init(self):
        await self.do_init()

    @abstractmethod
    async def do_init(self): ...

    def get_id(self):
        return self._id

    @staticmethod
    def key(path):
        if (
            not isinstance(path, str)
            or not path
            or path.startswith(("/", "\\"))
            or "\\" in path
            or ":" in path
            or "\x00" in path
            or "//" in path
            or any(p in {".", ".."} for p in path.split("/"))
        ):
            raise ValueError("文件路径必须是存储根目录内的相对路径")
        return PurePosixPath(path).as_posix() + ("/" if path.endswith("/") else "")

    async def copy_if_absent(self, source_key: str, target_key: str) -> CopyResult | None:
        """在目标键不存在时排他复制对象且不删除源对象；无法保证防并发覆盖的后端必须拒绝。"""
        raise NotImplementedError("当前存储后端不支持条件排他复制")

    def _sanitize_path(self, path):
        return PurePosixPath(self.key(path))

    def format_file_url(self, domain, path):
        return (
            f"{str(domain).rstrip('/')}/admin-api/infra/file/{self._id}/get/{quote(path, safe='/')}"
        )

    def public_url_prefix(self) -> str:
        return self.format_file_url(self.config.domain, "")

    async def presign_get_url(self, path, expiration_seconds=None):
        return self.format_file_url(self.config.domain, self.key(path))

    async def close(self):
        return None

    @staticmethod
    def _validate_list_page_args(
        marker: str | None, max_keys: int
    ) -> tuple[tuple[int, str] | None, int]:
        if isinstance(max_keys, bool) or not isinstance(max_keys, int) or not 1 <= max_keys <= 1000:
            raise ValueError("max_keys 必须是 1 到 1000 之间的整数")
        if marker is None or marker == "":
            return None, max_keys
        if not isinstance(marker, str) or len(marker) <= 2 or marker[:2] not in {"d:", "f:"}:
            raise ValueError("目录续页游标格式无效")
        kind = 0 if marker.startswith("d:") else 1
        value = marker[2:]
        if not value.strip():
            raise ValueError("目录续页游标格式无效")
        return (kind, value), max_keys

    @classmethod
    def _paginate_listing(
        cls,
        files: list[dict],
        directories: list[dict],
        *,
        marker: str | None = None,
        max_keys: int = 1000,
    ) -> dict:
        cursor, limit = cls._validate_list_page_args(marker, max_keys)
        if cursor is None and len(directories) + len(files) <= limit:
            return {
                "files": files,
                "directories": directories,
                "isTruncated": False,
                "nextMarker": "",
            }
        entries: list[tuple[tuple[int, str], str, dict]] = []
        for directory in sorted(directories, key=lambda item: item["prefix"]):
            prefix = directory["prefix"]
            entries.append(((0, prefix), f"d:{prefix}", directory))
        for file_item in sorted(files, key=lambda item: item["key"]):
            key = file_item["key"]
            entries.append(((1, key), f"f:{key}", file_item))
        if cursor is not None:
            entries = [entry for entry in entries if entry[0] > cursor]
        page = entries[:limit]
        is_truncated = len(entries) > limit
        next_marker = page[-1][1] if is_truncated and page else ""
        page_directories = [entry[2] for entry in page if entry[0][0] == 0]
        page_files = [entry[2] for entry in page if entry[0][0] == 1]
        return {
            "files": page_files,
            "directories": page_directories,
            "isTruncated": is_truncated,
            "nextMarker": next_marker,
        }
