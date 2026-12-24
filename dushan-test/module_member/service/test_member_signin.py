from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event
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
from framework.common.exception import ServiceException
from framework.common.page.config.page_settings import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.controller.admin.signin.vo.config.member_sign_in_config_save_req_vo import (
    MemberSignInConfigSaveReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.dal.mapper.level.member_experience_record_mapper import (
    MemberExperienceRecordMapper,
)
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.level.member_level_record_mapper import MemberLevelRecordMapper
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.signin.member_sign_in_config_mapper import MemberSignInConfigMapper
from module_member.dal.mapper.signin.member_sign_in_record_mapper import MemberSignInRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.config.member_config_service_impl import MemberConfigServiceImpl
from module_member.service.level.member_experience_record_service_impl import (
    MemberExperienceRecordServiceImpl,
)
from module_member.service.level.member_level_record_service_impl import (
    MemberLevelRecordServiceImpl,
)
from module_member.service.level.member_level_service_impl import MemberLevelServiceImpl
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)
from module_member.service.point.member_point_record_service_impl import (
    MemberPointRecordServiceImpl,
)
from module_member.service.signin.member_sign_in_config_service_impl import (
    MemberSignInConfigServiceImpl,
)
from module_member.service.signin.member_sign_in_record_service_impl import (
    MemberSignInRecordServiceImpl,
)


@pytest.fixture
async def signin_env(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'signin.sqlite').as_posix()}"
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=5)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    models = (
        MemberUserDO,
        MemberConfigDO,
        MemberLevelDO,
        MemberLevelRecordDO,
        MemberExperienceRecordDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberSignInConfigDO,
        MemberSignInRecordDO,
    )
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            for model in models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema.dispose()

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("signin_test_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    def _wire_mapper(cls):
        inst = cls()
        inst.session_provider = database
        inst.paginator = paginator
        return inst

    user_mapper = _wire_mapper(MemberUserMapper)
    config_mapper = _wire_mapper(MemberConfigMapper)
    level_mapper = _wire_mapper(MemberLevelMapper)
    level_record_mapper = _wire_mapper(MemberLevelRecordMapper)
    exp_record_mapper = _wire_mapper(MemberExperienceRecordMapper)
    point_account_mapper = _wire_mapper(MemberPointAccountMapper)
    point_record_mapper = _wire_mapper(MemberPointRecordMapper)
    sign_cfg_mapper = _wire_mapper(MemberSignInConfigMapper)
    sign_rec_mapper = _wire_mapper(MemberSignInRecordMapper)

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    level_record_service = MemberLevelRecordServiceImpl()
    level_record_service.member_level_record_mapper = level_record_mapper
    level_record_service.member_user_mapper = user_mapper

    exp_record_service = MemberExperienceRecordServiceImpl()
    exp_record_service.member_experience_record_mapper = exp_record_mapper
    exp_record_service.member_user_mapper = user_mapper

    segment_service = SimpleNamespace(invalidate_segments_by_fields=AsyncMock(return_value=0))

    level_service = MemberLevelServiceImpl()
    level_service.member_level_mapper = level_mapper
    level_service.member_level_record_service = level_record_service
    level_service.member_experience_record_service = exp_record_service
    level_service.member_user_mapper = user_mapper
    level_service.member_segment_service = segment_service
    level_service.file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    level_service.locks = SimpleNamespace(with_lock=_level_lock)

    point_account_service = MemberPointAccountServiceImpl()
    point_account_service.member_point_account_mapper = point_account_mapper
    point_account_service.member_point_record_mapper = point_record_mapper
    point_account_service.member_user_mapper = user_mapper
    point_account_service.member_config_service = config_service
    point_account_service.member_segment_service = segment_service
    point_account_service.database = database
    point_account_service.date_utils = date_utils

    point_record_service = MemberPointRecordServiceImpl()
    point_record_service.member_point_record_mapper = point_record_mapper
    point_record_service.member_point_account_service = point_account_service
    point_record_service.member_user_mapper = user_mapper

    sign_cfg_service = MemberSignInConfigServiceImpl()
    sign_cfg_service.member_sign_in_config_mapper = sign_cfg_mapper

    sign_rec_service = MemberSignInRecordServiceImpl()
    sign_rec_service.member_sign_in_record_mapper = sign_rec_mapper
    sign_rec_service.member_sign_in_config_service = sign_cfg_service
    sign_rec_service.member_point_record_service = point_record_service
    sign_rec_service.member_level_service = level_service
    sign_rec_service.member_user_mapper = user_mapper
    sign_rec_service.date_utils = date_utils

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            level_service=level_service,
            point_account_mapper=point_account_mapper,
            sign_cfg_service=sign_cfg_service,
            sign_rec_service=sign_rec_service,
            sign_rec_mapper=sign_rec_mapper,
            execution=execution,
        )


@pytest.mark.unit
async def test_concurrent_duplicate_signin_only_records_once(signin_env):
    """同一会员同日并发多次签到只成功一次，其余报 SIGN_IN_RECORD_TODAY_EXISTS，积分/经验只发一次。"""
    with signin_env.execution():
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=1, point=15, experience=20, status=StatusEnum.ENABLE.code
            )
        )
        lv1_id = await signin_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="新秀",
                level=1,
                experience=20,
                discount_percent=99,
                status=StatusEnum.ENABLE.code,
            )
        )
        user = await signin_env.user_mapper.insert(
            MemberUserDO(nickname="并发签到", point=0, experience=0, tag_ids=[])
        )

    now = datetime(2026, 6, 15, 4, 0, 0, tzinfo=UTC)

    async def _attempt() -> str:
        with signin_env.execution():
            try:
                rec = await signin_env.sign_rec_service.create_sign_record(user.id, now=now)
                assert rec.sign_date == date(2026, 6, 15)
                return "ok"
            except ServiceException as exc:
                assert exc.error_code is ErrorCodeConstants.SIGN_IN_RECORD_TODAY_EXISTS
                return "dup"

    results = await asyncio.wait_for(
        asyncio.gather(*(_attempt() for _ in range(5))),
        timeout=15.0,
    )
    assert results.count("ok") == 1
    assert results.count("dup") == 4

    with signin_env.execution():
        assert await signin_env.sign_rec_mapper.select_count_by_user_id(user.id) == 1
        refreshed = await signin_env.user_mapper.select_by_id(user.id)
        acct = await signin_env.point_account_mapper.select_by_user_id(user.id)
        assert refreshed is not None
        assert refreshed.point == 15
        assert refreshed.experience == 20
        assert refreshed.level_id == lv1_id
        assert acct is not None and acct.balance == 15


@pytest.mark.unit
async def test_signin_shanghai_cross_day_cross_month_year_end_and_cycle(signin_env):
    """签到日期按 Asia/Shanghai 判定跨天、跨月、年底、周期重置与 3 字段汇总。"""
    with signin_env.execution():
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=1, point=10, experience=5, status=StatusEnum.ENABLE.code
            )
        )
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=2, point=20, experience=10, status=StatusEnum.ENABLE.code
            )
        )
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=3, point=30, experience=15, status=StatusEnum.ENABLE.code
            )
        )
        # 重复天数规则被拒
        with pytest.raises(ServiceException) as dup_cfg:
            await signin_env.sign_cfg_service.create_sign_in_config(
                MemberSignInConfigSaveReqVO(
                    day=1, point=5, experience=5, status=StatusEnum.ENABLE.code
                )
            )
        assert dup_cfg.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_EXISTS

        user = await signin_env.user_mapper.insert(
            MemberUserDO(nickname="日历边界员", point=0, experience=0, tag_ids=[])
        )

        # 1) 跨天（同一 UTC 日，但在 Asia/Shanghai 跨越午夜）
        # UTC 2026-01-31 15:50 == 上海 2026-01-31 23:50 -> 第 1 天
        r1 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 1, 31, 15, 50, 0, tzinfo=UTC)
        )
        assert r1.sign_date == date(2026, 1, 31)
        assert r1.day == 1

        # UTC 2026-01-31 16:10 == 上海 2026-02-01 00:10 -> 跨天且跨月，连续第 2 天
        r2 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 1, 31, 16, 10, 0, tzinfo=UTC)
        )
        assert r2.sign_date == date(2026, 2, 1)
        assert r2.day == 2

        # UTC 2026-02-01 15:50 == 上海 2026-02-01 23:50 -> 与上一笔不同 UTC 日但同上海日，拒绝重复
        with pytest.raises(ServiceException) as same_shanghai_day:
            await signin_env.sign_rec_service.create_sign_record(
                user.id, now=datetime(2026, 2, 1, 15, 50, 0, tzinfo=UTC)
            )
        assert same_shanghai_day.value.error_code is ErrorCodeConstants.SIGN_IN_RECORD_TODAY_EXISTS

        # 上海 2026-02-02 -> 第 3 天；上海 2026-02-03 -> 连续第 4 天，按 3 天周期取第 1 天奖励
        r3 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 2, 2, 1, 0, 0, tzinfo=UTC)
        )
        assert r3.day == 3
        assert r3.point == 30
        assert r3.experience == 15
        r4 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 2, 3, 1, 0, 0, tzinfo=UTC)
        )
        assert r4.day == 4
        assert r4.point == 10
        assert r4.experience == 5
        summary_day4 = await signin_env.sign_rec_service.get_sign_in_record_summary(
            user.id, now=datetime(2026, 2, 3, 2, 0, 0, tzinfo=UTC)
        )
        assert summary_day4.continuous_day == 4
        assert summary_day4.total_day == 4
        assert summary_day4.today_sign_in is True

        # 连续第 5 天：按 3 天周期取第 2 天奖励，连续天数持续递增
        r5 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 2, 4, 1, 0, 0, tzinfo=UTC)
        )
        assert r5.day == 5
        assert r5.point == 20
        assert r5.experience == 10

        # 2) 年底跨年（上海 2026-12-31 23:50 -> 2027-01-01 00:10），断签后从第 1 天重新起算
        r_ye1 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 12, 31, 15, 50, 0, tzinfo=UTC)
        )
        assert r_ye1.sign_date == date(2026, 12, 31)
        assert r_ye1.day == 1

        r_ye2 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 12, 31, 16, 10, 0, tzinfo=UTC)
        )
        assert r_ye2.sign_date == date(2027, 1, 1)
        assert r_ye2.day == 2

        # 3) 汇总 VO 保持 3 字段，昨日已签未断签，隔日断签归 0
        summary_today = await signin_env.sign_rec_service.get_sign_in_record_summary(
            user.id, now=datetime(2027, 1, 1, 5, 0, 0, tzinfo=UTC)
        )
        assert summary_today.model_dump(by_alias=False) == {
            "total_day": 7,
            "continuous_day": 2,
            "today_sign_in": True,
        }
        assert summary_today.model_dump() == {
            "totalDay": 7,
            "continuousDay": 2,
            "todaySignIn": True,
        }
        summary_next = await signin_env.sign_rec_service.get_sign_in_record_summary(
            user.id, now=datetime(2027, 1, 2, 5, 0, 0, tzinfo=UTC)
        )
        assert summary_next.model_dump(by_alias=False) == {
            "total_day": 7,
            "continuous_day": 2,
            "today_sign_in": False,
        }
        summary_broken = await signin_env.sign_rec_service.get_sign_in_record_summary(
            user.id, now=datetime(2027, 1, 3, 5, 0, 0, tzinfo=UTC)
        )
        assert summary_broken.model_dump(by_alias=False) == {
            "total_day": 7,
            "continuous_day": 0,
            "today_sign_in": False,
        }


@pytest.mark.unit
async def test_signin_rejects_missing_or_gapped_config_and_preserves_explicit_zero_rewards(
    signin_env,
):
    """无启用规则或缺档时拒绝签到且不落零奖励记录；显式零积分或零经验规则正常结算。"""
    from pydantic import ValidationError

    # 校验整型上界拒绝超 int32 值
    for bad_kwargs in (
        {"day": 2_147_483_648, "point": 10, "experience": 0, "status": StatusEnum.ENABLE.code},
        {"day": 1, "point": 2_147_483_648, "experience": 0, "status": StatusEnum.ENABLE.code},
        {"day": 1, "point": 0, "experience": 2_147_483_648, "status": StatusEnum.ENABLE.code},
    ):
        with pytest.raises(ValidationError):
            MemberSignInConfigSaveReqVO(**bad_kwargs)

    with signin_env.execution():
        user = await signin_env.user_mapper.insert(
            MemberUserDO(nickname="缺档与零奖励会员", point=0, experience=0, tag_ids=[])
        )

        # 1) 无任何启用签到规则 -> 报错 SIGN_IN_CONFIG_NOT_EXISTS，不写入签到记录
        with pytest.raises(ServiceException) as no_cfg_err:
            await signin_env.sign_rec_service.create_sign_record(
                user.id, now=datetime(2026, 7, 1, 4, 0, 0, tzinfo=UTC)
            )
        assert no_cfg_err.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS
        assert await signin_env.sign_rec_mapper.select_count_by_user_id(user.id) == 0

        # 2) 配置第 1 天（显式零积分、正经验）和第 3 天（正积分、显式零经验），故意缺第 2 天
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=1, point=0, experience=15, status=StatusEnum.ENABLE.code
            )
        )
        cfg2_id = await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=2, point=25, experience=0, status=StatusEnum.DISABLE.code
            )
        )
        await signin_env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=3, point=30, experience=0, status=StatusEnum.ENABLE.code
            )
        )

        # 第 1 天显式零积分、正经验：签到成功，不发积分，仅加经验
        d1 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 7, 1, 4, 0, 0, tzinfo=UTC)
        )
        assert d1.day == 1 and d1.point == 0 and d1.experience == 15
        u_after_d1 = await signin_env.user_mapper.select_by_id(user.id)
        assert u_after_d1 is not None and u_after_d1.point == 0 and u_after_d1.experience == 15

        # 第 2 天规则被禁用（缺档）：拒绝签到且不落 0 奖励脏记录
        with pytest.raises(ServiceException) as gap_err:
            await signin_env.sign_rec_service.create_sign_record(
                user.id, now=datetime(2026, 7, 2, 4, 0, 0, tzinfo=UTC)
            )
        assert gap_err.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS
        assert await signin_env.sign_rec_mapper.select_count_by_user_id(user.id) == 1

        # 管理员启用第 2 天规则（显式零经验、正积分）后，第 2 天可正常补签成功
        await signin_env.sign_cfg_service.update_sign_in_config_status(
            cfg2_id, StatusEnum.ENABLE.code
        )
        d2 = await signin_env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 7, 2, 4, 0, 0, tzinfo=UTC)
        )
        assert d2.day == 2 and d2.point == 25 and d2.experience == 0
        u_after_d2 = await signin_env.user_mapper.select_by_id(user.id)
        assert u_after_d2 is not None and u_after_d2.point == 25 and u_after_d2.experience == 15

        # 并发唯一冲突在事务外映射为 SIGN_IN_CONFIG_EXISTS
        orig_tx = signin_env.sign_cfg_service._create_sign_in_config_tx
        signin_env.sign_cfg_service._create_sign_in_config_tx = AsyncMock(
            side_effect=DatabaseException(
                DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_sign_in_config_day"
            )
        )
        try:
            with pytest.raises(ServiceException) as dup_cfg_err:
                await signin_env.sign_cfg_service.create_sign_in_config(
                    MemberSignInConfigSaveReqVO(
                        day=1, point=5, experience=5, status=StatusEnum.ENABLE.code
                    )
                )
            assert dup_cfg_err.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_EXISTS
        finally:
            signin_env.sign_cfg_service._create_sign_in_config_tx = orig_tx


@asynccontextmanager
async def _wire_signin_env_for_url(url: str, monkeypatch, *, checkout):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("signin_real_db_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    def _wire_mapper(cls):
        inst = cls()
        inst.session_provider = database
        inst.paginator = paginator
        return inst

    user_mapper = _wire_mapper(MemberUserMapper)
    config_mapper = _wire_mapper(MemberConfigMapper)
    level_mapper = _wire_mapper(MemberLevelMapper)
    level_record_mapper = _wire_mapper(MemberLevelRecordMapper)
    exp_record_mapper = _wire_mapper(MemberExperienceRecordMapper)
    point_account_mapper = _wire_mapper(MemberPointAccountMapper)
    point_record_mapper = _wire_mapper(MemberPointRecordMapper)
    sign_cfg_mapper = _wire_mapper(MemberSignInConfigMapper)
    sign_rec_mapper = _wire_mapper(MemberSignInRecordMapper)

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    level_record_service = MemberLevelRecordServiceImpl()
    level_record_service.member_level_record_mapper = level_record_mapper
    level_record_service.member_user_mapper = user_mapper

    exp_record_service = MemberExperienceRecordServiceImpl()
    exp_record_service.member_experience_record_mapper = exp_record_mapper
    exp_record_service.member_user_mapper = user_mapper

    segment_service = SimpleNamespace(invalidate_segments_by_fields=AsyncMock(return_value=0))

    level_service = MemberLevelServiceImpl()
    level_service.member_level_mapper = level_mapper
    level_service.member_level_record_service = level_record_service
    level_service.member_experience_record_service = exp_record_service
    level_service.member_user_mapper = user_mapper
    level_service.member_segment_service = segment_service
    level_service.file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    level_service.locks = SimpleNamespace(with_lock=_level_lock)

    point_account_service = MemberPointAccountServiceImpl()
    point_account_service.member_point_account_mapper = point_account_mapper
    point_account_service.member_point_record_mapper = point_record_mapper
    point_account_service.member_user_mapper = user_mapper
    point_account_service.member_config_service = config_service
    point_account_service.member_segment_service = segment_service
    point_account_service.database = database
    point_account_service.date_utils = date_utils

    point_record_service = MemberPointRecordServiceImpl()
    point_record_service.member_point_record_mapper = point_record_mapper
    point_record_service.member_point_account_service = point_account_service
    point_record_service.member_user_mapper = user_mapper

    sign_cfg_service = MemberSignInConfigServiceImpl()
    sign_cfg_service.member_sign_in_config_mapper = sign_cfg_mapper

    sign_rec_service = MemberSignInRecordServiceImpl()
    sign_rec_service.member_sign_in_record_mapper = sign_rec_mapper
    sign_rec_service.member_sign_in_config_service = sign_cfg_service
    sign_rec_service.member_point_record_service = point_record_service
    sign_rec_service.member_level_service = level_service
    sign_rec_service.member_user_mapper = user_mapper
    sign_rec_service.date_utils = date_utils

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-signin-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            user_mapper=user_mapper,
            sign_cfg_service=sign_cfg_service,
            sign_rec_service=sign_rec_service,
            sign_rec_mapper=sign_rec_mapper,
            execution=execution,
        )


async def _run_real_db_signin_suite(env) -> None:
    """在真实数据库上验证签到跨日连续天数、周期映射、缺档拒绝、合法零奖励与并发同日防重。"""
    with env.execution():
        user = await env.user_mapper.insert(
            MemberUserDO(nickname="真库签到会员", point=0, experience=0, tag_ids=[])
        )
        # 无规则拒绝且不落库
        with pytest.raises(ServiceException) as no_cfg:
            await env.sign_rec_service.create_sign_record(
                user.id, now=datetime(2026, 8, 1, 4, 0, 0, tzinfo=UTC)
            )
        assert no_cfg.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS
        assert await env.sign_rec_mapper.select_count_by_user_id(user.id) == 0

        await env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=1, point=0, experience=10, status=StatusEnum.ENABLE.code
            )
        )
        cfg2_id = await env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=2, point=20, experience=0, status=StatusEnum.DISABLE.code
            )
        )
        await env.sign_cfg_service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(
                day=3, point=30, experience=15, status=StatusEnum.ENABLE.code
            )
        )

        # 第 1 天合法零积分；第 2 天缺档拒绝；启用第 2 天后连续第 2/3/4 天
        r1 = await env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 8, 1, 15, 50, 0, tzinfo=UTC)
        )
        assert (
            r1.sign_date == date(2026, 8, 1)
            and r1.day == 1
            and r1.point == 0
            and r1.experience == 10
        )

        with pytest.raises(ServiceException) as gap_err:
            await env.sign_rec_service.create_sign_record(
                user.id, now=datetime(2026, 8, 1, 16, 10, 0, tzinfo=UTC)
            )
        assert gap_err.value.error_code is ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS

        await env.sign_cfg_service.update_sign_in_config_status(cfg2_id, StatusEnum.ENABLE.code)
        r2 = await env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 8, 1, 16, 10, 0, tzinfo=UTC)
        )
        assert (
            r2.sign_date == date(2026, 8, 2)
            and r2.day == 2
            and r2.point == 20
            and r2.experience == 0
        )

        r3 = await env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 8, 3, 2, 0, 0, tzinfo=UTC)
        )
        assert r3.day == 3

        r4 = await env.sign_rec_service.create_sign_record(
            user.id, now=datetime(2026, 8, 4, 2, 0, 0, tzinfo=UTC)
        )
        assert r4.day == 4 and r4.point == 0 and r4.experience == 10

        summary = await env.sign_rec_service.get_sign_in_record_summary(
            user.id, now=datetime(2026, 8, 4, 3, 0, 0, tzinfo=UTC)
        )
        assert summary.continuous_day == 4 and summary.total_day == 4

    # 同日并发防重
    concurrent_now = datetime(2026, 8, 5, 4, 0, 0, tzinfo=UTC)

    async def _dup_attempt() -> str:
        with env.execution():
            try:
                rec = await env.sign_rec_service.create_sign_record(user.id, now=concurrent_now)
                assert rec.day == 5
                return "ok"
            except ServiceException as exc:
                assert exc.error_code is ErrorCodeConstants.SIGN_IN_RECORD_TODAY_EXISTS
                return "dup"

    outcomes = await asyncio.wait_for(
        asyncio.gather(*(_dup_attempt() for _ in range(4))),
        timeout=15.0,
    )
    assert outcomes.count("ok") == 1 and outcomes.count("dup") == 3


_SIGNIN_MODELS = (
    MemberUserDO,
    MemberConfigDO,
    MemberLevelDO,
    MemberLevelRecordDO,
    MemberExperienceRecordDO,
    MemberPointAccountDO,
    MemberPointRecordDO,
    MemberSignInConfigDO,
    MemberSignInRecordDO,
)


@pytest.mark.asyncio
async def test_real_mysql_signin_cross_day_missing_reward_and_explicit_zero(monkeypatch):
    """真 MySQL 验证签到跨日连续天数、缺档拒绝、合法零奖励与并发防重。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_si_",
        purpose="member_signin_real_mysql",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in _SIGNIN_MODELS:
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_signin_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_signin_suite(env)


@pytest.mark.asyncio
async def test_real_postgresql_signin_cross_day_missing_reward_and_explicit_zero(monkeypatch):
    """真 PostgreSQL 验证签到跨日连续天数、缺档拒绝、合法零奖励与并发防重。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_si_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_signin_real_pg:postgresql",
    )
    tables = [model.__table__ for model in _SIGNIN_MODELS]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_signin_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_signin_suite(env)


async def test_update_sign_in_config_writes_zero_points(signin_env):
    with signin_env.execution():
        service = signin_env.sign_cfg_service
        identifier = await service.create_sign_in_config(
            MemberSignInConfigSaveReqVO(day=1, point=5, experience=7, status=1)
        )
        await service.update_sign_in_config(
            MemberSignInConfigSaveReqVO(id=str(identifier), day=1, point=0, experience=2, status=1)
        )
        row = await service.get_sign_in_config(identifier)
        assert (row.point, row.experience) == (0, 2)
