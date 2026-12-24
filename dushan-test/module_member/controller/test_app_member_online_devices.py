from __future__ import annotations

import sqlite3
from contextlib import closing
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import StatusEnum, UserTypeEnum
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
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.public import PermissionSnapshot, SecurityRealm
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import AccessLogPolicy
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.controller.admin.user.member_user_controller import member_user_controller
from module_member.controller.app.user.app_member_user_controller import (
    app_member_user_controller,
)
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.level.member_level_service_impl import MemberLevelServiceImpl
from module_member.service.user.member_user_service import MemberUserService
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_member.spi.member.member_auth_subject_provider_adapter import (
    MemberAuthSubjectProviderAdapter,
)
from module_system.api.oauth2.oauth2_device_api import OAuth2DeviceApi
from module_system.api.oauth2.oauth2_device_api_impl import OAuth2DeviceApiImpl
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
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.service.oauth2.oauth2_client_service_impl import OAuth2ClientServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.user.user_profile_service_impl import UserProfileServiceImpl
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

DESKBASE_UA = "DushanDeskBase/0.2.0 (Windows NT 10.0; Win64; x64)"
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
async def online_device_env(tmp_path, monkeypatch):
    """基于真实 SQLite、SecurityService、OAuth2TokenService 与 OAuth2DeviceApi 装配测试环境。"""
    db_path = tmp_path / "member_online_devices.sqlite"
    url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    values = ConfigFactory.values()
    models_cfg = values["config"]["models"]

    db_settings = DatabaseSettings.model_validate(
        {
            **models_cfg["database"],
            "enabled": True,
            "health_check_enabled": False,
            "slow_query_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 931,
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
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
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
            "workload_credential": "d" * 32,
            "allowed_origins": ["http://testserver"],
        }
    )
    ip_settings = IpSettings.model_validate({**models_cfg["ip"], "enabled": False})

    do_models = (
        DeptDO,
        AdminUserDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2AccessTokenDO,
        OAuth2RefreshTokenDO,
        MemberUserDO,
        MemberLevelDO,
    )
    schema_engine = create_async_engine(url)
    try:
        async with schema_engine.begin() as conn:
            for model in do_models:
                await conn.run_sync(model.__table__.create)
            now = datetime.now(UTC).replace(tzinfo=None)
            await conn.execute(
                insert(AuthorizationRevisionDO).values(
                    id=1,
                    revision=1,
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
    finally:
        await schema_engine.dispose()

    database = SessionProvider(db_settings)
    sql_paginator = SqlPaginator(page_settings)

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("member_online_devices_exec", default=None)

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
        inst = cls()
        inst.session_provider = database
        inst.paginator = sql_paginator
        return inst

    admin_user_mapper = _wire_mapper(AdminUserMapper)
    oauth2_client_mapper = _wire_mapper(OAuth2ClientMapper)
    oauth2_access_mapper = _wire_mapper(OAuth2AccessTokenMapper)
    oauth2_refresh_mapper = _wire_mapper(OAuth2RefreshTokenMapper)
    member_user_mapper = _wire_mapper(MemberUserMapper)
    member_level_mapper = _wire_mapper(MemberLevelMapper)
    authentication_mapper = SystemAuthenticationMapper(database)

    workloads = SystemWorkloadServiceImpl()
    workloads.settings = system_settings
    workloads.security_settings = sec_settings
    workloads.capability_providers = [SystemWorkloadCapabilityProvider()]
    workloads.load_capability_providers()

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

    profile_service = UserProfileServiceImpl()
    profile_service.tokens = oauth2_access_mapper
    profile_service.oauth2_token_service = oauth2_token_service
    profile_service.date_utils = date_utils

    oauth2_device_api = OAuth2DeviceApiImpl()
    oauth2_device_api.user_profile_service = profile_service
    oauth2_device_api.oauth2_token_service = oauth2_token_service

    member_user_service = MemberUserServiceImpl()
    member_user_service.member_user_mapper = member_user_mapper

    member_level_service = MemberLevelServiceImpl()
    member_level_service.member_level_mapper = member_level_mapper

    admin_permissions_by_account: dict[str, set[str]] = {
        "100": {"member:user:query"},
        "101": {"system:notification:send"},
        "102": {"system:dict:query"},
    }

    async def _permission_snapshot(session, *, binding: str) -> PermissionSnapshot:
        if session.domain == "member":
            return PermissionSnapshot(
                binding=binding,
                revision=session.authorization_revision,
                roles=frozenset(),
                permissions=frozenset(),
            )
        perms = admin_permissions_by_account.get(session.account_id, set())
        return PermissionSnapshot(
            binding=binding,
            revision=session.authorization_revision,
            roles=frozenset({"operator"}),
            permissions=frozenset(perms),
        )

    permission_provider = SimpleNamespace(snapshot=AsyncMock(side_effect=_permission_snapshot))
    security = SecurityService(
        sec_settings, token_provider, permission_provider, None, security_context
    )
    await security.open(
        workloads=SimpleNamespace(authenticate=workloads.authenticate),
    )

    public_contexts = SystemPublicRequestContextProvider()
    public_contexts.settings = system_settings
    public_contexts.workloads = workloads

    services = {
        SessionProvider: database,
        SecurityService: security,
        SecurityContext: security_context,
        MemberAuthSubjectProvider: member_subject_provider,
        MemberUserService: member_user_service,
        MemberLevelService: member_level_service,
        OAuth2DeviceApi: oauth2_device_api,
    }
    application.container = SimpleNamespace(
        get=lambda iface: services[iface],
        get_optional=lambda iface: services.get(iface),
    )
    application.get_bean = lambda iface: services[iface]
    monkeypatch.setattr(ApplicationContext, "lookup", lambda iface: services[iface])

    app = FastAPI()
    app.state.security = security
    app.state.application_context = application
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None

    @app.exception_handler(SecurityException)
    async def _handle_security(_request: Request, exc: SecurityException):
        status_code = 403 if exc.error_code is SecurityErrorCodes.DENIED else 401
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

    @app.exception_handler(IllegalArgumentException)
    async def _handle_illegal(_request: Request, exc: IllegalArgumentException):
        return JSONResponse(
            status_code=400,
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
    admin_mount = APIRouter(prefix="/admin-api/member")
    admin_mount.include_router(member_user_controller)
    app_mount = APIRouter(prefix="/app-api/member")
    app_mount.include_router(app_member_user_controller)
    registrar = RouteRegistrar(app, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    registrar.include(RouterRegistration(router=admin_mount))
    registrar.include(RouterRegistration(router=app_mount))
    registrar.seal()

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            now = _utc_now()
            expires = now + timedelta(hours=2)

            with database.scope(account_id="seed"):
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

            async def _issue_token(
                *,
                user_id: int,
                user_type: int,
                raw_token: str,
                family_id: str,
                user_agent: str,
                ipaddr: str,
                login_location: str,
                created_offset_seconds: int = 0,
            ) -> OAuth2AccessTokenDO:
                domain = "member" if user_type == UserTypeEnum.MEMBER.code else "admin"
                client_id = "member" if user_type == UserTypeEnum.MEMBER.code else "default"
                with database.scope(account_id="seed"):
                    row = await oauth2_access_mapper.insert(
                        OAuth2AccessTokenDO(
                            application_id=sec_settings.application_id,
                            domain=domain,
                            token_digest=OpaqueToken.digest(raw_token),
                            family_id=family_id,
                            user_id=user_id,
                            user_type=user_type,
                            user_info={
                                "user_agent": user_agent,
                                "ipaddr": ipaddr,
                                "login_location": login_location,
                            },
                            client_id=client_id,
                            scopes=[],
                            credential_revision=1,
                            revoked=False,
                            expires_time=expires,
                            create_time=now + timedelta(seconds=created_offset_seconds),
                        )
                    )
                    return row

            with database.scope(account_id="seed"):
                member_a = await member_user_mapper.insert(
                    MemberUserDO(
                        id=100,
                        mobile="13800138000",
                        nickname="会员甲",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        tag_ids=[],
                    )
                )
                member_b = await member_user_mapper.insert(
                    MemberUserDO(
                        id=200,
                        mobile="13800138001",
                        nickname="会员乙",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        tag_ids=[],
                    )
                )
                admin_same_id = await admin_user_mapper.insert(
                    AdminUserDO(
                        id=100,
                        username="admin100",
                        password="hashed-password",
                        nickname="同号管理员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        post_ids=[],
                    )
                )
                admin_notify_only = await admin_user_mapper.insert(
                    AdminUserDO(
                        id=101,
                        username="admin101",
                        password="hashed-password",
                        nickname="仅通知推送员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        post_ids=[],
                    )
                )
                admin_no_perm = await admin_user_mapper.insert(
                    AdminUserDO(
                        id=102,
                        username="admin102",
                        password="hashed-password",
                        nickname="无权管理员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        post_ids=[],
                    )
                )
                await member_user_mapper.insert(
                    MemberUserDO(
                        id=201,
                        mobile=None,
                        nickname="无手机会员",
                        status=StatusEnum.DISABLE.code,
                        credential_revision=1,
                        point=999,
                        mark="内部备注",
                        tag_ids=[],
                    )
                )

                member_c = await member_user_mapper.insert(
                    MemberUserDO(
                        id=300,
                        mobile="13800138002",
                        nickname="会员丙",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        tag_ids=[],
                    )
                )

            t_a_desk_1 = "M-A-DESK-1-" + "a" * 30
            t_a_desk_2 = "M-A-DESK-2-" + "b" * 30
            t_a_chrome = "M-A-CHROME-" + "c" * 30
            t_b_desk = "M-B-DESK-" + "d" * 30
            t_admin_100 = "A-100-CHROME-" + "e" * 30
            t_admin_notify = "A-101-NOTIFY-" + "g" * 30
            t_admin_noperm = "A-102-NOPERM-" + "h" * 30
            t_c_desk = "M-C-DESK-" + "f" * 30

            row_a_desk_1 = await _issue_token(
                user_id=member_a.id,
                user_type=UserTypeEnum.MEMBER.code,
                raw_token=t_a_desk_1,
                family_id="fam-a-desk-1",
                user_agent=DESKBASE_UA,
                ipaddr="10.0.0.1",
                login_location="北京",
                created_offset_seconds=-60,
            )
            row_a_desk_2 = await _issue_token(
                user_id=member_a.id,
                user_type=UserTypeEnum.MEMBER.code,
                raw_token=t_a_desk_2,
                family_id="fam-a-desk-2",
                user_agent=DESKBASE_UA,
                ipaddr="10.0.0.2",
                login_location="上海",
                created_offset_seconds=-30,
            )
            row_a_chrome = await _issue_token(
                user_id=member_a.id,
                user_type=UserTypeEnum.MEMBER.code,
                raw_token=t_a_chrome,
                family_id="fam-a-chrome",
                user_agent=CHROME_UA,
                ipaddr="10.0.0.3",
                login_location="深圳",
                created_offset_seconds=-10,
            )
            row_b_desk = await _issue_token(
                user_id=member_b.id,
                user_type=UserTypeEnum.MEMBER.code,
                raw_token=t_b_desk,
                family_id="fam-b-desk",
                user_agent=DESKBASE_UA,
                ipaddr="10.0.0.4",
                login_location="广州",
            )
            row_admin_100 = await _issue_token(
                user_id=admin_same_id.id,
                user_type=UserTypeEnum.ADMIN.code,
                raw_token=t_admin_100,
                family_id="fam-admin-100",
                user_agent=CHROME_UA,
                ipaddr="10.0.0.5",
                login_location="杭州",
            )
            await _issue_token(
                user_id=admin_notify_only.id,
                user_type=UserTypeEnum.ADMIN.code,
                raw_token=t_admin_notify,
                family_id="fam-admin-101",
                user_agent=CHROME_UA,
                ipaddr="10.0.0.6",
                login_location="南京",
            )
            await _issue_token(
                user_id=admin_no_perm.id,
                user_type=UserTypeEnum.ADMIN.code,
                raw_token=t_admin_noperm,
                family_id="fam-admin-102",
                user_agent=CHROME_UA,
                ipaddr="10.0.0.7",
                login_location="武汉",
            )
            row_c_desk = await _issue_token(
                user_id=member_c.id,
                user_type=UserTypeEnum.MEMBER.code,
                raw_token=t_c_desk,
                family_id="fam-c-desk",
                user_agent=DESKBASE_UA,
                ipaddr="10.0.2.1",
                login_location="成都",
            )

            # 同一账号覆盖访问与刷新并存、仅访问、仅刷新三种情况。
            with database.scope(account_id="seed"):
                for family_id, owner_id in (
                    (row_a_desk_1.family_id, member_a.id),
                    (row_a_desk_2.family_id, member_a.id),
                    ("fam-a-renewable", member_a.id),
                    (row_b_desk.family_id, member_b.id),
                ):
                    await oauth2_refresh_mapper.insert(
                        OAuth2RefreshTokenDO(
                            application_id=sec_settings.application_id,
                            domain="member",
                            token_digest=OpaqueToken.digest(OpaqueToken.generate()),
                            family_id=family_id,
                            user_id=owner_id,
                            user_type=UserTypeEnum.MEMBER.code,
                            client_id="member",
                            scopes=[],
                            credential_revision=1,
                            revoked=False,
                            expires_time=expires,
                        )
                    )
        finally:
            execution_var.reset(exec_token)

        yield SimpleNamespace(
            app=app,
            db_path=db_path,
            refresh_mapper=oauth2_refresh_mapper,
            tokens={
                "a_desk_1": t_a_desk_1,
                "a_desk_2": t_a_desk_2,
                "a_chrome": t_a_chrome,
                "b_desk": t_b_desk,
                "admin_100": t_admin_100,
                "admin_notify": t_admin_notify,
                "admin_noperm": t_admin_noperm,
                "c_desk": t_c_desk,
            },
            rows={
                "a_desk_1": row_a_desk_1,
                "a_desk_2": row_a_desk_2,
                "a_chrome": row_a_chrome,
                "b_desk": row_b_desk,
                "admin_100": row_admin_100,
                "c_desk": row_c_desk,
            },
        )
    await security.close()


def test_member_online_device_route_policies_declared():
    """会员在线设备接口声明 member 域账号保护且无后台 RBAC 权限码。"""
    routes = {
        (method, route.path): route
        for route in app_member_user_controller.routes
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    expected_policy = RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    assert ("GET", "/user/online-devices") in routes
    assert ("DELETE", "/user/online-devices/{tokenId}") in routes
    assert (
        getattr(routes[("DELETE", "/user/online-devices/others")].endpoint, RoutePolicy.ATTRIBUTE)
        == expected_policy
    )
    assert (
        getattr(routes[("GET", "/user/online-devices")].endpoint, RoutePolicy.ATTRIBUTE)
        == expected_policy
    )
    assert (
        getattr(
            routes[("DELETE", "/user/online-devices/{tokenId}")].endpoint, RoutePolicy.ATTRIBUTE
        )
        == expected_policy
    )


async def test_member_online_devices_list_merge_and_kickout_other_device(online_device_env):
    """按 UA device_key 合并设备并标注 isCurrent，下线另一设备后该设备令牌被吊销返 401。"""
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        desk_headers = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}
        chrome_headers = {"Authorization": f"Bearer {online_device_env.tokens['a_chrome']}"}

        resp = await client.get("/app-api/member/user/online-devices", headers=desk_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        devices = body["data"]
        assert len(devices) == 2
        assert devices[0]["isCurrent"] is True
        assert devices[0]["online"] is True
        assert devices[0]["deviceName"] == "DushanDeskBase · Windows 10"
        assert devices[0]["ipAddress"] == "10.0.0.2"
        assert devices[0]["loginLocation"] == "上海"
        assert isinstance(devices[0]["tokenId"], str)
        assert devices[1]["isCurrent"] is False
        assert devices[1]["online"] is True
        assert devices[1]["tokenId"] == str(online_device_env.rows["a_chrome"].id)

        kick = await client.delete(
            f"/app-api/member/user/online-devices/{devices[1]['tokenId']}",
            headers=desk_headers,
        )
        assert kick.status_code == 200
        assert kick.json()["code"] == 0
        assert kick.json()["data"] is True

        # 被下线设备的令牌立即失效（HTTP 401）
        kicked_get = await client.get("/app-api/member/user/get", headers=chrome_headers)
        assert kicked_get.status_code == 401

        # 当前设备会话仍正常有效
        current_get = await client.get("/app-api/member/user/get", headers=desk_headers)
        assert current_get.status_code == 200
        assert current_get.json()["code"] == 0


async def test_kickout_other_devices_with_only_current_session(online_device_env):
    """只有本机时仍然成功，保留当前访问和刷新令牌。"""
    headers = {"Authorization": f"Bearer {online_device_env.tokens['b_desk']}"}
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        response = await client.delete(
            "/app-api/member/user/online-devices/others", headers=headers
        )
        assert response.json()["data"] is True
        assert (await client.get("/app-api/member/user/get", headers=headers)).status_code == 200
    with closing(sqlite3.connect(online_device_env.db_path)) as db:
        assert db.execute(
            "SELECT revoked FROM system_oauth2_refresh_token WHERE user_id = 200"
        ).fetchall() == [(0,)]


async def test_kickout_other_devices_keeps_only_current_family(online_device_env):
    """本机同组另一次登录、不同设备和仅能续期的会话族均被撤销。"""
    headers = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        response = await client.delete(
            "/app-api/member/user/online-devices/others", headers=headers
        )
        assert response.json()["data"] is True
        for key in ("a_desk_2", "a_chrome"):
            other = {"Authorization": f"Bearer {online_device_env.tokens[key]}"}
            revoked = await client.get("/app-api/member/user/get", headers=other)
            assert revoked.status_code == 401
            assert revoked.json()["code"] == SecurityErrorCodes.REVOKED.code
        devices = (await client.get("/app-api/member/user/online-devices", headers=headers)).json()
        assert [item["tokenId"] for item in devices["data"]] == [
            str(online_device_env.rows["a_desk_1"].id)
        ]
        assert devices["data"][0]["isCurrent"] is True
    with closing(sqlite3.connect(online_device_env.db_path)) as db:
        assert db.execute(
            "SELECT family_id FROM system_oauth2_refresh_token WHERE user_id = 100 AND revoked = 0"
        ).fetchall() == [("fam-a-desk-1",)]


async def test_kickout_other_devices_isolates_other_members_and_admin(online_device_env):
    """拒绝匿名和管理员令牌，会员操作不影响其他会员或同编号管理员。"""
    path = "/app-api/member/user/online-devices/others"
    admin = {"Authorization": f"Bearer {online_device_env.tokens['admin_100']}"}
    member = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}
    other = {"Authorization": f"Bearer {online_device_env.tokens['b_desk']}"}
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        assert (await client.delete(path)).status_code == 401
        assert (await client.delete(path, headers=admin)).status_code == 401
        assert (await client.delete(path, headers=member)).json()["data"] is True
        assert (await client.get("/app-api/member/user/get", headers=other)).status_code == 200
        assert (await client.get("/admin-api/member/user/simple-page", headers=admin)).json()[
            "code"
        ] == 0
    with closing(sqlite3.connect(online_device_env.db_path)) as db:
        assert db.execute(
            "SELECT revoked FROM system_oauth2_refresh_token WHERE user_id = 200"
        ).fetchall() == [(0,)]


async def test_kickout_other_devices_rolls_back_on_second_family_failure(
    online_device_env, monkeypatch
):
    """第二个会话族写入失败时，第一个会话族的撤销也必须回滚。"""
    revoke = online_device_env.refresh_mapper.revoke_family
    calls = []

    async def fail_second(family_id):
        calls.append(family_id)
        if len(calls) == 2:
            raise RuntimeError("second family failed")
        return await revoke(family_id)

    monkeypatch.setattr(online_device_env.refresh_mapper, "revoke_family", fail_second)
    headers = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        with pytest.raises(RuntimeError, match="second family failed"):
            await client.delete("/app-api/member/user/online-devices/others", headers=headers)
    assert len(calls) == 2
    with closing(sqlite3.connect(online_device_env.db_path)) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM system_oauth2_access_token WHERE revoked = 1"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT COUNT(*) FROM system_oauth2_refresh_token WHERE revoked = 1"
        ).fetchone() == (0,)


async def test_member_kickout_rejects_other_member_admin_same_id_missing_and_invalid_path(
    online_device_env,
):
    """下线他人设备、同 ID 管理员设备或不存在的 tokenId 均返回 USER_KICKOUT_DEVICE_NOT_OWNER。"""
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        a_headers = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}
        b_headers = {"Authorization": f"Bearer {online_device_env.tokens['b_desk']}"}
        expected_code = SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code

        # ① 会员 B 下线会员 A 设备
        resp_other = await client.delete(
            f"/app-api/member/user/online-devices/{online_device_env.rows['a_chrome'].id}",
            headers=b_headers,
        )
        assert resp_other.status_code == 200
        assert resp_other.json()["code"] == expected_code

        # ② 会员 A(id=100) 尝试下线同编号管理员(id=100, user_type=2) 设备
        resp_admin = await client.delete(
            f"/app-api/member/user/online-devices/{online_device_env.rows['admin_100'].id}",
            headers=a_headers,
        )
        assert resp_admin.status_code == 200
        assert resp_admin.json()["code"] == expected_code

        # ③ 不存在的 tokenId
        resp_missing = await client.delete(
            "/app-api/member/user/online-devices/999999999",
            headers=a_headers,
        )
        assert resp_missing.status_code == 200
        assert resp_missing.json()["code"] == expected_code

        # ④ 非法路径参数被雪花 ID 校验拒绝
        resp_invalid = await client.delete(
            "/app-api/member/user/online-devices/not-a-snowflake",
            headers=a_headers,
        )
        assert resp_invalid.status_code == 422

        # 目标会员 A 的 Chrome 令牌未被误吊销
        still_valid = await client.get(
            "/app-api/member/user/get",
            headers={"Authorization": f"Bearer {online_device_env.tokens['a_chrome']}"},
        )
        assert still_valid.status_code == 200
        assert still_valid.json()["code"] == 0


async def test_member_online_devices_domain_and_owner_isolation(online_device_env):
    """管理员与匿名请求被拒，会员只能查看和下线自己的设备。"""
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        admin_headers = {"Authorization": f"Bearer {online_device_env.tokens['admin_100']}"}
        c_headers = {"Authorization": f"Bearer {online_device_env.tokens['c_desk']}"}
        a_chrome_headers = {"Authorization": f"Bearer {online_device_env.tokens['a_chrome']}"}

        # 匿名与管理员令牌被拒 401
        assert (await client.get("/app-api/member/user/online-devices")).status_code == 401
        assert (
            await client.get("/app-api/member/user/online-devices", headers=admin_headers)
        ).status_code == 401
        assert (
            await client.delete(
                f"/app-api/member/user/online-devices/{online_device_env.rows['a_chrome'].id}",
                headers=admin_headers,
            )
        ).status_code == 401

        # 会员 C 仅看到自己的设备
        c_devices = (
            await client.get("/app-api/member/user/online-devices", headers=c_headers)
        ).json()
        assert c_devices["code"] == 0
        assert [item["tokenId"] for item in c_devices["data"]] == [
            str(online_device_env.rows["c_desk"].id)
        ]

        # 会员 C 下线会员 A 的设备被拒，A 的原令牌仍有效
        cross_kick = await client.delete(
            f"/app-api/member/user/online-devices/{online_device_env.rows['a_chrome'].id}",
            headers=c_headers,
        )
        assert cross_kick.status_code == 200
        assert (
            cross_kick.json()["code"] == SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code
        )
        assert (
            await client.get("/app-api/member/user/get", headers=a_chrome_headers)
        ).status_code == 200


def test_member_simple_selector_route_policies_declared():
    """管理端会员选择器接口声明 any 权限模式且关闭高频访问日志。"""
    routes = {
        (method, route.path): route
        for route in member_user_controller.routes
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    expected_policy = RoutePolicy(
        permissions=("member:user:query", "system:notification:send"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    for path in ("/user/simple-page", "/user/simple-list-by-ids"):
        assert ("GET", path) in routes
        endpoint = routes[("GET", path)].endpoint
        assert getattr(endpoint, RoutePolicy.ATTRIBUTE) == expected_policy
        access_policy = getattr(endpoint, AccessLogPolicy.ATTRIBUTE, None)
        assert access_policy is not None and access_policy.enabled is False


async def test_member_simple_page_and_list_by_ids_permission_masking_and_search(online_device_env):
    """任一查询权限可用，限制返回字段并脱敏，分别核验昵称、手机号和编号回显。"""
    async with AsyncClient(
        transport=ASGITransport(app=online_device_env.app), base_url="http://testserver"
    ) as client:
        notify_headers = {"Authorization": f"Bearer {online_device_env.tokens['admin_notify']}"}
        query_headers = {"Authorization": f"Bearer {online_device_env.tokens['admin_100']}"}
        noperm_headers = {"Authorization": f"Bearer {online_device_env.tokens['admin_noperm']}"}
        member_headers = {"Authorization": f"Bearer {online_device_env.tokens['a_desk_1']}"}

        # 仅持 system:notification:send 即可访问 simple-page（仅返回启用会员与脱敏手机号最小 4 字段）
        page_resp = await client.get(
            "/admin-api/member/user/simple-page",
            params={"page": 1, "pageSize": 10},
            headers=notify_headers,
        )
        assert page_resp.status_code == 200
        page_body = page_resp.json()
        assert page_body["code"] == 0
        assert page_body["data"]["total"] == 3
        items = page_body["data"]["items"]
        assert [item["id"] for item in items] == ["300", "200", "100"]
        for item in items:
            assert set(item.keys()) == {"id", "nickname", "mobile", "status"}
        by_id = {item["id"]: item for item in items}
        assert by_id["100"] == {
            "id": "100",
            "nickname": "会员甲",
            "mobile": "138****8000",
            "status": StatusEnum.ENABLE.code,
        }
        assert by_id["200"]["mobile"] == "138****8001"
        assert by_id["300"]["mobile"] == "138****8002"
        assert "201" not in by_id

        # 关键词按昵称模糊查
        by_nickname = (
            await client.get(
                "/admin-api/member/user/simple-page",
                params={"page": 1, "pageSize": 10, "keyword": "会员甲"},
                headers=query_headers,
            )
        ).json()
        assert [item["id"] for item in by_nickname["data"]["items"]] == ["100"]

        # 关键词不支持手机号子串匹配，仅支持完整 11 位手机号精确匹配且响应保持脱敏
        by_mobile_partial = (
            await client.get(
                "/admin-api/member/user/simple-page",
                params={"page": 1, "pageSize": 10, "keyword": "0138001"},
                headers=notify_headers,
            )
        ).json()
        assert by_mobile_partial["data"]["items"] == []

        by_mobile = (
            await client.get(
                "/admin-api/member/user/simple-page",
                params={"page": 1, "pageSize": 10, "keyword": "13800138001"},
                headers=notify_headers,
            )
        ).json()
        assert by_mobile["data"]["items"] == [
            {
                "id": "200",
                "nickname": "会员乙",
                "mobile": "138****8001",
                "status": StatusEnum.ENABLE.code,
            }
        ]

        # LIKE 通配符自动转义，不误命中全表
        wildcard = (
            await client.get(
                "/admin-api/member/user/simple-page",
                params={"page": 1, "pageSize": 10, "keyword": "%"},
                headers=notify_headers,
            )
        ).json()
        assert wildcard["data"]["total"] == 0
        assert wildcard["data"]["items"] == []

        # 按编号回显保留已禁用会员 201 的状态信息
        list_resp = await client.get(
            "/admin-api/member/user/simple-list-by-ids",
            params=[("ids", "100"), ("ids", "200"), ("ids", "201"), ("ids", "300")],
            headers=notify_headers,
        )
        assert list_resp.status_code == 200
        list_body = list_resp.json()
        assert list_body["code"] == 0
        list_by_id = {item["id"]: item for item in list_body["data"]}
        assert set(list_by_id) == {"100", "200", "201", "300"}
        assert list_by_id["300"] == by_id["300"]
        for item in list_body["data"]:
            assert set(item.keys()) == {"id", "nickname", "mobile", "status"}
        assert "****" in list_by_id["100"]["mobile"]
        assert "****" in list_by_id["200"]["mobile"]
        assert list_by_id["201"] == {
            "id": "201",
            "nickname": "无手机会员",
            "mobile": None,
            "status": StatusEnum.DISABLE.code,
        }

        # 超过 100 个 ID 被拒
        too_many = await client.get(
            "/admin-api/member/user/simple-list-by-ids",
            params=[("ids", str(1000 + i)) for i in range(101)],
            headers=notify_headers,
        )
        assert too_many.status_code == 400

        # 权限与域隔离校验：无权管理员 403，会员令牌 401，匿名 401
        for path, params in (
            ("/admin-api/member/user/simple-page", {"page": 1, "pageSize": 10}),
            ("/admin-api/member/user/simple-list-by-ids", [("ids", "100")]),
        ):
            assert (
                await client.get(path, params=params, headers=noperm_headers)
            ).status_code == 403
            assert (
                await client.get(path, params=params, headers=member_headers)
            ).status_code == 401
            assert (await client.get(path, params=params)).status_code == 401
