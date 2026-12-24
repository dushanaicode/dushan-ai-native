from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from framework.starter_di.public import ApplicationContext
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.file.file_config_controller import (
    FileConfigController,
    file_config_controller,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl

pytestmark = pytest.mark.unit


def _build_file_config_app(monkeypatch, existing: FileConfigDO | None = None):
    error_writer = AsyncMock()
    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        error_recorder=ErrorLogRecorder(error_writer),
        debug=False,
    ).register(app)
    app.include_router(file_config_controller)

    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    database = SimpleNamespace(transaction=transaction, after_commit=lambda *a, **kw: None)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: database)

    service = FileConfigServiceImpl()
    service.database = database
    service.mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=existing),
        select_all_for_update=AsyncMock(return_value=[] if existing is None else [existing]),
    )
    service.files = SimpleNamespace(
        select_count_by_config_id=AsyncMock(return_value=0),
        select_public_count_by_config_id=AsyncMock(return_value=0),
    )
    service.factory = SimpleNamespace(evict=AsyncMock())

    for endpoint in (
        FileConfigController.create_file_config,
        FileConfigController.update_file_config,
    ):
        dep = endpoint.__defaults__[0].dependency
        app.dependency_overrides[dep] = lambda: service

    return app, service, error_writer


@pytest.mark.parametrize(
    ("payload", "expected_field"),
    [
        (
            {
                "name": "sftp-missing-known-hosts",
                "storage": 12,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 22,
                    "username": "u",
                    "password": "p",
                },
            },
            "config.knownHosts",
        ),
        (
            {
                "name": "sftp-empty-known-hosts",
                "storage": 12,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 22,
                    "username": "u",
                    "password": "p",
                    "knownHosts": "",
                },
            },
            "config.knownHosts",
        ),
        (
            {
                "name": "ftp-active-mode",
                "storage": 11,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 21,
                    "username": "u",
                    "password": "p",
                    "mode": "PORT",
                },
            },
            "config.mode",
        ),
        (
            {
                "name": "ftp-port-zero",
                "storage": 11,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 0,
                    "username": "u",
                    "password": "p",
                    "mode": "PASV",
                },
            },
            "config.port",
        ),
        (
            {
                "name": "ftp-port-overflow",
                "storage": 11,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 65536,
                    "username": "u",
                    "password": "p",
                    "mode": "PASV",
                },
            },
            "config.port",
        ),
        (
            {
                "name": "unknown-storage",
                "storage": 999,
                "config": {"domain": "https://files.example.test"},
            },
            "storage",
        ),
    ],
)
async def test_create_file_config_invalid_sub_config_returns_422_without_error_log(
    monkeypatch, payload, expected_field
):
    """新增存储配置时，子配置或存储器校验失败返回字段级 422 且不写错误日志。"""
    app, service, error_writer = _build_file_config_app(monkeypatch)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.post("/file/config/create", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 422, body
    fields = [item["field"] for item in body["error"]["fields"]]
    assert expected_field in fields
    error_writer.assert_not_awaited()
    service.mapper.insert.assert_not_awaited()


async def test_update_file_config_invalid_sub_config_returns_422_without_error_log(monkeypatch):
    """编辑存储配置时，子配置校验失败返回字段级 422 且不写错误日志。"""
    existing = FileConfigDO(
        id=10,
        name="ftp-old",
        storage=11,
        config={
            "base_path": "/data",
            "domain": "https://files.example.test",
            "host": "127.0.0.1",
            "port": 21,
            "username": "u",
            "password": "p",
            "mode": "PASV",
        },
    )
    app, service, error_writer = _build_file_config_app(monkeypatch, existing=existing)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.put(
            "/file/config/update",
            json={
                "id": "10",
                "name": "ftp-new",
                "storage": 11,
                "config": {
                    "basePath": "/data",
                    "domain": "https://files.example.test",
                    "host": "127.0.0.1",
                    "port": 21,
                    "username": "u",
                    "mode": "PORT",
                },
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 422, body
    assert [item["field"] for item in body["error"]["fields"]] == ["config.mode"]
    error_writer.assert_not_awaited()
    service.mapper.update_by_id.assert_not_awaited()
