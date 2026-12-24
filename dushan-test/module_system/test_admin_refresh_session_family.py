from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import event, insert, select

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.starter_database.public import SessionProvider
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.router import routers as member_routers
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.controller.admin.auth.vo.auth.auth_login_resp_vo import AuthLoginRespVO
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO

pytestmark = pytest.mark.unit


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _refresh_request(
    *,
    origin: str | None = "http://testserver",
    cookie: str | None = None,
    authorization: str | None = None,
) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    if cookie is not None:
        headers.append((b"cookie", cookie.encode()))
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin-api/system/auth/refresh-token",
            "headers": headers,
        }
    )


async def test_admin_refresh_controller_requires_bearer_and_forwards_access_token():
    """管理端刷新控制器必须校验原访问令牌并转发给服务，缺失或非 Bearer 零写拒绝。"""
    settings = SimpleNamespace(
        allowed_origins=("http://testserver",),
        default_client_id="default",
        refresh_cookie_name="system_refresh",
        refresh_cookie_secure=False,
    )
    refresh_secret = OpaqueToken.generate()
    access_secret = OpaqueToken.generate()
    now_ms = int((datetime.now(UTC) + timedelta(minutes=30)).timestamp() * 1000)
    rotated = AuthLoginRespVO(
        user_id="100",
        access_token=OpaqueToken.generate(),
        refresh_token=OpaqueToken.generate(),
        expires_time=now_ms,
        refresh_expires_time=now_ms,
    )

    # 1. 缺少 Authorization 头 -> 拒绝并抛 MISSING，零服务调用、零 Set-Cookie
    auth = SimpleNamespace(refresh_token=AsyncMock(return_value=rotated))
    resp_missing = Response()
    with pytest.raises(SecurityException) as err_missing:
        await AuthController.refresh_token.__wrapped__(
            request=_refresh_request(cookie=f"system_refresh={refresh_secret}"),
            response=resp_missing,
            auth=auth,
            settings=settings,
            credentials=None,
        )
    assert err_missing.value.error_code is SecurityErrorCodes.MISSING
    assert "set-cookie" not in resp_missing.headers
    auth.refresh_token.assert_not_awaited()

    # 2. 非法 Authorization 头（非 Bearer）-> 拒绝并抛 INVALID，零服务调用
    resp_bad_scheme = Response()
    with pytest.raises(SecurityException) as err_scheme:
        await AuthController.refresh_token.__wrapped__(
            request=_refresh_request(
                cookie=f"system_refresh={refresh_secret}",
                authorization="Basic Y2xpZW50OnNlY3JldA==",
            ),
            response=resp_bad_scheme,
            auth=auth,
            settings=settings,
            credentials=None,
        )
    assert err_scheme.value.error_code is SecurityErrorCodes.INVALID
    assert "set-cookie" not in resp_bad_scheme.headers
    auth.refresh_token.assert_not_awaited()

    # 3. 携带合法 Bearer 与刷新 Cookie -> 透传原访问令牌并轮换 Cookie
    resp_ok = Response()
    result = await AuthController.refresh_token.__wrapped__(
        request=_refresh_request(
            cookie=f"system_refresh={refresh_secret}",
            authorization=f"Bearer {access_secret}",
        ),
        response=resp_ok,
        auth=auth,
        settings=settings,
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=access_secret),
    )
    assert result.code == 0 and result.data.access_token == rotated.access_token
    auth.refresh_token.assert_awaited_once_with(
        refresh_secret, "default", access_token=access_secret
    )
    assert f"system_refresh={rotated.refresh_token}" in resp_ok.headers["set-cookie"]


@pytest.fixture(scope="module")
def system_routers():
    return member_routers


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def refresh_env(sqlite_auth_app):
    application = sqlite_auth_app.application
    container = application.container
    session_provider = sqlite_auth_app.session_provider
    do_models = (
        DeptDO,
        AdminUserDO,
        RoleDO,
        UserRoleDO,
        MenuDO,
        RoleMenuDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2RefreshTokenDO,
        OAuth2AccessTokenDO,
        MemberLevelDO,
        MemberUserDO,
    )
    with application.execution():
        security = container.get(SecurityService)
        app_id = security.settings.application_id
        now = _utc_now()
        past_at = now - timedelta(minutes=10)
        future_at = now + timedelta(hours=2)
        future_rt = now + timedelta(days=7)

        tokens = {
            "admin_100_fam_a_at": OpaqueToken.generate(),
            "admin_100_fam_a_rt": OpaqueToken.generate(),
            "admin_100_fam_b_at": OpaqueToken.generate(),
            "admin_100_fam_b_rt": OpaqueToken.generate(),
            "admin_101_fam_c_at": OpaqueToken.generate(),
            "admin_101_fam_c_rt": OpaqueToken.generate(),
            "admin_100_replay_at": OpaqueToken.generate(),
            "admin_100_replay_old_rt": OpaqueToken.generate(),
            "admin_100_replay_cur_rt": OpaqueToken.generate(),
            "admin_100_replay_cur_at": OpaqueToken.generate(),
            "member_201_at": OpaqueToken.generate(),
            "member_201_rt": OpaqueToken.generate(),
        }

        entry = session_provider._transactions.registry.acquire(readonly=False)
        try:

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _enable_fk(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            async with entry.engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: AdminUserDO.metadata.create_all(
                        sync_conn, tables=[cls.__table__ for cls in do_models]
                    )
                )
                await conn.execute(
                    insert(AuthorizationRevisionDO).values(
                        id=1, revision=1, create_time=now, update_time=now, deleted=False
                    )
                )
                await conn.execute(
                    insert(OAuth2ClientDO).values(
                        [
                            {
                                "id": 101,
                                "client_id": "member",
                                "secret": "member-secret",
                                "name": "会员端",
                                "logo": "https://cdn.example.test/member.png",
                                "status": StatusEnum.ENABLE.code,
                                "user_type": UserTypeEnum.MEMBER.code,
                                "access_token_validity_seconds": 1800,
                                "refresh_token_validity_seconds": 86400,
                                "redirect_uris": ["https://member.example.test/cb"],
                                "authorized_grant_types": ["password", "refresh_token"],
                                "scopes": [],
                                "credential_revision": 1,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            },
                            {
                                "id": 102,
                                "client_id": "default",
                                "secret": "admin-secret",
                                "name": "管理端",
                                "logo": "https://cdn.example.test/admin.png",
                                "status": StatusEnum.ENABLE.code,
                                "user_type": UserTypeEnum.ADMIN.code,
                                "access_token_validity_seconds": 1800,
                                "refresh_token_validity_seconds": 86400,
                                "redirect_uris": ["https://admin.example.test/cb"],
                                "authorized_grant_types": ["password", "refresh_token"],
                                "scopes": [],
                                "credential_revision": 1,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            },
                        ]
                    )
                )
                await conn.execute(
                    insert(AdminUserDO).values(
                        [
                            {
                                "id": 100,
                                "username": "admin_100",
                                "password": "hashed-password",
                                "nickname": "管理员100",
                                "dept_id": None,
                                "status": StatusEnum.ENABLE.code,
                                "credential_revision": 1,
                                "authorization_revision": 1,
                                "post_ids": [],
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            },
                            {
                                "id": 101,
                                "username": "admin_101",
                                "password": "hashed-password",
                                "nickname": "管理员101",
                                "dept_id": None,
                                "status": StatusEnum.ENABLE.code,
                                "credential_revision": 1,
                                "authorization_revision": 1,
                                "post_ids": [],
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            },
                        ]
                    )
                )
                await conn.execute(
                    insert(MemberUserDO).values(
                        {
                            "id": 201,
                            "mobile": "13800002011",
                            "email": "m201@example.test",
                            "nickname": "会员201",
                            "status": StatusEnum.ENABLE.code,
                            "credential_revision": 1,
                            "point": 0,
                            "experience": 0,
                            "tag_ids": [],
                            "create_time": now,
                            "update_time": now,
                            "deleted": False,
                        }
                    )
                )

                admin = UserTypeEnum.ADMIN.code
                member = UserTypeEnum.MEMBER.code

                def _rt(rt_id, fam, uid, utype, key, *, consumed=None):
                    is_member = utype == member
                    return {
                        "id": rt_id,
                        "application_id": app_id,
                        "domain": "member" if is_member else "admin",
                        "token_digest": OpaqueToken.digest(tokens[key]),
                        "family_id": fam,
                        "user_id": uid,
                        "user_type": utype,
                        "client_id": "member" if is_member else "default",
                        "scopes": [],
                        "credential_revision": 1,
                        "revoked": False,
                        "consumed_time": consumed,
                        "expires_time": future_rt,
                        "create_time": now,
                        "update_time": now,
                        "deleted": False,
                    }

                def _at(at_id, rt_id, fam, uid, utype, key, *, expires):
                    is_member = utype == member
                    return {
                        "id": at_id,
                        "application_id": app_id,
                        "domain": "member" if is_member else "admin",
                        "token_digest": OpaqueToken.digest(tokens[key]),
                        "refresh_token_id": rt_id,
                        "family_id": fam,
                        "user_id": uid,
                        "user_type": utype,
                        "client_id": "member" if is_member else "default",
                        "scopes": [],
                        "credential_revision": 1,
                        "revoked": False,
                        "expires_time": expires,
                        "create_time": now,
                        "update_time": now,
                        "deleted": False,
                    }

                await conn.execute(
                    insert(OAuth2RefreshTokenDO).values(
                        [
                            _rt(9001, "fam-a", 100, admin, "admin_100_fam_a_rt"),
                            _rt(9002, "fam-b", 100, admin, "admin_100_fam_b_rt"),
                            _rt(9003, "fam-c", 101, admin, "admin_101_fam_c_rt"),
                            _rt(
                                9004,
                                "fam-replay",
                                100,
                                admin,
                                "admin_100_replay_old_rt",
                                consumed=now - timedelta(minutes=2),
                            ),
                            _rt(9005, "fam-replay", 100, admin, "admin_100_replay_cur_rt"),
                            _rt(9006, "fam-member", 201, member, "member_201_rt"),
                        ]
                    )
                )
                await conn.execute(
                    insert(OAuth2AccessTokenDO).values(
                        [
                            _at(
                                9101,
                                9001,
                                "fam-a",
                                100,
                                admin,
                                "admin_100_fam_a_at",
                                expires=past_at,
                            ),
                            _at(
                                9102,
                                9002,
                                "fam-b",
                                100,
                                admin,
                                "admin_100_fam_b_at",
                                expires=past_at,
                            ),
                            _at(
                                9103,
                                9003,
                                "fam-c",
                                101,
                                admin,
                                "admin_101_fam_c_at",
                                expires=past_at,
                            ),
                            _at(
                                9104,
                                9004,
                                "fam-replay",
                                100,
                                admin,
                                "admin_100_replay_at",
                                expires=past_at,
                            ),
                            _at(
                                9105,
                                9005,
                                "fam-replay",
                                100,
                                admin,
                                "admin_100_replay_cur_at",
                                expires=future_at,
                            ),
                            _at(
                                9106,
                                9006,
                                "fam-member",
                                201,
                                member,
                                "member_201_at",
                                expires=past_at,
                            ),
                        ]
                    )
                )
        finally:
            entry.release()

        yield SimpleNamespace(
            client=sqlite_auth_app.client,
            container=container,
            session_provider=session_provider,
            tokens=tokens,
        )


async def _load_rt_state(session_provider: SessionProvider, rt_id: int) -> tuple[bool, object]:
    entry = session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            row = (
                await conn.execute(
                    select(OAuth2RefreshTokenDO.revoked, OAuth2RefreshTokenDO.consumed_time).where(
                        OAuth2RefreshTokenDO.id == rt_id
                    )
                )
            ).one()
            return bool(row[0]), row[1]
    finally:
        entry.release()


@pytest.mark.asyncio(loop_scope="module")
async def test_admin_refresh_enforces_same_session_family_without_touching_new_family(refresh_env):
    """管理端刷新必须同族匹配：跨族/异人/异域/缺头拒绝且零消费，新族完整可续，同族重放仍吊销，会员刷新契约不变。"""
    admin_cookie = refresh_env.container.get(SystemSettings).refresh_cookie_name
    member_cookie = refresh_env.container.get(MemberAuthSettings).refresh_cookie_name

    # 1. 同一管理用户的旧族访问令牌 + 新族刷新 Cookie -> 拒绝且不消费、不吊销新族
    cross_family = await refresh_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {refresh_env.tokens['admin_100_fam_a_at']}",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_fam_b_rt']}",
        },
    )
    assert cross_family.json()["code"] == SecurityErrorCodes.INVALID.code
    assert "set-cookie" not in cross_family.headers
    assert await _load_rt_state(refresh_env.session_provider, 9002) == (False, None)

    # 2. 异人访问令牌 + 新族刷新 Cookie -> 拒绝且不消费
    cross_user = await refresh_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {refresh_env.tokens['admin_101_fam_c_at']}",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_fam_b_rt']}",
        },
    )
    assert cross_user.json()["code"] == SecurityErrorCodes.INVALID.code
    assert await _load_rt_state(refresh_env.session_provider, 9002) == (False, None)

    # 3. 会员域访问令牌 / 未知访问令牌 / 畸形访问令牌 / 缺 Authorization 头 -> 均拒绝且不消费
    for header_value, expected_code in (
        (f"Bearer {refresh_env.tokens['member_201_at']}", SecurityErrorCodes.INVALID.code),
        (f"Bearer {OpaqueToken.generate()}", SecurityErrorCodes.INVALID.code),
        ("Bearer short-malformed", SecurityErrorCodes.INVALID.code),
        (None, SecurityErrorCodes.MISSING.code),
    ):
        headers = {
            "Origin": "http://testserver",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_fam_b_rt']}",
        }
        if header_value is not None:
            headers["Authorization"] = header_value
        denied = await refresh_env.client.post(
            "/admin-api/system/auth/refresh-token", headers=headers
        )
        assert denied.json()["code"] == expected_code
        assert "set-cookie" not in denied.headers
        assert await _load_rt_state(refresh_env.session_provider, 9002) == (False, None)

    # 4. 异族访问令牌 + 已消费的另一族刷新 Cookie -> 返回 INVALID，且不误吊销另一族
    cross_consumed = await refresh_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {refresh_env.tokens['admin_100_fam_a_at']}",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_replay_old_rt']}",
        },
    )
    assert cross_consumed.json()["code"] == SecurityErrorCodes.INVALID.code
    assert await _load_rt_state(refresh_env.session_provider, 9005) == (False, None)

    # 5. 同族正常续期（访问令牌已过期仍可凭同族有效刷新 Cookie 轮换成功）
    same_family = await refresh_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {refresh_env.tokens['admin_100_fam_b_at']}",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_fam_b_rt']}",
        },
    )
    body = same_family.json()
    assert body["code"] == 0
    assert body["data"]["userId"] == "100"
    assert body["data"]["accessToken"] != refresh_env.tokens["admin_100_fam_b_at"]
    assert f"{admin_cookie}=" in same_family.headers["set-cookie"]
    revoked_b, consumed_b = await _load_rt_state(refresh_env.session_provider, 9002)
    assert revoked_b is False and consumed_b is not None

    # 6. 同族重放已消费的刷新令牌 -> 仍触发整族吊销并返回 REVOKED
    replay = await refresh_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {refresh_env.tokens['admin_100_replay_at']}",
            "Cookie": f"{admin_cookie}={refresh_env.tokens['admin_100_replay_old_rt']}",
        },
    )
    assert replay.json()["code"] == SecurityErrorCodes.REVOKED.code
    revoked_replay_cur, _ = await _load_rt_state(refresh_env.session_provider, 9005)
    assert revoked_replay_cur is True

    # 7. 会员端刷新入口契约保持不变（不要求 Authorization 头）
    member_refresh = await refresh_env.client.post(
        "/app-api/member/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Cookie": f"{member_cookie}={refresh_env.tokens['member_201_rt']}",
        },
    )
    member_body = member_refresh.json()
    assert member_body["code"] == 0
    assert member_body["data"]["userId"] == "201"
