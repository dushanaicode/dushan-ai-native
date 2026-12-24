"""本地文件存储根目录隔离、路径越界防护与已有文件禁止修改存储位置回归测试。"""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ServiceException
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_di.public import ApplicationContext
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.file.file_config_controller import (
    FileConfigController,
    file_config_controller,
)
from module_infra.controller.admin.file.vo.config.file_config_save_req_vo import (
    FileConfigSaveReqVO,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.framework.file.core.client.local.local_file_client import LocalFileClient
from module_infra.framework.file.core.client.local.local_file_client_config import (
    LocalFileClientConfig,
)
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl

pytestmark = pytest.mark.unit


def _create_dir_link(target: Path, link: Path) -> None:
    """在当前平台创建指向目标目录的目录联接（Windows）或符号链接（POSIX）。"""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def _remove_dir_link(link: Path) -> None:
    """安全移除目录联接或符号链接本身，不影响目标目录内容。"""
    if not os.path.lexists(link):
        return
    if sys.platform == "win32" and os.path.isjunction(link):
        os.rmdir(link)
    else:
        os.unlink(link)


def _build_file_config_app(
    monkeypatch,
    *,
    allowed_root: Path,
    existing: FileConfigDO | None = None,
    file_count: int = 0,
):
    from module_infra.config.file_storage_settings import FileStorageSettings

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
    service.storage_settings = FileStorageSettings(local_root_dir=str(allowed_root))
    service.mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=lambda row: setattr(row, "id", 101)),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=existing),
        select_all_for_update=AsyncMock(return_value=[] if existing is None else [existing]),
    )
    service.files = SimpleNamespace(
        select_count_by_config_id=AsyncMock(return_value=file_count),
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


def test_file_storage_settings_yaml_default_validation_and_env_override(config_dir, tmp_path):
    """部署级本地存储根目录配置来自 application.yaml，无 Python 默认值且支持环境变量覆盖。"""
    from module_infra.config.file_storage_settings import FileStorageSettings

    yaml_values = ConfigFactory.values()["config"]["models"]["infra_file_storage"]
    assert yaml_values == {"local_root_dir": "Temp/files"}

    with pytest.raises(ValidationError, match="local_root_dir"):
        FileStorageSettings.model_validate({})
    for invalid in ("", "   ", "Temp/files\x00evil"):
        with pytest.raises(ValidationError):
            FileStorageSettings.model_validate({"local_root_dir": invalid})

    override_dir = str((tmp_path / "custom-files").resolve())
    bootstrap = BootstrapConfigProvider.load(
        config_dir(),
        environ={"INFRA_FILE_STORAGE_LOCAL_ROOT_DIR": override_dir},
    )
    provider = ConfigProvider(bootstrap, (FileStorageSettings,))
    try:
        settings = provider.get_config(FileStorageSettings)
        assert settings.local_root_dir == override_dir
        assert settings.resolved_local_root() == Path(override_dir).resolve()
    finally:
        provider.close()


@pytest.mark.asyncio
async def test_create_and_update_local_config_reject_out_of_root_base_path(monkeypatch, tmp_path):
    """新建和修改 LOCAL 配置时，越界绝对路径、.. 与指向外部的目录联接均被拒绝。"""
    allowed_root = tmp_path / "allowed"
    outside_dir = tmp_path / "outside"
    sibling_prefix_dir = tmp_path / "allowed_evil"
    allowed_root.mkdir()
    outside_dir.mkdir()
    sibling_prefix_dir.mkdir()

    escape_link = allowed_root / "escape_link"
    _create_dir_link(outside_dir, escape_link)
    try:
        invalid_paths = [
            str(outside_dir),
            str(sibling_prefix_dir),
            str(allowed_root / ".." / "outside"),
            str(escape_link),
            str(escape_link / "nested"),
        ]
        app, service, error_writer = _build_file_config_app(monkeypatch, allowed_root=allowed_root)
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
        ) as client:
            for bad_path in invalid_paths:
                response = await client.post(
                    "/file/config/create",
                    headers={"Accept-Language": "zh-CN"},
                    json={
                        "name": "local-bad",
                        "storage": 10,
                        "config": {
                            "basePath": bad_path,
                            "domain": "https://files.example.test",
                        },
                    },
                )
                assert response.status_code == 200
                body = response.json()
                assert body["code"] == 422, (bad_path, body)
                fields = [item["field"] for item in body["error"]["fields"]]
                assert "config.basePath" in fields
                assert "允许的存储根目录" in body["error"]["fields"][0]["message"]
            error_writer.assert_not_awaited()
            service.mapper.insert.assert_not_awaited()

            # 合法子目录允许创建
            ok_sub = allowed_root / "uploads"
            ok_resp = await client.post(
                "/file/config/create",
                json={
                    "name": "local-ok",
                    "storage": 10,
                    "config": {
                        "basePath": str(ok_sub),
                        "domain": "https://files.example.test",
                    },
                },
            )
            assert ok_resp.json()["code"] == 0, ok_resp.json()
            service.mapper.insert.assert_awaited_once()

        # 修改 LOCAL 配置为越界路径时同样拒绝
        existing = FileConfigDO(
            id=10,
            name="local-old",
            storage=10,
            config={
                "base_path": str(allowed_root / "initial"),
                "domain": "https://files.example.test",
            },
        )
        app_upd, svc_upd, err_upd = _build_file_config_app(
            monkeypatch, allowed_root=allowed_root, existing=existing, file_count=0
        )
        async with AsyncClient(
            transport=ASGITransport(app=app_upd, raise_app_exceptions=False), base_url="http://test"
        ) as client:
            for bad_path in invalid_paths:
                upd_resp = await client.put(
                    "/file/config/update",
                    json={
                        "id": "10",
                        "name": "local-old",
                        "storage": 10,
                        "config": {
                            "basePath": bad_path,
                            "domain": "https://files.example.test",
                        },
                    },
                )
                body = upd_resp.json()
                assert body["code"] == 422, (bad_path, body)
                assert [item["field"] for item in body["error"]["fields"]] == ["config.basePath"]
        err_upd.assert_not_awaited()
        svc_upd.mapper.update_by_id.assert_not_awaited()
    finally:
        _remove_dir_link(escape_link)


@pytest.mark.asyncio
async def test_local_client_blocks_traversal_absolute_and_link_escape(tmp_path):
    """LocalFileClient 全部读写删改列举操作均拒绝 ..、绝对路径和目录联接/符号链接越界。"""
    base_dir = tmp_path / "storage"
    outside_dir = tmp_path / "outside"
    dangling_target = tmp_path / "dangling_outside"
    base_dir.mkdir()
    outside_dir.mkdir()
    dangling_target.mkdir()

    secret_file = outside_dir / "secret.txt"
    secret_file.write_bytes(b"outside-secret")
    (base_dir / "inside.txt").write_bytes(b"inside-ok")
    nested_inside = base_dir / "nested"
    nested_inside.mkdir()
    (nested_inside / "target.txt").write_bytes(b"nested-ok")

    escape_link = base_dir / "escape_link"
    dangling_link = base_dir / "dangling_link"
    roundtrip_back = outside_dir / "back_to_inside"
    _create_dir_link(outside_dir, escape_link)
    _create_dir_link(dangling_target, dangling_link)
    _create_dir_link(nested_inside, roundtrip_back)
    dangling_target.rmdir()

    try:
        client = LocalFileClient(
            1, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
        )
        await client.init()

        bad_keys = [
            "../outside/secret.txt",
            "sub/../../outside/secret.txt",
            "/etc/passwd",
            str(secret_file),
            "escape_link/secret.txt",
            "escape_link/new_file.txt",
            "escape_link/",
            "escape_link/back_to_inside/target.txt",
            "dangling_link/new_file.txt",
        ]
        for key in bad_keys:
            with pytest.raises(ValueError):
                await client.upload(key, b"evil", "text/plain")
            with pytest.raises(ValueError):
                await client.get_content(key)
            with pytest.raises(ValueError):
                await client.delete(key)
            with pytest.raises(ValueError):
                await client.rename("inside.txt", key)
            with pytest.raises(ValueError):
                await client.rename(key, "moved.txt")
            with pytest.raises(ValueError):
                await client.list_objects(prefix=key)

        # 根目录列举只暴露合法内部条目，不暴露越界链接
        listing = await client.list_objects()
        assert [item["key"] for item in listing["files"]] == ["inside.txt"]
        assert [item["prefix"] for item in listing["directories"]] == ["nested/"]

        # 外部目录及文件完好无损
        assert secret_file.read_bytes() == b"outside-secret"
        assert not (outside_dir / "new_file.txt").exists()
        assert (base_dir / "inside.txt").read_bytes() == b"inside-ok"
    finally:
        _remove_dir_link(roundtrip_back)
        _remove_dir_link(escape_link)
        _remove_dir_link(dangling_link)


@pytest.mark.asyncio
async def test_local_client_rejects_base_path_replaced_by_escape_link(tmp_path):
    """初始化时尚未创建的 base_path 若在运行期被替换为外部联接，所有操作含空前缀列举均被拒。"""
    base_dir = tmp_path / "deferred_storage"
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "secret.txt").write_bytes(b"secret")

    client = LocalFileClient(
        1, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await client.init()
    _create_dir_link(outside_dir, base_dir)
    try:
        with pytest.raises(ValueError):
            await client.list_objects()
        with pytest.raises(ValueError):
            await client.get_content("secret.txt")
        with pytest.raises(ValueError):
            await client.upload("pwn.txt", b"x", "text/plain")
        with pytest.raises(ValueError):
            await client.delete("secret.txt")
        with pytest.raises(ValueError):
            await client.rename("secret.txt", "stolen.txt")
    finally:
        _remove_dir_link(base_dir)


@pytest.mark.asyncio
async def test_update_file_config_forbids_changing_storage_location_when_files_exist(
    monkeypatch, tmp_path
):
    """已有关联文件记录时，禁止修改各存储类型的存储位置字段；未改位置时允许改备注/凭据。"""
    from module_infra.config.file_storage_settings import FileStorageSettings

    allowed_root = tmp_path / "allowed"
    dir_a = allowed_root / "a"
    dir_b = allowed_root / "b"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)

    cases = [
        (
            "local-base-path",
            10,
            {"base_path": str(dir_a), "domain": "https://files.example.test"},
            {"basePath": str(dir_b), "domain": "https://files.example.test"},
            {"basePath": str(dir_a), "domain": "https://cdn.example.test"},
        ),
        (
            "s3-bucket",
            20,
            {
                "endpoint": "s3.us-east-1.amazonaws.com",
                "bucket": "bucket-a",
                "access_key": "ak",
                "access_secret": "sk",
                "region": "us-east-1",
                "domain": "https://files.example.test",
            },
            {
                "endpoint": "s3.us-east-1.amazonaws.com",
                "bucket": "bucket-b",
                "region": "us-east-1",
                "domain": "https://files.example.test",
            },
            {
                "endpoint": "s3.us-east-1.amazonaws.com",
                "bucket": "bucket-a",
                "accessSecret": "sk-rotated",
                "region": "us-east-1",
                "domain": "https://cdn.example.test",
            },
        ),
        (
            "ftp-base-path",
            11,
            {
                "base_path": "/a",
                "domain": "https://files.example.test",
                "host": "ftp.example.test",
                "port": 21,
                "username": "u",
                "password": "p",
                "mode": "PASV",
            },
            {
                "basePath": "/b",
                "domain": "https://files.example.test",
                "host": "ftp.example.test",
                "port": 21,
                "username": "u",
                "mode": "PASV",
            },
            {
                "basePath": "/a",
                "domain": "https://cdn.example.test",
                "host": "ftp.example.test",
                "port": 21,
                "username": "u",
                "password": "p2",
                "mode": "PASV",
            },
        ),
    ]

    for label, storage, old_cfg, moved_cfg, safe_cfg in cases:
        old = FileConfigDO(id=20, name=label, storage=storage, config=old_cfg)
        service = FileConfigServiceImpl()
        service.storage_settings = FileStorageSettings(local_root_dir=str(allowed_root))
        service.mapper = SimpleNamespace(
            select_by_id=AsyncMock(return_value=old),
            select_all_for_update=AsyncMock(return_value=[old]),
            update_by_id=AsyncMock(),
        )
        service.files = SimpleNamespace(
            select_count_by_config_id=AsyncMock(return_value=2),
            select_public_count_by_config_id=AsyncMock(return_value=1),
        )
        service.database = SimpleNamespace(after_commit=lambda *a, **kw: None)
        service.factory = SimpleNamespace(evict=AsyncMock())

        # 有文件时修改存储位置字段被拒
        with pytest.raises(ServiceException) as raised:
            await FileConfigServiceImpl.update_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    id="20",
                    name=label,
                    storage=storage,
                    config=moved_cfg,
                ),
            )
        assert raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_HAS_FILE, label
        service.mapper.update_by_id.assert_not_awaited()

        # 有公开文件时修改访问域名同样被拒
        with pytest.raises(ServiceException) as domain_raised:
            await FileConfigServiceImpl.update_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    id="20",
                    name=label + "-domain-blocked",
                    storage=storage,
                    config=safe_cfg,
                ),
            )
        assert domain_raised.value.error_code is ErrorCodeConstants.FILE_CONFIG_HAS_FILE, label
        service.mapper.update_by_id.assert_not_awaited()

        # 仅含私有文件时修改非位置字段及访问域名允许
        service.files.select_public_count_by_config_id.return_value = 0
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                id="20",
                name=label + "-renamed",
                storage=storage,
                config=safe_cfg,
            ),
        )
        service.mapper.update_by_id.assert_awaited_once()
