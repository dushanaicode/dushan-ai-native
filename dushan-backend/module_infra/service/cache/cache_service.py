from __future__ import annotations

from typing import Protocol, runtime_checkable

from framework.common.page import PageQuery, PageResult
from module_infra.controller.admin.cache.vo.cache.cache_cleanup_preset_resp_vo import (
    CacheCleanupPresetRespVO,
)
from module_infra.controller.admin.cache.vo.cache.cache_db_info_resp_vo import CacheDbInfoRespVO
from module_infra.controller.admin.cache.vo.cache.cache_info_resp_vo import CacheInfoRespVO
from module_infra.controller.admin.cache.vo.cache.cache_key_detail_resp_vo import (
    CacheKeyDetailRespVO,
)
from module_infra.controller.admin.cache.vo.cache.cache_key_page_resp_vo import (
    CacheKeyPageRespVO,
)
from module_infra.controller.admin.cache.vo.cache.cache_key_scan_resp_vo import (
    CacheKeyScanRespVO,
)
from module_infra.controller.admin.cache.vo.monitor.monitor_resp_vo import MonitorRespVO


@runtime_checkable
class CacheService(Protocol):
    """缓存管理服务接口"""

    async def get_cleanup_presets(self, db_name: str) -> list[CacheCleanupPresetRespVO]: ...

    async def cleanup_preset(self, preset: str, db_name: str) -> int: ...

    async def get_cache_monitor_info(self) -> MonitorRespVO:
        """获取缓存监控的统计信息"""
        ...

    async def get_cache_names(
        self, page_param: PageQuery | None = None
    ) -> PageResult[CacheInfoRespVO]:
        """获取所有预定义的缓存名称列表"""
        ...

    async def get_cache_keys(
        self, cache_name: str, page_param: PageQuery | None = None
    ) -> CacheKeyPageRespVO:
        """获取指定缓存名称下的键名列表及扫描截断状态"""
        ...

    async def get_cache_value(self, cache_name: str, cache_key: str) -> CacheInfoRespVO:
        """获取指定缓存名称和键名对应的缓存值"""
        ...

    async def clear_cache_by_name(self, cache_name: str) -> int:
        """清除指定缓存名称下的所有缓存项并返回实际删除数量"""
        ...

    async def clear_cache_by_key(self, db_name: str, cache_key: str) -> int:
        """按精确键删除指定 Redis 连接上的单条缓存并返回实际删除数量"""
        ...

    async def clear_all_caches(self, db_name: str) -> None:
        """清除指定 Redis 连接当前数据库中的所有缓存"""
        ...

    async def get_db_list(self) -> list[CacheDbInfoRespVO]:
        """获取所有配置的 Redis DB 列表"""
        ...

    async def scan_db_keys(
        self, db_name: str, pattern: str = "*", *, cursor: str = "0", limit: int = 5000
    ) -> CacheKeyScanRespVO:
        """按游标扫描指定 DB 中的 key 并显式返回截断标志"""
        ...

    async def get_key_detail(self, db_name: str, key: str) -> CacheKeyDetailRespVO:
        """获取指定 key 的详细信息"""
        ...

    async def delete_key(self, db_name: str, key: str) -> bool:
        """删除指定 DB 中的单个 key"""
        ...
