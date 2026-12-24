"""SFTP known_hosts 文本解析与防本地文件读取/内容泄露回归测试。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import asyncssh
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.starter_di.public import ApplicationContext
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.file.file_config_controller import (
    FileConfigController,
    file_config_controller,
)
from module_infra.framework.file.core.client.sftp.sftp_file_client import SftpFileClient
from module_infra.framework.file.core.client.sftp.sftp_file_client_config import (
    SftpFileClientConfig,
)
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl

pytestmark = pytest.mark.unit


def _valid_known_hosts(host: str = "sftp.example.test") -> str:
    key = asyncssh.generate_private_key("ssh-ed25519")
    public_key = key.export_public_key().decode("ascii").strip()
    return f"{host} {public_key}\n"


def _base_config() -> dict:
    return {
        "base_path": "/files",
        "domain": "https://files.example.test",
        "host": "sftp.example.test",
        "port": 22,
        "username": "account",
        "password": "secret",
    }


def test_sftp_config_parses_known_hosts_text_and_rejects_local_path_without_leaking(
    monkeypatch, tmp_path
):
    """known_hosts 按文本内容解析，拒绝本地路径和无效内容且报错不携带原文。"""
    secret_marker = "TOP_SECRET_LINE_MARKER_98765"
    secret_file = tmp_path / "local_secret.txt"
    secret_file.write_text(f"{secret_marker}\n", encoding="utf-8")

    def forbid_read_known_hosts(*args, **kwargs):
        raise AssertionError("不得按本地路径打开 known_hosts")

    monkeypatch.setattr(asyncssh, "read_known_hosts", forbid_read_known_hosts)

    # 合法文本通过
    valid_text = "# comment\n" + _valid_known_hosts()
    cfg = SftpFileClientConfig(**_base_config(), known_hosts=valid_text)
    assert cfg.known_hosts == valid_text

    # 本地文件路径、带空格路径、纯注释、空白、非法行均拒绝且不回显原文或文件内容
    invalid_inputs = [
        str(secret_file),
        "C:/Program Files/secret_marker_path.txt",
        f"invalid_entry_{secret_marker}",
        "# only comment\n",
        "   \n\t  ",
    ]
    for raw in invalid_inputs:
        with pytest.raises(ValidationError) as raised:
            SftpFileClientConfig(**_base_config(), known_hosts=raw)
        errors = raised.value.errors(include_url=False, include_input=False)
        serialized = str(errors)
        assert secret_marker not in serialized
        assert str(secret_file) not in serialized
        assert "secret_marker_path" not in serialized


@pytest.mark.asyncio
async def test_sftp_client_passes_imported_known_hosts_object_not_string(monkeypatch):
    """SftpFileClient 用 asyncssh.import_known_hosts 解析后传入 SSHKnownHosts 对象。"""
    valid_text = _valid_known_hosts("sftp.example.test")
    captured = {}

    def forbid_read_known_hosts(*args, **kwargs):
        raise AssertionError("不得按本地路径打开 known_hosts")

    monkeypatch.setattr(asyncssh, "read_known_hosts", forbid_read_known_hosts)

    class FakeSftp:
        async def readdir(self, path):
            return []

    @asynccontextmanager
    async def sftp_ctx():
        yield FakeSftp()

    class FakeConn:
        def start_sftp_client(self):
            return sftp_ctx()

    @asynccontextmanager
    async def fake_connect(host, **kwargs):
        captured["host"] = host
        captured["known_hosts"] = kwargs["known_hosts"]
        yield FakeConn()

    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    client = SftpFileClient(1, SftpFileClientConfig(**_base_config(), known_hosts=valid_text))
    await client.init()
    await client.list_objects()

    assert captured["host"] == "sftp.example.test"
    assert isinstance(captured["known_hosts"], asyncssh.SSHKnownHosts)
    assert not isinstance(captured["known_hosts"], str)


@pytest.mark.asyncio
async def test_sftp_invalid_known_hosts_never_leaks_content_in_errors_or_error_logs(
    monkeypatch, tmp_path
):
    """配置校验失败和客户端解析失败时，错误响应与错误日志中均不含配置内容或本地文件内容。"""
    secret_marker = "SFTP_SECRET_LEAK_MARKER_54321"
    secret_file = tmp_path / "secret_host_file.txt"
    secret_file.write_text(f"{secret_marker}\n", encoding="utf-8")

    def forbid_read_known_hosts(*args, **kwargs):
        raise AssertionError("不得按本地路径打开 known_hosts")

    monkeypatch.setattr(asyncssh, "read_known_hosts", forbid_read_known_hosts)

    # 1. 客户端运行期遇到遗留非法 known_hosts（本地路径）时，不读文件，异常及异常链均不含原文
    legacy_client = SftpFileClient(
        1,
        SimpleNamespace(**_base_config(), known_hosts=str(secret_file)),
    )
    with pytest.raises(ValueError) as raised:
        await legacy_client.init()
    assert str(secret_file) not in str(raised.value)
    assert secret_marker not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None

    # 2. 通过 HTTP 接口创建和触发异常记录时，响应与错误日志均不带配置内容或本地文件内容
    recorded_logs = []

    async def capture_error_log(record):
        recorded_logs.append(record)

    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        error_recorder=ErrorLogRecorder(capture_error_log),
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
        select_by_id=AsyncMock(return_value=None),
    )
    service.files = SimpleNamespace(select_count_by_config_id=AsyncMock(return_value=0))
    service.factory = SimpleNamespace(evict=AsyncMock())

    for endpoint in (
        FileConfigController.create_file_config,
        FileConfigController.test_file_config,
    ):
        dep = endpoint.__defaults__[-1].dependency
        app.dependency_overrides[dep] = lambda: service

    # 模拟对已有遗留错误记录发起 test_file_config，触发错误日志写入
    async def failing_test(_config_id):
        await legacy_client.init()

    service.test_file_config = failing_test

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        create_resp = await client.post(
            "/file/config/create",
            json={
                "name": "sftp-bad",
                "storage": 12,
                "config": {
                    "basePath": "/files",
                    "domain": "https://files.example.test",
                    "host": "sftp.example.test",
                    "port": 22,
                    "username": "u",
                    "password": "p",
                    "knownHosts": f"bad-line-{secret_marker}",
                },
            },
        )
        create_body = create_resp.json()
        assert create_body["code"] == 422, create_body
        assert secret_marker not in str(create_body)
        assert [item["field"] for item in create_body["error"]["fields"]] == ["config.knownHosts"]

        test_resp = await client.post("/file/config/test", params={"id": "1"})
        test_body = test_resp.json()
        assert str(secret_file) not in str(test_body)
        assert secret_marker not in str(test_body)

    assert len(recorded_logs) == 1
    log_record = recorded_logs[0]
    assert str(secret_file) not in log_record.exception_message
    assert secret_marker not in log_record.exception_message
    assert str(secret_file) not in log_record.exception_stack_trace
    assert secret_marker not in log_record.exception_stack_trace
