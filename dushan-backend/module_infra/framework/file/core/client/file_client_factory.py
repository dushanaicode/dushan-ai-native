import asyncio
from contextlib import asynccontextmanager

from loguru import logger

from framework.common.utils import CleanupUtils
from framework.starter_di.public import (
    Inject,
    framework,
    pre_destroy_hook,
)
from module_infra.dal.mapper.file.file_content_mapper import FileContentMapper
from module_infra.framework.file.core.client.db.db_file_client import DBFileClient
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum


class _ClientEntry:
    __slots__ = ("client", "closed", "in_use", "retired")

    def __init__(self, client) -> None:
        self.client = client
        self.in_use: int = 0
        self.retired: bool = False
        self.closed: bool = False


@framework
class FileClientFactory:
    contents: FileContentMapper = Inject()

    def __init__(self):
        self.clients = {}
        self._entries: dict[int, _ClientEntry] = {}
        self._retired_entries: set[_ClientEntry] = set()
        self.lock = asyncio.Lock()

    async def _ensure_entry(self, config_id, storage, config_dict, *, acquire: bool):
        kind = FileStorageEnum.from_code(storage)
        config = kind.config_class.model_validate(config_dict)
        async with self.lock:
            old = self.clients[config_id] if config_id in self.clients else None
            if old is not None and type(old) is kind.client_class and old.config == config:
                entry = self._entries[id(old)]
                if acquire:
                    entry.in_use += 1
                return entry, None
            client = (
                kind.client_class(config_id, config, self.contents)
                if kind.client_class is DBFileClient
                else kind.client_class(config_id, config)
            )
            try:
                await client.init()
            except BaseException:
                await client.close()
                raise
            entry = _ClientEntry(client)
            if acquire:
                entry.in_use += 1
            self.clients[config_id] = client
            self._entries[id(client)] = entry
            replaced_to_close = None
            if old is not None:
                old_entry = self._entries[id(old)]
                old_entry.retired = True
                if old_entry.in_use == 0 and not old_entry.closed:
                    old_entry.closed = True
                    self._entries.pop(id(old), None)
                    replaced_to_close = old
                else:
                    self._retired_entries.add(old_entry)
            return entry, replaced_to_close

    @staticmethod
    async def _close_retired_client(client, config_id) -> None:
        error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
            client.close, "延迟关闭已驱逐的文件客户端"
        )
        if error is not None:
            logger.warning(
                "延迟关闭已驱逐的文件客户端失败：config_id={}，error_type={}",
                config_id,
                type(error).__name__,
            )
        if cancellation is not None:
            raise cancellation

    async def _release_entry(self, entry: _ClientEntry, config_id) -> None:
        entry.in_use -= 1
        if entry.in_use == 0 and entry.retired and not entry.closed:
            entry.closed = True
            self._retired_entries.discard(entry)
            self._entries.pop(id(entry.client), None)
            await self._close_retired_client(entry.client, config_id)

    async def get_or_create_client(self, config_id, storage, config_dict):
        entry, replaced_to_close = await self._ensure_entry(
            config_id, storage, config_dict, acquire=False
        )
        if replaced_to_close is not None:
            await replaced_to_close.close()
        return entry.client

    @asynccontextmanager
    async def lease_client(self, config_id, storage, config_dict):
        """借用缓存的文件客户端；在途借用未归零前，驱逐或替换不会提前关闭该实例。"""
        entry, replaced_to_close = await self._ensure_entry(
            config_id, storage, config_dict, acquire=True
        )
        try:
            if replaced_to_close is not None:
                await self._close_retired_client(replaced_to_close, config_id)
            yield entry.client
        finally:
            await self._release_entry(entry, config_id)

    async def evict(self, config_id):
        client_to_close = None
        async with self.lock:
            if config_id in self.clients:
                client = self.clients.pop(config_id)
                entry = self._entries[id(client)]
                entry.retired = True
                if entry.in_use == 0 and not entry.closed:
                    entry.closed = True
                    self._entries.pop(id(client), None)
                    client_to_close = client
                else:
                    self._retired_entries.add(entry)
        if client_to_close is not None:
            await client_to_close.close()

    @pre_destroy_hook
    async def close_all_clients(self):
        errors = []
        entries_to_close: list[_ClientEntry] = []
        seen: set[int] = set()
        for entry in (*self._entries.values(), *self._retired_entries):
            if id(entry.client) not in seen and not entry.closed:
                seen.add(id(entry.client))
                entry.retired = True
                entry.closed = True
                entries_to_close.append(entry)
        self.clients.clear()
        self._entries.clear()
        self._retired_entries.clear()
        for entry in entries_to_close:
            error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                entry.client.close, "文件客户端关闭"
            )
            if error is not None:
                errors.append(error)
            if cancellation is not None:
                errors.append(cancellation)
        if errors:
            raise BaseExceptionGroup("文件客户端关闭失败", errors)
