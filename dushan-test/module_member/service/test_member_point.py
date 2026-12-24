from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, contextmanager
from contextvars import Context, ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.dialects.mysql import aiomysql as sa_aiomysql
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import CreateIndex, CreateTable

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    database_checkout,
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
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page.config.page_settings import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from module_member.api.point.dto.member_admin_point_update_req_dto import (
    MemberAdminPointUpdateReqDTO,
)
from module_member.api.point.dto.member_point_operate_req_dto import MemberPointOperateReqDTO
from module_member.api.point.member_point_api_impl import MemberPointApiImpl
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.config.member_config_service_impl import MemberConfigServiceImpl
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)
from module_member.service.point.member_point_record_service_impl import (
    MemberPointRecordServiceImpl,
)


@pytest.fixture
async def point_env(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'point.sqlite').as_posix()}"
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=5)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    models = (MemberUserDO, MemberConfigDO, MemberPointAccountDO, MemberPointRecordDO)
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            for model in models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema.dispose()

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("point_test_exec", default=None)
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
    account_mapper = _wire_mapper(MemberPointAccountMapper)
    record_mapper = _wire_mapper(MemberPointRecordMapper)

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    account_service = MemberPointAccountServiceImpl()
    account_service.member_point_account_mapper = account_mapper
    account_service.member_point_record_mapper = record_mapper
    account_service.member_user_mapper = user_mapper
    account_service.member_config_service = config_service
    account_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )
    account_service.database = database
    account_service.date_utils = date_utils

    record_service = MemberPointRecordServiceImpl()
    record_service.member_point_record_mapper = record_mapper
    record_service.member_point_account_service = account_service
    record_service.member_user_mapper = user_mapper

    point_api = MemberPointApiImpl()
    point_api.member_point_account_service = account_service
    point_api.member_point_record_service = record_service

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
                # BEGIN IMMEDIATE 将 SQLite 写事务串行化，此替身只验证业务规则，不能证明默认连接下的并发守恒。
                dbapi_conn.isolation_level = None
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

            @event.listens_for(entry.engine.sync_engine, "begin")
            def _begin_immediate(conn):
                conn.exec_driver_sql("BEGIN IMMEDIATE")

            # 释放 lifespan.open() 探活阶段预建的空闲连接，确保池内全部连接均经过上述 connect 钩子初始化。
            await entry.engine.dispose()

        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            account_mapper=account_mapper,
            record_mapper=record_mapper,
            config_service=config_service,
            account_service=account_service,
            record_service=record_service,
            point_api=point_api,
            execution=execution,
        )


@pytest.mark.unit
async def test_sqlite_serial_surrogate_prevents_overdraft_and_double_deduction(point_env):
    """积分不会出现负数，同业务键重复扣减只扣一次且同步 member_user.point。"""
    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="积分会员", point=0, experience=0, tag_ids=[])
        )
        # 首次用到积分自动建账户
        await point_env.point_api.add_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="ord-100",
            )
        )
        # 重复加分幂等忽略
        await point_env.point_api.add_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="ord-100",
            )
        )
        acct = await point_env.point_api.get_point_account(user.id)
        assert acct is not None and acct.balance == 100 and acct.total_earned == 100

        # 扣减 60，余额剩 40
        await point_env.point_api.reduce_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=60,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="use-1",
            )
        )
        # 同一 biz_id 再次扣减 60（即使当前余额 40 < 60，也必须幂等返回而非扣成负数或误报错）
        await point_env.point_api.reduce_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=60,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="use-1",
            )
        )
        acct = await point_env.point_api.get_point_account(user.id)
        assert acct is not None and acct.balance == 40 and acct.total_used == 60

        # 新 biz_id 尝试扣减 41 -> 拒绝，余额保持 40 不为负
        with pytest.raises(ServiceException) as err:
            await point_env.point_api.reduce_point(
                MemberPointOperateReqDTO(
                    user_id=user.id,
                    point=41,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="use-over",
                )
            )
        assert err.value.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH

        # 余额 40 时，两笔各扣 30 的请求串行执行，只有一笔能成功。
        async def _try_reduce(biz_id: str) -> bool:
            with point_env.execution():
                try:
                    await point_env.point_api.reduce_point(
                        MemberPointOperateReqDTO(
                            user_id=user.id,
                            point=30,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                            biz_id=biz_id,
                        )
                    )
                    return True
                except ServiceException as exc:
                    assert exc.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH
                    return False

        async with asyncio.timeout(10):
            outcomes = await asyncio.gather(_try_reduce("race-1"), _try_reduce("race-2"))
        assert outcomes.count(True) == 1
        assert outcomes.count(False) == 1

        acct = await point_env.point_api.get_point_account(user.id)
        refreshed_user = await point_env.user_mapper.select_by_id(user.id)
        assert acct is not None and acct.balance == 10
        assert refreshed_user is not None and refreshed_user.point == 10


async def _run_concurrent_reduce_barrier_check(env, monkeypatch) -> None:
    """用事件栅栏精确卡在账户读取与批次核对之间，验证并发扣减不会读到分裂视图而误报 409。"""
    with env.execution():
        user = await env.user_mapper.insert(
            MemberUserDO(nickname="栅栏并发扣减", point=0, experience=0, tag_ids=[])
        )
        await env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="barrier-ord-100",
            )
        )
        await env.account_service.reduce_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=60,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="barrier-use-60",
            )
        )

    first_entered_settle = asyncio.Event()
    second_entered_reduce = asyncio.Event()
    second_read_account = asyncio.Event()
    first_committed = asyncio.Event()
    first_claimed = False
    first_holding_lock = False
    second_read_account_while_first_held_lock = False

    orig_get_account = env.account_service._get_or_create_point_account_for_update
    orig_settle = env.account_service._settle_expired_available_for_user

    async def _wrapped_get_account(uid: int):
        nonlocal second_read_account_while_first_held_lock
        account = await orig_get_account(uid)
        if uid == user.id and first_holding_lock:
            second_read_account_while_first_held_lock = True
            second_read_account.set()
            await asyncio.wait_for(first_committed.wait(), timeout=2.0)
        return account

    async def _wrapped_settle(uid: int, account, now_utc):
        nonlocal first_claimed, first_holding_lock
        if uid == user.id and not first_claimed:
            first_claimed = True
            first_holding_lock = True
            first_entered_settle.set()
            try:
                await asyncio.wait_for(second_entered_reduce.wait(), timeout=2.0)
                try:
                    await asyncio.wait_for(second_read_account.wait(), timeout=0.2)
                except TimeoutError:
                    pass
            finally:
                # 在第一笔提交释放锁前关闭检测标记，避免提交后第二笔合法接锁读取时误触发。
                first_holding_lock = False
        return await orig_settle(uid, account, now_utc)

    monkeypatch.setattr(
        env.account_service, "_get_or_create_point_account_for_update", _wrapped_get_account
    )
    monkeypatch.setattr(env.account_service, "_settle_expired_available_for_user", _wrapped_settle)

    async def _first_reduce() -> bool:
        with env.execution():
            try:
                await env.account_service.reduce_point(
                    MemberPointOperateBO(
                        user_id=user.id,
                        point=30,
                        biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                        biz_id="barrier-race-1",
                    )
                )
                return True
            finally:
                first_entered_settle.set()
                first_committed.set()

    async def _second_reduce() -> bool:
        try:
            await asyncio.wait_for(first_entered_settle.wait(), timeout=2.0)
            second_entered_reduce.set()
            with env.execution():
                try:
                    await env.account_service.reduce_point(
                        MemberPointOperateBO(
                            user_id=user.id,
                            point=30,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                            biz_id="barrier-race-2",
                        )
                    )
                    return True
                except ServiceException as exc:
                    assert exc.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH
                    return False
        finally:
            second_entered_reduce.set()

    outcomes = await asyncio.wait_for(
        asyncio.gather(_first_reduce(), _second_reduce()), timeout=5.0
    )
    assert not second_read_account_while_first_held_lock
    assert outcomes == [True, False]

    with env.execution():
        acct = await env.account_mapper.select_by_user_id(user.id)
        refreshed_user = await env.user_mapper.select_by_id(user.id)
        assert acct is not None and acct.balance == 10
        assert refreshed_user is not None and refreshed_user.point == 10
        await _assert_point_ledger_conservation(env, user.id)


@pytest.mark.unit
async def test_sqlite_serial_surrogate_reports_insufficient_points_after_first_debit(
    point_env, monkeypatch
):
    """第二笔扣减应报余额不足，不能误报账本不平。"""
    await _run_concurrent_reduce_barrier_check(point_env, monkeypatch)


async def _assert_point_ledger_conservation(env, user_id: int) -> None:
    """核对积分账户、会员余额镜像、各批次剩余/冻结额与全量流水逐笔守恒。"""
    acct = await env.account_mapper.select_by_user_id(user_id)
    user = await env.user_mapper.select_by_id(user_id)
    records = await env.record_mapper.select_list(MemberPointRecordDO.user_id == user_id)
    assert acct is not None
    assert user is not None
    assert user.point == acct.balance
    assert acct.total_earned == acct.balance + acct.frozen + acct.total_used + acct.total_expired

    add_records = [r for r in records if r.action == MemberPointActionEnum.ADD.code]
    reduce_records = [r for r in records if r.action == MemberPointActionEnum.REDUCE.code]
    expire_records = [r for r in records if r.action == MemberPointActionEnum.EXPIRE.code]
    freeze_records = [r for r in records if r.action == MemberPointActionEnum.FREEZE.code]
    unfreeze_records = [r for r in records if r.action == MemberPointActionEnum.UNFREEZE.code]

    assert sum(r.remaining_point for r in add_records) == acct.balance
    assert sum(r.frozen_point for r in add_records) == acct.frozen
    assert sum(r.point for r in add_records) == acct.total_earned
    assert sum(-r.point for r in reduce_records) == acct.total_used
    assert sum(-r.point for r in expire_records) == acct.total_expired
    assert (
        sum(-r.point for r in freeze_records) - sum(r.point for r in unfreeze_records)
        == acct.frozen
    )
    assert sum(r.point for r in records) == acct.balance


@pytest.mark.unit
async def test_admin_point_update_with_stable_biz_id_and_fifo_deduction(point_env):
    """管理员按独立稳定业务键多次调账不冲突，且积分扣减按过期时间 FIFO 消费 remaining_point。"""
    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="调账会员", point=0, experience=0, tag_ids=[])
        )
        await point_env.record_service.create_admin_point_record(
            user.id, change_point=50, biz_id="admin-adj-1", operator_id=999
        )
        await point_env.record_service.create_admin_point_record(
            user.id, 30, "admin-adj-2", operator_id=999
        )
        await point_env.record_service.create_admin_point_record(
            user.id, -20, "admin-adj-3", operator_id=999
        )
        acct = await point_env.point_api.get_point_account(user.id)
        refreshed_user = await point_env.user_mapper.select_by_id(user.id)
        assert acct is not None and acct.balance == 60
        assert refreshed_user is not None and refreshed_user.point == 60
        await _assert_point_ledger_conservation(point_env, user.id)

        # 验证 FIFO：最快过期的批次先扣，永不过期的后扣
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=True,
                point_trade_deduct_unit_price=1,
                point_trade_deduct_max_price=100,
                point_trade_give_point=1,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=5,
            )
        )
        now = datetime.now(UTC)
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=40,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="fifo-soon",
            ),
            now=now,
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="fifo-later",
            ),
            now=now + timedelta(days=10),
        )
        # 扣 45：先耗尽 fifo-soon(40)，再扣 fifo-later(5) 剩 45，永不过期的旧记录不动
        await point_env.account_service.reduce_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=45,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="fifo-deduct",
            ),
            now=now,
        )
        soon = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "fifo-soon", MemberPointActionEnum.ADD.code
        )
        later = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "fifo-later", MemberPointActionEnum.ADD.code
        )
        assert soon is not None and soon.remaining_point == 0
        assert later is not None and later.remaining_point == 45
        await _assert_point_ledger_conservation(point_env, user.id)


@pytest.mark.unit
async def test_sqlite_serial_surrogate_creates_one_account_and_limits_freezing(point_env):
    """两笔入账只建一个账户，冻结和解冻都受余额约束。"""
    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="首次建户", point=0, experience=0, tag_ids=[])
        )

    async def _add(biz_id: str) -> None:
        with point_env.execution():
            await point_env.point_api.add_point(
                MemberPointOperateReqDTO(
                    user_id=user.id,
                    point=25,
                    biz_type=MemberPointBizTypeEnum.SIGN.code,
                    biz_id=biz_id,
                )
            )

    async with asyncio.timeout(10):
        await asyncio.gather(_add("init-1"), _add("init-2"))

    with point_env.execution():
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and acct.balance == 50 and acct.version >= 2

        await point_env.point_api.freeze_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=20,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="frz-1",
            )
        )
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and acct.balance == 30 and acct.frozen == 20

        with pytest.raises(ServiceException) as err_frozen:
            await point_env.point_api.unfreeze_point(
                MemberPointOperateReqDTO(
                    user_id=user.id,
                    point=25,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                    biz_id="unfrz-over",
                )
            )
        assert err_frozen.value.error_code is ErrorCodeConstants.USER_POINT_FROZEN_NOT_ENOUGH

        await point_env.point_api.unfreeze_point(
            MemberPointOperateReqDTO(
                user_id=user.id,
                point=20,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="unfrz-1",
            )
        )
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and acct.balance == 50 and acct.frozen == 0
        await _assert_point_ledger_conservation(point_env, user.id)


@pytest.mark.unit
async def test_expired_points_cannot_be_spent_before_job_and_replenish_stays_intact(point_env):
    """延迟清算场景下到期批次不可被扣减或冻结，补入新批次后仅消费未到期批次且账本逐笔守恒。"""
    with point_env.execution():
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="延迟清算会员", point=0, experience=0, tag_ids=[])
        )
        day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
        day3 = day0 + timedelta(days=3)

        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=10,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="old-batch",
            ),
            now=day0,
        )

        # 未跑过期任务前尝试在到期日后扣减/冻结旧批次 -> 锁内先结清到期项后拒绝
        with pytest.raises(ServiceException) as err_reduce:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=10,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="spend-expired",
                ),
                now=day3,
            )
        assert err_reduce.value.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH

        with pytest.raises(ServiceException) as err_freeze:
            await point_env.account_service.freeze_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=5,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="freeze-expired",
                ),
                now=day3,
            )
        assert err_freeze.value.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH

        # 延迟清算后补入 10 积分（有效至 day4），超额扣 15 拒绝，扣 10 精确结清旧批次并扣新批次
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=10,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="new-batch",
            ),
            now=day3,
        )
        with pytest.raises(ServiceException) as err_over:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=15,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="spend-too-much",
                ),
                now=day3,
            )
        assert err_over.value.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH

        await point_env.account_service.reduce_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=10,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="spend-valid-only",
            ),
            now=day3,
        )
        old_batch = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "old-batch", MemberPointActionEnum.ADD.code
        )
        new_batch = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "new-batch", MemberPointActionEnum.ADD.code
        )
        assert old_batch is not None and old_batch.remaining_point == 0
        assert new_batch is not None and new_batch.remaining_point == 0

        # 随后过期任务执行不得重复扣减
        assert await point_env.account_service.expire_point_records(now=day3) == (0, 0)
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None
        assert (acct.balance, acct.total_used, acct.total_expired) == (0, 10, 10)
        await _assert_point_ledger_conservation(point_env, user.id)


@pytest.mark.unit
async def test_freeze_preserves_expiry_and_cross_day_partial_unfreeze_expires_stale_slices(
    point_env,
):
    """冻结保持来源批次原到期日，跨期部分解冻仅返还未到期切片、过期切片转过期且流水守恒。"""
    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="冻解跨期会员", point=0, experience=0, tag_ids=[])
        )
        day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
        day3 = day0 + timedelta(days=3)
        day8 = day0 + timedelta(days=8)

        # 批次 A：60 积分，固定 1 天过期（上海 2026-03-02 23:59:59 到期）
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=60,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="batch-soon",
            ),
            now=day0,
        )

        # 批次 B：40 积分，固定 5 天过期（上海 2026-03-06 23:59:59 到期）
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=5,
            )
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=40,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="batch-later",
            ),
            now=day0,
        )

        # 第 0 天冻结 80：FIFO 锁定批次 A 全量 60 + 批次 B 的 20
        await point_env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=80,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="order-frz-1",
            ),
            now=day0,
        )
        soon = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "batch-soon", MemberPointActionEnum.ADD.code
        )
        later = await point_env.record_mapper.select_by_biz_key(
            user.id,
            MemberPointBizTypeEnum.ORDER_GIVE.code,
            "batch-later",
            MemberPointActionEnum.ADD.code,
        )
        assert soon is not None and (soon.remaining_point, soon.frozen_point) == (0, 60)
        assert later is not None and (later.remaining_point, later.frozen_point) == (20, 20)
        await _assert_point_ledger_conservation(point_env, user.id)

        # 第 3 天（批次 A 已到期、批次 B 未到期）部分解冻 70：
        # 60 来自过期批次 A -> 转过期不回可用余额；10 来自未过期批次 B -> 返还可用余额并保持原到期日
        await point_env.account_service.unfreeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=70,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="order-unfrz-part",
            ),
            now=day3,
        )
        # 同键同额重放幂等
        await point_env.account_service.unfreeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=70,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="order-unfrz-part",
            ),
            now=day3,
        )
        soon = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "batch-soon", MemberPointActionEnum.ADD.code
        )
        later = await point_env.record_mapper.select_by_biz_key(
            user.id,
            MemberPointBizTypeEnum.ORDER_GIVE.code,
            "batch-later",
            MemberPointActionEnum.ADD.code,
        )
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert soon is not None and (soon.remaining_point, soon.frozen_point) == (0, 0)
        assert later is not None and (later.remaining_point, later.frozen_point) == (30, 10)
        assert acct is not None
        assert (acct.balance, acct.frozen, acct.total_expired, acct.total_earned) == (
            30,
            10,
            60,
            100,
        )
        await _assert_point_ledger_conservation(point_env, user.id)

        # 第 8 天（批次 B 也已到期）：过期任务清理可用 30，随后解冻剩余 10 同样转过期不返还余额
        assert await point_env.account_service.expire_point_records(now=day8) == (1, 30)
        await point_env.account_service.unfreeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=10,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="order-unfrz-rest",
            ),
            now=day8,
        )
        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None
        assert (acct.balance, acct.frozen, acct.total_expired) == (0, 0, 100)
        await _assert_point_ledger_conservation(point_env, user.id)


@pytest.mark.unit
async def test_point_idempotency_payload_binding_opposite_direction_and_unique_violation_recheck(
    point_env, monkeypatch
):
    """同键同载荷幂等重放，同键异额、同键反向、管理员跨会员复用与无对应流水唯一冲突均拒绝。"""
    with point_env.execution():
        user_a = await point_env.user_mapper.insert(
            MemberUserDO(nickname="调账甲", point=0, experience=0, tag_ids=[])
        )
        user_b = await point_env.user_mapper.insert(
            MemberUserDO(nickname="调账乙", point=0, experience=0, tag_ids=[])
        )

        # 管理员调账：同键同额重放幂等，查账返回已落账
        await point_env.record_service.create_admin_point_record(user_a.id, 50, "adj-same-key", 901)
        await point_env.record_service.create_admin_point_record(user_a.id, 50, "adj-same-key", 901)
        settled = await point_env.record_service.get_admin_point_adjustment(
            user_a.id, "adj-same-key"
        )
        assert settled is not None and settled.point == 50 and settled.total_point == 50
        assert (
            await point_env.record_service.get_admin_point_adjustment(user_a.id, "adj-missing")
            is None
        )

        # 同键异额拒绝
        with pytest.raises(ServiceException) as err_diff_amt:
            await point_env.record_service.create_admin_point_record(
                user_a.id, 30, "adj-same-key", 901
            )
        assert err_diff_amt.value.error_code is GlobalErrorCodeConstants.CONFLICT

        # 同键反向（+50 改 -50）拒绝
        with pytest.raises(ServiceException) as err_reverse:
            await point_env.record_service.create_admin_point_record(
                user_a.id, -50, "adj-same-key", 901
            )
        assert err_reverse.value.error_code is GlobalErrorCodeConstants.CONFLICT

        # 管理员同键跨会员复用拒绝，跨会员查账同样报冲突
        with pytest.raises(ServiceException) as err_other_user:
            await point_env.record_service.create_admin_point_record(
                user_b.id, 50, "adj-same-key", 901
            )
        assert err_other_user.value.error_code is GlobalErrorCodeConstants.CONFLICT
        with pytest.raises(ServiceException) as err_lookup_other:
            await point_env.record_service.get_admin_point_adjustment(user_b.id, "adj-same-key")
        assert err_lookup_other.value.error_code is GlobalErrorCodeConstants.CONFLICT

        # 普通业务键同键反向与冻解异额同样拒绝
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user_a.id,
                point=20,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="ord-dir-1",
            )
        )
        with pytest.raises(ServiceException) as err_non_admin_reverse:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user_a.id,
                    point=20,
                    biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                    biz_id="ord-dir-1",
                )
            )
        assert err_non_admin_reverse.value.error_code is GlobalErrorCodeConstants.CONFLICT

        await point_env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=user_a.id,
                point=10,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="ord-frz-check",
            )
        )
        with pytest.raises(ServiceException) as err_frz_diff:
            await point_env.account_service.freeze_point(
                MemberPointOperateBO(
                    user_id=user_a.id,
                    point=15,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="ord-frz-check",
                )
            )
        assert err_frz_diff.value.error_code is GlobalErrorCodeConstants.CONFLICT

        # 模拟并发唯一键冲突分支：同载荷幂等、异载荷报冲突、无对应流水重抛原 DatabaseException
        unique_err = DatabaseException(DatabaseErrorCodes.UNIQUE_VIOLATION, msg="duplicate key")
        monkeypatch.setattr(
            point_env.account_service,
            "_add_point_tx",
            AsyncMock(side_effect=unique_err),
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user_a.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.ADMIN.code,
                biz_id="adj-same-key",
            )
        )
        with pytest.raises(ServiceException) as err_uv_conflict:
            await point_env.account_service.add_point(
                MemberPointOperateBO(
                    user_id=user_a.id,
                    point=99,
                    biz_type=MemberPointBizTypeEnum.ADMIN.code,
                    biz_id="adj-same-key",
                )
            )
        assert err_uv_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT

        with pytest.raises(DatabaseException) as err_uv_missing:
            await point_env.account_service.add_point(
                MemberPointOperateBO(
                    user_id=user_a.id,
                    point=10,
                    biz_type=MemberPointBizTypeEnum.ADMIN.code,
                    biz_id="adj-nonexistent-key",
                )
            )
        assert err_uv_missing.value is unique_err
        await _assert_point_ledger_conservation(point_env, user_a.id)


@pytest.mark.unit
async def test_point_ledger_imbalance_zero_delta_and_invalid_expire_config_fail_fast(point_env):
    """零变动、非法过期配置与账本不平在写账前直接失败并回滚，绝不静默跳过或截断。"""
    dates = point_env.account_service.date_utils
    now = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    assert (
        MemberPointAccountServiceImpl.calculate_expire_time(
            now, dates, MemberPointExpireTypeEnum.NEVER.code, 0
        )
        is None
    )
    for bad_type, bad_value in (
        (MemberPointExpireTypeEnum.FIXED_DAYS.code, 0),
        (MemberPointExpireTypeEnum.FIXED_DAYS.code, -5),
        (MemberPointExpireTypeEnum.FIXED_DAYS.code, 10_000_000),
        (MemberPointExpireTypeEnum.FIXED_MONTHS.code, 0),
        (MemberPointExpireTypeEnum.FIXED_MONTHS.code, -1),
        (MemberPointExpireTypeEnum.FIXED_MONTHS.code, 10_000_000),
        (99, 10),
    ):
        with pytest.raises(ConfigurationException):
            MemberPointAccountServiceImpl.calculate_expire_time(now, dates, bad_type, bad_value)

    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="异常校验员", point=0, experience=0, tag_ids=[])
        )
        with pytest.raises(IllegalArgumentException):
            await point_env.record_service.create_point_record(
                user.id, 0, MemberPointBizTypeEnum.SIGN, "zero-1"
            )
        with pytest.raises(IllegalArgumentException):
            await point_env.record_service.create_admin_point_record(user.id, 0, "admin-zero")
        with pytest.raises(IllegalArgumentException):
            await point_env.record_service.create_admin_point_record(user.id, 10, "   ")

        # 构造账户余额大于可用批次之和的账本不平 -> 扣减报冲突并完整回滚
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
        day3 = day0 + timedelta(days=3)
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="imbal-1",
            ),
            now=day0,
        )
        batch = await point_env.record_mapper.select_by_biz_key(
            user.id, MemberPointBizTypeEnum.SIGN.code, "imbal-1", MemberPointActionEnum.ADD.code
        )
        assert batch is not None
        # 故意把账户余额改小（20 < 待过期 30）-> 过期任务拒绝截断并回滚 remaining_point
        await point_env.account_mapper.update_by_condition(
            {"balance": 20}, MemberPointAccountDO.user_id == user.id
        )
        with pytest.raises(ServiceException) as err_exp_imbal:
            await point_env.account_service.expire_point_records(now=day3)
        assert err_exp_imbal.value.error_code is GlobalErrorCodeConstants.CONFLICT
        batch_after = await point_env.record_mapper.select_by_id(batch.id)
        assert batch_after is not None and batch_after.remaining_point == 30

        # 故意把账户余额改大（40 > 批次剩余 30）-> 扣 35 批次核销不平报冲突并回滚
        await point_env.account_mapper.update_by_condition(
            {"balance": 40}, MemberPointAccountDO.user_id == user.id
        )
        with pytest.raises(ServiceException) as err_reduce_imbal:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=35,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="imbal-reduce",
                ),
                now=day0,
            )
        assert err_reduce_imbal.value.error_code is GlobalErrorCodeConstants.CONFLICT
        acct_after = await point_env.account_mapper.select_by_user_id(user.id)
        batch_after2 = await point_env.record_mapper.select_by_id(batch.id)
        assert acct_after is not None and acct_after.balance == 40
        assert batch_after2 is not None and batch_after2.remaining_point == 30


@pytest.mark.unit
async def test_point_api_admin_update_contract_and_idempotency(point_env):
    """验证跨模块 MemberPointApi.update_user_point_by_admin 校验、业务键透传与幂等冲突。"""
    for bad_payload in (
        {"user_id": 1, "point": 10},
        {"user_id": 1, "point": 10, "biz_id": "   "},
        {"user_id": 1, "point": 0, "biz_id": "api-adj-zero"},
        {"user_id": 1, "point": True, "biz_id": "api-adj-bool-pt"},
        {"user_id": True, "point": 10, "biz_id": "api-adj-bool-uid"},
        {"user_id": 1, "point": 10, "biz_id": "api-adj-bool-op", "operator_id": True},
        {"user_id": 1, "point": 2_147_483_648, "biz_id": "api-adj-max"},
        {"user_id": 1, "point": -2_147_483_648, "biz_id": "api-adj-min"},
    ):
        with pytest.raises(ValidationError):
            MemberAdminPointUpdateReqDTO.model_validate(bad_payload)

    for bad_operate_payload in (
        {"user_id": 1, "point": 0, "biz_type": 1, "biz_id": "op-zero"},
        {"user_id": 1, "point": 2_147_483_648, "biz_type": 1, "biz_id": "op-max"},
        {"user_id": 1, "point": True, "biz_type": 1, "biz_id": "op-bool-pt"},
        {"user_id": True, "point": 10, "biz_type": 1, "biz_id": "op-bool-uid"},
        {"user_id": 1, "point": 10, "biz_type": True, "biz_id": "op-bool-type"},
        {"user_id": 1, "point": 10, "biz_type": 1, "biz_id": "   "},
    ):
        with pytest.raises(ValidationError):
            MemberPointOperateReqDTO.model_validate(bad_operate_payload)
    trimmed_op = MemberPointOperateReqDTO(user_id=1, point=10, biz_type=1, biz_id="  op-1  ")
    assert trimmed_op.biz_id == "op-1"

    with point_env.execution():
        user = await point_env.user_mapper.insert(
            MemberUserDO(nickname="跨模块调账会员", point=0, experience=0, tag_ids=[])
        )
        req = MemberAdminPointUpdateReqDTO(
            user_id=user.id, point=45, biz_id="  api-adj-1  ", operator_id=9
        )
        assert req.biz_id == "api-adj-1"

        await point_env.point_api.update_user_point_by_admin(req)
        await point_env.point_api.update_user_point_by_admin(req)

        acct = await point_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and acct.balance == 45
        settled = await point_env.record_service.get_admin_point_adjustment(user.id, "api-adj-1")
        assert settled is not None
        assert settled.biz_id == "api-adj-1"
        assert settled.point == 45
        assert settled.description == "管理员(9)修改 45 积分"

        with pytest.raises(ServiceException) as conflict:
            await point_env.point_api.update_user_point_by_admin(
                MemberAdminPointUpdateReqDTO(
                    user_id=user.id, point=30, biz_id="api-adj-1", operator_id=9
                )
            )
        assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT


@asynccontextmanager
async def _wire_point_env_for_url(url: str, monkeypatch, *, checkout):
    """在指定真实数据库 URL 上装配积分服务运行环境，用于 MySQL/PostgreSQL 实库守恒验证。"""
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
    execution_var: ContextVar = ContextVar("point_real_db_exec", default=None)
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
    account_mapper = _wire_mapper(MemberPointAccountMapper)
    record_mapper = _wire_mapper(MemberPointRecordMapper)

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    account_service = MemberPointAccountServiceImpl()
    account_service.member_point_account_mapper = account_mapper
    account_service.member_point_record_mapper = record_mapper
    account_service.member_user_mapper = user_mapper
    account_service.member_config_service = config_service
    account_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )
    account_service.database = database
    account_service.date_utils = date_utils

    record_service = MemberPointRecordServiceImpl()
    record_service.member_point_record_mapper = record_mapper
    record_service.member_point_account_service = account_service
    record_service.member_user_mapper = user_mapper

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            account_mapper=account_mapper,
            record_mapper=record_mapper,
            config_service=config_service,
            account_service=account_service,
            record_service=record_service,
            execution=execution,
        )


async def _run_real_db_point_conservation_suite(env) -> None:
    """在真实数据库上验证并发双写、跨日冻解、超额扣、同键反向与断响应重送的逐笔守恒。"""
    day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)

    with env.execution():
        await env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        user = await env.user_mapper.insert(
            MemberUserDO(nickname="真库积分守恒", point=0, experience=0, tag_ids=[])
        )

    # 1. 并发同键双写（断响应重送模拟）：仅入账一次
    async def _dual_admin_add() -> None:
        with env.execution():
            await env.record_service.create_admin_point_record(user.id, 100, "real-admin-key-1", 1)

    await asyncio.gather(_dual_admin_add(), _dual_admin_add())

    with env.execution():
        acct = await env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and acct.balance == 100
        settled = await env.record_service.get_admin_point_adjustment(user.id, "real-admin-key-1")
        assert settled is not None and settled.point == 100

    # 2. 并发同键反向：一笔成功或原键已存在时反向必报冲突
    async def _try_reverse(point: int) -> str:
        with env.execution():
            try:
                await env.record_service.create_admin_point_record(
                    user.id, point, "real-admin-reverse", 1
                )
                return "ok"
            except ServiceException as exc:
                assert exc.error_code is GlobalErrorCodeConstants.CONFLICT
                return "conflict"

    reverse_outcomes = await asyncio.gather(_try_reverse(20), _try_reverse(-20))
    assert reverse_outcomes.count("ok") == 1
    assert reverse_outcomes.count("conflict") == 1

    # 2b. 双会员并发竞争同一管理员 biz_id：直接压测全局唯一约束冲突与回查路径
    with env.execution():
        peer_a = await env.user_mapper.insert(
            MemberUserDO(nickname="跨会员竞争A", point=0, experience=0, tag_ids=[])
        )
        peer_b = await env.user_mapper.insert(
            MemberUserDO(nickname="跨会员竞争B", point=0, experience=0, tag_ids=[])
        )

    async def _try_cross_user_admin_biz(target_user_id: int) -> tuple[int, str]:
        with env.execution():
            try:
                await env.record_service.create_admin_point_record(
                    target_user_id, 25, "real-admin-cross-user-race", 1
                )
                return target_user_id, "ok"
            except ServiceException as exc:
                assert exc.error_code is GlobalErrorCodeConstants.CONFLICT
                return target_user_id, "conflict"

    cross_user_outcomes = await asyncio.gather(
        _try_cross_user_admin_biz(peer_a.id),
        _try_cross_user_admin_biz(peer_b.id),
    )
    winners = [uid for uid, status in cross_user_outcomes if status == "ok"]
    losers = [uid for uid, status in cross_user_outcomes if status == "conflict"]
    assert len(winners) == 1 and len(losers) == 1
    with env.execution():
        winner_acct = await env.account_mapper.select_by_user_id(winners[0])
        loser_acct = await env.account_mapper.select_by_user_id(losers[0])
        assert winner_acct is not None and winner_acct.balance == 25
        assert loser_acct is None or loser_acct.balance == 0
        with pytest.raises(ServiceException) as cross_err:
            await env.record_service.get_admin_point_adjustment(
                losers[0], "real-admin-cross-user-race"
            )
        assert cross_err.value.error_code is GlobalErrorCodeConstants.CONFLICT
        await _assert_point_ledger_conservation(env, winners[0])
        if loser_acct is not None:
            await _assert_point_ledger_conservation(env, losers[0])

    # 3. 并发超额扣减竞争：余额不足的一路必须失败，余额绝不为负
    with env.execution():
        current_acct = await env.account_mapper.select_by_user_id(user.id)
        assert current_acct is not None
        half_plus = current_acct.balance // 2 + 5

    async def _try_over_deduct(biz_id: str) -> bool:
        with env.execution():
            try:
                await env.account_service.reduce_point(
                    MemberPointOperateBO(
                        user_id=user.id,
                        point=half_plus,
                        biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                        biz_id=biz_id,
                    )
                )
                return True
            except ServiceException as exc:
                assert exc.error_code is ErrorCodeConstants.USER_POINT_NOT_ENOUGH
                return False

    deduct_outcomes = await asyncio.gather(
        _try_over_deduct("real-over-1"), _try_over_deduct("real-over-2")
    )
    assert deduct_outcomes.count(True) == 1
    assert deduct_outcomes.count(False) == 1

    with env.execution():
        await _assert_point_ledger_conservation(env, user.id)

    # 4. 跨日冻结与部分解冻（独立会员与显式时间轴，不受宿主机时钟影响）
    with env.execution():
        cross_user = await env.user_mapper.insert(
            MemberUserDO(nickname="真库跨日冻解", point=0, experience=0, tag_ids=[])
        )
        await env.account_service.add_point(
            MemberPointOperateBO(
                user_id=cross_user.id,
                point=40,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="real-cross-day-batch",
            ),
            now=day0,
        )
        await env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=cross_user.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="real-cross-day-frz",
            ),
            now=day0,
        )
        await env.account_service.unfreeze_point(
            MemberPointOperateBO(
                user_id=cross_user.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="real-cross-day-unfrz",
            ),
            now=day3,
        )
        cross_acct = await env.account_mapper.select_by_user_id(cross_user.id)
        assert cross_acct is not None
        assert (cross_acct.balance, cross_acct.frozen, cross_acct.total_expired) == (0, 0, 40)
        await _assert_point_ledger_conservation(env, cross_user.id)


@pytest.mark.unit
def test_pg_search_path_commits_only_after_ownership_check(monkeypatch):
    from sqlalchemy import create_engine

    from fixtures import resource_ownership

    target = {
        "name": "postgresql",
        "url": "postgresql+asyncpg://localhost/example",
        "run_id": "run_example",
        "instance_id": "instance-a",
    }
    checkout = database_checkout(target, schema="member_pt_pg_1")
    engine = create_engine("sqlite://")
    events = []
    monkeypatch.setattr(
        resource_ownership, "verify_live_database", lambda *args, **kw: events.append("verify")
    )
    for operation in ("commit", "rollback", "checkin"):
        event.listen(engine, operation, lambda *args, op=operation: events.append(op))
    fail = False

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def search_path(conn, cursor, statement, parameters, context, many):
        events.append(statement)
        if fail:
            raise RuntimeError("boom")
        return "SELECT 1", ()

    event.listen(engine, "engine_connect", checkout)
    try:
        with engine.connect():
            assert events == ["verify", 'SET search_path TO "member_pt_pg_1"', "commit"]
        events.clear()
        fail = True
        with pytest.raises(RuntimeError, match="boom"):
            engine.connect()
        assert events == ["verify", 'SET search_path TO "member_pt_pg_1"', "rollback", "checkin"]
    finally:
        engine.dispose()


@pytest.mark.unit
async def test_mysql_dialect_point_ddl_and_locking_statements_avoid_gap_lock_deadlock(
    point_env, monkeypatch
):
    """离线验证 MySQL 8.4 表结构与积分全路径语句编译正确，且锁行不触发 InnoDB 间隙锁死锁。"""
    mysql_dialect = sa_aiomysql.dialect()

    # 1. 验证 MySQL 8.4 建表与索引 DDL 编译及关键生成列/约束语义
    ddl_by_table: dict[str, str] = {}
    indexes_by_table: dict[str, list[str]] = {}
    for model in (
        MemberUserDO,
        MemberConfigDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberExperienceRecordDO,
    ):
        table = model.__table__
        ddl_by_table[table.name] = str(CreateTable(table).compile(dialect=mysql_dialect))
        indexes_by_table[table.name] = [
            str(CreateIndex(idx).compile(dialect=mysql_dialect)) for idx in table.indexes
        ]

    acct_ddl = ddl_by_table["member_point_account"]
    assert "ENGINE=InnoDB" in acct_ddl
    assert "GENERATED ALWAYS AS (CASE WHEN (deleted = false) THEN 1 ELSE NULL END)" in acct_ddl
    assert "CONSTRAINT uq_member_point_acct_user UNIQUE (user_id, active_key)" in acct_ddl

    rec_ddl = ddl_by_table["member_point_record"]
    assert "frozen_point INTEGER NOT NULL" in rec_ddl
    assert "balance_op_active_key SMALLINT GENERATED ALWAYS AS" in rec_ddl
    assert "admin_biz_active_key SMALLINT GENERATED ALWAYS AS" in rec_ddl
    assert (
        "CONSTRAINT uq_member_point_rec_balance_op UNIQUE (user_id, biz_type, biz_id, balance_op_active_key)"
        in rec_ddl
    )
    assert (
        "CONSTRAINT uq_member_point_rec_admin_biz UNIQUE (biz_id, admin_biz_active_key)" in rec_ddl
    )
    assert any(
        "CREATE INDEX ix_member_point_rec_frozen ON member_point_record (user_id, action, frozen_point)"
        in idx_sql
        for idx_sql in indexes_by_table["member_point_record"]
    )
    assert (
        "CONSTRAINT uq_member_exp_rec_biz UNIQUE (user_id, biz_type, biz_id, active_key)"
        in ddl_by_table["member_experience_record"]
    )

    # 2. 捕获积分首笔懒建户、二次入账、扣减、冻结、解冻、过期与保存点唯一冲突回退全路径 SQL，
    #    用 MySQL aiomysql 方言重新编译并校验锁粒度，防 REPEATABLE READ 间隙锁死锁。
    compiled_mysql_sql: list[str] = []

    def _capture_stmt(_conn, clauseelement, _multiparams, _params, _execution_options):
        if hasattr(clauseelement, "compile"):
            sql = str(clauseelement.compile(dialect=mysql_dialect))
            assert "RETURNING" not in sql.upper(), f"MySQL 不支持 RETURNING：{sql}"
            compiled_mysql_sql.append(sql)

    sync_engines = [
        entry.engine.sync_engine for entry in point_env.database._registry.entries.values()
    ]
    for eng in sync_engines:
        event.listen(eng, "before_execute", _capture_stmt)

    day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)
    try:
        with point_env.execution():
            await point_env.config_service.save_config(
                MemberConfigSaveReqVO(
                    point_trade_deduct_enable=False,
                    point_trade_deduct_unit_price=0,
                    point_trade_deduct_max_price=0,
                    point_trade_give_point=0,
                    point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                    point_expire_value=1,
                )
            )
            user = await point_env.user_mapper.insert(
                MemberUserDO(nickname="MySQL语句审计", point=0, experience=0, tag_ids=[])
            )

            # 2a. 首笔懒建户入账：在 INSERT INTO member_point_account 之前严禁对其加 FOR UPDATE（防空读间隙锁）
            compiled_mysql_sql.clear()
            await point_env.record_service.create_admin_point_record(
                user.id, 100, "mysql-audit-1", 1
            )
            insert_acct_indices = [
                i
                for i, sql in enumerate(compiled_mysql_sql)
                if sql.startswith("INSERT INTO member_point_account ")
            ]
            assert len(insert_acct_indices) == 1
            pre_insert_acct_locks = [
                sql
                for sql in compiled_mysql_sql[: insert_acct_indices[0]]
                if "FROM member_point_account" in sql and "FOR UPDATE" in sql
            ]
            assert pre_insert_acct_locks == [], (
                f"首笔懒建户前不得对 member_point_account 加 FOR UPDATE，否则 MySQL 并发建户产生间隙锁死锁：{pre_insert_acct_locks}"
            )

            # 2b. 已有账户场景的二次入账、扣减、冻结、解冻、过期与保存点唯一冲突回退
            await point_env.account_service.add_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=40,
                    biz_type=MemberPointBizTypeEnum.SIGN.code,
                    biz_id="mysql-audit-2",
                ),
                now=day0,
            )
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=20,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="mysql-audit-red",
                ),
                now=day0,
            )
            await point_env.account_service.freeze_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=15,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="mysql-audit-frz",
                ),
                now=day0,
            )
            await point_env.account_service.unfreeze_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=15,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                    biz_id="mysql-audit-unfrz",
                ),
                now=day3,
            )
            await point_env.account_service.add_point(
                MemberPointOperateBO(
                    user_id=user.id,
                    point=12,
                    biz_type=MemberPointBizTypeEnum.SIGN.code,
                    biz_id="mysql-audit-expire-job",
                ),
                now=day0,
            )
            assert await point_env.account_service.expire_point_records(
                now=day3, batch_size=10
            ) == (1, 12)

            # 2c. 模拟外层旧快照 miss 导致保存点插入撞 UNIQUE_VIOLATION 后，按完整唯一键回退锁行
            real_select_by_user_id = point_env.account_mapper.select_by_user_id
            miss_once = True

            async def _stale_snapshot_once(uid: int):
                nonlocal miss_once
                if miss_once and uid == user.id:
                    miss_once = False
                    return None
                return await real_select_by_user_id(uid)

            monkeypatch.setattr(point_env.account_mapper, "select_by_user_id", _stale_snapshot_once)
            await point_env.record_service.create_admin_point_record(
                user.id, 10, "mysql-audit-stale-snapshot", 1
            )
    finally:
        for eng in sync_engines:
            event.remove(eng, "before_execute", _capture_stmt)

    # 3. 核查全部已执行的锁行与更新语句，确保绝不退化为二级索引前缀/范围间隙锁
    acct_lock_or_update = [
        sql
        for sql in compiled_mysql_sql
        if (
            ("FROM member_point_account" in sql and "FOR UPDATE" in sql)
            or sql.startswith("UPDATE member_point_account ")
        )
    ]
    assert acct_lock_or_update
    for sql in acct_lock_or_update:
        uses_pk = "member_point_account.id = %s" in sql
        uses_full_unique = (
            "member_point_account.user_id = %s" in sql
            and "member_point_account.active_key = %s" in sql
        )
        assert uses_pk or uses_full_unique, (
            f"member_point_account 锁行/更新未走主键或完整唯一键，MySQL 会产生间隙锁：{sql}"
        )

    rec_locks = [
        sql
        for sql in compiled_mysql_sql
        if "FROM member_point_record" in sql and "FOR UPDATE" in sql
    ]
    assert rec_locks
    for sql in rec_locks:
        assert "member_point_record.id IN (" in sql, (
            f"member_point_record 加锁未按主键精确锁定，MySQL 范围扫描会产生间隙锁：{sql}"
        )


@pytest.mark.unit
async def test_stale_repeatable_read_snapshot_falls_back_to_current_read_and_preserves_conservation(
    point_env, monkeypatch
):
    """模拟 MySQL REPEATABLE READ 外层旧快照漏行，验证解冻过期、FIFO 扣减、到期结清与真实账本不平。"""
    day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)
    mysql_dialect = sa_aiomysql.dialect()
    slow_path_mysql_sql: list[str] = []

    def _capture_slow_path(_conn, clauseelement, _multiparams, _params, _execution_options):
        if hasattr(clauseelement, "compile"):
            sql = str(clauseelement.compile(dialect=mysql_dialect))
            assert "RETURNING" not in sql.upper()
            if (
                "FROM member_point_record" in sql
                and "FOR UPDATE" in sql
                and "member_point_record.user_id = %s" in sql
            ):
                slow_path_mysql_sql.append(sql)

    sync_engines = [
        entry.engine.sync_engine for entry in point_env.database._registry.entries.values()
    ]

    @contextmanager
    def _capture_slow_path_scope():
        for eng in sync_engines:
            event.listen(eng, "before_execute", _capture_slow_path)
        try:
            yield
        finally:
            for eng in sync_engines:
                event.remove(eng, "before_execute", _capture_slow_path)

    hidden_record_ids: set[int] = set()
    real_read_from_primary = point_env.record_mapper.read_from_primary

    class _FilteredIdsResult:
        def __init__(self, ids: list[int]):
            self._ids = ids

        def scalars(self):
            return SimpleNamespace(all=lambda: list(self._ids))

    async def _stale_phase1_read(statement, *args, **kwargs):
        result = await real_read_from_primary(statement, *args, **kwargs)
        if not hidden_record_ids:
            return result
        sql_text = str(statement)
        if (
            "SELECT member_point_record.id" in sql_text
            and "member_point_record.user_id" in sql_text
        ):
            visible = [rid for rid in result.scalars().all() if rid not in hidden_record_ids]
            return _FilteredIdsResult(visible)
        return result

    monkeypatch.setattr(point_env.record_mapper, "read_from_primary", _stale_phase1_read)

    with _capture_slow_path_scope(), point_env.execution():
        # 场景 1：外层旧快照仅见永不过期冻结 r_never(50)，漏掉并发冻结且已过期的 r_soon(30)
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.NEVER.code,
                point_expire_value=0,
            )
        )
        u_unfrz = await point_env.user_mapper.insert(
            MemberUserDO(nickname="旧快照解冻", point=0, experience=0, tag_ids=[])
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_unfrz.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u1-never",
            ),
            now=day0,
        )
        await point_env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=u_unfrz.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="stale-u1-frz-never",
            ),
            now=day0,
        )
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_unfrz.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u1-soon",
            ),
            now=day0,
        )
        await point_env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=u_unfrz.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="stale-u1-frz-soon",
            ),
            now=day0,
        )
        r_soon_u1 = await point_env.record_mapper.select_by_biz_key(
            u_unfrz.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u1-soon",
            MemberPointActionEnum.ADD.code,
        )
        assert r_soon_u1 is not None

        hidden_record_ids.add(r_soon_u1.id)
        try:
            await point_env.account_service.unfreeze_point(
                MemberPointOperateBO(
                    user_id=u_unfrz.id,
                    point=30,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                    biz_id="stale-u1-unfrz",
                ),
                now=day3,
            )
        finally:
            hidden_record_ids.clear()

        acct_u1 = await point_env.account_mapper.select_by_user_id(u_unfrz.id)
        r_never_u1 = await point_env.record_mapper.select_by_biz_key(
            u_unfrz.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u1-never",
            MemberPointActionEnum.ADD.code,
        )
        r_soon_u1_after = await point_env.record_mapper.select_by_id(r_soon_u1.id)
        assert acct_u1 is not None
        assert (acct_u1.balance, acct_u1.frozen, acct_u1.total_expired) == (0, 50, 30)
        assert r_never_u1 is not None and (r_never_u1.remaining_point, r_never_u1.frozen_point) == (
            0,
            50,
        )
        assert r_soon_u1_after is not None and (
            r_soon_u1_after.remaining_point,
            r_soon_u1_after.frozen_point,
        ) == (0, 0)
        await _assert_point_ledger_conservation(point_env, u_unfrz.id)

        # 场景 2：外层旧快照仅见永不过期 r_never(100)，漏掉并发新入账快过期 r_soon(50) -> 须严格先扣 r_soon
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.NEVER.code,
                point_expire_value=0,
            )
        )
        u_fifo = await point_env.user_mapper.insert(
            MemberUserDO(nickname="旧快照FIFO", point=0, experience=0, tag_ids=[])
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_fifo.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u2-never",
            ),
            now=day0,
        )
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_fifo.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u2-soon",
            ),
            now=day0,
        )
        r_soon_u2 = await point_env.record_mapper.select_by_biz_key(
            u_fifo.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u2-soon",
            MemberPointActionEnum.ADD.code,
        )
        assert r_soon_u2 is not None

        hidden_record_ids.add(r_soon_u2.id)
        try:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=u_fifo.id,
                    point=30,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="stale-u2-red",
                ),
                now=day0,
            )
        finally:
            hidden_record_ids.clear()

        r_never_u2 = await point_env.record_mapper.select_by_biz_key(
            u_fifo.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u2-never",
            MemberPointActionEnum.ADD.code,
        )
        r_soon_u2_after = await point_env.record_mapper.select_by_id(r_soon_u2.id)
        assert r_never_u2 is not None and r_never_u2.remaining_point == 100
        assert r_soon_u2_after is not None and r_soon_u2_after.remaining_point == 20
        await _assert_point_ledger_conservation(point_env, u_fifo.id)

        # 场景 3：外层旧快照漏掉已到期可用批次 r_exp(100)（t0 时全冻结，t1 解冻恢复，t2 已过期）-> 扣减前须结清 r_exp
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.NEVER.code,
                point_expire_value=0,
            )
        )
        u_exp = await point_env.user_mapper.insert(
            MemberUserDO(nickname="旧快照结清", point=0, experience=0, tag_ids=[])
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_exp.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u3-keep",
            ),
            now=day0,
        )
        await point_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        await point_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=u_exp.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="stale-u3-exp",
            ),
            now=day0,
        )
        r_exp_u3 = await point_env.record_mapper.select_by_biz_key(
            u_exp.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u3-exp",
            MemberPointActionEnum.ADD.code,
        )
        assert r_exp_u3 is not None

        hidden_record_ids.add(r_exp_u3.id)
        try:
            await point_env.account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=u_exp.id,
                    point=50,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                    biz_id="stale-u3-red",
                ),
                now=day3,
            )
        finally:
            hidden_record_ids.clear()

        acct_u3 = await point_env.account_mapper.select_by_user_id(u_exp.id)
        r_exp_u3_after = await point_env.record_mapper.select_by_id(r_exp_u3.id)
        assert acct_u3 is not None
        assert (acct_u3.balance, acct_u3.total_used, acct_u3.total_expired) == (0, 50, 100)
        assert r_exp_u3_after is not None and r_exp_u3_after.remaining_point == 0
        await _assert_point_ledger_conservation(point_env, u_exp.id)

        # 场景 4：真实账本损坏（慢路径 Current Read 重读后批次之和仍与账户冻结额不等）-> 立刻报 CONFLICT 并回滚
        await point_env.account_mapper.update_by_condition(
            {"frozen": 80}, MemberPointAccountDO.user_id == u_unfrz.id
        )
        with pytest.raises(ServiceException) as err_frozen_imbal:
            await point_env.account_service.unfreeze_point(
                MemberPointOperateBO(
                    user_id=u_unfrz.id,
                    point=10,
                    biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                    biz_id="stale-u1-unfrz-corrupt",
                ),
                now=day3,
            )
        assert err_frozen_imbal.value.error_code is GlobalErrorCodeConstants.CONFLICT
        r_never_u1_still = await point_env.record_mapper.select_by_biz_key(
            u_unfrz.id,
            MemberPointBizTypeEnum.SIGN.code,
            "stale-u1-never",
            MemberPointActionEnum.ADD.code,
        )
        assert r_never_u1_still is not None and r_never_u1_still.frozen_point == 50

    assert any("member_point_record.frozen_point > %s" in sql for sql in slow_path_mysql_sql)
    assert any("member_point_record.remaining_point > %s" in sql for sql in slow_path_mysql_sql)
    assert all(
        "ORDER BY member_point_record.id ASC FOR UPDATE" in sql for sql in slow_path_mysql_sql
    )


@pytest.mark.asyncio
async def test_real_mysql_repeatable_read_outer_snapshot_point_conservation(monkeypatch):
    """真 MySQL REPEATABLE READ 验证外层事务建 Read View 后并发变更下的解冻过期、FIFO 与到期结清守恒。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    day0 = datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)

    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_pt_rr_",
        purpose="member_point_rr_snapshot_conservation",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (
                MemberUserDO,
                MemberConfigDO,
                MemberPointAccountDO,
                MemberPointRecordDO,
            ):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_point_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            # 准备永不过期批次，再切换为固定 1 天过期，避免在并发外层事务期间修改全局配置表
            with env.execution():
                await env.config_service.save_config(
                    MemberConfigSaveReqVO(
                        point_trade_deduct_enable=False,
                        point_trade_deduct_unit_price=0,
                        point_trade_deduct_max_price=0,
                        point_trade_give_point=0,
                        point_expire_type=MemberPointExpireTypeEnum.NEVER.code,
                        point_expire_value=0,
                    )
                )
                u_unfrz = await env.user_mapper.insert(
                    MemberUserDO(nickname="真库RR解冻", point=0, experience=0, tag_ids=[])
                )
                u_fifo = await env.user_mapper.insert(
                    MemberUserDO(nickname="真库RRFIFO", point=0, experience=0, tag_ids=[])
                )
                u_exp = await env.user_mapper.insert(
                    MemberUserDO(nickname="真库RR结清", point=0, experience=0, tag_ids=[])
                )
                await env.account_service.add_point(
                    MemberPointOperateBO(
                        user_id=u_unfrz.id,
                        point=50,
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        biz_id="rr-u1-never",
                    ),
                    now=day0,
                )
                await env.account_service.freeze_point(
                    MemberPointOperateBO(
                        user_id=u_unfrz.id,
                        point=50,
                        biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                        biz_id="rr-u1-frz-never",
                    ),
                    now=day0,
                )
                await env.account_service.add_point(
                    MemberPointOperateBO(
                        user_id=u_fifo.id,
                        point=100,
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        biz_id="rr-u2-never",
                    ),
                    now=day0,
                )
                await env.account_service.add_point(
                    MemberPointOperateBO(
                        user_id=u_exp.id,
                        point=50,
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        biz_id="rr-u3-keep",
                    ),
                    now=day0,
                )

                await env.config_service.save_config(
                    MemberConfigSaveReqVO(
                        point_trade_deduct_enable=False,
                        point_trade_deduct_unit_price=0,
                        point_trade_deduct_max_price=0,
                        point_trade_give_point=0,
                        point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                        point_expire_value=1,
                    )
                )
                await env.account_service.add_point(
                    MemberPointOperateBO(
                        user_id=u_unfrz.id,
                        point=30,
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        biz_id="rr-u1-soon",
                    ),
                    now=day0,
                )
                await env.account_service.add_point(
                    MemberPointOperateBO(
                        user_id=u_exp.id,
                        point=100,
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        biz_id="rr-u3-exp",
                    ),
                    now=day0,
                )
                await env.account_service.freeze_point(
                    MemberPointOperateBO(
                        user_id=u_exp.id,
                        point=100,
                        biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                        biz_id="rr-u3-frz-exp",
                    ),
                    now=day0,
                )

            # 1) 外层事务锚定 REPEATABLE READ 快照 -> T1 并发冻结即将过期批次 -> 过期后解冻不得多发
            async def _t1_freeze_soon() -> None:
                with env.execution():
                    await env.account_service.freeze_point(
                        MemberPointOperateBO(
                            user_id=u_unfrz.id,
                            point=30,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                            biz_id="rr-u1-frz-soon",
                        ),
                        now=day0,
                    )

            with env.execution():
                async with env.database.transaction():
                    assert await env.user_mapper.select_by_id(u_unfrz.id) is not None
                    await asyncio.create_task(_t1_freeze_soon(), context=Context())
                    stale_soon = await env.record_mapper.select_by_biz_key(
                        u_unfrz.id,
                        MemberPointBizTypeEnum.SIGN.code,
                        "rr-u1-soon",
                        MemberPointActionEnum.ADD.code,
                    )
                    assert stale_soon is not None and stale_soon.frozen_point == 0
                    await env.account_service.unfreeze_point(
                        MemberPointOperateBO(
                            user_id=u_unfrz.id,
                            point=30,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                            biz_id="rr-u1-unfrz",
                        ),
                        now=day3,
                    )

            with env.execution():
                acct_u1 = await env.account_mapper.select_by_user_id(u_unfrz.id)
                assert acct_u1 is not None
                assert (acct_u1.balance, acct_u1.frozen, acct_u1.total_expired) == (0, 50, 30)
                await _assert_point_ledger_conservation(env, u_unfrz.id)

            # 2) 外层事务锚定快照 -> T1 并发入账更早过期批次 -> 扣减必须遵守 FIFO 先扣新批次
            async def _t1_add_soon() -> None:
                with env.execution():
                    await env.account_service.add_point(
                        MemberPointOperateBO(
                            user_id=u_fifo.id,
                            point=50,
                            biz_type=MemberPointBizTypeEnum.SIGN.code,
                            biz_id="rr-u2-soon",
                        ),
                        now=day0,
                    )

            with env.execution():
                async with env.database.transaction():
                    assert await env.user_mapper.select_by_id(u_fifo.id) is not None
                    await asyncio.create_task(_t1_add_soon(), context=Context())
                    assert (
                        await env.record_mapper.select_by_biz_key(
                            u_fifo.id,
                            MemberPointBizTypeEnum.SIGN.code,
                            "rr-u2-soon",
                            MemberPointActionEnum.ADD.code,
                        )
                        is None
                    )
                    await env.account_service.reduce_point(
                        MemberPointOperateBO(
                            user_id=u_fifo.id,
                            point=30,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                            biz_id="rr-u2-red",
                        ),
                        now=day0,
                    )

            with env.execution():
                r_never_u2 = await env.record_mapper.select_by_biz_key(
                    u_fifo.id,
                    MemberPointBizTypeEnum.SIGN.code,
                    "rr-u2-never",
                    MemberPointActionEnum.ADD.code,
                )
                r_soon_u2 = await env.record_mapper.select_by_biz_key(
                    u_fifo.id,
                    MemberPointBizTypeEnum.SIGN.code,
                    "rr-u2-soon",
                    MemberPointActionEnum.ADD.code,
                )
                assert r_never_u2 is not None and r_never_u2.remaining_point == 100
                assert r_soon_u2 is not None and r_soon_u2.remaining_point == 20
                await _assert_point_ledger_conservation(env, u_fifo.id)

            # 3) 外层事务锚定快照（r_exp 尚全冻结）-> T1 到期前解冻恢复 -> 到期后扣减必须先结清 r_exp
            async def _t1_unfreeze_before_expiry() -> None:
                with env.execution():
                    await env.account_service.unfreeze_point(
                        MemberPointOperateBO(
                            user_id=u_exp.id,
                            point=100,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                            biz_id="rr-u3-unfrz",
                        ),
                        now=day0,
                    )

            with env.execution():
                async with env.database.transaction():
                    assert await env.user_mapper.select_by_id(u_exp.id) is not None
                    await asyncio.create_task(_t1_unfreeze_before_expiry(), context=Context())
                    stale_exp = await env.record_mapper.select_by_biz_key(
                        u_exp.id,
                        MemberPointBizTypeEnum.SIGN.code,
                        "rr-u3-exp",
                        MemberPointActionEnum.ADD.code,
                    )
                    assert stale_exp is not None and stale_exp.remaining_point == 0
                    await env.account_service.reduce_point(
                        MemberPointOperateBO(
                            user_id=u_exp.id,
                            point=50,
                            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                            biz_id="rr-u3-red",
                        ),
                        now=day3,
                    )

            with env.execution():
                acct_u3 = await env.account_mapper.select_by_user_id(u_exp.id)
                r_exp_u3 = await env.record_mapper.select_by_biz_key(
                    u_exp.id,
                    MemberPointBizTypeEnum.SIGN.code,
                    "rr-u3-exp",
                    MemberPointActionEnum.ADD.code,
                )
                assert acct_u3 is not None
                assert (acct_u3.balance, acct_u3.total_used, acct_u3.total_expired) == (0, 50, 100)
                assert r_exp_u3 is not None and r_exp_u3.remaining_point == 0
                await _assert_point_ledger_conservation(env, u_exp.id)


@pytest.mark.asyncio
async def test_real_mysql_point_ledger_concurrency_cross_day_and_idempotency(monkeypatch):
    """真 MySQL 验证积分并发双写、同键反向、超额扣减与跨日冻解守恒。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_pt_",
        purpose="member_point_conservation",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (
                MemberUserDO,
                MemberConfigDO,
                MemberPointAccountDO,
                MemberPointRecordDO,
            ):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_point_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_point_conservation_suite(env)


@pytest.mark.asyncio
async def test_real_mysql_concurrent_reduce_barrier_preserves_consistent_view(monkeypatch):
    """真 MySQL 事件栅栏验证：并发超额扣减在账户行锁保护下绝不读到分裂视图而误报 409。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_pt_bar_",
        purpose="member_point_reduce_barrier",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (
                MemberUserDO,
                MemberConfigDO,
                MemberPointAccountDO,
                MemberPointRecordDO,
            ):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_point_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_concurrent_reduce_barrier_check(env, monkeypatch)


@pytest.mark.asyncio
async def test_real_postgresql_point_ledger_concurrency_cross_day_and_idempotency(monkeypatch):
    """真 PostgreSQL 验证积分并发双写、同键反向、超额扣减与跨日冻解守恒。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_pt_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_point_conservation:postgresql",
    )
    tables = [
        model.__table__
        for model in (
            MemberUserDO,
            MemberConfigDO,
            MemberPointAccountDO,
            MemberPointRecordDO,
        )
    ]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_point_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_point_conservation_suite(env)
