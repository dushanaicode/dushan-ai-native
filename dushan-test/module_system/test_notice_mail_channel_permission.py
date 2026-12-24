"""通知公告邮件渠道仅限超级管理员回归测试。"""

from __future__ import annotations

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import NoticeSaveReqVO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.definitions.enums.permission.role_code_enum import RoleCodeEnum
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)

pytestmark = pytest.mark.unit


def _make_req_vo(*, channels: list[str], mail_account_id: str | None = None) -> NoticeSaveReqVO:
    return NoticeSaveReqVO(
        id="42",
        title="系统通知",
        content="<p>通知正文</p>",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=channels,
        mail_account_id=mail_account_id,
        publisher="管理员",
        status=StatusEnum.ENABLE.code,
    )


def _build_service(*, is_super_admin: bool, account_id: str = "2001"):
    mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=NoticeDO(id=42, builtin=BuiltinTypeEnum.CUSTOM.code)),
        select_by_code=AsyncMock(),
    )
    permission_service = SimpleNamespace(has_any_roles=AsyncMock(return_value=is_super_admin))
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(require=lambda: SimpleNamespace(account_id=account_id))
    service.notice_mapper = mapper
    service.permission_service = permission_service
    service.notification_dispatcher = SimpleNamespace(validate_channels=lambda ch: list(ch))
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    return service, mapper, permission_service


@pytest.mark.parametrize("operation", ["create_notice", "update_notice"])
@pytest.mark.parametrize(
    ("channels", "mail_account_id"),
    [
        ([NotificationChannelEnum.MAIL.code], "101"),
        ([NotificationChannelEnum.INTERNAL.code, NotificationChannelEnum.MAIL.code], "101"),
        ([NotificationChannelEnum.INTERNAL.code], "101"),
    ],
)
async def test_non_super_admin_rejected_when_using_mail_channel_or_mail_account(
    operation, channels, mail_account_id
):
    """非超管新增或修改通知时，只要包含邮件渠道或指定邮箱账号均被拒绝。"""
    service, mapper, permission_service = _build_service(is_super_admin=False, account_id="2001")
    req = _make_req_vo(channels=channels, mail_account_id=mail_account_id)

    with pytest.raises(ServiceException) as exc_info:
        await unwrap(getattr(service, operation))(service, req)

    assert exc_info.value.error_code == ErrorCodeConstants.NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY
    assert exc_info.value.error_code.code == 1_002_008_004
    permission_service.has_any_roles.assert_awaited_once_with(2001, RoleCodeEnum.SUPER_ADMIN.code)
    mapper.insert.assert_not_awaited()
    mapper.update_by_id.assert_not_awaited()


@pytest.mark.parametrize("operation", ["create_notice", "update_notice"])
async def test_super_admin_allowed_to_use_mail_channel(operation):
    """超管新增或修改通知时允许使用邮件渠道并指定邮箱账号。"""
    service, mapper, permission_service = _build_service(is_super_admin=True, account_id="1")
    req = _make_req_vo(
        channels=[NotificationChannelEnum.INTERNAL.code, NotificationChannelEnum.MAIL.code],
        mail_account_id="101",
    )

    await unwrap(getattr(service, operation))(service, req)

    permission_service.has_any_roles.assert_awaited_once_with(1, RoleCodeEnum.SUPER_ADMIN.code)
    writer = mapper.insert if operation == "create_notice" else mapper.update_by_id
    writer.assert_awaited_once()
    written = writer.await_args.args[0]
    assert written.channels == [
        NotificationChannelEnum.INTERNAL.code,
        NotificationChannelEnum.MAIL.code,
    ]
    assert written.mail_account_id == 101


@pytest.mark.parametrize("operation", ["create_notice", "update_notice"])
async def test_non_super_admin_without_mail_channel_succeeds(operation):
    """非超管新增或修改通知时不带邮件渠道且未指定邮箱账号照常通过。"""
    service, mapper, permission_service = _build_service(is_super_admin=False, account_id="2001")
    req = _make_req_vo(channels=[NotificationChannelEnum.INTERNAL.code], mail_account_id=None)

    await unwrap(getattr(service, operation))(service, req)

    permission_service.has_any_roles.assert_not_awaited()
    writer = mapper.insert if operation == "create_notice" else mapper.update_by_id
    writer.assert_awaited_once()


async def test_real_permission_service_only_grants_super_admin_to_owner():
    """接入真实 PermissionServiceImpl：非作者即使绑定 super_admin 角色仍被拒，作者允许使用邮件渠道。"""
    access_policy = SystemAccessPolicyServiceImpl()
    access_policy.settings = SimpleNamespace(owner_user_id="1")

    permission_service = PermissionServiceImpl()
    permission_service.access_policy = access_policy
    super_role = RoleDO(id=1, code=RoleCodeEnum.SUPER_ADMIN.code, status=StatusEnum.ENABLE.code)
    permission_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [super_role]))
        )
    )

    mapper = SimpleNamespace(insert=AsyncMock(), update_by_id=AsyncMock())
    req = _make_req_vo(channels=[NotificationChannelEnum.MAIL.code], mail_account_id="101")

    # 非作者账号（普通用户 2001）被拒绝
    non_owner_service = NoticeServiceImpl()
    non_owner_service.security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="2001"))
    non_owner_service.notice_mapper = mapper
    non_owner_service.permission_service = permission_service
    non_owner_service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch)
    )
    non_owner_service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)

    with pytest.raises(ServiceException) as exc_info:
        await unwrap(NoticeServiceImpl.create_notice)(non_owner_service, req)
    assert exc_info.value.error_code == ErrorCodeConstants.NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY
    mapper.insert.assert_not_awaited()

    # 作者超管账号（1）放行
    owner_service = NoticeServiceImpl()
    owner_service.security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1"))
    owner_service.notice_mapper = mapper
    owner_service.permission_service = permission_service
    owner_service.notification_dispatcher = SimpleNamespace(validate_channels=lambda ch: list(ch))
    owner_service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)

    await unwrap(NoticeServiceImpl.create_notice)(owner_service, req)
    mapper.insert.assert_awaited_once()


async def test_send_notice_direct_for_builtin_template_with_mail_is_unaffected():
    """系统内部按内置模板直发含邮件渠道的通知不受超管角色校验影响。"""
    template = NoticeDO(
        id=99,
        code="builtin-mail-notice",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.INTERNAL.code, NotificationChannelEnum.MAIL.code],
        mail_account_id=101,
        builtin=BuiltinTypeEnum.BUILTIN.code,
        status=StatusEnum.ENABLE.code,
    )
    service = NoticeServiceImpl()
    service.notice_mapper = SimpleNamespace(select_by_code=AsyncMock(return_value=template))
    service.admin_user_service = SimpleNamespace(
        get_user_list=AsyncMock(
            return_value=[
                AdminUserDO(
                    id=3001,
                    email="u@example.test",
                    nickname="用户",
                    status=StatusEnum.ENABLE.code,
                )
            ]
        )
    )
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=777))
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch),
        send_notification=AsyncMock(
            return_value=NotificationDispatchResult(
                total_count=1, delivered_user_ids={3001}, success_user_ids={3001}
            )
        ),
    )
    service.permission_service = SimpleNamespace(has_any_roles=AsyncMock(return_value=False))

    notice_id = await service.send_notice_direct(
        NoticeSendDTO(
            notice_code="builtin-mail-notice",
            title="内置邮件通知",
            content="<p>内容</p>",
            user_ids=[3001],
        )
    )

    assert notice_id == 99
    service.permission_service.has_any_roles.assert_not_awaited()
    service.notification_dispatcher.send_notification.assert_awaited_once()
