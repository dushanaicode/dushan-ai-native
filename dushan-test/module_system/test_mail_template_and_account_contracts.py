from __future__ import annotations

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import StatusEnum
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    NotFoundException,
    ServiceException,
)
from framework.common.schemas.request import IdReqVO
from module_system.controller.admin.mail.mail_log_controller import MailLogController
from module_system.controller.admin.mail.mail_template_controller import MailTemplateController
from module_system.controller.admin.mail.vo.template.mail_template_save_req_vo import (
    MailTemplateSaveReqVO,
)
from module_system.controller.admin.mail.vo.template.mail_template_send_req_vo import (
    MailTemplateSendReqVO,
)
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.framework.mail.model.mail_account import MailAccount
from module_system.service.mail.bo.mail_batch_send_bo import MailBatchSendBO
from module_system.service.mail.mail_account_service_impl import MailAccountServiceImpl
from module_system.service.mail.mail_send_service_impl import MailSendServiceImpl
from module_system.service.mail.mail_template_service_impl import MailTemplateServiceImpl

pytestmark = pytest.mark.unit


def _mail_template_req(**overrides) -> MailTemplateSaveReqVO:
    payload = {
        "name": "安全告警邮件",
        "code": "security-alert",
        "accountId": "101",
        "nickname": "系统告警",
        "title": "告警：{subject}",
        "content": "<p>详情：{detail}，复述：{subject}</p>",
        "status": StatusEnum.ENABLE.code,
    }
    payload.update(overrides)
    return MailTemplateSaveReqVO.model_validate(payload)


def test_mail_account_validates_configuration_at_init_and_drops_java_compat_helpers():
    """MailAccount 构造即校验主机、端口、发件人、编码与认证凭据，不再保留 Java 兼容推断方法。"""
    for legacy_attr in ("default_if_empty", "get_smtp_props", "set_custom_property"):
        assert not hasattr(MailAccount, legacy_attr)

    for bad_kwargs in (
        dict(host="", port=465, from_address="a@example.test"),
        dict(host="smtp.example.test", port=None, from_address="a@example.test"),
        dict(host="smtp.example.test", port=0, from_address="a@example.test"),
        dict(host="smtp.example.test", port=465, from_address=""),
        dict(host="smtp.example.test", port=465, from_address="a@example.test", charset=""),
        dict(host="smtp.example.test", port=465, from_address="a@example.test", charset="bad-enc"),
        dict(
            host="smtp.example.test",
            port=465,
            from_address="a@example.test",
            auth=True,
            user="",
            password="pwd",
        ),
        dict(
            host="smtp.example.test",
            port=465,
            from_address="a@example.test",
            auth=True,
            user="u",
            password="",
        ),
    ):
        with pytest.raises(ConfigurationException):
            MailAccount(**bad_kwargs)

    valid = MailAccount(
        host="smtp.example.test",
        port=465,
        from_address="a@example.test",
        auth=True,
        user="sender",
        password="secret",
    )
    assert "secret" not in str(valid)
    assert "socket_factory" not in str(valid)


async def test_mail_log_controller_raises_not_found_when_missing():
    """查询不存在的邮件日志时直接抛 404，而不是返回 code=0 且 data=None。"""
    mail_log_service = SimpleNamespace(get_mail_log=AsyncMock(return_value=None))
    with pytest.raises(NotFoundException):
        await MailLogController.get_mail_log(
            req_vo=IdReqVO(id="999"), mail_log_service=mail_log_service
        )


def test_mail_template_do_declares_active_unique_and_account_foreign_key():
    """邮件模板表具备 active_key 唯一约束与 account_id 外键约束。"""
    table = MailTemplateDO.__table__
    assert "active_key" in table.columns
    unique_names = {c.name for c in table.constraints if c.name}
    assert "uq_system_mail_template_active_0" in unique_names
    assert "fk_system_mail_template_account_id" in unique_names


async def test_mail_template_write_checks_account_extracts_title_and_content_params_and_rejects_bad_syntax():
    """邮件模板写入校验邮箱账号存在、同时提取标题和正文去重参数，并拒绝非法占位符语法。"""
    inserted: list[MailTemplateDO] = []
    service = MailTemplateServiceImpl()
    service.database = SimpleNamespace(after_commit=lambda *a, **k: None)
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    service.mail_template_mapper = SimpleNamespace(
        select_by_code=AsyncMock(return_value=None),
        select_by_id=AsyncMock(return_value=MailTemplateDO(id=10, code="security-alert")),
        insert=AsyncMock(side_effect=lambda obj: inserted.append(obj)),
        update_by_id=AsyncMock(),
    )
    service.mail_account_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=None))

    # 账号不存在 -> 拒绝创建与修改
    with pytest.raises(ServiceException) as missing_acc:
        await unwrap(MailTemplateServiceImpl.create_mail_template)(service, _mail_template_req())
    assert missing_acc.value.error_code == ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS

    with pytest.raises(ServiceException) as missing_acc_upd:
        await unwrap(MailTemplateServiceImpl.update_mail_template)(
            service, _mail_template_req(id="10")
        )
    assert missing_acc_upd.value.error_code == ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS

    # 账号存在 -> 合并提取标题与正文参数且去重保序，保留转义花括号
    service.mail_account_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MailAccountDO(id=101))
    )
    await unwrap(MailTemplateServiceImpl.create_mail_template)(
        service,
        _mail_template_req(
            title="告警：{{literal}} {subject}",
            content="<p>{detail} - {subject}</p>",
        ),
    )
    assert inserted[0].params == ["subject", "detail"]

    # 非法占位符语法全部在写入前拦截
    for bad_title, bad_content in (
        ("未闭合 {title", "<p>正文</p>"),
        ("正常标题", "<p>孤立右括号 }</p>"),
        ("空占位 {}", "<p>正文</p>"),
        ("位置参数 {0}", "<p>正文</p>"),
        ("属性遍历 {user.password}", "<p>正文</p>"),
        ("索引遍历 {items[0]}", "<p>正文</p>"),
        ("格式说明 {code:06d}", "<p>正文</p>"),
    ):
        with pytest.raises(IllegalArgumentException):
            await unwrap(MailTemplateServiceImpl.create_mail_template)(
                service, _mail_template_req(title=bad_title, content=bad_content)
            )


async def test_mail_template_update_status_registers_cache_invalidation():
    """修改邮件模板状态提交后必须清理邮件模板缓存。"""
    callbacks = []
    service = MailTemplateServiceImpl()
    service.database = SimpleNamespace(after_commit=lambda fn, **kw: callbacks.append((fn, kw)))
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.mail_template_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MailTemplateDO(id=10)),
        update_by_id=AsyncMock(),
    )
    await unwrap(MailTemplateServiceImpl.update_status)(service, 10, StatusEnum.DISABLE.code)
    assert len(callbacks) == 1


async def test_delete_mail_account_blocks_when_referenced_by_notice():
    """邮箱账号被系统通知引用时，单个与批量删除均被拒绝。"""
    service = MailAccountServiceImpl()
    service.database = SimpleNamespace(after_commit=lambda *a, **k: None)
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.mail_account_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MailAccountDO(id=101)),
        select_by_ids=AsyncMock(return_value=[MailAccountDO(id=101)]),
        delete_by_id=AsyncMock(),
        delete_by_ids=AsyncMock(),
    )
    service.mail_template_service = SimpleNamespace(
        get_mail_template_count_by_account_id=AsyncMock(return_value=0)
    )
    service.notice_mapper = SimpleNamespace(
        select_count_by_mail_account_id=AsyncMock(return_value=1)
    )

    with pytest.raises(ServiceException) as single_exc:
        await unwrap(MailAccountServiceImpl.delete_mail_account)(service, 101)
    assert single_exc.value.error_code == GlobalErrorCodeConstants.CONFLICT

    with pytest.raises(ServiceException) as batch_exc:
        await unwrap(MailAccountServiceImpl.delete_mail_account_batch)(service, [101])
    assert batch_exc.value.error_code == GlobalErrorCodeConstants.CONFLICT

    service.mail_account_mapper.delete_by_id.assert_not_awaited()
    service.mail_account_mapper.delete_by_ids.assert_not_awaited()


async def test_mail_template_test_send_rejects_disabled_template():
    """管理端邮件模板试发接口在模板禁用时直接报 MAIL_TEMPLATE_DISABLED，不写 IGNORE 日志。"""
    captured_bo: list[MailBatchSendBO] = []
    mail_send_service = SimpleNamespace(
        send_multiple_mail_to_admin=AsyncMock(side_effect=lambda bo: (captured_bo.append(bo), 1)[1])
    )
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="1"))
    req_vo = MailTemplateSendReqVO(
        to_mails=["ops@example.test"],
        template_code="disabled-tpl",
        template_params={"title": "t"},
    )
    await MailTemplateController.send_mail(
        send_req_vo=req_vo, mail_send_service=mail_send_service, security=security
    )
    assert captured_bo[0].require_delivery is True

    disabled_template = MailTemplateDO(
        id=20,
        code="disabled-tpl",
        account_id=101,
        nickname="系统",
        title="{title}",
        content="<p>正文</p>",
        params=["title"],
        status=StatusEnum.DISABLE.code,
    )
    account = MailAccountDO(id=101, mail="sender@example.test")
    impl = MailSendServiceImpl()
    impl.mail_template_service = SimpleNamespace(
        get_mail_template_by_code=AsyncMock(return_value=disabled_template),
        format_mail_template_content=lambda text, params: text.format_map(params),
    )
    impl.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    impl.mail_log_service = SimpleNamespace(create_multiple_mail_log=AsyncMock())
    impl.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())
    impl.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)

    # 通过 send_multiple_mail_to_admin 透传 require_delivery=True
    impl.send_multiple_mail = lambda dispatch_bo: unwrap(MailSendServiceImpl.send_multiple_mail)(
        impl, dispatch_bo
    )
    with pytest.raises(ServiceException) as exc_info:
        await impl.send_multiple_mail_to_admin(captured_bo[0])
    assert exc_info.value.error_code == ErrorCodeConstants.MAIL_TEMPLATE_DISABLED
    impl.mail_log_service.create_multiple_mail_log.assert_not_awaited()
    impl.mail_producer.send_mail_message.assert_not_awaited()
