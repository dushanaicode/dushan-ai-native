import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from framework.starter_cache.core.cache_generation_coordinator import CacheGenerationCoordinator
from framework.starter_cache.core.cache_generation_publisher import CacheGenerationPublisher
from framework.starter_cache.definitions.constants.cache_constants import CacheConstants
from framework.starter_cache.definitions.constants.cache_error_codes import CacheErrorCodes
from framework.starter_cache.definitions.constants.cache_lock_defaults import CacheLockDefaults
from framework.starter_cache.exception.cache_exception import CacheException
from framework.starter_cache.lock.distributed_lock import DistributedLock
from framework.starter_cache.model.cache_generation_state import CacheGenerationState
from framework.starter_cache.model.cache_read_result import CacheReadResult
from framework.starter_di.decorators.components import framework
from framework.starter_di.decorators.inject import Inject

# 只有内容无法解析才删键重载，其余缓存故障必须原样上抛。
_CORRUPTED_CODES = (
    CacheErrorCodes.SERIALIZATION_FAILED,
    CacheErrorCodes.DESERIALIZATION_FAILED,
)
_MAX_STALE_FLIGHT_RETRIES = 2


@dataclass(slots=True)
class _InFlightLoad:
    """记录同代共享回源任务是否因失效导致发布被拒。"""

    stale: bool = False


@framework
class CacheLoadThroughCoordinator:
    """把同一键同一代次的并发回源收敛成一次，跨进程再用 Redis 锁收敛成一次。

    两层收敛解决不同的问题：进程内的 in-flight 表按客户端、物理键和 generation
    快照指纹分组，避免同代重复查库，同时阻止失效后到达的新请求加入旧代回源；
    分布式锁避免多副本同时把同一个热点键打到数据库上。锁竞争失败时先重读一次缓存，
    因为持锁者往往已经把值写好了；仍然没有才把竞争异常抛给调用方，
    由调用方决定退避还是降级，这里不会静默重试。

    当当前任务持有活动数据库事务时，回源直接在原任务调用直查函数，不切换任务，
    也不向缓存发布未提交数据。in-flight 表是实例状态，不同应用互不影响。
    """

    _distributed_lock: DistributedLock = Inject()

    def __init__(self) -> None:
        self._registry_lock = asyncio.Lock()
        self._in_flight: dict[str, tuple[_InFlightLoad, asyncio.Task[Any]]] = {}
        self._active_flight: ContextVar[_InFlightLoad | None] = ContextVar(
            f"cache_active_flight_{id(self)}", default=None
        )
        self._in_transaction: Callable[[], bool] | None = None

    def bind_transaction_check(self, predicate: Callable[[], bool] | None) -> None:
        """由宿主绑定当前任务是否处于活动数据库事务的探测函数。"""
        self._in_transaction = predicate

    def mark_stale_publication(self) -> None:
        """标记当前共享回源因代次变更被拒发布，通知等待者重新按新代获取。"""
        flight = self._active_flight.get()
        if flight is not None:
            flight.stale = True

    async def get_or_load(
        self,
        *,
        full_key: str,
        read: Callable[[], Awaitable[CacheReadResult[Any]]],
        delete_corrupted: Callable[[], Awaitable[Any]],
        load_and_publish: Callable[[], Awaitable[Any]],
        capture_generation: Callable[[], Awaitable[tuple[CacheGenerationState, ...]]],
        direct_load: Callable[[], Awaitable[Any]],
        client_name: str,
        use_lock: bool = True,
        lease_seconds: float = CacheLockDefaults.LEASE_SECONDS,
        wait_seconds: float = CacheLockDefaults.WAIT_SECONDS,
        critical_section_timeout_seconds: float = CacheLockDefaults.CRITICAL_SECTION_TIMEOUT_SECONDS,
    ) -> Any:
        """命中直接返回；未命中按当前代次收敛回源；活动事务内直接在原任务读取且不写缓存。"""
        if use_lock:
            lease_seconds, wait_seconds, critical_section_timeout_seconds = (
                DistributedLock.validate_timing(
                    lease_seconds, wait_seconds, critical_section_timeout_seconds
                )
            )
        if self._in_transaction is not None and self._in_transaction():
            return await direct_load()

        for _ in range(_MAX_STALE_FLIGHT_RETRIES):
            cached = await self._read_if_valid(read)
            if cached.hit:
                return cached.value
            snapshot = await capture_generation()
            if not CacheGenerationCoordinator.snapshot_allows_publication(snapshot):
                return await self._read_or_load(
                    full_key,
                    read,
                    delete_corrupted,
                    load_and_publish,
                    client_name,
                    use_lock,
                    lease_seconds,
                    wait_seconds,
                    critical_section_timeout_seconds,
                )
            token = CacheGenerationPublisher.build_snapshot_token(snapshot)
            flight_key = f"{client_name}\x00{full_key}\x00{token}"
            value, retry = await self._run_single_flight(
                flight_key,
                lambda: self._read_or_load(
                    full_key,
                    read,
                    delete_corrupted,
                    load_and_publish,
                    client_name,
                    use_lock,
                    lease_seconds,
                    wait_seconds,
                    critical_section_timeout_seconds,
                ),
            )
            if not retry:
                return value
        return await self._read_or_load(
            full_key,
            read,
            delete_corrupted,
            load_and_publish,
            client_name,
            use_lock,
            lease_seconds,
            wait_seconds,
            critical_section_timeout_seconds,
        )

    @staticmethod
    async def _read_if_valid(
        read: Callable[[], Awaitable[CacheReadResult[Any]]],
    ) -> CacheReadResult[Any]:
        """快路径读缓存；仅将损坏内容视作未命中交给回源路径清理，其他异常原样上抛。"""
        try:
            return await read()
        except CacheException as error:
            if error.error_code not in _CORRUPTED_CODES:
                raise
            return CacheReadResult[Any](hit=False)

    async def _run_owned(
        self, flight: _InFlightLoad, operation: Callable[[], Awaitable[Any]]
    ) -> Any:
        token = self._active_flight.set(flight)
        try:
            return await operation()
        finally:
            self._active_flight.reset(token)

    async def _run_single_flight(
        self, flight_key: str, operation: Callable[[], Awaitable[Any]]
    ) -> tuple[Any, bool]:
        """同键同代只有第一个调用者真正执行，其余等待同一任务的结果。

        shield 只隔离搭车者自己的取消，不隔离反方向：发起者被取消时共享任务随之取消，
        当时在等的搭车者都会收到 CancelledError。让共享任务在无人等待后继续跑完，
        会留下没有归属的后台任务，而后台任务必须由 ApplicationContext.tasks 登记排空，
        因此这里保留取消传播，由调用方自行重试。若共享任务因失效被拒发布，
        发起方返回其自身结果，等待者则按新代重新获取。
        """
        flight, task, is_owner = await self._get_or_create_flight(flight_key, operation)
        try:
            if is_owner:
                return await task, False
            # 搭车者自己的取消不会连带取消共享任务；发起者取消仍会，见方法说明。
            value = await asyncio.shield(task)
            if flight.stale:
                return None, True
            return value, False
        finally:
            if is_owner:
                await self._remove_flight(flight_key, flight)

    async def _get_or_create_flight(
        self, flight_key: str, operation: Callable[[], Awaitable[Any]]
    ) -> tuple[_InFlightLoad, asyncio.Task[Any], bool]:
        async with self._registry_lock:
            if flight_key in self._in_flight:
                flight, task = self._in_flight[flight_key]
                return flight, task, False
            flight = _InFlightLoad()
            task = asyncio.create_task(
                self._run_owned(flight, operation), name="cache-load-through"
            )
            self._in_flight[flight_key] = (flight, task)
            return flight, task, True

    async def _remove_flight(self, flight_key: str, flight: _InFlightLoad) -> None:
        async with self._registry_lock:
            if flight_key in self._in_flight and self._in_flight[flight_key][0] is flight:
                del self._in_flight[flight_key]

    async def _read_or_load(
        self,
        full_key: str,
        read: Callable[[], Awaitable[CacheReadResult[Any]]],
        delete_corrupted: Callable[[], Awaitable[Any]],
        load_and_publish: Callable[[], Awaitable[Any]],
        client_name: str,
        use_lock: bool,
        lease_seconds: float,
        wait_seconds: float,
        critical_section_timeout_seconds: float,
    ) -> Any:
        """先读一次缓存；未命中或内容损坏时按是否加锁走不同的回源路径。"""
        try:
            cached = await read()
        except CacheException as error:
            if error.error_code not in _CORRUPTED_CODES:
                raise
            if not use_lock:
                await delete_corrupted()
                return await load_and_publish()
        else:
            if cached.hit:
                return cached.value
            if not use_lock:
                return await load_and_publish()

        return await self._load_with_lock(
            full_key,
            read,
            delete_corrupted,
            load_and_publish,
            client_name,
            lease_seconds,
            wait_seconds,
            critical_section_timeout_seconds,
        )

    async def _load_with_lock(
        self,
        full_key: str,
        read: Callable[[], Awaitable[CacheReadResult[Any]]],
        delete_corrupted: Callable[[], Awaitable[Any]],
        load_and_publish: Callable[[], Awaitable[Any]],
        client_name: str,
        lease_seconds: float,
        wait_seconds: float,
        critical_section_timeout_seconds: float,
    ) -> Any:
        """持锁后再读一次，确认确实需要回源才去查数据源。"""
        lock_entered = False
        try:
            async with self._distributed_lock.with_lock(
                f"{CacheConstants.LOAD_THROUGH_LOCK_PREFIX}:{client_name}:{full_key}",
                lease_seconds=lease_seconds,
                wait_seconds=wait_seconds,
                critical_section_timeout_seconds=critical_section_timeout_seconds,
                client_name=client_name,
            ):
                lock_entered = True
                cached = await self._read_and_drop_corrupted(read, delete_corrupted)
                if cached.hit:
                    return cached.value
                return await load_and_publish()
        except CacheException as error:
            if error.error_code != CacheErrorCodes.LOCK_CONTENDED:
                raise
            # 已经进入临界区后再出现竞争异常属于释放阶段的问题，必须原样上抛。
            if lock_entered:
                raise
            final = await read()
            if final.hit:
                return final.value
            raise

    @staticmethod
    async def _read_and_drop_corrupted(
        read: Callable[[], Awaitable[CacheReadResult[Any]]],
        delete_corrupted: Callable[[], Awaitable[Any]],
    ) -> CacheReadResult[Any]:
        """读到无法解析的内容时删掉它并按未命中处理，避免整段前缀被毒化。"""
        try:
            return await read()
        except CacheException as error:
            if error.error_code not in _CORRUPTED_CODES:
                raise
            await delete_corrupted()
            return CacheReadResult[Any](hit=False)
