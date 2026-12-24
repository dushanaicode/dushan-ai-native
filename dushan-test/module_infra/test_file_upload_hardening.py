"""文件上传防碰撞、文件名清洗截断、失败清理、会员维度限流与公开地址读取测试。"""

from __future__ import annotations

import base64
import re
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert, select

from fixtures.config_factory import ConfigFactory
from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_data_permission.public import DataScope
from framework.starter_database.public import SessionProvider
from framework.starter_protection.core.protection_key import ProtectionKey
from framework.starter_protection.public import ProtectionSubject, RateLimitRule
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.public import SecurityRealm
from framework.starter_security.spi.public_request_context_provider import (
    PublicRequestContextProvider,
)
from framework.starter_security.spi.request_access_provider import RequestAccessProvider
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_infra.controller.admin.file.vo.file.file_search_req_vo import FileSearchReqVO
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.db.db_file_client import DBFileClient
from module_infra.framework.file.core.client.file_client_factory import FileClientFactory
from module_infra.framework.file.core.client.local.local_file_client import LocalFileClient
from module_infra.framework.file.core.client.local.local_file_client_config import (
    LocalFileClientConfig,
)
from module_infra.framework.file.core.client.s3.s3_file_client import S3FileClient
from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.router import routers as infra_routers
from module_infra.service.file.file_service import FileService
from module_infra.service.file.file_service_impl import FileServiceImpl
from module_infra.util.file.file_utils import FileUtils
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
    OAuth2AccessTokenRedisDAO,
)
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit

PNG_A = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
PNG_B = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
JPEG = b"\xff\xd8\xff\xe0" + bytes(16)
GIF = b"GIF89a" + bytes(16)
WEBP = b"RIFF" + bytes(4) + b"WEBPVP8 " + bytes(16)
UUID_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp)$")


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def file_hardening_env(tmp_path_factory):
    """装配真实 framework/system/infra/member 安全与 Local/DB 文件存储链路。"""
    tmp_path = tmp_path_factory.mktemp("infra-file-hardening")
    db_file = (tmp_path / "hardening.db").as_posix()
    local_root = tmp_path / "files"
    storage_path = local_root / "uploads"
    storage_path.mkdir(parents=True)

    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=961,
        sources=[
            dict(
                name="primary",
                url=f"sqlite+aiosqlite:///{db_file}",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(
        enabled=True,
        permission_cache_enabled=False,
        bizlog_enabled=False,
        domains=["admin", "member"],
        default_domain="admin",
    )
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=False)
    models["infra_file_storage"].update(local_root_dir=local_root.as_posix())
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["member_auth"].update(refresh_cookie_secure=False)
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )

    selected_steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "地区与 IP 资源",
            "数据库资源",
            "数据权限",
            "本站安全资源",
        }
    )
    runtime_app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    do_models = (
        DeptDO,
        AdminUserDO,
        RoleDO,
        UserRoleDO,
        MenuDO,
        RoleMenuDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2RefreshTokenDO,
        OAuth2AccessTokenDO,
        FileConfigDO,
        FileDO,
        FileContentDO,
        MemberUserDO,
    )

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        container = application.container

        with application.execution():
            security = container.get(SecurityService)
            public_contexts = container.get(PublicRequestContextProvider)
            request_access = container.get(RequestAccessProvider)
            session_provider = container.get(SessionProvider)
            file_client_factory = container.get(FileClientFactory)
            token_cache_dao = container.get(OAuth2AccessTokenRedisDAO)
            token_cache_dao.delete_many = AsyncMock(return_value=0)
            token_cache_dao.cache_token = AsyncMock(return_value=None)

            app_id = security.settings.application_id
            now = _utc_now()
            expires = now + timedelta(hours=2)

            raw_tokens = {
                "member_201": "M-201-" + "a" * 32,
                "member_202": "M-202-" + "b" * 32,
                "member_301": "M-301-" + "c" * 32,
                "admin": "A-100-" + "d" * 32,
            }

            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:

                @event.listens_for(entry.engine.sync_engine, "connect")
                def _enable_fk(dbapi_conn, _):
                    cursor = dbapi_conn.cursor()
                    cursor.execute("PRAGMA foreign_keys=ON")
                    cursor.close()

                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: FileConfigDO.metadata.create_all(
                            sync_conn, tables=[cls.__table__ for cls in do_models]
                        )
                    )
                    await conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1, revision=1, create_time=now, update_time=now, deleted=False
                        )
                    )
                    await conn.execute(
                        insert(OAuth2ClientDO).values(
                            [
                                {
                                    "id": 101,
                                    "client_id": "member",
                                    "secret": "member-secret",
                                    "name": "会员端",
                                    "logo": "https://cdn.example.test/member.png",
                                    "status": StatusEnum.ENABLE.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "access_token_validity_seconds": 1800,
                                    "refresh_token_validity_seconds": 86400,
                                    "redirect_uris": ["https://app.example.test/cb"],
                                    "authorized_grant_types": ["password", "refresh_token"],
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 102,
                                    "client_id": "default",
                                    "secret": "admin-secret",
                                    "name": "管理端",
                                    "logo": "https://cdn.example.test/admin.png",
                                    "status": StatusEnum.ENABLE.code,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "access_token_validity_seconds": 1800,
                                    "refresh_token_validity_seconds": 86400,
                                    "redirect_uris": ["https://admin.example.test/cb"],
                                    "authorized_grant_types": ["password", "refresh_token"],
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MenuDO).values(
                            [
                                {
                                    "id": 5101,
                                    "name": "文件查询",
                                    "permission": "infra:file:query",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 1,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5102,
                                    "name": "文件上传",
                                    "permission": "infra:file:upload",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 2,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(AdminUserDO).values(
                            [
                                {
                                    "id": 100,
                                    "username": "admin",
                                    "password": "hashed-password",
                                    "nickname": "管理员",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleDO).values(
                            [
                                {
                                    "id": 6101,
                                    "name": "文件管理员",
                                    "code": "file_admin",
                                    "sort": 1,
                                    "data_scope": DataScope.ALL.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleMenuDO).values(
                            [
                                {
                                    "id": 6201,
                                    "role_id": 6101,
                                    "menu_id": 5101,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6202,
                                    "role_id": 6101,
                                    "menu_id": 5102,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(UserRoleDO).values(
                            [
                                {
                                    "id": 6301,
                                    "user_id": 100,
                                    "role_id": 6101,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MemberUserDO).values(
                            [
                                {
                                    "id": 201,
                                    "mobile": "13800001001",
                                    "nickname": "会员甲",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 202,
                                    "mobile": "13800001002",
                                    "nickname": "会员乙",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 301,
                                    "mobile": "13800002001",
                                    "nickname": "会员丙",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(FileConfigDO).values(
                            [
                                {
                                    "id": 701,
                                    "name": "本地主配置",
                                    "storage": FileStorageEnum.LOCAL.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "master": True,
                                    "config": {
                                        "base_path": storage_path.as_posix(),
                                        "domain": "https://files.example.test",
                                    },
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 711,
                                    "name": "DB配置",
                                    "storage": FileStorageEnum.DB.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "master": False,
                                    "config": {
                                        "domain": "https://files.example.test",
                                    },
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(OAuth2AccessTokenDO).values(
                            [
                                {
                                    "id": 8101,
                                    "application_id": app_id,
                                    "domain": "member",
                                    "token_digest": OpaqueToken.digest(raw_tokens["member_201"]),
                                    "family_id": "fam-8101",
                                    "user_id": 201,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "user_info": {"user_agent": "DeskBase", "ipaddr": "10.0.0.1"},
                                    "client_id": "member",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8102,
                                    "application_id": app_id,
                                    "domain": "member",
                                    "token_digest": OpaqueToken.digest(raw_tokens["member_202"]),
                                    "family_id": "fam-8102",
                                    "user_id": 202,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "user_info": {"user_agent": "DeskBase", "ipaddr": "10.0.0.1"},
                                    "client_id": "member",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8103,
                                    "application_id": app_id,
                                    "domain": "member",
                                    "token_digest": OpaqueToken.digest(raw_tokens["member_301"]),
                                    "family_id": "fam-8103",
                                    "user_id": 301,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "user_info": {"user_agent": "DeskBase", "ipaddr": "10.0.0.1"},
                                    "client_id": "member",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8301,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin"]),
                                    "family_id": "fam-8301",
                                    "user_id": 100,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": "Chrome", "ipaddr": "10.0.0.10"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
            finally:
                entry.release()

            rate_limiter = SimpleNamespace(
                acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
            )

            http_app = FastAPI()
            http_app.state.security = security
            http_app.state.application_context = application
            http_app.state.protection = SimpleNamespace(rate_limiter=rate_limiter)
            http_app.state.web_trusted_proxies = ()
            http_app.state.web_logging_owner = None
            GlobalExceptionHandler().register(http_app)

            @http_app.middleware("http")
            async def _bind_execution(request: Request, call_next):
                with application.execution():
                    return await call_next(request)

            http_app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

            access_guard = SecurityAccess(
                public_contexts=public_contexts,
                service=security,
                request_access=request_access,
            )
            registrar = RouteRegistrar(http_app, access_provider=access_guard)
            registrar.policy_validator = access_guard.validate_policy
            registrar.public_context_parameters = public_contexts.parameters
            for router in infra_routers:
                registrar.include(RouterRegistration(router=router))
            registrar.seal()

            async def _select_file_by_url(url: str) -> SimpleNamespace | None:
                db_entry = session_provider._transactions.registry.acquire(readonly=True)
                try:
                    async with db_entry.engine.connect() as conn:
                        mapping = (
                            (await conn.execute(select(FileDO).where(FileDO.url == url)))
                            .mappings()
                            .one_or_none()
                        )
                        return SimpleNamespace(**mapping) if mapping is not None else None
                finally:
                    db_entry.release()

            async def _select_contents(config_id: int) -> list[str]:
                db_entry = session_provider._transactions.registry.acquire(readonly=True)
                try:
                    async with db_entry.engine.connect() as conn:
                        return list(
                            (
                                await conn.execute(
                                    select(FileContentDO.path).where(
                                        FileContentDO.config_id == config_id,
                                        FileContentDO.deleted.is_(False),
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                finally:
                    db_entry.release()

            async with AsyncClient(
                transport=ASGITransport(app=http_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as client:
                yield SimpleNamespace(
                    client=client,
                    app=http_app,
                    tokens=raw_tokens,
                    container=container,
                    application=application,
                    session_provider=session_provider,
                    rate_limiter=rate_limiter,
                    select_file_by_url=_select_file_by_url,
                    select_contents=_select_contents,
                )

            await file_client_factory.close_all_clients()


@pytest.mark.asyncio(loop_scope="module")
async def test_same_millisecond_avatar_uploads_do_not_collide_and_remain_readable(
    file_hardening_env, monkeypatch
):
    """同毫秒同名两次上传头像生成不同地址，各自均可公开读回各自字节。"""
    monkeypatch.setattr(time, "time", lambda: 1797000000.123)
    resp_a = await file_hardening_env.client.post(
        "/app-api/infra/file/avatar-upload",
        headers=_auth(file_hardening_env.tokens["member_201"]),
        files={"file": ("avatar.png", PNG_A, "image/png")},
    )
    resp_b = await file_hardening_env.client.post(
        "/app-api/infra/file/avatar-upload",
        headers=_auth(file_hardening_env.tokens["member_202"]),
        files={"file": ("avatar.png", PNG_B, "image/png")},
    )
    assert resp_a.json()["code"] == 0, resp_a.json()
    assert resp_b.json()["code"] == 0, resp_b.json()

    url_a = resp_a.json()["data"]
    url_b = resp_b.json()["data"]
    assert url_a != url_b

    read_a = await file_hardening_env.client.get(urlsplit(url_a).path)
    read_b = await file_hardening_env.client.get(urlsplit(url_b).path)
    assert read_a.status_code == 200 and read_a.content == PNG_A
    assert read_b.status_code == 200 and read_b.content == PNG_B


@pytest.mark.asyncio(loop_scope="module")
async def test_avatar_upload_sanitizes_client_filename_and_uses_server_generated_name(
    file_hardening_env, monkeypatch
):
    """头像存储名与 name 一律用 uuid4().hex + 魔数扩展名，非法或超长客户端文件名均成功且不超 255。"""
    monkeypatch.setattr(time, "time", lambda: 1797000001.456)
    headers = _auth(file_hardening_env.tokens["member_201"])
    cases = [
        ("photo:1.png", PNG_A, ".png"),
        ("bad\x01\x1f\x7fname.jpg", JPEG, ".jpg"),
        (r"C:\fakepath\avatar:demo.gif", GIF, ".gif"),
        ("我的高清头像图片测试文件名称二十五个字.webp", WEBP, ".webp"),
        ("超" * 160 + ".png", PNG_B, ".png"),
    ]
    for client_filename, payload, expected_ext in cases:
        resp = await file_hardening_env.client.post(
            "/app-api/infra/file/avatar-upload",
            headers=headers,
            files={"file": (client_filename, payload, "application/octet-stream")},
        )
        body = resp.json()
        assert body["code"] == 0, (client_filename, body)
        url = body["data"]
        assert len(url) <= 255, (client_filename, len(url), url)

        row = await file_hardening_env.select_file_by_url(url)
        assert row is not None
        assert UUID_NAME_RE.fullmatch(row.name), row.name
        assert row.name.endswith(expected_ext), (client_filename, row.name)
        assert row.storage_path == f"usage/avatar/{row.name}"
        assert row.path == row.name
        assert len(row.original_name) <= 128
        assert "/" not in row.original_name and "\\" not in row.original_name
        assert all(ord(ch) >= 32 and ord(ch) != 127 for ch in row.original_name)

        read_resp = await file_hardening_env.client.get(urlsplit(url).path)
        assert read_resp.status_code == 200 and read_resp.content == payload


def test_sanitize_original_name_strips_separators_controls_and_truncates():
    """original_name 清洗去掉路径分隔符和控制字符，超长截断至 128 字符，洗空时回退。"""
    assert FileUtils.sanitize_original_name(None, "fallback.png") == "fallback.png"
    assert FileUtils.sanitize_original_name("///\\\\", "fallback.png") == "fallback.png"
    assert FileUtils.sanitize_original_name("..", "fallback.png") == "fallback.png"
    assert (
        FileUtils.sanitize_original_name("C:\\fakepath\\dir/pic\x00\x1f\x7f.png", "fallback.png")
        == "pic.png"
    )
    long_name = "图" * 200 + ".png"
    cleaned = FileUtils.sanitize_original_name(long_name, "fallback.png")
    assert len(cleaned) == 128


@pytest.mark.asyncio(loop_scope="module")
async def test_same_millisecond_general_uploads_do_not_collide_and_preserve_readable_name(
    file_hardening_env, monkeypatch
):
    """普通上传同毫秒同名生成不同存储名，保留可读部分且各自可读。"""
    monkeypatch.setattr(time, "time", lambda: 1797000002.789)
    headers = _auth(file_hardening_env.tokens["admin"])

    resp_a = await file_hardening_env.client.post(
        "/admin-api/infra/file/upload",
        headers=headers,
        data={"visibility": "public", "directory": "reports"},
        files={"file": ("quarterly-report.txt", b"report-a", "text/plain")},
    )
    resp_b = await file_hardening_env.client.post(
        "/admin-api/infra/file/upload",
        headers=headers,
        data={"visibility": "public", "directory": "reports"},
        files={"file": ("quarterly-report.txt", b"report-b", "text/plain")},
    )
    assert resp_a.json()["code"] == 0, resp_a.json()
    assert resp_b.json()["code"] == 0, resp_b.json()

    url_a = resp_a.json()["data"]
    url_b = resp_b.json()["data"]
    assert url_a != url_b

    row_a = await file_hardening_env.select_file_by_url(url_a)
    row_b = await file_hardening_env.select_file_by_url(url_b)
    assert row_a is not None and row_b is not None
    assert "quarterly-report" in row_a.storage_path and row_a.storage_path.endswith(".txt")
    assert "quarterly-report" in row_b.storage_path and row_b.storage_path.endswith(".txt")

    read_a = await file_hardening_env.client.get(urlsplit(url_a).path)
    read_b = await file_hardening_env.client.get(urlsplit(url_b).path)
    assert read_a.status_code == 200 and read_a.content == b"report-a"
    assert read_b.status_code == 200 and read_b.content == b"report-b"


@pytest.mark.asyncio(loop_scope="module")
async def test_general_upload_sanitizes_invalid_chars_and_keeps_url_within_255(file_hardening_env):
    """普通上传和业务上传清洗冒号、控制字符、反斜杠并截断超长中文名，保证地址不超过 255 且可读。"""
    headers = _auth(file_hardening_env.tokens["admin"])
    cases = [
        ("Screenshot 2026-12-11 09:21:00.png", PNG_A, "Screenshot"),
        ("doc\x7f_name.png", PNG_A, "doc_name"),
        (r"C:\fakepath\dir\photo:1.png", PNG_B, "photo"),
        ("我的高清图片测试文件名称二十五个字超级长的文件名称测试超过上限.png", PNG_A, "我的"),
    ]
    for filename, payload, readable_part in cases:
        resp = await file_hardening_env.client.post(
            "/admin-api/infra/file/upload",
            headers=headers,
            data={"visibility": "public", "directory": "docs"},
            files={"file": (filename, payload, "image/png")},
        )
        body = resp.json()
        assert body["code"] == 0, (filename, body)
        url = body["data"]
        assert len(url) <= 255, (filename, len(url), url)
        row = await file_hardening_env.select_file_by_url(url)
        assert row is not None
        assert readable_part in row.storage_path
        assert ":" not in row.storage_path and "\\" not in row.storage_path
        assert all(ord(ch) >= 32 and ord(ch) != 127 for ch in row.name)

        read_resp = await file_hardening_env.client.get(urlsplit(url).path)
        assert read_resp.status_code == 200 and read_resp.content == payload

    biz_resp = await file_hardening_env.client.post(
        "/admin-api/infra/file/business-upload",
        headers=headers,
        data={"usage": FileUploadUsageEnum.LOGO.code},
        files={
            "file": (
                "品牌徽标:超长中文文件名称测试二十五个汉字以上保证地址长度不超限.png",
                PNG_A,
                "image/png",
            )
        },
    )
    biz_body = biz_resp.json()
    assert biz_body["code"] == 0, biz_body
    assert len(biz_body["data"]) <= 255
    biz_read = await file_hardening_env.client.get(urlsplit(biz_body["data"]).path)
    assert biz_read.status_code == 200 and biz_read.content == PNG_A


def test_file_utils_sanitizes_raw_controls_colons_backslashes_and_enforces_url_budget():
    """直接传入含原始控制字符、冒号、反斜杠与超长中文名时，均正确清洗并满足编码后长度上限。"""
    from urllib.parse import quote

    from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient

    raw_control_path = FileUtils.generate_storage_path(
        "C:\\fakepath\\doc\x00\x01\x1f\x7f:1.png",
        directory="docs",
    )
    assert AbstractFileClient.key(raw_control_path) == raw_control_path
    assert raw_control_path.startswith("docs/doc_1_")
    assert raw_control_path.endswith(".png")
    assert all(ord(ch) >= 32 and ord(ch) != 127 for ch in raw_control_path)

    long_prefix = "https://very-long-storage-domain.example.test/admin-api/infra/file/1234567890123456789/get/"
    budget = FileUtils.MAX_URL_LENGTH - len(long_prefix)
    generated = FileUtils.generate_storage_path(
        "超长中文名称测试文件用于验证百分号编码后总地址绝对不超过二百五十五字符.png",
        directory="usage/logo",
        max_encoded_path_length=budget,
    )
    full_url = long_prefix + quote(generated, safe="/")
    assert len(full_url) <= FileUtils.MAX_URL_LENGTH, (len(full_url), full_url)
    assert "超长中文" in generated and generated.endswith(".png")


@pytest.mark.asyncio
async def test_local_upload_cleans_up_storage_object_when_db_insert_fails(tmp_path):
    """非数据库存储入库失败时，删除刚写入的存储对象并继续抛出原异常。"""
    local_dir = tmp_path / "orphan-check"
    local_dir.mkdir(parents=True, exist_ok=True)
    local_client = LocalFileClient(
        701,
        LocalFileClientConfig(
            base_path=local_dir.as_posix(),
            domain="https://files.example.test",
        ),
    )
    await local_client.init()

    @asynccontextmanager
    async def _transaction(**kwargs):
        yield SimpleNamespace()

    snapshot = SimpleNamespace(
        id=701,
        storage=FileStorageEnum.LOCAL.code,
        status=1,
        config={"base_path": local_dir.as_posix(), "domain": "https://files.example.test"},
    )
    mapper = SimpleNamespace(insert=AsyncMock(side_effect=RuntimeError("simulated db insert fail")))
    service = FileServiceImpl()
    service.file_mapper = mapper
    service.database = SimpleNamespace(transaction=_transaction, in_transaction=lambda: False)

    @asynccontextmanager
    async def _lease_local_with_snapshot(_config_id: int):
        yield local_client, snapshot

    @asynccontextmanager
    async def _lease_local(_config_id: int):
        yield local_client

    service.file_config_service = SimpleNamespace(
        get_master_file_client=AsyncMock(return_value=local_client),
        lease_file_client=_lease_local,
        lease_file_client_with_snapshot=_lease_local_with_snapshot,
        verify_upload_config_locked=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="simulated db insert fail"):
        await service.create_file(
            content=PNG_A,
            visibility=FileVisibilityEnum.PUBLIC,
            name="orphan.png",
            directory="usage/logo",
        )

    remaining_files = [p for p in local_dir.rglob("*") if p.is_file()]
    assert remaining_files == [], f"入库失败后残留孤儿文件：{remaining_files}"


@pytest.mark.asyncio
async def test_upload_cleanup_failure_preserves_original_db_insert_exception():
    """入库失败后删除存储对象本身出错时，不覆盖原始入库异常。"""
    rollback = AsyncMock(side_effect=OSError("storage unreachable"))
    storage = SimpleNamespace(
        get_id=lambda: 701,
        public_url_prefix=lambda: "https://files.example.test/admin-api/infra/file/701/get/",
        upload=AsyncMock(
            return_value=("https://files.example.test/admin-api/infra/file/701/get/a.png", rollback)
        ),
        delete=AsyncMock(),
    )

    @asynccontextmanager
    async def _transaction(**kwargs):
        yield SimpleNamespace()

    snapshot = SimpleNamespace(id=701, storage=FileStorageEnum.LOCAL.code, status=1, config={})
    service = FileServiceImpl()
    service.file_mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=RuntimeError("original insert error"))
    )
    service.database = SimpleNamespace(transaction=_transaction, in_transaction=lambda: False)

    @asynccontextmanager
    async def _lease_storage_with_snapshot(_config_id: int):
        yield storage, snapshot

    service.file_config_service = SimpleNamespace(
        get_master_file_client=AsyncMock(return_value=storage),
        lease_file_client_with_snapshot=_lease_storage_with_snapshot,
        verify_upload_config_locked=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="original insert error"):
        await service.create_file(
            content=PNG_A,
            visibility=FileVisibilityEnum.PUBLIC,
            name="a.png",
            path="a.png",
        )
    rollback.assert_awaited_once_with()
    storage.delete.assert_not_awaited()


@pytest.mark.asyncio(loop_scope="module")
async def test_db_exclusive_create_returns_path_conflict_and_preserves_content(file_hardening_env):
    env = file_hardening_env
    service = env.container.get(FileService)
    security = env.container.get(SecurityService)
    with env.application.execution(), env.session_provider.scope():
        async with security.authorized(
            env.tokens["admin"], RoutePolicy(realm=SecurityRealm.ACCOUNT)
        ):
            url = await service.create_file(
                PNG_A, FileVisibilityEnum.PUBLIC, name="same.png", path="same.png", config_id=711
            )
            with pytest.raises(ServiceException) as caught:
                await service.create_file(
                    PNG_B,
                    FileVisibilityEnum.PUBLIC,
                    name="same.png",
                    path="same.png",
                    config_id=711,
                )
            assert caught.value.error_code is ErrorCodeConstants.FILE_PATH_EXISTS
    assert (await env.client.get(urlsplit(url).path)).content == PNG_A
    assert (await env.select_contents(711)).count("same.png") == 1


@pytest.mark.asyncio(loop_scope="module")
async def test_db_storage_upload_rolls_back_content_when_db_insert_fails(
    file_hardening_env, monkeypatch
):
    """数据库存储（DBFileClient）写入内容与插入元数据在同一事务中，入库失败时自动回滚不留孤儿内容。"""
    application = file_hardening_env.application
    container = file_hardening_env.container
    file_service = container.get(FileService)
    file_mapper = container.get(FileMapper)
    security = container.get(SecurityService)
    session_provider = file_hardening_env.session_provider

    before = await file_hardening_env.select_contents(711)
    delete_spy = AsyncMock()
    monkeypatch.setattr(DBFileClient, "delete", delete_spy)
    monkeypatch.setattr(
        file_mapper,
        "insert",
        AsyncMock(side_effect=RuntimeError("simulated file_mapper fail")),
    )

    with application.execution(), session_provider.scope():
        async with security.authorized(
            file_hardening_env.tokens["admin"],
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            with pytest.raises(RuntimeError, match="simulated file_mapper fail"):
                await file_service.create_file(
                    content=PNG_A,
                    visibility=FileVisibilityEnum.PUBLIC,
                    name="db-orphan.png",
                    directory="docs",
                    config_id=711,
                )

    after = await file_hardening_env.select_contents(711)
    assert after == before, f"DB 存储入库失败后残留孤儿内容：{set(after) - set(before)}"
    delete_spy.assert_not_awaited()


@pytest.mark.asyncio(loop_scope="module")
async def test_avatar_upload_rate_limits_by_member_principal_not_client_ip(file_hardening_env):
    """头像上传按已登录会员主体限流，不按客户端 IP。"""
    env = file_hardening_env
    env.rate_limiter.acquire.reset_mock()

    # 同一会员换不同客户端 IP，限流主体和键保持一致
    for client_ip in ("198.51.100.10", "203.0.113.20"):
        async with AsyncClient(
            transport=ASGITransport(
                app=env.app, client=(client_ip, 50000), raise_app_exceptions=False
            ),
            base_url="http://testserver",
        ) as ip_client:
            resp = await ip_client.post(
                "/app-api/infra/file/avatar-upload",
                headers=_auth(env.tokens["member_201"]),
                files={"file": ("a.png", PNG_A, "image/png")},
            )
            assert resp.json()["code"] == 0, resp.json()

    # 同一 IP 下的不同会员使用独立的限流键
    for token_key in ("member_202", "member_301"):
        resp = await env.client.post(
            "/app-api/infra/file/avatar-upload",
            headers=_auth(env.tokens[token_key]),
            files={"file": ("b.png", PNG_B, "image/png")},
        )
        assert resp.json()["code"] == 0, resp.json()

    calls = env.rate_limiter.acquire.await_args_list
    assert len(calls) == 4
    subjects = [call.args[1] for call in calls]
    for subject in subjects:
        assert isinstance(subject, ProtectionSubject)
        assert subject.kind == "principal", f"期望按会员主体限流，实际：{subject}"

    assert subjects[0] == subjects[1]
    assert [subject.identifier for subject in subjects] == ["201", "201", "202", "301"]
    assert all(subject.realm == SecurityRealm.ACCOUNT.value for subject in subjects)

    keys = [
        ProtectionKey.build("infra.app_file.avatar_upload", subject, {}, 4096)
        for subject in subjects
    ]
    assert keys[0] == keys[1]
    assert keys[0] != keys[2]
    assert keys[0] != keys[3]
    assert keys[2] != keys[3]
    assert calls[0].kwargs["rule"] == RateLimitRule(algorithm="fixed", capacity=10, window_ms=60000)


@pytest.mark.asyncio(loop_scope="module")
async def test_admin_read_apis_return_registered_public_url_for_local_storage(
    file_hardening_env,
):
    """非对象存储下，管理端 presign_get_url / list_objects / search_files 返回已登记的公开地址且可读。"""
    env = file_hardening_env

    upload_resp = await env.client.post(
        "/app-api/infra/file/avatar-upload",
        headers=_auth(env.tokens["member_301"]),
        files={"file": ("avatar.png", PNG_B, "image/png")},
    )
    assert upload_resp.json()["code"] == 0, upload_resp.json()
    avatar_url = upload_resp.json()["data"]
    assert "/admin-api/infra/file/701/get/usage/avatar/" in avatar_url
    row = await env.select_file_by_url(avatar_url)
    assert row is not None

    list_resp = await env.client.get(
        "/admin-api/infra/file/list-objects",
        headers=_auth(env.tokens["admin"]),
        params={"configId": "701", "prefix": "usage/avatar/", "delimiter": "/"},
    )
    assert list_resp.json()["code"] == 0, list_resp.json()
    listed_item = next(
        item for item in list_resp.json()["data"]["objects"] if item["key"] == row.storage_path
    )
    assert listed_item["url"] == avatar_url
    list_read = await env.client.get(urlsplit(listed_item["url"]).path)
    assert list_read.status_code == 200 and list_read.content == PNG_B

    search_resp = await env.client.get(
        "/admin-api/infra/file/search",
        headers=_auth(env.tokens["admin"]),
        params={
            "configId": "701",
            "prefix": "usage/avatar/",
            "keyword": row.name[:8],
            "page": 1,
            "pageSize": 20,
        },
    )
    assert search_resp.json()["code"] == 0, search_resp.json()
    searched_item = next(
        item for item in search_resp.json()["data"]["items"] if item["path"] == row.storage_path
    )
    assert searched_item["url"] == avatar_url
    search_read = await env.client.get(urlsplit(searched_item["url"]).path)
    assert search_read.status_code == 200 and search_read.content == PNG_B

    file_service = env.container.get(FileService)
    security = env.container.get(SecurityService)
    with env.application.execution(), env.session_provider.scope():
        async with security.authorized(
            env.tokens["admin"],
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            presigned = await file_service.presign_get_url(avatar_url)
    assert presigned == avatar_url
    presigned_read = await env.client.get(urlsplit(presigned).path)
    assert presigned_read.status_code == 200 and presigned_read.content == PNG_B


@pytest.mark.asyncio
async def test_s3_public_files_still_use_object_storage_presign_get_url():
    """对象存储（S3 类）仍照旧调用 S3FileClient.presign_get_url，不改对象存储地址生成。"""
    s3_client = S3FileClient(
        901,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo-bucket",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
            domain="https://cdn.example.test",
        ),
    )
    s3_client.domain = "https://cdn.example.test"
    s3_client.presign_get_url = AsyncMock(return_value="https://cdn.example.test/signed-s3-url")
    s3_client.list_objects = AsyncMock(
        return_value={
            "directories": [],
            "files": [{"key": "usage/avatar/s3.png", "name": "s3.png", "size": len(PNG_A)}],
            "isTruncated": False,
            "nextMarker": "",
        }
    )

    row = FileDO(
        id=1,
        config_id=901,
        name="s3.png",
        original_name="s3.png",
        path="s3.png",
        storage_path="usage/avatar/s3.png",
        url="https://cdn.example.test/usage/avatar/s3.png",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="image/png",
        size=len(PNG_A),
        create_time=_utc_now(),
    )
    mapper = SimpleNamespace(
        select_by_url=AsyncMock(return_value=row),
        select_by_config_and_prefix=AsyncMock(return_value=[row]),
        select_by_config_and_storage_paths=AsyncMock(return_value=[row]),
        search_files=AsyncMock(return_value=PageResult(items=[row], total=1)),
    )
    service = FileServiceImpl()
    service.file_mapper = mapper

    @asynccontextmanager
    async def _lease_s3(_config_id: int):
        yield s3_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_s3)

    assert await service.presign_get_url(row.url, 600) == "https://cdn.example.test/signed-s3-url"
    listed = await service.list_objects(901, "usage/avatar/", "/")
    assert listed.objects[0].url == "https://cdn.example.test/signed-s3-url"
    searched = await service.search_files(
        FileSearchReqVO(config_id="901", keyword="s3", page=1, page_size=20)
    )
    assert searched.items[0].url == "https://cdn.example.test/signed-s3-url"
    assert s3_client.presign_get_url.await_count == 3
