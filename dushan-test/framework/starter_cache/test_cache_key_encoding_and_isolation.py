import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import MetaData, String, update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import mapped_column

from fixtures.config_factory import ConfigFactory
from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_cache.core.cache_generation_coordinator import CacheGenerationCoordinator
from framework.starter_cache.core.cache_handler import CacheHandler
from framework.starter_cache.core.cache_key_registry import CacheKeyRegistry
from framework.starter_cache.core.cache_key_resolver import CacheKeyResolver
from framework.starter_cache.core.cache_load_through_coordinator import CacheLoadThroughCoordinator
from framework.starter_cache.core.cache_manager import CacheManager
from framework.starter_cache.decorators.cacheable import cache
from framework.starter_cache.decorators.key_builder import KeyBuilder
from framework.starter_cache.definitions.constants.cache_error_codes import CacheErrorCodes
from framework.starter_cache.definitions.enums.cache_generation_state_enum import (
    CacheGenerationStateEnum,
)
from framework.starter_cache.exception.cache_exception import CacheException
from framework.starter_cache.model.cache_generation_state import CacheGenerationState
from framework.starter_cache.model.cache_key import CacheKey
from framework.starter_cache.model.cache_key_container import CacheKeyContainer
from framework.starter_cache.model.cache_read_result import CacheReadResult
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_permission_service import DataPermissionService
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.model.base_do import BaseDO
from framework.starter_database.repository.base_mapper import BaseMapper
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession
from server.bootstrap.bootstrap_step_spec import BootstrapStepSpec
from server.bootstrap.steps.cache_step import CacheStep
from server.bootstrap.steps.config_step import ConfigStep
from server.bootstrap.steps.database_step import DatabaseStep
from server.bootstrap.steps.definitions_step import DefinitionsStep
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "reserved_key",
    ["lock", "lock:custom", "lock:cache_lock:x", "cache_generation", "cache_generation:prefix"],
)
def test_cache_key_rejects_reserved_internal_root_segments(reserved_key):
    """内部锁与代次元数据根段及其子段禁止被业务键声明占用。"""
    with pytest.raises(ValidationError):
        CacheKey(key=reserved_key, remark="非法占用内部前缀", client_name="default")


@pytest.mark.parametrize(
    "allowed_key",
    ["locker", "lock_state", "system:lock", "system:login_lock", "cache_generation_stats"],
)
def test_cache_key_allows_non_conflicting_similar_names(allowed_key):
    """与内部根段仅名字相近或处于次级段的前缀仍合法。"""
    key = CacheKey(key=allowed_key, remark="合法相近前缀", client_name="default")
    assert key.key == allowed_key


@pytest.mark.parametrize(
    "reserved_key", ["lock", "lock:item", "cache_generation", "cache_generation:x"]
)
def test_registry_rejects_reserved_root_even_if_model_validation_bypassed(reserved_key):
    """绕过模型校验构造的保留根段键在注册表登记阶段同样被拒绝。"""
    bypassed = CacheKey.model_construct(
        key=reserved_key,
        remark="绕过模型校验",
        client_name="default",
        default_ttl_seconds=None,
        colocation_group=None,
    )

    class BypassContainer(CacheKeyContainer):
        BAD = bypassed

    values = ConfigFactory.values()["config"]["models"]["cache"]
    settings = CacheSettings.model_validate(values)
    with pytest.raises(CacheException) as caught:
        CacheKeyRegistry().register((BypassContainer,), settings)
    assert caught.value.error_code is CacheErrorCodes.INVALID_CACHE_KEY


def test_key_builder_preserves_scalar_types_and_template_boundaries():
    """键标识必须保留标量类型与模板段边界，消除常见碰撞。"""

    def single(self, value) -> None: ...

    def pair(self, a, b) -> None: ...

    def with_extra(self, role_id: int, ignored: str) -> None: ...

    def by_id(self, id: int) -> None: ...

    single_sig = KeyBuilder.get_signature(single)
    pair_sig = KeyBuilder.get_signature(pair)

    id_int = KeyBuilder.build_identifier("v:{{value}}", single, single_sig, (None, 1), {})
    id_str = KeyBuilder.build_identifier("v:{{value}}", single, single_sig, (None, "1"), {})
    id_bool = KeyBuilder.build_identifier("v:{{value}}", single, single_sig, (None, True), {})
    id_none = KeyBuilder.build_identifier("v:{{value}}", single, single_sig, (None, None), {})
    id_none_str = KeyBuilder.build_identifier("v:{{value}}", single, single_sig, (None, "none"), {})
    assert len({id_int, id_str, id_bool, id_none, id_none_str}) == 5

    # 多参数模板分隔符不能串位
    left = KeyBuilder.build_identifier("a:{{a}}:b:{{b}}", pair, pair_sig, (None, "1:b:2", "3"), {})
    right = KeyBuilder.build_identifier("a:{{a}}:b:{{b}}", pair, pair_sig, (None, "1", "2:b:3"), {})
    assert left != right

    # 不同模板字面量边界不能因参数含分隔符而撞键
    tpl_a = KeyBuilder.build_identifier("a:{{value}}", single, single_sig, (None, "b:1"), {})
    tpl_b = KeyBuilder.build_identifier("a:b:{{value}}", single, single_sig, (None, "1"), {})
    assert tpl_a != tpl_b

    # 参数里出现占位符字面量不能被二次替换
    no_double = KeyBuilder.build_identifier(
        "a:{{a}}:b:{{b}}", pair, pair_sig, (None, "{{b}}", 2), {}
    )
    same_value = KeyBuilder.build_identifier("a:{{a}}:b:{{b}}", pair, pair_sig, (None, 2, 2), {})
    assert no_double != same_value

    # 默认无模板键同样区分类型、参数边界与函数身份
    def other_pair(self, a, b) -> None: ...

    d1 = KeyBuilder.build_identifier(None, pair, pair_sig, (None, "1:b=2", "3"), {})
    d2 = KeyBuilder.build_identifier(None, pair, pair_sig, (None, "1", "2:b=3"), {})
    d3 = KeyBuilder.build_identifier(None, pair, pair_sig, (None, 1, 2), {})
    d4 = KeyBuilder.build_identifier(None, pair, pair_sig, (None, "1", 2), {})
    d5 = KeyBuilder.build_identifier(
        None, other_pair, KeyBuilder.get_signature(other_pair), (None, 1, 2), {}
    )
    assert len({d1, d2, d3, d4, d5}) == 5

    # 模板仅纳入显式引用的参数，读写与失效可用不同参数名指向同一标识
    extra_sig = KeyBuilder.get_signature(with_extra)
    by_id_sig = KeyBuilder.get_signature(by_id)
    k_read_1 = KeyBuilder.build_identifier(
        "id:{{role_id}}", with_extra, extra_sig, (None, 42, "first"), {}
    )
    k_read_2 = KeyBuilder.build_identifier(
        "id:{{role_id}}", with_extra, extra_sig, (None, 42, "second"), {}
    )
    k_evict = KeyBuilder.build_identifier("id:{{id}}", by_id, by_id_sig, (None, 42), {})
    assert k_read_1 == k_read_2 == k_evict

    # 特殊字符（空白、通配符、空串）生成的标识仍满足物理键解析约束
    sample_key = CacheKey(key="demo:items", remark="示例键", client_name="default")
    for raw in ("", " ", "a b*?[x]\\y", "none", [1, 2], (1, 2)):
        identifier = KeyBuilder.build_identifier("k:{{value}}", single, single_sig, (None, raw), {})
        full = CacheKeyResolver.build_full_key(sample_key, identifier)
        assert full.startswith("demo:items:")
    assert KeyBuilder.serialize_value(1) != KeyBuilder.serialize_value("1")
    assert KeyBuilder.serialize_value(None) != KeyBuilder.serialize_value("none")
    assert KeyBuilder.serialize_value(True) != KeyBuilder.serialize_value(1)


@pytest.mark.parametrize("bad_float", [float("nan"), float("inf"), float("-inf")])
def test_key_builder_rejects_non_finite_floats(bad_float):
    """NaN 与无穷浮点数不能进入缓存键标识。"""

    def single(self, value) -> None: ...

    sig = KeyBuilder.get_signature(single)
    with pytest.raises(CacheException) as caught:
        KeyBuilder.build_identifier("f:{{value}}", single, sig, (None, bad_float), {})
    assert caught.value.error_code is CacheErrorCodes.INVALID_CACHE_KEY


def _make_snapshot(
    version: int, state: CacheGenerationStateEnum = CacheGenerationStateEnum.FINALIZED
):
    return (
        CacheGenerationState(
            generation_key="cache_generation:prefix:demo:item",
            epoch="epoch001",
            version=version,
            state=state,
        ),
    )


async def test_load_through_isolates_flights_across_generations_and_retries_stale_waiter():
    """失效推进代次后，新请求不得加入旧回源任务，同代等待者不得复用被拒发布的旧值。"""
    coordinator = CacheLoadThroughCoordinator()
    current_version = 1
    current_state = CacheGenerationStateEnum.FINALIZED
    store: dict[str, str] = {}
    owner_entered = asyncio.Event()
    release_owner = asyncio.Event()
    loads: list[tuple[int, str]] = []

    async def capture_gen():
        return _make_snapshot(current_version, current_state)

    async def read():
        if "k" in store:
            return CacheReadResult(hit=True, value=store["k"])
        return CacheReadResult(hit=False)

    async def delete_corrupted():
        store.pop("k", None)

    async def load_and_publish():
        snap = await capture_gen()
        if snap[0].version == 1:
            loads.append((1, "old"))
            owner_entered.set()
            await asyncio.wait_for(release_owner.wait(), timeout=5.0)
            if current_version != 1 or current_state is not CacheGenerationStateEnum.FINALIZED:
                coordinator.mark_stale_publication()
            else:
                store["k"] = "old"
            return "old"
        loads.append((snap[0].version, "new"))
        store["k"] = "new"
        return "new"

    async def call():
        return await coordinator.get_or_load(
            full_key="demo:item:k",
            read=read,
            delete_corrupted=delete_corrupted,
            load_and_publish=load_and_publish,
            capture_generation=capture_gen,
            direct_load=load_and_publish,
            client_name="default",
            use_lock=False,
        )

    owner = asyncio.create_task(call())
    waiter_before_invalidation: asyncio.Task[str] | None = None
    after_invalidation: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(owner_entered.wait(), timeout=2.0)
        waiter_before_invalidation = asyncio.create_task(call())
        await asyncio.sleep(0)

        # 模拟失效推进到新代次，旧回源仍在阻塞中。
        current_version = 2
        after_invalidation = asyncio.create_task(call())
        assert await asyncio.wait_for(after_invalidation, timeout=2.0) == "new"

        release_owner.set()
        assert await asyncio.wait_for(owner, timeout=2.0) == "old"
        assert await asyncio.wait_for(waiter_before_invalidation, timeout=2.0) == "new"
        assert store["k"] == "new"
        assert loads == [(1, "old"), (2, "new")]
    finally:
        release_owner.set()
        pending = [
            t
            for t in (owner, waiter_before_invalidation, after_invalidation)
            if t is not None and not t.done()
        ]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)


async def test_load_through_does_not_retry_waiter_on_legitimate_unless_or_null_skip(monkeypatch):
    """unless 或关闭空值缓存导致未发布时，同代等待者不得误判为代次过期而重查数据源。"""
    coordinator = CacheLoadThroughCoordinator()
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []
    cache_key = CacheKey(key="demo:skip", remark="跳过发布测试", client_name="default")
    snapshot = _make_snapshot(1)

    handler = SimpleNamespace(
        null_value_enabled=False,
        build_full_key=CacheKeyResolver.build_full_key,
        get=AsyncMock(return_value=CacheReadResult(hit=False)),
        delete=AsyncMock(return_value=0),
        capture_generation=AsyncMock(return_value=snapshot),
        publish_loaded_value=AsyncMock(return_value=False),
    )
    components = {
        CacheHandler: handler,
        CacheLoadThroughCoordinator: coordinator,
    }
    monkeypatch.setattr(
        ApplicationContext, "lookup", classmethod(lambda cls, kind: components[kind])
    )

    @cache(cache_key, key="id:{{item_id}}", use_lock=False)
    async def load_nullable(item_id: int) -> str | None:
        calls.append(("null", item_id))
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=5.0)
        return None

    first = asyncio.create_task(load_nullable(1))
    second: asyncio.Task[str | None] | None = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        second = asyncio.create_task(load_nullable(1))
        await asyncio.sleep(0)
        release.set()
        assert await asyncio.wait_for(asyncio.gather(first, second), timeout=2.0) == [None, None]
        assert calls == [("null", 1)]
    finally:
        release.set()
        pending = [t for t in (first, second) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)

    entered.clear()
    release.clear()

    @cache(
        cache_key,
        key="u:{{item_id}}",
        unless=lambda result, *_: result == "skip",
        use_lock=False,
    )
    async def load_unless(item_id: int) -> str:
        calls.append(("unless", item_id))
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=5.0)
        return "skip"

    third = asyncio.create_task(load_unless(2))
    fourth: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        fourth = asyncio.create_task(load_unless(2))
        await asyncio.sleep(0)
        release.set()
        assert await asyncio.wait_for(asyncio.gather(third, fourth), timeout=2.0) == [
            "skip",
            "skip",
        ]
        assert calls == [("null", 1), ("unless", 2)]
    finally:
        release.set()
        pending = [t for t in (third, fourth) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)


@pytest.mark.parametrize(
    ("first_value", "second_value", "null_value_enabled"),
    [
        ("stale-value", "fresh-value", False),
        (None, "created-after-invalidation", True),
    ],
)
async def test_cache_decorator_marks_stale_publication_and_retries_waiter_under_new_generation(
    monkeypatch, first_value, second_value, null_value_enabled
):
    """@cache 在可发布结果（非空或启用空值缓存的 None）因代次变更发布失败时，必须让同代等待者重试新代。"""
    coordinator = CacheLoadThroughCoordinator()
    current_version = 1
    store: dict[str, str | None] = {}
    owner_entered = asyncio.Event()
    release_owner = asyncio.Event()
    loads: list[tuple[int, str | None]] = []
    cache_key = CacheKey(key="demo:stale_deco", remark="装饰器陈旧发布测试", client_name="default")

    async def fake_get(ck, identifier):
        if identifier in store:
            return CacheReadResult(hit=True, value=store[identifier])
        return CacheReadResult(hit=False)

    async def fake_capture(ck):
        return _make_snapshot(current_version)

    async def fake_publish(ck, identifier, value, snapshot, ttl):
        if snapshot[0].version != current_version:
            return False
        store[identifier] = value
        return True

    handler = SimpleNamespace(
        null_value_enabled=null_value_enabled,
        build_full_key=CacheKeyResolver.build_full_key,
        get=fake_get,
        delete=AsyncMock(return_value=0),
        capture_generation=fake_capture,
        publish_loaded_value=fake_publish,
    )
    components = {CacheHandler: handler, CacheLoadThroughCoordinator: coordinator}
    monkeypatch.setattr(
        ApplicationContext, "lookup", classmethod(lambda cls, kind: components[kind])
    )

    @cache(cache_key, key="id:{{item_id}}", ttl_seconds=60, use_lock=False)
    async def load_item(item_id: int) -> str | None:
        if not loads:
            loads.append((current_version, first_value))
            owner_entered.set()
            await asyncio.wait_for(release_owner.wait(), timeout=5.0)
            return first_value
        loads.append((current_version, second_value))
        return second_value

    owner = asyncio.create_task(load_item(1))
    waiter: asyncio.Task[str | None] | None = None
    try:
        await asyncio.wait_for(owner_entered.wait(), timeout=2.0)
        waiter = asyncio.create_task(load_item(1))
        await asyncio.sleep(0)
        # 模拟失效推进代次，旧回源随后因快照过期被拒发布。
        current_version = 2
        release_owner.set()
        assert await asyncio.wait_for(owner, timeout=2.0) == first_value
        assert await asyncio.wait_for(waiter, timeout=2.0) == second_value
        assert loads == [(1, first_value), (2, second_value)]
    finally:
        release_owner.set()
        pending = [t for t in (owner, waiter) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)


async def test_cache_handler_marks_stale_publication_and_retries_waiter():
    """CacheHandler.get_or_load 在代次过期导致发布返回 False 时，同样触发同代等待者按新代重试。"""
    coordinator = CacheLoadThroughCoordinator()
    handler = CacheHandler()
    handler._settings = SimpleNamespace(
        null_value_enabled=True, null_value_ttl_seconds=30, max_ttl_seconds=3600
    )
    handler._load_through = coordinator

    current_version = 1
    store: dict[str, str] = {}
    owner_entered = asyncio.Event()
    release_owner = asyncio.Event()
    loads: list[str] = []
    cache_key = CacheKey(
        key="demo:stale_handler", remark="处理器陈旧发布测试", client_name="default"
    )

    async def fake_get(ck, identifier):
        if identifier in store:
            return CacheReadResult(hit=True, value=store[identifier])
        return CacheReadResult(hit=False)

    async def fake_capture(ck):
        return _make_snapshot(current_version)

    async def fake_publish(ck, identifier, value, snapshot, ttl=None):
        if snapshot[0].version != current_version:
            return False
        store[identifier] = value
        return True

    handler.get = fake_get
    handler.delete = AsyncMock(return_value=0)
    handler.capture_generation = fake_capture
    handler.publish_loaded_value = fake_publish

    async def load():
        if not loads:
            loads.append("old")
            owner_entered.set()
            await asyncio.wait_for(release_owner.wait(), timeout=5.0)
            return "old"
        loads.append("fresh")
        return "fresh"

    owner = asyncio.create_task(handler.get_or_load(cache_key, "k1", load, 60, use_lock=False))
    waiter: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(owner_entered.wait(), timeout=2.0)
        waiter = asyncio.create_task(handler.get_or_load(cache_key, "k1", load, 60, use_lock=False))
        await asyncio.sleep(0)
        current_version = 2
        release_owner.set()
        assert await asyncio.wait_for(owner, timeout=2.0) == "old"
        assert await asyncio.wait_for(waiter, timeout=2.0) == "fresh"
        assert loads == ["old", "fresh"]
    finally:
        release_owner.set()
        pending = [t for t in (owner, waiter) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)


async def test_load_through_preserves_explicit_owner_cancellation_and_waiter_isolation():
    """发起方取消仍传播给共享任务与等待者，等待者取消不影响发起方。"""
    coordinator = CacheLoadThroughCoordinator()
    snapshot = _make_snapshot(1)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def capture_gen():
        return snapshot

    async def read():
        return CacheReadResult(hit=False)

    async def noop():
        return 0

    async def slow_load():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=5.0)
        return "ok"

    async def invoke():
        return await coordinator.get_or_load(
            full_key="demo:item:cancel",
            read=read,
            delete_corrupted=noop,
            load_and_publish=slow_load,
            capture_generation=capture_gen,
            direct_load=slow_load,
            client_name="default",
            use_lock=False,
        )

    owner = asyncio.create_task(invoke())
    waiter: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        waiter = asyncio.create_task(invoke())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(waiter, timeout=2.0)
        release.set()
        assert await asyncio.wait_for(owner, timeout=2.0) == "ok"
    finally:
        release.set()
        pending = [t for t in (owner, waiter) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)

    entered.clear()
    release.clear()
    owner2 = asyncio.create_task(invoke())
    waiter2: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        waiter2 = asyncio.create_task(invoke())
        await asyncio.sleep(0)
        owner2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(owner2, timeout=2.0)
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(waiter2, timeout=2.0)
    finally:
        release.set()
        pending = [t for t in (owner2, waiter2) if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=2.0)


async def test_cache_load_inside_transaction_runs_in_owner_task_without_publishing(
    tmp_path, monkeypatch
):
    """事务内冷热缓存查询均在当前事务任务直查，不换任务撞所有权，也不发布未提交数据。"""
    suffix = uuid4().hex[:12]
    Item = type(
        f"TxCacheItem_{suffix}",
        (BaseDO,),
        {
            "__tablename__": f"tx_cache_item_{suffix}",
            "metadata": MetaData(),
            "value": mapped_column(String(64), nullable=False),
        },
    )
    values = ConfigFactory.values()["config"]["models"]["database"]
    url = f"sqlite+aiosqlite:///{(tmp_path / 'tx_cache.sqlite').as_posix()}"
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    mapper = BaseMapper(Item)
    mapper.session_provider = database
    async with schema.begin() as conn:
        await conn.run_sync(Item.__table__.create)

    cache_key = CacheKey(key="demo:tx", remark="事务回源测试", client_name="default")
    store: dict[str, str] = {}
    publish_calls: list[str] = []
    snapshot = _make_snapshot(1)

    coordinator = CacheLoadThroughCoordinator()
    coordinator.bind_transaction_check(database.in_transaction)

    async def fake_get(ck, identifier):
        if identifier in store:
            return CacheReadResult(hit=True, value=store[identifier])
        return CacheReadResult(hit=False)

    async def fake_publish(ck, identifier, value, snap, ttl):
        publish_calls.append(f"{identifier}={value}")
        store[identifier] = value
        return True

    handler = SimpleNamespace(
        null_value_enabled=True,
        build_full_key=CacheKeyResolver.build_full_key,
        get=fake_get,
        delete=AsyncMock(return_value=0),
        capture_generation=AsyncMock(return_value=snapshot),
        publish_loaded_value=fake_publish,
    )
    components = {CacheHandler: handler, CacheLoadThroughCoordinator: coordinator}
    monkeypatch.setattr(
        ApplicationContext, "lookup", classmethod(lambda cls, kind: components[kind])
    )

    @cache(cache_key, key="id:{{row_id}}", ttl_seconds=60, use_lock=False)
    async def read_item(row_id: int) -> str | None:
        obj = await mapper.select_by_id(row_id)
        return None if obj is None else obj.value

    try:
        async with database.lifespan():
            created = await mapper.insert(Item(value="committed"))

            # 冷缓存在事务内读取未提交写入，然后回滚：不得报错，不得污染缓存。
            with pytest.raises(RuntimeError, match="abort"):
                async with database.transaction() as session:
                    await session.execute(
                        update(Item).where(Item.id == created.id).values(value="uncommitted-cold")
                    )
                    assert await read_item(created.id) == "uncommitted-cold"
                    raise RuntimeError("abort")
            assert store == {}
            assert publish_calls == []

            # 事务外正常填充暖缓存。
            assert await read_item(created.id) == "committed"
            assert len(publish_calls) == 1

            # 暖缓存在事务内同样读取当前事务未提交视图，回滚后缓存保持原值。
            with pytest.raises(RuntimeError, match="abort-warm"):
                async with database.transaction() as session:
                    await session.execute(
                        update(Item).where(Item.id == created.id).values(value="uncommitted-warm")
                    )
                    assert await read_item(created.id) == "uncommitted-warm"
                    raise RuntimeError("abort-warm")
            assert await read_item(created.id) == "committed"
            assert len(publish_calls) == 1

            # 子任务仍受会话所有权保护，in_transaction 对非所有者任务返回 False。
            async with database.transaction():
                assert database.in_transaction() is True

                async def foreign_task():
                    assert database.in_transaction() is False
                    return await mapper.select_by_id(created.id)

                with pytest.raises(DatabaseException) as caught:
                    await asyncio.wait_for(asyncio.create_task(foreign_task()), timeout=5.0)
                assert caught.value.error_code is DatabaseErrorCodes.CONTEXT_MISMATCH
    finally:
        await schema.dispose()


async def test_cache_step_binds_and_unbinds_database_transaction_check(
    config_dir, tmp_path, monkeypatch
):
    """宿主同时启用缓存和数据库时，CacheStep 自动绑定并在关闭时解绑事务探测。"""
    monkeypatch.setattr(CacheManager, "open", AsyncMock())
    monkeypatch.setattr(CacheManager, "close", AsyncMock())
    db_values = ConfigFactory.values()["config"]["models"]["database"]
    db_values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    db_values["sources"] = [
        {
            "name": "primary",
            "url": f"sqlite+aiosqlite:///{(tmp_path / 'step.sqlite').as_posix()}",
            "role": "primary",
            "weight": 100,
            "pool": None,
            "tls": None,
        }
    ]
    app = StarterServer.create_app(
        base_dir=config_dir(
            {
                "banner": {"enabled": False},
                "config": {"models": {"cache": {"enabled": True}, "database": db_values}},
            }
        ),
        environ={},
        steps=(
            BootstrapStepSpec("配置绑定", ConfigStep.run),
            BootstrapStepSpec("模块定义与国际化", DefinitionsStep.run),
            BootstrapStepSpec("缓存资源", CacheStep.run),
            BootstrapStepSpec("数据库资源", DatabaseStep.run),
        ),
    )
    coordinator = None
    async with app.router.lifespan_context(app):
        application = app.state.bootstrap.definitions.application_context
        with application.execution():
            coordinator = application.container.get(CacheLoadThroughCoordinator)
            database = application.container.get(SessionProvider)
            assert coordinator._in_transaction is not None
            assert coordinator._in_transaction() is False
            async with database.transaction():
                assert coordinator._in_transaction() is True
            assert coordinator._in_transaction() is False
    assert coordinator is not None and coordinator._in_transaction is None


def test_data_permission_generation_key_follows_prefix_contract_and_isolates_identities():
    """单部署独占 Redis 库契约下，数据权限 generation 键按前缀稳定生成，不同身份数据键隔离。"""
    settings_a = DataPermissionSettings(
        enabled=True,
        snapshot_seconds=30,
        provider_timeout_seconds=5,
        in_clause_chunk_size=100,
        cache_enabled=True,
        cache_client="default",
        cache_ttl_seconds=60,
        rule_version="v1",
    )
    key = settings_a.cache_key()
    gen_key = CacheGenerationCoordinator.build_generation_key(key)
    assert gen_key == "cache_generation:prefix:data_permission:scope"

    service = DataPermissionService.__new__(DataPermissionService)
    service.settings = settings_a
    now = datetime.now(UTC)
    session_a = LoginSession(
        session_id="sess-a",
        application_id="app-alpha",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        account_id="1",
        dept_id="10",
        token_digest="a" * 64,
        family_id="fam-a",
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="r1",
        scopes=frozenset(),
        expires_at=now + timedelta(minutes=10),
    )
    session_b = session_a.model_copy(update={"application_id": "app-beta"})
    assert service._identifier(session_a) != service._identifier(session_b)
