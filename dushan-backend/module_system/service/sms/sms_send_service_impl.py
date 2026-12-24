from __future__ import annotations

from typing import Any, override
from uuid import uuid4

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.validator import Mobile
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_cancelled import DeliveryCancelled
from module_system.framework.sms.enums.sms_channel_enum import SmsChannelEnum
from module_system.framework.sms.factory.sms_client_factory import SmsClientFactory
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
from module_system.framework.sms.sms_debug_channel_policy import is_verification_template
from module_system.framework.sms.sms_result_classifier import (
    classify_sms_receive_message,
    classify_sms_send_message,
    normalize_sms_api_code,
)
from module_system.mq.message.sms.sms_send_message import SmsSendMessage
from module_system.mq.producer.sms.sms_producer_protocol import SmsProducerProtocol
from module_system.service.member.member_service import MemberService
from module_system.service.notification.notification_delivery_service import (
    NotificationDeliveryService,
)
from module_system.service.sms.bo.prepared_sms_dispatch_bo import PreparedSmsDispatchBO
from module_system.service.sms.bo.sms_dispatch_bo import SmsDispatchBO
from module_system.service.sms.bo.sms_log_create_bo import SmsLogCreateBO
from module_system.service.sms.bo.sms_receive_result_bo import SmsReceiveResultBO
from module_system.service.sms.bo.sms_send_bo import SmsSendBO
from module_system.service.sms.sms_channel_service import SmsChannelService
from module_system.service.sms.sms_log_service import SmsLogService
from module_system.service.sms.sms_send_service import SmsSendService
from module_system.service.sms.sms_template_service import SmsTemplateService
from module_system.service.user.admin_user_service import AdminUserService


@service(interface=SmsSendService)
class SmsSendServiceImpl(SmsSendService):
    admin_user_service: AdminUserService = Inject()
    sms_channel_service: SmsChannelService = Inject()
    sms_template_service: SmsTemplateService = Inject()
    sms_log_service: SmsLogService = Inject()
    sms_client_factory: SmsClientFactory = Inject()
    sms_producer: SmsProducerProtocol = Inject()
    environment: ApplicationEnvironmentEnum = Inject()

    def _validate_debug_channel_delivery(
        self,
        channel: SmsChannelDO,
        template: SmsTemplateDO,
        *,
        masked_params: tuple[str, ...] = (),
    ) -> None:
        """发送前隔离调试渠道：禁止发送验证码或敏感参数，并禁止非开发环境使用调试渠道。"""
        if not SmsChannelEnum.is_debug_channel(channel.code):
            return
        if masked_params or is_verification_template(template.type, template.code):
            raise ServiceException(
                GlobalErrorCodeConstants.ERROR_CONFIGURATION,
                msg="调试短信渠道禁止发送验证码或敏感参数短信",
                message_key="system.sms_send.debug_sensitive",
            )
        if self.environment is not ApplicationEnvironmentEnum.DEVELOPMENT:
            raise ServiceException(
                GlobalErrorCodeConstants.ERROR_CONFIGURATION,
                msg="非开发环境禁止通过调试短信渠道发送短信",
                message_key="system.sms_send.debug_environment",
            )

    @override
    async def prepare_sms_delivery(
        self, template_code: str, template_params: dict[str, Any]
    ) -> PreparedSmsDispatchBO:
        """预校验短信模板与渠道均处于启用状态并格式化内容，供批量推送复用。"""
        template = await self._validate_sms_template(template_code)
        if template.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.SMS_TEMPLATE_DISABLED)
        sms_channel = await self._validate_sms_channel(template.channel_id)
        if sms_channel.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_DISABLE)
        self._validate_debug_channel_delivery(sms_channel, template)
        validated_params = self._build_template_params(template, template_params)
        content = self.sms_template_service.format_sms_template_content(
            template.content, template_params
        )
        return PreparedSmsDispatchBO(
            template=template,
            channel=sms_channel,
            template_params=validated_params,
            content=content,
        )

    @override
    @transactional
    async def send_prepared_single_sms(
        self,
        mobile: str,
        user_id: int | None,
        user_type: int,
        prepared: PreparedSmsDispatchBO,
    ) -> int:
        """复用已准备好的短信模板、渠道与正文发送单条短信并写入日志。"""
        validated_mobile = self._validate_mobile(mobile)
        send_log_id = await self.sms_log_service.create_sms_log(
            SmsLogCreateBO(
                mobile=validated_mobile,
                user_id=user_id,
                user_type=user_type,
                is_send=True,
                template=prepared.template,
                template_content=prepared.content,
                template_params=prepared.template_params,
            )
        )
        message_id = uuid4().hex
        await self.sms_producer.send_sms_message(
            SmsSendMessage(
                message_id=message_id,
                log_id=send_log_id,
                mobile=validated_mobile,
                channel_id=prepared.channel.id,
                api_template_id=prepared.template.api_template_id,
                template_params=prepared.template_params,
            )
        )
        return send_log_id

    @override
    async def send_single_sms_to_admin(self, req: SmsSendBO) -> int:
        mobile = req.mobile
        if not mobile:
            user = await self._get_user(req.user_id)
            if user is not None:
                mobile = user.mobile
        return await self.send_single_sms(
            SmsDispatchBO(
                require_delivery=req.require_delivery,
                mobile=mobile,
                user_id=req.user_id,
                user_type=UserTypeEnum.ADMIN.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    @override
    @transactional
    async def send_single_sms(self, req: SmsDispatchBO) -> int:
        mobile = req.mobile
        template = await self._validate_sms_template(req.template_code)
        sms_channel = await self._validate_sms_channel(template.channel_id)
        mobile = self._validate_mobile(mobile)
        new_template_params = self._build_template_params(template, req.template_params)
        self._validate_debug_channel_delivery(
            sms_channel, template, masked_params=req.masked_params
        )
        is_send = (
            template.status == StatusEnum.ENABLE.code
            and sms_channel.status == StatusEnum.ENABLE.code
        )
        if req.require_delivery and not is_send:
            if sms_channel.status != StatusEnum.ENABLE.code:
                raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_DISABLE)
            raise ServiceException(ErrorCodeConstants.SMS_TEMPLATE_DISABLED)
        content_params = req.template_params
        log_params = new_template_params
        if req.masked_params:
            content_params = {
                name: "******" if name in req.masked_params else value
                for name, value in req.template_params.items()
            }
            log_params = {name: content_params[name] for name in new_template_params}
        content = self.sms_template_service.format_sms_template_content(
            template.content, content_params
        )
        send_log_id = await self.sms_log_service.create_sms_log(
            SmsLogCreateBO(
                mobile=mobile,
                user_id=req.user_id,
                user_type=req.user_type,
                is_send=is_send,
                template=template,
                template_content=content,
                template_params=log_params,
            )
        )
        if is_send:
            message_id = uuid4().hex
            await self.sms_producer.send_sms_message(
                SmsSendMessage(
                    message_id=message_id,
                    log_id=send_log_id,
                    mobile=mobile,
                    channel_id=template.channel_id,
                    api_template_id=template.api_template_id,
                    template_params=new_template_params,
                )
            )
        return send_log_id

    async def _validate_sms_channel(self, channel_id: int) -> SmsChannelDO:
        channel = await self.sms_channel_service.get_sms_channel(channel_id)
        if channel is None:
            raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_NOT_EXISTS)
        return channel

    async def _validate_sms_template(self, template_code: str) -> SmsTemplateDO:
        template: SmsTemplateDO = await self.sms_template_service.get_sms_template_by_code(
            template_code
        )
        if template is None:
            raise ServiceException(ErrorCodeConstants.SMS_SEND_TEMPLATE_NOT_EXISTS)
        return template

    def _build_template_params(
        self, template: SmsTemplateDO, template_params: dict[str, Any]
    ) -> dict[str, Any]:
        if not template.params:
            return template_params
        validated_params: dict[str, Any] = {}
        for key in template.params:
            if key not in template_params:
                raise ServiceException(ErrorCodeConstants.SMS_SEND_MOBILE_TEMPLATE_PARAM_MISS, key)
            validated_params[key] = template_params[key]
        return validated_params

    async def _get_user(self, id: int) -> AdminUserDO | None:
        return await self.admin_user_service.get_user(id)

    delivery: NotificationDeliveryService = Inject()
    members: MemberService = Inject()

    async def do_send_sms(self, message: SmsSendMessage) -> None:
        """提供短信外发和厂商结果映射，投递状态由共享服务管理。"""
        channel_do = await self._validate_sms_channel(message.channel_id)

        async def send_sms(on_request_started: DeliveryRequestStartedCallback) -> SmsSendRespDTO:
            """拒绝已停用或违规调试渠道，并调用客户端的请求开始回调。"""
            if channel_do.status != StatusEnum.ENABLE.code:
                raise DeliveryCancelled("短信渠道已停用")
            if SmsChannelEnum.is_debug_channel(channel_do.code):
                if self.environment is not ApplicationEnvironmentEnum.DEVELOPMENT:
                    raise DeliveryCancelled("非开发环境禁止通过调试短信渠道发送短信")
                sms_log = await self.sms_log_service.get_sms_log(message.log_id)
                if (
                    sms_log is None
                    or is_verification_template(sms_log.template_type, sms_log.template_code)
                    or "******" in sms_log.template_params.values()
                ):
                    raise DeliveryCancelled("调试短信渠道禁止发送验证码或敏感参数短信")
            channel = self.sms_client_factory.create_or_update_sms_client(
                SmsChannelProperties.model_validate(channel_do)
            )
            return await channel.send_sms(
                message.log_id,
                message.mobile,
                message.api_template_id,
                message.template_params,
                on_request_started=on_request_started,
            )

        await self.delivery.execute(
            "sms",
            message.log_id,
            send=send_sms,
            result_values=lambda result: {
                "send_status": SmsSendStatusEnum.SUCCESS.code
                if result.success
                else SmsSendStatusEnum.FAILURE.code,
                "api_send_code": normalize_sms_api_code(result.api_code),
                "api_send_msg": classify_sms_send_message(
                    success=result.success, api_code=result.api_code
                ),
                "api_request_id": result.api_request_id,
                "api_serial_no": result.serial_no,
            },
        )

    async def send_single_sms_to_member(self, req: SmsSendBO):
        mobile = req.mobile
        if not mobile:
            mobile = await self.members.get_member_user_mobile(req.user_id)
        return await self.send_single_sms(
            SmsDispatchBO(
                require_delivery=req.require_delivery,
                mobile=mobile,
                user_id=req.user_id,
                user_type=UserTypeEnum.MEMBER.code,
                template_code=req.template_code,
                template_params=req.template_params,
            )
        )

    def _validate_mobile(self, mobile):
        if not mobile:
            raise ServiceException(ErrorCodeConstants.SMS_SEND_MOBILE_NOT_EXISTS)
        return Mobile.require_mobile("mobile", mobile)

    async def receive_sms_status(self, channel_id: int, text: str):
        channel = await self._validate_sms_channel(channel_id)
        client = self.sms_client_factory.create_or_update_sms_client(
            SmsChannelProperties.model_validate(channel)
        )
        parsed_results = await client.parse_sms_receive_status(text)
        if not parsed_results:
            raise IllegalArgumentException(msg="短信回执载荷不能为空")
        receipts = [
            SmsReceiveResultBO(
                id=result.log_id,
                api_serial_no=result.serial_no,
                channel_id=channel_id,
                success=result.success,
                receive_time=result.receive_time,
                api_receive_code=normalize_sms_api_code(result.error_code),
                api_receive_msg=classify_sms_receive_message(
                    success=result.success, error_code=result.error_code
                ),
            )
            for result in parsed_results
        ]
        for receipt in receipts:
            await self.sms_log_service.update_sms_receive_result(receipt)
