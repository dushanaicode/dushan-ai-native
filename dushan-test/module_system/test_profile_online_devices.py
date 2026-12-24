from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.user.user_profile_service_impl import UserProfileServiceImpl

pytestmark = pytest.mark.unit

CHROME_130_WIN = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
CHROME_131_WIN = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EDGE_WIN = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)
CHROME_MAC = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DESKBASE_WIN = "DushanDeskBase/0.1.0 (Windows NT 10.0; Win64; x64)"
IPHONE_17 = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
IPHONE_18 = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _token(
    token_id: int,
    family_id: str,
    created_at: datetime,
    *,
    user_id: int = 1,
    user_type: int = UserTypeEnum.ADMIN.code,
    revoked: bool = False,
    expired: bool = False,
    user_info: dict | None = None,
) -> OAuth2AccessTokenDO:
    now = _now()
    expires = now - timedelta(minutes=5) if expired else now + timedelta(hours=1)
    return OAuth2AccessTokenDO(
        id=token_id,
        user_id=user_id,
        user_type=user_type,
        family_id=family_id,
        token_digest=f"digest-{token_id}",
        create_time=created_at,
        expires_time=expires,
        revoked=revoked,
        user_info={} if user_info is None else user_info,
    )


def _service(
    rows: list[OAuth2AccessTokenDO],
    *,
    by_id: dict[int, OAuth2AccessTokenDO] | None = None,
    active_refresh_families: set[str] | None = None,
):
    service = UserProfileServiceImpl()
    mapping = {row.id: row for row in rows} if by_id is None else by_id
    refresh_families = set() if active_refresh_families is None else set(active_refresh_families)
    now = _now()
    active_rows = [
        row
        for row in rows
        if not row.revoked and (row.expires_time > now or row.family_id in refresh_families)
    ]

    async def _revoke_active_families(user_id: int, user_type: int, family_ids: set[str]) -> int:
        active_families = {
            row.family_id
            for row in rows
            if row.user_id == user_id
            and row.user_type == user_type
            and not row.revoked
            and row.expires_time > _now()
        } | refresh_families
        return len(set(family_ids) & active_families)

    service.tokens = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=lambda tid: mapping.get(tid))
    )
    service.oauth2_token_service = SimpleNamespace(
        get_active_access_tokens_by_user_id=AsyncMock(return_value=active_rows),
        revoke_active_families=AsyncMock(side_effect=_revoke_active_families),
    )
    return service


async def test_same_ua_three_logins_merge_into_one_row_with_latest_metadata_and_online_token():
    t1 = _token(
        1,
        "fam-1",
        datetime(2026, 1, 1, 10, 0),
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "10.0.0.1", "login_location": "北京"},
    )
    t2 = _token(
        2,
        "fam-2",
        datetime(2026, 1, 1, 11, 0),
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "10.0.0.2", "login_location": "上海"},
    )
    t3 = _token(
        3,
        "fam-3",
        datetime(2026, 1, 1, 12, 0),
        expired=True,
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "10.0.0.3", "login_location": "深圳"},
    )
    service = _service([t1, t2, t3], active_refresh_families={"fam-3"})
    session = SimpleNamespace(account_id="1", token_digest=t1.token_digest)

    devices = await service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert len(devices) == 1
    device = devices[0]
    assert device.token_id == str(t2.id)
    assert device.device_name == "Chrome · Windows 10"
    assert device.browser == "Chrome 131.0.0"
    assert device.os == "Windows 10"
    assert device.ip_address == "10.0.0.3"
    assert device.login_location == "深圳"
    assert device.login_time == t3.create_time
    assert device.online is True
    assert device.is_current is True


async def test_same_ua_different_ips_merge_and_offline_picks_latest_token():
    first = _token(
        10,
        "fam-a",
        datetime(2026, 1, 1, 8, 0),
        revoked=True,
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "192.0.2.1", "login_location": "杭州"},
    )
    second = _token(
        11,
        "fam-b",
        datetime(2026, 1, 1, 9, 0),
        expired=True,
        user_info={
            "user_agent": CHROME_131_WIN,
            "ipaddr": "198.51.100.2",
            "login_location": "广州",
        },
    )
    # 无可续期刷新令牌时，历史已吊销/已过期记录不再返回
    offline_service = _service([first, second])
    session = SimpleNamespace(account_id="1", token_digest="other-digest")
    assert await offline_service.get_user_online_devices(session, UserTypeEnum.ADMIN) == []

    # 刷新令牌仍有效时，访问令牌已过期的设备仍按最新可续期会话返回并显示在线
    renewable_service = _service([first, second], active_refresh_families={"fam-b"})
    devices = await renewable_service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert len(devices) == 1
    device = devices[0]
    assert device.token_id == str(second.id)
    assert device.ip_address == "198.51.100.2"
    assert device.login_location == "广州"
    assert device.online is True
    assert device.is_current is False


async def test_version_upgrades_merge_while_different_browser_or_os_stay_separate():
    chrome_old = _token(
        21,
        "fam-chrome-old",
        datetime(2026, 1, 1, 9, 0),
        user_info={"user_agent": CHROME_130_WIN, "ipaddr": "10.0.0.1"},
    )
    chrome_new = _token(
        22,
        "fam-chrome-new",
        datetime(2026, 1, 1, 10, 0),
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "10.0.0.1"},
    )
    edge = _token(
        23,
        "fam-edge",
        datetime(2026, 1, 1, 11, 0),
        user_info={"user_agent": EDGE_WIN, "ipaddr": "10.0.0.1"},
    )
    mac_chrome = _token(
        24,
        "fam-mac",
        datetime(2026, 1, 1, 12, 0),
        user_info={"user_agent": CHROME_MAC, "ipaddr": "10.0.0.1"},
    )
    iphone_old = _token(
        25,
        "fam-ios-old",
        datetime(2026, 1, 1, 8, 0),
        user_info={"user_agent": IPHONE_17, "ipaddr": "10.0.0.2"},
    )
    iphone_new = _token(
        26,
        "fam-ios-new",
        datetime(2026, 1, 1, 13, 0),
        user_info={"user_agent": IPHONE_18, "ipaddr": "10.0.0.2"},
    )
    service = _service([chrome_old, chrome_new, edge, mac_chrome, iphone_old, iphone_new])
    session = SimpleNamespace(account_id="1", token_digest=chrome_old.token_digest)

    devices = await service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert [d.device_name for d in devices] == [
        "Chrome · Windows 10",
        "iPhone · iOS 18",
        "Chrome · Mac OS X 14",
        "Edge · Windows 10",
    ]
    assert devices[0].is_current is True
    assert devices[0].browser == "Chrome 131.0.0"
    assert devices[1].os == "iOS 18.1"
    assert all(not d.is_current for d in devices[1:])


async def test_deskbase_legacy_token_reparses_user_agent_without_stored_fallback():
    deskbase_legacy = _token(
        31,
        "fam-deskbase",
        datetime(2026, 1, 1, 10, 0),
        user_info={
            "user_agent": DESKBASE_WIN,
            "browser": "Other",
            "os": "OldOS 99",
            "ipaddr": "127.0.0.1",
        },
    )
    service = _service([deskbase_legacy])
    session = SimpleNamespace(account_id="1", token_digest=deskbase_legacy.token_digest)

    devices = await service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert len(devices) == 1
    assert devices[0].device_name == "DushanDeskBase · Windows 10"
    assert devices[0].browser == "DushanDeskBase 0.1.0"
    assert devices[0].os == "Windows 10"


async def test_empty_and_unparseable_uas_group_as_unknown_without_stored_fallback():
    no_ua_with_legacy_fields = _token(
        41,
        "fam-no-ua",
        datetime(2026, 1, 1, 10, 0),
        user_info={"browser": "Chrome 130.0.0", "os": "Windows 10", "ipaddr": "10.0.0.1"},
    )
    empty_ua = _token(
        42,
        "fam-empty",
        datetime(2026, 1, 1, 11, 0),
        user_info={"user_agent": "", "ipaddr": "10.0.0.2"},
    )
    node_ua = _token(
        43,
        "fam-node",
        datetime(2026, 1, 1, 12, 0),
        user_info={"user_agent": "node", "ipaddr": "10.0.0.3"},
    )
    service = _service([no_ua_with_legacy_fields, empty_ua, node_ua])
    session = SimpleNamespace(account_id="1", token_digest=empty_ua.token_digest)

    devices = await service.get_user_online_devices(session, UserTypeEnum.ADMIN)

    assert len(devices) == 1
    device = devices[0]
    assert device.token_id == str(node_ua.id)
    assert device.device_name is None
    assert device.browser is None
    assert device.os is None
    assert device.ip_address == "10.0.0.3"
    assert device.online is True
    assert device.is_current is True


async def test_kickout_device_revokes_all_online_sessions_of_that_device_only():
    target_online_1 = _token(
        51,
        "fam-chrome-1",
        datetime(2026, 1, 1, 9, 0),
        user_info={"user_agent": CHROME_130_WIN},
    )
    target_online_2 = _token(
        52,
        "fam-chrome-2",
        datetime(2026, 1, 1, 10, 0),
        user_info={"user_agent": CHROME_131_WIN},
    )
    target_revoked = _token(
        53,
        "fam-chrome-3",
        datetime(2026, 1, 1, 8, 0),
        revoked=True,
        user_info={"user_agent": CHROME_131_WIN},
    )
    target_expired = _token(
        54,
        "fam-chrome-4",
        datetime(2026, 1, 1, 7, 0),
        expired=True,
        user_info={"user_agent": CHROME_131_WIN},
    )
    other_device = _token(
        55,
        "fam-deskbase",
        datetime(2026, 1, 1, 11, 0),
        user_info={"user_agent": DESKBASE_WIN},
    )
    service = _service(
        [target_online_1, target_online_2, target_revoked, target_expired, other_device]
    )

    await service.kickout_online_device(target_online_2.id, current_user_id=1)

    service.oauth2_token_service.get_active_access_tokens_by_user_id.assert_awaited_once_with(
        1, UserTypeEnum.ADMIN.code
    )
    service.oauth2_token_service.revoke_active_families.assert_awaited_once_with(
        1, UserTypeEnum.ADMIN.code, {target_online_1.family_id, target_online_2.family_id}
    )


async def test_kickout_other_users_or_missing_token_raises_not_owner():
    other_user_token = _token(
        61,
        "fam-other-user",
        datetime(2026, 1, 1, 9, 0),
        user_id=2,
        user_info={"user_agent": CHROME_131_WIN},
    )
    service = _service([other_user_token])

    with pytest.raises(ServiceException) as exc_info:
        await service.kickout_online_device(other_user_token.id, current_user_id=1)
    assert exc_info.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER

    with pytest.raises(ServiceException) as exc_missing:
        await service.kickout_online_device(999, current_user_id=1)
    assert exc_missing.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    service.oauth2_token_service.revoke_active_families.assert_not_awaited()


async def test_kickout_unknown_device_only_revokes_unknown_online_sessions():
    unknown_empty = _token(
        71,
        "fam-unknown-1",
        datetime(2026, 1, 1, 9, 0),
        user_info={"user_agent": ""},
    )
    unknown_node = _token(
        72,
        "fam-unknown-2",
        datetime(2026, 1, 1, 10, 0),
        user_info={"user_agent": "node"},
    )
    known = _token(
        73,
        "fam-known",
        datetime(2026, 1, 1, 11, 0),
        user_info={"user_agent": DESKBASE_WIN},
    )
    service = _service([unknown_empty, unknown_node, known])

    await service.kickout_online_device(unknown_node.id, current_user_id=1)

    service.oauth2_token_service.revoke_active_families.assert_awaited_once_with(
        1, UserTypeEnum.ADMIN.code, {unknown_empty.family_id, unknown_node.family_id}
    )


async def test_kickout_different_user_type_with_same_user_id_raises_not_owner():
    """同一 user_id 但不同 user_type 的令牌不得互踢，必须抛 USER_KICKOUT_DEVICE_NOT_OWNER。"""
    member_token = _token(
        81,
        "fam-member-same-id",
        datetime(2026, 1, 1, 9, 0),
        user_id=1,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": DESKBASE_WIN},
    )
    service = _service([member_token])

    with pytest.raises(ServiceException) as exc_info:
        await service.kickout_online_device(member_token.id, current_user_id=1)

    assert exc_info.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    service.oauth2_token_service.revoke_active_families.assert_not_awaited()


async def test_kickout_already_offline_device_raises_not_owner():
    """目标设备已不在线且未实际吊销任何会话族时，必须抛 USER_KICKOUT_DEVICE_NOT_OWNER。"""
    expired_token = _token(
        91,
        "fam-expired-only",
        datetime(2026, 1, 1, 9, 0),
        expired=True,
        user_info={"user_agent": CHROME_131_WIN},
    )
    service = _service([expired_token])

    with pytest.raises(ServiceException) as exc_info:
        await service.kickout_online_device(expired_token.id, current_user_id=1)

    assert exc_info.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    service.oauth2_token_service.revoke_active_families.assert_awaited_once_with(
        1, UserTypeEnum.ADMIN.code, {expired_token.family_id}
    )
