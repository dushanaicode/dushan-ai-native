from __future__ import annotations

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    NotFoundException,
    ServiceException,
)
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import AfterCommitException, DatabaseException
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.public import SecurityRealm, SecurityService
from framework.starter_web.public import RoutePolicy
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import NoticeSendReqVO
from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.notification.notice_push_status_enum import (
    NoticePushStatusEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.enqueue_error_classifier import (
    is_uncertain_enqueue_error,
)
from module_system.framework.notification.channel.internal_notification_handler import (
    InternalNotificationHandler,
)
from module_system.framework.notification.channel.mail_notification_handler import (
    MailNotificationHandler,
)
from module_system.framework.notification.channel.sms_notification_handler import (
    SmsNotificationHandler,
)
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.model.notification_channel_result import (
    NotificationChannelResult,
)
from module_system.framework.notification.model.notification_dispatch_context import (
    NotificationDispatchContext,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.notification.bo.notice_log_result_bo import NoticeLogResultBO
from module_system.service.notification.notice_log_service_impl import NoticeLogServiceImpl
from module_system.service.notification.notice_message_service_impl import NoticeMessageServiceImpl
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.notification.notification_delivery_service import (
    NotificationDeliveryService,
)
from module_system.service.notification.notification_dispatch_service_impl import (
    NotificationDispatchServiceImpl,
)


class _StubChannelHandler:
    def __init__(self, channel: NotificationChannelEnum, action) -> None:
        self._channel = channel
        self._action = action

    @property
    def channel_type(self) -> NotificationChannelEnum:
        return self._channel

    async def send(self, notice, users, notice_message_id_by_user_id=None, dispatch_context=None):
        return await self._action(notice, users, notice_message_id_by_user_id, dispatch_context)


def _notice(*, channels: list[str], content: str = "<p>正文</p>") -> NoticeDO:
    return NoticeDO(
        id=100,
        title="系统通知",
        content=content,
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=channels,
        mail_account_id=10,
        sms_template_code="sms-tpl",
        status=StatusEnum.ENABLE.code,
    )


def _dispatcher_with_handlers(handlers: list) -> tuple[NotificationDispatchServiceImpl, AsyncMock]:
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = handlers
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=lambda req: req.user_id * 10),
        find_committed_notice_message_id=AsyncMock(return_value=None),
    )
    log_writer = AsyncMock()
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=log_writer)
    return dispatcher, log_writer


@pytest.mark.unit
async def test_internal_accepted_and_mail_skipped_counts_accepted_once_and_aligns_log(monkeypatch):
    """站内信已受理而邮件因无地址跳过时，按人计受理 1、整人跳过 0、部分跳过 1，日志与摘要一致。"""
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: database)

    internal_handler = InternalNotificationHandler()
    internal_handler.settings = SimpleNamespace(enabled=False)
    internal_handler.database = SimpleNamespace(after_commit=lambda *args, **kwargs: None)
    internal_handler.websocket = SimpleNamespace(send=AsyncMock())

    mail_handler = MailNotificationHandler()
    mail_handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(),
        send_prepared_multiple_mail=AsyncMock(),
    )

    log_row = NoticeLogDO(
        id=501,
        notice_id=100,
        notice_title="系统通知",
        notice_type=NoticeTypeEnum.SYSTEM.code,
        push_target_type=1,
        push_channels=["INTERNAL", "MAIL"],
        total_count=1,
        success_count=0,
        fail_count=0,
        push_status=NoticePushStatusEnum.PUSHING.code,
    )
    log_service = NoticeLogServiceImpl()
    log_service.notice_log_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=log_row),
        update_by_id=AsyncMock(return_value=log_row),
    )

    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [internal_handler, mail_handler]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(return_value=1010),
    )
    dispatcher.notice_log_service = log_service

    notice_service = NoticeServiceImpl()
    notice_service.notification_dispatcher = dispatcher

    summary = await notice_service._dispatch_notification(
        _notice(channels=["INTERNAL", "MAIL"]),
        [NotificationRecipient(id=101, email=None, nickname="无邮箱管理员")],
        501,
        None,
        skipped_user_ids=set(),
        skip_reasons=[],
    )
    assert summary.total_count == 1
    assert summary.success_count == 1
    assert summary.skipped_count == 0
    assert summary.fail_count == 0
    assert log_row.success_count == 1
    assert log_row.fail_count == 0
    assert log_row.push_status == NoticePushStatusEnum.ALL_SUCCESS.code

    dispatch_res = await dispatcher.send_notification(
        _notice(channels=["INTERNAL", "MAIL"]),
        [NotificationRecipient(id=101, email=None, nickname="无邮箱管理员")],
        NotificationDispatchContext(notice_log_id=501),
    )
    assert dispatch_res.success_user_ids == {101}
    assert dispatch_res.final_delivered_user_ids == {101}
    assert dispatch_res.partial_skipped_user_ids == {101}
    assert dispatch_res.skipped_user_ids == set()
    assert dispatch_res.partial_failed_user_ids == set()
    assert dispatch_res.retry_targets_by_channel == {}


@pytest.mark.unit
async def test_dual_channel_partial_failure_counts_accepted_once_and_limits_retry_targets():
    """双渠道中站内信受理、邮件确定失败时，按人计受理 1、部分失败 1，重试目标仅含未受理渠道。"""
    internal = _StubChannelHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={1, 2},
                final_delivered_user_ids={1, 2},
            )
        ),
    )
    mail = _StubChannelHandler(
        NotificationChannelEnum.MAIL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="MAIL",
                success_user_ids={1},
                failed_user_ids={2},
                failure_reasons=["邮件 MQ 投递失败"],
            )
        ),
    )
    dispatcher, log_writer = _dispatcher_with_handlers([internal, mail])

    result = await dispatcher.send_notification(
        _notice(channels=["INTERNAL", "MAIL"]),
        [
            NotificationRecipient(id=1, email="u1@example.test"),
            NotificationRecipient(id=2, email="u2@example.test"),
        ],
        NotificationDispatchContext(notice_log_id=601),
    )

    assert result.total_count == 2
    assert result.success_user_ids == {1, 2}
    assert result.success_count == 2
    assert result.final_delivered_user_ids == {1, 2}
    assert result.partial_failed_user_ids == {2}
    assert result.partial_fail_count == 1
    assert result.failed_user_ids == set()
    assert result.fail_count == 1
    assert result.unknown_user_ids == set()
    assert result.retry_targets_by_channel == {"MAIL": {2}}

    written_log = log_writer.await_args.args[0]
    assert written_log.success_count == 2
    assert written_log.fail_count == 1
    assert written_log.partial_fail_count == 1
    assert written_log.final_delivered_count == 2


@pytest.mark.unit
async def test_async_only_channels_distinguish_acceptance_from_final_delivery():
    """纯异步渠道（邮件/短信）入队仅计受理，不提前计为最终送达。"""
    mail = _StubChannelHandler(
        NotificationChannelEnum.MAIL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="MAIL",
                success_user_ids={1},
            )
        ),
    )
    dispatcher, _ = _dispatcher_with_handlers([mail])
    result = await dispatcher.send_notification(
        _notice(channels=["MAIL"]),
        [NotificationRecipient(id=1, email="u1@example.test")],
        NotificationDispatchContext(notice_log_id=602),
    )
    assert result.success_count == 1
    assert result.delivered_user_ids == {1}
    assert result.final_delivered_user_ids == set()
    assert result.final_delivered_count == 0


def _refusal_with_unknown_result():
    error = DeliveryDefiniteFailure("前置拒绝")
    error.__cause__ = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    return error


@pytest.mark.unit
@pytest.mark.parametrize(
    "channel_error",
    [
        ServiceException(GlobalErrorCodeConstants.SERVICE_UNAVAILABLE, msg="渠道异常"),
        RuntimeError("mid-batch crash after partial accept"),
        _refusal_with_unknown_result(),
    ],
)
async def test_channel_exception_preserves_prior_acceptance_and_marks_crashed_channel_unknown(
    channel_error,
):
    """渠道处理器抛出异常时，不抹除前置渠道受理结果，崩溃渠道记为未知且不纳入盲目重试目标。"""
    internal = _StubChannelHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={1, 2},
                final_delivered_user_ids={1, 2},
            )
        ),
    )
    broken_mail = _StubChannelHandler(
        NotificationChannelEnum.MAIL,
        AsyncMock(side_effect=channel_error),
    )
    dispatcher, _ = _dispatcher_with_handlers([internal, broken_mail])

    async with asyncio.timeout(5):
        result = await dispatcher.send_notification(
            _notice(channels=["INTERNAL", "MAIL"]),
            [
                NotificationRecipient(id=1, email="u1@example.test"),
                NotificationRecipient(id=2, email="u2@example.test"),
            ],
            NotificationDispatchContext(notice_log_id=603),
        )

    assert result.delivered_user_ids == {1, 2}
    assert result.success_user_ids == {1, 2}
    assert result.unknown_user_ids == {1, 2}
    assert result.partial_failed_user_ids == {1, 2}
    assert result.retry_targets_by_channel == {}


@pytest.mark.unit
async def test_definite_channel_refusal_keeps_retry_target_separate_from_unknown():
    """渠道显式抛出 DeliveryDefiniteFailure 时归入确定失败并可重试。"""
    internal = _StubChannelHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={1},
                final_delivered_user_ids={1},
            )
        ),
    )
    refused_mail = _StubChannelHandler(
        NotificationChannelEnum.MAIL,
        AsyncMock(side_effect=DeliveryDefiniteFailure("前置校验明确拒绝")),
    )
    dispatcher, _ = _dispatcher_with_handlers([internal, refused_mail])
    result = await dispatcher.send_notification(
        _notice(channels=["INTERNAL", "MAIL"]),
        [NotificationRecipient(id=1, email="u1@example.test")],
        NotificationDispatchContext(notice_log_id=604),
    )
    assert result.delivered_user_ids == {1}
    assert result.unknown_user_ids == set()
    assert result.partial_failed_user_ids == {1}
    assert result.retry_targets_by_channel == {"MAIL": {1}}


@pytest.mark.unit
async def test_mail_and_sms_handlers_separate_unknown_enqueue_from_definite_failure():
    """邮件与短信逐人入队时，未知结果（超时/MessageResultUnknown）单列 unknown_user_ids 不盲目重试。"""
    mail_handler = MailNotificationHandler()
    mail_handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_multiple_mail=AsyncMock(
            side_effect=[
                10,
                MessageResultUnknown("MQ 发布结果未知"),
                ServiceException(ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS),
            ]
        ),
    )
    mail_res = await mail_handler.send(
        _notice(channels=["MAIL"]),
        [
            NotificationRecipient(id=1, email="u1@example.test"),
            NotificationRecipient(id=2, email="u2@example.test"),
            NotificationRecipient(id=3, email="u3@example.test"),
        ],
    )
    assert mail_res.success_user_ids == {1}
    assert mail_res.unknown_user_ids == {2}
    assert mail_res.failed_user_ids == {3}

    sms_handler = SmsNotificationHandler()
    sms_handler.sms_send_service = SimpleNamespace(
        prepare_sms_delivery=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_single_sms=AsyncMock(
            side_effect=[
                20,
                TimeoutError("MQ publish ack timed out"),
                ServiceException(ErrorCodeConstants.SMS_SEND_MOBILE_INVALID),
            ]
        ),
    )
    sms_res = await sms_handler.send(
        _notice(channels=["SMS"]),
        [
            NotificationRecipient(id=1, mobile="13800000001"),
            NotificationRecipient(id=2, mobile="13800000002"),
            NotificationRecipient(id=3, mobile="13800000003"),
        ],
    )
    assert sms_res.success_user_ids == {1}
    assert sms_res.unknown_user_ids == {2}
    assert sms_res.failed_user_ids == {3}


@pytest.mark.unit
@pytest.mark.parametrize(
    "orch_error",
    [
        ServiceException(GlobalErrorCodeConstants.SERVICE_UNAVAILABLE, msg="编排业务异常"),
        RuntimeError("unexpected orchestration crash"),
        _refusal_with_unknown_result(),
    ],
)
async def test_orchestration_error_after_partial_acceptance_never_wipes_accepted_users(orch_error):
    """编排过程中发生业务异常或未预期异常时，保留已完成渠道的受理结果并把未完成部分记未知。"""
    internal = _StubChannelHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={1, 2},
                final_delivered_user_ids={1, 2},
            )
        ),
    )
    mail = _StubChannelHandler(NotificationChannelEnum.MAIL, AsyncMock())
    dispatcher, _ = _dispatcher_with_handlers([internal, mail])

    original_send_channel = dispatcher._send_channel

    async def fail_on_second_channel(handler, *args, **kwargs):
        if handler.channel_type is NotificationChannelEnum.MAIL:
            raise orch_error
        return await original_send_channel(handler, *args, **kwargs)

    dispatcher._send_channel = fail_on_second_channel

    async with asyncio.timeout(5):
        result = await dispatcher.send_notification(
            _notice(channels=["INTERNAL", "MAIL"]),
            [
                NotificationRecipient(id=1, email="u1@example.test"),
                NotificationRecipient(id=2, email="u2@example.test"),
            ],
            NotificationDispatchContext(notice_log_id=605),
        )
    assert result.delivered_user_ids == {1, 2}
    assert result.success_user_ids == {1, 2}
    assert result.unknown_user_ids == {1, 2}
    assert result.partial_failed_user_ids == {1, 2}
    assert result.retry_targets_by_channel == {}


@pytest.mark.unit
async def test_duplicate_handlers_unregistered_channels_and_blank_content_fail_fast():
    """启动或分发前拒绝重复渠道处理器、未注册/重复渠道及空正文，且不产生站内信或日志写入。"""
    h1 = _StubChannelHandler(NotificationChannelEnum.MAIL, AsyncMock())
    h2 = _StubChannelHandler(NotificationChannelEnum.MAIL, AsyncMock())
    dup_dispatcher, dup_log = _dispatcher_with_handlers([h1, h2])
    with pytest.raises(ConfigurationException):
        dup_dispatcher.validate_registered_handlers()
    with pytest.raises(ConfigurationException):
        await dup_dispatcher.send_notification(
            _notice(channels=["MAIL"]), [NotificationRecipient(id=1)]
        )
    dup_dispatcher.notice_message_service.create_notice_message.assert_not_awaited()
    dup_log.assert_not_awaited()

    internal = _StubChannelHandler(NotificationChannelEnum.INTERNAL, AsyncMock())
    dispatcher, log_writer = _dispatcher_with_handlers([internal])
    for bad_channels in ([], ["IM"], ["INTERNAL", "INTERNAL"]):
        with pytest.raises(IllegalArgumentException):
            await dispatcher.send_notification(
                _notice(channels=bad_channels),
                [NotificationRecipient(id=1)],
                NotificationDispatchContext(notice_log_id=700),
            )
    with pytest.raises(IllegalArgumentException):
        await dispatcher.send_notification(
            _notice(channels=["INTERNAL"], content="   "),
            [NotificationRecipient(id=1)],
            NotificationDispatchContext(notice_log_id=700),
        )
    with pytest.raises(IllegalArgumentException):
        await dispatcher._create_notice_messages(_notice(channels=["INTERNAL"]), [], 700, None)
    dispatcher.notice_message_service.create_notice_message.assert_not_awaited()
    log_writer.assert_not_awaited()


@pytest.mark.unit
async def test_notice_log_update_raises_not_found_when_log_missing(monkeypatch):
    """推送日志缺失时明确报落账失败（NotFoundException），禁止吞错正常返回。"""
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: database)

    log_service = NoticeLogServiceImpl()
    log_service.notice_log_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    with pytest.raises(NotFoundException):
        await NoticeLogServiceImpl.update_notice_log_result.__wrapped__(
            log_service,
            NoticeLogResultBO(
                notice_log_id=999999,
                success_count=1,
                fail_count=0,
                delivered_count=1,
            ),
        )
    log_service.notice_log_mapper.update_by_id.assert_not_awaited()


@pytest.mark.unit
async def test_enqueue_error_classifier_blocks_unknown_retries_and_allows_definite_failures():
    """未知数据库/MQ/断线/ExceptionGroup 必须入 unknown 且禁入重试目标，确认未生效才允许重试。"""
    uncertain_errors = [
        DatabaseException(),
        DatabaseException().set_outcome(TransactionOutcome.UNKNOWN),
        DatabaseException().set_outcome(TransactionOutcome.COMMITTED),
        AfterCommitException(),
        MQException(MQErrorCodes.ERROR),
        MQException(MQErrorCodes.UNKNOWN),
        MQException(MQErrorCodes.CONFIRMATION),
        ExceptionGroup("batch", [MessageResultUnknown("inner unknown")]),
        ExceptionGroup("batch", [ValueError("ok"), DatabaseException()]),
        ConnectionResetError("peer reset after write"),
        TimeoutError("publish ack timed out"),
    ]
    definite_errors = [
        DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK),
        DatabaseException().set_outcome(TransactionOutcome.NOT_EXECUTED),
        MQException(MQErrorCodes.CAPACITY),
        MQException(MQErrorCodes.CLOSED),
        MQException(MQErrorCodes.CONFIGURATION),
        MQException(MQErrorCodes.INVALID),
        ServiceException(ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS),
    ]
    for error in uncertain_errors:
        assert is_uncertain_enqueue_error(error) is True, repr(error)
    for error in definite_errors:
        assert is_uncertain_enqueue_error(error) is False, repr(error)

    # 邮件与短信渠道端到端核对：未知不入 retry_targets_by_channel，明确未生效才入重试目标
    mail_handler = MailNotificationHandler()
    mail_handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_multiple_mail=AsyncMock(
            side_effect=[
                DatabaseException(),
                MQException(MQErrorCodes.ERROR),
                ExceptionGroup("eg", [MessageResultUnknown("inner")]),
                ConnectionResetError("reset"),
                DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK),
                MQException(MQErrorCodes.CAPACITY),
                MQException(MQErrorCodes.CLOSED, cause=MessageResultUnknown()),
                DatabaseException(
                    cause=DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
                ).set_outcome(TransactionOutcome.ROLLED_BACK),
            ]
        ),
    )
    sms_handler = SmsNotificationHandler()
    sms_handler.sms_send_service = SimpleNamespace(
        prepare_sms_delivery=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_single_sms=AsyncMock(
            side_effect=[
                DatabaseException(),
                MQException(MQErrorCodes.ERROR),
                ExceptionGroup("eg", [MessageResultUnknown("inner")]),
                ConnectionResetError("reset"),
                DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK),
                MQException(MQErrorCodes.CAPACITY),
                MQException(MQErrorCodes.CLOSED, cause=MessageResultUnknown()),
                DatabaseException(
                    cause=DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
                ).set_outcome(TransactionOutcome.ROLLED_BACK),
            ]
        ),
    )
    dispatcher, _ = _dispatcher_with_handlers([mail_handler, sms_handler])
    recipients = [
        NotificationRecipient(id=i, email=f"u{i}@example.test", mobile=f"1380000000{i}")
        for i in range(1, 9)
    ]
    async with asyncio.timeout(5):
        dispatch_res = await dispatcher.send_notification(
            _notice(channels=["MAIL", "SMS"]),
            recipients,
            NotificationDispatchContext(notice_log_id=810),
        )
    assert dispatch_res.unknown_user_ids == {1, 2, 3, 4, 7, 8}
    assert dispatch_res.failed_user_ids == {5, 6}
    assert dispatch_res.retry_targets_by_channel == {"MAIL": {5, 6}, "SMS": {5, 6}}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("channels", "content"),
    [
        ([], "<p>正文</p>"),
        (["IM"], "<p>正文</p>"),
        (["INTERNAL", "INTERNAL"], "<p>正文</p>"),
        (["INTERNAL"], "   "),
    ],
)
async def test_notice_service_blocks_invalid_payload_before_creating_pushing_log(channels, content):
    """非法正文、空/重复/未支持渠道在写 PUSHING 推送日志前即拦截，绝不留孤儿日志。"""
    bad_notice = _notice(channels=channels, content=content)
    service = NoticeServiceImpl()
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=bad_notice),
        select_by_code=AsyncMock(return_value=bad_notice),
    )
    service.admin_user_service = SimpleNamespace(
        get_user_info_list_by_ids=AsyncMock(return_value=[NotificationRecipient(id=1)]),
        get_user=AsyncMock(return_value=None),
    )
    service.security = SimpleNamespace(current=lambda: None)
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock())
    dispatcher, _ = _dispatcher_with_handlers(
        [
            _StubChannelHandler(NotificationChannelEnum.INTERNAL, AsyncMock()),
            _StubChannelHandler(NotificationChannelEnum.MAIL, AsyncMock()),
            _StubChannelHandler(NotificationChannelEnum.SMS, AsyncMock()),
        ]
    )
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=dispatcher.validate_channels,
        send_notification=AsyncMock(),
    )

    with pytest.raises(IllegalArgumentException):
        await service.send_notice(NoticeSendReqVO(id="100", user_ids=["1"]))
    with pytest.raises(IllegalArgumentException):
        await service.send_notice_direct(
            NoticeSendDTO(
                title="标题",
                content=content,
                user_ids=[1],
                channels=channels,
                notice_code="tpl_code",
            )
        )
    service.notice_log_service.create_notice_log.assert_not_awaited()
    service.notification_dispatcher.send_notification.assert_not_awaited()


@pytest.mark.unit
async def test_message_creation_failure_records_explicit_failure_reason():
    """站内信记录创建失败时，汇总结果明确附带失败原因而不是空列表。"""
    internal = _StubChannelHandler(
        NotificationChannelEnum.INTERNAL,
        AsyncMock(
            return_value=NotificationChannelResult(
                channel_code="INTERNAL",
                success_user_ids={2},
                final_delivered_user_ids={2},
            )
        ),
    )
    dispatcher, _ = _dispatcher_with_handlers([internal])
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=[RuntimeError("db write failed"), 20]),
    )
    result = await dispatcher.send_notification(
        _notice(channels=["INTERNAL"]),
        [NotificationRecipient(id=1), NotificationRecipient(id=2)],
        NotificationDispatchContext(notice_log_id=811),
    )
    assert result.failed_user_ids == {1}
    assert result.success_user_ids == {2}
    assert "站内信记录创建失败" in result.failure_reasons


@pytest.mark.unit
@pytest.mark.parametrize(
    (
        "outcome",
        "reconciled_id",
        "expected_success",
        "expected_unaccepted_fail",
        "expected_unknown",
        "expect_internal_called",
    ),
    [
        (None, None, 0, 0, 1, False),
        (TransactionOutcome.NOT_EXECUTED, None, 0, 1, 0, False),
        (TransactionOutcome.ROLLED_BACK, None, 0, 1, 0, False),
        (TransactionOutcome.COMMITTED, 901, 1, 0, 0, True),
        (TransactionOutcome.COMMITTED, None, 0, 0, 1, False),
        (TransactionOutcome.UNKNOWN, None, 0, 0, 1, False),
    ],
    ids=[
        "missing_outcome",
        "not_executed",
        "rolled_back",
        "committed_verified",
        "committed_unconfirmed",
        "unknown",
    ],
)
async def test_internal_message_creation_classifies_transaction_outcomes_and_schedules_channels(
    outcome,
    reconciled_id,
    expected_success,
    expected_unaccepted_fail,
    expected_unknown,
    expect_internal_called,
):
    """创建站内信遇到五类事务结果时分别归入受理、明确失败或待核，并正确决定后续渠道调度。"""
    from framework.starter_database.definitions.constants.database_error_codes import (
        DatabaseErrorCodes,
    )

    error = DatabaseException(DatabaseErrorCodes.DEADLOCK)
    if outcome is not None:
        error.set_outcome(outcome)
    if outcome is TransactionOutcome.ROLLED_BACK:
        error.retryable = True

    internal_action = AsyncMock(
        side_effect=lambda notice, users, id_map, ctx: NotificationChannelResult(
            channel_code=NotificationChannelEnum.INTERNAL.code,
            success_user_ids={user.id for user in users},
            final_delivered_user_ids={user.id for user in users},
        )
    )
    internal = _StubChannelHandler(NotificationChannelEnum.INTERNAL, internal_action)
    dispatcher, _ = _dispatcher_with_handlers([internal])
    lookup = AsyncMock(return_value=reconciled_id)
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=error),
        find_committed_notice_message_id=lookup,
    )

    result = await dispatcher.send_notification(
        _notice(channels=["INTERNAL"]),
        [NotificationRecipient(id=1)],
        NotificationDispatchContext(notice_log_id=811),
    )

    assert result.success_count == expected_success
    assert result.unaccepted_fail_count == expected_unaccepted_fail
    assert result.unknown_count == expected_unknown
    assert len(result.channel_results) == 1
    internal_result = result.channel_results[0]
    assert internal_result.channel_code == NotificationChannelEnum.INTERNAL.code
    assert internal_result.success_count == expected_success
    assert internal_result.fail_count == expected_unaccepted_fail
    assert internal_result.unknown_count == expected_unknown

    if expect_internal_called:
        internal_action.assert_awaited_once()
        assert internal_action.await_args.args[2] == {1: reconciled_id}
        assert result.retry_targets_by_channel == {}
        lookup.assert_awaited_once_with(811, UserTypeEnum.ADMIN.code, 1)
    else:
        internal_action.assert_not_awaited()
        if expected_unknown:
            assert result.retry_targets_by_channel == {}
            assert any("未调度" in reason for reason in internal_result.failure_reasons)
        else:
            assert result.retry_targets_by_channel == {"INTERNAL": {1}}
        if outcome is TransactionOutcome.COMMITTED:
            lookup.assert_awaited_once_with(811, UserTypeEnum.ADMIN.code, 1)
        else:
            lookup.assert_not_awaited()


@pytest.mark.unit
async def test_internal_message_only_reconciles_unambiguous_commits_and_retries_clean_rollbacks():
    unknown = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    rolled_back = DatabaseException(cause=unknown).set_outcome(TransactionOutcome.ROLLED_BACK)
    rollback_failure = ValueError("业务失败")
    rollback_failure.__cause__ = ExceptionGroup("回滚失败", [unknown])
    rejected = MQException(MQErrorCodes.CAPACITY)
    rejected.__context__ = DatabaseException()
    conflicting = DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK)
    conflicting.committed = True
    driver = ConnectionResetError()
    confirmed = DatabaseException(cause=driver).set_outcome(TransactionOutcome.ROLLED_BACK)
    wrapped_commit = RuntimeError("业务调用异常")
    wrapped_commit.__cause__ = AfterCommitException()
    errors = [
        ExceptionGroup("组内未明", [unknown]),
        rolled_back,
        rollback_failure,
        rejected,
        ExceptionGroup("提交与未明并存", [AfterCommitException(), unknown]),
        ExceptionGroup("相互矛盾", [confirmed, AfterCommitException()]),
        conflicting,
        confirmed,
        wrapped_commit,
    ]
    internal = AsyncMock(
        return_value=NotificationChannelResult(
            channel_code="INTERNAL", success_user_ids={9}, final_delivered_user_ids={9}
        )
    )
    dispatcher, _ = _dispatcher_with_handlers(
        [_StubChannelHandler(NotificationChannelEnum.INTERNAL, internal)]
    )
    messages = dispatcher.notice_message_service
    messages.create_notice_message.side_effect = errors
    messages.find_committed_notice_message_id.return_value = 901
    async with asyncio.timeout(5):
        result = await dispatcher.send_notification(
            _notice(channels=["INTERNAL"]),
            [NotificationRecipient(id=i) for i in range(1, len(errors) + 1)],
            NotificationDispatchContext(notice_log_id=811),
        )
    assert result.retry_targets_by_channel == {"INTERNAL": {8}}
    assert result.unknown_user_ids == {1, 2, 3, 4, 5, 6, 7}
    assert result.failed_user_ids == {8}
    assert result.success_user_ids == {9}
    messages.find_committed_notice_message_id.assert_awaited_once_with(
        811, UserTypeEnum.ADMIN.code, 9
    )
    internal.assert_awaited_once()
    assert internal.await_args.args[2] == {9: 901}


@pytest.mark.unit
def test_enqueue_checks_independent_branches_even_when_a_driver_cause_is_shared():
    driver = TimeoutError()
    rolled_back = DatabaseException(cause=driver).set_outcome(TransactionOutcome.ROLLED_BACK)
    assert not is_uncertain_enqueue_error(rolled_back)
    assert is_uncertain_enqueue_error(ExceptionGroup("独立超时", [driver, rolled_back]))
    outer = MQException(MQErrorCodes.INVALID, cause=rolled_back)
    rolled_back.__context__ = outer
    assert not is_uncertain_enqueue_error(outer)
    outer.__context__ = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    assert is_uncertain_enqueue_error(outer)


@pytest.mark.unit
def test_grouped_timeout_is_independent_of_a_rolled_back_driver_error():
    rollback = DatabaseException(cause=ExceptionGroup("附加错误", [TimeoutError()]))
    rollback.set_outcome(TransactionOutcome.ROLLED_BACK)
    assert is_uncertain_enqueue_error(rollback)


@pytest.mark.unit
async def test_internal_unknown_marks_dependent_channel_unscheduled_without_blocking_external_channels():
    """站内信待核收件人在依赖站内信编号的渠道标记未调度，不阻塞邮件渠道且不对已受理者整体重推。"""
    from framework.starter_database.definitions.constants.database_error_codes import (
        DatabaseErrorCodes,
    )

    unknown_err = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.UNKNOWN
    )
    after_commit_err = AfterCommitException()

    internal_action = AsyncMock(
        side_effect=lambda notice, users, id_map, ctx: NotificationChannelResult(
            channel_code=NotificationChannelEnum.INTERNAL.code,
            success_user_ids={user.id for user in users},
            final_delivered_user_ids={user.id for user in users},
        )
    )
    mail_action = AsyncMock(
        side_effect=lambda notice, users, id_map, ctx: NotificationChannelResult(
            channel_code=NotificationChannelEnum.MAIL.code,
            success_user_ids={user.id for user in users},
        )
    )
    dispatcher, _ = _dispatcher_with_handlers(
        [
            _StubChannelHandler(NotificationChannelEnum.INTERNAL, internal_action),
            _StubChannelHandler(NotificationChannelEnum.MAIL, mail_action),
        ]
    )
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=[101, unknown_err, after_commit_err]),
        find_committed_notice_message_id=AsyncMock(return_value=303),
    )

    recipients = [
        NotificationRecipient(id=1, email="u1@example.test"),
        NotificationRecipient(id=2, email="u2@example.test"),
        NotificationRecipient(id=3, email="u3@example.test"),
    ]
    result = await dispatcher.send_notification(
        _notice(channels=["INTERNAL", "MAIL"]),
        recipients,
        NotificationDispatchContext(notice_log_id=812),
    )

    internal_called_ids = [user.id for user in internal_action.await_args.args[1]]
    mail_called_ids = [user.id for user in mail_action.await_args.args[1]]
    assert internal_called_ids == [1, 3]
    assert internal_action.await_args.args[2] == {1: 101, 3: 303}
    assert mail_called_ids == [1, 2, 3]

    by_channel = {item.channel_code: item for item in result.channel_results}
    assert by_channel["INTERNAL"].success_user_ids == {1, 3}
    assert by_channel["INTERNAL"].unknown_user_ids == {2}
    assert by_channel["INTERNAL"].failed_user_ids == set()
    assert any("未调度" in reason for reason in by_channel["INTERNAL"].failure_reasons)
    assert by_channel["MAIL"].success_user_ids == {1, 2, 3}
    assert result.delivered_user_ids == {1, 2, 3}
    assert result.unknown_user_ids == {2}
    assert result.failed_user_ids == set()
    assert result.retry_targets_by_channel == {}


@pytest.mark.unit
async def test_notice_summary_prompts_verification_and_separates_failed_unknown_and_skipped_counts():
    """汇总层在全未受理且待核非空时提示先核实，并将明确失败、待核与跳过人数分开计数。"""
    from framework.starter_database.definitions.constants.database_error_codes import (
        DatabaseErrorCodes,
    )

    rolled_back = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )
    unknown_err = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.UNKNOWN
    )
    internal = _StubChannelHandler(NotificationChannelEnum.INTERNAL, AsyncMock())
    dispatcher, _ = _dispatcher_with_handlers([internal])
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=[rolled_back, unknown_err]),
        find_committed_notice_message_id=AsyncMock(return_value=None),
    )
    notice_service = NoticeServiceImpl()
    notice_service.notification_dispatcher = dispatcher

    with pytest.raises(ServiceException) as exc_info:
        await notice_service._dispatch_notification(
            _notice(channels=["INTERNAL"]),
            [NotificationRecipient(id=1), NotificationRecipient(id=2)],
            813,
            None,
            skipped_user_ids={3},
            skip_reasons=["管理员已禁用"],
        )
    message = exc_info.value.msg
    assert "请先核实" in message
    assert "明确失败人数：1" in message
    assert "待核人数：1" in message
    assert "跳过人数：1" in message


@pytest.mark.unit
async def test_committed_notice_message_lookup_reads_primary_and_requires_single_match():
    """已提交站内信核对必须走主库读取，仅匹配唯一记录时返回编号，缺失或重复返回 None。"""
    service = NoticeMessageServiceImpl()

    single_result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [456]))
    empty_result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
    dup_result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [456, 457]))

    read_from_primary = AsyncMock(side_effect=[single_result, empty_result, dup_result])
    service.notice_message_mapper = SimpleNamespace(
        read_from_primary=read_from_primary,
        read=AsyncMock(side_effect=AssertionError("已提交核对应走主库 read_from_primary")),
    )

    assert await service.find_committed_notice_message_id(811, UserTypeEnum.ADMIN.code, 1) == 456
    assert await service.find_committed_notice_message_id(811, UserTypeEnum.ADMIN.code, 1) is None
    assert await service.find_committed_notice_message_id(811, UserTypeEnum.ADMIN.code, 1) is None
    assert read_from_primary.await_count == 3


@pytest.mark.unit
async def test_member_committed_notice_message_reconciliation_uses_read_capability_and_missing_log_stays_unknown():
    """会员域已提交站内信核对切入只读能力作用域；缺少推送日志编号无法核对时归入待核。"""
    from contextlib import asynccontextmanager

    entered: list[str] = []

    @asynccontextmanager
    async def _scope(capability: str):
        entered.append(capability)
        yield

    internal_action = AsyncMock(
        side_effect=lambda notice, users, id_map, ctx: NotificationChannelResult(
            channel_code=NotificationChannelEnum.INTERNAL.code,
            success_user_ids={user.id for user in users},
            final_delivered_user_ids={user.id for user in users},
        )
    )
    dispatcher, _ = _dispatcher_with_handlers(
        [_StubChannelHandler(NotificationChannelEnum.INTERNAL, internal_action)]
    )
    dispatcher.workloads = SimpleNamespace(scope=_scope)
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda text: text,
        create_notice_message=AsyncMock(side_effect=AfterCommitException()),
        find_committed_notice_message_id=AsyncMock(return_value=777),
    )

    member_notice = _notice(channels=["INTERNAL"])
    member_notice.user_type = UserTypeEnum.MEMBER.code

    res_verified = await dispatcher.send_notification(
        member_notice,
        [NotificationRecipient(id=5)],
        NotificationDispatchContext(notice_log_id=900),
    )
    assert res_verified.success_user_ids == {5}
    assert res_verified.unknown_user_ids == set()
    assert internal_action.await_args.args[2] == {5: 777}
    assert NotificationDispatchServiceImpl.MEMBER_NOTICE_PUSH_CAPABILITY in entered
    assert NotificationDispatchServiceImpl.MEMBER_NOTICE_LOG_READ_CAPABILITY in entered

    internal_action.reset_mock()
    res_no_log = await dispatcher.send_notification(
        member_notice,
        [NotificationRecipient(id=6)],
        NotificationDispatchContext(notice_log_id=None),
    )
    assert res_no_log.success_user_ids == set()
    assert res_no_log.failed_user_ids == set()
    assert res_no_log.unknown_user_ids == {6}
    internal_action.assert_not_awaited()


@pytest.mark.asyncio(loop_scope="module")
async def test_real_mysql_dual_channel_summary_and_out_of_order_delivery_settlement(
    admin_client, system_app, system_database, monkeypatch
):
    """真 MySQL 下核对双渠道部分受理人数与历史状态，以及外发乱序回执的认领令牌保护。"""
    async with asyncio.timeout(30):
        # 1. 创建两位管理员：一人无邮箱（跳过），一人有邮箱（邮件通道模拟明确拒绝）
        u1 = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": "n1" + uuid4().hex[:8],
                    "nickname": "双渠道用户1",
                    "password": "NoticeTest123!",
                    "email": "n1@example.test",
                },
            )
        ).json()
        assert u1["code"] == 0, u1
        u2 = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": "n2" + uuid4().hex[:8],
                    "nickname": "双渠道用户2",
                    "password": "NoticeTest123!",
                },
            )
        ).json()
        assert u2["code"] == 0, u2
        notice = (
            await admin_client.post(
                "/admin-api/system/notification/create",
                json={
                    "title": "双渠道核算验证",
                    "content": "<p>双渠道正文</p>",
                    "type": 2,
                    "userType": 2,
                    "channels": ["INTERNAL", "MAIL"],
                    "mailAccountId": "9223372036854775807",
                    "status": 1,
                    "publisher": "测试",
                },
            )
        ).json()
        assert notice["code"] == 0, notice

        # 场景 A：u2 无邮箱，站内信成功 + 邮件跳过 -> 按人计 success=1, skipped=0, partial_skipped=1, fail=0, ALL_SUCCESS
        resp_skip = (
            await admin_client.post(
                "/admin-api/system/notification/push-targets",
                json={"id": notice["data"], "userIds": [u2["data"]]},
            )
        ).json()
        assert resp_skip["code"] == 0, resp_skip
        assert resp_skip["data"]["totalCount"] == 1
        assert resp_skip["data"]["successCount"] == 1
        assert resp_skip["data"]["skippedCount"] == 0
        assert resp_skip["data"]["partialSkippedCount"] == 1
        assert resp_skip["data"]["partialFailCount"] == 0
        assert resp_skip["data"]["unknownCount"] == 0
        assert resp_skip["data"]["finalDeliveredCount"] == 1
        assert resp_skip["data"]["failCount"] == 0

        # 场景 B：u1 有邮箱但关联发件账号与邮件模板不可用 -> 站内信成功 + 邮件确定失败 -> success=1, fail=1, partial_fail=1, PARTIAL_FAIL
        resp_partial = (
            await admin_client.post(
                "/admin-api/system/notification/push-targets",
                json={"id": notice["data"], "userIds": [u1["data"]]},
            )
        ).json()
        assert resp_partial["code"] == 0, resp_partial
        assert resp_partial["data"]["totalCount"] == 1
        assert resp_partial["data"]["successCount"] == 1
        assert resp_partial["data"]["skippedCount"] == 0
        assert resp_partial["data"]["partialSkippedCount"] == 0
        assert resp_partial["data"]["partialFailCount"] == 1
        assert resp_partial["data"]["unknownCount"] == 0
        assert resp_partial["data"]["finalDeliveredCount"] == 1
        assert resp_partial["data"]["failCount"] == 1

        # 2. 真 MySQL 核对落库推送日志，并验证外发认领令牌乱序结算保护与发前异常落 FAILURE
        application = system_app.state.application_context
        with application.execution(), system_app.state.database.scope():
            async with system_app.state.database.read_session(force_primary=True) as session:
                skip_log = (
                    await session.execute(
                        select(NoticeLogDO).where(
                            NoticeLogDO.id == int(resp_skip["data"]["noticeLogId"])
                        )
                    )
                ).scalar_one()
                partial_log = (
                    await session.execute(
                        select(NoticeLogDO).where(
                            NoticeLogDO.id == int(resp_partial["data"]["noticeLogId"])
                        )
                    )
                ).scalar_one()
            assert (
                skip_log.success_count,
                skip_log.fail_count,
                skip_log.partial_fail_count,
                skip_log.skipped_count,
                skip_log.partial_skipped_count,
                skip_log.unknown_count,
                skip_log.final_delivered_count,
                skip_log.push_status,
            ) == (
                1,
                0,
                0,
                0,
                1,
                0,
                1,
                NoticePushStatusEnum.ALL_SUCCESS.code,
            )
            assert (
                partial_log.success_count,
                partial_log.fail_count,
                partial_log.partial_fail_count,
                partial_log.skipped_count,
                partial_log.partial_skipped_count,
                partial_log.unknown_count,
                partial_log.final_delivered_count,
                partial_log.push_status,
            ) == (
                1,
                1,
                1,
                0,
                0,
                0,
                1,
                NoticePushStatusEnum.PARTIAL_FAIL.code,
            )
            async with application.container.get(SecurityService).authorized(
                admin_client.headers["Authorization"].removeprefix("Bearer "),
                RoutePolicy(realm=SecurityRealm.ACCOUNT),
            ):
                delivery = application.container.get(NotificationDeliveryService)
                async with system_app.state.database.transaction(
                    propagation="requires_new"
                ) as session:
                    mail_row = MailLogDO(
                        user_id=int(u1["data"]),
                        user_type=UserTypeEnum.ADMIN.code,
                        to_mail="n1@example.test",
                        account_id=1,
                        from_mail="noreply@example.test",
                        template_id=1,
                        template_code="t1",
                        template_title="t",
                        template_content="c",
                        template_params={},
                        send_status=MailSendStatusEnum.INIT.code,
                    )
                    session.add(mail_row)
                    await session.flush()
                    log_id = mail_row.id

                # 发前本地异常 -> FAILURE（可重领）
                with pytest.raises(DeliveryDefiniteFailure):
                    await delivery.execute(
                        "mail",
                        log_id,
                        send=AsyncMock(side_effect=IllegalArgumentException(msg="非法邮件头")),
                        result_values=lambda _r: {"send_status": MailSendStatusEnum.SUCCESS.code},
                    )
                async with system_app.state.database.read_session(force_primary=True) as session:
                    failed_row = (
                        await session.execute(select(MailLogDO).where(MailLogDO.id == log_id))
                    ).scalar_one()
                assert failed_row.send_status == MailSendStatusEnum.FAILURE.code

                # 乱序回执：在 send 完成前模拟令牌已被外部更新 -> _finish CAS 失败抛 MessageResultUnknown
                async def _send_with_stolen_token(started):
                    await started()
                    async with system_app.state.database.transaction(
                        propagation="requires_new"
                    ) as session:
                        row = (
                            await session.execute(
                                select(MailLogDO).where(MailLogDO.id == log_id).with_for_update()
                            )
                        ).scalar_one()
                        row.send_claim_token = "other-worker-token"
                    return "late-receipt"

                with pytest.raises(MessageResultUnknown):
                    await delivery.execute(
                        "mail",
                        log_id,
                        send=_send_with_stolen_token,
                        result_values=lambda ident: {
                            "send_status": MailSendStatusEnum.SUCCESS.code,
                            "send_message_id": ident,
                        },
                    )
                async with system_app.state.database.read_session(force_primary=True) as session:
                    final_row = (
                        await session.execute(select(MailLogDO).where(MailLogDO.id == log_id))
                    ).scalar_one()
                assert final_row.send_status == MailSendStatusEnum.SENDING.code
                assert final_row.send_claim_token == "other-worker-token"
