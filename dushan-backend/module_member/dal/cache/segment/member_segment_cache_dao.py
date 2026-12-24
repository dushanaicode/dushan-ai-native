from collections.abc import Awaitable, Callable, Iterable, Sequence

from framework.starter_cache.public import BaseCacheDAO, CacheGenerationState
from framework.starter_di.public import dao
from module_member.dal.cache.member_cache_key_constants import MemberCacheKeyConstants


@dao
class MemberSegmentCacheDAO(BaseCacheDAO):
    """会员动态分群成员缓存 DAO，按统一键前缀与 generation 栅栏读写。"""

    def __init__(self) -> None:
        super().__init__(MemberCacheKeyConstants.MEMBER_SEGMENT_USERS)

    async def get_user_ids(self, segment_id: int) -> list[int] | None:
        """读取分群缓存的有序会员编号列表；未命中返回 None。"""
        result = await self.get(str(segment_id))
        if not result.hit or result.value is None:
            return None
        return [int(uid) for uid in result.value]

    async def get_or_load_user_ids(
        self, segment_id: int, loader: Callable[[], Awaitable[list[int]]]
    ) -> list[int]:
        """命中返回缓存列表，未命中走 generation 保护的并发回源发布。"""
        loaded = await self.get_or_load(str(segment_id), loader)
        if loaded is None:
            return []
        return [int(uid) for uid in loaded]

    async def publish_user_ids(
        self,
        segment_id: int,
        user_ids: Sequence[int],
        snapshot: tuple[CacheGenerationState, ...],
    ) -> bool:
        """按 generation 快照条件发布计算结果，若期间发生失效则自动丢弃旧值。"""
        return await self.publish_loaded_value(
            str(segment_id), [int(uid) for uid in user_ids], snapshot
        )

    async def delete_segment(self, segment_id: int) -> int:
        """删除单个分群缓存。"""
        return await self.delete(str(segment_id))

    async def delete_segments(self, segment_ids: Iterable[int]) -> int:
        """批量删除指定分群缓存。"""
        return await self.delete_many([str(segment_id) for segment_id in segment_ids])
