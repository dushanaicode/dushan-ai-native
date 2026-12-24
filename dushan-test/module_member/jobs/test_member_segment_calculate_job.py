from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import update

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.page import DataPaginator, PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_job.core.job_registry import JobRegistry
from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
from framework.starter_job.exception.job_exception import JobException
from framework.starter_job.public import JobContext, JobDefinition, JobTriggerKind
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.segment.member_segment_mapper import MemberSegmentMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.job.segment.member_segment_calculate_job import MemberSegmentCalculateJob
from module_member.job.segment.member_segment_calculate_parameters import (
    MemberSegmentCalculateParameters,
)
from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)


class _JobSegmentCacheSpy:
    """记录任务期间分群缓存读写与 generation 栅栏的测试桩。"""

    def __init__(self) -> None:
        self.store: dict[int, list[int]] = {}
        self.generation: int = 0
        self.published_keys: list[int] = []
        self.discarded_keys: list[int] = []

    async def get_user_ids(self, segment_id: int) -> list[int] | None:
        cached = self.store.get(segment_id)
        return None if cached is None else list(cached)

    async def get_or_load_user_ids(
        self, segment_id: int, loader: Callable[[], Awaitable[list[int]]]
    ) -> list[int]:
        if segment_id in self.store:
            return list(self.store[segment_id])
        loaded = [int(uid) for uid in await loader()]
        self.store[segment_id] = list(loaded)
        return loaded

    async def capture_generation(self) -> tuple[int]:
        return (self.generation,)

    async def publish_user_ids(
        self, segment_id: int, user_ids: Sequence[int], snapshot: tuple[int]
    ) -> bool:
        if snapshot != (self.generation,):
            self.discarded_keys.append(segment_id)
            return False
        self.store[segment_id] = [int(uid) for uid in user_ids]
        self.published_keys.append(segment_id)
        return True

    async def delete_segment(self, segment_id: int) -> int:
        self.generation += 1
        return 1 if self.store.pop(segment_id, None) is not None else 0

    async def delete_segments(self, segment_ids: Iterable[int]) -> int:
        ids = tuple(int(sid) for sid in segment_ids)
        if not ids:
            return 0
        self.generation += 1
        return sum(1 for sid in ids if self.store.pop(sid, None) is not None)


def _make_job_context() -> JobContext:
    return JobContext(
        job_id="10400000050002",
        handler_key="member.segment.calculate",
        request_id="req-seg-1",
        attempt=1,
        trigger=JobTriggerKind.SCHEDULED,
        scheduled_at=datetime.now(UTC),
    )


@asynccontextmanager
async def _job_runtime(monkeypatch):
    values = ConfigFactory.values()
    db_settings = DatabaseSettings.model_validate(
        {
            **values["config"]["models"]["database"],
            "enabled": True,
            "health_check_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 923,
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
    user_mapper = MemberUserMapper()
    user_mapper.session_provider = database
    user_mapper.paginator = sql_paginator

    segment_mapper = MemberSegmentMapper()
    segment_mapper.session_provider = database
    segment_mapper.paginator = sql_paginator

    cache_spy = _JobSegmentCacheSpy()

    service = MemberSegmentServiceImpl()
    service.segment_mapper = segment_mapper
    service.member_user_mapper = user_mapper
    service.segment_cache_dao = cache_spy
    service.database = database
    service.paginator = DataPaginator(page_settings)

    job = MemberSegmentCalculateJob()
    job.segment_service = service

    registrations = {
        SessionProvider: database,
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
            database=database,
            user_mapper=user_mapper,
            segment_mapper=segment_mapper,
            cache_spy=cache_spy,
            service=service,
            job=job,
        )
    finally:
        await database.close()


@pytest.mark.unit
def test_job_declaration_and_strict_parameters():
    """验证 @job 声明与 WorkloadCapability 对齐，且 JobRegistry 严格校验参数。"""
    declaration = vars(MemberSegmentCalculateJob)["__job__"]
    assert declaration.key == "member.segment.calculate"
    assert declaration.parameters is MemberSegmentCalculateParameters
    assert declaration.source == "module_member"
    assert declaration.capability == "member.segment.calculate"
    cap = MemberWorkloadCapabilityProvider.CAPABILITIES["member.segment.calculate"]
    assert cap["source"] == declaration.source
    assert cap["resources"] == {
        "member_user": frozenset({"select"}),
        "member_segment": frozenset({"select", "update"}),
    }

    registry = JobRegistry([MemberSegmentCalculateJob], timezone="UTC")

    def _definition(params: dict) -> JobDefinition:
        return JobDefinition(
            id="10400000050002",
            handler_key="member.segment.calculate",
            parameters=params,
            cron="0 2 * * *",
            enabled=True,
            revision="rev-1",
            effective_at=datetime.now(UTC),
            max_instances=1,
            timeout_seconds=60.0,
            max_retries=0,
            retry_seconds=1.0,
            retry_backoff=1.0,
            stop_after_failure=False,
        )

    default_parsed = registry.parameters(_definition({}))
    assert default_parsed.segment_id is None
    assert default_parsed.incremental is False

    single_inc = registry.parameters(_definition({"segment_id": 1001, "incremental": True}))
    assert single_inc.segment_id == 1001
    assert single_inc.incremental is True

    for bad_params in (
        {"segment_id": 0},
        {"segment_id": "1001"},
        {"segment_id": True},
        {"incremental": "true"},
        {"extra_key": 1},
    ):
        with pytest.raises(JobException) as exc:
            registry.parameters(_definition(bad_params))
        assert exc.value.error_code is JobErrorCodes.PARAMETERS


@pytest.mark.unit
async def test_job_full_incremental_cache_miss_fallback(monkeypatch):
    """验证任务的全量重算、增量合并（增/改/软删）、缓存缺失回退全量。"""
    async with _job_runtime(monkeypatch) as rt:
        # 造数：u1(200分)、u2(500分)、u3(50分)
        u1 = await rt.user_mapper.insert(MemberUserDO(nickname="u1", point=200, tag_ids=[]))
        u2 = await rt.user_mapper.insert(MemberUserDO(nickname="u2", point=500, tag_ids=[]))
        u3 = await rt.user_mapper.insert(MemberUserDO(nickname="u3", point=50, tag_ids=[]))

        seg_enabled_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="高积分分群",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=200)],
                ),
            )
        )
        seg_disabled_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="禁用分群",
                status=StatusEnum.DISABLE.code,
                rule_expression=MemberSegmentRuleExpressionVO(),
            )
        )

        # 1. 首次传 incremental=True（无缓存且无 last_calculate_time）-> 自动回退全量，仅算启用分群
        msg_first = await rt.job.execute(
            MemberSegmentCalculateParameters(incremental=True),
            _make_job_context(),
        )
        assert "1/1" in msg_first
        assert rt.cache_spy.store[seg_enabled_id] == sorted([u1.id, u2.id])
        assert seg_disabled_id not in rt.cache_spy.store
        seg_after_full = await rt.service.get_segment(seg_enabled_id)
        assert seg_after_full is not None
        assert seg_after_full.user_count == 2
        assert seg_after_full.last_calculate_time is not None

        # 2. 模拟增量变更：将上次计算时间与历史用户时间回拨，确保时间窗口清晰可断言
        past = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)
        entry = rt.database._registry.acquire(readonly=False)
        try:
            async with entry.engine.begin() as conn:
                await conn.execute(
                    update(MemberUserDO.__table__)
                    .where(MemberUserDO.__table__.c.id.in_([u1.id, u2.id, u3.id]))
                    .values(update_time=past)
                )
                await conn.execute(
                    update(MemberSegmentDO.__table__)
                    .where(MemberSegmentDO.__table__.c.id == seg_enabled_id)
                    .values(last_calculate_time=past + timedelta(minutes=5))
                )
        finally:
            entry.release()

        # 在缓存中额外放一个哨兵 ID 888888，验证增量模式确实保留了未变更缓存项而未全表扫描
        rt.cache_spy.store[seg_enabled_id] = sorted([u1.id, u2.id, 888888])

        # 变更事件：
        # - u1 积分降至 50（不再匹配，应移出）
        # - u2 软删除（应移出）
        # - u3 积分升至 300（应加入）
        # - 新增 u4 积分 400（应加入）
        await rt.user_mapper.update_by_id(MemberUserDO(id=u1.id, point=50))
        await rt.user_mapper.delete_by_id(u2.id)
        await rt.user_mapper.update_by_id(MemberUserDO(id=u3.id, point=300))
        u4 = await rt.user_mapper.insert(MemberUserDO(nickname="u4", point=400, tag_ids=[]))

        msg_inc = await rt.job.execute(
            MemberSegmentCalculateParameters(segment_id=seg_enabled_id, incremental=True),
            _make_job_context(),
        )
        assert "mode=incremental" in msg_inc
        assert rt.cache_spy.store[seg_enabled_id] == sorted([u3.id, u4.id, 888888])
        seg_after_inc = await rt.service.get_segment(seg_enabled_id)
        assert seg_after_inc is not None
        assert seg_after_inc.user_count == 3

        # 3. 缓存缺失时传 incremental=True -> 自动回退全量（哨兵 888888 不会再出现）
        await rt.cache_spy.delete_segment(seg_enabled_id)
        await rt.job.execute(
            MemberSegmentCalculateParameters(segment_id=seg_enabled_id, incremental=True),
            _make_job_context(),
        )
        assert rt.cache_spy.store[seg_enabled_id] == sorted([u3.id, u4.id])
        seg_after_fallback = await rt.service.get_segment(seg_enabled_id)
        assert seg_after_fallback is not None
        assert seg_after_fallback.user_count == 2
        assert seg_disabled_id not in rt.cache_spy.store
        assert rt.cache_spy.published_keys == [seg_enabled_id] * 3


@pytest.mark.unit
async def test_job_publish_respects_generation_fence_on_concurrent_invalidation(monkeypatch):
    """验证计算任务期间发生并发缓存失效时，generation 栅栏阻止旧计算结果覆盖缓存。"""
    async with _job_runtime(monkeypatch) as rt:
        await rt.user_mapper.insert(MemberUserDO(nickname="u1", point=300, tag_ids=[]))
        seg_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="并发栅栏测试分群",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
                ),
            )
        )
        original_query = rt.service._query_matching_user_ids

        async def _query_with_concurrent_invalidation(rule_expression):
            ids = await original_query(rule_expression)
            # 模拟计算查询期间另一个事务提交并推进 generation 栅栏
            await rt.cache_spy.delete_segment(seg_id)
            return ids

        monkeypatch.setattr(
            rt.service, "_query_matching_user_ids", _query_with_concurrent_invalidation
        )
        await rt.job.execute(
            MemberSegmentCalculateParameters(segment_id=seg_id, incremental=False),
            _make_job_context(),
        )
        assert seg_id not in rt.cache_spy.store
        seg_after_stale = await rt.service.get_segment(seg_id)
        assert seg_after_stale is not None
        assert seg_after_stale.user_count == 0
        assert seg_after_stale.last_calculate_time is None


@pytest.mark.unit
async def test_interleaved_segment_recalculation_and_rule_edit_discard_stale_db_stats(monkeypatch):
    """两次交错重算或重算期间修改规则/停用时，旧计算必须同时放弃覆盖数据库统计与发布缓存。"""
    import asyncio

    async with _job_runtime(monkeypatch) as rt:
        u1 = await rt.user_mapper.insert(MemberUserDO(nickname="u1", point=300, tag_ids=[]))
        seg_id = await rt.service.create_segment(
            MemberSegmentSaveReqVO(
                name="交错重算分群",
                rule_expression=MemberSegmentRuleExpressionVO(
                    logical_operator="and",
                    conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
                ),
            )
        )

        # 场景 1：Calc A 先启动并卡在查询阶段；期间新增会员 u2 且 Calc B 启动并先完成；Calc A 醒来不得覆盖 B 的统计
        original_query = rt.service._query_matching_user_ids
        a_entered = asyncio.Event()
        release_a = asyncio.Event()
        call_count = 0

        async def _interleaved_query(rule_expression):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                stale_ids = await original_query(rule_expression)
                a_entered.set()
                await asyncio.wait_for(release_a.wait(), timeout=5.0)
                return stale_ids
            return await original_query(rule_expression)

        monkeypatch.setattr(rt.service, "_query_matching_user_ids", _interleaved_query)

        task_a = asyncio.create_task(rt.service.calculate_segment(seg_id, incremental=False))
        await asyncio.wait_for(a_entered.wait(), timeout=5.0)

        u2 = await rt.user_mapper.insert(MemberUserDO(nickname="u2", point=400, tag_ids=[]))
        matched_b = await rt.service.calculate_segment(seg_id, incremental=False)
        assert matched_b == 2
        seg_after_b = await rt.service.get_segment(seg_id)
        assert seg_after_b is not None and seg_after_b.user_count == 2
        b_calc_time = seg_after_b.last_calculate_time

        release_a.set()
        matched_a = await asyncio.wait_for(task_a, timeout=5.0)
        assert matched_a == 0

        seg_after_a = await rt.service.get_segment(seg_id)
        assert seg_after_a is not None
        assert seg_after_a.user_count == 2
        assert seg_after_a.last_calculate_time == b_calc_time
        assert rt.cache_spy.store[seg_id] == sorted([u1.id, u2.id])

        # 场景 2：Calc C 启动后管理员修改规则并停用分群，Calc C 完成时不得回写旧统计或发布缓存
        c_entered = asyncio.Event()
        release_c = asyncio.Event()

        async def _paused_query(rule_expression):
            ids = await original_query(rule_expression)
            c_entered.set()
            await asyncio.wait_for(release_c.wait(), timeout=5.0)
            return ids

        monkeypatch.setattr(rt.service, "_query_matching_user_ids", _paused_query)
        task_c = asyncio.create_task(rt.service.calculate_segment(seg_id, incremental=False))
        await asyncio.wait_for(c_entered.wait(), timeout=5.0)

        await rt.service.update_segment_status(seg_id, StatusEnum.DISABLE.code)
        assert seg_id not in rt.cache_spy.store

        release_c.set()
        matched_c = await asyncio.wait_for(task_c, timeout=5.0)
        assert matched_c == 0
        assert seg_id not in rt.cache_spy.store
        seg_final = await rt.service.get_segment(seg_id)
        assert seg_final is not None
        assert seg_final.status == StatusEnum.DISABLE.code
        assert seg_final.last_calculate_time == b_calc_time
