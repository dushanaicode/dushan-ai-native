"""OAuth2 客户端整包更新契约、显式清空、绑定切换与读取版本冲突回归测试。"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import yaml
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, insert
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.schemas.request import IdReqVO
from framework.starter_security.public import (
    OpaqueToken,
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import RequestContext
from module_system.controller.admin.oauth2.oauth2_client_controller import (
    Oauth2ClientController,
    oauth2_client_controller,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
    OAuth2ClientSaveReqVO,
)
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.dept.post_do import PostDO
from module_system.dal.dataobject.dept.user_post_do import UserPostDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_approve_do import OAuth2ApproveDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_code_do import OAuth2CodeDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.dataobject.user.admin_user_profile_do import AdminUserProfileDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.oauth2.oauth2_approve_service import OAuth2ApproveService
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.service.oauth2.oauth2_client_service_impl import OAuth2ClientServiceImpl
from module_system.service.oauth2.oauth2_grant_service import OAuth2GrantService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.workload.system_workload_service import SystemWorkloadService

pytestmark = pytest.mark.unit

VALID_SECRET = "OAuth2-Client-Secret-1234567890!AaBb"
VALID_LOGO = "https://example.test/assets/client-logo.png"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _request_connection() -> HTTPConnection:
    return HTTPConnection(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin-api/system/oauth2/client/update",
            "headers": [(b"user-agent", b"oauth2-update-contract-test")],
            "client": ("127.0.0.1", 45678),
        }
    )


def _client_create_payload(**overrides) -> dict:
    payload = {
        "clientId": "app-update-contract",
        "secret": VALID_SECRET,
        "name": "契约应用",
        "logo": VALID_LOGO,
        "description": "初始描述",
        "status": StatusEnum.ENABLE.code,
        "userType": UserTypeEnum.ADMIN.code,
        "accessTokenValiditySeconds": 1800,
        "refreshTokenValiditySeconds": 86400,
        "redirectUris": ["https://example.test/callback"],
        "authorizedGrantTypes": ["authorization_code", "refresh_token", "password"],
        "scopes": ["user.read", "user.write"],
        "autoApproveScopes": ["user.read"],
        "authorities": ["system:user:query"],
        "resourceIds": ["res-1"],
        "additionalInformation": '{"env":"test"}',
    }
    payload.update(overrides)
    return payload


def _client_update_payload(**overrides) -> dict:
    payload = {
        "id": "101",
        "clientId": "app-update-contract",
        "name": "契约应用",
        "logo": VALID_LOGO,
        "description": "初始描述",
        "status": StatusEnum.ENABLE.code,
        "userType": UserTypeEnum.ADMIN.code,
        "accessTokenValiditySeconds": 1800,
        "refreshTokenValiditySeconds": 86400,
        "redirectUris": ["https://example.test/callback"],
        "authorizedGrantTypes": ["authorization_code", "refresh_token", "password"],
        "scopes": ["user.read", "user.write"],
        "autoApproveScopes": ["user.read"],
        "authorities": ["system:user:query"],
        "resourceIds": ["res-1"],
        "additionalInformation": '{"env":"test"}',
        "credentialRevision": 1,
    }
    payload.update(overrides)
    return payload


def _build_client_http_app(client_service) -> FastAPI:
    app = FastAPI()
    GlobalExceptionHandler().register(app)
    app.include_router(oauth2_client_controller)
    for method in (
        Oauth2ClientController.update_oauth2_client,
        Oauth2ClientController.get_oauth2_client,
    ):
        params = inspect.signature(method).parameters
        app.dependency_overrides[params["oauth2_client_service"].default.dependency] = lambda: (
            client_service
        )
    return app


def _create_oauth2_tables(sync_engine) -> None:
    tables = (
        DeptDO.__table__,
        PostDO.__table__,
        AdminUserDO.__table__,
        AdminUserProfileDO.__table__,
        UserPostDO.__table__,
        AuthorizationRevisionDO.__table__,
        RoleDO.__table__,
        UserRoleDO.__table__,
        MenuDO.__table__,
        RoleMenuDO.__table__,
        OAuth2ClientDO.__table__,
        OAuth2RefreshTokenDO.__table__,
        OAuth2AccessTokenDO.__table__,
        OAuth2ApproveDO.__table__,
        OAuth2CodeDO.__table__,
    )
    for table in tables:
        table.create(sync_engine, checkfirst=True)


def _seed_admin_and_revision(sync_engine) -> None:
    now = _now()
    with sync_engine.begin() as conn:
        conn.execute(
            insert(AuthorizationRevisionDO.__table__).values(
                id=1,
                revision=1,
                creator="system",
                updater="system",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        conn.execute(
            insert(DeptDO.__table__).values(
                id=10,
                name="总公司",
                parent_id=0,
                sort=0,
                status=StatusEnum.ENABLE.code,
                creator="system",
                updater="system",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        conn.execute(
            insert(AdminUserDO.__table__).values(
                id=1001,
                username="admin",
                password="x",
                nickname="管理员",
                dept_id=10,
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                authorization_revision=1,
                must_change_password=False,
                creator="system",
                updater="system",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )


def _create_sqlite_runtime_app(tmp_path: Path, db_file: str):
    from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
    from server.starter_server import StarterServer

    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system"]
    values["server"].update(debug=False, reload=False, docs_enabled=False)
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["sms_captcha"].update(
        debug_enabled=False,
        debug_mobiles=[],
        expire_times=300,
        max_attempts=3,
        send_frequency=1,
        send_maximum_quantity_per_day=20,
        begin_code=100000,
        end_code=999999,
    )
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=922,
        sources=[
            {
                "name": "primary",
                "url": f"sqlite+aiosqlite:///{db_file}",
                "role": "primary",
                "weight": 100,
                "pool": None,
                "tls": None,
            }
        ],
    )
    models["security"].update(
        enabled=True,
        permission_cache_enabled=False,
        bizlog_enabled=False,
        domains=["admin", "member"],
        default_domain="admin",
    )
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
    )
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    (tmp_path / "application-prod.yaml").write_text("{}\n", encoding="utf-8")
    selected_step_names = {
        "配置绑定",
        "Loguru 日志",
        "模块定义与国际化",
        "数据库资源",
        "数据权限",
        "本站安全资源",
    }
    selected_steps = tuple(step for step in APP_BOOTSTRAP_STEPS if step.name in selected_step_names)
    return StarterServer.create_app(
        base_dir=tmp_path, app_env="prod", environ={}, steps=selected_steps
    )


def _install_cache_stubs(monkeypatch):
    from framework.starter_cache.core.cache_handler import CacheHandler
    from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
        OAuth2AccessTokenRedisDAO,
    )

    deleted_cache_keys: list[object] = []
    revoked_digests: list[str] = []

    async def _delete_all(_self, cache_key):
        deleted_cache_keys.append(cache_key)

    async def _noop_cache_token(_self, _token):
        return None

    async def _delete_many(_self, digests):
        revoked_digests.extend(digests)

    monkeypatch.setattr(CacheHandler, "delete_all", _delete_all)
    monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "cache_token", _noop_cache_token)
    monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "delete_many", _delete_many)
    return deleted_cache_keys, revoked_digests


# ---------------------------------------------------------------------------
# 1. 缺字段、空值与非法值在校验层被拒绝，零调用服务
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    [
        "id",
        "clientId",
        "name",
        "logo",
        "status",
        "userType",
        "accessTokenValiditySeconds",
        "refreshTokenValiditySeconds",
        "redirectUris",
        "authorizedGrantTypes",
        "scopes",
        "autoApproveScopes",
        "authorities",
        "resourceIds",
        "credentialRevision",
    ],
)
async def test_update_client_http_rejects_every_missing_required_field(missing_field: str):
    """更新接口缺少任一授权集合、绑定主体类型、凭据版本或核心字段时在校验层返回 422。"""
    client_service = SimpleNamespace(update_oauth2_client=AsyncMock())
    app = _build_client_http_app(client_service)
    payload = _client_update_payload()
    payload.pop(missing_field)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/oauth2/client/update", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    fields = {item["field"] for item in body["error"]["fields"]}
    assert missing_field in fields
    client_service.update_oauth2_client.assert_not_awaited()


@pytest.mark.parametrize(
    "field, bad_value",
    [
        ("id", None),
        ("userType", None),
        ("userType", 0),
        ("userType", 99),
        ("userType", True),
        ("userType", "2"),
        ("scopes", None),
        ("scopes", "user.read"),
        ("scopes", [123]),
        ("autoApproveScopes", None),
        ("autoApproveScopes", "user.read"),
        ("autoApproveScopes", [None]),
        ("authorities", None),
        ("authorities", "system:user:query"),
        ("resourceIds", None),
        ("resourceIds", "res-1"),
        ("redirectUris", None),
        ("redirectUris", "https://example.test/callback"),
        ("authorizedGrantTypes", None),
        ("authorizedGrantTypes", "authorization_code"),
        ("authorizedGrantTypes", ["unknown_grant"]),
        ("credentialRevision", None),
        ("credentialRevision", -1),
        ("credentialRevision", True),
        ("credentialRevision", False),
        ("credentialRevision", "1"),
        ("secret", ""),
        ("secret", "too-short"),
    ],
)
async def test_update_client_http_rejects_null_and_malformed_binding_collections_or_revision(
    field: str, bad_value
):
    """更新接口拒绝 null 绑定类型、null/非数组授权集合及非法凭据版本。"""
    client_service = SimpleNamespace(update_oauth2_client=AsyncMock())
    app = _build_client_http_app(client_service)
    payload = _client_update_payload(**{field: bad_value})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/oauth2/client/update", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    fields = {item["field"] for item in body["error"]["fields"]}
    assert any(name == field or name.startswith(f"{field}[") for name in fields)
    client_service.update_oauth2_client.assert_not_awaited()


async def test_update_client_vo_example_and_openapi_required_fields():
    """更新请求 VO 示例合法，OpenAPI schema 声明所有授权集合、绑定主体类型与读取版本为必填。"""
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
        OAuth2ClientUpdateReqVO,
    )

    example = OAuth2ClientUpdateReqVO.model_json_schema()["examples"][0]
    validated = OAuth2ClientUpdateReqVO.model_validate(example)
    assert validated.credential_revision == 1
    assert validated.user_type == UserTypeEnum.ADMIN.code

    app = _build_client_http_app(SimpleNamespace())
    schema = app.openapi()
    update_op = schema["paths"]["/oauth2/client/update"]["put"]
    ref = update_op["requestBody"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[
        1
    ]
    required = set(schema["components"]["schemas"][ref]["required"])
    assert {
        "id",
        "clientId",
        "name",
        "logo",
        "status",
        "userType",
        "accessTokenValiditySeconds",
        "refreshTokenValiditySeconds",
        "redirectUris",
        "authorizedGrantTypes",
        "scopes",
        "autoApproveScopes",
        "authorities",
        "resourceIds",
        "credentialRevision",
    } <= required
    assert "secret" not in required


async def test_get_client_detail_returns_credential_revision_and_reads_from_primary():
    """详情接口返回 credentialRevision（含 0）与 userType，服务层走主库读取避免旧版本。"""
    row = OAuth2ClientDO(
        id=101,
        client_id="app-rev",
        secret=VALID_SECRET,
        name="版本应用",
        logo=VALID_LOGO,
        description=None,
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.MEMBER.code,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/callback"],
        authorized_grant_types=["authorization_code"],
        scopes=["member.read"],
        auto_approve_scopes=[],
        authorities=[],
        resource_ids=[],
        additional_information=None,
        credential_revision=0,
        create_time=_now(),
    )
    service_stub = SimpleNamespace(get_oauth2_client=AsyncMock(return_value=row))
    response = await Oauth2ClientController.get_oauth2_client(IdReqVO(id="101"), service_stub)
    dumped = response.model_dump(by_alias=True)["data"]
    assert dumped["credentialRevision"] == 0
    assert dumped["userType"] == UserTypeEnum.MEMBER.code
    assert "secret" not in dumped

    real_service = OAuth2ClientServiceImpl()
    read_result = SimpleNamespace(scalar_one_or_none=Mock(return_value=row))
    real_service.oauth2_client_mapper = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=read_result),
        select_by_id=AsyncMock(),
    )
    loaded = await real_service.get_oauth2_client(101)
    assert loaded is row
    real_service.oauth2_client_mapper.read_from_primary.assert_awaited_once()
    real_service.oauth2_client_mapper.select_by_id.assert_not_awaited()


# ---------------------------------------------------------------------------
# 2. 显式清空授权集合生效（写入 [] 并撤销受影响会话与批准）
# ---------------------------------------------------------------------------


async def test_sqlite_explicit_empty_arrays_clear_collections_and_revoke_scoped_sessions(
    tmp_path, monkeypatch
):
    """显式提交空数组清空全部授权集合，保留原密钥与绑定类型，并撤销持有已移除范围的会话和批准。"""
    db_file = (tmp_path / "oauth2_clear.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        _create_oauth2_tables(sync_engine)
        _seed_admin_and_revision(sync_engine)
    finally:
        sync_engine.dispose()

    _install_cache_stubs(monkeypatch)
    runtime_app = _create_sqlite_runtime_app(tmp_path, db_file)

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            client_service = application.container.get(OAuth2ClientService)
            token_service = application.container.get(OAuth2TokenService)
            approve_service = application.container.get(OAuth2ApproveService)
            workloads = application.container.get(SystemWorkloadService)
            app_id = application.container.get(SecuritySettings).application_id
            http_app = _build_client_http_app(client_service)

            client_pk = await client_service.create_oauth2_client(
                OAuth2ClientSaveReqVO.model_validate(_client_create_payload())
            )
            created = await client_service.get_oauth2_client(client_pk)
            assert created is not None
            initial_rev = created.credential_revision

            with RequestContext.bind(_request_connection(), "oauth2-clear", "127.0.0.1"):
                async with workloads.scope("system.auth"):
                    scoped_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract", ["user.read"]
                    )
                    unscoped_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract", []
                    )
                assert (
                    await approve_service.update_after_approval(
                        1001,
                        UserTypeEnum.ADMIN.code,
                        "app-update-contract",
                        {"user.read": True, "user.write": True},
                    )
                    is True
                )

                async with AsyncClient(
                    transport=ASGITransport(app=http_app), base_url="http://test"
                ) as http_client:
                    resp = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            scopes=[],
                            autoApproveScopes=[],
                            authorities=[],
                            resourceIds=[],
                            credentialRevision=initial_rev,
                        ),
                    )
                assert resp.status_code == 200
                assert resp.json()["code"] == 0, resp.text

                updated = await client_service.get_oauth2_client(client_pk)
                assert updated is not None
                assert updated.scopes == []
                assert updated.auto_approve_scopes == []
                assert updated.authorities == []
                assert updated.resource_ids == []
                assert updated.user_type == UserTypeEnum.ADMIN.code
                assert updated.secret == VALID_SECRET
                assert updated.credential_revision == initial_rev + 1

                scoped_session = await token_service.resolve_session(
                    OpaqueToken.digest(scoped_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert scoped_session is not None and scoped_session.revoked is True
                unscoped_session = await token_service.resolve_session(
                    OpaqueToken.digest(unscoped_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert unscoped_session is not None and unscoped_session.revoked is False
                assert (
                    await approve_service.get_approve_list(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract"
                    )
                    == []
                )


# ---------------------------------------------------------------------------
# 3. 绑定切换按预期撤销（及同绑定元数据更新保留会话、版本 0 合法）
# ---------------------------------------------------------------------------


async def test_sqlite_binding_switch_revokes_incompatible_sessions_and_approvals(
    tmp_path, monkeypatch
):
    """切换客户端绑定主体类型（ADMIN -> MEMBER）撤销原主体令牌、授权码与批准；保留绑定仅改元数据时不撤销。"""
    db_file = (tmp_path / "oauth2_binding.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        _create_oauth2_tables(sync_engine)
        _seed_admin_and_revision(sync_engine)
    finally:
        sync_engine.dispose()

    _install_cache_stubs(monkeypatch)
    runtime_app = _create_sqlite_runtime_app(tmp_path, db_file)

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            client_service = application.container.get(OAuth2ClientService)
            token_service = application.container.get(OAuth2TokenService)
            approve_service = application.container.get(OAuth2ApproveService)
            grant_service = application.container.get(OAuth2GrantService)
            workloads = application.container.get(SystemWorkloadService)
            app_id = application.container.get(SecuritySettings).application_id
            http_app = _build_client_http_app(client_service)

            client_pk = await client_service.create_oauth2_client(
                OAuth2ClientSaveReqVO.model_validate(_client_create_payload())
            )
            created = await client_service.get_oauth2_client(client_pk)
            assert created is not None
            rev_1 = created.credential_revision

            with RequestContext.bind(_request_connection(), "oauth2-binding", "127.0.0.1"):
                async with workloads.scope("system.auth"):
                    admin_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract", ["user.read"]
                    )
                    pending_code = await grant_service.grant_authorization_code_for_code(
                        1001,
                        UserTypeEnum.ADMIN.code,
                        "app-update-contract",
                        ["user.read"],
                        "https://example.test/callback",
                        "st-bind",
                    )
                assert (
                    await approve_service.update_after_approval(
                        1001,
                        UserTypeEnum.ADMIN.code,
                        "app-update-contract",
                        {"user.read": True},
                    )
                    is True
                )

                # 先做同绑定元数据更新：保留会话与批准，推进版本号
                async with AsyncClient(
                    transport=ASGITransport(app=http_app), base_url="http://test"
                ) as http_client:
                    meta_resp = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            name="契约应用改名",
                            credentialRevision=rev_1,
                        ),
                    )
                assert meta_resp.json()["code"] == 0, meta_resp.text
                after_meta = await client_service.get_oauth2_client(client_pk)
                assert after_meta is not None and after_meta.credential_revision == rev_1 + 1
                still_alive = await token_service.resolve_session(
                    OpaqueToken.digest(admin_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert still_alive is not None and still_alive.revoked is False

                # 切换绑定为 MEMBER：立即撤销原 ADMIN 令牌、待兑换授权码与批准记录
                async with AsyncClient(
                    transport=ASGITransport(app=http_app), base_url="http://test"
                ) as http_client:
                    switch_resp = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            name="会员应用",
                            userType=UserTypeEnum.MEMBER.code,
                            credentialRevision=after_meta.credential_revision,
                        ),
                    )
                assert switch_resp.json()["code"] == 0, switch_resp.text
                after_switch = await client_service.get_oauth2_client(client_pk)
                assert after_switch is not None
                assert after_switch.user_type == UserTypeEnum.MEMBER.code
                assert after_switch.credential_revision == rev_1 + 2

                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(admin_token.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    is None
                )
                with pytest.raises(SecurityException) as refresh_err:
                    await token_service.refresh_access_token(
                        admin_token.refresh_token, "app-update-contract", domain="admin"
                    )
                assert refresh_err.value.error_code is SecurityErrorCodes.REVOKED
                with pytest.raises(ServiceException):
                    await grant_service.grant_authorization_code_for_access_token(
                        "app-update-contract",
                        pending_code,
                        "https://example.test/callback",
                        "st-bind",
                    )
                with pytest.raises(ServiceException) as approve_mismatch:
                    await approve_service.get_approve_list(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract"
                    )
                assert (
                    approve_mismatch.value.error_code
                    is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
                )
                # 切回 ADMIN 后确认历史批准记录已被真实清除，不会复活
                async with AsyncClient(
                    transport=ASGITransport(app=http_app), base_url="http://test"
                ) as http_client:
                    back_resp = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            name="恢复管理应用",
                            userType=UserTypeEnum.ADMIN.code,
                            credentialRevision=after_switch.credential_revision,
                        ),
                    )
                assert back_resp.json()["code"] == 0, back_resp.text
                assert (
                    await approve_service.get_approve_list(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract"
                    )
                    == []
                )


async def test_update_accepts_zero_revision_and_migrates_legacy_untyped_client_to_admin():
    """读取版本 0 合法且推进版本；历史 user_type=None 记录显式绑定为 ADMIN 时不误撤销管理员会话。"""
    service = OAuth2ClientServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    legacy = OAuth2ClientDO(
        id=201,
        client_id="legacy-admin",
        secret=VALID_SECRET,
        name="历史管理应用",
        logo=VALID_LOGO,
        status=StatusEnum.ENABLE.code,
        user_type=None,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/callback"],
        authorized_grant_types=["authorization_code"],
        scopes=["user.read"],
        auto_approve_scopes=None,
        authorities=None,
        resource_ids=None,
        credential_revision=0,
    )
    service.oauth2_client_mapper = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=legacy),
        select_by_client_id=AsyncMock(return_value=legacy),
        update_by_id=AsyncMock(),
        update_by_condition=AsyncMock(return_value=1),
    )
    service.oauth2_code_mapper = SimpleNamespace(
        select_unconsumed_by_client_ids=AsyncMock(return_value=[]),
        consume_by_ids=AsyncMock(),
        consume_unconsumed_by_client_ids=AsyncMock(),
    )
    service.oauth2_refresh_token_mapper = SimpleNamespace(
        select_active_by_client_ids=AsyncMock(return_value=[]),
        revoke_by_family_ids=AsyncMock(),
    )
    service.oauth2_access_token_mapper = SimpleNamespace(
        select_active_by_client_ids=AsyncMock(return_value=[]),
        select_digests_by_family_ids=AsyncMock(return_value=[]),
        revoke_by_family_ids=AsyncMock(),
    )
    service.oauth2_approve_mapper = SimpleNamespace(
        delete_by_client_record_id=AsyncMock(),
        delete_by_client_record_id_and_user_types=AsyncMock(),
        delete_by_client_record_id_and_scopes=AsyncMock(),
    )
    service.oauth2_token_cache = SimpleNamespace(delete_many=AsyncMock())

    app = _build_client_http_app(
        SimpleNamespace(
            update_oauth2_client=lambda req: inspect.unwrap(
                OAuth2ClientServiceImpl.update_oauth2_client
            )(service, req)
        )
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        resp = await http_client.put(
            "/oauth2/client/update",
            json=_client_update_payload(
                id="201",
                clientId="legacy-admin",
                userType=UserTypeEnum.ADMIN.code,
                authorizedGrantTypes=["authorization_code"],
                scopes=["user.read"],
                autoApproveScopes=[],
                authorities=[],
                resourceIds=[],
                credentialRevision=0,
            ),
        )
    assert resp.json()["code"] == 0, resp.text
    written = service.oauth2_client_mapper.update_by_id.await_args.args[0]
    assert written.user_type == UserTypeEnum.ADMIN.code
    assert written.auto_approve_scopes == []
    assert written.authorities == []
    assert written.resource_ids == []
    # 不兼容类型只包含 MEMBER 与 CLIENT，不包含 ADMIN
    called_types = (
        service.oauth2_approve_mapper.delete_by_client_record_id_and_user_types.await_args.args[1]
    )
    assert called_types == {UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code}


# ---------------------------------------------------------------------------
# 4. 旧版本覆盖返回冲突（409），零写入、零撤销、零缓存清理回调
# ---------------------------------------------------------------------------


async def test_stale_revision_returns_conflict_with_zero_writes_unit():
    """锁内比对发现 credential_revision 不一致时返回 CONFLICT，不写库、不撤销、不注册提交后回调。"""
    service = OAuth2ClientServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    current = OAuth2ClientDO(
        id=301,
        client_id="app-conflict",
        secret=VALID_SECRET,
        name="最新名称",
        logo=VALID_LOGO,
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.MEMBER.code,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/callback"],
        authorized_grant_types=["authorization_code"],
        scopes=["member.read"],
        auto_approve_scopes=["member.read"],
        authorities=["member:read"],
        resource_ids=["res-1"],
        credential_revision=5,
    )
    service.oauth2_client_mapper = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=current),
        select_by_client_id=AsyncMock(return_value=current),
        update_by_id=AsyncMock(),
        update_by_condition=AsyncMock(return_value=1),
    )
    service.oauth2_code_mapper = SimpleNamespace(
        consume_unconsumed_by_client_ids=AsyncMock(),
        select_unconsumed_by_client_ids=AsyncMock(),
        consume_by_ids=AsyncMock(),
    )
    service.oauth2_refresh_token_mapper = SimpleNamespace(
        select_active_by_client_ids=AsyncMock(),
        revoke_by_family_ids=AsyncMock(),
    )
    service.oauth2_access_token_mapper = SimpleNamespace(
        select_active_by_client_ids=AsyncMock(),
        revoke_by_family_ids=AsyncMock(),
    )
    service.oauth2_approve_mapper = SimpleNamespace(
        delete_by_client_record_id=AsyncMock(),
        delete_by_client_record_id_and_user_types=AsyncMock(),
        delete_by_client_record_id_and_scopes=AsyncMock(),
    )
    service.oauth2_token_cache = SimpleNamespace(delete_many=AsyncMock())

    app = _build_client_http_app(
        SimpleNamespace(
            update_oauth2_client=lambda req: inspect.unwrap(
                OAuth2ClientServiceImpl.update_oauth2_client
            )(service, req)
        )
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        resp = await http_client.put(
            "/oauth2/client/update",
            json=_client_update_payload(
                id="301",
                clientId="app-conflict-renamed",
                name="过期名称",
                status=StatusEnum.DISABLE.code,
                userType=UserTypeEnum.ADMIN.code,
                scopes=[],
                autoApproveScopes=[],
                authorities=[],
                resourceIds=[],
                credentialRevision=4,
            ),
        )

    assert resp.status_code == 200
    assert resp.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code
    service.oauth2_client_mapper.select_by_id_for_update.assert_awaited_once_with(301)
    service.oauth2_client_mapper.select_by_client_id.assert_not_awaited()
    service.oauth2_client_mapper.update_by_condition.assert_not_awaited()
    service.oauth2_client_mapper.update_by_id.assert_not_awaited()
    service.database.after_commit.assert_not_called()
    service.oauth2_code_mapper.consume_unconsumed_by_client_ids.assert_not_awaited()
    service.oauth2_approve_mapper.delete_by_client_record_id.assert_not_awaited()
    service.oauth2_approve_mapper.delete_by_client_record_id_and_user_types.assert_not_awaited()
    service.oauth2_approve_mapper.delete_by_client_record_id_and_scopes.assert_not_awaited()


async def test_cas_update_zero_rows_returns_conflict_before_entity_write():
    """条件版本递增命中 0 行时返回 CONFLICT，且不执行 update_by_id 与会话撤销。"""
    service = OAuth2ClientServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    current = OAuth2ClientDO(
        id=302,
        client_id="app-cas",
        secret=VALID_SECRET,
        name="并发应用",
        logo=VALID_LOGO,
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.ADMIN.code,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/callback"],
        authorized_grant_types=["authorization_code"],
        scopes=["user.read"],
        auto_approve_scopes=[],
        authorities=[],
        resource_ids=[],
        credential_revision=2,
    )
    service.oauth2_client_mapper = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=current),
        select_by_client_id=AsyncMock(return_value=current),
        update_by_id=AsyncMock(),
        update_by_condition=AsyncMock(return_value=0),
    )
    service.oauth2_approve_mapper = SimpleNamespace(
        delete_by_client_record_id=AsyncMock(),
        delete_by_client_record_id_and_user_types=AsyncMock(),
        delete_by_client_record_id_and_scopes=AsyncMock(),
    )

    app = _build_client_http_app(
        SimpleNamespace(
            update_oauth2_client=lambda req: inspect.unwrap(
                OAuth2ClientServiceImpl.update_oauth2_client
            )(service, req)
        )
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        resp = await http_client.put(
            "/oauth2/client/update",
            json=_client_update_payload(
                id="302",
                clientId="app-cas",
                authorizedGrantTypes=["authorization_code"],
                scopes=[],
                autoApproveScopes=[],
                authorities=[],
                resourceIds=[],
                credentialRevision=2,
            ),
        )

    assert resp.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code
    service.oauth2_client_mapper.update_by_condition.assert_awaited_once()
    service.oauth2_client_mapper.update_by_id.assert_not_awaited()
    service.database.after_commit.assert_not_called()
    service.oauth2_approve_mapper.delete_by_client_record_id_and_scopes.assert_not_awaited()


async def test_sqlite_stale_update_conflict_preserves_latest_db_row_and_active_sessions(
    tmp_path, monkeypatch
):
    """端到端模拟两个编辑者先后保存：后提交的旧版本返回 409，数据库配置与存量会话零变更。"""
    db_file = (tmp_path / "oauth2_conflict.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        _create_oauth2_tables(sync_engine)
        _seed_admin_and_revision(sync_engine)
    finally:
        sync_engine.dispose()

    deleted_cache_keys, _revoked_digests = _install_cache_stubs(monkeypatch)
    runtime_app = _create_sqlite_runtime_app(tmp_path, db_file)

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            client_service = application.container.get(OAuth2ClientService)
            token_service = application.container.get(OAuth2TokenService)
            workloads = application.container.get(SystemWorkloadService)
            app_id = application.container.get(SecuritySettings).application_id
            http_app = _build_client_http_app(client_service)

            client_pk = await client_service.create_oauth2_client(
                OAuth2ClientSaveReqVO.model_validate(_client_create_payload())
            )
            with RequestContext.bind(_request_connection(), "oauth2-conflict", "127.0.0.1"):
                async with workloads.scope("system.auth"):
                    narrow_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "app-update-contract", ["user.read"]
                    )

                async with AsyncClient(
                    transport=ASGITransport(app=http_app), base_url="http://test"
                ) as http_client:
                    # 两个操作者同时读取版本 rev_read
                    detail_resp = await http_client.get(
                        "/oauth2/client/get", params={"id": str(client_pk)}
                    )
                    assert detail_resp.json()["code"] == 0
                    rev_read = detail_resp.json()["data"]["credentialRevision"]

                    # 操作者 A 缩权保存成功，版本推进到 rev_read + 1
                    first = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            name="操作者A新名称",
                            scopes=["user.read"],
                            autoApproveScopes=["user.read"],
                            authorities=["system:user:query"],
                            resourceIds=["res-1"],
                            credentialRevision=rev_read,
                        ),
                    )
                    assert first.json()["code"] == 0, first.text
                    cache_count_after_first = len(deleted_cache_keys)

                    # 操作者 B 用过期版本尝试改回宽权限并切换为 MEMBER，必须返回 409 且零写入
                    stale = await http_client.put(
                        "/oauth2/client/update",
                        json=_client_update_payload(
                            id=str(client_pk),
                            name="操作者B过期覆盖",
                            userType=UserTypeEnum.MEMBER.code,
                            scopes=["user.read", "user.write"],
                            autoApproveScopes=[],
                            authorities=[],
                            resourceIds=[],
                            credentialRevision=rev_read,
                        ),
                    )
                    assert stale.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code

                assert len(deleted_cache_keys) == cache_count_after_first
                stored = await client_service.get_oauth2_client(client_pk)
                assert stored is not None
                assert stored.name == "操作者A新名称"
                assert stored.user_type == UserTypeEnum.ADMIN.code
                assert stored.scopes == ["user.read"]
                assert stored.authorities == ["system:user:query"]
                assert stored.resource_ids == ["res-1"]
                assert stored.credential_revision == rev_read + 1

                session = await token_service.resolve_session(
                    OpaqueToken.digest(narrow_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert session is not None and session.revoked is False


@pytest.mark.parametrize("clear", [False, True])
async def test_client_update_optional_metadata(clear):
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
        OAuth2ClientUpdateReqVO,
    )

    payload = _client_update_payload()
    for field in ("description", "additionalInformation"):
        if clear:
            payload[field] = None
        else:
            del payload[field]
    request = OAuth2ClientUpdateReqVO.model_validate(payload)
    old = dict(description="旧描述", additional_information='{"env":"test"}')
    row = OAuth2ClientDO(
        id=request.id,
        client_id=request.client_id,
        secret=VALID_SECRET,
        user_type=request.user_type,
        scopes=request.scopes,
        authorized_grant_types=request.authorized_grant_types,
        credential_revision=1,
        **old,
    )
    service = OAuth2ClientServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    service._lock_exists = AsyncMock(return_value=row)
    service._validate_client_id_unique = AsyncMock()
    service.oauth2_client_mapper = SimpleNamespace(
        update_by_condition=AsyncMock(return_value=1), update_by_id=AsyncMock()
    )
    await inspect.unwrap(service.update_oauth2_client)(service, request)
    written = service.oauth2_client_mapper.update_by_id.await_args.args[0]
    assert written.secret == VALID_SECRET
    for field, value in old.items():
        assert (old | vars(written))[field] == (None if clear else value)
