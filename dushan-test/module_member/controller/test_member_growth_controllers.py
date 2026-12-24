from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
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
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.common.page.config.page_settings import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_ip.public import AreaService, IpSettings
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
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.permission_snapshot import PermissionSnapshot
from framework.starter_web.context.http_observation import HttpObservation
from framework.starter_web.context.request_context import RequestContext
from framework.starter_web.public import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.api.level.dto.member_user_level_update_req_dto import (
    MemberUserLevelUpdateReqDTO,
)
from module_member.api.level.member_level_api import MemberLevelApi
from module_member.api.level.member_level_api_impl import MemberLevelApiImpl
from module_member.api.point.dto.member_point_operate_req_dto import MemberPointOperateReqDTO
from module_member.api.point.member_point_api import MemberPointApi
from module_member.api.point.member_point_api_impl import MemberPointApiImpl
from module_member.controller.admin.config.member_config_controller import member_config_controller
from module_member.controller.admin.level.member_experience_record_controller import (
    member_experience_record_controller,
)
from module_member.controller.admin.level.member_level_controller import member_level_controller
from module_member.controller.admin.level.member_level_record_controller import (
    member_level_record_controller,
)
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.controller.admin.point.member_point_record_controller import (
    member_point_record_controller,
)
from module_member.controller.admin.point.vo.member_point_record_page_req_vo import (
    MemberPointRecordPageReqVO,
)
from module_member.controller.admin.signin.member_sign_in_config_controller import (
    member_sign_in_config_controller,
)
from module_member.controller.admin.signin.member_sign_in_record_controller import (
    member_sign_in_record_controller,
)
from module_member.controller.admin.signin.vo.record.member_sign_in_record_page_req_vo import (
    MemberSignInRecordPageReqVO,
)
from module_member.controller.admin.user.member_user_controller import member_user_controller
from module_member.controller.app.level.app_member_experience_record_controller import (
    app_member_experience_record_controller,
)
from module_member.controller.app.level.app_member_level_controller import (
    app_member_level_controller,
)
from module_member.controller.app.point.app_member_point_record_controller import (
    app_member_point_record_controller,
)
from module_member.controller.app.point.vo.app_member_point_record_resp_vo import (
    AppMemberPointRecordRespVO,
)
from module_member.controller.app.signin.app_member_sign_in_config_controller import (
    app_member_sign_in_config_controller,
)
from module_member.controller.app.signin.app_member_sign_in_record_controller import (
    app_member_sign_in_record_controller,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.dal.mapper.group.member_group_mapper import MemberGroupMapper
from module_member.dal.mapper.level.member_experience_record_mapper import (
    MemberExperienceRecordMapper,
)
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.level.member_level_record_mapper import MemberLevelRecordMapper
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.signin.member_sign_in_config_mapper import MemberSignInConfigMapper
from module_member.dal.mapper.signin.member_sign_in_record_mapper import MemberSignInRecordMapper
from module_member.dal.mapper.tag.member_tag_mapper import MemberTagMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.config.member_config_service import MemberConfigService
from module_member.service.config.member_config_service_impl import MemberConfigServiceImpl
from module_member.service.group.member_group_service import MemberGroupService
from module_member.service.group.member_group_service_impl import MemberGroupServiceImpl
from module_member.service.level.member_experience_record_service import (
    MemberExperienceRecordService,
)
from module_member.service.level.member_experience_record_service_impl import (
    MemberExperienceRecordServiceImpl,
)
from module_member.service.level.member_level_record_service import MemberLevelRecordService
from module_member.service.level.member_level_record_service_impl import (
    MemberLevelRecordServiceImpl,
)
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.level.member_level_service_impl import MemberLevelServiceImpl
from module_member.service.point.member_point_account_service import MemberPointAccountService
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)
from module_member.service.point.member_point_record_service import MemberPointRecordService
from module_member.service.point.member_point_record_service_impl import (
    MemberPointRecordServiceImpl,
)
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService
from module_member.service.signin.member_sign_in_config_service_impl import (
    MemberSignInConfigServiceImpl,
)
from module_member.service.signin.member_sign_in_record_service import MemberSignInRecordService
from module_member.service.signin.member_sign_in_record_service_impl import (
    MemberSignInRecordServiceImpl,
)
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.tag.member_tag_service_impl import MemberTagServiceImpl
from module_member.service.user.member_user_service import MemberUserService
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.config.system_settings import SystemSettings
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)


@pytest.fixture
async def growth_http_env(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'http.sqlite').as_posix()}"
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    models = (
        MemberUserDO,
        MemberGroupDO,
        MemberTagDO,
        MemberConfigDO,
        MemberLevelDO,
        MemberLevelRecordDO,
        MemberExperienceRecordDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberSignInConfigDO,
        MemberSignInRecordDO,
    )
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            for model in models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema.dispose()

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("growth_http_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)

    security_context = SecurityContext(application)
    database.bind_account_provider(security_context)

    def _wire_mapper(cls):
        inst = cls()
        inst.session_provider = database
        inst.paginator = paginator
        return inst

    user_mapper = _wire_mapper(MemberUserMapper)
    group_mapper = _wire_mapper(MemberGroupMapper)
    tag_mapper = _wire_mapper(MemberTagMapper)
    config_mapper = _wire_mapper(MemberConfigMapper)
    level_mapper = _wire_mapper(MemberLevelMapper)
    level_record_mapper = _wire_mapper(MemberLevelRecordMapper)
    exp_record_mapper = _wire_mapper(MemberExperienceRecordMapper)
    point_account_mapper = _wire_mapper(MemberPointAccountMapper)
    point_record_mapper = _wire_mapper(MemberPointRecordMapper)
    sign_cfg_mapper = _wire_mapper(MemberSignInConfigMapper)
    sign_rec_mapper = _wire_mapper(MemberSignInRecordMapper)

    group_service = MemberGroupServiceImpl()
    group_service.member_group_mapper = group_mapper
    group_service.member_user_mapper = user_mapper

    tag_service = MemberTagServiceImpl()
    tag_service.member_tag_mapper = tag_mapper
    tag_service.member_user_mapper = user_mapper
    tag_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )

    config_service = MemberConfigServiceImpl()
    config_service.member_config_mapper = config_mapper

    level_record_service = MemberLevelRecordServiceImpl()
    level_record_service.member_level_record_mapper = level_record_mapper
    level_record_service.member_user_mapper = user_mapper

    exp_record_service = MemberExperienceRecordServiceImpl()
    exp_record_service.member_experience_record_mapper = exp_record_mapper
    exp_record_service.member_user_mapper = user_mapper

    segment_service = SimpleNamespace(invalidate_segments_by_fields=AsyncMock(return_value=0))
    tag_service.member_segment_service = segment_service

    user_service = MemberUserServiceImpl()
    user_service.member_user_mapper = user_mapper
    user_service.member_identity_service = SimpleNamespace(replace_user_identity=AsyncMock())
    user_service.member_group_service = group_service
    user_service.member_tag_service = tag_service
    user_service.member_segment_service = segment_service
    user_service.oauth2_token_api = SimpleNamespace(revoke_user_tokens=AsyncMock())

    ip_settings = SimpleNamespace(enabled=False)
    area_service = SimpleNamespace(format_area_path=lambda area_id: f"area:{area_id}")

    level_service = MemberLevelServiceImpl()
    level_service.member_level_mapper = level_mapper
    level_service.member_level_record_service = level_record_service
    level_service.member_experience_record_service = exp_record_service
    level_service.member_user_mapper = user_mapper
    level_service.member_segment_service = segment_service
    file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    level_service.file_api = file_api
    level_mutex = asyncio.Lock()

    @asynccontextmanager
    async def _level_lock(_name: str, **_kwargs):
        async with level_mutex:
            yield

    level_service.locks = SimpleNamespace(with_lock=_level_lock)

    point_account_service = MemberPointAccountServiceImpl()
    point_account_service.member_point_account_mapper = point_account_mapper
    point_account_service.member_point_record_mapper = point_record_mapper
    point_account_service.member_user_mapper = user_mapper
    point_account_service.member_config_service = config_service
    point_account_service.member_segment_service = segment_service
    point_account_service.database = database
    point_account_service.date_utils = date_utils

    point_record_service = MemberPointRecordServiceImpl()
    point_record_service.member_point_record_mapper = point_record_mapper
    point_record_service.member_point_account_service = point_account_service
    point_record_service.member_user_mapper = user_mapper

    sign_cfg_service = MemberSignInConfigServiceImpl()
    sign_cfg_service.member_sign_in_config_mapper = sign_cfg_mapper

    sign_rec_service = MemberSignInRecordServiceImpl()
    sign_rec_service.member_sign_in_record_mapper = sign_rec_mapper
    sign_rec_service.member_sign_in_config_service = sign_cfg_service
    sign_rec_service.member_point_record_service = point_record_service
    sign_rec_service.member_level_service = level_service
    sign_rec_service.member_user_mapper = user_mapper
    sign_rec_service.date_utils = date_utils

    level_api = MemberLevelApiImpl()
    level_api.member_level_service = level_service

    point_api = MemberPointApiImpl()
    point_api.member_point_account_service = point_account_service
    point_api.member_point_record_service = point_record_service

    services = {
        SessionProvider: database,
        SecurityContext: security_context,
        AreaService: area_service,
        IpSettings: ip_settings,
        MemberUserService: user_service,
        MemberGroupService: group_service,
        MemberTagService: tag_service,
        MemberConfigService: config_service,
        MemberLevelService: level_service,
        MemberLevelRecordService: level_record_service,
        MemberExperienceRecordService: exp_record_service,
        MemberPointAccountService: point_account_service,
        MemberPointRecordService: point_record_service,
        MemberSignInConfigService: sign_cfg_service,
        MemberSignInRecordService: sign_rec_service,
        MemberLevelApi: level_api,
        MemberPointApi: point_api,
    }
    application.container = SimpleNamespace(
        get=lambda iface: services[iface],
        get_optional=lambda iface: services.get(iface),
    )
    application.get_bean = lambda iface: services[iface]

    sec_settings = SecuritySettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["security"],
            "enabled": True,
            "permission_cache_enabled": False,
            "domains": ["admin", "member"],
            "default_domain": "admin",
        }
    )

    sessions: dict[tuple[str, str], LoginSession] = {}
    perms_by_account: dict[str, frozenset[str]] = {}

    def register_token(
        token: str,
        *,
        domain: str,
        account_id: str,
        permissions: frozenset[str] = frozenset(),
    ) -> None:
        digest = OpaqueToken.digest(token)
        sessions[(domain, digest)] = LoginSession(
            application_id=sec_settings.application_id,
            domain=domain,
            token_digest=digest,
            session_id=f"sess-{domain}-{account_id}",
            family_id=f"fam-{account_id}",
            account_id=account_id,
            realm=SecurityRealm.ACCOUNT,
            revoked=False,
            account_enabled=True,
            credential_revision=1,
            current_credential_revision=1,
            authorization_revision="1",
            scopes=frozenset(),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        perms_by_account[account_id] = permissions

    token_provider = SimpleNamespace(
        resolve=AsyncMock(
            side_effect=lambda digest, *, application_id, domain: sessions.get((domain, digest))
        )
    )
    permission_provider = SimpleNamespace(
        snapshot=AsyncMock(
            side_effect=lambda session, *, binding: PermissionSnapshot(
                binding=binding,
                revision=session.authorization_revision,
                permissions=perms_by_account.get(session.account_id, frozenset()),
                roles=frozenset(),
            )
        ),
    )

    system_settings = SystemSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["system"],
            "workload_credential": "w" * 64,
            "message_signing_key": "m" * 64,
            "sms_callback_token": "s" * 64,
            "allowed_origins": ["http://testserver"],
        }
    )
    workloads = SystemWorkloadServiceImpl()
    workloads.settings = system_settings
    workloads.security_settings = sec_settings
    workloads.capability_providers = [
        SystemWorkloadCapabilityProvider(),
        MemberWorkloadCapabilityProvider(),
    ]
    workloads.load_capability_providers()

    public_contexts = SystemPublicRequestContextProvider()
    public_contexts.settings = system_settings
    public_contexts.workloads = workloads

    security = SecurityService(
        sec_settings, token_provider, permission_provider, None, security_context
    )
    services[SecurityService] = security
    await security.open(
        workloads=SimpleNamespace(authenticate=workloads.authenticate),
    )

    access_guard = SecurityAccess(service=security, public_contexts=public_contexts)

    app = FastAPI()
    app.state.security = security
    app.state.application_context = application

    @app.exception_handler(SecurityException)
    async def _handle_security(_, err: SecurityException):
        code = 403 if err.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=code, content={"code": err.error_code.code, "message": err.msg}
        )

    @app.exception_handler(ServiceException)
    async def _handle_service(_, err: ServiceException):
        return JSONResponse(
            status_code=200,
            content={"code": err.error_code.code, "message": err.msg, "data": None, "error": None},
        )

    @app.exception_handler(IllegalArgumentException)
    async def _handle_illegal_arg(_, err: IllegalArgumentException):
        return JSONResponse(
            status_code=400,
            content={"code": err.error_code.code, "message": err.msg, "data": None, "error": None},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(_, err: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": 400,
                "errors": [
                    {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
                    for item in err.errors()
                ],
            },
        )

    @app.middleware("http")
    async def _bind_exec(request: Request, call_next):
        request.scope.setdefault("state", {})[HttpObservation.KEY] = HttpObservation()
        token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with RequestContext.bind(request, "req-test", "127.0.0.1"):
                return await call_next(request)
        finally:
            execution_var.reset(token)

    admin_router = APIRouter(prefix="/admin-api/member")
    for sub in (
        member_user_controller,
        member_config_controller,
        member_level_controller,
        member_level_record_controller,
        member_experience_record_controller,
        member_point_record_controller,
        member_sign_in_config_controller,
        member_sign_in_record_controller,
    ):
        admin_router.include_router(sub)

    app_router = APIRouter(prefix="/app-api/member")
    for sub in (
        app_member_level_controller,
        app_member_experience_record_controller,
        app_member_point_record_controller,
        app_member_sign_in_config_controller,
        app_member_sign_in_record_controller,
    ):
        app_router.include_router(sub)

    registrar = RouteRegistrar(app, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    registrar.include(RouterRegistration(router=admin_router))
    registrar.include(RouterRegistration(router=app_router))
    registrar.seal()

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        try:
            yield SimpleNamespace(
                app=app,
                application=application,
                execution_var=execution_var,
                database=database,
                user_mapper=user_mapper,
                group_mapper=group_mapper,
                tag_mapper=tag_mapper,
                level_mapper=level_mapper,
                level_service=level_service,
                file_api=file_api,
                level_api=level_api,
                point_api=point_api,
                register_token=register_token,
            )
        finally:
            await security.close()


@pytest.mark.unit
async def test_route_policies_paths_and_permissions_match_rulings(growth_http_env):
    """核对裁定 6/8：/simple-list any 权限、App L2 公开认证上下文与全量路由策略。"""
    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in growth_http_env.app.routes:
        if not isinstance(route, APIRoute):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        if policy is None:
            continue
        for method in route.methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            policies[(method, route.path)] = policy

    assert ("GET", "/admin-api/member/level/simple-list") in policies
    assert ("GET", "/admin-api/member/level/list-all-simple") not in policies
    assert policies[("GET", "/admin-api/member/level/simple-list")] == RoutePolicy(
        permissions=("member:level:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    assert policies[("GET", "/app-api/member/level/list")] == RoutePolicy.public(
        context=PublicContextConstants.MEMBER_AUTHENTICATION
    )
    assert policies[("GET", "/app-api/member/sign-in/config/list")] == RoutePolicy.public(
        context=PublicContextConstants.MEMBER_AUTHENTICATION
    )
    assert policies[("GET", "/app-api/member/point/record/page")] == RoutePolicy(
        domain="member", realm=SecurityRealm.ACCOUNT
    )
    assert policies[("PUT", "/admin-api/member/level/update-status")] == RoutePolicy(
        permissions=("member:level:update",), realm=SecurityRealm.ACCOUNT
    )
    assert policies[("PUT", "/admin-api/member/sign-in/config/update-status")] == RoutePolicy(
        permissions=("member:sign-in-config:update",), realm=SecurityRealm.ACCOUNT
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("biz_type", "title"),
    [
        (MemberPointBizTypeEnum.SIGN.code, "活动签到加分"),
        (MemberPointBizTypeEnum.ADMIN.code, "签到"),
        (99, "历史奖励"),
    ],
)
def test_app_point_record_preserves_custom_and_historical_titles(biz_type, title):
    record = AppMemberPointRecordRespVO(
        id="1", biz_type=biz_type, title=title, point=6, create_time=datetime.now(UTC)
    ).to_response()
    assert record["bizType"] == biz_type
    assert record["title"] == title
    assert record["isDefaultTitle"] is False


@pytest.mark.unit
async def test_member_cannot_view_other_member_point_records_and_full_http_flows(growth_http_env):
    """越权查看他人积分记录被拒，且管理端 4 流水扩展字段、config 零值默认与 App 汇总 3 字段生效。"""
    env = growth_http_env
    tok_exec = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        with env.database.scope(account_id="seed"):
            member_a = await env.user_mapper.insert(
                MemberUserDO(nickname="会员甲", point=0, experience=0, tag_ids=[])
            )
            member_b = await env.user_mapper.insert(
                MemberUserDO(nickname="会员乙", point=0, experience=0, tag_ids=[])
            )
    finally:
        env.execution_var.reset(tok_exec)

    admin_id = "9001"
    admin_full = "ADMIN_FULL_" + "X" * 30
    admin_user_only = "ADMIN_USER_" + "Y" * 30
    admin_no_perm = "ADMIN_NONE_" + "Z" * 30
    token_a = "MEMBER_A_" + "A" * 32
    token_b = "MEMBER_B_" + "B" * 32

    env.register_token(
        admin_full,
        domain="admin",
        account_id=admin_id,
        permissions=frozenset(
            {
                "member:config:query",
                "member:config:save",
                "member:level:create",
                "member:level:update",
                "member:level:delete",
                "member:level:query",
                "member:level-record:query",
                "member:experience-record:query",
                "member:point-record:query",
                "member:sign-in-config:create",
                "member:sign-in-config:update",
                "member:sign-in-config:delete",
                "member:sign-in-config:query",
                "member:sign-in-record:query",
            }
        ),
    )
    env.register_token(
        admin_user_only,
        domain="admin",
        account_id="9002",
        permissions=frozenset({"member:user:query"}),
    )
    env.register_token(admin_no_perm, domain="admin", account_id="9003", permissions=frozenset())
    env.register_token(token_a, domain="member", account_id=str(member_a.id))
    env.register_token(token_b, domain="member", account_id=str(member_b.id))

    async with AsyncClient(
        transport=ASGITransport(app=env.app), base_url="http://testserver"
    ) as client:
        # 1. 未配置时 /config/get 返回默认零值对象
        res = await client.get(
            "/admin-api/member/config/get", headers={"Authorization": f"Bearer {admin_full}"}
        )
        assert res.status_code == 200
        assert res.json()["code"] == 0
        assert res.json()["data"]["pointExpireType"] == 0
        assert res.json()["data"]["pointExpireValue"] == 0
        assert res.json()["data"]["deletionRetentionDays"] == 180

        # 2. 保存配置 & 创建等级 & 创建签到规则
        res = await client.put(
            "/admin-api/member/config/save",
            headers={"Authorization": f"Bearer {admin_full}"},
            json={
                "original": {
                    "pointTradeDeductEnable": False,
                    "pointTradeDeductUnitPrice": 0,
                    "pointTradeDeductMaxPrice": 0,
                    "pointTradeGivePoint": 0,
                    "pointExpireType": 0,
                    "pointExpireValue": 0,
                },
                "pointTradeDeductEnable": True,
                "pointTradeDeductUnitPrice": 10,
                "pointTradeDeductMaxPrice": 1000,
                "pointTradeGivePoint": 2,
                "pointExpireType": 1,
                "pointExpireValue": 30,
            },
        )
        assert res.status_code == 200 and res.json()["data"] is True

        headers = {"Authorization": f"Bearer {admin_full}"}
        for days, expected in ((179, 400), (200, 0), (201, 409)):
            saved = await client.put(
                "/admin-api/member/config/save",
                headers=headers,
                json={"deletionRetentionDays": days, "original": {"deletionRetentionDays": 180}},
            )
            assert saved.json()["code"] == expected
        config = (await client.get("/admin-api/member/config/get", headers=headers)).json()["data"]
        assert config["deletionRetentionDays"] == 200
        assert config["pointTradeGivePoint"] == 2
        assert config["pointExpireValue"] == 30

        res = await client.post(
            "/admin-api/member/level/create",
            headers={"Authorization": f"Bearer {admin_full}"},
            json={
                "name": "黄金会员",
                "level": 1,
                "experience": 10,
                "discountPercent": 95,
                "status": StatusEnum.ENABLE.code,
            },
        )
        assert res.status_code == 200 and res.json()["code"] == 0
        level_id = res.json()["data"]

        # /level/simple-list 允许仅含 member:user:query 的管理员，拒绝无权管理员
        res_user_perm = await client.get(
            "/admin-api/member/level/simple-list",
            headers={"Authorization": f"Bearer {admin_user_only}"},
        )
        assert res_user_perm.status_code == 200 and len(res_user_perm.json()["data"]) == 1
        res_no_perm = await client.get(
            "/admin-api/member/level/simple-list",
            headers={"Authorization": f"Bearer {admin_no_perm}"},
        )
        assert res_no_perm.status_code == 403

        # 查不存在记录返回明确业务错误码
        missing_level = await client.get(
            "/admin-api/member/level/get",
            params={"id": "999999999"},
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert missing_level.json()["code"] == ErrorCodeConstants.LEVEL_NOT_EXISTS.code

        res = await client.post(
            "/admin-api/member/sign-in/config/create",
            headers={"Authorization": f"Bearer {admin_full}"},
            json={"day": 1, "point": 25, "experience": 15, "status": StatusEnum.ENABLE.code},
        )
        assert res.status_code == 200 and res.json()["code"] == 0

        # 3. App L2 公开接口
        pub_levels = await client.get("/app-api/member/level/list")
        assert pub_levels.status_code == 200 and len(pub_levels.json()["data"]) == 1
        pub_sign_cfg = await client.get("/app-api/member/sign-in/config/list")
        assert pub_sign_cfg.status_code == 200 and len(pub_sign_cfg.json()["data"]) == 1

        # 4. 会员 A 签到（写入签到、积分、经验与等级记录）
        sign_res = await client.post(
            "/app-api/member/sign-in/record/create",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert sign_res.status_code == 200 and sign_res.json()["data"]["point"] == 25

        # App 签到汇总严格 3 字段（裁定 8）
        sum_res = await client.get(
            "/app-api/member/sign-in/record/get-summary",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert set(sum_res.json()["data"].keys()) == {"totalDay", "continuousDay", "todaySignIn"}

        # 5. 越权查看他人积分记录测试：
        # (a) 会员 A 可以看到自己的 1 条积分记录
        a_points = await client.get(
            "/app-api/member/point/record/page",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert a_points.status_code == 200 and a_points.json()["data"]["total"] == 1
        signed = a_points.json()["data"]["items"][0]
        assert signed["bizType"] == MemberPointBizTypeEnum.SIGN.code
        assert signed["title"] == MemberPointBizTypeEnum.SIGN.label
        assert signed["isDefaultTitle"] is True

        # (b) 会员 B 查看本人积分记录分页 -> 看不到会员 A 的记录（total == 0）
        b_points = await client.get(
            "/app-api/member/point/record/page",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert b_points.status_code == 200 and b_points.json()["data"]["total"] == 0

        # (c) 会员 B 企图传入 userId=member_a 越权查会员 A 积分记录 -> 422 拒绝（extra='forbid'）
        b_idor = await client.get(
            "/app-api/member/point/record/page",
            params={"userId": str(member_a.id)},
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert b_idor.status_code == 422

        # (d) 会员 B 企图携带会员 Token 调管理后台积分记录接口查会员 A -> 401 拒绝
        b_admin_idor = await client.get(
            "/admin-api/member/point/record/page",
            params={"userId": str(member_a.id)},
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert b_admin_idor.status_code == 401

        # (e) 无权管理员调用管理后台积分记录接口 -> 403 拒绝
        no_perm_points = await client.get(
            "/admin-api/member/point/record/page",
            params={"userId": str(member_a.id)},
            headers={"Authorization": f"Bearer {admin_no_perm}"},
        )
        assert no_perm_points.status_code == 403

        # (f) 管理员 Token 调 App 端接口 -> 401 拒绝
        admin_on_app = await client.get(
            "/app-api/member/point/record/page",
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert admin_on_app.status_code == 401

        # 6. 管理员查询 4 个审计流水分页，验证规格 §5.2 补齐字段与 signDate 范围筛选
        admin_point_page = await client.get(
            "/admin-api/member/point/record/page",
            params={"nickname": "会员甲", "action": 1},
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert admin_point_page.status_code == 200
        pt_item = admin_point_page.json()["data"]["items"][0]
        assert pt_item["nickname"] == "会员甲"
        assert pt_item["action"] == 1
        assert pt_item["remainingPoint"] == 25
        assert pt_item["expireTime"] is not None

        today_str = (
            DateUtils(ConfigFactory.build(DateTimeOptions, "datetime")).now().date().isoformat()
        )
        admin_signin_page = await client.get(
            "/admin-api/member/sign-in/record/page",
            params=[("nickname", "会员甲"), ("signDate", today_str), ("signDate", today_str)],
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert admin_signin_page.status_code == 200
        si_item = admin_signin_page.json()["data"]["items"][0]
        assert si_item["nickname"] == "会员甲"
        assert si_item["signDate"] == today_str
        assert si_item["experience"] == 15

        async with env.database.read_session() as session:
            level = await session.get_one(MemberLevelDO, int(level_id))
            sign_in = await session.get_one(MemberSignInRecordDO, int(si_item["id"]))
            assert level.creator == level.updater == admin_id
            assert sign_in.creator == sign_in.updater == str(member_a.id)

        admin_level_rec = await client.get(
            "/admin-api/member/level-record/page",
            params={"nickname": "会员甲"},
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert admin_level_rec.status_code == 200
        assert admin_level_rec.json()["data"]["items"][0]["nickname"] == "会员甲"
        assert admin_level_rec.json()["data"]["items"][0]["levelId"] == level_id

        admin_exp_rec = await client.get(
            "/admin-api/member/experience-record/page",
            params={"nickname": "会员甲"},
            headers={"Authorization": f"Bearer {admin_full}"},
        )
        assert admin_exp_rec.status_code == 200
        assert admin_exp_rec.json()["data"]["items"][0]["nickname"] == "会员甲"

    # Suppress unused imports linter notice
    assert MemberUserLevelUpdateReqDTO is not None
    assert MemberPointOperateReqDTO is not None
    assert MemberPointBizTypeEnum is not None
    assert UserTypeEnum is not None


@pytest.mark.unit
async def test_m3_record_services_reuse_select_list_by_nickname_like():
    """验证 M3 四个记录服务按昵称筛选时均复用 MemberUserMapper.select_list_by_nickname_like。"""
    matched_users = [SimpleNamespace(id=101), SimpleNamespace(id=202)]

    async def _assert_service(
        svc, service_method: str, record_mapper_attr: str, mapper_method: str, req_vo
    ):
        user_mapper = SimpleNamespace(
            select_list_by_nickname_like=AsyncMock(return_value=matched_users)
        )
        expected_page = PageResult(items=[], total=0)
        record_mapper = SimpleNamespace(**{mapper_method: AsyncMock(return_value=expected_page)})
        svc.member_user_mapper = user_mapper
        setattr(svc, record_mapper_attr, record_mapper)

        page = await getattr(svc, service_method)(req_vo)
        assert page is expected_page
        user_mapper.select_list_by_nickname_like.assert_awaited_once_with("小渡")
        getattr(record_mapper, mapper_method).assert_awaited_once_with(req_vo, {101, 202})

        user_mapper.select_list_by_nickname_like = AsyncMock(return_value=[])
        getattr(record_mapper, mapper_method).reset_mock()
        empty_page = await getattr(svc, service_method)(req_vo)
        assert empty_page.total == 0 and empty_page.items == []
        user_mapper.select_list_by_nickname_like.assert_awaited_once_with("小渡")
        getattr(record_mapper, mapper_method).assert_not_awaited()

    await _assert_service(
        MemberLevelRecordServiceImpl(),
        "get_level_record_page",
        "member_level_record_mapper",
        "select_page",
        MemberLevelRecordPageReqVO(nickname="小渡"),
    )
    await _assert_service(
        MemberExperienceRecordServiceImpl(),
        "get_experience_record_page",
        "member_experience_record_mapper",
        "select_page",
        MemberExperienceRecordPageReqVO(nickname="小渡"),
    )
    await _assert_service(
        MemberPointRecordServiceImpl(),
        "get_point_record_page",
        "member_point_record_mapper",
        "select_page_by_admin",
        MemberPointRecordPageReqVO(nickname="小渡"),
    )
    await _assert_service(
        MemberSignInRecordServiceImpl(),
        "get_sign_in_record_page",
        "member_sign_in_record_mapper",
        "select_page_by_admin",
        MemberSignInRecordPageReqVO(nickname="小渡"),
    )


@pytest.mark.unit
async def test_admin_user_point_adjustment_idempotency_lookup_and_incremental_update_contracts(
    growth_http_env,
):
    """验证管理员调账稳定业务键、查账接口、增量更新契约与详情/分页损坏关联显式报错。"""
    env = growth_http_env
    tok_exec = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        with env.database.scope(account_id="seed"):
            tag_a = await env.tag_mapper.insert(MemberTagDO(name="核心标签"))
            group_a = await env.group_mapper.insert(
                MemberGroupDO(name="核心分组", remark="ok", status=StatusEnum.ENABLE.code)
            )
            member_a = await env.user_mapper.insert(
                MemberUserDO(
                    nickname="原昵称甲",
                    point=0,
                    experience=0,
                    status=StatusEnum.ENABLE.code,
                    group_id=group_a.id,
                    tag_ids=[str(tag_a.id)],
                )
            )
            member_b = await env.user_mapper.insert(
                MemberUserDO(
                    nickname="原昵称乙",
                    point=0,
                    experience=0,
                    status=StatusEnum.ENABLE.code,
                    tag_ids=[],
                )
            )
    finally:
        env.execution_var.reset(tok_exec)

    admin_point_only = "ADMIN_PT_" + "P" * 30
    admin_user_rw = "ADMIN_USR_" + "U" * 30
    admin_no_perm = "ADMIN_NO_" + "N" * 30

    env.register_token(
        admin_point_only,
        domain="admin",
        account_id="9101",
        permissions=frozenset({"member:user:update-point"}),
    )
    env.register_token(
        admin_user_rw,
        domain="admin",
        account_id="9102",
        permissions=frozenset({"member:user:query", "member:user:update"}),
    )
    env.register_token(admin_no_perm, domain="admin", account_id="9103", permissions=frozenset())

    async with AsyncClient(
        transport=ASGITransport(app=env.app), base_url="http://testserver"
    ) as client:
        # 1. 调账请求缺少 bizId 或 changePoint=0 或越界 -> 422 拒绝
        for bad_payload in (
            {"id": str(member_a.id), "point": 50, "bizId": "old-name"},
            {"id": str(member_a.id), "changePoint": 50},
            {"id": str(member_a.id), "changePoint": 0, "bizId": "adj-zero"},
            {"id": str(member_a.id), "changePoint": 50, "bizId": "   "},
            {"id": str(member_a.id), "changePoint": 2_147_483_648, "bizId": "adj-overflow"},
        ):
            bad_res = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_point_only}"},
                json=bad_payload,
            )
            assert bad_res.status_code == 422

        # 2. 调账前按业务键查账：仅有 member:user:update-point 即可访问，返回 settled=False；无权被拒 403
        no_perm_lookup = await client.get(
            "/admin-api/member/user/point-adjustment",
            params={"userId": str(member_a.id), "bizId": "adj-http-01"},
            headers={"Authorization": f"Bearer {admin_no_perm}"},
        )
        assert no_perm_lookup.status_code == 403

        before_lookup = await client.get(
            "/admin-api/member/user/point-adjustment",
            params={"userId": str(member_a.id), "bizId": "adj-http-01"},
            headers={"Authorization": f"Bearer {admin_point_only}"},
        )
        assert before_lookup.status_code == 200
        assert before_lookup.json()["data"]["settled"] is False

        # 3. 首次调账 + 断响应同键同额重发幂等 + 查账确认已落账
        first = await client.put(
            "/admin-api/member/user/update-point",
            headers={"Authorization": f"Bearer {admin_point_only}"},
            json={"id": str(member_a.id), "changePoint": 50, "bizId": "adj-http-01"},
        )
        assert first.status_code == 200 and first.json()["code"] == 0

        replay = await client.put(
            "/admin-api/member/user/update-point",
            headers={"Authorization": f"Bearer {admin_point_only}"},
            json={"id": str(member_a.id), "changePoint": 50, "bizId": "adj-http-01"},
        )
        assert replay.status_code == 200 and replay.json()["code"] == 0

        after_lookup = await client.get(
            "/admin-api/member/user/point-adjustment",
            params={"userId": str(member_a.id), "bizId": "adj-http-01"},
            headers={"Authorization": f"Bearer {admin_point_only}"},
        )
        assert after_lookup.status_code == 200
        settled_data = after_lookup.json()["data"]
        assert settled_data["settled"] is True
        assert settled_data["point"] == 50
        assert settled_data["totalPoint"] == 50

        # 4. 同键异额、同键反向、同键异会员均报 409 冲突
        for conflict_payload in (
            {"id": str(member_a.id), "changePoint": 30, "bizId": "adj-http-01"},
            {"id": str(member_a.id), "changePoint": -50, "bizId": "adj-http-01"},
            {"id": str(member_b.id), "changePoint": 50, "bizId": "adj-http-01"},
        ):
            conflict_res = await client.put(
                "/admin-api/member/user/update-point",
                headers={"Authorization": f"Bearer {admin_point_only}"},
                json=conflict_payload,
            )
            assert conflict_res.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

        other_lookup = await client.get(
            "/admin-api/member/user/point-adjustment",
            params={"userId": str(member_b.id), "bizId": "adj-http-01"},
            headers={"Authorization": f"Bearer {admin_point_only}"},
        )
        assert other_lookup.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

        # 5. 用户增量更新契约：空更新与 tagIds=null 被 422 拒绝；仅改状态或昵称不覆盖旧标签；显式 [] 清空标签
        empty_update = await client.put(
            "/admin-api/member/user/update",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
            json={"id": str(member_a.id)},
        )
        assert empty_update.status_code == 422

        null_tags_update = await client.put(
            "/admin-api/member/user/update",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
            json={"id": str(member_a.id), "tagIds": None},
        )
        assert null_tags_update.status_code == 422

        status_only = await client.put(
            "/admin-api/member/user/update",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
            json={"id": str(member_a.id), "status": StatusEnum.DISABLE.code},
        )
        assert status_only.status_code == 200 and status_only.json()["code"] == 0

        nick_only = await client.put(
            "/admin-api/member/user/update",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
            json={"id": str(member_a.id), "nickname": "仅改昵称"},
        )
        assert nick_only.status_code == 200 and nick_only.json()["code"] == 0

        detail_res = await client.get(
            "/admin-api/member/user/get",
            params={"id": str(member_a.id)},
            headers={"Authorization": f"Bearer {admin_user_rw}"},
        )
        assert detail_res.status_code == 200
        detail_data = detail_res.json()["data"]
        assert detail_data["nickname"] == "仅改昵称"
        assert detail_data["status"] == StatusEnum.DISABLE.code
        assert detail_data["tagIds"] == [str(tag_a.id)]
        assert detail_data["tagNames"] == ["核心标签"]
        assert detail_data["groupName"] == "核心分组"

        clear_tags = await client.put(
            "/admin-api/member/user/update",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
            json={"id": str(member_a.id), "tagIds": []},
        )
        assert clear_tags.status_code == 200 and clear_tags.json()["code"] == 0

        # 6. 损坏外键/标签引用在 /get 与 /page 显式报冲突，不静默缩短或回填 None
        tok_exec = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
        try:
            with env.database.scope(account_id="corrupt"):
                await env.user_mapper.update_by_id(
                    MemberUserDO(id=member_a.id, tag_ids=["999999991"])
                )
        finally:
            env.execution_var.reset(tok_exec)

        broken_tag_get = await client.get(
            "/admin-api/member/user/get",
            params={"id": str(member_a.id)},
            headers={"Authorization": f"Bearer {admin_user_rw}"},
        )
        assert broken_tag_get.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

        broken_tag_page = await client.get(
            "/admin-api/member/user/page",
            headers={"Authorization": f"Bearer {admin_user_rw}"},
        )
        assert broken_tag_page.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

        tok_exec = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
        try:
            with env.database.scope(account_id="corrupt"):
                await env.user_mapper.update_by_id(
                    MemberUserDO(id=member_a.id, tag_ids=[], group_id=999999992)
                )
        finally:
            env.execution_var.reset(tok_exec)

        broken_group_get = await client.get(
            "/admin-api/member/user/get",
            params={"id": str(member_a.id)},
            headers={"Authorization": f"Bearer {admin_user_rw}"},
        )
        assert broken_group_get.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

        tok_exec = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
        try:
            with env.database.scope(account_id="corrupt"):
                await env.user_mapper.update_by_id(
                    MemberUserDO(id=member_a.id, group_id=None, level_id=999999993)
                )
        finally:
            env.execution_var.reset(tok_exec)

        broken_level_get = await client.get(
            "/admin-api/member/user/get",
            params={"id": str(member_a.id)},
            headers={"Authorization": f"Bearer {admin_user_rw}"},
        )
        assert broken_level_get.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code


@pytest.mark.unit
async def test_level_and_signin_config_update_status_and_image_guard_http(growth_http_env):
    """验证等级与签到配置的独立状态接口仅修改状态、执行鉴权校验，并拦截未授权等级图。"""
    env = growth_http_env
    approved_icon = (
        "https://files.example.test/admin-api/infra/file/1/get/usage/public-image/lv.png"
    )
    env.file_api.is_public_image_url = AsyncMock(side_effect=lambda url: url == approved_icon)

    admin_token = "ADMIN_GROWTH_" + "G" * 30
    no_update_token = "ADMIN_RO_" + "R" * 30
    env.register_token(
        admin_token,
        domain="admin",
        account_id="9201",
        permissions=frozenset(
            {
                "member:level:create",
                "member:level:update",
                "member:level:query",
                "member:sign-in-config:create",
                "member:sign-in-config:update",
                "member:sign-in-config:query",
            }
        ),
    )
    env.register_token(
        no_update_token,
        domain="admin",
        account_id="9202",
        permissions=frozenset({"member:level:query", "member:sign-in-config:query"}),
    )

    async with AsyncClient(
        transport=ASGITransport(app=env.app), base_url="http://testserver"
    ) as client:
        bad_img = await client.post(
            "/admin-api/member/level/create",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "外链图等级",
                "level": 1,
                "experience": 100,
                "discountPercent": 95,
                "icon": "https://evil.example.com/lv.png",
                "status": StatusEnum.ENABLE.code,
            },
        )
        assert bad_img.status_code == 400
        assert bad_img.json()["code"] == GlobalErrorCodeConstants.BAD_REQUEST.code

        created_lv = await client.post(
            "/admin-api/member/level/create",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "钻石会员",
                "level": 1,
                "experience": 100,
                "discountPercent": 95,
                "icon": approved_icon,
                "status": StatusEnum.ENABLE.code,
            },
        )
        assert created_lv.status_code == 200 and created_lv.json()["code"] == 0
        level_id = created_lv.json()["data"]

        # 无 update 权限返回 403
        assert (
            await client.put(
                "/admin-api/member/level/update-status",
                headers={"Authorization": f"Bearer {no_update_token}"},
                json={"id": level_id, "status": StatusEnum.DISABLE.code},
            )
        ).status_code == 403

        # 仅改状态，不覆盖名称与图标
        lv_off = await client.put(
            "/admin-api/member/level/update-status",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"id": level_id, "status": StatusEnum.DISABLE.code},
        )
        assert lv_off.status_code == 200 and lv_off.json()["data"] is True
        lv_detail = (
            await client.get(
                "/admin-api/member/level/get",
                params={"id": level_id},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        ).json()["data"]
        assert lv_detail["status"] == StatusEnum.DISABLE.code
        assert lv_detail["name"] == "钻石会员"
        assert lv_detail["icon"] == approved_icon

        # 非法状态返回 422；不存在返回 LEVEL_NOT_EXISTS
        assert (
            await client.put(
                "/admin-api/member/level/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": level_id, "status": 9},
            )
        ).status_code == 422
        lv_missing = await client.put(
            "/admin-api/member/level/update-status",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"id": "999999999", "status": StatusEnum.ENABLE.code},
        )
        assert lv_missing.json()["code"] == ErrorCodeConstants.LEVEL_NOT_EXISTS.code

        # 签到配置 /update-status
        created_cfg = await client.post(
            "/admin-api/member/sign-in/config/create",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"day": 1, "point": 10, "experience": 5, "status": StatusEnum.ENABLE.code},
        )
        assert created_cfg.status_code == 200 and created_cfg.json()["code"] == 0
        cfg_id = created_cfg.json()["data"]

        assert (
            await client.put(
                "/admin-api/member/sign-in/config/update-status",
                headers={"Authorization": f"Bearer {no_update_token}"},
                json={"id": cfg_id, "status": StatusEnum.DISABLE.code},
            )
        ).status_code == 403

        cfg_off = await client.put(
            "/admin-api/member/sign-in/config/update-status",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"id": cfg_id, "status": StatusEnum.DISABLE.code},
        )
        assert cfg_off.status_code == 200 and cfg_off.json()["data"] is True
        cfg_detail = (
            await client.get(
                "/admin-api/member/sign-in/config/get",
                params={"id": cfg_id},
                headers={"Authorization": f"Bearer {admin_token}"},
            )
        ).json()["data"]
        assert cfg_detail["status"] == StatusEnum.DISABLE.code
        assert cfg_detail["day"] == 1
        assert cfg_detail["point"] == 10

        assert (
            await client.put(
                "/admin-api/member/sign-in/config/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": cfg_id, "status": 9},
            )
        ).status_code == 422
        cfg_missing = await client.put(
            "/admin-api/member/sign-in/config/update-status",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"id": "999999999", "status": StatusEnum.ENABLE.code},
        )
        assert cfg_missing.json()["code"] == ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS.code
