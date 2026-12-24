from unittest.mock import AsyncMock, Mock

import pytest

from framework.starter_mq.public import MessageResultUnknown
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.notification.delivery.delivery_attempt import DeliveryAttempt
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.service.notification.notification_delivery_service_impl import (
    NotificationDeliveryServiceImpl,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("kind", "status_enum", "error_field"),
    [
        ("mail", MailSendStatusEnum, "send_exception"),
        ("sms", SmsSendStatusEnum, "api_send_msg"),
    ],
)
async def test_definite_failure_writes_fixed_chinese_reason_without_class_name_or_raw_text(
    kind, status_enum, error_field
):
    """确定失败对渠道表所有渠道写入固定中文原因，不含异常类名和原始服务器/账号信息。"""
    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()

    failure = DeliveryDefiniteFailure("Connection refused smtp://admin:secret@127.0.0.1:49999")

    async def send(_started):
        raise failure

    with pytest.raises(DeliveryDefiniteFailure) as caught:
        await delivery.execute(kind, 12, send=send, result_values=Mock())
    assert caught.value is failure

    delivery._finish.assert_awaited_once()
    kwargs = delivery._finish.await_args.kwargs
    assert kwargs["send_status"] == status_enum.FAILURE.code
    logged_reason = kwargs[error_field]
    assert logged_reason == "投递失败：无法连接服务端或被拒绝"
    assert "DeliveryDefiniteFailure" not in logged_reason
    assert "127.0.0.1" not in logged_reason
    assert "secret" not in logged_reason


@pytest.mark.parametrize(
    ("kind", "status_enum", "error_field"),
    [
        ("mail", MailSendStatusEnum, "send_exception"),
        ("sms", SmsSendStatusEnum, "api_send_msg"),
    ],
)
@pytest.mark.parametrize(
    "failure",
    [
        DeliveryUncertainFailure("ReadTimeout from https://sms.internal.example/send?key=abc"),
        RuntimeError("reset by peer 10.0.0.9:465"),
    ],
    ids=["uncertain_failure", "generic_exception"],
)
async def test_uncertain_failure_writes_fixed_chinese_reason_without_class_name_or_raw_text(
    kind, status_enum, error_field, failure
):
    """结果不确定对渠道表所有渠道写入固定中文原因，不含异常类名和原始异常文本。"""
    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()

    async def send(started):
        await started()
        raise failure

    with pytest.raises(MessageResultUnknown) as caught:
        await delivery.execute(kind, 12, send=send, result_values=Mock())
    assert caught.value.__cause__ is failure

    delivery._finish.assert_awaited_once()
    kwargs = delivery._finish.await_args.kwargs
    assert kwargs["send_status"] == status_enum.SENDING.code
    logged_reason = kwargs[error_field]
    assert logged_reason == "投递结果未知：请求已发出，但没有收到确认"
    assert type(failure).__name__ not in logged_reason
    assert "10.0.0.9" not in logged_reason
    assert "sms.internal.example" not in logged_reason
