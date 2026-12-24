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
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageSettings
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
from module_member.controller.admin.tag.member_tag_controller import member_tag_controller
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.tag.vo.member_tag_page_req_vo import MemberTagPageReqVO
from module_member.controller.admin.tag.vo.member_tag_update_req_vo import MemberTagUpdateReqVO
from module_member.controller.admin.tag.vo.member_user_tag_update_req_vo import (
    MemberUserTagUpdateReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.tag.member_tag_mapper import MemberTagMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.tag.member_tag_action_enum import MemberTagActionEnum
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.tag.member_tag_service_impl import MemberTagServiceImpl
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
async def tag_sqlite_runtime(tmp_path_factory):
    """使用 ConfigFactory 与内存 SQLite 启动真实 DI 和 Database 运行时。"""
    tmp_path = tmp_path_factory.mktemp("member-tag-sqlite")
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
        snowflake_machine_id=922,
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
                        lambda sync_conn: MemberTagDO.metadata.create_all(
                            sync_conn,
                            tables=[
                                MemberUserDO.__table__,
                                MemberTagDO.__table__,
                                MemberSegmentDO.__table__,
                            ],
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
    """基于真实 DI 应用与真实 SecurityService/RouteRegistrar 挂载标签管理路由。"""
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
            "id": 9101 if user_type == UserTypeEnum.ADMIN.code else 9102,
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
        admin_mount.include_router(member_tag_controller)
        registrar = RouteRegistrar(app, access_provider=access_guard)
        registrar.include(RouterRegistration(router=admin_mount))
        registrar.seal()
        return app, admin_token, member_token

    return SimpleNamespace(start=start, close=security.close)


@pytest.mark.unit
def test_member_tag_route_policies_and_simple_list_path():
    """验证标签控制器全部 8 个路由路径与权限策略（简表用 /simple-list 与 permission_mode=any）。"""
    probe = FastAPI()
    mount = APIRouter(prefix="/admin-api/member")
    mount.include_router(member_tag_controller)
    access_guard = SecurityAccess(service=SimpleNamespace(validate_policy=lambda *_: None))
    registrar = RouteRegistrar(probe, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.include(RouterRegistration(router=mount))
    registrar.seal()
    policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in probe.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/admin-api/member/tag"):
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

    assert set(policies) == {
        ("POST", "/admin-api/member/tag/create"),
        ("PUT", "/admin-api/member/tag/update"),
        ("DELETE", "/admin-api/member/tag/delete"),
        ("GET", "/admin-api/member/tag/get"),
        ("GET", "/admin-api/member/tag/simple-list"),
        ("GET", "/admin-api/member/tag/list"),
        ("GET", "/admin-api/member/tag/page"),
        ("POST", "/admin-api/member/tag/update-user-tag"),
    }
    assert ("GET", "/admin-api/member/tag/list-all-simple") not in policies
    assert policies[("GET", "/admin-api/member/tag/simple-list")] == RoutePolicy(
        permissions=("member:tag:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_tag_uniqueness_soft_delete_and_batch_user_tags(tag_sqlite_runtime):
    """验证标签有效名称全局唯一、软删除重建、JsonArrayContains 引用拦截与批量打标解标。"""
    _, container = tag_sqlite_runtime
    tag_service = container.get(MemberTagService)
    tag_mapper = container.get(MemberTagMapper)
    user_mapper = container.get(MemberUserMapper)

    tid_1 = await tag_service.create_tag(MemberTagCreateReqVO(name="高价值"))
    tid_2 = await tag_service.create_tag(MemberTagCreateReqVO(name="复购"))
    await tag_service.update_tag(MemberTagUpdateReqVO(id=str(tid_2), name="复购客"))
    assert (await tag_mapper.select_by_id(tid_2)).name == "复购客"

    # 重名拦截
    with pytest.raises(ServiceException) as dup_err:
        await tag_service.create_tag(MemberTagCreateReqVO(name="高价值"))
    assert dup_err.value.error_code is ErrorCodeConstants.TAG_NAME_EXISTS

    # 数据库唯一约束兜底
    with pytest.raises(DatabaseException) as db_dup_err:
        await tag_mapper.insert(MemberTagDO(name="高价值"))
    assert db_dup_err.value.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION

    # 创建会员并批量打标
    u1 = await user_mapper.insert(
        MemberUserDO(
            mobile="13312341234",
            nickname="甲",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )
    u2 = await user_mapper.insert(
        MemberUserDO(
            mobile="13800000000",
            nickname="乙",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )
    await tag_service.update_user_tag(
        MemberUserTagUpdateReqVO(
            user_ids=[str(u1.id), str(u2.id)],
            tag_ids=[str(tid_1), str(tid_2)],
            action=MemberTagActionEnum.ADD.code,
        )
    )
    refreshed_u1 = await user_mapper.select_by_id(u1.id)
    assert set(refreshed_u1.tag_ids) == {str(tid_1), str(tid_2)}
    assert await user_mapper.select_count_by_tag_id(tid_1) == 2

    # 标签被会员引用时禁止删除
    with pytest.raises(ServiceException) as has_user_err:
        await tag_service.delete_tag(tid_1)
    assert has_user_err.value.error_code is ErrorCodeConstants.TAG_HAS_USER

    # 批量解标后允许软删除，且软删除后可再次创建同名标签
    await tag_service.update_user_tag(
        MemberUserTagUpdateReqVO(
            user_ids=[str(u1.id), str(u2.id)],
            tag_ids=[str(tid_1)],
            action=MemberTagActionEnum.REMOVE.code,
        )
    )
    assert await user_mapper.select_count_by_tag_id(tid_1) == 0
    await tag_service.delete_tag(tid_1)
    assert await tag_service.get_tag(tid_1) is None

    tid_recreated = await tag_service.create_tag(MemberTagCreateReqVO(name="高价值"))
    assert tid_recreated != tid_1

    # 批量打标引用不存在的标签或会员均明确拒绝
    with pytest.raises(ServiceException) as missing_tag:
        await tag_service.update_user_tag(
            MemberUserTagUpdateReqVO(
                user_ids=[str(u1.id)],
                tag_ids=["999999999"],
                action=MemberTagActionEnum.ADD.code,
            )
        )
    assert missing_tag.value.error_code is ErrorCodeConstants.TAG_NOT_EXISTS

    with pytest.raises(ServiceException) as missing_user:
        await tag_service.update_user_tag(
            MemberUserTagUpdateReqVO(
                user_ids=["999999999"],
                tag_ids=[str(tid_2)],
                action=MemberTagActionEnum.ADD.code,
            )
        )
    assert missing_user.value.error_code is ErrorCodeConstants.USER_NOT_EXISTS

    # 更新重名校验与分页查询
    with pytest.raises(ServiceException) as upd_dup:
        await tag_service.update_tag(MemberTagUpdateReqVO(id=str(tid_2), name="高价值"))
    assert upd_dup.value.error_code is ErrorCodeConstants.TAG_NAME_EXISTS

    page = await tag_service.get_tag_page(MemberTagPageReqVO(page=1, page_size=10, name="高价值"))
    assert page.total == 1
    assert page.items[0].id == tid_recreated

    # 并发唯一冲突在事务外映射为 TAG_NAME_EXISTS
    orig_create_tx = tag_service._create_tag_tx
    tag_service._create_tag_tx = AsyncMock(
        side_effect=DatabaseException(DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_tag_name")
    )
    try:
        with pytest.raises(ServiceException) as race_dup:
            await tag_service.create_tag(MemberTagCreateReqVO(name="高价值"))
        assert race_dup.value.error_code is ErrorCodeConstants.TAG_NAME_EXISTS
    finally:
        tag_service._create_tag_tx = orig_create_tx


@pytest.mark.unit
@pytest.mark.asyncio(loop_scope="module")
async def test_member_tag_http_crud_batch_and_member_token_rejected(tag_sqlite_runtime):
    """验证标签 HTTP CRUD、/list 重复 Query、批量打标、/get 缺记录抛错及会员令牌被拒。"""
    runtime_app, container = tag_sqlite_runtime
    user_mapper = container.get(MemberUserMapper)
    member = await user_mapper.insert(
        MemberUserDO(
            mobile="15666666666",
            nickname="会员标签测试",
            status=StatusEnum.ENABLE.code,
            tag_ids=[],
        )
    )
    member_id = str(member.id)

    harness = _build_admin_http_app(
        runtime_app=runtime_app,
        admin_permissions={
            "member:tag:create",
            "member:tag:update",
            "member:tag:delete",
            "member:tag:query",
        },
        member_user_id=member.id,
    )
    app, admin_token, member_token = await harness.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 会员令牌访问后台标签接口必须 401
            member_denied = await client.get(
                "/admin-api/member/tag/simple-list",
                headers={"Authorization": f"Bearer {member_token}"},
            )
            assert member_denied.status_code == 401

            t1 = (
                await client.post(
                    "/admin-api/member/tag/create",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"name": "新客"},
                )
            ).json()["data"]
            t2 = (
                await client.post(
                    "/admin-api/member/tag/create",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"name": "活跃"},
                )
            ).json()["data"]

            listed = await client.get(
                f"/admin-api/member/tag/list?ids={t1}&ids={t2}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert listed.status_code == 200
            assert {item["id"] for item in listed.json()["data"]} == {t1, t2}

            missing = await client.get(
                "/admin-api/member/tag/get?id=999999999",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert missing.status_code == 200
            assert missing.json()["code"] == ErrorCodeConstants.TAG_NOT_EXISTS.code

            tagged = await client.post(
                "/admin-api/member/tag/update-user-tag",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"userIds": [member_id], "tagIds": [t1], "action": "add"},
            )
            assert tagged.status_code == 200
            assert tagged.json()["data"] is True

            blocked_del = await client.delete(
                f"/admin-api/member/tag/delete?id={t1}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert blocked_del.status_code == 200
            assert blocked_del.json()["code"] == ErrorCodeConstants.TAG_HAS_USER.code
    finally:
        await harness.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_batch_tag_locks_users_then_tags_in_order_and_guards_batch_limits():
    """验证批量打标按升序先锁会员再锁标签、基于最新集合做增量、拒绝超限批次与并发删除保护。"""
    # 1. 验证加锁顺序：先按升序 select_by_ids_for_update 会员，再按升序 select_by_ids_for_update 标签，仅写 tag_ids
    events: list[tuple[str, list[int]]] = []
    u1 = MemberUserDO(id=101, nickname="原昵称1", status=StatusEnum.ENABLE.code, tag_ids=["201"])
    u2 = MemberUserDO(id=202, nickname="原昵称2", status=StatusEnum.ENABLE.code, tag_ids=[])
    t1 = MemberTagDO(id=201, name="标签1")
    t2 = MemberTagDO(id=302, name="标签2")

    async def _lock_users(ids):
        ordered = list(ids)
        events.append(("lock_users", ordered))
        return [u1, u2]

    async def _lock_tags(ids):
        ordered = list(ids)
        events.append(("lock_tags", ordered))
        return [t2]

    batch_rows: list[list[dict[str, object]]] = []

    async def _update_batch(rows):
        batch_rows.append(list(rows))
        return []

    isolated = MemberTagServiceImpl()
    isolated.member_user_mapper = SimpleNamespace(
        select_by_ids_for_update=AsyncMock(side_effect=_lock_users),
        update_batch=AsyncMock(side_effect=_update_batch),
        select_count_by_tag_id=AsyncMock(return_value=0),
    )
    isolated.member_tag_mapper = SimpleNamespace(
        select_by_ids_for_update=AsyncMock(side_effect=_lock_tags),
        select_by_id_for_update=AsyncMock(return_value=t1),
        delete_by_id=AsyncMock(return_value=1),
    )
    isolated.member_segment_service = SimpleNamespace(
        invalidate_segments_by_fields=AsyncMock(return_value=0)
    )

    update_unwrapped = MemberTagServiceImpl.update_user_tag.__wrapped__.__get__(
        isolated, MemberTagServiceImpl
    )
    await update_unwrapped(
        MemberUserTagUpdateReqVO(
            user_ids=["202", "101"],
            tag_ids=["302"],
            action=MemberTagActionEnum.ADD.code,
        )
    )
    assert events == [("lock_users", [101, 202]), ("lock_tags", [302])]
    assert batch_rows == [
        [
            {"id": 101, "tag_ids": ["201", "302"]},
            {"id": 202, "tag_ids": ["302"]},
        ]
    ]

    # 2. 删除标签同样先锁定标签行
    delete_unwrapped = MemberTagServiceImpl.delete_tag.__wrapped__.__get__(
        isolated, MemberTagServiceImpl
    )
    await delete_unwrapped(201)
    isolated.member_tag_mapper.select_by_id_for_update.assert_awaited_once_with(201)

    # 3. 超过批量上限在 VO 入口与服务层双层均直接拒绝
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        MemberUserTagUpdateReqVO(
            user_ids=[str(idx) for idx in range(1, MemberTagServiceImpl.MAX_BATCH_USER_IDS + 2)],
            tag_ids=["302"],
            action=MemberTagActionEnum.ADD.code,
        )
    with pytest.raises(ValidationError):
        MemberUserTagUpdateReqVO(
            user_ids=["101"],
            tag_ids=[str(idx) for idx in range(1, MemberTagServiceImpl.MAX_BATCH_TAG_IDS + 2)],
            action=MemberTagActionEnum.ADD.code,
        )

    too_many_users = MemberUserTagUpdateReqVO.model_construct(
        user_ids=list(range(1, MemberTagServiceImpl.MAX_BATCH_USER_IDS + 2)),
        tag_ids=[302],
        action=MemberTagActionEnum.ADD.code,
    )
    with pytest.raises(IllegalArgumentException):
        await update_unwrapped(too_many_users)

    too_many_tags = MemberUserTagUpdateReqVO.model_construct(
        user_ids=[101],
        tag_ids=list(range(1, MemberTagServiceImpl.MAX_BATCH_TAG_IDS + 2)),
        action=MemberTagActionEnum.ADD.code,
    )
    with pytest.raises(IllegalArgumentException):
        await update_unwrapped(too_many_tags)


@asynccontextmanager
async def _wire_tag_env_for_url(url: str, monkeypatch, *, checkout):
    """在指定真实数据库 URL 上装配标签与会员服务环境，验证并发打标与资料编辑隔离。"""
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["pool"].update(size=8, max_overflow=0, timeout_seconds=10)
    values["sources"] = [
        dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    ]
    database = SessionProvider(DatabaseSettings.model_validate(values))
    paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("tag_real_db_exec", default=None)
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
    tag_mapper = _wire_mapper(MemberTagMapper)
    segment_stub = SimpleNamespace(invalidate_segments_by_fields=AsyncMock(return_value=0))

    tag_service = MemberTagServiceImpl()
    tag_service.member_tag_mapper = tag_mapper
    tag_service.member_user_mapper = user_mapper
    tag_service.member_segment_service = segment_stub

    user_service = MemberUserServiceImpl()
    user_service.member_user_mapper = user_mapper
    user_service.member_tag_service = tag_service
    user_service.member_segment_service = segment_stub
    user_service.member_identity_service = SimpleNamespace(replace_user_identity=AsyncMock())
    user_service.oauth2_token_api = SimpleNamespace(revoke_user_tokens=AsyncMock())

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
            tag_mapper=tag_mapper,
            tag_service=tag_service,
            user_service=user_service,
            execution=execution,
        )


async def _run_real_db_batch_tag_concurrency_suite(env) -> None:
    """真库验证反序并发批量打标不丢标签、与手改资料交错互不覆盖、与删标签并发不留悬空引用。"""
    with env.execution():
        u1 = await env.user_mapper.insert(
            MemberUserDO(mobile="13922220001", nickname="并发标签1", tag_ids=[])
        )
        u2 = await env.user_mapper.insert(
            MemberUserDO(mobile="13922220002", nickname="并发标签2", tag_ids=[])
        )
        t1 = await env.tag_service.create_tag(MemberTagCreateReqVO(name="并发标签A"))
        t2 = await env.tag_service.create_tag(MemberTagCreateReqVO(name="并发标签B"))
        t3 = await env.tag_service.create_tag(MemberTagCreateReqVO(name="并发标签C"))
        t4 = await env.tag_service.create_tag(MemberTagCreateReqVO(name="并发待删D"))

    # 1. 反序并发给两位会员加不同标签，零死锁且两者并集完整保留
    async def _batch_add(user_ids: list[int], tag_ids: list[int]) -> None:
        with env.execution():
            await env.tag_service.update_user_tag(
                MemberUserTagUpdateReqVO(
                    user_ids=[str(uid) for uid in user_ids],
                    tag_ids=[str(tid) for tid in tag_ids],
                    action=MemberTagActionEnum.ADD.code,
                )
            )

    await asyncio.gather(
        _batch_add([u2.id, u1.id], [t1]),
        _batch_add([u1.id, u2.id], [t2]),
    )
    with env.execution():
        u1_mid = await env.user_mapper.select_by_id(u1.id)
        u2_mid = await env.user_mapper.select_by_id(u2.id)
        assert u1_mid is not None and set(u1_mid.tag_ids) == {str(t1), str(t2)}
        assert u2_mid is not None and set(u2_mid.tag_ids) == {str(t1), str(t2)}

    # 2. 批量打标与手工改昵称并发交错，未触及字段互不覆盖
    async def _rename_u1() -> None:
        with env.execution():
            await env.user_service.update_user_profile(
                MemberUserUpdateReqVO(id=str(u1.id), nickname="并行新昵称")
            )

    await asyncio.gather(_batch_add([u1.id], [t3]), _rename_u1())
    with env.execution():
        u1_after_profile = await env.user_mapper.select_by_id(u1.id)
        assert u1_after_profile is not None
        assert u1_after_profile.nickname == "并行新昵称"
        assert set(u1_after_profile.tag_ids) == {str(t1), str(t2), str(t3)}

    # 3. 批量打标与删除同一标签并发：结果必可线性化，绝不产生悬空已删标签
    async def _try_add_t4() -> str:
        try:
            await _batch_add([u1.id], [t4])
            return "added"
        except ServiceException as exc:
            assert exc.error_code is ErrorCodeConstants.TAG_NOT_EXISTS
            return "tag_not_exists"

    async def _try_delete_t4() -> str:
        try:
            with env.execution():
                await env.tag_service.delete_tag(t4)
            return "deleted"
        except ServiceException as exc:
            assert exc.error_code is ErrorCodeConstants.TAG_HAS_USER
            return "tag_has_user"

    add_outcome, del_outcome = await asyncio.gather(_try_add_t4(), _try_delete_t4())
    assert (add_outcome, del_outcome) in {
        ("added", "tag_has_user"),
        ("tag_not_exists", "deleted"),
    }
    with env.execution():
        u1_final = await env.user_mapper.select_by_id(u1.id)
        t4_final = await env.tag_service.get_tag(t4)
        assert u1_final is not None
        if add_outcome == "added":
            assert str(t4) in u1_final.tag_ids
            assert t4_final is not None
        else:
            assert str(t4) not in u1_final.tag_ids
            assert t4_final is None


@pytest.mark.asyncio
async def test_real_mysql_member_batch_tag_concurrency(monkeypatch):
    """真 MySQL 验证反序并发批量打标、与改资料交错及与删标签并发一致性。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_tag_",
        purpose="member_tag_batch_concurrency",
        repo_root=root,
        sql_files=(),
        include_redis_db=None,
    ) as handle:
        resources, db_name, _ = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            for model in (MemberUserDO, MemberTagDO):
                model.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()

        async_url = (
            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
        )
        async with _wire_tag_env_for_url(
            async_url, monkeypatch, checkout=owned_mysql_checkout(resources, db_name)
        ) as env:
            await _run_real_db_batch_tag_concurrency_suite(env)


@pytest.mark.asyncio
async def test_real_postgresql_member_batch_tag_concurrency(monkeypatch):
    """真 PostgreSQL 验证反序并发批量打标、与改资料交错及与删标签并发一致性。"""
    root = Path(__file__).resolve().parents[3]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
        pytest.skip("需要多库目标清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
    targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"], repo_root=root)
    pg_targets = [row for row in targets if row["name"] == "postgresql"]
    if not pg_targets:
        pytest.skip("多库目标清单中未包含 postgresql 目标")
    target = pg_targets[0]
    schema_name = build_isolated_database_name("member_tag_pg_", dialect="postgresql")
    target_lock = ExclusiveResourceLock(
        Path(target["lock_dir"]) / "multidb-postgresql.lock",
        resource_root=Path(target["resource_root"]),
        run_id=target["run_id"],
        purpose="member_tag_batch_concurrency:postgresql",
    )
    tables = [model.__table__ for model in (MemberUserDO, MemberTagDO)]
    async with owned_postgres_schema(target, target_lock, schema_name, tables) as checkout:
        async with _wire_tag_env_for_url(target["url"], monkeypatch, checkout=checkout) as env:
            await _run_real_db_batch_tag_concurrency_suite(env)
