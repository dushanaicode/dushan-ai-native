from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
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
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_postgres_schema, verified_lifespan
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    build_isolated_database_name,
    load_multidb_targets,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page.config.page_settings import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.controller.app.social.app_social_user_controller import (
    app_social_user_controller,
)
from module_member.controller.app.social.vo.app_social_user_bind_req_vo import (
    AppSocialUserBindReqVO,
)
from module_member.controller.app.social.vo.app_social_user_unbind_req_vo import (
    AppSocialUserUnbindReqVO,
)
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.identity.bo.member_identity_bind_bo import MemberIdentityBindBO
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.identity.member_identity_service_impl import MemberIdentityServiceImpl
from module_member.service.social.member_social_user_service import MemberSocialUserService
from module_member.service.social.member_social_user_service_impl import (
    MemberSocialUserServiceImpl,
)
from module_member.spi.auth.member_request_access_exemption_provider import (
    MemberRequestAccessExemptionProvider,
)
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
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
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def social_sqlite_runtime(tmp_path_factory):
    """启动含真实 DI 和 Database 的内存 SQLite 运行时。"""
    tmp_path = tmp_path_factory.mktemp("member-social-sqlite")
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
        snowflake_machine_id=925,
        sources=[
            dict(
                name="primary",
                url="sqlite+aiosqlite:///:memory:",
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
    models["ip"].update(enabled=False)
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
            "数据库资源",
        }
    )
    app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    async with app.router.lifespan_context(app):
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
                            ],
                        )
                    )
            finally:
                entry.release()
            yield app, container


def _build_social_http_app(
    *,
    runtime_app: FastAPI,
    member1_id: int,
    member2_id: int,
):
    """装配 App 端社交绑定控制器的真实路由与双域安全测试应用。"""
    admin_token = "A" * 40
    member1_token = "M" * 40
    member2_token = "N" * 40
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
            admin_token, 1001, UserTypeEnum.ADMIN.code, 9401
        ),
        ("member", OpaqueToken.digest(member1_token)): _facts(
            member1_token, member1_id, UserTypeEnum.MEMBER.code, 9402
        ),
        ("member", OpaqueToken.digest(member2_token)): _facts(
            member2_token, member2_id, UserTypeEnum.MEMBER.code, 9403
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
    permission_service._roles = AsyncMock(return_value=[])
    permission_service.access_policy = SimpleNamespace(
        is_owner=lambda uid: False, is_delegatable_menu=lambda menu: False
    )
    permission_service.menus = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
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

    @app.middleware("http")
    async def bind_execution(request: Request, call_next):
        with application.execution():
            return await call_next(request)

    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

    async def start() -> tuple[FastAPI, str, str, str]:
        await security.open(
            request_access=request_access,
        )
        access_guard = SecurityAccess(
            public_contexts=None, service=security, request_access=request_access
        )
        app_mount = APIRouter(prefix="/app-api/member")
        app_mount.include_router(app_social_user_controller)
        registrar = RouteRegistrar(app, access_provider=access_guard)
        registrar.policy_validator = access_guard.validate_policy
        registrar.include(RouterRegistration(router=app_mount))
        registrar.seal()
        return app, admin_token, member1_token, member2_token

    return SimpleNamespace(start=start, close=security.close)


@pytest.mark.unit
def test_member_social_route_policies_and_skip_wxa_rulings():
    """验证总管裁定 6：仅开放浏览器社交绑定 3 个接口，跳过小程序接口，均为会员 L4 鉴权。"""
    public_contexts = SystemPublicRequestContextProvider()
    access_guard = SecurityAccess(
        public_contexts=public_contexts,
        service=SimpleNamespace(validate_policy=lambda *_: None),
    )
    probe = FastAPI()
    app_mount = APIRouter(prefix="/app-api/member")
    app_mount.include_router(app_social_user_controller)
    registrar = RouteRegistrar(probe, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    registrar.include(RouterRegistration(router=app_mount))
    registrar.seal()

    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/app-api/member/social-user"):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

    expected_policy = RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    assert set(policies) == {
        ("POST", "/app-api/member/social-user/bind"),
        ("DELETE", "/app-api/member/social-user/unbind"),
        ("GET", "/app-api/member/social-user/get"),
    }
    assert ("POST", "/app-api/member/social-user/wxa-qrcode") not in policies
    assert ("GET", "/app-api/member/social-user/get-subscribe-template-list") not in policies
    for key, policy in policies.items():
        assert policy == expected_policy, f"路由 {key} 策略不匹配"


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_social_bind_unbind_get_empty_and_cross_domain_isolation(
    monkeypatch, social_sqlite_runtime
):
    """验证社交绑定/解绑同步维护 member_identity、未绑定合法空态与管理员跨域 401。"""
    runtime_app, container = social_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    identity_service = container.get(MemberIdentityService)
    social_api = container.get(SocialUserApi)

    member1 = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138000",
            nickname="社交甲",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )
    member2 = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138001",
            nickname="社交乙",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )

    # 内存模拟 SocialUserApi 行为，验证真实业务编排与 member_identity 同步
    bindings: dict[tuple[int, int], SocialUserRespDTO] = {}

    async def fake_bind(req_dto):
        assert req_dto.user_type == UserTypeEnum.MEMBER.code
        openid = f"openid-{req_dto.type}-{req_dto.code}"
        bindings[(req_dto.user_id, req_dto.type)] = SocialUserRespDTO(
            openid=openid,
            nickname=f"社交昵称-{req_dto.code}",
            avatar="https://example.com/social.png",
            user_id=req_dto.user_id,
        )
        return openid

    async def fake_unbind(req_dto):
        assert req_dto.user_type == UserTypeEnum.MEMBER.code
        bindings.pop((req_dto.user_id, req_dto.social_type), None)

    async def fake_get(user_type: int, user_id: int, social_type: int):
        assert user_type == UserTypeEnum.MEMBER.code
        return bindings.get((user_id, social_type))

    bind_mock = AsyncMock(side_effect=fake_bind)
    unbind_mock = AsyncMock(side_effect=fake_unbind)
    get_mock = AsyncMock(side_effect=fake_get)
    monkeypatch.setattr(social_api, "bind_social_user", bind_mock)
    monkeypatch.setattr(social_api, "unbind_social_user", unbind_mock)
    monkeypatch.setattr(social_api, "get_social_user_by_user_id", get_mock)

    harness = _build_social_http_app(
        runtime_app=runtime_app,
        member1_id=member1.id,
        member2_id=member2.id,
    )
    app, admin_token, member1_token, member2_token = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. 管理员令牌访问 App 端社交接口被拒 401
            assert (
                await client.get(
                    f"/app-api/member/social-user/get?type={SocialTypeEnum.WECHAT_MP.code}",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).status_code == 401

            # 2. 未绑定返回合法空态 data=None（裁定 4）
            empty_resp = await client.get(
                f"/app-api/member/social-user/get?type={SocialTypeEnum.WECHAT_MP.code}",
                headers={"Authorization": f"Bearer {member1_token}"},
            )
            assert empty_resp.status_code == 200
            assert empty_resp.json()["code"] == 0
            assert empty_resp.json()["data"] is None

            # 3. 非法社交类型返回 422
            bad_type = await client.get(
                "/app-api/member/social-user/get?type=999",
                headers={"Authorization": f"Bearer {member1_token}"},
            )
            assert bad_type.status_code == 422

            # 4. 绑定微信公众号（WECHAT）与微信开放平台（WECHAT）与 GitHub（SOCIAL）共存
            bind_mp = await client.post(
                "/app-api/member/social-user/bind",
                headers={"Authorization": f"Bearer {member1_token}"},
                json={
                    "type": SocialTypeEnum.WECHAT_MP.code,
                    "code": "mp1",
                    "state": "state-1",
                },
            )
            assert bind_mp.status_code == 200
            assert bind_mp.json()["data"] == f"openid-{SocialTypeEnum.WECHAT_MP.code}-mp1"

            bind_open = await client.post(
                "/app-api/member/social-user/bind",
                headers={"Authorization": f"Bearer {member1_token}"},
                json={
                    "type": SocialTypeEnum.WECHAT_OPEN.code,
                    "code": "open1",
                    "state": "state-2",
                },
            )
            assert bind_open.status_code == 200

            bind_gh = await client.post(
                "/app-api/member/social-user/bind",
                headers={"Authorization": f"Bearer {member1_token}"},
                json={
                    "type": SocialTypeEnum.GITHUB.code,
                    "code": "gh1",
                    "state": "state-3",
                },
            )
            assert bind_gh.status_code == 200

            # 5. 同渠道换绑微信公众号：旧 31 凭证被软删，32 与 53 凭证不受影响
            rebind_mp = await client.post(
                "/app-api/member/social-user/bind",
                headers={"Authorization": f"Bearer {member1_token}"},
                json={
                    "type": SocialTypeEnum.WECHAT_MP.code,
                    "code": "mp2",
                    "state": "state-4",
                },
            )
            assert rebind_mp.status_code == 200
            new_mp_openid = rebind_mp.json()["data"]
            assert new_mp_openid == f"openid-{SocialTypeEnum.WECHAT_MP.code}-mp2"

            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=f"{SocialTypeEnum.WECHAT_MP.code}:openid-{SocialTypeEnum.WECHAT_MP.code}-mp1",
                    )
                )
                is None
            )
            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=f"{SocialTypeEnum.WECHAT_MP.code}:{new_mp_openid}",
                    )
                )
                == member1.id
            )
            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=f"{SocialTypeEnum.WECHAT_OPEN.code}:openid-{SocialTypeEnum.WECHAT_OPEN.code}-open1",
                    )
                )
                == member1.id
            )
            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.SOCIAL.code,
                        identifier=f"{SocialTypeEnum.GITHUB.code}:openid-{SocialTypeEnum.GITHUB.code}-gh1",
                    )
                )
                == member1.id
            )

            # 6. 查询已绑定信息返回 openid / nickname / avatar
            got = await client.get(
                f"/app-api/member/social-user/get?type={SocialTypeEnum.WECHAT_MP.code}",
                headers={"Authorization": f"Bearer {member1_token}"},
            )
            assert got.status_code == 200
            assert got.json()["data"] == {
                "openid": new_mp_openid,
                "nickname": "社交昵称-mp2",
                "avatar": "https://example.com/social.png",
            }

            # 7. 解绑后同步软删 member_identity，允许另一会员重新绑定同一 openid
            unbind_resp = await client.request(
                "DELETE",
                "/app-api/member/social-user/unbind",
                headers={"Authorization": f"Bearer {member1_token}"},
                json={"type": SocialTypeEnum.WECHAT_MP.code, "openid": new_mp_openid},
            )
            assert unbind_resp.status_code == 200
            assert unbind_resp.json()["data"] is True

            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=f"{SocialTypeEnum.WECHAT_MP.code}:{new_mp_openid}",
                    )
                )
                is None
            )

            rebind_by_m2 = await client.post(
                "/app-api/member/social-user/bind",
                headers={"Authorization": f"Bearer {member2_token}"},
                json={
                    "type": SocialTypeEnum.WECHAT_MP.code,
                    "code": "mp2",
                    "state": "state-5",
                },
            )
            assert rebind_by_m2.status_code == 200
            assert (
                await identity_service.get_user_id_by_identity(
                    MemberIdentityQueryBO(
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=f"{SocialTypeEnum.WECHAT_MP.code}:{new_mp_openid}",
                    )
                )
                == member2.id
            )
    finally:
        await harness.close()


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_unbind_social_user_rejects_authoritative_mismatch_and_local_identity_gap(
    monkeypatch, social_sqlite_runtime
):
    """解绑前必须核对权威绑定与本地身份归属，缺失本地身份或归属不一致时拒绝且不单边解绑。"""
    _, container = social_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    identity_service = container.get(MemberIdentityService)
    social_service = container.get(MemberSocialUserService)
    social_api = container.get(SocialUserApi)

    owner = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138981",
            nickname="解绑校验甲",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )
    other = await user_mapper.insert(
        MemberUserDO(
            mobile="13800138982",
            nickname="解绑校验乙",
            status=StatusEnum.ENABLE.code,
            credential_revision=1,
            tag_ids=[],
        )
    )

    unbind_mock = AsyncMock()
    monkeypatch.setattr(social_api, "unbind_social_user", unbind_mock)

    # 1. 权威绑定缺失或 openid 不一致 -> 报 SOCIAL_USER_NOT_FOUND，不调解绑
    monkeypatch.setattr(social_api, "get_social_user_by_user_id", AsyncMock(return_value=None))
    with pytest.raises(ServiceException) as not_found_err:
        await social_service.unbind_social_user(
            owner.id,
            AppSocialUserUnbindReqVO(type=SocialTypeEnum.WECHAT_MP.code, openid="oid-missing"),
        )
    assert not_found_err.value.error_code is SystemErrorCodeConstants.SOCIAL_USER_NOT_FOUND
    unbind_mock.assert_not_awaited()

    monkeypatch.setattr(
        social_api,
        "get_social_user_by_user_id",
        AsyncMock(
            return_value=SocialUserRespDTO(
                openid="oid-actual",
                nickname="甲",
                avatar=None,
                user_id=owner.id,
            )
        ),
    )
    with pytest.raises(ServiceException) as mismatch_oid_err:
        await social_service.unbind_social_user(
            owner.id,
            AppSocialUserUnbindReqVO(type=SocialTypeEnum.WECHAT_MP.code, openid="oid-wrong"),
        )
    assert mismatch_oid_err.value.error_code is SystemErrorCodeConstants.SOCIAL_USER_NOT_FOUND
    unbind_mock.assert_not_awaited()

    # 2. 权威绑定存在但本地 member_identity 缺失 -> 报 CONFLICT，不得单边调用外部解绑成功
    with pytest.raises(ServiceException) as missing_local_err:
        await social_service.unbind_social_user(
            owner.id,
            AppSocialUserUnbindReqVO(type=SocialTypeEnum.WECHAT_MP.code, openid="oid-actual"),
        )
    assert missing_local_err.value.error_code is GlobalErrorCodeConstants.CONFLICT
    unbind_mock.assert_not_awaited()

    # 3. 权威绑定存在但本地 member_identity 归属他人 -> 报 IDENTITY_USER_MISMATCH，不得单边解绑
    await identity_service.bind_identity(
        MemberIdentityBindBO(
            user_id=other.id,
            identity_type=MemberIdentityTypeEnum.WECHAT.code,
            identifier=f"{SocialTypeEnum.WECHAT_MP.code}:oid-actual",
            verified=True,
        )
    )
    with pytest.raises(ServiceException) as foreign_local_err:
        await social_service.unbind_social_user(
            owner.id,
            AppSocialUserUnbindReqVO(type=SocialTypeEnum.WECHAT_MP.code, openid="oid-actual"),
        )
    assert foreign_local_err.value.error_code is ErrorCodeConstants.IDENTITY_USER_MISMATCH
    unbind_mock.assert_not_awaited()
    assert (
        await identity_service.get_user_id_by_identity(
            MemberIdentityQueryBO(
                identity_type=MemberIdentityTypeEnum.WECHAT.code,
                identifier=f"{SocialTypeEnum.WECHAT_MP.code}:oid-actual",
            )
        )
        == other.id
    )


@asynccontextmanager
async def _wire_identity_env_for_url(url: str, monkeypatch, *, checkout):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("identity_env_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    user_mapper = MemberUserMapper()
    user_mapper.session_provider = database
    user_mapper.paginator = paginator

    identity_mapper = MemberIdentityMapper()
    identity_mapper.session_provider = database
    identity_mapper.paginator = paginator

    identity_service = MemberIdentityServiceImpl()
    identity_service.member_identity_mapper = identity_mapper
    identity_service.member_user_mapper = user_mapper

    social_user_api = SimpleNamespace(
        bind_social_user=AsyncMock(return_value="oid-race-pg"),
        get_social_user_by_user_id=AsyncMock(return_value=None),
        unbind_social_user=AsyncMock(),
    )
    social_service = MemberSocialUserServiceImpl()
    social_service.member_user_mapper = user_mapper
    social_service.member_identity_service = identity_service
    social_service.social_user_api = social_user_api

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="identity-savepoint-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        if url.startswith("sqlite"):
            for entry in database._registry.entries.values():

                @event.listens_for(entry.engine.sync_engine, "connect")
                def _fk_on(dbapi_conn, _):
                    cursor = dbapi_conn.cursor()
                    cursor.execute("PRAGMA foreign_keys=ON")
                    cursor.close()

        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            identity_mapper=identity_mapper,
            identity_service=identity_service,
            social_service=social_service,
            social_user_api=social_user_api,
            execution=execution,
        )


@pytest.mark.unit
async def test_identity_unique_violation_inside_outer_transaction_uses_savepoint(
    tmp_path, monkeypatch
):
    """外层事务内触发身份唯一冲突须通过保存点回滚，不污染外层事务帧且同用户可正常提交、跨用户报业务冲突。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'identity_sp.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(MemberUserDO.__table__.create)
            await conn.run_sync(MemberIdentityDO.__table__.create)
    finally:
        await schema.dispose()

    async with _wire_identity_env_for_url(url, monkeypatch, checkout=None) as env:
        with env.execution():
            owner = await env.user_mapper.insert(
                MemberUserDO(nickname="保存点甲", point=0, experience=0, tag_ids=[])
            )
            other = await env.user_mapper.insert(
                MemberUserDO(nickname="保存点乙", point=0, experience=0, tag_ids=[])
            )
            identifier = f"{SocialTypeEnum.WECHAT_MP.code}:oid-sp-1"
            await env.identity_service.bind_identity(
                MemberIdentityBindBO(
                    user_id=owner.id,
                    identity_type=MemberIdentityTypeEnum.WECHAT.code,
                    identifier=identifier,
                    verified=True,
                )
            )

        # 模拟外层事务内首查未命中、落库撞唯一约束的竞态：
        # 1) 同用户并发重复绑定：保存点回滚后外层事务帧不得被标 rollback_only，锁定复查后正常提交
        orig_select = env.identity_mapper.select_by_type_and_identifier
        orig_select_for_update = env.identity_mapper.select_by_type_and_identifier_for_update
        for_update_checked = {"count": 0}

        async def _assert_healthy_for_update(identity_type: int, ident: str):
            frame = env.database._transactions.current()
            assert frame is not None and frame.rollback_only is False
            for_update_checked["count"] += 1
            return await orig_select_for_update(identity_type, ident)

        monkeypatch.setattr(
            env.identity_mapper,
            "select_by_type_and_identifier_for_update",
            _assert_healthy_for_update,
        )
        miss_once = {"done": False}

        async def _miss_first_select(identity_type: int, ident: str):
            if not miss_once["done"]:
                miss_once["done"] = True
                return None
            return await orig_select(identity_type, ident)

        monkeypatch.setattr(
            env.identity_mapper, "select_by_type_and_identifier", _miss_first_select
        )
        with env.execution():
            async with env.database.transaction():
                recovered = await env.identity_service.bind_identity(
                    MemberIdentityBindBO(
                        user_id=owner.id,
                        identity_type=MemberIdentityTypeEnum.WECHAT.code,
                        identifier=identifier,
                        verified=True,
                        extra={"source": "retry"},
                    )
                )
                frame = env.database._transactions.current()
                assert frame is not None and frame.rollback_only is False
                assert recovered.user_id == owner.id
        assert for_update_checked["count"] == 1

        # 2) 外层 @transactional（bind_social_user -> replace_user_identity）跨用户撞唯一约束：
        #    保存点回滚后事务仍健康（非 rollback_only，避免 PG 25P02），锁定复查后准确抛出 IDENTITY_ALREADY_BOUND
        env.social_user_api.bind_social_user = AsyncMock(return_value="oid-sp-1")
        miss_count = {"n": 0}

        async def _miss_replace_selects(identity_type: int, ident: str):
            # replace_user_identity 与 _bind_identity_in_tx 均会先做普通查，模拟并发双未命中直到保存点插库撞约束
            if miss_count["n"] < 2:
                miss_count["n"] += 1
                return None
            return await orig_select(identity_type, ident)

        monkeypatch.setattr(
            env.identity_mapper, "select_by_type_and_identifier", _miss_replace_selects
        )
        with env.execution():
            with pytest.raises(ServiceException) as conflict_err:
                await env.social_service.bind_social_user(
                    other.id,
                    AppSocialUserBindReqVO(
                        type=SocialTypeEnum.WECHAT_MP.code,
                        code="wx-code-conflict",
                        state="wx-state-conflict",
                    ),
                )
            assert conflict_err.value.error_code is ErrorCodeConstants.IDENTITY_ALREADY_BOUND
        assert for_update_checked["count"] == 2


@pytest.mark.asyncio
async def test_real_postgresql_identity_unique_violation_inside_outer_tx_returns_business_error(
    monkeypatch,
):
    """真 PostgreSQL 验证外层事务内身份唯一冲突走保存点恢复，不报 25P02，跨用户报 IDENTITY_ALREADY_BOUND、同用户可提交。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_id_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_identity_savepoint:postgresql",
    )
    tables = [MemberUserDO.__table__, MemberIdentityDO.__table__]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_identity_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            with env.execution():
                user_a = await env.user_mapper.insert(
                    MemberUserDO(nickname="PG身份甲", point=0, experience=0, tag_ids=[])
                )
                user_b = await env.user_mapper.insert(
                    MemberUserDO(nickname="PG身份乙", point=0, experience=0, tag_ids=[])
                )

            # 1) 真并发跨用户 bind_social_user 绑定同一 openid：一个成功，另一个在外层事务中命中保存点并稳定报 IDENTITY_ALREADY_BOUND（非 25P02）
            env.social_user_api.bind_social_user = AsyncMock(return_value="oid-pg-race")

            async def _bind(uid: int) -> str:
                with env.execution():
                    try:
                        await env.social_service.bind_social_user(
                            uid,
                            AppSocialUserBindReqVO(
                                type=SocialTypeEnum.WECHAT_MP.code,
                                code="c",
                                state="s",
                            ),
                        )
                        return "ok"
                    except ServiceException as exc:
                        assert exc.error_code is ErrorCodeConstants.IDENTITY_ALREADY_BOUND
                        return "conflict"

            outcomes = await asyncio.wait_for(
                asyncio.gather(_bind(user_a.id), _bind(user_b.id)),
                timeout=15.0,
            )
            assert sorted(outcomes) == ["conflict", "ok"]

            # 2) 外层事务内同用户首查未命中而撞唯一约束：保存点回滚后外层事务仍可正常查询并提交
            winner_id = user_a.id if outcomes[0] == "ok" else user_b.id
            orig_select = env.identity_mapper.select_by_type_and_identifier
            skipped = {"done": False}

            async def _skip_once(identity_type: int, ident: str):
                if not skipped["done"]:
                    skipped["done"] = True
                    return None
                return await orig_select(identity_type, ident)

            monkeypatch.setattr(env.identity_mapper, "select_by_type_and_identifier", _skip_once)
            with env.execution():
                async with env.database.transaction():
                    rec = await env.identity_service.bind_identity(
                        MemberIdentityBindBO(
                            user_id=winner_id,
                            identity_type=MemberIdentityTypeEnum.WECHAT.code,
                            identifier=f"{SocialTypeEnum.WECHAT_MP.code}:oid-pg-race",
                            verified=True,
                            extra={"recovered": True},
                        )
                    )
                    assert rec.user_id == winner_id
