from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiosmtplib
import pytest
from sqlalchemy import update

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    ConfigurationException,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_mq.public import MessageResultUnknown
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.mail.client.smtp_mail_client import SmtpMailClient
from module_system.framework.mail.model.mail_account import MailAccount
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.service.mail.bo.mail_batch_dispatch_bo import MailBatchDispatchBO
from module_system.service.mail.bo.mail_batch_log_create_bo import MailBatchLogCreateBO
from module_system.service.mail.bo.mail_dispatch_bo import MailDispatchBO
from module_system.service.mail.bo.mail_log_create_bo import MailLogCreateBO
from module_system.service.mail.mail_log_service_impl import MailLogServiceImpl
from module_system.service.mail.mail_send_service_impl import MailSendServiceImpl
from module_system.service.mail.mail_template_service_impl import MailTemplateServiceImpl
from module_system.service.notification.notification_delivery_service_impl import (
    NotificationDeliveryServiceImpl,
)

pytestmark = pytest.mark.unit


def _mail_account_and_template(*, port: int = 465, title: str = "通知：{title}"):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc).replace(tzinfo=None)
    account = MailAccountDO(
        id=1,
        mail="sender@example.test",
        username="sender",
        password="secret",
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
        id=2,
        name="通知模板",
        code="notice-mail",
        account_id=1,
        nickname="渡山通知",
        title=title,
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
    return account, template


def _build_in_memory_delivery(
    rows_by_id: dict[int, MailLogDO | SimpleNamespace],
) -> NotificationDeliveryServiceImpl:
    class _Session:
        async def execute(self, stmt):
            if stmt.is_select:
                log_id = stmt._where_criteria[0].right.value
                return SimpleNamespace(scalar_one=lambda: rows_by_id[log_id])
            assert isinstance(stmt, type(update(MailLogDO))) or stmt.is_update
            params = {col.key: val.value for col, val in stmt._values.items()}
            criteria = {
                expr.left.key: (expr.operator.__name__, expr.right.value)
                for expr in stmt._where_criteria
            }
            entry = rows_by_id[criteria["id"][1]]
            if (
                "send_claim_token" in criteria
                and entry.send_claim_token != criteria["send_claim_token"][1]
            ):
                return SimpleNamespace(rowcount=0)
            if "send_status" in criteria:
                op, expected = criteria["send_status"]
                if op == "in_op" and entry.send_status not in expected:
                    return SimpleNamespace(rowcount=0)
            if (
                "receive_status" in criteria
                and entry.receive_status != criteria["receive_status"][1]
            ):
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


class _FaultyLoopbackSmtp:
    """隔离回环 SMTP 服务器，用于分别复现拒绝收件人与 DATA 提交后断线超时。"""

    def __init__(self, *, mode: str) -> None:
        self.mode = mode
        self.received_data_count = 0
        self.port = 0
        self._server: asyncio.AbstractServer | None = None
        self._active: set[asyncio.Task] = set()

    async def __aenter__(self) -> _FaultyLoopbackSmtp:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()
        if self._active:
            await asyncio.wait_for(asyncio.gather(*self._active, return_exceptions=True), 5)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._active.add(asyncio.current_task())
        try:
            writer.write(b"220 loopback smtp\r\n")
            await writer.drain()
            while line := await reader.readline():
                command = line.decode("utf-8", errors="replace").strip()
                upper = command.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    writer.write(b"250-loopback\r\n250 AUTH PLAIN\r\n")
                elif upper.startswith("AUTH"):
                    writer.write(b"235 authenticated\r\n")
                elif upper.startswith("MAIL FROM:"):
                    writer.write(b"250 ok\r\n")
                elif upper.startswith("RCPT TO:"):
                    if self.mode == "rcpt_reject":
                        writer.write(b"550 recipient rejected\r\n")
                    else:
                        writer.write(b"250 ok\r\n")
                elif upper == "DATA":
                    writer.write(b"354 send data\r\n")
                    await writer.drain()
                    while (part := await reader.readline()) != b".\r\n":
                        if not part:
                            break
                    self.received_data_count += 1
                    if self.mode == "drop_after_data":
                        writer.close()
                        await writer.wait_closed()
                        return
                    writer.write(b"250 queued as ok-id\r\n")
                elif upper == "QUIT":
                    writer.write(b"221 bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"250 ok\r\n")
                await writer.drain()
        finally:
            if not writer.is_closing():
                writer.close()
                await writer.wait_closed()
            self._active.discard(asyncio.current_task())


@pytest.mark.parametrize(
    "bad_title",
    ["第一行\nBcc: evil@example.test", "第一行\r第二行", "   "],
)
async def test_pre_enqueue_rejects_invalid_rendered_headers_without_log_or_mq(bad_title):
    """渲染后的邮件标题包含换行或为空白时，在写日志和入队前即拒绝。"""
    account, template = _mail_account_and_template(title="{title}")
    service = MailSendServiceImpl()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.mail_template_service = MailTemplateServiceImpl()
    service.mail_template_service.get_mail_template_by_code = AsyncMock(return_value=template)
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    service.mail_log_service = SimpleNamespace(
        create_mail_log=AsyncMock(),
        create_multiple_mail_log=AsyncMock(),
    )
    service.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())

    params = {"title": bad_title, "content": "正文"}
    with pytest.raises(IllegalArgumentException):
        await MailSendServiceImpl.send_single_mail.__wrapped__(
            service,
            MailDispatchBO(
                mail="user@example.test",
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                template_code="notice-mail",
                template_params=params,
            ),
        )
    with pytest.raises(IllegalArgumentException):
        await MailSendServiceImpl.send_multiple_mail.__wrapped__(
            service,
            MailBatchDispatchBO(
                to_mails=["user@example.test"],
                cc_mails=None,
                bcc_mails=None,
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                template_code="notice-mail",
                template_params=params,
            ),
        )
    with pytest.raises(IllegalArgumentException):
        await service.prepare_mail_from_account("notice-mail", account.id, params)

    service.mail_log_service.create_mail_log.assert_not_awaited()
    service.mail_log_service.create_multiple_mail_log.assert_not_awaited()
    service.mail_producer.send_mail_message.assert_not_awaited()


@pytest.mark.parametrize(
    "bad_address",
    [
        "@example.com",
        "user@",
        "<user@example.com>",
        "user@example.com\t",
        "user@example.com\x0b",
        "user@example.com\x0c",
        "user@example.com\x7f",
        "user@example.com\r\nBcc: evil@example.test",
        "user@example.com (comment)",
    ],
)
async def test_pre_enqueue_rejects_malformed_recipient_and_sender_addresses(bad_address):
    """畸形邮箱（含 HeaderParseError 触发串）与控制字符在入队前一律报 IllegalArgumentException，不泄露 500。"""
    account, template = _mail_account_and_template()
    service = MailSendServiceImpl()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.mail_template_service = MailTemplateServiceImpl()
    service.mail_template_service.get_mail_template_by_code = AsyncMock(return_value=template)
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    service.mail_log_service = SimpleNamespace(
        create_mail_log=AsyncMock(),
        create_multiple_mail_log=AsyncMock(),
    )
    service.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())

    params = {"title": "正常标题", "content": "正文"}
    with pytest.raises(IllegalArgumentException):
        await MailSendServiceImpl.send_single_mail.__wrapped__(
            service,
            MailDispatchBO(
                mail=bad_address,
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                template_code="notice-mail",
                template_params=params,
            ),
        )
    with pytest.raises(IllegalArgumentException):
        await MailSendServiceImpl.send_multiple_mail.__wrapped__(
            service,
            MailBatchDispatchBO(
                to_mails=["ok@example.test"],
                cc_mails=[bad_address],
                bcc_mails=None,
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                template_code="notice-mail",
                template_params=params,
            ),
        )
    bad_sender_account, _ = _mail_account_and_template()
    bad_sender_account.mail = bad_address
    service.mail_account_service = SimpleNamespace(
        get_mail_account=AsyncMock(return_value=bad_sender_account)
    )
    with pytest.raises(IllegalArgumentException):
        await service.prepare_mail_from_account("notice-mail", bad_sender_account.id, params)

    service.mail_log_service.create_mail_log.assert_not_awaited()
    service.mail_log_service.create_multiple_mail_log.assert_not_awaited()
    service.mail_producer.send_mail_message.assert_not_awaited()


@pytest.mark.parametrize("field", ["from", "to", "cc", "bcc"])
async def test_smtp_envelope_never_receives_address_with_rfc5322_comment(monkeypatch, field):
    """发件人或任一收件人带 RFC 5322 注释时在连接前报格式无效，绝不把原串写入 MAIL/RCPT 信封。"""
    commented = "user@example.com (comment)"
    smtp = SimpleNamespace(
        connect=AsyncMock(),
        mail=AsyncMock(),
        rcpt=AsyncMock(),
        data=AsyncMock(),
        close=Mock(),
    )
    smtp_factory = Mock(return_value=smtp)
    monkeypatch.setattr(aiosmtplib, "SMTP", smtp_factory)
    mail_account = MailAccount(
        host="127.0.0.1",
        port=465,
        user="sender",
        password="secret",
        from_address=commented if field == "from" else "sender@example.test",
        charset="utf-8",
    )
    started = AsyncMock()
    with pytest.raises(IllegalArgumentException):
        await SmtpMailClient.send_multiple(
            mail_account,
            [commented if field == "to" else "to@example.test"],
            [commented] if field == "cc" else None,
            [commented] if field == "bcc" else None,
            "正常标题",
            "<p>正文</p>",
            True,
            on_request_started=started,
        )
    smtp_factory.assert_not_called()
    smtp.mail.assert_not_awaited()
    smtp.rcpt.assert_not_awaited()
    started.assert_not_awaited()


async def test_normalized_addresses_and_none_display_name_flow_cleanly_through_enqueue_and_smtp(
    monkeypatch,
):
    """首尾空白地址归一化透传至日志、MQ 与 SMTP 信封，且 display_name=None 不抛 TypeError。"""
    account, template = _mail_account_and_template()
    account.mail = " sender@example.test "
    template.nickname = None

    created_single: list[MailLogCreateBO] = []
    created_batch: list[MailBatchLogCreateBO] = []
    published: list[MailSendMessage] = []

    service = MailSendServiceImpl()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.mail_template_service = MailTemplateServiceImpl()
    service.mail_template_service.get_mail_template_by_code = AsyncMock(return_value=template)
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)
    service.mail_log_service = SimpleNamespace(
        create_mail_log=AsyncMock(side_effect=lambda req: (created_single.append(req), 11)[1]),
        create_multiple_mail_log=AsyncMock(
            side_effect=lambda req: (created_batch.append(req), 12)[1]
        ),
    )
    service.mail_producer = SimpleNamespace(
        send_mail_message=AsyncMock(side_effect=lambda msg: published.append(msg))
    )

    params = {"title": "归一化验证", "content": "正文"}
    await MailSendServiceImpl.send_single_mail.__wrapped__(
        service,
        MailDispatchBO(
            mail=" alice@example.test ",
            user_id=1,
            user_type=UserTypeEnum.ADMIN.code,
            template_code="notice-mail",
            template_params=params,
        ),
    )
    assert created_single[0].to_mail == "alice@example.test"
    assert published[0].to_mails == ["alice@example.test"]

    await MailSendServiceImpl.send_multiple_mail.__wrapped__(
        service,
        MailBatchDispatchBO(
            to_mails=[" bob@example.test "],
            cc_mails=[" cc@example.test "],
            bcc_mails=[" bcc@example.test "],
            user_id=1,
            user_type=UserTypeEnum.ADMIN.code,
            template_code="notice-mail",
            template_params=params,
        ),
    )
    assert created_batch[0].to_mails == ["bob@example.test"]
    assert created_batch[0].cc_mails == ["cc@example.test"]
    assert created_batch[0].bcc_mails == ["bcc@example.test"]
    assert published[1].to_mails == ["bob@example.test"]
    assert published[1].cc_mails == ["cc@example.test"]
    assert published[1].bcc_mails == ["bcc@example.test"]

    # SMTP 端构造：display_name 显式置 None 不报 TypeError，且信封/邮件头均为裁剪后地址
    smtp = SimpleNamespace(
        connect=AsyncMock(),
        mail=AsyncMock(),
        rcpt=AsyncMock(),
        data=AsyncMock(return_value=SimpleNamespace(message="250 queued as norm-1")),
        close=Mock(),
    )
    monkeypatch.setattr(aiosmtplib, "SMTP", Mock(return_value=smtp))
    mail_account = MailAccount(
        host="127.0.0.1",
        port=465,
        user="sender",
        password="secret",
        from_address=" sender@example.test ",
        charset="utf-8",
    )
    mail_account.display_name = None
    msg_id = await SmtpMailClient.send_multiple(
        mail_account,
        [" bob@example.test "],
        [" cc@example.test "],
        [" bcc@example.test "],
        "归一化验证",
        "<p>正文</p>",
        True,
        on_request_started=AsyncMock(),
    )
    assert msg_id == "norm-1"
    smtp.mail.assert_awaited_once_with("sender@example.test")
    assert [call.args[0] for call in smtp.rcpt.await_args_list] == [
        "bob@example.test",
        "cc@example.test",
        "bcc@example.test",
    ]
    parsed = BytesParser(policy=policy.default).parsebytes(smtp.data.await_args.args[0])
    assert parsed["From"].addresses[0].addr_spec == "sender@example.test"
    assert parsed["From"].addresses[0].display_name == ""
    assert parsed["To"].addresses[0].addr_spec == "bob@example.test"
    assert parsed["Cc"].addresses[0].addr_spec == "cc@example.test"


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {"charset": ""},
        {"charset": "   "},
        {"charset": "nonexistent-encoding-xyz"},
        {"port": None},
        {"port": 0},
        {"port": 70000},
        {"port": True},
        {"host": ""},
        {"from_address": ""},
    ],
)
async def test_smtp_client_rejects_missing_or_invalid_account_configuration(bad_overrides):
    """MailAccount 构造期与 SMTP 发送边界均对缺失或非法端口、主机、发件人与编码直接报配置错误。"""
    base = dict(
        host="127.0.0.1",
        port=465,
        user="sender",
        password="secret",
        from_address="sender@example.test",
        charset="utf-8",
    )
    invalid_params = {**base, **bad_overrides}
    with pytest.raises(ConfigurationException):
        MailAccount(**invalid_params)

    mutated = MailAccount(**base)
    for key, value in bad_overrides.items():
        setattr(mutated, key, value)
    started = AsyncMock()
    with pytest.raises(ConfigurationException):
        await SmtpMailClient.send_multiple(
            mutated,
            ["user@example.test"],
            None,
            None,
            "正常标题",
            "<p>正文</p>",
            True,
            on_request_started=started,
        )
    started.assert_not_awaited()


@pytest.mark.parametrize("bad_to_mails", [[], [""], ["   "], ["ok@example.test", "  "]])
async def test_mail_log_service_rejects_missing_or_blank_primary_recipients(
    bad_to_mails, monkeypatch
):
    """批量与单发邮件日志写入前拒绝缺失或纯空白主收件人，禁止落库空字符串。"""
    account, template = _mail_account_and_template()
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: database)

    service = MailLogServiceImpl()
    service.mail_log_mapper = SimpleNamespace(insert=AsyncMock())

    with pytest.raises(ServiceException) as batch_exc:
        await MailLogServiceImpl.create_multiple_mail_log.__wrapped__(
            service,
            MailBatchLogCreateBO(
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                to_mails=bad_to_mails,
                cc_mails=None,
                bcc_mails=None,
                account=account,
                template=template,
                template_content="正文",
                template_params={},
                is_send=True,
            ),
        )
    assert batch_exc.value.error_code is ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS

    with pytest.raises(ServiceException) as single_exc:
        await MailLogServiceImpl.create_mail_log.__wrapped__(
            service,
            MailLogCreateBO(
                user_id=1,
                user_type=UserTypeEnum.ADMIN.code,
                to_mail="   ",
                account=account,
                template=template,
                template_content="正文",
                template_params={},
                is_send=True,
            ),
        )
    assert single_exc.value.error_code is ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS

    # 抄送与密送列表同样拒绝空白项并裁剪有效地址
    for field_name in ("cc_mails", "bcc_mails"):
        with pytest.raises(ServiceException) as opt_exc:
            await MailLogServiceImpl.create_multiple_mail_log.__wrapped__(
                service,
                MailBatchLogCreateBO(
                    user_id=1,
                    user_type=UserTypeEnum.ADMIN.code,
                    to_mails=["ok@example.test"],
                    cc_mails=["  "] if field_name == "cc_mails" else None,
                    bcc_mails=["  "] if field_name == "bcc_mails" else None,
                    account=account,
                    template=template,
                    template_content="正文",
                    template_params={},
                    is_send=True,
                ),
            )
        assert opt_exc.value.error_code is ErrorCodeConstants.MAIL_SEND_MAIL_NOT_EXISTS
    service.mail_log_mapper.insert.assert_not_awaited()

    inserted: list[MailLogDO] = []

    async def _capture(row: MailLogDO):
        row.id = 77
        inserted.append(row)
        return row

    service.mail_log_mapper = SimpleNamespace(insert=AsyncMock(side_effect=_capture))
    await MailLogServiceImpl.create_multiple_mail_log.__wrapped__(
        service,
        MailBatchLogCreateBO(
            user_id=1,
            user_type=UserTypeEnum.ADMIN.code,
            to_mails=[" to@example.test "],
            cc_mails=[" cc@example.test "],
            bcc_mails=[" bcc@example.test "],
            account=account,
            template=template,
            template_content="正文",
            template_params={},
            is_send=True,
        ),
    )
    assert inserted[0].to_mail == "to@example.test"
    assert inserted[0].cc_mail == "cc@example.test"
    assert inserted[0].bcc_mail == "bcc@example.test"


async def test_consumer_distinguishes_local_construction_failure_connect_failure_and_post_data_timeout():
    """消费端分开处理构造失败、连接/收件人拒绝与 DATA 发出后超时，构造失败不锁死为未知。"""
    # 1. 本地构造失败（多行标题）：未发起连接、状态落 FAILURE、可重领而非 SENDING/未知
    account, _ = _mail_account_and_template(port=1)
    log_construct = MailLogDO(
        id=101,
        send_status=MailSendStatusEnum.INIT.code,
        send_claim_token=None,
        send_claim_until=None,
    )
    logs = {101: log_construct}
    service = MailSendServiceImpl()
    service.mail_account_service = SimpleNamespace(get_mail_account=AsyncMock(return_value=account))
    service.delivery = _build_in_memory_delivery(logs)

    with pytest.raises(DeliveryDefiniteFailure) as construct_exc:
        await service.do_send_mail(
            MailSendMessage(
                message_id="a" * 32,
                log_id=101,
                to_mails=["user@example.test"],
                account_id=1,
                nickname="系统",
                title="非法多行标题\nInjected: yes",
                content="<p>正文</p>",
            )
        )
    assert isinstance(construct_exc.value.__cause__, IllegalArgumentException)
    assert log_construct.send_status == MailSendStatusEnum.FAILURE.code
    assert log_construct.send_claim_token is None

    # 2. RCPT 拒绝（连接/发前阶段明确失败）：落 FAILURE，可重试
    async with _FaultyLoopbackSmtp(mode="rcpt_reject") as smtp_reject:
        account_reject, _ = _mail_account_and_template(port=smtp_reject.port)
        log_reject = MailLogDO(
            id=102,
            send_status=MailSendStatusEnum.INIT.code,
            send_claim_token=None,
            send_claim_until=None,
        )
        logs[102] = log_reject
        service.mail_account_service = SimpleNamespace(
            get_mail_account=AsyncMock(return_value=account_reject)
        )
        with pytest.raises(DeliveryDefiniteFailure):
            await service.do_send_mail(
                MailSendMessage(
                    message_id="b" * 32,
                    log_id=102,
                    to_mails=["user@example.test"],
                    account_id=1,
                    nickname="系统",
                    title="正常标题",
                    content="<p>正文</p>",
                )
            )
        assert log_reject.send_status == MailSendStatusEnum.FAILURE.code
        assert smtp_reject.received_data_count == 0

    # 3. DATA 发出后对端断线（结果未知）：落 SENDING 且抛 MessageResultUnknown，再次投递拒绝重发
    async with _FaultyLoopbackSmtp(mode="drop_after_data") as smtp_drop:
        account_drop, _ = _mail_account_and_template(port=smtp_drop.port)
        log_drop = MailLogDO(
            id=103,
            send_status=MailSendStatusEnum.INIT.code,
            send_claim_token=None,
            send_claim_until=None,
        )
        logs[103] = log_drop
        service.mail_account_service = SimpleNamespace(
            get_mail_account=AsyncMock(return_value=account_drop)
        )
        msg_drop = MailSendMessage(
            message_id="c" * 32,
            log_id=103,
            to_mails=["user@example.test"],
            account_id=1,
            nickname="系统",
            title="正常标题",
            content="<p>正文</p>",
        )
        with pytest.raises(MessageResultUnknown):
            await service.do_send_mail(msg_drop)
        assert log_drop.send_status == MailSendStatusEnum.SENDING.code
        assert smtp_drop.received_data_count == 1

        # 重投必须直接因 SENDING 报错并零重复外发
        with pytest.raises(MessageResultUnknown):
            await service.do_send_mail(msg_drop)
        assert smtp_drop.received_data_count == 1


@pytest.mark.parametrize(
    ("kind", "status_enum", "error_field"),
    [
        ("mail", MailSendStatusEnum, "send_exception"),
        ("sms", SmsSendStatusEnum, "api_send_msg"),
    ],
)
async def test_delivery_service_uses_attempt_stage_for_unexpected_errors(
    kind, status_enum, error_field
):
    """共享投递状态机按是否跨过 on_request_started 边界区分未发出失败与结果未知。"""
    pre_row = SimpleNamespace(
        id=201,
        send_status=status_enum.INIT.code,
        send_claim_token=None,
        send_claim_until=None,
        **{error_field: None},
    )
    post_row = SimpleNamespace(
        id=202,
        send_status=status_enum.INIT.code,
        send_claim_token=None,
        send_claim_until=None,
        **{error_field: None},
    )
    if kind == "sms":
        pre_row.receive_status = post_row.receive_status = SmsReceiveStatusEnum.INIT.code
    delivery = _build_in_memory_delivery({201: pre_row, 202: post_row})

    async def fail_before_request(_started):
        raise ValueError("local header error")

    with pytest.raises(DeliveryDefiniteFailure) as pre_exc:
        await delivery.execute(
            kind,
            201,
            send=fail_before_request,
            result_values=lambda _r: {"send_status": status_enum.SUCCESS.code},
        )
    assert isinstance(pre_exc.value.__cause__, ValueError)
    assert pre_row.send_status == status_enum.FAILURE.code

    async def fail_after_request(started):
        await started()
        raise RuntimeError("socket timeout after write")

    with pytest.raises(MessageResultUnknown) as post_exc:
        await delivery.execute(
            kind,
            202,
            send=fail_after_request,
            result_values=lambda _r: {"send_status": status_enum.SUCCESS.code},
        )
    assert isinstance(post_exc.value.__cause__, RuntimeError)
    assert post_row.send_status == status_enum.SENDING.code


@pytest.mark.parametrize(
    ("kind", "status_enum", "error_field"),
    [
        ("mail", MailSendStatusEnum, "send_exception"),
        ("sms", SmsSendStatusEnum, "api_send_msg"),
    ],
)
async def test_out_of_order_receipt_and_terminal_state_guard_in_delivery_finish(
    kind, status_enum, error_field
):
    """乱序回执认领令牌已变或记录已达终态时，_finish 拒绝覆写并抛 MessageResultUnknown。"""
    stolen_row = SimpleNamespace(
        id=301,
        send_status=status_enum.INIT.code,
        send_claim_token=None,
        send_claim_until=None,
        **{error_field: None},
    )
    terminal_row = SimpleNamespace(
        id=302,
        send_status=status_enum.INIT.code,
        send_claim_token=None,
        send_claim_until=None,
        **{error_field: None},
    )
    if kind == "sms":
        stolen_row.receive_status = terminal_row.receive_status = SmsReceiveStatusEnum.INIT.code
    delivery = _build_in_memory_delivery({301: stolen_row, 302: terminal_row})

    async def send_with_stolen_token(started):
        await started()
        stolen_row.send_claim_token = "newer-worker-token"
        return "late-receipt"

    with pytest.raises(MessageResultUnknown):
        await delivery.execute(
            kind,
            301,
            send=send_with_stolen_token,
            result_values=lambda ident: {"send_status": status_enum.SUCCESS.code},
        )
    assert stolen_row.send_status == status_enum.SENDING.code
    assert stolen_row.send_claim_token == "newer-worker-token"

    async def send_after_external_terminal(started):
        await started()
        terminal_row.send_status = status_enum.SUCCESS.code
        return "late-receipt"

    with pytest.raises(MessageResultUnknown):
        await delivery.execute(
            kind,
            302,
            send=send_after_external_terminal,
            result_values=lambda _r: {"send_status": status_enum.FAILURE.code},
        )
    assert terminal_row.send_status == status_enum.SUCCESS.code


async def test_smtp_exception_logs_and_diagnostics_emit_only_controlled_fields(monkeypatch):
    """SMTP 异常日志、异常诊断与投递写回仅保留受控分类、约束响应码与阶段，不含上游正文或身份地址。"""
    from loguru import logger

    from framework.common.security.sanitizer import Sanitizer

    marker = "UNIQUE_SMTP_NON_SENSITIVE_MARKER_9F2A"
    host_marker = "smtp-upstream-probe.invalid"
    user_marker = "smtp-account-probe"
    sender_marker = "sender-probe@example.invalid"
    recipient_marker = "recipient-probe@example.invalid"

    account = MailAccount(
        host=host_marker,
        port=2525,
        auth=True,
        user=user_marker,
        password="secret",
        from_address=sender_marker,
        charset="utf-8",
    )
    events: list[str] = []
    sink_id = logger.add(lambda msg: events.append(msg.record["message"]))
    try:
        smtp_errors = [
            aiosmtplib.SMTPDataError(554, f"upstream rejected {marker}"),
            aiosmtplib.SMTPAuthenticationError(535, f"auth failed {marker}"),
            aiosmtplib.SMTPSenderRefused(550, f"sender refused {marker}", sender_marker),
            aiosmtplib.SMTPRecipientsRefused(
                [aiosmtplib.SMTPRecipientRefused(550, f"rcpt refused {marker}", recipient_marker)]
            ),
            aiosmtplib.SMTPConnectError(f"connect failed {marker}"),
            OSError(f"socket error {marker}"),
        ]
        for err in smtp_errors:
            SmtpMailClient._log_send_exception("SmtpMailClient.send_multiple", account, err)

        smtp = SimpleNamespace(
            connect=AsyncMock(),
            mail=AsyncMock(),
            rcpt=AsyncMock(),
            data=AsyncMock(side_effect=aiosmtplib.SMTPDataError(554, f"554 body {marker}")),
            close=Mock(),
        )
        monkeypatch.setattr(aiosmtplib, "SMTP", Mock(return_value=smtp))
        with pytest.raises(DeliveryDefiniteFailure) as caught:
            await SmtpMailClient.send_multiple(
                account,
                [recipient_marker],
                None,
                None,
                "测试标题",
                "<p>正文</p>",
                True,
                on_request_started=AsyncMock(),
            )
    finally:
        logger.remove(sink_id)

    assert events
    for forbidden in (marker, host_marker, "2525", user_marker, sender_marker, recipient_marker):
        assert all(forbidden not in raw for raw in events), (forbidden, events)
        assert all(forbidden not in Sanitizer.sanitize_log_message(raw, {}) for raw in events), (
            forbidden,
            events,
        )
        assert forbidden not in str(caught.value)
    assert any("smtp_data_error" in raw and "554" in raw and "data" in raw for raw in events)
