from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import update

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_di.context.application_context import ApplicationContext
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.mail_notification_handler import (
    MailNotificationHandler,
)
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.service.mail.mail_log_service_impl import MailLogServiceImpl
from module_system.service.mail.mail_send_service_impl import MailSendServiceImpl
from module_system.service.mail.mail_template_service_impl import MailTemplateServiceImpl
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.notification.notification_delivery_service_impl import (
    NotificationDeliveryServiceImpl,
)
from module_system.service.notification.notification_dispatch_service_impl import (
    NotificationDispatchServiceImpl,
)
from module_system.service.security.rich_text_policy_service_impl import RichTextPolicyServiceImpl

pytestmark = pytest.mark.unit


class _IsolatedLoopbackSmtp:
    """仅绑定 127.0.0.1 临时端口的隔离 SMTP 接收器，禁止任何外网访问。"""

    def __init__(self, *, reject_once_recipients: set[str] | None = None) -> None:
        self.reject_once_recipients = (
            set() if reject_once_recipients is None else set(reject_once_recipients)
        )
        self.transactions: list[dict[str, object]] = []
        self._active: set[asyncio.Task] = set()
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def __aenter__(self) -> _IsolatedLoopbackSmtp:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()
        if self._active:
            await asyncio.wait_for(asyncio.gather(*self._active), 5)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._active.add(asyncio.current_task())
        current_mail_from: str | None = None
        current_rcpt_to: list[str] = []
        try:
            writer.write(b"220 isolated loopback SMTP\r\n")
            await writer.drain()
            while line := await reader.readline():
                command = line.decode("utf-8", errors="replace").strip()
                upper = command.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    writer.write(b"250-isolated\r\n250 AUTH PLAIN\r\n")
                elif upper.startswith("AUTH"):
                    writer.write(b"235 authenticated\r\n")
                elif upper.startswith("MAIL FROM:"):
                    current_mail_from = command.split(":", 1)[1].strip().strip("<>")
                    current_rcpt_to = []
                    writer.write(b"250 sender ok\r\n")
                elif upper.startswith("RCPT TO:"):
                    rcpt = command.split(":", 1)[1].strip().strip("<>")
                    if rcpt in self.reject_once_recipients:
                        self.reject_once_recipients.remove(rcpt)
                        writer.write(b"550 5.1.1 recipient temporarily rejected\r\n")
                    else:
                        current_rcpt_to.append(rcpt)
                        writer.write(b"250 recipient ok\r\n")
                elif upper == "DATA":
                    writer.write(b"354 end with <CRLF>.<CRLF>\r\n")
                    await writer.drain()
                    chunks: list[bytes] = []
                    while (part := await reader.readline()) != b".\r\n":
                        assert part
                        chunks.append(part)
                    raw_data = b"".join(chunks)
                    self.transactions.append(
                        {
                            "mail_from": current_mail_from,
                            "rcpt_to": list(current_rcpt_to),
                            "raw_data": raw_data,
                        }
                    )
                    writer.write(b"250 queued as iso-msg-id\r\n")
                elif upper == "QUIT":
                    writer.write(b"221 bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"250 ok\r\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self._active.discard(asyncio.current_task())


def _build_in_memory_delivery(logs_by_id: dict[int, MailLogDO]) -> NotificationDeliveryServiceImpl:
    """使用真实 NotificationDeliveryServiceImpl 状态机与内存表替身验证认领、成功跳过与失败重试。"""

    class _Session:
        async def execute(self, stmt):
            if stmt.is_select:
                log_id = stmt._where_criteria[0].right.value
                return SimpleNamespace(scalar_one=lambda: logs_by_id[log_id])
            assert isinstance(stmt, type(update(MailLogDO)))
            params = {col.key: val.value for col, val in stmt._values.items()}
            criteria = {
                expr.left.key: (expr.operator.__name__, expr.right.value)
                for expr in stmt._where_criteria
            }
            entry = logs_by_id[criteria["id"][1]]
            if (
                "send_claim_token" in criteria
                and entry.send_claim_token != criteria["send_claim_token"][1]
            ):
                return SimpleNamespace(rowcount=0)
            if "send_status" in criteria:
                op, expected = criteria["send_status"]
                if op == "in_op" and entry.send_status not in expected:
                    return SimpleNamespace(rowcount=0)
            for key, value in params.items():
                setattr(entry, key, value)
            return SimpleNamespace(rowcount=1)

    @asynccontextmanager
    async def _tx(**_kwargs):
        yield _Session()

    delivery = NotificationDeliveryServiceImpl()
    delivery.database = SimpleNamespace(transaction=_tx)
    delivery.settings = SimpleNamespace(delivery_claim_lease_seconds=60)
    return delivery


def _build_mail_stack(port: int, monkeypatch):
    """装配真实邮件通知处理器、发送服务、日志服务与投递状态机，仅指向本机 127.0.0.1 端口。"""
    now = datetime(2026, 1, 1, tzinfo=timezone.utc).replace(tzinfo=None)
    account = MailAccountDO(
        id=88,
        mail="noreply@example.test",
        username="noreply",
        password="local-only-password",
        host="127.0.0.1",
        port=port,
        ssl_enable=False,
        starttls_enable=False,
        creator="1",
        updater="1",
        create_time=now,
        update_time=now,
        deleted=False,
    )
    template = MailTemplateDO(
        id=7,
        name="系统通知邮件模板",
        code=MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE,
        account_id=88,
        nickname="系统通知",
        title="【通知】{title}",
        content="<p>{content}</p>",
        params=["title", "content"],
        status=StatusEnum.ENABLE.code,
        remark=None,
        creator="1",
        updater="1",
        create_time=now,
        update_time=now,
        deleted=False,
    )

    logs_by_id: dict[int, MailLogDO] = {}
    published_messages: list[MailSendMessage] = []

    async def _insert_log(row: MailLogDO):
        row.id = len(logs_by_id) + 1
        row.send_claim_token = None
        row.send_claim_until = None
        logs_by_id[row.id] = row
        return row

    mail_log_service = MailLogServiceImpl()
    mail_log_service.mail_log_mapper = SimpleNamespace(insert=AsyncMock(side_effect=_insert_log))

    @asynccontextmanager
    async def _noop_tx(**_kwargs):
        yield

    database = SimpleNamespace(transaction=_noop_tx)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: database)

    mail_template_service = MailTemplateServiceImpl()
    mail_template_service.get_mail_template_by_code = AsyncMock(return_value=template)

    mail_send_service = MailSendServiceImpl()
    mail_send_service.mail_account_service = SimpleNamespace(
        get_mail_account=AsyncMock(return_value=account)
    )
    mail_send_service.mail_template_service = mail_template_service
    mail_send_service.mail_log_service = mail_log_service
    mail_send_service.rich_text_policy = RichTextPolicyServiceImpl()
    mail_send_service.mail_producer = SimpleNamespace(
        send_mail_message=AsyncMock(side_effect=lambda msg: published_messages.append(msg))
    )
    mail_send_service.delivery = _build_in_memory_delivery(logs_by_id)

    handler = MailNotificationHandler()
    handler.mail_send_service = mail_send_service
    return handler, mail_send_service, logs_by_id, published_messages


async def test_admin_mail_notice_isolates_recipients_logs_and_smtp_envelopes(monkeypatch):
    """管理员群发邮件按人隔离日志与 SMTP 投递，任何收件人的信封与信头均不可见他人邮箱。"""
    async with _IsolatedLoopbackSmtp() as smtp:
        handler, mail_send_service, logs_by_id, published = _build_mail_stack(
            smtp.port, monkeypatch
        )
        notice = NoticeDO(
            id=500,
            title="安全公告",
            content="请各自核对信息",
            type=2,
            user_type=UserTypeEnum.ADMIN.code,
            channels=[NotificationChannelEnum.MAIL.code],
            mail_account_id=88,
            status=StatusEnum.ENABLE.code,
        )
        recipients = [
            NotificationRecipient(id=101, email="alice@example.test", nickname="Alice"),
            NotificationRecipient(id=102, email="bob@example.test", nickname="Bob"),
            NotificationRecipient(id=103, email=None, nickname="NoEmail"),
            NotificationRecipient(id=104, email="   ", nickname="BlankEmail"),
        ]

        result = await handler.send(notice, recipients)

        assert result.success_user_ids == {101, 102}
        assert result.failed_user_ids == set()
        assert result.skipped_user_ids == {103, 104}
        assert len(logs_by_id) == 2
        assert len(published) == 2

        assert logs_by_id[1].user_id == 101
        assert logs_by_id[1].user_type == UserTypeEnum.ADMIN.code
        assert logs_by_id[1].to_mail == "alice@example.test"
        assert logs_by_id[2].user_id == 102
        assert logs_by_id[2].user_type == UserTypeEnum.ADMIN.code
        assert logs_by_id[2].to_mail == "bob@example.test"

        for message in published:
            await mail_send_service.do_send_mail(message)

        assert len(smtp.transactions) == 2
        by_recipient = {tx["rcpt_to"][0]: tx for tx in smtp.transactions}
        assert set(by_recipient) == {"alice@example.test", "bob@example.test"}

        for recipient_email, other_email in (
            ("alice@example.test", "bob@example.test"),
            ("bob@example.test", "alice@example.test"),
        ):
            tx = by_recipient[recipient_email]
            assert tx["rcpt_to"] == [recipient_email]
            raw = tx["raw_data"]
            assert isinstance(raw, bytes)
            assert other_email.encode("utf-8") not in raw
            parsed = BytesParser(policy=policy.default).parsebytes(raw)
            assert [addr.addr_spec for addr in parsed["To"].addresses] == [recipient_email]
            assert "Cc" not in parsed
            assert "Bcc" not in parsed


async def test_admin_mail_partial_acceptance_isolates_failure_and_never_resends_succeeded(
    monkeypatch,
):
    """管理员邮件部分受理时按人记录成功/失败，成功者在重试时绝不重复外发。"""
    # 场景 A：入队阶段仅第二人失败，第一人与第三人正常受理并体现在分发汇总中
    handler = MailNotificationHandler()
    prepared = SimpleNamespace(template="tpl", account="acc")
    enqueued_targets: list[tuple[int, list[str]]] = []

    async def _send_prepared(req, _prepared):
        if req.user_id == 202:
            raise RuntimeError("broker temporary error")
        enqueued_targets.append((req.user_id, list(req.to_mails)))
        return req.user_id

    handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(return_value=prepared),
        send_prepared_multiple_mail=AsyncMock(side_effect=_send_prepared),
    )
    notice = NoticeDO(
        id=600,
        title="系统维护",
        content="维护窗口通知",
        type=2,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.MAIL.code],
        mail_account_id=88,
        status=StatusEnum.ENABLE.code,
    )
    recipients = [
        NotificationRecipient(id=201, email="one@example.test"),
        NotificationRecipient(id=202, email="two@example.test"),
        NotificationRecipient(id=203, email="three@example.test"),
    ]

    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [handler]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda content: content,
        create_notice_message=AsyncMock(side_effect=lambda req: req.user_id * 10),
    )
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=AsyncMock())

    notice_service = NoticeServiceImpl()
    notice_service.notification_dispatcher = dispatcher

    summary = await notice_service._dispatch_notification(
        notice, recipients, 9001, None, skipped_user_ids=set(), skip_reasons=[]
    )
    assert summary.total_count == 3
    assert summary.success_count == 2
    assert summary.fail_count == 1
    assert enqueued_targets == [(201, ["one@example.test"]), (203, ["three@example.test"])]
    handler.mail_send_service.prepare_mail_from_account.assert_awaited_once()

    # 场景 B：SMTP 投递阶段第一人成功、第二人首次被拒；双消息重投时仅补发第二人，不重发第一人
    async with _IsolatedLoopbackSmtp(reject_once_recipients={"bob@example.test"}) as smtp:
        real_handler, mail_send_service, logs_by_id, published = _build_mail_stack(
            smtp.port, monkeypatch
        )
        enqueue_res = await real_handler.send(
            notice,
            [
                NotificationRecipient(id=301, email="alice@example.test"),
                NotificationRecipient(id=302, email="bob@example.test"),
            ],
        )
        assert enqueue_res.success_user_ids == {301, 302}
        assert len(published) == 2

        await mail_send_service.do_send_mail(published[0])
        assert logs_by_id[1].send_status == MailSendStatusEnum.SUCCESS.code

        with pytest.raises(DeliveryDefiniteFailure):
            await mail_send_service.do_send_mail(published[1])
        assert logs_by_id[2].send_status == MailSendStatusEnum.FAILURE.code
        assert [tx["rcpt_to"] for tx in smtp.transactions] == [["alice@example.test"]]

        # 模拟两条消息再次投递：Alice 已成功不得重发，Bob 补发成功
        await mail_send_service.do_send_mail(published[0])
        await mail_send_service.do_send_mail(published[1])
        assert logs_by_id[1].send_status == MailSendStatusEnum.SUCCESS.code
        assert logs_by_id[2].send_status == MailSendStatusEnum.SUCCESS.code
        assert [tx["rcpt_to"] for tx in smtp.transactions] == [
            ["alice@example.test"],
            ["bob@example.test"],
        ]


async def test_mail_handler_prepare_failure_and_unsupported_user_type():
    """模板/发件账号预校验失败或用户类型不支持时，按人返回失败且不入队任何邮件。"""
    handler = MailNotificationHandler()
    handler.mail_send_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(
            side_effect=ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)
        ),
        send_prepared_multiple_mail=AsyncMock(),
    )
    recipients = [
        NotificationRecipient(id=1, email="a@example.test"),
        NotificationRecipient(id=2, email=None),
    ]

    unsupported_notice = NoticeDO(
        id=701,
        title="未知类型",
        content="内容",
        type=2,
        user_type=99,
        channels=[NotificationChannelEnum.MAIL.code],
        mail_account_id=88,
        status=StatusEnum.ENABLE.code,
    )
    unsupported = await handler.send(unsupported_notice, recipients)
    assert unsupported.failed_user_ids == {1, 2}
    handler.mail_send_service.prepare_mail_from_account.assert_not_awaited()

    admin_notice = NoticeDO(
        id=702,
        title="禁用模板",
        content="内容",
        type=2,
        user_type=UserTypeEnum.ADMIN.code,
        channels=[NotificationChannelEnum.MAIL.code],
        mail_account_id=88,
        status=StatusEnum.ENABLE.code,
    )
    failed = await handler.send(admin_notice, recipients)
    assert failed.failed_user_ids == {1}
    assert failed.skipped_user_ids == {2}
    assert failed.success_user_ids == set()
    handler.mail_send_service.send_prepared_multiple_mail.assert_not_awaited()

    notice_service = NoticeServiceImpl()
    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notification_channel_handlers = [handler]
    dispatcher.notice_message_service = SimpleNamespace(
        sanitize_notice_content=lambda content: content,
        create_notice_message=AsyncMock(side_effect=lambda req: req.user_id * 10),
    )
    dispatcher.notice_log_service = SimpleNamespace(update_notice_log_result=AsyncMock())
    notice_service.notification_dispatcher = dispatcher
    with pytest.raises(ServiceException) as exc:
        await notice_service._dispatch_notification(
            admin_notice, recipients, 9002, None, skipped_user_ids=set(), skip_reasons=[]
        )
    assert exc.value.error_code is GlobalErrorCodeConstants.SERVICE_UNAVAILABLE
