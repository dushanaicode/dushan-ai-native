from __future__ import annotations

import re

from framework.common.exception import IllegalArgumentException

_SAFE_API_CODE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,62}$")
UNCLASSIFIED_API_CODE = "UNCLASSIFIED_CODE"

SMS_SEND_ACCEPTED_MSG = "短信厂商已受理"
SMS_SEND_REJECTED_MSG = "短信厂商明确拒绝"
SMS_SEND_RATE_LIMITED_MSG = "短信厂商限流拒绝"
SMS_SEND_INVALID_MOBILE_MSG = "短信手机号被厂商拒绝"
SMS_SEND_TEMPLATE_REJECTED_MSG = "短信模板或签名被厂商拒绝"
SMS_SEND_AUTH_REJECTED_MSG = "短信渠道鉴权或余额被厂商拒绝"

ALLOWED_SMS_SEND_MESSAGES: frozenset[str] = frozenset(
    {
        SMS_SEND_ACCEPTED_MSG,
        SMS_SEND_REJECTED_MSG,
        SMS_SEND_RATE_LIMITED_MSG,
        SMS_SEND_INVALID_MOBILE_MSG,
        SMS_SEND_TEMPLATE_REJECTED_MSG,
        SMS_SEND_AUTH_REJECTED_MSG,
    }
)

SMS_RECEIVE_DELIVERED_MSG = "短信已送达"
SMS_RECEIVE_FAILED_MSG = "短信送达失败"
SMS_RECEIVE_BLACKLIST_MSG = "短信送达失败：号码受限或黑名单"
SMS_RECEIVE_INVALID_NUMBER_MSG = "短信送达失败：空号停机或号码无效"
SMS_RECEIVE_CONTENT_REJECTED_MSG = "短信送达失败：内容或签名被运营商拦截"
SMS_RECEIVE_EXPIRED_MSG = "短信送达失败：投递超时或过期"
SMS_RECEIVE_CARRIER_ERROR_MSG = "短信送达失败：运营商网关拒收"

ALLOWED_SMS_RECEIVE_MESSAGES: frozenset[str] = frozenset(
    {
        SMS_RECEIVE_DELIVERED_MSG,
        SMS_RECEIVE_FAILED_MSG,
        SMS_RECEIVE_BLACKLIST_MSG,
        SMS_RECEIVE_INVALID_NUMBER_MSG,
        SMS_RECEIVE_CONTENT_REJECTED_MSG,
        SMS_RECEIVE_EXPIRED_MSG,
        SMS_RECEIVE_CARRIER_ERROR_MSG,
    }
)

_SEND_RATE_LIMIT_TOKENS: tuple[str, ...] = (
    "business_limit_control",
    "limitexceeded",
    "requestlimitexceeded",
    "http_429",
    "e200028",
    "e200029",
)
_SEND_MOBILE_TOKENS: tuple[str, ...] = (
    "mobile_number_illegal",
    "incorrectnumber",
    "incorrectphonenumber",
    "phonenumber",
    "e200015",
    "e200023",
)
_SEND_TEMPLATE_TOKENS: tuple[str, ...] = (
    "sms_template_illegal",
    "sms_signature_illegal",
    "templateincorrect",
    "signatureincorrect",
    "e200006",
    "e200007",
    "e200008",
)
_SEND_AUTH_TOKENS: tuple[str, ...] = (
    "authfailure",
    "invalidaccesskeyid",
    "signaturedoesnotmatch",
    "insufficientbalance",
    "amount_not_enough",
    "e000101",
    "e000102",
    "http_401",
    "http_403",
)

_RECEIVE_BLACKLIST_TOKENS: tuple[str, ...] = (
    "black",
    "reject",
    "unsub",
    "limit",
    "freq",
)
_RECEIVE_INVALID_NUMBER_TOKENS: tuple[str, ...] = (
    "empty",
    "invalid",
    "number",
    "shutdown",
    "suspend",
    "absent",
    "not_on_service",
)
_RECEIVE_CONTENT_TOKENS: tuple[str, ...] = (
    "content",
    "sign",
    "template",
    "keyword",
    "spam",
    "filter",
)
_RECEIVE_EXPIRED_TOKENS: tuple[str, ...] = ("expir", "timeout")
_RECEIVE_CARRIER_TOKENS: tuple[str, ...] = ("carrier", "gateway", "route", "undeliv", "fail", "err")


def normalize_sms_api_code(value: str | None) -> str | None:
    """约束厂商响应码为短 ASCII 码值，拒绝自由文本和控制字符进入日志或库表。"""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if _SAFE_API_CODE_PATTERN.match(stripped):
        return stripped
    return UNCLASSIFIED_API_CODE


def classify_sms_send_message(*, success: bool, api_code: str | None) -> str:
    """将短信发送结果映射为受控分类文本，禁止写入厂商自由文本。"""
    if success:
        return SMS_SEND_ACCEPTED_MSG
    normalized = normalize_sms_api_code(api_code)
    if normalized is None:
        return SMS_SEND_REJECTED_MSG
    lowered = normalized.lower()
    if any(token in lowered for token in _SEND_RATE_LIMIT_TOKENS):
        return SMS_SEND_RATE_LIMITED_MSG
    if any(token in lowered for token in _SEND_MOBILE_TOKENS):
        return SMS_SEND_INVALID_MOBILE_MSG
    if any(token in lowered for token in _SEND_TEMPLATE_TOKENS):
        return SMS_SEND_TEMPLATE_REJECTED_MSG
    if any(token in lowered for token in _SEND_AUTH_TOKENS):
        return SMS_SEND_AUTH_REJECTED_MSG
    return SMS_SEND_REJECTED_MSG


def classify_sms_receive_status(status: str) -> bool:
    """华为和七牛只按已确认的送达终态判定结果。"""
    if status == "DELIVRD":
        return True
    if status in ("UNDELIV", "EXPIRED", "DELETED", "REJECTD"):
        return False
    raise IllegalArgumentException(msg="短信回执状态无法确认送达结果")


def classify_sms_receive_message(*, success: bool, error_code: str | None) -> str:
    """将短信回执结果映射为受控允许值，禁止保留厂商回执自由文本。"""
    if success:
        return SMS_RECEIVE_DELIVERED_MSG
    normalized = normalize_sms_api_code(error_code)
    if normalized is None:
        return SMS_RECEIVE_FAILED_MSG
    lowered = normalized.lower()
    if any(token in lowered for token in _RECEIVE_BLACKLIST_TOKENS):
        return SMS_RECEIVE_BLACKLIST_MSG
    if any(token in lowered for token in _RECEIVE_INVALID_NUMBER_TOKENS):
        return SMS_RECEIVE_INVALID_NUMBER_MSG
    if any(token in lowered for token in _RECEIVE_CONTENT_TOKENS):
        return SMS_RECEIVE_CONTENT_REJECTED_MSG
    if any(token in lowered for token in _RECEIVE_EXPIRED_TOKENS):
        return SMS_RECEIVE_EXPIRED_MSG
    if any(token in lowered for token in _RECEIVE_CARRIER_TOKENS):
        return SMS_RECEIVE_CARRIER_ERROR_MSG
    return SMS_RECEIVE_FAILED_MSG
