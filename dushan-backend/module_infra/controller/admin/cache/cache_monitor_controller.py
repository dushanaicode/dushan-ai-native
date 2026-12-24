from fastapi import APIRouter, Depends, Query

from framework.common.page import PageQuery, PageResult
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    Result,
    RoutePolicy,
)
from module_infra.controller.admin.cache.vo.cache.cache_cleanup_preset_resp_vo import (
    CacheCleanupPresetRespVO,
)
from module_infra.controller.admin.cache.vo.cache.cache_cleanup_req_vo import CacheCleanupReqVO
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
from module_infra.controller.admin.cache.vo.cache.cache_keys_req_vo import CacheKeysReqVO
from module_infra.controller.admin.cache.vo.cache.cache_value_req_vo import CacheValueReqVO
from module_infra.controller.admin.cache.vo.cache.clear_cache_all_req_vo import (
    ClearCacheAllReqVO,
)
from module_infra.controller.admin.cache.vo.cache.clear_cache_by_key_req_vo import (
    ClearCacheByKeyReqVO,
)
from module_infra.controller.admin.cache.vo.cache.clear_cache_by_name_req_vo import (
    ClearCacheByNameReqVO,
)
from module_infra.controller.admin.cache.vo.cache.delete_key_req_vo import DeleteKeyReqVO
from module_infra.controller.admin.cache.vo.cache.key_detail_req_vo import KeyDetailReqVO
from module_infra.controller.admin.cache.vo.cache.scan_db_keys_req_vo import ScanDbKeysReqVO
from module_infra.service.cache.cache_service import CacheService

cache_monitor_controller = APIRouter(prefix="/cache/monitor", tags=["Infra - 缓存监控"])


class CacheMonitorController:
    @staticmethod
    @cache_monitor_controller.get("/cleanup-presets", summary="查看当前连接的清理预设")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def cleanup_presets(
        db_name: str = Query(alias="dbName", min_length=1, max_length=63),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[list[CacheCleanupPresetRespVO]]:
        return Result.success(await cache_service.get_cleanup_presets(db_name))

    @staticmethod
    @cache_monitor_controller.post("/cleanup-preset", summary="作者执行已登记的缓存清理预设")
    @RoutePolicy(
        permissions=("infra:cache:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def cleanup_preset(
        req: CacheCleanupReqVO,
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[int]:
        return Result.success(await cache_service.cleanup_preset(req.preset, req.db_name))

    @staticmethod
    @cache_monitor_controller.get("/get-names", summary="获得所有缓存名称")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_cache_names(
        page_param: PageQuery = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[PageResult[CacheInfoRespVO]]:
        result: PageResult[CacheInfoRespVO] = await cache_service.get_cache_names(page_param)
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.get("/get-keys", summary="获得指定缓存名称下的键列表")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_cache_keys(
        req_vo: CacheKeysReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[CacheKeyPageRespVO]:
        result: CacheKeyPageRespVO = await cache_service.get_cache_keys(req_vo.key_prefix, req_vo)
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.get("/get-value", summary="获得指定缓存键的值")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_cache_value(
        req_vo: CacheValueReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[CacheInfoRespVO]:
        result: CacheInfoRespVO = await cache_service.get_cache_value(
            req_vo.key_prefix, req_vo.cache_key
        )
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.delete("/clear-cache-name", summary="清除指定缓存名称下的所有缓存")
    @RoutePolicy(
        permissions=("infra:cache:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def clear_cache_by_name(
        req_vo: ClearCacheByNameReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[int]:
        deleted = await cache_service.clear_cache_by_name(req_vo.key_prefix)
        return Result.success(data=deleted)

    @staticmethod
    @cache_monitor_controller.delete(
        "/clear-cache-key", summary="按精确键删除指定连接上的单个缓存键"
    )
    @RoutePolicy(
        permissions=("infra:cache:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def clear_cache_by_key(
        req_vo: ClearCacheByKeyReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[int]:
        deleted = await cache_service.clear_cache_by_key(req_vo.db_name, req_vo.cache_key)
        return Result.success(data=deleted)

    @staticmethod
    @cache_monitor_controller.delete(
        "/clear-cache-all", summary="清除指定 Redis 连接当前库缓存(FLUSHDB)"
    )
    @RoutePolicy(
        permissions=("infra:cache:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def clear_all_caches(
        req_vo: ClearCacheAllReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[bool]:
        await cache_service.clear_all_caches(req_vo.db_name)
        return Result.success(data=True)

    @staticmethod
    @cache_monitor_controller.get("/db-list", summary="获取所有配置的 Redis DB 列表")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_db_list(
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[list[CacheDbInfoRespVO]]:
        result = await cache_service.get_db_list()
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.get("/db-keys", summary="按游标扫描指定 DB 中的 key")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def scan_db_keys(
        req_vo: ScanDbKeysReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[CacheKeyScanRespVO]:
        result = await cache_service.scan_db_keys(
            req_vo.db_name, req_vo.pattern, cursor=req_vo.cursor, limit=req_vo.limit
        )
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.get("/key-detail", summary="获取指定 key 的详细信息")
    @RoutePolicy(
        permissions=("infra:cache:get-names",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_key_detail(
        req_vo: KeyDetailReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[CacheKeyDetailRespVO]:
        result = await cache_service.get_key_detail(req_vo.db_name, req_vo.key)
        return Result.success(data=result)

    @staticmethod
    @cache_monitor_controller.delete("/delete-key", summary="删除指定 DB 中的单个 key")
    @RoutePolicy(
        permissions=("infra:cache:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def delete_key(
        req_vo: DeleteKeyReqVO = Query(),
        cache_service: CacheService = Depends(DiDependency(CacheService)),
    ) -> Result[bool]:
        result = await cache_service.delete_key(req_vo.db_name, req_vo.key)
        return Result.success(data=result)
