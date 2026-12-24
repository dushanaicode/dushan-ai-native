import asyncio
import json
import re

from framework.common.exception import IllegalArgumentException
from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_cache.core.cache_manager import CacheManager
from framework.starter_di.public import (
    Inject,
    dao,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_web.public import RequestContext
from module_infra.controller.admin.cache.vo.cache.cache_key_detail_resp_vo import (
    CacheKeyDetailRespVO,
)
from module_infra.controller.admin.cache.vo.cache.cache_key_scan_resp_vo import (
    CacheKeyScanRespVO,
)

_CURSOR_PATTERN = re.compile(r"^\d+$")
_MAX_SCAN_KEYS = 5000


@dao
class CacheMonitorDAO:
    manager: CacheManager = Inject()
    settings: CacheSettings = Inject()
    translator: I18nTranslator = Inject()

    async def get_all_redis_clients(self):
        return {entry.name: self.manager.get_client(entry.name) for entry in self.settings.clients}

    async def get_redis_info(self):
        return await self.manager.get_default_client().info()

    async def get_db_size(self):
        return await self.manager.get_default_client().dbsize()

    async def get_command_stats(self):
        return await self.manager.get_default_client().info("commandstats")

    async def scan_keys(
        self, pattern: str, client_name: str, *, cursor: str = "0", max_keys: int = _MAX_SCAN_KEYS
    ) -> CacheKeyScanRespVO:
        return await self.scan_all_keys_in_db(
            client_name, pattern, max_keys=max_keys, cursor=cursor
        )

    async def get_value(self, key: str, client_name: str):
        detail = await self.get_key_detail(client_name, key)
        return detail.value

    async def delete_keys(self, keys, client_name: str):
        return await self.manager.get_client(client_name).unlink(*keys) if keys else 0

    async def delete_matching(self, client_name: str, pattern: str) -> int:
        client = self.manager.get_client(client_name)
        deleted, batch = 0, []
        async for key in client.scan_iter(match=pattern, count=200):
            batch.append(key)
            if len(batch) == 200:
                deleted += await client.unlink(*batch)
                batch.clear()
        if batch:
            deleted += await client.unlink(*batch)
        return deleted

    async def flush_db(self, client_name: str):
        return await self.manager.get_client(client_name).flushdb(asynchronous=True)

    async def get_all_client_stats(self):
        clients = await self.get_all_redis_clients()
        results = await asyncio.gather(
            *(self._get_client_stats(client) for client in clients.values())
        )
        return dict(zip(clients, results, strict=True))

    @staticmethod
    async def _get_client_stats(client):
        info, size = await asyncio.gather(client.info(), client.dbsize())
        return {"info": info, "dbsize": size}

    async def scan_all_keys_in_db(
        self,
        db_name: str,
        pattern: str = "*",
        max_keys: int = _MAX_SCAN_KEYS,
        cursor: str = "0",
    ) -> CacheKeyScanRespVO:
        if not isinstance(cursor, str) or not _CURSOR_PATTERN.fullmatch(cursor):
            raise IllegalArgumentException(
                msg="扫描游标必须为非负整数字符串", message_key="validation.infra.cache.cursor"
            )
        if (
            isinstance(max_keys, bool)
            or not isinstance(max_keys, int)
            or not (1 <= max_keys <= _MAX_SCAN_KEYS)
        ):
            raise IllegalArgumentException(
                msg="扫描条数上限必须为 1 到 5000 的整数",
                message_key="validation.infra.cache.limit",
            )
        client = self.manager.get_client(db_name)
        seen: set[str] = set()
        current_cursor = int(cursor)
        while True:
            remaining = max_keys - len(seen)
            batch_count = min(200, max(1, remaining))
            raw_cursor, batch = await client.scan(
                cursor=current_cursor, match=pattern, count=batch_count
            )
            current_cursor = int(raw_cursor)
            for key in batch:
                seen.add(key)
            if current_cursor == 0 or len(seen) >= max_keys:
                break
        return CacheKeyScanRespVO(
            keys=sorted(seen),
            cursor=str(current_cursor),
            truncated=current_cursor != 0,
            limit=max_keys,
        )

    async def get_key_detail(self, db_name, key):
        client = self.manager.get_client(db_name)
        kind = await client.type(key)
        ttl = await client.ttl(key)
        if re.search(
            r"password|secret|credential|token|ticket|file_config|mail_account|sms_channel|social"
            r"|qr_login|captcha|auth:state|^mq:|^im:ws_reference:",
            key,
            re.I,
        ):
            value, size = "[redacted]", None
        else:
            value, size = await self._get_key_value_by_type(client, key, kind)
        return CacheKeyDetailRespVO(
            key=key, key_type=kind, ttl=ttl, db_name=db_name, value=value, size=size
        )

    async def delete_raw_key(self, db_name, key):
        return await self.manager.get_client(db_name).unlink(key)

    async def _get_key_value_by_type(self, client, key, kind):
        if kind == "none":
            return None, None
        if kind == "string":
            raw = await client.getrange(key, 0, 8191)
            return raw, await client.strlen(key)
        if kind == "hash":
            _, entries = await client.hscan(key, count=100)
            data = dict(list(entries.items())[:100])
            size = await client.hlen(key)
        elif kind == "list":
            data = await client.lrange(key, 0, 99)
            size = await client.llen(key)
        elif kind == "set":
            _, entries = await client.sscan(key, count=100)
            data = entries[:100]
            size = await client.scard(key)
        elif kind == "zset":
            data = [
                {"member": v, "score": score}
                for v, score in await client.zrange(key, 0, 99, withscores=True)
            ]
            size = await client.zcard(key)
        elif kind == "stream":
            data = [
                {
                    "id": identifier,
                    "fields": fields,
                }
                for identifier, fields in await client.xrange(key, count=100)
            ]
            size = await client.xlen(key)
        else:
            message = self.translator.translate_any_scope(
                "infra.cache.unsupported_type",
                RequestContext.current().accept_language,
                default=f"不支持的类型: {kind}",
                args=(kind,),
            )
            return message, None
        return json.dumps(data, ensure_ascii=False), size
