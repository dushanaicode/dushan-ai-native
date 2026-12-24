"""OAuth2 客户端绑定、缩权、批准身份隔离与输入契约回归测试。"""

from __future__ import annotations

import asyncio
import inspect
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import yaml
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import create_engine, insert
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    bind_application_database,
    owned_mysql_checkout,
    owned_mysql_engine,
)
from fixtures.resource_ownership import owned_mysql_database
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecuritySettings,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import RequestContext
from module_system.api.oauth2.dto.oauth2_client_dto import OAuth2ClientDTO
from module_system.controller.admin.oauth2.oauth2_client_controller import (
    Oauth2ClientController,
    oauth2_client_controller,
)
from module_system.controller.admin.oauth2.oauth2_open_controller import Oauth2OpenController
from module_system.controller.admin.oauth2.oauth2_user_controller import (
    Oauth2UserController,
    oauth2_user_controller,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
    OAuth2ClientSaveReqVO,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
    OAuth2ClientUpdateReqVO,
)
from module_system.controller.admin.oauth2.vo.open.oauth2_authorize_info_req_vo import (
    OAuth2AuthorizeInfoReqVO,
)
from module_system.controller.admin.oauth2.vo.open.oauth2_authorize_req_vo import (
    OAuth2AuthorizeReqVO,
)
from module_system.controller.admin.oauth2.vo.open.oauth2_token_req_vo import OAuth2TokenReqVO
from module_system.controller.admin.oauth2.vo.user.oauth2_user_update_req_vo import (
    OAuth2UserUpdateReqVO,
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
from module_system.definitions.enums.oauth2.oauth2_grant_type_enum import OAuth2GrantTypeEnum
from module_system.service.oauth2.oauth2_approve_service import OAuth2ApproveService
from module_system.service.oauth2.oauth2_approve_service_impl import OAuth2ApproveServiceImpl
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.service.oauth2.oauth2_client_service_impl import OAuth2ClientServiceImpl
from module_system.service.oauth2.oauth2_grant_service import OAuth2GrantService
from module_system.service.oauth2.oauth2_grant_service_impl import OAuth2GrantServiceImpl
from module_system.service.oauth2.oauth2_session_service_impl import OAuth2SessionServiceImpl
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.util.oauth2.oauth2_utils import OAuth2Utils

VALID_SECRET = "OAuth2-Client-Secret-1234567890!AaBb"
VALID_LOGO = "https://example.test/assets/client-logo.png"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _client_dto(**overrides) -> OAuth2ClientDTO:
    payload = {
        "id": 101,
        "client_id": "app-primary",
        "secret": VALID_SECRET,
        "name": "主应用",
        "logo": VALID_LOGO,
        "status": StatusEnum.ENABLE.code,
        "user_type": UserTypeEnum.ADMIN.code,
        "credential_revision": 1,
        "access_token_validity_seconds": 1800,
        "refresh_token_validity_seconds": 86400,
        "redirect_uris": ["https://example.test/callback"],
        "authorized_grant_types": [
            "authorization_code",
            "implicit",
            "password",
            "refresh_token",
        ],
        "scopes": ["user.read", "user.write"],
        "auto_approve_scopes": [],
        "additional_information": None,
    }
    payload.update(overrides)
    return OAuth2ClientDTO(**payload)


def _client_save_payload(**overrides) -> dict:
    payload = {
        "clientId": "app-primary",
        "secret": VALID_SECRET,
        "name": "主应用",
        "logo": VALID_LOGO,
        "description": "测试客户端",
        "status": StatusEnum.ENABLE.code,
        "userType": UserTypeEnum.ADMIN.code,
        "accessTokenValiditySeconds": 1800,
        "refreshTokenValiditySeconds": 86400,
        "redirectUris": ["https://example.test/callback"],
        "authorizedGrantTypes": [
            "authorization_code",
            "implicit",
            "password",
            "refresh_token",
        ],
        "scopes": ["user.read", "user.write"],
        "autoApproveScopes": [],
    }
    payload.update(overrides)
    return payload


def _client_update_payload(**overrides) -> dict:
    payload = _client_save_payload(
        id="101",
        secret=None,
        authorities=[],
        resourceIds=[],
    )
    payload.update(overrides)
    return payload


def _admin_session_facts(**overrides) -> dict:
    facts = {
        "id": 5001,
        "token_digest": OpaqueToken.digest("T" * 40),
        "family_id": "fam-admin-1",
        "user_id": 1001,
        "user_type": UserTypeEnum.ADMIN.code,
        "client_id": "app-primary",
        "scopes": ["user.read"],
        "credential_revision": 1,
        "revoked": False,
        "expires_time": _now() + timedelta(hours=1),
        "client_record_id": 101,
        "client_status": StatusEnum.ENABLE.code,
        "client_user_type": UserTypeEnum.ADMIN.code,
        "current_client_credential_revision": 1,
        "account_status": StatusEnum.ENABLE.code,
        "current_user_credential_revision": 1,
        "user_authorization_revision": 1,
        "account_dept_id": 10,
        "global_revision": 1,
    }
    facts.update(overrides)
    return facts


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
        table.create(sync_engine, checkfirst=False)


def _create_oauth2_runtime_app(
    folder: Path, *, db_url: str, redis_port: int | None, enable_cache: bool
):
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
        snowflake_machine_id=921,
        sources=[
            {
                "name": "primary",
                "url": db_url,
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
    if enable_cache:
        models["cache"].update(enabled=True, host="127.0.0.1", port=redis_port)
    else:
        models["cache"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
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


def _seed_admin_and_revision(sync_engine) -> None:
    now = _now()
    with sync_engine.begin() as conn:
        conn.execute(
            insert(AuthorizationRevisionDO).values(
                id=1,
                revision=1,
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        conn.execute(
            insert(AdminUserDO).values(
                id=1001,
                username="oauth_admin",
                password="encoded-password",
                nickname="管理甲",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                authorization_revision=1,
                must_change_password=False,
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )


def _request_connection() -> HTTPConnection:
    return HTTPConnection(
        {
            "type": "http",
            "headers": [
                (
                    b"user-agent",
                    b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
                )
            ],
        }
    )


# ---------------------------------------------------------------------------
# 1. 开放资料更新接口禁止写入邮箱与手机号
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("email", "attacker@example.test"),
        ("email", None),
        ("mobile", "13900001111"),
        ("mobile", None),
    ],
)
def test_oauth2_user_update_vo_rejects_recovery_channels(field: str, value):
    """开放资料更新请求模型拒绝任何邮箱或手机号字段（包括显式空值）。"""
    assert "email" not in OAuth2UserUpdateReqVO.model_fields
    assert "mobile" not in OAuth2UserUpdateReqVO.model_fields
    with pytest.raises(ValidationError) as exc_info:
        OAuth2UserUpdateReqVO.model_validate({"nickname": "合法昵称", field: value})
    assert exc_info.value.errors()[0]["loc"] == (field,)


@pytest.mark.unit
async def test_oauth2_user_update_http_endpoint_blocks_recovery_channels_at_boundary():
    """开放资料更新接口在请求校验边界返回 422 并报告禁用字段，正常资料可更新。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)
    app.include_router(oauth2_user_controller)

    admin_user_service = SimpleNamespace(update_user_profile=AsyncMock())
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1001"))
    params = inspect.signature(Oauth2UserController.update_user_info).parameters
    app.dependency_overrides[params["admin_user_service"].default.dependency] = lambda: (
        admin_user_service
    )
    app.dependency_overrides[params["security"].default.dependency] = lambda: security

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        rejected = await client.put(
            "/oauth2/user/update",
            json={"nickname": "管理甲", "email": "new@example.test", "mobile": "13800138000"},
        )
        assert rejected.status_code == 200
        body = rejected.json()
        assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        field_names = {item["field"] for item in body["error"]["fields"]}
        assert {"email", "mobile"} <= field_names
        admin_user_service.update_user_profile.assert_not_awaited()

        accepted = await client.put(
            "/oauth2/user/update",
            json={"nickname": "管理甲新昵称", "sex": 1},
        )
        assert accepted.status_code == 200
        assert accepted.json()["code"] == 0
        admin_user_service.update_user_profile.assert_awaited_once()


# ---------------------------------------------------------------------------
# 2. 图标原值更新校验契约（捕获字段名与合法图标原样更新）
# ---------------------------------------------------------------------------


@pytest.mark.unit
async def test_oauth2_client_update_http_reports_logo_field_on_empty_and_accepts_valid_url():
    """客户端更新接口对空图标返回 422 且明确字段名为 logo，合法图标可原样更新。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)
    app.include_router(oauth2_client_controller)

    client_service = SimpleNamespace(update_oauth2_client=AsyncMock())
    params = inspect.signature(Oauth2ClientController.update_oauth2_client).parameters
    app.dependency_overrides[params["oauth2_client_service"].default.dependency] = lambda: (
        client_service
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        revision = _client_dto().credential_revision
        empty_logo_payload = _client_update_payload(
            id="101", secret=None, logo="", credentialRevision=revision
        )
        rejected = await client.put("/oauth2/client/update", json=empty_logo_payload)
        assert rejected.status_code == 200
        rejected_body = rejected.json()
        assert rejected_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        assert [item["field"] for item in rejected_body["error"]["fields"]] == ["logo"]
        client_service.update_oauth2_client.assert_not_awaited()

        valid_logo_payload = _client_update_payload(
            id="101",
            secret=None,
            logo=VALID_LOGO,
            accessTokenValiditySeconds=20,
            credentialRevision=revision,
        )
        accepted = await client.put("/oauth2/client/update", json=valid_logo_payload)
        assert accepted.status_code == 200
        assert accepted.json()["code"] == 0
        client_service.update_oauth2_client.assert_awaited_once()


# ---------------------------------------------------------------------------
# 3. 初签与开放授权入口的主体/客户端类型与范围限制
# ---------------------------------------------------------------------------


@pytest.mark.unit
async def test_subject_rejects_client_principal_on_untyped_client_and_cross_type_bindings():
    """机器主体必须绑定 CLIENT 类型客户端；管理员与会员不得跨越不兼容客户端类型签发。"""
    service = OAuth2TokenServiceImpl()
    service.authentication = SimpleNamespace(
        user_by_id=AsyncMock(
            return_value=SimpleNamespace(
                id=1001,
                username="admin",
                nickname="管理员",
                avatar=None,
                dept_id=10,
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
            )
        )
    )

    untyped_client = _client_dto(id=201, user_type=None)
    member_client = _client_dto(id=202, user_type=UserTypeEnum.MEMBER.code)
    machine_client = _client_dto(id=203, user_type=UserTypeEnum.CLIENT.code)

    with pytest.raises(SecurityException) as exc_client_untyped:
        await service._subject(201, UserTypeEnum.CLIENT.code, untyped_client)
    assert exc_client_untyped.value.error_code is SecurityErrorCodes.INVALID

    with pytest.raises(SecurityException) as exc_admin_member:
        await service._subject(1001, UserTypeEnum.ADMIN.code, member_client)
    assert exc_admin_member.value.error_code is SecurityErrorCodes.INVALID

    with pytest.raises(SecurityException) as exc_admin_machine:
        await service._subject(1001, UserTypeEnum.ADMIN.code, machine_client)
    assert exc_admin_machine.value.error_code is SecurityErrorCodes.INVALID

    rev, info = await service._subject(203, UserTypeEnum.CLIENT.code, machine_client)
    assert rev == machine_client.credential_revision
    assert info == {}


@pytest.mark.unit
async def test_grant_service_enforces_grant_type_scopes_redirect_and_user_type():
    """授权服务在简化模式、授权码发放/兑换、密码模式与客户端模式均强制校验客户端许可与主体类型。"""
    grants = OAuth2GrantServiceImpl()
    grants.oauth2_token_service = SimpleNamespace(create_access_token=AsyncMock())
    grants.oauth2_code_service = SimpleNamespace(create_authorization_code=AsyncMock())
    grants.oauth2_admin_auth_service = SimpleNamespace(
        authenticate=AsyncMock(return_value=SimpleNamespace(id=1001, must_change_password=False))
    )

    member_client = _client_dto(
        client_id="member-app",
        user_type=UserTypeEnum.MEMBER.code,
        authorized_grant_types=["implicit", "authorization_code", "password"],
        scopes=["user.read"],
    )
    grants.oauth2_client_service = SimpleNamespace(
        validate_client=AsyncMock(return_value=member_client)
    )

    with pytest.raises(ServiceException) as implicit_err:
        await inspect.unwrap(OAuth2GrantServiceImpl.grant_implicit)(
            grants, 1001, UserTypeEnum.ADMIN.code, "member-app", ["user.read"]
        )
    assert (
        implicit_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    )
    grants.oauth2_client_service.validate_client.assert_awaited_with(
        "member-app", grant_type=OAuth2GrantTypeEnum.IMPLICIT.code, scopes=["user.read"]
    )

    with pytest.raises(ServiceException) as code_err:
        await inspect.unwrap(OAuth2GrantServiceImpl.grant_authorization_code_for_code)(
            grants,
            1001,
            UserTypeEnum.ADMIN.code,
            "member-app",
            ["user.read"],
            "https://example.test/callback",
            "s1",
        )
    assert code_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    grants.oauth2_client_service.validate_client.assert_awaited_with(
        "member-app",
        grant_type=OAuth2GrantTypeEnum.AUTHORIZATION_CODE.code,
        scopes=["user.read"],
        redirect_uri="https://example.test/callback",
    )

    with pytest.raises(ServiceException) as pwd_err:
        await grants.grant_password(
            "admin", "secret", "member-app", ["user.read"], UserTypeEnum.ADMIN.code
        )
    assert pwd_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    grants.oauth2_client_service.validate_client.assert_awaited_with(
        "member-app", grant_type=OAuth2GrantTypeEnum.PASSWORD.code, scopes=["user.read"]
    )

    grants.oauth2_client_service.validate_client.reset_mock()
    with pytest.raises(ServiceException) as non_admin_pwd_err:
        await grants.grant_password(
            "admin", "secret", "member-app", ["user.read"], UserTypeEnum.MEMBER.code
        )
    assert (
        non_admin_pwd_err.value.error_code
        is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    )
    grants.oauth2_client_service.validate_client.assert_not_awaited()

    with pytest.raises(ServiceException) as cc_err:
        await inspect.unwrap(OAuth2GrantServiceImpl.grant_client_credentials)(
            grants, "member-app", ["user.read"]
        )
    assert cc_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_NOT_CLIENT_TYPE
    grants.oauth2_client_service.validate_client.assert_awaited_with(
        "member-app",
        grant_type=OAuth2GrantTypeEnum.CLIENT_CREDENTIALS.code,
        scopes=["user.read"],
    )
    grants.oauth2_token_service.create_access_token.assert_not_awaited()
    grants.oauth2_code_service.create_authorization_code.assert_not_awaited()


@pytest.mark.unit
async def test_grant_and_approve_write_entries_use_transactional_boundaries_and_grant_type():
    """授权写入口与批准写入口受事务边界保护，密码模式在签发事务内传递 grant_type 复核。"""
    assert hasattr(OAuth2GrantServiceImpl.grant_implicit, "__wrapped__")
    assert hasattr(OAuth2GrantServiceImpl.grant_authorization_code_for_code, "__wrapped__")
    assert hasattr(OAuth2GrantServiceImpl.grant_client_credentials, "__wrapped__")
    assert hasattr(OAuth2ApproveServiceImpl.save_approve, "__wrapped__")
    assert hasattr(OAuth2ApproveServiceImpl._auto_approve_in_transaction, "__wrapped__")

    grants = OAuth2GrantServiceImpl()
    admin_client = _client_dto(
        client_id="admin-app",
        user_type=UserTypeEnum.ADMIN.code,
        authorized_grant_types=["password"],
        scopes=["user.read"],
    )
    grants.oauth2_client_service = SimpleNamespace(
        validate_client=AsyncMock(return_value=admin_client)
    )
    grants.oauth2_admin_auth_service = SimpleNamespace(
        authenticate=AsyncMock(return_value=SimpleNamespace(id=1001, must_change_password=False))
    )
    grants.oauth2_token_service = SimpleNamespace(
        create_access_token=AsyncMock(return_value=SimpleNamespace(access_token="tok"))
    )

    await grants.grant_password(
        "admin", "secret", "admin-app", ["user.read"], UserTypeEnum.ADMIN.code
    )
    grants.oauth2_token_service.create_access_token.assert_awaited_once_with(
        1001,
        UserTypeEnum.ADMIN.code,
        "admin-app",
        ["user.read"],
        grant_type=OAuth2GrantTypeEnum.PASSWORD.code,
    )


@pytest.mark.unit
async def test_update_after_approval_rejects_malformed_scopes_before_validating_client():
    """批准写入在锁库校验客户端前先拒绝非法范围键或非布尔值。"""
    service = OAuth2ApproveServiceImpl()
    service.settings = SimpleNamespace(approve_expire_seconds=3600)
    service.client_service = SimpleNamespace(validate_client=AsyncMock())
    service.approve_mapper = SimpleNamespace(update=AsyncMock(), insert=AsyncMock())

    for bad_scopes in ({"user.read": 1}, {"user.read": "true"}, {"": True}, {"   ": False}):
        with pytest.raises(IllegalArgumentException):
            await inspect.unwrap(OAuth2ApproveServiceImpl.update_after_approval)(
                service,
                1001,
                UserTypeEnum.ADMIN.code,
                "app-primary",
                bad_scopes,  # type: ignore[arg-type]
            )
    service.client_service.validate_client.assert_not_awaited()
    service.approve_mapper.update.assert_not_awaited()
    service.approve_mapper.insert.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.parametrize("bad_user_type", [UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code])
async def test_open_authorize_and_approve_reject_incompatible_client_user_type(bad_user_type: int):
    """开放授权查询与提交入口拒绝非管理员兼容类型的客户端。"""
    client = _client_dto(user_type=bad_user_type)
    clients = SimpleNamespace(validate_client=AsyncMock(return_value=client))
    approvals = SimpleNamespace(
        get_approve_list=AsyncMock(),
        check_for_pre_approval=AsyncMock(),
        update_after_approval=AsyncMock(),
    )
    grants = SimpleNamespace(
        grant_authorization_code_for_code=AsyncMock(),
        grant_implicit=AsyncMock(),
    )
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1001"))

    with pytest.raises(ServiceException) as info_err:
        await Oauth2OpenController.authorize(
            req_vo=OAuth2AuthorizeInfoReqVO(client_id=client.client_id),
            oauth2_client_service=clients,
            oauth2_approve_service=approvals,
            security=security,
        )
    assert info_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    approvals.get_approve_list.assert_not_awaited()

    with pytest.raises(ServiceException) as submit_err:
        await Oauth2OpenController.approve_or_deny(
            req_vo=OAuth2AuthorizeReqVO(
                redirect_uri="https://example.test/callback",
                auto_approve=False,
                response_type="code",
                client_id=client.client_id,
                scope='{"user.read":true}',
                state="st-1",
            ),
            oauth2_grant_service=grants,
            oauth2_client_service=clients,
            oauth2_approve_service=approvals,
            security=security,
        )
    assert submit_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH
    approvals.update_after_approval.assert_not_awaited()
    grants.grant_authorization_code_for_code.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. 存量管理员会话实时校验客户端类型与版本缺失快失败
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("client_user_type", [UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code])
async def test_resolve_session_rejects_existing_admin_token_when_client_type_becomes_incompatible(
    client_user_type: int,
):
    """客户端类型变更为非管理员兼容类型后，存量管理员访问令牌解析立即失效。"""
    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member")
    )
    facts = _admin_session_facts(client_user_type=client_user_type)
    service.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=facts))

    session = await service.resolve_session(
        facts["token_digest"], application_id="admin", domain="admin"
    )
    assert session is None


@pytest.mark.unit
@pytest.mark.parametrize("client_user_type", [None, UserTypeEnum.ADMIN.code])
async def test_resolve_session_allows_compatible_admin_client_types_and_zero_revisions(
    client_user_type: int | None,
):
    """兼容管理员的客户端类型正常解析，且全局/个人授权版本 0 被合法保留。"""
    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    facts = _admin_session_facts(
        client_user_type=client_user_type,
        global_revision=0,
        user_authorization_revision=0,
    )
    service.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=facts))

    session = await service.resolve_session(
        facts["token_digest"], application_id="admin", domain="admin"
    )
    assert session is not None
    assert session.authorization_revision == "0:0"


@pytest.mark.unit
@pytest.mark.parametrize(
    "missing_field",
    ["global_revision", "user_authorization_revision"],
)
async def test_resolve_session_rejects_missing_authorization_revision(missing_field: str):
    """缺少全局授权版本或管理员授权版本时直接报错，禁止拼出 None 版本串。"""
    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    facts = _admin_session_facts(**{missing_field: None})
    service.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=facts))

    with pytest.raises(ValueError):
        await service.resolve_session(facts["token_digest"], application_id="admin", domain="admin")


# ---------------------------------------------------------------------------
# 5. 续期重验客户端范围与类型、审批身份模型与边界校验
# ---------------------------------------------------------------------------


@pytest.mark.unit
async def test_refresh_rejects_and_revokes_family_when_client_scopes_shrunk():
    """客户端缩权后，携带旧范围的刷新令牌续期被拒并整族撤销。"""
    refresh_secret = "R" * 48
    refresh_row = SimpleNamespace(
        id=901,
        token_digest=OpaqueToken.digest(refresh_secret),
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="app-primary",
        family_id="fam-shrink-1",
        credential_revision=1,
        revoked=False,
        consumed_time=None,
        expires_time=_now() + timedelta(hours=1),
        scopes=["user.read", "user.write"],
        application_id="admin",
        domain="admin",
    )
    shrunk_client = _client_dto(scopes=["user.read"])

    @asynccontextmanager
    async def fake_tx(propagation=None):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: refresh_row))
        )

    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    service.database = SimpleNamespace(transaction=fake_tx)
    service.clients = SimpleNamespace(validate_client=AsyncMock(return_value=shrunk_client))
    service._revoke_family = AsyncMock()
    service._issue = AsyncMock()

    with pytest.raises(ServiceException) as exc_info:
        await service._refresh_authenticated(refresh_secret, "app-primary", "admin")

    assert exc_info.value.error_code is ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER
    service._revoke_family.assert_awaited_once_with("fam-shrink-1")
    service._issue.assert_not_awaited()


@pytest.mark.unit
async def test_refresh_rejects_and_revokes_family_when_client_user_type_becomes_incompatible():
    """直接命中客户端类型不兼容分支时，刷新入口整族撤销并报 SecurityErrorCodes.INVALID。"""
    refresh_secret = "U" * 48
    refresh_row = SimpleNamespace(
        id=902,
        token_digest=OpaqueToken.digest(refresh_secret),
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="app-primary",
        family_id="fam-type-mismatch",
        credential_revision=1,
        revoked=False,
        consumed_time=None,
        expires_time=_now() + timedelta(hours=1),
        scopes=["user.read"],
        application_id="admin",
        domain="admin",
    )
    member_client = _client_dto(user_type=UserTypeEnum.MEMBER.code, scopes=["user.read"])

    @asynccontextmanager
    async def fake_tx(propagation=None):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: refresh_row))
        )

    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    service.database = SimpleNamespace(transaction=fake_tx)
    service.clients = SimpleNamespace(validate_client=AsyncMock(return_value=member_client))
    service._revoke_family = AsyncMock()
    service._issue = AsyncMock()

    with pytest.raises(SecurityException) as exc_info:
        await service._refresh_authenticated(refresh_secret, "app-primary", "admin")

    assert exc_info.value.error_code is SecurityErrorCodes.INVALID
    service._revoke_family.assert_awaited_once_with("fam-type-mismatch")
    service._issue.assert_not_awaited()


@pytest.mark.unit
async def test_refresh_locks_client_first_but_validates_token_before_client_business_errors():
    """刷新入口先锁客户端再锁刷新令牌，但先核令牌归属与重放，错 client_id 不暴露客户端状态。"""
    refresh_secret = "V" * 48
    refresh_row = SimpleNamespace(
        id=903,
        token_digest=OpaqueToken.digest(refresh_secret),
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="app-primary",
        family_id="fam-order-1",
        credential_revision=1,
        revoked=False,
        consumed_time=None,
        expires_time=_now() + timedelta(hours=1),
        scopes=["user.read"],
        application_id="admin",
        domain="admin",
    )
    executed_tables: list[str] = []

    async def fake_execute(stmt):
        tables = [table.name for table in stmt.get_final_froms()]
        executed_tables.extend(tables)
        assert stmt._for_update_arg is not None
        if "system_oauth2_refresh_token" in tables:
            return SimpleNamespace(scalar_one_or_none=lambda: refresh_row)
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    @asynccontextmanager
    async def fake_tx(propagation=None):
        yield SimpleNamespace(execute=AsyncMock(side_effect=fake_execute))

    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    service.database = SimpleNamespace(transaction=fake_tx)
    service.clients = SimpleNamespace(
        validate_client=AsyncMock(
            side_effect=ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        )
    )
    service._revoke_family = AsyncMock()

    with pytest.raises(SecurityException) as wrong_client_err:
        await service._refresh_authenticated(refresh_secret, "nonexistent-client", "admin")

    assert wrong_client_err.value.error_code is SecurityErrorCodes.INVALID
    assert executed_tables == ["system_oauth2_client", "system_oauth2_refresh_token"]
    service.clients.validate_client.assert_not_awaited()
    service._revoke_family.assert_not_awaited()

    # 已吊销刷新令牌即使对应客户端已不存在，也应返回 REVOKED 而非泄露 OAUTH2_CLIENT_NOT_EXISTS
    executed_tables.clear()
    refresh_row.revoked = True
    with pytest.raises(SecurityException) as revoked_err:
        await service._refresh_authenticated(refresh_secret, "app-primary", "admin")
    assert revoked_err.value.error_code is SecurityErrorCodes.REVOKED
    assert executed_tables == ["system_oauth2_client", "system_oauth2_refresh_token"]
    service.clients.validate_client.assert_not_awaited()
    service._revoke_family.assert_awaited_once_with("fam-order-1")


@pytest.mark.unit
def test_oauth2_approve_model_binds_immutable_client_record_id():
    """批准表模型声明非空 client_record_id、客户端外键及主体与客户端记录组合索引。"""
    columns = OAuth2ApproveDO.__table__.columns
    assert "client_record_id" in columns
    assert columns["client_record_id"].nullable is False

    fk_targets = {
        (fk.parent.name, fk.column.table.name, fk.column.name)
        for fk in OAuth2ApproveDO.__table__.foreign_keys
    }
    assert ("client_record_id", "system_oauth2_client", "id") in fk_targets

    indexes = {
        idx.name: tuple(col.name for col in idx.columns)
        for idx in OAuth2ApproveDO.__table__.indexes
    }
    assert indexes.get("ix_system_oauth2_approve_subject_client") == (
        "user_id",
        "user_type",
        "client_record_id",
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw_scope", "auto_approve"),
    [
        (None, False),
        ("", False),
        ("   ", False),
        ("{bad-json", False),
        ('["user.read"]', False),
        ("null", False),
        ('{"user.read": 1}', False),
        ('{"user.read": "true"}', False),
        ('{"user.read": null}', False),
        ('{"": true}', False),
        ('{"   ": true}', False),
        ('{"user.read": true, "user.read": false}', False),
        ('{"user.read": 1}', True),
    ],
)
async def test_approve_or_deny_rejects_malformed_or_missing_scope_decision(
    raw_scope: str | None, auto_approve: bool
):
    """授权提交入口区分未交与明确空决定，严格拒绝非法 JSON 与非布尔值。"""
    clients = SimpleNamespace(validate_client=AsyncMock(return_value=_client_dto()))
    approvals = SimpleNamespace(
        check_for_pre_approval=AsyncMock(),
        update_after_approval=AsyncMock(),
    )
    grants = SimpleNamespace(
        grant_authorization_code_for_code=AsyncMock(),
        grant_implicit=AsyncMock(),
    )
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1001"))

    with pytest.raises(ServiceException) as exc_info:
        await Oauth2OpenController.approve_or_deny(
            req_vo=OAuth2AuthorizeReqVO(
                redirect_uri="https://example.test/callback",
                auto_approve=auto_approve,
                response_type="code",
                client_id="app-primary",
                scope=raw_scope,
                state="st-1",
            ),
            oauth2_grant_service=grants,
            oauth2_client_service=clients,
            oauth2_approve_service=approvals,
            security=security,
        )
    assert exc_info.value.error_code is GlobalErrorCodeConstants.BAD_REQUEST
    assert "invalid_request" in exc_info.value.msg
    approvals.update_after_approval.assert_not_awaited()
    grants.grant_authorization_code_for_code.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("client_scopes", "expected_approved"),
    [
        (["user.read"], False),
        ([], True),
    ],
)
async def test_approve_service_empty_decision_only_allowed_for_scopeless_client(
    client_scopes: list[str], expected_approved: bool
):
    """空批准映射仅在客户端本身无任何授权范围时放行，有范围客户端必须拒绝。"""
    service = OAuth2ApproveServiceImpl()
    service.settings = SimpleNamespace(approve_expire_seconds=3600)
    service.client_service = SimpleNamespace(
        validate_client=AsyncMock(return_value=_client_dto(scopes=client_scopes))
    )
    service.approve_mapper = SimpleNamespace(
        select_list_by_user_id_and_user_type_and_client_record_id=AsyncMock(return_value=[]),
        update=AsyncMock(return_value=0),
        insert=AsyncMock(),
    )

    update_result = await inspect.unwrap(OAuth2ApproveServiceImpl.update_after_approval)(
        service, 1001, UserTypeEnum.ADMIN.code, "app-primary", {}
    )
    assert update_result is expected_approved

    pre_result = await service.check_for_pre_approval(
        1001, UserTypeEnum.ADMIN.code, "app-primary", []
    )
    assert pre_result is expected_approved


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"grant_type": "unknown"},
        {"grant_type": "implicit"},
        {"grant_type": "authorization_code", "redirect_uri": "https://example.test/cb"},
        {"grant_type": "authorization_code", "code": "c1"},
        {
            "grant_type": "authorization_code",
            "code": "   ",
            "redirect_uri": "https://example.test/cb",
        },
        {"grant_type": "password", "password": "secret"},
        {"grant_type": "password", "username": "admin"},
        {"grant_type": "password", "username": "   ", "password": "secret"},
        {"grant_type": "refresh_token"},
        {"grant_type": "refresh_token", "refresh_token": "   "},
    ],
)
def test_oauth2_token_req_vo_enforces_required_fields_per_grant_type(payload: dict):
    """令牌请求模型按授权模式校验必填字段，缺失或非法模式直接报 invalid_request。"""
    with pytest.raises(ValidationError) as exc_info:
        OAuth2TokenReqVO.model_validate(payload)
    assert "invalid_request" in str(exc_info.value)


@pytest.mark.unit
def test_oauth2_token_req_vo_accepts_valid_requests_per_grant_type():
    """各合法授权模式补齐必需参数时可通过请求模型校验。"""
    assert OAuth2TokenReqVO.model_validate({"grant_type": "client_credentials"}).grant_type == (
        "client_credentials"
    )
    assert (
        OAuth2TokenReqVO.model_validate(
            {"grant_type": "password", "username": "admin", "password": "pw"}
        ).username
        == "admin"
    )
    assert (
        OAuth2TokenReqVO.model_validate(
            {
                "grant_type": "authorization_code",
                "code": "code-1",
                "redirect_uri": "https://example.test/cb",
            }
        ).code
        == "code-1"
    )
    assert (
        OAuth2TokenReqVO.model_validate(
            {"grant_type": "refresh_token", "refresh_token": "rt-1"}
        ).refresh_token
        == "rt-1"
    )


@pytest.mark.unit
async def test_client_grant_error_translates_both_arguments_without_di(english_system_translator):
    app = FastAPI()
    GlobalExceptionHandler(translator=english_system_translator).register(app)

    @app.post("/client")
    async def save(request: OAuth2ClientSaveReqVO):
        pytest.fail("非法授权类型不应进入处理函数")

    allowed = [member.code for member in OAuth2GrantTypeEnum]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for locale, expected in (
            ("en-US", f"Invalid grant type 'badgrant'. Allowed values are {allowed}."),
            ("zh-CN", f"授权类型 'badgrant' 必须在指定范围 {allowed}"),
        ):
            response = await client.post(
                "/client",
                json=_client_save_payload(authorizedGrantTypes=["badgrant"]),
                headers={"Accept-Language": locale},
            )
            assert response.json()["error"]["fields"] == [
                {"field": "authorizedGrantTypes", "message": expected}
            ]


@pytest.mark.unit
def test_client_save_vo_does_not_swallow_unexpected_enum_errors(monkeypatch):
    """客户端授权类型校验直接使用枚举契约，不把意外程序异常包装为输入错误。"""
    from module_system.controller.admin.oauth2.vo.client import oauth2_client_save_req_vo

    with pytest.raises(ValidationError):
        OAuth2ClientSaveReqVO.model_validate(
            _client_save_payload(authorizedGrantTypes=["invalid_grant"])
        )

    original = oauth2_client_save_req_vo.InEnum.require_in_enum

    def _boom(**kwargs):
        if kwargs.get("enum_class") is OAuth2GrantTypeEnum:
            raise RuntimeError("unexpected enum failure")
        return original(**kwargs)

    monkeypatch.setattr(oauth2_client_save_req_vo.InEnum, "require_in_enum", _boom)
    with pytest.raises(RuntimeError, match="unexpected enum failure"):
        OAuth2ClientSaveReqVO.model_validate(_client_save_payload())


@pytest.mark.unit
async def test_session_service_raises_when_user_info_is_missing():
    """在线会话列表读取到缺失 user_info 的损坏记录时直接报错，不静默回退为空字典。"""
    service = OAuth2SessionServiceImpl()
    corrupted_row = SimpleNamespace(
        id=1,
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        token_digest="d" * 64,
        application_id="admin",
        domain="admin",
        family_id="fam-corrupted",
        user_info=None,
        create_time=_now(),
    )
    service.tokens = SimpleNamespace(select_list=AsyncMock(return_value=[corrupted_row]))
    service.users = SimpleNamespace(
        select_by_ids=AsyncMock(
            return_value=[
                SimpleNamespace(id=1001, username="admin", nickname="管理员", dept_id=None)
            ]
        )
    )
    service.departments = SimpleNamespace(select_by_ids=AsyncMock(return_value=[]))
    service.sessions = SimpleNamespace(
        resolve_session=AsyncMock(
            return_value=LoginSession(
                application_id="admin",
                domain="admin",
                token_digest="d" * 64,
                session_id="1",
                family_id="fam-corrupted",
                account_id="1001",
                realm=SecurityRealm.ACCOUNT,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                revoked=False,
                account_enabled=True,
                credential_revision=1,
                current_credential_revision=1,
                authorization_revision="1:1",
                scopes=frozenset(),
            )
        )
    )

    with pytest.raises(ValueError, match="用户信息"):
        await service.list_sessions()


@pytest.mark.unit
async def test_verify_token_and_build_user_info_require_explicit_known_user_type():
    """令牌核验入口要求显式主体类型，资料构建仅对 CLIENT 返回空字典，未知主体报错。"""
    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member")
    )

    sig = inspect.signature(OAuth2TokenServiceImpl.verify_token_and_get_user)
    assert sig.parameters["user_type"].default is inspect.Parameter.empty

    with pytest.raises(TypeError):
        await service.verify_token_and_get_user("T" * 40)  # type: ignore[call-arg]

    for bad_type in (None, 99, True):
        with pytest.raises(SecurityException) as verify_err:
            await service.verify_token_and_get_user("T" * 40, bad_type)  # type: ignore[arg-type]
        assert verify_err.value.error_code is SecurityErrorCodes.INVALID

        with pytest.raises(SecurityException) as build_err:
            await service.build_user_info(1001, bad_type)  # type: ignore[arg-type]
        assert build_err.value.error_code is SecurityErrorCodes.INVALID

    assert await service.build_user_info(203, UserTypeEnum.CLIENT.code) == {}


@pytest.mark.unit
async def test_validate_client_requires_non_null_grant_types_and_rejects_disallowed_grant():
    """validate_client 直接依赖 DTO 非空授权类型，数据库缺失时报错且拒绝未授权模式。"""
    service = OAuth2ClientServiceImpl()
    corrupted = OAuth2ClientDO(
        id=301,
        client_id="broken-client",
        secret=VALID_SECRET,
        name="损坏客户端",
        logo=VALID_LOGO,
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.ADMIN.code,
        credential_revision=1,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/cb"],
        authorized_grant_types=None,
        scopes=["user.read"],
    )
    service.oauth2_client_mapper = SimpleNamespace(
        select_by_client_id_for_validation=AsyncMock(return_value=corrupted)
    )
    with pytest.raises(ValueError, match="授权类型"):
        await service.validate_client("broken-client", grant_type="password")

    valid_row = OAuth2ClientDO(
        id=302,
        client_id="limited-client",
        secret=VALID_SECRET,
        name="受限客户端",
        logo=VALID_LOGO,
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.ADMIN.code,
        credential_revision=1,
        access_token_validity_seconds=1800,
        refresh_token_validity_seconds=86400,
        redirect_uris=["https://example.test/cb"],
        authorized_grant_types=["authorization_code"],
        scopes=["user.read"],
    )
    service.oauth2_client_mapper.select_by_client_id_for_validation = AsyncMock(
        return_value=valid_row
    )
    with pytest.raises(ServiceException) as exc_info:
        await service.validate_client("limited-client", grant_type="refresh_token")
    assert (
        exc_info.value.error_code
        is ErrorCodeConstants.OAUTH2_CLIENT_AUTHORIZED_GRANT_TYPE_NOT_EXISTS
    )


@pytest.mark.unit
async def test_resolve_session_rejects_client_token_when_record_id_or_type_mismatches():
    """机器令牌要求 client_record_id 与 user_id 一致且客户端类型保持 CLIENT。"""
    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    base = _admin_session_facts(
        user_id=203,
        user_type=UserTypeEnum.CLIENT.code,
        client_record_id=203,
        client_user_type=UserTypeEnum.CLIENT.code,
        current_user_credential_revision=None,
        account_status=None,
        user_authorization_revision=None,
    )
    service.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=base))
    valid_session = await service.resolve_session(
        base["token_digest"], application_id="admin", domain="admin"
    )
    assert valid_session is not None and valid_session.realm is SecurityRealm.CLIENT

    for mutated in (
        {**base, "client_record_id": 204},
        {**base, "client_user_type": UserTypeEnum.ADMIN.code},
        {**base, "client_user_type": None},
    ):
        service.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=mutated))
        assert (
            await service.resolve_session(
                mutated["token_digest"], application_id="admin", domain="admin"
            )
            is None
        )


@pytest.mark.unit
async def test_code_exchange_rejects_scopes_exceeding_shrunk_client():
    """授权码兑换时重验当前客户端许可范围，客户端缩权后拒绝签发令牌。"""
    grants = OAuth2GrantServiceImpl()
    grants.oauth2_client_service = SimpleNamespace(
        validate_client=AsyncMock(return_value=_client_dto(scopes=["user.read"]))
    )
    grants.oauth2_code_service = SimpleNamespace(
        consume_authorization_code=AsyncMock(
            return_value=SimpleNamespace(
                user_id=1001,
                user_type=UserTypeEnum.ADMIN.code,
                client_id="app-primary",
                scopes=["user.read", "user.write"],
            )
        )
    )
    grants.oauth2_token_service = SimpleNamespace(create_access_token=AsyncMock())

    with pytest.raises(ServiceException) as exc_info:
        await inspect.unwrap(OAuth2GrantServiceImpl.grant_authorization_code_for_access_token)(
            grants, "app-primary", "code-1", "https://example.test/callback", "s1"
        )
    assert exc_info.value.error_code is ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER
    grants.oauth2_token_service.create_access_token.assert_not_awaited()


@pytest.mark.unit
def test_oauth2_utils_removes_unused_get_user_info_helper():
    """已确认无调用方的 OAuth2Utils.get_user_info 工具方法应被移除。"""
    assert not hasattr(OAuth2Utils, "get_user_info")


# ---------------------------------------------------------------------------
# 6. 完整运行时端到端校验（离线 SQLite + 真实 MySQL 共享场景）
# ---------------------------------------------------------------------------


async def _run_full_oauth2_lifecycle_scenario(runtime_app) -> None:
    """在真实容器、事务、锁与完整服务链路上校验客户端类型变更、改名复用、缩权、撤销与原值更新。"""
    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            client_service = application.container.get(OAuth2ClientService)
            token_service = application.container.get(OAuth2TokenService)
            approve_service = application.container.get(OAuth2ApproveService)
            grant_service = application.container.get(OAuth2GrantService)
            workloads = application.container.get(SystemWorkloadService)
            app_id = application.container.get(SecuritySettings).application_id

            # 1) 创建可管理的客户端 A（ADMIN）
            client_a_id = await client_service.create_oauth2_client(
                OAuth2ClientSaveReqVO.model_validate(
                    _client_save_payload(
                        clientId="client-a",
                        userType=UserTypeEnum.ADMIN.code,
                        scopes=["user.read", "user.write"],
                    )
                )
            )

            with RequestContext.bind(_request_connection(), "oauth2-lifecycle", "127.0.0.1"):
                # 2) 初签两条管理员会话：完整范围（read+write）与窄范围（read）
                async with workloads.scope("system.auth"):
                    wide_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read", "user.write"]
                    )
                    narrow_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )

                # 3) 元数据/有效期更新（合法原图标、省略密钥）不吊销存量管理员会话
                client_a_before_meta = await client_service.get_oauth2_client(client_a_id)
                assert client_a_before_meta is not None
                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a",
                            secret=None,
                            logo=VALID_LOGO,
                            userType=UserTypeEnum.ADMIN.code,
                            accessTokenValiditySeconds=1200,
                            scopes=["user.read", "user.write"],
                            credentialRevision=client_a_before_meta.credential_revision,
                        )
                    )
                )
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(wide_token.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    is not None
                )
                stored_after_meta = await client_service.get_oauth2_client(client_a_id)
                assert stored_after_meta is not None
                assert stored_after_meta.secret == VALID_SECRET
                assert stored_after_meta.logo == VALID_LOGO

                # 4) 批准客户端 A 的 read+write，并发放待兑换授权码
                approved = await approve_service.update_after_approval(
                    1001,
                    UserTypeEnum.ADMIN.code,
                    "client-a",
                    {"user.read": True, "user.write": True},
                )
                assert approved is True
                assert (
                    await approve_service.check_for_pre_approval(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read", "user.write"]
                    )
                    is True
                )

                # 5) 缩权移除 user.write：含 user.write 的会话与批准立即失效，
                #    仅含 user.read 的会话可继续刷新。
                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a",
                            secret=None,
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                            credentialRevision=stored_after_meta.credential_revision,
                        )
                    )
                )
                wide_session = await token_service.resolve_session(
                    OpaqueToken.digest(wide_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert wide_session is not None and wide_session.revoked is True
                with pytest.raises(SecurityException) as wide_refresh_err:
                    await token_service.refresh_access_token(
                        wide_token.refresh_token, "client-a", domain="admin"
                    )
                assert wide_refresh_err.value.error_code is SecurityErrorCodes.REVOKED

                # 窄范围令牌仍然有效且可仅凭 refresh_token（client_id=None）刷新
                refreshed_narrow = await token_service.refresh_access_token(
                    narrow_token.refresh_token, None, domain="admin"
                )
                assert refreshed_narrow.client_id == "client-a"
                assert refreshed_narrow.scopes == ["user.read"]
                remaining_approves = await approve_service.get_approve_list(
                    1001, UserTypeEnum.ADMIN.code, "client-a"
                )
                assert {row.scope for row in remaining_approves} == {"user.read"}

                # 6) 更新请求拒绝将 userType 置空；切换为不兼容类型（ADMIN -> MEMBER）
                #    立即失效存量管理员会话并禁止续期。
                stored_after_shrink = await client_service.get_oauth2_client(client_a_id)
                assert stored_after_shrink is not None
                with pytest.raises(ValidationError):
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a",
                            secret=None,
                            userType=None,
                            scopes=["user.read"],
                            credentialRevision=stored_after_shrink.credential_revision,
                        )
                    )

                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a",
                            secret=None,
                            userType=UserTypeEnum.MEMBER.code,
                            scopes=["user.read"],
                            credentialRevision=stored_after_shrink.credential_revision,
                        )
                    )
                )
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(refreshed_narrow.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    is None
                )
                with pytest.raises(SecurityException):
                    await token_service.refresh_access_token(
                        refreshed_narrow.refresh_token, "client-a", domain="admin"
                    )

                # 7) 改回 ADMIN 后重新签发批准、授权码与会话，再改名并由新客户端 B 复用旧 client_id
                stored_as_member = await client_service.get_oauth2_client(client_a_id)
                assert stored_as_member is not None
                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a",
                            secret=None,
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                            credentialRevision=stored_as_member.credential_revision,
                        )
                    )
                )
                assert (
                    await approve_service.update_after_approval(
                        1001, UserTypeEnum.ADMIN.code, "client-a", {"user.read": True}
                    )
                    is True
                )
                async with workloads.scope("system.auth"):
                    pending_code = await grant_service.grant_authorization_code_for_code(
                        1001,
                        UserTypeEnum.ADMIN.code,
                        "client-a",
                        ["user.read"],
                        "https://example.test/callback",
                        "st-rename",
                    )
                    pre_rename_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )

                # 客户端 A 改名为 client-a-legacy
                stored_before_rename = await client_service.get_oauth2_client(client_a_id)
                assert stored_before_rename is not None
                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_a_id),
                            clientId="client-a-legacy",
                            secret=None,
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                            credentialRevision=stored_before_rename.credential_revision,
                        )
                    )
                )
                # 新客户端 B 复用标识 client-a
                client_b_id = await client_service.create_oauth2_client(
                    OAuth2ClientSaveReqVO.model_validate(
                        _client_save_payload(
                            clientId="client-a",
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                        )
                    )
                )
                assert client_b_id != client_a_id
                assert (
                    await approve_service.get_approve_list(
                        1001, UserTypeEnum.ADMIN.code, "client-a"
                    )
                    == []
                )
                assert (
                    await approve_service.check_for_pre_approval(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )
                    is False
                )
                # 客户端 B 不得兑换客户端 A 改名前遗留的授权码或刷新旧令牌
                with pytest.raises(ServiceException) as reused_code_err:
                    await grant_service.grant_authorization_code_for_access_token(
                        "client-a", pending_code, "https://example.test/callback", "st-rename"
                    )
                assert reused_code_err.value.error_code is ErrorCodeConstants.OAUTH2_CODE_NOT_EXISTS
                with pytest.raises(SecurityException) as reused_refresh_err:
                    await token_service.refresh_access_token(
                        pre_rename_token.refresh_token, "client-a", domain="admin"
                    )
                assert reused_refresh_err.value.error_code is SecurityErrorCodes.REVOKED

                # 8) update_status 停用客户端吊销全部会话与批准，重新启用也不恢复旧会话
                async with workloads.scope("system.auth"):
                    b_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )
                await approve_service.update_after_approval(
                    1001, UserTypeEnum.ADMIN.code, "client-a", {"user.read": True}
                )
                await client_service.update_status(client_b_id, StatusEnum.DISABLE.code)
                await client_service.update_status(client_b_id, StatusEnum.ENABLE.code)
                b_session = await token_service.resolve_session(
                    OpaqueToken.digest(b_token.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert b_session is not None and b_session.revoked is True
                assert (
                    await approve_service.get_approve_list(
                        1001, UserTypeEnum.ADMIN.code, "client-a"
                    )
                    == []
                )
                with pytest.raises(SecurityException) as disabled_refresh_err:
                    await token_service.refresh_access_token(
                        b_token.refresh_token, "client-a", domain="admin"
                    )
                assert disabled_refresh_err.value.error_code is SecurityErrorCodes.REVOKED

                # 9) 移除 refresh_token 模式会同步吊销会话（重放报 REVOKED）；
                #    且直接停用 refresh_token 模式时对未撤令牌亦拒签。
                async with workloads.scope("system.auth"):
                    b_token_2 = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )
                client_b_before_drop = await client_service.get_oauth2_client(client_b_id)
                assert client_b_before_drop is not None
                await client_service.update_oauth2_client(
                    OAuth2ClientUpdateReqVO.model_validate(
                        _client_update_payload(
                            id=str(client_b_id),
                            clientId="client-a",
                            secret=None,
                            userType=UserTypeEnum.ADMIN.code,
                            authorizedGrantTypes=["authorization_code"],
                            scopes=["user.read"],
                            credentialRevision=client_b_before_drop.credential_revision,
                        )
                    )
                )
                with pytest.raises(SecurityException) as revoked_after_grant_drop:
                    await token_service.refresh_access_token(
                        b_token_2.refresh_token, "client-a", domain="admin"
                    )
                assert revoked_after_grant_drop.value.error_code is SecurityErrorCodes.REVOKED

                # 即使存在未撤刷新令牌，客户端已移除 refresh_token 模式仍拒绝续期；
                # 同时验证传入不存在/未开启刷新的错 client_id 只返回 INVALID 不泄露客户端状态。
                async with workloads.scope("system.auth"):
                    b_token_3 = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-a", ["user.read"]
                    )
                with pytest.raises(SecurityException) as wrong_nonexistent:
                    await token_service.refresh_access_token(
                        b_token_3.refresh_token, "does-not-exist", domain="admin"
                    )
                assert wrong_nonexistent.value.error_code is SecurityErrorCodes.INVALID
                with pytest.raises(ServiceException) as no_refresh_err:
                    await token_service.refresh_access_token(
                        b_token_3.refresh_token, "client-a", domain="admin"
                    )
                assert (
                    no_refresh_err.value.error_code
                    is ErrorCodeConstants.OAUTH2_CLIENT_AUTHORIZED_GRANT_TYPE_NOT_EXISTS
                )

                # 10) 单删与批删客户端同步吊销活跃会话与历史批准，重放已撤刷新令牌报 REVOKED
                client_c_id = await client_service.create_oauth2_client(
                    OAuth2ClientSaveReqVO.model_validate(
                        _client_save_payload(
                            clientId="client-c",
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                        )
                    )
                )
                client_d_id = await client_service.create_oauth2_client(
                    OAuth2ClientSaveReqVO.model_validate(
                        _client_save_payload(
                            clientId="client-d",
                            userType=UserTypeEnum.ADMIN.code,
                            scopes=["user.read"],
                        )
                    )
                )
                async with workloads.scope("system.auth"):
                    c_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-c", ["user.read"]
                    )
                    d_token = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-d", ["user.read"]
                    )
                await approve_service.update_after_approval(
                    1001, UserTypeEnum.ADMIN.code, "client-c", {"user.read": True}
                )
                await approve_service.update_after_approval(
                    1001, UserTypeEnum.ADMIN.code, "client-d", {"user.read": True}
                )

                await client_service.delete_oauth2_client(client_c_id)
                with pytest.raises(SecurityException) as deleted_c_err:
                    await token_service.refresh_access_token(
                        c_token.refresh_token, "client-c", domain="admin"
                    )
                assert deleted_c_err.value.error_code is SecurityErrorCodes.REVOKED

                deleted_count = await client_service.delete_oauth2_client_batch(
                    [client_b_id, client_d_id]
                )
                assert deleted_count == 2
                with pytest.raises(SecurityException) as deleted_d_err:
                    await token_service.refresh_access_token(
                        d_token.refresh_token, "client-d", domain="admin"
                    )
                assert deleted_d_err.value.error_code is SecurityErrorCodes.REVOKED

                # 11) 自动预批准、save_approve 与各授权写入口均在写事务内锁定客户端行
                client_lock_id = await client_service.create_oauth2_client(
                    OAuth2ClientSaveReqVO.model_validate(
                        _client_save_payload(
                            clientId="client-lock",
                            userType=UserTypeEnum.ADMIN.code,
                            authorizedGrantTypes=[
                                "authorization_code",
                                "implicit",
                                "password",
                                "refresh_token",
                            ],
                            scopes=["user.read"],
                            autoApproveScopes=["user.read"],
                        )
                    )
                )
                machine_lock_id = await client_service.create_oauth2_client(
                    OAuth2ClientSaveReqVO.model_validate(
                        _client_save_payload(
                            clientId="machine-lock",
                            userType=UserTypeEnum.CLIENT.code,
                            authorizedGrantTypes=["client_credentials"],
                            scopes=["user.read"],
                            autoApproveScopes=[],
                        )
                    )
                )
                assert client_lock_id != machine_lock_id

                from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper

                client_mapper = application.container.get(OAuth2ClientMapper)
                original_select = client_mapper.select_by_client_id_for_validation
                observed_locks: list[tuple[str, bool]] = []

                async def spy_select(cid: str):
                    async with client_mapper.session_provider.read_session(
                        source=client_mapper.datasource, force_primary=True
                    ) as sess:
                        observed_locks.append((cid, not sess.sync_session.readonly))
                    return await original_select(cid)

                client_mapper.select_by_client_id_for_validation = spy_select
                try:
                    # 11a. grant_authorization_code_for_code 写事务锁读客户端
                    observed_locks.clear()
                    async with workloads.scope("system.auth"):
                        await grant_service.grant_authorization_code_for_code(
                            1001,
                            UserTypeEnum.ADMIN.code,
                            "client-lock",
                            ["user.read"],
                            "https://example.test/callback",
                            "lock-st",
                        )
                    assert ("client-lock", True) in observed_locks

                    # 11b. grant_implicit 写事务锁读客户端
                    observed_locks.clear()
                    async with workloads.scope("system.auth"):
                        await grant_service.grant_implicit(
                            1001, UserTypeEnum.ADMIN.code, "client-lock", ["user.read"]
                        )
                    assert ("client-lock", True) in observed_locks

                    # 11c. grant_client_credentials 写事务锁读客户端
                    observed_locks.clear()
                    async with workloads.scope("system.auth"):
                        await grant_service.grant_client_credentials("machine-lock", ["user.read"])
                    assert ("machine-lock", True) in observed_locks

                    # 11d. save_approve 写事务锁读客户端
                    observed_locks.clear()
                    await approve_service.save_approve(
                        1001,
                        UserTypeEnum.ADMIN.code,
                        "client-lock",
                        "user.read",
                        True,
                        _now() + timedelta(hours=1),
                    )
                    assert ("client-lock", True) in observed_locks

                    # 11e. check_for_pre_approval 命中自动批准在写事务内锁读客户端
                    observed_locks.clear()
                    assert (
                        await approve_service.check_for_pre_approval(
                            1001, UserTypeEnum.ADMIN.code, "client-lock", ["user.read"]
                        )
                        is True
                    )
                    assert ("client-lock", True) in observed_locks

                    # 11f. create_access_token 带 grant_type 在写事务内复核授权模式
                    observed_locks.clear()
                    async with workloads.scope("system.auth"):
                        with pytest.raises(ServiceException) as bad_grant_in_tx:
                            await token_service.create_access_token(
                                1001,
                                UserTypeEnum.ADMIN.code,
                                "client-lock",
                                ["user.read"],
                                grant_type=OAuth2GrantTypeEnum.CLIENT_CREDENTIALS.code,
                            )
                    assert (
                        bad_grant_in_tx.value.error_code
                        is ErrorCodeConstants.OAUTH2_CLIENT_AUTHORIZED_GRANT_TYPE_NOT_EXISTS
                    )
                    assert ("client-lock", True) in observed_locks
                finally:
                    client_mapper.select_by_client_id_for_validation = original_select


@pytest.mark.unit
async def test_sqlite_oauth2_client_binding_shrink_rename_and_revocation(tmp_path, monkeypatch):
    """离线 SQLite 运行时端到端验证客户端改类型、改名复用、缩权、停用与原值更新。"""
    from framework.starter_cache.core.cache_handler import CacheHandler
    from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
        OAuth2AccessTokenRedisDAO,
    )

    db_file = (tmp_path / "oauth2_lifecycle.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        _create_oauth2_tables(sync_engine)
        _seed_admin_and_revision(sync_engine)
    finally:
        sync_engine.dispose()

    deleted_cache_keys: list[object] = []
    revoked_token_digests: list[str] = []

    async def _record_delete_all(_self, cache_key):
        deleted_cache_keys.append(cache_key)

    async def _noop_cache_token(_self, _token):
        return None

    async def _record_delete_many(_self, digests):
        revoked_token_digests.extend(digests)

    monkeypatch.setattr(CacheHandler, "delete_all", _record_delete_all)
    monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "cache_token", _noop_cache_token)
    monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "delete_many", _record_delete_many)

    runtime_app = _create_oauth2_runtime_app(
        tmp_path,
        db_url=f"sqlite+aiosqlite:///{db_file}",
        redis_port=None,
        enable_cache=False,
    )
    await _run_full_oauth2_lifecycle_scenario(runtime_app)
    from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants

    assert deleted_cache_keys.count(SystemCacheKeyConstants.OAUTH_CLIENT) >= 9
    assert revoked_token_digests


# ---------------------------------------------------------------------------
# 7. 真 MySQL + 真 Redis 实库验收（由总管提供 DUSHAN_SYSTEM_RESOURCES 运行）
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def oauth2_real_db_env(tmp_path_factory):
    """通过归属校验夹具创建独占 MySQL 库并按当前 ORM 模型建表，连接独占 Redis。"""
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="oauth2_sec_",
        purpose="oauth2_client_binding_and_shrink",
        repo_root=root,
        sql_files=(),
        include_redis_db=0,
    ) as handle:
        resources, db_name, connection = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            _create_oauth2_tables(sync_engine)
            _seed_admin_and_revision(sync_engine)
        finally:
            sync_engine.dispose()
        yield resources, db_name, connection, tmp_path_factory.mktemp("oauth2-real")


@pytest.mark.asyncio
async def test_real_mysql_redis_oauth2_binding_shrink_concurrency_and_rename(oauth2_real_db_env):
    """真 MySQL + 真 Redis 验证客户端改类型、改名复用、缩权并发刷新竞态、停用与原值更新。"""
    resources, db_name, _connection, folder = oauth2_real_db_env
    runtime_app = _create_oauth2_runtime_app(
        folder,
        db_url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4",
        redis_port=resources["redis_port"],
        enable_cache=True,
    )
    bind_application_database(runtime_app, owned_mysql_checkout(resources, db_name))
    await _run_full_oauth2_lifecycle_scenario(runtime_app)

    # 额外验证真 MySQL 行锁下“并发缩权与刷新”不会产生越权新会话，也不会死锁
    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            client_service = application.container.get(OAuth2ClientService)
            token_service = application.container.get(OAuth2TokenService)
            workloads = application.container.get(SystemWorkloadService)
            app_id = application.container.get(SecuritySettings).application_id

            race_client_id = await client_service.create_oauth2_client(
                OAuth2ClientSaveReqVO.model_validate(
                    _client_save_payload(
                        clientId="client-race",
                        userType=UserTypeEnum.ADMIN.code,
                        scopes=["user.read", "user.write"],
                    )
                )
            )
            race_client = await client_service.get_oauth2_client(race_client_id)
            assert race_client is not None
            race_revision = race_client.credential_revision
            with RequestContext.bind(_request_connection(), "oauth2-race", "127.0.0.1"):
                async with workloads.scope("system.auth"):
                    issued = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "client-race", ["user.read", "user.write"]
                    )

                async def _shrink():
                    with runtime_app.state.database.scope():
                        await client_service.update_oauth2_client(
                            OAuth2ClientUpdateReqVO.model_validate(
                                _client_update_payload(
                                    id=str(race_client_id),
                                    clientId="client-race",
                                    secret=None,
                                    userType=UserTypeEnum.ADMIN.code,
                                    scopes=["user.read"],
                                    credentialRevision=race_revision,
                                )
                            )
                        )

                async def _refresh():
                    with (
                        runtime_app.state.database.scope(),
                        RequestContext.bind(_request_connection(), "oauth2-race-r", "127.0.0.1"),
                    ):
                        return await token_service.refresh_access_token(
                            issued.refresh_token, "client-race", domain="admin"
                        )

                shrink_result, refresh_result = await asyncio.gather(
                    _shrink(), _refresh(), return_exceptions=True
                )
                assert shrink_result is None, f"缩权事务意外失败：{shrink_result!r}"
                if isinstance(refresh_result, Exception):
                    assert isinstance(refresh_result, (SecurityException, ServiceException))
                else:
                    # 若刷新先提交，缩权在释放行锁后必须已将其新签发访问令牌与刷新令牌一并撤销
                    post_session = await token_service.resolve_session(
                        OpaqueToken.digest(refresh_result.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    assert post_session is not None and post_session.revoked is True
                    with pytest.raises((SecurityException, ServiceException)):
                        await token_service.refresh_access_token(
                            refresh_result.refresh_token, "client-race", domain="admin"
                        )

                # 额外验证真 MySQL 行锁下“双写同版本并发更新”必有一方返回 409 CONFLICT 且零覆盖
                before_concurrent = await client_service.get_oauth2_client(race_client_id)
                assert before_concurrent is not None
                shared_revision = before_concurrent.credential_revision

                async def _concurrent_update(name: str, scopes: list[str]):
                    with runtime_app.state.database.scope():
                        await client_service.update_oauth2_client(
                            OAuth2ClientUpdateReqVO.model_validate(
                                _client_update_payload(
                                    id=str(race_client_id),
                                    clientId="client-race",
                                    name=name,
                                    secret=None,
                                    userType=UserTypeEnum.ADMIN.code,
                                    scopes=scopes,
                                    credentialRevision=shared_revision,
                                )
                            )
                        )

                updates = (("并发写入甲", ["user.read"]), ("并发写入乙", []))
                results = await asyncio.wait_for(
                    asyncio.gather(
                        *(_concurrent_update(name, scopes) for name, scopes in updates),
                        return_exceptions=True,
                    ),
                    timeout=15,
                )
                succeeded = [
                    update
                    for update, result in zip(updates, results, strict=True)
                    if result is None
                ]
                conflicts = [
                    item
                    for item in results
                    if isinstance(item, ServiceException)
                    and item.error_code is GlobalErrorCodeConstants.CONFLICT
                ]
                assert len(succeeded) == 1 and len(conflicts) == 1, results
                after_concurrent = await client_service.get_oauth2_client(race_client_id)
                assert after_concurrent is not None
                assert after_concurrent.credential_revision == shared_revision + 1
                assert (after_concurrent.name, after_concurrent.scopes) == succeeded[0]
