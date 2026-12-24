from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.model.base import Base
from framework.starter_database.public import SessionProvider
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
from framework.starter_web.public import RequestContext, RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_service import FileService
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.tag.vo.member_user_tag_update_req_vo import (
    MemberUserTagUpdateReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
    AppMemberUserUpdateMobileReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.definitions.enums.tag.member_tag_action_enum import MemberTagActionEnum
from module_member.router import routers as member_routers
from module_member.service.config.member_config_service import MemberConfigService
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service import MemberPointAccountService
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.user.member_user_service import MemberUserService
from module_member.spi.auth.member_request_access_exemption_provider import (
    MemberRequestAccessExemptionProvider,
)
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.config.system_settings import SystemSettings
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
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

pytestmark = pytest.mark.unit


@pytest_asyncio.fixture(loop_scope="module")
async def member_full_runtime(tmp_path_factory):
    """装配 framework + system + member 完整 DI 容器并在 SQLite 建立全部 15 张会员表。"""
    tmp_path = tmp_path_factory.mktemp("member-m5-runtime")
    db_file = (tmp_path / "member_m5.db").as_posix()
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=955,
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
        }
    )
    app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    DdlCli._import_models("module_member")
    member_tables = [
        table for name, table in Base.metadata.tables.items() if name.startswith("member_")
    ]
    assert len(member_tables) == 15
    runtime_tables = [
        *member_tables,
        FileConfigDO.__table__,
        FileDO.__table__,
        FileContentDO.__table__,
    ]

    async with app.router.lifespan_context(app):
        container = app.state.application_context.container
        with app.state.application_context.execution():
            session_provider = container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: Base.metadata.create_all(sync_conn, tables=runtime_tables)
                    )
            finally:
                entry.release()
            yield app, container


def _build_full_http_app(
    *,
    runtime_app: FastAPI,
    member_id: int,
    admin_permissions: set[str],
    readonly_permissions: set[str],
):
    """挂载全部会员路由（后台 + App），启用真实 SecurityService 与跨域令牌校验。"""
    admin_token = "A" * 40
    readonly_token = "R" * 40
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
            admin_token, 1001, UserTypeEnum.ADMIN.code, 9801
        ),
        ("admin", OpaqueToken.digest(readonly_token)): _facts(
            readonly_token, 1002, UserTypeEnum.ADMIN.code, 9802
        ),
        ("member", OpaqueToken.digest(member_token)): _facts(
            member_token, member_id, UserTypeEnum.MEMBER.code, 9803
        ),
    }
    perms_by_user = {
        1001: sorted(admin_permissions),
        1002: sorted(readonly_permissions),
    }
    roles_by_user = {
        1001: [SimpleNamespace(id=1, code="operator", status=StatusEnum.ENABLE.code)],
        1002: [SimpleNamespace(id=2, code="readonly", status=StatusEnum.ENABLE.code)],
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
    permission_service._roles = AsyncMock(side_effect=lambda uid: roles_by_user[int(uid)])
    permission_service.access_policy = SimpleNamespace(
        is_owner=lambda uid: False,
        is_delegatable_menu=lambda menu: (
            menu.permission in perms_by_user[int(context.require().account_id)]
        ),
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
                        for idx, code in enumerate(
                            sorted(admin_permissions | readonly_permissions), start=1
                        )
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
    async def _handle_security(_request: Request, exc: SecurityException):
        status = 403 if exc.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=status, content={"code": exc.error_code.code, "msg": exc.msg}
        )

    @app.exception_handler(ServiceException)
    async def _handle_service(_request: Request, exc: ServiceException):
        status = 403 if exc.error_code is GlobalErrorCodeConstants.DEMO_DENY else 200
        return JSONResponse(
            status_code=status, content={"code": exc.error_code.code, "message": exc.msg}
        )

    @app.exception_handler(IllegalArgumentException)
    async def _handle_illegal_arg(_request: Request, exc: IllegalArgumentException):
        return JSONResponse(
            status_code=400, content={"code": exc.error_code.code, "message": exc.msg}
        )

    @app.middleware("http")
    async def _bind_execution(request: Request, call_next):
        with application.execution():
            return await call_next(request)

    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

    @asynccontextmanager
    async def _lifespan():
        orig_get_bean = application.get_bean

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
        registrar = RouteRegistrar(app, access_provider=access_guard)
        registrar.policy_validator = access_guard.validate_policy
        registrar.public_context_parameters = public_contexts.parameters
        for router in member_routers:
            registrar.include(RouterRegistration(router=router))
        registrar.seal()
        try:
            yield app, admin_token, readonly_token, member_token
        finally:
            application.get_bean = orig_get_bean
            await security.close()

    return _lifespan()


def test_member_routers_aggregate_all_routes_with_single_tag_and_valid_policies():
    """admin_router 与 app_router 汇总挂载全部接口，单标签、无冲突、鉴权策略与工作负载完整。"""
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

    admin_routes: dict[tuple[str, str], RoutePolicy] = {}
    app_routes: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe_app.routes:
        if not isinstance(route, APIRoute):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        assert policy is not None, f"{route.path} 缺少 RoutePolicy"
        for method in route.methods - {"HEAD", "OPTIONS"}:
            if route.path.startswith("/admin-api/member/"):
                admin_routes[(method, route.path)] = policy
            elif route.path.startswith("/app-api/member/"):
                app_routes[(method, route.path)] = policy

    assert len(admin_routes) == 64
    assert len(app_routes) == 39
    for status_route, permission in (
        (("PUT", "/admin-api/member/group/update-status"), ("member:group:update",)),
        (("PUT", "/admin-api/member/segment/update-status"), ("member:segment:update",)),
        (("PUT", "/admin-api/member/level/update-status"), ("member:level:update",)),
        (
            ("PUT", "/admin-api/member/profile-index/update-status"),
            ("member:profile-index:update",),
        ),
        (
            ("PUT", "/admin-api/member/sign-in/config/update-status"),
            ("member:sign-in-config:update",),
        ),
    ):
        assert admin_routes[status_route] == RoutePolicy(
            permissions=permission, realm=SecurityRealm.ACCOUNT
        )
    assert ("POST", "/app-api/member/auth/weixin-mini-app-login") not in app_routes
    assert ("PUT", "/app-api/member/user/update-mobile-by-weixin") not in app_routes
    assert sum(policy.requires_identity for policy in app_routes.values()) == 23
    for public_route in (
        ("GET", "/app-api/member/level/list"),
        ("GET", "/app-api/member/sign-in/config/list"),
        ("PUT", "/app-api/member/user/reset-password"),
    ):
        assert app_routes[public_route] == RoutePolicy.public(
            context=PublicContextConstants.MEMBER_AUTHENTICATION
        )

    for key, policy in admin_routes.items():
        assert policy.requires_identity is True, key
        assert policy.realm is SecurityRealm.ACCOUNT, key
        assert policy.domain is None, key
        assert policy.permissions, key

    for key, policy in app_routes.items():
        if policy.requires_identity:
            assert policy.domain == "member", key
            assert policy.realm is SecurityRealm.ACCOUNT, key
            assert policy.permissions == (), key
        else:
            assert policy.domain is None, key
            assert policy.permissions == (), key

    operations = [
        operation
        for path_item in probe_app.openapi()["paths"].values()
        for operation in path_item.values()
    ]
    assert len(operations) == 103
    assert all(len(op["tags"]) == 1 for op in operations)

    expire_resources = MemberWorkloadCapabilityProvider.CAPABILITIES["member.point.expire"][
        "resources"
    ]
    assert expire_resources["member_segment"] == frozenset({"select"})
    auth_resources = MemberWorkloadCapabilityProvider.CAPABILITIES["member.auth"]["resources"]
    assert auth_resources["member_identity"] == frozenset({"insert", "select", "update"})
    assert auth_resources["member_segment"] == frozenset({"select"})


@pytest.mark.asyncio(loop_scope="module")
async def test_online_devices_require_separate_query_and_update_permissions(member_full_runtime):
    runtime_app, _ = member_full_runtime
    async with _build_full_http_app(
        runtime_app=runtime_app,
        member_id=201,
        admin_permissions={"member:user:update"},
        readonly_permissions={"member:user:query"},
    ) as (app, update_token, query_token, _):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            url = "/admin-api/member/user/online-devices?id=201"
            denied_list = await client.get(url, headers={"Authorization": f"Bearer {update_token}"})
            denied_kick = await client.delete(
                url + "&familyId=fam-201", headers={"Authorization": f"Bearer {query_token}"}
            )
            assert denied_list.status_code == 403
            assert denied_kick.status_code == 403


@pytest.mark.asyncio(loop_scope="module")
async def test_member_cross_lane_http_wiring_and_security_matrix(member_full_runtime, monkeypatch):
    """端到端验证跨域隔离、只读拒写、update-level/update-point 接线与后台/App 等级回填。"""
    runtime_app, container = member_full_runtime
    user_mapper = container.get(MemberUserMapper)
    level_service = container.get(MemberLevelService)
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    monkeypatch.setattr(level_service.locks, "with_lock", _level_lock)
    file_config_mapper = container.get(FileConfigMapper)
    file_service = container.get(FileService)

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
    )
    await file_config_mapper.insert(
        FileConfigDO(
            name="联调公开图片存储",
            storage=FileStorageEnum.DB.code,
            status=StatusEnum.ENABLE.code,
            master=True,
            config={"domain": "https://files.example.test"},
        )
    )
    gold_icon_url = await file_service.create_business_file(
        png_bytes, "gold.png", FileUploadUsageEnum.PUBLIC_IMAGE
    )
    off_icon_url = await file_service.create_business_file(
        png_bytes, "off.png", FileUploadUsageEnum.PUBLIC_IMAGE
    )

    with pytest.raises(IllegalArgumentException):
        await level_service.create_level(
            MemberLevelSaveReqVO(
                name="非法外链等级",
                level=99,
                experience=999,
                discount_percent=95,
                icon="https://cdn.example.com/gold.png",
                status=StatusEnum.ENABLE.code,
            )
        )

    member = await user_mapper.insert(
        MemberUserDO(
            nickname="联调会员",
            mobile="13800138501",
            status=StatusEnum.ENABLE.code,
            point=0,
            experience=0,
            tag_ids=[],
        )
    )
    enabled_level_id = await level_service.create_level(
        MemberLevelSaveReqVO(
            name="黄金会员",
            level=1,
            experience=100,
            discount_percent=95,
            icon=gold_icon_url,
            status=StatusEnum.ENABLE.code,
        )
    )
    disabled_level_id = await level_service.create_level(
        MemberLevelSaveReqVO(
            name="已停用等级",
            level=2,
            experience=500,
            discount_percent=90,
            icon=off_icon_url,
            status=StatusEnum.DISABLE.code,
        )
    )

    admin_perms = {
        "member:user:query",
        "member:user:update",
        "member:user:update-level",
        "member:user:update-point",
        "member:level:update",
    }
    readonly_perms = {"member:user:query"}

    async with _build_full_http_app(
        runtime_app=runtime_app,
        member_id=member.id,
        admin_permissions=admin_perms,
        readonly_permissions=readonly_perms,
    ) as (app, admin_token, readonly_token, member_token):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1) 跨域令牌互拒
            assert (
                await client.put(
                    "/admin-api/member/user/update-level",
                    headers={"Authorization": f"Bearer {member_token}"},
                    json={"id": str(member.id), "levelId": str(enabled_level_id), "reason": "越权"},
                )
            ).status_code == 401
            assert (
                await client.put(
                    "/admin-api/member/user/update-point",
                    headers={"Authorization": f"Bearer {member_token}"},
                    json={"id": str(member.id), "changePoint": 10, "bizId": "sec-pt-unauth"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/app-api/member/user/get",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/app-api/member/point/record/page",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).status_code == 401

            # 2) 只读管理员可查不可改等级/积分
            ro_get = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {readonly_token}"},
            )
            assert ro_get.status_code == 200, ro_get.text
            assert (
                await client.put(
                    "/admin-api/member/user/update-level",
                    headers={"Authorization": f"Bearer {readonly_token}"},
                    json={"id": str(member.id), "levelId": str(enabled_level_id), "reason": "只读"},
                )
            ).status_code == 403
            assert (
                await client.put(
                    "/admin-api/member/user/update-point",
                    headers={"Authorization": f"Bearer {readonly_token}"},
                    json={"id": str(member.id), "changePoint": 10, "bizId": "sec-pt-ro"},
                )
            ).status_code == 403

            # 3) 管理员调级 -> 后台 /get、/page 回填 levelName，App /get 回填启用等级详情
            upd_level = await client.put(
                "/admin-api/member/user/update-level",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={
                    "id": str(member.id),
                    "levelId": str(enabled_level_id),
                    "reason": "活动赠送黄金等级",
                },
            )
            assert upd_level.status_code == 200
            assert upd_level.json()["code"] == 0
            assert upd_level.json()["data"] is True

            missing_level = await client.put(
                "/admin-api/member/user/update-level",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "reason": "漏传等级"},
            )
            assert missing_level.status_code == 422
            assert missing_level.json()["detail"][0]["loc"] == ["body", "levelId"]

            admin_get = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert admin_get.status_code == 200
            assert admin_get.json()["data"]["levelId"] == str(enabled_level_id)
            assert admin_get.json()["data"]["levelName"] == "黄金会员"
            assert admin_get.json()["data"]["experience"] == 100

            admin_page = await client.get(
                "/admin-api/member/user/page?page=1&pageSize=10&mobile=13800138501",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert admin_page.status_code == 200
            assert admin_page.json()["data"]["items"][0]["levelName"] == "黄金会员"

            app_get = await client.get(
                "/app-api/member/user/get",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert app_get.status_code == 200
            assert app_get.json()["data"]["level"] == {
                "id": str(enabled_level_id),
                "name": "黄金会员",
                "level": 1,
                "icon": gold_icon_url,
            }

            # 4) 同一管理员连续两次加分与扣分（各自使用独立 bizId），超扣返回 POINT_NOT_ENOUGH
            p1 = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "changePoint": 50, "bizId": "sec-pt-1"},
            )
            p2 = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "changePoint": 30, "bizId": "sec-pt-2"},
            )
            p3 = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "changePoint": -20, "bizId": "sec-pt-3"},
            )
            assert p1.json()["code"] == 0 and p2.json()["code"] == 0 and p3.json()["code"] == 0
            after_point = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert after_point.json()["data"]["point"] == 60

            over_deduct = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "changePoint": -500, "bizId": "sec-pt-over"},
            )
            assert over_deduct.json()["code"] == ErrorCodeConstants.USER_POINT_NOT_ENOUGH.code

            # 5) 禁止直接手动分配停用等级；通过 /level/update-status 停用当前等级后 App 端隐藏，取消后双方均回 None
            assign_disabled = await client.put(
                "/admin-api/member/user/update-level",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={
                    "id": str(member.id),
                    "levelId": str(disabled_level_id),
                    "reason": "停用等级验证",
                },
            )
            assert assign_disabled.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

            ro_status = await client.put(
                "/admin-api/member/level/update-status",
                headers={"Authorization": f"Bearer {readonly_token}"},
                json={"id": str(enabled_level_id), "status": StatusEnum.DISABLE.code},
            )
            assert ro_status.status_code == 403

            disable_current = await client.put(
                "/admin-api/member/level/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(enabled_level_id), "status": StatusEnum.DISABLE.code},
            )
            assert disable_current.status_code == 200 and disable_current.json()["data"] is True

            app_disabled = await client.get(
                "/app-api/member/user/get",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert app_disabled.json()["data"]["level"] is None

            cancel_level = await client.put(
                "/admin-api/member/user/update-level",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": str(member.id), "levelId": None, "reason": "取消会员等级"},
            )
            assert cancel_level.json()["code"] == 0
            admin_cleared = await client.get(
                f"/admin-api/member/user/get?id={member.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert admin_cleared.json()["data"]["levelId"] is None
            assert admin_cleared.json()["data"]["levelName"] is None
            assert admin_cleared.json()["data"]["experience"] == 0


@pytest.mark.asyncio(loop_scope="module")
async def test_segment_cache_invalidation_wired_across_m2_and_m3_services_and_respects_rollback(
    member_full_runtime, monkeypatch
):
    """验证 M2/M3 全部写入口事务提交后精准失效受影响分群缓存，且事务回滚时不触发失效。"""
    _, container = member_full_runtime
    database = container.get(SessionProvider)
    user_mapper = container.get(MemberUserMapper)
    user_service = container.get(MemberUserService)
    tag_service = container.get(MemberTagService)
    config_service = container.get(MemberConfigService)
    level_service = container.get(MemberLevelService)
    point_service = container.get(MemberPointAccountService)
    segment_service = container.get(MemberSegmentService)

    invalidated: list[tuple[int, ...]] = []

    async def _delete_segment(segment_id: int) -> int:
        invalidated.append((int(segment_id),))
        return 1

    async def _delete_segments(segment_ids) -> int:
        invalidated.append(tuple(int(sid) for sid in segment_ids))
        return len(invalidated[-1])

    monkeypatch.setattr(segment_service.segment_cache_dao, "delete_segment", _delete_segment)
    monkeypatch.setattr(segment_service.segment_cache_dao, "delete_segments", _delete_segments)
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    monkeypatch.setattr(level_service.locks, "with_lock", _level_lock)
    monkeypatch.setattr(user_service.sms_code_api, "use_sms_code", AsyncMock(return_value=None))
    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(lambda: SimpleNamespace(require_client_ip=lambda: "127.0.0.1")),
    )
    user = await user_mapper.insert(
        MemberUserDO(
            nickname="分群联调用户",
            mobile="13800138601",
            status=StatusEnum.ENABLE.code,
            point=0,
            experience=0,
            tag_ids=[],
        )
    )
    tag_id = await tag_service.create_tag(MemberTagCreateReqVO(name="高价值"))
    lv1_id = await level_service.create_level(
        MemberLevelSaveReqVO(
            name="白银",
            level=1,
            experience=10,
            discount_percent=98,
            status=StatusEnum.ENABLE.code,
        )
    )
    lv2_id = await level_service.create_level(
        MemberLevelSaveReqVO(
            name="钻石",
            level=2,
            experience=100,
            discount_percent=90,
            status=StatusEnum.ENABLE.code,
        )
    )

    def _rule(field: str, operator: str, value) -> dict:
        return {
            "logical_operator": "and",
            "conditions": [{"field": field, "operator": operator, "value": value}],
            "groups": [],
        }

    seg_tag = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="标签分群",
            rule_expression=_rule("tag_ids", "contains", tag_id),
            status=StatusEnum.ENABLE.code,
        )
    )
    seg_nick = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="昵称分群",
            rule_expression=_rule("nickname", "eq", "改名后"),
            status=StatusEnum.ENABLE.code,
        )
    )
    seg_mobile = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="手机分群",
            rule_expression=_rule("mobile", "eq", "13900139601"),
            status=StatusEnum.ENABLE.code,
        )
    )
    seg_level = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="等级分群",
            rule_expression=_rule("level_id", "eq", str(lv1_id)),
            status=StatusEnum.ENABLE.code,
        )
    )
    seg_exp = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="经验分群",
            rule_expression=_rule("experience", "gte", 10),
            status=StatusEnum.ENABLE.code,
        )
    )
    seg_point = await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="积分分群",
            rule_expression=_rule("point", "gte", 10),
            status=StatusEnum.ENABLE.code,
        )
    )
    await segment_service.create_segment(
        MemberSegmentSaveReqVO(
            name="停用分群",
            rule_expression=_rule("point", "gte", 1),
            status=StatusEnum.DISABLE.code,
        )
    )
    invalidated.clear()

    # 1) M2 标签批量变更 -> 仅失效 seg_tag
    await tag_service.update_user_tag(
        MemberUserTagUpdateReqVO(
            user_ids=[str(user.id)],
            tag_ids=[str(tag_id)],
            action=MemberTagActionEnum.ADD.code,
        )
    )
    assert invalidated == [(seg_tag,)]
    invalidated.clear()

    # 2) M2 后台/App 用户资料与手机号变更 -> 按变更字段精准失效
    await user_service.update_user(
        MemberUserUpdateReqVO(id=str(user.id), nickname="改名后", status=StatusEnum.ENABLE.code)
    )
    assert invalidated == [(seg_nick,)]
    invalidated.clear()

    await user_service.update_user_by_app(user.id, AppMemberUserUpdateReqVO(nickname="App改名"))
    assert invalidated == [(seg_nick,)]
    invalidated.clear()

    await user_service.update_user_mobile(
        user.id,
        AppMemberUserUpdateMobileReqVO(mobile="13900139601", code="123456", old_code="111111"),
    )
    assert invalidated == [(seg_mobile,)]
    invalidated.clear()

    # 3) M3 经验变更（不升级仅失效 experience；跨级同时失效 level_id + experience）
    await level_service.add_experience(
        user.id, 5, MemberExperienceBizTypeEnum.SIGN_IN, "exp-no-upgrade"
    )
    assert invalidated == [(seg_exp,)]
    invalidated.clear()

    await level_service.add_experience(
        user.id, 20, MemberExperienceBizTypeEnum.SIGN_IN, "exp-upgrade-lv1"
    )
    assert set(invalidated[-1]) == {seg_level, seg_exp}
    invalidated.clear()

    # M3 管理员调级 -> 失效 level_id + experience
    await level_service.update_user_level(user.id, lv2_id, "晋升钻石")
    assert set(invalidated[-1]) == {seg_level, seg_exp}
    invalidated.clear()

    # 4) M3 积分增/减/冻结/解冻/过期 -> 均仅失效 seg_point
    await config_service.save_config(
        MemberConfigSaveReqVO(
            point_trade_deduct_enable=False,
            point_trade_deduct_unit_price=0,
            point_trade_deduct_max_price=0,
            point_trade_give_point=0,
            point_expire_type=MemberPointExpireTypeEnum.FIXED_DAYS.code,
            point_expire_value=1,
        )
    )
    await point_service.add_point(
        MemberPointOperateBO(
            user_id=user.id,
            point=100,
            biz_type=MemberPointBizTypeEnum.SIGN.code,
            biz_id="seg-add-1",
        ),
        now=datetime(2026, 3, 1, 2, 0, 0, tzinfo=UTC),
    )
    assert invalidated == [(seg_point,)]
    invalidated.clear()

    await point_service.reduce_point(
        MemberPointOperateBO(
            user_id=user.id,
            point=20,
            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
            biz_id="seg-red-1",
        ),
        now=datetime(2026, 3, 1, 3, 0, 0, tzinfo=UTC),
    )
    assert invalidated == [(seg_point,)]
    invalidated.clear()

    await point_service.freeze_point(
        MemberPointOperateBO(
            user_id=user.id,
            point=30,
            biz_type=MemberPointBizTypeEnum.ORDER_USE.code,
            biz_id="seg-frz-1",
        ),
        now=datetime(2026, 3, 1, 4, 0, 0, tzinfo=UTC),
    )
    assert invalidated == [(seg_point,)]
    invalidated.clear()

    await point_service.unfreeze_point(
        MemberPointOperateBO(
            user_id=user.id,
            point=30,
            biz_type=MemberPointBizTypeEnum.ORDER_USE_CANCEL.code,
            biz_id="seg-unfrz-1",
        ),
        now=datetime(2026, 3, 1, 5, 0, 0, tzinfo=UTC),
    )
    assert invalidated == [(seg_point,)]
    invalidated.clear()

    expired_cnt, expired_points = await point_service.expire_point_records(
        now=datetime(2026, 3, 3, 0, 0, 0, tzinfo=UTC), batch_size=10
    )
    assert expired_cnt == 1 and expired_points == 80
    assert invalidated == [(seg_point,)]
    invalidated.clear()

    # 5) 事务回滚时不触发 after_commit 缓存失效
    with pytest.raises(RuntimeError, match="force-rollback"):
        async with database.transaction():
            await user_service.update_user(
                MemberUserUpdateReqVO(
                    id=str(user.id), nickname="不会提交", status=StatusEnum.ENABLE.code
                )
            )
            raise RuntimeError("force-rollback")
    assert invalidated == []
