from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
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
from framework.common.enums import StatusEnum
from framework.common.exception import (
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
from module_member.api.config.member_config_api_impl import MemberConfigApiImpl
from module_member.api.level.dto.member_experience_operate_req_dto import (
    MemberExperienceOperateReqDTO,
)
from module_member.api.level.dto.member_user_level_update_req_dto import (
    MemberUserLevelUpdateReqDTO,
)
from module_member.api.level.member_level_api_impl import MemberLevelApiImpl
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_list_req_vo import (
    MemberLevelListReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.dal.mapper.level.member_experience_record_mapper import (
    MemberExperienceRecordMapper,
)
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.level.member_level_record_mapper import MemberLevelRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.service.config.member_config_service_impl import MemberConfigServiceImpl
from module_member.service.level.member_experience_record_service_impl import (
    MemberExperienceRecordServiceImpl,
)
from module_member.service.level.member_level_record_service_impl import (
    MemberLevelRecordServiceImpl,
)
from module_member.service.level.member_level_service_impl import MemberLevelServiceImpl


@pytest.fixture
async def level_env(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'level.sqlite').as_posix()}"
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    models = (
        MemberUserDO,
        MemberConfigDO,
        MemberLevelDO,
        MemberLevelRecordDO,
        MemberExperienceRecordDO,
    )
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            for model in models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema.dispose()

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("level_test_exec", default=None)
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

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    level_record_service = MemberLevelRecordServiceImpl()
    level_record_service.member_level_record_mapper = level_record_mapper
    level_record_service.member_user_mapper = user_mapper

    exp_record_service = MemberExperienceRecordServiceImpl()
    exp_record_service.member_experience_record_mapper = exp_record_mapper
    exp_record_service.member_user_mapper = user_mapper

    level_service = MemberLevelServiceImpl()
    level_service.member_level_mapper = level_mapper
    level_service.member_level_record_service = level_record_service
    level_service.member_experience_record_service = exp_record_service
    level_service.member_user_mapper = user_mapper
    level_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )
    level_service.file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    level_service.locks = SimpleNamespace(with_lock=_level_lock)

    config_api = MemberConfigApiImpl()
    config_api.member_config_service = config_service

    level_api = MemberLevelApiImpl()
    level_api.member_level_service = level_service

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
                cursor.close()

        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            level_mapper=level_mapper,
            exp_record_mapper=exp_record_mapper,
            level_record_mapper=level_record_mapper,
            config_service=config_service,
            config_api=config_api,
            level_service=level_service,
            level_record_service=level_record_service,
            exp_record_service=exp_record_service,
            level_api=level_api,
            execution=execution,
        )


@pytest.mark.unit
async def test_member_config_save_and_update_single_record(level_env):
    """同一份积分配置可重复保存，更新结果在下一次查询中可见。"""
    with level_env.execution():
        assert await level_env.config_service.get_config() is None
        assert await level_env.config_api.get_config() is None

        await level_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=True,
                point_trade_deduct_unit_price=100,
                point_trade_deduct_max_price=5000,
                point_trade_give_point=10,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_MONTHS.code,
                point_expire_value=6,
            )
        )
        cfg = await level_env.config_api.get_config()
        assert cfg is not None
        assert cfg.point_trade_deduct_enable is True
        assert cfg.point_expire_type == MemberPointExpireTypeEnum.FIXED_MONTHS.code
        assert cfg.point_expire_value == 6

        await level_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=5,
                point_expire_type=MemberPointExpireTypeEnum.END_OF_YEAR.code,
                point_expire_value=0,
            )
        )
        cfg2 = await level_env.config_service.get_config()
        assert cfg2 is not None
        assert cfg2.point_expire_type == MemberPointExpireTypeEnum.END_OF_YEAR.code
        assert cfg2.point_trade_give_point == 5

    with level_env.execution():
        current = await level_env.config_api.get_config()
        assert current.point_trade_give_point == 5
        assert current.point_trade_deduct_enable is False
        assert current.point_expire_value == 0


@pytest.mark.unit
async def test_level_crud_monotonicity_and_delete_guard(level_env):
    """等级 CRUD、名称/序号唯一性、经验单调递增以及存在归属会员禁止删除。"""
    with level_env.execution():
        lv1_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="青铜",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv2_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="白银",
                level=2,
                experience=500,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )

        # 名称重复
        with pytest.raises(ServiceException) as err_name:
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="青铜",
                    level=3,
                    experience=1000,
                    discount_percent=90,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert err_name.value.error_code is ErrorCodeConstants.LEVEL_NAME_EXISTS

        # 等级序号重复
        with pytest.raises(ServiceException) as err_val:
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="黄金",
                    level=2,
                    experience=1000,
                    discount_percent=90,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert err_val.value.error_code is ErrorCodeConstants.LEVEL_VALUE_EXISTS

        # 经验不大于上一等级
        with pytest.raises(ServiceException) as err_min:
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="黄金",
                    level=3,
                    experience=500,
                    discount_percent=90,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert err_min.value.error_code is ErrorCodeConstants.LEVEL_EXPERIENCE_MIN

        # 更新等级 1 的经验不能 >= 等级 2
        with pytest.raises(ServiceException) as err_max:
            await level_env.level_service.update_level(
                MemberLevelSaveReqVO(
                    id=str(lv1_id),
                    name="青铜",
                    level=1,
                    experience=500,
                    discount_percent=98,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert err_max.value.error_code is ErrorCodeConstants.LEVEL_EXPERIENCE_MAX

        # 绑定会员后不可删除
        user = await level_env.user_mapper.insert(
            MemberUserDO(
                nickname="等级测试员", level_id=lv1_id, point=0, experience=100, tag_ids=[]
            )
        )
        assert user.id is not None
        with pytest.raises(ServiceException) as err_has_user:
            await level_env.level_service.delete_level(lv1_id)
        assert err_has_user.value.error_code is ErrorCodeConstants.LEVEL_HAS_USER

        # 未绑定会员的等级可正常删除
        await level_env.level_service.delete_level(lv2_id)
        assert await level_env.level_service.get_level(lv2_id) is None

        # 列表筛选按 level 升序
        items = await level_env.level_service.get_level_list_by_vo(
            MemberLevelListReqVO(name="青", status=StatusEnum.ENABLE.code)
        )
        assert [item.id for item in items] == [lv1_id]


@pytest.mark.unit
async def test_update_user_level_cancel_uses_none_and_auto_upgrade_on_experience(level_env):
    """管理员调等级、取消等级落 None（非 0）、经验增加事务内同步升级与按昵称查询。"""
    with level_env.execution():
        lv1_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="Lv1",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv2_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="Lv2",
                level=2,
                experience=300,
                discount_percent=90,
                status=StatusEnum.ENABLE.code,
            )
        )
        user = await level_env.user_mapper.insert(
            MemberUserDO(nickname="成长会员甲", point=0, experience=0, tag_ids=[])
        )

        # 通过 MemberLevelApi 增加经验 -> 同步自动升级到 Lv1
        await level_env.level_api.add_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=120,
                biz_type=MemberExperienceBizTypeEnum.SIGN_IN.code,
                biz_id="signin-1",
            )
        )
        refreshed = await level_env.user_mapper.select_by_id(user.id)
        assert refreshed is not None
        assert refreshed.experience == 120
        assert refreshed.level_id == lv1_id

        # 继续加经验达到 Lv2
        await level_env.level_api.add_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=200,
                biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE.code,
                biz_id="order-1",
            )
        )
        refreshed = await level_env.user_mapper.select_by_id(user.id)
        assert refreshed is not None
        assert refreshed.experience == 320
        assert refreshed.level_id == lv2_id

        # 管理员取消等级：member_user.level_id 与 member_level_record.level_id 均为 None（不用 0）
        await level_env.level_api.update_user_level(
            MemberUserLevelUpdateReqDTO(user_id=user.id, level_id=None, reason="违规清级")
        )
        canceled = await level_env.user_mapper.select_by_id(user.id)
        assert canceled is not None
        assert canceled.level_id is None
        assert canceled.experience == 0

        level_page = await level_env.level_record_service.get_level_record_page(
            MemberLevelRecordPageReqVO(nickname="成长会员")
        )
        assert level_page.total == 3
        assert level_page.items[0].level_id is None
        assert level_page.items[0].remark == "违规清级"

        exp_page = await level_env.exp_record_service.get_experience_record_page(
            MemberExperienceRecordPageReqVO(nickname="成长会员")
        )
        assert exp_page.total == 3

        # 扣减经验超过当前值时直接拒绝且不写错账流水
        with pytest.raises(ServiceException) as err_over:
            await level_env.level_api.reduce_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=50,
                    biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                    biz_id="refund-1",
                )
            )
        assert err_over.value.error_code is GlobalErrorCodeConstants.CONFLICT
        after_reduce = await level_env.user_mapper.select_by_id(user.id)
        assert after_reduce is not None
        assert after_reduce.experience == 0
        exp_page_after = await level_env.exp_record_service.get_experience_record_page(
            MemberExperienceRecordPageReqVO(nickname="成长会员")
        )
        assert exp_page_after.total == 3

        # MemberLevelApi.get_member_level_map 供 M5 回填使用
        level_map = await level_env.level_api.get_member_level_map([lv1_id, lv2_id])
        assert set(level_map) == {lv1_id, lv2_id}
        assert level_map[lv1_id].name == "Lv1"


@pytest.mark.unit
async def test_experience_idempotency_direction_over_deduction_and_cross_biz_type(
    level_env, monkeypatch
):
    """经验按业务键幂等防重、同键异额冲突、跨业务类型同号隔离、方向统一校验且禁止超扣错账。"""
    with level_env.execution():
        await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="青铜",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        user = await level_env.user_mapper.insert(
            MemberUserDO(nickname="经验守恒会员", point=0, experience=0, tag_ids=[])
        )

        # 1. 同 (user_id, biz_type, biz_id) 同额重放幂等，只计一次
        await level_env.level_api.add_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=120,
                biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE.code,
                biz_id="ord-1001",
            )
        )
        await level_env.level_api.add_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=120,
                biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE.code,
                biz_id="ord-1001",
            )
        )
        refreshed = await level_env.user_mapper.select_by_id(user.id)
        assert refreshed is not None and refreshed.experience == 120

        # 2. 同业务键异额拒绝
        with pytest.raises(ServiceException) as err_conflict:
            await level_env.level_api.add_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=80,
                    biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE.code,
                    biz_id="ord-1001",
                )
            )
        assert err_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT

        # 3. 跨业务类型同 biz_id（下单奖励 vs 下单退款）不误去重，且实扣与流水相等
        await level_env.level_api.reduce_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=20,
                biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                biz_id="ord-1001",
            )
        )
        refreshed = await level_env.user_mapper.select_by_id(user.id)
        assert refreshed is not None and refreshed.experience == 100

        # 4. 超额扣减直接拒绝，经验余额与经验/等级两本流水均保持不变
        with pytest.raises(ServiceException) as err_over:
            await level_env.level_api.reduce_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=101,
                    biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                    biz_id="ord-over-1",
                )
            )
        assert err_over.value.error_code is GlobalErrorCodeConstants.CONFLICT
        records = await level_env.exp_record_mapper.select_list(
            MemberExperienceRecordDO.user_id == user.id
        )
        refreshed = await level_env.user_mapper.select_by_id(user.id)
        assert refreshed is not None and refreshed.experience == 100
        assert sum(r.experience for r in records) == refreshed.experience

        # 5. 方向不匹配与零变动直接拒绝
        with pytest.raises(IllegalArgumentException):
            await level_env.level_api.add_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=10,
                    biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                    biz_id="wrong-dir-add",
                )
            )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_api.reduce_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=10,
                    biz_type=MemberExperienceBizTypeEnum.SIGN_IN.code,
                    biz_id="wrong-dir-reduce",
                )
            )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.add_experience(
                user.id, 10, MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL, "wrong-sign-pos"
            )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.add_experience(
                user.id, -10, MemberExperienceBizTypeEnum.SIGN_IN, "wrong-sign-neg"
            )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.add_experience(
                user.id, 0, MemberExperienceBizTypeEnum.SIGN_IN, "zero-exp"
            )

        # 6. 唯一冲突分支：载荷一致幂等、异额报冲突、无对应流水重抛原异常
        unique_err = DatabaseException(DatabaseErrorCodes.UNIQUE_VIOLATION, msg="duplicate exp key")
        monkeypatch.setattr(
            level_env.level_service, "_add_experience_tx", AsyncMock(side_effect=unique_err)
        )
        await level_env.level_service.add_experience(
            user.id, 120, MemberExperienceBizTypeEnum.ORDER_GIVE, "ord-1001"
        )
        with pytest.raises(ServiceException) as err_uv_diff:
            await level_env.level_service.add_experience(
                user.id, 99, MemberExperienceBizTypeEnum.ORDER_GIVE, "ord-1001"
            )
        assert err_uv_diff.value.error_code is GlobalErrorCodeConstants.CONFLICT
        with pytest.raises(DatabaseException) as err_uv_missing:
            await level_env.level_service.add_experience(
                user.id, 10, MemberExperienceBizTypeEnum.SIGN_IN, "nonexistent-key"
            )
        assert err_uv_missing.value is unique_err


@pytest.mark.unit
async def test_level_recalculation_clears_level_below_minimum_and_rejects_invalid_inputs(level_env):
    """经验跌破最低启用等级时清空 level_id 并落取消记录；重算拒绝负经验、缺会员与矛盾等级配置。"""
    with level_env.execution():
        lv1_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="Lv1",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        user = await level_env.user_mapper.insert(
            MemberUserDO(nickname="降级测试员", point=0, experience=0, tag_ids=[])
        )

        # 升级到 Lv1（120 >= 100）
        await level_env.level_api.add_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=120,
                biz_type=MemberExperienceBizTypeEnum.SIGN_IN.code,
                biz_id="up-1",
            )
        )
        upgraded = await level_env.user_mapper.select_by_id(user.id)
        assert upgraded is not None and upgraded.level_id == lv1_id and upgraded.experience == 120

        # 扣减 50 跌破最低等级门槛（70 < 100）-> 清除失效等级并记录取消等级流水
        await level_env.level_api.reduce_experience(
            MemberExperienceOperateReqDTO(
                user_id=user.id,
                experience=50,
                biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                biz_id="down-below-min",
            )
        )
        demoted = await level_env.user_mapper.select_by_id(user.id)
        assert demoted is not None and demoted.level_id is None and demoted.experience == 70
        lv_records = await level_env.level_record_mapper.select_list(
            MemberLevelRecordDO.user_id == user.id
        )
        assert len(lv_records) == 2
        assert lv_records[-1].level_id is None
        assert lv_records[-1].user_experience == 70

        # calculate_new_level 拒绝负数与不存在会员
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.calculate_new_level(user.id, -1)
        with pytest.raises(ServiceException) as err_missing_user:
            await level_env.level_service.calculate_new_level(999_999_999, 10)
        assert err_missing_user.value.error_code is ErrorCodeConstants.USER_NOT_EXISTS

        # 构造数据库层面的等级阈值单调性冲突 -> 重算显式报等级冲突
        await level_env.level_mapper.insert(
            MemberLevelDO(
                name="坏配置Lv2",
                level=2,
                experience=50,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        with pytest.raises(ServiceException) as err_level_conflict:
            await level_env.level_service.calculate_new_level(user.id, 150)
        assert err_level_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT


@asynccontextmanager
async def _wire_level_env_for_url(url: str, monkeypatch, *, checkout):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("level_real_db_exec", default=None)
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

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    level_record_service = MemberLevelRecordServiceImpl()
    level_record_service.member_level_record_mapper = level_record_mapper
    level_record_service.member_user_mapper = user_mapper

    exp_record_service = MemberExperienceRecordServiceImpl()
    exp_record_service.member_experience_record_mapper = exp_record_mapper
    exp_record_service.member_user_mapper = user_mapper

    level_service = MemberLevelServiceImpl()
    level_service.member_level_mapper = level_mapper
    level_service.member_level_record_service = level_record_service
    level_service.member_experience_record_service = exp_record_service
    level_service.member_user_mapper = user_mapper
    level_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )
    level_service.file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    real_level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _real_level_lock(_name: str, **_kwargs):
        async with real_level_mutex:
            yield

    level_service.locks = SimpleNamespace(with_lock=_real_level_lock)

    level_api = MemberLevelApiImpl()
    level_api.member_level_service = level_service

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-level-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            user_mapper=user_mapper,
            config_mapper=config_mapper,
            level_mapper=level_mapper,
            exp_record_mapper=exp_record_mapper,
            config_service=config_service,
            level_service=level_service,
            level_api=level_api,
            execution=execution,
        )


async def _run_real_db_experience_conservation_suite(env) -> None:
    """在真实数据库上验证经验并发双写幂等、并发超扣拒绝与流水总和守恒。"""
    with env.execution():
        await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="Lv1",
                level=1,
                experience=50,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        user = await env.user_mapper.insert(
            MemberUserDO(nickname="真库经验守恒", point=0, experience=0, tag_ids=[])
        )

    async def _dual_add() -> None:
        with env.execution():
            await env.level_api.add_experience(
                MemberExperienceOperateReqDTO(
                    user_id=user.id,
                    experience=60,
                    biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE.code,
                    biz_id="real-exp-ord-1",
                )
            )

    await asyncio.wait_for(asyncio.gather(_dual_add(), _dual_add()), timeout=15.0)

    async def _race_reduce(biz_id: str) -> bool:
        with env.execution():
            try:
                await env.level_api.reduce_experience(
                    MemberExperienceOperateReqDTO(
                        user_id=user.id,
                        experience=40,
                        biz_type=MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL.code,
                        biz_id=biz_id,
                    )
                )
                return True
            except ServiceException as exc:
                assert exc.error_code is GlobalErrorCodeConstants.CONFLICT
                return False

    outcomes = await asyncio.wait_for(
        asyncio.gather(_race_reduce("real-exp-ref-1"), _race_reduce("real-exp-ref-2")),
        timeout=15.0,
    )
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 1

    with env.execution():
        refreshed = await env.user_mapper.select_by_id(user.id)
        records = await env.exp_record_mapper.select_list(
            MemberExperienceRecordDO.user_id == user.id
        )
        assert refreshed is not None
        assert refreshed.experience == 20
        assert refreshed.level_id is None
        assert sum(r.experience for r in records) == refreshed.experience


async def _run_real_db_level_and_config_concurrency_suite(env) -> None:
    """在真实数据库上验证积分配置并发首写、等级阈值并发增改单调性与手调/自动重算并发停用删除。"""

    # 0) 空表并发新增交错阈值等级：分布式写锁 + 事务内锁定当前读确保无空表间隙锁死锁且严格单调
    async def _create_race_level(name: str, level: int, experience: int) -> str:
        with env.execution():
            try:
                await env.level_service.create_level(
                    MemberLevelSaveReqVO(
                        name=name,
                        level=level,
                        experience=experience,
                        discount_percent=95,
                        status=StatusEnum.ENABLE.code,
                    )
                )
                return "created"
            except ServiceException as exc:
                assert exc.error_code in {
                    ErrorCodeConstants.LEVEL_EXPERIENCE_MIN,
                    ErrorCodeConstants.LEVEL_EXPERIENCE_MAX,
                }
                return "rejected"

    # 清空先前套件创建的 Lv1 以便实测真正空表并发新增
    with env.execution():
        for existing_lv in await env.level_mapper.select_list():
            await env.level_mapper.delete_by_id(existing_lv.id)

    create_outcomes = await asyncio.wait_for(
        asyncio.gather(
            _create_race_level("空表一阶", 1, 300),
            _create_race_level("空表二阶", 2, 200),
        ),
        timeout=15.0,
    )
    assert sorted(create_outcomes) == ["created", "rejected"]

    # 重置为单调双阶（Lv1=100, Lv2=300），绕过外层锁直接验证数据库层 select_all_for_update 防 MySQL RR/PG RC 并发改阈值破坏单调性
    with env.execution():
        for existing_lv in await env.level_mapper.select_list():
            await env.level_mapper.delete_by_id(existing_lv.id)
        mono_lv1_id = await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="单调一阶",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        mono_lv2_id = await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="单调二阶",
                level=2,
                experience=300,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )

    @asynccontextmanager
    async def _noop_lock(_name: str, **_kwargs):
        yield

    saved_locks = env.level_service.locks
    env.level_service.locks = SimpleNamespace(with_lock=_noop_lock)
    try:

        async def _update_threshold(level_id: int, name: str, level: int, experience: int) -> str:
            with env.execution():
                try:
                    await env.level_service.update_level(
                        MemberLevelSaveReqVO(
                            id=str(level_id),
                            name=name,
                            level=level,
                            experience=experience,
                            discount_percent=95,
                            status=StatusEnum.ENABLE.code,
                        )
                    )
                    return "updated"
                except ServiceException as exc:
                    assert exc.error_code in {
                        ErrorCodeConstants.LEVEL_EXPERIENCE_MIN,
                        ErrorCodeConstants.LEVEL_EXPERIENCE_MAX,
                    }
                    return "rejected"

        update_outcomes = await asyncio.wait_for(
            asyncio.gather(
                _update_threshold(mono_lv1_id, "单调一阶", 1, 250),
                _update_threshold(mono_lv2_id, "单调二阶", 2, 200),
            ),
            timeout=15.0,
        )
        assert sorted(update_outcomes) == ["rejected", "updated"]
    finally:
        env.level_service.locks = saved_locks

    with env.execution():
        all_after_mono = sorted(
            await env.level_mapper.select_list(), key=lambda item: (item.level, item.id)
        )
        assert len(all_after_mono) == 2
        assert all_after_mono[0].experience < all_after_mono[1].experience

    async def _first_save_config(give_point: int) -> None:
        with env.execution():
            await env.config_service.save_config(
                MemberConfigSaveReqVO(
                    point_trade_deduct_enable=True,
                    point_trade_deduct_unit_price=10,
                    point_trade_deduct_max_price=500,
                    point_trade_give_point=give_point,
                    point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                    point_expire_value=30,
                )
            )

    await asyncio.wait_for(
        asyncio.gather(*(_first_save_config(idx) for idx in range(1, 5))),
        timeout=15.0,
    )
    with env.execution():
        configs = await env.config_mapper.select_list()
        assert len(configs) == 1
        assert configs[0].point_trade_give_point in {1, 2, 3, 4}

        lv_disable_id = await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="并发停用等级",
                level=10,
                experience=1000,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv_delete_id = await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="并发删除等级",
                level=20,
                experience=2000,
                discount_percent=90,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv_recalc_del_id = await env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="重算并发删除等级",
                level=30,
                experience=3000,
                discount_percent=85,
                status=StatusEnum.ENABLE.code,
            )
        )
        user_disable = await env.user_mapper.insert(
            MemberUserDO(nickname="并发停用对象", point=0, experience=0, tag_ids=[])
        )
        user_delete = await env.user_mapper.insert(
            MemberUserDO(nickname="并发删除对象", point=0, experience=0, tag_ids=[])
        )
        user_recalc = await env.user_mapper.insert(
            MemberUserDO(nickname="自动重算并发对象", point=0, experience=0, tag_ids=[])
        )

    async def _assign_level(uid: int, level_id: int) -> str:
        with env.execution():
            try:
                await env.level_service.update_user_level(uid, level_id, "并发手调")
                return "assigned"
            except ServiceException as exc:
                if exc.error_code is GlobalErrorCodeConstants.CONFLICT:
                    return "conflict"
                if exc.error_code is ErrorCodeConstants.LEVEL_NOT_EXISTS:
                    return "missing"
                raise

    async def _disable_level() -> str:
        with env.execution():
            await env.level_service.update_level_status(lv_disable_id, StatusEnum.DISABLE.code)
            return "disabled"

    async def _delete_level(target_lv_id: int) -> str:
        with env.execution():
            try:
                await env.level_service.delete_level(target_lv_id)
                return "deleted"
            except ServiceException as exc:
                assert exc.error_code is ErrorCodeConstants.LEVEL_HAS_USER
                return "has_user"

    async def _recalc_upgrade() -> None:
        with env.execution():
            await env.level_service.add_experience(
                user_recalc.id,
                3500,
                MemberExperienceBizTypeEnum.ORDER_GIVE,
                "real-recalc-race-1",
            )

    assign_res, disable_res = await asyncio.wait_for(
        asyncio.gather(_assign_level(user_disable.id, lv_disable_id), _disable_level()),
        timeout=15.0,
    )
    assert disable_res == "disabled"
    assert assign_res in {"assigned", "conflict"}
    with env.execution():
        u_after_disable = await env.user_mapper.select_by_id(user_disable.id)
        lv_after_disable = await env.level_mapper.select_by_id(lv_disable_id)
        assert u_after_disable is not None and lv_after_disable is not None
        assert lv_after_disable.status == StatusEnum.DISABLE.code
        if assign_res == "conflict":
            assert u_after_disable.level_id is None
        else:
            assert u_after_disable.level_id == lv_disable_id

    assign_del_res, del_res = await asyncio.wait_for(
        asyncio.gather(_assign_level(user_delete.id, lv_delete_id), _delete_level(lv_delete_id)),
        timeout=15.0,
    )
    with env.execution():
        u_after_del = await env.user_mapper.select_by_id(user_delete.id)
        lv_after_del = await env.level_mapper.select_by_id(lv_delete_id)
        assert u_after_del is not None
        if del_res == "deleted":
            assert assign_del_res == "missing"
            assert u_after_del.level_id is None
            assert lv_after_del is None
        else:
            assert del_res == "has_user"
            assert assign_del_res == "assigned"
            assert u_after_del.level_id == lv_delete_id
            assert lv_after_del is not None

    # 自动升级重算 vs 并发删除目标等级：绝不留下指向已删除等级的悬空 level_id
    _, recalc_del_res = await asyncio.wait_for(
        asyncio.gather(_recalc_upgrade(), _delete_level(lv_recalc_del_id)),
        timeout=15.0,
    )
    with env.execution():
        u_after_recalc = await env.user_mapper.select_by_id(user_recalc.id)
        lv_after_recalc = await env.level_mapper.select_by_id(lv_recalc_del_id)
        assert u_after_recalc is not None
        if recalc_del_res == "deleted":
            assert lv_after_recalc is None
            assert u_after_recalc.level_id != lv_recalc_del_id
        else:
            assert recalc_del_res == "has_user"
            assert lv_after_recalc is not None
            assert u_after_recalc.level_id == lv_recalc_del_id


@pytest.mark.asyncio
async def test_real_mysql_experience_concurrency_and_conservation(monkeypatch):
    """真 MySQL 验证经验并发双写唯一约束、超扣竞争与等级回落守恒。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_lv_",
        purpose="member_experience_conservation",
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
                MemberLevelDO,
                MemberLevelRecordDO,
                MemberExperienceRecordDO,
            ):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_level_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_experience_conservation_suite(env)
            await _run_real_db_level_and_config_concurrency_suite(env)


@pytest.mark.asyncio
async def test_real_postgresql_experience_concurrency_and_conservation(monkeypatch):
    """真 PostgreSQL 验证经验并发双写唯一约束、超扣竞争与等级回落守恒。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_lv_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_experience_conservation:postgresql",
    )
    tables = [
        model.__table__
        for model in (
            MemberUserDO,
            MemberConfigDO,
            MemberLevelDO,
            MemberLevelRecordDO,
            MemberExperienceRecordDO,
        )
    ]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_level_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_experience_conservation_suite(env)
            await _run_real_db_level_and_config_concurrency_suite(env)


@pytest.mark.unit
async def test_delete_level_uses_select_count_by_level_id(level_env, monkeypatch):
    """删除等级应调用 MemberUserMapper.select_count_by_level_id 统计归属会员数。"""
    spy = AsyncMock(wraps=level_env.user_mapper.select_count_by_level_id)
    monkeypatch.setattr(level_env.user_mapper, "select_count_by_level_id", spy)

    with level_env.execution():
        lv_used = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="黑金",
                level=1,
                experience=100,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv_empty = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="钻石",
                level=2,
                experience=500,
                discount_percent=90,
                status=StatusEnum.ENABLE.code,
            )
        )
        await level_env.user_mapper.insert(
            MemberUserDO(
                nickname="等级引用校验员", level_id=lv_used, point=0, experience=100, tag_ids=[]
            )
        )

        with pytest.raises(ServiceException) as err:
            await level_env.level_service.delete_level(lv_used)
        assert err.value.error_code is ErrorCodeConstants.LEVEL_HAS_USER

        await level_env.level_service.delete_level(lv_empty)
        assert await level_env.level_service.get_level(lv_empty) is None

    assert [call.args for call in spy.await_args_list] == [(lv_used,), (lv_empty,)]


@pytest.mark.unit
async def test_level_manual_assign_rejects_disabled_level_and_validates_public_images(level_env):
    """手调等级拒绝停用等级并校验等级图标与背景图须为本系统公开图片，同时校验整型上界。"""
    from pydantic import ValidationError

    # 1) 等级与经验整型上界拒绝超 int32 值
    with pytest.raises(ValidationError):
        MemberLevelSaveReqVO(
            name="超界等级",
            level=2_147_483_648,
            experience=100,
            discount_percent=95,
            status=StatusEnum.ENABLE.code,
        )
    with pytest.raises(ValidationError):
        MemberLevelSaveReqVO(
            name="超界经验",
            level=1,
            experience=2_147_483_648,
            discount_percent=95,
            status=StatusEnum.ENABLE.code,
        )

    # 空白图标/背景图自动归一化为 None
    normalized_vo = MemberLevelSaveReqVO(
        name="归一化测试",
        level=1,
        experience=100,
        discount_percent=95,
        icon="   ",
        background_url="",
        status=StatusEnum.ENABLE.code,
    )
    assert normalized_vo.icon is None
    assert normalized_vo.background_url is None

    approved_urls = {
        "https://files.example.test/admin-api/infra/file/1/get/usage/public-image/gold.png",
        "https://files.example.test/admin-api/infra/file/1/get/usage/public-image/bg.webp",
    }
    level_env.level_service.file_api = SimpleNamespace(
        is_public_image_url=AsyncMock(side_effect=lambda url: url in approved_urls)
    )

    with level_env.execution():
        # 2) 创建与更新拒绝未授权的外部或私有图标/背景图
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="外链图等级",
                    level=1,
                    experience=100,
                    discount_percent=95,
                    icon="https://evil.example.com/icon.png",
                    status=StatusEnum.ENABLE.code,
                )
            )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="外链背景等级",
                    level=1,
                    experience=100,
                    discount_percent=95,
                    background_url="https://files.example.test/admin-api/infra/file/1/get/private/bg.png",
                    status=StatusEnum.ENABLE.code,
                )
            )

        lv_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="合规等级",
                level=1,
                experience=100,
                discount_percent=95,
                icon="https://files.example.test/admin-api/infra/file/1/get/usage/public-image/gold.png",
                background_url="https://files.example.test/admin-api/infra/file/1/get/usage/public-image/bg.webp",
                status=StatusEnum.ENABLE.code,
            )
        )
        with pytest.raises(IllegalArgumentException):
            await level_env.level_service.update_level(
                MemberLevelSaveReqVO(
                    id=str(lv_id),
                    name="合规等级",
                    level=1,
                    experience=100,
                    discount_percent=95,
                    icon="https://evil.example.com/updated.png",
                    status=StatusEnum.ENABLE.code,
                )
            )

        # 3) 停用后禁止管理员手动分配给会员
        await level_env.level_service.update_level_status(lv_id, StatusEnum.DISABLE.code)
        disabled_lv = await level_env.level_service.get_level(lv_id)
        assert disabled_lv is not None and disabled_lv.status == StatusEnum.DISABLE.code
        assert disabled_lv.name == "合规等级"

        user = await level_env.user_mapper.insert(
            MemberUserDO(nickname="手调停用等级会员", point=0, experience=0, tag_ids=[])
        )
        with pytest.raises(ServiceException) as disabled_err:
            await level_env.level_service.update_user_level(user.id, lv_id, "误分配停用等级")
        assert disabled_err.value.error_code is GlobalErrorCodeConstants.CONFLICT
        unchanged = await level_env.user_mapper.select_by_id(user.id)
        assert unchanged is not None and unchanged.level_id is None


@pytest.mark.unit
async def test_member_config_expire_bounds_and_first_write_unique_violation_recovery(
    level_env, monkeypatch
):
    """积分配置入口拦截越界过期天数/月数与非零无效值，并发首写唯一冲突后转为锁定更新。"""
    from pydantic import ValidationError

    for bad_payload in (
        {
            "point_trade_deduct_enable": False,
            "point_trade_deduct_unit_price": 0,
            "point_trade_deduct_max_price": 0,
            "point_trade_give_point": 0,
            "point_expire_type": MemberPointExpireTypeEnum.FIXED_DAYS.code,
            "point_expire_value": 4_000_000,
        },
        {
            "point_trade_deduct_enable": False,
            "point_trade_deduct_unit_price": 0,
            "point_trade_deduct_max_price": 0,
            "point_trade_give_point": 0,
            "point_expire_type": MemberPointExpireTypeEnum.FIXED_MONTHS.code,
            "point_expire_value": 100_000,
        },
        {
            "point_trade_deduct_enable": False,
            "point_trade_deduct_unit_price": 0,
            "point_trade_deduct_max_price": 0,
            "point_trade_give_point": 0,
            "point_expire_type": MemberPointExpireTypeEnum.NEVER.code,
            "point_expire_value": 10,
        },
        {
            "point_trade_deduct_enable": True,
            "point_trade_deduct_unit_price": 2_147_483_648,
            "point_trade_deduct_max_price": 0,
            "point_trade_give_point": 0,
            "point_expire_type": MemberPointExpireTypeEnum.NEVER.code,
            "point_expire_value": 0,
        },
    ):
        with pytest.raises(ValidationError):
            MemberConfigSaveReqVO(**bad_payload)

    with level_env.execution():
        # 绕过 VO 构造非法超大过期天数时，服务保存层同样拒绝
        bad_vo = MemberConfigSaveReqVO.model_construct(
            point_trade_deduct_enable=False,
            point_trade_deduct_unit_price=0,
            point_trade_deduct_max_price=0,
            point_trade_give_point=0,
            point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
            point_expire_value=4_000_000,
        )
        with pytest.raises(IllegalArgumentException):
            await level_env.config_service.save_config(bad_vo)

        # 模拟并发首写唯一冲突：先插入已提交记录，再令首次事务抛 UNIQUE_VIOLATION，应回落为锁定更新
        await level_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=False,
                point_trade_deduct_unit_price=0,
                point_trade_deduct_max_price=0,
                point_trade_give_point=1,
                point_expire_type=MemberPointExpireTypeEnum.NEVER.code,
                point_expire_value=0,
            )
        )
        monkeypatch.setattr(
            level_env.config_service,
            "_save_config_tx",
            AsyncMock(
                side_effect=DatabaseException(
                    DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_config_active"
                )
            ),
        )
        await level_env.config_service.save_config(
            MemberConfigSaveReqVO(
                point_trade_deduct_enable=True,
                point_trade_deduct_unit_price=10,
                point_trade_deduct_max_price=500,
                point_trade_give_point=8,
                point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
                point_expire_value=365,
            )
        )
        saved = await level_env.config_service.get_config()
        assert saved is not None
        assert saved.point_trade_give_point == 8
        assert saved.point_expire_value == 365


@pytest.mark.unit
async def test_level_write_serializes_with_lock_and_validates_locked_rows_only(
    level_env, monkeypatch
):
    """等级新增/修改在事务外持有分布式写锁，并在事务内直接基于锁定行校验单调性而不做二次非锁读。"""
    lock_events: list[str] = []
    mutex = asyncio.Lock()

    @asynccontextmanager
    async def _recording_lock(lock_name: str, **_kwargs):
        lock_events.append(f"acquire:{lock_name}")
        async with mutex:
            assert not level_env.database.in_transaction()
            try:
                yield
            finally:
                assert not level_env.database.in_transaction()
                lock_events.append(f"release:{lock_name}")

    level_env.level_service.locks = SimpleNamespace(with_lock=_recording_lock)

    assert hasattr(level_env.level_mapper, "select_all_for_update")
    assert not hasattr(level_env.level_mapper, "select_all_ids_from_primary")
    assert not hasattr(level_env.level_mapper, "select_all_from_primary")

    with level_env.execution():
        lv1_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="青铜",
                level=1,
                experience=100,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv2_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="白银",
                level=2,
                experience=300,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        assert lock_events == [
            "acquire:member:level:config",
            "release:member:level:config",
            "acquire:member:level:config",
            "release:member:level:config",
        ]

        # 模拟事务内锁定读返回已更新的最新阈值（Lv1=250），验证校验直接使用锁定行并拦截 Lv2->200
        locked_snapshot = [
            MemberLevelDO(
                id=lv1_id,
                name="青铜",
                level=1,
                experience=250,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            ),
            MemberLevelDO(
                id=lv2_id,
                name="白银",
                level=2,
                experience=300,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            ),
        ]
        monkeypatch.setattr(
            level_env.level_mapper,
            "select_all_for_update",
            AsyncMock(return_value=locked_snapshot),
        )
        with pytest.raises(ServiceException) as mono_err:
            await level_env.level_service.update_level(
                MemberLevelSaveReqVO(
                    id=str(lv2_id),
                    name="白银",
                    level=2,
                    experience=200,
                    discount_percent=95,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert mono_err.value.error_code is ErrorCodeConstants.LEVEL_EXPERIENCE_MIN


@pytest.mark.unit
async def test_recalculated_level_locks_levels_against_concurrent_disable_or_delete(
    level_env, monkeypatch
):
    """经验自动重算写入新等级前须通过锁定当前读复核目标等级，避免落入已停用或已删除等级。"""
    with level_env.execution():
        lv1_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="一阶",
                level=1,
                experience=50,
                discount_percent=98,
                status=StatusEnum.ENABLE.code,
            )
        )
        lv2_id = await level_env.level_service.create_level(
            MemberLevelSaveReqVO(
                name="二阶",
                level=2,
                experience=150,
                discount_percent=95,
                status=StatusEnum.ENABLE.code,
            )
        )
        user_a = await level_env.user_mapper.insert(
            MemberUserDO(nickname="重算并发停用", point=0, experience=0, tag_ids=[])
        )
        user_b = await level_env.user_mapper.insert(
            MemberUserDO(nickname="重算并发删除", point=0, experience=0, tag_ids=[])
        )

        # 场景 1：初始探测读到 Lv2 启用，但锁定当前读时 Lv2 已停用 -> 回落至仍启用的 Lv1
        orig_select_all_for_update = level_env.level_mapper.select_all_for_update

        async def _locked_with_lv2_disabled():
            rows = await orig_select_all_for_update()
            for row in rows:
                if row.id == lv2_id:
                    row.status = StatusEnum.DISABLE.code
            return rows

        monkeypatch.setattr(
            level_env.level_mapper, "select_all_for_update", _locked_with_lv2_disabled
        )
        await level_env.level_service.add_experience(
            user_a.id, 200, MemberExperienceBizTypeEnum.ORDER_GIVE, "recalc-disable-1"
        )
        refreshed_a = await level_env.user_mapper.select_by_id(user_a.id)
        assert refreshed_a is not None
        assert refreshed_a.level_id == lv1_id

        # 场景 2：初始探测读到 Lv2 存在，但锁定当前读时 Lv2 已被软删除 -> 回落至 Lv1，不写悬空外键
        async def _locked_with_lv2_deleted():
            rows = await orig_select_all_for_update()
            return [row for row in rows if row.id != lv2_id]

        monkeypatch.setattr(
            level_env.level_mapper, "select_all_for_update", _locked_with_lv2_deleted
        )
        await level_env.level_service.calculate_new_level(user_b.id, 200)
        refreshed_b = await level_env.user_mapper.select_by_id(user_b.id)
        assert refreshed_b is not None
        assert refreshed_b.level_id == lv1_id

        # 场景 3：唯一约束冲突于事务外准确映射为 LEVEL_NAME_EXISTS / LEVEL_VALUE_EXISTS
        monkeypatch.setattr(
            level_env.level_service,
            "_create_level_tx",
            AsyncMock(
                side_effect=DatabaseException(
                    DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_level_name"
                )
            ),
        )
        with pytest.raises(ServiceException) as name_err:
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="一阶",
                    level=99,
                    experience=999,
                    discount_percent=95,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert name_err.value.error_code is ErrorCodeConstants.LEVEL_NAME_EXISTS

        with pytest.raises(ServiceException) as level_num_err:
            await level_env.level_service.create_level(
                MemberLevelSaveReqVO(
                    name="全新名称",
                    level=1,
                    experience=999,
                    discount_percent=95,
                    status=StatusEnum.ENABLE.code,
                )
            )
        assert level_num_err.value.error_code is ErrorCodeConstants.LEVEL_VALUE_EXISTS
