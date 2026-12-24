"""OAuth2 分模式参数校验、内部会话撤销核验与双域双客户端实库契约测试。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from fixtures.database_fixtures import (
    bind_application_database,
    owned_mysql_checkout,
    owned_mysql_engine,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_system.controller.admin.oauth2.oauth2_open_controller import (
    Oauth2OpenController,
    oauth2_open_controller,
)
from module_system.controller.admin.oauth2.vo.open.oauth2_authorize_req_vo import (
    OAuth2AuthorizeReqVO,
)
from module_system.controller.admin.oauth2.vo.open.oauth2_token_req_vo import OAuth2TokenReqVO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.oauth2.oauth2_code_service_impl import OAuth2CodeServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl

pytestmark = pytest.mark.unit


def _make_workloads():
    entered: list[str] = []

    @asynccontextmanager
    async def scope(name: str):
        entered.append(name)
        yield

    return SimpleNamespace(scope=scope, entered=entered)


# ---------------------------------------------------------------------------
# 1. OAuth2 Token 入口分模式校验互斥参数与文档一致
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        # authorization_code 拒绝跨模式字段
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://example.test/cb",
            "username": "admin",
        },
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://example.test/cb",
            "password": "secret",
        },
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://example.test/cb",
            "refresh_token": "rt-1",
        },
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://example.test/cb",
            "scope": "user.read",
        },
        # password 拒绝跨模式字段
        {
            "grant_type": "password",
            "username": "admin",
            "password": "pw",
            "code": "code-1",
        },
        {
            "grant_type": "password",
            "username": "admin",
            "password": "pw",
            "redirect_uri": "https://example.test/cb",
        },
        {
            "grant_type": "password",
            "username": "admin",
            "password": "pw",
            "refresh_token": "rt-1",
        },
        {
            "grant_type": "password",
            "username": "admin",
            "password": "pw",
            "code_verifier": "a" * 43,
        },
        # client_credentials 拒绝跨模式字段
        {"grant_type": "client_credentials", "code": "code-1"},
        {"grant_type": "client_credentials", "username": "admin"},
        {"grant_type": "client_credentials", "refresh_token": "rt-1"},
        {"grant_type": "client_credentials", "code_verifier": "a" * 43},
        # refresh_token 拒绝跨模式字段
        {"grant_type": "refresh_token", "refresh_token": "rt-1", "code": "code-1"},
        {"grant_type": "refresh_token", "refresh_token": "rt-1", "username": "admin"},
        {"grant_type": "refresh_token", "refresh_token": "rt-1", "scope": "user.read"},
        {"grant_type": "refresh_token", "refresh_token": "rt-1", "code_verifier": "a" * 43},
    ],
)
def test_oauth2_token_req_vo_rejects_cross_grant_and_unsupported_parameters(payload: dict):
    """各授权模式均须拒绝不属于本模式的互斥字段，并报 invalid_request。"""
    with pytest.raises(ValidationError) as exc_info:
        OAuth2TokenReqVO.model_validate(payload)
    assert "invalid_request" in str(exc_info.value)


def _pkce_s256(verifier: str) -> str:
    return (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )


def test_oauth2_token_req_vo_accepts_code_verifier_for_authorization_code():
    """authorization_code 模式允许携带 code_verifier 进入服务端 PKCE 校验。"""
    req = OAuth2TokenReqVO.model_validate(
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://example.test/cb",
            "code_verifier": "a" * 43,
        }
    )
    assert req.code_verifier == "a" * 43


@pytest.mark.parametrize(
    "payload",
    [
        {
            "redirect_uri": "https://example.test/cb",
            "auto_approve": True,
            "response_type": "token",
            "client_id": "app-primary",
            "code_challenge": _pkce_s256("A" * 43),
            "code_challenge_method": "S256",
        },
        {
            "redirect_uri": "https://example.test/cb",
            "auto_approve": True,
            "response_type": "token",
            "client_id": "app-primary",
            "code_challenge_method": "plain",
        },
    ],
)
def test_oauth2_authorize_req_vo_rejects_pkce_parameters_on_implicit_mode(payload: dict):
    """implicit 简化模式不得接受 PKCE 挑战参数。"""
    with pytest.raises(ValidationError) as exc_info:
        OAuth2AuthorizeReqVO.model_validate(payload)
    assert "invalid_request" in str(exc_info.value)


@pytest.mark.parametrize(
    "code_challenge, code_challenge_method",
    [
        ("a" * 43, "plain"),
        (_pkce_s256("A" * 43), "plain"),
        (_pkce_s256("A" * 43), "SHA512"),
        (_pkce_s256("A" * 43), "s256"),
        (_pkce_s256("A" * 43), None),
        (None, "plain"),
    ],
)
async def test_oauth2_authorize_rejects_plain_and_unsupported_pkce_methods(
    code_challenge: str | None, code_challenge_method: str | None
):
    """授权端点仅支持 S256；plain、其他方法及省略方法直接报专用错误码，不写入批准记录。"""
    client = SimpleNamespace(
        client_id="app-primary", user_type=UserTypeEnum.ADMIN.code, additional_information=None
    )
    clients = SimpleNamespace(validate_client=AsyncMock(return_value=client))
    approvals = SimpleNamespace(
        check_for_pre_approval=AsyncMock(),
        update_after_approval=AsyncMock(),
    )
    grants = SimpleNamespace(grant_authorization_code_for_code=AsyncMock())
    with pytest.raises(ServiceException) as exc_info:
        await Oauth2OpenController.approve_or_deny(
            req_vo=OAuth2AuthorizeReqVO(
                redirect_uri="https://example.test/cb",
                auto_approve=False,
                response_type="code",
                client_id="app-primary",
                scope='{"user.read":true}',
                state="s1",
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method,
            ),
            oauth2_grant_service=grants,
            oauth2_client_service=clients,
            oauth2_approve_service=approvals,
            security=SimpleNamespace(require=lambda: SimpleNamespace(account_id="1001")),
        )
    assert exc_info.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED
    approvals.check_for_pre_approval.assert_not_awaited()
    approvals.update_after_approval.assert_not_awaited()
    grants.grant_authorization_code_for_code.assert_not_awaited()


async def test_oauth2_authorize_rejects_malformed_s256_challenge_or_missing_challenge():
    """提供 S256 方法但缺少或传入非法 code_challenge 时在授权端点直接拒绝。"""
    client = SimpleNamespace(
        client_id="app-primary", user_type=UserTypeEnum.ADMIN.code, additional_information=None
    )
    for bad_challenge in (None, "", "short", "a" * 42 + "="):
        clients = SimpleNamespace(validate_client=AsyncMock(return_value=client))
        approvals = SimpleNamespace(update_after_approval=AsyncMock())
        grants = SimpleNamespace(grant_authorization_code_for_code=AsyncMock())
        with pytest.raises(ServiceException) as exc_info:
            await Oauth2OpenController.approve_or_deny(
                req_vo=OAuth2AuthorizeReqVO(
                    redirect_uri="https://example.test/cb",
                    auto_approve=False,
                    response_type="code",
                    client_id="app-primary",
                    scope='{"user.read":true}',
                    state="s1",
                    code_challenge=bad_challenge,
                    code_challenge_method="S256",
                ),
                oauth2_grant_service=grants,
                oauth2_client_service=clients,
                oauth2_approve_service=approvals,
                security=SimpleNamespace(require=lambda: SimpleNamespace(account_id="1001")),
            )
        assert exc_info.value.error_code is GlobalErrorCodeConstants.BAD_REQUEST
        approvals.update_after_approval.assert_not_awaited()
        grants.grant_authorization_code_for_code.assert_not_awaited()


async def test_oauth2_code_service_enforces_pkce_s256_and_anti_downgrade():
    """授权码服务校验 S256 正例、缺 verifier、错 verifier、plain 拒绝及无挑战带 verifier 防降级。"""
    stored: dict[str, object] = {}

    async def _insert(code_do):
        code_do.id = len(stored) + 1
        stored[code_do.code_digest] = code_do

    async def _update_by_id(patch_do):
        for row in stored.values():
            if row.id == patch_do.id:
                row.consumed = patch_do.consumed
                return 1
        return 0

    class _FakeSession:
        def __init__(self):
            self.last_digest = None

        async def execute(self, stmt):
            # 从 where 条件取摘要参数
            compiled = stmt.compile()
            digest = next(iter(compiled.params.values()))
            return SimpleNamespace(scalar_one_or_none=lambda: stored.get(digest))

    @asynccontextmanager
    async def _tx():
        yield _FakeSession()

    service = OAuth2CodeServiceImpl()
    service.mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=_insert),
        update_by_id=AsyncMock(side_effect=_update_by_id),
    )
    service.database = SimpleNamespace(transaction=_tx)
    service.settings = SimpleNamespace(code_expire_seconds=300)

    create_fn = inspect.unwrap(OAuth2CodeServiceImpl.create_authorization_code)
    consume_fn = inspect.unwrap(OAuth2CodeServiceImpl.consume_authorization_code)

    # 1. plain 挑战方法在创建授权码时即拒绝
    with pytest.raises(ServiceException) as plain_err:
        await create_fn(
            service,
            1001,
            UserTypeEnum.ADMIN.code,
            "app-primary",
            ["user.read"],
            "https://example.test/cb",
            "st-1",
            code_challenge="a" * 43,
            code_challenge_method="plain",
        )
    assert plain_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED
    assert not stored

    # 2. S256 持久化挑战与方法；缺 verifier / 错 verifier 分别报专用错误码，匹配后消费成功
    verifier = "V" * 48 + "-._~"
    challenge = _pkce_s256(verifier)
    pkce_code = await create_fn(
        service,
        1001,
        UserTypeEnum.ADMIN.code,
        "app-primary",
        ["user.read"],
        "https://example.test/cb",
        "st-pkce",
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    row = stored[OpaqueToken.digest(pkce_code)]
    assert row.code_challenge == challenge
    assert row.code_challenge_method == "S256"

    for missing in (None, "", "   "):
        with pytest.raises(ServiceException) as missing_err:
            await consume_fn(
                service,
                pkce_code,
                client_id="app-primary",
                redirect_uri="https://example.test/cb",
                state="st-pkce",
                code_verifier=missing,
            )
        assert missing_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISSING
        assert row.consumed is False

    for wrong in ("W" * 48, "short-verifier"):
        with pytest.raises(ServiceException) as mismatch_err:
            await consume_fn(
                service,
                pkce_code,
                client_id="app-primary",
                redirect_uri="https://example.test/cb",
                state="st-pkce",
                code_verifier=wrong,
            )
        assert (
            mismatch_err.value.error_code is ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISMATCH
        )
        assert row.consumed is False

    consumed_pkce = await consume_fn(
        service,
        pkce_code,
        client_id="app-primary",
        redirect_uri="https://example.test/cb",
        state="st-pkce",
        code_verifier=verifier,
    )
    assert consumed_pkce.code_challenge == challenge
    assert row.consumed is True

    # 3. 无挑战的授权码持久化为 NULL；带意外 verifier 拒绝（防降级），不带则正常消费
    plain_flow_code = await create_fn(
        service,
        1001,
        UserTypeEnum.ADMIN.code,
        "app-primary",
        ["user.read"],
        "https://example.test/cb",
        "st-plain-client",
    )
    no_pkce_row = stored[OpaqueToken.digest(plain_flow_code)]
    assert no_pkce_row.code_challenge is None
    assert no_pkce_row.code_challenge_method is None

    for unexpected in (verifier, ""):
        with pytest.raises(ServiceException) as unexpected_err:
            await consume_fn(
                service,
                plain_flow_code,
                client_id="app-primary",
                redirect_uri="https://example.test/cb",
                state="st-plain-client",
                code_verifier=unexpected,
            )
        assert (
            unexpected_err.value.error_code
            is ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_UNEXPECTED
        )
        assert no_pkce_row.consumed is False

    consumed_no_pkce = await consume_fn(
        service,
        plain_flow_code,
        client_id="app-primary",
        redirect_uri="https://example.test/cb",
        state="st-plain-client",
    )
    assert consumed_no_pkce.code_challenge is None
    assert no_pkce_row.consumed is True


def test_oauth2_open_token_route_description_does_not_claim_implicit_support():
    """POST /oauth2/open/token 路由说明不得宣称支持 implicit 简化模式。"""
    token_route = next(
        route
        for route in oauth2_open_controller.routes
        if getattr(route, "path", "") == "/oauth2/open/token"
        and "POST" in getattr(route, "methods", set())
    )
    description = getattr(token_route, "description", "") or ""
    assert "适合 code 授权码模式，或者 implicit 简化模式" not in description
    assert "不支持 implicit" in description or "implicit" not in description.lower()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "redirect_uri": "   ",
            "auto_approve": True,
            "response_type": "code",
            "client_id": "app-primary",
        },
        {
            "redirect_uri": "https://example.test/cb",
            "auto_approve": True,
            "response_type": "code",
            "client_id": "   ",
        },
    ],
)
def test_oauth2_authorize_req_vo_rejects_blank_client_id_or_redirect_uri(payload: dict):
    """授权请求拒绝空白 client_id 或 redirect_uri。"""
    with pytest.raises(ValidationError) as exc_info:
        OAuth2AuthorizeReqVO.model_validate(payload)
    assert "invalid_request" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 2. 内部会话撤销必须按主库摘要记录核验族号、主体、域与应用，错族零写
# ---------------------------------------------------------------------------


def _login_session(**overrides) -> LoginSession:
    data = {
        "application_id": "admin",
        "domain": "admin",
        "token_digest": OpaqueToken.digest("A" * 48),
        "session_id": "5001",
        "family_id": "fam-legit",
        "account_id": "1001",
        "realm": SecurityRealm.ACCOUNT,
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "revoked": False,
        "account_enabled": True,
        "credential_revision": 1,
        "current_credential_revision": 1,
        "authorization_revision": "1:1",
        "scopes": frozenset(),
    }
    data.update(overrides)
    return LoginSession(**data)


@pytest.mark.parametrize(
    "tamper",
    [
        {"family_id": "fam-victim"},
        {"account_id": "9999"},
        {"realm": SecurityRealm.CLIENT},
    ],
)
async def test_revoke_session_rejects_forged_family_or_subject_with_zero_writes(tamper: dict):
    """持有合法摘要但拼接错族号、错主体或错领域的 LoginSession 必须被拒且零写。"""
    digest = OpaqueToken.digest("A" * 48)
    stored = {
        "token_digest": digest,
        "family_id": "fam-legit",
        "user_id": 1001,
        "user_type": UserTypeEnum.ADMIN.code,
        "application_id": "admin",
        "domain": "admin",
    }

    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member")
    )
    service.authentication = SimpleNamespace(token_revocation_facts=AsyncMock(return_value=stored))
    service.workloads = _make_workloads()
    service._revoke_family = AsyncMock()

    forged = _login_session(token_digest=digest, **tamper)
    with pytest.raises(SecurityException) as exc_info:
        await service.revoke_session(forged)
    assert exc_info.value.error_code is SecurityErrorCodes.INVALID
    service._revoke_family.assert_not_awaited()
    assert service.workloads.entered == []


async def test_revoke_session_revokes_verified_family_and_is_idempotent_when_missing():
    """摘要记录与身份完全一致时按核实后的族撤销；主库查无记录时幂等返回且零写。"""
    digest = OpaqueToken.digest("B" * 48)
    stored = {
        "token_digest": digest,
        "family_id": "fam-legit",
        "user_id": 1001,
        "user_type": UserTypeEnum.ADMIN.code,
        "application_id": "admin",
        "domain": "admin",
    }

    service = OAuth2TokenServiceImpl()
    service.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member")
    )
    service.authentication = SimpleNamespace(token_revocation_facts=AsyncMock(return_value=stored))
    service.workloads = _make_workloads()
    service._revoke_family = AsyncMock()

    await service.revoke_session(_login_session(token_digest=digest))
    assert service.workloads.entered == ["system.auth.revoke"]
    service._revoke_family.assert_awaited_once_with("fam-legit")

    service.authentication.token_revocation_facts = AsyncMock(return_value=None)
    service.workloads = _make_workloads()
    service._revoke_family.reset_mock()
    await service.revoke_session(_login_session(token_digest=digest))
    assert service.workloads.entered == []
    service._revoke_family.assert_not_awaited()


# ---------------------------------------------------------------------------
# 3. 双域双客户端端到端场景（离线 SQLite 实跑 + 真 MySQL/Redis 实库验收）
# ---------------------------------------------------------------------------


def _dual_domain_tables():
    from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
    from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
    from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
    from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
    from module_member.dal.dataobject.user.member_user_do import MemberUserDO
    from module_system.dal.dataobject.dept.dept_do import DeptDO
    from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
    from module_system.dal.dataobject.oauth2.oauth2_approve_do import OAuth2ApproveDO
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.dataobject.oauth2.oauth2_code_do import OAuth2CodeDO
    from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.dal.dataobject.user.admin_user_do import AdminUserDO

    return [
        DeptDO.__table__,
        AdminUserDO.__table__,
        AuthorizationRevisionDO.__table__,
        OAuth2ClientDO.__table__,
        OAuth2ApproveDO.__table__,
        OAuth2RefreshTokenDO.__table__,
        OAuth2AccessTokenDO.__table__,
        OAuth2CodeDO.__table__,
        LoginLogDO.__table__,
        MemberGroupDO.__table__,
        MemberTagDO.__table__,
        MemberSegmentDO.__table__,
        MemberUserDO.__table__,
        MemberIdentityDO.__table__,
    ]


def _create_dual_domain_runtime_app(
    folder, *, db_url: str, redis_port: int | None, enable_cache: bool
):
    from uuid import uuid4

    import yaml

    from fixtures.config_factory import ConfigFactory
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
        snowflake_machine_id=923,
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
        allowed_origins=["https://admin.example.com", "https://member.example.com"],
        refresh_cookie_name="dushan_refresh",
        refresh_cookie_secure=False,
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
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


def _seed_dual_domain_data(sync_engine) -> None:
    from sqlalchemy import insert

    from module_member.dal.dataobject.user.member_user_do import MemberUserDO
    from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.dal.dataobject.user.admin_user_do import AdminUserDO

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with sync_engine.begin() as conn:
        conn.execute(
            insert(AuthorizationRevisionDO).values(
                id=1, revision=1, create_time=now, update_time=now, deleted=False
            )
        )
        for uid, username, nickname in (
            (1001, "dual_admin_a", "管理甲"),
            (1002, "dual_admin_b", "管理乙"),
        ):
            conn.execute(
                insert(AdminUserDO).values(
                    id=uid,
                    username=username,
                    password="encoded-password",
                    nickname=nickname,
                    status=StatusEnum.ENABLE.code,
                    credential_revision=1,
                    authorization_revision=0,
                    must_change_password=False,
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
        for uid, mobile, nickname in (
            (2001, "13800500001", "会员甲"),
            (2002, "13800500002", "会员乙"),
        ):
            conn.execute(
                insert(MemberUserDO).values(
                    id=uid,
                    mobile=mobile,
                    nickname=nickname,
                    status=StatusEnum.ENABLE.code,
                    credential_revision=1,
                    register_ip="127.0.0.1",
                    register_terminal=20,
                    point=0,
                    experience=0,
                    tag_ids=[],
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
        for cid, secret, user_type in (
            ("default", "Admin-Default-Secret-1234567890!Aa", UserTypeEnum.ADMIN.code),
            ("admin-secondary", "Admin-Second-Secret-1234567890!Bb", UserTypeEnum.ADMIN.code),
            ("member", "Member-Default-Secret-1234567890!Cc", UserTypeEnum.MEMBER.code),
            ("member-secondary", "Member-Second-Secret-1234567890!Dd", UserTypeEnum.MEMBER.code),
        ):
            conn.execute(
                insert(OAuth2ClientDO).values(
                    client_id=cid,
                    secret=secret,
                    name=cid,
                    logo="https://example.test/logo.png",
                    status=StatusEnum.ENABLE.code,
                    user_type=user_type,
                    credential_revision=1,
                    access_token_validity_seconds=1800,
                    refresh_token_validity_seconds=86400,
                    redirect_uris=["https://admin.example.com/callback"],
                    authorized_grant_types=["authorization_code", "password", "refresh_token"],
                    scopes=["user.read"],
                    auto_approve_scopes=[],
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )


async def _run_dual_domain_auth_revocation_scenario(runtime_app, sync_engine) -> None:
    """双域双客户端全链路验证：非默认客户端续期、两族交错注销、仅刷新、错应用、错族零写、缺失全局版本。"""
    import base64

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import delete, insert, select
    from starlette.requests import HTTPConnection

    from framework.starter_security.public import SecuritySettings
    from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
    from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
    from framework.starter_web.public import RequestContext
    from module_member.config.member_auth_settings import MemberAuthSettings
    from module_member.controller.app.auth.app_member_auth_controller import (
        app_member_auth_controller,
    )
    from module_member.service.auth.member_auth_service import MemberAuthService
    from module_system.api.auth.auth_security_api import AuthSecurityApi
    from module_system.config.system_settings import SystemSettings
    from module_system.controller.admin.auth.auth_controller import auth_controller
    from module_system.controller.admin.oauth2.oauth2_open_controller import (
        oauth2_open_controller,
    )
    from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
    from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
    from module_system.dal.dataobject.oauth2.oauth2_code_do import OAuth2CodeDO
    from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
    from module_system.dal.dataobject.permission.authorization_revision_do import (
        AuthorizationRevisionDO,
    )
    from module_system.dal.mapper.auth.system_authentication_mapper import (
        SystemAuthenticationMapper,
    )
    from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import (
        OAuth2RefreshTokenMapper,
    )
    from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
    from module_system.service.auth.auth_admin_auth_service import AuthAdminAuthService
    from module_system.service.oauth2.oauth2_approve_service import OAuth2ApproveService
    from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
    from module_system.service.oauth2.oauth2_grant_service import OAuth2GrantService
    from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        container = application.container
        with application.execution(), runtime_app.state.database.scope():
            token_service = container.get(OAuth2TokenService)
            admin_auth_service = container.get(AuthAdminAuthService)
            member_auth_service = container.get(MemberAuthService)
            auth_security_api = container.get(AuthSecurityApi)
            system_settings = container.get(SystemSettings)
            member_settings = container.get(MemberAuthSettings)
            security_settings = container.get(SecuritySettings)
            auth_mapper = container.get(SystemAuthenticationMapper)
            refresh_mapper = container.get(OAuth2RefreshTokenMapper)
            workloads = container.get(SystemWorkloadService)
            app_id = security_settings.application_id

            http_app = FastAPI()
            GlobalExceptionHandler().register(http_app)
            registrations = {
                AuthAdminAuthService: admin_auth_service,
                MemberAuthService: member_auth_service,
                AuthSecurityApi: auth_security_api,
                SystemSettings: system_settings,
                MemberAuthSettings: member_settings,
                OAuth2ApproveService: container.get(OAuth2ApproveService),
                OAuth2GrantService: container.get(OAuth2GrantService),
                OAuth2ClientService: container.get(OAuth2ClientService),
                OAuth2TokenService: token_service,
                SecuritySettings: security_settings,
                SecurityContext: SimpleNamespace(
                    require=lambda: SimpleNamespace(account_id="1001")
                ),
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
            http_app.include_router(auth_controller, prefix="/admin-api/system")
            http_app.include_router(oauth2_open_controller, prefix="/admin-api/system")
            http_app.include_router(app_member_auth_controller, prefix="/app-api/member")

            @http_app.exception_handler(SecurityException)
            async def handle_security(_, error: SecurityException):
                return JSONResponse(status_code=401, content={"code": error.error_code.code})

            conn_ctx = HTTPConnection({"type": "http", "headers": []})

            # 1. 非默认客户端续期（会员域 member-secondary、管理域 admin-secondary）及跨域/错客户端拒绝
            with RequestContext.bind(conn_ctx, "dual-domain-issue", "127.0.0.1"):
                async with workloads.scope("member.auth"):
                    member_sec_tok = await token_service.create_access_token(
                        2001, UserTypeEnum.MEMBER.code, "member-secondary", ["user.read"]
                    )
                    member_fam_b = await token_service.create_access_token(
                        2002, UserTypeEnum.MEMBER.code, "member", ["user.read"]
                    )
                async with workloads.scope("system.auth"):
                    admin_sec_tok = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "admin-secondary", ["user.read"]
                    )
                    admin_fam_a = await token_service.create_access_token(
                        1001, UserTypeEnum.ADMIN.code, "default", ["user.read"]
                    )
                    admin_fam_b = await token_service.create_access_token(
                        1002, UserTypeEnum.ADMIN.code, "default", ["user.read"]
                    )

            async with AsyncClient(
                transport=ASGITransport(app=http_app), base_url="http://testserver"
            ) as client:
                # 1a. 会员非默认客户端仅带 Cookie 续期 -> 保持绑定 member-secondary
                member_refresh_resp = await client.post(
                    "/app-api/member/auth/refresh-token",
                    headers={
                        "Origin": "https://member.example.com",
                        "Cookie": f"dushan_member_refresh={member_sec_tok.refresh_token}",
                    },
                )
                assert member_refresh_resp.status_code == 200, member_refresh_resp.text
                rotated_member_refresh = member_refresh_resp.cookies.get("dushan_member_refresh")
                assert rotated_member_refresh
                async with workloads.scope("member.auth"):
                    stored_member_refresh = await refresh_mapper.select_by_digest(
                        OpaqueToken.digest(rotated_member_refresh)
                    )
                assert stored_member_refresh is not None
                assert stored_member_refresh.client_id == "member-secondary"

                # 1b. 显式错客户端与跨域续期均被拒绝
                with RequestContext.bind(conn_ctx, "dual-domain-refresh-neg", "127.0.0.1"):
                    with pytest.raises(SecurityException) as wrong_client_err:
                        await member_auth_service.refresh_token(
                            rotated_member_refresh, client_id="member"
                        )
                    assert wrong_client_err.value.error_code is SecurityErrorCodes.INVALID

                    with pytest.raises(SecurityException) as cross_domain_err:
                        await token_service.refresh_access_token(
                            rotated_member_refresh, None, domain="admin"
                        )
                    assert cross_domain_err.value.error_code is SecurityErrorCodes.INVALID

                    rotated_admin_sec = await token_service.refresh_access_token(
                        admin_sec_tok.refresh_token, None, domain="admin"
                    )
                    assert rotated_admin_sec.client_id == "admin-secondary"

                # 2. 两族交错注销（管理端与会员端均拒绝且双方会话完整保留，不清 Cookie）
                admin_interleaved = await client.post(
                    "/admin-api/system/auth/logout",
                    headers={
                        "Origin": "https://admin.example.com",
                        "Authorization": f"Bearer {admin_fam_a.access_token}",
                        "Cookie": f"dushan_refresh={admin_fam_b.refresh_token}",
                    },
                )
                assert admin_interleaved.status_code == 401
                assert admin_interleaved.json()["code"] == SecurityErrorCodes.INVALID.code
                assert "set-cookie" not in admin_interleaved.headers
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(admin_fam_a.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                ).revoked is False
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(admin_fam_b.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                ).revoked is False

                member_interleaved = await client.post(
                    "/app-api/member/auth/logout",
                    headers={
                        "Origin": "https://member.example.com",
                        "Authorization": f"Bearer {member_refresh_resp.json()['data']['accessToken']}",
                        "Cookie": f"dushan_member_refresh={member_fam_b.refresh_token}",
                    },
                )
                assert member_interleaved.status_code == 401
                assert member_interleaved.json()["code"] == SecurityErrorCodes.INVALID.code
                assert "set-cookie" not in member_interleaved.headers

                # 3. 仅刷新 Cookie 注销管理端会话族 B -> 成功撤销并清 Cookie，后续续期报 REVOKED
                admin_refresh_only = await client.post(
                    "/admin-api/system/auth/logout",
                    headers={
                        "Origin": "https://admin.example.com",
                        "Cookie": f"dushan_refresh={admin_fam_b.refresh_token}",
                    },
                )
                assert admin_refresh_only.status_code == 200
                assert "dushan_refresh=" in admin_refresh_only.headers["set-cookie"]
                with (
                    RequestContext.bind(conn_ctx, "after-refresh-logout", "127.0.0.1"),
                    pytest.raises(SecurityException) as after_b_err,
                ):
                    await token_service.refresh_access_token(
                        admin_fam_b.refresh_token, "default", domain="admin"
                    )
                assert after_b_err.value.error_code is SecurityErrorCodes.REVOKED

                # 4. 同族双凭据注销管理端会话族 A -> 成功撤销、清 Cookie 且仅写一条登出日志
                admin_same_family = await client.post(
                    "/admin-api/system/auth/logout",
                    headers={
                        "Origin": "https://admin.example.com",
                        "Authorization": f"Bearer {admin_fam_a.access_token}",
                        "Cookie": f"dushan_refresh={admin_fam_a.refresh_token}",
                    },
                )
                assert admin_same_family.status_code == 200
                assert "dushan_refresh=" in admin_same_family.headers["set-cookie"]
                with sync_engine.connect() as conn:
                    logout_count = len(
                        conn.execute(
                            select(LoginLogDO.id).where(
                                LoginLogDO.user_id == 1001,
                                LoginLogDO.log_type == LoginLogTypeEnum.LOGOUT_SELF.code,
                            )
                        ).all()
                    )
                assert logout_count == 1

                # 5. 错应用令牌：当前应用解析、续期、注销与内部撤销均不得影响 other-app 会话
                other_app_access = OpaqueToken.generate()
                other_app_refresh = OpaqueToken.generate()
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                with sync_engine.begin() as conn:
                    conn.execute(
                        insert(OAuth2RefreshTokenDO).values(
                            id=99001,
                            token_digest=OpaqueToken.digest(other_app_refresh),
                            user_id=1001,
                            user_type=UserTypeEnum.ADMIN.code,
                            client_id="default",
                            family_id="fam-other-app",
                            credential_revision=1,
                            revoked=False,
                            expires_time=now + timedelta(hours=1),
                            scopes=["user.read"],
                            application_id="other-app",
                            domain="admin",
                            create_time=now,
                            update_time=now,
                            deleted=False,
                        )
                    )
                    conn.execute(
                        insert(OAuth2AccessTokenDO).values(
                            id=99002,
                            token_digest=OpaqueToken.digest(other_app_access),
                            refresh_token_id=99001,
                            user_id=1001,
                            user_type=UserTypeEnum.ADMIN.code,
                            user_info={},
                            client_id="default",
                            family_id="fam-other-app",
                            credential_revision=1,
                            revoked=False,
                            expires_time=now + timedelta(hours=1),
                            scopes=["user.read"],
                            application_id="other-app",
                            domain="admin",
                            create_time=now,
                            update_time=now,
                            deleted=False,
                        )
                    )
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(other_app_access),
                        application_id=app_id,
                        domain="admin",
                    )
                    is None
                )
                other_logout = await client.post(
                    "/admin-api/system/auth/logout",
                    headers={
                        "Origin": "https://admin.example.com",
                        "Authorization": f"Bearer {other_app_access}",
                        "Cookie": f"dushan_refresh={other_app_refresh}",
                    },
                )
                assert other_logout.status_code == 200
                with sync_engine.connect() as conn:
                    other_revoked = conn.execute(
                        select(OAuth2RefreshTokenDO.revoked).where(OAuth2RefreshTokenDO.id == 99001)
                    ).scalar_one()
                assert other_revoked is False

                # 6. 内部错族撤销（合法摘要 + 拼接其他活跃族号）-> 抛 INVALID 且双族均未撤销
                sec_session = await token_service.resolve_session(
                    OpaqueToken.digest(rotated_admin_sec.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert sec_session is not None
                with RequestContext.bind(conn_ctx, "forged-family", "127.0.0.1"):
                    async with workloads.scope("system.auth"):
                        victim_tok = await token_service.create_access_token(
                            1002, UserTypeEnum.ADMIN.code, "default", ["user.read"]
                        )
                victim_session = await token_service.resolve_session(
                    OpaqueToken.digest(victim_tok.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert victim_session is not None
                forged_session = LoginSession(
                    application_id=sec_session.application_id,
                    domain=sec_session.domain,
                    token_digest=sec_session.token_digest,
                    session_id=sec_session.session_id,
                    family_id=victim_session.family_id,
                    account_id=sec_session.account_id,
                    realm=sec_session.realm,
                    expires_at=sec_session.expires_at,
                    revoked=False,
                    account_enabled=True,
                    credential_revision=sec_session.credential_revision,
                    current_credential_revision=sec_session.current_credential_revision,
                    authorization_revision=sec_session.authorization_revision,
                    scopes=sec_session.scopes,
                )
                with pytest.raises(SecurityException) as forged_err:
                    await token_service.revoke_session(forged_session)
                assert forged_err.value.error_code is SecurityErrorCodes.INVALID
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(victim_tok.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                ).revoked is False

                # 7. OAuth2 授权与令牌端点端到端 PKCE S256 闭环与防降级校验
                basic = base64.b64encode(b"default:Admin-Default-Secret-1234567890!Aa").decode(
                    "ascii"
                )
                pkce_verifier = "pkce-verifier-2026-secret-entropy-0123456789ABCDEF"
                pkce_challenge = _pkce_s256(pkce_verifier)

                # 7a. plain 挑战方法在授权端点即拒绝，且不写授权码
                plain_auth_resp = await client.post(
                    "/admin-api/system/oauth2/open/authorize",
                    params={
                        "client_id": "default",
                        "response_type": "code",
                        "redirect_uri": "https://admin.example.com/callback",
                        "auto_approve": "false",
                        "scope": '{"user.read":true}',
                        "state": "pkce-plain",
                        "code_challenge": pkce_challenge,
                        "code_challenge_method": "plain",
                    },
                )
                assert (
                    plain_auth_resp.json()["code"]
                    == ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED.code
                )

                # 7b. S256 授权签发授权码并持久化挑战值与方法
                s256_auth_resp = await client.post(
                    "/admin-api/system/oauth2/open/authorize",
                    params={
                        "client_id": "default",
                        "response_type": "code",
                        "redirect_uri": "https://admin.example.com/callback",
                        "auto_approve": "false",
                        "scope": '{"user.read":true}',
                        "state": "pkce-s256",
                        "code_challenge": pkce_challenge,
                        "code_challenge_method": "S256",
                    },
                )
                assert s256_auth_resp.json()["code"] == 0, s256_auth_resp.text
                pkce_code = parse_qs(urlsplit(s256_auth_resp.json()["data"]).query)["code"][0]
                with sync_engine.connect() as conn:
                    stored_challenge, stored_method = conn.execute(
                        select(
                            OAuth2CodeDO.code_challenge, OAuth2CodeDO.code_challenge_method
                        ).where(OAuth2CodeDO.code_digest == OpaqueToken.digest(pkce_code))
                    ).one()
                assert (stored_challenge, stored_method) == (pkce_challenge, "S256")

                # 7c. 缺 code_verifier 报专用缺失错误码
                missing_verifier_resp = await client.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={
                        "grant_type": "authorization_code",
                        "code": pkce_code,
                        "redirect_uri": "https://admin.example.com/callback",
                        "state": "pkce-s256",
                    },
                )
                assert (
                    missing_verifier_resp.json()["code"]
                    == ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISSING.code
                )

                # 7d. 错 code_verifier 报专用不匹配错误码
                wrong_verifier_resp = await client.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={
                        "grant_type": "authorization_code",
                        "code": pkce_code,
                        "redirect_uri": "https://admin.example.com/callback",
                        "state": "pkce-s256",
                        "code_verifier": "wrong-" + pkce_verifier,
                    },
                )
                assert (
                    wrong_verifier_resp.json()["code"]
                    == ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISMATCH.code
                )

                # 7e. 匹配 code_verifier 兑换成功并签发可用令牌
                ok_pkce_token_resp = await client.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={
                        "grant_type": "authorization_code",
                        "code": pkce_code,
                        "redirect_uri": "https://admin.example.com/callback",
                        "state": "pkce-s256",
                        "code_verifier": pkce_verifier,
                    },
                )
                assert ok_pkce_token_resp.json()["code"] == 0, ok_pkce_token_resp.text
                pkce_access_token = ok_pkce_token_resp.json()["data"]["accessToken"]
                assert pkce_access_token
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(pkce_access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    is not None
                )

                # 7f. 机密客户端无挑战流程：库中两列为空；带意外 verifier 拒（防降级），不带则成功
                no_pkce_auth_resp = await client.post(
                    "/admin-api/system/oauth2/open/authorize",
                    params={
                        "client_id": "default",
                        "response_type": "code",
                        "redirect_uri": "https://admin.example.com/callback",
                        "auto_approve": "false",
                        "scope": '{"user.read":true}',
                        "state": "no-pkce",
                    },
                )
                assert no_pkce_auth_resp.json()["code"] == 0, no_pkce_auth_resp.text
                no_pkce_code = parse_qs(urlsplit(no_pkce_auth_resp.json()["data"]).query)["code"][0]
                with sync_engine.connect() as conn:
                    null_challenge, null_method = conn.execute(
                        select(
                            OAuth2CodeDO.code_challenge, OAuth2CodeDO.code_challenge_method
                        ).where(OAuth2CodeDO.code_digest == OpaqueToken.digest(no_pkce_code))
                    ).one()
                assert (null_challenge, null_method) == (None, None)

                unexpected_verifier_resp = await client.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={
                        "grant_type": "authorization_code",
                        "code": no_pkce_code,
                        "redirect_uri": "https://admin.example.com/callback",
                        "state": "no-pkce",
                        "code_verifier": pkce_verifier,
                    },
                )
                assert (
                    unexpected_verifier_resp.json()["code"]
                    == ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_UNEXPECTED.code
                )

                ok_no_pkce_token_resp = await client.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={
                        "grant_type": "authorization_code",
                        "code": no_pkce_code,
                        "redirect_uri": "https://admin.example.com/callback",
                        "state": "no-pkce",
                    },
                )
                assert ok_no_pkce_token_resp.json()["code"] == 0, ok_no_pkce_token_resp.text
                no_pkce_access_token = ok_no_pkce_token_resp.json()["data"]["accessToken"]
                assert no_pkce_access_token
                assert (
                    await token_service.resolve_session(
                        OpaqueToken.digest(no_pkce_access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                    is not None
                )

                # 8. 缺失全局授权版本行时，入口主读与会话解析均直接报 ValueError；版本为 0 时合法保留 0:0
                with sync_engine.begin() as conn:
                    conn.execute(
                        delete(AuthorizationRevisionDO).where(AuthorizationRevisionDO.id == 1)
                    )
                with pytest.raises(ValueError, match="全局授权版本"):
                    await auth_mapper.authorization_revision(1001)
                with pytest.raises(ValueError, match="全局授权版本"):
                    await token_service.resolve_session(
                        OpaqueToken.digest(rotated_admin_sec.access_token),
                        application_id=app_id,
                        domain="admin",
                    )
                with sync_engine.begin() as conn:
                    conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1, revision=0, create_time=now, update_time=now, deleted=False
                        )
                    )
                assert await auth_mapper.authorization_revision(1001) == "0:0"
                zero_session = await token_service.resolve_session(
                    OpaqueToken.digest(rotated_admin_sec.access_token),
                    application_id=app_id,
                    domain="admin",
                )
                assert zero_session is not None and zero_session.authorization_revision == "0:0"


@pytest.mark.unit
def test_dual_domain_tables_fk_closure_and_repo_root():
    """验证双域实库测试建表集合外键完全闭环且仓库根目录定位正确。"""
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / "dushan-backend").is_dir()
    tables = _dual_domain_tables()
    table_names = {table.name for table in tables}
    missing = sorted(
        {
            fk.column.table.name
            for table in tables
            for fk in table.foreign_keys
            if fk.column.table.name not in table_names
        }
    )
    assert missing == [], f"双域测试建表集合缺少外键引用表：{missing}"


@pytest.mark.unit
async def test_sqlite_dual_domain_auth_logout_and_revision_contracts(tmp_path, monkeypatch):
    """离线 SQLite 运行时端到端验证双域双客户端续期、交错注销、错应用、错族与缺失全局版本。"""
    from sqlalchemy import create_engine

    from module_member.dal.dataobject.user.member_user_do import MemberUserDO
    from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
        OAuth2AccessTokenRedisDAO,
    )

    db_file = (tmp_path / "dual_domain.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        MemberUserDO.metadata.create_all(sync_engine, tables=_dual_domain_tables())
        _seed_dual_domain_data(sync_engine)

        async def _noop_cache_token(_self, _token):
            return None

        async def _noop_delete_many(_self, _digests):
            return 0

        monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "cache_token", _noop_cache_token)
        monkeypatch.setattr(OAuth2AccessTokenRedisDAO, "delete_many", _noop_delete_many)

        runtime_app = _create_dual_domain_runtime_app(
            tmp_path,
            db_url=f"sqlite+aiosqlite:///{db_file}",
            redis_port=None,
            enable_cache=False,
        )
        async with asyncio.timeout(60):
            await _run_dual_domain_auth_revocation_scenario(runtime_app, sync_engine)
    finally:
        sync_engine.dispose()


@pytest.mark.asyncio
async def test_real_mysql_redis_dual_domain_auth_logout_and_revision_contracts(tmp_path):
    """真 MySQL + 真 Redis 验证双域双客户端续期、两族交错注销、仅刷新、错应用、内部错族与缺失全局版本。"""
    import os
    from pathlib import Path

    from fixtures.resource_ownership import owned_mysql_database
    from module_member.dal.dataobject.user.member_user_do import MemberUserDO

    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")

    repo_root = Path(__file__).resolve().parents[2]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="dual_auth_",
        purpose="dual_domain_auth_logout_revision",
        repo_root=repo_root,
        sql_files=(),
        include_redis_db=0,
    ) as handle:
        resources, db_name, _connection = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            MemberUserDO.metadata.create_all(
                sync_engine, tables=_dual_domain_tables(), checkfirst=False
            )
            _seed_dual_domain_data(sync_engine)
            runtime_app = _create_dual_domain_runtime_app(
                tmp_path,
                db_url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4",
                redis_port=resources["redis_port"],
                enable_cache=True,
            )
            bind_application_database(runtime_app, owned_mysql_checkout(resources, db_name))
            async with asyncio.timeout(120):
                await _run_dual_domain_auth_revocation_scenario(runtime_app, sync_engine)
        finally:
            sync_engine.dispose()
