from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from module_system.controller.admin.dept.vo.post.post_save_req_vo import PostSaveReqVO
from module_system.controller.admin.dict.vo.data.dict_data_save_req_vo import (
    DictDataSaveReqVO,
)
from module_system.controller.admin.dict.vo.type.dict_type_save_req_vo import (
    DictTypeSaveReqVO,
)
from module_system.controller.admin.mail.vo.account.mail_account_save_req_vo import (
    MailAccountSaveReqVO,
)
from module_system.controller.admin.mail.vo.template.mail_template_save_req_vo import (
    MailTemplateSaveReqVO,
)
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import (
    NoticeSaveReqVO,
)
from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
    SmsChannelSaveReqVO,
)
from module_system.controller.admin.sms.vo.template.sms_template_save_req_vo import (
    SmsTemplateSaveReqVO,
)
from module_system.controller.admin.social.vo.client.social_client_save_req_vo import (
    SocialClientSaveReqVO,
)
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.dataobject.social.social_client_do import SocialClientDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.service.dept.post_service_impl import PostServiceImpl
from module_system.service.dict.dict_data_service_impl import DictDataServiceImpl
from module_system.service.dict.dict_type_service_impl import DictTypeServiceImpl
from module_system.service.mail.mail_account_service_impl import MailAccountServiceImpl
from module_system.service.mail.mail_template_service_impl import MailTemplateServiceImpl
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.sms.sms_channel_service_impl import SmsChannelServiceImpl
from module_system.service.sms.sms_template_service_impl import SmsTemplateServiceImpl
from module_system.service.social.social_client_service_impl import SocialClientServiceImpl


@pytest.mark.parametrize("password", [{}, {"password": None}, {"password": "replacement"}])
async def test_mail_account_update_preserves_unsubmitted_or_null_password(password):
    request = MailAccountSaveReqVO.model_validate(
        dict(
            id="42",
            mail="sender@example.com",
            username="sender",
            host="smtp.example.com",
            port=465,
            ssl_enable=True,
            starttls_enable=False,
            **password,
        )
    )
    service = MailAccountServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    service.mail_account_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MailAccountDO(id=42)), update_by_id=AsyncMock()
    )

    await unwrap(service.update_mail_account)(service, request)

    written = service.mail_account_mapper.update_by_id.call_args.args[0]
    assert written.id == 42 and written.mail == request.mail
    if password.get("password") is None:
        assert "password" not in vars(written)
    else:
        assert written.password == "replacement"


@pytest.mark.parametrize(
    "optional",
    [
        {},
        {"api_key": None, "api_secret": None, "remark": None, "callback_url": None},
        {"api_key": "new-key", "api_secret": "new-secret"},
    ],
)
async def test_sms_channel_update_retains_secrets_and_clears_only_submitted_fields(
    optional,
):
    request = SmsChannelSaveReqVO.model_validate(
        dict(
            id="42",
            signature="签名",
            code="ALIYUN",
            status=StatusEnum.ENABLE.code,
            **optional,
        )
    )
    service = SmsChannelServiceImpl()
    old = {"remark": "旧备注", "callback_url": "https://example.com"}
    service.sms_channel_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=SmsChannelDO(id=42, code="ALIYUN", **old)),
        update_by_id=AsyncMock(),
    )

    await unwrap(service.update_sms_channel)(service, request)

    written = service.sms_channel_mapper.update_by_id.call_args.args[0]
    for field, value in old.items():
        assert (old | vars(written))[field] == (None if field in optional else value)
    for field in ("api_key", "api_secret"):
        if optional.get(field) is None:
            assert field not in vars(written)
        else:
            assert getattr(written, field) == optional[field]


@pytest.mark.parametrize(
    "optional",
    [
        {},
        {"agent_id": None, "client_secret": None},
        {"client_secret": "replacement", "auth_config": {}},
    ],
)
async def test_social_client_partial_save_preserves_secrets_and_explicit_clear(optional):
    request = SocialClientSaveReqVO.model_validate(
        dict(
            id="42",
            name="应用",
            social_type=SocialTypeEnum.GITHUB.code,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="client",
            status=StatusEnum.ENABLE.code,
            **optional,
        )
    )
    service = SocialClientServiceImpl()
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_many=AsyncMock())
    service.social_client_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SocialClientDO(
                id=42, auth_config={"credentials": {"alipay_secret": "preserved"}}
            )
        ),
        select_by_social_type_and_user_type=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )

    await unwrap(service.update_social_client)(service, request)

    written = service.social_client_mapper.update_by_id.call_args.args[0]
    assert ("agent_id" in vars(written)) == ("agent_id" in optional)
    if "agent_id" in optional:
        assert written.agent_id is None
    assert ("client_secret" in vars(written)) == (optional.get("client_secret") is not None)
    assert ("auth_config" in vars(written)) == ("auth_config" in optional)
    if "auth_config" in optional:
        assert written.client_secret == "replacement"
        assert written.auth_config == {"credentials": {"alipay_secret": "preserved"}}


@pytest.mark.parametrize(
    "service_type,mapper_name,method,record,error",
    [
        (
            MailAccountServiceImpl,
            "mail_account_mapper",
            "_validate_exists",
            MailAccountDO(id=42),
            ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS,
        ),
        (
            MailTemplateServiceImpl,
            "mail_template_mapper",
            "_validate_exists",
            MailTemplateDO(id=42),
            ErrorCodeConstants.MAIL_TEMPLATE_NOT_EXISTS,
        ),
        (
            SmsTemplateServiceImpl,
            "sms_template_mapper",
            "_validate_for_update",
            SmsTemplateDO(id=42, builtin=BuiltinTypeEnum.CUSTOM.code),
            ErrorCodeConstants.SMS_TEMPLATE_NOT_EXISTS,
        ),
    ],
)
async def test_required_record_validation_returns_entity_or_business_error(
    service_type, mapper_name, method, record, error
):
    service = service_type()
    mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=record))
    setattr(service, mapper_name, mapper)
    assert await getattr(service, method)(42) is record
    mapper.select_by_id.return_value = None
    with pytest.raises(ServiceException) as failure:
        await getattr(service, method)(42)
    assert failure.value.error_code == error


async def test_sms_template_builtin_guard_still_rejects_update():
    service = SmsTemplateServiceImpl()
    service.sms_template_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SmsTemplateDO(id=42, builtin=BuiltinTypeEnum.BUILTIN.code)
        )
    )
    with pytest.raises(ServiceException) as failure:
        await service._validate_for_update(42)
    assert failure.value.error_code == ErrorCodeConstants.SMS_TEMPLATE_CAN_NOT_UPDATE_BUILTIN


@pytest.mark.parametrize("clear", [False, True])
@pytest.mark.parametrize(
    ("service_type", "method", "mapper", "request_type", "required", "old"),
    [
        (
            PostServiceImpl,
            "update_post",
            "post_mapper",
            PostSaveReqVO,
            dict(name="讲师", code="teacher", sort=0, status=1),
            dict(remark="负责课程交付"),
        ),
        (
            DictTypeServiceImpl,
            "update_dict_type",
            "dict_type_mapper",
            DictTypeSaveReqVO,
            dict(name="颜色", type="color", status=1),
            dict(remark="旧备注"),
        ),
        (
            DictDataServiceImpl,
            "update_dict_data",
            "dict_data_mapper",
            DictDataSaveReqVO,
            dict(label="红", value="1", dict_type="color", sort=1, status=1),
            dict(
                remark="旧备注",
                color_type="danger",
                tag_style={"color": "red"},
                permission="read",
            ),
        ),
        (
            MailTemplateServiceImpl,
            "update_mail_template",
            "mail_template_mapper",
            MailTemplateSaveReqVO,
            dict(
                name="欢迎",
                code="welcome",
                account_id="7",
                nickname="团队",
                title="你好",
                content="正文",
                status=1,
            ),
            dict(remark="旧备注"),
        ),
        (
            SmsTemplateServiceImpl,
            "update_sms_template",
            "sms_template_mapper",
            SmsTemplateSaveReqVO,
            dict(
                name="欢迎",
                code="welcome",
                type=1,
                content="正文",
                status=1,
                api_template_id="2",
                channel_id="7",
            ),
            dict(remark="旧备注"),
        ),
    ],
)
async def test_update_optional_fields(
    service_type, method, mapper, request_type, required, old, clear
):
    service = service_type()
    service.database = SimpleNamespace(after_commit=Mock())
    record = SimpleNamespace(id=42, type="color", builtin=BuiltinTypeEnum.CUSTOM.code, **old)
    repository = SimpleNamespace(
        select_by_id=AsyncMock(return_value=record),
        select_by_name=AsyncMock(return_value=None),
        select_by_code=AsyncMock(return_value=None),
        select_by_type=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    setattr(service, mapper, repository)
    if service_type is DictDataServiceImpl:
        service._validate_dict_type_exists = AsyncMock()
        service._validate_value_unique = AsyncMock()
    if service_type is MailTemplateServiceImpl:
        service._validate_account_exists = AsyncMock()
        service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    if service_type is SmsTemplateServiceImpl:
        service._validate_sms_channel = AsyncMock(return_value=SmsChannelDO(id=7, code="ALIYUN"))
        service._validate_api_template = AsyncMock()
    changes = dict.fromkeys(old) if clear else {}
    request = request_type(id="42", **required, **changes)

    await unwrap(getattr(service, method))(service, request)

    written = vars(repository.update_by_id.await_args.args[0])
    for field in old:
        assert (old | written)[field] == (old | changes)[field]


@pytest.mark.parametrize("clear", [False, True])
async def test_notice_update_preserves_unsubmitted_channels(clear):
    service = NoticeServiceImpl()
    old = dict(sms_template_code="welcome", mail_account_id=7)
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SimpleNamespace(builtin=BuiltinTypeEnum.CUSTOM.code, **old)
        ),
        update_by_id=AsyncMock(),
    )
    service.notification_dispatcher = Mock()
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    changes = dict.fromkeys(old) if clear else {}
    request = NoticeSaveReqVO(
        id="42",
        title="通知",
        type=1,
        user_type=UserTypeEnum.ADMIN.code,
        channels=["INTERNAL"],
        content="正文",
        publisher="管理",
        status=1,
        **changes,
    )
    await unwrap(service.update_notice)(service, request)
    written = vars(service.notice_mapper.update_by_id.await_args.args[0])
    assert (old | written).items() >= (old | changes).items()
