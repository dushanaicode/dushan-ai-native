from datetime import datetime, timezone
from math import ceil

from framework.starter_cache.public import BaseCacheDAO
from framework.starter_di.public import (
    dao,
)
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO


@dao
class OAuth2AccessTokenRedisDAO(BaseCacheDAO):
    """仅缓存摘要到记录编号的定位结果；有效性必须重新读取主库。"""

    def __init__(self):
        super().__init__(SystemCacheKeyConstants.OAUTH2_ACCESS_TOKEN)

    async def cache_token(self, token: OAuth2AccessTokenDO) -> bool:
        ttl = ceil(
            (token.expires_time - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds()
        )
        if ttl <= 0 or token.revoked:
            await self.delete(token.token_digest)
            return False
        await self.set(token.token_digest, token.id, ttl_seconds=ttl)
        return True
