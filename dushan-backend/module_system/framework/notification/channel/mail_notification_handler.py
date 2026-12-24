from loguru import logger

from framework.common.enums import UserTypeEnum
from framework.common.exception import BaseBusinessException, FieldError
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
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
from module_system.service.mail.bo.mail_batch_dispatch_bo import MailBatchDispatchBO
from module_system.service.mail.mail_send_service import MailSendService


@service(providers=[NotificationChannelHandler])
class MailNotificationHandler(NotificationChannelHandler):
    """
    邮件渠道处理器（MQ 异步版）

    先通过 MailSendService.prepare_mail_from_account() 复用模板、发件账号与净化正文，
    再按单人逐封调用 MailSendService.send_prepared_multiple_mail() 投递到 MQ。
    管理员与会员统一按人隔离收件人、邮件日志与受理结果，避免收件人互见或单人失败影响他人。
    """

    NOTICE_MAIL_TEMPLATE_CODE = "system-notice-mail"
    mail_send_service: MailSendService = Inject()

    @property
    def channel_type(self) -> NotificationChannelEnum:
        """返回当前通知处理器支持的渠道类型。"""
        return NotificationChannelEnum.MAIL

    async def send(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_message_id_by_user_id: dict[int, int] | None = None,
        dispatch_context: NotificationDispatchContext | None = None,
    ) -> NotificationChannelResult:
        """按通知用户类型逐人隔离发送邮件通知。"""
        logger.debug(
            "【邮件处理器】开始处理 {} 位用户的邮件通知, 通知ID: {}", len(users), notice.id
        )
        if notice.user_type not in (UserTypeEnum.ADMIN.code, UserTypeEnum.MEMBER.code):
            return NotificationChannelResult.failed(
                self.channel_type.code, [user.id for user in users], "通知用户类型不支持邮件渠道"
            )
        return await self._send_mail_messages(notice, users)

    async def _send_mail_messages(
        self, notice: NoticeDO, users: list[NotificationRecipient]
    ) -> NotificationChannelResult:
        """按通知选定账号向每位收件人逐封投递邮件，循环前复用模板、账号与净化正文。"""
        mail_targets: list[tuple[NotificationRecipient, str]] = []
        skipped_user_ids: set[int] = set()
        for user in users:
            email = user.email.strip() if user.email is not None else ""
            if email:
                mail_targets.append((user, email))
                continue
            skipped_user_ids.add(user.id)
            logger.debug("【邮件处理器】用户(ID={})无邮箱地址，跳过", user.id)
        if not mail_targets:
            logger.warning("【邮件处理器】通知(ID={})无有效收件人，跳过发送", notice.id)
            return NotificationChannelResult.skipped(
                self.channel_type.code, [user.id for user in users], "无有效邮箱地址"
            )
        template_params = {"title": notice.title, "content": notice.content}
        try:
            prepared = await self.mail_send_service.prepare_mail_from_account(
                self.NOTICE_MAIL_TEMPLATE_CODE, notice.mail_account_id, template_params
            )
        except BaseBusinessException as e:
            logger.warning(
                "【邮件处理器】邮件模板、发件账号或邮件头不可用，取消逐人投递, 通知ID: {}, 错误码: {}",
                notice.id,
                e.error_code.code,
            )
            skip_reasons = ["用户邮箱为空"] if skipped_user_ids else []
            failure_reasons = [e.msg, *skip_reasons]
            return NotificationChannelResult(
                channel_code=self.channel_type.code,
                failed_user_ids={user.id for user, _ in mail_targets},
                skipped_user_ids=skipped_user_ids,
                skip_reasons=skip_reasons,
                failure_reasons=failure_reasons,
                failure_detail=FieldError(
                    field="failureReasons",
                    message=e.msg,
                    message_key=e.message_key,
                    format_args=tuple(str(arg) for arg in e.format_args),
                ),
            )
        except Exception as e:
            logger.error(
                "【邮件处理器】预准备邮件通知(ID={})失败, 异常类型: {}",
                notice.id,
                type(e).__name__,
            )
            skip_reasons = ["用户邮箱为空"] if skipped_user_ids else []
            failure_reasons = ["邮件 MQ 投递失败", *skip_reasons]
            return NotificationChannelResult(
                channel_code=self.channel_type.code,
                failed_user_ids={user.id for user, _ in mail_targets},
                skipped_user_ids=skipped_user_ids,
                skip_reasons=skip_reasons,
                failure_reasons=failure_reasons,
            )
        success_user_ids: set[int] = set()
        failed_user_ids: set[int] = set()
        unknown_user_ids: set[int] = set()
        for user, email in mail_targets:
            try:
                await self.mail_send_service.send_prepared_multiple_mail(
                    MailBatchDispatchBO(
                        to_mails=[email],
                        cc_mails=None,
                        bcc_mails=None,
                        user_id=user.id,
                        user_type=notice.user_type,
                        template_code=self.NOTICE_MAIL_TEMPLATE_CODE,
                        template_params=template_params,
                    ),
                    prepared,
                )
                success_user_ids.add(user.id)
            except BaseBusinessException as e:
                if is_uncertain_enqueue_error(e):
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【邮件处理器】向用户(ID={})投递邮件消息结果未知, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
                else:
                    failed_user_ids.add(user.id)
                    logger.warning(
                        "【邮件处理器】向用户(ID={})投递邮件消息失败, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
            except Exception as e:
                if is_uncertain_enqueue_error(e):
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【邮件处理器】向用户(ID={})投递邮件消息结果未知, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
                else:
                    failed_user_ids.add(user.id)
                    logger.error(
                        "【邮件处理器】向用户(ID={})投递邮件消息失败, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
        logger.info(
            "【邮件处理器】邮件消息逐人投递完成, 通知ID: {}, 已受理: {}, 投递失败: {}, 结果未知: {}, 跳过(无邮箱): {}",
            notice.id,
            len(success_user_ids),
            len(failed_user_ids),
            len(unknown_user_ids),
            len(skipped_user_ids),
        )
        failure_reasons: list[str] = []
        skip_reasons: list[str] = []
        if failed_user_ids:
            failure_reasons.append("邮件 MQ 投递失败")
        if unknown_user_ids:
            failure_reasons.append("邮件 MQ 投递结果未知")
        if skipped_user_ids:
            skip_reasons.append("用户邮箱为空")
            failure_reasons.append("用户邮箱为空")
        return NotificationChannelResult(
            channel_code=self.channel_type.code,
            success_user_ids=success_user_ids,
            failed_user_ids=failed_user_ids,
            skipped_user_ids=skipped_user_ids,
            unknown_user_ids=unknown_user_ids,
            skip_reasons=skip_reasons,
            failure_reasons=failure_reasons,
        )
