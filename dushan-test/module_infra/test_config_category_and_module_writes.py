from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from module_infra.controller.admin.config.vo.type.config_type_save_req_vo import (
    ConfigTypeSaveReqVO,
)
from module_infra.controller.admin.online.vo.online_info_req_vo import OnlineInfoReqVO
from module_infra.dal.dataobject.config.infra_config_data_do import InfraConfigDataDO
from module_infra.dal.dataobject.config.infra_config_type_do import InfraConfigTypeDO
from module_infra.dal.mapper.config.config_data_mapper import ConfigDataMapper
from module_infra.dal.mapper.config.config_type_mapper import ConfigTypeMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.config.config_data_service_impl import ConfigDataServiceImpl
from module_infra.service.config.config_type_service_impl import ConfigTypeServiceImpl
from module_infra.service.online.online_service_impl import OnlineServiceImpl


@pytest.mark.unit
async def test_module_config_write_rejects_unknown_module_unknown_key_and_duplicates_without_partial_write():
    """模块配置写入前先校验整批目标：未知模块、空白键、重复键与混合未知键均直接拒绝且零写入。"""
    existing = InfraConfigDataDO(id=10, type_id=1, key="site.title", value="old")
    update_by_id = AsyncMock()
    schedule_refresh = AsyncMock()

    service = ConfigDataServiceImpl()
    service.config_type_service = SimpleNamespace(
        get_config_types_by_module=AsyncMock(return_value=[])
    )
    service.config_data_mapper = SimpleNamespace(
        select_by_key_in_types=AsyncMock(return_value=None),
        update_by_id=update_by_id,
    )
    service._schedule_refresh = schedule_refresh

    with pytest.raises(ServiceException) as exc:
        await ConfigDataServiceImpl.update_value_by_module.__wrapped__(
            service, "missing-module", "site.title", "new"
        )
    assert exc.value.error_code == ErrorCodeConstants.CONFIG_TYPE_NOT_EXISTS

    with pytest.raises(ServiceException) as exc:
        await ConfigDataServiceImpl.batch_update_values_by_module.__wrapped__(
            service, "missing-module", [("site.title", "new")]
        )
    assert exc.value.error_code == ErrorCodeConstants.CONFIG_TYPE_NOT_EXISTS

    service.config_type_service.get_config_types_by_module.return_value = [
        InfraConfigTypeDO(id=1, module="system", code="base", status=StatusEnum.ENABLE.code)
    ]

    with pytest.raises(IllegalArgumentException):
        await ConfigDataServiceImpl.batch_update_values_by_module.__wrapped__(service, "system", [])

    async def lookup(type_ids, key):
        assert type_ids == [1]
        return existing if key == "site.title" else None

    service.config_data_mapper.select_by_key_in_types = AsyncMock(side_effect=lookup)

    with pytest.raises(ServiceException) as missing_key:
        await ConfigDataServiceImpl.update_value_by_module.__wrapped__(
            service, "system", "unknown.key", "v"
        )
    assert missing_key.value.error_code == ErrorCodeConstants.CONFIG_DATA_NOT_EXISTS

    # 混合合法键与未知键必须整批拒绝，不能先写入合法键。
    with pytest.raises(ServiceException) as mixed_err:
        await ConfigDataServiceImpl.batch_update_values_by_module.__wrapped__(
            service, "system", [("site.title", "changed"), ("unknown.key", "bad")]
        )
    assert mixed_err.value.error_code == ErrorCodeConstants.CONFIG_DATA_NOT_EXISTS
    assert existing.value == "old"
    update_by_id.assert_not_awaited()
    schedule_refresh.assert_not_awaited()

    # 批量含重复键直接拒绝且零写入。
    with pytest.raises(ServiceException) as dup_err:
        await ConfigDataServiceImpl.batch_update_values_by_module.__wrapped__(
            service, "system", [("site.title", "v1"), ("site.title", "v2")]
        )
    assert dup_err.value.error_code == ErrorCodeConstants.CONFIG_DATA_KEY_DUPLICATE
    update_by_id.assert_not_awaited()
    schedule_refresh.assert_not_awaited()

    # 全部合法时单批写入并触发提交后刷新。
    await ConfigDataServiceImpl.batch_update_values_by_module.__wrapped__(
        service, "system", [("site.title", "v-final")]
    )
    assert existing.value == "v-final"
    update_by_id.assert_awaited_once_with(existing)
    schedule_refresh.assert_awaited_once()


@pytest.mark.unit
async def test_persisted_empty_config_key_fails_fast_instead_of_silent_filtering():
    """持久化配置缺少必有 key 时在各读取路径立刻报错，不静默移除。"""
    corrupt_row = InfraConfigDataDO(
        id=99,
        type_id=1,
        name="损坏配置",
        key="",
        value="123",
        sort=1,
    )
    enabled_type = InfraConfigTypeDO(
        id=1, module="system", name="基础", code="base", status=StatusEnum.ENABLE.code
    )
    service = ConfigDataServiceImpl()
    service.config_type_service = SimpleNamespace(
        get_config_types_by_module=AsyncMock(return_value=[enabled_type]),
        get_config_type_by_code=AsyncMock(return_value=enabled_type),
    )
    service.config_data_mapper = SimpleNamespace(
        select_list_by_type_ids=AsyncMock(return_value=[corrupt_row]),
        select_enabled_list=AsyncMock(return_value=[corrupt_row]),
    )

    with pytest.raises(IllegalArgumentException, match="键不能为空"):
        await service.get_all_by_module("system")
    with pytest.raises(IllegalArgumentException, match="键不能为空"):
        await service.get_values_by_type_code("system", "base")
    with pytest.raises(IllegalArgumentException, match="键不能为空"):
        await service.get_grouped_by_module("system")
    with pytest.raises(IllegalArgumentException, match="键不能为空"):
        await service.get_config_map()


@pytest.mark.unit
async def test_disabling_config_category_hides_runtime_reads_and_schedules_post_commit_refresh(
    tmp_path, monkeypatch
):
    """停用配置分类后，按编码/按键/模块/全量快照全部一致排除，后台按 ID 查询独立保留，且分类变更触发提交后刷新。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'config-consistency.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(InfraConfigTypeDO.__table__.create)
            await conn.run_sync(InfraConfigDataDO.__table__.create)
    finally:
        await schema.dispose()

    values = ConfigFactory.values()
    db_cfg = values["config"]["models"]["database"]
    db_cfg.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=31,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    pages = ConfigFactory.build(PageSettings, "page", fetch_all_enabled=True)
    database = SessionProvider(DatabaseSettings.model_validate(db_cfg))
    await database.open()
    try:
        monkeypatch.setattr(ApplicationContext, "lookup", staticmethod(lambda _cls: database))
        type_mapper = ConfigTypeMapper()
        type_mapper.session_provider = database
        type_mapper.paginator = SqlPaginator(pages)

        data_mapper = ConfigDataMapper()
        data_mapper.session_provider = database
        data_mapper.paginator = SqlPaginator(pages)

        refreshed_snapshots: list[dict] = []

        class _FakeProvider:
            async def refresh_external(self, loader):
                refreshed_snapshots.append(await loader())
                return SimpleNamespace(listener_errors=())

        class _FakeWorkloads:
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def scope(self, _capability: str):
                yield

        type_service = ConfigTypeServiceImpl()
        type_service.config_type_mapper = type_mapper
        type_service.config_data_mapper = data_mapper
        type_service.config_provider = _FakeProvider()
        type_service.database = database
        type_service.config_settings = SimpleNamespace(reload_enabled=True)
        type_service.workloads = _FakeWorkloads()

        data_service = ConfigDataServiceImpl()
        data_service.config_data_mapper = data_mapper
        data_service.config_type_service = type_service
        data_service.config_provider = type_service.config_provider
        data_service.database = database
        data_service.config_settings = type_service.config_settings
        data_service.workloads = type_service.workloads

        with database.scope(account_id="1"):
            type_row = InfraConfigTypeDO(
                id=101,
                module="infra",
                name="邮件设置",
                code="mail_cfg",
                status=StatusEnum.ENABLE.code,
            )
            data_row = InfraConfigDataDO(
                id=201,
                type_id=101,
                name="发件开关",
                key="mail.enabled",
                value="true",
                visible=True,
                sort=1,
            )
            async with database.transaction():
                await type_mapper.insert(type_row)
                await data_mapper.insert(data_row)

            # 启用态：全部运行时路径均能读到
            assert await data_service.get_value_by_module("infra", "mail.enabled") == "true"
            assert await data_service.get_all_by_module("infra") == {"mail.enabled": "true"}
            assert await data_service.get_values_by_type_code("infra", "mail_cfg") == {
                "mail.enabled": "true"
            }
            assert (await data_service.get_config_by_key("mail.enabled")).value == "true"
            assert await data_service.get_config_map() == {"mail.enabled": True}

            # 通过 update_status 停用分类：提交后自动刷新外部快照且全部运行时路径一致排除
            await type_service.update_status(101, StatusEnum.DISABLE.code)
            assert refreshed_snapshots[-1] == {}
            assert await data_service.get_value_by_module("infra", "mail.enabled") is None
            assert await data_service.get_all_by_module("infra") == {}
            assert await data_service.get_values_by_type_code("infra", "mail_cfg") == {}
            assert await data_service.get_config_by_key("mail.enabled") is None
            assert await data_service.get_config_map() == {}
            # 后台按 ID 查看保持独立可用
            assert (await data_service.get_config(201)).key == "mail.enabled"

            # 通过 update_config_type 重新启用分类：提交后再次刷新，配置恢复可见
            await type_service.update_config_type(
                ConfigTypeSaveReqVO(
                    id="101",
                    name="邮件设置",
                    code="mail_cfg",
                    module="infra",
                    status=StatusEnum.ENABLE.code,
                )
            )
            assert refreshed_snapshots[-1] == {"mail.enabled": True}
            assert (await data_service.get_config_by_key("mail.enabled")).value == "true"
    finally:
        await database.close()


@pytest.mark.unit
@pytest.mark.parametrize("bad_ip", ["内网IP", "localhost", "999.999.999.999", "127.0.0.1 ", " "])
async def test_online_ip_filter_rejects_localized_labels_and_invalid_addresses(bad_ip):
    """在线用户筛选入口拒绝本地化标签及非法 IP 地址，合法 IPv4/IPv6 与空筛选正常通过。"""
    with pytest.raises(ValidationError) as raised:
        OnlineInfoReqVO(ipaddr=bad_ip)
    assert raised.value.errors()[0]["type"] == "validation.infra.online.ip_invalid"

    rows = [
        SimpleNamespace(
            family_id="fam-1",
            username="alice",
            nickname="爱丽丝",
            dept_name="研发部",
            ipaddr="127.0.0.1",
            login_location="内网IP",
            browser="Chrome",
            os="Windows",
            login_time=datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            family_id="fam-2",
            username="bob",
            nickname="鲍勃",
            dept_name="研发部",
            ipaddr="10.0.0.8",
            login_location="内网IP",
            browser="Chrome",
            os="Linux",
            login_time=datetime(2026, 12, 13, 12, 5, tzinfo=timezone.utc),
        ),
    ]
    service = OnlineServiceImpl()
    service.sessions = SimpleNamespace(list_sessions=AsyncMock(return_value=rows))

    # 直接绕过 VO 调用服务同样拒绝非法 IP，不得将“内网IP”改写为 127.0.0.1。
    with pytest.raises(IllegalArgumentException) as raised:
        await service.get_online_list(SimpleNamespace(ipaddr=bad_ip, user_name=None))
    assert raised.value.message_key == "validation.infra.online.ip_invalid"
    service.sessions.list_sessions.assert_not_awaited()

    assert OnlineInfoReqVO(ipaddr="").ipaddr is None
    matched = await service.get_online_list(OnlineInfoReqVO(ipaddr="127.0.0.1"))
    assert [item.user_name for item in matched] == ["alice"]
    all_rows = await service.get_online_list(OnlineInfoReqVO(ipaddr=""))
    assert [item.user_name for item in all_rows] == ["alice", "bob"]


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_disabling_config_category_hides_value_and_refreshes_snapshot(
    admin_client, infra_app
):
    """真 MySQL/Redis：停用配置分类后按键读取、分类读取与运行时配置快照保持一致。"""
    from module_infra.service.config.config_data_service import ConfigDataService

    suffix = uuid4().hex[:8]
    code = f"cat_{suffix}"
    key = f"live.cfg.{suffix}"
    created_type = (
        await admin_client.post(
            "/admin-api/infra/config/type/create",
            json={"name": "Cat" + suffix, "code": code, "module": "infra", "status": 1},
        )
    ).json()
    assert created_type["code"] == 0, created_type
    type_id = created_type["data"]

    created_cfg = (
        await admin_client.post(
            "/admin-api/infra/config/create",
            json={
                "typeId": type_id,
                "name": "LiveCfg",
                "key": key,
                "value": "enabled-val",
                "visible": True,
                "sort": 1,
            },
        )
    ).json()
    assert created_cfg["code"] == 0, created_cfg
    cfg_id = created_cfg["data"]

    try:
        before = (
            await admin_client.get("/admin-api/infra/config/get-value-by-key", params={"key": key})
        ).json()
        assert before["code"] == 0 and before["data"] == "enabled-val", before

        disabled = (
            await admin_client.put(
                "/admin-api/infra/config/type/update-status",
                json={"id": type_id, "status": 0},
            )
        ).json()
        assert disabled["code"] == 0, disabled

        after = (
            await admin_client.get("/admin-api/infra/config/get-value-by-key", params={"key": key})
        ).json()
        assert after["code"] == 0 and after["data"] is None, after

        application = infra_app.state.application_context
        with application.execution(), infra_app.state.database.scope():
            svc = application.container.get(ConfigDataService)
            assert await svc.get_values_by_type_code("infra", code) == {}
            assert key not in await svc.get_config_map()
            assert (await svc.get_config(int(cfg_id))).value == "enabled-val"
    finally:
        await admin_client.delete("/admin-api/infra/config/delete", params={"id": cfg_id})
        await admin_client.delete("/admin-api/infra/config/type/delete", params={"id": type_id})
