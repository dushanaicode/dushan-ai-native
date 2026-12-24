from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_web.public import RoutePolicy
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.controller.admin.notification.notice_controller import NoticeController
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import NoticeSaveReqVO
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import NoticeSendReqVO
from module_system.controller.admin.notification.vo.notice.notice_send_resp_vo import (
    NoticeSendRespVO,
)
from module_system.controller.admin.notification.vo.notice_log.notice_log_resp_vo import (
    NoticeLogRespVO,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.notification.notice_log_mapper import NoticeLogMapper
from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.notification.notice_push_status_enum import (
    NoticePushStatusEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.mail_notification_handler import (
    MailNotificationHandler,
)
from module_system.framework.notification.channel.sms_notification_handler import (
    SmsNotificationHandler,
)
from module_system.framework.notification.model.notification_channel_result import (
    NotificationChannelResult,
)
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.notification.bo.notice_log_result_bo import NoticeLogResultBO
from module_system.service.notification.notice_log_service_impl import NoticeLogServiceImpl
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.notification.notification_dispatch_service import (
    NotificationDispatchService,
)
from module_system.service.notification.notification_dispatch_service_impl import (
    NotificationDispatchServiceImpl,
)

pytestmark = pytest.mark.unit


def _base_notice_save_payload(**overrides):
    payload = {
        "title": "系统升级通知",
        "type": NoticeTypeEnum.SYSTEM.code,
        "userType": UserTypeEnum.ADMIN.code,
        "channels": [NotificationChannelEnum.INTERNAL.code],
        "content": "<p>正文</p>",
        "publisher": "管理员",
        "status": StatusEnum.ENABLE.code,
    }
    payload.update(overrides)
    return payload


def _make_notice(**overrides) -> NoticeDO:
    params = dict(
        id=100,
        title="系统通知",
        content="<p>正文</p>",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.INTERNAL.code],
        sms_template_code="sms-tpl",
        mail_account_id=10,
        publisher="管理员",
        status=StatusEnum.ENABLE.code,
    )
    params.update(overrides)
    return NoticeDO(**params)


class _StubHandler:
    def __init__(self, channel: NotificationChannelEnum, action: AsyncMock) -> None:
        self._channel = channel
        self._action = action

    @property
    def channel_type(self) -> NotificationChannelEnum:
        return self._channel

    async def send(self, notice, users, notice_message_id_by_user_id=None, dispatch_context=None):
        return await self._action(notice, users, notice_message_id_by_user_id, dispatch_context)


@pytest.mark.parametrize(
    ("overrides", "expected_fields"),
    [
        ({"channels": ["SMS"]}, {"smsTemplateCode", "sms_template_code"}),
        ({"channels": ["SMS"], "smsTemplateCode": "   "}, {"smsTemplateCode", "sms_template_code"}),
        ({"channels": ["MAIL"]}, {"mailAccountId", "mail_account_id"}),
        (
            {"channels": ["INTERNAL", "MAIL"], "mailAccountId": None},
            {"mailAccountId", "mail_account_id"},
        ),
        ({"channels": ["IM"]}, {"channels"}),
        ({"channels": ["INTERNAL", "INTERNAL"]}, {"channels"}),
    ],
)
def test_notice_save_vo_rejects_missing_channel_dependencies_and_unsupported_or_duplicate_channels(
    overrides, expected_fields
):
    """保存通知时拒绝未注册/重复渠道，并要求 SMS 必填模板编码、MAIL 必填邮箱账号。"""
    with pytest.raises(ValidationError) as exc_info:
        NoticeSaveReqVO.model_validate(_base_notice_save_payload(**overrides))
    assert exc_info.value.errors()[0]["loc"][0] in expected_fields


async def test_notice_create_and_update_validate_registered_channels():
    """创建和修改通知在落库前通过编排器校验已注册渠道。"""
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1"))
    service.permission_service = SimpleNamespace(has_any_roles=AsyncMock(return_value=True))
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    service.notice_mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=NoticeDO(id=42, builtin=BuiltinTypeEnum.CUSTOM.code)),
    )
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [
        _StubHandler(NotificationChannelEnum.INTERNAL, AsyncMock())
    ]
    service.notification_dispatcher = dispatcher

    assert hasattr(NotificationDispatchService, "validate_channels")
    assert dispatcher.validate_channels(["INTERNAL"]) == ["INTERNAL"]

    req = NoticeSaveReqVO.model_validate(
        _base_notice_save_payload(id="42", channels=["SMS"], smsTemplateCode="tpl-1")
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(NoticeServiceImpl.create_notice)(service, req)
    with pytest.raises(IllegalArgumentException):
        await unwrap(NoticeServiceImpl.update_notice)(service, req)
    service.notice_mapper.insert.assert_not_awaited()
    service.notice_mapper.update_by_id.assert_not_awaited()


async def test_external_only_dispatch_creates_no_inbox_message_and_multi_channel_records_internal_only():
    """仅外部渠道推送不写站内信；含站内信的多渠道仅记录站内已投递渠道，不把计划外发渠道冒充已送达。"""
    mail_handler = _StubHandler(
        NotificationChannelEnum.MAIL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code=NotificationChannelEnum.MAIL.code,
                success_user_ids={1},
                failed_user_ids={2},
                failure_reasons=["邮件 MQ 投递失败"],
            )
        ),
    )
    internal_handler = _StubHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code=NotificationChannelEnum.INTERNAL.code,
                success_user_ids={1, 2},
                final_delivered_user_ids={1, 2},
            )
        ),
    )
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [internal_handler, mail_handler]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=lambda req: req.user_id * 100),
    )
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=AsyncMock())

    users = [
        NotificationRecipient(id=1, email="a@example.test"),
        NotificationRecipient(id=2, email="b@example.test"),
    ]
    # 1. 仅 MAIL 渠道：绝不写入站内信表
    mail_only_result = await dispatcher.send_notification(
        _make_notice(channels=[NotificationChannelEnum.MAIL.code]), users
    )
    assert mail_only_result.success_user_ids == {1}
    assert mail_only_result.failed_user_ids == {2}
    dispatcher.notice_message_service.create_notice_message.assert_not_awaited()

    # 2. INTERNAL + MAIL：站内信只记录 ["INTERNAL"]，绝不把未确认的 MAIL 计划渠道冒充写入站内信
    multi_result = await dispatcher.send_notification(
        _make_notice(
            channels=[NotificationChannelEnum.INTERNAL.code, NotificationChannelEnum.MAIL.code]
        ),
        users,
    )
    assert multi_result.success_user_ids == {1, 2}
    assert multi_result.partial_failed_user_ids == {2}
    created_sent_channels = [
        call.args[0].sent_channels
        for call in dispatcher.notice_message_service.create_notice_message.await_args_list
    ]
    assert created_sent_channels == [["INTERNAL"], ["INTERNAL"]]


async def test_send_notice_and_direct_reject_disabled_notice_missing_targets_and_cap_expansion():
    """停用通知、缺失目标用户、缺失部门以及超量展开都在建日志前直接拒绝。"""
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(current=lambda: None)
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock())
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch),
        send_notification=AsyncMock(),
    )

    # 停用通知不得推送
    disabled_notice = _make_notice(status=StatusEnum.DISABLE.code)
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=disabled_notice),
        select_by_code=AsyncMock(return_value=disabled_notice),
    )
    service.dept_service = SimpleNamespace()
    service.admin_user_service = SimpleNamespace()
    with pytest.raises(ServiceException) as exc_send:
        await service.send_notice(NoticeSendReqVO(id="100", user_ids=["1"]))
    assert exc_send.value.error_code == ErrorCodeConstants.NOTICE_NOT_ENABLE
    with pytest.raises(ServiceException) as exc_direct:
        await service.send_notice_direct(
            NoticeSendDTO(title="标题", content="<p>正文</p>", user_ids=[1], notice_code="builtin")
        )
    assert exc_direct.value.error_code == ErrorCodeConstants.NOTICE_SEND_TEMPLATE_DISABLED

    # 显式部门不存在直接报错（不静默忽略）
    enabled_notice = _make_notice(status=StatusEnum.ENABLE.code)
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=enabled_notice),
        select_by_code=AsyncMock(return_value=enabled_notice),
    )
    service.dept_service = SimpleNamespace(
        get_dept=AsyncMock(return_value=None),
        get_child_dept_id_list_from_cache=AsyncMock(return_value=[]),
    )
    with pytest.raises(ServiceException) as exc_dept:
        await service.send_notice(NoticeSendReqVO(id="100", dept_ids=["999"]))
    assert exc_dept.value.error_code == ErrorCodeConstants.DEPT_NOT_FOUND

    # 显式用户列表包含不存在用户时直接报错
    service.admin_user_service = SimpleNamespace(
        get_user_list=AsyncMock(
            return_value=[AdminUserDO(id=1, status=StatusEnum.ENABLE.code, email="a@example.test")]
        )
    )
    with pytest.raises(ServiceException) as exc_missing:
        await service.send_notice(NoticeSendReqVO(id="100", user_ids=["1", "9999"]))
    assert exc_missing.value.error_code == ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS

    # 部门展开超过 5000 人直接报错
    service.dept_service = SimpleNamespace(
        get_dept=AsyncMock(return_value=SimpleNamespace(id=10, name="大部门")),
        get_child_dept_id_list_from_cache=AsyncMock(return_value=[]),
    )
    service.admin_user_service = SimpleNamespace(
        get_user_list_by_dept_ids=AsyncMock(
            return_value=[SimpleNamespace(id=i) for i in range(1, 5002)]
        )
    )
    with pytest.raises(IllegalArgumentException):
        await service.send_notice(NoticeSendReqVO(id="100", dept_ids=["10"]))

    service.notice_log_service.create_notice_log.assert_not_awaited()
    service.notification_dispatcher.send_notification.assert_not_awaited()


async def test_send_notice_skips_disabled_admins_and_returns_full_per_channel_summary(
    english_system_translator,
):
    """管理员推送跳过禁用账号，日志与响应完整持久化并透传分维度统计与逐渠道结果。"""
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(current=lambda: None)
    service.notice_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=_make_notice()))
    service.dept_service = SimpleNamespace()
    service.admin_user_service = SimpleNamespace(
        get_user_list=AsyncMock(
            return_value=[
                AdminUserDO(id=1, status=StatusEnum.ENABLE.code, email="a@example.test"),
                AdminUserDO(id=2, status=StatusEnum.DISABLE.code, email="b@example.test"),
            ]
        )
    )
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=888))
    dispatch_result = NotificationDispatchResult(
        total_count=2,
        delivered_user_ids={1},
        success_user_ids={1},
        final_delivered_user_ids={1},
        partial_failed_user_ids={1},
        partial_skipped_user_ids=set(),
        skipped_user_ids={2},
        failed_user_ids=set(),
        unknown_user_ids=set(),
        channel_results=[
            NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={1},
                final_delivered_user_ids={1},
            ),
            NotificationChannelResult(
                channel_code="MAIL",
                failed_user_ids={1},
                failure_reasons=["邮件 MQ 投递失败"],
            ),
        ],
    )
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch),
        send_notification=AsyncMock(return_value=dispatch_result),
    )

    service.translator = english_system_translator
    summary = await service.send_notice(NoticeSendReqVO(id="100", user_ids=["1", "2", "1"]))
    assert isinstance(summary, NoticeSendRespVO)
    assert summary.channel_results[1].failure_reasons == ["Could not queue the email."]
    assert summary.total_count == 2
    assert summary.success_count == 1
    assert summary.final_delivered_count == 1
    assert summary.partial_fail_count == 1
    assert summary.partial_skipped_count == 0
    assert summary.skipped_count == 1
    assert summary.unknown_count == 0
    assert len(summary.channel_results) == 2
    assert summary.channel_results[1].channel_code == "MAIL"
    assert summary.channel_results[1].retry_user_ids == ["1"]

    log_bo = service.notice_log_service.create_notice_log.await_args.args[0]
    assert log_bo.target_user_ids == [1, 2]
    dispatch_ctx = service.notification_dispatcher.send_notification.await_args.args[2]
    assert dispatch_ctx.skipped_user_ids == {2}
    assert dispatch_ctx.skip_reasons == [NoticeServiceImpl.DISABLED_ADMIN_SKIP_REASON]


async def test_notice_log_do_service_and_resp_vo_persist_and_expose_outcome_counters():
    """NoticeLogDO、NoticeLogServiceImpl 与 NoticeLogRespVO 完整记录并输出细粒度统计。"""
    for col_name in (
        "partial_fail_count",
        "skipped_count",
        "partial_skipped_count",
        "unknown_count",
        "final_delivered_count",
    ):
        assert col_name in NoticeLogDO.__table__.columns

    log = NoticeLogDO(
        id=900,
        notice_id=100,
        notice_title="系统通知",
        notice_type=NoticeTypeEnum.SYSTEM.code,
        push_target_type=1,
        push_channels=["INTERNAL", "MAIL"],
        total_count=5,
        success_count=0,
        fail_count=0,
        partial_fail_count=0,
        skipped_count=0,
        partial_skipped_count=0,
        unknown_count=0,
        final_delivered_count=0,
        push_status=NoticePushStatusEnum.PUSHING.code,
        create_time=datetime(2026, 12, 13, 12, 0, 0),
    )
    service = NoticeLogServiceImpl()
    service.notice_log_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=log),
        update_by_id=AsyncMock(),
    )
    await unwrap(NoticeLogServiceImpl.update_notice_log_result)(
        service,
        NoticeLogResultBO(
            notice_log_id=900,
            success_count=3,
            fail_count=2,
            delivered_count=3,
            partial_fail_count=1,
            skipped_count=1,
            partial_skipped_count=1,
            unknown_count=1,
            final_delivered_count=2,
        ),
    )
    assert log.partial_fail_count == 1
    assert log.skipped_count == 1
    assert log.partial_skipped_count == 1
    assert log.unknown_count == 1
    assert log.final_delivered_count == 2
    assert log.push_status == NoticePushStatusEnum.PARTIAL_FAIL.code

    vo = NoticeLogRespVO.model_validate(log)
    dumped = vo.to_response()
    assert dumped["partialFailCount"] == 1
    assert dumped["skippedCount"] == 1
    assert dumped["partialSkippedCount"] == 1
    assert dumped["unknownCount"] == 1
    assert dumped["finalDeliveredCount"] == 2


async def test_build_publisher_info_fails_when_authenticated_user_missing_and_dispatch_requires_skip_args():
    """已登录发布人查无用户记录时立即报错；内部 _dispatch_notification 要求显式传入跳过参数。"""
    security = SimpleNamespace(current=lambda: SimpleNamespace(account_id="9999"))
    admin_user_service = SimpleNamespace(get_user=AsyncMock(return_value=None))
    with pytest.raises(ServiceException) as exc_info:
        await NoticeServiceImpl.build_publisher_info(security, admin_user_service)
    assert exc_info.value.error_code == ErrorCodeConstants.USER_NOT_EXISTS

    service = NoticeServiceImpl()
    with pytest.raises(TypeError):
        await service._dispatch_notification(_make_notice(), [], 1, None)


async def test_unread_count_uses_scalar_one_and_push_targets_only_requires_send_permission():
    """未读数聚合查询使用 scalar_one 直接取整数；推送路由只要求 system:notification:send。"""
    mapper = NoticeMessageMapper()
    result = SimpleNamespace(
        scalar_one=lambda: 7,
        scalar_one_or_none=lambda: pytest.fail("COUNT 聚合查询不应走 scalar_one_or_none 兜底"),
    )
    mapper.read = AsyncMock(return_value=result)
    assert (
        await mapper.select_unread_count_by_user_id_and_user_type(1, UserTypeEnum.ADMIN.code) == 7
    )

    policy = getattr(NoticeController.push_notice_targets, RoutePolicy.ATTRIBUTE)
    assert policy.permissions == ("system:notification:send",)


async def test_send_notice_direct_distinguishes_invalid_user_type_from_missing_member_provider(
    monkeypatch,
):
    """动态通知区分非法用户类型（400）与会员提供者未装配（503）。"""
    application = SimpleNamespace(container=SimpleNamespace(get_optional=lambda _iface: None))
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)

    service = NoticeServiceImpl()
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock())
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch),
        send_notification=AsyncMock(),
    )

    invalid_tpl = _make_notice(user_type=99, status=StatusEnum.ENABLE.code)
    service.notice_mapper = SimpleNamespace(select_by_code=AsyncMock(return_value=invalid_tpl))
    with pytest.raises(ServiceException) as bad_type:
        await service.send_notice_direct(
            NoticeSendDTO(title="t", content="<p>c</p>", user_ids=[1], notice_code="bad")
        )
    assert bad_type.value.error_code == GlobalErrorCodeConstants.BAD_REQUEST

    member_tpl = _make_notice(user_type=UserTypeEnum.MEMBER.code, status=StatusEnum.ENABLE.code)
    service.notice_mapper = SimpleNamespace(select_by_code=AsyncMock(return_value=member_tpl))
    with pytest.raises(ServiceException) as missing_provider:
        await service.send_notice_direct(
            NoticeSendDTO(title="t", content="<p>c</p>", user_ids=[1], notice_code="member")
        )
    assert missing_provider.value.error_code == GlobalErrorCodeConstants.SERVICE_UNAVAILABLE


async def test_notice_log_partial_update_preserves_unspecified_counter_columns():
    """部分字段构造 NoticeLogDO 不注入未传计数，update_by_id 不会覆盖既有统计列。"""
    partial = NoticeLogDO(id=123, push_status=NoticePushStatusEnum.ALL_SUCCESS.code)
    explicit_keys = set(sa_inspect(partial).dict.keys()) - {"_sa_instance_state"}
    assert explicit_keys == {"id", "push_status"}

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(NoticeLogDO.__table__.create)

        now = datetime(2026, 12, 14, 0, 0, 0)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add(
                NoticeLogDO(
                    id=123,
                    notice_id=10,
                    notice_title="部分更新验证",
                    notice_type=NoticeTypeEnum.SYSTEM.code,
                    push_target_type=1,
                    push_channels=["INTERNAL", "MAIL"],
                    total_count=5,
                    success_count=3,
                    fail_count=2,
                    partial_fail_count=1,
                    skipped_count=1,
                    partial_skipped_count=1,
                    unknown_count=1,
                    final_delivered_count=2,
                    push_status=NoticePushStatusEnum.PUSHING.code,
                    creator="1",
                    updater="1",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
            await session.commit()

        mapper = NoticeLogMapper()

        @asynccontextmanager
        async def _session_scope(*, for_write: bool):
            async with AsyncSession(engine, expire_on_commit=False) as session:
                yield session
                if for_write:
                    await session.commit()

        mapper._get_session_scope = _session_scope
        await mapper.update_by_id(
            NoticeLogDO(id=123, push_status=NoticePushStatusEnum.PARTIAL_FAIL.code)
        )

        async with AsyncSession(engine) as session:
            reloaded = (
                await session.execute(select(NoticeLogDO).where(NoticeLogDO.id == 123))
            ).scalar_one()
            assert reloaded.push_status == NoticePushStatusEnum.PARTIAL_FAIL.code
            assert (
                reloaded.partial_fail_count,
                reloaded.skipped_count,
                reloaded.partial_skipped_count,
                reloaded.unknown_count,
                reloaded.final_delivered_count,
            ) == (1, 1, 1, 1, 2)
    finally:
        await engine.dispose()


async def test_channel_summary_separates_skip_reasons_from_failure_reasons_with_real_handlers(
    english_system_translator,
):
    """经真实邮件与短信渠道处理器分发后，单渠道摘要中 failure_reasons 不得混入 skip_reasons。"""
    internal_handler = _StubHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            side_effect=lambda notice, users, *_args: NotificationChannelResult(
                channel_code=NotificationChannelEnum.INTERNAL.code,
                success_user_ids={u.id for u in users},
                final_delivered_user_ids={u.id for u in users},
            )
        ),
    )

    # 场景 1：邮件渠道 1 成功 + 1 MQ 失败 + 1 无邮箱跳过；短信渠道 1 成功 + 1 MQ 失败 + 1 无手机号跳过
    mail_handler = MailNotificationHandler()
    mail_handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_multiple_mail=AsyncMock(
            side_effect=[1001, ServiceException(ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS)]
        ),
    )
    sms_handler = SmsNotificationHandler()
    sms_handler.sms_send_service = SimpleNamespace(
        prepare_sms_delivery=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_single_sms=AsyncMock(
            side_effect=[2001, ServiceException(ErrorCodeConstants.SMS_SEND_MOBILE_INVALID)]
        ),
    )

    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [internal_handler, mail_handler, sms_handler]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=lambda req: req.user_id * 10),
    )
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=AsyncMock())

    notice_service = NoticeServiceImpl()
    notice_service.notification_dispatcher = dispatcher

    mixed_users = [
        NotificationRecipient(id=1, email="ok@example.test", mobile="13800138001"),
        NotificationRecipient(id=2, email="fail@example.test", mobile="13800138002"),
        NotificationRecipient(id=3, email=None, mobile=None),
    ]
    mixed_summary = await notice_service._dispatch_notification(
        _make_notice(channels=["INTERNAL", "MAIL", "SMS"]),
        mixed_users,
        901,
        None,
        skipped_user_ids=set(),
        skip_reasons=[],
    )
    by_channel = {item.channel_code: item for item in mixed_summary.channel_results}
    assert by_channel["MAIL"].skip_reasons == ["用户邮箱为空"]
    assert by_channel["MAIL"].failure_reasons == ["邮件 MQ 投递失败"]
    assert by_channel["SMS"].skip_reasons == ["用户手机号为空"]
    assert by_channel["SMS"].failure_reasons == ["短信 MQ 投递失败"]

    # 场景 2：邮件渠道全跳过（fail_count == 0, skipped_count == 1）时 failure_reasons 必须为空
    all_skipped_summary = await notice_service._dispatch_notification(
        _make_notice(channels=["INTERNAL", "MAIL"]),
        [NotificationRecipient(id=10, email=None)],
        902,
        None,
        skipped_user_ids=set(),
        skip_reasons=[],
    )
    mail_only_skipped = {item.channel_code: item for item in all_skipped_summary.channel_results}[
        "MAIL"
    ]
    assert mail_only_skipped.fail_count == 0
    assert mail_only_skipped.skipped_count == 1
    assert mail_only_skipped.skip_reasons == ["无有效邮箱地址"]
    assert mail_only_skipped.failure_reasons == []

    # 预校验异常的动态参数和跳过原因仅在管理端响应中翻译。
    mail_handler.mail_send_service.prepare_mail_from_account.side_effect = ServiceException(
        ErrorCodeConstants.MAIL_SEND_TEMPLATE_PARAM_MISS, "orderNumber"
    )
    sms_handler.sms_send_service.prepare_sms_delivery.side_effect = ServiceException(
        ErrorCodeConstants.SMS_SEND_MOBILE_TEMPLATE_PARAM_MISS, "orderDate"
    )
    notice_service.translator = english_system_translator
    translated = await notice_service._dispatch_notification(
        _make_notice(channels=["INTERNAL", "MAIL", "SMS"]),
        mixed_users,
        903,
        None,
        skipped_user_ids=set(),
        skip_reasons=[],
        translate=notice_service._translate_channel_reason,
    )
    by_channel = {item.channel_code: item for item in translated.channel_results}
    assert by_channel["MAIL"].skip_reasons == ["The user has no email address."]
    assert by_channel["MAIL"].failure_reasons == ["Template parameter (orderNumber) is missing"]
    assert by_channel["SMS"].failure_reasons == ["Template parameter (orderDate) is missing"]
    assert "failureDetail" not in translated.model_dump_json(by_alias=True)


async def test_send_notice_and_direct_validate_registered_channels_before_creating_log():
    """发送入口在建 PUSHING 日志前校验渠道处理器已注册，未装配渠道不残留孤儿日志。"""
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [
        _StubHandler(NotificationChannelEnum.INTERNAL, AsyncMock())
    ]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(),
    )
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=AsyncMock())

    sms_notice = _make_notice(channels=["SMS"], sms_template_code="sms-tpl")
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(current=lambda: None)
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=sms_notice),
        select_by_code=AsyncMock(return_value=sms_notice),
    )
    service.dept_service = SimpleNamespace()
    service.admin_user_service = SimpleNamespace(
        get_user_list=AsyncMock(
            return_value=[AdminUserDO(id=1, status=StatusEnum.ENABLE.code, mobile="13800138000")]
        )
    )
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=999))
    service.notification_dispatcher = dispatcher

    with pytest.raises(IllegalArgumentException, match="未注册"):
        await service.send_notice(NoticeSendReqVO(id="100", user_ids=["1"]))
    with pytest.raises(IllegalArgumentException, match="未注册"):
        await service.send_notice_direct(
            NoticeSendDTO(title="标题", content="<p>正文</p>", user_ids=[1], notice_code="sms")
        )

    service.notice_log_service.create_notice_log.assert_not_awaited()
