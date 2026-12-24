import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, quote

from framework.common.exception import IllegalArgumentException
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.framework.sms.client.abstract_sms_client import AbstractSmsClient
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.model.sms_receive_resp_dto import SmsReceiveRespDTO
from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
from module_system.framework.sms.model.sms_template_resp_dto import SmsTemplateRespDTO
from module_system.framework.sms.sms_result_classifier import (
    classify_sms_receive_message,
    classify_sms_receive_status,
    classify_sms_send_message,
    normalize_sms_api_code,
)


class HuaweiSmsClient(AbstractSmsClient):
    """
    华为短信客户端的实现类
    """

    URL = "https://smsapi.cn-north-4.myhuaweicloud.com:443/sms/batchSendSms/v1"
    HOST = "smsapi.cn-north-4.myhuaweicloud.com:443"
    SIGNED_HEADERS = "content-type;host;x-sdk-date"
    RESPONSE_CODE_SUCCESS = "000000"
    SEND_REJECTION_CODES = frozenset(
        {
            "E000101",
            "E000102",
            "E000510",
            "E200006",
            "E200007",
            "E200008",
            "E200015",
            "E200023",
            "E200028",
            "E200029",
        }
    )
    RATE_LIMIT_MAX_REQUESTS: int = 200
    RATE_LIMIT_WINDOW_SECONDS: float = 1.0

    def __init__(self, properties: SmsChannelProperties):
        """初始化封装框架短信渠道客户端能力。"""
        super().__init__(properties)
        if not properties.api_key:
            raise ValueError("api_key 不能为空")
        if not properties.api_secret:
            raise ValueError("api_secret 不能为空")
        self.validate_sender(properties)

    @staticmethod
    def validate_sender(properties: SmsChannelProperties) -> None:
        """校验 api_key 配置格式为 "accessKeyId sender" """
        combine_key = properties.api_key.strip()
        if not combine_key:
            raise ValueError("api_key 不能为空")
        parts = combine_key.split(" ")
        if len(parts) != 2:
            raise ValueError("华为云短信 api_key 配置格式错误，请配置为 'accessKeyId sender'")

    def get_access_key(self) -> str:
        """返回华为云短信访问密钥。"""
        return self.properties.api_key.split(" ")[0]

    def get_sender(self) -> str:
        """返回华为云短信发送方标识。"""
        return self.properties.api_key.split(" ")[1]

    @staticmethod
    def percent_code(s: str) -> str:
        """按华为云签名规则进行百分号编码。"""
        encoded = quote(s, safe="")
        return encoded.replace("+", "%20").replace("*", "%2A").replace("%7E", "~")

    @staticmethod
    def append_to_body(body: list[str], key: str, value: str) -> None:
        """将华为云签名参数追加到请求体。"""
        if value:
            body.append(f"{key}{quote(value, encoding='utf-8')}")

    async def send_sms(
        self,
        send_log_id: int,
        mobile: str,
        api_template_id: str,
        template_params: dict[str, Any],
        *,
        on_request_started: DeliveryRequestStartedCallback,
    ) -> SmsSendRespDTO:
        """发送短信"""
        body_parts = []
        HuaweiSmsClient.append_to_body(body_parts, "from=", self.get_sender())
        HuaweiSmsClient.append_to_body(body_parts, "&to=", mobile)
        HuaweiSmsClient.append_to_body(body_parts, "&templateId=", api_template_id)
        param_values_for_huawei = [str(value) for value in template_params.values()]
        template_paras_json_array = json.dumps(param_values_for_huawei, ensure_ascii=False)
        HuaweiSmsClient.append_to_body(body_parts, "&templateParas=", template_paras_json_array)
        callback_url = (
            self.properties.callback_url if self.properties.callback_url is not None else ""
        )
        HuaweiSmsClient.append_to_body(body_parts, "&statusCallback=", callback_url)
        HuaweiSmsClient.append_to_body(body_parts, "&extend=", str(send_log_id))
        request_body = "".join(body_parts)
        response = await self.request(
            "/sms/batchSendSms/v1/", "POST", request_body, on_request_started=on_request_started
        )
        if not isinstance(response, dict) or "code" not in response:
            raise DeliveryUncertainFailure("短信上游响应缺少状态码")
        code, accepted = self._classify_send_code(
            response["code"], self.RESPONSE_CODE_SUCCESS, self.SEND_REJECTION_CODES
        )
        serial_no = None
        results = response.get("result")
        if accepted or results is not None:
            # 每个请求只提交一个号码，批次成功仍须核实该号码的受理状态。
            if (
                not isinstance(results, list)
                or len(results) != 1
                or not isinstance(results[0], dict)
            ):
                raise DeliveryUncertainFailure("华为云短信响应缺少唯一的发送结果")
            item = results[0]
            code, item_accepted = self._classify_send_code(
                item.get("status"), self.RESPONSE_CODE_SUCCESS, self.SEND_REJECTION_CODES
            )
            if item_accepted and not accepted:
                raise DeliveryUncertainFailure("华为云短信批次拒绝与单条受理结果冲突")
            accepted = item_accepted
            serial_no = self._parse_send_serial_no(item.get("smsMsgId"))
        return SmsSendRespDTO(
            success=accepted,
            serial_no=serial_no,
            api_code=code,
            api_msg=classify_sms_send_message(success=accepted, api_code=code),
        )

    async def request(
        self,
        uri: str,
        method: str,
        request_body: str,
        *,
        on_request_started: DeliveryRequestStartedCallback | None = None,
    ) -> dict[str, Any]:
        """
        请求华为云短信 API：
          - 构造签名 + Authorization Header
          - 通过 execute_with_retry 发送（自动并发控制 + 重试）
        """
        headers: dict[str, str] = {"Content-Type": "application/x-www-form-urlencoded"}
        sdk_date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers["X-Sdk-Date"] = sdk_date
        headers["host"] = HuaweiSmsClient.HOST
        canonical_headers = f"content-type:application/x-www-form-urlencoded\nhost:{HuaweiSmsClient.HOST}\nx-sdk-date:{sdk_date}\n"
        canonical_query_string = ""
        canonical_request = (
            method
            + "\n"
            + uri
            + "\n"
            + canonical_query_string
            + "\n"
            + canonical_headers
            + "\n"
            + HuaweiSmsClient.SIGNED_HEADERS
            + "\n"
            + hashlib.sha256(request_body.encode("utf-8")).hexdigest()
        )
        hashed_canonical_request = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
        string_to_sign = "SDK-HMAC-SHA256" + "\n" + sdk_date + "\n" + hashed_canonical_request
        signature = hmac.new(
            self.properties.api_secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        headers["Authorization"] = (
            f"SDK-HMAC-SHA256 Access={self.get_access_key()}, SignedHeaders={HuaweiSmsClient.SIGNED_HEADERS}, Signature={signature}"
        )

        async def do_request():
            """发起当前短信渠道的 HTTP 请求。"""
            return await self.http_client.post(
                HuaweiSmsClient.URL, headers=headers, content=request_body
            )

        response = await self.execute_with_retry(
            do_request, context=f"uri={uri}", on_request_started=on_request_started
        )
        self.raise_for_definite_http_failure(response)
        return self._parse_send_response(response.text)

    async def parse_sms_receive_status(self, text: str) -> list[SmsReceiveRespDTO]:
        """解析华为云短信回执状态，缺失或畸形核心字段直接报载荷错误。"""
        parsed = parse_qs(text, keep_blank_values=True)
        if not parsed:
            raise IllegalArgumentException(msg="华为云短信回执载荷不能为空")
        if any(len(parsed[key]) != 1 for key in ("extend", "smsMsgId", "status") if key in parsed):
            raise IllegalArgumentException(msg="华为云短信回执标识或状态重复")
        params = {k: v[0] for k, v in parsed.items() if v[0] != ""}
        if "status" not in params or not params["status"].isascii():
            raise IllegalArgumentException(msg="华为云短信回执缺少或非法的 status")
        status_code = params["status"].strip()
        delivered = classify_sms_receive_status(status_code)
        receive_time = self._parse_callback_datetime(
            params["updateTime"] if "updateTime" in params else None,
            field_name="updateTime",
        )
        log_id = self._parse_callback_log_id(
            params["extend"] if "extend" in params else None,
            field_name="extend",
        )
        normalized_status_code = normalize_sms_api_code(status_code)
        return [
            SmsReceiveRespDTO(
                success=delivered,
                error_code=normalized_status_code,
                error_msg=classify_sms_receive_message(
                    success=delivered, error_code=normalized_status_code
                ),
                mobile=params.get("to"),
                receive_time=receive_time,
                serial_no=params.get("smsMsgId"),
                log_id=log_id,
            )
        ]

    async def get_sms_template(self, api_template_id: str) -> SmsTemplateRespDTO | None:
        """华为云短信接口不提供在线模板审核状态查询，显式报告未实现。"""
        raise NotImplementedError("华为云短信通道不具备在线模板审核查询能力")
