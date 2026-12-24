from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from sqlalchemy import select, update

from framework.starter_database.public import (
    SessionProvider,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_mq.public import (
    MessageResultUnknown,
)
from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.mapper.sms.sms_log_mapper import (
    matches_sms_serial,
    sms_channel_for_update,
    sms_serial_available,
)
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.notification.delivery_attempt_stage_enum import (
    DeliveryAttemptStageEnum,
)
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.notification.config.notification_delivery_settings import (
    NotificationDeliverySettings,
)
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryAttempt,
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_cancelled import DeliveryCancelled
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.framework.sms.sms_result_classifier import (
    ALLOWED_SMS_SEND_MESSAGES,
    normalize_sms_api_code,
)
from module_system.service.notification.notification_delivery_service import (
    NotificationDeliveryService,
)

_CHANNELS = {
    "mail": (MailLogDO, MailSendStatusEnum, "send_exception"),
    "sms": (SmsLogDO, SmsSendStatusEnum, "api_send_msg"),
}
_DEFINITE_FAILURE_REASON = "投递失败：无法连接服务端或被拒绝"
_PRE_REQUEST_FAILURE_REASON = "投递失败：请求前消息构造或配置校验失败"
_UNCERTAIN_FAILURE_REASON = "投递结果未知：请求已发出，但没有收到确认"
_ALLOWED_MAIL_FINISH_MESSAGES: frozenset[str] = frozenset(
    {
        _DEFINITE_FAILURE_REASON,
        _PRE_REQUEST_FAILURE_REASON,
        _UNCERTAIN_FAILURE_REASON,
    }
)
_ALLOWED_SMS_FINISH_MESSAGES: frozenset[str] = frozenset(
    {
        _DEFINITE_FAILURE_REASON,
        _PRE_REQUEST_FAILURE_REASON,
        _UNCERTAIN_FAILURE_REASON,
        *ALLOWED_SMS_SEND_MESSAGES,
    }
)


@service(interface=NotificationDeliveryService)
class NotificationDeliveryServiceImpl(NotificationDeliveryService):
    database: SessionProvider = Inject()
    settings: NotificationDeliverySettings = Inject()

    async def execute[Result](
        self,
        kind: Literal["mail", "sms"],
        identifier: int,
        *,
        send: Callable[[DeliveryRequestStartedCallback], Awaitable[Result]],
        result_values: Callable[[Result], dict[str, int | str | None]],
    ) -> None:
        """集中执行投递状态转换；按发送阶段区分未发出失败与请求后未知。"""
        _, status, error_field = _CHANNELS[kind]
        attempt = await self._claim(kind, identifier)
        if attempt is None:
            return
        request_started = False

        async def mark_started() -> None:
            nonlocal request_started
            await self._started(kind, identifier, attempt)
            request_started = True
            attempt.stage = DeliveryAttemptStageEnum.REQUEST_STARTED

        try:
            result = await send(mark_started)
        except DeliveryCancelled:
            await self._finish(kind, identifier, attempt, send_status=status.CANCELLED.code)
            return
        except DeliveryDefiniteFailure:
            await self._finish(
                kind,
                identifier,
                attempt,
                send_status=status.FAILURE.code,
                **{error_field: _DEFINITE_FAILURE_REASON},
            )
            raise
        except DeliveryUncertainFailure as error:
            await self._finish(
                kind,
                identifier,
                attempt,
                send_status=status.SENDING.code,
                **{error_field: _UNCERTAIN_FAILURE_REASON},
            )
            raise MessageResultUnknown("外发结果未知，需要核实厂商结果后处理") from error
        except MessageResultUnknown:
            raise
        except Exception as error:
            if not request_started and attempt.stage is DeliveryAttemptStageEnum.CLAIMED:
                await self._finish(
                    kind,
                    identifier,
                    attempt,
                    send_status=status.FAILURE.code,
                    **{error_field: _PRE_REQUEST_FAILURE_REASON},
                )
                raise DeliveryDefiniteFailure(_PRE_REQUEST_FAILURE_REASON) from error
            await self._finish(
                kind,
                identifier,
                attempt,
                send_status=status.SENDING.code,
                **{error_field: _UNCERTAIN_FAILURE_REASON},
            )
            raise MessageResultUnknown("外发结果未知，需要核实厂商结果后处理") from error
        await self._finish(
            kind, identifier, attempt, **self._validate_finish_values(kind, result_values(result))
        )

    @staticmethod
    def _validate_finish_values(
        kind: str, values: dict[str, int | str | None]
    ) -> dict[str, int | str | None]:
        """校验回写字段中的状态说明仅使用受控分类，并约束短信响应码格式。"""
        _, _, error_field = _CHANNELS[kind]
        checked = dict(values)
        if error_field in checked and checked[error_field] is not None:
            allowed_messages = (
                _ALLOWED_SMS_FINISH_MESSAGES if kind == "sms" else _ALLOWED_MAIL_FINISH_MESSAGES
            )
            if checked[error_field] not in allowed_messages:
                raise ValueError(f"{kind} 外发结果说明必须使用受控分类")
        if kind == "sms" and "api_send_code" in checked and checked["api_send_code"] is not None:
            checked["api_send_code"] = normalize_sms_api_code(str(checked["api_send_code"]))
        return checked

    async def _claim(self, kind: str, identifier: int) -> DeliveryAttempt | None:
        """原子认领可重试记录，拒绝在途或结果未知的重复投递。"""
        model, status, _ = _CHANNELS[kind]
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        async with self.database.transaction(propagation="requires_new") as session:
            entry = (
                await session.execute(select(model).where(model.id == identifier).with_for_update())
            ).scalar_one()
            if entry.send_status in {
                status.SUCCESS.code,
                status.IGNORE.code,
                status.CANCELLED.code,
            }:
                return None
            if entry.send_status == status.SENDING.code:
                raise MessageResultUnknown("外发结果未知，需要核实厂商结果后处理")
            if kind == "sms" and entry.receive_status != SmsReceiveStatusEnum.INIT.code:
                raise MessageResultUnknown("短信已有终态回执，需要核实厂商结果")
            if entry.send_claim_until is not None and entry.send_claim_until > now:
                raise DeliveryDefiniteFailure("当前投递已被领取")
            token = uuid4().hex
            await session.execute(
                update(model)
                .where(model.id == identifier)
                .values(
                    send_claim_token=token,
                    send_claim_until=now
                    + timedelta(seconds=self.settings.delivery_claim_lease_seconds),
                )
            )
        return DeliveryAttempt(claim_token=token)

    async def _started(self, kind: str, identifier: int, attempt: DeliveryAttempt) -> None:
        """以认领令牌标记网络请求已开始，失效认领不得继续外发。"""
        model, status, _ = _CHANNELS[kind]
        async with self.database.transaction(propagation="requires_new") as session:
            statement = update(model).where(
                model.id == identifier,
                model.send_claim_token == attempt.claim_token,
                model.send_status.in_((status.INIT.code, status.FAILURE.code)),
            )
            if kind == "sms":
                statement = statement.where(
                    SmsLogDO.receive_status == SmsReceiveStatusEnum.INIT.code
                )
            result = await session.execute(
                statement.values(send_status=status.SENDING.code, send_claim_until=None)
            )
            if result.rowcount != 1:
                if kind == "sms":
                    raise MessageResultUnknown("短信请求前领取或状态已变化，需要核实厂商结果")
                raise DeliveryCancelled("外发领取已失效")
        attempt.stage = DeliveryAttemptStageEnum.REQUEST_STARTED

    async def _finish(
        self, kind: str, identifier: int, attempt: DeliveryAttempt, **values: int | str | None
    ) -> None:
        """按原认领令牌结算并释放租约；仅非终态允许写入，令牌变化或已终态时保留未知错误。"""
        model, status, _ = _CHANNELS[kind]
        validated_values = self._validate_finish_values(kind, values)
        statement = update(model).where(
            model.id == identifier,
            model.send_claim_token == attempt.claim_token,
            model.send_status.in_((status.INIT.code, status.FAILURE.code, status.SENDING.code)),
        )
        if kind == "sms" and validated_values["send_status"] in (
            status.FAILURE.code,
            status.CANCELLED.code,
        ):
            statement = statement.where(SmsLogDO.receive_status == SmsReceiveStatusEnum.INIT.code)
        async with self.database.transaction(propagation="requires_new") as session:
            if kind == "sms" and "api_serial_no" in validated_values:
                serial = validated_values["api_serial_no"]
                if validated_values["send_status"] != status.SUCCESS.code or serial in (None, ""):
                    # 拒绝或缺流水时不占用受理流水，也不清掉早到回执的绑定。
                    del validated_values["api_serial_no"]
                else:
                    channel = select(SmsLogDO.channel_id).where(SmsLogDO.id == identifier)
                    locked = await session.execute(
                        sms_channel_for_update(channel.scalar_subquery())
                    )
                    channel_id = locked.scalar_one_or_none()
                    if channel_id is None:
                        raise MessageResultUnknown("短信结算时渠道或日志已变化")
                    statement = statement.where(
                        SmsLogDO.channel_id == channel_id,
                        SmsLogDO.api_serial_no.is_(None) | matches_sms_serial(serial),
                        sms_serial_available(channel_id, identifier, serial),
                    )
            result = await session.execute(
                statement.values(
                    **validated_values,
                    send_claim_until=None,
                    send_claim_token=None,
                    send_time=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )
            if result.rowcount != 1:
                if kind == "sms":
                    raise MessageResultUnknown("短信结算时领取、状态或流水不符，需要核实厂商结果")
                raise MessageResultUnknown("外发结果写入时领取已变化")
