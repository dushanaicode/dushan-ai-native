import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any

import httpx

from framework.common.exception import IllegalArgumentException
from module_system.framework.notification.delivery.delivery_attempt import (
    DeliveryRequestStartedCallback,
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
    classify_sms_receive_status,
    classify_sms_send_message,
    normalize_sms_api_code,
)


class QiniuSmsClient(AbstractSmsClient):
    """
    七牛云短信客户端

    继承 AbstractSmsClient 自动获得连接池复用、并发控制、重试机制。
    """

    HOST: str = "sms.qiniuapi.com"
    RATE_LIMIT_MAX_REQUESTS: int = 200
    RATE_LIMIT_WINDOW_SECONDS: float = 1.0

    def __init__(self, properties: SmsChannelProperties):
        """初始化封装框架短信渠道客户端能力。"""
        super().__init__(properties)
        if not properties.api_key:
            raise ValueError("api_key (AccessKey) 不能为空")
        if not properties.api_secret:
            raise ValueError("api_secret (SecretKey) 不能为空")

    def _build_qiniu_string_to_sign(
        self,
        method: str,
        path: str,
        host_value: str,
        content_type_value: str | None,
        qiniu_date_header_value: str | None,
        body_for_sign: str,
    ) -> str:
        parts = [method.upper(), " ", path, "\nHost: ", host_value]
        if content_type_value:
            parts.extend(["\nContent-Type: ", content_type_value])
        if qiniu_date_header_value:
            parts.extend(["\nX-Qiniu-Date: ", qiniu_date_header_value])
        parts.append("\n\n")
        if (
            body_for_sign
            and content_type_value
            and (
                "application/json" in content_type_value.lower()
                or "application/x-www-form-urlencoded" in content_type_value.lower()
            )
        ):
            parts.append(body_for_sign)
        return "".join(parts)

    def _calculate_qiniu_signature(self, string_to_sign: str) -> str:
        """计算七牛云短信请求签名。"""
        hmac_digest = hmac.new(
            self.properties.api_secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha1
        ).digest()
        signature_urlsafe_b64_bytes = base64.urlsafe_b64encode(hmac_digest)
        signature_urlsafe_b64_str = signature_urlsafe_b64_bytes.decode("utf-8").rstrip("=")
        return signature_urlsafe_b64_str

    def get_authorization_header(
        self,
        method: str,
        path: str,
        content_type_value: str | None,
        qiniu_date_header_value: str | None,
        body_json_str: str,
    ) -> str:
        """生成七牛云短信 Authorization 请求头。"""
        string_to_sign = self._build_qiniu_string_to_sign(
            method, path, self.HOST, content_type_value, qiniu_date_header_value, body_json_str
        )
        url_safe_b64_signature = self._calculate_qiniu_signature(string_to_sign)
        return f"Qiniu {self.properties.api_key}:{url_safe_b64_signature}"

    async def request(
        self,
        http_method: str,
        body_dict: dict[str, Any] | None,
        path: str,
        *,
        on_request_started: DeliveryRequestStartedCallback | None = None,
    ) -> dict[str, Any]:
        """通过 execute_with_retry 发起七牛 API 请求。"""
        url, headers, body_json_str = self._build_request_context(http_method, body_dict, path)

        async def do_request():
            """发起当前短信渠道的 HTTP 请求。"""
            return await self._execute_request(http_method, url, headers, body_json_str)

        try:
            response = await self.execute_with_retry(
                do_request, context=f"path={path}", on_request_started=on_request_started
            )
            if on_request_started is not None:
                self.raise_for_definite_http_failure(response)
                return self._parse_send_response(response.text)
            response.raise_for_status()
            return json.loads(response.text)
        except httpx.HTTPStatusError as http_err:
            return self._build_http_error_payload(http_err)
        except json.JSONDecodeError as json_err:
            raise ValueError("API响应成功但不是有效的JSON") from json_err

    def _build_request_context(
        self, http_method: str, body_dict: dict[str, Any] | None, path: str
    ) -> tuple[str, dict[str, str], str]:
        """构建七牛云请求地址、请求头和正文。"""
        now_utc = datetime.now(timezone.utc)
        qiniu_date_header_value = now_utc.strftime("%Y%m%dT%H%M%SZ")
        body_json_str_for_send = ""
        content_type_header_value = ""
        if http_method.upper() == "POST" and body_dict:
            content_type_header_value = "application/json"
            body_json_str_for_send = json.dumps(body_dict, sort_keys=True, separators=(",", ":"))
        authorization = self.get_authorization_header(
            method=http_method,
            path=path,
            content_type_value=content_type_header_value,
            qiniu_date_header_value=qiniu_date_header_value,
            body_json_str=body_json_str_for_send,
        )
        final_headers = {
            "Host": self.HOST,
            "Authorization": authorization,
            "X-Qiniu-Date": qiniu_date_header_value,
        }
        if content_type_header_value:
            final_headers["Content-Type"] = content_type_header_value
        return (f"https://{self.HOST}{path}", final_headers, body_json_str_for_send)

    async def _execute_request(
        self, http_method: str, url: str, headers: dict[str, str], body_json_str: str
    ):
        """按 HTTP 方法执行七牛云短信请求。"""
        if http_method.upper() == "POST":
            return await self.http_client.post(
                url, headers=headers, content=body_json_str.encode("utf-8")
            )
        if http_method.upper() == "GET":
            return await self.http_client.get(url, headers=headers)
        raise NotImplementedError(f"HTTP method {http_method} not implemented.")

    @staticmethod
    def _build_http_error_payload(http_err: httpx.HTTPStatusError) -> dict[str, Any]:
        """将七牛云 HTTP 错误响应转换为有界安全摘要字典，避免透传原始响应正文。"""
        status_code = http_err.response.status_code
        default_error = f"HTTP_{status_code}"
        default_message = f"HTTP {status_code} 上游服务请求失败"
        try:
            parsed = json.loads(http_err.response.text)
        except json.JSONDecodeError:
            return {
                "error": default_error,
                "message": f"HTTP {status_code} 上游返回非 JSON 错误响应",
                "_http_status_code_": status_code,
            }
        if not isinstance(parsed, dict):
            return {
                "error": default_error,
                "message": default_message,
                "_http_status_code_": status_code,
            }
        raw_error = parsed.get("error")
        normalized_error = normalize_sms_api_code(str(raw_error)) if raw_error is not None else None
        error_code = default_error if normalized_error is None else normalized_error
        payload: dict[str, Any] = {
            "error": error_code,
            "message": default_message,
            "_http_status_code_": status_code,
        }
        if "request_id" in parsed and parsed["request_id"] is not None:
            payload["request_id"] = str(parsed["request_id"]).strip()[:128]
        return payload

    async def send_sms(
        self,
        send_log_id: int,
        mobile: str,
        api_template_id: str,
        template_params: dict[str, Any],
        *,
        on_request_started: DeliveryRequestStartedCallback,
    ) -> SmsSendRespDTO:
        """发送框架短信相关消息。"""
        path = "/v1/message/single"
        validated_template_params = {k: str(v) for k, v in template_params.items()}
        body_payload: dict[str, Any] = {
            "template_id": api_template_id,
            "mobile": mobile,
            "parameters": validated_template_params,
        }
        if self.properties.signature:
            body_payload["signature_id"] = self.properties.signature
        if send_log_id:
            body_payload["seq"] = str(send_log_id)
        raw_response = await self.request(
            "POST", body_payload, path, on_request_started=on_request_started
        )
        if not isinstance(raw_response, dict):
            raise DeliveryUncertainFailure("短信上游响应结构无效")
        if "error" in raw_response:
            error = raw_response["error"]
            if not isinstance(error, str) or "message_id" in raw_response:
                raise DeliveryUncertainFailure("七牛云短信错误响应无效")
            code = error.strip()
            if code != "bad_param":
                raise DeliveryUncertainFailure("七牛云短信响应无法确认拒绝")
            return SmsSendRespDTO(
                success=False,
                api_code=code,
                api_request_id=raw_response.get("request_id"),
                api_msg=classify_sms_send_message(success=False, api_code=code),
            )
        message_id = self._parse_send_serial_no(raw_response.get("message_id"))
        if message_id is None:
            raise DeliveryUncertainFailure("七牛云短信响应缺少有效的 message_id")
        return SmsSendRespDTO(
            success=True,
            serial_no=message_id,
            api_request_id=raw_response.get("request_id"),
            api_code="SUCCESS",
            api_msg=classify_sms_send_message(success=True, api_code="SUCCESS"),
        )

    async def get_sms_template(self, api_template_id: str) -> SmsTemplateRespDTO | None:
        """查询七牛云短信模板详情。"""
        path = f"/v1/template/{api_template_id}"
        response = await self.request("GET", None, path)
        if response.get("_http_status_code_") == 404:
            return None
        if response.get("error"):
            safe_code = normalize_sms_api_code(str(response.get("error")))
            raise RuntimeError(f"查询七牛模板失败 (Code: {safe_code})")
        raw_id = response.get("id")
        raw_template = response.get("template")
        return SmsTemplateRespDTO(
            id=None if raw_id is None else str(raw_id),
            content=None if raw_template is None else str(raw_template),
            audit_status=self.convert_sms_template_audit_status(response.get("audit_status")),
            audit_reason=response.get("reject_reason"),
        )

    @staticmethod
    def convert_sms_template_audit_status(qiniu_template_status: str | None) -> int:
        """转换七牛云短信模板审核状态，未知或缺失状态直接报协议错误。"""
        if not isinstance(qiniu_template_status, str) or not qiniu_template_status.strip():
            raise ValueError("七牛云短信模板响应缺少有效的 audit_status")
        status_str = qiniu_template_status.strip().lower()
        if status_str == "passed":
            return SmsTemplateAuditStatusEnum.SUCCESS.code
        if status_str == "reviewing":
            return SmsTemplateAuditStatusEnum.CHECKING.code
        if status_str == "rejected":
            return SmsTemplateAuditStatusEnum.FAIL.code
        raise ValueError(f"未知的七牛云短信模板审核状态：{qiniu_template_status}")

    async def parse_sms_receive_status(self, text: str) -> list[SmsReceiveRespDTO]:
        """解析七牛云短信回执载荷，非法 JSON、空批次或缺失必填字段立即拒绝。"""
        items_to_parse = self._parse_callback_json_items(text, allow_single_object=True)
        result_dtos: list[SmsReceiveRespDTO] = []
        for item in items_to_parse:
            raw_status = item.get("status")
            if not isinstance(raw_status, str) or not raw_status.isascii():
                raise IllegalArgumentException(msg="七牛云短信回执缺少或非法的 status")
            status_qiniu = raw_status.strip()
            delivered = classify_sms_receive_status(status_qiniu.upper())
            receive_time_obj = self._parse_callback_datetime(
                item["report_time"] if "report_time" in item else None,
                field_name="report_time",
                formats=("%Y-%m-%d %H:%M:%S",),
            )
            log_id_val = self._parse_callback_log_id(
                item["user_data"] if "user_data" in item else None,
                field_name="user_data",
            )
            error_code_qiniu = item.get("err_code")
            if error_code_qiniu is not None and (
                isinstance(error_code_qiniu, bool) or not isinstance(error_code_qiniu, (str, int))
            ):
                raise IllegalArgumentException(msg="短信回执 err_code 必须为字符串或整数")
            error_code = (
                str(error_code_qiniu)
                if error_code_qiniu is not None and str(error_code_qiniu) != ""
                else status_qiniu
            )
            self._parse_optional_callback_str(item.get("description"), field_name="description")
            normalized_error_code = normalize_sms_api_code(error_code)
            result_dtos.append(
                SmsReceiveRespDTO(
                    success=delivered,
                    error_code=normalized_error_code,
                    error_msg=classify_sms_receive_message(
                        success=delivered, error_code=normalized_error_code
                    ),
                    mobile=self._parse_optional_callback_str(
                        item.get("mobile"), field_name="mobile"
                    ),
                    receive_time=receive_time_obj,
                    serial_no=self._parse_optional_callback_str(
                        item.get("message_id"), field_name="message_id"
                    ),
                    log_id=log_id_val,
                )
            )
        return result_dtos
