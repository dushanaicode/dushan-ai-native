from __future__ import annotations

import ast
import asyncio
import importlib
import json
import re
import tomllib
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
import yaml
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    bind_application_database,
    owned_mysql_checkout,
    owned_postgres_schema,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ErrorCode, GlobalErrorCodeConstants, ServiceException
from framework.starter_auth.public import AuthorizationRequest
from framework.starter_data_permission.public import DataScope, DataScopeRule
from framework.starter_database.connection.engine_entry import EngineEntry
from framework.starter_database.public import (
    DatabaseSettings,
    DataSourceSettings,
    SessionProvider,
)
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.password_encoder import PasswordEncoder
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_web.middleware.access_log_middleware import AccessLogMiddleware
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RequestContext, Result, RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.controller.app.auth.app_member_auth_controller import (
    app_member_auth_controller,
)
from module_member.controller.app.auth.member_auth_cookies import MemberAuthCookies
from module_member.controller.app.auth.vo.app_auth_login_req_vo import AppAuthLoginReqVO
from module_member.controller.app.auth.vo.app_auth_login_resp_vo import AppAuthLoginRespVO
from module_member.controller.app.auth.vo.app_auth_member_sms_send_req_vo import (
    AppAuthMemberSmsSendReqVO,
)
from module_member.controller.app.auth.vo.app_auth_sms_login_req_vo import AppAuthSmsLoginReqVO
from module_member.controller.app.auth.vo.app_auth_sms_send_req_vo import AppAuthSmsSendReqVO
from module_member.controller.app.auth.vo.app_auth_social_login_req_vo import (
    AppAuthSocialLoginReqVO,
)
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.router import routers as member_routers
from module_member.service.auth.member_auth_service import MemberAuthService
from module_member.service.auth.member_auth_service_impl import MemberAuthServiceImpl
from module_member.spi.auth.member_request_access_exemption_provider import (
    MemberRequestAccessExemptionProvider,
)
from module_member.spi.member.member_auth_subject_provider_adapter import (
    MemberAuthSubjectProviderAdapter,
)
from module_member.spi.member.member_contact_provider_adapter import (
    MemberContactProviderAdapter,
)
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.auth.auth_security_api_impl import AuthSecurityApiImpl
from module_system.api.oauth2.dto.oauth2_access_token_check_resp_dto import (
    OAuth2AccessTokenCheckRespDTO,
)
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.config.system_settings import SystemSettings
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.service.member.member_service_impl import MemberServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)
from module_system.spi.auth.system_request_access_exemption_provider import (
    SystemRequestAccessExemptionProvider,
)
from module_system.spi.auth.system_request_access_provider import SystemRequestAccessProvider
from module_system.spi.member.dto.member_auth_subject_dto import MemberAuthSubjectDTO
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider
from module_system.spi.member.member_contact_provider import MemberContactProvider
from module_system.spi.oauth2.oauth2_token_service_provider_adapter import (
    OAuth2TokenServiceProviderAdapter,
)
from module_system.spi.permission.permission_service_provider_adapter import (
    PermissionServiceProviderAdapter,
)
from module_system.spi.permission.system_data_exemption_provider import SystemDataExemptionProvider
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "dushan-backend"
MEMBER_MODULE_ROOT = BACKEND_ROOT / "module_member"
SYSTEM_MODULE_ROOT = BACKEND_ROOT / "module_system"
MEMBER_IMPLEMENTATIONS = [
    "module_member." + ".".join(path.relative_to(MEMBER_MODULE_ROOT).with_suffix("").parts)
    for path in sorted(MEMBER_MODULE_ROOT.rglob("*.py"))
    if path.name != "__init__.py"
]


@pytest.mark.unit
@pytest.mark.parametrize("name", MEMBER_IMPLEMENTATIONS)
def test_module_member_imports(name: str):
    """module_member 下所有源码模块都能无报错导入。"""
    importlib.import_module(name)


@pytest.mark.unit
def test_module_toml_error_codes_and_i18n_parity():
    """核对 module.toml 顶层字段、1_003 错误码号段以及中英双语键完全对称。"""
    metadata = tomllib.loads((MEMBER_MODULE_ROOT / "module.toml").read_text(encoding="utf-8"))
    assert metadata["name"] == "member"
    assert metadata["package"] == "module_member"
    assert metadata["requires"] == ["framework", "system", "infra"]
    assert metadata["routers"] == ["router:routers"]
    assert metadata["resource_roots"] == [
        {"path": "definitions/i18n", "scope": "member", "required": True}
    ]

    def flatten(mapping: dict, prefix: str = "") -> set[str]:
        keys: set[str] = set()
        for key, value in mapping.items():
            full = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                keys.update(flatten(value, full))
            else:
                keys.add(full)
        return keys

    i18n_dir = MEMBER_MODULE_ROOT / "definitions/i18n"
    zh = flatten(json.loads((i18n_dir / "zh-CN.json").read_text(encoding="utf-8")))
    en = flatten(json.loads((i18n_dir / "en-US.json").read_text(encoding="utf-8")))
    assert zh == en

    codes = [value for value in vars(ErrorCodeConstants).values() if isinstance(value, ErrorCode)]
    assert codes
    for item in codes:
        assert 1_003_000_000 <= item.code < 1_004_000_000
        assert item.message_key in zh
    assert ErrorCodeConstants.USER_AVATAR_INVALID.code == 1_003_001_007
    assert ErrorCodeConstants.USER_AVATAR_INVALID.message_key == "member.user.avatar_invalid"


@pytest.mark.unit
def test_application_yaml_defaults_per_ruling():
    """核对默认配置：module_member 入 packages 但不默认 enabled，安全域包含 admin 与 member。"""
    values = yaml.safe_load((BACKEND_ROOT / "application.yaml").read_text(encoding="utf-8"))
    assert "module_member" in values["modules"]["packages"]
    assert values["modules"]["enabled"] == ["framework"]
    security = values["config"]["models"]["security"]
    assert security["domains"] == ["admin", "member"]
    assert security["default_domain"] == "admin"
    member_auth = values["config"]["models"]["member_auth"]
    assert member_auth["default_client_id"] == "member"
    assert member_auth["refresh_cookie_name"] == "dushan_member_refresh"
    assert member_auth["refresh_cookie_secure"] is True


@pytest.mark.unit
def test_module_system_has_zero_member_table_or_route_coupling():
    """module_system 不得出现会员表名、/app-api/member 路径或反向导入 module_member。"""
    forbidden_patterns = (
        r"\bmember_user\b",
        r"\bmember_identity\b",
        r"\bmember_point_account\b",
        r"\bmember_segment\b",
        r"\bmember_profile_index\b",
        r"/app-api/member",
        r"\bmodule_member\b",
    )
    for path in sorted(SYSTEM_MODULE_ROOT.rglob("*.py")):
        content = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert re.search(pattern, content) is None, f"{path} 不得包含 {pattern}"


@pytest.mark.unit
def test_module_member_respects_cross_module_import_boundary():
    """module_member 仅允许依赖其他业务模块的 api、spi 与 definitions，不得越界导入内部包。"""
    allowed = {"api", "spi", "definitions"}
    for path in sorted(MEMBER_MODULE_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                parts = node.module.split(".")
                if parts[0] in {"module_system", "module_infra"}:
                    assert len(parts) >= 2 and parts[1] in allowed, f"{path} 越界导入 {node.module}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if parts[0] in {"module_system", "module_infra"}:
                        assert len(parts) >= 2 and parts[1] in allowed, (
                            f"{path} 越界导入 {alias.name}"
                        )


@pytest.mark.unit
def test_router_exports_four_tier_route_policies_and_defers_mini_app():
    """核对双路由导出、四级鉴权边界声明以及本轮不暴露 weixin-mini-app-login。"""
    prefixes = [router.prefix for router in member_routers]
    assert prefixes == ["/admin-api/member", "/app-api/member"]

    public_contexts = SystemPublicRequestContextProvider()
    access_guard = SecurityAccess(
        public_contexts=public_contexts,
        service=SimpleNamespace(validate_policy=lambda *_: None),
    )
    probe_app = FastAPI()
    registrar = RouteRegistrar(probe_app, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    for router in member_routers:
        registrar.include(RouterRegistration(router=router))
    registrar.seal()
    route_policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe_app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith(
            ("/admin-api/member", "/app-api/member")
        ):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        assert policy is not None, f"{route.path} 缺少 RoutePolicy"
        for method in route.methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            route_policies[(method, route.path)] = policy

    assert ("POST", "/app-api/member/auth/weixin-mini-app-login") not in route_policies

    expected_l1 = {
        ("GET", "/app-api/member/auth/password-policy"),
        ("GET", "/app-api/member/auth/social-callback"),
        ("POST", "/app-api/member/auth/social-callback"),
    }
    expected_l2_auth = {
        ("GET", "/app-api/member/auth/social-providers"),
        ("POST", "/app-api/member/auth/login"),
        ("POST", "/app-api/member/auth/sms-login"),
        ("POST", "/app-api/member/auth/send-sms-code"),
        ("POST", "/app-api/member/auth/validate-sms-code"),
        ("POST", "/app-api/member/auth/social-auth-redirect"),
        ("POST", "/app-api/member/auth/create-weixin-jsapi-signature"),
    }
    expected_l2_social = {("POST", "/app-api/member/auth/social-login")}
    expected_l3 = {
        ("POST", "/app-api/member/auth/refresh-token"),
        ("POST", "/app-api/member/auth/logout"),
    }
    expected_l4 = {("POST", "/app-api/member/auth/send-member-sms-code")}

    auth_policies = {
        key: policy
        for key, policy in route_policies.items()
        if key[1].startswith("/app-api/member/auth/")
    }
    assert set(auth_policies) == (
        expected_l1 | expected_l2_auth | expected_l2_social | expected_l3 | expected_l4
    )

    for key in expected_l1 | expected_l3:
        assert auth_policies[key] == RoutePolicy.public()
    for key in expected_l2_auth:
        assert auth_policies[key] == RoutePolicy.public(
            context=PublicContextConstants.MEMBER_AUTHENTICATION
        )
    for key in expected_l2_social:
        assert auth_policies[key] == RoutePolicy.public(
            context=PublicContextConstants.MEMBER_SOCIAL_LOGIN
        )
    for key in expected_l4:
        assert auth_policies[key] == RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)


@pytest.mark.unit
def test_request_access_exemption_and_workload_providers_merge_cleanly():
    """验证 RequestAccessExemptionProvider 与 WorkloadCapabilityProvider 汇总行为。"""
    assert len(SystemRequestAccessProvider.AUTHENTICATION_REQUESTS) == 17

    request_access = SystemRequestAccessProvider()
    request_access.exemption_providers = [
        SystemRequestAccessExemptionProvider(),
        MemberRequestAccessExemptionProvider(),
    ]
    request_access.load_exemptions()

    for method, path in MemberRequestAccessExemptionProvider.EXEMPT_REQUESTS:
        req = SimpleNamespace(method=method, url=SimpleNamespace(path=path))
        assert not request_access.requires_check(req)
    assert request_access.requires_check(
        SimpleNamespace(
            method="POST", url=SimpleNamespace(path="/app-api/member/auth/send-member-sms-code")
        )
    )
    assert request_access.requires_check(
        SimpleNamespace(method="POST", url=SimpleNamespace(path="/app-api/member/address/create"))
    )

    workloads = SystemWorkloadServiceImpl()
    workloads.capability_providers = [
        SystemWorkloadCapabilityProvider(),
        MemberWorkloadCapabilityProvider(),
    ]
    workloads.load_capability_providers()
    assert workloads.get_capability("member.auth") is not None
    assert workloads.get_capability("member.auth.revoke") is not None
    assert workloads.get_capability("member.point.expire") is not None
    assert workloads.get_capability("member.segment.calculate") is not None
    assert MemberWorkloadCapabilityProvider().protected_resources() == frozenset()
    assert "system.sms.send" in workloads._capabilities_by_source["member.auth"]


@pytest.mark.unit
async def test_workload_authorization_and_domain_settings_enforce_single_contract():
    """验证工作负载授权、数据豁免与令牌域校验均走唯一契约，不回退静态表或省略字段。"""
    workloads = SystemWorkloadServiceImpl()
    workloads.capability_providers = [
        SystemWorkloadCapabilityProvider(),
        MemberWorkloadCapabilityProvider(),
    ]
    workloads.load_capability_providers()

    exemption = SystemDataExemptionProvider()
    exemption.workloads = workloads

    identity = WorkloadIdentity(
        application_id="dushan-ai-native",
        domain="member",
        service_id="svc-member",
        audience="member.auth",
        capabilities=frozenset({"member.auth", "member.auth.revoke"}),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    auth_actions = await exemption.workload_actions(identity, "member.auth")
    assert auth_actions == {
        "member_user": {"insert", "select", "update"},
        "member_identity": {"insert", "select", "update"},
        "member_level": {"select"},
        "member_segment": {"select"},
        "member_sign_in_config": {"select"},
        "system_login_log": {"insert", "select"},
        "system_oauth2_client": {"select"},
        "system_oauth2_access_token": {"insert", "select", "update"},
        "system_oauth2_refresh_token": {"insert", "select", "update"},
        "system_social_client": {"select"},
        "system_social_user": {"insert", "select", "update"},
        "system_social_user_bind": {"insert", "select", "update"},
        "system_sms_code": {"insert", "select", "update"},
        "system_sms_channel": {"select"},
        "system_sms_template": {"select"},
        "system_sms_log": {"insert"},
    }
    assert await exemption.workload_actions(identity, "member.auth.revoke") == {
        "member_user": {"select"},
        "system_login_log": {"insert", "select"},
        "system_oauth2_access_token": {"select", "update"},
        "system_oauth2_refresh_token": {"select", "update"},
    }

    assert await exemption.authorize(identity, "member_user", "insert", "member.auth") is True
    assert await exemption.authorize(identity, "member_user", "delete", "member.auth") is False
    assert await exemption.workload_resources(identity, "member.auth") == {
        "system_login_log": frozenset({"insert", "select"})
    }

    oauth2 = OAuth2TokenServiceImpl()
    oauth2.settings = SecuritySettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["security"],
            "domains": ["admin"],
            "default_domain": "admin",
        }
    )
    with pytest.raises(SecurityException) as err:
        oauth2._domain_for_user_type(UserTypeEnum.MEMBER.code)
    assert err.value.error_code is SecurityErrorCodes.CONFIGURATION


def _build_security_harness(
    monkeypatch,
    *,
    member_provider: MemberAuthSubjectProvider | None,
    admin_users: dict[int, SimpleNamespace],
    tokens_by_digest: dict[tuple[str, str], dict],
    refresh_tokens_by_digest: dict[tuple[str, str], SimpleNamespace] | None = None,
    clients: dict[str, SimpleNamespace] | None = None,
    member_roles_map: dict[int, set[str]] | None = None,
    admin_roles_map: dict[int, set[str]] | None = None,
):
    """组装真实 SecurityService/SecurityAccess/OAuth2Token/Permission 离线验证夹具。"""
    application = SimpleNamespace()
    registrations: dict[type, object] = {}
    if member_provider is not None:
        registrations[MemberAuthSubjectProvider] = member_provider

    application.container = SimpleNamespace(
        get_optional=lambda interface: registrations.get(interface)
    )
    execution = ContextVar("member_auth_test_execution", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution.get)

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

    oauth2 = OAuth2TokenServiceImpl()
    oauth2.settings = settings
    oauth2.clients = SimpleNamespace(
        validate_client=AsyncMock(side_effect=lambda client_id, **_: (clients or {})[client_id])
    )
    oauth2.authentication = SimpleNamespace(
        session_facts=AsyncMock(
            side_effect=lambda digest, app_id, domain: tokens_by_digest.get((domain, digest))
        ),
        user_by_id=AsyncMock(side_effect=admin_users.get),
    )

    token_provider = OAuth2TokenServiceProviderAdapter()
    token_provider.delegate = oauth2

    permission_service = PermissionServiceImpl()
    permission_service.settings = SimpleNamespace(owner_user_id="10100000010001")
    permission_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value="1:1")
    )
    permission_service._roles = AsyncMock(
        side_effect=lambda uid: [
            SimpleNamespace(id=index + 1, code=code)
            for index, code in enumerate(sorted((admin_roles_map or {}).get(uid, {"admin"})))
        ]
    )
    permission_service.access_policy = SimpleNamespace(
        is_owner=lambda uid: str(uid) == "10100000010001",
        is_delegatable_menu=lambda menu: menu.permission == "system:user:query",
    )
    permission_service.menus = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(
                    all=lambda: [
                        SimpleNamespace(
                            id=10,
                            parent_id=0,
                            status=StatusEnum.ENABLE.code,
                            kind="action",
                            permission="system:user:query",
                        )
                    ]
                )
            )
        )
    )

    request_access = SystemRequestAccessProvider()
    request_access.exemption_providers = [
        SystemRequestAccessExemptionProvider(),
        MemberRequestAccessExemptionProvider(),
    ]
    request_access.load_exemptions()

    permission_provider = PermissionServiceProviderAdapter()
    permission_provider.delegate = permission_service
    security = SecurityService(settings, token_provider, permission_provider, None, context)

    async def start() -> SecurityService:
        await security.open(
            request_access=request_access,
        )
        return security

    return SimpleNamespace(
        application=application,
        execution=execution,
        settings=settings,
        context=context,
        oauth2=oauth2,
        permission_service=permission_service,
        request_access=request_access,
        security=security,
        start=start,
        refresh_tokens_by_digest=refresh_tokens_by_digest or {},
    )


def _token_facts(
    *,
    token: str,
    domain: str,
    user_id: int,
    user_type: int,
    client_user_type: int,
    credential_revision: int = 1,
    current_user_credential_revision: int | None = 1,
    account_status: int | None = StatusEnum.ENABLE.code,
    revoked: bool = False,
) -> dict:
    return {
        "id": 9001,
        "token_digest": OpaqueToken.digest(token),
        "family_id": "fam-1",
        "user_id": user_id,
        "user_type": user_type,
        "client_id": "member" if user_type == UserTypeEnum.MEMBER.code else "default",
        "scopes": ["user.read"],
        "credential_revision": credential_revision,
        "revoked": revoked,
        "expires_time": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
        "client_record_id": 100,
        "client_status": StatusEnum.ENABLE.code,
        "client_user_type": client_user_type,
        "current_client_credential_revision": 1,
        "account_status": account_status,
        "current_user_credential_revision": current_user_credential_revision,
        "user_authorization_revision": 1,
        "account_dept_id": 10 if user_type == UserTypeEnum.ADMIN.code else None,
        "global_revision": 1,
    }


@pytest.mark.unit
async def test_cross_domain_token_isolation_readonly_exemption_and_access_log_domain(monkeypatch):
    """验证管理员/会员令牌跨域互拒、会员登录 POST 豁免只读检查、访问日志记录 domain=member。"""
    admin_token = "A" * 40
    member_token = "M" * 40
    readonly_admin_token = "R" * 40

    member_subject = MemberAuthSubjectDTO(
        id=2001,
        status=StatusEnum.ENABLE.code,
        credential_revision=1,
        nickname="会员甲",
        mobile="13312341234",
    )
    member_provider = SimpleNamespace(
        get_subject=AsyncMock(side_effect=lambda uid: member_subject if uid == 2001 else None)
    )
    admin_users = {
        1001: SimpleNamespace(id=1001, status=StatusEnum.ENABLE.code, credential_revision=1),
        1002: SimpleNamespace(id=1002, status=StatusEnum.ENABLE.code, credential_revision=1),
    }
    tokens = {
        ("admin", OpaqueToken.digest(admin_token)): _token_facts(
            token=admin_token,
            domain="admin",
            user_id=1001,
            user_type=UserTypeEnum.ADMIN.code,
            client_user_type=UserTypeEnum.ADMIN.code,
        ),
        ("admin", OpaqueToken.digest(readonly_admin_token)): _token_facts(
            token=readonly_admin_token,
            domain="admin",
            user_id=1002,
            user_type=UserTypeEnum.ADMIN.code,
            client_user_type=UserTypeEnum.ADMIN.code,
        ),
        ("member", OpaqueToken.digest(member_token)): _token_facts(
            token=member_token,
            domain="member",
            user_id=2001,
            user_type=UserTypeEnum.MEMBER.code,
            client_user_type=UserTypeEnum.MEMBER.code,
            current_user_credential_revision=None,
            account_status=None,
        ),
    }
    harness = _build_security_harness(
        monkeypatch,
        member_provider=member_provider,
        admin_users=admin_users,
        tokens_by_digest=tokens,
        admin_roles_map={1001: {"super_admin"}, 1002: {"readonly"}},
    )
    security = await harness.start()

    access_records = []
    access_guard = SecurityAccess(service=security, request_access=harness.request_access)
    app = FastAPI()
    app.state.security = security

    @app.exception_handler(SecurityException)
    async def handle_security(_, error: SecurityException):
        from fastapi.responses import JSONResponse

        status_code = 403 if error.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=status_code, content={"code": error.error_code.code, "msg": error.msg}
        )

    @app.exception_handler(ServiceException)
    async def handle_service(_, error: ServiceException):
        from fastapi.responses import JSONResponse

        status_code = 403 if error.error_code is GlobalErrorCodeConstants.DEMO_DENY else 400
        return JSONResponse(
            status_code=status_code, content={"code": error.error_code.code, "msg": error.msg}
        )

    @app.middleware("http")
    async def bind_execution(request: Request, call_next):
        token = harness.execution.set(SimpleNamespace(application=harness.application, active=True))
        try:
            return await call_next(request)
        finally:
            harness.execution.reset(token)

    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.state.access_log_provider = SimpleNamespace(
        write=AsyncMock(side_effect=access_records.append)
    )
    app.state.access_log_tasks = SimpleNamespace(run_isolated=lambda writer, record: writer(record))
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestContextMiddleware, access_log_enabled=True)

    test_router = APIRouter()

    @test_router.get("/admin-api/system/ping")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def admin_ping():
        return Result.success({"domain": security.context.require().domain})

    @test_router.get("/app-api/member/ping")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def member_ping():
        return Result.success({"domain": security.context.require().domain})

    @test_router.post("/app-api/member/auth/login")
    @RoutePolicy.public()
    async def member_public_login():
        return Result.success(True)

    @test_router.post("/app-api/member/non-exempt-public")
    @RoutePolicy.public()
    async def member_non_exempt_public():
        return Result.success(True)

    registrar = RouteRegistrar(app, access_provider=access_guard)
    registrar.include(RouterRegistration(router=test_router))
    registrar.seal()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            ok_member = await client.get(
                "/app-api/member/ping", headers={"Authorization": f"Bearer {member_token}"}
            )
            assert ok_member.status_code == 200
            assert ok_member.json()["data"] == {"domain": "member"}
            assert access_records[-1].domain == "member"
            assert access_records[-1].account_id == "2001"

            ok_admin = await client.get(
                "/admin-api/system/ping", headers={"Authorization": f"Bearer {admin_token}"}
            )
            assert ok_admin.status_code == 200
            assert ok_admin.json()["data"] == {"domain": "admin"}
            assert access_records[-1].domain == "admin"

            denied_admin_on_member = await client.get(
                "/app-api/member/ping", headers={"Authorization": f"Bearer {admin_token}"}
            )
            assert denied_admin_on_member.status_code == 401

            denied_member_on_admin = await client.get(
                "/admin-api/system/ping", headers={"Authorization": f"Bearer {member_token}"}
            )
            assert denied_member_on_admin.status_code == 401

            exempt_with_readonly_admin = await client.post(
                "/app-api/member/auth/login",
                headers={"Authorization": f"Bearer {readonly_admin_token}"},
            )
            assert exempt_with_readonly_admin.status_code == 200

            exempt_with_member_token = await client.post(
                "/app-api/member/auth/login",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert exempt_with_member_token.status_code == 200

            non_exempt_with_readonly_admin = await client.post(
                "/app-api/member/non-exempt-public",
                headers={"Authorization": f"Bearer {readonly_admin_token}"},
            )
            assert non_exempt_with_readonly_admin.status_code == 403
    finally:
        await security.close()


@pytest.mark.unit
@pytest.mark.parametrize("mode", ["module_disabled", "member_missing"])
async def test_member_domain_fails_closed_never_falls_back_to_admin(monkeypatch, mode: str):
    """裁定 3：会员模块未启用或会员主体查不到时，会员域必须失败即拒，绝不回退管理员域。"""
    member_token = "F" * 40
    same_id = 1001  # 刻意与管理员同 ID，确认绝不会回退查 system_users
    admin_users = {
        same_id: SimpleNamespace(id=same_id, status=StatusEnum.ENABLE.code, credential_revision=1)
    }
    member_provider = (
        None
        if mode == "module_disabled"
        else SimpleNamespace(get_subject=AsyncMock(return_value=None))
    )
    tokens = {
        ("member", OpaqueToken.digest(member_token)): _token_facts(
            token=member_token,
            domain="member",
            user_id=same_id,
            user_type=UserTypeEnum.MEMBER.code,
            client_user_type=UserTypeEnum.MEMBER.code,
            current_user_credential_revision=None,
            account_status=None,
        )
    }
    harness = _build_security_harness(
        monkeypatch,
        member_provider=member_provider,
        admin_users=admin_users,
        tokens_by_digest=tokens,
    )
    security = await harness.start()
    exec_token = harness.execution.set(
        SimpleNamespace(application=harness.application, active=True)
    )
    try:
        resolved = await harness.oauth2.resolve_session(
            OpaqueToken.digest(member_token),
            application_id=harness.settings.application_id,
            domain="member",
        )
        assert resolved is None

        with pytest.raises(SecurityException) as auth_err:
            async with security.authorized(
                member_token,
                RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT),
            ):
                pass
        assert auth_err.value.error_code is SecurityErrorCodes.INVALID

        member_session = LoginSession(
            application_id=harness.settings.application_id,
            domain="member",
            token_digest=OpaqueToken.digest(member_token),
            session_id="1",
            family_id="fam-1",
            account_id=str(same_id),
            realm=SecurityRealm.ACCOUNT,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            revoked=False,
            account_enabled=True,
            credential_revision=1,
            current_credential_revision=1,
            authorization_revision="member:1",
            scopes=frozenset(),
            dept_id=None,
        )
        expected_code = (
            SecurityErrorCodes.INVALID
            if mode == "module_disabled"
            else SecurityErrorCodes.CREDENTIALS
        )

        with pytest.raises(SecurityException) as perm_err:
            await harness.permission_service.authorization_revision(member_session)
        assert perm_err.value.error_code is expected_code
        harness.oauth2.authentication.user_by_id.assert_not_awaited()
    finally:
        harness.execution.reset(exec_token)
        await security.close()


@pytest.mark.unit
async def test_member_subject_id_mismatch_rejected_by_oauth2_token_service(
    monkeypatch,
):
    """当会员主体提供者返回错编号会员时，OAuth2TokenServiceImpl 三个入口均立即拒绝。"""
    member_token = "W" * 40
    requested_user_id = 2001
    wrong_member = MemberAuthSubjectDTO(
        id=2999,
        status=StatusEnum.ENABLE.code,
        credential_revision=1,
        nickname="错编号会员",
        mobile="13800999999",
    )
    wrong_provider = SimpleNamespace(get_subject=AsyncMock(return_value=wrong_member))
    tokens = {
        ("member", OpaqueToken.digest(member_token)): _token_facts(
            token=member_token,
            domain="member",
            user_id=requested_user_id,
            user_type=UserTypeEnum.MEMBER.code,
            client_user_type=UserTypeEnum.MEMBER.code,
            current_user_credential_revision=None,
            account_status=None,
        )
    }
    harness = _build_security_harness(
        monkeypatch,
        member_provider=wrong_provider,
        admin_users={},
        tokens_by_digest=tokens,
    )
    security = await harness.start()
    exec_token = harness.execution.set(
        SimpleNamespace(application=harness.application, active=True)
    )
    try:
        # OAuth2TokenServiceImpl 三个入口均核对 member.id，错编号立即拒绝
        assert (
            await harness.oauth2.resolve_session(
                OpaqueToken.digest(member_token),
                application_id=harness.settings.application_id,
                domain="member",
            )
            is None
        )
        member_client = SimpleNamespace(
            id=100,
            client_id="member",
            user_type=UserTypeEnum.MEMBER.code,
            credential_revision=1,
        )
        with pytest.raises(SecurityException) as subject_err:
            await harness.oauth2._subject(
                requested_user_id, UserTypeEnum.MEMBER.code, member_client
            )
        assert subject_err.value.error_code is SecurityErrorCodes.INVALID

        with pytest.raises(SecurityException) as info_err:
            await harness.oauth2.build_user_info(requested_user_id, UserTypeEnum.MEMBER.code)
        assert info_err.value.error_code is SecurityErrorCodes.INVALID
    finally:
        harness.execution.reset(exec_token)
        await security.close()


@pytest.mark.unit
async def test_member_token_gets_zero_admin_permissions_even_if_id_matches_owner(monkeypatch):
    """会员令牌即使与系统作者同编号，也只能拿到空权限空角色快照与 DataScope.SELF。"""
    owner_id = 10100000010001
    member_subject = MemberAuthSubjectDTO(
        id=owner_id,
        status=StatusEnum.ENABLE.code,
        credential_revision=3,
        nickname="同号会员",
    )
    harness = _build_security_harness(
        monkeypatch,
        member_provider=SimpleNamespace(get_subject=AsyncMock(return_value=member_subject)),
        admin_users={},
        tokens_by_digest={},
    )
    session = LoginSession(
        application_id=harness.settings.application_id,
        domain="member",
        token_digest="d" * 64,
        session_id="1",
        family_id="fam-1",
        account_id=str(owner_id),
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        revoked=False,
        account_enabled=True,
        credential_revision=3,
        current_credential_revision=3,
        authorization_revision="member:3",
        scopes=frozenset(),
        dept_id=None,
    )
    revision = await harness.permission_service.authorization_revision(session)
    assert revision == "member:3"

    snapshot = await harness.permission_service.permission_snapshot(session, binding="bind-1")
    assert snapshot.permissions == frozenset()
    assert snapshot.roles == frozenset()
    assert snapshot.revision == "member:3"

    rules = await harness.permission_service.data_rules(session)
    assert rules == (DataScopeRule(scope=DataScope.SELF),)


@pytest.mark.unit
async def test_password_change_or_disable_invalidates_access_and_refresh_tokens(monkeypatch):
    """改密（credential_revision 递增）或禁用会员后，旧访问令牌与刷新令牌立即失效。"""
    member_token = "C" * 40
    refresh_secret = "R" * 48
    current_member = MemberAuthSubjectDTO(
        id=3001, status=StatusEnum.ENABLE.code, credential_revision=1, nickname="会员乙"
    )
    member_provider = SimpleNamespace(get_subject=AsyncMock(side_effect=lambda uid: current_member))
    tokens = {
        ("member", OpaqueToken.digest(member_token)): _token_facts(
            token=member_token,
            domain="member",
            user_id=3001,
            user_type=UserTypeEnum.MEMBER.code,
            client_user_type=UserTypeEnum.MEMBER.code,
            credential_revision=1,
            current_user_credential_revision=None,
            account_status=None,
        )
    }
    member_client = SimpleNamespace(
        id=200,
        client_id="member",
        user_type=UserTypeEnum.MEMBER.code,
        status=StatusEnum.ENABLE.code,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        scopes=["user.read"],
    )
    harness = _build_security_harness(
        monkeypatch,
        member_provider=member_provider,
        admin_users={},
        tokens_by_digest=tokens,
        clients={"member": member_client},
    )
    security = await harness.start()
    exec_token = harness.execution.set(
        SimpleNamespace(application=harness.application, active=True)
    )
    try:
        policy = RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
        async with security.authorized(member_token, policy) as active_session:
            assert active_session.account_id == "3001"

        # 改密：递增 credential_revision
        current_member = current_member.model_copy(update={"credential_revision": 2})
        with pytest.raises(SecurityException) as cred_err:
            async with security.authorized(member_token, policy):
                pass
        assert cred_err.value.error_code is SecurityErrorCodes.CREDENTIALS

        # 同时验证旧刷新令牌因 credential_revision 失配被拒且整族撤销
        refresh_row = SimpleNamespace(
            id=501,
            token_digest=OpaqueToken.digest(refresh_secret),
            user_id=3001,
            user_type=UserTypeEnum.MEMBER.code,
            client_id="member",
            family_id="fam-3001",
            credential_revision=1,
            revoked=False,
            consumed_time=None,
            expires_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
            scopes=["user.read"],
        )

        @asynccontextmanager
        async def fake_tx(propagation=None):
            yield SimpleNamespace(
                execute=AsyncMock(
                    return_value=SimpleNamespace(scalar_one_or_none=lambda: refresh_row)
                )
            )

        harness.oauth2.database = SimpleNamespace(transaction=fake_tx)
        harness.oauth2._revoke_family = AsyncMock()
        with pytest.raises(SecurityException) as refresh_cred_err:
            await harness.oauth2._refresh_authenticated(refresh_secret, "member", "member")
        assert refresh_cred_err.value.error_code is SecurityErrorCodes.CREDENTIALS
        harness.oauth2._revoke_family.assert_awaited_once_with("fam-3001")

        # 禁用会员：旧访问令牌立即 401 DISABLED，旧刷新令牌亦拒
        current_member = current_member.model_copy(
            update={"credential_revision": 1, "status": StatusEnum.DISABLE.code}
        )
        with pytest.raises(SecurityException) as disabled_err:
            async with security.authorized(member_token, policy):
                pass
        assert disabled_err.value.error_code is SecurityErrorCodes.DISABLED

        with pytest.raises(SecurityException) as refresh_disabled_err:
            await harness.oauth2._refresh_authenticated(refresh_secret, "member", "member")
        assert refresh_disabled_err.value.error_code is SecurityErrorCodes.DISABLED
    finally:
        harness.execution.reset(exec_token)
        await security.close()


@pytest.mark.unit
async def test_cross_domain_refresh_token_rejected_both_directions():
    """会员刷新令牌不能拿到管理员刷新接口用，管理员刷新令牌也不能拿到会员刷新接口用。"""
    member_refresh = "M" * 48
    admin_refresh = "A" * 48
    stored_refreshes = {
        ("member", OpaqueToken.digest(member_refresh)),
        ("admin", OpaqueToken.digest(admin_refresh)),
    }

    oauth2 = OAuth2TokenServiceImpl()
    oauth2.settings = SecuritySettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["security"],
            "domains": ["admin", "member"],
            "default_domain": "admin",
        }
    )
    oauth2.token_exists = AsyncMock(
        side_effect=lambda token, *, refresh, domain: (
            refresh and (domain, OpaqueToken.digest(token)) in stored_refreshes
        )
    )

    with pytest.raises(SecurityException) as admin_using_member:
        await oauth2.refresh_access_token(member_refresh, "default", domain="admin")
    assert admin_using_member.value.error_code is SecurityErrorCodes.INVALID
    oauth2.token_exists.assert_awaited_once_with(member_refresh, refresh=True, domain="admin")

    with pytest.raises(SecurityException) as member_using_admin:
        await oauth2.refresh_access_token(admin_refresh, "member", domain="member")
    assert member_using_admin.value.error_code is SecurityErrorCodes.INVALID
    oauth2.token_exists.assert_awaited_with(admin_refresh, refresh=True, domain="member")


@pytest.mark.unit
async def test_refresh_cookie_only_and_origin_enforcement_http():
    """会员刷新端点只接受 HttpOnly Cookie 与允许 Origin，绝不接受请求体 refreshToken 或后台 Cookie。"""
    auth_service = SimpleNamespace(
        refresh_token=AsyncMock(
            return_value=AppAuthLoginRespVO(
                user_id=2001,
                access_token="new-member-access",
                refresh_token="new-member-refresh",
                expires_time=int(
                    (datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp() * 1000
                ),
                refresh_expires_time=int(
                    (datetime.now(timezone.utc) + timedelta(days=7)).timestamp() * 1000
                ),
            )
        ),
        logout=AsyncMock(),
        logout_by_refresh_token=AsyncMock(),
        logout_session=AsyncMock(),
    )
    auth_security = AuthSecurityApiImpl()
    auth_security.system_settings = SystemSettings.model_construct(
        allowed_origins=["https://member.example.com"]
    )
    member_settings = MemberAuthSettings(
        default_client_id="member",
        refresh_cookie_name="dushan_member_refresh",
        refresh_cookie_secure=True,
    )

    app = FastAPI()
    registrations = {
        MemberAuthService: auth_service,
        AuthSecurityApi: auth_security,
        MemberAuthSettings: member_settings,
    }
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.state.application_context = SimpleNamespace(
        container=SimpleNamespace(get=lambda iface: registrations[iface])
    )
    app.state.protection = SimpleNamespace(
        rate_limiter=SimpleNamespace(
            acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
        )
    )
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    app.include_router(app_member_auth_controller, prefix="/app-api/member")

    @app.exception_handler(SecurityException)
    async def handle_security(_, error: SecurityException):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=401, content={"code": error.error_code.code})

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        # 缺少 Origin -> 401
        no_origin = await client.post(
            "/app-api/member/auth/refresh-token",
            headers={"Cookie": "dushan_member_refresh=secret-refresh"},
        )
        assert no_origin.status_code == 401

        # 非白名单 Origin -> 401
        bad_origin = await client.post(
            "/app-api/member/auth/refresh-token",
            headers={
                "Origin": "https://evil.example.com",
                "Cookie": "dushan_member_refresh=secret-refresh",
            },
        )
        assert bad_origin.status_code == 401

        # 仅传请求体 refreshToken 或仅带管理端 system_refresh Cookie -> 401
        body_only = await client.post(
            "/app-api/member/auth/refresh-token",
            headers={
                "Origin": "https://member.example.com",
                "Cookie": "system_refresh=admin-cookie",
            },
            json={"refreshToken": "body-not-allowed"},
        )
        assert body_only.status_code == 401
        auth_service.refresh_token.assert_not_awaited()

        # 正确 Origin + 会员刷新 Cookie -> 200 且响应体绝不含 refreshToken
        ok = await client.post(
            "/app-api/member/auth/refresh-token",
            headers={
                "Origin": "https://member.example.com",
                "Cookie": "dushan_member_refresh=secret-refresh",
            },
        )
        assert ok.status_code == 200
        body = ok.json()["data"]
        assert set(body) == {"userId", "accessToken", "expiresTime", "openid", "deletionCancelled"}
        assert body["deletionCancelled"] is False
        assert body["accessToken"] == "new-member-access"
        assert "refreshToken" not in body
        assert "refreshExpiresTime" not in body
        set_cookie = ok.headers["set-cookie"]
        assert "dushan_member_refresh=new-member-refresh" in set_cookie
        assert "Path=/app-api/member/auth" in set_cookie
        assert "HttpOnly" in set_cookie

        # 登出：使用会员刷新 Cookie 校验 Origin 后撤销并清 Cookie
        out = await client.post(
            "/app-api/member/auth/logout",
            headers={
                "Origin": "https://member.example.com",
                "Cookie": "dushan_member_refresh=secret-refresh",
            },
        )
        assert out.status_code == 200
        auth_service.logout_session.assert_awaited_once_with(
            None, "secret-refresh", LoginLogTypeEnum.LOGOUT_SELF.code
        )
        assert "Path=/app-api/member/auth" in out.headers["set-cookie"]


@pytest.mark.unit
async def test_member_auth_service_login_sms_social_and_logout_flows(monkeypatch):
    """验证密码登录（防计时枚举/锁号/验证码）、短信自动建号、社交单次 state 绑定、拆分发码与撤销工作负载。"""
    encoder = PasswordEncoder(
        SecuritySettings.model_validate(ConfigFactory.values()["config"]["models"]["security"])
    )
    good_hash = await encoder.hash("MemberPass123!")

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-1",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "20"}),
            )
        ),
    )

    users_by_mobile: dict[str, MemberUserDO] = {}
    users_by_id: dict[int, MemberUserDO] = {}
    inserted_identities: list[MemberIdentityDO] = []
    next_id = {"value": 5000}

    async def insert_user(user: MemberUserDO) -> MemberUserDO:
        next_id["value"] += 1
        user.id = next_id["value"]
        users_by_id[user.id] = user
        if user.mobile:
            users_by_mobile[user.mobile] = user
        return user

    async def insert_identity(identity: MemberIdentityDO) -> MemberIdentityDO:
        inserted_identities.append(identity)
        return identity

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    token_resp = OAuth2AccessTokenRespDTO(
        access_token="M" * 48,
        refresh_token="R" * 48,
        user_id=5001,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="member",
        scopes=["user.read"],
        expires_time=now + timedelta(minutes=30),
        refresh_expires_time=now + timedelta(days=7),
    )

    workload_entered: list[str] = []

    @asynccontextmanager
    async def fake_scope(capability: str):
        workload_entered.append(capability)
        yield

    service = MemberAuthServiceImpl()
    service.passwords = encoder
    await service.initialize_dummy_password()
    service.settings = MemberAuthSettings(
        default_client_id="member",
        refresh_cookie_name="dushan_member_refresh",
        refresh_cookie_secure=True,
    )
    service.member_user_mapper = SimpleNamespace(
        select_by_mobile=AsyncMock(side_effect=lambda m: users_by_mobile.get(m)),
        select_by_id_for_update=AsyncMock(side_effect=lambda uid: users_by_id.get(uid)),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(side_effect=lambda uid: users_by_id.get(uid)),
        insert=AsyncMock(side_effect=insert_user),
        update_login_info=AsyncMock(),
    )
    service.member_identity_mapper = SimpleNamespace(insert=AsyncMock(side_effect=insert_identity))
    service.member_social_user_service = SimpleNamespace(
        bind_social_user=AsyncMock(return_value="wx-openid-bound")
    )
    service.member_segment_service = SimpleNamespace(
        invalidate_all_enabled_segments=AsyncMock(return_value=0),
        invalidate_segments_by_fields=AsyncMock(return_value=0),
    )
    service.oauth2_token_api = SimpleNamespace(
        issue_login_token=AsyncMock(return_value=token_resp),
        remove_access_token=AsyncMock(
            return_value=OAuth2AccessTokenCheckRespDTO(
                user_id=5001,
                user_type=UserTypeEnum.MEMBER.code,
                family_id="fam-5001",
                user_info=None,
                scopes=[],
                expires_time=now + timedelta(minutes=30),
            )
        ),
        remove_refresh_token=AsyncMock(),
        refresh_access_token=AsyncMock(return_value=token_resp),
    )
    service.sms_code_api = SimpleNamespace(
        send_sms_code=AsyncMock(return_value=6),
        use_sms_code=AsyncMock(),
        validate_sms_code=AsyncMock(),
    )
    service.social_client_api = SimpleNamespace(
        get_authorize_url=AsyncMock(
            return_value=AuthorizationRequest(
                url="https://idp.example/auth", state="s" * 64, expires_in=300
            )
        ),
        relay_callback=AsyncMock(return_value="https://app.example/cb?state=abc&code=123"),
        get_login_providers=AsyncMock(return_value=[]),
        create_wx_mp_jsapi_signature=AsyncMock(),
    )
    service.social_user_api = SimpleNamespace(
        get_social_user_by_code=AsyncMock(
            return_value=SocialUserRespDTO(
                openid="wx-openid-1",
                nickname="微信会员",
                avatar="https://img.example/a.png",
                user_id=None,
            )
        ),
        bind_authenticated_social_user=AsyncMock(return_value="wx-openid-1"),
        bind_social_user=AsyncMock(return_value="wx-openid-bound"),
    )
    service.login_log_api = SimpleNamespace(create_login_log=AsyncMock())
    service.auth_security_api = SimpleNamespace(
        verify_captcha=AsyncMock(return_value=True),
        check_login_lock=AsyncMock(return_value=0),
        record_login_failure=AsyncMock(return_value=0),
        record_login_success=AsyncMock(return_value=0),
    )
    service.workloads = SimpleNamespace(scope=fake_scope)

    # 避免离线单测依赖真实数据库事务装饰器，直接执行原方法体
    monkeypatch.setattr(
        service,
        "_get_or_create_member_by_mobile",
        MemberAuthServiceImpl._get_or_create_member_by_mobile.__wrapped__.__get__(
            service, MemberAuthServiceImpl
        ),
    )
    monkeypatch.setattr(
        service,
        "_create_member_for_social_login",
        MemberAuthServiceImpl._create_member_for_social_login.__wrapped__.__get__(
            service, MemberAuthServiceImpl
        ),
    )
    monkeypatch.setattr(
        service,
        "_record_login_success_info",
        MemberAuthServiceImpl._record_login_success_info.__wrapped__.__get__(
            service, MemberAuthServiceImpl
        ),
    )

    monkeypatch.setattr(
        service,
        "_create_token_after_login_success",
        MemberAuthServiceImpl._create_token_after_login_success.__wrapped__.__get__(
            service, MemberAuthServiceImpl
        ),
    )

    # 1. 不存在手机号密码登录：执行 dummy bcrypt 防计时枚举，且绝不自动建号
    verify_spy = AsyncMock(wraps=encoder.verify)
    monkeypatch.setattr(encoder, "verify", verify_spy)
    with pytest.raises(ServiceException) as bad_cred:
        await service.login(AppAuthLoginReqVO(mobile="13312341234", password="WrongPassword1!"))
    assert bad_cred.value.error_code is ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
    verify_spy.assert_awaited_once()
    assert not users_by_mobile

    # 2. 忘记密码匿名发码对未注册手机号不投递（防枚举）
    await service.send_sms_code(
        AppAuthSmsSendReqVO(mobile="13312341234", scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code)
    )
    assert service.sms_code_api.send_sms_code.await_args.kwargs["deliver"] is False

    # 公开入口禁止发送已登录专用场景；已登录入口禁止发送匿名场景
    with pytest.raises(ValidationError):
        AppAuthSmsSendReqVO(mobile="13312341234", scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code)
    with pytest.raises(ValidationError):
        AppAuthMemberSmsSendReqVO(mobile="13312341234", scene=SmsSceneEnum.MEMBER_LOGIN.code)

    # 3. 短信登录自动建号：仅写 member_user 与 member_identity
    sms_resp = await service.sms_login(AppAuthSmsLoginReqVO(mobile="13312341234", code="8888"))
    assert sms_resp.access_token == token_resp.access_token
    assert "13312341234" in users_by_mobile
    created_user = users_by_mobile["13312341234"]
    assert created_user.register_terminal == 20
    assert inserted_identities[-1].identity_type == MemberIdentityTypeEnum.MOBILE.code
    assert inserted_identities[-1].identifier == "13312341234"

    # 注销短信只能发到当前会员的手机，不能由请求改投到其他号码。
    await service.send_member_sms_code(
        created_user.id,
        AppAuthMemberSmsSendReqVO(
            mobile="13900139002", scene=SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code
        ),
    )
    sent = service.sms_code_api.send_sms_code.await_args.args[0]
    assert (sent.mobile, sent.user_id, sent.credential_revision) == (
        created_user.mobile,
        created_user.id,
        created_user.credential_revision,
    )

    assert sms_resp.deletion_cancelled is False
    created_user.deletion_requested_at = now.replace(tzinfo=None) - timedelta(days=1)
    sms_cancel = await service.sms_login(AppAuthSmsLoginReqVO(mobile="13312341234", code="8888"))
    assert sms_cancel.deletion_cancelled is True
    cleared = service.member_user_mapper.update_by_id.await_args.args[0]
    assert cleared.id == created_user.id and vars(cleared)["deletion_requested_at"] is None
    service.member_user_mapper.update_by_id.reset_mock()

    # 4. 设置密码后手机号 + 密码登录成功
    created_user.password = good_hash
    pwd_resp = await service.login(
        AppAuthLoginReqVO(mobile="13312341234", password="MemberPass123!")
    )
    assert pwd_resp.access_token == token_resp.access_token
    assert pwd_resp.deletion_cancelled is True
    service.member_user_mapper.update_by_id.assert_awaited_once()
    cleared = service.member_user_mapper.update_by_id.await_args.args[0]
    assert cleared.id == created_user.id and vars(cleared)["deletion_requested_at"] is None
    created_user.deletion_requested_at = now.replace(tzinfo=None) - timedelta(days=7)
    with pytest.raises(ServiceException) as expired:
        await service.login(AppAuthLoginReqVO(mobile="13312341234", password="MemberPass123!"))
    assert expired.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED
    service.member_user_mapper.update_by_id.assert_awaited_once()
    created_user.deletion_requested_at = None
    assert (
        service.login_log_api.create_login_log.await_args.args[0].user_type
        == UserTypeEnum.MEMBER.code
    )
    assert (
        service.login_log_api.create_login_log.await_args.args[0].result
        == LoggerLoginResultEnum.SUCCESS.code
    )

    # 5. 社交登录自动建号：只消费一次 state，经 bind_authenticated_social_user 绑定，不二次调用 bind_social_user
    social_resp = await service.social_login(
        AppAuthSocialLoginReqVO(
            type=SocialTypeEnum.WECHAT_MP.code, code="wx-code", state="wx-state"
        )
    )
    assert social_resp.openid == "wx-openid-1"
    service.social_user_api.bind_authenticated_social_user.assert_awaited_once()
    service.social_user_api.bind_social_user.assert_not_awaited()
    assert inserted_identities[-1].identity_type == MemberIdentityTypeEnum.WECHAT.code
    assert inserted_identities[-1].identifier == f"{SocialTypeEnum.WECHAT_MP.code}:wx-openid-1"

    # 6. 授权跳转透传会员回调路径
    await service.get_social_authorize_url(
        SocialTypeEnum.WECHAT_MP.code, "https://app.example/cb", binding="b" * 48
    )
    assert (
        service.social_client_api.get_authorize_url.await_args.kwargs["callback_path"]
        == "/app-api/member/auth/social-callback"
    )

    # 7. 非法令牌在进入工作负载前处理，只有实际撤销才写登出日志。
    log_type = LoginLogTypeEnum.LOGOUT_SELF.code
    logout_log = service.login_log_api.create_login_log
    logout_log.reset_mock()
    with pytest.raises(SecurityException) as invalid:
        await service.logout("short", log_type)
    assert invalid.value.error_code is SecurityErrorCodes.INVALID
    await service.logout_by_refresh_token("short", log_type)
    assert workload_entered == []
    service.oauth2_token_api.remove_access_token.assert_not_awaited()
    service.oauth2_token_api.remove_refresh_token.assert_not_awaited()
    logout_log.assert_not_awaited()

    await service.logout(token_resp.access_token, log_type)
    service.oauth2_token_api.remove_access_token.assert_awaited_once_with(
        token_resp.access_token, domain="member"
    )
    logout_log.assert_awaited_once()
    assert logout_log.await_args.args[0].user_id == 5001
    assert logout_log.await_args.args[0].user_type == UserTypeEnum.MEMBER.code

    service.oauth2_token_api.remove_refresh_token.return_value = None
    await service.logout_by_refresh_token(token_resp.refresh_token, log_type)
    service.oauth2_token_api.remove_refresh_token.assert_awaited_once_with(
        token_resp.refresh_token, domain="member"
    )
    service.oauth2_token_api.remove_access_token.return_value = None
    await service.logout("X" * 48, log_type)
    assert workload_entered == ["member.auth.revoke"] * 3
    logout_log.assert_awaited_once()


@pytest.mark.unit
async def test_public_context_social_cookie_isolation_and_sms_user_type():
    """验证会员社交上下文使用独立 Cookie ，且短信验证码按场景正确写入 MEMBER 用户类型。"""
    provider = SystemPublicRequestContextProvider()
    provider.settings = SystemSettings.model_construct(allowed_origins=[])
    entered = []

    @asynccontextmanager
    async def fake_scope(capability: str):
        entered.append(capability)
        yield

    provider.workloads = SimpleNamespace(scope=fake_scope)

    binding = "b" * 48
    member_request = SimpleNamespace(
        headers=SimpleNamespace(get=lambda *_: None, getlist=lambda *_: []),
        cookies={"member_social_binding": binding},
        scope={"state": {}},
        state=SimpleNamespace(),
    )
    async with provider.enter(member_request, PublicContextConstants.MEMBER_SOCIAL_LOGIN):
        pass
    assert entered == ["member.auth"]
    assert provider.parameters(PublicContextConstants.MEMBER_AUTHENTICATION) == ()
    assert (
        provider.parameters(PublicContextConstants.MEMBER_SOCIAL_LOGIN)[0]["name"]
        == "member_social_binding"
    )

    # 带管理端 system_social_binding Cookie 调会员社交登录上下文必须被拒
    cross_request = SimpleNamespace(
        headers=SimpleNamespace(get=lambda *_: None, getlist=lambda *_: []),
        cookies={"system_social_binding": binding},
        scope={"state": {}},
        state=SimpleNamespace(),
    )
    with pytest.raises(SecurityException) as cross_err:
        async with provider.enter(cross_request, PublicContextConstants.MEMBER_SOCIAL_LOGIN):
            pass
    assert cross_err.value.error_code is SecurityErrorCodes.INVALID
    assert entered == ["member.auth"]

    assert SmsSceneEnum.MEMBER_LOGIN.code in SmsCodeServiceImpl.MEMBER_SCENES
    assert SmsSceneEnum.MEMBER_UPDATE_MOBILE.code in SmsCodeServiceImpl.MEMBER_SCENES
    assert SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code in SmsCodeServiceImpl.MEMBER_SCENES
    assert SmsSceneEnum.MEMBER_RESET_PASSWORD.code in SmsCodeServiceImpl.MEMBER_SCENES
    assert SmsSceneEnum.ADMIN_MEMBER_LOGIN.code not in SmsCodeServiceImpl.MEMBER_SCENES


@pytest.mark.unit
async def test_member_user_and_identity_sqlite_schema_and_auth_subject_adapter(tmp_path):
    """在真实 SQLite 上建表验证可空唯一约束与 MemberAuthSubjectProviderAdapter 主库投影。"""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'member_auth_subject.sqlite').as_posix()}"
    source = DataSourceSettings(
        name="primary",
        url=db_url,
        role="primary",
        weight=100,
        pool=None,
        tls=None,
    )
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=False,
        slow_query_enabled=False,
        sources=[source],
    )
    db_settings = DatabaseSettings.model_validate(values)

    schema_engine = create_async_engine(db_url)
    try:
        async with asyncio.timeout(10):
            async with schema_engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: MemberUserDO.metadata.create_all(
                        sync_conn, tables=[MemberUserDO.__table__, MemberIdentityDO.__table__]
                    )
                )
                # 未绑定标识可以共存，三个非空标识分别约束有效会员。
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                add_member = insert(MemberUserDO).values(create_time=now, update_time=now)
                await conn.execute(add_member, [{"id": 101}, {"id": 102}])
                identifiers = {
                    "mobile": "13312341234",
                    "email": "member@example.test",
                    "username": "member103",
                }
                await conn.execute(add_member.values(id=104, deleted=True, **identifiers))
                await conn.execute(add_member.values(id=103, credential_revision=2, **identifiers))
                for index, (field, value) in enumerate(identifiers.items(), start=105):
                    with pytest.raises(IntegrityError, match=f"member_user\\.{field}"):
                        await conn.execute(add_member.values(id=index, **{field: value}))
    finally:
        async with asyncio.timeout(10):
            await schema_engine.dispose()

    # 用真实 SessionProvider 与 AuthenticationReader 验证 MemberAuthSubjectProviderAdapter
    database = SessionProvider(db_settings)
    async with asyncio.timeout(10):
        async with database.lifespan():
            entry = database._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds
            adapter = MemberAuthSubjectProviderAdapter()
            adapter.database = database
            subject = await adapter.get_subject(103)
            assert subject is not None
            assert subject.id == 103
            assert subject.credential_revision == 2
            assert subject.mobile == "13312341234"
            # 软删和不存在的主体均不返回。
            assert await adapter.get_subject(104) is None
            assert await adapter.get_subject(999) is None
            assert entry.leases == 0


@pytest.mark.unit
async def test_member_contact_provider_bridge(monkeypatch):
    """验证 MemberServiceImpl 在未启用会员模块时保持 SERVICE_UNAVAILABLE，启用后委派 SPI。"""
    service = MemberServiceImpl()
    application = SimpleNamespace(container=SimpleNamespace(get_optional=lambda _: None))
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)

    with pytest.raises(ServiceException) as unavail:
        await service.get_member_user_mobile(101)
    assert unavail.value.error_code is GlobalErrorCodeConstants.SERVICE_UNAVAILABLE

    adapter = MemberContactProviderAdapter()
    adapter.member_user_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=MemberUserDO(id=101, mobile="13312341234", email="member@example.com")
        )
    )
    application.container = SimpleNamespace(
        get_optional=lambda iface: adapter if iface is MemberContactProvider else None
    )
    assert await service.get_member_user_mobile(101) == "13312341234"
    assert await service.get_member_user_email(101) == "member@example.com"


@pytest.mark.unit
def test_member_auth_cookies_uses_constants_without_class_attributes():
    """验证 MemberAuthCookies 类体不再定义常量，统一引用 definitions/constants 常量类。"""
    cookies_file = MEMBER_MODULE_ROOT / "controller" / "app" / "auth" / "member_auth_cookies.py"
    tree = ast.parse(cookies_file.read_text(encoding="utf-8"), filename=str(cookies_file))
    class_nodes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    assert [node.name for node in class_nodes] == ["MemberAuthCookies"]
    assign_nodes = [
        stmt for stmt in class_nodes[0].body if isinstance(stmt, (ast.Assign, ast.AnnAssign))
    ]
    assert assign_nodes == [], f"MemberAuthCookies 类体不得保留类常量：{assign_nodes}"

    from module_member.definitions.constants.member_auth_cookie_constants import (
        MemberAuthCookieConstants,
    )

    assert MemberAuthCookieConstants.REFRESH_COOKIE_PATH == "/app-api/member/auth"
    assert MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_NAME == "member_social_binding"
    assert MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_PATH == "/app-api/member"

    settings = MemberAuthSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["member_auth"],
            "refresh_cookie_secure": False,
        }
    )
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    resp = Response()
    MemberAuthCookies.set_refresh(
        resp,
        AppAuthLoginRespVO(
            user_id=101,
            access_token="access-1",
            refresh_token="refresh-1",
            expires_time=now_ms + 3600_000,
            refresh_expires_time=now_ms + 7200_000,
        ),
        settings,
    )
    MemberAuthCookies.set_social_binding(resp, "bind-1", 300, settings)
    set_cookies = resp.headers.getlist("set-cookie")
    assert any(
        f"{settings.refresh_cookie_name}=refresh-1" in header
        and f"Path={MemberAuthCookieConstants.REFRESH_COOKIE_PATH}" in header
        for header in set_cookies
    )
    assert any(
        f"{MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_NAME}=bind-1" in header
        and f"Path={MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_PATH}" in header
        for header in set_cookies
    )

    clear_resp = Response()
    MemberAuthCookies.clear_refresh(clear_resp, settings)
    clear_cookies = clear_resp.headers.getlist("set-cookie")
    assert any(
        f"{settings.refresh_cookie_name}=" in header
        and f"Path={MemberAuthCookieConstants.REFRESH_COOKIE_PATH}" in header
        for header in clear_cookies
    )


@pytest.mark.unit
def test_module_member_uses_starter_public_imports_and_no_private_cache_handler():
    """验证 module_member 全部通过 framework.starter_*.public 导入，且不访问 _cache_handler。"""
    deep_imports: list[str] = []
    private_cache_access: list[str] = []
    for path in sorted(MEMBER_MODULE_ROOT.rglob("*.py")):
        rel = path.relative_to(BACKEND_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                parts = node.module.split(".")
                if (
                    len(parts) >= 3
                    and parts[0] == "framework"
                    and parts[1].startswith("starter_")
                    and parts[2] != "public"
                ):
                    deep_imports.append(f"{rel}:{node.lineno} -> {node.module}")
            elif isinstance(node, ast.Attribute) and node.attr == "_cache_handler":
                private_cache_access.append(f"{rel}:{node.lineno}")
    assert deep_imports == [], f"存在穿透导入框架内部子模块：{deep_imports}"
    assert private_cache_access == [], f"存在直接访问私有 _cache_handler：{private_cache_access}"


@pytest.mark.unit
def test_member_login_validation_keys_preserve_field_order_and_password_byte_limit():
    """手机号校验和密码字节限制分别带上键，仍按字节而非字符判断密码。"""
    from framework.starter_security.public import PasswordEncoder

    with pytest.raises(ValidationError) as caught:
        AppAuthLoginReqVO(mobile="123", password="密" * (PasswordEncoder.MAX_BYTES // 3 + 1))
    errors = caught.value.errors(include_input=False)
    assert [(item["loc"], item["type"]) for item in errors] == [
        (("mobile",), "validation.member.invalid_mobile"),
        (("password",), "validation.member.password_length"),
    ]
    assert errors[1]["msg"] == f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节"


@pytest.mark.asyncio(loop_scope="module")
async def test_member_error_language_follows_each_http_request(member_app, member_test_credentials):
    """同一会话来回切换语言，覆盖 App 字段错误、管理端校验和带参数的业务异常。"""
    async with AsyncClient(
        transport=ASGITransport(app=member_app), base_url="http://testserver"
    ) as client:
        login = await client.post(
            "/admin-api/system/auth/login",
            json={
                "username": member_test_credentials["admin_username"],
                "password": member_test_credentials["admin_password"],
            },
        )
        assert login.json()["code"] == 0
        auth = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
        for locale, mobile, group, limit in (
            (
                "en-US",
                "Enter a valid mobile number.",
                "Enter a group name.",
                "You can look up at most 100 member IDs at a time.",
            ),
            ("zh-CN", "手机号格式不正确", "分组名称不能为空白", "单次最多查询 100 个会员编号"),
        ):
            client.headers["Accept-Language"] = locale
            app = await client.post(
                "/app-api/member/auth/login", json={"mobile": "123", "password": "x"}
            )
            assert app.json()["code"] == 422
            assert app.json()["error"]["fields"] == [{"field": "mobile", "message": mobile}]
            create = await client.post(
                "/admin-api/member/group/create", headers=auth, json={"name": " ", "status": 1}
            )
            assert create.json()["code"] == 422
            assert create.json()["error"]["fields"] == [{"field": "name", "message": group}]
            result = await client.get(
                "/admin-api/member/user/simple-list-by-ids",
                headers=auth,
                params=[("ids", str(i)) for i in range(1, 102)],
            )
            assert result.json()["code"] == 400
            assert result.json()["message"] == limit


@pytest.mark.asyncio(loop_scope="module")
async def test_member_config_save_errors_follow_request_language(
    member_app, member_test_credentials
):
    """同一管理员会话下，字段配对、原值缺失和过期修改分别按请求语言提示。"""
    async with AsyncClient(
        transport=ASGITransport(app=member_app), base_url="http://testserver"
    ) as client:
        login = await client.post(
            "/admin-api/system/auth/login",
            json={
                "username": member_test_credentials["admin_username"],
                "password": member_test_credentials["admin_password"],
            },
        )
        assert login.json()["code"] == 0
        client.headers["Authorization"] = f"Bearer {login.json()['data']['accessToken']}"
        url = "/admin-api/member/config/save"
        for locale, pair, mismatch, conflict in (
            (
                "en-US",
                "Submit the points expiration policy and its value together.",
                "The changed fields must match the fields in the original member settings.",
                "Member settings have changed. Refresh the page and try again.",
            ),
            (
                "zh-CN",
                "积分过期策略和数值必须同时提交",
                "会员配置变更字段与原值不匹配",
                "会员配置已更新，请刷新后重试",
            ),
        ):
            client.headers["Accept-Language"] = locale
            for change, message in (
                ({"pointExpireType": 1}, pair),
                ({"deletionRetentionDays": 200}, mismatch),
            ):
                res = await client.put(url, json={**change, "original": {}})
                assert res.json()["code"] == 422
                assert res.json()["error"]["fields"][0]["message"] == message
            res = await client.put(
                url,
                json={"deletionRetentionDays": 200, "original": {"deletionRetentionDays": 181}},
            )
            assert res.json()["code"] == 409
            assert res.json()["message"] == conflict


@pytest.mark.asyncio(loop_scope="module")
async def test_member_live_http_public_endpoints(member_app):
    """在具备真实外部资源清单时，对齐模块级事件循环并验证会员双端注册与真实读库请求。"""
    import asyncio

    from fixtures.http_route_coverage import HttpRouteCoverage

    running_loop = asyncio.get_running_loop()
    assert running_loop is member_app.state.startup_loop
    assert running_loop is member_app.state.database._transactions.registry._loop
    assert any(middleware.cls is HttpRouteCoverage for middleware in member_app.user_middleware)

    admin_member_routes = {
        (method, route.path)
        for route in member_app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/admin-api/member/")
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    app_member_routes = {
        (method, route.path)
        for route in member_app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/app-api/member/")
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    assert len(admin_member_routes) >= 54
    assert len(app_member_routes) >= 37

    async with asyncio.timeout(30):
        async with AsyncClient(
            transport=ASGITransport(app=member_app), base_url="http://testserver"
        ) as client:
            policy = await client.get("/app-api/member/auth/password-policy")
            assert policy.status_code == 200
            assert policy.json()["code"] == 0

            levels = await client.get("/app-api/member/level/list")
            assert levels.status_code == 200
            levels_body = levels.json()
            assert levels_body["code"] == 0, levels_body
            assert isinstance(levels_body["data"], list)

            sign_in_configs = await client.get("/app-api/member/sign-in/config/list")
            assert sign_in_configs.status_code == 200
            sign_in_body = sign_in_configs.json()
            assert sign_in_body["code"] == 0, sign_in_body
            assert isinstance(sign_in_body["data"], list)

            unauth_app = await client.get("/app-api/member/user/get")
            assert unauth_app.status_code == 200
            assert unauth_app.json()["code"] == SecurityErrorCodes.MISSING.code

            unauth_admin = await client.get("/admin-api/member/user/page")
            assert unauth_admin.status_code == 200
            assert unauth_admin.json()["code"] == SecurityErrorCodes.MISSING.code


@pytest.mark.unit
def test_member_live_http_public_endpoints_aligns_module_loop_scope():
    """会员实库 HTTP 用例必须显式绑定模块级事件循环，与 member_app 生命周期循环一致。"""
    marks = test_member_live_http_public_endpoints.pytestmark
    assert any(mark.name == "asyncio" and mark.kwargs == {"loop_scope": "module"} for mark in marks)


def _build_member_serialization_app(
    folder: Path,
    *,
    db_url: str,
    redis_port: int | None,
    enable_cache: bool,
    snowflake_machine_id: int = 925,
):
    """构造用于会员找回、换绑、登出与拆分写入验证的最小真实 DI 应用实例。"""
    from uuid import uuid4

    from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
    from server.starter_server import StarterServer

    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"].update(debug=False, reload=False, docs_enabled=False)
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["sms_captcha"].update(
        debug_enabled=False,
        debug_mobiles=[],
        expire_times=300,
        max_attempts=5,
        send_frequency=1,
        send_maximum_quantity_per_day=50,
        begin_code=100000,
        end_code=999999,
    )
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=snowflake_machine_id,
        sources=[
            dict(
                name="primary",
                url=db_url,
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(enabled=True, permission_cache_enabled=False, bizlog_enabled=False)
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["protection"].update(enabled=False)
    if enable_cache:
        models["cache"].update(enabled=True, host="127.0.0.1", port=redis_port)
    else:
        models["cache"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["https://member.example.com", "http://testserver"],
    )
    models["member_auth"].update(
        default_client_id="member",
        refresh_cookie_name="dushan_member_refresh",
        refresh_cookie_secure=False,
    )
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    (folder / "application-prod.yaml").write_text("{}\n", encoding="utf-8")
    selected_step_names = {
        "配置绑定",
        "Loguru 日志",
        "模块定义与国际化",
        "数据库资源",
        "数据权限",
        "本站安全资源",
    }
    if enable_cache:
        selected_step_names.add("缓存资源")
    selected_steps = tuple(step for step in APP_BOOTSTRAP_STEPS if step.name in selected_step_names)
    return StarterServer.create_app(
        base_dir=folder, app_env="prod", environ={}, steps=selected_steps
    )


def _member_auth_test_tables():
    """返回会员认证、找回、换绑、标签与令牌全链路验证所需的数据表集合。"""
    from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
    from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
    from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
    from module_system.dal.dataobject.dept.dept_do import DeptDO
    from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.dal.dataobject.sms.sms_code_do import SmsCodeDO
    from module_system.dal.dataobject.user.admin_user_do import AdminUserDO

    return [
        MemberUserDO.__table__,
        MemberIdentityDO.__table__,
        MemberGroupDO.__table__,
        MemberTagDO.__table__,
        MemberSegmentDO.__table__,
        SmsCodeDO.__table__,
        DeptDO.__table__,
        AdminUserDO.__table__,
        AuthorizationRevisionDO.__table__,
        OAuth2ClientDO.__table__,
        OAuth2AccessTokenDO.__table__,
        OAuth2RefreshTokenDO.__table__,
        LoginLogDO.__table__,
    ]


def _install_offline_support_stubs(monkeypatch, container, *, enable_cache: bool):
    """仅打桩外部短信通道、行为验证码与离线内存缓存/锁，保持数据库、事务与摘要逻辑全真。"""
    import asyncio

    from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl

    sent_codes: list[tuple[str, str]] = []

    async def fake_send_single_sms(_self, dispatch):
        sent_codes.append((dispatch.mobile, str(dispatch.template_params["code"])))
        return len(sent_codes)

    monkeypatch.setattr(SmsSendServiceImpl, "send_single_sms", fake_send_single_sms)
    monkeypatch.setattr(AuthSecurityApiImpl, "verify_captcha", AsyncMock(return_value=True))
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-serial-1",
                user_agent="pytest-agent",
                client_ip="127.0.0.1",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(
                    headers={"terminal": "20", "user-agent": "pytest-agent"}
                ),
            )
        ),
    )

    if not enable_cache:
        attempt_counts: dict[tuple[str, ...], int] = {}
        key_locks: dict[str, asyncio.Lock] = {}

        @asynccontextmanager
        async def memory_lock(key: str, **_kwargs):
            lock = key_locks.setdefault(key, asyncio.Lock())
            async with lock:
                yield

        async def memory_eval_atomic(_key_def, key_args, _script, _argv):
            attempt_counts[key_args] = attempt_counts.get(key_args, 0) + 1
            return attempt_counts[key_args]

        monkeypatch.setattr(SmsCodeServiceImpl, "locks", SimpleNamespace(with_lock=memory_lock))
        monkeypatch.setattr(
            SmsCodeServiceImpl, "cache", SimpleNamespace(eval_atomic=memory_eval_atomic)
        )
        monkeypatch.setattr(
            OAuth2TokenServiceImpl,
            "cache",
            SimpleNamespace(cache_token=AsyncMock(), delete_many=AsyncMock()),
        )
        monkeypatch.setattr(
            MemberSegmentServiceImpl,
            "segment_cache_dao",
            SimpleNamespace(
                capture_generation=AsyncMock(return_value=()),
                get_user_ids=AsyncMock(return_value=None),
                publish_user_ids=AsyncMock(return_value=True),
                delete_segment=AsyncMock(return_value=0),
                delete_segments=AsyncMock(return_value=0),
            ),
        )
        assert container.get(OAuth2TokenApi) is not None

    return sent_codes


async def _seed_member_oauth2_client(container) -> None:
    """在测试库中写入启用状态的默认会员 OAuth2 客户端。"""
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper

    client_mapper = container.get(OAuth2ClientMapper)
    if await client_mapper.select_by_client_id("member") is None:
        await client_mapper.insert(
            OAuth2ClientDO(
                client_id="member",
                secret="member-test-secret",
                name="会员端客户端",
                logo="https://example.test/logo.png",
                status=StatusEnum.ENABLE.code,
                user_type=UserTypeEnum.MEMBER.code,
                access_token_validity_seconds=1800,
                refresh_token_validity_seconds=86400,
                redirect_uris=["https://member.example.com/callback"],
                authorized_grant_types=["password", "refresh_token"],
                scopes=["user.read"],
                auto_approve_scopes=[],
                credential_revision=1,
            )
        )


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _wait_for_sms_send_window(
    sms_code_mapper,
    workloads,
    *,
    mobile: str,
    send_frequency_seconds: int,
    safety_margin_seconds: float = 0.05,
    now_provider=_utc_naive_now,
    sleep_fn=None,
) -> None:
    """按生产限流配置等待同一手机号的发码窗口过窗，兼容 MySQL DATETIME 秒级四舍五入。"""
    import asyncio

    sleeper = asyncio.sleep if sleep_fn is None else sleep_fn
    async with workloads.scope("member.auth"):
        last = await sms_code_mapper.select_last_by_mobile(mobile, None)
    if last is None:
        return
    min_next = last.create_time + timedelta(seconds=send_frequency_seconds + safety_margin_seconds)
    while True:
        remaining = (min_next - now_provider()).total_seconds()
        if remaining <= 0:
            return
        await sleeper(remaining)


async def _run_member_recovery_and_rebind_serialization_suite(
    container,
    sent_codes: list[tuple[str, str]],
    *,
    run_true_concurrent_db_races: bool,
) -> None:
    """在真实数据库事务、行锁与摘要验证下校验找回密码与换绑串行化、版本绑定与非目标零写。"""
    import asyncio

    from module_member.controller.app.auth.vo.app_auth_sms_validate_req_vo import (
        AppAuthSmsValidateReqVO,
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
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_member.service.user.member_user_service import MemberUserService
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
    from module_system.definitions.constants.error_code_constants import (
        ErrorCodeConstants as SystemErrorCodeConstants,
    )
    from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    auth_service = container.get(MemberAuthService)
    user_service = container.get(MemberUserService)
    user_mapper = container.get(MemberUserMapper)
    oauth2_api = container.get(OAuth2TokenApi)
    passwords = container.get(PasswordEncoder)
    workloads = container.get(SystemWorkloadService)
    security_service = container.get(SecurityService)
    security_context = container.get(SecurityContext)
    sms_code_mapper = container.get(SmsCodeMapper)
    sms_settings = container.get(SmsCaptchaSettings)
    assert sms_settings.send_frequency >= 1

    @asynccontextmanager
    async def as_member(user_id: int, credential_revision: int = 1):
        """绑定真实会员登录会话与数据权限作用域，模拟已登录会员请求。"""
        import hashlib

        session = LoginSession(
            application_id="dushan",
            domain="member",
            token_digest=hashlib.sha256(f"member-session-{user_id}".encode()).hexdigest(),
            session_id=f"sid-{user_id}",
            family_id=f"fam-{user_id}",
            account_id=str(user_id),
            realm=SecurityRealm.ACCOUNT,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            revoked=False,
            account_enabled=True,
            credential_revision=credential_revision,
            current_credential_revision=credential_revision,
            authorization_revision=f"member:{credential_revision}",
            scopes=frozenset({"user.read"}),
            dept_id=None,
        )
        with security_context._scope():
            security_context._install(session)
            async with security_service._data_scope(session):
                yield session

    await _seed_member_oauth2_client(container)

    async def create_member(mobile: str, password: str, *, status: int = StatusEnum.ENABLE.code):
        encoded = await passwords.hash(password)
        user = await user_mapper.insert(
            MemberUserDO(
                mobile=mobile,
                password=encoded,
                nickname=f"会员{mobile[-4:]}",
                status=status,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )
        token = None
        if status == StatusEnum.ENABLE.code:
            async with workloads.scope("member.auth"):
                token = await oauth2_api.issue_login_token(
                    user.id, UserTypeEnum.MEMBER.code, "member"
                )
        return user, token

    async def send_reset_code(mobile: str) -> str:
        await _wait_for_sms_send_window(
            sms_code_mapper,
            workloads,
            mobile=mobile,
            send_frequency_seconds=sms_settings.send_frequency,
        )
        before = len(sent_codes)
        async with workloads.scope("member.auth"):
            await auth_service.send_sms_code(
                AppAuthSmsSendReqVO(mobile=mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code)
            )
        assert len(sent_codes) == before + 1
        assert sent_codes[-1][0] == mobile
        return sent_codes[-1][1]

    async def send_member_code(user_id: int, scene: int, mobile: str | None = None) -> str:
        target_mobile = mobile
        if target_mobile is None:
            user = await user_service.get_user(user_id)
            assert user is not None and user.mobile is not None
            target_mobile = user.mobile
        await _wait_for_sms_send_window(
            sms_code_mapper,
            workloads,
            mobile=target_mobile,
            send_frequency_seconds=sms_settings.send_frequency,
        )
        before = len(sent_codes)
        async with as_member(user_id):
            await auth_service.send_member_sms_code(
                user_id, AppAuthMemberSmsSendReqVO(mobile=mobile, scene=scene)
            )
        assert len(sent_codes) == before + 1
        return sent_codes[-1][1]

    # 1. 验证后重绑与两人交错换绑：旧重置验证码失效，原主体与新归属主体均零写入
    user_a, token_a = await create_member("13900010001", "InitPassA#2026")
    user_b, token_b = await create_member("13900010002", "InitPassB#2026")
    initial_hash_a = user_a.password
    initial_hash_b = user_b.password

    reset_code_a_m1 = await send_reset_code("13900010001")
    # 公开预校验在未换绑前可通过
    async with workloads.scope("member.auth"):
        await auth_service.validate_sms_code(
            AppAuthSmsValidateReqVO(
                mobile="13900010001",
                code=reset_code_a_m1,
                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
            )
        )

    # A 将 13900010001 换绑到 13900010003
    a_old_code = await send_member_code(user_a.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code)
    a_new_code = await send_member_code(
        user_a.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code, "13900010003"
    )
    async with as_member(user_a.id):
        await user_service.update_user_mobile(
            user_a.id,
            AppMemberUserUpdateMobileReqVO(
                mobile="13900010003", code=a_new_code, old_code=a_old_code
            ),
        )

    # 1a. M1 释放后仍提交旧重置码 -> 拒绝且 A 零写（密码、版本与令牌均不变）
    async with workloads.scope("member.auth"):
        with pytest.raises(ServiceException) as unowned_err:
            await user_service.reset_user_password(
                AppMemberUserResetPasswordReqVO(
                    mobile="13900010001", password="HijackPass#2026", code=reset_code_a_m1
                )
            )
        assert unowned_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        a_after_unowned = await user_service.get_user(user_a.id)
        assert a_after_unowned.mobile == "13900010003"
        assert a_after_unowned.password == initial_hash_a
        assert a_after_unowned.credential_revision == 1
        checked_a = await oauth2_api.check_access_token(token_a.access_token, domain="member")
        assert checked_a.user_id == user_a.id

    # 1b. B 换绑接管 13900010001，再提交 A 签发的旧重置码 -> 主体不匹配，A 和 B 均零写
    b_old_code = await send_member_code(user_b.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code)
    b_new_code = await send_member_code(
        user_b.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code, "13900010001"
    )
    async with as_member(user_b.id):
        await user_service.update_user_mobile(
            user_b.id,
            AppMemberUserUpdateMobileReqVO(
                mobile="13900010001", code=b_new_code, old_code=b_old_code
            ),
        )
    async with workloads.scope("member.auth"):
        with pytest.raises(ServiceException) as takeover_err:
            await user_service.reset_user_password(
                AppMemberUserResetPasswordReqVO(
                    mobile="13900010001", password="HijackPass#2026", code=reset_code_a_m1
                )
            )
        assert takeover_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        a_after_takeover = await user_service.get_user(user_a.id)
        b_after_takeover = await user_service.get_user(user_b.id)
        assert a_after_takeover.password == initial_hash_a
        assert a_after_takeover.credential_revision == 1
        assert b_after_takeover.mobile == "13900010001"
        assert b_after_takeover.password == initial_hash_b
        assert b_after_takeover.credential_revision == 1
        checked_b = await oauth2_api.check_access_token(token_b.access_token, domain="member")
        assert checked_b.user_id == user_b.id

    # 2. 旧证明重用：版本递增后旧重置码与旧换绑码全部失效；成功重置后令牌撤销且同码不可重放
    stale_reset_code = await send_reset_code("13900010003")
    stale_rebind_old = await send_member_code(user_a.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code)
    stale_rebind_new = await send_member_code(
        user_a.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code, "13900010004"
    )
    pwd_update_code = await send_member_code(user_a.id, SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code)
    async with as_member(user_a.id):
        await user_service.update_user_password(
            user_a.id,
            AppMemberUserUpdatePasswordReqVO(password="UpdatedPassA#2026", code=pwd_update_code),
        )
    a_rev2 = await user_service.get_user(user_a.id)
    assert a_rev2.credential_revision == 2
    async with workloads.scope("member.auth"):
        with pytest.raises(SecurityException) as revoked_a:
            await oauth2_api.check_access_token(token_a.access_token, domain="member")
        assert revoked_a.value.error_code in {
            SecurityErrorCodes.REVOKED,
            SecurityErrorCodes.CREDENTIALS,
        }
        with pytest.raises(ServiceException) as stale_reset_err:
            await user_service.reset_user_password(
                AppMemberUserResetPasswordReqVO(
                    mobile="13900010003", password="StaleReset#2026", code=stale_reset_code
                )
            )
        assert stale_reset_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
    assert (await user_service.get_user(user_a.id)).credential_revision == 2

    async with as_member(user_a.id, credential_revision=2):
        with pytest.raises(ServiceException) as stale_rebind_err:
            await user_service.update_user_mobile(
                user_a.id,
                AppMemberUserUpdateMobileReqVO(
                    mobile="13900010004", code=stale_rebind_new, old_code=stale_rebind_old
                ),
            )
        assert stale_rebind_err.value.error_code is SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT
    assert (await user_service.get_user(user_a.id)).mobile == "13900010003"

    # 新版本发码重置后递增版本、吊销会话且重放旧码被拒
    async with workloads.scope("member.auth"):
        token_a_v2 = await oauth2_api.issue_login_token(
            user_a.id, UserTypeEnum.MEMBER.code, "member"
        )
    fresh_reset_code = await send_reset_code("13900010003")
    async with workloads.scope("member.auth"):
        await user_service.reset_user_password(
            AppMemberUserResetPasswordReqVO(
                mobile="13900010003", password="FreshResetA#2026", code=fresh_reset_code
            )
        )
        a_rev3 = await user_service.get_user(user_a.id)
        assert a_rev3.credential_revision == 3
        assert await passwords.verify("FreshResetA#2026", a_rev3.password) is True
        with pytest.raises(SecurityException) as revoked_v2:
            await oauth2_api.check_access_token(token_a_v2.access_token, domain="member")
        assert revoked_v2.value.error_code in {
            SecurityErrorCodes.REVOKED,
            SecurityErrorCodes.CREDENTIALS,
        }
        with pytest.raises(ServiceException) as replay_err:
            await user_service.reset_user_password(
                AppMemberUserResetPasswordReqVO(
                    mobile="13900010003", password="ReplayResetA#2026", code=fresh_reset_code
                )
            )
        assert replay_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
    assert (await user_service.get_user(user_a.id)).credential_revision == 3

    # 3. 禁用账号禁止发码、改密、换绑与公开重置（含请求中途被禁用竞态，零写）
    disabled_user, _ = await create_member(
        "13900010009", "DisabledPass#2026", status=StatusEnum.ENABLE.code
    )
    async with as_member(disabled_user.id):
        await user_mapper.update_by_id(
            MemberUserDO(id=disabled_user.id, status=StatusEnum.DISABLE.code)
        )
        with pytest.raises(ServiceException) as disabled_send_err:
            await auth_service.send_member_sms_code(
                disabled_user.id,
                AppAuthMemberSmsSendReqVO(scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code),
            )
        assert disabled_send_err.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED
        with pytest.raises(ServiceException) as disabled_mobile_err:
            await user_service.update_user_mobile(
                disabled_user.id,
                AppMemberUserUpdateMobileReqVO(
                    mobile="13900010099", code="123456", old_code="654321"
                ),
            )
        assert disabled_mobile_err.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED
        with pytest.raises(ServiceException) as disabled_pwd_err:
            await user_service.update_user_password(
                disabled_user.id,
                AppMemberUserUpdatePasswordReqVO(password="OtherPass#2026", code="123456"),
            )
        assert disabled_pwd_err.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED
    before_disabled_sends = len(sent_codes)
    async with workloads.scope("member.auth"):
        await auth_service.send_sms_code(
            AppAuthSmsSendReqVO(mobile="13900010009", scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code)
        )
        assert len(sent_codes) == before_disabled_sends
        with pytest.raises(ServiceException) as disabled_reset_err:
            await user_service.reset_user_password(
                AppMemberUserResetPasswordReqVO(
                    mobile="13900010009", password="OtherPass#2026", code="123456"
                )
            )
        assert disabled_reset_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
    assert (await user_service.get_user(disabled_user.id)).credential_revision == 1

    # 4. 并发双请求与真库行锁交错（双请求重置、同主体重置与换绑并发交错）
    user_c, token_c = await create_member("13900010011", "InitPassC#2026")
    dual_code = await send_reset_code("13900010011")

    async def attempt_dual_reset(new_pwd: str) -> str:
        async with workloads.scope("member.auth"):
            try:
                await user_service.reset_user_password(
                    AppMemberUserResetPasswordReqVO(
                        mobile="13900010011", password=new_pwd, code=dual_code
                    )
                )
            except ServiceException as error:
                assert error.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
                return "rejected"
            return "ok"

    async with asyncio.timeout(30):
        dual_outcomes = await asyncio.gather(
            attempt_dual_reset("DualPassOne#2026"),
            attempt_dual_reset("DualPassTwo#2026"),
        )
    assert sorted(dual_outcomes) == ["ok", "rejected"]
    c_after_dual = await user_service.get_user(user_c.id)
    assert c_after_dual.credential_revision == 2
    async with workloads.scope("member.auth"):
        with pytest.raises(SecurityException) as revoked_c:
            await oauth2_api.check_access_token(token_c.access_token, domain="member")
        assert revoked_c.value.error_code in {
            SecurityErrorCodes.REVOKED,
            SecurityErrorCodes.CREDENTIALS,
        }

    # 4b. 唯一键并发冲突映射为 USER_MOBILE_USED，不改写原归属会员
    if not run_true_concurrent_db_races:
        from framework.starter_database.public import DatabaseErrorCodes, DatabaseException

        user_g, _ = await create_member("13900010041", "InitPassG#2026")
        g_old = await send_member_code(user_g.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code)
        g_new = await send_member_code(
            user_g.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code, "13900010042"
        )
        orig_update_by_id = user_mapper.update_by_id
        user_mapper.update_by_id = AsyncMock(
            side_effect=DatabaseException(error_code=DatabaseErrorCodes.UNIQUE_VIOLATION)
        )
        try:
            async with as_member(user_g.id):
                with pytest.raises(ServiceException) as dup_err:
                    await user_service.update_user_mobile(
                        user_g.id,
                        AppMemberUserUpdateMobileReqVO(
                            mobile="13900010042", code=g_new, old_code=g_old
                        ),
                    )
                assert dup_err.value.error_code is ErrorCodeConstants.USER_MOBILE_USED
        finally:
            user_mapper.update_by_id = orig_update_by_id
        assert (await user_service.get_user(user_g.id)).mobile == "13900010041"

    if run_true_concurrent_db_races:
        # 写入背景行确保真 MySQL 优化器选择 uq_member_user_mobile 二级索引，实测并发换绑与重置零死锁
        for idx in range(25):
            await user_mapper.insert(
                MemberUserDO(
                    mobile=f"13900090{idx:03d}",
                    nickname=f"背景会员{idx:02d}",
                    status=StatusEnum.ENABLE.code,
                    credential_revision=1,
                    register_ip="127.0.0.1",
                    register_terminal=20,
                    point=0,
                    experience=0,
                    tag_ids=[],
                )
            )
        # 真 MySQL / PostgreSQL 并发交错：同一会员同时发起换绑与重置，仅一方提交且不死锁
        user_d, token_d = await create_member("13900010021", "InitPassD#2026")
        d_reset_code = await send_reset_code("13900010021")
        d_old_code = await send_member_code(user_d.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code)
        d_new_code = await send_member_code(
            user_d.id, SmsSceneEnum.MEMBER_UPDATE_MOBILE.code, "13900010022"
        )

        async def race_rebind() -> str:
            async with as_member(user_d.id):
                try:
                    await user_service.update_user_mobile(
                        user_d.id,
                        AppMemberUserUpdateMobileReqVO(
                            mobile="13900010022", code=d_new_code, old_code=d_old_code
                        ),
                    )
                except ServiceException as error:
                    assert error.error_code in {
                        SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT,
                        SystemErrorCodeConstants.SMS_CODE_USED,
                    }
                    return "rebind_rejected"
                return "rebind_ok"

        async def race_reset() -> str:
            async with workloads.scope("member.auth"):
                try:
                    await user_service.reset_user_password(
                        AppMemberUserResetPasswordReqVO(
                            mobile="13900010021", password="RaceResetD#2026", code=d_reset_code
                        )
                    )
                except ServiceException as error:
                    assert error.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
                    return "reset_rejected"
                return "reset_ok"

        async with asyncio.timeout(30):
            race_outcomes = set(await asyncio.gather(race_rebind(), race_reset()))
        d_final = await user_service.get_user(user_d.id)
        if "rebind_ok" in race_outcomes:
            assert race_outcomes == {"rebind_ok", "reset_rejected"}
            assert d_final.mobile == "13900010022"
            assert d_final.credential_revision == 1
            assert await passwords.verify("InitPassD#2026", d_final.password) is True
            async with workloads.scope("member.auth"):
                checked_d = await oauth2_api.check_access_token(
                    token_d.access_token, domain="member"
                )
                assert checked_d.user_id == user_d.id
        else:
            assert race_outcomes == {"reset_ok", "rebind_rejected"}
            assert d_final.mobile == "13900010021"
            assert d_final.credential_revision == 2
            assert await passwords.verify("RaceResetD#2026", d_final.password) is True
            async with workloads.scope("member.auth"):
                with pytest.raises(SecurityException):
                    await oauth2_api.check_access_token(token_d.access_token, domain="member")

    # 两人并发抢绑同一空闲手机号：唯一键/冲突校验确保仅一人成功、另一人报 USER_MOBILE_USED 且无死锁
    user_e, _ = await create_member("13900010031", "InitPassE#2026")
    user_f, _ = await create_member("13900010032", "InitPassF#2026")
    from module_system.api.sms.sms_code_api import SmsCodeApi

    sms_api = container.get(SmsCodeApi)
    orig_use_sms = sms_api.use_sms_code
    sms_api.use_sms_code = AsyncMock()
    try:

        async def race_bind_shared(uid: int) -> str:
            async with as_member(uid):
                try:
                    await user_service.update_user_mobile(
                        uid,
                        AppMemberUserUpdateMobileReqVO(
                            mobile="13900010039", code="111111", old_code="222222"
                        ),
                    )
                except ServiceException as error:
                    assert error.error_code is ErrorCodeConstants.USER_MOBILE_USED
                    return "conflict"
                return "bound"

        async with asyncio.timeout(30):
            bind_outcomes = await asyncio.gather(
                race_bind_shared(user_e.id), race_bind_shared(user_f.id)
            )
    finally:
        sms_api.use_sms_code = orig_use_sms
    assert sorted(bind_outcomes) == ["bound", "conflict"]
    e_final = await user_service.get_user(user_e.id)
    f_final = await user_service.get_user(user_f.id)
    assert (e_final.mobile, f_final.mobile) in (
        ("13900010039", "13900010032"),
        ("13900010031", "13900010039"),
    )


@pytest.mark.unit
async def test_member_sms_send_and_validate_bind_subject_and_revision(monkeypatch):
    """发送与公开预校验均严格按场景传递主体与凭据版本，公开预校验拒绝已登录专用场景。"""
    from module_member.controller.app.auth.vo.app_auth_sms_validate_req_vo import (
        AppAuthSmsValidateReqVO,
    )
    from module_system.definitions.constants.error_code_constants import (
        ErrorCodeConstants as SystemErrorCodeConstants,
    )

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-bind-1",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "20"}),
            )
        ),
    )

    enabled_user = MemberUserDO(
        id=6001, mobile="13800136001", status=StatusEnum.ENABLE.code, credential_revision=4
    )
    other_user = MemberUserDO(
        id=6002, mobile="13800136002", status=StatusEnum.ENABLE.code, credential_revision=1
    )
    disabled_user = MemberUserDO(
        id=6003, mobile="13800136003", status=StatusEnum.DISABLE.code, credential_revision=2
    )
    by_mobile = {u.mobile: u for u in (enabled_user, other_user, disabled_user)}
    by_id = {u.id: u for u in (enabled_user, other_user, disabled_user)}

    service = MemberAuthServiceImpl()
    service.member_user_mapper = SimpleNamespace(
        select_by_mobile=AsyncMock(side_effect=lambda m: by_mobile.get(m)),
        select_by_id=AsyncMock(side_effect=lambda uid: by_id.get(uid)),
    )
    service.auth_security_api = SimpleNamespace(verify_captcha=AsyncMock(return_value=True))
    service.sms_code_api = SimpleNamespace(
        send_sms_code=AsyncMock(return_value=6),
        validate_sms_code=AsyncMock(),
    )

    # 1. 匿名忘记密码发码：启用会员传 (user_id, credential_revision)，未注册/禁用不投递且主体字段为空
    await service.send_sms_code(
        AppAuthSmsSendReqVO(
            mobile=enabled_user.mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code
        )
    )
    reset_dto = service.sms_code_api.send_sms_code.await_args.args[0]
    assert service.sms_code_api.send_sms_code.await_args.kwargs["deliver"] is True
    assert reset_dto.user_id == enabled_user.id
    assert reset_dto.credential_revision == 4

    for non_deliver_mobile in ("13800136999", disabled_user.mobile):
        await service.send_sms_code(
            AppAuthSmsSendReqVO(
                mobile=non_deliver_mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code
            )
        )
        nd_dto = service.sms_code_api.send_sms_code.await_args.args[0]
        assert service.sms_code_api.send_sms_code.await_args.kwargs["deliver"] is False
        assert nd_dto.user_id is None
        assert nd_dto.credential_revision is None

    # 2. 已登录会员发码：正常场景绑定主体与版本，目标号码被他人占用时静默不投递且不传主体；禁用账号拒绝
    await service.send_member_sms_code(
        enabled_user.id,
        AppAuthMemberSmsSendReqVO(scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code),
    )
    upd_pwd_dto = service.sms_code_api.send_sms_code.await_args.args[0]
    assert service.sms_code_api.send_sms_code.await_args.kwargs["deliver"] is True
    assert upd_pwd_dto.user_id == enabled_user.id
    assert upd_pwd_dto.credential_revision == 4

    await service.send_member_sms_code(
        enabled_user.id,
        AppAuthMemberSmsSendReqVO(
            mobile=other_user.mobile, scene=SmsSceneEnum.MEMBER_UPDATE_MOBILE.code
        ),
    )
    occupied_dto = service.sms_code_api.send_sms_code.await_args.args[0]
    assert service.sms_code_api.send_sms_code.await_args.kwargs["deliver"] is False
    assert occupied_dto.user_id is None
    assert occupied_dto.credential_revision is None

    with pytest.raises(ServiceException) as disabled_err:
        await service.send_member_sms_code(
            disabled_user.id,
            AppAuthMemberSmsSendReqVO(scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code),
        )
    assert disabled_err.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED

    # 3. 公开预校验：仅放行匿名场景，忘记密码透传主体并归一化错误，拒绝已登录专用场景
    await service.validate_sms_code(
        AppAuthSmsValidateReqVO(
            mobile=enabled_user.mobile,
            code="123456",
            scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
        )
    )
    val_dto = service.sms_code_api.validate_sms_code.await_args.args[0]
    assert val_dto.user_id == enabled_user.id
    assert val_dto.credential_revision == 4

    service.sms_code_api.validate_sms_code.side_effect = ServiceException(
        SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT
    )
    with pytest.raises(ServiceException) as reset_val_err:
        await service.validate_sms_code(
            AppAuthSmsValidateReqVO(
                mobile=enabled_user.mobile,
                code="000000",
                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
            )
        )
    assert reset_val_err.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID

    for blocked_scene in (
        SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
        SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
    ):
        with pytest.raises(ValidationError):
            AppAuthSmsValidateReqVO(mobile=enabled_user.mobile, code="123456", scene=blocked_scene)
        with pytest.raises(ServiceException) as blocked_err:
            await service.validate_sms_code(
                AppAuthSmsValidateReqVO.model_construct(
                    mobile=enabled_user.mobile, code="123456", scene=blocked_scene
                )
            )
        assert blocked_err.value.error_code is ErrorCodeConstants.AUTH_SMS_SCENE_NOT_ALLOWED


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def member_serialization_sqlite_app(tmp_path_factory):
    """共享单次启动的 SQLite 真实 DI 应用实例，加速离线事务、摘要与令牌回归验证。"""
    from sqlalchemy import create_engine

    work_dir = tmp_path_factory.mktemp("member-serialization-sqlite")
    db_file = (work_dir / "member_auth_serial.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        MemberUserDO.metadata.create_all(sync_engine, tables=_member_auth_test_tables())
    finally:
        sync_engine.dispose()

    runtime_app = _build_member_serialization_app(
        work_dir,
        db_url=f"sqlite+aiosqlite:///{db_file}",
        redis_port=None,
        enable_cache=False,
    )
    async with runtime_app.router.lifespan_context(runtime_app):
        yield runtime_app


@pytest.mark.unit
async def test_member_module_loop_database_rejects_mismatched_function_loop(
    member_serialization_sqlite_app,
):
    """未对齐模块级事件循环的函数级异步用例访问模块级数据库时会命中 NOT_READY。"""
    import asyncio

    from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper

    runtime_app = member_serialization_sqlite_app
    assert asyncio.get_running_loop() is not runtime_app.state.database._transactions.registry._loop
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        with pytest.raises(DatabaseException) as mismatch:
            await container.get(MemberUserMapper).select_by_mobile("13900000000")
        assert mismatch.value.error_code is DatabaseErrorCodes.NOT_READY


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_module_loop_database_accepts_aligned_module_loop(
    member_serialization_sqlite_app,
):
    """对齐模块级事件循环后，启动循环与请求循环一致且读库查询正常完成。"""
    import asyncio

    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper

    runtime_app = member_serialization_sqlite_app
    assert asyncio.get_running_loop() is runtime_app.state.database._transactions.registry._loop
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        assert await container.get(MemberUserMapper).select_by_mobile("13900000000") is None


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_reset_password_and_mobile_rebind_serialization_sqlite(
    member_serialization_sqlite_app, monkeypatch
):
    """在真实 SQLite 事务、摘要与令牌栈上验证找回密码单语句行锁、验证后重绑、旧证明重用与双请求。"""
    from module_member.controller.app.user.vo.app_member_user_reset_password_req_vo import (
        AppMemberUserResetPasswordReqVO,
    )
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_member.service.user.member_user_service import MemberUserService

    runtime_app = member_serialization_sqlite_app
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        sent_codes = _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        # 确认 reset_user_password 直接按手机号单语句行锁读取，不再先普通查再按 ID 锁
        mapper = container.get(MemberUserMapper)
        assert hasattr(mapper, "select_by_mobile_for_update")
        select_mobile_spy = AsyncMock(wraps=mapper.select_by_mobile)
        lock_mobile_spy = AsyncMock(wraps=mapper.select_by_mobile_for_update)
        lock_id_spy = AsyncMock(wraps=mapper.select_by_id_for_update)
        monkeypatch.setattr(mapper, "select_by_mobile", select_mobile_spy)
        monkeypatch.setattr(mapper, "select_by_mobile_for_update", lock_mobile_spy)
        monkeypatch.setattr(mapper, "select_by_id_for_update", lock_id_spy)

        user_service = container.get(MemberUserService)
        from module_system.service.workload.system_workload_service import SystemWorkloadService

        workloads = container.get(SystemWorkloadService)
        async with workloads.scope("member.auth"):
            with pytest.raises(ServiceException) as missing_reset:
                await user_service.reset_user_password(
                    AppMemberUserResetPasswordReqVO(
                        mobile="13900099999", password="StrongPass#2026", code="123456"
                    )
                )
            assert missing_reset.value.error_code is ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        lock_mobile_spy.assert_awaited_once_with("13900099999")
        select_mobile_spy.assert_not_awaited()
        lock_id_spy.assert_not_awaited()

        monkeypatch.undo()
        sent_codes = _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        import asyncio

        async with asyncio.timeout(60):
            await _run_member_recovery_and_rebind_serialization_suite(
                container, sent_codes, run_true_concurrent_db_races=False
            )


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_account_deletion_sms_is_stored_for_member(
    member_serialization_sqlite_app, monkeypatch
):
    """注销短信落库必须属于会员域，且绑定发起会员与当前凭据版本。"""
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    app = member_serialization_sqlite_app
    application = app.state.application_context
    container = application.container
    with application.execution(), app.state.database.scope():
        _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        member = await container.get(MemberUserMapper).insert(
            MemberUserDO(
                mobile="13900019902",
                nickname="注销短信测试",
                status=StatusEnum.ENABLE.code,
                credential_revision=3,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )
        scene = SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code
        async with container.get(SystemWorkloadService).scope("member.auth"):
            await container.get(MemberAuthService).send_member_sms_code(
                member.id, AppAuthMemberSmsSendReqVO(scene=scene)
            )
            sms = await container.get(SmsCodeMapper).select_last_by_mobile(member.mobile, scene)
        assert sms is not None
        assert sms.user_type == UserTypeEnum.MEMBER.code == 1
        assert sms.user_id == member.id
        assert sms.credential_revision == member.credential_revision


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_sms_send_window_respects_real_rate_limit_and_mysql_rounding(
    member_serialization_sqlite_app, monkeypatch
):
    """验证串行化测试环境不关闭短信频控，且窗口等待逻辑正确覆盖 MySQL DATETIME 秒级进位。"""
    from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
    from module_system.definitions.constants.error_code_constants import (
        ErrorCodeConstants as SystemErrorCodeConstants,
    )
    from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    runtime_app = member_serialization_sqlite_app
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        sent_codes = _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        sms_settings = container.get(SmsCaptchaSettings)
        assert sms_settings.send_frequency == 1
        auth_service = container.get(MemberAuthService)
        sms_code_mapper = container.get(SmsCodeMapper)
        workloads = container.get(SystemWorkloadService)

        rate_mobile = "13900019901"
        async with workloads.scope("member.auth"):
            await auth_service.send_sms_code(
                AppAuthSmsSendReqVO(
                    mobile=rate_mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code
                )
            )
            with pytest.raises(ServiceException) as too_fast:
                await auth_service.send_sms_code(
                    AppAuthSmsSendReqVO(
                        mobile=rate_mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code
                    )
                )
            assert too_fast.value.error_code is SystemErrorCodeConstants.SMS_CODE_SEND_TOO_FAST

        await _wait_for_sms_send_window(
            sms_code_mapper,
            workloads,
            mobile=rate_mobile,
            send_frequency_seconds=sms_settings.send_frequency,
        )
        async with workloads.scope("member.auth"):
            await auth_service.send_sms_code(
                AppAuthSmsSendReqVO(
                    mobile=rate_mobile, scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code
                )
            )
        assert sent_codes == []

        # 模拟 MySQL DATETIME(0) 对 >=500ms 向上取整（create_time 领先当前时间 +0.40s）
        clock = {"now": datetime(2026, 12, 13, 13, 24, 25, 600000)}
        slept: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            slept.append(seconds)
            clock["now"] = clock["now"] + timedelta(seconds=seconds)

        @asynccontextmanager
        async def noop_scope(_capability: str):
            yield

        rounded_mapper = SimpleNamespace(
            select_last_by_mobile=AsyncMock(
                return_value=SimpleNamespace(create_time=datetime(2026, 12, 13, 13, 24, 26, 0))
            )
        )
        await _wait_for_sms_send_window(
            rounded_mapper,
            SimpleNamespace(scope=noop_scope),
            mobile=rate_mobile,
            send_frequency_seconds=1,
            safety_margin_seconds=0.05,
            now_provider=lambda: clock["now"],
            sleep_fn=fake_sleep,
        )
        assert len(slept) == 1
        assert slept[0] == pytest.approx(1.45)
        assert (clock["now"] - datetime(2026, 12, 13, 13, 24, 26, 0)).total_seconds() >= 1.05


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_user_service_split_write_contracts_and_ordered_batch_lock(
    member_serialization_sqlite_app, monkeypatch
):
    """验证仅改状态、仅改资料、仅改标签的独立写入契约及按升序批量加锁接口。"""
    from framework.common.exception import IllegalArgumentException
    from module_member.controller.admin.user.vo.member_user_update_req_vo import (
        MemberUserUpdateReqVO,
    )
    from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
    from module_member.dal.mapper.tag.member_tag_mapper import MemberTagMapper
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_member.service.user.member_user_service import MemberUserService
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    runtime_app = member_serialization_sqlite_app
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        user_mapper = container.get(MemberUserMapper)
        tag_mapper = container.get(MemberTagMapper)
        user_service = container.get(MemberUserService)
        oauth2_api = container.get(OAuth2TokenApi)
        workloads = container.get(SystemWorkloadService)

        await _seed_member_oauth2_client(container)
        t1 = await tag_mapper.insert(MemberTagDO(name="VIP标签"))
        t2 = await tag_mapper.insert(MemberTagDO(name="高活跃标签"))

        u1 = await user_mapper.insert(
            MemberUserDO(
                mobile="13800200001",
                nickname="原始昵称",
                mark="原始备注",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[str(t1.id)],
            )
        )
        u2 = await user_mapper.insert(
            MemberUserDO(
                mobile="13800200002",
                nickname="次序用户",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )

        async with workloads.scope("member.auth"):
            token_u1 = await oauth2_api.issue_login_token(u1.id, UserTypeEnum.MEMBER.code, "member")

        # 1. 仅改状态：禁用递增凭据版本并撤令牌，保留昵称、备注与标签不变；同状态重调幂等无递增
        await user_service.update_user_status(u1.id, StatusEnum.DISABLE.code)
        after_disable = await user_service.get_user(u1.id)
        assert after_disable.status == StatusEnum.DISABLE.code
        assert after_disable.credential_revision == 2
        assert after_disable.nickname == "原始昵称"
        assert after_disable.mark == "原始备注"
        assert after_disable.tag_ids == [str(t1.id)]
        with pytest.raises(SecurityException):
            await oauth2_api.check_access_token(token_u1.access_token, domain="member")

        await user_service.update_user_status(u1.id, StatusEnum.DISABLE.code)
        assert (await user_service.get_user(u1.id)).credential_revision == 2

        await user_service.update_user_status(u1.id, StatusEnum.ENABLE.code)
        after_enable = await user_service.get_user(u1.id)
        assert after_enable.status == StatusEnum.ENABLE.code
        assert after_enable.credential_revision == 2
        assert after_enable.tag_ids == [str(t1.id)]

        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_status(u1.id, True)  # type: ignore[arg-type]
        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_status(u1.id, 99)

        # 2. 仅改资料：只写显式资料字段，保留状态与标签；传入 status 或 tag_ids 立即拒绝
        await user_service.update_user_profile(
            MemberUserUpdateReqVO(id=str(u1.id), nickname="新资料昵称")
        )
        after_profile = await user_service.get_user(u1.id)
        assert after_profile.nickname == "新资料昵称"
        assert after_profile.mark == "原始备注"
        assert after_profile.status == StatusEnum.ENABLE.code
        assert after_profile.tag_ids == [str(t1.id)]

        for forbidden_vo in (
            MemberUserUpdateReqVO(
                id=str(u1.id), nickname="越界改状态", status=StatusEnum.DISABLE.code
            ),
            MemberUserUpdateReqVO(id=str(u1.id), nickname="越界改标签", tag_ids=[str(t2.id)]),
        ):
            with pytest.raises(IllegalArgumentException):
                await user_service.update_user_profile(forbidden_vo)
        unchanged_after_reject = await user_service.get_user(u1.id)
        assert unchanged_after_reject.nickname == "新资料昵称"
        assert unchanged_after_reject.status == StatusEnum.ENABLE.code
        assert unchanged_after_reject.tag_ids == [str(t1.id)]

        # 3. 仅改标签：校验存在性并按升序去重写回，保留状态与资料；空列表显式清空，非法入参拒绝
        await user_service.update_user_tags(u1.id, [t2.id, t1.id, t2.id])
        after_tags = await user_service.get_user(u1.id)
        assert after_tags.tag_ids == [str(tag_id) for tag_id in sorted({t1.id, t2.id})]
        assert after_tags.nickname == "新资料昵称"
        assert after_tags.status == StatusEnum.ENABLE.code

        await user_service.update_user_tags(u1.id, [])
        assert (await user_service.get_user(u1.id)).tag_ids == []
        assert (await user_service.get_user(u1.id)).nickname == "新资料昵称"

        with pytest.raises(ServiceException) as bad_tag_err:
            await user_service.update_user_tags(u1.id, [999999999])
        assert bad_tag_err.value.error_code is ErrorCodeConstants.TAG_NOT_EXISTS
        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_tags(u1.id, None)  # type: ignore[arg-type]
        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_tags(u1.id, [True])  # type: ignore[list-item]
        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_tags(u1.id, {t1.id: "x"})  # type: ignore[arg-type]
        with pytest.raises(IllegalArgumentException):
            await user_service.update_user_tags(u1.id, bytearray(b"1"))  # type: ignore[arg-type]

        # 4. 批量升序行锁查询：去重并按主键升序返回
        locked_rows = await user_mapper.select_by_ids_for_update([u2.id, u1.id, u2.id])
        assert [row.id for row in locked_rows] == sorted([u1.id, u2.id])
        assert await user_mapper.select_by_ids_for_update([]) == []


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_dual_credential_member_logout_reconciles_sessions_and_rejects_mismatch(
    member_serialization_sqlite_app, monkeypatch
):
    """同时携带 Bearer 与刷新 Cookie 登出时：一方失效不漏撤另一方、跨用户冲突回滚并拒清 Cookie、同人同族单次记账。"""
    from fastapi.responses import JSONResponse
    from sqlalchemy import select

    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
    from module_system.dal.mapper.logger.login_log_mapper import LoginLogMapper
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    runtime_app = member_serialization_sqlite_app
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        user_mapper = container.get(MemberUserMapper)
        auth_service = container.get(MemberAuthService)
        auth_security = container.get(AuthSecurityApi)
        member_settings = container.get(MemberAuthSettings)
        oauth2_api = container.get(OAuth2TokenApi)
        login_log_mapper = container.get(LoginLogMapper)
        workloads = container.get(SystemWorkloadService)

        await _seed_member_oauth2_client(container)
        user_a = await user_mapper.insert(
            MemberUserDO(
                mobile="13800300001",
                nickname="登出甲",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )
        user_b = await user_mapper.insert(
            MemberUserDO(
                mobile="13800300002",
                nickname="登出乙",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )

        http_app = FastAPI()
        registrations = {
            MemberAuthService: auth_service,
            AuthSecurityApi: auth_security,
            MemberAuthSettings: member_settings,
        }
        http_app.state.web_trusted_proxies = ()
        http_app.state.web_logging_owner = None
        http_app.state.application_context = SimpleNamespace(
            container=SimpleNamespace(get=lambda iface: registrations[iface])
        )
        http_app.state.protection = SimpleNamespace(
            rate_limiter=SimpleNamespace(
                acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
            )
        )
        http_app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
        http_app.include_router(app_member_auth_controller, prefix="/app-api/member")

        @http_app.exception_handler(SecurityException)
        async def handle_security(_, error: SecurityException):
            return JSONResponse(status_code=401, content={"code": error.error_code.code})

        async with AsyncClient(
            transport=ASGITransport(app=http_app), base_url="http://testserver"
        ) as client:
            # 1. 无效/不存在的 Bearer + 有效刷新 Cookie -> 刷新会话必须被撤销（后续不可续期）并清 Cookie
            async with workloads.scope("member.auth"):
                tok_a1 = await oauth2_api.issue_login_token(
                    user_a.id, UserTypeEnum.MEMBER.code, "member"
                )
            resp_unknown_bearer = await client.post(
                "/app-api/member/auth/logout",
                headers={
                    "Origin": "https://member.example.com",
                    "Authorization": f"Bearer {'Z' * 48}",
                    "Cookie": f"dushan_member_refresh={tok_a1.refresh_token}",
                },
            )
            assert resp_unknown_bearer.status_code == 200
            assert "dushan_member_refresh=" in resp_unknown_bearer.headers["set-cookie"]
            with pytest.raises(SecurityException) as after_unknown:
                await auth_service.refresh_token(tok_a1.refresh_token)
            assert after_unknown.value.error_code is SecurityErrorCodes.REVOKED

            # 2. 格式非法 Bearer + 有效刷新 Cookie -> 刷新会话同样被撤销
            async with workloads.scope("member.auth"):
                tok_a2 = await oauth2_api.issue_login_token(
                    user_a.id, UserTypeEnum.MEMBER.code, "member"
                )
            resp_malformed_bearer = await client.post(
                "/app-api/member/auth/logout",
                headers={
                    "Origin": "https://member.example.com",
                    "Authorization": "Bearer short",
                    "Cookie": f"dushan_member_refresh={tok_a2.refresh_token}",
                },
            )
            assert resp_malformed_bearer.status_code == 200
            with pytest.raises(SecurityException) as after_malformed:
                await auth_service.refresh_token(tok_a2.refresh_token)
            assert after_malformed.value.error_code is SecurityErrorCodes.REVOKED

            # 3. 跨主体冲突（甲的 Bearer + 乙的刷新 Cookie）-> 401，双方均不撤销且不清 Cookie
            async with workloads.scope("member.auth"):
                tok_a3 = await oauth2_api.issue_login_token(
                    user_a.id, UserTypeEnum.MEMBER.code, "member"
                )
                tok_b1 = await oauth2_api.issue_login_token(
                    user_b.id, UserTypeEnum.MEMBER.code, "member"
                )
            resp_mismatch = await client.post(
                "/app-api/member/auth/logout",
                headers={
                    "Origin": "https://member.example.com",
                    "Authorization": f"Bearer {tok_a3.access_token}",
                    "Cookie": f"dushan_member_refresh={tok_b1.refresh_token}",
                },
            )
            assert resp_mismatch.status_code == 401
            assert resp_mismatch.json()["code"] == SecurityErrorCodes.INVALID.code
            assert "set-cookie" not in resp_mismatch.headers
            # 甲与乙的会话均完整保留
            async with workloads.scope("member.auth"):
                assert (
                    await oauth2_api.check_access_token(tok_a3.access_token, domain="member")
                ).user_id == user_a.id
                assert (
                    await oauth2_api.check_access_token(tok_b1.access_token, domain="member")
                ).user_id == user_b.id

            # 3b. 同主体异会话族冲突（甲设备 1 的 Bearer + 甲设备 2 的刷新 Cookie）-> 401，两台设备均不撤销且不清 Cookie
            async with workloads.scope("member.auth"):
                tok_a4 = await oauth2_api.issue_login_token(
                    user_a.id, UserTypeEnum.MEMBER.code, "member"
                )
            resp_cross_family = await client.post(
                "/app-api/member/auth/logout",
                headers={
                    "Origin": "https://member.example.com",
                    "Authorization": f"Bearer {tok_a3.access_token}",
                    "Cookie": f"dushan_member_refresh={tok_a4.refresh_token}",
                },
            )
            assert resp_cross_family.status_code == 401
            assert resp_cross_family.json()["code"] == SecurityErrorCodes.INVALID.code
            assert "set-cookie" not in resp_cross_family.headers
            async with workloads.scope("member.auth"):
                assert (
                    await oauth2_api.check_access_token(tok_a3.access_token, domain="member")
                ).user_id == user_a.id
                assert (
                    await oauth2_api.check_access_token(tok_a4.access_token, domain="member")
                ).user_id == user_a.id
            rotated_a4 = await auth_service.refresh_token(tok_a4.refresh_token)
            assert rotated_a4.user_id == str(user_a.id)

            # 4. 同主体同族双凭据 -> 撤销成功且只写一条登出日志
            async with workloads.scope("member.auth"):
                before_logs = list(
                    (
                        await login_log_mapper.read(
                            select(LoginLogDO).where(
                                LoginLogDO.user_id == user_a.id,
                                LoginLogDO.log_type == LoginLogTypeEnum.LOGOUT_SELF.code,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            resp_same = await client.post(
                "/app-api/member/auth/logout",
                headers={
                    "Origin": "https://member.example.com",
                    "Authorization": f"Bearer {tok_a3.access_token}",
                    "Cookie": f"dushan_member_refresh={tok_a3.refresh_token}",
                },
            )
            assert resp_same.status_code == 200
            assert "dushan_member_refresh=" in resp_same.headers["set-cookie"]
            with pytest.raises(SecurityException):
                await auth_service.refresh_token(tok_a3.refresh_token)
            async with workloads.scope("member.auth"):
                after_logs = list(
                    (
                        await login_log_mapper.read(
                            select(LoginLogDO).where(
                                LoginLogDO.user_id == user_a.id,
                                LoginLogDO.log_type == LoginLogTypeEnum.LOGOUT_SELF.code,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            assert len(after_logs) == len(before_logs) + 1

            # 5. 对称校验：单边格式非法且另一边未命中任何有效会话时，两种组合均报 401 且不清 Cookie
            for headers in (
                {
                    "Origin": "https://member.example.com",
                    "Authorization": "Bearer short",
                    "Cookie": f"dushan_member_refresh={'Y' * 48}",
                },
                {
                    "Origin": "https://member.example.com",
                    "Authorization": f"Bearer {'Y' * 48}",
                    "Cookie": "dushan_member_refresh=short",
                },
            ):
                resp_invalid = await client.post("/app-api/member/auth/logout", headers=headers)
                assert resp_invalid.status_code == 401
                assert resp_invalid.json()["code"] == SecurityErrorCodes.INVALID.code
                assert "set-cookie" not in resp_invalid.headers


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_non_default_client_refresh_preserves_bound_client_and_rejects_mismatch(
    member_serialization_sqlite_app, monkeypatch
):
    """非默认会员客户端登录后的 Cookie 续期须沿用已验证刷新记录绑定的客户端，显式错客户端或空串必须拒绝。"""
    from fastapi.responses import JSONResponse

    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper
    from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import (
        OAuth2RefreshTokenMapper,
    )
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    runtime_app = member_serialization_sqlite_app
    application = runtime_app.state.application_context
    container = application.container
    with application.execution(), runtime_app.state.database.scope():
        original_request_context_current = RequestContext.current
        _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
        user_mapper = container.get(MemberUserMapper)
        client_mapper = container.get(OAuth2ClientMapper)
        refresh_mapper = container.get(OAuth2RefreshTokenMapper)
        auth_service = container.get(MemberAuthService)
        auth_security = container.get(AuthSecurityApi)
        member_settings = container.get(MemberAuthSettings)
        oauth2_api = container.get(OAuth2TokenApi)
        workloads = container.get(SystemWorkloadService)

        await _seed_member_oauth2_client(container)
        secondary_client_id = "member-secondary"
        secondary_client = await client_mapper.select_by_client_id(secondary_client_id)
        if secondary_client is None:
            secondary_client = await client_mapper.insert(
                OAuth2ClientDO(
                    client_id=secondary_client_id,
                    secret="member-secondary-secret",
                    name="会员第二客户端",
                    logo="https://example.test/logo2.png",
                    status=StatusEnum.ENABLE.code,
                    user_type=UserTypeEnum.MEMBER.code,
                    access_token_validity_seconds=1800,
                    refresh_token_validity_seconds=86400,
                    redirect_uris=["https://member.example.com/callback"],
                    authorized_grant_types=["password", "refresh_token"],
                    scopes=["user.read"],
                    auto_approve_scopes=[],
                    credential_revision=1,
                )
            )
        else:
            await client_mapper.update_by_id(
                OAuth2ClientDO(id=secondary_client.id, status=StatusEnum.ENABLE.code)
            )

        member = await user_mapper.insert(
            MemberUserDO(
                mobile="13800400001",
                nickname="多客户端会员",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip="127.0.0.1",
                register_terminal=20,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )

        http_app = FastAPI()
        registrations = {
            MemberAuthService: auth_service,
            AuthSecurityApi: auth_security,
            MemberAuthSettings: member_settings,
        }
        http_app.state.web_trusted_proxies = ()
        http_app.state.web_logging_owner = None
        http_app.state.application_context = SimpleNamespace(
            container=SimpleNamespace(get=lambda iface: registrations[iface])
        )
        http_app.state.protection = SimpleNamespace(
            rate_limiter=SimpleNamespace(
                acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
            )
        )
        http_app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
        http_app.include_router(app_member_auth_controller, prefix="/app-api/member")

        @http_app.exception_handler(SecurityException)
        async def handle_security(_, error: SecurityException):
            return JSONResponse(status_code=401, content={"code": error.error_code.code})

        async with workloads.scope("member.auth"):
            issued = await oauth2_api.issue_login_token(
                member.id, UserTypeEnum.MEMBER.code, secondary_client_id
            )

        with monkeypatch.context() as http_mp:
            http_mp.setattr(RequestContext, "current", original_request_context_current)
            async with AsyncClient(
                transport=ASGITransport(app=http_app), base_url="http://testserver"
            ) as client:
                # 1. HTTP 仅带刷新 Cookie 续期（不传 client_id）：必须沿用 member-secondary 并签发同客户端新令牌
                resp_refresh = await client.post(
                    "/app-api/member/auth/refresh-token",
                    headers={
                        "Origin": "https://member.example.com",
                        "Cookie": f"dushan_member_refresh={issued.refresh_token}",
                    },
                )
                assert resp_refresh.status_code == 200
                rotated_refresh = resp_refresh.cookies.get("dushan_member_refresh")
                assert rotated_refresh
                async with workloads.scope("member.auth"):
                    stored_refresh = await refresh_mapper.select_by_digest(
                        OpaqueToken.digest(rotated_refresh)
                    )
                assert stored_refresh is not None
                assert stored_refresh.client_id == secondary_client_id

        # 2. 显式传入错误 client_id 或空串/空白：必须拒绝，且不误消耗原刷新令牌
        with pytest.raises(SecurityException) as wrong_client:
            await auth_service.refresh_token(rotated_refresh, client_id="member")
        assert wrong_client.value.error_code is SecurityErrorCodes.INVALID

        for blank_client in ("", "   "):
            with pytest.raises(SecurityException) as blank_err:
                await auth_service.refresh_token(rotated_refresh, client_id=blank_client)
            assert blank_err.value.error_code is SecurityErrorCodes.INVALID

        # 3. 显式传匹配的 member-secondary 可正常轮换
        rotated_again = await auth_service.refresh_token(
            rotated_refresh, client_id=secondary_client_id
        )
        assert rotated_again.user_id == str(member.id)

        # 4. 原绑定客户端被停用后，禁止继续续期
        await client_mapper.update_by_id(
            OAuth2ClientDO(id=secondary_client.id, status=StatusEnum.DISABLE.code)
        )
        with pytest.raises(ServiceException):
            await auth_service.refresh_token(rotated_again.refresh_token)


@pytest.mark.unit
async def test_social_first_login_does_not_import_or_truncate_external_avatar(monkeypatch):
    """社交首次登录自动建档不导入未登记的外部头像，也不截断超长外部 URL。"""
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-social-avatar",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
                connection=SimpleNamespace(headers={"terminal": "20"}),
            )
        ),
    )

    inserted_users: list[MemberUserDO] = []
    next_id = {"value": 7000}

    async def insert_user(user: MemberUserDO) -> MemberUserDO:
        next_id["value"] += 1
        user.id = next_id["value"]
        inserted_users.append(user)
        return user

    service = MemberAuthServiceImpl()
    service.member_user_mapper = SimpleNamespace(insert=AsyncMock(side_effect=insert_user))
    service.member_identity_mapper = SimpleNamespace(insert=AsyncMock())
    service.member_segment_service = SimpleNamespace(
        invalidate_all_enabled_segments=AsyncMock(return_value=0)
    )
    service.social_user_api = SimpleNamespace(
        bind_authenticated_social_user=AsyncMock(return_value="oid")
    )
    create_member = MemberAuthServiceImpl._create_member_for_social_login.__wrapped__.__get__(
        service, MemberAuthServiceImpl
    )

    for raw_avatar in (
        "https://third-party.example.com/avatar.png",
        "https://third-party.example.com/" + ("a" * 600) + ".png",
    ):
        created = await create_member(
            SocialTypeEnum.WECHAT_MP.code,
            SocialUserRespDTO(
                openid=f"oid-{len(inserted_users)}",
                nickname="外链社交用户",
                avatar=raw_avatar,
                user_id=None,
            ),
            "code",
            "state",
            "127.0.0.1",
            20,
        )
        assert created.avatar is None


@pytest.mark.unit
def test_member_auth_real_db_helpers_repo_root_and_fk_ddl_closure():
    """真库辅助函数必须解析到真实仓库根目录，且测试建表集合在 MySQL/PostgreSQL 下外键闭环完整。"""
    import inspect

    from sqlalchemy.dialects import mysql, postgresql
    from sqlalchemy.schema import CreateTable

    tables = _member_auth_test_tables()
    table_names = {table.name for table in tables}
    missing_targets = sorted(
        {
            fk.column.table.name
            for table in tables
            for fk in table.foreign_keys
            if fk.column.table.name not in table_names
        }
    )
    assert missing_targets == [], f"测试建表集合缺少外键引用表：{missing_targets}"

    for dialect in (mysql.dialect(), postgresql.dialect()):
        for table in tables:
            ddl = str(CreateTable(table).compile(dialect=dialect))
            assert table.name in ddl

    mysql_params = inspect.signature(
        test_real_mysql_member_recovery_and_rebind_serialization
    ).parameters
    assert "member_database" in mysql_params, (
        "真 MySQL 用例须复用模块级 member_database，禁止在同会话重复获取实例独占锁"
    )
    mysql_source = inspect.getsource(test_real_mysql_member_recovery_and_rebind_serialization)
    assert "owned_mysql_database" not in mysql_source
    assert "snowflake_machine_id=" in mysql_source

    pg_source = inspect.getsource(test_real_postgresql_member_recovery_and_rebind_serialization)
    assert "parents[2]" not in pg_source, (
        "test_real_postgresql_member_recovery_and_rebind_serialization 误用 parents[2] 导致仓库根目录错位"
    )
    assert "REPO_ROOT" in pg_source or "parents[3]" in pg_source
    assert "snowflake_machine_id=" in pg_source


@pytest.mark.unit
async def test_update_user_mobile_uses_mobile_lock_order_matching_password_reset(monkeypatch):
    """已绑定手机的会员换绑须沿手机号二级索引到主键的顺序加锁，与找回密码保持同序防死锁。"""
    from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
        AppMemberUserUpdateMobileReqVO,
    )
    from module_member.service.user.member_user_service_impl import MemberUserServiceImpl

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                request_id="req-lock-order",
                user_agent="pytest-agent",
                require_client_ip=lambda: "127.0.0.1",
            )
        ),
    )

    bound_user = MemberUserDO(
        id=8101, mobile="13800810101", status=StatusEnum.ENABLE.code, credential_revision=1
    )
    unbound_user = MemberUserDO(
        id=8102, mobile=None, status=StatusEnum.ENABLE.code, credential_revision=1
    )
    users = {bound_user.id: bound_user, unbound_user.id: unbound_user}

    service = MemberUserServiceImpl()
    service.member_user_mapper = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=lambda uid: users.get(uid)),
        select_by_mobile=AsyncMock(return_value=None),
        select_by_mobile_for_update=AsyncMock(
            side_effect=lambda mobile: bound_user if mobile == bound_user.mobile else None
        ),
        select_by_id_for_update=AsyncMock(side_effect=lambda uid: users.get(uid)),
        update_by_id=AsyncMock(),
    )
    service.sms_code_api = SimpleNamespace(use_sms_code=AsyncMock())
    service.member_identity_service = SimpleNamespace(replace_user_identity=AsyncMock())
    service.member_segment_service = SimpleNamespace(invalidate_segments_by_fields=AsyncMock())
    update_mobile = MemberUserServiceImpl.update_user_mobile.__wrapped__.__get__(
        service, MemberUserServiceImpl
    )

    # 1. 已绑定原手机号：通过 select_by_mobile_for_update 加锁，不先按主键锁
    await update_mobile(
        bound_user.id,
        AppMemberUserUpdateMobileReqVO(mobile="13800810199", code="123456", old_code="654321"),
    )
    service.member_user_mapper.select_by_mobile_for_update.assert_awaited_once_with("13800810101")
    service.member_user_mapper.select_by_id_for_update.assert_not_awaited()

    # 2. 未绑定手机号（首次绑定）：直接走 select_by_id_for_update
    service.member_user_mapper.select_by_mobile_for_update.reset_mock()
    service.member_user_mapper.select_by_id_for_update.reset_mock()
    await update_mobile(
        unbound_user.id,
        AppMemberUserUpdateMobileReqVO(mobile="13800810299", code="123456"),
    )
    service.member_user_mapper.select_by_mobile_for_update.assert_not_awaited()
    service.member_user_mapper.select_by_id_for_update.assert_awaited_once_with(unbound_user.id)

    # 3. 探测与加锁间手机号已变更或易主：回退按主键行锁读取最新记录
    service.member_user_mapper.select_by_mobile_for_update = AsyncMock(return_value=None)
    service.member_user_mapper.select_by_id_for_update.reset_mock()
    await update_mobile(
        bound_user.id,
        AppMemberUserUpdateMobileReqVO(mobile="13800810188", code="123456", old_code="654321"),
    )
    service.member_user_mapper.select_by_mobile_for_update.assert_awaited_once_with("13800810101")
    service.member_user_mapper.select_by_id_for_update.assert_awaited_once_with(bound_user.id)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_real_mysql_member_serialization_reuses_module_database_and_seeded_client(
    tmp_path, monkeypatch
):
    """验证真 MySQL 串行化用例复用模块级 member_database 避免同会话锁冲突，且兼容种子激活后的 member 客户端。"""
    import asyncio
    import inspect

    from sqlalchemy import create_engine, insert

    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    params = inspect.signature(test_real_mysql_member_recovery_and_rebind_serialization).parameters
    assert "member_database" in params

    db_file = (tmp_path / "member_seeded_check.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    now = _utc_naive_now()
    try:
        MemberUserDO.metadata.create_all(sync_engine, tables=_member_auth_test_tables())
        with sync_engine.begin() as conn:
            conn.execute(
                insert(AuthorizationRevisionDO).values(
                    id=1, revision=1, create_time=now, update_time=now, deleted=False
                )
            )
            conn.execute(
                insert(OAuth2ClientDO).values(
                    id=10400000010001,
                    client_id="member",
                    secret="Activated-Member-Secret-1234567890!Aa",
                    name="渡山会员中心",
                    logo="http://localhost:48080/favicon.ico",
                    status=StatusEnum.ENABLE.code,
                    user_type=UserTypeEnum.MEMBER.code,
                    access_token_validity_seconds=1800,
                    refresh_token_validity_seconds=2592000,
                    redirect_uris=["http://localhost"],
                    authorized_grant_types=["password", "refresh_token"],
                    scopes=["member.read", "member.write"],
                    auto_approve_scopes=["member.read"],
                    authorities=[],
                    resource_ids=[],
                    credential_revision=1,
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
    finally:
        sync_engine.dispose()

    runtime_app = _build_member_serialization_app(
        tmp_path,
        db_url=f"sqlite+aiosqlite:///{db_file}",
        redis_port=None,
        enable_cache=False,
        snowflake_machine_id=967,
    )
    async with asyncio.timeout(60):
        async with runtime_app.router.lifespan_context(runtime_app):
            application = runtime_app.state.application_context
            container = application.container
            with application.execution(), runtime_app.state.database.scope():
                _install_offline_support_stubs(monkeypatch, container, enable_cache=False)
                await _seed_member_oauth2_client(container)
                from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper

                user = await container.get(MemberUserMapper).insert(
                    MemberUserDO(
                        mobile="13900088001",
                        nickname="种子兼容会员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        register_ip="127.0.0.1",
                        register_terminal=20,
                        point=0,
                        experience=0,
                        tag_ids=[],
                    )
                )
                workloads = container.get(SystemWorkloadService)
                oauth2_api = container.get(OAuth2TokenApi)
                async with workloads.scope("member.auth"):
                    tok = await oauth2_api.issue_login_token(
                        user.id, UserTypeEnum.MEMBER.code, "member"
                    )
                    checked = await oauth2_api.check_access_token(tok.access_token, domain="member")
                assert checked.user_id == user.id


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.parametrize(
    ("actor", "other_state"),
    [
        ("member", "active"),
        ("member", "refresh_only"),
        ("member", "expires_during_refresh"),
        ("admin", "active"),
        ("admin", "refresh_only"),
        ("admin", "expires_during_refresh"),
        ("admin", "access_only"),
    ],
)
async def test_real_mysql_kickout_waits_for_refresh_client_lock(
    member_app, member_database, monkeypatch, actor, other_state
):
    """会员批量退出和管理员单族强退都必须等待在途续期持有的客户端锁。"""
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    cross_expiry = other_state == "expires_during_refresh"
    _, db_name, connection = member_database
    application = member_app.state.application_context
    container = application.container
    request = Request({"type": "http", "headers": [(b"user-agent", b"DeskBase")]})
    with (
        application.execution(),
        member_app.state.database.scope(),
        RequestContext.bind(request, "kickout-race", "127.0.0.1"),
    ):
        cookie = container.get(MemberAuthSettings).refresh_cookie_name
        user = await container.get(MemberUserMapper).insert(
            MemberUserDO(
                nickname="并发续期",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                tag_ids=[],
            )
        )
        api = container.get(OAuth2TokenApi)
        async with container.get(SystemWorkloadService).scope("member.auth"):
            other = await api.issue_login_token(user.id, UserTypeEnum.MEMBER.code, "member")
            target = await api.check_access_token(other.access_token, domain="member")
            if cross_expiry:
                # 在对端仅剩刷新凭据时登录本机，跨秒避开 MySQL 的时间精度差异。
                deadline = other.refresh_expires_time.replace(tzinfo=timezone.utc)
                now = deadline - timedelta(seconds=2)
                assert other.expires_time < now.replace(tzinfo=None)
                clock = SimpleNamespace(now=lambda tz: now.astimezone(tz))
                for module in (
                    "module_system.service.oauth2.oauth2_token_service_impl",
                    "module_system.dal.cache.oauth2.oauth2_access_token_redis_dao",
                    "module_member.controller.app.auth.member_auth_cookies",
                ):
                    monkeypatch.setattr(f"{module}.datetime", clock)
            current = await api.issue_login_token(user.id, UserTypeEnum.MEMBER.code, "member")

    if other_state == "refresh_only":
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE system_oauth2_access_token SET revoked=1 WHERE token_digest=%s",
                (OpaqueToken.digest(other.access_token),),
            )
            assert cursor.rowcount == 1

    if other_state == "access_only":
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE system_oauth2_refresh_token SET revoked=1 WHERE token_digest=%s",
                (OpaqueToken.digest(other.refresh_token),),
            )
            assert cursor.rowcount == 1

    locked, resume = asyncio.Event(), asyncio.Event()
    issue = OAuth2TokenServiceImpl._issue

    async def pause_before_rotation(*args, **kwargs):
        locked.set()
        await resume.wait()
        return await issue(*args, **kwargs)

    async with (
        asyncio.timeout(30),
        AsyncClient(
            transport=ASGITransport(app=member_app), base_url="http://testserver"
        ) as client,
    ):
        if actor == "admin":
            credentials = member_app.state.test_credentials
            login = await client.post(
                "/admin-api/system/auth/login",
                json={
                    "username": credentials["admin_username"],
                    "password": credentials["admin_password"],
                },
            )
            assert login.json()["code"] == 0
            token = login.json()["data"]["accessToken"]
            path = "/admin-api/member/user/online-devices"
            params = {"id": str(user.id), "familyId": target.family_id}
        else:
            token = current.access_token
            path = "/app-api/member/user/online-devices/others"
            params = {}

        monkeypatch.setattr(OAuth2TokenServiceImpl, "_issue", pause_before_rotation)

        async def refresh(secret, expected_code):
            response = await client.post(
                "/app-api/member/auth/refresh-token",
                headers={"Origin": "http://testserver", "Cookie": f"{cookie}={secret}"},
            )
            assert response.json()["code"] == expected_code
            return response

        async def profile(token):
            response = await client.get(
                "/app-api/member/user/get", headers={"Authorization": f"Bearer {token}"}
            )
            return response.json()["code"]

        async with asyncio.TaskGroup() as group:
            # 仅访问令牌有效时，改由同一客户端的另一族续期持锁。
            rotating = current if other_state == "access_only" else other
            rotation = group.create_task(refresh(rotating.refresh_token, 0))
            await locked.wait()
            if cross_expiry:
                now = deadline + timedelta(seconds=2)
            kickout = group.create_task(
                client.delete(path, params=params, headers={"Authorization": f"Bearer {token}"})
            )
            # 用独立连接观察真实行锁，不能用睡眠猜测撤销已开始。
            with connection.cursor() as cursor:
                while True:
                    assert not kickout.done()
                    cursor.execute(
                        "SELECT OBJECT_NAME FROM performance_schema.data_locks "
                        "WHERE OBJECT_SCHEMA=%s AND LOCK_STATUS='WAITING' AND LOCK_TYPE='RECORD'",
                        (db_name,),
                    )
                    waiting = cursor.fetchone()
                    if waiting:
                        assert waiting[0] == "system_oauth2_client"
                        break
                    await asyncio.sleep(0.02)
            resume.set()

        rotated = rotation.result()
        assert kickout.result().json()["code"] == 0
        assert kickout.result().json()["data"] is True
        new_access = rotated.json()["data"]["accessToken"]
        # 跨过截止时间时 Max-Age 为 0，直接从响应头取新值，避免 Cookie 容器丢弃。
        issued = SimpleCookie()
        issued.load(rotated.headers["set-cookie"])
        new_refresh = issued[cookie].value
        assert new_refresh != rotating.refresh_token
        if other_state == "access_only":
            assert await profile(other.access_token) == SecurityErrorCodes.REVOKED.code
            assert await profile(new_access) == 0
            await refresh(new_refresh, 0)
            return

        # 先验证新令牌，重放旧刷新令牌本身也会吊销整族。
        assert await profile(new_access) == SecurityErrorCodes.REVOKED.code
        await refresh(new_refresh, SecurityErrorCodes.REVOKED.code)
        assert await profile(other.access_token) == SecurityErrorCodes.REVOKED.code
        await refresh(other.refresh_token, SecurityErrorCodes.REVOKED.code)
        assert await profile(current.access_token) == 0
        await refresh(current.refresh_token, 0)


@pytest.mark.asyncio(loop_scope="module")
async def test_real_mysql_user_deletion_waits_for_kickout_client_lock(
    member_app, member_database, monkeypatch
):
    """踢出锁住轮换后的刷新行 R1 时，注销的全量撤销必须先等客户端锁。"""
    from framework.starter_job.public import JobContext, JobTriggerKind
    from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
    from module_member.job.member_user_delete_job import (
        MemberUserDeleteJob,
        MemberUserDeleteParameters,
    )
    from module_system.api.oauth2.oauth2_session_api import OAuth2SessionApi
    from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    _, db_name, connection = member_database
    application = member_app.state.application_context
    container = application.container
    database = member_app.state.database
    now = datetime.now(timezone.utc)
    request = Request({"type": "http", "headers": [(b"user-agent", b"DeskBase")]})
    with (
        application.execution(),
        database.scope(),
        RequestContext.bind(request, "delete-kickout", "127.0.0.1"),
    ):
        users = container.get(MemberUserMapper)
        user = await users.insert(
            MemberUserDO(
                nickname="并发注销",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                tag_ids=[],
            )
        )
        tokens = container.get(OAuth2TokenApi)
        async with container.get(SystemWorkloadService).scope("member.auth"):
            first = await tokens.issue_login_token(user.id, UserTypeEnum.MEMBER.code, "member")
            # 留另一族，验证注销确实完成了全量撤销。
            await tokens.issue_login_token(user.id, UserTypeEnum.MEMBER.code, "member")
        rotated = await tokens.refresh_access_token(first.refresh_token, "member", domain="member")
        target = await tokens.check_access_token(rotated.access_token, domain="member")
        await users.update_by_id(
            MemberUserDO(
                id=user.id, deletion_requested_at=now.replace(tzinfo=None) - timedelta(days=8)
            )
        )

    locked, resume = asyncio.Event(), asyncio.Event()
    revoke_family = OAuth2TokenServiceImpl._revoke_family

    async def pause_before_family_update(self, family_id):
        locked.set()
        await resume.wait()
        await revoke_family(self, family_id)

    async def kickout():
        with application.execution(), database.scope():
            await container.get(OAuth2SessionApi).revoke_user_session(
                user.id, UserTypeEnum.MEMBER, target.family_id
            )

    async def delete_member():
        with application.execution(), database.scope():
            async with container.get(SystemWorkloadService).scope("member.user.delete"):
                return await container.get(MemberUserDeleteJob).execute(
                    MemberUserDeleteParameters(),
                    JobContext(
                        job_id="1",
                        handler_key="member.user.delete",
                        request_id="delete-kickout",
                        attempt=1,
                        trigger=JobTriggerKind.SCHEDULED,
                        scheduled_at=now,
                    ),
                )

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, consumed_time FROM system_oauth2_refresh_token "
            "WHERE family_id=%s AND revoked=0 ORDER BY consumed_time IS NULL",
            (target.family_id,),
        )
        (_, consumed), (r1, pending) = cursor.fetchall()
        assert consumed is not None and pending is None

        async with asyncio.timeout(30), asyncio.TaskGroup() as group:
            with monkeypatch.context() as patch:
                patch.setattr(OAuth2TokenServiceImpl, "_revoke_family", pause_before_family_update)
                group.create_task(kickout())
                await locked.wait()

            # 从独立连接确认踢出持有 R1，再只观察由该事务阻塞的记录锁。
            cursor.execute(
                "SELECT ENGINE_TRANSACTION_ID FROM performance_schema.data_locks "
                "WHERE OBJECT_SCHEMA=%s AND OBJECT_NAME='system_oauth2_refresh_token' "
                "AND INDEX_NAME='PRIMARY' AND LOCK_STATUS='GRANTED' AND LOCK_DATA=%s",
                (db_name, str(r1)),
            )
            (blocker,) = cursor.fetchone()
            deletion = group.create_task(delete_member())
            while True:
                assert not deletion.done(), deletion.result()
                cursor.execute(
                    "SELECT l.OBJECT_NAME FROM performance_schema.data_lock_waits w "
                    "JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID "
                    "WHERE w.BLOCKING_ENGINE_TRANSACTION_ID=%s AND l.LOCK_TYPE='RECORD'",
                    (blocker,),
                )
                waiting = cursor.fetchone()
                if waiting:
                    assert waiting[0] == "system_oauth2_client"
                    break
                await asyncio.sleep(0.02)
            resume.set()

        assert deletion.result() == "注销会员 1 人，失败 0 人"
        for table in ("system_oauth2_refresh_token", "system_oauth2_access_token"):
            cursor.execute(
                f"SELECT COUNT(*), SUM(revoked) FROM {table} WHERE user_id=%s AND user_type=%s",
                (user.id, UserTypeEnum.MEMBER.code),
            )
            assert cursor.fetchone() == (3, 3)


@pytest.mark.asyncio
async def test_real_mysql_member_recovery_and_rebind_serialization(
    member_database, tmp_path, monkeypatch
):
    """真 MySQL + 真 Redis 并发验证：复用模块测试库校验交错两人换绑、验证后重绑、旧证明重用、双请求与非目标零写。"""
    import asyncio

    resources, db_name, _connection = member_database
    runtime_app = _build_member_serialization_app(
        tmp_path,
        db_url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4",
        redis_port=resources["redis_port"],
        enable_cache=True,
        snowflake_machine_id=965,
    )
    bind_application_database(runtime_app, owned_mysql_checkout(resources, db_name))
    async with asyncio.timeout(120):
        async with runtime_app.router.lifespan_context(runtime_app):
            application = runtime_app.state.application_context
            container = application.container
            with application.execution(), runtime_app.state.database.scope():
                sent_codes = _install_offline_support_stubs(
                    monkeypatch, container, enable_cache=True
                )
                await _run_member_recovery_and_rebind_serialization_suite(
                    container, sent_codes, run_true_concurrent_db_races=True
                )


@pytest.mark.asyncio
async def test_real_postgresql_member_recovery_and_rebind_serialization(tmp_path, monkeypatch):
    """真 PostgreSQL 并发验证：隔离 Schema 内验证交错两人换绑、验证后重绑、旧证明重用与双请求。"""
    import os

    from fixtures.resource_ownership import (
        ExclusiveResourceLock,
        build_isolated_database_name,
        load_multidb_targets,
    )

    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS（含 postgresql 目标）")

    targets = load_multidb_targets(
        os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=REPO_ROOT
    )
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单未包含 postgresql 目标")

    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "member-auth-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_recovery_rebind_serialization:postgresql",
    )
    tables = _member_auth_test_tables()
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        runtime_app = _build_member_serialization_app(
            tmp_path,
            db_url=target["url"],
            redis_port=None,
            enable_cache=False,
            snowflake_machine_id=966,
        )
        bind_application_database(runtime_app, checkout)
        import asyncio

        async with asyncio.timeout(120):
            async with runtime_app.router.lifespan_context(runtime_app):
                application = runtime_app.state.application_context
                container = application.container
                with application.execution(), runtime_app.state.database.scope():
                    sent_codes = _install_offline_support_stubs(
                        monkeypatch, container, enable_cache=False
                    )
                    await _run_member_recovery_and_rebind_serialization_suite(
                        container, sent_codes, run_true_concurrent_db_races=True
                    )
