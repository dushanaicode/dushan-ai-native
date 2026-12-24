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
from sqlalchemy.dialects.mysql import aiomysql as sa_aiomysql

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
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
)
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_ip.public import AreaService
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
from module_member.api.address.member_address_api import MemberAddressApi
from module_member.controller.admin.address.member_address_controller import (
    member_address_controller,
)
from module_member.controller.app.address.app_member_address_controller import (
    app_member_address_controller,
)
from module_member.controller.app.address.vo.app_address_create_req_vo import AppAddressCreateReqVO
from module_member.controller.app.address.vo.app_address_update_req_vo import AppAddressUpdateReqVO
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.address.member_address_mapper import MemberAddressMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.address.member_address_service import MemberAddressService
from module_member.service.address.member_address_service_impl import MemberAddressServiceImpl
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
async def address_sqlite_runtime(tmp_path_factory):
    """启动含真实 DI 和 Database 与 AreaService 的内存 SQLite 运行时。"""
    tmp_path = tmp_path_factory.mktemp("member-address-sqlite")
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
        snowflake_machine_id=923,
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
    async with app.router.lifespan_context(app):
        container = app.state.application_context.container
        with app.state.application_context.execution():
            session_provider = container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: MemberAddressDO.metadata.create_all(
                            sync_conn, tables=[MemberUserDO.__table__, MemberAddressDO.__table__]
                        )
                    )
            finally:
                entry.release()
            yield app, container


def _build_address_http_app(
    *,
    runtime_app: FastAPI,
    member_a_id: int,
    member_b_id: int,
    admin_permissions: set[str],
):
    """挂载后台地址路由与 App 端地址路由，并配置双会员与管理员令牌隔离。"""
    admin_token = "A" * 40
    member_a_token = "M" * 40
    member_b_token = "N" * 40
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
            admin_token, 1001, UserTypeEnum.ADMIN.code, 9201
        ),
        ("member", OpaqueToken.digest(member_a_token)): _facts(
            member_a_token, member_a_id, UserTypeEnum.MEMBER.code, 9202
        ),
        ("member", OpaqueToken.digest(member_b_token)): _facts(
            member_b_token, member_b_id, UserTypeEnum.MEMBER.code, 9203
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

    # 覆盖容器内的 SecurityContext 绑定以便 Controller Depends(DiDependency(SecurityContext)) 读到当前请求会话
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
        access_guard = SecurityAccess(service=security, request_access=request_access)
        admin_mount = APIRouter(prefix="/admin-api/member")
        admin_mount.include_router(member_address_controller)
        app_mount = APIRouter(prefix="/app-api/member")
        app_mount.include_router(app_member_address_controller)
        registrar = RouteRegistrar(app, access_provider=access_guard)
        registrar.include(RouterRegistration(router=admin_mount))
        registrar.include(RouterRegistration(router=app_mount))
        registrar.seal()
        return app, admin_token, member_a_token, member_b_token

    return SimpleNamespace(start=start, close=security.close)


@pytest.mark.unit
def test_member_address_route_policies():
    """验证管理端与 App 端收件地址全部 7 个路由的策略声明。"""
    probe = FastAPI()
    admin_mount = APIRouter(prefix="/admin-api/member")
    admin_mount.include_router(member_address_controller)
    app_mount = APIRouter(prefix="/app-api/member")
    app_mount.include_router(app_member_address_controller)
    access_guard = SecurityAccess(service=SimpleNamespace(validate_policy=lambda *_: None))
    registrar = RouteRegistrar(probe, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.include(RouterRegistration(router=admin_mount))
    registrar.include(RouterRegistration(router=app_mount))
    registrar.seal()

    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe.routes:
        if isinstance(route, APIRoute) and (
            route.path.startswith("/admin-api/member/address")
            or route.path.startswith("/app-api/member/address")
        ):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

    assert set(policies) == {
        ("GET", "/admin-api/member/address/list"),
        ("POST", "/app-api/member/address/create"),
        ("PUT", "/app-api/member/address/update"),
        ("DELETE", "/app-api/member/address/delete"),
        ("GET", "/app-api/member/address/get"),
        ("GET", "/app-api/member/address/get-default"),
        ("GET", "/app-api/member/address/list"),
    }
    assert policies[("GET", "/admin-api/member/address/list")] == RoutePolicy(
        permissions=("member:user:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    for key in set(policies) - {("GET", "/admin-api/member/address/list")}:
        assert policies[key] == RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_address_idor_default_switch_cross_domain_and_api(address_sqlite_runtime):
    """验证默认地址原子切换、跨用户 IDOR 拒绝、合法空态 get-default、跨域令牌互拒与 MemberAddressApi。"""
    runtime_app, container = address_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    address_api = container.get(MemberAddressApi)
    area_service = container.get(AreaService)
    expected_china = area_service.format_area_path(1)
    assert expected_china == "中国"

    member_a = await user_mapper.insert(
        MemberUserDO(
            mobile="13312341234",
            nickname="会员A",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )
    member_b = await user_mapper.insert(
        MemberUserDO(
            mobile="13800000000",
            nickname="会员B",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )

    harness = _build_address_http_app(
        runtime_app=runtime_app,
        member_a_id=member_a.id,
        member_b_id=member_b.id,
        admin_permissions={"member:user:query"},
    )
    app, admin_token, token_a, token_b = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. 跨域令牌隔离：会员令牌访问后台地址列表被拒，管理员令牌访问 App 地址接口被拒
            assert (
                await client.get(
                    f"/admin-api/member/address/list?userId={member_a.id}",
                    headers={"Authorization": f"Bearer {token_a}"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/app-api/member/address/list",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
            ).status_code == 401

            # 2. 合法空态：尚未建默认地址时 get-default 返回 code=0, data=None
            empty_default = await client.get(
                "/app-api/member/address/get-default",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert empty_default.status_code == 200
            assert empty_default.json()["code"] == 0
            assert empty_default.json()["data"] is None

            # 3. 会员 A 创建两条默认地址，第二条自动将第一条清为非默认；不允许客户端伪造 userId
            forged = await client.post(
                "/app-api/member/address/create",
                headers={"Authorization": f"Bearer {token_a}"},
                json={
                    "userId": str(member_b.id),
                    "name": "渡山",
                    "mobile": "13312341234",
                    "areaId": 1,
                    "detailAddress": "测试路 1 号",
                    "defaultStatus": True,
                },
            )
            assert forged.status_code == 422

            c1 = await client.post(
                "/app-api/member/address/create",
                headers={"Authorization": f"Bearer {token_a}"},
                json={
                    "name": "渡山",
                    "mobile": "13312341234",
                    "areaId": 1,
                    "detailAddress": "测试路 1 号",
                    "defaultStatus": True,
                },
            )
            assert c1.status_code == 200
            addr1_id = c1.json()["data"]

            c2 = await client.post(
                "/app-api/member/address/create",
                headers={"Authorization": f"Bearer {token_a}"},
                json={
                    "name": "渡山一号",
                    "mobile": "13800000000",
                    "areaId": 1,
                    "detailAddress": "测试路 2 号",
                    "defaultStatus": True,
                },
            )
            assert c2.status_code == 200
            addr2_id = c2.json()["data"]

            a1_detail = await client.get(
                f"/app-api/member/address/get?id={addr1_id}",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert a1_detail.json()["data"]["defaultStatus"] is False
            assert a1_detail.json()["data"]["areaName"] == "中国"

            default_resp = await client.get(
                "/app-api/member/address/get-default",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert default_resp.json()["data"]["id"] == addr2_id
            assert default_resp.json()["data"]["defaultStatus"] is True

            # 4. IDOR 越权测试：会员 B 查/改/删会员 A 的地址全部被拒（ADDRESS_NOT_EXISTS）
            idor_get = await client.get(
                f"/app-api/member/address/get?id={addr2_id}",
                headers={"Authorization": f"Bearer {token_b}"},
            )
            assert idor_get.status_code == 200
            assert idor_get.json()["code"] == ErrorCodeConstants.ADDRESS_NOT_EXISTS.code

            idor_update = await client.put(
                "/app-api/member/address/update",
                headers={"Authorization": f"Bearer {token_b}"},
                json={
                    "id": addr2_id,
                    "name": "越权篡改",
                    "mobile": "13800138000",
                    "areaId": 1,
                    "detailAddress": "非法地址",
                    "defaultStatus": False,
                },
            )
            assert idor_update.status_code == 200
            assert idor_update.json()["code"] == ErrorCodeConstants.ADDRESS_NOT_EXISTS.code

            idor_delete = await client.delete(
                f"/app-api/member/address/delete?id={addr2_id}",
                headers={"Authorization": f"Bearer {token_b}"},
            )
            assert idor_delete.status_code == 200
            assert idor_delete.json()["code"] == ErrorCodeConstants.ADDRESS_NOT_EXISTS.code

            # 确认 A 的地址完好无损
            still_ok = await client.get(
                f"/app-api/member/address/get?id={addr2_id}",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert still_ok.json()["data"]["name"] == "渡山一号"

            # 5. 会员 A 自己更新第一条为默认并删除第二条
            upd_ok = await client.put(
                "/app-api/member/address/update",
                headers={"Authorization": f"Bearer {token_a}"},
                json={
                    "id": addr1_id,
                    "name": "渡山更新",
                    "mobile": "13312341234",
                    "areaId": 1,
                    "detailAddress": "测试路 100 号",
                    "defaultStatus": True,
                },
            )
            assert upd_ok.json()["data"] is True

            del_ok = await client.delete(
                f"/app-api/member/address/delete?id={addr2_id}",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert del_ok.json()["data"] is True

            # 6. 管理员查询会员 A 的地址列表
            admin_list = await client.get(
                f"/admin-api/member/address/list?userId={member_a.id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert admin_list.status_code == 200
            assert len(admin_list.json()["data"]) == 1
            assert admin_list.json()["data"][0]["id"] == addr1_id
            assert admin_list.json()["data"][0]["areaName"] == "中国"

        # 7. 跨模块 API 按会员编号检查地址归属
        dto = await address_api.get_address(int(addr1_id), member_a.id)
        assert dto is not None
        assert dto.id == int(addr1_id)
        assert dto.user_id == member_a.id
        assert await address_api.get_address(int(addr1_id), member_b.id) is None
        default_dto = await address_api.get_default_address(member_a.id)
        assert default_dto is not None
        assert default_dto.id == int(addr1_id)
        assert await address_api.get_default_address(member_b.id) is None
    finally:
        await harness.close()


@pytest.mark.unit
def test_member_address_default_unique_constraint_compiles_across_dialects():
    """默认地址条件唯一键与计算列在七种方言下均可正确编译，且仅约束有效默认记录。"""
    table = MemberAddressDO.__table__
    assert "default_active_key" in table.columns
    unique_names = {c.name for c in table.constraints if hasattr(c, "columns") and c.name}
    assert "uq_member_address_default" in unique_names

    for dialect in ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm"):
        exporter = DdlExporter(MemberAddressDO.metadata, dialect)
        ddl = exporter._table(table)
        assert "default_active_key" in ddl
        assert "uq_member_address_default" in ddl


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_address_default_uniqueness_lock_order_and_conflict_reporting(
    address_sqlite_runtime,
):
    """验证默认地址写锁顺序、无历史默认时不发范围更新、数据库唯一约束与多默认读冲突报错。"""
    _, container = address_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    address_mapper = container.get(MemberAddressMapper)
    address_service = container.get(MemberAddressService)
    session_provider = container.get(SessionProvider)

    member = await user_mapper.insert(
        MemberUserDO(
            mobile="13900001111",
            nickname="默认地址守恒测试",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )

    # 1. 同一会员允许创建多条非默认地址
    n1 = await address_service.create_address(
        member.id,
        AppAddressCreateReqVO(
            name="非默认一",
            mobile="13900001111",
            area_id=1,
            detail_address="普通路 1 号",
            default_status=False,
        ),
    )
    n2 = await address_service.create_address(
        member.id,
        AppAddressCreateReqVO(
            name="非默认二",
            mobile="13900001111",
            area_id=1,
            detail_address="普通路 2 号",
            default_status=False,
        ),
    )
    assert n1 != n2
    assert await address_service.get_default_user_address(member.id) is None

    # 2. 审计 MySQL 编译语句：首次设默认必须锁定 member_user 主键且不对 member_address 发空范围 UPDATE
    mysql_dialect = sa_aiomysql.dialect()
    captured_sql: list[str] = []

    def _capture(_conn, clauseelement, _multiparams, _params, _execution_options):
        if hasattr(clauseelement, "compile"):
            captured_sql.append(str(clauseelement.compile(dialect=mysql_dialect)))

    sync_engines = [
        entry.engine.sync_engine for entry in session_provider._registry.entries.values()
    ]
    for eng in sync_engines:
        event.listen(eng, "before_execute", _capture)
    try:
        d1 = await address_service.create_address(
            member.id,
            AppAddressCreateReqVO(
                name="默认一",
                mobile="13900001111",
                area_id=1,
                detail_address="默认路 1 号",
                default_status=True,
            ),
        )
        first_default_sql = list(captured_sql)
        captured_sql.clear()

        d2 = await address_service.create_address(
            member.id,
            AppAddressCreateReqVO(
                name="默认二",
                mobile="13900001111",
                area_id=1,
                detail_address="默认路 2 号",
                default_status=True,
            ),
        )
        second_default_sql = list(captured_sql)
        captured_sql.clear()

        await address_service.update_address(
            member.id,
            AppAddressUpdateReqVO(
                id=str(n1),
                name="非默认一升默认",
                mobile="13900001111",
                area_id=1,
                detail_address="普通路 1 号",
                default_status=True,
            ),
        )
        update_default_sql = list(captured_sql)
    finally:
        for eng in sync_engines:
            event.remove(eng, "before_execute", _capture)

    assert any("FROM member_user" in sql and "FOR UPDATE" in sql for sql in first_default_sql), (
        first_default_sql
    )
    assert not any("UPDATE member_address" in sql for sql in first_default_sql), first_default_sql
    assert any("FROM member_user" in sql and "FOR UPDATE" in sql for sql in second_default_sql), (
        second_default_sql
    )
    clear_updates = [sql for sql in second_default_sql if "UPDATE member_address" in sql]
    assert clear_updates and all("member_address.id IN" in sql for sql in clear_updates)
    assert d1 != d2

    update_lock_idx = next(
        idx
        for idx, sql in enumerate(update_default_sql)
        if "FROM member_user" in sql and "FOR UPDATE" in sql
    )
    update_addr_indices = [
        idx for idx, sql in enumerate(update_default_sql) if "UPDATE member_address" in sql
    ]
    assert len(update_addr_indices) == 2, update_default_sql
    assert update_lock_idx < update_addr_indices[0], update_default_sql
    assert "member_address.id IN" in update_default_sql[update_addr_indices[0]]
    updated = await address_service.get_default_user_address(member.id)
    assert updated.id == n1
    assert updated.name == "非默认一升默认"
    assert updated.detail_address == "普通路 1 号"

    # 3. 绕过服务直接插入第二条有效默认地址必须命中唯一约束
    with pytest.raises(DatabaseException) as dup_err:
        await address_mapper.insert(
            MemberAddressDO(
                user_id=member.id,
                name="越过服务双默认",
                mobile="13900001111",
                area_id=1,
                detail_address="冲突路 9 号",
                default_status=True,
            )
        )
    assert dup_err.value.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION

    # 4. 软删当前默认地址后，允许再新建默认地址
    await address_service.delete_address(member.id, n1)
    assert await address_service.get_default_user_address(member.id) is None
    d3 = await address_service.create_address(
        member.id,
        AppAddressCreateReqVO(
            name="默认三",
            mobile="13900001111",
            area_id=1,
            detail_address="默认路 3 号",
            default_status=True,
        ),
    )
    current_default = await address_service.get_default_user_address(member.id)
    assert current_default is not None and current_default.id == d3

    # 5. 查询默认地址遇历史多条默认数据时必须报 CONFLICT，禁止任选第一条
    isolated_service = MemberAddressServiceImpl()
    isolated_service.member_address_mapper = SimpleNamespace(
        select_list_by_user_id_and_defaulted=AsyncMock(
            return_value=[
                MemberAddressDO(
                    id=1,
                    user_id=member.id,
                    name="旧默认1",
                    mobile="13900001111",
                    area_id=1,
                    detail_address="地址1",
                    default_status=True,
                ),
                MemberAddressDO(
                    id=2,
                    user_id=member.id,
                    name="旧默认2",
                    mobile="13900001111",
                    area_id=1,
                    detail_address="地址2",
                    default_status=True,
                ),
            ]
        )
    )
    with pytest.raises(ServiceException) as conflict_err:
        await isolated_service.get_default_user_address(member.id)
    assert conflict_err.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 6. 新增与更新默认地址写后事务内唯一性校验发现多默认时均必须报 CONFLICT
    broken_write_service = MemberAddressServiceImpl()
    broken_write_service.member_user_mapper = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=member)
    )
    broken_write_service.member_address_mapper = SimpleNamespace(
        clear_default_by_user_id=AsyncMock(return_value=0),
        insert=AsyncMock(side_effect=lambda obj: setattr(obj, "id", 7001) or obj),
        select_by_id_and_user_id=AsyncMock(
            return_value=MemberAddressDO(
                id=7001,
                user_id=member.id,
                name="冲突更新",
                mobile="13900001111",
                area_id=1,
                detail_address="冲突路 2 号",
                default_status=False,
            )
        ),
        update_by_id_and_user_id=AsyncMock(return_value=1),
        select_default_ids_by_user_id=AsyncMock(return_value=[7000, 7001]),
    )
    create_unwrapped = MemberAddressServiceImpl.create_address.__wrapped__.__get__(
        broken_write_service, MemberAddressServiceImpl
    )
    with pytest.raises(ServiceException) as write_conflict:
        await create_unwrapped(
            member.id,
            AppAddressCreateReqVO(
                name="冲突写入",
                mobile="13900001111",
                area_id=1,
                detail_address="冲突路 1 号",
                default_status=True,
            ),
        )
    assert write_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT

    update_unwrapped = MemberAddressServiceImpl.update_address.__wrapped__.__get__(
        broken_write_service, MemberAddressServiceImpl
    )
    with pytest.raises(ServiceException) as update_conflict:
        await update_unwrapped(
            member.id,
            AppAddressUpdateReqVO(
                id="7001",
                name="冲突更新",
                mobile="13900001111",
                area_id=1,
                detail_address="冲突路 2 号",
                default_status=True,
            ),
        )
    assert update_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT


@asynccontextmanager
async def _wire_address_env_for_url(url: str, monkeypatch, *, checkout):
    """在指定真实数据库 URL 上装配收件地址服务环境。"""
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("address_real_db_exec", default=None)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)
    application.container = SimpleNamespace(get=lambda iface: database)
    application.get_bean = lambda iface: database

    def _wire_mapper(cls):
        inst = cls()
        inst.session_provider = database
        inst.paginator = paginator
        return inst

    user_mapper = _wire_mapper(MemberUserMapper)
    address_mapper = _wire_mapper(MemberAddressMapper)
    address_service = MemberAddressServiceImpl()
    address_service.member_user_mapper = user_mapper
    address_service.member_address_mapper = address_mapper

    @contextmanager
    def execution():
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="real-db-tester"):
                yield
        finally:
            execution_var.reset(exec_token)

    async with verified_lifespan(database.lifespan(), checkout):
        yield SimpleNamespace(
            database=database,
            user_mapper=user_mapper,
            address_mapper=address_mapper,
            address_service=address_service,
            execution=execution,
        )


async def _run_real_db_address_concurrency_suite(env) -> None:
    """验证真库同会员并发首次默认地址、并发切换默认以及跨会员并发空表建默认零死锁。"""
    with env.execution():
        user_a = await env.user_mapper.insert(
            MemberUserDO(mobile="13911110001", nickname="并发地址A", tag_ids=[])
        )
        user_b = await env.user_mapper.insert(
            MemberUserDO(mobile="13911110002", nickname="并发地址B", tag_ids=[])
        )

    # 1. 空表下跨会员并发首次建默认地址（验证 MySQL InnoDB 无间隙锁死锁）
    async def _create_default(user_id: int, label: str) -> int:
        with env.execution():
            return await env.address_service.create_address(
                user_id,
                AppAddressCreateReqVO(
                    name=label,
                    mobile="13911110001",
                    area_id=1,
                    detail_address=f"{label}详情",
                    default_status=True,
                ),
            )

    a_first, b_first = await asyncio.gather(
        _create_default(user_a.id, "A首条"),
        _create_default(user_b.id, "B首条"),
    )
    assert a_first > 0 and b_first > 0

    # 2. 同会员并发首次创建多条默认地址（另建新会员确保无初始默认地址）
    with env.execution():
        user_c = await env.user_mapper.insert(
            MemberUserDO(mobile="13911110003", nickname="并发首默认C", tag_ids=[])
        )
    c_ids = await asyncio.gather(
        _create_default(user_c.id, "C并发1"),
        _create_default(user_c.id, "C并发2"),
        _create_default(user_c.id, "C并发3"),
    )
    assert len(set(c_ids)) == 3
    with env.execution():
        c_all = await env.address_service.get_address_list(user_c.id)
        c_defaults = [item for item in c_all if item.default_status]
        assert len(c_all) == 3
        assert len(c_defaults) == 1
        c_default = await env.address_service.get_default_user_address(user_c.id)
        assert c_default is not None and c_default.id == c_defaults[0].id

    # 3. 同会员并发将多条已有地址切换为默认地址，最终唯一默认且全部地址完整
    async def _promote(address_id: int, label: str) -> None:
        with env.execution():
            await env.address_service.update_address(
                user_c.id,
                AppAddressUpdateReqVO(
                    id=str(address_id),
                    name=label,
                    mobile="13911110003",
                    area_id=1,
                    detail_address=f"{label}更新",
                    default_status=True,
                ),
            )

    await asyncio.gather(
        _promote(c_ids[0], "切换0"),
        _promote(c_ids[1], "切换1"),
        _promote(c_ids[2], "切换2"),
    )
    with env.execution():
        c_after = await env.address_service.get_address_list(user_c.id)
        c_after_defaults = [item for item in c_after if item.default_status]
        assert len(c_after) == 3
        assert len(c_after_defaults) == 1
        final_default = await env.address_service.get_default_user_address(user_c.id)
        assert final_default is not None and final_default.id == c_after_defaults[0].id


@pytest.mark.asyncio
async def test_real_mysql_member_address_concurrent_defaults(monkeypatch):
    """真 MySQL 验证同会员并发首次默认地址、并发切换及跨会员空表并发建默认。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_addr_",
        purpose="member_address_default_concurrency",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (MemberUserDO, MemberAddressDO):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_address_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_address_concurrency_suite(env)


@pytest.mark.asyncio
async def test_real_postgresql_member_address_concurrent_defaults(monkeypatch):
    """真 PostgreSQL 验证同会员并发首次默认地址、并发切换及跨会员并发建默认。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_addr_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_address_default_concurrency:postgresql",
    )
    tables = [model.__table__ for model in (MemberUserDO, MemberAddressDO)]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_address_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_address_concurrency_suite(env)
