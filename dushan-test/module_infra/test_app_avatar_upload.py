"""会员头像上传、公开读取与存储登记地址的 SQLite 集成测试。"""

from __future__ import annotations

import base64
import importlib
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote, urlsplit

import pytest
from fastapi import FastAPI, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute, _iter_routes_with_context
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.datastructures import Headers

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_protection.public import (
    ProtectionErrorCodes,
    ProtectionException,
    RateLimitRule,
)
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.public import PermissionSnapshot, SecurityRealm
from framework.starter_web.config.response_settings import ResponseSettings
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import AccessLogPolicy, FileResult, RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_infra.config.file_storage_settings import FileStorageSettings
from module_infra.controller.admin.file.vo.config.file_config_save_req_vo import (
    FileConfigSaveReqVO,
)
from module_infra.controller.admin.file.vo.file.file_search_req_vo import (
    FileSearchReqVO,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.dal.mapper.file.file_content_mapper import FileContentMapper
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.file_client_factory import FileClientFactory
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.router import routers as infra_routers
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl
from module_infra.service.file.file_service import FileService
from module_infra.service.file.file_service_impl import FileServiceImpl
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.spi.member.member_auth_subject_provider_adapter import (
    MemberAuthSubjectProviderAdapter,
)
from module_system.api.auth.workload_api import WorkloadApi
from module_system.api.auth.workload_api_impl import WorkloadApiImpl
from module_system.config.system_settings import SystemSettings
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper
from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import OAuth2RefreshTokenMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.service.oauth2.oauth2_client_service_impl import OAuth2ClientServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider
from module_system.spi.oauth2.oauth2_token_service_provider_adapter import (
    OAuth2TokenServiceProviderAdapter,
)
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)

pytestmark = pytest.mark.unit

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
JPEG = b"\xff\xd8\xff\xe0" + bytes(16)
GIF = b"GIF89a" + bytes(16)
WEBP = b"RIFF" + bytes(4) + b"WEBPVP8 " + bytes(16)
BMP = b"BM" + bytes(54)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
async def avatar_env(tmp_path, monkeypatch):
    """装配真实 SQLite、SystemWorkloadServiceImpl、SecurityService 与 DBFileClient。"""
    db_file = (tmp_path / "avatar_upload.sqlite").as_posix()
    url = f"sqlite+aiosqlite:///{db_file}"
    values = ConfigFactory.values()
    models_cfg = values["config"]["models"]

    db_settings = DatabaseSettings.model_validate(
        {
            **models_cfg["database"],
            "enabled": True,
            "health_check_enabled": False,
            "slow_query_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 918,
            "sources": [
                {
                    "name": "primary",
                    "url": url,
                    "role": "primary",
                    "weight": 100,
                    "pool": None,
                    "tls": None,
                }
            ],
        }
    )
    page_settings = PageSettings.model_validate(values["page"])
    sec_settings = SecuritySettings.model_validate(
        {
            **models_cfg["security"],
            "enabled": True,
            "permission_cache_enabled": False,
            "domains": ["admin", "member"],
            "default_domain": "admin",
        }
    )
    system_settings = SystemSettings.model_validate(
        {
            **models_cfg["system"],
            "workload_credential": "w" * 32,
            "allowed_origins": ["http://testserver"],
        }
    )
    ip_settings = IpSettings.model_validate({**models_cfg["ip"], "enabled": False})
    file_result = FileResult(ResponseSettings.model_validate(values["response"]))

    do_models = (
        DeptDO,
        AdminUserDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2AccessTokenDO,
        OAuth2RefreshTokenDO,
        MemberUserDO,
        FileConfigDO,
        FileDO,
        FileContentDO,
    )
    schema_engine = create_async_engine(url)
    try:
        async with schema_engine.begin() as conn:
            for model_cls in do_models:
                await conn.run_sync(model_cls.__table__.create)
    finally:
        await schema_engine.dispose()

    database = SessionProvider(db_settings)
    sql_paginator = SqlPaginator(page_settings)

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("app_avatar_upload_exec", default=None)

    async def run_isolated(callback):
        binding = SimpleNamespace(application=application, active=True)
        token = execution_var.set(binding)
        try:
            return await callback()
        finally:
            binding.active = False
            execution_var.reset(token)

    application.tasks = SimpleNamespace(run_isolated=run_isolated)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)

    security_context = SecurityContext(application)

    def _wire_mapper(cls):
        instance = cls()
        instance.session_provider = database
        instance.paginator = sql_paginator
        return instance

    admin_user_mapper = _wire_mapper(AdminUserMapper)
    oauth2_client_mapper = _wire_mapper(OAuth2ClientMapper)
    oauth2_access_mapper = _wire_mapper(OAuth2AccessTokenMapper)
    oauth2_refresh_mapper = _wire_mapper(OAuth2RefreshTokenMapper)
    member_user_mapper = _wire_mapper(MemberUserMapper)
    file_config_mapper = _wire_mapper(FileConfigMapper)
    file_mapper = _wire_mapper(FileMapper)
    file_content_mapper = _wire_mapper(FileContentMapper)
    authentication_mapper = SystemAuthenticationMapper(database)

    workloads = SystemWorkloadServiceImpl()
    workloads.settings = system_settings
    workloads.security_settings = sec_settings
    workloads.capability_providers = [SystemWorkloadCapabilityProvider()]
    workloads.load_capability_providers()

    workload_api = WorkloadApiImpl()
    workload_api.workloads = workloads

    member_subject_provider = MemberAuthSubjectProviderAdapter()
    member_subject_provider.database = database

    oauth2_client_service = OAuth2ClientServiceImpl()
    oauth2_client_service.oauth2_client_mapper = oauth2_client_mapper
    oauth2_client_service.database = database

    oauth2_token_service = OAuth2TokenServiceImpl()
    oauth2_token_service.workloads = workloads
    oauth2_token_service.database = database
    oauth2_token_service.settings = sec_settings
    oauth2_token_service.authentication = authentication_mapper
    oauth2_token_service.clients = oauth2_client_service
    oauth2_token_service.access_tokens = oauth2_access_mapper
    oauth2_token_service.refresh_tokens = oauth2_refresh_mapper
    oauth2_token_service.cache = SimpleNamespace(
        cache_token=AsyncMock(),
        delete_many=AsyncMock(),
    )
    oauth2_token_service.ip_locations = SimpleNamespace(lookup=AsyncMock(return_value=None))
    oauth2_token_service.ip_settings = ip_settings

    token_provider = OAuth2TokenServiceProviderAdapter()
    token_provider.delegate = oauth2_token_service

    async def _permission_snapshot(session, *, binding: str) -> PermissionSnapshot:
        return PermissionSnapshot(
            binding=binding,
            revision=session.authorization_revision,
            roles=frozenset(),
            permissions=frozenset(),
        )

    permission_provider = SimpleNamespace(snapshot=AsyncMock(side_effect=_permission_snapshot))
    security = SecurityService(
        sec_settings, token_provider, permission_provider, None, security_context
    )
    await security.open(
        workloads=SimpleNamespace(authenticate=workloads.authenticate),
    )

    client_factory = FileClientFactory()
    client_factory.contents = file_content_mapper

    file_config_service = FileConfigServiceImpl()
    file_config_service.mapper = file_config_mapper
    file_config_service.files = file_mapper
    file_config_service.factory = client_factory
    file_config_service.database = database
    file_config_service.storage_settings = FileStorageSettings(
        local_root_dir=(tmp_path / "local-storage").as_posix()
    )

    file_service = FileServiceImpl()
    file_service.file_mapper = file_mapper
    file_service.file_config_service = file_config_service
    file_service.database = database

    public_contexts = SystemPublicRequestContextProvider()
    public_contexts.settings = system_settings
    public_contexts.workloads = workloads

    services = {
        SessionProvider: database,
        SecurityContext: security_context,
        SecurityService: security,
        MemberAuthSubjectProvider: member_subject_provider,
        WorkloadApi: workload_api,
        FileService: file_service,
        FileResult: file_result,
    }
    application.container = SimpleNamespace(
        get=lambda iface: services[iface],
        get_optional=lambda iface: services.get(iface),
    )
    application.get_bean = lambda iface: services[iface]
    monkeypatch.setattr(ApplicationContext, "lookup", lambda iface: services[iface])

    rate_limiter = SimpleNamespace(
        acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
    )

    app = FastAPI()
    app.state.security = security
    app.state.application_context = application
    app.state.protection = SimpleNamespace(rate_limiter=rate_limiter)
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None

    @app.exception_handler(SecurityException)
    async def _handle_security(_request: Request, exc: SecurityException):
        status_code = 403 if exc.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(ProtectionException)
    async def _handle_protection(_request: Request, exc: ProtectionException):
        status_code = 429 if exc.error_code is ProtectionErrorCodes.RATE_LIMITED else 503
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(ServiceException)
    async def _handle_service(_request: Request, exc: ServiceException):
        status_code = 403 if exc.error_code is GlobalErrorCodeConstants.DEMO_DENY else 200
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": 422,
                "errors": [
                    {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
                    for item in exc.errors()
                ],
            },
        )

    @app.middleware("http")
    async def _bind_execution(request: Request, call_next):
        token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            return await call_next(request)
        finally:
            execution_var.reset(token)

    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

    access_guard = SecurityAccess(public_contexts=public_contexts, service=security)
    registrar = RouteRegistrar(app, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    for router in infra_routers:
        registrar.include(RouterRegistration(router=router))
    registrar.seal()

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        @contextmanager
        def file_scope(account_id):
            token = execution_var.set(SimpleNamespace(application=application, active=True))
            try:
                with database.scope(account_id=account_id):
                    yield
            finally:
                execution_var.reset(token)

        with file_scope("seed"):
            now = _utc_now()
            expires = now + timedelta(hours=2)

            await oauth2_client_mapper.insert(
                OAuth2ClientDO(
                    client_id="member",
                    secret="member-secret",
                    name="会员端",
                    logo="https://cdn.example.com/logo.png",
                    status=StatusEnum.ENABLE.code,
                    user_type=UserTypeEnum.MEMBER.code,
                    access_token_validity_seconds=1800,
                    refresh_token_validity_seconds=86400,
                    redirect_uris=["https://app.example.com/cb"],
                    authorized_grant_types=["password", "refresh_token"],
                    scopes=[],
                )
            )
            await oauth2_client_mapper.insert(
                OAuth2ClientDO(
                    client_id="default",
                    secret="admin-secret",
                    name="管理端",
                    logo="https://cdn.example.com/logo.png",
                    status=StatusEnum.ENABLE.code,
                    user_type=UserTypeEnum.ADMIN.code,
                    access_token_validity_seconds=1800,
                    refresh_token_validity_seconds=86400,
                    redirect_uris=["https://admin.example.com/cb"],
                    authorized_grant_types=["password", "refresh_token"],
                    scopes=[],
                )
            )

            config = await file_config_mapper.insert(
                FileConfigDO(
                    id=701,
                    name="DB主配置",
                    storage=FileStorageEnum.DB.code,
                    status=StatusEnum.ENABLE.code,
                    master=True,
                    config={"domain": "https://files.example.test"},
                )
            )
            await file_content_mapper.insert(
                FileContentDO(config_id=config.id, path="private/secret.png", content=PNG)
            )
            await file_mapper.insert(
                FileDO(
                    config_id=config.id,
                    name="secret.png",
                    original_name="secret.png",
                    path="secret.png",
                    storage_path="private/secret.png",
                    url=f"/admin-api/infra/file/private/{config.id}/private/secret.png",
                    visibility=FileVisibilityEnum.PRIVATE.code,
                    type="image/png",
                    size=len(PNG),
                )
            )

            async def _seed_member_and_token(uid: int, mobile: str, raw_token: str):
                await member_user_mapper.insert(
                    MemberUserDO(
                        id=uid,
                        mobile=mobile,
                        nickname=f"会员-{uid}",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        tag_ids=[],
                    )
                )
                await oauth2_access_mapper.insert(
                    OAuth2AccessTokenDO(
                        application_id=sec_settings.application_id,
                        domain="member",
                        token_digest=OpaqueToken.digest(raw_token),
                        family_id=f"fam-member-{uid}",
                        user_id=uid,
                        user_type=UserTypeEnum.MEMBER.code,
                        user_info={"user_agent": "DeskBase", "ipaddr": "127.0.0.1"},
                        client_id="member",
                        scopes=[],
                        credential_revision=1,
                        revoked=False,
                        expires_time=expires,
                        create_time=now,
                    )
                )

            member_1 = "M-100-" + "a" * 36
            member_2 = "M-200-" + "b" * 36
            admin = "A-100-" + "d" * 36

            await _seed_member_and_token(100, "13800138000", member_1)
            await _seed_member_and_token(200, "13800138001", member_2)
            await admin_user_mapper.insert(
                AdminUserDO(
                    id=100,
                    username="admin100",
                    password="hashed-password",
                    nickname="管理员",
                    status=StatusEnum.ENABLE.code,
                    credential_revision=1,
                    post_ids=[],
                )
            )
            await oauth2_access_mapper.insert(
                OAuth2AccessTokenDO(
                    application_id=sec_settings.application_id,
                    domain="admin",
                    token_digest=OpaqueToken.digest(admin),
                    family_id="fam-admin-1",
                    user_id=100,
                    user_type=UserTypeEnum.ADMIN.code,
                    user_info={"user_agent": "Chrome", "ipaddr": "127.0.0.1"},
                    client_id="default",
                    scopes=[],
                    credential_revision=1,
                    revoked=False,
                    expires_time=expires,
                    create_time=now,
                )
            )

        async def _count_files() -> int:
            with file_scope("assert"):
                return len((await file_mapper.read(select(FileDO))).scalars().all())

        async def _select_file_by_url(url: str) -> FileDO | None:
            with file_scope("assert"):
                return await file_mapper.select_by_url(url)

        yield SimpleNamespace(
            app=app,
            tokens={"member_1": member_1, "member_2": member_2, "admin_1": admin},
            config_id=config.id,
            rate_limiter=rate_limiter,
            file_service=file_service,
            file_scope=file_scope,
            count_files=_count_files,
            select_file_by_url=_select_file_by_url,
        )
    await client_factory.close_all_clients()
    await security.close()


def test_app_file_router_export_policies_and_strict_upload_schema():
    """infra 路由同时导出 /admin-api/infra 与 /app-api/infra，头像上传仅接受 file 参数。"""
    prefixes = {router.prefix for router in infra_routers}
    assert prefixes == {"/admin-api/infra", "/app-api/infra"}

    probe = FastAPI()
    for router in infra_routers:
        probe.include_router(router)

    routes = {
        (method, context.path if context else route.path): route
        for route, context in _iter_routes_with_context(probe.routes)
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    upload_key = ("POST", "/app-api/infra/file/avatar-upload")
    read_key = ("GET", "/admin-api/infra/file/{config_id}/get/{path:path}")
    assert upload_key in routes
    assert read_key in routes

    upload_policy = getattr(routes[upload_key].endpoint, RoutePolicy.ATTRIBUTE)
    assert upload_policy == RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    read_policy = getattr(routes[read_key].endpoint, RoutePolicy.ATTRIBUTE)
    assert read_policy == RoutePolicy.public()
    read_access_log = getattr(routes[read_key].endpoint, AccessLogPolicy.ATTRIBUTE)
    assert read_access_log.enabled is False

    openapi = probe.openapi()
    assert openapi["paths"]["/app-api/infra/file/avatar-upload"]["post"]["tags"] == [
        "用户 App - 文件上传"
    ]
    assert openapi["paths"]["/admin-api/infra/file/{config_id}/get/{path}"]["get"]["tags"] == [
        "Infra - 文件存储管理"
    ]

    schemas = openapi["components"]["schemas"]
    upload_schema = next(
        value for name, value in schemas.items() if name.startswith("Body_upload_avatar_")
    )
    assert set(upload_schema["properties"]) == {"file"}
    assert set(upload_schema["required"]) == {"file"}


async def test_avatar_upload_and_public_read_roundtrip_and_headers(avatar_env):
    """支持 PNG/JPEG/GIF/WebP 与 2 MiB 边界上传，匿名公开读取及安全响应头和 304。"""
    async with AsyncClient(
        transport=ASGITransport(app=avatar_env.app), base_url="http://testserver"
    ) as client:
        m1_headers = {"Authorization": f"Bearer {avatar_env.tokens['member_1']}"}
        m2_headers = {"Authorization": f"Bearer {avatar_env.tokens['member_2']}"}

        # ① 4 种允许的光栅图片格式（即使文件名与 Content-Type 均伪造为 .txt / octet-stream）
        uploaded_urls: dict[str, str] = {}
        for payload, expected_mime in (
            (PNG, "image/png"),
            (JPEG, "image/jpeg"),
            (GIF, "image/gif"),
            (WEBP, "image/webp"),
        ):
            resp = await client.post(
                "/app-api/infra/file/avatar-upload",
                headers=m1_headers,
                files={"file": ("wrong.txt", payload, "application/octet-stream")},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["code"] == 0
            url = body["data"]
            assert url.startswith(
                f"https://files.example.test/admin-api/infra/file/{avatar_env.config_id}/get/usage/avatar/"
            )
            record = await avatar_env.select_file_by_url(url)
            assert record is not None
            assert record.url == url
            assert record.visibility == FileVisibilityEnum.PUBLIC.code
            assert record.type == expected_mime
            assert record.storage_path.startswith("usage/avatar/")
            uploaded_urls[expected_mime] = url

        # ② 恰好 2 MiB 边界允许上传
        exact_limit = PNG + bytes(FileUploadUsageEnum.AVATAR.max_size - len(PNG))
        boundary_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("limit.png", exact_limit, "image/png")},
        )
        assert boundary_resp.status_code == 200
        assert boundary_resp.json()["code"] == 0

        # ③ 匿名读取头像：状态 200、字节一致、安全头完整、If-None-Match 返回 304
        png_path = urlsplit(uploaded_urls["image/png"]).path
        get_resp = await client.get(png_path)
        assert get_resp.status_code == 200
        assert get_resp.content == PNG
        assert get_resp.headers["content-type"].split(";")[0] == "image/png"
        assert get_resp.headers["content-security-policy"] == "sandbox; default-src 'none'"
        assert get_resp.headers["x-content-type-options"] == "nosniff"
        assert get_resp.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert get_resp.headers["content-disposition"].startswith("inline;")
        assert "etag" in get_resp.headers

        cached = await client.get(png_path, headers={"If-None-Match": get_resp.headers["etag"]})
        assert cached.status_code == 304
        assert cached.content == b""
        assert cached.headers["etag"] == get_resp.headers["etag"]
        assert cached.headers["content-security-policy"] == "sandbox; default-src 'none'"
        assert cached.headers["x-content-type-options"] == "nosniff"

        # ④ 另一会员使用同一主配置，独立上传与匿名回读
        second_upload = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m2_headers,
            files={"file": ("second.png", PNG, "image/png")},
        )
        assert second_upload.status_code == 200
        assert second_upload.json()["code"] == 0
        second_url = second_upload.json()["data"]
        assert second_url.startswith(
            f"https://files.example.test/admin-api/infra/file/{avatar_env.config_id}/get/usage/avatar/"
        )
        second_get = await client.get(urlsplit(second_url).path)
        assert second_get.status_code == 200
        assert second_get.content == PNG

        assert second_url != uploaded_urls["image/png"]


async def test_avatar_upload_url_formats_for_non_s3_and_s3_storage():
    """DB/Local/FTP/SFTP 返回 /admin-api 路径，S3 保留对象存储地址。"""

    def _build_service(returned_url_fn):
        @asynccontextmanager
        async def _transaction(**kwargs):
            yield SimpleNamespace()

        storage = SimpleNamespace(
            get_id=lambda: 7,
            upload=AsyncMock(side_effect=returned_url_fn),
        )
        snapshot = SimpleNamespace(id=7, storage=10, status=1, config={})
        mapper = SimpleNamespace(insert=AsyncMock())

        @asynccontextmanager
        async def _lease_with_snapshot(_config_id: int):
            yield storage, snapshot

        configs = SimpleNamespace(
            get_master_file_client=AsyncMock(return_value=storage),
            lease_file_client_with_snapshot=_lease_with_snapshot,
            verify_upload_config_locked=AsyncMock(),
        )
        svc = FileServiceImpl()
        svc.file_mapper = mapper
        svc.file_config_service = configs
        svc.database = SimpleNamespace(transaction=_transaction, in_transaction=lambda: False)
        return svc, mapper

    # DB / Local / FTP / SFTP（返回 AbstractFileClient.format_file_url 格式）
    non_s3_svc, non_s3_mapper = _build_service(
        lambda path, content, file_type: (
            f"https://api.example.test/admin-api/infra/file/7/get/{quote(path, safe='/')}",
            None,
        )
    )
    app_url = await non_s3_svc.create_app_avatar_file(content=PNG, name="my avatar.png")
    inserted_non_s3 = non_s3_mapper.insert.await_args.args[0]
    quoted_path = quote(inserted_non_s3.storage_path, safe="/")
    assert app_url == f"https://api.example.test/admin-api/infra/file/7/get/{quoted_path}"
    assert inserted_non_s3.url == app_url

    # S3 / 对象存储（返回直接 CDN 地址，不改写）
    s3_svc, s3_mapper = _build_service(
        lambda path, content, file_type: (f"https://cdn.example.test/{path}", None)
    )
    s3_url = await s3_svc.create_app_avatar_file(content=PNG, name="avatar.png")
    inserted_s3 = s3_mapper.insert.await_args.args[0]
    assert s3_url == f"https://cdn.example.test/{inserted_s3.storage_path}"
    assert inserted_s3.url == s3_url


async def test_avatar_upload_rejects_empty_forged_disallowed_and_oversized_files(avatar_env):
    """拒绝空文件、伪造后缀/MIME、SVG、BMP、超过 2 MiB 及无主存储配置，且限读 max_size + 1。"""
    before_count = await avatar_env.count_files()

    async with AsyncClient(
        transport=ASGITransport(app=avatar_env.app), base_url="http://testserver"
    ) as client:
        m1_headers = {"Authorization": f"Bearer {avatar_env.tokens['member_1']}"}

        # ① 0 字节空文件 -> FILE_IS_EMPTY
        empty_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("empty.png", b"", "image/png")},
        )
        assert empty_resp.status_code == 200
        assert empty_resp.json()["code"] == ErrorCodeConstants.FILE_IS_EMPTY.code

        # ② 纯文本 / 伪造 .png HTML / SVG / BMP -> FILE_UPLOAD_TYPE_NOT_ALLOWED
        for filename, payload, content_type in (
            ("plain.txt", b"hello world", "text/plain"),
            ("forged.png", b"<html><script>alert(1)</script></html>", "image/png"),
            ("vector.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "image/svg+xml"),
            ("bitmap.bmp", BMP, "image/bmp"),
        ):
            resp = await client.post(
                "/app-api/infra/file/avatar-upload",
                headers=m1_headers,
                files={"file": (filename, payload, content_type)},
            )
            assert resp.status_code == 200
            assert resp.json()["code"] == ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED.code

        # ③ 超过 2 MiB（2 MiB + 1）-> FILE_UPLOAD_SIZE_EXCEEDED
        oversized = PNG + bytes(FileUploadUsageEnum.AVATAR.max_size - len(PNG) + 1)
        size_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("big.png", oversized, "image/png")},
        )
        assert size_resp.status_code == 200
        assert size_resp.json()["code"] == ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED.code

        # ④ 取消主配置后拒绝上传
        with avatar_env.file_scope("seed"):
            await avatar_env.file_service.file_config_service.mapper.update_by_id(
                FileConfigDO(id=avatar_env.config_id, master=False)
            )
        no_cfg_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("avatar.png", PNG, "image/png")},
        )
        assert no_cfg_resp.status_code == 200
        assert no_cfg_resp.json()["code"] == ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS.code

    assert await avatar_env.count_files() == before_count

    # ⑤ 控制器显式限读 max_size + 1 字节，不把超大请求体整份读入内存
    app_file_mod = importlib.import_module("module_infra.controller.app.file.app_file_controller")
    read_sizes: list[int] = []

    class _BoundedUpload(UploadFile):
        async def read(self, size: int = -1) -> bytes:
            read_sizes.append(size)
            return await super().read(size)

    huge_payload = PNG + bytes(FileUploadUsageEnum.AVATAR.max_size + 4096)
    upload = _BoundedUpload(
        BytesIO(huge_payload),
        filename="huge.png",
        headers=Headers({"content-type": "image/png"}),
    )
    stub_service = SimpleNamespace(
        create_app_avatar_file=AsyncMock(
            side_effect=ServiceException(ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED)
        )
    )
    unwrapped = app_file_mod.AppFileController.upload_avatar.__wrapped__
    with pytest.raises(ServiceException) as caught:
        await unwrapped(request=None, file=upload, file_service=stub_service)
    assert caught.value.error_code is ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED
    assert read_sizes == [FileUploadUsageEnum.AVATAR.max_size + 1]
    assert len(stub_service.create_app_avatar_file.await_args.kwargs["content"]) == (
        FileUploadUsageEnum.AVATAR.max_size + 1
    )


async def test_avatar_upload_enforces_rate_limit_and_domain_isolation(avatar_env):
    """限流按框架规则生效（超频返 429），管理员与匿名不可调会员头像上传，会员不可调后台业务上传。"""
    async with AsyncClient(
        transport=ASGITransport(app=avatar_env.app), base_url="http://testserver"
    ) as client:
        m1_headers = {"Authorization": f"Bearer {avatar_env.tokens['member_1']}"}
        admin_headers = {"Authorization": f"Bearer {avatar_env.tokens['admin_1']}"}

        # 匿名与管理员令牌被拒 401
        assert (
            await client.post(
                "/app-api/infra/file/avatar-upload",
                files={"file": ("a.png", PNG, "image/png")},
            )
        ).status_code == 401
        assert (
            await client.post(
                "/app-api/infra/file/avatar-upload",
                headers=admin_headers,
                files={"file": ("a.png", PNG, "image/png")},
            )
        ).status_code == 401

        # 会员令牌调后台 business-upload 被拒 401
        assert (
            await client.post(
                "/admin-api/infra/file/business-upload",
                headers=m1_headers,
                data={"usage": FileUploadUsageEnum.AVATAR.code},
                files={"file": ("a.png", PNG, "image/png")},
            )
        ).status_code == 401

        # 放行时检查 @rate_limit 操作名与规则
        avatar_env.rate_limiter.acquire.reset_mock()
        ok_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("ok.png", PNG, "image/png")},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["code"] == 0
        avatar_env.rate_limiter.acquire.assert_awaited_once()
        call_args = avatar_env.rate_limiter.acquire.await_args
        assert call_args.args[0] == "infra.app_file.avatar_upload"
        assert call_args.kwargs["rule"] == RateLimitRule(
            algorithm="fixed", capacity=10, window_ms=60000
        )

        # 触发限流返回 429 + RATE_LIMITED 错误码
        avatar_env.rate_limiter.acquire.return_value = SimpleNamespace(
            allowed=False, retry_after=15
        )
        limited = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=m1_headers,
            files={"file": ("limited.png", PNG, "image/png")},
        )
        assert limited.status_code == 429
        assert limited.json()["code"] == ProtectionErrorCodes.RATE_LIMITED.code


async def test_public_avatar_read_hides_unregistered_and_private_files(avatar_env):
    async with AsyncClient(
        transport=ASGITransport(app=avatar_env.app), base_url="http://testserver"
    ) as client:
        upload = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers={"Authorization": f"Bearer {avatar_env.tokens['member_1']}"},
            files={"file": ("avatar.png", PNG, "image/png")},
        )
        assert upload.json()["code"] == 0
        record = await avatar_env.select_file_by_url(upload.json()["data"])
        for path in (
            f"/admin-api/infra/file/999/get/{record.storage_path}",
            f"/admin-api/infra/file/{avatar_env.config_id}/get/private/secret.png",
            f"/admin-api/infra/file/{avatar_env.config_id}/get/usage/avatar/missing.png",
        ):
            resp = await client.get(path)
            assert resp.status_code == 200, path
            assert resp.json()["code"] == ErrorCodeConstants.FILE_NOT_EXISTS.code, path

        for bad_id in ("0", "abc", "1" * 33, "9223372036854775808"):
            bad = await client.get(f"/admin-api/infra/file/{bad_id}/get/usage/avatar/a.png")
            assert bad.status_code == 422, bad_id


async def test_registered_avatar_urls_survive_domain_change_and_rename(avatar_env):
    """存在公开头像时禁止直接改域名；改名后三个查询入口均保持有效，公开文件清空后允许改域名。"""
    service = avatar_env.file_service
    configs = service.file_config_service
    config_id = avatar_env.config_id
    prefix = "usage/avatar/"
    async with AsyncClient(
        transport=ASGITransport(app=avatar_env.app), base_url="http://testserver"
    ) as client:
        upload = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers={"Authorization": f"Bearer {avatar_env.tokens['member_1']}"},
            files={"file": ("avatar.png", PNG, "image/png")},
        )
        assert upload.json()["code"] == 0
        original = upload.json()["data"]
        record = await avatar_env.select_file_by_url(original)
        with avatar_env.file_scope("assert"):
            with pytest.raises(ServiceException) as domain_blocked:
                await configs.update_file_config(
                    FileConfigSaveReqVO(
                        id=str(config_id),
                        name="DB主配置",
                        storage=FileStorageEnum.DB.code,
                        config={"domain": "https://changed.example.test"},
                    )
                )
            assert domain_blocked.value.error_code is ErrorCodeConstants.FILE_CONFIG_HAS_FILE
            storage = await configs.get_file_client(config_id)
            assert (
                storage.public_url_prefix()
                == f"https://files.example.test/admin-api/infra/file/{config_id}/get/"
            )

            async def check_urls(key, expected):
                registered = await service.file_mapper.select_by_storage_path(config_id, key)
                assert registered.url == expected
                listed = await service.list_objects(config_id, prefix, "/")
                searched = await service.search_files(
                    FileSearchReqVO(
                        config_id=str(config_id), prefix=prefix, keyword=registered.name
                    )
                )
                urls = (
                    await service.presign_get_url(registered.url),
                    next(item.url for item in listed.objects if item.key == key),
                    next(item.url for item in searched.items if item.path == key),
                )
                for url in urls:
                    assert url == registered.url
                    assert await service.is_public_image_url(url)

            await check_urls(record.storage_path, original)
            name = "new avatar.png"
            await service.rename_object(config_id, record.storage_path, name)
            renamed = original.rsplit("/", 1)[0] + "/" + quote(name)
            await check_urls(prefix + name, renamed)
            assert not await service.is_public_image_url(original)

        response = await client.get(urlsplit(renamed).path)
        assert response.status_code == 200 and response.content == PNG

        with avatar_env.file_scope("retire-and-change-domain"):
            await service.delete_by_key(config_id, prefix + name)
            await service.create_file(
                PNG,
                visibility=FileVisibilityEnum.PRIVATE,
                name="only-private.png",
                path="private/only-private.png",
                config_id=config_id,
            )
            await configs.update_file_config(
                FileConfigSaveReqVO(
                    id=str(config_id),
                    name="DB主配置",
                    storage=FileStorageEnum.DB.code,
                    config={"domain": "https://changed.example.test"},
                )
            )
            updated_storage = await configs.get_file_client(config_id)
            assert (
                updated_storage.public_url_prefix()
                == f"https://changed.example.test/admin-api/infra/file/{config_id}/get/"
            )
