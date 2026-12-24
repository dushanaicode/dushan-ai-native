from framework.starter_cache.public import CacheKey, CacheKeyContainer
from framework.starter_di.public import framework


@framework(providers=[CacheKeyContainer])
class MemberCacheKeyConstants(CacheKeyContainer):
    """会员模块缓存键声明。"""

    MEMBER_SEGMENT_USERS = CacheKey(
        key="member:segment_users",
        remark="动态分群命中的有序会员编号列表",
        client_name="default",
        default_ttl_seconds=3600,
    )
