from contextlib import asynccontextmanager
from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.routing import _iter_routes_with_context
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ServiceException
from framework.common.page import PageSettings
from framework.common.schemas.request import IdReqVO
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseSettings, SessionProvider
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.public import ExcelWriter
from framework.starter_security.public import SecurityRealm, SecurityService
from framework.starter_web.config.response_settings import ResponseSettings
from framework.starter_web.public import FileResult, RoutePolicy
from module_infra.api.file.file_api import FileApi
from module_infra.controller.admin.job.job_log_controller import JobLogController
from module_infra.controller.admin.job.vo.log.job_log_export_req_vo import JobLogExportReqVO
from module_infra.controller.admin.job.vo.log.job_log_page_req_vo import JobLogPageReqVO
from module_infra.dal.dataobject.job.job_do import JobDO
from module_infra.dal.dataobject.job.job_log_do import JobLogDO
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.dal.mapper.job.job_log_mapper import JobLogMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.service.file.file_config_service import FileConfigService
from module_infra.service.file.file_service import FileService
from module_infra.service.job.job_log_service_impl import JobLogServiceImpl


def test_infra_routes_import():
    from module_infra.router import routers

    paths = {
        context.path
        for router in routers
        for route, context in _iter_routes_with_context(router.routes)
    }
    assert "/admin-api/infra/file/delete-by-keys" in paths
    assert not any(path.startswith("/weapp-api/infra") for path in paths)


@pytest.mark.asyncio(loop_scope="module")
async def test_system_and_infra_real_app_routes_and_openapi(infra_app, admin_client):
    paths = infra_app.openapi()["paths"]
    assert "/admin-api/system/auth/login" in paths
    assert "/admin-api/infra/file/delete-by-keys" in paths
    assert not any(path.startswith("/weapp-api/infra") for path in paths)
    parameters = paths["/admin-api/infra/file/delete-by-keys"]["delete"]["parameters"]
    keys = next(p for p in parameters if p["name"] == "keys")
    assert keys["required"] is True
    assert keys["schema"]["type"] == "array"
    assert keys["schema"]["items"]["type"] == "string"
    assert keys["schema"]["minItems"] == 1


async def config(client):
    result = (
        await client.post(
            "/admin-api/infra/file/config/create",
            json={"name": uuid4().hex, "storage": 1, "config": {"domain": "http://testserver"}},
        )
    ).json()
    assert result["code"] == 0, result
    return int(result["data"])


@asynccontextmanager
async def services(app, client):
    application = app.state.application_context
    with application.execution(), app.state.database.scope():
        async with application.container.get(SecurityService).authorized(
            client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            yield application.container


@pytest.mark.asyncio(loop_scope="module")
async def test_batch_keys_preserve_comma_whitespace_and_repeated_query(
    admin_client, infra_app, infra_database
):
    identifier = await config(admin_client)
    keys = ["a,b.txt", "a", "b.txt", " leading-and-trailing ", "one.txt", "two.txt"]
    async with services(infra_app, admin_client) as container:
        service = container.get(FileService)
        for key in keys:
            await service.create_file(
                content=key.encode(),
                visibility=FileVisibilityEnum.PRIVATE,
                name=key,
                path=key,
                config_id=identifier,
            )
    for selected in ([keys[0]], [keys[3]], keys[4:]):
        result = (
            await admin_client.delete(
                "/admin-api/infra/file/delete-by-keys",
                params=[("configId", str(identifier)), *(("keys", key) for key in selected)],
            )
        ).json()
        assert result["code"] == 0 and result["data"] == len(selected), result
    with infra_database[2].cursor() as cursor:
        for table, field in (("infra_file", "storage_path"), ("infra_file_content", "path")):
            cursor.execute(
                f"SELECT {field} FROM {table} WHERE config_id=%s AND deleted=0", (identifier,)
            )
            assert {row[0] for row in cursor.fetchall()} == {"a", "b.txt"}
    for params in (
        {"configId": str(identifier)},
        {"configId": str(identifier), "keys": []},
        {"configId": str(identifier), "keys": [""]},
    ):
        result = (
            await admin_client.delete("/admin-api/infra/file/delete-by-keys", params=params)
        ).json()
        assert result["code"] == 422, result


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("operation", ["delete", "rename", "path_api"])
async def test_file_identity_includes_configuration(
    operation, admin_client, infra_app, infra_database
):
    identifiers = [await config(admin_client), await config(admin_client)]
    key = "same.txt"
    async with services(infra_app, admin_client) as container:
        service = container.get(FileService)
        for identifier in identifiers:
            await service.create_file(
                content=str(identifier).encode(),
                visibility=FileVisibilityEnum.PRIVATE,
                name=key,
                path=key,
                config_id=identifier,
            )
        if operation == "path_api":
            api = container.get(FileApi)
            assert await api.delete_file_by_storage_path(identifiers[0], key) is True
            assert await api.delete_file_by_storage_path(identifiers[0], "missing.txt") is False
        elif operation == "delete":
            await service.delete_by_key(identifiers[0], key)
        else:
            await service.rename_object(identifiers[0], key, "changed.txt")
        clients = container.get(FileConfigService)
        other = await clients.get_file_client(identifiers[1])
        assert await other.get_content(key) == str(identifiers[1]).encode()
        selected = await clients.get_file_client(identifiers[0])
        if operation == "rename":
            assert await selected.get_content("changed.txt") == str(identifiers[0]).encode()
        with pytest.raises(FileNotFoundError):
            await selected.get_content(key)
    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT config_id,storage_path FROM infra_file WHERE config_id IN (%s,%s) AND deleted=0",
            identifiers,
        )
        expected = {(identifiers[1], key)}
        if operation == "rename":
            expected.add((identifiers[0], "changed.txt"))
        assert set(cursor.fetchall()) == expected


@pytest.mark.asyncio(loop_scope="module")
async def test_unregistered_objects_and_storage_failure(
    admin_client, infra_app, infra_database, monkeypatch
):
    identifier = await config(admin_client)
    async with services(infra_app, admin_client) as container:
        service = container.get(FileService)
        client = await container.get(FileConfigService).get_file_client(identifier)
        await client.upload("unregistered.txt", b"raw", "text/plain")
        with pytest.raises(ServiceException) as rename_exc:
            await service.rename_object(identifier, "unregistered.txt", "renamed.txt")
        assert rename_exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS
        with pytest.raises(ServiceException) as delete_exc:
            await service.delete_by_key(identifier, "unregistered.txt")
        assert delete_exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS
        assert await client.get_content("unregistered.txt") == b"raw"
        await service.create_file(
            content=b"keep",
            visibility=FileVisibilityEnum.PRIVATE,
            name="keep.txt",
            path="keep.txt",
            config_id=identifier,
        )

        async def fail(*args):
            raise OSError("fixture storage failure")

        monkeypatch.setattr(client, "delete", fail)
        with pytest.raises(OSError, match="fixture storage failure"):
            await service.delete_by_key(identifier, "keep.txt")
        monkeypatch.setattr(client, "rename", fail)
        with pytest.raises(OSError, match="fixture storage failure"):
            await service.rename_object(identifier, "keep.txt", "lost.txt")
        assert await client.get_content("keep.txt") == b"keep"
        assert (
            await container.get(FileMapper).select_by_storage_path(identifier, "keep.txt")
        ).name == "keep.txt"


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize("reverse", [False, True])
async def test_listing_uses_complete_key_and_allows_missing_metadata(
    reverse, admin_client, infra_app
):
    identifier = await config(admin_client)
    async with services(infra_app, admin_client) as container:
        service = container.get(FileService)
        rows = [
            ("x.txt", "Root name.txt", "text/plain"),
            ("dir/x.txt", "Nested name.json", "application/json"),
        ]
        for key, name, mime in reversed(rows) if reverse else rows:
            await service.create_file(
                content=b"content",
                visibility=FileVisibilityEnum.PRIVATE,
                name=name,
                path=key,
                type_hint=mime,
                config_id=identifier,
            )
        client = await container.get(FileConfigService).get_file_client(identifier)
        await client.upload("orphan.txt", b"orphan", "text/plain")
        listed = await service.list_objects(identifier, "", "")
        found = {item.key: (item.name, item.type) for item in listed.objects}
        assert found["x.txt"] == ("Root name.txt", "text/plain")
        assert found["dir/x.txt"] == ("Nested name.json", "application/json")
        assert found["orphan.txt"] == ("orphan.txt", "text/plain")


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize(
    "path, code", [("job", 1001001000), ("job/log", 1001001013), ("config/type", 1001010004)]
)
async def test_missing_details_are_business_results(path, code, admin_client):
    result = (
        await admin_client.get(f"/admin-api/infra/{path}/get", params={"id": "9223372036854775807"})
    ).json()
    assert result["code"] == code, result


@pytest.mark.asyncio(loop_scope="module")
async def test_normal_and_deleted_config_and_log_details(admin_client, infra_database):
    created = (
        await admin_client.post(
            "/admin-api/infra/config/type/create",
            json={"name": "Detail", "code": uuid4().hex, "module": "infra", "status": 1},
        )
    ).json()
    assert created["code"] == 0, created
    identifier = created["data"]
    assert (
        await admin_client.get("/admin-api/infra/config/type/get", params={"id": identifier})
    ).json()["data"]["name"] == "Detail"
    assert (
        await admin_client.delete("/admin-api/infra/config/type/delete", params={"id": identifier})
    ).json()["code"] == 0
    assert (
        await admin_client.get("/admin-api/infra/config/type/get", params={"id": identifier})
    ).json()["code"] == 1001010004
    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "INSERT INTO infra_job (id,name,status,handler_name,handler_param,cron_expression,retry_count,retry_interval,monitor_timeout,creator,create_time,updater,update_time,deleted,parameters,revision,effective_at,max_instances,timeout_seconds,retry_backoff,stop_after_failure) VALUES (991002,'Detail fixture',2,'fixture.detail','{}','0 2 * * *',0,0,NULL,'1',NOW(),'1',NOW(),0,'{}','fixture',UTC_TIMESTAMP(),1,300,1,0)"
        )
        cursor.execute(
            "INSERT INTO infra_job_log (id,job_id,handler_name,execute_index,status,request_id,state,creator,updater,create_time,update_time,begin_time,deleted) VALUES (991001,991002,'fixture',1,1,'fixture','succeeded','1','1',NOW(),NOW(),NOW(),0)"
        )
    result = (
        await admin_client.get("/admin-api/infra/job/log/get", params={"id": "991001"})
    ).json()
    assert result["code"] == 0 and result["data"]["jobId"] == "991002", result
    with infra_database[2].cursor() as cursor:
        cursor.execute("UPDATE infra_job_log SET deleted=1 WHERE id=991001")
    assert (await admin_client.get("/admin-api/infra/job/log/get", params={"id": "991001"})).json()[
        "code"
    ] == 1001001013


@pytest.mark.parametrize("soft_delete_enabled", [True, False])
@pytest.mark.parametrize(
    "filters", [{"job_id": "1"}, {"handler_name": "test.log"}], ids=["job_id", "handler_name"]
)
async def test_job_log_history_filters_deleted_logs_in_detail_page_and_export(
    tmp_path, soft_delete_enabled, filters
):
    """删除任务后保留有效历史，分页和导出分别按任务编号或处理器名称筛选。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'job-logs.sqlite').as_posix()}"
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            for model in (JobDO, JobLogDO):
                await connection.run_sync(model.__table__.create)
    finally:
        await engine.dispose()
    models = ConfigFactory.values()["config"]["models"]
    values = models["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        soft_delete_enabled=soft_delete_enabled,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    pages = ConfigFactory.build(PageSettings, "page", fetch_all_enabled=True)
    database = SessionProvider(DatabaseSettings.model_validate(values))
    await database.open()
    try:
        mapper = JobLogMapper()
        mapper.session_provider = database
        mapper.paginator = SqlPaginator(pages)
        service = JobLogServiceImpl()
        service.job_log_mapper = mapper
        now = datetime.now(UTC).replace(tzinfo=None)
        with database.scope():
            async with database.transaction() as session:
                for job_id, handler_name, log_ids in (
                    (1, "test.log", (11, 12, 13)),
                    (2, "test.other", (14,)),
                ):
                    session.add(
                        JobDO(
                            id=job_id,
                            name=f"任务 {job_id}",
                            status=1,
                            handler_name=handler_name,
                            cron_expression="0 0 * * *",
                            revision="initial",
                            effective_at=now,
                        )
                    )
                    for identifier in log_ids:
                        session.add(
                            JobLogDO(
                                id=identifier,
                                job_id=job_id,
                                handler_name=handler_name,
                                execute_index=1,
                                begin_time=now,
                                status=1,
                                request_id=f"request-{identifier}",
                                state="succeeded",
                            )
                        )
            async with database.transaction() as session:
                job = await session.get(JobDO, 1)
                job.deleted = True
                log = await session.get(JobLogDO, 13)
                log.deleted = True

            detail = await JobLogController.get_job_log(IdReqVO(id="12"), service)
            assert detail.data.id == "12"
            with pytest.raises(ServiceException) as error:
                await JobLogController.get_job_log(IdReqVO(id="13"), service)
            assert error.value.error_code == ErrorCodeConstants.JOB_LOG_NOT_EXISTS

            other = await JobLogController.get_job_log(IdReqVO(id="14"), service)
            assert other.data.job_id == "2"
            page = await service.get_job_log_page(JobLogPageReqVO(**filters, page_size=1))
            assert [row.id for row in page.items] == [12]
            assert page.total == 2
            writer = ExcelWriter(ExcelSettings.model_validate(models["excel"]), pages)
            files = FileResult(ConfigFactory.build(ResponseSettings, "response"))
            response = await JobLogController.export_job_log_excel(
                JobLogExportReqVO(**filters, page_size=1, fields=["id"]), service, writer, files
            )
            content = b"".join([chunk async for chunk in response.body_iterator])
            workbook = load_workbook(BytesIO(content), read_only=True)
            try:
                rows = workbook.active.iter_rows(min_row=2, values_only=True)
                assert list(rows) == [("12",), ("11",)]
            finally:
                workbook.close()
    finally:
        await database.close()
