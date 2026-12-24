from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page.config.page_settings import PageSettings
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.public import (
    DataPermissionErrorCodes,
    DataPermissionException,
    DataPermissionService,
)
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_job.public import JobContext, JobTriggerKind
from framework.starter_security.public import SecurityContext, WorkloadIdentity
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.segment.member_segment_mapper import MemberSegmentMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.job.point.member_point_expire_job import MemberPointExpireJob
from module_member.job.point.member_point_expire_parameters import MemberPointExpireParameters
from module_member.service.config.member_config_service_impl import MemberConfigServiceImpl
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)
from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.spi.permission.system_data_exemption_provider import SystemDataExemptionProvider


@pytest.fixture
async def job_env(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'expire_job.sqlite').as_posix()}"
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    models = (
        MemberUserDO,
        MemberConfigDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberSegmentDO,
    )
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            for model in models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema.dispose()

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("job_test_exec", default=None)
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
    segment_mapper = _wire_mapper(MemberSegmentMapper)

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    segment_service = MemberSegmentServiceImpl()
    segment_service.segment_mapper = segment_mapper
    segment_service.member_user_mapper = user_mapper
    segment_service.segment_cache_dao = SimpleNamespace(delete_segments=AsyncMock(return_value=0))
    segment_service.database = database
    segment_service.paginator = paginator

    account_service = MemberPointAccountServiceImpl()
    account_service.member_point_account_mapper = account_mapper
    account_service.member_point_record_mapper = record_mapper
    account_service.member_user_mapper = user_mapper
    account_service.member_config_service = config_service
    account_service.member_segment_service = segment_service
    account_service.database = database
    account_service.date_utils = date_utils

    job = MemberPointExpireJob()
    job.member_point_account_service = account_service

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="job"):
                yield
        finally:
            execution_var.reset(exec_token)

    @asynccontextmanager
    async def expire_workload():
        capability = "member.point.expire"
        source = MemberWorkloadCapabilityProvider.CAPABILITIES[capability]["source"]
        identity = WorkloadIdentity(
            application_id="test",
            domain="member",
            service_id=source,
            audience=source,
            capabilities=frozenset({capability}),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        security = SecurityContext(application)
        permissions = DataPermissionService(
            DataPermissionSettings.model_validate(
                {
                    **ConfigFactory.values()["config"]["models"]["data_permission"],
                    "enabled": True,
                    "cache_enabled": False,
                }
            ),
            security,
            None,
            None,
        )
        exemptions = SystemDataExemptionProvider()
        exemptions.workloads = SimpleNamespace(
            get_capability=MemberWorkloadCapabilityProvider.CAPABILITIES.get,
            is_protected_resource=MemberWorkloadCapabilityProvider()
            .protected_resources()
            .__contains__,
        )
        permissions.exemptions = exemptions
        policy = DataPermissionPolicy(DataPermissionRegistry(models), permissions)
        try:
            with execution(), security._scope(), database.use_session_policy(policy):
                security._install_workload(identity)
                async with permissions.enter(identity, capability=capability):
                    yield
        finally:
            await permissions.close()

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            account_mapper=account_mapper,
            record_mapper=record_mapper,
            config_service=config_service,
            account_service=account_service,
            job=job,
            execution=execution,
            expire_workload=expire_workload,
        )


@pytest.mark.unit
def test_expire_job_decorator_metadata_and_parameters_contract():
    """验证 @job 元数据与 MemberWorkloadCapabilityProvider 严格一致且支持空参数 {}。"""
    spec = getattr(MemberPointExpireJob, "__job__", None)
    assert spec is not None
    assert spec.key == "member.point.expire"
    assert spec.parameters is MemberPointExpireParameters
    assert spec.source == "module_member"
    assert spec.capability == "member.point.expire"
    assert spec.capability in MemberWorkloadCapabilityProvider.CAPABILITIES
    assert MemberWorkloadCapabilityProvider.CAPABILITIES[spec.capability]["source"] == spec.source

    default_params = MemberPointExpireParameters.model_validate({})
    assert default_params.batch_size == 500


@pytest.mark.unit
async def test_expire_job_same_day_cross_month_year_end_and_idempotency(job_env):
    """验证当天边界、跨月、年底过期清理、部分消耗扣剩、工作负载权限约束与幂等重跑。"""
    with job_env.execution():
        user = await job_env.user_mapper.insert(
            MemberUserDO(nickname="过期测试", point=0, experience=0, tag_ids=[])
        )
        # 1) 固定 1 天：上海 2026-01-31 00:30 (= UTC 2026-01-30 16:30) 发放 100 积分
        #    -> 过期时刻：上海 2026-02-01 23:59:59 (= UTC 2026-02-01 15:59:59)
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=100,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="exp-day",
            ),
            now=datetime(2026, 1, 30, 16, 30, 0, tzinfo=UTC),
        )
        # 提前消费 40（remaining 剩 60）
        await job_env.account_service.reduce_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=40,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="consume-40",
            ),
            now=datetime(2026, 2, 1, 10, 0, 0, tzinfo=UTC),
        )

        # 2) 固定 1 月：上海 2026-01-31 发放 80 积分 -> 平年 2026-02-28 23:59:59+08:00 过期
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_MONTHS.code,
                point_expire_value=1,
            )
        )
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=80,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="exp-month",
            ),
            now=datetime(2026, 1, 31, 2, 0, 0, tzinfo=UTC),
        )

        # 3) 年底清零：上海 2026-06-01 发放 50 积分 -> 2026-12-31 23:59:59+08:00 过期
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.END_OF_YEAR.code,
                point_expire_value=0,
            )
        )
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.ORDER_GIVE.code,
                biz_id="exp-eoy",
            ),
            now=datetime(2026, 6, 1, 2, 0, 0, tzinfo=UTC),
        )

    # 独立执行任务，验证跨日、跨月与年末批次。
    async with job_env.expire_workload():
        with pytest.raises(DataPermissionException) as denied:
            await job_env.config_service.get_config()
        assert denied.value.error_code is DataPermissionErrorCodes.DENIED

        # 当天尚未到期：上海 2026-02-01 23:59:58 (= UTC 2026-02-01 15:59:58) -> 0 过期
        assert await job_env.account_service.expire_point_records(
            now=datetime(2026, 2, 1, 15, 59, 58, tzinfo=UTC), batch_size=2
        ) == (0, 0)

        # 当天到期瞬间：上海 2026-02-01 23:59:59 (= UTC 2026-02-01 15:59:59) -> 仅清理剩余 60
        assert await job_env.account_service.expire_point_records(
            now=datetime(2026, 2, 1, 15, 59, 59, tzinfo=UTC), batch_size=2
        ) == (1, 60)
        # 幂等重跑
        assert await job_env.account_service.expire_point_records(
            now=datetime(2026, 2, 1, 16, 0, 0, tzinfo=UTC), batch_size=2
        ) == (0, 0)

        # 跨月到期：上海 2026-03-01 00:00:00 (= UTC 2026-02-28 16:00:00) -> 清理 80
        assert await job_env.account_service.expire_point_records(
            now=datetime(2026, 2, 28, 16, 0, 0, tzinfo=UTC), batch_size=1
        ) == (1, 80)

        # 年底前 1 秒未过期：上海 2026-12-31 23:59:58 (= UTC 2026-12-31 15:59:58) -> 0
        assert await job_env.account_service.expire_point_records(
            now=datetime(2026, 12, 31, 15, 59, 58, tzinfo=UTC), batch_size=2
        ) == (0, 0)

        # 通过 JobHandler.execute 清理年底到期批次（scheduled_at 为次年元旦）
        ctx = JobContext(
            job_id="10400000050001",
            handler_key="member.point.expire",
            request_id="req-1",
            attempt=1,
            trigger=JobTriggerKind.SCHEDULED,
            scheduled_at=datetime(2026, 12, 31, 16, 0, 0, tzinfo=UTC),
        )
        summary = await job_env.job.execute(MemberPointExpireParameters(batch_size=1), ctx)
        assert "1" in summary and "50" in summary

        acct = await job_env.account_mapper.select_by_user_id(user.id)
        refreshed = await job_env.user_mapper.select_by_id(user.id)
        assert acct is not None
        assert acct.balance == 0
        assert acct.total_used == 40
        assert acct.total_expired == 190
        assert refreshed is not None and refreshed.point == 0

        expire_records = await job_env.record_mapper.select_list(
            MemberPointRecordDO.user_id == user.id,
            MemberPointRecordDO.action == MemberPointActionEnum.EXPIRE.code,
        )
        assert len(expire_records) == 3
        assert sum(r.point for r in expire_records) == -190


@pytest.mark.unit
async def test_expire_job_preserves_frozen_slices_until_unfreeze_and_rejects_imbalance(job_env):
    """过期作业在受限工作负载权限下仅清理可用到期额、保留冻结切片到解冻核销，遇账本不平则报错回滚。"""
    day0 = datetime(2026, 4, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)

    with job_env.execution():
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        user = await job_env.user_mapper.insert(
            MemberUserDO(nickname="冻解作业会员", point=0, experience=0, tag_ids=[])
        )
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=50,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="job-frz-batch",
            ),
            now=day0,
        )
        await job_env.account_service.freeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
                biz_id="job-frz-1",
            ),
            now=day0,
        )

    async with job_env.expire_workload():
        # 仅清理可用 20，冻结 30 留待解冻核销
        assert await job_env.account_service.expire_point_records(now=day3, batch_size=10) == (
            1,
            20,
        )
        acct = await job_env.account_mapper.select_by_user_id(user.id)
        batch = await job_env.record_mapper.select_by_biz_key(
            user.id,
            MemberPointBizTypeEnum.SIGN.code,
            "job-frz-batch",
            MemberPointActionEnum.ADD.code,
        )
        assert acct is not None and (acct.balance, acct.frozen, acct.total_expired) == (0, 30, 20)
        assert batch is not None and (batch.remaining_point, batch.frozen_point) == (0, 30)

    with job_env.execution():
        await job_env.account_service.unfreeze_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=30,
                biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
                biz_id="job-unfrz-1",
            ),
            now=day3,
        )
        acct = await job_env.account_mapper.select_by_user_id(user.id)
        assert acct is not None and (acct.balance, acct.frozen, acct.total_expired) == (0, 0, 50)

        # 构造待过期批次大于账户余额的账本不平 -> 作业报错并完整回滚 remaining_point
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=user.id,
                point=25,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="job-imbal-batch",
            ),
            now=day0,
        )
        await job_env.account_mapper.update_by_condition(
            {"balance": 10}, MemberPointAccountDO.user_id == user.id
        )

    async with job_env.expire_workload():
        with pytest.raises(ServiceException) as err:
            await job_env.account_service.expire_point_records(now=day3, batch_size=10)
        assert err.value.error_code is GlobalErrorCodeConstants.CONFLICT
        imbal = await job_env.record_mapper.select_by_biz_key(
            user.id,
            MemberPointBizTypeEnum.SIGN.code,
            "job-imbal-batch",
            MemberPointActionEnum.ADD.code,
        )
        assert imbal is not None and imbal.remaining_point == 25


@pytest.mark.unit
async def test_expire_job_skips_deleted_members_before_limit_and_after_selection(
    job_env, monkeypatch
):
    """注销流水不占候选名额，选中后注销也不阻断同批及下一批会员。"""
    day0 = datetime(2026, 5, 1, tzinfo=UTC)
    now = day0 + timedelta(days=3)
    with job_env.execution():
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        ids = []
        for name in ("已注销", "锁前注销", "同批会员", "下一批会员"):
            member = await job_env.user_mapper.insert(MemberUserDO(nickname=name, point=0))
            ids.append(member.id)
            await job_env.account_service.add_point(
                MemberPointOperateBO(
                    user_id=member.id,
                    point=10,
                    biz_type=MemberPointBizTypeEnum.SIGN.code,
                    biz_id=f"expire-{member.id}",
                ),
                now=day0,
            )
        deleted, retiring, current, following = ids
        await job_env.user_mapper.delete_by_id(deleted)
        first = await job_env.record_mapper.select_expired_available_records(
            now.replace(tzinfo=None), limit=2
        )
        assert [row.user_id for row in first] == [retiring, current]

    lock = job_env.user_mapper.select_by_id_for_update

    async def delete_before_lock(user_id):
        if user_id == retiring:
            await job_env.user_mapper.delete_by_id(retiring)
        return await lock(user_id)

    monkeypatch.setattr(job_env.user_mapper, "select_by_id_for_update", delete_before_lock)
    async with job_env.expire_workload():
        assert await job_env.account_service.expire_point_records(now=now, batch_size=2) == (2, 20)
        assert await job_env.account_service.expire_point_records(now=now, batch_size=2) == (0, 0)
        for user_id in ids:
            account = await job_env.account_mapper.select_by_user_id(user_id)
            record = await job_env.record_mapper.select_by_biz_key(
                user_id,
                MemberPointBizTypeEnum.SIGN.code,
                f"expire-{user_id}",
                MemberPointActionEnum.ADD.code,
            )
            if user_id in (deleted, retiring):
                assert (account.balance, account.total_expired, record.remaining_point) == (
                    10,
                    0,
                    10,
                )
            else:
                assert (account.balance, account.total_expired, record.remaining_point) == (
                    0,
                    10,
                    0,
                )
                assert (await job_env.user_mapper.select_by_id(user_id)).point == 0


@pytest.mark.unit
async def test_expire_job_missing_account_raises_and_rolls_back_batch(job_env):
    """过期批次关联会员缺失积分账户时必须报账户不存在并完整回滚同批次 remaining_point。"""
    day0 = datetime(2026, 5, 1, 2, 0, 0, tzinfo=UTC)
    day3 = day0 + timedelta(days=3)

    with job_env.execution():
        await job_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=0,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=1,
            )
        )
        ok_user = await job_env.user_mapper.insert(
            MemberUserDO(nickname="正常过期会员", point=0, experience=0, tag_ids=[])
        )
        await job_env.account_service.add_point(
            MemberPointOperateBO(
                user_id=ok_user.id,
                point=15,
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                biz_id="job-ok-before-orphan",
            ),
            now=day0,
        )
        orphan_user = await job_env.user_mapper.insert(
            MemberUserDO(nickname="缺账户会员", point=40, experience=0, tag_ids=[])
        )
        orphan_record = await job_env.record_mapper.insert(
            MemberPointRecordDO(
                user_id=orphan_user.id,
                biz_id="job-orphan-batch",
                biz_type=MemberPointBizTypeEnum.SIGN.code,
                action=MemberPointActionEnum.ADD.code,
                title="签到",
                description="签到获得 40 积分",
                point=40,
                total_point=40,
                expire_time=datetime(2026, 5, 2, 15, 59, 59),
                remaining_point=40,
                frozen_point=0,
            )
        )

    async with job_env.expire_workload():
        with pytest.raises(ServiceException) as err:
            await job_env.account_service.expire_point_records(now=day3, batch_size=10)
        assert err.value.error_code is ErrorCodeConstants.USER_POINT_ACCOUNT_NOT_EXISTS

        refreshed_orphan = await job_env.record_mapper.select_by_id(orphan_record.id)
        assert refreshed_orphan is not None and refreshed_orphan.remaining_point == 40

        refreshed_ok_batch = await job_env.record_mapper.select_by_biz_key(
            ok_user.id,
            MemberPointBizTypeEnum.SIGN.code,
            "job-ok-before-orphan",
            MemberPointActionEnum.ADD.code,
        )
        refreshed_ok_acct = await job_env.account_mapper.select_by_user_id(ok_user.id)
        assert refreshed_ok_batch is not None and refreshed_ok_batch.remaining_point == 15
        assert refreshed_ok_acct is not None and (
            refreshed_ok_acct.balance,
            refreshed_ok_acct.total_expired,
        ) == (15, 0)
