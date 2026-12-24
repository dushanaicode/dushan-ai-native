from __future__ import annotations

import hashlib
import random
import string
import time
from typing import Any, override
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import ValidationError

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ErrorCode, IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_auth.public import (
    AuthClientProvider,
    AuthResult,
    AuthService,
)
from framework.starter_cache.public import CacheHandler
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
)
from framework.starter_web.public import (
    RequestContext,
)
from module_system.api.social.dto.social_wx_qrcode_req_dto import SocialWxQrcodeReqDTO
from module_system.api.social.dto.social_wxa_order_notify_confirm_receive_req_dto import (
    SocialWxaOrderNotifyConfirmReceiveReqDTO,
)
from module_system.api.social.dto.social_wxa_order_upload_shipping_info_req_dto import (
    SocialWxaOrderUploadShippingInfoReqDTO,
)
from module_system.api.social.dto.social_wxa_subscribe_message_send_req_dto import (
    SocialWxaSubscribeMessageSendReqDTO,
)
from module_system.controller.admin.auth.vo.auth.auth_social_provider_resp_vo import (
    AuthSocialProviderRespVO,
)
from module_system.controller.admin.social.vo.client.social_client_page_req_vo import (
    SocialClientPageReqVO,
)
from module_system.controller.admin.social.vo.client.social_client_save_req_vo import (
    SocialClientSaveReqVO,
)
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.social.social_client_do import SocialClientDO
from module_system.dal.mapper.social.social_client_mapper import SocialClientMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.framework.social.model.social_auth_config import SocialAuthConfig
from module_system.framework.social.model.social_callback_relay import SocialCallbackRelay
from module_system.framework.social.model.social_template_info import SocialTemplateInfo
from module_system.framework.social.model.social_wx_jsapi_signature import SocialWxJsapiSignature
from module_system.framework.social.model.social_wx_ma_phone_number_info import (
    SocialWxMaPhoneNumberInfo,
)
from module_system.framework.social.model.watermark import Watermark
from module_system.framework.social.security.social_auth_config_security import (
    SocialAuthConfigSecurity,
)
from module_system.service.social.social_client_service import SocialClientService


@service(interface=SocialClientService)
class SocialClientServiceImpl(SocialClientService):
    social_client_mapper: SocialClientMapper = Inject()
    cache_handler: CacheHandler = Inject()
    database: SessionProvider = Inject()
    CACHE_PREFIX_SOCIAL_CLIENT = "social_client"
    CACHE_TTL_SOCIAL_CLIENT = 3600
    WXA_CODE_ENV_VERSION = "release"
    WXA_SUBSCRIBE_MESSAGE_STATE = "formal"
    _TOKEN_TTL_SAFETY_MARGIN_SECONDS = 300
    _TOKEN_TTL_MIN_SECONDS = 1
    _TOKEN_TTL_MAX_SECONDS = 7200
    _ALLOWED_QRCODE_IMAGE_MEDIA_TYPES = frozenset(
        {"image/jpeg", "image/png", "image/gif", "image/webp"}
    )

    @staticmethod
    def _token_cache_keys(*client_ids: str | None) -> tuple[str, ...]:
        keys: list[str] = []
        for client_id in sorted({cid for cid in client_ids if cid}):
            keys.append(f"access_token:{client_id}")
            keys.append(f"jsapi_ticket:{client_id}")
        return tuple(keys)

    def _schedule_token_cache_invalidation(self, *client_ids: str | None) -> None:
        cache_keys = self._token_cache_keys(*client_ids)
        if not cache_keys:
            return
        self.database.after_commit(
            lambda: self.cache_handler.delete_many(
                SystemCacheKeyConstants.SOCIAL_CLIENT, cache_keys
            ),
            required=True,
            name="system-cache",
        )

    @staticmethod
    def _parse_wechat_json(
        response: httpx.Response, *, error_code: ErrorCode, operation: str
    ) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as error:
            raise ServiceException(error_code, f"{operation}响应不是有效的 JSON 对象") from error
        if not isinstance(payload, dict):
            raise ServiceException(error_code, f"{operation}响应体必须为 JSON 对象")
        return payload

    @staticmethod
    def _format_wechat_error(operation: str, payload: dict[str, Any]) -> str:
        errcode = payload["errcode"] if "errcode" in payload else None
        if type(errcode) is int:
            return f"{operation}失败（errcode={errcode}）"
        return f"{operation}响应缺少有效的 errcode"

    @classmethod
    def _require_wechat_ok(
        cls,
        payload: dict[str, Any],
        *,
        error_code: ErrorCode,
        operation: str,
        allow_absent_errcode: bool = False,
    ) -> None:
        if "errcode" not in payload:
            if allow_absent_errcode:
                return
            raise ServiceException(error_code, f"{operation}响应缺少 errcode")
        errcode = payload["errcode"]
        if type(errcode) is not int:
            raise ServiceException(error_code, f"{operation}响应 errcode 类型无效")
        if errcode != 0:
            raise ServiceException(error_code, cls._format_wechat_error(operation, payload))

    @staticmethod
    def _require_non_empty_str(
        mapping: dict[str, Any],
        key: str,
        *,
        error_code: ErrorCode,
        operation: str,
    ) -> str:
        if key not in mapping:
            raise ServiceException(error_code, f"{operation}响应缺少必有字段 {key}")
        value = mapping[key]
        if not isinstance(value, str) or not value.strip():
            raise ServiceException(error_code, f"{operation}响应字段 {key} 无效")
        return value

    @staticmethod
    def _require_int(
        mapping: dict[str, Any],
        key: str,
        *,
        error_code: ErrorCode,
        operation: str,
        positive: bool = False,
        non_negative: bool = False,
    ) -> int:
        if key not in mapping:
            raise ServiceException(error_code, f"{operation}响应缺少必有字段 {key}")
        value = mapping[key]
        if type(value) is not int:
            raise ServiceException(error_code, f"{operation}响应字段 {key} 类型无效")
        if positive and value <= 0:
            raise ServiceException(error_code, f"{operation}响应字段 {key} 必须为正整数")
        if non_negative and value < 0:
            raise ServiceException(error_code, f"{operation}响应字段 {key} 不能为负数")
        return value

    @classmethod
    def _resolve_upstream_ttl(
        cls, payload: dict[str, Any], *, error_code: ErrorCode, operation: str
    ) -> int:
        expires_in = cls._require_int(
            payload, "expires_in", error_code=error_code, operation=operation, positive=True
        )
        if expires_in > cls._TOKEN_TTL_SAFETY_MARGIN_SECONDS:
            ttl = expires_in - cls._TOKEN_TTL_SAFETY_MARGIN_SECONDS
        else:
            ttl = max(cls._TOKEN_TTL_MIN_SECONDS, expires_in // 2)
        return min(ttl, cls._TOKEN_TTL_MAX_SECONDS)

    async def _get_client_config(self, social_type: int, user_type: int) -> SocialClientDO:
        if SocialTypeEnum.get_by_code(social_type) is None:
            raise ServiceException(ErrorCodeConstants.SOCIAL_CLIENT_NOT_SUPPORTED, str(social_type))
        if UserTypeEnum.get_by_code(user_type) is None:
            raise ServiceException(ErrorCodeConstants.USER_TYPE_NOT_EXISTS)
        client_do = await self.social_client_mapper.select_by_social_type_and_user_type(
            social_type, user_type
        )
        if client_do is None:
            raise ServiceException(ErrorCodeConstants.SOCIAL_CLIENT_NOT_EXISTS)
        if client_do.status != StatusEnum.ENABLE.code:
            raise ServiceException(
                ErrorCodeConstants.SOCIAL_CLIENT_AUTH_FAILURE,
                "社交客户端已禁用",
                message_key="system.social.client_disabled",
            )
        if not client_do.client_id or not client_do.client_secret:
            raise ServiceException(
                ErrorCodeConstants.SOCIAL_CLIENT_AUTH_FAILURE,
                "社交客户端凭据配置不完整",
                message_key="system.social.client_incomplete",
            )
        return client_do

    @override
    @transactional
    async def create_wx_mp_jsapi_signature(
        self, user_type: int, url: str
    ) -> SocialWxJsapiSignature:
        client_config = await self._get_client_config(SocialTypeEnum.WECHAT_MP.code, user_type)
        jsapi_ticket = await self._get_jsapi_ticket(client_config)
        noncestr = "".join(random.choices(string.ascii_letters + string.digits, k=16))
        timestamp = int(time.time())
        signature_str = (
            f"jsapi_ticket={jsapi_ticket}&noncestr={noncestr}&timestamp={timestamp}&url={url}"
        )
        signature = hashlib.sha1(signature_str.encode("utf-8")).hexdigest()
        return SocialWxJsapiSignature(
            app_id=client_config.client_id,
            timestamp=timestamp,
            nonce_str=noncestr,
            signature=signature,
            url=url,
        )

    async def _get_jsapi_ticket(self, client_config: SocialClientDO) -> str:
        cache_key = f"jsapi_ticket:{client_config.client_id}"
        cached = await self.cache_handler.get(SystemCacheKeyConstants.SOCIAL_CLIENT, cache_key)
        if cached.hit and isinstance(cached.value, str) and cached.value:
            return cached.value
        snapshot = await self.cache_handler.capture_generation(
            SystemCacheKeyConstants.SOCIAL_CLIENT
        )
        access_token = await self._get_access_token(client_config)
        url = (
            "https://api.weixin.qq.com/cgi-bin/ticket/getticket"
            f"?access_token={access_token}&type=jsapi"
        )
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.get(url)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_WECHAT_MP_JS_SDK_SIGNATURE_ERROR
        operation = "获取公众号 JSAPI 票据"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(result, error_code=error_code, operation=operation)
        ticket = self._require_non_empty_str(
            result, "ticket", error_code=error_code, operation=operation
        )
        ttl_seconds = self._resolve_upstream_ttl(result, error_code=error_code, operation=operation)
        await self.cache_handler.publish_loaded_value(
            SystemCacheKeyConstants.SOCIAL_CLIENT,
            cache_key,
            ticket,
            snapshot,
            ttl_seconds=ttl_seconds,
        )
        return ticket

    async def _get_access_token(self, client_config: SocialClientDO) -> str:
        cache_key = f"access_token:{client_config.client_id}"
        cached = await self.cache_handler.get(SystemCacheKeyConstants.SOCIAL_CLIENT, cache_key)
        if cached.hit and isinstance(cached.value, str) and cached.value:
            return cached.value
        snapshot = await self.cache_handler.capture_generation(
            SystemCacheKeyConstants.SOCIAL_CLIENT
        )
        url = (
            "https://api.weixin.qq.com/cgi-bin/token"
            f"?grant_type=client_credential&appid={client_config.client_id}"
            f"&secret={client_config.client_secret}"
        )
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.get(url)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_AUTH_FAILURE
        operation = "获取微信访问令牌"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(
            result, error_code=error_code, operation=operation, allow_absent_errcode=True
        )
        access_token = self._require_non_empty_str(
            result, "access_token", error_code=error_code, operation=operation
        )
        ttl_seconds = self._resolve_upstream_ttl(result, error_code=error_code, operation=operation)
        await self.cache_handler.publish_loaded_value(
            SystemCacheKeyConstants.SOCIAL_CLIENT,
            cache_key,
            access_token,
            snapshot,
            ttl_seconds=ttl_seconds,
        )
        return access_token

    @override
    async def get_wx_ma_phone_number_info(
        self, user_type: int, phone_code: str
    ) -> SocialWxMaPhoneNumberInfo:
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, user_type
        )
        access_token = await self._get_access_token(client_config)
        url = (
            f"https://api.weixin.qq.com/wxa/business/getuserphonenumber?access_token={access_token}"
        )
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.post(url, json={"code": phone_code})
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_PHONE_CODE_ERROR
        operation = "获取小程序手机号"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(result, error_code=error_code, operation=operation)
        if "phone_info" not in result or not isinstance(result["phone_info"], dict):
            raise ServiceException(error_code, f"{operation}响应缺少有效的 phone_info 对象")
        phone_info = result["phone_info"]
        if "watermark" not in phone_info or not isinstance(phone_info["watermark"], dict):
            raise ServiceException(error_code, f"{operation}响应缺少有效的 watermark 对象")
        watermark_data = phone_info["watermark"]
        watermark = Watermark(
            timestamp=self._require_int(
                watermark_data,
                "timestamp",
                error_code=error_code,
                operation=operation,
                positive=True,
            ),
            appid=self._require_non_empty_str(
                watermark_data, "appid", error_code=error_code, operation=operation
            ),
        )
        return SocialWxMaPhoneNumberInfo(
            phone_number=self._require_non_empty_str(
                phone_info, "phoneNumber", error_code=error_code, operation=operation
            ),
            pure_phone_number=self._require_non_empty_str(
                phone_info, "purePhoneNumber", error_code=error_code, operation=operation
            ),
            country_code=self._require_non_empty_str(
                phone_info, "countryCode", error_code=error_code, operation=operation
            ),
            watermark=watermark,
        )

    @override
    async def get_wxa_qrcode(self, req_vo: SocialWxQrcodeReqDTO) -> bytes:
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, req_vo.user_type
        )
        access_token = await self._get_access_token(client_config)
        data = {
            "scene": req_vo.scene,
            "page": req_vo.path,
            "check_path": req_vo.check_path,
            "env_version": self.WXA_CODE_ENV_VERSION,
            "width": req_vo.width,
            "auto_color": req_vo.auto_color,
            "is_hyaline": req_vo.hyaline,
        }
        url = f"https://api.weixin.qq.com/wxa/getwxacodeunlimit?access_token={access_token}"
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.post(url, json=data)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_QRCODE_ERROR
        operation = "获取小程序码"
        raw_content_type = response.headers.get("content-type")
        if raw_content_type is None:
            raise ServiceException(error_code, f"{operation}响应缺少 Content-Type")
        media_type = raw_content_type.split(";", 1)[0].strip().lower()
        if media_type == "application/json":
            result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
            raise ServiceException(error_code, self._format_wechat_error(operation, result))
        if media_type not in self._ALLOWED_QRCODE_IMAGE_MEDIA_TYPES:
            raise ServiceException(error_code, f"{operation}响应媒体类型不受支持")
        if not response.content:
            raise ServiceException(error_code, f"{operation}响应图片内容为空")
        return response.content

    @override
    async def get_subscribe_template_list(self, user_type: int) -> list[SocialTemplateInfo]:
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, user_type
        )
        access_token = await self._get_access_token(client_config)
        url = f"https://api.weixin.qq.com/wxaapi/newtmpl/gettemplate?access_token={access_token}"
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.get(url)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_SUBSCRIBE_TEMPLATE_ERROR
        operation = "获取小程序订阅模板"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(result, error_code=error_code, operation=operation)
        if "data" not in result or not isinstance(result["data"], list):
            raise ServiceException(error_code, f"{operation}响应缺少有效的 data 列表")
        templates: list[SocialTemplateInfo] = []
        for item in result["data"]:
            if not isinstance(item, dict):
                raise ServiceException(error_code, f"{operation}响应模板项必须为对象")
            example: str | None = None
            if "example" in item and item["example"] is not None:
                if not isinstance(item["example"], str):
                    raise ServiceException(error_code, f"{operation}响应字段 example 类型无效")
                example = item["example"]
            templates.append(
                SocialTemplateInfo(
                    pri_tmpl_id=self._require_non_empty_str(
                        item, "priTmplId", error_code=error_code, operation=operation
                    ),
                    title=self._require_non_empty_str(
                        item, "title", error_code=error_code, operation=operation
                    ),
                    content=self._require_non_empty_str(
                        item, "content", error_code=error_code, operation=operation
                    ),
                    example=example,
                    type=self._require_int(
                        item, "type", error_code=error_code, operation=operation, non_negative=True
                    ),
                )
            )
        return templates

    @override
    async def send_subscribe_message(
        self, req_dto: SocialWxaSubscribeMessageSendReqDTO, template_id: str, openid: str
    ) -> None:
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, req_dto.user_type
        )
        access_token = await self._get_access_token(client_config)
        message_data = {}
        if req_dto.messages:
            for key, value in req_dto.messages.items():
                message_data[key] = {"value": value}
        data = {
            "touser": openid,
            "template_id": template_id,
            "page": req_dto.page,
            "miniprogram_state": self.WXA_SUBSCRIBE_MESSAGE_STATE,
            "lang": "zh_CN",
            "data": message_data,
        }
        url = (
            f"https://api.weixin.qq.com/cgi-bin/message/subscribe/send?access_token={access_token}"
        )
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.post(url, json=data)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_SUBSCRIBE_MESSAGE_ERROR
        operation = "发送小程序订阅消息"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        if "errcode" not in result or type(result["errcode"]) is not int:
            raise ServiceException(error_code, f"{operation}响应缺少有效的 errcode")
        errcode = result["errcode"]
        if errcode == 0:
            return
        if errcode == 43101:
            raise ServiceException(
                error_code,
                "用户拒绝接收该订阅消息（errcode=43101）",
                context={"retryable": False, "upstream_errcode": 43101},
            )
        if errcode == 47003:
            raise ServiceException(
                error_code,
                "模板已被禁用或下线（errcode=47003）",
                context={"retryable": False, "upstream_errcode": 47003},
            )
        if errcode == 41030:
            raise ServiceException(
                error_code,
                "跳转的小程序页面路径无效（errcode=41030）",
                context={"retryable": False, "upstream_errcode": 41030},
            )
        raise ServiceException(error_code, self._format_wechat_error(operation, result))

    @override
    async def upload_wxa_order_shipping_info(
        self, user_type: int, req_dto: SocialWxaOrderUploadShippingInfoReqDTO
    ) -> None:
        shipping_list = self._build_wxa_shipping_list(req_dto)
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, user_type
        )
        access_token = await self._get_access_token(client_config)
        data = {
            "order_key": {"order_number_type": 2, "transaction_id": req_dto.transaction_id},
            "logistics_type": req_dto.logistics_type,
            "delivery_mode": 1,
            "shipping_list": shipping_list,
            "payer": {"openid": req_dto.openid},
            "receiver_contact": req_dto.receiver_contact,
            "item_desc": req_dto.item_desc,
        }
        url = f"https://api.weixin.qq.com/wxa/sec/order/upload_shipping_info?access_token={access_token}"
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.post(url, json=data)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_ORDER_SHIPPING_ERROR
        operation = "上传小程序订单发货信息"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(result, error_code=error_code, operation=operation)

    @override
    async def notify_wxa_order_confirm_receive(
        self, user_type: int, req_dto: SocialWxaOrderNotifyConfirmReceiveReqDTO
    ) -> None:
        client_config = await self._get_client_config(
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code, user_type
        )
        access_token = await self._get_access_token(client_config)
        data = {
            "transaction_id": req_dto.transaction_id,
            "received_time": int(req_dto.received_time.timestamp()),
        }
        url = f"https://api.weixin.qq.com/wxa/sec/order/notify_confirm_receive?access_token={access_token}"
        async with httpx.AsyncClient(timeout=30) as session:
            response = await session.post(url, json=data)
            response.raise_for_status()
        error_code = ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_ORDER_CONFIRM_RECEIVE_ERROR
        operation = "通知小程序订单确认收货"
        result = self._parse_wechat_json(response, error_code=error_code, operation=operation)
        self._require_wechat_ok(result, error_code=error_code, operation=operation)

    @staticmethod
    def _build_wxa_shipping_list(
        req_dto: SocialWxaOrderUploadShippingInfoReqDTO,
    ) -> list[dict[str, str]]:
        has_logistics_no = req_dto.logistics_no is not None
        has_express_company = req_dto.express_company is not None
        if has_logistics_no != has_express_company:
            raise IllegalArgumentException(msg="物流单号与物流公司编号必须成对提供")
        if has_logistics_no and has_express_company:
            logistics_no = req_dto.logistics_no.strip()
            express_company = req_dto.express_company.strip()
            if not logistics_no or not express_company:
                raise IllegalArgumentException(msg="物流单号与物流公司编号不能为空白")
            return [{"tracking_no": logistics_no, "express_company": express_company}]
        if req_dto.logistics_type == SocialWxaOrderUploadShippingInfoReqDTO.LOGISTICS_TYPE_EXPRESS:
            raise IllegalArgumentException(msg="实体物流模式必须成对提供物流单号与物流公司编号")
        return []

    async def _validate_social_client_exists(self, client_id: int) -> SocialClientDO:
        client = await self.social_client_mapper.select_by_id(client_id)
        if not client:
            raise ServiceException(ErrorCodeConstants.SOCIAL_CLIENT_NOT_EXISTS)
        return client

    async def _validate_social_client_unique(
        self, client_id: int | None, user_type: int, social_type: int
    ) -> None:
        social_type_enum = SocialTypeEnum.get_by_code(social_type)
        if social_type_enum is None:
            raise ServiceException(ErrorCodeConstants.SOCIAL_CLIENT_NOT_SUPPORTED, str(social_type))
        client = await self.social_client_mapper.select_by_social_type_and_user_type(
            social_type, user_type
        )
        if client is None:
            return
        if client_id is None or client.id != client_id:
            raise ServiceException(ErrorCodeConstants.SOCIAL_CLIENT_UNIQUE, social_type_enum.label)

    @staticmethod
    def _validate_auth_config(value: dict) -> None:
        """保存前校验认证配置的结构和凭据取值，只回报字段名，不回显字段值。

        创建与更新走同一入口，凭据为空的提示也归一到业务错误码，不再以原始 ValueError 变成 500。
        """
        try:
            SocialAuthConfig.model_validate(value)
        except ValidationError as error:
            fields = ", ".join(
                ".".join(str(part) for part in item["loc"]) for item in error.errors()
            )
            raise ServiceException(
                ErrorCodeConstants.SOCIAL_CLIENT_AUTH_CONFIG_INVALID, fields
            ) from error
        blank_fields = SocialAuthConfigSecurity.find_blank_secret_field_paths(value)
        if blank_fields:
            raise ServiceException(
                ErrorCodeConstants.SOCIAL_CLIENT_AUTH_CONFIG_INVALID,
                ", ".join(blank_fields),
            )

    @override
    @transactional
    async def create_social_client(self, create_req_vo: SocialClientSaveReqVO) -> int:
        if create_req_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增社交客户端不能指定编号", message_key="system.social.create_id"
            )
        await self._validate_social_client_unique(
            None, create_req_vo.user_type, create_req_vo.social_type
        )
        if create_req_vo.auth_config is not None:
            self._validate_auth_config(create_req_vo.auth_config)
        client_do = SocialClientDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "name",
                    "social_type",
                    "user_type",
                    "client_id",
                    "client_secret",
                    "agent_id",
                    "auth_config",
                    "status",
                }
            )
        )
        inserted_client = await self.social_client_mapper.insert(client_do)
        return inserted_client.id

    @override
    @transactional
    async def update_social_client(self, update_req_vo: SocialClientSaveReqVO) -> None:
        existing = await self._validate_social_client_exists(update_req_vo.id)
        await self._validate_social_client_unique(
            update_req_vo.id, update_req_vo.user_type, update_req_vo.social_type
        )
        values = update_req_vo.to_write_dict(
            fields={
                "id",
                "name",
                "social_type",
                "user_type",
                "client_id",
                "client_secret",
                "agent_id",
                "auth_config",
                "status",
            }
        )
        if update_req_vo.client_secret is None:
            values.pop("client_secret", None)
        if "auth_config" in values:
            # 校验最终入库的配置：合并会补回管理端看不到的凭据，提交值单独校验会误判缺失。
            values["auth_config"] = SocialAuthConfigSecurity.merge_preserved_auth_config_secrets(
                existing.auth_config, values["auth_config"]
            )
            self._validate_auth_config(values["auth_config"])
        self._schedule_token_cache_invalidation(existing.client_id, update_req_vo.client_id)
        update_obj = SocialClientDO(**values)
        await self.social_client_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_status(self, client_id: int, status: int) -> None:
        """更新社交客户端状态"""
        existing = await self._validate_social_client_exists(client_id)
        self._schedule_token_cache_invalidation(existing.client_id)
        update_obj = SocialClientDO(id=client_id, status=status)
        await self.social_client_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_social_client(self, client_id: int) -> None:
        existing = await self._validate_social_client_exists(client_id)
        self._schedule_token_cache_invalidation(existing.client_id)
        await self.social_client_mapper.delete_by_id(client_id)

    @override
    @transactional
    async def delete_social_client_batch(self, ids: list[int]) -> int:
        if not ids:
            return 0
        existing_clients = [
            await self._validate_social_client_exists(client_id) for client_id in ids
        ]
        self._schedule_token_cache_invalidation(*(client.client_id for client in existing_clients))
        return await self.social_client_mapper.delete_by_ids(ids)

    @override
    async def get_social_client(self, client_id: int) -> SocialClientDO | None:
        return await self.social_client_mapper.select_by_id(client_id)

    @override
    async def get_social_client_page(
        self, page_req_vo: SocialClientPageReqVO
    ) -> PageResult[SocialClientDO]:
        return await self.social_client_mapper.select_page(page_req_vo)

    @override
    async def get_enabled_social_clients(self) -> list[SocialClientDO]:
        return await self.social_client_mapper.select_list_by_status()

    @override
    def get_provider_types(self) -> list[AuthSocialProviderRespVO]:
        return [
            AuthSocialProviderRespVO(
                type=entry.code,
                name=entry.display_name,
                source=entry.auth_source,
                mode=self.auth.registry.capability(entry.auth_source).mode,
                code_parameter=self.auth.callback_parameter(entry.auth_source),
            )
            for entry in SocialTypeEnum
        ]

    @override
    async def get_login_providers(
        self, user_type: int = UserTypeEnum.ADMIN.code
    ) -> list[AuthSocialProviderRespVO]:
        """只公开对应用户类型已启用的浏览器渠道，不返回客户端凭据。"""
        if not self.auth.settings.enabled:
            return []
        clients = await self.get_enabled_social_clients()
        types = {item.type: item for item in self.get_provider_types()}
        return [
            types[client.social_type].model_copy(update={"name": client.name})
            for client in sorted(clients, key=lambda row: row.social_type)
            if client.user_type == user_type
            and types[client.social_type].mode == "browser"
            and SocialAuthConfig.model_validate(client.auth_config).redirect_uri
        ]

    @override
    async def get_social_client_by_type(
        self, social_type: int, user_type: int | None
    ) -> SocialClientDO | None:
        return await self.social_client_mapper.select_by_social_type_and_user_type(
            social_type, user_type
        )

    auth: AuthService = Inject()
    settings: SecuritySettings = Inject()
    clients: AuthClientProvider = Inject()

    def _application_id(self, user_type: int) -> str:
        if user_type == UserTypeEnum.MEMBER.code:
            suffix = "member"
        elif user_type == UserTypeEnum.ADMIN.code:
            suffix = "admin"
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return f"{self.settings.application_id}-{suffix}"

    @staticmethod
    def _social_binding_cookie_name(user_type: int) -> str:
        if user_type == UserTypeEnum.MEMBER.code:
            return "member_social_binding"
        if user_type == UserTypeEnum.ADMIN.code:
            return "system_social_binding"
        raise SecurityException(SecurityErrorCodes.INVALID)

    def _get_source_type(self, social_type):
        return SocialTypeEnum.from_code(social_type).auth_source

    @override
    async def get_authorize_url(
        self,
        social_type,
        user_type,
        redirect_uri,
        *,
        binding,
        callback_path: str = "/admin-api/system/auth/social-callback",
    ):
        application = self._application_id(user_type)
        source = self._get_source_type(social_type)
        client = await self.clients.get_client(application, source)
        if client is None:
            raise SecurityException(SecurityErrorCodes.INVALID)
        row = await self.get_social_client_by_type(social_type, user_type)
        config = SocialAuthConfig.model_validate(row.auth_config)
        expected_redirect = (
            config.frontend_redirect_uri
            if config.frontend_redirect_uri is not None
            else client.redirect_uri
        )
        if redirect_uri != expected_redirect:
            raise SecurityException(SecurityErrorCodes.INVALID)
        if (
            config.frontend_redirect_uri is not None
            and urlsplit(client.redirect_uri).path != callback_path
        ):
            raise SecurityException(
                SecurityErrorCodes.CONFIGURATION,
                detail="表单回调须配置后端social-callback地址",
                message_key="system.social.callback_required",
            )
        authorization = await self.auth.begin(application, source, binding=binding)
        if config.frontend_redirect_uri is not None:
            await self.cache_handler.set(
                SystemCacheKeyConstants.SOCIAL_CALLBACK_RELAY,
                hashlib.sha256(authorization.state.encode()).hexdigest(),
                SocialCallbackRelay(
                    redirect_uri=redirect_uri, code_parameter=self.auth.callback_parameter(source)
                ).model_dump(),
                ttl_seconds=authorization.expires_in,
            )
        return authorization

    @override
    async def relay_callback(self, parameters: list[tuple[str, str]]) -> str:
        """转交厂商回调（GET 查询参数或 form_post）；此处不认证，最终仍校验浏览器 Cookie 与一次性 state。"""
        states = [value for key, value in parameters if key == "state"]
        if len(states) != 1:
            raise SecurityException(SecurityErrorCodes.INVALID)
        (state,) = states
        if len(state) != 64:
            raise SecurityException(SecurityErrorCodes.INVALID)
        key = hashlib.sha256(state.encode()).hexdigest()
        cached = await self.cache_handler.get(SystemCacheKeyConstants.SOCIAL_CALLBACK_RELAY, key)
        if not cached.hit:
            raise SecurityException(SecurityErrorCodes.INVALID)
        relay = SocialCallbackRelay.model_validate(cached.value)
        forwarded = [
            (name, value)
            for name, value in parameters
            if name in {"state", "error", relay.code_parameter}
        ]
        if len({name for name, _ in forwarded}) != len(forwarded) or len(forwarded) != 2:
            raise SecurityException(SecurityErrorCodes.INVALID)
        if await self.cache_handler.delete(SystemCacheKeyConstants.SOCIAL_CALLBACK_RELAY, key) == 0:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return relay.redirect_uri + "?" + urlencode(forwarded)

    @override
    async def get_auth_user(self, social_type, user_type, code, state) -> AuthResult:
        cookie_name = self._social_binding_cookie_name(user_type)
        binding = RequestContext.current().connection.cookies.get(cookie_name)
        if binding is None:
            raise SecurityException(SecurityErrorCodes.INVALID)
        source = self._get_source_type(social_type)
        # 授权码参数名随渠道不同：支付宝是 auth_code，钉钉 V2 是 authCode，按渠道原样回传。
        return await self.auth.complete(
            self._application_id(user_type),
            source,
            [(self.auth.callback_parameter(source), code), ("state", state)],
            binding=binding,
        )
