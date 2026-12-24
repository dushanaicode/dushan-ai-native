from __future__ import annotations

from typing import Any, override
from uuid import uuid4

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.framework.mail.client.smtp_mail_client import SmtpMailClient
from module_system.framework.mail.model.mail_account import MailAccount
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.mq.producer.mail.mail_producer_protocol import MailProducerProtocol
from module_system.service.mail.bo.mail_batch_dispatch_bo import MailBatchDispatchBO
from module_system.service.mail.bo.mail_batch_log_create_bo import MailBatchLogCreateBO
from module_system.service.mail.bo.mail_batch_send_bo import MailBatchSendBO
from module_system.service.mail.bo.mail_dispatch_bo import MailDispatchBO
from module_system.service.mail.bo.mail_log_create_bo import MailLogCreateBO
from module_system.service.mail.bo.mail_send_bo import MailSendBO
from module_system.service.mail.bo.prepared_mail_dispatch_bo import PreparedMailDispatchBO
from module_system.service.mail.mail_account_service import MailAccountService
from module_system.service.mail.mail_log_service import MailLogService
from module_system.service.mail.mail_send_service import MailSendService
from module_system.service.mail.mail_template_service import MailTemplateService
from module_system.service.member.member_service import MemberService
from module_system.service.notification.notification_delivery_service import (
    NotificationDeliveryService,
)
from module_system.service.security.rich_text_policy_service import RichTextPolicyService
from module_system.service.user.admin_user_service import AdminUserService


@service(interface=MailSendService)
class MailSendServiceImpl(MailSendService):
    """邮件发送服务实现类"""

    admin_user_service: AdminUserService = Inject()
    member_service: MemberService = Inject()
    mail_account_service: MailAccountService = Inject()
    mail_template_service: MailTemplateService = Inject()
    mail_log_service: MailLogService = Inject()
    mail_producer: MailProducerProtocol = Inject()
    rich_text_policy: RichTextPolicyService = Inject()

    @override
    async def send_single_mail_to_admin(self, req: MailSendBO) -> int:
        mail = req.mail
        if not mail:
            user: AdminUserDO = await self.admin_user_service.get_user(req.user_id)
            if user is not None:
                mail = user.email
        return await self.send_single_mail(
            MailDispatchBO(
                mail=mail,
                user_id=req.user_id,
                user_type=UserTypeEnum.ADMIN.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    @override
    async def send_single_mail_to_member(self, req: MailSendBO) -> int:
        mail = req.mail
        if not mail and self.member_service:
            mail = await self.member_service.get_member_user_email(req.user_id)
        return await self.send_single_mail(
            MailDispatchBO(
                mail=mail,
                user_id=req.user_id,
                user_type=UserTypeEnum.MEMBER.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    @override
    async def send_multiple_mail_to_admin(self, req: MailBatchSendBO) -> int:
        to_mails = req.to_mails
        if not to_mails:
            user: AdminUserDO = await self.admin_user_service.get_user(req.user_id)
            if user is not None and user.email:
                to_mails = [user.email]
        return await self.send_multiple_mail(
            MailBatchDispatchBO(
                require_delivery=req.require_delivery,
                to_mails=to_mails,
                cc_mails=req.cc_mails,
                bcc_mails=req.bcc_mails,
                user_id=req.user_id,
                user_type=UserTypeEnum.ADMIN.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    @override
    async def send_multiple_mail_to_member(self, req: MailBatchSendBO) -> int:
        to_mails = req.to_mails
        if not to_mails and self.member_service:
            member_email = await self.member_service.get_member_user_email(req.user_id)
            if member_email:
                to_mails = [member_email]
        return await self.send_multiple_mail(
            MailBatchDispatchBO(
                require_delivery=req.require_delivery,
                to_mails=to_mails,
                cc_mails=req.cc_mails,
                bcc_mails=req.bcc_mails,
                user_id=req.user_id,
                user_type=UserTypeEnum.MEMBER.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    @override
    @transactional
    async def send_single_mail(self, req: MailDispatchBO) -> int:
        template = await self._validate_template(req.template_code)
        account = await self._validate_account(template.account_id)
        self._validate_mail(req.mail)
        self._validate_template_params(template, req.template_params)
        is_send = template.status == StatusEnum.ENABLE.code
        if req.require_delivery and not is_send:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)
        title = self.mail_template_service.format_mail_template_content(
            template.title, req.template_params
        )
        _, _, normalized_to, _, _ = SmtpMailClient.validate_message_headers(
            from_address=account.mail,
            display_name=template.nickname,
            to_emails=[req.mail],
            cc_emails=None,
            bcc_emails=None,
            subject=title,
        )
        normalized_mail = normalized_to[0]
        content = self.mail_template_service.format_mail_template_content(
            template.content, req.template_params
        )
        content = self.rich_text_policy.sanitize(content)
        log_params = req.template_params
        log_content = content
        if req.masked_params:
            log_params = {
                name: "******" if name in req.masked_params else value
                for name, value in req.template_params.items()
            }
            log_content = self.mail_template_service.format_mail_template_content(
                template.content, log_params
            )
            log_content = self.rich_text_policy.sanitize(log_content)
        send_log_id = await self.mail_log_service.create_mail_log(
            MailLogCreateBO(
                user_id=req.user_id,
                user_type=req.user_type,
                to_mail=normalized_mail,
                account=account,
                template=template,
                template_content=log_content,
                template_params=log_params,
                is_send=is_send,
            )
        )
        if is_send:
            message_id = uuid4().hex
            await self.mail_producer.send_mail_message(
                MailSendMessage(
                    message_id=message_id,
                    log_id=send_log_id,
                    to_mails=normalized_to,
                    account_id=account.id,
                    nickname=template.nickname,
                    title=title,
                    content=content,
                )
            )
        return send_log_id

    @override
    @transactional
    async def send_multiple_mail(self, req: MailBatchDispatchBO) -> int:
        template = await self._validate_template(req.template_code)
        account = await self._validate_account(template.account_id)
        return await self._send_multiple_mail(req, template, account)

    @override
    async def prepare_mail_from_account(
        self,
        template_code: str,
        account_id: int | None,
        template_params: dict[str, Any],
    ) -> PreparedMailDispatchBO:
        """预校验邮件模板与发件账号并渲染、净化正文，供批量推送复用。"""
        template = await self._validate_template(template_code)
        if template.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)
        account = await self._validate_account(account_id)
        self._validate_template_params(template, template_params)
        title = self.mail_template_service.format_mail_template_content(
            template.title, template_params
        )
        SmtpMailClient.validate_sender_and_subject(
            from_address=account.mail,
            display_name=template.nickname,
            subject=title,
        )
        content = self.mail_template_service.format_mail_template_content(
            template.content, template_params
        )
        content = self.rich_text_policy.sanitize(content)
        return PreparedMailDispatchBO(
            template=template,
            account=account,
            template_params=template_params,
            title=title,
            content=content,
        )

    @override
    @transactional
    async def send_prepared_multiple_mail(
        self, req: MailBatchDispatchBO, prepared: PreparedMailDispatchBO
    ) -> int:
        """复用已准备好的模板、账号与净化正文发送邮件并记录日志。"""
        self._validate_batch_mails(req)
        _, _, normalized_to, normalized_cc, normalized_bcc = (
            SmtpMailClient.validate_message_headers(
                from_address=prepared.account.mail,
                display_name=prepared.template.nickname,
                to_emails=req.to_mails,
                cc_emails=req.cc_mails,
                bcc_emails=req.bcc_mails,
                subject=prepared.title,
            )
        )
        normalized_req = req.model_copy(
            update={
                "to_mails": normalized_to,
                "cc_mails": normalized_cc,
                "bcc_mails": normalized_bcc,
            }
        )
        return await self._write_and_publish_multiple_mail(
            normalized_req,
            prepared.template,
            prepared.account,
            prepared.title,
            prepared.content,
            prepared.template_params,
            is_send=True,
        )

    @override
    @transactional
    async def send_multiple_mail_from_account(
        self, req: MailBatchDispatchBO, account_id: int | None
    ) -> int:
        template = await self._validate_template(req.template_code)
        if template.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)
        account = await self._validate_account(account_id)
        return await self._send_multiple_mail(req, template, account)

    async def _send_multiple_mail(
        self, req: MailBatchDispatchBO, template: MailTemplateDO, account: MailAccountDO
    ) -> int:
        self._validate_batch_mails(req)
        self._validate_template_params(template, req.template_params)
        is_send = template.status == StatusEnum.ENABLE.code
        if req.require_delivery and not is_send:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)
        title = self.mail_template_service.format_mail_template_content(
            template.title, req.template_params
        )
        _, _, normalized_to, normalized_cc, normalized_bcc = (
            SmtpMailClient.validate_message_headers(
                from_address=account.mail,
                display_name=template.nickname,
                to_emails=req.to_mails,
                cc_emails=req.cc_mails,
                bcc_emails=req.bcc_mails,
                subject=title,
            )
        )
        normalized_req = req.model_copy(
            update={
                "to_mails": normalized_to,
                "cc_mails": normalized_cc,
                "bcc_mails": normalized_bcc,
            }
        )
        content = self.mail_template_service.format_mail_template_content(
            template.content, req.template_params
        )
        content = self.rich_text_policy.sanitize(content)
        return await self._write_and_publish_multiple_mail(
            normalized_req, template, account, title, content, req.template_params, is_send=is_send
        )

    def _validate_batch_mails(self, req: MailBatchDispatchBO) -> None:
        """校验批量邮件的收件人、抄送与密送地址。"""
        if not req.to_mails:
            raise ServiceException(ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS)
        for mail in req.to_mails:
            self._validate_mail(mail)
        if req.cc_mails:
            for mail in req.cc_mails:
                self._validate_mail(mail)
        if req.bcc_mails:
            for mail in req.bcc_mails:
                self._validate_mail(mail)

    async def _write_and_publish_multiple_mail(
        self,
        req: MailBatchDispatchBO,
        template: MailTemplateDO,
        account: MailAccountDO,
        title: str,
        content: str,
        template_params: dict[str, Any],
        *,
        is_send: bool,
    ) -> int:
        """写入单条邮件发送日志并在允许发送时投递 MQ 消息。"""
        send_log_id = await self.mail_log_service.create_multiple_mail_log(
            MailBatchLogCreateBO(
                user_id=req.user_id,
                user_type=req.user_type,
                to_mails=req.to_mails,
                cc_mails=req.cc_mails,
                bcc_mails=req.bcc_mails,
                account=account,
                template=template,
                template_content=content,
                template_params=template_params,
                is_send=is_send,
            )
        )
        if is_send:
            message_id = uuid4().hex
            await self.mail_producer.send_mail_message(
                MailSendMessage(
                    message_id=message_id,
                    log_id=send_log_id,
                    to_mails=req.to_mails,
                    cc_mails=req.cc_mails,
                    bcc_mails=req.bcc_mails,
                    account_id=account.id,
                    nickname=template.nickname,
                    title=title,
                    content=content,
                )
            )
        return send_log_id

    async def _validate_template(self, template_code: str) -> MailTemplateDO:
        """校验邮件模板是否存在"""
        template = await self.mail_template_service.get_mail_template_by_code(template_code)
        if template is None:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_NOT_EXISTS)
        return template

    async def _validate_account(self, account_id: int | None) -> MailAccountDO:
        """校验邮箱账号是否存在"""
        if account_id is None:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)
        account = await self.mail_account_service.get_mail_account(account_id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)
        return account

    @staticmethod
    def _validate_mail(mail: str) -> None:
        """校验邮箱地址是否为空"""
        if not mail or not mail.strip():
            raise ServiceException(ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS)

    @staticmethod
    def _validate_template_params(
        template: MailTemplateDO, template_params: dict[str, Any]
    ) -> None:
        """校验模板参数是否完整"""
        for key in template.params:
            if template_params.get(key) is None:
                raise ServiceException(ErrorCodeConstants.MAIL_SEND_TEMPLATE_PARAM_MISS, key)

    @staticmethod
    def _build_mail_account(account: MailAccountDO, nickname: str | None) -> MailAccount:
        """构建 MailAccount 实例"""
        return MailAccount(
            from_address=account.mail,
            display_name=nickname,
            auth=True,
            user=account.username,
            password=account.password,
            host=account.host,
            port=account.port,
            ssl_enable=account.ssl_enable,
            starttls_enable=account.starttls_enable,
        )

    delivery: NotificationDeliveryService = Inject()

    async def do_send_mail(self, message: MailSendMessage) -> None:
        """提供邮件外发和回执映射，投递状态由共享服务管理。"""
        account = await self._validate_account(message.account_id)

        async def send_mail(on_request_started: DeliveryRequestStartedCallback) -> str | None:
            """调用 SMTP 客户端并沿用请求开始回调。"""
            return await SmtpMailClient.send_multiple(
                self._build_mail_account(account, message.nickname),
                message.to_mails,
                message.cc_mails,
                message.bcc_mails,
                message.title,
                message.content,
                True,
                on_request_started=on_request_started,
            )

        await self.delivery.execute(
            "mail",
            message.log_id,
            send=send_mail,
            result_values=lambda identifier: {
                "send_status": MailSendStatusEnum.SUCCESS.code,
                "send_message_id": identifier,
            },
        )
