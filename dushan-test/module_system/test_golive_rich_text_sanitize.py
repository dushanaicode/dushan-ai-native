"""G4-02 回归：后端公告、通知、站内信、邮件模板与邮件发送/日志写入路径净化富文本防存储型 XSS。"""

from __future__ import annotations

from functools import partial
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.starter_web.security.rich_text_sanitizer import RichTextSanitizer
from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
    AnnouncementSaveReqVO,
)
from module_system.controller.admin.mail.vo.template.mail_template_save_req_vo import (
    MailTemplateSaveReqVO,
)
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import NoticeSaveReqVO
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.definitions.enums.announcement.announcement_category_enum import (
    AnnouncementCategoryEnum,
)
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.mail.client.smtp_mail_client import SmtpMailClient
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.announcement.announcement_service_impl import AnnouncementServiceImpl
from module_system.service.mail.bo.mail_batch_dispatch_bo import MailBatchDispatchBO
from module_system.service.mail.bo.mail_dispatch_bo import MailDispatchBO
from module_system.service.mail.mail_send_service_impl import MailSendServiceImpl
from module_system.service.mail.mail_template_service_impl import MailTemplateServiceImpl
from module_system.service.notification.notice_message_service_impl import NoticeMessageServiceImpl
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.notification.notification_dispatch_service_impl import (
    NotificationDispatchServiceImpl,
)

pytestmark = pytest.mark.unit

CONTENT = (
    '<script>{removed}</script><p style="text-align:center"><strong>{name}</strong>'
    '<a href="https://example.com" target="_blank">safe</a></p>'
    '<mark data-color="#ffff00" style="background-color:#ffff00">hi</mark>'
    '<ol start="3" type="a"><li>item</li></ol>'
    '<img src=x onerror=alert(1)><a href="javascript:alert(1)">unsafe</a>'
)
TITLE = "<script>标题</script>"


def _policy():
    from module_system.service.security.rich_text_policy_service_impl import (
        RichTextPolicyServiceImpl,
    )

    return RichTextPolicyServiceImpl()


def _assert_sanitized(value: str) -> None:
    assert "<script" not in value and "{removed}" not in value
    assert "onerror" not in value and "javascript:" not in value
    assert '<img src="x">' in value
    assert "<strong>{name}</strong>" in value
    assert 'href="https://example.com"' in value
    assert 'target="_blank"' in value
    assert 'rel="noopener noreferrer nofollow"' in value
    assert 'data-color="#ffff00"' in value
    assert 'start="3"' in value
    assert "text-align:center" in value


def test_rich_text_sanitizer_preserves_editor_markup_and_adds_safe_link_rel():
    cleaned = RichTextSanitizer.clean(CONTENT)
    _assert_sanitized(cleaned)
    assert RichTextSanitizer.clean(cleaned) == cleaned


@pytest.mark.parametrize("operation", ["create_announcement", "update_announcement"])
async def test_announcement_sanitizes_content_before_writing(operation):
    request = AnnouncementSaveReqVO(
        id="42",
        title=TITLE,
        content=CONTENT,
        status=AnnouncementStatusEnum.DRAFT.code,
        publisher="作者",
        category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
    )
    mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(
            return_value=AnnouncementDO(id=42, status=AnnouncementStatusEnum.DRAFT.code)
        ),
        select_for_update=AsyncMock(
            return_value=AnnouncementDO(id=42, status=AnnouncementStatusEnum.DRAFT.code)
        ),
    )
    service = AnnouncementServiceImpl()
    service.announcement_mapper = mapper
    service.rich_text_policy = _policy()

    await unwrap(getattr(service, operation))(service, request)

    writer = mapper.insert if operation == "create_announcement" else mapper.update_by_id
    writer.assert_awaited_once()
    row = writer.await_args.args[0]
    _assert_sanitized(row.content)
    assert row.title == TITLE
    assert request.content == CONTENT


@pytest.mark.parametrize("operation", ["create_notice", "update_notice"])
async def test_notice_sanitizes_content_before_writing(operation):
    request = NoticeSaveReqVO(
        id="42",
        title=TITLE,
        content=CONTENT,
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.INTERNAL.code],
        publisher="作者",
        status=StatusEnum.ENABLE.code,
    )
    mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=NoticeDO(id=42, builtin=BuiltinTypeEnum.CUSTOM.code)),
    )
    service = NoticeServiceImpl()
    service.notice_mapper = mapper
    service.notification_dispatcher = SimpleNamespace(validate_channels=lambda ch: list(ch))
    service.rich_text_policy = _policy()

    await unwrap(getattr(service, operation))(service, request)

    writer = mapper.insert if operation == "create_notice" else mapper.update_by_id
    writer.assert_awaited_once()
    row = writer.await_args.args[0]
    _assert_sanitized(row.content)
    assert row.title == TITLE
    assert request.content == CONTENT


@pytest.mark.parametrize("operation", ["create_mail_template", "update_mail_template"])
async def test_mail_template_sanitizes_content_and_derives_remaining_params(operation):
    request = MailTemplateSaveReqVO(
        id="42",
        name="邮件模板",
        code="test",
        account_id="1",
        nickname="作者",
        title=TITLE,
        content=CONTENT,
        status=StatusEnum.ENABLE.code,
    )
    mapper = SimpleNamespace(
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(return_value=MailTemplateDO(id=42)),
        select_by_code=AsyncMock(return_value=None),
    )
    service = MailTemplateServiceImpl()
    service.mail_template_mapper = mapper
    service.mail_account_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MailAccountDO(id=1))
    )
    service.database = SimpleNamespace(after_commit=Mock())
    service.rich_text_policy = _policy()

    await unwrap(getattr(service, operation))(service, request)

    writer = mapper.insert if operation == "create_mail_template" else mapper.update_by_id
    writer.assert_awaited_once()
    row = writer.await_args.args[0]
    _assert_sanitized(row.content)
    assert row.params == ["name"]
    assert row.title == TITLE
    assert request.content == CONTENT


@pytest.mark.parametrize(
    "operation", ["send_single_mail", "send_multiple_mail", "send_multiple_mail_from_account"]
)
async def test_mail_send_and_log_sanitize_formatted_content(operation, monkeypatch):
    payload = "<script>alert(1)</script><strong>正文</strong><img src=x onerror=alert(1)>"
    account = MailAccountDO(
        id=1,
        mail="sender@example.com",
        username="sender",
        password="secret",
        host="smtp.example.com",
        port=465,
        ssl_enable=True,
        starttls_enable=False,
    )
    template = MailTemplateDO(
        id=2,
        account_id=1,
        title="标题 {subject}",
        content="<p>{body}</p>",
        params=["body"],
        status=StatusEnum.ENABLE.code,
    )
    service = MailSendServiceImpl()
    service.rich_text_policy = _policy()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.mail_template_service = MailTemplateServiceImpl()
    service.mail_template_service.mail_template_mapper = SimpleNamespace(
        select_by_code=AsyncMock(return_value=template)
    )
    write_log = AsyncMock(return_value=10)
    service.mail_log_service = SimpleNamespace(
        create_mail_log=write_log, create_multiple_mail_log=write_log
    )
    service.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())
    values = dict(
        user_id=42,
        user_type=UserTypeEnum.ADMIN.code,
        template_code="test",
        template_params={"body": payload, "subject": TITLE},
    )
    request = (
        MailDispatchBO(mail="recipient@example.com", **values)
        if operation == "send_single_mail"
        else MailBatchDispatchBO(
            to_mails=["recipient@example.com"], cc_mails=None, bcc_mails=None, **values
        )
    )
    args = (request, account.id) if operation == "send_multiple_mail_from_account" else (request,)
    assert await unwrap(getattr(service, operation))(service, *args) == 10

    write_log.assert_awaited_once()
    service.mail_producer.send_mail_message.assert_awaited_once()
    logged = write_log.await_args.args[0]
    message = service.mail_producer.send_mail_message.await_args.args[0]
    expected = '<p><strong>正文</strong><img src="x"></p>'
    assert logged.template_content == expected
    assert message.content == expected

    async def deliver(channel, log_id, *, send, result_values):
        assert (channel, log_id) == ("mail", 10)
        await send(AsyncMock())

    service.delivery = SimpleNamespace(execute=deliver)
    smtp = AsyncMock(return_value="smtp-id")
    monkeypatch.setattr(SmtpMailClient, "send_multiple", smtp)
    await service.do_send_mail(message)
    smtp.assert_awaited_once()
    assert smtp.await_args.args[5] == expected


async def test_mail_send_sanitizes_masked_log_content():
    account = MailAccountDO(
        id=1,
        mail="sender@example.com",
        username="sender",
        password="secret",
        host="smtp.example.com",
        port=465,
        ssl_enable=True,
        starttls_enable=False,
    )
    template = MailTemplateDO(
        id=2,
        account_id=1,
        title="找回密码",
        content="<p>验证码 {code}<script>alert(1)</script><img src=x onerror=alert(1)></p>",
        params=["code"],
        status=StatusEnum.ENABLE.code,
    )
    service = MailSendServiceImpl()
    service.rich_text_policy = _policy()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.mail_template_service = MailTemplateServiceImpl()
    service.mail_template_service.mail_template_mapper = SimpleNamespace(
        select_by_code=AsyncMock(return_value=template)
    )
    write_log = AsyncMock(return_value=11)
    service.mail_log_service = SimpleNamespace(create_mail_log=write_log)
    service.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())

    req = MailDispatchBO(
        mail="recipient@example.com",
        user_id=42,
        user_type=UserTypeEnum.ADMIN.code,
        template_code="test",
        template_params={"code": "654321"},
        masked_params=("code",),
    )
    assert await unwrap(service.send_single_mail)(service, req) == 11
    logged = write_log.await_args.args[0]
    message = service.mail_producer.send_mail_message.await_args.args[0]
    assert logged.template_content == '<p>验证码 ******<img src="x"></p>'
    assert message.content == '<p>验证码 654321<img src="x"></p>'


async def test_notice_message_sanitizes_content_before_writing():
    content = "<p><script>alert(1)</script><strong>正文</strong><img src=x onerror=alert(1)></p>"
    notice = NoticeDO(
        id=42,
        title=TITLE,
        content=content,
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.INTERNAL.code],
    )
    service = NoticeMessageServiceImpl()
    service.rich_text_policy = _policy()
    service.notice_message_mapper = SimpleNamespace(insert=AsyncMock())
    service.create_notice_message = partial(unwrap(service.create_notice_message), service)
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notice_message_service = service
    users = [NotificationRecipient(id=1), NotificationRecipient(id=2)]

    message_ids, failed, unknown = await dispatcher._create_notice_messages(notice, users, 10, None)

    assert set(message_ids) == {1, 2} and not failed
    assert not unknown
    assert service.notice_message_mapper.insert.await_count == 2
    for call in service.notice_message_mapper.insert.await_args_list:
        assert call.args[0].notice_content == '<p><strong>正文</strong><img src="x"></p>'
        assert call.args[0].notice_title == TITLE
    assert notice.content == content
