from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, insert, select

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import SessionProvider
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.public import SecurityErrorCodes
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.router import routers as member_routers
from module_system.api.oauth2.oauth2_session_api import OAuth2SessionApi
from module_system.config.system_settings import SystemSettings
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
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

pytestmark = pytest.mark.unit

DESKBASE_UA = "DushanDeskBase/0.2.0 (Windows NT 10.0; Win64; x64)"
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EDGE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)
FIREFOX_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0"
SAFARI_MAC_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def system_routers():
    return member_routers


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def device_env(sqlite_auth_app):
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
        future_at = now + timedelta(hours=2)
        past_at = now - timedelta(minutes=5)
        future_rt = now + timedelta(days=7)
        past_rt = now - timedelta(days=1)

        raw_tokens = {
            # Member 201: current DeskBase session + expired-AT/valid-RT Chrome session
            "member_desk_at": "M-201-DESK-AT-" + "a" * 24,
            "member_desk_rt": "M-201-DESK-RT-" + "a" * 24,
            "member_chrome_expired_at": "M-201-CHRM-AT-" + "b" * 24,
            "member_chrome_valid_rt": "M-201-CHRM-RT-" + "b" * 24,
            # Member 201: same Edge device with two renewable families (one valid AT, one expired AT)
            "member_edge_1_at": "M-201-EDGE1-AT-" + "c" * 24,
            "member_edge_1_rt": "M-201-EDGE1-RT-" + "c" * 24,
            "member_edge_2_expired_at": "M-201-EDGE2-AT-" + "d" * 24,
            "member_edge_2_valid_rt": "M-201-EDGE2-RT-" + "d" * 24,
            # Member 201: rotated family whose UA changed from Firefox to Safari
            "member_rotated_old_at": "M-201-ROT-OLD-AT-" + "e" * 22,
            "member_rotated_old_rt": "M-201-ROT-OLD-RT-" + "e" * 22,
            "member_rotated_new_at": "M-201-ROT-NEW-AT-" + "f" * 22,
            "member_rotated_new_rt": "M-201-ROT-NEW-RT-" + "f" * 22,
            # Member 201: completely dead historical tokens (revoked + fully expired)
            "member_dead_revoked_at": "M-201-DEAD-REV-AT-" + "g" * 22,
            "member_dead_revoked_rt": "M-201-DEAD-REV-RT-" + "g" * 22,
            "member_dead_expired_at": "M-201-DEAD-EXP-AT-" + "h" * 22,
            "member_dead_expired_rt": "M-201-DEAD-EXP-RT-" + "h" * 22,
            # 与管理员同号的会员，在同一客户端登录两次。
            "first_at": "M-100-AT-" + "a" * 30,
            "first_rt": "M-100-RT-" + "a" * 30,
            "second_at": "M-100-AT-" + "b" * 30,
            "second_rt": "M-100-RT-" + "b" * 30,
            # Admin 100: current DeskBase session + expired-AT/valid-RT Chrome session + dead history
            "admin_desk_at": "A-100-DESK-AT-" + "k" * 24,
            "admin_desk_rt": "A-100-DESK-RT-" + "k" * 24,
            "admin_chrome_expired_at": "A-100-CHRM-AT-" + "m" * 24,
            "admin_chrome_valid_rt": "A-100-CHRM-RT-" + "m" * 24,
            "admin_dead_expired_at": "A-100-DEAD-AT-" + "n" * 24,
            "admin_dead_expired_rt": "A-100-DEAD-RT-" + "n" * 24,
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
                                "redirect_uris": ["https://app.example.test/cb"],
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
                        {
                            "id": 100,
                            "username": "admin_device_test",
                            "password": "hashed-password",
                            "nickname": "在线设备管理员",
                            "dept_id": None,
                            "status": StatusEnum.ENABLE.code,
                            "credential_revision": 1,
                            "authorization_revision": 1,
                            "post_ids": [],
                            "create_time": now,
                            "update_time": now,
                            "deleted": False,
                        }
                    )
                )
                await conn.execute(
                    insert(MemberUserDO).values(
                        {
                            "id": 201,
                            "mobile": "13800002011",
                            "email": "m201@example.test",
                            "nickname": "在线设备会员",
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

                await conn.execute(
                    insert(MemberUserDO).values(
                        id=100,
                        mobile="13800002012",
                        nickname="同号会员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        point=0,
                        experience=0,
                        tag_ids=[],
                        create_time=now,
                        update_time=now,
                        deleted=False,
                    )
                )

                def _rt_row(
                    rt_id: int,
                    family_id: str,
                    user_id: int,
                    user_type: int,
                    token_key: str,
                    *,
                    expires_time: datetime,
                    revoked: bool = False,
                    consumed_time: datetime | None = None,
                    created_at: datetime = now,
                ) -> dict:
                    is_member = user_type == UserTypeEnum.MEMBER.code
                    return {
                        "id": rt_id,
                        "application_id": app_id,
                        "domain": "member" if is_member else "admin",
                        "token_digest": OpaqueToken.digest(raw_tokens[token_key]),
                        "family_id": family_id,
                        "user_id": user_id,
                        "user_type": user_type,
                        "client_id": "member" if is_member else "default",
                        "scopes": [],
                        "credential_revision": 1,
                        "revoked": revoked,
                        "consumed_time": consumed_time,
                        "expires_time": expires_time,
                        "create_time": created_at,
                        "update_time": created_at,
                        "deleted": False,
                    }

                def _at_row(
                    at_id: int,
                    rt_id: int,
                    family_id: str,
                    user_id: int,
                    user_type: int,
                    token_key: str,
                    user_agent: str,
                    ipaddr: str,
                    *,
                    expires_time: datetime,
                    revoked: bool = False,
                    created_at: datetime = now,
                ) -> dict:
                    is_member = user_type == UserTypeEnum.MEMBER.code
                    return {
                        "id": at_id,
                        "application_id": app_id,
                        "domain": "member" if is_member else "admin",
                        "token_digest": OpaqueToken.digest(raw_tokens[token_key]),
                        "refresh_token_id": rt_id,
                        "family_id": family_id,
                        "user_id": user_id,
                        "user_type": user_type,
                        "user_info": {"user_agent": user_agent, "ipaddr": ipaddr},
                        "client_id": "member" if is_member else "default",
                        "scopes": [],
                        "credential_revision": 1,
                        "revoked": revoked,
                        "expires_time": expires_time,
                        "create_time": created_at,
                        "update_time": created_at,
                        "deleted": False,
                    }

                member = UserTypeEnum.MEMBER.code
                admin = UserTypeEnum.ADMIN.code
                await conn.execute(
                    insert(OAuth2RefreshTokenDO).values(
                        [
                            _rt_row(8701, "first", 100, member, "first_rt", expires_time=future_rt),
                            _rt_row(
                                8702, "second", 100, member, "second_rt", expires_time=future_rt
                            ),
                            _rt_row(
                                8501,
                                "fam-m-desk",
                                201,
                                member,
                                "member_desk_rt",
                                expires_time=future_rt,
                            ),
                            _rt_row(
                                8502,
                                "fam-m-chrome",
                                201,
                                member,
                                "member_chrome_valid_rt",
                                expires_time=future_rt,
                                created_at=now - timedelta(hours=1),
                            ),
                            _rt_row(
                                8503,
                                "fam-m-edge-1",
                                201,
                                member,
                                "member_edge_1_rt",
                                expires_time=future_rt,
                                created_at=now - timedelta(minutes=20),
                            ),
                            _rt_row(
                                8504,
                                "fam-m-edge-2",
                                201,
                                member,
                                "member_edge_2_valid_rt",
                                expires_time=future_rt,
                                created_at=now - timedelta(minutes=40),
                            ),
                            _rt_row(
                                8505,
                                "fam-m-rotated",
                                201,
                                member,
                                "member_rotated_old_rt",
                                expires_time=future_rt,
                                consumed_time=now - timedelta(minutes=15),
                                created_at=now - timedelta(hours=2),
                            ),
                            _rt_row(
                                8506,
                                "fam-m-rotated",
                                201,
                                member,
                                "member_rotated_new_rt",
                                expires_time=future_rt,
                                created_at=now - timedelta(minutes=15),
                            ),
                            _rt_row(
                                8507,
                                "fam-m-dead-revoked",
                                201,
                                member,
                                "member_dead_revoked_rt",
                                expires_time=future_rt,
                                revoked=True,
                                created_at=now - timedelta(hours=3),
                            ),
                            _rt_row(
                                8508,
                                "fam-m-dead-expired",
                                201,
                                member,
                                "member_dead_expired_rt",
                                expires_time=past_rt,
                                created_at=now - timedelta(days=8),
                            ),
                            _rt_row(
                                8601,
                                "fam-a-desk",
                                100,
                                admin,
                                "admin_desk_rt",
                                expires_time=future_rt,
                            ),
                            _rt_row(
                                8602,
                                "fam-a-chrome",
                                100,
                                admin,
                                "admin_chrome_valid_rt",
                                expires_time=future_rt,
                                created_at=now - timedelta(hours=1),
                            ),
                            _rt_row(
                                8603,
                                "fam-a-dead-expired",
                                100,
                                admin,
                                "admin_dead_expired_rt",
                                expires_time=past_rt,
                                created_at=now - timedelta(days=8),
                            ),
                        ]
                    )
                )
                await conn.execute(
                    insert(OAuth2AccessTokenDO).values(
                        [
                            _at_row(
                                8301,
                                8701,
                                "first",
                                100,
                                member,
                                "first_at",
                                EDGE_UA,
                                "10.0.3.1",
                                expires_time=future_at,
                            ),
                            _at_row(
                                8302,
                                8702,
                                "second",
                                100,
                                member,
                                "second_at",
                                EDGE_UA,
                                "10.0.3.2",
                                expires_time=future_at,
                            ),
                            _at_row(
                                8101,
                                8501,
                                "fam-m-desk",
                                201,
                                member,
                                "member_desk_at",
                                DESKBASE_UA,
                                "10.0.1.1",
                                expires_time=future_at,
                            ),
                            _at_row(
                                8102,
                                8502,
                                "fam-m-chrome",
                                201,
                                member,
                                "member_chrome_expired_at",
                                CHROME_UA,
                                "10.0.1.2",
                                expires_time=past_at,
                                created_at=now - timedelta(hours=1),
                            ),
                            _at_row(
                                8103,
                                8503,
                                "fam-m-edge-1",
                                201,
                                member,
                                "member_edge_1_at",
                                EDGE_UA,
                                "10.0.1.3",
                                expires_time=future_at,
                                created_at=now - timedelta(minutes=20),
                            ),
                            _at_row(
                                8104,
                                8504,
                                "fam-m-edge-2",
                                201,
                                member,
                                "member_edge_2_expired_at",
                                EDGE_UA,
                                "10.0.1.4",
                                expires_time=past_at,
                                created_at=now - timedelta(minutes=40),
                            ),
                            _at_row(
                                8105,
                                8505,
                                "fam-m-rotated",
                                201,
                                member,
                                "member_rotated_old_at",
                                FIREFOX_UA,
                                "10.0.1.5",
                                expires_time=past_at,
                                revoked=True,
                                created_at=now - timedelta(hours=2),
                            ),
                            _at_row(
                                8106,
                                8506,
                                "fam-m-rotated",
                                201,
                                member,
                                "member_rotated_new_at",
                                SAFARI_MAC_UA,
                                "10.0.1.6",
                                expires_time=past_at,
                                revoked=False,
                                created_at=now - timedelta(minutes=15),
                            ),
                            _at_row(
                                8107,
                                8507,
                                "fam-m-dead-revoked",
                                201,
                                member,
                                "member_dead_revoked_at",
                                FIREFOX_UA,
                                "10.0.1.7",
                                expires_time=future_at,
                                revoked=True,
                                created_at=now - timedelta(hours=3),
                            ),
                            _at_row(
                                8108,
                                8508,
                                "fam-m-dead-expired",
                                201,
                                member,
                                "member_dead_expired_at",
                                FIREFOX_UA,
                                "10.0.1.8",
                                expires_time=past_at,
                                revoked=False,
                                created_at=now - timedelta(days=8),
                            ),
                            _at_row(
                                8201,
                                8601,
                                "fam-a-desk",
                                100,
                                admin,
                                "admin_desk_at",
                                DESKBASE_UA,
                                "10.0.2.1",
                                expires_time=future_at,
                            ),
                            _at_row(
                                8202,
                                8602,
                                "fam-a-chrome",
                                100,
                                admin,
                                "admin_chrome_expired_at",
                                CHROME_UA,
                                "10.0.2.2",
                                expires_time=past_at,
                                created_at=now - timedelta(hours=1),
                            ),
                            _at_row(
                                8203,
                                8603,
                                "fam-a-dead-expired",
                                100,
                                admin,
                                "admin_dead_expired_at",
                                FIREFOX_UA,
                                "10.0.2.3",
                                expires_time=past_at,
                                created_at=now - timedelta(days=8),
                            ),
                        ]
                    )
                )
        finally:
            entry.release()

        yield SimpleNamespace(
            client=sqlite_auth_app.client,
            tokens=raw_tokens,
            login_time=now - timedelta(hours=2),
            container=container,
            session_provider=session_provider,
        )


async def _refresh_token_revoked(session_provider: SessionProvider, refresh_token_id: int) -> bool:
    entry = session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            return (
                await conn.execute(
                    select(OAuth2RefreshTokenDO.revoked).where(
                        OAuth2RefreshTokenDO.id == refresh_token_id
                    )
                )
            ).scalar_one()
    finally:
        entry.release()


@pytest.mark.asyncio(loop_scope="module")
async def test_member_online_devices_includes_renewable_and_excludes_historical_tokens(device_env):
    """在线设备列表应显示访问令牌已过期但刷新令牌仍有效的设备，并过滤历史已吊销/已过期会话。"""
    sessions = device_env.container.get(OAuth2SessionApi)
    rows = await sessions.list_user_sessions(201, UserTypeEnum.MEMBER)
    rotated = [row for row in rows if row.family_id == "fam-m-rotated"]
    assert len(rotated) == 1
    assert rotated[0].login_time == device_env.login_time
    assert rotated[0].ipaddr == "10.0.1.6"
    assert "Safari" in rotated[0].device_name
    resp = await device_env.client.get(
        "/app-api/member/user/online-devices",
        headers=_auth(device_env.tokens["member_desk_at"]),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    by_token_id = {item["tokenId"]: item for item in body["data"]}

    # 可续期或活跃设备均在线显示（DeskBase 当前、Chrome 仅刷新令牌有效、Edge 合并、Safari 轮换后仅刷新令牌有效）
    assert set(by_token_id) == {"8101", "8102", "8103", "8106"}
    assert by_token_id["8101"]["isCurrent"] is True
    assert by_token_id["8102"]["online"] is True
    assert by_token_id["8106"]["online"] is True
    # 历史已吊销（8107）、轮换旧令牌（8105）与访问/刷新双过期（8108）均不返回
    for historical_id in ("8105", "8107", "8108"):
        assert historical_id not in by_token_id


@pytest.mark.asyncio(loop_scope="module")
async def test_member_kickout_expired_access_token_revokes_refresh_token_and_blocks_refresh(
    device_env,
):
    """访问令牌已过期但刷新令牌有效时，踢下线必须吊销刷新令牌并阻断后续续期。"""
    kick_resp = await device_env.client.delete(
        "/app-api/member/user/online-devices/8102",
        headers=_auth(device_env.tokens["member_desk_at"]),
    )
    assert kick_resp.status_code == 200
    assert kick_resp.json()["code"] == 0
    assert kick_resp.json()["data"] is True

    assert await _refresh_token_revoked(device_env.session_provider, 8502) is True

    cookie_name = device_env.container.get(MemberAuthSettings).refresh_cookie_name
    refresh_resp = await device_env.client.post(
        "/app-api/member/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Cookie": f"{cookie_name}={device_env.tokens['member_chrome_valid_rt']}",
        },
    )
    assert refresh_resp.json()["code"] != 0


@pytest.mark.asyncio(loop_scope="module")
async def test_member_kickout_nonexistent_and_already_offline_device_returns_error_code(device_env):
    """踢不存在、已下线或双过期的设备均须返回设备不存在或不属于你的错误码，不得假报成功。"""
    headers = _auth(device_env.tokens["member_desk_at"])
    expected_code = ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code

    for token_id in ("999999999", "8102", "8107", "8108"):
        resp = await device_env.client.delete(
            f"/app-api/member/user/online-devices/{token_id}",
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["code"] == expected_code, (token_id, resp.json())


@pytest.mark.asyncio(loop_scope="module")
async def test_member_kickout_revokes_same_device_renewable_families_and_ua_changed_target_family(
    device_env,
):
    """踢下线须同时吊销同设备全部可续期会话族，且对轮换后 UA 变化的目标会话族同样生效。"""
    headers = _auth(device_env.tokens["member_desk_at"])
    cookie_name = device_env.container.get(MemberAuthSettings).refresh_cookie_name

    # Edge 设备包含两个可续期会话族（8103 活跃 AT + 8104 已过期 AT/有效 RT），踢 8103 须全部吊销
    edge_kick = await device_env.client.delete(
        "/app-api/member/user/online-devices/8103",
        headers=headers,
    )
    assert edge_kick.status_code == 200
    assert edge_kick.json()["code"] == 0
    assert await _refresh_token_revoked(device_env.session_provider, 8503) is True
    assert await _refresh_token_revoked(device_env.session_provider, 8504) is True
    # 未被踢的当前 DeskBase 会话保持有效
    assert await _refresh_token_revoked(device_env.session_provider, 8501) is False

    # fam-m-rotated 从 Firefox(8105) 轮换为 Safari(8106)，按旧 token 8105 踢出仍须吊销该会话族
    rot_kick = await device_env.client.delete(
        "/app-api/member/user/online-devices/8105",
        headers=headers,
    )
    assert rot_kick.status_code == 200
    assert rot_kick.json()["code"] == 0
    assert await _refresh_token_revoked(device_env.session_provider, 8506) is True
    rot_refresh = await device_env.client.post(
        "/app-api/member/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Cookie": f"{cookie_name}={device_env.tokens['member_rotated_new_rt']}",
        },
    )
    assert rot_refresh.json()["code"] != 0


@pytest.mark.asyncio(loop_scope="module")
async def test_admin_online_devices_and_kickout_expired_access_token_revokes_refresh_token(
    device_env,
):
    """管理端在线设备同样按可续期会话族判定，踢下线后吊销刷新令牌并阻断续期，重复踢出返回错误码。"""
    headers = _auth(device_env.tokens["admin_desk_at"])
    list_resp = await device_env.client.get(
        "/admin-api/system/user/profile/online-devices",
        headers=headers,
    )
    assert list_resp.status_code == 200
    list_body = list_resp.json()
    assert list_body["code"] == 0
    by_token_id = {item["tokenId"]: item for item in list_body["data"]}
    assert set(by_token_id) == {"8201", "8202"}
    assert by_token_id["8201"]["isCurrent"] is True
    assert by_token_id["8202"]["online"] is True

    kick_resp = await device_env.client.delete(
        "/admin-api/system/user/profile/online-devices/8202",
        headers=headers,
    )
    assert kick_resp.status_code == 200
    assert kick_resp.json()["code"] == 0
    assert kick_resp.json()["data"] is True
    assert await _refresh_token_revoked(device_env.session_provider, 8602) is True

    cookie_name = device_env.container.get(SystemSettings).refresh_cookie_name
    refresh_resp = await device_env.client.post(
        "/admin-api/system/auth/refresh-token",
        headers={
            "Origin": "http://testserver",
            "Authorization": f"Bearer {device_env.tokens['admin_chrome_expired_at']}",
            "Cookie": f"{cookie_name}={device_env.tokens['admin_chrome_valid_rt']}",
        },
    )
    assert refresh_resp.json()["code"] != 0

    repeat_kick = await device_env.client.delete(
        "/admin-api/system/user/profile/online-devices/8202",
        headers=headers,
    )
    assert repeat_kick.status_code == 200
    assert repeat_kick.json()["code"] == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code


@pytest.mark.asyncio(loop_scope="module")
async def test_user_sessions_isolate_type_owner_and_individual_family(device_env):
    sessions = device_env.container.get(OAuth2SessionApi)
    member = UserTypeEnum.MEMBER
    rows = await sessions.list_user_sessions(100, member)
    assert {row.family_id for row in rows} == {"first", "second"}
    assert len(rows) == 2
    for foreign in ("fam-m-desk", "fam-a-desk"):
        with pytest.raises(ServiceException) as error:
            await sessions.revoke_user_session(100, member, foreign)
        assert error.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    assert not await _refresh_token_revoked(device_env.session_provider, 8501)
    assert not await _refresh_token_revoked(device_env.session_provider, 8601)

    async def devices(token_key):
        return await device_env.client.get(
            "/app-api/member/user/online-devices", headers=_auth(device_env.tokens[token_key])
        )

    assert (await devices("first_at")).json()["code"] == 0
    await sessions.revoke_user_session(100, member, "first")
    assert await _refresh_token_revoked(device_env.session_provider, 8701)
    assert (await devices("first_at")).json()["code"] == SecurityErrorCodes.REVOKED.code
    assert (await devices("second_at")).json()["code"] == 0
    assert [row.family_id for row in await sessions.list_user_sessions(100, member)] == ["second"]
