from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    owned_mysql_checkout,
    owned_mysql_engine,
    owned_postgres_schema,
    verified_lifespan,
)
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    build_isolated_database_name,
    load_multidb_targets,
    owned_mysql_database,
)
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import StatusEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import DataPaginator, PageSettings
from framework.common.security.request_identity import RequestIdentity
from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_cache.core.cache_key_registry import CacheKeyRegistry
from framework.starter_cache.core.cache_key_resolver import CacheKeyResolver
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.controller.admin.segment.member_segment_controller import (
    MemberSegmentController,
    member_segment_controller,
)
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)
from module_member.controller.admin.segment.vo.member_segment_page_req_vo import (
    MemberSegmentPageReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_user_page_req_vo import (
    MemberSegmentUserPageReqVO,
)
from module_member.dal.cache.member_cache_key_constants import MemberCacheKeyConstants
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.segment.member_segment_mapper import MemberSegmentMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl
from module_member.service.user.member_user_service import MemberUserService
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl


class _RecordingSegmentCacheSpy:
    """记录分群缓存 DAO 读写、删除与 generation 栅栏交互的测试桩（非 Redis 替代）。"""

    def __init__(self) -> None:
        self.store: dict[int, list[int]] = {}
        self.generation: int = 0
        self.events: list[tuple[str, object]] = []

    async def get_user_ids(self, segment_id: int) -> list[int] | None:
        self.events.append(("get", segment_id))
        cached = self.store.get(segment_id)
        return None if cached is None else list(cached)

    async def get_or_load_user_ids(
        self, segment_id: int, loader: Callable[[], Awaitable[list[int]]]
    ) -> list[int]:
        self.events.append(("get_or_load", segment_id))
        if segment_id in self.store:
            return list(self.store[segment_id])
        snap = self.generation
        loaded = [int(uid) for uid in await loader()]
        if self.generation == snap:
            self.store[segment_id] = list(loaded)
        return loaded

    async def capture_generation(self) -> tuple[int]:
        return (self.generation,)

    async def publish_user_ids(
        self, segment_id: int, user_ids: Sequence[int], snapshot: tuple[int]
    ) -> bool:
        if snapshot != (self.generation,):
            self.events.append(("publish_discarded", segment_id))
            return False
        self.store[segment_id] = [int(uid) for uid in user_ids]
        self.events.append(("publish", segment_id))
        return True

    async def delete_segment(self, segment_id: int) -> int:
        self.generation += 1
        self.events.append(("delete", segment_id))
        return 1 if self.store.pop(segment_id, None) is not None else 0

    async def delete_segments(self, segment_ids: Iterable[int]) -> int:
        ids = tuple(int(sid) for sid in segment_ids)
        if not ids:
            return 0
        self.generation += 1
        self.events.append(("delete_many", ids))
        removed = 0
        for sid in ids:
            if self.store.pop(sid, None) is not None:
                removed += 1
        return removed


@asynccontextmanager
async def _segment_runtime(monkeypatch):
    values = ConfigFactory.values()
    db_settings = DatabaseSettings.model_validate(
        {
            **values["config"]["models"]["database"],
            "enabled": True,
            "health_check_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 921,
            "sources": [
                {
                    "name": "primary",
                    "url": "sqlite+aiosqlite:///:memory:",
                    "role": "primary",
                    "weight": 100,
                    "pool": None,
                    "tls": None,
                }
            ],
        }
    )
    page_settings = PageSettings.model_validate(values["page"])

    database = SessionProvider(db_settings)
    await database.open()

    application = SimpleNamespace()
    execution = SimpleNamespace(application=application, active=True)

    sql_paginator = SqlPaginator(page_settings)
    data_paginator = DataPaginator(page_settings)

    user_mapper = MemberUserMapper()
    user_mapper.session_provider = database
    user_mapper.paginator = sql_paginator

    segment_mapper = MemberSegmentMapper()
    segment_mapper.session_provider = database
    segment_mapper.paginator = sql_paginator

    cache_spy = _RecordingSegmentCacheSpy()

    service = MemberSegmentServiceImpl()
    service.segment_mapper = segment_mapper
    service.member_user_mapper = user_mapper
    service.segment_cache_dao = cache_spy
    service.database = database
    service.paginator = data_paginator

    registrations = {
        SessionProvider: database,
        MemberSegmentService: service,
        MemberUserService: SimpleNamespace(get_user_list=user_mapper.select_by_ids),
    }
    application.get_bean = lambda key: registrations[key]
    application.container = SimpleNamespace(
        get=lambda key: registrations[key],
        get_optional=lambda key: registrations.get(key),
    )
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", lambda: execution)

    try:
        entry = database._registry.acquire(readonly=False)
        try:
            async with entry.engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: MemberUserDO.metadata.create_all(
                        sync_conn, tables=[MemberUserDO.__table__, MemberSegmentDO.__table__]
                    )
                )
        finally:
            entry.release()

        yield SimpleNamespace(
            application=application,
            registrations=registrations,
            database=database,
            user_mapper=user_mapper,
            segment_mapper=segment_mapper,
            cache_spy=cache_spy,
            service=service,
        )
    finally:
        await database.close()


@pytest.mark.unit
@pytest.mark.parametrize("timezone", ["Asia/Shanghai", "America/Los_Angeles"])
async def test_segment_birthday_uses_calendar_day(monkeypatch, timezone):
    async with _segment_runtime(monkeypatch) as rt:
        dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime", timezone=timezone))
        rt.registrations[DateUtils] = dates
        local_day = dates.localize(datetime(2000, 5, 5)).date().isoformat()
        ids = {}
        for day in (4, 5, 6):
            user = await rt.user_mapper.insert(
                MemberUserDO(nickname=f"day-{day}", birthday=datetime(2000, 5, day))
            )
            ids[day] = user.id

        for operator, days in (("eq", [5]), ("lt", [4]), ("lte", [4, 5])):
            segment_id = await rt.service.create_segment(
                MemberSegmentSaveReqVO(
                    name=f"birthday-{operator}",
                    rule_expression=MemberSegmentRuleExpressionVO(
                        conditions=[
                            MemberSegmentConditionVO(
                                field="birthday", operator=operator, value=local_day
                            )
                        ]
                    ),
                )
            )
            saved = await rt.segment_mapper.select_by_id(segment_id)
            assert saved.rule_expression["conditions"][0]["value"] == "2000-05-05"
            assert await rt.service.get_segment_user_ids(segment_id) == sorted(ids[d] for d in days)


@pytest.mark.unit
async def test_segment_rule_queries_nested_empty_and_json_array_contains(monkeypatch):
    """通过真实 SQLite 与 M1 MemberUserMapper.read 验证空规则、嵌套组合与 tag_ids JsonArrayContains。"""
    async with _segment_runtime(monkeypatch) as rt:
        u1 = await rt.user_mapper.insert(
            MemberUserDO(
                nickname="vip_100%_alpha",
                point=1200,
                experience=300,
                level_id=10,
                tag_ids=["1001", "1002"],
            )
        )
        u2 = await rt.user_mapper.insert(
            MemberUserDO(
                nickname="vipX100Xbeta",
                point=200,
                experience=800,
                level_id=20,
                tag_ids=["1002"],
            )
        )
        u3 = await rt.user_mapper.insert(
            MemberUserDO(
                nickname="regular",
                point=50,
                experience=50,
                level_id=None,
                tag_ids=[],
            )
        )
        u4_deleted = await rt.user_mapper.insert(
            MemberUserDO(
                nickname="deleted_vip",
                point=9999,
                experience=9999,
                level_id=10,
                tag_ids=["1001"],
            )
        )
        await rt.user_mapper.delete_by_id(u4_deleted.id)

        # 1. 顶层空规则：匹配全部未删除会员（不含软删 u4）
        empty_seg_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="全量有效会员",
                rule_expression=MemberSegmentRuleExpressionVO(),
            )
        )
        assert await rt.service.get_segment_user_ids(empty_seg_id) == sorted([u1.id, u2.id, u3.id])

        # 2. 嵌套 (point >= 1000 AND tag_ids contains "1001") OR (experience >= 800 AND tag_ids not_contains "1001")
        # 同时夹带空嵌套子组（应被忽略）
        nested_seg_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="高价值或高经验会员",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="or",
                    groups=[
                        MemberSegmentRuleExpressionVO(
                            logical_operator="and",
                            conditions=[
                                MemberSegmentConditionVO(field="point", operator="gte", value=1000),
                                MemberSegmentConditionVO(
                                    field="tag_ids", operator="contains", value="1001"
                                ),
                            ],
                        ),
                        MemberSegmentRuleExpressionVO(
                            logical_operator="and",
                            conditions=[
                                MemberSegmentConditionVO(
                                    field="experience", operator="gte", value=800
                                ),
                                MemberSegmentConditionVO(
                                    field="tag_ids", operator="not_contains", value="1001"
                                ),
                            ],
                        ),
                        MemberSegmentRuleExpressionVO(logical_operator="and"),
                    ],
                ),
            )
        )
        matched = await rt.service.get_segment_user_ids(nested_seg_id)
        assert matched == sorted([u1.id, u2.id])
        assert await rt.service.is_user_in_segment(u1.id, nested_seg_id) is True
        assert await rt.service.is_user_in_segment(u3.id, nested_seg_id) is False

        # 3. 字面 LIKE 字符转义：vip_100% 不得匹配 vipX100Xbeta
        like_seg_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="字面百分号匹配",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[
                        MemberSegmentConditionVO(
                            field="nickname", operator="contains", value="vip_100%"
                        )
                    ],
                ),
            )
        )
        assert await rt.service.get_segment_user_ids(like_seg_id) == [u1.id]

        # 4. 分页返回 get_segment_user_id_page 保留真实总数
        page_res = await rt.service.get_segment_user_id_page(
            MemberSegmentUserPageReqVO(id=str(empty_seg_id), page=2, page_size=2)
        )
        assert page_res.total == 3
        assert page_res.items == [sorted([u1.id, u2.id, u3.id])[2]]


@pytest.mark.unit
async def test_cache_invalidation_only_after_commit_and_not_on_rollback(monkeypatch):
    """验证更新、删除与 invalidate_segments_by_fields 在提交后失效缓存，回滚时不失效。"""
    async with _segment_runtime(monkeypatch) as rt:
        u1 = await rt.user_mapper.insert(MemberUserDO(nickname="u1", point=500, tag_ids=["1001"]))
        seg_point_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="积分分群",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
                ),
            )
        )
        seg_tag_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="标签嵌套分群",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="or",
                    groups=[
                        MemberSegmentRuleExpressionVO(
                            logical_operator="and",
                            conditions=[
                                MemberSegmentConditionVO(
                                    field="tag_ids", operator="contains", value="1001"
                                )
                            ],
                        )
                    ],
                ),
            )
        )
        seg_disabled_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="禁用积分分群",
                status=StatusEnum.DISABLE.code,
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
                ),
            )
        )

        # 预热缓存
        assert await rt.service.get_segment_user_ids(seg_point_id) == [u1.id]
        assert await rt.service.get_segment_user_ids(seg_tag_id) == [u1.id]
        assert await rt.service.get_segment_user_ids(seg_disabled_id) == []
        assert seg_point_id in rt.cache_spy.store
        assert seg_tag_id in rt.cache_spy.store

        # 1. update_segment 回滚：事务内不应提前清缓存，回滚后缓存仍在
        rt.cache_spy.events.clear()
        with pytest.raises(RuntimeError, match="force-rollback"):
            async with rt.database.transaction():
                await rt.service.update_segment(
                    MemberSegmentSaveReqVO(
                        id=str(seg_point_id),
                        name="积分分群-未提交",
                        rule_expression=MemberSegmentRuleExpressionVO(
                            logical_operator="and",
                            conditions=[
                                MemberSegmentConditionVO(field="point", operator="gte", value=999)
                            ],
                        ),
                    )
                )
                # 事务尚未提交，缓存必须未被删除
                assert seg_point_id in rt.cache_spy.store
                assert rt.cache_spy.events == []
                raise RuntimeError("force-rollback")
        assert seg_point_id in rt.cache_spy.store
        assert rt.cache_spy.events == []

        # 2. update_segment 提交：提交后失效缓存，显式 None 清空 description
        await rt.service.update_segment(
            MemberSegmentSaveReqVO(
                id=str(seg_point_id),
                name="积分分群",
                description=None,
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
                ),
            )
        )
        assert seg_point_id not in rt.cache_spy.store
        assert ("delete", seg_point_id) in rt.cache_spy.events

        # 重新预热
        assert await rt.service.get_segment_user_ids(seg_point_id) == [u1.id]

        # 3. invalidate_segments_by_fields 回滚：不得清缓存
        rt.cache_spy.events.clear()
        with pytest.raises(RuntimeError, match="field-rollback"):
            async with rt.database.transaction():
                affected = await rt.service.invalidate_segments_by_fields({"tag_ids"})
                assert affected == 1
                assert seg_tag_id in rt.cache_spy.store
                assert rt.cache_spy.events == []
                raise RuntimeError("field-rollback")
        assert seg_tag_id in rt.cache_spy.store
        assert seg_point_id in rt.cache_spy.store
        assert rt.cache_spy.events == []

        # 4. invalidate_segments_by_fields 提交：仅失效关联的启用分群，不伤及无关分群与禁用分群
        async with rt.database.transaction():
            affected = await rt.service.invalidate_segments_by_fields({"tag_ids"})
            assert affected == 1
            assert seg_tag_id in rt.cache_spy.store
        assert seg_tag_id not in rt.cache_spy.store
        assert seg_point_id in rt.cache_spy.store
        assert ("delete_many", (seg_tag_id,)) in rt.cache_spy.events

        # 5. delete_segment 回滚不失效、提交后失效且允许同名重建
        rt.cache_spy.events.clear()
        with pytest.raises(RuntimeError, match="delete-rollback"):
            async with rt.database.transaction():
                await rt.service.delete_segment(seg_point_id)
                assert seg_point_id in rt.cache_spy.store
                raise RuntimeError("delete-rollback")
        assert seg_point_id in rt.cache_spy.store

        await rt.service.delete_segment(seg_point_id)
        assert seg_point_id not in rt.cache_spy.store
        recreated_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="积分分群",
                rule_expression=MemberSegmentRuleExpressionVO(),
            )
        )
        assert recreated_id != seg_point_id


@pytest.mark.unit
async def test_deleted_member_leaves_warmed_segment_pages_after_commit(monkeypatch):
    """注销后重查已预热的空规则和条件分群，成员页仍能返回其他会员。"""
    async with _segment_runtime(monkeypatch) as rt:
        users = MemberUserServiceImpl()
        users.database = rt.database
        users.member_user_mapper = rt.user_mapper
        users.member_segment_service = rt.service
        users.oauth2_token_api = SimpleNamespace(revoke_user_tokens=AsyncMock())
        users.social_user_api = SimpleNamespace(
            get_social_user_by_user_id=AsyncMock(return_value=None)
        )
        users.address_mapper = SimpleNamespace(purge_by_condition=AsyncMock())
        users.identity_mapper = SimpleNamespace(purge_by_condition=AsyncMock())
        now = datetime.now(UTC)
        leaving = await rt.user_mapper.insert(
            MemberUserDO(
                nickname="到期会员",
                point=10,
                deletion_requested_at=now.replace(tzinfo=None) - timedelta(days=7),
            )
        )
        remaining = await rt.user_mapper.insert(MemberUserDO(nickname="保留会员", point=20))
        pages = []
        for name, conditions in (
            ("全部会员", []),
            ("积分会员", [MemberSegmentConditionVO(field="point", operator="gte", value=10)]),
        ):
            segment_id = await rt.service.create_segment(
                MemberSegmentSaveReqVO(
                    name=name, rule_expression=MemberSegmentRuleExpressionVO(conditions=conditions)
                )
            )
            query = MemberSegmentUserPageReqVO(id=str(segment_id))
            pages.append(query)
            result = await MemberSegmentController.get_segment_user_page(query, rt.service, users)
            assert result.data.total == 2
            assert set(rt.cache_spy.store[segment_id]) == {leaving.id, remaining.id}

        assert await users.delete_due_users(now) == (1, 0)
        for query in pages:
            result = await MemberSegmentController.get_segment_user_page(query, rt.service, users)
            assert result.data.total == 1
            assert [item.id for item in result.data.items] == [str(remaining.id)]


@pytest.mark.unit
async def test_segment_page_does_not_recache_deleted_member_during_replica_lag(monkeypatch):
    """注销后副本尚未追平时回源，追平后再读同一份缓存，均只返回存续会员。"""
    async with _segment_runtime(monkeypatch) as rt:
        leaving = await rt.user_mapper.insert(MemberUserDO(nickname="注销会员"))
        remaining = await rt.user_mapper.insert(MemberUserDO(nickname="保留会员"))
        segment_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(name="全员", rule_expression=MemberSegmentRuleExpressionVO())
        )
        query = MemberSegmentUserPageReqVO(id=str(segment_id))
        users = rt.application.get_bean(MemberUserService)
        assert set(await rt.service.get_segment_user_ids(segment_id)) == {leaving.id, remaining.id}
        async with rt.database.transaction():
            await rt.user_mapper.delete_by_id(leaving.id)
            await rt.service.invalidate_all_enabled_segments()
        assert segment_id not in rt.cache_spy.store

        # 仅普通读仍能看到已软删行，模拟副本尚未应用注销事务。
        read = rt.user_mapper.read

        async def lagging_read(stmt):
            with rt.database.options(include_deleted=True):
                return await read(stmt)

        with monkeypatch.context() as lag:
            lag.setattr(rt.user_mapper, "read", lagging_read)
            first = await MemberSegmentController.get_segment_user_page(query, rt.service, users)
            assert first.data.total == 1
            assert [item.id for item in first.data.items] == [str(remaining.id)]

        assert rt.cache_spy.store[segment_id] == [remaining.id]
        second = await MemberSegmentController.get_segment_user_page(query, rt.service, users)
        assert second.data.total == 1
        assert [item.id for item in second.data.items] == [str(remaining.id)]


@pytest.mark.unit
async def test_segment_cache_keys_and_members_by_id(monkeypatch):
    """不同分群独立缓存各自的匹配结果。"""
    async with _segment_runtime(monkeypatch) as rt:
        regular_user = await rt.user_mapper.insert(
            MemberUserDO(nickname="普通会员", point=500, tag_ids=["tagA"])
        )
        regular_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="普通积分",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="lt", value=800)],
                ),
            )
        )

        high_user = await rt.user_mapper.insert(
            MemberUserDO(nickname="高积分会员", point=900, tag_ids=["tagA"])
        )
        high_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="高积分",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=800)],
                ),
            )
        )
        assert await rt.service.get_segment(999999) is None
        with pytest.raises(ServiceException) as exc:
            await rt.service.get_segment_user_ids(999999)
        assert exc.value.error_code is ErrorCodeConstants.SEGMENT_NOT_EXISTS
        assert await rt.service.get_segment_user_ids(high_id) == [high_user.id]

        assert await rt.service.get_segment_user_ids(regular_id) == [regular_user.id]
        page = await rt.service.get_segment_page(MemberSegmentPageReqVO())
        assert {item.id for item in page.items} == {regular_id, high_id}
        assert rt.cache_spy.store == {regular_id: [regular_user.id], high_id: [high_user.id]}

        # 核对分群缓存的业务键登记与物理键。
        cache_settings = CacheSettings.model_validate(
            {**ConfigFactory.values()["config"]["models"]["cache"], "enabled": True}
        )
        registry = CacheKeyRegistry()
        registry.register([MemberCacheKeyConstants], cache_settings)
        assert registry.find("member:segment_users") is MemberCacheKeyConstants.MEMBER_SEGMENT_USERS

        key = MemberCacheKeyConstants.MEMBER_SEGMENT_USERS
        assert (
            CacheKeyResolver.build_full_key(key, str(regular_id))
            == f"member:segment_users:{regular_id}"
        )
        assert (
            CacheKeyResolver.build_full_key(key, str(high_id)) == f"member:segment_users:{high_id}"
        )


@pytest.mark.unit
async def test_segment_controller_routes_permissions_and_http_contract(monkeypatch):
    """验证 MemberSegmentController 路由路径、权限码与 HTTP 分页/清缓存契约。"""
    async with _segment_runtime(monkeypatch) as rt:

        async def _provide_identity() -> RequestIdentity:
            return RequestIdentity(
                principal_id="1",
            )

        app = FastAPI()
        app.state.application_context = rt.application
        app.state.web_trusted_proxies = ()
        app.state.web_logging_owner = None
        app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
        GlobalExceptionHandler(debug=False).register(app)
        admin_root = APIRouter(prefix="/admin-api/member")
        admin_root.include_router(member_segment_controller)
        registrar = RouteRegistrar(app, access_provider=_provide_identity)
        registrar.include(RouterRegistration(router=admin_root))
        registrar.seal()

        policies: dict[tuple[str, str], RoutePolicy] = {}
        for route in app.routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/admin-api/member"):
                continue
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

        expected = {
            ("POST", "/admin-api/member/segment/create"): ("member:segment:create",),
            ("PUT", "/admin-api/member/segment/update"): ("member:segment:update",),
            ("PUT", "/admin-api/member/segment/update-status"): ("member:segment:update",),
            ("DELETE", "/admin-api/member/segment/delete"): ("member:segment:delete",),
            ("GET", "/admin-api/member/segment/get"): ("member:segment:query",),
            ("GET", "/admin-api/member/segment/page"): ("member:segment:query",),
            ("GET", "/admin-api/member/segment/get-user-ids"): ("member:segment:query",),
            ("GET", "/admin-api/member/segment/user-page"): (
                "member:segment:query",
                "member:user:query",
            ),
            ("POST", "/admin-api/member/segment/clear-cache"): ("member:segment:update",),
        }
        assert set(policies) == set(expected)
        for key, perms in expected.items():
            assert policies[key] == RoutePolicy(permissions=perms, realm=SecurityRealm.ACCOUNT)

        u1 = await rt.user_mapper.insert(
            MemberUserDO(nickname="a", mobile="138" + "0" * 4 + "1234", point=300, tag_ids=["1"])
        )
        u2 = await rt.user_mapper.insert(MemberUserDO(nickname="b", point=400, tag_ids=["1"]))

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            created = await client.post(
                "/admin-api/member/segment/create",
                json={
                    "name": "活跃分群",
                    "description": "积分>=300",
                    "ruleExpression": {
                        "logicalOperator": "and",
                        "conditions": [{"field": "point", "operator": "gte", "value": 300}],
                        "groups": [],
                    },
                    "status": 1,
                },
            )
            assert created.status_code == 200
            body = created.json()
            assert body["code"] == 0
            seg_id = body["data"]
            assert isinstance(seg_id, str)

            # 重名报错 SEGMENT_NAME_EXISTS
            dup = await client.post(
                "/admin-api/member/segment/create",
                json={
                    "name": "活跃分群",
                    "ruleExpression": {"logicalOperator": "and", "conditions": []},
                },
            )
            assert dup.json()["code"] == ErrorCodeConstants.SEGMENT_NAME_EXISTS.code

            # 非法规则报错 SEGMENT_RULE_INVALID
            bad = await client.post(
                "/admin-api/member/segment/create",
                json={
                    "name": "非法规则",
                    "ruleExpression": {
                        "logicalOperator": "and",
                        "conditions": [{"field": "password", "operator": "eq", "value": "x"}],
                    },
                },
            )
            assert bad.json()["code"] == ErrorCodeConstants.SEGMENT_RULE_INVALID.code

            # 查不存在报错 SEGMENT_NOT_EXISTS
            missing = await client.get("/admin-api/member/segment/get", params={"id": "999999"})
            assert missing.json()["code"] == ErrorCodeConstants.SEGMENT_NOT_EXISTS.code

            # get-user-ids 分页返回 SnowflakeIdStr
            users_resp = await client.get(
                "/admin-api/member/segment/get-user-ids",
                params={"id": seg_id, "page": 1, "pageSize": 1},
            )
            users_data = users_resp.json()["data"]
            assert users_data["total"] == 2
            assert users_data["items"] == [str(min(u1.id, u2.id))]

            for page_no, user in enumerate(sorted([u1, u2], key=lambda row: row.id), start=1):
                response = await client.get(
                    "/admin-api/member/segment/user-page",
                    params={"id": seg_id, "page": page_no, "pageSize": 1},
                )
                assert response.json()["data"] == {
                    "items": [
                        {
                            "id": str(user.id),
                            "nickname": user.nickname,
                            "mobile": "138****1234" if user.id == u1.id else None,
                            "status": user.status,
                        }
                    ],
                    "total": 2,
                }

            # clear-cache 清除并重算，刷新 userCount 与 lastCalculateTime
            cleared = await client.post(
                "/admin-api/member/segment/clear-cache",
                json={"id": seg_id},
            )
            assert cleared.json()["code"] == 0
            assert cleared.json()["data"] is True

            detail = (
                await client.get("/admin-api/member/segment/get", params={"id": seg_id})
            ).json()["data"]
            assert detail["userCount"] == 2
            assert detail["lastCalculateTime"] is not None
            assert detail["ruleExpression"]["logicalOperator"] == "and"

            # 行内仅更新状态：不覆盖名称与规则，失效缓存，缺记录报错，非法状态返回 422
            st_off = await client.put(
                "/admin-api/member/segment/update-status",
                json={"id": seg_id, "status": StatusEnum.DISABLE.code},
            )
            assert st_off.status_code == 200 and st_off.json()["data"] is True
            assert int(seg_id) not in rt.cache_spy.store
            detail_off = (
                await client.get("/admin-api/member/segment/get", params={"id": seg_id})
            ).json()["data"]
            assert detail_off["status"] == StatusEnum.DISABLE.code
            assert detail_off["name"] == "活跃分群"
            assert detail_off["ruleExpression"]["logicalOperator"] == "and"

            st_missing = await client.put(
                "/admin-api/member/segment/update-status",
                json={"id": "999999", "status": StatusEnum.ENABLE.code},
            )
            assert st_missing.json()["code"] == ErrorCodeConstants.SEGMENT_NOT_EXISTS.code

            st_bad = await client.put(
                "/admin-api/member/segment/update-status",
                json={"id": seg_id, "status": 9},
            )
            assert st_bad.json()["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code

            st_on = await client.put(
                "/admin-api/member/segment/update-status",
                json={"id": seg_id, "status": StatusEnum.ENABLE.code},
            )
            assert st_on.status_code == 200 and st_on.json()["data"] is True

            # 分页查询与删除
            page_resp = (
                await client.get(
                    "/admin-api/member/segment/page",
                    params={"name": "活跃", "page": 1, "pageSize": 10},
                )
            ).json()["data"]
            assert page_resp["total"] == 1
            assert page_resp["items"][0]["id"] == seg_id

            deleted = await client.delete("/admin-api/member/segment/delete", params={"id": seg_id})
            assert deleted.json()["code"] == 0
            assert deleted.json()["data"] is True


@asynccontextmanager
async def _wire_segment_env_for_url(url: str, monkeypatch, *, checkout):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    page_settings = ConfigFactory.build(PageSettings, "page")
    sql_paginator = SqlPaginator(page_settings)
    data_paginator = DataPaginator(page_settings)

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("segment_real_db_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    user_mapper = MemberUserMapper()
    user_mapper.session_provider = database
    user_mapper.paginator = sql_paginator

    segment_mapper = MemberSegmentMapper()
    segment_mapper.session_provider = database
    segment_mapper.paginator = sql_paginator

    cache_spy = _RecordingSegmentCacheSpy()
    service = MemberSegmentServiceImpl()
    service.segment_mapper = segment_mapper
    service.member_user_mapper = user_mapper
    service.segment_cache_dao = cache_spy
    service.database = database
    service.paginator = data_paginator

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-segment-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            user_mapper=user_mapper,
            segment_mapper=segment_mapper,
            service=service,
            cache_spy=cache_spy,
            execution=execution,
        )


async def _run_real_db_segment_interleaving_suite(env, monkeypatch) -> None:
    """在真实数据库上验证分群重算与并发规则改写/停用/更新计算交错时，旧结果不落库也不发布缓存。"""
    with env.execution():
        user = await env.user_mapper.insert(
            MemberUserDO(nickname="分群交错会员", point=100, tag_ids=[])
        )
        seg_id = await env.service.create_segment(
            MemberSegmentSaveReqVO(
                name="真库交错分群",
                status=StatusEnum.ENABLE.code,
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=50)],
                ),
            )
        )

    orig_query = env.service._query_matching_user_ids
    scan_entered = asyncio.Event()
    allow_finish = asyncio.Event()

    async def _paused_query(rule_dict):
        result = await orig_query(rule_dict)
        if not scan_entered.is_set():
            scan_entered.set()
            await asyncio.wait_for(allow_finish.wait(), timeout=15.0)
        return result

    monkeypatch.setattr(env.service, "_query_matching_user_ids", _paused_query)

    async def _run_calc():
        with env.execution():
            return await env.service.calculate_segment(seg_id)

    calc_task = asyncio.create_task(_run_calc())
    await asyncio.wait_for(scan_entered.wait(), timeout=15.0)

    # 1) 同一秒内并发修改规则（令其不再匹配 point=100 的会员）
    with env.execution():
        await env.service.update_segment(
            MemberSegmentSaveReqVO(
                id=str(seg_id),
                name="真库交错分群",
                status=StatusEnum.ENABLE.code,
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=500)],
                ),
            )
        )
    allow_finish.set()
    await asyncio.wait_for(calc_task, timeout=15.0)

    with env.execution():
        after_rule_edit = await env.segment_mapper.select_by_id(seg_id)
        assert after_rule_edit is not None
        assert after_rule_edit.user_count == 0
        assert after_rule_edit.last_calculate_time is None
        assert seg_id not in env.cache_spy.store

    # 2) 扫描期间并发停用分群
    scan_entered_2 = asyncio.Event()
    allow_finish_2 = asyncio.Event()

    async def _paused_query_2(rule_dict):
        result = await orig_query(rule_dict)
        if not scan_entered_2.is_set():
            scan_entered_2.set()
            await asyncio.wait_for(allow_finish_2.wait(), timeout=15.0)
        return result

    monkeypatch.setattr(env.service, "_query_matching_user_ids", _paused_query_2)
    calc_task_2 = asyncio.create_task(_run_calc())
    await asyncio.wait_for(scan_entered_2.wait(), timeout=15.0)
    with env.execution():
        await env.service.update_segment_status(seg_id, StatusEnum.DISABLE.code)
    allow_finish_2.set()
    await asyncio.wait_for(calc_task_2, timeout=15.0)

    with env.execution():
        after_disable = await env.segment_mapper.select_by_id(seg_id)
        assert after_disable is not None
        assert after_disable.status == StatusEnum.DISABLE.code
        assert after_disable.last_calculate_time is None
        assert seg_id not in env.cache_spy.store

    # 3) 两次并发 calculate_segment（早启慢完 vs 晚启快完，无外部缓存失效，缓存代次不变），
    #    直接实测 compare_and_update_stats 的 WHERE version = expected_version 阻断旧统计回写
    monkeypatch.setattr(env.service, "_query_matching_user_ids", orig_query)
    with env.execution():
        await env.service.update_segment(
            MemberSegmentSaveReqVO(
                id=str(seg_id),
                name="真库交错分群",
                status=StatusEnum.ENABLE.code,
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=50)],
                ),
            )
        )

    slow_entered = asyncio.Event()
    release_slow = asyncio.Event()
    call_seq = {"n": 0}

    async def _interleaved_query(rule_dict):
        call_seq["n"] += 1
        idx = call_seq["n"]
        result = await orig_query(rule_dict)
        if idx == 1:
            slow_entered.set()
            await asyncio.wait_for(release_slow.wait(), timeout=15.0)
        return result

    monkeypatch.setattr(env.service, "_query_matching_user_ids", _interleaved_query)
    slow_task = asyncio.create_task(_run_calc())
    await asyncio.wait_for(slow_entered.wait(), timeout=15.0)

    # 不触发分群失效（cache generation 不变），直接变更会员积分后启动晚发快完的重算
    with env.execution():
        await env.user_mapper.update_by_id(MemberUserDO(id=user.id, point=0))
    fast_count = await asyncio.wait_for(_run_calc(), timeout=15.0)
    assert fast_count == 0
    release_slow.set()
    slow_count = await asyncio.wait_for(slow_task, timeout=15.0)
    assert slow_count == 0

    with env.execution():
        final_seg = await env.segment_mapper.select_by_id(seg_id)
        assert final_seg is not None
        assert final_seg.user_count == 0
        assert final_seg.last_calculate_time is not None
        assert env.cache_spy.store.get(seg_id) == []


@pytest.mark.unit
async def test_segment_interleaving_suite_and_unique_name_mapping_on_sqlite(tmp_path, monkeypatch):
    """离线 SQLite 验证分群交错重算套件（含 CAS version 阻断）与并发重名错误码映射。"""
    from unittest.mock import AsyncMock

    url = f"sqlite+aiosqlite:///{(tmp_path / 'seg_interleave.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(MemberUserDO.__table__.create)
            await conn.run_sync(MemberSegmentDO.__table__.create)
    finally:
        await schema.dispose()

    async with _wire_segment_env_for_url(url, monkeypatch, checkout=None) as env:
        await _run_real_db_segment_interleaving_suite(env, monkeypatch)
        with env.execution():
            monkeypatch.setattr(
                env.service,
                "_create_segment_tx",
                AsyncMock(
                    side_effect=DatabaseException(
                        DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_segment_name"
                    )
                ),
            )
            with pytest.raises(ServiceException) as dup_err:
                await env.service.create_segment(
                    MemberSegmentSaveReqVO(
                        name="真库交错分群",
                        status=StatusEnum.ENABLE.code,
                        rule_expression=MemberSegmentRuleExpressionVO(),
                    )
                )
            assert dup_err.value.error_code is ErrorCodeConstants.SEGMENT_NAME_EXISTS


@pytest.mark.asyncio
async def test_real_mysql_segment_interleaved_recalculation_and_rule_edit(monkeypatch):
    """真 MySQL 验证同秒内分群重算与规则修改/停用交错时不回写旧统计或发布旧缓存。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_seg_",
        purpose="member_segment_interleaving_mysql",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (MemberUserDO, MemberSegmentDO):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_segment_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_segment_interleaving_suite(env, monkeypatch)


@pytest.mark.asyncio
async def test_real_postgresql_segment_interleaved_recalculation_and_rule_edit(monkeypatch):
    """真 PostgreSQL 验证分群重算与规则修改/停用交错时不回写旧统计或发布旧缓存。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_seg_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_segment_interleaving_pg:postgresql",
    )
    tables = [model.__table__ for model in (MemberUserDO, MemberSegmentDO)]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_segment_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_segment_interleaving_suite(env, monkeypatch)
