from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy.sql.elements import False_, Null, True_

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import ApplicationEnvironmentEnum
from framework.common.exception import ServiceException
from framework.starter_di.context.application_context import ApplicationContext
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.constants.sms_code_constants import SmsCodeConstants
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl

pytestmark = pytest.mark.unit

_TEST_SIGNING_KEY = SecretStr("s" * 48)


def _build_sms_code_service(
    *,
    environment: ApplicationEnvironmentEnum = ApplicationEnvironmentEnum.DEVELOPMENT,
    debug_enabled: bool = True,
    debug_mobiles: list[str] | None = None,
) -> tuple[SmsCodeServiceImpl, list, AsyncMock]:
    stored: list = []

    async def _insert(row):
        row.id = len(stored) + 1
        row.create_time = datetime.now(timezone.utc).replace(tzinfo=None)
        stored.append(row)
        return row

    async def _select_last(mobile: str, scene: int | None):
        matches = [
            item
            for item in stored
            if item.mobile == mobile and (scene is None or item.scene == scene)
        ]
        return matches[-1] if matches else None

    def _matches(item, conditions) -> bool:
        for cond in conditions:
            val = getattr(item, cond.left.key)
            op_name = cond.operator.__name__
            if isinstance(cond.right, False_):
                right = False
            elif isinstance(cond.right, True_):
                right = True
            elif isinstance(cond.right, Null):
                right = None
            else:
                right = cond.right.value
            if op_name == "eq" and val != right:
                return False
            if op_name == "is_" and val is not right:
                return False
            if op_name == "gt" and not (val > right):
                return False
        return True

    async def _update_by_condition(values, *conditions):
        changed = 0
        for item in stored:
            if _matches(item, conditions):
                for key, value in values.items():
                    setattr(item, key, value)
                changed += 1
        return changed

    @asynccontextmanager
    async def _noop_lock(*_args, **_kwargs):
        yield

    @asynccontextmanager
    async def _noop_tx(*_args, **_kwargs):
        yield

    sender = AsyncMock(return_value=1)
    service = SmsCodeServiceImpl()
    service.mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=_insert),
        select_last_by_mobile=AsyncMock(side_effect=_select_last),
        update_by_condition=AsyncMock(side_effect=_update_by_condition),
    )
    service.sender = SimpleNamespace(send_single_sms=sender)
    service.settings = SmsCaptchaSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["sms_captcha"],
            "send_frequency": 1,
            "debug_enabled": debug_enabled,
            "debug_mobiles": ["13800138000"] if debug_mobiles is None else debug_mobiles,
        }
    )
    service.system_settings = SimpleNamespace(message_signing_key=_TEST_SIGNING_KEY)
    service.database = SimpleNamespace(transaction=_noop_tx)
    service.locks = SimpleNamespace(with_lock=_noop_lock)
    service.cache = SimpleNamespace(eval_atomic=AsyncMock(return_value=1))
    service.dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    service.environment = environment
    return service, stored, sender


def test_debug_allowed_scenes_and_strict_dev_guards():
    """验证开发调试码仅在开发环境开关与白名单下放行登录场景，绝不放行改密或非开发环境。"""
    service, _, _ = _build_sms_code_service()
    mobile = "13800138000"

    assert service._debug_allowed(mobile, SmsSceneEnum.ADMIN_MEMBER_LOGIN.code) is True
    assert service._debug_allowed(mobile, SmsSceneEnum.MEMBER_LOGIN.code) is True

    for forbidden_scene in (
        SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
        SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
        SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
        SmsSceneEnum.ADMIN_MEMBER_REGISTER.code,
        SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
        SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE.code,
    ):
        assert service._debug_allowed(mobile, forbidden_scene) is False

    assert service._debug_allowed("13900139000", SmsSceneEnum.MEMBER_LOGIN.code) is False

    disabled_svc, _, _ = _build_sms_code_service(debug_enabled=False)
    assert disabled_svc._debug_allowed(mobile, SmsSceneEnum.MEMBER_LOGIN.code) is False

    for non_dev_env in (
        ApplicationEnvironmentEnum.TEST,
        ApplicationEnvironmentEnum.STAGING,
        ApplicationEnvironmentEnum.PRODUCTION,
    ):
        env_svc, _, _ = _build_sms_code_service(environment=non_dev_env, debug_enabled=True)
        assert env_svc._debug_allowed(mobile, SmsSceneEnum.MEMBER_LOGIN.code) is False
        assert env_svc._debug_allowed(mobile, SmsSceneEnum.ADMIN_MEMBER_LOGIN.code) is False


async def test_member_update_password_never_uses_debug_code_even_in_development(monkeypatch):
    """即使在开发环境开启调试开关并命中白名单，会员改密也必须走真实验证码并拒绝 8888。"""
    mobile = "13800138000"
    dev_svc, stored, sender = _build_sms_code_service(
        environment=ApplicationEnvironmentEnum.DEVELOPMENT, debug_enabled=True
    )
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: dev_svc.database)

    await dev_svc.send_sms_code(
        SmsCodeSendReqDTO(
            mobile=mobile,
            scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
            create_ip="127.0.0.1",
            user_id=101,
            credential_revision=0,
        )
    )
    sender.assert_awaited_once()
    sent_code = sender.await_args.args[0].template_params["code"]
    assert sent_code != SmsCodeConstants.DEBUG_CODE
    assert len(stored) == 1 and stored[0].is_debug is False

    with pytest.raises(ServiceException) as denied:
        await dev_svc.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=mobile,
                code=SmsCodeConstants.DEBUG_CODE,
                scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
                used_ip="127.0.0.1",
                user_id=101,
                credential_revision=0,
            )
        )
    assert denied.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT


async def test_debug_login_code_is_single_use_in_dev_and_rejected_in_prod(monkeypatch):
    """开发环境登录场景可使用调试码 8888 且单次有效，生产环境直接拒绝 8888。"""
    mobile = "13800138000"
    dev_svc, stored, sender = _build_sms_code_service(
        environment=ApplicationEnvironmentEnum.DEVELOPMENT, debug_enabled=True
    )
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: dev_svc.database)

    length = await dev_svc.send_sms_code(
        SmsCodeSendReqDTO(
            mobile=mobile,
            scene=SmsSceneEnum.MEMBER_LOGIN.code,
            create_ip="127.0.0.1",
        )
    )
    assert length == len(SmsCodeConstants.DEBUG_CODE)
    assert len(stored) == 1 and stored[0].is_debug is True
    sender.assert_not_awaited()

    await dev_svc.use_sms_code(
        SmsCodeUseReqDTO(
            mobile=mobile,
            code=SmsCodeConstants.DEBUG_CODE,
            scene=SmsSceneEnum.MEMBER_LOGIN.code,
            used_ip="127.0.0.1",
        )
    )
    assert stored[0].used is True

    with pytest.raises(ServiceException) as reused:
        await dev_svc.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=mobile,
                code=SmsCodeConstants.DEBUG_CODE,
                scene=SmsSceneEnum.MEMBER_LOGIN.code,
                used_ip="127.0.0.1",
            )
        )
    assert reused.value.error_code is ErrorCodeConstants.SMS_CODE_USED

    prod_svc, prod_stored, prod_sender = _build_sms_code_service(
        environment=ApplicationEnvironmentEnum.PRODUCTION, debug_enabled=True
    )
    await prod_svc.send_sms_code(
        SmsCodeSendReqDTO(
            mobile=mobile,
            scene=SmsSceneEnum.MEMBER_LOGIN.code,
            create_ip="127.0.0.1",
        )
    )
    assert len(prod_stored) == 1 and prod_stored[0].is_debug is False
    prod_sender.assert_awaited_once()
    with pytest.raises(ServiceException) as prod_denied:
        await prod_svc.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=mobile,
                code=SmsCodeConstants.DEBUG_CODE,
                scene=SmsSceneEnum.MEMBER_LOGIN.code,
                used_ip="127.0.0.1",
            )
        )
    assert prod_denied.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT


@pytest.mark.parametrize(
    ("begin_code", "end_code"),
    [
        (1234, 1234),
        (8888, 8888),
        (8888, 8889),
        (8887, 8888),
        (1000, 1998),
        (8000, 8999),
        (9000, 8000),
    ],
)
def test_sms_captcha_settings_rejects_narrow_candidate_space(begin_code, end_code):
    """扣除调试保留码 8888 后有效候选空间不足下限或范围倒置时启动配置直接报错。"""
    base = ConfigFactory.values()["config"]["models"]["sms_captcha"]
    with pytest.raises(ValidationError):
        SmsCaptchaSettings.model_validate({**base, "begin_code": begin_code, "end_code": end_code})


@pytest.mark.parametrize(
    ("begin_code", "end_code"),
    [
        (1000, 1999),
        (8000, 9000),
        (1000, 9999),
        (100000, 999999),
    ],
)
def test_sms_captcha_settings_accepts_sufficient_candidate_space(begin_code, end_code):
    """扣除保留码 8888 后有效候选空间满足下限时配置校验通过。"""
    base = ConfigFactory.values()["config"]["models"]["sms_captcha"]
    settings = SmsCaptchaSettings.model_validate(
        {**base, "begin_code": begin_code, "end_code": end_code}
    )
    assert (settings.begin_code, settings.end_code) == (begin_code, end_code)
