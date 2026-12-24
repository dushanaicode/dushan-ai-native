"""存储配置连接测试异常转换回归测试。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aioftp
import asyncssh
import pytest
from botocore import exceptions as botocore_exceptions
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from framework.common.exception import ServiceException
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.file.file_config_controller import (
    FileConfigController,
    file_config_controller,
)
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl

pytestmark = pytest.mark.unit

EXPECTED_MESSAGE = "存储连接测试失败：无法连接到存储服务，请检查地址、端口和账号"
EXPECTED_MESSAGE_EN = (
    "Storage connection test failed: unable to connect to the storage service. "
    "Check the address, port and credentials."
)


def _make_service(client):
    service = FileConfigServiceImpl()
    service.get_file_client = AsyncMock(return_value=client)
    return service


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("zh-CN", "endpoint 不能包含路径"),
        ("en-US", "The endpoint cannot include a path."),
    ],
)
async def test_nested_storage_validation_keeps_field_path_and_locale(
    infra_translator, locale, expected
):
    app = FastAPI()
    GlobalExceptionHandler(translator=infra_translator).register(app)

    @app.post("/validate")
    async def validate():
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": "https://example.org/invalid",
                "bucket": "bucket",
                "region": "region",
                "accessKey": "sample-key",
                "accessSecret": "private-secret",
            },
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/validate", headers={"Accept-Language": locale})
    assert response.json()["error"]["fields"] == [{"field": "config.endpoint", "message": expected}]
    assert "private-secret" not in response.text


def _make_http_app(
    service: FileConfigServiceImpl, error_writer: AsyncMock, infra_translator
) -> FastAPI:
    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        translator=infra_translator,
        error_recorder=ErrorLogRecorder(error_writer),
        debug=False,
    ).register(app)
    app.include_router(file_config_controller)
    dep = FileConfigController.test_file_config.__defaults__[-1].dependency
    app.dependency_overrides[dep] = lambda: service
    return app


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError("127.0.0.1:19999 raw-secret"),
        TimeoutError("127.0.0.1:19999 raw-secret"),
        PermissionError("/restricted/raw-secret"),
        aioftp.StatusCodeError(("230",), ("530",), ["Login incorrect raw-secret"]),
        asyncssh.PermissionDenied("raw-secret"),
        asyncssh.HostKeyNotVerifiable("raw-secret"),
        asyncssh.ConnectionLost("raw-secret"),
        asyncssh.ChannelOpenError(1, "raw-secret"),
        asyncssh.SFTPPermissionDenied("raw-secret"),
        asyncssh.PasswordChangeRequired("raw-secret"),
        botocore_exceptions.EndpointConnectionError(
            endpoint_url="http://127.0.0.1:19999/raw-secret"
        ),
        botocore_exceptions.ConnectTimeoutError(endpoint_url="http://127.0.0.1:19999/raw-secret"),
        botocore_exceptions.ReadTimeoutError(endpoint_url="http://127.0.0.1:19999/raw-secret"),
        botocore_exceptions.ClientError(
            {"Error": {"Code": "InvalidAccessKeyId", "Message": "raw-secret"}},
            "PutObject",
        ),
        botocore_exceptions.NoCredentialsError(),
    ],
)
async def test_file_config_connection_and_auth_errors_return_business_error(error):
    """连接被拒及各存储客户端库的连接/认证异常均转为存储连接测试失败业务错误，不带原始异常文本。"""
    client = SimpleNamespace(
        upload=AsyncMock(side_effect=error),
        get_content=AsyncMock(),
        delete=AsyncMock(),
    )
    service = _make_service(client)

    with pytest.raises(ServiceException) as raised:
        await service.test_file_config(1)

    assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    assert raised.value.error_code.code == 1001005003
    assert raised.value.message_key == "infra.file.config_test_failed"
    assert "raw-secret" not in raised.value.msg
    assert "19999" not in raised.value.msg
    assert raised.value.__cause__ is error
    client.delete.assert_not_awaited()


async def test_file_config_http_connection_refused_returns_business_error_without_error_log(
    infra_translator,
):
    """HTTP 测试接口在连接被拒时返回新业务码和中文提示，不记入未处理 API 错误日志。"""
    error_writer = AsyncMock()
    client = SimpleNamespace(
        upload=AsyncMock(side_effect=ConnectionRefusedError("127.0.0.1:19999 raw-secret")),
        get_content=AsyncMock(),
        delete=AsyncMock(),
    )
    app = _make_http_app(_make_service(client), error_writer, infra_translator)

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as http_client:
        response = await http_client.post(
            "/file/config/test", params={"id": "1"}, headers={"Accept-Language": "zh-CN"}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == ErrorCodeConstants.FILE_CONFIG_TEST_FAILED.code
    assert body["message"] == EXPECTED_MESSAGE
    assert "raw-secret" not in body["message"]
    assert "19999" not in body["message"]
    error_writer.assert_not_awaited()


async def test_file_config_http_connection_refused_returns_english_message_for_en_us(
    infra_translator,
):
    """HTTP 测试接口在 en-US 下返回对应英文提示，不带原始异常文本且不记入未处理错误日志。"""
    error_writer = AsyncMock()
    client = SimpleNamespace(
        upload=AsyncMock(side_effect=ConnectionRefusedError("127.0.0.1:19999 raw-secret")),
        get_content=AsyncMock(),
        delete=AsyncMock(),
    )
    app = _make_http_app(_make_service(client), error_writer, infra_translator)

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as http_client:
        response = await http_client.post(
            "/file/config/test",
            params={"id": "1"},
            headers={"Accept-Language": "en-US"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == ErrorCodeConstants.FILE_CONFIG_TEST_FAILED.code
    assert body["message"] == EXPECTED_MESSAGE_EN
    assert "raw-secret" not in body["message"]
    assert "19999" not in body["message"]
    error_writer.assert_not_awaited()


@pytest.mark.parametrize("error", [RuntimeError("bug"), ValueError("bug"), TypeError("bug")])
async def test_file_config_unexpected_programming_errors_propagate_unchanged(error):
    """不捕获宽泛的 Exception：程序错误照原样抛出。"""
    client = SimpleNamespace(
        upload=AsyncMock(side_effect=error),
        get_content=AsyncMock(),
        delete=AsyncMock(),
    )
    service = _make_service(client)

    with pytest.raises(type(error)) as raised:
        await service.test_file_config(1)

    assert raised.value is error


async def test_file_config_content_mismatch_without_receipt_keeps_replacement():
    """读回他人内容且没有补偿凭据时，不得按路径清理。"""
    client = SimpleNamespace(
        upload=AsyncMock(return_value=("https://storage.test/probe", None)),
        get_content=AsyncMock(return_value=b"mismatch"),
        delete=AsyncMock(),
    )
    service = _make_service(client)

    with pytest.raises(ServiceException) as raised:
        await service.test_file_config(1)

    assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    assert raised.value.message_key == "infra.file.config_test_failed"
    assert isinstance(raised.value.__cause__, OSError)
    client.delete.assert_not_awaited()


async def test_file_probe_lost_upload_response_does_not_guess_ownership(monkeypatch):
    log = Mock()
    monkeypatch.setattr("module_infra.service.file.file_config_service_impl.logger", log)
    client = SimpleNamespace(
        upload=AsyncMock(side_effect=TimeoutError("lost response")),
        get_content=AsyncMock(),
        delete=AsyncMock(),
    )
    with pytest.raises(ServiceException) as raised:
        await _make_service(client).test_file_config(1)
    assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    client.get_content.assert_not_awaited()
    client.delete.assert_not_awaited()
    log.warning.assert_called_once()
    assert "lost response" not in str(log.warning.call_args)


async def test_file_probe_without_receipt_cannot_report_success():
    client = SimpleNamespace(
        upload=AsyncMock(return_value=("probe", None)),
        get_content=AsyncMock(return_value=b"dushan storage connection test"),
        delete=AsyncMock(),
    )
    with pytest.raises(ServiceException) as raised:
        await _make_service(client).test_file_config(1)
    assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    client.delete.assert_not_awaited()


@pytest.mark.parametrize("mismatch", [True, False])
async def test_file_probe_cleanup_failure_does_not_hide_read_failure(mismatch):
    rollback = AsyncMock(side_effect=PermissionError("conditional delete refused"))
    client = SimpleNamespace(
        upload=AsyncMock(return_value=("probe", rollback)),
        get_content=AsyncMock(
            return_value=b"other" if mismatch else b"dushan storage connection test"
        ),
        delete=AsyncMock(),
    )
    with pytest.raises(ServiceException) as raised:
        await _make_service(client).test_file_config(1)
    assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    if mismatch:
        assert "内容不一致" in str(raised.value.__cause__)
    rollback.assert_awaited_once_with()
    client.delete.assert_not_awaited()
