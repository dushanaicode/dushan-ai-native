import asyncio
import json
from typing import Any

from tencentcloud.common import credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.sms.v20210111 import models, sms_client

from framework.common.exception import IllegalArgumentException
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.framework.sms.client.abstract_sms_client import AbstractSmsClient
from module_system.framework.sms.enums.sms_template_audit_status_enum import (
    SmsTemplateAuditStatusEnum,
)
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.model.sms_receive_resp_dto import SmsReceiveRespDTO
from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
from module_system.framework.sms.model.sms_template_resp_dto import SmsTemplateRespDTO
from module_system.framework.sms.sms_result_classifier import (
    classify_sms_receive_message,
    classify_sms_send_message,
    normalize_sms_api_code,
)


class TencentSmsClient(AbstractSmsClient):
    """
    腾讯云短信功能实现 - 使用官方SDK

    参考文档：https://cloud.tencent.com/document/product/382/55981
    配置要求：properties.api_key 格式为 "secretId sdkAppId"

    继承 AbstractSmsClient 自动获得并发控制（信号量）
    """

    HOST: str = "sms.tencentcloudapi.com"
    VERSION: str = "2021-01-11"
    REGION: str = "ap-beijing"
    API_CODE_SUCCESS: str = "Ok"
    CLIENT_NETWORK_ERROR_CODE: str = "ClientNetworkError"
    SERVER_NETWORK_ERROR_CODE: str = "ServerNetworkError"
    DEFINITE_SDK_ERROR_CODES: frozenset[str] = frozenset(
        {
            "ClientParamsError",
            "ClientError",
            "AuthFailure",
            "InvalidParameter",
            "InvalidParameterValue",
            "MissingParameter",
            "UnknownParameter",
            "UnauthorizedOperation",
            "UnsupportedOperation",
            "UnsupportedRegion",
            "UnsupportedProtocol",
            "ResourceNotFound",
            "ResourceUnavailable",
            "LimitExceeded",
            "RequestLimitExceeded",
            "InvalidParameterValue.IncorrectPhoneNumber",
            "FailedOperation.PhoneNumberInBlacklist",
        }
    )
    DEFINITE_CONNECTION_ERROR_MARKERS: tuple[str, ...] = (
        "ConnectTimeout",
        "Connection refused",
        "Failed to establish a new connection",
        "NameResolutionError",
        "getaddrinfo failed",
        "No route to host",
        "ProxyError",
        "CERTIFICATE_VERIFY_FAILED",
    )
    INTERNATIONAL_CHINA: int = 0
    RATE_LIMIT_MAX_REQUESTS: int = 200
    RATE_LIMIT_WINDOW_SECONDS: float = 1.0

    def __init__(self, properties: SmsChannelProperties):
        """初始化封装框架短信渠道客户端能力。"""
        super().__init__(properties)
        if not properties.api_secret:
            raise ValueError("api_secret 不能为空")
        self.validate_sdk_app_id(properties)

    @staticmethod
    def validate_sdk_app_id(properties: SmsChannelProperties) -> None:
        """校验框架短信相关数据。"""
        combine_key = properties.api_key.strip()
        if not combine_key:
            raise ValueError("api_key 不能为空")
        parts = combine_key.split(" ")
        if len(parts) != 2:
            raise ValueError("腾讯云短信 api_key 配置格式错误，请配置为 'secretId sdkAppId'")

    def get_sdk_app_id(self) -> str:
        """返回腾讯云短信应用编号。"""
        return self.properties.api_key.split(" ")[1]

    def get_api_key(self) -> str:
        """返回腾讯云短信接口密钥。"""
        return self.properties.api_key.split(" ")[0]

    async def send_sms(
        self,
        send_log_id: int,
        mobile: str,
        api_template_id: str,
        template_params: dict[str, Any],
        *,
        on_request_started: DeliveryRequestStartedCallback,
    ) -> SmsSendRespDTO:
        """使用腾讯云SDK发送短信，通过限流+信号量控制并发"""
        await self._acquire_rate_limit(context=f"send_sms, log_id: {send_log_id}")
        async with self._semaphore:
            try:
                cred = credential.Credential(self.get_api_key(), self.properties.api_secret)
                httpProfile = HttpProfile()
                httpProfile.endpoint = self.HOST
                clientProfile = ClientProfile()
                clientProfile.httpProfile = httpProfile
                client = sms_client.SmsClient(cred, self.REGION, clientProfile)
                req = models.SendSmsRequest()
                params = {
                    "PhoneNumberSet": [mobile],
                    "SmsSdkAppId": self.get_sdk_app_id(),
                    "SignName": self.properties.signature,
                    "TemplateId": api_template_id,
                    "TemplateParamSet": [str(value) for value in template_params.values()],
                    "SessionContext": str(send_log_id),
                }
                req.from_json_string(json.dumps(params))
                await on_request_started()
                resp = await asyncio.to_thread(client.SendSms, req)
                if (
                    not isinstance(resp, models.SendSmsResponse)
                    or not isinstance(resp.SendStatusSet, list)
                    or len(resp.SendStatusSet) != 1
                    or not isinstance(resp.SendStatusSet[0], models.SendStatus)
                ):
                    raise DeliveryUncertainFailure("腾讯云短信响应缺少唯一的发送状态")
                send_status = resp.SendStatusSet[0]
                code, accepted = self._classify_send_code(
                    send_status.Code, self.API_CODE_SUCCESS, self.DEFINITE_SDK_ERROR_CODES
                )
                return SmsSendRespDTO(
                    success=accepted,
                    serial_no=self._parse_send_serial_no(send_status.SerialNo),
                    api_request_id=resp.RequestId,
                    api_code=code,
                    api_msg=classify_sms_send_message(success=accepted, api_code=code),
                )
            except TencentCloudSDKException as err:
                if self._is_definite_sdk_failure(err):
                    raise DeliveryDefiniteFailure(
                        f"腾讯云短信明确拒绝请求（错误码：{err.get_code().strip()}）"
                    ) from err
                raise DeliveryUncertainFailure("腾讯云短信响应结果未知") from err

    @classmethod
    def _is_definite_sdk_failure(cls, error: TencentCloudSDKException) -> bool:
        """区分确认未受理的建连/客户端/业务拒绝与网关错误或发送后网络中断。"""
        raw_code = error.get_code()
        if not isinstance(raw_code, str) or not raw_code.strip():
            return False
        code = raw_code.strip()
        if code == cls.CLIENT_NETWORK_ERROR_CODE:
            raw_message = error.get_message()
            message = raw_message if isinstance(raw_message, str) else ""
            return any((marker in message for marker in cls.DEFINITE_CONNECTION_ERROR_MARKERS))
        if code == cls.SERVER_NETWORK_ERROR_CODE:
            return False
        if code == "InternalError" or code.startswith("InternalError."):
            return False
        return code in cls.DEFINITE_SDK_ERROR_CODES

    async def parse_sms_receive_status(self, text: str) -> list[SmsReceiveRespDTO]:
        """解析腾讯云短信回执状态，严格校验 report_status、user_receive_time 与 sid。"""
        data = self._parse_callback_json_items(text)
        result: list[SmsReceiveRespDTO] = []
        for item in data:
            raw_status = item.get("report_status")
            if not isinstance(raw_status, str) or raw_status.strip() not in ("SUCCESS", "FAIL"):
                raise IllegalArgumentException(msg="腾讯云短信回执缺少或非法的 report_status")
            receive_time = self._parse_callback_datetime(
                item["user_receive_time"] if "user_receive_time" in item else None,
                field_name="user_receive_time",
                formats=("%Y-%m-%d %H:%M:%S",),
            )
            raw_sid = item.get("sid")
            if not isinstance(raw_sid, str) or not raw_sid.strip():
                raise IllegalArgumentException(msg="腾讯云短信回执缺少或非法的 sid")
            raw_error_code = self._parse_optional_callback_str(
                item.get("errmsg"), field_name="errmsg"
            )
            self._parse_optional_callback_str(item.get("description"), field_name="description")
            normalized_error_code = normalize_sms_api_code(raw_error_code)
            delivered = raw_status.strip() == "SUCCESS"
            result.append(
                SmsReceiveRespDTO(
                    success=delivered,
                    error_code=normalized_error_code,
                    error_msg=classify_sms_receive_message(
                        success=delivered, error_code=normalized_error_code
                    ),
                    mobile=self._parse_optional_callback_str(
                        item.get("mobile"), field_name="mobile"
                    ),
                    receive_time=receive_time,
                    serial_no=raw_sid.strip(),
                    log_id=None,
                )
            )
        return result

    async def get_sms_template(self, api_template_id: str) -> SmsTemplateRespDTO:
        """查询短信模板(使用SDK实现)，通过限流+信号量控制并发"""
        await self._acquire_rate_limit(context=f"get_sms_template, template_id: {api_template_id}")
        async with self._semaphore:
            try:
                cred = credential.Credential(self.get_api_key(), self.properties.api_secret)
                httpProfile = HttpProfile()
                httpProfile.endpoint = self.HOST
                clientProfile = ClientProfile()
                clientProfile.httpProfile = httpProfile
                client = sms_client.SmsClient(cred, self.REGION, clientProfile)
                req = models.DescribeSmsTemplateListRequest()
                params = {
                    "International": self.INTERNATIONAL_CHINA,
                    "TemplateIdSet": [int(api_template_id)],
                }
                req.from_json_string(json.dumps(params))
                resp = await asyncio.to_thread(client.DescribeSmsTemplateList, req)
                if not resp.DescribeTemplateStatusSet or len(resp.DescribeTemplateStatusSet) == 0:
                    raise ValueError("未查询到模板状态")
                template_info = resp.DescribeTemplateStatusSet[0]
                return SmsTemplateRespDTO(
                    id=api_template_id,
                    content=template_info.TemplateContent,
                    audit_status=self.convert_sms_template_audit_status(template_info.StatusCode),
                    audit_reason=template_info.ReviewReply,
                )
            except TencentCloudSDKException as err:
                safe_code = normalize_sms_api_code(err.get_code())
                code_label = "UNKNOWN" if safe_code is None else safe_code
                raise ValueError(f"查询短信模板失败（错误码：{code_label}）") from err

    @staticmethod
    def convert_sms_template_audit_status(template_status: int) -> int:
        """转换模板审核状态"""
        if template_status == 1:
            return SmsTemplateAuditStatusEnum.CHECKING.code
        elif template_status == 0:
            return SmsTemplateAuditStatusEnum.SUCCESS.code
        elif template_status == -1:
            return SmsTemplateAuditStatusEnum.FAIL.code
        else:
            raise ValueError(f"未知审核状态({template_status})")
