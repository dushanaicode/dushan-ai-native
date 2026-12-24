from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
    DataSourceConfigSaveReqVO,
)
from module_infra.dal.dataobject.data_source.data_source_config_do import DataSourceConfigDO
from module_infra.dal.mapper.data_source.data_source_config_mapper import DataSourceConfigMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.data_source.data_source_config_service_impl import (
    DataSourceConfigServiceImpl,
)


@pytest.mark.unit
def test_save_req_vo_forbids_disabled_default_data_source():
    """停用状态的数据源在请求解码阶段即禁止设为默认数据源。"""
    with pytest.raises(ValidationError) as raised:
        DataSourceConfigSaveReqVO(
            name="disabled-default",
            url="mysql+aiomysql://root:pass@127.0.0.1:3306/demo",
            status=StatusEnum.DISABLE.code,
            db_type="mysql",
            source_type=1,
            is_default=True,
        )
    assert raised.value.errors()[0]["type"] == "validation.infra.data_source.default_disabled"


@pytest.mark.unit
async def test_default_data_source_switch_disable_guard_and_reenable_probe(tmp_path, monkeypatch):
    """禁止直接停用默认源；原子切换默认可清理旧默认及停用历史默认；重新启用必须复探连接。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'ds-default.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(DataSourceConfigDO.__table__.create)
    finally:
        await schema.dispose()

    values = ConfigFactory.values()
    db_cfg = values["config"]["models"]["database"]
    db_cfg.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=32,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    pages = ConfigFactory.build(PageSettings, "page", fetch_all_enabled=True)
    database = SessionProvider(DatabaseSettings.model_validate(db_cfg))
    await database.open()
    try:
        monkeypatch.setattr(ApplicationContext, "lookup", staticmethod(lambda _cls: database))
        mapper = DataSourceConfigMapper()
        mapper.session_provider = database
        mapper.paginator = SqlPaginator(pages)

        probe_calls: list[str] = []
        probe_fail = False

        async def test_connection(config):
            probe_calls.append(config.url)
            if probe_fail:
                raise ConnectionRefusedError("target unreachable")

        service = DataSourceConfigServiceImpl()
        service.data_source_config_mapper = mapper
        service.data_source_utils = SimpleNamespace(
            test_connection=AsyncMock(side_effect=test_connection)
        )
        service.database = database
        service.database_starter = SimpleNamespace(refresh_sources=AsyncMock())

        with database.scope(account_id="1"):
            id_a = await service.create_data_source_config(
                DataSourceConfigSaveReqVO(
                    name="source-a",
                    url="mysql+aiomysql://root:pass@127.0.0.1:3306/db_a",
                    status=StatusEnum.ENABLE.code,
                    db_type="mysql",
                    source_type=1,
                    is_default=True,
                )
            )
            id_b = await service.create_data_source_config(
                DataSourceConfigSaveReqVO(
                    name="source-b",
                    url="mysql+aiomysql://root:pass@127.0.0.1:3306/db_b",
                    status=StatusEnum.ENABLE.code,
                    db_type="mysql",
                    source_type=1,
                    is_default=False,
                )
            )

            # 1. 直接停用当前默认源 A（无论通过 update_status 还是 update）必须拒绝。
            with pytest.raises(IllegalArgumentException) as raised:
                await service.update_status(id_a, StatusEnum.DISABLE.code)
            assert raised.value.message_key == "infra.data_source.disable_default"
            with pytest.raises(IllegalArgumentException) as raised:
                await service.update_data_source_config(
                    DataSourceConfigSaveReqVO(
                        id=str(id_a),
                        name="source-a",
                        url=None,
                        status=StatusEnum.DISABLE.code,
                        db_type="mysql",
                        source_type=1,
                        is_default=False,
                    )
                )
            assert raised.value.message_key == "infra.data_source.disable_default"
            assert (await mapper.select_by_id(id_a)).status == StatusEnum.ENABLE.code
            assert (await mapper.select_by_id(id_a)).is_default is True

            # 2. 原子将默认切换到 B，之后允许停用原默认 A。
            await service.update_data_source_config(
                DataSourceConfigSaveReqVO(
                    id=str(id_b),
                    name="source-b",
                    url=None,
                    status=StatusEnum.ENABLE.code,
                    db_type="mysql",
                    source_type=1,
                    is_default=True,
                )
            )
            assert (await mapper.select_by_id(id_a)).is_default is False
            assert (await mapper.select_by_id(id_b)).is_default is True

            await service.update_status(id_a, StatusEnum.DISABLE.code)
            assert (await mapper.select_by_id(id_a)).status == StatusEnum.DISABLE.code

            # 3. 停用源重新启用前必须复探连接：不可达时拒绝启用并保持停用态。
            probe_calls.clear()
            probe_fail = True
            with pytest.raises(ServiceException) as exc:
                await service.update_status(id_a, StatusEnum.ENABLE.code)
            assert exc.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
            assert len(probe_calls) == 1
            assert (await mapper.select_by_id(id_a)).status == StatusEnum.DISABLE.code

            # 通过编辑入口不改 URL 重新启用同样触发复探。
            with pytest.raises(ServiceException) as exc2:
                await service.update_data_source_config(
                    DataSourceConfigSaveReqVO(
                        id=str(id_a),
                        name="source-a",
                        url=None,
                        status=StatusEnum.ENABLE.code,
                        db_type="mysql",
                        source_type=1,
                        is_default=False,
                    )
                )
            assert exc2.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
            assert len(probe_calls) == 2
            assert (await mapper.select_by_id(id_a)).status == StatusEnum.DISABLE.code

            # 恢复可达后重新启用成功。
            probe_fail = False
            await service.update_status(id_a, StatusEnum.ENABLE.code)
            assert (await mapper.select_by_id(id_a)).status == StatusEnum.ENABLE.code
    finally:
        await database.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_default_data_source_switch_and_disable_consistency(
    admin_client, infra_database, monkeypatch
):
    """真 MySQL：禁止直接停用默认源，原子切换后允许停用，并发切默认保持单默认唯一约束成立。"""
    resources, schema, connection = infra_database
    suffix = uuid4().hex[:8]
    live_url = f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{schema}?charset=utf8mb4"
    created_ids: list[str] = []
    try:
        # 使用 sourceType=2（从库）避免干扰主库已有默认配置。
        src_a = (
            await admin_client.post(
                "/admin-api/infra/data-source/create",
                json={
                    "name": f"DefA-{suffix}",
                    "url": live_url,
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 2,
                    "isDefault": True,
                },
            )
        ).json()
        assert src_a["code"] == 0, src_a
        id_a = src_a["data"]
        created_ids.append(id_a)

        src_b = (
            await admin_client.post(
                "/admin-api/infra/data-source/create",
                json={
                    "name": f"DefB-{suffix}",
                    "url": live_url,
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 2,
                    "isDefault": False,
                },
            )
        ).json()
        assert src_b["code"] == 0, src_b
        id_b = src_b["data"]
        created_ids.append(id_b)

        # 直接停用默认源 A 必须被拒
        denied = (
            await admin_client.put(
                "/admin-api/infra/data-source/update-status",
                json={"id": id_a, "status": 0},
            )
        ).json()
        assert denied["code"] != 0, denied

        # 两个事务同时申请同类型锁。若先各自锁住目标行，此时就会互相等待。
        barrier = asyncio.Barrier(2)
        lock_sources = DataSourceConfigMapper.select_list_by_source_type_for_update

        async def concurrent_lock(self, source_type):
            await barrier.wait()
            return await lock_sources(self, source_type)

        async def switch(item_id, name):
            return await admin_client.put(
                "/admin-api/infra/data-source/update",
                json={
                    "id": item_id,
                    "name": f"{name}-{suffix}",
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 2,
                    "isDefault": True,
                },
            )

        with monkeypatch.context() as patch:
            patch.setattr(
                DataSourceConfigMapper, "select_list_by_source_type_for_update", concurrent_lock
            )
            async with asyncio.timeout(30):
                r1, r2 = await asyncio.gather(switch(id_b, "DefB"), switch(id_a, "DefA"))
        assert r1.json()["code"] == 0 and r2.json()["code"] == 0, (r1.json(), r2.json())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM infra_data_source_config "
                "WHERE source_type = 2 AND is_default = 1 AND deleted = 0"
            )
            (default_row,) = cursor.fetchall()
            assert str(default_row[0]) in {id_a, id_b}

        # 显式切到 B 为默认后再停用 A
        switched = (
            await admin_client.put(
                "/admin-api/infra/data-source/update",
                json={
                    "id": id_b,
                    "name": f"DefB-{suffix}",
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 2,
                    "isDefault": True,
                },
            )
        ).json()
        assert switched["code"] == 0, switched

        disabled_a = (
            await admin_client.put(
                "/admin-api/infra/data-source/update-status",
                json={"id": id_a, "status": 0},
            )
        ).json()
        assert disabled_a["code"] == 0, disabled_a

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, status, is_default FROM infra_data_source_config "
                "WHERE id IN (%s, %s) AND deleted = 0 ORDER BY id ASC",
                (int(id_a), int(id_b)),
            )
            rows = {str(row[0]): (row[1], bool(row[2])) for row in cursor.fetchall()}
        assert rows[id_a] == (0, False)
        assert rows[id_b] == (1, True)
    finally:
        # 先取消默认位再删除测试数据
        for item_id in reversed(created_ids):
            await admin_client.put(
                "/admin-api/infra/data-source/update",
                json={
                    "id": item_id,
                    "name": f"Cleanup-{suffix}-{item_id}",
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 2,
                    "isDefault": False,
                },
            )
            await admin_client.delete("/admin-api/infra/data-source/delete", params={"id": item_id})


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("switch_default", [False, True], ids=["driver", "default"])
async def test_mysql_update_waits_for_latest_data_source(
    admin_client, infra_database, monkeypatch, switch_default
):
    """第一个 PUT 写完未提交时，第二个 PUT 必须等到行锁释放后再读取省略的值。"""
    _, schema, connection = infra_database
    endpoint = "/admin-api/infra/data-source"
    suffix = uuid4().hex[:8]
    mysql_url = "mysql+aiomysql://example.invalid/db"
    pg_url = "postgresql+asyncpg://example.invalid/db"
    # 只隔离目标库探测和连接池刷新，配置读写和事务均使用真实 MySQL。
    monkeypatch.setattr(DataSourceConfigServiceImpl, "_require_connection", AsyncMock())
    monkeypatch.setattr(DataSourceConfigServiceImpl, "_reload_datasources", AsyncMock())

    async def create(name, default):
        # TiDB 和 MySQL 共用驱动，改类型时旧地址能通过校验，新 PostgreSQL 地址不能。
        fields = {
            "name": f"{name}-{suffix}",
            "status": 1,
            "dbType": "mysql" if switch_default else "tidb",
            "sourceType": 2,
        }
        result = await admin_client.post(
            f"{endpoint}/create", json={**fields, "url": mysql_url, "isDefault": default}
        )
        assert result.json()["code"] == 0
        return {**fields, "id": result.json()["data"]}

    source = await create("original", switch_default)
    if switch_default:
        other = await create("other", False)
        first = {**other, "isDefault": True}
    else:
        first = {**source, "dbType": "postgresql", "url": pg_url}

    written = asyncio.Event()
    release = asyncio.Event()

    async def pause_before_commit(self):
        written.set()
        await release.wait()

    monkeypatch.setattr(DataSourceConfigServiceImpl, "_reload_datasources", pause_before_commit)
    async with asyncio.timeout(15), asyncio.TaskGroup() as tasks:
        writer = tasks.create_task(admin_client.put(f"{endpoint}/update", json=first))
        await written.wait()
        editor = tasks.create_task(
            admin_client.put(
                f"{endpoint}/update", json={**source, "dbType": "mysql", "remark": "编辑备注"}
            )
        )
        # 等待真实锁冲突，避免按固定延时猜测两次请求的先后。
        with connection.cursor() as cursor:
            while not editor.done():
                cursor.execute(
                    "SELECT 1 FROM performance_schema.data_locks WHERE OBJECT_SCHEMA=%s "
                    "AND OBJECT_NAME='infra_data_source_config' AND LOCK_STATUS='WAITING'",
                    (schema,),
                )
                if cursor.fetchone():
                    break
                await asyncio.sleep(0.01)
            assert not editor.done()
        release.set()

    assert writer.result().json()["code"] == 0
    with connection.cursor() as cursor:
        if switch_default:
            cursor.execute(
                "SELECT id FROM infra_data_source_config "
                "WHERE source_type=2 AND is_default=1 AND deleted=0"
            )
            assert cursor.fetchall() == ((int(other["id"]),),)
            assert editor.result().json()["code"] == 0
        else:
            cursor.execute(
                "SELECT db_type, url FROM infra_data_source_config WHERE id=%s", (source["id"],)
            )
            assert cursor.fetchone() == ("postgresql", pg_url)
            assert editor.result().json()["code"] == GlobalErrorCodeConstants.BAD_REQUEST.code
