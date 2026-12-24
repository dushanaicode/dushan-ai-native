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

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    owned_mysql_checkout,
    owned_mysql_engine,
    owned_postgres_schema,
    verified_lifespan,
)
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    build_isolated_database_name,
    load_multidb_targets,
    owned_mysql_database,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page.config.page_settings import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
)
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
from module_member.controller.admin.group.member_group_controller import member_group_controller
from module_member.controller.admin.group.vo.member_group_create_req_vo import (
    MemberGroupCreateReqVO,
)
from module_member.controller.admin.group.vo.member_group_page_req_vo import MemberGroupPageReqVO
from module_member.controller.admin.group.vo.member_group_update_req_vo import (
    MemberGroupUpdateReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.group.member_group_mapper import MemberGroupMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.group.member_group_service import MemberGroupService
from module_member.service.group.member_group_service_impl import MemberGroupServiceImpl
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_member.spi.auth.member_request_access_exemption_provider import (
    MemberRequestAccessExemptionProvider,
)
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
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
async def group_sqlite_runtime(tmp_path_factory):
    """使用 ConfigFactory 与内存 SQLite 启动真实 DI 和 Database 运行时。"""
    tmp_path = tmp_path_factory.mktemp("member-group-sqlite")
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
        snowflake_machine_id=921,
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
        if step.name in {"配置绑定", "Loguru 日志", "模块定义与国际化", "数据库资源"}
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
                        lambda sync_conn: MemberGroupDO.metadata.create_all(
                            sync_conn, tables=[MemberUserDO.__table__, MemberGroupDO.__table__]
                        )
                    )
            finally:
                entry.release()
            yield app, container


def _build_admin_http_app(
    *,
    runtime_app: FastAPI,
    admin_permissions: set[str],
    member_user_id: int,
):
    """基于真实 DI 应用与真实 SecurityService/RouteRegistrar 挂载分组管理路由。"""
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

    def _facts(token: str, user_id: int, user_type: int) -> dict:
        return {
            "id": 9001 if user_type == UserTypeEnum.ADMIN.code else 9002,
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
            admin_token, 1001, UserTypeEnum.ADMIN.code
        ),
        ("member", OpaqueToken.digest(member_token)): _facts(
            member_token, member_user_id, UserTypeEnum.MEMBER.code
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
    app.state.application_context = application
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

    async def start() -> tuple[FastAPI, str, str]:
        await security.open(
            request_access=request_access,
        )
        access_guard = SecurityAccess(service=security, request_access=request_access)
        admin_mount = APIRouter(prefix="/admin-api/member")
        admin_mount.include_router(member_group_controller)
        registrar = RouteRegistrar(app, access_provider=access_guard)
        registrar.include(RouterRegistration(router=admin_mount))
        registrar.seal()
        return app, admin_token, member_token

    return SimpleNamespace(start=start, close=security.close)


@pytest.mark.unit
def test_member_group_route_policies_and_simple_list_path():
    """验证分组控制器全部 6 个路由路径与权限策略（简表用 /simple-list 与 permission_mode=any）。"""
    probe = FastAPI()
    mount = APIRouter(prefix="/admin-api/member")
    mount.include_router(member_group_controller)
    access_guard = SecurityAccess(service=SimpleNamespace(validate_policy=lambda *_: None))
    registrar = RouteRegistrar(probe, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.include(RouterRegistration(router=mount))
    registrar.seal()
    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/admin-api/member/group"):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

    assert set(policies) == {
        ("POST", "/admin-api/member/group/create"),
        ("PUT", "/admin-api/member/group/update"),
        ("PUT", "/admin-api/member/group/update-status"),
        ("DELETE", "/admin-api/member/group/delete"),
        ("GET", "/admin-api/member/group/get"),
        ("GET", "/admin-api/member/group/simple-list"),
        ("GET", "/admin-api/member/group/page"),
    }
    assert ("GET", "/admin-api/member/group/list-all-simple") not in policies
    assert policies[("PUT", "/admin-api/member/group/update-status")] == RoutePolicy(
        permissions=("member:group:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    assert policies[("GET", "/admin-api/member/group/simple-list")] == RoutePolicy(
        permissions=("member:group:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_group_uniqueness_soft_delete_and_user_ref_guard(group_sqlite_runtime):
    """验证分组有效名称全局唯一、软删除后同名重建以及分组下存在会员禁止删除。"""
    _, container = group_sqlite_runtime
    group_service = container.get(MemberGroupService)
    group_mapper = container.get(MemberGroupMapper)
    user_mapper = container.get(MemberUserMapper)

    gid_1 = await group_service.create_group(
        MemberGroupCreateReqVO(name="VIP 分组", remark="核心客户", status=StatusEnum.ENABLE.code)
    )
    fields = {"id": str(gid_1), "name": "VIP 分组", "status": StatusEnum.ENABLE.code}
    await group_service.update_group(MemberGroupUpdateReqVO(**fields))
    assert (await group_mapper.select_by_id(gid_1)).remark == "核心客户"
    await group_service.update_group(MemberGroupUpdateReqVO(**fields, remark=None))
    assert (await group_mapper.select_by_id(gid_1)).remark is None

    # 重名被业务校验拦截
    with pytest.raises(ServiceException) as dup_err:
        await group_service.create_group(
            MemberGroupCreateReqVO(name="VIP 分组", remark=None, status=StatusEnum.ENABLE.code)
        )
    assert dup_err.value.error_code is ErrorCodeConstants.GROUP_NAME_EXISTS

    # 绕过服务校验直接插库也触发数据库 (name, active_key) 唯一约束
    with pytest.raises(DatabaseException) as db_dup_err:
        await group_mapper.insert(MemberGroupDO(name="VIP 分组", status=StatusEnum.ENABLE.code))
    assert db_dup_err.value.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION

    # 禁用分组不应出现在启用简表
    gid_disabled = await group_service.create_group(
        MemberGroupCreateReqVO(name="停用分组", remark=None, status=StatusEnum.DISABLE.code)
    )
    enabled = await group_service.get_enable_group_list()
    assert [item.id for item in enabled] == [gid_1]

    # 分组下有会员时禁止删除
    member = await user_mapper.insert(
        MemberUserDO(
            mobile="13312341234",
            nickname="会员一",
            status=StatusEnum.ENABLE.code,
            group_id=gid_1,
            tag_ids=[],
        )
    )
    with pytest.raises(ServiceException) as has_user_err:
        await group_service.delete_group(gid_1)
    assert has_user_err.value.error_code is ErrorCodeConstants.GROUP_HAS_USER

    # 移出会员后允许软删除，且软删后可重建同名分组（含多次软删同名历史）
    await user_mapper.update_by_id(MemberUserDO(id=member.id, group_id=None))
    await group_service.delete_group(gid_1)
    assert await group_service.get_group(gid_1) is None

    gid_recreated = await group_service.create_group(
        MemberGroupCreateReqVO(name="VIP 分组", remark="二次创建", status=StatusEnum.ENABLE.code)
    )
    assert gid_recreated != gid_1
    await group_service.delete_group(gid_recreated)
    gid_third = await group_service.create_group(
        MemberGroupCreateReqVO(name="VIP 分组", remark="三次创建", status=StatusEnum.ENABLE.code)
    )
    assert gid_third != gid_recreated

    # 更新重名校验与分页筛选
    with pytest.raises(ServiceException) as upd_dup_err:
        await group_service.update_group(
            MemberGroupUpdateReqVO(
                id=str(gid_disabled),
                name="VIP 分组",
                remark=None,
                status=StatusEnum.DISABLE.code,
            )
        )
    assert upd_dup_err.value.error_code is ErrorCodeConstants.GROUP_NAME_EXISTS

    page = await group_service.get_group_page(
        MemberGroupPageReqVO(page=1, page_size=10, name="VIP", status=StatusEnum.ENABLE.code)
    )
    assert page.total == 1
    assert page.items[0].id == gid_third

    # 并发唯一冲突在事务外映射为 GROUP_NAME_EXISTS
    orig_create_tx = group_service._create_group_tx
    group_service._create_group_tx = AsyncMock(
        side_effect=DatabaseException(
            DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_group_name"
        )
    )
    try:
        with pytest.raises(ServiceException) as race_dup_err:
            await group_service.create_group(
                MemberGroupCreateReqVO(name="VIP 分组", remark=None, status=StatusEnum.ENABLE.code)
            )
        assert race_dup_err.value.error_code is ErrorCodeConstants.GROUP_NAME_EXISTS
    finally:
        group_service._create_group_tx = orig_create_tx


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_group_http_crud_and_member_token_rejected(group_sqlite_runtime):
    """验证分组 HTTP 端到端 CRUD、/get 不存在抛 GROUP_NOT_EXISTS、any 权限与会员令牌访问后台被拒。"""
    runtime_app, container = group_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    member = await user_mapper.insert(
        MemberUserDO(
            mobile="13800000000",
            nickname="普通会员",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )

    harness = _build_admin_http_app(
        runtime_app=runtime_app,
        admin_permissions={
            "member:group:create",
            "member:group:update",
            "member:group:delete",
            "member:group:query",
        },
        member_user_id=member.id,
    )
    app, admin_token, member_token = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 会员令牌访问后台分组接口必须 401
            member_denied = await client.get(
                "/admin-api/member/group/page",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert member_denied.status_code == 401

            # 创建 -> 查询 -> 更新 -> 分页 -> 简表 -> 删除
            created = await client.post(
                "/admin-api/member/group/create",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"name": "黄金会员", "remark": "高活跃", "status": 1},
            )
            assert created.status_code == 200
            group_id = created.json()["data"]
            assert isinstance(group_id, str)

            got = await client.get(
                f"/admin-api/member/group/get?id={group_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert got.status_code == 200
            assert got.json()["data"]["name"] == "黄金会员"

            missing = await client.get(
                "/admin-api/member/group/get?id=999999999",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert missing.status_code == 200
            assert missing.json()["code"] == ErrorCodeConstants.GROUP_NOT_EXISTS.code

            updated = await client.put(
                "/admin-api/member/group/update",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": group_id, "name": "黑金会员", "remark": "升级", "status": 1},
            )
            assert updated.status_code == 200
            assert updated.json()["data"] is True

            # 行内仅更新状态：不覆盖名称与备注，缺记录返回 GROUP_NOT_EXISTS，非法状态返回 422
            status_off = await client.put(
                "/admin-api/member/group/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": group_id, "status": StatusEnum.DISABLE.code},
            )
            assert status_off.status_code == 200 and status_off.json()["data"] is True
            after_off = (
                await client.get(
                    f"/admin-api/member/group/get?id={group_id}",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).json()["data"]
            assert after_off["status"] == StatusEnum.DISABLE.code
            assert after_off["name"] == "黑金会员"
            assert after_off["remark"] == "升级"

            status_missing = await client.put(
                "/admin-api/member/group/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": "999999999", "status": StatusEnum.ENABLE.code},
            )
            assert status_missing.json()["code"] == ErrorCodeConstants.GROUP_NOT_EXISTS.code

            status_bad = await client.put(
                "/admin-api/member/group/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": group_id, "status": 9},
            )
            assert status_bad.status_code == 422

            status_on = await client.put(
                "/admin-api/member/group/update-status",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"id": group_id, "status": StatusEnum.ENABLE.code},
            )
            assert status_on.status_code == 200 and status_on.json()["data"] is True

            simple = await client.get(
                "/admin-api/member/group/simple-list",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert simple.status_code == 200
            assert any(
                item == {"id": group_id, "name": "黑金会员"} for item in simple.json()["data"]
            )

            deleted = await client.delete(
                f"/admin-api/member/group/delete?id={group_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert deleted.status_code == 200
            assert deleted.json()["data"] is True
    finally:
        await harness.close()

    # 仅持 member:user:query（无 member:group:query）的管理员仍可通过 any 权限访问 /simple-list，但无权删分组
    user_query_harness = _build_admin_http_app(
        runtime_app=runtime_app,
        admin_permissions={"member:user:query"},
        member_user_id=member.id,
    )
    app2, admin_token2, _ = await user_query_harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app2), base_url="http://testserver"
        ) as client:
            ok_simple = await client.get(
                "/admin-api/member/group/simple-list",
                headers={"Authorization": f"Bearer {admin_token2}"},
            )
            assert ok_simple.status_code == 200
            forbidden_del = await client.delete(
                "/admin-api/member/group/delete?id=1001",
                headers={"Authorization": f"Bearer {admin_token2}"},
            )
            assert forbidden_del.status_code == 403
    finally:
        await user_query_harness.close()


@asynccontextmanager
async def _wire_group_env_for_url(url: str, monkeypatch, *, checkout):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("group_real_db_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    user_mapper = MemberUserMapper()
    user_mapper.session_provider = database
    user_mapper.paginator = paginator

    group_mapper = MemberGroupMapper()
    group_mapper.session_provider = database
    group_mapper.paginator = paginator

    group_service = MemberGroupServiceImpl()
    group_service.member_group_mapper = group_mapper
    group_service.member_user_mapper = user_mapper

    user_service = MemberUserServiceImpl()
    user_service.member_user_mapper = user_mapper
    user_service.member_group_service = group_service
    user_service.member_tag_service = SimpleNamespace(validate_tag_list=AsyncMock())
    user_service.member_identity_service = SimpleNamespace(replace_user_identity=AsyncMock())
    user_service.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )
    user_service.oauth2_token_api = SimpleNamespace(revoke_user_tokens=AsyncMock())
    user_service.file_api = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-group-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            user_mapper=user_mapper,
            group_mapper=group_mapper,
            group_service=group_service,
            user_service=user_service,
            execution=execution,
        )


async def _run_real_db_group_concurrency_suite(env) -> None:
    """在真实数据库上验证会员分配分组与并发停用/删除分组之间的行锁串行不变量。"""
    with env.execution():
        group_disable_id = await env.group_service.create_group(
            MemberGroupCreateReqVO(name="并发停用分组", status=StatusEnum.ENABLE.code)
        )
        group_delete_id = await env.group_service.create_group(
            MemberGroupCreateReqVO(name="并发删除分组", status=StatusEnum.ENABLE.code)
        )
        user_a = await env.user_mapper.insert(
            MemberUserDO(nickname="分组停用会员", point=0, experience=0, tag_ids=[])
        )
        user_b = await env.user_mapper.insert(
            MemberUserDO(nickname="分组删除会员", point=0, experience=0, tag_ids=[])
        )

    async def _assign_group(uid: int, gid: int) -> str:
        with env.execution():
            try:
                await env.user_service.update_user(
                    MemberUserUpdateReqVO(id=str(uid), group_id=str(gid))
                )
                return "assigned"
            except ServiceException as exc:
                if exc.error_code is GlobalErrorCodeConstants.CONFLICT:
                    return "conflict"
                if exc.error_code is ErrorCodeConstants.GROUP_NOT_EXISTS:
                    return "missing"
                raise

    async def _disable_group() -> str:
        with env.execution():
            await env.group_service.update_group_status(group_disable_id, StatusEnum.DISABLE.code)
            return "disabled"

    async def _delete_group() -> str:
        with env.execution():
            try:
                await env.group_service.delete_group(group_delete_id)
                return "deleted"
            except ServiceException as exc:
                assert exc.error_code is ErrorCodeConstants.GROUP_HAS_USER
                return "has_user"

    assign_res, disable_res = await asyncio.wait_for(
        asyncio.gather(_assign_group(user_a.id, group_disable_id), _disable_group()),
        timeout=15.0,
    )
    assert disable_res == "disabled" and assign_res in {"assigned", "conflict"}
    with env.execution():
        refreshed_a = await env.user_mapper.select_by_id(user_a.id)
        refreshed_g_dis = await env.group_mapper.select_by_id(group_disable_id)
        assert refreshed_a is not None and refreshed_g_dis is not None
        assert refreshed_g_dis.status == StatusEnum.DISABLE.code
        if assign_res == "conflict":
            assert refreshed_a.group_id is None
        else:
            assert refreshed_a.group_id == group_disable_id

    assign_del_res, del_res = await asyncio.wait_for(
        asyncio.gather(_assign_group(user_b.id, group_delete_id), _delete_group()),
        timeout=15.0,
    )
    with env.execution():
        refreshed_b = await env.user_mapper.select_by_id(user_b.id)
        refreshed_g_del = await env.group_mapper.select_by_id(group_delete_id)
        assert refreshed_b is not None
        if del_res == "deleted":
            assert assign_del_res == "missing"
            assert refreshed_b.group_id is None
            assert refreshed_g_del is None
        else:
            assert del_res == "has_user"
            assert assign_del_res == "assigned"
            assert refreshed_b.group_id == group_delete_id
            assert refreshed_g_del is not None


@pytest.mark.asyncio
async def test_real_mysql_group_assign_vs_disable_and_delete_concurrency(monkeypatch):
    """真 MySQL 验证会员分配分组与并发停用/删除分组串行生效，不留下悬空分组引用。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_grp_",
        purpose="member_group_concurrency_mysql",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (MemberUserDO, MemberGroupDO):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_group_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_group_concurrency_suite(env)


@pytest.mark.asyncio
async def test_real_postgresql_group_assign_vs_disable_and_delete_concurrency(monkeypatch):
    """真 PostgreSQL 验证会员分配分组与并发停用/删除分组串行生效，不留下悬空分组引用。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_grp_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_group_concurrency_pg:postgresql",
    )
    tables = [model.__table__ for model in (MemberUserDO, MemberGroupDO)]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_group_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_group_concurrency_suite(env)
