from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_di.core.binding_contract import BindingContract
from framework.starter_di.decorators.di_component_metadata import DiComponentMetadata
from module_system.api.oauth2.dto.oauth2_online_device_dto import OAuth2OnlineDeviceDTO
from module_system.api.oauth2.oauth2_device_api import OAuth2DeviceApi
from module_system.api.oauth2.oauth2_device_api_impl import OAuth2DeviceApiImpl
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.user.user_profile_service_impl import UserProfileServiceImpl

pytestmark = pytest.mark.unit

CHROME_131_WIN = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DESKBASE_WIN = "DushanDeskBase/0.1.0 (Windows NT 10.0; Win64; x64)"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _token(
    token_id: int,
    family_id: str,
    created_at: datetime,
    *,
    user_id: int = 100,
    user_type: int = UserTypeEnum.MEMBER.code,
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


def _device_api(
    rows: list[OAuth2AccessTokenDO],
    *,
    by_id: dict[int, OAuth2AccessTokenDO] | None = None,
    active_refresh_families: set[str] | None = None,
) -> tuple[OAuth2DeviceApiImpl, UserProfileServiceImpl]:
    profile_service = UserProfileServiceImpl()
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

    profile_service.tokens = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=lambda tid: mapping.get(tid))
    )
    profile_service.oauth2_token_service = SimpleNamespace(
        get_active_access_tokens_by_user_id=AsyncMock(return_value=active_rows),
        revoke_active_families=AsyncMock(side_effect=_revoke_active_families),
    )
    api = OAuth2DeviceApiImpl()
    api.user_profile_service = profile_service
    return api, profile_service


def test_oauth2_device_api_conforms_to_protocol_and_registers_interface():
    """OAuth2DeviceApiImpl 实现 OAuth2DeviceApi 协议并按接口注册。"""
    api = OAuth2DeviceApiImpl()
    assert isinstance(api, OAuth2DeviceApi)
    BindingContract.validate_implementation(OAuth2DeviceApi, OAuth2DeviceApiImpl)
    metadata = vars(OAuth2DeviceApiImpl).get(DiComponentMetadata.ATTRIBUTE)
    assert metadata is not None
    assert metadata.interface is OAuth2DeviceApi


def test_oauth2_online_device_dto_forbids_unknown_fields():
    """OAuth2OnlineDeviceDTO 保留 int 型 token_id 且拒绝未知字段。"""
    dto = OAuth2OnlineDeviceDTO(
        token_id=1001,
        device_name="DushanDeskBase · Windows 10",
        ip_address="127.0.0.1",
        login_location="内网IP",
        browser="DushanDeskBase 0.1.0",
        os="Windows 10",
        login_time=datetime(2026, 1, 1, 10, 0),
        online=True,
        is_current=True,
    )
    assert dto.token_id == 1001
    with pytest.raises(ValidationError):
        OAuth2OnlineDeviceDTO(
            token_id=1001,
            login_time=datetime(2026, 1, 1, 10, 0),
            online=True,
            is_current=True,
            extra_field="forbidden",
        )


async def test_member_online_devices_list_merges_by_device_key_and_passes_member_type():
    """按 (user_id, MEMBER) 查询并按 device_key 合并返回 OAuth2OnlineDeviceDTO 列表。"""
    deskbase_1 = _token(
        101,
        "fam-m1",
        datetime(2026, 1, 1, 9, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": DESKBASE_WIN, "ipaddr": "10.0.0.1", "login_location": "北京"},
    )
    deskbase_2 = _token(
        102,
        "fam-m2",
        datetime(2026, 1, 1, 10, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        expired=True,
        user_info={"user_agent": DESKBASE_WIN, "ipaddr": "10.0.0.2", "login_location": "上海"},
    )
    chrome = _token(
        103,
        "fam-m3",
        datetime(2026, 1, 1, 11, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": CHROME_131_WIN, "ipaddr": "10.0.0.3", "login_location": "深圳"},
    )
    api, profile_service = _device_api(
        [deskbase_1, deskbase_2, chrome], active_refresh_families={"fam-m2"}
    )
    session = SimpleNamespace(account_id="100", token_digest=deskbase_1.token_digest)

    devices = await api.get_user_online_devices(session, UserTypeEnum.MEMBER)

    profile_service.oauth2_token_service.get_active_access_tokens_by_user_id.assert_awaited_once_with(
        100, UserTypeEnum.MEMBER.code
    )
    assert len(devices) == 2
    assert isinstance(devices[0], OAuth2OnlineDeviceDTO)
    assert devices[0].token_id == deskbase_1.id
    assert devices[0].device_name == "DushanDeskBase · Windows 10"
    assert devices[0].ip_address == "10.0.0.2"
    assert devices[0].login_location == "上海"
    assert devices[0].online is True
    assert devices[0].is_current is True
    assert devices[1].token_id == chrome.id
    assert devices[1].is_current is False


async def test_member_kickout_own_device_revokes_matching_member_sessions_only():
    """会员下线本人指定设备时仅撤销该设备下的在线会员会话。"""
    deskbase_1 = _token(
        201,
        "fam-m1",
        datetime(2026, 1, 1, 9, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": DESKBASE_WIN},
    )
    deskbase_2 = _token(
        202,
        "fam-m2",
        datetime(2026, 1, 1, 10, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": DESKBASE_WIN},
    )
    deskbase_revoked = _token(
        203,
        "fam-m3",
        datetime(2026, 1, 1, 8, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        revoked=True,
        user_info={"user_agent": DESKBASE_WIN},
    )
    other_device = _token(
        204,
        "fam-m4",
        datetime(2026, 1, 1, 11, 0),
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": CHROME_131_WIN},
    )
    api, profile_service = _device_api([deskbase_1, deskbase_2, deskbase_revoked, other_device])

    await api.kickout_online_device(
        deskbase_2.id, current_user_id=100, user_type=UserTypeEnum.MEMBER
    )

    profile_service.oauth2_token_service.get_active_access_tokens_by_user_id.assert_awaited_once_with(
        100, UserTypeEnum.MEMBER.code
    )
    profile_service.oauth2_token_service.revoke_active_families.assert_awaited_once_with(
        100, UserTypeEnum.MEMBER.code, {deskbase_1.family_id, deskbase_2.family_id}
    )


@pytest.mark.parametrize(
    ("token_user_type", "caller_user_type"),
    [
        (UserTypeEnum.ADMIN.code, UserTypeEnum.MEMBER),
        (UserTypeEnum.MEMBER.code, UserTypeEnum.ADMIN),
    ],
)
async def test_kickout_rejects_same_user_id_with_different_user_type(
    token_user_type: int, caller_user_type: UserTypeEnum
):
    """同一 user_id 跨 user_type 双向互踢均被拒绝并抛 USER_KICKOUT_DEVICE_NOT_OWNER。"""
    target = _token(
        301,
        "fam-cross-type",
        datetime(2026, 1, 1, 9, 0),
        user_id=100,
        user_type=token_user_type,
        user_info={"user_agent": DESKBASE_WIN},
    )
    api, profile_service = _device_api([target])

    with pytest.raises(ServiceException) as exc_info:
        await api.kickout_online_device(target.id, current_user_id=100, user_type=caller_user_type)

    assert exc_info.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    profile_service.oauth2_token_service.revoke_active_families.assert_not_awaited()


async def test_kickout_rejects_other_user_or_missing_token():
    """他人设备或不存在的 token_id 均抛 USER_KICKOUT_DEVICE_NOT_OWNER。"""
    other_member = _token(
        401,
        "fam-other-member",
        datetime(2026, 1, 1, 9, 0),
        user_id=200,
        user_type=UserTypeEnum.MEMBER.code,
        user_info={"user_agent": DESKBASE_WIN},
    )
    api, profile_service = _device_api([other_member])

    with pytest.raises(ServiceException) as exc_other:
        await api.kickout_online_device(
            other_member.id, current_user_id=100, user_type=UserTypeEnum.MEMBER
        )
    assert exc_other.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER

    with pytest.raises(ServiceException) as exc_missing:
        await api.kickout_online_device(999, current_user_id=100, user_type=UserTypeEnum.MEMBER)
    assert exc_missing.value.error_code == ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER
    profile_service.oauth2_token_service.revoke_active_families.assert_not_awaited()
