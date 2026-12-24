from fastapi import APIRouter, Depends, Request

from framework.common.exception import IllegalArgumentException
from framework.starter_di.public import DiDependency
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.service.sms.sms_send_service import SmsSendService

sms_callback_controller = APIRouter(prefix="/sms/callback", tags=["System - 短信回调管理"])


class SmsCallbackController:
    @staticmethod
    @sms_callback_controller.post("", summary="短信通道回执")
    @RoutePolicy.public(context=PublicContextConstants.SMS_CALLBACK)
    @AccessLogPolicy(enabled=False)
    async def receive_sms_status(
        request: Request,
        sms_send_service: SmsSendService = Depends(DiDependency(SmsSendService)),
    ) -> Result[bool]:
        raw_body = await request.body()
        try:
            text = raw_body.decode("utf-8")
        except UnicodeDecodeError as error:
            raise IllegalArgumentException(msg="短信回执请求体不是有效的 UTF-8 文本") from error
        if not text.strip():
            raise IllegalArgumentException(msg="短信回执请求体不能为空")
        await sms_send_service.receive_sms_status(request.state.sms_callback_channel_id, text)
        return Result.success(True)
