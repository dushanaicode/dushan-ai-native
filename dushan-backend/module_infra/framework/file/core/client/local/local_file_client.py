import asyncio
import hashlib
import os
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from functools import partial
from pathlib import Path, PurePosixPath

from loguru import logger

from framework.common.utils import AsyncioUtils
from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient
from module_infra.framework.file.core.client.file_client import CopyResult


class LocalFileClient(AbstractFileClient):
    async def do_init(self):
        self._base_path = Path(self.config.base_path).resolve()

    def _ensure_base_path(self) -> Path:
        try:
            resolved_base = self._base_path.resolve()
        except (OSError, RuntimeError):
            raise ValueError("文件路径越过配置的存储根目录") from None
        if resolved_base != self._base_path:
            raise ValueError("文件路径越过配置的存储根目录")
        return self._base_path

    def _get_absolute_path(self, key):
        base = self._ensure_base_path()
        parts = PurePosixPath(self.key(key)).parts
        if not parts:
            raise ValueError("文件路径越过配置的存储根目录")
        current = base
        resolved = base
        for part in parts:
            current = current / part
            try:
                resolved = current.resolve()
            except (OSError, RuntimeError):
                raise ValueError("文件路径越过配置的存储根目录") from None
            if not resolved.is_relative_to(base) or resolved == base:
                raise ValueError("文件路径越过配置的存储根目录")
        return resolved

    async def upload(self, path, content, file_type=None):
        url = self.format_file_url(self.config.domain, self.key(path))
        if path.endswith("/"):
            target = self._get_absolute_path(path)
            await asyncio.to_thread(target.mkdir, parents=True, exist_ok=False)
            return url, None
        created = await asyncio.to_thread(self._create_file, path, content)
        return url, partial(asyncio.to_thread, self._remove_created, path, created)

    def _create_file(self, path: str, content: bytes) -> os.stat_result:
        target = self._get_absolute_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target = self._get_absolute_path(path)
        with target.open("xb") as stream:
            stream.write(content)
            stream.flush()
            return os.fstat(stream.fileno())

    @staticmethod
    def _is_created_file(target: Path, created: os.stat_result) -> bool:
        current = target.stat(follow_symlinks=False)
        return (
            created.st_ino != 0
            and os.path.samestat(created, current)
            and (
                stat.S_ISDIR(created.st_mode)
                or (
                    created.st_size == current.st_size
                    and created.st_mtime_ns == current.st_mtime_ns
                )
            )
        )

    def _remove_created(self, path: str, created: os.stat_result) -> None:
        target = self._get_absolute_path(path)
        if not self._is_created_file(target, created):
            raise FileExistsError("文件或目录已变更，保留待核")
        if stat.S_ISDIR(created.st_mode) and any(target.iterdir()):
            raise OSError("目录已非空，保留待核")
        # 从公开键移入同盘独占目录后再验一次，避免先检查、后按原路径删除替换者。
        folder = Path(tempfile.mkdtemp(dir=target.parent, prefix=".rollback-"))
        detached = folder / "object"
        try:
            target.rename(detached)
            if not self._is_created_file(detached, created):
                # 硬链接恢复不会覆盖原路径上的新占用者。恢复失败时隔离副本保留待核。
                if not detached.is_dir():
                    os.link(detached, target, follow_symlinks=False)
                    detached.unlink()
                raise FileExistsError("清理时对象被替换，保留待核")
            if stat.S_ISDIR(created.st_mode):
                detached.rmdir()
            else:
                detached.unlink()
        finally:
            if os.path.lexists(detached):
                logger.warning(
                    "本地隔离对象保留待核：config_id={}，path_sha256={}，quarantine={}",
                    self._id,
                    hashlib.sha256(path.encode()).hexdigest(),
                    folder.name,
                )
            else:
                folder.rmdir()

    async def get_content(self, path):
        return await asyncio.to_thread(self._get_absolute_path(path).read_bytes)

    async def delete(self, path):
        target = self._get_absolute_path(path)
        await asyncio.to_thread(target.rmdir if target.is_dir() else target.unlink)

    async def list_objects(self, prefix="", delimiter="/", marker=None, max_keys=1000):
        self._validate_list_page_args(marker, max_keys)
        target = self._get_absolute_path(prefix) if prefix else self._ensure_base_path()
        return await asyncio.to_thread(self._list, target, marker, max_keys)

    def _list(self, target, marker=None, max_keys=1000):
        files, directories = [], []
        entries = (
            [] if target == self._base_path and not target.exists() else sorted(target.iterdir())
        )
        for item in entries:
            try:
                resolved = item.resolve()
            except (OSError, RuntimeError):
                continue
            if not resolved.is_relative_to(self._base_path) or resolved == self._base_path:
                continue
            relative = item.relative_to(self._base_path).as_posix()
            if item.is_dir():
                directories.append({"prefix": relative + "/", "name": item.name})
            elif item.is_file():
                info = item.stat()
                files.append(
                    {
                        "key": relative,
                        "name": item.name,
                        "size": info.st_size,
                        "lastModified": datetime.fromtimestamp(
                            info.st_mtime, timezone.utc
                        ).isoformat(),
                    }
                )
        return self._paginate_listing(files, directories, marker=marker, max_keys=max_keys)

    async def copy_if_absent(self, source_key: str, target_key: str) -> CopyResult:
        source_norm = self.key(source_key)
        target_norm = self.key(target_key)
        if source_norm == target_norm:
            raise ValueError("目标不能与源对象相同")
        if source_norm.endswith("/") != target_norm.endswith("/"):
            raise ValueError("源对象与目标对象类型不一致")
        try:
            return await AsyncioUtils.run_cancellation_shielded(
                asyncio.to_thread(self._copy_if_absent_sync, source_norm, target_norm)
            )
        except asyncio.CancelledError:
            logger.warning(
                "本地复制取消，保留待核：config_id={}，path_sha256={}",
                self._id,
                hashlib.sha256(target_norm.encode()).hexdigest(),
            )
            raise

    def _copy_if_absent_sync(self, source_key: str, target_key: str) -> CopyResult:
        source = self._get_absolute_path(source_key)
        target = self._get_absolute_path(target_key)
        directory = source_key.endswith("/")
        if not (source.is_dir() if directory else source.is_file()):
            raise FileNotFoundError(source_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target = self._get_absolute_path(target_key)
        created = False
        try:
            if directory:
                original = source.stat(follow_symlinks=False)
                target.mkdir()
                created = True
                copied = target.stat(follow_symlinks=False)
            else:
                with source.open("rb") as src_stream, target.open("xb") as dst_stream:
                    created = True
                    original = os.fstat(src_stream.fileno())
                    shutil.copyfileobj(src_stream, dst_stream)
                    dst_stream.flush()
                    copied = os.fstat(dst_stream.fileno())
            if not self._is_created_file(source, original) or not self._is_created_file(
                target, copied
            ):
                raise FileExistsError("复制期间对象已变更，保留待核")
        except BaseException:
            if created:
                logger.warning(
                    "本地复制中断，保留待核：config_id={}，path_sha256={}",
                    self._id,
                    hashlib.sha256(target_key.encode()).hexdigest(),
                )
            raise

        def remove_copy_side(
            key: str, identity: os.stat_result, other: str, other_identity: os.stat_result
        ) -> None:
            if not self._is_created_file(self._get_absolute_path(other), other_identity):
                raise FileExistsError("复制对象已变更，保留待核")
            self._remove_created(key, identity)

        return (
            partial(asyncio.to_thread, remove_copy_side, target_key, copied, source_key, original),
            partial(asyncio.to_thread, remove_copy_side, source_key, original, target_key, copied),
        )

    async def rename(self, old_key, new_key):
        old, new = self._get_absolute_path(old_key), self._get_absolute_path(new_key)
        if new.exists():
            raise FileExistsError(new_key)
        await asyncio.to_thread(new.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(old.rename, new)
