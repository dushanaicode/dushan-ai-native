from loguru import logger

from framework.common.enums import UserTypeEnum
from framework.common.exception import BaseBusinessException, FieldError, ServiceException
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.enqueue_error_classifier import (
    is_uncertain_enqueue_error,
)
from module_system.framework.notification.channel.notification_channel_handler import (
    NotificationChannelHandler,
)
from module_system.framework.notification.model.notification_channel_result import (
    NotificationChannelResult,
)
from module_system.framework.notification.model.notification_dispatch_context import (
    NotificationDispatchContext,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.sms.sms_send_service import SmsSendService


@service(providers=[NotificationChannelHandler])
class SmsNotificationHandler(NotificationChannelHandler):
    """
    短信渠道处理器（MQ 异步版）

    通过 SmsSendService.send_single_sms_to_admin() 发送短信通知。
    SmsSendService 内部完整链路：
        模板校验 → 参数构建 → 日志记录 → SmsProducer 投递 MQ → SmsSendConsumer 消费 → 实际发送

    短信模板编码从 notice.sms_template_code 获取（前端选择）。
    大批量用户场景下，每条消息独立投递到 MQ 异步处理，不会阻塞主线程。
    """

    sms_send_service: SmsSendService = Inject()

    @property
    def channel_type(self) -> NotificationChannelEnum:
        """返回当前通知处理器支持的渠道类型。"""
        return NotificationChannelEnum.SMS

    async def send(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_message_id_by_user_id: dict[int, int] | None = None,
        dispatch_context: NotificationDispatchContext | None = None,
    ) -> NotificationChannelResult:
        """批量发送短信通知"""
        logger.debug(
            "【短信处理器】开始向 {} 位用户投递短信通知到 MQ, 通知ID: {}", len(users), notice.id
        )
        template_code = notice.sms_template_code
        if not template_code:
            logger.warning("【短信处理器】通知(ID={})未配置短信模板编码，跳过发送", notice.id)
            return NotificationChannelResult.skipped(
                self.channel_type.code, [user.id for user in users], "短信模板编码未配置"
            )
        result = await self._send_sms_messages(notice, users, template_code)
        logger.info(
            "【短信处理器】短信消息投递完成, 通知ID: {}, 已受理: {}, 投递失败: {}, 结果未知: {}, 跳过: {}",
            notice.id,
            result.success_count,
            len(result.failed_user_ids),
            len(result.unknown_user_ids),
            len(result.skipped_user_ids),
        )
        return result

    async def _send_sms_messages(
        self, notice: NoticeDO, users: list[NotificationRecipient], template_code: str
    ) -> NotificationChannelResult:
        """按通知用户类型将短信通知写入异步发送队列，循环前复用模板、渠道与正文。"""
        if notice.user_type not in (UserTypeEnum.MEMBER.code, UserTypeEnum.ADMIN.code):
            return NotificationChannelResult.failed(
                self.channel_type.code, [user.id for user in users], "通知用户类型不支持短信渠道"
            )
        template_params = {"title": notice.title, "content": notice.content}
        try:
            prepared = await self.sms_send_service.prepare_sms_delivery(
                template_code, template_params
            )
        except ServiceException as e:
            reason = (
                "短信渠道已停用"
                if e.error_code == ErrorCodeConstants.SMS_CHANNEL_DISABLE
                else e.msg
            )
            logger.warning(
                "【短信处理器】短信模板或渠道不可用，取消逐人投递, 通知ID: {}, 错误码: {}",
                notice.id,
                e.error_code.code,
            )
            return NotificationChannelResult(
                channel_code=self.channel_type.code,
                failed_user_ids={user.id for user in users},
                failure_reasons=[reason],
                failure_detail=None
                if e.error_code == ErrorCodeConstants.SMS_CHANNEL_DISABLE
                else FieldError(
                    field="failureReasons",
                    message=e.msg,
                    message_key=e.message_key,
                    format_args=tuple(str(arg) for arg in e.format_args),
                ),
            )
        except Exception as e:
            logger.error(
                "【短信处理器】预准备短信通知(ID={})失败, 异常类型: {}",
                notice.id,
                type(e).__name__,
            )
            return NotificationChannelResult.failed(
                self.channel_type.code, [user.id for user in users], "短信 MQ 投递失败"
            )
        success_user_ids: set[int] = set()
        failed_user_ids: set[int] = set()
        unknown_user_ids: set[int] = set()
        skipped_user_ids: set[int] = set()
        for user in users:
            if not user.mobile:
                skipped_user_ids.add(user.id)
                continue
            try:
                await self.sms_send_service.send_prepared_single_sms(
                    user.mobile,
                    user.id,
                    notice.user_type,
                    prepared,
                )
                success_user_ids.add(user.id)
            except BaseBusinessException as e:
                if is_uncertain_enqueue_error(e):
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【短信处理器】向用户(ID={})投递短信消息结果未知, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
                else:
                    failed_user_ids.add(user.id)
                    logger.warning(
                        "【短信处理器】向用户(ID={})投递短信消息失败, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
            except Exception as e:
                if is_uncertain_enqueue_error(e):
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【短信处理器】向用户(ID={})投递短信消息结果未知, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
                else:
                    failed_user_ids.add(user.id)
                    logger.error(
                        "【短信处理器】向用户(ID={})投递短信消息失败, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
        failure_reasons: list[str] = []
        skip_reasons: list[str] = []
        if failed_user_ids:
            failure_reasons.append("短信 MQ 投递失败")
        if unknown_user_ids:
            failure_reasons.append("短信 MQ 投递结果未知")
        if skipped_user_ids:
            skip_reasons.append("用户手机号为空")
            failure_reasons.append("用户手机号为空")
        return NotificationChannelResult(
            channel_code=self.channel_type.code,
            success_user_ids=success_user_ids,
            failed_user_ids=failed_user_ids,
            skipped_user_ids=skipped_user_ids,
            unknown_user_ids=unknown_user_ids,
            skip_reasons=skip_reasons,
            failure_reasons=failure_reasons,
        )
