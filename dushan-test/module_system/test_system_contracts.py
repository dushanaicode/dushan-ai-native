from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_di.context.application_context import ApplicationContext
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import (
    NoticeSendReqVO,
)
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider


def _make_notice(notice_id: int, *, user_type: int) -> NoticeDO:
    return NoticeDO(
        id=notice_id,
        title="Recipient contract notice",
        content="Notice content",
        type=2,
        user_type=user_type,
        channels=["INTERNAL"],
        status=StatusEnum.ENABLE.code,
        publisher="Fixture",
    )


def _build_notice_service(
    notice: NoticeDO,
    *,
    member_provider: object | None,
    dispatch_result: NotificationDispatchResult | None = None,
    monkeypatch,
) -> tuple[NoticeServiceImpl, list[str]]:
    application = SimpleNamespace(
        container=SimpleNamespace(
            get_optional=lambda iface: member_provider if iface is MemberRecipientProvider else None
        )
    )
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)

    entered_capabilities: list[str] = []

    @asynccontextmanager
    async def workload_scope(capability: str):
        entered_capabilities.append(capability)
        yield

    service = NoticeServiceImpl()
    service.notice_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=notice))
    service.dept_service = SimpleNamespace(
        get_child_dept_id_list_from_cache=AsyncMock(return_value=[]),
        get_dept=AsyncMock(return_value=None),
    )
    service.admin_user_service = SimpleNamespace(
        get_user_info_list_by_ids=AsyncMock(return_value=[]),
        get_user_list_by_dept_ids=AsyncMock(return_value=[]),
        get_user=AsyncMock(return_value=None),
    )
    service.security = SimpleNamespace(current=lambda: None)
    service.workloads = SimpleNamespace(scope=workload_scope)
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=9001))
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda channels: list(channels),
        send_notification=AsyncMock(return_value=dispatch_result),
    )
    return service, entered_capabilities


@pytest.mark.unit
@pytest.mark.asyncio
async def test_notice_send_distinguishes_missing_member_provider_from_invalid_user_type(
    monkeypatch,
):
    """合法会员类型缺提供者返回 503，非法用户类型与会员按部门推送返回 400，且均不写日志与消息。"""
    member_notice = _make_notice(101, user_type=UserTypeEnum.MEMBER.code)
    service_missing, _ = _build_notice_service(
        member_notice, member_provider=None, monkeypatch=monkeypatch
    )
    with pytest.raises(ServiceException) as missing_provider:
        await service_missing.send_notice(NoticeSendReqVO(id="101", userIds=["2001"]))
    assert missing_provider.value.error_code is GlobalErrorCodeConstants.SERVICE_UNAVAILABLE
    service_missing.notice_log_service.create_notice_log.assert_not_awaited()
    service_missing.notification_dispatcher.send_notification.assert_not_awaited()

    with pytest.raises(ServiceException) as member_dept:
        await service_missing.send_notice(NoticeSendReqVO(id="101", deptIds=["3001"]))
    assert member_dept.value.error_code is GlobalErrorCodeConstants.BAD_REQUEST
    service_missing.notice_log_service.create_notice_log.assert_not_awaited()
    service_missing.notification_dispatcher.send_notification.assert_not_awaited()

    invalid_notice = _make_notice(102, user_type=99)
    service_invalid, _ = _build_notice_service(
        invalid_notice, member_provider=None, monkeypatch=monkeypatch
    )
    with pytest.raises(ServiceException) as invalid_type:
        await service_invalid.send_notice(NoticeSendReqVO(id="102", userIds=["2001"]))
    assert invalid_type.value.error_code is GlobalErrorCodeConstants.BAD_REQUEST
    service_invalid.notice_log_service.create_notice_log.assert_not_awaited()
    service_invalid.notification_dispatcher.send_notification.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_notice_send_with_member_provider_checks_invalid_zero_accepted_and_valid_recipients(
    monkeypatch,
):
    """装配会员提供者后，分别验证目标不存在、零受理跳过与正常受理回执及工作负载日志。"""
    member_notice = _make_notice(201, user_type=UserTypeEnum.MEMBER.code)

    empty_provider = SimpleNamespace(get_recipients_by_ids=AsyncMock(return_value=[]))
    service_empty, _ = _build_notice_service(
        member_notice, member_provider=empty_provider, monkeypatch=monkeypatch
    )
    with pytest.raises(ServiceException) as not_found:
        await service_empty.send_notice(NoticeSendReqVO(id="201", userIds=["999999"]))
    assert not_found.value.error_code is ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS
    service_empty.notice_log_service.create_notice_log.assert_not_awaited()
    service_empty.notification_dispatcher.send_notification.assert_not_awaited()

    disabled_provider = SimpleNamespace(
        get_recipients_by_ids=AsyncMock(
            return_value=[
                MemberRecipientDTO(
                    id=5001,
                    username="disabled_member",
                    nickname="停用会员",
                    mobile="13800005001",
                    email="disabled@example.test",
                    status=StatusEnum.DISABLE.code,
                )
            ]
        )
    )
    zero_delivered = NotificationDispatchResult(
        total_count=1,
        delivered_user_ids=set(),
        success_user_ids=set(),
        skipped_user_ids={5001},
        skip_reasons=[NoticeServiceImpl.DISABLED_MEMBER_SKIP_REASON],
    )
    service_zero, zero_caps = _build_notice_service(
        member_notice,
        member_provider=disabled_provider,
        dispatch_result=zero_delivered,
        monkeypatch=monkeypatch,
    )
    with pytest.raises(ServiceException) as zero_accepted:
        await service_zero.send_notice(NoticeSendReqVO(id="201", userIds=["5001"]))
    assert zero_accepted.value.error_code is GlobalErrorCodeConstants.SERVICE_UNAVAILABLE
    assert zero_caps == [NoticeServiceImpl.MEMBER_NOTICE_PUSH_CAPABILITY]
    service_zero.notice_log_service.create_notice_log.assert_awaited_once()
    dispatch_args = service_zero.notification_dispatcher.send_notification.await_args.args
    assert dispatch_args[1] == []
    assert dispatch_args[2].skipped_user_ids == {5001}

    active_provider = SimpleNamespace(
        get_recipients_by_ids=AsyncMock(
            return_value=[
                MemberRecipientDTO(
                    id=5002,
                    username="active_member",
                    nickname="启用会员",
                    mobile="13800005002",
                    email="active@example.test",
                    status=StatusEnum.ENABLE.code,
                )
            ]
        )
    )
    delivered = NotificationDispatchResult(
        total_count=1,
        delivered_user_ids={5002},
        success_user_ids={5002},
        final_delivered_user_ids={5002},
    )
    service_ok, ok_caps = _build_notice_service(
        member_notice,
        member_provider=active_provider,
        dispatch_result=delivered,
        monkeypatch=monkeypatch,
    )
    summary = await service_ok.send_notice(NoticeSendReqVO(id="201", userIds=["5002"]))
    assert ok_caps == [NoticeServiceImpl.MEMBER_NOTICE_PUSH_CAPABILITY]
    assert summary.notice_log_id == "9001"
    assert summary.total_count == 1
    assert summary.success_count == 1
    assert summary.skipped_count == 0
    assert summary.fail_count == 0
    active_recipients = service_ok.notification_dispatcher.send_notification.await_args.args[1]
    assert [recipient.id for recipient in active_recipients] == [5002]


def _build_notice_user_payload(suffix: str) -> dict[str, str]:
    return {
        "username": "noticec" + suffix,
        "nickname": "NoticeReceiver",
        "password": "Test123!",
    }


async def _create_system_resource(client, path: str, body: dict) -> str:
    result = (await client.post(f"/admin-api/system/{path}/create", json=body)).json()
    assert result["code"] == 0, result
    return result["data"]


@pytest.mark.unit
def test_notice_contract_user_payload_matches_user_create_req_vo():
    """真库通知用例构造的测试用户载荷必须满足 UserCreateReqVO 账号校验契约。"""
    validated = UserCreateReqVO.model_validate(_build_notice_user_payload("1234abcd"))
    assert validated.username == "noticec1234abcd"


@pytest.mark.asyncio(loop_scope="module")
async def test_system_only_notice_push_distinguishes_missing_provider_invalid_type_and_valid_admin(
    admin_client, system_database
):
    """仅装配 framework/system 时，会员通知无提供者返 503，非法类型返 400，合法管理员目标正常落库。"""
    suffix = uuid4().hex[:8]
    user = await _create_system_resource(
        admin_client,
        "user",
        _build_notice_user_payload(suffix),
    )

    member_notice = await _create_system_resource(
        admin_client,
        "notification",
        {
            "title": "Member missing provider " + suffix,
            "content": "Test",
            "type": 2,
            "userType": UserTypeEnum.MEMBER.code,
            "channels": ["INTERNAL"],
            "status": StatusEnum.ENABLE.code,
            "publisher": "Fixture",
        },
    )
    missing_provider_resp = (
        await admin_client.post(
            "/admin-api/system/notification/push-targets",
            json={"id": member_notice, "userIds": [user]},
        )
    ).json()
    assert missing_provider_resp["code"] == GlobalErrorCodeConstants.SERVICE_UNAVAILABLE.code, (
        missing_provider_resp
    )

    member_dept_resp = (
        await admin_client.post(
            "/admin-api/system/notification/push-targets",
            json={"id": member_notice, "deptIds": ["10100000020001"]},
        )
    ).json()
    assert member_dept_resp["code"] == GlobalErrorCodeConstants.BAD_REQUEST.code, member_dept_resp

    invalid_create = (
        await admin_client.post(
            "/admin-api/system/notification/create",
            json={
                "title": "Invalid user type " + suffix,
                "content": "Test",
                "type": 2,
                "userType": 99,
                "channels": ["INTERNAL"],
                "status": StatusEnum.ENABLE.code,
                "publisher": "Fixture",
            },
        )
    ).json()
    assert invalid_create["code"] == 422, invalid_create

    invalid_type_notice = await _create_system_resource(
        admin_client,
        "notification",
        {
            "title": "Corrupted user type " + suffix,
            "content": "Test",
            "type": 2,
            "userType": UserTypeEnum.ADMIN.code,
            "channels": ["INTERNAL"],
            "status": StatusEnum.ENABLE.code,
            "publisher": "Fixture",
        },
    )
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "UPDATE system_notification_notice SET user_type=99 WHERE id=%s",
            (invalid_type_notice,),
        )
        assert cursor.rowcount == 1
    invalid_type_resp = (
        await admin_client.post(
            "/admin-api/system/notification/push-targets",
            json={"id": invalid_type_notice, "userIds": [user]},
        )
    ).json()
    assert invalid_type_resp["code"] == GlobalErrorCodeConstants.BAD_REQUEST.code, invalid_type_resp

    admin_notice = await _create_system_resource(
        admin_client,
        "notification",
        {
            "title": "Valid admin notice " + suffix,
            "content": "Test",
            "type": 2,
            "userType": UserTypeEnum.ADMIN.code,
            "channels": ["INTERNAL"],
            "status": StatusEnum.ENABLE.code,
            "publisher": "Fixture",
        },
    )
    unknown_target_resp = (
        await admin_client.post(
            "/admin-api/system/notification/push-targets",
            json={"id": admin_notice, "userIds": ["9223372036854775807"]},
        )
    ).json()
    assert unknown_target_resp["code"] == ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS.code, (
        unknown_target_resp
    )

    with system_database[2].cursor() as cursor:
        for rejected_id in (member_notice, invalid_type_notice, admin_notice):
            cursor.execute(
                "SELECT COUNT(*) FROM system_notification_notice_log WHERE notice_id=%s",
                (rejected_id,),
            )
            assert cursor.fetchone()[0] == 0
            cursor.execute(
                "SELECT COUNT(*) FROM system_notification_message WHERE notice_id=%s",
                (rejected_id,),
            )
            assert cursor.fetchone()[0] == 0

    accepted_resp = (
        await admin_client.post(
            "/admin-api/system/notification/push-targets",
            json={"id": admin_notice, "userIds": [user]},
        )
    ).json()
    assert accepted_resp["code"] == 0, accepted_resp
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT total_count, success_count, fail_count "
            "FROM system_notification_notice_log WHERE notice_id=%s",
            (admin_notice,),
        )
        assert cursor.fetchall() == ((1, 1, 0),)
        cursor.execute(
            "SELECT COUNT(*) FROM system_notification_message WHERE notice_id=%s AND user_id=%s",
            (admin_notice, user),
        )
        assert cursor.fetchone()[0] == 1
