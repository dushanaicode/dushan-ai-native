import json
from collections.abc import Callable
from functools import wraps
from typing import Any, get_type_hints

from pydantic import TypeAdapter, ValidationError

from framework.starter_cache.core.cache_handler import CacheHandler
from framework.starter_cache.core.cache_load_through_coordinator import CacheLoadThroughCoordinator
from framework.starter_cache.decorators.key_builder import KeyBuilder
from framework.starter_cache.definitions.constants.cache_error_codes import CacheErrorCodes
from framework.starter_cache.definitions.constants.cache_lock_defaults import CacheLockDefaults
from framework.starter_cache.exception.cache_exception import CacheException
from framework.starter_cache.lock.distributed_lock import DistributedLock
from framework.starter_cache.model.cache_key import CacheKey
from framework.starter_cache.model.cache_read_result import CacheReadResult
from framework.starter_di.context.application_context import ApplicationContext


class Cacheable:
    """给异步查询方法加上读缓存与回源的装饰器。

    用法：

        @cache(SystemCacheKeyConstants.ROLE, key="id:{{role_id}}", ttl_seconds=3600)
        async def get_role(self, role_id: int) -> RoleCacheDTO | None:
            role = await self.role_mapper.select_by_id(role_id)
            return RoleCacheDTO.model_validate(role) if role is not None else None

    被装饰函数必须声明可解析的返回类型：缓存里存的是 JSON，读回后要按声明的类型
    重新校验，否则调用方会拿到 dict 而不是模型对象。只有来自缓存的值才做这次校验，
    刚回源得到的对象原样返回，因此回源方法必须显式把 ORM DO 转为声明的 DTO。
    校验失败按缓存内容损坏处理，删除后重新回源。

    组件每次调用都通过 ApplicationContext.lookup 从当前应用解析，绝不在类上缓存实例；
    否则第一个应用创建的 CacheHandler 会被之后所有应用共用，跨应用串数据。
    """

    @classmethod
    def cache(
        cls,
        cache_key: CacheKey,
        *,
        key: str | None = None,
        ttl_seconds: int | None = None,
        unless: Callable[..., bool] | None = None,
        use_lock: bool = True,
        lease_seconds: float = CacheLockDefaults.LEASE_SECONDS,
        wait_seconds: float = CacheLockDefaults.WAIT_SECONDS,
        critical_section_timeout_seconds: float = CacheLockDefaults.CRITICAL_SECTION_TIMEOUT_SECONDS,
    ):
        """构造装饰器；TTL、锁时序和键模板都在装饰阶段完成校验。

        unless 按 unless(返回值, *args, **kwargs) 调用，args/kwargs 是被装饰函数
        本次收到的原始入参，因此实例方法的第一个位置参数是 self；
        返回 True 表示本次结果不写缓存，只原样返回。
        """
        if not isinstance(cache_key, CacheKey):
            raise CacheException(
                CacheErrorCodes.INVALID_CACHE_KEY, msg="缓存装饰器必须传入 CacheKey"
            )
        cls._validate_ttl(ttl_seconds)
        if unless is not None and not callable(unless):
            raise CacheException(CacheErrorCodes.CONFIG_ERROR, msg="unless 必须是可调用对象")
        if use_lock:
            DistributedLock.validate_timing(
                lease_seconds, wait_seconds, critical_section_timeout_seconds
            )

        def decorate(func: Callable[..., Any]):
            signature = KeyBuilder.validate_template(func, key)
            adapter = cls._build_return_adapter(func)

            @wraps(func)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                identifier = KeyBuilder.build_identifier(key, func, signature, args, kwargs)
                handler = ApplicationContext.lookup(CacheHandler)
                coordinator = ApplicationContext.lookup(CacheLoadThroughCoordinator)
                return await coordinator.get_or_load(
                    full_key=handler.build_full_key(cache_key, identifier),
                    read=lambda: cls._read_validated(handler, cache_key, identifier, adapter),
                    delete_corrupted=lambda: handler.delete(cache_key, identifier),
                    load_and_publish=lambda: cls._load_and_publish(
                        handler,
                        coordinator,
                        cache_key,
                        identifier,
                        ttl_seconds,
                        unless,
                        func,
                        args,
                        kwargs,
                    ),
                    capture_generation=lambda: handler.capture_generation(cache_key),
                    direct_load=lambda: func(*args, **kwargs),
                    client_name=cache_key.client_name,
                    use_lock=use_lock,
                    lease_seconds=lease_seconds,
                    wait_seconds=wait_seconds,
                    critical_section_timeout_seconds=critical_section_timeout_seconds,
                )

            return wrapper

        return decorate

    @classmethod
    async def _read_validated(
        cls, handler: CacheHandler, cache_key: CacheKey, identifier: str, adapter: TypeAdapter
    ) -> CacheReadResult[Any]:
        """读缓存并按声明的返回类型还原。"""
        result = await handler.get(cache_key, identifier)
        if not result.hit:
            return CacheReadResult[Any](hit=False)
        return CacheReadResult[Any](
            hit=True, value=cls._validate_cached_value(result.value, adapter)
        )

    @classmethod
    async def _load_and_publish(
        cls,
        handler: CacheHandler,
        coordinator: CacheLoadThroughCoordinator,
        cache_key: CacheKey,
        identifier: str,
        ttl_seconds: int | None,
        unless: Callable[..., bool] | None,
        func: Callable[..., Any],
        args: tuple,
        kwargs: dict,
    ) -> Any:
        """先记录 generation 再回源，unless 或空值策略跳过时不标过期，代次变化时通知等待者。"""
        snapshot = await handler.capture_generation(cache_key)
        value = await func(*args, **kwargs)
        if unless is not None and unless(value, *args, **kwargs):
            return value
        published = await handler.publish_loaded_value(
            cache_key, identifier, value, snapshot, ttl_seconds
        )
        if published is False and (value is not None or handler.null_value_enabled):
            coordinator.mark_stale_publication()
        return value

    @staticmethod
    def _validate_cached_value(value: Any, adapter: TypeAdapter) -> Any:
        """把 JSON 形态的缓存值按声明类型还原；不匹配视为缓存内容损坏。"""
        try:
            payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            return adapter.validate_json(payload)
        except (ValidationError, TypeError, ValueError) as error:
            raise CacheException(
                CacheErrorCodes.DESERIALIZATION_FAILED,
                msg="缓存值不符合被装饰函数声明的返回类型",
                cause=error,
            ) from error

    @staticmethod
    def _build_return_adapter(func: Callable[..., Any]) -> TypeAdapter:
        """在装饰阶段冻结返回值边界，避免上线后才发现类型无法解析。"""
        try:
            return TypeAdapter(get_type_hints(func, include_extras=True)["return"])
        except (KeyError, NameError, TypeError, ValueError) as error:
            raise CacheException(
                CacheErrorCodes.CONFIG_ERROR,
                msg=f"缓存函数必须声明可解析的返回类型：{func.__qualname__}",
                cause=error,
            ) from error

    @staticmethod
    def _validate_ttl(ttl_seconds: int | None) -> None:
        """TTL 只接受正整数秒或 None。"""
        if ttl_seconds is not None and (type(ttl_seconds) is not int or ttl_seconds <= 0):
            raise CacheException(CacheErrorCodes.CONFIG_ERROR, msg="缓存 TTL 必须是正整数秒或 None")


cache = Cacheable.cache
