from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.enums import UserTypeEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_update_status_req_vo import (
    ApiErrorLogUpdateStatusReqVO,
)
from module_infra.dal.dataobject.logger.api_error_log_do import ApiErrorLogDO
from module_infra.dal.mapper.logger.api_error_log_mapper import ApiErrorLogMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.logger.api_error_log_process_status_enum import (
    ApiErrorLogProcessStatusEnum,
)
from module_infra.service.logger.api_error_log_service_impl import ApiErrorLogServiceImpl


@pytest.mark.unit
@pytest.mark.parametrize("bad_status", [0, -1, 3, 99, True, False, "invalid"])
def test_error_log_update_status_vo_rejects_non_terminal_and_invalid_values(bad_status):
    """更新错误日志状态入口仅接受 DONE(1) 或 IGNORE(2)，拒绝 INIT(0)、布尔与越界整数。"""
    with pytest.raises(ValidationError):
        ApiErrorLogUpdateStatusReqVO(id="1024", process_status=bad_status)


@pytest.mark.unit
@pytest.mark.parametrize(
    "valid_status",
    [ApiErrorLogProcessStatusEnum.DONE.code, ApiErrorLogProcessStatusEnum.IGNORE.code, "1", "2"],
)
def test_error_log_update_status_vo_accepts_terminal_statuses(valid_status):
    """合法终态（含 Query 字符串形式）通过 VO 校验。"""
    vo = ApiErrorLogUpdateStatusReqVO(id="1024", process_status=valid_status)
    assert vo.process_status in {1, 2}


@pytest.mark.unit
async def test_error_log_conditional_terminal_update_prevents_overwrite_and_rejects_invalid(
    tmp_path, monkeypatch
):
    """服务层按 INIT 条件更新并验影响行数：首次成功、重复或并发写被拒且不覆盖先到终态，缺行报不存在。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'error-log-terminal.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(ApiErrorLogDO.__table__.create)
    finally:
        await schema.dispose()

    values = ConfigFactory.values()
    db_cfg = values["config"]["models"]["database"]
    db_cfg.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=33,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    pages = ConfigFactory.build(PageSettings, "page", fetch_all_enabled=True)
    database = SessionProvider(DatabaseSettings.model_validate(db_cfg))
    await database.open()
    try:
        monkeypatch.setattr(ApplicationContext, "lookup", staticmethod(lambda _cls: database))
        mapper = ApiErrorLogMapper()
        mapper.session_provider = database
        mapper.paginator = SqlPaginator(pages)

        service = ApiErrorLogServiceImpl()
        service.api_error_log_mapper = mapper
        service.database = database

        now = datetime.now(UTC).replace(tzinfo=None)
        with database.scope(account_id="1"):
            async with database.transaction():
                await mapper.insert(
                    ApiErrorLogDO(
                        id=501,
                        trace_id="trace-1",
                        user_id=1,
                        user_type=UserTypeEnum.ADMIN.code,
                        application_name="app",
                        request_method="GET",
                        request_url="/demo",
                        request_params={},
                        user_ip="127.0.0.1",
                        user_agent="pytest",
                        exception_time=now,
                        exception_name="RuntimeError",
                        exception_message="boom",
                        exception_root_cause_message="",
                        exception_stack_trace="trace",
                        exception_class_name="builtins",
                        exception_file_name="x.py",
                        exception_method_name="f",
                        exception_line_number=1,
                        process_status=ApiErrorLogProcessStatusEnum.INIT.code,
                    )
                )

            # 绕过 VO 直接传入 INIT 或越界值在服务层同样拒绝
            for bad in (0, 99, True):
                with pytest.raises(IllegalArgumentException):
                    await service.update_api_error_log_process(501, bad, 10)

            # 不存在的日志报 NOT_FOUND
            with pytest.raises(ServiceException) as missing:
                await service.update_api_error_log_process(
                    9999, ApiErrorLogProcessStatusEnum.DONE.code, 10
                )
            assert missing.value.error_code is ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND

            # 首次终态流转成功
            await service.update_api_error_log_process(
                501, ApiErrorLogProcessStatusEnum.DONE.code, 10
            )
            # 第二次尝试覆盖为 IGNORE 失败且保留首次处理人与状态
            with pytest.raises(ServiceException) as processed:
                await service.update_api_error_log_process(
                    501, ApiErrorLogProcessStatusEnum.IGNORE.code, 20
                )
            assert processed.value.error_code is ErrorCodeConstants.API_ERROR_LOG_PROCESSED

            # 模拟并发竞态：即使前置读取仍看见 INIT，条件更新返回 0 行时仍必须报已处理且不覆写
            stale_init_row = ApiErrorLogDO(
                id=501,
                process_status=ApiErrorLogProcessStatusEnum.INIT.code,
            )
            original_select = mapper.select_by_id
            monkeypatch.setattr(mapper, "select_by_id", AsyncMock(return_value=stale_init_row))
            with pytest.raises(ServiceException) as race_err:
                await service.update_api_error_log_process(
                    501, ApiErrorLogProcessStatusEnum.IGNORE.code, 30
                )
            assert race_err.value.error_code is ErrorCodeConstants.API_ERROR_LOG_PROCESSED
            monkeypatch.setattr(mapper, "select_by_id", original_select)

            async with database.read_session(force_primary=True) as session:
                stored = await session.scalar(select(ApiErrorLogDO).where(ApiErrorLogDO.id == 501))
            assert stored.process_status == ApiErrorLogProcessStatusEnum.DONE.code
            assert stored.process_user_id == 10
    finally:
        await database.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_concurrent_error_log_terminal_status_allows_single_winner(
    admin_client, infra_database
):
    """真 MySQL：非法终态被入口拦截，并发更新同一 INIT 错误日志仅一人成功且不覆盖结果。"""
    suffix = uuid4().hex[:8]
    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "INSERT INTO infra_api_error_log "
            "(trace_id, user_id, user_type, application_name, request_method, request_url, "
            "request_params, user_ip, user_agent, exception_time, exception_name, "
            "exception_message, exception_root_cause_message, exception_stack_trace, "
            "exception_class_name, exception_file_name, exception_method_name, "
            "exception_line_number, process_status, process_time, process_user_id, "
            "creator, create_time, updater, update_time, deleted) "
            "VALUES (%s, 1, 2, 'dushan-ai-native', 'GET', %s, '{}', '127.0.0.1', 'pytest', "
            "UTC_TIMESTAMP(), 'RuntimeError', 'boom', '', 'trace', 'builtins', 'x.py', 'f', "
            "1, 0, NULL, NULL, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0)",
            (f"race-{suffix}", f"/race/{suffix}"),
        )
        log_id = str(int(cursor.lastrowid))

    # 1. 非法目标状态（0 与 99）在入口被 422 拒绝
    for bad_status in (0, 99):
        rejected = (
            await admin_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": log_id, "processStatus": bad_status},
            )
        ).json()
        assert rejected["code"] == 422, rejected

    # 2. 并发提交 DONE(1) 与 IGNORE(2)，恰好一个成功、另一个报 API_ERROR_LOG_PROCESSED
    async with asyncio.timeout(30):
        resp_done, resp_ignore = await asyncio.gather(
            admin_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": log_id, "processStatus": ApiErrorLogProcessStatusEnum.DONE.code},
            ),
            admin_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": log_id, "processStatus": ApiErrorLogProcessStatusEnum.IGNORE.code},
            ),
        )
    codes = sorted([resp_done.json()["code"], resp_ignore.json()["code"]])
    assert codes == sorted([0, ErrorCodeConstants.API_ERROR_LOG_PROCESSED.code]), (
        resp_done.json(),
        resp_ignore.json(),
    )

    winner_status = (
        ApiErrorLogProcessStatusEnum.DONE.code
        if resp_done.json()["code"] == 0
        else ApiErrorLogProcessStatusEnum.IGNORE.code
    )
    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT process_status, process_user_id FROM infra_api_error_log WHERE id = %s",
            (int(log_id),),
        )
        row = cursor.fetchone()
    assert row is not None
    assert row[0] == winner_status
    assert row[1] is not None
