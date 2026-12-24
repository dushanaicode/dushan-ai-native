from __future__ import annotations

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
    SmsChannelSaveReqVO,
)
from module_system.controller.admin.sms.vo.template.sms_template_save_req_vo import (
    SmsTemplateSaveReqVO,
)
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.definitions.enums.sms.sms_template_type_enum import SmsTemplateTypeEnum
from module_system.framework.notification.delivery.delivery_attempt import DeliveryAttempt
from module_system.framework.sms.client.providers.debug_ding_talk_sms_client import (
    DebugDingTalkSmsClient,
)
from module_system.framework.sms.factory.sms_client_factory_impl import SmsClientFactoryImpl
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
from module_system.framework.sms.model.sms_template_resp_dto import SmsTemplateRespDTO
from module_system.mq.message.sms.sms_send_message import SmsSendMessage
from module_system.service.notification.notification_delivery_service_impl import (
    NotificationDeliveryServiceImpl,
)
from module_system.service.sms.bo.sms_dispatch_bo import SmsDispatchBO
from module_system.service.sms.sms_channel_service_impl import SmsChannelServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl
from module_system.service.sms.sms_template_service_impl import SmsTemplateServiceImpl

pytestmark = pytest.mark.unit


def _debug_channel(*, channel_id: int = 99, status: int = StatusEnum.ENABLE.code) -> SmsChannelDO:
    return SmsChannelDO(
        id=channel_id,
        signature="调试签名",
        code="DEBUG_DING_TALK",
        status=status,
        api_key="debug-token-key",
        api_secret="debug-secret-value",
        callback_url=None,
    )


def _template(
    *,
    template_type: int = SmsTemplateTypeEnum.VERIFICATION_CODE.code,
    code: str = "admin-sms-login",
    channel_id: int = 99,
    channel_code: str = "DEBUG_DING_TALK",
    status: int = StatusEnum.ENABLE.code,
) -> SmsTemplateDO:
    return SmsTemplateDO(
        id=200,
        type=template_type,
        builtin=2,
        status=status,
        code=code,
        name="短信模板",
        content="内容 {code}",
        params=["code"],
        api_template_id="API_TPL_1",
        channel_id=channel_id,
        channel_code=channel_code,
    )


@pytest.mark.parametrize(
    "environment",
    [
        ApplicationEnvironmentEnum.TEST,
        ApplicationEnvironmentEnum.STAGING,
        ApplicationEnvironmentEnum.PRODUCTION,
    ],
)
async def test_channel_service_blocks_debug_channel_create_and_enable_outside_development(
    environment,
):
    """非开发环境禁止创建或启用调试短信渠道，但允许停用存量调试渠道。"""
    service = SmsChannelServiceImpl()
    service.environment = environment
    existing = _debug_channel(channel_id=10, status=StatusEnum.DISABLE.code)
    service.sms_channel_mapper = SimpleNamespace(
        insert=AsyncMock(),
        select_by_id=AsyncMock(return_value=existing),
        update_by_id=AsyncMock(),
    )
    service.sms_template_mapper = SimpleNamespace(
        exists_verification_template_by_channel_id=AsyncMock(return_value=False),
    )

    create_vo = SmsChannelSaveReqVO.model_validate(
        {
            "signature": "调试渠道",
            "code": "DEBUG_DING_TALK",
            "status": StatusEnum.DISABLE.code,
            "apiKey": "key",
            "apiSecret": "secret",
        }
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.create_sms_channel)(service, create_vo)
    service.sms_channel_mapper.insert.assert_not_awaited()

    enable_vo = SmsChannelSaveReqVO.model_validate(
        {
            "id": "10",
            "signature": "调试渠道",
            "code": "DEBUG_DING_TALK",
            "status": StatusEnum.ENABLE.code,
        }
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_sms_channel)(service, enable_vo)
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_status)(service, 10, StatusEnum.ENABLE.code)
    service.sms_channel_mapper.update_by_id.assert_not_awaited()

    await unwrap(service.update_status)(service, 10, StatusEnum.DISABLE.code)
    service.sms_channel_mapper.update_by_id.assert_awaited_once()


async def test_channel_service_blocks_enabling_debug_channel_with_bound_verification_template():
    """即便在开发环境，已绑定验证码模板的调试渠道也禁止启用。"""
    service = SmsChannelServiceImpl()
    service.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    existing = _debug_channel(channel_id=11, status=StatusEnum.DISABLE.code)
    service.sms_channel_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=existing),
        update_by_id=AsyncMock(),
    )
    service.sms_template_mapper = SimpleNamespace(
        exists_verification_template_by_channel_id=AsyncMock(return_value=True),
    )

    enable_vo = SmsChannelSaveReqVO.model_validate(
        {
            "id": "11",
            "signature": "调试渠道",
            "code": "DEBUG_DING_TALK",
            "status": StatusEnum.ENABLE.code,
        }
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_sms_channel)(service, enable_vo)
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_status)(service, 11, StatusEnum.ENABLE.code)
    service.sms_channel_mapper.update_by_id.assert_not_awaited()


@pytest.mark.parametrize(
    "template_type, template_code",
    [
        (SmsTemplateTypeEnum.VERIFICATION_CODE.code, "custom-verify-code"),
        (SmsTemplateTypeEnum.NOTICE.code, SmsSceneEnum.ADMIN_MEMBER_LOGIN.template_code),
        (SmsTemplateTypeEnum.NOTICE.code, "ADMIN-SMS-LOGIN"),
        (SmsTemplateTypeEnum.NOTICE.code, "  User-Reset-Password  "),
        (SmsTemplateTypeEnum.NOTICE.code, SmsSceneEnum.MEMBER_RESET_PASSWORD.template_code),
    ],
)
@pytest.mark.parametrize(
    "environment",
    [ApplicationEnvironmentEnum.DEVELOPMENT, ApplicationEnvironmentEnum.PRODUCTION],
)
async def test_template_service_blocks_verification_templates_on_debug_channel_in_all_envs(
    template_type, template_code, environment
):
    """任何环境（含开发环境）均禁止将验证码类型或验证码场景模板绑定到调试渠道。"""
    service = SmsTemplateServiceImpl()
    service.environment = environment
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=_debug_channel())
    )
    service.sms_client_factory = SimpleNamespace(create_or_update_sms_client=Mock())
    existing = _template(
        template_type=template_type,
        code=template_code,
        status=StatusEnum.DISABLE.code,
    )
    service.sms_template_mapper = SimpleNamespace(
        select_by_code=AsyncMock(return_value=None),
        select_by_id=AsyncMock(return_value=existing),
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
    )

    create_vo = SmsTemplateSaveReqVO.model_validate(
        {
            "type": template_type,
            "status": StatusEnum.ENABLE.code,
            "code": template_code,
            "name": "验证模板",
            "content": "验证码 {code}",
            "apiTemplateId": "API_VERIFY",
            "channelId": "99",
        }
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.create_sms_template)(service, create_vo)

    update_vo = SmsTemplateSaveReqVO.model_validate(
        {
            "id": "200",
            "type": template_type,
            "status": StatusEnum.ENABLE.code,
            "code": template_code,
            "name": "验证模板",
            "content": "验证码 {code}",
            "apiTemplateId": "API_VERIFY",
            "channelId": "99",
        }
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_sms_template)(service, update_vo)

    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_status)(service, 200, StatusEnum.ENABLE.code)

    service.sms_client_factory.create_or_update_sms_client.assert_not_called()
    service.sms_template_mapper.insert.assert_not_awaited()
    service.sms_template_mapper.update_by_id.assert_not_awaited()


async def test_template_service_blocks_notice_template_on_debug_channel_outside_dev_and_allows_in_dev():
    """非开发环境禁止调试渠道配置普通通知模板；开发环境允许配置非验证通知模板。"""
    service = SmsTemplateServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=_debug_channel())
    )
    mock_client = SimpleNamespace(
        get_sms_template=AsyncMock(
            return_value=SmsTemplateRespDTO(id="API_NOTICE", content="", audit_status=2)
        )
    )
    service.sms_client_factory = SimpleNamespace(
        create_or_update_sms_client=Mock(return_value=mock_client)
    )

    async def _insert(row):
        row.id = 301
        return row

    service.sms_template_mapper = SimpleNamespace(
        select_by_code=AsyncMock(return_value=None),
        insert=AsyncMock(side_effect=_insert),
    )

    notice_vo = SmsTemplateSaveReqVO.model_validate(
        {
            "type": SmsTemplateTypeEnum.NOTICE.code,
            "status": StatusEnum.ENABLE.code,
            "code": "ops-notice-demo",
            "name": "运维通知",
            "content": "通知：{title}",
            "apiTemplateId": "API_NOTICE",
            "channelId": "99",
        }
    )

    service.environment = ApplicationEnvironmentEnum.PRODUCTION
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.create_sms_template)(service, notice_vo)
    service.sms_template_mapper.insert.assert_not_awaited()

    service.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    created_id = await unwrap(service.create_sms_template)(service, notice_vo)
    assert created_id == 301


@pytest.mark.parametrize(
    "environment, template_type, template_code, masked_params",
    [
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsTemplateTypeEnum.VERIFICATION_CODE.code,
            "custom-otp",
            (),
        ),
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsTemplateTypeEnum.NOTICE.code,
            SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.template_code,
            (),
        ),
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsTemplateTypeEnum.NOTICE.code,
            "notice-with-secret",
            ("code",),
        ),
        (
            ApplicationEnvironmentEnum.PRODUCTION,
            SmsTemplateTypeEnum.NOTICE.code,
            "ops-notice-demo",
            (),
        ),
    ],
)
async def test_send_service_rejects_debug_channel_before_log_or_enqueue(
    environment, template_type, template_code, masked_params
):
    """发送入口在落日志与入队前拦截调试通道的验证码/敏感参数或非开发环境发送。"""
    service = SmsSendServiceImpl()
    service.environment = environment
    tpl = _template(template_type=template_type, code=template_code)
    service.sms_template_service = SimpleNamespace(
        get_sms_template_by_code=AsyncMock(return_value=tpl),
        format_sms_template_content=lambda content, params: content.format(**params),
    )
    service.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=_debug_channel())
    )
    service.sms_log_service = SimpleNamespace(create_sms_log=AsyncMock())
    service.sms_producer = SimpleNamespace(send_sms_message=AsyncMock())

    with pytest.raises(ServiceException) as caught:
        await unwrap(service.send_single_sms)(
            service,
            SmsDispatchBO(
                mobile="13800138000",
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                template_code=template_code,
                template_params={"code": "123456"},
                masked_params=masked_params,
                require_delivery=True,
            ),
        )
    assert caught.value.error_code is GlobalErrorCodeConstants.ERROR_CONFIGURATION
    service.sms_log_service.create_sms_log.assert_not_awaited()
    service.sms_producer.send_sms_message.assert_not_awaited()

    if not masked_params:
        with pytest.raises(ServiceException) as prepared_caught:
            await service.prepare_sms_delivery(template_code, {"code": "123456"})
        assert prepared_caught.value.error_code is GlobalErrorCodeConstants.ERROR_CONFIGURATION


@pytest.mark.parametrize(
    "environment",
    [
        ApplicationEnvironmentEnum.TEST,
        ApplicationEnvironmentEnum.STAGING,
        ApplicationEnvironmentEnum.PRODUCTION,
    ],
)
def test_client_factory_rejects_debug_channel_outside_development(environment):
    """非开发环境工厂拒绝装配调试短信客户端，开发环境与正式厂商客户端不受影响。"""
    factory = SmsClientFactoryImpl()
    factory.environment = environment
    debug_props = SmsChannelProperties(
        id=99,
        signature="调试",
        code="DEBUG_DING_TALK",
        api_key="key",
        api_secret="secret",
        callback_url=None,
    )
    with pytest.raises(ServiceException) as caught:
        factory.create_or_update_sms_client(debug_props)
    assert caught.value.error_code is GlobalErrorCodeConstants.ERROR_CONFIGURATION

    aliyun_props = SmsChannelProperties(
        id=100,
        signature="正式",
        code="ALIYUN",
        api_key="ak",
        api_secret="sk",
        callback_url=None,
    )
    assert factory.create_or_update_sms_client(aliyun_props).get_id() == 100


@pytest.mark.parametrize(
    "environment, log_row",
    [
        (
            ApplicationEnvironmentEnum.PRODUCTION,
            SmsLogDO(
                id=501,
                channel_id=99,
                channel_code="DEBUG_DING_TALK",
                template_id=200,
                template_code="ops-notice",
                template_type=SmsTemplateTypeEnum.NOTICE.code,
                template_content="hello",
                template_params={"title": "hi"},
                api_template_id="API_1",
                mobile="13800138000",
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
            ),
        ),
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsLogDO(
                id=502,
                channel_id=99,
                channel_code="DEBUG_DING_TALK",
                template_id=200,
                template_code="custom-verify",
                template_type=SmsTemplateTypeEnum.VERIFICATION_CODE.code,
                template_content="验证码 ******",
                template_params={"code": "******"},
                api_template_id="API_1",
                mobile="13800138000",
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
            ),
        ),
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsLogDO(
                id=503,
                channel_id=99,
                channel_code="DEBUG_DING_TALK",
                template_id=200,
                template_code=SmsSceneEnum.MEMBER_LOGIN.template_code,
                template_type=SmsTemplateTypeEnum.NOTICE.code,
                template_content="内容",
                template_params={"text": "x"},
                api_template_id="API_1",
                mobile="13800138000",
                user_id=1,
                user_type=UserTypeEnum.MEMBER.code,
            ),
        ),
        (
            ApplicationEnvironmentEnum.DEVELOPMENT,
            SmsLogDO(
                id=504,
                channel_id=99,
                channel_code="DEBUG_DING_TALK",
                template_id=200,
                template_code="ops-notice",
                template_type=SmsTemplateTypeEnum.NOTICE.code,
                template_content="秘密 ******",
                template_params={"secret": "******"},
                api_template_id="API_1",
                mobile="13800138000",
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
            ),
        ),
        (ApplicationEnvironmentEnum.DEVELOPMENT, None),
    ],
)
async def test_do_send_sms_cancels_disallowed_debug_delivery_without_http(environment, log_row):
    """消费端在调用调试客户端前复核环境与日志类型，违规消息标记 CANCELLED 且零外发。"""
    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim-debug")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()

    factory_spy = Mock()
    service = SmsSendServiceImpl()
    service.environment = environment
    service.delivery = delivery
    service.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=_debug_channel())
    )
    service.sms_log_service = SimpleNamespace(get_sms_log=AsyncMock(return_value=log_row))
    service.sms_client_factory = SimpleNamespace(create_or_update_sms_client=factory_spy)

    await service.do_send_sms(
        SmsSendMessage(
            message_id="a" * 32,
            log_id=501 if log_row is None else log_row.id,
            mobile="13800138000",
            channel_id=99,
            api_template_id="API_1",
            template_params={"code": "654321"},
        )
    )

    factory_spy.assert_not_called()
    delivery._started.assert_not_awaited()
    delivery._finish.assert_awaited_once_with(
        "sms",
        501 if log_row is None else log_row.id,
        attempt,
        send_status=SmsSendStatusEnum.CANCELLED.code,
    )


async def test_debug_dingtalk_client_masks_mobile_and_sensitive_template_params():
    """调试钉钉客户端即使在开发环境运行，也不外发原始手机号与敏感参数值。"""
    client = DebugDingTalkSmsClient(
        SmsChannelProperties(
            id=99,
            signature="调试",
            code="DEBUG_DING_TALK",
            api_key="access-token",
            api_secret="secret-key",
            callback_url=None,
        )
    )
    await client.http_client.aclose()
    captured_bodies: list[bytes] = []

    def respond(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(request.content)
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        resp = await client.send_sms(
            send_log_id=777,
            mobile="13800138000",
            api_template_id="TPL_DEBUG",
            template_params={
                "code": "987654",
                "otp": "112233",
                "token": "top-secret-token",
                "title": "普通通知",
                "detail": "password=raw-pass-value",
            },
            on_request_started=AsyncMock(),
        )
        assert isinstance(resp, SmsSendRespDTO) and resp.success is True
        assert len(captured_bodies) == 1
        body_text = captured_bodies[0].decode("utf-8")
        assert "13800138000" not in body_text
        assert "138****8000" in body_text
        assert "987654" not in body_text
        assert "112233" not in body_text
        assert "top-secret-token" not in body_text
        assert "raw-pass-value" not in body_text
        assert "普通通知" in body_text
    finally:
        await client.http_client.aclose()


async def test_template_mapper_detects_verification_templates_by_type_or_scene_code():
    """真实 SQLAlchemy 查询按模板类型或内置场景编码识别绑定到渠道的验证码模板。"""
    from datetime import datetime, timezone

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from module_system.dal.mapper.sms.sms_template_mapper import SmsTemplateMapper
    from module_system.framework.sms.sms_debug_channel_policy import VERIFICATION_TEMPLATE_CODES

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SmsChannelDO.__table__.create)
        await conn.run_sync(SmsTemplateDO.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    class _SqliteTemplateMapper(SmsTemplateMapper):
        async def read(self, stmt):
            async with session_factory() as session:
                return await session.execute(stmt)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with session_factory() as session:
        session.add_all(
            [
                SmsChannelDO(
                    id=1,
                    signature="测试1",
                    code="DEBUG_DING_TALK",
                    status=StatusEnum.ENABLE.code,
                    api_key="k",
                    api_secret="s",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
                SmsChannelDO(
                    id=2,
                    signature="测试2",
                    code="DEBUG_DING_TALK",
                    status=StatusEnum.ENABLE.code,
                    api_key="k",
                    api_secret="s",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
                SmsChannelDO(
                    id=3,
                    signature="测试3",
                    code="DEBUG_DING_TALK",
                    status=StatusEnum.ENABLE.code,
                    api_key="k",
                    api_secret="s",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
                SmsTemplateDO(
                    id=11,
                    type=SmsTemplateTypeEnum.NOTICE.code,
                    builtin=2,
                    status=StatusEnum.ENABLE.code,
                    code="ops-only",
                    name="运维通知",
                    content="通知",
                    params=[],
                    api_template_id="API_11",
                    channel_id=1,
                    channel_code="DEBUG_DING_TALK",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
                SmsTemplateDO(
                    id=12,
                    type=SmsTemplateTypeEnum.VERIFICATION_CODE.code,
                    builtin=2,
                    status=StatusEnum.ENABLE.code,
                    code="custom-otp",
                    name="自定义验证码",
                    content="{code}",
                    params=["code"],
                    api_template_id="API_12",
                    channel_id=2,
                    channel_code="DEBUG_DING_TALK",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
                SmsTemplateDO(
                    id=13,
                    type=SmsTemplateTypeEnum.NOTICE.code,
                    builtin=2,
                    status=StatusEnum.ENABLE.code,
                    code=SmsSceneEnum.ADMIN_MEMBER_LOGIN.template_code,
                    name="伪装通知的登录码模板",
                    content="{code}",
                    params=["code"],
                    api_template_id="API_13",
                    channel_id=3,
                    channel_code="DEBUG_DING_TALK",
                    creator="",
                    updater="",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                ),
            ]
        )
        await session.commit()

    mapper = _SqliteTemplateMapper()
    try:
        assert (
            await mapper.exists_verification_template_by_channel_id(1, VERIFICATION_TEMPLATE_CODES)
            is False
        )
        assert (
            await mapper.exists_verification_template_by_channel_id(2, VERIFICATION_TEMPLATE_CODES)
            is True
        )
        assert (
            await mapper.exists_verification_template_by_channel_id(3, VERIFICATION_TEMPLATE_CODES)
            is True
        )
    finally:
        await engine.dispose()
