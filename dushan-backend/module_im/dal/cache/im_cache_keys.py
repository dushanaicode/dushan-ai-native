from framework.starter_cache.public import CacheKey, CacheKeyContainer
from framework.starter_di.public import framework


@framework(providers=[CacheKeyContainer])
class ImCacheKeys(CacheKeyContainer):
    REFERENCE = CacheKey(
        key="im:ws_reference",
        remark="网关连接的私有复核引用",
        client_name="default",
        default_ttl_seconds=90,
    )
