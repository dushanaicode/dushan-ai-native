from __future__ import annotations

import base64
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_mysql_checkout, verified_lifespan
from fixtures.resource_ownership import owned_mysql_database
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_database.public import SessionProvider
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.password_encoder import PasswordEncoder
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.public import SecurityRealm
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RequestContext, RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_service import FileService
from module_member.api.user.member_user_api import MemberUserApi
from module_member.controller.admin.group.vo.member_group_create_req_vo import (
    MemberGroupCreateReqVO,
)
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.user.member_user_controller import member_user_controller
from module_member.controller.admin.user.vo.member_user_resp_vo import MemberUserRespVO
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.controller.app.auth.vo.app_auth_sms_login_req_vo import AppAuthSmsLoginReqVO
from module_member.controller.app.user.app_member_user_controller import app_member_user_controller
from module_member.controller.app.user.vo.app_member_user_info_resp_vo import (
    AppMemberUserInfoRespVO,
)
from module_member.controller.app.user.vo.app_member_user_reset_password_req_vo import (
    AppMemberUserResetPasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
    AppMemberUserUpdateMobileReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_password_req_vo import (
    AppMemberUserUpdatePasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.address.member_address_mapper import MemberAddressMapper
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.signin.member_sign_in_record_mapper import MemberSignInRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.job.member_user_retention_clean_job import (
    MemberUserRetentionCleanJob,
    MemberUserRetentionCleanParameters,
)
from module_member.service.auth.member_auth_service import MemberAuthService
from module_member.service.group.member_group_service import MemberGroupService
from module_member.service.identity.bo.member_identity_bind_bo import MemberIdentityBindBO
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.bo.member_identity_unbind_bo import MemberIdentityUnbindBO
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.user.member_user_service import MemberUserService
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_member.spi.auth.member_request_access_exemption_provider import (
    MemberRequestAccessExemptionProvider,
)
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
from module_system.api.sms.sms_code_api import SmsCodeApi
from module_system.api.social.social_user_api import SocialUserApi
from module_system.config.system_settings import SystemSettings
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.job.sms.sms_clean_job import SmsCleanJob, SmsCleanParameters
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.sms.sms_code_service import SmsCodeService
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)
from module_system.spi.auth.system_request_access_exemption_provider import (
    SystemRequestAccessExemptionProvider,
)
from module_system.spi.auth.system_request_access_provider import SystemRequestAccessProvider
from module_system.spi.oauth2.oauth2_token_service_provider_adapter import (
    OAuth2TokenServiceProviderAdapter,
)
from module_system.spi.permission.permission_service_provider_adapter import (
    PermissionServiceProviderAdapter,
)
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def user_sqlite_runtime(tmp_path_factory):
    """启动含真实 DI 和 Database 与 AreaService 的内存 SQLite 运行时。"""
    tmp_path = tmp_path_factory.mktemp("member-user-sqlite")
    async with _user_runtime(tmp_path, "sqlite+aiosqlite:///:memory:", 924, None) as runtime:
        yield runtime


@asynccontextmanager
async def _user_runtime(tmp_path, url, machine_id, checkout):
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["expression"]["enabled"] = True
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=machine_id,
        sources=[
            dict(
                name="primary",
                url=url,
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(enabled=True, permission_cache_enabled=False, bizlog_enabled=False)
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=True, local_enabled=False, online_enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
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
        }
    )
    app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    async with verified_lifespan(app.router.lifespan_context(app), checkout):
        container = app.state.application_context.container
        with app.state.application_context.execution():
            session_provider = container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: MemberUserDO.metadata.create_all(
                            sync_conn,
                            tables=[
                                MemberUserDO.__table__,
                                MemberIdentityDO.__table__,
                                MemberAddressDO.__table__,
                                MemberPointRecordDO.__table__,
                                MemberSignInRecordDO.__table__,
                                MemberGroupDO.__table__,
                                MemberTagDO.__table__,
                                MemberLevelDO.__table__,
                                MemberSegmentDO.__table__,
                                FileConfigDO.__table__,
                                FileDO.__table__,
                                FileContentDO.__table__,
                            ],
                        )
                    )
            finally:
                entry.release()
            yield app, container


def _build_user_http_app(
    *,
    runtime_app: FastAPI,
    member_id: int,
    admin_permissions: set[str],
):
    """装配后台会员控制器与 App 端个人中心控制器的真实路由与安全隔离测试应用。"""
    admin_token = "A" * 40
    member_token = "M" * 40
    application = runtime_app.state.application_context
    models = ConfigFactory.values()["config"]["models"]
    settings = SecuritySettings.model_validate(
        {
            **models["security"],
            "enabled": True,
            "permission_cache_enabled": False,
            "domains": ["admin", "member"],
            "default_domain": "admin",
        }
    )
    context = SecurityContext(application)

    def _facts(token: str, user_id: int, user_type: int, session_id: int) -> dict:
        return {
            "id": session_id,
            "token_digest": OpaqueToken.digest(token),
            "family_id": f"fam-{user_id}",
            "user_id": user_id,
            "user_type": user_type,
            "client_id": "default" if user_type == UserTypeEnum.ADMIN.code else "member",
            "scopes": ["user.read"],
            "credential_revision": 1,
            "revoked": False,
            "expires_time": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
            "client_record_id": 100,
            "client_status": StatusEnum.ENABLE.code,
            "client_user_type": user_type,
            "current_client_credential_revision": 1,
            "account_status": (
                StatusEnum.ENABLE.code if user_type == UserTypeEnum.ADMIN.code else None
            ),
            "current_user_credential_revision": 1 if user_type == UserTypeEnum.ADMIN.code else None,
            "user_authorization_revision": 1,
            "account_dept_id": 10 if user_type == UserTypeEnum.ADMIN.code else None,
            "global_revision": 1,
        }

    tokens = {
        ("admin", OpaqueToken.digest(admin_token)): _facts(
            admin_token, 1001, UserTypeEnum.ADMIN.code, 9301
        ),
        ("member", OpaqueToken.digest(member_token)): _facts(
            member_token, member_id, UserTypeEnum.MEMBER.code, 9302
        ),
    }

    oauth2 = OAuth2TokenServiceImpl()
    oauth2.settings = settings
    oauth2.authentication = SimpleNamespace(
        session_facts=AsyncMock(
            side_effect=lambda digest, app_id, domain: tokens.get((domain, digest))
        ),
    )
    token_provider = OAuth2TokenServiceProviderAdapter()
    token_provider.delegate = oauth2

    permission_service = PermissionServiceImpl()
    permission_service.settings = SimpleNamespace(owner_user_id="10100000010001")
    permission_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value="1:1")
    )
    permission_service._roles = AsyncMock(
        return_value=[SimpleNamespace(id=1, code="operator", status=StatusEnum.ENABLE.code)]
    )
    permission_service.access_policy = SimpleNamespace(
        is_owner=lambda uid: False,
        is_delegatable_menu=lambda menu: menu.permission in admin_permissions,
    )
    permission_service.menus = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(
                    all=lambda: [
                        SimpleNamespace(
                            id=idx,
                            parent_id=0,
                            status=StatusEnum.ENABLE.code,
                            kind="action",
                            permission=code,
                        )
                        for idx, code in enumerate(sorted(admin_permissions), start=1)
                    ]
                )
            )
        )
    )

    system_settings = application.container.get(SystemSettings)
    workloads = SystemWorkloadServiceImpl()
    workloads.settings = system_settings
    workloads.security_settings = settings
    workloads.capability_providers = [
        SystemWorkloadCapabilityProvider(),
        MemberWorkloadCapabilityProvider(),
    ]
    workloads.load_capability_providers()

    public_contexts = SystemPublicRequestContextProvider()
    public_contexts.settings = system_settings
    public_contexts.workloads = workloads

    request_access = SystemRequestAccessProvider()
    request_access.exemption_providers = [
        SystemRequestAccessExemptionProvider(),
        MemberRequestAccessExemptionProvider(),
    ]
    request_access.load_exemptions()

    permission_provider = PermissionServiceProviderAdapter()
    permission_provider.delegate = permission_service
    security = SecurityService(settings, token_provider, permission_provider, None, context)

    app = FastAPI()
    app.state.security = security
    app.state.application_context = SimpleNamespace(
        container=SimpleNamespace(
            get=lambda iface: (
                context if iface is SecurityContext else application.container.get(iface)
            ),
            get_optional=lambda iface: (
                context if iface is SecurityContext else application.container.get_optional(iface)
            ),
        )
    )
    app.state.protection = SimpleNamespace(
        rate_limiter=SimpleNamespace(
            acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
        )
    )
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None

    @app.exception_handler(SecurityException)
    async def handle_security(_, error: SecurityException):
        status_code = 403 if error.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=status_code, content={"code": error.error_code.code, "msg": error.msg}
        )

    @app.exception_handler(ServiceException)
    async def handle_service(_, error: ServiceException):
        status_code = 403 if error.error_code is GlobalErrorCodeConstants.DEMO_DENY else 200
        return JSONResponse(
            status_code=status_code,
            content={
                "code": error.error_code.code,
                "message": error.msg,
                "data": None,
                "error": None,
            },
        )

    @app.exception_handler(IllegalArgumentException)
    async def handle_illegal(_, error: IllegalArgumentException):
        return JSONResponse(
            status_code=400,
            content={
                "code": error.error_code.code,
                "message": error.msg,
                "data": None,
                "error": None,
            },
        )

    @app.middleware("http")
    async def bind_execution(request: Request, call_next):
        with application.execution():
            return await call_next(request)

    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

    orig_get_bean = application.get_bean

    async def start() -> tuple[FastAPI, str, str]:
        def _get_bean(iface):
            if iface is SecurityService:
                return security
            if iface is SecurityContext:
                return context
            return orig_get_bean(iface)

        application.get_bean = _get_bean
        await security.open(
            workloads=SimpleNamespace(authenticate=workloads.authenticate),
            request_access=request_access,
        )
        access_guard = SecurityAccess(
            public_contexts=public_contexts, service=security, request_access=request_access
        )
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
        return app, admin_token, member_token

    async def close() -> None:
        application.get_bean = orig_get_bean
        await security.close()

    return SimpleNamespace(start=start, close=close)


@pytest.mark.unit
def test_member_user_route_policies_and_vo_whitelist_rulings():
    """验证总管裁定 2/3/6：路由范围、VO 去 brokerage_enabled/total_point 及写白名单严格约束。"""
    public_contexts = SystemPublicRequestContextProvider()
    access_guard = SecurityAccess(
        public_contexts=public_contexts,
        service=SimpleNamespace(validate_policy=lambda *_: None),
    )
    probe = FastAPI()
    admin_mount = APIRouter(prefix="/admin-api/member")
    admin_mount.include_router(member_user_controller)
    app_mount = APIRouter(prefix="/app-api/member")
    app_mount.include_router(app_member_user_controller)
    registrar = RouteRegistrar(probe, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    registrar.include(RouterRegistration(router=admin_mount))
    registrar.include(RouterRegistration(router=app_mount))
    registrar.seal()

    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe.routes:
        if isinstance(route, APIRoute) and (
            route.path.startswith("/admin-api/member/user")
            or route.path.startswith("/app-api/member/user")
        ):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

    assert set(policies) == {
        ("GET", "/admin-api/member/user/simple-page"),
        ("GET", "/admin-api/member/user/simple-list-by-ids"),
        ("GET", "/admin-api/member/user/page"),
        ("GET", "/admin-api/member/user/get"),
        ("GET", "/admin-api/member/user/credentials"),
        ("GET", "/admin-api/member/user/online-devices"),
        ("DELETE", "/admin-api/member/user/online-devices"),
        ("PUT", "/admin-api/member/user/update"),
        ("PUT", "/admin-api/member/user/update-level"),
        ("PUT", "/admin-api/member/user/update-point"),
        ("GET", "/admin-api/member/user/point-adjustment"),
        ("GET", "/app-api/member/user/get"),
        ("PUT", "/app-api/member/user/update"),
        ("PUT", "/app-api/member/user/update-mobile"),
        ("POST", "/app-api/member/user/request-deletion"),
        ("PUT", "/app-api/member/user/update-password"),
        ("PUT", "/app-api/member/user/reset-password"),
        ("GET", "/app-api/member/user/online-devices"),
        ("DELETE", "/app-api/member/user/online-devices/others"),
        ("DELETE", "/app-api/member/user/online-devices/{tokenId}"),
    }
    expected_selector_policy = RoutePolicy(
        permissions=("member:user:query", "system:notification:send"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    assert policies[("GET", "/admin-api/member/user/simple-page")] == expected_selector_policy
    assert (
        policies[("GET", "/admin-api/member/user/simple-list-by-ids")] == expected_selector_policy
    )
    assert policies[("GET", "/admin-api/member/user/credentials")] == RoutePolicy(
        permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT
    )
    assert policies[("GET", "/admin-api/member/user/online-devices")] == RoutePolicy(
        permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT
    )
    assert policies[("DELETE", "/admin-api/member/user/online-devices")] == RoutePolicy(
        permissions=("member:user:update",), realm=SecurityRealm.ACCOUNT
    )
    expected_member_policy = RoutePolicy(
        domain="member",
        realm=SecurityRealm.ACCOUNT,
    )
    assert policies[("GET", "/app-api/member/user/online-devices")] == expected_member_policy
    assert (
        policies[("DELETE", "/app-api/member/user/online-devices/others")] == expected_member_policy
    )
    assert (
        policies[("DELETE", "/app-api/member/user/online-devices/{tokenId}")]
        == expected_member_policy
    )
    assert policies[("PUT", "/admin-api/member/user/update-level")].permissions == (
        "member:user:update-level",
    )
    assert policies[("PUT", "/admin-api/member/user/update-point")].permissions == (
        "member:user:update-point",
    )
    assert policies[("GET", "/admin-api/member/user/point-adjustment")] == RoutePolicy(
        permissions=("member:user:update-point", "member:point-record:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    assert ("PUT", "/app-api/member/user/update-mobile-by-weixin") not in policies
    assert policies[("PUT", "/app-api/member/user/reset-password")] == RoutePolicy.public(
        context=PublicContextConstants.MEMBER_AUTHENTICATION
    )

    # VO 裁定核对
    assert "brokerage_enabled" not in AppMemberUserInfoRespVO.model_fields
    assert "password" not in AppMemberUserInfoRespVO.model_fields
    assert "email" in AppMemberUserInfoRespVO.model_fields
    assert "level" in AppMemberUserInfoRespVO.model_fields
    assert "total_point" not in MemberUserRespVO.model_fields
    assert "password" not in MemberUserRespVO.model_fields
    assert "level_id" not in MemberUserUpdateReqVO.model_fields
    assert set(AppMemberUserUpdateReqVO.model_fields) == {"nickname", "avatar", "sex"}

    # 非白名单字段被 extra='forbid' 拒绝
    with pytest.raises(ValidationError):
        MemberUserUpdateReqVO(id="1001", level_id="1")
    with pytest.raises(ValidationError):
        AppMemberUserUpdateReqVO(nickname="新昵称", email="x@example.com")


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_identity_bind_unbind_and_soft_delete_reuse(user_sqlite_runtime):
    """验证身份凭证绑定、跨用户冲突拦截、归属校验与软删除后凭证复用。"""
    _, container = user_sqlite_runtime
    identity_service = container.get(MemberIdentityService)
    user_mapper = container.get(MemberUserMapper)

    u1 = await user_mapper.insert(
        MemberUserDO(
            mobile="13312341234", nickname="身份甲", status=StatusEnum.ENABLE.code, tag_ids=[]
        )
    )
    u2 = await user_mapper.insert(
        MemberUserDO(
            mobile="13800000000", nickname="身份乙", status=StatusEnum.ENABLE.code, tag_ids=[]
        )
    )

    # 不支持的凭证类型拦截
    with pytest.raises(ServiceException) as bad_type:
        await identity_service.bind_identity(
            MemberIdentityBindBO(user_id=u1.id, identity_type=99, identifier="bad")
        )
    assert bad_type.value.error_code is ErrorCodeConstants.IDENTITY_TYPE_NOT_SUPPORT

    # 绑定成功与幂等重绑
    bound = await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=u1.id,
            identity_type=MemberIdentityTypeEnum.EMAIL.code,
            identifier="u1@example.com",
            verified=True,
        )
    )
    same = await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=u1.id,
            identity_type=MemberIdentityTypeEnum.EMAIL.code,
            identifier="u1@example.com",
            verified=True,
        )
    )
    assert bound.id == same.id
    assert (
        await identity_service.get_user_id_by_identity(
            MemberIdentityQueryBO(
                identity_type=MemberIdentityTypeEnum.EMAIL.code, identifier="u1@example.com"
            )
        )
        == u1.id
    )

    # 已被他人绑定拦截
    with pytest.raises(ServiceException) as conflict:
        await identity_service.bind_identity(
            MemberIdentityBindBO(
                user_id=u2.id,
                identity_type=MemberIdentityTypeEnum.EMAIL.code,
                identifier="u1@example.com",
                verified=True,
            )
        )
    assert conflict.value.error_code is ErrorCodeConstants.IDENTITY_ALREADY_BOUND

    # 非本人解绑被拒
    with pytest.raises(ServiceException) as mismatch:
        await identity_service.unbind_identity(
            MemberIdentityUnbindBO(
                user_id=u2.id,
                identity_type=MemberIdentityTypeEnum.EMAIL.code,
                identifier="u1@example.com",
            )
        )
    assert mismatch.value.error_code is ErrorCodeConstants.IDENTITY_USER_MISMATCH

    # 本人解绑（软删除）后，active_key 置空，允许 u2 重新绑定同一凭证
    await identity_service.unbind_identity(
        MemberIdentityUnbindBO(
            user_id=u1.id,
            identity_type=MemberIdentityTypeEnum.EMAIL.code,
            identifier="u1@example.com",
        )
    )
    rebound = await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=u2.id,
            identity_type=MemberIdentityTypeEnum.EMAIL.code,
            identifier="u1@example.com",
            verified=True,
        )
    )
    assert rebound.user_id == u2.id


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_user_service_flows_password_mobile_disable_and_api(
    monkeypatch, user_sqlite_runtime
):
    """验证改手机同步 identity、改密/重设/禁用递增 credential_revision 并吊销令牌、软删手机复用与 MemberUserApi。"""
    _, container = user_sqlite_runtime
    user_service = container.get(MemberUserService)
    user_mapper = container.get(MemberUserMapper)
    identity_service = container.get(MemberIdentityService)
    group_service = container.get(MemberGroupService)
    tag_service = container.get(MemberTagService)
    user_api = container.get(MemberUserApi)
    encoder = container.get(PasswordEncoder)

    sms_api = container.get(SmsCodeApi)
    oauth2_api = container.get(OAuth2TokenApi)
    use_sms_mock = AsyncMock()
    revoke_tokens_mock = AsyncMock()
    monkeypatch.setattr(sms_api, "use_sms_code", use_sms_mock)
    monkeypatch.setattr(oauth2_api, "revoke_user_tokens", revoke_tokens_mock)
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(lambda: SimpleNamespace(require_client_ip=lambda: "127.0.0.1")),
    )

    gid = await group_service.create_group(
        MemberGroupCreateReqVO(name="档案组", remark=None, status=StatusEnum.ENABLE.code)
    )
    tid = await tag_service.create_tag(MemberTagCreateReqVO(name="核心标签"))

    u = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138000",
            nickname="原昵称",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            area_id=1,
            tag_ids=[],
        )
    )
    await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=u.id,
            identity_type=MemberIdentityTypeEnum.MOBILE.code,
            identifier="13800138000",
            verified=True,
        )
    )

    # 1. App 端修改资料（白名单字段，头像为已登记的公开图片）
    file_config_mapper = container.get(FileConfigMapper)
    file_mapper = container.get(FileMapper)
    flow_cfg = await file_config_mapper.insert(
        FileConfigDO(
            name="用户流DB配置",
            storage=FileStorageEnum.DB.code,
            status=StatusEnum.ENABLE.code,
            master=False,
            config={"domain": "https://files.example.test"},
        )
    )
    registered_avatar_url = (
        f"https://files.example.test/admin-api/infra/file/{flow_cfg.id}/get/usage/avatar/a.png"
    )
    await file_mapper.insert(
        FileDO(
            config_id=flow_cfg.id,
            name="a.png",
            original_name="a.png",
            path="a.png",
            storage_path="usage/avatar/a.png",
            url=registered_avatar_url,
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="image/png",
            size=68,
        )
    )
    await user_service.update_user_by_app(
        u.id,
        AppMemberUserUpdateReqVO(nickname="新昵称", avatar=registered_avatar_url, sex=1),
    )
    updated = await user_service.get_user(u.id)
    assert updated.nickname == "新昵称"
    assert updated.avatar == registered_avatar_url
    assert updated.sex == 1

    # 2. App 端修改手机：已绑原手机时未传 old_code 被拒；传齐原/新验证码后同步更新 member_user 与 member_identity
    with pytest.raises(IllegalArgumentException):
        await user_service.update_user_mobile(
            u.id, AppMemberUserUpdateMobileReqVO(mobile="13800138001", code="123456")
        )
    await user_service.update_user_mobile(
        u.id,
        AppMemberUserUpdateMobileReqVO(mobile="13800138001", code="654321", old_code="111111"),
    )
    assert use_sms_mock.await_count == 2
    assert (await user_service.get_user(u.id)).mobile == "13800138001"
    assert (
        await identity_service.get_user_id_by_identity(
            MemberIdentityQueryBO(
                identity_type=MemberIdentityTypeEnum.MOBILE.code, identifier="13800138000"
            )
        )
        is None
    )
    assert (
        await identity_service.get_user_id_by_identity(
            MemberIdentityQueryBO(
                identity_type=MemberIdentityTypeEnum.MOBILE.code, identifier="13800138001"
            )
        )
        == u.id
    )

    # 3. App 端改密：弱密码被拒；强密码递增 credential_revision 并吊销该会员全部令牌
    with pytest.raises(ServiceException):
        await user_service.update_user_password(
            u.id, AppMemberUserUpdatePasswordReqVO(password="123456", code="222222")
        )
    await user_service.update_user_password(
        u.id, AppMemberUserUpdatePasswordReqVO(password="MemberPass#2026", code="222222")
    )
    after_pwd = await user_service.get_user(u.id)
    assert after_pwd.credential_revision == 2
    assert await encoder.verify("MemberPass#2026", after_pwd.password) is True
    assert use_sms_mock.await_args.args[0].scene == SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code
    revoke_tokens_mock.assert_awaited_with(u.id, UserTypeEnum.MEMBER.code)

    # 4. 公开重置密码：先按手机号行锁核对启用归属，未注册手机直接抛 AUTH_RESET_CODE_INVALID 且不消费短信码；已注册手机绑定主体与版本递增并吊销令牌
    use_sms_mock.reset_mock()
    with pytest.raises(ServiceException) as no_mobile:
        await user_service.reset_user_password(
            AppMemberUserResetPasswordReqVO(
                mobile="13800138002", password="ResetPass#2026", code="333333"
            )
        )
    assert no_mobile.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
    use_sms_mock.assert_not_awaited()

    revoke_tokens_mock.reset_mock()
    await user_service.reset_user_password(
        AppMemberUserResetPasswordReqVO(
            mobile="13800138001", password="ResetPass#2026", code="333333"
        )
    )
    after_reset = await user_service.get_user(u.id)
    assert after_reset.credential_revision == 3
    assert await encoder.verify("ResetPass#2026", after_reset.password) is True
    assert use_sms_mock.await_args.args[0].scene == SmsSceneEnum.MEMBER_RESET_PASSWORD.code
    assert use_sms_mock.await_args.args[0].user_id == u.id
    assert use_sms_mock.await_args.args[0].credential_revision == 2
    revoke_tokens_mock.assert_awaited_once_with(u.id, UserTypeEnum.MEMBER.code)

    # 5. 后台更新会员资料 + 禁用踢下线
    revoke_tokens_mock.reset_mock()
    await user_service.update_user(
        MemberUserUpdateReqVO(
            id=str(u.id),
            nickname="后台改名",
            email="member-u@example.com",
            group_id=str(gid),
            tag_ids=[str(tid)],
            status=StatusEnum.DISABLE.code,
        )
    )
    after_admin = await user_service.get_user(u.id)
    assert after_admin.nickname == "后台改名"
    assert after_admin.group_id == gid
    assert after_admin.tag_ids == [str(tid)]
    assert after_admin.status == StatusEnum.DISABLE.code
    assert after_admin.credential_revision == 4
    revoke_tokens_mock.assert_awaited_once_with(u.id, UserTypeEnum.MEMBER.code)
    assert (
        await identity_service.get_user_id_by_identity(
            MemberIdentityQueryBO(
                identity_type=MemberIdentityTypeEnum.EMAIL.code,
                identifier="member-u@example.com",
            )
        )
        == u.id
    )

    # 6. 跨模块 MemberUserApi 校验
    database = container.get(SessionProvider)
    async with database.transaction():
        assert not await user_api.lock_enabled_user(u.id)
        assert not await user_api.lock_enabled_user(999999999)
    dto = await user_api.get_user(u.id)
    assert dto is not None and dto.id == u.id and dto.mobile == "13800138001"
    assert list((await user_api.get_user_map([u.id])).keys()) == [u.id]
    assert len(await user_api.get_user_list_by_nickname("后台")) >= 1
    assert (await user_api.get_user_by_mobile("13800138001")).id == u.id
    await user_api.validate_user(u.id)
    with pytest.raises(ServiceException) as missing_api:
        await user_api.validate_user(999999999)
    assert missing_api.value.error_code is ErrorCodeConstants.USER_NOT_EXISTS

    # 7. 软删除会员后，可重新注册相同手机号与邮箱（mobile_active_key/email_active_key 生效）
    await user_mapper.delete_by_id(u.id)
    reborn = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138001",
            email="member-u@example.com",
            nickname="软删重建",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )
    assert reborn.id != u.id
    async with database.transaction():
        assert await user_api.lock_enabled_user(reborn.id)


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_user_http_admin_app_and_cross_domain_isolation(user_sqlite_runtime):
    """验证管理后台分页/详情关联回填、App 端个人中心接口以及管理员/会员跨域令牌互拒。"""
    runtime_app, container = user_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    group_service = container.get(MemberGroupService)
    tag_service = container.get(MemberTagService)

    gid = await group_service.create_group(
        MemberGroupCreateReqVO(name="HTTP分组", remark=None, status=StatusEnum.ENABLE.code)
    )
    tid = await tag_service.create_tag(MemberTagCreateReqVO(name="HTTP标签"))
    member = await user_mapper.insert(
        MemberUserDO(
            mobile="15777777777",
            email="http-member@example.com",
            nickname="HTTP会员",
            avatar="https://example.com/u.png",
            sex=1,
            area_id=1,
            group_id=gid,
            tag_ids=[str(tid)],
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
        )
    )

    harness = _build_user_http_app(
        runtime_app=runtime_app,
        member_id=member.id,
        admin_permissions={"member:user:query", "member:user:update"},
    )
    app, admin_token, member_token = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 跨域令牌互拒
            assert (
                await client.get(
                    "/admin-api/member/user/page",
                    headers={"Authorization": f"Bearer {member_token}"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/app-api/member/user/get",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).status_code == 401

            # 后台详情：回填 groupName、tagNames、areaName，levelName=None，无 totalPoint/password
            admin_get = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert admin_get.status_code == 200
            data = admin_get.json()["data"]
            assert data["id"] == str(member.id)
            assert data["groupName"] == "HTTP分组"
            assert data["tagNames"] == ["HTTP标签"]
            assert data["areaName"] == "中国"
            birthday = await client.put(
                "/admin-api/member/user/update",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "birthday": "1998-05-20"},
            )
            assert birthday.json()["code"] == 0
            stored = await user_mapper.select_by_id(member.id)
            assert stored.birthday == datetime(1998, 5, 20)
            detail = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert detail.json()["data"]["birthday"] == "1998-05-20"
            assert data["levelName"] is None
            assert "totalPoint" not in data
            assert "password" not in data

            identity_service = container.get(MemberIdentityService)
            for kind, identifier in (
                (MemberIdentityTypeEnum.MOBILE, member.mobile),
                (MemberIdentityTypeEnum.WECHAT, "wechat:private-id"),
            ):
                await identity_service.bind_identity(
                    MemberIdentityBindBO(
                        user_id=member.id,
                        identity_type=kind.code,
                        identifier=identifier,
                        verified=True,
                        extra={"openid": "private-id"},
                    )
                )
            credentials = await client.get(
                f"/admin-api/member/user/credentials?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert credentials.status_code == 200
            body = credentials.json()["data"]
            assert body["passwordSet"] is False
            assert sorted(body["identities"], key=lambda item: item["identityType"]) == [
                {"identityType": 1, "mobile": "157****7777", "verified": True},
                {"identityType": 4, "mobile": None, "verified": True},
            ]
            missing_credentials = await client.get(
                "/admin-api/member/user/credentials?id=999999999",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert missing_credentials.json()["code"] == ErrorCodeConstants.USER_NOT_EXISTS.code

            # 后台查不存在会员抛 USER_NOT_EXISTS
            missing = await client.get(
                "/admin-api/member/user/get?id=999999999",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert missing.json()["code"] == ErrorCodeConstants.USER_NOT_EXISTS.code

            # 后台按 tagIds 分页查询（JsonArrayContains）
            page = await client.get(
                f"/admin-api/member/user/page?page=1&pageSize=10&tagIds={tid}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert page.status_code == 200
            assert page.json()["data"]["total"] == 1
            assert page.json()["data"]["items"][0]["groupName"] == "HTTP分组"
            assert page.json()["data"]["items"][0]["tagNames"] == ["HTTP标签"]

            # 后台更新拒绝传 levelId
            bad_admin_upd = await client.put(
                "/admin-api/member/user/update",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "levelId": "1"},
            )
            assert bad_admin_upd.status_code == 422

            # App 端个人中心详情：无 brokerageEnabled、无 password，level=None
            app_get = await client.get(
                "/app-api/member/user/get",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert app_get.status_code == 200
            app_data = app_get.json()["data"]
            assert app_data["id"] == str(member.id)
            assert app_data["nickname"] == "HTTP会员"
            assert app_data["email"] == "http-member@example.com"
            assert app_data["level"] is None
            assert "brokerageEnabled" not in app_data
            assert "password" not in app_data

            # App 端更新资料仅允许白名单字段
            bad_app_upd = await client.put(
                "/app-api/member/user/update",
                headers={"Authorization": f"Bearer {member_token}"},
                json={"nickname": "非法", "email": "hack@example.com"},
            )
            assert bad_app_upd.status_code == 422

            ok_app_upd = await client.put(
                "/app-api/member/user/update",
                headers={"Authorization": f"Bearer {member_token}"},
                json={"nickname": "自助改名", "sex": 2},
            )
            assert ok_app_upd.status_code == 200
            assert ok_app_upd.json()["data"] is True
    finally:
        await harness.close()


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_reset_password_anti_enumeration_http(user_sqlite_runtime, monkeypatch):
    """验证公开重置密码先锁核当前有效会员再消费绑定主体与版本的短信码，不存在手机号与验证码错误返回完全一致。"""
    runtime_app, container = user_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    user_service = container.get(MemberUserService)

    registered_mobile = "15777777888"
    unregistered_mobile = "15777777999"
    member = await user_mapper.insert(
        MemberUserDO(
            mobile=registered_mobile,
            nickname="防枚举会员",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )

    sms_calls: list[tuple[str, int | None, int | None]] = []
    sms_behavior: dict[str, Exception | None] = {}

    async def _fake_use_sms_code(req_dto):
        sms_calls.append((req_dto.mobile, req_dto.user_id, req_dto.credential_revision))
        err = sms_behavior.get(req_dto.mobile)
        if err is not None:
            raise err

    monkeypatch.setattr(user_service.sms_code_api, "use_sms_code", _fake_use_sms_code)
    monkeypatch.setattr(
        user_service.oauth2_token_api, "revoke_user_tokens", AsyncMock(return_value=None)
    )

    harness = _build_user_http_app(
        runtime_app=runtime_app,
        member_id=member.id,
        admin_permissions={"member:user:query"},
    )
    app, _admin_token, _member_token = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            headers = {"Origin": "http://testserver"}

            # 1) 不存在手机号（锁查未命中）vs 存在手机号但验证码错误（SMS_CODE_NOT_CORRECT）
            sms_behavior[unregistered_mobile] = ServiceException(
                SystemErrorCodeConstants.SMS_CODE_NOT_FOUND
            )
            sms_behavior[registered_mobile] = ServiceException(
                SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT
            )
            resp_unregistered = await client.put(
                "/app-api/member/user/reset-password",
                headers=headers,
                json={
                    "mobile": unregistered_mobile,
                    "password": "StrongReset#2026",
                    "code": "000000",
                },
            )
            resp_wrong_code = await client.put(
                "/app-api/member/user/reset-password",
                headers=headers,
                json={
                    "mobile": registered_mobile,
                    "password": "StrongReset#2026",
                    "code": "999999",
                },
            )
            assert resp_unregistered.status_code == resp_wrong_code.status_code == 200
            assert resp_unregistered.json() == resp_wrong_code.json()
            assert sms_calls == [(registered_mobile, member.id, 1)]

            baseline_body = resp_unregistered.json()
            assert baseline_body["code"] == ErrorCodeConstants.AUTH_RESET_CODE_INVALID.code

            # 2) 不存在手机号（含弱密码）不调 use_sms_code 且与存在手机号过期/已用/超限返回完全一致
            sms_behavior[unregistered_mobile] = None
            resp_unregistered_ok_code = await client.put(
                "/app-api/member/user/reset-password",
                headers=headers,
                json={
                    "mobile": unregistered_mobile,
                    "password": "123",
                    "code": "123456",
                },
            )
            assert resp_unregistered_ok_code.status_code == 200
            assert resp_unregistered_ok_code.json() == baseline_body
            assert len(sms_calls) == 1

            for err_code in (
                SystemErrorCodeConstants.SMS_CODE_NOT_FOUND,
                SystemErrorCodeConstants.SMS_CODE_EXPIRED,
                SystemErrorCodeConstants.SMS_CODE_USED,
                SystemErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED,
            ):
                sms_behavior[registered_mobile] = ServiceException(err_code)
                resp_other = await client.put(
                    "/app-api/member/user/reset-password",
                    headers=headers,
                    json={
                        "mobile": registered_mobile,
                        "password": "StrongReset#2026",
                        "code": "123456",
                    },
                )
                assert resp_other.status_code == 200
                assert resp_other.json() == baseline_body
    finally:
        await harness.close()


@pytest.mark.unit
def test_zero_call_user_mapper_and_service_methods_removed():
    """确认全仓零调用的 select_by_username 与 get_user_count_by_{group,level,tag}_id 已删除。"""
    assert not hasattr(MemberUserMapper, "select_by_username")
    for method_name in (
        "get_user_count_by_group_id",
        "get_user_count_by_level_id",
        "get_user_count_by_tag_id",
    ):
        assert not hasattr(MemberUserService, method_name)
        assert not hasattr(MemberUserServiceImpl, method_name)


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_app_update_avatar_only_accepts_registered_public_images(user_sqlite_runtime):
    """验证会员自助改头像仅允许已登记的公开头像图片或清空，旧值不变与只改昵称放行，管理端不受限。"""
    _, container = user_sqlite_runtime
    user_service = container.get(MemberUserService)
    user_mapper = container.get(MemberUserMapper)
    file_config_mapper = container.get(FileConfigMapper)
    file_mapper = container.get(FileMapper)
    file_service = container.get(FileService)

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
    )

    avatar_config = await file_config_mapper.insert(
        FileConfigDO(
            name="头像测试DB配置",
            storage=FileStorageEnum.DB.code,
            status=StatusEnum.ENABLE.code,
            master=True,
            config={"domain": "https://files.example.test"},
        )
    )
    uploaded_avatar_url = await file_service.create_app_avatar_file(png_bytes, "avatar.png")
    private_image_url = await file_service.create_file(
        png_bytes,
        visibility=FileVisibilityEnum.PRIVATE,
        name="private.png",
        type_hint="image/png",
        config_id=avatar_config.id,
    )
    public_txt_url = await file_service.create_file(
        b"hello world",
        visibility=FileVisibilityEnum.PUBLIC,
        name="note.txt",
        type_hint="text/plain",
        config_id=avatar_config.id,
    )
    public_bmp_url = await file_service.create_file(
        b"BM" + bytes(54),
        visibility=FileVisibilityEnum.PUBLIC,
        name="bitmap.bmp",
        type_hint="image/bmp",
        config_id=avatar_config.id,
    )
    assert await file_mapper.select_by_url(uploaded_avatar_url) is not None

    legacy_external_url = "https://legacy-cdn.example.com/old-avatar.png"
    user = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138901",
            nickname="头像校验会员",
            avatar=legacy_external_url,
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )

    # 1) 只改昵称不传 avatar：放行且旧外链保持不变
    await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(nickname="仅改昵称"))
    current = await user_service.get_user(user.id)
    assert current.nickname == "仅改昵称"
    assert current.avatar == legacy_external_url

    # 2) 显式带与库里当前值相同的旧外链：放行
    await user_service.update_user_by_app(
        user.id, AppMemberUserUpdateReqVO(nickname="带旧头像改名", avatar=legacy_external_url)
    )
    current = await user_service.get_user(user.id)
    assert current.nickname == "带旧头像改名"
    assert current.avatar == legacy_external_url

    # 3) 拒绝：外部网址、未登记图片、私有文件、非图片文件、非头像允许的图片格式
    for invalid_url in (
        "https://evil.example.com/phish.png",
        f"https://files.example.test/admin-api/infra/file/{avatar_config.id}/get/usage/avatar/unknown.png",
        private_image_url,
        public_txt_url,
        public_bmp_url,
    ):
        with pytest.raises(ServiceException) as caught:
            await user_service.update_user_by_app(
                user.id, AppMemberUserUpdateReqVO(nickname="不应生效", avatar=invalid_url)
            )
        assert caught.value.error_code is ErrorCodeConstants.USER_AVATAR_INVALID
        assert caught.value.error_code.code == 1_003_001_007
        unchanged = await user_service.get_user(user.id)
        assert unchanged.nickname == "带旧头像改名"
        assert unchanged.avatar == legacy_external_url

    # 4) 通过：经头像上传得到的地址
    await user_service.update_user_by_app(
        user.id, AppMemberUserUpdateReqVO(avatar=uploaded_avatar_url)
    )
    assert (await user_service.get_user(user.id)).avatar == uploaded_avatar_url

    # 5) 通过：清空头像（空串、空白串、None）
    await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(avatar=""))
    assert (await user_service.get_user(user.id)).avatar is None

    await user_service.update_user_by_app(
        user.id, AppMemberUserUpdateReqVO(avatar=uploaded_avatar_url)
    )
    await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(avatar=None))
    assert (await user_service.get_user(user.id)).avatar is None

    # 6) 管理端修改会员资料不改，仍允许直接更新头像地址
    admin_external = "https://admin-set.example.com/staff.png"
    await user_service.update_user(MemberUserUpdateReqVO(id=str(user.id), avatar=admin_external))
    assert (await user_service.get_user(user.id)).avatar == admin_external


@pytest.mark.unit
def test_member_user_convert_page_raises_conflict_on_missing_references():
    """后台分页转换器对非空但缺失的分组、标签或等级引用必须报冲突，而非静默回填 None 或忽略。"""
    from framework.common.page import PageResult
    from module_member.convert.user.member_user_convert import MemberUserConvert
    from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
    from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    base_kwargs = dict(
        id=101,
        nickname="转换测试",
        status=StatusEnum.ENABLE.code,
        point=0,
        experience=0,
        create_time=now,
    )
    # 1) 真正无关联（group_id=None, level_id=None, tag_ids=[]）正常返回 None/[]
    clean_user = MemberUserDO(**base_kwargs, group_id=None, level_id=None, tag_ids=[])
    clean_page = MemberUserConvert.to_admin_resp_page(
        PageResult(items=[clean_user], total=1),
        group_map={},
        tag_map={},
        area_name_map={},
        level_name_map={},
    )
    assert clean_page.items[0].group_name is None
    assert clean_page.items[0].level_name is None
    assert clean_page.items[0].tag_names == []

    # 2) 非空 group_id 缺失 -> CONFLICT
    broken_group = MemberUserDO(**base_kwargs, group_id=9001, level_id=None, tag_ids=[])
    with pytest.raises(ServiceException) as err_group:
        MemberUserConvert.to_admin_resp_page(
            PageResult(items=[broken_group], total=1),
            group_map={},
            tag_map={},
            area_name_map={},
            level_name_map={},
        )
    assert err_group.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 3) 非空 tag_ids 存在缺失 -> CONFLICT
    valid_group = MemberGroupDO(id=10, name="有效分组", status=StatusEnum.ENABLE.code)
    broken_tag = MemberUserDO(**base_kwargs, group_id=10, level_id=None, tag_ids=["9002"])
    with pytest.raises(ServiceException) as err_tag:
        MemberUserConvert.to_admin_resp_page(
            PageResult(items=[broken_tag], total=1),
            group_map={10: valid_group},
            tag_map={},
            area_name_map={},
            level_name_map={},
        )
    assert err_tag.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 4) 非空 level_id 缺失或未传 level_name_map -> CONFLICT
    valid_tag = MemberTagDO(id=20, name="有效标签")
    broken_level = MemberUserDO(**base_kwargs, group_id=10, level_id=9003, tag_ids=["20"])
    with pytest.raises(ServiceException) as err_level:
        MemberUserConvert.to_admin_resp_page(
            PageResult(items=[broken_level], total=1),
            group_map={10: valid_group},
            tag_map={20: valid_tag},
            area_name_map={},
            level_name_map={},
        )
    assert err_level.value.error_code is GlobalErrorCodeConstants.CONFLICT


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_assigning_disabled_group_to_member_is_rejected(user_sqlite_runtime):
    """管理员给会员分配已禁用分组必须拒绝，已持有旧停用分组仅改其他资料时保持兼容。"""
    _, container = user_sqlite_runtime
    user_service = container.get(MemberUserService)
    group_service = container.get(MemberGroupService)
    user_mapper = container.get(MemberUserMapper)

    disabled_gid = await group_service.create_group(
        MemberGroupCreateReqVO(name="停用目标分组", remark=None, status=StatusEnum.DISABLE.code)
    )
    enabled_gid = await group_service.create_group(
        MemberGroupCreateReqVO(name="启用目标分组", remark=None, status=StatusEnum.ENABLE.code)
    )
    user = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138977",
            nickname="分组校验会员",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )

    with pytest.raises(ServiceException) as disabled_err:
        await user_service.update_user(
            MemberUserUpdateReqVO(id=str(user.id), group_id=str(disabled_gid))
        )
    assert disabled_err.value.error_code is GlobalErrorCodeConstants.CONFLICT
    assert (await user_service.get_user(user.id)).group_id is None

    # 分配启用分组成功
    await user_service.update_user(
        MemberUserUpdateReqVO(id=str(user.id), group_id=str(enabled_gid))
    )
    assert (await user_service.get_user(user.id)).group_id == enabled_gid

    # 将该分组停用后，已持有该分组的会员仅修改其他资料（昵称）仍保持兼容且保留原分组引用
    await group_service.update_group_status(enabled_gid, StatusEnum.DISABLE.code)
    await user_service.update_user(
        MemberUserUpdateReqVO(
            id=str(user.id), nickname="保留旧停用分组改昵称", group_id=str(enabled_gid)
        )
    )
    refreshed = await user_service.get_user(user.id)
    assert refreshed is not None
    assert refreshed.nickname == "保留旧停用分组改昵称"
    assert refreshed.group_id == enabled_gid

    # 并发同时更新 mobile + email 撞唯一约束时，事务外主库复查准确映射 USER_MOBILE_USED / USER_EMAIL_USED
    from unittest.mock import AsyncMock

    from framework.starter_database.public import DatabaseErrorCodes, DatabaseException

    owner = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138978",
            email="conflict-owner@example.com",
            nickname="已有联系方式会员",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )
    orig_update_tx = user_service._update_user_tx
    user_service._update_user_tx = AsyncMock(
        side_effect=DatabaseException(
            DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_user_mobile"
        )
    )
    try:
        with pytest.raises(ServiceException) as mobile_conflict:
            await user_service.update_user(
                MemberUserUpdateReqVO(
                    id=str(user.id), mobile=owner.mobile, email="free-mail@example.com"
                )
            )
        assert mobile_conflict.value.error_code is ErrorCodeConstants.USER_MOBILE_USED

        with pytest.raises(ServiceException) as email_conflict:
            await user_service.update_user(
                MemberUserUpdateReqVO(id=str(user.id), mobile="13800138979", email=owner.email)
            )
        assert email_conflict.value.error_code is ErrorCodeConstants.USER_EMAIL_USED
    finally:
        user_service._update_user_tx = orig_update_tx


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_request_deletion_requires_bound_sms_and_preserves_first_request(
    monkeypatch, user_sqlite_runtime
):
    _, container = user_sqlite_runtime
    users = container.get(MemberUserMapper)
    service = container.get(MemberUserService)
    member = await users.insert(MemberUserDO(mobile="13700137011"))
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(lambda: SimpleNamespace(require_client_ip=lambda: "127.0.0.1")),
    )
    consume = AsyncMock(side_effect=ServiceException(SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT))
    revoke = AsyncMock()
    monkeypatch.setattr(container.get(SmsCodeApi), "use_sms_code", consume)
    monkeypatch.setattr(container.get(OAuth2TokenApi), "revoke_user_tokens", revoke)
    with pytest.raises(ServiceException) as rejected:
        await service.request_deletion(member.id, "1234")
    assert rejected.value.error_code is SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT
    assert (await users.select_by_id(member.id)).deletion_requested_at is None
    revoke.assert_not_awaited()

    consume.side_effect = None
    await service.request_deletion(member.id, "5678")
    dto = consume.await_args.args[0]
    assert (dto.scene, dto.mobile, dto.user_id, dto.credential_revision) == (
        SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code,
        member.mobile,
        member.id,
        1,
    )
    first = await users.select_by_id(member.id)
    assert first.deletion_requested_at is not None and first.credential_revision == 2
    await service.request_deletion(member.id, "5678")
    assert (
        await users.select_by_id(member.id)
    ).deletion_requested_at == first.deletion_requested_at
    assert consume.await_count == 2
    revoke.assert_awaited_once_with(member.id, UserTypeEnum.MEMBER.code)


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_deletion_isolated_at_seven_days_and_mobile_can_register_again(
    monkeypatch, user_sqlite_runtime
):
    _, container = user_sqlite_runtime
    service = container.get(MemberUserService)
    users = container.get(MemberUserMapper)
    addresses = container.get(MemberAddressMapper)
    identities = container.get(MemberIdentityMapper)
    points = container.get(MemberPointRecordMapper)
    signs = container.get(MemberSignInRecordMapper)
    social = container.get(SocialUserApi)

    async def get_binding(user_type, user_id, social_type):
        if (
            user_type == UserTypeEnum.MEMBER.code
            and user_id == member.id
            and social_type == SocialTypeEnum.WECHAT_MP.code
        ):
            return SimpleNamespace(openid="test-binding")
        return None

    unbind = AsyncMock()
    monkeypatch.setattr(social, "get_social_user_by_user_id", get_binding)
    monkeypatch.setattr(social, "unbind_social_user", unbind)
    now = datetime.now(timezone.utc)
    cutoff = now.replace(tzinfo=None) - timedelta(days=7)
    early = await users.insert(
        MemberUserDO(mobile="13700137012", deletion_requested_at=cutoff + timedelta(seconds=1))
    )
    failed = await users.insert(
        MemberUserDO(mobile="13700137013", deletion_requested_at=cutoff - timedelta(days=1))
    )
    mobile = "13700137014"
    member = await users.insert(
        MemberUserDO(
            mobile=mobile,
            nickname="会员",
            password="stored",
            avatar="avatar",
            name="姓名",
            mark="备注",
            area_id=1,
            birthday=cutoff,
            point=25,
            level_id=777,
            deletion_requested_at=cutoff,
        )
    )
    address = await addresses.insert(
        MemberAddressDO(
            user_id=member.id, name="姓名", mobile=mobile, area_id=1, detail_address="地址"
        )
    )
    await addresses.delete_by_id(address.id)
    active = await addresses.insert(
        MemberAddressDO(
            user_id=member.id, name="姓名", mobile=mobile, area_id=1, detail_address="地址"
        )
    )
    identity = await identities.insert(
        MemberIdentityDO(
            user_id=member.id, identity_type=MemberIdentityTypeEnum.MOBILE.code, identifier=mobile
        )
    )
    point = await points.insert(
        MemberPointRecordDO(
            user_id=member.id,
            biz_id="1",
            biz_type=1,
            action=1,
            title="积分",
            point=25,
            total_point=25,
        )
    )
    sign = await signs.insert(MemberSignInRecordDO(user_id=member.id, day=1, sign_date=now.date()))

    async def revoke(user_id, user_type):
        if user_id == failed.id:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

    revoked = AsyncMock(side_effect=revoke)
    monkeypatch.setattr(container.get(OAuth2TokenApi), "revoke_user_tokens", revoked)
    assert await service.delete_due_users(now) == (1, 1)
    revoked.assert_any_await(member.id, UserTypeEnum.MEMBER.code)
    unbind.assert_awaited_once()
    binding = unbind.await_args.args[0]
    assert (binding.user_id, binding.user_type, binding.social_type, binding.openid) == (
        member.id,
        UserTypeEnum.MEMBER.code,
        SocialTypeEnum.WECHAT_MP.code,
        "test-binding",
    )
    assert (await users.select_by_id(early.id)).mobile == early.mobile
    assert (await users.select_by_id(failed.id)).deletion_requested_at is not None
    assert await users.select_by_id(member.id) is None
    with container.get(SessionProvider).options(include_deleted=True):
        old = await users.select_by_id(member.id)
        assert old.deleted and old.status == StatusEnum.DISABLE.code
        assert (
            now.replace(tzinfo=None)
            <= old.deletion_completed_at
            <= datetime.now(timezone.utc).replace(tzinfo=None)
        )
        for field in (
            "mobile",
            "nickname",
            "avatar",
            "name",
            "birthday",
            "area_id",
            "mark",
            "password",
            "deletion_requested_at",
        ):
            assert getattr(old, field) is None
        assert await identities.select_by_id(identity.id) is None
        assert await addresses.select_by_id(address.id) is None
        assert await addresses.select_by_id(active.id) is None
    assert (await points.select_by_id(point.id)).point == 25
    assert (await signs.select_by_id(sign.id)).user_id == member.id

    auth = container.get(MemberAuthService)
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "40"}),
            )
        ),
    )
    monkeypatch.setattr(container.get(SmsCodeApi), "use_sms_code", AsyncMock())
    monkeypatch.setattr(auth, "_create_token_after_login_success", AsyncMock())
    await auth.sms_login(AppAuthSmsLoginReqVO(mobile=mobile, code="1234"))
    new = await users.select_by_mobile(mobile)
    assert new.id != member.id and new.point == 0 and new.level_id is None


@pytest.mark.unit
def test_retention_job_parameters():
    assert MemberUserRetentionCleanParameters().batch_size == 100
    assert SmsCleanParameters().retain_days == 180
    assert SmsCleanParameters().batch_size == 100
    for bad in ({"batch_size": 0}, {"batch_size": 1001}, {"retain_days": 0}):
        with pytest.raises(ValidationError):
            SmsCleanParameters.model_validate(bad)


async def _check_retention(runtime):
    """固定调度时刻，用真实 SQL 验证两个任务的界限、主体隔离和重复执行。"""
    _, container = runtime
    database = container.get(SessionProvider)
    metadata = MemberUserDO.metadata
    names = (
        "member_config",
        "system_login_log",
        "system_sms_code",
        "system_sms_log",
        "system_oauth2_client",
        "system_oauth2_refresh_token",
        "system_oauth2_access_token",
        "system_oauth2_approve",
        "system_oauth2_code",
        "system_notification_message",
        "system_social_user",
        "system_social_user_bind",
        "infra_api_access_log",
        "infra_api_error_log",
    )
    config, login, sms_code, sms_log = (metadata.tables[name] for name in names[:4])
    refresh = metadata.tables["system_oauth2_refresh_token"]
    access = metadata.tables["system_oauth2_access_token"]
    member = MemberUserDO.__table__
    now = datetime(2025, 10, 1, 12)
    boundary = now - timedelta(days=180)
    expired = now - timedelta(days=181)
    mobile = "13700137901"
    context = SimpleNamespace(scheduled_at=now.replace(tzinfo=timezone.utc))
    member_job = MemberUserRetentionCleanJob()
    member_job.member_user_service = container.get(MemberUserService)
    sms_job = SmsCleanJob()
    sms_job.sms_code_service = container.get(SmsCodeService)
    entry = database._transactions.registry.acquire(readonly=False)
    try:
        async with entry.engine.begin() as conn:
            await conn.run_sync(
                metadata.create_all, tables=[metadata.tables[name] for name in names]
            )
            audit = dict(create_time=now, update_time=now)
            await conn.execute(config.insert().values(id=1, **audit))
            for key, deleted, completed in (
                (1, True, expired),
                (2, True, boundary),
                (3, True, None),
                (4, False, None),
                (5, False, expired),
                (6, True, expired),
            ):
                await conn.execute(
                    member.insert().values(
                        id=key,
                        deleted=deleted,
                        deletion_completed_at=completed,
                        mobile=mobile if key == 4 else None,
                        **audit,
                    )
                )
            # 1 和 6 到期。7 是同编号员工，8 是第二条旧会员流水，跨越单行批次。
            for key, user in enumerate((1, 2, 3, 4, 5, 6, 1, 1), 1):
                await conn.execute(
                    login.insert().values(
                        id=key,
                        user_id=user,
                        user_type=2 if key == 7 else 1,
                        log_type=1,
                        result=0,
                        user_ip="127.0.0.1",
                        deleted=key == 8,
                        **audit,
                    )
                )
            # 同一会员的轮换历史、已撤销族到期后物理删除，其他认证域与同号新会员保留。
            for key, user, domain in (
                (1, 1, "member"),
                (2, 1, "member"),
                (3, 1, "admin"),
                (4, 4, "member"),
            ):
                token = dict(
                    id=key,
                    user_id=user,
                    user_type=1,
                    token_digest=f"test-{key}",
                    family_id=f"family-{user}",
                    application_id="test",
                    domain=domain,
                    client_id="member",
                    credential_revision=1,
                    expires_time=now,
                    revoked=key == 2,
                    deleted=key == 2,
                    **audit,
                )
                await conn.execute(refresh.insert().values(**token, consumed_time=expired))
                await conn.execute(
                    access.insert().values(**token, refresh_token_id=key, user_info={})
                )
            for key, user, kind, created in (
                (1, 1, 1, now),
                (2, 4, 1, now),
                (3, 1, 2, now),
                (4, None, 1, boundary),
                (5, None, 1, expired),
                (6, 1, 2, expired),
            ):
                row = dict(
                    id=key,
                    user_id=user,
                    user_type=kind,
                    mobile=mobile,
                    create_time=created,
                    update_time=now,
                    deleted=key == 6,
                )
                await conn.execute(
                    sms_code.insert().values(
                        **row,
                        code_digest="digest",
                        code_salt="salt",
                        create_ip="127.0.0.1",
                        scene=1,
                        expires_time=now,
                        today_index=1,
                    )
                )
                await conn.execute(
                    sms_log.insert().values(
                        **row,
                        channel_id=1,
                        channel_code="test",
                        template_id=1,
                        template_code="test",
                        template_type=1,
                        template_content="test",
                        template_params={},
                    )
                )

        async def ids(table):
            async with entry.engine.connect() as conn:
                return list((await conn.scalars(select(table.c.id).order_by(table.c.id))).all())

        params = MemberUserRetentionCleanParameters(batch_size=1)
        assert await member_job.execute(params, context) == "清理注销会员记录 9 条"
        assert await ids(login) == [2, 3, 4, 5, 7]
        assert await ids(sms_code) == await ids(sms_log) == [2, 3, 4, 5, 6]
        assert await member_job.execute(params, context) == "清理注销会员记录 0 条"
        assert await ids(refresh) == await ids(access) == [3, 4]
        assert (
            await sms_job.execute(SmsCleanParameters(retain_days=200), context)
            == "清理短信记录 0 条"
        )
        assert (
            await sms_job.execute(SmsCleanParameters(batch_size=1), context) == "清理短信记录 4 条"
        )
        assert await sms_job.execute(SmsCleanParameters(), context) == "清理短信记录 0 条"
        assert await ids(sms_code) == await ids(sms_log) == [2, 3, 4]
        assert await ids(login) == [2, 3, 4, 5, 7]
    finally:
        entry.release()


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_and_sms_retention(user_sqlite_runtime):
    await _check_retention(user_sqlite_runtime)


@pytest.mark.asyncio
async def test_real_mysql_member_and_sms_retention(tmp_path):
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_retention_",
        purpose="member_retention",
        repo_root=Path(__file__).resolve().parents[3],
        sql_files=(),
        include_redis_db=None,
    ) as (resources, db_name, _):
        url = f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        async with _user_runtime(
            tmp_path, url, 925, owned_mysql_checkout(resources, db_name)
        ) as runtime:
            await _check_retention(runtime)
